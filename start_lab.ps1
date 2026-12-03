# Starts the Lab Hub (8760), the Trip planner console (8765) and the ShopIQ console (8766), then opens the hub.
Set-Location $PSScriptRoot
$py = $null
if (Get-Command python -ErrorAction SilentlyContinue) { $py = "python" }
elseif (Get-Command py -ErrorAction SilentlyContinue) { $py = "py" }
if (-not $py) { Write-Host "Python 3.10+ not found. Install it from python.org and run this script again." -ForegroundColor Red; exit 1 }
Start-Process $py -ArgumentList "travel-agents-v2/app/server.py", "--no-browser" -WindowStyle Minimized
Start-Process $py -ArgumentList "shopiq-agents/app/server.py", "--no-browser" -WindowStyle Minimized
Start-Process $py -ArgumentList "-m", "http.server", "8760", "--bind", "127.0.0.1", "--directory", "lab-hub" -WindowStyle Minimized
Start-Sleep -Seconds 3
Start-Process "http://localhost:8760/"
Write-Host "Lab started: hub http://localhost:8760  (trip 8765, shopiq 8766). Close the three minimised Python windows to stop." -ForegroundColor Green
