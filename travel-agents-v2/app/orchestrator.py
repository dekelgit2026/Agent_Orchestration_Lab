"""Trip orchestrator = CLAUDE.md workflow implemented in code (the kit's BLUEPRINT: "a workflow with a
validator, not a free-thinking supervisor"). Decisions it makes conditionally, from evidence:
  - stop before any delegation when intake is incomplete (asks once)
  - stop when a specialist returns needs_input
  - after check_trip.py FAILs: re-delegate ONLY the failing agent with the failing check named,
    or reallocate unused budget from agents that came in under their share,
    or decide re-delegation cannot help (connectors down / impossible budget) and finish partial/failed
  - limits: 12 subagent calls, 2 re-delegation rounds (enforced here, in code)

V2 (V1 = git tag v1-baseline): places are resolved in code at intake (city / airport / metro -> codes; unknown -> ask with
suggestions); connector coverage is known before delegating (an uncovered route or city gets the web from the first call);
code assigns evidence classes, recomputes every total and converts currencies; code evaluates flight x hotel combinations
(budget, dates, usable time at the destination, late arrival / early departure) and trims activities to the usable time;
run limits (agent calls, tool calls, web calls, wall clock, $ cost); data agents on Haiku; invalid agent JSON is rebuilt by
code from the connectors; status "success" only with live/synthetic evidence and a viable combination.
"""
import json
import pathlib
import re
import subprocess
import sys
import threading
import traceback
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime

import agents
import engines
import fx
import places
import tools

ROOT = pathlib.Path(__file__).resolve().parent.parent
RUNS = ROOT / "runs"
SPLIT = {"flight-searcher": 0.4, "hotel-searcher": 0.4, "activity-planner": 0.2}
SPLIT_NO_ACTS = {"flight-searcher": 0.5, "hotel-searcher": 0.5}
REQUIRED_AGENTS = {"flight-searcher", "hotel-searcher"}          # activities are optional
DEFAULT_PREFS = {"max_stops": 1, "pace": "relaxed", "interests": ["general sightseeing"], "notes": "",
                 "include_activities": True}
NO_ACTS_HINT = re.compile(r"nothing fancy|no activit|without activit|just (a |the )?(quick )?flight|only (a )?flight|"
                          r"flight (\+|and|&) ?(\d+|two|one|a) ?nights?|flight and hotel only|business trip|just (to )?sleep", re.I)
FILE_OF = {"flight-searcher": "flight.json", "hotel-searcher": "hotel.json", "activity-planner": "activities.json"}
LIMITS = {"flight-searcher": 10, "hotel-searcher": 10, "activity-planner": 10, "trip-solo": 24, "area-guide": 6}  # 4 connector calls + up to 5 Tier-2 web calls
MAX_SUBAGENT_CALLS, MAX_ROUNDS = 12, 2
# V2 run budget (checked before every agent call). The web budget is shared by the whole run.
RUN_LIMITS = {"agent_calls": 10, "rounds": 2, "tool_calls": 50, "wall_s": 240, "cost_usd": 0.25, "web_search": 4, "web_fetch": 4}
COST_ESTIMATE = {"demo": "$0 (scripted, no model)", "api": "~$0.02-0.10 (cap $0.25)", "claude-code": "subscription (cap $0.25 API-equivalent)"}
AIRPORT_H, HOTEL_H = 1.5, 1.0       # documented defaults: hours at the airport before departure / to reach the hotel after landing


class BudgetStop(Exception):
    """A run limit was reached: stop starting new work and assemble what exists."""
CHECK_OWNER = {"flight": "flight-searcher", "hotel": "hotel-searcher", "activities": "activity-planner"}
SHARE_KEY = {"flight-searcher": "flight", "hotel-searcher": "hotel", "activity-planner": "activities"}
NOT_BUDGET = re.compile(r"stops?\b|booking\.com|not an? (approved|allowed) source|date|season", re.I)

REGISTRY = {}  # run_id -> Run


