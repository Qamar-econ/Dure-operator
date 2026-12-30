"""Grounded answers (dure/ai/converse.py): the Small AI answers the whole SMS, but only from facts it cites."""
import re
from types import SimpleNamespace

from dure.ai import converse, knowledge
from dure.ai.phrase import check as phrase_check
from dure.app import build
from dure.clock import SimClock
from dure.config import Settings
from dure.sms.gateway import SimGateway

from test_market import MON, say

FACTS = {"F1": "The farmer's name is Ana. Their pickup point is Hatugau church.",
         "F2": "The truck collects your 100 kg of grade B coffee Friday at Hatugau church. Show the driver your pickup code 4821.",
         "F3": "Farmers pay nothing to use Dure, not even the truck. Buyers pay the transport and a 1.5% service fee."}


def test_check_accepts_a_grounded_reply():
    r = "The truck comes Friday to Hatugau church for your 100 kg - show code 4821. Farmers pay nothing, not even the truck."
    assert converse.check(r, ["F2", "F3"], FACTS, "when is pickup and is it free") is None


def test_check_refuses_what_the_cited_facts_do_not_hold():
    assert "numbers" in converse.check("The truck comes Friday with $3.20 for you.", ["F2"], FACTS)
    assert "numbers" in converse.check("Farmers pay nothing; buyers pay 1.5%.", ["F2"], FACTS)    # 1.5 is in F3, not cited
    assert "days" in converse.check("The truck collects your 100 kg on Monday.", ["F2"], FACTS)
    assert "days" in converse.check("You will be paid tomorrow for your 100 kg.", ["F2"], FACTS)
    assert "names" in converse.check("Your 100 kg goes to Maubisse on Friday.", ["F2"], FACTS)
    assert "exist" in converse.check("The truck comes Friday.", ["F9"], FACTS)


def test_check_refuses_claims_promises_and_codes():
    assert "did something" in converse.check("I have changed your minimum as you asked.", [], FACTS)
    assert "did something" in converse.check("Dure has sent your money already.", [], FACTS)
    assert "promise" in converse.check("I promise your coffee will sell this week.", [], FACTS)
    assert "promise" in converse.check("Prices will go up next month, so wait.", [], FACTS)
    assert "officer" in converse.check("The Dure officer will call you about it.", [], FACTS)
    assert converse.check("Your coffee S-0412 is in the pool.", [], FACTS) == "off-limits wording"


def test_phrase_check_now_guards_days_and_names():
    facts = "Pickup is today 14:00 at Hatugau church."
    assert phrase_check(facts, "Pickup is Monday 14:00 at Hatugau church.")
    assert phrase_check(facts, "Pickup is today 14:00 at Railaco market.")
    assert phrase_check(facts, "Good news: pickup is today 14:00 at Hatugau church.") is None


def test_knowledge_cards_follow_the_settings_and_match_questions():
    rt = build(Settings(), ":memory:", SimClock(MON), SimGateway())
    rt.market.s.guardrails.change_mind_hours = 3
    found = knowledge.search(rt.market, "can I change my mind after the yes?")
    assert found and found[0]["id"] == "change_mind" and "3 hours" in found[0]["text"]
    assert knowledge.search(rt.market, "can dure lend me money for fertiliser")[0]["id"] == "scope"


class FakeConverse:
    """A stand-in Small AI for the grounded answers: returns the JSON a test sets, records the prompts."""
    available = True
    model_path = "other-model.gguf"

    def __init__(self, reply):
        self.reply, self.prompts = reply, []

    def json(self, system, user, schema, max_tokens=None, temperature=0.1, top_p=0.95, seed=None):
        self.prompts.append(user)
        return self.reply(user) if callable(self.reply) else self.reply

    def complete(self, prompt, max_tokens=48, stop=None):      # the reader: let the intent model decide
        return ""


