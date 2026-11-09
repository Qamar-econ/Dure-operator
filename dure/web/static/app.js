// Dure operator dashboard. All data is rendered with textContent (never as HTML),
// so text from SMS can never run as code in this page.
"use strict";

let CSRF = "";
let VIEW = "overview";
let OV = null;
let refreshTimer = null;

// ------------------------------------------------------------------ helpers
function el(tag, attrs, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") e.className = v;
    else if (k === "style") e.style.cssText = v;   // CSSOM, allowed by the strict CSP (style attributes are not)
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else e.setAttribute(k, v === true ? "" : String(v));
  }
  for (const k of kids.flat()) {
    if (k === null || k === undefined || k === false) continue;
    e.append(k instanceof Node ? k : document.createTextNode(String(k)));
  }
  return e;
}
const $ = (id) => document.getElementById(id);
const kw = (v) => v === null || v === undefined ? "-" : "K" + Number(v).toLocaleString(undefined, { maximumFractionDigits: 2 });
const kg = (v) => v === null || v === undefined ? "-" : Math.round(v).toLocaleString() + " kg";
const pct = (v) => v === null || v === undefined ? "-" : Math.round(v * 100) + "%";

async function api(path, body) {
  const opt = { method: body === undefined ? "GET" : "POST", credentials: "same-origin", headers: {} };
  if (body !== undefined) {
    opt.headers["Content-Type"] = "application/json";
    opt.headers["X-CSRF"] = CSRF;
    opt.body = JSON.stringify(body);
  }
  const r = await fetch(path, opt);
  if (r.status === 401) { showAuth(false); throw new Error("login required"); }
  const data = r.headers.get("content-type")?.includes("json") ? await r.json() : await r.text();
  if (!r.ok) throw new Error(typeof data === "object" ? (Array.isArray(data.detail) ? data.detail.map(d => d.msg).join("; ") : data.detail) : data);
  return data;
}

function table(cols, rows, empty = "Nothing here yet.") {
  if (!rows.length) return el("p", { class: "muted" }, empty);
  return el("div", { class: "table-wrap" }, el("table", {},
    el("thead", {}, el("tr", {}, cols.map(c => el("th", { class: c.num ? "num" : null }, c.h)))),
    el("tbody", {}, rows.map(r => el("tr", {}, cols.map(c => el("td", { class: c.num ? "num" : null }, c.f(r))))))));
}
function card(title, ...kids) { return el("div", { class: "card" }, title ? el("h3", {}, title) : null, ...kids); }
function chip(text, kind) { return el("span", { class: "chip " + (kind || "plain") }, text); }
function statusChip(s) {
  const k = { settled: "good", paid: "good", inspected: "good", yes: "good", delivered: "good", accepted: "good", approved: "good",
    rejected: "bad", failed: "bad", disputed: "bad", no: "plain", cancelled: "plain", unsold: "warn", pending: "warn",
    priced: "warn", held: "warn", cash_reported: "warn", blocked: "bad" }[s] || "plain";
  return chip(String(s).replace(/_/g, " "), k);
}
async function act(fn, okMsg) {
  try { const r = await fn(); if (okMsg) toast(okMsg); await render(); return r; }
  catch (e) { toast(e.message, true); }
}
function toast(msg, bad) {
  const t = el("div", { class: "alert " + (bad ? "critical" : "info") }, msg);
  t.style.cssText = "position:fixed;right:20px;bottom:20px;z-index:9;max-width:420px;box-shadow:0 4px 18px rgba(0,0,0,.15)";
  document.body.append(t); setTimeout(() => t.remove(), 4500);
}

