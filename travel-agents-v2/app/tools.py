"""Fixture-backed, read-only search tools (stand-ins for the Expedia / eDreams connectors
and the activity web sources). Every engine (demo, Claude Code, Claude API) calls the SAME
functions, so results are comparable across engines and architectures.

Fault injection (set per run from the UI):
  down: list of sources that raise an error ("expedia", "edreams", "web")
"""
import json
import math
import os
import pathlib
from datetime import date, datetime, timezone

ROOT = pathlib.Path(__file__).resolve().parent.parent
FIX = ROOT / "fixtures"


def _load(name):
    return json.loads((FIX / name).read_text(encoding="utf-8"))


import places


def city_code(s):
    """V2: any city / airport / metro code -> metro code via the place resolver (V1 took the first 3 letters)."""
    return places.metro_of(s)


# Evidence classes (V2), assigned by CODE: synthetic = lab fixture; live = read on a real page in this run, date-specific;
# estimate = indicative 'from' price or a number without a page behind it (shown, flagged, never "success").
EVIDENCE_CLASSES = ("synthetic", "live", "estimate")


def coverage(origin, destination):
    """What the Tier-1 connectors cover - known in code BEFORE any agent runs (V1 found out only after empty calls)."""
    route = f"{city_code(origin)}-{city_code(destination)}"
    dest = city_code(destination)
    return {"route": route, "flights": route in _load("flights.json")["routes"],
            "hotels": dest in _load("hotels.json")["cities"], "activities": dest in _load("activities.json")["cities"],
            "nearby": dest in _load("nearby.json")["cities"]}


def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class ToolError(Exception):
    pass


# ---------------------------------------------------------------- tool functions
def _search_flights(source, args, faults):
    if source in faults.get("down", []):
        raise ToolError(f"{source} connector unavailable (HTTP 503)")
    route = f"{city_code(args.get('origin'))}-{city_code(args.get('destination'))}"
    adults = int(args.get("adults") or 1)
    rows = [r for r in _load("flights.json")["routes"].get(route, []) if r["source"] == source]
    out = []
    for r in rows:
        out.append({
            "offer_id": r["id"], "airline": r["airline"],
            "outbound": f"{args.get('depart_date')} {r['flight_out']}",
            "return": f"{args.get('return_date')} {r['flight_back']}",
            "depart_date": args.get("depart_date"), "return_date": args.get("return_date"),
            "stops": r["stops"], "via": r["via"],
            "price_per_person": r["price_per_person"], "currency": "ILS",
            "total_all_travelers": r["price_per_person"] * adults, "travelers": adults,
            "baggage": r["baggage"] if r["baggage"] else "not stated",
            "remarks": r.get("note", ""), "evidence_hint": "synthetic",
        })
    return {"source": source, "retrieved_at": now_iso(), "fixture": True, "route": route, "results": out}


def _search_hotels(source, args, faults):
    if source in faults.get("down", []):
        raise ToolError(f"{source} connector unavailable (HTTP 503)")
    city = city_code(args.get("city"))
    guests = int(args.get("guests") or 1)
    ci, co = args.get("check_in"), args.get("check_out")
    try:
        nights = (date.fromisoformat(co) - date.fromisoformat(ci)).days
    except Exception:
        raise ToolError("check_in/check_out must be YYYY-MM-DD")
    rooms = max(1, math.ceil(guests / 2))
    rows = [r for r in _load("hotels.json")["cities"].get(city, []) if r["source"] == source]
    out = []
    for r in rows:
        out.append({
            "offer_id": r["id"], "name": r["name"], "area": r["area"],
            "check_in": ci, "check_out": co, "nights": nights, "rooms": rooms, "guests": guests,
            "nightly_per_room": r["nightly_per_room"], "currency": "ILS",
            "total_price": r["nightly_per_room"] * nights * rooms,
            "rating": r["rating"] if r["rating"] is not None else "not stated",
            "cancellation": r["cancellation"] or "not stated",
            "supplied_by": r.get("partner", source),
            "remarks": r.get("note", ""), "evidence_hint": "synthetic",
        })
    return {"source": source, "retrieved_at": now_iso(), "fixture": True, "city": city, "results": out}


