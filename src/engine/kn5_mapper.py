"""KN5 binary parser and automatic 3D-to-UV livery template mapper for Assetto Corsa cars."""

from __future__ import annotations

import io
import json
import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from .dds_utils import _decode_dxt_rgb_fallback, read_dds_header


@dataclass
class KN5Material:
    name: str
    shader: str
    blend_mode: int
    alpha_tested: int
    depth_mode: int
    props: Dict[str, float] = field(default_factory=dict)
    tex_maps: Dict[str, str] = field(default_factory=dict)


@dataclass
class KN5Mesh:
    name: str
    vertices: np.ndarray  # (N, 3) float64
    normals: np.ndarray   # (N, 3) float64
    uvs: np.ndarray       # (N, 2) float32
    tris: np.ndarray      # (M, 3) uint32
    mat_id: int


def _read_str(f) -> str:
    n = struct.unpack("<i", f.read(4))[0]
    if n <= 0:
        return ""
    return f.read(n).decode("utf-8", errors="replace")


def parse_kn5(
    kn5_path: Path,
    include_inactive: bool = False,
) -> Tuple[Dict[str, bytes], Dict[str, str], List[KN5Material], List[KN5Mesh]]:
    """Parse textures, materials, and world-transformed meshes from a KN5 file."""
    textures: Dict[str, bytes] = {}
    textures_ci: Dict[str, str] = {}
    materials: List[KN5Material] = []
    meshes: List[KN5Mesh] = []

    with kn5_path.open("rb") as f:
        magic = f.read(6)
        if magic != b"sc6969":
            raise ValueError(f"Invalid KN5 magic {magic!r} in {kn5_path}")
        version = struct.unpack("<i", f.read(4))[0]
        if version >= 6:
            _unknown = struct.unpack("<i", f.read(4))[0]

        tex_count = struct.unpack("<i", f.read(4))[0]
        for _ in range(tex_count):
            _active = struct.unpack("<i", f.read(4))[0]
            tname = _read_str(f)
            data_len = struct.unpack("<i", f.read(4))[0]
            data = f.read(data_len)
            textures[tname] = data
            textures_ci[tname.lower()] = tname

        mat_count = struct.unpack("<i", f.read(4))[0]
        for _ in range(mat_count):
            mname = _read_str(f)
            shader = _read_str(f)
            blend_mode, alpha_tested, depth_mode = struct.unpack("<BBi", f.read(6))
            prop_count = struct.unpack("<i", f.read(4))[0]
            props: Dict[str, float] = {}
            for _ in range(prop_count):
                pname = _read_str(f)
                val1 = struct.unpack("<f", f.read(4))[0]
                f.read(36)
                props[pname] = val1
            tex_map_count = struct.unpack("<i", f.read(4))[0]
            tex_maps: Dict[str, str] = {}
            for _ in range(tex_map_count):
                sampler = _read_str(f)
                _slot = struct.unpack("<i", f.read(4))[0]
                tname = _read_str(f)
                tex_maps[sampler] = tname
            materials.append(
                KN5Material(
                    name=mname,
                    shader=shader,
                    blend_mode=blend_mode,
                    alpha_tested=alpha_tested,
                    depth_mode=depth_mode,
                    props=props,
                    tex_maps=tex_maps,
                )
            )

        def transform_mesh(
            name: str,
            vdata_pos: np.ndarray,
            vdata_norm: np.ndarray,
            vdata_uv: np.ndarray,
            idata: np.ndarray,
            cur_mat: np.ndarray,
            mat_id: int,
        ) -> None:
            vc = vdata_pos.shape[0]
            ones = np.ones((vc, 1), dtype=np.float64)
            pts = (np.hstack([vdata_pos.astype(np.float64), ones]) @ cur_mat)[:, :3]

            rot = cur_mat[:3, :3]
            try:
                n_mat = np.linalg.inv(rot).T
            except np.linalg.LinAlgError:
                n_mat = rot
            norms = vdata_norm.astype(np.float64) @ n_mat
            lens = np.linalg.norm(norms, axis=1, keepdims=True)
            norms = np.where(lens > 1e-12, norms / np.maximum(lens, 1e-12), np.array([0.0, 1.0, 0.0]))

            tri_count = idata.shape[0] // 3
            tris = idata[: tri_count * 3].astype(np.uint32).reshape(tri_count, 3)
            if np.linalg.det(rot) < 0:
                tris = tris[:, [0, 2, 1]]

            meshes.append(
                KN5Mesh(
                    name=name,
                    vertices=pts,
                    normals=norms,
                    uvs=vdata_uv,
                    tris=tris,
                    mat_id=mat_id,
                )
            )

        def read_node(parent_mat: np.ndarray, parent_active: bool) -> None:
            node_class = struct.unpack("<i", f.read(4))[0]
            name = _read_str(f)
            children_count = struct.unpack("<i", f.read(4))[0]
            active = bool(struct.unpack("<B", f.read(1))[0])
            effective_active = parent_active and active
            cur_mat = parent_mat

            if node_class == 1:  # Dummy
                local_mat = np.array(struct.unpack("<16f", f.read(64)), dtype=np.float64).reshape(4, 4)
                cur_mat = local_mat @ parent_mat
            elif node_class == 2:  # Mesh
                _cast_shadows, is_visible, _is_transparent = struct.unpack("<3B", f.read(3))
                vc = struct.unpack("<i", f.read(4))[0]
                vdata = (
                    np.frombuffer(f.read(vc * 44), dtype="<f4").reshape(vc, 11)
                    if vc > 0
                    else np.zeros((0, 11), dtype="<f4")
                )
                ic = struct.unpack("<i", f.read(4))[0]
                idata = np.frombuffer(f.read(ic * 2), dtype="<u2") if ic > 0 else np.zeros((0,), dtype="<u2")
                mat_id, _layer = struct.unpack("<2i", f.read(8))
                _lod_in, _lod_out = struct.unpack("<2f", f.read(8))
                _bb_sphere = struct.unpack("<4f", f.read(16))
                is_renderable = bool(struct.unpack("<B", f.read(1))[0])

                if (effective_active or include_inactive) and bool(is_visible) and is_renderable and vc > 0 and ic >= 3:
                    transform_mesh(name, vdata[:, :3], vdata[:, 3:6], vdata[:, 6:8], idata, cur_mat, mat_id)
            elif node_class == 3:  # SkinnedMesh
                _cast_shadows, is_visible, _is_transparent = struct.unpack("<3B", f.read(3))
                bone_count = struct.unpack("<i", f.read(4))[0]
                for _ in range(bone_count):
                    _bname = _read_str(f)
                    f.read(64)
                vc = struct.unpack("<i", f.read(4))[0]
                vdata = (
                    np.frombuffer(f.read(vc * 76), dtype="<f4").reshape(vc, 19)
                    if vc > 0
                    else np.zeros((0, 19), dtype="<f4")
                )
                ic = struct.unpack("<i", f.read(4))[0]
                idata = np.frombuffer(f.read(ic * 2), dtype="<u2") if ic > 0 else np.zeros((0,), dtype="<u2")
                mat_id, _layer = struct.unpack("<2i", f.read(8))
                _lod_in, _lod_out = struct.unpack("<2f", f.read(8))

                if (effective_active or include_inactive) and bool(is_visible) and vc > 0 and ic >= 3:
                    transform_mesh(name, vdata[:, :3], vdata[:, 3:6], vdata[:, 6:8], idata, cur_mat, mat_id)
            else:
                raise ValueError(f"Unknown KN5 node_class {node_class} at offset {f.tell()}")

            for _ in range(children_count):
                read_node(cur_mat, effective_active)

        read_node(np.eye(4, dtype=np.float64), True)

    return textures, textures_ci, materials, meshes


