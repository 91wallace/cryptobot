<#
.SYNOPSIS
Registers (or previews) the daily TSMOM prospective observation task at 00:05 UTC.

.DESCRIPTION
Defaults to dry-run preview unless -Apply is explicitly supplied.
Idempotent, retry-capable, lock-protected execution of `research.quant_lab.phase10.tsmom_daily_scheduler --apply`.
#>
param(
    [switch]$Apply,
    [string]$TaskName = "CryptoBot_TSMOM_Prospective_Daily"
)

$ErrorActionPreference = "Stop"
$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..\..\..")
$PythonExe = Join-Path $RepoRoot ".venv_tools\Scripts\python.exe"

if (-not (Test-Path $PythonExe)) {
    throw "Python environment not found: $PythonExe"
}

# Compute local wall-clock time corresponding to 00:05:00 UTC
$NextUtc = [DateTime]::UtcNow.Date.AddMinutes(5)
if ($NextUtc -le [DateTime]::UtcNow) {
    $NextUtc = $NextUtc.AddDays(1)
}
$LocalTriggerTime = $NextUtc.ToLocalTime()

$Arguments = "-m research.quant_lab.phase10.tsmom_daily_scheduler --apply --max-retries 3"

if (-not $Apply) {
    Write-Host "[DRY-RUN] Ready to register Windows Scheduled Task '$TaskName'"
    Write-Host "  Schedule : Daily at 00:05:00 UTC (Local equivalent: $($LocalTriggerTime.ToString('HH:mm')))"
    Write-Host "  Command  : $PythonExe $Arguments"
    Write-Host "  WorkDir  : $RepoRoot"
    Write-Host "  To activate upon authorization, run with -Apply"
    exit 0
}

$Action = New-ScheduledTaskAction -Execute $PythonExe -Argument $Arguments -WorkingDirectory $RepoRoot
$Trigger = New-ScheduledTaskTrigger -Daily -At $LocalTriggerTime
$Settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 10)

Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Settings $Settings -Description "CryptoBot Quant Lab TSMOM Prospective Daily Update (00:05 UTC, idempotent SHA-256 hash chain)" -Force | Out-Null
Write-Host "[APPLIED] Registered Windows Scheduled Task '$TaskName' for 00:05 UTC daily execution."
