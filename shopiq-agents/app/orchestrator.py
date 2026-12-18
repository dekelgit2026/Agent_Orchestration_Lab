"""ShopIQ orchestrator (V2): a PIPELINE with dependencies (contrast with the trip planner's flat fan-out).

  intake -> feasibility gate (code, $0) -> product-scout -> [deal-hunter || review-analyst] -> evidence rules (code)
         -> research step? (one bounded, shared web step) -> code scores -> recommender (judgement) -> code gates
         -> check_shop.py -> route the assessment (accept | revise | research_required | abstain) -> assemble

V2 rules: code does every number (landed totals, scores, evidence classes); the LLM judges; code gates only DOWNGRADE
an LLM decision; the web opens on evidence (empty / insufficient / stale / unrated), not only on errors; every run has
hard limits (agent calls, tool calls, web calls, wall clock, $ cost). V1 is kept as git tag v1-baseline.
"""
import json
import math
import pathlib
import re
import subprocess
import sys
import threading
import time
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from urllib.parse import quote_plus

import agents
import db
import engines
import fx
import live_prices
import stores
import tools

ROOT = pathlib.Path(__file__).resolve().parent.parent
RUNS = ROOT / "runs"
LIMITS = {"product-scout": 8, "deal-hunter": 14, "review-analyst": 8, "recommender": 2, "shop-solo": 30}   # per agent call
# Run budget (V2, lean): checked before every agent call; the web budget is shared by the whole run.
RUN_LIMITS = {"agent_calls": 8, "rounds": 2, "research_rounds": 2, "tool_calls": 40, "wall_s": 240, "cost_usd": 0.50, "cost_target_usd": None,
              "web_search": 3, "web_fetch": 3}
MAX_SUBAGENT_CALLS, MAX_ROUNDS = RUN_LIMITS["agent_calls"], RUN_LIMITS["rounds"]
COST_ESTIMATE = {"demo": "$0 (scripted, no model)", "api": "~$0.05-0.35 (cap $0.50)", "claude-code": "subscription (cap $0.50 API-equivalent)"}


class BudgetStop(Exception):
    """A run limit was reached: stop starting new work and assemble what exists."""
FILE_OF = {"product-scout": "scout.json", "deal-hunter": "deals.json", "review-analyst": "reviews.json", "recommender": "recommendation.json"}
REGISTRY = {}
MH_RE = re.compile(r"^\s*([a-z_]+)\s*(>=|<=|=|between)\s*(.+?)\s*$", re.I)


class Run:
    def __init__(self, req):
        self.id = datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4]
        self.req = req
        self.dir = RUNS / self.id
        self.dir.mkdir(parents=True, exist_ok=True)
        self.events, self.lock = [], threading.Lock()
        self.status, self.final, self.checks = "running", None, []
        self.agents, self.agent_runs, self.last_mission = {}, [], {}
        self.t0 = time.time()
        self.subagent_calls = 0
        self.limits = dict(RUN_LIMITS, **(req.get("limits") or {}))
        self.web_budget = {"search": self.limits["web_search"], "fetch": self.limits["web_fetch"]}
        self.wallet = engines.Wallet(self.limits["cost_usd"], parent=engines.DAY) if req.get("engine") == "api" else None
        self.research_rounds = 0
        self.coverage = None
        self.researched = set()
        self.budget_hit = None
        self.results = {}
        self.metrics = {"tool_calls": 0, "input_tokens": 0, "output_tokens": 0, "cache_read_tokens": 0, "cost_usd": 0.0,
                        "cost_without_cache_usd": 0.0, "tokens_known": True}
        self.db_before = db.summary()["stats"]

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


def _write(run, name, obj):
    (run.dir / name).write_text(json.dumps(obj, indent=2, default=str), encoding="utf-8")


def run_check(run):
    p = subprocess.run([sys.executable, str(ROOT / "tools" / "check_shop.py"), str(run.dir)], capture_output=True, text=True)
    lines = [l for l in p.stdout.splitlines() if l.strip()]
    return p.returncode == 0, lines


# ------------------------------------------------------------------ agent call (records everything for the Inspector)
_NUM = re.compile(r"-?\d+(?:[.,]\d+)?")


def _num(v):
    """'4.3 (210 reviews)' -> 4.3 ; '3,490' -> 3490 ; keeps 'unknown' and None."""
    if isinstance(v, (int, float)) or v is None:
        return v
    if re.fullmatch(r"\s*\d+\s*-\s*\d+\s*", str(v)):      # a range like "1-5" is a template echo, not a value
        return v
    m = _NUM.search(str(v).replace(",", "") if str(v).count(",") == 1 and "." not in str(v) and len(str(v).split(",")[1]) == 3 else str(v))
    if not m or str(v).strip().lower().startswith("unknown"):
        return v
    x = float(m.group(0).replace(",", "."))
    return int(x) if x.is_integer() else x


def normalize(agent, res):
    """Contract coercion: live models sometimes return numbers as text. Convert before the validator reads them,
    and record that it happened (data drift is worth seeing)."""
    fixed = 0

    def fix(d, keys):
        nonlocal fixed
        for k in keys:
            if k in d and not isinstance(d[k], (int, float)) and d[k] is not None:
                n = _num(d[k])
                if n is not d[k] and isinstance(n, (int, float)):
                    d[k] = n
                    fixed += 1
    offer_keys = ("price", "shipping", "landed_total", "delivery_days")
    for o in res.get("options") or []:
        if agent == "review-analyst":
            fix(o, ("rating", "reviews_count"))
        elif agent == "deal-hunter":
            for x in [o.get("best_offer") or {}] + (o.get("other_offers") or []):
                fix(x, offer_keys)
        elif agent == "recommender":
            fix(o, ("rating", "total_score", "rank"))
            fix(o.get("offer") or {}, offer_keys)
            for k in list((o.get("scores") or {}).keys()):
                fix(o["scores"], (k,))
    if fixed:
        res.setdefault("unknowns", []).append(f"orchestrator normalised {fixed} numeric field(s) returned as text")
    return fixed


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


def _over_target(run, what):
    """The cost target is softer than the cap: above it the run starts nothing optional and finishes with what it has."""
    goal, cost = run.limits.get("cost_target_usd"), run.wallet.spent if run.wallet else run.metrics["cost_usd"]
    if goal is None or cost < goal:
        return False
    run.emit("orchestrator", "limit.cost", detail=f"cost target ${goal:.2f} reached (${cost:.3f}): {what} skipped, finishing with what exists")
    return True


