# Stop only the installed V380 CCTV Wall and its own decoder children.
# This script does not change the machine's execution policy or startup settings.
$ErrorActionPreference = 'Stop'
$appPath = Join-Path $env:LOCALAPPDATA 'V380CCTV\app\cctv.py'
$pattern = '(?i)(?:^|["\s])' + [regex]::Escape($appPath) + '(?:["\s]|$)'
function Get-Wall {
    Get-CimInstance Win32_Process -Filter "Name = 'pythonw.exe' OR Name = 'python.exe'" |
        Where-Object { $_.CommandLine -and $_.CommandLine -match $pattern -and $_.SessionId -eq (Get-Process -Id $PID).SessionId }
}
try {
    $pr = @(Get-Wall)
    # Ask v1.1+ to shut down itself, including when minimized.
    try {
        $event = [System.Threading.EventWaitHandle]::OpenExisting('Local\V380CCTVWallStop')
        try { [void]$event.Set() } finally { $event.Dispose() }
        $deadline = (Get-Date).AddSeconds(10)
        do {
            Start-Sleep -Milliseconds 300
            $pr = @(Get-Wall)
        } while ($pr.Count -gt 0 -and (Get-Date) -lt $deadline)
    } catch [System.Threading.WaitHandleCannotBeOpenedException] {
        # v1.0.x has no event; use the narrowly targeted fallback below.
    }
    foreach ($wall in $pr) {
        $wallId = [int]$wall.ProcessId
        # Verify the installed script is still the matching process before stopping.
        if (-not (@(Get-Wall | Where-Object { $_.ProcessId -eq $wallId }).Count)) { continue }
        $children = @(Get-CimInstance Win32_Process -Filter "ParentProcessId = $wallId" |
            Where-Object { $_.Name -ieq 'V380Decoder.exe' })
        Stop-Process -Id $wallId -Force
        foreach ($child in $children) {
            $live = Get-CimInstance Win32_Process -Filter "ProcessId = $($child.ProcessId)"
            if ($live -and $live.ParentProcessId -eq $wallId -and $live.Name -ieq 'V380Decoder.exe' -and $live.CreationDate -eq $child.CreationDate) {
                Stop-Process -Id $child.ProcessId -Force
            }
        }
    }
    if (@(Get-Wall).Count) { throw 'The previous dashboard is still running. Close it and try again.' }
    Write-Host 'CCTV Wall stopped. Startup settings and camera settings are unchanged.'
    exit 0
} catch {
    Write-Host ('Could not stop CCTV Wall: ' + $_.Exception.Message)
    exit 1
}
