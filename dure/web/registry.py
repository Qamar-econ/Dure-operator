"""The Registry (built from every trade, farmers shown by pseudonymous code) and the daily brief.

Tabs: farmers, trades, villages, market. Each downloads as CSV.
The brief is written by code from those rows: each sentence carries the numbers it rests on and the
registry tab (and filter) that shows them, so the operator or an extension officer can check it.
"""
from __future__ import annotations

import json
import statistics

from ..market import money

TABS = ("farmers", "trades", "villages", "market")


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
             "final_kg": r["final_kg"], "ask": r["ask_price"], "price": r["offered_price"], "amount": r["amount"],
             "status": status.get(r["status"], r["status"]), "paid": "yes" if r["pay"] == "paid" else ""}
            for r in rows]


def villages(m) -> list[dict]:
    t = trades(m)
    out = {}
    for r in t:
        if r["status"] == "withdrawn":
            continue
        k = (r["week"], r["village"] or "?")
        v = out.setdefault(k, {"week": r["week"], "village": k[1], "farmers": set(), "offers": 0, "kg": 0.0,
                               "A": 0, "B": 0, "C": 0, "graded": 0, "photo_C": 0, "photos": 0, "sat_out": 0, "amount": 0.0,
                               "kg_paid": 0.0})
        v["farmers"].add(r["farmer"]); v["offers"] += 1; v["kg"] += r["kg"]
        if r["final_grade"]:
            v[r["final_grade"]] += 1; v["graded"] += 1
        if r["photo_grade"]:
            v["photos"] += 1; v["photo_C"] += r["photo_grade"] == "C"
        v["sat_out"] += r["status"] in ("sat out", "no buyer")
        if r["amount"]:
            v["amount"] += r["amount"]; v["kg_paid"] += r["final_kg"] or r["kg"]
    res = []
    for v in out.values():
        g = v["graded"] or 1
        res.append({"week": v["week"], "village": v["village"], "farmers": len(v["farmers"]), "offers": v["offers"],
                    "kg": round(v["kg"]), "grade_A_pct": round(100 * v["A"] / g) if v["graded"] else None,
                    "grade_B_pct": round(100 * v["B"] / g) if v["graded"] else None,
                    "grade_C_pct": round(100 * v["C"] / g) if v["graded"] else None,
                    "photo_C_pct": round(100 * v["photo_C"] / v["photos"]) if v["photos"] else None,
                    "sat_out": v["sat_out"], "avg_price": round(v["amount"] / v["kg_paid"], 2) if v["kg_paid"] else None})
    return sorted(res, key=lambda r: (r["week"], r["village"]))


def market(m) -> list[dict]:
    db = m.db
    out = []
    for au in db.q("SELECT * FROM auctions ORDER BY id"):
        res = json.loads(au["result"] or "{}")
        plan = json.loads(au["plan"] or "{}").get("books", {})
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
                        "clearing": r.get("price"), "reference": ref["price"] if ref else None,
                        "sold_kg": round(db.val("SELECT COALESCE(SUM(kg),0) FROM allocations WHERE auction_id=? AND book=? "
                                                "AND dropped=0", (au["id"], book)))})
    return out


def table(m, tab: str) -> list[dict]:
    return {"farmers": farmers, "trades": trades, "villages": villages, "market": market}[tab](m)