// ------------------------------------------------------------------ auth
async function boot() {
  // keep the one-time setup code out of the address bar and history once it has been read
  const sc = ((location.search + location.hash).match(/setup=([\w-]+)/) || [])[1];
  if (sc) { sessionStorage.setItem("dure_setup", sc); history.replaceState(null, "", "/"); }
  const a = await (await fetch("/api/auth", { credentials: "same-origin" })).json();
  if (a.user) { CSRF = a.csrf; startApp(a.user); } else showAuth(a.setup, a.mode);
}
function showCodeField(mode) {
  $("auth-code-wrap").classList.remove("hidden");
  $("auth-code-help").textContent = "Dure could not pass the setup code automatically. Press Win+R, run: notepad %LOCALAPPDATA%\\Dure\\" +
    (mode === "demo" ? "demo" : "live") + "\\setup-code.txt  and paste the code here.";
}
function showAuth(setup, mode) {
  clearInterval(refreshTimer);
  $("app").classList.add("hidden"); $("auth").classList.remove("hidden");
  $("auth-title").textContent = setup ? "Create the operator account" : "Sign in";
  $("auth-help").textContent = setup ? "First start: choose a username and a password of at least 12 characters." : "";
  $("auth-btn").textContent = setup ? "Create account" : "Sign in";
  $("auth-pass2-wrap").classList.toggle("hidden", !setup);
  if (setup && !sessionStorage.getItem("dure_setup")) showCodeField(mode);
  $("auth-form").onsubmit = async (ev) => {
    ev.preventDefault(); $("auth-error").textContent = "";
    const username = $("auth-user").value.trim(), password = $("auth-pass").value;
    try {
      if (setup) {
        if (password !== $("auth-pass2").value) throw new Error("Passwords do not match.");
        const code = $("auth-code").value.trim() || sessionStorage.getItem("dure_setup") || "";
        await fetch("/api/setup", { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ username, password, code }) }).then(async r => {
            if (!r.ok) { const d = await r.json(); if (r.status === 403) showCodeField(mode); throw new Error(typeof d.detail === "string" ? d.detail : d.detail?.[0]?.msg || "Setup failed"); } });
        sessionStorage.removeItem("dure_setup");
      }
      const r = await fetch("/api/login", { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username, password }) });
      const d = await r.json();
      if (!r.ok) throw new Error(typeof d.detail === "string" ? d.detail : "Sign-in failed");
      CSRF = d.csrf; $("auth-pass").value = ""; $("auth-pass2").value = "";
      startApp(username);
    } catch (e) { $("auth-error").textContent = e.message; }
  };
}
function startApp(user) {
  $("auth").classList.add("hidden"); $("app").classList.remove("hidden");
  $("who").textContent = "Signed in as " + user;
  $("logout").onclick = async () => { try { await api("/api/logout", {}); } catch (e) {} location.reload(); };
  document.querySelectorAll("[data-adv]").forEach(b => b.onclick = async () => {
    const all = document.querySelectorAll("[data-adv]");
    all.forEach(x => x.disabled = true);
    const old = b.textContent; b.textContent = "Working...";
    try { await act(() => api("/api/sim/advance", { hours: Number(b.dataset.adv) })); }
    finally { b.textContent = old; all.forEach(x => x.disabled = false); }
  });
  render();
  clearInterval(refreshTimer);
  refreshTimer = setInterval(() => { if (!document.hidden && !document.activeElement?.matches("input,select")) render(); }, 10000);
}

// ------------------------------------------------------------------ shell
const VIEWS = [
  ["overview", "Overview"], ["approvals", "Approvals"], ["lots", "Lots"], ["auction", "Auction"],
  ["trucks", "Trucks"], ["intake", "Intake check"], ["payments", "Payments"], ["people", "People"],
  ["report", "Weekly report"], ["ai", "AI"], ["messages", "Messages"], ["settings", "Prices & backup"],
];
async function render() {
  OV = await api("/api/overview");
  $("market-name").textContent = OV.market;
  $("week-label").textContent = OV.week.label;
  $("phase").textContent = OV.week.phase;
  $("clock").textContent = OV.now + " CAT" + (OV.simulated ? " (simulated)" : "");
  $("sim-controls").classList.toggle("hidden", !OV.simulated);
  $("phones").replaceChildren(...Object.entries(OV.phones).map(([ch, p]) =>
    chip(`${ch} phone ${p.connected ? "connected" : "offline"}`, p.connected ? "good" : "bad")));
  $("nav").replaceChildren(...VIEWS.map(([k, label]) => el("button", { class: k === VIEW ? "on" : null, onclick: () => { VIEW = k; render(); } },
    label, k === "approvals" && OV.approvals ? el("span", { class: "badge" }, OV.approvals) : null)));
  const v = await VIEW_FN[VIEW]();
  $("view").replaceChildren(...[v].flat().filter(Boolean));
}

