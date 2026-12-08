"""Deal Watcher step 2 - run the unchanged ShopIQ pipeline once for a watch, so the recommender re-judges the deal.

python tools/shop_once.py <watch_id> --wake <input file name> --model <model_id> --price <price from watch_check>
python tools/shop_once.py <watch_id> --wake <input file name> --refresh     (signal "refresh": due check, no feed)

- Only after watch_check.py said full_search_needed = true.
- Max 3 per wake (spec 9.5), counted in code per --wake id; the 4th call is refused.
- Engine: Demo (scripted agents, $0) unless WATCHER_ENGINE is set. The saved search is replayed as it was asked.
- The run is saved in runs/<id>/ with preset "watcher" (so it never becomes a new watch).
- If the pipeline still rates the model recommended/acceptable, the deal is recorded in state/reported_deals.json
  so it is not reported again within 7 days. Prints JSON: run_id, status, verdict, deal_confirmed, pick, why.
"""
import argparse
import contextlib
import datetime as dt
import io
import json
import os
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
import watcher  # noqa: E402


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("watch_id")
    ap.add_argument("--wake", required=True)
    ap.add_argument("--model")
    ap.add_argument("--price", type=float)
    ap.add_argument("--refresh", action="store_true")
    ap.add_argument("--simulated", action="store_true")
    a = ap.parse_args(argv)
    if not a.refresh and (a.model is None or a.price is None):
        ap.error("--model and --price are required unless --refresh")
    w = watcher.watches().get(a.watch_id)
    if not w:
        print(json.dumps({"error": "unknown watch"}))
        return 2
    if watcher.full_search_count(a.wake) >= watcher.MAX_FULL_SEARCHES:
        print(json.dumps({"error": f"refused: max {watcher.MAX_FULL_SEARCHES} full searches per wake reached (spec 9.5)",
                          "watch_id": a.watch_id}))
        return 4
    n = watcher.bump_full_search(a.wake)
    s = w["search"]
    with contextlib.redirect_stdout(io.StringIO()):
        import db
        import orchestrator
        db.init()
        req = {"engine": os.environ.get("WATCHER_ENGINE", "demo"), "architecture": "multi", "preset": "watcher",
               "need": {"category": s["category"], "query": s["query"], "must_haves_text": s["must_haves"], "brands": "",
                        "priority": "balanced", "notes": f"Deal Watcher re-check of {a.watch_id}"},
               "budget": s["budget"], "currency": s.get("currency", "ILS"), "catalog": s.get("catalog", "sample"),
               "faults": {}, "proceed": True}
        run = orchestrator.Run(req)
        orchestrator.orchestrate(run)
    f = run.final or {}
    picks = f.get("picks") or []
    if a.refresh:
        today = dt.date.today().isoformat()
        rows = watcher.picks_as_offers(a.watch_id, picks, today)
        watcher.remember_offers(a.watch_id, rows)
        data = watcher.read_json("refreshes.json", {})
        data[a.watch_id] = today
        watcher.write_json("refreshes.json", data)
        res = watcher.evaluate(w, rows, today)
        ok = res["signal"] in ("price_drop", "new_fit") and not res.get("already_reported")
        best = res.get("best_now") or {}
        out = {"watch_id": a.watch_id, "run_id": run.id, "full_search_no": n, "engine": req["engine"], "mode": "refresh",
               "status": f.get("status"), "status_reason": f.get("status_reason"),
               "decision": (f.get("decision") or {}).get("verdict"), "signal": res["signal"], "reason": res["reason"],
               "deal_confirmed": ok, "deal_model": best.get("model_id"), "deal_price": best.get("compare"),
               "simulated": False, "shipping_unknown": best.get("shipping_unknown"),
               "pipeline_top_pick": {k: picks[0].get(k) for k in ("model_id", "brand", "model", "verdict")} if picks else None,
               "note": "prices come from this fresh full search (engine " + req["engine"] + "); rules from watcher.evaluate"}
        if ok:
            watcher.mark_reported(a.watch_id, {"model_id": best.get("model_id"), "price": best.get("compare"), "simulated": False,
                                               "run_id": run.id}, today)
        print(json.dumps(out, indent=2, ensure_ascii=False, default=str))
        return 0
    match = next((p for p in picks if p.get("model_id") == a.model), None)
    ok = bool(match and match.get("verdict") in ("recommended", "acceptable"))
    pick = match or (picks[0] if picks else None)
    out = {"watch_id": a.watch_id, "run_id": run.id, "full_search_no": n, "engine": req["engine"], "status": f.get("status"),
           "status_reason": f.get("status_reason"), "decision": (f.get("decision") or {}).get("verdict"),
           "deal_model": a.model, "deal_price": a.price, "simulated": a.simulated, "deal_confirmed": ok,
           "pick": {k: pick.get(k) for k in ("model_id", "brand", "model", "verdict", "rating", "reliability")} if pick else None,
           "pipeline_top_pick": {k: picks[0].get(k) for k in ("model_id", "brand", "model", "verdict")} if picks else None,
           "why": (match or {}).get("why") or (match or {}).get("verdict_reasons") or f.get("status_reason"),
           "note": ("pipeline prices come from the catalog; the deal price is the one watch_check.py saw"
                    + (" (SIMULATED)" if a.simulated else ""))}
    if ok:
        watcher.mark_reported(a.watch_id, {"model_id": a.model, "price": a.price, "simulated": a.simulated, "run_id": run.id},
                              dt.date.today().isoformat())
    print(json.dumps(out, indent=2, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
