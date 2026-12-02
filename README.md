# travel-agents

## V2 (V1 = git tag `v1-baseline`)
**Code fetches and computes; the model searches and copies.** The contract is in [CLAUDE.md](CLAUDE.md).
- **City names work:** "Rome", "rome, italy", "FCO" or "רומא" all resolve in code to ROM (FCO, CIA). An unknown name
  gets one question with suggestions ("did you mean Barcelona?").
- **Coverage known up front:** an uncovered route or city (anything but TLV–ATH in this lab) gets web-only research from
  the first call. Prices seen for other dates are shown as nearby-date reference prices, never as the plan.
- **Evidence and arithmetic in code:** each price is `synthetic`, `live` or `estimate`. Code computes the totals and
  converts currencies with the official rates.
- **Flight × hotel combinations in code:** for every pair, code checks max stops, budget shares, check-in against the
  arrival (overnight arrivals included), and usable hours at the destination. The best viable pair becomes the plan;
  if none is viable, the result says "no viable plan" and what would fix it. Activities outside the usable time are removed.
- **Run budget:** 10 agent calls, 50 tool calls, 240 s, $0.25. Specialists run on Haiku. Live runs measured on
  3 Dec 2026: Athens $0.01, Rome (web research) $0.05.
- **Web modes:** Lean (the class default) or Wide, chosen in Mission Control or with `TRAVEL_WEB_MODE`. In wide mode each
  specialist, including the activity-planner (official tourism / events sites), gets its own web budget.
- **The Claude Code engine uses your Claude login only:** the API key from `.env` is removed for it.
```
python -m unittest discover -s tests     # 29 regression tests, Demo engine, free
python tests/run_presets.py              # every preset, one line each
```

## v3 - local runnable console (start here)
```
cd travel-agents-v2
python app/server.py          # or: .\start.ps1   -> opens http://localhost:8765
```
Python 3.10+, stdlib only (`pip install anthropic` only for the Claude API engine).

What runs:
- `app/orchestrator.py` - the CLAUDE.md workflow in code: intake -> 40/40/20 split -> parallel fan-out ->
  `tools/check_trip.py` -> re-delegate only the failing agent (or reallocate unused budget) -> assemble. Limits enforced in code.
- `app/agents.py` - agent prompts are built from `.claude/agents/*.md` + `.claude/skills/*` + an output contract matching check_trip.py.
- `app/tools.py` + `fixtures/` - read-only fixture stand-ins for the Expedia/eDreams connectors and 5 activity sources
  (synthetic data, includes injection text, price disagreements, a Booking.com listing, a seasonal activity).
- Engines: **Demo** (scripted agents, no model - verifies orchestration for free), **Claude Code** (your login, tools served by
  `app/mcp_server.py`), **Claude API** (`ANTHROPIC_API_KEY`, model claude-sonnet-5-5).
- Console views: **Mission Control** (run + result), **Architecture** (Local diagram with live/replayed flow; Operational
  view = gap analysis of what is missing to ship, from `app/architecture.json`), **Run Inspector** (every step, each agent's
  mission, tool calls, model turns, results, rejections, and health: loops, limits, exceptions), **Runs & Scorecard**.
- Every run: `runs/<id>/` with agent_runs.json, trip.json, flight/hotel/activities.json, final.json, trace.jsonl.

Enable the Claude Code engine once: run `claude auth login` (or the desktop app's bundled `claude.exe auth login`), restart the server.
Real Expedia/eDreams connectors are claude.ai connectors and cannot be called from a standalone app; swap `app/tools.py` for real APIs when shipping.

---
# travel-agents: step 1, the flight-searcher

Unverified: nothing here has been run yet. This is a first draft for your dry run.

## Do this (about 5 minutes of setup)
1. Connect the Expedia and eDreams connectors in your Claude account (Settings, Connectors).
2. Open THIS folder in Claude Code (desktop app). Make sure Claude in Chrome is on.
3. Ask: "List the exact tool names for the Expedia and eDreams flight search tools, then update the tools line in .claude/agents/flight-searcher.md. Search tools only." Review the change.
4. Ask: "Use the flight-searcher agent: 2 adults, TLV to ATH, depart 14 Jan 2027, return 17 Jan 2027, flights budget 1,800 ILS, max 1 stop."
5. Run the cases in tests/. Write down the time and what went wrong.

Do not set ANTHROPIC_API_KEY: stay on your logged-in account for local runs.
Read-only: the agent must never book or sign in.


---
# v2 - full orchestration kit (read BLUEPRINT.md first)
1. Open this folder in Claude Code (login via /login, no ANTHROPIC_API_KEY).
2. Tell Claude Code: "List my connected MCP tools and replace the placeholder mcp__EXPEDIA__/mcp__EDREAMS__ names in .claude/agents/*.md with the exact names; allow search tools only."
3. Run agents one at a time first (flight, hotel, activity) with tests/*.md, ~5 min each.
4. Run the orchestrator: "Plan a trip: 2 adults, TLV to Athens, 14-17 Jan 2027, 5,000 ILS total, max 1 stop." Save results to runs/<id>/ and run python tools/check_trip.py runs/<id>/.
5. Run the same trip with trip-solo and fill docs/scorecard.md.
Untested with a live model. Only tools/check_trip.py was run (python tools/check_trip.py runs/sample-pass).
