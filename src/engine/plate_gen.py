"""License plate diffuse (Plate_D.dds) and normal map (Plate_NM.dds) generator."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    if len(h) == 3:
        h = "".join(ch * 2 for ch in h)
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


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
) -> tuple[Image.Image, Image.Image]:
    """Generate diffuse (Plate_D) and embossed normal map (Plate_NM) PIL images."""
    text = (plate_text or "CUSTOM").strip().upper()[:8]
    code = (country_code or "BE").strip().upper()[:2]
    accent_rgb = _hex_to_rgb(accent_color)

    # Diffuse plate image
    diffuse = Image.new("RGBA", (width, height), (242, 242, 240, 255))
    draw = ImageDraw.Draw(diffuse)

    # Heightfield for normal map (0.0 = flat, 1.0 = raised)
    height_img = Image.new("L", (width, height), 0)
    hdraw = ImageDraw.Draw(height_img)

    # Outer border
    pad = max(6, height // 32)
    border_w = max(4, height // 40)
    draw.rounded_rectangle(
        [pad, pad, width - pad, height - pad],
        radius=18,
        outline=(24, 24, 26, 255),
        width=border_w,
    )
    hdraw.rounded_rectangle(
        [pad, pad, width - pad, height - pad],
        radius=18,
        outline=220,
        width=border_w,
    )

    # EU-style left country band
    band_w = int(width * 0.115)
    draw.rectangle([pad + border_w // 2, pad + border_w // 2, pad + band_w, height - pad - border_w // 2], fill=(0, 51, 153, 255))

    # Small circle of dots representing EU band emblem
    cx = pad + band_w // 2
    cy = int(height * 0.34)
    ring_r = int(band_w * 0.25)
    dot_r = max(2, int(ring_r * 0.14))
    for i in range(12):
        angle = (2.0 * np.pi * i) / 12.0
        dx = int(round(cx + np.cos(angle) * ring_r))
        dy = int(round(cy + np.sin(angle) * ring_r))
        draw.ellipse([dx - dot_r, dy - dot_r, dx + dot_r, dy + dot_r], fill=(255, 204, 0, 255))

    code_font = load_font(int(height * 0.26), bold=True)
    bbox = draw.textbbox((0, 0), code, font=code_font)
    cw, ch = bbox[2] - bbox[0], bbox[3] - bbox[1]
    draw.text(
        (cx - cw // 2, int(height * 0.72) - ch // 2 - bbox[1]),
        code,
        fill=(255, 255, 255, 255),
        font=code_font,
    )

    # Subtle accent bar on the right edge
    stripe_w = max(8, width // 72)
    draw.rectangle(
        [width - pad - border_w - stripe_w, pad + border_w, width - pad - border_w, height - pad - border_w],
        fill=(*accent_rgb, 255),
    )

    # Main plate text fitted to the remaining area
    area_left = pad + band_w + 20
    area_right = width - pad - border_w - stripe_w - 20
    area_w = max(64, area_right - area_left)

    font_size = int(height * 0.62)
    font = load_font(font_size, bold=True)
    tb = draw.textbbox((0, 0), text, font=font)
    tw, th = tb[2] - tb[0], tb[3] - tb[1]
    if tw > area_w and tw > 0:
        scaled = max(18, int(font_size * (area_w / float(tw))))
        font = load_font(scaled, bold=True)
        tb = draw.textbbox((0, 0), text, font=font)
        tw, th = tb[2] - tb[0], tb[3] - tb[1]

    tx = area_left + (area_w - tw) // 2 - tb[0]
    ty = (height - th) // 2 - tb[1]
    draw.text((tx, ty), text, fill=(18, 18, 22, 255), font=font)
    hdraw.text((tx, ty), text, fill=255, font=font)

    # Slight blur on heightfield creates smooth embossed bevels
    height_smooth = height_img.filter(ImageFilter.GaussianBlur(radius=1.8))
    h_arr = np.asarray(height_smooth, dtype=np.float32) / 255.0
    normal_rgb = _height_to_normal_map(h_arr, strength=3.2)

    return diffuse, normal_rgb.convert("RGBA")
