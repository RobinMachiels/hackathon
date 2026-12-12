from __future__ import annotations

import hashlib
from html.parser import HTMLParser
import io
import re
from typing import Optional

import numpy as np
from PIL import Image
import requests

USER_AGENT = "ACLiveryMCP/1.0 (https://github.com/ac-livery-mcp; hackathon)"

# ---------- Curated Brand Registry ----------

CURATED_BRANDS: dict[str, dict] = {
    "spotify": {
        "brand_name": "Spotify",
        "domain": "spotify.com",
        "primary_color": "#121212",
        "accent_color": "#1DB954",
        "text_color": "#F5F5F5",
        "base_skin": "black_red",
        "country_code": "SE",
        "country_name": "Sweden",
        "plate_text": "SPOTIFY",
    },
    "red bull": {
        "brand_name": "Red Bull",
        "domain": "redbull.com",
        "primary_color": "#061A40",
        "accent_color": "#DB0A40",
        "text_color": "#F5F5F5",
        "base_skin": "black_red",
        "country_code": "AT",
        "country_name": "Austria",
        "plate_text": "REDBULL",
    },
    "ikea": {
        "brand_name": "IKEA",
        "domain": "ikea.com",
        "primary_color": "#0058A3",
        "accent_color": "#FFDA1A",
        "text_color": "#F5F5F5",
        "base_skin": "black_red",
        "country_code": "SE",
        "country_name": "Sweden",
        "plate_text": "IKEA",
    },
    "ferrari": {
        "brand_name": "Ferrari",
        "domain": "ferrari.com",
        "primary_color": "#C80000",
        "accent_color": "#FFF200",
        "text_color": "#F5F5F5",
        "base_skin": "black_red",
        "country_code": "IT",
        "country_name": "Italy",
        "plate_text": "FERRARI",
    },
    "gulf": {
        "brand_name": "Gulf",
        "domain": "gulfoilltd.com",
        "primary_color": "#9CD9F5",
        "accent_color": "#C83E00",
        "text_color": "#111111",
        "base_skin": "0_white_scorpion",
        "country_code": "US",
        "country_name": "United States",
        "plate_text": "GULF",
    },
    "martini": {
        "brand_name": "Martini",
        "domain": "martini.com",
        "primary_color": "#F5F6F8",
        "accent_color": "#0033A0",
        "text_color": "#111111",
        "base_skin": "0_white_scorpion",
        "country_code": "IT",
        "country_name": "Italy",
        "plate_text": "MARTINI",
    },
    "monster energy": {
        "brand_name": "Monster Energy",
        "domain": "monsterenergy.com",
        "primary_color": "#111111",
        "accent_color": "#95D600",
        "text_color": "#F5F5F5",
        "base_skin": "black_red",
        "country_code": "US",
        "country_name": "United States",
        "plate_text": "MONSTER",
    },
    "shell": {
        "brand_name": "Shell",
        "domain": "shell.com",
        "primary_color": "#FBCE07",
        "accent_color": "#DD1D21",
        "text_color": "#111111",
        "base_skin": "0_white_scorpion",
        "country_code": "GB",
        "country_name": "United Kingdom",
        "plate_text": "SHELL",
    },
    "castrol": {
        "brand_name": "Castrol",
        "domain": "castrol.com",
        "primary_color": "#F4F6F4",
        "accent_color": "#007A33",
        "text_color": "#111111",
        "base_skin": "0_white_scorpion",
        "country_code": "GB",
        "country_name": "United Kingdom",
        "plate_text": "CASTROL",
    },
    "dhl": {
        "brand_name": "DHL",
        "domain": "dhl.com",
        "primary_color": "#FFCC00",
        "accent_color": "#D40511",
        "text_color": "#111111",
        "base_skin": "0_white_scorpion",
        "country_code": "DE",
        "country_name": "Germany",
        "plate_text": "DHL",
    },
    "nike": {
        "brand_name": "Nike",
        "domain": "nike.com",
        "primary_color": "#111111",
        "accent_color": "#F5F5F5",
        "text_color": "#F5F5F5",
        "base_skin": "black_red",
        "country_code": "US",
        "country_name": "United States",
        "plate_text": "NIKE",
    },
    "adidas": {
        "brand_name": "Adidas",
        "domain": "adidas.com",
        "primary_color": "#141414",
        "accent_color": "#F5F6F8",
        "text_color": "#F5F5F5",
        "base_skin": "black_red",
        "country_code": "DE",
        "country_name": "Germany",
        "plate_text": "ADIDAS",
    },
    "coca-cola": {
        "brand_name": "Coca-Cola",
        "domain": "coca-cola.com",
        "primary_color": "#C40008",
        "accent_color": "#F5F5F5",
        "text_color": "#F5F5F5",
        "base_skin": "black_red",
        "country_code": "US",
        "country_name": "United States",
        "plate_text": "COCACOLA",
    },
    "pepsi": {
        "brand_name": "Pepsi",
        "domain": "pepsi.com",
        "primary_color": "#002B6C",
        "accent_color": "#FF3B4E",
        "text_color": "#F5F5F5",
        "base_skin": "black_red",
        "country_code": "US",
        "country_name": "United States",
        "plate_text": "PEPSI",
    },
    "mcdonald's": {
        "brand_name": "McDonald's",
        "domain": "mcdonalds.com",
        "primary_color": "#B81611",
        "accent_color": "#FFC72C",
        "text_color": "#F5F5F5",
        "base_skin": "black_red",
        "country_code": "US",
        "country_name": "United States",
        "plate_text": "MCDONALD",
    },
    "netflix": {
        "brand_name": "Netflix",
        "domain": "netflix.com",
        "primary_color": "#141414",
        "accent_color": "#E50914",
        "text_color": "#F5F5F5",
        "base_skin": "black_red",
        "country_code": "US",
        "country_name": "United States",
        "plate_text": "NETFLIX",
    },
    "playstation": {
        "brand_name": "PlayStation",
        "domain": "playstation.com",
        "primary_color": "#003791",
        "accent_color": "#00B4FF",
        "text_color": "#F5F5F5",
        "base_skin": "black_red",
        "country_code": "JP",
        "country_name": "Japan",
        "plate_text": "PLAYSTN",
    },
    "xbox": {
        "brand_name": "Xbox",
        "domain": "xbox.com",
        "primary_color": "#107C10",
        "accent_color": "#9BF00B",
        "text_color": "#F5F5F5",
        "base_skin": "black_red",
        "country_code": "US",
        "country_name": "United States",
        "plate_text": "XBOX",
    },
    "discord": {
        "brand_name": "Discord",
        "domain": "discord.com",
        "primary_color": "#23272A",
        "accent_color": "#5865F2",
        "text_color": "#F5F5F5",
        "base_skin": "black_red",
        "country_code": "US",
        "country_name": "United States",
        "plate_text": "DISCORD",
    },
    "twitch": {
        "brand_name": "Twitch",
        "domain": "twitch.tv",
        "primary_color": "#18181B",
        "accent_color": "#9146FF",
        "text_color": "#F5F5F5",
        "base_skin": "black_red",
        "country_code": "US",
        "country_name": "United States",
        "plate_text": "TWITCH",
    },
    "github": {
        "brand_name": "GitHub",
        "domain": "github.com",
        "primary_color": "#0D1117",
        "accent_color": "#2EA043",
        "text_color": "#F5F5F5",
        "base_skin": "black_red",
        "country_code": "US",
        "country_name": "United States",
        "plate_text": "GITHUB",
    },
    "google": {
        "brand_name": "Google",
        "domain": "google.com",
        "primary_color": "#F5F6F8",
        "accent_color": "#4285F4",
        "text_color": "#111111",
        "base_skin": "0_white_scorpion",
        "country_code": "US",
        "country_name": "United States",
        "plate_text": "GOOGLE",
    },
    "apple": {
        "brand_name": "Apple",
        "domain": "apple.com",
        "primary_color": "#1D1D1F",
        "accent_color": "#E5E5EA",
        "text_color": "#F5F5F5",
        "base_skin": "black_red",
        "country_code": "US",
        "country_name": "United States",
        "plate_text": "APPLE",
    },
    "microsoft": {
        "brand_name": "Microsoft",
        "domain": "microsoft.com",
        "primary_color": "#1B1B1E",
        "accent_color": "#00A4EF",
        "text_color": "#F5F5F5",
        "base_skin": "black_red",
        "country_code": "US",
        "country_name": "United States",
        "plate_text": "MSFT",
    },
    "amazon": {
        "brand_name": "Amazon",
        "domain": "amazon.com",
        "primary_color": "#131921",
        "accent_color": "#FF9900",
        "text_color": "#F5F5F5",
        "base_skin": "black_red",
        "country_code": "US",
        "country_name": "United States",
        "plate_text": "AMAZON",
    },
    "heineken": {
        "brand_name": "Heineken",
        "domain": "heineken.com",
        "primary_color": "#00682E",
        "accent_color": "#F5F5F5",
        "text_color": "#F5F5F5",
        "base_skin": "black_red",
        "country_code": "NL",
        "country_name": "Netherlands",
        "plate_text": "HEINEKEN",
    },
    "michelin": {
        "brand_name": "Michelin",
        "domain": "michelin.com",
        "primary_color": "#004F9F",
        "accent_color": "#FCE500",
        "text_color": "#F5F5F5",
        "base_skin": "black_red",
        "country_code": "FR",
        "country_name": "France",
        "plate_text": "MICHELIN",
    },
    "pirelli": {
        "brand_name": "Pirelli",
        "domain": "pirelli.com",
        "primary_color": "#111111",
        "accent_color": "#FFD100",
        "text_color": "#F5F5F5",
        "base_skin": "black_red",
        "country_code": "IT",
        "country_name": "Italy",
        "plate_text": "PIRELLI",
    },
    "ups": {
        "brand_name": "UPS",
        "domain": "ups.com",
        "primary_color": "#351C15",
        "accent_color": "#FFB500",
        "text_color": "#F5F5F5",
        "base_skin": "black_red",
        "country_code": "US",
        "country_name": "United States",
        "plate_text": "UPS",
    },
    "fedex": {
        "brand_name": "FedEx",
        "domain": "fedex.com",
        "primary_color": "#4D148C",
        "accent_color": "#FF6600",
        "text_color": "#F5F5F5",
        "base_skin": "black_red",
        "country_code": "US",
        "country_name": "United States",
        "plate_text": "FEDEX",
    },
    "lego": {
        "brand_name": "LEGO",
        "domain": "lego.com",
        "primary_color": "#C91A09",
        "accent_color": "#FFD500",
        "text_color": "#F5F5F5",
        "base_skin": "black_red",
        "country_code": "DK",
        "country_name": "Denmark",
        "plate_text": "LEGO",
    },
    "nintendo": {
        "brand_name": "Nintendo",
        "domain": "nintendo.com",
        "primary_color": "#C80010",
        "accent_color": "#F5F5F5",
        "text_color": "#F5F5F5",
        "base_skin": "black_red",
        "country_code": "JP",
        "country_name": "Japan",
        "plate_text": "NINTENDO",
    },
    "porsche": {
        "brand_name": "Porsche",
        "domain": "porsche.com",
        "primary_color": "#1A1A1D",
        "accent_color": "#D5001C",
        "text_color": "#F5F5F5",
        "base_skin": "black_red",
        "country_code": "DE",
        "country_name": "Germany",
        "plate_text": "PORSCHE",
    },
    "bmw": {
        "brand_name": "BMW",
        "domain": "bmw.com",
        "primary_color": "#F4F6F9",
        "accent_color": "#0066B1",
        "text_color": "#111111",
        "base_skin": "0_white_scorpion",
        "country_code": "DE",
        "country_name": "Germany",
        "plate_text": "BMW",
    },
    "nvidia": {
        "brand_name": "NVIDIA",
        "domain": "nvidia.com",
        "primary_color": "#111111",
        "accent_color": "#76B900",
        "text_color": "#F5F5F5",
        "base_skin": "black_red",
        "country_code": "US",
        "country_name": "United States",
        "plate_text": "NVIDIA",
    },
    "starbucks": {
        "brand_name": "Starbucks",
        "domain": "starbucks.com",
        "primary_color": "#00704A",
        "accent_color": "#F5F5F5",
        "text_color": "#F5F5F5",
        "base_skin": "black_red",
        "country_code": "US",
        "country_name": "United States",
        "plate_text": "SBUX",
    },
    "colruyt": {
        "brand_name": "Colruyt",
        "domain": "colruyt.be",
        "primary_color": "#003D7C",
        "accent_color": "#FF6B00",
        "text_color": "#F5F5F5",
        "base_skin": "black_red",
        "country_code": "BE",
        "country_name": "Belgium",
        "plate_text": "COLRUYT",
    },
}

