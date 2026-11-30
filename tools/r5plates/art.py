"""Plate image input: load any PNG/JPG/BMP/TGA (via texconv/WIC), validate, flatten alpha, and fit it into a plate rect."""
import os
import struct

from . import imgio, texpatch

BG = (42, 42, 42)          # dark grey: letterbox bars and transparent areas
MIN_SIDE = 100             # reject images smaller than this (shorter side)
WORK_MAX = 1024            # long side of the working copy...
WORK_MIN_SHORT = 512       # ...but keep at least this much on the short side (very wide/tall images)
WORK_HARD_MAX = 4096       # never more than this on the long side


class PlateImageError(Exception):
    pass


def probe_size(path):
    """(w, h) from the file header for PNG/JPEG/BMP/TGA, else None."""
    with open(path, "rb") as f:
        b = f.read(64 * 1024)
    if b[:8] == b"\x89PNG\r\n\x1a\n" and b[12:16] == b"IHDR":
        return struct.unpack(">II", b[16:24])
    if b[:2] == b"\xff\xd8":
        o = 2
        while o + 9 < len(b):
            if b[o] != 0xFF:
                o += 1; continue
            m = b[o + 1]
            if m in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                h, w = struct.unpack(">HH", b[o + 5:o + 9]); return w, h
            if m in (0xD8, 0x01) or 0xD0 <= m <= 0xD7:
                o += 2; continue
            o += 2 + struct.unpack(">H", b[o + 2:o + 4])[0]
        return None
    if b[:2] == b"BM":
        w, h = struct.unpack("<ii", b[18:26]); return w, abs(h)
    return None


def load_plate(path, workdir, info=None):
    """Returns (rgba_bytes, w, h) of the working copy (alpha flattened onto dark grey). Raises PlateImageError.
    info (dict, optional) receives orig=(w,h), size=(w,h) after trimming, trimmed=(left, top, right, bottom)."""
    if not os.path.isfile(path):
        raise PlateImageError(f"Plate image not found: {path}")
    if os.path.getsize(path) < 32:
        raise PlateImageError("The plate image file is empty or damaged.")
    ext = os.path.splitext(path)[1].lower()
    if ext not in (".png", ".jpg", ".jpeg", ".bmp", ".tga"):
        raise PlateImageError(f"Unsupported image type '{ext}'. Use PNG or JPG.")
    size = probe_size(path) if ext != ".tga" else None
    if ext != ".tga" and size is None:
        raise PlateImageError("The plate image looks damaged (could not read its size). Re-save it as PNG or JPG.")
    if size and min(size) < MIN_SIDE:
        raise PlateImageError(f"The plate image is too small ({size[0]}x{size[1]}). Use at least {MIN_SIDE} px on the "
                              f"short side (best: 1024x1024).")
    base = ["-ft", "tga", "-f", "R8G8B8A8_UNORM", "-m", "1", "-nologo"]
    trimmed = False
    if size and not may_have_alpha(path):
        w, h = size; x0, y0, x1, y1 = 0, 0, w, h; rgba = None          # opaque format: nothing to trim
    else:
        # 1) decode at native size (texconv/WIC), RGBA bytes
        rgba, w, h = _texconv_rgba(path, base, os.path.join(workdir, "native"))
        # 2) trim ONLY fully transparent (alpha = 0) margins; opaque pixels are never removed
        x0, y0, x1, y1 = alpha_bbox(rgba, w, h)
        if x1 <= x0:
            raise PlateImageError("The plate image is completely transparent.")
        if (x0, y0, x1, y1) != (0, 0, w, h):
            rgba = b"".join(rgba[(y * w + x0) * 4:(y * w + x1) * 4] for y in range(y0, y1))
            trimmed = True
    cw, ch = x1 - x0, y1 - y0
    if info is not None:
        info.update(orig=(w, h), size=(cw, ch), trimmed=(x0, y0, w - x1, h - y1))
    if min(cw, ch) < MIN_SIDE:
        raise PlateImageError(f"The visible part of the plate image is too small ({cw}x{ch}, transparent border "
                              f"ignored). Use at least {MIN_SIDE} px on the short side (best: 1024x1024).")
    # 3) working copy size (resize by texconv when needed)
    k = min(1.0, max(WORK_MAX / max(cw, ch), WORK_MIN_SHORT / min(cw, ch)), WORK_HARD_MAX / max(cw, ch))
    tw, th = max(1, round(cw * k)), max(1, round(ch * k))
    if (tw, th) != (cw, ch) or rgba is None:
        src = path
        if trimmed:                                          # resize the trimmed pixels
            src = os.path.join(workdir, "crop", "plate_crop.tga")
            os.makedirs(os.path.dirname(src), exist_ok=True)
            _write_tga_rgba(src, cw, ch, rgba)
        rgba, tw, th = _texconv_rgba(src, base + ["-w", str(tw), "-h", str(th)], os.path.join(workdir, "work"))
    return imgio.flatten_alpha(rgba, BG), tw, th


