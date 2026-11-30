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
// Draws at the box's real width, so the text is the size written here, not scaled down by a wide viewBox.
function tvChart(o) {
  const box = el("div", { class: "tvbox" });
  let last = 0;
  const draw = () => { const w = Math.round(box.clientWidth); if (w > 80 && Math.abs(w - last) > 4) { last = w; box.replaceChildren(tvDraw({ ...o, w })); } };
  box.append(tvDraw(o));
  requestAnimationFrame(draw);
  if (window.ResizeObserver) new ResizeObserver(() => requestAnimationFrame(draw)).observe(box);
  return box;
}
function tvDraw(o) {
  const W = o.w || 720, H = o.h || 240, L = 8, R = 66, T = 26, B = 24;
  const all = o.series.flatMap(s => s.pts);
  if (all.length < 2) return el("div", { class: "empty-chart" }, o.empty || "Not enough data yet.");
  const t0 = o.t0 ?? Math.min(...all.map(p => p.t)), t1 = o.t1 ?? Math.max(...all.map(p => p.t));
  const vals = all.map(p => p.v).concat((o.band || []).flatMap(b => [b.lo, b.hi])).filter(v => v !== null && v !== undefined);
  let lo = o.zero ? 0 : Math.min(...vals), hi = Math.max(...vals);
  if (o.zero) hi = 4 * niceMax(Math.max(hi * 1.1, o.floor || 1) / 4);   // round steps (0, 100, 200 kg), never repeated labels
  else { const pad = (hi - lo) * 0.12 || Math.abs(hi) * 0.05 || 1; lo -= pad; hi += pad; }
  if (o.min !== undefined) lo = o.min; if (o.max !== undefined) hi = o.max;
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
  const off = -new Date(t0).getTimezoneOffset() * 60000;     // ticks fall on the clock the labels show, not on UTC
  const first = Math.ceil((t0 - off) / step) * step + off;
  for (let t = first; t <= t1; t += step) {
    const d = new Date(t);
    g.append(svg("line", { x1: X(t), x2: X(t), y1: T, y2: H - B, class: "grid v" }),
      svg("text", { x: X(t), y: H - 6, class: "ax", "text-anchor": X(t) < L + 22 ? "start" : "middle" },
        step >= DAY || (d.getHours() === 0 && d.getMinutes() === 0) ? dshort(d) : hhmm(d)));     // midnight shows the day, so hours never read as another day's
  }
  (o.bands || []).forEach(h => g.append(svg("line", { x1: L, x2: W - R, y1: Y(h.y), y2: Y(h.y), class: "mark", "stroke-dasharray": "4 4" }),
    svg("text", { x: L + (W - R - L) / 2, y: Y(h.y) - 4, class: "ax", "text-anchor": "middle" }, h.label)));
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
      const id = "ga" + String(s.color).replace(/\W/g, "") + si;     // a fixed id, so an unchanged chart serialises the same and is not replaced on every refresh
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
  (o.notes || []).forEach(n => {              // a labelled starting level, e.g. coffee carried over from the last cycle
    if (n.t < t0 || n.t > t1) return;
    g.append(svg("circle", { cx: X(n.t), cy: Y(n.v), r: 4, fill: n.color || INK, stroke: SURF, "stroke-width": 2 }),
      svg("text", { x: X(n.t) + 9, y: Y(n.v) - 14, class: "ax nt" }, n.label));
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
// open = Dure's opening price, high / low = the best and lowest accepted bid, close = the pool price farmers were paid; the bar under it is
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
    const name = BOOKNAME(c.book);
    g.append(svg("rect", { x: X(i) - (W - L - R) / n / 2, y: T, width: (W - L - R) / n, height: H - T - B, fill: "transparent",
      "data-tip": `${c.deal} · ${name}\nOpened ${money(c.open)} · farmers paid ${money(c.close)}\nBids ${money(c.low)} to ${money(c.high)} (${c.bids})\n` +
        `Dure's baseline ${money(c.fair)} · ${kg(c.kg)} sold` }));
  });
  return el("div", {}, g, el("div", { class: "legend" }, el("span", {}, el("i", { class: "sw up" }), "farmers paid at or above the opening price"),
    el("span", {}, el("i", { class: "sw down" }), "below it"), el("span", {}, el("i", { class: "sw fair" }), "Dure's baseline"),
    el("span", {}, el("i", { class: "sw vol" }), "kg sold")));
}

// ------------------------------------------------------------------ the week, laid out like Google Calendar
// Steps that span days (offers open Monday to Wednesday) run as bars across the top; steps inside a day sit at their
// hours. The red line is now. Click a step to add it to Google Calendar or download the week.
const KCOL = { pool: "k-pool", survey: "k-survey", plan: "k-plan", auction: "k-auction", confirm: "k-confirm", vote: "k-vote",
  truck: "k-truck", pickup: "k-pickup", pay: "k-pay", express: "k-express" };
