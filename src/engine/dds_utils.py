"""Pure Python + NumPy DDS reader and DXT1/DXT3/DXT5 encoder with mipmaps."""

from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import numpy as np
from PIL import Image

DDSFormat = Literal["DXT1", "DXT3", "DXT5", "BGRA32"]

# DirectX DDS header flags
DDSD_CAPS = 0x00000001
DDSD_HEIGHT = 0x00000002
DDSD_WIDTH = 0x00000004
DDSD_PITCH = 0x00000008
DDSD_PIXELFORMAT = 0x00001000
DDSD_MIPMAPCOUNT = 0x00020000
DDSD_LINEARSIZE = 0x00080000

DDPF_ALPHAPIXELS = 0x00000001
DDPF_FOURCC = 0x00000004
DDPF_RGB = 0x00000040

DDSCAPS_COMPLEX = 0x00000008
DDSCAPS_MIPMAP = 0x00400000
DDSCAPS_TEXTURE = 0x00001000


@dataclass(frozen=True)
class DDSHeader:
    width: int
    height: int
    mipmap_count: int
    pf_flags: int
    fourcc: str
    rgb_bit_count: int
    file_size: int

    @property
    def format_name(self) -> str:
        cc = self.fourcc.strip("\x00 ")
        if cc in ("DXT1", "DXT3", "DXT5"):
            return cc
        if self.rgb_bit_count == 32:
            return "BGRA32"
        return cc or "UNKNOWN"


def read_dds_header(path: str | Path) -> DDSHeader:
    """Parse the 128-byte header of a DDS file."""
    p = Path(path)
    data = p.read_bytes()
    if len(data) < 128 or data[:4] != b"DDS ":
        raise ValueError(f"Not a valid DDS file: {p}")
    height, width = struct.unpack_from("<II", data, 12)
    mipmap_count = struct.unpack_from("<I", data, 28)[0] or 1
    pf_flags = struct.unpack_from("<I", data, 80)[0]
    fourcc = data[84:88].decode("ascii", errors="replace")
    rgb_bit_count = struct.unpack_from("<I", data, 88)[0]
    return DDSHeader(
        width=width,
        height=height,
        mipmap_count=mipmap_count,
        pf_flags=pf_flags,
        fourcc=fourcc,
        rgb_bit_count=rgb_bit_count,
        file_size=len(data),
    )


def _rgb565_to_rgb888(c565: np.ndarray) -> np.ndarray:
    """Expand uint16 RGB565 array (...,) to float32 RGB888 (..., 3)."""
    r5 = (c565 >> 11) & 0x1F
    g6 = (c565 >> 5) & 0x3F
    b5 = c565 & 0x1F
    r = (r5 << 3) | (r5 >> 2)
    g = (g6 << 2) | (g6 >> 4)
    b = (b5 << 3) | (b5 >> 2)
    return np.stack([r, g, b], axis=-1).astype(np.float32)


def _rgb888_to_rgb565(rgb: np.ndarray) -> np.ndarray:
    """Quantize float32/uint8 RGB888 array (..., 3) to uint16 RGB565 (...,)."""
    c = np.clip(np.rint(rgb), 0, 255).astype(np.uint16)
    r5 = (c[..., 0] >> 3) & 0x1F
    g6 = (c[..., 1] >> 2) & 0x3F
    b5 = (c[..., 2] >> 3) & 0x1F
    return (r5 << 11) | (g6 << 5) | b5


def _pad_to_blocks(arr: np.ndarray) -> np.ndarray:
    """Pad an (H, W, C) uint8 array so H and W are multiples of 4 (edge repeat)."""
    h, w, c = arr.shape
    pad_h = (4 - (h % 4)) % 4
    pad_w = (4 - (w % 4)) % 4
    if pad_h == 0 and pad_w == 0:
        return arr
    return np.pad(arr, ((0, pad_h), (0, pad_w), (0, 0)), mode="edge")


def _to_blocks(arr: np.ndarray) -> np.ndarray:
    """Reshape padded (H, W, C) into (N_blocks, 16, C)."""
    h, w, c = arr.shape
    bh, bw = h // 4, w // 4
    return arr.reshape(bh, 4, bw, 4, c).transpose(0, 2, 1, 3, 4).reshape(bh * bw, 16, c)


