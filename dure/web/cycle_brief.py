"""The cycle brief: one A4 page an analyst would write after each cycle.

Rules compute every number and draft every sentence; the checker drops a sentence whose numbers are not the
facts it cites. When an operator brain model is loaded, it may rewrite the opening summary in plainer words,
and that text is kept only if it passes the same number check. Briefs are stored per cycle (flags 'brief:<label>')
so earlier cycles can be reopened exactly as they were written.
"""
from __future__ import annotations

import io
import json

from . import registry
from .registry import check, product_name

SOLD = {"sold, awaiting pickup", "picked up", "checked", "paid"}
LOOKBACK = 4          # cycles in the trend baseline
SHOWN = 8             # cycles in the charts


def _cycles(m) -> list[str]:
    mk = registry.market(m)
    return sorted({r["week"] for r in mk if r["pool_price"]})


def _agg(tr: list[dict], mk: list[dict], w: str) -> dict:
    t = [r for r in tr if r["week"] == w]
    s = [r for r in t if r["status"] in SOLD]
    kg_sold = sum((r["final_kg"] or r["kg"] or 0) for r in s)
    paid = [r for r in s if r["amount"]]
    kg_paid = sum((r["final_kg"] or r["kg"] or 0) for r in paid)
    mrows = [r for r in mk if r["week"] == w and r["pool_price"] and not r["product"].startswith("contract-")]
    fair = [(r["pool_price"], r["reference"], r["sold_kg"] or 0) for r in mrows if r["reference"]]
    fk = sum(k for *_, k in fair)
    gap = round(100 * sum((p / f - 1) * k for p, f, k in fair) / fk, 1) if fk else None
    both = [r for r in t if r["grade_matched"]]
    grades = {g: sum(1 for r in s if r["final_grade"] == g) for g in "ABC"}
    return {"week": w, "offers": len(t), "kg_offered": round(sum(r["kg"] or 0 for r in t)), "sales": len(s),
            "kg_sold": round(kg_sold), "match": round(100 * len(s) / len(t)) if t else None,
            "price": round(sum(r["amount"] for r in paid) / kg_paid, 2) if kg_paid else
            (round(sum(r["pool_price"] * (r["sold_kg"] or 0) for r in mrows) / max(1, sum(r["sold_kg"] or 0 for r in mrows)), 2) if mrows else None),
            "farmers": len({r["farmer"] for r in s}), "gap": gap,
            "bidders": round(sum(r["bidders"] for r in mrows) / len(mrows), 1) if mrows else None,
            "single": sum(1 for r in mrows if (r["bidders"] or 0) <= 1),
            "photo": round(100 * sum(1 for r in both if r["grade_matched"] == "yes") / len(both)) if both else None,
            "gC": round(100 * grades["C"] / sum(grades.values())) if sum(grades.values()) else None,
            "unsold_high": sum(1 for r in t if r["status"] in ("no buyer", "sat out") and r["ask"] and r["price"] and r["ask"] > r["price"]),
            "unsold": len(t) - len(s)}


def _avg(rows, k):
    v = [r[k] for r in rows if r.get(k) is not None]
    return round(sum(v) / len(v), 2) if v else None