BRAND_ALIASES: dict[str, str] = {
    "redbull": "red bull",
    "red bull racing": "red bull",
    "oracle red bull": "red bull",
    "oracle red bull racing": "red bull",
    "scuderia ferrari": "ferrari",
    "gulf oil": "gulf",
    "gulf racing": "gulf",
    "martini racing": "martini",
    "monster": "monster energy",
    "coca cola": "coca-cola",
    "cocacola": "coca-cola",
    "coke": "coca-cola",
    "mcdonalds": "mcdonald's",
    "mcdonald": "mcdonald's",
    "mcd": "mcdonald's",
    "ps": "playstation",
    "ps5": "playstation",
    "sony playstation": "playstation",
    "msft": "microsoft",
    "aws": "amazon",
    "fed ex": "fedex",
    "bmw m": "bmw",
    "bmw motorsport": "bmw",
    "porsche motorsport": "porsche",
    "colruyt group": "colruyt",
    "sbux": "starbucks",
}

_COMPANY_SUFFIXES = frozenset({
    "inc",
    "incorporated",
    "llc",
    "ltd",
    "limited",
    "corp",
    "corporation",
    "co",
    "company",
    "gmbh",
    "ag",
    "sa",
    "nv",
    "bv",
    "ab",
    "se",
    "plc",
    "spa",
    "srl",
    "sas",
    "sarl",
    "kg",
    "pty",
    "group",
    "holding",
    "holdings",
    "motorsport",
    "motorsports",
    "racing",
    "team",
})

