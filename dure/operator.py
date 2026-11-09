"""The Operator: makes the market's judgement calls.

Each tick the rule policy proposes actions. Each hour the AI brain (if a model is loaded)
proposes too. Depending on the brain mode:
  off     - rules only
  shadow  - rules act; the brain's proposals are logged and scored against the rules
  active  - for actions listed in ai.brain_actions_enabled the brain's proposal is used,
            everything else stays rule-based
Every proposal, from either source, passes the guardrails before anything happens.
"""
from __future__ import annotations

import json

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
        return self.m.db.x("INSERT INTO approvals(created_at,decision_id,action,params,reason) VALUES(?,?,?,?,?)",
                           (self.m.nows(), did, action, json.dumps(params, sort_keys=True), reason))

    def resolve(self, approval_id: int, approve: bool, note: str = "") -> str:
        a = self.m.db.one("SELECT * FROM approvals WHERE id=?", (approval_id,))
        if not a or a["status"] != "pending":
            return "not pending"
        self.m.db.x("UPDATE approvals SET status=?, resolved_at=? WHERE id=?",
                    ("approved" if approve else "rejected", self.m.nows(), approval_id))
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
            self.m.send_to(l["farmer_id"], f"Dispute {p['lot']}: " + ("the sealed sample will be re-tested."
                                                                      if approve else "the intake result stands."))
        elif act == "postpone_week":
            if approve:
                self._do("postpone_week", {})
            else:
                self.m.db.set_flag("postpone_rejected_week", w["id"], self.m.nows())
        elif act == "early_auction":
            if approve:
                self._do("early_auction", {})
            else:
                self.m.db.set_flag("early_rejected_week", w["id"], self.m.nows())
        return "approved" if approve else "rejected"

    # ------------------------------------------------------------------ state for the policies
    def state(self) -> dict:
        m = self.m
        w = m.week()
        t = m.times(w)
        g = m.s.guardrails
        offered = m.db.q("SELECT * FROM lots WHERE week_id=? AND status='offered' ORDER BY risk DESC", (w["id"],))
        demand = m.db.q("SELECT buyer_id, kg, price FROM demand WHERE week_id=?", (w["id"],))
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
                    why = (f"only {s['offered_kg']:,} kg offered (minimum {g.min_auction_kg:,.0f})" if low_volume
                           else f"only {s['buyers_with_demand']} buyer(s) declared demand (minimum {g.min_buyers})")
                    out.append({"action": "postpone_week", "params": {}, "reason": f"Postpone: {why}."})
                elif s["offered_lots"]:
                    out.append({"action": "open_main_auction", "params": {},
                                "reason": f"Scheduled close: {s['offered_kg']:,} kg from {s['offered_lots']} lots."})
            else:
                high = [l for l in s["high_risk_lots"]]
                need_advice = [l["code"] for l in high if not l["advice_sent"]]
                if need_advice:
                    out.append({"action": "send_storage_advice", "params": {"lots": need_advice},
                                "reason": f"{len(need_advice)} lot(s) have rising quality risk."})
                urgent = [l["code"] for l in high if l["risk"] >= g.express_risk]
                hours_left = (t["intake_close"] - now).total_seconds() / 3600
                if urgent and s["rain_forecast"] and hours_left > 24 and not s["auction_running"] \
                        and s["buyers_with_demand"] >= 1:
                    out.append({"action": "express_auction", "params": {"lots": urgent},
                                "reason": f"Rain expected and {len(urgent)} lot(s) above risk {g.express_risk:.0f}; "
                                          f"{hours_left:.0f} h left until the main auction."})
                if 0 < hours_left <= 6 and m.db.flag("early_rejected_week") != w["id"] \
                        and s["offered_kg"] >= 2 * g.min_auction_kg and s["buyers_with_demand"] >= g.min_buyers \
                        and len(high) >= max(3, 0.3 * s["offered_lots"]):
                    out.append({"action": "early_auction", "params": {},
                                "reason": "Enough volume and buyers, and many lots at risk: open the auction early."})
        if s["farmers_waiting_to_vote"] and s["vote_close"]:
            hrs = (parse(s["vote_close"]) - now).total_seconds() / 3600
            if 0 < hrs <= 2 and not m.db.flag(f"reminded:{s['vote_close']}"):
                out.append({"action": "send_vote_reminder", "params": {},
                            "reason": f"{s['farmers_waiting_to_vote']} farmer(s) have not answered; vote closes in {hrs:.1f} h."})
        last = m.db.flag("last_backup")
        today = now.strftime("%Y-%m-%d")
        if (last is None or (now - parse(last)).days >= 7) and m.db.flag("backup_alert_day") != today \
                and not isinstance(m.clock, __import__("dure.clock", fromlist=["SimClock"]).SimClock):
            m.alert("No backup in the last 7 days. Make an encrypted backup on 'Prices & backup'.", "warn")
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
            elif ai.brain_mode == "active":
                enabled = set(ai.brain_actions_enabled)
                acting = [p for p in rules if p["action"] not in enabled] + \
                         [dict(p, source="brain") for p in brain_props if p["action"] in enabled]
        for p in acting:
            self.execute(p["action"], p.get("params", {}), p.get("reason", ""), p.get("source", "rules"), s)

    def execute(self, action, params, reason, source="rules", state=None) -> str:
        v = check(self.m, action, params)
        if v.level == "blocked":
            if source == "brain":
                self.log(source, action, params, f"{reason} [blocked: {v.reason}]", "blocked", state=state)
            return "blocked"
        if v.level == "approve":
            self.request_approval(action, v.params or params, reason, source)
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
            m.open_auction("main")
            m.db.set_flag("postpones_in_a_row", 0, m.nows())
        elif action == "postpone_week":
            m.set_phase(w["id"], "postponed")
            m.db.set_flag("postpones_in_a_row", (m.db.flag("postpones_in_a_row", 0) or 0) + 1, m.nows())
            for l in m.db.q("SELECT * FROM lots WHERE week_id=? AND status='offered'", (w["id"],)):
                m.send_to(l["farmer_id"], f"Not enough buyers or volume this week. {l['code']} stays listed for next "
                                          f"week's auction. Reply CANCEL {l['code']} to withdraw, no penalty.")
            for b in m.db.q("SELECT * FROM participants WHERE role='buyer' AND active=1"):
                m.send_to(b["id"], f"{w['label']} auction postponed to next week (low volume or demand).")
        elif action == "express_auction":
            m.open_auction("express", p["lots"])
        elif action == "send_storage_advice":
            for c in p["lots"]:
                l = m.lot(c)
                tip = ("dry it more in the sun and keep it covered at night" if l["dryness"] == "not_dry"
                       else "keep bags off the floor, away from walls, covered from rain")
                m.send_to(l["farmer_id"], f"{c}: to keep your price, {tip}. Text 'EDIT {c} dry' when it is fully dry.")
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
            att.append("Rain is forecast: farmers should keep bags covered and off the ground.")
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
