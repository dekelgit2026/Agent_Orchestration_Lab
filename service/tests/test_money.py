"""The three $ limits of Claude API searches. A fake Claude that always spends as much as it is allowed: no key, no cost."""
import json
import threading
import time
from types import SimpleNamespace as NS

import pytest
from test_console import ME, console, server, web  # noqa: F401

engines, orchestrator = console.engines, console.orchestrator
BODY = {"engine": "api", "preset": "S1", "need": {"category": "headphones", "query": "headphones"}, "budget": 900, "currency": "ILS"}


class Greedy:
    """Fills every answer to the limit and keeps asking for tools."""
    calls = []
    block = True

    def __init__(self, **kw):
        self.messages = NS(create=self.create)
        self.beta = NS(messages=NS(create=lambda **k: pytest.fail("the fallback may switch to a more expensive model")))

    def create(self, **kw):
        n_in = len(json.dumps([kw["system"], kw["messages"]], default=str)) // 3
        Greedy.calls.append((kw["model"], kw["max_tokens"]))
        time.sleep(0.01)
        use = [NS(type="tool_use", id="t%d" % len(Greedy.calls), name=kw["tools"][0]["name"], input={})] if kw.get("tools") else []
        return NS(content=use or [NS(type="text", text="{broken")], stop_reason="tool_use" if use else "end_turn", model=kw["model"],
                  usage=NS(input_tokens=n_in, output_tokens=kw["max_tokens"]))


@pytest.fixture
def paid(web, monkeypatch, tmp_path):  # noqa: F811
    import anthropic
    monkeypatch.setenv("ANTHROPIC_API_KEY", "not-a-real-key")
    for k in ("COST_PER_RUN_TARGET", "COST_PER_RUN_MAX", "COST_PER_DAY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(anthropic, "Anthropic", Greedy)
    monkeypatch.setattr(orchestrator, "RUNS", tmp_path / "runs")
    Greedy.calls = []
    web.post("/login", data=ME)
    return web


def finish(web, r):  # noqa: F811
    assert r.status_code == 200, r.json
    for _ in range(600):
        d = web.get("/api/runs/" + r.json["id"]).json
        if d["final"]:
            return d
        time.sleep(0.05)
    pytest.fail("the search did not finish")


def test_api_needs_a_key(web):  # noqa: F811
    web.post("/login", data=ME)
    assert web.get("/api/status").json["engines"]["api"]["available"] is False
    assert web.post("/api/runs", json=BODY).status_code == 400


@pytest.mark.parametrize("arch", ["multi", "solo"])
def test_one_search_never_passes_its_maximum(paid, arch):
    assert paid.get("/api/status").json["engines"]["api"]["available"] is True
    d = finish(paid, paid.post("/api/runs", json={**BODY, "architecture": arch, "limits": {"cost_usd": 99}}))
    assert d["request"]["limits"] == {"cost_usd": 0.18, "cost_target_usd": 0.08}      # the browser cannot raise it
    assert Greedy.calls and 0 < d["metrics"]["cost_usd"] <= 0.18


def test_many_searches_together_never_pass_the_day(paid, monkeypatch):
    monkeypatch.setenv("MAX_RUNS_PER_MINUTE", "50")
    monkeypatch.setenv("MAX_RUNS_PER_DAY", "50")
    codes = []
    for _ in range(40):
        r = paid.post("/api/runs", json={**BODY, "architecture": "solo"})
        codes.append(r.status_code)
        if r.status_code == 200 and len(codes) % 3 == 0:
            finish(paid, r)
        if r.status_code == 429:
            break
    time.sleep(1)
    assert codes[-1] == 429 and engines.DAY.spent <= 0.70 and engines.DAY.spent > 0.5
    assert paid.post("/api/runs", json={**BODY, "engine": "demo"}).status_code == 200        # free searches still work


def test_the_day_survives_a_restart(paid):
    engines.DAY.settle(0, 0.69)
    paid.get("/api/status")
    cookie = paid.get_cookie(console.SPEND_COOKIE).value
    again = server.make_app().test_client()                  # the app slept: its memory is empty
    again.post("/login", data=ME)
    assert engines.DAY.spent == 0
    again.set_cookie(console.SPEND_COOKIE, cookie.replace(".6900.", ".0001."))
    again.get("/api/status")
    assert engines.DAY.spent == 0                            # a changed cookie is ignored
    again.set_cookie(console.SPEND_COOKIE, cookie)
    assert again.post("/api/runs", json=BODY).status_code == 429
    assert again.get("/api/status").headers["X-Spent-Today"] == "0.69 of 0.70"


def test_a_new_day_starts_at_zero(monkeypatch):
    w = engines.Wallet(0.7, daily=True)
    w.settle(0, 0.7)
    assert w.left() <= 0
    monkeypatch.setattr(engines.Wallet, "today", staticmethod(lambda: "2099-01-01"))
    assert w.left() == 0.7


def test_agents_at_the_same_time_share_one_limit():
    day = engines.Wallet(0.10)
    runs, got = [engines.Wallet(0.18, parent=day) for _ in range(8)], []
    ts = [threading.Thread(target=lambda w=w: got.append(w.hold(0.03))) for w in runs]
    [t.start() for t in ts], [t.join() for t in ts]
    assert got.count(True) == 3 and day.held <= 0.10


def test_above_the_target_nothing_optional_starts():
    seen = []
    run = NS(limits={"cost_target_usd": 0.08}, wallet=NS(spent=0.081), metrics={}, emit=lambda *a, **k: seen.append(k["detail"]))
    assert orchestrator._over_target(run, "more research") and "more research skipped" in seen[0]
    run.wallet.spent = 0.079
    assert not orchestrator._over_target(run, "more research")


def test_long_haiku_prompts_cost_five_times_more():
    assert engines.call_cost("claude-haiku-5-5", 100_000, 0) == pytest.approx(0.01)
    assert engines.call_cost("claude-haiku-5-5", 200_000, 0) == pytest.approx(0.10)


def test_a_timeout_counts_as_the_worst_case(paid, monkeypatch):
    def slow(self, **kw):
        raise TimeoutError
    monkeypatch.setattr(Greedy, "create", slow)
    d = finish(paid, paid.post("/api/runs", json=BODY))
    assert 0 < d["metrics"]["cost_usd"] <= 0.18


def test_the_short_note_is_paid_from_the_day_too(paid, monkeypatch):
    r = paid.post("/api/autopilot/wake", json={})
    assert r.status_code == 200 and 0 < engines.DAY.spent < 0.001
