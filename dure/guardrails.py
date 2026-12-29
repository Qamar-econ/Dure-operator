"""Guardrails: the only path from a proposed action to an executed one.

Whoever proposes an action (the rule policy or the AI brain), it must be on this list, its
parameters must check out against the current market, and its level decides what happens:
  auto    - executed now
  notify  - executed now, operator is told
  approve - waits in the approval queue for a person
Anything else is blocked and logged.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

from .clock import iso, parse

ACTIONS: dict[str, dict] = {
    "no_action":            {"level": "auto",    "params": {}, "desc": "Do nothing this hour."},
    "open_main_auction":    {"level": "auto",    "params": {}, "desc": "Open the weekly auction at intake close (only at or after the scheduled time)."},
    "postpone_week":        {"level": "approve", "params": {}, "desc": "Roll this week's lots to next week when volume or buyers are too low."},
    "early_auction":        {"level": "approve", "params": {}, "desc": "Close intake and open the main auction before the scheduled time."},
    "express_auction":      {"level": "approve",  "params": {"lots": "lot_codes", "at": "time_opt"}, "desc": "Auction high-risk lots in a short separate auction (tomorrow morning, once the day's pooling is over)."},
    "send_storage_advice":  {"level": "auto",    "params": {"lots": "lot_codes"}, "desc": "Text farmers how to protect lots whose quality risk is rising."},
    "send_vote_reminder":   {"level": "auto",    "params": {}, "desc": "Remind farmers who have not answered YES/NO."},
    "stale_price_alert":    {"level": "auto",  "params": {}, "desc": "Tell the operator the reference price is out of date."},
    # Raised by the engine itself, always decided by a person:
    "accept_below_reserve": {"level": "approve", "params": {}, "desc": "Accept a pool price below the reserve."},
    "award_truck_over_cap": {"level": "approve", "params": {}, "desc": "Award a truck job above the transport cap."},
    "apply_quality_penalty": {"level": "approve", "params": {}, "desc": "Apply the graduated quality penalty to a farmer."},
    "resolve_dispute":      {"level": "approve", "params": {}, "desc": "Order a re-test of the sealed sample."},
    "review_photo":         {"level": "approve", "params": {}, "desc": "Two lots were sent with what looks like the same photo."},
    "farmer_followup":      {"level": "approve", "params": {}, "desc": "A farmer complained or asked for a person: call them back."},
    "review_reply":         {"level": "approve", "params": {}, "desc": "Check an answer the Small AI wrote before it is sent (review mode)."},
    "approve_auction_plan": {"level": "approve", "params": {}, "desc": "Review the products and starting prices before bidding opens."},
}

# The brain may propose only these; engine-raised approvals are never brain actions.
BRAIN_ACTIONS = ["no_action", "open_main_auction", "postpone_week", "early_auction", "express_auction",
                 "send_storage_advice", "send_vote_reminder", "stale_price_alert"]


@dataclass
class Verdict:
    level: str          # auto | notify | approve | blocked
    reason: str = ""
    params: dict | None = None


def check(m, action: str, params: dict | None) -> Verdict:
    params = params or {}
    spec = ACTIONS.get(action)
    if not spec:
        return Verdict("blocked", f"unknown action '{action}'")
    clean: dict = {}
    for k, kind in spec["params"].items():
        v = params.get(k)
        if kind == "lot_codes":
            if not isinstance(v, list) or not v:
                return Verdict("blocked", f"{k} must be a non-empty list of lot codes")
            codes = []
            for c in v[:50]:
                l = m.lot(str(c).upper())
                if not l:
                    return Verdict("blocked", f"lot {c} does not exist")
                codes.append(l["code"])
            clean[k] = codes
        elif kind == "time_opt":                       # an optional moment (ISO) the action should happen at
            if v:
                try:
                    clean[k] = iso(parse(str(v)))
                except Exception:
                    return Verdict("blocked", f"{k} is not a valid time")
    w = m.week()
    t = m.times(w)
    g = m.s.guardrails
    now = m.now

    # Market facts the guardrails check for every proposer (rules or AI) alike.
    offered_kg = m.db.val("SELECT COALESCE(SUM(kg),0) FROM lots WHERE week_id=? AND status='offered'", (w["id"],))
    buyers = m.db.val("SELECT COUNT(DISTINCT buyer_id) FROM demand WHERE week_id=? AND kg>0", (w["id"],))
    market_ok = offered_kg >= g.min_auction_kg and buyers >= g.min_buyers
    postpones_left = (m.db.flag("postpones_in_a_row", 0) or 0) < g.max_postpones_in_a_row
    level = spec["level"]

    if action == "open_main_auction":
        if w["phase"] != "intake":
            return Verdict("blocked", "intake is not open")
        if now < t["intake_close"]:
            return Verdict("blocked", "before the scheduled intake close; use early_auction")
        if offered_kg == 0:
            return Verdict("blocked", "no lots offered")
        if not market_ok and postpones_left and m.db.flag("postpone_rejected_week") != w["id"]:
            level = "approve"   # thin market: a person decides between auctioning and postponing
    if action == "postpone_week":
        if w["phase"] != "intake" or now < t["intake_close"]:
            return Verdict("blocked", "postpone is decided at intake close")
        if not postpones_left:
            return Verdict("blocked", "already postponed last week; the operator must decide by hand")
        if market_ok:
            return Verdict("blocked", f"volume ({offered_kg:,.0f} kg) and buyers ({buyers}) meet the minimum")
    if action == "early_auction":
        if w["phase"] != "intake" or now >= t["intake_close"]:
            return Verdict("blocked", "early auction only during intake")
        if not market_ok:
            return Verdict("blocked", "volume or buyers below the minimum")
    if action == "express_auction":
        if not m.db.flag("rain_forecast", False):
            return Verdict("blocked", "express auctions are for weather risk; no rain forecast is set")
        if buyers < 1:
            return Verdict("blocked", "no buyer has declared demand this week")
        if clean.get("at"):                              # a quick sale at a set time must end before the main auction opens
            if parse(clean["at"]) + timedelta(hours=m.s.schedule.express_round_hours) > t["intake_close"]:
                return Verdict("blocked", "the quick sale would still be running when the main auction opens")
        elif (t["intake_close"] - now).total_seconds() < 24 * 3600:
            return Verdict("blocked", "the main auction is less than 24 h away")
        for c in clean["lots"]:
            l = m.lot(c)
            if l["status"] != "offered":
                return Verdict("blocked", f"{c} is not waiting in intake")
            if l["risk"] < g.express_risk:
                return Verdict("blocked", f"{c} risk {l['risk']:.0f} is below the express threshold {g.express_risk:.0f}")
        if m.db.val("SELECT COUNT(*) FROM auctions WHERE status IN ('planned','round1','round2')"):
            return Verdict("blocked", "another auction is running")
        kg = sum(m.lot(c)["kg"] for c in clean["lots"])
        if kg < g.min_book_kg:
            return Verdict("blocked", f"{kg:,.0f} kg is too little for its own deal (minimum {g.min_book_kg:,.0f} kg); "
                                      f"storage advice protects it until the main auction")
    if action == "send_storage_advice":
        for c in clean["lots"]:
            l = m.lot(c)
            if l["advice_sent"]:
                return Verdict("blocked", f"advice already sent for {c}")
            if l["status"] != "offered" or l["risk"] < g.advice_risk:
                return Verdict("blocked", f"{c} does not need storage advice (risk {l['risk']:.0f})")
    if action == "send_vote_reminder":
        if not m.db.val("SELECT COUNT(*) FROM lots WHERE status='priced'"):
            return Verdict("blocked", "no farmer is waiting to vote")
        import json as _json
        pending = [_json.loads(a["result"])["_pricing"]["vote_close"]
                   for a in m.db.q("SELECT result FROM auctions WHERE status='vote'")]
        if pending and all(m.db.flag(f"reminded:{vc}") for vc in pending):
            return Verdict("blocked", "the reminder for this vote was already sent")
    if action == "stale_price_alert":
        age = m.reference_age_days()
        if age is not None and age <= g.stale_price_days:
            return Verdict("blocked", f"reference price is only {age} days old")
    return Verdict(level, "", clean)
