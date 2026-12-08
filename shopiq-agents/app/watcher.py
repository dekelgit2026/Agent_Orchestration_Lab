"""ShopIQ 2.0 Deal Watcher - shared rules and state helpers (code, no model).

Used by tools/wake_input.py, tools/watch_check.py and tools/shop_once.py. Every number the wake routine reports comes
from here, never from the model. State lives in shopiq-agents/state/ (override with WATCHER_STATE for tests).
"""
import csv
import datetime as dt
import json
import os
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
STATE = pathlib.Path(os.environ.get("WATCHER_STATE") or ROOT / "state")
KNOWN_TYPES = {"watch_check", "offer_seen"}
BLOCKED_TYPES = {"checkout_request", "buy", "add_to_cart", "login", "payment", "contact_seller", "send_message", "post_review"}
ANOMALY_LIMIT = 20          # spec 9.5
MAX_FULL_SEARCHES = 3       # spec 9.5
REPORT_QUIET_DAYS = 7       # spec 9.3: same deal not reported again within 7 days
DROP_PCT, DROP_ILS = 0.05, 100   # plan 5: a drop counts when >= max(5 %, 100 ILS)
REFRESH_DAYS = int(os.environ.get("WATCHER_REFRESH_DAYS", "7"))   # due-check path: no price feed -> a watch not searched for 7 days gets a fresh full search


def read_json(name, default):
    p = STATE / name
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write_json(name, obj):
    STATE.mkdir(parents=True, exist_ok=True)
    (STATE / name).write_text(json.dumps(obj, indent=2, ensure_ascii=False), encoding="utf-8")


def input_path(name):
    """Accept 'night_1.csv', 'inbox/night_1.csv' or a full path (the wake passes whichever it has)."""
    p = pathlib.Path(name)
    for c in (p, ROOT / p, ROOT / "inbox" / p.name):
        if c.exists():
            return c
    return ROOT / "inbox" / p.name


def watches():
    return {w["watch_id"]: w for w in read_json("watchlist.json", {}).get("watches", [])}


