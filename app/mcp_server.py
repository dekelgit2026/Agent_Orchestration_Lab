"""Minimal stdio MCP server (stdlib only) that exposes the fixture tools to Claude Code.
Started by engines.run_claude_code with --agent <name>; only that agent's allowlisted tools are listed.
"""
import argparse
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import tools  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--agent", required=True)
ap.add_argument("--faults", default="{}")
ap.add_argument("--limit", type=int, default=8)
ap.add_argument("--log", default=None)
a = ap.parse_args()
FAULTS = json.loads(a.faults)
ALLOWED = tools.client_tools(a.agent)
calls = 0


def send(msg):
    sys.stdout.write(json.dumps(msg) + "\n")
    sys.stdout.flush()


for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    try:
        req = json.loads(line)
    except Exception:
        continue
    mid, method, params = req.get("id"), req.get("method"), req.get("params") or {}
    if mid is None:  # notification
        continue
    if method == "initialize":
        send({"jsonrpc": "2.0", "id": mid, "result": {
            "protocolVersion": params.get("protocolVersion", "2025-06-18"),
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "travel-fixtures", "version": "0.1"}}})
    elif method == "tools/list":
        send({"jsonrpc": "2.0", "id": mid, "result": {"tools": [
            {"name": n, "description": tools.TOOLS[n]["description"], "inputSchema": tools.TOOLS[n]["schema"],
             "annotations": {"readOnlyHint": True}} for n in ALLOWED]}})
    elif method == "tools/call":
        name, args = params.get("name"), params.get("arguments") or {}
        if name not in ALLOWED:
            ok, res = False, {"error": f"tool {name} not allowed"}
        elif calls >= a.limit:
            ok, res = False, {"error": f"tool-call limit {a.limit} reached - return your best result now"}
        else:
            calls += 1
            ok, res = tools.call_tool(name, args, FAULTS)
        if a.log:
            with open(a.log, "a", encoding="utf-8") as fh:
                fh.write(json.dumps({"tool": name, "ok": ok}) + "\n")
        send({"jsonrpc": "2.0", "id": mid, "result": {
            "content": [{"type": "text", "text": json.dumps(res)}], "isError": not ok}})
    elif method == "ping":
        send({"jsonrpc": "2.0", "id": mid, "result": {}})
    else:
        send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"method not found: {method}"}})
