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
import threading
import time
from datetime import datetime, timezone

import agents
import tools

APP = pathlib.Path(__file__).resolve().parent
API_MODEL = os.environ.get("TRAVEL_API_MODEL", "claude-sonnet-5-5")   # default / judgement model
FAST_MODEL = os.environ.get("SHOPIQ_FAST_MODEL", "claude-haiku-5-5")   # extraction agents (20x cheaper per token)
# V2 lean cost design: agents that only look up and copy data run on Haiku; the recommender (judgement) stays on Sonnet.
# Set SHOPIQ_FAST_MODEL=claude-sonnet-5-5 to put every agent back on Sonnet (the evaluation compares both).
MODELS = {"product-scout": FAST_MODEL, "deal-hunter": FAST_MODEL, "review-analyst": FAST_MODEL,
          "recommender": API_MODEL, "shop-solo": API_MODEL}
WEB_SEARCH_USD = 0.01        # per web search (approx. list price; verify on the pricing page) - page fetches have no fee
CLI_MODEL = os.environ.get("TRAVEL_CLI_MODEL", "sonnet")
PRICE = {"claude-sonnet-5-5": (2.0, 10.0), "claude-opus-5-5": (4.0, 20.0), "claude-haiku-5-5": (0.10, 0.50)}   # $/MTok in, out
CACHE_READ = {"claude-sonnet-5-5": 0.10, "claude-opus-5-5": 0.20, "claude-haiku-5-5": 0.01}   # $/MTok
CACHE_WRITE_MULT = 1.25                                                                     # 5-minute cache writes
HAIKU_LONG, HAIKU_LONG_MULT = 100_000, 5      # Haiku 5.5: a prompt over 100k tokens costs 5x


def call_cost(model, tin, tout, cread=0, cwrite=0, searches=0):
    """$ of one model call. An unknown model is an error: without a price no cap can hold."""
    p_in, p_out = PRICE[model]
    usd = (tin * p_in + cwrite * p_in * CACHE_WRITE_MULT + cread * CACHE_READ[model] + tout * p_out) / 1e6
    if "haiku" in model and tin + cread + cwrite > HAIKU_LONG:
        usd *= HAIKU_LONG_MULT
    return usd + searches * WEB_SEARCH_USD


class Wallet:
    """A $ limit that holds BEFORE the money is spent: each model call first reserves its worst case, then pays the real
    cost. Agents that run at the same time share it. `parent` is a second limit (the day) that must also agree."""

    def __init__(self, cap, parent=None, daily=False):
        self.cap, self.parent, self.daily = cap, parent, daily
        self.spent = self.held = 0.0
        self.day = self.today()
        self.lock = threading.RLock()

    @staticmethod
    def today():
        return datetime.now(timezone.utc).strftime("%Y-%m-%d")

    def left(self):
        with self.lock:
            if self.daily and self.day != self.today():
                self.day, self.spent = self.today(), 0.0
            own = self.cap - self.spent - self.held
        return min(own, self.parent.left()) if self.parent else own

    def hold(self, usd):
        with self.lock:
            if usd > self.left() or (self.parent and not self.parent.hold(usd)):
                return False
            self.held += usd
            return True

    def hold_call(self, fixed, p_out, want, least):
        """Reserve `fixed` $ plus as many output tokens as fit (least..want). Returns (held $, max_tokens) or None."""
        with self.lock:
            n = min(want, int((self.left() - fixed) / p_out * 1e6))
            usd = fixed + n * p_out / 1e6
            return (usd, n) if n >= least and self.hold(usd) else None

    def settle(self, held, real):
        with self.lock:
            self.held = max(0.0, self.held - held)
            self.spent += real
        if self.parent:
            self.parent.settle(held, real)


DAY = None      # the live address sets a daily Wallet here; None on a laptop


