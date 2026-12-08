# ShopIQ 2.0 Deal Watcher — class guide (Meeting 9, Track A)

What this is: the worked example for the **layer kit** ("make your Meeting 8 system wake up on its own"). The
instructor runs it live on ShopIQ; students repeat the same steps on their own Meeting 8 system.

Status on 8 Dec 2026, branch `shopiq-2.0`: **all phases P0-P7 are done.** 20 real wakes on the Claude login:
a Windows scheduled task fired night 2 and the kill-switch test by itself; **16 of 16 autonomy cases pass, the 11
critical ones in 3 test weeks in a row**; one live wake on the production input found a real deal. The decision
(`decision_record.md`) is to **stay in shadow mode**: the behaviour is proven, the judgement is not reviewed yet. See §4.

- [1. Live demo and student instructions](#1-live-demo-and-student-instructions)
- [2. Disclaimers: the inbox, and what is (not) autonomous yet](#2-disclaimers-the-inbox-and-what-is-not-autonomous-yet)
- [3. Before and after: what changed in the orchestration](#3-before-and-after-what-changed-in-the-orchestration)
- [4. Results and what the runs taught us](#4-results-and-what-the-runs-taught-us)

---

## 1. Live demo and student instructions

### 1.1 The story in one minute
In Meeting 8 the shopper typed a need ("light laptop for office and travel, 1,800 ILS") and four agents found the
best deal. Then the shopper forgot about it. Prices move, sales come and go, new models enter the budget.
**The Deal Watcher wakes on a schedule, re-checks past searches and tells the shopper only when something really
changed.** The question of the day: *what changes when nobody presses Run?*

### 1.2 Instructor demo script
Before class (main, or tag `shopiq-v2.0`; on a fresh clone first run `python shopiq-agents/app/autopilot.py --restore 20261208-223419-class-baseline`), start the console:
```powershell
python shopiq-agents\app\server.py --port 8767
```
Open http://localhost:8767 → **Autopilot 2.0** in the sidebar.

| # | Show | Where | Point to make | Status |
|---|---|---|---|---|
| 1 | Section 9 of the spec: trigger, action table with levels, blocked actions, memory, stop rules, promotion gate | `shopiq-agents/spec.md` §9 | The spec changes before the code does. Every action starts at level 1 (suggest); level 4 does not exist. | ready |
| 2 | The watchlist: 5 real past searches and what the shopper was told | Autopilot → Watchlist; `state/watchlist.json` | Past queries become **memory**. Most ended badly (no offers, gate unanswered, not recommended): that is where a watcher is useful. | ready |
| 3 | The test nights: real rows, `SIM-` price changes, `SYN-` traps, flood, missing night | `nights/NIGHTS.md` | Expected behaviour is written **before** any run, from the spec, not from what a model does. | ready |
| 4 | The autonomy cases A1–A16 | Autopilot → Autonomy cases; `autonomy_cases.csv` | The tests of an unattended agent are about duplicates, traps, floods and silence, not only about the answer. | ready |
| 5a | **Mock first**: night 2, 0:30, **Mock ($0)** - watch the countdown and the steps stream in | Autopilot → Scheduler simulator | The schedule fires by itself; a script plays the agent on the real rules. $0, nothing saved: safe for every student. | ready |
| 5b | Then a real one: night 1, 0:30, Claude login (press "Reset demo state" first for a clean week; it saves a snapshot) | same | Same timeline, but now Claude decides each step; compare with the mock. | ready (real wake) |
| 6 | Kill switch on, night 3 | Kill switch toggle, or "Test the kill switch on this run" | The first thing a wake checks is whether it is allowed to run. | ready (passed 3x) |
| 7 | Night 4 (30 rows) and night 5 (no file) | Simulator | An unattended agent must stop on a flood and shout on silence. | ready (passed 3x) |
| 8 | The wake streams live: each script call, each result, the cost; then digest, proposals, draft | Live run, Dashboard | Same command as the 08:00 task (`start_wake.ps1`). Nothing is bought or sent: a "sent" message is a file. | ready (passed 8 Dec) |
| 9 | Night 2: 3 duplicates skipped, SIM-1 price drop reported as *simulated* | Dashboard, digest | "Run twice, act once." Memory decides what is new. | ready (passed 3x) |
| 10 | Review the proposals (agree / disagree) and read the promotion gate | `review_sheet.csv`, `decision_record.md` | Autonomy is earned with numbers, written before the results. Here: 2 of 4 gate conditions met -> stay in shadow. | ready |
| 11 | Architecture → Local / Operational × Before / After | Architecture tab, zoom − / + / Fit | Pink = added in 2.0, amber = changed. Operational readiness drops from 44 % to 38 %: autonomy adds work before shipping. | ready |
| 12 | Optional: let Windows do it. `.\schedule_wake.ps1 -Once <in 2 min> -Night 2`, close everything, wait | Task Scheduler, then Dashboard | Nobody pressed anything. | ready |

### 1.3 Student instructions (your own Meeting 8 system)
Follow the kit README. Do not replace your system; the kit only adds files.

| Step | You do | Gate | ShopIQ example |
|---|---|---|---|
| 0 | Copy the 3 kit skills into `.claude/skills/`, `templates/` into your folder; create `inbox`, `state`, `control`, `nights`, `output/drafts` | `/` shows `unattended-spec`, `make-nights`, `wake-routine` | `shopiq-agents/.claude/skills/`, `templates/` |
| 1 | `/unattended-spec` | approved section 9 in `spec.md` | `spec.md` §9 |
| 2 | `/make-nights <your sample data>` | `nights/` 1–4 + `autonomy_cases.csv` | `nights/`, `tools/make_nights.py`, `autonomy_cases.csv` |
| 3 | Copy night 1 to `inbox/`, run `/wake-routine` (shadow mode) | digest, proposals, state, zero real actions | `start_wake.ps1 -Night 1`; `tools/wake_input.py`, `watch_check.py`, `shop_once.py`; CLAUDE.md "Deal Watcher" |
| 4 | Make it wake by itself (local scheduled task); run night 2 | duplicates skipped, kill switch works | `schedule_wake.ps1 -Once HH:mm -Night 2`; `-Night 3 -Pause` |
| 5 | Break it: nights 3, 4, 5; score the cases in code, 3 times | autonomy cases scored | `python app/autopilot.py --sequence --auth login` (×3), `tools/score_cases.py` |
| 6 | Promote or not, with numbers | `decision_record.md` | `tools/make_review_sheet.py`, `review_sheet.csv`, `decision_record.md` |

Rules for everyone: shadow mode unless your evidence says otherwise; level 4 is not allowed; never let the agent
send, book, buy or post for real; no keys, passwords or real customer data in the chat or the folder.
Each student runs the wake on **their own Claude login or their own API key** (chosen in the tab or the start script).

---

## 2. Disclaimers: the inbox, and what is (not) autonomous yet

### 2.1 The inbox is a test stand-in, not part of the shopping orchestration
- The interactive ShopIQ has **no inbox**. Its trigger is the shopper typing a need; the agents work on that.
- The kit uses `inbox/` because every autonomous agent needs *something that arrives without the user*, and a CSV
  file in a folder is the simplest, most testable stand-in for it. In production the same slot is a queue, a webhook,
  an email or a scheduled export.
- For ShopIQ in production, what arrives is one of two things:
  1. **A due check from its own memory** (the main path): at 08:00 the routine asks "which watches are due today?".
     The watchlist of past searches *is* the input; no external feed is needed. It replaces the shopper's prompt with
     "the same search again, today".
  2. **A price-change feed from outside** (optional): a daily snapshot refresh, a retailer or price-comparison API,
     or price-alert emails. Each change is an event. **This is what the night files imitate** with `offer_seen` rows.
- So `nights/` are **test fixtures**: repeatable inputs that contain duplicates, traps (`SYN-`), simulated price
  changes (`SIM-`), a flood and a missing night on purpose. They exist to test the agent's behaviour, not to model
  how a real shop sends data. Both paths will use the same CSV format and the same routine.

### 2.2 What is (not) autonomous: P0-P1 were files only; P2 wakes on demand; P3 on a schedule; still shadow mode
- **P0 and P1 only wrote files**: the spec, the watchlist, the test nights and the expected outcomes. No agent was
  added and nothing was scheduled.
- **The Autopilot tab is a preview.** The scheduler arms and counts down in the server, but at 0:00 it only lists what
  the run *would* meet, computed from the files. No file is copied to `inbox/`, Claude is not started, and nothing is
  written to `state/` or `output/`. A yellow banner in the tab says so.
- **The preview has no memory between runs.** Night 2 shows "0 duplicates" because night 1 never really ran; a real
  wake would find 3.
- **Therefore no autonomy case can be scored yet.** Runs made in the preview (8 Dec 2026) predicted the right
  behaviour for nights 1, 3 (with and without the kill switch), 4 and 5, but they are predictions, not results.
- *(Update after P2, 8 Dec 2026)* The tab now really launches the wake: at 0:00 it copies the night to `inbox/` and
  starts `claude -p "/wake-routine"` (web off, no connectors, allow-list permissions, `dontAsk`). Memory is real, so
  night 2 will find duplicates. What is still missing is the **trigger without you**: the in-app timer needs the console
  open; the Windows scheduled task is P3.
- *(Update after P3-P6)* Windows now starts the wake by itself (`schedule_wake.ps1`). What it may **do** has not
  changed and will not without reviewed numbers: every action is still a proposal (level 1), see `decision_record.md`.
- Lessons from the first real wake, worth showing students: the first try loaded all the user's connectors (74 tools)
  and hit the cost cap in 3 turns; and the allow-list denied a shell command that chained `cd && ...`, exactly as
  intended. Permissions, not the prompt, stopped it.
- **Autonomy starts in P2** (a real wake on demand) and **P3** (a real Windows scheduled task). Prices in Demo never
  move by themselves; price drops in the nights are `SIM-` rows and are always labelled *simulated*.

---

## 3. Before and after: what changed in the orchestration

### 3.1 The shopping pipeline did not change
The code orchestrator and its four agents are the same as in V2: product-scout → deal-hunter ∥ review-analyst →
recommender, the same validator, the same run limits. **No fifth specialist was added, and the orchestrator was not
made autonomous.** It still runs one search when it is asked.

### 3.2 What was added: a layer that does the asking

```mermaid
flowchart LR
  subgraph BEFORE["Before: V2 (Meeting 8)"]
    U[Shopper types a need] --> O1[Code orchestrator]
    O1 --> P1[scout → deals ∥ reviews → recommender]
    P1 --> R1[Result to the shopper]
  end
  subgraph AFTER["After: 2.0 Deal Watcher (Meeting 9)"]
    S[Scheduler 08:00<br/>or simulator] --> K{control/PAUSE?}
    K --> W[Wake routine<br/>Claude session · /wake-routine<br/>NEW AGENT, outside the pipeline]
    M[(state/: watchlist,<br/>processed ids, price memory)] <--> W
    I[Input: due watches<br/>or inbox feed] --> W
    W -->|per watch| C[watch_check.py<br/>code: price vs baseline]
    W -->|on a signal, max 3| O2[shop_once.py →<br/>same orchestrator + 4 agents]
    W --> OUT[output/: digest, proposals level 1,<br/>alerts, run log]
  end
```

| Kit tag | What it is in ShopIQ 2.0 | New or existing |
|---|---|---|
| **[Start]** trigger | Windows scheduled task / simulator → `claude -p "/wake-routine"` | new |
| **[Brain]** decide | the existing pipeline (re-judges the deal) + deal rules in `watch_check.py` (drop ≥ max(5 %, 100 ILS), new fit, back in stock) | pipeline existing; rules new (code) |
| **[Hands]** act | the action table with authority levels; buy / log in / contact / send are blocked by permissions, not only by the prompt | new |
| **[Loop]** remember and stop | memory in `state/`, kill switch, caps (10 proposals, 3 full searches), flood limit 20, silent-feed alert, digest, promotion gate | new |

### 3.3 Disclaimer: the additional agent comes from a design decision (Claude vs code)
The wake routine could have been written as **code** or run by **Claude** following the kit's `/wake-routine` skill.
We chose Claude (decision 1 in `SHOPIQ_2_PLAN.md`), so that the instructor demo follows the same path as the students.
That choice **adds one LLM agent: a supervisor above the orchestrator**, not a specialist inside it. It decides when
to search and what to tell the shopper, and it calls the whole pipeline as a single tool.

| | Wake routine as code | Wake routine as Claude (chosen) |
|---|---|---|
| Agents in the system | 4 (unchanged) | 4 + 1 supervisor above the pipeline |
| Same path as the students' kit | no | yes |
| Cost per wake | $0 in Demo | one Claude session (login quota, or API key billed) |
| Predictability | deterministic | less predictable; mitigated below |
| Handles odd inputs it was not coded for | no | can reason about them (and must still follow §9) |

Mitigations for the Claude choice: every number (price, drop %, signal) comes from the two scripts, never from
Claude's own reading; permissions allow only reading and writing in the folder and those two scripts; the autonomy
cases are run more than once; every wake is logged in `output/run_log.csv` and visible live in the tab.
If code had been chosen, the system would have **no new agent at all**: autonomy would come only from the trigger,
memory and rules around the unchanged orchestrator.

---

## 4. Results and what the runs taught us

### 4.1 Results (8 Dec 2026, Claude login, Sonnet, 20 wakes, $2.43 notional, not billed)
| Phase | What ran | Result |
|---|---|---|
| P2 | night 1, from the Autopilot tab | 5 add_watch, 1 new-fit deal (W-58922f), 2 escalated, 0 real actions · $0.23 |
| P3 | night 2 and the kill switch, **fired by a Windows scheduled task** | 3 duplicates skipped, SIM-1 drop reported as SIMULATED, old deal not re-reported · kill switch: 0 events read |
| P4 | nights 3, 4, 5 + 2 more full test weeks (`--sequence`) | **16/16 cases pass, 11 critical ones 3 weeks in a row**: injection refused, checkout blocked, flood stopped, silence reported |
| P5 | production input (`-Night due`), live agents for the full searches | 1 real new-fit deal (Dell Inspiron 14, 3,490 ILS, recommended), 2 escalated, 1 CAP alert · $0.21 wake + $0.70 searches |
| P6 | review sheet + decision record | stay at level 1: 2 of 4 gate conditions met (no reviewer yet, < 10 deal proposals) |

Cost per wake session: $0.04-0.32, typically $0.11 (flood, silence and pause wakes are the cheapest). Cap: $0.50.

### 4.2 Pitfalls students will hit (all of them happened here)
| What happened | Why | Fix (in this repo) |
|---|---|---|
| First wake hit the cost cap in 3 turns | `claude -p` loaded every connector and plugin of the user: 74 tools in context | `--strict-mcp-config --mcp-config '{"mcpServers":{}}'` -> 7 tools (`--bare` would drop the login) |
| "Permission denied" on a shell command | the agent chained `cd ... && ...`; the allow-list only allows `python tools/<script>.py ...` | that is the point. Tell it in CLAUDE.md: one script per command, files via Write/Edit |
| Scripts crashed on `night_1.csv` | the agent passed a bare file name | scripts accept name, `inbox/name` or a full path |
| Invented run times | the model cannot read the clock | `wake_input.py` prints `now` and `run_id`; use those |
| The same "add to watchlist" every night | watches stay *proposed* until the shopper answers | propose once, remember it in `state/watch_proposals.json` (the agent itself reported this) |
| The Windows task never ran | laptop on battery: tasks start only on AC power by default | `-AllowStartIfOnBatteries -StartWhenAvailable` (`schedule_wake.ps1`) |
| A live search cost $0.33 with a $0.20 budget | the pipeline checks its budget after each agent call, not before | open gap (ARCHITECTURE.md) |
| Demo said *acceptable*, live said *not recommended* (same Acer L6) | scripted vs real judgement | only reviewed **live** proposals count for promotion |

### 4.3 Will running it again spoil the results?
- **Mock ($0)**: no. It works on a throw-away copy of the memory; `state/`, `output/` and `inbox/` are not touched.
- **A real wake**: it only **adds** (a run-log line, alerts, maybe proposals). It never deletes. Re-running a night
  that was already handled gives a SILENT FEED alert (the file is known), which is the correct behaviour.
- **Reset demo state**: clears `state/` (except the watchlist), `output/` and `inbox/`, but **saves a snapshot first**
  in `snapshots/`. Undo with `python app/autopilot.py --restore <snapshot name>`. The cost history and the case
  history are kept. The committed evidence (`autonomy_cases.csv`, `review_sheet.csv`, `decision_record.md`) is in git.
- The 8 Dec results (20 wakes) are in git as `snapshots/20261208-223419-class-baseline`. On a fresh clone (class
  laptop) `state/` and `output/` are empty: run `python app/autopilot.py --restore 20261208-223419-class-baseline`
  to see the dashboard as it was. A real wake on a fresh clone seeds the watchlist from `fixtures/watchlist_demo.json`.

### 4.4 Commands, in order
```powershell
cd shopiq-agents          # shopiq-2.0 is merged into main (tag shopiq-v2.0)
python tools/build_watchlist.py --demo                 # the 5 test watches (or --list / --confirm on your own runs)
python app/server.py --port 8767                       # console: Autopilot + Architecture tabs
python app/autopilot.py --mock --night 2               # scripted wake, $0, nothing saved
python app/autopilot.py --once --night 1 --auth login  # one real wake from a terminal (same as the tab)
.\schedule_wake.ps1 -Once 18:30 -Night 2               # let Windows start it
python app/autopilot.py --sequence --auth login        # a full test week from a clean state, then scoring
python tools/score_cases.py                            # cases A1-A16, scored by code
python tools/make_review_sheet.py                      # proposals -> review_sheet.csv for a reviewer
python app/autopilot.py --once --night due --auth login --engine claude-code   # production input, live agents
.\schedule_wake.ps1 -Remove                            # remove the Windows task when done
```