// ------------------------------------------------------------------ views
const PHASES = ["intake", "auction", "vote", "tender", "pickup", "settle", "closed"];
const VIEW_FN = {
  async overview() {
    const o = OV, w = o.week, pool = o.pool;
    const total = Object.values(pool).reduce((a, b) => a + b.kg, 0);
    const idx = PHASES.indexOf(w.phase);
    const colors = { A: "var(--good)", B: "var(--ink2)", C: "var(--rust)" };
    const ai = o.ai;
    return [
      el("div", { class: "grid" },
        card("This week",
          el("div", { class: "big" }, w.label),
          el("div", { class: "steps" }, PHASES.map((p, i) => el("span", { class: "step " + (i < idx ? "done" : i === idx ? "now" : "") }, p))),
          el("p", { class: "muted" }, `Intake closes ${w.times.intake_close} - auction Thu - pickup Fri`)),
        card(w.phase === "intake" || w.phase === "pre" ? "Soybean offered" : "Soybean this week",
          el("div", { class: "big" }, kg(total)),
          el("div", { class: "bar" }, ["A", "B", "C"].map(g => pool[g] ? el("span", { style: `width:${pool[g].kg / total * 100}%;background:${colors[g]}` }) : null)),
          el("div", { class: "legend" }, ["A", "B", "C"].map(g => el("span", {}, el("i", { class: "dot", style: `background:${colors[g]}` }),
            `Grade ${g}: ${kg(pool[g]?.kg || 0)} (${pool[g]?.lots || 0} lots)`)))),
        card("Buyers",
          el("div", { class: "big" }, String(o.demand.buyers || 0)),
          el("p", { class: "muted" }, `declared demand for ${kg(o.demand.kg)}`)),
        card("Reference price",
          el("div", { class: "big" }, o.reference.price ? kw(o.reference.price) + "/kg" : "missing"),
          el("p", { class: "muted" }, o.reference.age_days === null ? "Enter a price on Prices & backup." : `${o.reference.age_days} days old`),
          el("div", { class: "row" }, "Rain forecast:",
            el("button", { class: o.rain ? "danger" : null, onclick: () => act(() => api("/api/rain", { on: !o.rain })) }, o.rain ? "On - turn off" : "Off - turn on")))),
      o.simulated || o.checklist.every(c => c.done || c.optional) ? null : card("Before the first market week",
        el("div", { class: "stack" }, o.checklist.map(c => el("div", { class: "row" },
          chip(c.done ? "done" : c.optional ? "optional" : "to do", c.done ? "good" : c.optional ? "plain" : "warn"), c.item)))),
      el("div", { class: "grid" },
        card("Needs attention",
          o.approvals ? el("p", {}, el("button", { class: "primary", onclick: () => { VIEW = "approvals"; render(); } }, `${o.approvals} decision(s) waiting`)) : el("p", { class: "muted" }, "No decisions waiting."),
          o.loop_error ? el("div", { class: "alert critical" }, "Market loop error: " + o.loop_error) : null,
          el("div", { class: "stack" }, o.alerts.map(a => el("div", { class: "alert " + a.level }, `${a.created_at}  ${a.text}`))),
          o.alerts.length ? el("button", { class: "link", onclick: () => act(() => api("/api/alerts/seen", {})) }, "Mark alerts as read") : null),
        card("Today",
          o.briefing ? el("p", {}, o.briefing.text) : null,
          o.briefing ? el("p", { class: "muted" }, `Written by the AI at ${o.briefing.at} from the checked facts below.`) : null,
          el("div", { class: "stack" }, o.today.attention.map(t => el("div", { class: "alert" }, t)),
            o.today.fine.map(t => el("div", { class: "alert info" }, t)),
            !o.today.attention.length ? el("div", { class: "alert info" }, "Nothing needs action right now.") : null),
          ai.brain.available ? el("button", { onclick: () => act(() => api("/api/briefing", {}), "Writing the briefing (about a minute)") }, "Write now") : null),
        card("AI",
          el("p", {}, "SMS reader: ", ai.reader.available ? chip("model " + ai.reader.model, "good") : chip("rules only", "warn")),
          el("p", {}, "Operator brain: ", ai.brain.available ? chip(ai.brain.model + " - " + ai.brain_mode, "good") : chip("rule policy only", "warn")),
          ai.shadow.proposals ? el("p", { class: "muted" }, `Shadow agreement with rules: ${pct(ai.shadow.agreement)} of ${ai.shadow.proposals} proposals`) : null,
          el("p", { class: "muted" }, `Texts waiting to send: ${o.outbox}`))),
    ];
  },

  async approvals() {
    const rows = await api("/api/approvals");
    const label = { accept_below_reserve: "Accept price below reserve", award_truck_over_cap: "Truck above transport cap",
      apply_quality_penalty: "Quality penalty", resolve_dispute: "Re-test disputed sample", postpone_week: "Postpone this week",
      early_auction: "Open auction early" };
    return card("Decisions for a person",
      el("p", { class: "muted" }, "The market waits for you on these. Every decision is recorded with your name."),
      table([
        { h: "When", f: r => r.created_at }, { h: "Decision", f: r => label[r.action] || r.action },
        { h: "Why", f: r => r.reason }, { h: "Status", f: r => statusChip(r.status) },
        { h: "", f: r => r.status !== "pending" ? (r.resolved_by || "") : el("div", { class: "row" },
          el("button", { class: "good", onclick: () => confirm("Approve: " + r.reason) && act(() => api(`/api/approvals/${r.id}`, { approve: true }), "Approved") }, "Approve"),
          el("button", { class: "danger", onclick: () => confirm("Reject: " + r.reason) && act(() => api(`/api/approvals/${r.id}`, { approve: false }), "Rejected") }, "Reject")) },
      ], rows, "No decisions so far."));
  },

  async lots() {
    const rows = await api("/api/lots");
    return card("Lots", table([
      { h: "Lot", f: r => r.code }, { h: "Farmer", f: r => r.farmer }, { h: "Pickup", f: r => r.pickup_point || "-" },
      { h: "Kg", num: 1, f: r => kg(r.kg) }, { h: "Bags", num: 1, f: r => r.bags }, { h: "Dryness", f: r => r.dryness.replace("_", " ") },
      { h: "Ask", num: 1, f: r => r.ask_price ? kw(r.ask_price) : "-" }, { h: "Grade", f: r => r.final_grade ? `${r.prelim_grade} > ${r.final_grade}` : r.prelim_grade },
      { h: "Pool", f: r => r.pool || "-" }, { h: "Risk", num: 1, f: r => chip(Math.round(r.risk), r.risk >= 70 ? "bad" : r.risk >= 50 ? "warn" : "plain") },
      { h: "Price", num: 1, f: r => r.offered_price ? kw(r.offered_price) : "-" }, { h: "Status", f: r => statusChip(r.status) },
    ], rows, "No lots yet."));
  },

  async auction() {
    const rows = await api("/api/auctions");
    if (!rows.length) return card("Auction", el("p", { class: "muted" }, "No auction yet this season."));
    return rows.map(a => {
      const books = Object.entries(a.result).filter(([k]) => !k.startsWith("_"));
      return card(`${a.kind} auction ${a.label}`,
        el("div", { class: "row" }, statusChip(a.status), el("span", { class: "muted" }, `round 1 closes ${a.round1_close}, round 2 ${a.round2_close}`)),
        books.length ? table([
          { h: "Book", f: ([b]) => b.replace("premium-", "Premium grade ") }, { h: "Supply", num: 1, f: ([, r]) => kg(r.supply_kg) },
          { h: "Sold", num: 1, f: ([, r]) => kg(r.sold_kg) }, { h: "Clearing price", num: 1, f: ([, r]) => kw(r.price) },
          { h: "Reserve", num: 1, f: ([, r]) => kw(r.reserve) },
          { h: "", f: ([, r]) => r.held ? chip("waiting for approval", "warn") : r.rejected ? chip("rejected", "bad") : r.accepted_below_reserve ? chip("accepted below reserve", "warn") : "" },
        ], books) : null,
        el("h3", { style: "margin-top:14px" }, "Bids"),
        table([{ h: "Time", f: b => b.created_at }, { h: "Buyer", f: b => b.buyer }, { h: "Book", f: b => b.book },
          { h: "Round", num: 1, f: b => b.round }, { h: "Price", num: 1, f: b => kw(b.price) }, { h: "Kg", num: 1, f: b => kg(b.kg) }],
          [...a.bids].sort((x, y) => x.book.localeCompare(y.book) || y.price - x.price)),
        el("h3", { style: "margin-top:14px" }, "Awards"),
        table([{ h: "Buyer", f: x => x.buyer }, { h: "Book", f: x => x.book }, { h: "Price", num: 1, f: x => kw(x.price) },
          { h: "Kg", num: 1, f: x => kg(x.kg) }, { h: "Status", f: x => x.dropped ? statusChip("dropped") : x.confirmed ? statusChip("confirmed") : statusChip("pending") }], a.allocations));
    });
  },

  async report() {
    const rows = await api("/api/report");
    const sign = (v) => v === null ? "-" : (v >= 0 ? "+" : "") + Math.round(v * 1000) / 10 + "%";
    return [card("Weekly report: sales",
      el("p", { class: "muted" }, "Average price is what farmers were paid per kg after the intake check. Compare it with the reference price entered for that week."),
      table([
        { h: "Week", f: r => r.week }, { h: "Farmers", num: 1, f: r => r.farmers_offering }, { h: "Offered", num: 1, f: r => kg(r.offered_kg) },
        { h: "Sold", num: 1, f: r => kg(r.sold_kg) }, { h: "Avg price", num: 1, f: r => r.avg_price ? kw(r.avg_price) : "-" },
        { h: "Reference", num: 1, f: r => r.reference_price ? kw(r.reference_price) : "-" },
        { h: "vs reference", num: 1, f: r => chip(sign(r.vs_reference), r.vs_reference === null ? "plain" : r.vs_reference >= 0 ? "good" : "warn") },
        { h: "Paid", num: 1, f: r => kw(r.paid_total) }, { h: "Owed", num: 1, f: r => kw(r.owed_total) },
      ], rows, "No weeks yet.")),
      card("Weekly report: quality, logistics, competition", table([
        { h: "Week", f: r => r.week },
        { h: "Grade A", num: 1, f: r => kg(r.grades.A.kg) }, { h: "Grade B", num: 1, f: r => kg(r.grades.B.kg) }, { h: "Grade C", num: 1, f: r => kg(r.grades.C.kg) },
        { h: "Said NO", num: 1, f: r => r.said_no }, { h: "Rejected", num: 1, f: r => r.rejected }, { h: "No-shows", num: 1, f: r => r.no_shows },
        { h: "Trucks", num: 1, f: r => kw(r.truck_cost) }, { h: "Bidders", num: 1, f: r => r.bidders },
        { h: "Top buyer share", num: 1, f: r => r.top_buyer_share === null ? "-" : chip(pct(r.top_buyer_share), r.top_buyer_share > 0.7 ? "warn" : "plain") },
      ], rows, "No weeks yet.")),
      card("Reading the competition columns",
        el("p", { class: "muted" }, "Bidders is how many buyers placed at least one bid. Top buyer share is the part of all awarded kilograms that the largest buyer won. A share above 70% week after week means one processor still dominates; invite more buyers before trusting the price signal."))];
  },

  async trucks() {
    const rows = await api("/api/trucks");
    if (!rows.length) return card("Trucks", el("p", { class: "muted" }, "No truck jobs yet."));
    const drivers = (await api("/api/participants")).filter(p => p.role === "driver" && p.active);
    const manual = (j) => {
      const d = el("select", {}, drivers.map(x => el("option", { value: x.id }, `${x.name} (${kg(x.capacity_kg)})`)));
      const p = el("input", { type: "number", min: 1, required: true, placeholder: "agreed price (K)" });
      return el("form", { class: "form", onsubmit: (e) => { e.preventDefault();
        if (confirm(`Assign ${j.code} to ${d.selectedOptions[0].textContent} for ${kw(+p.value)}? The driver gets the pickup list by SMS.`))
          act(() => api(`/api/trucks/${j.code}/assign`, { driver_id: +d.value, price: +p.value }), "Driver assigned"); } },
        el("label", {}, "Driver arranged by phone", d), el("label", {}, "Price", p), el("button", { class: "primary", type: "submit" }, "Assign"));
    };
    return rows.map(j => card(`Truck job ${j.code}`,
      ["failed", "held"].includes(j.status) ? manual(j) : null,
      el("div", { class: "row" }, statusChip(j.status), `${kg(j.total_kg)} - cap ${kw(j.cap)}`, j.driver ? ` - ${j.driver} at ${kw(j.price)}` : ""),
      table([{ h: "#", f: (s) => j.stops.indexOf(s) + 1 }, { h: "Pickup point", f: s => s.point }, { h: "Lots", f: s => s.lots.join(", ") },
        { h: "Bags", num: 1, f: s => s.bags }, { h: "Kg", num: 1, f: s => kg(s.kg) }], j.stops),
      el("h3", { style: "margin-top:14px" }, "Driver offers"),
      table([{ h: "Driver", f: b => b.driver }, { h: "Reputation", num: 1, f: b => Math.round(b.reputation) }, { h: "Offer", num: 1, f: b => kw(b.price) }], j.bids, "No offers yet.")));
  },

  async intake() {
    const lots = (await api("/api/lots")).filter(l => ["yes", "picked"].includes(l.status));
    const f = { lot: el("select", {}, lots.map(l => el("option", { value: l.code }, `${l.code} - ${l.farmer} - ${kg(l.kg)}`))),
      kg: el("input", { type: "number", step: "0.1", min: "0" }), moisture: el("input", { type: "number", step: "0.1", min: "0", max: "40" }),
      foreign: el("input", { type: "number", step: "0.1", min: "0", max: "100" }), splits: el("input", { type: "number", step: "0.1", min: "0", max: "100" }) };
    const out = el("p", { class: "muted" });
    const disputes = (await api("/api/disputes")).filter(d => d.status === "retest_ordered");
    const rt = { moisture: el("input", { type: "number", step: "0.1", min: "0", max: "40" }),
      foreign: el("input", { type: "number", step: "0.1", min: "0", max: "100" }), splits: el("input", { type: "number", step: "0.1", min: "0", max: "100" }) };
    const rlot = el("select", {}, disputes.map(d => el("option", { value: d.code }, `${d.code} - ${d.farmer}`)));
    const retestCard = disputes.length ? card("Re-test a disputed sample",
      el("p", { class: "muted" }, "Open the sealed sample and measure it again, ideally by a different person. The re-test decides the grade and pay."),
      el("form", { class: "form", onsubmit: async (e) => { e.preventDefault();
        const r = await act(() => api("/api/inspections/retest", { lot: rlot.value, moisture: +rt.moisture.value, foreign: +rt.foreign.value, splits: +rt.splits.value }));
        if (r) toast(r.message); } },
        el("label", {}, "Lot", rlot), el("label", {}, "Moisture (%)", rt.moisture), el("label", {}, "Foreign matter (%)", rt.foreign),
        el("label", {}, "Split beans (%)", rt.splits), el("button", { class: "primary", type: "submit" }, "Record re-test"))) : null;
    return [retestCard, card("Intake check",
      el("p", { class: "muted" }, "Weigh each lot and measure it with the moisture meter and the sieve. The grade and the farmer's pay follow from these numbers. A sealed sample is kept for disputes."),
      lots.length ? el("form", { class: "form", onsubmit: async (e) => { e.preventDefault();
        const body = { lot: f.lot.value, kg: +f.kg.value, moisture: +f.moisture.value, foreign: +f.foreign.value, splits: +f.splits.value };
        const r = await act(() => api("/api/inspections", body)); if (r) out.textContent = r.message; } },
        el("label", {}, "Lot", f.lot), el("label", {}, "Weight (kg)", f.kg), el("label", {}, "Moisture (%)", f.moisture),
        el("label", {}, "Foreign matter (%)", f.foreign), el("label", {}, "Split beans (%)", f.splits),
        el("button", { class: "primary", type: "submit" }, "Record")) : el("p", {}, "No lots are waiting for an intake check."),
      out)];
  },

  async payments() {
    const rows = await api("/api/settlements");
    const pending = rows.filter(r => r.status === "pending").reduce((a, r) => a + r.amount, 0);
    return card("Payments to farmers",
      el("p", {}, "Waiting to be paid: ", el("b", {}, kw(pending))),
      el("p", { class: "muted" }, "Pay first, then mark as paid; the farmer gets a confirmation SMS. Cash paid by a driver counts only after the farmer replies RECEIVED."),
      table([{ h: "Lot", f: r => r.code }, { h: "Farmer", f: r => r.farmer }, { h: "Kg", num: 1, f: r => kg(r.kg) },
        { h: "Price", num: 1, f: r => kw(r.price) }, { h: "Amount", num: 1, f: r => kw(r.amount) }, { h: "Status", f: r => statusChip(r.status) },
        { h: "", f: r => r.status !== "pending" ? (r.method || "") : el("div", { class: "row" }, ["mobile money", "cash", "bank"].map(mth =>
          el("button", { onclick: () => confirm(`Mark ${kw(r.amount)} to ${r.farmer} as paid by ${mth}?`) && act(() => api(`/api/settlements/${r.id}/paid`, { method: mth }), "Marked as paid") }, mth))) },
      ], rows, "No payments yet."));
  },

  async people() {
    const rows = await api("/api/participants");
    const f = { role: el("select", {}, ["farmer", "buyer", "driver", "inspector"].map(r => el("option", { value: r }, r))),
      name: el("input", { maxlength: 60, required: true }), phone: el("input", { maxlength: 16, required: true, placeholder: "+2609..." }),
      pickup: el("input", { maxlength: 40, placeholder: "village or landmark" }), cap: el("input", { type: "number", min: 0, placeholder: "trucks only" }) };
    const secret = el("div");
    const showPin = (who, pin) => secret.replaceChildren(el("div", { class: "card" },
      el("p", {}, `PIN for ${who}. Give it to them in person; it will not be shown again.`), el("div", { class: "secret" }, pin),
      el("button", { onclick: () => secret.replaceChildren() }, "I have handed it over")));
    return [
      card("Add a participant",
        el("form", { class: "form", onsubmit: async (e) => { e.preventDefault();
          const body = { role: f.role.value, name: f.name.value.trim(), phone: f.phone.value.trim(),
            pickup_point: f.pickup.value.trim() || null, capacity_kg: f.cap.value ? +f.cap.value : null };
          const r = await act(() => api("/api/participants", body), "Added");
          if (r && r.pin) showPin(body.name, r.pin); } },
          el("label", {}, "Role", f.role), el("label", {}, "Name", f.name), el("label", {}, "Phone", f.phone),
          el("label", {}, "Pickup point", f.pickup), el("label", {}, "Truck capacity (kg)", f.cap),
          el("button", { class: "primary", type: "submit" }, "Add")),
        el("p", { class: "muted" }, "Farmers can also register themselves by SMS. Buyers, drivers and inspectors get a PIN they must add to binding commands, e.g. BID A 9.8 4000 #123456."),
        secret),
      card("Participants", table([
        { h: "Role", f: r => r.role }, { h: "Name", f: r => r.name }, { h: "Phone", f: r => r.phone },
        { h: "Pickup / capacity", f: r => r.pickup_point || (r.capacity_kg ? kg(r.capacity_kg) : "-") },
        { h: "Reputation", num: 1, f: r => Math.round(r.reputation) },
        { h: "Status", f: r => !r.active ? chip("inactive") : r.locked_until && r.locked_until > OV.now ? chip("locked", "bad") :
          r.suspended_until && r.suspended_until > OV.now ? chip("suspended to " + r.suspended_until.slice(0, 10), "warn") : chip("active", "good") },
        { h: "", f: r => el("div", { class: "row" },
          r.role !== "farmer" ? el("button", { onclick: async () => { if (!confirm("Issue a new PIN for " + r.name + "? The old PIN stops working.")) return;
            const x = await act(() => api(`/api/participants/${r.id}/pin`, {})); if (x) showPin(r.name, x.pin); } }, "New PIN") : null,
          el("button", { onclick: () => act(() => api(`/api/participants/${r.id}/active`, { on: !r.active })) }, r.active ? "Deactivate" : "Activate")) },
      ], rows)),
    ];
  },

  async ai() {
    const o = OV.ai, rows = await api("/api/decisions");
    const actions = ["send_storage_advice", "express_auction", "send_vote_reminder", "stale_price_alert", "open_main_auction", "postpone_week", "early_auction"];
    const mode = el("select", {}, ["off", "shadow", "active"].map(m => el("option", { value: m, selected: m === o.brain_mode }, m)));
    const boxes = actions.map(a => el("label", { style: "display:flex;gap:6px;align-items:center" },
      el("input", { type: "checkbox", value: a, checked: o.brain_actions_enabled.includes(a) }), a.replace(/_/g, " ")));
    return [
      el("div", { class: "grid" },
        card("SMS reader (tier 1)",
          o.reader.available ? el("p", {}, chip("loaded", "good"), " ", o.reader.model) : el("p", {}, chip("rules only", "warn"), " ", o.reader.error || ""),
          o.reader.last_latency_s !== null ? el("p", { class: "muted" }, `last answer ${o.reader.last_latency_s} s`) : null,
          el("p", { class: "muted" }, "Reads free-text farmer messages. Every value it returns must appear in the message, and nothing is saved until the farmer confirms the read-back.")),
        card("Operator brain (tier 2)",
          o.brain.available ? el("p", {}, chip("loaded", "good"), " ", o.brain.model) : el("p", {}, chip("rule policy only", "warn"), " ", o.brain.error || ""),
          o.shadow.proposals ? el("p", {}, `Agreement with rules in shadow mode: ${pct(o.shadow.agreement)} (${o.shadow.proposals} proposals)`) : null,
          el("p", { class: "muted" }, "Proposes actions with reasons. It never acts directly: guardrails check every proposal, and some always need you."))),
      await modelsCard(),
      card("Brain authority",
        el("p", { class: "muted" }, "Shadow: the brain only advises and is scored against the rules. Active: the brain decides the actions ticked below; all other actions stay rule-based. Start with shadow."),
        el("div", { class: "row" }, el("label", {}, "Mode", mode)),
        el("div", { class: "grid", style: "margin-top:10px" }, boxes),
        el("button", { class: "primary", style: "margin-top:12px", onclick: () => {
          const enabled = boxes.map(b => b.querySelector("input")).filter(i => i.checked).map(i => i.value);
          if (mode.value === "active" && !confirm("Give the brain authority over: " + (enabled.join(", ") || "nothing") + "?")) return;
          act(() => api("/api/ai", { brain_mode: mode.value, brain_actions_enabled: enabled }), "Saved"); } }, "Save")),
      card("Decision log", table([
        { h: "Time", f: r => r.created_at }, { h: "By", f: r => r.source + (r.mode === "shadow" ? " (shadow)" : "") },
        { h: "Action", f: r => r.action.replace(/_/g, " ") + (r.params.lots ? " " + r.params.lots.join(", ") : "") },
        { h: "Guardrail", f: r => statusChip(r.verdict) }, { h: "Done", f: r => r.executed ? "yes" : "-" },
        { h: "Agrees", f: r => r.agreed === null ? "" : r.agreed ? "yes" : "no" }, { h: "Reason", f: r => r.reason },
      ], rows, "No decisions yet.")),
    ];
  },

  async messages() {
    const rows = await api("/api/messages");
    const parts = [];
    if (OV.simulated) {
      const ch = el("select", {}, el("option", { value: "sell" }, "sell number"), el("option", { value: "buy" }, "buy number"));
      const ph = el("input", { value: "+260970000099", maxlength: 16 }), tx = el("input", { maxlength: 480, style: "min-width:280px", placeholder: "e.g. 6 bags dry K9" });
      const out = el("div", { class: "stack" });
      parts.push(card("Test SMS (simulation)", el("form", { class: "form", onsubmit: async (e) => { e.preventDefault();
        const r = await act(() => api("/api/sim/sms", { channel: ch.value, phone: ph.value, text: tx.value }));
        if (r) out.replaceChildren(...r.replies.map(t => el("div", { class: "sms" }, "Dure: " + t))); tx.value = ""; } },
        el("label", {}, "To", ch), el("label", {}, "From phone", ph), el("label", {}, "Text", tx), el("button", { class: "primary", type: "submit" }, "Send")), out));
    }
    parts.push(card("SMS log", el("p", { class: "muted" }, "PINs are removed before messages are stored."), table([
      { h: "Time", f: r => r.created_at }, { h: "", f: r => r.direction === "in" ? "in" : "out" }, { h: "Number", f: r => r.channel },
      { h: "Phone", f: r => r.phone }, { h: "Text", f: r => el("span", { class: "sms" }, r.text) },
      { h: "Read by", f: r => r.parser || "" }, { h: "Status", f: r => statusChip(r.status) }], rows)));
    return parts;
  },

  async settings() {
    const prices = await api("/api/prices"), auditRes = await api("/api/audit"), audit = auditRes.rows;
    const p = { date: el("input", { type: "date", required: true, value: OV.now.slice(0, 10) }), source: el("input", { required: true, maxlength: 80, placeholder: "e.g. processor posted price" }),
      price: el("input", { type: "number", step: "0.01", min: "0", required: true }) };
    const pass = el("input", { type: "password", minlength: 12, maxlength: 256, required: true });
    return [
      card("Reference price",
        el("form", { class: "form", onsubmit: (e) => { e.preventDefault();
          act(() => api("/api/prices", { date: p.date.value, source: p.source.value.trim(), price: +p.price.value }), "Saved"); } },
          el("label", {}, "Date", p.date), el("label", {}, "Source", p.source), el("label", {}, "Price per kg (K)", p.price),
          el("button", { class: "primary", type: "submit" }, "Add")),
        table([{ h: "Date", f: r => r.date }, { h: "Source", f: r => r.source }, { h: "Price", num: 1, f: r => kw(r.price) }], prices)),
      card("Encrypted backup",
        el("p", { class: "muted" }, "Writes an encrypted copy of all market data to the backups folder. Keep the passphrase somewhere safe; without it the backup cannot be opened."),
        el("form", { class: "form", onsubmit: async (e) => { e.preventDefault();
          const r = await act(() => api("/api/backup", { passphrase: pass.value })); pass.value = ""; if (r) toast("Saved " + r.file); } },
          el("label", {}, "Passphrase (12+ characters)", pass), el("button", { class: "primary", type: "submit" }, "Create backup")),
        el("p", {}, el("a", { href: "/api/export/registry.csv" }, "Download farmer registry (CSV)"))),
      await accountsCard(),
      card("Audit log",
        auditRes.integrity.ok ? el("div", {}, el("p", {}, chip("intact", "good"), ` ${auditRes.integrity.checked} entries verified: none edited or removed.`),
            auditRes.integrity.fingerprint ? el("p", { class: "muted" }, "Audit fingerprint: ", el("b", { class: "sms" }, auditRes.integrity.fingerprint),
              " - write it in the paper logbook (or send it to your supervisor) every Saturday. A later rewrite of the log will not match it.") : null)
          : el("div", { class: "alert critical" }, `The audit log was altered at entry #${auditRes.integrity.broken_at}. Treat records after it as untrusted and report this.`),
        table([{ h: "Time", f: r => r.created_at }, { h: "User", f: r => r.username }, { h: "Action", f: r => r.action },
        { h: "Detail", f: r => r.detail }], audit)),
    ];
  },
};

