// Dure operator console v3: Overview, Price, the week calendar, market charts in a trading-desk style,
// the evidence behind Dure Mind's hand-offs, and the simulation's preparation screen.
// Uses the helpers in app.js (el, svg, api, act, panel, table, tag, money, kg, ...). Text from the market is always
// set as text, never as HTML.
"use strict";

// ------------------------------------------------------------------ small helpers
const fmtPhone = (p) => {
  const m = String(p || "").match(/^\+(670|260|62|351)(\d+)$/);
  if (!m) return p || "";
  const d = m[2];
  return `+${m[1]} ` + (d.length === 8 ? `${d.slice(0, 4)} ${d.slice(4)}` : d.length === 9 ? `${d.slice(0, 3)} ${d.slice(3, 6)} ${d.slice(6)}` : d.replace(/(\d{3})(?=\d)/g, "$1 "));
};
const tOf = (s) => dt(s).getTime();
const HOUR = 3600000, DAY = 86400000;
function dshort(d) { return `${DAYS[(d.getDay() + 6) % 7]} ${d.getDate()}`; }
function hhmm(d) { return d.toTimeString().slice(0, 5); }

// ------------------------------------------------------------------ chart: time series with crosshair (trading-desk style)
// Value scale on the right, time along the bottom, a crosshair that reads out every series at the cursor,
// and axis tags for the exact value and time. One y axis only.
function tvChart(o) {
  const W = o.w || 720, H = o.h || 240, L = 8, R = 62, T = 26, B = 22;
  const all = o.series.flatMap(s => s.pts);
  if (all.length < 2) return el("div", { class: "empty-chart" }, o.empty || "Not enough data yet.");
  const t0 = o.t0 ?? Math.min(...all.map(p => p.t)), t1 = o.t1 ?? Math.max(...all.map(p => p.t));
  const vals = all.map(p => p.v).concat((o.band || []).flatMap(b => [b.lo, b.hi])).filter(v => v !== null && v !== undefined);
  let lo = o.zero ? 0 : Math.min(...vals), hi = Math.max(...vals);
  const pad = (hi - lo) * 0.12 || Math.abs(hi) * 0.05 || 1; if (!o.zero) lo -= pad; hi += pad;
  const X = (t) => L + (t - t0) / Math.max(1, t1 - t0) * (W - L - R), Y = (v) => T + (1 - (v - lo) / (hi - lo)) * (H - T - B);
  const g = svg("svg", { viewBox: `0 0 ${W} ${H}`, class: "tv", role: "img", "aria-label": o.label || "" });
  // grid and right-hand value scale
  for (let k = 0; k <= 4; k++) {
    const v = lo + (hi - lo) * k / 4;
    g.append(svg("line", { x1: L, x2: W - R, y1: Y(v), y2: Y(v), class: "grid" }),
      svg("text", { x: W - R + 8, y: Y(v) + 4, class: "ax" }, o.fmt(v)));
  }
  // time ticks
  const span = t1 - t0, step = span > 20 * DAY ? 7 * DAY : span > 3 * DAY ? DAY : span > 18 * HOUR ? 6 * HOUR : HOUR * 3;
  const first = Math.ceil(t0 / step) * step;
  for (let t = first; t <= t1; t += step) {
    const d = new Date(t);
    g.append(svg("line", { x1: X(t), x2: X(t), y1: T, y2: H - B, class: "grid v" }),
      svg("text", { x: X(t), y: H - 6, class: "ax", "text-anchor": "middle" }, step >= DAY ? dshort(d) : hhmm(d)));
  }
  (o.marks || []).forEach(m => {             // vertical event marks (auction close, today)
    if (m.t < t0 || m.t > t1) return;
    g.append(svg("line", { x1: X(m.t), x2: X(m.t), y1: T, y2: H - B, class: "mark " + (m.kind || "") }),
      svg("text", { x: X(m.t) + 4, y: T + 10, class: "ax mk" }, m.label));
  });
  if (o.band && o.band.length > 1) {
    const up = o.band.map(b => `${X(b.t)},${Y(b.hi)}`), dn = [...o.band].reverse().map(b => `${X(b.t)},${Y(b.lo)}`);
    g.append(svg("polygon", { points: up.concat(dn).join(" "), class: "band" }));
  }
  o.series.forEach((s, si) => {
    const p = s.pts.filter(q => q.v !== null && q.v !== undefined);
    if (!p.length) return;
    const pts = s.step ? p.flatMap((q, i) => i ? [[X(q.t), Y(p[i - 1].v)], [X(q.t), Y(q.v)]] : [[X(q.t), Y(q.v)]]) : p.map(q => [X(q.t), Y(q.v)]);
    if (s.area) {
      const id = "ga" + Math.random().toString(36).slice(2, 8);
      g.append(svg("defs", {}, svg("linearGradient", { id, x1: 0, x2: 0, y1: 0, y2: 1 },
        svg("stop", { offset: "0%", "stop-color": s.color, "stop-opacity": 0.22 }), svg("stop", { offset: "100%", "stop-color": s.color, "stop-opacity": 0.02 }))),
        svg("path", { d: `M${pts[0][0]},${Y(Math.max(lo, 0))}L` + pts.map(q => q.join(",")).join("L") + `L${pts[pts.length - 1][0]},${Y(Math.max(lo, 0))}Z`, fill: `url(#${id})` }));
    }
    g.append(svg("polyline", { points: pts.map(q => q.join(",")).join(" "), fill: "none", stroke: s.color, "stroke-width": s.w || 2,
      "stroke-dasharray": s.dash ? "5 4" : null, "stroke-linejoin": "round", "stroke-linecap": "round" }));
    if (s.dots) p.forEach(q => g.append(svg("circle", { cx: X(q.t), cy: Y(q.v), r: 4, fill: s.color, stroke: SURF, "stroke-width": 2 })));
    if (si === 0) {                                   // last value tag on the scale, as on a trading screen
      const lq = p[p.length - 1];
      g.append(svg("rect", { x: W - R + 2, y: Y(lq.v) - 9, width: R - 4, height: 18, rx: 4, fill: s.color }),
        svg("text", { x: W - R + 8, y: Y(lq.v) + 4, class: "ax tagv" }, o.fmt(lq.v)));
    }
  });
  // legend that reads out the values at the cursor
  const legend = svg("text", { x: L + 2, y: 14, class: "legend-t" });
  const setLegend = (t) => {
    legend.replaceChildren();
    if (t !== null) legend.append(svg("tspan", { class: "lt" }, (o.tfmt || ((x) => `${dshort(new Date(x))} ${hhmm(new Date(x))}`))(t) + "   "));
    o.series.forEach(s => {
      const p = s.pts.filter(q => q.v !== null && q.v !== undefined && (t === null || q.t <= t));
      const v = p.length ? p[p.length - 1].v : null;
      legend.append(svg("tspan", { fill: s.color, "font-weight": 600 }, "● "), svg("tspan", {}, `${s.name} ${v === null ? "-" : o.fmt(v)}   `));
    });
  };
  setLegend(null);
  g.append(legend);
  // crosshair
  const vx = svg("line", { class: "cross", y1: T, y2: H - B }), hy = svg("line", { class: "cross", x1: L, x2: W - R });
  const ty = svg("g", { class: "axtag" }, svg("rect", { width: R - 4, height: 18, rx: 4 }), svg("text", { x: 6, y: 13 }));
  const tx = svg("g", { class: "axtag" }, svg("rect", { width: 86, height: 18, rx: 4 }), svg("text", { x: 43, y: 13, "text-anchor": "middle" }));
  [vx, hy, ty, tx].forEach(n => n.setAttribute("visibility", "hidden"));
  g.append(vx, hy, ty, tx);
  const ov = svg("rect", { x: L, y: T, width: W - L - R, height: H - T - B, fill: "transparent" });
  ov.addEventListener("mousemove", (e) => {
    const r = g.getBoundingClientRect(), sx = (e.clientX - r.left) / r.width * W, sy = (e.clientY - r.top) / r.height * H;
    const t = t0 + (sx - L) / (W - L - R) * (t1 - t0), v = lo + (1 - (sy - T) / (H - T - B)) * (hi - lo);
    vx.setAttribute("x1", sx); vx.setAttribute("x2", sx); hy.setAttribute("y1", sy); hy.setAttribute("y2", sy);
    ty.setAttribute("transform", `translate(${W - R + 2},${sy - 9})`); ty.lastChild.textContent = o.fmt(v);
    tx.setAttribute("transform", `translate(${Math.min(W - R - 86, Math.max(L, sx - 43))},${H - B + 2})`);
    tx.lastChild.textContent = `${dshort(new Date(t))} ${hhmm(new Date(t))}`;
    [vx, hy, ty, tx].forEach(n => n.setAttribute("visibility", "visible"));
    setLegend(t);
  });
  ov.addEventListener("mouseleave", () => { [vx, hy, ty, tx].forEach(n => n.setAttribute("visibility", "hidden")); setLegend(null); });
  g.append(ov);
  return g;
}

