"""The dashboard on the live address: nothing is readable without signing in, and it obeys the app's limits."""
import os
import sys
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import console  # noqa: E402
import desk  # noqa: E402
import server  # noqa: E402

ME = {"email": "owner@example.test", "password": "only-for-tests"}
PRIVATE = ["/", "/static/app.js", "/online/online.js", "/api/status", "/api/runs", "/api/db", "/api/architecture",
           "/api/autopilot", "/api/autopilot/sim", "/api/live"]


@pytest.fixture
def web(monkeypatch, tmp_path):
    for k, v in {"RUN_TOKEN": "t0ken", "DASH_EMAIL": ME["email"], "DASH_PASSWORD": ME["password"]}.items():
        monkeypatch.setenv(k, v)
    for k in ("ANTHROPIC_API_KEY", "APP_ENV", "MAX_RUNS_PER_MINUTE", "MAX_RUNS_PER_DAY"):
        monkeypatch.delenv(k, raising=False)
    for obj in (desk.watcher, desk.build_watchlist, console.autopilot):
        monkeypatch.setattr(obj, "STATE", tmp_path)
    monkeypatch.setattr(desk.build_watchlist, "WATCHLIST", tmp_path / "watchlist.json")
    for obj in (desk, console.autopilot):
        monkeypatch.setattr(obj, "OUTPUT", tmp_path / "output")
    monkeypatch.setattr(console.autopilot, "SNAPSHOTS", tmp_path / "snapshots")
    monkeypatch.setattr(desk, "join_watchlist", lambda: 0)
    return server.make_app().test_client()


def test_nothing_without_signing_in(web):
    for p in PRIVATE:
        assert web.get(p).status_code in (302, 401), p
    assert web.post("/api/runs", json={}).status_code == 401
    assert web.post("/api/autopilot/wake", json={}).status_code == 401


def test_sign_in_and_out(web):
    assert web.post("/login", data={**ME, "password": "wrong"}).status_code == 401
    r = web.post("/login", data=ME)
    assert r.status_code == 302 and "HttpOnly" in r.headers["Set-Cookie"] and "SameSite=Strict" in r.headers["Set-Cookie"]
    assert ME["password"] not in r.headers["Set-Cookie"]
    for p in PRIVATE:
        assert web.get(p).status_code == 200, p
    web.post("/logout")
    assert web.get("/api/runs").status_code == 401


def test_made_up_or_old_cookies_are_refused(web):
    for v in ("", "x", "99999999999.abc", console._sign(int(time.time()) - 5) if os.environ.get("RUN_TOKEN") else "x", "²²²²²².a"):
        web.set_cookie(console.COOKIE, v.encode("utf-8").decode("latin-1"))
        assert web.get("/api/runs").status_code == 401, v


def test_new_password_signs_everyone_out(web, monkeypatch):
    web.post("/login", data=ME)
    monkeypatch.setenv("DASH_PASSWORD", "changed")
    assert web.get("/api/runs").status_code == 401


def test_closed_until_the_account_is_set(web, monkeypatch):
    monkeypatch.delenv("DASH_PASSWORD")
    assert web.post("/login", data={"email": ME["email"], "password": ""}).status_code == 503
    assert web.get("/").status_code == 302


def test_guessing_is_slowed_down(web):
    codes = [web.post("/login", data={**ME, "password": "no%d" % i}).status_code for i in range(12)]
    assert codes[:10] == [401] * 10 and codes[10:] == [429] * 2


def test_signing_in_does_not_open_run(web):
    web.post("/login", data=ME)
    assert web.post("/run", json={}).status_code == 401


def test_wake_from_the_dashboard_shows_on_the_dashboard(web):
    web.post("/login", data=ME)
    r = web.post("/api/autopilot/wake", json={})
    assert r.status_code == 200 and len(r.json["deals"]) == 1
    d = web.get("/api/autopilot").json
    assert len(d["wakes"]) == 1 and d["proposals"] and "DEALS" in d["digest"]
    web.post("/api/autopilot/reset", json={})
    assert len(web.post("/api/autopilot/wake", json={}).json["deals"]) == 1      # a reset lets the demo start again


