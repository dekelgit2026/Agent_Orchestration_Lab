"""Small web service around desk.run_once. Do not edit; edit desk.py.

Endpoints
  GET  /          ShopIQ's dashboard, behind a sign-in page (console.py)
  GET  /healthz   open, no secrets, used by Render's health check
  GET  /status    open, shows the last runs and the memory warning (no event text)
  POST /run       needs header X-Run-Token; rate limited; daily call + token caps
  POST /pause     needs X-Run-Token; kill switch (runs refused until /resume)
  POST /resume    needs X-Run-Token

Safe by default
  * no RUN_TOKEN configured  -> /run refuses (503). Nothing runs open.
  * SHADOW=1 (default)       -> desk may only propose, never act
  * no ANTHROPIC_API_KEY     -> mock model, costs nothing
  * only two modes exist: mock, or live with an API key. There is no Claude login here.
  * caps are enforced BEFORE the model call, so a hostile caller cannot spend past them
"""
import collections
import hmac
import os
import time
import types
from datetime import datetime, timezone

from flask import Flask, jsonify, request

import console
import desk
from store import MemoryStore


def _int(name, default):
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


def load_env_file(path):
    """Laptop only: read NAME=value lines from app/.env. Real environment variables win.
    On Render there is no .env file; values come from the service's Environment page."""
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8-sig") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                name, value = line.split("=", 1)
                os.environ.setdefault(name.strip(), value.strip().strip("'\""))


class Ctx:
    def __init__(self, shadow, mode, model_call):
        self.shadow, self.mode, self.model_call = shadow, mode, model_call