// ------------------------------------------------------------------ chart: each auction as a candle, with volume
// open = Dure's opening price, high / low = the best and lowest bid, close = the clearing price; the bar under it is
// the kg sold. A dash marks Dure's baseline for that product. Hover a candle for all of it.
function candleChart(cs, o = {}) {
  if (!cs.length) return el("div", { class: "empty-chart" }, "Each finished auction appears here as a candle.");
  const W = o.w || 760, H = o.h || 300, L = 8, R = 62, T = 24, B = 22, VH = 50;
  const vals = cs.flatMap(c => [c.open, c.high, c.low, c.close, c.fair]).filter(v => v);
  let lo = Math.min(...vals), hi = Math.max(...vals); const pad = (hi - lo) * 0.1 || 0.1; lo -= pad; hi += pad;
  const PH = H - T - B - VH - 8;
  const n = cs.length, cw = Math.max(6, Math.min(22, (W - L - R) / n * 0.6));
  const X = (i) => L + (i + 0.5) / n * (W - L - R), Y = (v) => T + (1 - (v - lo) / (hi - lo)) * PH;
  const vmax = niceMax(Math.max(...cs.map(c => c.kg || 0), 1)), VY = (v) => H - B - v / vmax * VH;
  const g = svg("svg", { viewBox: `0 0 ${W} ${H}`, class: "tv", role: "img", "aria-label": "Auction results as candles" });
  for (let k = 0; k <= 4; k++) { const v = lo + (hi - lo) * k / 4; g.append(svg("line", { x1: L, x2: W - R, y1: Y(v), y2: Y(v), class: "grid" }), svg("text", { x: W - R + 8, y: Y(v) + 4, class: "ax" }, money(v))); }
  g.append(svg("line", { x1: L, x2: W - R, y1: H - B, y2: H - B, class: "grid" }));
  let lastWeek = "";
  cs.forEach((c, i) => {
    const up = (c.close ?? 0) >= (c.open ?? c.close ?? 0), cls = up ? "up" : "down";
    const o_ = c.open ?? c.close, cl = c.close ?? c.open;
    if (c.week !== lastWeek) { g.append(svg("text", { x: X(i), y: H - 6, class: "ax", "text-anchor": "middle" }, c.week)); lastWeek = c.week; }
    g.append(svg("rect", { x: X(i) - cw / 2, y: VY(c.kg || 0), width: cw, height: Math.max(0, H - B - VY(c.kg || 0)), class: "vol " + cls }));
    if (c.high && c.low) g.append(svg("line", { x1: X(i), x2: X(i), y1: Y(c.high), y2: Y(c.low), class: "wick " + cls }));
    if (o_ && cl) g.append(svg("rect", { x: X(i) - cw / 2, y: Y(Math.max(o_, cl)), width: cw, height: Math.max(1.5, Math.abs(Y(o_) - Y(cl))), rx: 1.5, class: "body " + cls }));
    if (c.fair) g.append(svg("line", { x1: X(i) - cw / 2 - 3, x2: X(i) + cw / 2 + 3, y1: Y(c.fair), y2: Y(c.fair), class: "fairdash" }));
    const name = c.book === "blended" ? "Mixed lot" : "Grade " + c.book.slice(-1);
    g.append(svg("rect", { x: X(i) - (W - L - R) / n / 2, y: T, width: (W - L - R) / n, height: H - T - B, fill: "transparent",
      "data-tip": `${c.deal} · ${name}\nOpened ${money(c.open)} · closed ${money(c.close)}\nBids ${money(c.low)} to ${money(c.high)} (${c.bids})\n` +
        `Dure's baseline ${money(c.fair)} · ${kg(c.kg)} sold` }));
  });
  return el("div", {}, g, el("div", { class: "legend" }, el("span", {}, el("i", { class: "sw up" }), "closed at or above the opening price"),
    el("span", {}, el("i", { class: "sw down" }), "closed below it"), el("span", {}, el("i", { class: "sw fair" }), "Dure's baseline"),
    el("span", {}, el("i", { class: "sw vol" }), "kg sold")));
}