_REJECT_MAT_TOKENS = {
    "sottoscocca",
    "plastica",
    "plastic",
    "int",
    "interior",
    "cockpit",
    "tyre",
    "tire",
    "rim",
    "wheel",
    "glass",
    "vetro",
    "windscreen",
    "mechanics",
    "chassis",
    "carpaint_black",
    "carpet",
    "tessuto",
    "leather",
    "velluto",
    "scarico",
    "plate",
    "light",
    "brake",
    "disc",
    "piano",
    "electronic",
    "electronics",
    "spoiler",
}

_PREFER_MAT_TOKENS = (
    "livrea",
    "livery",
    "carpaint",
    "skin",
    "body",
    "paint",
)


def _is_rejected_material(mat: KN5Material, diff_name: str) -> bool:
    import re

    m_low = mat.name.lower()
    d_low = diff_name.lower()
    if "ext_carbon" in m_low or "carpaint_black" in m_low:
        return True
    tokens = set(re.split(r"[^a-z0-9]+", f"{m_low} {d_low}"))
    return any(tok in _REJECT_MAT_TOKENS for tok in tokens if tok)


def detect_paint_material(
    materials: List[KN5Material],
    meshes: List[KN5Mesh],
    textures: Dict[str, bytes],
    textures_ci: Dict[str, str],
) -> Tuple[List[int], KN5Material, str, bytes]:
    """Identify the primary exterior car-paint material(s) and embedded diffuse texture."""
    mat_area: Dict[int, float] = {}
    for m in meshes:
        if m.mat_id < 0 or m.mat_id >= len(materials) or len(m.tris) == 0:
            continue
        v, t = m.vertices, m.tris
        v0, v1, v2 = v[t[:, 0]], v[t[:, 1]], v[t[:, 2]]
        area = float(0.5 * np.linalg.norm(np.cross(v1 - v0, v2 - v0), axis=1).sum())
        mat_area[m.mat_id] = mat_area.get(m.mat_id, 0.0) + area

    best_score = -1.0
    best_mid: Optional[int] = None
    best_diff: Optional[str] = None

    for mid, area in mat_area.items():
        mat = materials[mid]
        diff = mat.tex_maps.get("txDiffuse", "")
        if not diff:
            continue
        real_key = diff if diff in textures else textures_ci.get(diff.lower())
        if not real_key or not textures.get(real_key):
            continue
        if _is_rejected_material(mat, real_key):
            continue

        score = area
        shader_low = mat.shader.lower()
        if "damage_dirt" in shader_low:
            score *= 8.0
        elif "multimap" in shader_low:
            score *= 4.0

        hay = f"{mat.name} {real_key}".lower()
        if any(tok in hay for tok in _PREFER_MAT_TOKENS):
            score *= 5.0
        if "ao_" in real_key.lower() or "skin" in real_key.lower():
            score *= 2.0

        if score > best_score:
            best_score = score
            best_mid = mid
            best_diff = real_key

    # Fallback: relax reject filter if no exterior paint candidate matched
    if best_mid is None or best_diff is None:
        for mid, area in sorted(mat_area.items(), key=lambda kv: kv[1], reverse=True):
            mat = materials[mid]
            diff = mat.tex_maps.get("txDiffuse", "")
            real_key = diff if diff in textures else textures_ci.get(diff.lower())
            if real_key and textures.get(real_key):
                best_mid = mid
                best_diff = real_key
                break

    if best_mid is None or best_diff is None:
        raise ValueError("Could not detect a car paint material with txDiffuse in KN5.")

    matching_mids = [
        mid
        for mid in mat_area
        if not _is_rejected_material(materials[mid], materials[mid].tex_maps.get("txDiffuse", ""))
        and materials[mid].tex_maps.get("txDiffuse", "").lower() == best_diff.lower()
    ]
    if not matching_mids:
        matching_mids = [best_mid]

    return matching_mids, materials[best_mid], best_diff, textures[best_diff]


