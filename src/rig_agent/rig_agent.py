"""Standalone Windows/macOS rig sync agent for the Multi-Rig AC Livery Platform."""

from __future__ import annotations

import argparse
import hmac
import logging
import os
import random
import signal
import sys
import tempfile
import threading
import time
import urllib.parse
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

import requests
from dotenv import load_dotenv

try:
    from .safety import (
        CHUNK_SIZE,
        SafetyError,
        atomic_extract_skin,
        check_ac_cars_dir_writable,
        read_installed_sha256,
        resolve_skin_target,
        safe_remove_skin,
        scan_installed_skins,
        validate_identifier,
        validate_sha256,
    )
except ImportError:
    from safety import (  # type: ignore[no-redef]
        CHUNK_SIZE,
        SafetyError,
        atomic_extract_skin,
        check_ac_cars_dir_writable,
        read_installed_sha256,
        resolve_skin_target,
        safe_remove_skin,
        scan_installed_skins,
        validate_identifier,
        validate_sha256,
    )

logger = logging.getLogger("rig_agent")

VALID_JOB_STATUSES = frozenset({"downloading", "installed", "removed", "failed"})


class MasterClientError(RuntimeError):
    """Raised on Master Box HTTP or protocol errors."""


class RigAuthError(MasterClientError):
    """Raised when the Master Box rejects the rig bearer token (401/403)."""


def normalize_base_origin(master_url: str) -> str:
    """Normalize MASTER_URL to ``scheme://host[:port][prefix]`` without ``/api/v1``."""
    raw = master_url.strip().rstrip("/")
    parsed = urllib.parse.urlsplit(raw)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"Invalid MASTER_URL: {master_url!r}")
    path = parsed.path.rstrip("/")
    if path.endswith("/api/v1"):
        path = path[: -len("/api/v1")]
    return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, path, "", ""))


def validate_download_path(download_path: str) -> str:
    """Ensure job download_path is a relative ``/api/v1/rig-agent/...`` path with no tokens."""
    if not isinstance(download_path, str) or not download_path:
        raise SafetyError("Job download_path must be a non-empty relative path.")
    parsed = urllib.parse.urlsplit(download_path)
    if parsed.scheme or parsed.netloc or parsed.query or parsed.fragment:
        raise SafetyError(
            f"Unsafe download_path (scheme, host, query, or fragment forbidden): {download_path!r}"
        )
    if not parsed.path.startswith("/api/v1/rig-agent/"):
        raise SafetyError(
            f"Unexpected download_path prefix (expected /api/v1/rig-agent/): {download_path!r}"
        )
    if ".." in parsed.path.split("/"):
        raise SafetyError(f"Path traversal in download_path: {download_path!r}")
    return parsed.path


def compute_backoff_seconds(
    attempt: int,
    base_seconds: float,
    max_seconds: float,
    jitter_ratio: float = 0.15,
) -> float:
    """Compute bounded exponential backoff with symmetric jitter."""
    exponent = max(0, attempt - 1)
    raw = min(max_seconds, base_seconds * (2**exponent))
    if jitter_ratio <= 0:
        return max(0.001, min(max_seconds, raw))
    factor = random.uniform(1.0 - jitter_ratio, 1.0 + jitter_ratio)
    return max(0.001, min(max_seconds, raw * factor))


def _parse_ssl_verify(raw_ca: Optional[str], raw_verify: Optional[str]) -> bool | str:
    if raw_ca and raw_ca.strip():
        return raw_ca.strip()
    if raw_verify is not None and raw_verify.strip().lower() in ("0", "false", "no", "off"):
        return False
    return True


@dataclass(frozen=True)
class RigAgentConfig:
    """Runtime configuration for RigSyncAgent."""

    master_url: str
    rig_token: str
    ac_cars_dir: Path
    poll_interval_seconds: float = 2.0
    heartbeat_interval_seconds: float = 10.0
    max_backoff_seconds: float = 60.0
    request_timeout_seconds: float = 30.0
    ssl_verify: bool | str = True

    @property
    def base_origin(self) -> str:
        return normalize_base_origin(self.master_url)