// ------------------------------------------------------------------ the week, laid out like Google Calendar
// Steps that span days (offers open Monday to Wednesday) run as bars across the top; steps inside a day sit at their
// hours. The red line is now. Click a step to add it to Google Calendar or download the week.
const KCOL = { pool: "k-pool", survey: "k-survey", plan: "k-plan", auction: "k-auction", confirm: "k-confirm", vote: "k-vote",
  truck: "k-truck", pickup: "k-pickup", pay: "k-pay", express: "k-express" };
function gcal(cal, o = {}) {
  const start = dt(cal.start).getTime(), now = dt(cal.now).getTime();
  const h0 = o.h0 ?? 6, h1 = o.h1 ?? 22, hpx = o.hpx ?? 18;
  const today = Math.floor((now - start) / DAY);
  const multi = [], timed = [];
  for (const b of cal.blocks) {
    const s = tOf(b.start), e = tOf(b.end);
    const ds = Math.floor((s - start) / DAY), de = Math.floor((e - 1 - start) / DAY);
    (de > ds ? multi : timed).push({ ...b, s, e, ds: Math.max(0, ds), de: Math.min(6, de) });
  }
  // all-day lane: one row per bar, packed
  const rows = [];
  for (const b of multi.sort((a, b) => a.s - b.s)) {
    let r = rows.findIndex(row => row.every(x => x.de < b.ds || x.ds > b.de));
    if (r < 0) { rows.push([]); r = rows.length - 1; }
    rows[r].push(b); b.row = r;
  }
  const head = el("div", { class: "gc-head" }, el("div", { class: "gc-gut" }),
    cal.days.map((d, i) => { const dd = dt(d.date); return el("div", { class: "gc-dh" + (i === today ? " today" : "") },
      el("span", { class: "dw" }, DAYS[i]), el("span", { class: "dn" }, dd.getDate())); }));
  const lane = el("div", { class: "gc-lane", style: `grid-template-rows: repeat(${Math.max(1, rows.length)}, 22px)` }, el("div", { class: "gc-gut small muted" }, ""),
    multi.map(b => el("button", { class: "gc-bar " + (KCOL[b.kind] || "") + (b.e <= now ? " past" : b.s <= now ? " now" : ""),
      style: `grid-column: ${b.ds + 2} / ${b.de + 3}; grid-row: ${b.row + 1}`, onclick: (e) => gcPop(e, b, cal) },
      el("b", {}, b.label), ` ${dayhm(b.start)} – ${dayhm(b.end)}`)));
  const H = (h1 - h0) * hpx;
  const gutter = el("div", { class: "gc-gut gc-times", style: `height:${H}px` },
    Array.from({ length: h1 - h0 }, (_, k) => el("span", { style: `top:${k * hpx - 6}px` }, k ? `${String(h0 + k).padStart(2, "0")}:00` : "")));
  const cols = Array.from({ length: 7 }, (_, i) => {
    const c = el("div", { class: "gc-col" + (i === today ? " today" : i < today ? " past" : ""), style: `height:${H}px` });
    for (let k = 1; k < h1 - h0; k++) c.append(el("i", { class: "hr", style: `top:${k * hpx}px` }));
    const evs = timed.filter(b => b.ds === i).sort((a, b) => a.s - b.s);
    const lanes = [];               // side-by-side when two steps overlap, as Google Calendar does
    evs.forEach(b => { let l = lanes.findIndex(end => end <= b.s); if (l < 0) { lanes.push(0); l = lanes.length - 1; } lanes[l] = b.e; b.lane = l; });
    evs.forEach(b => {
      const day0 = start + i * DAY, top = Math.max(0, (b.s - day0) / HOUR - h0) * hpx, bot = Math.min(h1 - h0, (b.e - day0) / HOUR - h0) * hpx;
      const w = 100 / lanes.length;
      c.append(el("button", { class: "gc-ev " + (KCOL[b.kind] || "") + (b.e <= now ? " past" : b.s <= now ? " now" : ""),
        style: `top:${top}px;height:${Math.max(hpx, bot - top - 2)}px;left:${b.lane * w}%;width:calc(${w}% - 3px)`, onclick: (e) => gcPop(e, b, cal) },
        el("b", {}, b.label), el("span", {}, `${hm(b.start)}–${hm(b.end)}`)));
    });
    if (i === today) { const y = ((now - (start + i * DAY)) / HOUR - h0) * hpx; if (y > 0 && y < H) c.append(el("div", { class: "gc-now", style: `top:${y}px` })); }
    return c;
  });
  const body = el("div", { class: "gc-body" + (o.compact ? " compact" : "") }, gutter, cols);
  return el("div", { class: "gcal" }, head, lane, body);
}
function gcUrl(b, cal) {
  const f = (s) => { const d = dt(s); const p = (n) => String(n).padStart(2, "0"); return `${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}T${p(d.getHours())}${p(d.getMinutes())}00`; };
  const q = new URLSearchParams({ action: "TEMPLATE", text: `Dure: ${b.label}`, dates: `${f(b.start)}/${f(b.end)}`,
    details: `Dure market, week ${cal.week}`, ctz: (ST && ST.timezone) || "Asia/Dili" });
  return "https://calendar.google.com/calendar/render?" + q.toString();
}
function gcPop(e, b, cal) {
  e.stopPropagation();
  document.querySelectorAll(".gc-pop").forEach(p => p.remove());
  const p = el("div", { class: "gc-pop", role: "dialog" },
    el("div", { class: "t" }, el("i", { class: "sw " + (KCOL[b.kind] || "") }), b.label),
    el("div", { class: "small" }, `${longDate(b.start)} – ${dt(b.start).toDateString() === dt(b.end).toDateString() ? hm(b.end) : longDate(b.end)}`),
    el("div", { class: "row" },
      el("button", { class: "tonal", onclick: () => act(() => api("/api/open-external", { url: gcUrl(b, cal) }), "Opened Google Calendar in your browser") }, "Add to Google Calendar"),
      el("a", { class: "btn", href: "/api/calendar.ics", download: `dure-${cal.week}.ics` }, "Download the week (.ics)")));
  document.body.append(p);
  const r = e.currentTarget.getBoundingClientRect();
  p.style.left = Math.min(window.innerWidth - p.offsetWidth - 12, r.left) + "px";
  p.style.top = (r.bottom + 6 + p.offsetHeight > window.innerHeight ? r.top - p.offsetHeight - 6 : r.bottom + 6) + "px";
  setTimeout(() => document.addEventListener("click", function close(ev) { if (!p.contains(ev.target)) { p.remove(); document.removeEventListener("click", close); } }), 0);
}

