"""ShopIQ tools. Tier 1 = local catalog/offer/review data (SQLite, seeded from SYNTHETIC fixtures, plus what earlier
runs learned). Tier 2 = web search on an allowlist of Israeli shops and review/spec sites, unlocked only when an
agent's Tier-1 tools all failed. Every engine calls the same functions.

Fault injection (per run): down = ["catalog", "zap", "retailers", "reviews", "web"]
"""
import time
from datetime import datetime, timezone

import db

# ---------------------------------------------------------------- source policy (architect decision, not the agent's)
IL_RETAILERS = ["ksp.co.il", "ivory.co.il", "bug.co.il", "wallashops.co.il", "payngo.co.il", "lastprice.co.il"]
WEB_SOURCES = {
    "deals": ["zap.co.il", "wallashops.co.il", "ksp.co.il", "ivory.co.il", "bug.co.il", "payngo.co.il",
              "lastprice.co.il", "shekem-electric.co.il"],
    "specs": ["zap.co.il", "lenovo.com", "dell.com", "hp.com", "asus.com", "apple.com", "acer.com", "msi.com",
              "bosch-home.com", "samsung.com", "electrolux.com", "miele.com", "beko.com", "haier.com", "notebookcheck.net"],
    "reviews": ["zap.co.il", "notebookcheck.net", "rtings.com", "techradar.com", "tomsguide.com"],   # pcmag.com removed: blocks Anthropic's crawler
}
# Agents never search these: their terms prohibit robots / automated data extraction (verify before changing).
# They are offered to the shopper as manual links instead.
BLOCKED_SOURCES = ["amazon.com", "amazon.de", "amazon.co.uk", "aliexpress.com", "ebay.com", "booking.com", "airbnb.com"]
# Automated-access terms of the allowed sites were NOT verified by the builder: check each before using with students.
TERMS_STATUS = {d: "unverified - check the site's terms" for k in WEB_SOURCES for d in WEB_SOURCES[k]}

CONNECTOR_TOOLS = {"product-scout": ["catalog_search"], "deal-hunter": ["zap_compare", "retailer_search"],
                   "review-analyst": ["review_lookup"]}
WEB_KIND = {"product-scout": "specs", "deal-hunter": "deals", "review-analyst": "reviews"}
WEB_TOOL_NAMES = {"web_search", "web_fetch", "WebSearch", "WebFetch"}


class ToolError(Exception):
    pass


def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _down(faults, name):
    if name in (faults or {}).get("down", []):
        raise ToolError(f"{name} source unavailable (HTTP 503, fault injected)")


# Evidence classes (V2) - assigned by CODE from where a row came from, never by the model:
#   synthetic = lab fixture data (made up)      snapshot = dated real catalog snapshot (stock/shipping not verified)
#   cache     = seen by an earlier live run     live     = read on a real web page in this run
#   estimate  = a number the model produced without a tool result behind it (flagged, never "success")
EVIDENCE_OF_ORIGIN = {"fixture": "synthetic", "demo": "synthetic", "catalog": "snapshot", "run": "cache", "web": "cache", "zap_live": "live", "store_live": "live"}
EVIDENCE_CLASSES = ("synthetic", "snapshot", "cache", "live", "estimate")


def landed(price, shipping):
    """Landed total = price + shipping, computed in code. Unknown shipping -> unknown landed total (never 0)."""
    if not isinstance(price, (int, float)):
        return None
    if isinstance(shipping, (int, float)):
        return round(price + shipping, 2)
    if str(shipping).strip().lower() in ("free", "0", "included"):
        return price
    return None


def _offer_row(o):
    ship = o["shipping"] if o["shipping"] is not None else "unknown"
    return {"offer_id": f"{o['site']}#{o['id']}", "site": o["site"], "seller": o["seller"], "price": o["price"],
            "shipping": ship, "landed_total": landed(o["price"], ship),
            "evidence_hint": EVIDENCE_OF_ORIGIN.get(o["origin"], "estimate"), "currency": "ILS", "in_stock": o["in_stock"],
            "delivery_days": o["delivery_days"] if o["delivery_days"] is not None else "unknown",
            "warranty": o["warranty"], "importer": o["importer"], "url": o["url"], "origin": o["origin"],
            "retrieved_at": o["retrieved_at"], "remarks": o.get("remarks") or ""}


