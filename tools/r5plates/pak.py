"""Read-only UE4 .pak reader (V3–V11, unencrypted, Zlib/none). Lists entries and reads files straight from the pak.

Index layouts:
- V10+ : MountPoint, NumEntries, PathHashSeed, [PathHashIndex], [FullDirectoryIndex], EncodedPakEntries, Files[] (non-encodable)
- < V10: MountPoint, Count, then Count x (FString name, FPakEntry)
Data of an entry is located at entry.Offset + serialized FPakEntry header; compressed blocks are relative to entry.Offset from V5 on.
"""
import os
import struct
import zlib

MAGIC = 0x5A6F12E1


def _fstring(b, o):
    n = struct.unpack_from("<i", b, o)[0]; o += 4
    if n == 0:
        return "", o
    if n > 0:
        return b[o:o + n - 1].decode("latin1"), o + n
    return b[o:o - n * 2 - 2].decode("utf-16-le"), o - n * 2


class PakEntry:
    __slots__ = ("offset", "size", "usize", "method", "blocks", "block_size", "encrypted")

    def header_size(self, version):
        s = 8 + 8 + 8 + 4 + 20          # offset, size, usize, method (int32, also for < V8), hash
        if self.method:
            s += 4 + 16 * len(self.blocks)
        s += 1 + 4                      # flags/encrypted, block size
        return s


