"""Dure's reference price: this week's baseline for each grade, worked out in the open.

The baseline is NOT the price. Buyers and farmers set the price in the auction. The baseline is Dure's best estimate
of where the market is this week, used to (1) tell farmers what to expect, (2) set the opening price and the reserve,
(3) flag a result that is far from the market. Every number below comes from this market's own records or from a
price the operator typed in; nothing is invented, and every step is shown on the Price page.

Method (a local-level state-space model, the textbook tool for tracking a price that drifts and is measured with noise):
  1. Grade ladder. Grades are compared on one scale, "grade B equivalent": price / ladder weight of the grade.
     The ladder is the market's learned grade weights (A/B/C), so one A result also informs B and C.
  2. Level (Kalman filter). The log B-equivalent price follows a random walk:
        level[t] = level[t-1] + drift,  drift ~ N(0, q)        (how much the market moves in a week)
        result[t] = level[t] + noise,   noise ~ N(0, r)        (how far one auction lands from the market level)
     The filter starts from the operator's reference price with a wide band, and each auction result moves it by
     the Kalman gain K = P / (P + r): a result counts more when Dure is unsure and when results are usually precise.
     q and r start from stated assumptions (3% and 4% a week) and are re-estimated from this market's own results by
     maximum likelihood once there are at least 6 of them.
  3. This week's buyers. The demand survey's top prices, shaded by how far this market's buyers usually end below
     their stated top (learned; -3% to start), are a second, independent reading. It is combined with the level by
     precision: each reading weighs 1 / its variance.
  4. Supply and demand. Kg offered against kg asked for, per grade: scarce grades lean up, plentiful ones down,
     by the elasticity b (log price change per doubling of supply/demand; 0.08 to start, learned from residuals by
     ridge regression once there are 6 weeks), at most +/-15%.
  5. Band. The 80% band is the estimate +/- 1.28 standard deviations. Its honesty is checked against history:
     "coverage" is the share of past results that landed inside the band Dure had shown before that auction
     (walk-forward, using only what was known at the time).
"""
from __future__ import annotations

import json
import math
import statistics

GRADES = "ABC"
PRIOR_Q, PRIOR_R = 0.03, 0.04        # weekly drift and result noise (standard deviations of log price)
PRIOR_P0 = 0.12                      # starting uncertainty around the operator's reference price
REF_R = 0.08                         # a typed-in reference price is a looser reading than an auction result
PRIOR_SHADE, SURVEY_SD = -0.03, 0.06
PRIOR_B, B_SD = 0.08, 0.05
MAX_ADJ = 0.15
Z80 = 1.2816


def _money(v: float) -> str:
    return f"${v:,.2f}"


