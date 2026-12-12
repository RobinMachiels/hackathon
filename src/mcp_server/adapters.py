"""Adapters connecting the MCP server to engine/brand modules with automatic mock fallbacks."""

from __future__ import annotations

import hashlib
import importlib
import inspect
import json
import logging
import os
import re
import shutil
from pathlib import Path
from typing import Any, Callable, Optional

from dotenv import load_dotenv
from PIL import Image, ImageDraw

from src.schema import LiverySpec

logger = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(REPO_ROOT / ".env", override=False)

REFERENCE_SKIN_FILES = (
    "SkinBase_DEFAULT.dds",
    "Plate_D.dds",
    "Plate_NM.dds",
    "ac_crew.dds",
    "MAT_plancia.dds",
    "metal_detail.dds",
    "livery.png",
    "preview.jpg",
)

KNOWN_BRANDS: dict[str, dict[str, Any]] = {
    "spotify": {
        "brand_name": "Spotify",
        "primary_color": "#121212",
        "accent_color": "#1DB954",
        "text_color": "#FFFFFF",
        "skin_name": "Spotify Racing",
        "skin_folder_name": "spotify_racing",
        "team_name": "Spotify Racing",
        "base_skin": "black_red",
    },
    "red bull": {
        "brand_name": "Red Bull",
        "primary_color": "#0B162C",
        "accent_color": "#DB0A40",
        "text_color": "#FFCC00",
        "skin_name": "Red Bull Racing",
        "skin_folder_name": "red_bull_racing",
        "team_name": "Red Bull Racing",
        "base_skin": "black_red",
    },
    "ferrari": {
        "brand_name": "Ferrari",
        "primary_color": "#DC0000",
        "accent_color": "#FFF200",
        "text_color": "#FFFFFF",
        "skin_name": "Scuderia Ferrari",
        "skin_folder_name": "ferrari_racing",
        "team_name": "Scuderia Ferrari",
        "base_skin": "black_red",
    },
    "ikea": {
        "brand_name": "IKEA",
        "primary_color": "#0058A3",
        "accent_color": "#FFDB00",
        "text_color": "#FFFFFF",
        "skin_name": "IKEA Motorsport",
        "skin_folder_name": "ikea_motorsport",
        "team_name": "IKEA Motorsport",
        "base_skin": "0_white_scorpion",
    },
    "mclaren": {
        "brand_name": "McLaren",
        "primary_color": "#FF8000",
        "accent_color": "#111111",
        "text_color": "#FFFFFF",
        "skin_name": "McLaren Papaya",
        "skin_folder_name": "mclaren_papaya",
        "team_name": "McLaren Racing",
        "base_skin": "black_red",
    },
    "porsche": {
        "brand_name": "Porsche",
        "primary_color": "#F4F4F4",
        "accent_color": "#D5001C",
        "text_color": "#111111",
        "skin_name": "Porsche Motorsport",
        "skin_folder_name": "porsche_motorsport",
        "team_name": "Porsche Motorsport",
        "base_skin": "0_white_scorpion",
    },
}

BRAND_ALIASES: dict[str, str] = {
    "redbull": "red bull",
    "scuderia ferrari": "ferrari",
    "mclaren racing": "mclaren",
    "porsche motorsport": "porsche",
}


def get_ac_cars_dir() -> tuple[Path, bool]:
    """Return ``(ac_cars_dir, ac_cars_dir_configured)``."""
    raw_dir = os.environ.get("AC_CARS_DIR", "").strip()
    if raw_dir:
        return Path(raw_dir), True
    return REPO_ROOT / ".local_ac_cars", False


def sanitize_identifier(value: str, fallback: str = "custom_skin") -> str:
    """Convert arbitrary text into a lowercase underscore-only identifier."""
    cleaned = re.sub(r"[^a-z0-9]+", "_", value.strip().lower()).strip("_")
    return cleaned or fallback


