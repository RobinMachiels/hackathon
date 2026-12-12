"""Unit and in-process HTTP integration tests for hackathon/src/rig_agent."""

from __future__ import annotations

import hashlib
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.parse
import zipfile
from pathlib import Path
from typing import Any, Optional
from unittest import mock

import requests
from requests.adapters import BaseAdapter

HACKATHON_ROOT = Path(__file__).resolve().parents[1]
if str(HACKATHON_ROOT) not in sys.path:
    sys.path.insert(0, str(HACKATHON_ROOT))

from src.rig_agent.rig_agent import (  # noqa: E402
    MasterClient,
    RigAgentConfig,
    RigSyncAgent,
    compute_backoff_seconds,
    main as rig_agent_main,
    normalize_base_origin,
    validate_download_path,
)
from src.rig_agent.safety import (  # noqa: E402
    LIVERY_SHA_FILENAME,
    SafetyError,
    atomic_extract_skin,
    check_ac_cars_dir_writable,
    safe_remove_skin,
    scan_installed_skins,
    validate_identifier,
    validate_zip_entries,
)


def make_skin_zip_bytes(
    files: dict[str, bytes],
    extra_entries: Optional[list[tuple[zipfile.ZipInfo, bytes]]] = None,
) -> tuple[bytes, str]:
    """Build an in-memory zip archive and return ``(zip_bytes, sha256_hex)``."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, content in files.items():
            zf.writestr(name, content)
        for info, content in extra_entries or []:
            zf.writestr(info, content)
    data = buf.getvalue()
    return data, hashlib.sha256(data).hexdigest().lower()


class _FakeMasterState:
    def __init__(self, expected_token: str) -> None:
        self.expected_token = expected_token
        self.heartbeats: list[dict[str, Any]] = []
        self.jobs: list[dict[str, Any]] = []
        self.status_updates: list[dict[str, Any]] = []
        self.zips: dict[str, tuple[bytes, Optional[str]]] = {}
        self.download_requests: list[dict[str, Any]] = []
        self.auth_headers_seen: list[str] = []
        self.urls_seen: list[str] = []
        self.fail_with_connection_error: bool = False


class _InProcessMasterAdapter(BaseAdapter):
    """Requests BaseAdapter routing MasterClient HTTP calls to an in-memory Master Box state."""

    def __init__(self, state: _FakeMasterState) -> None:
        super().__init__()
        self.state = state

    def _build_response(
        self,
        request: requests.PreparedRequest,
        status_code: int,
        body: bytes = b"",
        headers: Optional[dict[str, str]] = None,
    ) -> requests.Response:
        resp = requests.Response()
        resp.status_code = status_code
        resp.url = request.url or ""
        resp.request = request
        resp.headers.update(headers or {})
        resp.raw = io.BytesIO(body)
        resp._content = body if headers and headers.get("Content-Type") != "application/zip" else False  # type: ignore[assignment]
        if status_code == 204 or not body:
            resp._content = b""
        return resp

    def send(
        self,
        request: requests.PreparedRequest,
        stream: bool = False,
        timeout: Any = None,
        verify: Any = True,
        cert: Any = None,
        proxies: Any = None,
    ) -> requests.Response:
        if self.state.fail_with_connection_error:
            raise requests.ConnectionError("Simulated Master Box unreachable", request=request)

        auth = request.headers.get("Authorization", "")
        self.state.auth_headers_seen.append(auth)
        self.state.urls_seen.append(request.url or "")

        if auth != f"Bearer {self.state.expected_token}":
            return self._build_response(
                request,
                401,
                b'{"detail":"unauthorized"}',
                {"Content-Type": "application/json"},
            )

        parsed = urllib.parse.urlsplit(request.url or "")
        path = parsed.path

        if request.method == "POST":
            raw_body = request.body
            if isinstance(raw_body, bytes):
                body = json.loads(raw_body.decode("utf-8"))
            elif isinstance(raw_body, str):
                body = json.loads(raw_body)
            else:
                body = {}

            if path == "/api/v1/rig-agent/heartbeat":
                self.state.heartbeats.append(body)
                return self._build_response(
                    request,
                    200,
                    json.dumps(
                        {
                            "server_time": "2026-12-12T00:00:00Z",
                            "pending_jobs": len(self.state.jobs),
                        }
                    ).encode("utf-8"),
                    {"Content-Type": "application/json"},
                )

            if path.startswith("/api/v1/rig-agent/jobs/") and path.endswith("/status"):
                job_id = path.split("/")[5]
                self.state.status_updates.append({"job_id": job_id, **body})
                return self._build_response(
                    request,
                    200,
                    b'{"ok": true}',
                    {"Content-Type": "application/json"},
                )

        if request.method == "GET":
            if path == "/api/v1/rig-agent/jobs/next":
                if not self.state.jobs:
                    return self._build_response(request, 204)
                job = self.state.jobs.pop(0)
                return self._build_response(
                    request,
                    200,
                    json.dumps({"job": job}).encode("utf-8"),
                    {"Content-Type": "application/json"},
                )

            if path.startswith("/api/v1/rig-agent/liveries/") and path.endswith("/skin.zip"):
                livery_id = path.split("/")[5]
                self.state.download_requests.append({"livery_id": livery_id, "path": path})
                entry = self.state.zips.get(livery_id)
                if entry is None:
                    return self._build_response(request, 404)
                zip_bytes, header_sha = entry
                headers = {"Content-Type": "application/zip"}
                if header_sha is not None:
                    headers["X-Content-SHA256"] = header_sha
                return self._build_response(request, 200, zip_bytes, headers)

        return self._build_response(request, 404)

    def close(self) -> None:
        return


class SafetyValidationTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.ac_cars_dir = Path(self._tmp.name) / "cars"
        self.ac_cars_dir.mkdir(parents=True)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_identifier_regex_enforced(self) -> None:
        self.assertEqual(validate_identifier("abarth500", "car_id"), "abarth500")
        self.assertEqual(
            validate_identifier("spotify_racing_01", "skin_folder_name"),
            "spotify_racing_01",
        )

        bad_values = [
            "",
            "../abarth500",
            "abarth/500",
            "abarth\\500",
            "Abarth500",
            "spotify-racing",
            "spotify racing",
            "abarth500\n",
            "..",
            ".",
        ]
        for bad in bad_values:
            with self.assertRaises(SafetyError, msg=f"Should reject {bad!r}"):
                validate_identifier(bad, "car_id")

    def test_zip_slip_and_symlink_rejection(self) -> None:
        bad_names = [
            "../evil.dds",
            "sub/../../evil.dds",
            "sub\\..\\..\\evil.dds",
            "/etc/passwd",
            "\\Windows\\System32\\evil.dll",
            "C:\\evil.dds",
            "C:evil.dds",
            "skin.dds:ads",
        ]
        for bad_name in bad_names:
            zip_bytes, sha = make_skin_zip_bytes({bad_name: b"bad"})
            zip_path = Path(self._tmp.name) / "bad.zip"
            zip_path.write_bytes(zip_bytes)
            with self.assertRaises(SafetyError, msg=f"Should reject zip entry {bad_name!r}"):
                atomic_extract_skin(
                    zip_path=zip_path,
                    ac_cars_dir=self.ac_cars_dir,
                    car_id="abarth500",
                    skin_folder_name="bad_skin",
                    expected_sha256=sha,
                    job_id="job_bad_path",
                )
            self.assertFalse(
                (self.ac_cars_dir / "abarth500" / "skins" / "bad_skin").exists()
            )

        # Symlink inside zip (Unix S_IFLNK in external_attr)
        symlink_info = zipfile.ZipInfo("evil_link")
        symlink_info.external_attr = (stat.S_IFLNK | 0o777) << 16
        sym_bytes, sym_sha = make_skin_zip_bytes(
            {"SkinBase_DEFAULT.dds": b"ok"},
            extra_entries=[(symlink_info, b"/etc/passwd")],
        )
        sym_zip = Path(self._tmp.name) / "sym.zip"
        sym_zip.write_bytes(sym_bytes)
        with self.assertRaises(SafetyError):
            atomic_extract_skin(
                zip_path=sym_zip,
                ac_cars_dir=self.ac_cars_dir,
                car_id="abarth500",
                skin_folder_name="sym_skin",
                expected_sha256=sym_sha,
                job_id="job_sym",
            )

        # Windows reparse point attribute (0x0400)
        reparse_info = zipfile.ZipInfo("win_link")
        reparse_info.external_attr = 0x0400
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr(reparse_info, b"target")
        with zipfile.ZipFile(io.BytesIO(buf.getvalue()), "r") as zf:
            with self.assertRaises(SafetyError):
                validate_zip_entries(zf)

    def test_atomic_extract_writes_marker_and_cleans_stale_files(self) -> None:
        skin_dir = self.ac_cars_dir / "abarth500" / "skins" / "spotify_racing"
        skin_dir.mkdir(parents=True)
        (skin_dir / "old_obsolete.dds").write_bytes(b"stale")

        zip_bytes, sha = make_skin_zip_bytes(
            {
                "SkinBase_DEFAULT.dds": b"DDS_NEW_DATA",
                "preview.jpg": b"JPG_DATA",
                "ui_skin.json": b'{"skinname":"Spotify Racing"}',
            }
        )
        zip_path = Path(self._tmp.name) / "spotify.zip"
        zip_path.write_bytes(zip_bytes)

        installed_path = atomic_extract_skin(
            zip_path=zip_path,
            ac_cars_dir=self.ac_cars_dir,
            car_id="abarth500",
            skin_folder_name="spotify_racing",
            expected_sha256=sha,
            job_id="job-123",
        )

        self.assertEqual(installed_path, skin_dir)
        self.assertEqual((skin_dir / "SkinBase_DEFAULT.dds").read_bytes(), b"DDS_NEW_DATA")
        self.assertEqual((skin_dir / "preview.jpg").read_bytes(), b"JPG_DATA")
        self.assertEqual(
            (skin_dir / LIVERY_SHA_FILENAME).read_text(encoding="utf-8").strip(), sha
        )
        self.assertFalse((skin_dir / "old_obsolete.dds").exists())

        skins_parent = self.ac_cars_dir / "abarth500" / "skins"
        children = [p.name for p in skins_parent.iterdir()]
        self.assertEqual(children, ["spotify_racing"])

    def test_atomic_extract_rolls_back_on_replace_failure(self) -> None:
        skin_dir = self.ac_cars_dir / "abarth500" / "skins" / "spotify_racing"
        skin_dir.mkdir(parents=True)
        (skin_dir / "keep.dds").write_bytes(b"ORIGINAL")

        zip_bytes, sha = make_skin_zip_bytes({"SkinBase_DEFAULT.dds": b"NEW"})
        zip_path = Path(self._tmp.name) / "new.zip"
        zip_path.write_bytes(zip_bytes)

        real_replace = os.replace
        calls = 0

        def flaky_replace(src: Any, dst: Any) -> None:
            nonlocal calls
            calls += 1
            if calls == 2:
                raise OSError("Simulated replace failure")
            real_replace(src, dst)

        with mock.patch("src.rig_agent.safety.os.replace", side_effect=flaky_replace):
            with self.assertRaises(OSError):
                atomic_extract_skin(
                    zip_path=zip_path,
                    ac_cars_dir=self.ac_cars_dir,
                    car_id="abarth500",
                    skin_folder_name="spotify_racing",
                    expected_sha256=sha,
                    job_id="job-rollback",
                )

        self.assertTrue((skin_dir / "keep.dds").exists())
        self.assertEqual((skin_dir / "keep.dds").read_bytes(), b"ORIGINAL")
        skins_parent = self.ac_cars_dir / "abarth500" / "skins"
        self.assertFalse(any(p.name.startswith("_tmp_") for p in skins_parent.iterdir()))

    def test_safe_remove_skin_and_symlink_guard(self) -> None:
        skins_dir = self.ac_cars_dir / "abarth500" / "skins"
        target = skins_dir / "spotify_racing"
        sibling = skins_dir / "black_red"
        target.mkdir(parents=True)
        sibling.mkdir(parents=True)
        (target / "SkinBase_DEFAULT.dds").write_bytes(b"data")
        (sibling / "SkinBase_DEFAULT.dds").write_bytes(b"keep")

        self.assertTrue(safe_remove_skin(self.ac_cars_dir, "abarth500", "spotify_racing"))
        self.assertFalse(target.exists())
        self.assertTrue(sibling.exists())

        # Idempotent remove when absent
        self.assertFalse(safe_remove_skin(self.ac_cars_dir, "abarth500", "spotify_racing"))

        # Symlink target must be rejected and external dir untouched
        external_dir = Path(self._tmp.name) / "external_keep"
        external_dir.mkdir()
        (external_dir / "secret.txt").write_text("do not delete", encoding="utf-8")
        symlink_skin = skins_dir / "linked_skin"
        symlink_skin.symlink_to(external_dir, target_is_directory=True)

        with self.assertRaises(SafetyError):
            safe_remove_skin(self.ac_cars_dir, "abarth500", "linked_skin")
        self.assertTrue((external_dir / "secret.txt").exists())

    def test_scan_installed_skins_ignores_tmp_and_invalid_dirs(self) -> None:
        skins_dir = self.ac_cars_dir / "abarth500" / "skins"
        valid = skins_dir / "spotify_racing"
        tmp_dir = skins_dir / "_tmp_job1_abcd"
        old_dir = skins_dir / "_old_job1_abcd"
        hidden_dir = skins_dir / ".hidden"
        for d in (valid, tmp_dir, old_dir, hidden_dir):
            d.mkdir(parents=True)
            (d / LIVERY_SHA_FILENAME).write_text(("a" * 64) + "\n", encoding="utf-8")

        self.assertEqual(
            scan_installed_skins(self.ac_cars_dir),
            [{"car_id": "abarth500", "skin_folder_name": "spotify_racing", "zip_sha256": "a" * 64}],
        )

    def test_write_permission_check_and_url_helpers(self) -> None:
        ok, err = check_ac_cars_dir_writable(self.ac_cars_dir)
        self.assertTrue(ok)
        self.assertIsNone(err)

        missing_ok, missing_err = check_ac_cars_dir_writable(self.ac_cars_dir / "nonexistent")
        self.assertFalse(missing_ok)
        self.assertIn("does not exist", missing_err or "")

        if os.name != "nt" and os.geteuid() != 0:
            ro_dir = Path(self._tmp.name) / "ro_cars"
            ro_dir.mkdir()
            ro_dir.chmod(0o555)
            try:
                ro_ok, ro_err = check_ac_cars_dir_writable(ro_dir)
                self.assertFalse(ro_ok)
                self.assertIn("not writable", ro_err or "")
            finally:
                ro_dir.chmod(0o755)

        self.assertEqual(
            normalize_base_origin("https://192.168.1.10/api/v1/"),
            "https://192.168.1.10",
        )
        self.assertEqual(
            normalize_base_origin("http://127.0.0.1:8000"),
            "http://127.0.0.1:8000",
        )
        self.assertEqual(
            validate_download_path("/api/v1/rig-agent/liveries/abc/skin.zip"),
            "/api/v1/rig-agent/liveries/abc/skin.zip",
        )
        for bad_path in (
            "https://evil.example/skin.zip",
            "/api/v1/rig-agent/liveries/abc/skin.zip?token=secret",
            "/api/v1/other/path",
            "/api/v1/rig-agent/../secret",
        ):
            with self.assertRaises(SafetyError):
                validate_download_path(bad_path)

        d1 = compute_backoff_seconds(1, 2.0, 60.0, jitter_ratio=0.0)
        d2 = compute_backoff_seconds(2, 2.0, 60.0, jitter_ratio=0.0)
        d3 = compute_backoff_seconds(3, 2.0, 60.0, jitter_ratio=0.0)
        d10 = compute_backoff_seconds(10, 2.0, 60.0, jitter_ratio=0.0)
        self.assertEqual((d1, d2, d3, d10), (2.0, 4.0, 8.0, 60.0))


class RigAgentEndToEndTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.ac_cars_dir = Path(self._tmp.name) / "cars"
        self.ac_cars_dir.mkdir(parents=True)
        self.token = "rig_test_token_12345"
        self.state = _FakeMasterState(self.token)
        self.master_url = "https://master.local"

        session = requests.Session()
        adapter = _InProcessMasterAdapter(self.state)
        session.mount("https://", adapter)
        session.mount("http://", adapter)

        self.config = RigAgentConfig(
            master_url=self.master_url,
            rig_token=self.token,
            ac_cars_dir=self.ac_cars_dir,
            poll_interval_seconds=0.05,
            heartbeat_interval_seconds=1.0,
            max_backoff_seconds=0.2,
        )
        self.client = MasterClient(
            base_origin=self.master_url,
            rig_token=self.token,
            session=session,
        )
        self.agent = RigSyncAgent(self.config, client=self.client)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_atomic_install_heartbeat_and_bearer_auth(self) -> None:
        zip_bytes, sha = make_skin_zip_bytes(
            {
                "SkinBase_DEFAULT.dds": b"DDS_PAYLOAD",
                "preview.jpg": b"PREVIEW",
                "ui_skin.json": b'{"skinname":"Spotify Racing"}',
            }
        )
        self.state.zips["liv-1"] = (zip_bytes, sha)
        self.state.jobs.append(
            {
                "id": "job-1",
                "action": "install",
                "car_id": "abarth500",
                "skin_folder_name": "spotify_racing",
                "livery_id": "liv-1",
                "zip_sha256": sha,
                "download_path": "/api/v1/rig-agent/liveries/liv-1/skin.zip",
            }
        )

        processed = self.agent.run_once()
        self.assertEqual(processed, 1)

        skin_dir = self.ac_cars_dir / "abarth500" / "skins" / "spotify_racing"
        self.assertEqual((skin_dir / "SkinBase_DEFAULT.dds").read_bytes(), b"DDS_PAYLOAD")
        self.assertEqual(
            (skin_dir / LIVERY_SHA_FILENAME).read_text(encoding="utf-8").strip(), sha
        )

        self.assertEqual(
            [(u["job_id"], u["status"]) for u in self.state.status_updates],
            [("job-1", "downloading"), ("job-1", "installed")],
        )

        # Auth strictly in Bearer header, never in URLs
        self.assertTrue(all(h == f"Bearer {self.token}" for h in self.state.auth_headers_seen))
        self.assertTrue(all(self.token not in url and "?" not in url for url in self.state.urls_seen))

        # Subsequent heartbeat reports installed_skins with zip_sha256
        self.agent.send_heartbeat()
        self.assertEqual(len(self.state.heartbeats), 2)
        self.assertTrue(self.state.heartbeats[-1]["writable_ok"])
        self.assertEqual(
            self.state.heartbeats[-1]["installed_skins"],
            [{"car_id": "abarth500", "skin_folder_name": "spotify_racing", "zip_sha256": sha}],
        )

    def test_skip_if_already_installed_skips_download(self) -> None:
        zip_bytes, sha = make_skin_zip_bytes({"SkinBase_DEFAULT.dds": b"CACHED"})
        skin_dir = self.ac_cars_dir / "abarth500" / "skins" / "spotify_racing"
        skin_dir.mkdir(parents=True)
        (skin_dir / "SkinBase_DEFAULT.dds").write_bytes(b"CACHED")
        (skin_dir / LIVERY_SHA_FILENAME).write_text(f"{sha}\n", encoding="utf-8")

        self.state.zips["liv-cached"] = (zip_bytes, sha)
        self.state.jobs.append(
            {
                "id": "job-skip",
                "action": "install",
                "car_id": "abarth500",
                "skin_folder_name": "spotify_racing",
                "livery_id": "liv-cached",
                "zip_sha256": sha,
                "download_path": "/api/v1/rig-agent/liveries/liv-cached/skin.zip",
            }
        )

        processed = self.agent.run_once()
        self.assertEqual(processed, 1)
        self.assertEqual(self.state.download_requests, [])
        self.assertEqual(
            [(u["job_id"], u["status"]) for u in self.state.status_updates],
            [("job-skip", "installed")],
        )

    def test_sha256_mismatch_and_header_mismatch_fail_cleanly(self) -> None:
        zip_bytes, real_sha = make_skin_zip_bytes(
            {"SkinBase_DEFAULT.dds": b"CORRUPT_OR_TAMPERED"}
        )
        wrong_sha = "0" * 64

        self.state.zips["liv-bad-body"] = (zip_bytes, None)
        self.state.jobs.append(
            {
                "id": "job-bad-body",
                "action": "install",
                "car_id": "abarth500",
                "skin_folder_name": "bad_body_skin",
                "livery_id": "liv-bad-body",
                "zip_sha256": wrong_sha,
                "download_path": "/api/v1/rig-agent/liveries/liv-bad-body/skin.zip",
            }
        )

        self.state.zips["liv-bad-hdr"] = (zip_bytes, "f" * 64)
        self.state.jobs.append(
            {
                "id": "job-bad-hdr",
                "action": "install",
                "car_id": "abarth500",
                "skin_folder_name": "bad_hdr_skin",
                "livery_id": "liv-bad-hdr",
                "zip_sha256": real_sha,
                "download_path": "/api/v1/rig-agent/liveries/liv-bad-hdr/skin.zip",
            }
        )

        processed = self.agent.run_once()
        self.assertEqual(processed, 2)
        self.assertFalse((self.ac_cars_dir / "abarth500" / "skins" / "bad_body_skin").exists())
        self.assertFalse((self.ac_cars_dir / "abarth500" / "skins" / "bad_hdr_skin").exists())

        failed = [u for u in self.state.status_updates if u["status"] == "failed"]
        self.assertEqual(len(failed), 2)
        self.assertIn("SHA-256 mismatch", failed[0]["error_message"])
        self.assertIn("X-Content-SHA256", failed[1]["error_message"])

    def test_remove_job_removes_only_target_skin(self) -> None:
        skins_dir = self.ac_cars_dir / "abarth500" / "skins"
        target = skins_dir / "spotify_racing"
        sibling = skins_dir / "black_red"
        target.mkdir(parents=True)
        sibling.mkdir(parents=True)
        (target / LIVERY_SHA_FILENAME).write_text("a" * 64, encoding="utf-8")
        (sibling / "SkinBase_DEFAULT.dds").write_bytes(b"KEEP_ME")

        self.state.jobs.append(
            {
                "id": "job-rm",
                "action": "remove",
                "car_id": "abarth500",
                "skin_folder_name": "spotify_racing",
                "livery_id": None,
                "zip_sha256": None,
            }
        )
        self.state.jobs.append(
            {
                "id": "job-rm-bad",
                "action": "remove",
                "car_id": "../abarth500",
                "skin_folder_name": "black_red",
                "livery_id": None,
                "zip_sha256": None,
            }
        )

        processed = self.agent.run_once()
        self.assertEqual(processed, 2)
        self.assertFalse(target.exists())
        self.assertTrue((sibling / "SkinBase_DEFAULT.dds").exists())
        self.assertEqual(
            [(u["job_id"], u["status"]) for u in self.state.status_updates],
            [("job-rm", "removed"), ("job-rm-bad", "failed")],
        )

    def test_cli_once_entrypoint_and_help_invocations(self) -> None:
        zip_bytes, sha = make_skin_zip_bytes({"SkinBase_DEFAULT.dds": b"CLI_DDS"})
        self.state.zips["liv-cli"] = (zip_bytes, sha)
        self.state.jobs.append(
            {
                "id": "job-cli",
                "action": "install",
                "car_id": "abarth500",
                "skin_folder_name": "cli_skin",
                "livery_id": "liv-cli",
                "zip_sha256": sha,
                "download_path": "/api/v1/rig-agent/liveries/liv-cli/skin.zip",
            }
        )

        real_session_cls = requests.Session

        def make_session() -> requests.Session:
            sess = real_session_cls()
            adapter = _InProcessMasterAdapter(self.state)
            sess.mount("https://", adapter)
            sess.mount("http://", adapter)
            return sess

        with mock.patch("src.rig_agent.rig_agent.requests.Session", side_effect=make_session):
            rc = rig_agent_main(
                [
                    "--once",
                    "--master-url",
                    self.master_url,
                    "--rig-token",
                    self.token,
                    "--ac-cars-dir",
                    str(self.ac_cars_dir),
                ]
            )
        self.assertEqual(rc, 0)
        self.assertEqual(
            (self.ac_cars_dir / "abarth500" / "skins" / "cli_skin" / "SkinBase_DEFAULT.dds").read_bytes(),
            b"CLI_DDS",
        )

        # Verify both package (-m src.rig_agent) and standalone script invocations start cleanly
        for cmd in (
            [sys.executable, "-m", "src.rig_agent", "--help"],
            [sys.executable, str(HACKATHON_ROOT / "src" / "rig_agent" / "rig_agent.py"), "--help"],
        ):
            proc = subprocess.run(cmd, cwd=str(HACKATHON_ROOT), capture_output=True, text=True, timeout=10)
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            self.assertIn("--once", proc.stdout)

    def test_unreachable_master_triggers_exponential_backoff_and_stops_cleanly(self) -> None:
        self.state.fail_with_connection_error = True
        stop_event = threading.Event()
        delays: list[float] = []

        def fake_wait(timeout: Optional[float] = None) -> bool:
            if timeout is not None:
                delays.append(timeout)
            if len(delays) >= 3:
                stop_event.set()
                return True
            return False

        with mock.patch.object(stop_event, "wait", side_effect=fake_wait):
            with mock.patch("src.rig_agent.rig_agent.random.uniform", return_value=1.0):
                self.agent.run_forever(stop_event=stop_event)

        self.assertEqual(delays, [0.05, 0.1, 0.2])


if __name__ == "__main__":
    unittest.main()
