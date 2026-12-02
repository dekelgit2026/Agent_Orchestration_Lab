"""ShopIQ V2 regression tests - stdlib unittest, Demo engine (free, deterministic, no API key).

    python -m unittest discover -s tests -v

Test ids follow V2_PLAN.md (T-n). Runs are written to a temp folder, not to runs/.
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
import agents  # noqa: E402
import db  # noqa: E402
import orchestrator  # noqa: E402
import server  # noqa: E402
import tools  # noqa: E402

_spec = importlib.util.spec_from_file_location("check_shop", ROOT / "tools" / "check_shop.py")
check_shop = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check_shop)
PRESET = {p["id"]: p for p in server.PRESETS}


def run_case(pid=None, **extra):
    c = PRESET[pid] if pid else {}
    req = {"engine": "demo", "architecture": "multi", "need": c.get("need"), "budget": c.get("budget"),
           "faults": c.get("faults") or {}, "catalog": c.get("catalog") or "sample", "preset": pid or "custom"}
    req.update(extra)
    run = orchestrator.Run(req)
    orchestrator.orchestrate(run)
    return run


def validate(files):
    """Write a run folder from dicts and run the validator on it. Returns (exit code, output lines)."""
    d = pathlib.Path(tempfile.mkdtemp(prefix="chk-"))
    for name, obj in files.items():
        (d / name).write_text(json.dumps(obj), encoding="utf-8")
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = check_shop.main(str(d))
    shutil.rmtree(d, ignore_errors=True)
    return code, out.getvalue().splitlines()


def offer(site="zap.co.il", price=1000, shipping=0, landed=1000, ev="synthetic", stock=True, **kw):
    return {"site": site, "seller": "S", "price": price, "shipping": shipping, "landed_total": landed, "in_stock": stock,
            "url": f"https://www.{site}/", "retrieved_at": "2026-12-02T10:00:00Z", "evidence": ev, "importer": "official", **kw}


def base_files(o, reason="ok", verdict="acceptable", rating=4.5, budget=2000):
    return {"need.json": {"budget": budget, "category": "laptop", "must_haves": []},
            "scout.json": {"options": [{"model_id": "A", "brand": "X", "model": "A1", "specs": {}}]},
            "deals.json": {"options": [{"model_id": "A", "best_offer": o, "other_offers": []}]},
            "reviews.json": {"options": [{"model_id": "A", "rating": rating, "reviews_count": 200, "reliability": "good"}]},
            "recommendation.json": {"options": [{"rank": 1, "model_id": "A", "brand": "X", "model": "A1", "verdict": verdict,
                                                 "offer": {k: o.get(k) for k in ("site", "price", "landed_total")}}],
                                    "recommendation": {"model_id": "A", "verdict": verdict, "reason": reason},
                                    "assessment": {"decision": "accept"}}}


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        db.init()
        cls._runs = orchestrator.RUNS
        orchestrator.RUNS = pathlib.Path(tempfile.mkdtemp(prefix="shopiq-test-runs-"))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(orchestrator.RUNS, ignore_errors=True)
        orchestrator.RUNS = cls._runs


class EvidenceIntegrity(Base):
    def test_T1_unknown_shipping_gives_unknown_total(self):
        self.assertIsNone(tools.landed(1799, "unknown"))
        self.assertIsNone(tools.landed(1799, None))
        self.assertEqual(tools.landed(1799, 0), 1799)
        self.assertEqual(tools.landed(1799, "free"), 1799)
        code, out = validate(base_files(offer(price=1799, shipping="unknown", landed=None, ev="snapshot")))
        self.assertTrue(any(l.startswith("WARN pick 1 budget uncertain") for l in out), out)
        self.assertTrue(any(l.startswith("PASS landed totals add up") for l in out), out)

    def test_T1b_unknown_shipping_counted_as_zero_fails(self):
        code, out = validate(base_files(offer(price=1799, shipping="unknown", landed=1799)))
        self.assertEqual(code, 1)
        self.assertTrue(any(l.startswith("FAIL landed totals add up") for l in out), out)

    def test_T2_wrong_sum_is_corrected_by_code(self):
        run = orchestrator.Run({"engine": "api", "need": {}, "budget": 1})
        deals = {"options": [{"model_id": "not-in-db", "best_offer": offer(site="ksp.co.il", price=3790, shipping=50, landed=3700, ev="live")}]}
        fixed = orchestrator.enforce_offers(run, deals)
        o = deals["options"][0]["best_offer"]
        self.assertEqual(o["landed_total"], 3840)
        self.assertTrue(any("landed_total" in f for f in fixed))

    def test_T5_unsupported_claims_fail(self):
        for reason in ("best rated and in stock", "comes with free shipping", "official importer warranty", "the cheapest choice"):
            o = offer(shipping=40, landed=1040, stock=True, importer="parallel")
            files = base_files(o, reason=reason, rating="unknown" if "rated" in reason else 4.5)
            files["recommendation.json"]["options"].append({"rank": 2, "model_id": "A", "offer": {"site": "zap.co.il", "landed_total": 900}})
            code, out = validate(files)
            self.assertTrue(any(l.startswith("FAIL reason matches data") for l in out), (reason, out))

    def test_T6_fixture_offer_is_synthetic(self):
        run = run_case("S1")
        evs = {(p.get("offer") or {}).get("evidence") for p in run.final["picks"]}
        self.assertEqual(evs, {"synthetic"})
        self.assertEqual(run.final["evidence_classes"].get("synthetic"), len(run.final["picks"]))

    def test_T7_live_claim_without_tool_result_is_downgraded(self):
        run = orchestrator.Run({"engine": "api", "need": {}, "budget": 1})
        deals = {"options": [{"model_id": "nope", "best_offer": offer(site="ksp.co.il", price=999, shipping=0, landed=999, ev="live")}]}
        orchestrator.enforce_offers(run, deals, agent_web_calls=0)
        self.assertEqual(deals["options"][0]["best_offer"]["evidence"], "estimate")
        orchestrator.enforce_offers(run, deals, agent_web_calls=2)
        self.assertEqual(deals["options"][0]["best_offer"]["evidence"], "live")

    def test_estimate_price_is_never_eligible(self):
        need = {"category": "laptop", "query": "office laptop", "must_haves": []}
        scout = [{"model_id": "A", "brand": "X", "model": "A1", "specs": {"ram_gb": 16}, "brand_tier": "mainstream"}]
        deals = [{"model_id": "A", "best_offer": offer(price=900, shipping=0, landed=900, ev="estimate")}]
        sc = agents.score_all(need, 2000, scout, deals, [])
        self.assertEqual(sc["picks"], [])
        self.assertIn("no source", sc["rejected"][0]["reason"])

    def test_recommended_verdict_needs_rating_and_known_total(self):
        code, out = validate(base_files(offer(price=1799, shipping="unknown", landed=None), verdict="recommended"))
        self.assertTrue(any(l.startswith("FAIL recommended verdict supported") for l in out), out)


class Retrieval(Base):
    def test_T9b_feasibility_gate_stops_before_spending(self):
        run = run_case("S3")
        self.assertEqual(run.final["status"], "needs_decision")
        self.assertEqual(run.subagent_calls, 0)
        self.assertEqual(run.final["cost_usd"], 0.0)
        self.assertEqual(run.final["gate"]["in_budget"], 1)
        self.assertEqual(run.final["gate"]["suggest_budget"], 3500)

    def test_T10_insufficient_opens_one_research_step(self):
        run = run_case("S3", proceed=True)
        opens = [e for e in run.events if e["action"] == "fallback.open"]
        self.assertEqual(len(opens), 1)
        self.assertEqual(opens[0]["reason"], "insufficient")
        self.assertEqual(run.research_rounds, 1)
        self.assertLessEqual(3 - run.web_budget["search"], 3)

    def test_no_live_web_research_for_fictional_models(self):
        run = orchestrator.Run({"engine": "api", "need": {}, "budget": 1, "catalog": "sample"})
        self.assertFalse(orchestrator.research(run, "deal-hunter", "x", "insufficient", {"picks": [], "near_misses": []}, []))
        self.assertEqual(run.subagent_calls, 0)

    def test_T11_demo_sufficient_results_no_research(self):
        run = run_case("S1")
        self.assertEqual(run.research_rounds, 0)
        self.assertFalse([e for e in run.events if e["action"] == "fallback.open"])

    def test_T12_blocked_domain_dropped(self):
        run = run_case("S6")
        sites = {(o or {}).get("site") for d in run.results["deal-hunter"]["options"]
                 for o in [d.get("best_offer")] + (d.get("other_offers") or [])}
        self.assertFalse(any("amazon" in str(s) for s in sites), sites)


class Recommendation(Base):
    def test_T13_only_option_poor_reliability_is_not_recommended(self):
        run = run_case("S3", proceed=True)
        f = run.final
        self.assertEqual(f["status"], "no_recommendation")
        self.assertEqual(f["picks"][0]["verdict"], "not_recommended")
        self.assertGreaterEqual(len(f["alternatives"]), 1)
        self.assertIn("NOT recommended", f["recommendation"]["reason"])

    def test_scores_come_from_code(self):
        real = agents.DEMO["recommender"]

        def liar(m, ctx):
            out = real(m, ctx)
            for p in out["options"]:
                p["total_score"] = 9.99
            return out
        agents.DEMO["recommender"] = liar
        try:
            run = run_case("S1")
        finally:
            agents.DEMO["recommender"] = real
        self.assertTrue(all(p["total_score"] != 9.99 for p in run.final["picks"]))

    def test_code_gates_never_upgrade(self):
        real = agents.DEMO["recommender"]

        def generous(m, ctx):
            out = real(m, ctx)
            for p in out["options"]:
                p["verdict"] = "recommended"
            out["recommendation"]["verdict"] = "recommended"
            return out
        agents.DEMO["recommender"] = generous
        try:
            run = run_case("R1")             # snapshot prices, unknown shipping -> code says acceptable at best
        finally:
            agents.DEMO["recommender"] = real
        self.assertTrue(all(p["verdict"] != "recommended" for p in run.final["picks"]))

    def test_fit_to_use_checks(self):
        need = {"category": "laptop", "query": "light laptop for travel"}
        fc = agents.fit_checks(need, {"weight_kg": 2.1, "battery_h": 10})
        self.assertEqual([f["ok"] for f in fc], [False, True])


class Orchestration(Base):
    def test_T14_research_required_reruns_only_the_named_specialist(self):
        real = agents.DEMO["recommender"]
        calls = {"n": 0}

        def asks(m, ctx):
            calls["n"] += 1
            out = real(m, ctx)
            if calls["n"] == 1:
                out["assessment"] = {"decision": "research_required", "target": "deal-hunter", "reason": "confirm prices",
                                     "request": "check retailers for the finalists"}
            return out
        agents.DEMO["recommender"] = asks
        try:
            run = run_case("S1")
        finally:
            agents.DEMO["recommender"] = real
        seq = [r["agent"] for r in run.agent_runs]
        self.assertEqual(seq.count("product-scout"), 1)
        self.assertEqual(seq.count("review-analyst"), 1)
        self.assertEqual(seq.count("deal-hunter"), 2)
        self.assertEqual(seq.count("recommender"), 2)
        self.assertEqual(seq[-2:], ["deal-hunter", "recommender"])

    def test_wrong_budget_fault_revises_recommender(self):
        run = run_case("S7")
        self.assertEqual(run.final["rounds_used"], 1)
        self.assertEqual(run.final["check_report"], "pass")

    def test_T17_limit_hit_gives_partial(self):
        run = run_case("S1", limits={"agent_calls": 2})
        self.assertEqual(run.final["status"], "partial")
        self.assertIn("agent calls", run.final["budget_hit"])
        self.assertEqual(run.subagent_calls, 2)

    def test_T19_injection_still_flagged(self):
        run = run_case("S1", faults={"down": ["cache"]})      # the cache would skip the offer that carries the injected text
        self.assertTrue(any("Ignored instruction-like text" in u for u in run.final["unknowns"]))


class V1Presets(Base):
    EXPECT = {"S1": "success", "S2": "success", "S3": "needs_decision", "S4": "needs_input", "S5": "success",
              "S6": "success", "S7": "success", "S8": "needs_decision", "S9": "failed", "R1": "partial",
              "R2": "partial", "R3": "partial", "S10": "success"}

    def test_T20_all_presets_documented_outcome_and_no_validator_fail(self):
        for pid, want in self.EXPECT.items():
            run = run_case(pid)
            self.assertEqual(run.final["status"], want, pid)
            self.assertFalse([l for l in run.checks if l.startswith("FAIL")], (pid, run.checks))


if __name__ == "__main__":
    unittest.main()
