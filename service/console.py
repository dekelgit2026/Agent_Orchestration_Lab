"""ShopIQ's own dashboard on the live address, behind a sign-in page.

  /            the dashboard (sign in first)        /login, /logout    the sign-in page
  /api/...     the same data calls the local console uses, all behind the sign-in

Who may sign in: DASH_EMAIL + DASH_PASSWORD, typed into Render's Environment page. Never in the code or in git.
Not set -> nobody can sign in. This sign-in does not open /run: n8n still needs RUN_TOKEN.

Online, only what works without a laptop is switched on: the Demo engine, the Mock scheduler and, when ANTHROPIC_API_KEY
is set in Render, the Claude API engine. The Claude login stays off. "Run the Deal Watcher now" is the same run n8n starts.

Money (Claude API only): COST_PER_RUN_TARGET (nothing optional starts above it), COST_PER_RUN_MAX and COST_PER_DAY (hard:
each model call reserves its worst case first). Days are UTC. The app's memory is erased when it sleeps, so the day's total
is also kept in a signed cookie in the owner's browser and read back after a restart.
"""
import hashlib
import hmac
import importlib.util
import os
import re
import sys
import threading
import time

from flask import Blueprint, jsonify, redirect, request, send_from_directory

import desk

STATIC = desk.SHOPIQ / "app" / "static"
ONLINE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "online")
COOKIE, HOURS = "shopiq_session", 12
MAX_FAILED = 10                      # wrong passwords per minute, everyone together
SPEND_COOKIE = "shopiq_spend"


