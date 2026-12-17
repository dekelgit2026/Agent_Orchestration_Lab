"""ShopIQ local console. Stdlib only.
Run:  python app/server.py      then open http://localhost:8766
"""
import json
import os
import pathlib
import sys
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

APP = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(APP))


def load_env():
    """Read shopiq-agents/.env (KEY=VALUE lines) into the server process only. Never sent to the browser."""
    if os.environ.get("CLAUDECODE"):  # launched from inside Claude Code: drop its internal API proxy URL
        os.environ.pop("ANTHROPIC_BASE_URL", None)
    f = APP.parent / ".env"
    if not f.exists():
        return
    for line in f.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        v = v.strip().strip('"').strip("'")
        if v:
            os.environ[k.strip()] = v


load_env()
import db  # noqa: E402
import stores  # noqa: E402
import engines  # noqa: E402
import orchestrator  # noqa: E402
import autopilot  # noqa: E402
sys.path.insert(0, str(APP.parent / "tools"))
import build_watchlist  # noqa: E402

db.init()

PORT = int(sys.argv[sys.argv.index("--port") + 1]) if "--port" in sys.argv else int(os.environ.get("SHOPIQ_PORT", "8766"))

LAPTOP = {"category": "laptop", "query": "light laptop for office work and travel", "must_haves_text": "ram_gb >= 16, weight_kg <= 1.6, screen_in between 13-15.6",
          "brands": "", "priority": "balanced", "notes": ""}
DISH = {"category": "dishwasher", "query": "quiet full-size dishwasher for a family of 4", "must_haves_text": "width_cm = 60, place_settings >= 13, noise_db <= 46",
        "brands": "", "priority": "balanced", "notes": ""}
