"""Assetto Corsa skin compiler: LiverySpec -> game-ready .dds textures and metadata."""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from typing import Any, Optional

import numpy as np
from PIL import Image, ImageDraw

from src.schema import LiverySpec

from .dds_utils import read_dds_rgba, write_dds
from .plate_gen import generate_plate_textures, load_font

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass


REPO_ROOT = Path(__file__).resolve().parents[2]
TEMPLATES_DIR = REPO_ROOT / "templates"


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    if len(h) == 3:
        h = "".join(ch * 2 for ch in h)
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _relative_luminance(hex_color: str) -> float:
    r, g, b = _hex_to_rgb(hex_color)
    return (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255.0


def _pick_contrast_color(bg_hex: str, preferred_hex: Optional[str] = None) -> str:
    """Choose a high-contrast text color against bg_hex, honoring preferred_hex when legible."""
    bg_lum = _relative_luminance(bg_hex)
    if preferred_hex:
        pref_lum = _relative_luminance(preferred_hex)
        if abs(pref_lum - bg_lum) >= 0.30:
            return preferred_hex
    return "#121212" if bg_lum > 0.48 else "#F5F5F5"


def _find_file_ci(directory: Path, filename: str) -> Optional[Path]:
    """Find a file in directory case-insensitively (handles .DDS vs .dds)."""
    direct = directory / filename
    if direct.is_file():
        return direct
    if not directory.is_dir():
        return None
    target_lower = filename.lower()
    for entry in directory.iterdir():
        if entry.is_file() and entry.name.lower() == target_lower:
            return entry
    return None


def load_car_template(car_id: str) -> dict[str, Any]:
    """Load templates/<car_id>.json."""
    tpl_path = TEMPLATES_DIR / f"{car_id}.json"
    if not tpl_path.exists():
        raise FileNotFoundError(f"Car template not found: {tpl_path}")
    return json.loads(tpl_path.read_text(encoding="utf-8"))


def resolve_output_dir(
    spec: LiverySpec,
    output_dir: Optional[str | Path] = None,
) -> tuple[Path, bool]:
    """Resolve destination skin folder.

    Returns (path, used_ac_cars_dir).
    """
    if output_dir is not None:
        return Path(output_dir), False

    ac_cars_dir = os.environ.get("AC_CARS_DIR", "").strip()
    if ac_cars_dir:
        return Path(ac_cars_dir) / spec.car_id / "skins" / spec.skin_folder_name, True

    return REPO_ROOT / "output" / spec.car_id / "skins" / spec.skin_folder_name, False


def _resolve_skin_dir_optional(template: dict[str, Any], skin_name: str) -> Optional[Path]:
    ref_rel = template.get("reference_skins_dir", f"{template['car_id']}/{template['car_id']}/skins")
    candidate = REPO_ROOT / ref_rel / skin_name
    if candidate.is_dir():
        return candidate

    ac_cars_dir = os.environ.get("AC_CARS_DIR", "").strip()
    if ac_cars_dir:
        alt = Path(ac_cars_dir) / template["car_id"] / "skins" / skin_name
        if alt.is_dir():
            return alt

    return None


def _resolve_base_skin_dir(template: dict[str, Any], base_skin: str) -> Path:
    found = _resolve_skin_dir_optional(template, base_skin)
    if found is not None:
        return found

    ref_rel = template.get("reference_skins_dir", f"{template['car_id']}/{template['car_id']}/skins")
    raise FileNotFoundError(f"Reference base skin directory not found: {REPO_ROOT / ref_rel / base_skin}")


def _recolor_preserving_shading(
    base_rgba: Image.Image,
    target_rgb: tuple[int, int, int],
    strength: float = 0.92,
) -> Image.Image:
    """Fallback recoloring preserving AO, seams, and shading when no body-mask reference exists."""
    arr = np.asarray(base_rgba.convert("RGBA"), dtype=np.float32)
    rgb = arr[..., :3] / 255.0

    lum = 0.2126 * rgb[..., 0] + 0.7152 * rgb[..., 1] + 0.0722 * rgb[..., 2]
    mean_lum = float(np.median(lum))
    if mean_lum < 0.25:
        shade = np.clip(0.55 + lum * 1.4, 0.20, 1.15)
    else:
        shade = np.clip(lum / max(mean_lum, 0.35), 0.22, 1.15)

    paint_mask = np.clip((lum - 0.03) / 0.12, 0.25, 1.0) * strength

    target = np.array(target_rgb, dtype=np.float32) / 255.0
    tinted = np.clip(target[None, None, :] * shade[..., None], 0.0, 1.0)
    blended = rgb * (1.0 - paint_mask[..., None]) + tinted * paint_mask[..., None]

    out = np.empty_like(arr, dtype=np.uint8)
    out[..., :3] = np.clip(np.rint(blended * 255.0), 0, 255).astype(np.uint8)
    out[..., 3] = arr[..., 3].astype(np.uint8)
    return Image.fromarray(out, mode="RGBA")


def _blend_pattern_overlay(
    canvas: Image.Image,
    pattern_path: Optional[str],
    body_mask: Optional[np.ndarray] = None,
    ao_map: Optional[np.ndarray] = None,
    opacity: float = 0.28,
) -> Image.Image:
    """Overlay an optional Mode B custom pattern texture strictly onto painted body panels."""
    if not pattern_path:
        return canvas
    p = Path(pattern_path)
    if not p.is_file():
        return canvas

    base_arr = np.asarray(canvas.convert("RGBA"), dtype=np.float32)
    with Image.open(p) as pat_raw:
        pat = pat_raw.convert("RGBA").resize(canvas.size, Image.Resampling.BICUBIC)
    pat_arr = np.asarray(pat, dtype=np.float32)

    pat_rgb = pat_arr[..., :3]
    if ao_map is not None:
        pat_rgb = np.clip(pat_rgb * ao_map[..., None], 0.0, 255.0)

    alpha = (pat_arr[..., 3:4] / 255.0) * opacity
    if body_mask is not None:
        alpha = alpha * body_mask[..., None]

    base_arr[..., :3] = base_arr[..., :3] * (1.0 - alpha) + pat_rgb * alpha
    return Image.fromarray(np.clip(np.rint(base_arr), 0, 255).astype(np.uint8), mode="RGBA")


def _paint_body_and_accents(
    base_rgba: Image.Image,
    template: dict[str, Any],
    spec: LiverySpec,
) -> tuple[Image.Image, Optional[np.ndarray]]:
    """Paint body panels via clean pearl/black_red diff mask and recolor red stripes & mirrors."""
    primary_rgb = np.array(_hex_to_rgb(spec.primary_color), dtype=np.float32)
    accent_rgb = np.array(_hex_to_rgb(spec.accent_color), dtype=np.float32)

    # Locate dark anchor (black_red) and light body-mask/AO reference (pearl -> 0_white_scorpion)
    anchor_name = template.get("accent_source_skin", "black_red")
    anchor_dir = _resolve_skin_dir_optional(template, anchor_name)
    anchor_dds = _find_file_ci(anchor_dir, "SkinBase_DEFAULT.dds") if anchor_dir else None
    if anchor_dds is not None:
        anchor_rgba = read_dds_rgba(anchor_dds).resize(base_rgba.size, Image.Resampling.BILINEAR)
    else:
        anchor_rgba = base_rgba

    mask_skin_candidates = [template.get("body_mask_skin", "pearl"), "0_white_scorpion"]
    pearl_dds: Optional[Path] = None
    for cand in mask_skin_candidates:
        cand_dir = _resolve_skin_dir_optional(template, cand)
        if cand_dir is not None:
            pearl_dds = _find_file_ci(cand_dir, "SkinBase_DEFAULT.dds")
            if pearl_dds is not None:
                break

    if pearl_dds is None:
        fallback = _recolor_preserving_shading(base_rgba, _hex_to_rgb(spec.primary_color), strength=0.92)
        fallback = _blend_pattern_overlay(fallback, spec.pattern_path, opacity=0.22)
        return fallback, None

    pearl_rgba = read_dds_rgba(pearl_dds).resize(anchor_rgba.size, Image.Resampling.BILINEAR)

    br_arr = np.asarray(anchor_rgba.convert("RGBA"), dtype=np.float32)
    pearl_arr = np.asarray(pearl_rgba.convert("RGBA"), dtype=np.float32)

    br_rgb = br_arr[..., :3]
    pearl_rgb = pearl_arr[..., :3]
    h, w = br_rgb.shape[:2]

    br_lum = (0.2126 * br_rgb[..., 0] + 0.7152 * br_rgb[..., 1] + 0.0722 * br_rgb[..., 2]) / 255.0
    pearl_lum = (0.2126 * pearl_rgb[..., 0] + 0.7152 * pearl_rgb[..., 1] + 0.0722 * pearl_rgb[..., 2]) / 255.0

    # Restrict red-mask accent recoloring strictly to verified stripe & mirror UV boxes
    accent_regions = template.get("accent_regions", {})
    region_mask = np.zeros((h, w), dtype=bool)
    for box in accent_regions.values():
        x0 = max(0, int(box[0] * w))
        y0 = max(0, int(box[1] * h))
        x1 = min(w, int(box[2] * w))
        y1 = min(h, int(box[3] * h))
        region_mask[y0:y1, x0:x1] = True

    br_r = br_rgb[..., 0]
    br_gb_max = np.maximum(br_rgb[..., 1], br_rgb[..., 2])
    # Shaded mirror edges have lower R (~50-90) but remain strongly red-dominant
    red_strength = np.clip((br_r - br_gb_max - 10.0) / 28.0, 0.0, 1.0)
    if accent_regions:
        red_strength = np.where(region_mask, red_strength, 0.0)

    # Smooth anti-aliased body paint mask (leaves engine bay, trim, vents, grilles untouched)
    body_mask = np.clip((pearl_lum - br_lum - 0.12) / 0.25, 0.0, 1.0) * (1.0 - red_strength)

    # Normalized ambient occlusion map from pearl body panels
    ao = np.clip(pearl_lum / 0.84, 0.22, 1.05)

    painted_body = np.clip(primary_rgb[None, None, :] * ao[..., None], 0.0, 255.0)
    out_rgb = br_rgb * (1.0 - body_mask[..., None]) + painted_body * body_mask[..., None]

    # Optional Mode B pattern overlay confined cleanly to painted body panels
    if spec.pattern_path and Path(spec.pattern_path).is_file():
        tmp_img = Image.fromarray(np.clip(np.rint(out_rgb), 0, 255).astype(np.uint8), mode="RGB").convert("RGBA")
        tmp_img = _blend_pattern_overlay(tmp_img, spec.pattern_path, body_mask=body_mask, ao_map=ao, opacity=0.28)
        out_rgb = np.asarray(tmp_img, dtype=np.float32)[..., :3]

    # Recolor existing red stripes & mirrors to spec.accent_color while keeping edge shading
    accent_shade = np.clip(br_r / 215.0, 0.20, 1.15)
    accent_shaded = np.clip(accent_rgb[None, None, :] * accent_shade[..., None], 0.0, 255.0)
    out_rgb = out_rgb * (1.0 - red_strength[..., None]) + accent_shaded * red_strength[..., None]

    out_rgba = np.empty((h, w, 4), dtype=np.uint8)
    out_rgba[..., :3] = np.clip(np.rint(out_rgb), 0, 255).astype(np.uint8)
    out_rgba[..., 3] = 255
    return Image.fromarray(out_rgba, mode="RGBA"), body_mask


def _trim_transparent(img: Image.Image, pad_ratio: float = 0.04) -> Image.Image:
    """Crop empty transparent border while preserving aspect ratio + small padding."""
    rgba = img.convert("RGBA")
    bbox = rgba.getbbox()
    if not bbox:
        return rgba
    cropped = rgba.crop(bbox)
    cw, ch = cropped.size
    pad = max(2, int(round(max(cw, ch) * pad_ratio)))
    out = Image.new("RGBA", (cw + pad * 2, ch + pad * 2), (0, 0, 0, 0))
    out.alpha_composite(cropped, (pad, pad))
    return out


def _create_monogram_logo(
    brand_name: str,
    accent_color: str,
    text_color: str,
    size: int = 512,
) -> Image.Image:
    """Create a clean circular monogram logo when no logo PNG is provided."""
    words = [w for w in brand_name.strip().split() if w]
    if len(words) >= 2:
        initials = (words[0][0] + words[1][0]).upper()
    elif words:
        initials = words[0][:2].upper()
    else:
        initials = "AC"

    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    pad = int(size * 0.06)
    accent = _hex_to_rgb(accent_color)
    txt = _hex_to_rgb(_pick_contrast_color(accent_color, text_color))

    draw.ellipse(
        [pad, pad, size - pad, size - pad],
        fill=(*accent, 255),
        outline=(*txt, 255),
        width=max(4, size // 32),
    )

    font = load_font(int(size * 0.38), bold=True)
    bbox = draw.textbbox((0, 0), initials, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    draw.text(
        ((size - tw) // 2 - bbox[0], (size - th) // 2 - bbox[1]),
        initials,
        fill=(*txt, 255),
        font=font,
    )
    return img


def _load_or_create_logo(spec: LiverySpec, size: int = 512) -> Image.Image:
    if spec.logo_path:
        p = Path(spec.logo_path)
        if p.exists():
            try:
                with Image.open(p) as raw:
                    trimmed = _trim_transparent(raw, pad_ratio=0.03)
                    trimmed.thumbnail((size, size), Image.Resampling.LANCZOS)
                    return trimmed
            except Exception:
                pass
    return _create_monogram_logo(spec.brand_name, spec.accent_color, spec.text_color, size=size)


def _fit_into_box(img: Image.Image, target_w: int, target_h: int) -> Image.Image:
    """Proportionally scale img (up or down) to fit inside (target_w, target_h)."""
    iw, ih = img.size
    if iw <= 0 or ih <= 0:
        return img
    scale = min(target_w / float(iw), target_h / float(ih))
    nw = max(1, int(round(iw * scale)))
    nh = max(1, int(round(ih * scale)))
    if (nw, nh) == (iw, ih):
        return img.copy()
    return img.resize((nw, nh), Image.Resampling.LANCZOS)


def _paste_rotated(
    canvas: Image.Image,
    overlay: Image.Image,
    box_norm: list[float],
    rotation_deg: float,
) -> None:
    """Rotate overlay first (preserving aspect ratio), fit proportionally into box, and composite."""
    cw, ch = canvas.size
    x0, y0 = int(round(box_norm[0] * cw)), int(round(box_norm[1] * ch))
    x1, y1 = int(round(box_norm[2] * cw)), int(round(box_norm[3] * ch))
    bw, bh = max(8, x1 - x0), max(8, y1 - y0)

    layer = overlay.copy()
    if rotation_deg:
        layer = layer.rotate(rotation_deg, expand=True, resample=Image.Resampling.BICUBIC)
    layer = _fit_into_box(layer, bw, bh)

    px = x0 + (bw - layer.width) // 2
    py = y0 + (bh - layer.height) // 2
    canvas.alpha_composite(layer, (px, py))


def _render_wordmark(
    text: str,
    color_hex: str,
    width: int = 512,
    height: int = 128,
    uppercase: bool = False,
) -> Image.Image:
    """Render a transparent horizontal wordmark image fitted cleanly to (width, height)."""
    clean = (text or "").strip()
    if uppercase:
        clean = clean.upper()
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    if not clean:
        return img
    draw = ImageDraw.Draw(img)
    rgb = _hex_to_rgb(color_hex)

    pad_x = max(8, width // 32)
    pad_y = max(4, height // 12)
    avail_w = max(16, width - pad_x * 2)
    avail_h = max(12, height - pad_y * 2)

    font_size = int(avail_h * 0.92)
    font = load_font(font_size, bold=True)
    bbox = draw.textbbox((0, 0), clean, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    if (tw > avail_w or th > avail_h) and tw > 0 and th > 0:
        scale = min(avail_w / float(tw), avail_h / float(th))
        font_size = max(10, int(font_size * scale))
        font = load_font(font_size, bold=True)
        bbox = draw.textbbox((0, 0), clean, font=font)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]

    tx = (width - tw) // 2 - bbox[0]
    ty = (height - th) // 2 - bbox[1]
    draw.text((tx, ty), clean, fill=(*rgb, 255), font=font)
    return img


def _render_horizontal_lockup(
    logo_img: Image.Image,
    brand_name: str,
    text_color_hex: str,
    width: int = 340,
    height: int = 88,
) -> Image.Image:
    """Render a horizontal [logo | gap | brand_name] lockup (or wide logo alone to avoid duplication)."""
    canvas = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    clean = (brand_name or "").strip()
    is_wide_wordmark = logo_img.width > logo_img.height * 1.45

    if not clean or is_wide_wordmark:
        icon = _fit_into_box(logo_img, int(round(width * 0.92)), int(round(height * 0.92)))
        canvas.alpha_composite(icon, ((width - icon.width) // 2, (height - icon.height) // 2))
        return canvas

    max_logo_h = int(round(height * 0.88))
    max_logo_w = int(round(width * 0.34))
    icon = _fit_into_box(logo_img, max_logo_w, max_logo_h)

    gap = max(10, int(round(height * 0.16)))
    max_text_w = max(40, width - icon.width - gap - 8)
    rgb = _hex_to_rgb(text_color_hex)

    # Size font to fit remaining width and ~64% of lockup height
    draw = ImageDraw.Draw(canvas)
    font_size = max(14, int(round(height * 0.56)))
    font = load_font(font_size, bold=True)
    tb = draw.textbbox((0, 0), clean, font=font)
    tw, th = tb[2] - tb[0], tb[3] - tb[1]
    if tw > max_text_w and tw > 0:
        font_size = max(12, int(font_size * (max_text_w / float(tw))))
        font = load_font(font_size, bold=True)
        tb = draw.textbbox((0, 0), clean, font=font)
        tw, th = tb[2] - tb[0], tb[3] - tb[1]

    total_w = icon.width + gap + tw
    start_x = max(0, (width - total_w) // 2)
    icon_y = (height - icon.height) // 2
    canvas.alpha_composite(icon, (start_x, icon_y))

    text_x = start_x + icon.width + gap - tb[0]
    text_y = (height - th) // 2 - tb[1]
    draw.text((text_x, text_y), clean, fill=(*rgb, 255), font=font)
    return canvas


def _apply_uv_zones(
    canvas: Image.Image,
    template: dict[str, Any],
    spec: LiverySpec,
    logo_img: Image.Image,
) -> Image.Image:
    """Apply stripe wordmark replacement and verified hood/door/roof/hatch decals."""
    out = canvas.convert("RGBA")
    draw = ImageDraw.Draw(out, "RGBA")
    cw, ch = out.size
    accent_rgb = _hex_to_rgb(spec.accent_color)

    body_text_hex = _pick_contrast_color(spec.primary_color, spec.text_color)
    stripe_text_hex = _pick_contrast_color(spec.accent_color)

    # 1. Replace ABARTH inside side stripes while keeping outer pinstripes untouched
    for cfg in template.get("stripe_wordmark_boxes", {}).values():
        if not isinstance(cfg, dict) or "box" not in cfg:
            continue
        b = cfg["box"]
        rot = float(cfg.get("rotation", 0))
        x0, y0 = int(round(b[0] * cw)), int(round(b[1] * ch))
        x1, y1 = int(round(b[2] * cw)), int(round(b[3] * ch))
        draw.rectangle([x0, y0, x1, y1], fill=(*accent_rgb, 255))

        bw, bh = max(8, x1 - x0), max(8, y1 - y0)
        # Render horizontal text supersampled 2x so rotation is crisp, then paste into band
        strip_w = max(64, bh * 2)
        strip_h = max(24, bw * 2)
        wordmark = _render_wordmark(
            spec.brand_name,
            stripe_text_hex,
            width=strip_w,
            height=strip_h,
            uppercase=True,
        )
        rotated = wordmark.rotate(rot, expand=True, resample=Image.Resampling.BICUBIC)
        fitted = _fit_into_box(rotated, max(4, bw - 2), max(8, bh - 8))
        px = x0 + (bw - fitted.width) // 2
        py = y0 + (bh - fitted.height) // 2
        out.alpha_composite(fitted, (px, py))

    # 2. Composite verified UV zones (hood, left/right door lockups, roof, rear hatch)
    is_wide_wordmark = logo_img.width > logo_img.height * 1.45
    hood_wordmark = _render_wordmark(spec.brand_name, body_text_hex, width=560, height=152, uppercase=False)
    door_lockup = _render_horizontal_lockup(logo_img, spec.brand_name, body_text_hex, width=340, height=88)

    uv_zones = template.get("uv_zones", {})
    for cfg in uv_zones.values():
        if not isinstance(cfg, dict):
            continue
        kind = cfg.get("kind")
        rot = float(cfg.get("rotation", 0))

        if kind == "hood":
            if is_wide_wordmark and "logo_box" in cfg and "wordmark_box" in cfg:
                lb, wb = cfg["logo_box"], cfg["wordmark_box"]
                combined_box = [
                    min(lb[0], wb[0]),
                    lb[1],
                    max(lb[2], wb[2]),
                    wb[3],
                ]
                _paste_rotated(out, logo_img, combined_box, rot)
            else:
                if "logo_box" in cfg:
                    _paste_rotated(out, logo_img, cfg["logo_box"], rot)
                if "wordmark_box" in cfg:
                    _paste_rotated(out, hood_wordmark, cfg["wordmark_box"], rot)
            if "accent_line" in cfg:
                al = cfg["accent_line"]
                draw.rectangle(
                    [
                        int(round(al[0] * cw)),
                        int(round(al[1] * ch)),
                        int(round(al[2] * cw)),
                        int(round(al[3] * ch)),
                    ],
                    fill=(*accent_rgb, 255),
                )
        elif kind == "door_lockup" and "lockup_box" in cfg:
            _paste_rotated(out, door_lockup, cfg["lockup_box"], rot)
        elif kind == "logo_only" and "logo_box" in cfg:
            _paste_rotated(out, logo_img, cfg["logo_box"], rot)
        else:
            # Backwards compatibility for any generic template using legacy keys
            if "logo_box" in cfg:
                _paste_rotated(out, logo_img, cfg["logo_box"], rot)

    return out


def _build_livery_png(spec: LiverySpec, logo_img: Image.Image) -> Image.Image:
    """Create a 256x256 Assetto Corsa UI livery badge matching the clean Spotify badge style."""
    size = 256
    primary = np.array(_hex_to_rgb(spec.primary_color), dtype=np.float32)
    accent = np.array(_hex_to_rgb(spec.accent_color), dtype=np.float32)
    upper_left = tuple(np.clip(np.rint(primary * 0.82 + accent * 0.18), 0, 255).astype(int))
    lower_right = tuple(int(c) for c in primary)

    img = Image.new("RGBA", (size, size), (*lower_right, 255))
    draw = ImageDraw.Draw(img)
    draw.polygon([(0, 0), (size, 0), (0, size)], fill=(*upper_left, 255))

    badge = _fit_into_box(logo_img, 170, 170)
    img.alpha_composite(badge, ((size - badge.width) // 2, (size - badge.height) // 2))
    return img


def _build_preview_jpg_fallback(spec: LiverySpec, logo_img: Image.Image) -> Image.Image:
    """Fallback 2D preview card when reference 3D car renders are unavailable."""
    w, h = 1022, 574
    primary = _hex_to_rgb(spec.primary_color)
    accent = _hex_to_rgb(spec.accent_color)
    txt = _hex_to_rgb(_pick_contrast_color(spec.primary_color, spec.text_color))

    img = Image.new("RGB", (w, h), primary)
    draw = ImageDraw.Draw(img)
    draw.polygon([(0, h), (int(w * 0.62), 0), (int(w * 0.76), 0), (int(w * 0.14), h)], fill=accent)
    draw.rectangle([0, h - 10, w, h], fill=accent)

    badge = _fit_into_box(logo_img, 240, 240)
    img.paste(badge.convert("RGB"), (84, (h - badge.height) // 2 - 20), mask=badge.getchannel("A"))

    title_font = load_font(56, bold=True)
    sub_font = load_font(28, bold=False)
    meta_font = load_font(22, bold=True)
    draw.text((380, 175), spec.skin_name, fill=txt, font=title_font)
    draw.text((380, 250), f"#{spec.car_number}  |  {spec.team_name}", fill=txt, font=sub_font)
    draw.text((380, 295), f"{spec.driver_name} ({spec.country_name})", fill=txt, font=sub_font)
    draw.text((380, 355), f"PLATE: [{spec.country_code}] {spec.plate_text}", fill=txt, font=meta_font)
    return img


def _build_preview_jpg(
    spec: LiverySpec,
    logo_img: Image.Image,
    template: dict[str, Any],
) -> Image.Image:
    """Create a 1022x574 showroom render preview using the reference car photos."""
    anchor_dir = _resolve_skin_dir_optional(template, template.get("accent_source_skin", "black_red"))
    pearl_dir = _resolve_skin_dir_optional(template, template.get("body_mask_skin", "pearl"))
    br_prev_path = _find_file_ci(anchor_dir, "preview.jpg") if anchor_dir else None
    pearl_prev_path = _find_file_ci(pearl_dir, "preview.jpg") if pearl_dir else None

    if br_prev_path is None or pearl_prev_path is None:
        return _build_preview_jpg_fallback(spec, logo_img)

    with Image.open(br_prev_path) as br_raw, Image.open(pearl_prev_path) as p_raw:
        br_img = br_raw.convert("RGB")
        p_img = p_raw.convert("RGB").resize(br_img.size, Image.Resampling.BILINEAR)

    br_rgb = np.asarray(br_img, dtype=np.float32)
    p_rgb = np.asarray(p_img, dtype=np.float32)

    br_lum = (0.2126 * br_rgb[..., 0] + 0.7152 * br_rgb[..., 1] + 0.0722 * br_rgb[..., 2]) / 255.0
    p_lum = (0.2126 * p_rgb[..., 0] + 0.7152 * p_rgb[..., 1] + 0.0722 * p_rgb[..., 2]) / 255.0

    # Identify red stripes & mirror on the 3D car preview (including darker shaded red on stripe/mirror edge)
    br_r = br_rgb[..., 0]
    br_gb_max = np.maximum(br_rgb[..., 1], br_rgb[..., 2])
    red_mask = np.clip((br_r - br_gb_max - 10.0) / 28.0, 0.0, 1.0)

    # Identify painted car body panels via difference between pearl and black_red previews
    body_mask = np.clip((p_lum - br_lum - 0.10) / 0.22, 0.0, 1.0) * (1.0 - red_mask)

    primary_rgb = np.array(_hex_to_rgb(spec.primary_color), dtype=np.float32)
    accent_rgb = np.array(_hex_to_rgb(spec.accent_color), dtype=np.float32)

    # Modulate primary color with pearl shading and preserve bright glossy studio highlights
    p_shade = np.clip(p_lum / 0.78, 0.18, 1.15)
    spec_boost = np.maximum(0.0, br_lum - 0.35) * 0.65 * 255.0
    painted_body = np.clip(primary_rgb[None, None, :] * p_shade[..., None] + spec_boost[..., None], 0.0, 255.0)

    out_rgb = br_rgb * (1.0 - body_mask[..., None]) + painted_body * body_mask[..., None]

    # Recolor red mirror and side stripe to spec.accent_color
    accent_shade = np.clip(br_r / 200.0, 0.20, 1.15)
    accent_painted = np.clip(accent_rgb[None, None, :] * accent_shade[..., None], 0.0, 255.0)
    out_rgb = out_rgb * (1.0 - red_mask[..., None]) + accent_painted * red_mask[..., None]

    preview_rgba = Image.fromarray(np.clip(np.rint(out_rgb), 0, 255).astype(np.uint8), mode="RGB").convert("RGBA")

    # Composite slightly angled horizontal lockup onto the right door centered at (345, 308)
    body_text_hex = _pick_contrast_color(spec.primary_color, spec.text_color)
    door_lockup = _render_horizontal_lockup(logo_img, spec.brand_name, body_text_hex, width=340, height=88)
    scaled_lockup = _fit_into_box(door_lockup, 145, 42)
    angled = scaled_lockup.rotate(-14, expand=True, resample=Image.Resampling.BICUBIC)
    px = int(round(345 * (preview_rgba.width / 1022.0))) - angled.width // 2
    py = int(round(308 * (preview_rgba.height / 574.0))) - angled.height // 2
    preview_rgba.alpha_composite(angled, (px, py))

    return preview_rgba.convert("RGB")


def _build_skin_ini(template: dict[str, Any]) -> str:
    defaults = template.get("skin_ini_defaults", {})
    lines: list[str] = []
    for section, kv in defaults.items():
        lines.append(f"[{section}]")
        for key, val in kv.items():
            lines.append(f"{key}={val}")
        lines.append("")
    return "\n".join(lines).strip() + "\n"


def _build_ui_skin_json(spec: LiverySpec) -> str:
    payload = {
        "skinname": spec.skin_name,
        "drivername": spec.driver_name,
        "country": spec.country_name,
        "team": spec.team_name,
        "number": str(spec.car_number),
        "priority": 1,
    }
    return json.dumps(payload, indent=2) + "\n"


def compile_skin(
    spec: LiverySpec,
    output_dir: Optional[str | Path] = None,
) -> dict[str, Any]:
    """Compile a LiverySpec into a complete, game-ready Assetto Corsa skin directory."""
    template = load_car_template(spec.car_id)
    base_dir = _resolve_base_skin_dir(template, spec.base_skin)
    out_dir, used_ac_dir = resolve_output_dir(spec, output_dir=output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    tex_specs = template.get("textures", {})
    written_files: list[str] = []

    logo_img = _load_or_create_logo(spec, size=512)
    accent_rgb = _hex_to_rgb(spec.accent_color)

    # 1. SkinBase_DEFAULT.dds (DXT5, preserved base alpha channel!)
    skin_base_src = _find_file_ci(base_dir, "SkinBase_DEFAULT.dds")
    if skin_base_src is None:
        raise FileNotFoundError(f"SkinBase_DEFAULT.dds not found in {base_dir}")
    skin_base_cfg = tex_specs.get("SkinBase_DEFAULT.dds", {})
    base_rgba = read_dds_rgba(skin_base_src)
    base_alpha = base_rgba.getchannel("A").copy()  # Critical: AC metallic/detail mask

    recolored, _body_mask = _paint_body_and_accents(base_rgba, template, spec)
    composited = _apply_uv_zones(recolored, template, spec, logo_img)
    # Re-attach original base skin alpha channel before saving as DXT5
    composited.putalpha(base_alpha)

    skin_base_out = write_dds(
        composited,
        out_dir / "SkinBase_DEFAULT.dds",
        fmt=skin_base_cfg.get("format", "DXT5"),
        mipmaps=int(skin_base_cfg.get("mipmaps", 6)),
    )
    written_files.append(str(skin_base_out))

    # 2. Plate_D.dds & Plate_NM.dds (DXT1, 9 mipmaps)
    plate_d_cfg = tex_specs.get("Plate_D.dds", {})
    plate_nm_cfg = tex_specs.get("Plate_NM.dds", {})
    plate_d_img, plate_nm_img = generate_plate_textures(
        plate_text=spec.plate_text,
        country_code=spec.country_code,
        accent_color=spec.accent_color,
        width=int(plate_d_cfg.get("width", 1024)),
        height=int(plate_d_cfg.get("height", 256)),
        primary_color=spec.primary_color,
        text_color=spec.text_color,
        logo_img=logo_img,
    )
    plate_d_out = write_dds(
        plate_d_img,
        out_dir / "Plate_D.dds",
        fmt=plate_d_cfg.get("format", "DXT1"),
        mipmaps=int(plate_d_cfg.get("mipmaps", 9)),
    )
    plate_nm_out = write_dds(
        plate_nm_img,
        out_dir / "Plate_NM.dds",
        fmt=plate_nm_cfg.get("format", "DXT1"),
        mipmaps=int(plate_nm_cfg.get("mipmaps", 9)),
    )
    written_files.extend([str(plate_d_out), str(plate_nm_out)])

    # 3. ac_crew.dds (DXT3, 1 mipmap, tinted to accent color)
    crew_src = _find_file_ci(base_dir, "ac_crew.dds")
    crew_cfg = tex_specs.get("ac_crew.dds", {})
    if crew_src is not None:
        crew_rgba = read_dds_rgba(crew_src)
        crew_alpha = crew_rgba.getchannel("A").copy()
        crew_tinted = _recolor_preserving_shading(crew_rgba, accent_rgb, strength=0.65)
        crew_tinted.putalpha(crew_alpha)
        crew_out = write_dds(
            crew_tinted,
            out_dir / "ac_crew.dds",
            fmt=crew_cfg.get("format", "DXT3"),
            mipmaps=int(crew_cfg.get("mipmaps", 1)),
        )
        written_files.append(str(crew_out))

    # 4. MAT_plancia.dds (DXT5, 5 mipmaps, dashboard accent)
    dash_src = _find_file_ci(base_dir, "MAT_plancia.dds")
    dash_cfg = tex_specs.get("MAT_plancia.dds", {})
    dash_w = int(dash_cfg.get("width", 16))
    dash_h = int(dash_cfg.get("height", 16))
    if dash_src is not None:
        dash_rgba = read_dds_rgba(dash_src).resize((dash_w, dash_h), Image.Resampling.BILINEAR)
        dash_alpha = dash_rgba.getchannel("A").copy()
        dash_img = Image.new("RGBA", (dash_w, dash_h), (*accent_rgb, 255))
        dash_img.putalpha(dash_alpha)
    else:
        dash_img = Image.new("RGBA", (dash_w, dash_h), (*accent_rgb, 255))
    dash_out = write_dds(
        dash_img,
        out_dir / "MAT_plancia.dds",
        fmt=dash_cfg.get("format", "DXT5"),
        mipmaps=int(dash_cfg.get("mipmaps", 5)),
    )
    written_files.append(str(dash_out))

    # 5. metal_detail.dds (uncompressed BGRA32, copy directly from base skin)
    metal_src = _find_file_ci(base_dir, "metal_detail.dds")
    if metal_src is not None:
        metal_out = out_dir / "metal_detail.dds"
        shutil.copy2(metal_src, metal_out)
        written_files.append(str(metal_out))

    # 6. livery.png, preview.jpg, ui_skin.json, skin.ini
    livery_path = out_dir / "livery.png"
    _build_livery_png(spec, logo_img).save(livery_path, format="PNG")
    written_files.append(str(livery_path))

    preview_path = out_dir / "preview.jpg"
    _build_preview_jpg(spec, logo_img, template).save(preview_path, format="JPEG", quality=92)
    written_files.append(str(preview_path))

    ui_skin_path = out_dir / "ui_skin.json"
    ui_skin_path.write_text(_build_ui_skin_json(spec), encoding="utf-8")
    written_files.append(str(ui_skin_path))

    skin_ini_path = out_dir / "skin.ini"
    skin_ini_path.write_text(_build_skin_ini(template), encoding="utf-8")
    written_files.append(str(skin_ini_path))

    return {
        "status": "ok",
        "car_id": spec.car_id,
        "skin_folder_name": spec.skin_folder_name,
        "skin_name": spec.skin_name,
        "output_dir": str(out_dir),
        "used_ac_cars_dir": used_ac_dir,
        "base_skin": spec.base_skin,
        "files": written_files,
    }
