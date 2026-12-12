"""CLI and library validator for Assetto Corsa skin directories.

Validates required files, DDS headers (magic, dwSize, DXT5 FourCC, mipmaps),
ui_skin.json schema, and skin.ini content.
"""

from __future__ import annotations

import argparse
import json
import struct
import sys
from pathlib import Path
from typing import Any

REQUIRED_FILES: tuple[str, ...] = (
    "SkinBase_DEFAULT.dds",
    "Plate_D.dds",
    "Plate_NM.dds",
    "ac_crew.dds",
    "MAT_plancia.dds",
    "livery.png",
    "preview.jpg",
    "ui_skin.json",
    "skin.ini",
)

REQUIRED_DDS_FILES: tuple[str, ...] = (
    "SkinBase_DEFAULT.dds",
    "Plate_D.dds",
    "Plate_NM.dds",
    "ac_crew.dds",
    "MAT_plancia.dds",
)

EXPECTED_UI_SKIN_KEYS: tuple[str, ...] = (
    "skinname",
    "drivername",
    "country",
    "team",
    "number",
    "priority",
)

DDS_MAGIC = b"DDS "
DDS_HEADER_SIZE = 124
DDS_MIN_BYTES = 128


def _record(
    checks: list[dict[str, Any]],
    errors: list[str],
    name: str,
    passed: bool,
    detail: str,
) -> None:
    checks.append({"name": name, "passed": passed, "detail": detail})
    if not passed:
        errors.append(f"{name}: {detail}")


def _validate_dds_header(dds_path: Path) -> tuple[bool, str, dict[str, Any]]:
    try:
        header = dds_path.read_bytes()[:DDS_MIN_BYTES]
    except OSError as exc:
        return False, f"Failed to read file: {exc}", {}

    if len(header) < DDS_MIN_BYTES:
        return False, f"File too small for DDS header ({len(header)} bytes < {DDS_MIN_BYTES})", {}

    magic = header[:4]
    if magic != DDS_MAGIC:
        return False, f"Invalid DDS magic {magic!r} (expected {DDS_MAGIC!r})", {}

    dw_size = struct.unpack_from("<I", header, 4)[0]
    if dw_size != DDS_HEADER_SIZE:
        return False, f"Invalid DDS dwSize={dw_size} at offset 4 (expected {DDS_HEADER_SIZE})", {}

    dw_height, dw_width = struct.unpack_from("<2I", header, 12)
    dw_mipmap_count = struct.unpack_from("<I", header, 28)[0]
    fourcc = header[84:88]

    meta = {
        "width": dw_width,
        "height": dw_height,
        "mipmap_count": dw_mipmap_count,
        "fourcc": fourcc.decode("ascii", errors="replace"),
    }
    return True, f"{dw_width}x{dw_height}, mips={dw_mipmap_count}, fourcc={meta['fourcc']!r}", meta


