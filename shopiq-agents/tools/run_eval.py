"""Real-world eval: run every case in eval/cases.csv through ShopIQ and score it (eval/EVAL_PLAN.md).

    python tools/run_eval.py                      Demo engine, live prices from the sources, $0
    python tools/run_eval.py --core               only the 8 core cases
    python tools/run_eval.py --cases L1,D2        chosen cases
    python tools/run_eval.py --engine api         Claude API (costs money, capped per run by the app's limits)
    python tools/run_eval.py --offline            no network: catalog snapshot prices only
    python tools/run_eval.py --recheck eval/results/<file>.csv    read each top pick's price again (does it hold?)

Writes eval/results/<date-time>_<engine>.csv (one row per case) and a .md summary. Runs use a scratch copy of the
database, so the eval never changes the app's own data. Scores against the manual answers in cases.csv when they exist.
"""
import csv
import json
import os
import pathlib
import statistics
import sys
import tempfile
import time
from datetime import datetime

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
CASES = ROOT / "eval" / "cases.csv"
OUT = ROOT / "eval" / "results"
FIELDS = ["case_id", "core", "category", "budget", "sources", "engine", "status", "seconds", "cost_usd", "answered",
          "picks", "top_model", "top_price", "top_site", "top_seller", "top_evidence", "top_in_stock", "top_url",
          "top3_models", "must_haves_ok", "validator_pass", "validator_fails", "live_reads", "store_offers_found",
          "finalists_with_store_offer", "manual_best_model", "manual_best_price", "hit_at_3", "price_gap_pct",
          "beat_or_match", "price_held", "recheck_price", "note"]


def norm(s):
    return "".join(ch for ch in str(s or "").lower() if ch.isalnum())


