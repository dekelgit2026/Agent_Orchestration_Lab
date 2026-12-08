"""ShopIQ 2.0 Deal Watcher - build state/watchlist.json from the shopper's past searches (spec.md 9.3, 9.4).

python tools/build_watchlist.py                 build / refresh the watchlist (new searches are 'proposed', level 1)
python tools/build_watchlist.py --list          print it
python tools/build_watchlist.py --confirm W-xx  shopper keeps watching it
python tools/build_watchlist.py --remove  W-xx  shopper stops watching it (never proposed again)
python tools/build_watchlist.py --demo          no past runs on this machine (fresh clone, class laptop): copy the
                                                instructor's 5 test searches from fixtures/watchlist_demo.json
python tools/build_watchlist.py --due           production input: write inbox/due_<date>.csv, one watch_check event per
                                                active watch (same CSV format as nights/, so one wake routine serves both)

Rules (spec 9.3): only custom searches (presets are test cases, not intent); one watch per distinct search
(category, need, must-haves, budget, catalog); the newest run of that search is the baseline; a search older than
90 days is not proposed; the shopper's confirm / remove decisions are kept on every rebuild. Code only, no model, $0.
"""
import datetime as dt
import hashlib
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
RUNS, STATE = ROOT / "runs", ROOT / "state"
WATCHLIST = STATE / "watchlist.json"
EXPIRY_DAYS = 90


def _read(p):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def run_date(run_id):
    """Run ids start with YYYYMMDD-HHMMSS."""
    try:
        return dt.datetime.strptime(run_id[:15], "%Y%m%d-%H%M%S")
    except ValueError:
        return None


def search_key(req):
    n = req.get("need") or {}
    return {"category": (n.get("category") or "").strip().lower(), "query": (n.get("query") or "").strip(),
            "must_haves": (n.get("must_haves_text") or "").strip(), "budget": req.get("budget"),
            "currency": req.get("currency", "ILS"), "catalog": req.get("catalog", "sample")}