def rasterize_uv_mask(
    meshes: List[KN5Mesh],
    mat_ids: List[int],
    size: int = 2048,
) -> Image.Image:
    """Rasterize exterior paint UV islands onto a grayscale mask (255=paint, 0=non-paint)."""
    mask = Image.new("L", (size, size), 0)
    draw = ImageDraw.Draw(mask)
    mid_set = set(mat_ids)

    for m in meshes:
        if m.mat_id not in mid_set or len(m.tris) == 0:
            continue
        uv = m.uvs
        for tri in m.tris:
            tri_uv = uv[tri].astype(np.float64)
            # Shift into [0, 1) around triangle centroid to avoid wrapping across edges
            shift = np.floor(tri_uv.mean(axis=0))
            tri_uv = tri_uv - shift
            # Skip triangles that span across huge UV wrap seams
            if (tri_uv[:, 0].max() - tri_uv[:, 0].min()) > 0.45 or (tri_uv[:, 1].max() - tri_uv[:, 1].min()) > 0.45:
                continue
            pts = [
                (float(tri_uv[0, 0] * size), float(tri_uv[0, 1] * size)),
                (float(tri_uv[1, 0] * size), float(tri_uv[1, 1] * size)),
                (float(tri_uv[2, 0] * size), float(tri_uv[2, 1] * size)),
            ]
            draw.polygon(pts, fill=255)

    # Slight dilation closes 1-pixel raster edges between adjacent triangles
    return mask.filter(ImageFilter.MaxFilter(3))


