"""Filesystem, identifier, SHA-256, and zip-slip safety primitives for rig_agent."""

from __future__ import annotations

import hashlib
import ntpath
import os
import re
import shutil
import stat
import tempfile
import uuid
import zipfile
from pathlib import Path, PurePosixPath
from typing import Optional

SAFE_IDENT_RE = re.compile(r"[a-z0-9_]+", re.ASCII)
SAFE_SHA256_RE = re.compile(r"[0-9a-f]{64}", re.ASCII)
SAFE_JOB_ID_RE = re.compile(r"[^A-Za-z0-9_-]", re.ASCII)

LIVERY_SHA_FILENAME = ".livery_sha256"
CHUNK_SIZE = 65536
MAX_UNCOMPRESSED_BYTES = 2 * 1024 * 1024 * 1024  # 2 GiB sanity cap


class SafetyError(ValueError):
    """Raised when a path, identifier, hash, or zip archive fails safety validation."""


def validate_identifier(value: object, field_name: str) -> str:
    """Enforce ``^[a-z0-9_]+$`` on car_id and skin_folder_name."""
    if not isinstance(value, str) or not SAFE_IDENT_RE.fullmatch(value):
        raise SafetyError(
            f"Invalid {field_name}: {value!r} must match ^[a-z0-9_]+$."
        )
    return value


def validate_sha256(value: object, field_name: str = "zip_sha256") -> str:
    """Validate and normalize a 64-character lowercase hex SHA-256 digest."""
    if not isinstance(value, str):
        raise SafetyError(f"Invalid {field_name}: expected hex string.")
    normalized = value.strip().lower()
    if not SAFE_SHA256_RE.fullmatch(normalized):
        raise SafetyError(
            f"Invalid {field_name}: must be a 64-character hex SHA-256 digest."
        )
    return normalized


def _ensure_not_symlink(path: Path, label: str) -> None:
    if path.is_symlink():
        raise SafetyError(f"Refusing to traverse symlink for {label}: {path}")


def resolve_skin_target(
    ac_cars_dir: Path, car_id: str, skin_folder_name: str
) -> tuple[Path, Path]:
    """Validate identifiers and return ``(skins_dir, target_skin_dir)`` safely."""
    clean_car = validate_identifier(car_id, "car_id")
    clean_skin = validate_identifier(skin_folder_name, "skin_folder_name")

    root = Path(ac_cars_dir)
    _ensure_not_symlink(root, "AC_CARS_DIR")
    root_resolved = root.resolve()

    car_dir = root / clean_car
    _ensure_not_symlink(car_dir, "car_id directory")

    skins_dir = car_dir / "skins"
    _ensure_not_symlink(skins_dir, "skins directory")

    target_dir = skins_dir / clean_skin
    _ensure_not_symlink(target_dir, "target skin directory")

    # Verify lexical/resolved containment inside AC_CARS_DIR/<car_id>/skins/
    skins_resolved = skins_dir.resolve()
    target_resolved = target_dir.resolve()
    if not skins_resolved.is_relative_to(root_resolved):
        raise SafetyError(f"Resolved skins directory escaped AC_CARS_DIR: {skins_resolved}")
    if target_resolved.parent != skins_resolved:
        raise SafetyError(
            f"Resolved target skin directory escaped skins folder: {target_resolved}"
        )

    return skins_dir, target_dir


def check_ac_cars_dir_writable(ac_cars_dir: Path) -> tuple[bool, Optional[str]]:
    """Verify AC_CARS_DIR exists, is a directory, and allows creating/deleting files."""
    path = Path(ac_cars_dir)
    if not path.exists():
        return False, f"AC_CARS_DIR does not exist: {path}"
    if not path.is_dir():
        return False, f"AC_CARS_DIR is not a directory: {path}"

    probe_path: Optional[Path] = None
    try:
        fd, raw_name = tempfile.mkstemp(prefix=".rig_agent_write_probe_", dir=str(path))
        probe_path = Path(raw_name)
        os.write(fd, b"ok")
        os.close(fd)
        probe_path.unlink()
        return True, None
    except OSError as exc:
        if probe_path is not None:
            try:
                probe_path.unlink(missing_ok=True)
            except OSError:
                pass
        return False, f"AC_CARS_DIR is not writable ({path}): {exc}"


