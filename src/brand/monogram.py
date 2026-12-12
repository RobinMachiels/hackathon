from __future__ import annotations

import hashlib
import io
import math
import os
import re
from typing import Optional

from PIL import Image, ImageChops, ImageDraw, ImageFont

from src.brand.palette import contrast_ratio, pick_text_color


_FILLER_WORDS = frozenset(
    {
        "the",
        "a",
        "an",
        "of",
        "for",
        "and",
        "logo",
        "icon",
        "emblem",
        "badge",
        "racing",
        "team",
        "motorsport",
        "livery",
        "skin",
        "car",
        "design",
        "lettering",
    }
)

_HEX_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")

_MOTORSPORT_PALETTES: tuple[tuple[str, str], ...] = (
    ("#B80F1A", "#F5C518"),
    ("#0B2545", "#FF5A1F"),
    ("#14171C", "#E10600"),
    ("#0A4A38", "#E6C229"),
    ("#1B3B82", "#38BDF8"),
    ("#2B193D", "#FF2E93"),
    ("#1C2541", "#5BC0BE"),
    ("#8C1D18", "#F4F5F7"),
)

_FONT_CANDIDATES: tuple[str, ...] = (
    "arialbd.ttf",
    "segoeuib.ttf",
    "DejaVuSans-Bold.ttf",
    "LiberationSans-Bold.ttf",
    r"C:\Windows\Fonts\arialbd.ttf",
    r"C:\Windows\Fonts\segoeuib.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
)


# ---------- Color & Font Helpers ----------


def _is_valid_hex(color: Optional[str]) -> bool:
    return bool(color and _HEX_RE.match(color.strip()))


def _hex_to_rgba(hex_color: str, alpha: int = 255) -> tuple[int, int, int, int]:
    cleaned = hex_color.strip().lstrip("#")
    r = int(cleaned[0:2], 16)
    g = int(cleaned[2:4], 16)
    b = int(cleaned[4:6], 16)
    return (r, g, b, alpha)


def _blend_hex(hex_a: str, hex_b: str, weight_b: float) -> tuple[int, int, int, int]:
    ra, ga, ba, _ = _hex_to_rgba(hex_a)
    rb, gb, bb, _ = _hex_to_rgba(hex_b)
    t = max(0.0, min(1.0, weight_b))
    return (
        int(round(ra * (1.0 - t) + rb * t)),
        int(round(ga * (1.0 - t) + gb * t)),
        int(round(ba * (1.0 - t) + bb * t)),
        255,
    )


# Resolve primary and accent #RRGGBB colors using valid inputs or SHA-256 fallback.
def _resolve_colors(
    seed_text: str,
    primary_color: Optional[str],
    accent_color: Optional[str],
) -> tuple[str, str]:
    digest = hashlib.sha256((seed_text or "AC").strip().lower().encode("utf-8")).digest()
    idx = int.from_bytes(digest[:4], "big") % len(_MOTORSPORT_PALETTES)
    def_primary, def_accent = _MOTORSPORT_PALETTES[idx]

    primary = primary_color.strip().upper() if _is_valid_hex(primary_color) else def_primary
    if _is_valid_hex(accent_color):
        accent = accent_color.strip().upper()
    else:
        accent = def_accent

    # ensure accent stands apart from primary if both resolve too close
    if contrast_ratio(primary, accent) < 2.0:
        accent = "#F5F6F8" if contrast_ratio(primary, "#F5F6F8") >= contrast_ratio(primary, "#14161A") else "#14161A"
    return primary, accent


