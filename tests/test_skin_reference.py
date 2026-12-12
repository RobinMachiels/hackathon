"""Parity tests comparing compiled Abarth 500 skins against abarth500/skins/spotify."""

from __future__ import annotations

import json
import struct
from pathlib import Path

from PIL import Image

from scripts.verify_skin import verify_skin
from src.engine.compiler import compile_skin
from src.schema import LiverySpec

REPO_ROOT = Path(__file__).resolve().parents[1]
REF_CAR_DIR = REPO_ROOT / "abarth500" / "abarth500"
REF_SPOTIFY_DIR = REF_CAR_DIR / "skins" / "spotify"


def test_reference_abarth_spotify_and_texture_assets_present() -> None:
    expected_files = {
        "MAT_plancia.dds",
        "Plate_D.dds",
        "Plate_NM.dds",
        "SkinBase_DEFAULT.dds",
        "ac_crew.dds",
        "livery.png",
        "metal_detail.dds",
        "preview.jpg",
        "skin.ini",
        "ui_skin.json",
    }
    assert REF_SPOTIFY_DIR.is_dir()
    assert expected_files.issubset({p.name for p in REF_SPOTIFY_DIR.iterdir() if p.is_file()})

    report = verify_skin(REF_SPOTIFY_DIR)
    assert report["ok"] is True, report["errors"]


def test_compiled_spotify_matches_reference_formats_and_crew_ini(tmp_path: Path) -> None:
    spec = LiverySpec(
        car_id="abarth500",
        skin_folder_name="spotify_parity",
        skin_name="Spotify",
        brand_name="Spotify",
        primary_color="#121212",
        accent_color="#1DB954",
        text_color="#F5F5F5",
        plate_text="SPOTIFY",
        country_code="SE",
        country_name="Sweden",
        driver_name="Spotify Racing",
        team_name="Spotify",
        car_number="01",
    )

    result = compile_skin(spec, ac_cars_dir=tmp_path)
    out_dir = Path(result["output_dir"])
    assert out_dir.is_dir()

    report = verify_skin(out_dir)
    assert report["ok"] is True, report["errors"]

    expected_sizes = {
        "SkinBase_DEFAULT.dds": 5_591_168,
        "Plate_D.dds": 174_904,
        "Plate_NM.dds": 174_904,
        "ac_crew.dds": 262_272,
        "MAT_plancia.dds": 496,
        "metal_detail.dds": 5_584,
    }
    for fname, expected_size in expected_sizes.items():
        fpath = out_dir / fname
        assert fpath.is_file(), f"Missing {fname}"
        assert fpath.stat().st_size == expected_size, f"{fname} size mismatch"

    with Image.open(out_dir / "livery.png") as liv:
        assert liv.size == (64, 64)
        assert liv.mode == "RGBA"

    with Image.open(out_dir / "preview.jpg") as prev:
        assert prev.size == (1022, 574)
        assert prev.mode == "RGB"

    ui_skin = json.loads((out_dir / "ui_skin.json").read_text(encoding="utf-8"))
    assert ui_skin["skinname"] == "Spotify"
    assert ui_skin["drivername"] == "Spotify Racing"
    assert ui_skin["country"] == "Sweden"
    assert ui_skin["team"] == "Spotify"
    assert ui_skin["number"] == "01"

    skin_ini = (out_dir / "skin.ini").read_text(encoding="utf-8")
    assert "GLOVES=\\sparco_racecars_tide_rg9\\black" in skin_ini
    assert "HELMET=\\helmet_base_black\\1" in skin_ini
    assert "SUIT=\\type1\\green_black" in skin_ini
    assert "HELMET=\\green" in skin_ini
    assert "BRAND=\\abarth" in skin_ini

    hdr = (out_dir / "SkinBase_DEFAULT.dds").read_bytes()[:128]
    assert hdr[:4] == b"DDS "
    assert hdr[84:88] == b"DXT5"
    assert struct.unpack_from("<I", hdr, 28)[0] == 6