def _search_activities(args, faults):
    if "web" in faults.get("down", []):
        raise ToolError("web sources unavailable (timeout)")
    data = _load("activities.json")
    src = args.get("source")
    if src not in data["allowed_sources"]:
        raise ToolError(f"source '{src}' is not on the allowlist {data['allowed_sources']}")
    city = city_code(args.get("city"))
    rows = [r for r in data["cities"].get(city, []) if r["source"] == src]
    out = []
    for r in rows:
        out.append({
            "activity_id": r["id"], "name": r["name"], "area": r["area"], "tags": r["tags"],
            "price_per_person": r["price_pp"] if r["price_pp"] is not None else "not stated",
            "currency": "ILS", "opening_hours": r["hours"], "operating_months": r["months"],
            "closed_weekdays (0=Mon)": r.get("closed_weekdays", []),
            "only_on_dates": r.get("only_dates", []), "duration_hours": r["duration_h"],
            "remarks": r.get("note", ""),
        })
    return {"source": src, "retrieved_at": now_iso(), "fixture": True, "city": city, "results": out}


# ---------------------------------------------------------------- Tier 2: web fallback
# Architect decision (not the agent's): approved public travel sites. Booking.com is excluded (its terms prohibit
# automated assistants). Used ONLY after every Tier-1 connector of the agent has failed.
WEB_SOURCES = {
    "flights": ["google.com", "kayak.com", "skyscanner.net", "skyscanner.com", "momondo.com", "kiwi.com",
                "expedia.com", "elal.com", "aegeanair.com", "wizzair.com", "ryanair.com", "israir.co.il", "arkia.com",
                "kishrey-teufa.co.il"],   # robots.txt checked 3 Dec 2026: public pages allowed, /flights/searchresults/ disallowed
    "hotels": ["google.com", "hotels.com", "expedia.com", "agoda.com", "trip.com", "kayak.com", "tripadvisor.com",
               "hostelworld.com", "marriott.com", "hilton.com", "accor.com"],
    "places": ["google.com", "openstreetmap.org", "wikivoyage.org", "tripadvisor.com", "timeout.com", "lonelyplanet.com"],   # V2: city-neutral
}
# Not searched by agents: their terms prohibit automated access / scraping (verify before changing).
# Airbnb is offered only as a manual link the traveler opens themselves.
BLOCKED_SOURCES = ["booking.com", "airbnb.com"]