// ------------------------------------------------------------------ Overview: today on one screen
function feedRow(m) {
  const who = m.name || fmtPhone(m.phone);
  return el("div", { class: "feed-row " + m.direction },
    el("div", { class: "fh" }, el("b", {}, m.direction === "in" ? who : "Dure → " + who), el("span", { class: "muted" }, hm(m.created_at))),
    m.media ? el("img", { class: "thumb", src: "/api/photos/" + m.media, alt: "photo the farmer sent", loading: "lazy" }) : null,
    el("div", { class: "fx" }, m.text.length > 150 ? m.text.slice(0, 150) + "…" : m.text),
    m.direction === "in" && m.parser ? el("div", { class: "fr" }, "read by " + m.parser) : null);
}
function gradeRows(gr, price) {
  const mx = niceMax(Math.max(1, ...["A", "B", "C"].flatMap(g => [gr[g].offered, gr[g].asked + (gr.any.asked / 3)])));
  return el("div", { class: "grows" }, ["A", "B", "C"].map(g => {
    const p = price[g];
    return el("div", { class: "grow" },
      el("div", { class: "gl" }, gdot(g), el("b", {}, "Grade " + g)),
      el("div", { class: "gbars" },
        el("div", { class: "gb off", style: `width:${gr[g].offered / mx * 100}%;background:${GC[g]}`, "data-tip": `Grade ${g} offered\n${kg(gr[g].offered)}` }),
        el("div", { class: "gb ask", style: `width:${gr[g].asked / mx * 100}%`, "data-tip": `Grade ${g} asked for by buyers\n${kg(gr[g].asked)}` })),
      el("div", { class: "gv" }, el("span", {}, kg(gr[g].offered)), el("span", { class: "muted small" }, `asked ${kg(gr[g].asked)}`)),
      el("div", { class: "gp", "data-tip": p ? `Dure's baseline for grade ${g}\n80% range ${money(p.low)} to ${money(p.high)}\nThe auction sets the price.` : "" },
        p ? [el("b", {}, money(p.price)), el("span", { class: "muted small" }, `${money(p.low)}–${money(p.high)}`)] : el("span", { class: "muted" }, "-")));
  }), gr.any.asked ? el("div", { class: "small muted" }, `Buyers also asked for ${kg(gr.any.asked)} of any grade.`) : null);
}
const PAGES_overview = async function () {
  const o = await api("/api/glance");
  const k = o.kpi;
  const wx = o.weather && o.weather.now;
  const chip = (v, l, tip) => el("div", { class: "kchip", "data-tip": tip || null }, el("b", {}, v), el("span", {}, l));
  const brief = el("section", { class: "card brief" },
    el("div", { class: "bl" },
      el("div", { class: "when" }, `${longDate(o.now)} · week ${o.week.replace("W", "")}`, ST && ST.mode === "sim" ? tag("simulation", "sim") : null),
      el("div", { class: "say" }, o.brief.length ? o.brief.join(" ") : "Nothing is happening in the market right now."),
      el("div", { class: "src small muted" }, "Briefing put together from the numbers on this page.")),
    el("div", { class: "kchips" },
      chip(kg(k.offered), "offered this week", k.offered_last_same_time ? `At this point last week: ${kg(k.offered_last_same_time)}` : null),
      chip(n0(k.farms), "farms selling"), chip(kg(k.asked), `asked by ${k.buyers} buyer${k.buyers === 1 ? "" : "s"}`),
      chip(money(k.owed), "owed to farmers", "Checked at pickup, not yet paid"), chip(money(k.escrow), "buyers' money held"),
      wx ? chip(`${Math.round(wx.temp)}° ${o.rain ? "· rain soon" : ""}`, wx.text || "weather", (o.weather.days || []).slice(0, 3).map(d => `${d.date.slice(5)}: rain ${d.rain_prob}%`).join("\n")) : null));
  const ser = o.series;
  const a0 = ser.this.length ? tOf(ser.this[0].t) : 0;
  const lastShift = ser.last.length ? a0 - tOf(ser.last[0].t) : 0;
  const offered = el("section", { class: "card" },
    el("div", { class: "ch" }, el("h3", {}, "Coffee offered this week"), el("span", { class: "muted small" }, "kg, as offers came in · dashed: last week")),
    tvChart({ series: [{ name: "this week", color: ACCENT, area: true, step: true, pts: ser.this.map(p => ({ t: tOf(p.t), v: p.kg })) },
      { name: "last week", color: MUTED, dash: true, step: true, pts: ser.last.map(p => ({ t: tOf(p.t) + lastShift, v: p.kg })) }],
      fmt: (v) => compact(Math.max(0, v)) + " kg", zero: true, w: Math.max(440, Math.round((window.innerWidth - 470) * 0.55)), h: 220, t0: a0, t1: a0 + 7 * DAY,
      marks: [{ t: tOf(o.now), label: "now", kind: "now" }], empty: "Offers will appear here as they come in." }));
  const pool = el("section", { class: "card" },
    el("div", { class: "ch" }, el("h3", {}, "Pool against demand"), el("a", { href: "#/price", class: "small" }, "How prices are worked out")),
    gradeRows(o.grades, o.price),
    el("div", { class: "legend small" }, el("span", {}, el("i", { class: "sw off" }), "offered"), el("span", {}, el("i", { class: "sw ask" }), "asked for"),
      el("span", { class: "muted" }, "Price: Dure's baseline, the auction decides")));
  const week = el("section", { class: "card wk" },
    el("div", { class: "ch" }, el("h3", {}, `This week · ${o.week}`),
      el("div", { class: "row" }, el("a", { class: "btn small", href: "/api/calendar.ics", download: `dure-${o.week}.ics` }, "Export .ics"))),
    gcal(o.calendar, { compact: true, h0: 6, h1: 21, hpx: 13 }));
  const alerts = el("section", { class: "card alerts", id: "alerts" },
    el("div", { class: "ch" }, el("h3", {}, "Alerts", o.n_tasks ? el("span", { class: "count" }, o.n_tasks) : null),
      o.n_tasks > o.tasks.length ? el("a", { href: "#", class: "small", onclick: (e) => { e.preventDefault(); openTasks(); } }, `All ${o.n_tasks}`) : null),
    o.tasks.length ? el("div", { class: "stack" }, (await api("/api/tasks")).open.slice(0, 3).map(t => taskCard(t, true))) : null,
    o.problems.length ? el("div", { class: "stack probs" }, o.problems.map(a => el("div", { class: "alert " + a.level }, el("span", { class: "muted small" }, dayhm(a.created_at) + " "), a.text)),
      el("button", { class: "ghost small", onclick: () => act(() => api("/api/alerts/seen", {}), "Marked as seen") }, "Mark as seen")) : null,
    !o.tasks.length && !o.problems.length ? el("div", { class: "empty-rail" }, "Nothing waits for you. Dure puts decisions that need a person here.") : null);
  const feed = el("section", { class: "card feed" },
    el("div", { class: "ch" }, el("h3", {}, "Live messages"), el("span", { class: "muted small" }, "newest first")),
    el("div", { class: "feed-list" }, o.feed.map(feedRow)));
  return el("div", { class: "ov" }, brief, el("div", { class: "ov-main" }, el("div", { class: "ov-l" }, el("div", { class: "ov-row" }, offered, pool), week),
    el("div", { class: "ov-r" }, alerts, feed)));
};