_FALLBACK_PALETTES: tuple[tuple[str, str], ...] = (
    ("#141B29", "#F59E0B"),
    ("#1B2A4A", "#38BDF8"),
    ("#1A2E22", "#E5D3B3"),
    ("#221D29", "#F43F5E"),
    ("#161A1E", "#10B981"),
    ("#2B1810", "#F97316"),
    ("#0F172A", "#E2E8F0"),
    ("#1F2937", "#A3E635"),
)


def _normalize_brand_tokens(text: str) -> list[str]:
    # Strip apostrophes first so "mcdonald's" becomes "mcdonalds", then split on non-alnum.
    cleaned = text.lower().replace("'", "").replace("\u2019", "")
    return [tok for tok in re.split(r"[^a-z0-9]+", cleaned) if tok]


def _build_curated_index() -> dict[str, str]:
    index: dict[str, str] = {}
    for canonical in CURATED_BRANDS:
        tokens = _normalize_brand_tokens(canonical)
        spaced = " ".join(tokens)
        collapsed = "".join(tokens)
        index[spaced] = canonical
        index[collapsed] = canonical
    for alias, canonical in BRAND_ALIASES.items():
        if canonical in CURATED_BRANDS:
            tokens = _normalize_brand_tokens(alias)
            index[" ".join(tokens)] = canonical
            index["".join(tokens)] = canonical
    return index


