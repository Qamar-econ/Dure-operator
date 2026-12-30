// Dure operator console. Every piece of text from SMS or the database is set with textContent
// (never as HTML), so a message can never run as code in this page. Charts are SVG built node by node.
"use strict";

let CSRF = "";
let ST = null;               // /api/state: mode, clock, speed, tasks, phones, weather
let ROUTE = ["overview"];
let timer = null;

// ------------------------------------------------------------------ helpers
function el(tag, attrs, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") e.className = v;
    else if (k === "style") e.style.cssText = v;            // CSSOM, allowed by the strict CSP
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else e.setAttribute(k, v === true ? "" : String(v));
  }
  for (const k of kids.flat(3)) {
    if (k === null || k === undefined || k === false) continue;
    e.append(k instanceof Node ? k : document.createTextNode(String(k)));
  }
  return e;
}
const NS = "http://www.w3.org/2000/svg";
function svg(tag, attrs, ...kids) {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") e.setAttribute("class", v);
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else e.setAttribute(k, String(v));
  }
  for (const k of kids.flat(3)) {
    if (k === null || k === undefined || k === false) continue;
    e.append(k instanceof Node ? k : document.createTextNode(String(k)));
  }
  return e;
}
const $ = (id) => document.getElementById(id);
const CUR = () => (ST && ST.currency) || "$";
const money = (v) => v === null || v === undefined ? "-" : Math.abs(v) < 0.005 ? CUR() + "0.00" :
  (v < 0 ? "−" : "") + CUR() + Math.abs(Number(v)).toLocaleString("en", { minimumFractionDigits: Math.abs(v) >= 1000 ? 0 : 2, maximumFractionDigits: Math.abs(v) >= 1000 ? 0 : 2 });
const kg = (v) => v === null || v === undefined ? "-" : Math.round(v).toLocaleString("en") + " kg";
const n0 = (v) => v === null || v === undefined ? "-" : Math.round(v).toLocaleString("en");
const pct = (v) => v === null || v === undefined ? "-" : Math.round(v * 100) + "%";
const WORD = { carried: "moved to next pool", in_auction: "in auction", cash_reported: "cash given" };
const words = (s) => WORD[s] || String(s || "").replace(/_/g, " ");
const cap = (s) => { s = words(s); return s.charAt(0).toUpperCase() + s.slice(1); };
const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
function dt(s) { return s ? new Date(s.replace(" ", "T")) : null; }
function hm(s) { const d = dt(s); return d ? d.toTimeString().slice(0, 5) : ""; }
function dayhm(s) { const d = dt(s); return d ? `${DAYS[(d.getDay() + 6) % 7]} ${d.toTimeString().slice(0, 5)}` : ""; }
function longDate(s) { const d = dt(s); return d ? d.toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long" }) + ", " + hm(s) : ""; }
function ago(s) {
  if (!ST || !s) return "";
  const m = (dt(ST.now) - dt(s)) / 60000;
  if (m < 1) return "just now"; if (m < 60) return Math.round(m) + " min ago";
  if (m < 60 * 24) return Math.round(m / 60) + " h ago"; return Math.round(m / 1440) + " d ago";
}
function gdot(g) { return g ? el("span", { class: "gdot g" + g, title: "grade " + g }, g === "any" ? "*" : g) : el("span", { class: "muted" }, "-"); }
function tag(text, kind) { return el("span", { class: "tag " + (kind || "") }, text); }

async function api(path, body) {
  const opt = { method: body === undefined ? "GET" : "POST", credentials: "same-origin", headers: {} };
  if (body !== undefined) {
    opt.headers["Content-Type"] = "application/json";
    opt.headers["X-CSRF"] = CSRF;
    opt.body = JSON.stringify(body);
  }
  const r = await fetch(path, opt);
  if (r.status === 401 && path !== "/api/reauth") { stopTimers(); showAuth(false); throw new Error("Please sign in again."); }
  if (r.status === 428 && path !== "/api/reauth") {            // a sensitive function: confirm the password, then retry once
    await confirmPassword();
    return api(path, body);
  }
  const ct = r.headers.get("content-type") || "";
  const data = ct.includes("json") ? await r.json() : await r.text();
  if (!r.ok) throw new Error(typeof data === "object" ? (Array.isArray(data.detail) ? data.detail.map(d => d.msg).join("; ") : data.detail) : data);
  return data;
}
// Sensitive functions (price formula, AI models, operators) ask for the password again. Resolves once confirmed.
function confirmPassword(why) {
  return new Promise((resolve, reject) => {
    const pw = el("input", { type: "password", autocomplete: "current-password", maxlength: 128, "aria-label": "Password" });
    const err = el("p", { class: "small", style: "color:var(--cherry);min-height:1.2em;margin:0" });
    const close = (ok) => { box.remove(); ok ? resolve() : reject(new Error("Cancelled: the password was not confirmed.")); };
    const go = async (e) => {
      e.preventDefault();
      try { await api("/api/reauth", { password: pw.value }); close(true); }
      catch (x) { err.textContent = x.message === "wrong password" ? "That password is not right. Try again." : x.message; pw.select(); }
    };
    const box = el("div", { class: "modal-back", role: "dialog", "aria-modal": "true", "aria-label": "Confirm your password" },
      el("form", { class: "modal", onsubmit: go },
        el("h3", {}, "Confirm your password"),
        el("p", { class: "small muted" }, why || "This function changes how the market works, so Dure asks for your password again."),
        el("label", {}, "Password", pw), err,
        el("div", { class: "row", style: "justify-content:flex-end;gap:8px" },
          el("button", { type: "button", class: "ghost", onclick: () => close(false) }, "Cancel"), el("button", { type: "submit", class: "primary" }, "Confirm"))));
    box.addEventListener("keydown", (e) => { if (e.key === "Escape") close(false); });
    document.body.append(box); setTimeout(() => pw.focus(), 30);
  });
}
function toast(msg, bad) {
  const t = el("div", { class: "toast" + (bad ? " bad" : ""), role: "status" }, msg);
  document.body.append(t); setTimeout(() => t.remove(), Math.max(4200, msg.length * 70));
}
async function act(fn, okMsg, after) {
  try { const r = await fn(); if (okMsg) toast(okMsg); if (after) await after(r); else await refresh(); return r; }
  catch (e) { toast(e.message, true); }
}
// One meaning per word, everywhere: hover a dotted word for how the number is made; "?" in the top bar lists them all.
const TERMS = {
  "Fair price": "Dure's estimate of what the coffee is worth: the reference market price adjusted for grade and costs.",
  "Opening price": "Where bids start: 2 to 6% under the fair price, and never under the middle of the farmers' minimums.",
  "Pool price": "What every farmer in a product is paid: the kg-weighted average of the bids that bought it, top-ups included.",
  "Last call": "After the sealed bids, buyers who bid may take what is left at their own bid, highest bid first.",
  "Minimum": "The lowest price a farmer accepts. At or above it Dure says YES for them; they can change to NO within 2 hours (reputation -3).",
  "Reputation": "0 to 100 (farmers see it as their \"record\" in SMS). Rises when a farmer delivers what was promised at the stated grade; falls on no-shows, wrong grades or a NO after an automatic YES.",
  "Share": "The kg one turn sells: the day's sold kg divided by the farmers in the line, 25 to 50 kg. Everyone's first share comes before anyone's second.",
  "Offers sold": "Offers that found a buyer, as a share of all offers in the cycle.",
  "Escrow": "Buyers pay in before pickup; Dure pays farmers and drivers out of it after the intake check.",
  "Intake check": "The hand check at pickup. It sets the final grade and kg, and so the pay.",
};
const TERM_ALIAS = { "fair price": "Fair price", "fair": "Fair price", "opening": "Opening price", "opened at": "Opening price", "pool price": "Pool price",
  "average price per kg": "Pool price", "average price": "Pool price", "price": "Pool price", "last call": "Last call", "minimum": "Minimum", "record": "Reputation", "reputation": "Reputation",
  "share": "Share", "offers sold": "Offers sold", "escrow": "Escrow", "held in escrow now": "Escrow", "intake check": "Intake check" };
function term(label) {
  if (typeof label !== "string") return label;
  const t = TERM_ALIAS[label.trim().toLowerCase()];
  return t ? el("span", { class: "term", title: TERMS[t] }, label) : label;
}
function glossary() {
  document.querySelectorAll(".gloss").forEach(p => p.remove());
  const p = el("div", { class: "gloss gc-pop", role: "dialog", "aria-label": "Words Dure uses" },
    el("div", { class: "t" }, "Words Dure uses"),
    el("dl", {}, Object.entries(TERMS).map(([k, v]) => [el("dt", {}, k), el("dd", {}, v)])));
  document.body.append(p);
  setTimeout(() => document.addEventListener("click", function close(ev) { if (!p.contains(ev.target)) { p.remove(); document.removeEventListener("click", close); } }), 0);
}
// An empty place says what will fill it and, where there is one, the next thing to do (5).
function emptyState(text, action) {
  return el("div", { class: "empty-state" }, el("span", {}, text),
    action ? el("button", { class: "tonal small", onclick: action[1] }, action[0]) : null);
}
// Every list is sortable: click a heading to sort ascending, again for descending, a third time for the original order.
// What a row sorts by is the column's `k` where one is given (a timestamp behind "Sat 00:00", say), otherwise what the cell shows:
// "$3,505", "1,057 kg" and "12%" sort as numbers, everything else as text; blanks always come last. The choice is remembered per list.
function sortVal(c, r) {
  let v = c.k ? c.k(r) : c.f(r);
  if (v instanceof Node) v = v.textContent;
  if (v === null || v === undefined || v === false) return null;
  if (typeof v === "number") return isFinite(v) ? v : null;
  v = String(v).trim();
  if (v === "" || v === "-" || v === "–") return null;
  const m = v.match(/^([+\-−]?)\s*\$?\s*(\d[\d,]*(?:\.\d+)?|\.\d+)\s*(?:kg|%|\/kg|GB|MB)?$/i);
  return m ? (m[1] && m[1] !== "+" ? -1 : 1) * parseFloat(m[2].replace(/,/g, "")) : v;
}
function sortRows(cols, rows, st) {
  const c = cols.find(x => x.h && x.h === st.h);
  if (!c) return rows;
  const dir = st.dir === "desc" ? -1 : 1;
  return rows.map((r, i) => ({ r, i, v: sortVal(c, r) })).sort((a, b) => {
    if (a.v === null && b.v === null) return a.i - b.i;
    if (a.v === null) return 1; if (b.v === null) return -1;           // blanks last, whichever way it sorts
    const an = typeof a.v === "number", bn = typeof b.v === "number";
    const d = an && bn ? a.v - b.v : an !== bn ? (an ? -1 : 1) : String(a.v).localeCompare(String(b.v), undefined, { numeric: true, sensitivity: "base" });
    return d ? d * dir : a.i - b.i;
  }).map(x => x.r);
}
function table(cols, rows, opts = {}) {
  if (!rows || !rows.length) return emptyState(opts.empty || "Nothing here yet.", opts.action);
  const key = "dure-sort-" + (opts.id || cols.map(c => c.h).join("|"));
  const load = () => { try { return JSON.parse(localStorage.getItem(key)) || opts.sort || {}; } catch (e) { return opts.sort || {}; } };
  let st = load();
  const wrap = el("div", { class: "tw", style: opts.max ? `max-height:${opts.max}px` : null });
  const draw = () => {
    const keep = [wrap.scrollTop, wrap.scrollLeft], list = sortRows(cols, rows, st);
    wrap.replaceChildren(el("table", { class: "sortable" },
      el("thead", {}, el("tr", {}, cols.map(c => {
        const on = c.h && c.h === st.h;
        return el("th", { class: (c.num ? "num " : "") + (c.h ? "sk " : "") + (on ? "on " + st.dir : ""), "aria-sort": on ? (st.dir === "desc" ? "descending" : "ascending") : null,
          tabindex: c.h ? 0 : null, title: c.h ? "Click to sort; again to reverse; a third time for the original order" : null,
          onclick: c.h ? () => { st = !on ? { h: c.h, dir: "asc" } : st.dir === "asc" ? { h: c.h, dir: "desc" } : {};
            try { st.h ? localStorage.setItem(key, JSON.stringify(st)) : localStorage.setItem(key, "{}"); } catch (e) { } draw(); } : null,
          onkeydown: c.h ? (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); e.currentTarget.click(); } } : null },
          term(c.h), c.h ? el("i", { class: "arr" }) : null);
      }))),
      el("tbody", {}, list.map(r => el("tr", { class: opts.click ? "click" : null, onclick: opts.click ? () => opts.click(r) : null },
        cols.map(c => el("td", { class: (c.num ? "num " : "") + (c.wrap ? "wrap" : "") }, c.f(r))))))));
    wrap.scrollTop = keep[0]; wrap.scrollLeft = keep[1];
  };
  draw();
  return wrap;
}
function panel(title, aside, ...kids) {
  return el("section", { class: "panel" }, title ? el("h3", {}, el("span", {}, title), aside ? el("span", { class: "muted" }, aside) : null) : null, ...kids);
}
function stopTimers() { clearInterval(timer); timer = null; closeDrawer(); }

// ------------------------------------------------------------------ sign in and mode
let CODE_NEEDED = true;
async function boot() {
  const sc = ((location.search + location.hash).match(/setup=([\w-]+)/) || [])[1];
  if (sc) { sessionStorage.setItem("dure_setup", sc); history.replaceState(null, "", "/"); }
  const hub = await (await fetch("/api/hub")).json().catch(() => ({ mode: "live", sim: {} }));
  const a = await api("/api/auth");
  if (a.preparing) { simWait(() => location.reload()); return; }
  if (a.user) { CSRF = a.csrf; if (hub.want === "sim" && hub.mode !== "sim") return switchModeTo("sim", true); startApp(); }
  else { CODE_NEEDED = a.code_needed !== false; showAuth(a.setup, hub.want || hub.mode, hub.sim); }
}
function showCodeField(mode) {
  $("auth-code-wrap").classList.remove("hidden");
  $("auth-code-help").textContent = "Dure could not pass the setup code automatically. Press Win+R, run: notepad %LOCALAPPDATA%\\Dure\\" +
    (mode === "sim" ? "demo" : "live") + "\\setup-code.txt  and paste the code here.";
}
async function switchMode(mode) { return switchModeTo(mode); }
function prepText(st) {
  if (!st) return "";
  if (st.state === "ready") return "Ready: five past weeks played out";
  if (st.state === "error") return "Could not be prepared: " + (st.error || "unknown error");
  return "";           // not ready yet: say nothing here; signing in shows the progress screen
}
function showAuth(setup, mode, simState) {
  $("app").classList.add("hidden"); $("auth").classList.remove("hidden");
  $("auth-title").textContent = setup ? "Create the operator account" : "Sign in";
  $("auth-help").textContent = setup ? "First start: choose a username and a password of at least 12 characters." : "";
  $("auth-btn").textContent = setup ? "Create account" : "Sign in";
  $("auth-pass2-wrap").classList.toggle("hidden", !setup);
  if (setup && CODE_NEEDED && !sessionStorage.getItem("dure_setup")) showCodeField(mode);
  document.querySelectorAll("#modepick button").forEach(b => {
    b.setAttribute("aria-pressed", String(b.dataset.mode === mode));
    if (b.dataset.mode === "sim" && simState) {
      const s = b.querySelector(".prep") || b.appendChild(el("span", { class: "prep small" }));
      s.textContent = prepText(simState);
    }
    b.onclick = async (ev) => {      // before sign-in: only choose where to go; signing in takes you there
      if (ev) sessionStorage.setItem("dure_mode_chosen", "1");
      if (b.dataset.mode === mode) return;
      await fetch("/api/mode", { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ mode: b.dataset.mode }) }).catch(() => null);
      mode = b.dataset.mode;
      document.querySelectorAll("#modepick button").forEach(x => x.setAttribute("aria-pressed", String(x.dataset.mode === mode)));
    };
  });
  // The simulation is prepared in the background. Keep its progress live on the sign-in screen (3.2.0 read it once,
  // so it looked stuck), and choose the simulation by default: signing in takes you there, through the progress
  // screen if it is not ready yet. The first account is always made on the live market.
  if (!setup && simState && mode !== "sim" && !sessionStorage.getItem("dure_mode_chosen")) {
    const b = document.querySelector('#modepick button[data-mode="sim"]'); if (b) b.onclick();
  }
  clearInterval(window.__prepPoll);
  if (!setup && simState && simState.state !== "ready") window.__prepPoll = setInterval(async () => {
    if ($("auth").classList.contains("hidden")) { clearInterval(window.__prepPoll); return; }
    const h = await (await fetch("/api/hub")).json().catch(() => null);
    if (!h) return;
    const s = document.querySelector('#modepick button[data-mode="sim"] .prep'); if (s) s.textContent = prepText(h.sim);
    if (h.sim.state === "ready" || h.sim.state === "error") clearInterval(window.__prepPoll);
  }, 1500);
  $("auth-form").onsubmit = async (ev) => {
    ev.preventDefault(); $("auth-error").textContent = "";
    const username = $("auth-user").value.trim(), password = $("auth-pass").value;
    try {
      if (setup) {
        if (password !== $("auth-pass2").value) throw new Error("Passwords do not match.");
        const code = $("auth-code").value.trim() || sessionStorage.getItem("dure_setup") || "";
        const r = await fetch("/api/setup", { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ username, password, code }) });
        if (!r.ok) { const d = await r.json(); if (r.status === 403 && CODE_NEEDED) showCodeField(mode); throw new Error(typeof d.detail === "string" ? d.detail : d.detail?.[0]?.msg || "Setup failed"); }
        sessionStorage.removeItem("dure_setup");
      }
      const r = await fetch("/api/login", { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username, password }) });
      const d = await r.json();
      if (!r.ok) throw new Error(typeof d.detail === "string" ? d.detail : "Sign-in failed");
      CSRF = d.csrf; $("auth-pass").value = ""; $("auth-pass2").value = "";
      const hb = await (await fetch("/api/hub")).json().catch(() => ({}));
      if (hb.want === "sim" && hb.mode !== "sim") return switchModeTo("sim", true);      // signed in: now on to the simulation
      startApp();
    } catch (e) { $("auth-error").textContent = e.message; }
  };
}

