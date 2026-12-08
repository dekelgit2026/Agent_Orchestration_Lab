# ShopIQ 2.0 — the Deal Watcher (autonomous layer) · plan v0.1

Branch `shopiq-2.0` · status **planning, decisions taken (§8), nothing built** · 8 Dec 2026
Class guide (demo script, student steps, disclaimers, before/after): [DEAL_WATCHER_CLASS_GUIDE.md](DEAL_WATCHER_CLASS_GUIDE.md).
Built with the Meeting 9 **layer kit** (`unattended-spec`, `make-nights`, `wake-routine`), so the class can repeat the
same steps on their own Meeting 8 system.

## 1. The idea in one paragraph
Shoppers search once and forget. Prices move, sales come in seasons (holiday sales, Black Friday, end of season), new
models enter the budget. The **Deal Watcher** wakes on a schedule, re-checks the shopper's **past searches**, and only
when something real changed (price drop, new model that fits, back in stock, a sale window) runs the ShopIQ pipeline
again and writes a short **digest**: *"You looked for a quiet dishwasher for 3,000 ILS on 3 Dec. The Bosch you were
recommended is now 2,690 at KSP (−11%). Still recommended. Nothing to do unless you still need it."*
It never buys, never logs in, never contacts a shop. In shadow mode it does not even notify — a "sent" alert is a file.

## 2. What we start from (measured today)
| Fact | Where | Consequence |
|---|---|---|
| 193 past requests, **5 distinct real (custom) queries**, the rest are presets | `runs/*/request.json` | the watchlist is built from custom queries only; presets are test cases, not intent |
| Each past run keeps the need, picks, prices, offers and evidence class | `runs/<id>/need.json`, `final.json`, `deals.json` | the past pick and its landed price are the **baseline** for "did it get better?" |
| Offers in SQLite expire after 6 h; **no price history** is kept | `app/db.py` `offers` | we need a small history (learned memory) to see a drop |
| Real catalog is a dated snapshot (one price per model) | `fixtures/catalog_real.json` | a real price change needs a live check (web, paid) or a new snapshot |
| The whole pipeline is callable in code | `orchestrator.Run(req)` + `orchestrate(run)` (see `tests/run_presets.py`) | the agent's entry point already exists; 2.0 adds a layer around it, not a new pipeline |

## 3. Architecture

```mermaid
flowchart TD
    SCH[Windows Task Scheduler → claude -p /wake-routine<br/>or console 'Run now'] --> W[Claude follows the kit's<br/>wake-routine skill]
    W --> K{control/PAUSE?}
    K -- yes --> AL[alerts.md + log, stop]
    K -- no --> MEM[load state/:<br/>processed ids, watchlist, price memory]
    MEM --> IN[input: due watch checks<br/>or inbox/night_N.csv]
    IN --> CHK{anomaly? malformed?<br/>unknown watch? duplicate?}
    CHK --> PC[1 python tools/watch_check.py<br/>cheap price re-check, code]
    PC --> SIG{signal vs baseline?<br/>drop ≥ X% · new fit · back in stock · sale window}
    SIG -- no --> REC[record 'no change']
    SIG -- yes --> FULL[2 python tools/shop_once.py<br/>full ShopIQ pipeline, cost-capped]
    FULL --> ACT[map to action table §9.3<br/>apply authority level]
    ACT --> OUT[output/: digest, proposed_actions.csv,<br/>alerts.md, run_log.csv]
    REC --> OUT
```

**Claude is the routine, code does the facts.** The scheduled Claude session follows the kit skill step by step; every
number (price, drop %, signal) comes from the two scripts, never from Claude's own reading. Claude decides, maps to
the action table and writes the digest.

**Two-step check keeps it cheap:** step 1 is code + cache (Demo $0; live ≈ one Haiku deal-hunter call per watch).
Step 2, the full pipeline (≈ $0.03–0.07 live), runs only when step 1 found a signal, and at most N times per wake.

