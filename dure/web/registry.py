"""The Registry (built from every trade, farmers shown by pseudonymous code) and the daily brief.

Tabs: farmers, trades, villages, market. Each downloads as CSV.
The brief is written by code from those rows: each sentence carries the numbers it rests on and the
registry tab (and filter) that shows them, so the operator or an extension officer can check it.
"""
from __future__ import annotations

import json
import statistics

from ..market import money

TABS = ("farmers", "trades", "signals", "market")
MIN_N = 5          # a village-week needs this many offers before the brief compares it


def _median(xs):
    return round(statistics.median(xs), 2) if xs else None


def _pct(a, b):
    return round(100 * a / b) if b else None


def farmers(m) -> list[dict]:
    db = m.db
    out = []
    for p in db.q("SELECT * FROM participants WHERE role='farmer' ORDER BY farmer_code"):
        lots = db.q("SELECT * FROM lots WHERE farmer_id=? AND status<>'cancelled'", (p["id"],))
        sold = [l for l in lots if l["status"] in ("inspected", "settled")]
        grades = [l["final_grade"] for l in sold if l["final_grade"]]
        out.append({"farmer": p["farmer_code"], "village": p["pickup_point"], "crops": p.get("crops") or m.s.crop,
                    "joined": (p["created_at"] or "")[:10], "verified": "yes" if p.get("verified", 1) else "pending",
                    "offers": len(lots), "kg_offered": round(sum(l["kg"] for l in lots)),
                    "sales": len(sold), "kg_sold": round(sum(l["final_kg"] or l["kg"] for l in sold)),
                    "earned": round(db.val("SELECT COALESCE(SUM(amount),0) FROM settlements WHERE farmer_id=?", (p["id"],)), 2),
                    "grade_A_share": round(100 * grades.count("A") / len(grades)) if grades else None,
                    "sat_out": sum(1 for l in lots if l["status"] in ("no", "unsold")),
                    "photo_matches_check_pct": _pct(sum(1 for l in sold if l.get("photo_grade") and l["photo_grade"] == l["final_grade"]),
                                                    sum(1 for l in sold if l.get("photo_grade") and l["final_grade"])),
                    "kept_yes_pct": _pct(len(sold), len(sold) + db.val("SELECT COUNT(*) FROM reputation_events WHERE participant_id=? "
                                                                       "AND kind='no_show'", (p["id"],))),
                    "reputation": round(p["reputation"]), "active": "yes" if p["active"] else "no"})
    return out


def trades(m) -> list[dict]:
    db = m.db
    rows = db.q("SELECT l.*, p.farmer_code, p.pickup_point village, w.label week, s.amount, s.status pay "
                "FROM lots l JOIN participants p ON p.id=l.farmer_id JOIN weeks w ON w.id=l.week_id "
                "LEFT JOIN settlements s ON s.lot_id=l.id ORDER BY l.id")
    labels = {a["id"]: m.auction_label(a) for a in db.q("SELECT * FROM auctions")}
    status = {"offered": "in pool", "in_auction": "in auction", "priced": "price sent", "yes": "sold, awaiting pickup",
              "no": "sat out", "unsold": "no buyer", "picked": "picked up", "inspected": "checked", "settled": "paid",
              "rejected": "failed intake", "cancelled": "withdrawn"}
    return [{"week": r["week"], "deal": labels.get(r["auction_id"]), "lot": r["code"], "farmer": r["farmer_code"],
             "village": r["village"], "kg": r["kg"], "farmer_grade": r.get("stated_grade"), "photo_grade": r.get("photo_grade"),
             "photo_conf": round(r["photo_conf"] * 100) if r.get("photo_conf") else None, "final_grade": r["final_grade"],
             "grade_matched": ("yes" if r.get("photo_grade") == r["final_grade"] else "no") if r.get("photo_grade") and r["final_grade"] else "",
             "final_kg": r["final_kg"], "ask": r["ask_price"], "price": r["offered_price"], "amount": r["amount"],
             "status": status.get(r["status"], r["status"]), "paid": "yes" if r["pay"] == "paid" else ""}
            for r in rows]


