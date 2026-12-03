"""SQLite store for ShopIQ (stdlib only, file: data/shopiq.db).

Why a DB here (unlike the trip planner): products are stable entities (brand, model, specs, aliases) while prices are
volatile. So we keep:
  brands / models   - catalog, seeded from fixtures, grows with models the agents discover on the web
  offers            - prices per model per site, with expires_at (TTL) so a repeat search inside the TTL is a cache hit
  reviews           - rating summaries per model (longer TTL)
  tool_cache        - raw tool responses keyed by (tool, args) with TTL, for Tier-2 web results
Seed data is SYNTHETIC; rows learned from live runs are marked origin='web' and keep their source URL.
"""
import json
import pathlib
import sqlite3
import threading
import time
from datetime import datetime, timezone

ROOT = pathlib.Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "shopiq.db"
FIX = ROOT / "fixtures"
OFFER_TTL_S = 6 * 3600      # prices go stale fast
REVIEW_TTL_S = 7 * 86400
_lock = threading.Lock()


def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def conn():
    c = sqlite3.connect(DB_PATH, timeout=10, check_same_thread=False)
    c.row_factory = sqlite3.Row
    return c


SCHEMA = """
CREATE TABLE IF NOT EXISTS brands (name TEXT PRIMARY KEY, tier TEXT, il_service TEXT);
CREATE TABLE IF NOT EXISTS models (id TEXT PRIMARY KEY, category TEXT, brand TEXT, model TEXT, aliases TEXT, specs TEXT,
    origin TEXT DEFAULT 'fixture', source_url TEXT, updated_at TEXT, image_url TEXT, image_source TEXT);
CREATE TABLE IF NOT EXISTS offers (id INTEGER PRIMARY KEY AUTOINCREMENT, model_id TEXT, site TEXT, seller TEXT, price REAL,
    shipping REAL, in_stock INTEGER, delivery_days INTEGER, warranty TEXT, importer TEXT, url TEXT, remarks TEXT,
    origin TEXT DEFAULT 'fixture', retrieved_at TEXT, expires_at REAL);
CREATE TABLE IF NOT EXISTS reviews (model_id TEXT, avg REAL, count INTEGER, reliability TEXT, notes TEXT, source TEXT,
    url TEXT, origin TEXT DEFAULT 'fixture', retrieved_at TEXT, expires_at REAL, PRIMARY KEY (model_id, source));
CREATE TABLE IF NOT EXISTS tool_cache (key TEXT PRIMARY KEY, tool TEXT, payload TEXT, created_at REAL, expires_at REAL);
CREATE TABLE IF NOT EXISTS stats (name TEXT PRIMARY KEY, value INTEGER);
"""


def init(reset=False):
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with _lock:
        if reset and DB_PATH.exists():
            DB_PATH.unlink()
        c = conn()
        c.executescript(SCHEMA)
        cols = [r[1] for r in c.execute("PRAGMA table_info(models)")]
        for col in ("image_url", "image_source"):
            if col not in cols:
                c.execute(f"ALTER TABLE models ADD COLUMN {col} TEXT")
        if c.execute("SELECT COUNT(*) FROM models").fetchone()[0] == 0:
            _seed(c)
        _seed_real(c)
        c.commit()
        c.close()


def _seed(c):
    cat = json.loads((FIX / "catalog.json").read_text(encoding="utf-8"))
    ts = now_iso()
    far = time.time() + 10 * 365 * 86400     # fixture rows never expire (they are the lab's 'connector' data)
    for b in cat["brands"]:
        c.execute("INSERT OR REPLACE INTO brands VALUES (?,?,?)", (b["name"], b["tier"], b["il_service"]))
    for m in cat["models"]:
        c.execute("INSERT OR REPLACE INTO models VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                  (m["id"], m["category"], m["brand"], m["model"], json.dumps(m["aliases"]), json.dumps(m["specs"]),
                   "fixture", None, ts, None, None))
    for o in json.loads((FIX / "offers.json").read_text(encoding="utf-8"))["offers"]:
        c.execute("INSERT INTO offers (model_id, site, seller, price, shipping, in_stock, delivery_days, warranty, importer, url,"
                  " remarks, origin, retrieved_at, expires_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (o["model_id"], o["site"], o["seller"], o["price"], o["shipping"], int(o["in_stock"]), o["delivery_days"],
                   o["warranty"], o["importer"], f"https://www.{o['site']}/", o.get("remarks", ""), "fixture", ts, far))
    for r in json.loads((FIX / "reviews.json").read_text(encoding="utf-8"))["reviews"]:
        c.execute("INSERT OR REPLACE INTO reviews VALUES (?,?,?,?,?,?,?,?,?,?)",
                  (r["model_id"], r["avg"], r["count"], r["reliability"], r["notes"], r["source"], None, "fixture", ts, far))


