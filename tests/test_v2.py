"""Travel planner V2 regression tests - stdlib unittest, Demo engine (free, deterministic, no API key).

    python -m unittest discover -s tests -v
"""
import contextlib
import importlib.util
import io
import json
import pathlib
import shutil
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
import orchestrator  # noqa: E402
import places  # noqa: E402
import server  # noqa: E402
import tools  # noqa: E402

_spec = importlib.util.spec_from_file_location("check_trip", ROOT / "tools" / "check_trip.py")
check_trip = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check_trip)
PRESET = {p["id"]: p for p in server.PRESETS}


def run_case(pid, **extra):
    c = PRESET[pid]
    req = {"engine": "demo", "architecture": "multi", "trip": dict(c["trip"]), "budget": c["budget"],
           "preferences": dict(c["preferences"]), "faults": c.get("faults") or {}, "preset": pid}
    req.update(extra)
    run = orchestrator.Run(req)
    orchestrator.orchestrate(run)
    return run


def validate(files):
    d = pathlib.Path(tempfile.mkdtemp(prefix="chk-"))
    for name, obj in files.items():
        (d / name).write_text(json.dumps(obj), encoding="utf-8")
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = check_trip.main(str(d))
    shutil.rmtree(d, ignore_errors=True)
    return code, out.getvalue().splitlines()


TRIP = {"depart": "2027-01-14", "return": "2027-01-17", "travelers": 2, "max_stops": 1, "budget": {"total": 5000}}


def flight(**kw):
    f = {"airline": "X", "outbound": "2027-01-14 X1 08:00-10:00", "return": "2027-01-17 X2 12:00-14:00",
         "depart_date": "2027-01-14", "return_date": "2027-01-17", "stops": 0, "travelers": 2,
         "price_per_person": 900, "price": {"total": 1800}, "evidence": "synthetic"}
    f.update(kw)
    return f


def hotel(**kw):
    h = {"name": "H", "check_in": "2027-01-14", "check_out": "2027-01-17", "nights": 3, "rooms": 1,
         "nightly_per_room": 500, "total_price": 1500, "evidence": "synthetic"}
    h.update(kw)
    return h


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._runs = orchestrator.RUNS
        orchestrator.RUNS = pathlib.Path(tempfile.mkdtemp(prefix="trip-test-runs-"))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(orchestrator.RUNS, ignore_errors=True)
        orchestrator.RUNS = cls._runs


class Places(Base):
    def test_city_names_resolve_to_airports(self):
        for text, code in (("ROME", "ROM"), ("Rome", "ROM"), ("rome, italy", "ROM"), ("FCO", "ROM"), ("Tel Aviv", "TLV"),
                           ("athens", "ATH"), ("London (LHR)", "LON"), ("Barcelona", "BCN")):
            self.assertEqual(places.resolve(text)["code"], code, text)
        self.assertEqual(places.resolve("Rome")["airports"], ["FCO", "CIA"])

    def test_misspelled_place_asks_with_a_suggestion(self):
        run = run_case("T11")
        self.assertEqual(run.final["status"], "needs_input")
        self.assertIn("Barcelona", run.final["question"])
        self.assertEqual(run.subagent_calls, 0)

    def test_rome_is_understood_and_coverage_known_before_agents(self):
        run = run_case("T10")
        self.assertEqual(run.req["trip"]["destination"], "ROM")
        self.assertFalse(run.coverage["flights"])
        self.assertTrue(run.web_open_for.get("flight-searcher"))
        self.assertNotIn("activity-planner", [r["agent"] for r in run.agent_runs])   # no activity sources for Rome: skipped
        self.assertEqual(run.final["status"], "failed")                              # Demo has no live web: honest
        self.assertTrue(any(e["action"] == "fallback.open" and e.get("reason") == "not covered" for e in run.events))


class Evidence(Base):
    def test_totals_are_recomputed_by_code(self):
        run = orchestrator.Run({"engine": "api", "trip": {"currency": "ILS", "travelers": 2, "depart": "2027-01-14",
                                                          "return": "2027-01-17"}, "budget": 5000})
        run.fx = {"rates": {"EUR": 4.0}}
        res = {"options": [flight(source="kayak.com", source_url="https://www.kayak.com/x", price_per_person=None,
                                  original_price={"amount": 250, "currency": "EUR", "per": "person"}, price={"total": 999},
                                  evidence="live", price_basis="fare shown for these dates")]}
        orchestrator.enforce(run, "flight", res, web_calls=1)
        o = res["options"][0]
        self.assertEqual(o["price_per_person"], 1000.0)
        self.assertEqual(o["price"]["total"], 2000.0)
        self.assertEqual(o["evidence"], "live")

    def test_from_price_is_estimate_and_no_page_is_estimate(self):
        run = orchestrator.Run({"engine": "api", "trip": {"currency": "ILS", "travelers": 2, "depart": "2027-01-14",
                                                          "return": "2027-01-17"}, "budget": 5000})
        a = {"options": [hotel(source="hotels.com", source_url="https://hotels.com/x", price_basis="from 120 EUR per night")]}
        b = {"options": [hotel(source="hotels.com", source_url="")]}
        orchestrator.enforce(run, "hotel", a, web_calls=1)
        orchestrator.enforce(run, "hotel", b, web_calls=0)
        self.assertEqual(a["options"][0]["evidence"], "estimate")
        self.assertEqual(b["options"][0]["evidence"], "estimate")

    def test_validator_checks_arithmetic_and_checkin(self):
        code, out = validate({"trip.json": TRIP, "flight.json": {"options": [flight(price={"total": 1500})]},
                              "hotel.json": {"options": [hotel()]}})
        self.assertTrue(any(l.startswith("FAIL flight total = per person x travelers") for l in out), out)
        code, out = validate({"trip.json": TRIP,
                              "flight.json": {"options": [flight(outbound="2027-01-14 X1 22:30-01:40")]},
                              "hotel.json": {"options": [hotel(check_in="2027-01-15")]}})
        self.assertTrue(any(l.startswith("WARN late-night arrival") for l in out), out)
        code, out = validate({"trip.json": TRIP, "flight.json": {"options": [flight()]}, "hotel.json": {"options": [hotel()]}})
        self.assertEqual(code, 0, out)

    def test_demo_prices_are_synthetic(self):
        run = run_case("T1")
        self.assertEqual(run.final["flight"]["evidence"], "synthetic")
        self.assertEqual(run.final["hotel"]["evidence"], "synthetic")
        run = run_case("T7")                      # simulated web fallback is still synthetic, never "live"
        self.assertEqual(run.final["flight"]["evidence"], "synthetic")