// ------------------------------------------------------------------ the shell
const NAV = [["overview", "Overview"], ["plan", "Plan"], ["deals", "Deals"], ["money", "Money"], ["price", "Price"], ["registry", "Registry"], ["data", "Data"], ["settings", "Settings"]];
function readRoute() { ROUTE = (location.hash.replace(/^#\/?/, "") || "overview").split("/").filter(Boolean); if (ROUTE[0] === "today") ROUTE[0] = "overview"; if (ROUTE[0] === "people") ROUTE[0] = "registry"; }
function go(...parts) { location.hash = "#/" + parts.join("/"); }
window.addEventListener("hashchange", () => { readRoute(); render(true); });

// ------------------------------------------------------------------ one Dure window at a time
// Each open page claims the market with its own id and keeps the claim with a heartbeat. A second page that opens while the
// first is alive says so instead of showing the dashboard; its operator can take over with one click.
const WIN_ID = ((window.crypto && crypto.randomUUID) ? crypto.randomUUID() : (Math.random().toString(36).slice(2) + Date.now().toString(36) + "xxxxxxxx")).replace(/[^\w-]/g, "");
let winBeat = null;
async function claimWindow(take) {
  let prev = null; try { prev = sessionStorage.getItem("dure_win"); } catch (e) { }
  if (prev && !/^[\w-]{8,64}$/.test(prev)) prev = null;
  const r = await api("/api/client/claim", { id: WIN_ID, prev, take: !!take });
  try { sessionStorage.setItem("dure_win", WIN_ID); } catch (e) { }
  return r.owner;
}
function keepWindow() {
  clearInterval(winBeat);
  const beat = () => api("/api/client/beat", { id: WIN_ID }).then(r => { if (!r.owner) elsewhere(true); }).catch(() => { });
  winBeat = setInterval(beat, 5000);
  document.addEventListener("visibilitychange", () => { if (!document.hidden && !window.__dupe) beat(); });
  addEventListener("pagehide", () => {         // closing or reloading frees the claim at once, so the next page does not wait for it to time out
    try { fetch("/api/client/release", { method: "POST", keepalive: true, credentials: "same-origin", headers: { "Content-Type": "application/json", "X-CSRF": CSRF }, body: JSON.stringify({ id: WIN_ID }) }); } catch (e) { }
  });
}
function elsewhere(lost) {
  if (window.__dupe) return; window.__dupe = true;
  clearInterval(winBeat); stopTimers();
  $("app").classList.add("hidden"); $("auth").classList.add("hidden");
  const box = el("div", { class: "simwait dupe", role: "alertdialog", "aria-labelledby": "dupe-h" }, el("div", { class: "card" },
    el("h2", { id: "dupe-h" }, lost ? "Dure was opened in another window" : "Dure is already open"),
    el("p", {}, lost ? "Only one Dure window works on the market at a time, and another one has taken over. Nothing was lost."
      : "Dure is open in another window or browser tab. Only one works on the market at a time, so the two never act side by side by accident."),
    el("div", { class: "row" },
      el("button", { class: "primary", onclick: async () => { try { await claimWindow(true); location.reload(); } catch (e) { toast(e.message, true); } } }, "Use Dure in this window"),
      el("button", { class: "ghost", onclick: () => { window.close(); toast("You can close this tab; Dure keeps running in the other window."); } }, "Close this window")),
    el("p", { class: "muted small" }, "Using it here makes the other window show this same message.")));
  document.body.append(box);
}

async function startApp() {
  $("auth").classList.add("hidden"); $("app").classList.remove("hidden");
  try { if (!(await claimWindow(false))) { elsewhere(false); return; } keepWindow(); } catch (e) { /* the check itself failing must never lock the operator out */ }
  $("logout").onclick = async () => { try { await api("/api/logout", {}); } catch (e) { } location.reload(); };
  $("help").onclick = (e) => { e.stopPropagation(); glossary(); };
  $("pause").onclick = () => {
    const on = !(ST && ST.paused);
    if (on && !confirm("Pause the market? Dure stops every automatic decision (auctions, trucks, payments to prepare) until you resume. SMS replies to farmers continue.")) return;
    act(() => api("/api/pause", { on }), on ? "Market paused" : "Market resumed");
  };
  document.querySelectorAll("#modeswitch button").forEach(b => b.onclick = async () => {
    if (ST && b.dataset.mode === ST.mode) return;
    // The live market and the simulation are separate sessions: leaving one signs you out and you sign in to the other.
    const to = b.dataset.mode === "sim" ? "the simulation" : "the LIVE market (real farmers and money)";
    if (!confirm(`Sign out and go to ${to}? You will sign in again there.`)) return;
    sessionStorage.setItem("dure_mode_chosen", "1");
    await fetch("/api/mode", { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json", "X-CSRF": CSRF },
      body: JSON.stringify({ mode: b.dataset.mode }) }).catch(() => null);
    location.hash = ""; location.reload();
  });
  readRoute();
  // Start where the next step is: with the last cycle closed and nothing planned, the Overview says "Plan the next cycle", so
  // a start on any other page (a saved link, a reload on a closed deal) is taken there.
  try { await loadState(); if (ST.needs_plan && !["overview", "plan"].includes(ROUTE[0])) { history.replaceState(null, "", "#/overview"); readRoute(); } } catch (e) { }
  await render(true);
  let tick = 0;       // every 1.5 s while simulated time runs, every 4.5 s otherwise (also while a task holds it)
  timer = setInterval(() => { tick++; if ((ST && ST.mode === "sim" && ST.speed > 0 && !ST.hold) || tick % 3 === 0) refresh(); }, 1500);
}

async function loadState() {
  ST = await api("/api/state");
  if (ST.theme && (ST.theme === "dark") !== DARK) {          // the laptop's saved choice wins (the window forgets storage)
    try { localStorage.setItem("dure-theme", ST.theme); } catch (e) { }
    if (!sessionStorage.getItem("dure-theme-reload")) { try { sessionStorage.setItem("dure-theme-reload", "1"); } catch (e) { } location.reload(); return; }
  }
  document.querySelectorAll("#modeswitch button").forEach(b => b.setAttribute("aria-pressed", String(b.dataset.mode === ST.mode)));
  $("pause").setAttribute("aria-pressed", String(ST.paused));
  $("pause").textContent = ST.paused ? "Resume" : "Pause";
  $("nav").replaceChildren(...NAV.filter(([k]) => !(typeof isDetached === "function" && isDetached(k))).map(([k, label]) => el("a", { href: "#/" + k, "aria-current": ROUTE[0] === k ? "page" : null },
    label, k === "overview" && ST.tasks ? el("span", { class: "count", title: "alerts waiting for you" }, ST.tasks) : null)));
  // clock and simulation speed: market time runs at a multiple of real time; the clock only ever moves forward
  const clock = $("clock");
  // speed, as in the website demo: slower · play/pause · faster, and the current multiple of real time
  const SP = [120, 240, 480, 1440], cur = ST.mode === "sim" ? ST.speed : 0, held = !!(cur && ST.hold);
  if (cur) CLK.last = cur;
  const setSp = (v) => act(() => api("/api/sim/speed", { multiplier: v }));
  const i = Math.max(0, SP.indexOf(cur || CLK.last || 120));
  const spdTip = { 1: "Real time", 60: "1 real minute = 1 market hour", 120: "1 real minute = 2 market hours", 240: "1 real minute = 4 market hours",
    480: "1 real minute = 8 market hours: a 3-day cycle in about 9 minutes", 1440: "1 real minute = 1 market day: a 3-day cycle in about 3 minutes" };
  clockSync(ST.mode, dt(ST.now).getTime(), held ? 0 : cur);
  clock.classList.toggle("running", CLK.speed > 0);
  clock.classList.toggle("held", held);
  clock.replaceChildren(...[el("span", { class: "pulse", "aria-hidden": "true" }),
    el("span", { class: "t", id: "clockt", title: ST.mode === "sim" ? "simulated market time" : "market time" }, clockText(new Date(Math.max(CLK.base, CLK.shown)))),
    ST.next ? el("span", { class: "nx", title: `${ST.next.what}: ${dayhm(ST.next.at)}` }, (() => { const u = until(ST.next.at); return u === "now" ? `${ST.next.what} now` : `${ST.next.what} in ${u}`; })()) : null,
    ST.mode === "sim" ? el("div", { class: "spd", role: "group", "aria-label": "simulation speed" },
      el("button", { title: "slower", "aria-label": "slower", disabled: cur && i === 0 ? true : null, onclick: () => setSp(SP[Math.max(0, i - 1)]) }, "‹"),
      el("button", { class: "pp" + (cur ? " on" : ""), title: cur ? "pause" : "play", "aria-label": cur ? "pause" : "play",
        onclick: () => setSp(cur ? 0 : (CLK.last || 120)) }, cur ? "❚❚" : "▶"),
      el("button", { title: "faster", "aria-label": "faster", disabled: cur && i === SP.length - 1 ? true : null, onclick: () => setSp(SP[Math.min(SP.length - 1, cur ? i + 1 : i)]) }, "›"),
      ST.next ? el("button", { class: "skip", title: `Skip to: ${ST.next.what}`, "aria-label": `Skip to ${ST.next.what}`,
        onclick: () => act(() => api("/api/sim/advance", { hours: Math.min(96, Math.max(0.25, (tOf(ST.next.at) - tOf(ST.now)) / HOUR + 0.25)) }), `Skipped to ${ST.next.what.toLowerCase()}`) }, "⏭") : null,
      el("span", { class: "lbl", title: (spdTip[cur || CLK.last || 120] || "") + (cur > 1 && ST.rate && ST.rate < cur * 0.8 && !held ? `. This computer manages about ×${Math.round(ST.rate)} right now.` : "") },
        cur ? `×${cur}` : "paused")) : el("span", { class: "tag good" }, "live")].filter(Boolean));
  const b = [];
  if (ST.paused) b.push(el("div", { class: "banner paused" }, "The market is paused. No automatic decisions are made until you resume it."));
  if (ST.mode === "sim" && ST.speed && ST.hold) b.push(el("div", { class: "banner hold" },
    `The simulation is waiting for you: ${ST.hold.what}` + (ST.hold.count > 1 ? ` and ${ST.hold.count - 1} more task${ST.hold.count > 2 ? "s" : ""}` : "") + ". It goes on by itself once they are done.",
    el("a", { href: "#/overview", onclick: () => setTimeout(() => $("alerts") && $("alerts").scrollIntoView({ behavior: "smooth" }), 50) }, "Open the tasks")));
  if (ST.critical && ROUTE[0] !== "overview") b.push(el("div", { class: "banner crit" }, `${ST.critical} problem(s) need attention now.`,
    el("a", { href: "#/overview", onclick: () => setTimeout(() => $("alerts") && $("alerts").scrollIntoView({ behavior: "smooth" }), 50) }, "See them")));
  swapIfChanged($("banners"), b);
}

// The clock moves smoothly at the chosen speed between server updates, never ahead of the server by more than one
// market step, and never backwards.
const CLK = { base: 0, at: 0, speed: 0, shown: 0, server: 0, mode: null, held: false };
// a server reading of market time: a new simulation, or a switch between the simulation and the live market, starts
// the clock afresh; otherwise it only moves forward, from the latest reading at the current speed
function clockSync(mode, srv, sp) {
  if (CLK.mode !== mode || srv < CLK.server - 3600000) { CLK.shown = 0; CLK.mode = mode; }
  const now = performance.now();
  CLK.base = Math.max(srv, CLK.shown || 0); CLK.at = now;
  CLK.server = srv; CLK.serverAt = now; CLK.speed = sp;
}
// While the simulation runs, read the clock several times a second (a tiny request), so the header moves evenly
// instead of waiting for the full page refresh; a task that stops the simulation shows at once.
setInterval(async () => {
  if (!ST || ST.mode !== "sim" || !ST.speed || document.hidden || window.__dupe) return;
  try {
    const c = await api("/api/clock");
    if (c.mode !== ST.mode) return;
    clockSync(c.mode, dt(c.now).getTime(), c.hold ? 0 : c.speed);
    if (c.hold !== CLK.held) { CLK.held = c.hold; loadState().catch(() => { }); }
  } catch (e) { }
}, 400);
function clockText(d) { return d ? `${DAYS[(d.getDay() + 6) % 7]} ${d.getDate()} ${d.toLocaleString("en-GB", { month: "short" })} ${d.toTimeString().slice(0, 5)}` : ""; }
setInterval(() => {
  if (!CLK.base) return;
  // run on from the last reading at the chosen speed, at most one reading interval (and one market step) ahead
  const step = CLK.speed <= 60 ? 60000 : CLK.speed <= 480 ? 300000 : 900000;    // the server's step at this speed
  const ahead = CLK.speed ? (performance.now() - CLK.at) * CLK.speed : 0;
  const t = Math.max(CLK.shown, Math.min(CLK.base + ahead, CLK.server + Math.max(step, CLK.speed * 600)));
  CLK.shown = t;
  const e = document.getElementById("clockt"); if (e) e.textContent = clockText(new Date(t));
}, 100);
// Scroll positions of the scrolling boxes inside the page (tables, the message feed, the calendar), keyed by their
// class and order, so the page can be rebuilt with fresh numbers without throwing the reader back to the top.
function innerScroll(saved) {
  const boxes = [...$("main").querySelectorAll("*")].filter(e => e.scrollHeight > e.clientHeight + 2 || e.scrollWidth > e.clientWidth + 2);
  const seen = {};
  const keyOf = (e) => { const k = e.tagName + "." + [...e.classList].sort().join("."); seen[k] = (seen[k] || 0) + 1; return k + "#" + seen[k]; };
  if (!saved) {
    const out = {};
    for (const e of boxes) { const k = keyOf(e); if (e.scrollTop || e.scrollLeft) out[k] = [e.scrollTop, e.scrollLeft, e.scrollHeight]; }
    return out;
  }
  for (const e of boxes) {
    const k = keyOf(e), v = saved[k];
    if (!v) continue;
    e.scrollTop = v[0] + (e.classList.contains("feed-list") ? Math.max(0, e.scrollHeight - v[2]) : 0);   // newest-first lists grow at the top
    e.scrollLeft = v[1];
  }
}
// Replace an element's children only when the new ones would look different; returns whether it replaced them.
const PAGE_SIG = new WeakMap();
function swapIfChanged(box, kids) {
  const ser = new XMLSerializer(), html = kids.map(k => ser.serializeToString(k)).join("");   // a comparison key only, never parsed back
  if (PAGE_SIG.get(box) === html && box.childElementCount === kids.length) return false;
  box.replaceChildren(...kids); PAGE_SIG.set(box, html); return true;
}

// Overview refresh without rebuilding the right-hand column: Alerts and Live messages keep their scroll position and
// momentum; new messages are added at the top of the list in place instead of the whole list being replaced.
// Alerts and Live messages: replace a card only when it changed, keep its scroll, and add new messages in place
function patchRailKids(oR, nR) {
  const ser = new XMLSerializer(), key = (n) => ser.serializeToString(n), same = (a, b) => key(a) === key(b);
  const nRk = [...nR.children];            // a snapshot: replacing a node moves it out of the new column
  [...oR.children].forEach((o, i) => {
    const n = nRk[i];
    if (o.classList.contains("feed") && n.classList.contains("feed")) {
      const ol = o.querySelector(".feed-list"), nl = n.querySelector(".feed-list");
      const rows = [...nl.children];
      if (!ol || !rows.length || !rows.every(r => r.dataset.id) || ![...ol.children].every(r => r.dataset && r.dataset.id)) { if (ol) { const keep = ol.scrollTop; ol.replaceWith(nl); nl.scrollTop = keep; } return; }
      const have = new Set([...ol.children].map(r => r.dataset.id)), want = new Set(rows.map(r => r.dataset.id));
      const before = ol.scrollHeight, top = ol.scrollTop;
      [...ol.children].forEach(r => { if (!want.has(r.dataset.id)) r.remove(); });
      const fresh = rows.filter(r => !have.has(r.dataset.id));
      if (fresh.length) ol.prepend(...fresh);
      if (top > 4) ol.scrollTop = top + (ol.scrollHeight - before);     // keep what the reader is looking at where it is
      ol.dataset.top = nl.dataset.top;
    } else if (!same(o, n)) {
      patchCard(o, n);
    }
  });
}
// Update a card (Alerts) inside the element that is already on the page, never by swapping the card itself. A swapped card
// is a new box: it loses its scroll position (it jumped back to the top whenever an alert or a "3 min ago" changed), the
// height the reader dragged it to, and the open or closed state of "notices". Only the children that changed are replaced.
function patchCard(o, n) {
  const st = o.scrollTop, ser = new XMLSerializer(), key = (x) => ser.serializeToString(x);
  const open = [...o.querySelectorAll("details")].map(d => d.open);
  const oc = [...o.children], nc = [...n.children];
  if (o.className !== n.className) o.className = n.className;
  if (oc.length !== nc.length) o.replaceChildren(...nc);
  else oc.forEach((x, i) => { if (key(x) !== key(nc[i])) x.replaceWith(nc[i]); });
  o.querySelectorAll("details").forEach((d, i) => { if (open[i] !== undefined) d.open = open[i]; });
  if (st && o.scrollTop !== st) o.scrollTop = st;
}
function patchOverview(nOv) {
  const main = $("main"), oOv = main.querySelector(".ov");
  if (!oOv || !nOv || !nOv.classList || !nOv.classList.contains("ov")) return false;
  const oR = oOv.querySelector(".ov-r"), nR = nOv.querySelector(".ov-r");
  if (!oR || !nR || oR.children.length !== nR.children.length) return false;
  const ser = new XMLSerializer(), key = (n) => ser.serializeToString(n);
  // everything except the right column: replace only the parts that changed
  const same = (a, b) => key(a) === key(b);
  const oKids = [...oOv.children], nKids = [...nOv.children];
  if (oKids.length !== nKids.length) return false;
  oKids.forEach((o, i) => {
    const n = nKids[i];
    if (o.classList.contains("ov-main") && n.classList.contains("ov-main")) {
      const oc = [...o.children], nc = [...n.children];
      if (oc.length !== nc.length) { o.replaceWith(n); return; }
      // down into the left column and its card row, so one moving figure replaces one card, not the turn grid beside it
      // (a card that is replaced under the pointer flickers, and loses its tooltip and hover)
      const patch = (x, y) => {
        if (same(x, y)) return;
        const xs = [...x.children], ys = [...y.children];
        if ((x.classList.contains("ov-l") || x.classList.contains("ov-row")) && xs.length === ys.length) { xs.forEach((c, k) => patch(c, ys[k])); return; }
        const kept = innerScroll(); x.replaceWith(y); innerScroll(kept);
      };
      oc.forEach((x, j) => { if (!x.classList.contains("ov-r")) patch(x, nc[j]); });
    } else if (!same(o, n)) o.replaceWith(n);
  });
  patchRailKids(oR, nR);
  return true;
}
let rendering = false;
let prevNeeds = null;
async function render(fresh) {
  if (rendering || window.__dupe) return; rendering = true;
  try {
    await loadState();
    // the cycle you were watching has just closed and nothing is planned: show where to plan the next one (only from a deal page)
    const closedNow = prevNeeds === false && !!ST.needs_plan;
    prevNeeds = !!ST.needs_plan;
    if (closedNow && ROUTE[0] === "deals" && !document.querySelector(".drawer")) { history.replaceState(null, "", "#/overview"); readRoute(); fresh = true; }
    // an address that is not a page (an old bookmark, a typo) goes to the Overview itself, so the menu, the alerts and
    // the address agree; before, it drew the Overview with no tab lit and no Alerts column
    if (!PAGES[ROUTE[0]]) { history.replaceState(null, "", "#/overview"); readRoute(); }
    const page = PAGES[ROUTE[0]] || PAGES.overview;
    const y = window.scrollY;
    const kept = fresh ? null : innerScroll();       // a refresh keeps every inner list where the reader left it
    const content = await page(ROUTE.slice(1));
    // While parts are swapped (charts draw a frame later) the page can be briefly shorter, and the browser would then clamp
    // the scroll position up and never bring it back. Hold the height for a moment so a reader at the bottom stays put.
    const mainEl = $("main"); if (!fresh) { mainEl.style.minHeight = mainEl.offsetHeight + "px"; setTimeout(() => { mainEl.style.minHeight = ""; }, 700); }
    // an unchanged page is left alone: rebuilding it would restart charts, photos and animations (a visible blink)
    if (!fresh && patchOverview(content)) { if (window.scrollY !== y) window.scrollTo(0, y); requestAnimationFrame(syncWx); if (typeof feedDot === "function") feedDot(); return; }
    if (!swapIfChanged($("main"), [el("div", { class: "page" }, content)]) && !fresh) return;
    requestAnimationFrame(syncWx);
    if (!fresh) { window.scrollTo(0, y); innerScroll(kept); } else window.scrollTo(0, 0);
    if (typeof feedDot === "function") feedDot();
  } catch (e) { if (!String(e.message).includes("sign in")) toast(e.message, true); }
  finally { rendering = false; }
}
async function refresh() {
  if (window.__dupe) return;
  // live pages refresh themselves; pages with forms only refresh the header strip
  if (document.activeElement && ["INPUT", "SELECT", "TEXTAREA"].includes(document.activeElement.tagName)) { await loadState().catch(() => { }); return; }
  if (["overview", "deals", "money", "price"].includes(ROUTE[0]) && !document.querySelector(".drawer")) return render(false);
  await loadState().catch(() => { });
}

// ------------------------------------------------------------------ calling a person from the relay phone
function phoneIcon() {
  return svg("svg", { viewBox: "0 0 20 20", width: 18, height: 18, "aria-hidden": "true", fill: "none", stroke: "currentColor", "stroke-width": 1.7, "stroke-linecap": "round", "stroke-linejoin": "round" },
    svg("path", { d: "M5.2 3.5h2.6l1.2 3.3-1.6 1.1a8.6 8.6 0 004.2 4.2l1.1-1.6 3.3 1.2v2.6a1.6 1.6 0 01-1.7 1.6A11.9 11.9 0 013.6 5.2 1.6 1.6 0 015.2 3.5z" }));
}
// The laptop only asks; the relay phone dials and the operator talks on it. Without a connected relay phone the computer's own
// phone app (Windows Phone Link and the like) is offered through a tel: link instead.
let calling = false;
async function callPerson(pid, name, phone) {
  if (calling) return; calling = true; setTimeout(() => { calling = false; }, 2500);       // one click, one call
  try {
    const r = await api(`/api/people/${pid}/call`, {});
    const who = `${name} (${fmtPhone(r.phone || phone)})`;
    if (r.status === "dialing") toast(`Calling ${who}. Pick up the ${r.channel === "sell" ? "sell" : "buy"} phone.`);
    else if (r.status === "tap_phone") toast(`Tap the "Call" notification on the ${r.channel === "sell" ? "sell" : "buy"} phone to call ${who}. Allow the Phone permission in Dure Relay to skip this tap.`);
    else if (r.status === "simulated") toast(`Simulation: the ${r.channel === "sell" ? "sell" : "buy"} phone would ring ${who} now. No real call is made.`);
    else {
      toast(`The relay phone is not connected. Opening your computer's phone app for ${who}.`, true);
      const a = el("a", { href: "tel:" + String(r.phone || phone).replace(/[^\d+]/g, ""), style: "display:none" }); document.body.append(a); a.click(); a.remove();
    }
  } catch (e) { toast(e.message, true); }
}

// ------------------------------------------------------------------ tasks (decisions the AI hands to a person)
// small status icons: a decision waiting for the operator, a problem, a warning, a notice
function sIcon(kind) {
  const g = svg("svg", { viewBox: "0 0 20 20", width: 18, height: 18, class: "sicon " + kind, "aria-hidden": "true" });
  if (kind === "decide") g.append(svg("circle", { cx: 10, cy: 10, r: 9 }), svg("path", { d: "M5.8 10.4l2.8 2.8 5.6-6", fill: "none", stroke: "#fff", "stroke-width": 2.2, "stroke-linecap": "round", "stroke-linejoin": "round" }));
  else if (kind === "crit") g.append(svg("circle", { cx: 10, cy: 10, r: 9 }), svg("path", { d: "M10 5.2v6", stroke: "#fff", "stroke-width": 2.4, "stroke-linecap": "round" }), svg("circle", { cx: 10, cy: 14.6, r: 1.4, fill: "#fff" }));
  else if (kind === "warn") g.append(svg("path", { d: "M10 1.8l8.6 15.4H1.4z", "stroke-linejoin": "round" }), svg("path", { d: "M10 7.4v4.6", stroke: "#fff", "stroke-width": 2.2, "stroke-linecap": "round" }), svg("circle", { cx: 10, cy: 14.6, r: 1.3, fill: "#fff" }));
  else g.append(svg("circle", { cx: 10, cy: 10, r: 9 }), svg("path", { d: "M10 9v5.4", stroke: "#fff", "stroke-width": 2.2, "stroke-linecap": "round" }), svg("circle", { cx: 10, cy: 5.9, r: 1.3, fill: "#fff" }));
  return g;
}
// line icons for what an alert is about (an auction plan, money to pay, a truck, a phone call ...), in a small tinted tile
const AICON = {
  gavel: ["M5.5 8.2l3.7-3.7 3.2 3.2-3.7 3.7z", "M11.2 10.3l5.6 5.6", "M3.5 17.5h8"],
  banknote: ["M2.5 5.5h15v9h-15z", "M10 7.8a2.2 2.2 0 100 4.4 2.2 2.2 0 000-4.4z", "M5 8v4 M15 8v4"],
  truck: ["M2.5 6h8.5v8H2.5z", "M11 9h3.5l2.5 2.7V14H11z", "M6 14.2a1.6 1.6 0 100 3.2 1.6 1.6 0 000-3.2z", "M14 14.2a1.6 1.6 0 100 3.2 1.6 1.6 0 000-3.2z"],
  refund: ["M6 7.5h6.5a3.5 3.5 0 010 7H8", "M8.6 4.8L5.8 7.5l2.8 2.7"],
  wallet: ["M3 6.5h12.5A1.5 1.5 0 0117 8v6.5a1.5 1.5 0 01-1.5 1.5h-11A1.5 1.5 0 013 14.5z", "M3 6.5l10-3v3", "M13.4 11.2h.1"],
  usercheck: ["M8 4a2.6 2.6 0 100 5.2A2.6 2.6 0 008 4z", "M3 16.5c0-3 2.3-4.8 5-4.8s5 1.8 5 4.8", "M13.5 8.5l1.8 1.8 3-3.3"],
  userplus: ["M8 4a2.6 2.6 0 100 5.2A2.6 2.6 0 008 4z", "M3 16.5c0-3 2.3-4.8 5-4.8s5 1.8 5 4.8", "M15.5 7v5 M13 9.5h5"],
  phone: ["M5 3.5h3l1.2 3.3-1.8 1.2a9 9 0 004.6 4.6l1.2-1.8 3.3 1.2v3a1.5 1.5 0 01-1.6 1.5A12.5 12.5 0 013.5 5.1 1.5 1.5 0 015 3.5z"],
  scales: ["M10 3.5v13 M5 16.5h10 M4.5 6.5h11", "M4.5 6.5l-2 5a2.5 2.5 0 004 0z", "M15.5 6.5l-2 5a2.5 2.5 0 004 0z"],
  flag: ["M5 17.5v-14", "M5 4.5h9l-2 3 2 3H5"],
  camera: ["M3 7h3l1.2-2h5.6L14 7h3v9H3z", "M10 8.6a2.8 2.8 0 100 5.6 2.8 2.8 0 000-5.6z"],
  eye: ["M2 10s3-5.5 8-5.5S18 10 18 10s-3 5.5-8 5.5S2 10 2 10z", "M10 7.6a2.4 2.4 0 100 4.8 2.4 2.4 0 000-4.8z"],
  tag: ["M3 3.5h6.5l7.5 7.5-6 6L3.5 9.5z", "M6.6 6.6h.1"],
  calendar: ["M3.5 5h13v11.5h-13z", "M3.5 8.5h13 M7 3v3 M13 3v3"],
  bolt: ["M11 2.5L5 11h4.5l-1 6.5L15 8.5h-4.5z"],
  message: ["M3 4.5h14v9H9l-4 3v-3H3z"],
  lock: ["M5 9h10v7.5H5z", "M7 9V6.5a3 3 0 016 0V9"],
  card: ["M2.5 5.5h15v10h-15z", "M2.5 9h15"],
  clipboard: ["M6 4.5h8v13H6z", "M8 3h4v3H8z", "M8 9.5h4 M8 12.5h4"],
  warn: ["M10 3l7.5 13h-15z", "M10 8v4 M10 14.2h.1"],
  info: ["M10 3a7 7 0 100 14 7 7 0 000-14z", "M10 9v4.5 M10 6.6h.1"],
};
const ACT_ICON = { approve_auction_plan: "gavel", early_auction: "gavel", express_auction: "bolt", postpone_week: "calendar", pay_farmers: "banknote", pay_drivers: "truck",
  refund_buyer: "refund", buyer_not_prepaid: "wallet", award_truck_over_cap: "truck", verify_farmer: "usercheck", farmer_followup: "phone", review_reply: "message", resolve_dispute: "scales",
  apply_quality_penalty: "flag", review_photo: "camera", review_competition: "eye", accept_below_reserve: "tag" };
const TXT_ICON = [[/opened with Dure's plan|auction plan/i, "gavel"], [/PIN|locked/i, "lock"], [/phone|USB|SMS .*(send|sent)|carrier/i, "phone"], [/photo/i, "camera"],
  [/registration|sign-ups?/i, "userplus"], [/cash|paid|pay |payment/i, "banknote"], [/subscription/i, "card"], [/inspector/i, "clipboard"], [/not picked up|truck|driver/i, "truck"],
  [/too many messages|messages from/i, "message"]];
// tone: "decide" (needs a person), "urgent", "warn", "info"
function aIcon(name, tone = "decide") {
  const g = svg("svg", { viewBox: "0 0 20 20", width: 18, height: 18, fill: "none", stroke: "currentColor", "stroke-width": 1.7, "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true" });
  (AICON[name] || AICON.info).forEach(d => g.append(svg("path", { d })));
  return el("span", { class: "aicn " + tone }, g);
}
const ALEVEL = (l) => ["critical", "crit", "bad"].includes(l) ? "crit" : l === "warn" ? "warn" : "info";
function alertRow(a, when = true) {
  const k = ALEVEL(a.level);
  const kind = (TXT_ICON.find(([rx]) => rx.test(a.text || "")) || [])[1] || (k === "info" ? "info" : "warn");
  return el("div", { class: "alert arow " + (k === "crit" ? "critical" : k) }, aIcon(kind, k),
    el("div", {}, when && a.created_at ? el("span", { class: "muted small" }, dayhm(a.created_at) + " ") : null, a.text));
}
function taskCard(t, compact) {
  const urgent = /critical|drop|not prepaid/i.test(t.reason) || t.action === "buyer_not_prepaid";
  // review mode: the Small AI's answer sits in a box the operator can fix before sending; the edit is kept as training data
  const draft = !compact && t.action === "review_reply" && t.params && t.params.text ? el("textarea", { class: "draft", rows: 4, maxlength: 480, "aria-label": "Answer to send" }, t.params.text) : null;
  const count = draft ? el("span", { class: "muted small" }) : null;
  if (draft) { const n = () => { const v = draft.value.trim(); count.textContent = `${v.length} characters, ${v.length <= 160 ? 1 : Math.ceil(v.length / 153)} SMS${v !== t.params.text.trim() ? " · edited" : ""}`; }; draft.addEventListener("input", n); n(); }
  const decide = (approve) => {
    if (t.money && approve && !confirm(`${t.approve_label}: ${t.reason}`)) return;
    if (draft && approve && !draft.value.trim()) { toast("The answer is empty"); return; }
    const body = draft && approve && draft.value.trim() !== t.params.text.trim() ? { approve, text: draft.value.trim() } : { approve };
    act(() => api(`/api/approvals/${t.id}`, body), approve ? (body.text ? "Your edited answer was sent" : `${t.approve_label}: done`) : "Noted");
  };
  return el("article", { class: `task${urgent ? " urgent" : ""}` },
    el("div", { class: "t" }, el("span", { class: "tt" }, aIcon(ACT_ICON[t.action] || "info", urgent ? "urgent" : "decide"), t.title), el("span", { class: "muted small" }, ago(t.created_at))),
    el("div", { class: "why", title: compact ? t.reason : null }, compact ? t.reason.split(/(?<=[.!?])\s+/).slice(0, 2).join(" ") : draft ? t.reason.replace(/\s*Answer: \u201c[\s\S]*$/, "") : t.reason),
    draft ? el("div", { class: "draftbox" }, draft, count) : null,
    // the decision first (one or two buttons), then the ways to look into it as one quiet line of links, so a task
    // card never wraps its buttons into two loose rows
    el("div", { class: "acts" },
      el("button", { class: "primary", onclick: () => decide(true) }, t.approve_label),
      t.remind ? el("button", { onclick: () => act(() => api(`/api/approvals/${t.id}/remind`, {}), null, r => { toast(r.result === "reminded" ? "Reminder sent by SMS" : r.result === "already reminded" ? "Already reminded in the last 6 hours" : "Nothing left to pay"); return refresh(); }) }, "Remind by SMS") : null,
      el("button", { onclick: () => decide(false) }, t.reject_label)),
    el("div", { class: "more" }, ...[
      el("button", { class: "link", onclick: () => openEvidence(t) }, "Evidence"),
      ["farmer_followup", "review_reply"].includes(t.action) && t.person_id ? el("button", { class: "link", onclick: () => openPerson(t.person_id, { write: true }) }, "Send SMS") : null,
      t.action === "farmer_followup" && t.person_id ? el("button", { class: "link", onclick: () => callPerson(t.person_id, t.person_name || "the farmer", "") }, "Call") : null,
      t.deal_id ? el("button", { class: "link", onclick: () => go("deals", t.deal_id) }, "Open deal") : null,
      t.person_id && !compact ? el("button", { class: "link", onclick: () => openPerson(t.person_id) }, "Open person") : null].filter(Boolean)));
}

// ------------------------------------------------------------------ charts
function weekStrip(cal) {
  // The week as an agenda: one column per day, each step of the market at its time. Done steps are ticked,
  // the step happening now is outlined, the next one is marked. Hover a step for its full window.
  const now = dt(cal.now), start = dt(cal.start);
  const dayOf = (t) => Math.max(0, Math.min(6, Math.floor((dt(t) - start) / 86400000)));
  const items = [];
  for (const b of cal.blocks) {
    const s = dt(b.start), e = dt(b.end), name = b.label.replace("Buyer demand survey", "Buyer survey");
    if (dayOf(b.end) > dayOf(b.start)) {
      items.push({ d: dayOf(b.start), t: s, txt: name + " opens", b, s, e });
      items.push({ d: dayOf(b.end), t: e, txt: name + " closes", b, s: e, e });
    } else items.push({ d: dayOf(b.start), t: s, txt: name, b, s, e });
  }
  items.sort((p, q) => p.t - q.t);
  const next = items.find(it => it.t > now);
  const today = Math.floor((now - start) / 86400000);
  const cols = cal.days.map((d, i) => el("div", { class: "aday" + (i === today ? " today" : i < today ? " past" : "") },
    el("div", { class: "dname" }, d.name, i === today ? el("span", { class: "tag-today" }, "Today") : null),
    items.filter(it => it.d === i).map(it => {
      const done = it.b && dt(it.b.end) <= now && it.e <= now, cur = it.s <= now && now < it.e && !it.txt.endsWith("closes");
      return el("div", { class: "aitem k-" + it.b.kind + (done ? " done" : "") + (cur ? " cur" : "") + (it === next ? " next" : ""),
        "data-tip": `${it.b.label}\n${dayhm(it.b.start)} to ${dayhm(it.b.end)}` },
        el("span", { class: "tm" }, it.t.toTimeString().slice(0, 5)), el("span", { class: "tx" }, it.txt));
    }),
    items.some(it => it.d === i) ? null : el("div", { class: "aempty" }, "-")));
  const curB = cal.blocks.filter(b => dt(b.start) <= now && now < dt(b.end));
  return el("div", {}, el("div", { class: "agenda" }, cols), el("div", { class: "weeknow" },
    el("span", {}, el("i", { class: "dot" }), "Now: ", curB.length ? curB.map(b => b.label.toLowerCase()).join(", ") : "nothing running"),
    next ? el("span", {}, "Next: ", el("b", {}, next.txt.toLowerCase()), `, ${DAYS[(next.t.getDay() + 6) % 7]} ${next.t.toTimeString().slice(0, 5)}`) : null));
}

// ------------------------------------------------------------------ chart kit
// Grade colours (validated: CVD and normal-vision separation pass; gold has low contrast, so every
// grade mark carries its letter or a legend). Text never wears a data colour.
const GC = { A: "#3a8a4c", B: "#d0951c", C: "#9c4a28", any: "#8a9a94" };
const DARK = (() => { try { return localStorage.getItem("dure-theme") === "dark"; } catch (e) { return false; } })();
document.documentElement.dataset.theme = DARK ? "dark" : "light";
const INK = DARK ? "#e6ecf5" : "#14233f", INK2 = DARK ? "#b4c0d4" : "#3f4c63", MUTED = DARK ? "#8a97ad" : "#6a7488", GRID = DARK ? "#2e3f5e" : "#e6eaf1", SURF = DARK ? "#1c2b47" : "#ffffff";
const ACCENT = DARK ? "#7aa2e3" : "#1d3461", WARM = DARK ? "#e9876b" : "#a8452a";
let TIP = null;
function tipShow(e, text) {
  if (!TIP) { TIP = el("div", { class: "tip", role: "tooltip" }); document.body.append(TIP); }
  TIP.replaceChildren(...String(text).split("\n").map((l, i) => i ? el("div", {}, l) : el("b", {}, l)));
  TIP.style.display = "block";
  const x = Math.min(e.clientX + 14, window.innerWidth - TIP.offsetWidth - 10), y = Math.max(8, e.clientY - TIP.offsetHeight - 12);
  TIP.style.left = x + "px"; TIP.style.top = y + "px";
}
function tipHide() { if (TIP) TIP.style.display = "none"; }
document.addEventListener("mousemove", (e) => { const t = e.target.closest && e.target.closest("[data-tip]"); if (t) tipShow(e, t.getAttribute("data-tip")); else tipHide(); });
// a bar with a 4px rounded data-end and a square base (vertical: grows up from y0; horizontal: grows right from x0)
function colPath(x, y0, w, h, r = 4) {
  if (h <= 0) return ""; r = Math.min(r, w / 2, h);
  return `M${x},${y0}V${y0 - h + r}Q${x},${y0 - h} ${x + r},${y0 - h}H${x + w - r}Q${x + w},${y0 - h} ${x + w},${y0 - h + r}V${y0}Z`;
}
function barPath(x0, y, len, t, r = 4) {
  if (len <= 0) return ""; r = Math.min(r, t / 2, len);
  return `M${x0},${y}H${x0 + len - r}Q${x0 + len},${y} ${x0 + len},${y + r}V${y + t - r}Q${x0 + len},${y + t} ${x0 + len - r},${y + t}H${x0}Z`;
}
function niceMax(v) { if (!v) return 1; const p = Math.pow(10, Math.floor(Math.log10(v))); for (const m of [1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10]) if (m * p >= v) return m * p; return 10 * p; }
const compact = (v) => v >= 10000 ? Math.round(v / 1000) + "K" : Math.round(v).toLocaleString("en");

function sparkline(vals, color = ACCENT, w = 96, h = 28) {
  const pts = vals.map((v, i) => [i, v]).filter(p => p[1] !== null && p[1] !== undefined);
  if (pts.length < 2) return null;
  const lo = Math.min(...pts.map(p => p[1])), hi = Math.max(...pts.map(p => p[1])), n = vals.length - 1;
  const X = (i) => 3 + i / n * (w - 6), Y = (v) => h - 4 - (hi === lo ? 0.5 : (v - lo) / (hi - lo)) * (h - 8);
  const last = pts[pts.length - 1];
  return svg("svg", { viewBox: `0 0 ${w} ${h}`, width: w, height: h, class: "spark", "aria-hidden": "true" },
    svg("polyline", { points: pts.map(p => `${X(p[0])},${Y(p[1])}`).join(" "), fill: "none", stroke: color, "stroke-width": 2, "stroke-linejoin": "round", "stroke-linecap": "round" }),
    svg("circle", { cx: X(last[0]), cy: Y(last[1]), r: 3.5, fill: color, stroke: SURF, "stroke-width": 2 }));
}
// stat tile: label, value, one honest comparison, a sparkline in a fixed place. Tiles with history open a
// larger chart when clicked. For the week in progress the comparison is last week's full figure, not a
// percentage (a Monday total against a whole week would say -90%).
function statTile(o) {
  const s = (o.series || []).map(v => v === undefined ? null : v);
  const prev = o.partial ? s[s.length - 2] : null;
  let foot = o.note ? el("span", { class: "delta" }, o.note) : null;
  if (o.partial && prev !== null && prev !== undefined) foot = el("span", { class: "delta" }, "last week " + o.fmt(prev));
  else if (!o.partial && s.length >= 2 && s[s.length - 1] !== null && s[s.length - 2]) {
    const d = s[s.length - 1] / s[s.length - 2] - 1, up = d > 0.005, down = d < -0.005;
    foot = el("span", { class: "delta " + (up ? "up" : down ? "down" : "") }, (up ? "▲ " : down ? "▼ " : "") + (up || down ? Math.abs(d * 100).toFixed(1) + "%" : "same") + " on last week");
  }
  const sp = s.filter(v => v !== null).length >= 2 ? sparkline(s, ACCENT, 84, 26) : null;
  const tile = el(o.rows ? "button" : "div", { class: "stat" + (o.rows ? " open" : ""), type: o.rows ? "button" : null,
    title: o.rows ? "Show the weekly chart" : null,
    onclick: o.rows ? () => drawer(el("div", { class: "stack" }, el("h2", {}, o.label), el("p", { class: "muted" }, "By week. Hover a week for its value."),
      o.bars ? volumeColumns(o.rows) : lineChart(o.rows, [{ key: o.key, label: o.label.toLowerCase(), color: ACCENT, emph: true }], o.fmt, { label: o.label }))) : null },
    el("div", { class: "lab" }, o.label, o.rows ? el("span", { class: "more", "aria-hidden": "true" }, "Expand") : null),
    el("div", { class: "fig" }, o.value),
    el("div", { class: "foot" }, foot || el("span", { class: "delta" }, ""), sp));
  return tile;
}

// the pool as a ring: total in the middle, one arc per grade with its kg; hover for farms and demand
function poolTotals(pool) {
  const kgs = ["A", "B", "C"].reduce((a, g) => a + (pool.supply[g] || 0), 0);
  const farms = pool.farmers ?? new Set((pool.lots || []).map(l => l.farmer_id ?? l.farmer ?? l.name)).size;
  return { kg: pool.kg ?? kgs, farmers: farms };
}
function poolDonut(pool) {
  pool = { ...pool, ...poolTotals(pool) };
  const S = 240, c = S / 2, R = 104, r = 74, gap = 0.035;
  const parts = ["A", "B", "C"].map(g => ({ g, v: pool.supply[g] || 0 })).filter(p => p.v > 0);
  const tot = parts.reduce((a, p) => a + p.v, 0);
  const g = svg("svg", { viewBox: `0 0 ${S} ${S}`, class: "donut", role: "img", "aria-label": `Pool: ${kg(tot)}, by grade` });
  g.append(svg("circle", { cx: c, cy: c, r: (R + r) / 2, fill: "none", stroke: (DARK ? "#22324f" : "#eef1f6"), "stroke-width": R - r }));
  let a0 = -Math.PI / 2;
  const P = (a, rad) => [c + rad * Math.cos(a), c + rad * Math.sin(a)];
  for (const p of parts) {
    const sweep = p.v / tot * Math.PI * 2, gp = parts.length > 1 ? gap : 0;
    const a = a0 + gp / 2, b = a0 + sweep - gp / 2, large = b - a > Math.PI ? 1 : 0;
    const [x1, y1] = P(a, R), [x2, y2] = P(b, R), [x3, y3] = P(b, r), [x4, y4] = P(a, r);
    const d = parts.length === 1 ? `M${c} ${c - R}A${R} ${R} 0 1 1 ${c - 0.01} ${c - R}Z M${c} ${c - r}A${r} ${r} 0 1 0 ${c + 0.01} ${c - r}Z`
      : `M${x1} ${y1}A${R} ${R} 0 ${large} 1 ${x2} ${y2}L${x3} ${y3}A${r} ${r} 0 ${large} 0 ${x4} ${y4}Z`;
    const dem = (pool.demand[p.g] || {}).kg || 0;
    const mid = a0 + sweep / 2, [lx, ly] = P(mid, (R + r) / 2);
    g.append(svg("g", { "data-tip": `Grade ${p.g}\n${kg(p.v)} offered (${Math.round(p.v / tot * 100)}%)\n${dem ? kg(dem) + " asked for by buyers" : "no buyer asked for this grade"}` },
      svg("path", { d, fill: GC[p.g], "fill-rule": "evenodd", stroke: SURF, "stroke-width": 1 }),
      sweep > 0.45 ? svg("text", { x: lx, y: ly + 5, "text-anchor": "middle", "font-size": 15, "font-weight": 700, fill: "#fff" }, p.g) : null));
    a0 += sweep;
  }
  g.append(svg("text", { x: c, y: c + 4, "text-anchor": "middle", "font-size": 30, "font-weight": 600, fill: INK }, compact(tot)),
    svg("text", { x: c, y: c + 24, "text-anchor": "middle", "font-size": 12.5, fill: MUTED }, `kg from ${pool.farmers} farm${pool.farmers === 1 ? "" : "s"}`));
  const need = pool.min_auction_kg || 0;
  if (need) {          // a thin outer track: how full the pool is against the auction minimum
    const f = Math.min(1, tot / need), ro = R + 9, e = -Math.PI / 2 + f * Math.PI * 2 - 0.0001;
    const [sx, sy] = P(-Math.PI / 2, ro), [ex, ey] = P(e, ro);
    g.append(svg("circle", { cx: c, cy: c, r: ro, fill: "none", stroke: GRID, "stroke-width": 3 }),
      svg("path", { d: `M${sx} ${sy}A${ro} ${ro} 0 ${f > 0.5 ? 1 : 0} 1 ${ex} ${ey}`, fill: "none", stroke: f >= 1 ? "#3a8a4c" : ACCENT, "stroke-width": 3, "stroke-linecap": "round" },
        svg("title", {}, `${kg(tot)} of the ${kg(need)} the auction needs`)));
  }
  return g;
}
function poolLegend(pool) {
  pool = { ...pool, ...poolTotals(pool) };
  const tot = ["A", "B", "C"].reduce((a, g) => a + (pool.supply[g] || 0), 0) || 1;
  const need = pool.min_auction_kg || 0;
  return el("div", { class: "poolkey" },
    ["A", "B", "C"].map(g => { const v = pool.supply[g] || 0, d = (pool.demand[g] || {}).kg || 0;
      return el("div", { class: "pk" }, el("i", { style: `background:${GC[g]}` }), el("b", {}, "Grade " + g),
        el("span", { class: "v" }, kg(v)), el("span", { class: "muted small" }, `${Math.round(v / tot * 100)}% of pool, ${d ? kg(d) + " asked for" : "not asked for"}`)); }),
    need ? el("div", { class: "small muted", style: "margin-top:6px" }, pool.kg >= need ? `Enough for the auction (needs ${kg(need)}).` : `${kg(need - pool.kg)} more needed for the auction (needs ${kg(need)}). The outer ring shows how full it is.`) : null);
}

// bullet chart per grade: what farmers offered (bar) against what buyers asked for (marker)
function supplyDemand(pool) {
  const rows = ["A", "B", "C"].map(g => ({ g, s: pool.supply[g] || 0, d: (pool.demand[g] || {}).kg || 0, top: (pool.demand[g] || {}).top_price, n: (pool.demand[g] || {}).buyers || 0 }));
  const mix = (pool.demand.any || {});
  const max = niceMax(Math.max(1, ...rows.map(r => Math.max(r.s, r.d)), mix.kg || 0));
  const W = 620, L = 64, R = 150, rowH = 46, H = rows.length * rowH + 34, x = (v) => L + v / max * (W - L - R);
  const g = svg("svg", { viewBox: `0 0 ${W} ${H}`, class: "chart", role: "img", "aria-label": "Coffee offered by farmers against buyer demand, by grade" });
  [0, 0.25, 0.5, 0.75, 1].forEach(f => g.append(svg("line", { x1: x(max * f), x2: x(max * f), y1: 6, y2: H - 22, stroke: GRID, "stroke-width": 1 }),
    svg("text", { x: x(max * f), y: H - 6, "text-anchor": "middle", "font-size": 11, fill: MUTED }, compact(max * f) + (f === 1 ? " kg" : ""))));
  rows.forEach((r, i) => {
    const y = 12 + i * rowH;
    const tip = `Grade ${r.g}\n${kg(r.s)} offered\n${r.d ? `${kg(r.d)} asked for by ${r.n} buyer${r.n > 1 ? "s" : ""}${r.top ? ", up to " + money(r.top) + "/kg" : ""}` : "no buyer asked for this grade"}`;
    g.append(svg("g", { "data-tip": tip },
      svg("rect", { x: 0, y: y - 6, width: W, height: rowH - 4, fill: "transparent" }),
      svg("text", { x: 0, y: y + 15, "font-size": 14, fill: INK, "font-weight": 600 }, "Grade " + r.g),
      svg("rect", { x: L, y: y + 2, width: W - L - R, height: 18, rx: 4, fill: (DARK ? "#22324f" : "#eef1f6") }),
      svg("path", { d: barPath(L, y + 2, x(r.s) - L, 18), fill: GC[r.g] }),
      r.d ? svg("g", {}, svg("line", { x1: x(r.d), x2: x(r.d), y1: y - 3, y2: y + 25, stroke: INK, "stroke-width": 2.5, "stroke-linecap": "round" })) : null,
      svg("text", { x: W - R + 10, y: y + 10, "font-size": 13, fill: INK, "font-weight": 600 }, kg(r.s)),
      svg("text", { x: W - R + 10, y: y + 26, "font-size": 12, fill: MUTED }, r.d ? `${compact(r.d)} kg wanted` : "not asked for")));
  });
  return el("div", {}, g, el("div", { class: "legend" }, el("span", {}, el("i", { class: "sw-bar" }), "offered by farmers"),
    el("span", {}, el("i", { class: "sw-tick" }), "asked for by buyers"), mix.kg ? el("span", {}, `${kg(mix.kg)} wanted as a mixed lot${mix.top_price ? ", up to " + money(mix.top_price) : ""}`) : null));
}
// one whole split into a few parts: tall segmented bar with labels where they fit
function segBar(parts, total, unit) {
  const W = 620, H = 44, gap = 2, tot = total || parts.reduce((a, p) => a + p.v, 0) || 1;
  const g = svg("svg", { viewBox: `0 0 ${W} ${H}`, class: "chart", role: "img" });
  let x = 0;
  parts.filter(p => p.v > 0).forEach((p, i, arr) => {
    const w = p.v / tot * (W - gap * (arr.length - 1));
    const lab = `${p.label} ${unit === "kg" ? compact(p.v) + " kg" : p.v}`;
    g.append(svg("g", { "data-tip": `${p.label}\n${unit === "kg" ? kg(p.v) : p.v + " " + (unit || "")} (${Math.round(p.v / tot * 100)}%)` },
      svg("rect", { x, y: 0, width: Math.max(1, w), height: H, rx: 4, fill: p.color }),
      w > lab.length * 7.4 + 16 ? svg("text", { x: x + 10, y: H / 2 + 5, "font-size": 13, fill: p.dark ? INK : "#fff", "font-weight": 600 }, lab) : null));
    x += w + gap;
  });
  return g;
}
function priceBands(est) {
  const gs = Object.entries(est.grades || {});
  if (!gs.length) return el("p", { class: "muted" }, "No prices yet: enter a reference price in Settings.");
  const lo = Math.min(...gs.map(([, e]) => e.low)) * 0.97, hi = Math.max(...gs.map(([, e]) => e.high)) * 1.02;
  const W = 340, H = gs.length * 44 + 24, L = 70, x = (v) => L + (v - lo) / (hi - lo) * (W - L - 16);
  const g = svg("svg", { viewBox: `0 0 ${W} ${H}`, class: "chart", role: "img", "aria-label": "Fair price estimate by grade with its range" });
  const ticks = [lo, (lo + hi) / 2, hi];
  ticks.forEach(t => g.append(svg("line", { x1: x(t), x2: x(t), y1: 4, y2: H - 18, stroke: GRID }), svg("text", { x: x(t), y: H - 4, "text-anchor": "middle", "font-size": 11, fill: MUTED }, money(t))));
  gs.forEach(([gr, e], i) => {
    const y = 14 + i * 44;
    g.append(svg("g", { "data-tip": `Grade ${gr}: about ${money(e.price)}/kg\nlikely ${money(e.low)} to ${money(e.high)}\n` + e.why.join("\n") },
      svg("rect", { x: 0, y: y - 12, width: W, height: 40, fill: "transparent" }),
      svg("text", { x: 0, y: y + 5, "font-size": 15, fill: INK, "font-weight": 600 }, money(e.price)),
      svg("text", { x: 0, y: y + 20, "font-size": 11.5, fill: MUTED }, "grade " + gr),
      svg("line", { x1: x(e.low), x2: x(e.high), y1: y, y2: y, stroke: GC[gr], "stroke-width": 8, "stroke-linecap": "round", opacity: 0.28 }),
      svg("circle", { cx: x(e.price), cy: y, r: 6, fill: GC[gr], stroke: SURF, "stroke-width": 2 })));
  });
  return g;
}
// time series on one axis with a crosshair; series = [{key,label,color,emph}]
function lineChart(rows, series, fmt, opts = {}) {
  const pts = rows.filter(r => series.some(s => r[s.key] !== null && r[s.key] !== undefined));
  if (pts.length < 2) return el("p", { class: "muted" }, opts.empty || "Shows after two weeks of trading.");
  const vals = pts.flatMap(r => series.map(s => r[s.key])).filter(v => v !== null && v !== undefined);
  let lo = Math.min(...vals), hi = Math.max(...vals); const pad = (hi - lo) * 0.25 || hi * 0.1 || 1; lo = Math.max(0, lo - pad); hi += pad * 0.6;
  if (opts.zero) lo = 0;
  const W = opts.w || 440, H = opts.h || 190, L = 50, R = 62, T = 10, B = 24;
  const X = (i) => L + i / (pts.length - 1) * (W - L - R), Y = (v) => T + (1 - (v - lo) / (hi - lo)) * (H - T - B);
  const g = svg("svg", { viewBox: `0 0 ${W} ${H}`, class: "chart", role: "img", "aria-label": opts.label || "" });
  for (let k = 0; k <= 3; k++) { const v = lo + (hi - lo) * k / 3; g.append(svg("line", { x1: L, x2: W - R, y1: Y(v), y2: Y(v), stroke: GRID }), svg("text", { x: L - 8, y: Y(v) + 4, "text-anchor": "end", "font-size": 11, fill: MUTED }, fmt(v))); }
  pts.forEach((r, i) => g.append(svg("text", { x: X(i), y: H - 6, "text-anchor": "middle", "font-size": 11, fill: MUTED }, r.week)));
  const ends = [];
  for (const s of series) {
    const p = pts.map((r, i) => r[s.key] !== null && r[s.key] !== undefined ? [X(i), Y(r[s.key])] : null).filter(Boolean);
    if (!p.length) continue;
    if (s.area) g.append(svg("path", { d: `M${p[0][0]},${Y(lo)} L` + p.map(q => q.join(",")).join(" L") + ` L${p[p.length - 1][0]},${Y(lo)} Z`, fill: s.color, opacity: 0.1 }));
    g.append(svg("polyline", { points: p.map(q => q.join(",")).join(" "), fill: "none", stroke: s.color, "stroke-width": s.emph ? 2.5 : 2, "stroke-linejoin": "round", "stroke-linecap": "round" }));
    const last = p[p.length - 1], lv = [...pts].reverse().find(r => r[s.key] !== null && r[s.key] !== undefined)[s.key];
    g.append(svg("circle", { cx: last[0], cy: last[1], r: 4.5, fill: s.color, stroke: SURF, "stroke-width": 2 }));
    ends.push({ y: last[1], x: last[0], v: lv, s });
  }
  // end values sit in the right margin, pushed apart so they never overlap each other or the lines
  ends.sort((a, b) => a.y - b.y);
  for (let i = 1; i < ends.length; i++) if (ends[i].y - ends[i - 1].y < 15) ends[i].y = ends[i - 1].y + 15;
  const floor = H - B - 4;                       // never down into the week labels: push the stack back up from the bottom
  if (ends.length && ends[ends.length - 1].y > floor) {
    ends[ends.length - 1].y = floor;
    for (let i = ends.length - 2; i >= 0; i--) if (ends[i + 1].y - ends[i].y < 15) ends[i].y = ends[i + 1].y - 15;
  }
  ends.forEach(e => g.append(svg("text", { x: W - R + 10, y: e.y + 4, "font-size": 12.5, fill: e.s.emph ? INK : INK2, "font-weight": e.s.emph ? 600 : 400 }, fmt(e.v))));
  // crosshair hover: one band per week
  const cross = svg("line", { x1: 0, x2: 0, y1: T, y2: H - B, stroke: INK2, "stroke-width": 1, opacity: 0 });
  g.append(cross);
  pts.forEach((r, i) => g.append(svg("rect", { x: X(i) - (W - L - R) / (pts.length - 1) / 2, y: T, width: (W - L - R) / (pts.length - 1), height: H - T - B, fill: "transparent",
    "data-tip": `${r.week}\n` + series.map(s => `${s.label}: ${r[s.key] === null || r[s.key] === undefined ? "-" : fmt(r[s.key])}`).join("\n"),
    onmouseenter: () => { cross.setAttribute("x1", X(i)); cross.setAttribute("x2", X(i)); cross.setAttribute("opacity", 0.5); }, onmouseleave: () => cross.setAttribute("opacity", 0) })));
  return el("div", {}, g, series.length > 1 ? el("div", { class: "legend" }, series.map(s => el("span", {}, el("i", { style: `background:${s.color}` }), s.label))) : null);
}
// columns: offered (wash) with sold (solid) in front, one axis
function volumeColumns(rows) {
  const pts = rows.filter(r => r.offered_kg || r.sold_kg);
  if (!pts.length) return el("p", { class: "muted" }, "Shows after the first week.");
  const max = niceMax(Math.max(...pts.map(r => r.offered_kg)));
  const W = 440, H = 190, L = 46, R = 10, T = 10, B = 24, band = (W - L - R) / pts.length, bw = Math.min(22, band * 0.32);
  const Y = (v) => T + (1 - v / max) * (H - T - B), y0 = Y(0);
  const g = svg("svg", { viewBox: `0 0 ${W} ${H}`, class: "chart", role: "img", "aria-label": "Coffee offered and sold by week" });
  for (let k = 0; k <= 3; k++) { const v = max * k / 3; g.append(svg("line", { x1: L, x2: W - R, y1: Y(v), y2: Y(v), stroke: GRID }), svg("text", { x: L - 8, y: Y(v) + 4, "text-anchor": "end", "font-size": 11, fill: MUTED }, compact(v))); }
  pts.forEach((r, i) => {
    const cx = L + band * i + band / 2;
    g.append(svg("g", { "data-tip": `${r.week}\n${kg(r.offered_kg)} offered\n${kg(r.sold_kg)} sold (${r.offered_kg ? Math.round(r.sold_kg / r.offered_kg * 100) : 0}%)\n${r.farmers} farmers` },
      svg("rect", { x: cx - band / 2, y: T, width: band, height: H - T - B, fill: "transparent" }),
      svg("path", { d: colPath(cx - bw - 1, y0, bw, y0 - Y(r.offered_kg)), fill: "#e9d9b4" }),
      svg("path", { d: colPath(cx + 1, y0, bw, y0 - Y(r.sold_kg)), fill: ACCENT }),
      svg("text", { x: cx, y: H - 6, "text-anchor": "middle", "font-size": 11, fill: MUTED }, r.week)));
  });
  const last = pts[pts.length - 1], lx = L + band * (pts.length - 1) + band / 2;
  if (last.sold_kg) g.append(svg("text", { x: lx + 1 + bw / 2, y: Y(last.sold_kg) - 6, "text-anchor": "middle", "font-size": 12, fill: INK, "font-weight": 600 }, compact(last.sold_kg)));
  return el("div", {}, g, el("div", { class: "legend" }, el("span", {}, el("i", { style: "background:#e9d9b4" }), "offered"), el("span", {}, el("i", { style: `background:${ACCENT}` }), "sold")));
}
// net result per week around zero (diverging: above = income covers costs)
// Dure's own books, week by week, as lines: what it earned, what its SMS cost, and the margin left. Plain words in the
// legend and a running total underneath, so it reads without a title that asks a question.
function netColumns(weeks, W = 1000) {
  const rows = weeks.filter(w => w.fees || w.sms);
  if (!rows.length) return el("p", { class: "muted" }, "Shows once deals have been invoiced.");
  const ext = niceMax(Math.max(1, ...rows.map(r => Math.abs(r.net))));
  const H = W > 700 ? 190 : 180, L = 62, R = 12, T = 10, B = 24, band = (W - L - R) / rows.length, bw = 22;
  const Y = (v) => T + (1 - (v + ext) / (2 * ext)) * (H - T - B), y0 = Y(0);
  const g = svg("svg", { viewBox: `0 0 ${W} ${H}`, class: "chart", role: "img", "aria-label": "Dure's weekly result: income minus SMS cost" });
  [-ext, 0, ext].forEach(v => g.append(svg("line", { x1: L, x2: W - R, y1: Y(v), y2: Y(v), stroke: v === 0 ? "#cfc5b1" : GRID }), svg("text", { x: L - 8, y: Y(v) + 4, "text-anchor": "end", "font-size": 11, fill: MUTED }, money(v))));
  rows.forEach((r, i) => {
    const cx = L + band * i + band / 2, h = Math.abs(y0 - Y(r.net));
    const d = r.net >= 0 ? colPath(cx - bw / 2, y0, bw, h) : `M${cx - bw / 2},${y0}V${y0 + h - 4}Q${cx - bw / 2},${y0 + h} ${cx - bw / 2 + 4},${y0 + h}H${cx + bw / 2 - 4}Q${cx + bw / 2},${y0 + h} ${cx + bw / 2},${y0 + h - 4}V${y0}Z`;
    g.append(svg("g", { "data-tip": `${r.week}\nincome ${money(r.fees + r.subscriptions)} (fees ${money(r.fees)})\nSMS ${r.sms} = ${money(r.sms_cost)}\nresult ${money(r.net)}` },
      svg("rect", { x: cx - band / 2, y: T, width: band, height: H - T - B, fill: "transparent" }),
      svg("path", { d, fill: r.net >= 0 ? "#3a8a4c" : WARM }),
      svg("text", { x: cx, y: H - 6, "text-anchor": "middle", "font-size": 11, fill: MUTED }, r.week)));
  });
  const net = rows.reduce((a, r) => a + r.net, 0);
  return el("div", {}, g, el("div", { class: "small muted" }, `Over ${rows.length} weeks: ${money(net)} after SMS costs. Hover a week for income and costs.`));
}
// heatmap: grade C share by village and week (sequential, one hue)
function qualityHeat(rows) {
  const vill = [...new Set(rows.map(r => r.village))].sort(), weeks = [...new Set(rows.map(r => r.week))].sort().slice(-6);
  if (!vill.length || !weeks.length) return el("p", { class: "muted" }, "Shows after the first intake checks.");
  const ramp = ["#fbf3ea", "#f2d6c4", "#e3ab8c", "#c97a57", "#a8452a"];
  const cell = (v) => v === null || v === undefined ? "#f6f1e7" : ramp[Math.min(4, Math.floor(v / 20))];
  const W = 1000, L = 170, cw = Math.min(120, (W - L) / weeks.length), ch = 28, H = vill.length * ch + 24;
  const g = svg("svg", { viewBox: `0 0 ${W} ${H}`, class: "chart", role: "img", "aria-label": "Share of grade C lots by village and week" });
  weeks.forEach((w, j) => g.append(svg("text", { x: L + j * cw + cw / 2, y: 12, "text-anchor": "middle", "font-size": 11.5, fill: MUTED }, w)));
  vill.forEach((v, i) => {
    g.append(svg("text", { x: L - 10, y: 20 + i * ch + 17, "text-anchor": "end", "font-size": 12.5, fill: INK2 }, v));
    weeks.forEach((w, j) => {
      const r = rows.find(x => x.village === v && x.week === w), val = r ? r.grade_C_pct : null;
      g.append(svg("g", { "data-tip": `${v}, ${w}\n` + (r ? `${val === null ? "no lots checked" : val + "% of checked lots were grade C"}\n${r.offers} offers, ${kg(r.kg)}${r.photo_C_pct !== null ? `\n${r.photo_C_pct}% of photos looked like C` : ""}` : "no offers") },
        svg("rect", { x: L + j * cw + 1, y: 20 + i * ch + 1, width: cw - 2, height: ch - 2, rx: 4, fill: cell(val) }),
        val !== null && val !== undefined ? svg("text", { x: L + j * cw + cw / 2, y: 20 + i * ch + 17, "text-anchor": "middle", "font-size": 11.5, fill: val >= 60 ? "#fff" : INK }, val + "%") : null));
    });
  });
  return el("div", {}, g, el("div", { class: "legend" }, el("span", {}, "grade C share"), ramp.map((c, k) => el("span", {}, el("i", { style: `background:${c}` }), `${k * 20}${k === 4 ? "+" : "-" + (k * 20 + 19)}%`))));
}

function weatherIcon(kind, night, size = 84) {
  const g = svg("svg", { viewBox: "0 0 120 120", width: size, height: size, role: "img", "aria-label": kind, class: size < 50 ? "still" : "" });
  if (kind === "sun") {
    if (night) g.append(svg("path", { d: "M74 30a34 34 0 1 0 18 52a28 28 0 1 1-18-52z", fill: "#f0d58a" }));
    else g.append(svg("g", { class: "sunrays" }, Array.from({ length: 8 }, (_, i) => svg("rect", { x: 57, y: 14, width: 6, height: 16, rx: 3, fill: "#f2b84b", transform: `rotate(${i * 45} 60 60)` }))),
      svg("circle", { cx: 60, cy: 60, r: 22, fill: "#f6c445" }));
  } else {
    if (kind === "cloud") g.append(svg("circle", { cx: 40, cy: 44, r: 16, fill: "#f6c445", opacity: night ? 0 : 1 }));
    g.append(svg("g", { class: "cloud" }, svg("path", { d: "M30 78a18 18 0 0 1 4-35a24 24 0 0 1 45-6a17 17 0 0 1 12 33z", fill: kind === "storm" ? "#8c979c" : "#d6dde0" })));
    if (kind === "rain" || kind === "storm") g.append(svg("g", {}, [42, 56, 70, 84].map(x => svg("line", { class: "drop", x1: x, x2: x - 4, y1: 84, y2: 96, stroke: "#2c4f57", "stroke-width": 3, "stroke-linecap": "round" }))));
    if (kind === "storm") g.append(svg("path", { class: "bolt", d: "M62 80l-8 16h8l-4 14l14-20h-8l6-10z", fill: "#f2b84b" }));
  }
  return g;
}
// the live weather map (Windy): shown only when the operator allowed the weather service on the Network page
// The map lives outside the page so the 4-second refresh never reloads it; it is laid over the page's slot.
let WXHOST = null;
function syncWx() {
  const slot = document.querySelector(".wx-slot");
  if (!slot || !ST || !ST.weather_widget) { if (WXHOST) WXHOST.style.display = "none"; return; }
  if (!WXHOST) { WXHOST = el("div", { class: "wxhost" }, windy()); document.body.append(WXHOST); }
  const r = slot.getBoundingClientRect();
  WXHOST.style.cssText = `display:block;position:absolute;left:${r.left + window.scrollX}px;top:${r.top + window.scrollY}px;width:${r.width}px;height:${r.height}px;z-index:5`;
}
window.addEventListener("resize", () => syncWx());
function windy() {
  const q = new URLSearchParams({ lat: ST.lat, lon: ST.lon, detailLat: ST.lat, detailLon: ST.lon, zoom: 8, level: "surface", overlay: "rain",
    product: "ecmwf", menu: "", message: "true", marker: "true", calendar: "now", pressure: "", type: "map", location: "coordinates",
    detail: "true", metricWind: "km/h", metricTemp: "°C", radarRange: "-1" });
  return el("iframe", { class: "windy", title: "Live weather map and forecast for the market (Windy.com)", loading: "lazy",
    src: "https://embed.windy.com/embed2.html?" + q.toString(), sandbox: "allow-scripts allow-same-origin allow-popups", referrerpolicy: "no-referrer" });
}
function weatherPanel(w) {
  if (ST.weather_widget) return el("section", { class: "panel wx" },
    el("div", { class: "row", style: "justify-content:space-between" }, el("b", {}, "Weather"), el("span", { class: "small muted" }, w && w.rain_soon ? "heavy rain likely within 48 h" : "live, Windy.com")),
    el("div", { class: "wx-slot" }), w && w.rain_soon ? el("div", { class: "wx-alert" }, "Heavy rain likely in the next 48 hours. Lots at risk get storage advice; Dure may suggest an express deal.") : null);
  if (!w) return panel("Weather", "", el("p", { class: "muted" }, ST.mode === "sim" ? "The forecast appears once the simulated clock runs." :
    "Turn on the weather service in Settings, Network, to see the forecast for the market."));
  const n = w.now, hours = (w.hours || []).slice(0, 24);
  // hourly temperature with rain chance underneath, like a phone weather card
  let hourly = null;
  if (hours.length > 3) {
    const W = 300, H = 110, tl = Math.min(...hours.map(h => h.temp)) - 1, th = Math.max(...hours.map(h => h.temp)) + 1;
    const X = (i) => 12 + i / (hours.length - 1) * (W - 24), Y = (t) => 18 + (1 - (t - tl) / (th - tl)) * 34;
    const line = hours.map((h, i) => `${X(i)},${Y(h.temp)}`).join(" ");
    hourly = svg("svg", { viewBox: `0 0 ${W} ${H}`, class: "chart", role: "img", "aria-label": "Temperature and rain chance, next 24 hours" },
      svg("path", { d: `M${X(0)},56 L${line.replace(/ /g, " L")} L${X(hours.length - 1)},56 Z`, fill: "#e4b64c", opacity: 0.18 }),
      svg("polyline", { points: line, fill: "none", stroke: "#c98a2b", "stroke-width": 2, "stroke-linejoin": "round" }),
      hours.map((h, i) => svg("g", { "data-tip": `${h.t}
${Math.round(h.temp)}°, rain ${h.rain}%` },
        svg("rect", { x: X(i) - 6, y: 0, width: 12, height: H, fill: "transparent" }),
        svg("rect", { x: X(i) - 3, y: 94 - h.rain / 100 * 28, width: 6, height: Math.max(1, h.rain / 100 * 28), rx: 2, fill: "#2c4f57", opacity: 0.3 + h.rain / 200 }),
        i % 6 === 0 ? svg("text", { x: X(i), y: Y(h.temp) - 7, "text-anchor": "middle", "font-size": 12, fill: INK }, Math.round(h.temp) + "°") : null,
        i % 6 === 0 ? svg("text", { x: X(i), y: H - 1, "text-anchor": "middle", "font-size": 11, fill: MUTED }, h.t) : null)));
  }
  return el("section", { class: "panel wx" },
    el("div", { class: "wx-top" }, weatherIcon(n.kind, n.night),
      el("div", {}, el("div", { class: "now" }, n.temp !== null && n.temp !== undefined ? Math.round(n.temp) + "°C" : ""),
        el("div", { class: "muted" }, cap(n.text) + (n.wind ? `, wind ${Math.round(n.wind)} km/h` : ""))),
      el("div", { class: "wx-where" }, el("b", {}, "Weather"), el("div", { class: "small muted" }, w.source === "simulated weather" ? "simulated" : "Letefoho, Ermera"))),
    w.rain_soon ? el("div", { class: "wx-alert" }, "Heavy rain likely in the next 48 hours. Lots at risk get storage advice; Dure may suggest an express deal.") : null,
    hourly,
    el("div", { class: "wdays" }, w.days.map(d => el("div", { class: "wday" + (d.rain_prob >= 60 ? " wet" : ""), "data-tip": `${d.date}
${Math.round(d.tmax)}° / ${Math.round(d.tmin)}°
rain chance ${d.rain_prob}%, ${d.rain_mm} mm` },
      el("b", {}, DAYS[(new Date(d.date).getDay() + 6) % 7]), weatherIcon(d.kind, false, 30), el("div", {}, `${Math.round(d.tmax)}° ${Math.round(d.tmin)}°`),
      el("div", { class: "small" }, d.rain_prob + "%")))));
}
function dots(stage) { return el("div", { class: "sdots", "aria-hidden": "true" }, Array.from({ length: 9 }, (_, i) => el("i", { class: i < stage ? "done" : i === stage ? "now" : "" }))); }

// ------------------------------------------------------------------ Today
function sayNow(h) {
  const cur = h.current || [], ph = h.calendar.phase;
  const pool = cur.find(d => d.kind === "pool");
  const live = cur.filter(d => d.kind !== "pool" && d.stage < 8);
  if (ST.paused) return "The market is paused.";
  if (live.length) {
    const d = live[0];
    const lines = { 2: `Buyers are bidding for ${kg(d.kg)} in ${d.label}.`, 3: `Buyers are confirming their awards in ${d.label}.`,
      4: `Farmers are deciding whether to sell at the prices from ${d.label}.`, 5: `Trucks are being booked for ${d.label}.`,
      6: `Pickup and intake check are under way for ${d.label}.`, 7: `${d.label} is waiting for payments.` };
    return lines[d.stage] || `${d.label}: ${d.stage_name}.`;
  }
  if (pool && (ph === "intake")) return `Farmers are offering coffee: ${kg(pool.kg)} from ${pool.farmers} farm${pool.farmers === 1 ? "" : "s"} so far.`;
  if (ph === "pre") return "The week opens at 06:00 on Monday, when farmers can start offering.";
  if (ph === "postponed") return "This week's auction was postponed. Offers stay in the pool for next week.";
  return "This week's market is closed. The next one opens on Monday.";
}
function brainPanel(b) {
  const row = (d, kind) => el("li", {}, el("b", {}, d.label), el("span", { class: "muted small" }, ` ${dayhm(d.created_at)}`),
    el("div", { class: "small" }, (d.reason || "").slice(0, 160)));
  return el("section", { class: "brain" },
    el("div", { class: "rail-head" }, el("h3", {}, "Dure Mind"),
      el("span", { class: "muted small" }, b.planner_ready ? `learned ${b.buyers_known} buyers from ${b.learned_deals} deals` : "learning: rules decide until 2 deals")),
    el("p", { class: "small muted" }, "Acts alone only on low-risk steps it is sure about; money, doubt and anything new come to you, with its reasons."),
    b.handed.length ? [el("h4", {}, `Handed to you (${b.handed.length})`), el("ul", {}, b.handed.slice(0, 3).map(d => row(d)))] : null,
    b.done.length ? [el("h4", {}, "Done on its own"), el("ul", {}, b.done.slice(0, 4).map(d => row(d)))] : null,
    b.trust.length ? [el("h4", {}, "How often you agreed"), el("ul", { class: "trust" }, b.trust.map(t => el("li", {},
      `${t.action}: ${t.approved} of last ${t.n} approved`)))] : null);
}
const PAGES_today = async function () {
  const [h, brain] = await Promise.all([api("/api/home"), api("/api/brain").catch(() => null)]);
  const cal = h.calendar, pool = h.pool;
  const tw = h.trends.weeks;
  const lastPrice = [...tw].reverse().find(w => w.avg_price);
  const cur = tw.length ? tw[tw.length - 1] : {};
  const kpis = el("div", { class: "stats" },
    statTile({ label: "Offered this week", value: kg(cur.offered_kg || 0), series: tw.map(w => w.offered_kg), fmt: kg, partial: true, rows: tw, key: "offered_kg", bars: true }),
    statTile({ label: "Farmers selling", value: n0(cur.farmers || 0), series: tw.map(w => w.farmers), fmt: n0, partial: true, rows: tw, key: "farmers" }),
    statTile({ label: "Price to farmers", value: lastPrice ? money(lastPrice.avg_price) : "-", series: tw.map(w => w.avg_price), fmt: money, rows: tw, key: "avg_price" }),
    statTile({ label: "Owed to farmers now", value: money(h.money.owed_farmers), note: h.money.owed_farmers > 0.005 ? "checked lots, not yet paid" : "nobody is waiting" }),
    statTile({ label: "Held in escrow", value: money(h.money.escrow), note: "buyers' money, not yet paid out" }));
  const left = el("div", { class: "page" },
    el("div", { class: "hero" }, el("div", { class: "when" }, `${longDate(cal.now)}, week ${cal.week.replace("W", "")}`),
      el("div", { class: "say" }, sayNow(h).replace(/(W\d+)-(\d+)/g, "$1\u2011$2"))), kpis,
    panel("This week", "", weekStrip(cal)),
    el("div", { class: "grid3" },
      el("div", { style: "grid-column: span 2" }, pool ? panel("This week's pool", "by the grade farmers or their photos gave", el("div", { class: "poolview" }, poolDonut(pool), poolLegend(pool)),
        el("h4", { class: "subh" }, "Offered against what buyers asked for"), supplyDemand(pool), planChips(pool.plan))
        : panel("Deals this week", "", dealCards(h.current.concat(h.recent)))),
      weatherPanel(h.weather)),
    el("div", { class: "grid2" },
      panel("Fair price today", "estimate per kg", priceBands(h.estimate), el("p", { class: "small muted" },
        h.estimate.learned ? `Price response to supply learned from this market (${h.estimate.elasticity}).` : "From past pool prices and buyers' survey answers. Hover a grade for the reasons.")),
      panel("Deals", "", dealCards(h.current.concat(h.recent)))),
    panel("Quality by village", "share of grade C at the intake check, last six weeks", qualityHeat(h.quality)),
    el("div", { class: "grid2" },
      panel("Price paid to farmers", "average per kg, against the reference price", lineChart(h.trends.weeks,
        [{ key: "avg_price", label: "paid to farmers", color: ACCENT, emph: true }, { key: "reference", label: "reference price", color: "#8a97ad" }], money, { label: "Average price by week" })),
      panel("Coffee offered and sold", "kg per week", volumeColumns(h.trends.weeks))),
    panel("Does Dure pay for itself?", "Dure's fees and subscriptions minus SMS cost, per week", netColumns(h.economics)));
  const rail = el("aside", { class: "rail" },
    el("div", { class: "rail-head" }, el("h3", {}, "Needs you"), el("span", { class: "muted small" }, h.tasks.length ? `${ST.tasks} waiting` : "")),
    h.tasks.length ? h.tasks.map(t => taskCard(t, true)) : el("div", { class: "empty-rail" }, "Nothing waits for you. Dure will put decisions here."),
    ST.tasks > h.tasks.length ? el("a", { href: "#/overview/tasks", onclick: (e) => { e.preventDefault(); openTasks(); } }, `See all ${ST.tasks}`) : null,
    brain ? brainPanel(brain) : null,
    h.alerts.length ? el("div", { id: "alerts" }, el("h3", {}, "Alerts"), el("div", { class: "stack" }, h.alerts.slice(0, 6).map(a => alertRow(a, false))),
      el("button", { class: "ghost small", onclick: () => act(() => api("/api/alerts/seen", {}), "Cleared") }, "Mark all as seen")) : null,
    el("div", {}, el("h3", {}, "What Dure did"), journal(h.journal)));
  return el("div", { class: "cols" }, left, rail);
};
function poolSplit(pool) {
  const tot = ["A", "B", "C"].reduce((a, g) => a + (pool.supply[g] || 0), 0);
  if (!tot) return el("p", { class: "muted" }, "No coffee offered yet this week.");
  return el("div", { class: "stack", style: "margin-bottom:14px" }, el("div", { class: "small muted" }, `${kg(tot)} in the pool, by the grade farmers or their photos gave`),
    segBar(["A", "B", "C"].map(g => ({ label: "Grade " + g, v: pool.supply[g] || 0, color: GC[g], dark: g === "B" })), tot, "kg"));
}
function kpi(v, l) { return el("div", { class: "kpi" }, el("div", { class: "fig" }, v), el("div", { class: "lab" }, term(l))); }
function planChips(plan) {
  if (!plan || !plan.books) return null;
  return el("div", { class: "stack", style: "margin-top:10px" }, el("div", { class: "small muted" }, "If the auction opened now, Dure would sell:"),
    el("div", { class: "row" }, Object.entries(plan.books).map(([b, p]) => el("span", { class: "tag " + (p.open ? "good" : ""), title: p.reason },
      `${BOOKNAME(b)}: ${p.open ? kg(p.kg || p.supply_kg) : "joins the mixed lot"}`))));
}
function dealCards(list) {
  if (!list.length) return el("p", { class: "muted" }, "No deals yet this week.");
  return el("div", { class: "stack" }, list.slice(0, 5).map(d => el("button", { class: "dcard", onclick: () => go("deals", d.id) },
    el("div", { class: "l" }, el("span", {}, d.label), el("span", { class: "small muted" }, d.stage_name)), dots(d.stage),
    el("div", { class: "small muted" }, `${kg(d.kg)} from ${d.farmers} farms${d.avg_price ? `, ${money(d.avg_price)}/kg` : ""}${d.issues ? `, ${d.issues} decision(s) waiting` : ""}`))));
}
function peopleCounts(p) {
  return el("div", { class: "facts" }, [["farmer", "farmers"], ["buyer", "buyers"], ["driver", "drivers"]].map(([k, l]) =>
    el("a", { class: "fact", href: "#/registry/" + k }, el("div", { class: "fig" }, p[k] || 0), el("div", { class: "lab" }, l))));
}
const ACTION_WORDS = {
  open_main_auction: "Opened the weekly auction", express_auction: "Started an express auction", send_storage_advice: "Sent storage advice",
  send_vote_reminder: "Reminded farmers to answer", stale_price_alert: "Flagged an old reference price", postpone_week: "Postponed the auction",
  auto_book_truck: "Booked a truck", retender_truck: "Tendered a truck again", early_auction: "Opened the auction early",
  pay_farmers: "Prepared farmer payments", pay_drivers: "Prepared driver payments", refund_buyer: "Prepared a refund",
  buyer_not_prepaid: "Flagged a buyer who has not paid", verify_farmer: "Asked you to check a new farmer", accept_below_reserve: "Held a low price for you",
  award_truck_over_cap: "Held a truck price over budget", review_competition: "Flagged a competition concern", resolve_dispute: "Passed a dispute to you",
  apply_quality_penalty: "Passed a quality penalty to you", no_action: "Saw nothing to do",
};
// the first sentence carries the decision; the rest (how to carry it out) is on hover
const firstSentence = (s) => {      // sentences until there is enough to know what was decided
  const parts = String(s || "").split(/(?<=[.!?])\s+/); let out = "";
  for (const p of parts) { out += (out ? " " : "") + p; if (out.length >= 48) break; }
  return out;
};
function journal(rows) {
  if (!rows.length) return el("p", { class: "muted" }, "Dure's decisions and reasons will appear here.");
  // the same decision repeated in a row (one refund per buyer) is one line that opens to the list
  const groups = [];
  for (const r of rows) {
    const g = groups[groups.length - 1];
    if (g && g.action === r.action && g.verdict === r.verdict) g.items.push(r); else groups.push({ action: r.action, verdict: r.verdict, source: r.source, items: [r] });
  }
  const head = (g, n) => el("div", { class: "what" }, (ACTION_WORDS[g.action] || cap(g.action)) + (n > 1 ? ` ×${n}` : ""),
    tag(g.verdict === "approve" ? "asked you" : g.verdict === "auto" ? "done" : g.verdict === "notify" ? "done, told you" : g.verdict, g.verdict),
    g.source === "brain" ? tag("AI brain", "notify") : null);
  return el("div", { class: "journal" }, groups.map(g => {
    const r = g.items[0];
    if (g.items.length === 1) return el("div", { class: "jrow" }, el("div", { class: "tm" }, dayhm(r.created_at)),
      el("div", {}, head(g, 1), el("div", { class: "why", title: r.reason }, firstSentence(r.reason))));
    return el("div", { class: "jrow" }, el("div", { class: "tm" }, dayhm(r.created_at)),
      el("details", {}, el("summary", {}, head(g, g.items.length)),
        g.items.map(x => el("div", { class: "why jsub", title: x.reason }, el("span", { class: "muted small" }, dayhm(x.created_at) + " "), firstSentence(x.reason)))));
  }));
}
async function openTasks() {
  const t = await api("/api/tasks");
  drawer(el("div", { class: "stack" }, el("h2", {}, "Decisions waiting for you"),
    t.open.length ? t.open.map(x => taskCard(x)) : el("p", { class: "muted" }, "Nothing waits for you."),
    el("h3", { style: "margin-top:16px" }, "Decided recently"),
    table([{ h: "When", k: r => r.created_at, f: r => dayhm(r.created_at) }, { h: "Decision", f: r => r.title }, { h: "Result", f: r => tag(r.status, r.status === "approved" ? "good" : "") },
      { h: "By", f: r => r.resolved_by || "" }, { h: "Why", wrap: 1, f: r => r.reason }], t.done)));
}

// ------------------------------------------------------------------ drawer (person, tasks)
function drawer(content, onclose) {
  closeDrawer();
  const scrim = el("div", { class: "scrim", onclick: () => closeDrawer() });
  // the close button is an X on a bar of its own above the content, so it never sits on top of a heading or a chat header
  const x = svg("svg", { viewBox: "0 0 20 20", width: 18, height: 18, "aria-hidden": "true", fill: "none", stroke: "currentColor", "stroke-width": 2, "stroke-linecap": "round" },
    svg("path", { d: "M5 5l10 10M15 5L5 15" }));
  const d = el("aside", { class: "drawer" + (content.classList && content.classList.contains("person") ? " wide" : ""), role: "dialog", "aria-modal": "true" },
    el("div", { class: "dbar" }, el("button", { type: "button", class: "xbtn", onclick: () => closeDrawer(), "aria-label": "Close", title: "Close (Esc)" }, x)), content);
  d._onclose = onclose;
  document.body.append(scrim, d);
  document.documentElement.classList.add("has-drawer");       // the page behind does not scroll while a drawer is open
  // focus a form's first field, else the close button: never the first action button (a person's drawer opened with
  // focus on "Deactivate", one Enter away from its dialog)
  (content.querySelector && content.querySelector("form input:not([type=hidden]), form select, form textarea") ||
    d.querySelector(".xbtn") || d).focus?.({ preventScroll: true });
}
function closeDrawer() {
  document.querySelectorAll(".drawer").forEach(d => { if (d._onclose) d._onclose(); d.remove(); });
  document.querySelectorAll(".scrim").forEach(s => s.remove());
  document.documentElement.classList.remove("has-drawer");
}
document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeDrawer(); });

// ------------------------------------------------------------------ Deals
const STAGES = ["Pooling", "Products", "Bidding", "Buyers confirm", "Farmers decide", "Trucks", "Pickup & check", "Payment", "Closed"];
// the week list on the left can be folded, as a whole or one week at a time; both are remembered in this browser
const DEALS_RAIL = "dure-deals-rail", DEALS_WEEKS = "dure-deals-weeks";
const dealsPref = (k, d) => { try { const v = localStorage.getItem(k); return v === null ? d : JSON.parse(v); } catch (e) { return d; } };
const dealsPrefSet = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) { } };
async function PAGES_deals(args) {
  const weeks = await api("/api/deals");
  const folded = new Set(dealsPref(DEALS_WEEKS, []));
  let railOff = dealsPref(DEALS_RAIL, false) === true;
  const all = weeks.flatMap(w => w.deals);
  let id = args[0] || (all.find(d => d.stage < 8) || all[0] || {}).id;
  // a tab on the border between the list and the deal: it slides the list away to the left and back
  const railBtn = el("button", { class: "dl-tab", "aria-controls": "deal-weeks", onclick: () => {
    railOff = !railOff; layout.classList.toggle("rail-off", railOff); dealsPrefSet(DEALS_RAIL, railOff); railState(); } }, dkIcon("list"));
  const railState = () => {
    railBtn.title = railOff ? "Show the week list" : "Hide the week list to give the deal more room";
    railBtn.setAttribute("aria-label", railBtn.title); railBtn.setAttribute("aria-expanded", String(!railOff));
  };
  railState();
  const list = el("nav", { class: "deal-list", id: "deal-weeks", "aria-label": "deals by week" }, weeks.filter(w => w.deals.length).map(w => el("div", { class: "wk" + (folded.has(w.week) ? " folded" : "") },
    el("button", { class: "wkh", "aria-expanded": String(!folded.has(w.week)), title: "Fold or unfold this week", onclick: (e) => {
      const box = e.currentTarget.parentElement, off = !box.classList.contains("folded");
      box.classList.toggle("folded", off); e.currentTarget.setAttribute("aria-expanded", String(!off));
      off ? folded.add(w.week) : folded.delete(w.week); dealsPrefSet(DEALS_WEEKS, [...folded]);
    } }, el("i", { class: "chev", "aria-hidden": "true" }), `Week ${w.week.replace("W", "")}`, el("span", { class: "small muted wkn" }, `${w.deals.length} deal${w.deals.length > 1 ? "s" : ""}`)),
    w.deals.map(d => el("button", { class: "dcard", "aria-current": String(String(d.id) === String(id)), onclick: () => go("deals", d.id) },
      el("div", { class: "l" }, el("span", {}, d.kind === "pool" ? "Pool (forming)" : d.label + (d.kind === "express" ? " express" : "")),
        el("span", { class: "small muted" }, d.stage_name)), dots(d.stage),
      el("div", { class: "small muted" }, `${kg(d.kg)}, ${d.farmers} farms${d.buyers ? `, ${d.buyers} buyers` : ""}${d.issues ? `, ${d.issues} waiting` : ""}`))))));
  if (!id) return el("div", { class: "panel" }, el("p", {}, "No deals yet. The first pool forms when the week opens on Monday."));
  const d = await api("/api/deals/" + id);
  const planned = d.summary.status === "planned";
  const view = dealView(d, args[1] || (planned ? "plan" : "summary"));
  if (planned && (args[1] || "plan") === "plan") view.append(await planEditor(d.summary.id));
  const rail = el("div", { class: "deal-rail" }, list, el("div", { class: "dl-tabwrap" }, railBtn));
  const layout = el("div", { class: "deals-layout" + (railOff ? " rail-off" : "") }, rail, view);
  return layout;
}
function stepper(stage, open) {
  const TAB = { Pooling: "lots", Products: "summary", Bidding: "bids", "Buyers confirm": "money", "Farmers decide": "lots", Trucks: "trucks", "Pickup & check": "check", Payment: "money", Closed: "summary" };
  return el("div", { class: "stepper" }, STAGES.map((s, i) => {
    const cls = "step " + (i < stage ? "done" : i === stage ? "now" : "");
    return open && TAB[s] && i <= stage ? el("button", { class: cls, title: `Open ${s.toLowerCase()}`, onclick: () => open(TAB[s]) }, s) : el("div", { class: cls }, s);
  }));
}
// ------------------------------------------------------------------ auction plan review
// Dure proposes the products (one ring per auction), their kg and opening prices. The operator moves kg between a
// grade product and the mixed lot (the total never changes), sets opening prices inside the allowed band, and approves.
const BOOKNAME = (b) => b === "blended" ? "Mixed lot" : b.startsWith("contract-") ? "Grade " + b.slice(-1) + " · fixed buyers" : "Grade " + b.slice(-1);