# Editorial brand tiers for the real snapshot (architect's judgement, same scale as the sample catalog).
REAL_TIERS = {"apple": "premium", "miele": "premium", "razer": "premium", "bosch": "premium-mainstream", "siemens": "premium-mainstream",
              "samsung": "mainstream", "lg": "mainstream", "lenovo": "mainstream", "dell": "mainstream", "hp": "mainstream",
              "msi": "mainstream", "electrolux": "mainstream", "aeg": "premium-mainstream", "gigabyte": "mainstream",
              "asus": "budget-mainstream", "acer": "budget-mainstream", "haier": "budget-mainstream", "hisense": "budget-mainstream",
              "whirlpool": "mainstream", "gorenje": "mainstream", "sharp": "budget-mainstream", "beko": "budget", "candy": "budget",
              "midea": "budget", "tornado": "budget"}


def _seed_real(c):
    """Load fixtures/catalog_real.json (if built) as origin='catalog'. Re-run safe: replaces previous snapshot rows."""
    f = FIX / "catalog_real.json"
    if not f.exists():
        return
    snap = json.loads(f.read_text(encoding="utf-8"))
    c.execute("DELETE FROM models WHERE origin='catalog'")
    c.execute("DELETE FROM offers WHERE origin='catalog'")
    c.execute("DELETE FROM reviews WHERE origin='catalog'")
    far = time.time() + 10 * 365 * 86400
    for m in snap.get("models", []):
        mid, brand = m["model_id"], str(m.get("brand") or "").strip()
        c.execute("INSERT OR IGNORE INTO brands VALUES (?,?,?)", (brand, REAL_TIERS.get(brand.lower(), "unknown"), "not assessed"))
        c.execute("INSERT OR REPLACE INTO models VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                  (mid, m.get("category"), brand, m.get("model"), json.dumps([x for x in [m.get("model_code")] if x]),
                   json.dumps(m.get("specs") or {}), "catalog", m.get("zap_url") or m.get("maker_url"), m.get("retrieved_at"),
                   m.get("image_url"), m.get("image_source")))
        if isinstance(m.get("zap_min_price_ils"), (int, float)):
            stores = m.get("zap_stores")
            c.execute("INSERT INTO offers (model_id, site, seller, price, shipping, in_stock, delivery_days, warranty, importer, url,"
                      " remarks, origin, retrieved_at, expires_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                      (mid, "zap.co.il", f"lowest of {stores} stores on Zap" if stores else "lowest on Zap", m["zap_min_price_ils"],
                       None, 1, None, "not stated", "unknown", m.get("zap_url"),
                       f"price snapshot {str(m.get('retrieved_at'))[:10]} - shipping and stock not verified", "catalog",
                       m.get("retrieved_at"), far))
        if isinstance(m.get("zap_rating"), (int, float)):
            c.execute("INSERT OR REPLACE INTO reviews VALUES (?,?,?,?,?,?,?,?,?,?)",
                      (mid, m["zap_rating"], m.get("zap_reviews"), "unknown", "rating snapshot from Zap (no reliability data)",
                       "zap.co.il (snapshot)", m.get("zap_url"), "catalog", m.get("retrieved_at"), far))


def real_info():
    f = FIX / "catalog_real.json"
    if not f.exists():
        return None
    snap = json.loads(f.read_text(encoding="utf-8"))
    ms = snap.get("models", [])
    cats = {}
    for m in ms:
        cats[m.get("category")] = cats.get(m.get("category"), 0) + 1
    return {"built_at": snap.get("built_at"), "models": len(ms), "with_photo": sum(1 for m in ms if m.get("image_url")), "categories": cats}


def bump(name, n=1):
    with _lock:
        c = conn()
        c.execute("INSERT INTO stats VALUES (?, ?) ON CONFLICT(name) DO UPDATE SET value = value + ?", (name, n, n))
        c.commit()
        c.close()


# ------------------------------------------------------------------ reads used by tools
def brands():
    c = conn()
    out = {r["name"]: dict(r) for r in c.execute("SELECT * FROM brands")}
    c.close()
    return out


def find_models(category=None, query=None, dataset=None):
    c = conn()
    rows = [dict(r) for r in c.execute("SELECT * FROM models" + (" WHERE category = ?" if category else ""),
                                       (category,) if category else ())]
    c.close()
    if dataset == "real":
        rows = [r for r in rows if r["origin"] == "catalog"]
    elif dataset == "sample":
        rows = [r for r in rows if r["origin"] != "catalog"]
    for r in rows:
        r["aliases"] = json.loads(r["aliases"] or "[]")
        r["specs"] = json.loads(r["specs"] or "{}")
    if query:
        q = query.lower()
        hit = [r for r in rows if q in (r["brand"] + " " + r["model"]).lower() or any(q in a.lower() for a in r["aliases"])]
        rows = hit or rows
    return rows


