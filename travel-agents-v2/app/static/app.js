/* Core: state, navigation, Mission Control, Runs. Shared helpers live on window.App. */
const $ = id => document.getElementById(id);
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const fmt = n => (n === null || n === undefined || n === "") ? "unknown" : (typeof n === "number" ? n.toLocaleString() : esc(n));

const META = {
  orchestrator:      {name:"Trip orchestrator", role:"plans, delegates, decides", c:"var(--orch)", ic:"◈"},
  "flight-searcher": {name:"Flight searcher",   role:"Expedia + eDreams flights", c:"var(--flight)", ic:"✈"},
  "hotel-searcher":  {name:"Hotel searcher",    role:"Expedia + eDreams hotels",  c:"var(--hotel)", ic:"⌂"},
  "activity-planner":{name:"Activity planner",  role:"5 approved sources",        c:"var(--act)", ic:"✦"},
  "trip-solo":       {name:"Trip solo (baseline)", role:"one agent, three skills", c:"var(--store)", ic:"◎"},
  "area-guide":      {name:"Area guide", role:"what's near the hotel", c:"var(--guide)", ic:"\u2316"},
  validator:         {name:"Validator", role:"check_trip.py", c:"var(--val)", ic:"✓"},
};
const actorColor = a => (META[a] || {}).c || "var(--tool)";

const App = window.App = {
  state: {arch:"multi", engine:"demo", preset:null, engines:{}, presets:[], runs:[]},
  current: null,          // full snapshot of the run shown in Mission Control
  listeners: [],          // fn(newEvents, snapshot) - Architecture view animates from these
  esc, fmt, META, actorColor,
};

/* ---------------- navigation */
document.querySelectorAll(".navbtn").forEach(b => b.onclick = () => App.show(b.dataset.view));
App.show = v => {
  document.querySelectorAll(".navbtn").forEach(x => x.classList.toggle("on", x.dataset.view === v));
  document.querySelectorAll(".view").forEach(x => x.classList.toggle("on", x.id === "v-" + v));
  if (v === "arch") window.Arch && Arch.render();
  if (v === "inspect") window.Insp && Insp.open();
  if (v === "runs") loadRuns();
};

function seg(id, cb) {
  $(id).querySelectorAll("button").forEach(b => b.onclick = () => {
    if (b.disabled) return;
    $(id).querySelectorAll("button").forEach(x => x.classList.toggle("on", x === b));
    cb(b.dataset.v);
  });
}
App.seg = seg;
seg("archSeg", v => { App.state.arch = v; idleCards(); });
seg("engSeg", v => { App.state.engine = v; engineNote(); });
seg("webSeg", v => { App.state.webMode = v; });

function engineNote() {
  const e = App.state.engines[App.state.engine] || {};
  const live = App.state.engine !== "demo";
  $("engNote").innerHTML = (live ? '<span style="color:var(--ok)">● live model</span> ' : '<span style="color:var(--warn)">● no model</span> ') + esc(e.note || "");
  $("modeDot").style.background = live ? "var(--ok)" : "var(--warn)";
  $("modeDot").style.color = live ? "var(--ok)" : "var(--warn)";
  $("modeText").textContent = live ? (App.state.engine === "api" ? "Live: Claude API" : "Live: Claude Code") : "Demo mode (no model)";
}

