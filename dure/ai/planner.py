"""Dure's auction planner: learned buyer models plus a simulated auction.

It learns, from this market's own history, how each buyer behaves:
  - how often they bid on a grade product and on the mixed lot (participation, Beta prior),
  - where their final bid sits against the fair price (mean and spread, shrunk to the pool of all buyers),
  - how many kg they bid for, and how much of what they said in the demand survey they really buy.
Then, for a product about to be auctioned, it runs the auction a few hundred times with those buyers (the same
uniform-price rule the market uses) and reports the likely clearing price, its range, the kg likely to sell and the
chance of reaching the fair price. The plan uses that to size the products and to set the opening price.

It is advice inside fixed bounds: the guardrails (opening price between 60% and 110% of fair, products of at least
the minimum size) and the operator's review still apply, and with too little history the rules decide alone.
Pure numpy, no network, nothing leaves the laptop.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field

import numpy as np

MIN_DEALS = 2          # main or express deals with a result before the planner speaks
PRIOR_N = 3.0          # pseudo-observations pulling a new buyer towards the pooled behaviour
DRAWS = 400
# Spread calibration is learned from this market only: after each finished auction Dure compares the price with the
# range it had forecast, and widens or narrows later ranges so that about 8 in 10 results land inside. Until 4
# auctions have been checked the range is shown as "not yet checked against this market". Nothing is carried over
# from the simulation (a live market starts from its own first auctions).
MIN_CAL = 4


@dataclass
class BuyerModel:
    bid_mu: float = 0.99              # final bid / fair
    bid_sd: float = 0.04
    p_grade: float = 0.6              # P(bids on a grade product it was invited to)
    p_mixed: float = 0.6
    kg: list = field(default_factory=list)   # kg it bid for (recent)
    survey_ratio: float = 0.7          # kg won / kg stated in the survey
    n_bids: int = 0


class Planner:
    def __init__(self, m):
        self.m, self.db = m, m.db
        self.buyers: dict[int, BuyerModel] = {}
        self.n_deals = 0
        self.pool = BuyerModel()
        self.cal, self.cal_n = 1.0, 0

    # ------------------------------------------------------------------ learning
    def fit(self) -> "Planner":
        db = self.db
        deals = db.q("SELECT id, plan, result, week_id FROM auctions WHERE result IS NOT NULL AND plan IS NOT NULL")
        self.n_deals = len(deals)
        ratios: dict[int, list] = {}
        seen: dict[int, dict] = {}
        kgs: dict[int, list] = {}
        for au in deals:
            plan = json.loads(au["plan"] or "{}")
            starts = plan.get("start") or {}
            books = [b for b in (plan.get("books") or {}) if (plan["books"][b].get("open", True))]
            bids = db.q("SELECT b.buyer_id, b.book, b.price, b.kg FROM bids b JOIN (SELECT buyer_id, book, MAX(id) mid FROM bids "
                        "WHERE auction_id=? GROUP BY buyer_id, book) x ON x.mid=b.id", (au["id"],))
            invited = [r["id"] for r in db.q("SELECT id FROM participants WHERE role='buyer' AND created_at<=COALESCE("
                                             "(SELECT round1_close FROM auctions WHERE id=?), created_at)", (au["id"],))]
            by = {(b["buyer_id"], b["book"]): b for b in bids}
            for bk in books:
                kind = "mixed" if bk == "blended" else "grade"
                fair = (starts.get(bk) or {}).get("fair")
                for bid in invited:
                    s = seen.setdefault(bid, {"grade": [0, 0], "mixed": [0, 0]})
                    s[kind][1] += 1
                    b = by.get((bid, bk))
                    if b:
                        s[kind][0] += 1
                        kgs.setdefault(bid, []).append(b["kg"])
                        if fair:
                            ratios.setdefault(bid, []).append(b["price"] / fair)
        # calibration: how far real results landed from the forecast median, in units of the uncalibrated spread
        zs = []
        for au in deals:
            plan = json.loads(au["plan"] or "{}")
            res = json.loads(au["result"] or "{}")
            for bk, st_ in (plan.get("start") or {}).items():
                ai = (st_ or {}).get("ai") or {}
                act = (res.get(bk) or {}).get("price") if isinstance(res.get(bk), dict) else None
                if ai.get("p10") and ai.get("p90") and act and ai["p90"] > ai["p10"]:
                    half = (ai["p90"] - ai["p10"]) / 2 / (ai.get("cal") or 1.0)
                    zs.append(abs(act - ai["p50"]) / half)
        self.cal_n = len(zs)
        if len(zs) >= MIN_CAL:
            zs.sort()
            self.cal = max(1.0, min(4.0, zs[int(0.8 * (len(zs) - 1))]))
        allr = [x for v in ratios.values() for x in v]
        if allr:
            self.pool.bid_mu = float(np.mean(allr))
            self.pool.bid_sd = float(max(0.01, np.std(allr)))
        tot = lambda k, i: sum(s[k][i] for s in seen.values())
        self.pool.p_grade = (tot("grade", 0) + 1) / (tot("grade", 1) + 2)
        self.pool.p_mixed = (tot("mixed", 0) + 1) / (tot("mixed", 1) + 2)
        allk = [x for v in kgs.values() for x in v]
        self.pool.kg = allk[-50:] or [500.0]
        # survey honesty: kg won (confirmed, not dropped) / kg stated, per buyer and week
        st = {(r["buyer_id"], r["week_id"]): r["kg"] for r in db.q(
            "SELECT buyer_id, week_id, SUM(kg) kg FROM demand WHERE kg>0 GROUP BY buyer_id, week_id")}
        won = {(r["buyer_id"], r["week_id"]): r["kg"] for r in db.q(
            "SELECT a.buyer_id, au.week_id, SUM(a.kg) kg FROM allocations a JOIN auctions au ON au.id=a.auction_id "
            "WHERE a.dropped=0 AND a.confirmed=1 GROUP BY a.buyer_id, au.week_id")}
        sr: dict[int, list] = {}
        for (b, w), kg in st.items():
            sr.setdefault(b, []).append((won.get((b, w), 0.0), kg))
        pw = sum(x for v in sr.values() for x, _ in v); ps = sum(y for v in sr.values() for _, y in v)
        self.pool.survey_ratio = (pw / ps) if ps else 0.7
        for bid in set(seen) | set(ratios) | set(sr):
            r = ratios.get(bid, [])
            n = len(r)
            mu = (sum(r) + PRIOR_N * self.pool.bid_mu) / (n + PRIOR_N)
            var = ((sum((x - mu) ** 2 for x in r) + PRIOR_N * self.pool.bid_sd ** 2) / (n + PRIOR_N))
            s = seen.get(bid, {"grade": [0, 0], "mixed": [0, 0]})
            w_, s_ = sum(x for x, _ in sr.get(bid, [])), sum(y for _, y in sr.get(bid, []))
            self.buyers[bid] = BuyerModel(
                bid_mu=mu, bid_sd=max(0.008, math.sqrt(var)),
                p_grade=(s["grade"][0] + PRIOR_N * self.pool.p_grade) / (s["grade"][1] + PRIOR_N),
                p_mixed=(s["mixed"][0] + PRIOR_N * self.pool.p_mixed) / (s["mixed"][1] + PRIOR_N),
                kg=(kgs.get(bid) or [])[-12:] or self.pool.kg,
                survey_ratio=(w_ + PRIOR_N * self.pool.survey_ratio * 1000) / (s_ + PRIOR_N * 1000) if s_ else self.pool.survey_ratio,
                n_bids=n)
        return self

    @property
    def ready(self) -> bool:
        return self.n_deals >= MIN_DEALS and bool(self.buyers)

    def active_buyers(self) -> list[int]:
        return [r["id"] for r in self.db.q("SELECT id FROM participants WHERE role='buyer' AND active=1")]

    # ------------------------------------------------------------------ forecasting
    def forecast(self, book: str, fair: float, supply_kg: float, seed: int = 0) -> dict:
        """Simulate the pay-as-bid auction for one product with the learned buyers: the price is what the farmers of
        the product are paid, the kg-weighted average of the accepted bids."""
        rng = np.random.default_rng(seed)
        ids = self.active_buyers()
        models = [self.buyers.get(b, self.pool) for b in ids]
        prices, sold, nb = np.zeros(DRAWS), np.zeros(DRAWS), np.zeros(DRAWS)
        for d in range(DRAWS):
            bids = []
            for bm in models:
                if rng.random() < (bm.p_mixed if book == "blended" else bm.p_grade):
                    bids.append((fair * rng.normal(bm.bid_mu, bm.bid_sd * self.cal), float(rng.choice(bm.kg))))
            nb[d] = len(bids)
            if not bids:
                prices[d] = np.nan
                continue
            bids.sort(key=lambda x: -x[0])
            left, val = supply_kg, 0.0
            for p, k in bids:
                if left <= 0:
                    break
                t = min(k, left)
                left -= t
                val += t * p
            got = supply_kg - max(left, 0)
            prices[d], sold[d] = (val / got if got else np.nan), got
        ok = ~np.isnan(prices)
        if not ok.any():
            return {"p_sale": 0.0, "bidders": 0.0, "n_deals": self.n_deals}
        pr = prices[ok]
        return {"p50": round(float(np.median(pr)), 2), "p20": round(float(np.percentile(pr, 20)), 2),
                "p10": round(float(np.percentile(pr, 10)), 2), "p90": round(float(np.percentile(pr, 90)), 2),
                "p_fair": round(float(np.mean(pr >= fair * 0.995)), 2), "p_sale": round(float(ok.mean()), 2),
                "sold_kg": round(float(np.mean(sold)), 0), "bidders": round(float(nb.mean()), 1),
                "n_deals": self.n_deals, "cal": round(self.cal, 2), "calibrated": self.cal_n >= MIN_CAL, "checked": self.cal_n}

    def opening_price(self, fair: float, fc: dict, ask_mid: float | None) -> tuple[float, str]:
        """Open at the 20th percentile of the forecast clearing price: buyers most likely compete upward from there
        (so Dure does not set the price, the bids do), never above fair, and not far under what most farmers asked."""
        start = min(fair, fc["p20"])
        why = f"AI forecast: pool price about ${fc['p50']:.2f} (likely ${fc['p10']:.2f}-${fc['p90']:.2f}) with {fc['bidders']:.1f} bidders"
        if ask_mid and ask_mid * 0.98 > start:
            start = min(ask_mid * 0.98, fair)
            why += "; raised towards farmers' middle ask"
        start = max(start, fair * 0.6)
        return round(start, 2), why + f"; learned from {fc['n_deals']} deals"

    def effective_demand(self, week_id: int) -> dict:
        """Survey demand corrected by each buyer's record of how much of what they state they really buy."""
        out: dict = {}
        for r in self.db.q("SELECT buyer_id, COALESCE(grade,'any') g, kg, price FROM demand WHERE week_id=? AND kg>0", (week_id,)):
            bm = self.buyers.get(r["buyer_id"], self.pool)
            d = out.setdefault(r["g"], {"kg": 0.0, "stated_kg": 0.0, "buyers": set(), "top_price": None})
            d["kg"] += r["kg"] * min(1.2, bm.survey_ratio)
            d["stated_kg"] += r["kg"]
            d["buyers"].add(r["buyer_id"])
            d["top_price"] = max(d["top_price"] or 0, r["price"] or 0) or None
        for d in out.values():
            d["buyers"] = len(d["buyers"]); d["kg"] = round(d["kg"])
        return out
