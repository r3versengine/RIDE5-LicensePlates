# Building RIDE5-LicensePlates-1.2.0.zip from source

Tested on Windows 11 x64. Everything below runs in **Windows PowerShell 5.1** from the repository root.

## 1. Python

- **Python 3.13** (x64) with tkinter. The 1.2.0 release was built with **Python 3.13.14** (`MSC v.1944 64 bit (AMD64)`).
  Install it from https://www.python.org/downloads/windows/ (tick "tcl/tk and IDLE").

```powershell
py -3.13 -m venv .venv          # or: python -m venv .venv   (if "python" is your 3.13 x64)
.\.venv\Scripts\python.exe -m pip install -r tools\packaging\requirements-build.txt
```

Package versions used for the release (`pip freeze`, pinned in `tools/packaging/requirements-build.txt`):

```
altgraph==0.17.5
packaging==26.4
pefile==2024.8.26
pyinstaller==6.22.3
pyinstaller-hooks-contrib==2026.10
pywin32-ctypes==0.2.3
setuptools==84.2.1
```

The tool itself uses only the Python standard library (no Pillow, no numpy).

## 2. Third-party tools (download from the official releases)

Put them in `third_party\` (git-ignored):

| Component | Official download | Put here |
|---|---|---|
| repak **0.2.3** (MIT) | https://github.com/trumank/repak/releases/tag/v0.2.3 → `repak_cli-x86_64-pc-windows-msvc.zip` | `third_party\repak.exe` |
| UE4-DDS-Tools **0.6.1** (MIT), includes `texconv.dll` (Texconv-Custom-DLL / DirectXTex, MIT) | https://github.com/matyalatte/UE4-DDS-Tools/releases/tag/v0.6.1 → `UE4-DDS-Tools-v0.6.1-Batch.zip` | `third_party\UE4-DDS-Tools\` (the folder that contains `src\`) |

SHA-256 of the files used for the 1.2.0 release (identical to the official release files):

```
repak_cli-x86_64-pc-windows-msvc.zip   6720d602144d75df477a99d5bedb6ea780997546afc335901d4937cafeaa73fa  (= published .sha256)
repak.exe                              fcd538e5994b9bb833622d425ae346f4e0692f02d4b0025114a559f9b6286022
UE4-DDS-Tools-v0.6.1-Batch.zip         b33dc9ba2697eca16a6ccab4bea82648a43027e4a5b671cd4bfbb6f74c12043e
src\directx\texconv.dll                2c03bd77867c53b55f37363124148dd4037824ff7280c493fd399687012a8c63
```

```powershell
New-Item -ItemType Directory -Force third_party | Out-Null
Expand-Archive repak_cli-x86_64-pc-windows-msvc.zip -DestinationPath third_party\repak_tmp
Copy-Item (Get-ChildItem third_party\repak_tmp -Recurse -Filter repak.exe).FullName third_party\repak.exe
Expand-Archive UE4-DDS-Tools-v0.6.1-Batch.zip -DestinationPath third_party\UE4-DDS-Tools
Get-FileHash third_party\repak.exe, third_party\UE4-DDS-Tools\src\directx\texconv.dll
```

Only `src\` (Python code + `texconv.dll`) of UE4-DDS-Tools is used; its bundled `python\` folder is not.

## 3. Build

```powershell
powershell -ExecutionPolicy Bypass -File tools\packaging\build_dist.ps1 -Version 1.2.0
```

Output: `dist\RIDE5-LicensePlates\` (one-folder app, 961 files) and `dist\RIDE5-LicensePlates-1.2.0.zip`.
Other locations can be passed with `-Python`, `-DdsTools`, `-Repak`.

What the script does: PyInstaller one-folder, windowed, **no UPX**; the UE4-DDS-Tools `src` modules and `texconv.dll` are
bundled; internet-capable standard-library modules are excluded; `repak.exe`, `licenses\`, `CREDITS.txt`, the
README, the coverage list and the 1024 x 1024 plate template (made by `tools/packaging/make_extras.py`) are added.

## 4. Verify (optional)

```powershell
# needs an installed RIDE 5; writes only to test_out\, never to the game's ~mods
powershell -ExecutionPolicy Bypass -File tools\packaging\test_package.ps1 -Game "D:\Games\RIDE 5"
# network check: lists any TCP/UDP endpoint of the exe, its workers and repak during a build
powershell -ExecutionPolicy Bypass -File tools\packaging\net_monitor.ps1 -Exe dist\RIDE5-LicensePlates\RIDE5-LicensePlates.exe `
  -ArgList 'build','--game','"D:\Games\RIDE 5"','--plate','"test_out\plates\ma12345.png"','--out','"test_out\net"'
```

## Released file

`RIDE5-LicensePlates-1.2.0.zip` (as uploaded): SHA-256
`92781D99AB42763899A52C529A2236D24DC37CE5525920E160FE5CE39C54F0C4`

PyInstaller builds are **not byte-reproducible** (timestamps and build paths end up in the exe and the archives), so a
rebuild will have a different hash. A rebuild from this repository with the steps above was checked against the released
zip: same 961 files; `RIDE5-LicensePlates.exe` and `_internal\base_library.zip` differ (same sizes, build timestamps),
and `README.txt` / `CREDITS.txt` differ by one sentence that was removed from the source after the 1.2.0 upload.
All other files are byte-identical.
