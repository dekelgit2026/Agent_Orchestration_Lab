"""Price sources for real products, read by CODE (no model, no web search, $0). The shopper chooses which ones a
search may use (Mission > Sources); code enforces the choice.

  zap         Zap model page - offers from 10-25 Israeli stores (app/live_prices.py)
  ivory       ivory.co.il: its search page -> product page; exact match on the product's sku (maker part number)
  bug         bug.co.il: its published sitemap (model code in the address) -> product page
  lastprice   lastprice.co.il: its search page -> product page; model code in the address
  wallashops  wallashops.co.il: its OFFICIAL MCP server for AI shopping agents (searchProducts); model code in the name

Not used: KSP, Payngo, Shekem Electric refuse automated visitors (HTTP 403) - their prices reach us only as Zap sellers.
AliExpress / Amazon / eBay: their terms forbid scraping; only through their official APIs (not built yet).

Rules: robots.txt is fetched WITH OUR OWN user agent and read with wildcard support (Python's robotparser fetches it
with its default agent, which several stores refuse, and then treats the whole site as blocked); one request per second
per site; a product counts only on an EXACT model-code match - a similar model is never taken as the same one.
The terms of each site for automated reading were not verified by the builder: check them before wider use.
"""
import json
import re
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone

UA = "ShopIQ-class-demo/0.2 (educational price check, a few pages per search)"
SOURCES = {
    "zap": {"label": "Zap (price comparison)", "domain": "zap.co.il", "note": "10-25 Israeli stores per model, incl. KSP, Payngo, Shekem"},
    "ivory": {"label": "Ivory", "domain": "ivory.co.il", "note": "computers & electronics"},
    "bug": {"label": "Bug", "domain": "bug.co.il", "note": "computers, electronics & appliances"},
    "lastprice": {"label": "Lastprice", "domain": "lastprice.co.il", "note": "appliances & electronics"},
    "wallashops": {"label": "Wallashops", "domain": "wallashops.co.il", "note": "official AI-agent access (MCP)"},
}
NOT_READ = {"ksp.co.il": "refuses automated visitors (403) - prices via Zap only",
            "payngo.co.il": "refuses automated visitors (403) - prices via Zap only",
            "shekem-electric.co.il": "refuses automated visitors (403) - prices via Zap only"}
# Defaults per product type: everything Israeli is on; the shopper switches off what does not fit (e.g. Ivory for a fridge).
DEFAULTS = {"laptop": list(SOURCES), "dishwasher": list(SOURCES), "refrigerator": list(SOURCES)}
DOMAIN_TO_SOURCE = {v["domain"]: k for k, v in SOURCES.items()}
WALLA_MCP = "https://wallashops.bazak.ai/mcp"
WALLA_CATEGORY = {"laptop": "מחשבים ניידים", "dishwasher": "מדיחי כלים", "refrigerator": "מקררים"}
PRODUCT_NAME = {"laptop": "מחשב נייד", "dishwasher": "מדיח", "refrigerator": "מקרר"}    # a product's name starts with its type
OFFICE_FRIDGE = ("משרדי", "מיני בר", "מיני-בר", "מקרר יין", "יין")

_locks, _last, _robots, _guard = {}, {}, {}, threading.Lock()
_bug_map = {"at": 0, "urls": []}


def info():
    """For the Mission form: choosable sources, category defaults, and stores we never read (and why)."""
    return {"sources": [{"id": k, **v} for k, v in SOURCES.items()], "defaults": DEFAULTS, "not_read": NOT_READ}


def chosen(req):
    """The sources this search may use: the shopper's choice, else the category default. Unknown names are dropped."""
    got = req.get("sources")
    if isinstance(got, list):
        return [s for s in got if s in SOURCES]
    return DEFAULTS.get((req.get("need") or {}).get("category"), list(SOURCES))


def source_of(site):
    site = str(site or "").lower()
    return next((k for d, k in DOMAIN_TO_SOURCE.items() if d in site), None)


def norm(s):
    return re.sub(r"[^a-z0-9]", "", str(s or "").lower())


