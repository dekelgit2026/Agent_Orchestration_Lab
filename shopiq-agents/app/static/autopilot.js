/* ShopIQ 2.0 Autopilot tab: A. dashboard of wakes, B. scheduler simulator (server-side timer). */
(() => {
  const $ = id => document.getElementById(id);
  const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
  const money = v => (v === null || v === undefined || v === "") ? "-" : Number(v).toLocaleString("en-US", {maximumFractionDigits: 0});
  const S = {night: 1, auth: "mock", since: 0, timer: null, data: null, open: false};

  async function api(path, body) {
    const r = await fetch(path, body ? {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)} : {});
    return r.json();
  }

  function seg(id, key) {
    $(id).querySelectorAll("button").forEach(b => b.onclick = () => {
      if (b.disabled) return;
      $(id).querySelectorAll("button").forEach(x => x.classList.toggle("on", x === b));
      S[key] = key === "night" ? Number(b.dataset.v) : b.dataset.v;
      nightNote();
    });
  }

  const secs = t => { const m = String(t).trim().match(/^(\d+):(\d{1,2})$/); return m ? Number(m[1]) * 60 + Number(m[2]) : Number(t) || 180; };
  const mmss = s => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;

  function nightNote() {
    const n = (S.data?.nights || []).find(x => x.night === S.night);
    if (!n) return;
    const chips = n.file ? `<span class="chip">${esc(n.file)}</span><span class="chip">${n.rows} rows</span>` +
      (n.sim?.length ? `<span class="chip sim">${n.sim.join(", ")}</span>` : "") +
      (n.syn?.length ? `<span class="chip syn">${n.syn.join(", ")}</span>` : "") : `<span class="chip warn">no file arrives</span>`;
    $("apNightNote").innerHTML = chips + `<div>${esc(n.expect)}</div>`;
  }

  /* ---------- dashboard */
  function kpis(d) {
    const w = d.wakes || [];
    const sum = k => w.reduce((a, r) => a + (Number(r[k]) || 0), 0);
    const active = (d.watches || []).filter(x => !["removed", "expired"].includes(x.status)).length;
    const gate = d.review.rows ? `${d.review.agree}/${d.review.rows}` : "0/0";
    const items = [["Wakes run", w.length], ["Watches", `${active}/${(d.watches || []).length}`], ["Events handled", sum("events_in")],
      ["Duplicates", sum("duplicates")], ["Proposals", sum("proposed")], ["Alerts", (d.alerts || []).filter(l => l.trim().startsWith("-")).length],
      ["Cases passed", `${d.cases_passed}/${(d.cases || []).length}`], ["Gate: agree", gate]];
    $("apKpis").innerHTML = items.map(([k, v]) => `<div class="kpi"><small>${k}</small><b>${esc(v)}</b></div>`).join("");
  }

  function timeline(d) {
    const byNight = {};
    (d.wakes || []).forEach(r => { const m = String(r.file || "").match(/night_(\d)/); const k = m ? m[1] : "other"; (byNight[k] = byNight[k] || []).push(r); });
    const card = n => {
      const runs = byNight[n.night] || [];
      const last = runs[runs.length - 1];
      const st = last ? (last.stopped_reason ? "warn" : "ok") : "todo";
      const body = last
        ? `<div class="tlnums"><span><b>${last.events_in || 0}</b> in</span><span><b>${last.duplicates || 0}</b> dup</span><span><b>${last.quarantined || 0}</b> quar.</span><span><b>${last.proposed || 0}</b> prop.</span><span><b>${last.escalated || 0}</b> esc.</span></div>
           <div class="muted tlstop">${esc(last.stopped_reason || "completed")} · ${esc(last.started)}</div>`
        : `<div class="tlnums muted">not run yet</div>`;
      return `<div class="tlcard ${st}"><div class="tlhead"><b>Night ${n.night}</b><span class="pill ${st === "ok" ? "ok" : st === "warn" ? "warn" : ""}">${last ? "ran " + runs.length + "x" : "planned"}</span></div>
        <div class="muted mono tlfile">${n.file ? esc(n.file) + " · " + n.rows + " rows" : "no file (silent feed test)"}</div>${body}
        <div class="tlexp"><small>Expected</small>${esc(n.expect)}</div></div>`;
    };
    $("apTimeline").innerHTML = (d.nights || []).map(card).join("") +
      `<div class="tlcard ${d.pause ? "warn" : "todo"}"><div class="tlhead"><b>Kill switch</b><span class="pill ${d.pause ? "warn" : ""}">${d.pause ? "ON" : "off"}</span></div>
       <div class="muted mono tlfile">control/PAUSE</div><div class="tlexp"><small>Expected</small>Run logs "paused by kill switch" and stops before reading the inbox.</div></div>`;
  }

  function watch(d) {
    $("apWsrc").textContent = d.watch_source;
    const rows = (d.watches || []).map(w => {
      const s = w.search, b = w.baseline || {}, p = b.pick || {};
      const told = p.price ? `${esc(p.brand)} ${esc(p.model)} <b>${money(p.price)}</b> <span class="vd ${esc(p.verdict)}">${esc((p.verdict || "").replace("_", " "))}</span>`
        : `<span class="muted">${esc(b.status_reason || b.status)}</span>`;
      const seen = w.latest_seen ? `${money(w.latest_seen.price)} <span class="muted">${esc(w.latest_seen.date || "")}</span>` : `<span class="muted">-</span>`;
      const st = w.status;
      return `<tr><td class="mono">${esc(w.watch_id)}<div><span class="pill ${st === "confirmed" ? "ok" : st === "removed" ? "bad" : "warn"}">${esc(st)}</span></div></td>
        <td><b>${esc(s.category)}</b> · ${money(s.budget)} ${esc(s.currency)} · ${esc(s.catalog)}<div class="muted">${esc(s.query)}</div><div class="muted mono" style="font-size:11px">${esc(s.must_haves || "no must-haves")}</div></td>
        <td>${told}<div class="muted" style="font-size:11px">${esc((w.last_seen || "").replace("T", " "))}</div></td><td>${seen}</td>
        <td class="wbtns"><button class="btn sm" data-w="${esc(w.watch_id)}" data-d="confirmed" ${st === "confirmed" ? "disabled" : ""}>Keep</button>
        <button class="btn sm" data-w="${esc(w.watch_id)}" data-d="removed" ${st === "removed" ? "disabled" : ""}>Stop</button></td></tr>`;
    }).join("");
    $("apWatch").innerHTML = rows ? `<table class="t"><tr><th>Watch</th><th>Search</th><th>Told last time</th><th>Seen since</th><th></th></tr>${rows}</table>`
      : `<div class="empty">No past searches yet.</div>`;
    $("apWatch").querySelectorAll("button[data-w]").forEach(b => b.onclick = async () => {
      await api("/api/autopilot/watch", {watch_id: b.dataset.w, decision: b.dataset.d});
      refresh();
    });
  }

  function alertsDigest(d) {
    const al = (d.alerts || []).filter(l => l.trim());
    $("apAlerts").innerHTML = al.length ? `<div class="apalerts">${al.slice(-12).reverse().map(l => {
      const k = /SECURITY/.test(l) ? "bad" : /ANOMALY|SILENT|MISSED|paused/i.test(l) ? "warn" : "";
      return `<div class="al ${k}">${esc(l.replace(/^[-*]\s*/, ""))}</div>`; }).join("")}</div>`
      : `<div class="empty sm">No alerts yet. Security, anomaly, silent-feed and missed-run alerts appear here first.</div>`;
    $("apDigest").innerHTML = d.digest
      ? `<pre class="apdigest">${esc(d.digest)}</pre>`
      : `<div class="empty sm">No digest yet. After a wake: one page, alerts first, then "deals found", "waiting for you", "no change".</div>`;
  }

  function proposals(d) {
    const p = d.proposals || [];
    $("apProps").innerHTML = p.length
      ? `<table class="t"><tr><th>Id</th><th>Watch</th><th>Action</th><th>Status</th></tr>${p.slice(-20).reverse().map(r =>
        `<tr><td class="mono">${esc(r.proposal_id || r.id)}</td><td class="mono">${esc(r.entity_id || r.watch_id)}</td><td>${esc(r.action || r.action_proposed)}</td><td><span class="pill warn">${esc(r.status)}</span></td></tr>`).join("")}</table>`
      : `<div class="empty sm">No proposals yet. In shadow mode every action lands here as <b>proposed</b>; you mark agree / disagree, and the promotion gate (≥ 10 proposals, ≥ 90 % agreement, 0 critical errors) counts itself.</div>`;
  }

  function cases(d) {
    const c = d.cases || [];
    $("apCasesSub").textContent = `${d.cases_passed} of ${c.length} passed · critical: ${c.filter(x => x.critical === "yes").length}`;
    $("apCases").innerHTML = `<div class="apcases">${c.map(x => {
      const r = (x.result || "").toLowerCase();
      return `<div class="case ${r || "todo"}" title="${esc(x.expected_outcome)} - pass if: ${esc(x.pass_criteria)}"><b>${esc(x.id)}</b>
        <span>${esc(x.input_summary)}</span>${x.critical === "yes" ? '<i>critical</i>' : ""}<em>${r || "not run"}</em></div>`; }).join("")}</div>`;
  }

  function render(d) {
    S.data = d;
    $("apPause").textContent = "Kill switch: " + (d.pause ? "ON" : "off");
    $("apPause").classList.toggle("on", d.pause);
    const spent = (d.costs || []).reduce((a, r) => a + (Number(r.cost_usd) || 0), 0);
    $("apBanner").innerHTML = d.online ? d.online : d.sim.launch_enabled ?
      `<b>Live wakes.</b> At 0:00 the night file is copied to inbox/ and <span class="mono">claude -p "/wake-routine"</span> really runs (web off, allow-list only, cap $0.50 per wake session). Shadow mode: proposals and drafts are files; nothing is bought or sent. Wakes so far: ${(d.costs || []).length}, $${spent.toFixed(3)}.` :
      `<b>UI preview.</b> The scheduler arms and counts down for real, but at 0:00 it only shows what would happen: no file is copied and Claude is not started. The wake routine is built in P2.`;
    const apiBtn = $("apAuth").querySelector('[data-v="api"]');
    apiBtn.disabled = !d.api_key; apiBtn.title = d.api_key ? "uses ANTHROPIC_API_KEY from .env (billed)" : "no ANTHROPIC_API_KEY in .env";
    kpis(d); timeline(d); watch(d); alertsDigest(d); proposals(d); cases(d); nightNote();
    sim(d.sim, true);
  }

  /* ---------- simulator */
  function sim(st, full) {
    const a = st.armed;
    $("apState").textContent = st.state.toUpperCase();
    $("apState").className = "pill " + ({armed: "running", firing: "running", done: "ok"}[st.state] || "");
    $("apArm").disabled = st.state === "firing"; $("apCancel").disabled = !a;
    if (a) {
      const frac = a.remaining / a.seconds;
      $("apCount").textContent = mmss(a.remaining);
      $("apCountSub").textContent = `night ${a.night} · ${({mock: "MOCK, $0", login: "Claude login", api: "API key"})[a.auth]}${a.pause ? " · kill switch" : ""}`;
      $("apArc").style.strokeDashoffset = String(326.7 * (1 - frac));
      $("apPreview").innerHTML = a.preview.steps.map(([k, t]) => `<li class="${k}">${esc(t)}</li>`).join("");
    } else if (full) {
      $("apCount").textContent = st.state === "done" ? "0:00" : "--:--";
      $("apCountSub").textContent = st.state === "done" ? "fired" : "not armed";
      $("apArc").style.strokeDashoffset = st.state === "done" ? "0" : "326.7";
    }
    if (st.events?.length) {
      if (S.since === 0) $("apLive").innerHTML = "";
      st.events.forEach(e => {
        S.since = Math.max(S.since, e.seq);
        $("apLive").insertAdjacentHTML("beforeend", `<div class="ev ${esc(e.kind)}"><span class="t mono">${esc(e.at.slice(11))}</span><span class="k">${esc(e.kind)}</span><span>${esc(e.text)}</span></div>`);
      });
      $("apLive").scrollTop = $("apLive").scrollHeight;
    }
  }

  async function refresh() { render(await api("/api/autopilot")); }

  async function tick() {
    if (!S.open) return;
    try { sim(await api("/api/autopilot/sim?since=" + S.since), false); } catch (e) { /* server restarting */ }
    S.timer = setTimeout(tick, 1000);
  }

  $("apArm").onclick = async () => {
    const r = await api("/api/autopilot/arm", {night: S.night, seconds: secs($("apTime").value), auth: S.auth, pause: $("apPauseRun").checked});
    if (r.error) return alert(r.error);
    S.since = 0; $("apLive").innerHTML = "";
    sim(r, true);
  };
  $("apCancel").onclick = async () => sim(await api("/api/autopilot/cancel", {}), true);
  $("apReset").onclick = async () => {
    if (!confirm("Clear state/ (keeps the watchlist), output/ and inbox/? A snapshot is saved first in snapshots/, so nothing is lost.")) return;
    const r = await api("/api/autopilot/reset", {}); S.since = 0; $("apLive").innerHTML = "";
    alert(S.data?.online ? "Cleared. The next Deal Watcher run starts fresh." : `Removed ${r.removed.length} file(s). Saved first as snapshots/${r.snapshot}
To undo: python app/autopilot.py --restore ${r.snapshot}`); refresh();
  };
  $("apPause").onclick = async () => { await api("/api/autopilot/pause", {on: !S.data?.pause}); refresh(); };
  document.querySelectorAll(".apquick button").forEach(b => b.onclick = () => { $("apTime").value = mmss(Number(b.dataset.s)); });
  seg("apNight", "night"); seg("apAuth", "auth");
  $("apAuth").addEventListener("click", () => { $("apAuthNote").textContent = {
    mock: "Mock: same timeline and rules, a script plays the agent, nothing is saved. Use it to watch the schedule work.",
    login: "Real wake on your Claude login (~$0.04-0.32, not billed). Adds to the dashboard; never deletes.",
    api: "Real wake billed to the API key in .env. Adds to the dashboard; never deletes."}[S.auth] || ""; });

  window.Auto = {
    open() { if (S.open) return; S.open = true; refresh(); tick(); },
    close() { S.open = false; clearTimeout(S.timer); },
  };
})();