class MasterClient:
    """HTTP client talking exclusively to ``/api/v1/rig-agent/*`` using Bearer auth."""

    def __init__(
        self,
        base_origin: str,
        rig_token: str,
        timeout_seconds: float = 30.0,
        ssl_verify: bool | str = True,
        session: Optional[requests.Session] = None,
    ) -> None:
        if not rig_token or not rig_token.strip():
            raise ValueError("RIG_TOKEN must not be empty.")
        self.base_origin = normalize_base_origin(base_origin)
        self.timeout_seconds = timeout_seconds
        self.ssl_verify = ssl_verify
        self.session = session or requests.Session()
        self.session.headers.update(
            {
                "Authorization": f"Bearer {rig_token.strip()}",
                "User-Agent": "ac-rig-agent/1.0",
            }
        )

    def _url(self, api_path: str) -> str:
        if not api_path.startswith("/"):
            api_path = f"/{api_path}"
        return f"{self.base_origin}{api_path}"

    def _raise_for_status(self, resp: requests.Response) -> None:
        if resp.status_code in (401, 403):
            raise RigAuthError(
                f"Master Box rejected rig token (HTTP {resp.status_code}): {resp.text[:200]}"
            )
        if 300 <= resp.status_code < 400:
            raise MasterClientError(
                f"Unexpected redirect (HTTP {resp.status_code}) from Master Box; refusing to forward Bearer token."
            )
        try:
            resp.raise_for_status()
        except requests.HTTPError as exc:
            raise MasterClientError(
                f"HTTP {resp.status_code} from {resp.url}: {resp.text[:200]}"
            ) from exc

    def send_heartbeat(
        self,
        ac_cars_dir: str,
        writable_ok: bool,
        installed_skins: list[dict[str, str]],
        error_message: Optional[str] = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "ac_cars_dir": ac_cars_dir,
            "writable_ok": bool(writable_ok),
            "installed_skins": installed_skins,
        }
        if error_message is not None:
            payload["error_message"] = error_message
        resp = self.session.post(
            self._url("/api/v1/rig-agent/heartbeat"),
            json=payload,
            timeout=self.timeout_seconds,
            verify=self.ssl_verify,
            allow_redirects=False,
        )
        self._raise_for_status(resp)
        return resp.json()

    def get_next_job(self) -> Optional[dict[str, Any]]:
        resp = self.session.get(
            self._url("/api/v1/rig-agent/jobs/next"),
            timeout=self.timeout_seconds,
            verify=self.ssl_verify,
            allow_redirects=False,
        )
        if resp.status_code == 204:
            return None
        self._raise_for_status(resp)
        data = resp.json()
        return data.get("job")

    def download_skin_zip(
        self, download_path: str, dest_path: Path
    ) -> tuple[str, Optional[str]]:
        safe_path = validate_download_path(download_path)
        import hashlib

        digest = hashlib.sha256()
        with self.session.get(
            self._url(safe_path),
            stream=True,
            timeout=self.timeout_seconds,
            verify=self.ssl_verify,
            allow_redirects=False,
        ) as resp:
            self._raise_for_status(resp)
            raw_header_sha = resp.headers.get("X-Content-SHA256")
            header_sha: Optional[str] = None
            if raw_header_sha is not None and raw_header_sha.strip():
                header_sha = validate_sha256(raw_header_sha, "X-Content-SHA256")

            with dest_path.open("wb") as fh:
                for chunk in resp.iter_content(chunk_size=CHUNK_SIZE):
                    if not chunk:
                        continue
                    fh.write(chunk)
                    digest.update(chunk)

        return digest.hexdigest().lower(), header_sha

    def report_job_status(
        self,
        job_id: str,
        status: str,
        error_message: Optional[str] = None,
    ) -> dict[str, Any]:
        if status not in VALID_JOB_STATUSES:
            raise ValueError(f"Invalid job status: {status!r}")
        if not job_id or "/" in job_id or "\\" in job_id or ".." in job_id:
            raise SafetyError(f"Invalid job_id: {job_id!r}")
        resp = self.session.post(
            self._url(f"/api/v1/rig-agent/jobs/{urllib.parse.quote(job_id, safe='')}/status"),
            json={"status": status, "error_message": error_message},
            timeout=self.timeout_seconds,
            verify=self.ssl_verify,
            allow_redirects=False,
        )
        self._raise_for_status(resp)
        return resp.json()