def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ------------------------------------------------------------------ robots.txt (own fetch, wildcard rules)
def _rules(host):
    with _guard:
        if host in _robots:
            return _robots[host]
    try:
        req = urllib.request.Request(f"https://{host}/robots.txt", headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=10) as r:
            text = r.read(500_000).decode("utf-8", "replace")
        groups, cur, star = [], None, []
        for line in text.splitlines():
            line = line.split("#", 1)[0].strip()
            if ":" not in line:
                continue
            k, v = (x.strip() for x in line.split(":", 1))
            k = k.lower()
            if k == "user-agent":
                if cur is None or cur["rules"]:
                    cur = {"agents": [], "rules": []}
                    groups.append(cur)
                cur["agents"].append(v.lower())
            elif k in ("allow", "disallow") and cur is not None:
                cur["rules"].append((k == "allow", v))
        for g in groups:
            if "*" in g["agents"]:
                star += g["rules"]
        rules = star
    except urllib.error.HTTPError as e:
        rules = None if e.code in (401, 403) else []          # refused -> do not read the site; missing (404) -> no rules
    except Exception:
        rules = None                                           # unreadable -> do not read the site
    with _guard:
        _robots[host] = rules
    return rules


def _match(pattern, path):
    if not pattern:
        return -1
    rx = re.escape(pattern).replace(r"\*", ".*")
    rx = rx[:-2] + "$" if rx.endswith(r"\$") else rx
    return len(pattern) if re.match(rx, path) else -1


def allowed(url):
    """Longest matching rule wins; Allow wins a tie (Google's reading of robots.txt)."""
    p = urllib.parse.urlparse(url)
    if p.scheme != "https":
        return False
    rules = _rules(p.netloc)
    if rules is None:
        return False
    path = (p.path or "/") + (("?" + p.query) if p.query else "")
    best, verdict = -1, True
    for allow, pat in rules:
        n = _match(pat, path)
        if n > best or (n == best and allow):
            best, verdict = n, allow
    return verdict


def get(url, limit=4_000_000, timeout=12):
    """One polite request: robots.txt first, then at most one request per second per site."""
    url = urllib.parse.quote(url, safe=":/?=&%#+,")
    if not allowed(url):
        raise PermissionError("robots.txt does not allow " + url[:80])
    host = urllib.parse.urlparse(url).netloc
    with _guard:
        lock = _locks.setdefault(host, threading.Lock())
    with lock:
        wait = 1.0 - (time.time() - _last.get(host, 0))
        if wait > 0:
            time.sleep(wait)
        _last[host] = time.time()
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "he,en;q=0.8"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.geturl(), r.read(limit).decode("utf-8", "replace")


# ------------------------------------------------------------------ shared page reading
def product_block(page):
    for blk in re.findall(r'<script[^>]+application/ld(?:\+|&#x2B;|&#43;|%2B)json[^>]*>(.*?)</script>', page, re.S | re.I):
        try:
            d = json.loads(blk)
        except ValueError:
            continue
        for item in d if isinstance(d, list) else d.get("@graph", [d]) if isinstance(d, dict) else []:
            if isinstance(item, dict) and item.get("@type") == "Product":
                return item
    return None


def _num(v):
    try:
        x = float(str(v).replace(",", ""))
        return x if x == x and x > 0 else None
    except (TypeError, ValueError):
        return None


def offer_from(source, prod, url):
    """A schema.org Product block -> one offer row, or None when there is no ILS price."""
    off = prod.get("offers")
    off = off[0] if isinstance(off, list) and off else off
    if not isinstance(off, dict):
        return None
    price = _num(off.get("price") or off.get("lowPrice"))
    if price is None or str(off.get("priceCurrency") or "ILS").upper() != "ILS":
        return None
    avail = str(off.get("availability") or "")
    days = None
    tt = ((prod.get("deliveryTime") or {}).get("transitTime") or {})
    if tt.get("maxValue") is not None:
        days = f"{tt.get('minValue', 0)}-{tt['maxValue']}"
    return {"site": SOURCES[source]["domain"], "seller": SOURCES[source]["label"], "price": price, "shipping": None,
            "in_stock": not any(w in avail for w in ("OutOfStock", "Discontinued", "SoldOut")), "availability": avail.rsplit("/", 1)[-1] or "unknown",
            "delivery_days": days, "url": off.get("url") or url, "retrieved_at": now_iso(), "origin": "store_live"}


# ------------------------------------------------------------------ one finder per store
def ivory(code, category):
    _, page = get("https://www.ivory.co.il/catalog.php?act=cat&q=" + urllib.parse.quote(code))
    for pid in list(dict.fromkeys(re.findall(r"catalog\.php\?id=(\d+)", page)))[:3]:
        url = f"https://www.ivory.co.il/catalog.php?id={pid}"
        prod = product_block(get(url)[1])
        if prod and (norm(code) == norm(prod.get("sku")) or norm(code) in norm(prod.get("name"))):
            return offer_from("ivory", prod, url)
    return None