_CURATED_INDEX = _build_curated_index()


# Look up a curated brand ignoring case, punctuation, whitespace, and corporate suffixes; returns None if missing.
def get_curated_brand(company_name: str) -> Optional[dict]:
    if not isinstance(company_name, str) or not company_name.strip():
        return None
    tokens = _normalize_brand_tokens(company_name)
    if not tokens:
        return None

    direct = _CURATED_INDEX.get(" ".join(tokens)) or _CURATED_INDEX.get("".join(tokens))
    if direct:
        return dict(CURATED_BRANDS[direct])

    if len(tokens) > 1 and tokens[0] == "the":
        tokens = tokens[1:]
    while len(tokens) > 1 and tokens[-1] in _COMPANY_SUFFIXES:
        tokens = tokens[:-1]

    matched = _CURATED_INDEX.get(" ".join(tokens)) or _CURATED_INDEX.get("".join(tokens))
    if matched:
        return dict(CURATED_BRANDS[matched])
    return None


# ---------- Color & WCAG Contrast Math ----------


def _normalize_hex(raw: str) -> Optional[str]:
    if not isinstance(raw, str):
        return None
    s = raw.strip().lstrip("#")
    if len(s) == 3 and all(ch in "0123456789abcdefABCDEF" for ch in s):
        s = "".join(ch * 2 for ch in s)
    if len(s) == 6 and all(ch in "0123456789abcdefABCDEF" for ch in s):
        return f"#{s.upper()}"
    return None


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    norm = _normalize_hex(hex_color)
    if norm is None:
        raise ValueError(f"Invalid hex color: {hex_color!r}")
    return int(norm[1:3], 16), int(norm[3:5], 16), int(norm[5:7], 16)


