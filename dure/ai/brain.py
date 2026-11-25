"""Tier 2: the operator brain.

Every hour it reads a compact summary of the market and proposes actions, each with a
reason. It has no direct power: proposals go through the guardrails, and in shadow mode
they are only logged and compared with the rule policy.
"""
from __future__ import annotations

import json

from .llm import LocalLLM
from ..guardrails import ACTIONS, BRAIN_ACTIONS

SCHEMA = {
    "type": "object",
    "properties": {
        "proposals": {
            "type": "array",
            "maxItems": 4,
            "items": {
                "type": "object",
                "properties": {
                    # reason first: the model states the facts, then picks the action that follows from them
                    "reason": {"type": "string", "maxLength": 240},
                    "action": {"type": "string", "enum": BRAIN_ACTIONS},
                    "lots": {"type": "array", "items": {"type": "string"}, "maxItems": 20},
                },
                "required": ["reason", "action", "lots"],
            },
        }
    },
    "required": ["proposals"],
}


def system_prompt() -> str:
    lines = [f"- {a}: {ACTIONS[a]['desc']}" + (" List the lot codes in 'lots'." if ACTIONS[a]["params"] else
                                               " Leave 'lots' empty.")
             for a in BRAIN_ACTIONS]
    return (
        "You help run Dure, a weekly coffee market for smallholder farmers in Ermera, Timor-Leste, that works by SMS (prices in US dollars). "
        "Each hour you read the market state (JSON) and propose what to do now. Guardrails check every "
        "proposal and some need a human's approval. Give each a one-sentence reason a field officer understands.\n"
        "Operating rules (use the pre-computed fields; do not do date arithmetic yourself):\n"
        "1. Farmers are never forced to sell. Do not change the weekly schedule without a clear reason.\n"
        "2. If phase is 'intake' and intake_closed is true: if volume_ok and buyers_ok are both true (or "
        "postpones_in_a_row >= 1), propose open_main_auction; otherwise propose postpone_week. This comes first.\n"
        "3. If intake_closed is false and lots_needing_advice is not empty, propose send_storage_advice with exactly "
        "those codes.\n"
        "4. If intake_closed is false, rain_forecast is true, auction_running is false, buyers_with_demand >= 1, "
        "express_ask_ok is true and lots_over_express_threshold is not empty, propose express_auction with "
        "exactly those codes (it asks the operator once a day, and a yes opens the quick sale the next morning).\n"
        "5. If farmers_waiting_to_vote > 0 and hours_until_vote_close is between 0 and 2, propose send_vote_reminder.\n"
        "6. If (reference_price is null or reference_age_days > 14) and stale_price_alert is not in "
        "actions_done_this_week, propose stale_price_alert.\n"
        "7. Never propose open_main_auction while intake_closed is false. If nothing applies, propose no_action.\n"
        "Allowed actions:\n" + "\n".join(lines) + "\nAnswer with JSON only."
    )


class Brain:
    def __init__(self, llm: LocalLLM | None):
        self.llm = llm

    @property
    def available(self) -> bool:
        return bool(self.llm and self.llm.available)

    def propose(self, state: dict) -> list[dict] | None:
        if not self.available:
            return None
        out = self.llm.json(system_prompt(), "STATE: " + json.dumps(state, separators=(",", ":")), SCHEMA,
                            max_tokens=320)
        if not isinstance(out, dict) or not isinstance(out.get("proposals"), list):
            return None
        props = []
        for p in out["proposals"][:4]:
            if not isinstance(p, dict) or p.get("action") not in BRAIN_ACTIONS:
                continue
            params = {"lots": [str(x).upper() for x in p.get("lots") or []]} if ACTIONS[p["action"]]["params"] else {}
            props.append({"action": p["action"], "params": params, "reason": str(p.get("reason", ""))[:300]})
        return props


SUMMARY_SCHEMA = {
    "type": "object",
    "properties": {"summary": {"type": "string", "maxLength": 700}},
    "required": ["summary"],
}

SUMMARY_SYSTEM = (
    "You write a short morning briefing for the field officer who runs Dure, a weekly coffee market by SMS "
    "in Ermera, Timor-Leste (prices in US dollars). The JSON lists facts already checked by the system: 'attention' items need action today, 'fine' "
    "items are in order. Rewrite them as 2 to 5 plain, friendly sentences, attention items first. Use only these "
    "facts; do not add, change or contradict any number or claim. If 'attention' is empty, say nothing needs "
    "action. Answer with JSON only."
)


def briefing(llm, facts: dict) -> str | None:
    """Text only: the briefing has no power over the market."""
    if not (llm and llm.available):
        return None
    out = llm.json(SUMMARY_SYSTEM, "FACTS: " + json.dumps(facts, separators=(",", ":")), SUMMARY_SCHEMA, max_tokens=260)
    if not isinstance(out, dict) or not isinstance(out.get("summary"), str):
        return None
    return " ".join(out["summary"].split())[:700]
