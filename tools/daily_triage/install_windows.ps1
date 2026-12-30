# Registers or removes the daily triage task of the current Windows user.
# Normally started by: python tools\daily_triage\daily.py install --time 09:30 (or --every-hours 3)
param(
    [ValidatePattern('^([01]\d|2[0-3]):[0-5]\d$')][string]$At = '09:30',
    [ValidateRange(0, 23)][int]$EveryHours = 0,
    [ValidateRange(10, 720)][int]$Minutes = 130,
    [string]$Python = 'pythonw',
    [string]$EnvFile = '',
    [switch]$Remove
)

$ErrorActionPreference = 'Stop'
$TaskName = 'vcfg-daily-triage'

if ($Remove) {
    if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    }
    Write-Output 'Task removed.'
    exit 0
}

$Script = Join-Path $PSScriptRoot 'daily.py'
$Repo = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$User = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name

$Arguments = "`"$Script`" run --scheduled"
if ($EnvFile) { $Arguments += " --env `"$EnvFile`"" }
$Action = New-ScheduledTaskAction -Execute $Python -Argument $Arguments -WorkingDirectory $Repo
if ($EveryHours -gt 0) {
    # Without a RepetitionDuration the repetition has no end.
    $Trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).Date.AddMinutes(30) `
        -RepetitionInterval (New-TimeSpan -Hours $EveryHours)
    $When = "every $EveryHours hours"
} else {
    $Trigger = New-ScheduledTaskTrigger -Daily -At $At
    $When = "every day at $At"
}
# StartWhenAvailable: a run that was missed because the computer was off starts later.
$Settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew `
    -RunOnlyIfNetworkAvailable -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 15) `
    -ExecutionTimeLimit (New-TimeSpan -Minutes $Minutes) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
# Interactive: runs as the logged-in user without a stored password, with the claude and gh logins of that user.
$Principal = New-ScheduledTaskPrincipal -UserId $User -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Settings $Settings `
    -Principal $Principal -Description 'VCFG daily triage' -Force | Out-Null
Write-Output "Task registered: $When."
