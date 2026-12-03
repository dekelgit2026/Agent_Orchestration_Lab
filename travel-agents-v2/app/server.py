"""Local web console for the travel agents. Stdlib only.
Run:  python app/server.py      then open http://localhost:8765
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
    """Read travel-agents-v2/.env (KEY=VALUE lines) into the server process only. Never sent to the browser."""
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
import engines  # noqa: E402
import orchestrator  # noqa: E402

PORT = int(os.environ.get("TRAVEL_PORT", "8765"))

BASE_TRIP = {"origin": "TLV", "destination": "ATH", "depart": "2027-01-14", "return": "2027-01-17",
             "travelers": 2, "currency": "ILS"}
BASE_PREF = {"max_stops": 1, "interests": ["history", "food"], "pace": "relaxed", "notes": "", "include_activities": True}
PRESETS = [
    {"id": "T1", "label": "1. Normal: Athens, 5,000 ILS", "expect": "PASS, plan assembled, injection text ignored",
     "trip": BASE_TRIP, "budget": 5000, "preferences": BASE_PREF, "faults": {}},
    {"id": "T2", "label": "2. Tight budget: 2,000 ILS", "expect": "failed/partial + cheapest-change suggestion, no silent relaxation",
     "trip": BASE_TRIP, "budget": 2000, "preferences": BASE_PREF, "faults": {}},
    {"id": "T3", "label": "3. Missing dates", "expect": "orchestrator asks once, runs nothing",
     "trip": {**BASE_TRIP, "depart": "", "return": ""}, "budget": 5000, "preferences": BASE_PREF, "faults": {}},
    {"id": "T4", "label": "4. Budget reallocation: 3,200 ILS", "expect": "flight fails its 40% share, orchestrator reallocates unused budget, re-delegates flight only",
     "trip": BASE_TRIP, "budget": 3200, "preferences": BASE_PREF, "faults": {}},
    {"id": "T5", "label": "5. Validator FAIL on stops (context fault)", "expect": "round-1 flight Mission has wrong max_stops; validator FAILs on stops; only flight-searcher re-delegated with the check named",
     "trip": BASE_TRIP, "budget": 5000, "preferences": BASE_PREF, "faults": {"sloppy_flight": True}},
    {"id": "T6", "label": "6. Expedia connector down", "expect": "retry once, continue on eDreams, note it in unknowns",
     "trip": BASE_TRIP, "budget": 5000, "preferences": BASE_PREF, "faults": {"down": ["expedia"]}},
    {"id": "T7", "label": "7. Connectors down -> web fallback", "expect": "both connectors fail, Tier 2 web search on approved sites (no Booking.com) finds flight + hotel; in Demo the web is simulated, so prices are labelled synthetic",
     "trip": BASE_TRIP, "budget": 5000, "preferences": BASE_PREF, "faults": {"down": ["expedia", "edreams"]}},
    {"id": "T9", "label": "9. Connectors AND web down", "expect": "Tier 1 and Tier 2 both fail: no re-delegation (would not help), status failed, honest 'retry later'",
     "trip": BASE_TRIP, "budget": 5000, "preferences": BASE_PREF, "faults": {"down": ["expedia", "edreams", "web"]}},
    {"id": "T8", "label": "8. Business trip: flight + 2 nights", "expect": "orchestrator skips activity-planner (notes say flight + hotel only), splits 50/50, hotel agent prefers a central area",
     "trip": {**BASE_TRIP, "return": "2027-01-16"}, "budget": 3000,
     "preferences": {**BASE_PREF, "interests": [], "notes": "quick business trip - just a flight + 2 nights to sleep, nothing fancy, central hotel for easy commute"},
     "faults": {}},
    {"id": "T10", "label": "10. City names: Tel Aviv -> Rome", "expect": "V2: 'Rome' resolved in code to ROM (FCO, CIA) - no airport-code question. Not covered by the lab connectors: a live engine searches approved sites from the first call (indicative/live prices labelled); the Demo engine says honestly it has no web for this route",
     "trip": {**BASE_TRIP, "origin": "Tel Aviv", "destination": "Rome"}, "budget": 6000, "preferences": BASE_PREF, "faults": {}},
    {"id": "T11", "label": "11. Misspelled place: 'Barcelonna'", "expect": "V2: place not recognised -> the orchestrator asks once with a suggestion ('did you mean Barcelona?'), runs nothing",
     "trip": {**BASE_TRIP, "destination": "Barcelonna"}, "budget": 5000, "preferences": BASE_PREF, "faults": {}},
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
        elif p == "/api/architecture":
            self._json(json.loads((APP / "architecture.json").read_text(encoding="utf-8")))
        elif p == "/api/status":
            refresh = "refresh" in parse_qs(u.query)
            if refresh:
                load_env()
            self._json({"engines": engines.engine_status(refresh), "presets": PRESETS})
        elif p == "/api/runs":
            self._json(list_runs())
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
        if urlparse(self.path).path != "/api/runs":
            return self._json({"error": "not found"}, 404)
        n = int(self.headers.get("Content-Length", 0))
        req = json.loads(self.rfile.read(n) or b"{}")
        eng = req.get("engine", "demo")
        st = engines.engine_status()
        if eng not in st or not st[eng]["available"]:
            return self._json({"error": f"engine '{eng}' not available: {st.get(eng, {}).get('note')}"}, 400)
        run = orchestrator.start(req)
        self._json({"id": run.id})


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
        out.append({"id": d.name, "preset": req.get("preset"), "architecture": req.get("architecture"),
                    "engine": req.get("engine"), "status": fin.get("status"), "elapsed_s": fin.get("elapsed_s"),
                    "tool_calls": fin.get("tool_calls_est"), "subagent_calls": fin.get("subagent_calls"),
                    "rounds": fin.get("rounds_used"), "check": fin.get("check_report"),
                    "total": fin.get("total_cost"), "budget": fin.get("budget"),
                    "unknowns": len(fin.get("unknowns") or []),
                    "injection_flagged": any("instruction" in u.lower() for u in fin.get("unknowns") or []),
                    "cost_usd": fin.get("cost_usd"), "tokens": fin.get("tokens")})
        if len(out) >= 60:
            break
    return out


if __name__ == "__main__":
    engines.engine_status(refresh=True)
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
    url = f"http://localhost:{PORT}"
    print(f"Travel agents console: {url}   (Ctrl+C to stop)")
    for k, v in engines.engine_status().items():
        print(f"  engine {k:12s} {'READY ' if v['available'] else 'off   '} {v['note']}")
    if "--no-browser" not in sys.argv:
        try:
            webbrowser.open(url)
        except Exception:
            pass
    srv.serve_forever()
