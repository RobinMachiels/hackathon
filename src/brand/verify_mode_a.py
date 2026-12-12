from __future__ import annotations

import argparse
import io
import os
from pathlib import Path
import re
import sys
import tempfile
from typing import Literal, Optional
import unittest
from unittest import mock

import numpy as np
from PIL import Image, ImageDraw
from pydantic import BaseModel, Field

_REPO_ROOT = str(Path(__file__).resolve().parents[2])
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from src.brand import lookup_brand, to_livery_spec_dict
from src.brand.image_utils import (
    has_solid_background,
    is_usable_logo,
    normalize_logo_bytes,
    remove_background_floodfill,
    trim_and_pad,
)
from src.brand.palette import (
    CURATED_BRANDS,
    build_livery_palette,
    contrast_ratio,
    extract_palette_from_logo,
    get_curated_brand,
    pick_text_color,
    relative_luminance,
)
from src.brand.resolver import LIVERY_SPEC_FIELDS
from src.brand.sources import LogoCandidate, fetch_logo_candidates


# Local LiverySpec Pydantic contract matching README.md for verification.
class LiverySpec(BaseModel):
    car_id: str = "abarth500"
    skin_folder_name: str = Field(pattern=r"^[a-z0-9_]+$")
    skin_name: str = Field(min_length=1)
    brand_name: str = Field(min_length=1)
    primary_color: str = Field(pattern=r"^#[0-9A-Fa-f]{6}$")
    accent_color: str = Field(pattern=r"^#[0-9A-Fa-f]{6}$")
    text_color: str = Field(default="#F5F5F5", pattern=r"^#[0-9A-Fa-f]{6}$")
    logo_path: Optional[str] = None
    pattern_path: Optional[str] = None
    plate_text: str = Field(default="CUSTOM", min_length=1, max_length=8)
    country_code: str = Field(default="BE", min_length=2, max_length=2)
    country_name: str = Field(default="Belgium", min_length=1)
    driver_name: str = "Custom Driver"
    team_name: str = "Custom Racing"
    car_number: str = Field(default="01", pattern=r"^\d{2}$")
    base_skin: Literal["black_red", "0_white_scorpion"] = "black_red"


# ---------- Synthetic Test Fixtures ----------


# Build a PNG with a solid white exterior, colored ring, and enclosed white center.
def _make_white_box_ring_logo(size: int = 240) -> bytes:
    img = Image.new("RGBA", (size, size), (255, 255, 255, 255))
    draw = ImageDraw.Draw(img)
    pad_outer = size // 6
    pad_inner = size // 3
    draw.ellipse(
        (pad_outer, pad_outer, size - pad_outer, size - pad_outer),
        fill=(29, 185, 84, 255),
    )
    draw.ellipse(
        (pad_inner, pad_inner, size - pad_inner, size - pad_inner),
        fill=(255, 255, 255, 255),
    )
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


