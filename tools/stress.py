"""Stress test (stdlib only). Fires N requests at your live URL and reports what happened.

    python tools/stress.py https://shopiq-desk.onrender.com  --n 50

Reads the token from the RUN_TOKEN environment variable. Set it in your terminal,
never paste it into a chat:
    PowerShell:  $env:RUN_TOKEN = Read-Host "RUN_TOKEN"
    Mac/Linux:   read -s RUN_TOKEN && export RUN_TOKEN
 Expect: some 200s, then 429s once your caps bite.
A run with ZERO 429s means your caps are not working: fix that before sharing the URL.
"""
import argparse, json, os, sys, time, urllib.request, urllib.error
from concurrent.futures import ThreadPoolExecutor

p = argparse.ArgumentParser()
p.add_argument("url"); p.add_argument("--n", type=int, default=50); p.add_argument("--workers", type=int, default=10)
a = p.parse_args()
tok = os.environ.get("RUN_TOKEN", "")
if not tok:
    sys.exit("set RUN_TOKEN in this terminal first (PowerShell: $env:RUN_TOKEN = Read-Host 'RUN_TOKEN') - do not paste it into a chat")

def hit(i):
    body = json.dumps({"events": [{"id": "stress-%d-%d" % (int(time.time()), i), "text": "load test"}]}).encode()
    req = urllib.request.Request(a.url.rstrip("/") + "/run", data=body, method="POST",
        headers={"Content-Type": "application/json", "X-Run-Token": tok})
    t = time.time()
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            code = r.status
    except urllib.error.HTTPError as e:
        code = e.code
    except Exception:
        code = 0
    return code, time.time() - t

t0 = time.time()
with ThreadPoolExecutor(a.workers) as ex:
    res = list(ex.map(hit, range(a.n)))
codes = {}
for c, _ in res: codes[c] = codes.get(c, 0) + 1
lat = sorted(d for _, d in res)
print("requests:", a.n, "in %.1fs" % (time.time() - t0))
print("status counts:", dict(sorted(codes.items())))
print("latency p50 %.2fs  p95 %.2fs  max %.2fs" % (lat[len(lat)//2], lat[int(len(lat)*0.95)-1], lat[-1]))
if not codes.get(429): print("WARNING: no 429 seen - your rate/daily caps did not engage.")
if codes.get(0): print("NOTE: %d requests failed to connect (cold start or timeout)." % codes[0])
if codes.get(401): print("NOTE: 401s mean the token did not match.")