def _rgb_to_hex(rgb: tuple[int, int, int]) -> str:
    r, g, b = (max(0, min(255, int(c))) for c in rgb)
    return f"#{r:02X}{g:02X}{b:02X}"


# Compute WCAG 2.1 relative luminance in [0.0, 1.0]; raises ValueError on invalid hex.
def relative_luminance(hex_color: str) -> float:
    r, g, b = _hex_to_rgb(hex_color)
    lin: list[float] = []
    for channel in (r, g, b):
        c = channel / 255.0
        lin.append(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4)
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


# Compute WCAG contrast ratio between two hex colors in [1.0, 21.0].
def contrast_ratio(hex_a: str, hex_b: str) -> float:
    lum_a = relative_luminance(hex_a)
    lum_b = relative_luminance(hex_b)
    lighter = max(lum_a, lum_b)
    darker = min(lum_a, lum_b)
    return (lighter + 0.05) / (darker + 0.05)


# Choose "#F5F5F5" or "#111111" to maximize WCAG contrast against bg_hex.
def pick_text_color(bg_hex: str) -> str:
    light = "#F5F5F5"
    dark = "#111111"
    return light if contrast_ratio(bg_hex, light) >= contrast_ratio(bg_hex, dark) else dark


# ---------- Logo Palette Extraction ----------