def _call_agent(run, agent, mission, stage, round_no=0, web_open=False):
    engine = run.req.get("engine", "demo")
    _check_budget(run)
    run.subagent_calls += 1
    call_id = f"{agent}#{run.subagent_calls}"
    rec = {"call_id": call_id, "agent": agent, "round": round_no, "stage": stage, "engine": engine, "mission": mission,
           "t_start": round(time.time() - run.t0, 2), "status": "running", "tool_calls": [], "model_turns": [], "flags": [],
           "result": None, "metrics": {}, "diagnostics": {}}
    with run.lock:
        run.agent_runs.append(rec)
        run.agents[agent] = {"status": "running", "round": round_no, "tool_calls": 0, "call_id": call_id,
                             "retry_reason": mission.get("retry_reason")}
    run.emit("orchestrator", "delegate", agent=agent, call_id=call_id, round=round_no, stage=stage,
             budget=mission.get("budget", {}).get("amount"), retry_reason=mission.get("retry_reason"))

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

    faults = dict(run.req.get("faults") or {}, _engine=engine, _catalog=run.req.get("catalog") or "sample",
                  _sources=stores.chosen(run.req) if run.req.get("catalog") == "real" else None)     # tools use _engine to keep Demo-learned data apart
    tool_left = max(1, run.limits["tool_calls"] - run.metrics["tool_calls"])
    ctx = engines.Ctx(agent, faults, min(LIMITS[agent], tool_left), on_event, web_open=web_open, web_budget=run.web_budget,
                      cost_left=round(run.limits["cost_usd"] - run.metrics["cost_usd"], 4), wallet=run.wallet)
    exc = None
    try:
        res, met = engines.run_agent(engine, agent, mission, ctx)
    except Exception as e:
        exc = f"{type(e).__name__}: {e}"
        run.emit(agent, "exception", call_id=call_id, detail=exc, traceback=traceback.format_exc().strip().splitlines()[-6:])
        res, met = ({"status": "failed", "options": [], "unknowns": [], "stop_reason": f"engine error: {exc}"},
                    {"engine": engine, "tool_calls": ctx.calls, "seconds": None})
    res.setdefault("options", [])
    res.setdefault("unknowns", [])
    if agent in ("deal-hunter", "review-analyst") and "parsable" in str(res.get("stop_reason", "")) and ctx.log:
        sal = agents.salvage(agent, ctx.log, mission.get("candidates"))
        if sal["options"]:
            run.emit(agent, "output.salvaged", call_id=call_id, detail=f"invalid model JSON - {sal['stop_reason']}")
            res = sal
    if agent == "shop-solo":
        for k, a in (("reviews", "review-analyst"), ("deals", "deal-hunter"), ("recommendation", "recommender")):
            if isinstance(res.get(k), dict):
                normalize(a, res[k])
    else:
        normalize(agent, res)
    diag = {"exception": exc, "tool_calls": ctx.calls, "tool_errors": ctx.errors, "repeated_identical_calls": ctx.repeats,
            "tool_limit_hit": ctx.limit_hit, "turn_cap_hit": ctx.turn_cap_hit, "model_turns": len(rec["model_turns"]) or None,
            "unparsable_output": "parsable" in str(res.get("stop_reason", "")),
            "refusal": any(f["action"] == "model.refusal" for f in rec["flags"]), "fallback_used": ctx.fallback_used}
    diag["loop_suspected"] = bool(ctx.repeats >= 2 or ctx.turn_cap_hit or ctx.limit_hit)
    diag["healthy"] = not (exc or diag["loop_suspected"] or diag["unparsable_output"] or diag["refusal"])
    with run.lock:
        rec.update(status=res.get("status", "failed"), result=res, metrics=met, diagnostics=diag, t_end=round(time.time() - run.t0, 2))
        run.agents[agent].update(status=res.get("status", "failed"), metrics=met, stop_reason=res.get("stop_reason"), diagnostics=diag)
        m = run.metrics
        m["tool_calls"] += met.get("tool_calls") or 0
        for k in ("input_tokens", "output_tokens"):
            if met.get(k) is None:
                m["tokens_known"] = False
            else:
                m[k] += met[k]
        m["cache_read_tokens"] += met.get("cache_read_tokens") or 0
        if met.get("cost_usd") is not None:
            m["cost_usd"] = round(m["cost_usd"] + met["cost_usd"], 4)
            m["cost_without_cache_usd"] = round(m["cost_without_cache_usd"] + (met.get("cost_without_cache_usd") or met["cost_usd"]), 4)
        if ctx.cost_stop:
            run.budget_hit = "cost limit"
        if run.wallet:               # also counts a call that failed half way
            m["cost_usd"] = round(run.wallet.spent, 4)
    run.emit(agent, "result", call_id=call_id, status=res.get("status"), options=len(res["options"]),
             stop_reason=res.get("stop_reason"), seconds=met.get("seconds"), healthy=diag["healthy"])
    return res


# ------------------------------------------------------------------ intake
def parse_must_haves(text):
    out, bad = [], []
    for part in re.split(r"[,;\n]", text or ""):
        if not part.strip():
            continue
        m = MH_RE.match(part)
        if not m:
            bad.append(part.strip())
            continue
        key, op, val = m.group(1).lower(), m.group(2).lower(), m.group(3)
        if op == "between":
            nums = re.findall(r"[\d.]+", val)
            if len(nums) != 2:
                bad.append(part.strip())
                continue
            out.append({"key": key, "op": op, "value": [float(nums[0]), float(nums[1])]})
        else:
            try:
                out.append({"key": key, "op": op, "value": float(val)})
            except ValueError:
                out.append({"key": key, "op": op, "value": val.strip()})
    return out, bad


def intake(run):
    r = run.req
    need = r.get("need") or {}
    missing = [k for k in ("category", "query") if not str(need.get(k) or "").strip()]
    if not r.get("budget"):
        missing.append("budget")
    mh, bad = parse_must_haves(need.get("must_haves_text", ""))
    return missing, bad, {"category": str(need.get("category", "")).strip().lower(), "query": need.get("query", ""),
                          "must_haves": mh, "preferred_brands": [b.strip() for b in str(need.get("brands") or "").split(",") if b.strip()],
                          "priority": need.get("priority") or "balanced", "notes": need.get("notes", ""),
                          "currency": r.get("currency") or "ILS"}


def mission(run, agent, extra=None, retry_reason=None, budget=None):
    m = {"run_id": run.id, "agent": agent, "need": run.need, "budget": {"amount": budget if budget is not None else run.req["budget"],
                                                                        "currency": run.need["currency"], "note": "landed total incl. shipping"},
         "fx": run.fx, "limits": {"max_tool_calls": LIMITS[agent]}, "retry_reason": retry_reason}
    m.update(extra or {})
    return m


# ------------------------------------------------------------------ V2: code rules around the agents
def store_discovery(run, need, budget, fitting, priced, within):
    """Real catalog, live prices on: ask each chosen store which in-budget catalog models it sells (code, $0).
    With Zap switched off, only models a chosen store sells stay in the running. Wallashops' own products that are
    not in our catalog are kept as run.store_extras (shown as "also at the store - specs not checked")."""
    run.store_extras, run.store_lists = [], {}
    if not live_prices.enabled():
        return within, {}
    chosen = stores.chosen(run.req)
    fit_ids = {r["id"] for r in fitting}
    carried, store_price = {}, {}
    for src in [s for s in chosen if s != "zap"]:
        res = stores.carried(src, need["category"], budget)
        run.emit("orchestrator", "stores.carry", source=src, status=res["status"], detail=res["detail"])
        carried[src] = {m for m in res["models"] if m in fit_ids}
        if res["status"] == "ok":
            run.store_lists[src] = dict(res["models"])          # live_check reuses this (no second read)
        for m, row in res["models"].items():
            if row and m in fit_ids:
                store_price[m] = min(store_price.get(m, 1e12), row["price"])
                db.add_offer(m, {**row, "importer": "unknown"})
        run.store_extras += res.get("extras") or []
    ids_carried = set().union(*carried.values()) if carried else set()
    pf_by = {r["id"]: pf for pf, r in priced}
    # a model a store sells within budget counts as in budget even if Zap's snapshot price was higher
    within = [(p, r) for r in fitting for p in [min(pf_by.get(r["id"], 1e12), store_price.get(r["id"], 1e12))] if p <= budget]
    if "zap" not in chosen:
        within = [(p, r) for p, r in within if r["id"] in ids_carried]
    # extras cannot be checked against must-haves; only an obvious misfit stated in the store's own name is dropped
    cap = [m for m in need["must_haves"] if m["key"] == "capacity_l"]
    if cap:
        def fits(x):
            got = re.search(r"(\d{2,4})\s*(?:ליטר|ל')", x["name"])
            return not got or all(agents.meets({"capacity_l": float(got.group(1))}, m) for m in cap)
        run.store_extras = [x for x in run.store_extras if fits(x)]
    run.store_extras = sorted(run.store_extras, key=lambda x: x["price"])[:6]
    return within, carried