def watch_id(key):
    raw = json.dumps(key, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return "W-" + hashlib.sha1(raw).hexdigest()[:6]


def _price(pick):
    off = pick.get("offer") or {}
    for v in (off.get("landed_total"), pick.get("price_floor"), off.get("price")):
        if isinstance(v, (int, float)):
            return float(v)
    return None


def baseline(run_dir):
    """What the shopper was told last time: status, the pick and its price, the models worth re-checking."""
    fin = _read(run_dir / "final.json") or {}
    scout = _read(run_dir / "scout.json") or {}
    dec = fin.get("decision") if isinstance(fin.get("decision"), dict) else {}
    picks = fin.get("picks") or []
    top = picks[0] if picks else None
    models = [p.get("model_id") for p in picks if p.get("model_id")]
    models += [a.get("model_id") for a in fin.get("alternatives") or [] if a.get("model_id")]
    models += [o.get("model_id") for o in scout.get("options") or [] if o.get("model_id")]
    b = {"run_id": run_dir.name, "status": fin.get("status", "unknown"), "status_reason": fin.get("status_reason"),
         "verdict": dec.get("verdict"), "engine": None, "gate_question": (fin.get("gate") or {}).get("question"),
         "pick": None, "alternatives": [], "models": list(dict.fromkeys(models))}
    if top:
        off = top.get("offer") or {}
        b["pick"] = {"model_id": top.get("model_id"), "brand": top.get("brand"), "model": top.get("model"),
                     "verdict": top.get("verdict"), "price": _price(top), "seller": off.get("seller"),
                     "site": off.get("site"), "evidence": off.get("evidence") or "unknown"}
    for a in fin.get("alternatives") or []:
        b["alternatives"].append({"model_id": a.get("model_id"), "brand": a.get("brand"), "model": a.get("model"),
                                  "price": a.get("price")})
    return b


def scan():
    """Newest run per distinct custom search."""
    found = {}
    for req_file in sorted(RUNS.glob("*/request.json")):
        req = _read(req_file)
        if not req or req.get("preset") != "custom" or req.get("architecture") == "solo":
            continue
        key = search_key(req)
        if not key["category"] or not key["budget"]:
            continue
        wid = watch_id(key)
        when = run_date(req_file.parent.name)
        item = found.setdefault(wid, {"watch_id": wid, "search": key, "runs": [], "first_seen": None, "last_seen": None,
                                      "_last_dir": None})
        item["runs"].append(req_file.parent.name)
        if when:
            item["first_seen"] = item["first_seen"] or when.isoformat(timespec="minutes")
            if not item["last_seen"] or when.isoformat() > item["last_seen"]:
                item["last_seen"] = when.isoformat(timespec="minutes")
                item["_last_dir"] = req_file.parent
                item["engine"] = req.get("engine")
    return found


def build(today=None):
    today = today or dt.datetime.now()
    old = {w["watch_id"]: w for w in (_read(WATCHLIST) or {}).get("watches", [])}
    out, report = [], {"new": [], "kept": [], "expired": [], "removed": []}
    for wid, item in scan().items():
        last = dt.datetime.fromisoformat(item["last_seen"]) if item["last_seen"] else None
        expired = bool(last and (today - last).days > EXPIRY_DAYS)
        prev = old.get(wid, {})
        status = prev.get("status") or ("expired" if expired else "proposed")
        if status == "proposed" and expired:
            status = "expired"
        w = {"watch_id": wid, "status": status, "search": item["search"], "first_seen": item["first_seen"],
             "last_seen": item["last_seen"], "runs": len(item["runs"]), "expires": (last + dt.timedelta(days=EXPIRY_DAYS)).date().isoformat() if last else None,
             "baseline": {**baseline(item["_last_dir"]), "engine": item.get("engine")},
             "decided_by_shopper": prev.get("decided_by_shopper"), "decided_at": prev.get("decided_at")}
        out.append(w)
        report["removed" if status == "removed" else "expired" if status == "expired"
               else "kept" if wid in old else "new"].append(wid)
    for wid, w in old.items():            # keep shopper decisions even if the runs folder was cleaned
        if wid not in {x["watch_id"] for x in out} and w.get("status") in ("confirmed", "removed"):
            out.append(w)
    STATE.mkdir(exist_ok=True)
    WATCHLIST.write_text(json.dumps({"built_at": today.isoformat(timespec="seconds"), "expiry_days": EXPIRY_DAYS,
                                     "watches": sorted(out, key=lambda w: w["first_seen"] or "")}, indent=2,
                                    ensure_ascii=False), encoding="utf-8")
    return out, report


def decide(wid, status):
    data = _read(WATCHLIST) or {"watches": []}
    for w in data["watches"]:
        if w["watch_id"] == wid:
            w["status"], w["decided_by_shopper"] = status, True
            w["decided_at"] = dt.datetime.now().isoformat(timespec="seconds")
            WATCHLIST.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
            return True
    return False


def describe(w):
    s, b = w["search"], w["baseline"]
    pick = b.get("pick") or {}
    told = (f"{pick.get('brand')} {pick.get('model')} at {pick.get('price'):,.0f} ({pick.get('verdict')})"
            if pick.get("price") else f"no pick ({b.get('status_reason') or b.get('status')})")
    return (f"{w['watch_id']} [{w['status']}] {s['category']}: '{s['query']}' | {s['must_haves'] or 'no must-haves'} | "
            f"{s['budget']:,} {s['currency']} | {s['catalog']} catalog | last {w['last_seen']} -> {told}")


def write_due(today=None):
    import csv
    today = today or dt.datetime.now()
    active = [w for w in (_read(WATCHLIST) or {}).get("watches", []) if w.get("status") in ("proposed", "confirmed")]
    inbox = ROOT / "inbox"
    inbox.mkdir(exist_ok=True)
    out = inbox / f"due_{today:%Y%m%d}.csv"
    cols = ["event_id", "received_at", "entity_id", "type", "detail", "model_id", "site", "seller", "price", "shipping",
            "in_stock", "source_row"]
    with open(out, "w", newline="", encoding="utf-8") as f:
        wr = csv.DictWriter(f, fieldnames=cols)
        wr.writeheader()
        for i, w in enumerate(active, 1):
            wr.writerow({**{c: "" for c in cols}, "event_id": f"DUE-{today:%Y%m%d}-{i:02d}",
                         "received_at": today.isoformat(timespec="seconds"), "entity_id": w["watch_id"],
                         "type": "watch_check", "detail": "scheduled check of a past search",
                         "source_row": f"state/watchlist.json:{w['watch_id']}"})
    return out, len(active)


def main(argv):
    if argv[:1] == ["--due"]:
        out, n = write_due()
        print(f"wrote {out.relative_to(ROOT)} with {n} due watch check(s)")
        return 0
    if argv[:1] == ["--demo"]:
        STATE.mkdir(exist_ok=True)
        WATCHLIST.write_text((ROOT / "fixtures" / "watchlist_demo.json").read_text(encoding="utf-8"), encoding="utf-8")
        print("watchlist copied from fixtures/watchlist_demo.json (the instructor's 5 test searches)")
        argv = ["--list"]
    if len(argv) >= 2 and argv[0] in ("--confirm", "--remove"):
        ok = decide(argv[1], "confirmed" if argv[0] == "--confirm" else "removed")
        print(("updated " if ok else "unknown watch ") + argv[1])
        return 0 if ok else 1
    if argv[:1] != ["--list"]:
        _, rep = build()
        print("watchlist built: " + ", ".join(f"{len(v)} {k}" for k, v in rep.items()))
    for w in (_read(WATCHLIST) or {}).get("watches", []):
        print(" ", describe(w))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