/* ---------------- event text (shared) */
App.evText = e => {
  const k = e.action, a = e.args || {};
  switch (k) {
    case "start": return `Run started: ${e.architecture === "solo" ? "single agent" : "orchestrator + 3 agents"}, engine ${esc(e.engine)}`;
    case "intake.ok": return "Intake complete: all required fields present";
    case "intake.needs_input": return "Intake stopped - missing: " + esc((e.missing || []).concat(e.problems || []).join(", "));
    case "budget.split": return "Budget split " + Object.entries(e.split).map(([x, v]) => `${x.split("-")[0]} ${fmt(v)}`).join(" · ");
    case "delegate": return `Delegated to <b>${esc(e.agent)}</b> (round ${e.round}, budget ${fmt(e.budget)})`;
    case "tool.call": return `${e.ok ? "✓" : "✗"} <b>${esc(e.tool)}</b> ${esc(Object.values(a).join(", "))} → ${esc(e.detail)}`;
    case "model.turn": return `model turn ${e.turn ?? ""}: ${e.tool_uses && e.tool_uses.length ? "calls " + esc(e.tool_uses.join(", ")) : "answers (" + esc(e.stop_reason) + ")"}`;
    case "loop.suspect": return `⚠ loop suspected: ${esc(e.tool)} ${esc(e.detail)}`;
    case "loop.max_turns": return `⚠ ${esc(e.detail)}`;
    case "tool.limit": return `⚠ ${esc(e.detail)}`;
    case "fx.loaded": return "Exchange rates: " + esc(e.detail);
    case "fallback.open": return `↪ Tier 2${e.reason ? " (" + esc(e.reason) + ")" : ""}: ${esc(e.detail)}`;
    case "places.resolved": return `⌖ Places: ${esc(e.detail)}`;
    case "evidence.enforce": return e.corrected ? `Evidence rules (code, ${esc(e.agent)}): corrected ${e.corrected} total(s)/label(s)` : `Evidence rules (code, ${esc(e.agent)}): consistent`;
    case "combinations": return `↔ Combinations (code): ${e.viable}/${e.n} viable - ${esc(e.detail)}`;
    case "activities.trim": return `Activities trimmed to usable time: ${e.removed} removed`;
    case "output.repair": return `Invalid contract JSON - repair turn ${e.ok ? "succeeded" : "failed"}`;
    case "output.salvaged": return `♻ ${esc(e.detail)}`;
    case "limit.budget": case "limit.cost": return `⛔ ${esc(e.detail)}`;
    case "fault.injected": return `26A1 fault injected: ${esc(e.detail)}`;
    case "exception": return `✖ exception: ${esc(e.detail)}`;
    case "result": return `Returned <b>${esc(e.status)}</b> with ${e.options} option(s). ${esc(e.stop_reason || "")}`;
    case "fan_out.done": return "Parallel fan-out complete, collecting results";
    case "check_trip": return `${e.passed ? "PASS" : "FAIL"} — ${esc((e.lines || []).filter(l => l.startsWith("FAIL") || l.startsWith("TOTAL")).join(" | "))}`;
    case "decide": return `Decision on ${esc(e.agent)}: ${esc(e.decision)} — ${esc(e.why)}`;
    case "decide.stop": return "Decision: stop — " + esc(e.reason);
    case "decide.finish": return "Decision: finish — " + esc(e.reason);
    case "decide.rerank": return "Decision: re-rank \u2014 " + esc(e.reason);
    case "decide.followup": return "Decision: follow-up \u2014 " + esc(e.reason);
    case "decide.plan": return "Plan: delegate to " + esc((e.agents || []).join(", ")) + " — " + esc(e.reason);
    case "decide.continue": return "Decision: continue — " + esc(e.reason);
    case "decide.redelegate": return "Decision: re-delegate — " + esc(e.reason);
    case "re_delegate": return `Re-delegating <b>${esc(e.agent)}</b>: ${esc(e.reason)}`;
    case "assemble": return `Assembling final plan (${esc(e.status)})`;
    case "finish": return `Finished: <b>${esc(e.status)}</b> in ${e.elapsed_s}s`;
    case "error": return "Internal error: " + esc(e.detail);
    default: return esc(k + " " + (e.detail || ""));
  }
};

/* ---------------- init */
async function init() {
  const r = await (await fetch("/api/status?refresh=1")).json();
  App.state.engines = r.engines; App.state.presets = r.presets;
  document.querySelectorAll("#engSeg button").forEach(b => {
    const e = r.engines[b.dataset.v]; b.disabled = !(e && e.available); b.title = e ? e.note : "";
  });
  $("cases").innerHTML = r.presets.map((p, i) => `<button class="case" data-i="${i}"><span class="n">${i + 1}</span><span>${esc(p.label.replace(/^\d+\.\s*/, ""))}</span></button>`).join("");
  $("cases").querySelectorAll(".case").forEach(b => b.onclick = () => pickPreset(+b.dataset.i));
  pickPreset(0); engineNote(); idleCards(); await refreshRunsList();
}

