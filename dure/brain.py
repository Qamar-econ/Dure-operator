"""Dure Mind: watches the whole market, acts alone only where that is safe, and hands the rest to a person.

For every action the rules or the AI models propose, the brain weighs two things:
  risk        - does it move money, can it be undone, does it reach people (from the guardrails' level)
  confidence  - is there enough history, do the models agree, is the situation one it has seen before
It acts alone only when the risk is low and it is confident. Otherwise it hands the decision to a person with its
recommendation and its reasons. The guardrails still check everything, and the brain can only make a decision MORE
cautious than the guardrails say, never less.

It learns from the person: an action type the operator keeps turning down is asked first from then on. Important
decisions (money, products and prices, anything a guardrail marks for approval) are never automated, however often
the operator has agreed.
"""
from __future__ import annotations

import json

MONEY = {"accept_below_reserve", "award_truck_over_cap", "apply_quality_penalty", "pay_farmers", "refund_buyer",
         "pay_driver", "buyer_not_prepaid", "approve_auction_plan"}
LABEL = {"express_auction": "express deal", "send_storage_advice": "storage advice", "send_vote_reminder": "vote reminder",
         "open_main_auction": "open the weekly auction", "postpone_week": "postpone the week", "early_auction": "early auction",
         "stale_price_alert": "price reminder", "approve_auction_plan": "auction plan", "accept_below_reserve": "price below reserve",
         "review_competition": "buyer competition check", "award_truck_over_cap": "truck over budget",
         "buyer_not_prepaid": "buyer not prepaid", "pay_farmers": "pay farmers", "refund_buyer": "refund buyer"}


class Brain:
    def __init__(self, operator):
        self.op, self.m, self.db = operator, operator.m, operator.m.db

    # ------------------------------------------------------------------ what the person has decided before
    def record(self, action: str, n: int = 6) -> dict:
        rows = self.db.q("SELECT status FROM approvals WHERE action=? AND status IN ('approved','rejected') "
                         "ORDER BY id DESC LIMIT ?", (action, n))
        return {"n": len(rows), "rejected": sum(r["status"] == "rejected" for r in rows),
                "approved": sum(r["status"] == "approved" for r in rows)}

    # ------------------------------------------------------------------ the gate
    def gate(self, action: str, params: dict, level: str, reason: str, state: dict | None = None) -> tuple[str, str]:
        """Return (level, reason). May raise auto/notify to approve; never lowers a level."""
        if level in ("approve", "blocked"):
            return level, reason
        if self.db.val("SELECT 1 FROM approvals WHERE action=? AND params=? AND status='rejected'",
                       (action, json.dumps(params, sort_keys=True))):
            return "blocked", "the operator already turned this down"
        why = []
        rec = self.record(action)
        if rec["rejected"] >= 2:
            why.append(f"you said no to a {LABEL.get(action, action)} {rec['rejected']} of the last {rec['n']} times")
        if action == "express_auction":
            pl = self.m.planner()
            nb = (state or {}).get("buyers_with_demand", 0)
            if not pl.ready:
                why.append(f"this market has only {pl.n_deals} finished auction(s), too few to predict how buyers bid in a quick sale")
            elif nb < 2:
                why.append(f"only {nb} buyer has said what they need this week, so a quick auction may get few bids")
        if why:
            return "approve", f"{reason} Dure Mind asks you first because " + " and ".join(why) + "."
        return level, reason

    # ------------------------------------------------------------------ confidence in a drafted auction plan
    def plan_confidence(self, plan: dict) -> dict:
        pl = self.m.planner()
        reasons, score = [], 2
        if not pl.ready:
            return {"level": "low", "reasons": ["rules drafted this plan: not enough auction history for the AI yet"]}
        if pl.n_deals < 6:
            score -= 1; reasons.append(f"learned from only {pl.n_deals} deals")
        for book, st in (plan.get("start") or {}).items():
            ai = st.get("ai") or {}
            name = book.replace("grade-", "grade ").replace("contract-", "standing orders, grade ").replace("blended", "mixed lot")
            if ai and ai.get("bidders", 9) < 1.5:
                score -= 1; reasons.append(f"{name}: about {ai['bidders']:g} bidder expected, so little competition")
            if ai and st.get("kg") and ai.get("sold_kg") is not None and ai["sold_kg"] < 0.6 * st["kg"]:
                score -= 1; reasons.append(f"{name}: buyers likely take only about {ai['sold_kg']:,.0f} of {st['kg']:,.0f} kg")
            if ai and ai.get("p_sale", 1) < 0.7:
                score -= 1; reasons.append(f"{name}: buyers may not bid ({round(ai['p_sale'] * 100)}% chance of a sale)")
            if ai and st.get("rule_price") and abs(st["price"] - st["rule_price"]) / max(st["fair"], 0.01) > 0.08:
                score -= 1; reasons.append(f"{name}: AI and rules differ on the opening price by more than 8%")
            if st.get("accept_share") is not None and st["accept_share"] < 0.6:
                score -= 1; reasons.append(f"{name}: only {round(st['accept_share'] * 100)}% of kg asked at or under the forecast")
        level = "high" if score >= 2 else "medium" if score >= 1 else "low"
        return {"level": level, "reasons": reasons or ["history, forecasts and farmers' asks agree"]}

    # ------------------------------------------------------------------ what the operator sees
    def feed(self) -> dict:
        db = self.db
        since = db.val("SELECT MAX(created_at) FROM decisions") or ""
        done = db.q("SELECT action, reason, created_at FROM decisions WHERE executed=1 AND mode='acted' "
                    "ORDER BY id DESC LIMIT 8")
        handed = db.q("SELECT action, reason, created_at FROM approvals WHERE status='pending' ORDER BY id DESC LIMIT 8")
        trust = []
        for a in sorted({r["action"] for r in db.q("SELECT DISTINCT action FROM approvals WHERE status<>'pending'")}):
            r = self.record(a, 10)
            if r["n"]:
                trust.append({"action": LABEL.get(a, a), "approved": r["approved"], "n": r["n"]})
        pl = self.m.planner()
        return {"learned_deals": pl.n_deals, "buyers_known": len(pl.buyers), "planner_ready": pl.ready,
                "done": [dict(d, label=LABEL.get(d["action"], d["action"])) for d in done],
                "handed": [dict(h, label=LABEL.get(h["action"], h["action"])) for h in handed],
                "trust": trust, "now": since}
