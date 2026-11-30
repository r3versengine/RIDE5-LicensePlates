"""Block-level patching of a BC1 (DXT1) Texture2D asset: only the 4x4 blocks overlapping the plate rect change,
in every mip. Everything else (headers, other blocks, other mips' bytes) stays byte-identical.

Uses UE4-DDS-Tools (matyalatte, MIT) as a library for .uasset/.uexp/.ubulk I/O and texconv.dll for BC1 encoding.
Call `init_ddstools(path_to_UE4-DDS-Tools)` once.
"""
import os
import sys
import tempfile

from . import bc1, imgio

_ddst = {}


def init_ddstools(root=None):
    """root = UE4-DDS-Tools folder (dev). None = its modules are already importable (frozen build bundles them)."""
    if _ddst:
        return
    if root:
        src = os.path.join(root, "src")
        if src not in sys.path:
            sys.path.insert(0, src)
    from unreal.uasset import Uasset           # noqa: E402
    from directx.texconv import Texconv        # noqa: E402
    from directx.dxgi_format import DXGI_FORMAT  # noqa: E402
    _ddst.update(Uasset=Uasset, Texconv=Texconv, DXGI=DXGI_FORMAT, texconv=None)


def _texconv():
    if _ddst["texconv"] is None:
        _ddst["texconv"] = _ddst["Texconv"]()
    return _ddst["texconv"]


def texconv_raw(file, args, out_dir):
    """Run texconv.dll with raw CLI args (e.g. image -> TGA with resize). Returns the output folder."""
    return _texconv()._Texconv__texconv(file, list(args), out=out_dir, verbose=False)


def load_texture(path, version="4.27"):
    """Returns (uasset, texture). texture.mipmaps[i].data / .width / .height."""
    ua = _ddst["Uasset"](path, version=version)
    tex = ua.get_texture_list()[0]
    return ua, tex


def texture_info(path, version="4.27"):
    ua, tex = load_texture(path, version)
    m0 = tex.mipmaps[0]
    info = {"width": m0.width, "height": m0.height, "format": tex.pixel_format, "mips": len(tex.mipmaps)}
    ua.close_all_io() if hasattr(ua, "close_all_io") else None
    return info


BLOCK_BYTES = {"PF_DXT1": 8, "PF_DXT5": 16, "PF_BC7": 16, "PF_BC5": 16, "PF_BC4": 8}


