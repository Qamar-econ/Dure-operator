// Dock: Alerts and Live messages as a floating panel that can be opened on every page, and pop-out windows
// (any tab, or the inbox) for a second monitor. Loaded after app.js: it uses el(), api(), railCards() and friends.
"use strict";
const WINKIND = new URLSearchParams(location.search).get("win");      // null | "page" | "inbox": this window was popped out
const DK_KEY = "dure-dock";
const DK = { open: false, view: "both", snap: "right", x: 0, y: 0, w: 400, h: 600, el: null, body: null, last: 0, busy: false, pop: null, drag: false };
const POP = {};                                                       // pop-out windows opened from here, by name
(function () { try { Object.assign(DK, JSON.parse(localStorage.getItem(DK_KEY) || "{}")); } catch (e) { } DK.el = DK.body = null; DK.busy = false; DK.drag = false; DK.pop = null; })();
const dkSave = () => { try { localStorage.setItem(DK_KEY, JSON.stringify({ open: DK.open, view: DK.view, snap: DK.snap, x: DK.x, y: DK.y, w: DK.w, h: DK.h })); } catch (e) { } };
const PAGE_LABEL = Object.fromEntries([["inbox", "Inbox"], ...NAV]);
const HEAD_H = () => { const t = document.querySelector("header.top"); return t ? Math.round(t.getBoundingClientRect().bottom) : 52; };

// ---------------------------------------------------------------- icons
function dkIcon(name) {
  const P = {
    bell: ["M5.5 8a4.5 4.5 0 019 0c0 4 1.5 5 1.5 5h-12s1.5-1 1.5-5z", "M8.4 16a1.7 1.7 0 003.2 0"],
    close: ["M5 5l10 10 M15 5L5 15"],
    out: ["M8 4.5H4.5v11h11V12", "M11.5 3.5h5v5", "M16.5 3.5l-7 7"],
    snapr: ["M3.5 4.5h13v11h-13z", "M12 4.5v11"],
    free: ["M3.5 6.5h9v8h-9z", "M7.5 6.5V4h9v8h-4"],
  }[name];
  const g = svg("svg", { viewBox: "0 0 20 20", width: 16, height: 16, "aria-hidden": "true", fill: "none", stroke: "currentColor", "stroke-width": 1.7, "stroke-linecap": "round", "stroke-linejoin": "round" });
  P.forEach(d => g.append(svg("path", { d })));
  return g;
}

// ---------------------------------------------------------------- pop-out windows
function urlFor(kind, route) { return location.pathname + "?win=" + kind + "#/" + route; }
// Open (or bring forward) a window of its own. sx, sy: where the pointer was let go, in screen coordinates, so the window
// lands where it was dropped, on whichever monitor that is.
function popWindow(kind, route, sx, sy, size) {
  const name = "dure-" + kind + "-" + route.split("/")[0];
  const old = POP[name];
  if (old && !old.closed) { try { old.focus(); return old; } catch (e) { } }
  // a page opens at the size of the window it came from (so it looks the same), but never larger than the screen
  const w = size ? size[0] : Math.max(900, Math.min(window.outerWidth || 1280, screen.availWidth - 40)), h = size ? size[1] : Math.max(640, Math.min(window.outerHeight || 860, screen.availHeight - 40));
  const left = Math.round(sx != null ? sx - w / 2 : (window.screenX || 0) + 70), top = Math.round(sy != null ? sy - 18 : (window.screenY || 0) + 50);
  const f = window.open(urlFor(kind, route), name, `popup=yes,width=${Math.round(w)},height=${Math.round(h)},left=${left},top=${top}`);
  if (!f) { toast("Your browser blocked the new window. Allow pop-ups for this site, then try again.", true); return null; }
  POP[name] = f;
  return f;
}
function popInbox(sx, sy) {
  const f = popWindow("inbox", "inbox", sx, sy, [440, Math.min(900, Math.max(620, screen.availHeight - 140))]);
  if (!f) return;
  DK.pop = f; dkClose(); dkPopState();
}
function dkPopState() {
  const live = !!(DK.pop && !DK.pop.closed);
  document.body.classList.toggle("dk-popped", live);
  if (!live) { DK.pop = null; clearInterval(DK.popT); DK.popT = null; return; }
  if (!DK.popT) DK.popT = setInterval(dkPopState, 1000);
}