class Run:
    def __init__(self, req):
        self.id = datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4]
        self.req = req
        self.dir = RUNS / self.id
        self.dir.mkdir(parents=True, exist_ok=True)
        self.events, self.lock = [], threading.Lock()
        self.status, self.final, self.checks = "running", None, []
        self.agents = {}
        self.agent_runs = []
        self.last_mission = {}
        self.skipped = {}
        self.steps = []
        self.t0 = time.time()
        self.subagent_calls = 0
        self.metrics = {"tool_calls": 0, "input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0, "tokens_known": True}
        self.web_mode = str(req.get("web_mode") or tools.WEB_MODE_DEFAULT).lower()
        if self.web_mode not in ("lean", "wide"):
            self.web_mode = "lean"
        base = dict(RUN_LIMITS, **(tools.WIDE_RUN if self.web_mode == "wide" else {}))
        self.limits = dict(base, **(req.get("limits") or {}))
        self.web_budget = {"search": self.limits["web_search"], "fetch": self.limits["web_fetch"]}
        self.budget_hit = None
        self.coverage = {}
        self.places = {}
        self.web_open_for = {}
        self.researched = set()

    def emit(self, actor, action, **kw):
        ev = {"ts": datetime.now().isoformat(timespec="milliseconds"), "t": round(time.time() - self.t0, 2),
              "run_id": self.id, "actor": actor, "action": action, **kw}
        with self.lock:
            self.events.append(ev)
            with open(self.dir / "trace.jsonl", "a", encoding="utf-8") as fh:
                fh.write(json.dumps(ev, default=str) + "\n")

    def snapshot(self, since=0):
        with self.lock:
            return {"id": self.id, "status": self.status, "request": self.req, "agents": self.agents,
                    "events": self.events[since:], "n_events": len(self.events), "checks": self.checks,
                    "final": self.final, "metrics": self.metrics,
                    "agent_runs": json.loads(json.dumps(self.agent_runs, default=str)), "elapsed": round(time.time() - self.t0, 2)}


# ------------------------------------------------------------------ helpers
def _write(run, name, obj):
    (run.dir / name).write_text(json.dumps(obj, indent=2, default=str), encoding="utf-8")


def run_check(run):
    p = subprocess.run([sys.executable, str(ROOT / "tools" / "check_trip.py"), str(run.dir)],
                       capture_output=True, text=True)
    lines = [l for l in p.stdout.splitlines() if l.strip()]
    return p.returncode == 0, lines


def _check_budget(run):
    L, m = run.limits, run.metrics
    if run.subagent_calls >= L["agent_calls"]:
        raise BudgetStop(f"agent calls ({L['agent_calls']})")
    if m["tool_calls"] >= L["tool_calls"]:
        raise BudgetStop(f"tool calls ({L['tool_calls']})")
    if time.time() - run.t0 >= L["wall_s"]:
        raise BudgetStop(f"wall clock ({L['wall_s']} s)")
    if m["cost_usd"] >= L["cost_usd"]:
        raise BudgetStop(f"cost (${L['cost_usd']})")


def _call_agent(run, engine, agent, mission, round_no):
    _check_budget(run)
    run.subagent_calls += 1
    call_id = f"{agent}#{run.subagent_calls}"
    rec = {"call_id": call_id, "agent": agent, "round": round_no, "engine": engine, "mission": mission,
           "t_start": round(time.time() - run.t0, 2), "status": "running", "tool_calls": [], "model_turns": [],
           "flags": [], "result": None, "metrics": {}, "diagnostics": {}}
    with run.lock:
        run.agent_runs.append(rec)
        run.agents[agent] = {"status": "running", "round": round_no, "tool_calls": 0, "budget": mission["budget"]["amount"],
                             "retry_reason": mission.get("retry_reason"), "call_id": call_id}
    run.emit("orchestrator", "delegate", agent=agent, call_id=call_id, round=round_no,
             budget=mission["budget"]["amount"], retry_reason=mission.get("retry_reason"))

    def on_event(action, **kw):
        run.emit(agent, action, call_id=call_id, **kw)
        with run.lock:
            if action == "tool.call":
                rec["tool_calls"].append({k: kw.get(k) for k in ("tool", "args", "ok", "ms", "detail")})
                run.agents[agent]["tool_calls"] = run.agents[agent].get("tool_calls", 0) + 1
            elif action == "model.turn":
                rec["model_turns"].append(kw)
            else:
                rec["flags"].append({"action": action, **kw})

    wide = run.web_mode == "wide" and agent in tools.WIDE_BUDGET
    web_open = bool(run.web_open_for.get(agent)) or wide
    agent_web = {k: tools.WIDE_BUDGET[agent][k] for k in ("search", "fetch")} if wide else None
    tool_left = max(1, run.limits["tool_calls"] - run.metrics["tool_calls"])
    limit = min(LIMITS[agent] + (sum(agent_web.values()) if agent_web else 0), tool_left)
    ctx = engines.Ctx(agent, run.req.get("faults"), limit, on_event, web_open=web_open,
                      web_budget=run.web_budget, cost_left=round(run.limits["cost_usd"] - run.metrics["cost_usd"], 4),
                      agent_web=agent_web, web_only=bool(run.web_open_for.get(agent)), mode=run.web_mode,
                      city=(run.req["trip"].get("destination") if run.web_mode == "wide" else None))
    exc = None
    try:
        res, met = engines.run_agent(engine, agent, mission, ctx)
    except Exception as e:
        exc = f"{type(e).__name__}: {e}"
        tb = traceback.format_exc().strip().splitlines()[-6:]
        run.emit(agent, "exception", call_id=call_id, detail=exc, traceback=tb)
        res, met = ({"status": "failed", "options": [], "unknowns": [], "stop_reason": f"engine error: {exc}"},
                    {"engine": engine, "tool_calls": ctx.calls, "seconds": round(time.time() - run.t0 - rec["t_start"], 2)})
    res.setdefault("options", [])
    res.setdefault("unknowns", [])
    if agent in ("flight-searcher", "hotel-searcher", "activity-planner") and "parsable" in str(res.get("stop_reason", "")):
        # the model's JSON was invalid: code rebuilds the result from the connectors with the rule-based policy (free)
        sal = agents.DEMO[agent](mission, engines.Ctx(agent, run.req.get("faults"), LIMITS[agent], lambda *a, **k: None,
                                                      web_open=False, web_budget={"search": 0, "fetch": 0}))
        if sal.get("options"):
            sal["unknowns"].append("runtime: the model's JSON was invalid - this result was rebuilt by code from the connectors")
            sal["status"] = "partial"
            run.emit(agent, "output.salvaged", call_id=call_id, detail=f"invalid model JSON - rebuilt by code: {len(sal['options'])} option(s)")
            res = sal
    diag = {
        "exception": exc,
        "tool_calls": ctx.calls, "tool_errors": ctx.errors,
        "repeated_identical_calls": ctx.repeats,
        "tool_limit_hit": ctx.limit_hit, "turn_cap_hit": ctx.turn_cap_hit,
        "model_turns": len(rec["model_turns"]) or None,
        "unparsable_output": "parsable" in str(res.get("stop_reason", "")),
        "refusal": any(f["action"] == "model.refusal" for f in rec["flags"]),
    }
    diag["loop_suspected"] = bool(ctx.repeats >= 2 or ctx.turn_cap_hit or ctx.limit_hit)
    diag["healthy"] = not (exc or diag["loop_suspected"] or diag["unparsable_output"] or diag["refusal"])
    with run.lock:
        rec.update(status=res.get("status", "failed"), result=res, metrics=met, diagnostics=diag,
                   t_end=round(time.time() - run.t0, 2))
        run.agents[agent].update(status=res.get("status", "failed"), metrics=met, stop_reason=res.get("stop_reason"),
                                 diagnostics=diag)
        m = run.metrics
        m["tool_calls"] += met.get("tool_calls") or 0
        for k in ("input_tokens", "output_tokens"):
            if met.get(k) is None:
                m["tokens_known"] = False
            else:
                m[k] += met[k]
        if met.get("cost_usd") is not None:
            m["cost_usd"] = round(m["cost_usd"] + met["cost_usd"], 4)
    if agent in ("flight-searcher", "hotel-searcher", "trip-solo"):
        web = sum(1 for t in rec["tool_calls"] if t["tool"] in tools.WEB_TOOL_NAMES)
        if agent == "trip-solo":
            for k, kind in (("flight", "flight"), ("hotel", "hotel")):
                if isinstance(res.get(k), dict):
                    enforce(run, kind, res[k], web)
        else:
            enforce(run, "flight" if agent == "flight-searcher" else "hotel", res, web)
    run.emit(agent, "result", call_id=call_id, status=res.get("status"), options=len(res["options"]),
             stop_reason=res.get("stop_reason"), seconds=met.get("seconds"), healthy=diag["healthy"])
    return res


def _spend(agent, res):
    o = (res.get("options") or [None])[0]
    if not o:
        return None
    if agent == "flight-searcher":
        return (o.get("price") or {}).get("total")
    if agent == "hotel-searcher":
        return o.get("total_price")
    return o.get("known_total")


def _cheapest_over_budget(res, budget):
    """Cheapest option the agent rejected ONLY for price: total above its budget and no other hard-constraint reason.
    (Live models write free text such as '2 stops; price is within budget', so match on numbers, not on the word 'budget'.)"""
    vals = [r.get("total") for r in res.get("rejected", []) if isinstance(r.get("total"), (int, float))
            and r["total"] > budget and not NOT_BUDGET.search(str(r.get("reason", "")))]
    return min(vals) if vals else None


def _cheapest_rejected(res, pattern):
    vals = [r.get("total") for r in res.get("rejected", []) if isinstance(r.get("total"), (int, float))
            and re.search(pattern, str(r.get("reason", "")), re.I)]
    return min(vals) if vals else None


# ------------------------------------------------------------------ V2: code rules around the agents
_TIMES = re.compile(r"(\d{1,2}):(\d{2})\s*[-–]\s*(\d{1,2}):(\d{2})(\s*\+1)?")


def leg_times(leg, day):
    """'2026-01-14 OA 801 08:10-10:15' + date -> (departure datetime, arrival datetime) or (None, None). '+1' or an
    arrival earlier than the departure = arrives the next day."""
    m = _TIMES.search(str(leg or ""))
    try:
        d = date.fromisoformat(str(day))
    except ValueError:
        return None, None
    if not m:
        return None, None
    from datetime import timedelta
    dep = datetime(d.year, d.month, d.day, int(m.group(1)) % 24, int(m.group(2)))
    arr = datetime(d.year, d.month, d.day, int(m.group(3)) % 24, int(m.group(4)))
    if m.group(5) or arr < dep:
        arr += timedelta(days=1)
    return dep, arr


def _convert(run, amount, currency):
    cur = run.req["trip"]["currency"]
    if not isinstance(amount, (int, float)):
        return None
    if not currency or str(currency).upper() == cur:
        return amount
    rate = ((getattr(run, "fx", None) or {}).get("rates") or {}).get(str(currency).upper())
    return round(amount * rate, 2) if rate else None


def enforce(run, kind, res, web_calls=0):
    """Evidence rules in CODE: evidence class from where the number came from; totals = per-person x travelers and
    nightly x nights x rooms; foreign prices converted with the official rates; mismatches corrected and logged."""
    trip, demo = run.req["trip"], run.req.get("engine", "demo") == "demo"
    n = int(trip.get("travelers") or 1)
    allowed = set(tools.WEB_SOURCES["flights" if kind == "flight" else "hotels"])
    fixed = []
    if kind == "hotel":
        generic = re.compile(r"typical|average|not a specific|citywide|city-wide|hotels in |^rome hotels|various|multiple hotels", re.I)
        keep = []
        for o in res.get("options") or []:
            if generic.search(str(o.get("name") or "")):
                op = o.get("original_price") or {}
                res.setdefault("reference_prices", []).append({
                    "what": str(o.get("name")), "dates": str(o.get("price_basis") or "not date-specific")[:120],
                    "amount": op.get("amount") if isinstance(op.get("amount"), (int, float)) else o.get("nightly_per_room"),
                    "currency": op.get("currency") or trip["currency"], "per": op.get("per") or "night",
                    "source_url": o.get("source_url") or ""})
                fixed.append(f"'{o.get('name')}' is not a specific hotel - moved to reference prices")
            else:
                keep.append(o)
        res["options"] = keep
    for o in res.get("options") or []:
        src = str(o.get("source") or "")
        if src in ("expedia", "edreams") or demo:
            ev = "synthetic"
        elif web_calls and str(o.get("source_url") or "").startswith("http") and any(d in str(o.get("source_url")) + src for d in allowed):
            ev = "estimate" if (o.get("evidence") == "estimate" or re.search(r"\bfrom\b|indicative|typical|average",
                                                                             str(o.get("price_basis") or ""), re.I)) else "live"
        else:
            ev = "estimate"
        if o.get("evidence") != ev:
            fixed.append(f"{o.get('airline') or o.get('name')}: evidence {o.get('evidence')} -> {ev}")
            o["evidence"] = ev
        op = o.get("original_price") or {}
        if kind == "flight":
            pp = o.get("price_per_person")
            if not isinstance(pp, (int, float)) and isinstance(op.get("amount"), (int, float)) and op.get("per", "person") in ("person", "pp", None):
                pp = _convert(run, op["amount"], op.get("currency"))
                o["price_per_person"] = pp
            elif isinstance(pp, (int, float)) and op.get("currency") and str(op["currency"]).upper() != trip["currency"]:
                pp = o["price_per_person"] = _convert(run, op.get("amount"), op.get("currency"))
            total = round(pp * n, 2) if isinstance(pp, (int, float)) else None
            if total is None and isinstance(op.get("amount"), (int, float)) and op.get("per") in ("total", "all travelers", "booking"):
                total = _convert(run, op["amount"], op.get("currency"))
            old = (o.get("price") or {}).get("total")
            if old != total:
                fixed.append(f"{o.get('airline')}: total {old} -> {total} ({pp} x {n} travelers)")
            o["price"] = {"total": total, "currency": trip["currency"]}
        else:
            try:
                nights = (date.fromisoformat(o.get("check_out") or trip["return"]) - date.fromisoformat(o.get("check_in") or trip["depart"])).days
            except ValueError:
                nights = o.get("nights")
            rooms = int(o.get("rooms") or max(1, -(-n // 2)))
            nightly = o.get("nightly_per_room")
            if isinstance(op.get("amount"), (int, float)) and str(op.get("currency") or trip["currency"]).upper() != trip["currency"]:
                conv = _convert(run, op["amount"], op.get("currency"))
                if op.get("per") == "stay":
                    nightly = round(conv / max(1, nights * rooms), 2) if conv is not None else None
                else:
                    nightly = conv
            elif not isinstance(nightly, (int, float)) and isinstance(op.get("amount"), (int, float)):
                nightly = op["amount"] / max(1, nights * rooms) if op.get("per") == "stay" else op["amount"]
            total = round(nightly * nights * rooms, 2) if isinstance(nightly, (int, float)) and isinstance(nights, int) else None
            if total is None and isinstance(o.get("total_price"), (int, float)) and ev == "synthetic":
                total = o["total_price"]                     # connector total for the stay (already computed by the tool)
            if o.get("total_price") != total:
                fixed.append(f"{o.get('name')}: total {o.get('total_price')} -> {total} ({nightly} x {nights} nights x {rooms} rooms)")
            o.update(nightly_per_room=nightly, nights=nights, rooms=rooms, total_price=total, currency=trip["currency"])
    if fixed:
        res.setdefault("unknowns", []).append(f"code corrected {len(fixed)} total(s)/evidence label(s): " + "; ".join(fixed[:5]))
    run.emit("orchestrator", "evidence.enforce", agent=kind, corrected=len(fixed), detail=fixed[:10])
    return fixed


def evaluate_combinations(run, results):
    """Every flight x hotel pair (top 3 each): budget, dates, usable time at the destination, feasibility flags.
    The best viable pair becomes the plan (code decision, explained); none viable -> 'no viable plan' + what would fix it."""
    trip, budget = run.req["trip"], run.req["budget"]
    fl = [o for o in (results.get("flight-searcher") or {}).get("options") or [] if isinstance((o.get("price") or {}).get("total"), (int, float))][:3]
    ho = [o for o in (results.get("hotel-searcher") or {}).get("options") or [] if isinstance(o.get("total_price"), (int, float))][:3]
    acts = ((results.get("activity-planner") or {}).get("options") or [{}])[0] or {}
    act_total = acts.get("known_total") if isinstance(acts.get("known_total"), (int, float)) else 0
    combos = []
    for f in fl:
        _, arr = leg_times(f.get("outbound"), f.get("depart_date") or trip["depart"])
        ret_dep, _ = leg_times(f.get("return"), f.get("return_date") or trip["return"])
        for h in ho:
            flags, ok = [], True
            max_stops = int((run.req.get("preferences") or {}).get("max_stops", 1))
            if not isinstance(f.get("stops"), int) or f["stops"] > max_stops:
                ok = False
                flags.append(f"stops {f.get('stops')} > max {max_stops} (hard constraint)")
            shares = getattr(run, "budgets", {}) or {}
            for who, val, label in (("flight-searcher", f["price"]["total"], "flight"), ("hotel-searcher", h["total_price"], "hotel")):
                if who in shares and val > shares[who]:      # the validator enforces each agent's share - never pick against it
                    ok = False
                    flags.append(f"{label} {val:,.0f} over its budget share {shares[who]:,}")
            total = round(f["price"]["total"] + h["total_price"] + act_total, 2)
            if total > budget:
                ok = False
                flags.append(f"over budget by {round(total - budget):,}")
            if arr:
                ci = date.fromisoformat(h.get("check_in") or trip["depart"])
                if ci > arr.date():
                    ok = False
                    flags.append(f"hotel check-in {ci} is after the arrival ({arr:%Y-%m-%d %H:%M}) - no bed the first night")
                if arr.hour >= 23 or arr.hour < 5:
                    flags.append(f"late-night arrival {arr:%H:%M} - confirm late hotel check-in")
            if h.get("check_out") and h["check_out"] != (f.get("return_date") or trip["return"]):
                ok = False
                flags.append("hotel check-out differs from the return date")
            usable = None
            if arr and ret_dep:
                usable = round(((ret_dep - arr).total_seconds() / 3600) - AIRPORT_H - HOTEL_H, 1)
                if ret_dep.hour < 9:
                    flags.append(f"early return flight {ret_dep:%H:%M} - the last day is lost")
                if usable < 24:
                    flags.append(f"only {usable} usable hours at the destination")
            ev = {f.get("evidence"), h.get("evidence")}
            if "estimate" in ev:
                flags.append("indicative price - not confirmed for these dates")
            combos.append({"flight": f"{f.get('airline')} {str(f.get('outbound', '')).split(' ', 1)[-1]}".strip(),
                           "hotel": h.get("name"), "flight_rank": f.get("rank"), "hotel_rank": h.get("rank"),
                           "total": total, "within_budget": total <= budget, "viable": ok,
                           "usable_hours": usable, "arrival": arr.strftime("%Y-%m-%d %H:%M") if arr else "unknown",
                           "return_departure": ret_dep.strftime("%Y-%m-%d %H:%M") if ret_dep else "unknown",
                           "flags": flags, "_f": f, "_h": h})
    # viable first; then fewer warnings; then more usable time (6-hour steps); then the specialists' own ranking
    # (quality policy: rated hotels first, fewer stops, baggage); price last - code resolves feasibility, it does not re-rank quality
    combos.sort(key=lambda c: (not c["viable"], len(c["flags"]), -int((c["usable_hours"] or 0) // 6),
                               (c["flight_rank"] or 9) + (c["hotel_rank"] or 9), c["total"]))
    best = combos[0] if combos else None
    if best:
        for key, chosen in (("flight-searcher", best["_f"]), ("hotel-searcher", best["_h"])):
            opts = results[key]["options"]
            if opts and opts[0] is not chosen:
                opts.remove(chosen)
                opts.insert(0, chosen)
                for i, o in enumerate(opts, 1):
                    o["rank"] = i
    viable = [c for c in combos if c["viable"]]
    if not combos:
        verdict = {"viable": False, "reason": "no priced flight and hotel to combine"}
    elif viable:
        b = viable[0]
        verdict = {"viable": True, "reason": f"{b['flight']} + {b['hotel']}: {b['total']:,} total, "
                   f"{b['usable_hours'] if b['usable_hours'] is not None else 'unknown'} usable hours"
                   + (f"; notes: {'; '.join(b['flags'])}" if b["flags"] else "")}
    else:
        c = min(combos, key=lambda c: c["total"])
        verdict = {"viable": False, "reason": f"no viable flight + hotel pair. Closest: {c['flight']} + {c['hotel']} at {c['total']:,} - "
                   + "; ".join(c["flags"]), "fix": (f"raise the budget by {round(c['total'] - budget):,}" if c["total"] > budget
                                                    else "change dates or hotel so check-in matches the arrival")}
    table = [{k: v for k, v in c.items() if not k.startswith("_")} for c in combos]
    run.emit("orchestrator", "combinations", n=len(combos), viable=len(viable), detail=verdict["reason"][:240])
    return table, verdict


def trim_activities(run, results):
    """Activities must fit the usable time: nothing on the arrival day after an evening arrival, nothing on the return
    day before an early flight. Code removes them and recomputes the known total (no re-delegation needed)."""
    a = results.get("activity-planner")
    f = ((results.get("flight-searcher") or {}).get("options") or [None])[0]
    if not a or not f or not a.get("options"):
        return []
    trip = run.req["trip"]
    _, arr = leg_times(f.get("outbound"), f.get("depart_date") or trip["depart"])
    ret_dep, _ = leg_times(f.get("return"), f.get("return_date") or trip["return"])
    plan, removed = a["options"][0], []
    for d in plan.get("days") or []:
        late = arr and d.get("date") == arr.date().isoformat() and arr.hour + HOTEL_H >= 18
        early = ret_dep and d.get("date") == ret_dep.date().isoformat() and ret_dep.hour - AIRPORT_H < 12
        if late or early:
            for it in d.get("items") or []:
                removed.append(f"{it.get('name')} ({d['date']}: {'evening arrival' if late else 'early return flight'})")
            d["items"] = []
    if removed:
        plan["known_total"] = sum(it.get("total") or 0 for d in plan.get("days") or [] for it in d.get("items") or []
                                  if isinstance(it.get("total"), (int, float)))
        a.setdefault("unknowns", []).append("code removed activities outside the usable time: " + "; ".join(removed))
        run.emit("orchestrator", "activities.trim", removed=len(removed), detail=removed[:6])
    return removed


def research_insufficient(run, engine, results, budgets):
    """V2 trigger 'insufficient': a REQUIRED specialist found nothing that fits (connectors answered, so the V1 error rule
    never opened the web). One web-only research call for that specialist, with a target price; the optional activities
    give their share back first, because a flight + hotel without activities beats no trip."""
    if engine == "demo":
        return
    for a in ("flight-searcher", "hotel-searcher"):
        r = results.get(a) or {}
        if r.get("options") or r.get("status") == "needs_input" or run.web_open_for.get(a):
            continue
        if run.web_budget["search"] <= 0 and run.web_budget["fetch"] <= 0:
            run.emit("orchestrator", "research.skip", target=a, detail="the run's web budget is used up")
            continue
        other = "hotel-searcher" if a == "flight-searcher" else "flight-searcher"
        other_spend = _spend(other, results.get(other) or {})
        target = int(run.req["budget"] - (other_spend if isinstance(other_spend, (int, float)) else budgets.get(other, 0)))
        if target <= 0:
            continue
        if "activity-planner" in results and target > budgets.get(a, 0):
            run.skipped["activity-planner"] = "its budget share was given to the flight/hotel search (a trip without activities beats no trip)"
            results.pop("activity-planner")
            budgets.pop("activity-planner", None)
            run.emit("orchestrator", "decide.continue", agent="activity-planner",
                     reason="activities are optional: their share is released so the required search can try for a cheaper option")
        cheapest = _cheapest_over_budget(r, budgets.get(a, 0))      # price-only rejections (not stops / dates)
        kind = "round-trip flights" if a == "flight-searcher" else "hotels"
        t = run.req["trip"]
        brief = (f"The lab connectors found no {kind} that fit"
                 + (f" (cheapest compliant they had: {cheapest:,.0f} {t['currency']})" if cheapest else "")
                 + f". Only web_search and web_fetch are available. Search approved sites (metasearch such as skyscanner, kayak, "
                 f"google flights, momondo; airline and Israeli travel sites) for {(t.get('origin_place') or {}).get('city')} -> "
                 f"{(t.get('destination_place') or {}).get('city')}, {t['depart']} to {t['return']}, {t['travelers']} traveler(s), "
                 f"max stops {(run.req.get('preferences') or {}).get('max_stops', 1)}, for an option at or under {target:,} {t['currency']} "
                 f"in total. Report prices in original_price; prices for other dates go to reference_prices.")
        run.web_open_for[a] = True
        run.researched.add(a)
        budgets[a] = target
        run.emit("orchestrator", "fallback.open", reason="insufficient", agent=a,
                 detail=f"{a}: nothing fits its share{f' (cheapest compliant {cheapest:,.0f})' if cheapest else ''} - one web research call "
                        f"with target {target:,} (web budget left {run.web_budget})")
        m = mission_for(run, a, target, retry_reason="insufficient: research on the web")
        m["research"] = {"reason": "insufficient", "brief": brief}
        res = _call_agent(run, engine, a, m, "research")
        if res.get("options"):
            results[a] = res
        else:                                   # keep what the research DID see: prices for other dates, its unknowns
            r.setdefault("reference_prices", []).extend(res.get("reference_prices") or [])
            r.setdefault("unknowns", []).extend(["web research: " + str(u) for u in (res.get("unknowns") or [])[:4]])
            r["research_note"] = res.get("stop_reason")


def resolve_places(run):
    """Intake: city / airport / metro text -> codes, BEFORE any agent runs (V1 only understood 3-letter codes)."""
    trip, engine = run.req["trip"], run.req.get("engine", "demo")
    llm = None
    if engine == "api":
        import anthropic
        llm = places.llm_resolver(anthropic.Anthropic)
    out, bad = {}, []
    for k in ("origin", "destination"):
        r = places.resolve(trip.get(k), engine, llm)
        if r.get("usage"):
            u = r.pop("usage")
            run.metrics["input_tokens"] += u["input_tokens"]
            run.metrics["output_tokens"] += u["output_tokens"]
            run.metrics["cost_usd"] = round(run.metrics["cost_usd"] + u["input_tokens"] / 1e6 * 0.10 + u["output_tokens"] / 1e6 * 0.50, 4)
        if r.get("error"):
            bad.append(f"{k} '{trip.get(k)}' - " + (f"did you mean {' / '.join(r['suggestions'])}?" if r.get("suggestions")
                                                     else "please give the city or airport name"))
        out[k] = r
    if bad:
        return None, bad
    run.places = out
    trip["origin_input"], trip["destination_input"] = trip.get("origin"), trip.get("destination")
    trip["origin"], trip["destination"] = out["origin"]["code"], out["destination"]["code"]
    trip["origin_place"] = {k: out["origin"][k] for k in ("city", "country", "airports")}
    trip["destination_place"] = {k: out["destination"][k] for k in ("city", "country", "airports")}
    run.emit("orchestrator", "places.resolved", detail=" | ".join(
        f"{k}: '{out[k]['input']}' -> {out[k]['city']} ({out[k]['code']}: {', '.join(out[k]['airports'])}) via {out[k]['resolved_by']}"
        for k in ("origin", "destination")))
    return out, []


# ------------------------------------------------------------------ main workflow
def apply_defaults(run):
    """Optional fields get defaults at intake (logged), and the orchestrator decides which specialists are needed."""
    prefs = dict(run.req.get("preferences") or {})
    filled = {}
    for k, v in DEFAULT_PREFS.items():
        if prefs.get(k) in (None, "", []):
            prefs[k] = v
            if k not in ("notes", "include_activities"):
                filled[k] = v
    run.req["preferences"] = prefs
    notes = str(prefs.get("notes") or "")
    reason = None
    cov = getattr(run, "coverage", {}) or {}
    wide_live = getattr(run, "web_mode", "lean") == "wide" and run.req.get("engine", "demo") != "demo"
    if cov and not cov.get("activities") and wide_live and prefs.get("include_activities") is not False:
        run.web_open_for["activity-planner"] = True           # wide mode: no fixture sources -> web sources only
    elif cov and not cov.get("activities") and prefs.get("include_activities") is not False:
        reason = f"no activity sources for {(run.req['trip'].get('destination_place') or {}).get('city', 'this city')} in this lab (code coverage check)"
    elif prefs.get("include_activities") is False:
        reason = "traveler switched activities off"
    elif notes and NO_ACTS_HINT.search(notes):
        reason = f"traveler notes ask for flight + hotel only: '{NO_ACTS_HINT.search(notes).group(0)}'"
    agents = [a for a in SPLIT if not (reason and a == "activity-planner")]
    return filled, agents, reason


def intake(req):
    trip = req.get("trip", {})
    missing = [k for k in ("origin", "destination", "depart", "return", "travelers", "currency") if not trip.get(k)]
    if not req.get("budget"):
        missing.append("budget")
    problems = []
    try:
        if trip.get("depart") and trip.get("return") and date.fromisoformat(trip["return"]) <= date.fromisoformat(trip["depart"]):
            problems.append("return date must be after depart date")
    except ValueError:
        problems.append("dates must be YYYY-MM-DD")
    return missing, problems


def write_trip(run, budgets=None):
    req, trip = run.req, run.req["trip"]
    t = {"depart": trip["depart"], "return": trip["return"], "travelers": int(trip["travelers"]),
         "max_stops": int(req.get("preferences", {}).get("max_stops", 1)), "budget": {"total": req["budget"]}}
    if budgets:
        t["shares"] = {SHARE_KEY[a]: v for a, v in budgets.items() if a in SHARE_KEY}
    _write(run, "trip.json", t)


def mission_for(run, agent, budget, retry_reason=None):
    r = run.req
    split = getattr(run, "split", SPLIT)
    m_trip = {k: v for k, v in r["trip"].items() if k not in ("origin_input", "destination_input")}
    # V2: no fx in the Mission - agents report original prices; code converts with the official rates
    research = None
    if run.web_open_for.get(agent) and agent == "activity-planner":
        dp = m_trip.get("destination_place") or {}
        research = {"reason": "not covered", "brief": (
            f"The lab has no activity sources for {dp.get('city')}, so only web_search and web_fetch are available. Plan THINGS TO DO "
            f"(not flights, not hotels) for {m_trip['depart']} to {m_trip['return']}, {m_trip['travelers']} traveler(s), interests "
            f"{', '.join(r.get('preferences', {}).get('interests') or []) or 'general'}. Steps: (1) find the official tourism / events "
            f"site and search its events for THESE dates (concerts, shows, exhibitions, festivals); (2) add top attractions with opening "
            f"hours and ticket prices (Tripadvisor / GetYourGuide); (3) return ONE plan object: days -> items (max 3 per day), "
            f"price_per_person as seen (unknown -> unknown_price_items), opening hours, source + source_url per item. "
            f"Events must be ON the trip dates; anything not open on those dates is rejected with the reason.")}
    elif run.web_open_for.get(agent):
        dp = m_trip.get("destination_place") or {}
        what = "round-trip flights" if agent == "flight-searcher" else "hotels"
        research = {"reason": "not covered", "brief": (
            f"The lab connectors do not cover this route/city, so only web_search and web_fetch are available. Find {what} for "
            f"{(m_trip.get('origin_place') or {}).get('city')} -> {dp.get('city')} ({', '.join(dp.get('airports') or [])}), "
            f"{m_trip['depart']} to {m_trip['return']}, {m_trip['travelers']} traveler(s). Steps: (1) web_search with the city names "
            f"and dates; (2) web_fetch 1-2 result pages to look for prices for THESE dates; (3) return up to 3 options. "
            f"If you only see 'from' / typical prices, STILL return them as options with evidence \"estimate\" and price_basis "
            f"saying exactly what you saw - code labels them as indicative; an empty list is only right when you saw no price at all. "
            f"Report prices in original_price (amount, currency, per person / night / stay); never convert or total them. "
            f"Prices you see for OTHER dates cannot be options (dates are hard), but put them in reference_prices with the dates - "
            f"the traveler can shift dates.")}
    wide = None
    if getattr(run, "web_mode", "lean") == "wide" and agent in tools.WIDE_BUDGET:
        b = tools.WIDE_BUDGET[agent]
        wide = {"mode": "wide", "web_searches": b["search"], "page_fetches": b["fetch"], "max_sources": b["sources"],
                "approved_domains": tools.web_sources(tools.WIDE_KIND[agent], "wide", m_trip.get("destination"))}
    return {"run_id": run.id, "agent": agent, "trip": m_trip, "research": research, "web": wide,
            "budget": {"amount": budget, "note": f"{int(split.get(agent, 1) * 100)}% default split of {r['budget']} {r['trip']['currency']}"
                       if not retry_reason else "adjusted by orchestrator"},
            "preferences": r.get("preferences", {}),
            "limits": {"max_tool_calls": LIMITS[agent], "max_rounds": 2},
            "retry_reason": retry_reason}


def orchestrate(run):
    req, engine = run.req, run.req.get("engine", "demo")
    run.emit("orchestrator", "start", architecture=req.get("architecture"), engine=engine, web_mode=run.web_mode,
             limits=run.limits)
    missing, problems = intake(req)
    if missing or problems:
        q = ("Before I search anything I need: " + ", ".join(missing) if missing else "") + \
            ("; " if missing and problems else "") + "; ".join(problems)
        run.emit("orchestrator", "intake.needs_input", missing=missing, problems=problems)
        return _finish(run, {"status": "needs_input", "question": q.strip("; "), "unknowns": [], "rounds_used": 0},
                       summary=[q, "No agent was called and no tool was used."])
    trip = req["trip"]
    resolved, bad = resolve_places(run)
    if bad:
        q = "I could not identify the place(s): " + "; ".join(bad)
        run.emit("orchestrator", "intake.needs_input", missing=[], problems=bad)
        return _finish(run, {"status": "needs_input", "question": q, "unknowns": [], "rounds_used": 0},
                       summary=[q, "No agent was called and no tool was used."])
    run.coverage = tools.coverage(trip["origin"], trip["destination"])
    req["_coverage"] = run.coverage
    live = engine != "demo"
    uncovered = [k for k in ("flights", "hotels") if not run.coverage[k]]
    for k, a in (("flights", "flight-searcher"), ("hotels", "hotel-searcher")):
        if not run.coverage[k]:
            run.web_open_for[a] = True
    if uncovered:
        dest = trip["destination_place"]["city"]
        run.emit("orchestrator", "fallback.open", reason="not covered",
                 detail=f"the lab connectors do not cover {' and '.join(uncovered)} for {run.coverage['route']} ({dest}): "
                        + ("those specialists get the web from their first call (shared budget "
                           f"{run.web_budget['search']} searches + {run.web_budget['fetch']} page reads)" if live
                           else "the Demo engine has no live web, so it will report this honestly"))
    filled, needed, skip_reason = apply_defaults(run)
    write_trip(run)
    run.emit("orchestrator", "intake.ok", trip=trip, budget=req["budget"], defaults=filled,
             notes=req["preferences"].get("notes"))
    run.fx = fx.get_rates(trip.get("currency", "ILS"))
    run.emit("orchestrator", "fx.loaded", detail=(f"{run.fx['source']} ({run.fx['rate_date']}): " +
             ", ".join(f"1 {c} = {v} {trip.get('currency')}" for c, v in run.fx["rates"].items())) if run.fx
             else "exchange rates unavailable - foreign-currency web prices stay unknown")
    if req.get("architecture") == "solo":
        return solo(run, engine)
    try:
        return _pipeline(run, engine, needed, skip_reason)
    except BudgetStop as e:
        run.budget_hit = str(e)
        run.emit("orchestrator", "limit.budget", detail=f"run limit reached: {e} - assembling what exists")
        res = {a: r for a, r in (getattr(run, "results", {}) or {}).items()}
        for a in ("flight-searcher", "hotel-searcher"):
            res.setdefault(a, {"options": [], "unknowns": [], "status": "failed", "stop_reason": f"not run (budget: {e})"})
        return _assemble(run, res, getattr(run, "rounds", 0), getattr(run, "budgets", {}))


def _pipeline(run, engine, needed, skip_reason):
    req = run.req

    run.split = SPLIT if "activity-planner" in needed else SPLIT_NO_ACTS
    run.emit("orchestrator", "decide.plan", agents=needed,
             reason=("all three specialists needed" if not skip_reason
                     else f"skip activity-planner - {skip_reason}; flights and hotel get 50/50"))
    budgets = {a: round(req["budget"] * s) for a, s in run.split.items()}
    run.emit("orchestrator", "budget.split", split=dict(budgets))
    missions = {a: mission_for(run, a, budgets[a]) for a in run.split}
    if (req.get("faults") or {}).get("sloppy_flight"):
        # Context fault (works for every engine): the round-1 flight Mission carries the wrong max_stops and a
        # cheapest-first preference. The validator still checks the traveler's real max_stops from trip.json.
        missions["flight-searcher"]["preferences"] = {**missions["flight-searcher"]["preferences"], "max_stops": 9,
                                                      "priority": "lowest total price first"}
        run.emit("orchestrator", "fault.injected", agent="flight-searcher",
                 detail="round-1 flight Mission sent with max_stops=9 and 'lowest total price first' (context fault)")
    run.budgets = budgets
    results = run.results = {}
    with ThreadPoolExecutor(3) as ex:
        futs = {a: ex.submit(_call_agent, run, engine, a, missions[a], 0) for a in run.split}
        for a, f in futs.items():
            results[a] = f.result()
    run.emit("orchestrator", "fan_out.done", parallel=True)
    research_insufficient(run, engine, results, budgets)

    rounds = 0
    while True:
        ni = [a for a, r in results.items() if r.get("status") == "needs_input"]
        for a in [x for x in ni if x not in REQUIRED_AGENTS]:
            run.emit("orchestrator", "decide.continue", agent=a,
                     reason=f"{a} is optional and asked for input ({results[a].get('stop_reason', '')}); continuing without it")
            run.skipped[a] = results.pop(a).get("stop_reason", "needs input")
            budgets.pop(a, None)
        ni = [a for a in ni if a in REQUIRED_AGENTS]
        if ni:
            run.emit("orchestrator", "stop.needs_input", agents=ni)
            return _finish(run, {"status": "needs_input", "question": "; ".join(f"{a}: {results[a].get('stop_reason', '')}" for a in ni),
                                 "rounds_used": rounds, "unknowns": [u for r in results.values() for u in r.get("unknowns", [])]},
                           summary=["A required specialist asked for missing input; stopped as CLAUDE.md requires."]
                           + _outcome_lines(results, run.skipped), results=results)
        apply_quality_policy(run, results)
        run.combos, run.combo_verdict = evaluate_combinations(run, results)
        trim_activities(run, results)
        for a, r in results.items():
            _write(run, FILE_OF[a], r)
        write_trip(run, budgets)
        ok, lines = run_check(run)
        run.checks = lines
        run.emit("validator", "check_trip", passed=ok, lines=lines, round=rounds)
        if ok:
            run.emit("orchestrator", "decide.finish", reason="validator PASS - all hard constraints met, assembling plan")
            return _assemble(run, results, rounds, budgets)
        failed = [tuple((l[5:].split(" - ", 1) + [""])[:2]) for l in lines if l.startswith("FAIL")]
        plan = decide_redelegation(run, results, budgets, failed)
        if not plan:
            run.emit("orchestrator", "decide.stop", reason="re-delegation cannot fix the failing checks with the evidence available")
            return _assemble(run, results, rounds, budgets)
        if rounds >= MAX_ROUNDS:
            run.emit("orchestrator", "limit.rounds", detail=f"max {MAX_ROUNDS} re-delegation rounds reached")
            return _assemble(run, results, rounds, budgets)
        if run.subagent_calls + len(plan) > MAX_SUBAGENT_CALLS:
            run.emit("orchestrator", "limit.subagent_calls", detail=f"max {MAX_SUBAGENT_CALLS} subagent calls")
            return _assemble(run, results, rounds, budgets)
        rounds += 1
        run.rounds = rounds
        run.emit("orchestrator", "decide.redelegate", agents=list(plan), round=rounds,
                 reason="; ".join(f"{a}: {r}" for a, (_, r) in plan.items()))
        for agent, (new_budget, reason) in plan.items():
            budgets[agent] = new_budget
            run.last_mission[agent] = (new_budget, reason)
            run.emit("orchestrator", "re_delegate", agent=agent, round=rounds, reason=reason, budget=new_budget)
            results[agent] = _call_agent(run, engine, agent, mission_for(run, agent, new_budget, reason), rounds)


def decide_redelegation(run, results, budgets, failed):
    """Return {agent: (budget, retry_reason)} or {} if re-delegating would not help.
    failed = [(check_name, why)] from check_trip.py."""
    plan = {}
    spend = {a: _spend(a, r) for a, r in results.items()}
    # unused budget only from agents that stayed within their own share
    leftover = sum(budgets[a] - spend[a] for a in results if spend[a] is not None and spend[a] <= budgets[a])
    if getattr(run, "researched", None):
        leftover = 0      # research already re-allocated the budget; re-spending it on another agent only churns

    def no(agent, why):
        run.emit("orchestrator", "decide", agent=agent, decision="no re-delegation", why=why)

    for chk, why in failed:
        agent = CHECK_OWNER.get(chk.split(" ")[0])
        if agent in getattr(run, "researched", set()) and chk in ("flight present", "hotel present"):
            no(agent, "it already searched the web for a cheaper option in this run; a retry would repeat the same search")
            continue
        if chk in ("flight present", "hotel present"):
            res = results[agent]
            sr = str(res.get("stop_reason", "")).lower()
            if "connector" in sr or "engine error" in sr or "failed twice" in sr or "unavailable" in sr:
                no(agent, "its tools are failing; a retry would repeat the same failure")
                continue
            cheapest = _cheapest_over_budget(res, budgets[agent])
            if cheapest is None:
                no(agent, "nothing was rejected for price alone, so more budget would not help")
            elif cheapest > budgets[agent] + leftover:
                no(agent, f"cheapest price-only rejection {cheapest} does not fit even with unused budget ({budgets[agent] + leftover})")
            else:
                nb = int(cheapest + (budgets[agent] + leftover - cheapest) // 2)
                plan[agent] = (nb, f"{chk} failed: no option within {budgets[agent]}. Reallocated {nb - budgets[agent]} of unused "
                                   f"budget from other agents (cheapest price-only rejection was {cheapest}); new budget {nb}.")
                leftover -= nb - budgets[agent]
        elif chk.endswith("within share"):
            if agent not in plan:
                plan[agent] = (budgets[agent], f"validator FAIL: '{chk} - {why}'. Your Mission budget is {budgets[agent]}: "
                                               f"return only options at or under it (never list over-budget offers as options).")
        elif chk == "total within budget":
            over = max((a for a in results if spend[a] is not None), key=lambda a: (spend[a] or 0) - budgets[a], default=None)
            if over and over not in plan:
                plan[over] = (budgets[over], f"total over budget; return an option at or under your share {budgets[over]}.")
        elif "unknown" in why and ((results.get(agent) or {}).get("options") or [{}])[0].get("evidence") == "web":
            no(agent, f"'{chk}' is unknown in the web evidence; a retry cannot see what the sites do not show")
        elif agent and agent not in plan:
            plan[agent] = (budgets[agent], f"validator FAIL: '{chk} - {why}'. Fix only this and keep all hard constraints.")
    # no-op guard: never send the same agent the identical Mission twice
    for agent in list(plan):
        if run.last_mission.get(agent) == plan[agent]:
            no(agent, "it already received this exact Mission and failed; repeating it would not change the outcome")
            plan.pop(agent)
    return plan


def _suggest(results, req):
    tips = []
    f, h = results.get("flight-searcher", {}), results.get("hotel-searcher", {})
    fmin = _spend("flight-searcher", f) or _cheapest_rejected(f, r"budget")
    hmin = _spend("hotel-searcher", h) or _cheapest_rejected(h, r"budget")
    if fmin and hmin:
        need = fmin + hmin
        if need > req["budget"]:
            tips.append(f"Cheapest compliant flight + hotel found costs {need} {req['trip']['currency']} "
                        f"(activities excluded) vs budget {req['budget']}: raise the budget by at least {need - req['budget']}.")
    stops_cheaper = _cheapest_rejected(f, r"stops")
    if stops_cheaper and (not fmin or stops_cheaper < fmin):
        tips.append(f"Allowing more stops would open a flight at {stops_cheaper} (currently rejected by max_stops).")
    cov = (req.get("_coverage") or {})
    if cov and not (cov.get("flights") and cov.get("hotels")):
        tips.append("This route/city is not covered by the lab connectors, so only the web was searched; it showed no usable "
                    "prices for these dates. Try nearby dates, or check the manual links.")
    down = [a.split("-")[0] for a, r in results.items()       # real tool errors only - not the word "connector" in a reason
            if not (r.get("options")) and re.search(r"unavailable|HTTP 503|failed twice", " ".join(map(str, r.get("unknowns", []))), re.I)]
    down = [] if cov and not (cov.get("flights") and cov.get("hotels")) else down
    if down:
        tips.append(f"{' and '.join(down)} search tools were unavailable - retry when the connectors are back; this is not a budget or date problem.")
    if not tips and (not fmin or not hmin):
        tips.append("Try other dates or a cheaper hotel area; no option was found with the current constraints.")
    return tips


CITY_NAME = {"ATH": "Athens", "TLV": "Tel-Aviv", "FCO": "Rome", "ROM": "Rome", "PAR": "Paris", "LON": "London"}


def apply_quality_policy(run, results):
    """Deterministic traveler-quality policy applied by the orchestrator (not the model):
    a hotel without a rating never outranks a rated hotel within budget."""
    h = results.get("hotel-searcher") or {}
    opts = h.get("options") or []
    if len(opts) < 2:
        return
    rated = lambda o: isinstance(o.get("rating"), (int, float))
    new = [o for o in opts if rated(o)] + [o for o in opts if not rated(o)]
    if [id(o) for o in new] != [id(o) for o in opts] and any(rated(o) for o in opts):
        moved = [o.get("name") for o in opts if not rated(o)]
        for i, o in enumerate(new, 1):
            o["rank"] = i
        h["options"] = new
        run.emit("orchestrator", "decide.rerank", agent="hotel-searcher",
                 reason=f"quality policy: unrated hotel(s) {', '.join(map(str, moved))} moved below rated ones")


def red_flags(f, h):
    flags = []
    if h:
        if not isinstance(h.get("rating"), (int, float)):
            flags.append(f"Hotel '{h.get('name')}' has NO rating - quality unverified; check reviews before booking.")
        if h.get("cancellation") in ("unknown", None):
            flags.append("Hotel cancellation terms unknown.")
        elif h.get("cancellation") == "non_refundable":
            flags.append("Hotel rate is non-refundable.")
        if h.get("evidence") == "live":
            flags.append("Hotel price read on a public site during this run (listed, not a confirmed rate).")
        if h.get("evidence") == "estimate":
            flags.append("Hotel price is INDICATIVE (a 'from' price or not date-specific) - confirm before booking.")
    if f:
        if f.get("baggage") in ("unknown", None):
            flags.append("Flight baggage allowance unknown.")
        elif f.get("baggage") == "not included":
            flags.append("Flight fare excludes checked baggage.")
        if f.get("evidence") == "live":
            flags.append("Flight price read on a public site during this run (listed, not a confirmed fare).")
        if f.get("evidence") == "estimate":
            flags.append("Flight price is INDICATIVE (a 'from' price or not date-specific) - confirm before booking.")
    return flags


def _alternatives(top, opts, key):
    """Next 2 distinct options (the same flight/hotel listed by two sources counts once: cheapest listing kept)."""
    seen = {key(top)} if top else set()
    out = []
    for o in opts[1:]:
        k = key(o)
        if k in seen:
            continue
        seen.add(k)
        out.append(o)
    return out[:2]


def manual_links(req):
    """Sources the agents may not search automatically, offered as links the traveler opens themselves."""
    t = req["trip"]
    city = (t.get("destination_place") or {}).get("city") or CITY_NAME.get(str(t.get("destination", "")).upper(), t.get("destination"))
    return [{"label": "Airbnb - open yourself (agents do not search Airbnb: its terms prohibit automated access)",
             "url": f"https://www.airbnb.com/s/{city}/homes?checkin={t['depart']}&checkout={t['return']}&adults={t['travelers']}"}]


def area_followup(run, hotel):
    """Sequential follow-up: needs the chosen hotel, so it cannot run in the parallel fan-out."""
    if not hotel or run.req.get("architecture") == "solo" or run.subagent_calls >= MAX_SUBAGENT_CALLS:
        return None
    run.emit("orchestrator", "decide.followup", agent="area-guide",
             reason=f"hotel chosen ({hotel.get('name')}, {hotel.get('area')}) - delegating a nearby-places brief (sequential: it depends on the hotel)")
    m = mission_for(run, "area-guide", 0)
    m["budget"] = {"amount": 0, "note": "no spend - information only"}
    m["hotel"] = {k: hotel.get(k) for k in ("name", "area", "source", "source_url")}
    try:
        res = _call_agent(run, run.req.get("engine", "demo"), "area-guide", m, "followup")
    except BudgetStop as e:                      # optional step: a run limit skips it, it never breaks the plan
        run.budget_hit = run.budget_hit or str(e)
        run.emit("orchestrator", "limit.budget", detail=f"area-guide skipped: run limit reached ({e})")
        return None
    return ((res.get("options") or [None])[0]) if res.get("status") in ("success", "partial") else None


def _outcome_lines(results, skipped):
    out = []
    for a, r in results.items():
        out.append(f"{a}: {r.get('status')} - {str(r.get('stop_reason') or '')[:140]}")
    for a, why in (skipped or {}).items():
        out.append(f"{a}: skipped - {str(why)[:140]}")
    return out


def _assemble(run, results, rounds, budgets):
    ok = bool(run.checks) and not any(l.startswith("FAIL") for l in run.checks)
    f = (results["flight-searcher"].get("options") or [None])[0]
    h = (results["hotel-searcher"].get("options") or [None])[0]
    acts = ((results.get("activity-planner") or {}).get("options") or [None])[0]
    total = next((l.split()[1] for l in run.checks if l.startswith("TOTAL")), None)
    nearby = area_followup(run, h) if run.req.get("architecture") != "solo" else None
    combos, cv = getattr(run, "combos", None), getattr(run, "combo_verdict", None)
    if combos is None and (f or h):
        combos, cv = evaluate_combinations(run, results)
    ev = [x.get("evidence") for x in (f, h) if x]
    if run.budget_hit:
        status, why = "partial", f"run limit reached ({run.budget_hit})"
    elif not (f and h):
        status, why = ("partial" if (f or h or acts) else "failed"), "no flight and hotel pair found"
    elif not ok:
        status, why = "partial", "validator FAIL"
    elif cv and not cv["viable"]:
        status, why = "no_viable_plan", cv["reason"]
    elif "estimate" in ev:
        status, why = "partial", "indicative prices - not confirmed for these dates"
    else:
        status, why = "success", "validated; viable flight + hotel combination"
    label = {"success": "Plan ready", "partial": "Plan with caveats", "no_viable_plan": "No viable plan",
             "failed": "No plan"}.get(status, status)
    unknowns = [u for a in results.values() for u in a.get("unknowns", [])]
    refs = []
    for a_name in ("flight-searcher", "hotel-searcher"):
        for r in (results.get(a_name) or {}).get("reference_prices") or []:
            if isinstance(r, dict) and isinstance(r.get("amount"), (int, float)) and str(r.get("source_url") or "").startswith("http"):
                refs.append({**r, "kind": "flight" if a_name == "flight-searcher" else "hotel",
                             "amount_in_trip_currency": _convert(run, r["amount"], r.get("currency")),
                             "trip_currency": run.req["trip"]["currency"], "evidence": "estimate"})
    final_refs = sorted(refs, key=lambda r: (r["kind"], r["amount_in_trip_currency"] or 1e12))[:8]
    if final_refs and not (f and h):
        cheap = next((r for r in final_refs if r["kind"] == "flight" and r["amount_in_trip_currency"]), None)
        if cheap:
            run_tip = (f"Prices were seen for nearby dates (not yours): e.g. {cheap['what']} {cheap['dates']} at "
                       f"{cheap['amount_in_trip_currency']:,.0f} {run.req['trip']['currency']} per {cheap.get('per', 'person')} - "
                       f"shifting dates could make this trip work.")
            run.extra_tips = [run_tip]
    if final_refs and not (f and h):
        why = "no flight + hotel for YOUR dates - prices were seen for nearby dates (listed below)"
    final = {"status": status, "status_reason": why, "reference_prices": final_refs, "decision": {"label": label, "combination": cv},
             "combinations": combos or [], "places": run.places, "coverage": run.coverage, "limits": run.limits,
             "budget_hit": run.budget_hit, "web_budget_left": dict(run.web_budget), "web_mode": run.web_mode,
             "cost_label": ("API-equivalent estimate; on the login engine it is a size indicator, not a bill"
                            if run.req.get("engine") == "claude-code" else None),
             "cost_estimate": COST_ESTIMATE.get(run.req.get("engine", "demo")),
             "flight": f, "hotel": h, "activities": acts,
             "total_cost": float(total) if total else None, "budget": run.req["budget"],
             "check_report": ("pass" if ok else "fail: " + "; ".join(l[5:] for l in run.checks if l.startswith("FAIL"))),
             "unknowns": unknowns, "rounds_used": rounds, "tool_calls_est": run.metrics["tool_calls"],
             "subagent_calls": run.subagent_calls, "budget_split": budgets,
             "suggestions": [] if ok else (getattr(run, "extra_tips", []) + _suggest(results, run.req)),
             "skipped": run.skipped, "agent_outcomes": _outcome_lines(results, run.skipped),
             "flight_alternatives": _alternatives(f, (results.get("flight-searcher") or {}).get("options", []),
                                                  lambda o: (o.get("airline"), str(o.get("outbound", "")).split(" ", 1)[-1])),
             "hotel_alternatives": _alternatives(h, (results.get("hotel-searcher") or {}).get("options", []),
                                                 lambda o: str(o.get("name", "")).lower()),
             "recommendation": {"flight": (f or {}).get("why"), "hotel": (h or {}).get("why")},
             "red_flags": red_flags(f, h), "nearby": nearby, "manual_links": manual_links(run.req)}
    run.emit("orchestrator", "assemble", status=status, total=total)
    cur = run.req["trip"]["currency"]
    lines = [f"Status: {status.upper()} ({why}) after {rounds} re-delegation round(s), {run.subagent_calls} agent calls, "
             f"{run.metrics['tool_calls']} tool calls."]
    if run.places:
        lines.append(f"Trip: {run.places['origin']['city']} ({run.places['origin']['code']}) -> {run.places['destination']['city']} "
                     f"({', '.join(run.places['destination']['airports'])}).")
    if f:
        lines.append(f"Flight: {f.get('airline')} {f.get('stops')} stop(s), {f.get('price', {}).get('total')} {cur} total, "
                     f"baggage {f.get('baggage')} [{f.get('source')}, {f.get('evidence')}]" + (" - " + str(f.get('price_basis') or 'indicative') if f.get('evidence') in ('live', 'estimate') else "") + ".")
    else:
        lines.append("Flight: none - " + str((results.get("flight-searcher") or {}).get("stop_reason") or "no option meets the hard constraints")[:150])
    if h:
        lines.append(f"Hotel: {h.get('name')} ({h.get('area')}), {h.get('total_price')} {cur} for the stay, "
                     f"rating {h.get('rating')}, cancellation {h.get('cancellation')} [{h.get('source')}, {h.get('evidence')}].")
    else:
        lines.append("Hotel: none - " + str((results.get("hotel-searcher") or {}).get("stop_reason") or "no option meets the hard constraints")[:150])
    if "activity-planner" in run.skipped:
        lines.append(f"Activities: skipped - {str(run.skipped['activity-planner'])[:120]}.")
    if acts:
        n = sum(len(d.get("items", [])) for d in acts.get("days", []))
        lines.append(f"Activities: {n} planned, known cost {acts.get('known_total')} {cur}; "
                     f"{len(acts.get('unknown_price_items', []))} with unknown price listed separately.")
    lines.append(f"Total known cost: {total} / budget {run.req['budget']} {cur}. Validator: {final['check_report']}.")
    if cv:
        lines.append(("Combination: " if cv["viable"] else "NO VIABLE PLAN: ") + cv["reason"][:200] + (f" Fix: {cv['fix']}." if cv.get("fix") else ""))
    lines.append(f"Unknowns reported: {len(unknowns)} (see list).")
    for s in final["suggestions"]:
        lines.append("Suggestion: " + s)
    if final["red_flags"]:
        lines.append("Red flags: " + " ".join(final["red_flags"])[:220])
    if nearby:
        lines.append("Near the hotel: " + ", ".join(f"{x.get('name')} ({x.get('walk_minutes')} min)" for x in (nearby.get("nearby") or [])[:3]) + ".")
    lines.append("Prices are listed, not confirmed. Nothing was booked.")
    return _finish(run, final, summary=lines[:10], results=results)


def solo(run, engine):
    """Baseline: trip-solo does everything; no fan-out, no re-delegation. Validated afterwards for the scorecard."""
    req = run.req
    m = mission_for(run, "trip-solo", req["budget"])
    m["budget"]["note"] = "total trip budget (single agent decides its own split)"
    try:
        res = _call_agent(run, engine, "trip-solo", m, 0)
    except BudgetStop as e:
        run.budget_hit = str(e)
        res = {"status": "failed", "options": []}
    parts = {"flight-searcher": res.get("flight") or {"options": []}, "hotel-searcher": res.get("hotel") or {"options": []},
             "activity-planner": res.get("activities") or {"options": []}}
    sts = [p.get("status") for p in parts.values()]
    res["status"] = "success" if all(x == "success" for x in sts) else (
        "failed" if all(x in ("failed", None) for x in sts) else "partial")
    res.setdefault("stop_reason", "single agent returned flight/hotel/activities: " + ", ".join(str(x) for x in sts))
    for rec in run.agent_runs:
        if rec["call_id"].startswith("trip-solo"):
            rec["status"] = res["status"]
    for a, r in parts.items():
        r.setdefault("options", [])
        r.setdefault("unknowns", [])
        _write(run, FILE_OF[a], r)
    ok, lines = run_check(run)
    run.checks = lines
    run.emit("validator", "check_trip", passed=ok, lines=lines, round=0, note="post-hoc only; solo has no re-delegation loop")
    return _assemble(run, parts, 0, {"trip-solo": req["budget"]})


def _finish(run, final, summary, results=None):
    final["summary"] = summary
    final["architecture"] = run.req.get("architecture")
    final["engine"] = run.req.get("engine")
    final["elapsed_s"] = round(time.time() - run.t0, 2)
    m = run.metrics
    final.setdefault("tool_calls_est", m["tool_calls"])
    final.setdefault("subagent_calls", run.subagent_calls)
    final["tokens"] = (m["input_tokens"] + m["output_tokens"]) if m["tokens_known"] and run.subagent_calls else None
    final["cost_usd"] = m["cost_usd"] if m["tokens_known"] and run.subagent_calls else (m["cost_usd"] if not run.subagent_calls else None)
    final.setdefault("cost_estimate", COST_ESTIMATE.get(run.req.get("engine", "demo")))
    run.final = final
    run.status = final["status"]
    _write(run, "final.json", final)
    if results:
        _write(run, "results.json", results)
    _write(run, "agent_runs.json", run.agent_runs)
    run.emit("orchestrator", "finish", status=final["status"], elapsed_s=final["elapsed_s"])
    return final


def start(req):
    run = Run(req)
    REGISTRY[run.id] = run
    _write(run, "request.json", req)

    def go():
        try:
            orchestrate(run)
        except Exception as e:
            run.emit("orchestrator", "error", detail=f"{type(e).__name__}: {e}")
            run.final = {"status": "failed", "summary": [f"Internal error: {e}"]}
            run.status = "failed"
    threading.Thread(target=go, daemon=True).start()
    return run