def _shopiq_server():
    """ShopIQ's local console module: we reuse its presets and run readers, not its web server.
    Loading it reads shopiq-agents/.env and changes the import path; both are put back."""
    env, path = dict(os.environ), list(sys.path)
    try:
        spec = importlib.util.spec_from_file_location("shopiq_console", desk.SHOPIQ / "app" / "server.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        os.environ.clear()
        os.environ.update(env)
        sys.path[:] = path


local = _shopiq_server()
autopilot, orchestrator = local.autopilot, local.orchestrator
engines = orchestrator.engines
_mock_launch = autopilot.mock_launch


def _mock_alone(night, pause, emit):
    with desk._lock:                 # the mock swaps the watcher's memory for a sandbox: never during a real run
        _mock_launch(night, pause, emit)


autopilot.mock_launch = _mock_alone


def _account():
    return os.environ.get("DASH_EMAIL", "").strip().lower(), os.environ.get("DASH_PASSWORD", "")


def _sign(expires):
    email, password = _account()     # changing the password or the token signs everyone out
    key = hashlib.sha256("\0".join([os.environ.get("RUN_TOKEN", ""), email, password]).encode()).digest()
    return "%d.%s" % (expires, hmac.new(key, b"dashboard:%d" % expires, hashlib.sha256).hexdigest())


def _dollars(name, default):
    try:
        v = float(os.environ.get(name, default))
        return v if 0 <= v < 1000 else default
    except ValueError:
        return default


def money():
    return {"target": _dollars("COST_PER_RUN_TARGET", 0.08), "max": _dollars("COST_PER_RUN_MAX", 0.18),
            "day": _dollars("COST_PER_DAY", 0.70)}


def _engines():
    m, key = money(), bool(os.environ.get("ANTHROPIC_API_KEY", "").strip())
    note = ("Real Claude agents, paid with your API key. Target $%.2f a search, never more than $%.2f. Daily limit $%.2f."
            % (m["target"], m["max"], m["day"])) if key else "Add ANTHROPIC_API_KEY on Render's Environment page to switch this on."
    return {"demo": {"available": True, "note": "Scripted agents on made-up shop data. Free."},
            "claude-code": {"available": False, "note": "Only on your computer: it uses your Claude login."},
            "api": {"available": key, "note": note}}


def _spend_note(day, units):
    """The day's total as a signed text: '2026-12-16.1234.<signature>' = $0.1234."""
    key = hashlib.sha256(("spend\0" + os.environ.get("RUN_TOKEN", "")).encode()).digest()
    return "%s.%d.%s" % (day, units, hmac.new(key, b"%s.%d" % (day.encode(), units), hashlib.sha256).hexdigest())


def _same(a, b):
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


AGENT_NAMES = {"product-scout": "scout", "deal-hunter": "deal agent", "review-analyst": "review agent"}


def search_steps(events, engine):
    """A search's events -> Live now steps [box, ok, text]. Same mapping as arch.js (liveStepOf)."""
    out = [["dashboard", True, f"search started in Mission Control ({engine} engine)"], ["gate", True, "signed in, within the run limits"]]
    for e in events:
        a, k = e.get("actor"), e.get("action")
        if a == "orchestrator" and k == "delegate":
            step = ["orchestrator", True, f"hands the work to the {AGENT_NAMES.get(e.get('agent'), e.get('agent'))}"]
        elif a in AGENT_NAMES and k == "result":
            step = ["agents", True, f"{AGENT_NAMES[a]} finished"]
        elif a == "recommender" and k == "result":
            step = ["engine", True, f"recommender judged the picks ({engine})"]
        elif a == "orchestrator" and k == "stores.carry":
            step = ["sources", e.get("status") not in ("failed", "blocked"), str(e.get("detail") or "")[:120]]
        elif a == "orchestrator" and k == "live.price":
            step = ["sources", e.get("status") != "failed", str(e.get("detail") or "")[:120]]
        elif a == "orchestrator" and k == "gate.ask":
            step = ["gate", False, "stopped: needs your decision (" + str(e.get("detail") or "")[:90] + ")"]
        elif a == "validator" and k == "check_shop":
            step = ["validator", bool(e.get("passed")), "validator " + ("passed" if e.get("passed") else "found problems")]
        elif a == "orchestrator" and k == "finish":
            step = ["results", e.get("status") in ("success", "partial"), f"finished: {e.get('status')}"]
        else:
            continue
        if out[-1][:2] != step[:2] or step[0] == "sources":
            out.append(step)
    return out if len(out) <= 40 else out[:39] + [out[-1]]          # long runs keep their last step (the result)


def _request_for_run(body):
    """Only known fields, short texts, the Demo or Claude API engine, and our own $ limits. Nothing else can be chosen."""
    need = body.get("need") if isinstance(body.get("need"), dict) else {}
    faults = body.get("faults") if isinstance(body.get("faults"), dict) else {}
    down = faults.get("down") if isinstance(faults.get("down"), list) else []
    text = lambda d, k, n: str(d.get(k) or "")[:n]
    try:
        budget = max(0.0, min(float(body.get("budget") or 0), 1e7))
    except (TypeError, ValueError):
        budget = 0.0
    budget = budget if budget == budget else 0.0
    m, api = money(), body.get("engine") == "api"
    return {"engine": "api" if api else "demo", **({"limits": {"cost_usd": m["max"], "cost_target_usd": m["target"]}} if api else {}),
            "architecture": "solo" if body.get("architecture") == "solo" else "multi",
            "preset": text(body, "preset", 10) or "custom",
            "need": {"category": text(need, "category", 40), "query": text(need, "query", 300),
                     "must_haves_text": text(need, "must_haves_text", 300), "brands": text(need, "brands", 100),
                     "priority": text(need, "priority", 20) or "balanced", "notes": ""},
            "budget": int(budget) if budget == int(budget) else budget, "currency": text(body, "currency", 5) or "ILS",
            "catalog": "real" if body.get("catalog") == "real" else "sample", "proceed": bool(body.get("proceed")),
            **({"sources": [x for x in body["sources"] if x in local.stores.SOURCES][:10]} if isinstance(body.get("sources"), list) else {}),
            "faults": {"down": [d for d in ("zap", "retailers", "reviews", "web", "cache") if d in down],
                       "wrong_budget": bool(faults.get("wrong_budget"))}}


def blueprint(control):
    """control: the app's own limits and pause switch (see make_app in server.py)."""
    bp = Blueprint("console", __name__)
    failed = []
    day = engines.DAY = engines.Wallet(money()["day"], daily=True)
    orchestrator.COST_ESTIMATE["api"] = "about $0.03-0.14 (stops at $%.2f)" % money()["max"]

    def remember_spend():
        """After a restart the app has forgotten today's total: take it back from the owner's browser."""
        raw = request.cookies.get(SPEND_COOKIE, "")
        d, _, rest = raw.partition(".")
        n = rest.split(".")[0]
        if d == day.today() and n.isascii() and n.isdigit() and len(n) < 9 and _same(raw, _spend_note(d, int(n))):
            with day.lock:
                day.left()
                day.spent = max(day.spent, int(n) / 1e4)

    def signed_in():
        email, password = _account()
        raw = request.cookies.get(COOKIE, "")
        exp = raw.split(".")[0]
        if not (email and password and exp.isascii() and exp.isdigit() and len(exp) < 12):
            return False
        return int(exp) > time.time() and _same(raw, _sign(int(exp)))

    @bp.before_request
    def guard():
        if request.endpoint in ("console.login", "console.login_post"):
            return None
        if signed_in():
            remember_spend()
            return None
        if request.path.startswith("/api/"):
            return jsonify(error="signed out"), 401
        return redirect("/login")

    @bp.after_request
    def headers(r):
        r.headers["Cache-Control"] = "no-store"
        r.headers["X-Frame-Options"] = "DENY"
        r.headers["X-Content-Type-Options"] = "nosniff"
        r.headers["Referrer-Policy"] = "same-origin"
        if signed_in():
            day.left()                                 # starts a new day at zero
            units = int(day.spent * 1e4 + 0.9999)
            r.headers["X-Spent-Today"] = "%.2f of %.2f" % (units / 1e4, day.cap)
            if units:
                r.set_cookie(SPEND_COOKIE, _spend_note(day.today(), units), max_age=172800, httponly=True, samesite="Strict",
                             secure=os.environ.get("APP_ENV") == "prod")
        return r

    def page(message="", code=200):
        with open(os.path.join(ONLINE, "login.html"), encoding="utf-8") as f:
            return f.read().replace("{{message}}", message), code      # message is always one of our own texts

    # ---------------- sign in
    @bp.get("/login")
    def login():
        if not all(_account()):
            return page("Sign-in is not set up yet. Add DASH_EMAIL and DASH_PASSWORD on the app's Environment page in Render.", 503)
        return redirect("/") if signed_in() else page()

    @bp.post("/login")
    def login_post():
        email, password = _account()
        if not (email and password):
            return login()
        now = time.time()
        failed[:] = [t for t in failed if now - t < 60]
        if len(failed) >= MAX_FAILED:
            return page("Too many wrong tries. Wait a minute and try again.", 429)
        ok = _same(request.form.get("email", "").strip().lower(), email) & _same(request.form.get("password", ""), password)
        if not ok:
            failed.append(now)
            return page("Wrong email or password.", 401)
        r = redirect("/")
        r.set_cookie(COOKIE, _sign(int(now) + HOURS * 3600), max_age=HOURS * 3600, httponly=True, samesite="Strict",
                     secure=os.environ.get("APP_ENV") == "prod")
        return r

    @bp.post("/logout")
    def logout():
        r = redirect("/login")
        r.delete_cookie(COOKIE)
        return r

    # ---------------- screens
    @bp.get("/")
    def home():
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        html = html.replace("</head>", '<link rel="stylesheet" href="/online/online.css">\n</head>')
        return html.replace("</body>", '<script src="/online/online.js"></script>\n</body>')

    @bp.get("/static/<path:name>")
    def static_file(name):
        return send_from_directory(STATIC, name)

    @bp.get("/online/<any('online.css','online.js'):name>")
    def online_file(name):
        return send_from_directory(ONLINE, name)

    # ---------------- data
    @bp.get("/api/status")
    def status():
        desk.ready()
        return jsonify(engines=_engines(), presets=local.PRESETS, real_catalog=local.db.real_info(), sources=local.stores.info())

    @bp.get("/api/db")
    def db_summary():
        desk.ready()
        return jsonify(local.db.summary())

    @bp.get("/api/architecture")
    def architecture():
        return send_from_directory(desk.SHOPIQ / "app", "architecture.json")

    @bp.get("/api/live")
    def live():
        """The Live now view: each recent run's path through the app (numbers and our own words only)."""
        return jsonify(control.trail())

    @bp.get("/api/runs")
    def runs():
        return jsonify(local.list_runs())

    @bp.get("/api/runs/<rid>")
    def one_run(rid):
        if not re.fullmatch(r"[0-9]{8}-[0-9]{6}-[0-9a-f]{4}", rid):
            return jsonify(error="not found"), 404
        run = orchestrator.REGISTRY.get(rid)
        if run:
            return jsonify(run.snapshot(request.args.get("since", 0, type=int)))
        d = orchestrator.RUNS / rid
        return jsonify(local.load_run_from_disk(d)) if (d / "final.json").exists() else (jsonify(error="not found"), 404)

    @bp.post("/api/runs")
    def start_run():
        req = _request_for_run(request.get_json(silent=True) or {})
        if req["engine"] == "api":
            if not _engines()["api"]["available"]:
                return jsonify(error="The Claude API is not switched on: add ANTHROPIC_API_KEY in Render."), 400
            if day.left() < 0.03:
                return jsonify(error="Today's Claude limit ($%.2f) is used up. Demo searches still work." % day.cap), 429
        refused = control.take("dashboard")
        if refused:
            return jsonify(error=refused[0]), refused[1]
        desk.ready()
        run = orchestrator.start(req)
        if req["preset"] == "custom" and req["architecture"] == "multi":
            threading.Thread(target=_watch_when_done, args=(run,), daemon=True).start()
        threading.Thread(target=_record_search, args=(run,), daemon=True).start()
        return jsonify(id=run.id)

    def _record_search(run):
        """When a Mission Control search ends, add its path to the Live now view (numbers and our own words only)."""
        for _ in range(600):
            if run.final:
                break
            time.sleep(1)
        f = run.final or {}
        with run.lock:
            events = list(run.events)
        steps = search_steps(events, run.req.get("engine"))
        ok = f.get("status") in ("success", "partial")
        control.record("search", run.t0, steps, ok, 200, " · ".join(str(x) for x in (f.get("summary") or [f.get("status", "")])[:1]),
                       run.req.get("engine", ""), run.id)

    def _watch_when_done(run):
        """A search typed into the dashboard joins the watchlist, like a search through /run."""
        for _ in range(300):
            if run.final:
                break
            time.sleep(1)
        time.sleep(0.5)              # let the run finish writing its files
        with desk._lock:
            desk.join_watchlist()

    @bp.get("/api/autopilot")
    def overview():
        desk.ready()
        d = autopilot.overview()
        d.update(pause=control.paused(), api_key=False, online=(
            "<b>Live on Render.</b> Runs started by n8n or by the button above appear below. "
            "The scheduler here plays a mock night: nothing is saved. Shadow mode: nothing is bought or sent. "
            "History is erased when the free app sleeps."))
        return jsonify(d)

    @bp.get("/api/autopilot/sim")
    def sim():
        return jsonify(autopilot.status(request.args.get("since", 0, type=int)))

    @bp.post("/api/autopilot/<action>")
    def act(action):
        body = request.get_json(silent=True) or {}
        if action == "wake":         # the real check, exactly as n8n starts it
            out, code = control.run({}, "dashboard")
            return jsonify(out), code
        if action == "arm":
            try:
                out = autopilot.arm(body.get("night", 1), body.get("seconds", 180), body.get("pause", False), "mock")
            except (TypeError, ValueError):
                out = {"error": "night and time must be numbers"}
        elif action == "cancel":
            out = autopilot.cancel()
        elif action == "pause":
            control.set_paused(bool(body.get("on")))
            out = {"pause": control.paused()}
        elif action == "reset":
            with desk._lock:
                out = autopilot.reset_demo()
        elif action == "watch" and body.get("decision") in ("confirmed", "removed"):
            with desk._lock:
                out = {"ok": desk.build_watchlist.decide(str(body.get("watch_id")), body["decision"])}
        else:
            return jsonify(error="unknown action"), 404
        return jsonify(out), 400 if out.get("error") else 200

    return bp