class RigSyncAgent:
    """Orchestrates heartbeats, job polling, verification, and atomic skin installs."""

    def __init__(
        self,
        config: RigAgentConfig,
        client: Optional[MasterClient] = None,
    ) -> None:
        self.config = config
        self.client = client or MasterClient(
            base_origin=config.base_origin,
            rig_token=config.rig_token,
            timeout_seconds=config.request_timeout_seconds,
            ssl_verify=config.ssl_verify,
        )

    def startup_check(self) -> tuple[bool, Optional[str]]:
        """Run startup write-permission check against AC_CARS_DIR."""
        writable_ok, error_msg = check_ac_cars_dir_writable(self.config.ac_cars_dir)
        if writable_ok:
            logger.info("Startup check passed: AC_CARS_DIR is writable (%s)", self.config.ac_cars_dir)
        else:
            logger.warning("Startup check failed: %s", error_msg)
        return writable_ok, error_msg

    def send_heartbeat(self) -> dict[str, Any]:
        """Probe AC_CARS_DIR, scan installed skins, and report heartbeat to Master Box."""
        writable_ok, write_err = check_ac_cars_dir_writable(self.config.ac_cars_dir)
        if not writable_ok:
            logger.warning("AC_CARS_DIR write check failed: %s", write_err)
        installed_skins = scan_installed_skins(self.config.ac_cars_dir)
        return self.client.send_heartbeat(
            ac_cars_dir=str(self.config.ac_cars_dir),
            writable_ok=writable_ok,
            installed_skins=installed_skins,
            error_message=write_err,
        )

    def _safe_report_failed(self, job_id: str, reason: str) -> None:
        try:
            self.client.report_job_status(job_id, "failed", reason[:500])
        except Exception as report_exc:
            logger.error("Failed to report failure status for job %s: %s", job_id, report_exc)

    def process_job(self, job: dict[str, Any]) -> str:
        """Execute a single install or remove job with full safety validation."""
        job_id = str(job.get("id", "")).strip()
        if not job_id:
            raise ValueError("Job payload missing 'id'.")

        action = job.get("action")
        try:
            car_id = validate_identifier(job.get("car_id"), "car_id")
            skin_folder_name = validate_identifier(
                job.get("skin_folder_name"), "skin_folder_name"
            )
        except SafetyError as exc:
            logger.error("Job %s rejected during identifier validation: %s", job_id, exc)
            self._safe_report_failed(job_id, str(exc))
            return "failed"

        if action == "install":
            return self._process_install(job_id, job, car_id, skin_folder_name)
        if action == "remove":
            return self._process_remove(job_id, car_id, skin_folder_name)

        reason = f"Unsupported job action: {action!r}"
        logger.error("Job %s rejected: %s", job_id, reason)
        self._safe_report_failed(job_id, reason)
        return "failed"

    def _process_install(
        self,
        job_id: str,
        job: dict[str, Any],
        car_id: str,
        skin_folder_name: str,
    ) -> str:
        try:
            expected_sha = validate_sha256(job.get("zip_sha256"), "zip_sha256")
            _, target_dir = resolve_skin_target(
                self.config.ac_cars_dir, car_id, skin_folder_name
            )
        except SafetyError as exc:
            logger.error("Install job %s failed validation: %s", job_id, exc)
            self._safe_report_failed(job_id, str(exc))
            return "failed"

        # 1. Skip-if-already-installed check
        local_sha = read_installed_sha256(target_dir)
        if local_sha is not None and hmac.compare_digest(local_sha, expected_sha):
            logger.info(
                "Job %s skipped download: %s/%s already matches SHA-256 %s",
                job_id,
                car_id,
                skin_folder_name,
                expected_sha,
            )
            self.client.report_job_status(job_id, "installed", None)
            return "installed"

        # 2. Report downloading and stream zip to temp file
        livery_id = job.get("livery_id")
        download_path = job.get("download_path")
        if not download_path:
            if not livery_id:
                reason = "Install job missing both download_path and livery_id."
                self._safe_report_failed(job_id, reason)
                return "failed"
            download_path = (
                f"/api/v1/rig-agent/liveries/{urllib.parse.quote(str(livery_id), safe='')}/skin.zip"
            )

        tmp_zip_path: Optional[Path] = None
        try:
            self.client.report_job_status(job_id, "downloading", None)

            fd, raw_tmp = tempfile.mkstemp(prefix=f"rig_skin_{job_id[:16]}_", suffix=".zip")
            os.close(fd)
            tmp_zip_path = Path(raw_tmp)

            computed_sha, header_sha = self.client.download_skin_zip(
                download_path, tmp_zip_path
            )
            if header_sha is not None and not hmac.compare_digest(header_sha, expected_sha):
                raise SafetyError(
                    f"X-Content-SHA256 header mismatch: expected {expected_sha}, got {header_sha}"
                )
            if not hmac.compare_digest(computed_sha, expected_sha):
                raise SafetyError(
                    f"Downloaded zip SHA-256 mismatch: expected {expected_sha}, got {computed_sha}"
                )

            atomic_extract_skin(
                zip_path=tmp_zip_path,
                ac_cars_dir=self.config.ac_cars_dir,
                car_id=car_id,
                skin_folder_name=skin_folder_name,
                expected_sha256=expected_sha,
                job_id=job_id,
            )
            self.client.report_job_status(job_id, "installed", None)
            logger.info("Job %s installed %s/%s", job_id, car_id, skin_folder_name)
            return "installed"
        except (SafetyError, MasterClientError, OSError, requests.RequestException, ValueError) as exc:
            logger.error("Install job %s failed: %s", job_id, exc)
            self._safe_report_failed(job_id, str(exc))
            return "failed"
        finally:
            if tmp_zip_path is not None:
                try:
                    tmp_zip_path.unlink(missing_ok=True)
                except OSError:
                    pass

    def _process_remove(
        self, job_id: str, car_id: str, skin_folder_name: str
    ) -> str:
        try:
            removed = safe_remove_skin(
                self.config.ac_cars_dir, car_id, skin_folder_name
            )
            self.client.report_job_status(job_id, "removed", None)
            if removed:
                logger.info("Job %s removed %s/%s", job_id, car_id, skin_folder_name)
            else:
                logger.info(
                    "Job %s remove completed (%s/%s was already absent)",
                    job_id,
                    car_id,
                    skin_folder_name,
                )
            return "removed"
        except (SafetyError, OSError) as exc:
            logger.error("Remove job %s failed: %s", job_id, exc)
            self._safe_report_failed(job_id, str(exc))
            return "failed"

    def drain_pending_jobs(self, max_jobs: int = 50) -> int:
        """Pull and execute pending jobs until 204 No Content or ``max_jobs`` reached."""
        processed = 0
        seen_job_ids: set[str] = set()
        while processed < max_jobs:
            job = self.client.get_next_job()
            if job is None:
                break
            job_id = str(job.get("id", ""))
            if job_id and job_id in seen_job_ids:
                logger.warning("Server returned duplicate job id %s in same cycle; stopping drain.", job_id)
                break
            if job_id:
                seen_job_ids.add(job_id)
            self.process_job(job)
            processed += 1
        return processed

    def run_once(self, max_jobs: int = 50) -> int:
        """Run startup check, single heartbeat, and drain any queued jobs."""
        self.startup_check()
        self.send_heartbeat()
        return self.drain_pending_jobs(max_jobs=max_jobs)

    def run_forever(self, stop_event: Optional[threading.Event] = None) -> None:
        """Poll Master Box continuously with heartbeats and exponential backoff on outages."""
        stop = stop_event or threading.Event()
        self.startup_check()

        failure_count = 0
        last_heartbeat_at = 0.0

        while not stop.is_set():
            now = time.monotonic()
            try:
                if now - last_heartbeat_at >= self.config.heartbeat_interval_seconds:
                    self.send_heartbeat()
                    last_heartbeat_at = time.monotonic()

                self.drain_pending_jobs()
                failure_count = 0
                stop.wait(self.config.poll_interval_seconds)
            except RigAuthError as exc:
                failure_count += 1
                delay = compute_backoff_seconds(
                    failure_count,
                    max(self.config.poll_interval_seconds, 5.0),
                    self.config.max_backoff_seconds,
                )
                logger.error("%s. Retrying in %.1fs", exc, delay)
                stop.wait(delay)
            except (requests.RequestException, MasterClientError) as exc:
                failure_count += 1
                delay = compute_backoff_seconds(
                    failure_count,
                    self.config.poll_interval_seconds,
                    self.config.max_backoff_seconds,
                )
                logger.warning(
                    "Master Box unreachable or returned error (%s). Backoff retry in %.1fs (attempt %d)",
                    exc,
                    delay,
                    failure_count,
                )
                stop.wait(delay)


