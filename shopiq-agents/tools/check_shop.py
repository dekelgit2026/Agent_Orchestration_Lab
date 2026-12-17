#!/usr/bin/env python3
"""Deterministic validator for a ShopIQ run. Usage: python tools/check_shop.py runs/<id>/
Reads need.json (budget, must_haves, category), scout.json, deals.json, reviews.json, recommendation.json.
Prints PASS/FAIL/WARN lines. Exit 0 = no FAIL, 1 = at least one FAIL. No model involved."""
import json
import pathlib
import sys

BLOCKED = ("amazon.", "aliexpress.", "ebay.", "booking.com", "airbnb.")
EVIDENCE = ("synthetic", "snapshot", "cache", "live", "estimate")
VERDICT_ORDER = {"recommended": 0, "acceptable": 1, "not_recommended": 2}


def num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def landed(price, shipping):
    """Same rule as the app: unknown shipping -> unknown landed total (never price + 0)."""
    if not num(price):
        return None
    if num(shipping):
        return round(price + shipping, 2)
    return price if str(shipping).strip().lower() in ("free", "0", "included") else None


def floor(o):
    return o.get("landed_total") if num(o.get("landed_total")) else (o.get("price") if num(o.get("price")) else None)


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


SOURCE_DOMAINS = {"zap": "zap.co.il", "ivory": "ivory.co.il", "bug": "bug.co.il", "lastprice": "lastprice.co.il", "wallashops": "wallashops.co.il"}


def main(d):
    need = load(d, "need.json")
    req = load(d, "request.json") or {}
    chosen = [SOURCE_DOMAINS[x] for x in req.get("sources") if x in SOURCE_DOMAINS] if req.get("catalog") == "real" and isinstance(req.get("sources"), list) else None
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
    decision = ((rec.get("assessment") or {}).get("decision") or "accept")
    check("recommendation present", bool(picks) or decision == "abstain", "no ranked picks and no abstain decision")
    # V2: arithmetic and evidence are checked on EVERY offer, not only on the picks
    bad_sum, bad_ev = [], []
    for mid, d in deals.items():
        for o in [d.get("best_offer") or {}] + (d.get("other_offers") or []):
            if not o:
                continue
            want = landed(o.get("price"), o.get("shipping"))
            have = o.get("landed_total")
            if not ((want is None and have is None) or (num(want) and num(have) and abs(want - have) <= 1)):
                bad_sum.append(f"{mid}@{o.get('site')}: {o.get('price')} + {o.get('shipping')} != {have}")
            if o.get("evidence") not in EVIDENCE:
                bad_ev.append(f"{mid}@{o.get('site')}: '{o.get('evidence')}'")
    check("landed totals add up", not bad_sum, "; ".join(bad_sum[:4]) + " (unknown shipping must give an unknown total)")
    check("evidence classes valid", not bad_ev, "; ".join(bad_ev[:4]) + f" (allowed: {', '.join(EVIDENCE)})")
    for i, p in enumerate(picks[:3], 1):
        mid, o = p.get("model_id"), p.get("offer") or {}
        price = floor(o)
        check(f"pick {i} in candidate list", mid in scout, f"{mid} was not proposed by the scout")
        offers = [deals[mid]["best_offer"]] + (deals[mid].get("other_offers") or []) if mid in deals else []
        match = next((x for x in offers if x.get("site") == o.get("site") and num(price) and num(floor(x))
                      and abs(floor(x) - price) <= 1), None)
        check(f"pick {i} price matches an offer", match is not None, f"{o.get('site')} {price} not found in deal-hunter offers (invented or changed)")
        if match and not num(match.get("landed_total")) and num(price) and price <= budget:
            warn(f"pick {i} budget uncertain", f"price {price} fits, but shipping is unknown - the landed total may exceed {budget}")
        check(f"pick {i} within budget", num(price) and price <= budget, f"{price} > budget {budget}")
        check(f"pick {i} in stock", bool(match and match.get("in_stock")), "offer not in stock or unknown")
        bad = [f"{m['key']} {m['op']} {m['value']}" for m in need.get("must_haves") or [] if not meets((scout.get(mid) or {}).get("specs"), m)]
        check(f"pick {i} must-haves", not bad, "fails " + ", ".join(bad))
        site = str(o.get("site") or "")
        check(f"pick {i} source allowed", not any(b in site for b in BLOCKED), f"{site} is a blocked source")
        if isinstance(chosen, list):
            check(f"pick {i} source chosen", any(dom in site for dom in chosen), f"{site} was switched off for this search")
        check(f"pick {i} evidence", bool(match and match.get("url") and match.get("retrieved_at")), "offer has no url/retrieved_at")
        if match and match.get("evidence") == "estimate":
            warn(f"pick {i} price is an estimate", "no tool result behind the number")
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
        reco = rec.get("recommendation") or {}
        reason = str(reco.get("reason") or "").lower()
        o1 = picks[0].get("offer") or {}
        d1 = deals.get(top) or {}
        m1 = next((x for x in [d1.get("best_offer") or {}] + (d1.get("other_offers") or []) if x.get("site") == o1.get("site")), o1)
        # unsupported claims: the reason may only say what the evidence shows
        claims = []
        if any(w in reason for w in ("among rated", "best-rated", "best rated", "highest rated", "top-rated", "top rated")) \
                and not num(r.get("rating")):
            claims.append("claims the pick is rated, but it has no buyer rating")
        if "free shipping" in reason and not (num(m1.get("shipping")) and m1["shipping"] == 0):
            claims.append("claims free shipping, but shipping is " + str(m1.get("shipping")))
        if "in stock" in reason and "not in stock" not in reason and m1.get("in_stock") is not True:
            claims.append("claims in stock, but stock is not confirmed")
        if "official importer" in reason and m1.get("importer") != "official":
            claims.append("claims official importer, but importer is " + str(m1.get("importer")))
        if "cheapest" in reason and any(num(floor(q.get("offer") or {})) and floor(q.get("offer") or {}) < (floor(o1) or 0) - 1 for q in picks[1:3]):
            claims.append("claims cheapest, but another pick costs less")
        check("reason matches data", not claims, "; ".join(claims))
        # verdict consistency: "recommended" needs a rating, non-poor reliability and a confirmed landed total
        v = reco.get("verdict") or picks[0].get("verdict")
        if v is not None:
            check("verdict valid", v in VERDICT_ORDER, f"verdict '{v}' is not recommended|acceptable|not_recommended")
        if v == "recommended":
            miss = [x for x, ok in (("buyer rating", num(r.get("rating"))), ("non-poor reliability", r.get("reliability") != "poor"),
                                    ("known landed total", num(m1.get("landed_total")))) if not ok]
            check("recommended verdict supported", not miss, "verdict 'recommended' without " + ", ".join(miss))
        if len(picks) < 3:
            warn("fewer than 3 picks", f"only {len(picks)} qualify")
        print(f"PICK1 {picks[0].get('offer', {}).get('landed_total')} / BUDGET {budget}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "."))