def build(m, label: str | None = None, llm=None) -> dict | None:
    cyc = _cycles(m)
    if not cyc:
        return None
    label = label if label in cyc else cyc[-1]
    i = cyc.index(label)
    tr, mk = registry.trades(m), registry.market(m)
    hist = [_agg(tr, mk, w) for w in cyc[max(0, i - SHOWN + 1): i + 1]]
    cur, base_rows = hist[-1], hist[-1 - LOOKBACK:-1]
    base = {k: _avg(base_rows, k) for k in ("kg_sold", "price", "match", "gap", "photo", "bidders", "gC")} if base_rows else {}
    out = {"label": label, "date": m.now.strftime("%d %B %Y"), "crop": m.s.crop, "market": m.s.market_name,
           "cycles": cyc, "n_base": len(base_rows), "author": "rules", "checks": 0, "dropped": 0}

    def say(lst, text, nums):
        if check(text, nums):
            lst.append(text)
            out["checks"] += len([n for n in nums if n is not None])
        else:
            out["dropped"] += 1

    def delta(k, pct=True):
        a, b = cur.get(k), base.get(k)
        if a is None or b is None:
            return None
        return round(100 * (a / b - 1)) if pct and b else round(a - b, 1)

    # headline numbers (each with its change against the recent average)
    money = lambda v: f"${v:,.2f}" if v is not None else "-"
    out["kpis"] = [
        {"k": "Sold", "v": f"{cur['kg_sold']:,} kg", "d": delta("kg_sold"), "unit": "%", "good": 1},
        {"k": "Farmers' price", "v": money(cur["price"]) + "/kg" if cur["price"] else "-", "d": delta("price"), "unit": "%", "good": 1},
        {"k": "Offers sold", "v": f"{cur['match']}%" if cur["match"] is not None else "-", "d": delta("match", False), "unit": " pts", "good": 1},
        {"k": "vs fair price", "v": f"{cur['gap']:+.1f}%" if cur["gap"] is not None else "-", "d": delta("gap", False), "unit": " pts", "good": 1},
    ]
    out["history"] = hist
    # prices per product for the chart
    out["prices"] = [{"week": r["week"], "product": r["product"], "price": r["pool_price"], "fair": r["reference"]}
                     for r in mk if r["week"] in {h["week"] for h in hist} and r["pool_price"] and not r["product"].startswith("contract-")]

    prods = []
    for r in [x for x in mk if x["week"] == label and x["pool_price"]]:
        prev = next((x for x in reversed(mk) if x["product"] == r["product"] and x["week"] < label and x["pool_price"]), None)
        prods.append({"product": product_name(r["product"]), "supply": r["supply_kg"], "sold": r["sold_kg"], "bidders": r["bidders"],
                      "opening": r["opening"], "price": r["pool_price"], "fair": r["reference"],
                      "prev": prev["pool_price"] if prev else None})
    out["products"] = prods

    # 1. summary
    s = []
    lead = f"{label}: {cur['farmers']} farmers sold {cur['kg_sold']:,} kg of {m.s.crop} at an average {money(cur['price'])}/kg"
    nums = [cur["farmers"], cur["kg_sold"], cur["price"]]
    if cur["gap"] is not None:
        lead += f", {abs(cur['gap'])}% {'above' if cur['gap'] >= 0 else 'below'} the fair price"
        nums.append(abs(cur["gap"]))
    say(s, lead + ".", nums)
    dk, dp = delta("kg_sold"), delta("price")
    if base_rows and dk is not None:
        say(s, f"Volume was {'up' if dk >= 0 else 'down'} {abs(dk)}% on the average of the last {len(base_rows)} cycles"
               + (f" and the price {'up' if dp >= 0 else 'down'} {abs(dp)}%." if dp is not None else "."),
            [abs(dk), len(base_rows)] + ([abs(dp)] if dp is not None else []))
    if cur["match"] is not None:
        say(s, f"{cur['match']}% of offers found a buyer ({cur['sales']} of {cur['offers']}).", [cur["match"], cur["sales"], cur["offers"]])
    out["summary"] = s

    # 2. what changed (largest moves first)
    ch = []
    moves = []
    if base_rows:
        for k, name, unit, thr in (("bidders", "Bidders per product", "", 0.8), ("photo", "Photo grade matching the hand check", "%", 8),
                                   ("gC", "Share of grade C at intake", "%", 6), ("match", "Offers sold", "%", 5), ("unsold", "Offers not sold", "", 3)):
            a, b = cur.get(k), base.get(k)
            if a is not None and b is not None and abs(a - b) >= thr:
                moves.append((abs(a - b) / max(thr, 1e-9), k, f"{name}: {a}{unit}, against {b}{unit} on average before.", [a, b]))
    for _, _, t, n in sorted(moves, reverse=True)[:3]:
        say(ch, t, n)
    if base_rows and not ch:
        k = max(("kg_sold", "price"), key=lambda k: abs(delta(k) or 0))
        d = delta(k)
        if d:
            what = "Volume sold" if k == "kg_sold" else "The farmers' price"
            say(ch, f"{what} moved most: {'up' if d > 0 else 'down'} {abs(d)}% on the recent average. Other measures held steady.", [abs(d)])
    if not ch:
        ch.append("No measure moved far from its recent average." if base_rows else "First cycle: the trend starts next time.")
    out["changed"] = ch

    # 3. field signals: the village findings, strongest first (reports, never a diagnosis)
    vill = [v for v in registry.villages(m) if v["week"] <= label]
    weeks = sorted({v["week"] for v in vill})
    fs, F = [], []
    if weeks:
        F = registry._findings(vill, weeks, {"checked": label, "offers": label, "photos": label, "both_n": label})
        for f in [f for f in F if f["score"] >= 6][:3]:
            say(fs, f["text"], f["nums"])
    out["signals"] = fs or ["No village stood out against the others or its own start."]

    # 4. recommendations: questions for people to decide, at most three
    rec = []
    if cur["single"]:
        say(rec, f"Invite more buyers: {cur['single']} product(s) had a single bidder.", [cur["single"]])
    if cur["unsold_high"]:
        say(rec, f"Text the {cur['unsold_high']} farmer(s) whose minimum was above the price; the market range is now known.", [cur["unsold_high"]])
    if cur["gap"] is not None and cur["gap"] < -3:
        say(rec, f"Prices ran {abs(cur['gap'])}% under the fair price: check the opening price and buyer turnout before the next auction.", [abs(cur["gap"])])
    if cur["photo"] is not None and cur["photo"] < 70:
        say(rec, f"Photo grades matched the hand check {cur['photo']}% of the time: collect labelled photos to improve the grader.", [cur["photo"]])
    if weeks and any(f["metric"] == "grade_C_pct" and f["worse"] for f in
                     [f for f in F if f["score"] >= 6][:3]):
        rec.append("Ask extension staff to visit the village flagged for grade C lots. Dure reports; it does not diagnose.")
    out["recommend"] = rec[:3] or ["Keep the current settings for the next cycle."]

    # AI: may rewrite the summary in plainer words; kept only if every number is one of the facts
    if llm is not None and getattr(llm, "available", False):
        try:
            facts = [n for n in nums] + [abs(dk) if dk is not None else None, abs(dp) if dp is not None else None,
                                         len(base_rows), cur["match"], cur["sales"], cur["offers"]]
            res = llm.json("You are a market analyst. Rewrite the facts as two short plain sentences for an agriculture ministry. "
                           "Use only the numbers given; do not add any.", "FACTS: " + " ".join(s),
                           {"type": "object", "properties": {"summary": {"type": "string"}}, "required": ["summary"]}, max_tokens=160)
            txt = " ".join(str((res or {}).get("summary", "")).split())[:400]
            if txt and check(txt, facts):
                out["summary"], out["author"] = [txt], "rules + AI"
        except Exception:
            pass
    return out


