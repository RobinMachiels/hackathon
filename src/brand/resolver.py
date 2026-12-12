from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
from typing import Literal, Optional

import dotenv

from src.brand.image_utils import normalize_logo_bytes, save_png
from src.brand.monogram import generate_monogram_logo
from src.brand.palette import build_livery_palette, get_curated_brand
from src.brand.pollinations import generate_custom_art
from src.brand.sources import fetch_logo_candidates


dotenv.load_dotenv()

LIVERY_SPEC_FIELDS: tuple[str, ...] = (
    "car_id",
    "skin_folder_name",
    "skin_name",
    "brand_name",
    "primary_color",
    "accent_color",
    "text_color",
    "logo_path",
    "pattern_path",
    "plate_text",
    "country_code",
    "country_name",
    "driver_name",
    "team_name",
    "car_number",
    "base_skin",
)


# ---------- Helpers ----------


# Sanitize a company name into a lowercase underscore slug for folder and cache names.
def _slugify_brand(company_name: str) -> str:
    cleaned = company_name.strip().lower().replace("'", "").replace("\u2019", "")
    slug = re.sub(r"[^a-z0-9]+", "_", cleaned).strip("_")
    return slug


# Resolve the disk cache directory outside the repository working tree.
def _resolve_cache_dir(cache_dir: Optional[str]) -> Path:
    explicit = (cache_dir or "").strip() if isinstance(cache_dir, str) else ""
    env_dir = (os.getenv("BRAND_CACHE_DIR") or "").strip()
    target = explicit or env_dir
    if target:
        return Path(target)
    return Path(tempfile.gettempdir()) / "ac_livery_brand_cache"


# Build a deterministic 2-digit racing number in "01".."99" from the brand slug.
def _deterministic_car_number(slug: str) -> str:
    digest = hashlib.sha256(slug.encode("utf-8")).digest()
    num = (int.from_bytes(digest[:2], "big") % 99) + 1
    return f"{num:02d}"


# Build a plate string of at most 8 uppercase alphanumeric characters.
def _build_plate_text(raw_text: str) -> str:
    alnum = re.sub(r"[^A-Z0-9]", "", (raw_text or "").upper())
    return alnum[:8] or "RACING"


# Pick a clean display brand name from curated data, Wikidata label, or user input.
def _resolve_brand_name(company_name: str, curated: Optional[dict], metadata: dict) -> str:
    if curated and curated.get("brand_name"):
        return str(curated["brand_name"])
    clean_input = company_name.strip()
    meta_label = (metadata.get("label") or "").strip()
    if clean_input.islower():
        if meta_label and _slugify_brand(meta_label) == _slugify_brand(clean_input):
            return meta_label
        return clean_input.title()
    return clean_input


# Atomically write a JSON dictionary to dest_path via a temp file + os.replace.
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


