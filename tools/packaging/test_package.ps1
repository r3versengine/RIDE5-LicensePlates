# Test the packaged app from a FRESH copy of the zip. Output only to test_out\ (never the real ~mods).
# Example: .\tools\packaging\test_package.ps1 -Game "D:\Games\RIDE 5"
param(
  [Parameter(Mandatory)][string]$Game,
  [string]$Zip,
  [string]$Plates,
  [string]$GuiPlate,
  [switch]$SkipGui
)
$root = (Resolve-Path "$PSScriptRoot\..\..").Path
if (-not $Zip) { $Zip = (Get-ChildItem (Join-Path $root 'dist') -Filter 'RIDE5-LicensePlates-*.zip' | Sort-Object LastWriteTime | Select-Object -Last 1).FullName }
if (-not $Plates) { $Plates = Join-Path $root 'test_out\plates' }
if (-not (Test-Path (Join-Path $Plates 'ma12345.png'))) { & (Join-Path $root 'tools\make_test_plates.ps1') -Out $Plates | Out-Null }
if (-not $GuiPlate) { $GuiPlate = Join-Path $Plates 'plate.jpg' }
$t = Join-Path $root ('test_out\pkgtest-' + (Get-Date -Format 'HHmmss'))   # new folder each run = really fresh
$out = Join-Path $root 'test_out'; $tp = $Plates
$S = Join-Path ([IO.Path]::GetTempPath()) 'r5plates_test'; New-Item -ItemType Directory -Force $S | Out-Null
Expand-Archive (Resolve-Path $Zip) -DestinationPath $t
$exe = Join-Path $t 'RIDE5-LicensePlates\RIDE5-LicensePlates.exe'
# The exe is a GUI-subsystem app: PowerShell's `&` does not wait for it -> run via Start-Process -Wait, capture stdout.
function Invoke-App([string[]]$ArgList) {
  $o = [IO.Path]::GetTempFileName()
  $q = $ArgList | ForEach-Object { if ($_ -match '\s') { '"' + $_ + '"' } else { $_ } }
  $p = Start-Process -FilePath $exe -ArgumentList $q -Wait -PassThru -NoNewWindow -RedirectStandardOutput $o
  $script:code = $p.ExitCode; $r = Get-Content $o; Remove-Item $o; return $r
}
"zip: $Zip"
"fresh copy: $((Get-ChildItem $t -Recurse -File).Count) files"
$mp = "$env:ProgramFiles\Windows Defender\MpCmdRun.exe"
if (Test-Path $mp) { "defender: " + ((& $mp -Scan -ScanType 3 -File (Split-Path $exe) -DisableRemediation 2>&1) | Select-Object -Last 1) }

"--- coverage"; $c = Invoke-App @('coverage'); "$($c.Count) bikes, e.g. $($c[0]) ... $($c[-1])  (exit $code)"
"--- corrupt image"; (Invoke-App @('build','--game',$Game,'--plate',"$tp\corrupt.png",'--out',"$out\pkg1")) -match 'ERROR'; "exit $code"
"--- tiny image"; (Invoke-App @('build','--game',$Game,'--plate',"$tp\tiny_60x30.png",'--out',"$out\pkg1")) -match 'ERROR'; "exit $code"
"--- wrong folder"; (Invoke-App @('build','--game','C:\Windows','--plate',"$tp\ma12345.png",'--out',"$out\pkg1")) -match 'ERROR'; "exit $code"

"--- 1) full CLI build (MA 12345, fit) -> test_out\pkg1"
Remove-Item -Recurse -Force "$out\pkg1" -ErrorAction SilentlyContinue
$sw = [Diagnostics.Stopwatch]::StartNew()
$r = Invoke-App @('build','--game',$Game,'--plate',"$tp\ma12345.png",'--mode','fit','--out',"$out\pkg1")
"exit $code in $([int]$sw.Elapsed.TotalSeconds)s"; $r | Select-String "patched \d|free RAM|worker\(s\)|verified:|OUTPUT|timings|Done|ERROR|ignored"

"--- 2) remove"
"pak before: $(Test-Path "$out\pkg1\pakchunk99-WindowsNoEditor-LicensePlates_9_P.pak")"
Invoke-App @('remove','--out',"$out\pkg1"); "exit $code; pak left: $(Test-Path "$out\pkg1\pakchunk99-WindowsNoEditor-LicensePlates_9_P.pak")"

if (-not $SkipGui) {
  "--- 3) GUI rebuild with another plate ($(Split-Path $GuiPlate -Leaf), fill) -> test_out\pkg2 (autotest)"
  Remove-Item -Recurse -Force "$out\pkg2" -ErrorAction SilentlyContinue
  & (Join-Path $PSScriptRoot 'gui_autotest.ps1') -Cmd $exe,'--game',"`"$Game`"",'--plate',"`"$((Resolve-Path $GuiPlate).Path)`"",'--mode','fill','--out',"`"$out\pkg2`"",'--autotest',"`"$S\gui_pkg.json`"" `
    -Result "$S\gui_pkg.json" -ShotPrefix "$S\gui_pkg" -ShotsAt 10,60 -Timeout 900
  Get-Process RIDE5-LicensePlates -ErrorAction SilentlyContinue | ForEach-Object { "LEFTOVER PROCESS $($_.Id)" }
}