// one square per sack (shared by the Overview pool card and the Deals plan review): solid = offered, hatched = asked for,
// dashed = coffee nobody asked for. `unit` is the kg one square stands for.
function sackUnit(top) { return [50, 100, 200, 500, 1000].find(u => top / u <= 40) || 2000; }
function sackSq(c, kind, f) { return el("i", { class: "sq " + kind, style: `--c:${c}` + (f < 1 ? `;width:${Math.max(3, Math.round(f * 13))}px` : "") }); }
function sackRun(c, kind, kgv, unit) {
  const n = kgv / unit, w = Math.floor(n + 1e-9), f = n - w;
  return [...Array.from({ length: w }, () => sackSq(c, kind, 1)), f > 0.08 ? sackSq(c, kind, f) : null];
}
function sackLine(cls, tip, kids) { return el("div", { class: "sqs " + cls, "data-tip": tip }, kids); }

function planRing(book, mix, kgv, size = 132, slices = null) {
  const sm = size < 100, c = size / 2, R = size / 2 - (sm ? 3 : 6), r = R - (sm ? 10 : 18), tot = Object.values(mix).reduce((a, v) => a + v, 0) || 1;
  const g = svg("svg", { viewBox: `0 0 ${size} ${size}`, width: size, height: size, class: "ring" });
  g.append(svg("circle", { cx: c, cy: c, r: (R + r) / 2, fill: "none", stroke: GRID, "stroke-width": R - r }));
  let a0 = -Math.PI / 2;
  const P = (t, rad) => `${c + rad * Math.cos(t)} ${c + rad * Math.sin(t)}`;
  const arc = (a, b, fill, op, tl) => svg("path", { d: `M${P(a, R)}A${R} ${R} 0 ${b - a > Math.PI ? 1 : 0} 1 ${P(b, R)}L${P(b, r)}A${r} ${r} 0 ${b - a > Math.PI ? 1 : 0} 0 ${P(a, r)}Z`, fill, opacity: op }, tl);
  const full = (stroke, tl) => svg("circle", { cx: c, cy: c, r: (R + r) / 2, fill: "none", stroke, "stroke-width": R - r }, tl);
  if (slices && slices.length) {
    // one slice per seller (farmer), its arc by kg; neighbours of one colour are told apart by a gap and a lighter shade
    const st = slices.reduce((t, x) => t + x.kg, 0) || 1, gap = slices.length > 1 ? Math.min(0.045, 0.5 / slices.length) : 0;
    slices.forEach((x, i) => {
      const sw = x.kg / st * Math.PI * 2, tl = svg("title", {}, x.t);
      g.append(slices.length === 1 ? full(x.c, tl) : arc(a0, a0 + sw - Math.min(gap, sw * 0.6), x.c, i % 2 ? .72 : 1, tl));
      a0 += sw;
    });
  } else {
    for (const k of ["A", "B", "C"]) {
      const v = mix[k] || 0; if (!v) continue;
      const sw = v / tot * Math.PI * 2, tl = svg("title", {}, `Grade ${k}: ${kg(v)} (${Math.round(v / tot * 100)}%)`);
      g.append(sw >= Math.PI * 2 - 0.01 ? full(GC[k], tl) : arc(a0, a0 + sw - 0.03, GC[k], 1, tl));
      a0 += sw;
    }
  }
  g.append(svg("text", { x: c, y: c + (sm ? 5 : 4), "text-anchor": "middle", "font-size": sm ? 14 : 21, "font-weight": 700, fill: INK }, compact(kgv)),
    sm ? null : svg("text", { x: c, y: c + 21, "text-anchor": "middle", "font-size": 12.5, fill: MUTED }, "kg"));
  return g;
}
function bandSlider(st, onset, compact_) {
  // the opening price on a band: green = Dure's recommended range (a little under fair), marks for Dure and fair
  const lo = +(st.fair * 0.6).toFixed(2), hi = +(st.fair * 1.1).toFixed(2), pct = (v) => ((v - lo) / (hi - lo) * 100).toFixed(1) + "%";
  const inp = el("input", { type: "range", min: lo, max: hi, step: 0.01, value: st.price, "aria-label": "opening price" });
  const out = el("b", { class: "pv" }, money(st.price));
  inp.oninput = () => { out.textContent = money(+inp.value); };
  inp.onchange = () => onset(+inp.value);
  return el("div", { class: "band" },
    el("div", { class: "bandrow" }, el("span", { class: "muted small" }, "Opening price"), out),
    el("div", { class: "track" },
      el("i", { class: "ok", style: `left:${pct(st.fair * 0.94)};width:calc(${pct(st.fair)} - ${pct(st.fair * 0.94)})` }),
      el("i", { class: "mk fair", style: `left:${pct(st.fair)}`, title: "fair price " + money(st.fair) }),
      st.aiPrice !== undefined ? el("i", { class: "mk ai", style: `left:${pct(st.aiPrice)}`, title: "Dure's suggestion " + money(st.aiPrice) }) : null, inp),
    compact_ ? el("div", { class: "bandrow small muted" }, el("span", {}, `fair ${money(st.fair)}`), st.aiPrice !== undefined ? el("span", {}, `Dure ${money(st.aiPrice)}`) : null)
      : el("div", { class: "bandrow small muted" }, el("span", {}, money(lo)), el("span", {}, `fair ${money(st.fair)}`), el("span", {}, money(hi))));
}
async function planEditor(aid) {
  const holder = el("div", { class: "plan" });
  let v = await api(`/api/deals/${aid}/plan`);
  const ai = {}; for (const [b, st] of Object.entries(v.start)) ai[b] = st.set_by ? undefined : st.price;
  let focusKey = null;
  const save = async (targets, starts, reset) => {
    const y = window.scrollY;
    try { v = await api(`/api/deals/${aid}/plan`, { targets, starts, reset: !!reset }); draw(); window.scrollTo(0, y); } catch (e) { toast(e.message, true); }
  };
  const MIXC = "#6b7a74", GR = ["A", "B", "C"];
  function draw() {
    // One picture: coffee of each grade (left) flows into the auction products (right). The handles move the boundary
    // between a grade's own pool and the mixed lot; ribbons, rings and numbers follow while dragging. The total never changes.
    const mv = v.movable, minK = v.min_book_kg;
    const spotKg = GR.reduce((t, g) => t + (mv[g] || 0), 0);
    const ownNow = () => Object.fromEntries(GR.map(g => [g, (v.grades[g] || {}).own || 0]));
    const contracts = Object.keys(v.orders || {}).map(g => "contract-" + g).sort();
    const bkOf = (b) => v.books[b] || { kg: 0, mix: {}, lots: 0 };
    const names = [...contracts, ...GR.filter(g => mv[g] > 0 || v.books["grade-" + g]).map(g => "grade-" + g), "blended"];
    const stuck = GR.reduce((t, g) => t + (mv[g] > 0 && mv[g] < minK ? mv[g] : 0), 0);      // grades too small to ever have a pool
    // what the pools would hold if a handle were let go here (the same sums the server does on release)
    const after = (change) => {
      const own = ownNow(), o = { ...own };
      if (change.grade) o[change.grade] = change.kg >= minK ? Math.min(change.kg, mv[change.grade]) : 0;
      else {
        const inb = Object.fromEntries(GR.map(g => [g, (mv[g] || 0) - own[g]])), cur = GR.reduce((t, g) => t + inb[g], 0);
        const want = Math.max(0, Math.min(spotKg, change.blended)), d = cur - want, ownT = GR.reduce((t, g) => t + own[g], 0);
        if (d > 0 && cur > 0) {
          const give = Object.fromEntries(GR.map(g => [g, d * inb[g] / cur]));
          let ok = GR.filter(g => own[g] + give[g] >= minK);
          if (!ok.length) { const top = GR.reduce((a, g) => inb[g] > inb[a] ? g : a, "A"), amt = Math.min(d, inb[top]); GR.forEach(g => { give[g] = g === top ? amt : 0; }); ok = own[top] + amt >= minK ? [top] : []; }
          else if (ok.length < GR.length) { const lost = GR.filter(g => !ok.includes(g)).reduce((t, g) => t + give[g], 0), room = Object.fromEntries(ok.map(g => [g, Math.max(0, inb[g] - give[g])])), rt = ok.reduce((t, g) => t + room[g], 0) || 1; ok.forEach(g => { give[g] += Math.min(room[g], lost * room[g] / rt); }); }
          GR.forEach(g => { o[g] = own[g] + (ok.includes(g) ? give[g] : 0); });
        }
        else if (d < 0 && ownT > 0) GR.forEach(g => { o[g] = own[g] * (1 + d / ownT); });
        GR.forEach(g => { if (o[g] < minK) o[g] = 0; });
      }
      return o;
    };
    const cOf = (g) => contracts.reduce((t, b) => t + ((bkOf(b).mix || {})[g] || 0), 0);
    const srcTot = Object.fromEntries(GR.map(g => [g, cOf(g) + (mv[g] || 0)]));
    const total = GR.reduce((t, g) => t + srcTot[g], 0) || 1;
    const fitOf = (b) => {
      const bk = v.books[b] || { kg: 0 }, st = v.start[b] || {}, pl = v.plan[b] || {}, dem = st.demand_kg || pl.demand_kg || 0;
      if (!bk.kg) return null;
      const ratio = dem ? bk.kg / dem : null;
      return !dem ? ["no demand", "warn"] : ratio > 1.3 ? ["weak demand", "warn"] : ratio < 0.7 ? ["strong demand", "good"] : ["balanced demand", "good"];
    };

    // ---- the flow: each grade's coffee (left) runs into the auction products (right); the sliders in the cards below move it ----
    const W = 1240, H = 290, TOP = 30, GAP = 10, XS = 190, BW = 22, XD = 840, DW = 22;
    const n = names.length, s = (H - (n - 1) * GAP) / total;
    const srcs = GR.filter(g => srcTot[g] > 0), offY = ((n - 1) - (srcs.length - 1)) * GAP / 2;
    const fl = svg("svg", { viewBox: `0 0 ${W} ${TOP + H + 46}`, class: "flow", role: "img", "aria-label": "Where each grade's coffee goes" });
    const refs = {}; let hl = null;
    const text = (x, y, t, o = {}) => svg("text", { x, y, "text-anchor": o.a || "start", "font-size": o.s || 14, "font-weight": o.w || 400, fill: o.c || INK }, t);
    // labels pushed apart so two small blocks never print over each other
    const spread = (items) => { let last = -1e9; return items.map(it => { const y = Math.max(it.y, last + 38); last = y; return { ...it, y }; }); };
    const spot = v.spot_lots || [];
    // which farmers' lots sit in each pool, by the rule the server uses (best reputation first); null = as saved
    const place = (o) => {
      const own = {}, rest = [];
      GR.forEach(g => {
        const ls = spot.filter(l => l.g === g); let cum = 0;
        ls.forEach(l => {
          const take = o === null ? l.pool === "grade" : (o[g] >= minK && (cum + l.kg <= o[g] * 1.05 || cum === 0));
          if (take) { (own[g] = own[g] || []).push(l); cum += l.kg; } else rest.push(l);
        });
      });
      return { own, rest };
    };
    const segsOf = (ls) => {        // one slice per farmer and grade
      const m = new Map();
      ls.forEach(l => { const k = l.farmer + l.g; const e = m.get(k) || { kg: 0, g: l.g, name: l.name }; e.kg += l.kg; m.set(k, e); });
      return [...m.values()].map(e => ({ kg: e.kg, c: GC[e.g], t: `${e.name || "Farmer"}, grade ${e.g}: ${kg(e.kg)}` }));
    };
    const sum = (ls) => ls.reduce((t, l) => t + l.kg, 0);

    const build = (pl) => {
      const o = Object.fromEntries(GR.map(g => [g, sum(pl.own[g] || [])]));
      const inb = Object.fromEntries(GR.map(g => [g, Math.max(0, (mv[g] || 0) - o[g])]));
      const dk = (b) => b.startsWith("contract-") ? (bkOf(b).kg || 0) : b === "blended" ? GR.reduce((t, g) => t + inb[g], 0) : o[b.slice(-1)];
      const live = names.filter(b => dk(b) > 0);      // a pool with no coffee leaves the picture; its card below keeps the slider
      const dY = {}; let y = TOP; live.forEach(b => { dY[b] = y; y += Math.max(dk(b) * s, 2) + GAP; });
      const sY = {}; y = TOP + offY; srcs.forEach(g => { sY[g] = y; y += srcTot[g] * s + GAP; });
      const edges = [];
      GR.forEach(g => {
        contracts.forEach(b => { const a = (bkOf(b).mix || {})[g] || 0; if (a > 0) edges.push({ g, b, kg: a }); });
        if (o[g] > 0) edges.push({ g, b: "grade-" + g, kg: o[g] });
        if (inb[g] > 0) edges.push({ g, b: "blended", kg: inb[g] });
      });
      const sc = { ...sY }, dc = { ...dY }, out = [];
      const ribs = edges.map(e => {
        const y0 = sc[e.g], y1 = dc[e.b], h = e.kg * s; sc[e.g] += h; dc[e.b] += h;
        const xa = XS + BW, xb = XD, xm = (xa + xb) / 2;
        return svg("path", { d: `M${xa} ${y0}C${xm} ${y0} ${xm} ${y1} ${xb} ${y1}L${xb} ${y1 + h}C${xm} ${y1 + h} ${xm} ${y0 + h} ${xa} ${y0 + h}Z`, fill: GC[e.g], class: "rib" + (hl === e.b ? " on" : ""), "data-to": e.b },
          svg("title", {}, `Grade ${e.g} to ${BOOKNAME(e.b)}: ${kg(e.kg)}`));
      });
      out.push(text(XS + BW, 16, "Coffee on offer", { a: "end", s: 12.5, c: MUTED, w: 600 }), text(XD, 16, "Auction products", { s: 12.5, c: MUTED, w: 600 }), ...ribs);
      spread(srcs.map(g => ({ g, y: sY[g] + srcTot[g] * s / 2 - 17 }))).forEach(({ g, y: ly }) => {
        out.push(svg("rect", { x: XS, y: sY[g], width: BW, height: Math.max(2, srcTot[g] * s), rx: 4, fill: GC[g] }),
          text(XS - 12, ly + 14, "Grade " + g, { a: "end", s: 15, w: 700 }), text(XS - 12, ly + 32, kg(srcTot[g]), { a: "end", s: 13, c: MUTED }));
        // white seams between fixed orders / own pool / mixed lot on the bar
        [cOf(g), cOf(g) + o[g]].forEach((c, i) => { if (c > 0 && c < srcTot[g] && (i === 0 ? (o[g] > 0 || inb[g] > 0) : inb[g] > 0 && o[g] > 0)) out.push(svg("rect", { x: XS, y: sY[g] + c * s - 1, width: BW, height: 2, fill: "#fff" })); });
      });
      spread(live.map(b => ({ b, y: dY[b] + Math.max(dk(b) * s, 18) / 2 - 17 }))).forEach(({ b, y: ly }) => {
        const k = dk(b), g = b.startsWith("grade-") || b.startsWith("contract-") ? b.slice(-1) : null, fit = fitOf(b);
        out.push(svg("rect", { x: XD, y: dY[b], width: DW, height: Math.max(2, k * s), rx: 4, fill: g ? GC[g] : MIXC, opacity: b.startsWith("contract-") ? .55 : 1 }));
        const sub = b.startsWith("contract-") ? "fixed orders, not auctioned" : b === "blended" && stuck ? `incl. ${kg(stuck)} too small for its own pool` : fit ? fit[0] : "";
        out.push(svg("text", { x: XD + DW + 14, y: ly + 14, "font-size": 15, "font-weight": 700, fill: INK }, BOOKNAME(b), svg("tspan", { dx: 8, "font-weight": 400, fill: MUTED }, kg(k))),
          text(XD + DW + 14, ly + 32, sub, { s: 13, c: fit && fit[1] === "warn" ? "#a8611a" : fit ? "#2f7a43" : MUTED }));
      });
      return { out, o, inb };
    };
    // the cards below follow the sliders: rings split by farmer, kg, offered bar
    const paint = (change) => {
      const o0 = change ? after(change) : null, pl = place(o0), b = build(pl), o = b.o, inb = b.inb;
      fl.replaceChildren(...b.out);
      const upd = (nm, ls, mix, k) => { const r = refs[nm]; if (!r) return; r.ring.replaceChildren(planRing(nm, mix, k, 76, segsOf(ls)));
        if (r.meta) r.meta.textContent = new Set(ls.map(l => l.farmer)).size + " sellers" + (r.metaExtra || "");
        if (r.vol && document.activeElement !== r.vol.r) { r.vol.r.value = k; r.vol.out.textContent = kg(k); }
        if (r.bar) { r.bar.fill.style.width = Math.max(k ? 2 : 0, k / maxKg * 100) + "%"; r.bar.num.textContent = kg(k); } };
      GR.forEach(g => upd("grade-" + g, pl.own[g] || [], o[g] ? { [g]: o[g] } : {}, o[g]));
      upd("blended", pl.rest, inb, GR.reduce((t, g) => t + inb[g], 0));
    };
    const setHl = (b) => { hl = b; fl.querySelectorAll(".rib").forEach(r => r.classList.toggle("on", !!b && r.dataset.to === b)); fl.classList.toggle("hl", !!b); };

    // ---- price board: one small card per auctioned product ----
    const pools = names.filter(b => !b.startsWith("contract-"));
    const maxKg = Math.max(1, ...pools.map(b => Math.max((v.books[b] || {}).kg || 0, (v.start[b] || {}).demand_kg || (v.plan[b] || {}).demand_kg || 0)));
    const card = (b) => {
      const bk = v.books[b] || { kg: 0, mix: {}, lots: 0 }, st = v.start[b] || {}, pl = v.plan[b] || {};
      st.aiPrice = ai[b];
      const g = b.startsWith("grade-") ? b.slice(-1) : null, col = g ? GC[g] : MIXC, dem = st.demand_kg || pl.demand_kg || 0, fit = fitOf(b);
      const pl0 = place(null), ls0 = g ? (pl0.own[g] || []) : pl0.rest;
      const rw = el("div", { class: "ringw" }, planRing(b, bk.mix, bk.kg, 76, segsOf(ls0))); refs[b] = { ring: rw };
      const bar = (cls, label, k) => {
        const fill = el("i", { class: cls, style: `width:${Math.max(k ? 2 : 0, k / maxKg * 100)}%;--c:${col}` }), num = el("b", { class: "small" }, kg(k));
        if (cls === "off") refs[b].bar = { fill, num };
        return el("div", { class: "dbr" }, el("span", { class: "small muted" }, label), el("div", { class: "dtrack" }, fill), num);
      };
      const volCtl = () => {
        const max = g ? (mv[g] || 0) : spotKg, min = g ? 0 : stuck;
        if (g ? max < minK : max - min <= 0) return null;
        const cur = g ? ownNow()[g] : bk.kg, r = el("input", { type: "range", min, max, step: 10, value: cur, "aria-label": `kg in ${BOOKNAME(b)}`, "data-k": "vol-" + b }), out = el("b", {}, kg(cur));
        r.oninput = () => { const x = +r.value; out.textContent = kg(x) + (g && x > 0 && x < minK ? " (joins mixed)" : ""); paint(g ? { grade: g, kg: x } : { blended: x }); };
        r.onchange = () => { focusKey = "vol-" + b; save({ [b]: +r.value }, {}); };
        refs[b].vol = { r, out };
        return el("div", { class: "band" }, el("div", { class: "bandrow" }, el("span", { class: "muted small" }, "In this pool"), out), r);
      };
      const why = bk.kg ? [...new Set([pl.reason, st.why].filter(Boolean).join("; ").split("; "))].join("; ") : "";
      const fc = st.ai ? `Likely sold: about ${kg(Math.min(st.ai.sold_kg, bk.kg))}, farmers get ${money(st.ai.p10)}-${money(st.ai.p90)} per kg (${st.ai.bidders} bidders).` : "";
      return el("section", { class: "pc" + (bk.kg ? "" : " empty"), style: `--c:${col}`, onmouseenter: () => setHl(b), onmouseleave: () => setHl(null) },
        el("div", { class: "pch" }, rw, el("div", {}, el("h4", {}, BOOKNAME(b)), (() => { refs[b].metaExtra = bk.kg && st.buyers ? `, ${st.buyers} buyer${st.buyers === 1 ? "" : "s"} asked` : "";
          const m = el("div", { class: "small muted" }, bk.kg ? new Set(ls0.map(l => l.farmer)).size + " sellers" + refs[b].metaExtra : "empty"); refs[b].meta = m; return m; })())),
        !bk.kg ? [el("p", { class: "small muted pcn" }, b === "blended" ? "Every grade has its own pool, so nothing is mixed."
          : (mv[g] || 0) < minK ? `Grade ${g} has only ${kg(mv[g] || 0)}. A pool needs ${kg(minK)}, so it stays in the mixed lot.` : "Empty. Add coffee with the slider."), volCtl()]
          : [el("div", { class: "dbars" }, bar("off", "offered", bk.kg), bar("ask", "asked", dem)),
            fit ? el("div", {}, tag(fit[0], fit[1])) : null, volCtl(),
            st.fair ? bandSlider(st, (p) => save({}, { [b]: p }), true) : el("p", { class: "small muted" }, "No price estimate yet."),
            fc ? el("div", { class: "small muted" }, fc) : st.fair ? el("div", { class: "small muted" }, "Opening price from the rules: Dure Mind forecasts after 2 deals of history.") : null,
            why ? el("details", { class: "whyd" }, el("summary", {}, "Why"), el("div", { class: "small" }, why)) : null]);
    };
    const fixedCard = (b) => {
      const g = b.slice(-1), bk = bkOf(b), o = (v.orders || {})[g] || { kg: 0, n: 0 }, col = GC[g];
      const avail = (bk.kg || 0) + (mv[g] || 0), max = Math.min(o.kg, avail), cur = bk.kg || 0;
      const ring = planRing(b, bk.mix || {}, bk.kg, 64, []);
      const rw = el("div", { class: "ringw" }, ring);
      const fill = (k, tot) => el("div", { class: "fxbar" }, el("div", { class: "dtrack" }, el("i", { class: "off", style: `width:${tot ? Math.min(100, k / tot * 100) : 0}%;--c:${col}` })),
        el("div", { class: "small muted" }, `${kg(k)} filled of ${kg(tot)} ordered`));
      const ctl = max > 0 ? (() => { const r = el("input", { type: "range", min: 0, max, step: 10, value: Math.min(cur, max), "aria-label": `kg for the fixed buyers of grade ${g}`, "data-k": "vol-" + b }), out = el("b", {}, kg(cur));
        r.oninput = () => { out.textContent = kg(+r.value); };
        r.onchange = () => { focusKey = "vol-" + b; save({ [b]: +r.value }, {}); };
        return el("div", { class: "band" }, el("div", { class: "bandrow" }, el("span", { class: "muted small" }, "Fill the order with"), out), r); })() : null;
      return el("section", { class: "pc fx" + (bk.kg ? "" : " empty"), style: `--c:${col}` },
        el("div", { class: "pch" }, rw, el("div", {}, el("h4", {}, `Fixed buyers, ${g}`), el("div", { class: "small muted" }, `${nOf(o.n, "standing order")}`))),
        fill(cur, o.kg), ctl,
        cur < o.kg ? el("div", { class: "small muted" }, "The rest of this grade goes to the open auction.") : null);
    };
    const cards = [...pools.map(card), ...contracts.map(fixedCard)];
    paint(null);
    const reqs = table([{ h: "Buyer", f: r => r.buyer }, { h: "Grade", f: r => gdot(r.grade || "any") }, { h: "Kg", num: 1, f: r => n0(r.kg) },
      { h: "Up to", num: 1, f: r => r.price ? money(r.price) : "open" }, { h: "Their words", wrap: 1, f: r => r.text || "" }], v.requests, { empty: "No buyer answered the survey." });
    const done = v.approved_by;
    holder.replaceChildren(
      el("div", { class: "planbar" },
        el("div", {}, el("h3", {}, `Auction plan: ${names.length} product${names.length === 1 ? "" : "s"}, ${kg(v.total_kg)}`),
          el("div", { class: "small muted" }, done ? `Approved by ${v.approved_by}. Bidding opens ${dayhm(v.opens_at)}.`
            : `Dure's proposal${v.edited ? `, changed by ${v.edited.by}` : ""}. Adjust if needed and approve before ${dayhm(v.opens_at)}; otherwise bidding opens with this plan.`)),
        el("div", { class: "row" }, done ? tag("approved", "good") : [
          v.edited ? el("button", { class: "ghost", title: "Products and opening prices as Dure first proposed them", onclick: () => save({}, {}, true) }, "Back to Dure's proposal") : null,
          el("button", { class: "primary", onclick: () => act(() => api(`/api/deals/${aid}/plan/approve`, {}), "Plan approved", () => render(false)) }, "Approve plan")])),
      v.brain ? el("div", { class: "pconf " + v.brain.level }, el("b", {}, `Dure's confidence: ${v.brain.level}. `), v.brain.reasons.join("; ") + ".") : null,
      el("section", { class: "pflow" }, el("div", { class: "pfh" }, el("h3", {}, "Where the coffee goes"), el("span", { class: "small muted" }, "Move coffee between pools with the sliders below.")), fl),
      el("div", { class: "pboard" }, cards, el("div", { class: "preq" }, panel("What buyers asked for", "this week's survey answers", reqs))));
    if (focusKey) { const f = holder.querySelector(`[data-k="${focusKey}"]`); if (f) f.focus(); focusKey = null; }
  }
  draw();
  return holder;
}