def read_installed_sha256(skin_dir: Path) -> Optional[str]:
    """Read and validate ``.livery_sha256`` from a skin folder if present."""
    if not skin_dir.exists() or skin_dir.is_symlink() or not skin_dir.is_dir():
        return None
    marker = skin_dir / LIVERY_SHA_FILENAME
    if not marker.exists() or marker.is_symlink() or not marker.is_file():
        return None
    try:
        raw = marker.read_text(encoding="utf-8")
        return validate_sha256(raw, LIVERY_SHA_FILENAME)
    except (OSError, SafetyError):
        return None


def scan_installed_skins(ac_cars_dir: Path) -> list[dict[str, str]]:
    """Discover installed skins with ``.livery_sha256`` under ``<ac_cars_dir>/<car_id>/skins/``."""
    root = Path(ac_cars_dir)
    if not root.exists() or not root.is_dir():
        return []

    installed: list[dict[str, str]] = []
    try:
        car_entries = sorted(root.iterdir(), key=lambda p: p.name)
    except OSError:
        return []

    for car_dir in car_entries:
        if car_dir.is_symlink() or not car_dir.is_dir():
            continue
        car_id = car_dir.name
        if not SAFE_IDENT_RE.fullmatch(car_id):
            continue
        skins_dir = car_dir / "skins"
        if not skins_dir.exists() or skins_dir.is_symlink() or not skins_dir.is_dir():
            continue
        try:
            skin_entries = sorted(skins_dir.iterdir(), key=lambda p: p.name)
        except OSError:
            continue
        for skin_dir in skin_entries:
            if skin_dir.is_symlink() or not skin_dir.is_dir():
                continue
            skin_name = skin_dir.name
            if skin_name.startswith(".") or skin_name.startswith("_tmp_") or skin_name.startswith("_old_"):
                continue
            if not SAFE_IDENT_RE.fullmatch(skin_name):
                continue
            sha = read_installed_sha256(skin_dir)
            if sha is not None:
                installed.append(
                    {
                        "car_id": car_id,
                        "skin_folder_name": skin_name,
                        "zip_sha256": sha,
                    }
                )
    return installed


def compute_file_sha256(path: Path) -> str:
    """Compute lowercase SHA-256 hex digest of a file in chunks."""
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(CHUNK_SIZE)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest().lower()


def validate_zip_entry_path(raw_name: str, is_dir: bool) -> PurePosixPath:
    """Validate one zip member filename against zip-slip and Windows/POSIX path tricks."""
    if not raw_name:
        raise SafetyError("Zip archive contains an empty entry path.")
    if "\x00" in raw_name:
        raise SafetyError(f"Zip entry contains null byte: {raw_name!r}")
    if raw_name.startswith("/") or raw_name.startswith("\\"):
        raise SafetyError(f"Zip entry uses a leading slash: {raw_name!r}")
    if ":" in raw_name or ntpath.splitdrive(raw_name)[0]:
        raise SafetyError(f"Zip entry contains a drive letter or colon: {raw_name!r}")

    parts = [part for part in re.split(r"[/\\]+", raw_name) if part != ""]
    if any(part == ".." for part in parts):
        raise SafetyError(f"Zip entry contains parent traversal '..': {raw_name!r}")

    clean_parts = [part for part in parts if part != "."]
    if not clean_parts:
        if is_dir:
            return PurePosixPath(".")
        raise SafetyError(f"Zip entry resolves to an empty filename: {raw_name!r}")

    return PurePosixPath(*clean_parts)


def validate_zip_entries(
    zf: zipfile.ZipFile, max_uncompressed_bytes: int = MAX_UNCOMPRESSED_BYTES
) -> list[tuple[zipfile.ZipInfo, PurePosixPath]]:
    """Inspect all entries in a ZipFile and reject symlinks, traversal, or oversize archives."""
    validated: list[tuple[zipfile.ZipInfo, PurePosixPath]] = []
    total_size = 0

    for info in zf.infolist():
        unix_mode = (info.external_attr >> 16) & 0o170000
        if stat.S_ISLNK(unix_mode):
            raise SafetyError(f"Zip archive contains a symlink entry: {info.filename!r}")
        if unix_mode != 0 and not (stat.S_ISREG(unix_mode) or stat.S_ISDIR(unix_mode)):
            raise SafetyError(
                f"Zip archive contains unsupported special file mode {oct(unix_mode)}: {info.filename!r}"
            )
        # Windows FILE_ATTRIBUTE_REPARSE_POINT (0x0400) when created by Windows tools
        if (info.external_attr & 0xFFFF) & 0x0400:
            raise SafetyError(
                f"Zip archive contains a Windows reparse point/symlink: {info.filename!r}"
            )

        rel_path = validate_zip_entry_path(info.filename, info.is_dir())
        if info.file_size < 0:
            raise SafetyError(f"Zip entry has negative size: {info.filename!r}")
        total_size += info.file_size
        if total_size > max_uncompressed_bytes:
            raise SafetyError(
                f"Zip archive exceeds max uncompressed size ({max_uncompressed_bytes} bytes)."
            )
        validated.append((info, rel_path))

    return validated