def feasibility_gate(run):
    """Free pre-check (no model, no web): how many catalog models meet the must-haves AND the budget?
    Fewer than 2 -> ask the user before spending anything. Skipped when the user chose to proceed, when the catalog
    does not cover the category (the scout must research), or when the catalog is down."""
    req, need = run.req, run.need
    if "catalog" in ((req.get("faults") or {}).get("down") or []):
        return None
    dataset = "real" if (req.get("catalog") or "sample") == "real" else "sample"
    rows = db.find_models(need["category"] or None, None, dataset)
    if not rows:
        return None
    budget = req["budget"]
    fitting = [r for r in rows if all(agents.meets(r["specs"], m) for m in need["must_haves"])]
    priced = []
    for r in fitting:
        floors = [tools.landed(o["price"], o["shipping"]) or o["price"] for o in db.offers_for(r["id"])
                  if o["origin"] in ("fixture", "catalog") and o["in_stock"] and isinstance(o["price"], (int, float))]
        if floors:
            priced.append((min(floors), r))
    within = [x for x in priced if x[0] <= budget]
    if dataset == "real":
        # wide real catalog (hundreds of models): the shortlist is the BEST specs within budget, not the cheapest
        # (cheapest-first sent a 4,800 ILS laptop search to 2,000 ILS machines). Spec quality is code: agents.value_raw.
        within, carried = store_discovery(run, need, budget, fitting, priced, within)
        best = sorted(within, key=lambda x: (-agents.value_raw(need["category"], x[1]["specs"]), x[0]))
        shortlist, more = [r["id"] for _, r in best][:5], 1
        for src, ids in carried.items():               # each chosen store gets up to 2 of its own best in-budget models
            shortlist += [r["id"] for _, r in best if r["id"] in ids and r["id"] not in shortlist][:2]
        shortlist = shortlist[:8]
    else:
        shortlist, more = [r["id"] for _, r in sorted(within, key=lambda x: x[0])][:4], 2
    run.coverage = {"meet_must_haves": len(fitting), "in_budget": len(within), "in_budget_models": shortlist,
                    "next_cheapest_models": [r["id"] for pf, r in sorted(priced, key=lambda x: x[0]) if pf > budget][:more]}
    if len(within) >= 2 or req.get("proceed"):
        return None
    priced.sort(key=lambda x: x[0])
    over = [x for x in priced if x[0] > budget]
    target = (within + over)[:3]
    suggest = int(math.ceil(target[-1][0] / 100.0) * 100) if len(target) > len(within) else None
    excl = {agents.mh_label(m): sum(1 for r in rows if not agents.meets(r["specs"], m)) for m in need["must_haves"]}
    strict = max(excl, key=excl.get) if excl and max(excl.values()) else None
    cur = need["currency"]
    return {"in_budget": len(within), "meet_must_haves": len(fitting), "catalog_models": len(rows),
            "cheapest": [{"brand": r["brand"], "model": r["model"], "price": pf} for pf, r in priced[:4]],
            "suggest_budget": suggest, "strictest_must_have": strict, "strictest_excludes": excl.get(strict) if strict else 0,
            "question": (f"Only {len(within)} of {len(fitting)} matching model(s) fit {budget:,} {cur}"
                         + (f"; {len(target)} options start from {suggest:,} {cur}" if suggest else "")
                         + (f"; the must-have '{strict}' excludes {excl[strict]} of {len(rows)} models" if strict else "")
                         + ". Continue anyway (costs a run), raise the budget, or relax a must-have?")}


def _model_code(model_id):
    c = db.conn()
    row = c.execute("SELECT aliases FROM models WHERE id = ?", (model_id,)).fetchone()
    c.close()
    try:
        return (json.loads(row[0] or "[]") or [None])[0] if row else None
    except ValueError:
        return None


def live_check(run, deals):
    """Live offers (code, $0) for the leading candidates from the sources the shopper chose: Zap (10-25 stores per model)
    and the stores read directly (Ivory, Bug, Lastprice, Wallashops - app/stores.py). Real catalog only, and only when
    SHOPIQ_LIVE_PRICES=1. Exact model-code match only. Whole step capped at 35 s; what is not back by then is skipped."""
    if not live_prices.enabled() or run.req.get("catalog") != "real" or live_prices.max_pages() == 0:
        return
    chosen = stores.chosen(run.req)
    budget = run.req.get("budget") or 0
    # candidates come from the SCOUT (not the deal agent: with Zap switched off it may have priced nothing)
    by_id = {d.get("model_id"): d for d in deals.get("options") or []}
    for c in (run.results.get("product-scout") or {}).get("options") or []:
        if c.get("model_id") not in by_id:
            by_id[c["model_id"]] = {"model_id": c["model_id"], "best_offer": None, "other_offers": [], "offers_found": 0}
            deals.setdefault("options", []).append(by_id[c["model_id"]])

    def floor(d):                                   # today's agent price, else the catalog snapshot price, for ordering only
        f = agents.price_floor(d.get("best_offer"))
        snap = [o["price"] for o in db.offers_for(d["model_id"]) if o["origin"] == "catalog" and isinstance(o["price"], (int, float))]
        return f or (min(snap) if snap else 0)
    near = [d for d in by_id.values() if live_prices.zap_url(d.get("model_id")) or _model_code(d.get("model_id"))]
    near = sorted([d for d in near if not budget or floor(d) <= budget * 1.1], key=floor, reverse=True)[:live_prices.max_pages()]
    if not near:
        return
    jobs = [(d, "zap") for d in near if "zap" in chosen and live_prices.zap_url(d["model_id"])]
    lists = getattr(run, "store_lists", {}) or {}
    for src in [s for s in chosen if s in stores.FINDERS]:
        for i, d in enumerate(near):
            if not _model_code(d["model_id"]):
                continue
            if src in lists and d["model_id"] not in lists[src]:
                continue                                      # the store's own list says it does not sell this model
            if src not in lists and i >= 4:
                continue                                      # stores without a list (Ivory): the 4 leading candidates only
            jobs.append((d, src))
    run.emit("orchestrator", "live.start", detail=f"today's offers for {len(near)} candidate(s) from {', '.join(stores.SOURCES[c]['label'] for c in chosen) or 'no source'} "
             "(code, no model, $0)")

    def one(d, src):
        if src == "zap":
            got = live_prices.today(d["model_id"], live_prices.zap_url(d["model_id"]))
            offers = [live_prices.as_deal_offer(o, got["stores"]) for o in got["offers"]]
            return got["status"], offers, got["detail"]
        known = (getattr(run, "store_lists", {}) or {}).get(src, {}).get(d["model_id"])
        got = {"status": "found", "offer": known, "detail": f"{stores.SOURCES[src]['label']}: {known['price']:,.0f} ILS (from its list)"} \
            if known else stores.look_up(src, _model_code(d["model_id"]), run.need.get("category"))
        o = got["offer"]
        if not o:
            return got["status"], [], got["detail"]
        db.add_offer(d["model_id"], {**o, "warranty": o.get("warranty") or "not stated", "importer": "unknown"})
        return got["status"], [{**o, "shipping": "unknown", "landed_total": None, "currency": "ILS",
                                "warranty": o.get("warranty") or "not stated", "importer": "unknown", "evidence": "live",
                                "delivery_days": o.get("delivery_days") or "unknown", "checked_by": f"code: {src} live check",
                                "remarks": f"{stores.SOURCES[src]['label']} product page today ({o.get('availability')}); shipping not stated"}], got["detail"]

    found, notes, t0 = {}, [], time.time()
    with ThreadPoolExecutor(min(8, max(1, len(jobs)))) as ex:
        futs = {ex.submit(one, d, src): (d, src) for d, src in jobs}
        for f in futs:
            d, src = futs[f]
            try:
                status, offers, detail = f.result(timeout=max(0.1, 35 - (time.time() - t0)))
            except Exception as e:
                status, offers, detail = "failed", [], f"skipped ({type(e).__name__})"
            found.setdefault(d["model_id"], {})[src] = (status, offers)
            notes.append(f"{d['model_id']} @ {src}: {status} - {detail}")
            run.emit("orchestrator", "live.price", model_id=d["model_id"], source=src, status=status, detail=detail)
    for d in near:
        per = found.get(d["model_id"], {})
        offers = sorted([o for st, offs in per.values() for o in offs], key=lambda o: o["price"])
        if offers:
            stock = [o for o in offers if o.get("in_stock")] or offers
            # every source keeps its own best offer in the list (Zap alone brings up to 8 cheap ones)
            per_source = {}
            for o in offers:
                per_source.setdefault(o.get("site"), o)
            first = [o for o in per_source.values() if o is not stock[0]]
            rest = [o for o in offers if o is not stock[0] and o not in first]
            d["best_offer"], d["other_offers"], d["offers_found"] = stock[0], (first + rest)[:8], len(offers)
        elif per.get("zap", ("",))[0] == "none" and isinstance(d.get("best_offer"), dict):
            d["best_offer"]["in_stock"] = False
            d["best_offer"]["remarks"] = "no store lists it on Zap today"
            d["other_offers"] = []
    run.live_checked = notes
    deals.setdefault("unknowns", []).append("live offers (code): " + "; ".join(notes[:20]))