def validate_safe_segment(value: str, field_name: str) -> str:
    """Reject empty values or path traversal segments (.., /, \\)."""
    if not value or not value.strip():
        raise ValueError(f"{field_name} must not be empty.")
    if ".." in value or "/" in value or "\\" in value or Path(value).is_absolute():
        raise ValueError(
            f"Invalid {field_name}: path traversal or separators ('..', '/', '\\\\') are not allowed."
        )
    return value


def _try_import_callable(
    module_name: str, candidate_names: tuple[str, ...]
) -> Optional[Callable[..., Any]]:
    """Try importing a module and returning the first matching callable."""
    try:
        module = importlib.import_module(module_name)
    except ImportError as exc:
        logger.debug("Optional module %s unavailable (%s); using mock fallback.", module_name, exc)
        return None

    for name in candidate_names:
        fn = getattr(module, name, None)
        if callable(fn):
            return fn
    logger.debug(
        "Module %s loaded but none of %s were found; using mock fallback.",
        module_name,
        candidate_names,
    )
    return None


def _normalize_result(result: Any) -> dict[str, Any]:
    """Convert a Pydantic model or dict into a plain dictionary."""
    if hasattr(result, "model_dump"):
        return dict(result.model_dump())
    if isinstance(result, dict):
        return dict(result)
    return {"result": result}


def list_cars() -> dict[str, Any]:
    """List supported pre-mapped cars from templates/*.json plus auto-mappable AC_CARS_DIR cars."""
    ac_cars_dir, configured = get_ac_cars_dir()
    templates_dir = REPO_ROOT / "templates"
    template_files = sorted(templates_dir.glob("*.json")) if templates_dir.is_dir() else []

    if template_files:
        cars: list[dict[str, Any]] = []
        mapped_ids: set[str] = set()
        for template_path in template_files:
            with template_path.open("r", encoding="utf-8") as fh:
                data = json.load(fh)
            car_id = data.get("car_id") or template_path.stem
            mapped_ids.add(car_id)
            cars.append(
                {
                    "car_id": car_id,
                    "name": data.get("display_name") or data.get("name") or car_id,
                    "mapped": True,
                    "auto_mappable": True,
                    "body_texture": data.get("body_texture", "SkinBase_DEFAULT.dds"),
                    "has_plates": data.get("has_plates", True),
                    "template_path": str(template_path),
                    "base_skins": data.get("base_skins", ["black_red", "0_white_scorpion"]),
                    "metadata": data,
                }
            )

        if configured and ac_cars_dir.is_dir():
            for entry in sorted(ac_cars_dir.iterdir(), key=lambda p: p.name.lower()):
                if not entry.is_dir() or entry.name.startswith(".") or entry.name in mapped_ids:
                    continue
                has_kn5 = any(entry.glob("*.kn5"))
                if not has_kn5:
                    continue
                display_name = entry.name
                ui_car = entry / "ui" / "ui_car.json"
                if ui_car.is_file():
                    try:
                        display_name = json.loads(
                            ui_car.read_text(encoding="utf-8-sig", errors="replace")
                        ).get("name") or display_name
                    except Exception:
                        pass
                cars.append(
                    {
                        "car_id": entry.name,
                        "name": display_name,
                        "mapped": False,
                        "auto_mappable": True,
                        "base_skins": ["default"],
                    }
                )

        return {
            "status": "ok",
            "mock": False,
            "cars": cars,
            "ac_cars_dir": str(ac_cars_dir),
            "ac_cars_dir_configured": configured,
            "next_step": "Call lookup_brand(company_name) for Mode A or generate_custom_art(prompt, kind) for Mode B.",
        }

    ref_dir = REPO_ROOT / "abarth500" / "abarth500"
    car_name = "Abarth 500 EsseEsse"
    ui_car_path = ref_dir / "ui" / "ui_car.json"
    if ui_car_path.is_file():
        try:
            with ui_car_path.open("r", encoding="utf-8") as fh:
                ui_car = json.load(fh)
            car_name = ui_car.get("name") or car_name
        except (OSError, json.JSONDecodeError):
            pass

    return {
        "status": "ok",
        "mock": True,
        "cars": [
            {
                "car_id": "abarth500",
                "name": car_name,
                "reference_dir": str(ref_dir),
                "base_skins": ["black_red", "0_white_scorpion"],
            }
        ],
        "ac_cars_dir": str(ac_cars_dir),
        "ac_cars_dir_configured": configured,
        "next_step": "Call lookup_brand(company_name) for Mode A or generate_custom_art(prompt, kind) for Mode B.",
    }


