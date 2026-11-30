"""Pure-Python BC1 (DXT1) block helpers: decode a block region, locate blocks. Encoding is done by texconv."""
import struct


def _565(c):
    r = (c >> 11) & 31; g = (c >> 5) & 63; b = c & 31
    return ((r << 3) | (r >> 2), (g << 2) | (g >> 4), (b << 3) | (b >> 2))


def decode_block(blk):
    """8 bytes -> list of 16 RGBA tuples (row-major)."""
    c0, c1, idx = struct.unpack("<HHI", blk)
    a, b = _565(c0), _565(c1)
    if c0 > c1:
        pal = [a + (255,), b + (255,),
               tuple((2 * a[k] + b[k]) // 3 for k in range(3)) + (255,),
               tuple((a[k] + 2 * b[k]) // 3 for k in range(3)) + (255,)]
    else:
        pal = [a + (255,), b + (255,), tuple((a[k] + b[k]) // 2 for k in range(3)) + (255,), (0, 0, 0, 0)]
    return [pal[(idx >> (2 * i)) & 3] for i in range(16)]


def blocks_per_row(width):
    return max(1, (width + 3) // 4)


def block_offset(width, bx, by):
    return (by * blocks_per_row(width) + bx) * 8


def decode_region(data, width, bx0, by0, bx1, by1, skip=None):
    """Decode blocks [bx0,bx1) x [by0,by1) of a BC1 mip. Returns (w, h, pixels) with pixels as list of rows of RGBA.
    skip(bx, by) -> True leaves that block undecoded (None pixels): used for blocks that will be fully overwritten."""
    w = (bx1 - bx0) * 4; h = (by1 - by0) * 4
    rows = [[None] * w for _ in range(h)]
    for by in range(by0, by1):
        for bx in range(bx0, bx1):
            if skip is not None and skip(bx, by):
                continue
            o = block_offset(width, bx, by)
            px = decode_block(data[o:o + 8])
            for i in range(16):
                rows[(by - by0) * 4 + i // 4][(bx - bx0) * 4 + i % 4] = px[i]
    return w, h, rows
