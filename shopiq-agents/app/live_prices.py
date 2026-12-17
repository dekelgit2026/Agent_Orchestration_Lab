"""Live price check: today's offers for the leading candidates, read from their Zap model pages by CODE.

No model, no web search, $0. Each Zap model page carries a schema.org Product block (meant for machines) with
an AggregateOffer: lowest and highest price, number of stores, and the listed offers (store, price, shipping,
delivery days). This module reads that block only. Rules:
  * robots.txt is checked before every site; a disallowed page is skipped, never forced
  * at most MAX_PAGES pages per search, one page per second, 10 s timeout, generic user agent
  * what was read is kept 6 hours (origin 'zap_live'), so repeated searches do not read the page again
  * listed on Zap today = the store offers it today; stock at the store itself is NOT verified (said in remarks)
Switched on with SHOPIQ_LIVE_PRICES=1 (the online app sets it). Off by default, so tests never touch the network.
Zap's terms for automated reading were not verified by the builder: check them before wider use.
"""
import json
import os
import re
import threading
import time
import urllib.parse
import urllib.request
import urllib.robotparser
from datetime import datetime, timezone

import db

UA = "ShopIQ-class-demo/0.2 (educational price check, a few pages per search)"
ORIGIN = "zap_live"
_robots, _lock, _last = {}, threading.Lock(), [0.0]


def enabled():
    return os.environ.get("SHOPIQ_LIVE_PRICES", "0") == "1"


def max_pages():
    try:
        return max(0, min(int(os.environ.get("SHOPIQ_LIVE_PAGES", "6")), 10))
    except ValueError:
        return 6


def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def allowed(url):
    p = urllib.parse.urlparse(url)
    if p.scheme != "https" or not (p.netloc == "zap.co.il" or p.netloc.endswith(".zap.co.il")):
        return False                                  # Zap model pages only
    base = f"{p.scheme}://{p.netloc}"
    with _lock:
        if base not in _robots:
            rp = urllib.robotparser.RobotFileParser(base + "/robots.txt")
            try:
                rp.read()
            except Exception:
                rp = False                            # robots.txt unreadable -> do not read the site
            _robots[base] = rp
    rp = _robots[base]
    return bool(rp) and rp.can_fetch(UA, url)


def fetch(url):
    """One polite page read (at most one per second across the app)."""
    with _lock:
        wait = 1.0 - (time.time() - _last[0])
        if wait > 0:
            time.sleep(wait)
        _last[0] = time.time()
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "he,en;q=0.8"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return r.read(3_000_000).decode("utf-8", "replace")


def _num(v):
    try:
        x = float(str(v).replace(",", ""))
        return x if x == x and x >= 0 else None
    except (TypeError, ValueError):
        return None


def parse(html):
    """The page's schema.org AggregateOffer -> {low, high, stores, offers:[{seller, price, shipping, delivery_days}]}.
    None when the page has no such block (layout changed, not a model page)."""
    for blk in re.findall(r'<script[^>]+application/ld(?:\+|&#x2B;|&#43;|%2B)json[^>]*>(.*?)</script>', html, re.S | re.I):
        try:
            data = json.loads(blk)
        except ValueError:
            continue
        for item in data if isinstance(data, list) else [data]:
            agg = item.get("offers") if isinstance(item, dict) else None
            if not isinstance(agg, dict) or agg.get("@type") != "AggregateOffer":
                continue
            offers = []
            for o in agg.get("offers") or []:
                price = _num(o.get("price")) if isinstance(o, dict) else None
                if price is None or str(o.get("priceCurrency") or "ILS") != "ILS":
                    continue
                ship = (o.get("shippingDetails") or {})
                rate = _num((ship.get("shippingRate") or {}).get("value"))
                tt = ((ship.get("deliveryTime") or {}).get("transitTime") or {})
                lo, hi = tt.get("minValue"), tt.get("maxValue")
                offers.append({"seller": str((o.get("seller") or {}).get("name") or "store on Zap")[:60], "price": price,
                               "shipping": rate, "delivery_days": f"{lo}-{hi}" if lo is not None and hi is not None else None})
            return {"low": _num(agg.get("lowPrice")), "high": _num(agg.get("highPrice")),
                    "stores": int(_num(agg.get("offerCount")) or len(offers)), "offers": sorted(offers, key=lambda x: x["price"])}
    return None


def zap_url(model_id):
    c = db.conn()
    row = c.execute("SELECT source_url FROM models WHERE id = ?", (model_id,)).fetchone()
    c.close()
    url = row[0] if row else None
    return url if url and "zap.co.il/model.aspx" in url else None


def today(model_id, url, reader=None):
    """Today's offers for one model: from the 6-hour store if read recently, else from its Zap page.
    Returns {"status": "live"|"cached"|"none"|"skipped"|"failed", "offers": [...], "stores": n, "detail": str}."""
    kept = [o for o in db.offers_for(model_id) if o["origin"] == ORIGIN]
    if kept:
        return {"status": "cached", "offers": sorted(kept, key=lambda o: o["price"]), "stores": kept[0].get("importer") or len(kept),
                "detail": "read earlier today (kept 6 h)"}
    if not allowed(url):
        return {"status": "skipped", "offers": [], "stores": 0, "detail": "robots.txt does not allow this page"}
    try:
        page = parse((reader or fetch)(url))
    except Exception as e:
        return {"status": "failed", "offers": [], "stores": 0, "detail": f"page not read ({type(e).__name__})"}
    if page is None:
        return {"status": "failed", "offers": [], "stores": 0, "detail": "no price data on the page (layout changed?)"}
    ts, rows = now_iso(), []
    for o in page["offers"][:8]:
        row = {"site": "zap.co.il", "seller": o["seller"], "price": o["price"], "shipping": o["shipping"], "in_stock": True,
               "delivery_days": o["delivery_days"], "warranty": "not stated", "importer": str(page["stores"]), "url": url,
               "origin": ORIGIN, "retrieved_at": ts}
        db.add_offer(model_id, row)
        rows.append(row)
    if not rows:
        return {"status": "none", "offers": [], "stores": page["stores"], "detail": "no store lists it on Zap today"}
    return {"status": "live", "offers": rows, "stores": page["stores"], "detail": f"{page['stores']} store(s) today, "
            f"from {page['low']:,.0f} ILS" if page["low"] else f"{page['stores']} store(s) today"}


def as_deal_offer(o, stores):
    ship = o.get("shipping")
    ship = ship if isinstance(ship, (int, float)) else "unknown"
    return {"site": "zap.co.il", "seller": o.get("seller"), "price": o["price"], "shipping": ship,
            "landed_total": round(o["price"] + ship, 2) if isinstance(ship, (int, float)) else None, "currency": "ILS",
            "in_stock": True, "delivery_days": o.get("delivery_days") or "unknown", "warranty": "not stated", "importer": "unknown",
            "url": o.get("url"), "retrieved_at": o.get("retrieved_at"), "evidence": "live", "checked_by": "code: Zap live check",
            "remarks": f"listed on Zap today ({stores} store(s)); stock at the store itself not verified"}
