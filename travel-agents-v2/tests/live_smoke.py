"""One live run against the running server (costs API money, capped by the run budget).
Usage: python tests/live_smoke.py [T10|T1|...] [--engine claude-code|api] [--wide]   (server on :8765)"""
import json
import pathlib
import sys
import time
import urllib.request

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "app"))
import server  # noqa: E402

BASE = "http://localhost:8765"
pid = next((a for a in sys.argv[1:] if a.startswith("T")), "T10")
c = {p["id"]: p for p in server.PRESETS}[pid]
eng = sys.argv[sys.argv.index("--engine") + 1] if "--engine" in sys.argv else "api"
req = {"engine": eng, "web_mode": "wide" if "--wide" in sys.argv else "lean", "architecture": "multi", "preset": pid, "trip": c["trip"], "budget": c["budget"],
       "preferences": c["preferences"], "faults": c.get("faults") or {}}
rid = json.load(urllib.request.urlopen(urllib.request.Request(BASE + "/api/runs", data=json.dumps(req).encode(),
                                                              headers={"Content-Type": "application/json"})))["id"]
print("run", rid)
for _ in range(130):
    d = json.load(urllib.request.urlopen(f"{BASE}/api/runs/{rid}"))
    if d["status"] != "running":
        break
    time.sleep(4)
f = d.get("final") or {}
print("\n".join(f.get("summary") or []))
print("status", f.get("status"), "| cost", f.get("cost_usd"), "| web left", f.get("web_budget_left"), "| elapsed", f.get("elapsed_s"))
for a in d["agent_runs"]:
    m = a.get("metrics") or {}
    print(f"  {a['agent']:16} {a['status']:9} {str(m.get('model')):18} in={m.get('input_tokens')} out={m.get('output_tokens')} "
          f"${m.get('cost_usd')} {m.get('seconds')}s tools={len(a['tool_calls'])} web={[t['tool'] for t in a['tool_calls'] if 'web' in t['tool'].lower()]}")
    res = a.get("result") or {}
    print("     plan:", str((res.get("actions_taken") or [""])[0])[:200])
    for o in (res.get("options") or [])[:3]:
        print("     opt:", o.get("airline") or o.get("name") or ("activities " + str(o.get("known_total"))), "|", o.get("evidence"), "|",
              (o.get("price") or {}).get("total") if isinstance(o.get("price"), dict) else o.get("total_price"), "|", str(o.get("source_url") or o.get("source") or "")[:70])
    for r in (res.get("rejected") or [])[:4]:
        print("     rej:", str(r.get("what"))[:60], "-", str(r.get("reason"))[:90])
    print("     stop:", str(res.get("stop_reason"))[:200])
for e in d["events"]:
    if e["action"] in ("places.resolved", "fallback.open", "evidence.enforce", "combinations", "output.salvaged", "output.repair",
                       "limit.budget", "exception", "tool.denied"):
        print("  ", e["action"], str({k: v for k, v in e.items() if k in ("reason", "detail", "corrected", "tool")})[:240])
print("checks", [l for l in d.get("checks") or [] if l.startswith(("FAIL", "WARN"))])
for k in ("flight", "hotel"):
    o = f.get(k) or {}
    print(f"  {k}: {o.get('airline') or o.get('name')} | {o.get('price') or o.get('total_price')} | {o.get('evidence')} | "
          f"{o.get('price_basis')} | {o.get('source_url')}")
