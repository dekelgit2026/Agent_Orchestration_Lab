/* Architecture view: lane diagram for Local / Operational, live + replay animation of a run, gap analysis. */
const Arch = window.Arch = (() => {
  let data = null, mode = "local", selected = null, speed = 350, playing = null, counts = {};
  const KIND_C = {client: "#60a5fa", output: "var(--val)", orchestrator: "var(--orch)", validator: "var(--val)", engine: "var(--store)",
                  tool: "var(--tool)", store: "var(--store)"};
  const STATUS_LBL = {ready: "Ready", partial: "Partial", missing: "Missing"};

  async function load() { if (!data) data = await (await fetch("/api/architecture")).json(); }

  function colorOf(n) {
    if (mode === "operational") return null;
    if (n.kind === "agent") return App.META[n.id].c;
    return KIND_C[n.kind] || "var(--tool)";
  }

  async function render() {
    await load();
    const d = data[mode];
    $("archSub").textContent = mode === "local"
      ? "How the orchestration is wired on this machine today. Replay a run to watch delegation, tool calls, validation and re-delegation move through it."
      : "What a hosted, multi-user version needs. Colour = readiness: green exists today, amber partly there, red dashed missing. Click any box for the gap.";
    $("replayBar").style.display = mode === "local" ? "" : "none";
    $("lanes").style.gridTemplateColumns = `repeat(${d.lanes.length},1fr)`;
    $("lanes").innerHTML = d.lanes.map(l => `<div class="lane" data-lane="${l.id}"><h4>${l.label}</h4>${
      d.nodes.filter(n => n.lane === l.id).map(n => {
        const c = colorOf(n);
        return `<div class="node ${mode === "operational" ? "st-" + n.status : ""}" id="n-${n.id}" data-id="${n.id}" ${c ? `style="--c:${c}"` : ""}>
          <div class="nl">${App.esc(n.label)}</div><div class="ns">${App.esc(n.sub || "")}</div>
          ${mode === "operational" ? `<span class="badge pill ${n.status}">${STATUS_LBL[n.status]}</span>` : '<span class="cnt"></span>'}</div>`;
      }).join("")}</div>`).join("");
    document.querySelectorAll("#lanes .lane").forEach(l => { l.style.justifyContent = "center"; });
    document.querySelectorAll("#lanes .node").forEach(el => el.onclick = () => select(el.dataset.id));
    requestAnimationFrame(drawWires);
    legend(); extra(); gaps();
    select(selected && d.nodes.find(n => n.id === selected) ? selected : d.nodes[mode === "local" ? 2 : 0].id);
    if (mode === "local") applyCounts();
  }

  /* ---------------- wires */
  function rel(el) {
    const c = $("canvas").getBoundingClientRect(), r = el.getBoundingClientRect();
    return {x: r.left - c.left, y: r.top - c.top, w: r.width, h: r.height};
  }
  function pathFor(a, b) {
    const A = rel(a), B = rel(b);
    if (Math.abs(A.x - B.x) < 5) { // same lane: vertical, bulge out to the left
      const top = A.y < B.y, x = A.x, y1 = top ? A.y + A.h : A.y, y2 = top ? B.y : B.y + B.h;
      return `M${x + 18},${y1} C${x - 30},${y1 + (top ? 20 : -20)} ${x - 30},${y2 + (top ? -20 : 20)} ${x + 18},${y2}`;
    }
    const fwd = B.x > A.x;
    const x1 = fwd ? A.x + A.w : A.x, y1 = A.y + A.h / 2, x2 = fwd ? B.x : B.x + B.w, y2 = B.y + B.h / 2;
    const dx = Math.max(40, Math.abs(x2 - x1) / 2) * (fwd ? 1 : -1);
    return `M${x1},${y1} C${x1 + dx},${y1} ${x2 - dx},${y2} ${x2},${y2}`;
  }
  function drawWires() {
    const d = data[mode], svg = $("wires");
    const edges = d.edges.slice();
    if (mode === "local") edges.push({from: "validator", to: "orchestrator", kind: "verdict", id: "loop"});
    svg.innerHTML = edges.map(e => {
      const a = $("n-" + e.from), b = $("n-" + e.to);
      if (!a || !b) return "";
      const p = pathFor(a, b);
      return `<path id="w-${e.from}--${e.to}" class="k-${e.kind || "plain"}" d="${p}" ${e.id === "loop" ? 'style="opacity:.0"' : ""}/>`;
    }).join("");
  }
  window.addEventListener("resize", () => data && document.querySelector("#v-arch.on") && drawWires());

  function legend() {
    $("archLegend").innerHTML = mode === "local"
      ? `<span><i class="sw" style="background:var(--orch)"></i>orchestrator</span><span><i class="sw" style="background:var(--flight)"></i>flight</span><span><i class="sw" style="background:var(--hotel)"></i>hotel</span><span><i class="sw" style="background:var(--act)"></i>activity</span><span><i class="sw" style="background:var(--val)"></i>validator</span><span><i class="sw" style="background:var(--warn)"></i>re-delegation</span>`
      : "";
  }

  /* ---------------- side panels */
  function select(id) {
    selected = id;
    document.querySelectorAll("#lanes .node").forEach(el => el.classList.toggle("sel", el.dataset.id === id));
    const n = data[mode].nodes.find(x => x.id === id); if (!n) return;
    if (mode === "local") {
      $("detail").innerHTML = `<div class="ptitle">Component</div><h3 style="margin:0 0 2px">${App.esc(n.label)}</h3><div class="muted mono" style="font-size:12px">${App.esc(n.file)}</div>
        <div class="k">What it does</div><p>${App.esc(n.desc)}</p>
        ${counts[id] ? `<div class="k">In the replayed run</div><p>${counts[id]} event(s) touched this component.</p>` : ""}`;
    } else {
      $("detail").innerHTML = `<div class="ptitle">Gap analysis</div><div style="display:flex;gap:8px;align-items:center"><h3 style="margin:0">${App.esc(n.label)}</h3><span class="pill ${n.status}">${STATUS_LBL[n.status]}</span><span class="pill">effort ${n.effort}</span></div>
        <div class="muted" style="font-size:12px;margin-top:2px">${App.esc(n.category)}</div>
        <div class="k">Local today</div><p>${App.esc(n.local)}</p>
        <div class="k">Needed to go operational</div><p>${App.esc(n.needed)}</p>
        <div class="k">Why it matters</div><p class="muted">${App.esc(n.why)}</p>`;
    }
  }

  function extra() {
    if (mode === "local") {
      $("archExtra").innerHTML = `<div class="ptitle">How a run flows (CLAUDE.md)</div><ol class="steps">
        <li><b>Intake</b> - required fields present? If not, ask once and stop. Optional fields get defaults.</li>
        <li><b>Plan</b> - flight + hotel are required; activities are optional and skipped if switched off or the notes say flight + hotel only.</li>
        <li><b>Budget split</b> - 40/40/20, or 50/50 without activities.</li>
        <li><b>Fan out</b> - the needed agents run in parallel, each with its own Mission and tool allowlist.</li>
        <li><b>Validate</b> - results saved to runs/&lt;id&gt;/, check_trip.py decides PASS/FAIL.</li>
        <li><b>Decide</b> - finish, re-delegate only the failing agent, reallocate unused budget, or stop if a retry cannot help.</li>
        <li><b>Quality + follow-up</b> - unrated hotels rank below rated ones, red flags listed; then the area guide runs <i>sequentially</i> for the chosen hotel.</li>
        <li><b>Assemble</b> - final plan + 10-line summary, unknowns kept as unknown.</li>
        <li><b>Trace</b> - every step appended to trace.jsonl.</li></ol>
        <div class="muted" style="font-size:12px">Limits enforced in code: 12 agent calls, 2 re-delegation rounds, 8-10 tool calls per agent.</div>`;
      return;
    }
    const ns = data.operational.nodes, c = s => ns.filter(n => n.status === s).length, T = ns.length;
    $("archExtra").innerHTML = `<div class="ptitle">Operational readiness</div>
      <div style="display:flex;align-items:baseline;gap:8px"><b style="font-size:26px">${Math.round((c("ready") + c("partial") * 0.5) / T * 100)}%</b><span class="muted">weighted (partial = half)</span></div>
      <div class="meter"><span style="width:${c("ready") / T * 100}%;background:var(--ok)"></span><span style="width:${c("partial") / T * 100}%;background:var(--warn)"></span><span style="width:${c("missing") / T * 100}%;background:var(--bad)"></span></div>
      <div class="legend"><span><i style="background:var(--ok)"></i>${c("ready")} ready</span><span><i style="background:var(--warn)"></i>${c("partial")} partial</span><span><i style="background:var(--bad)"></i>${c("missing")} missing</span></div>
      <div class="ptitle" style="margin-top:16px">Suggested path (not done)</div><ol class="steps">
        <li><b>Secure & host</b> - secrets manager, auth, gateway limits, container + CI/CD, staging.</li>
        <li><b>Real data</b> - supplier contracts + flight/hotel/activity APIs replacing fixtures, cache with short TTL.</li>
        <li><b>Scale & state</b> - job queue + workers, database for runs/traces/users.</li>
        <li><b>Observe & control cost</b> - OpenTelemetry, dashboards, alerts, hard spend caps.</li>
        <li><b>Quality gates</b> - eval CI on the case set, guardrails in code, booking hand-off with human confirmation.</li></ol>`;
  }

  function gaps() {
    if (mode !== "operational") { $("gapSection").innerHTML = ""; return; }
    const cats = {};
    data.operational.nodes.forEach(n => (cats[n.category] = cats[n.category] || []).push(n));
    $("gapSection").innerHTML = `<div class="ptitle" style="margin-top:22px">Gap list by area</div><div class="gapgrid">${
      Object.entries(cats).map(([cat, ns]) => {
        const worst = ns.some(n => n.status === "missing") ? "missing" : ns.some(n => n.status === "partial") ? "partial" : "ready";
        return `<div class="gap"><h5>${App.esc(cat)} <span class="pill ${worst}">${STATUS_LBL[worst]}</span></h5><ul>${ns.map(n => `<li><b>${App.esc(n.label)}</b> <span class="muted">(${n.status}, ${n.effort})</span> - ${App.esc(n.needed.split(".")[0])}.</li>`).join("")}</ul></div>`;
      }).join("")}</div>`;
  }

  /* ---------------- animation */
  const toolNode = t => t.startsWith("expedia") ? "conn-expedia" : t.startsWith("edreams") ? "conn-edreams"
    : /^(web_search|web_fetch|WebSearch|WebFetch)$/.test(t) ? "web-fallback" : t === "search_nearby" ? "src-nearby" : "src-activities";
  const agentFor = (actor, tool) => actor !== "trip-solo" ? actor
    : tool ? (tool.includes("flight") ? "flight-searcher" : tool.includes("hotel") ? "hotel-searcher" : "activity-planner") : null;
  function node(id) { return $("n-" + id); }
  function flash(id, cls = "active", ms = 1100) {
    const el = node(id); if (!el) return;
    el.classList.add(cls); clearTimeout(el._t);
    if (cls === "active") el._t = setTimeout(() => el.classList.remove("active"), ms);
  }
  function flow(from, to, color, ms = 900, cls = "flow") {
    const p = $(`w-${from}--${to}`) || $(`w-${to}--${from}`); if (!p) return;
    p.style.setProperty("--fc", color); p.style.opacity = 1; p.classList.add(cls); clearTimeout(p._t);
    p._t = setTimeout(() => { p.classList.remove(cls); if (p.id === "w-validator--orchestrator") p.style.opacity = 0; }, ms);
  }
  function bump(id) { counts[id] = (counts[id] || 0) + 1; const c = node(id)?.querySelector(".cnt"); if (c) c.textContent = counts[id] + "x"; }
  function applyCounts() { Object.keys(counts).forEach(id => { const c = node(id)?.querySelector(".cnt"); if (c) c.textContent = counts[id] + "x"; }); }
  function reset() {
    counts = {};
    document.querySelectorAll("#lanes .node").forEach(n => { n.classList.remove("active", "done", "error"); const c = n.querySelector(".cnt"); if (c) c.textContent = ""; });
  }
  function caption(e) {
    $("caption").innerHTML = `<span class="mono muted" style="font-size:11.5px">${(+e.t).toFixed(2)}s</span><span class="who" style="color:${App.actorColor(e.actor)}">${App.esc(e.actor)}</span><span>${App.evText(e)}</span>`;
  }

  function apply(e) {
    if (mode !== "local" || !node("orchestrator")) return;
    const A = e.actor, k = e.action;
    caption(e);
    if (k === "start" || k === "intake.ok" || k === "intake.needs_input") {
      flow("user", "orchestrator", "#60a5fa"); flash("user"); flash("orchestrator"); bump("orchestrator");
      if (k === "intake.needs_input") node("orchestrator").classList.add("error");
    } else if (k === "budget.split" || k === "fan_out.done") { flash("orchestrator"); }
    else if (k === "delegate") {
      const ag = e.agent === "trip-solo" ? ["flight-searcher", "hotel-searcher", "activity-planner"] : [e.agent];
      ag.forEach(a => { flow("orchestrator", a, App.actorColor(a)); flash(a, "active", 2400); node(a)?.classList.remove("done", "error"); bump(a); });
      flow("engine", ag[0], "var(--store)"); flash("engine");
    } else if (k === "tool.call") {
      const a = agentFor(A, e.tool), t = toolNode(e.tool);
      flow(a, t, e.ok ? App.actorColor(a) : "var(--bad)"); flash(a); bump(t);
      if (e.ok) flash(t); else { node(t).classList.add("error"); setTimeout(() => node(t)?.classList.remove("error"), 1500); }
    } else if (k === "fallback.open") {
      const a = agentFor(A); flow(a, "web-fallback", "var(--warn)", 1400); flash("web-fallback", "active", 1800);
    } else if (k.startsWith("loop") || k === "tool.limit" || k === "exception") {
      const a = agentFor(A); if (a) node(a)?.classList.add("error");
    } else if (k === "result") {
      const ag = A === "trip-solo" ? ["flight-searcher", "hotel-searcher", "activity-planner"] : [A];
      ag.forEach(a => { flow(a, "orchestrator", App.actorColor(a)); node(a)?.classList.add(e.status === "success" ? "done" : "error"); });
    } else if (k === "check_trip") {
      flow("orchestrator", "validator", "var(--val)"); flash("validator"); bump("validator");
      node("validator").classList.toggle("error", !e.passed); if (e.passed) node("validator").classList.add("done");
    } else if (k === "decide.redelegate" || k === "re_delegate") {
      flow("validator", "orchestrator", "var(--warn)", 1600, "loop"); flash("orchestrator");
      if (e.agent) flow("orchestrator", e.agent, "var(--warn)", 1400);
    } else if (k.startsWith("decide")) { flash("orchestrator"); }
    else if (k === "assemble") { flow("orchestrator", "final", "var(--val)"); flash("final"); }
    else if (k === "finish") {
      flow("orchestrator", "trace", "var(--store)"); flash("trace"); bump("trace");
      node("final").classList.add(e.status === "success" ? "done" : "error");
      node("orchestrator").classList.add(e.status === "success" ? "done" : "error");
    }
  }

  async function replay(events) {
    if (playing) { clearTimeout(playing); playing = null; }
    reset();
    const evs = events.filter(e => e.action !== "model.turn");
    let i = 0;
    $("replayBtn").textContent = "■ Stop";
    const step = () => {
      if (i >= evs.length) { playing = null; $("replayBtn").innerHTML = "&#9654; Replay"; return; }
      apply(evs[i++]); playing = setTimeout(step, speed);
    };
    step();
  }

  /* live queue (Mission Control runs) */
  let q = [], qt = null;
  App.listeners.push((evs, snap, kind) => {
    if (kind === "reset") { q = []; if (data) reset(); return; }
    if (kind !== "live" || !data || mode !== "local") return;
    q.push(...evs.filter(e => e.action !== "model.turn"));
    if (!qt) { const tick = () => { if (!q.length) { qt = null; return; } apply(q.shift()); qt = setTimeout(tick, 160); }; tick(); }
  });

  App.seg("archMode", v => { mode = v; render(); });
  App.seg("speedSeg", v => { speed = +v; });
  $("replayBtn").onclick = async () => {
    if (playing) { clearTimeout(playing); playing = null; $("replayBtn").innerHTML = "&#9654; Replay"; return; }
    const id = $("replaySel").value; if (!id) return;
    const s = (App.current && App.current.id === id && App.current.final) ? App.current : await App.fetchRun(id);
    replay(s.events || []);
  };
  return {render};
})();
