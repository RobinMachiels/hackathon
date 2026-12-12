"""Business logic bridging the Master Box API with src.brand, src.engine, and adapters."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import Any, Optional

from src.brand.resolver import LIVERY_SPEC_FIELDS, lookup_brand as resolver_lookup_brand
from src.engine.compiler import compile_skin as engine_compile_skin
from src.mcp_server import adapters
from src.schema import LiverySpec

from .config import Settings
from .schemas import validate_safe_identifier


def _is_within_dir(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def _allowed_asset_roots(settings: Settings) -> tuple[Path, ...]:
    roots = [
        settings.data_dir,
        settings.brand_logos_dir,
        Path(tempfile.gettempdir()) / "ac_livery_brand_cache",
        Path(tempfile.gettempdir()) / "ac_livery_art_cache",
    ]
    env_cache = (os.environ.get("BRAND_CACHE_DIR") or "").strip()
    if env_cache:
        roots.append(Path(env_cache))
    ac_dir, _ = adapters.get_ac_cars_dir()
    roots.append(ac_dir / "_generated_art")
    return tuple(roots)


def resolve_safe_asset_path(raw_path: Optional[str], settings: Settings) -> Optional[str]:
    """Validate and resolve a logo_path or pattern_path to an allowed local file."""
    if raw_path is None:
        return None
    cleaned = str(raw_path).strip()
    if not cleaned:
        return None

    api_prefix = "/api/v1/liveries/brand-logos/"
    if cleaned.startswith(api_prefix):
        filename = cleaned[len(api_prefix):]
        if "/" in filename or "\\" in filename or ".." in filename:
            raise ValueError("Invalid brand logo reference")
        candidate = (settings.brand_logos_dir / filename).resolve()
        if not _is_within_dir(candidate, settings.brand_logos_dir) or not candidate.is_file():
            raise ValueError("Referenced brand logo does not exist")
        return str(candidate)

    candidate = Path(cleaned).resolve()
    if not any(_is_within_dir(candidate, root) for root in _allowed_asset_roots(settings)):
        raise ValueError("Asset path is outside allowed cache/data directories")
    if not candidate.is_file():
        raise ValueError("Referenced asset file does not exist")
    return str(candidate)


def list_supported_cars(settings: Settings) -> list[dict[str, Any]]:
    """Return supported cars via adapters.list_cars()."""
    if settings.ac_cars_dir is not None:
        os.environ.setdefault("AC_CARS_DIR", str(settings.ac_cars_dir))
    raw = adapters.list_cars()
    cars_out: list[dict[str, Any]] = []
    for item in raw.get("cars", []):
        car_id = str(item["car_id"])
        meta = item.get("metadata") or {}
        display_name = str(
            item.get("display_name")
            or meta.get("display_name")
            or item.get("name")
            or car_id
        )
        cars_out.append(
            {
                "car_id": car_id,
                "display_name": display_name,
                "base_skins": list(item.get("base_skins") or ["black_red"]),
                "mapped": bool(item.get("mapped", True)),
                "has_plates": bool(item.get("has_plates", True)),
            }
        )
    return cars_out


def lookup_brand_defaults(
    company_name: str,
    *,
    car_id: str,
    settings: Settings,
) -> dict[str, Any]:
    """Resolve brand colors, logo preview URL, and LiverySpec defaults."""
    cache_dir = str(settings.data_dir / "brand_cache")
    if car_id == "abarth500":
        # Reuse adapter entry point directly when using default car_id, falling back cleanly.
        try:
            resolved = resolver_lookup_brand(
                company_name,
                car_id=car_id,
                cache_dir=cache_dir,
                fallback_mode="monogram",
            )
        except Exception:
            resolved = adapters.lookup_brand(company_name)
    else:
        try:
            resolved = resolver_lookup_brand(
                company_name,
                car_id=car_id,
                cache_dir=cache_dir,
                fallback_mode="monogram",
            )
        except Exception:
            resolved = adapters.lookup_brand(company_name)

    defaults = resolved.get("livery_defaults")
    if isinstance(defaults, dict):
        spec_dict = {field: defaults.get(field) for field in LIVERY_SPEC_FIELDS}
    else:
        spec_dict = {field: resolved.get(field) for field in LIVERY_SPEC_FIELDS}

    spec_dict["car_id"] = car_id
    if not spec_dict.get("skin_folder_name"):
        spec_dict["skin_folder_name"] = adapters.sanitize_identifier(company_name, "custom_skin") + "_racing"
    if not spec_dict.get("skin_name"):
        spec_dict["skin_name"] = f"{company_name.strip()} Racing"
    if not spec_dict.get("brand_name"):
        spec_dict["brand_name"] = company_name.strip()

    logo_preview_url: Optional[str] = None
    raw_logo_path = spec_dict.get("logo_path") or resolved.get("logo_path")
    if raw_logo_path and Path(str(raw_logo_path)).is_file():
        src_logo = Path(str(raw_logo_path))
        digest = hashlib.sha256(src_logo.read_bytes()).hexdigest()[:16]
        slug = adapters.sanitize_identifier(spec_dict["brand_name"], "brand")[:32]
        filename = f"{slug}_{digest}.png"
        dest_logo = settings.brand_logos_dir / filename
        if not dest_logo.is_file():
            shutil.copy2(src_logo, dest_logo)
        logo_preview_url = f"/api/v1/liveries/brand-logos/{filename}"
        spec_dict["logo_path"] = str(dest_logo)

    validated_spec = LiverySpec(**spec_dict).model_dump()

    return {
        "company_name": company_name,
        "brand_name": validated_spec["brand_name"],
        "primary_color": validated_spec["primary_color"],
        "accent_color": validated_spec["accent_color"],
        "text_color": validated_spec["text_color"],
        "source": resolved.get("source", "monogram_fallback"),
        "logo_preview_url": logo_preview_url,
        "spec": validated_spec,
        "livery_defaults": validated_spec,
    }


def _pack_directory_at_zip_root(source_dir: Path, zip_path: Path) -> tuple[str, int]:
    """Zip all regular files inside source_dir directly at the archive root."""
    tmp_zip = zip_path.with_suffix(".zip.tmp")
    hasher = hashlib.sha256()

    with zipfile.ZipFile(tmp_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for file_path in sorted(source_dir.rglob("*"), key=lambda p: p.as_posix()):
            if file_path.is_symlink() or not file_path.is_file():
                continue
            arcname = file_path.relative_to(source_dir).as_posix()
            zf.write(file_path, arcname=arcname)

    with tmp_zip.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            hasher.update(chunk)

    size_bytes = tmp_zip.stat().st_size
    os.replace(tmp_zip, zip_path)
    return hasher.hexdigest(), size_bytes


def compile_and_package_livery(
    *,
    livery_id: str,
    mode: str,
    raw_spec: dict[str, Any],
    art_prompt: Optional[str],
    art_kind: str,
    settings: Settings,
) -> tuple[LiverySpec, str, int, Path]:
    """Validate spec, optionally generate custom art, compile DDS, and pack skin.zip."""
    spec_input = dict(raw_spec)
    spec_input["logo_path"] = resolve_safe_asset_path(spec_input.get("logo_path"), settings)
    spec_input["pattern_path"] = resolve_safe_asset_path(spec_input.get("pattern_path"), settings)

    spec = LiverySpec(**spec_input)
    validate_safe_identifier(spec.car_id, "car_id")
    validate_safe_identifier(spec.skin_folder_name, "skin_folder_name")

    if art_prompt and art_prompt.strip():
        art_result = adapters.generate_custom_art(art_prompt.strip(), kind=art_kind)
        if art_kind == "logo" and not spec.logo_path and art_result.get("logo_path"):
            spec = spec.model_copy(update={"logo_path": str(art_result["logo_path"])})
        elif art_kind == "pattern" and not spec.pattern_path and art_result.get("pattern_path"):
            spec = spec.model_copy(update={"pattern_path": str(art_result["pattern_path"])})

    if (
        mode == "brand"
        and adapters._should_auto_resolve_logo(spec)
        and spec.brand_name.strip()
        and os.environ.get("MASTER_DISABLE_AUTO_BRAND_FETCH", "") != "1"
    ):
        try:
            resolved = resolver_lookup_brand(
                spec.brand_name.strip(),
                car_id=spec.car_id,
                cache_dir=str(settings.data_dir / "brand_cache"),
                fallback_mode="none",
            )
            cand_logo = resolved.get("logo_path")
            if (
                cand_logo
                and Path(str(cand_logo)).is_file()
                and resolved.get("source") not in ("none", "monogram_fallback", None)
            ):
                spec = spec.model_copy(update={"logo_path": str(cand_logo)})
        except Exception:
            pass

    livery_dir = settings.liveries_dir / livery_id
    compiled_dir = livery_dir / "_compiled"
    livery_dir.mkdir(parents=True, exist_ok=True)

    try:
        engine_compile_skin(
            spec,
            output_dir=compiled_dir,
            ac_cars_dir=settings.ac_cars_dir,
        )

        preview_src = compiled_dir / "preview.jpg"
        preview_dest = livery_dir / "preview.jpg"
        if not preview_src.is_file():
            raise RuntimeError("Compiler did not produce preview.jpg")
        shutil.copy2(preview_src, preview_dest)

        spec_dest = livery_dir / "spec.json"
        spec_dest.write_text(json.dumps(spec.model_dump(), indent=2) + "\n", encoding="utf-8")

        zip_path = livery_dir / "skin.zip"
        zip_sha256, zip_size_bytes = _pack_directory_at_zip_root(compiled_dir, zip_path)
        return spec, zip_sha256, zip_size_bytes, livery_dir
    except Exception:
        shutil.rmtree(livery_dir, ignore_errors=True)
        raise
    finally:
        shutil.rmtree(compiled_dir, ignore_errors=True)