def offers_for(model_id, sites=None):
    c = conn()
    now = time.time()
    rows = [dict(r) for r in c.execute("SELECT * FROM offers WHERE model_id = ? AND expires_at > ?", (model_id, now))]
    c.close()
    if sites:
        rows = [r for r in rows if r["site"] in sites]
    for r in rows:
        r["in_stock"] = bool(r["in_stock"])
        r["fresh_for_min"] = int((r["expires_at"] - now) / 60) if r["origin"] == "web" else None
    return rows


def reviews_for(model_id):
    c = conn()
    rows = [dict(r) for r in c.execute("SELECT * FROM reviews WHERE model_id = ? AND expires_at > ?", (model_id, time.time()))]
    c.close()
    return rows


# ------------------------------------------------------------------ writes (learning from live runs)
def upsert_model(m, source_url=None):
    with _lock:
        c = conn()
        c.execute("INSERT OR IGNORE INTO models VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                  (m["model_id"], m.get("category"), m.get("brand"), m.get("model"), json.dumps(m.get("aliases") or []),
                   json.dumps(m.get("specs") or {}), "web", source_url, now_iso(), m.get("image_url"), m.get("image_source")))
        c.commit()
        c.close()


def add_offer(model_id, o):
    """Store an offer seen on the web, valid for OFFER_TTL_S. Duplicate (model, site, price) rows are skipped."""
    with _lock:
        c = conn()
        dup = c.execute("SELECT 1 FROM offers WHERE model_id=? AND site=? AND price=? AND origin=? AND expires_at > ?",
                        (model_id, o.get("site"), o.get("price"), o.get("origin") or "web", time.time())).fetchone()
        if not dup:
            c.execute("INSERT INTO offers (model_id, site, seller, price, shipping, in_stock, delivery_days, warranty, importer, url,"
                      " remarks, origin, retrieved_at, expires_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                      (model_id, o.get("site"), o.get("seller"), o.get("price"), o.get("shipping"), int(bool(o.get("in_stock"))),
                       o.get("delivery_days"), o.get("warranty"), o.get("importer"), o.get("url"), "", o.get("origin") or "web",
                       o.get("retrieved_at") or now_iso(), time.time() + OFFER_TTL_S))
        c.commit()
        c.close()
        return not dup


def add_review(model_id, r):
    with _lock:
        c = conn()
        c.execute("INSERT OR REPLACE INTO reviews VALUES (?,?,?,?,?,?,?,?,?,?)",
                  (model_id, r.get("rating"), r.get("reviews_count"), r.get("reliability"), r.get("notes"),
                   r.get("source") or "web", r.get("source_url"), "web", r.get("retrieved_at") or now_iso(),
                   time.time() + REVIEW_TTL_S))
        c.commit()
        c.close()


def cache_get(tool, args):
    key = tool + json.dumps(args, sort_keys=True)
    c = conn()
    r = c.execute("SELECT payload FROM tool_cache WHERE key=? AND expires_at > ?", (key, time.time())).fetchone()
    c.close()
    return json.loads(r["payload"]) if r else None


def cache_put(tool, args, payload, ttl=OFFER_TTL_S):
    key = tool + json.dumps(args, sort_keys=True)
    with _lock:
        c = conn()
        c.execute("INSERT OR REPLACE INTO tool_cache VALUES (?,?,?,?,?)", (key, tool, json.dumps(payload), time.time(), time.time() + ttl))
        c.commit()
        c.close()


def summary():
    c = conn()
    q = lambda sql: c.execute(sql).fetchone()[0]
    now = time.time()
    s = {"models": q("SELECT COUNT(*) FROM models"), "models_from_web": q("SELECT COUNT(*) FROM models WHERE origin='web'"),
         "offers_live": c.execute("SELECT COUNT(*) FROM offers WHERE expires_at > ?", (now,)).fetchone()[0],
         "offers_from_web": c.execute("SELECT COUNT(*) FROM offers WHERE origin='web' AND expires_at > ?", (now,)).fetchone()[0],
         "offers_learned_live": c.execute("SELECT COUNT(*) FROM offers WHERE origin IN ('run','web') AND expires_at > ?", (now,)).fetchone()[0],
         "offers_learned_demo": c.execute("SELECT COUNT(*) FROM offers WHERE origin='demo' AND expires_at > ?", (now,)).fetchone()[0],
         "reviews": q("SELECT COUNT(*) FROM reviews"), "brands": q("SELECT COUNT(*) FROM brands"),
         "stats": {r["name"]: r["value"] for r in c.execute("SELECT * FROM stats")}}
    c.close()
    return s
