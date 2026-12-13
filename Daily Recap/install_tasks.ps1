# Registers the two Windows scheduled tasks for Daily Recap (current user, runs only when logged on).
#   powershell -ExecutionPolicy Bypass -File install_tasks.ps1 -Mode dryrun   # preview only
#   powershell -ExecutionPolicy Bypass -File install_tasks.ps1 -Mode live     # writes to the vault
#   powershell -ExecutionPolicy Bypass -File install_tasks.ps1 -Remove
param(
    [ValidateSet('dryrun', 'live')][string]$Mode = 'dryrun',
    [switch]$Remove
)
$ErrorActionPreference = 'Stop'
$names = 'Daily Recap - 20.00', 'Daily Recap - Reminders', 'Daily Recap - Morning brief'
if ($Remove) {
    foreach ($n in $names) { Unregister-ScheduledTask -TaskName $n -Confirm:$false -ErrorAction SilentlyContinue }
    'Removed.'; return
}

$script = Join-Path $PSScriptRoot 'daily_recap.py'
$pythonw = (Get-Command pythonw.exe -ErrorAction SilentlyContinue).Source
if (-not $pythonw) { $pythonw = 'C:\Python314\pythonw.exe' }
if (-not (Test-Path $pythonw)) { throw "pythonw.exe not found" }

$user = "$env:USERDOMAIN\$env:USERNAME"

# Catch-up triggers: at logon and when the laptop is unlocked (e.g. opened after sleep). The script itself
# decides whether anything was missed, so these fire often but only do work when needed.
function New-CatchUpTriggers {
    $logon = New-ScheduledTaskTrigger -AtLogOn -User $user
    $cls = Get-CimClass -Namespace ROOT\Microsoft\Windows\TaskScheduler -ClassName MSFT_TaskSessionStateChangeTrigger
    $unlock = New-CimInstance -CimClass $cls -ClientOnly -Property @{ StateChange = 8; UserId = $user }  # 8 = unlock
    return @($logon, $unlock)
}
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited

# 1. Nightly recap at 20:00; if the laptop was off/asleep, run as soon as possible afterwards.
$runArgs = "`"$script`" run" + $(if ($Mode -eq 'dryrun') { ' --dry-run' } else { '' })
$a1 = New-ScheduledTaskAction -Execute $pythonw -Argument $runArgs -WorkingDirectory $PSScriptRoot
$t1 = New-ScheduledTaskTrigger -Daily -At '20:00'
$s1 = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
      -ExecutionTimeLimit (New-TimeSpan -Hours 2) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName $names[0] -Action $a1 -Trigger (@($t1) + (New-CatchUpTriggers)) -Settings $s1 -Principal $principal `
    -Description "Daily Recap ($Mode): summarise the day into ClaudeCode Vault\Daily" -Force | Out-Null

# 2. Reminder toasts: at logon and every 30 minutes.
$a2 = New-ScheduledTaskAction -Execute $pythonw -Argument "`"$script`" notify" -WorkingDirectory $PSScriptRoot
$t2a = New-ScheduledTaskTrigger -AtLogOn -User $user
$t2b = New-ScheduledTaskTrigger -Daily -At '00:00'
$t2b.Repetition = (New-ScheduledTaskTrigger -Once -At '00:00' -RepetitionInterval (New-TimeSpan -Minutes 30) `
                   -RepetitionDuration (New-TimeSpan -Hours 24)).Repetition
$s2 = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
      -ExecutionTimeLimit (New-TimeSpan -Minutes 5) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName $names[1] -Action $a2 -Trigger @($t2a, $t2b) -Settings $s2 -Principal $principal `
    -Description 'Daily Recap: Windows toasts for due reminders (evening before 20:00, morning 07:00)' -Force | Out-Null

# 3. Morning brief at 07:00 (or as soon as the laptop is on); runs once per day.
$briefArgs = "`"$script`" brief" + $(if ($Mode -eq 'dryrun') { ' --dry-run' } else { '' })
$a3 = New-ScheduledTaskAction -Execute $pythonw -Argument $briefArgs -WorkingDirectory $PSScriptRoot
$t3 = New-ScheduledTaskTrigger -Daily -At '07:00'
$s3 = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
      -ExecutionTimeLimit (New-TimeSpan -Hours 1) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName $names[2] -Action $a3 -Trigger (@($t3) + (New-CatchUpTriggers)) -Settings $s3 -Principal $principal `
    -Description "Daily Recap ($Mode): morning brief from Calendar, Gmail, Drive and vault" -Force | Out-Null

foreach ($n in $names) {
    $i = Get-ScheduledTaskInfo -TaskName $n
    "{0,-26} next run: {1}" -f $n, $i.NextRunTime
}
"Mode: $Mode"
