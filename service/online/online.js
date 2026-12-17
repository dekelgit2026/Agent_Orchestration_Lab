/* Only on the live address: sign out, "run now", and clear labels for what needs your own computer. */
(() => {
  const side = document.querySelector("nav.side");
  const out = document.createElement("form");
  out.method = "post"; out.action = "/logout";
  out.innerHTML = '<button class="btn sm signout">Sign out</button>';
  side.insertBefore(out, side.querySelector(".foot"));

  const off = (sel, label, why) => { const b = document.querySelector(sel); if (b) { b.disabled = true; b.textContent = label; b.title = why; } };
  off('#engSeg [data-v="claude-code"]', "Claude Code (PC only)", "Only on your computer: it uses your Claude login.");
  const spent = document.createElement("div");
  spent.className = "engnote"; spent.id = "spentToday";
  document.getElementById("engNote").after(spent);
  off('#apAuth [data-v="login"]', "Claude login (PC only)", "Only on your computer.");
  off('#apAuth [data-v="api"]', "API key (off)", "The scheduler online plays a free mock night.");

  const now = document.createElement("button");
  now.className = "btn primary sm"; now.textContent = "Run the Deal Watcher now";
  now.title = "The same run n8n starts every night. Uses the app's run limits.";
  document.getElementById("apReset").before(now);
  now.onclick = async () => {
    now.disabled = true; now.textContent = "Checking prices...";
    try {
      const r = await fetch("/api/autopilot/wake", {method: "POST", headers: {"Content-Type": "application/json"}, body: "{}"});
      const j = await r.json();
      if (r.status === 401) return location.assign("/login");
      alert(r.ok ? j.summary : "Not run: " + j.error);
      window.Auto.close(); window.Auto.open();
    } catch (e) { alert("The app did not answer. It may be waking up: try again in a minute."); }
    finally { now.disabled = false; now.textContent = "Run the Deal Watcher now"; }
  };

  // Online, searches use the real catalog: real models, and the leading ones get today's price from Zap (code, $0).
  const pick = window.pickPreset;
  window.pickPreset = i => {
    pick(i);
    if (!App.state.real) return;
    setCatalog("real");
    App.state.presetSig = JSON.stringify(formFields());
    formChanged();
  };
  const note = window.setCatalog;
  window.setCatalog = v => {
    note(v);
    if (v === "real" && App.state.real) document.getElementById("catNote").textContent +=
      " Online: the leading candidates get today's price from their Zap page (code, no model, $0).";
  };

  const real = window.fetch;        // signed out in the meantime -> back to the sign-in page
  window.fetch = async (...a) => { 
    const r = await real(...a);
    if (r.status === 401) location.assign("/login");
    const s = r.headers.get("X-Spent-Today");
    if (s) spent.textContent = "Claude spend today: $" + s.replace(" of ", " of $");
    return r;
  };
})();
