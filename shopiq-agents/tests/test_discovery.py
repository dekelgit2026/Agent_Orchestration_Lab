"""Store discovery (orchestrator.store_discovery, code, $0) with a stubbed store list: no network."""
import os
import pathlib
import shutil
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
import db  # noqa: E402
import orchestrator  # noqa: E402
import stores  # noqa: E402


class Discovery(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._db, cls._runs = db.DB_PATH, orchestrator.RUNS
        cls.tmp = pathlib.Path(tempfile.mkdtemp(prefix="shopiq-disc-"))
        db.DB_PATH, orchestrator.RUNS = cls.tmp / "t.db", cls.tmp / "runs"
        db.init(reset=True)

    @classmethod
    def tearDownClass(cls):
        db.DB_PATH, orchestrator.RUNS = cls._db, cls._runs
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        self._carried, self._env = stores.carried, os.environ.get("SHOPIQ_LIVE_PRICES")
        os.environ["SHOPIQ_LIVE_PRICES"] = "1"
        fridges = [r for r in db.find_models("refrigerator", None, "real") if (r["specs"].get("capacity_l") or 0) >= 400]
        self.sold = fridges[0]["id"]
        row = {"site": "wallashops.co.il", "seller": "Wallashops", "price": 2000.0, "shipping": None, "in_stock": True,
               "url": "https://link.example/x", "retrieved_at": "t", "origin": "store_live"}
        extras = [{"store": "Wallashops", "name": "מקרר 470 ל' X", "price": 3000, "url": "u1", "summary": ""},
                  {"store": "Wallashops", "name": "מקרר 90 ליטר Y", "price": 2500, "url": "u2", "summary": ""}]

        def fake(src, cat, budget):
            if src == "wallashops":
                return {"status": "ok", "models": {self.sold: row}, "extras": extras, "detail": "stub"}
            return {"status": "ok", "models": {}, "extras": [], "detail": "stub"}
        stores.carried = fake

    def tearDown(self):
        stores.carried = self._carried
        if self._env is None:
            os.environ.pop("SHOPIQ_LIVE_PRICES", None)
        else:
            os.environ["SHOPIQ_LIVE_PRICES"] = self._env

    def _run(self, sources):
        run = orchestrator.Run({"engine": "demo", "architecture": "multi", "budget": 5000, "faults": {}, "catalog": "real",
                                "preset": "custom", "sources": sources,
                                "need": {"category": "refrigerator", "query": "x", "must_haves_text": "capacity_l >= 400",
                                         "brands": "", "priority": "balanced", "notes": ""}})
        run.need = orchestrator.intake(run)[2]
        return run

    def test_zap_off_keeps_only_what_the_chosen_stores_sell(self):
        run = self._run(["wallashops"])
        orchestrator.feasibility_gate(run)
        self.assertEqual(run.coverage["in_budget_models"], [self.sold])
        self.assertEqual([x["url"] for x in run.store_extras], ["u1"])          # the 90 L fridge fails capacity >= 400

    def test_with_zap_a_store_model_joins_the_shortlist(self):
        run = self._run(["zap", "wallashops"])
        orchestrator.feasibility_gate(run)
        self.assertIn(self.sold, run.coverage["in_budget_models"])
        self.assertLessEqual(len(run.coverage["in_budget_models"]), 8)

    def test_no_discovery_when_live_prices_are_off(self):
        os.environ["SHOPIQ_LIVE_PRICES"] = "0"
        run = self._run(["wallashops"])
        orchestrator.feasibility_gate(run)
        self.assertEqual(run.store_extras, [])


if __name__ == "__main__":
    unittest.main()
