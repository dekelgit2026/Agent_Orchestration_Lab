"""One-time builder for a REAL product catalog snapshot (fixtures/catalog_real.json). Cheap 3-step design:

 1. FIND   (model, web_search only on zap.co.il): links to Zap model pages for the category.         ~$0.05-0.10
 2. READ   (plain Python, no model): robots.txt check, fetch each page once, take the page's own share
           image (og:image, verified to load), title, schema.org data and a trimmed text excerpt.    free
 3. EXTRACT (model, no tools): brand, model code, specs, lowest price, stores, rating - ONLY from the
           excerpts. Never guessed.                                                                    ~$0.03-0.08
Nothing is bought; Zap's search page (disallowed by robots.txt) is never used. Prices are a dated SNAPSHOT.

Usage:  python tools/build_catalog.py laptop dishwasher refrigerator      (needs ANTHROPIC_API_KEY in .env)
        python tools/build_catalog.py --wide laptop    V2: laptops across all price bands. MEASURED 2 Dec 2026: ~$1.00, only 5 new
                                                       models (Zap search rarely returns model pages) - do not repeat as is
"""
import json
import os
import pathlib
import re
import sys
import time
import urllib.parse
import urllib.request
import urllib.robotparser
from datetime import datetime, timezone

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "fixtures" / "catalog_real.json"
UA = "ShopIQ-class-demo-catalog/0.1 (one-time educational snapshot; contact: course instructor)"
MODEL = "claude-sonnet-5-5"
PRICE = (2.0, 10.0)
SPECS = {
    "laptop": "cpu, gpu, ram_gb, storage_gb, screen_in, refresh_hz, weight_kg, battery_h, os",
    "dishwasher": "width_cm, place_settings, noise_db, energy_class, built_in (true/false)",
    "refrigerator": "capacity_l, width_cm, height_cm, energy_class, no_frost (true/false), freezer (top|bottom|side)",
}
NEEDS = {   # two targeted searches per category -> more distinct models for the same small budget
    "laptop": ["6 everyday/office laptops, 14-16 inch, 16GB RAM, brands Lenovo, HP, Dell, Asus, Acer",
               "6 gaming laptops with NVIDIA GeForce RTX 4050/4060/4070 or RTX 50-series GPU (Lenovo LOQ/Legion, Asus TUF/ROG, MSI, Acer Nitro, HP Victus)"],
    "dishwasher": ["6 freestanding 60cm dishwashers from Bosch, Samsung, Electrolux, Beko, Siemens",
                   "4 dishwashers from Miele, LG, Haier, AEG, including one slim 45cm model"],
    "refrigerator": ["6 two-door top or bottom freezer refrigerators from Samsung, LG, Bosch, Haier, Sharp",
                     "4 side-by-side or French-door refrigerators from Samsung, LG, Hisense, Whirlpool"],
}
# V2: the first snapshot was 7 laptops, mostly gaming - useless for a 1,800-4,000 ILS office/student laptop.
# --wide covers every price band so the free feasibility gate and the scout see the real market.
NEEDS_WIDE = {
    "laptop": ["6 budget laptops around 1,500-2,500 ILS (Lenovo IdeaPad / V-series, HP 15 / 250, Asus Vivobook Go, Acer Aspire, Dell Vostro)",
               "6 mid-range everyday laptops around 2,500-4,000 ILS with 16GB RAM (Lenovo IdeaPad Slim, HP Pavilion, Asus Vivobook, Acer Swift Go, Dell Inspiron)",
               "6 light thin-and-light 13-14 inch laptops under 1.4 kg (Asus Zenbook, Lenovo Yoga Slim, HP OmniBook / Envy, Acer Swift, Dell XPS)",
               "6 Apple MacBook Air and MacBook Pro models currently sold",
               "6 business laptops (Lenovo ThinkPad E/T, HP ProBook / EliteBook, Dell Latitude)",
               "6 2-in-1 convertible or student laptops (Lenovo Yoga / IdeaPad Flex, HP Envy x360, Asus Vivobook Flip)",
               "6 entry gaming laptops around 3,500-5,000 ILS (Lenovo LOQ, Acer Nitro, HP Victus, Asus TUF)"],
}
HEB = {"laptop": "מחשב נייד", "dishwasher": "מדיח כלים", "refrigerator": "מקרר"}
MAX_SEARCHES = 6
cost = {"in": 0, "out": 0, "searches": 0}


def env_key():
    f = ROOT / ".env"
    if f.exists():
        for line in f.read_text(encoding="utf-8-sig").splitlines():
            if line.startswith("ANTHROPIC_API_KEY=") and line.split("=", 1)[1].strip():
                os.environ["ANTHROPIC_API_KEY"] = line.split("=", 1)[1].strip().strip('"')
    os.environ.pop("ANTHROPIC_BASE_URL", None)