class PakFile:
    def __init__(self, path):
        self.path = path
        self.name = os.path.basename(path)
        with open(path, "rb") as f:
            f.seek(0, 2); fsize = f.tell()
            tail_len = min(fsize, 512)
            f.seek(fsize - tail_len); tail = f.read(tail_len)
            self._read_footer(tail, fsize)
            f.seek(self.index_offset); idx = f.read(self.index_size)
            self.files = {}            # full path (no leading ../../../) -> PakEntry
            if self.version >= 10:
                self._read_index_v10(f, idx)
            else:
                self._read_index_legacy(idx)

    # footer -------------------------------------------------------------------
    def _read_footer(self, tail, fsize):
        # (footer size, has guid, number of compression method names)
        for size, guid, nmeth in ((221, True, 5), (189, True, 4), (61, True, 0), (45, False, 0)):
            if size > len(tail):
                continue
            o = len(tail) - size + (16 if guid else 0)
            enc_idx = tail[o]; magic, ver, ioff, isz = struct.unpack_from("<IiQQ", tail, o + 1)
            if magic == MAGIC:
                self.version, self.index_offset, self.index_size = ver, ioff, isz
                self.encrypted_index = bool(enc_idx)
                mo = o + 1 + 4 + 4 + 8 + 8 + 20
                self.methods = [tail[mo + i * 32:mo + (i + 1) * 32].split(b"\0")[0].decode("latin1") for i in range(nmeth)]
                if self.encrypted_index:
                    raise ValueError(f"{self.name}: encrypted index is not supported")
                return
        raise ValueError(f"{self.name}: not a UE4 pak (no footer magic)")

    # entries ------------------------------------------------------------------
    def _read_entry(self, b, o):
        e = PakEntry()
        e.offset, e.size, e.usize = struct.unpack_from("<qqq", b, o); o += 24
        if self.version >= 8:
            e.method = struct.unpack_from("<I", b, o)[0]; o += 4     # index into self.methods (+1)
        else:
            e.method = struct.unpack_from("<i", b, o)[0]; o += 4     # 0 none, 1 zlib (legacy flags)
        o += 20
        e.blocks = []
        if e.method:
            n = struct.unpack_from("<i", b, o)[0]; o += 4
            for i in range(n):
                e.blocks.append(struct.unpack_from("<qq", b, o)); o += 16
        e.encrypted = bool(b[o]); o += 1
        e.block_size = struct.unpack_from("<I", b, o)[0]; o += 4
        return e, o

    def _decode_entry(self, b, o):
        v = struct.unpack_from("<I", b, o)[0]; o += 4
        e = PakEntry()
        if (v & 0x3F) == 0x3F:
            e.block_size = struct.unpack_from("<I", b, o)[0]; o += 4
        else:
            e.block_size = (v & 0x3F) << 11
        e.method = (v >> 23) & 0x3F
        if v & (1 << 31):
            e.offset = struct.unpack_from("<I", b, o)[0]; o += 4
        else:
            e.offset = struct.unpack_from("<q", b, o)[0]; o += 8
        if v & (1 << 30):
            e.usize = struct.unpack_from("<I", b, o)[0]; o += 4
        else:
            e.usize = struct.unpack_from("<q", b, o)[0]; o += 8
        if e.method:
            if v & (1 << 29):
                e.size = struct.unpack_from("<I", b, o)[0]; o += 4
            else:
                e.size = struct.unpack_from("<q", b, o)[0]; o += 8
        else:
            e.size = e.usize
        e.encrypted = bool(v & (1 << 22))
        nblocks = (v >> 6) & 0xFFFF
        e.blocks = []
        if nblocks:
            if nblocks == 1:
                e.block_size = e.usize
            base = 0  # relative offsets (V5+)
            e.blocks = [(0, 0)] * nblocks
            start = base + e.header_size(self.version)
            if nblocks == 1 and not e.encrypted:
                e.blocks = [(start, start + e.size)]
            else:
                bl = []
                for i in range(nblocks):
                    sz = struct.unpack_from("<I", b, o)[0]; o += 4
                    bl.append((start, start + sz))
                    start += (sz + 15) & ~15 if e.encrypted else sz
                e.blocks = bl
        return e

    def _read_index_v10(self, f, idx):
        o = 0
        self.mount, o = _fstring(idx, o)
        count, = struct.unpack_from("<i", idx, o); o += 4
        o += 8                                            # path hash seed
        has_phi, = struct.unpack_from("<i", idx, o); o += 4
        if has_phi:
            o += 8 + 8 + 20
        has_fdi, = struct.unpack_from("<i", idx, o); o += 4
        if not has_fdi:
            raise ValueError(f"{self.name}: no full directory index (path-hash-only paks not supported)")
        fdi_off, fdi_size = struct.unpack_from("<qq", idx, o); o += 16 + 20
        enc_size, = struct.unpack_from("<i", idx, o); o += 4
        enc = idx[o:o + enc_size]; o += enc_size
        nfiles, = struct.unpack_from("<i", idx, o); o += 4
        plain = []
        for _ in range(nfiles):
            e, o = self._read_entry(idx, o); plain.append(e)
        f.seek(fdi_off); d = f.read(fdi_size)
        p = 0
        ndirs, = struct.unpack_from("<i", d, p); p += 4
        prefix = self._mount_prefix()
        for _ in range(ndirs):
            dname, p = _fstring(d, p)
            nf, = struct.unpack_from("<i", d, p); p += 4
            dname = "" if dname == "/" else dname
            for _ in range(nf):
                fname, p = _fstring(d, p)
                loc, = struct.unpack_from("<i", d, p); p += 4
                e = self._decode_entry(enc, loc) if loc >= 0 else plain[-loc - 1]
                self.files[prefix + dname + fname] = e

    def _read_index_legacy(self, idx):
        o = 0
        self.mount, o = _fstring(idx, o)
        count, = struct.unpack_from("<i", idx, o); o += 4
        prefix = self._mount_prefix()
        for _ in range(count):
            name, o = _fstring(idx, o)
            e, o = self._read_entry(idx, o)
            self.files[prefix + name] = e

    def _mount_prefix(self):
        m = self.mount.replace("\\", "/")
        while m.startswith("../"):
            m = m[3:]
        return m.lstrip("/")

    # reading ------------------------------------------------------------------
    def method_name(self, e):
        return method_name(self.version, self.methods, e)

    def read(self, path, fh=None):
        return read_entry(self.path, self.version, self.methods, self.files[path], fh, label=path)

    def ref(self, path):
        """Small picklable reference to read one entry later (e.g. in a worker process) without the index."""
        return (self.path, self.version, self.methods, self.files[path])


def method_name(version, methods, e):
    if not e.method:
        return "None"
    if version >= 8:
        return methods[e.method - 1] if e.method - 1 < len(methods) else f"#{e.method}"
    return "Zlib" if e.method & 1 else f"flags{e.method}"


def read_entry(pak_path, version, methods, e, fh=None, label=""):
    if e.encrypted:
        raise ValueError(f"{label}: encrypted entry")
    own = fh is None
    f = fh or open(pak_path, "rb")
    try:
        hdr = e.header_size(version)
        if not e.method:
            f.seek(e.offset + hdr); return f.read(e.size)
        m = method_name(version, methods, e)
        if m.lower() != "zlib":
            raise ValueError(f"{label}: compression {m} not supported")
        rel = version >= 5
        out = bytearray()
        for s_, t in e.blocks:
            f.seek((e.offset + s_) if rel else s_)
            out += zlib.decompress(f.read(t - s_))
        if len(out) != e.usize:
            raise ValueError(f"{label}: size mismatch {len(out)} != {e.usize}")
        return bytes(out)
    finally:
        if own:
            f.close()


def read_ref(ref, fh=None):
    return read_entry(*ref, fh=fh)