def drop_unchosen(run, deals):
    """The shopper's source choice, enforced in code: offers from a source they switched off are removed."""
    if run.req.get("catalog") != "real" or not isinstance(run.req.get("sources"), list):
        return
    chosen, gone = set(stores.chosen(run.req)), 0
    for d in deals.get("options") or []:
        offers = [o for o in [d.get("best_offer")] + (d.get("other_offers") or []) if isinstance(o, dict)]
        keep = [o for o in offers if stores.source_of(o.get("site")) in chosen]
        gone += len(offers) - len(keep)
        stock = [o for o in keep if o.get("in_stock")] or keep
        d["best_offer"] = stock[0] if stock else None
        d["other_offers"] = [o for o in keep if o is not d["best_offer"]]
    if gone:
        run.emit("orchestrator", "sources.enforce", detail=f"{gone} offer(s) from sources you switched off were removed")


def enforce_offers(run, deals, agent_web_calls=0):
    """Evidence rules in CODE: evidence class from where the number came from, unknown shipping stays unknown,
    landed total = price + shipping, best offer = cheapest defensible in-stock offer. Returns the corrections made."""
    demo = run.req.get("engine", "demo") == "demo"
    allowed = set(tools.WEB_SOURCES["deals"])
    fixed = []
    for d in deals.get("options") or []:
        prio = {"zap_live": -1, "store_live": -1, "fixture": 0, "catalog": 0, "demo": 1, "run": 2, "web": 2}
        known = sorted(db.offers_for(d.get("model_id")), key=lambda r: prio.get(r["origin"], 3))
        offers = [x for x in [d.get("best_offer")] + (d.get("other_offers") or []) if isinstance(x, dict)]
        for o in offers:
            price = o.get("price")
            if not isinstance(price, (int, float)) and isinstance(o.get("landed_total"), (int, float)) and o.get("shipping") in (0, "0", "free"):
                price = o["price"] = o["landed_total"]
            row = next((r for r in known if r["site"] == o.get("site") and isinstance(price, (int, float))
                        and isinstance(r["price"], (int, float)) and abs(r["price"] - price) <= 1), None)
            if row:
                ev = tools.EVIDENCE_OF_ORIGIN.get(row["origin"], "estimate")
                o["shipping"] = row["shipping"] if row["shipping"] is not None else "unknown"
            elif demo:
                ev = "synthetic"              # Demo web results are simulated
            elif agent_web_calls and str(o.get("url") or "").startswith("http") and \
                    any(dom in str(o.get("site") or o.get("url")) for dom in allowed):
                ev = "live"
            else:
                ev = "estimate"
            if o.get("evidence") != ev:
                fixed.append(f"{d.get('model_id')}@{o.get('site')}: evidence {o.get('evidence')} -> {ev}")
                o["evidence"] = ev
            if o.get("shipping") in (None, "", "not stated", "unknown", "n/a"):
                o["shipping"] = "unknown"
            lt = tools.landed(price, o.get("shipping"))
            if o.get("landed_total") != lt:
                fixed.append(f"{d.get('model_id')}@{o.get('site')}: landed_total {o.get('landed_total')} -> {lt} "
                             f"(price {price} + shipping {o.get('shipping')})")
                o["landed_total"] = lt
        key = lambda o: (agents.price_floor(o) if agents.price_floor(o) is not None else 1e12,
                         0 if isinstance(o.get("landed_total"), (int, float)) else 1)
        stock = sorted([o for o in offers if o.get("in_stock")], key=key)
        if stock:
            d["best_offer"] = stock[0]
            others = [o for o in sorted(offers, key=key) if o is not stock[0]]
            firsts = list({o.get("site"): o for o in reversed(others)}.values())        # cheapest per site, kept
            d["other_offers"] = (firsts + [o for o in others if o not in firsts])[:8]
    if fixed:
        deals.setdefault("unknowns", []).append(f"code corrected {len(fixed)} total(s)/evidence label(s): " + "; ".join(fixed[:6]))
    run.emit("orchestrator", "evidence.enforce", corrected=len(fixed), detail=fixed[:12])
    return fixed


def enforce_reviews(reviews):
    for r in reviews.get("options") or []:
        if not (isinstance(r.get("rating"), (int, float)) and 1 <= r["rating"] <= 5):
            r["rating"] = "unknown"
        if not isinstance(r.get("reviews_count"), int):
            r["reviews_count"] = "unknown"


def research_triggers(run, sc):
    """Why the evidence is not enough. Each trigger names the specialist that can fix it."""
    elig = sc["picks"]
    live = run.req.get("engine", "demo") != "demo"
    trig = []
    if len(elig) < 2:
        trig.append({"target": "deal-hunter", "reason": "insufficient",
                     "detail": f"only {len(elig)} candidate(s) in stock and within budget - look for cheaper in-stock offers"})
    elif live and elig and all((p["offer"].get("evidence") in ("snapshot", "estimate")) for p in elig[:3]):
        trig.append({"target": "deal-hunter", "reason": "stale",
                     "detail": "finalist prices are a dated snapshot - confirm price, shipping and stock on a retailer page"})
    unrated = [p for p in elig[:3] if not isinstance(p.get("rating"), (int, float))]
    if live and unrated:
        trig.append({"target": "review-analyst", "reason": "unrated",
                     "detail": "no buyer rating for " + ", ".join(f"{p['brand']} {p['model']}" for p in unrated)})
    return trig


def merge_deals(old, new):
    by = {d.get("model_id"): d for d in old.get("options") or []}
    for d in new.get("options") or []:
        o = by.get(d.get("model_id"))
        if not o:
            by[d.get("model_id")] = d
            continue
        seen, offers = set(), []
        for x in [o.get("best_offer")] + (o.get("other_offers") or []) + [d.get("best_offer")] + (d.get("other_offers") or []):
            if isinstance(x, dict) and (x.get("site"), x.get("price")) not in seen:
                seen.add((x.get("site"), x.get("price")))
                offers.append(x)
        o["best_offer"], o["other_offers"], o["offers_found"] = offers[0], offers[1:], len(offers)
    old["options"] = list(by.values())
    old.setdefault("unknowns", []).extend(new.get("unknowns") or [])
    old.setdefault("actions_taken", []).extend(["research: " + a for a in new.get("actions_taken") or []])
    return old


