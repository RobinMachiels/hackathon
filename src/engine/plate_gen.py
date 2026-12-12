"""License plate diffuse (Plate_D.dds) and normal map (Plate_NM.dds) generator."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    if len(h) == 3:
        h = "".join(ch * 2 for ch in h)
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _relative_luminance(rgb: tuple[int, int, int]) -> float:
    return (0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]) / 255.0


def load_font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Load a clean sans-serif font available on Windows or macOS/Linux."""
    candidates = [
        "C:/Windows/Fonts/arialbd.ttf" if bold else "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/segoeuib.ttf" if bold else "C:/Windows/Fonts/segoeui.ttf",
        "C:/Windows/Fonts/consolab.ttf",
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    ]
    for path in candidates:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def _height_to_normal_map(height_map: np.ndarray, strength: float = 3.0) -> Image.Image:
    """Convert a float32 [0, 1] heightfield to a tangent-space RGB normal map."""
    dx = (np.roll(height_map, -1, axis=1) - np.roll(height_map, 1, axis=1)) * strength
    dy = (np.roll(height_map, -1, axis=0) - np.roll(height_map, 1, axis=0)) * strength
    # Zero out wrapped border edges
    dx[:, 0] = dx[:, -1] = 0.0
    dy[0, :] = dy[-1, :] = 0.0

    nx = -dx
    ny = dy
    nz = np.ones_like(height_map)
    length = np.sqrt(nx * nx + ny * ny + nz * nz) + 1e-8
    nx /= length
    ny /= length
    nz /= length

    rgb = np.stack(
        [
            np.clip((nx * 0.5 + 0.5) * 255.0, 0, 255),
            np.clip((ny * 0.5 + 0.5) * 255.0, 0, 255),
            np.clip((nz * 0.5 + 0.5) * 255.0, 0, 255),
        ],
        axis=-1,
    ).astype(np.uint8)
    return Image.fromarray(rgb, mode="RGB")