# ---------------------------------------------------------------- V2 web modes (ONE place for all wide-mode numbers)
# lean = the class default (unchanged): web only on evidence (not covered / nothing fits / connectors down), shared budget.
# wide = richer search: every specialist gets its own web budget from the first call, with a run-level ceiling.
WEB_MODE_DEFAULT = os.environ.get("TRAVEL_WEB_MODE", "lean").strip().lower()
WIDE_BUDGET = {   # per agent call: web searches, page fetches, max distinct sources
    "flight-searcher": {"search": 4, "fetch": 4, "sources": 3},
    "hotel-searcher": {"search": 4, "fetch": 4, "sources": 3},
    "activity-planner": {"search": 5, "fetch": 5, "sources": 5},
    "area-guide": {"search": 2, "fetch": 2, "sources": 2},
}
WIDE_RUN = {"web_search": 16, "web_fetch": 16, "tool_calls": 80, "wall_s": 420}   # run-level ceiling in wide mode
FETCH_TOKENS = 3000                                                               # page text cap per fetch (both modes)
# Hotel sites whose terms for automated assistants were NOT verified: OFF unless listed in TRAVEL_HOTEL_OPT_IN
# (comma-separated, e.g. "agoda.com"). Check each site's terms of use before enabling it.
HOTEL_OPT_IN_CANDIDATES = ["booking.com", "agoda.com"]
HOTEL_OPT_IN = [d.strip() for d in os.environ.get("TRAVEL_HOTEL_OPT_IN", "").split(",") if d.strip() in HOTEL_OPT_IN_CANDIDATES]
WEB_SOURCES_WIDE = {
    "flights": ["google.com", "kayak.com", "skyscanner.net", "skyscanner.com", "momondo.com", "kiwi.com", "expedia.com",
                "elal.com", "aegeanair.com", "wizzair.com", "ryanair.com", "israir.co.il", "arkia.com", "kishrey-teufa.co.il"],
    "hotels": ["expedia.com", "hotels.com", "tripadvisor.com", "kayak.com", "trivago.com", "google.com"],
    "activities": ["tripadvisor.com", "getyourguide.com", "google.com"],      # + the destination's official tourism sites
    "places": ["google.com", "openstreetmap.org", "wikivoyage.org", "tripadvisor.com", "timeout.com", "lonelyplanet.com"],
}
# Official tourism / municipality sites per metro code (the agent may pick among them; unknown city -> tripadvisor etc. only)
TOURISM = {"ATH": ["thisisathens.org", "visitgreece.gr", "cityofathens.gr"], "ROM": ["turismoroma.it", "italia.it", "comune.roma.it"],
           "PAR": ["parisjetaime.com"], "LON": ["visitlondon.com"], "BCN": ["barcelonaturisme.com"], "AMS": ["iamsterdam.com"],
           "BER": ["visitberlin.de"], "PRG": ["prague.eu"], "VIE": ["vienna.info"], "LIS": ["visitlisboa.com"],
           "MAD": ["esmadrid.com"], "BUD": ["budapestinfo.hu"], "LCA": ["visitcyprus.com"], "IST": ["goturkiye.com"]}
WIDE_KIND = {"flight-searcher": "flights", "hotel-searcher": "hotels", "activity-planner": "activities", "area-guide": "places"}


def web_sources(kind, mode="lean", city=None):
    """The approved domains for a kind of search in a mode. Blocked sources are never returned."""
    if mode == "wide":
        doms = list(WEB_SOURCES_WIDE.get(kind, []))
        if kind == "hotels":
            doms += HOTEL_OPT_IN
        if kind == "activities" and city:
            doms += TOURISM.get(str(city).upper(), [])
    else:
        doms = list(WEB_SOURCES.get(kind, []))
    blocked = [b for b in BLOCKED_SOURCES + HOTEL_OPT_IN_CANDIDATES if b not in HOTEL_OPT_IN]
    return [d for d in dict.fromkeys(doms) if d not in blocked]


def domain_allowed(kind, url_or_domain, mode="lean", city=None):
    """True only for a domain (or subdomain) on the approved list for this kind and mode."""
    s = str(url_or_domain or "").lower()
    host = s.split("://", 1)[-1].split("/", 1)[0].split(":", 1)[0]
    return any(host == d or host.endswith("." + d) for d in web_sources(kind, mode, city))
CONNECTOR_TOOLS = {"flight-searcher": ["expedia_search_flights", "edreams_search_flights"],
                   "hotel-searcher": ["expedia_search_hotels", "edreams_search_hotels"],
                   "area-guide": ["search_nearby"]}
WEB_KIND = {"flight-searcher": "flights", "hotel-searcher": "hotels", "area-guide": "places"}


def _search_nearby(args, faults):
    data = _load("nearby.json")["cities"].get(city_code(args.get("city")), {})
    area = str(args.get("area") or "").split(",")[0].strip()
    hit = next((k for k in data if k.lower() == area.lower()), None)
    if not hit:
        raise ToolError(f"no nearby-places data for area '{area}' (known: {', '.join(data) or 'none'})")
    rows = [{**r, "walk_minutes": r["walk_minutes"] if r["walk_minutes"] is not None else "n/a"} for r in data[hit]]
    return {"source": "nearby fixture (approximate walking times)", "retrieved_at": now_iso(), "fixture": True,
            "area": hit, "results": rows}