def merge_reviews(old, new):
    by = {r.get("model_id"): r for r in old.get("options") or []}
    for r in new.get("options") or []:
        if isinstance(r.get("rating"), (int, float)) or r.get("model_id") not in by:
            by[r.get("model_id")] = r
    old["options"] = list(by.values())
    old.setdefault("unknowns", []).extend(new.get("unknowns") or [])
    return old


def research_step(run, triggers, sc, cands):
    """ONE research step (round): each named specialist gets one call with the web open; they share the run's web budget.
    Round 1 = code triggers; round 2 (if allowed) = a research request from the recommender."""
    if not triggers:
        return False
    if run.research_rounds >= run.limits["research_rounds"]:
        run.emit("orchestrator", "research.skip", target=",".join(t["target"] for t in triggers), detail="research rounds used up")
        return False
    if _over_target(run, "more research"):
        return False
    run.research_rounds += 1
    done, seen = False, set()
    for t in triggers:
        if t["target"] in seen:
            continue
        seen.add(t["target"])
        done = research(run, t["target"], t["detail"], t["reason"], sc, cands) or done
        run.researched.add(t["target"])
    return done


def research(run, target, detail, reason, sc, cands):
    """One bounded research call for the named specialist, with the web open and the run's shared web budget."""
    engine = run.req.get("engine", "demo")
    if engine != "demo" and (run.req.get("catalog") or "sample") == "sample":
        run.emit("orchestrator", "research.skip", target=target, reason=reason,
                 detail="Sample catalog models are fictional: a web search would return prices of OTHER (real) products - skipped")
        return False
    if engine == "demo" and target != "deal-hunter":
        run.emit("orchestrator", "research.skip", target=target, reason=reason, detail="the Demo engine has no simulated web for this agent")
        return False
    if run.web_budget["search"] <= 0 and run.web_budget["fetch"] <= 0:
        run.emit("orchestrator", "research.skip", target=target, reason=reason, detail="the run's web budget is used up")
        return False
    ids = [p["model_id"] for p in sc["picks"][:3]] + [n["model_id"] for n in sc["near_misses"][:2]]
    if target == "review-analyst":
        ids = [p["model_id"] for p in sc["picks"][:3] if not isinstance(p.get("rating"), (int, float))]
    finalists = [c for c in cands if c["model_id"] in ids][:3] or cands[:3]
    run.emit("orchestrator", "fallback.open", reason=reason, agent=target, detail=f"research ({reason}): {detail}; "
             f"web budget left {run.web_budget}; finalists: " + ", ".join(f"{c['brand']} {c['model']}" for c in finalists))
    m = mission(run, target, {"candidates": finalists, "research": {"reason": reason, "brief": detail,
                                                                     "web_budget": dict(run.web_budget)}})
    res = _call_agent(run, target, m, "research", run.research_rounds, web_open=True)
    web_calls = sum(1 for r in run.agent_runs if r["call_id"].startswith(target) and r["stage"] == "research"
                    for t in r["tool_calls"] if t["tool"] in tools.WEB_TOOL_NAMES)
    if target == "deal-hunter":
        enforce_offers(run, res, web_calls)
        merge_deals(run.results["deal-hunter"], res)
        enforce_offers(run, run.results["deal-hunter"], web_calls)
        _write(run, "deals.json", run.results["deal-hunter"])
    elif target == "review-analyst":
        enforce_reviews(res)
        merge_reviews(run.results["review-analyst"], res)
        _write(run, "reviews.json", run.results["review-analyst"])
    elif target == "product-scout":
        known = {o["model_id"] for o in run.results["product-scout"].get("options") or []}
        run.results["product-scout"]["options"] += [o for o in res.get("options") or [] if o.get("model_id") not in known]
        _write(run, "scout.json", run.results["product-scout"])
    return True


def apply_code_gates(run, rec, sc):
    """Numbers come from code; the LLM's verdicts/decision may be kept or LOWERED by code, never raised."""
    order = {"recommended": 0, "acceptable": 1, "not_recommended": 2}
    code = {p["model_id"]: p for p in sc["picks"]}
    notes = []
    for p in rec.get("options") or []:
        c = code.get(p.get("model_id"))
        if not c:
            continue                                  # not eligible in code: the validator will FAIL it
        if p.get("total_score") != c["total_score"]:
            notes.append(f"{c['brand']} {c['model']}: score {p.get('total_score')} replaced by code score {c['total_score']}")
        p["scores"], p["total_score"], p["price_floor"] = c["scores"], c["total_score"], c["price_floor"]
        if not p.get("fit_to_use"):
            p["fit_to_use"] = c["fit_to_use"]
        mv = p.get("verdict") if p.get("verdict") in order else c["verdict"]
        if order[mv] < order[c["verdict"]]:
            notes.append(f"{c['brand']} {c['model']}: verdict {mv} lowered to {c['verdict']} ({'; '.join(c['verdict_reasons'])})")
            mv = c["verdict"]
        p["verdict"], p["verdict_reasons"] = mv, c["verdict_reasons"]
        # facts are filled from code (the recommender returns judgement only)
        p["offer"] = dict(c["offer"])
        for k in ("brand", "model", "rating", "reviews_count", "reliability"):
            p[k] = c[k]
        if p.get("fit_notes"):
            p["fit_to_use"] = list(c["fit_to_use"]) + [{"check": n, "ok": "note", "evidence": "recommender"} for n in p["fit_notes"] if n]
    picks = rec.get("options") or []
    reco = rec.get("recommendation") or {}
    if picks:
        top_v = picks[0].get("verdict", "acceptable")
        if order.get(reco.get("verdict"), 0) < order[top_v]:
            notes.append(f"recommendation verdict {reco.get('verdict')} lowered to {top_v}")
        reco["verdict"] = top_v if order.get(reco.get("verdict"), 0) <= order[top_v] else reco.get("verdict")
        rec["recommendation"] = reco
    a = rec.get("assessment") if isinstance(rec.get("assessment"), dict) else {}
    a.setdefault("decision", "accept")
    if a.get("decision") not in ("accept", "revise", "research_required", "abstain"):
        a["decision"] = "accept"
    if a["decision"] == "accept" and (not picks or all(p.get("verdict") == "not_recommended" for p in picks)):
        notes.append("decision accept lowered to abstain: no pick is worth recommending")
        a.update(decision="abstain", reason=(a.get("reason") or "") + " | code: no pick is worth recommending")
    rec["assessment"] = a
    if not rec.get("alternatives"):
        rec["alternatives"] = agents.alternatives(sc["near_misses"], run.need["currency"])
    if notes:
        rec.setdefault("unknowns", []).append("code gates: " + "; ".join(notes[:6]))
    run.emit("orchestrator", "gates.apply", decision=a["decision"], target=a.get("target"), notes=notes[:10])
    return a


def _scored(run, budget=None):
    r = run.results
    sc = agents.score_all(run.need, budget or run.req["budget"], (r.get("product-scout") or {}).get("options") or [],
                          (r.get("deal-hunter") or {}).get("options") or [], (r.get("review-analyst") or {}).get("options") or [])
    sc["budget"] = budget or run.req["budget"]
    return sc