def generate_plate_textures(
    plate_text: str,
    country_code: str = "BE",
    accent_color: str = "#1DB954",
    width: int = 1024,
    height: int = 256,
    primary_color: str = "#121212",
    text_color: str = "#F5F5F5",
    logo_img: Optional[Image.Image] = None,
) -> tuple[Image.Image, Image.Image]:
    """Generate dark branded diffuse (Plate_D) and embossed normal map (Plate_NM) PIL images."""
    text = (plate_text or "CUSTOM").strip().upper()[:8]
    code = (country_code or "BE").strip().upper()[:2]
    accent_rgb = _hex_to_rgb(accent_color)

    # Dark metallic plate body matching reference Spotify plate style
    diffuse = Image.new("RGBA", (width, height), (20, 20, 20, 255))
    draw = ImageDraw.Draw(diffuse)

    # Heightfield for normal map (0 = flat, 255 = raised)
    height_img = Image.new("L", (width, height), 0)
    hdraw = ImageDraw.Draw(height_img)

    # Metallic outer border
    pad_x = max(8, int(round(width * 0.012)))
    pad_y = max(8, int(round(height * 0.047)))
    border_w = max(4, height // 42)
    draw.rounded_rectangle(
        [pad_x, pad_y, width - pad_x, height - pad_y],
        radius=20,
        fill=(20, 20, 20, 255),
        outline=(74, 74, 74, 255),
        width=border_w,
    )
    hdraw.rounded_rectangle(
        [pad_x, pad_y, width - pad_x, height - pad_y],
        radius=20,
        outline=220,
        width=border_w,
    )

    # Left vertical accent band (matches x=18..130, y=18..238 at 1024x256)
    band_left = int(round(width * 0.0176))
    band_top = int(round(height * 0.0703))
    band_right = int(round(width * 0.1270))
    band_bottom = int(round(height * 0.9297))
    draw.rounded_rectangle(
        [band_left, band_top, band_right, band_bottom],
        radius=12,
        fill=(*accent_rgb, 255),
    )

    band_cx = (band_left + band_right) // 2
    band_w = band_right - band_left

    # Small icon in the upper half of the left accent band (if provided)
    if logo_img is not None:
        badge_size = max(24, int(round(min(band_w * 0.72, height * 0.30))))
        badge = logo_img.convert("RGBA").copy()
        badge.thumbnail((badge_size, badge_size), Image.Resampling.LANCZOS)
        # Draw dark circular backing pill if accent and logo overlap closely
        pill_r = badge_size // 2 + 4
        pill_cy = band_top + int(round((band_bottom - band_top) * 0.30))
        draw.ellipse(
            [band_cx - pill_r, pill_cy - pill_r, band_cx + pill_r, pill_cy + pill_r],
            fill=(18, 18, 18, 225),
        )
        bx = band_cx - badge.width // 2
        by = pill_cy - badge.height // 2
        diffuse.alpha_composite(badge, (bx, by))
    else:
        # Clean emblem ring fallback
        ring_r = max(10, int(band_w * 0.25))
        ring_cy = band_top + int(round((band_bottom - band_top) * 0.30))
        dot_r = max(2, int(ring_r * 0.14))
        ink = (18, 18, 18, 255) if _relative_luminance(accent_rgb) > 0.45 else (245, 245, 245, 255)
        for i in range(12):
            angle = (2.0 * np.pi * i) / 12.0
            dx = int(round(band_cx + np.cos(angle) * ring_r))
            dy = int(round(ring_cy + np.sin(angle) * ring_r))
            draw.ellipse([dx - dot_r, dy - dot_r, dx + dot_r, dy + dot_r], fill=ink)

    # High-contrast 2-letter country code in lower half of left accent band
    code_ink = (18, 18, 18, 255) if _relative_luminance(accent_rgb) > 0.42 else (245, 245, 245, 255)
    code_font = load_font(max(16, int(height * 0.23)), bold=True)
    cb = draw.textbbox((0, 0), code, font=code_font)
    cw, ch = cb[2] - cb[0], cb[3] - cb[1]
    code_cy = band_top + int(round((band_bottom - band_top) * 0.76))
    draw.text(
        (band_cx - cw // 2 - cb[0], code_cy - ch // 2 - cb[1]),
        code,
        fill=code_ink,
        font=code_font,
    )

    # Main plate text in crisp off-white centered across x=150..990 (at 1024px)
    area_left = int(round(width * 0.1465))
    area_right = int(round(width * 0.9668))
    area_w = max(64, area_right - area_left)

    font_size = int(height * 0.64)
    font = load_font(font_size, bold=True)
    tb = draw.textbbox((0, 0), text, font=font)
    tw, th = tb[2] - tb[0], tb[3] - tb[1]
    if tw > area_w and tw > 0:
        scaled = max(18, int(font_size * (area_w / float(tw))))
        font = load_font(scaled, bold=True)
        tb = draw.textbbox((0, 0), text, font=font)
        tw, th = tb[2] - tb[0], tb[3] - tb[1]

    tx = area_left + (area_w - tw) // 2 - tb[0]
    ty = int(round(height * 0.46)) - th // 2 - tb[1]
    plate_fg = (245, 245, 245, 255)
    draw.text((tx, ty), text, fill=plate_fg, font=font)
    hdraw.text((tx, ty), text, fill=255, font=font)

    # Crisp 8px accent underline bar beneath plate text (x=185..955, y=224..232 at 1024x256)
    bar_x0 = int(round(width * 0.1807))
    bar_x1 = int(round(width * 0.9326))
    bar_y0 = int(round(height * 0.8750))
    bar_y1 = max(bar_y0 + 3, int(round(height * 0.90625)))
    draw.rectangle([bar_x0, bar_y0, bar_x1, bar_y1], fill=(*accent_rgb, 255))

    # Slight blur on heightfield creates smooth embossed bevels
    height_smooth = height_img.filter(ImageFilter.GaussianBlur(radius=1.8))
    h_arr = np.asarray(height_smooth, dtype=np.float32) / 255.0
    normal_rgb = _height_to_normal_map(h_arr, strength=3.2)

    return diffuse, normal_rgb.convert("RGBA")
