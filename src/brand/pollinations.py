from __future__ import annotations

import hashlib
import io
import json
import os
from pathlib import Path
import re
import tempfile
import time
from typing import Literal, Optional
from urllib.parse import quote

import dotenv
import numpy as np
from PIL import Image
import requests

from src.brand.image_utils import (
    is_usable_logo,
    normalize_logo_bytes,
    remove_background_floodfill,
    save_png,
    trim_and_pad,
)
from src.brand.monogram import generate_fallback_pattern, generate_monogram_logo


LEGACY_ENDPOINT = "https://image.pollinations.ai/prompt/{prompt}"
GEN_ENDPOINT = "https://gen.pollinations.ai/image/{prompt}"
DEFAULT_TIMEOUT = 15.0
DEFAULT_MODEL = "flux"
USER_AGENT = "ACLiveryMCP/1.0 (https://github.com/ac-livery-mcp; hackathon)"

_MIN_FALLBACK_REMAINING = 2.0


# ---------- Prompt builders ----------


# Build a centered solid-background logo prompt for clean flood-fill background removal.
def build_logo_prompt(subject: str) -> str:
    return (
        f"flat minimalist vector logo icon of {subject.strip()} "
        "on pure solid white background, centered, bold shapes, no text"
    )


# Build a seamless full-bleed motorsport livery pattern prompt without text.
def build_pattern_prompt(subject: str) -> str:
    return (
        f"seamless tileable racing livery graphic pattern of {subject.strip()}, "
        "bold geometric motorsport texture, high contrast, flat top-down view, no text"
    )


# ---------- Pollinations HTTP client ----------


def _try_endpoint(
    endpoint_template: str,
    prompt: str,
    *,
    width: int,
    height: int,
    model: str,
    seed: Optional[int],
    timeout: float,
    bearer_token: str = "",
) -> tuple[bytes, str]:
    encoded_prompt = quote(prompt.strip(), safe="")
    url = endpoint_template.format(prompt=encoded_prompt)
    params: dict[str, object] = {
        "width": int(width),
        "height": int(height),
        "model": model,
        "nologo": "true",
    }
    if seed is not None:
        params["seed"] = int(seed)

    headers = {"User-Agent": USER_AGENT}
    if bearer_token:
        headers["Authorization"] = f"Bearer {bearer_token}"

    resp = requests.get(url, params=params, headers=headers, timeout=max(0.2, float(timeout)))
    content_type = (resp.headers.get("Content-Type") or "").lower()
    if resp.status_code != 200:
        raise RuntimeError(f"Pollinations HTTP {resp.status_code}")
    if not content_type.startswith("image/"):
        raise RuntimeError(f"Unexpected Content-Type: {content_type or 'missing'}")
    if not resp.content:
        raise RuntimeError("Empty image response from Pollinations")

    head = resp.content[:256].lstrip().lower()
    if "svg" in content_type or head.startswith(b"<svg"):
        raise RuntimeError("SVG response is not a raster image")

    with Image.open(io.BytesIO(resp.content)) as img:
        img.load()
        w, h = img.size
    if max(w, h) < 64:
        raise RuntimeError(f"Image too small ({w}x{h})")

    final_url = resp.url if isinstance(getattr(resp, "url", None), str) and resp.url else url
    return resp.content, final_url


# Fetch a raster image from Pollinations within a shared monotonic deadline; raises RuntimeError or TimeoutError.
def fetch_pollinations_image(
    prompt: str,
    *,
    width: int = 512,
    height: int = 512,
    model: str = DEFAULT_MODEL,
    seed: Optional[int] = None,
    timeout: float = DEFAULT_TIMEOUT,
    api_key: Optional[str] = None,
) -> tuple[bytes, str]:
    dotenv.load_dotenv()
    raw_key = api_key if api_key is not None else os.getenv("POLLINATIONS_API_KEY")
    key = (raw_key or "").strip()

    deadline = time.monotonic() + max(0.2, float(timeout))
    if key:
        attempts = ((GEN_ENDPOINT, key), (LEGACY_ENDPOINT, ""))
    else:
        attempts = ((LEGACY_ENDPOINT, ""), (GEN_ENDPOINT, ""))

    last_exc: Optional[Exception] = None
    for idx, (endpoint, bearer) in enumerate(attempts):
        rem = deadline - time.monotonic()
        if rem <= 0.1 or (idx > 0 and rem < _MIN_FALLBACK_REMAINING):
            break
        try:
            return _try_endpoint(
                endpoint,
                prompt,
                width=width,
                height=height,
                model=model,
                seed=seed,
                timeout=rem,
                bearer_token=bearer,
            )
        except requests.Timeout as exc:
            last_exc = TimeoutError(f"Pollinations timed out: {exc}")
        except Exception as exc:
            last_exc = exc

    if isinstance(last_exc, TimeoutError):
        raise last_exc
    if deadline - time.monotonic() <= 0.1 and last_exc is None:
        raise TimeoutError("Pollinations deadline exhausted")
    raise RuntimeError(str(last_exc or "All Pollinations endpoints failed"))


