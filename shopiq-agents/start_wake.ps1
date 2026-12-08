# ShopIQ 2.0 Deal Watcher - start one wake (same launcher as the Autopilot tab). Used by the Windows scheduled task.
#   .\start_wake.ps1                      night 1 on your Claude login
#   .\start_wake.ps1 -Night 2 -Auth api   night 2 on your API key (billed)
#   .\start_wake.ps1 -Night 3 -Pause      kill switch test
#   .\start_wake.ps1 -Night due           production input: due checks from the watchlist
#   .\start_wake.ps1 -Night due -Engine claude-code   ... and full searches on live agents (login)
# Every wake is also written to output\wake_<time>.log, because a scheduled task has no window to look at.
param([string]$Night = "1", [ValidateSet("login", "api")][string]$Auth = "login", [switch]$Pause, [string]$Engine = "")
Set-Location $PSScriptRoot
$env:PYTHONIOENCODING = "utf-8"
$a = @("app/autopilot.py", "--once", "--night", $Night, "--auth", $Auth)
if ($Pause) { $a += "--pause" }
if ($Engine) { $a += @("--engine", $Engine) }
New-Item -ItemType Directory -Force output | Out-Null
$log = "output\wake_{0}.log" -f (Get-Date -Format "yyyyMMdd-HHmmss")
python @a 2>&1 | ForEach-Object { "$_"; Add-Content -Path $log -Value "$_" -Encoding UTF8 }