# ------------------------------------------------------------------ workflow
def orchestrate(run):
    req = run.req
    run.emit("orchestrator", "start", architecture=req.get("architecture"), engine=req.get("engine"),
             limits=run.limits, cost_estimate=COST_ESTIMATE.get(req.get("engine", "demo")))
    missing, bad, need = intake(run)
    if missing or bad:
        q = ("I need: " + ", ".join(missing) if missing else "") + ("; " if missing and bad else "") + \
            ("I could not read these must-haves (use key >= value, key <= value, key between a-b): " + ", ".join(bad) if bad else "")
        run.emit("orchestrator", "intake.needs_input", missing=missing, problems=bad)
        return _finish(run, {"status": "needs_input", "question": q, "unknowns": [], "rounds_used": 0},
                       ["Stopped at intake: " + q, "No agent was called and no tool was used."])
    run.need = need
    run.fx = fx.get_rates(need["currency"])
    _write(run, "need.json", {"budget": req["budget"], "category": need["category"], "must_haves": need["must_haves"]})
    run.emit("orchestrator", "intake.ok", need=need, budget=req["budget"],
             fx=(f"{run.fx['source']} {run.fx['rate_date']}" if run.fx else "unavailable"))
    gate = feasibility_gate(run) if req.get("architecture") != "solo" else None
    if gate:
        run.emit("orchestrator", "gate.ask", **{k: v for k, v in gate.items() if k != "question"}, detail=gate["question"])
        return _finish(run, {"status": "needs_decision", "question": gate["question"], "gate": gate, "unknowns": [], "rounds_used": 0,
                             "budget": req["budget"], "need": need},
                       ["Stopped before spending: " + gate["question"], "No agent was called; cost $0."])
    if req.get("architecture") == "solo":
        return solo(run)
    try:
        return _pipeline(run)
    except BudgetStop as e:
        run.budget_hit = str(e)
        run.emit("orchestrator", "limit.budget", detail=f"run limit reached: {e} - assembling what exists")
        return _assemble(run, run.results, getattr(run, "rounds", 0), stop_note=f"budget: {e}")


def _pipeline(run):
    req = run.req
    run.rounds = 0
    # 1. scout (everything depends on its candidate list)
    run.emit("orchestrator", "decide.plan", agents=["product-scout", "deal-hunter", "review-analyst", "recommender"],
             reason="pipeline: scout first; deals and reviews in parallel on its candidates; code scores; recommender judges")
    # coverage from the free pre-check: models that meet the must-haves AND fit the budget must not be left out
    scout = _call_agent(run, "product-scout", mission(run, "product-scout", {"coverage": run.coverage} if run.coverage else None), "scout")
    run.results["product-scout"] = scout
    _write(run, "scout.json", scout)
    cands = [{k: o.get(k) for k in ("model_id", "brand", "model", "category", "specs", "brand_tier")} for o in scout.get("options") or []]
    if scout.get("status") == "needs_input":
        run.emit("orchestrator", "stop.needs_input", agents=["product-scout"])
        return _finish(run, {"status": "needs_input", "question": scout.get("stop_reason")}, ["The scout needs more input: " + str(scout.get("stop_reason"))])
    if not cands:
        run.emit("orchestrator", "decide.stop", reason="no candidate model meets the must-haves - nothing to price")
        return _assemble(run, run.results, 0, stop_note="no candidates")

    # 2. deals || reviews (independent of each other)
    run.emit("orchestrator", "decide.fanout", agents=["deal-hunter", "review-analyst"],
             reason=f"{len(cands)} candidate(s): pricing and reviews are independent, run them in parallel")
    with ThreadPoolExecutor(2) as ex:
        fd = ex.submit(_call_agent, run, "deal-hunter", mission(run, "deal-hunter", {"candidates": cands}), "parallel")
        fr = ex.submit(_call_agent, run, "review-analyst", mission(run, "review-analyst", {"candidates": cands}), "parallel")
        deals, reviews = fd.result(), fr.result()
    run.emit("orchestrator", "fan_out.done", parallel=True)
    live_check(run, deals)
    drop_unchosen(run, deals)
    web0 = sum(1 for r in run.agent_runs if r["agent"] == "deal-hunter" for t in r["tool_calls"] if t["tool"] in tools.WEB_TOOL_NAMES)
    enforce_offers(run, deals, web0)
    enforce_reviews(reviews)
    run.results.update({"deal-hunter": deals, "review-analyst": reviews})
    _write(run, "deals.json", deals)
    _write(run, "reviews.json", reviews)

    # 3. research step: one bounded, shared web step when the evidence is not enough (empty / insufficient / stale / unrated)
    sc = _scored(run)
    if research_step(run, research_triggers(run, sc), sc, cands):
        sc = _scored(run)
    deals = run.results["deal-hunter"]
    usable = [d for d in deals.get("options") or []
              if agents.price_floor(d.get("best_offer")) is not None and (d.get("best_offer") or {}).get("in_stock")]
    if not usable:
        run.emit("orchestrator", "decide.stop", reason="no in-stock offer with a known price for any candidate - "
                 "a recommendation would be invented, so the recommender is not called")
        return _assemble(run, run.results, 0, stop_note="no usable offers")

    # 4. recommender: judgement on code-computed scores. Optional context fault: round-1 Mission carries a wrong (x1.5) budget.
    rec_budget = req["budget"]
    if (req.get("faults") or {}).get("wrong_budget"):
        rec_budget = round(req["budget"] * 1.5)
        run.emit("orchestrator", "fault.injected", agent="recommender",
                 detail=f"round-1 recommender Mission sent with budget {rec_budget} instead of {req['budget']} (context fault)")

    def rec_inputs():
        """Compact Mission for the (most expensive) judgement call: code scores + the facts judgement needs, no raw dumps."""
        r = run.results
        keep = {"model_id", "brand", "model", "specs", "brand_tier", "why"}
        rev_keys = ("model_id", "rating", "reviews_count", "reliability", "notes", "use_pros", "use_cons", "known_defects",
                    "confidence", "source")
        return {"scout": [{k: v for k, v in o.items() if k in keep} for o in r["product-scout"]["options"]],
                "deals": [{"model_id": d.get("model_id"), "best_offer": d.get("best_offer"), "offers_found": d.get("offers_found")}
                          for d in r["deal-hunter"]["options"]],
                "reviews": [{k: o.get(k) for k in rev_keys if o.get(k) not in (None, "", [])} for o in r["review-analyst"].get("options") or []],
                "scored": sc, "research_done": sorted(run.researched)}
    rec = _call_agent(run, "recommender", mission(run, "recommender", rec_inputs(), budget=rec_budget), "recommend")
    run.results["recommender"] = rec
    while True:
        a = apply_code_gates(run, rec, sc)
        _write(run, "recommendation.json", rec)
        ok, lines = run_check(run)
        run.checks = lines
        run.emit("validator", "check_shop", passed=ok, lines=lines, round=run.rounds)
        fails = [l[5:] for l in lines if l.startswith("FAIL")]
        if not ok:
            a.update(decision="revise", target="recommender", reason="validator FAIL: " + " | ".join(fails))
        decision, target = a["decision"], a.get("target") or ""
        run.emit("orchestrator", "assessment", decision=decision, target=target, reason=str(a.get("reason"))[:300])
        if decision in ("accept", "abstain"):
            run.emit("orchestrator", "decide.finish", reason=f"{decision}: " + ("validator PASS - picks are evidenced, in budget, "
                     "in stock and meet the must-haves" if decision == "accept" else str(a.get("reason"))[:200]))
            break
        if decision == "research_required" and target in run.researched:
            run.emit("orchestrator", "decide", agent=target, decision="no repeat research",
                     why=f"{target} already researched in this run - repeating it would cost money for the same evidence; finishing")
            break
        if decision == "research_required" and target in ("deal-hunter", "review-analyst", "product-scout"):
            if research_step(run, [{"target": target, "reason": "requested",
                                    "detail": a.get("request") or a.get("reason") or "requested by the recommender"}], sc, cands):
                sc = _scored(run)
                run.rounds += 1
                rec = _call_agent(run, "recommender", mission(run, "recommender", rec_inputs()), "recommend", run.rounds)
                run.results["recommender"] = rec
                continue
            run.emit("orchestrator", "decide", agent=target, decision="no research", why="research not possible - finishing with what exists")
            break
        if any(f.startswith(("candidates found",)) for f in fails):
            run.emit("orchestrator", "decide.stop", reason="no candidates - nothing for the recommender to fix")
            break
        reason = "validator FAIL: " + " | ".join(fails) + f". Re-rank using ONLY the given offers; the budget is {req['budget']}."
        key = ("recommender", reason)
        if run.last_mission.get("recommender") == key:
            run.emit("orchestrator", "decide", agent="recommender", decision="no re-delegation",
                     why="it already received this exact Mission and failed the same checks")
            break
        if run.rounds >= run.limits["rounds"]:
            run.emit("orchestrator", "limit.rounds", detail=f"max {run.limits['rounds']} re-delegation rounds")
            break
        if _over_target(run, "another try"):
            break
        run.rounds += 1
        run.last_mission["recommender"] = key
        run.emit("orchestrator", "decide.redelegate", agents=["recommender"], round=run.rounds, reason=reason)
        run.emit("orchestrator", "re_delegate", agent="recommender", round=run.rounds, reason=reason)
        rec = _call_agent(run, "recommender", mission(run, "recommender", rec_inputs(), retry_reason=reason), "recommend", run.rounds)
        run.results["recommender"] = rec
    return _assemble(run, run.results, run.rounds)


