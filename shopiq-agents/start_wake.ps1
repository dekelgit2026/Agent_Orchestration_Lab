# ShopIQ 2.0 Deal Watcher - start one wake (same launcher as the Autopilot tab). Used by the Windows scheduled task (P3).
#   .\start_wake.ps1                 night 1 on your Claude login
#   .\start_wake.ps1 -Night 2 -Auth api
#   .\start_wake.ps1 -Night 3 -Pause  (kill switch test)
param([int]$Night = 1, [ValidateSet("login", "api")][string]$Auth = "login", [switch]$Pause)
Set-Location $PSScriptRoot
$a = @("app/autopilot.py", "--once", "--night", $Night, "--auth", $Auth)
if ($Pause) { $a += "--pause" }
python @a