class PriceEngine:
    def __init__(self, m, knobs: dict | None = None, formula: dict | None = None):
        from . import price_formula as pf
        self.m, self.db = m, m.db
        self.k = pf.knobs(m.db) if knobs is None else {**pf.knobs(m.db), **knobs}
        self.formula = pf.current(m.db) if formula is None else formula
        self._tree = pf.parse(self.formula["expr"], self.formula["params"]) if self.formula.get("custom") else None

    # ------------------------------------------------------------------ records
    def weights(self) -> dict:
        w = self.m.grade_weights()
        return {g: float(w.get(g, 1.0)) for g in GRADES}

    def results(self) -> list[dict]:
        """Every auction result, oldest first, on the B-equivalent scale.
        {week_id, week, at, kind, grade, price, beq, kg, blended}"""
        w = self.weights()
        weeks = {r["id"]: r for r in self.db.q("SELECT id, label, anchor FROM weeks")}
        out = []
        for au in self.db.q("SELECT id, week_id, kind, result, round2_close FROM auctions WHERE result IS NOT NULL ORDER BY id"):
            res = json.loads(au["result"] or "{}")
            pr = res.get("_pricing", {})
            for book, r in res.items():
                if book.startswith("_") or not isinstance(r, dict) or not r.get("price") or r.get("contract"):
                    continue          # standing orders are priced from the fair price, so they never feed it back
                if book == "blended":
                    wavg = ((pr.get("books") or {}).get("blended") or {}).get("wavg") or w["B"]
                    beq, grade = r["price"] / wavg * w["B"], "mixed"
                else:
                    grade = book[-1]
                    beq = r["price"] / w[grade] * w["B"]
                wk = weeks.get(au["week_id"], {})
                out.append({"week_id": au["week_id"], "week": wk.get("label", "?"), "at": au["round2_close"] or wk.get("anchor"),
                            "kind": au["kind"], "grade": grade, "price": round(r["price"], 2), "beq": beq,
                            "kg": r.get("kg") or r.get("sold_kg") or 0, "blended": book == "blended"})
        return out

    def references(self) -> list[dict]:
        return [dict(r) for r in self.db.q("SELECT date, source, price FROM market_prices ORDER BY date, id")]

    # ------------------------------------------------------------------ the filter
    @staticmethod
    def _filter(obs: list[tuple[float, float]], level0: float, q: float, r_scale: float = 1.0, p0: float = PRIOR_P0):
        """obs: [(log price, noise sd)] in time order, one week per item (None for a week with no result).
        Returns per-step (prior mean, prior var, post mean, post var, gain) and the log-likelihood."""
        mu, P, ll, steps = level0, p0 ** 2, 0.0, []
        for o in obs:
            mu_p, P_p = mu, P + q * q
            if o is None:
                steps.append((mu_p, P_p, mu_p, P_p, 0.0))
                mu, P = mu_p, P_p
                continue
            y, sd = o
            R = (sd * r_scale) ** 2
            S = P_p + R
            K = P_p / S
            ll += -0.5 * (math.log(2 * math.pi * S) + (y - mu_p) ** 2 / S)
            mu, P = mu_p + K * (y - mu_p), (1 - K) * P_p
            steps.append((mu_p, P_p, mu, P, K))
        return steps, ll

    def fit(self, res: list[dict], base_level: float, weeks: list[int]) -> dict:
        """q and r: stated assumptions until 6 weeks with results, then maximum likelihood on a grid."""
        by = {}
        for r in res:
            by.setdefault(r["week_id"], []).append(r)
        n = sum(1 for w in weeks if w in by)
        if n < 6 or not self.k["learn"]:
            return {"q": self.k["q"], "r": self.k["r"], "learned": False, "n": n}
        best = None
        for q in (0.01, 0.02, 0.03, 0.04, 0.06, 0.08):
            for rr in (0.02, 0.03, 0.04, 0.06, 0.08):
                obs = [self._obs(by.get(w), rr) for w in weeks]
                _, ll = self._filter(obs, base_level, q)
                if best is None or ll > best[0]:
                    best = (ll, q, rr)
        return {"q": best[1], "r": best[2], "learned": True, "n": n, "loglik": round(best[0], 2)}

    @staticmethod
    def _obs(rows, r):
        if not rows:
            return None
        kg = [max(1.0, x["kg"] or 1.0) for x in rows]
        y = sum(math.log(x["beq"]) * k for x, k in zip(rows, kg)) / sum(kg)
        mixed = sum(k for x, k in zip(rows, kg) if x["blended"]) / sum(kg)
        sd = r * (1 + 0.5 * mixed) / math.sqrt(min(3, len(rows)))     # mixed lots are a blurrier reading of each grade
        return (y, sd)

    # ------------------------------------------------------------------ this week
    def survey(self, week_id: int) -> dict:
        rows = self.db.q("SELECT buyer_id, COALESCE(grade,'any') g, kg, price FROM demand WHERE week_id=? AND kg>0", (week_id,))
        out = {}
        for r in rows:
            d = out.setdefault(r["g"], {"kg": 0.0, "prices": [], "buyers": set()})
            d["kg"] += r["kg"]
            d["buyers"].add(r["buyer_id"])
            if r["price"]:
                d["prices"].append(r["price"])
        return out

    def supply(self, week_id: int) -> dict:
        return {g: self.db.val("SELECT COALESCE(SUM(kg),0) FROM lots WHERE week_id=? AND prelim_grade=? AND status IN "
                               "('offered','in_auction','priced','yes','picked','inspected','settled')", (week_id, g)) or 0.0
                for g in GRADES}

    def shading(self, res: list[dict]) -> dict:
        """How far results ended below buyers' stated top price, in this market (log ratio), and how many weeks."""
        w = self.weights()
        pts = []
        for wid in {r["week_id"] for r in res}:
            sv = self.survey(wid)
            for r in res:
                if r["week_id"] != wid or r["blended"]:
                    continue
                tops = (sv.get(r["grade"]) or {}).get("prices") or []
                if tops:
                    pts.append(math.log(r["price"] / statistics.median(tops)))
        if len(pts) < 4 or not self.k["learn"]:
            return {"shade": self.k["shade"], "sd": self.k["survey_sd"], "learned": False, "n": len(pts)}
        return {"shade": statistics.mean(pts), "sd": max(0.03, statistics.pstdev(pts)), "learned": True, "n": len(pts)}

    def estimate(self, week_id: int | None = None) -> dict:
        m = self.m
        w = self.db.one("SELECT * FROM weeks WHERE id=?", (week_id,)) if week_id else m.week()
        wts = self.weights()
        res = [r for r in self.results() if r["week_id"] < w["id"]]          # only what was known before this week
        from datetime import timedelta
        from .clock import parse
        week_end = (parse(w["anchor"]) + timedelta(days=7)).strftime("%Y-%m-%d")
        refs = [r for r in self.references() if r["date"][:10] < week_end]      # only prices known by then
        ref = refs[-1]["price"] if refs else None
        if not res and not ref:
            return {"week": w["label"], "ready": False, "why": "No reference price and no auction results yet. "
                                                              "Add a reference price on the Price page.", "grades": {}}
        weeks = [r["id"] for r in self.db.q("SELECT id FROM weeks WHERE id<? ORDER BY id", (w["id"],))]
        base = math.log(ref) if ref else math.log(res[0]["beq"])
        fit = self.fit(res, base, weeks)
        by = {}
        for r in res:
            by.setdefault(r["week_id"], []).append(r)
        obs = [self._obs(by.get(x), fit["r"]) for x in weeks]
        steps, _ = self._filter(obs, base, fit["q"])
        level, var = (steps[-1][2], steps[-1][3]) if steps else (base, PRIOR_P0 ** 2)
        f_mu, f_var = level, var + fit["q"] ** 2                              # one week ahead
        # a reference price typed in this week counts as its own reading
        ref_now = [r for r in refs if r["date"][:10] >= w["anchor"][:10]]
        if ref_now:
            y, R = math.log(ref_now[-1]["price"]), self.k["ref_r"] ** 2
            K = f_var / (f_var + R)
            f_mu, f_var = f_mu + K * (y - f_mu), (1 - K) * f_var
        shade = self.shading(res)
        sv = self.survey(w["id"])
        sup = self.supply(w["id"])
        # elasticity: ridge regression of past one-week-ahead errors on log(supply/demand), pulled towards the prior
        b_info = self.elasticity(res, steps, weeks)
        last, last_any = {}, None
        for r in res:
            last[r["grade"]] = r
            last_any = r
        lw = res[-1]["week_id"] if res else None
        lw_rows = [r for r in res if r["week_id"] == lw]
        farmers = {r["g"]: r["n"] for r in self.db.q("SELECT prelim_grade g, COUNT(DISTINCT farmer_id) n FROM lots WHERE week_id=? "
                                                    "AND status NOT IN ('withdrawn','cancelled') GROUP BY prelim_grade", (w["id"],))}
        out = {"week": w["label"], "ready": True, "reference": ref_now[-1] if ref_now else (refs[-1] if refs else None),
               "fit": fit, "shade": shade, "elasticity": b_info, "weights": wts, "level_beq": round(math.exp(level), 4),
               "grades": {}}
        for g in GRADES:
            lad = math.log(wts[g] / wts["B"])
            mu, v = f_mu + lad, f_var
            env = {"kalman": math.exp(mu), "sigma": math.sqrt(v), "ladder": wts[g] / wts["B"], "w_buyers": 0.0,
                   "buyers": None, "buyers_top": None, "beta": b_info["b"], "cap": self.k["cap"], "pressure": 0.0,
                   "reference": refs[-1]["price"] if refs else None, "rain": 1.0 if self.db.flag("rain_forecast") else 0.0}
            parts = [{"step": "Market level (Kalman)", "value": _money(math.exp(mu)),
                      "detail": f"grade B equivalent {_money(math.exp(f_mu))} x grade {g} ladder {wts[g] / wts['B']:.2f}",
                      "sd_pct": round(math.sqrt(v) * 100, 1)}]
            d = sv.get(g) or {}
            if d.get("prices"):
                top = statistics.median(d["prices"])
                y, R = math.log(top) + shade["shade"], shade["sd"] ** 2
                K = v / (v + R)
                env.update(buyers=math.exp(y), buyers_top=top, w_buyers=K)
                mu, v = mu + K * (y - mu), (1 - K) * v
                parts.append({"step": "This week's buyers", "value": _money(math.exp(mu)),
                              "detail": f"{len(d['buyers'])} buyer(s) said up to median {_money(top)}; buyers here usually end "
                                        f"{abs(shade['shade']) * 100:.1f}% {'below' if shade['shade'] < 0 else 'above'} that "
                                        f"({'learned' if shade['learned'] else 'starting assumption'}); weight {K * 100:.0f}%",
                              "sd_pct": round(math.sqrt(v) * 100, 1)})
            dem = (d.get("kg") or 0) + (sv.get("any") or {}).get("kg", 0) * (sup[g] / max(1.0, sum(sup.values())))
            adj = 0.0
            if dem and sup[g]:
                ratio = sup[g] / dem
                env["pressure"] = math.log2(ratio)
                adj = max(-self.k["cap"], min(self.k["cap"], -b_info["b"] * math.log2(ratio)))
                mu += math.log(1 + adj)
                parts.append({"step": "Supply and demand", "value": _money(math.exp(mu)),
                              "detail": f"{sup[g]:,.0f} kg offered vs {dem:,.0f} kg asked for ({ratio:.1f}x): "
                                        f"{adj * 100:+.1f}% at elasticity {b_info['b']:.2f} "
                                        f"({'learned' if b_info['learned'] else 'starting assumption'})"})
            sd = math.sqrt(v)
            price = math.exp(mu)
            env.update(supply=sup[g], demand=dem, standard=price, last=(last.get(g) or {}).get("price"),
                       avg4=self._avg4(res, g), farmers=farmers.get(g, 0),
                       nbuyers=len((d.get("buyers") or set()) | ((sv.get("any") or {}).get("buyers") or set())))
            if self._tree is not None:
                from . import price_formula as pf
                val = pf.evaluate(self._tree, {**env, **self.formula["params"]})
                if math.isfinite(val) and pf.LOW <= val <= pf.HIGH:
                    mu += math.log(val / price)
                    price = val
                    parts.append({"step": "Your formula", "value": _money(val),
                                  "detail": f"the formula set in Settings, from Dure's standard {_money(env['standard'])}"})
                else:
                    parts.append({"step": "Your formula", "value": _money(price), "fallback": True,
                                  "detail": "the formula could not be worked out this week" if not math.isfinite(val) else
                                            f"the formula gave {_money(val)}, outside $0.20-25/kg; Dure used its standard estimate"})
            out.setdefault("env", {})[g] = {k: (None if x is None else round(float(x), 4)) for k, x in env.items()}
            lr = last.get(g)
            if (not lr or lr["week_id"] != lw) and lw_rows:
                # no result for this grade last week: last week's results on the B scale, through the grade ladder
                kgw = [max(1.0, x["kg"] or 1.0) for x in lw_rows]
                beq = math.exp(sum(math.log(x["beq"]) * k for x, k in zip(lw_rows, kgw)) / sum(kgw))
                lr = {"price": round(beq * wts[g] / wts["B"], 2), "week": lw_rows[0]["week"], "equiv": True}
            out["grades"][g] = {"price": round(price, 2), "low": round(math.exp(mu - Z80 * sd), 2),
                                "high": round(math.exp(mu + Z80 * sd), 2), "sd_pct": round(sd * 100, 1),
                                "last": lr["price"] if lr else None, "last_week": lr["week"] if lr else None,
                                "last_equiv": bool(lr and lr.get("equiv")),
                                "trend_pct": round((price / lr["price"] - 1) * 100, 1) if lr else None,
                                "supply_kg": round(sup[g]), "demand_kg": round(dem), "steps": parts,
                                "history": sum(1 for r in res if r["grade"] == g)}
        # A better grade never gets a lower baseline than a worse one: buyers would bid it the other way round.
        # Survey and supply adjustments can cross the grades in a thin week; the better grade is lifted to at least
        # the worse one's level (pool-adjacent violators on the ladder-normalised prices).
        gs = [g for g in GRADES if g in out["grades"]]
        for hi_g, lo_g in zip(gs, gs[1:]):
            hi, lo = out["grades"][hi_g], out["grades"][lo_g]
            if hi["price"] < lo["price"]:
                ratio = wts[hi_g] / wts[lo_g] if wts.get(lo_g) else 1.0
                floor = round(max(lo["price"], lo["price"] * min(ratio, 1.03)), 2)
                k = floor / hi["price"]
                hi.update(price=floor, low=round(hi["low"] * k, 2), high=round(hi["high"] * k, 2))
                hi["steps"] = list(hi["steps"]) + [{"step": "Grade order", "value": _money(floor),
                                                     "detail": f"kept at or above grade {lo_g} ({_money(lo['price'])}): a better grade is "
                                                               f"never priced below a worse one"}]
        return out

    @staticmethod
    def _avg4(res: list[dict], g: str):
        by = {}
        for r in res:
            if r["grade"] == g:
                by.setdefault(r["week_id"], []).append(r["price"])
        wk = sorted(by)[-4:]
        return statistics.mean(statistics.mean(by[w]) for w in wk) if wk else None

    def elasticity(self, res, steps, weeks) -> dict:
        pts = []
        idx = {wid: i for i, wid in enumerate(weeks)}
        for r in res:
            if r["blended"] or r["week_id"] not in idx or not steps:
                continue
            sv = self.survey(r["week_id"])
            d = (sv.get(r["grade"]) or {}).get("kg")
            s = self.supply(r["week_id"]).get(r["grade"])
            if d and s:
                pred = steps[idx[r["week_id"]]][0]                       # what the filter expected before the result
                pts.append((math.log2(s / d), math.log(r["beq"]) - pred))
        if len(pts) < 6 or not self.k["learn"]:
            return {"b": self.k["beta"], "learned": False, "n": len(pts)}
        lam = (0.02 / B_SD) ** 2 * len(pts)                              # ridge towards the prior
        sxx = sum(x * x for x, _ in pts)
        sxy = sum(x * y for x, y in pts)
        b = (-sxy + lam * self.k["beta"]) / (sxx + lam)
        return {"b": round(max(0.0, min(0.4, b)), 3), "learned": True, "n": len(pts)}

    # ------------------------------------------------------------------ history and honesty
    def history(self) -> dict:
        """Week by week: what Dure expected before the auction (walk-forward) and what happened."""
        rows = []
        all_res = self.results()
        weeks = self.db.q("SELECT id, label FROM weeks ORDER BY id")
        hits = n = 0
        abs_err = []
        for w in weeks:
            got = [r for r in all_res if r["week_id"] == w["id"]]
            try:
                est = self.estimate(w["id"])
            except Exception:
                est = {"grades": {}}
            row = {"week": w["label"], "grades": {}}
            for g in GRADES:
                e = (est.get("grades") or {}).get(g)
                act = next((r["price"] for r in got if r["grade"] == g), None)
                row["grades"][g] = {"est": e and e["price"], "low": e and e["low"], "high": e and e["high"], "actual": act}
                if e and act:
                    n += 1
                    hits += e["low"] <= act <= e["high"]
                    abs_err.append(abs(act / e["price"] - 1))
            mixed = next((r for r in got if r["grade"] == "mixed"), None)
            row["mixed"] = mixed and mixed["price"]
            rows.append(row)
        return {"weeks": rows, "coverage": round(hits / n, 2) if n else None, "checked": n,
                "mean_error_pct": round(statistics.mean(abs_err) * 100, 1) if abs_err else None}