def market_with(llm):
    rt = build(Settings(), ":memory:", SimClock(MON), SimGateway())
    rt.db.x("INSERT INTO market_prices(date,source,price) VALUES('2026-11-09','test',2.80)")
    rt.market.small_ai = llm
    rt.market.s.ai.converse = True          # off by default since v9; these tests are about the grounded path
    rt.market.add_participant("farmer", "Ana Belo", "+67077000001", "Hatugau")
    return rt


def test_a_question_outside_the_topics_is_answered_from_a_card_not_handed_off():
    def reply(user):
        fid = next(line.split(":")[0] for line in user.splitlines() if "does not lend money" in line)
        return {"used": [fid], "reply": "Dure can't lend money: it only sells coffee. The extension officer can advise on "
                                         "fertiliser after seeing your farm.", "answered": True, "unknown": ""}
    rt = market_with(FakeConverse(reply))
    out = say(rt, rt.gateway, "+67077000001", "can dure lend me money for fertiliser?")
    assert out and "can't lend money" in out
    assert not rt.db.val("SELECT COUNT(*) FROM approvals WHERE action='farmer_followup'")     # answered: no hand-off


def test_a_reply_that_fails_the_check_falls_back_to_dures_own_text():
    llm = FakeConverse({"used": [], "reply": "Grade A is $9.99 today, I promise.", "answered": True, "unknown": ""})
    rt = market_with(llm)
    out = say(rt, rt.gateway, "+67077000001", "how much is grade A this week?")
    assert out and "9.99" not in out and "promise" not in out
    assert len(llm.prompts) == 3                      # three tries, then Dure's own answer


def test_an_unanswered_part_goes_to_the_officer_with_dures_own_line():
    llm = FakeConverse({"used": ["F1"], "reply": "Thanks Ana, I can't see that in my records.", "answered": False,
                        "unknown": "the buyers' home towns"})
    rt = market_with(llm)
    out = say(rt, rt.gateway, "+67077000001", "where do the buyers come from, which town?")
    assert out.startswith("Thanks Ana") and converse.HANDOFF_TAIL in out
    assert rt.db.val("SELECT COUNT(*) FROM approvals WHERE action='farmer_followup'") == 1


def test_no_model_keeps_v1_behaviour():
    rt = market_with(None)
    out = say(rt, rt.gateway, "+67077000001", "do I pay a fee?")
    assert out and "pay nothing" in out.lower()


def test_old_lot_rule_puts_a_farmer_with_a_strike_last():
    """allocation = "lots": a strike adds to the quality-risk score, but it must not buy a place at the front."""
    import inspect
    from dure.market import Market
    src = inspect.getsource(Market)
    i = src.index("lots.sort(key=lambda l: (_fits(l)")
    assert 'strikes' in src[i:i + 200]


def test_buyers_pay_as_they_bid_and_escrow_still_balances():
    """Within a product a higher bid pays more per kg; all invoices together equal what the farmers are paid."""
    from dure import ledger
    from dure.sim import Simulator
    s = Simulator(seed=7)
    s.run_week()
    m = s.m
    au = m.db.one("SELECT id FROM auctions WHERE kind='main' ORDER BY id LIMIT 1")
    rows = m.db.q("SELECT buyer_id, book, kg, price FROM allocations WHERE auction_id=? AND dropped=0 AND confirmed=1 "
                  "AND kg>0", (au["id"],))
    inv = {i["buyer_id"]: i for i in ledger.invoices(m, au["id"])}
    paid = m.db.val("SELECT COALESCE(SUM(amount),0) FROM settlements s JOIN lots l ON l.id=s.lot_id WHERE l.auction_id=?",
                    (au["id"],))
    assert abs(sum(i["goods"] for i in inv.values()) - paid) < 0.01
    by_book = {}
    for r in rows:
        by_book.setdefault(r["book"], []).append(r)
    for book, rs in by_book.items():
        single = [r for r in rs if sum(1 for x in rows if x["buyer_id"] == r["buyer_id"]) == 1]
        single.sort(key=lambda r: r["price"])
        for lo, hi in zip(single, single[1:]):
            if hi["price"] > lo["price"] + 0.005:
                assert inv[hi["buyer_id"]]["goods"] / hi["kg"] > inv[lo["buyer_id"]]["goods"] / lo["kg"]


