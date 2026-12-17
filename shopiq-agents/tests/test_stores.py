"""Price sources (app/stores.py) and the shopper's source choice - offline: no network, $0."""
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
import db  # noqa: E402
import orchestrator  # noqa: E402
import stores  # noqa: E402
import tools  # noqa: E402


class Robots(unittest.TestCase):
    def setUp(self):
        self._r = dict(stores._robots)

    def tearDown(self):
        stores._robots.clear()
        stores._robots.update(self._r)

    def test_wildcards_longest_rule_and_refusal(self):
        stores._robots["shop.test"] = [(False, "/"), (True, "/p/"), (False, "/*?*aff="), (False, "/*.txt$")]
        ok = lambda path: stores.allowed("https://shop.test" + path)
        self.assertTrue(ok("/p/123/x"))
        self.assertFalse(ok("/cart"))
        self.assertFalse(ok("/p/1?x=1&aff=9"))
        self.assertFalse(ok("/p/notes.txt"))
        stores._robots["refuses.test"] = None                  # robots.txt answered 403
        self.assertFalse(stores.allowed("https://refuses.test/p/1"))
        self.assertFalse(stores.allowed("http://shop.test/p/1"))


class Offers(unittest.TestCase):
    def test_product_block_to_offer(self):
        page = ('<script type="application/ld+json">{"@type":"Product","sku":"ABC12345","name":"x",'
                '"offers":{"@type":"Offer","price":"1,990","priceCurrency":"ILS","availability":"http://schema.org/OutOfStock"}}</script>')
        o = stores.offer_from("bug", stores.product_block(page), "https://www.bug.co.il/x")
        self.assertEqual((o["price"], o["in_stock"], o["site"], o["shipping"]), (1990, False, "bug.co.il", None))
        self.assertIsNone(stores.offer_from("bug", {"offers": {"price": "10", "priceCurrency": "USD"}}, "u"))

    def test_only_exact_model_codes(self):
        self.assertEqual(stores.look_up("ivory", "ab1", "laptop")["status"], "not_found")
        self.assertEqual(stores.norm("83GU-0067 IV"), stores.norm("83gu0067iv"))

    def test_choice_and_mapping(self):
        self.assertEqual(stores.chosen({"sources": ["bug", "amazon", "zap"]}), ["bug", "zap"])
        self.assertEqual(stores.chosen({"need": {"category": "dishwasher"}}), list(stores.SOURCES))
        self.assertEqual(stores.source_of("www.lastprice.co.il"), "lastprice")
        self.assertIsNone(stores.source_of("ksp.co.il"))


class Enforced(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._db, cls._runs = db.DB_PATH, orchestrator.RUNS
        cls.tmp = pathlib.Path(tempfile.mkdtemp(prefix="shopiq-src-"))
        db.DB_PATH, orchestrator.RUNS = cls.tmp / "t.db", cls.tmp / "runs"
        db.init(reset=True)

    @classmethod
    def tearDownClass(cls):
        db.DB_PATH, orchestrator.RUNS = cls._db, cls._runs
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_switched_off_source_is_refused_by_the_tool(self):
        with self.assertRaises(tools.ToolError):
            tools.zap_compare({"model_id": "x"}, {"_sources": ["bug"]})
        tools.zap_compare({"model_id": "x"}, {"_sources": ["zap"]})
        tools.zap_compare({"model_id": "x"}, {})                  # sample catalog: no choice applies

    def test_web_search_skips_switched_off_shops_but_keeps_review_sites(self):
        doms = tools.anthropic_web_tools("deal-hunter", 1, 0, "claude-haiku-5-5", only=["bug"])[0]["allowed_domains"]
        self.assertIn("bug.co.il", doms)
        self.assertNotIn("ivory.co.il", doms)
        self.assertNotIn("zap.co.il", doms)
        self.assertNotIn("ksp.co.il", doms)

    def test_offers_from_unchosen_sources_are_removed(self):
        run = orchestrator.Run({"engine": "demo", "architecture": "multi", "budget": 3000, "faults": {}, "catalog": "real",
                                "preset": "custom", "sources": ["bug"],
                                "need": {"category": "dishwasher", "query": "x", "must_haves_text": "", "brands": "", "priority": "balanced", "notes": ""}})
        deals = {"options": [{"model_id": "m", "best_offer": {"site": "zap.co.il", "price": 1000, "in_stock": True},
                              "other_offers": [{"site": "bug.co.il", "price": 1200, "in_stock": True}]}]}
        orchestrator.drop_unchosen(run, deals)
        self.assertEqual(deals["options"][0]["best_offer"]["site"], "bug.co.il")
        self.assertEqual(deals["options"][0]["other_offers"], [])

    def test_a_search_with_only_switched_off_data_says_so(self):
        run = orchestrator.Run({"engine": "demo", "architecture": "multi", "budget": 2500, "faults": {}, "catalog": "real",
                                "preset": "custom", "sources": ["wallashops"],
                                "need": {"category": "dishwasher", "query": "family dishwasher", "must_haves_text": "",
                                         "brands": "", "priority": "balanced", "notes": ""}})
        orchestrator.orchestrate(run)                          # live prices off in tests: no source left with offers
        self.assertNotIn(run.final["status"], ("success",))
        for p in run.final.get("picks") or []:
            self.assertIn("wallashops", str((p.get("offer") or {}).get("site")))

    def test_validator_rejects_a_pick_from_an_unchosen_source(self):
        d = pathlib.Path(tempfile.mkdtemp())
        offer = {"site": "zap.co.il", "price": 1000, "shipping": 0, "landed_total": 1000, "in_stock": True, "evidence": "live",
                 "url": "https://www.zap.co.il/x", "retrieved_at": "t"}
        files = {"need.json": {"category": "dishwasher", "must_haves": [], "budget": 2000}, "request.json": {"catalog": "real", "sources": ["bug"]},
                 "scout.json": {"options": [{"model_id": "m", "specs": {}}]},
                 "deals.json": {"options": [{"model_id": "m", "best_offer": offer, "other_offers": []}]},
                 "reviews.json": {"options": []},
                 "recommendation.json": {"options": [{"model_id": "m", "offer": offer, "rank": 1}]}}
        for n, o in files.items():
            (d / n).write_text(json.dumps(o), encoding="utf-8")
        out = subprocess.run([sys.executable, str(ROOT / "tools" / "check_shop.py"), str(d)], capture_output=True, text=True)
        self.assertIn("source chosen", out.stdout)
        self.assertIn("switched off", out.stdout)


if __name__ == "__main__":
    unittest.main()