def lookup_brand(company_name: str) -> dict[str, Any]:
    """Fetch brand colors/logo via src.brand.resolver or return deterministic mock defaults."""
    if not company_name or not company_name.strip():
        raise ValueError("company_name must not be empty.")

    resolver_fn = _try_import_callable(
        "src.brand.resolver", ("lookup_brand", "resolve_brand", "get_brand")
    )
    if resolver_fn is not None:
        raw = _normalize_result(resolver_fn(company_name.strip()))
        raw.setdefault("status", "ok")
        raw["mock"] = False
        raw.setdefault(
            "next_step",
            "Call generate_car_skin(...) with these brand defaults to compile and install the skin.",
        )
        return raw

    normalized_key = re.sub(r"\s+", " ", company_name.strip().lower())
    canonical_key = BRAND_ALIASES.get(normalized_key, normalized_key)

    if canonical_key in KNOWN_BRANDS:
        preset = dict(KNOWN_BRANDS[canonical_key])
    else:
        digest = hashlib.sha256(normalized_key.encode("utf-8")).digest()
        r1, g1, b1 = 30 + (digest[0] % 160), 30 + (digest[1] % 160), 30 + (digest[2] % 160)
        r2, g2, b2 = 120 + (digest[3] % 135), 120 + (digest[4] % 135), 120 + (digest[5] % 135)
        luminance = 0.299 * r1 + 0.587 * g1 + 0.114 * b1
        text_color = "#111111" if luminance > 155 else "#F5F5F5"
        clean_brand = company_name.strip()
        slug = sanitize_identifier(clean_brand, fallback="brand")
        preset = {
            "brand_name": clean_brand,
            "primary_color": f"#{r1:02X}{g1:02X}{b1:02X}",
            "accent_color": f"#{r2:02X}{g2:02X}{b2:02X}",
            "text_color": text_color,
            "skin_name": f"{clean_brand} Racing",
            "skin_folder_name": f"{slug}_racing",
            "team_name": f"{clean_brand} Racing",
            "base_skin": "black_red",
        }

    livery_defaults = {
        "car_id": "abarth500",
        "skin_folder_name": preset["skin_folder_name"],
        "skin_name": preset["skin_name"],
        "brand_name": preset["brand_name"],
        "primary_color": preset["primary_color"],
        "accent_color": preset["accent_color"],
        "text_color": preset["text_color"],
        "logo_path": None,
        "pattern_path": None,
        "plate_text": sanitize_identifier(preset["brand_name"], "CUSTOM").upper()[:8],
        "country_code": "BE",
        "country_name": "Belgium",
        "driver_name": "Custom Driver",
        "team_name": preset["team_name"],
        "car_number": "01",
        "base_skin": preset["base_skin"],
    }

    return {
        "status": "ok",
        "mock": True,
        "company_name": company_name.strip(),
        "brand_name": preset["brand_name"],
        "primary_color": preset["primary_color"],
        "accent_color": preset["accent_color"],
        "text_color": preset["text_color"],
        "logo_path": None,
        "livery_defaults": livery_defaults,
        "next_step": "Call generate_car_skin(...) with these defaults (or customized overrides) to build the skin.",
    }


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    cleaned = hex_color.lstrip("#")
    return (int(cleaned[0:2], 16), int(cleaned[2:4], 16), int(cleaned[4:6], 16))


