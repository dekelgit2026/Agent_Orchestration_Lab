"""Engines = how an agent's decisions are made. All engines use the same fixture tools.

  demo        scripted rule-based policies, no model, free, reproducible (DEMO label)
  claude-code your logged-in Claude Code CLI (`claude -p`), tools served over a local MCP server
  api         Claude API via the official anthropic SDK (needs ANTHROPIC_API_KEY)

Every engine returns (result_dict, metrics) and reports each tool call through ctx.
"""
import glob
import json
import re
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time

import agents
import tools

APP = pathlib.Path(__file__).resolve().parent
API_MODEL = os.environ.get("TRAVEL_API_MODEL", "claude-sonnet-5-5")   # kit: specialists on sonnet
CLI_MODEL = os.environ.get("TRAVEL_CLI_MODEL", "sonnet")
FAST_MODEL = os.environ.get("TRAVEL_FAST_MODEL", "claude-haiku-5-5")
# V2 lean cost design: every travel specialist only searches and copies data (code does totals, FX, combinations and
# feasibility), so all of them run on Haiku. TRAVEL_FAST_MODEL=claude-sonnet-5-5 puts them back on Sonnet.
MODELS = {"flight-searcher": FAST_MODEL, "hotel-searcher": FAST_MODEL, "activity-planner": FAST_MODEL,
          "area-guide": FAST_MODEL, "trip-solo": API_MODEL}
PRICE = {"claude-sonnet-5-5": (2.0, 10.0), "claude-opus-5-5": (4.0, 20.0), "claude-haiku-5-5": (0.10, 0.50)}
CACHE_READ = {"claude-sonnet-5-5": 0.10, "claude-opus-5-5": 0.20, "claude-haiku-5-5": 0.01}
CACHE_WRITE_MULT = 1.25
WEB_SEARCH_USD = 0.01     # per web search (approx. list price) - page fetches have no fee