# Load a bold system TrueType font at pixel_size, falling back to Pillow default.
def _load_bold_font(pixel_size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for candidate in _FONT_CANDIDATES:
        if os.path.sep in candidate and not os.path.exists(candidate):
            continue
        try:
            return ImageFont.truetype(candidate, size=pixel_size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size=pixel_size)
    except TypeError:
        return ImageFont.load_default()


# ---------- Initials & Monogram Crest ----------


# Extract 1 to 2 uppercase alphanumeric initials, ignoring common filler words.
def extract_initials(text: str) -> str:
    cleaned = re.sub(r"['\u2019]s\b", "", text or "", flags=re.IGNORECASE)
    raw_tokens = [
        re.sub(r"[^A-Za-z0-9]", "", tok)
        for tok in re.split(r"[\s\-_/.,:;+]+", cleaned)
    ]
    raw_tokens = [tok for tok in raw_tokens if tok]
    if not raw_tokens:
        return "AC"

    meaningful = [tok for tok in raw_tokens if tok.lower() not in _FILLER_WORDS]
    tokens = meaningful if meaningful else raw_tokens

    if len(tokens) >= 2:
        return (tokens[0][0] + tokens[1][0]).upper()
    single = tokens[0].upper()
    return single[:2] if len(single) >= 2 else single


# Render a 2x supersampled motorsport circular emblem as transparent RGBA PNG bytes.
def generate_monogram_logo(
    label: str,
    *,
    primary_color: Optional[str] = None,
    accent_color: Optional[str] = None,
    size: int = 512,
) -> bytes:
    target_size = max(32, int(size))
    ss = target_size * 2
    primary_hex, accent_hex = _resolve_colors(label, primary_color, accent_color)
    text_hex = pick_text_color(primary_hex)
    initials = extract_initials(label)

    # draw inner badge onto its own layer so diagonal stripes clip cleanly inside the circle
    canvas = Image.new("RGBA", (ss, ss), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)

    pad = int(round(ss * 0.06))
    outer_box = (pad, pad, ss - pad, ss - pad)
    ring_width = max(4, int(round(ss * 0.055)))
    inner_pad = pad + ring_width
    inner_box = (inner_pad, inner_pad, ss - inner_pad, ss - inner_pad)

    # outer accent ring and subtle dark/light rim separator
    draw.ellipse(outer_box, fill=_hex_to_rgba(accent_hex))

    badge_layer = Image.new("RGBA", (ss, ss), (0, 0, 0, 0))
    badge_draw = ImageDraw.Draw(badge_layer)
    badge_draw.rectangle((0, 0, ss, ss), fill=_hex_to_rgba(primary_hex))

    # diagonal racing stripe blended gently so centered initials retain >= 4.5 contrast
    stripe_color = _blend_hex(primary_hex, accent_hex, 0.24)
    stripe_band = [
        (int(ss * 0.14), ss),
        (int(ss * 0.34), ss),
        (int(ss * 0.86), 0),
        (int(ss * 0.66), 0),
    ]
    badge_draw.polygon(stripe_band, fill=stripe_color)

    thin_stripe = [
        (int(ss * 0.37), ss),
        (int(ss * 0.42), ss),
        (int(ss * 0.94), 0),
        (int(ss * 0.89), 0),
    ]
    badge_draw.polygon(thin_stripe, fill=_blend_hex(primary_hex, accent_hex, 0.16))

    inner_mask = Image.new("L", (ss, ss), 0)
    mask_draw = ImageDraw.Draw(inner_mask)
    mask_draw.ellipse(inner_box, fill=255)
    badge_layer.putalpha(ImageChops.multiply(badge_layer.getchannel("A"), inner_mask))

    canvas.alpha_composite(badge_layer)

    # crisp inner pinstripe ring inside the badge perimeter
    pinstripe_pad = inner_pad + max(3, int(round(ss * 0.025)))
    pinstripe_box = (pinstripe_pad, pinstripe_pad, ss - pinstripe_pad, ss - pinstripe_pad)
    draw.ellipse(
        pinstripe_box,
        outline=_blend_hex(primary_hex, text_hex, 0.35),
        width=max(2, int(round(ss * 0.008))),
    )

    # center bold initials optically using glyph bounding box
    font_size = int(round(ss * (0.42 if len(initials) == 1 else 0.35)))
    font = _load_bold_font(font_size)
    bbox = draw.textbbox((0, 0), initials, font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    tx = (ss - tw) / 2.0 - bbox[0]
    ty = (ss - th) / 2.0 - bbox[1]

    # subtle drop shadow behind text for extra depth without hurting contrast
    shadow_offset = max(2, int(round(ss * 0.01)))
    shadow_color = (0, 0, 0, 75) if text_hex == "#F5F5F5" else (255, 255, 255, 65)
    draw.text((tx + shadow_offset, ty + shadow_offset), initials, font=font, fill=shadow_color)
    draw.text((tx, ty), initials, font=font, fill=_hex_to_rgba(text_hex))

    final_img = canvas.resize((target_size, target_size), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    final_img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


# ---------- Fallback Geometric Pattern Generator ----------


def _choose_pattern_style(prompt: str) -> str:
    lowered = (prompt or "").lower()
    if "carbon" in lowered or "hex" in lowered:
        return "carbon"
    if "camo" in lowered:
        return "camo"
    if "stripe" in lowered or "chevron" in lowered:
        return "chevron"
    digest = hashlib.sha256(lowered.strip().encode("utf-8")).digest()
    styles = ("carbon", "camo", "chevron")
    return styles[digest[0] % len(styles)]


def _draw_carbon_hex(
    draw: ImageDraw.ImageDraw,
    w: int,
    h: int,
    primary_hex: str,
    accent_hex: str,
) -> None:
    mid_tone = _blend_hex(primary_hex, "#FFFFFF", 0.14)
    dark_tone = _blend_hex(primary_hex, "#000000", 0.25)
    accent_rgba = _hex_to_rgba(accent_hex)

    radius = max(14.0, min(w, h) / 14.0)
    dx = radius * 1.5
    dy = radius * math.sqrt(3.0)
    cols = int(math.ceil(w / dx)) + 3
    rows = int(math.ceil(h / dy)) + 3

    for col in range(-1, cols):
        cx = col * dx
        y_shift = (dy / 2.0) if (col % 2) else 0.0
        for row in range(-1, rows):
            cy = row * dy + y_shift
            pts = [
                (
                    cx + (radius * 0.88) * math.cos(math.radians(60 * k)),
                    cy + (radius * 0.88) * math.sin(math.radians(60 * k)),
                )
                for k in range(6)
            ]
            # alternate carbon weave cells with subtle accent racing diagonal
            diag = (col + row) % 7 == 0
            fill_col = accent_rgba if diag else (mid_tone if (col + row) % 2 == 0 else dark_tone)
            draw.polygon(pts, fill=fill_col, outline=mid_tone)


def _draw_racing_camo(
    draw: ImageDraw.ImageDraw,
    w: int,
    h: int,
    prompt: str,
    primary_hex: str,
    accent_hex: str,
) -> None:
    digest = hashlib.sha256((prompt or "camo").encode("utf-8")).digest()
    mid_dark = _blend_hex(primary_hex, "#000000", 0.28)
    mid_light = _blend_hex(primary_hex, "#FFFFFF", 0.18)
    accent_soft = _blend_hex(primary_hex, accent_hex, 0.55)
    accent_full = _hex_to_rgba(accent_hex)
    palette = (mid_dark, mid_light, accent_soft, accent_full)

    # deterministic angular geometric shards tiled over the canvas
    state = int.from_bytes(digest[:8], "big")
    for idx in range(36):
        state = (state * 6364136223846793005 + 1442695040888963407) & ((1 << 64) - 1)
        cx = ((state >> 16) % max(1, w + 120)) - 60
        state = (state * 6364136223846793005 + 1) & ((1 << 64) - 1)
        cy = ((state >> 16) % max(1, h + 120)) - 60

        verts: list[tuple[int, int]] = []
        n_verts = 3 + (idx % 3)
        base_r = max(40, int(min(w, h) * (0.14 + (idx % 4) * 0.06)))
        for k in range(n_verts):
            state = (state * 6364136223846793005 + 1) & ((1 << 64) - 1)
            angle = (2.0 * math.pi * k / n_verts) + (((state >> 20) % 100) / 100.0) * 0.6
            rad = base_r * (0.65 + (((state >> 32) % 70) / 100.0))
            verts.append((int(cx + rad * math.cos(angle)), int(cy + rad * math.sin(angle))))
        draw.polygon(verts, fill=palette[idx % len(palette)])


def _draw_racing_chevrons(
    draw: ImageDraw.ImageDraw,
    w: int,
    h: int,
    primary_hex: str,
    accent_hex: str,
) -> None:
    mid_tone = _blend_hex(primary_hex, "#FFFFFF", 0.14)
    dark_tone = _blend_hex(primary_hex, "#000000", 0.25)
    accent_rgba = _hex_to_rgba(accent_hex)

    step = max(24, int(round(min(w, h) / 7.0)))
    cx = w // 2
    band_idx = 0
    for y in range(-w, h + w, step):
        pts = [
            (0, y),
            (cx, y - cx // 2),
            (w, y),
            (w, y + step // 2),
            (cx, y - cx // 2 + step // 2),
            (0, y + step // 2),
        ]
        if band_idx % 3 == 0:
            color = accent_rgba
        elif band_idx % 2 == 0:
            color = mid_tone
        else:
            color = dark_tone
        draw.polygon(pts, fill=color)
        band_idx += 1


# Render a full-bleed RGBA geometric motorsport pattern PNG with no transparent holes.
def generate_fallback_pattern(
    prompt: str,
    *,
    primary_color: Optional[str] = None,
    accent_color: Optional[str] = None,
    width: int = 512,
    height: int = 512,
) -> bytes:
    w = max(32, int(width))
    h = max(32, int(height))
    primary_hex, accent_hex = _resolve_colors(prompt, primary_color, accent_color)
    style = _choose_pattern_style(prompt)

    img = Image.new("RGBA", (w, h), _hex_to_rgba(primary_hex))
    draw = ImageDraw.Draw(img)

    if style == "carbon":
        _draw_carbon_hex(draw, w, h, primary_hex, accent_hex)
    elif style == "camo":
        _draw_racing_camo(draw, w, h, prompt, primary_hex, accent_hex)
    else:
        _draw_racing_chevrons(draw, w, h, primary_hex, accent_hex)

    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()
