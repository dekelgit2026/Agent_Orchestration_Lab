"""Wide REAL catalog from Zap, by CODE only (no model, no web search, $0). Replaces the paid builder for breadth.

 1. LIST  Zap's category pages (models.aspx?sog=..., allowed by robots.txt; Zap's search page is not) in Zap's own
          order (popular first): model ids.
 2. READ  each model's spec page (compmodels.aspx?modelid=N) once: its schema.org Product block has the name, maker,
          the full spec list, today's offers (lowest price, number of stores) and the buyer rating.
 3. MAP   Hebrew spec names to ShopIQ's keys in code (SPEC_MAP below). Unknown stays unknown: a missing spec is left out,
          so a must-have on it fails - it is never guessed.
Polite: robots.txt checked, one page per second, generic user agent (app/live_prices.py). ~2.5 minutes per category.
Merges into fixtures/catalog_real.json: a model already there keeps its model_id (watchlists and presets refer to it);
models no store sells today are left out. Prices are a dated snapshot; searches re-read finalists live.

Usage:  python tools/build_catalog_zap.py                     laptop, dishwasher, refrigerator, 5 category pages each
        python tools/build_catalog_zap.py dishwasher --pages 3
Zap's terms for automated reading were not verified by the builder: check them before wider use.
"""
import html
import json
import pathlib
import re
import sys
from datetime import datetime, timezone

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
import live_prices  # noqa: E402

OUT = ROOT / "fixtures" / "catalog_real.json"
SOG = {"laptop": "c-pclaptop", "dishwasher": "e-dishwasher", "refrigerator": "e-fridge"}
NAME_HE = {"laptop": "מחשב נייד", "dishwasher": "מדיח כלים", "refrigerator": "מקרר"}   # Zap's name starts with the product type
MAX_MODELS = 150


def clean(v):
    return re.sub(r"\s+", " ", html.unescape(str(v)).replace("‏", " ").replace("‎", " ")).strip()


def number(v):
    m = re.search(r"\d+(?:[.,]\d+)?", clean(v).replace(",", ""))
    return float(m.group()) if m else None


def whole(x):
    return int(x) if x is not None and float(x).is_integer() else x


def storage_gb(v):
    n = number(v)
    return None if n is None else whole(n * 1000 if "TB" in clean(v).upper() else n)


def energy(props):
    v = props.get("דירוג אנרגטי אירופאי") or props.get("דירוג אנרגטי קודם") or props.get("דירוג אנרגטי")
    m = re.search(r"[A-G]", clean(v or "").upper())
    return m.group() if m else None


def built_in(v):
    t = clean(v or "")
    if not t:
        return None
    return False if "רגיל" in t or "עומד" in t else (True if any(w in t for w in ("אינטגרלי", "מובנה", "שילוב")) else None)


def freezer(v):
    t = clean(v or "")
    return "bottom" if "תחתון" in t else "top" if "עליון" in t else "side" if ("צד" in t or "Side" in t) else None


def no_frost(v):
    t = clean(v or "")
    return None if not t else ("no frost" in t.lower() or "נו פרוסט" in t)


def os_name(v):
    t = clean(v or "")
    return None if not t else ("none" if t == "ללא" else t)


def cpu(props):
    kind, model = clean(props.get("סוג מעבד") or ""), clean(props.get("דגם מעבד") or "")
    return (kind if model and model in kind else " ".join(x for x in (kind, model) if x)) or None


# Hebrew spec name(s) -> ShopIQ key, per category. Keys match the sample catalog, so the same must-haves work.
SPEC_MAP = {
    "laptop": {"cpu": cpu, "gpu": lambda p: clean(p["כרטיס מסך"]) if p.get("כרטיס מסך") else None,
               "ram_gb": lambda p: whole(number(p.get("נפח זיכרון RAM") or "")),
               "storage_gb": lambda p: storage_gb(p.get("נפח אחסון") or ""),
               "screen_in": lambda p: number(p.get("גודל מסך") or ""),
               "refresh_hz": lambda p: whole(number(p.get("קצב רענון תצוגה") or "")),
               "weight_kg": lambda p: number(p.get("משקל") or ""),
               "os": lambda p: os_name(p.get("מערכת הפעלה"))},
    "dishwasher": {"width_cm": lambda p: number(p.get("רוחב") or ""),
                   "place_settings": lambda p: whole(number(p.get("קיבולת") or "")),
                   "noise_db": lambda p: whole(number(p.get("עוצמת רעש") or "")),
                   "energy_class": energy, "built_in": lambda p: built_in(p.get("התאמה למטבח"))},
    "refrigerator": {"capacity_l": lambda p: whole(number(p.get("נפח כללי") or "")),
                     "width_cm": lambda p: number(p.get("רוחב") or ""), "height_cm": lambda p: number(p.get("גובה") or ""),
                     "energy_class": energy, "no_frost": lambda p: no_frost(p.get("שיטת הפשרה")),
                     "freezer": lambda p: freezer(p.get("מיקום המקפיא"))},
}


def product(page):
    for blk in re.findall(r'<script[^>]+application/ld(?:\+|&#x2B;|&#43;|%2B)json[^>]*>(.*?)</script>', page, re.S | re.I):
        try:
            d = json.loads(blk)
        except ValueError:
            continue
        if isinstance(d, dict) and d.get("@type") == "Product":
            return d
    return None


