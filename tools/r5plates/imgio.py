"""Tiny image I/O without Pillow: read 8-bit PNG (RGB/RGBA/grey, non-interlaced), write 32-bit TGA and PNG.
Pixels are lists of rows of (r, g, b, a) tuples. Meant for small images (plate-sized), not full 4K textures."""
import struct
import zlib


def read_png(path):
    b = open(path, "rb").read()
    assert b[:8] == b"\x89PNG\r\n\x1a\n", "not a PNG"
    o, idat, w = 8, b"", None
    while o < len(b):
        n, t = struct.unpack(">I4s", b[o:o + 8]); d = b[o + 8:o + 8 + n]; o += 12 + n
        if t == b"IHDR":
            w, h, depth, ctype, _, _, inter = struct.unpack(">IIBBBBB", d)
            assert depth == 8 and inter == 0 and ctype in (0, 2, 4, 6), f"unsupported PNG {depth}/{ctype}/{inter}"
        elif t == b"IDAT":
            idat += d
        elif t == b"IEND":
            break
    bpp = {0: 1, 2: 3, 4: 2, 6: 4}[ctype]
    raw = zlib.decompress(idat); stride = w * bpp
    rows, prev, p = [], bytearray(stride), 0
    for _ in range(h):
        f = raw[p]; line = bytearray(raw[p + 1:p + 1 + stride]); p += 1 + stride
        for i in range(stride):
            a = line[i - bpp] if i >= bpp else 0; up = prev[i]; c = prev[i - bpp] if i >= bpp else 0
            if f == 1: line[i] = (line[i] + a) & 255
            elif f == 2: line[i] = (line[i] + up) & 255
            elif f == 3: line[i] = (line[i] + ((a + up) >> 1)) & 255
            elif f == 4:
                pa, pb, pc = abs(up - c), abs(a - c), abs(a + up - 2 * c)
                line[i] = (line[i] + (a if pa <= pb and pa <= pc else up if pb <= pc else c)) & 255
        prev = line
        if ctype == 6: rows.append([tuple(line[i:i + 4]) for i in range(0, stride, 4)])
        elif ctype == 2: rows.append([tuple(line[i:i + 3]) + (255,) for i in range(0, stride, 3)])
        elif ctype == 0: rows.append([(v, v, v, 255) for v in line])
        else: rows.append([(line[i], line[i], line[i], line[i + 1]) for i in range(0, stride, 2)])
    return w, h, rows


def write_tga(path, w, h, rows):
    hdr = struct.pack("<BBBHHBHHHHBB", 0, 0, 2, 0, 0, 0, 0, 0, w, h, 32, 0x28)  # top-left origin, 8 alpha bits
    out = bytearray(hdr)
    for r in rows:
        for (R, G, B, A) in r:
            out += bytes((B, G, R, A))
    open(path, "wb").write(out)


def read_tga(path):
    """Uncompressed or RLE 24/32-bit TGA (as written by texconv)."""
    b = open(path, "rb").read()
    idlen, cmap, itype = b[0], b[1], b[2]
    w, h, bpp, desc = struct.unpack_from("<HHBB", b, 12)
    o = 18 + idlen
    n = bpp // 8; total = w * h; px = []
    if itype in (2, 3):
        for i in range(total):
            px.append(b[o + i * n:o + i * n + n])
    elif itype == 10:
        while len(px) < total:
            c = b[o]; o += 1
            if c & 0x80:
                v = b[o:o + n]; o += n; px.extend([v] * ((c & 0x7F) + 1))
            else:
                k = c + 1; px.extend(b[o + i * n:o + i * n + n] for i in range(k)); o += k * n
    else:
        raise ValueError(f"unsupported TGA type {itype}")
    conv = (lambda v: (v[2], v[1], v[0], v[3])) if n == 4 else (lambda v: (v[2], v[1], v[0], 255))
    rows = [[conv(px[y * w + x]) for x in range(w)] for y in range(h)]
    if not desc & 0x20:   # bottom-left origin
        rows.reverse()
    return w, h, rows


def png_bytes(w, h, rows):
    raw = b"".join(b"\x00" + bytes(v for px in r for v in px) for r in rows)
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


def write_png(path, w, h, rows):
    open(path, "wb").write(png_bytes(w, h, rows))


def rows_to_bytes(rows):
    return bytes(v for r in rows for px in r for v in px)


def flatten_alpha(buf, bg=(42, 42, 42)):
    """RGBA bytes -> RGBA bytes with alpha composited onto bg (alpha 255)."""
    out = bytearray(len(buf))
    for i in range(0, len(buf), 4):
        a = buf[i + 3]
        if a == 255:
            out[i:i + 4] = buf[i:i + 3] + b"\xff"
        else:
            ia = 255 - a
            out[i] = (buf[i] * a + bg[0] * ia + 127) // 255
            out[i + 1] = (buf[i + 1] * a + bg[1] * ia + 127) // 255
            out[i + 2] = (buf[i + 2] * a + bg[2] * ia + 127) // 255
            out[i + 3] = 255
    return bytes(out)


def halve(buf, w, h):
    """2x2 box downscale of RGBA bytes."""
    nw, nh = max(1, w // 2), max(1, h // 2)
    out = bytearray(nw * nh * 4)
    for y in range(nh):
        r0 = (2 * y) * w * 4; r1 = min(2 * y + 1, h - 1) * w * 4
        for x in range(nw):
            a = r0 + 8 * x; b = a + 4 if 2 * x + 1 < w else a; c = r1 + 8 * x; d = c + 4 if 2 * x + 1 < w else c
            o = (y * nw + x) * 4
            for k in range(4):
                out[o + k] = (buf[a + k] + buf[b + k] + buf[c + k] + buf[d + k] + 2) >> 2
    return bytes(out), nw, nh


def resample(buf, w, h, nw, nh):
    """High-quality-enough resize of RGBA bytes: box-halve while >2x too big, then bilinear. Returns rows."""
    while w >= 2 * nw and h >= 2 * nh and w > 1 and h > 1:
        buf, w, h = halve(buf, w, h)
    rows = []
    sx = w / nw; sy = h / nh
    for y in range(nh):
        fy = max(0.0, (y + 0.5) * sy - 0.5); y0 = min(int(fy), h - 1); y1 = min(y0 + 1, h - 1); ty = fy - y0
        row = []
        for x in range(nw):
            fx = max(0.0, (x + 0.5) * sx - 0.5); x0 = min(int(fx), w - 1); x1 = min(x0 + 1, w - 1); tx = fx - x0
            i00 = (y0 * w + x0) * 4; i01 = (y0 * w + x1) * 4; i10 = (y1 * w + x0) * 4; i11 = (y1 * w + x1) * 4
            px = []
            for k in range(4):
                top = buf[i00 + k] + (buf[i01 + k] - buf[i00 + k]) * tx
                bot = buf[i10 + k] + (buf[i11 + k] - buf[i10 + k]) * tx
                px.append(int(top + (bot - top) * ty + 0.5))
            row.append(tuple(px))
        rows.append(row)
    return rows


def resize_nearest(w, h, rows, nw, nh):
    return [[rows[min(h - 1, y * h // nh)][min(w - 1, x * w // nw)] for x in range(nw)] for y in range(nh)]


def rotate_cw(w, h, rows, deg):
    """Rotate pixels clockwise by 0/90/180/270. Returns (w, h, rows)."""
    for _ in range((deg // 90) % 4):
        rows = [[rows[h - 1 - y][x] for y in range(h)] for x in range(w)]
        w, h = h, w
    return w, h, rows
