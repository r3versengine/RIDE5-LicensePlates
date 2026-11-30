# Run the GUI in autotest mode (build to -Out, then close) and capture ONLY the tool window (PrintWindow by window
# handle: never other screen content) while it runs.
param([Parameter(Mandatory)][string[]]$Cmd, [Parameter(Mandatory)][string]$Result, [string]$ShotPrefix,
      [int[]]$ShotsAt = @(8, 20), [int]$Timeout = 600, [string]$Title = 'RIDE 5 License Plates')
Add-Type -AssemblyName System.Drawing
Add-Type @"
using System; using System.Runtime.InteropServices;
public static class W {
  [StructLayout(LayoutKind.Sequential)] public struct RECT { public int L, T, R, B; }
  [DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern IntPtr FindWindow(string c, string t);
  [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out RECT r);
  [DllImport("user32.dll")] public static extern bool PrintWindow(IntPtr h, IntPtr hdc, uint f);
  [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
}
"@
[W]::SetProcessDPIAware() | Out-Null
Remove-Item $Result, "$Result.geom" -ErrorAction SilentlyContinue
$p = Start-Process -FilePath $Cmd[0] -ArgumentList $Cmd[1..($Cmd.Count-1)] -PassThru
$t0 = Get-Date; $shot = 0
while (-not $p.HasExited -and ((Get-Date) - $t0).TotalSeconds -lt $Timeout) {
  Start-Sleep -Milliseconds 500
  $el = ((Get-Date) - $t0).TotalSeconds
  if ($ShotPrefix -and $shot -lt $ShotsAt.Count -and $el -ge $ShotsAt[$shot]) {
    if (-not $script:hwnd -or $script:hwnd -eq [IntPtr]::Zero) { $script:hwnd = [W]::FindWindow([NullString]::Value, $Title) }
    $h = $script:hwnd                                 # the tool window only (found once by its title)
    if ($h -ne [IntPtr]::Zero) {
      $r = New-Object W+RECT; [W]::GetWindowRect($h, [ref]$r) | Out-Null
      $w = $r.R - $r.L; $hh = $r.B - $r.T
      if ($w -gt 0 -and $hh -gt 0 -and $w -le 2000 -and $hh -le 1600) {
        $b = New-Object Drawing.Bitmap $w, $hh; $g = [Drawing.Graphics]::FromImage($b); $dc = $g.GetHdc()
        [W]::PrintWindow($h, $dc, 2) | Out-Null; $g.ReleaseHdc($dc); $g.Dispose()
        $b.Save("$ShotPrefix-$shot.png"); $b.Dispose(); "window capture $ShotPrefix-$shot.png ($w x $hh) at $([int]$el)s"
      } else { "skipped capture: odd window size $w x $hh" }
      $shot++
    }
  }
}
if (-not $p.HasExited) { $p.Kill(); "TIMEOUT - killed" }
"exit code: $($p.ExitCode)  elapsed: $([int]((Get-Date) - $t0).TotalSeconds)s"
if (Test-Path $Result) { Get-Content $Result } else { "no result file" }
