"""The Operator: makes the market's judgement calls.

Each tick the rule policy proposes actions. Each hour the AI brain (if a model is loaded)
proposes too. Depending on the brain mode:
  off     - rules only
  shadow  - rules act; the brain's proposals are logged and scored against the rules
  (an "active" mode that let the model act was removed: decisions go through Dure Mind and people)
Every proposal, from either source, passes the guardrails before anything happens.
"""
from __future__ import annotations

import json
from datetime import timedelta

from . import dispatch
from .ai.brain import Brain
from .clock import iso, parse
from .guardrails import check
from .market import Market, money


class Operator:
    def __init__(self, market: Market, brain: Brain | None = None):
        self.m = market
        self.brain = brain or Brain(None)
        market.operator = self
        from .brain import Brain as Conductor
        self.conductor = Conductor(self)          # the Dure Mind: acts alone only when safe, else hands over
        self._last_brain_hour: str | None = None

    # ------------------------------------------------------------------ logging & approvals
    def log(self, source, action, params, reason, verdict, executed=False, mode="acted", agreed=None, state=None) -> int:
        return self.m.db.x(
            "INSERT INTO decisions(created_at,source,mode,action,params,reason,verdict,executed,agreed,state) "
            "VALUES(?,?,?,?,?,?,?,?,?,?)",
            (self.m.nows(), source, mode, action, json.dumps(params or {}), reason, verdict, int(executed),
             None if agreed is None else int(agreed), json.dumps(state) if state else None))

    def request_approval(self, action: str, params: dict, reason: str, source: str = "rules") -> int | None:
        dup = self.m.db.one("SELECT id FROM approvals WHERE status='pending' AND action=? AND params=?",
                            (action, json.dumps(params, sort_keys=True)))
        if dup:
            return None
        did = self.log(source, action, params, reason, "approve")
        if action == "express_auction":
            self.m.db.set_flag("express_asked_day", self.m.now.strftime("%Y-%m-%d"), self.m.nows())     # one question a day, answered or not
        return self.m.db.x("INSERT INTO approvals(created_at,decision_id,action,params,reason) VALUES(?,?,?,?,?)",
                           (self.m.nows(), did, action, json.dumps(params, sort_keys=True), reason))

    def express_window(self) -> tuple[bool, str]:
        """When the quick-sale question may be asked, and the moment a yes would open it. Rain that lasts several days
        is still one question a day, asked once the day's pooling is over, and a yes means tomorrow morning, not now."""
        m, g = self.m, self.m.s.guardrails
        today = m.now.strftime("%Y-%m-%d")
        open_at = (m.now + timedelta(days=1)).replace(hour=g.express_open_hour, minute=0, second=0, microsecond=0)
        ok = m.now.hour >= g.express_ask_hour and m.db.flag("express_asked_day") != today
        return ok, iso(open_at)

    REMIND_GAP_H = 6        # one payment reminder per buyer and deal every six hours, never more

    def remind_buyer(self, approval_id: int, by: str = "") -> str:
        """The third answer to 'Buyer has not prepaid': text the buyer what is due. Nothing moves; the question stays
        open until the money arrives (then it clears itself) or the Operator allows credit or drops the buyer."""
        from . import ledger
        m, db = self.m, self.m.db
        a = db.one("SELECT * FROM approvals WHERE id=?", (approval_id,))
        if not a or a["status"] != "pending" or a["action"] != "buyer_not_prepaid":
            return "not pending"
        p = json.loads(a["params"])
        key = f"reminded:{p['auction_id']}:{p['buyer_id']}"
        last = db.flag(key)
        if last and (m.now - parse(last)).total_seconds() < self.REMIND_GAP_H * 3600:
            return "already reminded"
        inv = next((i for i in ledger.invoices(m, p["auction_id"]) if i["buyer_id"] == p["buyer_id"]), None)
        buyer = m.participant(p["buyer_id"])
        au = db.one("SELECT * FROM auctions WHERE id=?", (p["auction_id"],))
        if not inv or not buyer or not au or inv["balance"] <= 0.01:
            return "nothing due"
        m.send(buyer["phone"], f"Reminder from Dure: for {m.auction_label(au)} you have paid {money(inv['received'])} of "
                               f"{money(inv['total'])}. Please pay the remaining {money(inv['balance'])} before pickup, "
                               f"so your coffee can be collected.")
        db.set_flag(key, m.nows(), m.nows())
        db.x("UPDATE approvals SET reason=? WHERE id=?", (a["reason"].split(" Reminded by SMS")[0] +
                                                         f" Reminded by SMS at {m.now:%a %H:%M}.", approval_id))
        self.log("operator", "remind_buyer", p, f"payment reminder sent by {by or 'the operator'}", "notify")
        return "reminded"

    def resolve(self, approval_id: int, approve: bool, note: str = "", text: str = "") -> str:
        a = self.m.db.one("SELECT * FROM approvals WHERE id=?", (approval_id,))
        if not a or a["status"] != "pending":
            return "not pending"
        self.m.db.x("UPDATE approvals SET status=?, resolved_at=?, resolved_by=? WHERE id=?",
                    ("approved" if approve else "rejected", self.m.nows(), note[:40] or None, approval_id))
        p = json.loads(a["params"])
        act = a["action"]
        w = self.m.week()
        if act == "accept_below_reserve":
            self.m.resolve_reserve(p["auction_id"], p["book"], approve)
        elif act == "award_truck_over_cap":
            if approve:
                dispatch.award(self.m, p["job"], p["driver_id"], p["price"])
            else:
                self.m.db.x("UPDATE truck_jobs SET status='failed' WHERE code=?", (p["job"],))
                self.m.alert(f"{p['job']}: over-cap offer rejected. Arrange a truck by phone.", "critical")
        elif act == "apply_quality_penalty":
            if approve:
                self.m.apply_quality_penalty(p["lot"])
        elif act == "resolve_dispute":
            self.m.db.x("UPDATE disputes SET status=? WHERE id=?",
                        ("retest_ordered" if approve else "dismissed", p["dispute_id"]))
            l = self.m.lot(p["lot"])
            self.m.send_to(l["farmer_id"], ("The sealed sample of " + self.m.talk.describe(l) + " will be re-tested by a "
                                            "different person; I'll text you the result.") if approve else
                           ("Dure looked again at the check of " + self.m.talk.describe(l) + " and the result stands. "
                            "If you still disagree, reply and the officer will call you."))
        elif act == "postpone_week":
            if approve:
                self._do("postpone_week", {})
            else:
                self.m.db.set_flag("postpone_rejected_week", w["id"], self.m.nows())
        elif act == "pay_farmers":
            from . import ledger
            if approve:
                ids = [s["id"] for s in self.m.db.q("SELECT s.id FROM settlements s JOIN lots l ON l.id=s.lot_id WHERE "
                                                    "l.auction_id=? AND s.status='pending'", (p["auction_id"],))]
                ledger.pay_farmers(self.m, ids, "mobile money", note)
        elif act == "pay_drivers":
            from . import ledger
            if approve:
                for code in p["jobs"]:
                    ledger.pay_driver(self.m, code, note)
        elif act == "refund_buyer":
            from . import ledger
            inv = next((i for i in ledger.invoices(self.m, p["auction_id"]) if i["buyer_id"] == p["buyer_id"]), None)
            if approve and inv and inv["balance"] < 0:
                ledger.refund(self.m, p["auction_id"], p["buyer_id"], -inv["balance"], note)
        elif act == "buyer_not_prepaid":
            from . import ledger
            if not approve:
                self.m.db.x("UPDATE allocations SET dropped=1 WHERE auction_id=? AND buyer_id=?", (p["auction_id"], p["buyer_id"]))
                farmers = [l["farmer_id"] for l in self.m.db.q("SELECT farmer_id FROM lots WHERE auction_id=? AND status='yes'",
                                                               (p["auction_id"],))]
                amt = ledger.forfeit_deposit(self.m, p["auction_id"], p["buyer_id"], farmers)
                self.m.rep(p["buyer_id"], "payment_default", -20, f"auction {p['auction_id']}")
                self.m.alert(f"Buyer dropped for not paying; deposit {money(amt)} shared with the farmers. "
                             f"Re-sell their share with an express auction.", "critical")
        elif act == "verify_farmer":
            if approve:
                self.m.verify_farmer(p["farmer_id"])
            else:
                self.m.db.x("UPDATE participants SET active=0 WHERE id=?", (p["farmer_id"],))
        elif act == "approve_standing_order":
            self.m.set_standing_order(p["order_id"], approve, note or "operator")
        elif act == "approve_auction_plan":
            if approve:
                self.m.approve_plan(p["auction_id"], note or "operator")
        elif act == "review_photo":
            if approve:
                for c in p.get("lots", []):
                    l = self.m.lot(c)
                    if l:
                        self.m.rep(l["farmer_id"], "photo_reuse", -5, c)
        elif act == "review_competition":
            if approve:
                for b in self.m.db.q("SELECT DISTINCT buyer_id FROM bids WHERE auction_id=?", (p["auction_id"],)):
                    self.m.rep(b["buyer_id"], "competition_review", 0, f"auction {p['auction_id']}")
        elif act == "close_unpicked":
            if approve:
                n = self.m.release_unpicked(p.get("lots", []))
                self.log("operator", act, p, f"closed without {n} unpicked lot(s)", "approve", True)
        elif act == "review_reply":
            # review mode: the operator read the Small AI's answer; "Send it" sends it word for word. Otherwise the
            # operator replies in their own words (Send SMS); both are kept as training data (field_labels.py)
            if approve:
                f = self.m.participant(p["farmer_id"])
                edited = " ".join((text or "").split())
                edited = edited if edited and edited != " ".join(p["text"].split()) else ""
                if edited:              # the operator fixed the draft: keep both for training (field_labels.py prefs)
                    p["edited"] = edited
                    self.m.db.x("UPDATE approvals SET params=? WHERE id=?", (json.dumps(p), approval_id))
                if f:
                    self.m.send(f["phone"], edited or p["text"])
                    self.m.db.x("UPDATE messages SET parser=? WHERE id=(SELECT MAX(id) FROM messages WHERE phone=? AND "
                                "direction='out')", ("answer: Small AI, edited by the operator" if edited else
                                                     "answer: Small AI, checked by the operator", f["phone"]))
        elif act == "early_auction":
            if approve:
                self._do("early_auction", {})
            else:
                self.m.db.set_flag("early_rejected_week", w["id"], self.m.nows())
        elif approve and act in ("express_auction", "send_storage_advice", "send_vote_reminder", "open_main_auction"):
            v = check(self.m, act, p)                 # handed over by the brain: the guardrails check again before acting
            if v.level != "blocked":
                self._do(act, v.params or p)
                self.log("operator", act, v.params or p, "approved after the Dure Mind asked", v.level, True)
        return "approved" if approve else "rejected"

    # ------------------------------------------------------------------ state for the policies
    def state(self) -> dict:
        m = self.m
        w = m.week()
        t = m.times(w)
        g = m.s.guardrails
        offered = m.db.q("SELECT * FROM lots WHERE week_id=? AND status='offered' ORDER BY risk DESC", (w["id"],))
        demand = m.db.q("SELECT buyer_id, kg, price FROM demand WHERE week_id=? AND kg>0", (w["id"],))
        done = [r["action"] for r in m.db.q(
            "SELECT DISTINCT action FROM decisions WHERE executed=1 AND created_at>=? AND action<>'no_action'",
            (w["anchor"],))]
        voting = m.db.one("SELECT * FROM auctions WHERE status='vote' ORDER BY id DESC LIMIT 1")
        return {
            "now": m.nows(), "weekday": m.now.strftime("%A"), "week": w["label"], "phase": w["phase"],
            "intake_close": iso(t["intake_close"]),
            "offered_kg": round(sum(l["kg"] for l in offered)), "offered_lots": len(offered),
            "min_auction_kg": g.min_auction_kg,
            "kg_by_grade": {gr: round(sum(l["kg"] for l in offered if l["prelim_grade"] == gr)) for gr in "ABC"},
            "high_risk_lots": [{"code": l["code"], "risk": l["risk"], "kg": l["kg"], "dryness": l["dryness"],
                                "advice_sent": bool(l["advice_sent"])} for l in offered if l["risk"] >= g.advice_risk][:10],
            "express_risk_threshold": g.express_risk,
            "buyers_with_demand": len({d["buyer_id"] for d in demand}), "min_buyers": g.min_buyers,
            "demand_kg": round(sum(d["kg"] for d in demand)),
            "rain_forecast": bool(m.db.flag("rain_forecast", False)),
            "reference_price": m.reference_price(), "reference_age_days": m.reference_age_days(),
            "postpones_in_a_row": m.db.flag("postpones_in_a_row", 0),
            "auction_running": bool(m.db.val("SELECT COUNT(*) FROM auctions WHERE status IN ('round1','round2')")),
            "farmers_waiting_to_vote": m.db.val("SELECT COUNT(*) FROM lots WHERE status='priced'"),
            "vote_close": json.loads(voting["result"])["_pricing"]["vote_close"] if voting else None,
            "actions_done_this_week": done,
            # Pre-computed facts: small models are unreliable at date and threshold arithmetic.
            "hours_until_intake_close": round((t["intake_close"] - m.now).total_seconds() / 3600, 1),
            "intake_closed": m.now >= t["intake_close"],
            "volume_ok": sum(l["kg"] for l in offered) >= g.min_auction_kg,
            "buyers_ok": len({d["buyer_id"] for d in demand}) >= g.min_buyers,
            "lots_needing_advice": [l["code"] for l in offered if l["risk"] >= g.advice_risk and not l["advice_sent"]][:20],
            "lots_over_express_threshold": [l["code"] for l in offered if l["risk"] >= g.express_risk][:20],
            "express_ask_ok": self.express_window()[0] and iso(parse(self.express_window()[1]) + timedelta(hours=m.s.schedule.express_round_hours)) <= iso(t["intake_close"]),
            "express_opens_at": self.express_window()[1],
            "hours_until_vote_close": (round((parse(json.loads(voting["result"])["_pricing"]["vote_close"]) - m.now)
                                       .total_seconds() / 3600, 1) if voting else None),
        }

    def rule_policy(self, s: dict) -> list[dict]:
        m = self.m
        w = m.week()
        t = m.times(w)
        g = m.s.guardrails
        now = m.now
        out: list[dict] = []
        if s["phase"] == "intake":
            if now >= t["intake_close"]:
                low_volume = s["offered_kg"] < g.min_auction_kg
                few_buyers = s["buyers_with_demand"] < g.min_buyers
                can_postpone = (s["postpones_in_a_row"] or 0) < g.max_postpones_in_a_row \
                    and m.db.flag("postpone_rejected_week") != w["id"]
                if (low_volume or few_buyers) and can_postpone and s["offered_lots"]:
                    why = (f"only {s['offered_kg']:,} kg was offered, and an auction needs at least {g.min_auction_kg:,.0f} kg "
                           f"to attract buyers" if low_volume
                           else f"only {s['buyers_with_demand']} buyer(s) said what they need this week; an auction needs at "
                                f"least {g.min_buyers} to compete")
                    out.append({"action": "postpone_week", "params": {},
                                "reason": f"Move this week's auction to next week: {why}. Farmers keep their coffee in the pool."})
                elif s["offered_lots"]:
                    out.append({"action": "open_main_auction", "params": {},
                                "reason": f"Offers closed on time with {s['offered_kg']:,} kg from {s['offered_lots']} offers. "
                                          f"Dure drafts the products and opening prices for your review."})
            else:
                high = [l for l in s["high_risk_lots"]]
                need_advice = [l["code"] for l in high if not l["advice_sent"]]
                if need_advice:
                    out.append({"action": "send_storage_advice", "params": {"lots": need_advice},
                                "reason": f"{len(need_advice)} farmer(s) have coffee on offer that could lose grade "
                                          f"({'rain is likely soon' if s['rain_forecast'] else 'it has waited several days'}). "
                                          f"Dure texts them how to keep it dry."})
                urgent = [l["code"] for l in high if l["risk"] >= g.express_risk]
                if sum(l["kg"] for l in high if l["risk"] >= g.express_risk) < g.min_book_kg:
                    urgent = []                 # too little for its own deal: storage advice covers it
                hours_left = (t["intake_close"] - now).total_seconds() / 3600
                ask_ok, open_at = self.express_window()
                recent_express = m.db.val("SELECT COUNT(*) FROM auctions WHERE kind='express' AND round2_close>=?",
                                          (iso(now - timedelta(hours=48)),)) or m.db.val(
                    "SELECT COUNT(*) FROM approvals WHERE action='express_auction' AND status='pending'")
                fits = parse(open_at) + timedelta(hours=m.s.schedule.express_round_hours) <= t["intake_close"]
                if urgent and s["rain_forecast"] and ask_ok and fits and not s["auction_running"] \
                        and s["buyers_with_demand"] >= 1 and not recent_express:
                    ukg = sum(l["kg"] for l in high if l["code"] in urgent)
                    out.append({"action": "express_auction", "params": {"lots": urgent, "at": open_at},
                                "reason": f"Rain is likely in the next 48 h and {len(urgent)} farmers' coffee ({ukg:,.0f} kg) is at "
                                          f"high risk of losing grade. Today's offers are in, so Dure suggests selling it tomorrow at "
                                          f"{parse(open_at):%H:%M} in a quick extra auction instead of waiting {hours_left:.0f} h for the main "
                                          f"one. Dure asks once a day, however long the rain lasts."})
                if 0 < hours_left <= 6 and m.db.flag("early_rejected_week") != w["id"] \
                        and s["offered_kg"] >= 2 * g.min_auction_kg and s["buyers_with_demand"] >= g.min_buyers \
                        and len(high) >= max(3, 0.3 * s["offered_lots"]):
                    out.append({"action": "early_auction", "params": {},
                                "reason": f"{s['offered_kg']:,} kg and {s['buyers_with_demand']} buyers are in, and {len(high)} offers "
                                          f"are at risk of losing grade: Dure suggests opening the auction now, "
                                          f"{hours_left:.0f} h early."})
        if s["farmers_waiting_to_vote"] and s["vote_close"]:
            hrs = (parse(s["vote_close"]) - now).total_seconds() / 3600
            if 0 < hrs <= 2 and not m.db.flag(f"reminded:{s['vote_close']}"):
                out.append({"action": "send_vote_reminder", "params": {},
                            "reason": f"{s['farmers_waiting_to_vote']} farmer(s) have not answered YES or NO to their price; "
                                      f"answers close in {hrs:.1f} h. Dure sends one reminder."})
        last = m.db.flag("last_backup")
        today = now.strftime("%Y-%m-%d")
        if (last is None or (now - parse(last)).days >= 7) and m.db.flag("backup_alert_day") != today \
                and not isinstance(m.clock, __import__("dure.clock", fromlist=["SimClock"]).SimClock):
            m.alert("No backup in the last 7 days. Make an encrypted backup on Settings, Safety.", "warn")
            m.db.set_flag("backup_alert_day", today, m.nows())
        age = s["reference_age_days"]
        if (age is None or age > g.stale_price_days) and m.db.flag("stale_alert_day") != now.strftime("%Y-%m-%d"):
            out.append({"action": "stale_price_alert", "params": {},
                        "reason": "No reference price entered yet." if age is None
                        else f"Reference price is {age} days old."})
        return out

    # ------------------------------------------------------------------ main loop
    def think(self, state: dict) -> list[dict] | None:
        """Ask the brain once per hour. Safe to call without the market lock (reads only `state`)."""
        ai = self.m.s.ai
        hour = self.m.now.strftime("%Y-%m-%d %H")
        if ai.brain_mode == "off" or not self.brain.available or hour == self._last_brain_hour:
            return None
        self._last_brain_hour = hour
        return self.brain.propose(state)

    def tick(self, brain_props: list[dict] | None = None) -> None:
        if self.m.db.flag("paused"):
            return          # kill switch: the operator stopped all automatic decisions
        s = self.state()
        rules = self.rule_policy(s)
        ai = self.m.s.ai
        acting = list(rules)
        if brain_props is not None:
            key = lambda p: (p["action"], tuple(sorted(p.get("params", {}).get("lots", []))))
            rule_keys = {key(p) for p in rules}
            brain_keys = {key(p) for p in brain_props if p["action"] != "no_action"}
            agreed = rule_keys == brain_keys
            if ai.brain_mode == "shadow":
                for p in brain_props or [{"action": "no_action", "params": {}, "reason": ""}]:
                    v = check(self.m, p["action"], p["params"])
                    self.log("brain", p["action"], p["params"], p["reason"], v.level, False, "shadow",
                             agreed=(key(p) in rule_keys) if p["action"] != "no_action" else not rule_keys, state=s)
                self.m.db.set_flag("last_shadow_agreed", agreed, self.m.nows())
            # an optional language model may only give a second opinion that is logged; it never acts
        for p in acting:
            self.execute(p["action"], p.get("params", {}), p.get("reason", ""), p.get("source", "rules"), s)
        self.run_due_express()
        self.money_tick()
        self.surveillance()

    def run_due_express(self) -> None:
        """A quick sale the operator agreed to yesterday afternoon opens at its time, after the guardrails look again."""
        m = self.m
        due = m.db.flag("express_due")
        if not due or m.now < parse(due["at"]):
            return
        m.db.set_flag("express_due", None, m.nows())
        v = check(m, "express_auction", {"lots": due["lots"], "at": iso(m.now)})
        if v.level == "blocked":
            m.alert(f"The quick sale planned for today did not open: {v.reason}.", "warn")
            self.log("operator", "express_auction", due, f"not opened: {v.reason}", "blocked")
            return
        m.open_auction("express", v.params["lots"])
        self.log("operator", "express_auction", v.params, "opened at its planned time", v.level, True)

    def anomalies(self) -> None:
        """Dure Mind's watch on the farmer side: each signal goes to a person once, never acted on alone."""
        m, db = self.m, self.m.db
        hour = m.now.strftime("%Y-%m-%d %H")
        if db.flag("anom_hour") == hour:
            return                                  # once an hour is plenty
        db.set_flag("anom_hour", hour, m.nows())
        # the very same photo file sent for lots of different farmers: one task per photo
        for g in db.q("SELECT photo_hash h, GROUP_CONCAT(l.code) codes, GROUP_CONCAT(DISTINCT p.farmer_code) farmers, "
                      "COUNT(DISTINCT l.farmer_id) nf FROM lots l JOIN participants p ON p.id=l.farmer_id "
                      "WHERE photo_hash IS NOT NULL GROUP BY photo_hash HAVING nf >= 2"):
            if not db.flag(f"anom:photo:{g['h']}:{g['nf']}"):
                db.set_flag(f"anom:photo:{g['h']}:{g['nf']}", True, m.nows())
                codes = g["codes"].split(",")[:6]
                self.request_approval("review_photo", {"lots": codes},
                    f"The same photo was sent for {g['nf']} farmers' lots ({', '.join(codes)}; farmers {g['farmers']}). "
                    f"Check these lots at intake; approve to note it on the farmers' records.", "brain")
        for f in db.q("SELECT p.id, p.farmer_code, COUNT(*) n, SUM(CASE WHEN l.photo_grade < l.final_grade THEN 1 ELSE 0 END) up "
                      "FROM lots l JOIN participants p ON p.id=l.farmer_id WHERE l.photo_grade IS NOT NULL AND l.final_grade IS NOT NULL "
                      "GROUP BY p.id HAVING n >= 3"):
            if f["up"] >= 3 and f["up"] / f["n"] >= 0.6 and not db.flag(f"anom:upgrade:{f['id']}:{f['up']}"):
                db.set_flag(f"anom:upgrade:{f['id']}:{f['up']}", True, m.nows())
                m.alert(f"Dure Mind: {f['farmer_code']}'s photos looked better than the hand check {f['up']} of {f['n']} times. "
                        f"Ask the inspector to look closely at this farmer's next lot.", "warn")

    def surveillance(self) -> None:
        """Market surveillance: signs of buyers colluding or one buyer dominating go to a person."""
        self.anomalies()
        m, db = self.m, self.m.db
        for au in db.q("SELECT * FROM auctions WHERE status IN ('confirm','vote','done') ORDER BY id DESC LIMIT 3"):
            if db.flag(f"surv:{au['id']}"):
                continue
            db.set_flag(f"surv:{au['id']}", True, m.nows())
            bids = db.q("SELECT buyer_id, book, price, round FROM bids WHERE auction_id=?", (au["id"],))
            flags = []
            for book in {b["book"] for b in bids}:
                top = {}
                for b in bids:
                    if b["book"] == book:
                        top[b["buyer_id"]] = max(top.get(b["buyer_id"], 0), b["price"])
                if len(top) >= 3 and len(set(top.values())) == 1:
                    flags.append(f"{book}: all {len(top)} buyers bid exactly {money(next(iter(top.values())))}")
                # sealed bids that all sit on the opening price: buyers may have agreed not to compete
                st = ((json.loads(au["plan"] or "{}").get("start") or {}).get(book) or {}).get("price")
                if st and len(top) >= 3 and sum(1 for v in top.values() if v <= st * 1.01) / len(top) >= 0.8:
                    flags.append(f"{book}: {len(top)} buyers, nearly all bidding at the opening price {money(st)}")
            al = db.q("SELECT buyer_id, SUM(kg) kg FROM allocations WHERE auction_id=? AND dropped=0 GROUP BY buyer_id", (au["id"],))
            tot = sum(a["kg"] for a in al)
            small = au["kind"] == "express" or tot < m.s.guardrails.min_auction_kg   # one buyer taking a small lot is normal
            if tot and not small and len(al) >= 1 and max(a["kg"] for a in al) / tot > 0.8 and db.val(
                    "SELECT COUNT(DISTINCT buyer_id) FROM bids WHERE auction_id=?", (au["id"],)) >= 2:
                flags.append("one buyer won more than 80% of the volume")
            if len(set(b["buyer_id"] for b in bids)) == 1 and bids and not small:
                flags.append("only one buyer bid")
            if flags:
                self.request_approval("review_competition", {"auction_id": au["id"]},
                                      f"{m.auction_label(au)}: " + "; ".join(flags) + ". Check whether buyers coordinated; "
                                      "approve to note it on the buyers' records, reject if it is normal.")

    # ------------------------------------------------------------------ money and people: prepare, never move alone
    def money_tick(self) -> None:
        """Prepares the routine money work as tasks for a person: payouts once escrow covers them, refunds,
        buyers who have not prepaid, drivers to pay, new SMS registrations. Dure's fee is booked automatically."""
        from . import ledger
        m = self.m
        db = m.db
        for f in db.q("SELECT * FROM participants WHERE role='farmer' AND verified=0 AND active=1"):
            self.request_approval("verify_farmer", {"farmer_id": f["id"]},
                                  f"{f['name']} ({f['pickup_point'] or 'no village given'}, {f['phone']}) registered by SMS. "
                                  f"Check by phone or in person, then approve to send the selling code.")
        for au in db.q("SELECT * FROM auctions WHERE status='done'"):
            label = m.auction_label(au)
            # a deal whose money is finished (final invoices balanced, farmers paid, nothing left to check) is skipped:
            # without this every tick re-priced every deal ever held
            last = db.val("SELECT MAX(id) FROM ledger WHERE auction_id=?", (au["id"],))
            # reopens when any money moves for this deal; a deal with no money in yet is never "closed"
            if last is None or db.flag(f"money_closed:{au['id']}") != last:
                invs = ledger.invoices(m, au["id"])
                w = db.one("SELECT * FROM weeks WHERE id=?", (au["week_id"],))
                due_by = m.times(w)["tender_close"] if au["kind"] == "main" else parse(au["round2_close"])
                for inv in invs:
                    credit_ok = db.val("SELECT 1 FROM approvals WHERE action='buyer_not_prepaid' AND status='approved' AND params=?",
                                       (json.dumps({"auction_id": au["id"], "buyer_id": inv["buyer_id"]}, sort_keys=True),))
                    if inv["status"] not in ("unpaid", "deposit paid") or inv["balance"] <= max(10.0, 0.02 * inv["total"]):
                        db.x("UPDATE approvals SET status='cleared', resolved_at=?, resolved_by=? WHERE status='pending' "
                             "AND action='buyer_not_prepaid' AND params=?", (m.nows(), "Dure (buyer paid)",
                             json.dumps({"auction_id": au["id"], "buyer_id": inv["buyer_id"]}, sort_keys=True)))
                    # a few dollars' drift as lots are checked one by one is settled on the final invoice, not chased
                    short = inv["balance"] > max(10.0, 0.02 * inv["total"])
                    if inv["status"] in ("unpaid", "deposit paid") and short and not inv["final"] and m.s.billing.prepay_before_pickup \
                            and m.now >= due_by \
                            and not credit_ok:      # once a person allowed credit, do not ask again for this buyer and deal
                        self.request_approval("buyer_not_prepaid", {"auction_id": au["id"], "buyer_id": inv["buyer_id"]},
                                              f"{inv['buyer']} has paid {money(inv['received'])} of {money(inv['total'])} for "
                                              f"{label}. Allow the pickup on credit, remind the buyer by SMS, or drop the buyer "
                                              f"(the deposit goes to the farmers).")
                    if inv["final"] and inv["balance"] < -0.01:
                        self.request_approval("refund_buyer", {"auction_id": au["id"], "buyer_id": inv["buyer_id"]},
                                              (f"{inv['buyer']} prepaid {money(-inv['balance'])} for {label}, but the farmers "
                                               f"kept all the coffee they won, so nothing is owed. " if inv["kg"] <= 0 else
                                               f"{inv['buyer']} prepaid {money(-inv['balance'])} more than the final invoice "
                                               f"for {label} (checked weight and grades). ")
                                              + "Send the refund first (Dure does not move money), then press Money sent.")
                ledger.take_fees(m, au["id"])
                pend = db.q("SELECT s.*, l.updated_at checked_at FROM settlements s JOIN lots l ON l.id=s.lot_id WHERE l.auction_id=? AND s.status='pending'",
                            (au["id"],))
                # farmers are paid in batches: once every lot of the deal has been checked, or when the oldest
                # checked lot has waited six hours (not one task per sack as the intake works through the pickup)
                waiting = db.val("SELECT 1 FROM lots WHERE auction_id=? AND status IN ('yes','picked')", (au["id"],))
                oldest = min((parse(x["checked_at"]) for x in pend if x.get("checked_at")), default=None)
                batch_due = not waiting or (oldest is not None and m.now - oldest >= timedelta(hours=6))
                if pend and batch_due:
                    owed = sum(s["amount"] for s in pend)
                    held = ledger.escrow(m, au["id"])
                    if held + 0.01 >= owed:
                        self.request_approval("pay_farmers", {"auction_id": au["id"]},
                                              f"Escrow for {label} holds {money(held)}. Pay {len(pend)} farmer(s) {money(owed)} "
                                              f"for their checked lots. Dure does not move money: send each farmer's payment by mobile money or "
                                              f"cash first (amounts on the deal's Money tab), then press Money sent. Each farmer "
                                              f"is then texted that they were paid.")
                    elif not db.flag(f"escrow_short:{au['id']}"):
                        db.set_flag(f"escrow_short:{au['id']}", True, m.nows())
                        m.alert(f"{label}: farmers are owed {money(owed)} but escrow holds {money(held)}. Waiting for buyers.", "warn")
                if (not pend and invs and all(i["final"] and abs(i["balance"]) < 0.01 for i in invs)
                        and not db.val("SELECT 1 FROM lots WHERE auction_id=? AND status IN ('yes','picked','inspected')", (au["id"],))
                        and not db.val("SELECT 1 FROM settlements s JOIN lots l ON l.id=s.lot_id WHERE l.auction_id=? "
                                       "AND s.status<>'paid'", (au["id"],))):
                    db.set_flag(f"money_closed:{au['id']}", db.val("SELECT MAX(id) FROM ledger WHERE auction_id=?", (au["id"],)), m.nows())
            jobs, room = [], {}
            for j in db.q("SELECT * FROM truck_jobs WHERE status='delivered' AND price IS NOT NULL ORDER BY id"):
                if db.val("SELECT 1 FROM ledger WHERE kind='payout_driver' AND ref=?", (j["code"],)):
                    continue
                deal = ledger.job_deal(m, j["code"])
                if deal is None:
                    continue
                room.setdefault(deal, ledger.escrow(m, deal))
                if room[deal] + 0.01 >= j["price"]:      # only jobs the buyers' money in escrow already covers
                    room[deal] -= j["price"]
                    jobs.append(j["code"])
            if jobs:
                self.request_approval("pay_drivers", {"jobs": sorted(jobs)},
                                      f"Pay drivers for delivered trucks: {', '.join(sorted(jobs))}. Send the money first (Dure "
                                      f"does not move it), then press Money sent.")

    def execute(self, action, params, reason, source="rules", state=None) -> str:
        if action == "express_auction":
            ok, open_at = self.express_window()
            if not ok:
                return "blocked"                  # asked already today, or the day's pooling is not over yet
            params = {**params, "at": params.get("at") or open_at}
        v = check(self.m, action, params)
        if v.level == "blocked":
            if source == "brain":
                self.log(source, action, params, f"{reason} [blocked: {v.reason}]", "blocked", state=state)
            return "blocked"
        if v.level == "approve":
            self.request_approval(action, v.params or params, reason, source)
            return "approve"
        level, reason = self.conductor.gate(action, v.params or params, v.level, reason, state)
        if level == "blocked":
            return "blocked"
        if level == "approve":
            self.request_approval(action, v.params or params, reason, "brain")
            return "approve"
        self._do(action, v.params or params)
        self.log(source, action, v.params or params, reason, v.level, True, state=state)
        if v.level == "notify":
            self.m.alert(f"{action.replace('_', ' ')}: {reason}", "info")
        return v.level

    def _do(self, action: str, p: dict) -> None:
        m = self.m
        w = m.week()
        if action in ("open_main_auction", "early_auction"):
            m.open_auction("main", review=action == "open_main_auction")
            m.db.set_flag("postpones_in_a_row", 0, m.nows())
        elif action == "postpone_week":
            m.set_phase(w["id"], "postponed")
            m.db.set_flag("postpones_in_a_row", (m.db.flag("postpones_in_a_row", 0) or 0) + 1, m.nows())
            for l in m.db.q("SELECT * FROM lots WHERE week_id=? AND status='offered'", (w["id"],)):
                m.send_to(l["farmer_id"], f"Not enough buyers or coffee this week, so the auction moves to next week.\n\n"
                                          f"{m.talk.describe(l)[0].upper() + m.talk.describe(l)[1:]} stays in the pool.\n"
                                          f"Tell me if you'd rather take it out (no penalty).")
            for b in m.db.q("SELECT * FROM participants WHERE role='buyer' AND active=1"):
                m.send_to(b["id"], f"{w['label']} auction postponed to next week (low volume or demand).")
        elif action == "express_auction":
            at = p.get("at")
            if at and parse(at) > m.now + timedelta(minutes=1):
                m.db.set_flag("express_due", {"at": at, "lots": p["lots"]}, m.nows())
                m.alert(f"Quick sale set for {parse(at):%a %H:%M}: it opens by itself then, if the coffee is still waiting and "
                        f"the rain is still forecast.", "info")
            else:
                m.open_auction("express", p["lots"])
        elif action == "send_storage_advice":
            for c in p["lots"]:
                l = m.lot(c)
                tip = ("dry it more in the sun and keep it covered at night" if l["dryness"] == "not_dry"
                       else "keep the sacks off the floor, away from walls and covered from rain")
                m.send_to(l["farmer_id"], f"Rain is coming.\n\nTo keep the grade of {m.talk.describe(l)}, {tip}.")
                m.db.x("UPDATE lots SET advice_sent=1 WHERE id=?", (l["id"],))
        elif action == "send_vote_reminder":
            for au in m.db.q("SELECT * FROM auctions WHERE status='vote'"):
                m.vote_reminders(au)
                m.db.set_flag(f"reminded:{json.loads(au['result'])['_pricing']['vote_close']}", True, m.nows())
        elif action == "stale_price_alert":
            m.alert("Reference price missing or out of date. Enter this week's price on the Prices page.", "warn")
            m.db.set_flag("stale_alert_day", m.now.strftime("%Y-%m-%d"), m.nows())

    def briefing_facts(self) -> dict:
        """Exact facts as short sentences, computed here. The model may only rephrase them."""
        m = self.m
        st = self.state()
        g = m.s.guardrails
        att, ok = [], []
        n_ap = m.db.val("SELECT COUNT(*) FROM approvals WHERE status='pending'")
        if n_ap:
            att.append(f"{n_ap} decision(s) are waiting for your approval.")
        if st["reference_price"] is None:
            att.append("No reference price has been entered.")
        elif (st["reference_age_days"] or 0) > g.stale_price_days:
            att.append(f"The reference price is {st['reference_age_days']} days old; enter this week's price.")
        else:
            ok.append(f"The reference price is {money(st['reference_price'])} per kg, entered {st['reference_age_days']} day(s) ago.")
        if st["lots_needing_advice"]:
            att.append(f"{len(st['lots_needing_advice'])} lot(s) have rising quality risk.")
        if st["rain_forecast"]:
            att.append("Rain is forecast: farmers should keep their coffee covered and off the ground.")
        if st["phase"] == "intake":
            if not st["intake_closed"]:
                ok.append(f"Intake is open for {st['hours_until_intake_close']:.0f} more hours: {st['offered_kg']:,} kg from {st['offered_lots']} lots so far.")
                if not st["volume_ok"]:
                    att.append(f"Volume is below the {g.min_auction_kg:,.0f} kg minimum for an auction so far.")
                if not st["buyers_ok"]:
                    att.append(f"Only {st['buyers_with_demand']} buyer(s) have declared demand; {g.min_buyers} are needed.")
        if st["farmers_waiting_to_vote"]:
            att.append(f"{st['farmers_waiting_to_vote']} farmer(s) have not yet answered YES or NO.")
        picked = m.db.val("SELECT COUNT(*) FROM lots WHERE status='picked'")
        waiting = m.db.val("SELECT COUNT(*) FROM lots WHERE status='yes'")
        if waiting:
            ok.append(f"{waiting} lot(s) are waiting for pickup.")
        if picked:
            att.append(f"{picked} lot(s) have arrived and need the intake check.")
        unpaid = m.db.q("SELECT amount FROM settlements WHERE status IN ('pending','cash_reported')")
        if unpaid:
            att.append(f"{len(unpaid)} farmer payment(s) totalling {money(sum(u['amount'] for u in unpaid))} are not yet paid.")
        trucks = m.db.val("SELECT COUNT(*) FROM truck_jobs WHERE status IN ('failed','held')")
        if trucks:
            att.append(f"{trucks} truck job(s) have no driver; assign one on the Trucks page.")
        for a in m.db.q("SELECT text FROM alerts WHERE seen=0 AND level='critical' ORDER BY id DESC LIMIT 3"):
            att.append("Alert: " + a["text"][:140])
        return {"day": st["weekday"], "week": st["week"], "phase": st["phase"], "attention": att, "fine": ok}

    def write_briefing(self, llm) -> str | None:
        from .ai.brain import briefing
        facts = self.briefing_facts()
        text = briefing(llm, facts)
        if text:
            self.m.db.set_flag("briefing", {"at": self.m.nows(), "text": text, "facts": facts}, self.m.nows())
        return text

    def shadow_score(self) -> dict:
        rows = self.m.db.q("SELECT agreed FROM decisions WHERE source='brain' AND mode='shadow' AND agreed IS NOT NULL")
        n = len(rows)
        return {"proposals": n, "agreement": round(sum(r["agreed"] for r in rows) / n, 3) if n else None}
