"""Dure's voice: what Dure says to a farmer, in plain words, from the market's own numbers.

Design rules (they apply to every text a farmer gets):
  - People, not codes. A farmer hears about "your 40 kg of grade B coffee from Monday", never about S-0412.
    The only number a farmer must keep is the pickup code they show the driver, and it is called that.
  - Every fact comes from the market: prices from the reference-price engine, the pool from the lots, weather from
    the forecast, a farmer's history from their own sales. If a fact is missing, Dure says it does not know yet.
  - Advice is advice. Dure lays out the reasons on each side and ends with "your call"; it never decides for a
    farmer and never promises a price.
  - Short enough for SMS (aim under 3 messages), warm, and varied: the same question asked twice does not get the
    same robotic sentence.
  - Out of its lane, Dure says so briefly and points to what it can do. Complaints go to a person.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta

from .clock import parse

GRADES = "ABC"
DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def money(v: float | None) -> str:
    return "?" if v is None else f"${v:,.2f}"


def kgs(v: float | None) -> str:
    return "?" if v is None else f"{v:,.0f} kg"


def pct(v: float) -> str:
    return f"{abs(v):.0f}%"


def when(m, t: datetime) -> str:
    """'today 18:00', 'tomorrow 08:00', 'Thursday 12:00'."""
    d = (t.date() - m.now.date()).days
    day = "today" if d == 0 else "tomorrow" if d == 1 else "yesterday" if d == -1 else DAYS[t.weekday()]
    return f"{day} {t:%H:%M}"


def pick(seed: str, options: list[str]) -> str:
    """A stable but varied choice: the same message gets the same wording, different messages differ."""
    h = int(hashlib.sha256(seed.encode()).hexdigest()[:8], 16)
    return options[h % len(options)]


class Talk:
    def __init__(self, m):
        self.m, self.db = m, m.db

    # ------------------------------------------------------------------ facts
    def prices(self) -> dict:
        from .pricing import estimate
        try:
            return estimate(self.m)
        except Exception:
            return {"grades": {}}

    def weather(self) -> dict | None:
        return self.db.flag("weather")

    def rain_days(self) -> list[str]:
        w = self.weather() or {}
        out = []
        for i, d in enumerate((w.get("days") or [])[:4]):
            if d.get("rain_prob", 0) >= 60 or d.get("rain_mm", 0) >= 8:
                dt = datetime.strptime(d["date"], "%Y-%m-%d")
                out.append("today" if i == 0 else "tomorrow" if i == 1 else DAYS[dt.weekday()])
        return out

    def buyers_this_week(self) -> list[dict]:
        w = self.m.week()
        return self.db.q("SELECT DISTINCT p.id, p.name FROM demand d JOIN participants p ON p.id=d.buyer_id "
                         "WHERE d.week_id=? AND d.kg>0", (w["id"],))

    def pool(self) -> dict:
        w = self.m.week()
        r = self.db.one("SELECT COALESCE(SUM(kg),0) kg, COUNT(DISTINCT farmer_id) farms FROM lots WHERE week_id=? "
                        "AND status IN ('offered','in_auction')", (w["id"],))
        return {"kg": r["kg"] or 0, "farms": r["farms"] or 0, "target": self.m.s.guardrails.min_auction_kg}

    def open_lots(self, p) -> list[dict]:
        # coffee still under way, plus the last week's finished ones (a NO or no buyer) so a question about them
        # still gets an answer; older finished lots are history
        since = (self.m.now - timedelta(days=7)).strftime("%Y-%m-%d %H:%M")
        return self.db.q("SELECT * FROM lots WHERE farmer_id=? AND (status IN "
                         "('offered','in_auction','priced','yes','picked','inspected') OR "
                         "(status IN ('unsold','no') AND updated_at>=?)) ORDER BY id DESC LIMIT 4", (p["id"], since))

    def past(self, p, n: int = 6) -> list[dict]:
        return self.db.q("SELECT l.kg, COALESCE(l.final_grade,l.prelim_grade) g, s.price, s.amount, s.status, s.paid_at "
                         "FROM settlements s JOIN lots l ON l.id=s.lot_id WHERE s.farmer_id=? ORDER BY s.id DESC LIMIT ?",
                         (p["id"], n))

    def grade_of(self, p, lot: dict | None = None) -> str:
        if lot:
            return lot.get("photo_grade") or lot.get("prelim_grade") or "B"
        ls = self.open_lots(p)
        if ls:
            return ls[0].get("photo_grade") or ls[0]["prelim_grade"] or "B"
        ps = self.past(p, 3)
        return ps[0]["g"] if ps else "B"

    def band(self, g: str) -> tuple[float, float, float] | None:
        e = (self.prices().get("grades") or {}).get(g)
        return (e["low"], e["price"], e["high"]) if e else None

    def describe(self, l: dict) -> str:
        g = l.get("final_grade") or l.get("photo_grade") or l.get("prelim_grade")
        t = parse(l["created_at"]) if l.get("created_at") else None
        day = ""
        if t:
            day = DAYS[t.weekday()]
            if (self.m.now - t).days >= 6:          # older than a week: "from Monday" would be the wrong Monday
                day += f" {t.day} {t:%b}"
        return f"your {kgs(l.get('final_kg') or l['kg'])} of grade {g} {self.m.s.crop}" + (f" from {day}" if day else "")

    def schedule(self) -> dict:
        w = self.m.week()
        return self.m.times(w)

    def pickup_place(self, p) -> str:
        return p.get("pickup_point") or "your pickup point"

    # ------------------------------------------------------------------ status of a farmer's coffee
    def lot_story(self, p, l: dict) -> str:
        t = self.schedule()
        d = self.describe(l)
        st = l["status"]
        if st == "offered":
            ph = self.m.week()["phase"]
            nxt = (f"Offers close {when(self.m, t['intake_close'])} and buyers bid {when(self.m, t['bidding_open'])}."
                   if ph in ("pre", "intake") else "It goes into the next auction.")
            photo = (f" Your photo looked like grade {l['photo_grade']}." if l.get("photo_grade") else
                     " A photo of the beans would give buyers a first look at the grade.")
            return f"{d[0].upper() + d[1:]} is in this pool.{photo} {nxt} I'll text you the price."
        if st == "in_auction":
            return (f"Buyers are bidding on {d} right now. The result comes {when(self.m, t['round2_close'])}; "
                    f"I'll text you the price right after (the same for everyone with your grade).")
        if st == "priced":
            est = (l["offered_price"] or 0) * l["kg"]
            vc = self._vote_close(l)
            return (f"Buyers offered {money(l['offered_price'])}/kg for {d}, about {money(est)} in total. "
                    f"Reply YES to sell or NO to keep it" + (f", by {when(self.m, vc)}." if vc else "."))
        if st == "yes":
            code = f" Show the driver your pickup code {l['pickup_code']}." if l.get("pickup_code") else ""
            return (f"{d[0].upper() + d[1:]} is sold at {money(l['offered_price'])}/kg. Pickup is "
                    f"{when(self.m, t['pickup'])} at {self.pickup_place(p)}.{code}")
        if st == "picked":
            return f"The driver has collected {d}. It is weighed and checked at intake; I'll text you the result."
        if st == "inspected":
            s = self.db.one("SELECT * FROM settlements WHERE lot_id=?", (l["id"],))
            if s:
                return (f"{d[0].upper() + d[1:]} was checked: {kgs(s['kg'])} at {money(s['price'])}/kg, "
                        f"{money(s['amount'])} for you. " + ("Paid." if s["status"] == "paid" else "Payment is on its way."))
            return f"{d[0].upper() + d[1:]} was checked at intake. Payment follows."
        if st == "unsold":
            why = f" {l['unsold_reason']}" if l.get("unsold_reason") else ""
            return (f"No buyer took {d} this time.{why} The coffee is yours again; to try the next auction, offer it "
                    f"again when the next pool opens.")
        if st == "no":
            return f"You chose to keep {d}. Nothing more to do; you're free to sell it anywhere."
        return f"{d[0].upper() + d[1:]}: {st}."

    # ------------------------------------------------------------------ "why only this price?": check it against the record
    def price_check(self, p, text: str = "") -> tuple[str, bool] | None:
        """A farmer questioning their price gets the facts from their own record: this price, the last one, the grade
        each was, and (if it did fall) why, from the auction's own numbers. Returns (reply, fell) or None when the
        farmer has no priced coffee to compare. It explains; it never changes a price."""
        import re
        rows = self.db.q("SELECT l.*, w.label wk, a.result res FROM lots l JOIN weeks w ON w.id=l.week_id "
                         "LEFT JOIN auctions a ON a.id=l.auction_id WHERE l.farmer_id=? AND l.offered_price IS NOT NULL "
                         "ORDER BY l.id DESC LIMIT 2", (p["id"],))
        if not rows:
            return None
        cur, prev = rows[0], (rows[1] if len(rows) > 1 else None)
        low = (text or "").lower()
        g = cur.get("final_grade") or cur["prelim_grade"]
        pc = cur["offered_price"]
        out = [f"{self.describe(cur)[0].upper() + self.describe(cur)[1:]} got {money(pc)}/kg in {cur['wk']}, "
               f"the same price as everyone with grade {g} in that pool."]
        fell = False
        if prev:
            pg = prev.get("final_grade") or prev["prelim_grade"]
            pp = prev["offered_price"]
            if pg != g:
                out.append(f"Last time ({prev['wk']}) your coffee was grade {pg} at {money(pp)}/kg. Grade {g} sells "
                           f"{'higher' if g < pg else 'lower'} than grade {pg}, so the two prices are not the same kind.")
                # a different grade is not a fall in the price: fell stays False
            elif pc >= pp + 0.005:
                out.append(f"That is up from {money(pp)}/kg last time ({prev['wk']}).")
            elif pc <= pp - 0.005:
                fell = True
                out.append(f"That is down from {money(pp)}/kg last time ({prev['wk']}).")
            else:
                out.append(f"That is the same as last time ({prev['wk']}).")
        if fell:
            try:
                b = json.loads(cur["res"] or "{}").get(self.m.book_of(cur)) or {}
            except (ValueError, TypeError):
                b = {}
            why = []
            if b.get("supply_kg") and b.get("sold_kg") is not None:
                why.append(f"the pool had {kgs(b['supply_kg'])} of grade {g} and buyers took {kgs(b['sold_kg'])}")
            if b.get("bidders"):
                why.append(f"{b['bidders']} buyer{'s' if b['bidders'] != 1 else ''} bid")
            if why:
                out.append("In that auction " + " and ".join(why) + ".")
        if re.search(r"\b(sack|sacks|bag|bags)\b", low):
            out.append(f"Prices are per kg: a 50 kg sack at {money(pc)}/kg is about {money(pc * 50)}.")
        return " ".join(out), fell

    def _vote_close(self, l):
        au = self.db.one("SELECT result FROM auctions WHERE id=?", (l["auction_id"],)) if l.get("auction_id") else None
        try:
            return parse(json.loads(au["result"])["_pricing"]["vote_close"]) if au and au["result"] else None
        except (KeyError, ValueError, TypeError):
            return None

    # ------------------------------------------------------------------ answers by topic
    def answer(self, p, topic: str | None, text: str, seed: str = "") -> str:
        fn = getattr(self, f"a_{topic}", None) if topic else None
        if not fn:
            return self.a_how_it_works(p, text, seed)
        return fn(p, text, seed or text)

    def a_my_offer(self, p, text, seed):
        ls = self.open_lots(p)
        if not ls:
            last = self.past(p, 1)
            if last:
                s = last[0]
                return (f"You have no coffee on offer right now. Your last sale was {kgs(s['kg'])} of grade {s['g']} at "
                        f"{money(s['price'])}/kg ({'paid' if s['status'] == 'paid' else 'payment on its way'}). "
                        f"When you have more, just tell me how much.")
            return "You have no coffee on offer right now. When you're ready, just tell me how much you have, e.g. '60 kg'."
        if len(ls) >= 2 and all(l["status"] == "offered" for l in ls[:3]):
            t = self.schedule()
            names = " and ".join(self.describe(l) for l in ls[:3])
            return (f"Both are in this pool: {names}. Offers close {when(self.m, t['intake_close'])} and buyers bid "
                    f"{when(self.m, t['bidding_open'])}; I'll text you the price." if len(ls) == 2 else
                    f"All in this pool: {names}. Buyers bid {when(self.m, t['bidding_open'])}; I'll text you the prices.")
        return " ".join(self.lot_story(p, l) for l in ls[:2])

    def a_price_now(self, p, text, seed):
        pr = self.prices().get("grades") or {}
        if not pr:
            return ("This week's price isn't worked out yet: there is no reference price or past auction to go on. "
                    "The auction will set it; I'll text you the result.")
        g = self.grade_of(p)
        e = pr.get(g)
        ls = self.open_lots(p)
        # a price is waiting for this farmer's YES or NO: compare it with Dure's estimate for that grade
        waiting = next((l for l in ls if l["status"] == "priced" and l.get("offered_price")), None)
        if waiting:
            gw = self.grade_of(p, waiting)
            ew, off = pr.get(gw), waiting["offered_price"]
            if ew:
                where = ("above" if off > ew["high"] else "inside" if off >= ew["low"] else "below")
                return (f"Buyers offered {money(off)}/kg for {self.describe(waiting)}. Dure expected grade {gw} at about "
                        f"{money(ew['low'])}-{money(ew['high'])}/kg this week, so the offer is {where} that range. "
                        f"It is your choice: reply YES to sell or NO to keep the coffee.")
        if e:
            other = [f"grade {gg} {money(pr[gg]['low'])}-{money(pr[gg]['high'])}" for gg in GRADES if gg in pr and gg != g]
            mine = ""
            if ls:
                kg = ls[0]["kg"]
                mine = f" For your {kgs(kg)} that would be roughly {money(e['low'] * kg)}-{money(e['high'] * kg)}."
            return (f"This week grade {g} looks like about {money(e['low'])}-{money(e['high'])}/kg." + mine +
                    (f" Other grades: {', '.join(other)}." if other else "") +
                    " That's Dure's estimate from recent auctions and what buyers told us; the auction sets the real price.")
        lines = [f"grade {gg} about {money(pr[gg]['low'])}-{money(pr[gg]['high'])}/kg" for gg in GRADES if gg in pr]
        return ("This week " + "; ".join(lines) + "." +
                " That's Dure's estimate from recent auctions and what buyers told us; the auction sets the real price.")

    def a_price_why(self, p, text, seed):
        import re
        if re.search(r"\b(this|my|only|last (week|time))\b", text.lower()):
            chk = self.price_check(p, text)     # "why only this price?" is about their own price: start from the record
            if chk:
                return chk[0]
        pr = self.prices()
        g = self.grade_of(p)
        e = (pr.get("grades") or {}).get(g)
        if not e:
            return "There aren't enough auction results yet to explain the price. After this week's auction I'll know more."
        low = text.lower()
        parts = []
        if e.get("last") and e.get("trend_pct") is not None:
            tr = e["trend_pct"]
            move = "up from" if tr >= 1.5 else "down from" if tr <= -1.5 else "about the same as"
            asked = ("up" if any(w in low for w in ("jump", "up", "rise", "rose", "high", "expensive")) else
                     "down" if any(w in low for w in ("drop", "down", "fell", "fall", "low", "cheap")) else None)
            fix = f"Actually, grade {g} is {move} last week. " if asked and asked != move.split()[0] and move != "about the same as" else ""
            parts.append(fix + (f"Grade {g} is about {money(e['price'])}/kg this week, {move} last week's "
                                f"{money(e['last'])}" + (f" ({'+' if tr > 0 else '-'}{pct(tr)})." if abs(tr) >= 1.5 else ".")))
        else:
            parts.append(f"Grade {g} is about {money(e['price'])}/kg this week.")
        steps = {s["step"]: s for s in (pr.get("full", {}).get("grades", {}).get(g, {}).get("steps") or [])}
        why = []
        b = self.buyers_this_week()
        if "This week's buyers" in steps:
            why.append(f"{len(b)} buyer{'s' if len(b) != 1 else ''} told us what they'd pay this week")
        elif b:
            why.append(f"{len(b)} buyer{'s' if len(b) != 1 else ''} asked for coffee this week")
        else:
            why.append("no buyer has told us their price yet, so it rests on recent auctions")
        sd = steps.get("Supply and demand")
        if sd:
            sup, dem = e.get("supply_kg") or 0, e.get("demand_kg") or 0
            if sup and dem:
                if sup > dem * 1.2:
                    why.append(f"there's more grade {g} on offer ({kgs(sup)}) than buyers asked for ({kgs(dem)}), which holds prices back")
                elif sup < dem * 0.8:
                    why.append(f"buyers want more grade {g} ({kgs(dem)}) than is on offer ({kgs(sup)}), which pushes prices up")
                else:
                    why.append("supply and demand are about even")
        rd = self.rain_days()
        if rd:
            why.append(f"rain is likely {', '.join(rd[:2])}, which can slow trucks")
        parts.append("Behind it: " + "; ".join(why) + ".")
        if "who" in low and ("set" in low or "decide" in low):
            parts.append("Dure doesn't set the price: buyers bid in the auction and the best bids win. "
                         "Dure's estimate is a guide for you and for the opening price.")
        elif any(w in low for w in ("neighbour", "neighbor", "middleman", "trader", "town", "gleno", "dili")):
            parts.append("Prices differ by grade and by week; the grade is checked by hand at pickup. "
                         "A trader's cash price may not include the grade premium Dure's buyers pay for A.")
        return " ".join(parts)

    def a_forecast(self, p, text, seed):
        hist = [r for r in self._recent_results() if r["grade"] in GRADES or r["grade"] == "mixed"][-6:]
        g = self.grade_of(p)
        e = (self.prices().get("grades") or {}).get(g)
        out = [pick(seed, ["Nobody can know next week's price for sure.", "Nobody can promise next week's price.",
                           "I can't predict next week's price, and nobody honestly can."])]
        if hist:
            ps = [r["price"] for r in hist]
            out.append(f"Over the last {len(hist)} auctions results ranged {money(min(ps))}-{money(max(ps))}/kg.")
        if e:
            out.append(f"This week grade {g} looks like {money(e['low'])}-{money(e['high'])}/kg.")
        rd = self.rain_days()
        if rd:
            out.append(f"Rain is likely {', '.join(rd[:2])}: beans stored wet can lose a grade (A to B is about 11% less), "
                       f"which matters more than small price moves.")
        out.append("Your call.")
        return " ".join(out)

    def a_sell_or_wait(self, p, text, seed):
        g = self.grade_of(p)
        e = (self.prices().get("grades") or {}).get(g)
        pro, con = [], []
        if e and e.get("trend_pct") is not None:
            tr = e["trend_pct"]
            if tr >= 2:
                pro.append(f"grade {g} is up {pct(tr)} on last week ({money(e['last'])})")
            elif tr <= -2:
                con.append(f"grade {g} is down {pct(tr)} this week; it may recover, but nobody knows")
            else:
                con.append(f"the price is close to last week's ({money(e['last'])}), so there's no rush")
        ps = self.past(p, 6)
        if e and ps:
            avg = sum(x["price"] for x in ps) / len(ps)
            if e["price"] >= avg + 0.03:
                pro.append(f"this week's estimate is above your recent average of {money(avg)}")
            elif e["price"] <= avg - 0.03:
                con.append(f"this week's estimate is below your recent average of {money(avg)}")
        rd = self.rain_days()
        if rd:
            pro.append(f"rain is likely {', '.join(rd[:2])}; beans kept in wet weather risk mould and a lower grade")
        else:
            con.append("the weather looks dry, so well-dried beans keep safely for a while")
        ask = self._my_ask(p)
        if e and ask and ask > e["high"]:
            con.append(f"your minimum {money(ask)} is above this week's likely range, so it may not sell anyway")
        sc = len(pro) - len(con)
        lean = ("On this week's numbers, selling now looks a little stronger than waiting." if sc > 0 else
                "On this week's numbers, waiting a week is reasonable." if sc < 0 else
                "It's close; neither choice is clearly better.")
        t = self.schedule()
        ph = self.m.week()["phase"]
        cost = (f"If you wait, you miss this week's pool (offers close {when(self.m, t['intake_close'])}); the next one opens Monday."
                if ph in ("pre", "intake") else "This week's pool has closed; any offer now goes into next week's auction.")
        body = []
        if pro:
            body.append("For selling now: " + "; ".join(pro) + ".")
        if con:
            body.append("For waiting: " + "; ".join(con) + ".")
        return " ".join([lean] + body + [cost, "Your call."])

    def a_buyers(self, p, text, seed):
        b = self.buyers_this_week()
        allb = self.db.val("SELECT COUNT(*) FROM participants WHERE role='buyer' AND active=1")
        if not b:
            return (f"{allb} buyers are registered with Dure; none has told us this week's needs yet. "
                    "They bid in the auction after offers close.")
        names = ", ".join(x["name"] for x in b[:5])
        low = text.lower()
        extra = ""
        if any(w in low for w in ("most", "best", "highest", "pays")):
            top = self.db.one("SELECT p.name, AVG(a.price) ap FROM allocations a JOIN participants p ON p.id=a.buyer_id "
                              "WHERE a.dropped=0 GROUP BY a.buyer_id ORDER BY ap DESC LIMIT 1")
            if top:
                extra = f" Over past auctions {top['name']} paid the highest average ({money(top['ap'])}/kg), but each auction is new."
        elif any(w in low for w in ("few", "only", "less")):
            extra = (f" Fewer buyers usually means less competition in the auction." if len(b) < 3 else
                     " That's a normal number for this market.")
        return f"{len(b)} buyer{'s' if len(b) != 1 else ''} asked for coffee this week: {names}.{extra} The auction decides who buys."

    def a_weather(self, p, text, seed):
        w = self.weather()
        if not w or not w.get("days"):
            return "I don't have a weather forecast right now. I'll text you if heavy rain is coming."
        now = w.get("now") or {}
        days = w["days"][:4]
        lines = []
        if now.get("text"):
            lines.append(f"Now: {now['text']}" + (f", {now['temp']:.0f} degrees" if now.get("temp") is not None else "") + ".")
        fc = []
        for i, d in enumerate(days[:3]):
            dt = datetime.strptime(d["date"], "%Y-%m-%d")
            nm = "Today" if i == 0 else "Tomorrow" if i == 1 else DAYS[dt.weekday()]
            fc.append(f"{nm} {'rain likely' if d['rain_prob'] >= 60 else 'some rain possible' if d['rain_prob'] >= 35 else 'mostly dry'}"
                      + (f" ({d['rain_mm']:.0f} mm)" if d.get("rain_mm", 0) >= 3 else ""))
        lines.append("; ".join(fc) + ".")
        rd = self.rain_days()
        low = text.lower()
        if any(x in low for x in ("road", "truck", "bridge", "drive", "landslide")):
            lines.append("I don't get road reports; the driver texts me if a road is blocked, and I'll tell you if pickup moves."
                         if not rd else "Heavy rain can slow the trucks; if pickup has to move I'll text you.")
        if rd:
            lines.append("Keep drying beans under cover and don't bag them damp.")
        elif any(x in low for x in ("dry", "drying", "sun")):
            lines.append("Good days for drying: spread the beans thin and turn them often.")
        return " ".join(lines) + f" (Forecast: {w.get('source', 'weather service')}.)"

    def a_quality(self, p, text, seed):
        low = text.lower()
        ls = [l for l in self.open_lots(p) if l.get("photo_grade")]
        out = []
        if ls:
            l = ls[0]
            out.append(f"Your photo looked like grade {l['photo_grade']} ({round((l.get('photo_conf') or 0) * 100)}% sure). "
                       "A photo is only a first look: a person checks every sack at pickup, and that decides the pay.")
        pr = (self.prices().get("grades") or {})
        if "A" in pr and "B" in pr:
            out.append(f"This week A is about {money(pr['A']['price'])}/kg and B about {money(pr['B']['price'])}/kg.")
        if any(w in low for w in ("who", "check", "decide", "inspector")):
            out.append("At pickup an inspector weighs the sacks and counts defects in a sample; a sealed sample is kept in case you disagree.")
        out.append("The grade depends on black, sour, mouldy, insect-damaged and broken beans and on moisture. "
                   "Pick only ripe red cherries, dry on a raised bed or tarp, and sort out dark and broken beans before bagging.")
        return " ".join(out)

    def a_pool(self, p, text, seed):
        pl = self.pool()
        t = self.schedule()
        ph = self.m.week()["phase"]
        if ph in ("pre", "intake"):
            full = pl["kg"] >= pl["target"]
            return (f"This week's pool has {kgs(pl['kg'])} from {pl['farms']} farm{'s' if pl['farms'] != 1 else ''}"
                    + (" - enough for the auction." if full else f" (the auction needs about {kgs(pl['target'])}).")
                    + f" Offers close {when(self.m, t['intake_close'])}; buyers bid {when(self.m, t['bidding_open'])}"
                    f" until {when(self.m, t['round2_close'])}.")
        if ph == "auction":
            return f"The auction is on now; bidding closes {when(self.m, t['round2_close'])}. New offers go into next week's pool."
        return "This week's auction is done. New offers go into next week's pool, which opens Monday."

    def a_pickup(self, p, text, seed):
        low = text.lower()
        sold = [l for l in self.open_lots(p) if l["status"] == "yes"]
        t = self.schedule()
        if any(w in low for w in ("code", "forgot", "lost")):
            if sold and sold[0].get("pickup_code"):
                return f"Your pickup code is {sold[0]['pickup_code']}. Show it to the driver when you hand over the sacks."
            return "You get a pickup code when you agree to sell. You don't have one waiting right now."
        if any(w in low for w in ("son", "daughter", "wife", "husband", "brother", "someone", "neighbour", "neighbor")):
            return ("Yes - anyone can hand over the sacks if they show the driver your pickup code. "
                    "Keep the code private: whoever has it can hand over your coffee.")
        if any(w in low for w in ("bag", "sack")) and "own" in low:
            return "Please bring the coffee in your own clean sacks; the driver weighs them at the pickup point."
        if sold:
            l = sold[0]
            return (f"The truck collects {self.describe(l)} {when(self.m, t['pickup'])} at {self.pickup_place(p)}. "
                    f"Show the driver your pickup code {l['pickup_code']}." if l.get("pickup_code") else
                    f"The truck collects {self.describe(l)} {when(self.m, t['pickup'])} at {self.pickup_place(p)}.")
        return (f"Pickup is planned once coffee is sold. Your pickup point is {self.pickup_place(p)}; "
                "if you want a different place nearby, tell me.")

    def a_payment(self, p, text, seed):
        s = self.db.one("SELECT s.*, l.kg lkg FROM settlements s JOIN lots l ON l.id=s.lot_id WHERE s.farmer_id=? "
                        "ORDER BY s.id DESC LIMIT 1", (p["id"],))
        pr = [l for l in self.open_lots(p) if l["status"] == "priced"]
        low = text.lower()
        if pr and any(w in low for w in ("total", "how much", "will i get")):
            l = pr[0]
            return (f"At {money(l['offered_price'])}/kg your {kgs(l['kg'])} comes to about {money(l['offered_price'] * l['kg'])}. "
                    "The final amount follows the weight and grade checked at pickup.")
        how = "Dure pays by mobile money once the intake check is done, usually within a day or two of pickup. Farmers pay no fee."
        if any(w in low for w in ("wife", "son", "daughter", "number", "phone")):
            return how + " To send it to another number, the Dure officer has to confirm it with you by phone first."
        if not s:
            return how
        if s["status"] == "paid":
            return f"Your last payment, {money(s['amount'])} for {kgs(s['kg'])}, was paid ({s['method'] or 'mobile money'}). " + how
        return f"{money(s['amount'])} for your {kgs(s['kg'])} is checked and waiting to be paid. " + how

    def a_how_it_works(self, p, text, seed):
        t = self.schedule()
        return ("Dure sells your coffee together with your neighbours' so buyers compete for it. "
                "1) Tell me how much you have, e.g. '60 kg' (a photo helps). "
                f"2) Offers close {when(self.m, t['intake_close'])}; buyers bid after that. "
                "3) I text you the price: every farmer with the same grade gets the same price per kg. "
                "Reply YES to sell or NO to keep it. "
                "4) A truck collects it; you're paid after the check. Farmers pay no fee.")

    def a_fees(self, p, text, seed):
        return ("Farmers pay nothing to use Dure, not even the truck. Buyers pay Dure a small service fee and the transport. "
                "Your price is the price buyers bid in the auction.")

    def a_my_record(self, p, text, seed):
        ps = self.past(p, 50)
        rep = p.get("reputation")
        if not ps:
            return (f"You haven't sold through Dure yet. Your record starts at {rep:.0f}/100 and grows each time your coffee "
                    "matches what you said and you hand it over as agreed.")
        tot = sum(x["amount"] or 0 for x in ps)
        kg = sum(x["kg"] or 0 for x in ps)
        return (f"You've sold {kgs(kg)} through Dure in {len(ps)} sale{'s' if len(ps) != 1 else ''}, {money(tot)} in total. "
                f"Your record is {rep:.0f}/100: it rises when the checked grade matches your offer and you keep your word.")

    def a_care(self, p, text, seed):
        from .care import advise
        return advise(text, self.rain_days())

    # ------------------------------------------------------------------ the rest
    def suggestion(self, p, offer: dict) -> str:
        """Dure's suggestion with an offer: what this week looks like for this farmer's grade, from the numbers."""
        g = offer.get("grade") or self.m.prelim_grade(p, offer.get("dryness", "unknown"), None)
        e = (self.prices().get("grades") or {}).get(g)
        if not e:
            return ""
        bits = [f"with the offers and buyers' answers so far, grade {g} looks like {money(e['low'])}-{money(e['high'])}/kg"]
        ps = self.past(p, 6)
        if len(ps) == 1:
            bits.append(f"your last sale got {money(ps[0]['price'])}")
        elif ps:
            bits.append(f"your last {len(ps)} sales averaged {money(sum(x['price'] for x in ps) / len(ps))}")
        ask = offer.get("price")
        if ask:
            bits.append("your minimum is below that range, so it would very likely sell" if ask < e["low"] else
                        "your minimum is inside that range, so it would likely sell" if ask <= e["high"] else
                        "your minimum is above that range, so it may not sell this week")
        else:
            bits.append(f"a minimum around {money(e['low'])} would likely sell")
        rd = self.rain_days()
        if rd:
            bits.append(f"rain is likely {', '.join(rd[:2])}: keep the sacks dry")
        return "Dure's suggestion: " + " ".join(b[0].upper() + b[1:] + "." for b in bits)

    def complaint_ack(self, p, topic: str | None) -> str:
        what = {"payment": "your payment", "grade": "your grade", "pickup": "the pickup", "price": "the price",
                "service": "this"}.get(topic or "", "this")
        return (f"I'm sorry about {what}. I've passed your message to the Dure officer, who will call you by tomorrow. "
                "You don't need to send it again.")

    def off_topic(self, p, text, seed) -> str:
        return pick(seed, [
            "Sorry, I can only help with selling your coffee through Dure: prices, your offer, pickup, payment, "
            "weather for drying and coffee care.",
            "That's outside what I can help with. I can answer about coffee prices, your offer, buyers, pickup, payment, "
            "the weather and caring for your beans.",
        ])

    def greeting(self, p, text, seed) -> str:
        first = (p.get("name") or "").split(" ")[0]
        ls = self.open_lots(p)
        tail = (" " + self.lot_story(p, ls[0])) if ls else (" Have coffee to sell this week? Just tell me how much.")
        return pick(seed, [f"Hello {first}!", f"Good to hear from you, {first}!", f"Hi {first}!"]) + tail

    def thanks(self, p, text, seed) -> str:
        return pick(seed, ["You're welcome!", "Happy to help.", "Any time!"]) + pick(seed + "x", [
            "", " Good luck with the harvest.", " I'll text you when there's news."])

    def _my_ask(self, p):
        r = self.db.one("SELECT ask_price FROM lots WHERE farmer_id=? AND status IN ('offered','in_auction') "
                        "ORDER BY id DESC LIMIT 1", (p["id"],))
        return r["ask_price"] if r else None

    def _recent_results(self):
        from .price_engine import PriceEngine
        return PriceEngine(self.m).results()