function dealView(d, tab) {
  const s = d.summary;
  const isPool = s.kind === "pool";
  const tabs = isPool ? [["summary", "Pool"], ["lots", "Offers"]] :
    [...(s.status === "planned" ? [["plan", "Plan review"]] : []), ["summary", "Summary"], ["lots", "Lots"], ["bids", "Bids"], ["trucks", "Trucks"], ["check", "Intake check"], ["money", "Money"], ["journal", "Why"]];
  const body = { plan: () => null, summary: dealSummary, lots: dealLots, bids: dealBids, money: dealMoney, trucks: dealTrucks, check: dealCheck, journal: dealJournal }[tab] || dealSummary;
  return el("div", { class: "page" },
    el("div", { class: "hero dhero" }, el("div", { class: "dt" }, el("div", { class: "when" }, `Week ${s.week.replace("W", "")}${s.kind === "express" ? ", express deal" : ""}`),
      el("div", { class: "say" }, isPool ? "This week's pool" : `Deal ${s.label}`)),
      el("div", { class: "kpis" }, kpi(kg(s.kg), "offered"), kpi(n0(s.farmers), "farms"),
        isPool ? kpi(n0(s.buyers), "buyers answered the survey") : [kpi(kg(s.sold_kg), "sold"), kpi(s.avg_price ? money(s.avg_price) + "/kg" : "-", "average price"),
          kpi(money(s.value), "sale value"), kpi(n0(s.bidders), "buyers bid")])),
    stepper(s.stage, isPool ? null : (t) => go("deals", s.id, t)),
    el("div", { class: "tabs", role: "tablist" }, tabs.map(([k, l]) => el("button", { role: "tab", "aria-selected": String(k === tab), onclick: () => go("deals", s.id, k) }, l))),
    body(d));
}
// ---- the week's pool (before the auction): the Overview's sack squares, with who is behind the numbers ----
const nOf = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;
function poolBoard(d) {
  const lots = d.lots || [], G = ["A", "B", "C"];
  const farms = (g) => new Set(lots.filter(l => l.prelim_grade === g).map(l => l.farmer_id)).size;
  const dm = (g) => d.demand[g] || {}, any = dm("any");
  const askedAll = G.reduce((t, g) => t + (dm(g).kg || 0), 0) + (any.kg || 0);
  const buyersAll = new Set((d.demand_rows || []).filter(r => r.kg > 0).map(r => r.buyer)).size;
  const top = Math.max(1, any.kg || 0, ...G.flatMap(g => [d.supply[g] || 0, dm(g).kg || 0])), unit = sackUnit(top);
  const need = d.min_auction_kg, have = d.kg;
  const fit = (o, k) => !o ? null : !k ? ["no demand", "warn"] : o / k > 1.3 ? ["weak demand", "warn"] : o / k < 0.7 ? ["strong demand", "good"] : ["balanced demand", "good"];
  const row = (cls, c, kind, kgv, label) => el("div", { class: "plr" }, sackLine(cls, label, sackRun(c, kind, kgv, unit)), el("div", { class: "plv small" }, label));
  const grades = G.map(g => {
    const o = d.supply[g] || 0, k = dm(g).kg || 0, f = fit(o, k), c = GC[g];
    return el("div", { class: "pgrade" },
      el("div", { class: "pgh" }, gdot(g), el("b", {}, "Grade " + g), f ? tag(f[0], f[1]) : null),
      row("off", c, "off", o, o ? el("span", {}, el("b", {}, kg(o)), ` · ${nOf(farms(g), "farm")}`) : el("span", { class: "muted" }, "none offered")),
      row("ask", c, "ask", k, k ? el("span", {}, el("b", {}, kg(k)), ` · ${nOf(dm(g).buyers || 0, "buyer")}`, dm(g).top_price ? el("span", { class: "muted" }, `, up to ${money(dm(g).top_price)}`) : null) : el("span", { class: "muted" }, "nobody asked")));
  });
  if (any.kg) grades.push(el("div", { class: "pgrade anyg" },
    el("div", { class: "pgh" }, gdot("any"), el("b", {}, "Any grade"), el("span", { class: "muted small" }, "filled from what is left over")),
    row("ask", GC.any, "ask", any.kg, el("span", {}, el("b", {}, kg(any.kg)), ` · ${nOf(any.buyers || 0, "buyer")}`, any.top_price ? el("span", { class: "muted" }, `, up to ${money(any.top_price)}`) : null))));
  return el("section", { class: "card pboard2" },
    el("div", { class: "ch" }, el("h3", {}, "Pool against demand"), el("span", { class: "muted small" }, `${kg(have)} from ${nOf(d.farmers, "farm")} · asked ${kg(askedAll)} by ${nOf(buyersAll, "buyer")}`)),
    need ? el("div", { class: "pneed" + (have >= need ? " ok" : "") }, el("div", { class: "pnt" }, el("i", { style: `width:${Math.min(100, have / need * 100)}%` })),
      el("span", { class: "small" }, have >= need ? `Enough to open the auction (needs ${kg(need)})` : `${kg(need - have)} more to open the auction (needs ${kg(need)})`)) : null,
    el("div", { class: "grows" }, grades),
    el("div", { class: "legend small" }, el("span", {}, el("i", { class: "sw off" }), "offered by farmers"), el("span", {}, el("i", { class: "sw ask" }), "asked for by buyers"),
      el("span", { class: "muted" }, `One square = ${unit} kg`)));
}
function poolBuyers(d) {
  const by = new Map();
  (d.demand_rows || []).filter(r => r.kg > 0).forEach(r => { const e = by.get(r.buyer) || { buyer: r.buyer, rows: [], kg: 0 }; e.rows.push(r); e.kg += r.kg; by.set(r.buyer, e); });
  const list = [...by.values()].sort((a, b) => b.kg - a.kg), tot = list.reduce((t, e) => t + e.kg, 0);
  const mx = Math.max(1, ...list.map(e => e.kg));
  return el("section", { class: "card" },
    el("div", { class: "ch" }, el("h3", {}, "Who is asking"), el("span", { class: "muted small" }, list.length ? `${nOf(list.length, "buyer")}, ${kg(tot)}` : "")),
    list.length ? el("div", { class: "wk-asks" }, list.map(e => el("div", { class: "wk-ask" },
      el("div", { class: "wk-askn" }, el("b", {}, e.buyer), el("span", { class: "small muted" }, kg(e.kg))),
      el("div", { class: "wk-askbar", style: `width:${e.kg / mx * 100}%` }, e.rows.map(r => el("i", { style: `flex:${r.kg};background:${GC[r.grade] || GC.any}`, "data-tip": `${r.grade && r.grade !== "any" ? "Grade " + r.grade : "Any grade"}\n${kg(r.kg)}${r.price ? ", up to " + money(r.price) : ", any price"}` + (r.text ? `\n"${r.text}"` : "") }))),
      el("div", { class: "small muted" }, e.rows.map(r => `${r.grade && r.grade !== "any" ? r.grade : "any"} ${compact(r.kg)} kg${r.price ? " ≤ " + money(r.price) : ""}`).join(" · "),
        e.rows.some(r => /same as last/i.test(r.text || "")) ? " · same as last week" : "")))) :
      el("p", { class: "muted small" }, "No answers yet. Buyers get the survey when intake opens, and a reminder partway through."));
}
function poolPreview(d) {
  const lots = d.lots || [], plan = d.plan && d.plan.books;
  if (!plan) return null;
  const farmsOf = (gs) => new Set(lots.filter(l => gs.includes(l.prelim_grade)).map(l => l.farmer_id)).size;
  const folded = Object.entries(plan).filter(([b, p]) => b.startsWith("grade-") && !p.open).map(([b]) => b.slice(-1));
  const tiles = Object.entries(plan).filter(([b, p]) => !(b.startsWith("grade-") && !p.open)).map(([b, p]) => {
    const g = b.startsWith("grade-") || b.startsWith("contract-") ? b.slice(-1) : null, k = p.kg || p.supply_kg || 0;
    const sellers = b === "blended" ? farmsOf(folded) : b.startsWith("grade-") ? farmsOf([g]) : 0;
    return el("div", { class: "ptile", style: `--c:${g ? GC[g] : "#6b7a74"}` },
      el("div", { class: "small muted" }, BOOKNAME(b)), el("div", { class: "wk-ptk" }, kg(k)),
      el("div", { class: "small muted" }, b.startsWith("contract-") ? "fixed orders" : `${nOf(sellers, "farm")}` + (p.buyers ? ` · ${nOf(p.buyers, "buyer")} asked` : "")),
      b === "blended" && folded.length ? el("div", { class: "small muted" }, `incl. grade ${folded.join(", ")} (too little for its own pool)`) : null);
  });
  return el("section", { class: "card" }, el("div", { class: "ch" }, el("h3", {}, "If the auction opened now"), el("span", { class: "muted small" }, "what Dure would sell, nothing is saved")),
    el("div", { class: "ptiles" }, tiles));
}
function poolTimeline(d) {
  const t = d.times, st = (a, b, c) => el("div", { class: "wk-pst" }, el("b", {}, a), el("span", { class: "small muted" }, b), el("span", { class: "small" }, c));
  return el("section", { class: "card" }, el("div", { class: "wk-ptl" },
    st("Sealed bids", "one per buyer", `until ${dayhm(t.round1_close)}`), el("i", { class: "wk-arr" }, "›"),
    st("Last call", "what is left, first come first served", `until ${dayhm(t.round2_close)}`), el("i", { class: "wk-arr" }, "›"),
    st("Farmers decide", "no penalty for saying no", `by ${dayhm(t.vote_close)}`)));
}
function dealSummary(d) {
  if (d.summary.kind === "pool") {
    return el("div", { class: "page" },
      el("div", { class: "grid2" }, poolBoard(d), poolBuyers(d)), poolPreview(d), poolTimeline(d));
  }
  const books = Object.entries(d.books);
  return el("div", { class: "page" },
    books.length ? panel("Who sold, in what order, to whom", "every farmer of a product is paid its pool price, whichever buyer took the share", dealTurns(d)) : null,
    panel("Products and prices", "one open pool per grade, plus fixed orders", productsTable(d)),
    el("div", { class: "grid2" },
      panel("Farmers' answers", "", segBar([{ label: "sold", v: (d.votes.yes || 0) + (d.votes.sold || 0), color: "#3a8a4c" }, { label: "deciding", v: d.votes.priced || 0, color: "#d0951c", dark: true },
        { label: "said no", v: d.votes.no || 0, color: "#9c4a28" }, { label: "no buyer", v: d.votes.unsold || 0, color: "#ddd4c2", dark: true }], 0, "lots"),
        el("div", { class: "small muted", style: "margin-top:8px" }, "Farmers who say no keep their coffee, with no penalty. Unanswered prices count as no.")),
      // what came in, then where all of it went: farmers, drivers, Dure's fee, refunds and what is still held add up to it
      panel("Money", `invoiced ${money(d.money.invoiced)}`, el("div", { class: "facts" }, fact(money(d.money.in), "received from buyers"),
        fact(money(d.money.out.payout_farmer), "paid to farmers"), fact(money(d.money.out.payout_driver), "paid to drivers"), fact(money(d.money.out.fee), "Dure fee"),
        fact(money((d.money.out.refund || 0) + (d.money.out.forfeit || 0)), (d.money.out.forfeit || 0) > 0.004 ? "refunds and deposits" : "refunded to buyers"),
        fact(money(d.money.escrow), "still held")),
        // buyers prepay the estimate before pickup; what the intake check finds can only lower it, so a refund is normal
        (d.money.refund_why || []).length && (d.money.out.refund || 0) > 0.004 ? el("div", { class: "small muted", style: "margin-top:8px" },
          "Refunded because: " + d.money.refund_why.join("; ") + ".") : null)),
    books.length ? null : el("p", { class: "muted" }, "No products."));
}
function signedPct(v) { const r = Math.round(v * 100); return (r > 0 ? "+" : r < 0 ? "−" : "") + Math.abs(r) + "%"; }
const ACCOUNT = (a, names) => a === "escrow" ? "Escrow" : a === "dure:fees" ? "Dure" : names || a;
function fact(v, l) { return el("div", { class: "fact" }, el("div", { class: "fig" }, v), el("div", { class: "lab" }, l)); }
function productChart(d) {
  const rows = Object.entries(d.books).map(([b, x]) => ({ b, supply: x.supply_kg, demand: (x.plan || {}).demand_kg || 0, clear: x.clearing, reserve: x.reserve,
    bids: x.bids, reason: (x.plan || {}).reason, low: x.low, high: x.high, contract: x.contract }));
  return el("div", { class: "stack" }, rows.map(r => {
    const top = r.bids.length ? Math.max(...r.bids.map(b => b.price)) : null;
    return el("div", { class: "stack", style: "gap:4px;padding-bottom:8px;border-bottom:1px solid #efe8da" },
      el("div", { class: "row", style: "justify-content:space-between" }, el("b", {}, r.b === "blended" ? "Mixed lot (all grades)" : BOOKNAME(r.b)),
        el("span", { class: "num" }, r.clear ? `farmers paid ${money(r.clear)}/kg` : top ? `best bid ${money(top)}` : r.contract ? "" : "no bids")),
      el("div", { class: "small muted" }, r.contract ? `${kg(r.supply)} for fixed orders` :
        `${kg(r.supply)} offered, ${r.demand ? kg(r.demand) + " asked for" : "no survey demand"}, ${new Set(r.bids.map(b => b.buyer_id)).size} bidder(s)` +
        (r.low && r.high && r.high > r.low ? `, bids taken ${money(r.low)} to ${money(r.high)}` : "") + (r.reserve ? `, minimum price ${money(r.reserve)}` : "")));
  }));
}
// one table instead of two lists: what was offered and asked, who bid, and what the farmers got
function productsTable(d) {
  const rows = Object.entries(d.books).map(([b, x]) => ({ b, ...x, ask: (x.plan || {}).demand_kg || 0, nb: new Set((x.bids || []).map(r => r.buyer_id)).size }));
  if (!rows.length) return el("p", { class: "muted" }, "No products.");
  return table([{ h: "Product", f: r => BOOKNAME(r.b) }, { h: "Offered", num: 1, f: r => kg(r.supply_kg) },
    { h: "Asked", num: 1, f: r => r.contract ? "fixed" : r.ask ? kg(r.ask) : "-" }, { h: "Bidders", num: 1, f: r => r.contract ? "-" : r.nb },
    { h: "Farmers paid", num: 1, f: r => r.clearing ? money(r.clearing) + "/kg" : "-" },
    { h: "Sold", num: 1, f: r => r.sold_kg !== null && r.sold_kg !== undefined ? Math.round(r.sold_kg / (r.supply_kg || 1) * 100) + "%" : "-" },
    { h: "vs minimum", num: 1, f: r => r.reserve && r.clearing ? signedPct(r.clearing / r.reserve - 1) : "-" },
    { h: "Top buyer", num: 1, f: r => r.top_share ? Math.round(r.top_share * 100) + "%" : "-" }], rows);
}
function bestExecution(d) {
  const rows = Object.entries(d.books).filter(([, x]) => x.clearing);
  if (!rows.length) return el("p", { class: "muted" }, "Prices appear when bidding closes.");
  return table([{ h: "Product", f: ([b]) => BOOKNAME(b) }, { h: "Farmers paid", num: 1, f: ([, x]) => money(x.clearing) },
    { h: "Sold", num: 1, f: ([, x]) => x.sold_kg !== null && x.sold_kg !== undefined ? Math.round(x.sold_kg / (x.supply_kg || 1) * 100) + "%" : "-" },
    { h: "vs minimum price", num: 1, f: ([, x]) => x.reserve ? signedPct(x.clearing / x.reserve - 1) : "-" },
    { h: "Top buyer", num: 1, f: ([, x]) => x.top_share ? Math.round(x.top_share * 100) + "%" : "-" }], rows);
}
function lotsTable(lots, withPhoto) {
  return table([
    { h: "Lot", k: l => l.code, f: l => el("span", {}, l.code, carriedTag(l)) }, { h: "Farmer", f: l => l.farmer }, { h: "Rep.", num: 1, f: l => repMini(l.rep) }, { h: "Village", f: l => l.village || "" }, { h: "Kg", num: 1, f: l => n0(l.kg) },
    { h: "Farmer said", f: l => gdot(l.stated_grade) }, { h: "Photo", f: l => l.photo_grade ? el("span", {}, gdot(l.photo_grade), " ", Math.round((l.photo_conf || 0) * 100) + "%") : withPhoto ? photoButton(l.code) : "-" },
    { h: "Checked", f: l => gdot(l.final_grade) }, { h: "Asks", num: 1, f: l => l.ask_price ? money(l.ask_price) : "any" },
    { h: "Price", num: 1, f: l => l.offered_price ? money(l.offered_price) : "-" }, { h: "Status", f: l => el("span", {}, tag(words(l.status), { yes: "good", settled: "good", no: "", rejected: "bad", unsold: "warn" }[l.status]), unsoldNote(l)) },
  ], lots, { max: 560, click: l => l.farmer_id && openPerson(l.farmer_id) });
}
// why a lot found no buyer, in a few words next to its status (the full reason on hover)
function unsoldNote(l) {
  const why = l.unsold_reason || "";
  if (l.status !== "unsold" || !why) return null;
  const short = /^No buyer bid/.test(why) ? "no bids" : /Only .* was left/.test(why) ? "too big for what was left" : "pool filled first";
  return el("span", { class: "small muted", title: why }, " " + short);
}
// reputation as a short bar and the number; gold from the fixed-order level (70) up
function repMini(r, kind) {
  if (r === null || r === undefined) return "-";
  const v = Math.max(0, Math.min(100, Math.round(r)));
  return el("span", { class: "repmini" + (kind ? " " + kind : v >= 70 ? " hi" : v < 40 ? " lo" : ""), title: `Reputation ${v} of 100` }, el("i", {}, el("b", { style: `width:${v}%` })), String(v));
}
function photoButton(code) {
  const inp = el("input", { type: "file", accept: "image/jpeg,image/png,image/webp", class: "hidden", onchange: async () => {
    const f = inp.files[0]; if (!f) return;
    if (f.size > 8 * 1024 * 1024) { toast("The photo is larger than 8 MB.", true); return; }
    const data = await new Promise(r => { const fr = new FileReader(); fr.onload = () => r(fr.result); fr.readAsDataURL(f); });
    const res = await act(() => api(`/api/lots/${code}/photo`, { data }));
    if (res) toast(res.kind === "graded" ? `Photo: grade ${res.grade} (${Math.round(res.conf * 100)}%)` : `Photo not graded: ${res.reason}`, res.kind !== "graded");
  } });
  return el("span", { onclick: (e) => e.stopPropagation() }, el("button", { class: "ghost small", onclick: () => inp.click() }, "Add photo"), inp);
}
// coffee that found no buyer last cycle and was moved to this pool on the farmer's NEXT: marked wherever lots are listed
function carriedTag(l) {
  return l.carried_from ? el("span", { class: "tag carried", title: `Unsold last cycle as ${l.carried_from}. The farmer sent NEXT, so it stands one turn ahead in the line this time. It can be moved once only.` }, "Carried over") : null;
}
function dealLots(d) {
  const c = d.lots.filter(l => l.carried_from), kgc = c.reduce((a, l) => a + (l.kg || 0), 0);
  return el("div", { class: "stack" },
    c.length ? el("p", { class: "carrynote" }, tag("Carried over", "carried"),
      ` ${n0(kgc)} kg in ${c.length} offer${c.length > 1 ? "s" : ""} came from the last cycle (unsold, moved on by the farmer); the other ${n0(d.lots.reduce((a, l) => a + (l.kg || 0), 0) - kgc)} kg is new this cycle.`) : null,
    lotsTable(d.lots, true));
}
function dealBids(d) {
  return el("div", { class: "page" }, Object.entries(d.books).map(([b, x]) => panel(BOOKNAME(b),
    x.contract ? `${kg(x.supply_kg)} for fixed orders` : `${kg(x.supply_kg)} offered${x.clearing ? `, farmers paid ${money(x.clearing)}/kg (each buyer pays its own bid)` : ""}`,
    sortTable([{ h: "Kind", k: r => r.round, f: r => r.round === 1 ? "sealed bid" : "last call" }, { h: "Buyer", k: r => r.buyer, f: r => r.buyer }, { h: "Price", num: 1, k: r => r.price, f: r => money(r.price) },
      { h: "Kg", num: 1, k: r => r.kg, f: r => n0(r.kg) }, { h: "Time", k: r => r.created_at, f: r => dayhm(r.created_at) }], x.bids,
      { id: "bids-" + b, sort: { h: "Price", dir: "desc" }, empty: "No bids.", click: r => r.buyer_id && openPerson(r.buyer_id) }))),
    panel("Awards", "", sortTable([{ h: "Buyer", k: a => a.buyer, f: a => a.buyer }, { h: "Product", k: a => a.book, f: a => a.book }, { h: "Kg", num: 1, k: a => a.kg, f: a => n0(a.kg) },
      { h: "Price", num: 1, k: a => a.price, f: a => money(a.price) },
      { h: "Confirmed", k: a => a.dropped ? 0 : a.confirmed ? 2 : 1, f: a => a.dropped ? tag("dropped", "bad") : a.confirmed ? tag("yes", "good") : tag("waiting", "warn") }], d.allocations,
      { id: "awards", click: a => openPerson(a.buyer_id) })),
    el("p", { class: "small muted" }, "Tap a bid or an award to open that buyer's messages."));
}
function dealMoney(d) {
  const m = d.money;
  return el("div", { class: "page" },
    panel("Buyers' invoices", "goods + freight + Dure fee; farmers pay nothing", table([
      { h: "Buyer", f: i => i.buyer }, { h: "Kg", num: 1, f: i => n0(i.kg) }, { h: "Goods", num: 1, f: i => money(i.goods) }, { h: "Freight", num: 1, f: i => money(i.freight) },
      { h: "Fee", num: 1, f: i => money(i.fee) }, { h: "Total", num: 1, f: i => el("b", {}, money(i.total)) }, { h: "Received", num: 1, f: i => money(i.received) },
      { h: "Balance", num: 1, f: i => money(i.balance) }, { h: "", f: i => tag(i.final ? i.status : i.status + " (estimate)", { settled: "good", prepaid: "good", unpaid: "bad", "refund due": "warn" }[i.status]) },
      { h: "", f: i => i.balance > 0.009 ? receiptForm(d.summary.id, i) : null }], m.invoices, { empty: "Invoices appear when buyers confirm their awards." })),
    panel("Where the money went", "", moneyFlow(m)));
}
function receiptForm(dealId, inv) {
  const amt = el("input", { type: "number", step: "0.01", min: "0.01", value: inv.balance.toFixed(2), style: "width:110px" });
  return el("form", { class: "row", onsubmit: (e) => { e.preventDefault();
    if (confirm(`Record ${money(+amt.value)} received from ${inv.buyer}? Only record money that is in Dure's account.`))
      act(() => api(`/api/deals/${dealId}/receipt`, { buyer_id: inv.buyer_id, amount: +amt.value, method: "bank transfer" }), "Payment recorded"); } },
    amt, el("button", { type: "submit" }, "Record payment"));
}
function moneyFlow(m) {
  // one thin bar of everything the buyers paid in, split by where it went, with the amounts beside it
  const outs = [["Farmers", m.out.payout_farmer, "#3a8a4c"], ["Drivers", m.out.payout_driver, "#2b4a80"], ["Dure fee taken", m.out.fee, "#d9a73e"],
    ["Refunds", m.out.refund, "#8592a8"], ["Deposit to farmers", m.out.forfeit, "#b3401f"], ["Still held", Math.max(0, m.escrow), "#dfe5ee"]].filter(r => r[1] > 0.004);
  if (!m.in) return el("p", { class: "muted" }, "No money has come in for this deal yet.");
  const tot = m.in;
  return el("div", { class: "mflow" },
    el("div", { class: "mf-head" }, el("span", {}, "Received from buyers ", el("b", {}, money(tot))),
      el("span", { class: "muted" }, `invoiced ${money(m.invoiced || 0)}`)),
    el("div", { class: "mf-bar" }, outs.map(([l, v, c]) => el("i", { style: `width:${Math.max(0.6, v / tot * 100)}%;background:${c}`, title: `${l}: ${money(v)}` }))),
    el("div", { class: "mf-leg" }, outs.map(([l, v, c]) => el("span", {}, el("i", { style: `background:${c}` }), l, el("b", {}, money(v)),
      el("em", {}, Math.round(v / tot * 100) + "%")))));
}
// ------------------------------------------------------------------ the turns line: who sold, in what order, to whom
// Every product's sale is a line of shares (the day's turn size, last sack partly filled). Everyone's first share
// comes before anyone's second; a poor record waits at the back of a turn. The dashboard draws that line two ways:
// the turn grid (Overview: a column per farmer, a row per turn) and the turn rings (Deals: a slice per farmer, a ring
// per turn). In both, colour is the buyer who took the share, a dashed outline a share whose turn did not come,
// grey stripes coffee moved to the next pool, red stripes a farmer's NO.
const TV = { buyers: ["#1d3461", "#3f8fa3", "#d39a2f", "#9a4b6e", "#5e8c55", "#c4693f", "#7d8bb0", "#6b4f9e", "#2f7d6d", "#a3743c", "#c25b7a", "#4c5a6e"], soft: "var(--tv-soft)", out: "var(--tv-out)",
  ink: "var(--ink)", ink2: "var(--ink2)", muted: "var(--muted)", red: "#a8452a" };