async function accountsCard() {
  const users = await api("/api/users");
  const cur = el("input", { type: "password", maxlength: 128, required: true, autocomplete: "current-password" });
  const nw = el("input", { type: "password", minlength: 12, maxlength: 128, required: true, autocomplete: "new-password" });
  const un = el("input", { maxlength: 32, required: true }), up = el("input", { type: "password", minlength: 12, maxlength: 128, required: true });
  return card("Operator accounts",
    table([{ h: "User", f: u => u.username }, { h: "Role", f: u => u.role }, { h: "Since", f: u => u.created_at }], users),
    el("h3", { style: "margin-top:14px" }, "Change my password"),
    el("form", { class: "form", onsubmit: async (e) => { e.preventDefault();
      await act(() => api("/api/password", { current: cur.value, new: nw.value }), "Password changed; other sessions signed out");
      cur.value = ""; nw.value = ""; } },
      el("label", {}, "Current password", cur), el("label", {}, "New password (12+)", nw), el("button", { class: "primary", type: "submit" }, "Change")),
    el("h3", { style: "margin-top:14px" }, "Add an operator (admin only)"),
    el("form", { class: "form", onsubmit: async (e) => { e.preventDefault();
      await act(() => api("/api/users", { username: un.value.trim(), password: up.value }), "Operator added"); up.value = ""; } },
      el("label", {}, "Username", un), el("label", {}, "Password (12+)", up), el("button", { type: "submit" }, "Add")));
}