def may_have_alpha(path):
    """False for formats/files that cannot carry transparency (JPG, PNG grey/RGB without tRNS)."""
    ext = os.path.splitext(path)[1].lower()
    if ext in (".jpg", ".jpeg"):
        return False
    if ext == ".png":
        with open(path, "rb") as f:
            b = f.read(64 * 1024)
        if len(b) > 25 and b[25] in (0, 2) and b"tRNS" not in b:
            return False
    return True


def alpha_bbox(rgba, w, h):
    """Bounding box (x0, y0, x1, y1) of pixels with alpha > 0. Fast: byte-slice counts, no per-pixel Python loop."""
    a = rgba[3::4]
    rows = [y for y in range(h) if a[y * w:(y + 1) * w].count(0) != w]
    if not rows:
        return 0, 0, 0, 0
    y0, y1 = rows[0], rows[-1] + 1
    sub = a[y0 * w:y1 * w]
    n = y1 - y0
    cols = [x for x in range(w) if sub[x::w].count(0) != n]
    return cols[0], y0, cols[-1] + 1, y1


def _texconv_rgba(src, args, out_dir):
    """Convert any image to a 32-bit TGA with texconv and return (RGBA bytes, w, h)."""
    os.makedirs(out_dir, exist_ok=True)
    try:
        out = texpatch.texconv_raw(src, args, out_dir)
    except Exception as e:
        raise PlateImageError(f"Could not read the plate image (is it a valid PNG/JPG?). Details: {e}")
    tga = os.path.join(out, os.path.splitext(os.path.basename(src))[0] + ".tga")
    if not os.path.isfile(tga):
        raise PlateImageError("Could not convert the plate image.")
    b = open(tga, "rb").read()
    idlen, itype = b[0], b[2]
    w, h, bpp, desc = struct.unpack_from("<HHBB", b, 12)
    if itype == 2 and bpp == 32:
        raw = b[18 + idlen:18 + idlen + w * h * 4]
        if not desc & 0x20:                                  # bottom-left origin -> flip rows
            raw = b"".join(raw[y * w * 4:(y + 1) * w * 4] for y in range(h - 1, -1, -1))
        out = bytearray(raw)                                 # BGRA -> RGBA
        out[0::4], out[2::4] = raw[2::4], raw[0::4]
        return bytes(out), w, h
    w, h, rows = imgio.read_tga(tga)                         # rare: RLE / 24-bit
    return imgio.rows_to_bytes(rows), w, h


def _write_tga_rgba(path, w, h, rgba):
    out = bytearray(rgba)                                    # RGBA -> BGRA
    out[0::4], out[2::4] = rgba[2::4], rgba[0::4]
    hdr = struct.pack("<BBBHHBHHHHBB", 0, 0, 2, 0, 0, 0, 0, 0, w, h, 32, 0x28)
    with open(path, "wb") as f:
        f.write(hdr); f.write(out)


def bike_art(src, rect_w, rect_h, rotate_cw, mirrored, mode="fill"):
    """Build the art for one plate rect, in TEXTURE orientation (rect_w x rect_h). src = (bytes, w, h)."""
    buf, sw, sh = src
    if rotate_cw in (90, 270):
        uw, uh = rect_h, rect_w
    else:
        uw, uh = rect_w, rect_h
    if mode == "fill":
        rows = imgio.resample(buf, sw, sh, uw, uh)
    else:
        k = min(uw / sw, uh / sh)
        pw, ph = max(1, round(sw * k)), max(1, round(sh * k))
        art = imgio.resample(buf, sw, sh, pw, ph)
        bg = BG + (255,)
        rows = [[bg] * uw for _ in range(uh)]
        ox, oy = (uw - pw) // 2, (uh - ph) // 2
        for y in range(ph):
            rows[oy + y][ox:ox + pw] = art[y]
    if mirrored:
        rows = [list(reversed(r)) for r in rows]
    w, h, rows = imgio.rotate_cw(uw, uh, rows, rotate_cw)
    return w, h, rows