# Read cached JSON + logo PNG if both exist and are valid; returns None on miss or error.
def _read_cached_brand(json_path: Path, png_path: Path, car_id: str) -> Optional[dict]:
    if not json_path.is_file() or not png_path.is_file():
        return None
    try:
        data = json.loads(json_path.read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    if not all(field in data for field in LIVERY_SPEC_FIELDS):
        return None

    result = dict(data)
    result["car_id"] = car_id
    result["logo_path"] = str(png_path.resolve())
    result["cached"] = True
    return result


# ---------- Public API ----------


# Return a new dict containing only the 16 LiverySpec fields from a resolved brand payload.
def to_livery_spec_dict(resolved: dict) -> dict:
    return {field: resolved.get(field) for field in LIVERY_SPEC_FIELDS}


# Resolve logo PNG, brand palette, and LiverySpec defaults for a company name with disk caching.
# Raises ValueError if company_name is blank or contains no alphanumeric characters.
def lookup_brand(
    company_name: str,
    *,
    car_id: str = "abarth500",
    cache_dir: Optional[str] = None,
    force_refresh: bool = False,
    fallback_mode: Literal["none", "monogram", "pollinations"] = "none",
) -> dict:
    dotenv.load_dotenv()

    if not isinstance(company_name, str) or not company_name.strip():
        raise ValueError("company_name must be a non-empty string")
    if fallback_mode not in ("none", "monogram", "pollinations"):
        raise ValueError(f"Unsupported fallback_mode: {fallback_mode!r}")

    slug = _slugify_brand(company_name)
    if not slug:
        raise ValueError("company_name must contain at least one alphanumeric character")

    skin_folder_name = f"{slug}_racing"
    cache_root = _resolve_cache_dir(cache_dir)
    json_path = cache_root / f"{slug}.json"
    png_path = cache_root / f"{slug}_logo.png"

    if not force_refresh:
        cached = _read_cached_brand(json_path, png_path, car_id)
        if cached is not None:
            return cached

    curated = get_curated_brand(company_name)
    curated_domain = curated.get("domain") if curated else None
    curated_qid = curated.get("wikidata_qid") if curated else None

    candidates, metadata = fetch_logo_candidates(
        company_name,
        curated_domain=curated_domain,
        curated_qid=curated_qid,
        total_timeout=15.0,
    )

    saved_logo_path: Optional[str] = None
    usable_png_bytes: Optional[bytes] = None
    usable_logo_info: Optional[dict] = None
    logo_source = "none"
    resolved_domain = metadata.get("domain") or curated_domain

    for candidate in candidates:
        try:
            png_bytes, logo_info = normalize_logo_bytes(
                candidate.raw_bytes,
                remove_bg=candidate.remove_bg_hint,
            )
        except Exception:
            continue

        saved_logo_path = save_png(png_bytes, png_path)
        usable_png_bytes = png_bytes
        usable_logo_info = logo_info
        logo_source = candidate.source
        if candidate.domain:
            resolved_domain = candidate.domain
        break

    brand_name = _resolve_brand_name(company_name, curated, metadata)

    if saved_logo_path is None and fallback_mode != "none":
        palette_info = build_livery_palette(
            company_name,
            logo_png_bytes=None,
            domain=resolved_domain,
        )
        if fallback_mode == "monogram":
            mono_bytes = generate_monogram_logo(
                brand_name,
                primary_color=palette_info["primary_color"],
                accent_color=palette_info["accent_color"],
            )
            norm_bytes, usable_logo_info = normalize_logo_bytes(mono_bytes, remove_bg=False)
            saved_logo_path = save_png(norm_bytes, png_path)
            usable_png_bytes = norm_bytes
            logo_source = "monogram_fallback"
        elif fallback_mode == "pollinations":
            art = generate_custom_art(
                f"{brand_name} racing brand emblem",
                kind="logo",
                primary_color=palette_info["primary_color"],
                accent_color=palette_info["accent_color"],
                fallback_label=brand_name,
                cache_dir=str(cache_root),
            )
            logo_source = art["source"]
            usable_logo_info = {
                "width": art["width"],
                "height": art["height"],
                "had_transparency": True,
                "bg_removed": art["bg_removed"],
                "transparent_ratio": art["transparent_ratio"],
            }
            if logo_source == "pollinations" and art.get("logo_path"):
                art_bytes = Path(art["logo_path"]).read_bytes()
                saved_logo_path = save_png(art_bytes, png_path)
                usable_png_bytes = art_bytes
            else:
                saved_logo_path = art.get("logo_path")
    else:
        palette_info = build_livery_palette(
            company_name,
            logo_png_bytes=usable_png_bytes,
            domain=resolved_domain,
        )

    raw_plate = curated.get("plate_text") if curated else brand_name
    plate_text = _build_plate_text(str(raw_plate or brand_name))

    resolved = {
        "car_id": car_id,
        "skin_folder_name": skin_folder_name,
        "skin_name": f"{brand_name} Racing",
        "brand_name": brand_name,
        "primary_color": palette_info["primary_color"],
        "accent_color": palette_info["accent_color"],
        "text_color": palette_info["text_color"],
        "logo_path": saved_logo_path,
        "pattern_path": None,
        "plate_text": plate_text,
        "country_code": curated["country_code"] if curated else "BE",
        "country_name": curated["country_name"] if curated else "Belgium",
        "driver_name": "Custom Driver",
        "team_name": f"{brand_name} Racing",
        "car_number": _deterministic_car_number(slug),
        "base_skin": palette_info["base_skin"],
        "source": logo_source,
        "domain": resolved_domain,
        "palette": palette_info["palette"],
        "palette_source": palette_info["palette_source"],
        "logo_info": usable_logo_info,
        "cached": False,
    }

    if saved_logo_path is not None and logo_source != "monogram_fallback":
        _write_json_atomic(resolved, json_path)

    return resolved
