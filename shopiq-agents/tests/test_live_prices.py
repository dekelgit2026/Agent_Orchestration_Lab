"""Live price check (app/live_prices.py) - offline: a stub page reader stands in for Zap, no network, $0.

    python -m unittest tests.test_live_prices -v
"""
import json
import os
import pathlib
import shutil
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
import db  # noqa: E402
import live_prices  # noqa: E402
import orchestrator  # noqa: E402
import server  # noqa: E402
import stores  # noqa: E402


def zap_page(offers, count=None):
    agg = {"@type": "AggregateOffer", "offerCount": str(count if count is not None else len(offers)),
           "lowPrice": f"{min([o[1] for o in offers] or [0]):.2f}", "highPrice": f"{max([o[1] for o in offers] or [0]):.2f}",
           "priceCurrency": "ILS", "offers": [
               {"@type": "Offer", "price": f"{p:.2f}", "priceCurrency": "ILS", "seller": {"@type": "Organization", "name": s},
                "shippingDetails": {"shippingRate": {"value": f"{ship:.2f}", "currency": "ILS"},
                                    "deliveryTime": {"transitTime": {"minValue": 1, "maxValue": 5, "unitCode": "d"}}}}
               for s, p, ship in offers]}
    ld = {"@context": "https://schema.org/", "@type": "Product", "name": "x", "offers": agg}
    return ('<html><script type="application/ld+json">{"@type": "BreadcrumbList"}</script>'
            f'<script type="application/ld&#x2B;json">{json.dumps(ld)}</script></html>')   # Zap escapes the + (seen 17 Dec 2026)


class LivePrices(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._db, cls._runs = db.DB_PATH, orchestrator.RUNS
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="shopiq-live-"))
        db.DB_PATH, orchestrator.RUNS = tmp / "t.db", tmp / "runs"
        db.init(reset=True)
        cls.tmp = tmp

    @classmethod
    def tearDownClass(cls):
        db.DB_PATH, orchestrator.RUNS = cls._db, cls._runs
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        c = db.conn()
        c.execute("DELETE FROM offers WHERE origin = ?", (live_prices.ORIGIN,))
        c.commit()
        c.close()
        self.pages, self.read = {}, []
        self._fetch, self._allowed = live_prices.fetch, live_prices.allowed
        live_prices.allowed = lambda url: "blocked" not in url

        def fake(url):
            self.read.append(url)
            return self.pages.get(url, zap_page([], 0))
        live_prices.fetch = fake
        self._look = stores.look_up
        stores.look_up = lambda src, code, cat: {"status": "not_found", "offer": None, "detail": "offline test"}
        self._carried = stores.carried
        stores.carried = lambda src, cat, budget: {"status": "skipped", "models": {}, "extras": [], "detail": "offline test"}
        os.environ["SHOPIQ_LIVE_PRICES"] = "1"

    def tearDown(self):
        live_prices.fetch, live_prices.allowed = self._fetch, self._allowed
        stores.look_up = self._look
        stores.carried = self._carried
        os.environ.pop("SHOPIQ_LIVE_PRICES", None)

    def test_parse_reads_store_price_shipping_delivery(self):
        p = live_prices.parse(zap_page([("Store B", 2100, 49), ("Store A", 1988, 0)], 9))
        self.assertEqual((p["low"], p["high"], p["stores"]), (1988, 2100, 9))
        self.assertEqual(p["offers"][0], {"seller": "Store A", "price": 1988, "shipping": 0, "delivery_days": "1-5"})
        self.assertIsNone(live_prices.parse("<html>no data</html>"))

    def test_only_zap_https_pages(self):
        live_prices.allowed = self._allowed
        for url in ("http://www.zap.co.il/model.aspx?modelid=1", "https://evil.example/zap.co.il/model.aspx", "https://zap.co.il.evil.com/x"):
            self.assertFalse(live_prices.allowed(url), url)

    def test_today_then_kept_six_hours(self):
        url = "https://www.zap.co.il/model.aspx?modelid=1"
        self.pages[url] = zap_page([("Store A", 1990, 0)], 4)
        first = live_prices.today("m1", url)
        again = live_prices.today("m1", url)
        self.assertEqual((first["status"], again["status"], len(self.read)), ("live", "cached", 1))
        self.assertEqual(again["offers"][0]["price"], 1990)

    def test_robots_and_errors_never_invent(self):
        self.assertEqual(live_prices.today("m2", "https://www.zap.co.il/blocked")["status"], "skipped")
        live_prices.fetch = lambda url: (_ for _ in ()).throw(TimeoutError())
        self.assertEqual(live_prices.today("m3", "https://www.zap.co.il/model.aspx?modelid=3")["status"], "failed")
        self.assertEqual(live_prices.today("m4", "https://www.zap.co.il/model.aspx?modelid=4")["offers"], [])

    def _r2(self, **extra):
        p = {x["id"]: x for x in server.PRESETS}["R2"]
        req = {"engine": "demo", "architecture": "multi", "need": p["need"], "budget": p["budget"], "faults": {},
               "catalog": "real", "preset": "R2"}
        req.update(extra)
        run = orchestrator.Run(req)
        orchestrator.orchestrate(run)
        return run

    def test_search_uses_todays_price_and_passes_the_validator(self):
        c = db.conn()
        urls = {r[0]: r[1] for r in c.execute("SELECT id, source_url FROM models WHERE category='dishwasher' AND origin='catalog'")}
        c.close()
        for i, url in enumerate(urls.values()):
            self.pages[url] = zap_page([("Cheap Store", 1500 + i * 100, 0), ("Other Store", 1650 + i * 100, 59)], 7)
        run = self._r2()
        self.assertTrue(self.read, "no Zap page was read")
        self.assertLessEqual(len(self.read), live_prices.max_pages())
        offers = [o for d in run.results["deal-hunter"]["options"] if d["model_id"] in urls
                  for o in [d["best_offer"]] if live_prices.zap_url(d["model_id"]) in self.read]
        self.assertTrue(offers and all(o["evidence"] == "live" and o["seller"] == "Cheap Store" for o in offers), offers)
        final = run.final
        self.assertIn(final["status"], ("success", "partial"), final.get("summary"))
        self.assertNotIn("snapshot", json.dumps([p.get("evidence") for p in final.get("picks") or []]))

    def test_off_by_default_and_for_the_sample_catalog(self):
        os.environ.pop("SHOPIQ_LIVE_PRICES")
        self._r2()
        os.environ["SHOPIQ_LIVE_PRICES"] = "1"
        self._r2(catalog="sample", need={"category": "dishwasher", "query": "family dishwasher", "must_haves_text": "",
                                         "brands": "", "priority": "balanced", "notes": ""})
        self.assertEqual(self.read, [])


if __name__ == "__main__":
    unittest.main()