def call(messages, tools=None, max_tokens=8000):
    import anthropic
    client = anthropic.Anthropic()
    text = ""
    for _ in range(6):
        kw = dict(model=MODEL, max_tokens=max_tokens, messages=messages, output_config={"effort": "low"})
        if tools:
            kw["tools"] = tools
        r = client.messages.create(**kw)
        cost["in"] += r.usage.input_tokens + (getattr(r.usage, "cache_read_input_tokens", 0) or 0)
        cost["out"] += r.usage.output_tokens
        cost["searches"] += sum(1 for b in r.content if b.type == "server_tool_use")
        t = [b.text for b in r.content if b.type == "text"]
        if t:
            text = "\n".join(t)
        if r.stop_reason == "pause_turn":
            messages = messages + [{"role": "assistant", "content": r.content}]
            continue
        break
    m = re.findall(r"```(?:json)?\s*([\[{].*?[\]}])\s*```", text, flags=re.S)
    return json.loads(m[-1]) if m else None


def find_pages(category, need):
    q = (f"Find Zap model pages (https://www.zap.co.il/model.aspx?modelid=NUMBER) or, if search only shows them, Zap category "
         f"listing pages (https://www.zap.co.il/models.aspx?sog=...) for {need} "
         f"currently listed on zap.co.il. Search in Hebrew and English (e.g. '{HEB[category]}' + brand). Use only web_search, "
         f"do not open pages. Return ONE ```json list of objects {{\"url\":..., \"title\":...}} with only zap.co.il model.aspx / models.aspx URLs "
         f"you saw in results, different models, no duplicates.")
    res = call([{"role": "user", "content": q}],
               tools=[{"type": "web_search_20260209", "name": "web_search", "max_uses": MAX_SEARCHES, "allowed_domains": ["zap.co.il"]}])
    if isinstance(res, dict):                      # tolerate {"results":[...]} or {"pages":[...]}
        res = next((v for v in res.values() if isinstance(v, list)), [])
    out, seen, listings = [], set(), []
    for x in res or []:
        if isinstance(x, str):
            x = {"url": x}
        u = str(x.get("url", "")).replace("&amp;", "&")
        mid = re.search(r"model\.aspx\?modelid=(\d+)", u)
        if mid and mid.group(1) not in seen:
            seen.add(mid.group(1))
            out.append(f"https://www.zap.co.il/model.aspx?modelid={mid.group(1)}")
        elif "models.aspx" in u:
            listings.append(u)
    for u in listings[:4]:                         # free step: harvest model links from allowed listing pages
        if len(out) >= 7 or not allowed(u):
            continue
        try:
            _, raw = get(u)
        except Exception:
            continue
        for mid in list(dict.fromkeys(re.findall(r"model\.aspx\?modelid=(\d+)", raw.decode("utf-8", "replace"))))[:2]:
            if mid not in seen:
                seen.add(mid)
                out.append(f"https://www.zap.co.il/model.aspx?modelid={mid}")
        time.sleep(1)
    return out


_robots = {}


def allowed(url):
    p = urllib.parse.urlparse(url)
    base = f"{p.scheme}://{p.netloc}"
    if base not in _robots:
        rp = urllib.robotparser.RobotFileParser(base + "/robots.txt")
        try:
            rp.read()
        except Exception:
            rp = None
        _robots[base] = rp
    return True if _robots[base] is None else _robots[base].can_fetch(UA, url)


def get(url, limit=3_000_000):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "he,en;q=0.8"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.headers.get("Content-Type", ""), r.read(limit)


def meta(html, prop):
    for tag in re.findall(r"<meta[^>]+>", html, re.I):
        if re.search(rf'(?:property|name)=["\']{prop}["\']', tag, re.I):
            m = re.search(r'content=["\']([^"\']+)', tag)
            if m:
                return m.group(1).replace("&amp;", "&")
    return None


def read_page(url):
    if not allowed(url):
        return {"url": url, "error": "robots.txt disallows"}
    try:
        _, raw = get(url)
    except Exception as e:
        return {"url": url, "error": f"{type(e).__name__}"}
    html = raw.decode("utf-8", "replace")
    img = meta(html, "og:image") or meta(html, "twitter:image")
    img_ok = None
    if img:
        img = urllib.parse.urljoin(url, img)
        try:
            ct, data = get(img)
            img_ok = img if img.startswith("https://") and ct.startswith("image/") and len(data) > 4000 else None
        except Exception:
            img_ok = None
    ld = []
    for blk in re.findall(r'<script[^>]+application/ld\+json[^>]*>(.*?)</script>', html, re.S):
        try:
            ld.append(json.loads(blk))
        except Exception:
            pass
    text = re.sub(r"<script.*?</script>|<style.*?</style>|<noscript.*?</noscript>", " ", html, flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text)
    # keep the parts that carry the facts: start (title/price), around the first prices, around the spec table
    parts = [text[:900]]
    for key in ("₪", "מפרט", "חוות דעת", "דירוג"):
        i = text.find(key, 900)
        if i > 0:
            parts.append(text[max(0, i - 250): i + 1100])
    excerpt = " ... ".join(parts)[:3800]
    time.sleep(1)                                   # polite: one page per second
    return {"url": url, "title": meta(html, "og:title"), "image_url": img_ok, "ld": json.dumps(ld, ensure_ascii=False)[:1500],
            "excerpt": excerpt}