const SOLD_ST = ["yes", "picked", "inspected", "settled"];
const BOOK_ORDER = ["grade-A", "grade-B", "grade-C", "blended"];
const BOOK_TITLE = (b) => b === "blended" ? "Mixed lot" : "Grade " + b.slice(-1);
const initials = (n) => (n || "?").split(/\s+/).slice(0, 2).map(x => x[0]).join("").toUpperCase();

// While buyers are still bidding the deal has no result yet. The server sends what the sealed bids would buy if bidding
// closed now (d.provisional); the same line is drawn from it, with the sold shares taken from the front of the line.
function provisionalDeal(d) {
  if (!d || !d.provisional) return d;
  const allocations = [...d.allocations], books = { ...d.books };
  for (const [b, rows] of Object.entries(d.provisional)) {
    const kgs = rows.reduce((s, r) => s + r.kg, 0), val = rows.reduce((s, r) => s + r.kg * r.price, 0);
    for (const r of rows) allocations.push({ book: b, buyer: r.buyer, buyer_id: r.buyer_id, kg: r.kg, price: r.price, dropped: 0 });
    books[b] = { ...books[b], clearing: kgs ? val / kgs : null, line: null };
  }
  return { ...d, allocations, books, preview: true };
}
function turnModel(d, book) {
  const b = d.books[book] || {}, price = b.clearing || 0, lots = d.lots.filter(l => l.book === book);
  const farm = new Map();
  for (const l of lots) {
    const f = farm.get(l.farmer_id) || { id: l.farmer_id, name: l.farmer, rep: l.rep || 0, ask: l.ask_price, kg: 0, sold: 0, carried: 0, no: 0, carryIn: false };
    f.kg += l.kg;
    if (SOLD_ST.includes(l.status)) f.sold += l.kg; else if (l.status === "carried") f.carried += l.kg; else if (l.status === "no") f.no += l.kg;
    if (l.carried_from) f.carryIn = true;
    farm.set(l.farmer_id, f);
  }
  const allocs = d.allocations.filter(a => a.book === book && !a.dropped && a.kg > 0).sort((p, q) => q.price - p.price);
  const sold = allocs.reduce((s, a) => s + a.kg, 0);
  const fs = [...farm.values()];
  const floor = Math.min(...fs.filter(f => f.ask).map(f => f.ask), price || 99);
  const tierOf = new Map(((b.line) || []).map(x => [x[0], x[3]]));     // 0 newcomer, 1 proven, 2 proven with a poor record
  for (const f of fs) {
    const t = tierOf.has(f.id) ? tierOf.get(f.id) : (f.rep < 60 ? 2 : 1);
    f.poor = t === 2; f.fresh = t === 0; f.key = [t, f.ask || floor, -f.rep, f.name];
  }
  // the line Dure stored when it priced the product; for older deals it is rebuilt from the lots
  let unit = b.unit, line = b.line;
  if (!line) {
    const elig = fs.filter(f => !f.ask || f.ask <= price);
    unit = Math.min(50, Math.max(25, Math.floor(sold / Math.max(1, elig.length) / 25) * 25)) || 50;
    line = [];
    for (const f of elig) { const n = Math.max(1, Math.round(f.kg / unit)); for (let k = 0; k < n; k++) line.push([f.id, k + 1 - (f.carryIn ? 1 : 0), f.kg / n]); }
    const kf = Object.fromEntries(fs.map(f => [f.id, f.key]));
    line.sort((p, q) => p[1] - q[1] || cmpKey(kf[p[0]], kf[q[0]]));
  }
  if (d.preview) {                  // not decided yet: the shares at the front of the line, up to what buyers would take (+10%), count as sold
    for (const f of fs) { f.sold = 0; f.no = 0; f.carried = 0; }
    let cum = 0;
    for (const [fid, , skg] of line) { if (farm.has(fid) && cum + skg <= sold * 1.1 + 1e-6) { farm.get(fid).sold += skg; cum += skg; } }
  }
  // farmers whose minimum the price did not meet stand outside the line, one share each, so they still show
  const inLine = new Set(line.map(x => x[0]));
  // columns follow the line itself: a farmer's place is where their first share stood, so turn 1 reads 1, 2, 3...
  // from left to right; farmers whose minimum the price did not meet come last
  const first = new Map();
  line.forEach(([fid], i) => { if (!first.has(fid)) first.set(fid, i); });
  const order = [...fs].sort((p, q) => (first.has(p.id) ? first.get(p.id) : 1e9 + 0) - (first.has(q.id) ? first.get(q.id) : 1e9 + 0) || cmpKey(p.key, q.key));
  const col = new Map(order.map((f, i) => [f.id, i]));
  const left = Object.fromEntries(fs.map(f => [f.id, { s: f.sold, n: f.no, c: f.carried }]));
  const units = [];
  const push = (fid, turn, kg) => {
    const L = left[fid]; let st = "unsold";
    if (L.s > 0.5) { st = "sold"; L.s -= kg; } else if (L.n > 0.5) { st = "no"; L.n -= kg; } else if (L.c > 0.5) { st = "carried"; L.c -= kg; }
    units.push({ fid, f: farm.get(fid), turn, kg, st, fi: col.get(fid) });
  };
  for (const [fid, turn, kg] of line) if (farm.has(fid)) push(fid, turn, kg);   // (a 4th field, the tier, is optional)
  for (const f of fs) if (!inLine.has(f.id)) push(f.id, 1, f.kg);
  // buyers' kilograms cover the sold shares in line order, one block per buyer, the highest average price first (the
  // same order as the buyer list). Every farmer gets the pool price, so this shows each buyer's share of the line,
  // not a deal between one buyer and one farmer; the truck plan decides whose sacks go where.
  // kilograms a buyer took at the last call (the fixed price after the sealed bids) carry a thin white ring inside the block
  const lcBids = (b.bids || []).filter(x => x.round !== 1);
  const isLC = (a) => lcBids.some(x => x.buyer_id === a.buyer_id && Math.abs(x.price - a.price) < 0.005);
  const per = {};
  allocs.forEach(a => { const r = per[a.buyer] = per[a.buyer] || { name: a.buyer, id: a.buyer_id, kg: 0, val: 0, lc: 0 }; r.kg += a.kg; r.val += a.kg * a.price; if (isLC(a)) r.lc += a.kg; });
  // sealed-bid kilograms fill the line first (highest price first), then what was bought at the last call, which
  // came after the sealed bids: a buyer who did both shows up twice, its last-call block at the end
  // a buyer's award at its own bid can hold sealed kg and extra kg bought at the last call (same price): the part
  // beyond its sealed bid is the last-call part
  const sealedKg = {};
  (b.bids || []).filter(x => x.round === 1).forEach(x => { sealedKg[x.buyer_id] = x.kg; });   // the last sealed bid counts
  const sealedQ = [], lcQ = [];
  allocs.forEach(a => {
    const extra = isLC(a) ? Math.max(0, a.kg - (sealedKg[a.buyer_id] || 0)) : 0;
    if (a.kg - extra > 1e-6) sealedQ.push({ name: a.buyer, id: a.buyer_id, kg: a.kg - extra, price: a.price, lc: false });
    if (extra > 1e-6) lcQ.push({ name: a.buyer, id: a.buyer_id, kg: extra, price: a.price, lc: true });
  });
  lcQ.sort((x, y) => y.price - x.price);
  sealedQ.sort((x, y) => y.price - x.price);
  const q = [...sealedQ, ...lcQ];
  // farmers may deliver up to 10% more than buyers won (the buyers' tolerance; invoices follow the coffee checked), so
  // each buyer's block is stretched to the kilograms farmers actually sold
  const soldF = fs.reduce((t, f) => t + f.sold, 0), won = q.reduce((t, x) => t + x.kg, 0);
  if (won > 0 && soldF > won) q.forEach(x => { x.kg *= soldF / won; });
  units.forEach((u, i) => {
    u.seq = i + 1; if (u.st !== "sold") return;
    let need = u.kg; u.buyers = [];
    while (need > 1e-6 && q.length) {
      const t = Math.min(need, q[0].kg);
      u.buyers.push([q[0].name, t, q[0].price]); if (q[0].lc) u.lastCall = true;
      need -= t; q[0].kg -= t; if (q[0].kg <= 1e-6) q.shift();
    }
  });
  const names = Object.values(per).sort((x, y) => y.val / y.kg - x.val / x.kg).map(r => r.name);
  const bcol = Object.fromEntries(names.map((n, i) => [n, TV.buyers[i % TV.buyers.length]]));
  const byBuyer = {};
  allocs.forEach(a => { const r = byBuyer[a.buyer] = byBuyer[a.buyer] || { name: a.buyer, id: a.buyer_id, kg: 0, val: 0 }; r.kg += a.kg; r.val += a.kg * a.price; });
  const buyers = Object.values(byBuyer).sort((p, q) => q.val / q.kg - p.val / p.kg);
  return { book, price, farmers: order, units, unit: unit || 50, sold, total: fs.reduce((s, f) => s + f.kg, 0), bcol, buyers,
    bids: (b.bids || []).length, contract: b.contract };
}
function cmpKey(a, b) { for (let i = 0; i < a.length; i++) { if (a[i] < b[i]) return -1; if (a[i] > b[i]) return 1; } return 0; }
function unitTip(u) {
  const s = { sold: "sold", unsold: "turn did not come, stays the farmer's", carried: "turn did not come, moved to the next pool", no: "farmer said no" }[u.st];
  return `#${u.seq} · ${u.turn ? "turn " + u.turn : "ahead (carried over)"}\n${u.f.name} · ${n0(u.kg)} kg · ${s}` + (u.buyers && u.buyers.length ? "\n" + u.buyers.map(b => `${b[0]} at ${money(b[2])}`).join(", ") : "") + (u.lastCall ? "\nbought at the last call" : "");
}
function tvDefs() {
  return svg("defs", {},
    svg("pattern", { id: "tvNo", width: 6, height: 6, patternUnits: "userSpaceOnUse", patternTransform: "rotate(45)" },
      svg("rect", { width: 6, height: 6, fill: "var(--tv-bad)" }), svg("line", { x1: 0, y1: 0, x2: 0, y2: 6, stroke: TV.red, "stroke-width": 1.6 })),
    svg("pattern", { id: "tvNext", width: 6, height: 6, patternUnits: "userSpaceOnUse", patternTransform: "rotate(-45)" },
      svg("rect", { width: 6, height: 6, fill: "var(--tv-hover)" }), svg("line", { x1: 0, y1: 0, x2: 0, y2: 6, stroke: "#7d8aa3", "stroke-width": 1.6 })));
}
// text colour that reads on a given fill: dark ink on light fills, white on dark ones
function inkOn(c) {
  const h = /^#([0-9a-f]{6})$/i.exec(String(c || ""));
  if (!h) return "#fff";
  const v = [0, 2, 4].map(i => parseInt(h[1].slice(i, i + 2), 16) / 255).map(x => x <= 0.03928 ? x / 12.92 : Math.pow((x + 0.055) / 1.055, 2.4));
  const L = 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2];
  return L > 0.3 ? "#121b2e" : "#fff";
}
const uFill = (u, m) => u.st === "sold" ? (m.bcol[(u.buyers[0] || [])[0]] || TV.ink) : u.st === "no" ? "url(#tvNo)" : u.st === "carried" ? "url(#tvNext)" : "var(--paper)";
const LC_RED = "#d93025";
const uStroke = (u) => ({ sold: "none", unsold: "#c3cbd8", carried: "#7d8aa3", no: TV.red })[u.st];