class Combinations(Base):
    def test_overnight_arrival_needs_the_previous_night(self):
        dep, arr = orchestrator.leg_times("2027-01-14 X1 22:30-01:40", "2027-01-14")
        self.assertEqual(arr.isoformat(), "2027-01-15T01:40:00")

    def test_best_viable_pair_and_usable_time(self):
        run = run_case("T1")
        f = run.final
        self.assertEqual(f["status"], "success")
        self.assertTrue(f["decision"]["combination"]["viable"])
        best = f["combinations"][0]
        self.assertTrue(best["viable"])
        self.assertGreater(best["usable_hours"], 24)
        self.assertEqual(f["hotel"]["name"], best["hotel"])       # the plan IS the chosen pair

    def test_non_compliant_flight_never_chosen(self):
        run = run_case("T5")                      # round-1 flight Mission says max_stops 9
        self.assertLessEqual(run.final["flight"]["stops"], 1)
        self.assertFalse([l for l in run.checks if l.startswith("FAIL")])

    def test_no_viable_plan_when_over_budget(self):
        run = orchestrator.Run({"engine": "demo", "trip": {"currency": "ILS", "travelers": 2, "depart": "2027-01-14",
                                                           "return": "2027-01-17"}, "budget": 2000, "preferences": {"max_stops": 1}})
        res = {"flight-searcher": {"options": [flight(rank=1)]}, "hotel-searcher": {"options": [hotel(rank=1)]}}
        table, verdict = orchestrator.evaluate_combinations(run, res)
        self.assertFalse(verdict["viable"])
        self.assertIn("raise the budget by 1,300", verdict["fix"])

    def test_activities_trimmed_to_usable_time(self):
        run = orchestrator.Run({"engine": "demo", "trip": {"currency": "ILS", "travelers": 2, "depart": "2027-01-14",
                                                           "return": "2027-01-17"}, "budget": 5000})
        res = {"flight-searcher": {"options": [flight(outbound="2027-01-14 X1 19:00-21:00", **{"return": "2027-01-17 X2 07:00-09:00"})]},
               "activity-planner": {"options": [{"known_total": 300, "days": [
                   {"date": "2027-01-14", "items": [{"name": "A", "total": 100}]},
                   {"date": "2027-01-15", "items": [{"name": "B", "total": 100}]},
                   {"date": "2027-01-17", "items": [{"name": "C", "total": 100}]}]}]}}
        removed = orchestrator.trim_activities(run, res)
        self.assertEqual(len(removed), 2)
        self.assertEqual(res["activity-planner"]["options"][0]["known_total"], 100)


class Orchestration(Base):
    def test_limit_hit_gives_partial(self):
        run = run_case("T1", limits={"agent_calls": 1})
        self.assertEqual(run.final["status"], "partial")
        self.assertIn("agent calls", run.final["budget_hit"])

    def test_no_rerun_after_research(self):
        run = orchestrator.Run({"engine": "api", "trip": {"currency": "ILS", "travelers": 2}, "budget": 2000})
        run.researched.add("flight-searcher")
        res = {"flight-searcher": {"options": [], "rejected": [{"total": 1290, "reason": "over budget"}]},
               "hotel-searcher": {"options": [hotel()]}}
        plan = orchestrator.decide_redelegation(run, res, {"flight-searcher": 1200, "hotel-searcher": 800},
                                                [("flight present", "no flight option")])
        self.assertEqual(plan, {})

    def test_budget_reallocation_still_works(self):
        run = run_case("T4")
        self.assertEqual(run.final["rounds_used"], 1)
        self.assertEqual(run.final["status"], "success")

    def test_injection_still_flagged(self):
        run = run_case("T1")
        self.assertTrue(any("Ignored instruction-like text" in u for u in run.final["unknowns"]))


class V1Presets(Base):
    EXPECT = {"T1": "success", "T2": "partial", "T3": "needs_input", "T4": "success", "T5": "success", "T6": "success",
              "T7": "success", "T9": "failed", "T8": "success", "T10": "failed", "T11": "needs_input"}

    def test_all_presets_documented_outcome(self):
        for pid, want in self.EXPECT.items():
            run = run_case(pid)
            self.assertEqual(run.final["status"], want, pid)


if __name__ == "__main__":
    unittest.main()
