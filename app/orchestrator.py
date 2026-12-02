"""ShopIQ orchestrator: a PIPELINE with dependencies (contrast with the trip planner's flat fan-out).

  intake -> product-scout -> [deal-hunter || review-analyst] -> recommender -> check_shop.py -> re-delegate? -> assemble
                                (parallel: both need only the candidate list)    (needs all three)

Decisions it makes from evidence: stop at intake if fields are missing; stop if no candidate meets the must-haves;
skip the recommender if no offers exist (tools down); re-delegate ONLY the recommender with the failing checks named
(max 2 rounds, never an identical Mission twice); learn offers/ratings into SQLite so the next run can hit the cache.
"""
import json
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

import db
import engines
import fx

ROOT = pathlib.Path(__file__).resolve().parent.parent
RUNS = ROOT / "runs"
LIMITS = {"product-scout": 8, "deal-hunter": 20, "review-analyst": 10, "recommender": 2, "shop-solo": 30}
MAX_SUBAGENT_CALLS, MAX_ROUNDS = 10, 2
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


def _call_agent(run, agent, mission, stage, round_no=0):
    engine = run.req.get("engine", "demo")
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

    faults = dict(run.req.get("faults") or {}, _engine=engine, _catalog=run.req.get("catalog") or "sample")     # tools use _engine to keep Demo-learned data apart
    ctx = engines.Ctx(agent, faults, LIMITS[agent], on_event)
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


# ------------------------------------------------------------------ workflow
def orchestrate(run):
    req = run.req
    run.emit("orchestrator", "start", architecture=req.get("architecture"), engine=req.get("engine"))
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
    if req.get("architecture") == "solo":
        return solo(run)

    # 1. scout (everything depends on its candidate list)
    run.emit("orchestrator", "decide.plan", agents=["product-scout", "deal-hunter", "review-analyst", "recommender"],
             reason="pipeline: scout first; deals and reviews in parallel on its candidates; recommender last")
    scout = _call_agent(run, "product-scout", mission(run, "product-scout"), "scout")
    _write(run, "scout.json", scout)
    cands = [{k: o.get(k) for k in ("model_id", "brand", "model", "category", "specs", "brand_tier")} for o in scout.get("options") or []]
    if scout.get("status") == "needs_input":
        run.emit("orchestrator", "stop.needs_input", agents=["product-scout"])
        return _finish(run, {"status": "needs_input", "question": scout.get("stop_reason")}, ["The scout needs more input: " + str(scout.get("stop_reason"))])
    if not cands:
        run.emit("orchestrator", "decide.stop", reason="no candidate model meets the must-haves - nothing to price")
        return _assemble(run, {"product-scout": scout}, 0, stop_note="no candidates")

    # 2. deals || reviews (independent of each other)
    run.emit("orchestrator", "decide.fanout", agents=["deal-hunter", "review-analyst"],
             reason=f"{len(cands)} candidate(s): pricing and reviews are independent, run them in parallel")
    with ThreadPoolExecutor(2) as ex:
        fd = ex.submit(_call_agent, run, "deal-hunter", mission(run, "deal-hunter", {"candidates": cands}), "parallel")
        fr = ex.submit(_call_agent, run, "review-analyst", mission(run, "review-analyst", {"candidates": cands}), "parallel")
        deals, reviews = fd.result(), fr.result()
    run.emit("orchestrator", "fan_out.done", parallel=True)
    _write(run, "deals.json", deals)
    _write(run, "reviews.json", reviews)
    results = {"product-scout": scout, "deal-hunter": deals, "review-analyst": reviews}
    usable = [d for d in deals.get("options") or []
              if isinstance((d.get("best_offer") or {}).get("landed_total"), (int, float)) and (d.get("best_offer") or {}).get("in_stock")]
    if not usable:
        run.emit("orchestrator", "decide.stop", reason="no in-stock offer with a known price for any candidate - "
                 "a recommendation would be invented, so the recommender is not called")
        return _assemble(run, results, 0, stop_note="no usable offers")

    # 3. recommender (needs all three). Optional context fault: round-1 Mission carries a wrong (x1.5) budget.
    rec_budget = req["budget"]
    if (req.get("faults") or {}).get("wrong_budget"):
        rec_budget = round(req["budget"] * 1.5)
        run.emit("orchestrator", "fault.injected", agent="recommender",
                 detail=f"round-1 recommender Mission sent with budget {rec_budget} instead of {req['budget']} (context fault)")
    inputs = {"scout": scout["options"], "deals": deals["options"], "reviews": reviews.get("options") or []}
    rec = _call_agent(run, "recommender", mission(run, "recommender", inputs, budget=rec_budget), "recommend")
    results["recommender"] = rec
    rounds = 0
    while True:
        _write(run, "recommendation.json", rec)
        ok, lines = run_check(run)
        run.checks = lines
        run.emit("validator", "check_shop", passed=ok, lines=lines, round=rounds)
        if ok:
            run.emit("orchestrator", "decide.finish", reason="validator PASS - picks are evidenced, in budget, in stock and meet the must-haves")
            break
        fails = [l[5:] for l in lines if l.startswith("FAIL")]
        if any(f.startswith(("candidates found",)) for f in fails):
            run.emit("orchestrator", "decide.stop", reason="no candidates - nothing for the recommender to fix")
            break
        reason = "validator FAIL: " + " | ".join(fails) + f". Re-rank using ONLY the given offers; the budget is {req['budget']}."
        key = ("recommender", reason)
        if run.last_mission.get("recommender") == key:
            run.emit("orchestrator", "decide", agent="recommender", decision="no re-delegation",
                     why="it already received this exact Mission and failed the same checks")
            break
        if rounds >= MAX_ROUNDS or run.subagent_calls >= MAX_SUBAGENT_CALLS:
            run.emit("orchestrator", "limit.rounds", detail=f"max {MAX_ROUNDS} re-delegation rounds / {MAX_SUBAGENT_CALLS} agent calls")
            break
        rounds += 1
        run.last_mission["recommender"] = key
        run.emit("orchestrator", "decide.redelegate", agents=["recommender"], round=rounds, reason=reason)
        run.emit("orchestrator", "re_delegate", agent="recommender", round=rounds, reason=reason)
        rec = _call_agent(run, "recommender", mission(run, "recommender", inputs, retry_reason=reason), "recommend", rounds)
        results["recommender"] = rec
    return _assemble(run, results, rounds)


