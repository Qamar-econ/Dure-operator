"""Fair-price estimator: what each grade should fetch this week, with a range and the reasons.

It combines three things the market knows, and nothing from outside:
  1. past clearing prices of each product (recent weeks count more; blended prices are turned into
     grade prices with the grade weights),
  2. what buyers said they would pay in this week's demand survey (their top price, slightly discounted
     because buyers bid under their limit),
  3. this week's supply against declared demand per grade: scarce grades rise, plentiful ones fall.
     How strongly prices respond is learned from the market's own history once there are enough weeks
     (least squares on log price vs log supply/demand), and starts from a small prior before that.
With no history it falls back to the reference price times the grade ladder.
The estimate only proposes: reserves set from it are checked by the guardrails and the operator.
"""
from __future__ import annotations

import json
import math
import statistics

PRIOR_ELASTICITY = 0.08      # price change for a doubling of supply/demand, before the market's own data
DECAY = 0.6                  # weight of a price one week older


def _history(m) -> list[dict]:
    """[(weeks_ago, grade, price, supply_kg, demand_kg)] from finished auctions."""
    db = m.db
    weeks = {w["id"]: i for i, w in enumerate(db.q("SELECT id FROM weeks ORDER BY id DESC"))}
    out = []
    for au in db.q("SELECT * FROM auctions WHERE result IS NOT NULL"):
        res = json.loads(au["result"] or "{}")
        pr = res.get("_pricing", {})
        wts = pr.get("weights") or m.grade_weights()
        dem = m.demand_by_grade(au["week_id"])
        plan = json.loads(au["plan"] or "{}").get("books", {})
        for book, r in res.items():
            if book.startswith("_") or not isinstance(r, dict) or not r.get("price"):
                continue
            age = weeks.get(au["week_id"], 0)
            if book == "blended":
                wavg = (pr.get("books", {}).get("blended", {}) or {}).get("wavg") or 1.0
                for g in "ABC":
                    out.append({"age": age, "grade": g, "price": r["price"] * wts[g] / wavg, "blended": True,
                                "ratio": None})
            else:
                g = book[-1]
                sup = (plan.get(book) or {}).get("kg") or r.get("kg") or 0
                d = (dem.get(g) or {}).get("kg") or 0
                out.append({"age": age, "grade": g, "price": r["price"], "blended": False,
                            "ratio": (sup / d) if sup and d else None})
    return out


def elasticity(hist: list[dict]) -> tuple[float, int]:
    """Slope of log(price / that grade's mean) on log(supply/demand), from the market's own weeks."""
    pts = []
    for g in "ABC":
        rows = [h for h in hist if h["grade"] == g and not h["blended"] and h["ratio"]]
        if len(rows) < 2:
            continue
        mean = statistics.mean(h["price"] for h in rows)
        pts += [(math.log(h["ratio"]), math.log(h["price"] / mean)) for h in rows]
    if len(pts) < 6:
        return PRIOR_ELASTICITY, len(pts)
    mx, my = statistics.mean(x for x, _ in pts), statistics.mean(y for _, y in pts)
    sxx = sum((x - mx) ** 2 for x, _ in pts)
    if sxx < 1e-6:
        return PRIOR_ELASTICITY, len(pts)
    slope = -sum((x - mx) * (y - my) for x, y in pts) / sxx
    return max(0.0, min(0.4, slope)), len(pts)


def estimate(m, week_id: int | None = None, supply: dict | None = None) -> dict:
    w = m.db.one("SELECT * FROM weeks WHERE id=?", (week_id,)) if week_id else m.week()
    ref = m.reference_price()
    wts = m.grade_weights()
    hist = _history(m)
    eps, n_pts = elasticity(hist)
    dem = m.demand_by_grade(w["id"])
    if supply is None:
        supply = {g: m.db.val("SELECT COALESCE(SUM(kg),0) FROM lots WHERE week_id=? AND prelim_grade=? AND status IN "
                              "('offered','in_auction','priced','yes','picked','inspected','settled')", (w["id"], g))
                  for g in "ABC"}
    out = {"elasticity": round(eps, 3), "elasticity_points": n_pts, "learned": n_pts >= 6, "grades": {}}
    for g in "ABC":
        parts, why = [], []
        rows = [h for h in hist if h["grade"] == g]
        if rows:
            ws = [DECAY ** h["age"] * (0.6 if h["blended"] else 1.0) for h in rows]
            past = sum(h["price"] * x for h, x in zip(rows, ws)) / sum(ws)
            parts.append((past, min(3.0, sum(ws))))
            why.append(f"past clearing prices {m_money(past)}/kg ({len(rows)} results, recent weeks weigh more)")
        elif ref:
            base = ref * wts[g] / wts["B"]
            parts.append((base, 1.0))
            why.append(f"reference price x grade ladder {m_money(base)}/kg (no clearing history yet)")
        d = dem.get(g) or {}
        tops = [r["price"] for r in m.db.q("SELECT price FROM demand WHERE week_id=? AND grade=? AND price IS NOT NULL",
                                          (w["id"], g))]
        if tops:
            sig = statistics.median(tops) * 0.97
            parts.append((sig, 1.0 if len(tops) >= 2 else 0.5))
            why.append(f"{len(tops)} buyer(s) said up to {m_money(max(tops))}/kg this week")
        if not parts:
            continue
        price = sum(p * x for p, x in parts) / sum(x for _, x in parts)
        ratio = (supply.get(g) or 0) / d["kg"] if d.get("kg") and supply.get(g) else None
        if ratio:
            adj = ratio ** (-eps)
            adj = max(0.85, min(1.15, adj))
            price *= adj
            why.append(f"supply is {ratio:.1f}x declared demand: {'+' if adj >= 1 else ''}{(adj - 1) * 100:.0f}%"
                       f" ({'learned' if n_pts >= 6 else 'prior'} response {eps:.2f})")
        spread = statistics.pstdev([h["price"] for h in rows]) / price if len(rows) >= 3 else 0.06
        band = max(0.03, min(0.15, spread))
        out["grades"][g] = {"price": round(price, 2), "low": round(price * (1 - band), 2), "high": round(price * (1 + band), 2),
                            "why": why, "history": len(rows)}
    return out


def m_money(v):
    from .market import money
    return money(v)