def decode_region_any(tex, m, bx0, by0, bx1, by1, tmpdir):
    """Decode a block region of mip m for any BC format via texconv (region blocks -> tiny DDS -> TGA).
    Returns (w, h, rows)."""
    from directx.dds import DDSHeader  # noqa: E402
    mip = tex.mipmaps[m]
    bb = BLOCK_BYTES[tex.pixel_format]
    bpr = max(1, (mip.width + 3) // 4)
    blob = bytearray()
    for by in range(by0, by1):
        o = (by * bpr + bx0) * bb
        blob += mip.data[o:o + (bx1 - bx0) * bb]
    w, h = (bx1 - bx0) * 4, (by1 - by0) * 4
    hdr = DDSHeader()
    hdr.update(w, h, 1, 1, tex.dxgi_format, False, 1)
    dds = os.path.join(tmpdir, "region.dds")
    with open(dds, "wb") as f:
        hdr.write(f)
        f.write(blob)
    tga = _texconv().convert_dds_to(dds, out=tmpdir, fmt="tga", verbose=False)
    return imgio.read_tga(tga)


def _encode(regions, tmpdir, dxgi_format, block_bytes):
    """regions: list of (w, h, rows) with w,h multiples of 4. Encodes all in one texconv call (stacked atlas).
    Returns list of block byte arrays (row-major blocks per region)."""
    W = max(r[0] for r in regions); H = sum(r[1] for r in regions)
    W = (W + 3) // 4 * 4
    atlas = []
    for w, h, rows in regions:
        for r in rows:
            atlas.append(list(r) + [(0, 0, 0, 255)] * (W - w))
    tga = os.path.join(tmpdir, "atlas.tga")
    imgio.write_tga(tga, W, H, atlas)
    dds = _texconv().convert_to_dds(tga, dxgi_format, out=tmpdir, no_mip=True, verbose=False)
    blob = open(dds, "rb").read()
    # header: 4 magic + 124 header (+20 DX10 if 'DX10' fourcc)
    off = 128 + (20 if blob[84:88] == b"DX10" else 0)
    data = blob[off:]
    bpr = W // 4
    out, y = [], 0
    for w, h, _ in regions:
        blocks = bytearray()
        for by in range(h // 4):
            row0 = (y // 4 + by) * bpr * block_bytes
            blocks += data[row0:row0 + (w // 4) * block_bytes]
        out.append(bytes(blocks)); y += h
    return out


def patch_rect(tex, rect, art, max_mips=None):
    """Format-generic (DXT1/DXT5/BC7...): regions decoded and re-encoded with texconv in the texture's own format."""
    with tempfile.TemporaryDirectory() as td:
        return _patch_rect(tex, rect, art, max_mips, td)


def _patch_rect(tex, rect, art, max_mips, td):
    """Patch texture mips in place.
    rect = (x0, y0, x1, y1) in mip-0 pixels. art = (w, h, rows) already in texture orientation; resized to rect.
    Returns stats dict."""
    x0, y0, x1, y1 = rect
    art_rows = imgio.resize_nearest(art[0], art[1], art[2], x1 - x0, y1 - y0)
    plan, prev = [], None
    mips = tex.mipmaps if max_mips is None else tex.mipmaps[:max_mips]
    for m, mip in enumerate(mips):
        W, H = mip.width, mip.height
        s = 1 << m
        rx0, ry0 = x0 // s, y0 // s
        rx1, ry1 = min(W, -(-x1 // s)), min(H, -(-y1 // s))
        bx0, by0 = rx0 // 4, ry0 // 4
        bx1, by1 = min(bc1.blocks_per_row(W), -(-rx1 // 4)), min(bc1.blocks_per_row(H), -(-ry1 // 4))
        if tex.pixel_format == "PF_DXT1":
            # fast path (identical to texconv); blocks fully inside the rect are overwritten anyway -> not decoded
            full = lambda bx, by: bx * 4 >= rx0 and bx * 4 + 4 <= rx1 and by * 4 >= ry0 and by * 4 + 4 <= ry1
            w, h, rows = bc1.decode_region(mip.data, W, bx0, by0, bx1, by1, skip=full)
        else:
            w, h, rows = decode_region_any(tex, m, bx0, by0, bx1, by1, td)
            rows = [list(r) for r in rows]
        ox, oy = bx0 * 4, by0 * 4
        for y in range(ry0, ry1):
            for x in range(rx0, rx1):
                if m == 0:
                    rows[y - oy][x - ox] = art_rows[y - y0][x - x0]
                else:
                    pw, ph, prow, pox, poy = prev
                    acc = [0, 0, 0, 0]; n = 0
                    for yy in (2 * y, 2 * y + 1):
                        for xx in (2 * x, 2 * x + 1):
                            if 0 <= yy - poy < ph and 0 <= xx - pox < pw:
                                p = prow[yy - poy][xx - pox]
                                for k in range(4):
                                    acc[k] += p[k]
                                n += 1
                    if n:
                        rows[y - oy][x - ox] = tuple((v + n // 2) // n for v in acc)
        prev = (w, h, rows, ox, oy)
        plan.append((m, W, bx0, by0, bx1, by1, w, h, rows))
    # BC1 regions need >= 4x4; tiny mips (w,h < 4) are still stored as one 4x4 block
    bb = BLOCK_BYTES[tex.pixel_format]
    enc = _encode([(p[6], p[7], p[8]) for p in plan], td, tex.dxgi_format, bb)
    changed = 0
    for (m, W, bx0, by0, bx1, by1, w, h, rows), blocks in zip(plan, enc):
        data = bytearray(mips[m].data)
        bw = bx1 - bx0
        for by in range(by1 - by0):
            o = bc1.block_offset(W, bx0, by0 + by) // 8 * bb
            new = blocks[by * bw * bb:(by + 1) * bw * bb]
            changed += sum(1 for i in range(0, len(new), bb) if data[o + i:o + i + bb] != new[i:i + bb])
            data[o:o + bw * bb] = new
        mips[m].data = bytes(data)
    return {"mips_patched": len(plan), "blocks_changed": changed}


def save_texture(ua, out_path):
    ua.save(out_path)