def _rgb_distance(a: tuple[int, int, int], b: tuple[int, int, int]) -> float:
    return float(((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2) ** 0.5)


def _rgb_hsv_sat_val(rgb: tuple[int, int, int]) -> tuple[float, float]:
    r, g, b = rgb[0] / 255.0, rgb[1] / 255.0, rgb[2] / 255.0
    mx = max(r, g, b)
    mn = min(r, g, b)
    sat = (mx - mn) / mx if mx > 0.0 else 0.0
    return sat, mx


def _quantize_and_score(
    pixels: np.ndarray,
    *,
    prefer_chroma: bool,
) -> list[tuple[float, tuple[int, int, int]]]:
    if len(pixels) == 0:
        return []
    strip_img = Image.fromarray(pixels.reshape(1, -1, 3), mode="RGB")
    quantized = strip_img.quantize(colors=16, method=Image.Quantize.MEDIANCUT)
    palette_data = quantized.getpalette() or []
    color_counts = quantized.getcolors(maxcolors=32) or []
    total = float(len(pixels))

    scored: list[tuple[float, tuple[int, int, int]]] = []
    for count, pal_idx in color_counts:
        base = pal_idx * 3
        if base + 2 >= len(palette_data):
            continue
        rgb = (palette_data[base], palette_data[base + 1], palette_data[base + 2])
        sat, val = _rgb_hsv_sat_val(rgb)
        share = count / total
        if prefer_chroma:
            score = share * (0.45 + 1.55 * sat)
            if 0.15 <= val <= 0.95:
                score *= 1.15
        else:
            score = share * (0.65 + 0.5 * sat)
        scored.append((score, rgb))

    scored.sort(key=lambda item: item[0], reverse=True)
    return scored


# Extract 2 to 4 dominant distinct #RRGGBB colors from opaque logo pixels; returns [] on empty/corrupt input.
def extract_palette_from_logo(png_bytes: bytes) -> list[str]:
    if not png_bytes:
        return []
    try:
        with Image.open(io.BytesIO(png_bytes)) as opened:
            img = opened.convert("RGBA")
    except Exception:
        return []

    max_dim = max(img.size)
    if max_dim > 256:
        scale = 256.0 / max_dim
        new_size = (max(1, int(img.width * scale)), max(1, int(img.height * scale)))
        img = img.resize(new_size, Image.Resampling.NEAREST)

    arr = np.asarray(img, dtype=np.uint8)
    mask = arr[:, :, 3] >= 160
    if not np.any(mask):
        mask = arr[:, :, 3] > 0
    if not np.any(mask):
        return []

    rgb = arr[mask][:, :3]
    rgb_f = rgb.astype(np.float32) / 255.0
    mx = rgb_f.max(axis=1)
    mn = rgb_f.min(axis=1)
    sat = np.where(mx > 0.0, (mx - mn) / np.maximum(mx, 1e-6), 0.0)
    chrom_mask = (sat >= 0.22) & (mx >= 0.15) & (mx <= 0.95)

    selected: list[tuple[int, int, int]] = []
    min_dist = 48.0

    # Require enough chromatic pixels so anti-aliasing fringes do not dominate monochrome logos.
    min_chrom_pixels = max(8, int(0.005 * len(rgb)))
    if int(np.sum(chrom_mask)) >= min_chrom_pixels:
        for _, cand_rgb in _quantize_and_score(rgb[chrom_mask], prefer_chroma=True):
            if all(_rgb_distance(cand_rgb, prev) >= min_dist for prev in selected):
                selected.append(cand_rgb)
                if len(selected) == 4:
                    break

    if len(selected) < 2:
        for _, cand_rgb in _quantize_and_score(rgb, prefer_chroma=False):
            if all(_rgb_distance(cand_rgb, prev) >= min_dist for prev in selected):
                selected.append(cand_rgb)
                if len(selected) == 4:
                    break

    return [_rgb_to_hex(c) for c in selected[:4]]


# ---------- Web Theme Color Fetching ----------


class _ThemeColorParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.theme_color: Optional[str] = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        if self.theme_color is not None or tag.lower() != "meta":
            return
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        if attr_map.get("name", "").strip().lower() == "theme-color":
            norm = _normalize_hex(attr_map.get("content", ""))
            if norm:
                self.theme_color = norm


def _clean_domain(domain: str) -> str:
    d = domain.strip().lower()
    d = re.sub(r"^https?://", "", d)
    d = d.split("/")[0].split("?")[0].split("#")[0]
    return d.strip()


# Fetch <meta name="theme-color"> from first 64 KB of https://{domain}; returns normalized #RRGGBB or None on error.
def fetch_theme_color(domain: str, timeout: float = 3.5) -> Optional[str]:
    if not isinstance(domain, str):
        return None
    clean = _clean_domain(domain)
    if not clean:
        return None

    url = f"https://{clean}"
    try:
        with requests.get(
            url,
            headers={"User-Agent": USER_AGENT},
            timeout=timeout,
            stream=True,
        ) as resp:
            if resp.status_code >= 400:
                return None
            chunks: list[bytes] = []
            total = 0
            max_bytes = 65536
            for chunk in resp.iter_content(chunk_size=8192):
                if not chunk:
                    continue
                remaining = max_bytes - total
                chunks.append(chunk[:remaining])
                total += len(chunks[-1])
                if total >= max_bytes:
                    break
            raw_html = b"".join(chunks).decode(resp.encoding or "utf-8", errors="ignore")
    except Exception:
        return None

    parser = _ThemeColorParser()
    try:
        parser.feed(raw_html)
    except Exception:
        return None
    return parser.theme_color


# ---------- Livery Palette Builder ----------


def _is_near_white(hex_color: str) -> bool:
    sat, val = _rgb_hsv_sat_val(_hex_to_rgb(hex_color))
    return val > 0.92 and sat < 0.12


def _pick_contrasting_neutral(primary_hex: str) -> str:
    dark = "#14161A"
    light = "#F5F6F8"
    return dark if contrast_ratio(primary_hex, dark) >= contrast_ratio(primary_hex, light) else light


def _find_accent(primary_hex: str, candidates: list[str], min_contrast: float = 2.5) -> str:
    for cand in candidates:
        if contrast_ratio(primary_hex, cand) >= min_contrast:
            return cand
    return _pick_contrasting_neutral(primary_hex)


def _append_distinct(target: list[str], candidates: list[str], limit: int = 4) -> list[str]:
    for cand in candidates:
        norm = _normalize_hex(cand)
        if not norm:
            continue
        if all(_rgb_distance(_hex_to_rgb(norm), _hex_to_rgb(existing)) >= 36.0 for existing in target):
            target.append(norm)
            if len(target) >= limit:
                break
    return target


def _fallback_pair(company_name: str) -> tuple[str, str]:
    tokens = _normalize_brand_tokens(company_name)
    key = " ".join(tokens) if tokens else company_name.lower().strip()
    digest = hashlib.sha256(key.encode("utf-8")).digest()
    idx = int.from_bytes(digest[:4], "big") % len(_FALLBACK_PALETTES)
    return _FALLBACK_PALETTES[idx]


# Build a complete livery color palette from curated brands, logo PNG pixels, web theme-color, or fallback.
def build_livery_palette(
    company_name: str,
    *,
    logo_png_bytes: Optional[bytes] = None,
    domain: Optional[str] = None,
) -> dict:
    curated = get_curated_brand(company_name)
    if curated is not None:
        primary = curated["primary_color"]
        accent = curated["accent_color"]
        palette = _append_distinct([primary, accent], [curated["text_color"]], limit=4)
        return {
            "primary_color": primary,
            "accent_color": accent,
            "text_color": curated["text_color"],
            "base_skin": curated["base_skin"],
            "palette": palette,
            "palette_source": "curated",
        }

    logo_colors = extract_palette_from_logo(logo_png_bytes) if logo_png_bytes else []
    theme_color = fetch_theme_color(domain) if domain else None

    if logo_colors and theme_color:
        palette_source = "logo+theme"
        if _is_near_white(theme_color):
            primary = logo_colors[0]
            accent = _find_accent(primary, logo_colors[1:] + [theme_color])
        else:
            primary = theme_color
            accent = _find_accent(primary, logo_colors)
        extras = [c for c in ([theme_color] + logo_colors) if c]
    elif logo_colors:
        palette_source = "logo"
        primary = logo_colors[0]
        accent = _find_accent(primary, logo_colors[1:])
        extras = logo_colors
    elif theme_color:
        palette_source = "theme"
        primary = theme_color
        accent = _pick_contrasting_neutral(primary)
        extras = [theme_color]
    else:
        palette_source = "fallback"
        primary, accent = _fallback_pair(company_name)
        extras = []

    text_color = pick_text_color(primary)
    base_skin = "0_white_scorpion" if relative_luminance(primary) >= 0.5 else "black_red"
    palette = _append_distinct([primary, accent], extras, limit=4)

    return {
        "primary_color": primary,
        "accent_color": accent,
        "text_color": text_color,
        "base_skin": base_skin,
        "palette": palette,
        "palette_source": palette_source,
    }