def atomic_extract_skin(
    zip_path: Path,
    ac_cars_dir: Path,
    car_id: str,
    skin_folder_name: str,
    expected_sha256: str,
    job_id: str,
) -> Path:
    """Verify SHA-256 and zip entries, extract to ``_tmp_<job_id>``, write ``.livery_sha256``, and atomically replace."""
    expected = validate_sha256(expected_sha256, "expected_sha256")
    actual = compute_file_sha256(zip_path)
    if actual != expected:
        raise SafetyError(
            f"Downloaded zip SHA-256 mismatch: expected {expected}, got {actual}."
        )

    skins_dir, target_dir = resolve_skin_target(ac_cars_dir, car_id, skin_folder_name)
    skins_dir.mkdir(parents=True, exist_ok=True)

    safe_job = SAFE_JOB_ID_RE.sub("_", str(job_id)).strip("_")[:48] or "job"
    tmp_dir = skins_dir / f"_tmp_{safe_job}_{uuid.uuid4().hex[:8]}"
    backup_dir: Optional[Path] = None

    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            entries = validate_zip_entries(zf)
            tmp_dir.mkdir(parents=True, exist_ok=False)
            tmp_resolved = tmp_dir.resolve()

            for info, rel_path in entries:
                if rel_path == PurePosixPath("."):
                    continue
                dest_path = tmp_dir.joinpath(*rel_path.parts)
                dest_resolved = dest_path.resolve()
                if not dest_resolved.is_relative_to(tmp_resolved):
                    raise SafetyError(
                        f"Zip entry escaped staging directory: {info.filename!r}"
                    )

                if info.is_dir():
                    dest_path.mkdir(parents=True, exist_ok=True)
                    continue

                # Skip archive-supplied .livery_sha256; we write the verified digest ourselves.
                if rel_path == PurePosixPath(LIVERY_SHA_FILENAME):
                    continue

                dest_path.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info, "r") as src, dest_path.open("wb") as dst:
                    shutil.copyfileobj(src, dst, length=CHUNK_SIZE)

        # Write authoritative .livery_sha256 marker inside staging directory before swap
        (tmp_dir / LIVERY_SHA_FILENAME).write_text(f"{expected}\n", encoding="utf-8")

        # Swap into place: move existing folder aside so rollback is possible if os.replace fails
        if target_dir.exists() or target_dir.is_symlink():
            _ensure_not_symlink(target_dir, "existing target skin directory")
            backup_dir = skins_dir / f"_old_{safe_job}_{uuid.uuid4().hex[:8]}"
            os.replace(target_dir, backup_dir)

        try:
            os.replace(tmp_dir, target_dir)
        except Exception:
            if backup_dir is not None and backup_dir.exists() and not target_dir.exists():
                try:
                    os.replace(backup_dir, target_dir)
                except OSError:
                    pass
            raise

        if backup_dir is not None and backup_dir.exists():
            shutil.rmtree(backup_dir, ignore_errors=True)

        return target_dir
    finally:
        if tmp_dir.exists():
            shutil.rmtree(tmp_dir, ignore_errors=True)


def safe_remove_skin(ac_cars_dir: Path, car_id: str, skin_folder_name: str) -> bool:
    """Safely remove only the validated skin directory inside ``<AC_CARS_DIR>/<car_id>/skins/``."""
    skins_dir, target_dir = resolve_skin_target(ac_cars_dir, car_id, skin_folder_name)
    if target_dir.is_symlink():
        raise SafetyError(f"Refusing to remove symlinked skin folder: {target_dir}")
    if not target_dir.exists():
        return False
    if not target_dir.is_dir():
        raise SafetyError(f"Target skin path is not a directory: {target_dir}")
    if target_dir.resolve().parent != skins_dir.resolve():
        raise SafetyError(f"Target skin path is not directly inside {skins_dir}: {target_dir}")
    shutil.rmtree(target_dir)
    return True
