# Starts the local travel-agents console at http://localhost:8765
# Optional: set $env:ANTHROPIC_API_KEY first to enable the "Claude API" engine.
Set-Location $PSScriptRoot
python -m pip install --quiet anthropic 2>$null
python app/server.py
