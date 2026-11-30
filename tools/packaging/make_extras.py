"""Write the user-facing extras into the dist folder: plate_template.png, coverage_list.txt, README.txt.
Usage: python -I tools/packaging/make_extras.py <dist folder> <version>"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from r5plates import build as engine, shape  # noqa: E402

dist, version = sys.argv[1], sys.argv[2]
table = engine.load_table()
cov = engine.covered_bikes(table)

# ---- template at exactly the recommended size (median plate aspect of the covered bikes), safe zone = 6% inset
BW, BH, med = shape.recommended_size(table)
for old in os.listdir(dist):
    if old.startswith("plate_template") and old.endswith(".png"):
        os.remove(os.path.join(dist, old))
shape.make_template(os.path.join(dist, f"plate_template_{BW}x{BH}.png"), BW, BH)

# ---- coverage list
fn = shape.friendly_name
lines = [f"RIDE 5 License Plates {version} - bikes covered: {len(cov)} (all their road liveries)", ""]
lines += sorted(fn(n) for n in cov)
rest = sorted(n for n in table["bikes"] if n not in cov)
lines += ["", f"Not covered yet ({len(rest)} road bikes - plate area not reliably found, or game files missing):", ""]
lines += sorted(fn(n) for n in rest)
open(os.path.join(dist, "coverage_list.txt"), "w", encoding="utf-8").write("\n".join(lines) + "\n")

# ---- README
readme = f"""RIDE 5 License Plates {version}
================================

Put your own license plate on {len(cov)} road bikes of RIDE 5 (PC).
For offline/single-player use. The tool makes no internet connections and has no auto-update.
The tool never changes the game's own files: it creates ONE extra file in
   <RIDE 5>\\ride5\\Content\\Paks\\~mods\\pakchunk99-WindowsNoEditor-LicensePlates_9_P.pak
Deleting that file (or clicking "Remove plates") restores the original plates.

HOW TO USE
1. Unzip this folder anywhere (for example on your Desktop). Keep all files together.
2. Run RIDE5-LicensePlates.exe.
3. RIDE 5 folder: normally found automatically (green tick). Otherwise click Browse and pick the
   folder that contains ride5.exe.
4. Plate image: click Browse and choose your image (PNG or JPG). Best size: {BW} x {BH} px.
   The line under it tells you if your image has the right shape. The preview shows it on 3 real bikes.
   Mode "Fill" (default) covers the whole plate area. "Fit" keeps your image's shape and adds dark bars.
5. Close the game, click "Build & Install" and wait 2-5 minutes. When it says "Done", start RIDE 5.

YOUR PLATE IMAGE
- Best size: {BW} x {BH} px. The plate area has this shape on almost every bike, so an image of
  this size fills it exactly. A wider or taller image looks stretched (Fill) or gets dark bars (Fit).
- Click "Template" in the tool (or use plate_template_{BW}x{BH}.png): paint over it and keep text
  inside the red dashed line.
- Use LARGE, BOLD text with strong contrast (e.g. black on white or yellow). The plate is small on
  screen: thin or small text gets blurry in-game, especially from a distance.
- Fully transparent margins around your plate are removed automatically. Other transparent
  parts (e.g. rounded corners) become dark grey.
- Images smaller than about 600 px look blurry in-game: start from the template instead of enlarging them.

GOOD TO KNOW
- For offline/single-player use. Play OFFLINE with mods: online play with modified files may be risky.
- Other mods: if another mod changes the same bike's livery, the tool paints the plate onto THAT
  mod's version (see the log). Install other livery mods first, then build the plates.
- After a game update, rebuild. If the game version changed, the tool warns you.
- Logs and a picture of every painted plate (contact-sheet-*.png) are in the "logs" folder.
- Windows may warn about an unknown app (SmartScreen): click "More info" -> "Run anyway".
- Command line (advanced):  RIDE5-LicensePlates.exe build --game "D:\\Games\\RIDE 5" --plate myplate.png --mode fill
                            RIDE5-LicensePlates.exe remove --game "D:\\Games\\RIDE 5"

UNINSTALL
Click "Remove plates" (or delete the pak file above), then delete this folder.

CREDITS / LICENSES
Uses repak (MIT), texconv / DirectXTex (MIT), Texconv-Custom-DLL (MIT), UE4-DDS-Tools (MIT),
Python, Tcl/Tk, zlib and PyInstaller. Full list: CREDITS.txt; licence texts: "licenses" folder.
This package contains no game files. RIDE 5 is a trademark of its owners. Unofficial fan tool,
not affiliated with or endorsed by Milestone.
"""
open(os.path.join(dist, "README.txt"), "w", encoding="utf-8").write(readme.replace("\n", "\r\n"))
print(f"extras written: template, coverage ({len(cov)} + {len(rest)}), README")
