"""QA: upright plate crop from a (patched) texture."""
import math

from . import imgio, texpatch


def crop_upright(tex, uv, rotate_cw, mirrored, tmpdir, tile=128, mip=None):
    """Decode the plate rect and return (w, h, rows) upright, longest side = tile.
    mip=None: mip 1 if the texture has one (cheaper), else mip 0."""
    m = mip if mip is not None else (1 if len(tex.mipmaps) > 1 else 0)
    m = min(m, len(tex.mipmaps) - 1)
    lvl = tex.mipmaps[m]
    W0, H0 = tex.mipmaps[0].width, tex.mipmaps[0].height
    s = 1 << m
    x0, y0 = int(uv[0] * W0) // s, int(uv[1] * H0) // s
    x1, y1 = min(lvl.width, math.ceil(uv[2] * W0 / s)), min(lvl.height, math.ceil(uv[3] * H0 / s))
    x1, y1 = max(x1, x0 + 1), max(y1, y0 + 1)
    bx0, by0, bx1, by1 = x0 // 4, y0 // 4, -(-x1 // 4), -(-y1 // 4)
    w, h, rows = texpatch.decode_region_any(tex, m, bx0, by0, bx1, by1, tmpdir)
    ox, oy = bx0 * 4, by0 * 4
    rows = [r[x0 - ox:x1 - ox] for r in rows[y0 - oy:y1 - oy]]
    w, h = len(rows[0]), len(rows)
    if mirrored:
        rows = [list(reversed(r)) for r in rows]
    w, h, rows = imgio.rotate_cw(w, h, rows, (360 - rotate_cw) % 360)
    k = tile / max(w, h)
    nw, nh = max(1, round(w * k)), max(1, round(h * k))
    return nw, nh, imgio.resize_nearest(w, h, rows, nw, nh)