def _render_mock_art(prompt: str, kind: str, output_path: Path) -> None:
    """Render a deterministic 512x512 PNG placeholder logo or pattern via Pillow."""
    digest = hashlib.sha256(f"{kind}:{prompt}".encode("utf-8")).digest()
    primary = (40 + digest[0] % 180, 40 + digest[1] % 180, 40 + digest[2] % 180, 255)
    accent = (100 + digest[3] % 155, 100 + digest[4] % 155, 100 + digest[5] % 155, 255)

    size = 512
    if kind == "logo":
        img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        draw.ellipse((48, 48, size - 48, size - 48), fill=primary, outline=accent, width=18)
        draw.polygon([(156, 336), (256, 128), (356, 336), (256, 276)], fill=accent)
        draw.ellipse((216, 216, 296, 296), fill=(255, 255, 255, 255))
    else:
        img = Image.new("RGBA", (size, size), primary)
        draw = ImageDraw.Draw(img)
        stripe_width = 48
        for offset in range(-size, size * 2, stripe_width * 2):
            draw.polygon(
                [
                    (offset, 0),
                    (offset + stripe_width, 0),
                    (offset + stripe_width - size, size),
                    (offset - size, size),
                ],
                fill=accent,
            )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(output_path, format="PNG")


def generate_custom_art(prompt: str, kind: str = "logo") -> dict[str, Any]:
    """Generate a custom logo or pattern via src.brand.pollinations or Pillow mock."""
    if not prompt or not prompt.strip():
        raise ValueError("prompt must not be empty.")
    if kind not in ("logo", "pattern"):
        raise ValueError(f"kind must be 'logo' or 'pattern' (got {kind!r}).")

    art_fn = _try_import_callable("src.brand.pollinations", ("generate_custom_art", "generate_art"))
    if art_fn is not None:
        raw = _normalize_result(art_fn(prompt.strip(), kind=kind))
        raw.setdefault("status", "ok")
        raw["mock"] = False
        raw.setdefault("kind", kind)
        raw.setdefault(
            "next_step",
            f"Pass the generated {kind}_path into generate_car_skin(...) to apply it.",
        )
        return raw

    ac_cars_dir, configured = get_ac_cars_dir()
    art_dir = ac_cars_dir / "_generated_art"
    slug = sanitize_identifier(prompt, fallback=kind)[:32]
    short_hash = hashlib.sha256(prompt.strip().encode("utf-8")).hexdigest()[:8]
    out_path = art_dir / f"{kind}_{slug}_{short_hash}.png"
    _render_mock_art(prompt.strip(), kind, out_path)

    key_name = "logo_path" if kind == "logo" else "pattern_path"
    return {
        "status": "ok",
        "mock": True,
        "kind": kind,
        "prompt": prompt.strip(),
        "art_path": str(out_path),
        key_name: str(out_path),
        "ac_cars_dir": str(ac_cars_dir),
        "ac_cars_dir_configured": configured,
        "next_step": f"Pass {key_name}={str(out_path)!r} to generate_car_skin(...).",
    }


