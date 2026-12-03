#!/usr/bin/env python3
"""Deterministic validator. Usage: python tools/check_trip.py runs/<id>/
Reads flight.json, hotel.json, activities.json and trip.json (the mission trip + budget).
Exit 0 = PASS, 1 = FAIL. Prints one line per check. No model involved.
V2 adds: arithmetic (flight = per person x travelers, hotel = nightly x nights x rooms), evidence classes, and the
hotel check-in against the flight's arrival (overnight arrivals included). Indicative prices are a WARN, not a FAIL."""
import json, re, sys, pathlib
from datetime import date, datetime, timedelta

EVIDENCE = ("synthetic", "live", "estimate")


def load(d, name):
    p = pathlib.Path(d) / name
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def best(res):
    opts = (res or {}).get("options") or []
    return opts[0] if opts else None


def num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def arrival(leg, day):
    m = re.search(r"(\d{1,2}):(\d{2})\s*[-–]\s*(\d{1,2}):(\d{2})(\s*\+1)?", str(leg or ""))
    try:
        d = date.fromisoformat(str(day))
    except ValueError:
        return None
    if not m:
        return None
    dep = datetime(d.year, d.month, d.day, int(m.group(1)) % 24, int(m.group(2)))
    arr = datetime(d.year, d.month, d.day, int(m.group(3)) % 24, int(m.group(4)))
    return arr + timedelta(days=1) if (m.group(5) or arr < dep) else arr


def main(d):
    trip = load(d, "trip.json")
    if not trip:
        print("FAIL trip.json missing"); return 1
    fails = []

    def check(name, ok, why=""):
        print(("PASS " if ok else "FAIL ") + name + ("" if ok else f" - {why}"))
        if not ok:
            fails.append(name)

    def warn(name, why):
        print(f"WARN {name} - {why}")
    total_budget = trip["budget"]["total"]
    flight, hotel, acts = (best(load(d, n)) for n in ("flight.json", "hotel.json", "activities.json"))
    check("flight present", flight is not None, "no flight option")
    check("hotel present", hotel is not None, "no hotel option")
    spend = 0
    if flight:
        fp = flight.get("price", {}).get("total")
        check("flight price known", num(fp), "unknown price")
        spend += fp if num(fp) else 0
        pp, n = flight.get("price_per_person"), flight.get("travelers")
        if num(pp) and num(fp) and num(n):
            check("flight total = per person x travelers", abs(pp * n - fp) <= 1, f"{pp} x {n} != {fp}")
        st = flight.get("stops")
        check("flight stops", isinstance(st, int) and st <= trip.get("max_stops", 1),
              f"stops={st}" if isinstance(st, int) else f"stops unknown ({st!r}) - a hard constraint cannot pass on an assumption")
        check("flight dates", flight.get("depart_date") == trip["depart"] and flight.get("return_date") == trip["return"], "dates differ from trip")
        check("flight party", flight.get("travelers") == trip["travelers"], "traveler count differs")
        check("flight evidence class", flight.get("evidence") in EVIDENCE, f"'{flight.get('evidence')}' (allowed: {', '.join(EVIDENCE)})")
        if flight.get("evidence") == "estimate":
            warn("flight price indicative", "not a date-specific fare - confirm before booking")
    if hotel:
        hp = hotel.get("total_price")
        check("hotel price known", num(hp), "unknown price")
        spend += hp if num(hp) else 0
        nightly, nights, rooms = hotel.get("nightly_per_room"), hotel.get("nights"), hotel.get("rooms")
        if num(nightly) and num(nights) and num(rooms) and num(hp):
            check("hotel total = nightly x nights x rooms", abs(nightly * nights * rooms - hp) <= 1, f"{nightly} x {nights} x {rooms} != {hp}")
        check("hotel dates", hotel.get("check_in") == trip["depart"] and hotel.get("check_out") == trip["return"], "dates differ from trip")
        check("hotel evidence class", hotel.get("evidence") in EVIDENCE, f"'{hotel.get('evidence')}' (allowed: {', '.join(EVIDENCE)})")
        if hotel.get("evidence") == "estimate":
            warn("hotel price indicative", "a 'from' price or not date-specific - confirm before booking")
    if flight and hotel:
        arr = arrival(flight.get("outbound"), flight.get("depart_date") or trip["depart"])
        if arr:
            ci = date.fromisoformat(hotel.get("check_in") or trip["depart"])
            check("hotel check-in covers the arrival", ci <= arr.date(), f"check-in {ci} is after arrival {arr:%Y-%m-%d %H:%M}")
            if arr.hour >= 23 or arr.hour < 5:
                warn("late-night arrival", f"lands {arr:%H:%M} - confirm late check-in")
        else:
            warn("flight times unknown", "arrival time not parsable - usable time at the destination unknown")
    if acts:
        ap = acts.get("known_total") if isinstance(acts, dict) else None
        spend += ap if num(ap) else 0
    check("total within budget", spend <= total_budget, f"spend {spend} > budget {total_budget}")
    # Optional per-agent shares (written by the orchestrator): each specialist must stay within the budget it was given.
    shares = trip.get("shares") or {}
    for name, opt, val in (("flight", flight, (flight or {}).get("price", {}).get("total") if flight else None),
                           ("hotel", hotel, (hotel or {}).get("total_price") if hotel else None),
                           ("activities", acts, acts.get("known_total") if isinstance(acts, dict) else None)):
        if name in shares and opt and num(val):
            check(f"{name} within share", val <= shares[name], f"{name} option {val} > its share {shares[name]}")
    print(f"TOTAL {spend} / BUDGET {total_budget}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "."))