def solo(run):
    try:
        res = _call_agent(run, "shop-solo", mission(run, "shop-solo"), "solo")
    except BudgetStop as e:
        run.budget_hit = str(e)
        res = {}
    parts = {"product-scout": res.get("scout") or {"options": []}, "deal-hunter": res.get("deals") or {"options": []},
             "review-analyst": res.get("reviews") or {"options": []}, "recommender": res.get("recommendation") or {"options": []}}
    for a, r in parts.items():
        r.setdefault("options", [])
        r.setdefault("unknowns", [])
    # same code rules as the multi-agent pipeline (post-hoc: solo has no re-delegation loop)
    web = sum(1 for r in run.agent_runs for t in r["tool_calls"] if t["tool"] in tools.WEB_TOOL_NAMES)
    enforce_offers(run, parts["deal-hunter"], web)
    enforce_reviews(parts["review-analyst"])
    run.results = parts
    apply_code_gates(run, parts["recommender"], _scored(run))
    for a, r in parts.items():
        _write(run, FILE_OF[a], r)
    sts = [p.get("status") for p in parts.values()]
    for rec in run.agent_runs:
        rec["status"] = "success" if all(s == "success" for s in sts) else ("failed" if all(s in ("failed", None) for s in sts) else "partial")
    ok, lines = run_check(run)
    run.checks = lines
    run.emit("validator", "check_shop", passed=ok, lines=lines, round=0, note="post-hoc only; solo has no re-delegation loop")
    return _assemble(run, parts, 0)


# ------------------------------------------------------------------ learning + assembly
def learn(run, results):
    """Write evidence back to SQLite so the next run can use the price cache (TTL) instead of searching again."""
    n_off = 0
    for d in (results.get("deal-hunter") or {}).get("options") or []:
        for o in [d.get("best_offer")] + (d.get("other_offers") or []):
            if not o or o.get("checked_by") or o.get("evidence") not in ("live", "synthetic") or not isinstance(o.get("price"), (int, float)):
                continue                      # only first-hand evidence is cached; snapshot/cache/estimate are not re-learned
            if o.get("evidence") == "synthetic" and run.req.get("engine") != "demo":
                continue
            row = {**o, "shipping": o.get("shipping") if isinstance(o.get("shipping"), (int, float)) else None,
                   "origin": "demo" if run.req.get("engine") == "demo" else "web"}
            if db.add_offer(d["model_id"], row):
                n_off += 1
    for s in (results.get("product-scout") or {}).get("options") or []:
        if str(s.get("model_id", "")).startswith("web:"):
            db.upsert_model(s, s.get("source_url"))
    for r in (results.get("review-analyst") or {}).get("options") or []:
        if isinstance(r.get("rating"), (int, float)) and r.get("source_url"):
            db.add_review(r["model_id"], r)
    run.emit("orchestrator", "db.learn", detail=f"{n_off} new offer(s) cached for 6h; catalog/reviews updated from web evidence")


def manual_links(pick):
    q = quote_plus(f"{pick.get('brand', '')} {pick.get('model', '')}".strip()) if pick else ""
    return [{"label": "Amazon - open yourself (agents do not search Amazon: its terms prohibit robots/data extraction). "
                      "Check import shipping, VAT and warranty.", "url": f"https://www.amazon.com/s?k={q}"},
            {"label": "AliExpress - open yourself (not searched by agents).", "url": f"https://www.aliexpress.com/wholesale?SearchText={q}"},
            {"label": "eBay - open yourself (not searched by agents).", "url": f"https://www.ebay.com/sch/i.html?_nkw={q}"},
            {"label": "Zap - compare all Israeli stores yourself.", "url": f"https://www.zap.co.il/search.aspx?keyword={q}"}]


def red_flags(picks, reviews, deals):
    rev = {r["model_id"]: r for r in reviews}
    flags = []
    for p in picks:
        name, r, o = f"#{p.get('rank')} {p.get('brand')} {p.get('model')}", rev.get(p.get("model_id"), {}), p.get("offer") or {}
        if not isinstance(r.get("rating"), (int, float)):
            flags.append(f"{name}: no buyer rating found - quality unverified.")
        elif isinstance(r.get("reviews_count"), int) and r["reviews_count"] < 30:
            flags.append(f"{name}: only {r['reviews_count']} reviews - low confidence.")
        if r.get("reliability") == "poor":
            flags.append(f"{name}: POOR reliability reported.")
        if o.get("importer") == "parallel":
            flags.append(f"{name}: parallel import - warranty via the importer, not the official one.")
        if o.get("evidence") == "live":
            flags.append(f"{name}: price read on {o.get('site')} during this run (listed, not confirmed at checkout).")
        if o.get("evidence") == "snapshot":
            flags.append(f"{name}: price is a dated catalog snapshot (lowest on Zap at build time) - shipping and stock not verified.")
        if o.get("evidence") == "cache":
            flags.append(f"{name}: price from the 6h cache - re-check before buying.")
        if o.get("evidence") == "estimate":
            flags.append(f"{name}: price is an ESTIMATE with no tool result behind it.")
        if not isinstance(o.get("landed_total"), (int, float)):
            flags.append(f"{name}: shipping unknown - the total may be higher than {o.get('price')}.")
    return flags