def stored(m, label: str) -> dict | None:
    return m.db.flag(f"brief:{label}")


def ensure(m, llm=None) -> list[str]:
    """Write the brief of every finished cycle that has none yet. A cycle's brief is fixed once written."""
    cyc = _cycles(m)
    done = {r["key"][6:] for r in m.db.q("SELECT key FROM flags WHERE key LIKE 'brief:%'")}
    closed = {r["label"] for r in m.db.q("SELECT label FROM weeks WHERE phase='closed'")}
    for w in cyc:
        if w not in done and w in closed:
            b = build(m, w, llm)
            if b:
                m.db.set_flag(f"brief:{w}", b, m.nows())
    return cyc


def index(m) -> list[dict]:
    out = []
    for r in m.db.q("SELECT key, value FROM flags WHERE key LIKE 'brief:%' ORDER BY key DESC"):
        b = json.loads(r["value"])
        k = {x["k"]: x for x in b["kpis"]}
        out.append({"label": b["label"], "date": b["date"], "headline": (b["summary"] or [""])[0], "kg": k["Sold"]["v"],
                    "price": k["Farmers' price"]["v"]})
    return out


# ------------------------------------------------------------------ PDF (A4, one page, in Dure's own look)
# The operator's palette and type: navy ink, warm parchment gold, grade colours, white cards on a pale page.
PAL = {"bg": "#f4f6fa", "paper": "#ffffff", "ink": "#14233f", "ink2": "#3f4c63", "muted": "#6a7488", "line": "#dfe4ec",
       "line2": "#eef1f6", "navy": "#1d3461", "navy2": "#e6ecf6", "gold": "#d9a73e", "gold2": "#f8edd2", "bean": "#6b4226",
       "cherry": "#a8452a", "cherry2": "#f8e6de", "green": "#4e8b5c", "green2": "#e2ede2",
       "A": "#4e8b5c", "B": "#d9a73e", "C": "#8e5a3c", "mix": "#1d3461"}