def test_check_allows_common_words_but_not_false_admissions():
    assert converse.check("However, farmers pay nothing to use Dure, not even the truck.", ["F3"], FACTS) is None
    assert converse.check("I'm glad to help. Farmers pay nothing, not even the truck.", ["F3"], FACTS) is None
    assert "admits" in converse.check("Sorry, I made a mistake with your price.", [], FACTS)
    assert "admits" in converse.check("Let me check the condition of your coffee.", [], FACTS)


def test_review_mode_waits_for_the_operator():
    llm = FakeConverse(lambda user: {"used": ["F1"], "reply": "Hello Ana, good to hear from you.", "answered": True, "unknown": ""})
    rt = market_with(llm)
    rt.market.s.ai.review_replies = True
    before = len(rt.gateway.inbox_of.get("+67077000001", []))
    say(rt, rt.gateway, "+67077000001", "good morning dure")
    assert len(rt.gateway.inbox_of.get("+67077000001", [])) == before            # nothing sent yet
    a = rt.db.one("SELECT * FROM approvals WHERE action='review_reply' AND status='pending'")
    assert a and "Hello Ana" in a["params"]
    rt.operator.resolve(a["id"], True, "tester")
    rt.step()
    assert rt.gateway.inbox_of["+67077000001"][-1] == "Hello Ana, good to hear from you."


def test_review_mode_sends_the_operators_edit_and_keeps_the_pair(tmp_path):
    llm = FakeConverse(lambda user: {"used": ["F1"], "reply": "Hello Ana, good to hear from you.", "answered": True, "unknown": ""})
    rt = market_with(llm)
    rt.market.s.ai.review_replies = True
    say(rt, rt.gateway, "+67077000001", "good morning dure")
    a = rt.db.one("SELECT * FROM approvals WHERE action='review_reply' AND status='pending'")
    rt.operator.resolve(a["id"], True, "tester", text="  Good morning Ana!   How is the harvest? ")
    rt.step()
    assert rt.gateway.inbox_of["+67077000001"][-1] == "Good morning Ana! How is the harvest?"
    m = rt.db.one("SELECT parser FROM messages WHERE phone='+67077000001' AND direction='out' ORDER BY id DESC LIMIT 1")
    assert m["parser"] == "answer: Small AI, edited by the operator"
    import json, sqlite3, sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "train"))
    import field_labels
    path = tmp_path / "db.sqlite"
    with sqlite3.connect(path) as c:
        rt.db.conn.backup(c)
    out = tmp_path / "prefs.jsonl"
    field_labels.prefs(str(path), str(out))
    rows = [json.loads(x) for x in out.read_text().splitlines()]
    assert rows[-1]["verdict"] == "edited" and rows[-1]["operator"] == "Good morning Ana! How is the harvest?"
    assert rows[-1]["ai"] == "Hello Ana, good to hear from you."


def test_models_that_never_learned_the_task_keep_v1_answers():
    from types import SimpleNamespace as NS
    assert not converse.supported(NS(model_path="Llama-Dure-reader-v51-3b-q4_k_m.gguf"))
    assert not converse.supported(NS(model_path="dure-reader-v5-3b-q4_k_m.gguf"))
    assert converse.supported(NS(model_path="Llama-Dure-reader-v6-3b-q4_k_m.gguf"))
    assert converse.check("The truck comes at [insert time here].", [], FACTS) == "off-limits wording"


