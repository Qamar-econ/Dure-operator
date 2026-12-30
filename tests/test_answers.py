"""Dure's assembled answers (dure/ai/answers.py): the Small AI or the rules pick, Dure's own sentences answer."""
import json

from dure.ai import answers, knowledge
from dure.app import build
from dure.clock import SimClock
from dure.config import Settings
from dure.sms.gateway import SimGateway

from test_market import MON, say


def market():
    clock = SimClock(MON)
    gw = SimGateway()
    rt = build(Settings(), ":memory:", clock, gw)
    rt.market.add_participant("farmer", "Ana Belo", "+67077000001", "Hatugau")
    clock.advance(90)
    rt.step()
    return rt, gw


def test_every_card_has_words_for_the_farmer():
    rt, _ = market()
    cards = {c["id"]: c for c in knowledge.cards(rt.market)}
    for cid in answers.CARDS:
        assert cards[cid]["say"], cid
        assert "farmer's" not in cards[cid]["say"] and "The farmer" not in cards[cid]["say"]


def test_two_questions_get_one_sms_with_both_answers():
    rt, gw = market()
    out = say(rt, gw, "+67077000001", "when is pickup and when do i get paid?")
    assert "pickup point" in out.lower() or "truck" in out.lower()
    assert "mobile money" in out.lower()
    assert "picked by rules" in rt.db.one("SELECT parser FROM messages WHERE direction='out' ORDER BY id DESC LIMIT 1")["parser"]


def test_a_rule_question_is_answered_from_its_card_not_made_up():
    rt, gw = market()
    out = say(rt, gw, "+67077000001", "can my neighbour sell his coffee through my phone?")
    assert "with their own phone" in out
    out = say(rt, gw, "+67077000001", "what happens if it rains on pickup day?")
    assert "Rain does not move a pickup by itself" in out


def test_a_worry_gets_a_kind_first_line():
    rt, gw = market()
    out = say(rt, gw, "+67077000001", "i'm worried my coffee is too wet, will you still take it?")
    assert out.split()[0] in ("I", "That's") and "moisture" in out


def test_a_part_no_answer_covers_goes_to_the_officer():
    rt, gw = market()
    out = say(rt, gw, "+67077000001", "when is pickup? and my daughter is getting married next month, any advice")
    assert "officer" in out.lower()
    assert rt.db.one("SELECT 1 FROM approvals WHERE action='farmer_followup' AND status='pending'")


def settle(rt):
    """Let the drafts thread the step started finish, then write any draft still waiting."""
    t = getattr(rt, "_drafter", None)
    if t:
        t.join(10)
    rt.market.write_drafts(rt.lock, 5)


class FakePicker:
    """A v10-named reader that picks what a test sets, and writes drafts for the officer."""
    available = True

    def __init__(self, version, pick=None, draft=None):
        self.model_path = f"Llama-Dure-reader-v{version}-3b-q4_k_m.gguf"
        self.pick, self.draft, self.calls = pick, draft, []

    def complete(self, prompt, max_tokens=48, stop=None):
        return ""

    def complete_json(self, prompt, schema, max_tokens=60, temperature=0.0, top_p=0.9, seed=None):
        self.calls.append(prompt)
        if "Answers:\nprice_now" in prompt:
            return self.pick
        return self.draft


def test_only_a_reader_trained_on_the_list_picks():
    rt, _ = market()
    m = rt.market
    m.small_ai = FakePicker(7, {"answers": ["fees"], "feeling": "none", "other": False})
    assert answers.pick(m, "when is pickup?")["by"] == "rules"
    m.small_ai = FakePicker(10, {"answers": ["fees", "nonsense"], "feeling": "happy", "other": False})
    r = answers.pick(m, "when is pickup?")
    assert r == {"answers": ["fees"], "feeling": "happy", "other": False, "by": "Small AI"}


def test_the_officer_gets_a_checked_draft_and_can_send_it():
    rt, gw = market()
    m = rt.market
    m.small_ai = FakePicker(10, {"answers": [], "feeling": "none", "other": True},
                            draft={"used": ["F1"], "reply": "Hello Ana, thank you for your message.", "answered": True,
                                   "unknown": ""})
    say(rt, gw, "+67077000001", "can i bring my coffee to the market in dili myself to sell")
    settle(rt)
    a = rt.db.one("SELECT * FROM approvals WHERE action='review_reply' AND status='pending'")
    assert a and json.loads(a["params"])["draft"] is True and "Draft:" in a["reason"]
    rt.operator.resolve(a["id"], True, "operator")
    rt.market.pump_outbox()
    assert gw.inbox_of["+67077000001"][-1] == "Hello Ana, thank you for your message."


def test_a_draft_that_fails_the_checks_is_not_offered():
    rt, gw = market()
    m = rt.market
    m.small_ai = FakePicker(10, {"answers": [], "feeling": "none", "other": True},
                            draft={"used": [], "reply": "I promise your coffee will sell for $9.00 this week.",
                                   "answered": True, "unknown": ""})
    say(rt, gw, "+67077000001", "can i bring my coffee to the market in dili myself to sell")
    settle(rt)
    assert not rt.db.one("SELECT 1 FROM approvals WHERE action='review_reply'")
    assert rt.db.one("SELECT 1 FROM approvals WHERE action='farmer_followup' AND status='pending'")