def villages(m) -> list[dict]:
    """Field signals: one row per village and week. Shares are of the offers (or checked lots) in that row."""
    out = {}
    for r in trades(m):
        if r["status"] == "withdrawn":
            continue
        k = (r["week"], r["village"] or "?")
        v = out.setdefault(k, {"week": r["week"], "village": k[1], "farmers": set(), "offers": 0, "kg": 0.0, "A": 0, "B": 0,
                               "C": 0, "graded": 0, "photo_C": 0, "photos": 0, "both": 0, "differ": 0, "sat_out": 0,
                               "amount": 0.0, "kg_paid": 0.0})
        v["farmers"].add(r["farmer"]); v["offers"] += 1; v["kg"] += r["kg"]
        if r["final_grade"]:
            v[r["final_grade"]] += 1; v["graded"] += 1
        if r["photo_grade"]:
            v["photos"] += 1; v["photo_C"] += r["photo_grade"] == "C"
        if r["grade_matched"]:
            v["both"] += 1; v["differ"] += r["grade_matched"] == "no"
        v["sat_out"] += r["status"] in ("sat out", "no buyer")
        if r["amount"]:
            v["amount"] += r["amount"]; v["kg_paid"] += r["final_kg"] or r["kg"]
    res, first = [], {}
    for v in sorted(out.values(), key=lambda v: (v["week"], v["village"])):
        kpo = round(v["kg"] / v["offers"]) if v["offers"] else None
        base = first.setdefault(v["village"], kpo)
        res.append({"week": v["week"], "village": v["village"], "farmers": len(v["farmers"]), "offers": v["offers"],
                    "kg": round(v["kg"]), "kg_per_offer": kpo,
                    "kg_per_offer_vs_first_pct": round(100 * (kpo / base - 1)) if kpo and base else None,
                    "checked": v["graded"], "photos": v["photos"], "C_n": v["C"], "photo_C_n": v["photo_C"],
                    "both_n": v["both"], "differ_n": v["differ"], "sat_out_n": v["sat_out"],
                    "grade_A_pct": _pct(v["A"], v["graded"]), "grade_B_pct": _pct(v["B"], v["graded"]),
                    "grade_C_pct": _pct(v["C"], v["graded"]), "photo_C_pct": _pct(v["photo_C"], v["photos"]),
                    "photo_differs_pct": _pct(v["differ"], v["both"]),
                    "sat_out_pct": _pct(v["sat_out"], v["offers"]),
                    "avg_price": round(v["amount"] / v["kg_paid"], 2) if v["kg_paid"] else None})
    return res


def _so_kpi(rows: list[dict]) -> dict:
    """What a good record earned: standing-order prices against the same grade in the open pool, last week."""
    gaps = []
    for r in rows:
        if r["product"].startswith("contract-"):
            spot = next((x for x in rows if x["product"] == "grade-" + r["product"][-1] and x["pool_price"]), None)
            if spot:
                gaps.append((r["product"][-1], r["pool_price"] / spot["pool_price"] - 1))
    if not gaps:
        return {"label": "Standing-order premium", "value": "-", "foot": "no standing order filled"}
    avg = sum(g for _, g in gaps) / len(gaps)
    return {"label": "Standing-order premium", "value": f"{avg * 100:+.1f}%",
            "foot": "vs the open pool, " + ", ".join(f"grade {g} {v * 100:+.1f}%" for g, v in gaps)}


def product_name(book: str) -> str:
    """'grade-A' -> 'grade A', 'contract-B' -> 'standing orders B', 'blended' -> 'mixed lot'."""
    if book.startswith("contract-"):
        return "standing orders " + book[-1]
    return book.replace("grade-", "grade ").replace("blended", "mixed lot")


