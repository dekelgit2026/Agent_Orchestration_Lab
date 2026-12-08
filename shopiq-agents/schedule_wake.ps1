# ShopIQ 2.0 Deal Watcher - the Windows scheduled task (P3). Runs as you, only while you are logged on,
# so the wake can use your Claude login. No admin rights needed.
#   .\schedule_wake.ps1 -Once 17:45 -Night 2     one wake at 17:45 today (class demo: close everything and wait)
#   .\schedule_wake.ps1 -Daily 08:00 -Night due  production: every day at 08:00 on the due checks
#   .\schedule_wake.ps1 -RunNow                  fire the registered task now
#   .\schedule_wake.ps1 -Status | -Remove
# Settings that matter on a laptop: runs on battery, and a start missed while asleep runs as soon as possible.
param([string]$Once = "", [string]$Daily = "", [string]$Night = "due", [ValidateSet("login", "api")][string]$Auth = "login",
      [switch]$Pause, [switch]$RunNow, [switch]$Status, [switch]$Remove, [string]$Name = "ShopIQ Deal Watcher")
$script = Join-Path $PSScriptRoot "start_wake.ps1"
$arg = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$script`" -Night $Night -Auth $Auth"
if ($Pause) { $arg += " -Pause" }
if ($Remove) { Unregister-ScheduledTask -TaskName $Name -Confirm:$false; "removed"; exit }
if ($Status) {
  $t = Get-ScheduledTask -TaskName $Name; $i = $t | Get-ScheduledTaskInfo
  [pscustomobject]@{Task = $Name; State = $t.State; Runs = $t.Actions.Arguments; LastRun = $i.LastRunTime; LastResult = $i.LastTaskResult; NextRun = $i.NextRunTime} | Format-List
  exit
}
if ($RunNow) { Start-ScheduledTask -TaskName $Name; "started"; exit }
if (-not ($Once -or $Daily)) { "Give -Once HH:mm or -Daily HH:mm (or -RunNow / -Status / -Remove)."; exit }
$action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $arg -WorkingDirectory $PSScriptRoot
$trigger = if ($Once) { New-ScheduledTaskTrigger -Once -At $Once } else { New-ScheduledTaskTrigger -Daily -At $Daily }
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable `
            -ExecutionTimeLimit (New-TimeSpan -Minutes 20) -MultipleInstances IgnoreNew
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive
Register-ScheduledTask -TaskName $Name -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force |
  Select-Object TaskName, State
