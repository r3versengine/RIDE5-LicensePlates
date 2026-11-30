"""Pure-Python contact sheet (no PowerShell / Pillow): tiles + labels drawn with a built-in 5x7 bitmap font."""
import struct
import zlib

_F = {
    "0": "0E 11 13 15 19 11 0E", "1": "04 0C 04 04 04 04 0E", "2": "0E 11 01 02 04 08 1F", "3": "1F 02 04 02 01 11 0E",
    "4": "02 06 0A 12 1F 02 02", "5": "1F 10 1E 01 01 11 0E", "6": "06 08 10 1E 11 11 0E", "7": "1F 01 02 04 08 08 08",
    "8": "0E 11 11 0E 11 11 0E", "9": "0E 11 11 0F 01 02 0C", "A": "0E 11 11 11 1F 11 11", "B": "1E 11 11 1E 11 11 1E",
    "C": "0E 11 10 10 10 11 0E", "D": "1C 12 11 11 11 12 1C", "E": "1F 10 10 1E 10 10 1F", "F": "1F 10 10 1E 10 10 10",
    "G": "0E 11 10 17 11 11 0F", "H": "11 11 11 1F 11 11 11", "I": "0E 04 04 04 04 04 0E", "J": "07 02 02 02 02 12 0C",
    "K": "11 12 14 18 14 12 11", "L": "10 10 10 10 10 10 1F", "M": "11 1B 15 15 11 11 11", "N": "11 11 19 15 13 11 11",
    "O": "0E 11 11 11 11 11 0E", "P": "1E 11 11 1E 10 10 10", "Q": "0E 11 11 11 15 12 0D", "R": "1E 11 11 1E 14 12 11",
    "S": "0F 10 10 0E 01 01 1E", "T": "1F 04 04 04 04 04 04", "U": "11 11 11 11 11 11 0E", "V": "11 11 11 11 11 0A 04",
    "W": "11 11 11 15 15 15 0A", "X": "11 11 0A 04 0A 11 11", "Y": "11 11 11 0A 04 04 04", "Z": "1F 01 02 04 08 10 1F",
    "-": "00 00 00 1F 00 00 00", "_": "00 00 00 00 00 00 1F", ".": "00 00 00 00 00 0C 0C", "/": "01 01 02 04 08 10 10",
    "(": "02 04 08 08 08 04 02", ")": "08 04 02 02 02 04 08", ":": "00 0C 0C 00 0C 0C 00", " ": "00 00 00 00 00 00 00",
}
FONT = {k: [int(x, 16) for x in v.split()] for k, v in _F.items()}
ADV, LINE = 6, 9


def wrap(text, width_px):
    n = max(1, width_px // ADV)
    return [text[i:i + n] for i in range(0, len(text), n)]


class Canvas:
    def __init__(self, w, h, bg=(70, 70, 76)):
        self.w, self.h = w, h
        self.buf = bytearray(bytes(bg) + b"\xff") * (w * h)

    def blit(self, x, y, w, h, rows):
        for j in range(h):
            yy = y + j
            if 0 <= yy < self.h:
                r = rows[j]
                for i in range(w):
                    xx = x + i
                    if 0 <= xx < self.w and r[i] is not None:
                        o = (yy * self.w + xx) * 4
                        self.buf[o:o + 4] = bytes(r[i][:3]) + b"\xff"

    def fill(self, x, y, w, h, c):
        for j in range(max(0, y), min(self.h, y + h)):
            o = (j * self.w + max(0, x)) * 4
            n = max(0, min(self.w, x + w) - max(0, x))
            self.buf[o:o + n * 4] = (bytes(c) + b"\xff") * n

    def text(self, x, y, s, c=(255, 255, 255)):
        px = bytes(c) + b"\xff"
        for ch in s.upper():
            g = FONT.get(ch, FONT["."])          # unknown characters print as "."
            for j, bits in enumerate(g):
                for i in range(5):
                    if bits & (16 >> i):
                        xx, yy = x + i, y + j
                        if 0 <= xx < self.w and 0 <= yy < self.h:
                            o = (yy * self.w + xx) * 4
                            self.buf[o:o + 4] = px
            x += ADV

    def png(self):
        raw = b"".join(b"\x00" + bytes(self.buf[y * self.w * 4:(y + 1) * self.w * 4]) for y in range(self.h))
        def chunk(t, d):
            return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
        return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", self.w, self.h, 8, 6, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))

    def save(self, path):
        open(path, "wb").write(self.png())


def contact_sheet(items, out_png, cols=18, tile=128, label_lines=3):
    """items: list of (tile_or_None, label, flag) where tile = (w, h, rows). Missing tile = dark red box."""
    cols = max(1, min(cols, len(items)))
    cw, ch = tile + 8, tile + 6 + LINE * label_lines + (LINE if any(f for _, _, f in items) else 0)
    nrows = max(1, -(-len(items) // cols))
    cv = Canvas(cols * cw, nrows * ch)
    for k, (t, label, flag) in enumerate(items):
        x = (k % cols) * cw + 4; y = (k // cols) * ch + 4
        if t:
            w, h, rows = t
            cv.blit(x + (tile - w) // 2, y + (tile - h) // 2, w, h, rows)
        else:
            cv.fill(x, y, tile, tile, (140, 0, 0))
        for i, line in enumerate(wrap(label, tile)[:label_lines]):
            cv.text(x, y + tile + 3 + i * LINE, line)
        if flag:
            cv.text(x, y + tile + 3 + label_lines * LINE, flag[: tile // ADV], (255, 165, 0))
    cv.save(out_png)
    return out_png
