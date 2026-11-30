# Build the standalone one-folder app: dist\RIDE5-LicensePlates\ (+ zip). See BUILD.md.
# No-network build: internet-capable stdlib modules (ssl/OpenSSL, http, urllib.request, ftplib, smtplib, xmlrpc, webbrowser)
# are excluded. _socket stays (multiprocessing worker IPC, local pipes only). _decimal (falls back to _pydecimal) and lzma
# are excluded too (unused; keeps the bundled licences to what is documented in CREDITS.txt).
# Defaults (relative to the repo root): .venv\ with PyInstaller, third_party\UE4-DDS-Tools\ (src + texconv.dll), third_party\repak.exe
param(
  [string]$Version = "1.2.0",
  [string]$Python,
  [string]$DdsTools,
  [string]$Repak,
  [switch]$NoZip
)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path "$PSScriptRoot\..\..").Path
if (-not $Python)   { $Python   = Join-Path $root '.venv\Scripts\python.exe' }
if (-not $DdsTools) { $DdsTools = Join-Path $root 'third_party\UE4-DDS-Tools' }
if (-not $Repak)    { $Repak    = Join-Path $root 'third_party\repak.exe' }
foreach ($p in @($Python, (Join-Path $DdsTools 'src\directx\texconv.dll'), $Repak)) {
  if (-not (Test-Path $p)) { throw "Missing: $p (see BUILD.md)" }
}
$py = $Python
$name = 'RIDE5-LicensePlates'
$dist = Join-Path $root "dist\$name"
Set-Location $root
if (Test-Path $dist) { Remove-Item -Recurse -Force $dist }
$src = Join-Path $DdsTools 'src'
$ErrorActionPreference = 'Continue'   # PyInstaller writes info/warnings to stderr
$env:PATH = ($env:PATH -split ';' | Where-Object { $_ -notmatch 'Performance Toolkit|upx' }) -join ';'   # keep stray DLLs/UPX out
& $py -m PyInstaller --noconfirm --clean --onedir --windowed --noupx --name $name `
  --distpath (Join-Path $root 'dist') --workpath (Join-Path $root 'build') --specpath (Join-Path $root 'build') `
  --paths (Join-Path $root 'tools') --paths $src `
  --collect-submodules unreal --collect-submodules directx --hidden-import util `
  --add-binary "$(Join-Path $src 'directx\texconv.dll');directx" `
  --add-data "$(Join-Path $root 'tools\r5plates\data');r5plates\data" `
  --exclude-module r5plates.plate --exclude-module r5plates.psk `
  --exclude-module ssl --exclude-module _ssl --exclude-module _hashlib --exclude-module urllib.request `
  --exclude-module http --exclude-module ftplib --exclude-module smtplib --exclude-module xmlrpc --exclude-module webbrowser `
  --exclude-module _decimal --exclude-module _lzma --exclude-module lzma `
  (Join-Path $root 'tools\packaging\app_main.py') 2>&1 | Select-String -Pattern 'ERROR|WARNING: Hidden import|completed successfully'
$ErrorActionPreference = 'Stop'
if (-not (Test-Path "$dist\$name.exe")) { throw "PyInstaller failed" }
New-Item -ItemType Directory -Force "$dist\bin", "$dist\licenses" | Out-Null
Copy-Item $Repak "$dist\bin\repak.exe"
Copy-Item "$root\licenses\*" "$dist\licenses\"
Copy-Item "$root\CREDITS.txt" "$dist\CREDITS.txt"
$site = & $py -c "import PyInstaller, os; print(os.path.dirname(os.path.dirname(PyInstaller.__file__)))"
$pyiLic = Get-ChildItem $site -Recurse -Filter 'COPYING.txt' -ErrorAction SilentlyContinue | Where-Object { $_.FullName -match 'pyinstaller' } | Select-Object -First 1
if ($pyiLic) { Copy-Item $pyiLic.FullName "$dist\licenses\PyInstaller-COPYING.txt" } else { Write-Warning "PyInstaller COPYING.txt not found" }
& $py -I (Join-Path $root 'tools\packaging\make_extras.py') $dist $Version
$size = (Get-ChildItem $dist -Recurse -File | Measure-Object Length -Sum).Sum
"dist: $dist  ($([math]::Round($size / 1MB, 1)) MB, $((Get-ChildItem $dist -Recurse -File).Count) files)"
if (-not $NoZip) {
  $zip = Join-Path $root "dist\$name-$Version.zip"
  if (Test-Path $zip) { Remove-Item $zip }
  & $py -I (Join-Path $root 'tools\packaging\make_zip.py') $dist $zip
}