function pickPreset(i) {
  const p = App.state.presets[i]; App.state.preset = p.id;
  const t = p.trip, pr = p.preferences || {};
  ["origin", "destination", "depart", "return", "travelers", "currency"].forEach(k => $(k).value = t[k] ?? "");
  $("budget").value = p.budget; $("max_stops").value = pr.max_stops;
  $("interests").value = (pr.interests || []).join(", ");
  $("pace").value = pr.pace || "relaxed"; $("notes").value = pr.notes || "";
  $("include_acts").checked = pr.include_activities !== false;
  const d = p.faults.down || [];
  $("f_expedia").checked = d.includes("expedia"); $("f_edreams").checked = d.includes("edreams");
  $("f_web").checked = d.includes("web"); $("f_sloppy").checked = !!p.faults.sloppy_flight;
  App.state.presetSig = JSON.stringify(formFields());
  formChanged();
}

/* the mission as the form currently describes it */
function formFields() {
  const down = [];
  if ($("f_expedia").checked) down.push("expedia");
  if ($("f_edreams").checked) down.push("edreams");
  if ($("f_web").checked) down.push("web");
  return {
    trip: {origin: $("origin").value.trim(), destination: $("destination").value.trim(), depart: $("depart").value.trim(),
           return: $("return").value.trim(), travelers: parseInt($("travelers").value) || 0, currency: $("currency").value.trim()},
    budget: parseFloat($("budget").value) || 0,
    preferences: {max_stops: parseInt($("max_stops").value) || 0,
                  interests: $("interests").value.split(",").map(s => s.trim()).filter(Boolean),
                  pace: $("pace").value, notes: $("notes").value.trim(), include_activities: $("include_acts").checked},
    faults: {down, sloppy_flight: $("f_sloppy").checked},
  };
}

/* keep the test-case highlight, "Expected" box, activity fields and fault warning honest */
function formChanged() {
  const f = formFields(), custom = JSON.stringify(f) !== App.state.presetSig;
  const i = App.state.presets.findIndex(p => p.id === App.state.preset);
  $("cases").querySelectorAll(".case").forEach((b, j) => { b.classList.toggle("on", j === i); b.classList.toggle("custom", j === i && custom); });
  const p = App.state.presets[i];
  $("expect").hidden = false;
  $("expect").innerHTML = custom ? `<b>Custom mission</b> - edited from test case ${i + 1}, so the expected outcome no longer applies. The run will be saved as <i>custom</i>.`
                                 : "<b>Expected:</b> " + esc(p.expect);
  $("actsFields").style.display = f.preferences.include_activities ? "" : "none";
  const faults = [...f.faults.down.map(x => x === "web" ? "web down (incl. Tier-2 fallback)" : x + " down"), ...(f.faults.sloppy_flight ? ["wrong max_stops"] : [])];
  $("faultWarn").hidden = !faults.length;
  $("faultWarn").innerHTML = `⚠ ${faults.length} fault(s) ON: ${esc(faults.join(", "))}. Results will reflect these simulated failures.`;
}
document.querySelectorAll("#v-mission input, #v-mission select, #v-mission textarea").forEach(el => {
  el.addEventListener("input", formChanged); el.addEventListener("change", formChanged);
});

function idleCards() {
  const ids = App.state.arch === "solo" ? ["orchestrator", "trip-solo"] : ["orchestrator", "flight-searcher", "hotel-searcher", "activity-planner", "area-guide"];
  $("agentCards").style.gridTemplateColumns = `repeat(${ids.length},1fr)`;
  $("agentCards").innerHTML = ids.map(id => {
    const m = META[id];
    return `<div class="acard" id="ac-${id}" style="--c:${m.c}"><div class="hd"><div class="ic">${m.ic}</div><div><div class="nm">${m.name}</div><div class="rl">${m.role}</div></div></div>
      <div class="st"><span class="pill">idle</span></div><div class="mt"></div></div>`;
  }).join("");
}