def _bug_urls():
    with _guard:
        fresh = time.time() - _bug_map["at"] < 24 * 3600 and _bug_map["urls"]
    if not fresh:
        _, xml = get("https://www.bug.co.il/sitemap.xml", limit=40_000_000, timeout=30)
        urls = re.findall(r"<loc>\s*([^<\s]+)", xml)
        with _guard:
            _bug_map.update(at=time.time(), urls=[(norm(urllib.parse.unquote(u)), u) for u in urls])
    return _bug_map["urls"]


def bug(code, category):
    key = norm(code)
    url = next((u for n, u in _bug_urls() if key and key in n), None)
    if not url:
        return None
    prod = product_block(get(urllib.parse.unquote(url))[1])
    return offer_from("bug", prod, url) if prod else None


def lastprice(code, category):
    _, page = get("https://www.lastprice.co.il/category.asp?q=" + urllib.parse.quote(code))
    key = norm(code)
    for href in dict.fromkeys(re.findall(r'href="(https://www\.lastprice\.co\.il/p/[^"]+)"', page)):
        if key in norm(urllib.parse.unquote(href)):
            prod = product_block(get(urllib.parse.unquote(href))[1])
            return offer_from("lastprice", prod, href) if prod else None
    return None


def _mcp(body):
    req = urllib.request.Request(WALLA_MCP, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", "Accept": "application/json, text/event-stream", "User-Agent": UA})
    with urllib.request.urlopen(req, timeout=25) as r:
        text = r.read(2_000_000).decode("utf-8", "replace")
    text = text.split("data:", 1)[-1] if "data:" in text else text
    return json.loads(text.strip().splitlines()[0]) if text.strip() else {}


def wallashops(code, category):
    cat = WALLA_CATEGORY.get(category)
    if not cat:
        return None
    _mcp({"jsonrpc": "2.0", "id": 1, "method": "initialize",
          "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "shopiq-class-demo", "version": "0.2"}}})
    res = (_mcp({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                 "params": {"name": "searchProducts", "arguments": {"category": cat, "query": code}}}).get("result") or {})
    if res.get("isError"):
        raise RuntimeError("Wallashops MCP refused the search")
    data = res.get("structuredContent")
    if not data:
        txt = next((c.get("text") for c in res.get("content") or [] if c.get("type") == "text"), "{}")
        data = json.loads(txt)
    for p in data.get("products") or []:
        if norm(code) in norm(p.get("name")) and _num(p.get("price")):
            return {"site": "wallashops.co.il", "seller": "Wallashops", "price": _num(p["price"]), "shipping": None,
                    "in_stock": True, "availability": "listed", "delivery_days": None, "url": p.get("productUrl"),
                    "warranty": p.get("warranty") or "not stated", "retrieved_at": now_iso(), "origin": "store_live"}
    return None


FINDERS = {"ivory": ivory, "bug": bug, "lastprice": lastprice, "wallashops": wallashops}


def look_up(source, code, category):
    """{"status": found|not_found|failed|blocked, "offer": row|None, "detail": str}. Never raises."""
    if not code or len(norm(code)) < 5:
        return {"status": "not_found", "offer": None, "detail": "no usable model code"}
    try:
        off = FINDERS[source](code, category)
    except PermissionError as e:
        return {"status": "blocked", "offer": None, "detail": str(e)[:120]}
    except Exception as e:
        return {"status": "failed", "offer": None, "detail": f"not read ({type(e).__name__})"}
    if not off:
        return {"status": "not_found", "offer": None, "detail": f"{SOURCES[source]['label']} does not list {code}"}
    return {"status": "found", "offer": off, "detail": f"{SOURCES[source]['label']}: {off['price']:,.0f} ILS, "
            + ("in stock" if off["in_stock"] else "OUT OF STOCK")}



# ------------------------------------------------------------------ store discovery: which catalog models a store sells
_sitemaps, _carry = {}, {}
SITEMAPS = {"bug": "https://www.bug.co.il/sitemap.xml", "lastprice": "https://www.lastprice.co.il/sitemapxml.asp"}


def _catalog_codes(category):
    import db
    c = db.conn()
    rows = c.execute("SELECT id, aliases FROM models WHERE origin = 'catalog' AND category = ?", (category,)).fetchall()
    c.close()
    out = {}
    for mid, aliases in rows:
        try:
            code = (json.loads(aliases or "[]") or [""])[0]
        except ValueError:
            code = ""
        if len(norm(code)) >= 6:
            out[norm(code)] = mid
    return out


def _sitemap_text(source):
    """All product addresses of a store, normalised and joined (one file a day)."""
    with _guard:
        got = _sitemaps.get(source)
    if got and time.time() - got[0] < 24 * 3600:
        return got[1]
    if source == "bug":
        urls = [u for _, u in _bug_urls()]
    else:
        _, xml = get(SITEMAPS[source], limit=40_000_000, timeout=40)
        urls = re.findall(r"<loc>\s*([^<\s]+)", xml)
    text = "\n".join(norm(urllib.parse.unquote(u)) for u in urls)
    with _guard:
        _sitemaps[source] = (time.time(), text)
    return text


def _walla_list(category, budget, pages=3):
    cat = WALLA_CATEGORY.get(category)
    if not cat:
        return []
    _mcp({"jsonrpc": "2.0", "id": 1, "method": "initialize",
          "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "shopiq-class-demo", "version": "0.2"}}})
    found = []
    for n in range(pages):
        args = {"category": cat, "offset": 12 * n, **({"priceMax": int(budget)} if budget else {})}
        res = (_mcp({"jsonrpc": "2.0", "id": 2 + n, "method": "tools/call",
                     "params": {"name": "searchProducts", "arguments": args}}).get("result") or {})
        if res.get("isError"):
            raise RuntimeError("Wallashops MCP refused the list")
        data = res.get("structuredContent") or json.loads(next((c.get("text") for c in res.get("content") or [] if c.get("type") == "text"), "{}"))
        found += data.get("products") or []
        if not data.get("hasMore"):
            break
    return found


def carried(source, category, budget):
    """Which CATALOG models this store sells (exact model code in its own product list), plus - for Wallashops - its
    in-budget products that are not in our catalog ("extras": shown to the shopper, never recommended, because their
    specs cannot be checked against the must-haves). Kept 6 hours. Never raises.
    -> {"status", "models": {model_id: offer row or None}, "extras": [...], "detail"}"""
    key = (source, category, int(budget or 0) // 250)
    with _guard:
        hit = _carry.get(key)
    if hit and time.time() - hit[0] < 6 * 3600:
        return hit[1]
    codes = _catalog_codes(category)
    try:
        if source in SITEMAPS:
            text = _sitemap_text(source)
            models = {mid: None for code, mid in codes.items() if code in text}
            out = {"status": "ok", "models": models, "extras": [],
                   "detail": f"{SOURCES[source]['label']} sells {len(models)} of our {len(codes)} {category} models"}
        elif source == "wallashops":
            models, extras = {}, []
            for p in _walla_list(category, budget):
                name, price = str(p.get("name") or ""), _num(p.get("price"))
                if not price:
                    continue
                mid = next((m for code, m in codes.items() if code in norm(name)), None)
                row = {"site": "wallashops.co.il", "seller": "Wallashops", "price": price, "shipping": None, "in_stock": True,
                       "availability": "listed", "delivery_days": None, "url": p.get("productUrl"),
                       "warranty": p.get("warranty") or "not stated", "retrieved_at": now_iso(), "origin": "store_live"}
                if mid:
                    if mid not in models or price < models[mid]["price"]:
                        models[mid] = row
                elif name.startswith(PRODUCT_NAME.get(category, "")) and price >= 0.2 * float(budget or 0) \
                        and not (category == "refrigerator" and any(w in name for w in OFFICE_FRIDGE)):
                    extras.append({"store": "Wallashops", "name": name[:140], "price": price, "url": p.get("productUrl"),
                                   "warranty": p.get("warranty") or "", "summary": str(p.get("description") or "")[:160]})
            out = {"status": "ok", "models": models, "extras": sorted(extras, key=lambda x: x["price"]),
                   "detail": f"Wallashops lists {len(models) + len(extras)} in-budget products; {len(models)} are in our catalog"}
        else:
            out = {"status": "skipped", "models": {}, "extras": [],
                   "detail": f"{SOURCES[source]['label']}: no product list we may read - exact model lookups only"}
    except PermissionError:
        return {"status": "blocked", "models": {}, "extras": [],
                "detail": f"{SOURCES[source]['label']} refuses automated reading right now"}          # not kept: retry next search
    except Exception as e:
        return {"status": "failed", "models": {}, "extras": [], "detail": f"{SOURCES[source]['label']} list not read ({type(e).__name__})"}
    with _guard:
        _carry[key] = (time.time(), out)
    return out