def to_model(category, mid, d, now):
    name = clean(d.get("name") or "")
    if NAME_HE[category] not in name:
        return None                                       # an ad or a related item from another category
    props = {}
    for p in d.get("additionalProperty") or []:
        props.setdefault(clean(p.get("name")), clean(p.get("value")))
    offers = d.get("offers") or {}
    low, stores = number(offers.get("lowPrice") or ""), int(number(offers.get("offerCount") or "") or 0)
    if not low or not stores:
        return None                                       # no store sells it today
    brand = clean((d.get("brand") or {}).get("name") if isinstance(d.get("brand"), dict) else d.get("brand") or "") or props.get("מותג", "")
    bare = re.sub(r"\d+(?:\.\d+)?\s*ליטר", " ", name)                 # "356 ליטר" is a spec, not part of the model name
    latin = [w for w in re.findall(r"[A-Za-z0-9][A-Za-z0-9.+\-/]*", bare) if w.lower() != brand.lower()]
    code = next((w for w in reversed(latin) if re.search(r"\d", w) and len(w) >= 4), latin[-1] if latin else str(mid))
    specs = {k: v for k, f in SPEC_MAP[category].items() for v in [f(props)] if v is not None}
    rating = d.get("aggregateRating") or {}
    img = str(d.get("image") or "")
    return {"brand": brand, "model": " ".join(latin) or name, "model_code": code, "specs": specs,
            "zap_min_price_ils": whole(low), "zap_stores": stores,
            "zap_rating": number(rating.get("ratingValue") or "") if rating else None,
            "zap_reviews": int(number(rating.get("ratingCount") or "") or 0) if rating else None,
            "category": category, "zap_url": f"https://www.zap.co.il/model.aspx?modelid={mid}", "maker_url": "",
            "image_url": img.replace("http://", "https://") if img.startswith("http") else None,
            "image_source": "zap.co.il" if img else None, "image_page": f"https://www.zap.co.il/model.aspx?modelid={mid}",
            "retrieved_at": now, "source": "zap pages, code-parsed"}


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:48]


def listing_ids(category, pages, read):
    ids = []
    for n in range(1, pages + 1):
        url = f"https://www.zap.co.il/models.aspx?sog={SOG[category]}" + (f"&pageinfo={n}" if n > 1 else "")
        if not live_prices.allowed(url):
            print(f"  skipped {url}: robots.txt")
            break
        try:
            page = read(url)
        except Exception as e:
            print(f"  page {n} not read ({type(e).__name__}) - stopping the list here")
            break
        new = [i for i in dict.fromkeys(re.findall(r"model\.aspx\?modelid=(\d+)", page)) if i not in ids]
        if not new:
            break
        ids += new
    return ids[:MAX_MODELS]


def build(categories, pages=5, read=None, out_path=OUT, log=print):
    read = read or live_prices.fetch
    out = json.loads(out_path.read_text(encoding="utf-8")) if out_path.exists() else {"models": []}
    by_zap = {re.search(r"modelid=(\d+)", m.get("zap_url") or "").group(1): m for m in out["models"]
              if re.search(r"modelid=(\d+)", m.get("zap_url") or "")}
    taken = {m.get("model_id") for m in out["models"]}
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    for cat in categories:
        ids = listing_ids(cat, pages, read)
        log(f"== {cat}: {len(ids)} model ids on {pages} category page(s)")
        added = updated = skipped = 0
        for mid in ids:
            url = f"https://www.zap.co.il/compmodels.aspx?modelid={mid}"
            try:
                d = product(read(url)) if live_prices.allowed(url) else None
            except Exception:
                d = None
            m = to_model(cat, mid, d, now) if d else None
            if not m:
                skipped += 1
                continue
            old = by_zap.get(mid)
            if old:
                m["model_id"] = old["model_id"]
                m["specs"] = {**(old.get("specs") or {}), **m["specs"]}     # code-read values win; older extra keys stay
                m["image_url"] = m["image_url"] or old.get("image_url")
                updated += 1
            else:
                base = "r-" + slug(f"{m['brand']}-{m['model_code']}")
                m["model_id"] = base if base not in taken else f"{base}-z{mid}"
                added += 1
            taken.add(m["model_id"])
            by_zap[mid] = m
        log(f"   {added} new, {updated} updated, {skipped} skipped (not this category, not sold today, or not read)")
    out["models"] = list(by_zap.values()) + [m for m in out["models"] if not re.search(r"modelid=(\d+)", m.get("zap_url") or "")]
    out["_note"] = ("REAL catalog SNAPSHOT from public Zap pages (robots.txt respected), read by code (tools/build_catalog_zap.py) "
                    "and earlier by tools/build_catalog.py. Prices/ratings as seen on the build date; searches re-check finalists live.")
    out["built_at"] = now[:10]
    out_path.write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    log(f"wrote {out_path.name}: {len(out['models'])} models, $0 (no model calls)")
    return out


if __name__ == "__main__":
    args = sys.argv[1:]
    pages = int(args[args.index("--pages") + 1]) if "--pages" in args else 5
    cats = [a for a in args if a in SOG] or list(SOG)
    build(cats, pages)