def load_config_from_env(args: Optional[argparse.Namespace] = None) -> RigAgentConfig:
    """Load RigAgentConfig from environment variables (via python-dotenv) and CLI overrides."""
    env_file = getattr(args, "env_file", None) if args else None
    if env_file:
        load_dotenv(env_file, override=False)
    else:
        load_dotenv(override=False)

    master_url = (
        (getattr(args, "master_url", None) if args else None)
        or os.environ.get("MASTER_URL", "")
    ).strip()
    rig_token = (
        (getattr(args, "rig_token", None) if args else None)
        or os.environ.get("RIG_TOKEN", "")
    ).strip()
    ac_cars_raw = (
        (getattr(args, "ac_cars_dir", None) if args else None)
        or os.environ.get("AC_CARS_DIR", "")
    ).strip()

    missing = []
    if not master_url:
        missing.append("MASTER_URL")
    if not rig_token:
        missing.append("RIG_TOKEN")
    if not ac_cars_raw:
        missing.append("AC_CARS_DIR")
    if missing:
        raise ValueError(
            f"Missing required configuration: {', '.join(missing)}. Set via environment/.env or CLI flags."
        )

    poll_interval = float(
        (getattr(args, "poll_interval", None) if args else None)
        or os.environ.get("POLL_INTERVAL_SECONDS", "2.0")
    )
    heartbeat_interval = float(
        (getattr(args, "heartbeat_interval", None) if args else None)
        or os.environ.get("HEARTBEAT_INTERVAL_SECONDS", "10.0")
    )
    max_backoff = float(
        (getattr(args, "max_backoff", None) if args else None)
        or os.environ.get("MAX_BACKOFF_SECONDS", "60.0")
    )
    request_timeout = float(
        (getattr(args, "timeout", None) if args else None)
        or os.environ.get("REQUEST_TIMEOUT_SECONDS", "30.0")
    )
    ca_bundle = (
        (getattr(args, "ca_bundle", None) if args else None)
        or os.environ.get("CA_BUNDLE")
    )
    ssl_verify = _parse_ssl_verify(ca_bundle, os.environ.get("SSL_VERIFY"))

    return RigAgentConfig(
        master_url=master_url,
        rig_token=rig_token,
        ac_cars_dir=Path(ac_cars_raw),
        poll_interval_seconds=poll_interval,
        heartbeat_interval_seconds=heartbeat_interval,
        max_backoff_seconds=max_backoff,
        request_timeout_seconds=request_timeout,
        ssl_verify=ssl_verify,
    )


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="rig_agent",
        description="Outbound-only Assetto Corsa multi-rig livery sync agent.",
    )
    parser.add_argument("--once", action="store_true", help="Run one heartbeat + job drain cycle and exit.")
    parser.add_argument("--env-file", help="Path to .env file to load.")
    parser.add_argument("--master-url", help="Master Box base URL (overrides MASTER_URL).")
    parser.add_argument("--rig-token", help="Per-rig Bearer token (overrides RIG_TOKEN).")
    parser.add_argument("--ac-cars-dir", help="Assetto Corsa content/cars path (overrides AC_CARS_DIR).")
    parser.add_argument("--poll-interval", type=float, help="Job polling interval in seconds.")
    parser.add_argument("--heartbeat-interval", type=float, help="Heartbeat interval in seconds.")
    parser.add_argument("--max-backoff", type=float, help="Max backoff delay in seconds.")
    parser.add_argument("--timeout", type=float, help="HTTP request timeout in seconds.")
    parser.add_argument("--ca-bundle", help="Optional CA bundle path for TLS verification.")
    parser.add_argument("--log-level", default=os.environ.get("LOG_LEVEL", "INFO"), help="Logging level.")
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=getattr(logging, str(args.log_level).upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    try:
        config = load_config_from_env(args)
    except ValueError as exc:
        logger.error("%s", exc)
        return 2

    agent = RigSyncAgent(config)
    if args.once:
        try:
            count = agent.run_once()
            logger.info("Single-shot sync complete (%d job(s) processed).", count)
            return 0
        except (requests.RequestException, MasterClientError, OSError) as exc:
            logger.error("Single-shot sync failed: %s", exc)
            return 1

    stop_event = threading.Event()

    def _handle_signal(signum: int, _frame: Any) -> None:
        logger.info("Received signal %s; shutting down rig_agent.", signum)
        stop_event.set()

    for sig_name in ("SIGINT", "SIGTERM"):
        sig = getattr(signal, sig_name, None)
        if sig is not None:
            try:
                signal.signal(sig, _handle_signal)
            except ValueError:
                pass

    agent.run_forever(stop_event=stop_event)
    return 0


if __name__ == "__main__":
    sys.exit(main())