// A small menu at the pointer (right-click on a tab, the panel title or the bell)
function ctxMenu(ev, items) {
  document.querySelectorAll(".ctxm").forEach(m => m.remove());
  const m = el("div", { class: "ctxm", role: "menu" }, items.map(([label, fn]) => el("button", { role: "menuitem", onclick: () => { m.remove(); fn(); } }, label)));
  document.body.append(m);
  m.style.left = Math.max(6, Math.min(ev.clientX, innerWidth - m.offsetWidth - 8)) + "px";
  m.style.top = Math.max(6, Math.min(ev.clientY, innerHeight - m.offsetHeight - 8)) + "px";
  const off = (e) => { if (e.type === "keydown" && e.key !== "Escape") return; if (e.type !== "keydown" && m.contains(e.target)) return; m.remove(); removeEventListener("pointerdown", off, true); removeEventListener("keydown", off, true); removeEventListener("blur", off); };
  setTimeout(() => { addEventListener("pointerdown", off, true); addEventListener("keydown", off, true); addEventListener("blur", off); }, 0);
  m.querySelector("button").focus();
}

// A drag that starts on `handle` and leaves the browser window (or, for tabs, is dropped below the bar) opens a window.
// onDrop(ev) runs when it ends over the window; the ghost says what releasing will do.
function dragOut(ev, { label, inside, dropped, moved, ended }) {
  if (ev.button !== 0) return;
  const sx = ev.clientX, sy = ev.clientY; let on = false, ghost = null, out = false;
  const move = (e) => {
    if (!on && Math.hypot(e.clientX - sx, e.clientY - sy) < 8) return;
    if (!on) { on = true; document.body.classList.add("dk-dragging"); ghost = el("div", { class: "dk-ghost" }); document.body.append(ghost); }
    out = e.clientX < 0 || e.clientY < 0 || e.clientX > innerWidth || e.clientY > innerHeight || (inside && inside(e) === false);
    ghost.textContent = out ? label : "";
    ghost.classList.toggle("on", out);
    ghost.style.left = e.clientX + 14 + "px"; ghost.style.top = e.clientY + 14 + "px";
    if (moved) moved(e, out);
  };
  const up = (e) => {
    removeEventListener("pointermove", move); removeEventListener("pointerup", up); removeEventListener("pointercancel", up);
    document.body.classList.remove("dk-dragging"); if (ghost) ghost.remove();
    if (!on) return;
    if (ended) ended(e, out);
    if (out && dropped) dropped(e);
    const stop = (c) => { c.stopPropagation(); c.preventDefault(); }; addEventListener("click", stop, { capture: true, once: true }); setTimeout(() => removeEventListener("click", stop, true), 60);
  };
  addEventListener("pointermove", move); addEventListener("pointerup", up); addEventListener("pointercancel", up);
}

