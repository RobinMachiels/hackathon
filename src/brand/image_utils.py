from __future__ import annotations

from itertools import combinations
import io
import os
from pathlib import Path
import tempfile

import numpy as np
from PIL import Image


# ---------- Corner & Background Detection ----------


# Extract 3x3 RGBA corner patches and return (median_alpha, median_rgb) per corner.
def _corner_stats(arr: np.ndarray) -> list[tuple[float, np.ndarray]]:
    h, w = arr.shape[:2]
    rh = min(3, h)
    rw = min(3, w)
    patches = [
        arr[0:rh, 0:rw],
        arr[0:rh, w - rw : w],
        arr[h - rh : h, 0:rw],
        arr[h - rh : h, w - rw : w],
    ]
    stats: list[tuple[float, np.ndarray]] = []
    for patch in patches:
        med_alpha = float(np.median(patch[:, :, 3]))
        med_rgb = np.median(patch[:, :, :3], axis=(0, 1)).astype(np.float32)
        stats.append((med_alpha, med_rgb))
    return stats


# Return the median RGB of the largest agreeing opaque corner group, or None.
def _find_solid_corner_color(
    arr: np.ndarray, alpha_threshold: int = 240, color_tolerance: int = 28
) -> np.ndarray | None:
    stats = _corner_stats(arr)
    opaque_rgbs = [rgb for alpha, rgb in stats if alpha >= alpha_threshold]
    if len(opaque_rgbs) < 3:
        return None

    # check all 4 first, then any 3-corner subset within pairwise Euclidean distance
    for group_size in (4, 3):
        if len(opaque_rgbs) < group_size:
            continue
        for group in combinations(opaque_rgbs, group_size):
            if all(
                float(np.linalg.norm(a - b)) <= color_tolerance
                for a, b in combinations(group, 2)
            ):
                return np.median(np.stack(group, axis=0), axis=0).astype(np.float32)
    return None


# Return True if >= 3 corners are opaque and share a matching RGB color.
def has_solid_background(
    img: Image.Image, alpha_threshold: int = 240, color_tolerance: int = 28
) -> bool:
    if img.width <= 0 or img.height <= 0:
        return False
    rgba = img if img.mode == "RGBA" else img.convert("RGBA")
    arr = np.asarray(rgba, dtype=np.uint8)
    return _find_solid_corner_color(arr, alpha_threshold, color_tolerance) is not None


# ---------- Flood-Fill Background Removal ----------


