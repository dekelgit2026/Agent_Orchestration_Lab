#!/usr/bin/env python3
"""Deterministic validator for a ShopIQ run. Usage: python tools/check_shop.py runs/<id>/
Reads need.json (budget, must_haves, category), scout.json, deals.json, reviews.json, recommendation.json.
Prints PASS/FAIL/WARN lines. Exit 0 = no FAIL, 1 = at least one FAIL. No model involved."""
import json
import pathlib
import sys

BLOCKED = ("amazon.", "aliexpress.", "ebay.", "booking.com", "airbnb.")


def load(d, n):
    p = pathlib.Path(d) / n
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def meets(specs, m):
    v = (specs or {}).get(m["key"])
    if v is None or v == "unknown":
        return False
    try:
        if m["op"] == ">=":
            return float(v) >= float(m["value"])
        if m["op"] == "<=":
            return float(v) <= float(m["value"])
        if m["op"] == "between":
            return float(m["value"][0]) <= float(v) <= float(m["value"][1])
        return abs(float(v) - float(m["value"])) < 1e-9
    except (TypeError, ValueError):
        pass
    return str(v).lower() == str(m["value"]).lower()


def main(d):
    need = load(d, "need.json")
    if not need:
        print("FAIL need.json missing")
        return 1
    fails = []

    def check(name, ok, why=""):
        print(("PASS " if ok else "FAIL ") + name + ("" if ok else f" - {why}"))
        if not ok:
            fails.append(name)

    def warn(name, why):
        print(f"WARN {name} - {why}")

    budget = need["budget"]
    scout = {o["model_id"]: o for o in ((load(d, "scout.json") or {}).get("options") or [])}
    deals = {o["model_id"]: o for o in ((load(d, "deals.json") or {}).get("options") or [])}
    reviews = {o["model_id"]: o for o in ((load(d, "reviews.json") or {}).get("options") or [])}
    rec = load(d, "recommendation.json") or {}
    picks = rec.get("options") or []
    check("candidates found", bool(scout), "scout returned no models")
    check("recommendation present", bool(picks), "no ranked picks")
    for i, p in enumerate(picks[:3], 1):
        mid, o = p.get("model_id"), p.get("offer") or {}
        price = o.get("landed_total")
        check(f"pick {i} in candidate list", mid in scout, f"{mid} was not proposed by the scout")
        offers = [deals[mid]["best_offer"]] + (deals[mid].get("other_offers") or []) if mid in deals else []
        match = next((x for x in offers if x.get("site") == o.get("site") and isinstance(price, (int, float))
                      and abs((x.get("landed_total") or -1) - price) <= 1), None)
        check(f"pick {i} price matches an offer", match is not None, f"{o.get('site')} {price} not found in deal-hunter offers (invented or changed)")
        check(f"pick {i} within budget", isinstance(price, (int, float)) and price <= budget, f"{price} > budget {budget}")
        check(f"pick {i} in stock", bool(match and match.get("in_stock")), "offer not in stock or unknown")
        bad = [f"{m['key']} {m['op']} {m['value']}" for m in need.get("must_haves") or [] if not meets((scout.get(mid) or {}).get("specs"), m)]
        check(f"pick {i} must-haves", not bad, "fails " + ", ".join(bad))
        site = str(o.get("site") or "")
        check(f"pick {i} source allowed", not any(b in site for b in BLOCKED), f"{site} is a blocked source")
        check(f"pick {i} evidence", bool(match and match.get("url") and match.get("retrieved_at")), "offer has no url/retrieved_at")
        if match and match.get("importer") == "parallel":
            warn(f"pick {i} parallel import", "warranty via importer, not official")
        r = reviews.get(mid) or {}
        if i > 1 and not isinstance(r.get("rating"), (int, float)):
            warn(f"pick {i} rating unknown", "no buyer rating found")
    ids = [p.get("model_id") for p in picks[:3]]
    check("picks distinct", len(ids) == len(set(ids)), "same model listed twice")
    if picks:
        top = picks[0].get("model_id")
        r = reviews.get(top) or {}
        rated_alt = [p for p in picks[1:3] if isinstance((reviews.get(p.get("model_id")) or {}).get("rating"), (int, float))]
        check("recommended pick rated", isinstance(r.get("rating"), (int, float)) or not rated_alt,
              "recommended model has no rating while a rated alternative exists")
        ok_alt = [p for p in picks[1:3] if (reviews.get(p.get("model_id")) or {}).get("reliability") in ("good", "mixed")]
        check("recommended reliability", r.get("reliability") != "poor" or not ok_alt,
              "recommended model has POOR reliability while a better-rated alternative exists")
        reason = str((rec.get("recommendation") or {}).get("reason") or "").lower()
        claims_rated = any(w in reason for w in ("among rated", "best-rated", "best rated", "highest rated", "top-rated", "top rated"))
        check("reason matches data", not (claims_rated and not isinstance(r.get("rating"), (int, float))),
              "the reason claims the pick is rated, but the recommended model has no buyer rating - say it is unrated")
        if len(picks) < 3:
            warn("fewer than 3 picks", f"only {len(picks)} qualify")
        print(f"PICK1 {picks[0].get('offer', {}).get('landed_total')} / BUDGET {budget}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "."))