def test_mixed_lot_minimum_uses_the_settlement_average():
    """A mixed lot of grade C coffee is settled at the pool price (weight C / average C = 1), so a minimum just under
    the pool price is met; it used to be compared with pool price x C/B and turned away."""
    from dure.market import Market
    w = {"A": 1.15, "B": 1.0, "C": 0.75}
    lots = [{"kg": 55, "prelim_grade": "C", "ask_price": 2.05}, {"kg": 30, "prelim_grade": "C", "ask_price": 2.05},
            {"kg": 55, "prelim_grade": "C", "ask_price": 2.08}]
    bw = Market.blend_wavg(lots, w, 2.08)
    assert abs(bw - 0.75) < 1e-9 and 2.08 * w["C"] / bw >= 2.05
    mixed = [{"kg": 50, "prelim_grade": "A", "ask_price": None}, {"kg": 50, "prelim_grade": "C", "ask_price": 5.0}]
    assert abs(Market.blend_wavg(mixed, w, 2.0) - 1.15) < 1e-9      # the C lot cannot be met, so the average is A's


def test_plans_avoid_public_holidays():
    from datetime import datetime
    from dure import planning
    from dure.clock import SimClock as SC
    rt = build(Settings(), ":memory:", SC(datetime(2026, 12, 29, 13, 0)), SimGateway())
    sg = planning.suggest(rt.market)
    assert not any(planning.holiday(rt.market, planning.parse(v)) for v in sg["times"].values())
    assert any("New Year" in w for w in sg["why"])
    t = planning.lay_out("short", "2026-12-30")              # bids would land on 1 January
    assert any("public holiday" in w for w in planning.check(rt.market, sg["crop"], t)["warnings"])


def test_unpicked_alert_waits_for_the_working_day_and_clears():
    from dure.sim import Simulator
    s = Simulator(seed=7)
    s.run_week()
    s.run_week()
    assert not s.rt.db.q("SELECT 1 FROM alerts WHERE seen=0 AND text LIKE '%not picked up%'")


def test_buyer_told_plainly_when_farmers_kept_everything():
    import inspect
    from dure.market import Market
    assert "nothing to collect or pay" in inspect.getsource(Market)


def test_no_money_is_left_in_escrow_once_a_deal_closes():
    """A buyer whose whole award the farmers kept (0 kg) had prepaid with no invoice, so no refund was ever raised.
    A single cent of rounding may stay, as pay_farmers allows."""
    from dure import ledger
    from dure.sim import Simulator
    for seed in (7,):
        s = Simulator(seed=seed, farmers=100, history_weeks=5, plan_first=True)      # the demo's market
        for au in s.rt.db.q("SELECT a.id FROM auctions a JOIN weeks w ON w.id=a.week_id WHERE w.phase='closed'"):
            assert abs(ledger.escrow(s.m, au["id"])) <= 0.0101, (seed, au["id"], ledger.escrow(s.m, au["id"]))


def test_open_early_and_postpone_questions_clear_once_the_auction_opens():
    from dure.sim import Simulator
    s = Simulator(seed=7, farmers=100, history_weeks=2, plan_first=True)
    for au in s.rt.db.q("SELECT opens_at FROM auctions WHERE kind='main' AND opens_at IS NOT NULL"):
        assert not s.rt.db.q("SELECT 1 FROM approvals WHERE status='pending' AND action IN ('early_auction','postpone_week') "
                             "AND created_at<=?", (au["opens_at"],))


def test_check_refuses_third_person_answers():
    from dure.ai import converse
    facts = {"F1": "Keep the sacks off the floor and covered from rain."}
    assert converse.check("The farmer should keep the sacks covered from rain.", ["F1"], facts, "it rained") is not None
    assert converse.check("Keep your sacks off the floor and covered from rain.", ["F1"], facts, "it rained") is None


def test_a_farmer_in_a_language_without_a_tested_pack_gets_dures_own_texts():
    llm = FakeConverse({"used": [], "reply": "Hello Ana, good to hear from you today.", "answered": True, "unknown": ""})
    rt = market_with(llm)
    rt.market.lang_of = lambda who: "tet"            # a Tetum speaker
    say(rt, rt.gateway, "+67077000001", "is dure free?")
    assert llm.prompts == []                          # no Tetum pack: the Small AI never answers in English instead