def _web_fallback(args, faults):
    """Demo engine only: simulated web results (the live engines use real web search instead)."""
    if "web" in faults.get("down", []):
        raise ToolError("web search unavailable (network fault injected)")
    kind = args.get("kind")
    data = _load("web_fallback.json")
    if kind == "flights":
        route = f"{city_code(args.get('origin'))}-{city_code(args.get('destination'))}"
        adults = int(args.get("adults") or 1)
        rows = [{**r, "outbound": f"{args.get('depart_date')} {r['flight_out']}", "return": f"{args.get('return_date')} {r['flight_back']}",
                 "depart_date": args.get("depart_date"), "return_date": args.get("return_date"), "travelers": adults,
                 "total_all_travelers": r["price_per_person"] * adults, "currency": "ILS",
                 "baggage": r["baggage"] or "not stated"} for r in data["flights"].get(route, [])]
    elif kind == "hotels":
        ci, co = args.get("check_in"), args.get("check_out")
        nights = (date.fromisoformat(co) - date.fromisoformat(ci)).days
        rooms = max(1, math.ceil(int(args.get("guests") or 1) / 2))
        rows = [{**r, "check_in": ci, "check_out": co, "nights": nights, "rooms": rooms, "currency": "ILS",
                 "total_price": r["nightly_per_room"] * nights * rooms,
                 "rating": r["rating"] if r["rating"] is not None else "not stated",
                 "cancellation": r["cancellation"] or "not stated"} for r in data["hotels"].get(city_code(args.get("city")), [])]
    else:
        raise ToolError("kind must be flights or hotels")
    return {"source": "web (simulated)", "retrieved_at": now_iso(), "fixture": True, "results": rows}


_WEB_SCHEMA = {"type": "object", "properties": {
    "kind": {"type": "string", "enum": ["flights", "hotels"]}, "origin": {"type": "string"}, "destination": {"type": "string"},
    "depart_date": {"type": "string"}, "return_date": {"type": "string"}, "adults": {"type": "integer"},
    "city": {"type": "string"}, "check_in": {"type": "string"}, "check_out": {"type": "string"}, "guests": {"type": "integer"}},
    "required": ["kind"]}


# ---------------------------------------------------------------- registry
_FLIGHT_SCHEMA = {
    "type": "object",
    "properties": {
        "origin": {"type": "string", "description": "IATA code or city, e.g. TLV"},
        "destination": {"type": "string", "description": "IATA code or city, e.g. ATH"},
        "depart_date": {"type": "string", "description": "YYYY-MM-DD"},
        "return_date": {"type": "string", "description": "YYYY-MM-DD"},
        "adults": {"type": "integer"},
    },
    "required": ["origin", "destination", "depart_date", "return_date", "adults"],
}
_HOTEL_SCHEMA = {
    "type": "object",
    "properties": {
        "city": {"type": "string", "description": "IATA city code or name, e.g. ATH"},
        "check_in": {"type": "string", "description": "YYYY-MM-DD"},
        "check_out": {"type": "string", "description": "YYYY-MM-DD"},
        "guests": {"type": "integer"},
    },
    "required": ["city", "check_in", "check_out", "guests"],
}
_ACT_SCHEMA = {
    "type": "object",
    "properties": {
        "city": {"type": "string"},
        "source": {"type": "string", "enum": ["tourism-board", "guide-site", "ticket-market", "events-calendar", "maps-reviews"]},
    },
    "required": ["city", "source"],
}