def _inset_box(box: List[float], pad_x: float = 0.18, pad_y: float = 0.18) -> List[float]:
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    return [
        round(x0 + w * pad_x, 4),
        round(y0 + h * pad_y, 4),
        round(x1 - w * pad_x, 4),
        round(y1 - h * pad_y, 4),
    ]


def extract_uv_zones(meshes: List[KN5Mesh], mat_ids: List[int]) -> Dict[str, Any]:
    """Compute UV bounding boxes & verified 3D-to-UV rotations for hood, roof, doors, and rear."""
    mid_set = set(mat_ids)
    all_v0, all_v1, all_v2, all_uv0, all_uv1, all_uv2 = [], [], [], [], [], []
    for m in meshes:
        if m.mat_id not in mid_set or len(m.tris) == 0:
            continue
        t = m.tris
        all_v0.append(m.vertices[t[:, 0]])
        all_v1.append(m.vertices[t[:, 1]])
        all_v2.append(m.vertices[t[:, 2]])
        all_uv0.append(m.uvs[t[:, 0]])
        all_uv1.append(m.uvs[t[:, 1]])
        all_uv2.append(m.uvs[t[:, 2]])

    if not all_v0:
        return {}

    v0, v1, v2 = np.vstack(all_v0), np.vstack(all_v1), np.vstack(all_v2)
    uv0, uv1, uv2 = np.vstack(all_uv0), np.vstack(all_uv1), np.vstack(all_uv2)

    cross = np.cross(v1 - v0, v2 - v0)
    areas3d = 0.5 * np.linalg.norm(cross, axis=1)
    duv1, duv2 = uv1 - uv0, uv2 - uv0
    areas_uv = 0.5 * np.abs(duv1[:, 0] * duv2[:, 1] - duv1[:, 1] * duv2[:, 0])

    valid = (areas3d > 1e-7) & (areas_uv > 1e-8)
    v0, v1, v2 = v0[valid], v1[valid], v2[valid]
    uv0, uv1, uv2 = uv0[valid], uv1[valid], uv2[valid]
    cross, areas3d, areas_uv = cross[valid], areas3d[valid], areas_uv[valid]

    normals = cross / (2.0 * areas3d[:, None])
    centers = (v0 + v1 + v2) / 3.0
    uv_c = np.mod((uv0 + uv1 + uv2) / 3.0, 1.0)

    xmin, ymin, zmin = centers.min(axis=0)
    xmax, ymax, zmax = centers.max(axis=0)
    zn = (centers[:, 2] - zmin) / (zmax - zmin + 1e-8)
    yn = (centers[:, 1] - ymin) / (ymax - ymin + 1e-8)
    xn = centers[:, 0] / (max(abs(xmin), abs(xmax)) + 1e-8)

    candidates = [
        ("hood", (zn > 0.60) & (normals[:, 1] > 0.55) & (np.abs(xn) < 0.60), np.array([1.0, 0.0, 0.0])),
        ("roof", (yn > 0.78) & (normals[:, 1] > 0.65) & (np.abs(xn) < 0.55), np.array([1.0, 0.0, 0.0])),
        (
            "left_door",
            (normals[:, 0] > 0.60) & (xn > 0.55) & (zn > 0.22) & (zn < 0.72) & (yn > 0.16) & (yn < 0.75),
            np.array([0.0, 0.0, -1.0]),
        ),
        (
            "right_door",
            (normals[:, 0] < -0.60) & (xn < -0.55) & (zn > 0.22) & (zn < 0.72) & (yn > 0.16) & (yn < 0.75),
            np.array([0.0, 0.0, 1.0]),
        ),
        ("rear", (zn < 0.18) & (normals[:, 2] < -0.45) & (np.abs(xn) < 0.55) & (yn > 0.25), np.array([-1.0, 0.0, 0.0])),
    ]

    zones: Dict[str, Any] = {}
    for zname, mask, w_right in candidates:
        if int(mask.sum()) < 10:
            continue
        u_vals, v_vals, w_vals = uv_c[mask, 0], uv_c[mask, 1], areas_uv[mask]
        hist, ue, ve = np.histogram2d(u_vals, v_vals, bins=16, range=[[0.0, 1.0], [0.0, 1.0]], weights=w_vals)
        pu, pv = np.unravel_index(np.argmax(hist), hist.shape)
        cu, cv = 0.5 * (ue[pu] + ue[pu + 1]), 0.5 * (ve[pv] + ve[pv + 1])
        near = (np.abs(u_vals - cu) < 0.22) & (np.abs(v_vals - cv) < 0.22)
        idx = np.where(mask)[0][near]
        if len(idx) < 5:
            idx = np.where(mask)[0]

        u0, u1 = np.percentile(uv_c[idx, 0], [10, 90])
        v0p, v1p = np.percentile(uv_c[idx, 1], [10, 90])
        if (u1 - u0) < 0.03 or (v1p - v0p) < 0.03:
            continue

        du_r = dv_r = 0.0
        for i in idx:
            mat3 = np.vstack([v1[i] - v0[i], v2[i] - v0[i], normals[i]])
            try:
                m_inv = np.linalg.inv(mat3)
            except np.linalg.LinAlgError:
                continue
            du1, dv1 = uv1[i] - uv0[i]
            du2, dv2 = uv2[i] - uv0[i]
            gu = m_inv @ np.array([du1, du2, 0.0])
            gv = m_inv @ np.array([dv1, dv2, 0.0])
            a = float(areas_uv[i])
            du_r += a * float(np.dot(gu, w_right))
            dv_r += a * float(np.dot(gv, w_right))

        ang = float(np.degrees(np.arctan2(-dv_r, du_r)))
        rot = int(round(ang / 90.0) * 90)
        if rot == -180:
            rot = 180

        raw_box = [round(float(u0), 4), round(float(v0p), 4), round(float(u1), 4), round(float(v1p), 4)]
        if zname == "hood":
            zones["hood"] = {
                "kind": "hood_panel",
                "rotation": rot,
                "logo_box": _inset_box(raw_box, 0.20, 0.20),
            }
        elif zname in ("left_door", "right_door"):
            zones[zname] = {
                "kind": "door_lockup",
                "rotation": rot,
                "lockup_box": _inset_box(raw_box, 0.16, 0.16),
            }
        else:
            zones[zname] = {
                "kind": "logo_only",
                "rotation": rot,
                "logo_box": _inset_box(raw_box, 0.22, 0.22),
            }

    return zones