def make_app(model_client=None, now=time.time):
    app = Flask(__name__, static_folder=None)      # console.py serves the dashboard's files, behind the sign-in
    app.config["MAX_CONTENT_LENGTH"] = 1_000_000
    store = MemoryStore()
    state = {
        "paused": False,
        "recent": collections.deque(maxlen=20),   # last runs (summary only)
        "minute": collections.deque(),             # timestamps for rate limit
        "day": None, "day_runs": 0, "day_tokens": 0,
        "refused": 0,
        "dash_minute": collections.deque(), "dash_runs": 0,   # the dashboard has its own count: it cannot use up n8n's runs
    }

    def cfg():
        return {
            "token": os.environ.get("RUN_TOKEN", ""),
            "shadow": os.environ.get("SHADOW", "1") != "0",
            "per_min": _int("MAX_RUNS_PER_MINUTE", 5),
            "per_day": _int("MAX_RUNS_PER_DAY", 20),
            "tok_day": _int("MAX_TOKENS_PER_DAY", 200000),
            "model": os.environ.get("MODEL", "claude-haiku-5-5"),
            "key": os.environ.get("ANTHROPIC_API_KEY", ""),
            "name": os.environ.get("SERVICE_NAME", "my-desk"),
            "env": os.environ.get("APP_ENV", "dev"),
        }

    def model_call_factory(c):
        if model_client is not None:
            return "mock", model_client
        if not c["key"]:
            def mock(system, user):
                return ("[mock] would propose a next step for: " + user[:60], 0)
            return "mock", lambda s, u: (mock(s, u)[0], {"in": 0, "out": 0})
        import anthropic  # imported late so tests and mock mode need no key
        client = anthropic.Anthropic(api_key=c["key"])

        day, prices = console.engines.DAY, console.engines
        def live(system, user):
            # worst case first: the day's $ limit covers this short note too
            got = day.hold_call(prices.call_cost(c["model"], len((system + user).encode()), 0), prices.PRICE[c["model"]][1], 300, 50)
            if not got:
                raise RuntimeError("daily cost limit reached")
            real = got[0]
            try:
                r = client.messages.create(
                    model=c["model"], max_tokens=got[1], system=system,
                    messages=[{"role": "user", "content": user}])
                real = prices.call_cost(c["model"], r.usage.input_tokens, r.usage.output_tokens)
            finally:
                day.settle(got[0], real)
            text = "".join(b.text for b in r.content if getattr(b, "type", "") == "text")
            return text, {"in": r.usage.input_tokens, "out": r.usage.output_tokens}
        return "live", live

    def authed(c):
        sent = request.headers.get("X-Run-Token", "")
        return bool(c["token"]) and hmac.compare_digest(sent, c["token"])

    def today():
        return datetime.fromtimestamp(now(), timezone.utc).strftime("%Y-%m-%d")

    @app.get("/healthz")
    def healthz():
        return jsonify(ok=True)

    @app.get("/status")
    def status():
        c = cfg()
        return jsonify(
            service=c["name"], env=c["env"], paused=state["paused"], shadow=c["shadow"],
            started_at=datetime.fromtimestamp(store.started_at, timezone.utc).isoformat(),
            remembered=store.size(),
            memory_note="in-memory only: resets on every restart, idle spin-down and deploy",
            runs_today=state["day_runs"] if state["day"] == today() else 0,
            refused_total=state["refused"],
            recent=list(state["recent"]),
        )

    @app.post("/pause")
    def pause():
        if not authed(cfg()):
            return jsonify(error="unauthorized"), 401
        state["paused"] = True
        return jsonify(paused=True)

    @app.post("/resume")
    def resume():
        if not authed(cfg()):
            return jsonify(error="unauthorized"), 401
        state["paused"] = False
        return jsonify(paused=False)

    @app.post("/run")
    def run():
        c = cfg()
        if not c["token"]:
            return jsonify(error="RUN_TOKEN is not set; refusing to run open"), 503
        if not authed(c):
            state["refused"] += 1
            return jsonify(error="unauthorized"), 401
        out, code = execute(request.get_json(silent=True) or {}, "run")
        return jsonify(out), code

    def take(who):
        """Count one run against the limits. None = go ahead, else (reason, HTTP code)."""
        c = cfg()
        if state["paused"]:
            return "paused", 423
        minute, runs = ("dash_minute", "dash_runs") if who == "dashboard" else ("minute", "day_runs")
        t = now()
        while state[minute] and t - state[minute][0] > 60:
            state[minute].popleft()
        if len(state[minute]) >= c["per_min"]:
            state["refused"] += 1
            return "rate limit: too many runs this minute", 429
        d = today()
        if state["day"] != d:
            state["day"], state["day_runs"], state["dash_runs"], state["day_tokens"] = d, 0, 0, 0
        if state[runs] >= c["per_day"]:
            state["refused"] += 1
            return "daily run cap reached", 429
        if state["day_tokens"] >= c["tok_day"]:
            state["refused"] += 1
            return "daily token cap reached", 429
        state[minute].append(t)
        state[runs] += 1
        return None

    def execute(payload, who):
        """One run, whoever starts it (n8n, GitHub, the dashboard). Returns (answer, HTTP code)."""
        refused = take(who)
        if refused:
            return {"error": refused[0]}, refused[1]
        c, t = cfg(), now()
        mode, raw = model_call_factory(c)

        def counted(system, user):
            text, usage = raw(system, user)
            state["day_tokens"] += (usage or {}).get("in", 0) + (usage or {}).get("out", 0)
            if state["day_tokens"] > c["tok_day"]:
                raise RuntimeError("token cap hit during run")
            return text, usage

        try:
            result = desk.run_once(payload, store, Ctx(c["shadow"], mode, counted))
        except Exception as e:  # never leak internals or secrets
            state["recent"].appendleft({"at": datetime.fromtimestamp(t, timezone.utc).isoformat(),
                                        "ok": False, "summary": type(e).__name__})
            return {"error": "run failed", "type": type(e).__name__}, 500
        state["recent"].appendleft({"at": datetime.fromtimestamp(t, timezone.utc).isoformat(),
                                    "ok": True, "summary": result.get("summary", "")})
        return {"ok": True, "mode": mode, "shadow": c["shadow"], **result}, 200

    control = types.SimpleNamespace(take=take, run=execute, paused=lambda: state["paused"],
                                    set_paused=lambda on: state.update(paused=on))
    app.register_blueprint(console.blueprint(control))
    return app


app = make_app()

if __name__ == "__main__":
    load_env_file(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "8000")))
