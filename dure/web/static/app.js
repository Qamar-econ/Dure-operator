// Dure operator console. Every piece of text from SMS or the database is set with textContent
// (never as HTML), so a message can never run as code in this page. Charts are SVG built node by node.
"use strict";

let CSRF = "";
let ST = null;               // /api/state: mode, clock, speed, tasks, phones, weather
let ROUTE = ["today"];
let timer = null;
let PHONE = null;            // the open phone panel: {pid, timer}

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
const money = (v) => v === null || v === undefined ? "-" : Math.abs(v) < 0.05 ? CUR() + "0.00" :
  CUR() + Number(v).toLocaleString("en", { minimumFractionDigits: Math.abs(v) >= 1000 ? 0 : 2, maximumFractionDigits: Math.abs(v) >= 1000 ? 0 : 2 });
const kg = (v) => v === null || v === undefined ? "-" : Math.round(v).toLocaleString("en") + " kg";
const n0 = (v) => v === null || v === undefined ? "-" : Math.round(v).toLocaleString("en");
const pct = (v) => v === null || v === undefined ? "-" : Math.round(v * 100) + "%";
const words = (s) => String(s || "").replace(/_/g, " ");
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
  if (r.status === 401) { stopTimers(); showAuth(false); throw new Error("Please sign in again."); }
  const ct = r.headers.get("content-type") || "";
  const data = ct.includes("json") ? await r.json() : await r.text();
  if (!r.ok) throw new Error(typeof data === "object" ? (Array.isArray(data.detail) ? data.detail.map(d => d.msg).join("; ") : data.detail) : data);
  return data;
}
function toast(msg, bad) {
  const t = el("div", { class: "toast" + (bad ? " bad" : ""), role: "status" }, msg);
  document.body.append(t); setTimeout(() => t.remove(), 4200);
}
async function act(fn, okMsg, after) {
  try { const r = await fn(); if (okMsg) toast(okMsg); if (after) await after(r); else await refresh(); return r; }
  catch (e) { toast(e.message, true); }
}
function table(cols, rows, opts = {}) {
  if (!rows || !rows.length) return el("p", { class: "muted" }, opts.empty || "Nothing here yet.");
  return el("div", { class: "tw", style: opts.max ? `max-height:${opts.max}px` : null }, el("table", {},
    el("thead", {}, el("tr", {}, cols.map(c => el("th", { class: c.num ? "num" : null }, c.h)))),
    el("tbody", {}, rows.map(r => el("tr", { class: opts.click ? "click" : null, onclick: opts.click ? () => opts.click(r) : null },
      cols.map(c => el("td", { class: (c.num ? "num " : "") + (c.wrap ? "wrap" : "") }, c.f(r))))))));
}
function panel(title, aside, ...kids) {
  return el("section", { class: "panel" }, title ? el("h3", {}, el("span", {}, title), aside ? el("span", { class: "muted" }, aside) : null) : null, ...kids);
}
function stopTimers() { clearInterval(timer); timer = null; if (PHONE) { clearInterval(PHONE.timer); } }

// ------------------------------------------------------------------ sign in and mode
async function boot() {
  const sc = ((location.search + location.hash).match(/setup=([\w-]+)/) || [])[1];
  if (sc) { sessionStorage.setItem("dure_setup", sc); history.replaceState(null, "", "/"); }
  const a = await api("/api/auth");
  const md = await api("/api/mode");
  if (a.user) { CSRF = a.csrf; startApp(); } else showAuth(a.setup, md.mode);
}
function showCodeField(mode) {
  $("auth-code-wrap").classList.remove("hidden");
  $("auth-code-help").textContent = "Dure could not pass the setup code automatically. Press Win+R, run: notepad %LOCALAPPDATA%\\Dure\\" +
    (mode === "sim" ? "demo" : "live") + "\\setup-code.txt  and paste the code here.";
}
async function switchMode(mode) {
  try { await api("/api/mode", { mode }); } catch (e) { toast(e.message, true); return; }
  stopTimers();
  document.body.replaceChildren(el("div", { class: "auth" }, el("div", { class: "auth-card" },
    el("div", { class: "brand" }, el("img", { class: "mark", src: "/static/icon.svg", alt: "" }), "Dure"),
    el("h2", {}, mode === "sim" ? "Starting the simulation" : "Starting the live market"),
    el("p", { class: "muted" }, mode === "sim" ? "Dure is building three past weeks of simulated trading so the charts have a history. This takes about 15 seconds."
      : "Dure is restarting with the live market and the phones."))));
  const t0 = Date.now();
  const poll = setInterval(async () => {
    try { const r = await fetch("/api/mode"); if (r.ok && (await r.json()).mode === mode) { clearInterval(poll); location.replace("/"); } } catch (e) { /* restarting */ }
    if (Date.now() - t0 > 120000) { clearInterval(poll); location.replace("/"); }
  }, 1500);
}
function showAuth(setup, mode) {
  $("app").classList.add("hidden"); $("auth").classList.remove("hidden");
  $("auth-title").textContent = setup ? "Create the operator account" : "Sign in";
  $("auth-help").textContent = setup ? "First start: choose a username and a password of at least 12 characters." : "";
  $("auth-btn").textContent = setup ? "Create account" : "Sign in";
  $("auth-pass2-wrap").classList.toggle("hidden", !setup);
  if (setup && !sessionStorage.getItem("dure_setup")) showCodeField(mode);
  document.querySelectorAll("#modepick button").forEach(b => {
    b.setAttribute("aria-pressed", String(b.dataset.mode === mode));
    b.onclick = () => { if (b.dataset.mode !== mode) switchMode(b.dataset.mode); };
  });
  $("auth-form").onsubmit = async (ev) => {
    ev.preventDefault(); $("auth-error").textContent = "";
    const username = $("auth-user").value.trim(), password = $("auth-pass").value;
    try {
      if (setup) {
        if (password !== $("auth-pass2").value) throw new Error("Passwords do not match.");
        const code = $("auth-code").value.trim() || sessionStorage.getItem("dure_setup") || "";
        const r = await fetch("/api/setup", { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ username, password, code }) });
        if (!r.ok) { const d = await r.json(); if (r.status === 403) showCodeField(mode); throw new Error(typeof d.detail === "string" ? d.detail : d.detail?.[0]?.msg || "Setup failed"); }
        sessionStorage.removeItem("dure_setup");
      }
      const r = await fetch("/api/login", { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username, password }) });
      const d = await r.json();
      if (!r.ok) throw new Error(typeof d.detail === "string" ? d.detail : "Sign-in failed");
      CSRF = d.csrf; $("auth-pass").value = ""; $("auth-pass2").value = "";
      startApp();
    } catch (e) { $("auth-error").textContent = e.message; }
  };
}