def _decode_embedded_texture(raw_bytes: bytes) -> Image.Image:
    """Decode embedded DDS/PNG/TGA texture bytes into PIL RGBA."""
    try:
        with Image.open(io.BytesIO(raw_bytes)) as im:
            return im.convert("RGBA").copy()
    except Exception:
        if len(raw_bytes) >= 128 and raw_bytes[:4] == b"DDS ":
            h, w = struct.unpack_from("<II", raw_bytes, 12)
            fourcc = raw_bytes[84:88].decode("ascii", errors="replace").strip("\x00 ")
            if fourcc in ("DXT1", "DXT3", "DXT5"):
                return _decode_dxt_rgb_fallback(raw_bytes[128:], w, h, fourcc)
            rgb_bits = struct.unpack_from("<I", raw_bytes, 88)[0]
            if rgb_bits == 32:
                arr = np.frombuffer(raw_bytes[128:], dtype=np.uint8, count=w * h * 4)
                arr = arr.reshape(h, w, 4)[..., [2, 1, 0, 3]]
                return Image.fromarray(arr, mode="RGBA")
        raise


def find_primary_kn5(car_dir: Path) -> Optional[Path]:
    """Find the main LOD0 .kn5 file inside an Assetto Corsa car directory."""
    if not car_dir.is_dir():
        return None
    kn5s = sorted(car_dir.glob("*.kn5"))
    if not kn5s:
        return None

    lod0 = [
        p
        for p in kn5s
        if not any(
            p.stem.lower().endswith(sfx)
            for sfx in ("_b", "_c", "_d", "_lod_b", "_lod_c", "_lod_d", "collider")
        )
    ]
    pool = lod0 if lod0 else kn5s
    return max(pool, key=lambda p: p.stat().st_size)