// ------------------------------------------------------------------ Price: the baseline, worked out in the open
const PAGES_price = async function () {
  const p = await api("/api/price");
  const e = p.estimate;
  const gcard = (g) => {
    const x = e.grades && e.grades[g];
    if (!x) return el("div", { class: "card pg" }, el("h3", {}, "Grade " + g), el("p", { class: "muted" }, "No baseline yet."));
    const tr = x.trend_pct;
    return el("div", { class: "card pg" },
      el("div", { class: "pgh" }, gdot(g), el("h3", {}, "Grade " + g)),
      el("div", { class: "big" }, money(x.price), el("span", { class: "u" }, "/kg")),
      el("div", { class: "small muted" }, `80% range ${money(x.low)} – ${money(x.high)}`),
      tr === null || tr === undefined ? null : el("div", { class: "delta " + (tr >= 0 ? "up" : "down") },
        `${tr >= 0 ? "▲" : "▼"} ${Math.abs(tr).toFixed(1)}% vs ${x.last_week} (${money(x.last)}${x.last_equiv ? ", from other grades" : ""})`),
      el("ol", { class: "steps" }, x.steps.map(s => el("li", {}, el("div", { class: "sn" }, el("b", {}, s.step), el("span", { class: "fig" }, s.value)),
        el("div", { class: "small muted" }, s.detail)))));
  };
  // history: candles + the baseline Dure had shown before each week
  const hist = p.history.weeks;
  const fit = e.fit || {};
  const formula = el("div", { class: "card formula" },
    el("h3", {}, "How the baseline is worked out"),
    el("ol", { class: "fsteps" },
      el("li", {}, el("b", {}, "Grade ladder. "), `Grades are compared on one scale (grade B equivalent) using this market's grade weights: ` +
        Object.entries(e.weights || {}).map(([g, w]) => `${g} ${(w / (e.weights.B || 1)).toFixed(2)}`).join(", ") + "."),
      el("li", {}, el("b", {}, "Market level. "), "A Kalman filter tracks the level week by week: level = last level + K × (result − last level), with K = P / (P + r). ",
        el("span", { class: "fig" }, `q = ${(fit.q * 100 || 0).toFixed(0)}% a week, r = ${(fit.r * 100 || 0).toFixed(0)}% per result`),
        fit.learned ? ` (learned from ${fit.n} weeks of results)` : ` (starting assumptions; learned from this market after 6 weeks of results, ${fit.n || 0} so far)`,
        e.level_beq ? `. Level now: ${money(e.level_beq)} grade B equivalent.` : "."),
      el("li", {}, el("b", {}, "This week's buyers. "), "Buyers' stated top prices, less the gap usually seen between their stated top and the final price " +
        `(${((e.shade || {}).shade * 100 || 0).toFixed(1)}%, ${(e.shade || {}).learned ? "learned" : "starting assumption"}), weighed against the level by their precision.`),
      el("li", {}, el("b", {}, "Supply and demand. "), `Each doubling of kg offered against kg asked for moves the baseline by ${((e.elasticity || {}).b * 100 || 0).toFixed(0)}% ` +
        `(${(e.elasticity || {}).learned ? "learned" : "starting assumption"}), at most 15%.`),
      el("li", {}, el("b", {}, "Range. "), "The 80% range is the baseline ± 1.28 standard deviations. " +
        (p.history.coverage !== null ? `So far ${Math.round(p.history.coverage * 100)}% of ${p.history.checked} results landed inside the range Dure showed before the auction (aim: 80%); mean error ${p.history.mean_error_pct}%.`
          : "Its honesty is checked against results as they come in."))),
    el("p", { class: "note" }, "The baseline guides farmers' expectations, the opening price and the reserve. It never sets the price: buyers' bids do. Reference prices you type in count as one more reading, with more noise than an auction result."));
  const histTable = table([{ h: "Week", f: r => r.week },
    ...["A", "B", "C"].map(g => ({ h: "Grade " + g, f: r => { const x = r.grades[g]; if (!x || !x.est) return el("span", { class: "muted" }, "-");
      const inside = x.actual !== null && x.actual !== undefined ? x.low <= x.actual && x.actual <= x.high : null;
      return el("span", {}, `${money(x.low)}–${money(x.high)}`, x.actual ? el("span", { class: "res " + (inside ? "in" : "out") }, ` → ${money(x.actual)}`) : null); } })),
    { h: "Mixed lot result", f: r => r.mixed ? money(r.mixed) : el("span", { class: "muted" }, "-") }], [...hist].reverse().slice(0, 10));
  const refs = el("div", { class: "card" }, el("div", { class: "ch" }, el("h3", {}, "Reference prices you entered"), el("a", { href: "#/settings/prices", class: "small" }, "Add one")),
    p.references.length ? table([{ h: "Date", f: r => r.date }, { h: "Source", f: r => r.source }, { h: "Price", f: r => money(r.price) }], p.references.slice(0, 6))
      : el("p", { class: "muted" }, "None yet. Add the price a local buyer posts, so Dure has a starting point."));
  return el("div", { class: "pricepage" },
    el("div", { class: "lead" }, el("h2", {}, `Reference price · ${e.week || ""}`),
      el("p", {}, "Dure's estimate of where the market is this week, worked out from this market's own auctions, buyers' answers and the coffee on offer. ",
        el("b", {}, "The auction sets the price; this is the baseline it should come close to."))),
    e.ready === false ? el("div", { class: "card" }, e.why) : el("div", { class: "pgrid" }, ["A", "B", "C"].map(gcard)),
    el("div", { class: "pgrid2" },
      el("div", { class: "card" }, el("div", { class: "ch" }, el("h3", {}, "Auction results"), el("span", { class: "muted small" }, "one candle per product per auction")),
        candleChart(p.candles.slice(-40))),
      formula),
    el("div", { class: "pgrid2" },
      el("div", { class: "card" }, el("div", { class: "ch" }, el("h3", {}, "Did the range hold?"), el("span", { class: "muted small" }, "range shown before each week → result")), histTable),
      refs));
};