function gcal(cal, o = {}) {
  const start = dt(cal.start).getTime(), now = dt(cal.now).getTime();
  const today = Math.floor((now - start) / DAY), N = cal.days.length;
  const multi = [], timed = [];
  for (const b of cal.blocks) {
    const s = tOf(b.start), e = tOf(b.end);
    const ds = Math.floor((s - start) / DAY), de = Math.floor((e - 1 - start) / DAY);
    (de > ds ? multi : timed).push({ ...b, s, e, ds: Math.max(0, ds), de: Math.min(N - 1, de) });
  }
  // the hours shown stretch to fit any step outside the usual day (a night-time quick sale)
  const hrs = timed.map(b => [(b.s - (start + b.ds * DAY)) / HOUR, (b.e - (start + b.ds * DAY)) / HOUR]);
  const h0 = Math.min(o.h0 ?? 6, ...hrs.map(x => Math.floor(x[0]))), h1 = Math.max(o.h1 ?? 22, ...hrs.map(x => Math.min(24, Math.ceil(x[1]))));
  const hpx = (o.hpx ?? 18) * (o.fit ? Math.min(1, ((o.h1 ?? 22) - (o.h0 ?? 6)) / (h1 - h0)) : 1);
  // all-day lane: one row per bar, packed
  const rows = [];
  for (const b of multi.sort((a, b) => a.s - b.s)) {
    let r = rows.findIndex(row => row.every(x => x.de < b.ds || x.ds > b.de));
    if (r < 0) { rows.push([]); r = rows.length - 1; }
    rows[r].push(b); b.row = r;
  }
  const head = el("div", { class: "gc-head" }, el("div", { class: "gc-gut" }),
    cal.days.map((d, i) => { const dd = dt(d.date); return el("div", { class: "gc-dh" + (i === today ? " today" : "") + (dd.getDay() % 6 === 0 ? " closed" : ""), title: dd.getDay() % 6 === 0 ? "Dure is closed at weekends" : "" },
      el("span", { class: "dw" }, DAYS[(dd.getDay() + 6) % 7] + (cal.rolling && (i === 0 || dd.getDate() === 1) ? " " + dd.toLocaleString("en-GB", { month: "short" }) : "")),
      el("span", { class: "dn" }, dd.getDate())); }));
  const lane = el("div", { class: "gc-lane", style: `grid-template-rows: repeat(${Math.max(1, rows.length)}, ${o.compact ? 19 : 22}px)` }, el("div", { class: "gc-gut small muted" }, ""),
    multi.map(b => el("button", { class: "gc-bar " + (KCOL[b.kind] || "") + (b.e <= now ? " past" : b.s <= now ? " now" : ""),
      style: `grid-column: ${b.ds + 2} / ${b.de + 3}; grid-row: ${b.row + 1}`, onclick: (e) => gcPop(e, b, cal) },
      el("b", {}, b.label), ` ${dayhm(b.start)} – ${dayhm(b.end)}`)));
  const H = (h1 - h0) * hpx;
  const gutter = el("div", { class: "gc-gut gc-times", style: `height:${H}px` },
    Array.from({ length: h1 - h0 }, (_, k) => { const every = hpx < 11 ? 3 : hpx < 15 ? 2 : 1;
      return k && (h0 + k) % every === 0 ? el("span", { style: `top:${k * hpx - 6}px` }, `${String(h0 + k).padStart(2, "0")}:00`) : null; }).filter(Boolean));
  const cols = Array.from({ length: N }, (_, i) => {
    const wk = dt(cal.days[i].date).getDay() % 6 === 0;
    const c = el("div", { class: "gc-col" + (i === today ? " today" : i < today ? " past" : "") + (wk ? " closed" : ""), style: `height:${H}px` });
    for (let k = 1; k < h1 - h0; k++) c.append(el("i", { class: "hr", style: `top:${k * hpx}px` }));
    const evs = timed.filter(b => b.ds === i).sort((a, b) => a.s - b.s);
    const lanes = [];               // side-by-side when two steps overlap, as Google Calendar does
    evs.forEach(b => { let l = lanes.findIndex(end => end <= b.s); if (l < 0) { lanes.push(0); l = lanes.length - 1; } lanes[l] = b.e; b.lane = l; });
    evs.forEach(b => {
      const day0 = start + i * DAY, top = Math.max(0, (b.s - day0) / HOUR - h0) * hpx, bot = Math.min(h1 - h0, (b.e - day0) / HOUR - h0) * hpx;
      const w = 100 / lanes.length;
      const short = bot - top < 2.2 * hpx;
      c.append(el("button", { class: "gc-ev " + (wk ? "closed" : (KCOL[b.kind] || "")) + (short ? " short" : "") + (b.e <= now ? " past" : b.s <= now ? " now" : ""),
        title: `${b.label} ${hm(b.start)}–${hm(b.end)}`,
        style: `top:${top}px;height:${Math.max(hpx, bot - top - 2)}px;left:${b.lane * w}%;width:calc(${w}% - 3px)`, onclick: (e) => gcPop(e, b, cal) },
        el("b", {}, b.label), el("span", {}, `${hm(b.start)}–${hm(b.end)}`)));
    });
    if (i === today) { const y = ((now - (start + i * DAY)) / HOUR - h0) * hpx; if (y > 0 && y < H) c.append(el("div", { class: "gc-now", style: `top:${y}px` })); }
    return c;
  });
  const body = el("div", { class: "gc-body" + (o.compact ? " compact" : "") }, gutter, cols);
  if (N === 7) return el("div", { class: "gcal" }, head, lane, body);
  // longer strips scroll sideways, seven days at a time in view; the hours stay pinned on the left
  const inner = el("div", { class: "gc-inner", style: `--n:${N}` }, head, lane, body);
  const wrap = el("div", { class: "gcal roll" }, inner);
  return wrap;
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
// the newest message the operator has seen at the top of Live messages; newer ones while scrolled down show a red dot
const FEED = { seen: 0 };
function feedDot() {
  document.querySelectorAll(".card.feed").forEach(card => {
    const list = card.querySelector(".feed-list"), dot = card.querySelector(".newdot");
    if (!list || !dot || !card.offsetParent) return;
    const top = +list.dataset.top || 0;
    if (list.scrollTop < 4) { FEED.seen = Math.max(FEED.seen, top); dot.hidden = true; }
    else dot.hidden = !(top > FEED.seen);
  });
}
function floatIcon() {
  const g = svg("svg", { viewBox: "0 0 20 20", width: 16, height: 16, "aria-hidden": "true", fill: "none", stroke: "currentColor", "stroke-width": 1.7, "stroke-linecap": "round", "stroke-linejoin": "round" });
  ["M8 4.5H4.5v11h11V12", "M11.5 3.5h5v5", "M16.5 3.5l-7 7"].forEach(d => g.append(svg("path", { d })));
  return g;
}
function feedRow(m) {
  const who = m.name || fmtPhone(m.phone);
  return el("div", { "data-id": m.id, class: "feed-row " + m.direction + (m.pid ? " click" : ""), role: m.pid ? "button" : null, tabindex: m.pid ? "0" : null,
      title: m.pid ? "Open the conversation" : null, onclick: m.pid ? () => openPerson(m.pid) : null,
      onkeydown: m.pid ? (e) => { if (e.key === "Enter") openPerson(m.pid); } : null },
    el("div", { class: "fh" }, el("b", {}, m.direction === "in" ? who : "Dure → " + who), el("span", { class: "muted" }, hm(m.created_at))),
    m.media ? el("img", { class: "thumb", src: "/api/photos/" + m.media, alt: "photo the farmer sent", loading: "lazy" }) : null,
    el("div", { class: "fxt" }, m.text.length > 150 ? m.text.slice(0, 150) + "…" : m.text),
    m.direction === "in" && m.parser ? el("div", { class: "fr" }, "read by " + m.parser) : null);
}
function gradeRows(gr, price) {
  // one square is one sack; offered coffee is solid, what buyers asked for is the same square hatched,
  // and a dashed square is coffee nobody asked for. Every grade shares one scale, so the rows compare.
  const any = (gr.any && gr.any.asked) || 0;
  const top = Math.max(1, any, ...["A", "B", "C"].flatMap(g => [gr[g].offered, gr[g].asked]));
  const unit = sackUnit(top);
  const run = (c, kind, kgv) => sackRun(c, kind, kgv, unit);
  const line = sackLine;
  const rows = ["A", "B", "C"].map(g => {
    const p = price[g], o = gr[g].offered, k = gr[g].asked, c = GC[g];
    return el("div", { class: "pgrade" },
      el("div", { class: "pgh" }, gdot(g), el("b", {}, "Grade " + g), el("span", { class: "muted small ofk" }, `${kg(o)} offered · ${kg(k)} asked`),
        el("div", { class: "gp", "data-tip": p ? `Dure's baseline for grade ${g}\n80% range ${money(p.low)} to ${money(p.high)}\nThe auction sets the price.` : "" },
          p ? [el("b", {}, money(p.price)), el("span", { class: "muted small" }, "/kg")] : el("span", { class: "muted" }, "-"))),
      line("off", `Grade ${g} offered\n${kg(o)}`, run(c, "off", o)),
      line("ask", `Grade ${g} asked for by buyers\n${kg(k)}`, run(c, "ask", k)));
  });
  if (any) rows.push(el("div", { class: "pgrade anyg" },
    el("div", { class: "pgh" }, gdot("any"), el("b", {}, "Any grade"), el("span", { class: "muted small" }, `${kg(any)} asked · filled from what is left over`)),
    line("ask", `Asked for by buyers who take any grade\n${kg(any)}\nFilled from whichever grade is left over`, run(GC.any, "ask", any))));
  rows.push(el("div", { class: "muted small sqkey" }, `One square = ${unit} kg`));
  return el("div", { class: "grows" }, rows);
}

// ------------------------------------------------------------------ Overview widgets: one small picture per number
function wxIcon(kind, size = 40, night = false, onSky = false) {
  const S = size, g = svg("svg", { viewBox: "0 0 48 48", width: S, height: S, class: "wxi", "aria-hidden": "true" });
  const sun = (cx, cy, r) => [svg("circle", { cx, cy, r, fill: "#f2b632" }),
    ...Array.from({ length: 8 }, (_, i) => { const a = i * Math.PI / 4, x1 = cx + Math.cos(a) * (r + 3), y1 = cy + Math.sin(a) * (r + 3);
      return svg("line", { x1, y1, x2: cx + Math.cos(a) * (r + 7), y2: cy + Math.sin(a) * (r + 7), stroke: "#f2b632", "stroke-width": 2.4, "stroke-linecap": "round" }); })];
  const moon = (cx, cy) => [svg("path", { d: `M${cx + 6} ${cy - 11}a11 11 0 1 0 6 18a9 9 0 0 1-6-18z`, fill: "#f4e7b8" })];
  const cloud = (dx, dy, c) => svg("path", { d: `M${12 + dx} ${36 + dy}h22a8 8 0 0 0 0-16a11 11 0 0 0-21-2a7 7 0 0 0-1 18z`, fill: c });
  if (kind === "sun") g.append(...(night ? moon(22, 22) : sun(24, 24, 9)));
  else if (kind === "cloud") g.append(...(night ? moon(18, 16) : sun(17, 16, 7)), cloud(2, 0, onSky ? "#ffffff" : DARK ? "#9fb0cc" : "#c3cddc"));
  else {
    g.append(cloud(0, -6, onSky ? "#e9eef6" : DARK ? "#8292ad" : "#a3b0c4"));
    for (const x of [16, 24, 32]) g.append(svg("line", { x1: x, y1: 36, x2: x - 3, y2: 44, stroke: onSky ? "#bfe0ff" : "#4f86d6", "stroke-width": 2.4, "stroke-linecap": "round" }));
    if (kind === "storm") g.append(svg("path", { d: "M25 30l-5 8h5l-3 7 8-10h-5l3-5z", fill: "#f2b632" }));
  }
  return g;
}
const tshort = (v) => v >= 1000 ? (v / 1000).toFixed(v >= 10000 ? 0 : 1) + " t" : Math.round(v) + " kg";
function miniDonut(parts, center, label, ring) {
  // parts: [{c, v, tip}]; ring: optional 0..1 outer track (e.g. offered against asked)
  const S = 64, c = S / 2, R = 27, r = 20, ro = 30.5;
  const tot = parts.reduce((a, p) => a + p.v, 0);
  const g = svg("svg", { viewBox: `0 0 ${S} ${S}`, width: S, height: S, class: "mdonut", role: "img", "aria-label": label });
  g.append(svg("circle", { cx: c, cy: c, r: (R + r) / 2, fill: "none", stroke: GRID, "stroke-width": R - r }));
  const P = (a, rad) => [c + rad * Math.cos(a), c + rad * Math.sin(a)];
  let a0 = -Math.PI / 2;
  const live = parts.filter(p => p.v > 0);
  for (const p of live) {
    const sw = p.v / tot * Math.PI * 2, gp = live.length > 1 ? 0.06 : 0, a = a0 + gp / 2, b = a0 + sw - gp / 2, L = b - a > Math.PI ? 1 : 0;
    const [x1, y1] = P(a, R), [x2, y2] = P(b, R), [x3, y3] = P(b, r), [x4, y4] = P(a, r);
    const d = live.length === 1 ? `M${c} ${c - R}A${R} ${R} 0 1 1 ${c - 0.01} ${c - R}Z M${c} ${c - r}A${r} ${r} 0 1 0 ${c + 0.01} ${c - r}Z`
      : `M${x1} ${y1}A${R} ${R} 0 ${L} 1 ${x2} ${y2}L${x3} ${y3}A${r} ${r} 0 ${L} 0 ${x4} ${y4}Z`;
    g.append(svg("path", { d, fill: p.c, "fill-rule": "evenodd", "data-tip": p.tip }));
    a0 += sw;
  }
  if (ring !== undefined && ring !== null) {
    const f = Math.min(1, ring), e = -Math.PI / 2 + f * Math.PI * 2 - 0.0001, [sx, sy] = P(-Math.PI / 2, ro), [ex, ey] = P(e, ro);
    g.append(svg("circle", { cx: c, cy: c, r: ro, fill: "none", stroke: GRID, "stroke-width": 2 }),
      f > 0.005 ? svg("path", { d: `M${sx} ${sy}A${ro} ${ro} 0 ${f > 0.5 ? 1 : 0} 1 ${ex} ${ey}`, fill: "none", stroke: f >= 1 ? "#3a8a4c" : ACCENT, "stroke-width": 2, "stroke-linecap": "round" }) : null);
  }
  g.append(svg("text", { x: c, y: c + 4, "text-anchor": "middle", "font-size": 12.5, "font-weight": 650, fill: INK }, center));
  return g;
}
function tileRing(parts, total) {
  // a "square donut": the share of each part runs around the tile's own rounded edge, clockwise from the top
  const S = 132, sw = 7, x = sw / 2 + 0.5, w = S - sw - 1, rx = 26 - x;
  const g = svg("svg", { viewBox: `0 0 ${S} ${S}`, class: "tring", "aria-hidden": "true" });
  g.append(svg("rect", { x, y: x, width: w, height: w, rx, fill: "none", stroke: GRID, "stroke-width": sw, pathLength: 100 }));
  const tot = total || parts.reduce((a, p) => a + p.v, 0) || 1;
  let at = 0;
  for (const p of parts.filter(p => p.v > 0)) {
    const len = Math.max(0, p.v / tot * 100 - (parts.length > 1 ? 0.8 : 0));
    g.append(svg("rect", { x, y: x, width: w, height: w, rx, fill: "none", stroke: p.c, "stroke-width": sw, pathLength: 100,
      "stroke-dasharray": `${len} ${100 - len}`, "stroke-dashoffset": -at, "stroke-linecap": "butt" }, svg("title", {}, p.tip || "")));
    at += p.v / tot * 100;
  }
  return g;
}
function widgets(o) {
  // phone home-screen widgets: a rounded square each, the picture fills the square
  const k = o.kpi, wx = o.weather && o.weather.now, gr = o.grades;
  const T = (cls, tip, ...kids) => el("div", { class: "wdg " + cls, "data-tip": tip || null }, ...kids);
  const last = o.stage && o.stage.stage === "idle";
  const head = (t) => el("span", { class: "wl" }, last && /Offered|Buyers ask|Farms/.test(t) ? `${t} · ${o.week}` : t);
  const offParts = ["A", "B", "C"].map(g => ({ c: GC[g], v: (gr[g] || {}).offered || 0, tip: `Grade ${g}: ${kg((gr[g] || {}).offered || 0)}` }));
  const askParts = ["A", "B", "C", "any"].map(g => ({ c: GC[g], v: (gr[g] || {}).asked || 0, tip: `${g === "any" ? "Any grade" : "Grade " + g}: ${kg((gr[g] || {}).asked || 0)}` }));
  const cover = k.asked ? Math.round(k.offered / k.asked * 100) : null;
  const gradeKey = (parts) => el("div", { class: "gkey" }, parts.filter(p => p.v > 0).map(p => el("span", {}, el("i", { style: `background:${p.c}` }), p.tip.split(":")[0].replace("Grade ", "").replace("Any grade", "any"))));
  const w1 = T("w-off ring", `Coffee offered this week: ${kg(k.offered)}\nThe edge shows each grade's share.` + (cover !== null ? `\n${cover}% of the ${kg(k.asked)} buyers asked for.` : ""),
    tileRing(offParts), head("Offered"), el("b", { class: "big" }, tshort(k.offered)),
    el("span", { class: "ws" }, cover !== null ? `${cover}% of demand` : "no demand yet"), gradeKey(offParts));
  const w2 = T("w-ask ring", `Buyers asked for ${kg(k.asked)} this week (${k.buyers} of ${k.buyers_total || k.buyers} answered)\n` + (k.by_buyer || []).map(b => `${b.name}: ${kg(b.kg)}`).join("\n"),
    tileRing(askParts), head("Buyers ask"), el("b", { class: "big" }, tshort(k.asked)),
    el("span", { class: "ws" }, `${k.buyers} of ${k.buyers_total || k.buyers} buyers`), gradeKey(askParts));
  // farms: one dot per registered farmer, filled when they sell this week
  const tot = Math.max(k.farmers_total || 0, k.farms), dots = Math.min(tot, 80), on = Math.round(k.farms / Math.max(1, tot) * dots);
  const cols = dots > 60 ? 10 : 10;
  const w3 = T("w-farms", `${k.farms} of ${tot} registered farmers have coffee on offer this week` + (k.new_farms ? `\n${k.new_farms} selling for the first time` : ""),
    el("div", { class: "wrowt" }, head(last ? "Farms" : "Farms selling"), el("b", {}, `${k.farms}`, el("small", {}, `/${tot}`))),
    el("div", { class: "dots", style: `grid-template-columns:repeat(${cols}, 1fr)` }, Array.from({ length: dots }, (_, i) => el("i", { class: i < on ? "on" : "" }))));
  // owed: the tile fills with what has been paid this week
  const paid = k.paid_week + k.owed ? k.paid_week / (k.paid_week + k.owed) : 1;
  const w4 = T("w-owed level", `Checked at pickup and not yet paid: ${money(k.owed)}` + (k.owed_farmers ? ` to ${k.owed_farmers} farmer(s)` : "") + `\nPaid this week: ${money(k.paid_week)}`,
    el("div", { class: "fill", style: `height:${Math.round(paid * 100)}%` }),
    head("Owed to farmers"), el("b", { class: "big" }, money(k.owed)), el("span", { class: "ws" }, k.owed ? `${k.owed_farmers} farmer${k.owed_farmers === 1 ? "" : "s"} waiting` : k.paid_week ? "everyone paid" : "nothing owed"),
    el("span", { class: "ws foot" }, `${money(k.paid_week)} paid`));
  // money held: a bar of buyers' money against what is owed
  const cov = k.owed > 0 ? k.escrow / k.owed : null;
  const w5 = T("w-esc", `Buyers' money Dure holds until farmers are paid: ${money(k.escrow)}\n` + (cov === null ? "Nothing is owed right now." : `Covers ${Math.round(cov * 100)}% of what is owed.`),
    head("Money held"), el("b", { class: "big" }, money(k.escrow)),
    el("div", { class: "vault" }, el("div", { class: "vb" }, el("u", { style: `width:${cov === null ? (k.escrow > 0 ? 100 : 0) : Math.min(100, cov * 100)}%` }), cov !== null && cov < 1 ? el("i", {}) : null)),
    el("span", { class: "ws" }, cov === null ? (k.escrow > 0.5 ? "refunds and fees to settle" : "nothing held") : cov >= 1 ? `covers owed ${cov >= 10 ? "10×+" : cov.toFixed(1) + "×"}` : `covers ${Math.round(cov * 100)}% of owed`));
  let w6 = null;
  if (wx) {
    const sky = wx.kind === "sun" ? (wx.night ? "night" : "clear") : wx.kind === "cloud" ? (wx.night ? "night" : "cloudy") : "rainy";
    const nx = ((o.weather.days) || [])[1];
    w6 = el("div", { class: "wdg w-wx sky-" + sky, "data-tip": `Ermera now: ${Math.round(wx.temp)}°, ${wx.text || ""}` + ((o.weather.days || []).slice(1, 4).map(d => `\n${d.date.slice(5)}: ${d.tmin}°–${d.tmax}°, rain ${d.rain_prob}%`).join(""))
        + (o.rain ? "\nHeavy rain likely within 48 h." : "") + `\n${o.weather.source || ""}` },
      el("div", { class: "wxtop" }, el("span", { class: "wl" }, "Ermera"), wxIcon(wx.kind, 38, wx.night, true)),
      el("b", { class: "temp" }, `${Math.round(wx.temp)}°`),
      el("span", { class: "ws" }, o.rain ? "Rain coming" : (wx.text || "")),
      nx ? el("span", { class: "ws foot" }, `Tmrw ${nx.tmax}°, rain ${nx.rain_prob}%`) : null);
  }
  return el("div", { class: "widgets" }, w1, w2, w3, w4, w5, w6);
}

// ------------------------------------------------------------------ Overview by step: what matters now
function cycleSteps(sv) {
  if (!sv) return null;
  const i = sv.steps.findIndex(x => x.key === sv.stage);
  return el("ol", { class: "stepper", "aria-label": "Where this cycle is" }, sv.stage === "idle" ? el("li", { class: "now" }, "Between cycles") :
    sv.steps.map((x, k) => el("li", { class: k < i ? "done" : k === i ? "now" : "" }, x.name)));
}
const until = (s) => { const ms = tOf(s) - tOf(ST.now); if (ms <= 0) return "now"; const h = Math.floor(ms / HOUR), mi = Math.round((ms % HOUR) / 60000); return h >= 48 ? `${Math.round(h / 24)} days` : h >= 3 ? `${Math.round(ms / HOUR)} h` : h ? `${h} h ${mi} min` : `${mi} min`; };
function card(title, aside, ...kids) { return el("section", { class: "card" }, el("div", { class: "ch" }, el("h3", {}, title), aside || null), ...kids); }
function bigDonut(parts, center, sub) {
  const S = 150, c = S / 2, R = 66, r = 48, tot = parts.reduce((a, p) => a + p.v, 0) || 1;
  const g = svg("svg", { viewBox: `0 0 ${S} ${S}`, width: S, height: S, class: "bdonut" });
  g.append(svg("circle", { cx: c, cy: c, r: (R + r) / 2, fill: "none", stroke: GRID, "stroke-width": R - r }));
  const P = (a, rad) => [c + rad * Math.cos(a), c + rad * Math.sin(a)];
  let a0 = -Math.PI / 2; const live = parts.filter(p => p.v > 0);
  for (const p of live) {
    const sw = p.v / tot * Math.PI * 2, gp = live.length > 1 ? 0.04 : 0, a = a0 + gp / 2, b = a0 + sw - gp / 2, L = b - a > Math.PI ? 1 : 0;
    const [x1, y1] = P(a, R), [x2, y2] = P(b, R), [x3, y3] = P(b, r), [x4, y4] = P(a, r);
    g.append(svg("path", { d: live.length === 1 ? `M${c} ${c - R}A${R} ${R} 0 1 1 ${c - 0.01} ${c - R}Z M${c} ${c - r}A${r} ${r} 0 1 0 ${c + 0.01} ${c - r}Z` : `M${x1} ${y1}A${R} ${R} 0 ${L} 1 ${x2} ${y2}L${x3} ${y3}A${r} ${r} 0 ${L} 0 ${x4} ${y4}Z`, fill: p.c, "fill-rule": "evenodd", "data-tip": p.tip }));
    a0 += sw;
  }
  g.append(svg("text", { x: c, y: c + 3, "text-anchor": "middle", "font-size": 22, "font-weight": 650, fill: INK }, center),
    svg("text", { x: c, y: c + 21, "text-anchor": "middle", "font-size": 11, fill: MUTED }, sub));
  return g;
}
function legendRows(items) { return el("div", { class: "lrows" }, items.map(([c, l, v]) => el("div", {}, el("i", { class: "dot", style: `background:${c}` }), el("span", {}, l), el("b", {}, v)))); }
const BOOK_C = { "grade-A": "#3a8a4c", "grade-B": "#d0951c", "grade-C": "#9c4a28", "contract-A": "#3a8a4c", "contract-B": "#d0951c", "contract-C": "#9c4a28", blended: "#5b6b8c" };
// A pool's sealed bids as a staircase: each bar is one buyer, its width the kg it asked for and its height the price per kg
// (the price axis is zoomed on the bids so a few cents are visible, and its start is printed). Solid = would sell now, pale = outbid.
// The only line is the minimum price. Drawn at its real width.
function niceStep(v) { const mag = Math.pow(10, Math.floor(Math.log10(v))); return [1, 2, 2.5, 5, 10].map(m => m * mag).find(x => x >= v) || mag; }
function bidLadder(b) {
  const box = el("div", { class: "ladder" });
  const draw = (W) => {
    const H = 200, L = 44, R = 78, T = 28, B = 28, PW = W - L - R, PH = H - T - B;
    const bids = b.ladder.filter(x => x.kg > 0);
    const tot = Math.max(b.kg, bids.reduce((s_, x) => s_ + x.kg, 0), 1);
    // the price axis is zoomed on the bids (it starts under the lowest of them) so a few cents are visible; its start is printed
    const ps = bids.map(x => x.price).concat(b.reserve ? [b.reserve] : []), pmin = Math.min(...ps, 1e9), pmax = Math.max(...ps, 0.01);
    const span = Math.max(pmax - pmin, pmax * 0.08), step = niceStep(span * 1.9 / 3);
    const lo = Math.max(0, Math.floor((pmin - span * 0.9) / step) * step), top = Math.ceil((pmax + span * 0.25) / step) * step;
    const X = (k) => L + k / tot * PW, Y = (v) => T + (1 - (v - lo) / (top - lo)) * PH, col = BOOK_C[b.book], hid = "hat-" + b.book;
    const g = svg("svg", { viewBox: `0 0 ${W} ${H}`, class: "tv", role: "img", "aria-label": `${b.name}: sealed bids against ${n0(b.kg)} kg` });
    g.append(svg("defs", {}, svg("pattern", { id: hid, width: 7, height: 7, patternUnits: "userSpaceOnUse", patternTransform: "rotate(45)" },
      svg("rect", { width: 7, height: 7, fill: col, opacity: 0.32 }), svg("rect", { width: 3, height: 7, fill: col }))));
    for (let v = lo; v <= top + 1e-9; v += step) g.append(svg("line", { x1: L, x2: W - R, y1: Y(v), y2: Y(v), class: v === lo ? "base" : "grid" }), svg("text", { x: L - 8, y: Y(v) + 4, class: "ax", "text-anchor": "end" }, money(v)));
    // a bar with rounded top corners
    const bar = (x, w, y, r = 4) => { r = Math.min(r, w / 2, H - B - y); return `M${x} ${H - B}V${y + r}Q${x} ${y} ${x + r} ${y}H${x + w - r}Q${x + w} ${y} ${x + w} ${y + r}V${H - B}Z`; };
    let x0 = 0;
    bids.forEach((x, i) => {
      const xa = X(x0) + 1, w_ = Math.max(2, X(x0 + x.kg) - X(x0) - 2), y = Y(x.price), won = x.got > 0, wx = Math.max(2, Math.min(w_, X(x0 + x.got) - X(x0) - 2));
      g.append(svg("g", { class: "bid", "data-tip": `${x.buyer}${x.last_call ? " (last call)" : ""}\n${n0(x.kg)} kg at ${money(x.price)}\n${won ? n0(x.got) + " kg would be theirs" : "outbid for now"}`,
        onclick: () => openPerson(x.buyer_id) },
        svg("path", { d: bar(xa, w_, y), fill: col, opacity: won ? 0.2 : 0.14 }),
        won ? svg("path", { d: bar(xa, wx, y), fill: i % 3 === 2 ? `url(#${hid})` : col, opacity: i % 3 === 1 ? 0.68 : 1 }) : null,
        (i === 0 || i === bids.length - 1) && w_ > 24 ? svg("text", { x: xa + w_ / 2, y: y - 6, class: "ax lbl", "text-anchor": "middle" }, money(x.price)) : null));
      x0 += x.kg;
    });
    // what is on offer: the end of the pool
    g.append(svg("line", { x1: X(b.kg), x2: X(b.kg), y1: T - 4, y2: H - B, class: "edge" }),
      svg("text", { x: X(b.kg), y: T - 10, class: "ax", "text-anchor": b.kg / tot > 0.7 ? "end" : "middle" }, `${kg(b.kg)} on offer`));
    if (b.reserve) g.append(svg("line", { x1: L, x2: W - R, y1: Y(b.reserve), y2: Y(b.reserve), class: "floor" }),
      svg("text", { x: W - R + 8, y: Y(b.reserve) + 4, class: "ax mk" }, `min ${money(b.reserve)}`));
    [0, 0.5, 1].forEach(f => g.append(svg("text", { x: X(tot * f), y: H - 8, class: "ax", "text-anchor": f === 0 ? "start" : f === 1 ? "end" : "middle" }, f === 0 ? "0 kg" : kg(tot * f))));
    return g;
  };
  const head = el("div", { class: "lh" }, el("i", { class: "dot", style: `background:${BOOK_C[b.book]}` }), el("b", {}, cap(b.name)),
    el("span", { class: "muted small" }, b.prov_price ? `pool price ${money(b.prov_price)} · ${kg(b.prov_kg)} would sell` : "no bids yet"));
  const holder = el("div", {});
  box.append(head, holder);
  let last = 0;
  const redraw = () => { const w = Math.round(holder.clientWidth); if (w > 80 && Math.abs(w - last) > 4) { last = w; holder.replaceChildren(draw(w)); } };
  holder.append(draw(560));
  requestAnimationFrame(redraw);
  if (window.ResizeObserver) new ResizeObserver(() => requestAnimationFrame(redraw)).observe(box);
  return box;
}
function stageCards(o, offered, pool) {
  const sv = o.stage || {}, au = sv.auction, W = Math.max(440, Math.round((window.innerWidth - 470) * 0.55));
  if (sv.stage === "offers" || !sv.stage) return [offered, pool];
  if (sv.stage === "review" && au) {
    return [card("Dure's auction plan", el("span", { class: "muted small" }, au.opens_at ? `bidding opens in ${until(au.opens_at)}` : ""),
      table([{ h: "Product", f: b => el("span", {}, el("i", { class: "dot", style: `background:${BOOK_C[b.book]}` }), " ", cap(b.name)) }, { h: "Kg", num: 1, f: b => n0(b.kg) },
        { h: "Starts at", num: 1, f: b => b.open ? money(b.open) : "-" }, { h: "Dure's baseline", num: 1, f: b => b.baseline ? money(b.baseline) : "-" }], au.books, { empty: "No products yet." }),
      el("div", { class: "row" }, au.approval ? el("a", { class: "btn primary", href: "#/deals" }, "Review the plan") : tag("approved", "good"),
        el("span", { class: "muted small" }, "If nobody changes it, bidding opens with Dure's plan."))), pool];
  }
  if (sv.stage === "auction" && au) {
    const lastCall = au.status === "round2";
    const close = lastCall ? au.round2_close : au.round1_close;
    const open = au.books.filter(b => !b.contract), fixed = au.books.filter(b => b.contract);
    const head = lastCall ? `sealed bids are in · last call ends in ${until(close)}` : `sealed bids close in ${until(close)} · only you see them`;
    return [card("Sealed bids", el("span", { class: "muted small" }, head),
      open.length ? el("div", { class: "ladders" }, open.map(b => bidLadder(b))) : el("div", { class: "empty-chart" }, "No products open for bids."),
      el("p", { class: "muted small" }, "Each bar is one buyer's bid: its height is the price per kg, its width the kg they want. Solid, lighter and striped shades just tell neighbouring bars apart; a pale bar was outbid. Only the highest and lowest bids are labelled; hover a bar for the rest. The price axis starts under the lowest bid, not at zero. " +
        "The dashed line is the minimum price: Dure will not sell below it unless you approve. Coffee goes to the highest prices first, no buyer gets more than half of a pool in the first pass, " +
        "each pays its own bid, and the farmers of a pool all get its average.")),
      card("Bid board", null, el("div", { class: "board" }, open.map(b => {
        const share = b.kg ? Math.round(b.prov_kg / b.kg * 100) : 0, d = b.prov_price && b.baseline ? (b.prov_price / b.baseline - 1) * 100 : null;
        return el("div", { class: "bk" }, el("div", { class: "bkh" }, el("i", { class: "dot", style: `background:${BOOK_C[b.book]}` }), cap(b.name)),
          el("span", { class: "muted small" }, `${kg(b.prov_kg)} of ${kg(b.kg)} would sell (${share}%)`),
          el("b", {}, b.prov_price ? money(b.prov_price) : "no bid"),
          el("span", { class: "small " + (d === null ? "muted" : d >= 0 ? "up" : "down") }, d === null ? `opens ${money(b.open)}` : `pool price now, ${d >= 0 ? "+" : ""}${d.toFixed(1)}% vs baseline`),
          b.last_call ? el("span", { class: "small" }, `last call: ${kg(b.last_call.kg)} left, bidders top up at their own bids`) : null,
          el("span", { class: "muted small" }, `${b.bidders} buyer${b.bidders === 1 ? "" : "s"}`));
      }), fixed.map(b => el("div", { class: "bk so" }, el("div", { class: "bkh" }, el("i", { class: "dot", style: `background:${BOOK_C[b.book]}` }), cap(b.name)),
        el("span", { class: "muted small" }, `${kg(b.kg)} set aside, no bidding`), el("b", {}, b.prov_price ? money(b.prov_price) : "fair + premium"),
        el("span", { class: "muted small" }, "fixed orders from good records")))))];
  }
  if (sv.stage === "decide" && au && au.status === "confirm" && (sv.confirms || []).length) {
    const cf = sv.confirms, okn = cf.filter(c => c.confirmed).length;
    return [card("Buyers confirming", au.confirm_close ? el("span", { class: "muted small" }, `closes in ${until(au.confirm_close)}`) : null,
      el("div", { class: "split" }, bigDonut([{ c: "#3a8a4c", v: okn }, { c: GRID, v: cf.length - okn }], `${okn}/${cf.length}`, "confirmed"),
        el("div", { class: "lrows" }, cf.map(c => el("div", {}, el("i", { class: "dot", style: `background:${c.confirmed ? "#3a8a4c" : GRID}` }),
          el("span", {}, `${c.buyer}: ${kg(c.kg)} ${c.name}`), el("b", {}, money(c.price))))))),
      card("Auction result", null, table([{ h: "Product", f: b => cap(b.name) }, { h: "Kg", num: 1, f: b => n0(b.sold_kg ?? b.kg) },
        { h: "Price", num: 1, f: b => b.price ? money(b.price) : "-" },
        { h: "vs baseline", num: 1, f: b => b.price && b.baseline ? el("span", { class: b.price >= b.baseline ? "up" : "down" }, `${b.price >= b.baseline ? "+" : ""}${((b.price / b.baseline - 1) * 100).toFixed(1)}%`) : "" }], au.books))];
  }
  if (sv.stage === "decide") {
    const v = (sv.votes || {}).counts || {}, yes = v.yes || { n: 0, kg: 0 }, no = v.no || { n: 0, kg: 0 }, wait = v.waiting || { n: 0, kg: 0 };
    const tot = yes.n + no.n + wait.n;
    const held = au && au.books.some(b => b.held);
    if (held && !tot) return [card("Your decision first", null, el("div", { class: "stack" },
      el("p", {}, "Some prices came in below the lowest price farmers should get. Accept them or keep the coffee for the next auction; farmers are asked once you decide."),
      el("a", { class: "btn primary", href: "#", onclick: (e) => { e.preventDefault(); openTasks(); } }, "Decide now"))),
      card("Auction result", null, table([{ h: "Product", f: b => cap(b.name) }, { h: "Kg", num: 1, f: b => n0(b.sold_kg ?? b.kg) },
        { h: "Price", num: 1, f: b => b.price ? money(b.price) : "-" }, { h: "", f: b => b.held ? tag("below minimum price", "warn") : "" },
        { h: "vs baseline", num: 1, f: b => b.price && b.baseline ? el("span", { class: b.price >= b.baseline ? "up" : "down" }, `${b.price >= b.baseline ? "+" : ""}${((b.price / b.baseline - 1) * 100).toFixed(1)}%`) : "" }], au.books))];
    return [card("Farmers deciding", sv.votes && sv.votes.vote_close ? el("span", { class: "muted small" }, `answers close in ${until(sv.votes.vote_close)}`) : null,
      el("div", { class: "split" }, bigDonut([{ c: "#3a8a4c", v: yes.n, tip: "Sold" }, { c: "#a8452a", v: no.n, tip: "Keeping it" }, { c: GRID, v: wait.n, tip: "No answer yet" }], `${yes.n}/${tot}`, "said yes"),
        legendRows([["#3a8a4c", "Yes, sell", `${yes.n} · ${kg(yes.kg)}`], ["#a8452a", "No, keep it", `${no.n} · ${kg(no.kg)}`], [GRID, "No answer yet", `${wait.n} · ${kg(wait.kg)}`]]))),
      card("Auction result", null, au ? table([{ h: "Product", f: b => cap(b.name) }, { h: "Kg", num: 1, f: b => n0(b.sold_kg ?? b.kg) },
        { h: "Price", num: 1, f: b => b.price ? money(b.price) : b.held ? tag("waiting for you", "warn") : b.rejected ? tag("not sold", "bad") : "-" },
        { h: "vs baseline", num: 1, f: b => b.price && b.baseline ? el("span", { class: b.price >= b.baseline ? "up" : "down" }, `${b.price >= b.baseline ? "+" : ""}${((b.price / b.baseline - 1) * 100).toFixed(1)}%`) : "" }], au.books) : el("p", { class: "muted" }, "No auction."))];
  }
  if (sv.stage === "pickup" || sv.stage === "pay") {
    const pp = sv.pipeline || {}, pmax = Math.max(1, pp.sold || 0);
    const pipe = card("Coffee on its way", null, el("div", { class: "pipe" }, [["Sold", pp.sold, "#5b6b8c"], ["Picked up", pp.picked, "#d0951c"], ["Checked", pp.checked, "#3a8a4c"], ["Farmer paid", pp.paid, "#1d3461"]]
      .map(([l, v, c]) => el("div", { class: "pr" }, el("span", {}, l), el("i", {}, el("u", { style: `width:${(v || 0) / pmax * 100}%;background:${c}` })), el("b", {}, kg(v || 0))))));
    if (sv.stage === "pickup") return [card("Trucks", null, (sv.jobs || []).length ? el("div", { class: "jobs" }, sv.jobs.map(j => el("div", { class: "job" },
      el("div", { class: "jh" }, el("b", {}, j.code), el("span", { class: "muted small" }, j.driver || "no driver yet"), tag(words(j.status), j.status === "delivered" ? "good" : j.status === "failed" ? "bad" : "info")),
      el("div", { class: "meter wide" }, el("u", { style: `width:${j.lots ? j.picked / j.lots * 100 : 0}%` })),
      el("span", { class: "muted small" }, `${j.picked} of ${j.lots} farmers picked up · ${kg(j.kg_picked)} of ${kg(j.kg)} · ${j.stops} stop${j.stops === 1 ? "" : "s"}`)))) :
      el("p", { class: "muted" }, "No truck jobs yet.")), pipe];
    const P = sv.payments || {}, g = (k) => P[k] || { n: 0, amount: 0 };
    return [card("Paying farmers", null, el("div", { class: "split" }, bigDonut([{ c: "#3a8a4c", v: g("paid").amount }, { c: "#d0951c", v: g("cash_reported").amount }, { c: GRID, v: g("pending").amount }],
      money(g("paid").amount), "paid"), legendRows([["#3a8a4c", "Paid", `${g("paid").n} · ${money(g("paid").amount)}`], ["#d0951c", "Cash given, farmer to confirm", `${g("cash_reported").n} · ${money(g("cash_reported").amount)}`],
      [GRID, "Still to pay", `${g("pending").n} · ${money(g("pending").amount)}`]]))), pipe];
  }
  // between cycles
  const nx = sv.next, last = sv.last;
  return [card(nx ? "Next cycle" : "Nothing planned", null, nx ? el("div", { class: "stack" }, el("div", { class: "nextc" }, el("b", {}, nx.label), el("span", {}, `${cap(nx.crop || "coffee")}: offers open ${dayhm(nx.times.intake_open)}, in ${until(nx.times.intake_open)}`)),
      el("p", { class: "muted small" }, "Dure will text the farmers and buyers when offers open."), el("a", { class: "btn", href: "#/plan" }, "Open the plan"))
    : el("div", { class: "stack" }, el("p", {}, last ? "No cycle is running or planned. Plan the next one and Dure runs it at its time." : "Plan the first cycle: choose when offers open and Dure runs every step at its time."),
      el("a", { class: "btn primary", href: "#/plan" }, last ? "Plan the next cycle" : "Plan the first cycle"))),
  (sv.setup && sv.setup.some(x => !x.done) && !last) ? card("Getting ready", el("span", { class: "muted small" }, `${sv.setup.filter(x => x.done).length} of ${sv.setup.length} done`),
    el("ol", { class: "ready" }, sv.setup.map(x => el("li", { class: x.done ? "done" : "" }, el("a", { href: x.href }, x.label), x.done ? el("span", { class: "ok", "aria-label": "done" }, " ✓") : null)))) :
  card("Last cycle", null, last ? el("div", { class: "facts" }, fact(last.label, "cycle"), fact(kg(last.kg), "sold"), fact(money(last.amt), "paid to farmers"), fact(n0(last.farmers), "farmers")) : el("p", { class: "muted" }, "No finished cycle yet."))];
}
// The first line of the Overview: where the cycle is, what comes next, and whether anything waits for the operator.
function nowLine(o) {
  const d = dt(o.now).getDay();
  if (d === 0 || d === 6) return "Closed for the weekend. Dure answers on Monday from 06:00.";
  const parts = [];
  if (ST.next) { const u = until(ST.next.at); parts.push(u === "now" ? `${ST.next.what} now` : `${ST.next.what} in ${u}`); }
  else { const st = o.stage, now = st && st.steps.find(x => x.key === st.stage); parts.push(now ? `${now.name} under way` : "Between cycles"); }
  if (o.n_tasks) parts.push(`${o.n_tasks} decision${o.n_tasks > 1 ? "s" : ""} waiting`);
  return parts.join(" · ");
}
// The Alerts and Live messages cards: one builder for the Overview rail, the floating panel and the pop-out window.
// o needs tasks, n_tasks, problems and feed (what /api/inbox and /api/glance both return).
async function railCards(o, opt = {}) {
  const rank = { crit: 0, bad: 0, warn: 1 };
  const probs = [...o.problems].sort((a, b) => (rank[a.level] ?? 2) - (rank[b.level] ?? 2));
  const urgent = probs.filter(a => (rank[a.level] ?? 2) < 2), notes = probs.filter(a => (rank[a.level] ?? 2) === 2);
  const noteBox = notes.length ? el("details", { class: "notes" }, el("summary", { class: "small muted" }, `${notes.length} notice${notes.length > 1 ? "s" : ""}`),
    notes.map(a => alertRow(a))) : null;
  const alerts = el("section", { class: "card alerts", id: "alerts" },
    el("div", { class: "ch" }, el("h3", {}, "Alerts", o.n_tasks ? el("span", { class: "count" }, o.n_tasks) : null),
      el("div", { class: "row" },
        o.n_tasks > o.tasks.length ? el("a", { href: "#", class: "small", onclick: (e) => { e.preventDefault(); openTasks(); } }, `All ${o.n_tasks}`) : null,
        opt.rail ? el("button", { class: "ghost iconbtn small float-btn", title: "Float Alerts and Live messages over every page, or open them in their own window", "aria-label": "Float these panels",
          onclick: () => window.dockOpen && dockOpen() }, floatIcon()) : null)),
    o.tasks.length ? el("div", { class: "stack decide" }, el("div", { class: "lbl" }, "Needs your approval"), (await api("/api/tasks")).open.slice(0, 3).map(t => taskCard(t, true))) : null,
    urgent.length || notes.length ? el("div", { class: "stack probs" }, urgent.map(a => alertRow(a)),
      noteBox, el("button", { class: "ghost small", onclick: () => act(() => api("/api/alerts/seen", {}), "Marked as seen") }, "Mark as seen")) : null,
    !o.tasks.length && !o.problems.length ? el("div", { class: "empty-rail" }, "Nothing waits for you. Dure puts decisions that need a person here.") : null);
  const top = o.feed.length ? o.feed[0].id : 0;
  const list = el("div", { class: "feed-list", "data-top": top }, o.feed.length ? o.feed.map(feedRow)
    : el("p", { class: "muted small", style: "padding:8px 2px" }, ST.mode === "live" ? "No SMS yet. Texts from farmers, buyers and drivers appear here as they arrive." : "No SMS yet."));
  const dot = el("button", { class: "newdot", hidden: true, title: "New messages above", "aria-label": "New messages: go to the newest",
    onclick: () => list.scrollTo({ top: 0, behavior: "smooth" }) }, "New");
  list.addEventListener("scroll", feedDot, { passive: true });
  const feed = el("section", { class: "card feed" },
    el("div", { class: "ch" }, el("h3", {}, "Live messages", dot), el("span", { class: "muted small", title: "Tap a message to open the conversation" }, "newest first")),
    list);
  return { alerts, feed };
}
// The tiles sit at the top right of the briefing while the card is wide enough, and drop below the text when it is not (a docked
// Inbox, a small window). The switch glides: each tile travels from where it was to where it goes, and the card grows or shrinks
// with it, so the page under it follows instead of jumping.
function glideBrief(brief) {
  const wg = brief.querySelector(".widgets"), NEED = 1180, HYS = 24, EASE = "cubic-bezier(.22, 1, .36, 1)";
  const calm = !window.matchMedia || matchMedia("(prefers-reduced-motion: reduce)").matches;
  let stk = null;
  const fit = () => {
    const w = brief.clientWidth; if (!w) return;
    const want = stk === null ? w < NEED : stk ? w < NEED + HYS : w < NEED - HYS;
    if (want === stk) return;
    if (stk === null || calm || !brief.animate) { stk = want; brief.classList.toggle("stk", want); return; }
    const tiles = [...wg.children], first = tiles.map(t => t.getBoundingClientRect()), h0 = parseFloat(getComputedStyle(brief).height);
    brief.getAnimations().forEach(a => a.cancel()); tiles.forEach(t => t.getAnimations().forEach(a => a.cancel()));
    stk = want; brief.classList.toggle("stk", want);
    const h1 = parseFloat(getComputedStyle(brief).height);
    tiles.forEach((t, i) => {
      const r = t.getBoundingClientRect(), dx = first[i].left - r.left, dy = first[i].top - r.top;
      if (Math.abs(dx) + Math.abs(dy) < 1) return;
      t.animate([{ transform: `translate(${dx}px, ${dy}px)` }, { transform: "none" }], { duration: 620, delay: (want ? i : tiles.length - 1 - i) * 32, easing: EASE, fill: "backwards" });
    });
    if (Math.abs(h1 - h0) > 1) brief.animate([{ height: h0 + "px" }, { height: h1 + "px" }], { duration: 560, easing: EASE });
  };
  if (window.ResizeObserver) new ResizeObserver(fit).observe(brief);
  fit();
}
const PAGES_overview = async function () {
  const o = await api("/api/glance");
  const k = o.kpi;
  const brief = el("section", { class: "card brief" },
    el("div", { class: "bl" },
      el("div", { class: "when" }, `${longDate(o.now)} · week ${o.week.replace("W", "")}`, ST && ST.mode === "sim" ? tag("simulation", "sim") : null),
      el("div", { class: "say" }, nowLine(o)),
      o.brief.length ? el("div", { class: "sub small muted" }, o.brief[0]) : null,
      cycleSteps(o.stage)),
    widgets(o));
  glideBrief(brief);
  const ser = o.series;
  // the horizontal axis is the offer window itself (Farmers offer: open to close), not the whole week
  const pw = (o.calendar.blocks || []).filter(b => b.kind === "pool").sort((x, y) => tOf(x.start) - tOf(y.start))[0];
  const a0 = pw ? tOf(pw.start) : ser.this.length ? tOf(ser.this[0].t) : 0;
  const a1 = pw ? tOf(pw.end) : a0 + 7 * DAY;
  const lastShift = ser.last.length ? a0 - tOf(ser.last[0].t) : 0;
  const nowT = tOf(o.now), carr = ser.carried || 0;
  const thisPts = ser.this.map(p => ({ t: tOf(p.t), v: p.kg + carr })).filter(p => p.t <= a1);
  if (thisPts.length && nowT > thisPts[thisPts.length - 1].t) thisPts.push({ t: Math.min(nowT, a1), v: thisPts[thisPts.length - 1].v });   // the line runs on to now
  const lastPts = ser.last.map(p => ({ t: tOf(p.t) + lastShift, v: p.kg })).filter(p => p.t <= a1);
  if (lastPts.length && lastPts[lastPts.length - 1].t < a1) lastPts.push({ t: a1, v: lastPts[lastPts.length - 1].v });
  const offered = el("section", { class: "card" },
    el("div", { class: "ch" }, el("h3", {}, "Coffee offered this cycle"), el("span", { class: "muted small" },
      "new offers · dashed: last cycle" + (ser.carried ? ` · starts from ${ser.carried.toLocaleString("en")} kg carried over` : ""))),
    tvChart({ series: [{ name: "this cycle", color: ACCENT, area: true, step: true, pts: thisPts },
      { name: "last cycle", color: MUTED, dash: true, step: true, pts: lastPts }],
      fmt: (v) => compact(Math.max(0, v)) + " kg", zero: true, floor: 400, h: 240, t0: a0, t1: a1,
      marks: [{ t: tOf(o.now), label: "now", kind: "now" }],
      notes: ser.carried && ser.this.length ? [{ t: a0, v: ser.carried, color: ACCENT, label: `${ser.carried.toLocaleString("en")} kg carried over` }] : [],
      empty: "Offers will appear here as they come in." }));
  const pool = el("section", { class: "card" },
    el("div", { class: "ch" }, el("h3", {}, "Pool against demand"), el("a", { href: "#/price", class: "small" }, "How prices are worked out")),
    gradeRows(o.grades, o.price),
    el("div", { class: "legend small" }, el("span", {}, el("i", { class: "sw off" }), "offered"), el("span", {}, el("i", { class: "sw ask" }), "asked for"),
      el("span", { class: "muted" }, "Price: Dure's baseline, the auction decides")));
  const week = el("section", { class: "card wk" },
    el("div", { class: "ch" }, el("h3", {}, "This week"),
      el("div", { class: "row" }, el("a", { class: "btn small", href: "/api/calendar.ics", download: `dure-${o.week}.ics` }, "Export .ics"))),
    gcal(o.calendar, { compact: true, h0: 6, h1: 21, hpx: 17, fit: true }));
  const { alerts, feed } = await railCards(o, { rail: true });
  // the latest auction once it has a result: who sold, in what order, to whom
  let turns = null;
  const au0 = (o.stage || {}).auction;
  if (au0 && ["confirm", "vote", "done"].includes(au0.status)) {
    try {
      // a finished auction does not change: fetch it once, not on every refresh of the page
      const ck = au0.id + ":" + au0.status;
      if (!window.__ovDeal || window.__ovDeal.k !== ck || au0.status !== "done") window.__ovDeal = { k: ck, d: await api("/api/deals/" + au0.id) };
      const dd = window.__ovDeal.d, body = overviewTurns(dd);
      if (body) turns = el("section", { class: "card" }, el("div", { class: "ch" }, el("h3", {}, au0.label ? au0.label[0].toUpperCase() + au0.label.slice(1) : "Latest auction"),
        el("a", { href: "#/deals/" + au0.id, class: "small" }, "Open the deal")), body);
    } catch (e) { turns = null; }
  }
  // Alerts and live messages always keep the right column, next to whatever the left column shows
  requestAnimationFrame(() => requestAnimationFrame(fitRail));
  return el("div", { class: "ov" }, brief, el("div", { class: "ov-main" }, el("div", { class: "ov-l" }, turns, el("div", { class: "ov-row" }, ...stageCards(o, offered, pool)), week),
    el("div", { class: "ov-r" }, alerts, feed)));
};

// the right column always ends at the bottom of the window: its height follows the scroll (it grows while it sticks to the top)
let fitQueued = false;
function fitRail() {
  if (fitQueued) return; fitQueued = true;                // at most once a frame, and only written when it changes, so scrolling stays cheap
  requestAnimationFrame(() => {
    fitQueued = false;
    const r = document.querySelector(".ov-r");
    if (!r) return;
    const top = Math.max(r.parentElement.getBoundingClientRect().top, 64), h = Math.max(380, window.innerHeight - top - 12);
    if (Math.abs(h - (parseFloat(r.style.height) || 0)) >= 1) r.style.height = h + "px";
  });
}
if (!window.__ovFit) { window.__ovFit = true; window.addEventListener("scroll", fitRail, { passive: true }); window.addEventListener("resize", fitRail); }
// ------------------------------------------------------------------ Price: the baseline, worked out in the open
const PAGES_price = async function () {
  const p = await api("/api/price");
  const e = p.estimate;
  // like a price chart with a forecast band: the shaded band is the 80% range Dure showed before each auction,
  // the dashed line Dure's baseline, the solid line the price the auction paid (a red point fell outside the band)
  const rangeHist = (g) => {
    const rows = (p.history.weeks || []).filter(r => r.grades[g] && r.grades[g].est).slice(-10);
    if (rows.length < 2) return null;
    const vals = rows.flatMap(r => [r.grades[g].low, r.grades[g].high, r.grades[g].actual]).filter(v => v);
    const lo = Math.min(...vals) * 0.99, hi = Math.max(...vals) * 1.01, W = 320, H = 104, L = 4, R = 46, T = 8, B = 18;
    const X = (i) => L + (W - L - R) * (rows.length === 1 ? 0.5 : i / (rows.length - 1)), Y = (v) => T + (hi - v) / (hi - lo) * (H - T - B);
    const s = svg("svg", { viewBox: `0 0 ${W} ${H}`, class: "rhist", role: "img", "aria-label": `Grade ${g}: Dure's range before each auction and the price paid` });
    [lo + (hi - lo) * 0.15, (lo + hi) / 2, hi - (hi - lo) * 0.15].forEach(t => s.append(svg("line", { x1: L, x2: W - R, y1: Y(t), y2: Y(t), stroke: GRID }),
      svg("text", { x: W - R + 6, y: Y(t) + 4, "font-size": 10.5, fill: MUTED }, money(t))));
    const band = rows.map((r, i) => `${X(i)},${Y(r.grades[g].high)}`).concat(rows.map((r, i) => `${X(i)},${Y(r.grades[g].low)}`).reverse()).join(" ");
    s.append(svg("polygon", { points: band, fill: GC[g], opacity: .16 }),
      svg("polyline", { points: rows.map((r, i) => `${X(i)},${Y(r.grades[g].est)}`).join(" "), fill: "none", stroke: GC[g], "stroke-width": 1.5, "stroke-dasharray": "4 3", opacity: .9 }));
    const done = rows.map((r, i) => [i, r.grades[g]]).filter(([, x]) => x.actual);
    // the paid line breaks where a week had no result for this grade (no line across a gap)
    done.forEach(([i, x], k) => { const nx = done[k + 1]; if (nx && nx[0] === i + 1)
      s.append(svg("line", { x1: X(i), y1: Y(x.actual), x2: X(nx[0]), y2: Y(nx[1].actual), stroke: INK, "stroke-width": 2, "stroke-linecap": "round" })); });
    done.forEach(([i, x]) => { const inside = x.low <= x.actual && x.actual <= x.high;
      s.append(svg("circle", { cx: X(i), cy: Y(x.actual), r: 3.6, fill: inside ? INK : "#b3401f", stroke: SURF, "stroke-width": 1.5, "data-tip": `${rows[i].week}\npaid ${money(x.actual)}\nDure's range ${money(x.low)}–${money(x.high)}${inside ? "" : "\noutside the range"}` })); });
    [0, rows.length - 1].forEach(i => s.append(svg("text", { x: X(i), y: H - 3, "text-anchor": i ? "end" : "start", "font-size": 10.5, fill: MUTED }, rows[i].week)));
    const n = done.length, ins = done.filter(([, x]) => x.low <= x.actual && x.actual <= x.high).length;
    return el("div", { class: "rh" }, s,
      el("div", { class: "rleg small muted" }, el("span", {}, el("i", { class: "l-paid" }), "paid"), el("span", {}, el("i", { class: "l-base", style: `border-color:${GC[g]}` }), "baseline"),
        el("span", {}, el("i", { class: "l-band", style: `background:${GC[g]}` }), "80% range"), el("span", {}, `${ins} of ${n} inside`)));
  };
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
      rangeHist(g),
      el("details", { class: "pgd" }, el("summary", { class: "small" }, "How this price is made"),
        el("ol", { class: "steps" }, x.steps.map(s => el("li", {}, el("div", { class: "sn" }, el("b", {}, s.step), el("span", { class: "fig" }, s.value)),
          el("div", { class: "small muted" }, s.detail))))));
  };
  // history: candles + the baseline Dure had shown before each week
  const hist = p.history.weeks;
  const fit = e.fit || {};
  const formula = el("div", { class: "card formula" },
    el("h3", {}, "How the baseline is worked out"),
    p.formula ? el("div", { class: "fx-show sm" }, tex("P_g = " + p.formula.latex, true)) : null,
    p.formula ? el("p", { class: "small muted" }, p.formula.custom ? "A custom formula set in Settings is in use. " : "Dure's standard formula. ",
      el("a", { href: "#/settings/prices" }, p.formula.custom ? "See or change it" : "Change it or its weights in Settings")) : null,
    el("details", { class: "fsteps-d" }, el("summary", { class: "small" }, "How each step works"), el("ol", { class: "fsteps" },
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
          : "Its honesty is checked against results as they come in.")))),
    el("p", { class: "note" }, "The baseline sets farmers' expectations, the opening price and the reserve. Bids set the price."));
  const refs = el("div", { class: "card" }, el("div", { class: "ch" }, el("h3", {}, "Reference prices you entered"), el("a", { href: "#/settings/prices", class: "small" }, "Add one")),
    p.references.length ? table([{ h: "Date", f: r => r.date }, { h: "Source", f: r => r.source }, { h: "Price", f: r => money(r.price) }], p.references.slice(0, 6))
      : el("p", { class: "muted" }, "None yet. Add the price a local buyer posts, so Dure has a starting point."));
  return el("div", { class: "pricepage" },
    el("div", { class: "lead" }, el("h2", {}, `Reference price · ${e.week || ""}`),
      el("p", {}, "This week's baseline from past auctions, buyers' answers and supply. Bids set the price.")),
    e.ready === false ? el("div", { class: "card" }, e.why) : el("div", { class: "pgrid" }, ["A", "B", "C"].map(gcard)),
    el("div", { class: "pgrid2" },
      refs, formula));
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
  if (ev.bids && ev.bids.length) parts.push(el("h3", {}, "Latest bids"), table([{ h: "Buyer", f: r => r.name }, { h: "Product", f: r => BOOKNAME(r.book) },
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
    el("p", {}, "Dure is playing out five past weeks with 60 virtual farmers, 10 buyers and 6 drivers, so the charts, the price engine and Dure Mind have a history. Every message goes through the same Dure you will use."),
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
async function switchModeTo(mode, afterSignin) {
  const r = await fetch("/api/mode", { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json", "X-CSRF": CSRF },
    body: JSON.stringify({ mode, after_signin: !!afterSignin }) });
  const d = await r.json();
  if (!r.ok) { toast(d.error || d.detail || "Could not switch", true); return; }
  if (d.preparing) { simWait(() => switchModeTo(mode, afterSignin)); return; }
  document.querySelectorAll(".simwait").forEach(x => x.remove());
  location.hash = "#/overview"; location.reload();
}

// ------------------------------------------------------------------ sign-in slideshow
window.addEventListener("DOMContentLoaded", function slides() {
  const box = document.getElementById("slides"); if (!box) return;
  const sl = [...box.querySelectorAll(".slide")], dots = box.querySelector(".dots");
  let i = 0, t = null;
  const show = (k) => { i = (k + sl.length) % sl.length; sl.forEach((s, j) => s.classList.toggle("on", j === i));
    dots.querySelectorAll("button").forEach((b, j) => b.setAttribute("aria-selected", String(j === i))); };
  sl.forEach((s, j) => dots.append(el("button", { role: "tab", "aria-label": s.querySelector(".k").textContent,
    onclick: () => { show(j); restart(); } })));
  const restart = () => { clearInterval(t); if (!matchMedia("(prefers-reduced-motion: reduce)").matches) t = setInterval(() => show(i + 1), 7000); };
  show(0); restart();
});


// ------------------------------------------------------------------ Registry: sortable, filterable tables
// Click a column heading to sort (again to reverse); the choice is remembered per list.
function sortTable(cols, rows, o = {}) {
  const key = "dure-sort-" + (o.id || "t");
  let st = (() => { try { return JSON.parse(localStorage.getItem(key)) || o.sort || {}; } catch (e) { return o.sort || {}; } })();
  const wrap = el("div");
  const val = (c, r) => { const v = c.k ? c.k(r) : null; return v === null || v === undefined || v === "" ? null : v; };
  const draw = () => {
    const c = cols.find(x => x.h === st.h && x.k);
    const list = c ? [...rows].sort((a, b) => { const x = val(c, a), y = val(c, b);
      if (x === null && y === null) return 0; if (x === null) return 1; if (y === null) return -1;
      return (typeof x === "string" ? x.localeCompare(y) : x - y) * (st.dir === "desc" ? -1 : 1); }) : rows;
    if (!list.length) { wrap.replaceChildren(emptyState(o.empty || "Nothing here yet.", o.action)); return; }
    wrap.replaceChildren(el("div", { class: "tw", style: o.max ? `max-height:${o.max}px` : null }, el("table", { class: "sortable" },
      el("thead", {}, el("tr", {}, cols.map(x => el("th", { class: (x.num ? "num " : "") + (x.k ? "sk " : "") + (x.h === st.h ? "on " + st.dir : ""),
        "aria-sort": x.h === st.h ? (st.dir === "desc" ? "descending" : "ascending") : null, tabindex: x.k ? 0 : null,
        onclick: x.k ? () => { st = { h: x.h, dir: st.h === x.h && st.dir === "asc" ? "desc" : st.h === x.h && st.dir === "desc" ? "asc" : (x.num ? "desc" : "asc") };
          try { localStorage.setItem(key, JSON.stringify(st)); } catch (e) { } draw(); } : null,
        onkeydown: x.k ? (e) => { if (e.key === "Enter") e.target.click(); } : null }, term(x.h), x.k ? el("i", { class: "arr" }) : null)))),
      el("tbody", {}, list.map(r => el("tr", { class: o.click ? "click" : null, onclick: o.click ? () => o.click(r) : null },
        cols.map(x => el("td", { class: (x.num ? "num " : "") + (x.wrap ? "wrap" : "") }, x.f(r)))))))));
    wrap._list = list;
  };
  draw();
  return wrap;
}
function csvDownload(name, cols, rows) {
  const q = (v) => { v = v === null || v === undefined ? "" : String(v); v = /^[=+\-@\t\r]/.test(v) ? "'" + v : v; return /[",\n]/.test(v) ? `"${v.replace(/"/g, '""')}"` : v; };
  const out = [cols.map(c => q(c.h)).join(","), ...rows.map(r => cols.map(c => q(c.csv ? c.csv(r) : c.k ? c.k(r) : "")).join(","))].join("\r\n");
  const a = el("a", { href: URL.createObjectURL(new Blob(["﻿" + out], { type: "text/csv" })), download: name });
  document.body.append(a); a.click(); setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 500);
}
function spark(vals, w = 56, h = 18) {
  if (!vals || vals.length < 2) return el("span");
  const lo = Math.min(...vals) - 2, hi = Math.max(...vals) + 2, X = (i) => 1 + i / (vals.length - 1) * (w - 2), Y = (v) => h - 2 - (v - lo) / (hi - lo || 1) * (h - 4);
  const up = vals[vals.length - 1] - vals[0];
  const col = up > 0.5 ? "#3a8a4c" : up < -0.5 ? "#a8452a" : MUTED;
  return svg("svg", { viewBox: `0 0 ${w} ${h}`, width: w, height: h, class: "spark" },
    svg("polyline", { points: vals.map((v, i) => `${X(i)},${Y(v)}`).join(" "), fill: "none", stroke: col, "stroke-width": 1.6, "stroke-linejoin": "round" }),
    svg("circle", { cx: X(vals.length - 1), cy: Y(vals[vals.length - 1]), r: 2.2, fill: col }));
}
function repCell(r) {
  const c = r.rep_change || 0;
  return el("span", { class: "repc", "data-tip": `Reputation over the last 6 weeks\n${(r.rep_spark || []).map(v => Math.round(v)).join(" → ")}` },
    spark(r.rep_spark), el("span", { class: c > 0.5 ? "up" : c < -0.5 ? "down" : "muted" }, c > 0.5 ? `+${Math.round(c)}` : c < -0.5 ? `${Math.round(c)}` : "0"));
}
const REP_WORDS = { fulfilled: "Delivered as promised", no_show: "Coffee not there at pickup", quality_mismatch: "Grade did not match what was said",
  photo_reuse: "Sent a photo used before", penalty_reversed: "Penalty reversed after re-test", strike_recovered: "Warning cleared by good deliveries",
  registered: "Registered", no_confirm: "Did not confirm a win in time", confirmed_on_time: "Confirmed a win on time", payment_default: "Did not pay",
  competition_review: "Bidding pattern reviewed", delivered: "Delivered a truck job", no_accept: "Did not take a job they bid for" };
function repPanel(ev, cur) {
  const real = ev.filter(e => e.delta);
  let v = cur; const pts = [];
  for (let i = ev.length - 1; i >= 0; i--) { pts.unshift({ t: tOf(ev[i].created_at), v }); v -= ev[i].delta || 0; }
  if (pts.length) pts.unshift({ t: pts[0].t - DAY, v: Math.max(0, Math.min(100, v)) });
  if (pts.length) pts.push({ t: Math.max(pts[pts.length - 1].t, tOf(ST.now)), v: cur });
  const chart = pts.length > 1 ? tvChart({ series: [{ name: "reputation", color: ACCENT, step: true, area: true, pts }],
    fmt: (x) => Math.round(x), w: 560, h: 150, min: 0, max: 100, marks: [], bands: [{ y: 70, label: "fixed orders from 70" }] }) : null;
  return panel("Reputation", `${Math.round(cur)} now · ${real.length} change${real.length === 1 ? "" : "s"}`,
    chart, real.length ? table([{ h: "When", f: e => dayhm(e.created_at) }, { h: "What happened", f: e => REP_WORDS[e.kind] || words(e.kind) },
      { h: "About", f: e => e.note || "" }, { h: "Change", num: 1, f: e => el("b", { class: e.delta > 0 ? "up" : "down" }, (e.delta > 0 ? "+" : "") + e.delta) }],
      [...real].reverse(), { max: 220 }) : el("p", { class: "muted small" }, "No changes yet. Delivering as promised raises it; no-shows and wrong grades lower it."));
}

// ------------------------------------------------------------------ Plan: lay out future cycles; Dure runs them
// The operator picks a crop, a length (preset) and a start; every step can then be moved. Dure Mind checks the
// plan as it changes. "Lock in" fixes it: at its time Dure texts the farmers and buyers of that crop, pools the
// offers, runs the auction, books the truck and pays, as in any week. A cycle can be changed until offers open.
const STEP_COL = { intake_open: "k-pool", intake_close: "k-plan", bidding_open: "k-auction", round1_close: "k-auction", round2_close: "k-confirm",
  vote_close: "k-vote", tender_close: "k-truck", pickup: "k-pickup" };
const PLAN_SEG = [["intake_open", "intake_close", "Offers", "k-pool"], ["intake_close", "bidding_open", "Review", "k-plan"],
  ["bidding_open", "round2_close", "Auction", "k-auction"], ["round2_close", "vote_close", "Farmers decide", "k-vote"],
  ["vote_close", "tender_close", "Truck", "k-truck"], ["pickup", null, "Pickup", "k-pickup"]];
const PLAN_STATE = { planned: ["planned", "info"], running: ["running", "good"], done: ["done", ""] };
const toLocalInput = (s) => s ? s.replace(" ", "T").slice(0, 16) : "";
const fromLocalInput = (s) => s ? s.replace("T", " ").slice(0, 16) : "";

// The plan as a calendar: days across, hours down, only the days the cycle spans. Steps that run over several days
// sit in the top lane as bars; steps inside a day are blocks at their hours, as in Google Calendar. Other cycles in
// the same days are drawn faded, so a clash is visible.
const PLAN_STEPS = [["intake_open", "intake_close", "Offers open", "k-pool"], ["intake_close", "bidding_open", "Review auction plan", "k-plan"],
  ["bidding_open", "round1_close", "Sealed bids", "k-auction"], ["round1_close", "round2_close", "Last call", "k-confirm"],
  ["round2_close", "vote_close", "Farmers decide", "k-vote"], ["vote_close", "tender_close", "Book the truck", "k-truck"], ["pickup", null, "Pickup", "k-pickup"]];
function planBlocks(c, mine) {
  const t = c.times;
  return PLAN_STEPS.map(([a, b, name, cls]) => {
    const s = tOf(t[a]), e = b ? tOf(t[b]) : s + DAY;
    return { s, e, name, cls, mine, cycle: c.label || "New cycle", allday: !b };
  }).filter(x => x.e > x.s);
}
function planCal(cycles, draft, nowS, onPick) {
  const now = tOf(nowS);
  const day = (t) => { const d = new Date(t); d.setHours(0, 0, 0, 0); return d.getTime(); };
  const mine = planBlocks(draft, true);
  let d0 = day(Math.min(...mine.map(b => b.s))), d1 = day(Math.max(...mine.map(b => b.e - 1)));
  if (now < d0 && d0 - day(now) <= 2 * DAY) d0 = day(now);               // show today when the cycle starts soon
  const MAXD = 16, total = Math.round((d1 - d0) / DAY) + 1;
  const pages = Math.ceil(total / MAXD);
  let page = 0;
  const box = el("div", { class: "pcal" });
  const others = cycles.filter(c => c.state !== "done").flatMap(c => planBlocks(c, false));
  const draw = () => {
    const start = d0 + page * MAXD * DAY, n = Math.min(MAXD, total - page * MAXD), end = start + n * DAY;
    const all = mine.concat(others.filter(b => b.e > start && b.s < end));
    const bars = [], timed = [];
    for (const b of all) {
      const ds = Math.max(0, Math.floor((b.s - start) / DAY)), de = Math.min(n - 1, Math.floor((b.e - 1 - start) / DAY));
      if (b.e <= start || b.s >= end) continue;
      (b.allday || de > ds ? bars : timed).push({ ...b, ds, de });
    }
    // hours: fit the timed steps, at least 06:00-20:00
    const hrs = timed.map(b => { const z = start + b.ds * DAY; return [(b.s - z) / HOUR, (b.e - z) / HOUR]; });
    const h0 = Math.max(0, Math.min(6, ...hrs.map(x => Math.floor(x[0])))), h1 = Math.min(24, Math.max(20, ...hrs.map(x => Math.ceil(x[1]))));
    const hpx = Math.max(14, Math.min(24, 330 / (h1 - h0))), H = (h1 - h0) * hpx;
    const rows = [];
    for (const b of bars.sort((a, c) => (c.mine - a.mine) || a.s - c.s)) {
      let r = rows.findIndex(row => row.every(x => x.de < b.ds || x.ds > b.de));
      if (r < 0) { rows.push([]); r = rows.length - 1; }
      rows[r].push(b); b.row = r;
    }
    // days with steps inside them get the room; days covered only by a long step stay narrow
    const busy = new Set(timed.map(b => b.ds)), oneDay = new Set(bars.filter(b => b.ds === b.de && b.mine).map(b => b.ds));
    const wide = busy.size ? Math.min(5, Math.max(2.5, n / busy.size / 1.5)) : 1;
    const grid = `grid-template-columns: 52px ${Array.from({ length: n }, (_, i) => `minmax(0, ${busy.has(i) ? wide : oneDay.has(i) && busy.size ? 1.8 : 1}fr)`).join(" ")}`;
    const when = (b) => b.allday ? new Date(b.s).toLocaleDateString("en", { weekday: "short", day: "numeric", month: "short" })
      : `${DAYS[(new Date(b.s).getDay() + 6) % 7]} ${hhmm(new Date(b.s))} – ${DAYS[(new Date(b.e).getDay() + 6) % 7]} ${hhmm(new Date(b.e))}`;
    const head = el("div", { class: "pc-head", style: grid }, el("div", {}),
      Array.from({ length: n }, (_, i) => { const d = new Date(start + i * DAY), td = day(now) === d.getTime();
        return el("div", { class: "gc-dh" + (td ? " today" : "") + (d.getDay() === 0 || d.getDay() === 6 ? " we" : "") },
          el("span", { class: "dw" }, DAYS[(d.getDay() + 6) % 7] + (i === 0 || d.getDate() === 1 ? " " + d.toLocaleString("en", { month: "short" }) : "")), el("span", { class: "dn" }, d.getDate())); }));
    const lane = el("div", { class: "pc-lane", style: `${grid}; grid-template-rows: repeat(${Math.max(1, rows.length)}, 24px)` }, el("div", { class: "small muted pc-ad" }, "all day"),
      bars.map(b => el("div", { class: `gc-bar ${b.cls}${b.mine ? "" : " other"}`, style: `grid-column: ${b.ds + 2} / ${b.de + 3}; grid-row: ${b.row + 1}`, title: `${b.mine ? "" : b.cycle + ": "}${b.name}, ${when(b)}` },
        el("b", {}, b.mine ? b.name : `${b.cycle} · ${b.name}`), el("span", {}, " " + when(b)))));
    const gutter = el("div", { class: "gc-times", style: `height:${H}px` }, Array.from({ length: h1 - h0 }, (_, k) =>
      k && (h0 + k) % (hpx < 18 ? 2 : 1) === 0 ? el("span", { style: `top:${k * hpx - 6}px` }, `${String(h0 + k).padStart(2, "0")}:00`) : null).filter(Boolean));
    const cols = Array.from({ length: n }, (_, i) => {
      const z = start + i * DAY;
      const c = el("div", { class: "gc-col" + (day(now) === z ? " today" : z < day(now) ? " past" : ""), style: `height:${H}px` });
      for (let k = 1; k < h1 - h0; k++) c.append(el("i", { class: "hr", style: `top:${k * hpx}px` }));
      const evs = timed.filter(b => b.ds === i).sort((a, b) => a.s - b.s), lanes = [];
      evs.forEach(b => { let l = lanes.findIndex(e => e <= b.s); if (l < 0) { lanes.push(0); l = lanes.length - 1; } lanes[l] = b.e; b.lane = l; });
      evs.forEach(b => {
        const top = Math.max(0, (b.s - z) / HOUR - h0) * hpx, bot = Math.min(h1 - h0, (b.e - z) / HOUR - h0) * hpx, w = 100 / lanes.length;
        c.append(el("div", { class: `gc-ev ${b.cls}${b.mine ? "" : " other"}${bot - top < 2.2 * hpx ? " short" : ""}`, title: `${b.mine ? "" : b.cycle + ": "}${b.name}, ${when(b)}`,
          style: `top:${top}px;height:${Math.max(hpx - 2, bot - top - 2)}px;left:${b.lane * w}%;width:calc(${w}% - 3px)` },
          el("b", {}, b.name), el("span", {}, `${hhmm(new Date(b.s))}–${hhmm(new Date(b.e))}`)));
      });
      if (day(now) === z) { const y = ((now - z) / HOUR - h0) * hpx; if (y > 0 && y < H) c.append(el("div", { class: "gc-now", style: `top:${y}px` })); }
      return c;
    });
    const nav = pages > 1 ? el("div", { class: "pc-nav" }, el("button", { class: "ghost small", disabled: page === 0, onclick: () => { page--; draw(); } }, "Earlier days"),
      el("span", { class: "small muted" }, `days ${page * MAXD + 1}–${page * MAXD + n} of ${total}`),
      el("button", { class: "ghost small", disabled: page >= pages - 1, onclick: () => { page++; draw(); } }, "Later days")) : null;
    box.replaceChildren(nav || "", head, lane, el("div", { class: "pc-body", style: grid }, gutter, cols),
      el("div", { class: "legend small" }, PLAN_STEPS.map(([, , nme, cls]) => el("span", {}, el("i", { class: "sw " + cls }), nme)),
        others.length ? el("span", {}, el("i", { class: "sw other" }), "another cycle") : null));
  };
  draw();
  const span = `${new Date(d0).toLocaleDateString("en", { weekday: "short", day: "numeric", month: "short" })} – ${new Date(d1).toLocaleDateString("en", { weekday: "short", day: "numeric", month: "short" })}`;
  return { node: box, span, days: total };
}

async function PAGES_plan(args) {
  const P = await api("/api/plan");
  const sug = P.suggestion;
  const editing = args[0] ? P.cycles.find(c => String(c.id) === args[0] && c.editable) : null;
  const D = editing ? { crop: editing.crop, preset: editing.preset || "custom", start: editing.times.intake_open.slice(0, 10), times: { ...editing.times }, repeat: 0, count: 1, note: editing.notes || "" }
    : { crop: sug.crop, preset: sug.preset, start: sug.start, times: { ...sug.times }, repeat: 0, count: 1, note: "" };
  const holder = el("div", { class: "plan-map" }), checkBox = el("div", { class: "plan-check" }), stepsBox = el("div", { class: "plan-steps" });
  const spanLine = el("span", { class: "muted small" });
  const drawMap = () => { const pc = planCal(P.cycles.filter(c => !editing || c.id !== editing.id), { times: D.times, label: editing ? editing.label : "New cycle" }, P.now);
    spanLine.textContent = `${pc.span} · ${pc.days} days`; holder.replaceChildren(pc.node); };
  let timer = null;
  const runCheck = () => { clearTimeout(timer); timer = setTimeout(async () => {
    try {
      const r = await api("/api/plan/check", { crop: D.crop, preset: D.preset, times: D.times, repeat_weeks: D.repeat, count: D.count, note: D.note });
      checkBox.replaceChildren(el("div", { class: "pc-h" }, el("b", {}, "Dure Mind's check"), r.ok ? tag("ready to lock in", "good") : tag("needs a change", "bad")),
        ...r.errors.map(t => el("div", { class: "pc err" }, t)), ...r.warnings.map(t => el("div", { class: "pc warn" }, t)), ...r.notes.map(t => el("div", { class: "pc note" }, t)));
      lockBtn.disabled = !r.ok;
    } catch (e) { checkBox.replaceChildren(el("div", { class: "pc err" }, e.message)); lockBtn.disabled = true; }
  }, 250); };
  const changed = () => { drawMap(); runCheck(); };
  const drawSteps = () => stepsBox.replaceChildren(...P.stages.map(s => el("label", { class: "pstep" },
    el("span", {}, el("i", { class: "sw " + STEP_COL[s.key] }), s.name),
    el("input", { type: s.key === "pickup" ? "date" : "datetime-local", value: s.key === "pickup" ? D.times.pickup.slice(0, 10) : toLocalInput(D.times[s.key]),
      onchange: (e) => { D.times[s.key] = s.key === "pickup" ? e.target.value + " 00:00" : fromLocalInput(e.target.value); D.preset = "custom"; drawPresets(); changed(); } }))));
  const relayout = async () => { if (D.preset === "custom") return; D.times = await api(`/api/plan/layout?preset=${D.preset}&start=${D.start}`); drawSteps(); changed(); };
  // crop
  const crops = el("div", { class: "crops" }, P.crops.map(c => el("button", { class: "crop" + (c.id === D.crop ? " on" : "") + (c.enabled ? "" : " off"), disabled: !c.enabled,
    "aria-pressed": String(c.id === D.crop), "data-tip": c.enabled ? `${c.farmers} farmers and ${c.buyers} buyers registered\nHarvest ${new Date(2000, c.season[0] - 1).toLocaleString("en", { month: "short" })}–${new Date(2000, c.season[1] - 1).toLocaleString("en", { month: "short" })}` : "Coming later: Dure will trade more crops in the same market.",
    onclick: () => { D.crop = c.id; changed(); } }, el("b", {}, c.name), el("span", {}, c.enabled ? `${c.farmers} farmers · ${c.buyers} buyers` : "coming later"))));
  // length
  const presetBox = el("div", { class: "seg presets", role: "group" });
  const drawPresets = () => presetBox.replaceChildren(...Object.entries(P.presets).map(([k, p]) => el("button", { "aria-pressed": String(D.preset === k), "data-tip": p.about,
    onclick: () => { D.preset = k; drawPresets(); relayout(); } }, p.label)), el("button", { "aria-pressed": String(D.preset === "custom"), disabled: D.preset !== "custom", "data-tip": "Move any step below and the plan becomes custom." }, "Custom"));
  drawPresets();
  const startIn = el("input", { type: "date", value: D.start, min: P.now.slice(0, 10), onchange: (e) => { D.start = e.target.value; if (D.preset === "custom") D.preset = "week"; drawPresets(); relayout(); } });
  const useSug = el("button", { class: "ghost small", onclick: () => { Object.assign(D, { crop: sug.crop, preset: sug.preset, start: sug.start, times: { ...sug.times } }); startIn.value = sug.start; drawPresets(); drawSteps(); changed(); } }, "Use Dure's suggestion");
  const rep = el("select", { onchange: (e) => { D.repeat = +e.target.value; D.count = D.repeat ? Math.max(2, D.count) : 1; cnt.value = D.count; cnt.disabled = !D.repeat; runCheck(); } },
    el("option", { value: 0 }, "Once"), el("option", { value: 1 }, "Every week"), el("option", { value: 2 }, "Every 2 weeks"), el("option", { value: 4 }, "Every 4 weeks"));
  const cnt = el("input", { type: "number", min: 2, max: 12, value: 1, disabled: true, onchange: (e) => { D.count = Math.max(1, Math.min(12, +e.target.value || 1)); } });
  const note = el("input", { maxlength: 200, placeholder: "e.g. peak harvest, extra buyer from Dili", value: D.note, oninput: (e) => { D.note = e.target.value; } });
  const lockBtn = el("button", { class: "primary", disabled: true, onclick: () => act(() => editing ? api(`/api/plan/${editing.id}`, { crop: D.crop, preset: D.preset, times: D.times, note: D.note })
      : api("/api/plan", { crop: D.crop, preset: D.preset, times: D.times, repeat_weeks: D.repeat, count: D.count, note: D.note }),
    editing ? "Plan changed" : `Locked in. Offers open ${dayhm(D.times.intake_open)}; Dure takes it from there.`, async () => { await loadState(); go("plan"); render(true); }) }, editing ? "Save changes" : "Lock in plan");
  const form = el("section", { class: "card plan-form" },
    el("div", { class: "ch" }, el("h3", {}, editing ? `Change ${editing.label}` : "Plan a cycle"), editing ? el("a", { href: "#/plan", class: "small" }, "New cycle instead") : useSug),
    !editing ? el("div", { class: "sug small" }, el("b", {}, "Dure suggests: "), `${P.presets[sug.preset].label} from ${new Date(sug.start + "T12:00").toLocaleDateString("en", { weekday: "short", day: "numeric", month: "short" })}, because ${sug.why.join("; ")}.`) : null,
    el("div", { class: "pf" }, el("span", { class: "pl" }, "Crop"), crops),
    el("div", { class: "pf" }, el("span", { class: "pl" }, "Length"), presetBox),
    el("div", { class: "pf two" }, el("label", {}, "Offers open on", startIn), !editing ? el("label", {}, "Repeat", rep) : null, !editing ? el("label", {}, "How many", cnt) : null),
    el("div", { class: "pf" }, el("span", { class: "pl" }, "Steps"), stepsBox),
    el("label", {}, "Note for the team (optional)", note),
    checkBox,
    el("div", { class: "row", style: "justify-content:flex-end" },
      editing ? el("button", { class: "ghost danger", onclick: () => confirm(`Cancel the ${editing.label} cycle? Nobody has been texted yet.`) && act(() => api(`/api/plan/${editing.id}/cancel`, {}), "Cycle cancelled", async () => { go("plan"); render(true); }) }, "Cancel this cycle") : null,
      lockBtn),
    el("p", { class: "muted small" }, "A locked cycle runs by itself; price and money decisions still come to you. Change or cancel it until offers open."));
  drawSteps(); drawMap(); runCheck();
  const list = el("section", { class: "card" }, el("div", { class: "ch" }, el("h3", {}, "All cycles"), el("span", { class: "muted small" }, "click a planned cycle to change it")),
    table([{ h: "Cycle", f: c => el("b", {}, c.label) }, { h: "Crop", f: c => cap(c.crop) }, { h: "Length", f: c => c.auto ? "1 week (automatic)" : (P.presets[c.preset] || { label: "custom" }).label },
      { h: "Offers open", f: c => dayhm(c.times.intake_open) }, { h: "Auction", f: c => dayhm(c.times.bidding_open) }, { h: "Pickup", f: c => new Date(tOf(c.times.pickup)).toLocaleDateString("en", { weekday: "short", day: "numeric", month: "short" }) },
      { h: "State", f: c => tag(...(PLAN_STATE[c.state] || [c.state, ""])) }, { h: "Note", wrap: 1, f: c => c.notes || "" }],
      [...P.cycles].reverse().slice(0, 30), { click: c => c.editable && go("plan", c.id), empty: "No cycles yet." }));
  const auto = !P.planning ? el("section", { class: "card plan-auto" }, el("b", {}, "Dure runs a one-week cycle every week by itself."),
    el("span", { class: "muted" }, " Lock in a plan below to take over the calendar: from then on only planned cycles run.")) : null;
  const intro = ST && ST.needs_plan ? el("section", { class: "card plan-intro" }, el("h2", {}, "Start by planning this week's auction"),
    el("p", {}, "Nothing is scheduled. Pick the crop and how long offers stay open; Dure suggests the dates and checks the plan.")) : null;
  return el("div", { class: "page plan" }, intro, auto, el("div", { class: "plan-grid" }, el("div", { class: "stack" },
    el("section", { class: "card" }, el("div", { class: "ch" }, el("h3", {}, editing ? `${editing.label} by day and hour` : "The cycle you are planning, by day and hour"), spanLine), holder), list), form));
}

// ------------------------------------------------------------------ Settings > Prices: the fair-price formula
// The rendered formula is LaTeX (KaTeX, bundled; it builds DOM nodes, nothing is set as HTML). The economist edits
// an arithmetic expression over Dure's data variables; the server parses it against a whitelist and returns
// the same formula as LaTeX, this week's baseline and a walk-forward back-test. Applying needs the administrator
// and a reason, and goes into the audit log.
function tex(s, display) {
  const span = el("span", { class: display ? "tex d" : "tex" });
  try { katex.render(s, span, { displayMode: !!display, throwOnError: false, trust: false, maxExpand: 200, maxSize: 20 }); }
  catch (e) { span.textContent = s; }
  return span;
}
const KNOB_FMT = (k, v) => v === null || v === undefined ? "-" : k.fmt === "pct" ? (v * 100).toFixed(1) + "%" : Number(v).toFixed(2);
function fmtVar(v, unit) {
  if (v === null || v === undefined) return "no data";
  if (unit === "$/kg") return money(v);
  if (unit === "kg") return kg(v);
  if (unit === "count" || unit === "0/1") return n0(v);
  return Math.abs(v) >= 100 ? n0(v) : Number(v).toFixed(Math.abs(v) < 1 ? 3 : 2);
}
async function pricesStudio() {
  const [F0, prices] = await Promise.all([api("/api/price/formula"), api("/api/prices")]);
  let F = F0;
  const S = { expr: F.expr, params: Object.entries(F.params).map(([k, v]) => ({ k, v })), knobs: Object.fromEntries(F.knobs.map(k => [k.key, k.value])), learn: F.learn };
  const saved = () => JSON.stringify({ e: F.expr.replace(/\s+/g, ""), p: F.params, k: Object.fromEntries(F.knobs.map(k => [k.key, k.value])), l: F.learn });
  const now = () => JSON.stringify({ e: S.expr.replace(/\s+/g, ""), p: paramObj(), k: S.knobs, l: S.learn });
  const paramObj = () => Object.fromEntries(S.params.filter(p => p.k).map(p => [p.k, +p.v]));

  // --- the formula
  const shown = el("div", { class: "fx-show" });
  const err = el("div", { class: "pc err", hidden: true });
  const ta = el("textarea", { class: "fx-edit", rows: 3, maxlength: 400, spellcheck: "false", "aria-label": "Formula" });
  ta.value = S.expr;
  const editor = el("div", { class: "fx-editor", hidden: true });
  const pBox = el("div", { class: "fx-params" });
  const insert = (txt) => { ta.focus(); ta.setRangeText(txt, ta.selectionStart, ta.selectionEnd, "end"); S.expr = ta.value; changed(); };
  const chips = el("div", { class: "fx-chips" }, F.vars.map(v => el("button", { type: "button", class: "fx-chip", title: v.about, onclick: () => insert(v.name) },
    tex(v.symbol), el("code", {}, v.name))));
  const fchips = el("div", { class: "fx-chips fn" }, F.funcs.map(f => el("button", { type: "button", class: "fx-chip", onclick: () => insert(f + "(") }, el("code", {}, f + "( )"))),
    el("button", { type: "button", class: "fx-chip", onclick: () => insert(" if  else ") }, el("code", {}, "a if cond else b")));
  const drawParams = () => pBox.replaceChildren(
    ...S.params.map((p, i) => {
      const hi = Math.max(1, Math.abs(+p.v) * 2), lo = Math.min(0, -Math.abs(+p.v) * 2);
      const num = el("input", { type: "number", step: "0.01", value: p.v, "aria-label": "value of " + (p.k || "parameter") });
      const rng = el("input", { type: "range", min: lo, max: hi, step: (hi - lo) / 200, value: p.v, "aria-label": "slide " + (p.k || "parameter") });
      num.oninput = () => { p.v = +num.value; rng.value = num.value; changed(); };
      rng.oninput = () => { p.v = +rng.value; num.value = rng.value; changed(); };
      const name = el("input", { value: p.k, maxlength: 16, placeholder: "name", pattern: "[a-z][a-z0-9_]*", "aria-label": "parameter name" });
      name.oninput = () => { p.k = name.value.trim(); changed(); };
      return el("div", { class: "fx-param" }, name, num, rng, el("button", { type: "button", class: "ghost small", onclick: () => { S.params.splice(i, 1); drawParams(); changed(); } }, "Remove"));
    }),
    ...(S.params.length < 8 ? [el("button", { type: "button", class: "ghost small", onclick: () => { S.params.push({ k: "", v: 0.5 }); drawParams(); } }, "Add a parameter")] : []));
  drawParams();
  ta.oninput = () => { S.expr = ta.value; changed(); };
  editor.append(
    el("label", { class: "fx-lab" }, "Write the formula with Dure's variables, your parameters and + - * / ^ ( )", ta), err,
    el("div", { class: "fx-lab" }, "Dure's variables (click to insert)"), chips,
    el("div", { class: "fx-lab" }, "Functions"), fchips,
    el("div", { class: "fx-lab" }, "Your parameters: named numbers you can tune (e.g. alpha = 0.7)"), pBox);
  const editBtn = el("button", { class: "ghost", onclick: () => { editor.hidden = !editor.hidden; editBtn.textContent = editor.hidden ? "Edit the formula" : "Close the editor"; if (!editor.hidden) ta.focus(); } }, "Edit the formula");
  const stdBtn = el("button", { class: "ghost", onclick: () => { S.expr = F.standard; ta.value = S.expr; S.params = []; drawParams();
    F.knobs.forEach(k => { S.knobs[k.key] = k.default; }); S.learn = true; drawKnobs(); changed(); } }, "Back to Dure's standard");
  const who = () => { const last = F.log[0]; return F.custom || last ? (last ? `In use since ${dayhm(last.at)} (${last.by}): ${last.note}` : "Custom formula") : "Dure's standard formula. Change it here: Dure checks it and shows what it would have done before you apply it."; };
  const whoLine = el("p", { class: "small muted" }, who());
  const head = el("section", { class: "panel fx-head" },
    el("div", { class: "fx-top" }, el("div", {}, el("h3", { class: "fx-h" }, "Fair price formula"),
      el("p", { class: "small" }, "What Dure expects each grade to fetch this week. It sets the opening price, the reserve and what farmers are told to expect. The auction sets the real price.")),
      el("div", { class: "fx-btns" }, editBtn, stdBtn)),
    shown, whoLine, editor);

  // --- weights
  const kBox = el("div", { class: "fx-knobs" });
  const learnT = el("input", { type: "checkbox" });
  const drawKnobs = () => {
    learnT.checked = S.learn;
    const L = F.learned || {};
    const learnedVal = { q: L.fit && L.fit.learned ? L.fit.q : null, r: L.fit && L.fit.learned ? L.fit.r : null,
      shade: L.shade && L.shade.learned ? L.shade.shade : null, survey_sd: L.shade && L.shade.learned ? L.shade.sd : null, beta: L.elasticity && L.elasticity.learned ? L.elasticity.b : null };
    kBox.replaceChildren(...F.knobs.map(k => {
      const out = el("b", {}, KNOB_FMT(k, S.knobs[k.key]));
      const r = el("input", { type: "range", min: k.min, max: k.max, step: k.step, value: S.knobs[k.key], "aria-label": k.label });
      r.oninput = () => { S.knobs[k.key] = +r.value; out.textContent = KNOB_FMT(k, +r.value); changed(); };
      const lv = learnedVal[k.key];
      return el("div", { class: "fx-knob" }, el("div", { class: "fx-kh" }, el("span", {}, k.label), out), r,
        el("div", { class: "small muted" }, k.about, S.learn && lv !== null && lv !== undefined ? el("span", { class: "fx-learned" }, ` Learned from this market now: ${KNOB_FMT(k, lv)}.`) : null));
    }));
  };
  learnT.onchange = () => { S.learn = learnT.checked; drawKnobs(); changed(); };
  drawKnobs();
  const weights = el("section", { class: "panel" }, el("h3", {}, el("span", {}, "Weights"), el("span", { class: "muted" }, "the standard estimate's settings")),
    el("label", { class: "fx-learn" }, learnT, el("span", {}, "Let Dure learn the market's movement, noise, buyers' gap and elasticity from its own results once there are enough (6 weeks). Off: your values are used as they are.")),
    kBox);

  // --- what it changes
  const effect = el("div", {}, el("p", { class: "muted small" }, "Working it out..."));
  const reason = el("input", { maxlength: 200, placeholder: "Why this change (goes into the audit log)", "aria-label": "Reason for the change" });
  const apply = el("button", { class: "primary", disabled: true }, "Apply");
  const status = el("span", { class: "small muted" }, "No changes.");
  apply.onclick = async () => {
    if (reason.value.trim().length < 5) { toast("Say in a few words why", true); reason.focus(); return; }
    try {
      F = await api("/api/price/formula", { expr: S.expr, params: paramObj(), knobs: { ...S.knobs, learn: S.learn }, note: reason.value.trim() });
      reason.value = ""; whoLine.textContent = who(); drawLog(); toast("Applied: the new baseline is used from now on"); changed();
    } catch (e) { toast(e.message, true); }
  };
  const effects = el("section", { class: "panel" }, el("h3", {}, el("span", {}, "What it changes"), el("span", { class: "muted" }, `this week (${F.week || ""}) and past weeks`)),
    effect, el("div", { class: "fx-apply" }, reason, apply), status,
    el("p", { class: "small muted" }, "Only the administrator can apply a change. Nothing changes until you press Apply. If the formula cannot be worked out, or gives less than $0.20 or more than $25 a kg, Dure uses its standard estimate for that grade and says so."));

  const drawEffect = (r) => {
    const G = ["A", "B", "C"];
    const all = G.flatMap(g => [r.grades[g].now, r.grades[g].new, r.grades[g].low, r.grades[g].high]).filter(v => v);
    const lo = Math.min(...all) * 0.97, hi = Math.max(...all) * 1.03, x = (v) => ((v - lo) / (hi - lo) * 100).toFixed(2) + "%";
    const bt = r.backtest;
    const better = (a, b, lowerIsBetter) => a === null || b === null || a === b ? "" : (lowerIsBetter ? b < a : Math.abs(b - 0.8) < Math.abs(a - 0.8)) ? "good" : "bad";
    effect.replaceChildren(
      el("div", { class: "fx-dumb" }, G.map(g => {
        const v = r.grades[g];
        return el("div", { class: "fx-drow" }, gdot(g),
          el("div", { class: "fx-track" }, v.low && v.high ? el("i", { class: "band", style: `left:${x(v.low)};width:calc(${x(v.high)} - ${x(v.low)})` }) : null,
            v.now ? el("i", { class: "now", style: `left:${x(v.now)}`, title: "now " + money(v.now) }) : null,
            v.new ? el("i", { class: "new g" + g, style: `left:${x(v.new)}`, title: "new " + money(v.new) }) : null),
          el("span", { class: "fx-vals" }, money(v.now), " → ", el("b", {}, money(v.new)), v.fallback ? tag("standard used", "warn") : null));
      })),
      el("div", { class: "fx-leg small muted" }, el("span", {}, el("i", { class: "now" }), "now"), el("span", {}, el("i", { class: "new gB" }), "with your change"), el("span", {}, el("i", { class: "band" }), "80% range")),
      el("div", { class: "fx-bt" },
        el("div", {}, el("span", { class: "small muted" }, "Results inside the range (aim 80%)"), el("div", {}, pct(bt.now.coverage), " → ", el("b", { class: better(bt.now.coverage, bt.new.coverage) }, pct(bt.new.coverage)))),
        el("div", {}, el("span", { class: "small muted" }, "Average miss against the auction"), el("div", {}, bt.now.error === null ? "-" : bt.now.error + "%", " → ",
          el("b", { class: better(bt.now.error, bt.new.error, true) }, bt.new.error === null ? "-" : bt.new.error + "%"))),
        el("div", {}, el("span", { class: "small muted" }, "Auction results checked"), el("div", {}, el("b", {}, n0(bt.new.n))))),
      table([{ h: "Week", f: x => x.week }, { h: "Grade", f: x => gdot(x.g) }, { h: "Auction", num: 1, f: x => money(x.actual) },
        { h: "Dure now", num: 1, f: x => el("span", { class: Math.abs(x.now - x.actual) <= Math.abs(x.new - x.actual) ? "" : "muted" }, money(x.now)) },
        { h: "With your change", num: 1, f: x => el("b", { class: x.new === x.now ? "" : Math.abs(x.new - x.actual) < Math.abs(x.now - x.actual) ? "up" : "down" }, money(x.new)) }],
        r.weeks.flatMap(w => G.filter(g => w.actual[g] && w.now[g] && w.new[g]).map(g => ({ week: w.week, g, actual: w.actual[g], now: w.now[g], new: w.new[g] }))).slice(-9).reverse(),
        { empty: "No past auction results to check against yet." }));
  };
  let tmr = null, seq = 0;
  async function changed() {
    const dirty = now() !== saved();
    apply.disabled = !dirty; status.textContent = dirty ? "Not applied yet." : "No changes.";
    whoLine.textContent = dirty ? "Draft, not applied yet. " + who() : who();
    whoLine.classList.toggle("draft", dirty);
    clearTimeout(tmr);
    tmr = setTimeout(async () => {
      const my = ++seq;
      try {
        const r = await api("/api/price/formula/try", { expr: S.expr, params: paramObj(), knobs: { ...S.knobs, learn: S.learn } });
        if (my !== seq) return;
        err.hidden = true; shown.replaceChildren(tex("P_g = " + r.latex, true)); drawEffect(r);
      } catch (e) {
        if (my !== seq) return;
        err.hidden = false; err.textContent = e.message; apply.disabled = true;
        if (editor.hidden) { editor.hidden = false; editBtn.textContent = "Close the editor"; }
      }
    }, 400);
  }
  shown.append(tex("P_g = " + F.latex, true));

  // --- variables dictionary, history, reference prices
  const dict = el("section", { class: "panel" }, el("h3", {}, el("span", {}, "Variables Dure holds"), el("span", { class: "muted" }, `values this week, ${F.week || ""}`)),
    table([{ h: "", f: v => tex(v.symbol) }, { h: "Type", f: v => el("code", {}, v.name) }, { h: "What it is", wrap: 1, f: v => el("span", {}, v.about, v.unit ? el("span", { class: "muted" }, ` (${v.unit})`) : null) },
      ...["A", "B", "C"].map(g => ({ h: gdot(g), num: 1, f: v => fmtVar(v.values[g], v.unit) }))], F.vars));
  const logBox = el("div", {});
  const drawLog = () => logBox.replaceChildren(table([{ h: "When", f: r => dayhm(r.at) }, { h: "Who", f: r => r.by }, { h: "Formula", wrap: 1, f: r => el("code", { class: "small" }, r.expr) },
    { h: "Why", wrap: 1, f: r => r.note }, { h: "", f: r => el("button", { class: "ghost small", onclick: () => { S.expr = r.expr; ta.value = r.expr; S.params = Object.entries(r.params || {}).map(([k, v]) => ({ k, v }));
      drawParams(); Object.assign(S.knobs, r.knobs || {}); S.learn = (r.knobs || {}).learn !== false; drawKnobs(); editor.hidden = false; changed(); } }, "Load") }],
    F.log, { empty: "No changes yet: Dure's standard formula has always been used." }));
  drawLog();
  const p = { date: el("input", { type: "date", required: true, value: ST.now.slice(0, 10) }), source: el("input", { required: true, maxlength: 80, placeholder: "e.g. exporter's posted price" }),
    price: el("input", { type: "number", step: "0.01", min: "0", required: true }) };
  const refs = panel("Market prices you know", "per kg, grade B: one more reading for the market level",
    el("form", { class: "form", onsubmit: (e) => { e.preventDefault(); act(() => api("/api/prices", { date: p.date.value, source: p.source.value.trim(), price: +p.price.value }), "Saved"); } },
      el("label", {}, "Date", p.date), el("label", {}, "Source", p.source), el("label", {}, "Price per kg", p.price), el("button", { class: "primary", type: "submit" }, "Add")),
    table([{ h: "Date", f: r => r.date }, { h: "Source", f: r => r.source }, { h: "Price", num: 1, f: r => money(r.price) }], prices, { max: 260 }));
  changed();
  return el("div", { class: "page fxs" }, head, el("div", { class: "grid2" }, weights, effects), dict,
    el("div", { class: "grid2" }, refs, panel("Changes to the formula", "newest first; load one to try it again", logBox)));
}