// ---------------------------------------------------------------- the floating panel
function dkRect() {
  const W = innerWidth, top = HEAD_H() + 8, H = innerHeight - top - 12;
  DK.w = Math.max(320, Math.min(DK.w || 400, Math.min(W - 24, 760)));
  if (DK.snap) { DK.h = H; DK.y = top; DK.x = DK.snap === "right" ? W - DK.w - 12 : 12; }
  else {
    DK.h = Math.max(280, Math.min(DK.h || 600, innerHeight - 24));
    DK.x = Math.max(8, Math.min(DK.x, W - DK.w - 8)); DK.y = Math.max(8, Math.min(DK.y, innerHeight - Math.min(DK.h, 120) - 8));
    if (DK.y + DK.h > innerHeight - 8) DK.h = Math.max(280, innerHeight - 8 - DK.y);
  }
}
// a docked panel pushes the page aside instead of covering it; a free-floating one lies over it
function dkPush() {
  const on = DK.open && DK.el && !DK.el.hidden && DK.snap;
  document.body.classList.toggle("dk-push-r", !!on && DK.snap === "right");
  document.body.classList.toggle("dk-push-l", !!on && DK.snap === "left");
  document.body.style.setProperty("--dk-push", on ? DK.w + 24 + "px" : "0px");
}
function dkPlace() {
  if (!DK.el) return;
  dkRect(); dkPush();
  Object.assign(DK.el.style, { left: DK.x + "px", top: DK.y + "px", width: DK.w + "px", height: DK.h + "px" });
  DK.el.classList.toggle("snapped", !!DK.snap); DK.el.classList.toggle("snap-r", DK.snap === "right"); DK.el.classList.toggle("snap-l", DK.snap === "left");
  const b = DK.el.querySelector("[data-snap]"); if (b) { b.replaceChildren(dkIcon(DK.snap ? "free" : "snapr")); b.title = DK.snap ? "Make it a free-floating window" : "Dock it to the right edge"; }
}
function dkBuild() {
  const seg = (v, label) => el("button", { "data-v": v, role: "tab", onclick: () => dkView(v) }, label);
  const head = el("div", { class: "dk-h", title: "Drag to move. Drag past the edge of the window to open it in its own window.", oncontextmenu: (e) => { e.preventDefault(); ctxMenu(e, [["Open in its own window", () => popInbox()], ["Close", () => dkClose()]]); } },
    el("span", { class: "dk-t" }, "Inbox", el("span", { class: "count", id: "dk-n", hidden: true })),
    el("div", { class: "dk-seg", role: "tablist", "aria-label": "What to show" }, seg("both", "Both"), seg("alerts", "Alerts"), seg("feed", "Messages")),
    el("button", { class: "ghost iconbtn", "data-snap": "1", onclick: () => { DK.snap = DK.snap ? null : "right"; dkSave(); dkPlace(); } }),
    el("button", { class: "ghost iconbtn", title: "Open in its own window, for a second monitor", "aria-label": "Open in its own window", onclick: (e) => popInbox(e.screenX - 160, e.screenY + 40) }, dkIcon("out")),
    el("button", { class: "ghost iconbtn", title: "Close (I)", "aria-label": "Close the inbox panel", onclick: () => dkClose() }, dkIcon("close")));
  const body = el("div", { class: "dk-body", "data-view": DK.view });
  const root = el("aside", { class: "dk", role: "dialog", "aria-label": "Inbox: alerts and live messages" }, head, body,
    ["n", "s", "e", "w", "ne", "nw", "se", "sw"].map(d => el("i", { class: "rz rz-" + d, "data-d": d })));
  root.addEventListener("pointerdown", (e) => { const d = e.target.dataset && e.target.dataset.d; if (d) dkResize(e, d); });
  head.addEventListener("pointerdown", (e) => { if (e.target.closest("button")) return; dkMove(e); });
  // a left-handed layout is just a drag to the left edge; keep the panel on screen when the window changes size
  DK.el = root; DK.body = body;
  document.body.append(root); dkPlace(); dkView(DK.view, true);
  return root;
}
function dkView(v, quiet) {
  DK.view = v; const bd = DK.body || document.getElementById("dk-full"); if (bd) bd.dataset.view = v;
  document.querySelectorAll(".dk-seg button, .dkw-seg button").forEach(b => b.setAttribute("aria-selected", String(b.dataset.v === v)));
  if (!quiet) dkSave();
}
function dkOpen() {
  if (WINKIND) return;
  if (DK.pop && !DK.pop.closed) { DK.pop.focus(); return; }
  if (!DK.el) dkBuild(); else DK.el.hidden = false;
  DK.open = true; document.body.classList.add("dk-float"); dkSave(); dkPlace(); dkPush(); dkRefresh(true); dkBadge();
  DK.el.classList.add("in"); setTimeout(() => DK.el && DK.el.classList.remove("in"), 250);
}
function dkClose(quiet) {
  if (!DK.el) { DK.open = false; document.body.classList.remove("dk-float"); return; }
  DK.open = false; DK.el.hidden = true; document.body.classList.remove("dk-float"); if (!quiet) dkSave(); dkBadge(); dkPush();
}
function dkToggle() { if (DK.pop && !DK.pop.closed) { DK.pop.focus(); return; } DK.open ? dkClose() : dkOpen(); }
window.dockOpen = dkOpen;

