# RIDE 5 License Plates

A small Windows tool that puts **your own license plate image** on the road bikes of **RIDE 5** (PC).
For offline/single-player use.

- Pick your plate image (PNG/JPG, best 1024 x 1024), see a live preview on 3 real bikes, click **Build & Install**.
- The tool writes **one** mod file into the game's `~mods` folder:
  `ride5\Content\Paks\~mods\pakchunk99-WindowsNoEditor-LicensePlates_9_P.pak`.
  **Remove plates** (or deleting that file) restores the original plates.
- 133 road bikes are covered (all their road liveries). See `coverage_list.txt` in the release.

## What it does (and does not do)

- It reads the game's own `.pak` files **read-only**, takes each covered bike's livery texture, repaints **only the 4x4
  texture blocks inside the plate area** (all mip levels, same texture format), and packs the results into one new pak.
  Every byte outside the plate area stays identical to the game's file.
- It **never modifies game files**, builds in a temporary folder, verifies the pak before installing it, refuses to run
  while the game is running, and writes a log plus a contact sheet of every painted plate (`logs\`).
- It makes **no internet connections** and has **no auto-update**. Internet-capable Python modules (ssl, http,
  urllib.request, ...) are excluded from the build (see `tools/packaging/build_dist.ps1`); `tools/packaging/net_monitor.ps1`
  checks a running build for network endpoints.
- The release contains **no game files**. `tools/r5plates/data/plate_table.json` only holds asset paths inside the game's
  paks and numbers (UV rectangle, rotation) for each bike's plate area, found by analysing the game's road-kit meshes.
  The research scripts used to create that table are not part of this repository.

Unofficial fan tool. Not affiliated with or endorsed by Milestone S.r.l. RIDE 5 is a trademark of its owners.

## Repository layout

| Path | What |
|---|---|
| `tools/r5plates/` | the tool (engine, GUI, CLI), pure Python 3.13 standard library |
| `tools/r5plates/data/plate_table.json` | plate area per bike (paths + numbers only) |
| `tools/r5plates_cli.py` | run from source: `python -I tools/r5plates_cli.py` (GUI) or `... build --game "<RIDE 5>" --plate plate.png` |
| `tools/packaging/` | PyInstaller build (`build_dist.ps1`), README/template/coverage generator (`make_extras.py`), zip, tests |
| `tools/make_test_plates.ps1` | test images for `tools/packaging/test_package.ps1` |
| `licenses/`, `CREDITS.txt` | third-party licences and credits (shipped inside the release zip) |

Build instructions: [BUILD.md](BUILD.md).

## Licence

MIT (see `LICENSE`). Bundled third-party components keep their own licences (see `CREDITS.txt` and `licenses/`).
