# Agent Orchestration Lab

Two multi-agent systems built on one orchestration pattern, each with its own local console, plus a hub to switch
between them. Python standard library only — no framework, no database server, no paid service needed for Demo mode.

| Port | System | Orchestration shape |
|---|---|---|
| 8760 | **Lab Hub** — Trip / ShopIQ / side by side | — |
| 8765 | **Trip planner** (`travel-agents-v2/`) | flat parallel fan-out + validator + re-delegation + flight × hotel combinations in code |
| 8766 | **ShopIQ** (`shopiq-agents/`) | staged pipeline + feasibility gate + evidence-based research + judge + SQLite price cache |

**How it is built, step by step and file by file: [ARCHITECTURE.md](ARCHITECTURE.md)** — including the change log
and the open issues.

## Set up on a new laptop (Windows)

1. Install **Python 3.10+** (python.org, tick "Add to PATH") and **Git** (git-scm.com).
2. Clone:
   ```powershell
   git clone https://github.com/dekelgit2026/Agent_Orchestration_Lab.git agent-orchestration-lab
   ```
   ```powershell
   cd agent-orchestration-lab
   ```
3. Start everything (opens the hub in the browser):
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\start_lab.ps1
   ```

That is all for **Demo mode** (scripted agents, no model, free, offline). ShopIQ rebuilds `data/shopiq.db` from
`fixtures/` on first start.

### Live mode (optional)
- **Claude Code engine (uses your Claude login, no API bill):** install Claude Code and run `claude auth login`
  once, then restart the servers.
- **Claude API engine (pay per token):**
  ```powershell
  python -m pip install -r requirements.txt
  ```
  then copy `shopiq-agents\.env.example` → `shopiq-agents\.env` and `travel-agents-v2\.env.example` →
  `travel-agents-v2\.env`, and paste your key after `ANTHROPIC_API_KEY=`. `.env` files are git-ignored — never commit them.
  Typical cost: ShopIQ $0.03–0.07 per run, Trip planner $0.01–0.05 (lean web mode).

### Check before class (2 minutes, free)
```powershell
cd shopiq-agents; python -m unittest discover -s tests; cd ..
```
```powershell
cd travel-agents-v2; python -m unittest discover -s tests; cd ..
```
Expected: 22 and 31 tests OK. Then in the hub: Trip planner case T1 on Demo, ShopIQ cases S1 and S10 on Demo
(S10 shows price-cache hits).

## What is not in the repo
- `.env` (API keys) — create from `.env.example` on each machine.
- `runs/` folders (run evidence; may contain personal trip / shopping requests), except the Trip planner's
  `runs/sample-pass` and `runs/sample-fail` validator samples.
- `data/*.db` — rebuilt automatically.
- `dist/` zips — rebuild with `python make_class_bundle.py` (offline bundle) or `python make_review_pack.py`.

## Versions
Tags: `shopiq-v0.1`, `shopiq-v0.2`, `shopiq-v0.3`, `shopiq-v1-baseline`, `travel-v1-baseline`. `main` = V2 of both.
To look at V1: `git worktree add ..\shopiq-v1 shopiq-v1-baseline` (or `travel-v1-baseline`). Those tags come from the
former stand-alone repos, so the project files sit at the root of that worktree.
