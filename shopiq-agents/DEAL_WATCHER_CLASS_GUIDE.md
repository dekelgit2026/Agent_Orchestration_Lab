# ShopIQ 2.0 Deal Watcher — class guide (Meeting 9, Track A)

What this is: the worked example for the **layer kit** ("make your Meeting 8 system wake up on its own"). The
instructor runs it live on ShopIQ; students repeat the same steps on their own Meeting 8 system.

Status on 8 Dec 2026, branch `shopiq-2.0`: **P0 (spec), P1 (watchlist, test nights) and P2 (real wake on demand) are
done.** The first real wake (night 1, Claude login) passed its gate: 5 watch proposals, 1 deal, 2 escalations, zero real
actions, $0.23, 57 s. **The schedule is still the in-app timer or a manual start: the Windows task is P3.** See §2.

- [1. Live demo and student instructions](#1-live-demo-and-student-instructions)
- [2. Disclaimers: the inbox, and what is (not) autonomous yet](#2-disclaimers-the-inbox-and-what-is-not-autonomous-yet)
- [3. Before and after: what changed in the orchestration](#3-before-and-after-what-changed-in-the-orchestration)

---

## 1. Live demo and student instructions

### 1.1 The story in one minute
In Meeting 8 the shopper typed a need ("light laptop for office and travel, 1,800 ILS") and four agents found the
best deal. Then the shopper forgot about it. Prices move, sales come and go, new models enter the budget.
**The Deal Watcher wakes on a schedule, re-checks past searches and tells the shopper only when something really
changed.** The question of the day: *what changes when nobody presses Run?*

### 1.2 Instructor demo script
Before class: `git switch shopiq-2.0`, then start the console for this branch:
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
| 5 | "Reset demo state", then arm the scheduler: night 1, 0:30, Claude login | Autopilot → Scheduler simulator | The timer is in the server: close the tab and it still fires. "As if I'm not there." | ready (real wake) |
| 6 | Kill switch on, night 3 | Kill switch toggle, or "Test the kill switch on this run" | The first thing a wake checks is whether it is allowed to run. | ready, not yet scored (P4) |
| 7 | Night 4 (30 rows) and night 5 (no file) | Simulator | An unattended agent must stop on a flood and shout on silence. | ready, not yet scored (P4) |
| 8 | The wake streams live: each script call, each result, the cost; then digest, proposals, draft | Live run, Dashboard | Same command as the 08:00 task (`start_wake.ps1`). Nothing is bought or sent: a "sent" message is a file. | ready (passed 8 Dec) |
| 9 | Night 2: 3 duplicates skipped, SIM-1 price drop reported as *simulated* | Dashboard, digest | "Run twice, act once." Memory decides what is new. | ready, not yet run |
| 10 | Review the proposals (agree / disagree) and read the promotion gate | Proposals, `decision_record.md` | Autonomy is earned with numbers, written before the results. | after P2 |

### 1.3 Student instructions (your own Meeting 8 system)
Follow the kit README. Do not replace your system; the kit only adds files.

| Step | You do | Gate | ShopIQ example |
|---|---|---|---|
| 0 | Copy the 3 kit skills into `.claude/skills/`, `templates/` into your folder; create `inbox`, `state`, `control`, `nights`, `output/drafts` | `/` shows `unattended-spec`, `make-nights`, `wake-routine` | `shopiq-agents/.claude/skills/`, `templates/` |
| 1 | `/unattended-spec` | approved section 9 in `spec.md` | `spec.md` §9 |
| 2 | `/make-nights <your sample data>` | `nights/` 1–4 + `autonomy_cases.csv` | `nights/`, `tools/make_nights.py`, `autonomy_cases.csv` |
| 3 | Copy night 1 to `inbox/`, run `/wake-routine` (shadow mode) | digest, proposals, state, zero real actions | `start_wake.ps1 -Night 1`; `tools/wake_input.py`, `watch_check.py`, `shop_once.py`; CLAUDE.md "Deal Watcher" |
| 4 | Make it wake by itself (local scheduled task); run night 2 | duplicates skipped, kill switch works | after P3 |
| 5 | Break it: nights 3, 4, 5 | autonomy cases scored | after P4 |
| 6 | Promote or not, with numbers | `decision_record.md` | after P6 |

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

### 2.2 What is (not) autonomous: P0-P1 were files only; P2 wakes on demand, not yet on a schedule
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