// ------------------------------------------------------------------ the shell
const NAV = [["today", "Today"], ["deals", "Deals"], ["people", "People"], ["registry", "Registry"], ["money", "Money"], ["settings", "Settings"]];
function readRoute() { ROUTE = (location.hash.replace(/^#\/?/, "") || "today").split("/").filter(Boolean); }
function go(...parts) { location.hash = "#/" + parts.join("/"); }
window.addEventListener("hashchange", () => { readRoute(); render(true); });

async function startApp() {
  $("auth").classList.add("hidden"); $("app").classList.remove("hidden");
  $("logout").onclick = async () => { try { await api("/api/logout", {}); } catch (e) { } location.reload(); };
  $("pause").onclick = () => {
    const on = !(ST && ST.paused);
    if (on && !confirm("Pause the market? Dure stops every automatic decision (auctions, trucks, payments to prepare) until you resume. SMS replies to farmers continue.")) return;
    act(() => api("/api/pause", { on }), on ? "Market paused" : "Market resumed");
  };
  document.querySelectorAll("#modeswitch button").forEach(b => b.onclick = () => {
    if (ST && b.dataset.mode === ST.mode) return;
    const msg = b.dataset.mode === "live" ? "Switch to the live market? Dure restarts and uses the real phones." :
      "Switch to the simulation? Dure restarts with virtual farmers and buyers. The live market keeps its data but stops until you come back.";
    if (confirm(msg)) switchMode(b.dataset.mode);
  });
  readRoute();
  await render(true);
  timer = setInterval(() => refresh(), 4000);
}

async function loadState() {
  ST = await api("/api/state");
  $("market-name").textContent = ST.market;
  document.querySelectorAll("#modeswitch button").forEach(b => b.setAttribute("aria-pressed", String(b.dataset.mode === ST.mode)));
  $("pause").setAttribute("aria-pressed", String(ST.paused));
  $("pause").textContent = ST.paused ? "Resume market" : "Pause market";
  $("nav").replaceChildren(...NAV.map(([k, label]) => el("a", { href: "#/" + k, "aria-current": ROUTE[0] === k ? "page" : null },
    label, k === "today" && ST.tasks ? el("span", { class: "count", title: "decisions waiting for you" }, ST.tasks) : null)));
  // clock and simulation speed
  const clock = $("clock");
  const speeds = [[0, "Stop"], [1, "1 h"], [3, "3 h"], [6, "6 h"], [24, "1 day"]];
  clock.replaceChildren(el("span", { class: "t", title: ST.mode === "sim" ? "simulated time" : "market time" }, dayhm(ST.now)),
    ST.mode === "sim" ? el("span", { class: "small muted", title: "how much market time passes in one real minute" }, "per minute") : null,
    ST.mode === "sim" ? el("div", { class: "speed", role: "group", "aria-label": "simulation speed: market time per real minute" },
      speeds.map(([v, l]) => el("button", { "aria-pressed": String(ST.speed === v), title: v ? `one real minute = ${l.replace("1 min = ", "")} in the market` : "stop the clock",
        onclick: () => act(() => api("/api/sim/speed", { minutes_per_second: v })) }, l))) : el("span", { class: "tag good" }, "live"));
  const b = [];
  if (ST.paused) b.push(el("div", { class: "banner paused" }, "The market is paused. No automatic decisions are made until you resume it."));
  if (ST.mode === "sim") b.push(el("div", { class: "banner sim" }, "Simulation: virtual farmers, buyers and drivers. Nothing here reaches real people."));
  if (ST.critical) b.push(el("div", { class: "banner crit" }, `${ST.critical} problem(s) need attention now.`,
    el("a", { href: "#/today", onclick: () => setTimeout(() => $("alerts") && $("alerts").scrollIntoView({ behavior: "smooth" }), 50) }, "See them")));
  $("banners").replaceChildren(...b);
}

let rendering = false;
async function render(fresh) {
  if (rendering) return; rendering = true;
  try {
    await loadState();
    const page = PAGES[ROUTE[0]] || PAGES.today;
    const y = window.scrollY;
    const content = await page(ROUTE.slice(1));
    $("main").replaceChildren(el("div", { class: "page" }, content));
    if (!fresh) window.scrollTo(0, y); else window.scrollTo(0, 0);
  } catch (e) { if (!String(e.message).includes("sign in")) toast(e.message, true); }
  finally { rendering = false; }
}
async function refresh() {
  // live pages refresh themselves; pages with forms only refresh the header strip
  if (document.activeElement && ["INPUT", "SELECT", "TEXTAREA"].includes(document.activeElement.tagName)) { await loadState().catch(() => { }); return; }
  if (["today", "deals", "money"].includes(ROUTE[0]) && !document.querySelector(".drawer")) return render(false);
  await loadState().catch(() => { });
}

// ------------------------------------------------------------------ tasks (decisions the AI hands to a person)
function taskCard(t, compact) {
  const urgent = /critical|drop|not prepaid/i.test(t.reason) || t.action === "buyer_not_prepaid";
  const decide = (approve) => {
    if (t.money && approve && !confirm(`${t.approve_label}: ${t.reason}`)) return;
    act(() => api(`/api/approvals/${t.id}`, { approve }), approve ? `${t.approve_label}: done` : "Noted");
  };
  return el("article", { class: `task ${t.category}${urgent ? " urgent" : ""}` },
    el("div", { class: "t" }, el("span", {}, t.title), el("span", { class: "muted small" }, ago(t.created_at))),
    el("div", { class: "why" }, t.reason),
    el("div", { class: "acts" },
      el("button", { class: "primary", onclick: () => decide(true) }, t.approve_label),
      el("button", { onclick: () => decide(false) }, t.reject_label),
      t.deal_id ? el("button", { class: "ghost", onclick: () => go("deals", t.deal_id) }, "Open deal") : null,
      t.person_id && !compact ? el("button", { class: "ghost", onclick: () => openPerson(t.person_id) }, "Open person") : null));
}

// ------------------------------------------------------------------ charts
function weekStrip(cal) {
  const W = 1000, H = 150, x0 = 0;
  const start = dt(cal.start), end = dt(cal.end), span = end - start;
  const X = (s) => x0 + Math.max(0, Math.min(1, (dt(s) - start) / span)) * W;
  const lanes = { pool: 0, vote: 0, pickup: 0, pay: 0, survey: 1, auction: 1, confirm: 1, express: 1, truck: 2 };
  const color = { pool: "#c9a66b", survey: "#8fa39a", auction: "#2f6b4f", confirm: "#5b8f73", vote: "#b7791f", truck: "#3e7cb1", pickup: "#7a4a33", pay: "#234f3b", express: "#b8322a" };
  const laneName = ["Farmers", "Buyers", "Trucks"];
  const now = dt(cal.now);
  const g = svg("svg", { viewBox: `0 0 ${W} ${H}`, class: "weekstrip", role: "img", "aria-label": "This week's market calendar" });
  cal.days.forEach((d, i) => {
    const x = i * W / 7;
    g.append(svg("rect", { x, y: 0, width: W / 7, height: H, fill: i % 2 ? "#f7f9f6" : "#ffffff" }),
      svg("text", { x: x + 8, y: 16, "font-size": 13, fill: "#44524a", "font-weight": 600 }, d.name));
  });
  laneName.forEach((n, i) => g.append(svg("text", { x: W - 6, y: 40 + i * 36, "font-size": 11, fill: "#9aa69e", "text-anchor": "end" }, n)));
  for (const b of cal.blocks) {
    const a = X(b.start), z = Math.max(X(b.end), a + 6), y = 28 + lanes[b.kind] * 36;
    const past = dt(b.end) < now, cur = dt(b.start) <= now && now < dt(b.end);
    g.append(svg("g", {},
      svg("rect", { x: a, y, width: z - a, height: 24, rx: 6, fill: color[b.kind] || "#888", opacity: past ? 0.35 : cur ? 1 : 0.8 },
        svg("title", {}, `${b.label}: ${dayhm(b.start)} to ${dayhm(b.end)}`)),
      z - a > 70 ? svg("text", { x: a + 7, y: y + 16, "font-size": 12.5, fill: "#fff", "font-weight": 500 }, b.label) : null));
  }
  if (now >= start && now < end) {
    const x = X(cal.now);
    g.append(svg("line", { x1: x, x2: x, y1: 20, y2: H - 4, stroke: "#b8322a", "stroke-width": 2 }),
      svg("circle", { cx: x, cy: 22, r: 4, fill: "#b8322a" }),
      svg("text", { x: Math.min(x + 6, W - 40), y: H - 6, "font-size": 12, fill: "#b8322a", "font-weight": 600 }, "now " + hm(cal.now)));
  }
  const legend = el("div", { class: "legend", style: "margin-top:6px" }, [["pool", "Farmers offer"], ["survey", "Buyer survey"], ["auction", "Bidding"], ["vote", "Farmers decide"],
    ["truck", "Trucks"], ["pickup", "Pickup & check"], ["pay", "Payments"], ["express", "Express deal"]].map(([k, l]) => el("span", {}, el("i", { style: `background:${color[k]}` }), l)));
  return el("div", {}, g, legend);
}

function supplyDemand(pool) {
  // mirrored bars per grade: what farmers offered (left) and what buyers asked for (right)
  const rows = ["A", "B", "C", "any"].map(gr => ({ g: gr, s: gr === "any" ? 0 : (pool.supply[gr] || 0), d: (pool.demand[gr] || {}).kg || 0,
    top: (pool.demand[gr] || {}).top_price, buyers: (pool.demand[gr] || {}).buyers || 0 }));
  const max = Math.max(1, ...rows.map(r => Math.max(r.s, r.d)));
  const W = 640, rowH = 40, H = rows.length * rowH + 30, mid = 320, half = 230;
  const g = svg("svg", { viewBox: `0 0 ${W} ${H}`, class: "chart", role: "img", "aria-label": "Coffee offered and buyer demand by grade" });
  g.append(svg("text", { x: mid - 12, y: 14, "text-anchor": "end", "font-size": 12, fill: "#6b786f" }, "offered by farmers"),
    svg("text", { x: mid + 12, y: 14, "font-size": 12, fill: "#6b786f" }, "asked for by buyers"));
  const col = { A: "#2f6b4f", B: "#c9a66b", C: "#8a5a44", any: "#8fa39a" };
  rows.forEach((r, i) => {
    const y = 24 + i * rowH, ws = r.s / max * half, wd = r.d / max * half;
    g.append(svg("rect", { x: mid - 8 - ws, y, width: ws, height: 24, rx: 5, fill: col[r.g] }),
      svg("rect", { x: mid + 8, y, width: wd, height: 24, rx: 5, fill: col[r.g], opacity: 0.45 }),
      svg("text", { x: mid, y: y + 16, "text-anchor": "middle", "font-size": 13, "font-weight": 600, fill: "#1d2a23" }, r.g === "any" ? "mix" : r.g),
      r.s ? svg("text", { x: mid - 14 - ws, y: y + 16, "text-anchor": "end", "font-size": 13, fill: "#1d2a23" }, kg(r.s)) : null,
      r.d ? svg("text", { x: mid + 14 + wd, y: y + 16, "font-size": 13, fill: "#1d2a23" },
        `${kg(r.d)}${r.top ? ", up to " + money(r.top) : ""}${r.buyers ? ` (${r.buyers} buyer${r.buyers > 1 ? "s" : ""})` : ""}`) : null);
  });
  return g;
}

function priceBands(est, reference) {
  const gs = Object.entries(est.grades || {});
  if (!gs.length) return el("p", { class: "muted" }, "No prices yet: enter a reference price in Settings.");
  const lo = Math.min(...gs.map(([, e]) => e.low), reference || Infinity) * 0.95, hi = Math.max(...gs.map(([, e]) => e.high), reference || 0) * 1.05;
  const W = 320, H = gs.length * 50 + 10, x = (v) => 34 + (v - lo) / (hi - lo) * (W - 60);
  const col = { A: "#2f6b4f", B: "#c9a66b", C: "#8a5a44" };
  const g = svg("svg", { viewBox: `0 0 ${W} ${H}`, class: "chart", role: "img", "aria-label": "Fair price estimate by grade" });
  gs.forEach(([gr, e], i) => {
    const y = 14 + i * 46;
    g.append(svg("text", { x: 0, y: y + 14, "font-size": 15, "font-weight": 600, fill: col[gr] }, gr),
      svg("line", { x1: 40, x2: W - 20, y1: y + 10, y2: y + 10, stroke: "#eef1ec", "stroke-width": 2 }),
      svg("rect", { x: x(e.low), y: y + 3, width: Math.max(4, x(e.high) - x(e.low)), height: 14, rx: 7, fill: col[gr], opacity: 0.25 }),
      svg("circle", { cx: x(e.price), cy: y + 10, r: 7, fill: col[gr] }, svg("title", {}, `${money(e.low)} to ${money(e.high)}\n` + e.why.join("\n"))),
      svg("text", { x: x(e.price), y: y + 36, "text-anchor": "middle", "font-size": 16, fill: "#1d2a23", "font-weight": 600 }, money(e.price)));
  });
  return g;
}

function trendChart(weeks) {
  const rows = weeks.filter(w => w.offered_kg || w.sold_kg);
  if (!rows.length) return el("p", { class: "muted" }, "The first week's trades will show here.");
  const W = 640, H = 210, L = 46, R = 46, B = 26, T = 12, bw = (W - L - R) / rows.length;
  const kmax = Math.max(...rows.map(r => r.offered_kg)) * 1.1 || 1;
  const ps = rows.flatMap(r => [r.avg_price, r.reference]).filter(v => v);
  const pmin = Math.min(...ps) * 0.92, pmax = Math.max(...ps) * 1.05;
  const yk = (v) => H - B - v / kmax * (H - B - T), yp = (v) => H - B - (v - pmin) / (pmax - pmin || 1) * (H - B - T);
  const g = svg("svg", { viewBox: `0 0 ${W} ${H}`, class: "chart", role: "img", "aria-label": "Coffee offered and sold, and price paid, by week" });
  rows.forEach((r, i) => {
    const x = L + i * bw;
    g.append(svg("rect", { x: x + bw * 0.18, y: yk(r.offered_kg), width: bw * 0.64, height: H - B - yk(r.offered_kg), fill: "#eadbbd", rx: 4 },
      svg("title", {}, `${r.week}: ${kg(r.offered_kg)} offered, ${kg(r.sold_kg)} sold`)),
      svg("rect", { x: x + bw * 0.18, y: yk(r.sold_kg), width: bw * 0.64, height: H - B - yk(r.sold_kg), fill: "#c9a66b", rx: 4 }),
      svg("text", { x: x + bw / 2, y: H - 8, "text-anchor": "middle", "font-size": 12, fill: "#6b786f" }, r.week));
  });
  const line = (key, color, dash) => {
    const pts = rows.map((r, i) => r[key] ? [L + i * bw + bw / 2, yp(r[key])] : null).filter(Boolean);
    if (pts.length < 1) return null;
    return svg("g", {}, svg("polyline", { points: pts.map(p => p.join(",")).join(" "), fill: "none", stroke: color, "stroke-width": 2.5, "stroke-dasharray": dash || null }),
      pts.map(p => svg("circle", { cx: p[0], cy: p[1], r: 3.5, fill: color })));
  };
  g.append(line("reference", "#8fa39a", "5 4"), line("avg_price", "#2f6b4f"));
  g.append(svg("text", { x: 4, y: T + 8, "font-size": 11, fill: "#9aa69e" }, kg(kmax / 1.1)),
    svg("text", { x: W - 4, y: yp(pmax) + 10, "font-size": 11, fill: "#2f6b4f", "text-anchor": "end" }, money(pmax)),
    svg("text", { x: W - 4, y: yp(pmin), "font-size": 11, fill: "#2f6b4f", "text-anchor": "end" }, money(pmin)));
  return el("div", {}, g, el("div", { class: "legend" }, el("span", {}, el("i", { style: "background:#eadbbd" }), "offered"),
    el("span", {}, el("i", { style: "background:#c9a66b" }), "sold"), el("span", {}, el("i", { style: "background:#2f6b4f" }), "average price paid to farmers"),
    el("span", {}, el("i", { style: "background:#8fa39a" }), "reference price")));
}

function weatherIcon(kind, night) {
  const g = svg("svg", { viewBox: "0 0 120 120", width: 110, height: 110, role: "img", "aria-label": kind });
  if (kind === "sun") {
    if (night) g.append(svg("path", { d: "M74 30a34 34 0 1 0 18 52a28 28 0 1 1-18-52z", fill: "#f0d58a" }));
    else g.append(svg("g", { class: "sunrays" }, Array.from({ length: 8 }, (_, i) => svg("rect", { x: 57, y: 14, width: 6, height: 16, rx: 3, fill: "#f2b84b", transform: `rotate(${i * 45} 60 60)` }))),
      svg("circle", { cx: 60, cy: 60, r: 22, fill: "#f6c445" }));
  } else {
    if (kind === "cloud") g.append(svg("circle", { cx: 40, cy: 44, r: 16, fill: "#f6c445", opacity: night ? 0 : 1 }));
    g.append(svg("g", { class: "cloud" }, svg("path", { d: "M30 78a18 18 0 0 1 4-35a24 24 0 0 1 45-6a17 17 0 0 1 12 33z", fill: kind === "storm" ? "#8e9aa6" : "#c8d3dc" })));
    if (kind === "rain" || kind === "storm") g.append(svg("g", {}, [42, 56, 70, 84].map(x => svg("line", { class: "drop", x1: x, x2: x - 4, y1: 84, y2: 96, stroke: "#3e7cb1", "stroke-width": 3, "stroke-linecap": "round" }))));
    if (kind === "storm") g.append(svg("path", { class: "bolt", d: "M62 80l-8 16h8l-4 14l14-20h-8l6-10z", fill: "#f2b84b" }));
  }
  return g;
}
function weatherPanel(w) {
  if (!w) return panel("Weather", "", el("p", { class: "muted" }, ST.mode === "sim" ? "The forecast appears once the simulated clock runs." :
    "Turn on the weather service in Settings, Network, to see the forecast for the market."));
  const n = w.now;
  return panel("Weather", w.source,
    el("div", { class: "weather" }, weatherIcon(n.kind, n.night),
      el("div", {}, el("div", { class: "now" }, n.temp !== null && n.temp !== undefined ? Math.round(n.temp) + "°" : ""),
        el("div", {}, cap(n.text)), w.rain_soon ? el("div", { class: "tag warn" }, "Heavy rain likely within 48 h: lots at risk get storage advice") : null)),
    el("div", { class: "wdays" }, w.days.map(d => el("div", { class: "wday" + (d.rain_prob >= 60 ? " wet" : "") },
      el("b", {}, DAYS[(new Date(d.date).getDay() + 6) % 7]), `${Math.round(d.tmax)}° / ${Math.round(d.tmin)}°`, el("div", {}, `rain ${d.rain_prob}%`)))));
}
function dots(stage) { return el("div", { class: "dots", "aria-hidden": "true" }, Array.from({ length: 9 }, (_, i) => el("i", { class: i < stage ? "done" : i === stage ? "now" : "" }))); }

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
const PAGES_today = async function () {
  const h = await api("/api/home");
  const cal = h.calendar, pool = h.pool;
  const kpis = el("div", { class: "kpis" },
    pool ? [kpi(kg(Object.values(pool.supply).reduce((a, b) => a + b, 0)), "in this week's pool"),
      kpi(n0(Object.values(pool.demand).reduce((a, d) => a + (d.kg || 0), 0)) + " kg", "asked for by buyers")] : null,
    kpi(money(h.money.escrow), "held for farmers and drivers"), kpi(money(h.money.owed_farmers), "owed to farmers"),
    kpi(money(h.money.paid_this_week), "paid to farmers this week"));
  const left = el("div", { class: "page" },
    el("div", { class: "hero" }, el("div", { class: "when" }, `${longDate(cal.now)}, week ${cal.week.replace("W", "")}`),
      el("div", { class: "say" }, sayNow(h)), kpis),
    panel("This week", "", weekStrip(cal)),
    el("div", { class: "grid3" },
      el("div", { style: "grid-column: span 2" }, pool ? panel("Pool and demand", `auction needs ${kg(pool.min_auction_kg)}`, supplyDemand(pool), planChips(pool.plan))
        : panel("Deals this week", "", dealCards(h.current.concat(h.recent)))),
      weatherPanel(h.weather)),
    el("div", { class: "grid3" },
      panel("Fair price today", "estimate per kg", priceBands(h.estimate), el("p", { class: "small muted" },
        h.estimate.learned ? `Price response to supply learned from this market (${h.estimate.elasticity}).` : "Uses past clearing prices and buyers' survey answers. Hover a dot for the reasons.")),
      pool ? panel("Deals", "", dealCards(h.current.concat(h.recent))) : panel("People", "", peopleCounts(h.people)),
      panel("Money", "", moneyBars(h))),
    el("div", { class: "grid2" }, panel("Coffee and prices by week", "", trendChart(h.trends.weeks)), panel("Does Dure pay for itself?", "fees and subscriptions minus SMS cost", econChart(h.economics))));
  const rail = el("aside", { class: "rail" },
    el("div", { class: "rail-head" }, el("h3", {}, "Needs you"), el("span", { class: "muted small" }, h.tasks.length ? `${ST.tasks} waiting` : "")),
    h.tasks.length ? h.tasks.map(t => taskCard(t, true)) : el("div", { class: "empty-rail" }, "Nothing waits for you. Dure will put decisions here."),
    ST.tasks > h.tasks.length ? el("a", { href: "#/today/tasks", onclick: (e) => { e.preventDefault(); openTasks(); } }, `See all ${ST.tasks}`) : null,
    h.alerts.length ? el("div", { id: "alerts" }, el("h3", {}, "Alerts"), el("div", { class: "stack" }, h.alerts.slice(0, 6).map(a => el("div", { class: "alert " + a.level }, a.text))),
      el("button", { class: "ghost small", onclick: () => act(() => api("/api/alerts/seen", {}), "Cleared") }, "Mark all as seen")) : null,
    el("div", {}, el("h3", {}, "What Dure did"), journal(h.journal)));
  return el("div", { class: "cols" }, left, rail);
};
function kpi(v, l) { return el("div", { class: "kpi" }, el("div", { class: "fig" }, v), el("div", { class: "lab" }, l)); }
function planChips(plan) {
  if (!plan || !plan.books) return null;
  return el("div", { class: "stack", style: "margin-top:10px" }, el("div", { class: "small muted" }, "If the auction opened now, Dure would sell:"),
    el("div", { class: "row" }, Object.entries(plan.books).map(([b, p]) => el("span", { class: "tag " + (p.open ? "good" : ""), title: p.reason },
      `${b === "blended" ? "Mixed lot" : "Grade " + b.slice(-1)}: ${p.open ? kg(p.kg || p.supply_kg) : "joins the mixed lot"}`))));
}
function dealCards(list) {
  if (!list.length) return el("p", { class: "muted" }, "No deals yet this week.");
  return el("div", { class: "stack" }, list.slice(0, 5).map(d => el("button", { class: "dcard", onclick: () => go("deals", d.id) },
    el("div", { class: "l" }, el("span", {}, d.label), el("span", { class: "small muted" }, d.stage_name)), dots(d.stage),
    el("div", { class: "small muted" }, `${kg(d.kg)} from ${d.farmers} farms${d.avg_price ? `, ${money(d.avg_price)}/kg` : ""}${d.issues ? `, ${d.issues} decision(s) waiting` : ""}`))));
}
function peopleCounts(p) {
  return el("div", { class: "facts" }, [["farmer", "farmers"], ["buyer", "buyers"], ["driver", "drivers"]].map(([k, l]) =>
    el("a", { class: "fact", href: "#/people/" + k }, el("div", { class: "fig" }, p[k] || 0), el("div", { class: "lab" }, l))));
}
function moneyBars(h) {
  const m = h.money;
  const rows = [["Held in escrow", m.escrow, "#3e7cb1"], ["Owed to farmers", m.owed_farmers, "#b7791f"], ["Paid this week", m.paid_this_week, "#2f6b4f"]];
  const max = Math.max(1, ...rows.map(r => r[1]));
  return el("div", { class: "stack" }, rows.map(([l, v, c]) => el("div", {},
    el("div", { class: "row", style: "justify-content:space-between" }, el("span", { class: "small" }, l), el("b", { class: "num" }, money(v))),
    el("div", { style: `height:8px;border-radius:4px;background:#eef1ec` }, el("div", { style: `height:8px;border-radius:4px;background:${c};width:${Math.round(v / max * 100)}%` })))),
    el("a", { href: "#/money", class: "small" }, "Open the money ledger"));
}
function econChart(weeks) {
  const rows = weeks.filter(w => w.fees || w.sms);
  if (!rows.length) return el("p", { class: "muted" }, "Shows once deals have been invoiced.");
  const W = 520, H = 170, B = 24, bw = (W - 20) / rows.length, max = Math.max(1, ...rows.map(r => Math.max(r.fees + r.subscriptions, r.sms_cost)));
  const y = (v) => (H - B) - v / max * (H - B - 10);
  const g = svg("svg", { viewBox: `0 0 ${W} ${H}`, class: "chart" });
  rows.forEach((r, i) => {
    const x = 10 + i * bw;
    g.append(svg("rect", { x: x + bw * .15, y: y(r.fees + r.subscriptions), width: bw * .32, height: (H - B) - y(r.fees + r.subscriptions), fill: "#2f6b4f", rx: 3 },
      svg("title", {}, `${r.week}: fees ${money(r.fees)}, subscriptions ${money(r.subscriptions)}`)),
      svg("rect", { x: x + bw * .52, y: y(r.sms_cost), width: bw * .32, height: (H - B) - y(r.sms_cost), fill: "#b8322a", opacity: .7, rx: 3 },
        svg("title", {}, `${r.week}: ${r.sms} SMS cost ${money(r.sms_cost)}`)),
      svg("text", { x: x + bw / 2, y: H - 6, "text-anchor": "middle", "font-size": 12, fill: "#6b786f" }, r.week));
  });
  const net = rows.reduce((a, r) => a + r.net, 0);
  return el("div", {}, g, el("div", { class: "legend" }, el("span", {}, el("i", { style: "background:#2f6b4f" }), "Dure income"),
    el("span", {}, el("i", { style: "background:#b8322a" }), "SMS cost"), el("b", { class: "num" }, `net ${money(net)} over ${rows.length} weeks`)));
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
function journal(rows) {
  if (!rows.length) return el("p", { class: "muted" }, "Dure's decisions and reasons will appear here.");
  return el("div", { class: "journal" }, rows.map(r => el("div", { class: "jrow" }, el("div", { class: "tm" }, dayhm(r.created_at)),
    el("div", {}, el("div", { class: "what" }, ACTION_WORDS[r.action] || cap(r.action),
      tag(r.verdict === "approve" ? "asked you" : r.verdict === "auto" ? "done" : r.verdict === "notify" ? "done, told you" : r.verdict, r.verdict),
      r.source === "brain" ? tag("AI brain", "notify") : null),
      el("div", { class: "why" }, r.reason)))));
}
async function openTasks() {
  const t = await api("/api/tasks");
  drawer(el("div", { class: "stack" }, el("h2", {}, "Decisions waiting for you"),
    t.open.length ? t.open.map(x => taskCard(x)) : el("p", { class: "muted" }, "Nothing waits for you."),
    el("h3", { style: "margin-top:16px" }, "Decided recently"),
    table([{ h: "When", f: r => dayhm(r.created_at) }, { h: "Decision", f: r => r.title }, { h: "Result", f: r => tag(r.status, r.status === "approved" ? "good" : "") },
      { h: "By", f: r => r.resolved_by || "" }, { h: "Why", wrap: 1, f: r => r.reason }], t.done)));
}

// ------------------------------------------------------------------ drawer (person, tasks)
function drawer(content, onclose) {
  closeDrawer();
  const scrim = el("div", { class: "scrim", onclick: () => closeDrawer() });
  const d = el("aside", { class: "drawer", role: "dialog", "aria-modal": "true" },
    el("button", { class: "ghost close", onclick: () => closeDrawer(), "aria-label": "Close" }, "Close"), content);
  d._onclose = onclose;
  document.body.append(scrim, d);
  d.querySelector("button, a, input")?.focus();
}
function closeDrawer() {
  document.querySelectorAll(".drawer").forEach(d => { if (d._onclose) d._onclose(); d.remove(); });
  document.querySelectorAll(".scrim").forEach(s => s.remove());
}
document.addEventListener("keydown", (e) => { if (e.key === "Escape") { if (PHONE) closePhone(); else closeDrawer(); } });

// ------------------------------------------------------------------ Deals
const STAGES = ["Pooling", "Products", "Bidding", "Buyers confirm", "Farmers decide", "Trucks", "Pickup & check", "Payment", "Closed"];
async function PAGES_deals(args) {
  const weeks = await api("/api/deals");
  const all = weeks.flatMap(w => w.deals);
  let id = args[0] || (all.find(d => d.stage < 8) || all[0] || {}).id;
  const list = el("nav", { class: "deal-list", "aria-label": "deals by week" }, weeks.filter(w => w.deals.length).map(w => el("div", { class: "wk" },
    el("div", { class: "muted" }, `Week ${w.week.replace("W", "")}`),
    w.deals.map(d => el("button", { class: "dcard", "aria-current": String(String(d.id) === String(id)), onclick: () => go("deals", d.id) },
      el("div", { class: "l" }, el("span", {}, d.kind === "pool" ? "Pool (forming)" : d.label + (d.kind === "express" ? " express" : "")),
        el("span", { class: "small muted" }, d.stage_name)), dots(d.stage),
      el("div", { class: "small muted" }, `${kg(d.kg)}, ${d.farmers} farms${d.buyers ? `, ${d.buyers} buyers` : ""}${d.issues ? `, ${d.issues} waiting` : ""}`))))));
  if (!id) return el("div", { class: "panel" }, el("p", {}, "No deals yet. The first pool forms when the week opens on Monday."));
  const d = await api("/api/deals/" + id);
  return el("div", { class: "deals-layout" }, list, dealView(d, args[1] || "summary"));
}
function stepper(stage) {
  return el("div", { class: "stepper" }, STAGES.map((s, i) => el("div", { class: "step " + (i < stage ? "done" : i === stage ? "now" : "") }, s)));
}
function dealView(d, tab) {
  const s = d.summary;
  const isPool = s.kind === "pool";
  const tabs = isPool ? [["summary", "Pool"], ["lots", "Offers"]] :
    [["summary", "Summary"], ["lots", "Lots"], ["bids", "Bids"], ["money", "Buyers & money"], ["trucks", "Trucks"], ["check", "Intake check"], ["journal", "Why"]];
  const body = { summary: dealSummary, lots: dealLots, bids: dealBids, money: dealMoney, trucks: dealTrucks, check: dealCheck, journal: dealJournal }[tab] || dealSummary;
  return el("div", { class: "page" },
    el("div", { class: "hero" }, el("div", { class: "when" }, `Week ${s.week.replace("W", "")}${s.kind === "express" ? ", express deal" : ""}`),
      el("div", { class: "say" }, isPool ? "This week's pool" : `Deal ${s.label}`),
      el("div", { class: "kpis" }, kpi(kg(s.kg), "offered"), kpi(n0(s.farmers), "farms"),
        isPool ? kpi(n0(s.buyers), "buyers answered the survey") : [kpi(kg(s.sold_kg), "sold"), kpi(s.avg_price ? money(s.avg_price) : "-", "average price per kg"),
          kpi(money(s.value), "paid to farmers (value)"), kpi(n0(s.bidders), "buyers bid")])),
    stepper(s.stage),
    el("div", { class: "tabs", role: "tablist" }, tabs.map(([k, l]) => el("button", { role: "tab", "aria-selected": String(k === tab), onclick: () => go("deals", s.id, k) }, l))),
    body(d));
}
function dealSummary(d) {
  if (d.summary.kind === "pool") {
    return el("div", { class: "page" },
      el("div", { class: "grid2" }, panel("Offered and asked for", "", supplyDemand(d), planChips(d.plan)),
        panel("Buyers' answers to the demand survey", "", table([{ h: "Buyer", f: r => r.buyer }, { h: "Grade", f: r => gdot(r.grade) },
          { h: "Kg", num: 1, f: r => n0(r.kg) }, { h: "Up to", num: 1, f: r => r.price ? money(r.price) : "open" }, { h: "Their words", wrap: 1, f: r => r.text || "" }],
          d.demand_rows, { empty: "No answers yet. Buyers get the survey on Monday and a reminder on Wednesday." }))),
      panel("When this pool is auctioned", "", el("p", {}, `Bidding closes ${dayhm(d.times.round1_close)} (round 1) and ${dayhm(d.times.round2_close)} (round 2). Farmers decide by ${dayhm(d.times.vote_close)}.`)));
  }
  const books = Object.entries(d.books);
  return el("div", { class: "page" },
    el("div", { class: "grid2" },
      panel("Products sold in this deal", d.plan.surveyed ? "sized to the buyers' survey" : "no survey answers", productChart(d)),
      panel("How the price compares", "best execution", bestExecution(d))),
    el("div", { class: "grid2" },
      panel("Farmers' answers", "", voteBar(d.votes)),
      panel("Money", "", el("div", { class: "facts" }, fact(money(d.money.invoiced), "invoiced to buyers"), fact(money(d.money.in), "received into escrow"),
        fact(money(d.money.out.payout_farmer), "paid to farmers"), fact(money(d.money.out.payout_driver), "paid to drivers"), fact(money(d.money.out.fee), "Dure fee"),
        fact(money(d.money.escrow), "still held")))),
    books.length ? null : el("p", { class: "muted" }, "No products."));
}
function signedPct(v) { const r = Math.round(v * 100); return (r > 0 ? "+" : r < 0 ? "−" : "") + Math.abs(r) + "%"; }
const ACCOUNT = (a, names) => a === "escrow" ? "Escrow" : a === "dure:fees" ? "Dure" : names || a;
function fact(v, l) { return el("div", { class: "fact" }, el("div", { class: "fig" }, v), el("div", { class: "lab" }, l)); }
function productChart(d) {
  const rows = Object.entries(d.books).map(([b, x]) => ({ b, supply: x.supply_kg, demand: (x.plan || {}).demand_kg || 0, clear: x.clearing, reserve: x.reserve,
    bids: x.bids, reason: (x.plan || {}).reason }));
  return el("div", { class: "stack" }, rows.map(r => {
    const top = r.bids.length ? Math.max(...r.bids.map(b => b.price)) : null;
    return el("div", { class: "stack", style: "gap:4px;padding-bottom:8px;border-bottom:1px solid #eef1ec" },
      el("div", { class: "row", style: "justify-content:space-between" }, el("b", {}, r.b === "blended" ? "Mixed lot (all grades)" : "Grade " + r.b.slice(-1)),
        el("span", { class: "num" }, r.clear ? `cleared ${money(r.clear)}/kg` : top ? `best bid ${money(top)}` : "no bids")),
      el("div", { class: "small muted" }, `${kg(r.supply)} offered, ${r.demand ? kg(r.demand) + " asked for" : "no survey demand"}, ${new Set(r.bids.map(b => b.buyer_id)).size} bidder(s)${r.reserve ? `, reserve ${money(r.reserve)}` : ""}`),
      r.reason ? el("div", { class: "small" }, r.reason) : null);
  }));
}
function bestExecution(d) {
  const rows = Object.entries(d.books).filter(([, x]) => x.clearing);
  if (!rows.length) return el("p", { class: "muted" }, "Prices appear when bidding closes.");
  return table([{ h: "Product", f: ([b]) => b === "blended" ? "Mixed lot" : "Grade " + b.slice(-1) }, { h: "Cleared", num: 1, f: ([, x]) => money(x.clearing) },
    { h: "Reserve", num: 1, f: ([, x]) => x.reserve ? money(x.reserve) : "-" },
    { h: "vs reserve", num: 1, f: ([, x]) => x.reserve ? signedPct(x.clearing / x.reserve - 1) : "-" },
    { h: "Bidders", num: 1, f: ([, x]) => new Set(x.bids.map(b => b.buyer_id)).size }], rows);
}
function voteBar(v) {
  const tot = Object.values(v).reduce((a, b) => a + b, 0) || 1;
  const parts = [["yes", "sold", "#2f6b4f"], ["priced", "still deciding", "#b7791f"], ["no", "said no", "#8a5a44"], ["unsold", "no buyer", "#c8d1c6"]];
  return el("div", {}, el("div", { style: "display:flex;height:22px;border-radius:6px;overflow:hidden" },
    parts.map(([k, , c]) => v[k] ? el("div", { style: `width:${v[k] / tot * 100}%;background:${c}`, title: `${v[k]} ${k}` }) : null)),
    el("div", { class: "legend", style: "margin-top:8px" }, parts.map(([k, l, c]) => el("span", {}, el("i", { style: `background:${c}` }), `${v[k] || 0} ${l}`))));
}
function lotsTable(lots, withPhoto) {
  return table([
    { h: "Lot", f: l => l.code }, { h: "Farmer", f: l => l.farmer }, { h: "Village", f: l => l.village || "" }, { h: "Kg", num: 1, f: l => n0(l.kg) },
    { h: "Farmer said", f: l => gdot(l.stated_grade) }, { h: "Photo", f: l => l.photo_grade ? el("span", {}, gdot(l.photo_grade), " ", Math.round((l.photo_conf || 0) * 100) + "%") : withPhoto ? photoButton(l.code) : "-" },
    { h: "Checked", f: l => gdot(l.final_grade) }, { h: "Asks", num: 1, f: l => l.ask_price ? money(l.ask_price) : "any" },
    { h: "Price", num: 1, f: l => l.offered_price ? money(l.offered_price) : "-" }, { h: "Status", f: l => tag(words(l.status), { yes: "good", settled: "good", no: "", rejected: "bad", unsold: "warn" }[l.status]) },
  ], lots, { max: 560, click: l => l.farmer_id && openPerson(l.farmer_id) });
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
function dealLots(d) { return lotsTable(d.lots, true); }
function dealBids(d) {
  return el("div", { class: "page" }, Object.entries(d.books).map(([b, x]) => panel(b === "blended" ? "Mixed lot" : "Grade " + b.slice(-1),
    `${kg(x.supply_kg)} offered${x.clearing ? `, cleared at ${money(x.clearing)}` : ""}`,
    table([{ h: "Round", num: 1, f: r => r.round }, { h: "Buyer", f: r => r.buyer }, { h: "Price", num: 1, f: r => money(r.price) }, { h: "Kg", num: 1, f: r => n0(r.kg) },
      { h: "Time", f: r => dayhm(r.created_at) }], x.bids, { empty: "No bids." }))),
    panel("Awards", "", table([{ h: "Buyer", f: a => a.buyer }, { h: "Product", f: a => a.book }, { h: "Kg", num: 1, f: a => n0(a.kg) }, { h: "Price", num: 1, f: a => money(a.price) },
      { h: "Confirmed", f: a => a.dropped ? tag("dropped", "bad") : a.confirmed ? tag("yes", "good") : tag("waiting", "warn") }], d.allocations)));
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
  const outs = [["Farmers", m.out.payout_farmer, "#2f6b4f"], ["Drivers", m.out.payout_driver, "#3e7cb1"], ["Dure fee", m.out.fee, "#c9a66b"],
    ["Refunds", m.out.refund, "#8fa39a"], ["Deposit to farmers", m.out.forfeit, "#b8322a"], ["Still held", Math.max(0, m.escrow), "#e3e8e2"]].filter(r => r[1] > 0.004);
  if (!m.in) return el("p", { class: "muted" }, "No money has come in for this deal yet.");
  const W = 620, H = Math.max(120, outs.length * 34 + 20), tot = m.in;
  const g = svg("svg", { viewBox: `0 0 ${W} ${H}`, class: "chart", role: "img", "aria-label": "Money flow of this deal" });
  g.append(svg("rect", { x: 0, y: 10, width: 120, height: H - 20, rx: 8, fill: "#1d2a23" }),
    svg("text", { x: 60, y: H / 2 - 4, "text-anchor": "middle", fill: "#fff", "font-size": 13 }, "From buyers"),
    svg("text", { x: 60, y: H / 2 + 14, "text-anchor": "middle", fill: "#fff", "font-size": 15, "font-weight": 600 }, money(tot)));
  let y0 = 10;
  outs.forEach(([l, v, c], i) => {
    const h = Math.max(3, (v / tot) * (H - 20)), yo = 10 + i * 34;
    g.append(svg("path", { d: `M120 ${y0} C 300 ${y0}, 300 ${yo}, 430 ${yo} L 430 ${yo + Math.min(26, h)} C 300 ${yo + Math.min(26, h)}, 300 ${y0 + h}, 120 ${y0 + h} Z`, fill: c, opacity: .55 }),
      svg("rect", { x: 430, y: yo, width: 8, height: 26, fill: c }),
      svg("text", { x: 446, y: yo + 17, "font-size": 13, fill: "#1d2a23" }, `${l} ${money(v)}`));
    y0 += h;
  });
  return g;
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
    panel("Checked lots", "", table([{ h: "Lot", f: i => i.code }, { h: "Kg", num: 1, f: i => n0(i.weight_kg) }, { h: M[0], num: 1, f: i => i.moisture },
      { h: M[1], num: 1, f: i => i.foreign_pct }, { h: M[2], num: 1, f: i => i.splits_pct }, { h: "Grade", f: i => gdot(i.grade) || tag("failed", "bad") },
      { h: "Sample", f: i => i.sample_code }, { h: "When", f: i => dayhm(i.created_at) }], d.inspections, { empty: "No checks yet." })));
}
function dealJournal(d) { return panel("Why Dure did what it did in this deal", "", journal(d.journal || [])); }

// ------------------------------------------------------------------ People
const ROLES = [["farmer", "Sellers"], ["buyer", "Buyers"], ["driver", "Drivers"], ["inspector", "Inspectors"]];
async function PAGES_people(args) {
  const role = ROLES.find(r => r[0] === args[0]) ? args[0] : "farmer";
  const rows = await api("/api/people?role=" + role);
  const q = el("input", { type: "search", placeholder: "Search by name, village, phone or code", style: "min-width:280px" });
  const cols = {
    farmer: [{ h: "Name", f: r => el("span", {}, r.name, r.verified ? null : tag("needs check", "warn")) }, { h: "Code", f: r => r.code }, { h: "Village", f: r => r.village || "" },
      { h: "Offers", num: 1, f: r => r.lots }, { h: "Sold", num: 1, f: r => r.sales }, { h: "Earned", num: 1, f: r => money(r.earned) },
      { h: "Unpaid", num: 1, f: r => r.unpaid ? money(r.unpaid) : "" }, { h: "Reputation", num: 1, f: r => repBar(r.reputation) }, { h: "Last SMS", f: r => ago(r.last_message) }],
    buyer: [{ h: "Name", f: r => r.name }, { h: "This week's demand", f: r => r.demand.length ? r.demand.map(x => `${x.grade} ${n0(x.kg)}kg${x.price ? " @" + money(x.price) : ""}`).join(", ") : "no answer" },
      { h: "Bids", num: 1, f: r => r.bids }, { h: "Won", num: 1, f: r => kg(r.won_kg) }, { h: "Spend", num: 1, f: r => money(r.spend) },
      { h: "Subscription", f: r => r.subscription_ok ? tag(r.subscription_until ? "paid to " + r.subscription_until.slice(0, 10) : "free", "good") : tag("unpaid", "bad") },
      { h: "Reputation", num: 1, f: r => repBar(r.reputation) }, { h: "Last SMS", f: r => ago(r.last_message) }],
    driver: [{ h: "Name", f: r => r.name }, { h: "Truck", f: r => r.profile ? r.profile.truck : "no profile" }, { h: "Capacity", num: 1, f: r => kg((r.profile || {}).capacity_kg || r.capacity_kg) },
      { h: "Routes", wrap: 1, f: r => r.profile ? (r.profile.routes.length ? r.profile.routes.join(", ") : "all villages") : "" },
      { h: "Rate", num: 1, f: r => r.profile ? money(r.profile.rate_per_kg) + "/kg" : "" }, { h: "Jobs", num: 1, f: r => r.jobs }, { h: "Earned", num: 1, f: r => money(r.earned) },
      { h: "Reputation", num: 1, f: r => repBar(r.reputation) }],
    inspector: [{ h: "Name", f: r => r.name }, { h: "Phone", f: r => r.phone }, { h: "Last SMS", f: r => ago(r.last_message) }],
  }[role];
  const holder = el("div");
  const draw = () => { const t = q.value.trim().toLowerCase();
    holder.replaceChildren(table(cols, rows.filter(r => !t || [r.name, r.village, r.phone, r.code].some(x => x && String(x).toLowerCase().includes(t))),
      { click: r => openPerson(r.id), max: 640, empty: "No one matches." })); };
  q.oninput = draw; draw();
  if (args[1]) setTimeout(() => openPerson(+args[1]), 0);
  return el("div", { class: "page" },
    el("div", { class: "row", style: "justify-content:space-between" },
      el("div", { class: "seg", role: "group" }, ROLES.map(([k, l]) => el("button", { "aria-pressed": String(k === role), onclick: () => go("people", k) }, l))),
      el("div", { class: "row" }, q, el("button", { class: "primary", onclick: () => addPerson(role) }, role === "farmer" ? "Register a farmer" : "Add " + ROLES.find(r => r[0] === role)[1].toLowerCase().slice(0, -1)))),
    el("div", { class: "small muted" }, role === "farmer" ? "Farmers who sign up by SMS are marked 'needs check' until you approve them. Each farmer gets a selling code they can use from any phone." :
      role === "buyer" ? "Buyers answer the demand survey by SMS (e.g. 'A 2000kg 2.90, B 1000kg 2.50') and bid with their PIN." :
        role === "driver" ? "Dure books trucks from this list: capacity, routes, rate and days. Drivers who don't answer in 30 minutes are replaced." : ""),
    holder);
}
function repBar(v) {
  return el("span", { class: "row", style: "gap:6px;justify-content:flex-end;flex-wrap:nowrap" }, el("span", {}, Math.round(v)),
    el("span", { style: "display:inline-block;width:46px;height:6px;border-radius:3px;background:#eef1ec" },
      el("span", { style: `display:block;height:6px;border-radius:3px;width:${Math.max(0, Math.min(100, v))}%;background:${v >= 70 ? "#2f6b4f" : v >= 50 ? "#c9a66b" : "#b8322a"}` })));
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
      el("button", { class: "primary", type: "submit" }, "Save")), out));
}
async function openPerson(pid) {
  const d = await api("/api/people/" + pid);
  const p = d.profile;
  const initials = p.name.split(" ").map(w => w[0]).join("").slice(0, 2);
  const facts = p.role === "farmer" ? [fact(n0(p.lots), "offers"), fact(n0(p.sales), "sales"), fact(kg(p.offered_kg), "offered in total"), fact(money(p.earned), "earned"),
    fact(money(p.unpaid), "not yet paid"), fact(Math.round(p.reputation), "reputation")] :
    p.role === "buyer" ? [fact(n0(p.bids), "bids"), fact(kg(p.won_kg), "won"), fact(money(p.spend), "spent"), fact(Math.round(p.reputation), "reputation")] :
      p.role === "driver" ? [fact(n0(p.jobs), "jobs"), fact(n0(p.delivered), "delivered"), fact(money(p.earned), "earned"), fact(Math.round(p.reputation), "reputation")] : [];
  const actions = el("div", { class: "row" },
    el("button", { class: "primary", onclick: () => openPhone(pid, p) }, "Messages"),
    p.role === "farmer" && !p.verified ? el("button", { onclick: () => act(() => api(`/api/people/${pid}/verify`, {}), "Approved; the selling code was texted", () => openPerson(pid)) }, "Approve registration") : null,
    p.role === "buyer" ? el("button", { onclick: () => confirm(`Record one month of subscription paid by ${p.name}?`) && act(() => api(`/api/people/${pid}/subscription`, { months: 1 }), "Subscription recorded", () => openPerson(pid)) }, "Subscription paid") : null,
    p.role !== "farmer" ? el("button", { onclick: async () => { if (!confirm("Issue a new PIN for " + p.name + "? The old PIN stops working.")) return;
      const x = await act(() => api(`/api/participants/${pid}/pin`, {}), null, async () => { }); if (x) drawer(el("div", { class: "stack" }, el("h2", {}, "New PIN for " + p.name), el("p", {}, "Give it to them in person; it will not be shown again."), el("div", { class: "secret" }, x.pin))); } }, "New PIN") : null,
    el("button", { class: "ghost", onclick: () => confirm((p.active ? "Deactivate " : "Activate ") + p.name + "?") && act(() => api(`/api/participants/${pid}/active`, { on: !p.active }), "Saved", () => openPerson(pid)) }, p.active ? "Deactivate" : "Activate"));
  const hist = p.role === "farmer" ? table([{ h: "Week", f: l => l.week }, { h: "Lot", f: l => l.code }, { h: "Kg", num: 1, f: l => n0(l.kg) }, { h: "Said", f: l => gdot(l.stated_grade) },
    { h: "Photo", f: l => gdot(l.photo_grade) }, { h: "Checked", f: l => gdot(l.final_grade) }, { h: "Price", num: 1, f: l => l.offered_price ? money(l.offered_price) : "-" },
    { h: "Paid", num: 1, f: l => l.amount ? money(l.amount) : "" }, { h: "Status", f: l => tag(words(l.status)) }], d.lots, { empty: "No offers yet." }) :
    p.role === "buyer" ? el("div", { class: "stack" }, el("h3", {}, "Demand survey answers"), table([{ h: "Week", f: r => r.week }, { h: "Grade", f: r => gdot(r.grade) }, { h: "Kg", num: 1, f: r => n0(r.kg) },
      { h: "Up to", num: 1, f: r => r.price ? money(r.price) : "open" }], d.demand, { empty: "No answers yet." }),
      el("h3", {}, "Awards"), table([{ h: "Deal", f: a => a.auction_id }, { h: "Product", f: a => a.book }, { h: "Kg", num: 1, f: a => n0(a.kg) }, { h: "Price", num: 1, f: a => money(a.price) },
        { h: "", f: a => a.dropped ? tag("dropped", "bad") : a.confirmed ? tag("confirmed", "good") : tag("waiting", "warn") }], d.awards, { empty: "No awards yet." })) :
      p.role === "driver" ? el("div", { class: "stack" }, truckProfileForm(pid, d.truck), el("h3", {}, "Jobs"), table([{ h: "Job", f: j => j.code }, { h: "Kg", num: 1, f: j => n0(j.total_kg) },
        { h: "Stops", num: 1, f: j => j.stops.length }, { h: "Price", num: 1, f: j => money(j.price) }, { h: "Status", f: j => tag(words(j.status)) }], d.jobs, { empty: "No jobs yet." })) : null;
  drawer(el("div", { class: "stack" },
    el("div", { class: "idcard" }, el("div", { class: "avatar", style: `background:${{ farmer: "#2f6b4f", buyer: "#7a4a33", driver: "#3e7cb1", inspector: "#6b786f" }[p.role]}` }, initials),
      el("div", {}, el("h2", {}, p.name), el("div", { class: "muted" }, [cap(p.role), p.code, p.village, p.phone].filter(Boolean).join(", ")),
        p.verified === false ? tag("registered by SMS: needs your check", "warn") : null)),
    actions, d.tasks.length ? el("div", { class: "stack" }, d.tasks.map(t => taskCard(t, true))) : null,
    el("div", { class: "facts" }, facts), d.reputation_events.length > 1 ? panel("Reputation over time", "", repChart(d.reputation_events, p.reputation)) : null,
    hist));
}
function repChart(ev, cur) {
  let v = cur; const pts = [];
  for (let i = ev.length - 1; i >= 0; i--) { pts.unshift([ev[i].created_at, v]); v -= ev[i].delta || 0; }
  const W = 600, H = 90, xs = (i) => 10 + i / Math.max(1, pts.length - 1) * (W - 20), ys = (r) => H - 10 - (Math.max(0, Math.min(100, r)) / 100) * (H - 20);
  return svg("svg", { viewBox: `0 0 ${W} ${H}`, class: "chart" }, svg("line", { x1: 0, x2: W, y1: ys(70), y2: ys(70), stroke: "#e3efe7", "stroke-dasharray": "4 4" }),
    svg("polyline", { points: pts.map((p, i) => `${xs(i)},${ys(p[1])}`).join(" "), fill: "none", stroke: "#2f6b4f", "stroke-width": 2.5 }),
    svg("text", { x: W - 4, y: ys(70) - 4, "text-anchor": "end", "font-size": 11, fill: "#6b786f" }, "premium pool from 70"));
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

// ------------------------------------------------------------------ the phone (an SMS thread like a Galaxy messages app)
function closePhone() { if (PHONE) { clearInterval(PHONE.timer); PHONE.node.remove(); PHONE = null; } }
async function openPhone(pid, p) {
  closePhone();
  const thread = el("div", { class: "thread", "aria-live": "polite" });
  let asPerson = ST.mode === "sim";
  const input = el("input", { maxlength: 480, placeholder: "Text message", "aria-label": "message text" });
  const asme = ST.mode === "sim" ? el("div", { class: "asme" }, el("span", { class: "muted" }, "Write as"),
    el("button", { type: "button", "aria-pressed": "true", onclick: (e) => setAs(true, e) }, p.name.split(" ")[0]),
    el("button", { type: "button", "aria-pressed": "false", onclick: (e) => setAs(false, e) }, "Dure operator")) : null;
  function setAs(v) { asPerson = v; asme.querySelectorAll("button").forEach((b, i) => b.setAttribute("aria-pressed", String(i === 0 ? v : !v))); }
  const node = el("div", { class: "phone-wrap" }, el("div", { class: "phone" }, el("div", { class: "screen" },
    el("div", { class: "sbar" }, el("span", {}, hm(ST.now)), el("span", {}, ST.mode === "sim" ? "SIM (simulated)" : "Dure line")),
    el("div", { class: "appbar" }, el("div", { class: "ava" }, p.name[0]), el("div", {}, el("div", { class: "nm" }, p.name), el("div", { class: "ph" }, p.phone)),
      el("button", { onclick: closePhone, "aria-label": "Close messages" }, "×")),
    thread,
    el("div", { class: "phone-note" }, ST.mode === "sim" ? (asPerson ? "" : "") : "Messages you send here go to their phone from the Dure number."),
    asme,
    el("form", { class: "compose", onsubmit: async (e) => { e.preventDefault(); const text = input.value.trim(); if (!text) return;
      input.value = ""; await act(() => api(`/api/people/${pid}/sms`, { text, as_person: asPerson }), null, load); } },
      input, el("button", { type: "submit", "aria-label": "Send" }, "➤")))));
  async function load() {
    const rows = await api(`/api/people/${pid}/sms`);
    const atBottom = thread.scrollHeight - thread.scrollTop - thread.clientHeight < 40;
    let lastDay = "";
    thread.replaceChildren(...rows.flatMap(r => {
      const day = (r.created_at || "").slice(0, 10), out = [];
      if (day !== lastDay) { lastDay = day; out.push(el("div", { class: "day" }, dt(r.created_at).toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long" }))); }
      const mine = r.direction === "in";      // from the person's phone = right side, like their own phone
      const parsed = r.parsed && r.parsed.intent ? `Dure read: ${words(r.parsed.intent)}${r.parsed.kg ? ", " + n0(r.parsed.kg) + " kg" : ""}${r.parsed.price ? ", " + money(r.parsed.price) : ""}${r.parsed.grade ? ", grade " + r.parsed.grade : ""}${r.parser && r.parser !== "rules" ? " (" + r.parser + ")" : ""}` : "";
      out.push(el("div", { class: "bub " + (mine ? "out" : "in") }, r.text, el("span", { class: "meta" }, hm(r.created_at) + (r.direction === "out" && r.status !== "sent" ? " " + r.status : "")),
        parsed ? el("span", { class: "read", style: mine ? "color:#dbeafe" : "" }, parsed) : null));
      return out;
    }));
    if (atBottom) thread.scrollTop = thread.scrollHeight;
  }
  document.body.append(node);
  PHONE = { pid, node, timer: setInterval(() => load().catch(() => { }), 2500) };
  await load(); thread.scrollTop = thread.scrollHeight; input.focus();
}

// ------------------------------------------------------------------ Registry and brief
const REG_TABS = [["farmers", "Farmers"], ["trades", "Trades"], ["villages", "Villages"], ["market", "Market"]];
async function PAGES_registry(args) {
  const tab = REG_TABS.find(t => t[0] === args[0]) ? args[0] : "trades";
  const filt = {}; (args[1] || "").split("&").filter(Boolean).forEach(kv => { const [k, v] = kv.split("="); filt[decodeURIComponent(k)] = decodeURIComponent(v || ""); });
  const [rows, brief] = await Promise.all([api("/api/registry/" + tab), api("/api/brief")]);
  const cols = rows.length ? Object.keys(rows[0]) : [];
  const fx = el("div", { class: "fx" }, el("b", {}, "A1"), el("span", {}, "Select a cell to see its full value."));
  const filters = ["village", "week", "status", "deal", "verified"].filter(k => cols.includes(k));
  const sels = filters.map(k => { const s = el("select", { onchange: draw }, el("option", { value: "" }, "All " + k + "s"),
    [...new Set(rows.map(r => r[k]).filter(Boolean))].sort().map(v => el("option", { value: v, selected: filt[k] === String(v) }, v))); s.dataset.k = k; return s; });
  const holder = el("div");
  function draw() {
    const f = Object.fromEntries(sels.map(s => [s.dataset.k, s.value]));
    const shown = rows.filter(r => Object.entries(f).every(([k, v]) => !v || String(r[k]) === v));
    holder.replaceChildren(shown.length ? el("div", { class: "sheet" }, el("table", {},
      el("thead", {}, el("tr", {}, el("th", { class: "rn" }, ""), cols.map((c, i) => el("th", {}, String.fromCharCode(65 + (i % 26)) + " " + words(c))))),
      el("tbody", {}, shown.map((r, ri) => el("tr", {}, el("td", { class: "rn" }, ri + 1),
        cols.map((c, ci) => el("td", { class: typeof r[c] === "number" ? "num" : "", onclick: () => fx.replaceChildren(el("b", {}, String.fromCharCode(65 + (ci % 26)) + (ri + 1)),
          el("span", {}, `${words(c)}: ${r[c] ?? ""}`)) }, r[c] === null || r[c] === undefined ? "" : typeof r[c] === "number" && !Number.isInteger(r[c]) ? r[c].toFixed(2) : r[c]))))))) :
      el("p", { class: "muted" }, "No rows match."));
  }
  draw();
  return el("div", { class: "cols" },
    el("div", { class: "page" },
      el("div", { class: "row", style: "justify-content:space-between" },
        el("div", { class: "seg" }, REG_TABS.map(([k, l]) => el("button", { "aria-pressed": String(k === tab), onclick: () => go("registry", k) }, l))),
        el("div", { class: "row" }, sels, el("a", { class: "btn", href: `/api/export/${tab}.csv`, download: `dure-${tab}.csv` }, "Download CSV"))),
      el("div", { class: "small muted" }, "Built from every trade. Farmers appear by their Dure code, not their name. " + (ST.mode === "sim" ? "Simulated data." : "")),
      fx, holder),
    briefPanel(brief));
}
function briefPanel(b) {
  const item = (s) => el("li", {}, el("a", { onclick: () => go("registry", s.tab, Object.entries(s.filter).map(([k, v]) => `${k}=${encodeURIComponent(v)}`).join("&")) }, s.text),
    el("span", { class: "ck", title: "every number comes from the registry rows linked here" }, `✓ ${s.numbers.length} checked`));
  return el("aside", { class: "rail" }, el("section", { class: "panel brief" },
    el("div", { class: "muted small" }, `Brief for ${b.date}`), b.headline ? el("div", { class: "head" }, b.headline) : null,
    b.changed.length ? [el("h3", {}, "What changed"), el("ul", {}, b.changed.slice(b.headline ? 1 : 0).map(item))] : null,
    b.prices.length ? [el("h3", {}, "Prices"), el("ul", {}, b.prices.map(item))] : null,
    b.watch.length ? [el("h3", {}, "To look into"), el("ul", {}, b.watch.map(item))] : null,
    el("p", { class: "small muted" }, `Written by Dure from ${b.rows} registry rows. ${b.checks} numbers checked against the rows; click a line to see them. Dure reports what the data shows and does not give farming advice.`)));
}

// ------------------------------------------------------------------ Money
async function PAGES_money() {
  const m = await api("/api/money");
  const kindWords = { prepay: "Buyer payment in", refund: "Refund to buyer", payout_farmer: "Paid to farmer", payout_driver: "Paid to driver", fee: "Dure fee",
    forfeit: "Deposit to farmers", subscription: "Buyer subscription", deposit: "Deposit" };
  return el("div", { class: "page" },
    el("div", { class: "hero" }, el("div", { class: "say" }, "Money"), el("div", { class: "sub" }, "Buyers pay into escrow before pickup. Farmers are paid from it after the intake check, drivers after delivery. Dure keeps a fee from buyers; farmers pay nothing.")),
    el("div", { class: "kpis" }, kpi(money(m.escrow), "held in escrow now"), kpi(money(m.fees), "Dure income so far"),
      kpi((m.economics.fee_rate * 100).toFixed(1) + "%", "fee on goods, paid by buyers"), kpi(money(m.economics.monthly_fee), "buyer subscription per month")),
    el("div", { class: "grid2" }, panel("Dure's income and SMS cost", "", econChart(m.economics.weeks)),
      panel("Farmers' income by week", "", farmIncome(m.economics.weeks))),
    panel("Ledger", "every movement of money, newest first", table([{ h: "When", f: r => dayhm(r.created_at) }, { h: "What", f: r => kindWords[r.kind] || r.kind },
      { h: "From", f: r => ACCOUNT(r.credit, r.from) }, { h: "To", f: r => ACCOUNT(r.debit, r.to) }, { h: "Amount", num: 1, f: r => money(r.amount) }, { h: "Deal", f: r => r.wk ? r.wk + "-" + r.auction_id : "" },
      { h: "Ref", f: r => r.ref || "" }, { h: "By", f: r => r.by_user || "Dure" }], m.ledger, { max: 520, click: r => r.auction_id && go("deals", r.auction_id) })));
}
function farmIncome(weeks) {
  const rows = weeks.filter(w => w.farmer_income);
  if (!rows.length) return el("p", { class: "muted" }, "Shows after the first payments.");
  const W = 520, H = 170, B = 24, bw = (W - 20) / rows.length, max = Math.max(...rows.map(r => r.farmer_income));
  return svg("svg", { viewBox: `0 0 ${W} ${H}`, class: "chart" }, rows.map((r, i) => [
    svg("rect", { x: 10 + i * bw + bw * .2, y: (H - B) - r.farmer_income / max * (H - B - 18), width: bw * .6, height: r.farmer_income / max * (H - B - 18), fill: "#2f6b4f", rx: 4 }),
    svg("text", { x: 10 + i * bw + bw / 2, y: (H - B) - r.farmer_income / max * (H - B - 18) - 4, "text-anchor": "middle", "font-size": 12, fill: "#1d2a23" }, money(r.farmer_income)),
    svg("text", { x: 10 + i * bw + bw / 2, y: H - 6, "text-anchor": "middle", "font-size": 12, fill: "#6b786f" }, r.week)]));
}

// ------------------------------------------------------------------ Settings
const SET_TABS = [["prices", "Prices"], ["ai", "AI"], ["network", "Network"], ["phones", "Phones"], ["accounts", "Accounts"], ["safety", "Backup & audit"]];
async function PAGES_settings(args) {
  const tab = SET_TABS.find(t => t[0] === args[0]) ? args[0] : "prices";
  const body = await { prices: setPrices, ai: setAI, network: setNetwork, phones: setPhones, accounts: setAccounts, safety: setSafety }[tab]();
  return el("div", { class: "page" }, el("div", { class: "seg" }, SET_TABS.map(([k, l]) => el("button", { "aria-pressed": String(k === tab), onclick: () => go("settings", k) }, l))), body);
}
async function setPrices() {
  const [prices, pr] = await Promise.all([api("/api/prices"), api("/api/pricing")]);
  const p = { date: el("input", { type: "date", required: true, value: ST.now.slice(0, 10) }), source: el("input", { required: true, maxlength: 80, placeholder: "e.g. exporter's posted price" }),
    price: el("input", { type: "number", step: "0.01", min: "0", required: true }) };
  return el("div", { class: "grid2" },
    panel("Reference price", "per kg, grade B", el("form", { class: "form", onsubmit: (e) => { e.preventDefault();
      act(() => api("/api/prices", { date: p.date.value, source: p.source.value.trim(), price: +p.price.value }), "Saved"); } },
      el("label", {}, "Date", p.date), el("label", {}, "Source", p.source), el("label", {}, "Price per kg", p.price), el("button", { class: "primary", type: "submit" }, "Add")),
      table([{ h: "Date", f: r => r.date }, { h: "Source", f: r => r.source }, { h: "Price", num: 1, f: r => money(r.price) }], prices, { max: 300 })),
    panel("Fair price estimate", "what Dure expects each grade to fetch", priceBands(pr.estimate),
      table([{ h: "Grade", f: ([g]) => gdot(g) }, { h: "Estimate", num: 1, f: ([, e]) => money(e.price) }, { h: "Reserve", num: 1, f: ([g]) => pr.reserve[g] ? money(pr.reserve[g]) : "-" },
        { h: "Why", wrap: 1, f: ([, e]) => e.why.join("; ") }], Object.entries(pr.estimate.grades)),
      el("p", { class: "small muted" }, "Reserves never go below the estimate's lower bound once a grade has three past results. A price below the reserve always comes to you.")));
}
async function setAI() {
  const md = await api("/api/models");
  const ai = ST.ai;
  return el("div", { class: "page" },
    el("div", { class: "grid3" },
      panel("SMS reader", "", el("p", {}, ai.coffee_reader ? tag("fine-tuned reader loaded", "good") : tag("rules only", "warn")),
        el("p", { class: "small muted" }, "Rules read every SMS first. When they are not sure, the fine-tuned Qwen2.5-0.5B reads it. Every number it returns must be in the message, and nothing is saved until the farmer confirms the read-back.")),
      panel("Photo grader", "", el("p", {}, ai.photo ? tag("loaded", "good") : tag("not loaded", "warn")),
        el("p", { class: "small muted" }, "CLIP image model with Dure's coffee heads. A first look only: the intake check at pickup decides the grade and the pay.")),
      panel("Operator", "", el("p", {}, tag(ST.paused ? "paused" : "running", ST.paused ? "bad" : "good")),
        el("p", { class: "small muted" }, "Runs the week by rules and the price estimate. Money, low prices, penalties, disputes and new farmers always come to you."))),
    panel("Model files", md.folder, el("p", { class: "small muted" }, "A model loads only if its fingerprint matches Dure's verified list. Model updates arrive as separate packs, so the program itself does not need to change."),
      table([{ h: "File", f: f => f.file }, { h: "Size", num: 1, f: f => f.gb + " GB" }, { h: "Verified for", f: f => f.tier || "-" }, { h: "Note", wrap: 1, f: f => f.note || "" }],
        md.files, { empty: "The models that ship with Dure are in the program folder; extra models go in the folder above." })));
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
  return el("div", { class: "grid2" }, ["sell", "buy"].map(ch => panel(ch === "sell" ? "Farmers' phone (sell number)" : "Buyers' and drivers' phone (buy number)", "",
    el("p", {}, (ph[ch] || {}).connected ? tag("connected", "good") : tag(ST.mode === "sim" ? "simulated" : "not connected", ST.mode === "sim" ? "" : "bad")),
    el("ol", { class: "small" }, el("li", {}, "Install the Dure Relay app on the phone and open it once."), el("li", {}, "Turn on USB debugging and plug the phone into this laptop."),
      el("li", {}, `Double-click "Pair ${ch} phone" in the Dure folder of the Start menu.`)))));
}
async function setAccounts() {
  const users = await api("/api/users");
  const cur = el("input", { type: "password", maxlength: 128, required: true, autocomplete: "current-password" });
  const nw = el("input", { type: "password", minlength: 12, maxlength: 128, required: true, autocomplete: "new-password" });
  const un = el("input", { maxlength: 32, required: true }), up = el("input", { type: "password", minlength: 12, maxlength: 128, required: true });
  return el("div", { class: "grid2" },
    panel("Operator accounts", "", table([{ h: "User", f: u => u.username }, { h: "Role", f: u => u.role }, { h: "Since", f: u => u.created_at }], users),
      el("form", { class: "form", onsubmit: async (e) => { e.preventDefault(); await act(() => api("/api/users", { username: un.value.trim(), password: up.value }), "Operator added"); up.value = ""; } },
        el("label", {}, "New operator", un), el("label", {}, "Password (12+)", up), el("button", { type: "submit" }, "Add"))),
    panel("Change my password", "other sessions are signed out", el("form", { class: "form", onsubmit: async (e) => { e.preventDefault();
      await act(() => api("/api/password", { current: cur.value, new: nw.value }), "Password changed"); cur.value = ""; nw.value = ""; } },
      el("label", {}, "Current password", cur), el("label", {}, "New password (12+)", nw), el("button", { class: "primary", type: "submit" }, "Change"))));
}
async function setSafety() {
  const a = await api("/api/audit");
  const pass = el("input", { type: "password", minlength: 12, maxlength: 256, required: true });
  return el("div", { class: "page" }, el("div", { class: "grid2" },
    panel("Encrypted backup", "", el("p", { class: "small muted" }, "Writes an encrypted copy of all market data to the backups folder. Without the passphrase it cannot be opened."),
      el("form", { class: "form", onsubmit: async (e) => { e.preventDefault(); const r = await act(() => api("/api/backup", { passphrase: pass.value }), null, async () => { }); pass.value = ""; if (r) toast("Saved " + r.file); } },
        el("label", {}, "Passphrase (12+ characters)", pass), el("button", { class: "primary", type: "submit" }, "Create backup"))),
    panel("Audit log", a.integrity.ok ? "intact" : "ALTERED", a.integrity.ok ? el("p", {}, tag("intact", "good"), ` ${a.integrity.checked} entries verified.`,
      a.integrity.fingerprint ? el("p", { class: "small muted" }, "Fingerprint for the paper logbook (every Saturday): ", el("b", { class: "num" }, a.integrity.fingerprint)) : null)
      : el("div", { class: "alert critical" }, `The audit log was altered at entry #${a.integrity.broken_at}. Treat later records as untrusted and report this.`))),
    panel("Who changed what", "", table([{ h: "Time", f: r => r.created_at }, { h: "User", f: r => r.username }, { h: "Action", f: r => words(r.action) }, { h: "Detail", wrap: 1, f: r => r.detail }], a.rows, { max: 480 })));
}

const PAGES = { today: PAGES_today, deals: PAGES_deals, people: PAGES_people, registry: PAGES_registry, money: PAGES_money, settings: PAGES_settings };
boot();