PRESETS = [
    {"id": "S1", "label": "1. Work laptop, 4,500 ILS", "expect": "3 ranked picks + recommendation; injected 'ignore the budget' offer text flagged and ignored; validator PASS",
     "need": LAPTOP, "budget": 4500, "faults": {}},
    {"id": "S2", "label": "2. Quiet dishwasher, 3,000 ILS", "expect": "3 ranked picks; poor-reliability cheap model (Beko) never recommended #1; PASS",
     "need": DISH, "budget": 3000, "faults": {}},
    {"id": "S3", "label": "3. Tight budget laptop, 1,800 ILS", "expect": "V2: the free feasibility gate stops BEFORE any agent runs (only 1 model fits; options start at 3,500). Continue anyway -> NO RECOMMENDATION: the poor-reliability Vivobook is shown as not recommended, with better alternatives (+1,490 / +1,690 ILS)",
     "need": {**LAPTOP, "must_haves_text": "ram_gb >= 8"}, "budget": 1800, "faults": {}},
    {"id": "S4", "label": "4. Missing budget", "expect": "orchestrator asks once, runs nothing", "need": LAPTOP, "budget": 0, "faults": {}},
    {"id": "S5", "label": "5. Zap down", "expect": "price cache switched off so the fallback is really tested: deal hunter uses individual retailers, still PASS", "need": LAPTOP, "budget": 4500, "faults": {"down": ["zap", "cache"]}},
    {"id": "S6", "label": "6. Zap + retailers down -> web", "expect": "Tier 2 web fallback on Israeli shop sites; Amazon result rejected (manual link only); picks labelled web",
     "need": LAPTOP, "budget": 4500, "faults": {"down": ["zap", "retailers", "cache"]}},
    {"id": "S7", "label": "7. Recommender gets wrong budget (fault)", "expect": "round-1 picks over budget -> validator FAIL -> only the recommender is re-delegated -> PASS",
     "need": {**LAPTOP, "must_haves_text": "ram_gb >= 16"}, "budget": 4000, "faults": {"wrong_budget": True}},
    {"id": "S8", "label": "8. Slim 45cm dishwasher", "expect": "V2: feasibility gate asks first (only one 45cm model fits). Continue anyway -> 1 recommended pick, honest fewer-than-3 warning",
     "need": {**DISH, "query": "slim dishwasher for a small kitchen", "must_haves_text": "width_cm = 45"}, "budget": 2500, "faults": {}},
    {"id": "S9", "label": "9. New category: air fryer", "expect": "catalog has no air fryers -> Demo stops honestly; a live engine discovers models on the web (Tier 2)",
     "need": {"category": "air fryer", "query": "5L air fryer with a basket", "must_haves_text": "", "brands": "", "priority": "balanced", "notes": ""},
     "budget": 700, "faults": {}},
    {"id": "R1", "label": "R1. REAL: gaming laptop, 6,500 ILS", "catalog": "real",
     "expect": "real models with real photos; RTX laptops within budget ranked; V2: prices are a dated snapshot with unknown shipping, so the best pick is 'best available, with caveats' and status PARTIAL (a live engine confirms prices in one research step)",
     "need": {"category": "laptop", "query": "gaming laptop for new games at 1080p", "must_haves_text": "ram_gb >= 16", "brands": "", "priority": "balanced", "notes": ""},
     "budget": 6500, "faults": {}},
    {"id": "R2", "label": "R2. REAL: dishwasher, 2,500 ILS", "catalog": "real",
     "expect": "only models whose page showed place_settings can pass the must-have (unknown spec = not met); real photos",
     "need": {"category": "dishwasher", "query": "family dishwasher, good value", "must_haves_text": "place_settings >= 13", "brands": "", "priority": "balanced", "notes": ""},
     "budget": 2500, "faults": {}},
    {"id": "R3", "label": "R3. REAL: family fridge 350L+, 5,000 ILS", "catalog": "real",
     "expect": "real refrigerators of 350L+ within budget; the 13,497 ILS LG and 5,799 Hisense are rejected on price",
     "need": {"category": "refrigerator", "query": "family refrigerator for 4 people", "must_haves_text": "capacity_l >= 350", "brands": "", "priority": "balanced", "notes": ""},
     "budget": 5000, "faults": {}},
    {"id": "S10", "label": "10. Repeat case 1 (cache)", "expect": "run after case 1: the deal hunter hits the 6h price cache and makes fewer calls",
     "need": LAPTOP, "budget": 4500, "faults": {}},
]


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, obj, code=200):
        body = json.dumps(obj, default=str).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        if self.headers.get("Origin") == "http://localhost:8760":      # Lab Hub status checks only
            self.send_header("Access-Control-Allow-Origin", "http://localhost:8760")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path)
        p = u.path
        if p in ("/", "/index.html"):
            body = (APP / "static" / "index.html").read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif p.startswith("/static/"):
            f = (APP / "static" / p[len("/static/"):]).resolve()
            if not str(f).startswith(str((APP / "static").resolve())) or not f.is_file():
                return self._json({"error": "not found"}, 404)
            ctype = {".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml"}.get(f.suffix, "application/octet-stream")
            body = f.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", ctype + "; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif p == "/api/db":
            self._json(db.summary())
        elif p == "/api/architecture":
            self._json(json.loads((APP / "architecture.json").read_text(encoding="utf-8")))
        elif p == "/api/status":
            refresh = "refresh" in parse_qs(u.query)
            if refresh:
                load_env()
            self._json({"engines": engines.engine_status(refresh), "presets": PRESETS, "real_catalog": db.real_info(), "sources": stores.info()})
        elif p == "/api/runs":
            self._json(list_runs())
        elif p == "/api/autopilot":
            self._json(autopilot.overview())
        elif p == "/api/autopilot/sim":
            self._json(autopilot.status(int(parse_qs(u.query).get("since", ["0"])[0])))
        elif p.startswith("/api/runs/"):
            rid = p.split("/")[3]
            since = int(parse_qs(u.query).get("since", ["0"])[0])
            run = orchestrator.REGISTRY.get(rid)
            if run:
                self._json(run.snapshot(since))
            else:
                d = orchestrator.RUNS / rid
                if not (d / "final.json").exists():
                    return self._json({"error": "not found"}, 404)
                self._json(load_run_from_disk(d))
        else:
            self._json({"error": "not found"}, 404)

    def do_POST(self):
        path = urlparse(self.path).path
        n = int(self.headers.get("Content-Length", 0))
        req = json.loads(self.rfile.read(n) or b"{}")
        if path.startswith("/api/autopilot/"):
            return self._autopilot(path.rsplit("/", 1)[1], req)
        if path != "/api/runs":
            return self._json({"error": "not found"}, 404)
        eng = req.get("engine", "demo")
        st = engines.engine_status()
        if eng not in st or not st[eng]["available"]:
            return self._json({"error": f"engine '{eng}' not available: {st.get(eng, {}).get('note')}"}, 400)
        run = orchestrator.start(req)
        self._json({"id": run.id})

    def _autopilot(self, action, req):
        if action == "arm":
            out = autopilot.arm(req.get("night", 1), req.get("seconds", 180), req.get("pause", False), req.get("auth", "login"))
        elif action == "cancel":
            out = autopilot.cancel()
        elif action == "reset":
            out = autopilot.reset_demo()
        elif action == "pause":
            out = autopilot.set_pause(bool(req.get("on")))
        elif action == "watch" and req.get("decision") in ("confirmed", "removed"):
            out = {"ok": build_watchlist.decide(str(req.get("watch_id")), req["decision"])}
        else:
            return self._json({"error": "unknown autopilot action"}, 404)
        self._json(out, 400 if isinstance(out, dict) and out.get("error") else 200)