def market(m) -> list[dict]:
    db = m.db
    out = []
    for au in db.q("SELECT * FROM auctions ORDER BY id"):
        res = json.loads(au["result"] or "{}")
        full = json.loads(au["plan"] or "{}")
        plan, starts = full.get("books", {}), full.get("start", {})
        w = db.one("SELECT * FROM weeks WHERE id=?", (au["week_id"],))
        ref = db.one("SELECT price FROM market_prices WHERE date<=? ORDER BY date DESC, id DESC LIMIT 1", (w["anchor"][:10],))
        for book in sorted(set(plan) | {k for k in res if not k.startswith("_")}):
            r = res.get(book) or {}
            pl = plan.get(book) or {}
            if pl and not pl.get("open", True):
                continue
            out.append({"week": w["label"], "deal": m.auction_label(au), "kind": au["kind"], "product": book,
                        "supply_kg": round(pl.get("kg") or pl.get("supply_kg") or 0), "demand_kg": round(pl.get("demand_kg") or 0),
                        "bidders": db.val("SELECT COUNT(DISTINCT buyer_id) FROM bids WHERE auction_id=? AND book=?", (au["id"], book)),
                        "best_bid": db.val("SELECT MAX(price) FROM bids WHERE auction_id=? AND book=?", (au["id"], book)),
                        "opening": (starts.get(book) or {}).get("price"),
                        "pool_price": r.get("price"), "reference": ref["price"] if ref else None,
                        "sold_kg": round(db.val("SELECT COALESCE(SUM(kg),0) FROM allocations WHERE auction_id=? AND book=? "
                                                "AND dropped=0", (au["id"], book))),
                        "median_ask": _median([l["ask_price"] for l in m.db.q("SELECT * FROM lots WHERE auction_id=? "
                                                                              "AND ask_price IS NOT NULL", (au["id"],)) if m.book_of(l) == book])})
    return out


def table(m, tab: str) -> list[dict]:
    return {"farmers": farmers, "trades": trades, "signals": villages, "villages": villages, "market": market}[tab](m)




# ------------------------------------------------------------------ the brief
# Like the website demo: a rules engine finds and ranks this week's changes (each village against its own first
# week and against the other villages), sentences come from a fixed phrase bank, and a checker confirms every
# number in every sentence against the finding it cites before the line is shown. Nothing here is free text.
import re as _re

METRICS = [  # key, words, higher is worse?
    ("grade_C_pct", "grade C share of checked lots", True),
    ("photo_C_pct", "photos graded C before pickup", True),
    ("sat_out_pct", "offers not sold", True),
    ("photo_differs_pct", "photo grade differs from the hand check", True),
    ("kg_per_offer", "kg per offer", False),
]


# metric: (numerator, denominator, words, higher is worse)
RATIOS = {"grade_C_pct": ("C_n", "checked", "{x}% of {n} checked lots were grade C"),
          "photo_C_pct": ("photo_C_n", "photos", "{x}% of {n} photos were graded C before pickup"),
          "sat_out_pct": ("sat_out_n", "offers", "{x}% of {n} offers were not sold"),
          "photo_differs_pct": ("differ_n", "both_n", "the photo grade and the hand check differed on {x}% of {n} lots")}


def _window(rows, weeks, end, den, forward=False):
    """Add weeks (back from `end`, or forward from the first) until the denominator reaches MIN_N; at most 3."""
    i = weeks.index(end)
    span = weeks[i:i + 3] if forward else weeks[max(0, i - 2):i + 1][::-1]
    got, used = {}, []
    for w in span:
        r = next((x for x in rows if x["week"] == w), None)
        if not r:
            continue
        used.append(w)
        for k, v in r.items():
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                got[k] = got.get(k, 0) + v
        if got.get(den, 0) >= MIN_N:
            break
    if got.get(den, 0) < MIN_N:
        return None, None
    used.sort()
    return got, used[0] if len(used) == 1 else f"{used[0]}-{used[-1]}"