# ------------------------------------------------------------------ the brief
def brief(m) -> dict:
    """Findings for the operator and extension officers, every number computed from the registry."""
    vill = villages(m)
    mk = market(m)
    tr = trades(m)
    weeks = sorted({v["week"] for v in vill})
    out = {"date": m.now.strftime("%A %d %B %Y, %H:%M"), "headline": None, "changed": [], "prices": [], "watch": [],
           "checks": 0, "rows": len(tr)}
    if not weeks:
        out["headline"] = "No trades yet. The brief starts after the first week."
        return out
    # the latest week with checked lots
    graded_weeks = [w for w in weeks if any(v["week"] == w and v["grade_C_pct"] is not None for v in vill)]
    lw = graded_weeks[-1] if graded_weeks else weeks[-1]
    cur = [v for v in vill if v["week"] == lw]
    prev_w = graded_weeks[-2] if len(graded_weeks) >= 2 else None

    def say(lst, text, tab, filt, nums):
        lst.append({"text": text, "tab": tab, "filter": filt, "numbers": nums})
        out["checks"] += len(nums)
    withc = [v for v in cur if v["grade_C_pct"] is not None]
    if withc:
        worst = max(withc, key=lambda v: (v["grade_C_pct"], v["kg"]))
        others = [v for v in withc if v is not worst]
        oth = round(statistics.mean(v["grade_C_pct"] for v in others)) if others else None
        out["headline"] = (f"{worst['village']}: {worst['grade_C_pct']}% of checked lots were grade C in {lw}"
                           + (f", against {oth}% in the other {len(others)} villages." if oth is not None else "."))
        say(out["changed"], out["headline"], "villages", {"village": worst["village"]},
            [worst["grade_C_pct"]] + ([oth] if oth is not None else []))
        if prev_w:
            p = next((v for v in vill if v["week"] == prev_w and v["village"] == worst["village"]), None)
            if p and p["grade_C_pct"] is not None:
                say(out["changed"], f"In {worst['village']} the grade C share went from {p['grade_C_pct']}% ({prev_w}) "
                    f"to {worst['grade_C_pct']}% ({lw}).", "villages", {"village": worst["village"]},
                    [p["grade_C_pct"], worst["grade_C_pct"]])
        if worst["photo_C_pct"] is not None:
            say(out["changed"], f"Farmers' own photos already showed it: {worst['photo_C_pct']}% of photos from "
                f"{worst['village']} graded C before pickup.", "trades", {"village": worst["village"], "week": lw},
                [worst["photo_C_pct"]])
    tot_kg = sum(v["kg"] for v in cur)
    if prev_w:
        pk = sum(v["kg"] for v in vill if v["week"] == prev_w)
        if pk:
            ch = round(100 * (tot_kg - pk) / pk)
            say(out["changed"], f"{m.s.crop.capitalize()} offered: {tot_kg:,.0f} kg in {lw}, {'up' if ch >= 0 else 'down'} "
                f"{abs(ch)}% on {prev_w} ({pk:,.0f} kg).", "villages", {"week": lw}, [tot_kg, abs(ch), pk])
    sat = sum(v["sat_out"] for v in cur)
    offers = sum(v["offers"] for v in cur)
    if offers:
        say(out["changed"], f"{sat} of {offers} offers sat out in {lw} (farmer refused the price or no buyer).",
            "trades", {"week": lw, "status": "sat out"}, [sat, offers])
    lastm = [r for r in mk if r["week"] == lw and r["clearing"]]
    for r in lastm:
        d = round((r['clearing'] / r['reference'] - 1) * 100) if r["reference"] else 0
        vs = (f", {'level with' if d == 0 else f'{abs(d)}% above' if d > 0 else f'{abs(d)}% below'} the reference {money(r['reference'])}") \
            if r["reference"] else ""
        say(out["prices"], f"{r['deal']} {r['product'].replace('premium-', 'grade ')}: cleared at {money(r['clearing'])}/kg "
            f"with {r['bidders']} bidder(s){vs}.", "market", {"deal": r["deal"]},
            [r["clearing"], r["bidders"]] + ([r["reference"]] if r["reference"] else []))
    one = [r for r in lastm if (r["bidders"] or 0) <= 1]
    if one:
        say(out["watch"], f"{len(one)} product(s) in {lw} had a single bidder: invite more buyers before the next auction.",
            "market", {"week": lw}, [len(one)])
    if withc and worst["grade_C_pct"] >= 40:
        say(out["watch"], f"Question for the extension officer: why is grade C rising in {worst['village']}? (drying, storage "
            f"or pests; Dure does not diagnose)", "villages", {"village": worst["village"]}, [worst["grade_C_pct"]])
    pend = [r for r in farmers(m) if r["verified"] == "pending"]
    if pend:
        say(out["watch"], f"{len(pend)} farmer registration(s) by SMS are waiting for a check.", "farmers",
            {"verified": "pending"}, [len(pend)])
    return out
