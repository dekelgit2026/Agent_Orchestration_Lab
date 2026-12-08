# Agent Orchestration Lab

Two multi-agent systems built on one orchestration pattern, each with its own local console, plus a hub to switch
between them. Since `shopiq-v2.0` (8 Dec 2026), ShopIQ also has the **Deal Watcher**, an autonomous layer that wakes
on a schedule (the **Autopilot 2.0** tab). Python standard library only; Demo and Mock modes cost nothing.

| Address | System |
|---|---|
| http://localhost:8760 | **Lab Hub**: Trip / ShopIQ / side by side |
| http://localhost:8765 | **Trip planner** (`travel-agents-v2/`) |
| http://localhost:8766 | **ShopIQ** (`shopiq-agents/`), including the **Autopilot 2.0** tab (Lesson 9) |

How it is built, file by file: [ARCHITECTURE.md](ARCHITECTURE.md). Lesson 9 walkthrough:
[shopiq-agents/DEAL_WATCHER_CLASS_GUIDE.md](shopiq-agents/DEAL_WATCHER_CLASS_GUIDE.md).

---

## A. New laptop (first time)

Install **Python 3.10+** (python.org, tick "Add to PATH") and **Git** (git-scm.com). Then:
```powershell
git clone https://github.com/dekelgit2026/Agent_Orchestration_Lab.git agent-orchestration-lab
```
```powershell
cd agent-orchestration-lab
```
Continue with **C**.

## B. Laptop that already has the lab (update to the new version)

1. Close the old consoles (the minimised Python windows), so the browser doesn't keep showing the old version.
2. In the lab folder:
   ```powershell
   git pull origin main
   ```
Your local `.env`, `runs/` and database are not in git, so the update keeps them.
(Copying the files instead of pulling also works: include the hidden `.claude/` folder.)

Continue with **C**.

## C. Before class (5 minutes, free)

1. Check that the tests pass (expected: 37 OK and 31 OK):
   ```powershell
   cd shopiq-agents; python -m unittest discover -s tests; cd ..
   ```
   ```powershell
   cd travel-agents-v2; python -m unittest discover -s tests; cd ..
   ```
2. Load the 8 Dec Deal Watcher results (20 wakes), so the Autopilot dashboard isn't empty:
   ```powershell
   python shopiq-agents/app/autopilot.py --restore 20261208-223419-class-baseline
   ```
3. Start everything (opens the hub):
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\start_lab.ps1
   ```
4. Quick look:
   - Trip planner: test case T1 on Demo.
   - ShopIQ: test cases S1 and S10 on Demo (S10 shows price-cache hits).
   - ShopIQ → **Autopilot 2.0**: **Mock ($0)**, night 1, countdown 0:30, **Arm**. Watch it fire and stream.

## D. Live mode (optional, costs money)

- **Claude login (Claude Code, no API bill):** install Claude Code, run `claude auth login` once, restart the consoles.
  The `claude-code` engine and the Autopilot's "Claude login" option turn on.
- **API key:** run `python -m pip install -r requirements.txt`. Then copy `shopiq-agents\.env.example` to
  `shopiq-agents\.env` (same for `travel-agents-v2\`) and paste your key after `ANTHROPIC_API_KEY=`.
  Never commit `.env`.
- Costs: a live ShopIQ search is about $0.05-0.35 (capped at $0.50), and a real Autopilot wake about $0.10-0.25.
  Mock wakes are $0.

## E. Lesson 9 extras (optional)

From `shopiq-agents\`:
- One real wake, the same as the scheduled one: `.\start_wake.ps1 -Night 1 -Auth login`
- Let Windows fire it in 2 minutes: `.\schedule_wake.ps1 -Once <HH:mm> -Night 2`. Check it with `-Status`, remove it with `-Remove`.
- Back to "nothing ran yet" (a snapshot is saved first): the **Reset demo state** button, or `python app/autopilot.py --reset`.
- Student handout for the weekend: [LAYER_KIT_STUDENT_PREFLIGHT.md](LAYER_KIT_STUDENT_PREFLIGHT.md), plus the kit zip.

## What is not in the repo
- `.env` (API keys): create it from `.env.example` on each machine.
- `runs/` (run evidence, may contain personal requests), apart from the Trip planner's validator samples.
- ShopIQ's `state/`, `output/`, `inbox/` (Deal Watcher memory and results): restored from the snapshot in step C2.
- `data/*.db`: rebuilt automatically from `fixtures/`.
- `dist/` zips: rebuild with `python make_class_bundle.py` or `python make_review_pack.py`.

## Versions
Tags: `shopiq-v0.1`, `shopiq-v0.2`, `shopiq-v0.3`, `shopiq-v1-baseline`, `travel-v1-baseline`, **`shopiq-v2.0`**
(Deal Watcher, class-ready). `main` = ShopIQ 2.0 + Trip planner V2.
To look at an older version: `git worktree add ..\shopiq-v1 shopiq-v1-baseline`.
