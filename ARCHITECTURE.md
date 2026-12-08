# Agent Orchestration Lab — architecture map

Status as of **3 Dec 2026** (V2 on both systems); **§7 added 8 Dec 2026 on branch `shopiq-2.0`** (ShopIQ 2.0 Deal Watcher). This file maps every step of each orchestration to the files that
implement it, then lists what changed and what is still open.

- [1. Repository layout](#1-repository-layout)
- [2. Shared pattern (both systems)](#2-shared-pattern-both-systems)
- [3. ShopIQ — staged pipeline](#3-shopiq--staged-pipeline)
- [4. Trip planner — parallel fan-out](#4-trip-planner--parallel-fan-out)
- [5. Changes and fixes covered](#5-changes-and-fixes-covered)
- [6. Open issues and gaps](#6-open-issues-and-gaps)
- [7. ShopIQ 2.0 — Deal Watcher (unattended layer)](#7-shopiq-20--deal-watcher-unattended-layer)

---

## 1. Repository layout

```
.
├── README.md                     ← start here: clone + run on a new laptop
├── ARCHITECTURE.md               ← this file
├── README_CLASS.md               class-day checklist (Demo / live modes, costs)
├── V2_PLAN.md                    the approved V2 plan + measured results
├── REVIEW_BRIEF.md               brief given to the external reviewer (led to V2)
├── Agent_Orchestration_Claude_Master_Brief.md   instructor brief for the course
├── SKILL.md                      "agent-definition" skill used to write the agent specs
├── Agent_Definition_Three_Slides.pptx           theory slides
├── start_lab.ps1                 starts hub (8760) + Trip (8765) + ShopIQ (8766)
├── requirements.txt              only `anthropic` (Claude API engine); Demo needs stdlib only
├── .claude/launch.json           same 3 servers for the Claude desktop preview pane
├── lab-hub/index.html            switcher page: Trip / ShopIQ / side by side
├── make_class_bundle.py          builds dist/agent-orchestration-lab.zip (refuses if a key is found)
├── make_review_pack.py           builds review-pack/ for an external critique
├── review-pack/                  definitions + code + REVIEW_PACK.md as sent to the reviewer
├── shopiq-agents/                ShopIQ (shopping) — section 3
└── travel-agents-v2/             Trip planner (travel) — section 4
```

Git tags (history of both former repos is kept): `shopiq-v0.1`, `shopiq-v0.2`, `shopiq-v0.3`,
`shopiq-v1-baseline`, `travel-v1-baseline`. They come from the former stand-alone repos, so a worktree of a tag
(`git worktree add ../shopiq-v1 shopiq-v1-baseline`) has that project's files at its root.

---

## 2. Shared pattern (both systems)

**The orchestrator is code, not an LLM.** Its written contract is each project's `CLAUDE.md`; the code in
`app/orchestrator.py` implements it. Principle for V2: **code fetches and computes, the model judges.**

```mermaid
flowchart LR
    UI[Console<br/>app/static/*] -->|HTTP| SRV[app/server.py]
    SRV --> ORC[app/orchestrator.py<br/>contract: CLAUDE.md]
    ORC -->|Mission JSON| AG[app/agents.py<br/>prompt = .claude/agents/*.md<br/>+ .claude/skills/*/SKILL.md<br/>+ output contract]
    AG --> ENG{app/engines.py}
    ENG -->|Demo| D[scripted policies, $0]
    ENG -->|Claude Code| CC[claude -p + app/mcp_server.py<br/>login only, no API key]
    ENG -->|Claude API| API[anthropic SDK<br/>Haiku specialists / Sonnet judge<br/>prompt caching]
    D & CC & API --> T[app/tools.py<br/>Tier 1 fixtures/DB · Tier 2 web allowlist]
    ORC --> VAL[tools/check_*.py<br/>deterministic validator]
    ORC --> RUN[(runs/&lt;id&gt;/<br/>*.json + trace.jsonl)]
```

| Concern | File(s) | Type | Same in both labs? |
|---|---|---|---|
| HTTP server + static console | `app/server.py`, `app/static/index.html`, `app.js`, `arch.js`, `inspector.js`, `styles.css` | Python, HTML, JS, CSS | same structure |
| Orchestrator contract | `CLAUDE.md` | MD | per lab |
| Agent definitions | `.claude/agents/*.md` (frontmatter: tools, model, limits) | MD | per lab |
| Skills (how-to per agent) | `.claude/skills/<name>/SKILL.md` | MD | per lab |
| Prompt builder, output contracts, Demo policies | `app/agents.py` | Python | per lab |
| Engines (Demo / Claude Code / Claude API), `MODELS` per agent | `app/engines.py` | Python | per lab |
| MCP server exposing the lab tools to `claude -p` | `app/mcp_server.py` | Python | **identical** |
| Bank of Israel FX rates | `app/fx.py` | Python | **identical** |
| Tools + source allowlist / blocklist | `app/tools.py` | Python | per lab |
| Synthetic data (Tier 1) | `fixtures/*.json` | JSON | per lab |
| Validator (decides PASS/FAIL) | `tools/check_shop.py`, `tools/check_trip.py` | Python | per lab |
| Architecture diagram + operational gap data for the console | `app/architecture.json` | JSON | per lab |
| Regression tests (Demo engine, free) | `tests/test_v2.py` (+ `tests/test_wide.py` travel) | Python | per lab |
| Preset runner / paid smoke test | `tests/run_presets.py`, `tests/live_smoke.py` | Python | per lab |
| Secrets | `.env` (git-ignored) from `.env.example` | text | per lab |
| Run evidence | `runs/<id>/` (git-ignored) | JSON, JSONL, TXT | per lab |

Engines and models: Demo = scripted, offline, $0. Claude API = `claude-haiku-5-5` for the data/search agents,
`claude-sonnet-5-5` for the ShopIQ recommender (one line in `MODELS`, `app/engines.py`). Claude Code = your Claude
login; `ANTHROPIC_API_KEY` is stripped before every `claude -p`.

---

## 3. ShopIQ — staged pipeline

Port **8766** · folder `shopiq-agents/` · contract [`shopiq-agents/CLAUDE.md`](shopiq-agents/CLAUDE.md)

Find the best laptop / dishwasher / fridge for a need and budget from Israeli shops, with evidence. Search only.
Later stages depend on earlier ones, so a failure re-runs only the cheap last stage.

```mermaid
flowchart TD
    A[1 Intake<br/>parse must-haves] --> B{2 Feasibility gate<br/>code, $0}
    B -- "< 2 models fit" --> ASK[Ask user: continue /<br/>raise budget / relax]
    B -- ok --> C[3 product-scout<br/>stage 1]
    C --> D1[4a deal-hunter]
    C --> D2[4b review-analyst]
    D1 & D2 --> E[5 Evidence rules<br/>code]
    E --> F{6 Research needed?<br/>insufficient / stale / unrated}
    F -- yes, once --> R[named specialist<br/>web open, 3+3 shared]
    R --> G
    F -- no --> G[7 Code scores + fit-to-use]
    G --> H[8 recommender<br/>Sonnet, no tools: verdicts]
    H --> I[9 Code gates<br/>only downgrade]
    I --> J[10 Validator<br/>check_shop.py]
    J --> K{11 Route}
    K -- revise --> H
    K -- research_required --> R
    K -- accept / abstain --> L[12 Learn → SQLite<br/>13 Assemble final]
```

### Step → files

| # | Step | What happens | Files |
|---|---|---|---|
| 0 | Console | Category, need, must-haves, budget, engine, catalog (Sample / Real), fault switches, 13 presets | `app/static/index.html`, `app/static/app.js` (Mission Control + storefront), `app/static/shop.css`, `app/static/styles.css`, `app/server.py` |
| 1 | Intake | Required fields; must-haves → hard rules (`ram >= 16`, `weight between 1-1.5`); FX loaded | `app/orchestrator.py`: `intake`, `parse_must_haves` · `app/fx.py` · writes `runs/<id>/need.json` |
| 2 | Feasibility gate | Free catalog pre-check; < 2 fit → ask the user before spending; coverage hint for the scout | `app/orchestrator.py`: `feasibility_gate` · `app/db.py` |
| 3 | product-scout | 3–6 candidate models meeting every must-have; near misses; unknown spec fails a must-have | `.claude/agents/product-scout.md`, `.claude/skills/product-scout/SKILL.md`, `app/agents.py` (contract + Demo policy), `app/tools.py`: `catalog_search` · `data/shopiq.db` ← `fixtures/catalog.json` / `fixtures/catalog_real.json` · writes `scout.json` |
| 4a | deal-hunter (parallel) | Price cache first, then Zap + Israeli retailers; raw price / shipping / stock (no totals) | `.claude/agents/deal-hunter.md`, `.claude/skills/deal-hunting/SKILL.md`, `app/tools.py`: `price_cache`, `zap_compare`, `retailer_search` · `fixtures/offers.json` · writes `deals.json` |
| 4b | review-analyst (parallel) | Rating, count, reliability, use-relevant pros/cons, confidence | `.claude/agents/review-analyst.md`, `.claude/skills/review-analysis/SKILL.md`, `app/tools.py`: `review_lookup` · `fixtures/reviews.json` · writes `reviews.json` |
| 5 | Evidence rules | Evidence class per offer (`synthetic`/`snapshot`/`cache`/`live`/`estimate`); landed total recomputed; unknown shipping stays null | `app/orchestrator.py`: `normalize`, `enforce_offers`, `enforce_reviews` |
| 6 | Research step | One bounded shared web step (3 searches + 3 fetches per run) for finalists; not on the fictional Sample catalog | `app/orchestrator.py`: `research_triggers`, `research_step`, `research`, `merge_deals`, `merge_reviews` · `app/tools.py`: `WEB_SOURCES`, `AGENT_TOOLS`, `anthropic_web_tools`, `_web_fallback` · `fixtures/web_fallback.json` (Demo) · `app/engines.py`: `Ctx.fallback_open` |
| 7 | Code scoring | Price / value / rating / brand scores and fit-to-use checks in code | `app/agents.py`: `score_candidates` · `app/orchestrator.py`: `_scored` |
| 8 | recommender | Judgement only: verdict per option, fit notes, decision (accept / revise / research_required / abstain), alternatives | `.claude/agents/recommender.md`, `.claude/skills/recommendation/SKILL.md`, `app/agents.py`: `CONTRACT["recommender"]` · writes `recommendation.json` |
| 9 | Code gates | Replace scores with code values; may lower verdicts / decision, never raise | `app/orchestrator.py`: `apply_code_gates` |
| 10 | Validate | Arithmetic, evidence classes, budget (incl. "uncertain"), stock, must-haves, unsupported claims, verdict consistency | `tools/check_shop.py` · `app/orchestrator.py`: `run_check` · writes `validator_output.txt` |
| 11 | Route | revise → same agent with failing checks; research_required → named specialist (max 1 research round); max 2 rounds; run budget 8 agent calls / 40 tool calls / 180 s / $0.20 | `app/orchestrator.py`: `_pipeline`, `Run` limits, `BudgetStop`, `_check_budget` |
| 12 | Learn | Only first-hand offers cached, 6 h TTL; Demo rows kept apart from live | `app/orchestrator.py`: `learn` · `app/db.py`: `add_offer`, `offers_for` |
| 13 | Assemble | Status ladder (success only with all essential fields), picks, verdicts, red flags, manual links (Amazon / AliExpress / eBay never searched) | `app/orchestrator.py`: `_assemble`, `red_flags`, `manual_links`, `_finish` · writes `final.json`, `agent_runs.json`, `trace.jsonl` |
| — | Single-agent baseline | Same tools and contract, one agent | `.claude/agents/shop-solo.md` · `app/orchestrator.py`: `solo` |
| — | Inspector / Architecture views | Replay of every step, tool call, model turn, cost with/without cache | `app/static/inspector.js`, `app/static/arch.js`, `app/architecture.json` |
| — | Real catalog builder (hand-run, paid) | Reads public Zap model pages (robots.txt respected) → snapshot | `tools/build_catalog.py` → `fixtures/catalog_real.json` |
| — | Tests | 22 regression tests; presets; paid smoke | `tests/test_v2.py`, `tests/run_presets.py`, `tests/live_smoke.py` |

---

## 4. Trip planner — parallel fan-out

Port **8765** · folder `travel-agents-v2/` · contract [`travel-agents-v2/CLAUDE.md`](travel-agents-v2/CLAUDE.md) ·
design notes [`BLUEPRINT.md`](travel-agents-v2/BLUEPRINT.md)

One trip request in, one validated flight + hotel (+ activities) plan out. The specialists are independent, so they
run in parallel; the area guide is the one sequential step because it needs the chosen hotel.

```mermaid
flowchart TD
    A[1 Intake<br/>required fields] --> P[2 Resolve places<br/>Rome → ROM FCO/CIA]
    P --> COV[3 Coverage check<br/>uncovered → web from 1st call]
    COV --> DEF[4 Defaults + plan<br/>activities optional]
    DEF --> S[5 Budget split<br/>40/40/20 or 50/50]
    S --> F[flight-searcher]
    S --> H[hotel-searcher]
    S --> AC[activity-planner]
    F & H & AC --> RI{6 Nothing fits?<br/>one research call}
    RI --> E[7 Evidence + totals + FX<br/>code]
    E --> CB[8 Combinations<br/>flight × hotel in code]
    CB --> TR[9 Trim activities<br/>to usable time]
    TR --> V[10 Validator<br/>check_trip.py]
    V -- FAIL --> RD[11 Re-delegate failing agent<br/>or reallocate budget, max 2]
    RD --> E
    V -- PASS / stop --> AG[12 area-guide<br/>sequential, optional]
    AG --> FIN[13 Assemble final plan]
```

### Step → files

| # | Step | What happens | Files |
|---|---|---|---|
| 0 | Console | Mission form, 11 presets (T1–T11), fault switches, engine, web mode Lean / Wide | `app/static/index.html`, `app/static/app.js`, `app/static/styles.css`, `app/server.py`, `start.ps1` |
| 1 | Intake | Required: origin, destination, dates, travellers, budget, currency; missing → ask once | `app/orchestrator.py`: `intake` · `contracts/mission.md` |
| 2 | Resolve places | City / airport / metro text → metro + airports: built-in table → one small Haiku call (live) → question with suggestions | `app/places.py`: `resolve`, `TABLE`, `llm_resolver` · `app/orchestrator.py`: `resolve_places` |
| 3 | Coverage | Lab connectors cover TLV–ATH only; uncovered → those specialists get the web from the first call | `app/tools.py`: `coverage` · `app/orchestrator.py`: `orchestrate` |
| 4 | Defaults + plan | max_stops 1, pace relaxed; activity-planner skipped for "flight + hotel only" notes or uncovered city | `app/orchestrator.py`: `apply_defaults`, `write_trip` → `runs/<id>/trip.json` |
| 5 | Budget split + fan-out | 40/40/20 (50/50 without activities); 3 specialists in parallel | `app/orchestrator.py`: `SPLIT`, `mission_for`, `_pipeline`, `_call_agent` |
| 5a | flight-searcher | Both connectors; times, price per person, original currency; top 3 | `.claude/agents/flight-searcher.md`, `.claude/skills/flight-search/SKILL.md`, `app/tools.py`: `search_flights` · `fixtures/flights.json` · `specs/flight-searcher.canvas.md`, `tests/flight-searcher-cases.md` · writes `flight.json` |
| 5b | hotel-searcher | Nightly × nights × rooms (code totals); no Booking.com-supplied listings (opt-in only in wide mode) | `.claude/agents/hotel-searcher.md`, `.claude/skills/hotel-search/SKILL.md`, `app/tools.py`: `search_hotels` · `fixtures/hotels.json` · writes `hotel.json` |
| 5c | activity-planner (optional) | 5 approved sources (wide mode: tourism / events sites); max 3 per day; unpriced = estimate | `.claude/agents/activity-planner.md`, `.claude/skills/activity-search/SKILL.md`, `app/tools.py`: `TOURISM`, `WEB_SOURCES_WIDE` · `fixtures/activities.json` · writes `activities.json` |
| 6 | Research when nothing fits | One web-only research call with a target price; other-date prices kept as `reference_prices` | `app/orchestrator.py`: `research_insufficient` · `app/tools.py`: `WEB_SOURCES`, `web_sources`, `domain_allowed`, `anthropic_web_tools` · `app/engines.py`: `Ctx.web_allowed` · `fixtures/web_fallback.json` (Demo) |
| 7 | Evidence, totals, FX | Evidence class (`synthetic`/`live`/`estimate`); per-person × travellers, nightly × nights; FX with BoI rates | `app/orchestrator.py`: `enforce`, `_convert`, `_spend` · `app/fx.py` |
| 8 | Combinations | Every flight × hotel pair (top 3 each): stops, budget shares, check-in vs arrival, usable hours, late/early flags; none viable → "no viable plan" + fix | `app/orchestrator.py`: `evaluate_combinations`, `leg_times`, `apply_quality_policy` |
| 9 | Trim activities | Remove activities outside usable time (code, no re-delegation) | `app/orchestrator.py`: `trim_activities` |
| 10 | Validate | Budget, dates, stops, party, budget shares, arithmetic, evidence, check-in vs arrival | `tools/check_trip.py` · `app/orchestrator.py`: `run_check` · samples `runs/sample-pass/`, `runs/sample-fail/` |
| 11 | Re-delegate | Only the failing agent, failing check named, or reallocate unused budget; no re-delegation of an agent that already researched; max 2 rounds, 12 calls; run budget 10 agent calls / 50 tool calls / 240 s / $0.25 (wide: 16+16 web, 80 tools, 420 s) | `app/orchestrator.py`: `decide_redelegation`, `LIMITS`, `MAX_ROUNDS`, `_check_budget`, `BudgetStop` |
| 12 | area-guide | Sequential, after the hotel is chosen; failure never blocks the plan | `.claude/agents/area-guide.md`, `.claude/skills/area-guide/SKILL.md`, `app/orchestrator.py`: `area_followup` · `fixtures/nearby.json` |
| 13 | Assemble | Plan, ≤ 2 alternatives each, red flags, manual links (Airbnb never searched), 10-line summary | `app/orchestrator.py`: `_assemble`, `_alternatives`, `red_flags`, `_suggest`, `manual_links`, `_finish` · `contracts/final.md`, `contracts/result.md` · writes `final.json`, `agent_runs.json`, `trace.jsonl` |
| — | Single-agent baseline | Same job, one agent | `.claude/agents/trip-solo.md` · `app/orchestrator.py`: `solo` · `docs/scorecard.md` |
| — | Inspector / Architecture views | Step replay, health, operational gap analysis | `app/static/inspector.js`, `app/static/arch.js`, `app/architecture.json` |
| — | Tests | 31 regression tests (Demo); presets; paid smoke | `tests/test_v2.py`, `tests/test_wide.py`, `tests/run_presets.py`, `tests/live_smoke.py`, `tests/orchestration-cases.md` |
| — | Notes | Running the same flow in n8n | `docs/n8n.md` |

---

## 5. Changes and fixes covered

### Timeline

```mermaid
timeline
    title Agent Orchestration Lab - 2 to 3 Dec 2026
    section ShopIQ
        v0.1 : pipeline + SQLite cache + validator
        v0.2 : storefront console, product images, lab hub
        v0.3 : real Zap catalog snapshot with photos
        v1-baseline : storefront fixes, reason must match data
        V2 : evidence, feasibility gate, research, judgement, routing, run budget
        V2.1 : real laptops 7 → 12, Claude Code login only
    section Trip planner
        v1-baseline : flat fan-out + validator + re-delegation
        V2 : place resolver, coverage, evidence, combinations, run budget
        V2.1 : research when nothing fits, no churn after research
        V2.2 : wide web mode, login-only engine, activities brief fix
```

### Brief change chart

| # | System | Change / fix | Kind | Commit |
|---|---|---|---|---|
| 1 | ShopIQ | Pipeline scout → deals ∥ reviews → recommender, SQLite price cache, validator | feature | `70174fd` |
| 2 | ShopIQ | Skip the recommender when no in-stock offer has a known price (found live) | **fix** | `47cfc7b` |
| 3 | ShopIQ | Real catalog snapshot from Zap (22 models, real photos); sites that block the crawler dropped | feature | `bf0c42c` |
| 4 | ShopIQ | Recommender reason must match the data (no "rated" claim for an unrated pick); validator check | **fix** | `7d39b1e` |
| 5 | ShopIQ | Storefront never shows a stale result; run strip on every result | **fix** | `890a1d7` |
| 6 | Both | Evidence classes assigned by code; unknown shipping/stops never become 0; totals and FX in code | **fix** (integrity) | `b75873c`, `c01d011` |
| 7 | ShopIQ | Free feasibility gate: < 2 models fit → ask before spending ($0) | feature | `b75873c` |
| 8 | Both | Web tier opens on evidence (empty / insufficient / stale / unrated), not only on errors | **fix** (Rome never searched in V1) | `b75873c`, `c01d011`, `e3a141e` |
| 9 | ShopIQ | Recommender judges (verdicts, may abstain, alternatives); code scores; code gates only downgrade | feature | `b75873c` |
| 10 | Both | Run budget (calls, tools, wall clock, $ cap); Haiku for data agents | feature (cost) | `b75873c`, `c01d011` |
| 11 | Both | Haiku breaks long JSON → one repair turn, then code salvage from tool results | **fix** | `b75873c`, `c01d011` |
| 12 | Both | A model calling a tool that was not offered → runtime executes only offered tools | **fix** | `b75873c`, `c01d011` |
| 13 | ShopIQ | Haiku copied one model's price onto another → labelled `estimate`, never eligible | **fix** | `b75873c` |
| 14 | ShopIQ | No live web research on the fictional Sample catalog | **fix** | `b75873c` |
| 15 | Travel | Place resolver: "Rome" left agents asking for an airport code | **fix** | `c01d011` |
| 16 | Travel | Flight × hotel combinations, usable time, "no viable plan" + fix | feature | `c01d011` |
| 17 | Travel | Other-date prices kept as reference prices, never as the plan | feature | `e3a141e` |
| 18 | Travel | No re-delegation of an agent that already researched; no churn after research | **fix** | `1bd1965` |
| 19 | ShopIQ | Real laptops 7 → 12 (budget models) via `build_catalog.py --wide` (~$1.00) | data | `fd0e749` |
| 20 | Both | Claude Code engine: login only, `ANTHROPIC_API_KEY` never passed to `claude -p` (V1 billed the key) | **fix** (cost) | `58065da`, `20e0cfa` |
| 21 | Travel | Wide web mode: per-agent web budgets, wider allowlists, Booking/Agoda opt-in only | feature | `20e0cfa` |
| 22 | Travel | A run limit during the optional area-guide no longer crashes the run | **fix** | `20e0cfa` |
| 23 | Travel | Wide mode: activity-planner was sent the hotel brief; generic "typical rate" listings became hotel options | **fix** | `a892154` |
| 24 | Repo | Two separate git repos merged into one GitHub-ready monorepo (history and tags kept) | ops | this commit |

Measured: ShopIQ live run $0.03–0.07 (V1 ≈ $0.11); Travel Athens $0.01, Rome with web research ≈ $0.05.
Tests: ShopIQ 22, Travel 31, all pass on the Demo engine (3 Dec 2026).

---

## 6. Open issues and gaps

### Product quality (next to work on)

| # | System | Issue | Evidence / note | Suggested next step |
|---|---|---|---|---|
| G1 | Travel | **Hotel web search is weak**: live runs mostly return typical / "from" prices, rarely a specific hotel for the dates | user's live tests, 3 Dec | better hotel sources and queries in `hotel-searcher.md` / `hotel-search` skill and `WEB_SOURCES_WIDE` |
| G2 | Travel | Wide-mode runs take 1.5–3 min | accepted for hard tasks | stream partial results; lower per-agent budgets |
| G3 | Travel | Activities-brief fix (`a892154`) not yet checked in a live run | Demo tests only | one live wide run, Rome |
| G4 | Both | **Evaluation not built** (V2_PLAN §5): V1 vs V2 and single vs multi, `eval/run_eval.py`, `eval/REPORT.md` | acceptance criterion 7 open | build eval, ≈ $3–6 live spend |
| G5 | ShopIQ | Real snapshot has 12 laptops; plan target ≥ 40 | Zap search rarely returns model pages; ~$1 spent | hand-run refresh from category pages (`refresh_snapshot.py`, not built) |
| G6 | Travel | Tier-1 "connectors" are fixtures for TLV–ATH only; real Expedia / eDreams are claude.ai connectors, not callable from the standalone app | by design for the lab | swap `app/tools.py` for real APIs |
| G7 | Both | Automated-access terms of the Israeli retail / travel sites not verified | noted in READMEs | check before any public use |
| G8 | Travel | Optional "trip-reviewer" LLM judge experiment not run | off by default | only if the evaluation justifies it |

### Documentation drift

| # | Where | Gap |
|---|---|---|
| D1 | `*/app/architecture.json` (local view) | Some node descriptions still describe V1 (e.g. "web unlocked only after every connector failed", recommender "rubric") |
| D2 | `travel-agents-v2/README.md` | Says 29 tests; there are 31. Older "v2 kit / step 1" sections are historical |
| D3 | `review-pack/` | Snapshot of V1 sent to the reviewer; not regenerated for V2 |

### Deployment (from each console's Operational view)

| Area | Today | Needed to host it |
|---|---|---|
| Front end | localhost console, polling, English | HTTPS hosting, streaming, mobile, Hebrew / RTL (ShopIQ) |
| Accounts | none | sign-in, per-user history, saved searches / alerts |
| Abuse / spend | run caps per run only | per-user rate limits and daily spend quotas (gateway) |
| Jobs | threads in the web process | durable queue + workers; resume from the failed stage |
| Secrets | `.env` per folder | secrets manager |
| Guardrails | prompt rules + injection flagging, read-only tools | code-level sanitising, structured outputs, red-team set in CI |
| Validator | deterministic checks | price re-check before display, evidence freshness |
| Code reuse | `fx.py`, `mcp_server.py` duplicated in both labs | one shared package if the labs merge further |

---

## 7. ShopIQ 2.0 — Deal Watcher (unattended layer)

Branch `shopiq-2.0`. Built with the layer kit (`unattended-spec`, `make-nights`, `wake-routine`). The V2 pipeline of
§3 is **unchanged**; 2.0 adds a trigger, **one supervisor agent above the pipeline** (a Claude session running
`/wake-routine`), code checks, and memory. Full story for class: `shopiq-agents/DEAL_WATCHER_CLASS_GUIDE.md`;
in the console: Architecture → Local / Operational × Before / After.

### Step → files
| Step | What happens | Files |
|---|---|---|
| Trigger | in-app timer, Windows task, or a terminal | `app/autopilot.py` (`arm`, `launch`, `--once`, `--sequence`), `start_wake.ps1`, `schedule_wake.ps1` |
| Input | due checks from the watchlist (production) or a test night | `tools/build_watchlist.py` (`--due`, `--demo`), `nights/night_1-4.csv`, `nights/NIGHTS.md`, `inbox/` |
| Permissions | allow-list, `dontAsk`, web off, no MCP, $0.50 cap | `app/autopilot.py: wake_cmd()` |
| 0. Kill switch | `control/PAUSE` -> log and stop | `control/`, Autopilot Kill switch button |
| 1-3. Memory, input checks | flood > 20, duplicates, quarantine, blocked rows | `tools/wake_input.py`, `app/watcher.py: triage()`, `state/processed_*.json` |
| 4. Decide per watch | deal rules (drop ≥ max(5 %, 100 ILS), new fit, needs human, refresh) | `tools/watch_check.py`, `app/watcher.py: evaluate()`, `state/price_memory.json`, `state/watch_proposals.json` |
| 4. Re-judge | the unchanged pipeline once per signal, max 3 per wake | `tools/shop_once.py` -> `app/orchestrator.py` (§3), `state/reported_deals.json`, `state/refreshes.json`, `state/wake_counters.json` |
| 5-6. Act and record | level-1 proposals, drafts as files, digest, alerts, run log | `output/proposed_actions.csv`, `output/drafts/`, `output/digest_*.md`, `output/alerts.md`, `output/run_log.csv`, `output/wake_costs.csv` |
| Rules for the agent | | `shopiq-agents/CLAUDE.md` ("Deal Watcher"), `.claude/skills/wake-routine/SKILL.md`, `spec.md` §9 |
| Test and decide | cases scored by code, review sheet, decision | `tools/score_cases.py`, `autonomy_cases.csv`, `tools/make_review_sheet.py`, `review_sheet.csv`, `decision_record.md`, `tests/test_watcher.py` |
| Console | dashboard, simulator, live stream | `app/static/autopilot.{js,css}`, `app/static/arch.js`, `app/architecture.json` (`watcher`, `operational2`) |

### Results (8 Dec 2026)
20 wakes on the Claude login: night 2 and the kill switch fired by a Windows task; 16/16 autonomy cases pass, the
11 critical ones 3 test weeks in a row; one live wake on due checks found a real deal. Wake session $0.04-0.32
(cap $0.50). Decision: stay in shadow mode (no reviewer yet, < 10 deal proposals per action).

### 2.0 gaps
| # | Issue | Evidence | Next step |
|---|---|---|---|
| W1 | **Two price memories**: pipeline SQLite cache (TTL) and `state/price_memory.json` (no TTL) | design, §7 After view | one store (Operational After: "Watch state") |
| W2 | Pipeline run budget checked **after** the spend | live refresh search: $0.33 with a $0.20 budget (P5) | check the estimate before each agent call |
| W3 | Demo and live judge the same model differently (Acer L6: acceptable vs not recommended) | P2-P4 vs P5 | promote only on reviewed live proposals |
| W4 | No reviewer has filled `review_sheet.csv` | P6 | someone who did not build it reviews ≥ 10 live `report_deal` |
| W5 | The trigger lives on one laptop (logged on, power settings) | P3: task skipped on battery until fixed | hosted scheduler (Operational After) |
| W6 | Night fixtures are dated in the future; dates from inputs leaked into state once | P5 | state dates now use the real clock; fixtures kept as they are |
| W7 | `ask_shopper` / `needs_human` / `escalate` action names vary between wakes | proposals CSV | fixed: vocabulary listed in CLAUDE.md (8 Dec); confirm on the next wakes |