function dkMove(ev) {
  if (ev.button !== 0) return;
  const ox = ev.clientX - DK.x, oy = ev.clientY - DK.y, W = () => innerWidth;
  let snapTo = null, prev = null;
  dragOut(ev, {
    label: "Release to open in its own window",
    moved: (e, out) => {
      if (!DK.snap || Math.abs(e.clientX - (DK.x + ox)) > 3) { DK.snap = null; }
      if (DK.snap) return;
      DK.x = e.clientX - ox; DK.y = e.clientY - oy;
      snapTo = e.clientX < 28 ? "left" : e.clientX > W() - 28 ? "right" : null;
      if (out) snapTo = null;
      if (!prev) { prev = el("div", { class: "dk-snap" }); document.body.append(prev); }
      prev.style.display = snapTo ? "block" : "none";
      if (snapTo) { const top = HEAD_H() + 8; Object.assign(prev.style, { left: (snapTo === "left" ? 12 : W() - DK.w - 12) + "px", top: top + "px", width: DK.w + "px", height: innerHeight - top - 12 + "px" }); }
      DK.el.classList.add("moving"); if (DK.snap === null) document.body.classList.remove("dk-push-r", "dk-push-l"); dkPlaceFree();
    },
    ended: (e, out) => { if (prev) prev.remove(); DK.el.classList.remove("moving"); if (!out && snapTo) DK.snap = snapTo; dkPlace(); dkSave(); },
    dropped: (e) => popInbox(e.screenX, e.screenY),
  });
}
function dkPlaceFree() { Object.assign(DK.el.style, { left: DK.x + "px", top: DK.y + "px" }); }
function dkResize(ev, d) {
  if (ev.button !== 0) return; ev.preventDefault(); ev.stopPropagation();
  if (DK.snap && !(DK.snap === "right" && d === "w") && !(DK.snap === "left" && d === "e")) return;
  const s = { x: ev.clientX, y: ev.clientY, X: DK.x, Y: DK.y, W: DK.w, H: DK.h }, MINW = 320, MINH = 280;
  DK.el.classList.add("moving");
  const mv = (e) => {
    const dx = e.clientX - s.x, dy = e.clientY - s.y;
    if (d.includes("e")) DK.w = Math.max(MINW, Math.min(s.W + dx, 760));
    if (d.includes("w")) { const w = Math.max(MINW, Math.min(s.W - dx, 760)); DK.x = s.X + (s.W - w); DK.w = w; }
    if (d.includes("s")) DK.h = Math.max(MINH, s.H + dy);
    if (d.includes("n")) { const h = Math.max(MINH, s.H - dy); DK.y = s.Y + (s.H - h); DK.h = h; }
    if (DK.snap) { DK.x = DK.snap === "right" ? innerWidth - DK.w - 12 : 12; document.body.style.setProperty("--dk-push", DK.w + 24 + "px"); }
    Object.assign(DK.el.style, { left: DK.x + "px", top: DK.y + "px", width: DK.w + "px", height: DK.h + "px" });
  };
  const up = () => { removeEventListener("pointermove", mv); removeEventListener("pointerup", up); DK.el.classList.remove("moving"); dkPlace(); dkSave(); };
  addEventListener("pointermove", mv); addEventListener("pointerup", up);
}

// ---------------------------------------------------------------- content: refreshed in place, so scroll and focus stay
async function dkRefresh(force) {
  const body = DK.body || document.getElementById("dk-full");
  if (!body || DK.busy || (document.hidden && !force)) return;
  if (!force && Date.now() - DK.last < 700) return;
  DK.busy = true;
  try {
    const o = await api("/api/inbox"), { alerts, feed } = await railCards(o);
    const tmp = el("div", {}, alerts, feed);
    if (body.children.length !== 2) body.replaceChildren(...tmp.children); else patchRailKids(body, tmp);
    const n = document.getElementById("dk-n"); if (n) { n.textContent = o.n_tasks; n.hidden = !o.n_tasks; }
    if (typeof feedDot === "function") feedDot();
  } catch (e) { if (!String(e.message).includes("sign in")) { /* the next tick tries again */ } }
  finally { DK.busy = false; DK.last = Date.now(); }
}
function dkBadge() {
  const b = document.getElementById("inboxbtn"); if (!b || !ST) return;
  const n = ST.tasks || 0, c = ST.critical || 0;
  b.classList.toggle("on", DK.open || !!(DK.pop && !DK.pop.closed));
  b.classList.toggle("crit", c > 0);
  const k = b.querySelector(".k"); k.hidden = !n && !c; k.textContent = n || "!";
  b.title = (n ? `${n} decision${n > 1 ? "s" : ""} waiting. ` : "") + "Alerts and Live messages (I)";
}
function dkTitle() {
  const label = PAGE_LABEL[ROUTE && ROUTE[0]] || "Overview";
  document.title = `${ST && ST.tasks ? `(${ST.tasks}) ` : ""}Dure · ${label}`;
}
function dkSync() { dkBadge(); dkTitle(); if (DK.open || WINKIND === "inbox") dkRefresh(); }