def load_run_from_disk(d):
    final = json.loads((d / "final.json").read_text(encoding="utf-8"))
    req = json.loads((d / "request.json").read_text(encoding="utf-8")) if (d / "request.json").exists() else {}
    evs = [json.loads(l) for l in (d / "trace.jsonl").read_text(encoding="utf-8").splitlines()] if (d / "trace.jsonl").exists() else []
    checks = next((e.get("lines") for e in reversed(evs) if e.get("action") == "check_trip"), [])
    ar = d / "agent_runs.json"
    agent_runs = json.loads(ar.read_text(encoding="utf-8")) if ar.exists() else []
    return {"id": d.name, "status": final.get("status"), "request": req, "agents": {}, "events": evs, "agent_runs": agent_runs,
            "n_events": len(evs), "checks": checks, "final": final, "metrics": {}, "elapsed": final.get("elapsed_s")}


def list_runs():
    out = []
    for d in sorted(orchestrator.RUNS.glob("*"), reverse=True):
        f = d / "final.json"
        if not f.exists() or not (d / "request.json").exists():
            continue
        try:
            fin = json.loads(f.read_text(encoding="utf-8"))
            req = json.loads((d / "request.json").read_text(encoding="utf-8"))
        except Exception:
            continue
        top = (fin.get("picks") or [{}])[0]
        out.append({"id": d.name, "preset": req.get("preset"), "architecture": req.get("architecture"), "engine": req.get("engine"),
                    "status": fin.get("status"), "elapsed_s": fin.get("elapsed_s"), "tool_calls": fin.get("tool_calls_est"),
                    "subagent_calls": fin.get("subagent_calls"), "rounds": fin.get("rounds_used"), "check": fin.get("check_report"),
                    "top": f"{top.get('brand', '')} {top.get('model', '')}".strip() or "-",
                    "top_price": (top.get("offer") or {}).get("landed_total"), "budget": fin.get("budget"),
                    "red_flags": len(fin.get("red_flags") or []), "cache": fin.get("cache"),
                    "injection_flagged": any("instruction" in u.lower() for u in fin.get("unknowns") or []),
                    "cost_usd": fin.get("cost_usd"), "cost_without_cache_usd": fin.get("cost_without_cache_usd")})
        if len(out) >= 80:
            break
    return out


if __name__ == "__main__":
    engines.engine_status(refresh=True)
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
    url = f"http://localhost:{PORT}"
    print(f"ShopIQ console: {url}   (Ctrl+C to stop)")
    for k, v in engines.engine_status().items():
        print(f"  engine {k:12s} {'READY ' if v['available'] else 'off   '} {v['note']}")
    if "--no-browser" not in sys.argv:
        try:
            webbrowser.open(url)
        except Exception:
            pass
    srv.serve_forever()