def _extract_skin_ini_sections(ref_ini_path: Path) -> str:
    """Read reference skin.ini and preserve [driver_no_HANS] and [CREW] sections."""
    default_ini = (
        "[driver_no_HANS]\n"
        "SUIT=\\sparco\\black\n"
        "GLOVES=\\sparco_racecars_tide_rg9\\red\n"
        "HELMET=\\helmet_base_red\\6\n\n"
        "[CREW]\n"
        "SUIT=\\type1\\red_black\n"
        "HELMET=\\red\n"
        "BRAND=\\abarth\n"
    )
    if not ref_ini_path.is_file():
        return default_ini

    raw_text = ref_ini_path.read_text(encoding="utf-8", errors="replace")
    kept_blocks: list[str] = []
    current_header: Optional[str] = None
    current_lines: list[str] = []

    for line in raw_text.splitlines():
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            if current_header in ("[driver_no_HANS]", "[CREW]") and current_lines:
                kept_blocks.append("\n".join(current_lines).strip())
            current_header = stripped
            current_lines = [line]
        elif current_header is not None:
            current_lines.append(line)

    if current_header in ("[driver_no_HANS]", "[CREW]") and current_lines:
        kept_blocks.append("\n".join(current_lines).strip())

    if not kept_blocks:
        return default_ini
    return "\n\n".join(kept_blocks) + "\n"


def _should_auto_resolve_logo(spec: LiverySpec) -> bool:
    """Return True when logo_path is missing or came from an unintended monogram/pattern fallback."""
    if not spec.logo_path:
        return True
    p = Path(spec.logo_path)
    if not p.is_file():
        return True
    name_low = p.name.lower()
    return name_low.endswith("_monogram_fallback.png") or name_low.endswith("_pattern_fallback.png")


def compile_skin(spec: LiverySpec) -> dict[str, Any]:
    """Compile and install an Assetto Corsa skin via src.engine.compiler or reference copy mock."""
    validate_safe_segment(spec.car_id, "car_id")
    validate_safe_segment(spec.skin_folder_name, "skin_folder_name")
    if len(spec.plate_text) > 8:
        raise ValueError(
            f"plate_text must be at most 8 characters (got {len(spec.plate_text)}: {spec.plate_text!r})."
        )

    # Auto-resolve real brand logo if caller omitted logo_path or passed a fallback monogram
    if _should_auto_resolve_logo(spec) and spec.brand_name and spec.brand_name.strip():
        resolver_fn = _try_import_callable("src.brand.resolver", ("lookup_brand",))
        if resolver_fn is not None:
            try:
                resolved = _normalize_result(resolver_fn(spec.brand_name.strip(), car_id=spec.car_id))
                cand_logo = resolved.get("logo_path")
                if (
                    cand_logo
                    and Path(cand_logo).is_file()
                    and resolved.get("source") not in ("none", "monogram_fallback", None)
                ):
                    spec = spec.model_copy(update={"logo_path": cand_logo})
            except Exception as exc:
                logger.debug("Auto brand logo lookup skipped for %r: %s", spec.brand_name, exc)

    ac_cars_dir, configured = get_ac_cars_dir()

    compiler_fn = _try_import_callable("src.engine.compiler", ("compile_skin", "generate_car_skin"))
    if compiler_fn is not None:
        sig = inspect.signature(compiler_fn)
        kwargs: dict[str, Any] = {}
        if "ac_cars_dir" in sig.parameters:
            kwargs["ac_cars_dir"] = str(ac_cars_dir)
        elif "output_dir" in sig.parameters:
            kwargs["output_dir"] = str(ac_cars_dir / spec.car_id / "skins" / spec.skin_folder_name)
        raw = _normalize_result(compiler_fn(spec, **kwargs))
        raw.setdefault("status", "ok")
        raw["mock"] = False
        raw.setdefault("ac_cars_dir", str(ac_cars_dir))
        raw.setdefault("ac_cars_dir_configured", configured)
        raw.setdefault(
            "next_step",
            f"Call list_installed_skins(car_id={spec.car_id!r}) to verify installation.",
        )
        return raw

    skins_root = REPO_ROOT / "abarth500" / "abarth500" / "skins"
    fallback_ref_dir = skins_root / "black_red"
    primary_ref_dir = skins_root / spec.base_skin
    if not primary_ref_dir.is_dir():
        primary_ref_dir = fallback_ref_dir

    if not fallback_ref_dir.is_dir():
        raise FileNotFoundError(f"Reference skin directory not found: {fallback_ref_dir}")

    target_dir = ac_cars_dir / spec.car_id / "skins" / spec.skin_folder_name
    target_dir.mkdir(parents=True, exist_ok=True)

    copied_files: list[str] = []
    for filename in REFERENCE_SKIN_FILES:
        src_file = primary_ref_dir / filename
        if not src_file.is_file():
            src_file = fallback_ref_dir / filename
        if not src_file.is_file():
            raise FileNotFoundError(f"Missing reference asset {filename} in {primary_ref_dir}")
        shutil.copy2(src_file, target_dir / filename)
        copied_files.append(filename)

    ui_skin = {
        "skinname": spec.skin_name,
        "drivername": spec.driver_name,
        "country": spec.country_name,
        "team": spec.team_name,
        "number": spec.car_number,
        "priority": 1,
    }
    (target_dir / "ui_skin.json").write_text(
        json.dumps(ui_skin, indent=2) + "\n", encoding="utf-8"
    )
    copied_files.append("ui_skin.json")

    ref_ini_path = primary_ref_dir / "skin.ini"
    if not ref_ini_path.is_file():
        ref_ini_path = fallback_ref_dir / "skin.ini"
    (target_dir / "skin.ini").write_text(
        _extract_skin_ini_sections(ref_ini_path), encoding="utf-8"
    )
    copied_files.append("skin.ini")

    return {
        "status": "ok",
        "mock": True,
        "car_id": spec.car_id,
        "skin_folder_name": spec.skin_folder_name,
        "skin_name": spec.skin_name,
        "skin_dir": str(target_dir),
        "files": sorted(copied_files),
        "spec": spec.model_dump(),
        "ac_cars_dir": str(ac_cars_dir),
        "ac_cars_dir_configured": configured,
        "next_step": f"Call list_installed_skins(car_id={spec.car_id!r}) to verify installation.",
    }


