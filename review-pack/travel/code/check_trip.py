#!/usr/bin/env python3
"""Deterministic validator. Usage: python tools/check_trip.py runs/<id>/
Reads flight.json, hotel.json, activities.json and trip.json (the mission trip + budget).
Exit 0 = PASS, 1 = FAIL. Prints one line per check. No model involved."""
import json, sys, pathlib

def load(d, name):
    p = pathlib.Path(d) / name
    return json.loads(p.read_text()) if p.exists() else None

def best(res):
    opts = (res or {}).get("options") or []
    return opts[0] if opts else None

def main(d):
    trip = load(d, "trip.json")
    if not trip:
        print("FAIL trip.json missing"); return 1
    fails = []
    def check(name, ok, why=""):
        print(("PASS " if ok else "FAIL ") + name + ("" if ok else f" - {why}"))
        if not ok: fails.append(name)
    total_budget = trip["budget"]["total"]
    flight, hotel, acts = (best(load(d, n)) for n in ("flight.json", "hotel.json", "activities.json"))
    check("flight present", flight is not None, "no flight option")
    check("hotel present", hotel is not None, "no hotel option")
    spend = 0
    if flight:
        fp = flight.get("price", {}).get("total")
        check("flight price known", isinstance(fp, (int, float)), "unknown price")
        spend += fp if isinstance(fp, (int, float)) else 0
        st = flight.get("stops")
        check("flight stops", isinstance(st, int) and st <= trip.get("max_stops", 1),
              f"stops={st}" if isinstance(st, int) else f"stops unknown ({st!r}) - a hard constraint cannot pass on an assumption")
        check("flight dates", flight.get("depart_date") == trip["depart"] and flight.get("return_date") == trip["return"], "dates differ from trip")
        check("flight party", flight.get("travelers") == trip["travelers"], "traveler count differs")
    if hotel:
        hp = hotel.get("total_price")
        check("hotel price known", isinstance(hp, (int, float)), "unknown price")
        spend += hp if isinstance(hp, (int, float)) else 0
        check("hotel dates", hotel.get("check_in") == trip["depart"] and hotel.get("check_out") == trip["return"], "dates differ from trip")
    if acts:
        ap = acts.get("known_total") if isinstance(acts, dict) else None
        spend += ap if isinstance(ap, (int, float)) else 0
    check("total within budget", spend <= total_budget, f"spend {spend} > budget {total_budget}")
    # Optional per-agent shares (written by the orchestrator): each specialist must stay within the budget it was given.
    shares = trip.get("shares") or {}
    for name, opt, val in (("flight", flight, (flight or {}).get("price", {}).get("total") if flight else None),
                           ("hotel", hotel, (hotel or {}).get("total_price") if hotel else None),
                           ("activities", acts, acts.get("known_total") if isinstance(acts, dict) else None)):
        if name in shares and opt and isinstance(val, (int, float)):
            check(f"{name} within share", val <= shares[name], f"{name} option {val} > its share {shares[name]}")
    print(f"TOTAL {spend} / BUDGET {total_budget}")
    return 1 if fails else 0

if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "."))