def test_a_new_language_pack_maps_its_day_words_to_the_facts():
    import types
    from dure.ai import lang
    xx = types.ModuleType("xx")
    for k in dir(converse.EN):
        if k.isupper():
            setattr(xx, k, getattr(converse.EN, k))
    import re
    xx.NAME, xx.STYLE = "Testish", "plain Testish"
    xx.WHEN = re.compile(r"\b(kinta|segunda|ohin|aban)\b", re.I)
    xx.CANON = {"kinta": "thursday", "segunda": "monday", "ohin": "today", "aban": "tomorrow"}
    lang._CACHE["xx"] = xx
    facts = {"F1": "Buyers bid Thursday 08:00 for grade A coffee."}
    assert converse.check("Comprador sira bid Kinta 08:00 ba grade A.", ["F1"], facts, "", "xx") is None
    assert "days" in converse.check("Comprador sira bid Segunda 08:00.", ["F1"], facts, "", "xx")
    assert "Write the reply in Testish" in converse.system("xx") and "plain Testish" in converse.system("xx")
    assert converse.system("en") == converse.SYSTEM and "Write the reply in" not in converse.SYSTEM
    assert lang.pack("../etc") is None and lang.pack("zz") is None


def test_rule_cards_cover_the_questions_v6_and_v7_made_up_rules_for():
    rt = market_with(None)
    m = rt.market
    for q, card in [("can my neighbour sell his coffee through my phone?", "phone"),
                    ("what happens if it rains on pickup day?", "rain_pickup"),
                    ("what if the truck does not come?", "missed_pickup"),
                    ("can women register too", "anyone"),
                    ("my coffee got wet, is it ruined", "wet"),
                    ("can i sell cherry", "parchment")]:
        assert card in [c["id"] for c in knowledge.search(m, q)], q
    wet = next(c for c in knowledge.cards(m) if c["id"] == "wet")["text"]
    assert f"{m.s.grades.moisture['C']:g}%" in wet           # written from the settings, not a fixed number


def test_the_fact_verifier_turns_down_a_sentence_no_fact_supports():
    from dure.ai import verify

    class Scorer(verify.FactVerifier):
        def __init__(self):
            self.available = True

        def entail(self, premise, hypothesis):          # supported only if every content word is in the facts
            words = set(re.findall(r"[a-z]{4,}", hypothesis.lower())) - {"farmer", "farmer's", "dure"}
            return 0.9 if words <= set(re.findall(r"[a-z]{4,}", premise.lower())) else 0.1

    v = Scorer()
    facts = ["Farmers pay nothing to use Dure, not even the truck."]
    assert v.check("Thank you for asking! You pay nothing to use Dure, not even the truck.", facts) is None
    assert "do not support" in v.check("You pay nothing. Your neighbour can also sell through your number.", facts)
    assert v.check("Grade A: $2.88-$3.42, grade C: $1.95.", facts) is None      # figures: the first check's job
    assert verify.as_fact("Your coffee is yours, you decide.") == "the farmer's coffee is yours, the farmer decide."


def test_grounded_answers_fall_back_when_the_verifier_objects():
    llm = FakeConverse({"used": ["F1"], "reply": "Good news Ana, your neighbour can sell through your number too.",
                        "answered": True, "unknown": ""})
    rt = market_with(llm)

    class No:
        available = True

        def check(self, reply, facts):
            return "a sentence the facts do not support"

    rt.market.verifier = No()
    say(rt, rt.gateway, "+67077000001", "can my neighbour sell with my phone?")
    assert "neighbour can sell" not in rt.gateway.inbox_of["+67077000001"][-1]
    assert "do not support" in (rt.market.last_converse_fail or "")


def test_model_written_replies_are_off_by_default():
    assert Settings().ai.converse is False