def list_installed_skins(car_id: str = "abarth500") -> dict[str, Any]:
    """List skin directories installed under <ac_cars_dir>/<car_id>/skins/."""
    validate_safe_segment(car_id, "car_id")
    ac_cars_dir, configured = get_ac_cars_dir()
    skins_dir = ac_cars_dir / car_id / "skins"

    if not skins_dir.is_dir():
        return {
            "status": "ok",
            "mock": False,
            "car_id": car_id,
            "skins_dir": str(skins_dir),
            "ac_cars_dir": str(ac_cars_dir),
            "ac_cars_dir_configured": configured,
            "count": 0,
            "skins": [],
            "next_step": "Call generate_car_skin(...) to install a new skin for this car.",
        }

    skins: list[dict[str, Any]] = []
    for entry in sorted(skins_dir.iterdir(), key=lambda p: p.name.lower()):
        if not entry.is_dir():
            continue
        ui_skin_path = entry / "ui_skin.json"
        ui_skin_data: dict[str, Any] = {}
        ui_skin_error: Optional[str] = None
        if ui_skin_path.is_file():
            try:
                ui_skin_data = json.loads(ui_skin_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                ui_skin_error = str(exc)

        skin_record: dict[str, Any] = {
            "skin_folder_name": entry.name,
            "path": str(entry),
            "ui_skin": ui_skin_data,
            "has_skin_dds": any(entry.glob("*.[dD][dD][sS]")),
            "has_skin_ini": (entry / "skin.ini").is_file(),
        }
        if ui_skin_error is not None:
            skin_record["ui_skin_error"] = ui_skin_error
        skins.append(skin_record)

    return {
        "status": "ok",
        "mock": False,
        "car_id": car_id,
        "skins_dir": str(skins_dir),
        "ac_cars_dir": str(ac_cars_dir),
        "ac_cars_dir_configured": configured,
        "count": len(skins),
        "skins": skins,
        "next_step": "Launch Assetto Corsa or inspect the generated skin folder.",
    }