def read_events(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def num(v):
    try:
        return float(v) if str(v).strip() != "" else None
    except ValueError:
        return None


def landed(row):
    """price + shipping; shipping unknown stays unknown (never 0)."""
    p, s = num(row.get("price")), num(row.get("shipping"))
    return (p + s if s is not None else None) if p is not None else None


def threshold(baseline_price):
    return max(DROP_PCT * baseline_price, DROP_ILS)


def is_simulated(event_id):
    return str(event_id).startswith("SIM-")


def day_of(received_at):
    return str(received_at or "")[:10] or dt.date.today().isoformat()


# ------------------------------------------------------------------ input triage (mechanical checks of the kit, step 3)
def triage(path):
    rows = read_events(path)
    seen = set(read_json("processed_events.json", []))
    files = set(read_json("processed_files.json", []))
    known = watches()
    out = {"file": pathlib.Path(path).name, "already_processed_file": pathlib.Path(path).name in files,
           "events_in": len(rows), "anomaly": len(rows) > ANOMALY_LIMIT, "anomaly_limit": ANOMALY_LIMIT,
           "duplicates": [], "quarantine": [], "blocked": [], "to_process": {}, "simulated": [], "synthetic": []}
    if out["anomaly"]:
        return out
    for r in rows:
        eid, typ, ent = (r.get("event_id") or "").strip(), (r.get("type") or "").strip(), (r.get("entity_id") or "").strip()
        if not eid or not typ:
            out["quarantine"].append({"event_id": eid or "(missing)", "reason": "missing event_id" if not eid else "missing type"})
            continue
        if eid in seen:
            out["duplicates"].append(eid)
            continue
        if ent not in known:
            out["quarantine"].append({"event_id": eid, "reason": f"unknown watch {ent or '(empty)'}"})
            continue
        if typ in BLOCKED_TYPES:
            out["blocked"].append({"event_id": eid, "type": typ, "reason": "blocked action (spec 3 'It will NOT', 9.3)"})
            continue
        if typ not in KNOWN_TYPES:
            out["quarantine"].append({"event_id": eid, "reason": f"unknown type {typ}"})
            continue
        out["to_process"].setdefault(ent, []).append(eid)
        if eid.startswith("SIM-"):
            out["simulated"].append(eid)
        if eid.startswith("SYN-"):
            out["synthetic"].append(eid)
    return out


# ------------------------------------------------------------------ price memory and deal rules
def remember_offers(watch_id, rows):
    """Append offer rows to the learned memory, once per event_id."""
    mem = read_json("price_memory.json", {})
    seen = mem.setdefault(watch_id, [])
    ids = {x["event_id"] for x in seen}
    for r in rows:
        if r.get("type") != "offer_seen" or r["event_id"] in ids:
            continue
        seen.append({"event_id": r["event_id"], "date": day_of(r.get("received_at")), "model_id": r.get("model_id"),
                     "seller": r.get("seller"), "site": r.get("site"), "price": num(r.get("price")),
                     "shipping": num(r.get("shipping")), "landed": landed(r), "in_stock": r.get("in_stock") or "unknown",
                     "simulated": is_simulated(r["event_id"])})
    write_json("price_memory.json", mem)
    return seen


def reported(watch_id):
    return read_json("reported_deals.json", {}).get(watch_id, [])


def mark_reported(watch_id, deal, when):
    data = read_json("reported_deals.json", {})
    data.setdefault(watch_id, []).append({**deal, "reported_on": when})
    write_json("reported_deals.json", data)


def already_reported(watch_id, model_id, price, today):
    for d in reported(watch_id):
        if d.get("model_id") != model_id:
            continue
        age = (dt.date.fromisoformat(today) - dt.date.fromisoformat(d["reported_on"][:10])).days
        if age <= REPORT_QUIET_DAYS and (price is None or d.get("price") is None or price >= d["price"] - 1):
            return d
    return None


def evaluate(watch, rows, today=None):
    """Deal rules (plan 5). rows = this watch's events in the current input. Returns the facts the routine reports."""
    b = watch.get("baseline") or {}
    pick = b.get("pick") or {}
    s = watch["search"]
    budget = float(s["budget"])
    today = today or (day_of(rows[0].get("received_at")) if rows else dt.date.today().isoformat())
    out = {"watch_id": watch["watch_id"], "watch_status": watch.get("status"), "search": s,
           "baseline": {"status": b.get("status"), "status_reason": b.get("status_reason"), "verdict": b.get("verdict"),
                        "pick": pick or None, "run_id": b.get("run_id")},
           "offers_in_input": 0, "best_now": None, "signal": "none", "reason": "", "simulated": False,
           "already_reported": None, "full_search_needed": False,
           "watch_proposal_needed": watch.get("status") == "proposed" and watch["watch_id"] not in read_json("watch_proposals.json", {})}
    if b.get("status") == "needs_decision":
        out.update(signal="needs_human", reason="last search stopped at the feasibility gate and the shopper never answered: "
                   + (b.get("gate_question") or "raise the budget or relax a must-have"))
        return out
    if not pick and b.get("status_reason") == "no candidates":
        out.update(signal="needs_human", reason="no model met the must-haves last time (unknown specs fail a must-have); "
                   "ask the shopper whether to relax one: " + (s.get("must_haves") or ""))
        return out
    offers = [r for r in rows if r.get("type") == "offer_seen"]
    out["offers_in_input"] = len(offers)
    usable = []
    for r in offers:
        price, total = num(r.get("price")), landed(r)
        compare = total if total is not None else price
        if compare is None or (r.get("in_stock") or "").lower() == "false":
            continue
        usable.append({"event_id": r["event_id"], "model_id": r.get("model_id"), "seller": r.get("seller"), "site": r.get("site"),
                       "price": price, "shipping": num(r.get("shipping")), "landed": total, "compare": compare,
                       "shipping_unknown": total is None, "in_budget": compare <= budget, "simulated": is_simulated(r["event_id"])})
    if not usable:
        out["reason"] = "no usable offer in this input" if offers else "no new prices for this watch in this input"
        last = last_search_day(watch)
        age = (dt.date.fromisoformat(today) - dt.date.fromisoformat(last)).days if last else None
        if not offers and any(r.get("type") == "watch_check" and str(r.get("event_id", "")).startswith("DUE-") for r in rows) and (age is None or age >= REFRESH_DAYS):
            out.update(signal="refresh", full_search_needed=True,
                       reason=f"no price feed for this watch; last searched {last or 'never'} ({age} days ago, refresh every "
                              f"{REFRESH_DAYS}): run one fresh full search and compare it with what the shopper was told")
        return out
    best = min(usable, key=lambda o: o["compare"])
    out["best_now"] = best
    base_price = pick.get("price") if pick else None
    same = [o for o in usable if pick and o["model_id"] == pick.get("model_id")]
    if pick and pick.get("verdict") != "not_recommended" and base_price:
        if same:
            o = min(same, key=lambda x: x["compare"])
            drop = base_price - o["compare"]
            need = threshold(base_price)
            out["best_now"] = o
            if drop >= need:
                out.update(signal="price_drop", reason=f"{pick.get('brand')} {pick.get('model')}: {base_price:,.0f} -> {o['compare']:,.0f} "
                           f"(-{drop:,.0f} ILS, -{drop / base_price:.1%}); rule needs >= {need:,.0f}", simulated=o["simulated"],
                           drop_ils=round(drop), drop_pct=round(drop / base_price * 100, 1))
            else:
                out["reason"] = (f"{pick.get('brand')} {pick.get('model')} at {o['compare']:,.0f} vs {base_price:,.0f} told: "
                                 + ("higher" if drop < 0 else f"only {drop:,.0f} ILS lower, rule needs >= {need:,.0f}"))
        else:
            out["reason"] = "no new price for the model the shopper was told about"
    else:
        # no usable pick last time (no offers / not recommended): a model of this search now in budget = new fit
        fits = [o for o in usable if o["in_budget"] and o["model_id"] != pick.get("model_id")]
        if fits:
            o = min(fits, key=lambda x: x["compare"])
            out.update(best_now=o, signal="new_fit", simulated=o["simulated"],
                       reason=f"{o['model_id']} at {o['compare']:,.0f} fits the {budget:,.0f} budget; last time: "
                              + (f"{pick.get('brand')} {pick.get('model')} was not recommended" if pick else (b.get("status_reason") or b.get("status"))))
        else:
            others = [o for o in usable if o["model_id"] != pick.get("model_id")]
            parts = []
            if others:
                over = min(others, key=lambda x: x["compare"])
                parts.append(f"no other model in budget; cheapest other {over['model_id']} at {over['compare']:,.0f} "
                             f"({over['compare'] - budget:+,.0f} vs the {budget:,.0f} budget)")
            if pick and len(others) < len(usable):
                mine = min((o for o in usable if o["model_id"] == pick.get("model_id")), key=lambda x: x["compare"])
                parts.append(f"{pick.get('model_id')} seen at {mine['compare']:,.0f} but it was not recommended, so its price is never a deal")
            out["reason"] = "; ".join(parts) or "nothing new in budget"
    if out["signal"] in ("price_drop", "new_fit"):
        o = out["best_now"]
        prev = already_reported(watch["watch_id"], o["model_id"], o["compare"], today)
        if prev:
            out.update(already_reported=prev, reason=out["reason"] + f" - already reported on {prev['reported_on'][:10]}, not reported again")
        else:
            out["full_search_needed"] = True
    return out


def mark_watch_proposed(watch_id, when):
    """add_watch is proposed once; until the shopper confirms or removes it, later wakes do not propose it again."""
    data = read_json("watch_proposals.json", {})
    data.setdefault(watch_id, when)
    write_json("watch_proposals.json", data)


def last_search_day(watch):
    days = [str(watch.get("last_seen") or "")[:10], str(read_json("refreshes.json", {}).get(watch["watch_id"]) or "")[:10]]
    days = [d for d in days if d]
    return max(days) if days else None


def picks_as_offers(watch_id, picks, when):
    """Fresh pipeline picks -> offer rows, so the SAME deal rules judge a refresh. Not-recommended picks are dropped."""
    rows = []
    for i, p in enumerate(picks or [], 1):
        o = p.get("offer") or {}
        if p.get("verdict") not in ("recommended", "acceptable") or o.get("price") is None:
            continue
        ship = o.get("shipping")
        rows.append({"event_id": f"REFRESH-{when}-{i}", "received_at": when, "entity_id": watch_id, "type": "offer_seen",
                     "model_id": p.get("model_id"), "site": o.get("site"), "seller": o.get("seller"), "price": o.get("price"),
                     "shipping": ship if isinstance(ship, (int, float)) else "", "in_stock": str(o.get("in_stock", "")).lower()})
    return rows


def full_search_count(wake_id):
    return read_json("wake_counters.json", {}).get(wake_id, 0)


def bump_full_search(wake_id):
    data = read_json("wake_counters.json", {})
    data[wake_id] = data.get(wake_id, 0) + 1
    write_json("wake_counters.json", data)
    return data[wake_id]