# ---------- Cache and image helpers ----------


def _resolve_art_cache_dir(cache_dir: Optional[str]) -> Path:
    explicit = (cache_dir or "").strip() if isinstance(cache_dir, str) else ""
    env_dir = (os.getenv("BRAND_CACHE_DIR") or "").strip()
    target = explicit or env_dir
    if target:
        return Path(target)
    return Path(tempfile.gettempdir()) / "ac_livery_art_cache"


def _slugify_prompt(prompt: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", prompt.strip().lower()).strip("_")
    return slug[:40] or "art"


def _write_json_atomic(data: dict, dest_path: Path) -> None:
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Optional[str] = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=dest_path.parent,
            prefix=f".{dest_path.stem}_",
            suffix=".tmp",
            delete=False,
        ) as tmp:
            json.dump(data, tmp, indent=2)
            tmp.flush()
            tmp_path = tmp.name
        os.replace(tmp_path, dest_path)
        tmp_path = None
    finally:
        if tmp_path is not None and os.path.exists(tmp_path):
            os.unlink(tmp_path)


def _read_art_cache(json_path: Path, png_path: Path, kind: str) -> Optional[dict]:
    if not json_path.is_file() or not png_path.is_file():
        return None
    try:
        data = json.loads(json_path.read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    # only serve cached results from real pollinations generations
    if data.get("source") != "pollinations" or data.get("kind") != kind:
        return None

    resolved_png = str(png_path.resolve())
    data["path"] = resolved_png
    data["logo_path"] = resolved_png if kind == "logo" else None
    data["pattern_path"] = resolved_png if kind == "pattern" else None
    data["cached"] = True
    return data


def _measure_png(png_bytes: bytes) -> tuple[int, int, float]:
    with Image.open(io.BytesIO(png_bytes)) as img:
        rgba = img.convert("RGBA")
        alpha = np.asarray(rgba, dtype=np.uint8)[:, :, 3]
        ratio = round(float(np.mean(alpha <= 10)), 4)
        return rgba.width, rgba.height, ratio


def _encode_png(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def _process_pollinations_logo(raw_bytes: bytes, max_size: int) -> tuple[bytes, dict]:
    png_bytes, info = normalize_logo_bytes(raw_bytes, max_size=max_size, remove_bg=True)
    if not info["bg_removed"] and not info["had_transparency"]:
        # run tolerance pass on original unpadded image so border edges remain opaque
        with Image.open(io.BytesIO(raw_bytes)) as img:
            rgba = img.convert("RGBA")
        orig_alpha = np.asarray(rgba, dtype=np.uint8)[:, :, 3]
        stripped = remove_background_floodfill(rgba, tolerance=45, feather=16)
        stripped_alpha = np.asarray(stripped, dtype=np.uint8)[:, :, 3]
        if int(np.sum(stripped_alpha <= 10)) > int(np.sum(orig_alpha <= 10)) and is_usable_logo(stripped):
            final_img = trim_and_pad(stripped, max_size=max_size)
            new_bytes = _encode_png(final_img)
            w, h, ratio = _measure_png(new_bytes)
            png_bytes = new_bytes
            info = {
                **info,
                "width": w,
                "height": h,
                "transparent_ratio": ratio,
                "bg_removed": True,
            }
    return png_bytes, info


# ---------- Public Mode B entry point ----------


# Generate a custom logo or pattern via Pollinations.ai with automatic monogram/pattern fallback on errors.
def generate_custom_art(
    prompt: str,
    kind: Literal["logo", "pattern"] = "logo",
    *,
    width: int = 512,
    height: int = 512,
    seed: Optional[int] = None,
    primary_color: Optional[str] = None,
    accent_color: Optional[str] = None,
    fallback_label: Optional[str] = None,
    cache_dir: Optional[str] = None,
    timeout: float = DEFAULT_TIMEOUT,
    force_refresh: bool = False,
) -> dict:
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("prompt must be a non-empty string")
    if kind not in ("logo", "pattern"):
        raise ValueError(f"Unsupported kind '{kind}'; expected 'logo' or 'pattern'")

    clean_prompt = prompt.strip()
    clamped_w = max(64, min(1024, int(width)))
    clamped_h = max(64, min(1024, int(height)))

    cache_root = _resolve_art_cache_dir(cache_dir)
    key_material = f"{kind}|{clean_prompt.lower()}|{clamped_w}x{clamped_h}|{seed}"
    cache_hash = hashlib.sha256(key_material.encode("utf-8")).hexdigest()[:12]
    stem = f"{_slugify_prompt(clean_prompt)}_{cache_hash}"
    png_path = cache_root / f"{stem}.png"
    json_path = cache_root / f"{stem}.json"

    if not force_refresh:
        cached = _read_art_cache(json_path, png_path, kind)
        if cached is not None:
            return cached

    expanded_prompt = build_logo_prompt(clean_prompt) if kind == "logo" else build_pattern_prompt(clean_prompt)
    source = "pollinations"
    fallback_used = False
    fallback_reason: Optional[str] = None
    endpoint: Optional[str] = None
    bg_removed = False

    if kind == "logo":
        max_dim = max(clamped_w, clamped_h)
        try:
            raw_bytes, endpoint = fetch_pollinations_image(
                expanded_prompt,
                width=clamped_w,
                height=clamped_h,
                seed=seed,
                timeout=timeout,
            )
            png_bytes, info = _process_pollinations_logo(raw_bytes, max_dim)
            out_w = int(info["width"])
            out_h = int(info["height"])
            transparent_ratio = float(info["transparent_ratio"])
            bg_removed = bool(info["bg_removed"])
        except Exception as exc:
            source = "monogram_fallback"
            fallback_used = True
            fallback_reason = str(exc) or type(exc).__name__
            png_bytes = generate_monogram_logo(
                fallback_label or clean_prompt,
                primary_color=primary_color,
                accent_color=accent_color,
                size=min(max_dim, 512),
            )
            out_w, out_h, transparent_ratio = _measure_png(png_bytes)
    else:
        try:
            raw_bytes, endpoint = fetch_pollinations_image(
                expanded_prompt,
                width=clamped_w,
                height=clamped_h,
                seed=seed,
                timeout=timeout,
            )
            with Image.open(io.BytesIO(raw_bytes)) as img:
                rgba = img.convert("RGBA").resize((clamped_w, clamped_h), Image.Resampling.LANCZOS)
            png_bytes = _encode_png(rgba)
            out_w, out_h, transparent_ratio = _measure_png(png_bytes)
        except Exception as exc:
            source = "pattern_fallback"
            fallback_used = True
            fallback_reason = str(exc) or type(exc).__name__
            png_bytes = generate_fallback_pattern(
                clean_prompt,
                primary_color=primary_color,
                accent_color=accent_color,
                width=clamped_w,
                height=clamped_h,
            )
            out_w, out_h, transparent_ratio = _measure_png(png_bytes)

    target_png = cache_root / f"{stem}_{source}.png" if fallback_used else png_path
    saved_path = save_png(png_bytes, target_png)

    result = {
        "kind": kind,
        "prompt": clean_prompt,
        "expanded_prompt": expanded_prompt,
        "logo_path": saved_path if kind == "logo" else None,
        "pattern_path": saved_path if kind == "pattern" else None,
        "path": saved_path,
        "source": source,
        "fallback_used": fallback_used,
        "fallback_reason": fallback_reason,
        "width": out_w,
        "height": out_h,
        "transparent_ratio": transparent_ratio,
        "bg_removed": bg_removed,
        "cached": False,
        "endpoint": endpoint,
    }

    if not fallback_used:
        _write_json_atomic(result, json_path)

    return result