def extract(category, pages, chunk=12):
    """Extract in chunks (one model call per ~12 pages) so a wide build stays within one response."""
    rows = []
    good = [i for i, p in enumerate(pages) if not p.get("error")]
    for k in range(0, len(good), chunk):
        rows += _extract(category, pages, good[k:k + chunk]) or []
    return rows


def _extract(category, pages, idx):
    payload = [{"i": i, "url": pages[i]["url"], "title": pages[i].get("title"), "schema_org": pages[i].get("ld"),
                "text": pages[i].get("excerpt")} for i in idx]
    q = (f"Below are excerpts of Zap model pages (Hebrew) for category '{category}'. For EACH item return ONLY facts present in its "
         f"text/schema_org: brand, model (marketing name in English if shown, else as shown), model_code, specs with keys "
         f"[{SPECS[category]}] (numbers as numbers; omit unknown keys), zap_min_price_ils (lowest price shown), zap_stores "
         f"(number of stores/offers shown), zap_rating (stars) and zap_reviews (count) - null when not shown. Skip items that are not a "
         f"single {category} model (accessories, listings). Return ONE ```json list of objects with key \"i\" plus those fields.\n\n"
         + json.dumps(payload, ensure_ascii=False))
    return call([{"role": "user", "content": q}], max_tokens=12000) or []


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:48]


def main(categories, wide=False):
    global MAX_SEARCHES
    env_key()
    if wide:
        MAX_SEARCHES = 3                       # many targeted queries, few searches each: ~$0.03 per query
    out = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {"models": []}
    for cat in categories:
        print(f"== {cat}")
        needs = NEEDS_WIDE.get(cat, NEEDS[cat]) if wide else NEEDS[cat]
        urls = list(dict.fromkeys(u for need in needs for u in find_pages(cat, need)))
        known = {m.get("zap_url") for m in out["models"]}
        urls = [u for u in urls if u not in known]          # never pay to re-read a page already in the snapshot
        print(f"  step 1: {len(urls)} Zap model pages found")
        pages = [read_page(u) for u in urls]
        print(f"  step 2: read {sum(1 for p in pages if not p.get('error'))}/{len(pages)} pages, "
              f"{sum(1 for p in pages if p.get('image_url'))} verified photos"
              + "".join(f"\n    skipped {p['url']}: {p['error']}" for p in pages if p.get("error")))
        rows = extract(cat, pages)
        if not rows:
            print("  nothing new extracted - keeping the existing models for this category")
            continue
        new_ids = set()
        for r in rows:
            p = pages[r["i"]] if isinstance(r.get("i"), int) and r["i"] < len(pages) else None
            if not p or not r.get("brand") or not isinstance(r.get("zap_min_price_ils"), (int, float)):
                continue                      # keep only models currently listed with a price
            m = {k: r.get(k) for k in ("brand", "model", "model_code", "specs", "zap_min_price_ils", "zap_stores", "zap_rating", "zap_reviews")}
            m.update(category=cat, zap_url=p["url"], maker_url="", image_url=p.get("image_url"),
                     image_source="zap.co.il" if p.get("image_url") else None, image_page=p["url"],
                     model_id="r-" + slug(f"{r.get('brand', '')}-{r.get('model_code') or r.get('model', '')}"),
                     retrieved_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
            out["models"] = [x for x in out["models"] if x.get("model_id") != m["model_id"]] + [m]   # merge, never wipe
            new_ids.add(m["model_id"])
            print(f"  {m['model_id']:42s} {str(m.get('model'))[:34]:34s} price={m.get('zap_min_price_ils')} stores={m.get('zap_stores')} "
                  f"rating={m.get('zap_rating')} photo={'yes' if m.get('image_url') else 'NO'}")
    out["_note"] = ("REAL catalog SNAPSHOT built by tools/build_catalog.py from public Zap model pages (robots.txt respected). "
                    "Prices/ratings as seen on the build date, not live offers. Photos are the pages' own share images, hotlinked, not stored.")
    out["built_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    OUT.write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    usd = cost["in"] / 1e6 * PRICE[0] + cost["out"] / 1e6 * PRICE[1] + cost["searches"] * 0.01
    print(f"wrote {OUT.relative_to(ROOT)}: {len(out['models'])} models | tokens {cost['in']} in / {cost['out']} out, "
          f"{cost['searches']} searches, ~${usd:.2f}")


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    main(args or ["laptop", "dishwasher", "refrigerator"], wide="--wide" in sys.argv)