def load_cases(only=None, core=False):
    with open(CASES, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    if core:
        rows = [r for r in rows if r["core"].strip().lower() == "yes"]
    if only:
        rows = [r for r in rows if r["case_id"] in only]
    return rows


def request_for(case, engine):
    req = {"engine": engine, "architecture": "multi", "budget": float(case["budget"]), "faults": {}, "catalog": "real",
           "preset": "eval-" + case["case_id"], "currency": "ILS", "proceed": True,
           "need": {"category": case["category"], "query": case["need"], "must_haves_text": case["must_haves"],
                    "brands": "", "priority": case["priority"] or "balanced", "notes": ""}}
    if case["sources"].strip() and case["sources"].strip() != "all":
        req["sources"] = [s.strip() for s in case["sources"].split(";") if s.strip()]
    if engine == "api":
        req["limits"] = {"cost_usd": 0.18, "cost_target_usd": 0.08}          # the same limits as the live site
    return req


def score_manual(row, case, top3_codes, top_price):
    """Fill hit@3, price gap and beat-or-match when the manual answer exists."""
    best, price = case.get("manual_best_model", "").strip(), case.get("manual_best_price", "").strip()
    row["manual_best_model"], row["manual_best_price"] = best, price
    if not best:
        return
    ok = [norm(x) for x in [best] + case.get("acceptable_models", "").split(";") if norm(x)]
    row["hit_at_3"] = any(any(a in t or t in a for a in ok) for t in top3_codes if t)
    try:
        p = float(price)
        if isinstance(top_price, (int, float)) and p > 0:
            gap = (top_price - p) / p * 100
            row["price_gap_pct"], row["beat_or_match"] = round(gap, 1), gap <= 2.0
    except ValueError:
        pass


def run_case(case, engine, orchestrator, agents):
    req = request_for(case, engine)
    t0 = time.time()
    run = orchestrator.Run(req)
    (run.dir / "request.json").write_text(json.dumps(run.req), encoding="utf-8")
    orchestrator.orchestrate(run)
    f = run.final or {}
    picks = f.get("picks") or []
    top = picks[0] if picks else {}
    o = top.get("offer") or {}
    scout = {s["model_id"]: s for s in (run.results.get("product-scout") or {}).get("options") or []}
    must = (run.need or {}).get("must_haves") or []
    mh_ok = all(agents.meets((scout.get(p["model_id"]) or {}).get("specs") or {}, m) for p in picks for m in must)
    notes = getattr(run, "live_checked", []) or []
    store_found = [n for n in notes if " @ zap:" not in n and ": found" in n]
    deals = {d["model_id"]: d for d in (run.results.get("deal-hunter") or {}).get("options") or []}
    with_store = sum(1 for d in deals.values()
                     if any(x and x.get("site") != "zap.co.il" and x.get("evidence") == "live"
                            for x in [d.get("best_offer")] + (d.get("other_offers") or [])))
    report = f.get("check_report") or {}
    lines = report.get("lines") if isinstance(report, dict) else report
    lines = lines or []
    codes = [norm(p.get("model")) for p in picks[:3]]
    row = {"case_id": case["case_id"], "core": case["core"], "category": case["category"], "budget": case["budget"],
           "sources": case["sources"], "engine": engine, "status": f.get("status"), "seconds": round(time.time() - t0, 1),
           "cost_usd": f.get("cost_usd") or 0, "answered": bool(picks) or f.get("status") in ("no_recommendation", "needs_decision"),
           "picks": len(picks), "top_model": f"{top.get('brand', '')} {top.get('model', '')}".strip(),
           "top_price": o.get("price"), "top_site": o.get("site"), "top_seller": o.get("seller"),
           "top_evidence": o.get("evidence"), "top_in_stock": o.get("in_stock"), "top_url": o.get("url"),
           "top3_models": " | ".join(f"{p.get('brand')} {p.get('model')} {(p.get('offer') or {}).get('price')}" for p in picks[:3]),
           "must_haves_ok": mh_ok if picks else "", "validator_pass": not any(str(l).startswith("FAIL") for l in lines) if picks else "",
           "validator_fails": "; ".join(str(l)[5:80] for l in lines if str(l).startswith("FAIL"))[:300],
           "live_reads": len(notes), "store_offers_found": len(store_found), "finalists_with_store_offer": with_store,
           "note": f.get("status_reason") or ""}
    score_manual(row, case, codes, o.get("price"))
    return row


def summary(rows, engine, offline):
    picked = [r for r in rows if r["picks"]]
    pct = lambda xs: f"{100 * sum(1 for x in xs if x) / len(xs):.0f}%" if xs else "n/a"
    gaps = [r["price_gap_pct"] for r in rows if isinstance(r.get("price_gap_pct"), (int, float))]
    manual = [r for r in rows if r.get("manual_best_model")]
    lines = [f"# ShopIQ real-world eval - {datetime.now():%Y-%m-%d %H:%M}", "",
             f"Engine **{engine}**{' (offline: snapshot prices)' if offline else ', live prices'} - {len(rows)} case(s), "
             f"{len(manual)} with a manual answer.", "",
             "| Metric | Result | Target |", "|---|---|---|",
             f"| Must-haves met (all picks) | {pct([r['must_haves_ok'] for r in picked])} | 100% |",
             f"| Validator pass (runs with picks) | {pct([r['validator_pass'] for r in picked])} | 100% |",
             f"| Answer rate | {pct([r['answered'] for r in rows])} | >= 90% |",
             f"| Top pick has live evidence | {pct([r['top_evidence'] == 'live' for r in picked])} | >= 90% |",
             f"| Finalists with a direct-store offer (avg per case) | "
             f"{statistics.mean([r['finalists_with_store_offer'] for r in rows]):.1f} | report |" if rows else "",
             f"| Hit@3 vs manual | {pct([r['hit_at_3'] for r in manual]) if manual else 'needs manual answers'} | >= 60% |",
             f"| Median price gap vs manual | {statistics.median(gaps):+.1f}% |" + " <= +5% |" if gaps else
             "| Median price gap vs manual | needs manual answers | <= +5% |",
             f"| Beat or match manual (<= +2%) | {pct([r['beat_or_match'] for r in manual if r.get('beat_or_match') != '']) if gaps else 'needs manual answers'} | report |",
             f"| Median seconds per search | {statistics.median([r['seconds'] for r in rows]):.0f} s | report |" if rows else "",
             f"| Total cost | ${sum(float(r['cost_usd'] or 0) for r in rows):.2f} | <= $0.18 a search on the API |", "",
             "## Per case", "", "| Case | Status | Top pick | Price | Source | Evidence | Must-haves | Validator | Store offers | Gap |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        lines.append(f"| {r['case_id']} | {r['status']} | {r['top_model'] or '-'} | {r['top_price'] or '-'} | "
                     f"{(r['top_site'] or '-').replace('.co.il', '')} | {r['top_evidence'] or '-'} | {r['must_haves_ok']} | "
                     f"{r['validator_pass']} | {r['finalists_with_store_offer']} | {r.get('price_gap_pct', '')} |")
    fails = [r for r in rows if r["validator_fails"] or (r["picks"] and r["must_haves_ok"] is False)]
    if fails:
        lines += ["", "## To look at", ""] + [f"- **{r['case_id']}**: {r['validator_fails'] or 'a pick misses a must-have'}" for r in fails]
    return "\n".join(l for l in lines if l is not None)


def recheck(path):
    """Read each top pick's price again from its own source. Fills price_held / recheck_price in place."""
    import live_prices
    import stores
    rows = list(csv.DictReader(open(path, encoding="utf-8", newline="")))
    for r in rows:
        url, site = r.get("top_url") or "", r.get("top_site") or ""
        try:
            price = float(r.get("top_price") or "nan")
        except ValueError:
            continue
        now = None
        try:
            if "zap.co.il" in site:
                page = live_prices.parse(live_prices.fetch(url)) if live_prices.allowed(url) else None
                offers = (page or {}).get("offers") or []
                same = [o["price"] for o in offers if o["seller"] == r.get("top_seller")]
                now = same[0] if same else (offers[0]["price"] if offers else None)
            elif site:
                prod = stores.product_block(stores.get(url)[1])
                off = stores.offer_from(stores.source_of(site), prod, url) if prod else None
                now = off["price"] if off else None
        except Exception as e:
            r["note"] = f"recheck failed ({type(e).__name__})"
        r["recheck_price"] = now
        r["price_held"] = "" if now is None else abs(now - price) <= 1
        print(f"{r['case_id']}: {price} -> {now}")
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    held = [r["price_held"] for r in rows if r["price_held"] != ""]
    print(f"price held: {sum(1 for h in held if h in (True, 'True'))}/{len(held)}")


def main(argv):
    if "--recheck" in argv:
        return recheck(argv[argv.index("--recheck") + 1])
    engine = argv[argv.index("--engine") + 1] if "--engine" in argv else "demo"
    offline = "--offline" in argv
    only = set(argv[argv.index("--cases") + 1].split(",")) if "--cases" in argv else None
    os.environ["SHOPIQ_LIVE_PRICES"] = "0" if offline else "1"
    import db
    import orchestrator
    import agents
    scratch = pathlib.Path(tempfile.mkdtemp(prefix="shopiq-eval-"))
    db.DB_PATH, orchestrator.RUNS = scratch / "eval.db", scratch / "runs"
    db.init(reset=True)
    cases = load_cases(only, "--core" in argv)
    if engine == "api":
        print(f"Claude API: up to ${0.18 * len(cases):.2f} for {len(cases)} case(s) (each run is capped at $0.18).")
    rows = []
    for c in cases:
        r = run_case(c, engine, orchestrator, agents)
        rows.append(r)
        print(f"{r['case_id']:4} {r['status']:18} {r['seconds']:5}s  {r['top_model'][:34]:34} {r['top_price'] or '-':>9} "
              f"{(r['top_site'] or '-'):18} store offers {r['finalists_with_store_offer']}")
    OUT.mkdir(parents=True, exist_ok=True)
    stem = OUT / f"{datetime.now():%Y%m%d-%H%M}_{engine}{'_offline' if offline else ''}"
    with open(stem.with_suffix(".csv"), "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    stem.with_suffix(".md").write_text(summary(rows, engine, offline), encoding="utf-8")
    print(f"\nwrote {stem.with_suffix('.csv').relative_to(ROOT)} and .md")


if __name__ == "__main__":
    main(sys.argv[1:])
