/* Core: state, navigation, Mission Control, Runs. Shared helpers live on window.App. */
const $ = id => document.getElementById(id);
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const fmt = n => (n === null || n === undefined || n === "") ? "unknown" : (typeof n === "number" ? n.toLocaleString() : esc(n));

const META = {
  orchestrator:      {name:"Shop orchestrator", role:"plans the pipeline, decides", c:"var(--orch)", ic:"◈"},
  "product-scout":   {name:"Product scout", role:"candidate models + specs", c:"var(--flight)", ic:"⌖"},
  "deal-hunter":     {name:"Deal hunter", role:"Zap, IL retailers, price cache", c:"var(--hotel)", ic:"₪"},
  "review-analyst":  {name:"Review analyst", role:"ratings + reliability", c:"var(--act)", ic:"★"},
  "recommender":     {name:"Recommender", role:"top 3 + which one", c:"var(--guide)", ic:"✔"},
  "shop-solo":       {name:"Shop solo (baseline)", role:"one agent, four skills", c:"var(--store)", ic:"◎"},
  validator:         {name:"Validator", role:"check_shop.py", c:"var(--val)", ic:"✓"},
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
  if (v === "store") openStore();
  if (v === "runs") loadRuns();
  if (v === "auto") window.Auto && Auto.open();
  else window.Auto && Auto.close();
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
    case "start": return `Run started: ${e.architecture === "solo" ? "single agent" : "orchestrator + 4 agents (pipeline)"}, engine ${esc(e.engine)}`;
    case "intake.ok": return `Intake complete: ${esc(e.need.category)}, ${(e.need.must_haves || []).length} must-have(s), budget ${fmt(e.budget)}; FX ${esc(e.fx)}`;
    case "intake.needs_input": return "Intake stopped - missing: " + esc((e.missing || []).concat(e.problems || []).join(", "));
    case "gate.ask": return `✋ Feasibility gate (code, $0): ${esc(e.detail)}`;
    case "evidence.enforce": return e.corrected ? `Evidence rules (code): corrected ${e.corrected} total(s)/label(s)` : "Evidence rules (code): all totals and evidence labels consistent";
    case "gates.apply": return `Code gates: decision ${esc(e.decision)}${e.target ? " → " + esc(e.target) : ""}${(e.notes || []).length ? " · " + esc(e.notes.join("; ")).slice(0, 160) : ""}`;
    case "assessment": return `Assessment: ${esc(e.decision)}${e.target ? " → " + esc(e.target) : ""} - ${esc(e.reason || "").slice(0, 140)}`;
    case "research.skip": return `Research skipped (${esc(e.target || "")}): ${esc(e.detail)}`;
    case "output.repair": return `Invalid contract JSON - repair turn ${e.ok ? "succeeded" : "failed"}`;
    case "output.salvaged": return `♻ ${esc(e.detail)}`;
    case "limit.budget": case "limit.cost": return `⛔ ${esc(e.detail)}`;
    case "budget.split": return "Budget split " + Object.entries(e.split).map(([x, v]) => `${x.split("-")[0]} ${fmt(v)}`).join(" · ");
    case "delegate": return `Delegated to <b>${esc(e.agent)}</b> (${esc(e.stage)}${e.round ? ", round " + e.round : ""})`;
    case "tool.call": return `${e.ok ? "✓" : "✗"} <b>${esc(e.tool)}</b> ${esc(Object.values(a).join(", "))} → ${esc(e.detail)}`;
    case "model.turn": return `model turn ${e.turn ?? ""}: ${e.tool_uses && e.tool_uses.length ? "calls " + esc(e.tool_uses.join(", ")) : "answers (" + esc(e.stop_reason) + ")"}`;
    case "loop.suspect": return `⚠ loop suspected: ${esc(e.tool)} ${esc(e.detail)}`;
    case "loop.max_turns": return `⚠ ${esc(e.detail)}`;
    case "tool.limit": return `⚠ ${esc(e.detail)}`;
    case "fx.loaded": return "Exchange rates: " + esc(e.detail);
    case "source.blocked": return "\u26D4 " + esc(e.detail);
    case "fallback.open": return `↪ Tier 2: ${esc(e.detail)}`;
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
    case "decide.fanout": return "Decision: parallel \u2014 " + esc(e.reason);
    case "db.learn": return "\u26C1 DB: " + esc(e.detail);
    case "check_shop": return `${e.passed ? "PASS" : "FAIL"} \u2014 ${esc((e.lines || []).filter(l => l.startsWith("FAIL") || l.startsWith("PICK1")).join(" | "))}`;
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
  App.state.engines = r.engines; App.state.presets = r.presets; App.state.real = r.real_catalog; App.state.src = r.sources;
  App.seg("catSeg", v => { setCatalog(v); formChanged(); });
  document.querySelectorAll("#engSeg button").forEach(b => {
    const e = r.engines[b.dataset.v]; b.disabled = !(e && e.available); b.title = e ? e.note : "";
  });
  $("cases").innerHTML = r.presets.map((p, i) => `<button class="case" data-i="${i}"><span class="n">${i + 1}</span><span>${esc(p.label.replace(/^\d+\.\s*/, ""))}</span></button>`).join("");
  $("cases").querySelectorAll(".case").forEach(b => b.onclick = () => pickPreset(+b.dataset.i));
  pickPreset(0); engineNote(); idleCards(); await refreshRunsList();
}

