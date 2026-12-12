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


def _resolve_base_skin_dir(template: dict[str, Any], base_skin: str) -> Path:
    ref_rel = template.get("reference_skins_dir", f"{template['car_id']}/{template['car_id']}/skins")
    base_dir = REPO_ROOT / ref_rel / base_skin
    if base_dir.exists():
        return base_dir

    # Fallback: check AC_CARS_DIR if repo copy isn't present
    ac_cars_dir = os.environ.get("AC_CARS_DIR", "").strip()
    if ac_cars_dir:
        alt = Path(ac_cars_dir) / template["car_id"] / "skins" / base_skin
        if alt.exists():
            return alt

    raise FileNotFoundError(f"Reference base skin directory not found: {base_dir}")


def _recolor_preserving_shading(
    base_rgba: Image.Image,
    target_rgb: tuple[int, int, int],
    strength: float = 0.92,
) -> Image.Image:
    """Recolor an RGB surface toward target_rgb while keeping AO, seams, and shading."""
    arr = np.asarray(base_rgba.convert("RGBA"), dtype=np.float32)
    rgb = arr[..., :3] / 255.0

    # Relative luminance preserves panel lines and ambient occlusion
    lum = 0.2126 * rgb[..., 0] + 0.7152 * rgb[..., 1] + 0.0722 * rgb[..., 2]
    # Lift luminance slightly for dark base skins (like black_red) so primary color stays visible
    mean_lum = float(np.median(lum))
    if mean_lum < 0.25:
        shade = np.clip(0.55 + lum * 1.4, 0.20, 1.15)
    else:
        shade = np.clip(lum / max(mean_lum, 0.35), 0.22, 1.15)

    # Reduce recolor strength on very dark trim/rubber pixels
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
    opacity: float = 0.22,
) -> Image.Image:
    """Overlay an optional Mode B custom pattern texture (e.g. from Pollinations.ai)."""
    if not pattern_path:
        return canvas
    p = Path(pattern_path)
    if not p.exists():
        return canvas

    base_arr = np.asarray(canvas.convert("RGBA"), dtype=np.float32)
    with Image.open(p) as pat_raw:
        pat = pat_raw.convert("RGBA").resize(canvas.size, Image.Resampling.BICUBIC)
    pat_arr = np.asarray(pat, dtype=np.float32)

    alpha = (pat_arr[..., 3:4] / 255.0) * opacity
    base_arr[..., :3] = base_arr[..., :3] * (1.0 - alpha) + pat_arr[..., :3] * alpha
    return Image.fromarray(np.clip(np.rint(base_arr), 0, 255).astype(np.uint8), mode="RGBA")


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
    txt = _hex_to_rgb(text_color)

    draw.ellipse([pad, pad, size - pad, size - pad], fill=(*accent, 255), outline=(*txt, 255), width=max(4, size // 32))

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
                    logo = raw.convert("RGBA")
                    logo.thumbnail((size, size), Image.Resampling.LANCZOS)
                    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
                    ox = (size - logo.width) // 2
                    oy = (size - logo.height) // 2
                    canvas.alpha_composite(logo, (ox, oy))
                    return canvas
            except Exception:
                pass
    return _create_monogram_logo(spec.brand_name, spec.accent_color, spec.text_color, size=size)


def _paste_rotated(
    canvas: Image.Image,
    overlay: Image.Image,
    box_norm: list[float],
    rotation_deg: float,
) -> None:
    """Fit overlay into normalized box [x0, y0, x1, y1], rotate, and alpha-composite."""
    cw, ch = canvas.size
    x0, y0 = int(box_norm[0] * cw), int(box_norm[1] * ch)
    x1, y1 = int(box_norm[2] * cw), int(box_norm[3] * ch)
    bw, bh = max(8, x1 - x0), max(8, y1 - y0)

    layer = overlay.copy()
    layer.thumbnail((bw, bh), Image.Resampling.LANCZOS)
    if rotation_deg:
        layer = layer.rotate(rotation_deg, expand=True, resample=Image.Resampling.BICUBIC)
        layer.thumbnail((bw, bh), Image.Resampling.LANCZOS)

    px = x0 + (bw - layer.width) // 2
    py = y0 + (bh - layer.height) // 2
    canvas.alpha_composite(layer, (px, py))


def _render_wordmark(
    text: str,
    color_hex: str,
    width: int = 512,
    height: int = 128,
) -> Image.Image:
    """Render a transparent horizontal wordmark image."""
    clean = (text or "").strip().upper()
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    if not clean:
        return img
    draw = ImageDraw.Draw(img)
    rgb = _hex_to_rgb(color_hex)

    font_size = int(height * 0.68)
    font = load_font(font_size, bold=True)
    bbox = draw.textbbox((0, 0), clean, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    if tw > width - 16 and tw > 0:
        font_size = max(14, int(font_size * ((width - 16) / float(tw))))
        font = load_font(font_size, bold=True)
        bbox = draw.textbbox((0, 0), clean, font=font)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]

    tx = (width - tw) // 2 - bbox[0]
    ty = (height - th) // 2 - bbox[1]
    draw.text((tx, ty), clean, fill=(*rgb, 255), font=font)
    return img


def _apply_uv_zones(
    canvas: Image.Image,
    template: dict[str, Any],
    spec: LiverySpec,
    logo_img: Image.Image,
) -> Image.Image:
    """Apply accent stripes, mirrors, logos, and wordmarks using verified UV orientations."""
    out = canvas.convert("RGBA")
    draw = ImageDraw.Draw(out, "RGBA")
    cw, ch = out.size
    accent_rgb = _hex_to_rgb(spec.accent_color)
    wordmark = _render_wordmark(spec.brand_name, spec.text_color, width=512, height=112)

    uv_zones = template.get("uv_zones", {})
    for zone_name, cfg in uv_zones.items():
        if not isinstance(cfg, dict):
            continue
        kind = cfg.get("kind")
        rot = float(cfg.get("rotation", 0))

        if kind == "accent" and "box" in cfg:
            b = cfg["box"]
            draw.rectangle(
                [int(b[0] * cw), int(b[1] * ch), int(b[2] * cw), int(b[3] * ch)],
                fill=(*accent_rgb, 215),
            )
            continue

        if "stripe_box" in cfg:
            sb = cfg["stripe_box"]
            draw.rectangle(
                [int(sb[0] * cw), int(sb[1] * ch), int(sb[2] * cw), int(sb[3] * ch)],
                fill=(*accent_rgb, 235),
            )

        if "logo_box" in cfg:
            _paste_rotated(out, logo_img, cfg["logo_box"], rot)

        if "text_center" in cfg and "box" in cfg:
            tcx, tcy = cfg["text_center"]
            w_norm = 0.22 if kind == "side" else 0.18
            h_norm = 0.055
            text_box = [
                max(0.0, tcx - w_norm / 2.0),
                max(0.0, tcy - h_norm / 2.0),
                min(1.0, tcx + w_norm / 2.0),
                min(1.0, tcy + h_norm / 2.0),
            ]
            _paste_rotated(out, wordmark, text_box, rot)

    # Restore strict opaque alpha before compiler re-attaches base metallic mask
    return out


def _build_livery_png(spec: LiverySpec, logo_img: Image.Image) -> Image.Image:
    """Create a 256x256 Assetto Corsa UI livery badge."""
    size = 256
    primary = _hex_to_rgb(spec.primary_color)
    accent = _hex_to_rgb(spec.accent_color)
    img = Image.new("RGBA", (size, size), (*primary, 255))
    draw = ImageDraw.Draw(img)

    # Diagonal racing stripe
    draw.polygon([(0, int(size * 0.72)), (size, int(size * 0.22)), (size, int(size * 0.40)), (0, int(size * 0.90))], fill=(*accent, 255))
    draw.rectangle([0, 0, size - 1, size - 1], outline=(245, 245, 245, 200), width=4)

    badge = logo_img.copy()
    badge.thumbnail((148, 148), Image.Resampling.LANCZOS)
    img.alpha_composite(badge, ((size - badge.width) // 2, (size - badge.height) // 2))
    return img


def _build_preview_jpg(spec: LiverySpec, logo_img: Image.Image) -> Image.Image:
    """Create a 1022x575 showroom-style preview card for AC car selector."""
    w, h = 1022, 575
    primary = _hex_to_rgb(spec.primary_color)
    accent = _hex_to_rgb(spec.accent_color)
    txt = _hex_to_rgb(spec.text_color)

    img = Image.new("RGB", (w, h), primary)
    draw = ImageDraw.Draw(img)

    # Accent slash band
    draw.polygon([(0, h), (int(w * 0.62), 0), (int(w * 0.76), 0), (int(w * 0.14), h)], fill=accent)
    draw.rectangle([0, h - 10, w, h], fill=accent)

    # Paste centered logo on left
    badge = logo_img.copy()
    badge.thumbnail((240, 240), Image.Resampling.LANCZOS)
    img.paste(badge.convert("RGB"), (84, (h - badge.height) // 2 - 20), mask=badge.getchannel("A"))

    # Typography on right
    title_font = load_font(56, bold=True)
    sub_font = load_font(28, bold=False)
    meta_font = load_font(22, bold=True)

    draw.text((380, 175), spec.skin_name, fill=txt, font=title_font)
    draw.text((380, 250), f"#{spec.car_number}  |  {spec.team_name}", fill=txt, font=sub_font)
    draw.text((380, 295), f"{spec.driver_name} ({spec.country_name})", fill=txt, font=sub_font)
    draw.text((380, 355), f"PLATE: [{spec.country_code}] {spec.plate_text}", fill=txt, font=meta_font)
    return img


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
    primary_rgb = _hex_to_rgb(spec.primary_color)
    accent_rgb = _hex_to_rgb(spec.accent_color)

    # 1. SkinBase_DEFAULT.dds (DXT5, preserved base alpha channel!)
    skin_base_src = base_dir / "SkinBase_DEFAULT.dds"
    skin_base_cfg = tex_specs.get("SkinBase_DEFAULT.dds", {})
    base_rgba = read_dds_rgba(skin_base_src)
    base_alpha = base_rgba.getchannel("A").copy()  # Critical: AC metallic/detail mask

    recolored = _recolor_preserving_shading(base_rgba, primary_rgb, strength=0.92)
    recolored = _blend_pattern_overlay(recolored, spec.pattern_path, opacity=0.22)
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
    crew_src = base_dir / "ac_crew.dds"
    crew_cfg = tex_specs.get("ac_crew.dds", {})
    if crew_src.exists():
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
    dash_src = base_dir / "MAT_plancia.dds"
    dash_cfg = tex_specs.get("MAT_plancia.dds", {})
    dash_w = int(dash_cfg.get("width", 16))
    dash_h = int(dash_cfg.get("height", 16))
    if dash_src.exists():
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
    metal_src = base_dir / "metal_detail.dds"
    if metal_src.exists():
        metal_out = out_dir / "metal_detail.dds"
        shutil.copy2(metal_src, metal_out)
        written_files.append(str(metal_out))

    # 6. livery.png, preview.jpg, ui_skin.json, skin.ini
    livery_path = out_dir / "livery.png"
    _build_livery_png(spec, logo_img).save(livery_path, format="PNG")
    written_files.append(str(livery_path))

    preview_path = out_dir / "preview.jpg"
    _build_preview_jpg(spec, logo_img).save(preview_path, format="JPEG", quality=92)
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