// last call: a thin white ring just inside the block. It keeps the buyer's colour and the number readable, takes no
// extra room in the grid, and cannot be mistaken for the red "farmer said no" hatch.
function turnGrid(m, width, maxH) {
  const fs = m.farmers, us = m.units, turns = us.map(u => u.turn);
  const mt = Math.min(1, ...turns), nt = Math.max(1, ...turns);   // an 'Ahead' row only when coffee was carried in
  const left = 64, gx = 6, gy = 5;
  // rows share the height budget: many turns make thinner rows, so the whole grid fits one screen
  const ch = maxH ? Math.max(16, Math.min(36, Math.floor((maxH - 100) / (nt - mt + 1) - gy))) : 40;
  const cw = Math.min(180, Math.floor((width - left) / Math.max(1, fs.length) - gx)), big = cw > 70 ? 1.3 : 1;
  const rows = nt - mt + 1, gh = rows * (ch + gy), H = 8 + gh + 96 * big;
  const W = left + fs.length * (cw + gx);
  const g = svg("svg", { viewBox: `0 0 ${W} ${H}`, width: W, height: H, class: "tgrid", role: "img", "aria-label": `${BOOK_TITLE(m.book)}: turn grid` }, tvDefs());
  for (let t = mt; t <= nt; t++) {
    const y = 8 + (nt - t) * (ch + gy);
    g.append(svg("rect", { x: 0, y: y - 2, width: W, height: ch + 4, rx: 8, fill: (t - mt) % 2 ? "var(--paper)" : TV.soft }),
      svg("text", { x: 10, y: y + ch / 2 + 4, "font-size": 12 * big, "font-weight": 600, fill: TV.ink2 }, t === 0 ? "Ahead" : `Turn ${t}`));
  }
  for (const u of us) {
    const x = left + u.fi * (cw + gx), y = 8 + (nt - u.turn) * (ch + gy), h = Math.max(8, ch * Math.min(1, u.kg / m.unit));
    const gg = svg("g", { class: "tu", "data-tip": unitTip(u), onclick: () => openPerson(u.fid) },
      svg("rect", { x, y: y + ch - h, width: cw, height: h, rx: 7, fill: uFill(u, m), stroke: u.lastCall ? LC_RED : uStroke(u), "stroke-width": u.lastCall ? 2.4 : 1.4, "stroke-dasharray": u.st === "unsold" ? "3 3" : null }));
    if (u.st === "sold") gg.append(svg("text", { x: x + cw / 2, y: y + ch - h / 2 + 4, "font-size": 11 * big, "font-weight": 600, "text-anchor": "middle", fill: "#fff" }, u.seq));
    g.append(gg);
  }
  const by = 8 + gh + 8;
  const widest = Math.max(5, ...fs.map(f => `${n0(f.sold)}/${n0(f.kg)}`.length)), tf = Math.max(8, Math.min(11 * big, cw / (widest * 0.6)));   // narrow columns: smaller type, never overlapping
  fs.forEach((f, i) => {
    const x = left + i * (cw + gx) + cw / 2;
    g.append(svg("g", { class: "tu", "data-tip": `${f.name}${f.fresh ? " (new to Dure: first in each turn)" : f.poor ? " (low reputation: last in each turn)" : ""}\nreputation ${n0(f.rep)} · minimum ${f.ask ? money(f.ask) : "any price"}\nsold ${n0(f.sold)} of ${n0(f.kg)} kg`, onclick: () => openPerson(f.id) },
      svg("circle", { cx: x, cy: by + 14 * big, r: 14 * big, fill: f.poor ? "var(--tv-bad)" : f.fresh ? "var(--tv-fresh)" : TV.soft }),
      svg("text", { x, y: by + 18 * big, "font-size": 11 * big, "font-weight": 700, "text-anchor": "middle", fill: f.poor ? TV.red : TV.ink }, initials(f.name)),
      svg("text", { x, y: by + 46 * big, "font-size": tf, "text-anchor": "middle", fill: TV.ink2 }, f.ask ? money(f.ask) : "any"),
      svg("text", { x, y: by + 62 * big, "font-size": tf, "text-anchor": "middle", fill: TV.muted }, `${n0(f.sold)}/${n0(f.kg)}`)));
  });
  g.append(svg("text", { x: 10, y: by + 18 * big, "font-size": 11, fill: TV.muted }, "Farmer"), svg("text", { x: 10, y: by + 46 * big, "font-size": 11, fill: TV.muted }, "Minimum"),
    svg("text", { x: 10, y: by + 62 * big, "font-size": 11, fill: TV.muted }, "Sold kg"));
  return g;
}

function turnRings(m, size) {
  const fs = m.farmers, us = m.units, c = size / 2, turns = us.map(u => u.turn);
  const mt = Math.min(1, ...turns), nt = Math.max(1, ...turns);
  const r0 = size * 0.17, outer = size / 2 - 58, rw = (outer - r0) / (nt - mt + 1), n = Math.max(1, fs.length);
  const topGap = 0.42, span = 2 * Math.PI - topGap, a0s = -Math.PI / 2 + topGap / 2, gap = Math.min(0.05, 0.5 / n);
  const P = (r, a) => `${(c + r * Math.cos(a)).toFixed(2)} ${(c + r * Math.sin(a)).toFixed(2)}`;
  const arc = (a0, a1, ro, ri) => { const big = a1 - a0 > Math.PI ? 1 : 0; return `M${P(ro, a0)} A${ro} ${ro} 0 ${big} 1 ${P(ro, a1)} L${P(ri, a1)} A${ri} ${ri} 0 ${big} 0 ${P(ri, a0)} Z`; };
  const g = svg("svg", { viewBox: `0 0 ${size} ${size}`, class: "trings", role: "img", "aria-label": `${BOOK_TITLE(m.book)}: turn rings` }, tvDefs());
  for (let t = mt; t <= nt; t++) { const ri = r0 + (t - mt) * rw; g.append(svg("path", { d: arc(a0s, a0s + span, ri + rw - 2, ri + 2), fill: TV.soft })); }
  for (const u of us) {
    const a0 = a0s + u.fi / n * span + gap / 2, a1 = a0s + (u.fi + 1) / n * span - gap / 2;
    const ri = r0 + (u.turn - mt) * rw + 3, ro = ri + Math.max(6, (rw - 6) * Math.min(1, u.kg / m.unit));
    const gg = svg("g", { class: "tu", "data-tip": unitTip(u), onclick: () => openPerson(u.fid) },
      svg("path", { d: arc(a0, a1, ro, ri), fill: uFill(u, m), stroke: u.lastCall ? LC_RED : u.st === "sold" ? "#fff" : uStroke(u), "stroke-width": u.lastCall ? 2.2 : u.st === "sold" ? 1.5 : 1.2, "stroke-dasharray": u.st === "unsold" ? "3 3" : null }));
    const mid = (a0 + a1) / 2, rr = (ri + ro) / 2;
    if (u.st === "sold" && (a1 - a0) * rr > 20) gg.append(svg("text", { x: c + rr * Math.cos(mid), y: c + rr * Math.sin(mid) + 4, "font-size": 10, "font-weight": 700, "text-anchor": "middle", fill: "#fff" }, u.seq));
    g.append(gg);
  }
  // each turn's name sits on its own ring, just inside the open wedge, so the label and the ring read as one
  const fsz = Math.max(8, Math.min(11, rw * 0.6));
  for (let t = mt; t <= nt; t++) {
    const r = r0 + (t - mt) * rw + rw / 2, a = a0s - 0.02;
    g.append(svg("text", { x: c + r * Math.cos(a), y: c + r * Math.sin(a) + fsz * 0.35, "font-size": fsz, "font-weight": 600, "text-anchor": "end", fill: TV.ink2 }, t === 0 ? "Ahead" : `T${t}`));
  }
  fs.forEach((f, i) => {
    const a = a0s + (i + 0.5) / n * span, rr = outer + 26, x = c + rr * Math.cos(a), y = c + rr * Math.sin(a);
    const ring = f.sold >= f.kg - 0.5 ? "#5e8c55" : f.sold > 0 ? "#d39a2f" : TV.out;
    g.append(svg("g", { class: "tu", "data-tip": `${f.name}${f.fresh ? " (new to Dure: first in each turn)" : f.poor ? " (low reputation: last in each turn)" : ""}\nreputation ${n0(f.rep)} · minimum ${f.ask ? money(f.ask) : "any price"}\nsold ${n0(f.sold)} of ${n0(f.kg)} kg`, onclick: () => openPerson(f.id) },
      svg("circle", { cx: x, cy: y, r: 17, fill: f.poor ? "var(--tv-bad)" : f.fresh ? "var(--tv-fresh)" : TV.soft, stroke: ring, "stroke-width": 2.5 }),
      svg("text", { x, y: y + 4, "font-size": 11, "font-weight": 700, "text-anchor": "middle", fill: f.poor ? TV.red : TV.ink }, initials(f.name))));
  });
  let a = -Math.PI / 2;
  for (const b of m.buyers) {
    const sp = b.kg / Math.max(1, m.total) * 2 * Math.PI;
    g.append(svg("path", { class: "tu", d: arc(a + 0.015, a + sp - 0.015, r0 - 12, r0 - 22), fill: m.bcol[b.name], "data-tip": `${b.name}\n${n0(b.kg)} kg at ${money(b.val / b.kg)}`, onclick: () => openPerson(b.id) }));
    a += sp;
  }
  if (m.sold < m.total) g.append(svg("path", { d: arc(a + 0.015, 1.5 * Math.PI - 0.015, r0 - 12, r0 - 22), fill: TV.out }));
  const pct = m.total ? Math.round(m.sold / m.total * 100) : 0;
  g.append(svg("text", { x: c, y: c - 26, "font-size": 13, "font-weight": 600, "text-anchor": "middle", fill: TV.ink2 }, "sold"),
    svg("text", { x: c, y: c + 18, "font-size": 50, "font-weight": 700, "text-anchor": "middle", fill: TV.ink, "letter-spacing": "-1.5" }, pct + "%"),
    svg("text", { x: c, y: c + 42, "font-size": 13, "text-anchor": "middle", fill: TV.muted }, `${n0(m.sold)} of ${n0(m.total)} kg`));
  return g;
}

// the four figures of a product, small, as pastel tiles: two by two in the Overview's side rail, three in a row on the Deal page
// (the ring there already says how much was sold)
function tvGlance(m, noSold, wide) {
  const soldF = m.farmers.filter(f => f.sold > 0).length, pct = m.total ? Math.round(m.sold / m.total * 100) : 0;
  const k = (cls, l, v, u, s) => el("div", { class: "tg " + cls }, el("span", { class: "l" }, l), el("b", {}, v, u ? el("small", {}, u) : null), el("span", { class: "s" }, s));
  const items = [noSold ? null : k("p1", "Sold", n0(m.sold), " kg", `${pct}% of ${n0(m.total)} kg`),
    (m.sold > 0 && m.price ? k("p2", "Pool price", money(m.price), " /kg", "same for all") : k("p2", "Pool price", "No sale", null, "no buyer took it")),
    k("p3", "Farmers who sold", String(soldF), ` of ${m.farmers.length}`, `turn size ${n0(m.unit)} kg`), k("p4", "Buyers", String(m.buyers.length), null, `${m.bids} sealed bids`)].filter(Boolean);
  return el("div", { class: "tv-glance n" + items.length + (wide ? " wide" : "") }, items);
}
function tvSwitch(models, cur, pick) {
  return el("div", { class: "tv-switch", role: "tablist", "aria-label": "Products" }, models.map((m, i) => {
    const pct = m.total ? m.sold / m.total * 100 : 0, on = i === cur;
    return el("button", { type: "button", role: "tab", "aria-selected": on ? "true" : "false", class: on ? "on" : "", onclick: () => pick(i) },
      el("span", { class: "t" }, el("b", {}, BOOK_TITLE(m.book)), m.sold > 0 && m.price ? el("b", {}, money(m.price), el("small", {}, "/kg")) : el("b", { class: "nosale" }, "No sale")),
      el("span", { class: "s" }, `${n0(m.sold)} of ${n0(m.total)} kg sold · ${m.farmers.length} farmers`),
      el("i", {}, el("u", { style: `width:${pct}%;background:${on ? "#fff" : GC[m.book.slice(-1)] || "#8592a8"}` })));
  }));
}
function tvLegend() {
  const k = (cls, t) => el("span", {}, el("i", { class: "tvk " + cls }), t);
  return el("div", { class: "tv-legend" }, k("sold", "Sold · colour is the buyer"), k("lc", "Bought at the last call"), k("open", "Turn did not come"), k("next", "Moved to next pool"), k("no", "Farmer said no"),
    el("span", {}, el("i", { class: "tvk fresh" }, "AB"), "New to Dure: first in each turn"),
    el("span", {}, el("i", { class: "tvk poor" }, "AB"), "Reputation under 60: last in each turn"));
}
function tvBuyerRows(m) {
  const mx = Math.max(1, ...m.buyers.map(b => b.kg));
  return el("div", { class: "tv-buyers" }, el("div", { class: "h" }, el("span", {}, "Buyers · highest bid first"), el("span", {}, "Price")),
    m.buyers.length ? m.buyers.map((b, i) => el("button", { type: "button", class: "row", onclick: () => openPerson(b.id), title: "Open their messages" },
      el("i", { class: "rk", style: `background:${m.bcol[b.name]};color:${inkOn(m.bcol[b.name])}` }, i + 1),
      el("span", { class: "n" }, el("b", {}, b.name), el("small", {}, `${n0(b.kg)} kg`)),
      el("b", { class: "p" }, money(b.val / b.kg), el("small", {}, "/kg")),
      el("i", { class: "bar" }, el("u", { style: `width:${b.kg / mx * 100}%;background:${m.bcol[b.name]}` })))) : el("p", { class: "muted small" }, "No buyer took this coffee."));
}
function tvFarmers(m) {
  return el("div", { class: "tv-farmers" }, el("div", { class: "h" }, el("span", {}), el("span", {}, "Farmer"), el("span", {}, term("Minimum")), el("span", {}, "Sold / kg"), el("span", {}, term("Reputation"))),
    m.farmers.map(f => {
      const all = f.sold >= f.kg - 0.5, st = all ? ["All sold", "good"] : f.sold > 0 ? ["Part sold", "warn"] : f.carried > 0 ? ["Next pool", "info"] : f.no > 0 ? ["Said no", "bad"] : ["Not reached", ""];
      return el("button", { type: "button", class: "row", onclick: () => openPerson(f.id), title: "Open their messages" },
        el("i", { class: "chip" + (f.poor ? " poor" : f.fresh ? " fresh" : "") }, initials(f.name)),
        el("span", { class: "n" }, el("b", {}, f.name), tag(st[0], st[1])),
        el("span", { class: "r" }, f.ask ? money(f.ask) : "any"),
        el("span", { class: "r" }, el("b", {}, n0(f.sold)), ` / ${n0(f.kg)}`),
        el("span", { class: "r" + (f.poor ? " bad" : "") }, n0(f.rep)));
    }));
}
function tvModels(d) {
  return BOOK_ORDER.filter(b => d.books[b] && !d.books[b].contract && d.lots.some(l => l.book === b)).map(b => turnModel(d, b));
}
// Deals: the turn rings, one product at a time, with zoom; buyers and farmers below
// the chosen product and zoom survive the page's automatic refresh (every few seconds while the market runs)
const TV_STATE = {};
function dealTurns(d) {
  d = provisionalDeal(d);
  const ms = tvModels(d);
  if (!ms.length) return el("p", { class: "muted" }, "Lots appear when offers close.");
  const box = el("div", { class: "tv" });
  const RB = 500, key = "deal:" + d.summary.id, st = TV_STATE[key] = TV_STATE[key] || { cur: 0, zoom: 1 };
  let cur = Math.min(st.cur, ms.length - 1), zoom = st.zoom;
  const keep = () => { st.cur = cur; st.zoom = zoom; };
  const draw = () => {
    keep();
    const m = ms[cur];
    const ring = el("div", { class: "tv-zoomed", style: `width:${RB * zoom}px;height:${RB * zoom}px` }, turnRings(m, 640));
    const zb = (t, lab, f) => el("button", { type: "button", class: "tv-zb", "aria-label": lab, onclick: f }, t);
    box.replaceChildren(tvSwitch(ms, cur, (i) => { cur = i; draw(); }),
      el("div", { class: "tv-main" }, el("div", { class: "tv-left" }, el("div", { class: "tv-ringbar" }, el("span", {}, "Turn rings · Ctrl + scroll, or the buttons, to zoom"),
        el("div", {}, zb("−", "Zoom out", () => { zoom = Math.max(1, zoom - 0.5); draw(); }), el("button", { type: "button", class: "tv-zb z", "aria-label": "Reset zoom", onclick: () => { zoom = 1; draw(); } }, Math.round(zoom * 100) + "%"),
          zb("+", "Zoom in", () => { zoom = Math.min(3, zoom + 0.5); draw(); }))),
      el("div", { class: "tv-ringbox", title: "Ctrl + scroll to zoom", onwheel: (e) => {
        if (!(e.ctrlKey || e.metaKey)) return;             // Ctrl (or ⌘) + wheel zooms, around the pointer
        e.preventDefault();
        const bx = e.currentTarget, r = bx.getBoundingClientRect(), fx = (bx.scrollLeft + e.clientX - r.left) / bx.scrollWidth, fy = (bx.scrollTop + e.clientY - r.top) / bx.scrollHeight;
        const nz = Math.min(3, Math.max(1, zoom * (e.deltaY < 0 ? 1.15 : 1 / 1.15)));
        if (Math.abs(nz - zoom) < 0.001) return;
        zoom = nz; st.zoom = nz; const inner = bx.firstChild; inner.style.width = inner.style.height = RB * zoom + "px";
        bx.parentElement.querySelector(".tv-zb.z").textContent = Math.round(zoom * 100) + "%";
        bx.scrollLeft = fx * bx.scrollWidth - (e.clientX - r.left); bx.scrollTop = fy * bx.scrollHeight - (e.clientY - r.top);
      } }, ring)), el("div", { class: "tv-right" }, tvGlance(m, true), tvBuyerRows(m), tvFarmers(m))), tvLegend());
  };
  draw();
  return box;
}
// Overview: the turn grid of the latest auction, one product at a time; buyers along the bottom
function overviewTurns(d) {
  d = provisionalDeal(d);
  const ms = tvModels(d);
  if (!ms.length) return null;
  const box = el("div", { class: "tv" });
  const st = TV_STATE["ov:" + d.summary.id] = TV_STATE["ov:" + d.summary.id] || { cur: 0 };
  let cur = Math.min(st.cur, ms.length - 1);
  const draw = () => {
    st.cur = cur;
    // fits the left column of the Overview (alerts and messages keep the right): the products across the top, the four figures
    // in one row, the turn grid at the full width, then the buyers.
    const m = ms[cur], bw = box.clientWidth || st.w || 900;
    if (box.clientWidth) st.w = box.clientWidth;          // a rebuilt card draws at the width the last one had, so it does not jump when it is attached
    const w = Math.max(480, bw - 26);
    const hBudget = Math.max(240, Math.min(360, window.innerHeight - 520));
    box.className = "tv tv-ov";
    box.replaceChildren(tvSwitch(ms, cur, (i) => { cur = i; draw(); }), tvGlance(m, false, true),
      el("div", { class: "tv-gridbox" }, el("div", { class: "h" }, el("span", {}, "Turn grid · one column per farmer, in priority order"), el("span", {}, "Tile height = kg · number = place in line")),
        el("div", { class: "c" }, turnGrid(m, w, hBudget))), tvLegend(), tvBuyerRows(m));
  };
  draw();
  requestAnimationFrame(() => { if (box.clientWidth && Math.abs(box.clientWidth - (st.w || 0)) > 2) draw(); });      // once the card has its width, if that differs from the one it was drawn at
  const onResize = () => { if (!box.isConnected) { if (box._seen) window.removeEventListener("resize", onResize); return; } box._seen = true; draw(); };
  window.addEventListener("resize", onResize);
  return box;
}

function dealTrucks(d) {
  return el("div", { class: "page" }, d.trucks.length ? d.trucks.map(j => panel(`Truck ${j.code}`, `${words(j.status)}${j.driver ? ", " + j.driver : ""}${j.price ? ", " + money(j.price) : ""}`,
    el("p", { class: "small muted" }, `${kg(j.total_kg)}, budget up to ${money(j.cap)}${j.urgent ? ", express (next day)" : ""}`),
    table([{ h: "Stop", num: 1, f: (s) => j.stops.indexOf(s) + 1 }, { h: "Pickup point", f: s => s.point }, { h: "Lots", wrap: 1, f: s => s.lots.join(", ") },
      { h: "Bags", num: 1, f: s => s.bags }, { h: "Kg", num: 1, f: s => n0(s.kg) }], j.stops),
    ["failed", "held", "tender"].includes(j.status) ? manualTruck(j) : null)) : el("p", { class: "muted" }, "Trucks are booked after farmers decide."));
}
function manualTruck(j) {
  const drv = el("input", { type: "number", min: 1, placeholder: "driver id", style: "width:110px" }), pr = el("input", { type: "number", min: 1, step: "0.01", placeholder: "agreed price", style: "width:120px" });
  return el("form", { class: "form", onsubmit: (e) => { e.preventDefault(); act(() => api(`/api/trucks/${j.code}/assign`, { driver_id: +drv.value, price: +pr.value }), "Driver assigned"); } },
    el("span", { class: "small" }, "Agreed with a driver by phone? Assign the job:"), drv, pr, el("button", { class: "primary", type: "submit" }, "Assign"));
}
function dealCheck(d) {
  const lots = d.lots.filter(l => ["yes", "picked", "inspected", "settled", "rejected"].includes(l.status));
  const M = ST.profile === "coffee-tl" ? ["Moisture (%)", "Foreign matter (%)", "Defects per 350 g"] : ["Moisture (%)", "Foreign matter (%)", "Split beans (%)"];
  const due = lots.filter(l => ["yes", "picked"].includes(l.status));
  const f = { lot: el("select", {}, due.map(l => el("option", { value: l.code }, `${l.code} ${l.farmer} (${n0(l.kg)} kg)`))), kg: el("input", { type: "number", step: "0.1", min: "0", required: true }),
    m: el("input", { type: "number", step: "0.1", min: "0", max: "40", required: true }), fo: el("input", { type: "number", step: "0.1", min: "0", max: "100", required: true }),
    s: el("input", { type: "number", step: "0.1", min: "0", max: "100", required: true }) };
  return el("div", { class: "page" },
    due.length ? panel("Record an intake check", "the grade decides what the farmer is paid", el("form", { class: "form", onsubmit: (e) => { e.preventDefault();
      act(() => api("/api/inspections", { lot: f.lot.value, kg: +f.kg.value, moisture: +f.m.value, foreign: +f.fo.value, splits: +f.s.value }), "Check recorded"); } },
      el("label", {}, "Lot", f.lot), el("label", {}, "Weight (kg)", f.kg), el("label", {}, M[0], f.m), el("label", {}, M[1], f.fo), el("label", {}, M[2], f.s),
      el("button", { class: "primary", type: "submit" }, "Save check"))) : null,
    panel("Checked lots", "", sortTable([{ h: "Lot", k: i => i.code, f: i => i.code }, { h: "Kg", num: 1, k: i => i.weight_kg, f: i => n0(i.weight_kg) }, { h: M[0], num: 1, k: i => i.moisture, f: i => i.moisture },
      { h: M[1], num: 1, k: i => i.foreign_pct, f: i => i.foreign_pct }, { h: M[2], num: 1, k: i => i.splits_pct, f: i => i.splits_pct }, { h: "Grade", k: i => i.grade || "z", f: i => gdot(i.grade) || tag("failed", "bad") },
      { h: "Sample", k: i => i.sample_code, f: i => i.sample_code }, { h: "When", k: i => i.created_at, f: i => dayhm(i.created_at) }], d.inspections, { id: "checks", sort: { h: "When", dir: "desc" }, empty: "No checks yet." })));
}
function dealJournal(d) { return panel("Why Dure did what it did in this deal", "", journal(d.journal || [])); }