def _assemble(run, results, rounds, stop_note=None):
    rec = results.get("recommender") or {}
    deals = (results.get("deal-hunter") or {}).get("options") or []
    reviews = (results.get("review-analyst") or {}).get("options") or []
    scout = (results.get("product-scout") or {}).get("options") or []
    ok = bool(run.checks) and not any(l.startswith("FAIL") for l in run.checks)
    picks = rec.get("options") or []
    dmap = {d["model_id"]: d for d in deals}
    smap = {s["model_id"]: s for s in scout}
    rmap = {r["model_id"]: r for r in reviews}
    for p in picks:
        d = dmap.get(p.get("model_id")) or {}
        p["all_offers"] = ([d["best_offer"]] if d.get("best_offer") else []) + (d.get("other_offers") or [])
        o = p.setdefault("offer", {})
        src = next((x for x in p["all_offers"] if x.get("site") == o.get("site")
                    and isinstance(x.get("landed_total"), (int, float)) and abs(x["landed_total"] - (o.get("landed_total") or -9)) <= 1), None)
        if src:   # facts about the offer come from the deal hunter's evidence, not from the recommender's copy
            for k in ("evidence", "importer", "warranty", "delivery_days", "url", "seller", "in_stock", "shipping"):
                if src.get(k) not in (None, "") and o.get(k) in (None, "", "unknown"):
                    o[k] = src[k]
        srcs = [smap.get(p.get("model_id")) or {}] + p["all_offers"]
        img = next((x for x in srcs if str(x.get("image_url") or "").startswith("https://")), None)
        p["image_url"] = img.get("image_url") if img else None          # only URLs an agent actually saw on a page
        p["image_source"] = (img.get("image_source") or img.get("site")) if img else None
        p["specs"] = (smap.get(p.get("model_id")) or {}).get("specs")
        p["review"] = rmap.get(p.get("model_id"))
    a = rec.get("assessment") if isinstance(rec.get("assessment"), dict) else {}
    top = picks[0] if picks else {}
    t_off = top.get("offer") or {}
    essentials = {"price": isinstance(t_off.get("price"), (int, float)) or isinstance(t_off.get("landed_total"), (int, float)),
                  "shipping": isinstance(t_off.get("landed_total"), (int, float)), "stock": t_off.get("in_stock") is True,
                  "source url": bool(t_off.get("url")), "evidence": t_off.get("evidence") not in (None, "", "estimate")}
    missing_ess = [k for k, v in essentials.items() if not v]
    if run.budget_hit:
        status, why = "partial", f"run limit reached ({run.budget_hit})"
    elif not picks:
        status, why = ("no_recommendation" if scout else "failed"), (stop_note or "no pick qualifies")
    elif not ok:
        status, why = "partial", "validator FAIL"
    elif a.get("decision") == "abstain" or top.get("verdict") == "not_recommended":
        status, why = "no_recommendation", "nothing worth recommending: " + str(a.get("reason") or "")[:400]
    elif missing_ess:
        status, why = "partial", "essential field unknown for #1: " + ", ".join(missing_ess)
    else:
        status, why = "success", "all essential fields known and validated"
    label = {"recommended": "Recommended", "acceptable": "Best available, with caveats",
             "not_recommended": "Best available - NOT recommended"}.get(top.get("verdict"), "No recommendation")
    learn(run, results)
    stats_now = db.summary()["stats"]
    cache = {k: stats_now.get(k, 0) - run.db_before.get(k, 0) for k in ("cache_hits", "cache_misses")}
    ev_count = {}
    for p in picks[:3]:
        e = (p.get("offer") or {}).get("evidence") or "unknown"
        ev_count[e] = ev_count.get(e, 0) + 1
    final = {"status": status, "status_reason": why, "decision": {"label": label, "verdict": top.get("verdict"),
             "assessment": a, "missing_essentials": missing_ess}, "alternatives": rec.get("alternatives") or [],
             "evidence_classes": ev_count, "limits": run.limits, "budget_hit": run.budget_hit,
             "research_rounds": run.research_rounds, "web_budget_left": dict(run.web_budget),
             "need": run.need, "budget": run.req["budget"], "picks": picks[:3],
             "recommendation": rec.get("recommendation"), "check_report": "pass" if ok else
             ("fail: " + "; ".join(l[5:] for l in run.checks if l.startswith("FAIL")) if run.checks else f"not validated ({stop_note})"),
             "warnings": [l[5:] for l in run.checks if l.startswith("WARN")],
             "red_flags": red_flags(picks[:3], reviews, deals), "manual_links": manual_links(picks[0] if picks else None),
             "store_extras": getattr(run, "store_extras", []),
             "unknowns": [u for r in results.values() for u in (r.get("unknowns") or [])],
             "agent_outcomes": [f"{a}: {r.get('status')} - {str(r.get('stop_reason') or '')[:140]}" for a, r in results.items()],
             "rounds_used": rounds, "cache": cache, "candidates": len(scout), "models_priced": len(deals),
             "funnel": {"scanned": len(scout) + len((results.get("product-scout") or {}).get("rejected") or []),
                        "must_haves": len(scout), "priced": len(deals),
                        "eligible": max(len(picks), len(deals) - len(rec.get("rejected") or [])), "picks": len(picks[:3])}}
    cur = run.need["currency"]
    lines = [f"Status: {status.upper()} ({why}) - {len(scout)} candidate(s), {len(deals)} priced, {rounds} re-delegation round(s), "
             f"{run.research_rounds} research round(s), {run.subagent_calls} agent calls, {run.metrics['tool_calls']} tool calls."]
    if picks:
        p = picks[0]
        o = p.get("offer") or {}
        tot = o.get("landed_total") if isinstance(o.get("landed_total"), (int, float)) else f"{o.get('price')} + unknown shipping"
        lines.append(f"{label}: {p.get('brand')} {p.get('model')} - {tot} {cur} at {o.get('site')} [{o.get('evidence')}] "
                     f"({o.get('seller') or ''}), rating {p.get('rating')}, reliability {p.get('reliability')}.")
        for q in picks[1:3]:
            qo = q.get("offer") or {}
            qt = qo.get("landed_total") if isinstance(qo.get("landed_total"), (int, float)) else f"{qo.get('price')} + unknown shipping"
            lines.append(f"Alternative #{q.get('rank')}: {q.get('brand')} {q.get('model')} - {qt} {cur} "
                         f"at {(q.get('offer') or {}).get('site')}.")
    else:
        lines.append("No recommendation: " + (stop_note or "no pick passed the checks") + ".")
    for alt in (rec.get("alternatives") or [])[:1]:
        lines.append(f"Worth considering: {alt.get('brand')} {alt.get('model')} at {alt.get('price')} {cur} - {alt.get('why_better')}.")
    lines.append(f"Validator: {final['check_report']}.")
    if final["red_flags"]:
        lines.append("Red flags: " + " ".join(final["red_flags"])[:240])
    lines.append(f"Price cache this run: {cache['cache_hits']} hit(s), {cache['cache_misses']} miss(es).")
    lines.append("Prices are listed, not confirmed. Nothing was bought.")
    return _finish(run, final, lines[:10], results)


def _finish(run, final, summary, results=None):
    final["summary"] = summary
    final["architecture"] = run.req.get("architecture")
    final["engine"] = run.req.get("engine")
    final["elapsed_s"] = round(time.time() - run.t0, 2)
    m = run.metrics
    final["tool_calls_est"] = m["tool_calls"]
    final["subagent_calls"] = run.subagent_calls
    any_cost = run.subagent_calls and (m["cost_usd"] or m["input_tokens"])
    final["tokens"] = (m["input_tokens"] + m["output_tokens"]) if any_cost else None
    final["cost_usd"] = m["cost_usd"] if any_cost else None
    final["cost_without_cache_usd"] = m["cost_without_cache_usd"] if any_cost else None
    final["cache_read_tokens"] = m["cache_read_tokens"] if any_cost else None
    final["cost_incomplete"] = bool(any_cost and not m["tokens_known"])   # an agent failed before reporting usage
    final["cost_estimate"] = COST_ESTIMATE.get(run.req.get("engine", "demo"))
    if run.subagent_calls == 0:
        final["cost_usd"] = 0.0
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
            run.emit("orchestrator", "error", detail=f"{type(e).__name__}: {e}", traceback=traceback.format_exc().splitlines()[-6:])
            run.final = {"status": "failed", "summary": [f"Internal error: {e}"]}
            run.status = "failed"
    threading.Thread(target=go, daemon=True).start()
    return run
