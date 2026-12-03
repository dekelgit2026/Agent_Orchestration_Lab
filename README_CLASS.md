# Agent Orchestration Lab - class laptop setup

> Easiest path: clone the GitHub repo and follow [README.md](README.md). This file covers the offline zip bundle.

Two agent systems on one shared orchestration pattern, each with its own console, plus a hub to switch between them.

| Address | System | Orchestration shape |
|---|---|---|
| http://localhost:8760 | **Lab Hub** - toggle Trip / ShopIQ / side by side | - |
| http://localhost:8765 | Trip planner (`travel-agents-v2/`) | flat parallel fan-out + validator + re-delegation |
| http://localhost:8766 | ShopIQ (`shopiq-agents/`) | staged pipeline + validator + recommender-only re-delegation + SQLite price cache |

## 1. Prerequisites (once)
- Windows with **Python 3.10 or newer** (`python --version` or `py --version`). No other installs are needed for Demo mode.
- For live runs on the Claude API: `python -m pip install -r requirements.txt` (installs the `anthropic` package).

## 2. Unpack and start
1. Unzip `agent-orchestration-lab.zip` anywhere (e.g. Documents).
2. Right-click `start_lab.ps1` -> **Run with PowerShell** (or run it from a PowerShell window).
   It starts the three servers minimised and opens the Lab Hub.
   If Windows blocks the script: `powershell -ExecutionPolicy Bypass -File .\start_lab.ps1`

That is all for **Demo mode** (scripted agents, no model, free, works offline).

## 3. Live mode (optional, costs money)
Each project reads its own `.env` (never shipped in the bundle):
- copy `travel-agents-v2\.env.example` to `travel-agents-v2\.env` and paste your key after `ANTHROPIC_API_KEY=`
- do the same in `shopiq-agents\`
Reload the console page: the **Claude API** engine button turns on.
Typical cost per run: Trip planner ~$0.10 (web fallback ~$0.30); ShopIQ ~$0.11 (cached repeat ~$0.10).

## 4. What is (and is not) in the bundle
- Included: code, agent/skill definitions, synthetic fixtures, the kit's sample runs. (Full history: the GitHub repo, see README.md.)
- Not included, rebuilt automatically: `shopiq-agents/data/shopiq.db` (re-created from `fixtures/` on first start;
  learned prices expire after 6 h anyway), run folders (`runs/`), Python caches.
- Never included: `.env` files (API keys).

## 5. Quick check before class (2 minutes, free)
Hub shows both systems **up** -> Trip planner: run test case 1 on Demo -> ShopIQ: run test cases 1 and 10 on Demo
(case 10 should show price-cache hits). Then optionally one live run each.

## Rebuilding the bundle (instructor laptop)
`python make_class_bundle.py` -> `dist/agent-orchestration-lab.zip`
