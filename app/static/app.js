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
    case "budget.split": return "Budget split " + Object.entries(e.split).map(([x, v]) => `${x.split("-")[0]} ${fmt(v)}`).join(" · ");
    case "delegate": return `Delegated to <b>${esc(e.agent)}</b> (${esc(e.stage)}${e.round ? ", round " + e.round : ""})`;
    case "tool.call": return `${e.ok ? "✓" : "✗"} <b>${esc(e.tool)}</b> ${esc(Object.values(a).join(", "))} → ${esc(e.detail)}`;
    case "model.turn": return `model turn ${e.turn ?? ""}: ${e.tool_uses && e.tool_uses.length ? "calls " + esc(e.tool_uses.join(", ")) : "answers (" + esc(e.stop_reason) + ")"}`;
    case "loop.suspect": return `⚠ loop suspected: ${esc(e.tool)} ${esc(e.detail)}`;
    case "loop.max_turns": return `⚠ ${esc(e.detail)}`;
    case "tool.limit": return `⚠ ${esc(e.detail)}`;
    case "fx.loaded": return "Exchange rates: " + esc(e.detail);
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
  const n = p.need;
  const known = ["laptop", "dishwasher", "air fryer"].includes(n.category);
  $("category").value = known ? n.category : "other"; $("category_other").value = known ? "" : n.category;
  $("query").value = n.query || ""; $("must_haves").value = n.must_haves_text || ""; $("brands").value = n.brands || "";
  $("priority").value = n.priority || "balanced"; $("budget").value = p.budget || ""; $("currency").value = "ILS";
  const d = p.faults.down || [];
  ["zap", "retailers", "reviews", "web", "cache"].forEach(k => $("f_" + k).checked = d.includes(k));
  $("f_wrong_budget").checked = !!p.faults.wrong_budget;
  App.state.presetSig = JSON.stringify(formFields());
  formChanged();
}

const MH_HINT = {laptop: "keys: ram_gb, storage_gb, screen_in, weight_kg, battery_h", dishwasher: "keys: width_cm, place_settings, noise_db, energy_class",
                 "air fryer": "no catalog yet - a live engine discovers models on the web"};