def auto_map_car(
    car_id: str,
    car_dir: Path,
    templates_dir: Path,
    kn5_path: Optional[Path] = None,
    display_name: Optional[str] = None,
) -> Dict[str, Any]:
    """Auto-generate templates/<car_id>.json + lightweight PNG assets from a car's KN5."""
    resolved_kn5 = kn5_path or find_primary_kn5(car_dir)
    if resolved_kn5 is None or not resolved_kn5.is_file():
        raise FileNotFoundError(f"No .kn5 model found for car '{car_id}' in {car_dir}")

    if not display_name:
        ui_car = car_dir / "ui" / "ui_car.json"
        if ui_car.is_file():
            try:
                raw_json = ui_car.read_text(encoding="utf-8-sig", errors="replace")
                display_name = json.loads(raw_json).get("name")
            except Exception:
                display_name = None
    display_name = display_name or car_id.replace("_", " ").title()

    textures, textures_ci, materials, meshes = parse_kn5(resolved_kn5, include_inactive=False)
    mat_ids, _mat, diff_name, diff_bytes = detect_paint_material(materials, meshes, textures, textures_ci)

    base_rgba = _decode_embedded_texture(diff_bytes)
    target_w = max(2048, base_rgba.width)
    target_h = max(2048, base_rgba.height)
    if base_rgba.size != (target_w, target_h):
        # Resize RGB and A separately so alpha=0 metallic mask pixels do not zero out RGB
        rgb_resized = base_rgba.convert("RGB").resize((target_w, target_h), Image.Resampling.LANCZOS)
        alpha_resized = base_rgba.getchannel("A").resize((target_w, target_h), Image.Resampling.BILINEAR)
        base_rgba = rgb_resized.convert("RGBA")
        base_rgba.putalpha(alpha_resized)

    mask_img = rasterize_uv_mask(meshes, mat_ids, size=target_w)
    uv_zones = extract_uv_zones(meshes, mat_ids)

    assets_dir = templates_dir / "assets" / car_id
    assets_dir.mkdir(parents=True, exist_ok=True)
    base_rgba.save(assets_dir / "body_base.png", format="PNG")
    mask_img.save(assets_dir / "body_mask.png", format="PNG")

    has_plates = "plate_d.dds" in textures_ci
    if not has_plates and (car_dir / "skins").is_dir():
        has_plates = any((car_dir / "skins").glob("*/Plate_D.dds"))

    template: Dict[str, Any] = {
        "car_id": car_id,
        "name": display_name,
        "display_name": display_name,
        "paint_mode": "ao_mask",
        "body_texture": diff_name,
        "has_plates": has_plates,
        "base_skins": ["default"],
        "default_base_skin": "default",
        "textures": {
            diff_name: {
                "width": target_w,
                "height": target_h,
                "format": "DXT5",
                "mipmaps": 6,
                "preserve_alpha": True,
            }
        },
        "uv_zones": uv_zones,
        "skin_ini_defaults": {
            "driver_no_HANS": {
                "SUIT": "\\sparco\\black",
                "GLOVES": "\\sparco_racecars_tide_rg9\\red",
                "HELMET": "\\helmet_base_red\\6",
            },
            "CREW": {
                "SUIT": "\\type1\\red_black",
                "HELMET": "\\red",
                "BRAND": "\\abarth",
            },
        },
    }

    if has_plates:
        template["textures"]["Plate_D.dds"] = {
            "width": 1024,
            "height": 256,
            "format": "DXT1",
            "mipmaps": 9,
            "expected_size": 174904,
        }
        template["textures"]["Plate_NM.dds"] = {
            "width": 1024,
            "height": 256,
            "format": "DXT1",
            "mipmaps": 9,
            "expected_size": 174904,
        }

    templates_dir.mkdir(parents=True, exist_ok=True)
    tpl_path = templates_dir / f"{car_id}.json"
    tpl_path.write_text(json.dumps(template, indent=2) + "\n", encoding="utf-8")
    return template
