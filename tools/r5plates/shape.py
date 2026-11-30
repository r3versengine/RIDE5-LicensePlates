"""Plate shape guidance: recommended image size, image-vs-plate aspect check, template image, friendly bike names."""
import os
import re
import statistics

from . import sheet

LONG_SIDE = 1024          # recommended size: long side in px


def rect_aspect(plate):
    """Upright width/height of a plate rect (texture px; textures are square, so UV ratio = px ratio)."""
    u0, v0, u1, v1 = plate["uv"]
    w, h = u1 - u0, v1 - v0
    if plate.get("rotate_cw") in (90, 270):
        w, h = h, w
    return w / h if h else 1.0


def recommended_size(table):
    """(W, H, median aspect) from the median aspect of the covered (verified) bikes' plate rects."""
    a = [rect_aspect(b["plate"]) for b in table["bikes"].values() if b.get("verified") and b.get("plate")]
    med = statistics.median(a) if a else 1.0
    if med >= 1:
        w, h = LONG_SIDE, round(LONG_SIDE / med / 8) * 8
    else:
        w, h = round(LONG_SIDE * med / 8) * 8, LONG_SIDE
    return w, h, med


SMALL_SIDE = 400          # below this short side: blur warning
GOOD_SIDE = 600           # suggested minimum
SHAPE_OK, SHAPE_WARN = 0.15, 0.40


def check_image(img_w, img_h, best_w, best_h, mode="fill", trimmed=False):
    """Hint under the plate image. Returns (level, text): level 'ok' (green), 'info' (grey), 'warn' (orange).
    img_w/img_h = visible size (transparent border already removed). At most 2 lines; never suggests upscaling."""
    size = f"{img_w} x {img_h}"          # visible size; trimming is logged, not shown (keeps the hint to 2 lines)
    best = f"{best_w} x {best_h}"
    r = (img_w / img_h) / (best_w / best_h)
    off = max(r, 1 / r) - 1
    kind = "wide" if r > 1 else "tall"
    effect = ("the plate will look stretched" if mode == "fill"
              else "dark bars will be added " + ("above and below" if kind == "wide" else "on the sides"))
    if min(img_w, img_h) < SMALL_SIDE:
        line1 = (f"⚠ Your image is small ({size}): text may look blurry in-game. "
                 f"Use at least {GOOD_SIDE} px (best {best}).")
        if off > SHAPE_OK:
            return "warn", line1 + f"\nIt is also too {kind}. Start from the Template ({best}), or use a bigger/squarer image."
        return "warn", line1 + f"\nStart from the Template ({best}), or use a bigger image."
    if off <= SHAPE_OK:
        return "ok", f"Best size: {best} px. Your image: {size} ✔"
    if off <= SHAPE_WARN:
        return "info", (f"Your image ({size}) is a bit {kind}: "
                        + ("it will be stretched a little (fine for most plates)." if mode == "fill"
                           else "thin dark bars will be added (fine for most plates)."))
    return "warn", (f"⚠ Your image is too {kind} ({size}): {effect}."
                    f"\nCrop it to a square (best {best}), or start from the Template.")


def make_template(path, w, h):
    """White template at exactly w x h with a red dashed safe zone (6% inset) and a centre mark."""
    cv = sheet.Canvas(w, h, bg=(255, 255, 255))
    m = max(8, round(min(w, h) * 0.06))
    red = (230, 40, 40)
    for x in range(m, w - m, 24):
        n = min(12, w - m - x)
        cv.fill(x, m, n, 3, red); cv.fill(x, h - m - 3, n, 3, red)
    for y in range(m, h - m, 24):
        n = min(12, h - m - y)
        cv.fill(m, y, 3, n, red); cv.fill(w - m - 3, y, 3, n, red)
    cv.fill(w // 2 - 20, h // 2, 40, 1, (200, 200, 200)); cv.fill(w // 2, h // 2 - 20, 1, 40, (200, 200, 200))
    note = f"PLATE TEMPLATE {w}X{h} - BIG BOLD TEXT INSIDE THE RED DASHED LINE - PAINT OVER EVERYTHING"
    cv.text(m, max(2, m // 2 - 3), note[: max(10, (w - m) // sheet.ADV)], (150, 150, 150))
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    cv.save(path)
    return path


# ------------------------------------------------------------------------------------------------ friendly names
_JOIN = [(r"\bGSX R\b", "GSX-R"), (r"\bGSX S\b", "GSX-S"), (r"\bYZF R", "YZF-R"), (r"\bZX (\d)", r"ZX-\1"),
         (r"\bMT(\d\d)\b", r"MT-\1"), (r"\bCBR (\d)", r"CBR\1")]
_OVERRIDE = {
    "Aprilia_RSV4-X-trenta-2022": "Aprilia RSV4 X-Trenta (2022)",
    "Honda_CBR-1000-RR-R-Fireblade-2020": "Honda CBR1000RR-R Fireblade (2020)",
    "Honda_RC-213-V-S-2015": "Honda RC213V-S (2015)",
    "KTM_RC-8C-2023": "KTM RC 8C (2023)",
    "Yamaha_FZR-750-R-OW-01-1989": "Yamaha FZR750R OW01 (1989)",
    "Suter_500-mmx-2017": "Suter MMX 500 (2017)",
    "Yamaha_FZ-1-N-2009": "Yamaha FZ1-N (2009)",
}


def friendly_name(key):
    """'Yamaha_MT09-2020' -> 'Yamaha MT-09 (2020)'."""
    if key in _OVERRIDE:
        return _OVERRIDE[key]
    brand, _, model = key.partition("_")
    m = re.match(r"^(.*)-(\d{4})$", model)
    model, year = (m.group(1), m.group(2)) if m else (model, "")
    model = model.replace("-", " ")
    for pat, rep in _JOIN:
        model = re.sub(pat, rep, model)
    name = f"{brand.replace('-', ' ')} {model}".strip()
    return f"{name} ({year})" if year else name