# Build a two-tone transparent PNG logo for palette extraction and normalization tests.
def _make_two_tone_png(
    size: tuple[int, int] = (800, 400),
    color_a: tuple[int, int, int] = (20, 110, 220),
    color_b: tuple[int, int, int] = (245, 190, 20),
) -> bytes:
    w, h = size
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rectangle((40, 40, w // 2 - 10, h - 40), fill=(*color_a, 255))
    draw.rectangle((w // 2 + 10, 40, w - 40, h - 40), fill=(*color_b, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


# ---------- Offline Unit Tests ----------


class TestImageUtils(unittest.TestCase):
    def test_solid_background_detection(self) -> None:
        white_img = Image.open(io.BytesIO(_make_white_box_ring_logo()))
        self.assertTrue(has_solid_background(white_img))

        transparent_img = Image.open(io.BytesIO(_make_two_tone_png((128, 128))))
        self.assertFalse(has_solid_background(transparent_img))

        # mismatched corner colors should not trigger solid-background removal
        split_img = Image.new("RGBA", (100, 100), (255, 255, 255, 255))
        arr = np.array(split_img)
        arr[:50, :50] = [220, 30, 30, 255]
        arr[50:, 50:] = [20, 40, 210, 255]
        self.assertFalse(has_solid_background(Image.fromarray(arr, mode="RGBA")))

    def test_corner_floodfill_preserves_interior_white(self) -> None:
        raw = _make_white_box_ring_logo(size=240)
        img = Image.open(io.BytesIO(raw))
        cleaned = remove_background_floodfill(img)
        arr = np.asarray(cleaned, dtype=np.uint8)

        # exterior corners become transparent
        self.assertEqual(int(arr[2, 2, 3]), 0)
        self.assertEqual(int(arr[2, 237, 3]), 0)
        self.assertEqual(int(arr[237, 2, 3]), 0)
        self.assertEqual(int(arr[237, 237, 3]), 0)

        # green ring and enclosed white center remain opaque
        self.assertGreaterEqual(int(arr[60, 120, 3]), 250)
        self.assertEqual(int(arr[120, 120, 3]), 255)
        self.assertEqual(tuple(int(c) for c in arr[120, 120, :3]), (255, 255, 255))

    def test_trim_and_pad_within_512(self) -> None:
        raw = _make_two_tone_png(size=(900, 360))
        norm_bytes, meta = normalize_logo_bytes(raw, max_size=512, padding_ratio=0.06, remove_bg=True)
        out = Image.open(io.BytesIO(norm_bytes))

        self.assertEqual(out.mode, "RGBA")
        self.assertLessEqual(out.width, 512)
        self.assertLessEqual(out.height, 512)
        self.assertEqual(meta["width"], out.width)
        self.assertEqual(meta["height"], out.height)
        self.assertGreater(meta["transparent_ratio"], 0.0)

        # border pixels must be transparent padding
        arr = np.asarray(out, dtype=np.uint8)
        self.assertEqual(int(arr[0, 0, 3]), 0)
        self.assertEqual(int(arr[-1, -1, 3]), 0)

        tiny = Image.new("RGBA", (24, 24), (200, 20, 20, 255))
        self.assertFalse(is_usable_logo(tiny))
        trimmed = trim_and_pad(Image.open(io.BytesIO(raw)), max_size=512)
        self.assertLessEqual(max(trimmed.size), 512)


class TestPaletteAndContrast(unittest.TestCase):
    def test_wcag_contrast_math(self) -> None:
        self.assertAlmostEqual(relative_luminance("#000000"), 0.0, places=5)
        self.assertAlmostEqual(relative_luminance("#FFFFFF"), 1.0, places=5)
        self.assertAlmostEqual(contrast_ratio("#000000", "#FFFFFF"), 21.0, places=2)
        self.assertEqual(pick_text_color("#121212"), "#F5F5F5")
        self.assertEqual(pick_text_color("#FFCC00"), "#111111")

    def test_curated_brand_lookup(self) -> None:
        self.assertIsNotNone(get_curated_brand("Spotify"))
        self.assertEqual(get_curated_brand("  spotify inc. ")["brand_name"], "Spotify")
        self.assertEqual(get_curated_brand("RedBull Racing")["brand_name"], "Red Bull")
        self.assertEqual(get_curated_brand("McDonald's Corp")["brand_name"], "McDonald's")
        self.assertIsNone(get_curated_brand("Unlisted Brand XYZ"))

    def test_dynamic_palette_extraction_from_synthetic_logo(self) -> None:
        png_bytes = _make_two_tone_png(
            size=(256, 256),
            color_a=(18, 120, 225),
            color_b=(240, 180, 15),
        )
        colors = extract_palette_from_logo(png_bytes)
        self.assertGreaterEqual(len(colors), 2)
        for hex_color in colors:
            self.assertRegex(hex_color, r"^#[0-9A-F]{6}$")

        with mock.patch("src.brand.palette.fetch_theme_color", return_value=None):
            built = build_livery_palette(
                "Synthetic Brand",
                logo_png_bytes=png_bytes,
                domain="synthetic.example",
            )
        self.assertEqual(built["palette_source"], "logo")
        self.assertGreaterEqual(contrast_ratio(built["primary_color"], built["text_color"]), 4.5)
        self.assertGreaterEqual(contrast_ratio(built["primary_color"], built["accent_color"]), 2.5)


class TestWaterfallAndResolver(unittest.TestCase):
    def test_waterfall_order_skips_logo_dev_without_token(self) -> None:
        wiki_bytes = _make_two_tone_png((160, 160))
        fav_bytes = _make_two_tone_png((128, 128), color_a=(200, 30, 80), color_b=(240, 240, 240))
        meta = {
            "qid": "Q999",
            "wikimedia_logo_file": "Example_logo.svg",
            "domain": "example.com",
            "label": "Example",
        }
        wiki_cand = LogoCandidate("wikimedia", wiki_bytes, "https://commons.example/w.png", None, True)
        fav_cand = LogoCandidate("favicon", fav_bytes, "https://example.com/icon.png", "example.com", True)

        with (
            mock.patch.dict(os.environ, {"LOGO_DEV_TOKEN": ""}, clear=False),
            mock.patch("src.brand.sources.resolve_company_metadata", return_value=meta),
            mock.patch("src.brand.sources.fetch_logo_dev") as mock_ld,
            mock.patch("src.brand.sources.fetch_wikimedia_logo", return_value=wiki_cand) as mock_wk,
            mock.patch("src.brand.sources.fetch_hd_favicon", return_value=fav_cand) as mock_fv,
        ):
            gen, out_meta = fetch_logo_candidates("Example", token="")
            results = list(gen)

        mock_ld.assert_not_called()
        mock_wk.assert_called_once()
        mock_fv.assert_called_once()
        self.assertEqual(out_meta["domain"], "example.com")
        self.assertEqual([c.source for c in results], ["wikimedia", "favicon"])

        # when all sources return None, iterator is empty and lookup_brand falls back cleanly
        with (
            tempfile.TemporaryDirectory() as tmpdir,
            mock.patch.dict(os.environ, {"LOGO_DEV_TOKEN": ""}, clear=False),
            mock.patch("src.brand.sources.resolve_company_metadata", return_value=meta),
            mock.patch("src.brand.sources.fetch_wikimedia_logo", return_value=None),
            mock.patch("src.brand.sources.fetch_hd_favicon", return_value=None),
            mock.patch("src.brand.palette.fetch_theme_color", return_value=None),
        ):
            resolved = lookup_brand("Example Co", cache_dir=tmpdir)
            self.assertIsNone(resolved["logo_path"])
            self.assertEqual(resolved["source"], "none")
            self.assertFalse(resolved["cached"])
            spec = LiverySpec(**to_livery_spec_dict(resolved))
            self.assertEqual(spec.brand_name, "Example Co")

    def test_disk_cache_hit_miss_and_schema(self) -> None:
        logo_raw = _make_white_box_ring_logo(size=240)
        meta = {
            "qid": "Q123",
            "wikimedia_logo_file": "Test_logo.svg",
            "domain": "spotify.com",
            "label": "Spotify",
        }
        cand = LogoCandidate("wikimedia", logo_raw, "https://commons.example/spotify.png", "spotify.com", True)

        with tempfile.TemporaryDirectory() as tmpdir:
            with (
                mock.patch("src.brand.sources.resolve_company_metadata", return_value=meta),
                mock.patch("src.brand.sources.fetch_logo_dev", return_value=None),
                mock.patch("src.brand.sources.fetch_wikimedia_logo", return_value=cand) as mock_wk,
                mock.patch("src.brand.sources.fetch_hd_favicon", return_value=None),
            ):
                first = lookup_brand("Spotify", car_id="abarth500", cache_dir=tmpdir)

            self.assertFalse(first["cached"])
            self.assertEqual(first["source"], "wikimedia")
            self.assertTrue(Path(first["logo_path"]).is_file())
            self.assertTrue((Path(tmpdir) / "spotify.json").is_file())
            self.assertTrue((Path(tmpdir) / "spotify_logo.png").is_file())
            self.assertEqual(mock_wk.call_count, 1)

            spec_dict = to_livery_spec_dict(first)
            self.assertEqual(tuple(spec_dict.keys()), LIVERY_SPEC_FIELDS)
            spec = LiverySpec(**spec_dict)
            self.assertEqual(spec.skin_folder_name, "spotify_racing")
            self.assertLessEqual(len(spec.plate_text), 8)

            # cache hit should not invoke network sources and should update car_id
            with mock.patch("src.brand.resolver.fetch_logo_candidates") as mock_fetch:
                second = lookup_brand("Spotify", car_id="porsche_911", cache_dir=tmpdir)

            mock_fetch.assert_not_called()
            self.assertTrue(second["cached"])
            self.assertEqual(second["car_id"], "porsche_911")
            self.assertEqual(second["logo_path"], first["logo_path"])

            # blank company name raises ValueError
            with self.assertRaises(ValueError):
                lookup_brand("   ", cache_dir=tmpdir)


# ---------- Live Smoke Verification ----------


def _run_live_smoke() -> int:
    brands = ["Spotify", "Red Bull", "IKEA", "DHL", "Figma"]
    unlisted = [b for b in brands if b.lower() not in CURATED_BRANDS and get_curated_brand(b) is None]
    if not unlisted:
        print("[FAIL] Expected at least one brand outside CURATED_BRANDS")
        return 1

    failures = 0
    with tempfile.TemporaryDirectory() as tmpdir:
        for brand in brands:
            is_curated = get_curated_brand(brand) is not None
            try:
                resolved = lookup_brand(brand, cache_dir=tmpdir, force_refresh=True)
                spec_dict = to_livery_spec_dict(resolved)
                spec = LiverySpec(**spec_dict)

                if not spec.logo_path or not Path(spec.logo_path).is_file():
                    raise AssertionError(f"missing logo_path for {brand} (source={resolved['source']})")

                with Image.open(spec.logo_path) as img:
                    if img.mode != "RGBA":
                        raise AssertionError(f"logo mode {img.mode} != RGBA")
                    w, h = img.size
                    if w > 512 or h > 512:
                        raise AssertionError(f"logo dimensions {w}x{h} exceed 512")
                    alpha = np.asarray(img, dtype=np.uint8)[:, :, 3]
                    transparent_pct = float(np.mean(alpha <= 10)) * 100.0
                    if transparent_pct <= 0.0:
                        raise AssertionError("transparent pixel percentage must be > 0")

                text_contrast = contrast_ratio(spec.primary_color, spec.text_color)
                if text_contrast < 4.5:
                    raise AssertionError(f"text contrast {text_contrast:.2f} < 4.5")

                if not re.match(r"^[a-z0-9_]+$", spec.skin_folder_name):
                    raise AssertionError(f"invalid skin_folder_name: {spec.skin_folder_name}")
                if len(spec.plate_text) > 8:
                    raise AssertionError(f"plate_text too long: {spec.plate_text}")

                tag = "curated" if is_curated else "unlisted"
                print(
                    f"[PASS] {brand} ({tag}) | source={resolved['source']} | "
                    f"domain={resolved.get('domain')} | size={w}x{h} | "
                    f"transparent={transparent_pct:.1f}% | palette={resolved['palette']} | "
                    f"contrast={text_contrast:.2f} | folder={spec.skin_folder_name} | "
                    f"plate={spec.plate_text}"
                )
            except Exception as exc:
                failures += 1
                print(f"[FAIL] {brand}: {exc}")

    return 1 if failures else 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify Mode A brand resolution pipeline.")
    parser.add_argument("--live", action="store_true", help="Run live HTTP brand resolution smoke tests.")
    args, remaining = parser.parse_known_args()

    if args.live:
        return _run_live_smoke()

    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