def verify_skin(skin_dir: str | Path) -> dict[str, Any]:
    """Validate an Assetto Corsa skin directory and return structured results."""
    path = Path(skin_dir).expanduser().resolve()
    checks: list[dict[str, Any]] = []
    errors: list[str] = []

    if not path.exists() or not path.is_dir():
        _record(checks, errors, "skin_dir_exists", False, f"Directory does not exist: {path}")
        return {
            "ok": False,
            "skin_dir": str(path),
            "checks": checks,
            "errors": errors,
        }

    _record(checks, errors, "skin_dir_exists", True, str(path))

    # 1. Required files exist and are non-empty.
    for filename in REQUIRED_FILES:
        file_path = path / filename
        if not file_path.is_file():
            _record(checks, errors, f"file:{filename}", False, "Missing file")
            continue
        size = file_path.stat().st_size
        if size <= 0:
            _record(checks, errors, f"file:{filename}", False, "File is empty (0 bytes)")
            continue
        _record(checks, errors, f"file:{filename}", True, f"{size} bytes")

    # 2. Validate DDS headers for all .dds files in the skin directory (and required DDS files).
    dds_paths = {p.name: p for p in sorted(path.glob("*.dds"))}
    for req_dds in REQUIRED_DDS_FILES:
        dds_paths.setdefault(req_dds, path / req_dds)

    skinbase_meta: dict[str, Any] = {}
    for dds_name in sorted(dds_paths):
        dds_path = dds_paths[dds_name]
        if not dds_path.is_file():
            # Already recorded as missing if required; skip header check.
            continue
        ok, detail, meta = _validate_dds_header(dds_path)
        _record(checks, errors, f"dds_header:{dds_name}", ok, detail)
        if dds_name == "SkinBase_DEFAULT.dds" and ok:
            skinbase_meta = meta

    # 3. SkinBase_DEFAULT.dds specific checks: DXT5 FourCC (offset 84:88) and mipmap count > 1 (offset 28:32).
    skinbase_path = path / "SkinBase_DEFAULT.dds"
    if skinbase_path.is_file() and skinbase_meta:
        fourcc_ok = skinbase_meta.get("fourcc") == "DXT5"
        _record(
            checks,
            errors,
            "skinbase_dxt5",
            fourcc_ok,
            f"FourCC={skinbase_meta.get('fourcc')!r} (expected 'DXT5')",
        )
        mips = int(skinbase_meta.get("mipmap_count", 0))
        mips_ok = mips > 1
        _record(
            checks,
            errors,
            "skinbase_mipmaps",
            mips_ok,
            f"dwMipMapCount={mips} (expected > 1)",
        )
    elif skinbase_path.is_file():
        _record(checks, errors, "skinbase_dxt5", False, "Skipped due to invalid DDS header")
        _record(checks, errors, "skinbase_mipmaps", False, "Skipped due to invalid DDS header")

    # 4. ui_skin.json valid JSON with expected keys.
    ui_skin_path = path / "ui_skin.json"
    if ui_skin_path.is_file():
        try:
            ui_data = json.loads(ui_skin_path.read_text(encoding="utf-8"))
            if not isinstance(ui_data, dict):
                _record(checks, errors, "ui_skin_json", False, "Root JSON value must be an object")
            else:
                missing_keys = [k for k in EXPECTED_UI_SKIN_KEYS if k not in ui_data]
                if missing_keys:
                    _record(
                        checks,
                        errors,
                        "ui_skin_json",
                        False,
                        f"Missing expected keys: {', '.join(missing_keys)}",
                    )
                else:
                    _record(
                        checks,
                        errors,
                        "ui_skin_json",
                        True,
                        f"Valid JSON with keys: {', '.join(EXPECTED_UI_SKIN_KEYS)}",
                    )
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            _record(checks, errors, "ui_skin_json", False, f"Invalid JSON: {exc}")

    # 5. skin.ini non-empty content.
    skin_ini_path = path / "skin.ini"
    if skin_ini_path.is_file():
        try:
            ini_text = skin_ini_path.read_text(encoding="utf-8", errors="replace").strip()
            ini_ok = len(ini_text) > 0
            _record(
                checks,
                errors,
                "skin_ini",
                ini_ok,
                f"{len(ini_text)} non-whitespace chars" if ini_ok else "skin.ini has no non-whitespace content",
            )
        except OSError as exc:
            _record(checks, errors, "skin_ini", False, f"Failed to read skin.ini: {exc}")

    return {
        "ok": len(errors) == 0,
        "skin_dir": str(path),
        "checks": checks,
        "errors": errors,
    }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Validate an Assetto Corsa car skin directory."
    )
    parser.add_argument(
        "skin_dir",
        help="Path to the skin folder (e.g. abarth500/abarth500/skins/black_red)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit validation report as JSON.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    report = verify_skin(args.skin_dir)

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        status_label = "PASS" if report["ok"] else "FAIL"
        print(f"[{status_label}] Skin verification for: {report['skin_dir']}")
        for check in report["checks"]:
            mark = "OK" if check["passed"] else "FAIL"
            print(f"  [{mark}] {check['name']}: {check['detail']}")
        if report["errors"]:
            print(f"\nFailed with {len(report['errors'])} error(s).")

    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