TOOLS = {
    "expedia_search_flights": {
        "description": "Expedia connector (read-only): search round-trip flights. Returns offers with total price for all travelers. Search only - cannot book.",
        "schema": _FLIGHT_SCHEMA, "fn": lambda a, f: _search_flights("expedia", a, f)},
    "edreams_search_flights": {
        "description": "eDreams connector (read-only): search round-trip flights. Returns offers with total price for all travelers. Search only - cannot book.",
        "schema": _FLIGHT_SCHEMA, "fn": lambda a, f: _search_flights("edreams", a, f)},
    "expedia_search_hotels": {
        "description": "Expedia connector (read-only): search hotels for a stay. total_price is for the whole stay and all rooms.",
        "schema": _HOTEL_SCHEMA, "fn": lambda a, f: _search_hotels("expedia", a, f)},
    "edreams_search_hotels": {
        "description": "eDreams connector (read-only): search hotels for a stay. total_price is for the whole stay and all rooms.",
        "schema": _HOTEL_SCHEMA, "fn": lambda a, f: _search_hotels("edreams", a, f)},
    "search_activities": {
        "description": "Read one approved activity source for a city (read-only web source). Prices are per person.",
        "schema": _ACT_SCHEMA, "fn": lambda a, f: _search_activities(a, f)},
    "search_nearby": {
        "description": "Places near a neighbourhood (transit, food, groceries, pharmacy, work spots, sights) with approximate walking minutes.",
        "schema": {"type": "object", "properties": {"city": {"type": "string"}, "area": {"type": "string", "description": "neighbourhood, e.g. Plaka"}},
                   "required": ["city", "area"]},
        "fn": lambda a, f: _search_nearby(a, f)},
    "web_search": {
        "description": "Tier-2 fallback (simulated in Demo): search approved travel sites when all connectors failed.",
        "schema": _WEB_SCHEMA, "fn": lambda a, f: _web_fallback(a, f)},
}
WEB_TOOL_NAMES = {"web_search", "web_fetch", "WebSearch", "WebFetch"}

AGENT_TOOLS = {
    "flight-searcher": ["expedia_search_flights", "edreams_search_flights", "web_search"],
    "hotel-searcher": ["expedia_search_hotels", "edreams_search_hotels", "web_search"],
    "activity-planner": ["search_activities"],
    "area-guide": ["search_nearby", "web_search"],
    "trip-solo": [n for n in TOOLS if n != "search_nearby"],
}


def call_tool(name, args, faults):
    """Returns (ok, payload). Never raises."""
    if name not in TOOLS:
        return False, {"error": f"unknown tool {name}"}
    try:
        return True, TOOLS[name]["fn"](args or {}, faults or {})
    except ToolError as e:
        return False, {"error": str(e)}
    except Exception as e:  # bad arguments etc.
        return False, {"error": f"{type(e).__name__}: {e}"}


def client_tools(agent):
    """Tools served by this app (connectors, activity sources). Web fallback is NOT here: live engines use real web tools."""
    return [n for n in AGENT_TOOLS[agent] if n != "web_search"]


def anthropic_tool_defs(agent):
    return [{"name": n, "description": TOOLS[n]["description"], "input_schema": TOOLS[n]["schema"]}
            for n in client_tools(agent)]


def anthropic_web_tools(agent, searches=2, fetches=2, model="", mode="lean", city=None):
    """Real server-side web tools, restricted to the approved domains. V2: the budget is the remaining web budget
    (lean: shared by the run; wide: the agent's own, capped by the run ceiling); Haiku uses the basic tool versions."""
    kind = (WIDE_KIND if mode == "wide" else WEB_KIND).get(agent)
    doms = web_sources(kind, mode, city) if kind else sorted(set(web_sources("flights", mode) + web_sources("hotels", mode)))
    basic = "haiku" in model
    out = []
    if searches > 0:
        out.append({"type": "web_search_20250305" if basic else "web_search_20260209", "name": "web_search",
                    "max_uses": searches, "allowed_domains": doms})
    if fetches > 0:
        out.append({"type": "web_fetch_20250910" if basic else "web_fetch_20260209", "name": "web_fetch",
                    "max_uses": fetches, "allowed_domains": doms, "max_content_tokens": FETCH_TOKENS})
    return out