# Remove border-connected solid background via 4-connected BFS with feathered edges.
# Aborts and returns the original RGBA image if > 95% of opaque pixels would vanish.
def remove_background_floodfill(
    img: Image.Image, tolerance: int = 32, feather: int = 12
) -> Image.Image:
    rgba = img if img.mode == "RGBA" else img.convert("RGBA")
    h, w = rgba.height, rgba.width
    if h == 0 or w == 0:
        return rgba

    arr = np.array(rgba, dtype=np.uint8, copy=True)
    orig_alpha = arr[:, :, 3].copy()
    prev_opaque = orig_alpha > 10
    prev_opaque_count = int(np.sum(prev_opaque))
    if prev_opaque_count == 0:
        return rgba

    bg_rgb = _find_solid_corner_color(arr)
    if bg_rgb is None:
        stats = _corner_stats(arr)
        opaque_rgbs = [rgb for alpha, rgb in stats if alpha > 10]
        if not opaque_rgbs:
            return rgba
        bg_rgb = np.median(np.stack(opaque_rgbs, axis=0), axis=0).astype(np.float32)

    rgb_float = arr[:, :, :3].astype(np.float32)
    dist = np.linalg.norm(rgb_float - bg_rgb, axis=2)
    candidate = (dist <= tolerance) & (orig_alpha > 0)

    # seed 4-connected wavefront BFS from all 4 image edges
    frontier = np.zeros((h, w), dtype=bool)
    frontier[0, :] |= candidate[0, :]
    frontier[-1, :] |= candidate[-1, :]
    frontier[:, 0] |= candidate[:, 0]
    frontier[:, -1] |= candidate[:, -1]

    if not frontier.any():
        return rgba

    visited = frontier.copy()
    while frontier.any():
        nxt = np.zeros((h, w), dtype=bool)
        nxt[1:, :] |= frontier[:-1, :]
        nxt[:-1, :] |= frontier[1:, :]
        nxt[:, 1:] |= frontier[:, :-1]
        nxt[:, :-1] |= frontier[:, 1:]
        frontier = nxt & candidate & (~visited)
        visited |= frontier

    new_alpha = orig_alpha.copy()
    new_alpha[visited] = 0

    # apply smooth alpha ramp on 8-connected boundary pixels in (tolerance, tolerance + feather]
    if feather > 0:
        dilated = visited.copy()
        if h > 1:
            dilated[1:, :] |= visited[:-1, :]
            dilated[:-1, :] |= visited[1:, :]
        if w > 1:
            dilated[:, 1:] |= visited[:, :-1]
            dilated[:, :-1] |= visited[:, 1:]
        if h > 1 and w > 1:
            dilated[1:, 1:] |= visited[:-1, :-1]
            dilated[1:, :-1] |= visited[:-1, 1:]
            dilated[:-1, 1:] |= visited[1:, :-1]
            dilated[:-1, :-1] |= visited[1:, 1:]

        edge_mask = (
            dilated
            & (~visited)
            & (orig_alpha > 0)
            & (dist > tolerance)
            & (dist <= tolerance + feather)
        )
        if edge_mask.any():
            ramp = np.clip((dist[edge_mask] - tolerance) / float(feather), 0.0, 1.0)
            ramped_alpha = np.round(orig_alpha[edge_mask].astype(np.float32) * ramp).astype(
                np.uint8
            )
            new_alpha[edge_mask] = np.minimum(new_alpha[edge_mask], ramped_alpha)

    # abort if flood fill erased more than 95% of previously opaque pixels
    turned_transparent = prev_opaque & (new_alpha <= 10)
    if int(np.sum(turned_transparent)) / prev_opaque_count > 0.95:
        return rgba

    arr[:, :, 3] = new_alpha
    return Image.fromarray(arr, mode="RGBA")


# ---------- Normalization, Validation & I/O ----------


