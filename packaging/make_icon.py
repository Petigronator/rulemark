"""Draws packaging/rulemark.ico: a plain "R" on the same navy tile as the web icon.

Pure numpy + zlib (no Pillow). It is a placeholder on purpose: to use a real logo,
drop your own rulemark.ico into this folder and skip this script.
Run: python packaging/make_icon.py
"""
import struct
import zlib
from pathlib import Path

import numpy as np

SIZES = (16, 32, 48, 256)
MASTER = 1536  # divisible by every icon size; drawn large, then averaged down (cheap anti-aliasing)
BG = (0x10, 0x18, 0x26)
FG = (0x4C, 0xC2, 0xA0)


def _rect(x, y, x0, y0, x1, y1):
    return (x >= x0) & (x <= x1) & (y >= y0) & (y <= y1)


def _convex(x, y, pts):
    """Inside test for a convex polygon given clockwise or counter-clockwise."""
    sign = None
    inside = np.ones_like(x, dtype=bool)
    for (ax, ay), (bx, by) in zip(pts, pts[1:] + pts[:1], strict=True):
        cross = (bx - ax) * (y - ay) - (by - ay) * (x - ax)
        if sign is None:
            sign = 1 if ((pts[2][0] - ax) * (by - ay) - (pts[2][1] - ay) * (bx - ax)) < 0 else -1
        inside &= (cross * sign) >= 0
    return inside


def render_master() -> np.ndarray:
    axis = (np.arange(MASTER) + 0.5) / MASTER
    x, y = np.meshgrid(axis, axis)
    # Rounded-square tile.
    r = 0.19
    cx, cy = np.clip(x, r, 1 - r), np.clip(y, r, 1 - r)
    tile = (x - cx) ** 2 + (y - cy) ** 2 <= r * r
    # The letter R: stem, bowl (two bars and a half ring) and a diagonal leg.
    stem = _rect(x, y, 0.30, 0.22, 0.42, 0.78)
    top = _rect(x, y, 0.30, 0.22, 0.58, 0.34)
    mid = _rect(x, y, 0.30, 0.47, 0.58, 0.59)
    d2 = (x - 0.58) ** 2 + (y - 0.405) ** 2
    ring = (x >= 0.58) & (d2 <= 0.185**2) & (d2 >= 0.065**2)
    leg = _convex(x, y, [(0.48, 0.58), (0.62, 0.58), (0.74, 0.78), (0.60, 0.78)])
    letter = stem | top | mid | ring | leg
    rgba = np.zeros((MASTER, MASTER, 4), dtype=np.float64)
    rgba[..., :3] = BG  # transparent pixels keep the tile colour, so edges do not get a dark halo
    rgba[letter & tile, :3] = FG
    rgba[..., 3] = tile * 255.0
    return rgba


def downscale(img: np.ndarray, size: int) -> np.ndarray:
    k = MASTER // size
    out = img.reshape(size, k, size, k, 4).mean(axis=(1, 3))
    return np.rint(out).astype(np.uint8)


def png_bytes(rgba: np.ndarray) -> bytes:
    h, w, _ = rgba.shape
    raw = b"".join(b"\x00" + rgba[row].tobytes() for row in range(h))  # filter type 0 per row

    def chunk(tag: bytes, data: bytes) -> bytes:
        body = tag + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def ico_bytes(pngs: dict[int, bytes]) -> bytes:
    header = struct.pack("<HHH", 0, 1, len(pngs))
    offset = 6 + 16 * len(pngs)
    entries, blobs = b"", b""
    for size, data in pngs.items():
        dim = 0 if size >= 256 else size  # 0 means 256 in the ICO format
        entries += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(data), offset)
        blobs += data
        offset += len(data)
    return header + entries + blobs


def main() -> None:
    master = render_master()
    pngs = {s: png_bytes(downscale(master, s)) for s in SIZES}
    out = Path(__file__).parent / "rulemark.ico"
    out.write_bytes(ico_bytes(pngs))
    (Path(__file__).parent / "rulemark-preview.png").write_bytes(pngs[256])
    print(f"wrote {out} ({out.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