// ------------------------------------------------------------------ People
const ROLES = [["farmer", "Sellers"], ["buyer", "Buyers"], ["driver", "Drivers"], ["inspector", "Inspectors"]];
async function PAGES_people(args) {
  const role = ROLES.find(r => r[0] === args[0]) ? args[0] : "farmer";
  const rows = await api("/api/people?role=" + role);
  const now = tOf(ST.now || new Date().toISOString());
  const q = el("input", { type: "search", placeholder: "Name, village, phone or code", "aria-label": "Search by name, village, phone or code", style: "min-width:260px" });
  const repCol = [{ h: "Reputation", num: 1, k: r => r.reputation, f: r => repBar(r.reputation) },
    { h: "6-week trend", num: 1, k: r => r.rep_change, f: r => repCell(r), csv: r => r.rep_change }];
  const cols = {
    farmer: [{ h: "Name", k: r => r.name, csv: r => r.name, f: r => el("span", {}, r.name, r.verified ? null : tag("needs check", "warn"), r.suspended_until && tOf(r.suspended_until) > now ? tag("paused", "bad") : null) },
      { h: "Code", k: r => r.code, f: r => r.code }, { h: "Village", k: r => r.village, f: r => r.village || "" },
      { h: "Offers", num: 1, k: r => r.lots, f: r => r.lots }, { h: "Sold", num: 1, k: r => r.sales, f: r => r.sales }, { h: "Earned", num: 1, k: r => r.earned, f: r => money(r.earned) },
      { h: "Unpaid", num: 1, k: r => r.unpaid, f: r => r.unpaid ? money(r.unpaid) : "-" },
      { h: "Grade kept", num: 1, k: r => r.grade_match, f: r => r.grade_match === null ? el("span", { class: "muted" }, "-") : el("span", { "data-tip": "Share of checked lots whose grade matched what the farmer said" }, r.grade_match + "%") },
      ...repCol, { h: "Last SMS", k: r => r.last_message ? tOf(r.last_message) : null, csv: r => r.last_message, f: r => ago(r.last_message) },
      { h: "Phone", k: null, csv: r => r.phone, f: null }],
    buyer: [{ h: "Name", k: r => r.name, f: r => r.name }, { h: "This week's demand", k: r => r.demand.reduce((a, x) => a + x.kg, 0) || null, csv: r => r.demand.map(x => `${x.grade} ${x.kg}kg ${x.price || ""}`).join("; "),
      f: r => r.demand.length ? r.demand.map(x => `${x.grade === "any" ? "any" : x.grade} ${n0(x.kg)} kg${x.price ? " ≤" + money(x.price) : ""}`).join(", ") : el("span", { class: "muted" }, "no answer") },
      { h: "Bids", num: 1, k: r => r.bids, f: r => r.bids }, { h: "Won", num: 1, k: r => r.won_kg, f: r => kg(r.won_kg) }, { h: "Avg price", num: 1, k: r => r.avg_price, f: r => r.avg_price ? money(r.avg_price) : "-" },
      { h: "Spend", num: 1, k: r => r.spend, f: r => money(r.spend) }, { h: "Lapsed", num: 1, k: r => r.lapsed, f: r => r.lapsed ? el("span", { class: "down" }, r.lapsed) : "" },
      { h: "Subscription", k: r => r.subscription_ok ? 1 : 0, csv: r => r.subscription_ok ? (r.subscription_until || "free") : "unpaid", f: r => r.subscription_ok ? tag(r.subscription_until ? "paid to " + r.subscription_until.slice(0, 10) : "free", "good") : tag("unpaid", "bad") },
      ...repCol, { h: "Last SMS", k: r => r.last_message ? tOf(r.last_message) : null, csv: r => r.last_message, f: r => ago(r.last_message) }, { h: "Phone", k: null, csv: r => r.phone, f: null }],
    driver: [{ h: "Name", k: r => r.name, f: r => r.name }, { h: "Truck", k: r => r.profile ? r.profile.truck : null, f: r => r.profile ? r.profile.truck : el("span", { class: "muted" }, "no profile") },
      { h: "Capacity", num: 1, k: r => (r.profile || {}).capacity_kg || r.capacity_kg, f: r => kg((r.profile || {}).capacity_kg || r.capacity_kg) },
      { h: "Routes", wrap: 1, k: r => r.profile ? r.profile.routes.join(", ") : null, f: r => r.profile ? (r.profile.routes.length ? r.profile.routes.join(", ") : "all villages") : "" },
      { h: "Rate", num: 1, k: r => r.profile ? r.profile.rate_per_kg : null, f: r => r.profile ? money(r.profile.rate_per_kg) + "/kg" : "" }, { h: "Jobs", num: 1, k: r => r.jobs, f: r => r.jobs },
      { h: "Delivered", num: 1, k: r => r.delivered, f: r => r.delivered }, { h: "Earned", num: 1, k: r => r.earned, f: r => money(r.earned) }, ...repCol, { h: "Phone", k: null, csv: r => r.phone, f: null }],
    inspector: [{ h: "Name", k: r => r.name, f: r => r.name }, { h: "Phone", k: r => r.phone, f: r => fmtPhone(r.phone) }, { h: "Last SMS", k: r => r.last_message ? tOf(r.last_message) : null, f: r => ago(r.last_message) }],
  }[role];
  const shown = cols.filter(c => c.f);
  const FILTERS = {
    farmer: [["all", "All", () => true], ["selling", "Selling now", r => r.open > 0], ["check", "Needs check", r => !r.verified], ["unpaid", "Unpaid", r => r.unpaid > 0],
      ["falling", "Reputation falling", r => r.rep_change < -0.5], ["low", "Below 50", r => r.reputation < 50], ["premium", "Fixed-order level (70+)", r => r.reputation >= 70],
      ["quiet", "Quiet 3+ weeks", r => !r.last_offer || now - tOf(r.last_offer) > 21 * DAY], ["paused", "Paused", r => r.suspended_until && tOf(r.suspended_until) > now], ["inactive", "Deactivated", r => !r.active]],
    buyer: [["all", "All", () => true], ["noanswer", "No answer this week", r => !r.demand.length], ["sub", "Subscription unpaid", r => !r.subscription_ok],
      ["lapsed", "Missed a confirmation", r => r.lapsed > 0], ["falling", "Reputation falling", r => r.rep_change < -0.5], ["inactive", "Deactivated", r => !r.active]],
    driver: [["all", "All", () => true], ["noprof", "No truck profile", r => !r.profile], ["falling", "Reputation falling", r => r.rep_change < -0.5], ["inactive", "Deactivated", r => !r.active]],
    inspector: [["all", "All", () => true]],
  }[role];
  let fk = (() => { try { return sessionStorage.getItem("dure-filter-" + role) || "all"; } catch (e) { return "all"; } })();
  if (!FILTERS.find(f => f[0] === fk)) fk = "all";
  const villages = role === "farmer" ? [...new Set(rows.map(r => r.village).filter(Boolean))].sort() : [];
  const vsel = villages.length ? el("select", { "aria-label": "Village" }, el("option", { value: "" }, "All villages"), villages.map(v => el("option", { value: v }, v))) : null;
  const chips = el("div", { class: "fchips", role: "group", "aria-label": "Quick filters" });
  const holder = el("div"), count = el("span", { class: "muted small" });
  let current = rows;
  const pick = () => { const t = q.value.trim().toLowerCase(), f = FILTERS.find(x => x[0] === fk)[2], v = vsel ? vsel.value : "";
    current = rows.filter(r => f(r) && (!v || r.village === v) && (!t || [r.name, r.village, r.phone, r.code].some(x => x && String(x).toLowerCase().includes(t))));
    chips.replaceChildren(...FILTERS.map(([k, l, fn]) => { const n = rows.filter(fn).length;
      return k !== "all" && !n ? null : el("button", { class: "fchip" + (k === fk ? " on" : ""), "aria-pressed": String(k === fk),
        onclick: () => { fk = k; try { sessionStorage.setItem("dure-filter-" + role, k); } catch (e) { } pick(); } }, l, el("span", {}, n)); }).filter(Boolean));
    count.textContent = `${current.length} of ${rows.length}`;
    holder.replaceChildren(sortTable(shown, current, { id: "people-" + role, click: r => openPerson(r.id), max: 640, empty: "No one matches.", sort: { h: "Name", dir: "asc" } })); };
  q.oninput = pick; if (vsel) vsel.onchange = pick; pick();
  if (args[1]) setTimeout(() => openPerson(+args[1]), 0);
  const exp = el("button", { class: "ghost", onclick: () => csvDownload(`dure-${role}s-${(ST.now || "").slice(0, 10)}.csv`, cols, current), "data-tip": "Download the people shown as a spreadsheet (CSV)" }, "Export CSV");
  return el("div", { class: "page" },
    el("div", { class: "row", style: "justify-content:space-between" },
      el("div", { class: "seg", role: "group" }, ROLES.map(([k, l]) => el("button", { "aria-pressed": String(k === role), onclick: () => go("registry", k) }, l))),
      el("div", { class: "row" }, q, vsel, exp, el("button", { class: "primary", onclick: () => addPerson(role) }, role === "farmer" ? "Register a farmer" : "Add " + ROLES.find(r => r[0] === role)[1].toLowerCase().slice(0, -1)))),
    el("div", { class: "row", style: "justify-content:space-between;align-items:center" }, chips, count),
    el("div", { class: "small muted" }, role === "farmer" ? "Farmers who sign up by SMS wait for your check. Click a farmer for history and reputation." :
      role === "buyer" ? "Buyers state needs in their own words and bid with their PIN." :
        role === "driver" ? "Dure books trucks from this list. A driver silent for 30 minutes is replaced." : ""),
    role === "buyer" ? standingOrders() : null,
    holder);
}
// Fixed orders: a buyer's order for the same coffee every cycle at the fair price plus a premium. Filled first by
// farmers with a good record (and partly by farmers new to Dure). Starting one is a task a person approves.
function standingOrders() {
  const box = el("section", { class: "card so" }, el("p", { class: "muted small" }, "Loading fixed orders…"));
  (async () => {
    const d = await api("/api/standing-orders");
    const buyers = await api("/api/people?role=buyer").catch(() => []) || [];
    const live = d.orders.filter(o => o.status !== "ended");
    const f = { b: el("select", { required: true }, el("option", { value: "" }, "Buyer"), buyers.map(b => el("option", { value: b.id }, b.name))),
      g: el("select", {}, ["A", "B", "C"].map(g => el("option", { value: g, selected: g === "B" }, "Grade " + g))),
      kg: el("input", { type: "number", min: 25, max: 5000, step: 25, value: 200, style: "width:100px" }),
      pr: el("input", { type: "number", min: 0, max: 15, step: 0.5, value: 3, style: "width:80px" }),
      note: el("input", { type: "text", maxlength: 200, placeholder: "e.g. paid in full for two years", style: "width:220px" }) };
    box.replaceChildren(
      el("div", { class: "ch" }, el("h3", {}, "Fixed orders"), el("span", { class: "muted small" },
        `a buyer with reputation ${d.buyer_threshold}+ who takes the same grade every cycle at the fair price plus a premium. Filled first by farmers with reputation ${d.threshold}+, ${Math.round(d.newcomer_share * 100)}% kept for farmers new to Dure`)),
      live.length ? table([{ h: "Buyer", f: o => o.buyer }, { h: "Grade", f: o => gdot(o.grade) }, { h: "Kg per cycle", num: 1, f: o => n0(o.kg) },
        { h: "Rating", f: o => repMini(o.reputation, "pur") },
        { h: "Premium", num: 1, f: o => "+" + (o.premium * 100).toFixed(1).replace(/\.0$/, "") + "%" },
        { h: "Status", f: o => tag(o.status === "active" ? "running" : "waiting for approval", o.status === "active" ? "good" : "warn") },
        { h: "", f: o => o.status === "active" ? el("button", { class: "ghost small", onclick: (e) => { e.stopPropagation(); act(() => api(`/api/standing-orders/${o.id}/end`, {}), "Standing order ended"); } }, "End") : "" }],
        live, { click: o => openPerson(o.buyer_id) }) : el("p", { class: "muted small" }, "No fixed orders yet."),
      el("form", { class: "form row", onsubmit: (e) => { e.preventDefault(); if (!f.b.value) return;
        act(() => api("/api/standing-orders", { buyer_id: +f.b.value, grade: f.g.value, kg: +f.kg.value, premium_pct: +f.pr.value, note: f.note.value.trim() }), "Sent to your tasks for approval"); } },
        el("span", { class: "small" }, "New fixed order:"), f.b, f.g, el("label", { class: "small" }, "kg per cycle ", f.kg), el("label", { class: "small" }, "premium % ", f.pr),
        el("label", { class: "small" }, `exception reason (only if the buyer is under ${d.buyer_threshold}) `, f.note),
        el("button", { class: "primary", type: "submit" }, "Propose")));
  })().catch(() => box.replaceChildren(el("p", { class: "muted small" }, "Fixed orders could not be loaded.")));
  return box;
}
function repBar(v) {
  return el("span", { class: "row", style: "gap:6px;justify-content:flex-end;flex-wrap:nowrap" }, el("span", {}, Math.round(v)),
    el("span", { style: "display:inline-block;width:46px;height:6px;border-radius:3px;background:#efe8da" },
      el("span", { style: `display:block;height:6px;border-radius:3px;width:${Math.max(0, Math.min(100, v))}%;background:${v >= 70 ? "#4e8b5c" : v >= 50 ? "#d9a73e" : "#a8452a"}` })));
}
function addPerson(role) {
  const f = { name: el("input", { maxlength: 60, required: true }), phone: el("input", { maxlength: 16, required: true, placeholder: ST.profile === "coffee-tl" ? "+670..." : "+260..." }),
    village: el("input", { maxlength: 40, placeholder: "village or pickup point" }), cap: el("input", { type: "number", min: 0, placeholder: "kg" }) };
  const out = el("div");
  drawer(el("div", { class: "stack" }, el("h2", {}, role === "farmer" ? "Register a farmer in person" : "Add a " + role),
    el("form", { class: "stack", onsubmit: async (e) => { e.preventDefault();
      const r = await act(() => api("/api/participants", { role, name: f.name.value.trim(), phone: f.phone.value.trim(), pickup_point: f.village.value.trim() || null,
        capacity_kg: f.cap.value ? +f.cap.value : null }), "Added", async () => { });
      if (r) out.replaceChildren(r.pin ? el("div", { class: "stack" }, el("p", {}, "PIN for " + f.name.value + ". Give it to them in person; it will not be shown again."), el("div", { class: "secret" }, r.pin))
        : el("p", {}, "Registered. Dure has texted them their selling code."));
    } },
      el("label", {}, "Name", f.name), el("label", {}, "Phone with country code", f.phone),
      role === "farmer" ? el("label", {}, "Village or pickup point", f.village) : null, role === "driver" ? el("label", {}, "Truck capacity (kg)", f.cap) : null,
      el("button", { class: "primary", type: "submit" }, "Save")),
    role === "farmer" ? importFarmers() : null, out));
}
// many farmers at once from a list kept in a spreadsheet: name, phone, village (one per line, a header row is fine)
function importFarmers() {
  const res = el("div", { class: "small" });
  const file = el("input", { type: "file", accept: ".csv,text/csv,text/plain", "aria-label": "list of farmers (CSV)" });
  file.onchange = async () => {
    const f = file.files && file.files[0]; if (!f) return;
    if (f.size > 200000) { toast("That file is too large (200 KB at most).", true); return; }
    const text = await f.text();
    const n = text.split(/\r?\n/).filter(l => l.trim()).length;
    if (!confirm(`Register up to ${n} farmers from ${f.name}? Each gets an SMS with their selling code.`)) return;
    const r = await act(() => api("/api/participants/import", { csv: text }), null, async () => { });
    if (r) res.replaceChildren(el("p", {}, `${r.added} farmer${r.added === 1 ? "" : "s"} registered.` + (r.skipped.length ? ` ${r.skipped.length} row(s) skipped:` : "")),
      r.skipped.length ? el("ul", {}, r.skipped.slice(0, 30).map(x => el("li", {}, `row ${x.row}: ${x.why}`))) : null);
  };
  return el("details", { class: "stack" }, el("summary", {}, "Register many farmers from a list (CSV)"),
    el("p", { class: "small muted" }, "One farmer per line: name, phone with country code, village. Save a spreadsheet as CSV."), file, res);
}
async function openPerson(pid, opt = {}) {
  const d = await api("/api/people/" + pid);
  const p = d.profile;
  const initials = p.name.split(" ").map(w => w[0]).join("").slice(0, 2);
  const facts = p.role === "farmer" ? [fact(n0(p.lots), "offers"), fact(n0(p.sales), "sales"), fact(kg(p.offered_kg), "offered in total"), fact(money(p.earned), "earned"),
    fact(money(p.unpaid), "not yet paid"), fact(Math.round(p.reputation), p.reputation >= 70 ? "reputation · fixed-order level" : p.newcomer ? "reputation · new to Dure" : "reputation"),
    fact(n0(p.standing_sales || 0), "sold on fixed orders")] :
    p.role === "buyer" ? [fact(n0(p.bids), "bids"), fact(kg(p.won_kg), "won"), fact(money(p.spend), "spent"), fact(Math.round(p.reputation), "reputation"),
      ...(d.standing || []).map(o => fact(`${n0(o.kg)} kg ${o.grade}`, `fixed order +${(o.premium * 100).toFixed(0)}%${o.status === "active" ? "" : " (waiting)"}`))] :
      p.role === "driver" ? [fact(n0(p.jobs), "jobs"), fact(n0(p.delivered), "delivered"), fact(money(p.earned), "earned"), fact(Math.round(p.reputation), "reputation")] : [];
  const actions = el("div", { class: "row" },
    p.role === "farmer" && !p.verified ? el("button", { onclick: () => act(() => api(`/api/people/${pid}/verify`, {}), "Approved; the selling code was texted", () => openPerson(pid)) }, "Approve registration") : null,
    p.role === "buyer" ? el("button", { onclick: () => confirm(`Record one month of subscription paid by ${p.name}?`) && act(() => api(`/api/people/${pid}/subscription`, { months: 1 }), "Subscription recorded", () => openPerson(pid)) }, "Subscription paid") : null,
    p.role !== "farmer" ? el("button", { onclick: async () => { if (!confirm("Issue a new PIN for " + p.name + "? The old PIN stops working.")) return;
      const x = await act(() => api(`/api/participants/${pid}/pin`, {}), null, async () => { }); if (x) drawer(el("div", { class: "stack" }, el("h2", {}, "New PIN for " + p.name), el("p", {}, "Give it to them in person; it will not be shown again."), el("div", { class: "secret" }, x.pin))); } }, "New PIN") : null,
    el("button", { class: p.active ? "dangertext" : "ghost", onclick: () => confirm((p.active ? "Deactivate " : "Activate ") + p.name + "?") && act(() => api(`/api/participants/${pid}/active`, { on: !p.active }), "Saved", () => openPerson(pid)) }, p.active ? "Deactivate" : "Activate"));
  const hist = p.role === "farmer" ? table([{ h: "Week", f: l => l.week }, { h: "Lot", f: l => l.code }, { h: "Kg", num: 1, f: l => n0(l.kg) }, { h: "Said", f: l => gdot(l.stated_grade) },
    { h: "Photo", f: l => gdot(l.photo_grade) }, { h: "Checked", f: l => gdot(l.final_grade) },
    { h: "Sold in", f: l => ({ contract: "fixed", grade: "pool", blended: "mixed" })[l.pool] || "" },
    { h: "Price", num: 1, f: l => l.offered_price ? money(l.offered_price) : "-" },
    { h: "Paid", num: 1, f: l => l.amount ? money(l.amount) : "" }, { h: "Status", f: l => el("span", {}, tag(words(l.status)), unsoldNote(l)) }], d.lots, { empty: "No offers yet." }) :
    p.role === "buyer" ? el("div", { class: "stack" }, el("h3", {}, "Demand survey answers"), table([{ h: "Week", f: r => r.week }, { h: "Grade", f: r => gdot(r.grade) }, { h: "Kg", num: 1, f: r => n0(r.kg) },
      { h: "Up to", num: 1, f: r => r.price ? money(r.price) : "open" }], d.demand, { empty: "No answers yet." }),
      el("h3", {}, "Awards"), table([{ h: "Deal", f: a => a.auction_id }, { h: "Product", f: a => a.book }, { h: "Kg", num: 1, f: a => n0(a.kg) }, { h: "Price", num: 1, f: a => money(a.price) },
        { h: "", f: a => a.dropped ? tag("dropped", "bad") : a.confirmed ? tag("confirmed", "good") : tag("waiting", "warn") }], d.awards, { empty: "No awards yet." })) :
      p.role === "driver" ? el("div", { class: "stack" }, truckProfileForm(pid, d.truck), el("h3", {}, "Jobs"), table([{ h: "Job", f: j => j.code }, { h: "Kg", num: 1, f: j => n0(j.total_kg) },
        { h: "Stops", num: 1, f: j => j.stops.length }, { h: "Price", num: 1, f: j => money(j.price) }, { h: "Status", f: j => tag(words(j.status)) }], d.jobs, { empty: "No jobs yet." })) : null;
  const chat = chatPane(pid, p);
  if (opt.write) setTimeout(() => chat.querySelector("textarea")?.focus(), 60);          // from a complaint: straight to the text box
  drawer(el("div", { class: "person" }, el("div", { class: "stack" },
    el("div", { class: "idcard" }, el("div", { class: "avatar", style: `background:${{ farmer: "#4e8b5c", buyer: "#6b4226", driver: "#2c4f57", inspector: "#8a97ad" }[p.role]}` }, initials),
      el("div", {}, el("h2", {}, p.name), el("div", { class: "muted" }, [cap(p.role), p.code, p.village, fmtPhone(p.phone)].filter(Boolean).join(", ")),
        p.verified === false ? tag("registered by SMS: needs your check", "warn") : null)),
    actions, d.tasks.length ? el("div", { class: "stack" }, d.tasks.map(t => taskCard(t, true))) : null,
    el("div", { class: "facts" }, facts), repPanel(d.reputation_events, p.reputation),
    hist), chat), () => chat._stop());
}
function repChart(ev, cur) {
  let v = cur; const pts = [];
  for (let i = ev.length - 1; i >= 0; i--) { pts.unshift([ev[i].created_at, v]); v -= ev[i].delta || 0; }
  const W = 600, H = 90, xs = (i) => 10 + i / Math.max(1, pts.length - 1) * (W - 20), ys = (r) => H - 10 - (Math.max(0, Math.min(100, r)) / 100) * (H - 20);
  return svg("svg", { viewBox: `0 0 ${W} ${H}`, class: "chart" }, svg("line", { x1: 0, x2: W, y1: ys(70), y2: ys(70), stroke: "#e2ede2", "stroke-dasharray": "4 4" }),
    svg("polyline", { points: pts.map((p, i) => `${xs(i)},${ys(p[1])}`).join(" "), fill: "none", stroke: "#4e8b5c", "stroke-width": 2.5 }),
    svg("text", { x: W - 4, y: ys(70) - 4, "text-anchor": "end", "font-size": 11, fill: "#8a97ad" }, "fixed orders from 70"));
}
function truckProfileForm(pid, t) {
  t = t || { truck: "", capacity_kg: "", routes: [], rate_per_kg: "", min_charge: "", days: [] };
  const f = { truck: el("input", { value: t.truck || "", maxlength: 30, placeholder: "e.g. 5 t truck" }), cap: el("input", { type: "number", value: t.capacity_kg || "", min: 1 }),
    routes: el("input", { value: (t.routes || []).join(", "), placeholder: "villages, comma separated (empty = all)" }),
    rate: el("input", { type: "number", step: "0.001", value: t.rate_per_kg ?? "", min: 0 }), min: el("input", { type: "number", step: "0.01", value: t.min_charge ?? "", min: 0 }),
    days: DAYS.map((d, i) => el("label", { style: "flex-direction:row;align-items:center;gap:4px" }, el("input", { type: "checkbox", value: i, checked: (t.days || []).includes(i) }), d)) };
  return panel("Truck and routes", "used for automatic booking", el("form", { class: "form", onsubmit: (e) => { e.preventDefault();
    act(() => api(`/api/drivers/${pid}/profile`, { truck: f.truck.value.trim(), capacity_kg: +f.cap.value, routes: f.routes.value.split(",").map(s => s.trim()).filter(Boolean),
      rate_per_kg: +f.rate.value || 0, min_charge: +f.min.value || 0, days: f.days.map(l => l.querySelector("input")).filter(i => i.checked).map(i => +i.value) }), "Saved", () => openPerson(pid)); } },
    el("label", {}, "Truck", f.truck), el("label", {}, "Capacity (kg)", f.cap), el("label", { style: "min-width:280px" }, "Routes", f.routes),
    el("label", {}, "Rate per kg", f.rate), el("label", {}, "Smallest job price", f.min), el("div", { class: "row" }, f.days),
    el("button", { class: "primary", type: "submit" }, "Save")));
}

// ------------------------------------------------------------------ SMS conversation (live, with a box to type)
// one SMS in a conversation: the text, a photo with the grader's evidence, and who read it (rules, Small AI, intent model)
const ACT_WORDS = { sell: "an offer", edit: "a change to the offer", cancel: "taking the coffee out", yes: "yes", no: "no", question: "a question",
  complaint: "a complaint", greeting: "a greeting", thanks: "thanks", off_topic: "off topic (politely declined)", other_crop: "another crop",
  other_language: "another language", unknown: "not understood", status: "a status question", demand: "demand", bid: "a bid", confirm: "a confirmation" };