def _findings(vill: list[dict], weeks: list[str], ends: dict) -> list[dict]:
    by_v = {}
    for v in vill:
        by_v.setdefault(v["village"], []).append(v)
    out = []
    for metric, (num, den, words) in RATIOS.items():
        end = ends.get(den)
        if not end:
            continue
        cur = {}
        for name, rows in by_v.items():
            g, lab = _window(rows, weeks, end, den)
            if g:
                cur[name] = (g, lab)
        for name, (g, lab) in cur.items():
            x = round(100 * g[num] / g[den])
            pn = sum(c[0][num] for k, c in cur.items() if k != name)
            pd = sum(c[0][den] for k, c in cur.items() if k != name)
            peer = round(100 * pn / pd) if pd >= MIN_N else None
            first = by_v[name][0]["week"]
            b0, blab = _window(by_v[name], weeks, first, den, forward=True)
            base = round(100 * b0[num] / b0[den]) if b0 and blab != lab and not set(blab.split("-")) & set(lab.split("-")) else None
            d_peer = x - peer if peer is not None else 0
            d_base = x - base if base is not None else 0
            if not (d_peer or d_base):
                continue
            score = (abs(d_peer) + abs(d_base) / 2) * (g[den] ** .5) / 3
            text = (f"{name}, {lab}: " + words.format(x=x, n=g[den])
                    + (f" (other villages: {peer}%" if peer is not None else " (")
                    + (f"{'; ' if peer is not None else ''}{blab}: {base}%" if base is not None else "") + ").").replace(" ().", ".")
            nums = [x, g[den]] + ([peer] if peer is not None else []) + ([base] if base is not None else [])
            out.append({"village": name, "metric": metric, "text": text, "nums": nums, "score": round(score, 1),
                        "worse": (d_peer or d_base) > 0, "value": x, "tab": "signals", "filter": {"village": name}})
    out.sort(key=lambda f: -f["score"])
    for i, f in enumerate(out, 1):
        f["id"] = f"F{i}"
    return out


_NUM = _re.compile(r"\d[\d,]*(?:\.\d+)?")


def check(text: str, nums: list) -> bool:
    """Every number written in the sentence must be one of the finding's numbers (week labels like W45 aside)."""
    allowed = {float(n) for n in nums if n is not None}
    for tok in _NUM.findall(_re.sub(r"\bW\d+(?:-\d+)?\b", "", text)):
        if float(tok.replace(",", "")) not in allowed:
            return False
    return True


