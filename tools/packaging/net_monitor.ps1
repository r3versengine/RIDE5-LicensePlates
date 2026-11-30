# Launch a program and poll (every 250 ms) for ANY TCP connection/listener or UDP endpoint owned by it or its child processes
# (worker processes, repak). Used to prove the release exe makes no network connections.
param([Parameter(Mandatory)][string]$Exe, [string[]]$ArgList = @(), [int]$Timeout = 900)
$p = Start-Process -FilePath $Exe -ArgumentList $ArgList -PassThru -NoNewWindow -RedirectStandardOutput ([IO.Path]::GetTempFileName())
$t0 = Get-Date; $seenPids = @{}; $hits = @(); $polls = 0
while (-not $p.HasExited -and ((Get-Date) - $t0).TotalSeconds -lt $Timeout) {
  $tree = @($p.Id); $all = Get-CimInstance Win32_Process -Property ProcessId, ParentProcessId, Name
  do { $n = $tree.Count; $tree = @($tree + ($all | ? { $tree -contains $_.ParentProcessId } | % { [int]$_.ProcessId }) | Sort-Object -Unique) } while ($tree.Count -ne $n)
  foreach ($q in $all | ? { $tree -contains $_.ProcessId }) { $seenPids[[int]$q.ProcessId] = $q.Name }
  $hits += Get-NetTCPConnection -ErrorAction SilentlyContinue | ? { $tree -contains $_.OwningProcess } | % { "TCP $($_.LocalAddress):$($_.LocalPort) -> $($_.RemoteAddress):$($_.RemotePort) $($_.State) pid $($_.OwningProcess)" }
  $hits += Get-NetUDPEndpoint -ErrorAction SilentlyContinue | ? { $tree -contains $_.OwningProcess } | % { "UDP $($_.LocalAddress):$($_.LocalPort) pid $($_.OwningProcess)" }
  $polls++; Start-Sleep -Milliseconds 250
}
$p.WaitForExit()
"exit $($p.ExitCode) after $([int]((Get-Date) - $t0).TotalSeconds)s, $polls polls"
"processes seen: " + (($seenPids.Values | Group-Object | % { "$($_.Name) x$($_.Count)" }) -join ', ')
if ($hits) { "NETWORK ACTIVITY:"; $hits | Sort-Object -Unique } else { "network endpoints owned by these processes: NONE" }