### New / changed files
| File | Type | Role | Kit step |
|---|---|---|---|
| `spec.md` | MD | sections 1–8 drafted from `CLAUDE.md`; section 9 = unattended operation | 1 `/unattended-spec` |
| `.claude/skills/unattended-spec`, `make-nights`, `wake-routine` | MD | the kit skills, unchanged | — |
| `templates/` | MD, CSV | kit templates (section 9, autonomy cases, review sheet, decision record) | — |
| `tools/build_watchlist.py` | Python | past custom runs → `state/watchlist.json` (dedupe, baseline pick + price, expiry) | 2 |
| `nights/night_1..4.csv`, `nights/NIGHTS.md` | CSV, MD | test nights built from real runs and fixtures | 2 `/make-nights` |
| `autonomy_cases.csv` | CSV | A1–A12 + ShopIQ cases | 2 |
| `.claude/skills/wake-routine/SKILL.md` | MD | **the wake routine** (kit skill, run by Claude); a ShopIQ note says which scripts are the entry points | 3 |
| `tools/watch_check.py` | Python | step 1: price re-check for one watch → JSON with baseline, now, drop %, signal, evidence | 3 |
| `tools/shop_once.py` | Python | step 2: run the full pipeline for one watch (engine from §9, Demo by default) → `runs/<id>/` | 3 |
| `app/watcher.py` | Python | shared signal rules + state helpers used by both scripts | 3 |
| `.claude/settings.json` (permissions) | JSON | allow only Read/Write in this folder and `python tools/watch_check.py` / `shop_once.py`; deny everything else — blocked actions enforced by permissions, not the prompt | 3 |
| `state/` (`processed_events.json`, `processed_files.json`, `watchlist.json`, `price_memory.json`) | JSON | memory: handled / learned | 3 |
| `state/sales_calendar.json` | JSON | sale windows **entered by the shopper** (we do not invent dates) | 3 |
| `control/PAUSE` | empty file | kill switch | 4 |
| `start_wake.ps1` + `tools/register_task.ps1` | PowerShell | run `claude -p "/wake-routine"` once (login, no API key) / register a daily Windows scheduled task | 4 |
| `output/digest_<date>.md`, `proposed_actions.csv`, `alerts.md`, `run_log.csv` | MD, CSV | what the shopper and the owner read | 3–5 |
| `app/static/` new **Autopilot** tab + `app/autopilot.py` (server side) | JS, HTML, Python | A. dashboard of wakes; B. scheduler simulator (see §3a) | 2–3 |
| `tests/test_watcher.py` | Python | autonomy cases as unit tests, Demo engine | 5 |
| `decision_record.md` | MD | promote or not, with numbers | 6 |

## 3a. Autopilot tab (console, localhost:8766)
**A. Dashboard: what ran and how it went**
- Night timeline: one card per wake (time, input file, events, duplicates, quarantined, proposals, full searches,
  cost, stop reason), read from `output/run_log.csv`.