async function modelsCard() {
  const md = await api("/api/models");
  const pick = (tier) => {
    const sel = el("select", {}, el("option", { value: "" }, "(none - use rules)"),
      md.files.map(f => el("option", { value: f.file, selected: md[tier] === f.file },
        `${f.file} (${f.gb} GB)${f.known ? " - verified" : ""}`)));
    const sha = el("input", { maxlength: 64, placeholder: "SHA-256, only for models not on Dure's list", style: "min-width:320px" });
    return el("form", { class: "form", onsubmit: async (e) => { e.preventDefault();
      const r = await act(() => api("/api/models", { tier, file: sel.value || null, sha256: sha.value.trim() || null }),
        sel.value ? "Model loaded" : "Model removed");
      if (r) sha.value = ""; } },
      el("label", {}, tier === "reader" ? "SMS reader model" : "Operator brain model", sel), el("label", {}, "Fingerprint", sha),
      el("button", { class: "primary", type: "submit" }, "Load"));
  };
  return card("Models",
    el("p", { class: "muted" }, "Copy .gguf model files into this folder, then choose them here: ", el("b", {}, md.folder)),
    el("p", { class: "muted" }, "A model loads only if its fingerprint matches Dure's verified list or one you paste from the official download page. A changed file is refused."),
    pick("reader"), el("div", { style: "height:10px" }), pick("brain"),
    md.files.length ? table([{ h: "File", f: f => f.file }, { h: "Size", num: 1, f: f => f.gb + " GB" }, { h: "Verified for", f: f => f.tier || "-" },
      { h: "Note", f: f => f.note || "" }], md.files) : el("p", { class: "muted" }, "No model files in the folder yet."));
}

boot();