_FONTS = False


def _fonts():
    global _FONTS
    if _FONTS:
        return
    from pathlib import Path
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    d = Path(__file__).parent / "fonts"
    for name, f in (("DS", "DureSans-Regular.ttf"), ("DS-Semi", "DureSans-SemiBold.ttf"), ("DS-Bold", "DureSans-Bold.ttf"),
                    ("DSerif", "DureSerif-Bold.ttf")):
        pdfmetrics.registerFont(TTFont(name, str(d / f)))
    _FONTS = True


def _pcol(name: str) -> str:
    if name.startswith("grade "):
        return PAL.get(name[-1], PAL["muted"])
    if name.startswith("fixed"):
        return PAL.get(name[-1], PAL["muted"])
    return PAL["mix"]


def pdf(b: dict) -> bytes:
    from reportlab.lib.colors import HexColor as C
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas
    from reportlab.platypus import Paragraph
    _fonts()
    W, H = A4
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setTitle(f"Dure cycle brief {b['label']}")
    c.setAuthor("Dure")
    M, G = 12 * mm, 3.2 * mm                       # page margin, gap between cards
    X0, X1 = M, W - M

    def card(x, y, w, h, fill=PAL["paper"], stroke=PAL["line"]):
        c.setFillColor(C(fill)); c.setStrokeColor(C(stroke)); c.setLineWidth(0.6)
        c.roundRect(x, y, w, h, 7, stroke=1, fill=1)

    def label(x, y, t, col=PAL["muted"], size=6.8):
        c.setFillColor(C(col)); c.setFont("DS-Semi", size); c.drawString(x, y, t.upper())

    def esc(t):
        return t.replace("&", "&amp;").replace("<", "&lt;")

    def para(t, style, x, ytop, w):
        p = Paragraph(t, style); _, h = p.wrap(w, 400 * mm); p.drawOn(c, x, ytop - h); return h

    # page and header band (the operator's top bar: navy, the serif wordmark and the bean)
    c.setFillColor(C(PAL["bg"])); c.rect(0, 0, W, H, stroke=0, fill=1)
    hb = 22 * mm
    c.setFillColor(C(PAL["navy"])); c.rect(0, H - hb, W, hb, stroke=0, fill=1)
    c.setFillColor(C("#ffffff")); c.setFont("DSerif", 25); c.drawString(X0, H - 15 * mm, "Dure")
    bx = X0 + c.stringWidth("Dure", "DSerif", 25) + 3.6
    c.saveState(); c.translate(bx, H - 13.4 * mm); c.rotate(-28); k = 0.27      # the wordmark's coffee bean, as in the app
    c.setFillColor(C(PAL["bean"])); c.ellipse(-11.5 * k, -15 * k, 11.5 * k, 15 * k, stroke=0, fill=1)
    c.setFillColor(C("#8F5E38")); c.setFillAlpha(.55); c.ellipse((-3.6 - 4) * k, (4.5 - 6.4) * k, (-3.6 + 4) * k, (4.5 + 6.4) * k, stroke=0, fill=1)
    c.setFillAlpha(1); c.setStrokeColor(C("#2B180C")); c.setLineWidth(2.3 * k); c.setLineCap(1)
    pth = c.beginPath(); pth.moveTo(0.6 * k, 13.6 * k)
    pth.curveTo(-5.2 * k, 7.4 * k, 5.2 * k, 1.6 * k, 0, -4 * k); pth.curveTo(-4.2 * k, -8.4 * k, 1.2 * k, -11.2 * k, 0.2 * k, -13.8 * k)
    c.drawPath(pth, stroke=1, fill=0); c.restoreState()
    c.setFont("DS-Semi", 13); c.drawRightString(X1, H - 11.5 * mm, f"Cycle brief · {b['label']}")
    c.setFillColor(C("#c9d4e6")); c.setFont("DS", 8)
    c.drawRightString(X1, H - 16.5 * mm, f"{b['market']} · {b['crop'].capitalize()} · {b['date']}")
    y = H - hb - G

    # KPI tiles
    kh, kw = 21 * mm, (X1 - X0 - 3 * G) / 4
    for i, k in enumerate(b["kpis"]):
        x = X0 + i * (kw + G)
        card(x, y - kh, kw, kh)
        label(x + 4 * mm, y - 5.5 * mm, k["k"])
        c.setFillColor(C(PAL["ink"])); c.setFont("DS-Bold", 17); c.drawString(x + 4 * mm, y - 12.8 * mm, k["v"])
        if k["d"] is not None:
            up = k["d"] >= 0
            good = up == bool(k["good"])
            txt = f"{abs(k['d'])}{'%' if k['unit'] == '%' else ' pts'}"
            c.setFont("DS-Semi", 7); tw = c.stringWidth(txt, "DS-Semi", 7) + 7.5 * mm
            c.setFillColor(C(PAL["green2"] if good else PAL["cherry2"])); c.roundRect(x + 4 * mm, y - 18.3 * mm, tw, 4.4 * mm, 2.2 * mm, stroke=0, fill=1)
            c.setFillColor(C(PAL["green"] if good else PAL["cherry"]))
            tx, ty = x + 6.4 * mm, y - 16.1 * mm                      # a small arrow, drawn (the font has none)
            tri = c.beginPath()
            if up:
                tri.moveTo(tx - 1.9, ty - 1.4); tri.lineTo(tx + 1.9, ty - 1.4); tri.lineTo(tx, ty + 1.6)
            else:
                tri.moveTo(tx - 1.9, ty + 1.4); tri.lineTo(tx + 1.9, ty + 1.4); tri.lineTo(tx, ty - 1.6)
            tri.close(); c.drawPath(tri, stroke=0, fill=1)
            c.drawString(x + 8.2 * mm, y - 17.1 * mm, txt)
            c.setFillColor(C(PAL["muted"])); c.setFont("DS", 6.6); c.drawString(x + 4 * mm + tw + 2, y - 17.1 * mm, f"vs last {b['n_base']}")
    y -= kh + G

    # summary
    body = ParagraphStyle("b", fontName="DS", fontSize=9, leading=12.6, textColor=C(PAL["ink2"]))
    lead = ParagraphStyle("l", fontName="DS", fontSize=11, leading=15.4, textColor=C(PAL["ink"]))
    w = X1 - X0 - 10 * mm
    p = Paragraph(" ".join(esc(t) for t in b["summary"]), lead); _, ph = p.wrap(w, 200 * mm)
    sh = ph + 13 * mm
    card(X0, y - sh, X1 - X0, sh)
    c.setFillColor(C(PAL["gold"])); c.roundRect(X0, y - sh, 2.2, sh, 1.1, stroke=0, fill=1)
    label(X0 + 5 * mm, y - 5.8 * mm, "Summary")
    tag = f"Written by {b['author']} · {b['checks']} numbers checked"
    c.setFont("DS", 6.8); c.setFillColor(C(PAL["muted"])); c.drawRightString(X1 - 5 * mm, y - 5.8 * mm, tag)
    p.drawOn(c, X0 + 5 * mm, y - 8.5 * mm - ph)
    y -= sh + G

    # charts
    hist = b["history"]
    weeks = [h["week"] for h in hist]
    ch = 58 * mm
    cw = (X1 - X0 - G) / 2

    def axes(x, yb, w, h, lo, hi, fmt, n=4):
        c.setFont("DS", 6.4)
        for j in range(n + 1):
            v = lo + (hi - lo) * j / n
            yy = yb + h * j / n
            c.setStrokeColor(C(PAL["line2"] if j else PAL["line"])); c.setLineWidth(0.6); c.line(x, yy, x + w, yy)
            c.setFillColor(C(PAL["muted"])); c.drawRightString(x - 2, yy - 2, fmt(v))

    def xlabels(xs, yb):
        c.setFont("DS", 6.6); c.setFillColor(C(PAL["muted"]))
        for xx, wk in zip(xs, weeks):
            c.drawCentredString(xx, yb - 9, wk)

    # 1: price per product, lines with end labels; fair price dashed
    x, yt = X0, y
    card(x, yt - ch, cw, ch)
    label(x + 5 * mm, yt - 5.8 * mm, "Price farmers were paid, $/kg")
    px, pyb, pw, phh = x + 13 * mm, yt - ch + 11 * mm, cw - 32 * mm, ch - 22 * mm
    series = {}
    for r in b["prices"]:
        series.setdefault(product_name(r["product"]), {})[r["week"]] = r["price"]
    fair = {}
    for r in b["prices"]:
        if r["fair"]:
            fair.setdefault(r["week"], []).append(r["fair"])
    fair = {k: sum(v) / len(v) for k, v in fair.items()}
    vals = [v for sr in series.values() for v in sr.values()] + list(fair.values())
    if vals and weeks:
        lo, hi = min(vals), max(vals)
        pad = max(0.05, (hi - lo) * 0.15); lo, hi = lo - pad, hi + pad
        step = 0.1 if hi - lo < 0.8 else 0.25
        import math
        lo, hi = math.floor(lo / step) * step, math.ceil(hi / step) * step
        n = max(2, min(5, round((hi - lo) / step)))
        axes(px, pyb, pw, phh, lo, hi, lambda v: f"{v:.2f}", n)
        X = lambda i: px + (pw * (i / (len(weeks) - 1)) if len(weeks) > 1 else pw / 2)
        Y = lambda v: pyb + phh * (v - lo) / (hi - lo)
        xlabels([X(i) for i in range(len(weeks))], pyb)
        ends = []

        def line(pts, col, dash=None, width=1.6, name=None):
            if not pts:
                return
            c.setStrokeColor(C(col)); c.setLineWidth(width); c.setDash(*(dash or ()))
            pth = c.beginPath(); pth.moveTo(*pts[0])
            for q in pts[1:]:
                pth.lineTo(*q)
            c.drawPath(pth, stroke=1, fill=0); c.setDash()
            if not dash:
                c.setFillColor(C(PAL["paper"])); c.setStrokeColor(C(col)); c.setLineWidth(1.1)
                for q in pts:
                    c.circle(q[0], q[1], 1.5, stroke=1, fill=1)
            if name:
                ends.append([pts[-1][1], name, col])

        fpts = [(X(i), Y(fair[wk])) for i, wk in enumerate(weeks) if wk in fair]
        line(fpts, "#9aa5b8", (2.2, 1.8), 1.1, "fair")
        order = sorted(series, key=lambda k: (not k.startswith("grade"), k))
        for name in order:
            pts = [(X(i), Y(series[name][wk])) for i, wk in enumerate(weeks) if wk in series[name]]
            line(pts, _pcol(name), None, 1.7 if name.startswith("grade") or name == "mixed lot" else 1.0,
                 name.replace("grade ", "").replace("fixed buyers ", "fixed ").replace("mixed lot", "mixed"))
        ends.sort()
        for j in range(1, len(ends)):                       # keep end labels apart
            ends[j][0] = max(ends[j][0], ends[j - 1][0] + 7.5)
        c.setFont("DS-Semi", 6.8)
        for yy, name, col in ends:
            c.setFillColor(C(col)); c.drawString(px + pw + 4, yy - 2.2, name)
    # 2: offered and sold, rounded bars, the sold share on top
    x = X0 + cw + G
    card(x, yt - ch, cw, ch)
    label(x + 5 * mm, yt - 5.8 * mm, "Offered and sold, kg")
    c.setFont("DS", 6.6)
    lx = x + cw - 5 * mm
    for name, col in (("sold", PAL["navy"]), ("offered", "#c7d2e3")):
        tw = c.stringWidth(name, "DS", 6.6); lx -= tw
        c.setFillColor(C(PAL["muted"])); c.drawString(lx, yt - 5.8 * mm, name)
        lx -= 8; c.setFillColor(C(col)); c.roundRect(lx, yt - 5.8 * mm - 0.3, 5.5, 5.5, 1.2, stroke=0, fill=1); lx -= 7
    bx0, byb, bw, bh = x + 13 * mm, yt - ch + 11 * mm, cw - 18 * mm, ch - 24 * mm
    top = max([h["kg_offered"] for h in hist] + [1])
    import math
    stepk = 10 ** math.floor(math.log10(top)); stepk = stepk / 2 if top / stepk < 4 else stepk
    hi = math.ceil(top / stepk) * stepk
    axes(bx0, byb, bw, bh, 0, hi, lambda v: f"{v / 1000:.1f}t" if v >= 1000 else f"{v:.0f}", max(2, min(5, round(hi / stepk))))
    slot = bw / max(1, len(hist)); bwid = min(9 * mm, slot * 0.34)
    xs = []
    for i, h in enumerate(hist):
        cx = bx0 + slot * (i + 0.5); xs.append(cx)
        for j, (v, col) in enumerate(((h["kg_offered"], "#c7d2e3"), (h["kg_sold"], PAL["navy"]))):
            hh = bh * v / hi
            bx = cx - bwid - 0.6 + j * (bwid + 1.2)
            c.setFillColor(C(col)); c.roundRect(bx, byb, bwid, max(0.5, hh), min(2.2, hh / 2), stroke=0, fill=1)
            if hh > 4: c.rect(bx, byb, bwid, min(hh, 2.2), stroke=0, fill=1)   # square feet on the baseline
        if h["match"] is not None:
            c.setFont("DS-Semi", 6.6); c.setFillColor(C(PAL["ink2"]))
            c.drawCentredString(cx, byb + bh * h["kg_offered"] / hi + 3, f"{h['match']}%")
    xlabels(xs, byb)
    y -= ch + G

    # three short columns: what changed, field signals, recommended
    cw3 = (X1 - X0 - 2 * G) / 3
    item = ParagraphStyle("i", fontName="DS", fontSize=8.2, leading=11, textColor=C(PAL["ink2"]))
    cols = (("What changed", b["changed"], None), ("Field signals", b["signals"], None), ("Recommended", b["recommend"], PAL["gold"]))
    paras = [[Paragraph(esc(t), item) for t in items] for _, items, _ in cols]
    hts = [sum(pp.wrap(cw3 - 12 * mm, 300 * mm)[1] + 3.2 for pp in ps) for ps in paras]
    th = max(hts) + 12 * mm
    for j, ((title, _, accent), ps) in enumerate(zip(cols, paras)):
        x = X0 + j * (cw3 + G)
        card(x, y - th, cw3, th, PAL["gold2"] if accent else PAL["paper"], "#ecd9ad" if accent else PAL["line"])
        label(x + 5 * mm, y - 5.8 * mm, title, PAL["bean"] if accent else PAL["muted"])
        yy = y - 9 * mm
        for pp in ps:
            _, hh = pp.wrap(cw3 - 12 * mm, 300 * mm)
            c.setFillColor(C(accent or PAL["navy"])); c.circle(x + 6 * mm, yy - 3.6, 1.3, stroke=0, fill=1)
            pp.drawOn(c, x + 8.5 * mm, yy - hh); yy -= hh + 3.2
    y -= th + G

    # tables: this cycle by product, recent cycles
    m2 = lambda v: f"${v:.2f}" if v else "–"
    tabs = []
    if b.get("products"):
        tabs.append(("This cycle by product", ["Product", "Offered", "Sold", "Bidders", "Opening", "Price", "Fair", "Last time"],
                     [[p["product"], f"{p['supply']:,}", f"{p['sold']:,}", "fixed" if p["product"].startswith("fixed") else str(p["bidders"]),
                       m2(p["opening"]), m2(p["price"]), m2(p["fair"]), m2(p["prev"])] for p in b["products"]], 0.22))
    tabs.append(("Recent cycles", ["Cycle", "Offers", "Offered kg", "Sold kg", "Sold", "Farmers", "Price", "vs fair", "Grade C"],
                 [[h["week"], str(h["offers"]), f"{h['kg_offered']:,}", f"{h['kg_sold']:,}", f"{h['match']}%" if h["match"] is not None else "–",
                   str(h["farmers"]), m2(h["price"]), f"{h['gap']:+.1f}%" if h["gap"] is not None else "–", f"{h['gC']}%" if h["gC"] is not None else "–"]
                  for h in reversed(hist[-5:])], 0.12))
    foot = 14 * mm
    for title, head, rows, firstw in tabs:
        rh = 5.3 * mm
        h = 10.5 * mm + rh * (len(rows) + 1)
        if y - h < foot:
            rows = rows[:max(0, int((y - foot - 10.5 * mm) / rh) - 1)]
            if not rows:
                continue
            h = 10.5 * mm + rh * (len(rows) + 1)
        card(X0, y - h, X1 - X0, h)
        label(X0 + 5 * mm, y - 5.8 * mm, title)
        tx0, tw = X0 + 5 * mm, X1 - X0 - 10 * mm
        fw = tw * firstw; ow = (tw - fw) / (len(head) - 1)
        colx = [tx0] + [tx0 + fw + ow * (k + 1) for k in range(len(head) - 1)]     # right edges after the first
        yy = y - 11.5 * mm
        c.setFont("DS-Semi", 6.6); c.setFillColor(C(PAL["muted"]))
        c.drawString(tx0, yy, head[0])
        for k, t in enumerate(head[1:], 1):
            c.drawRightString(colx[k], yy, t)
        c.setStrokeColor(C(PAL["line"])); c.setLineWidth(0.6); c.line(tx0, yy - 2, tx0 + tw, yy - 2)
        for r in rows:
            yy -= rh
            first = r[0]
            if first.startswith(("grade", "fixed", "mixed")):
                c.setFillColor(C(_pcol(first))); c.circle(tx0 + 1.6, yy + 2.3, 1.7, stroke=0, fill=1)
                c.setFillColor(C(PAL["ink"])); c.setFont("DS", 7.8); c.drawString(tx0 + 5.5, yy, first)
            else:
                c.setFillColor(C(PAL["ink"])); c.setFont("DS-Semi" if r is rows[0] else "DS", 7.8); c.drawString(tx0, yy, first)
            c.setFont("DS", 7.8)
            for k, t in enumerate(r[1:], 1):
                c.setFillColor(C(PAL["ink2"])); c.drawRightString(colx[k], yy, t)
            c.setStrokeColor(C(PAL["line2"])); c.line(tx0, yy - 2.4, tx0 + tw, yy - 2.4)
        y -= h + G

    c.setFillColor(C(PAL["muted"])); c.setFont("DS", 6.4)
    c.drawString(X0, 8.5 * mm, "Changes are against the average of the previous cycles. Every number was checked against Dure's registry; "
                               "a sentence that fails the check is left out.")
    c.drawString(X0, 5.5 * mm, "Dure reports what the data shows; it does not diagnose farms or give farming advice. Decisions stay with people.")
    c.setFont("DS-Semi", 6.4); c.drawRightString(X1, 5.5 * mm, "dure · cycle brief")
    c.showPage(); c.save()
    return buf.getvalue()