def brief(m) -> dict:
    vill = villages(m)
    mk = market(m)
    tr = trades(m)
    weeks = sorted({v["week"] for v in vill})
    out = {"date": m.now.strftime("%A %d %B %Y, %H:%M"), "headline": None, "headline_cite": None, "changed": [],
           "prices": [], "review": [], "kpis": [], "signals": vill, "price_series": [], "checks": 0, "dropped": 0,
           "rows": len(tr), "min_n": MIN_N, "week": None}
    if not weeks:
        out["headline"] = "No trades yet. The brief starts after the first week."
        return out
    graded = [w for w in weeks if any(v["week"] == w and v["checked"] for v in vill)]
    lw = graded[-1] if graded else weeks[-1]
    out["week"] = lw

    def say(lst, text, tab, filt, nums, cite=None):
        if not check(text, nums):          # the checker: a sentence that fails is dropped, never shown
            out["dropped"] += 1
            return
        lst.append({"text": text, "tab": tab, "filter": filt, "numbers": nums, "cite": cite})
        out["checks"] += len([n for n in nums if n is not None])

    # the numbers
    cur = [v for v in vill if v["week"] == lw]
    prv = [v for v in vill if graded and len(graded) > 1 and v["week"] == graded[-2]]
    kg_w, kg_p = sum(v["kg"] for v in cur), sum(v["kg"] for v in prv)
    off = sum(v["offers"] for v in cur)
    sat = sum(round((v["sat_out_pct"] or 0) * v["offers"] / 100) for v in cur)
    both = [r for r in tr if r["week"] == lw and r["grade_matched"]]
    agree = sum(1 for r in both if r["grade_matched"] == "yes")
    lastm = [r for r in mk if r["week"] == lw and r["pool_price"]]
    fr = farmers(m)
    out["kpis"] = [
        {"label": f"Coffee offered, {lw}", "value": f"{kg_w:,} kg", "foot": f"{kg_p:,} kg the week before" if kg_p else "first week"},
        {"label": "Offers sold", "value": f"{off - sat} of {off}", "foot": f"{sat} not sold"},
        {"label": "Products sold", "value": str(len(lastm)), "foot": ", ".join(f"{product_name(r['product'])} {money(r['pool_price'])}" for r in lastm) or "none yet"},
        _so_kpi(lastm),
        {"label": "Photo = hand check", "value": f"{round(100 * agree / len(both))}%" if both else "-", "foot": f"{agree} of {len(both)} checked lots"},
        {"label": "Farmers in the registry", "value": str(len(fr)), "foot": f"{sum(1 for f in fr if f['active'] == 'yes')} active"},
    ]
    for w in weeks:
        for r in [x for x in mk if x["week"] == w and x["pool_price"]]:
            out["price_series"].append({"week": w, "product": r["product"], "pool_price": r["pool_price"],
                                        "reference": r["reference"], "opening": r["opening"]})

    # what changed: the ranked findings, one per village and metric, worst first
    # finished weeks for sales and checks; the open week too for photos, which arrive with the offer
    ends = {"checked": lw, "offers": lw, "photos": weeks[-1], "both_n": lw}
    F = _findings(vill, weeks, ends)
    strong = [f for f in F if f["score"] >= 6]
    strong.sort(key=lambda f: (not f["worse"], -f["score"]))       # a problem leads; good news follows
    if strong:
        h = strong[0]
        if check(h["text"], h["nums"]):
            out["headline"], out["headline_cite"] = h["text"], h["id"]
            out["checks"] += len(h["nums"])
    else:
        out["headline"] = (f"A steady week: no village stood out in {lw}. Each village with at least {MIN_N} offers "
                           f"was compared with its first week and with the others.")
    for f in strong[1:5]:
        say(out["changed"], f["text"], f["tab"], f["filter"], f["nums"], f["id"])
    if kg_p:
        ch = round(100 * (kg_w - kg_p) / kg_p)
        say(out["changed"], f"{m.s.crop.capitalize()} offered: {kg_w:,} kg in {lw}, {'up' if ch >= 0 else 'down'} {abs(ch)}% "
            f"on {graded[-2]} ({kg_p:,} kg).", "signals", {"week": lw}, [kg_w, abs(ch), kg_p])

    # prices and buyers
    for r in lastm:
        prev = next((x for x in reversed(mk) if x["product"] == r["product"] and x["week"] < lw and x["pool_price"]), None)
        if r["product"].startswith("contract-"):       # not auctioned: fair price plus the buyer's premium
            bits, nums = [f"{r['deal']} {product_name(r['product'])}: farmers paid {money(r['pool_price'])}/kg (fair price plus premium)"], [r["pool_price"]]
            if prev:
                bits.append(f"last time {money(prev['pool_price'])}"); nums.append(prev["pool_price"])
            say(out["prices"], "; ".join(bits) + ".", "market", {"deal": r["deal"]}, nums)
            continue
        bits = [f"{r['deal']} {product_name(r['product'])} farmers paid {money(r['pool_price'])}/kg, "
                f"{r['bidders']} bidder{'s' if r['bidders'] != 1 else ''}"]
        nums = [r["pool_price"], r["bidders"]]
        if r["opening"]:
            bits.append(f"opened at {money(r['opening'])}"); nums.append(r["opening"])
        if r["reference"]:
            bits.append(f"fair price {money(r['reference'])}"); nums.append(r["reference"])
        if prev:
            bits.append(f"last time {money(prev['pool_price'])}"); nums.append(prev["pool_price"])
        say(out["prices"], "; ".join(bits) + ".", "market", {"deal": r["deal"]}, nums)
    one = [r for r in lastm if (r["bidders"] or 0) <= 1 and not r["product"].startswith("contract-")]
    if one:
        say(out["review"], f"{len(one)} product(s) in {lw} had a single bidder. Can more buyers be invited before the next auction?",
            "market", {"week": lw}, [len(one)])

    # suggested for expert review: questions, never a diagnosis
    asked = set()
    for f in strong:
        if f["village"] in asked or not f["worse"] or f["metric"] not in ("grade_C_pct", "photo_C_pct"):
            continue
        asked.add(f["village"])
        what = {"grade_C_pct": "grade C lots", "photo_C_pct": "photos graded C"}[f["metric"]]
        say(out["review"], f"Could an extension visit to {f['village']} look at the {what}? Dure reports this, it does not diagnose the cause.",
            "signals", {"village": f["village"]}, [], f["id"])
        if len(asked) >= 3:
            break
    pend = [r for r in fr if r["verified"] == "pending"]
    if pend:
        say(out["review"], f"{len(pend)} farmer registration(s) by SMS are waiting for a check.", "farmers",
            {"verified": "pending"}, [len(pend)])
    out["findings"] = F[:12]
    return out