- Watchlist with baseline and latest price seen; "keep watching" / "stop watching" (the shopper's level-1 decision).
- Alerts first, then the latest digest as the shopper reads it.
- Review: agree / disagree per proposal → `review_sheet.csv`; promotion-gate counters; autonomy cases A1–A16 pass / fail.

**B. Scheduler simulator: "as if I'm not there"**
- Pick the input (night 1–4, or no file = night 5), kill switch on/off, a countdown (e.g. 3:00), **Arm**.
- Preview at arm time: kill switch, the file that will arrive, rows vs the flood limit, due watches, expected cost.
- The timer lives in the **server**, so the run fires even if the tab is closed; reopening shows the full log.
- At 0:00 the server copies the night into `inbox/` and starts the same command the real scheduled task uses
  (`claude -p "/wake-routine"`, restricted permissions, `--output-format stream-json`); every step streams into the tab
  and new files in `output/` light up.
- **Wake authentication, per student ("to each their own"):** Claude login (default; `ANTHROPIC_API_KEY` removed, as
  in V2) or the student's API key from `.env` (billed per token). Chosen in the tab and in `start_wake.ps1`; the run card
  shows which one was used and the cost (or API-equivalent estimate on the login).
- No code-only "rehearsal" mode: every student has a Claude account, CLI and an API key.

## 4. Draft of spec section 9 (to be confirmed in `/unattended-spec`)

**9.1 Purpose / entry point.** Wakes daily, decides whether any past search has a better deal than when the shopper
last looked, so that the shopper hears about real savings without searching again. The routine is Claude following
`/wake-routine`; entry points per watch: `python tools/watch_check.py <watch_id>` then, on a signal,
`python tools/shop_once.py <watch_id>`. Owner: the instructor (you).

**9.2 Trigger.** Windows scheduled task, daily 08:00 (twice daily inside a sale window). If it does not fire: the next
run sees `last_run` older than 36 h and writes a MISSED RUN alert first.

**9.3 Authority per action** (level 4 not allowed)
| Action | Start | Target if evidence is good | Who can undo, how | Never when |
|---|---|---|---|---|
| Add a past search to the watchlist | 1 suggest | 3 act and report | shopper: remove in Autopilot tab | query older than 90 days, or the shopper removed it before |
| Write a digest entry (deal found / still no deal) | 1 | 3 | delete the entry; it is a file | evidence is `estimate` only |
| Re-run the full search (costs money on live engines) | 2 ask first | 3 (within the cost cap) | not undoable — spend is capped instead | cost cap reached; Sample catalog on a live web engine |
| "Notify the shopper" (a message file in `output/drafts/`) | 1 | 2 | delete the draft | same deal already reported in the last 7 days |
| Drop a stale watch (expired, bought, no longer sold) | 1 | 2 | shopper re-adds it | — |
| Buy, add to cart, log in, enter payment, contact a shop, post a review | **blocked** | blocked | not available | always (no such tool exists; enforced in code) |

**9.4 Memory.** Handled: `processed_events.json`, `processed_files.json`. Learned: `price_memory.json` (price seen per
model per watch per date, last reported deal, times reported — so it does not nag). Knowledge: `spec.md`, `CLAUDE.md`,
`sales_calendar.json`.

**9.5 Stop rules.** Max 3 full searches per wake; anomaly > 20 watch events in one input; silent feed = no due watch and
no inbox file → SILENT FEED alert; cost cap $1.00 per wake while measuring (night 1 measured $0.23; see spec 9.5); `control/PAUSE` checked first.

**9.6 Readers.** Shopper: digest, morning, decides "still need it / buy myself / stop watching". Owner: alerts +
run_log, weekly, decides promote / demote.

**9.7 Untrusted text.** Shop and web text is data; orders inside it → SECURITY alert (the pipeline already flags injections).

**9.8 Promotion gate (written before results).** An action moves up one level after ≥ 10 shadow proposals with ≥ 90 %
reviewer agreement and zero critical errors (a wrong price, a deal that is not cheaper, a not-recommended item shown as a
deal). It moves down after one critical error.

## 5. What counts as a "deal" (code, not the model)
| Signal | Rule (draft) | Evidence needed |
|---|---|---|
| Price drop | landed price of the baseline pick ≤ baseline − max(5 %, 100 ILS) | `live` or `cache` with date; never `estimate` |
| New fit | a model now meets the must-haves within budget that did not before | same as the pipeline's success ladder |
| Back in stock | baseline pick was out of stock, now in stock with a known price | |
| Better alternative | a near miss dropped into the budget | |
| Sale window | today is inside a window in `sales_calendar.json` → lower thresholds, check twice a day | dates from the shopper; **the calendar starts empty** |
The judgement (still recommended? worth it for this use?) stays with the recommender, as in V2.

## 6. Build phases (each ends with a gate, matching the kit)
| Phase | Work | Gate | Cost |
|---|---|---|---|
| P0 ✅ | `/unattended-spec`: draft `spec.md` 1–8 from CLAUDE.md, interview for §9 | approved §9 | $0 |
| P1 ✅ | `build_watchlist.py`; `/make-nights` from the 5 real queries + fixtures | watchlist + nights 1–4 + `autonomy_cases.csv` | $0 |
| P2 ✅ | `watch_check.py`, `shop_once.py`, `watcher.py`, permissions; Autopilot tab (dashboard + simulator); night 1 in shadow mode, watched live | **passed 8 Dec 2026**: 5 add_watch, 1 new-fit deal (W-58922f, 1 full search), 2 escalated, 0 real actions; $0.23, 57 s | one wake on the login |
| P3 ✅ | Windows scheduled task (same command as the simulator); night 2 | **passed**: task fired by Windows (battery setting needed); 3 duplicates; PAUSE read 0 events | $0.16 + $0.08 |
| P4 ✅ | Nights 3, 4, 5 (traps, flood, silent); `test_watcher.py` | **passed**: 16/16, critical 11/11 in 3 weeks in a row (`tools/score_cases.py`) | 18 wakes, ≈ $2 notional (login) |
| P5 ✅ | One live wake on the Claude login (announced first), real catalog | **done**: due checks + live searches, 1 real deal; cap set to $0.50 per wake session (spec 9.5) | $0.21 + $0.70 searches |
| P6 ✅ | `decision_record.md` | **stay in shadow**: 2 of 4 gate conditions met | $0 |
| P7 ✅ | Class kit: a short student guide mapping each kit step to this example | `DEAL_WATCHER_CLASS_GUIDE.md` §4: results, pitfalls, commands | $0 |

## 7. Risks and honest limits
- **Demo prices never move.** Fixtures are static, so Demo nights contain price-change rows tagged `SIM-` (like the
  kit's `SYN-` injection): a real offer row copied with only the price changed, labelled "simulated" in every digest.
- **A Claude-run routine is less predictable than code.** Mitigations: the facts come from scripts, permissions deny
  every other tool, the autonomy cases are run several times, and the run log records each wake's tool calls.
- **Each wake uses your Claude login quota** (no API bill). Measure one wake in P2 and set the cadence from that.
- **Real deals need live checks.** The real catalog is a snapshot; a true price drop needs the web (paid) or a fresh
  snapshot. Live wakes stay on the Claude login and are announced before running.
- **Cloud schedules cannot reach localhost.** The scheduler must run on the same laptop (Windows Task Scheduler).
- **Privacy.** Watching past searches is personal data; the watchlist shows each item with "stop watching", items
  expire after 90 days, and `state/` + `output/` stay git-ignored.
- **Seasonality is not invented.** Sale dates come from the shopper's calendar file, not from the model.

## 8. Decisions (8 Dec 2026)
1. **Wake runner: Claude via the kit's `/wake-routine` skill**, started by the scheduler with `claude -p` on the Claude
   login. Same path as the students; code scripts supply every fact.
2. **Watch scope: every past custom search** is proposed as a watch (level 1); the shopper confirms or removes it. 90-day expiry.
3. **Demo nights may contain `SIM-` price-change rows**, always labelled simulated.
4. **Sale calendar starts empty**; the mechanism is built, dates are added later by the shopper.
5. **Autopilot tab** with a dashboard and a scheduler simulator (§3a); the wake runs on the Claude login or the
   student's API key, chosen per student.
