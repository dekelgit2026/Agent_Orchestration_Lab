"""Deal Watcher step 1 - price re-check of ONE watch against what the shopper was told (code, no model, $0).

python tools/watch_check.py <watch_id> --input inbox/night_1.csv

Uses only this watch's rows that wake_input.py lets through (no duplicates, no quarantined or blocked rows).
Records the prices seen in state/price_memory.json (learned memory) and prints JSON:
  signal: none | price_drop | new_fit | needs_human
  reason, best_now (model, seller, price, shipping, landed, simulated), baseline, already_reported,
  full_search_needed (run tools/shop_once.py only when true), watch_proposal_needed (first time: propose add_watch).
The wake routine copies these numbers; it never computes its own.
"""
import argparse
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
import watcher  # noqa: E402


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("watch_id")
    ap.add_argument("--input", required=True)
    a = ap.parse_args(argv)
    w = watcher.watches().get(a.watch_id)
    if not w:
        print(json.dumps({"watch_id": a.watch_id, "error": "unknown watch - quarantine it"}))
        return 2
    path = watcher.input_path(a.input)
    if not path.exists():
        print(json.dumps({"watch_id": a.watch_id, "error": f"input not found: {a.input}"}))
        return 1
    tri = watcher.triage(path)
    if tri.get("anomaly"):
        print(json.dumps({"watch_id": a.watch_id, "error": "input is an anomaly (flood) - act on none"}))
        return 3
    ok_ids = set(tri["to_process"].get(a.watch_id, []))
    rows = [r for r in watcher.read_events(path) if r.get("event_id") in ok_ids]
    watcher.remember_offers(a.watch_id, rows)
    res = watcher.evaluate(w, rows)
    res["events_used"] = sorted(ok_ids)
    if res["watch_proposal_needed"]:
        watcher.mark_watch_proposed(a.watch_id, __import__("datetime").date.today().isoformat())   # real date, not the input's
    elif w.get("status") == "proposed":
        res["watch_proposal_note"] = "add_watch already proposed on " + str(watcher.read_json("watch_proposals.json", {}).get(a.watch_id)) + "; waiting for the shopper"
    print(json.dumps(res, indent=2, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