function pickPreset(i) {
  const p = App.state.presets[i]; App.state.preset = p.id;
  const n = p.need;
  const known = ["laptop", "dishwasher", "refrigerator", "air fryer"].includes(n.category);
  $("category").value = known ? n.category : "other"; $("category_other").value = known ? "" : n.category;
  $("query").value = n.query || ""; $("must_haves").value = n.must_haves_text || ""; $("brands").value = n.brands || "";
  $("priority").value = n.priority || "balanced"; $("budget").value = p.budget || ""; $("currency").value = "ILS";
  setCatalog(p.catalog || "sample");
  renderSources(true);
  const d = p.faults.down || [];
  ["zap", "retailers", "reviews", "web", "cache"].forEach(k => $("f_" + k).checked = d.includes(k));
  $("f_wrong_budget").checked = !!p.faults.wrong_budget;
  App.state.presetSig = JSON.stringify(formFields());
  formChanged();
}

function setCatalog(v) {
  App.state.catalog = v;
  $("catSeg").querySelectorAll("button").forEach(b => b.classList.toggle("on", b.dataset.v === v));
  renderSources(false);
  const r = App.state.real;
  $("catSeg").querySelector('[data-v="real"]').disabled = !r;
  $("catNote").textContent = v === "real" ? (r ? `Real models seen on Zap/manufacturer pages on ${r.built_at}: ${r.models} models, ${r.with_photo} with photos. Prices are a dated snapshot.` : "")
                                          : "Fictional models (-F#) for free, repeatable tests - no real photos. For real product photos choose Real snapshot (cases R1-R3); works in Demo too, no API key needed.";
}
const MH_HINT = {laptop: "keys: ram_gb, storage_gb, screen_in, weight_kg, battery_h, refresh_hz", dishwasher: "keys: width_cm, place_settings, noise_db, energy_class",
                 refrigerator: "keys: capacity_l, width_cm, height_cm, energy_class, no_frost",
                 "air fryer": "no catalog yet - a live engine discovers models on the web"};
function formFields() {
  const cat = $("category").value === "other" ? $("category_other").value.trim() : $("category").value;
  return {
    need: {category: cat, query: $("query").value.trim(), must_haves_text: $("must_haves").value.trim(), brands: $("brands").value.trim(),
           priority: $("priority").value, notes: ""},
    budget: parseFloat($("budget").value) || 0, currency: $("currency").value.trim() || "ILS", catalog: App.state.catalog || "sample",
    ...(App.state.catalog === "real" && App.state.src ? {sources: [...document.querySelectorAll("#srcBox input:checked")].map(x => x.value)} : {}),
    faults: {down: ["zap", "retailers", "reviews", "web", "cache"].filter(k => $("f_" + k).checked), wrong_budget: $("f_wrong_budget").checked},
  };
}

/* Sources: which price sources a real-catalog search may use. Defaults per category; code enforces the choice. */
function renderSources(resetToDefaults) {
  const s = App.state.src, box = $("srcBox");
  if (!s) { box.innerHTML = ""; return; }
  const cat = $("category").value, real = App.state.catalog === "real";
  const was = new Set([...box.querySelectorAll("input:checked")].map(x => x.value));
  const on = resetToDefaults || !box.children.length ? new Set(s.defaults[cat] || s.sources.map(x => x.id)) : was;
  box.innerHTML = s.sources.map(x => `<label class="src${real ? "" : " off"}" title="${esc(x.note)}"><input type="checkbox" value="${x.id}" ${on.has(x.id) ? "checked" : ""} ${real ? "" : "disabled"}> ${esc(x.label)}</label>`).join("");
  box.querySelectorAll("input").forEach(i => i.addEventListener("change", formChanged));
  $("srcNote").textContent = real ? "Not read directly: " + Object.keys(s.not_read).map(d => d.replace(".co.il", "")).join(", ") + " (they refuse automated visitors; their prices still come in through Zap). International stores: not yet."
                                  : "Sources apply to the Real snapshot catalog; Sample uses made-up offers.";
}
$("category").addEventListener("change", () => renderSources(true));

function formChanged() {
  const f = formFields(), custom = JSON.stringify(f) !== App.state.presetSig;
  const i = App.state.presets.findIndex(p => p.id === App.state.preset);
  $("cases").querySelectorAll(".case").forEach((b, j) => { b.classList.toggle("on", j === i); b.classList.toggle("custom", j === i && custom); });
  const p = App.state.presets[i];
  $("expect").hidden = false;
  $("expect").innerHTML = custom ? `<b>Custom mission</b> - edited from test case ${i + 1}; the expected outcome no longer applies. Saved as <i>custom</i>.`
                                 : "<b>Expected:</b> " + esc(p.expect);
  $("category_other").style.display = $("category").value === "other" ? "" : "none";
  $("mhHint").textContent = MH_HINT[$("category").value] || "use spec keys the scout can verify";
  const fl = [...f.faults.down.map(x => x + " down"), ...(f.faults.wrong_budget ? ["recommender wrong budget"] : [])];
  $("faultWarn").hidden = !fl.length;
  $("faultWarn").innerHTML = `⚠ ${fl.length} fault(s) ON: ${esc(fl.join(", "))}. Results will reflect these simulated failures.`;
}
document.querySelectorAll("#v-mission input, #v-mission select, #v-mission textarea").forEach(el => {
  el.addEventListener("input", formChanged); el.addEventListener("change", formChanged);
});