function formFields() {
  const cat = $("category").value === "other" ? $("category_other").value.trim() : $("category").value;
  return {
    need: {category: cat, query: $("query").value.trim(), must_haves_text: $("must_haves").value.trim(), brands: $("brands").value.trim(),
           priority: $("priority").value, notes: ""},
    budget: parseFloat($("budget").value) || 0, currency: $("currency").value.trim() || "ILS",
    faults: {down: ["zap", "retailers", "reviews", "web", "cache"].filter(k => $("f_" + k).checked), wrong_budget: $("f_wrong_budget").checked},
  };
}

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
$("runBtn").onclick = async () => {
  const f = formFields();
  const body = {preset: JSON.stringify(f) === App.state.presetSig ? App.state.preset : "custom",
                architecture: App.state.arch, engine: App.state.engine, ...f};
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
function renderPlan(f, box) {
  const cur = (f.need || {}).currency || "ILS";
  if (f.status === "needs_input") {
    box.innerHTML = `<div class="opt" style="border-color:var(--warn)"><h3>❓ The orchestrator needs more information</h3><p>${esc(f.question)}</p><p class="muted">No agent was called and no tool was used.</p></div>`;
    return;
  }
  const picks = f.picks || [], B = f.budget || 1;
  const bar = (k, v) => `<div class="sbar"><span>${k}</span><i><b style="width:${Math.max(0, Math.min(10, v || 0)) * 10}%"></b></i><em>${v ?? "-"}</em></div>`;
  const pickCard = (p, top) => {
    const o = p.offer || {}, r = p.review || {};
    const rated = typeof p.rating === "number";
    const specs = Object.entries(p.specs || {}).map(([k, v]) => `<span class="tag">${esc(k)} ${esc(v)}</span>`).join("");
    const offers = (p.all_offers || []).map(x => `<tr${x.site === o.site && x.landed_total === o.landed_total ? ' class="hl"' : ""}><td>${esc(x.site)}</td><td>${esc(x.seller || "")}</td><td>${fmt(x.price)}</td><td>${fmt(x.shipping)}</td><td><b>${fmt(x.landed_total)}</b></td><td>${x.in_stock ? "✓" : '<span style="color:var(--bad)">out</span>'}</td><td>${esc(x.importer || "")}</td><td class="muted">${esc(x.evidence || "")}</td></tr>`).join("");
    return `<div class="opt pick ${top ? "top" : ""}">${top ? '<span class="reco">RECOMMENDED</span>' : `<span class="rank">#${p.rank}</span>`}
      <h3>${esc(p.brand)} ${esc(p.model)} · ${fmt(o.landed_total)} ${cur}</h3>
      <div class="muted" style="font-size:12.5px">at <b style="color:var(--ink)">${esc(o.site)}</b> ${esc(o.seller || "")} · ${o.in_stock ? "in stock" : "NOT in stock"} · delivery ${esc(o.delivery_days ?? "?")} days · ${esc(o.warranty || "")}</div>
      <div style="margin-top:6px"><span class="tag ${rated ? "" : "flag"}">${rated ? "★ " + p.rating + (r.reviews_count ? " (" + r.reviews_count + ")" : "") : "⚠ NO RATING"}</span><span class="tag ${p.reliability === "poor" ? "flag" : p.reliability === "good" ? "" : "unk"}">reliability ${esc(p.reliability)}</span>${o.importer === "parallel" ? '<span class="tag unk">parallel import</span>' : ""}${o.evidence === "web" ? '<span class="tag unk">Tier 2: web</span>' : ""}${o.evidence === "cache" ? '<span class="tag unk">from cache</span>' : ""}</div>
      <div class="scores">${bar("price", p.scores?.price)}${bar("value", p.scores?.value)}${bar("rating", p.scores?.rating)}${bar("brand", p.scores?.brand)}<div class="tot">score <b>${p.total_score ?? "-"}</b></div></div>
      ${p.why ? `<div class="why">${top ? "Why: " : ""}${esc(p.why)}</div>` : ""}
      <details style="margin-top:8px"><summary class="muted" style="cursor:pointer;font-size:12px">Specs and all ${(p.all_offers || []).length} offer(s)</summary>
        <div style="margin:6px 0">${specs}</div>
        <table class="mini"><tr><th>Site</th><th>Seller</th><th>Price</th><th>Ship</th><th>Landed</th><th>Stock</th><th>Importer</th><th>Evidence</th></tr>${offers}</table></details></div>`;
  };
  let h = `<div class="bud"><div style="display:flex;align-items:baseline;gap:10px;flex-wrap:wrap"><b style="font-size:16px">${esc((f.need || {}).category || "")}</b>
      <span class="muted">${esc((f.need || {}).query || "")}</span><span class="pill ${f.check_report === "pass" ? "pass" : "fail"}" style="margin-left:auto">validator: ${f.check_report === "pass" ? "PASS" : "FAIL"}</span></div>
      <div class="legend" style="margin-top:6px"><span>budget ${fmt(B)} ${cur}</span><span>${f.candidates ?? 0} candidate(s), ${f.models_priced ?? 0} priced</span>
      <span>must-haves: ${esc(((f.need || {}).must_haves || []).map(m => m.key + " " + m.op + " " + (Array.isArray(m.value) ? m.value.join("-") : m.value)).join(", ") || "none")}</span>
      ${f.cache ? `<span>⛁ price cache: ${f.cache.cache_hits} hit / ${f.cache.cache_misses} miss</span>` : ""}</div></div>`;
  h += `<div class="plan"><div>`;
  h += picks.length ? picks.map((p, i) => pickCard(p, i === 0)).join("") : `<div class="opt bad"><h3>No recommendation</h3><p class="muted">${esc((f.summary || [])[1] || "")}</p></div>`;
  if (f.recommendation && (f.recommendation.trade_offs || []).length) h += `<div class="opt"><h3>Trade-offs vs the recommendation</h3><ul class="unk">${f.recommendation.trade_offs.map(t => `<li>${esc(t)}</li>`).join("")}</ul></div>`;
  h += `</div><div>`;
  if ((f.red_flags || []).length) h += `<div class="opt redflags"><h3>⚠ Red flags · ${f.red_flags.length}</h3><ul class="unk">${f.red_flags.map(x => `<li>${esc(x)}</li>`).join("")}</ul></div>`;
  h += `<div class="opt"><h3>Summary</h3><ol class="sum">${(f.summary || []).map(l => `<li>${esc(l)}</li>`).join("")}</ol></div>`;
  if ((f.manual_links || []).length) h += `<div class="opt"><h3>↗ Check yourself (not searched by agents)</h3>${f.manual_links.map(l => `<div style="font-size:12.6px;margin:5px 0"><a href="${esc(l.url)}" target="_blank" rel="noopener" style="color:#93c5fd">${esc(l.label.split(" - ")[0])}</a> <span class="muted">- ${esc(l.label.split(" - ").slice(1).join(" - "))}</span></div>`).join("")}</div>`;
  if ((f.warnings || []).length) h += `<div class="opt"><h3>Validator warnings</h3><ul class="unk">${f.warnings.map(w => `<li>${esc(w)}</li>`).join("")}</ul></div>`;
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

init();
