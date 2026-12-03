"""One live run against the running server (costs API money, capped at $0.20 by the run budget).
Usage: python tests/live_smoke.py [R1|S1|...] [--proceed]    (server must be running on :8766 with an API key)"""
import json
import sys
import time
import urllib.request

sys.path.insert(0, __import__("pathlib").Path(__file__).resolve().parent.parent.joinpath("app").as_posix())
import server  # noqa: E402

BASE = "http://localhost:8766"
pid = next((a for a in sys.argv[1:] if not a.startswith("--")), "R1")
c = {p["id"]: p for p in server.PRESETS}[pid]
req = {"engine": "api", "architecture": "multi", "catalog": c.get("catalog") or "sample", "preset": pid,
       "budget": c["budget"], "need": c["need"], "faults": c.get("faults") or {}}
if "--proceed" in sys.argv:
    req["proceed"] = True
r = urllib.request.urlopen(urllib.request.Request(BASE + "/api/runs", data=json.dumps(req).encode(),
                                                  headers={"Content-Type": "application/json"}))
rid = json.load(r)["id"]
print("run", rid)
for _ in range(60):
    d = json.load(urllib.request.urlopen(f"{BASE}/api/runs/{rid}"))
    if d["status"] != "running":
        break
    time.sleep(4)
f = d.get("final") or {}
print("\n".join((f.get("summary") or [])[:4]))
print("status", f.get("status"), "| cost", f.get("cost_usd"), "| research", f.get("research_rounds"),
      "| web left", f.get("web_budget_left"), "| elapsed", f.get("elapsed_s"))
for a in d["agent_runs"]:
    m = a.get("metrics") or {}
    print(f"  {a['agent']:15} {a['stage']:9} {a['status']:12} {str(m.get('model')):18} ${m.get('cost_usd')} tools={len(a['tool_calls'])} "
          f"web={[t['tool'] for t in a['tool_calls'] if 'web' in t['tool'].lower()]} unparsable={a['diagnostics'].get('unparsable_output')}")
for e in d["events"]:
    if e["action"] in ("fallback.open", "research.skip", "gates.apply", "assessment", "limit.cost", "limit.budget", "exception"):
        print("  ", e["action"], str({k: v for k, v in e.items() if k in ("reason", "detail", "decision", "target", "notes")})[:260])
print("checks", [l for l in d.get("checks") or [] if l.startswith(("FAIL", "WARN"))])
for p in f.get("picks") or []:
    o = p.get("offer") or {}
    print(f"  pick {p.get('brand')} {p.get('model')}: price {o.get('price')} ship {o.get('shipping')} [{o.get('evidence')}] "
          f"verdict {p.get('verdict')} rating {p.get('rating')}")
print("alternatives", f.get("alternatives"))
