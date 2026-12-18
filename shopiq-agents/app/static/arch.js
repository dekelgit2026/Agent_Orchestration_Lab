/* Architecture view: lane diagram for Local / Operational, live + replay animation of a run, gap analysis. */
const Arch = window.Arch = (() => {
  let data = null, mode = "local", scope = "local", era = "before", selected = null, speed = 350, playing = null, counts = {}, zoom = 1;
  const isOps = () => mode === "operational" || mode === "operational2";
  const isLive = () => mode === "live";
  const LIVE_LBL = {ready: "Live", partial: "Partly live", missing: "Not live"};
  const isAdded = n => (mode === "watcher" || mode === "operational2") && n.change && n.change !== "unchanged";
  const KIND_C = {supervisor: "#f472b6", check: "var(--warn)", client: "#60a5fa", output: "var(--val)", orchestrator: "var(--orch)", validator: "var(--val)", engine: "var(--store)",
                  tool: "var(--tool)", store: "var(--store)"};
  const STATUS_LBL = {ready: "Ready", partial: "Partial", missing: "Missing"};

  async function load() { if (!data) data = await (await fetch("/api/architecture")).json(); }

  function colorOf(n) {
    if (isOps()) return null;
    if (isLive()) return null;
    if (n.kind === "agent") return App.META[n.id].c;
    if (n.kind === "orchestrator") return "var(--orch)";
    return KIND_C[n.kind] || "var(--tool)";
  }

  async function render() {
    await load();
    const d = data[mode];
    $("archSub").textContent = isLive()
      ? "LIVE NOW: what really runs on Render and n8n today. Every run lights up its path step by step: Mission Control searches while they run, n8n and Autopilot runs within 5 seconds. Click any box for what is live and what is not."
      : mode === "local"
      ? "BEFORE (V2, Meeting 8): the shopper types a need and presses Run; the code orchestrator drives 4 agents. Replay a run to watch delegation, tool calls, validation and re-delegation."
      : mode === "watcher"
      ? "AFTER (ShopIQ 2.0): nobody presses Run. A schedule wakes one supervisor agent that re-checks past searches with code and calls the SAME pipeline as one tool. Dimmed = unchanged from V2; click any box."
      : mode === "operational2"
      ? "AFTER (2.0), to ship: what a hosted, multi-user Deal Watcher adds. Pink = new for 2.0, amber tag = existing box that changes. Colour stripe = readiness. Click any box for the gap."
      : "BEFORE (V2), to ship: what a hosted, multi-user version needs. Colour = readiness: green exists today, amber partly there, red dashed missing. Click any box for the gap.";
    $("replayBar").style.display = mode === "local" ? "" : "none";
    if (isLive()) $("replayBar").style.display = "";
    $("lanes").innerHTML = d.lanes.map(l => `<div class="lane" data-lane="${l.id}"><h4>${l.label}</h4><div class="lnodes">${
      d.nodes.filter(n => n.lane === l.id).map(n => {
        const c = colorOf(n);
        if (isLive()) return `<div class="node st-${n.status}" id="n-${n.id}" data-id="${n.id}" ${c ? `style="--c:${c}"` : ""}>
          <div class="nl">${App.esc(n.label)}</div><div class="ns">${App.esc(n.sub || "")}</div>
          <span class="badge pill ${n.status}">${LIVE_LBL[n.status]}</span> <span class="cnt"></span></div>`;
        return `<div class="node ${isOps() ? "st-" + n.status : ""} ${(mode === "watcher" || mode === "operational2") && n.change === "unchanged" ? "same" : ""} ${isAdded(n) && n.change !== "changed" ? "added" : ""} ${n.change === "changed" ? "changed" : ""}" id="n-${n.id}" data-id="${n.id}" ${c ? `style="--c:${c}"` : ""}>
          <div class="nl">${App.esc(n.label)}</div><div class="ns">${App.esc(n.sub || "")}</div>
          ${isOps() ? `<span class="badge pill ${n.status}">${STATUS_LBL[n.status]}</span>${mode === "operational2" && n.change !== "unchanged" ? ` <span class="badge pill">${n.change}</span>` : ""}`
            : mode === "watcher" ? `<span class="badge pill ${n.change === "unchanged" ? "" : "partial"}">${App.esc(n.change)}</span>` : '<span class="cnt"></span>'}</div>`;
      }).join("")}</div></div>`).join("");
    applyZoom();
    document.querySelectorAll("#lanes .node").forEach(el => el.onclick = () => select(el.dataset.id));
    legend(); extra(); gaps();
    select(selected && d.nodes.find(n => n.id === selected) ? selected : ({local: d.nodes[2].id, watcher: d.nodes[3].id, operational2: "supervisor", live: "gate"}[mode] || d.nodes[0].id));
    if (mode === "local" || isLive()) applyCounts();
    if (isLive()) livePoll(true);
  }

  /* ---------------- wires */
  /* ---------------- zoom: the stage keeps its own width; scale() + a sizer give real scrollbars */
  function applyZoom() {
    const cv = $("canvas"), st = $("stage"), base = cv.clientWidth - 36;
    st.style.width = base + "px";
    st.style.transform = `scale(${zoom})`;
    $("sizer").style.width = base * zoom + "px";
    $("sizer").style.height = st.offsetHeight * zoom + "px";
    $("zPct").textContent = Math.round(zoom * 100) + "%";
    requestAnimationFrame(drawWires);
  }
  function setZoom(z) { zoom = Math.min(2, Math.max(0.4, Math.round(z * 10) / 10)); applyZoom(); }
  $("zIn").onclick = () => setZoom(zoom + 0.1);
  $("zOut").onclick = () => setZoom(zoom - 0.1);
  $("zFit").onclick = () => { zoom = 1; applyZoom(); const h = $("stage").offsetHeight, room = window.innerHeight - 260; setZoom(h > room ? room / h : 1); };

  /* ---------------- wires (vertical flow: rows top to bottom) */
  function rel(el) {
    const s = $("stage").getBoundingClientRect(), r = el.getBoundingClientRect();
    return {x: (r.left - s.left) / zoom, y: (r.top - s.top) / zoom, w: r.width / zoom, h: r.height / zoom};
  }
  function pathFor(a, b) {
    const A = rel(a), B = rel(b);
    const sameRow = Math.abs(A.y - B.y) < Math.max(A.h, B.h) * 0.6;
    if (!sameRow) {          // different rows: bottom edge -> top edge
      const down = B.y > A.y;
      const x1 = A.x + A.w / 2, y1 = down ? A.y + A.h : A.y, x2 = B.x + B.w / 2, y2 = down ? B.y : B.y + B.h;
      const dy = Math.max(30, Math.abs(y2 - y1) / 2) * (down ? 1 : -1);
      return `M${x1},${y1} C${x1},${y1 + dy} ${x2},${y2 - dy} ${x2},${y2}`;
    }
    // same row: arc over the top, so it never runs through the boxes between
    const x1 = A.x + A.w / 2, x2 = B.x + B.w / 2, y = Math.min(A.y, B.y);
    const lift = 22 + Math.min(40, Math.abs(x2 - x1) / 8);
    return `M${x1},${y} C${x1},${y - lift} ${x2},${y - lift} ${x2},${y}`;
  }
  function drawWires() {
    const d = data[mode], svg = $("wires");
    const edges = d.edges.slice();
    if (mode === "local") edges.push({from: "validator", to: "orchestrator", kind: "verdict", id: "loop"});
    svg.innerHTML = edges.map(e => {
      const a = $("n-" + e.from), b = $("n-" + e.to);
      if (!a || !b) return "";
      const p = pathFor(a, b);
      const nw = (mode === "watcher" || mode === "operational2") && [e.from, e.to].some(id => isAdded(d.nodes.find(n => n.id === id) || {}));
      return `<path id="w-${e.from}--${e.to}" class="k-${e.kind || "plain"}${nw ? " k-new" : ""}" d="${p}" ${e.id === "loop" ? 'style="opacity:.0"' : ""}/>`;
    }).join("");
  }
  window.addEventListener("resize", () => data && document.querySelector("#v-arch.on") && applyZoom());

  function legend() {
    if (isLive()) {
      $("replayBar").querySelectorAll(".runpick,#replayBtn,#speedSeg").forEach(x => x.style.display = "none");
      $("archLegend").innerHTML = `<span><i class="sw" style="background:var(--ok)"></i>live</span><span><i class="sw" style="background:var(--warn)"></i>partly live</span><span><i class="sw" style="background:#60a5fa;height:2px"></i>a run passing through</span><span><i class="sw" style="background:var(--bad);height:2px"></i>stopped here</span>`;
      return;
    }
    if (mode === "watcher" || mode === "operational2") { $("archLegend").innerHTML = ""; $("replayBar").style.display = "";
      $("replayBar").querySelectorAll(".runpick,#replayBtn,#speedSeg").forEach(x => x.style.display = "none");
      $("archLegend").innerHTML = `<span><i class="sw" style="background:#f472b6"></i>added in 2.0</span><span><i class="sw" style="background:transparent;border:1px dashed var(--muted)"></i>unchanged from V2</span><span><i class="sw" style="background:#f472b6;height:2px"></i>new wiring</span>${mode === "operational2" ? '<span><i class="sw" style="background:var(--warn)"></i>existing box that changes</span>' : ""}`; return; }
    $("replayBar").querySelectorAll(".runpick,#replayBtn,#speedSeg").forEach(x => x.style.display = "");
    $("archLegend").innerHTML = mode === "local"
      ? `<span><i class="sw" style="background:var(--orch)"></i>orchestrator</span><span><i class="sw" style="background:var(--flight)"></i>scout</span><span><i class="sw" style="background:var(--hotel)"></i>deals</span><span><i class="sw" style="background:var(--act)"></i>reviews</span><span><i class="sw" style="background:var(--guide)"></i>recommender</span><span><i class="sw" style="background:var(--val)"></i>validator</span><span><i class="sw" style="background:var(--warn)"></i>re-delegation</span>`
      : "";
  }

  /* ---------------- side panels */
  function select(id) {
    selected = id;
    document.querySelectorAll("#lanes .node").forEach(el => el.classList.toggle("sel", el.dataset.id === id));
    const n = data[mode].nodes.find(x => x.id === id); if (!n) return;
    if (isLive()) {
      const last = (liveRuns.find(r => r.steps.some(s => s[0] === id)) || {}).steps?.find(s => s[0] === id);
      $("detail").innerHTML = `<div class="ptitle">Live now</div><div style="display:flex;gap:8px;align-items:center"><h3 style="margin:0">${App.esc(n.label)}</h3><span class="pill ${n.status}">${LIVE_LBL[n.status]}</span></div>
        <div class="k">What runs here today</div><p>${App.esc(n.now)}</p>
        <div class="k">Not live yet</div><p class="muted">${App.esc(n.missing)}</p>
        ${counts[id] ? `<div class="k">Recent runs</div><p>${counts[id]} run(s) passed here since the app started.${last ? " Last: " + App.esc(last[2]) + "." : ""}</p>` : ""}`;
      return;
    }
    if (!isOps()) {
      $("detail").innerHTML = `<div class="ptitle">Component${n.change ? ` · <span class="pill ${n.change === "unchanged" ? "" : "partial"}">${App.esc(n.change)}</span>` : ""}</div><h3 style="margin:0 0 2px">${App.esc(n.label)}</h3><div class="muted mono" style="font-size:12px">${App.esc(n.file)}</div>
        <div class="k">What it does</div><p>${App.esc(n.desc)}</p>
        ${counts[id] ? `<div class="k">In the replayed run</div><p>${counts[id]} event(s) touched this component.</p>` : ""}`;
    } else {
      $("detail").innerHTML = `<div class="ptitle">Gap analysis${n.change && n.change !== "unchanged" ? ` · <span class="pill partial">${n.change} in 2.0</span>` : ""}</div><div style="display:flex;gap:8px;align-items:center"><h3 style="margin:0">${App.esc(n.label)}</h3><span class="pill ${n.status}">${STATUS_LBL[n.status]}</span><span class="pill">effort ${n.effort}</span></div>
        <div class="muted" style="font-size:12px;margin-top:2px">${App.esc(n.category)}</div>
        <div class="k">Local today</div><p>${App.esc(n.local)}</p>
        <div class="k">Needed to go operational</div><p>${App.esc(n.needed)}</p>
        <div class="k">Why it matters</div><p class="muted">${App.esc(n.why)}</p>`;
    }
  }

  function extra() {
    if (isLive()) { liveList(); return; }
    if (mode === "watcher") {
      $("archExtra").innerHTML = `<div class="ptitle">Before → after</div>
        <table class="ba"><tr><th></th><th>Before · V2</th><th>After · 2.0</th></tr>
        <tr><td>Who presses Run</td><td>the shopper</td><td>a schedule (timer / Windows task)</td></tr>
        <tr><td>Input</td><td>a typed need</td><td>past searches due for a re-check</td></tr>
        <tr><td>Agents</td><td>4 + code orchestrator</td><td>same 4 + <b>1 supervisor</b> above them</td></tr>
        <tr><td>Memory</td><td>price cache (SQLite)</td><td>+ watchlist, handled ids, price history</td></tr>
        <tr><td>Output</td><td>top 3 + recommendation</td><td>digest + level-1 proposals + drafts</td></tr>
        <tr><td>Stops</td><td>run budget</td><td>+ kill switch, flood &gt; 20, 3 searches, 10 proposals, cost cap</td></tr>
        <tr><td>Cost</td><td>per run</td><td>per wake (~$0.23 measured) + runs it starts</td></tr></table>
        <div class="muted" style="font-size:12px;margin-top:8px">Why one new agent: the wake routine runs as Claude (decision 1, same path as the students' kit). Written as code it would add no agent at all. See DEAL_WATCHER_CLASS_GUIDE.md §3.</div>`;
      return;
    }
    if (mode === "local") {
      $("archExtra").innerHTML = `<div class="ptitle">How a run flows (pipeline)</div><ol class="steps">
        <li><b>Intake</b> - category, need, budget required; must-haves parsed into hard rules. Missing -> ask once, stop.</li>
        <li><b>Stage 1: scout</b> - candidate models that meet every must-have. None -> stop with what to relax.</li>
        <li><b>Stage 2: deals || reviews</b> - in parallel, both only need the candidate list. Price cache first.</li>
        <li><b>Stage 3: recommender</b> - no tools; scores price/value/rating/brand on the evidence; top 3 + the one to buy.</li>
        <li><b>Validate</b> - check_shop.py: prices copied from real offers, budget, stock, must-haves, allowed sources, rated #1.</li>
        <li><b>Decide</b> - FAIL -> re-delegate only the recommender with the failing checks (stages 1-2 are reused, not re-bought).</li>
        <li><b>Learn + assemble</b> - offers/ratings written to SQLite with a TTL; picks, red flags, manual links.</li></ol>
        <div class="muted" style="font-size:12px">Limits enforced in code: 10 agent calls, 2 re-delegation rounds, 8-20 tool calls per agent.</div>`;
      return;
    }
    const ns = data[mode].nodes, c = s => ns.filter(n => n.status === s).length, T = ns.length;
    $("archExtra").innerHTML = `<div class="ptitle">Operational readiness · ${mode === "operational2" ? "After · 2.0" : "Before · V2"}</div>
      <div style="display:flex;align-items:baseline;gap:8px"><b style="font-size:26px">${Math.round((c("ready") + c("partial") * 0.5) / T * 100)}%</b><span class="muted">weighted (partial = half)</span></div>
      <div class="meter"><span style="width:${c("ready") / T * 100}%;background:var(--ok)"></span><span style="width:${c("partial") / T * 100}%;background:var(--warn)"></span><span style="width:${c("missing") / T * 100}%;background:var(--bad)"></span></div>
      <div class="legend"><span><i style="background:var(--ok)"></i>${c("ready")} ready</span><span><i style="background:var(--warn)"></i>${c("partial")} partial</span><span><i style="background:var(--bad)"></i>${c("missing")} missing</span></div>
      <div class="ptitle" style="margin-top:16px">Suggested path (not done)</div><ol class="steps">
        <li><b>Secure & host</b> - secrets manager, auth, gateway limits, container + CI/CD, staging.</li>
        <li><b>Real data</b> - official shop/price feeds or partner APIs replacing fixtures; verify every allowlisted site's terms; landed-cost calculator for imports.</li>
        <li><b>Scale & state</b> - job queue + workers, database for runs/traces/users.</li>
        <li><b>Observe & control cost</b> - OpenTelemetry, dashboards, alerts, hard spend caps.</li>
        <li><b>Quality gates</b> - eval CI on the 10 cases, guardrails in code, price re-check before showing, affiliate/price disclaimers.</li></ol>`;
  }

  function gaps() {
    if (isLive()) {
      $("gapSection").innerHTML = `<div class="ptitle" style="margin-top:22px">Planned in the operational design, not live yet</div><ul>${
        data.live.not_live.map(x => `<li>${App.esc(x)}</li>`).join("")}</ul>`;
      return;
    }
    if (!isOps()) { $("gapSection").innerHTML = ""; return; }
    const cats = {};
    data[mode].nodes.forEach(n => (cats[n.category] = cats[n.category] || []).push(n));
    $("gapSection").innerHTML = `<div class="ptitle" style="margin-top:22px">Gap list by area</div><div class="gapgrid">${
      Object.entries(cats).map(([cat, ns]) => {
        const worst = ns.some(n => n.status === "missing") ? "missing" : ns.some(n => n.status === "partial") ? "partial" : "ready";
        return `<div class="gap"><h5>${App.esc(cat)} <span class="pill ${worst}">${STATUS_LBL[worst]}</span></h5><ul>${ns.map(n => `<li><b>${App.esc(n.label)}</b> <span class="muted">(${n.status}, ${n.effort})</span> - ${App.esc(n.needed.split(".")[0])}.</li>`).join("")}</ul></div>`;
      }).join("")}</div>`;
  }

  /* ---------------- animation */
  const toolNode = t => ((data && data.local.tool_nodes) || {})[t] || "web-fallback";
  const agentFor = (actor, tool) => actor !== "shop-solo" ? actor
    : tool ? (((data && data.local.solo_tool_agent) || {})[tool] || "deal-hunter") : null;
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
      const ag = e.agent === "shop-solo" ? ["product-scout", "deal-hunter", "review-analyst", "recommender"] : [e.agent];
      ag.forEach(a => { flow("orchestrator", a, App.actorColor(a)); flash(a, "active", 2400); node(a)?.classList.remove("done", "error"); bump(a); });
      flow("engine", ag[0], "var(--store)"); flash("engine");
    } else if (k === "tool.call") {
      const a = agentFor(A, e.tool), t = toolNode(e.tool);
      flow(a, t, e.ok ? App.actorColor(a) : "var(--bad)"); flash(a); bump(t);
      if (e.ok) flash(t); else { node(t).classList.add("error"); setTimeout(() => node(t)?.classList.remove("error"), 1500); }
    } else if (k === "db.learn") {
      flow("orchestrator", "trace", "var(--store)"); flash("db", "active", 1600); bump("db");
    } else if (k === "fallback.open") {
      const a = agentFor(A); flow(a, "web-fallback", "var(--warn)", 1400); flash("web-fallback", "active", 1800);
    } else if (k.startsWith("loop") || k === "tool.limit" || k === "exception") {
      const a = agentFor(A); if (a) node(a)?.classList.add("error");
    } else if (k === "result") {
      const ag = A === "shop-solo" ? ["product-scout", "deal-hunter", "review-analyst", "recommender"] : [A];
      ag.forEach(a => { flow(a, "orchestrator", App.actorColor(a)); node(a)?.classList.add(e.status === "success" ? "done" : "error"); });
    } else if (k === "check_trip" || k === "check_shop") {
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

  /* ---------------- Live now: real runs from n8n and the dashboard, read from /api/live */
  let liveRuns = [], liveSeen = 0, liveTimer = null, liveInfo = null, liveQueue = [], livePlaying = false;
  function liveList() {
    const ago = iso => { const s = Math.round((Date.now() - new Date(iso)) / 1000); return s < 90 ? s + " s ago" : s < 5400 ? Math.round(s / 60) + " min ago" : new Date(iso).toLocaleString(); };
    const head = liveInfo === "offline"
      ? `<p class="muted">The Live now view reads the runs of the app on Render. Open it on the live address (signed in) to watch real runs.</p>`
      : liveInfo ? `<p class="muted" style="font-size:12px">App memory since ${new Date(liveInfo.started_at).toLocaleString()} · shadow mode ${liveInfo.shadow ? "on" : "OFF"}${liveInfo.paused ? " · <b>PAUSED</b>" : ""} · Claude API ${liveInfo.api_key ? "on" : "off"}. Runs are erased when the free app sleeps.</p>` : "";
    $("archExtra").innerHTML = `<div class="ptitle">Recent runs</div>${head}${
      liveRuns.length ? `<div class="liveruns">${liveRuns.slice(0, 8).map(r => `<div class="liverun ${r.ok ? "" : "bad"}">
        <div><b>${App.esc(r.source)}</b> <span class="muted">${ago(r.at)}${r.woke ? " · woke the app" : ""}${r.seconds ? " · " + r.seconds + " s" : ""}</span></div>
        <div style="font-size:12.5px">${App.esc(r.summary || "")}</div>
        <button class="btn sm" data-replay="${r.id}">&#9654; Replay</button></div>`).join("")}</div>`
      : liveInfo && liveInfo !== "offline" ? `<p class="muted">No runs since the app started. Press "Run the Deal Watcher now" in Autopilot, or start the n8n workflow, and watch it here.</p>` : ""}`;
    document.querySelectorAll("[data-replay]").forEach(b => b.onclick = () => { const r = liveRuns.find(x => x.id === +b.dataset.replay); if (r) liveAnimate(r); });
  }
  async function livePoll(first) {
    clearTimeout(liveTimer);
    if (!isLive()) return;
    try {
      const r = await fetch("/api/live");
      if (r.status === 404) { liveInfo = "offline"; liveList(); return; }
      const j = await r.json();
      liveInfo = j; liveRuns = j.runs || [];
      counts = {}; liveRuns.forEach(run => run.steps.forEach(s => counts[s[0]] = (counts[s[0]] || 0) + 1)); applyCounts();
      const fresh = liveRuns.filter(x => x.id > liveSeen).reverse();
      if (liveRuns.length) liveSeen = Math.max(liveSeen, liveRuns[0].id);
      if (!first) fresh.filter(x => !(x.run_id && shownHere.has(x.run_id))).forEach(x => liveQueue.push(x));
      liveList(); liveNext();
    } catch (e) { /* the app is waking up: try again */ }
    liveTimer = setTimeout(() => livePoll(false), 5000);
  }
  function liveNext() { if (!livePlaying && !lqt && liveQueue.length) liveAnimate(liveQueue.shift()); }
  function liveAnimate(run) {
    if (!isLive()) return;
    livePlaying = true;
    document.querySelectorAll("#lanes .node").forEach(n => n.classList.remove("active", "done", "error"));
    let i = 0;
    const step = () => {
      if (i >= run.steps.length || !isLive()) {
        livePlaying = false;
        $("caption").innerHTML = `<span class="who" style="color:${run.ok ? "var(--ok)" : "var(--bad)"}">${run.ok ? "Done" : "Stopped"}</span><span>${App.esc(run.source)} · ${App.esc(run.summary || "")}</span>`;
        return setTimeout(liveNext, 1200);
      }
      const [id, ok, text] = run.steps[i++];
      const seen = run.steps.slice(0, i - 1).map(x => x[0]).reverse();
      const from = seen.find(f => $(`w-${f}--${id}`) || $(`w-${id}--${f}`));
      if (from) flow(from, id, ok === false ? "var(--bad)" : "#60a5fa", 1400);
      flash(id, "active", 1400);
      const el = node(id);
      if (el) setTimeout(() => el.classList.add(ok === false ? "error" : "done"), 600);
      $("caption").innerHTML = `<span class="who" style="color:${ok === false ? "var(--bad)" : "#60a5fa"}">${App.esc(run.source)}</span><span>${App.esc(text)}</span>`;
      setTimeout(step, 1100);
    };
    step();
  }

  /* Live now: a Mission Control search running in THIS tab lights up as it happens (same mapping as console.search_steps) */
  const AGENT_NAMES = {"product-scout": "scout", "deal-hunter": "deal agent", "review-analyst": "review agent"};
  function liveStepOf(e, engine) {
    const a = e.actor, k = e.action;
    if (a === "orchestrator" && k === "start") return ["dashboard", true, `search started in Mission Control (${engine || e.engine || ""} engine)`];
    if (a === "orchestrator" && k === "intake.ok") return ["gate", true, "signed in, within the run limits"];
    if (a === "orchestrator" && k === "delegate") return ["orchestrator", true, `hands the work to the ${AGENT_NAMES[e.agent] || e.agent}`];
    if (AGENT_NAMES[a] && k === "result") return ["agents", true, `${AGENT_NAMES[a]} finished`];
    if (a === "recommender" && k === "result") return ["engine", true, "recommender judged the picks"];
    if (a === "orchestrator" && k === "stores.carry") return ["sources", e.status !== "failed" && e.status !== "blocked", String(e.detail || "").slice(0, 120)];
    if (a === "orchestrator" && k === "live.price") return ["sources", e.status !== "failed", String(e.detail || "").slice(0, 120)];
    if (a === "orchestrator" && k === "gate.ask") return ["gate", false, "stopped: needs your decision"];
    if (a === "validator" && k === "check_shop") return ["validator", !!e.passed, "validator " + (e.passed ? "passed" : "found problems")];
    if (a === "orchestrator" && k === "finish") return ["results", ["success", "partial"].includes(e.status), `finished: ${e.status}`];
    return null;
  }
  const shownHere = new Set();
  let lq = [], lqt = null, lprev = null;
  function liveTick() {
    if (!lq.length || !isLive()) { lqt = null; return; }
    const [id, ok, text] = lq.shift();
    if (lprev && lprev !== id && ($(`w-${lprev}--${id}`) || $(`w-${id}--${lprev}`))) flow(lprev, id, ok === false ? "var(--bad)" : "#60a5fa", 700);
    flash(id, "active", 700);
    const el = node(id); if (el) el.classList.add(ok === false ? "error" : "done");
    counts[id] = (counts[id] || 0) + 1; applyCounts();
    $("caption").innerHTML = `<span class="who" style="color:${ok === false ? "var(--bad)" : "#60a5fa"}">search</span><span>${App.esc(text)}</span>`;
    lprev = id;
    lqt = setTimeout(liveTick, id === "sources" ? 250 : 550);
  }
  App.listeners.push((evs, snap, kind) => {
    if (!data || !isLive() || kind !== "live" || !evs) return;
    if (evs.some(e => e.action === "start")) { lprev = null; document.querySelectorAll("#lanes .node").forEach(n => n.classList.remove("active", "done", "error")); }
    if (snap && snap.id && !shownHere.has(snap.id) && (snap.events || []).length > evs.length) {   // joined mid-run
      shownHere.add(snap.id);
      snap.events.slice(0, snap.events.length - evs.length).forEach(e => { const s = liveStepOf(e, (snap.request || {}).engine); if (s) lq.push(s); });
    }
    if (snap && snap.id) shownHere.add(snap.id);
    evs.forEach(e => { const s = liveStepOf(e, (snap && snap.request || {}).engine); if (s) lq.push(s); });
    if (!lqt) liveTick();
  });

  /* live queue (Mission Control runs) */
  let q = [], qt = null;
  App.listeners.push((evs, snap, kind) => {
    if (kind === "reset") { q = []; if (data) reset(); return; }
    if (kind !== "live" || !data || mode !== "local") return;
    q.push(...evs.filter(e => e.action !== "model.turn"));
    if (!qt) { const tick = () => { if (!q.length) { qt = null; return; } apply(q.shift()); qt = setTimeout(tick, 160); }; tick(); }
  });

  const pick = () => { mode = scope === "live" ? "live" : scope === "local" ? (era === "before" ? "local" : "watcher") : (era === "before" ? "operational" : "operational2");
    $("archEra").style.display = scope === "live" ? "none" : "";
    selected = null; render();
    // arriving while a Mission Control search runs: catch up on its earlier steps, then follow it live
    const cur = App.current;
    if (isLive() && cur && cur.id && !cur.final && (cur.events || []).length && !shownHere.has(cur.id)) {
      shownHere.add(cur.id); lprev = null;
      cur.events.forEach(e => { const s = liveStepOf(e, (cur.request || {}).engine); if (s) lq.push(s); });
      if (!lqt) setTimeout(liveTick, 300);
    }
    $("caption").innerHTML = isLive() ? '<span class="who muted">Live</span><span class="muted">Waiting for the next run. Start one from Autopilot or n8n, or replay a recent run.</span>'
      : mode === "watcher" ? '<span class="who muted">2.0</span><span class="muted">Watch it run for real in Autopilot → Scheduler simulator (Live run).</span>'
      : '<span class="who muted">Idle</span><span class="muted">Select a node for details, or press Replay.</span>'; };
  App.seg("archScope", v => { scope = v; pick(); });
  App.seg("archEra", v => { era = v; pick(); });
  App.seg("speedSeg", v => { speed = +v; });
  $("replayBtn").onclick = async () => {
    if (playing) { clearTimeout(playing); playing = null; $("replayBtn").innerHTML = "&#9654; Replay"; return; }
    const id = $("replaySel").value; if (!id) return;
    const s = (App.current && App.current.id === id && App.current.final) ? App.current : await App.fetchRun(id);
    replay(s.events || []);
  };
  return {render};
})();