def solo(run):
    res = _call_agent(run, "shop-solo", mission(run, "shop-solo"), "solo")
    parts = {"product-scout": res.get("scout") or {"options": []}, "deal-hunter": res.get("deals") or {"options": []},
             "review-analyst": res.get("reviews") or {"options": []}, "recommender": res.get("recommendation") or {"options": []}}
    for a, r in parts.items():
        r.setdefault("options", [])
        r.setdefault("unknowns", [])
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
            if not o or o.get("evidence") in ("cache", "snapshot") or not isinstance(o.get("price"), (int, float)):
                continue
            row = {**o, "origin": "demo" if run.req.get("engine") == "demo" else ("web" if o.get("evidence") == "web" else "run")}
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
        if o.get("evidence") == "web":
            flags.append(f"{name}: price from the web fallback (listed on the site, not confirmed).")
        if o.get("evidence") == "snapshot":
            flags.append(f"{name}: price is a dated catalog snapshot (lowest on Zap at build time) - shipping and stock not verified.")
        if o.get("evidence") == "cache":
            flags.append(f"{name}: price from the 6h cache - re-check before buying.")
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
    status = "success" if ok else ("partial" if picks or deals or scout else "failed")
    learn(run, results)
    stats_now = db.summary()["stats"]
    cache = {k: stats_now.get(k, 0) - run.db_before.get(k, 0) for k in ("cache_hits", "cache_misses")}
    final = {"status": status, "need": run.need, "budget": run.req["budget"], "picks": picks[:3],
             "recommendation": rec.get("recommendation"), "check_report": "pass" if ok else
             ("fail: " + "; ".join(l[5:] for l in run.checks if l.startswith("FAIL")) if run.checks else f"not validated ({stop_note})"),
             "warnings": [l[5:] for l in run.checks if l.startswith("WARN")],
             "red_flags": red_flags(picks[:3], reviews, deals), "manual_links": manual_links(picks[0] if picks else None),
             "unknowns": [u for r in results.values() for u in (r.get("unknowns") or [])],
             "agent_outcomes": [f"{a}: {r.get('status')} - {str(r.get('stop_reason') or '')[:140]}" for a, r in results.items()],
             "rounds_used": rounds, "cache": cache, "candidates": len(scout), "models_priced": len(deals),
             "funnel": {"scanned": len(scout) + len((results.get("product-scout") or {}).get("rejected") or []),
                        "must_haves": len(scout), "priced": len(deals),
                        "eligible": max(len(picks), len(deals) - len(rec.get("rejected") or [])), "picks": len(picks[:3])}}
    cur = run.need["currency"]
    lines = [f"Status: {status.upper()} - {len(scout)} candidate(s), {len(deals)} priced, {rounds} re-delegation round(s), "
             f"{run.subagent_calls} agent calls, {run.metrics['tool_calls']} tool calls."]
    if picks:
        p = picks[0]
        o = p.get("offer") or {}
        lines.append(f"Recommended: {p.get('brand')} {p.get('model')} - {o.get('landed_total')} {cur} at {o.get('site')} "
                     f"({o.get('seller') or ''}), rating {p.get('rating')}, reliability {p.get('reliability')}.")
        for q in picks[1:3]:
            lines.append(f"Alternative #{q.get('rank')}: {q.get('brand')} {q.get('model')} - {(q.get('offer') or {}).get('landed_total')} {cur} "
                         f"at {(q.get('offer') or {}).get('site')}.")
    else:
        lines.append("No recommendation: " + (stop_note or "no pick passed the checks") + ".")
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