# ---------------------------------------------------------------- Tier 1 tools
def catalog_search(args, faults):
    _down(faults, "catalog")
    cat = (args.get("category") or "").lower().strip()
    dataset = "real" if (faults or {}).get("_catalog") == "real" else "sample"
    rows = db.find_models(cat or None, args.get("query"), dataset)
    if not rows:
        raise ToolError(f"no models in the local catalog for category '{cat}' - not covered yet")
    br = db.brands()
    return {"source": "local catalog (SQLite)", "retrieved_at": now_iso(), "results": [
        {"model_id": r["id"], "category": r["category"], "brand": r["brand"], "model": r["model"], "aliases": r["aliases"],
         "specs": r["specs"], "brand_tier": (br.get(r["brand"]) or {}).get("tier", "unknown"),
         "brand_service_il": (br.get(r["brand"]) or {}).get("il_service", "unknown"), "origin": r["origin"],
         "image_url": r.get("image_url") or "", "image_source": r.get("image_source") or "", "source_url": r.get("source_url") or ""} for r in rows]}


def price_cache(args, faults):
    """Offers that earlier runs saw within the TTL (any site). A hit means no new search is needed."""
    _down(faults, "cache")
    # Demo-learned rows (simulated data) are only visible to Demo runs; live runs see only live-learned rows.
    allowed = ("demo",) if (faults or {}).get("_engine") == "demo" else ("run", "web")
    rows = [o for o in db.offers_for(args.get("model_id")) if o["origin"] in allowed]
    db.bump("cache_hits" if rows else "cache_misses")
    return {"source": "local price cache (SQLite, 6h TTL)", "retrieved_at": now_iso(), "cache": "hit" if rows else "miss",
            "results": [{**_offer_row(o), "fresh_for_min": o["fresh_for_min"]} for o in rows]}


def _off(faults, source):
    """The shopper switched this source off for the search (real catalog): the tool refuses."""
    if (faults or {}).get("_sources") is not None and source not in faults["_sources"]:
        raise ToolError(f"{source} is switched off for this search (Mission > Sources)")


def zap_compare(args, faults):
    _down(faults, "zap")
    _off(faults, "zap")
    rows = [o for o in db.offers_for(args.get("model_id"), ["zap.co.il"]) if o["origin"] in ("fixture", "catalog")]
    return {"source": "zap.co.il (fixture)", "retrieved_at": now_iso(), "results": [_offer_row(o) for o in rows]}


def retailer_search(args, faults):
    _down(faults, "retailers")
    site = args.get("site")
    if site not in IL_RETAILERS:
        raise ToolError(f"site '{site}' is not on the retailer allowlist {IL_RETAILERS}")
    rows = [o for o in db.offers_for(args.get("model_id"), [site]) if o["origin"] == "fixture"]
    return {"source": f"{site} (fixture)", "retrieved_at": now_iso(), "results": [_offer_row(o) for o in rows]}


def review_lookup(args, faults):
    _down(faults, "reviews")
    rows = db.reviews_for(args.get("model_id"))      # no data = EMPTY result, not an error (V2: empty != error)
    return {"source": "review summaries (SQLite)", "retrieved_at": now_iso(),
            "note": "" if rows else "no review data for this model - say rating unknown", "results": [
        {"model_id": r["model_id"], "rating": r["avg"], "reviews_count": r["count"], "reliability": r["reliability"],
         "notes": r["notes"], "source": r["source"], "source_url": r["url"], "origin": r["origin"]} for r in rows]}


def _web_fallback(args, faults):
    """Demo engine only: simulated web offers. Live engines use real web search on the allowlist."""
    _down(faults, "web")
    import json, pathlib
    data = json.loads((pathlib.Path(db.FIX) / "web_fallback.json").read_text(encoding="utf-8"))
    if args.get("kind") != "offers":
        raise ToolError("Demo web fallback only simulates shop offers")
    rows = [o for o in data["offers"] if o["model_id"] == args.get("model_id")]
    return {"source": "web (simulated)", "retrieved_at": now_iso(), "results": [
        {"offer_id": o["url"], "site": o["domain"], "seller": o["seller"], "price": o["price"], "shipping": o["shipping"],
         "landed_total": landed(o["price"], o["shipping"]), "evidence_hint": "live", "currency": "ILS", "in_stock": o["in_stock"],
         "delivery_days": o["delivery_days"], "warranty": o["warranty"], "importer": o["importer"], "url": o["url"],
         "origin": "web"} for o in rows]}


