/* Run Inspector: step-by-step story of a run, built from the trace events + per-agent call records. */
const Insp = window.Insp = (() => {
  const E = App.esc, F = App.fmt;

  async function open() {
    await App.refreshRunsList();
    const id = $("inspSel").value || (App.current && App.current.id);
    if (!id) return;
    const s = (App.current && App.current.id === id && App.current.final) ? App.current : await App.fetchRun(id);
    render(s);
  }
  $("inspSel").onchange = open;

  /* ---------------- health */
  function health(s) {
    const runs = s.agent_runs || [], f = s.final || {};
    const sum = k => runs.reduce((a, r) => a + ((r.diagnostics || {})[k] || 0), 0);
    const healthy = runs.filter(r => (r.diagnostics || {}).healthy).length;
    const loops = runs.filter(r => (r.diagnostics || {}).loop_suspected).length;
    const exc = runs.filter(r => (r.diagnostics || {}).exception).length;
    const checks = (s.events || []).filter(e => e.action === "check_trip").length;
    const cell = (lbl, v, cls) => `<div class="hcell ${cls}"><small>${lbl}</small><b>${v}</b></div>`;
    return `<div class="health">
      ${cell("Final status", `<span class="pill ${f.status}" style="font-size:13px">${E((f.status || s.status || "").toUpperCase())}</span>`, "")}
      ${cell("Healthy agent calls", `${healthy} / ${runs.length}`, runs.length && healthy === runs.length ? "good" : "warn")}
      ${cell("Loops suspected", loops, loops ? "bad" : "good")}
      ${cell("Exceptions", exc, exc ? "bad" : "good")}
      ${cell("Tool errors", sum("tool_errors"), sum("tool_errors") ? "warn" : "good")}
      ${cell("Validator runs / re-deleg.", `${checks} / ${f.rounds_used ?? 0}`, "")}
    </div>`;
  }

  /* ---------------- build steps */
  function buildSteps(s) {
    const evs = s.events || [], runs = s.agent_runs || [], steps = [];
    let cur = null;
    const push = st => { steps.push(st); cur = st; };
    for (const e of evs) {
      const k = e.action;
      if (k === "intake.ok" || k === "intake.needs_input") push({type: "intake", e, t: e.t});
      else if (k === "budget.split") push({type: "split", e, t: e.t});
      else if (k === "delegate") {
        if (!(cur && cur.type === "fanout" && cur.round === e.round)) push({type: "fanout", round: e.round, calls: [], t: e.t});
        const rec = runs.find(r => r.call_id === e.call_id) || {agent: e.agent, round: e.round, mission: {budget: {amount: e.budget}}, tool_calls: [], model_turns: [], flags: []};
        cur.calls.push(rec);
      } else if (k === "check_trip") push({type: "check", e, t: e.t});
      else if (k.startsWith("decide") || k === "re_delegate" || k === "limit.rounds" || k === "limit.subagent_calls") {
        if (!(cur && cur.type === "decide")) push({type: "decide", items: [], t: e.t});
        cur.items.push(e);
      } else if (k === "assemble" || k === "finish") {
        if (!(cur && cur.type === "final")) push({type: "final", t: e.t, items: []});
        cur.items.push(e);
      } else if (k === "error") push({type: "error", e, t: e.t});
    }
    return steps;
  }

  /* ---------------- per-agent story */
  function story(r) {
    const res = r.result || {}, d = r.diagnostics || {};
    if (r.agent === "trip-solo") return "Did all three jobs alone, sequentially, then returned one combined result.";
    const tc = r.tool_calls || [], errs = tc.filter(t => !t.ok).length;
    const opts = res.options || [], rej = res.rejected || [];
    let top = "";
    const o = opts[0];
    if (o && r.agent === "flight-searcher") top = `top: ${o.airline}, ${o.stops} stop(s), ${F(o.price?.total)}`;
    if (o && r.agent === "hotel-searcher") top = `top: ${o.name}, ${F(o.total_price)}`;
    if (o && r.agent === "area-guide") top = `${(o.nearby || []).length} places near ${o.area}`;
    if (o && r.agent === "activity-planner") top = `${(o.days || []).reduce((a, x) => a + x.items.length, 0)} activities, ${F(o.known_total)} known`;
    const reasons = {};
    rej.forEach(x => { const key = String(x.reason || "").replace(/\(.*\)/, "").replace(/\d[\d,.]*/g, "N").trim().slice(0, 40); reasons[key] = (reasons[key] || 0) + 1; });
    const rj = Object.entries(reasons).map(([k, v]) => `${v}× ${k}`).join(", ");
    return `${tc.length} tool call(s)${errs ? `, ${errs} failed` : ""} → kept ${r.agent === "activity-planner" ? "a plan" : opts.length + " option(s)"}${rej.length ? `, rejected ${rej.length} (${E(rj)})` : ""}${top ? ` · ${E(top)}` : ""}.` + (d.exception ? ` Crashed: ${E(d.exception)}` : "");
  }

  function diagPills(d) {
    if (!d || d.healthy === undefined) return '<span class="pill running">running</span>';
    const p = [];
    p.push(d.healthy ? '<span class="pill ok">✓ healthy</span>' : '<span class="pill bad">⚠ needs attention</span>');
    p.push(d.loop_suspected ? '<span class="pill bad">loop suspected</span>' : '<span class="pill ok">no loop</span>');
    if (d.exception) p.push('<span class="pill bad">exception</span>');
    if (d.tool_errors) p.push(`<span class="pill warn">${d.tool_errors} tool error(s)</span>`);
    if (d.tool_limit_hit) p.push('<span class="pill bad">tool limit hit</span>');
    if (d.turn_cap_hit) p.push('<span class="pill bad">turn cap hit</span>');
    if (d.repeated_identical_calls) p.push(`<span class="pill warn">${d.repeated_identical_calls} repeated call(s)</span>`);
    if (d.unparsable_output) p.push('<span class="pill bad">unparsable output</span>');
    if (d.refusal) p.push('<span class="pill bad">model refusal</span>');
    return p.join("");
  }

  function optionsTable(agent, res) {
    const o = res.options || [];
    if (!o.length) return '<div class="muted" style="font-size:12px">No options returned.</div>';
    if (agent === "flight-searcher") return `<table class="mini"><tr><th>#</th><th>Airline</th><th>Stops</th><th>Total</th><th>Baggage</th><th>Source</th></tr>${o.map(x => `<tr><td>${x.rank}</td><td>${E(x.airline)}</td><td>${x.stops}</td><td>${F(x.price?.total)}</td><td>${E(x.baggage)}</td><td class="mono">${E(x.source)} ${E(x.offer_id || "")}</td></tr>`).join("")}</table>`;
    if (agent === "area-guide") return `<table class="mini"><tr><th>Place</th><th>Category</th><th>Walk</th><th>Why</th></tr>${(o[0].nearby || []).map(x => `<tr><td>${E(x.name)}</td><td>${E(x.category)}</td><td>${E(x.walk_minutes)}</td><td>${E(x.why_relevant)}</td></tr>`).join("")}</table>`;
    if (agent === "hotel-searcher") return `<table class="mini"><tr><th>#</th><th>Hotel</th><th>Area</th><th>Total</th><th>Rating</th><th>Cancel</th><th>Source</th></tr>${o.map(x => `<tr><td>${x.rank}</td><td>${E(x.name)}</td><td>${E(x.area)}</td><td>${F(x.total_price)}</td><td>${E(x.rating)}</td><td>${E(x.cancellation)}</td><td class="mono">${E(x.source)}</td></tr>`).join("")}</table>`;
    const p = o[0];
    return `<table class="mini"><tr><th>Day</th><th>Activities</th></tr>${(p.days || []).map(d => `<tr><td class="mono">${E(d.date)}</td><td>${d.items.map(i => `${E(i.name)} (${i.price_per_person === 0 ? "free" : F(i.total)})`).join("<br>") || '<span class="muted">-</span>'}</td></tr>`).join("")}</table>
      <div style="font-size:12px;margin-top:4px">Known total <b>${F(p.known_total)}</b>${(p.unknown_price_items || []).length ? ` · unknown price: ${p.unknown_price_items.map(i => E(i.name)).join(", ")}` : ""}</div>`;
  }

  function resultBlock(agent, res) {
    const cc = res.constraint_checks || {};
    return `<h6>Result</h6><div class="kv"><div>status</div><div><span class="pill ${res.status}">${E(res.status)}</span></div>
        <div>stop reason</div><div>${E(res.stop_reason || "-")}</div>
        ${res.suggested_next_action ? `<div>suggests</div><div>${E(res.suggested_next_action)}</div>` : ""}
        <div>self-checks</div><div>${Object.entries(cc).map(([k, v]) => `<span class="tag ${v ? "" : "unk"}">${E(k)} ${v ? "✓" : "✗"}</span>`).join("") || "-"}</div></div>
      <h6>Options kept</h6>${optionsTable(agent, res)}
      ${(res.rejected || []).length ? `<h6>Rejected (${res.rejected.length})</h6><table class="mini">${res.rejected.map(x => `<tr><td>${E(x.what || x.item)}</td><td style="color:var(--warn)">${E(x.reason)}</td></tr>`).join("")}</table>` : ""}
      ${(res.unknowns || []).length ? `<h6>Unknowns & flags (${res.unknowns.length})</h6><ul class="unk">${res.unknowns.map(u => `<li>${E(u)}</li>`).join("")}</ul>` : ""}
      ${res.raw_text ? `<h6>Raw model output (could not parse)</h6><pre class="raw">${E(res.raw_text)}</pre>` : ""}`;
  }

  function callCard(r) {
    const m = r.mission || {}, res = r.result || {}, d = r.diagnostics || {}, met = r.metrics || {};
    const meta = App.META[r.agent] || {};
    const flags = (r.flags || []).filter(f => f.action !== "result");
    let body = `<h6>Mission received</h6><div class="kv"><div>budget</div><div>${F(m.budget?.amount)} <span class="muted">${E(m.budget?.note || "")}</span></div>
        ${m.retry_reason ? `<div>retry reason</div><div style="color:var(--warn)">${E(m.retry_reason)}</div>` : ""}
        <div>limits</div><div>${E(JSON.stringify(m.limits || {}))}</div>
        <div>preferences</div><div>${E(JSON.stringify(m.preferences || {}))}</div></div>`;
    body += `<h6>Tool calls (${(r.tool_calls || []).length})</h6>` + ((r.tool_calls || []).length ? `<table class="mini"><tr><th>#</th><th>Tool</th><th>Arguments</th><th>Outcome</th><th>ms</th></tr>${r.tool_calls.map((t, i) => `<tr><td>${i + 1}</td><td class="mono">${E(t.tool)}</td><td class="mono" style="font-size:11px">${E(Object.values(t.args || {}).join(", "))}</td><td style="color:${t.ok ? "var(--ok)" : "var(--bad)"}">${E(t.detail)}</td><td>${t.ms ?? ""}</td></tr>`).join("")}</table>` : '<div class="muted" style="font-size:12px">No tool calls.</div>');
    if ((r.model_turns || []).length) body += `<h6>Model turns (${r.model_turns.length})</h6><table class="mini"><tr><th>Turn</th><th>Stop reason</th><th>Requested tools</th><th>Tokens in/out</th></tr>${r.model_turns.map((t, i) => `<tr><td>${t.turn ?? i + 1}</td><td>${E(t.stop_reason)}</td><td class="mono">${E((t.tool_uses || []).join(", ") || "-")}</td><td>${t.input_tokens ?? "-"} / ${t.output_tokens ?? "-"}</td></tr>`).join("")}</table>`;
    else body += `<h6>Model turns</h6><div class="muted" style="font-size:12px">${r.engine === "demo" ? "None - Demo engine uses scripted rules, no model." : "Not reported."}</div>`;
    if (r.agent === "trip-solo") {
      ["flight", "hotel", "activities"].forEach(k => { const sub = res[k]; if (sub) body += `<div style="margin-top:10px;padding-top:6px;border-top:1px dashed var(--line)"><b>${k}</b>${resultBlock(k === "flight" ? "flight-searcher" : k === "hotel" ? "hotel-searcher" : "activity-planner", sub)}</div>`; });
    } else body += resultBlock(r.agent, res);
    body += `<h6>Health</h6><div class="diag">${diagPills(d)}</div>
      <div class="kv" style="margin-top:6px"><div>duration</div><div>${met.seconds ?? "-"} s</div><div>tokens</div><div>${met.input_tokens != null ? F(met.input_tokens) + " in / " + F(met.output_tokens) + " out" : "N/A"}</div><div>cost</div><div>${met.cost_usd != null ? "$" + met.cost_usd : "N/A"}</div></div>
      ${flags.length ? `<table class="mini" style="margin-top:6px">${flags.map(f => `<tr><td class="mono">${E(f.action)}</td><td style="color:var(--bad)">${E(f.detail || "")}${f.traceback ? `<pre class="raw">${E(f.traceback.join("\n"))}</pre>` : ""}</td></tr>`).join("")}</table>` : ""}
      <details style="margin-top:8px"><summary class="muted" style="cursor:pointer;font-size:12px">Raw result JSON</summary><pre class="raw">${E(JSON.stringify(res, null, 2))}</pre></details>`;
    return `<details class="call" style="--c:${meta.c}"><summary><div class="ch"><b style="color:${meta.c}">${E(meta.name || r.agent)}</b><span class="pill ${r.status}">${E(r.status)}</span>
        <span class="muted mono" style="font-size:11px;margin-left:auto">${E(r.call_id || "")} · ${met.seconds ?? "-"}s</span></div>
        <div class="story">${story(r)}</div><div class="diag">${diagPills(d)}</div></summary><div class="body">${body}</div></details>`;
  }

  /* ---------------- render */
  function stepHtml(st, i) {
    const n = i + 1;
    const wrap = (c, title, what, inner = "") => `<div class="step" style="--c:${c}"><div class="bullet">${n}</div><div class="box"><h3>${title}<span class="tm">${(+st.t).toFixed(2)}s</span></h3>${what ? `<div class="what">${what}</div>` : ""}${inner}</div></div>`;
    if (st.type === "intake") {
      const e = st.e;
      return e.action === "intake.ok"
        ? wrap("var(--orch)", "Intake", `Orchestrator checked the required fields (origin, destination, dates, travelers, budget, currency): all present. Trip: ${E(e.trip.origin)} → ${E(e.trip.destination)}, ${E(e.trip.depart)} to ${E(e.trip.return)}, ${e.trip.travelers} travelers, budget ${F(e.budget)} ${E(e.trip.currency)}.`)
        : wrap("var(--warn)", 'Intake <span class="pill warn">stopped</span>', `Missing or invalid: <b>${E((e.missing || []).concat(e.problems || []).join(", "))}</b>. The orchestrator asks once and stops; no agent is called and no tool is used.`);
    }
    if (st.type === "split") return wrap("var(--orch)", "Budget split", "Default split from CLAUDE.md, written into each agent's Mission: " + Object.entries(st.e.split).map(([a, v]) => `<span class="tag">${E(a)} ${F(v)}</span>`).join(""));
    if (st.type === "fanout") {
      if (st.round === "followup") return wrap("var(--guide)", "Follow-up delegation (sequential)", "This agent depends on the chosen hotel, so it runs after validation instead of in the parallel fan-out.", `<div class="calls">${st.calls.map(callCard).join("")}</div>`);
      const t = st.round === 0 ? (st.calls.length > 1 ? `Fan-out: ${st.calls.length} agents in parallel` : "Delegation") : `Re-delegation round ${st.round}`;
      const w = st.round === 0 ? (st.calls.length > 1 ? "Each agent got its own Mission and tool allowlist and worked independently. Click an agent to see exactly what it received, called and returned." : "One agent handled the whole trip.") : "Only the agent(s) named by the decision above were called again, with the failing check in retry_reason.";
      return wrap(st.round ? "var(--warn)" : "var(--flight)", t, w, `<div class="calls">${st.calls.map(callCard).join("")}</div>`);
    }
    if (st.type === "check") {
      const e = st.e;
      return wrap("var(--val)", `Validation <span class="pill ${e.passed ? "pass" : "fail"}">${e.passed ? "PASS" : "FAIL"}</span>`, `Results were written to runs/&lt;id&gt;/ and <code>tools/check_trip.py</code> (no model) judged them${e.note ? " — " + E(e.note) : ""}.`,
        `<div style="margin-top:8px;columns:2">${(e.lines || []).map(l => `<div class="chk ${l[0] === "P" ? "P" : l[0] === "F" ? "F" : "T"}">${E(l)}</div>`).join("")}</div>`);
    }
    if (st.type === "decide") {
      const redo = st.items.some(x => x.action === "decide.redelegate");
      return wrap(redo ? "var(--warn)" : "var(--orch)", "Orchestrator decision", "", `<ul class="unk" style="margin-top:6px">${st.items.filter(x => !(redo && x.action === "re_delegate")).map(x => `<li>${App.evText(x)}</li>`).join("")}</ul>`);
    }
    if (st.type === "final") {
      const f = st.items.find(x => x.action === "finish") || {};
      return wrap("var(--val)", `Assemble & finish <span class="pill ${f.status}">${E(f.status)}</span>`, "Final plan built per contracts/final.md, with summary, unknowns and suggestions. Every step above is in runs/&lt;id&gt;/trace.jsonl.");
    }
    if (st.type === "error") return wrap("var(--bad)", "Internal error", E(st.e.detail));
    return "";
  }

  function render(s) {
    const r = s.request || {}, steps = buildSteps(s);
    $("inspBox").innerHTML = `<div class="panel" style="margin-bottom:16px"><div style="display:flex;gap:12px;align-items:center;flex-wrap:wrap">
        <b class="mono">${E(s.id)}</b><span class="tag">case ${E(r.preset || "custom")}</span><span class="tag">${r.architecture === "solo" ? "single agent" : "orchestrator + 3 agents"}</span>
        <span class="tag">engine ${E(r.engine)}</span>${Object.keys(r.faults || {}).filter(k => (r.faults[k] && r.faults[k].length !== 0)).map(k => `<span class="tag unk">fault: ${E(k === "down" ? "down " + r.faults.down.join("+") : k)}</span>`).join("")}
        <span class="muted" style="margin-left:auto">${(s.final || {}).elapsed_s ?? s.elapsed}s total</span></div></div>
      ${health(s)}<div class="tl">${steps.map(stepHtml).join("")}</div>`;
    const firstCall = $("inspBox").querySelector("details.call");
    if (firstCall && steps.filter(x => x.type === "fanout").length) { /* keep collapsed; user opens */ }
  }

  App.listeners.push((evs, snap, kind) => { if (kind === "live" && snap.final && document.querySelector("#v-inspect.on")) render(snap); });
  return {open, render};
})();