// ---------------------------------------------------------------- wiring
function dkInit() {
  document.body.classList.toggle("win", !!WINKIND); document.body.classList.toggle("win-" + (WINKIND || "none"), !!WINKIND);
  // the bell: opens the panel on any page
  if (!WINKIND || WINKIND === "page") {
    const bell = el("button", { id: "inboxbtn", class: "ghost iconbtn bell", "aria-label": "Alerts and Live messages", onclick: dkToggle,
      oncontextmenu: (e) => { e.preventDefault(); ctxMenu(e, [["Open the inbox panel", dkOpen], ["Open in its own window", () => popInbox()]]); } },
      dkIcon("bell"), el("span", { class: "k", hidden: true }));
    document.getElementById("help").before(bell);
  }
  // tabs: right-click for a menu, drag them down (or out of the window) to open them in a window of their own
  const nav = document.getElementById("nav");
  nav.title = "Drag a tab down or out of the window, or right-click it, to open it in its own window";
  nav.addEventListener("dragstart", (e) => e.preventDefault());
  nav.addEventListener("contextmenu", (e) => {
    const a = e.target.closest("a"); if (!a) return; e.preventDefault();
    const route = a.getAttribute("href").replace(/^#\//, "");
    ctxMenu(e, [[`Open ${a.firstChild.textContent} in a new window`, () => popWindow("page", route, e.screenX, e.screenY)],
      [`Open in a new tab`, () => window.open(location.pathname + "#/" + route, "_blank")]]);
  });
  nav.addEventListener("pointerdown", (e) => {
    const a = e.target.closest("a"); if (!a) return;
    const route = a.getAttribute("href").replace(/^#\//, ""), name = a.firstChild.textContent;
    dragOut(e, { label: `Release to open ${name} in its own window`, inside: (m) => m.clientY > HEAD_H() + 36 ? false : true,
      dropped: (m) => popWindow("page", route, m.screenX, m.screenY) });
  });
  if (WINKIND === "inbox") document.body.classList.add("win-inbox");
  // I: open or close the panel (not while typing)
  addEventListener("keydown", (e) => {
    if (e.key.toLowerCase() !== "i" || e.ctrlKey || e.metaKey || e.altKey || WINKIND === "inbox") return;
    const t = e.target; if (t && (t.isContentEditable || ["INPUT", "SELECT", "TEXTAREA"].includes(t.tagName))) return;
    e.preventDefault(); dkToggle();
  });
  addEventListener("resize", () => { if (DK.el && DK.open) dkPlace(); });
  setInterval(() => { if (DK.open || WINKIND === "inbox") dkRefresh(); }, 2500);
  if (DK.open && !WINKIND) { DK.open = false; dkOpen(); }
  dkSync();
}

// the hooks into app.js: after each state load the bell, the title and the open panel follow
(function () {
  const ls = loadState;
  loadState = async function () { const r = await ls.apply(this, arguments); try { dkSync(); } catch (e) { } return r; };
  const st = startApp;
  startApp = async function () { if (WINKIND === "inbox" && !location.hash.startsWith("#/inbox")) location.hash = "#/inbox"; await st.apply(this, arguments); dkInit(); };
  const rf = refresh;
  refresh = async function () { if (ROUTE[0] === "inbox") return loadState().catch(() => { }); return rf.apply(this, arguments); };
})();

// the inbox window: the same two cards, filling a window of their own
PAGES.inbox = async function () {
  const seg = (v, label) => el("button", { "data-v": v, role: "tab", onclick: () => dkView(v) }, label);
  const page = el("div", { class: "dkw" },
    el("div", { class: "dkw-bar" }, el("span", { class: "dk-t" }, "Inbox", el("span", { class: "count", id: "dk-n", hidden: true })),
      el("div", { class: "dk-seg dkw-seg", role: "tablist", "aria-label": "What to show" }, seg("both", "Both"), seg("alerts", "Alerts"), seg("feed", "Messages"))),
    el("div", { class: "dk-body", id: "dk-full", "data-view": DK.view }));
  requestAnimationFrame(() => { dkView(DK.view, true); const b = document.getElementById("dk-full"); if (b && !b.children.length) dkRefresh(true); });
  return page;
};