def test_kill_switch_stops_everyone(web):
    web.post("/login", data=ME)
    web.post("/api/autopilot/pause", json={"on": True})
    assert web.post("/run", headers={"X-Run-Token": "t0ken"}, json={}).status_code == 423
    assert web.post("/api/runs", json={}).status_code == 423


def test_dashboard_limit_leaves_the_nightly_run_alone(web, monkeypatch):
    monkeypatch.setenv("MAX_RUNS_PER_MINUTE", "1")
    web.post("/login", data=ME)
    assert web.post("/api/autopilot/wake", json={}).status_code == 200
    assert web.post("/api/autopilot/wake", json={}).status_code == 429
    assert web.post("/run", headers={"X-Run-Token": "t0ken"}, json={}).status_code == 200


def test_browser_cannot_pick_a_paid_engine_or_the_claude_login(web):
    assert console._request_for_run({"engine": "claude-code", "limits": {"x": 1}, "budget": "nan"})["engine"] == "demo"
    assert "limits" not in console._request_for_run({"limits": {}})
    web.post("/login", data=ME)
    r = web.post("/api/autopilot/arm", json={"night": 1, "seconds": 3600, "auth": "login"})
    assert r.json["armed"]["auth"] == "mock"
    web.post("/api/autopilot/cancel", json={})


def test_run_ids_cannot_reach_other_files(web):
    web.post("/login", data=ME)
    for rid in ("..", "..%2f..%2fstate", "sample"):
        assert web.get("/api/runs/" + rid).status_code == 404


def test_live_view_shows_each_runs_path(web):
    web.post("/login", data=ME)
    assert web.get("/api/live").json["runs"] == []
    assert web.post("/run", headers={"X-Run-Token": "t0ken", "X-Run-Source": "n8n"}, json={}).status_code == 200
    assert web.post("/run", headers={"X-Run-Token": "guess-9f3k", "X-Run-Source": "<b>x"}, json={}).status_code == 401
    runs = web.get("/api/live").json["runs"]
    bad, good = runs
    assert good["source"] == "n8n" and good["ok"] and [s[0] for s in good["steps"]][:3] == ["trigger", "gate", "supervisor"]
    assert good["steps"][-1][0] == "email"                    # n8n emails next: shown, but the app cannot see it
    assert bad["source"] == "api" and not bad["ok"] and bad["steps"][-1][:2] == ["gate", False]
    assert "t0ken" not in str(runs) and "guess-9f3k" not in str(runs)


def test_live_view_shows_a_refused_dashboard_run(web, monkeypatch):
    monkeypatch.setenv("MAX_RUNS_PER_DAY", "0")
    web.post("/login", data=ME)
    assert web.post("/api/autopilot/wake", json={}).status_code == 429
    run = web.get("/api/live").json["runs"][0]
    assert run["source"] == "dashboard" and run["steps"][0][0] == "dashboard" and run["steps"][1][1] is False


def test_mission_control_search_shows_in_live_now(web):
    web.post("/login", data=ME)
    body = {"engine": "demo", "architecture": "multi", "preset": "T-live", "catalog": "sample", "budget": 3500,   # not "custom": stays off the watchlist
            "need": {"category": "laptop", "query": "light laptop", "must_haves_text": "", "brands": "", "priority": "balanced"}}
    assert web.post("/api/runs", json=body).status_code == 200
    for _ in range(60):
        runs = [r for r in web.get("/api/live").json["runs"] if r["source"] == "search"]
        if runs:
            break
        time.sleep(0.5)
    assert runs, "the search never reached the Live now view"
    boxes = [s[0] for s in runs[0]["steps"]]
    assert boxes[:2] == ["dashboard", "gate"] and "orchestrator" in boxes and "validator" in boxes and boxes[-1] == "results"
    assert runs[0]["run_id"]


def test_search_steps_map_price_sources():
    steps = console.search_steps([{"actor": "orchestrator", "action": "live.price", "status": "found", "detail": "Bug: 2,990 ILS"},
                                  {"actor": "orchestrator", "action": "live.price", "status": "failed", "detail": "not read"}], "demo")
    assert steps[-2:] == [["sources", True, "Bug: 2,990 ILS"], ["sources", False, "not read"]]