// ------------------------------------------------------------------ Dure Mind: the evidence behind a hand-off
async function openEvidence(t) {
  const ev = await api(`/api/tasks/${t.id}/evidence`);
  const parts = [el("h2", {}, t.title), el("p", {}, t.reason)];
  if (ev.items && ev.items.length) parts.push(el("h3", {}, `Coffee this is about (${ev.items.length})`),
    table([{ h: "Farmer", f: r => r.name }, { h: "Where", f: r => r.pickup_point || "" }, { h: "Kg", f: r => kg(r.kg) },
      { h: "Grade", f: r => gdot(r.photo_grade || r.prelim_grade) }, { h: "Risk", f: r => Math.round(r.risk) }, { h: "Offered", f: r => dayhm(r.created_at) },
      { h: "Photo", f: r => r.photo_file ? el("img", { class: "thumb sm", src: "/api/photos/" + r.photo_file, alt: "photo" }) : "-" }], ev.items));
  if (ev.weather) parts.push(el("h3", {}, "Forecast it used"), table([{ h: "Day", f: d => d.date }, { h: "Rain chance", f: d => d.rain_prob + "%" },
    { h: "Rain", f: d => `${d.rain_mm} mm` }], ev.weather));
  if (ev.bids && ev.bids.length) parts.push(el("h3", {}, "Latest bids"), table([{ h: "Buyer", f: r => r.name }, { h: "Product", f: r => r.book.replace("premium-", "grade ") },
    { h: "Price", f: r => money(r.price) }, { h: "Kg", f: r => kg(r.kg) }, { h: "When", f: r => dayhm(r.created_at) }], ev.bids));
  if (ev.messages && ev.messages.length) parts.push(el("h3", {}, `Messages with ${ev.person.name}`), el("div", { class: "feed-list" }, ev.messages.map(m => feedRow({ ...m, name: ev.person.name, phone: ev.person.phone }))));
  if (ev.deal) parts.push(el("button", { class: "tonal", onclick: () => { closeDrawer(); go("deals", ev.deal); } }, "Open the deal"));
  parts.push(el("p", { class: "small muted" }, "Everything above is read from the market's records at this moment."));
  drawer(el("div", { class: "stack evidence" }, parts));
}