class Ctx:
    """Per agent-call context: enforces the tool-call limit in code and traces every call."""

    def __init__(self, agent, faults, limit, emit, web_open=False, web_budget=None, cost_left=None, wallet=None):
        self.agent, self.faults, self.limit, self.emit = agent, faults or {}, limit, emit
        self.web_open = web_open                  # research mode: the orchestrator opened the web for a stated reason
        self.web_budget = web_budget if web_budget is not None else {"search": 3, "fetch": 3}   # shared by the whole RUN
        self.wallet = wallet or Wallet(cost_left if cost_left is not None else 1e9)    # the run's cost cap
        self.calls = 0
        self.errors = 0
        self.repeats = 0
        self.limit_hit = False
        self.turn_cap_hit = False
        self.cost_stop = False
        self._seen = {}
        self._conn = {}            # connector tool -> {"ok": n, "fail": n}
        self.fallback_used = False
        self.web_calls = 0
        self.log = []              # (tool, args, ok, payload) - lets code salvage a result when the model's JSON is invalid

    def fallback_open(self):
        """Tier 2 opens only when EVERY Tier-1 connector of this agent has failed and none succeeded,
        and web access is not itself faulted."""
        conns = tools.CONNECTOR_TOOLS.get(self.agent, [])
        if not conns or "web" in self.faults.get("down", []):
            return False
        return all(self._conn.get(c, {}).get("fail", 0) > 0 for c in conns) and \
            not any(self._conn.get(c, {}).get("ok", 0) for c in conns)

    def web_allowed(self):
        """Web is allowed when the orchestrator opened research for this call, or (V1 rule) every connector failed -
        and only while the run's shared web budget lasts."""
        if "web" in self.faults.get("down", []):
            return False
        if self.web_budget.get("search", 0) <= 0 and self.web_budget.get("fetch", 0) <= 0:
            return False
        return self.web_open or self.fallback_open()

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
            why = "the run's web budget is used up" if self.web_budget.get("search", 0) <= 0 else \
                "Tier 2 web is opened only by the orchestrator (research) or after every connector failed"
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
    """Environment for `claude -p`: LOGIN ONLY - the API key loaded from .env is removed (it was passed through in V1)."""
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
            st["claude-code"] = {"available": logged, "cli": cli,
                                 "note": "Logged in - uses your Claude subscription." if logged else
                                 f"CLI found but not logged in. Run:  & \"{cli}\" auth login"}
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
    client = anthropic.Anthropic(timeout=120, max_retries=1)
    t0 = time.time()
    msgs = [{"role": "user", "content": agents.user_prompt(mission)}]
    tin = tout = cread = cwrite = 0
    usd = 0.0
    final_text = ""
    model = MODELS.get(agent, API_MODEL)
    haiku = "haiku" in model
    web_on = ctx.web_allowed() and ctx.web_open
    p_in, p_out = PRICE[model]
    searches = 0

    def ask(create, web, **kw):
        """One model call, paid from the run's wallet. None = its worst case does not fit in what is left."""
        nonlocal tin, tout, cread, cwrite, searches, usd
        size = len(json.dumps([kw["system"], kw["messages"], kw.get("tools")], default=str, ensure_ascii=False).encode("utf-8"))
        n_in = size / 2 + 500                                  # bytes/2: more tokens than any normal text really has
        fixed = call_cost(model, 0, 0, cwrite=n_in)
        if web:                                                # server-side web turns also read whole pages
            fixed += ctx.web_budget.get("search", 0) * WEB_SEARCH_USD + 200_000 * p_in / 1e6
        got = ctx.wallet.hold_call(fixed, p_out, kw["max_tokens"], 1500)
        if not got:
            ctx.limit_hit = ctx.cost_stop = True
            ctx.emit("limit.cost", detail=f"cost limit: ${max(0, ctx.wallet.left()):.3f} left, not enough for the next "
                                          f"{agent} call - stopped before spending it")
            return None
        held, kw["max_tokens"] = got
        real = held                                            # no clear answer (timeout): count the worst case
        try:
            resp = create(**kw)
            u = resp.usage
            cr, cw = getattr(u, "cache_read_input_tokens", 0) or 0, getattr(u, "cache_creation_input_tokens", 0) or 0
            ns = getattr(getattr(u, "server_tool_use", None), "web_search_requests", 0) or 0
            real = call_cost(model, u.input_tokens, u.output_tokens, cr, cw, ns)
            tin, tout, cread, cwrite, searches = tin + u.input_tokens, tout + u.output_tokens, cread + cr, cwrite + cw, searches + ns
            return resp
        except anthropic.APIStatusError:
            real = 0.0                                         # refused by the API: not billed
            raise
        finally:
            usd += real
            ctx.wallet.settle(held, real)

    for _turn in range(ctx.limit + 4):
        web_defs = tools.anthropic_web_tools(agent, ctx.web_budget.get("search", 0), ctx.web_budget.get("fetch", 0), model, (ctx.faults or {}).get("_sources")) if web_on else []
        # research mode: the connectors were already used by this run, so the call gets the web tools only
        tool_defs = web_defs if ctx.web_open else tools.anthropic_tool_defs(agent) + web_defs
        kw = dict(model=model, max_tokens=16000, system=agents.system_prompt(agent),
                  messages=msgs, output_config={"effort": "medium"})
        if agent in tools.WEB_KIND:
            # Data agents: their tool list can grow mid-call (web opens), which invalidates earlier thinking blocks.
            # They extract and copy, so thinking is switched off (cheaper too). The recommender keeps adaptive thinking.
            if haiku:
                kw["thinking"] = {"type": "disabled"}
            elif "sonnet" in model:
                kw["thinking"] = {"type": "between_tools"}
        if tool_defs:
            kw["tools"] = tool_defs
        # prompt caching pays off when a call takes several turns (tool loop); a one-shot call (recommender) would only
        # pay the cache-write premium, so it is not cached
        cache = {"cache_control": {"type": "ephemeral"}} if tool_defs else {}
        try:
            # server-side refusal fallback (beta; not offered for Haiku). Off when a daily limit is set: it may switch to a
            # more expensive model in the middle of a call.
            if _fallback_ok and not haiku and DAY is None:
                resp = ask(client.beta.messages.create, bool(web_defs), betas=["server-side-fallback-2026-07-01"],
                           extra_body={"fallbacks": "default", **cache}, **kw)
            else:
                resp = ask(client.messages.create, bool(web_defs), extra_body=cache, **kw)
            if resp is None:
                break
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
        cr = getattr(resp.usage, "cache_read_input_tokens", 0) or 0
        cw = getattr(resp.usage, "cache_creation_input_tokens", 0) or 0
        uses = [b for b in resp.content if b.type == "tool_use"]
        ctx.emit("model.turn", turn=_turn + 1, stop_reason=resp.stop_reason, input_tokens=resp.usage.input_tokens,
                 output_tokens=resp.usage.output_tokens, cache_read=cr, cache_write=cw, tool_uses=[u.name for u in uses], model=getattr(resp, "model", model))
        if resp.stop_reason == "refusal":
            final_text = ""
            ctx.emit("model.refusal", detail=str(getattr(resp, "stop_details", "") or "refusal"))
            break
        msgs.append({"role": "assistant", "content": resp.content})
        _record_server_tools(resp.content, ctx)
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
            if u.name not in offered:     # a model may emit a call for a tool it was not given in THIS call: never run it
                ctx.emit("tool.denied", tool=u.name, detail="not offered in this call" + (" (research mode: web only)" if ctx.web_open else ""))
                results.append({"type": "tool_result", "tool_use_id": u.id, "is_error": True, "content": json.dumps(
                    {"error": f"{u.name} is not available in this call" + ("; research mode: use web_search / web_fetch" if ctx.web_open else "")})})
                continue
            ok, payload = ctx.tool(u.name, u.input)
            results.append({"type": "tool_result", "tool_use_id": u.id, "content": json.dumps(payload),
                            **({} if ok else {"is_error": True})})
        if not web_on and ctx.web_allowed():
            web_on = True
            kind = tools.WEB_KIND.get(agent)
            ctx.emit("fallback.open", reason="error", detail=f"all connectors failed - Tier 2 web enabled on approved {kind} sites "
                                             f"({len(tools.WEB_SOURCES[kind])} domains) within the run's web budget {ctx.web_budget}")
            results.append({"type": "text", "text": (
                f"RUNTIME NOTICE: every Tier-1 connector failed. Tier-2 web is now enabled: web_search (max {ctx.web_budget.get('search', 0)}) "
                f"and web_fetch (max {ctx.web_budget.get('fetch', 0)}) for the whole run, restricted to approved sites: "
                + ", ".join(tools.WEB_SOURCES[kind]) + ". Follow the Tier-2 rules in your instructions.")})
        msgs.append({"role": "user", "content": results})
    else:
        ctx.turn_cap_hit = True
        ctx.emit("loop.max_turns", detail=f"agent still calling tools after {ctx.limit + 4} model turns - stopped by the runtime")
    res = agents.extract_json(final_text)
    if res is None and final_text and not ctx.turn_cap_hit and not ctx.limit_hit:
        # one repair turn: small models sometimes break brackets in a long contract JSON. Same tools list (cache/thinking stay valid).
        msgs.append({"role": "user", "content": f"Your final JSON is not valid JSON ({agents.json_error(final_text)}). Reply with ONLY "
                                                "the corrected JSON object in one ```json block - same content, fix brackets and quotes. "
                                                "Do not call tools."})
        kw["messages"] = msgs
        try:
            resp = ask(client.messages.create, False, extra_body={"cache_control": {"type": "ephemeral"}}, **kw)
            res = agents.extract_json("\n".join(b.text for b in resp.content if b.type == "text")) if resp else None
            ctx.emit("output.repair", ok=res is not None, detail="contract JSON repaired with one retry" if res else "repair failed")
            if res is not None:
                res.setdefault("unknowns", []).append("runtime: contract JSON was invalid and was repaired with one retry")
        except Exception as e:     # the repair is best effort; the original failure stands
            ctx.emit("output.repair", ok=False, detail=f"{type(e).__name__}: {str(e)[:200]}")
    res = res or {"status": "failed", "options": [], "stop_reason": "model returned no parsable JSON",
                  "unknowns": [], "raw_text": final_text[-1500:]}
    return res, {"engine": "api", "model": model, "tool_calls": ctx.calls, "seconds": round(time.time() - t0, 2),
                 "input_tokens": tin + cread + cwrite, "output_tokens": tout, "cache_read_tokens": cread, "cache_write_tokens": cwrite,
                 "web_searches": searches, "cost_usd": round(usd, 4),
                 "cost_without_cache_usd": round((tin + cread + cwrite) / 1e6 * p_in + tout / 1e6 * p_out + searches * WEB_SEARCH_USD, 4)}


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
    work = pathlib.Path(tempfile.mkdtemp(prefix=f"shop-{agent}-"))
    allowed = [f"mcp__travel__{n}" for n in tools.client_tools(agent)]
    web = agent in tools.WEB_KIND and ctx.web_open and ctx.web_allowed()
    if web:
        allowed += ["WebSearch", "WebFetch"]
    calls_file = work / "calls.jsonl"
    cfg = {"mcpServers": {"travel": {"command": sys.executable,
                                     "args": ["-I", str(APP / "mcp_server.py"), "--agent", agent,
                                              "--faults", json.dumps(ctx.faults), "--limit", str(ctx.limit),
                                              "--log", str(calls_file)]}}}
    (work / "mcp.json").write_text(json.dumps(cfg), encoding="utf-8")
    (work / "system.md").write_text(agents.system_prompt(agent), encoding="utf-8")
    cmd = [cli, "-p", agents.user_prompt(mission), "--model", CLI_MODEL,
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
    return res, {"engine": "claude-code", "model": CLI_MODEL, "tool_calls": ctx.calls,
                 "seconds": round(time.time() - t0, 2),
                 "input_tokens": (usage.get("input_tokens", 0) + usage.get("cache_read_input_tokens", 0)
                                  + usage.get("cache_creation_input_tokens", 0)) if usage else None,
                 "output_tokens": usage.get("output_tokens") if usage else None,
                 "cost_usd": cost, "cost_note": "subscription (API-equivalent estimate)" if cost else None}


RUNNERS = {"demo": run_demo, "api": run_api, "claude-code": run_claude_code}


def run_agent(engine, agent, mission, ctx):
    return RUNNERS[engine](agent, mission, ctx)
