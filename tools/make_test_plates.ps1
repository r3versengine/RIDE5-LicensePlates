# Generate test plate images (dev/QA only) into -Out.
param([string]$Out = "$PSScriptRoot\..\test_out\plates")
Add-Type -AssemblyName System.Drawing
New-Item -ItemType Directory -Force $Out | Out-Null; $Out = (Resolve-Path $Out).Path
function New-Plate($w, $h, $text, $file, [switch]$Transparent, [string]$fmt = 'png') {
  $b = New-Object Drawing.Bitmap $w, $h, ([Drawing.Imaging.PixelFormat]::Format32bppArgb)
  $g = [Drawing.Graphics]::FromImage($b); $g.SmoothingMode = 'AntiAlias'; $g.TextRenderingHint = 'AntiAliasGridFit'
  if ($Transparent) {
    $g.Clear([Drawing.Color]::Transparent)
    $g.FillEllipse([Drawing.Brushes]::White, [int]($w * 0.05), [int]($h * 0.05), [int]($w * 0.9), [int]($h * 0.9))
  } else {
    $g.Clear([Drawing.Color]::White)
    $pen = New-Object Drawing.Pen ([Drawing.Color]::Black), ([math]::Max(2, [int]($h * 0.04)))
    $g.DrawRectangle($pen, [int]($h * 0.03), [int]($h * 0.03), $w - [int]($h * 0.06), $h - [int]($h * 0.06))
  }
  $fs = $h * 0.5
  do { $font = New-Object Drawing.Font 'Arial', $fs, ([Drawing.FontStyle]::Bold), ([Drawing.GraphicsUnit]::Pixel); $sz = $g.MeasureString($text, $font); $fs *= 0.92 } while ($sz.Width -gt $w * 0.85)
  $sf = New-Object Drawing.StringFormat; $sf.Alignment = 'Center'; $sf.LineAlignment = 'Center'
  $g.DrawString($text, $font, [Drawing.Brushes]::Black, (New-Object Drawing.RectangleF 0, 0, $w, $h), $sf)
  $g.Dispose()
  $f = Join-Path $Out $file
  if ($fmt -eq 'jpg') { $b.Save($f, [Drawing.Imaging.ImageFormat]::Jpeg) } else { $b.Save($f, [Drawing.Imaging.ImageFormat]::Png) }
  $b.Dispose(); "$file ${w}x$h"
}
New-Plate 1000 500 'MA 12345' 'ma12345.png'
New-Plate 60 30 'MA' 'tiny_60x30.png'
New-Plate 8000 4000 'HUGE 8000' 'huge_8000x4000.png'
New-Plate 800 800 'ALPHA' 'transparent_800.png' -Transparent
New-Plate 3000 200 'VERY WIDE 3000x200' 'wide_3000x200.png'
New-Plate 1000 500 'JPG 777' 'plate.jpg' -fmt jpg
$rnd = New-Object byte[] 5000; (New-Object Random 7).NextBytes($rnd); $c = [byte[]](0x89,0x50,0x4E,0x47,0x0D,0x0A,0x1A,0x0A) + $rnd
[IO.File]::WriteAllBytes((Join-Path $Out 'corrupt.png'), $c); "corrupt.png (PNG signature + random bytes)"