function setCard(id, status, meta, running) {
  const c = $("ac-" + id); if (!c) return;
  c.classList.toggle("running", !!running);
  c.querySelector(".st").innerHTML = `<span class="pill ${status}${running ? " pulse" : ""}">${esc(status || "idle")}</span>`;
  c.querySelector(".mt").innerHTML = meta || "";
}

/* ---------------- run */
$("runBtn").onclick = async () => {
  const f = formFields();
  const body = {preset: JSON.stringify(f) === App.state.presetSig ? App.state.preset : "custom",
                architecture: App.state.arch, engine: App.state.engine, web_mode: App.state.webMode || "lean", ...f};
  $("runBtn").disabled = true; $("runBtn").textContent = "Running...";
  const r = await fetch("/api/runs", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
  const j = await r.json();
  if (!r.ok) { alert(j.error); $("runBtn").disabled = false; $("runBtn").textContent = "Run mission"; return; }
  App.current = {id: j.id, events: [], request: body, agent_runs: []};
  App.listeners.forEach(fn => fn(null, App.current, "reset"));
  idleCards(); $("feed").innerHTML = "";
  $("planBox").innerHTML = '<div class="empty pulse">Agents are working… open <b>Architecture</b> to watch the flow live.</div>';
  $("runIdLbl").textContent = j.id;
  poll(0);
};

async function poll(since) {
  const s = await (await fetch(`/api/runs/${App.current.id}?since=${since}`)).json();
  const evs = s.events;
  App.current = {...s, events: App.current.events.concat(evs)};
  evs.forEach(addFeed);
  if (evs.length) App.listeners.forEach(fn => fn(evs, App.current, "live"));
  renderKpis(App.current); renderCards(App.current);
  if (s.final) {
    renderPlan(s.final, $("planBox"));
    $("runBtn").disabled = false; $("runBtn").textContent = "Run mission";
    refreshRunsList();
    return;
  }
  setTimeout(() => poll(s.n_events), 350);
}

function addFeed(e) {
  if (e.action === "model.turn") return;
  const d = document.createElement("div");
  const err = (e.action === "tool.call" && !e.ok) || (e.action === "check_trip" && !e.passed) || e.action === "exception" || e.action.startsWith("loop");
  d.className = "fe" + (err ? " err" : "") + (e.action === "re_delegate" ? " re" : "") + (e.action.startsWith("decide") ? " dec" : "");
  d.innerHTML = `<div class="tm">${(+e.t).toFixed(2)}s</div><div class="ac" style="color:${actorColor(e.actor)}">${esc(e.actor)}</div><div class="tx">${App.evText(e)}</div>`;
  $("feed").appendChild(d); $("feed").scrollTop = 1e9;
}

function renderKpis(s) {
  const f = s.final || {}, m = s.metrics || {};
  $("kStatus").className = "pill " + s.status; $("kStatus").textContent = (s.status || "").toUpperCase();
  $("kElapsed").textContent = (f.elapsed_s ?? s.elapsed ?? 0) + "s";
  $("kAgents").textContent = f.subagent_calls ?? (s.agent_runs || []).length;
  $("kTools").textContent = m.tool_calls ?? f.tool_calls_est ?? "-";
  $("kRounds").textContent = f.rounds_used ?? "-";
  const demo = (s.request || {}).engine === "demo";
  $("kTokens").textContent = f.tokens != null ? fmt(f.tokens) : (demo ? "N/A" : "-");
  $("kCost").textContent = f.cost_usd != null ? "$" + f.cost_usd : (demo ? "N/A" : "-");
}

function renderCards(s) {
  const runs = s.agent_runs || [];
  const latest = {};
  runs.forEach(r => latest[r.agent] = r);
  setCard("orchestrator", s.final ? s.final.status : "running",
          `${runs.length} delegation(s)<br>${s.final ? "rounds " + (s.final.rounds_used ?? 0) : "coordinating"}`, !s.final);
  const plan = (s.events || []).find(e => e.action === "decide.plan");
  if (plan) ["flight-searcher", "hotel-searcher", "activity-planner"].filter(a => !plan.agents.includes(a))
    .forEach(a => setCard(a, "skipped", "not delegated<br>" + esc(plan.reason).slice(0, 90)));
  Object.entries((s.final || {}).skipped || {}).forEach(([a, why]) => setCard(a, "skipped", "optional - continued without it<br>" + esc(why).slice(0, 90)));
  Object.values(latest).filter(r => !((s.final || {}).skipped || {})[r.agent]).forEach(r => {
    const d = r.diagnostics || {};
    const health = r.status === "running" ? "" : (d.healthy === false ? '<span style="color:var(--bad)">⚠ check health</span>' : '<span style="color:var(--ok)">✓ healthy</span>');
    setCard(r.agent, r.status,
      `round ${r.round} · budget ${fmt(r.mission.budget.amount)}<br>${r.tool_calls.length} tool calls${r.metrics && r.metrics.seconds != null ? " · " + r.metrics.seconds + "s" : ""}<br>${health}`
      + (r.mission.retry_reason ? `<br><span class="retry">↻ ${esc(r.mission.retry_reason).slice(0, 80)}</span>` : ""),
      r.status === "running");
  });
}

/* ---------------- final plan */
App.renderPlan = renderPlan;
function renderPlan(f, box) {
  const cur = ((App.current || {}).request || {}).trip?.currency || "ILS";
  if (f.status === "needs_input") {
    box.innerHTML = `<div class="opt" style="border-color:var(--warn)"><h3>❓ The orchestrator needs more information</h3><p>${esc(f.question)}</p><p class="muted">No agent was called and no tool was used.</p></div>`;
    return;
  }
  const fl = f.flight, ho = f.hotel, ac = f.activities;
  const fp = fl?.price?.total || 0, hp = ho?.total_price || 0, ap = ac?.known_total || 0, B = f.budget || 1;
  const scale = Math.max(B, fp + hp + ap), pct = v => (v / scale * 100).toFixed(2);
  const EV = {synthetic: ["synthetic lab data", "unk"], live: ["read live this run", ""], estimate: ["INDICATIVE price", "flag"]};
  const evTag = o => EV[o.evidence] ? `<span class="tag ${EV[o.evidence][1]}">${EV[o.evidence][0]}</span>` : "";
  const P = f.places || {}, dec = f.decision || {}, cv = dec.combination || {};
  const dcls = f.status === "success" ? "d-rec" : f.status === "partial" ? "d-ok" : "d-no";
  let h = (P.origin ? `<div class="places">✈ <b>${esc(P.origin.city)}</b> (${esc(P.origin.code)}) → <b>${esc(P.destination.city)}</b>
      (${esc((P.destination.airports || []).join(", "))}) <span class="muted">· typed "${esc(P.origin.input)}" → "${esc(P.destination.input)}",
      resolved by ${esc(P.destination.resolved_by)}${f.coverage && !f.coverage.flights ? " · not covered by the lab connectors: web search" : ""}</span>
      ${f.cost_usd != null ? `<span class="tag" style="margin-left:auto">cost $${f.cost_usd}</span>` : ""}${f.cost_estimate ? `<span class="tag">est. ${esc(f.cost_estimate)}</span>` : ""}</div>` : "")
    + `<div class="decision ${dcls}"><div><small>Decision</small><b>${esc(dec.label || f.status)}</b><span>${esc(f.status_reason || "")}</span></div>
      ${cv.reason ? `<div class="dalts"><small>Flight + hotel combination (code)</small><div>${esc(cv.reason)}</div>${cv.fix ? `<div><b>Fix:</b> ${esc(cv.fix)}</div>` : ""}</div>` : ""}</div>`
    + `<div class="bud"><div style="display:flex;align-items:baseline;gap:10px"><b style="font-size:20px">${fmt(f.total_cost)}</b><span class="muted">of ${fmt(f.budget)} ${cur}</span>
    <span class="pill ${f.check_report === "pass" ? "pass" : "fail"}" style="margin-left:auto">validator: ${f.check_report === "pass" ? "PASS" : "FAIL"}</span></div>
    <div class="budbar"><span style="width:${pct(fp)}%;background:var(--flight)"></span><span style="width:${pct(hp)}%;background:var(--hotel)"></span><span style="width:${pct(ap)}%;background:var(--act)"></span></div>
    <div class="legend"><span><i style="background:var(--flight)"></i>flight ${fmt(fp)}</span><span><i style="background:var(--hotel)"></i>hotel ${fmt(hp)}</span><span><i style="background:var(--act)"></i>activities ${fmt(ap)}</span><span>remaining ${fmt(B - fp - hp - ap)}</span></div></div>`;
  h += `<div class="plan"><div>`;
  const flightCard = (o, top) => `<div class="opt c-flight ${top ? "" : "alt"}">${top ? '<span class="reco">RECOMMENDED</span>' : ""}<h3>\u2708 ${esc(o.airline)} \u00b7 ${fmt(o.price?.total)} ${cur}</h3>
      ${top ? `<div>Out ${esc(o.outbound)}<br>Back ${esc(o.return)}</div>` : ""}
      <div style="margin-top:6px"><span class="tag ${o.stops === "unknown" ? "unk" : ""}">${esc(o.stops)} stop(s)${o.via ? " via " + esc(o.via) : ""}</span>${top ? `<span class="tag">${o.travelers} travelers</span>` : ""}<span class="tag ${o.baggage !== "included" ? "unk" : ""}">baggage ${esc(o.baggage)}</span>${evTag(o)}</div>
      ${o.why ? `<div class="why">${top ? "Why: " : ""}${esc(o.why)}</div>` : ""}
      ${top && o.evidence !== "synthetic" ? `<div class="muted" style="font-size:12px;margin-top:4px">${esc(o.price_basis || "")} \u00b7 ${esc(o.source_url || "")}</div>` : ""}
      <div class="src">${esc(o.source)} \u00b7 ${esc(o.offer_id || "")}${top ? " \u00b7 " + esc(o.retrieved_at) : ""}</div></div>`;
  const hotelCard = (o, top) => `<div class="opt c-hotel ${top ? "" : "alt"}">${top ? '<span class="reco">RECOMMENDED</span>' : ""}<h3>\u2302 ${esc(o.name)} \u00b7 ${fmt(o.total_price)} ${cur}</h3>
      ${top ? `<div>${esc(o.area)} \u00b7 ${esc(o.check_in)} \u2192 ${esc(o.check_out)} \u00b7 ${o.nights ?? "?"} nights</div>` : `<div class="muted" style="font-size:12px">${esc(o.area)}</div>`}
      <div style="margin-top:6px"><span class="tag ${typeof o.rating !== "number" ? "flag" : ""}">${typeof o.rating === "number" ? "rating " + o.rating : "\u26A0 NO RATING"}</span><span class="tag ${o.cancellation !== "free" ? "unk" : ""}">cancellation ${esc(o.cancellation)}</span>${evTag(o)}</div>
      ${o.why ? `<div class="why">${top ? "Why: " : ""}${esc(o.why)}</div>` : ""}
      ${top && o.evidence !== "synthetic" ? `<div class="muted" style="font-size:12px;margin-top:4px">${esc(o.price_basis || "")} \u00b7 ${esc(o.source_url || "")}</div>` : ""}
      <div class="src">${esc(o.source)}${top ? " \u00b7 " + esc(o.offer_id || "") + " \u00b7 " + esc(o.retrieved_at) : ""}</div></div>`;
  const alts = (list, card, label) => (list || []).length ? `<div class="altwrap"><div class="altlbl">${label}</div><div class="alts">${list.map(o => card(o, false)).join("")}</div></div>` : "";
  h += fl ? flightCard(fl, true) + alts(f.flight_alternatives, flightCard, "Other flight options") : `<div class="opt bad"><h3>\u2708 No flight meets the hard constraints</h3></div>`;
  h += ho ? hotelCard(ho, true) + alts(f.hotel_alternatives, hotelCard, "Other hotel options") : `<div class="opt bad"><h3>\u2302 No hotel meets the hard constraints</h3></div>`;
  if (f.nearby && (f.nearby.nearby || []).length) {
    h += `<div class="opt c-guide"><h3>\u2316 Near ${esc(f.nearby.hotel || "the hotel")} (${esc(f.nearby.area)})</h3><div class="muted" style="font-size:12.5px;margin-bottom:6px">${esc(f.nearby.summary || "")}</div>
      <table class="mini">${f.nearby.nearby.map(x => `<tr><td><span class="tag">${esc(x.category)}</span></td><td>${esc(x.name)}<div class="muted" style="font-size:11.5px">${esc(x.why_relevant || "")}</div></td><td class="mono" style="white-space:nowrap">${x.walk_minutes === "unknown" || x.walk_minutes == null ? "? min" : esc(x.walk_minutes) + " min walk"}</td></tr>`).join("")}</table>
      <div class="src">${esc((f.nearby.nearby[0] || {}).source || "")}</div></div>`;
  }
  if (ac) {
    h += `<div class="opt c-act"><h3>\u2726 Activities \u00b7 ${fmt(ac.known_total)} ${cur} known</h3>` +
      (ac.days || []).map(d => `<div class="day"><b>${esc(d.date)}</b>${d.items.length ? `<ul>${d.items.map(i => `<li>${esc(i.name)} \u00b7 ${i.price_per_person === 0 ? "free" : fmt(i.total) + " " + cur} <span class="muted mono" style="font-size:11px">[${esc(i.source)}]</span></li>`).join("")}</ul>` : ' <span class="muted">travel / free time</span>'}</div>`).join("") +
      ((ac.unknown_price_items || []).length ? `<div class="muted" style="font-size:12px;margin-top:6px">Unknown price (not counted): ${ac.unknown_price_items.map(i => esc(i.name)).join(", ")}</div>` : "") + `</div>`;
  }
  if ((f.reference_prices || []).length) {
    h += `<div class="opt" style="border-color:rgba(251,191,36,.5)"><h3>ℹ Prices seen for nearby dates (not your dates - indicative)</h3><table class="mini">
      ${f.reference_prices.map(r => `<tr><td><span class="tag">${esc(r.kind)}</span></td><td>${esc(r.what)}<div class="muted" style="font-size:11px">${esc(r.dates)}</div></td>
        <td class="mono">${r.amount_in_trip_currency != null ? fmt(r.amount_in_trip_currency) + " " + esc(r.trip_currency) : esc(r.amount + " " + r.currency)} / ${esc(r.per || "")}</td>
        <td><a href="${esc(r.source_url)}" target="_blank" rel="noopener" style="color:#93c5fd">source</a></td></tr>`).join("")}</table>
      <div class="muted" style="font-size:11.5px;margin-top:4px">Dates are a hard constraint, so these are not offered as the plan. Converted by code with the official rates.</div></div>`;
  }
  if ((f.combinations || []).length) {
    h += `<div class="opt"><h3>\u2194 Flight \u00d7 hotel combinations (checked by code)</h3><table class="mini"><tr><th>Flight</th><th>Hotel</th><th>Total</th><th>Usable h</th><th></th></tr>
      ${f.combinations.slice(0, 6).map((c, i) => `<tr><td>${i === 0 && c.viable ? "\u2605 " : ""}${esc(c.flight)}<div class="muted" style="font-size:11px">lands ${esc(c.arrival)} \u00b7 back ${esc(c.return_departure)}</div></td>
        <td>${esc(c.hotel)}</td><td class="mono">${fmt(c.total)}</td><td class="mono">${c.usable_hours ?? "?"}</td>
        <td>${c.viable ? '<span class="tag">viable</span>' : '<span class="tag flag">not viable</span>'}${(c.flags || []).length ? `<div class="muted" style="font-size:11px">${esc(c.flags.join("; "))}</div>` : ""}</td></tr>`).join("")}</table>
      <div class="muted" style="font-size:11.5px;margin-top:4px">Usable hours = return departure \u2212 arrival \u2212 1.5 h airport \u2212 1 h to the hotel.</div></div>`;
  }
  h += `</div><div>`;
  if ((f.red_flags || []).length) h += `<div class="opt redflags"><h3>⚠ Red flags · ${f.red_flags.length}</h3><ul class="unk">${f.red_flags.map(x => `<li>${esc(x)}</li>`).join("")}</ul></div>`;
  h += `<div class="opt"><h3>Summary</h3><ol class="sum">${(f.summary || []).map(l => `<li>${esc(l)}</li>`).join("")}</ol></div>`;
  if ((f.suggestions || []).length) h += `<div class="opt" style="border-color:rgba(251,191,36,.5)"><h3>↪ Cheapest change to make it work</h3><ul class="unk">${f.suggestions.map(s => `<li>${esc(s)}</li>`).join("")}</ul></div>`;
  if ((f.manual_links || []).length) h += `<div class="opt"><h3>↗ Check yourself</h3>${f.manual_links.map(l => `<div style="font-size:12.8px;margin:4px 0"><a href="${esc(l.url)}" target="_blank" rel="noopener" style="color:#93c5fd">${esc(l.label.split(" - ")[0])}</a> <span class="muted">- ${esc(l.label.split(" - ").slice(1).join(" - "))}</span></div>`).join("")}</div>`;
  h += `<div class="opt"><h3>Unknowns & flags · ${(f.unknowns || []).length}</h3><ul class="unk">${(f.unknowns || []).map(u => `<li>${esc(u)}</li>`).join("") || "<li>none</li>"}</ul></div>`;
  h += `</div></div>`;
  box.innerHTML = h;
}

/* ---------------- runs */
App.fetchRun = async id => (await fetch(`/api/runs/${id}`)).json();
async function refreshRunsList() {
  App.state.runs = await (await fetch("/api/runs")).json();
  const opts = App.state.runs.map(r => `<option value="${r.id}">${r.id} · ${esc(r.preset || "custom")} · ${r.architecture === "solo" ? "single" : "orchestrator"} · ${esc(r.engine)} · ${esc(r.status)}</option>`).join("");
  ["replaySel", "inspSel"].forEach(id => { const s = $(id), v = s.value; s.innerHTML = opts || '<option value="">no runs yet</option>'; if (v) s.value = v; });
  if (App.current && App.current.id) { $("replaySel").value = App.current.id; $("inspSel").value = App.current.id; }
}
App.refreshRunsList = refreshRunsList;

async function loadRuns() {
  await refreshRunsList();
  const rows = App.state.runs;
  if (!rows.length) { $("runsBox").innerHTML = '<div class="empty">No runs yet.</div>'; return; }
  $("runsBox").innerHTML = `<table class="t"><thead><tr><th>Run</th><th>Case</th><th>Architecture</th><th>Engine</th><th>Status</th><th>Time</th><th>Agents / tools</th><th>Re-deleg.</th><th>check_trip</th><th>Unknowns</th><th>Injection flagged</th><th>Cost</th></tr></thead><tbody>${
    rows.map(r => `<tr class="click" data-id="${r.id}"><td class="mono" style="font-size:11px">${r.id}</td><td>${esc(r.preset || "custom")}</td><td>${r.architecture === "solo" ? "single agent" : "orchestrator"}</td><td>${esc(r.engine)}</td>
      <td><span class="pill ${r.status}">${esc(r.status)}</span></td><td>${r.elapsed_s}s</td><td>${r.subagent_calls ?? "-"} / ${r.tool_calls ?? "-"}</td><td>${r.rounds ?? "-"}</td>
      <td style="max-width:240px">${esc(r.check)}</td><td>${r.unknowns}</td><td>${r.injection_flagged ? '<span class="pill ok">yes</span>' : "-"}</td><td>${r.cost_usd != null ? "$" + r.cost_usd : "N/A"}</td></tr>`).join("")
  }</tbody></table><p class="muted" style="font-size:12px;margin:12px 0 0">Click a row to open it in the Run Inspector.</p>`;
  $("runsBox").querySelectorAll("tr.click").forEach(tr => tr.onclick = () => { $("inspSel").value = tr.dataset.id; App.show("inspect"); });
}

init();