function idleCards() {
  const ids = App.state.arch === "solo" ? ["orchestrator", "shop-solo"] : ["orchestrator", "product-scout", "deal-hunter", "review-analyst", "recommender"];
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
async function startRun(body) {
  $("runBtn").disabled = true; $("runBtn").textContent = "Running...";
  const r = await fetch("/api/runs", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
  const j = await r.json();
  if (!r.ok) { alert(j.error); $("runBtn").disabled = false; $("runBtn").textContent = "Run mission"; return; }
  App.current = {id: j.id, events: [], request: body, agent_runs: []};
  App.listeners.forEach(fn => fn(null, App.current, "reset"));
  idleCards(); $("feed").innerHTML = "";
  $("planBox").innerHTML = '<div class="empty pulse">Agents are working… open <b>Architecture</b> to watch the flow live.</div>';
  $("runIdLbl").textContent = j.id;
  App.storeRun = j.id;
  $("storeBox").innerHTML = `<div class="empty pulse">Run ${esc(j.id)} is in progress - its result appears here when the agents finish.</div>`;
  poll(0);
}
/* re-run the shown request with changes: {proceed:true} or {budget:N} (used by the feasibility gate and alternatives) */
App.rerun = async (runId, changes) => {
  const s = (App.current && App.current.id === runId) ? App.current : await App.fetchRun(runId);
  const req = {...(s.request || {}), ...changes, preset: "custom"};
  delete req.id;
  if (document.body.classList.contains("solo")) {     // storefront window: start the run, then show it here
    const r = await fetch("/api/runs", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(req)});
    const j = await r.json();
    if (!r.ok) { alert(j.error); return; }
    window.location.href = `/?view=store&run=${encodeURIComponent(j.id)}&solo=1`;
    return;
  }
  startRun(req);
};
$("runBtn").onclick = async () => {
  const f = formFields();
  const body = {preset: JSON.stringify(f) === App.state.presetSig ? App.state.preset : "custom",
                architecture: App.state.arch, engine: App.state.engine, ...f};
  return startRun(body);
};

async function poll(since) {
  const s = await (await fetch(`/api/runs/${App.current.id}?since=${since}`)).json();
  const evs = s.events;
  App.current = {...s, events: App.current.events.concat(evs)};
  evs.forEach(addFeed);
  if (evs.length) App.listeners.forEach(fn => fn(evs, App.current, "live"));
  renderKpis(App.current); renderCards(App.current);
  if (s.final) {
    renderCompact(s.final, $("planBox"));
    renderPlan(s.final, $("storeBox"), {...(s.request || {}), id: s.id});
    App.storeRun = s.id;
    if (s.final.status !== "needs_input") setTimeout(() => App.show("store"), 600);
    $("runBtn").disabled = false; $("runBtn").textContent = "Run mission";
    refreshRunsList();
    return;
  }
  setTimeout(() => poll(s.n_events), 350);
}

function addFeed(e) {
  if (e.action === "model.turn") return;
  const d = document.createElement("div");
  const err = (e.action === "tool.call" && !e.ok) || ((e.action === "check_trip" || e.action === "check_shop") && !e.passed) || e.action === "exception" || e.action.startsWith("loop");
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
  Object.values(latest).forEach(r => {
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

/* Illustrations for products without a real photo (lab fixtures are fictional models). Clearly labelled. */
function brandColor(name) { let h = 0; for (const ch of String(name || "x")) h = (h * 31 + ch.charCodeAt(0)) % 360; return `hsl(${h} 70% 62%)`; }
function illus(category, brand) {
  const c = brandColor(brand), cat = String(category || "").toLowerCase();
  if (cat.includes("laptop")) return `<svg viewBox="0 0 200 130"><rect x="38" y="10" width="124" height="80" rx="7" fill="#2c2340" stroke="${c}" stroke-width="3"/><rect x="47" y="19" width="106" height="62" rx="3" fill="url(#g1)"/><path d="M18 96h164l-12 16H30z" fill="#3a2e52" stroke="${c}" stroke-width="3"/><rect x="88" y="99" width="24" height="4" rx="2" fill="${c}"/><defs><linearGradient id="g1" x1="0" x2="1"><stop offset="0" stop-color="${c}" stop-opacity=".55"/><stop offset="1" stop-color="#ff7a59" stop-opacity=".25"/></linearGradient></defs></svg>`;
  if (cat.includes("dish")) return `<svg viewBox="0 0 160 170"><rect x="22" y="8" width="116" height="154" rx="9" fill="#2c2340" stroke="${c}" stroke-width="3"/><rect x="22" y="8" width="116" height="30" rx="9" fill="#3a2e52" stroke="${c}" stroke-width="3"/><circle cx="44" cy="23" r="6" fill="${c}"/><rect x="60" y="19" width="48" height="8" rx="4" fill="#4a3d5c"/><rect x="40" y="52" width="80" height="6" rx="3" fill="${c}" opacity=".8"/><rect x="34" y="66" width="92" height="84" rx="5" fill="none" stroke="#4a3d5c" stroke-width="2"/></svg>`;
  if (cat.includes("fryer")) return `<svg viewBox="0 0 160 160"><rect x="30" y="14" width="100" height="132" rx="40" fill="#2c2340" stroke="${c}" stroke-width="3"/><rect x="44" y="80" width="72" height="50" rx="14" fill="#3a2e52" stroke="${c}" stroke-width="2"/><circle cx="80" cy="46" r="14" fill="none" stroke="${c}" stroke-width="4"/><rect x="66" y="100" width="28" height="6" rx="3" fill="${c}"/></svg>`;
  return `<svg viewBox="0 0 160 160"><rect x="26" y="34" width="108" height="100" rx="12" fill="#2c2340" stroke="${c}" stroke-width="3"/><path d="M26 58h108" stroke="${c}" stroke-width="3"/><circle cx="80" cy="96" r="18" fill="none" stroke="${c}" stroke-width="3"/></svg>`;
}
function stars(r) {
  if (typeof r !== "number") return '<span class="chip bad">⚠ no rating</span>';
  const full = Math.round(r);
  return `<span class="stars">${"★".repeat(full)}<span class="off">${"★".repeat(Math.max(0, 5 - full))}</span></span> <span class="muted" style="font-size:12px">${r}</span>`;
}
function ring(v) {
  const pct = Math.max(0, Math.min(10, v || 0)) / 10, C = 2 * Math.PI * 21;
  return `<svg class="ring" viewBox="0 0 54 54"><circle cx="27" cy="27" r="21" fill="rgba(15,11,20,.75)" stroke="#30243f" stroke-width="5"/><circle cx="27" cy="27" r="21" fill="none" stroke="url(#rg)" stroke-width="5" stroke-linecap="round" stroke-dasharray="${C * pct} ${C}" transform="rotate(-90 27 27)"/><text x="27" y="31" text-anchor="middle" font-size="12" font-weight="800" fill="#f6eff8">${v ?? "-"}</text><defs><linearGradient id="rg"><stop offset="0" stop-color="#ff7a59"/><stop offset="1" stop-color="#7ee081"/></linearGradient></defs></svg>`;
}

function renderPlan(f, box, req) {
  const num = v => typeof v === "number" ? v : null;
  const cur = (f.need || {}).currency || "ILS";
  const eng = (req && req.engine) || f.engine || "?";
  const engName = {demo: "Demo engine (scripted, no API key)", api: "Claude API (live model)", "claude-code": "Claude Code (live model)"}[eng] || eng;
  const strip = req ? `<div class="runstrip"><span class="chip">run ${esc(req.id || "")}</span><span class="chip eng-${esc(eng)}">${esc(engName)}</span>
      <span class="chip">catalog: ${req.catalog === "real" ? "real snapshot" : "sample (synthetic)"}</span><span class="chip">case ${esc(req.preset || "custom")}</span>
      ${f.cost_usd != null ? `<span class="chip">cost $${f.cost_usd}</span>` : ""}${f.cost_estimate ? `<span class="chip" title="estimate per run for this engine">est. ${esc(f.cost_estimate)}</span>` : ""}</div>` : "";
  if (f.status === "needs_input") {
    box.innerHTML = `<div class="opt" style="border-color:var(--warn)"><h3>❓ The orchestrator needs more information</h3><p>${esc(f.question)}</p><p class="muted">No agent was called and no tool was used.</p></div>`;
    return;
  }
  if (f.status === "needs_decision") {
    const g = f.gate || {}, rid = esc((req && req.id) || "");
    box.innerHTML = strip + `<div class="opt gate"><h3>✋ Before spending anything: this request is barely satisfiable</h3><p>${esc(f.question)}</p>
      <table class="cmpt" style="max-width:560px"><thead><tr><th>Cheapest models that meet your must-haves</th><th>Price (${cur})</th></tr></thead><tbody>
      ${(g.cheapest || []).map(c => `<tr><td>${esc(c.brand)} ${esc(c.model)}</td><td class="${c.price <= f.budget ? "win" : ""}">${fmt(c.price)}</td></tr>`).join("")}</tbody></table>
      <div class="gatebtns">${g.suggest_budget ? `<button class="btn primary" onclick="App.rerun('${rid}',{budget:${g.suggest_budget}})">Raise budget to ${fmt(g.suggest_budget)} ${cur}</button>` : ""}
      <button class="btn" onclick="App.rerun('${rid}',{proceed:true})">Continue anyway with ${fmt(f.budget)} ${cur}</button>
      <button class="btn" onclick="App.show('console')">Edit must-haves</button></div>
      <p class="muted">Checked by code against the catalog: no agent was called, no web search, cost $0.</p></div>`;
    return;
  }
  const picks = f.picks || [], need = f.need || {}, fn = f.funnel || {};
  const dec = f.decision || {};
  const VERD = {recommended: ["RECOMMENDED", "v-rec"], acceptable: ["BEST AVAILABLE", "v-ok"], not_recommended: ["NOT RECOMMENDED", "v-no"]};
  const floorOf = o => num(o.landed_total) ?? num(o.price);
  const EV = {synthetic: ["synthetic lab data", "warnt"], snapshot: ["dated snapshot", "warnt"], cache: ["cache (earlier run)", "warnt"],
              live: ["read live this run", "good"], estimate: ["ESTIMATE - no source", "bad"]};
  function decisionBanner() {
    const v = dec.verdict, cls = v === "recommended" ? "d-rec" : v === "acceptable" ? "d-ok" : "d-no";
    const alts = (f.alternatives || []).slice(0, 2), rid = esc((req && req.id) || "");
    return `<div class="decision ${cls}"><div><small>Decision</small><b>${esc(dec.label || "No recommendation")}</b>
      <span>${esc(f.status_reason || "")}</span></div>
      ${alts.length && v !== "recommended" ? `<div class="dalts"><small>Worth considering instead</small>${alts.map(a => `<div><b>${esc(a.brand)} ${esc(a.model)}</b> · ${fmt(a.price)} ${cur}
        <span class="muted">${esc(a.why_better || "")}</span>${rid ? ` <button class="btn sm" onclick="App.rerun('${rid}',{budget:${Math.ceil((a.price || 0) / 100) * 100}})">Run with ${fmt(Math.ceil((a.price || 0) / 100) * 100)}</button>` : ""}</div>`).join("")}</div>` : ""}</div>`;
  }
  const step = (n, l, note) => `<div class="st"><small>${l}</small><b>${n ?? "-"}</b>${note ? `<em>${note}</em>` : ""}</div>`;
  let h = strip + `<div style="display:flex;align-items:baseline;gap:10px;flex-wrap:wrap;margin-bottom:8px"><b style="font-size:17px;text-transform:capitalize">${esc(need.category || "")}</b>
      <span class="muted">${esc(need.query || "")}</span><span class="chip">budget ${fmt(f.budget)} ${cur}</span>
      ${(need.must_haves || []).map(m => `<span class="chip">${esc(m.key)} ${esc(m.op)} ${esc(Array.isArray(m.value) ? m.value.join("-") : m.value)}</span>`).join("")}
      <span class="pill ${f.check_report === "pass" ? "pass" : "fail"}" style="margin-left:auto">validator ${f.check_report === "pass" ? "PASS" : "FAIL"}</span></div>
    ${decisionBanner()}
    <div class="funnel">${step(fn.scanned, "models scanned", "scout")}<span class="ar">›</span>${step(fn.must_haves, "meet must-haves", "scout")}<span class="ar">›</span>${step(fn.priced, "priced in Israel", "deal hunter")}<span class="ar">›</span>${step(fn.eligible, "in budget + stock", "recommender")}<span class="ar">›</span>${step(fn.picks, "top picks", f.cache ? `cache ${f.cache.cache_hits}/${f.cache.cache_hits + f.cache.cache_misses}` : "")}</div>`;

  const flagsOf = p => (f.red_flags || []).filter(x => x.includes(p.model));
  const card = (p, i) => {
    const o = p.offer || {}, r = p.review || {}, top = i === 0;
    const media = p.image_url
      ? `<img src="${esc(p.image_url)}" alt="${esc(p.brand)} ${esc(p.model)}" loading="lazy" referrerpolicy="no-referrer" onerror="this.parentNode.classList.remove('photo');this.outerHTML=decodeURIComponent('${encodeURIComponent(illus(need.category, p.brand))}')">`
      : illus(need.category, p.brand);
    const d = top || floorOf(o) === null || floorOf(picks[0].offer || {}) === null ? null : floorOf(o) - floorOf(picks[0].offer);
    const vb = VERD[p.verdict] || ["#" + p.rank, ""];
    return `<div class="pcard ${top ? "top" : ""} ${vb[1]}"><div class="media ${p.image_url ? "photo" : ""}">${media}<span class="badge ${vb[1]}">${top ? vb[0] : "#" + p.rank + " · " + vb[0].toLowerCase()}</span>${ring(p.total_score)}
        <span class="imgsrc">${p.image_url ? "photo: " + esc(p.image_source || "retailer") : "illustration"}</span></div>
      <div class="body"><div class="brand">${esc(p.brand)}</div><h3 title="${esc(p.model)}">${esc(p.model)}</h3>
        <div class="price"><b>${fmt(floorOf(o))}</b><span>${cur}${num(o.landed_total) === null ? ' <em class="warnt" title="shipping not stated - the total may be higher">+ shipping?</em>' : ""}</span>${d !== null ? `<span class="delta ${d > 0 ? "up" : "down"}">${d > 0 ? "+" : ""}${fmt(d)} vs #1</span>` : ""}</div>
        <div>${stars(p.rating)}${r.reviews_count ? ` <span class="muted" style="font-size:12px">(${r.reviews_count})</span>` : ""}</div>
        ${p.why ? `<div class="why" title="${esc(p.why)}">${esc(p.why)}</div>` : ""}
        <div class="cta">${o.url ? `<a href="${esc(o.url)}" target="_blank" rel="noopener">View at ${esc(o.site)}</a>` : ""}</div>
      </div></div>`;
  };

  /* side-by-side comparison: one column per pick, best value per row highlighted */
  const compare = () => {
    const cols = picks.map(p => ({p, o: p.offer || {}, r: p.review || {}}));
    const best = (vals, hi) => { const n = vals.filter(v => typeof v === "number"); if (n.length < 2) return -1; const t = hi ? Math.max(...n) : Math.min(...n); return n.filter(v => v === t).length === n.length ? -1 : t; };
    const row = (label, vals, show, hi, cls) => { const t = hi === undefined ? -1 : best(vals, hi);
      return `<tr class="${cls || ""}"><th>${label}</th>${vals.map((v, i) => `<td class="${i === 0 ? "rec" : ""} ${typeof v === "number" && v === t ? "win" : ""}">${show(v, i)}</td>`).join("")}</tr>`; };
    const unk = v => v === undefined || v === null || v === "" || v === "unknown" || v === "not stated";
    const txt = v => unk(v) ? '<span class="unknown">unknown</span>' : esc(v);
    const specKeys = [...new Set(cols.flatMap(c => Object.keys(c.p.specs || {})))];
    let t = `<table class="cmpt"><thead><tr><th></th>${cols.map((c, i) => `<th class="${i === 0 ? "rec" : ""}">${i === 0 ? "★ " : "#" + c.p.rank + " "}${esc(c.p.brand)} ${esc(c.p.model)}</th>`).join("")}</tr></thead><tbody>`;
    t += `<tr class="grp"><th colspan="${cols.length + 1}">Decision</th></tr>`;
    t += row("Verdict", cols.map(c => c.p.verdict), v => VERD[v] ? `<span class="vtag ${VERD[v][1]}">${VERD[v][0].toLowerCase()}</span>` : txt(v));
    t += row("Fit to your use", cols.map(c => c.p.fit_to_use || []), v => v.length ? v.map(x => `<div>${x.ok === true ? '<span class="good">✓</span>' : x.ok === false ? '<span class="bad">✗</span>' : x.ok === "note" ? '<span class="muted" title="recommender note">•</span>' : '<span class="unknown">?</span>'} ${esc(x.check)}</div>`).join("") : '<span class="muted">no use-specific checks</span>');
    t += row("Total score /10", cols.map(c => num(c.p.total_score)), v => v === null ? txt() : `<b>${v}</b>`, true);
    ["price", "value", "rating", "brand"].forEach(k => t += row(`&nbsp;&nbsp;${k} score`, cols.map(c => num((c.p.scores || {})[k])), v => v === null ? txt() : `<span class="mini"><i style="width:${Math.max(0, Math.min(10, v)) * 10}%"></i></span>${v}`, true));
    t += row(`Price (${cur})`, cols.map(c => floorOf(c.o)), (v, i) => v === null ? txt() : fmt(v) + (num(cols[i].o.landed_total) === null ? ' <span class="warnt">+ shipping?</span>' : ""), false);
    t += row("Buyer rating", cols.map(c => num(c.p.rating)), (v, i) => v === null ? '<span class="unknown">no rating</span>' : `${v} ★ ${cols[i].r.reviews_count ? `<span class="muted">(${cols[i].r.reviews_count})</span>` : ""}`, true);
    t += row("Reliability", cols.map(c => c.p.reliability), txt);
    t += `<tr class="grp"><th colspan="${cols.length + 1}">Offer evidence</th></tr>`;
    t += row("Store", cols.map(c => c.o.site), (v, i) => `${txt(v)}${cols[i].o.seller ? `<div class="muted">${esc(cols[i].o.seller)}</div>` : ""}`);
    t += row("Stock / delivery", cols.map(c => c), c => `${c.o.in_stock ? "in stock" : '<span class="bad">out of stock</span>'} · ${unk(c.o.delivery_days) ? '<span class="unknown">? days</span>' : esc(c.o.delivery_days) + " days"}`);
    t += row("Importer / warranty", cols.map(c => c), c => `${c.o.importer === "parallel" ? '<span class="bad">parallel</span>' : txt(c.o.importer)} · ${txt(c.o.warranty)}`);
    t += row("Price evidence", cols.map(c => c.o.evidence), v => EV[v] ? `<span class="${EV[v][1]}">${EV[v][0]}</span>` : txt(v));
    t += row("Offers found by agent", cols.map(c => (c.p.all_offers || []).length || null), v => v === null ? txt() : v, true);
    if (specKeys.length) {
      t += `<tr class="grp"><th colspan="${cols.length + 1}">Specs</th></tr>`;
      specKeys.forEach(k => { const vals = cols.map(c => (c.p.specs || {})[k]); const n = vals.every(v => typeof v === "number");
        t += row(esc(k), vals, txt, n ? !/weight|noise|price/.test(k) : undefined); });
    }
    t += `<tr class="grp"><th colspan="${cols.length + 1}">Risk</th></tr>`;
    t += row("Red flags", cols.map(c => flagsOf(c.p).length), (v, i) => v ? `<details><summary><span class="warnt">${v} flag(s)</span></summary><ul>${flagsOf(cols[i].p).map(x => `<li>${esc(x.replace(/^#\d+ [^:]*: /, ""))}</li>`).join("")}</ul></details>` : '<span class="good">none</span>', false);
    return t + `</tbody></table>`;
  };

  /* is the agents' output self-consistent? deterministic checks the viewer can read at a glance */
  const sanity = () => {
    if (!picks.length) return "";
    const p0 = picks[0], sc = picks.map(p => num(p.total_score) ?? -1), prices = picks.map(p => floorOf(p.offer || {}));
    const checks = [];
    const ok = (good, text) => checks.push(`<li class="${good === true ? "ok" : good === false ? "no" : "meh"}">${good === true ? "✓" : good === false ? "✗" : "!"} ${text}</li>`);
    ok(f.check_report === "pass", `Validator ${f.check_report === "pass" ? "PASS" : "FAIL"} (prices copied from deal-hunter offers, must-haves, budget)`);
    const vOrder = {recommended: 0, acceptable: 1, not_recommended: 2};
    const sameV = picks.filter(p => p.verdict === p0.verdict).map(p => num(p.total_score) ?? -1);
    ok(sc[0] >= Math.max(...sameV), sc[0] >= Math.max(...sameV) ? "#1 has the highest score among picks with the same verdict" : "#1 is NOT the highest score in its verdict group - check the reason");
    if (p0.verdict) ok(p0.verdict === "recommended" ? true : p0.verdict === "acceptable" ? null : false, `#1 verdict: ${p0.verdict.replace("_", " ")}${(p0.verdict_reasons || []).length ? " - " + p0.verdict_reasons.join("; ") : ""}`);
    if (picks.some(p => num((p.offer || {}).landed_total) === null)) ok(null, "Shipping unknown for some picks - totals may be higher than shown");
    ok(prices.every(v => v === null || v <= f.budget), `All picks within budget (${fmt(f.budget)} ${cur})`);
    const rated = picks.filter(p => num(p.rating) !== null).length;
    ok(rated === picks.length ? true : rated ? null : null, rated === picks.length ? "All picks have a buyer rating" : `${picks.length - rated} of ${picks.length} picks have no buyer rating - rating score counts as 0`);
    const reason = ((f.recommendation || {}).reason || "");
    if (/among rated/.test(reason) && num(p0.rating) === null) ok(false, "Reason says 'among rated' but the recommended pick has no rating - wording does not match the data");
    const ev = new Set(picks.map(p => (p.offer || {}).evidence));
    if ([...ev].some(e => e !== "live")) ok(ev.has("estimate") ? false : null, `Price evidence: ${[...ev].map(e => EV[e] ? EV[e][0] : e).join(", ")} - verify at the store`);
    if (f.engine === "demo" || /demo/.test(f.engine || "")) ok(null, "Demo engine: scripted agent policies, not a model");
    return `<div class="sanity"><h4>Can you trust this result?</h4><ul>${checks.join("")}</ul>${reason ? `<p><b>Recommender:</b> ${esc(reason)}</p>` : ""}</div>`;
  };

  h += picks.length ? `<div class="shelf">${picks.map(card).join("")}</div><div class="cmpwrap"><div class="cmpscroll">${compare()}</div>${sanity()}</div>`
                    : `<div class="opt bad"><h3>No recommendation</h3><p class="muted">${esc((f.summary || [])[1] || "")}</p>${(f.alternatives || []).length ? `<p>Worth considering: ${(f.alternatives || []).map(a => esc(a.brand + " " + a.model + " at " + fmt(a.price) + " " + cur)).join(" · ")}</p>` : ""}</div>`;
  if (f.recommendation && (f.recommendation.trade_offs || []).length)
    h += `<div class="opt" style="margin-top:14px"><h3>Trade-offs vs the recommendation</h3><ul class="unk">${f.recommendation.trade_offs.map(t => `<li>${esc(t)}</li>`).join("")}</ul></div>`;
  if ((f.store_extras || []).length) h += `<div class="opt" style="margin-top:14px"><h3>🏬 Also at the store - not in our catalog, specs not checked</h3><div class="manual">${f.store_extras.map(x => `<a href="${esc(x.url)}" target="_blank" rel="noopener"><b>${esc(x.store)} · ${Number(x.price).toLocaleString()} ILS</b><span>${esc(x.name)}${x.summary ? " - " + esc(x.summary) : ""}</span></a>`).join("")}</div><div class="muted" style="font-size:12px;margin-top:6px">Shown, never recommended: these products are not in ShopIQ's catalog, so code cannot check them against your must-haves.</div></div>`;
  if ((f.manual_links || []).length) h += `<div class="opt" style="margin-top:14px"><h3>↗ Check yourself - sites the agents do not search</h3><div class="manual">${f.manual_links.map(l => { const [name, ...rest] = l.label.split(" - "); return `<a href="${esc(l.url)}" target="_blank" rel="noopener"><b>${esc(name)}</b><span>${esc(rest.join(" - "))}</span></a>`; }).join("")}</div></div>`;
  h += `<div class="below"><div>`;
  if ((f.red_flags || []).length) h += `<div class="opt redflags"><h3>⚠ Red flags · ${f.red_flags.length}</h3><ul class="unk">${f.red_flags.map(x => `<li>${esc(x)}</li>`).join("")}</ul></div>`;
  h += `<div class="opt"><h3>Summary</h3><ol class="sum">${(f.summary || []).map(l => `<li>${esc(l)}</li>`).join("")}</ol></div></div><div>`;
  if ((f.warnings || []).length) h += `<div class="opt"><h3>Validator warnings</h3><ul class="unk">${f.warnings.map(w => `<li>${esc(w)}</li>`).join("")}</ul></div>`;
  h += `<div class="opt"><h3>Unknowns & flags · ${(f.unknowns || []).length}</h3><ul class="unk">${(f.unknowns || []).map(u => `<li>${esc(u)}</li>`).join("") || "<li>none</li>"}</ul></div>`;
  h += `</div></div>`;
  box.innerHTML = h;
}

/* ---------------- storefront page / window */
function renderCompact(f, box) {
  const p = (f.picks || [])[0];
  box.innerHTML = f.status === "needs_input" || f.status === "needs_decision"
    ? `<div class="opt" style="border-color:var(--warn)"><h3>${f.status === "needs_decision" ? "✋ Your decision before spending" : "❓ Needs input"}</h3><p>${esc(f.question)}</p>${f.status === "needs_decision" ? `<button class="btn primary" onclick="App.show('store')">Open options</button>` : ""}</div>`
    : `<div class="opt" style="display:flex;gap:14px;align-items:center;flex-wrap:wrap"><div style="flex:1;min-width:240px">
        <div class="muted" style="font-size:11px;text-transform:uppercase;letter-spacing:.1em">${esc((f.decision || {}).label || (p ? "Recommended" : "No recommendation"))}</div>
        <h3 style="margin:4px 0">${p ? esc(p.brand + " " + p.model) + " · " + fmt((p.offer || {}).landed_total ?? (p.offer || {}).price) + " ILS at " + esc((p.offer || {}).site) : esc((f.summary || [])[1] || "")}</h3>
        <div class="muted" style="font-size:12.5px">${(f.picks || []).length} pick(s) · validator ${f.check_report === "pass" ? "PASS" : "FAIL"} · ${(f.red_flags || []).length} red flag(s)</div></div>
        <button class="btn primary" onclick="App.show('store')">Open storefront</button>
        <button class="btn" onclick="App.openStoreWindow()">New window ↗</button></div>`;
}
App.openStoreWindow = id => {
  const run = id || App.storeRun || $("storeSel").value;
  if (run) window.open(`/?view=store&run=${encodeURIComponent(run)}&solo=1`, "shopiq-store-" + run, "width=1440,height=920");
};
async function openStore(id) {
  await refreshRunsList();
  const run = id || App.storeRun || $("storeSel").value;
  if (!run) return;
  $("storeSel").value = run;
  App.storeRun = run;
  const s = (App.current && App.current.id === run && App.current.final) ? App.current : await App.fetchRun(run);
  if (s.final) renderPlan(s.final, $("storeBox"), {...(s.request || {}), id: s.id});
  else {   // never leave an older result on screen for a run that is still going
    $("storeBox").innerHTML = `<div class="empty pulse">Run ${esc(run)} is still running - this page updates when it finishes.</div>`;
    setTimeout(() => { if (App.storeRun === run) openStore(run); }, 1500);
  }
}
$("storeSel").onchange = () => openStore($("storeSel").value);
$("storeWin").onclick = () => App.openStoreWindow();

/* ---------------- runs */
App.fetchRun = async id => (await fetch(`/api/runs/${id}`)).json();
async function refreshRunsList() {
  App.state.runs = await (await fetch("/api/runs")).json();
  const opts = App.state.runs.map(r => `<option value="${r.id}">${r.id} · ${esc(r.preset || "custom")} · ${r.architecture === "solo" ? "single" : "orchestrator"} · ${esc(r.engine)} · ${esc(r.status)}</option>`).join("");
  ["replaySel", "inspSel", "storeSel"].forEach(id => { const s = $(id), v = s.value; s.innerHTML = opts || '<option value="">no runs yet</option>'; if (v) s.value = v; });
  if (App.current && App.current.id) { $("replaySel").value = App.current.id; $("inspSel").value = App.current.id; }
}
App.refreshRunsList = refreshRunsList;

async function loadRuns() {
  await refreshRunsList();
  const dbs = await (await fetch("/api/db")).json();
  $("dbStats").textContent = `SQLite: ${dbs.models} models (${dbs.models_from_web} learned from web), ${dbs.offers_live} live offers (${dbs.offers_from_web} from web), ${dbs.reviews} review summaries. Cache: ${dbs.stats.cache_hits || 0} hits / ${dbs.stats.cache_misses || 0} misses so far.`;
  const rows = App.state.runs;
  if (!rows.length) { $("runsBox").innerHTML = '<div class="empty">No runs yet.</div>'; return; }
  $("runsBox").innerHTML = `<table class="t"><thead><tr><th>Run</th><th>Case</th><th>Architecture</th><th>Engine</th><th>Status</th><th>Time</th><th>Agents / tools</th><th>Re-deleg.</th><th>Recommended</th><th>Price / budget</th><th>check_shop</th><th>Red flags</th><th>Cache hit/miss</th><th>Cost (no-cache)</th></tr></thead><tbody>${
    rows.map(r => `<tr class="click" data-id="${r.id}"><td class="mono" style="font-size:11px">${r.id}</td><td>${esc(r.preset || "custom")}</td><td>${r.architecture === "solo" ? "single agent" : "orchestrator"}</td><td>${esc(r.engine)}</td>
      <td><span class="pill ${r.status}">${esc(r.status)}</span></td><td>${r.elapsed_s}s</td><td>${r.subagent_calls ?? "-"} / ${r.tool_calls ?? "-"}</td><td>${r.rounds ?? "-"}</td>
      <td>${esc(r.top)}</td><td>${fmt(r.top_price)} / ${fmt(r.budget)}</td><td style="max-width:220px">${esc(r.check)}</td><td>${r.red_flags}</td>
      <td>${r.cache ? r.cache.cache_hits + " / " + r.cache.cache_misses : "-"}</td><td>${r.cost_usd != null ? "$" + r.cost_usd + (r.cost_without_cache_usd != null ? ` <span class="muted">($${r.cost_without_cache_usd})</span>` : "") : "N/A"}</td></tr>`).join("")
  }</tbody></table><p class="muted" style="font-size:12px;margin:12px 0 0">Click a row to open it in the Run Inspector. Cost in brackets = what the same tokens would cost without prompt caching.</p>`;
  $("runsBox").querySelectorAll("tr.click").forEach(tr => tr.onclick = () => { $("inspSel").value = tr.dataset.id; App.show("inspect"); });
}

init().then(() => {
  const q = new URLSearchParams(location.search);
  if (q.get("solo")) document.body.classList.add("solo");
  if (q.get("view") === "store" && q.get("run")) { App.storeRun = q.get("run"); App.show("store"); }
});