class Ctx:
    """Per agent-call context: enforces the tool-call limit in code and traces every call."""

    def __init__(self, agent, faults, limit, emit, web_open=False, web_budget=None, cost_left=None,
                 agent_web=None, web_only=False, mode="lean", city=None):
        self.agent, self.faults, self.limit, self.emit = agent, faults or {}, limit, emit
        self.agent_web = agent_web            # wide mode: this agent's own budget {"search","fetch"} (None = lean)
        self.web_only = web_only              # research mode: connectors known to have nothing -> web tools only
        self.mode, self.city = mode, city
        self.web_open = web_open            # V2 research mode: the orchestrator opened the web for a stated reason
        self.web_budget = web_budget if web_budget is not None else {"search": 2, "fetch": 2}   # shared by the whole RUN
        self.cost_left = cost_left
        self.log = []
        self.calls = 0
        self.errors = 0
        self.repeats = 0
        self.limit_hit = False
        self.turn_cap_hit = False
        self._seen = {}
        self._conn = {}            # connector tool -> {"ok": n, "fail": n}
        self.fallback_used = False
        self.web_calls = 0

    def web_allowed(self):
        """Web is allowed when the orchestrator opened research for this call, or (V1 rule) every connector failed -
        and only while the run's shared web budget lasts."""
        if "web" in self.faults.get("down", []):
            return False
        return self.web_left("search") + self.web_left("fetch") > 0 and (self.web_open or self.fallback_open())

    def web_left(self, k):
        """Remaining web calls of one kind: the run budget, and in wide mode also this agent's own budget."""
        left = self.web_budget.get(k, 0)
        if self.agent_web is not None:
            left = min(left, self.agent_web.get(k, 0))
        return max(0, left)

    def web_denied_reason(self):
        if "web" in self.faults.get("down", []):
            return "web unavailable (fault)"
        if self.agent_web is not None and self.agent_web.get("search", 0) + self.agent_web.get("fetch", 0) <= 0:
            return "this agent's web budget is used up"
        if self.web_budget.get("search", 0) + self.web_budget.get("fetch", 0) <= 0:
            return "the run's web budget is used up"
        return "web is opened by the orchestrator (research / wide mode) or after every connector failed"

    def fallback_open(self):
        """Tier 2 opens only when EVERY Tier-1 connector of this agent has failed and none succeeded,
        and web access is not itself faulted."""
        conns = tools.CONNECTOR_TOOLS.get(self.agent, [])
        if not conns or "web" in self.faults.get("down", []):
            return False
        return all(self._conn.get(c, {}).get("fail", 0) > 0 for c in conns) and \
            not any(self._conn.get(c, {}).get("ok", 0) for c in conns)

    def record(self, name, args, ok, ms, detail):
        """Count + trace one tool call and watch for loops (identical repeated calls)."""
        self.calls += 1
        if not ok:
            self.errors += 1
        if name in tools.CONNECTOR_TOOLS.get(self.agent, []):
            c = self._conn.setdefault(name, {"ok": 0, "fail": 0})
            c["ok" if ok else "fail"] += 1
        if name in tools.WEB_TOOL_NAMES:
            self.fallback_used = True
            self.web_calls += 1
            k = "fetch" if "fetch" in name.lower() else "search"
            self.web_budget[k] = max(0, self.web_budget.get(k, 0) - 1)
            if self.agent_web is not None:
                self.agent_web[k] = max(0, self.agent_web.get(k, 0) - 1)
        sig = name + json.dumps(args or {}, sort_keys=True, default=str)
        self._seen[sig] = self._seen.get(sig, 0) + 1
        self.emit("tool.call", tool=name, args=args, ok=ok, ms=ms, detail=detail)
        if self._seen[sig] > 1 and ok:  # a retry after an error is expected; a repeat of a success is not
            self.repeats += 1
            self.emit("loop.suspect", tool=name, detail=f"identical successful call repeated ({self._seen[sig]}x)")

    def tool(self, name, args):
        if name not in tools.AGENT_TOOLS[self.agent]:
            self.emit("tool.denied", tool=name, detail="not in this agent's allowlist")
            return False, {"error": f"tool {name} not allowed for {self.agent}"}
        if name == "web_search" and not self.web_allowed():
            why = self.web_denied_reason()
            self.emit("tool.denied", tool=name, detail=why)
            return False, {"error": f"web not allowed: {why}"}
        if self.calls >= self.limit:
            self.limit_hit = True
            self.emit("tool.limit", tool=name, detail=f"tool-call limit {self.limit} reached, call refused")
            return False, {"error": f"tool-call limit {self.limit} reached - return your best result now"}
        t0 = time.time()
        ok, res = tools.call_tool(name, args, self.faults)
        self.log.append((name, args, ok, res))
        n = len(res.get("results", [])) if ok else 0
        self.record(name, args, ok, int((time.time() - t0) * 1000), f"{n} results" if ok else res["error"])
        return ok, res


# ------------------------------------------------------------------ availability
def find_claude_cli():
    for c in [os.environ.get("TRAVEL_CLAUDE_CLI"), shutil.which("claude")]:
        if c and os.path.exists(c):
            return c
    local = os.environ.get("LOCALAPPDATA", "")
    hits = glob.glob(os.path.join(local, "Claude-Data", "*", "claude-code", "*", "*", "claude.exe"))
    hits += glob.glob(os.path.join(os.path.expanduser("~"), ".local", "bin", "claude*"))
    hits.sort(key=os.path.getmtime, reverse=True)
    return hits[0] if hits else None