# Crop to alpha > 10 bounds, Lanczos-resize to inner target, and center with uniform padding.
def trim_and_pad(
    img: Image.Image, max_size: int = 512, padding_ratio: float = 0.06
) -> Image.Image:
    rgba = img if img.mode == "RGBA" else img.convert("RGBA")
    alpha = np.asarray(rgba, dtype=np.uint8)[:, :, 3]
    ys, xs = np.where(alpha > 10)
    if ys.size == 0:
        w = min(max(rgba.width, 1), max_size)
        h = min(max(rgba.height, 1), max_size)
        return Image.new("RGBA", (w, h), (0, 0, 0, 0))

    y_min, y_max = int(ys.min()), int(ys.max()) + 1
    x_min, x_max = int(xs.min()), int(xs.max()) + 1
    cropped = rgba.crop((x_min, y_min, x_max, y_max))

    cw, ch = cropped.size
    target_inner = max(1, int(max_size * (1.0 - 2.0 * padding_ratio)))
    scale = target_inner / float(max(cw, ch))
    new_w = min(target_inner, max(1, int(round(cw * scale))))
    new_h = min(target_inner, max(1, int(round(ch * scale))))

    resized = cropped.resize((new_w, new_h), Image.Resampling.LANCZOS)

    pad = max(0, min(int(round(max_size * padding_ratio)), (max_size - max(new_w, new_h)) // 2))
    canvas_w = new_w + 2 * pad
    canvas_h = new_h + 2 * pad
    canvas = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
    canvas.paste(resized, (pad, pad))
    return canvas


# Return False if image is too small, nearly empty, or a flat opaque square.
def is_usable_logo(img: Image.Image, min_dimension: int = 48) -> bool:
    w, h = img.size
    if w <= 0 or h <= 0 or max(w, h) < min_dimension:
        return False

    rgba = img if img.mode == "RGBA" else img.convert("RGBA")
    arr = np.asarray(rgba, dtype=np.uint8)
    alpha = arr[:, :, 3]
    opaque_mask = alpha > 10
    opaque_share = float(np.mean(opaque_mask))
    if opaque_share < 0.01:
        return False

    # allow single-color logos on transparent backgrounds; reject flat opaque rectangles
    opaque_rgb = arr[opaque_mask, :3].astype(np.float32)
    channel_stds = np.std(opaque_rgb, axis=0)
    alpha_std = float(np.std(alpha.astype(np.float32)))
    if float(np.max(channel_stds)) < 2.0 and (opaque_share > 0.98 or alpha_std < 2.0):
        return False
    return True


# Decode, validate, optionally strip solid background, trim/pad, and encode PNG bytes.
# Raises ValueError on invalid, SVG, corrupt, or unusable logo inputs.
def normalize_logo_bytes(
    raw_bytes: bytes,
    *,
    max_size: int = 512,
    padding_ratio: float = 0.06,
    remove_bg: bool = True,
) -> tuple[bytes, dict]:
    if not raw_bytes:
        raise ValueError("Empty image bytes")

    head = raw_bytes[:512].lstrip().lower()
    if head.startswith(b"<svg") or (head.startswith(b"<?xml") and b"<svg" in head):
        raise ValueError("SVG bytes must be rasterized before normalization")

    try:
        opened = Image.open(io.BytesIO(raw_bytes))
        if getattr(opened, "format", None) == "SVG":
            raise ValueError("SVG format is not supported")
        opened.load()
        rgba = opened.convert("RGBA")
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f"Invalid or corrupt image bytes: {exc}") from exc

    orig_alpha = np.asarray(rgba, dtype=np.uint8)[:, :, 3]
    had_transparency = bool(np.any(orig_alpha < 250))

    if not is_usable_logo(rgba):
        raise ValueError("Image failed usability checks (too small, empty, or flat)")

    bg_removed = False
    if remove_bg and has_solid_background(rgba):
        stripped = remove_background_floodfill(rgba)
        stripped_alpha = np.asarray(stripped, dtype=np.uint8)[:, :, 3]
        if int(np.sum(stripped_alpha <= 10)) > int(np.sum(orig_alpha <= 10)):
            rgba = stripped
            bg_removed = True

    final_img = trim_and_pad(rgba, max_size=max_size, padding_ratio=padding_ratio)
    final_alpha = np.asarray(final_img, dtype=np.uint8)[:, :, 3]
    transparent_ratio = round(float(np.mean(final_alpha <= 10)), 4)

    buf = io.BytesIO()
    final_img.save(buf, format="PNG", optimize=True)
    meta = {
        "width": final_img.width,
        "height": final_img.height,
        "had_transparency": had_transparency,
        "bg_removed": bg_removed,
        "transparent_ratio": transparent_ratio,
    }
    return buf.getvalue(), meta


# Write PNG bytes atomically via a temporary file in dest_path's parent directory.
def save_png(png_bytes: bytes, dest_path: str | Path) -> str:
    dest = Path(dest_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=dest.parent,
            prefix=f".{dest.stem}_",
            suffix=".tmp",
            delete=False,
        ) as tmp:
            tmp.write(png_bytes)
            tmp.flush()
            tmp_path = tmp.name
        os.replace(tmp_path, dest)
        tmp_path = None
    finally:
        if tmp_path is not None and os.path.exists(tmp_path):
            os.unlink(tmp_path)
    return str(dest.resolve())