// ------------------------------------------------------------------ the simulation is being prepared
function simWait(onReady) {
  stopTimers();
  const bar = el("i"), line = el("div", { class: "small muted" }, ""), pctT = el("b", {}, "0%");
  const box = el("div", { class: "simwait" }, el("div", { class: "card" },
    el("h2", {}, "Preparing the simulation"),
    el("p", {}, "Dure is playing out five past weeks with 60 virtual farmers, 4 buyers and 6 drivers, so the charts, the price engine and Dure Mind have a history. Every message goes through the same Dure you will use."),
    el("div", { class: "pbar" }, bar), el("div", { class: "row" }, pctT, line),
    el("button", { class: "ghost", onclick: () => { clearInterval(iv); switchModeTo("live"); } }, "Go to the live market instead")));
  $("auth").classList.add("hidden"); $("app").classList.add("hidden");
  document.body.append(box);
  const iv = setInterval(async () => {
    try {
      const h = await (await fetch("/api/hub")).json(), s = h.sim;
      bar.style.width = (s.pct || 0) + "%"; pctT.textContent = Math.round(s.pct || 0) + "%";
      line.textContent = s.state === "error" ? `Could not prepare it: ${s.error}` :
        `Week ${s.week || 1} of ${s.weeks}` + (s.sim_now ? ` · market time ${dayhm(s.sim_now.replace("T", " "))}` : "") + (s.eta_s ? ` · about ${Math.max(1, Math.round(s.eta_s / 60))} min left` : "");
      if (s.state === "ready") { clearInterval(iv); box.remove(); onReady(); }
    } catch (e) { /* keep waiting */ }
  }, 1000);
}
async function switchModeTo(mode) {
  const r = await fetch("/api/mode", { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json", "X-CSRF": CSRF },
    body: JSON.stringify({ mode }) });
  const d = await r.json();
  if (!r.ok) { toast(d.error || d.detail || "Could not switch", true); return; }
  if (d.preparing) { simWait(() => switchModeTo(mode)); return; }
  document.querySelectorAll(".simwait").forEach(x => x.remove());
  location.hash = "#/overview"; location.reload();
}
