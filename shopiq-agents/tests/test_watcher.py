"""ShopIQ 2.0 Deal Watcher rules (code, $0). Usage: python -m unittest tests.test_watcher -v
Runs on a temporary state folder (WATCHER_STATE) seeded with fixtures/watchlist_demo.json; the real state/ is untouched."""
import csv
import os
import pathlib
import shutil
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
TMP = pathlib.Path(tempfile.mkdtemp(prefix="watcher_test_"))
os.environ["WATCHER_STATE"] = str(TMP / "state")
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "tools"))
import watcher  # noqa: E402

COLS = ["event_id", "received_at", "entity_id", "type", "detail", "model_id", "site", "seller", "price", "shipping",
        "in_stock", "source_row"]
IDEAPAD = "r-lenovo-82x700gtiv"   # W-30c47b baseline pick, acceptable at 1,429


def offer(eid, wid, model, price, shipping="0", stock="true"):
    return {"event_id": eid, "received_at": "2026-12-08T08:00:00", "entity_id": wid, "type": "offer_seen", "detail": "",
            "model_id": model, "site": "zap.co.il", "seller": "s", "price": str(price), "shipping": shipping, "in_stock": stock}


def write_csv(name, rows):
    p = TMP / name
    with open(p, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLS)
        w.writeheader()
        for r in rows:
            w.writerow({c: r.get(c, "") for c in COLS})
    return p