_MODEL = {"type": "object", "properties": {"model_id": {"type": "string"}}, "required": ["model_id"]}
TOOLS = {
    "catalog_search": {"description": "Search the local product catalog (brands, models, specs). category: laptop|dishwasher|...; optional query text.",
                       "schema": {"type": "object", "properties": {"category": {"type": "string"}, "query": {"type": "string"}}, "required": ["category"]},
                       "fn": catalog_search},
    "price_cache": {"description": "Offers seen by earlier runs in the last 6 hours for a model (any site). Check this FIRST: a hit avoids new searches.",
                    "schema": _MODEL, "fn": price_cache},
    "zap_compare": {"description": "Zap.co.il price comparison for a model: offers from many Israeli stores (price, shipping, stock, warranty, importer).",
                    "schema": _MODEL, "fn": zap_compare},
    "retailer_search": {"description": "Search one Israeli retailer for a model. site: " + ", ".join(IL_RETAILERS),
                        "schema": {"type": "object", "properties": {"model_id": {"type": "string"}, "site": {"type": "string", "enum": IL_RETAILERS}},
                                   "required": ["model_id", "site"]}, "fn": retailer_search},
    "review_lookup": {"description": "Buyer rating summary and reliability notes for a model.", "schema": _MODEL, "fn": review_lookup},
    "web_search": {"description": "Tier-2 fallback (simulated in Demo).",
                   "schema": {"type": "object", "properties": {"kind": {"type": "string"}, "model_id": {"type": "string"}}, "required": ["kind"]},
                   "fn": _web_fallback},
}
AGENT_TOOLS = {
    "product-scout": ["catalog_search", "web_search"],
    "deal-hunter": ["price_cache", "zap_compare", "retailer_search", "web_search"],
    "review-analyst": ["review_lookup", "web_search"],
    "recommender": [],
    "shop-solo": ["catalog_search", "price_cache", "zap_compare", "retailer_search", "review_lookup", "web_search"],
}


def call_tool(name, args, faults):
    if name not in TOOLS:
        return False, {"error": f"unknown tool {name}"}
    try:
        return True, TOOLS[name]["fn"](args or {}, faults or {})
    except ToolError as e:
        return False, {"error": str(e)}
    except Exception as e:
        return False, {"error": f"{type(e).__name__}: {e}"}


def client_tools(agent):
    return [n for n in AGENT_TOOLS[agent] if n != "web_search"]


def tools_store_domains():
    """Shop domains that map to a choosable source, plus the stores we never read directly."""
    import stores
    return {v["domain"] for v in stores.SOURCES.values()} | set(stores.NOT_READ)


def anthropic_tool_defs(agent):
    return [{"name": n, "description": TOOLS[n]["description"], "input_schema": TOOLS[n]["schema"]} for n in client_tools(agent)]


def anthropic_web_tools(agent, searches=3, fetches=3, model="", only=None):
    """Server web tools for one research call. Budget comes from the RUN (shared across agents), not per agent.
    Haiku uses the basic tool versions (the _20260209 dynamic-filtering variants need Sonnet/Opus)."""
    kind = WEB_KIND.get(agent)
    doms = WEB_SOURCES[kind] if kind else sorted({d for v in WEB_SOURCES.values() for d in v})
    doms = [d for d in doms if d not in BLOCKED_SOURCES]
    if only is not None and kind == "deals":       # shop sites the shopper switched off are not searched (review/spec sites stay)
        import stores
        doms = [d for d in doms if stores.source_of(d) in only or (not stores.source_of(d) and d not in tools_store_domains())]
    basic = "haiku" in model
    out = []
    if searches > 0:
        out.append({"type": "web_search_20250305" if basic else "web_search_20260209", "name": "web_search",
                    "max_uses": searches, "allowed_domains": doms})
    if fetches > 0:
        out.append({"type": "web_fetch_20250910" if basic else "web_fetch_20260209", "name": "web_fetch",
                    "max_uses": fetches, "allowed_domains": doms, "max_content_tokens": 2000})
    return out
