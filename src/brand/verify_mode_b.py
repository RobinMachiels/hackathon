from __future__ import annotations

import argparse
import io
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest import mock

import numpy as np
from PIL import Image, ImageDraw
import requests

_REPO_ROOT = str(Path(__file__).resolve().parents[2])
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from src.brand import (
    generate_custom_art,
    generate_fallback_pattern,
    generate_monogram_logo,
    lookup_brand,
    to_livery_spec_dict,
)
from src.brand.monogram import extract_initials
from src.brand.palette import contrast_ratio, pick_text_color
from src.brand.pollinations import build_logo_prompt, build_pattern_prompt
from src.brand.verify_mode_a import LiverySpec


# ---------- Synthetic Test Fixtures ----------


# Build a solid white or slightly off-white shaded box logo PNG for Pollinations mock tests.
def _make_shaded_box_logo(
    size: int = 256,
    *,
    shaded: bool = False,
) -> bytes:
    img = Image.new("RGBA", (size, size), (255, 255, 255, 255))
    if shaded:
        arr = np.zeros((size, size, 4), dtype=np.uint8)
        xs = np.linspace(0.0, 1.0, size, dtype=np.float32)[None, :]
        ys = np.linspace(0.0, 1.0, size, dtype=np.float32)[:, None]
        grad = 0.5 * xs + 0.5 * ys
        # corner-to-corner variance (~58 RGB distance) skips strict corner check and tests tolerance=45 pass
        arr[:, :, 0] = np.round(252 - 34 * grad).astype(np.uint8)
        arr[:, :, 1] = np.round(250 - 35 * grad).astype(np.uint8)
        arr[:, :, 2] = np.round(248 - 36 * grad).astype(np.uint8)
        arr[:, :, 3] = 255
        img = Image.fromarray(arr, mode="RGBA")

    draw = ImageDraw.Draw(img)
    pad = size // 4
    draw.ellipse((pad, pad, size - pad, size - pad), fill=(210, 24, 48, 255))
    draw.rectangle((pad + 20, size // 2 - 12, size - pad - 20, size // 2 + 12), fill=(255, 210, 20, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


# Build a full-bleed pattern PNG for mocked Pollinations pattern generation tests.
def _make_full_bleed_pattern(size: tuple[int, int] = (640, 640)) -> bytes:
    w, h = size
    img = Image.new("RGB", (w, h), (18, 22, 28))
    draw = ImageDraw.Draw(img)
    for x in range(0, w, 64):
        draw.polygon([(x, 0), (x + 32, 0), (x - 32, h), (x - 64, h)], fill=(220, 32, 48))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


# ---------- Offline Unit Tests ----------


class TestMonogramAndPattern(unittest.TestCase):
    def test_extract_initials_and_monogram_logo(self) -> None:
        self.assertEqual(extract_initials("Cyber Fox Racing"), "CF")
        self.assertEqual(extract_initials("Spotify"), "SP")
        self.assertEqual(extract_initials("X"), "X")
        self.assertEqual(extract_initials(""), "AC")
        self.assertEqual(extract_initials("The Racing Team Logo"), "TR")

        custom_png = generate_monogram_logo(
            "Cyber Fox Racing",
            primary_color="#0F172A",
            accent_color="#F59E0B",
            size=512,
        )
        with Image.open(io.BytesIO(custom_png)) as img:
            self.assertEqual(img.mode, "RGBA")
            self.assertEqual(img.size, (512, 512))
            alpha = np.asarray(img, dtype=np.uint8)[:, :, 3]
            transparent_ratio = float(np.mean(alpha <= 10))
            self.assertGreater(transparent_ratio, 0.15)
        self.assertGreaterEqual(contrast_ratio("#0F172A", pick_text_color("#0F172A")), 4.5)

        default_png_a = generate_monogram_logo("Nova Motorsport", size=256)
        default_png_b = generate_monogram_logo("Nova Motorsport", size=256)
        self.assertEqual(default_png_a, default_png_b)
        with Image.open(io.BytesIO(default_png_a)) as img_def:
            self.assertEqual(img_def.mode, "RGBA")
            self.assertEqual(img_def.size, (256, 256))

    def test_generate_fallback_pattern_styles(self) -> None:
        outputs: list[bytes] = []
        for prompt, dims in (
            ("dark carbon fiber weave", (512, 512)),
            ("arctic racing camo", (512, 512)),
            ("diagonal chevron stripe", (512, 512)),
            ("velocity abstract", (256, 128)),
        ):
            raw = generate_fallback_pattern(
                prompt,
                primary_color="#111827",
                accent_color="#EF4444",
                width=dims[0],
                height=dims[1],
            )
            outputs.append(raw)
            with Image.open(io.BytesIO(raw)) as img:
                self.assertEqual(img.mode, "RGBA")
                self.assertEqual(img.size, dims)
                arr = np.asarray(img, dtype=np.uint8)
                self.assertEqual(float(np.mean(arr[:, :, 3] <= 10)), 0.0)
                self.assertGreater(float(np.max(np.std(arr[:, :, :3].astype(np.float32), axis=(0, 1)))), 2.0)

        # distinct keyword styles produce distinct pattern textures
        self.assertNotEqual(outputs[0], outputs[1])
        self.assertNotEqual(outputs[1], outputs[2])


class TestPollinationsArt(unittest.TestCase):
    def test_prompt_builders_and_validation(self) -> None:
        logo_p = build_logo_prompt("neon wolf")
        pat_p = build_pattern_prompt("carbon stripe")
        self.assertIn("neon wolf", logo_p)
        self.assertIn("pure solid white background", logo_p)
        self.assertIn("carbon stripe", pat_p)
        self.assertIn("seamless", pat_p)

        with self.assertRaises(ValueError):
            generate_custom_art("", kind="logo")
        with self.assertRaises(ValueError):
            generate_custom_art("   ", kind="pattern")
        with self.assertRaises(ValueError):
            generate_custom_art("wolf", kind="banner")  # type: ignore[arg-type]

    def test_mocked_pollinations_logo_white_and_shaded_and_cache(self) -> None:
        white_raw = _make_shaded_box_logo(256, shaded=False)
        shaded_raw = _make_shaded_box_logo(256, shaded=True)

        with tempfile.TemporaryDirectory() as tmpdir:
            with mock.patch(
                "src.brand.pollinations.fetch_pollinations_image",
                return_value=(white_raw, "https://image.pollinations.ai/prompt/test"),
            ) as mock_fetch:
                first = generate_custom_art("cyber wolf", kind="logo", cache_dir=tmpdir)

            self.assertEqual(first["source"], "pollinations")
            self.assertFalse(first["fallback_used"])
            self.assertFalse(first["cached"])
            self.assertTrue(first["bg_removed"])
            self.assertGreater(first["transparent_ratio"], 0.1)
            self.assertIsNotNone(first["logo_path"])
            self.assertTrue(Path(first["logo_path"]).is_file())
            self.assertIsNone(first["pattern_path"])
            self.assertEqual(mock_fetch.call_count, 1)

            # second call hits disk cache without calling fetch_pollinations_image
            with mock.patch("src.brand.pollinations.fetch_pollinations_image") as mock_fetch_2:
                second = generate_custom_art("cyber wolf", kind="logo", cache_dir=tmpdir)
            mock_fetch_2.assert_not_called()
            self.assertTrue(second["cached"])
            self.assertEqual(second["logo_path"], first["logo_path"])

            # slightly off-white shaded box still strips background cleanly via tolerance=45 pass
            with mock.patch(
                "src.brand.pollinations.fetch_pollinations_image",
                return_value=(shaded_raw, "https://image.pollinations.ai/prompt/shaded"),
            ):
                shaded_res = generate_custom_art("shaded crest", kind="logo", cache_dir=tmpdir)
            self.assertEqual(shaded_res["source"], "pollinations")
            self.assertTrue(shaded_res["bg_removed"])
            self.assertGreater(shaded_res["transparent_ratio"], 0.1)
            with Image.open(shaded_res["logo_path"]) as img:
                self.assertEqual(img.mode, "RGBA")
                self.assertLessEqual(max(img.size), 512)

    def test_mocked_pollinations_pattern_full_bleed(self) -> None:
        pat_raw = _make_full_bleed_pattern((640, 640))
        with tempfile.TemporaryDirectory() as tmpdir:
            with mock.patch(
                "src.brand.pollinations.fetch_pollinations_image",
                return_value=(pat_raw, "https://image.pollinations.ai/prompt/pattern"),
            ):
                res = generate_custom_art(
                    "red carbon stripes",
                    kind="pattern",
                    width=512,
                    height=512,
                    cache_dir=tmpdir,
                )

            self.assertEqual(res["source"], "pollinations")
            self.assertFalse(res["bg_removed"])
            self.assertEqual(res["transparent_ratio"], 0.0)
            self.assertIsNone(res["logo_path"])
            self.assertIsNotNone(res["pattern_path"])
            self.assertTrue(Path(res["pattern_path"]).is_file())
            with Image.open(res["pattern_path"]) as img:
                self.assertEqual(img.mode, "RGBA")
                self.assertEqual(img.size, (512, 512))

    def test_fallback_on_timeout_and_http_500_never_cached(self) -> None:
        resp_500 = mock.Mock(status_code=500, headers={"Content-Type": "text/plain"}, content=b"error")
        healthy_logo = _make_shaded_box_logo(256, shaded=False)

        with tempfile.TemporaryDirectory() as tmpdir:
            # timeout on logo -> monogram_fallback
            with mock.patch(
                "src.brand.pollinations.requests.get",
                side_effect=requests.Timeout("timed out"),
            ):
                logo_fb = generate_custom_art(
                    "Quantum Apex",
                    kind="logo",
                    primary_color="#1E293B",
                    accent_color="#22C55E",
                    cache_dir=tmpdir,
                    timeout=1.0,
                )

            self.assertEqual(logo_fb["source"], "monogram_fallback")
            self.assertTrue(logo_fb["fallback_used"])
            self.assertTrue(bool(logo_fb["fallback_reason"]))
            self.assertTrue(Path(logo_fb["logo_path"]).is_file())
            self.assertGreater(logo_fb["transparent_ratio"], 0.15)

            # http 500 on pattern -> pattern_fallback
            with mock.patch("src.brand.pollinations.requests.get", return_value=resp_500):
                pat_fb = generate_custom_art(
                    "carbon storm",
                    kind="pattern",
                    cache_dir=tmpdir,
                    timeout=1.0,
                )

            self.assertEqual(pat_fb["source"], "pattern_fallback")
            self.assertTrue(pat_fb["fallback_used"])
            self.assertTrue(Path(pat_fb["pattern_path"]).is_file())
            self.assertEqual(pat_fb["transparent_ratio"], 0.0)

            # subsequent healthy call is NOT blocked by a cached fallback
            with mock.patch(
                "src.brand.pollinations.fetch_pollinations_image",
                return_value=(healthy_logo, "https://image.pollinations.ai/prompt/healthy"),
            ):
                recovered = generate_custom_art(
                    "Quantum Apex",
                    kind="logo",
                    primary_color="#1E293B",
                    accent_color="#22C55E",
                    cache_dir=tmpdir,
                )

            self.assertEqual(recovered["source"], "pollinations")
            self.assertFalse(recovered["fallback_used"])
            self.assertFalse(recovered["cached"])


class TestResolverModeBFallbacks(unittest.TestCase):
    def test_lookup_brand_fallback_modes(self) -> None:
        empty_meta = {
            "qid": None,
            "wikimedia_logo_file": None,
            "domain": "apexsynth.example",
            "label": "Apex Synth",
        }
        healthy_logo = _make_shaded_box_logo(256, shaded=False)

        with tempfile.TemporaryDirectory() as tmpdir:
            with (
                mock.patch("src.brand.resolver.fetch_logo_candidates", return_value=(iter(()), empty_meta)),
                mock.patch("src.brand.palette.fetch_theme_color", return_value=None),
            ):
                mono_res = lookup_brand("Apex Synth", cache_dir=tmpdir, fallback_mode="monogram")

            self.assertEqual(mono_res["source"], "monogram_fallback")
            self.assertFalse(mono_res["cached"])
            self.assertIsNotNone(mono_res["logo_path"])
            self.assertTrue(Path(mono_res["logo_path"]).is_file())
            with Image.open(mono_res["logo_path"]) as img:
                self.assertEqual(img.mode, "RGBA")
                alpha = np.asarray(img, dtype=np.uint8)[:, :, 3]
                self.assertGreater(float(np.mean(alpha <= 10)), 0.15)
            mono_spec = LiverySpec(**to_livery_spec_dict(mono_res))
            self.assertEqual(mono_spec.skin_folder_name, "apex_synth_racing")

            # fallback must not pollute Mode A JSON cache
            self.assertFalse((Path(tmpdir) / "apex_synth.json").exists())

            with (
                mock.patch("src.brand.resolver.fetch_logo_candidates", return_value=(iter(()), empty_meta)),
                mock.patch("src.brand.palette.fetch_theme_color", return_value=None),
                mock.patch(
                    "src.brand.pollinations.fetch_pollinations_image",
                    return_value=(healthy_logo, "https://image.pollinations.ai/prompt/apex"),
                ),
            ):
                pol_res = lookup_brand("Apex Synth", cache_dir=tmpdir, fallback_mode="pollinations")

            self.assertEqual(pol_res["source"], "pollinations")
            self.assertIsNotNone(pol_res["logo_path"])
            self.assertTrue(Path(pol_res["logo_path"]).is_file())
            with Image.open(pol_res["logo_path"]) as img:
                self.assertEqual(img.mode, "RGBA")
                alpha = np.asarray(img, dtype=np.uint8)[:, :, 3]
                self.assertGreater(float(np.mean(alpha <= 10)), 0.1)
            pol_spec = LiverySpec(**to_livery_spec_dict(pol_res))
            self.assertEqual(pol_spec.brand_name, "Apex Synth")


# ---------- Live Smoke Verification ----------


def _run_live_smoke() -> int:
    failures = 0
    with tempfile.TemporaryDirectory() as tmpdir:
        cases = (
            ("neon cyberpunk wolf", "logo"),
            ("red and black carbon fiber racing stripes", "pattern"),
        )
        for prompt, kind in cases:
            t0 = time.monotonic()
            try:
                res = generate_custom_art(
                    prompt,
                    kind=kind,
                    cache_dir=tmpdir,
                    force_refresh=True,
                    timeout=15.0,
                )
                elapsed = time.monotonic() - t0
                if elapsed > 20.0:
                    raise AssertionError(f"elapsed {elapsed:.2f}s exceeded budget")

                out_path = res.get("path")
                if not out_path or not Path(out_path).is_file():
                    raise AssertionError(f"missing output PNG for kind={kind}")

                with Image.open(out_path) as img:
                    if img.mode != "RGBA":
                        raise AssertionError(f"expected RGBA, got {img.mode}")
                    w, h = img.size
                    alpha = np.asarray(img, dtype=np.uint8)[:, :, 3]
                    transparent_pct = float(np.mean(alpha <= 10)) * 100.0

                if kind == "logo":
                    if w > 512 or h > 512:
                        raise AssertionError(f"logo dimensions {w}x{h} exceed 512")
                    if transparent_pct <= 0.0:
                        raise AssertionError("logo transparent pixel % must be > 0")
                else:
                    if (w, h) != (512, 512):
                        raise AssertionError(f"pattern dimensions {w}x{h} != 512x512")
                    if transparent_pct != 0.0:
                        raise AssertionError(f"pattern transparent pixel % {transparent_pct:.1f}% != 0.0%")

                fb_note = f" | fallback_reason={res['fallback_reason']}" if res["fallback_used"] else ""
                print(
                    f"[PASS] kind={kind} | elapsed={elapsed:.2f}s | source={res['source']} | "
                    f"size={w}x{h} | transparent={transparent_pct:.1f}%{fb_note}"
                )
            except Exception as exc:
                failures += 1
                print(f"[FAIL] kind={kind} ({prompt}): {exc}")

    return 1 if failures else 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify Mode B custom art and fallback pipeline.")
    parser.add_argument("--live", action="store_true", help="Run live Pollinations.ai smoke tests.")
    args, _ = parser.parse_known_args()

    if args.live:
        return _run_live_smoke()

    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