def _clean_env():
    """Environment for `claude -p`: LOGIN ONLY. The API key the server loaded from .env is removed, so the claude-code
    engine can never bill the API key (V1 passed it through, and the CLI then used the key instead of the login)."""
    env = dict(os.environ)
    for k in list(env):
        if k.startswith("CLAUDE_CODE_") or k in ("CLAUDECODE", "ANTHROPIC_BASE_URL", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
            env.pop(k, None)
    return env


_status_cache = {}


def engine_status(refresh=False):
    if _status_cache and not refresh:
        return _status_cache
    st = {"demo": {"available": True, "note": "Scripted agents, no model. Verifies orchestration logic for free."}}
    cli = find_claude_cli()
    if not cli:
        st["claude-code"] = {"available": False, "note": "Claude Code CLI not found. Install it or set TRAVEL_CLAUDE_CLI."}
    else:
        try:
            r = subprocess.run([cli, "auth", "status"], capture_output=True, text=True, timeout=20, env=_clean_env(),
                               cwd=tempfile.gettempdir())
            txt = (r.stdout + r.stderr).strip()
            logged = r.returncode == 0 and '"loggedIn": false' not in txt and "not logged" not in txt.lower()
            st["claude-code"] = {"available": logged, "cli": cli, "auth": "login only (ANTHROPIC_API_KEY removed for this engine)",
                                 "note": "Logged in - uses your Claude login, never the API key." if logged else
                                 f"Not logged in (the API key is deliberately not used here). Run:  & \"{cli}\" auth login"}
        except Exception as e:
            st["claude-code"] = {"available": False, "cli": cli, "note": f"CLI check failed: {e}"}
    has_key = bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"))
    try:
        import anthropic  # noqa: F401
        sdk = True
    except Exception:
        sdk = False
    st["api"] = {"available": has_key and sdk, "model": API_MODEL,
                 "note": ("Uses ANTHROPIC_API_KEY (pay per token)." if has_key and sdk else
                          "Set ANTHROPIC_API_KEY before starting the server" if sdk else "pip install anthropic")}
    _status_cache.clear()
    _status_cache.update(st)
    return st


# ------------------------------------------------------------------ demo
def run_demo(agent, mission, ctx):
    t0 = time.time()
    res = agents.DEMO[agent](mission, ctx)
    return res, {"engine": "demo", "tool_calls": ctx.calls, "seconds": round(time.time() - t0, 2),
                 "input_tokens": None, "output_tokens": None, "cost_usd": None}


# ------------------------------------------------------------------ Claude API (official SDK, manual loop)
_fallback_ok = True


def run_api(agent, mission, ctx):
    global _fallback_ok
    import anthropic
    client = anthropic.Anthropic()
    t0 = time.time()
    msgs = [{"role": "user", "content": agents.user_prompt(mission)}]
    tin = tout = cread = cwrite = 0
    final_text = ""
    model = MODELS.get(agent, API_MODEL)
    haiku = "haiku" in model
    web_on = ctx.web_open and ctx.web_allowed()
    p_in, p_out = PRICE.get(model, (0, 0))
    searches = 0

    def spent():
        return (tin / 1e6 * p_in + cwrite / 1e6 * p_in * CACHE_WRITE_MULT + cread / 1e6 * CACHE_READ.get(model, p_in)
                + tout / 1e6 * p_out + searches * WEB_SEARCH_USD)
    kw = {}
    for _turn in range(ctx.limit + 4):
        if ctx.cost_left is not None and spent() >= ctx.cost_left:
            ctx.limit_hit = True
            ctx.emit("limit.cost", detail=f"run cost cap reached inside {agent} (${spent():.3f}) - stopped")
            break
        web_defs = tools.anthropic_web_tools(agent, ctx.web_left("search"), ctx.web_left("fetch"), model, ctx.mode, ctx.city) if web_on else []
        # research mode (route/city not covered): the connectors are known to have nothing, so only the web tools are offered
        tool_defs = web_defs if ctx.web_only else tools.anthropic_tool_defs(agent) + web_defs
        kw = dict(model=model, max_tokens=16000, system=agents.system_prompt(agent), messages=msgs,
                  output_config={"effort": "medium"})
        if tool_defs:
            kw["tools"] = tool_defs
        if agent in tools.WEB_KIND or agent == "activity-planner":
            # data agents: the tool list can grow mid-call (web opens), which invalidates earlier thinking blocks;
            # they search and copy, so thinking is off (cheaper too)
            kw["thinking"] = {"type": "disabled"} if haiku else ({"type": "between_tools"} if "sonnet" in model else {"type": "adaptive"})
        cache = {"cache_control": {"type": "ephemeral"}} if tool_defs else {}
        try:
            if _fallback_ok and not haiku:  # server-side refusal fallback (beta; not offered for Haiku)
                resp = client.beta.messages.create(betas=["server-side-fallback-2026-07-01"],
                                                   extra_body={"fallbacks": "default", **cache}, **kw)
            else:
                resp = client.messages.create(extra_body=cache, **kw)
        except anthropic.BadRequestError as e:
            if _fallback_ok and "fallback" in str(e).lower():
                _fallback_ok = False
                continue
            if "not accessible to our user agent" in str(e):
                # a site on the allowlist blocks Anthropic's crawler: respect it, drop it for this process, retry
                m = re.search(r"user agent: \[([^\]]*)\]", str(e))
                blocked = [d.strip(" '\"") for d in (m.group(1).split(",") if m else []) if d.strip(" '\"")]
                kind = tools.WEB_KIND.get(agent)
                if blocked and kind:
                    for d in blocked:
                        for lst in tools.WEB_SOURCES.values():
                            if d in lst:
                                lst.remove(d)
                    ctx.emit("source.blocked", detail=f"{', '.join(blocked)} blocks Anthropic's crawler - removed from the web allowlist, retrying")
                    continue
            raise
        tin += resp.usage.input_tokens
        tout += resp.usage.output_tokens
        cread += getattr(resp.usage, "cache_read_input_tokens", 0) or 0
        cwrite += getattr(resp.usage, "cache_creation_input_tokens", 0) or 0
        uses = [b for b in resp.content if b.type == "tool_use"]
        ctx.emit("model.turn", turn=_turn + 1, stop_reason=resp.stop_reason, input_tokens=resp.usage.input_tokens,
                 output_tokens=resp.usage.output_tokens, tool_uses=[u.name for u in uses], model=getattr(resp, "model", model))
        if resp.stop_reason == "refusal":
            final_text = ""
            ctx.emit("model.refusal", detail=str(getattr(resp, "stop_details", "") or "refusal"))
            break
        msgs.append({"role": "assistant", "content": resp.content})
        searches += _record_server_tools(resp.content, ctx)
        texts = [b.text for b in resp.content if b.type == "text"]
        if texts:
            final_text = "\n".join(texts)
        if resp.stop_reason == "pause_turn":       # long server-tool turn: send it back so the server continues
            continue
        if resp.stop_reason != "tool_use" or not uses:
            break
        results = []
        offered = {t.get("name") for t in tool_defs}
        for u in uses:
            if u.name not in offered:      # a model may emit a call for a tool it was not given in THIS call: never run it
                ctx.emit("tool.denied", tool=u.name, detail="not offered in this call")
                results.append({"type": "tool_result", "tool_use_id": u.id, "is_error": True,
                                "content": json.dumps({"error": f"{u.name} is not available in this call"})})
                continue
            ok, payload = ctx.tool(u.name, u.input)
            results.append({"type": "tool_result", "tool_use_id": u.id, "content": json.dumps(payload),
                            **({} if ok else {"is_error": True})})
        if not web_on and ctx.web_allowed():
            web_on = True
            kind = tools.WEB_KIND.get(agent)
            ctx.emit("fallback.open", reason="error", detail=f"all connectors failed - Tier 2 web enabled on approved {kind} sites "
                                                             f"within the run's web budget {ctx.web_budget}")
            results.append({"type": "text", "text": (
                f"RUNTIME NOTICE: every Tier-1 connector failed. Tier-2 web is now enabled (web_search max {ctx.web_budget.get('search', 0)}, "
                f"web_fetch max {ctx.web_budget.get('fetch', 0)} for the whole run), restricted to approved sites: "
                + ", ".join(tools.WEB_SOURCES[kind]) + ". Follow the Tier-2 rules in your instructions.")})
        msgs.append({"role": "user", "content": results})
    else:
        ctx.turn_cap_hit = True
        ctx.emit("loop.max_turns", detail=f"agent still calling tools after {ctx.limit + 4} model turns - stopped by the runtime")
    res = agents.extract_json(final_text)
    if res is None and final_text and kw and not ctx.turn_cap_hit and (ctx.cost_left is None or spent() < ctx.cost_left):
        # one repair turn: small models sometimes break brackets in the contract JSON
        msgs.append({"role": "user", "content": f"Your final JSON is not valid JSON ({agents.json_error(final_text)}). Reply with ONLY "
                                                "the corrected JSON object in one ```json block - same content. Do not call tools."})
        kw["messages"] = msgs
        try:
            resp = client.messages.create(**kw)
            tin += resp.usage.input_tokens
            tout += resp.usage.output_tokens
            res = agents.extract_json("\n".join(b.text for b in resp.content if b.type == "text"))
            ctx.emit("output.repair", ok=res is not None, detail="contract JSON repaired" if res else "repair failed")
        except Exception as e:
            ctx.emit("output.repair", ok=False, detail=f"{type(e).__name__}: {str(e)[:200]}")
    res = res or {"status": "failed", "options": [], "stop_reason": "model returned no parsable JSON",
                  "unknowns": [], "raw_text": final_text[-1500:]}
    return res, {"engine": "api", "model": model, "tool_calls": ctx.calls, "seconds": round(time.time() - t0, 2),
                 "input_tokens": tin + cread + cwrite, "output_tokens": tout, "cache_read_tokens": cread,
                 "web_searches": searches, "cost_usd": round(spent(), 4)}


def _record_server_tools(content, ctx):
    """Trace Anthropic-hosted web_search / web_fetch calls (they run on the server, not through ctx.tool)."""
    uses = {b.id: b for b in content if b.type == "server_tool_use" and b.name in ("web_search", "web_fetch")}
    n_search = 0
    for b in content:
        if b.type not in ("web_search_tool_result", "web_fetch_tool_result") or b.tool_use_id not in uses:
            continue
        u = uses[b.tool_use_id]
        c = b.content
        if isinstance(c, list):
            ok, detail = True, f"{len(c)} results: " + ", ".join(getattr(x, "url", "")[:60] for x in c[:3])
        else:
            err = getattr(c, "error_code", None)
            ok = err is None
            detail = f"error {err}" if err else "fetched " + str(getattr(c, "url", ""))[:80]
        ctx.record(u.name, u.input, ok, 0, detail)
        n_search += u.name == "web_search"
    return n_search


# ------------------------------------------------------------------ Claude Code CLI (subscription login)
def run_claude_code(agent, mission, ctx):
    cli = engine_status()["claude-code"].get("cli") or find_claude_cli()
    t0 = time.time()
    work = pathlib.Path(tempfile.mkdtemp(prefix=f"trip-{agent}-"))
    allowed = [] if ctx.web_only else [f"mcp__travel__{n}" for n in tools.client_tools(agent)]
    kinds = tools.WIDE_KIND if ctx.mode == "wide" else tools.WEB_KIND
    web = agent in kinds and (ctx.web_open or any(d in ctx.faults.get("down", []) for d in ("expedia", "edreams"))) \
        and "web" not in ctx.faults.get("down", []) and ctx.web_left("search") + ctx.web_left("fetch") > 0
    doms = tools.web_sources(kinds.get(agent), ctx.mode, ctx.city) if web else []
    if web:
        # domain rules: WebFetch is pre-approved ONLY for the approved domains; any other fetch needs a permission that
        # a non-interactive run cannot give -> denied. WebSearch has no domain rule in the CLI: its count is capped below
        # by --max-turns and checked afterwards (reported, not enforced per call).
        allowed += ["WebSearch"] + [f"WebFetch(domain:{d})" for d in doms] + [f"WebFetch(domain:*.{d})" for d in doms]
    calls_file = work / "calls.jsonl"
    cfg = {"mcpServers": {"travel": {"command": sys.executable,
                                     "args": ["-I", str(APP / "mcp_server.py"), "--agent", agent,
                                              "--faults", json.dumps(ctx.faults), "--limit", str(ctx.limit),
                                              "--log", str(calls_file)]}}}
    (work / "mcp.json").write_text(json.dumps(cfg), encoding="utf-8")
    (work / "system.md").write_text(agents.system_prompt(agent), encoding="utf-8")
    cli_model = "haiku" if "haiku" in MODELS.get(agent, "") else CLI_MODEL     # specialists on Haiku here too
    cmd = [cli, "-p", agents.user_prompt(mission), "--model", cli_model,
           "--system-prompt-file", str(work / "system.md"),
           "--mcp-config", str(work / "mcp.json"), "--strict-mcp-config",
           "--tools", "WebSearch,WebFetch" if web else "", "--allowedTools", ",".join(allowed),
           "--max-turns", str(ctx.limit + 4), "--output-format", "stream-json", "--verbose",
           "--no-session-persistence"]
    proc = subprocess.Popen(cmd, cwd=str(work), env=_clean_env(), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, encoding="utf-8", errors="replace")
    final, usage, cost = "", {}, None
    pending = {}
    try:
        for line in proc.stdout:
            try:
                ev = json.loads(line)
            except Exception:
                continue
            if ev.get("type") == "assistant":
                content = ev.get("message", {}).get("content", [])
                ctx.emit("model.turn", turn=None, stop_reason=ev.get("message", {}).get("stop_reason"),
                         tool_uses=[b.get("name", "").replace("mcp__travel__", "") for b in content if b.get("type") == "tool_use"])
                for b in content:
                    if b.get("type") == "tool_use":
                        pending[b["id"]] = (b["name"].replace("mcp__travel__", ""), b.get("input"), time.time())
                    elif b.get("type") == "text":
                        final = b.get("text", "") or final
            elif ev.get("type") == "user":
                for b in ev.get("message", {}).get("content", []) or []:
                    if isinstance(b, dict) and b.get("type") == "tool_result" and b.get("tool_use_id") in pending:
                        name, args, ts = pending.pop(b["tool_use_id"])
                        txt = b.get("content")
                        txt = txt if isinstance(txt, str) else json.dumps(txt)
                        ok = not b.get("is_error")
                        if "limit" in txt and "reached" in txt:
                            ctx.limit_hit = True
                        ctx.record(name, args, ok, int((time.time() - ts) * 1000), "ok" if ok else txt[:160])
            elif ev.get("type") == "result":
                final = ev.get("result") or final
                usage = ev.get("usage") or {}
                cost = ev.get("total_cost_usd")
        proc.wait(timeout=600)
    finally:
        if proc.poll() is None:
            proc.kill()
    err = proc.stderr.read()[-800:] if proc.stderr else ""
    res = agents.extract_json(final)
    if res is None:
        res = {"status": "failed", "options": [], "unknowns": [], "stop_reason": "no parsable JSON from Claude Code",
               "raw_text": (final or err)[-1500:]}
    shutil.rmtree(work, ignore_errors=True)
    return res, {"engine": "claude-code", "model": cli_model, "tool_calls": ctx.calls, "web_domains": doms,
                 "seconds": round(time.time() - t0, 2),
                 "input_tokens": (usage.get("input_tokens", 0) + usage.get("cache_read_input_tokens", 0)
                                  + usage.get("cache_creation_input_tokens", 0)) if usage else None,
                 "output_tokens": usage.get("output_tokens") if usage else None,
                 "cost_usd": cost, "cost_note": ("API-equivalent estimate; on the login engine it is a size indicator, not a bill"
                                                 if cost is not None else None)}


RUNNERS = {"demo": run_demo, "api": run_api, "claude-code": run_claude_code}


def run_agent(engine, agent, mission, ctx):
    return RUNNERS[engine](agent, mission, ctx)