function msgBubble(r, pr, fromDure) {
  const kids = [];
  if (r.media) kids.push(el("img", { class: "mphoto", src: "/api/photos/" + r.media, alt: "photo the farmer sent", loading: "lazy" }));
  kids.push(el("div", {}, r.media ? (pr && pr.kind === "graded" ? `Photo of the beans` : r.text) : r.text));
  let read = null;
  if (!fromDure && pr) {
    if (r.media && pr.probs) {
      const P = pr.probs;
      read = el("div", { class: "evid" }, el("b", {}, pr.kind === "graded" ? `Photo model: grade ${pr.grade}, ${Math.round((pr.conf || 0) * 100)}% sure` : `Photo model: ${pr.reason || pr.kind}`),
        el("div", { class: "pbars" }, ["A", "B", "C", "N", "R"].filter(k => P[k] !== undefined).map(k => el("div", { class: "pb", "data-tip": `${{ A: "grade A", B: "grade B", C: "grade C", N: "not coffee", R: "roasted" }[k]}: ${Math.round(P[k] * 100)}%` },
          el("span", {}, k), el("i", { style: `width:${Math.round(P[k] * 100)}%;background:${GC[k] || MUTED}` }), el("em", {}, Math.round(P[k] * 100) + "%")))),
        el("div", { class: "small muted" }, `${pr.model || "CLIP ViT-B/32 + Dure grade heads"}${pr.precomputed ? " · graded when the simulation's photo bank was built" : ""}. A first look only: the pickup check decides the pay.`));
    } else if (pr.intent) {
      const f = [ACT_WORDS[pr.intent] || words(pr.intent)];
      if (pr.topics) f.push("about " + pr.topics.map(words).join(", "));
      if (pr.topic) f.push("about " + words(pr.topic));
      if (pr.kg) f.push(n0(pr.kg) + " kg"); if (pr.bags) f.push(pr.bags + " bags"); if (pr.price) f.push("minimum " + money(pr.price)); if (pr.any) f.push("any price");
      if (pr.grade) f.push("grade " + pr.grade);
      if (pr.items) f.push(pr.items.map(i => `${i[0]} ${n0(i[1])}kg${i[2] ? " " + money(i[2]) : ""}`).join(", "));
      const rd = pr._read || {}, by = rd.by || {};
      const who = Object.entries(by).map(([k, v]) => k === "act" ? `meaning: ${v}` : `${k}: ${v}`).join(" · ") || (r.parser ? "read by " + r.parser : "");
      read = el("div", { class: "read" }, `Read as ${f.join(", ")}`, who ? el("span", { class: "by" }, who) : null,
        rd.second && rd.second.act && by.act === "Small AI" ? el("span", { class: "by", title: "The Small AI's reading is the one Dure acted on; the intent model's is a second opinion." }, `second opinion, intent model: ${words(rd.second.act)}${rd.second.topic ? " / " + words(rd.second.topic) : ""} (${Math.round(rd.second.confidence * 100)}%)`) : null);
    }
  }
  // Dure's answers say who wrote them: the Small AI from Dure's records (and that every fact was checked), or Dure's
  // own text, with the reason when a Small AI draft was refused
  if (fromDure && !read && r.parser && /^(answer|complaint):/.test(r.parser)) {
    const how = r.parser.replace(/^(answer|complaint):\s*/, "");
    const txt = /^Small AI, checked by the operator/.test(how) ? "Written by the Small AI, sent after your check" :
      /^Small AI, edited by the operator/.test(how) ? "Small AI draft, edited by you before sending" :
      /^Small AI/.test(how) ? "Written by the Small AI from Dure's records, every fact checked" + (/rest to officer/.test(how) ? "; the rest went to the officer" : "") :
      /^Dure \((.+)\)/.test(how) ? `Dure's own text (the Small AI's draft was not used: ${how.match(/^Dure \((.+)\)/)[1]})` : "Dure's own text";
    read = el("div", { class: "read" }, el("span", { class: "by" }, txt));
  }
  return el("div", { class: "msg " + (fromDure ? "dure" : "them") }, el("div", { class: "bub" + (r.media ? " ph" : "") }, kids),
    el("div", { class: "meta" }, hm(r.created_at), fromDure && r.status !== "sent" ? " " + r.status : ""), read);
}
function chatPane(pid, p) {
  const thread = el("div", { class: "thread", "aria-live": "polite" });
  let asPerson = false;
  const input = el("textarea", { rows: 2, maxlength: 480, placeholder: "Write an SMS", "aria-label": "message text" });
  const count = el("span", { class: "small muted" }, "0 / 160");
  input.oninput = () => { const n = input.value.length; count.textContent = `${n} / ${n <= 160 ? 160 : Math.ceil(n / 153) * 153} (${Math.max(1, Math.ceil(n / (n <= 160 ? 160 : 153)))} SMS)`; };
  input.onkeydown = (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); form.requestSubmit(); } };
  const who = ST.mode === "sim" ? el("div", { class: "seg small-seg", role: "group", "aria-label": "send as" },
    el("button", { type: "button", "aria-pressed": "true", onclick: (e) => setAs(false) }, "Send from Dure"),
    el("button", { type: "button", "aria-pressed": "false", onclick: (e) => setAs(true) }, `Reply as ${p.name.split(" ")[0]} (test)`)) : null;
  function setAs(v) { asPerson = v; who.querySelectorAll("button").forEach((b, i) => b.setAttribute("aria-pressed", String(i === 1 ? v : !v)));
    input.placeholder = v ? `Type what ${p.name.split(" ")[0]} would text to Dure` : "Write an SMS from the Dure number"; input.focus(); }
  const form = el("form", { class: "composer", onsubmit: async (e) => { e.preventDefault(); const text = input.value.trim(); if (!text) return;
    input.value = ""; input.oninput(); await act(() => api(`/api/people/${pid}/sms`, { text, as_person: asPerson }), null, load); } },
    input, el("div", { class: "row", style: "justify-content:space-between" }, count, el("button", { class: "primary", type: "submit" }, "Send")));
  async function load() {
    const rows = await api(`/api/people/${pid}/sms`);
    const sig = JSON.stringify(rows);
    if (sig === thread._sig) return;                       // nothing new: leave the thread (and its scroll) alone
    thread._sig = sig;
    const atBottom = thread.scrollHeight - thread.scrollTop - thread.clientHeight < 60, keep = thread.scrollTop;
    let lastDay = "";
    thread.replaceChildren(...(rows.length ? rows.flatMap(r => {
      const day = (r.created_at || "").slice(0, 10), out = [];
      if (day !== lastDay) { lastDay = day; out.push(el("div", { class: "day" }, dt(r.created_at).toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short" }))); }
      const fromDure = r.direction === "out";
      const pr = r.parsed;
      out.push(msgBubble(r, pr, fromDure));
      return out;
    }) : [el("p", { class: "muted small" }, "No messages yet.")]));
    thread.scrollTop = atBottom ? thread.scrollHeight : keep;
  }
  const pane = el("section", { class: "chat" },
    el("header", {}, el("div", {}, el("b", {}, "SMS with " + p.name), el("div", { class: "small muted" }, fmtPhone(p.phone) + (ST.mode === "sim" ? ", simulated phone" : ""))),
      el("div", { class: "chat-tools" }, el("span", { class: "live-dot", title: "updates live" }, "live"),
        el("button", { type: "button", class: "callbtn", title: `Call ${p.name} from the ${p.role === "farmer" ? "sell" : "buy"} phone`, "aria-label": `Call ${p.name}`,
          onclick: () => callPerson(pid, p.name, p.phone) }, phoneIcon()))),
    thread, who, form,
    el("div", { class: "small muted" }, ST.mode === "sim" ? "Test replies go into the simulation as if this person sent them. From then on, you answer for them." : "Messages go out from the Dure number through the relay phone. PINs are never shown."));
  const timer = setInterval(() => load().catch(() => { }), 2500);
  pane._stop = () => clearInterval(timer);
  load().then(() => { thread.scrollTop = thread.scrollHeight; });
  return pane;
}

// ------------------------------------------------------------------ Registry and brief
// Like the website demo: what Dure makes of the data first (the brief), then the sheets it is built from.
const REG_TABS = [["brief", "Brief"], ["market", "Market"], ["signals", "Field signals"], ["farmers", "Farmers"], ["trades", "Trades"]];
const REG_NOTE = {
  market: "One row per product per auction: supply, demand, opening price and the pool price farmers were paid, against the fair price.",
  signals: "One row per village and week. Shares are of that row's offers or checked lots; the brief compares rows with 5 or more offers.",
  farmers: "One row per farmer, by Dure code, not by name.",
  trades: "One row per offer, from the farmer's text to payment.",
};
async function PAGES_registry(args) {
  const tab = REG_TABS.find(t => t[0] === args[0]) ? args[0] : "brief";
  const filt = {}; (args[1] || "").split("&").filter(Boolean).forEach(kv => { const [k, v] = kv.split("="); filt[decodeURIComponent(k)] = decodeURIComponent(v || ""); });
  const bar = (extra) => el("div", { class: "regbar" },
    el("div", { class: "seg" }, REG_TABS.map(([k, l]) => el("button", { "aria-pressed": String(k === tab), onclick: () => go("data", k) }, l))),
    el("div", { class: "row" }, extra || null, el("a", { class: "btn", href: "/api/export/registry.xlsx", download: "dure-registry.xlsx" }, "Download workbook (.xlsx)")));
  if (tab === "brief") return el("div", { class: "page" }, bar(), await briefArchive(args[1]));
  const rows = await api("/api/registry/" + tab);
  const cols = rows.length ? Object.keys(rows[0]) : [];
  const fx = el("div", { class: "fx" }, el("b", {}, "A1"), el("span", {}, "Select a cell to see its full value."));
  const filters = ["village", "week", "status", "deal", "verified", "product"].filter(k => cols.includes(k));
  const sels = filters.map(k => { const s = el("select", { onchange: draw, "aria-label": k }, el("option", { value: "" }, "All " + k + "s"),
    [...new Set(rows.map(r => r[k]).filter(Boolean))].sort().map(v => el("option", { value: v, selected: filt[k] === String(v) }, v))); s.dataset.k = k; return s; });
  const holder = el("div");
  const colName = (i) => { let n = "", x = i + 1; while (x) { const r = (x - 1) % 26; n = String.fromCharCode(65 + r) + n; x = Math.floor((x - 1) / 26); } return n; };
  const skey = "dure-sort-sheet-" + tab;
  let st = (() => { try { return JSON.parse(localStorage.getItem(skey)) || {}; } catch (e) { return {}; } })();
  function draw() {
    const f = Object.fromEntries(sels.map(s => [s.dataset.k, s.value]));
    let shown = rows.filter(r => Object.entries(f).every(([k, v]) => !v || String(r[k]) === v));
    if (st.h && cols.includes(st.h)) shown = [...shown].sort((p, q) => {
      const x = p[st.h], y = q[st.h], nx = x === null || x === undefined || x === "", ny = y === null || y === undefined || y === "";
      if (nx && ny) return 0; if (nx) return 1; if (ny) return -1;      // blanks always last
      return (typeof x === "number" && typeof y === "number" ? x - y : String(x).localeCompare(String(y), undefined, { numeric: true })) * (st.dir === "desc" ? -1 : 1); });
    const pick = (c) => { st = st.h !== c ? { h: c, dir: "asc" } : st.dir === "asc" ? { h: c, dir: "desc" } : {};          // same order of clicks as every other list: up, down, original
      try { localStorage.setItem(skey, JSON.stringify(st)); } catch (e) { } draw(); };
    holder.replaceChildren(shown.length ? el("div", { class: "sheet" }, el("table", { class: "sortable" },
      el("thead", {}, el("tr", {}, el("th", { class: "rn" }, ""), cols.map((c, i) => el("th", { class: "sk" + (st.h === c ? " on " + st.dir : ""), tabindex: 0,
        "aria-sort": st.h === c ? (st.dir === "desc" ? "descending" : "ascending") : null, title: "Click to sort; click again to reverse",
        onclick: () => pick(c), onkeydown: (e) => { if (e.key === "Enter") e.target.click(); } },
        el("span", { class: "cl" }, colName(i)), words(c), el("i", { class: "arr" }))))),
      el("tbody", {}, shown.map((r, ri) => el("tr", {}, el("td", { class: "rn" }, ri + 1),
        cols.map((c, ci) => el("td", { class: typeof r[c] === "number" ? "num" : "", onclick: (e) => {
          holder.querySelectorAll("td.sel").forEach(x => x.classList.remove("sel")); e.currentTarget.classList.add("sel");
          fx.replaceChildren(el("b", {}, colName(ci) + (ri + 2)), el("span", {}, `${words(c)}: ${r[c] ?? ""}`)); } },
          r[c] === null || r[c] === undefined ? "" : typeof r[c] === "number" && !Number.isInteger(r[c]) ? r[c].toFixed(2) : r[c]))))))) :
      el("p", { class: "muted" }, "No rows match."));
  }
  draw();
  return el("div", { class: "page" }, bar([...sels, el("a", { class: "btn ghost", href: `/api/export/${tab}.csv`, download: `dure-${tab}.csv` }, "CSV")]),
    el("div", { class: "small muted" }, REG_NOTE[tab] + (ST.mode === "sim" ? " Simulated data." : "")), fx, holder);
}
const SIG = [["grade_C_pct", "Grade C"], ["photo_C_pct", "Photo C"], ["sat_out_pct", "Not sold"], ["photo_differs_pct", "Photo ≠ hand check"]];
function sigHeat(rows, key, minN) {
  const weeks = [...new Set(rows.map(r => r.week))].sort(), vills = [...new Set(rows.map(r => r.village))].sort();
  const at = {}; rows.forEach(r => at[r.village + "|" + r.week] = r);
  const shade = (v) => DARK ? `rgba(233,135,107,${0.12 + 0.75 * v / 100})` : `rgba(168,69,42,${0.08 + 0.8 * v / 100})`;
  return el("div", { class: "heatwrap" }, el("table", { class: "heat" },
    el("thead", {}, el("tr", {}, el("th", {}, ""), weeks.map(w => el("th", {}, w)))),
    el("tbody", {}, vills.map(v => el("tr", {}, el("th", {}, v), weeks.map(w => {
      const r = at[v + "|" + w];
      if (!r || r[key] === null || r[key] === undefined) return el("td", { class: "na" }, "");
      const thin = r.offers < minN;
      return el("td", { class: thin ? "thin" : "", style: thin ? "" : `background:${shade(r[key])};color:${r[key] > 55 ? "#fff" : INK}`,
        "data-tip": `${v}, ${w}\n${r[key]}% of ${key === "grade_C_pct" ? r.checked + " checked lots" : r.offers + " offers"}${thin ? "\ntoo few offers to compare" : ""}` }, r[key] + "%");
    }))))));
}
// One A4 brief per finished cycle, kept as written: the list on the left, the page itself on the right.
async function briefArchive(pick) {
  const list = await api("/api/briefs");
  if (!list.length) return emptyState("The first brief appears after the first cycle closes.", ST.mode === "sim" ? ["Run the simulation", () => go("overview")] : null);
  const cur = list.find(b => b.label === pick) || list[0];
  const src = `/api/briefs/${encodeURIComponent(cur.label)}/pdf`;
  return el("div", { class: "barch" },
    el("nav", { class: "blist" }, list.map(b => el("button", { class: "bitem" + (b === cur ? " on" : ""), onclick: () => go("data", "brief", b.label) },
      el("b", {}, b.label), el("span", {}, `${b.kg} · ${b.price}`)))),
    el("div", { class: "bview" },
      el("div", { class: "bbar" }, el("b", {}, `Cycle brief ${cur.label}`), el("a", { class: "btn", href: src, download: `Dure-brief-${cur.label}.pdf` }, "Download PDF")),
      el("iframe", { class: "bpdf", src: src + "?inline=1#view=FitH&toolbar=0", title: `Cycle brief ${cur.label}` })));
}
function briefDoc(b) {
  const go2 = (s) => () => go("data", s.tab, Object.entries(s.filter || {}).map(([k, v]) => `${k}=${encodeURIComponent(v)}`).join("&"));
  const boldNums = (t) => t.split(/(\$?\d[\d,]*(?:\.\d+)?%?)/).map((p, i) => i % 2 ? el("b", {}, p) : p);
  const item = (s) => el("li", {}, el("span", {}, boldNums(s.text)), " ", el("a", { class: "rows", onclick: go2(s) }, "rows"),
    el("span", { class: "ck", title: "every number in this line was checked against the registry rows" }, ` ✓ ${s.numbers.filter(n => n !== null).length}`));
  // prices per product, week by week, against the fair price
  const prods = [...new Set(b.price_series.map(r => r.product))];
  const byW = {}; b.price_series.forEach(r => { const o = byW[r.week] = byW[r.week] || { week: r.week, fairs: [] }; o[r.product] = r.pool_price; if (r.reference) o.fairs.push(r.reference); });
  const prow = Object.values(byW).sort((x, y) => x.week < y.week ? -1 : 1).map(o => ({ ...o, fair: o.fairs.length ? o.fairs.reduce((a, v) => a + v, 0) / o.fairs.length : null }));
  const SOC = { A: "#8cc29a", B: "#ecc77a", C: "#cf9a80" };      // fixed orders: the grade's colour, lighter
  const pcol = (p) => p === "blended" ? ACCENT : p.startsWith("contract-") ? SOC[p.slice(-1)] || MUTED : GC[p.slice(-1)] || MUTED;
  const series = [{ key: "fair", label: "fair price", color: MUTED }, ...prods.map(p => ({ key: p, label: p === "blended" ? "mixed lot" : p.startsWith("contract-") ? "fixed orders " + p.slice(-1) : "grade " + p.slice(-1), color: pcol(p), emph: !p.startsWith("contract-") }))];
  let hk = "grade_C_pct";
  const heat = el("div");
  const seg = el("div", { class: "seg small" }, SIG.map(([k, l]) => el("button", { "aria-pressed": String(k === hk), onclick: (e) => { hk = k; seg.querySelectorAll("button").forEach(x => x.setAttribute("aria-pressed", String(x === e.currentTarget))); heat.replaceChildren(sigHeat(b.signals, hk, b.min_n)); } }, l)));
  heat.append(sigHeat(b.signals, hk, b.min_n));
  return el("article", { class: "bdoc" },
    el("div", { class: "muted small" }, `${b.date}${b.week ? ", latest checked week " + b.week : ""}. For the operator, extension services and the Ministry of Agriculture.`),
    el("section", { class: "bsec" }, el("h3", {}, "The numbers"),
      el("div", { class: "kpis" }, b.kpis.map(k => el("div", { class: "kpi" }, el("div", { class: "k" }, k.label), el("div", { class: "v" }, k.value), el("div", { class: "d" }, k.foot)))),
      el("div", { class: "bcharts" },
        el("div", { class: "cbox" }, el("h4", {}, "Price farmers were paid per product, $/kg"), lineChart(prow, series, (v) => "$" + v.toFixed(2), { w: 560, h: 220, label: "pool prices by week" })),
        el("div", { class: "cbox" }, el("div", { class: "hmh" }, el("h4", {}, "Field signals by village and week"), seg), heat,
          el("p", { class: "small muted" }, `Hatched cells have fewer than ${b.min_n} offers and are not compared.`)))),
    el("section", { class: "bsec" }, el("h3", {}, "What it means"),
      el("p", { class: "small muted" }, "Written by Dure's rules engine from this data, then checked: every number in a line must match the finding it cites, or the line is dropped."),
      b.headline ? el("div", { class: "bhead" }, boldNums(b.headline)) : null,
      b.changed.length ? [el("h4", {}, "What changed"), el("ul", {}, b.changed.map(item))] : null,
      b.prices.length ? [el("h4", {}, "Prices and buyers"), el("ul", {}, b.prices.map(item))] : null,
      b.review.length ? [el("h4", {}, "Suggested for expert review"), el("ul", { class: "rev" }, b.review.map(item))] : null,
      el("p", { class: "small muted" }, `${b.checks} numbers checked against ${b.rows} registry rows${b.dropped ? `; ${b.dropped} line(s) failed the check and were left out` : ""}. Dure reports what the data shows; it does not diagnose farms or give farming advice.`)));
}

// ------------------------------------------------------------------ Money
async function PAGES_money(args) {
  // a live money desk: what to pay or chase now, whose money escrow holds, each open deal, and Dure's own margin
  const m = await api("/api/money");
  const L = m.live || { deals: [], todo: [], totals: {} }, T = L.totals;
  const kindWords = { prepay: "Buyer payment in", refund: "Refund to buyer", payout_farmer: "Paid to farmer", payout_driver: "Paid to driver", fee: "Dure fee",
    forfeit: "Deposit to farmers", subscription: "Buyer subscription", deposit: "Deposit" };
  const TODO = { farmers: ["decide", "#3a8a4c"], drivers: ["decide", "#2b4a80"], refund: ["info", "#8592a8"], buyer_owes: ["warn", "#c98a2b"] };
  // many refunds or open balances of one deal become one line: "Refund 9 buyers"
  const rows = [];
  for (const t of L.todo) {
    const g = (t.kind === "refund" || t.kind === "buyer_owes") && rows.find(r => r.kind === t.kind && r.deal === t.deal);
    if (g) { g.n++; g.amount += t.amount; g.names.push(t.text.replace(/^(Refund|Chase)\s+/i, "")); } else rows.push({ ...t, n: 1, names: [t.text.replace(/^(Refund|Chase)\s+/i, "")] });
  }
  const todoRow = (t) => el("button", { class: "mt", title: t.n > 1 ? t.names.join(", ") : "", onclick: () => go("deals", t.deal, "money") },
    aIcon({ farmers: "banknote", drivers: "truck", refund: "refund", buyer_owes: "wallet" }[t.kind] || "info", t.kind === "buyer_owes" ? "warn" : "decide"), el("span", {}, t.n > 1 ? (t.kind === "refund" ? `Refund ${t.n} buyers` : `${t.n} buyers owe money`) : t.text), el("span", { class: "muted small" }, t.label), el("b", {}, money(t.amount)));
  const todoBox = el("div", { class: "mtodo" });
  const drawTodo = (all) => todoBox.replaceChildren(...[...rows.slice(0, all ? rows.length : 6).map(todoRow),
    ...(rows.length > 6 && !all ? [el("button", { class: "ghost small", onclick: () => drawTodo(true) }, `Show ${rows.length - 6} more`)] : [])]);
  drawTodo(false);
  const todo = el("section", { class: "card" }, el("div", { class: "ch" }, el("h3", {}, "To do"), el("span", { class: "muted small" }, rows.length ? `${rows.length} item${rows.length > 1 ? "s" : ""}` : "")),
    rows.length ? todoBox : el("p", { class: "muted small" }, "Nothing to pay or chase."));
  // whose money escrow holds
  const parts = [["owed to farmers", T.farmers, "#3a8a4c"], ["owed to drivers", T.drivers, "#2b4a80"], ["refunds due", T.refunds, "#8592a8"],
    ["Dure fee due", T.fees, "#d9a73e"], ["prepaid for coffee not yet checked", T.prepaid, "#d7dee9"]].filter(p => p[1] > 0.004);
  const held = Math.max(0.01, parts.reduce((s, p) => s + p[1], 0));
  const holds = el("section", { class: "card" }, el("div", { class: "ch" }, el("h3", {}, "Escrow holds"), el("b", { class: "mbig" }, money(T.held || m.escrow))),
    parts.length ? [el("div", { class: "mbar" }, parts.map(p => el("i", { style: `flex:${p[1] / held};background:${p[2]}`, "data-tip": `${p[0]}\n${money(p[1])}` }))),
      el("div", { class: "mleg" }, parts.map(p => el("div", {}, el("i", { style: `background:${p[2]}` }), el("span", {}, p[0]), el("b", {}, money(p[1])))))]
      : el("p", { class: "muted small" }, "Escrow is empty."),
    T.buyers_owe > 0.01 ? el("div", { class: "small muted", style: "margin-top:8px" }, `Buyers still owe ${money(T.buyers_owe)} on top.`) : null);
  const deals = el("section", { class: "card" }, el("div", { class: "ch" }, el("h3", {}, "Deals with money moving"), el("span", { class: "muted small" }, "click a deal")),
    table([{ h: "Deal", f: d => el("b", {}, d.label) }, { h: "Received", num: 1, f: d => money(d.received) },
      { h: "Farmers", num: 1, f: d => money(d.paid_farmers) }, { h: "Drivers", num: 1, f: d => money(d.paid_drivers) },
      { h: "Refunded", num: 1, f: d => d.refunded ? money(d.refunded) : "-" }, { h: "Held", num: 1, f: d => money(d.held) },
      { h: "Status", f: d => d.farmers_waiting ? tag(`${d.farmers_waiting} farmer${d.farmers_waiting > 1 ? "s" : ""}`, "warn") : d.buyers_owe > 0.01 ? tag("buyer owes", "warn") : d.refunds_due > 0.01 ? tag("refund", "") : tag("settled", "good") }],
      L.deals, { empty: "No deal has money yet.", click: d => go("deals", d.id, "money") }));
  // Dure's own margin: small tiles with the last weeks as a line, instead of tall charts
  const W = m.economics.weeks || [], last = W[W.length - 1] || {}, prev = W[W.length - 2] || {};
  const tile = (label, key, fmt, color, cost) => {
    const v = last[key] || 0, p = prev[key], d = p ? (v - p) / Math.abs(p || 1) : null;
    return el("div", { class: "mtile" }, el("div", { class: "small muted" }, label), el("div", { class: "row", style: "justify-content:space-between;align-items:flex-end" },
      el("b", { class: "mtv" }, fmt(v)), W.length > 1 ? sparkline(W.map(w => w[key] || 0), color, 88, 26) : null),
      d !== null && isFinite(d) ? el("div", { class: "small " + ((d >= 0) !== !!cost ? "up" : "down") }, `${d >= 0 ? "▲" : "▼"} ${Math.abs(d * 100).toFixed(0)}% vs ${prev.week}`) : el("div", { class: "small muted" }, last.week || ""));
  };
  const econ = el("section", { class: "card mecon" }, el("div", { class: "ch" }, el("h3", {}, "Dure's margin"),
      el("span", { class: "muted small" }, `fee ${(m.economics.fee_rate * 100).toFixed(1)}% on goods, paid by buyers · income so far ${money(m.fees)}`)),
    el("div", { class: "mtiles" }, tile("Fees earned", "fees", money, "#2e7d4f"), tile("SMS spent", "sms_cost", money, "#b3401f", true), tile("Left after SMS", "net", money, ACCENT),
      tile("Paid to farmers", "farmer_income", money, "#3a8a4c")));
  // the ledger, filterable by kind
  const kinds = [...new Set(m.ledger.map(r => r.kind))];
  let only = null;
  const lbox = el("div");
  const drawL = () => lbox.replaceChildren(table([{ h: "When", k: r => r.created_at, f: r => dayhm(r.created_at) }, { h: "What", f: r => kindWords[r.kind] || r.kind },
    { h: "From", f: r => ACCOUNT(r.credit, r.from) }, { h: "To", f: r => ACCOUNT(r.debit, r.to) }, { h: "Amount", num: 1, f: r => money(r.amount) }, { h: "Deal", f: r => r.wk ? r.wk + "-" + r.auction_id : "" },
    { h: "Ref", f: r => r.ref || "" }, { h: "By", f: r => r.by_user || "Dure" }], m.ledger.filter(r => !only || r.kind === only), { max: 360, click: r => r.auction_id && go("deals", r.auction_id, "money") }));
  const chips = el("div", { class: "row" }, [null, ...kinds].map(k => el("button", { class: "chip", "aria-pressed": String(k === only),
    onclick: (e) => { only = k; chips.querySelectorAll("button").forEach(b => b.setAttribute("aria-pressed", String(b === e.currentTarget))); drawL(); } }, k ? kindWords[k] || k : "All")));
  drawL();
  return el("div", { class: "page" },
    el("div", { class: "hero" }, el("div", { class: "say" }, "Money"), el("div", { class: "sub" }, "Buyers prepay into escrow. Farmers are paid after the intake check, drivers after delivery. Only buyers pay a fee.")),
    el("div", { class: "grid2 mtop" }, el("div", { class: "mcol" }, todo, deals), el("div", { class: "mcol" }, holds, econ)),
    el("section", { class: "card" }, el("div", { class: "ch" }, el("h3", {}, "Ledger"), chips), lbox));
}
// ------------------------------------------------------------------ Settings
// Two tabs: General holds what an operator uses week to week; Advanced holds what is set once or by an expert.
// Advanced is sorted into four kinds of setting, one sub-tab each, so a price change is not scrolled past on the way to the AI models.
const SET_TABS = [["general", "General"], ["advanced", "Advanced"]];
const ADV_TABS = [["prices", "Prices", "How the fair price is worked out"], ["ai", "AI models", "How messages and photos are read"],
  ["network", "Internet", "What Dure may contact"], ["audit", "Audit log", "Who changed what"]];
const SET_OLD = { phones: "general", accounts: "general", safety: "general", prices: "advanced", ai: "advanced", network: "advanced" };
async function PAGES_settings(args) {
  const tab = SET_OLD[args[0]] || (SET_TABS.find(t => t[0] === args[0]) ? args[0] : "general");
  const subKey = SET_OLD[args[0]] === "advanced" ? args[0] : args[1];       // old links such as #/settings/ai land on their sub-tab
  const sub = (ADV_TABS.find(t => t[0] === subKey) || ADV_TABS[0])[0];
  const sec = (title, subtitle, body) => el("section", { class: "setsec" }, el("h2", {}, title), subtitle ? el("p", { class: "small muted" }, subtitle) : null, body);
  let body;
  if (tab === "general") body = [
    sec("Phones", ST.mode === "sim" ? "" : "The two SMS phones of the market.", await setPhones()),
    sec("Accounts and appearance", "", await setAccounts()),
    sec("Backup and records", "", await setBackup()),
    ST.mode === "sim" ? sec("Simulation", "", setSimReset()) : null,
  ];
  else {
    const pane = { prices: () => setPrices(), ai: () => setAI(), network: () => setNetwork(), audit: () => setAudit() }[sub];
    body = [
      el("div", { class: "alert info" }, "These settings change how Dure reads SMS and sets prices. Change them only if you know why; every change is recorded in the audit log."),
      el("div", { class: "subtabs", role: "tablist", "aria-label": "Kinds of advanced setting" }, ADV_TABS.map(([k, l, hint]) =>
        el("button", { role: "tab", "aria-selected": String(k === sub), title: hint, onclick: () => go("settings", "advanced", k) }, l))),
      await pane(),
    ];
  }
  return el("div", { class: "page" }, el("div", { class: "seg" }, SET_TABS.map(([k, l]) => el("button", { "aria-pressed": String(k === tab), onclick: () => go("settings", k) }, l))), ...body);
}
async function setPrices() { return pricesStudio(); }
async function setAI() {
  const md = await api("/api/models");
  const ai = ST.ai;
  return el("div", { class: "page" },
    el("div", { class: "grid3" },
      panel("SMS reader", "", el("p", {}, ai.coffee_reader ? tag("fine-tuned reader loaded", "good") : tag("rules only", "warn")),
        el("p", { class: "small muted" }, "Rules read every SMS first, with the fine-tuned Qwen2.5-0.5B when an amount or price is unclear. Dure's intent model and the Small AI read what the message means. Every number must be in the message, and nothing is saved until the farmer confirms the read-back.")),
      panel("Photo grader", "", el("p", {}, ai.photo ? tag("loaded", "good") : tag("not loaded", "warn")),
        el("p", { class: "small muted" }, "CLIP image model with Dure's coffee heads. A first look only: the intake check at pickup decides the grade and the pay.")),
      panel("Operator", "", el("p", {}, tag(ST.paused ? "paused" : "running", ST.paused ? "bad" : "good")),
        el("p", { class: "small muted" }, "Runs the week by rules and the price estimate. Money, low prices, penalties, disputes and new farmers always come to you."))),
    await packsPanel(),
    panel("Other model files", md.folder, table([{ h: "File", f: f => f.file }, { h: "Size", num: 1, f: f => f.gb + " GB" }, { h: "Verified for", f: f => f.tier || "-" }, { h: "Note", wrap: 1, f: f => f.note || "" }],
        md.files, { empty: "None. Dure's own models come in model packs (above)." })));
}
// Choose a model pack in Dure: it is streamed to the laptop's models folder, verified, then installed.
function packPicker() {
  const inp = el("input", { type: "file", accept: ".durepack", hidden: true });
  const bar = el("div", { class: "upbar", hidden: true }, el("i"));
  const msg = el("span", { class: "small muted" });
  const btn = el("button", { class: "primary", onclick: () => inp.click() }, "Choose a model pack…");
  inp.onchange = async () => {
    const f = inp.files && inp.files[0];
    if (!f) return;
    if (!/^[\w.-]{1,120}\.durepack$/.test(f.name)) { toast("Choose a .durepack file with a plain name", true); return; }
    try { await confirmPassword("Adding AI models changes how Dure reads messages, so Dure asks for your password again."); }
    catch (e) { toast(e.message, true); inp.value = ""; return; }
    btn.disabled = true; bar.hidden = false; msg.textContent = `Copying ${f.name}…`;
    const x = new XMLHttpRequest();
    x.open("POST", "/api/packs/upload");
    x.setRequestHeader("X-CSRF", CSRF); x.setRequestHeader("X-Filename", f.name); x.setRequestHeader("Content-Type", "application/octet-stream");
    x.upload.onprogress = (e) => { if (e.lengthComputable) { bar.firstChild.style.width = Math.round(e.loaded / e.total * 100) + "%"; msg.textContent = `Copying ${f.name}: ${Math.round(e.loaded / e.total * 100)}%`; } };
    x.onload = async () => {
      btn.disabled = false; bar.hidden = true;
      let r = {}; try { r = JSON.parse(x.responseText); } catch (e) { /* not JSON */ }
      if (x.status !== 200) { msg.textContent = ""; toast(r.detail || "The pack could not be copied", true); return; }
      msg.textContent = "Signature checked. Installing and testing the new models; this takes a few minutes.";
      await act(() => api("/api/packs/install", { file: r.file }), "Installing; this takes a few minutes");
    };
    x.onerror = () => { btn.disabled = false; bar.hidden = true; toast("The copy was interrupted", true); };
    x.send(f);
  };
  return el("div", { class: "picker" }, btn, inp, bar, msg);
}
async function packsPanel() {
  const P = await api("/api/packs");
  const job = P.job;
  const holder = el("section", { class: "panel" });
  holder.append(...[el("h3", {}, el("span", {}, "AI model packs"), el("span", { class: "muted" }, "update the AI without reinstalling Dure")),
    el("p", { class: "small" }, "In use: ",
      el("b", {}, "Small AI "), P.active.small_ai && P.active.small_ai.file ? P.active.small_ai.file : "not installed (the intent model reads alone)", " · ",
      el("b", {}, "photo grader "), P.active.photo && P.active.photo.pack ? "from " + P.active.photo.pack : P.active.photo && P.active.photo.file ? P.active.photo.file : "none", "."),
    packPicker(),
    el("p", { class: "small muted" }, "Download the .durepack file from Dure's Releases page on any computer and bring it on a USB stick. Choose it here: Dure checks the signature, tests the new models on their own checks and only then switches. The old pack stays, so you can go back. You can also copy pack files into ", el("b", {}, P.folder), "."),
    job ? el("div", { class: "alert " + (job.status === "failed" ? "critical" : job.status === "done" ? "info" : "warn") }, `${job.file}: ${job.step}`,
      job.result ? " (" + [["small_ai", "Small AI"], ["reader", "reader"], ["photo", "photos"]].filter(([k]) => job.result[k]).map(([k, l]) => `${l} ${job.result[k].correct}/${job.result[k].of}`).join(", ") + ")" : "") : null,
    P.files.length ? table([{ h: "File waiting", f: f => f.file }, { h: "Pack", f: f => f.pack || "-" }, { h: "Size", num: 1, f: f => f.mb ? f.mb + " MB" : "" },
      { h: "Notes", wrap: 1, f: f => f.ok ? f.notes : f.error }, { h: "", f: f => f.ok ? el("button", { class: "primary", onclick: () => act(() => api("/api/packs/install", { file: f.file }), "Installing; this takes a few minutes") }, "Install") : tag("refused", "bad") }], P.files) : null,
    el("h3", { style: "margin-top:12px" }, "Installed packs"),
    table([{ h: "Pack", f: p => p.pack }, { h: "Made", f: p => (p.created || "").slice(0, 10) }, { h: "Models", f: p => p.models.map(x => x.role).join(", ") },
      { h: "Notes", wrap: 1, f: p => p.notes }, { h: "", f: p => (P.chosen || (P.installed[0] || {}).pack) === p.pack ? tag("in use", "good") :
        el("button", { onclick: () => confirm(`Switch Dure's AI to ${p.pack}?`) && act(() => api("/api/packs/use", { pack: p.pack }), "Switched") }, "Use this") }],
      P.installed, { empty: "No packs installed." })].filter(Boolean));
  if (job && job.status === "running") setTimeout(() => { if (ROUTE[0] === "settings") render(false); }, 3000);
  return holder;
}
async function setNetwork() {
  const n = await api("/api/network");
  const on = el("input", { type: "checkbox", checked: n.enabled }), wx = el("input", { type: "checkbox", checked: n.weather }),
    pay = el("input", { value: n.payments_host, maxlength: 80, placeholder: "api.example-mobile-money.com" });
  return el("div", { class: "grid2" },
    panel("Internet access", "off by default", el("p", { class: "small" }, "Dure works without the internet. If you turn this on, Dure may contact only the services below, over HTTPS. Every other connection is blocked inside the program."),
      el("form", { class: "stack", onsubmit: (e) => { e.preventDefault(); act(() => api("/api/network", { enabled: on.checked, weather: wx.checked, payments_host: pay.value.trim() }), "Saved"); } },
        el("label", { style: "flex-direction:row;gap:8px;align-items:center" }, on, "Allow Dure to use the internet for these services"),
        el("label", { style: "flex-direction:row;gap:8px;align-items:center" }, wx, "Weather forecast for the market (Open-Meteo, no account, no personal data)"),
        el("label", {}, "Mobile-money provider (address of its API, once a contract exists)", pay),
        el("button", { class: "primary", type: "submit" }, "Save"))),
    panel("Connections", n.allowed.length ? "allowed: " + n.allowed.join(", ") : "nothing allowed", n.weather_error ? el("div", { class: "alert warn" }, "Last weather error: " + n.weather_error) : null,
      table([{ h: "When", f: r => r.at.slice(5) }, { h: "Service", f: r => r.host }, { h: "Result", f: r => tag(r.result, r.result === "ok" ? "good" : "bad") }, { h: "Note", wrap: 1, f: r => r.note }],
        n.log, { empty: "No connections yet." })));
}
async function setPhones() {
  const ph = ST.phones || {};
  const tp = ST.mode === "sim" ? await api("/api/testphone/status") : null;
  const testPanel = tp ? panel("Dure Test Phone", "simulation only",
    el("p", {}, tp.seen_seconds !== null && tp.seen_seconds < 20 ? tag(tp.playing ? "connected, playing " + tp.playing : "connected", "good")
      : tag(tp.paired ? "paired, not seen" : "not paired", tp.paired ? "warn" : "")),
    el("p", { class: "small" }, "An Android phone that texts this simulation as any virtual farmer, buyer or driver. It has no SIM and uses no internet: everything goes over the USB cable."),
    el("ol", { class: "small" }, el("li", {}, "On any Android phone (Android 11 or newer), turn on USB debugging and plug it into this laptop."),
      el("li", {}, "Press Connect test phone. Dure installs the app if the phone does not have it, and pairs it."),
      el("li", {}, "On the phone, choose who you are and text Dure.")),
    el("button", { class: "primary", onclick: () => act(() => api("/api/testphone/pair", {}), "Test phone connected") }, tp.paired ? "Connect again" : "Connect test phone")) : null;
  if (ST.mode === "sim") return el("div", { class: "grid2" }, testPanel,      // relay phones belong to the live market
    panel("SMS phones", "live market only", el("p", { class: "small muted" }, "The simulation texts its virtual farmers, buyers and drivers itself. The two relay phones are paired in the live market.")));
  return el("div", { class: "grid2" }, ...["sell", "buy"].map(ch => panel(ch === "sell" ? "Farmers' phone (sell number)" : "Buyers' and drivers' phone (buy number)", "",
    el("p", {}, (ph[ch] || {}).connected ? tag("connected", "good") : tag(ST.mode === "sim" ? "simulated" : "not connected", ST.mode === "sim" ? "" : "bad")),
    el("ol", { class: "small" }, el("li", {}, "Install the Dure Relay app on the phone and open it once."), el("li", {}, "Turn on USB debugging and plug the phone into this laptop."),
      el("li", {}, `Double-click "Pair ${ch} phone" in the Dure folder of the Start menu.`)))));
}
function themePanel() {
  const pick = async (t) => { try { localStorage.setItem("dure-theme", t); } catch (e) { } await api("/api/theme", { theme: t }).catch(() => { }); location.reload(); };
  return panel("Appearance", "this computer only", el("div", { class: "seg", role: "group" },
    el("button", { "aria-pressed": String(DARK), onclick: () => pick("dark") }, "Dark"),
    el("button", { "aria-pressed": String(!DARK), onclick: () => pick("light") }, "Light")));
}
async function setAccounts() {
  const users = await api("/api/users");
  const cur = el("input", { type: "password", maxlength: 128, required: true, autocomplete: "current-password" });
  const nw = el("input", { type: "password", minlength: 12, maxlength: 128, required: true, autocomplete: "new-password" });
  const un = el("input", { maxlength: 32, required: true }), up = el("input", { type: "password", minlength: 12, maxlength: 128, required: true });
  return el("div", { class: "grid2" }, themePanel(),
    panel("Operator accounts", "", table([{ h: "User", f: u => u.username }, { h: "Role", f: u => u.role }, { h: "Since", f: u => u.created_at }], users),
      el("form", { class: "form", onsubmit: async (e) => { e.preventDefault(); await act(() => api("/api/users", { username: un.value.trim(), password: up.value }), "Operator added"); up.value = ""; } },
        el("label", {}, "New operator", un), el("label", {}, "Password (12+)", up), el("button", { type: "submit" }, "Add"))),
    panel("Change my password", "other sessions are signed out", el("form", { class: "form", onsubmit: async (e) => { e.preventDefault();
      await act(() => api("/api/password", { current: cur.value, new: nw.value }), "Password changed"); cur.value = ""; nw.value = ""; } },
      el("label", {}, "Current password", cur), el("label", {}, "New password (12+)", nw), el("button", { class: "primary", type: "submit" }, "Change"))));
}
function setSimReset() {
  const go_ = async () => {
    if (!confirm("Reset the simulation? Everything in it (offers, auctions, messages, the five past weeks) is thrown away and a new simulation is prepared from today's date and time. It takes a few minutes. The live market is not touched.")) return;
    try {
      const r = await api("/api/mode", { reset_sim: true });
      if (r && r.preparing) simWait(() => { location.hash = "#/overview"; location.reload(); });
    } catch (e) { toast(e.message, true); }
  };
  return panel("Restart the simulation", "practice market only",
    el("p", { class: "small muted" }, "Clears the practice market and plays five new past weeks, so you can start again from a clean state. You stay signed in. The live market and its records are not touched."),
    el("button", { class: "ghost", style: "border-color:var(--cherry);color:var(--cherry)", onclick: go_ }, "Reset and run the simulation again"));
}
async function setBackup() {
  const pass = el("input", { type: "password", minlength: 12, maxlength: 256, required: true });
  const out = el("div");
  const runCheck = async () => {
    out.replaceChildren(el("p", { class: "small muted" }, "Checking…"));
    const r = await api("/api/integrity");
    out.replaceChildren(r.problems.length
      ? el("div", { class: "alert critical" }, el("b", {}, `${r.problems.length} problem${r.problems.length > 1 ? "s" : ""} found. `), "Nothing was changed. Show this to the person who supports Dure.",
          el("ul", {}, r.problems.slice(0, 20).map(p => el("li", {}, p))))
      : el("p", {}, tag("all consistent", "good"), ` ${r.lots} lots, ${r.settlements} payments and ${r.ledger} money movements agree, from the farmers' SMS to the ledger.`));
  };
  return el("div", { class: "grid2" },
    panel("Encrypted backup", "", el("p", { class: "small muted" }, "Writes an encrypted copy of all market data to the backups folder. Without the passphrase it cannot be opened."),
      el("form", { class: "form", onsubmit: async (e) => { e.preventDefault(); const r = await act(() => api("/api/backup", { passphrase: pass.value }), null, async () => { }); pass.value = ""; if (r) toast("Saved " + r.file); } },
        el("label", {}, "Passphrase (12+ characters)", pass), el("button", { class: "primary", type: "submit" }, "Create backup"))),
    panel("Check the records", "reads only, changes nothing", el("p", { class: "small muted" }, "Checks that every offer, auction result, payment and ledger entry agree with each other: farmers' minimums kept, kg and money adding up, every SMS handled."),
      el("button", { onclick: runCheck }, "Run the check"), out));
}
async function setAudit() {
  const a = await api("/api/audit");
  return el("div", { class: "page" },
    panel("Audit log", a.integrity.ok ? "intact" : "ALTERED", a.integrity.ok ? el("p", {}, tag("intact", "good"), ` ${a.integrity.checked} entries verified.`,
      a.integrity.fingerprint ? el("p", { class: "small muted" }, "Fingerprint for the paper logbook (every Saturday): ", el("b", { class: "num" }, a.integrity.fingerprint)) : null)
      : el("div", { class: "alert critical" }, `The audit log was altered at entry #${a.integrity.broken_at}. Treat later records as untrusted and report this.`)),
    panel("Who changed what", "", table([{ h: "Time", f: r => r.created_at }, { h: "User", f: r => r.username }, { h: "Action", f: r => words(r.action) }, { h: "Detail", wrap: 1, f: r => r.detail }], a.rows, { max: 480 })));
}

const PAGES = { plan: PAGES_plan, overview: PAGES_overview, today: PAGES_overview, deals: PAGES_deals, price: PAGES_price, registry: PAGES_people, people: PAGES_people, data: PAGES_registry, money: PAGES_money, settings: PAGES_settings };
boot();