def _encode_dxt1_color_blocks(rgb: np.ndarray) -> np.ndarray:
    """Encode (H, W, 3) uint8 RGB image into raw DXT1 color blocks (N, 8 bytes)."""
    padded = _pad_to_blocks(rgb)
    blocks = _to_blocks(padded).astype(np.float32)  # (N, 16, 3)
    n = blocks.shape[0]

    # Bounding-box endpoints with small inset for better perceptual accuracy
    c_min = blocks.min(axis=1)
    c_max = blocks.max(axis=1)
    inset = (c_max - c_min) / 16.0
    c_min = np.clip(c_min + inset, 0.0, 255.0)
    c_max = np.clip(c_max - inset, 0.0, 255.0)

    c0_565 = _rgb888_to_rgb565(c_max)
    c1_565 = _rgb888_to_rgb565(c_min)

    # Guarantee 4-color opaque mode by keeping c0_565 >= c1_565
    swap = c0_565 < c1_565
    if np.any(swap):
        tmp = c0_565[swap].copy()
        c0_565[swap] = c1_565[swap]
        c1_565[swap] = tmp

    p0 = _rgb565_to_rgb888(c0_565)
    p1 = _rgb565_to_rgb888(c1_565)
    p2 = (2.0 * p0 + p1) / 3.0
    p3 = (p0 + 2.0 * p1) / 3.0

    # palette shape: (N, 4, 3)
    palette = np.stack([p0, p1, p2, p3], axis=1)
    # Squared distance: (N, 16, 4)
    diff = blocks[:, :, None, :] - palette[:, None, :, :]
    dist2 = np.sum(diff * diff, axis=-1)
    indices = np.argmin(dist2, axis=-1).astype(np.uint32)  # (N, 16)

    # For degenerate blocks where c0 == c1, force index 0
    same = c0_565 == c1_565
    if np.any(same):
        indices[same] = 0

    # Pack 16 x 2-bit indices into a little-endian uint32
    shifts = (np.arange(16, dtype=np.uint32) * 2)[None, :]
    packed = np.bitwise_or.reduce(indices << shifts, axis=1)

    out = np.empty(n, dtype=np.dtype([("c0", "<u2"), ("c1", "<u2"), ("idx", "<u4")]))
    out["c0"] = c0_565
    out["c1"] = c1_565
    out["idx"] = packed
    return out.view(np.uint8).reshape(n, 8)