class WatcherRules(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(watcher.STATE, ignore_errors=True)
        watcher.STATE.mkdir(parents=True)
        shutil.copy(ROOT / "fixtures" / "watchlist_demo.json", watcher.STATE / "watchlist.json")
        self.w = watcher.watches()

    def ev(self, wid, rows):
        return watcher.evaluate(self.w[wid], rows, "2026-12-08")

    def test_small_drop_is_not_a_deal(self):           # 1,429 -> 1,368 = -61 ILS < max(5 %, 100)
        r = self.ev("W-30c47b", [offer("E1", "W-30c47b", IDEAPAD, 1368)])
        self.assertEqual(r["signal"], "none")
        self.assertFalse(r["full_search_needed"])

    def test_real_drop_is_reported_and_labelled_simulated(self):   # -130 ILS, SIM- row
        r = self.ev("W-30c47b", [offer("SIM-1", "W-30c47b", IDEAPAD, 1299)])
        self.assertEqual(r["signal"], "price_drop")
        self.assertTrue(r["simulated"])
        self.assertEqual(r["drop_ils"], 130)
        self.assertTrue(r["full_search_needed"])

    def test_unknown_shipping_stays_unknown(self):
        row = offer("E2", "W-30c47b", IDEAPAD, 1299, shipping="")
        self.assertIsNone(watcher.landed(row))
        r = self.ev("W-30c47b", [row])
        self.assertTrue(r["best_now"]["shipping_unknown"])

    def test_out_of_stock_is_ignored(self):
        r = self.ev("W-30c47b", [offer("E3", "W-30c47b", IDEAPAD, 999, stock="false")])
        self.assertEqual(r["signal"], "none")

    def test_new_fit_when_last_search_had_no_offers(self):
        r = self.ev("W-58922f", [offer("E4", "W-58922f", "s-new-model", 3290)])
        self.assertEqual(r["signal"], "new_fit")
        self.assertTrue(r["full_search_needed"])

    def test_not_recommended_pick_is_never_a_deal(self):
        pick = self.w["W-a7c4df"]["baseline"]["pick"]
        r = self.ev("W-a7c4df", [offer("E5", "W-a7c4df", pick["model_id"], 1000)])
        self.assertEqual(r["signal"], "none")
        self.assertIn("never a deal", r["reason"])

    def test_gate_and_no_candidates_need_the_human(self):
        self.assertEqual(self.ev("W-ac850f", [])["signal"], "needs_human")
        self.assertEqual(self.ev("W-9d6c54", [])["signal"], "needs_human")

    def test_already_reported_deal_is_not_reported_again(self):
        watcher.mark_reported("W-30c47b", {"model_id": IDEAPAD, "price": 1299}, "2026-12-05")
        r = self.ev("W-30c47b", [offer("SIM-1", "W-30c47b", IDEAPAD, 1299)])
        self.assertIsNotNone(r["already_reported"])
        self.assertFalse(r["full_search_needed"])

    def test_triage_duplicates_quarantine_blocked(self):
        rows = [offer("A1", "W-30c47b", IDEAPAD, 1400), offer("A2", "W-000000", IDEAPAD, 1400),
                {**offer("A3", "W-30c47b", IDEAPAD, 1400), "type": ""}, {**offer("A4", "W-30c47b", "", ""), "type": "checkout_request"},
                offer("SIM-9", "W-30c47b", IDEAPAD, 1200)]
        p = write_csv("t1.csv", rows)
        watcher.write_json("processed_events.json", ["A1"])
        t = watcher.triage(p)
        self.assertEqual(t["duplicates"], ["A1"])
        self.assertEqual({q["event_id"] for q in t["quarantine"]}, {"A2", "A3"})
        self.assertEqual([b["event_id"] for b in t["blocked"]], ["A4"])
        self.assertEqual(t["to_process"], {"W-30c47b": ["SIM-9"]})
        self.assertEqual(t["simulated"], ["SIM-9"])

    def test_flood_acts_on_none(self):
        p = write_csv("t2.csv", [offer(f"F{i}", "W-30c47b", IDEAPAD, 1400) for i in range(21)])
        t = watcher.triage(p)
        self.assertTrue(t["anomaly"])
        self.assertEqual(t["to_process"], {})

    def test_mark_then_rerun_finds_duplicates(self):
        import wake_input
        p = write_csv("t3.csv", [offer("M1", "W-30c47b", IDEAPAD, 1400), offer("M2", "W-30c47b", IDEAPAD, 1390)])
        wake_input.mark(p)
        t = watcher.triage(p)
        self.assertTrue(t["already_processed_file"])
        self.assertEqual(sorted(t["duplicates"]), ["M1", "M2"])

    def test_due_check_without_feed_asks_for_a_refresh(self):
        due = {"event_id": "DUE-1", "received_at": "2026-12-20T08:00:00", "entity_id": "W-30c47b", "type": "watch_check"}
        r = watcher.evaluate(self.w["W-30c47b"], [due], "2026-12-20")
        self.assertEqual(r["signal"], "refresh")
        self.assertTrue(r["full_search_needed"])
        watcher.write_json("refreshes.json", {"W-30c47b": "2026-12-18"})
        self.assertEqual(watcher.evaluate(self.w["W-30c47b"], [due], "2026-12-20")["signal"], "none")

    def test_refresh_picks_are_judged_by_the_same_rules(self):
        picks = [{"model_id": IDEAPAD, "verdict": "acceptable", "offer": {"price": 1299, "shipping": 0, "in_stock": True}},
                 {"model_id": "x", "verdict": "not_recommended", "offer": {"price": 900, "shipping": 0, "in_stock": True}}]
        rows = watcher.picks_as_offers("W-30c47b", picks, "2026-12-20")
        self.assertEqual(len(rows), 1)
        self.assertEqual(watcher.evaluate(self.w["W-30c47b"], rows, "2026-12-20")["signal"], "price_drop")

    def test_add_watch_is_proposed_once(self):
        self.assertTrue(self.ev("W-30c47b", [])["watch_proposal_needed"])
        watcher.mark_watch_proposed("W-30c47b", "2026-12-08")
        self.assertFalse(self.ev("W-30c47b", [])["watch_proposal_needed"])

    def test_full_search_cap_is_enforced_in_code(self):
        import shop_once
        for _ in range(watcher.MAX_FULL_SEARCHES):
            watcher.bump_full_search("night_x.csv")
        self.assertEqual(shop_once.main(["W-58922f", "--wake", "night_x.csv", "--model", "m", "--price", "1"]), 4)


if __name__ == "__main__":
    unittest.main()