def _encode_dxt3_alpha_blocks(alpha: np.ndarray) -> np.ndarray:
    """Encode (H, W) uint8 alpha channel into DXT3 4-bit explicit alpha blocks (N, 8 bytes)."""
    padded = _pad_to_blocks(alpha[:, :, None])[:, :, 0]
    blocks = _to_blocks(padded[:, :, None])[:, :, 0]  # (N, 16)
    n = blocks.shape[0]
    q = np.clip((blocks.astype(np.uint16) * 15 + 127) // 255, 0, 15).astype(np.uint8)
    # Pack two 4-bit alphas per byte (low nibble = even pixel, high nibble = odd pixel)
    low = q[:, 0::2]
    high = q[:, 1::2]
    return (low | (high << 4)).reshape(n, 8)


def _encode_dxt5_alpha_blocks(alpha: np.ndarray) -> np.ndarray:
    """Encode (H, W) uint8 alpha channel into DXT5 interpolated alpha blocks (N, 8 bytes)."""
    padded = _pad_to_blocks(alpha[:, :, None])[:, :, 0]
    blocks = _to_blocks(padded[:, :, None])[:, :, 0]  # (N, 16)
    n = blocks.shape[0]

    a0 = blocks.max(axis=1).astype(np.uint8)
    a1 = blocks.min(axis=1).astype(np.uint8)

    a0f = a0.astype(np.float32)
    a1f = a1.astype(np.float32)

    # 8-value ramp when a0 > a1 (standard DXT5 alpha interpolation)
    palette = np.stack(
        [
            a0f,
            a1f,
            (6.0 * a0f + 1.0 * a1f) / 7.0,
            (5.0 * a0f + 2.0 * a1f) / 7.0,
            (4.0 * a0f + 3.0 * a1f) / 7.0,
            (3.0 * a0f + 4.0 * a1f) / 7.0,
            (2.0 * a0f + 5.0 * a1f) / 7.0,
            (1.0 * a0f + 6.0 * a1f) / 7.0,
        ],
        axis=1,
    )  # (N, 8)

    diff = np.abs(blocks.astype(np.float32)[:, :, None] - palette[:, None, :])
    indices = np.argmin(diff, axis=-1).astype(np.uint64)  # (N, 16)

    # Constant blocks: all indices 0
    same = a0 == a1
    if np.any(same):
        indices[same] = 0

    shifts = (np.arange(16, dtype=np.uint64) * 3)[None, :]
    packed_u64 = np.bitwise_or.reduce(indices << shifts, axis=1)
    idx_bytes = packed_u64.astype("<u8").view(np.uint8).reshape(n, 8)[:, :6]

    out = np.empty((n, 8), dtype=np.uint8)
    out[:, 0] = a0
    out[:, 1] = a1
    out[:, 2:8] = idx_bytes
    return out


def _encode_level(img: Image.Image, fmt: DDSFormat) -> bytes:
    rgba = np.asarray(img.convert("RGBA"), dtype=np.uint8)
    if fmt == "BGRA32":
        bgra = rgba[..., [2, 1, 0, 3]]
        return bgra.tobytes()

    color_blocks = _encode_dxt1_color_blocks(rgba[..., :3])
    if fmt == "DXT1":
        return color_blocks.tobytes()

    n = color_blocks.shape[0]
    combined = np.empty((n, 16), dtype=np.uint8)
    if fmt == "DXT3":
        combined[:, :8] = _encode_dxt3_alpha_blocks(rgba[..., 3])
    elif fmt == "DXT5":
        combined[:, :8] = _encode_dxt5_alpha_blocks(rgba[..., 3])
    else:
        raise ValueError(f"Unsupported DDS format: {fmt}")
    combined[:, 8:] = color_blocks
    return combined.tobytes()


def _level_byte_size(width: int, height: int, fmt: DDSFormat) -> int:
    if fmt == "BGRA32":
        return width * height * 4
    bw = max(1, (width + 3) // 4)
    bh = max(1, (height + 3) // 4)
    block_size = 8 if fmt == "DXT1" else 16
    return bw * bh * block_size


def build_dds_header(width: int, height: int, fmt: DDSFormat, mipmaps: int) -> bytes:
    """Build a 128-byte DirectX DDS header matching Assetto Corsa conventions."""
    header = bytearray(128)
    header[0:4] = b"DDS "

    flags = DDSD_CAPS | DDSD_HEIGHT | DDSD_WIDTH | DDSD_PIXELFORMAT
    caps = DDSCAPS_TEXTURE
    if mipmaps > 1:
        flags |= DDSD_MIPMAPCOUNT
        caps |= DDSCAPS_COMPLEX | DDSCAPS_MIPMAP

    top_size = _level_byte_size(width, height, fmt)
    if fmt == "BGRA32":
        flags |= DDSD_PITCH
        pitch_or_linear = width * 4
        pf_flags = DDPF_RGB | DDPF_ALPHAPIXELS
        fourcc = b"\x00\x00\x00\x00"
        rgb_bits = 32
        r_mask, g_mask, b_mask, a_mask = 0x00FF0000, 0x0000FF00, 0x000000FF, 0xFF000000
    else:
        flags |= DDSD_LINEARSIZE
        pitch_or_linear = top_size
        pf_flags = DDPF_FOURCC
        fourcc = fmt.encode("ascii")
        rgb_bits = 0
        r_mask = g_mask = b_mask = a_mask = 0

    struct.pack_into("<IIIIIII", header, 4, 124, flags, height, width, pitch_or_linear, 0, mipmaps)
    struct.pack_into("<II", header, 76, 32, pf_flags)
    header[84:88] = fourcc
    struct.pack_into("<IIIII", header, 88, rgb_bits, r_mask, g_mask, b_mask, a_mask)
    struct.pack_into("<I", header, 108, caps)
    return bytes(header)


def generate_mipmaps(image: Image.Image, count: int) -> list[Image.Image]:
    """Generate `count` mipmap levels starting at `image`'s original size."""
    rgba = image.convert("RGBA")
    levels: list[Image.Image] = [rgba]
    w, h = rgba.size
    for _ in range(1, max(1, count)):
        w = max(1, w // 2)
        h = max(1, h // 2)
        rgb = rgba.convert("RGB").resize((w, h), Image.Resampling.LANCZOS)
        a = rgba.getchannel("A").resize((w, h), Image.Resampling.BILINEAR)
        nxt = rgb.convert("RGBA")
        nxt.putalpha(a)
        levels.append(nxt)
    return levels


def write_dds(
    image: Image.Image,
    path: str | Path,
    fmt: DDSFormat = "DXT5",
    mipmaps: int = 6,
) -> Path:
    """Encode a PIL Image to DDS (DXT1/DXT3/DXT5/BGRA32) with mipmaps."""
    out_path = Path(path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    w, h = image.size
    mip_count = max(1, int(mipmaps))
    header = build_dds_header(w, h, fmt, mip_count)
    levels = generate_mipmaps(image, mip_count)
    payload = b"".join(_encode_level(lvl, fmt) for lvl in levels)
    out_path.write_bytes(header + payload)
    return out_path


def _decode_dxt_rgb_fallback(data: bytes, width: int, height: int, fmt: str) -> Image.Image:
    """Pure NumPy fallback decoder for DXT1/DXT3/DXT5 base mip level."""
    bw = max(1, (width + 3) // 4)
    bh = max(1, (height + 3) // 4)
    n = bw * bh
    block_size = 8 if fmt == "DXT1" else 16
    raw = np.frombuffer(data, dtype=np.uint8, count=n * block_size).reshape(n, block_size)

    color_raw = raw[:, 0:8] if fmt == "DXT1" else raw[:, 8:16]
    c0_u16 = color_raw[:, 0].astype(np.uint16) | (color_raw[:, 1].astype(np.uint16) << 8)
    c1_u16 = color_raw[:, 2].astype(np.uint16) | (color_raw[:, 3].astype(np.uint16) << 8)
    idx_u32 = (
        color_raw[:, 4].astype(np.uint32)
        | (color_raw[:, 5].astype(np.uint32) << 8)
        | (color_raw[:, 6].astype(np.uint32) << 16)
        | (color_raw[:, 7].astype(np.uint32) << 24)
    )

    p0 = _rgb565_to_rgb888(c0_u16)
    p1 = _rgb565_to_rgb888(c1_u16)
    p2 = (2.0 * p0 + p1) / 3.0
    p3 = (p0 + 2.0 * p1) / 3.0
    palette = np.clip(np.rint(np.stack([p0, p1, p2, p3], axis=1)), 0, 255).astype(np.uint8)

    shifts = (np.arange(16, dtype=np.uint32) * 2)[None, :]
    c_idx = (idx_u32[:, None] >> shifts) & 0x3
    rgb_blocks = palette[np.arange(n)[:, None], c_idx]  # (N, 16, 3)

    if fmt == "DXT1":
        a_blocks = np.full((n, 16), 255, dtype=np.uint8)
    elif fmt == "DXT3":
        a_raw = raw[:, 0:8]
        low = (a_raw & 0x0F) * 17
        high = ((a_raw >> 4) & 0x0F) * 17
        a_blocks = np.empty((n, 16), dtype=np.uint8)
        a_blocks[:, 0::2] = low
        a_blocks[:, 1::2] = high
    else:  # DXT5
        a0 = raw[:, 0].astype(np.float32)
        a1 = raw[:, 1].astype(np.float32)
        a_pal = np.empty((n, 8), dtype=np.uint8)
        a_pal[:, 0] = raw[:, 0]
        a_pal[:, 1] = raw[:, 1]
        gt = a0 > a1
        for k in range(1, 7):
            ramp8 = np.clip(np.rint(((7 - k) * a0 + k * a1) / 7.0), 0, 255).astype(np.uint8)
            a_pal[:, k + 1] = ramp8
        if np.any(~gt):
            le = ~gt
            for k in range(1, 5):
                ramp6 = np.clip(np.rint(((5 - k) * a0[le] + k * a1[le]) / 5.0), 0, 255).astype(np.uint8)
                a_pal[le, k + 1] = ramp6
            a_pal[le, 6] = 0
            a_pal[le, 7] = 255
        idx_u64 = np.zeros(n, dtype=np.uint64)
        for i in range(6):
            idx_u64 |= raw[:, 2 + i].astype(np.uint64) << np.uint64(8 * i)
        a_shifts = (np.arange(16, dtype=np.uint64) * 3)[None, :]
        a_idx = (idx_u64[:, None] >> a_shifts) & np.uint64(0x7)
        a_blocks = a_pal[np.arange(n)[:, None], a_idx]

    rgba_blocks = np.concatenate([rgb_blocks, a_blocks[:, :, None]], axis=-1)
    img = (
        rgba_blocks.reshape(bh, bw, 4, 4, 4)
        .transpose(0, 2, 1, 3, 4)
        .reshape(bh * 4, bw * 4, 4)
    )
    return Image.fromarray(img[:height, :width], mode="RGBA")


def read_dds_rgba(path: str | Path) -> Image.Image:
    """Read a DDS file into a PIL RGBA Image, preserving the alpha channel."""
    p = Path(path)
    try:
        with Image.open(p) as im:
            return im.convert("RGBA").copy()
    except Exception:
        hdr = read_dds_header(p)
        data = p.read_bytes()[128:]
        fmt = hdr.format_name
        if fmt in ("DXT1", "DXT3", "DXT5"):
            return _decode_dxt_rgb_fallback(data, hdr.width, hdr.height, fmt)
        if fmt == "BGRA32":
            arr = np.frombuffer(data, dtype=np.uint8, count=hdr.width * hdr.height * 4)
            arr = arr.reshape(hdr.height, hdr.width, 4)[..., [2, 1, 0, 3]]
            return Image.fromarray(arr, mode="RGBA")
        raise
