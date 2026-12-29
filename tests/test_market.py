"""Scenario tests. Each one plays out a row of the scenario playbook in the simulator."""
import json
from pathlib import Path
from datetime import datetime, timedelta

import pytest

from dure.ai.brain import Brain
from dure.ai.reader import Reader, RuleReader
from dure.app import build
from dure.clock import SimClock
from dure.config import Settings
from dure.guardrails import check
from dure.sim import Simulator
from dure.sms.gateway import SimGateway

MON = datetime(2026, 11, 9, 5, 0)


class FakeLLM:
    """Stands in for a GGUF model: returns whatever JSON the test sets."""
    available = True

    def __init__(self, reply):
        self.reply = reply
        self.calls = 0

    def json(self, system, user, schema, max_tokens=None):
        self.calls += 1
        return self.reply(user) if callable(self.reply) else self.reply


def small_market(settings=None, ref=2.80):
    clock = SimClock(MON)
    gw = SimGateway()
    rt = build(settings or Settings(), ":memory:", clock, gw)
    rt.db.x("INSERT INTO market_prices(date,source,price) VALUES('2026-11-09','test',?)", (ref,))
    return rt, clock, gw


def say(rt, gw, phone, text, ch="sell"):
    gw.inject(ch, phone, text)
    rt.step()
    return gw.inbox_of.get(phone, [])[-1] if gw.inbox_of.get(phone) else None


def advance_to(rt, clock, t, step=15):
    while clock.now() < t:
        clock.advance(step)
        rt.step()


# ---------------------------------------------------------------- full week
@pytest.mark.parametrize("seed", [7, 11, 23])
def test_full_week_closes_and_balances(seed):
    s = Simulator(seed=seed)
    s.run_week()
    db = s.rt.db
    assert db.one("SELECT phase FROM weeks")["phase"] == "closed"
    # every inspected lot is paid exactly final kg x price
    for st in db.q("SELECT * FROM settlements"):
        assert st["status"] == "paid"
        assert abs(st["amount"] - st["kg"] * st["price"]) < 0.01
    # no lot is left in limbo (unsold coffee a farmer moved to the next pool waits there, on offer)
    assert not db.q("SELECT * FROM lots WHERE status IN ('offered','in_auction','priced','yes','picked') "
                    "AND NOT (status='offered' AND carried_from IS NOT NULL)")


def test_blended_settlement_preserves_the_clearing_total():
    s = Simulator(seed=7)
    s.run_until(datetime(2026, 11, 12, 15, 0))     # Thu after clearing and confirmation
    db = s.rt.db
    au = db.one("SELECT * FROM auctions WHERE kind='main'")
    meta = json.loads(au["result"])["_pricing"]
    # every product: what its farmers are offered adds up to its pool price x their kg (same grade, same pay)
    checked = 0
    for book, info in meta["books"].items():
        if not info.get("price"):
            continue
        lots = [l for l in db.q("SELECT * FROM lots WHERE auction_id=? AND status IN ('priced','yes','no')", (au["id"],))
                if s.m.book_of(l) == book]
        if not lots:
            continue
        paid = sum(l["offered_price"] * l["kg"] for l in lots)
        expected = info["price"] * sum(l["kg"] for l in lots)
        assert abs(paid - expected) / expected < 0.002, book   # rounding of per-kg prices only
        if book != "blended":
            assert len({l["offered_price"] for l in lots}) == 1, book
        checked += 1
    assert checked


def test_sms_fit_one_joined_message():
    """Texts go out whole (the relay joins up to 4 SMS parts), never as '1/2' fragments."""
    s = Simulator(seed=11)
    s.run_week()
    out = [m["text"] for m in s.rt.db.q("SELECT text FROM messages WHERE direction='out'")]
    assert all(len(t) <= 600 for t in out) and not any(t[:4] in ("1/2 ", "2/2 ") for t in out)


def test_pickup_list_is_anonymous():
    s = Simulator(seed=7)
    s.run_week()
    db = s.rt.db
    drv = {p["phone"] for p in db.q("SELECT phone FROM participants WHERE role='driver'")}
    farmer_names = [p["name"] for p in db.q("SELECT name FROM participants WHERE role='farmer'")]
    farmer_phones = [p["phone"] for p in db.q("SELECT phone FROM participants WHERE role='farmer'")]
    texts = [m["text"] for m in db.q("SELECT * FROM messages WHERE direction='out'") if m["phone"] in drv]
    lists = [t for t in texts if "pickup list" in t or "bags code" in t]
    assert lists
    for t in lists:
        assert not any(n in t for n in farmer_names)
        assert not any(ph in t for ph in farmer_phones)


# ---------------------------------------------------------------- farmers
def test_offer_is_only_saved_after_ok():
    rt, clock, gw = small_market()
    rt.market.add_participant("farmer", "Mary Banda", "+2609710001", "Chikanta School")
    clock.advance(90); rt.step()
    reply = say(rt, gw, "+2609710001", "I have 6 bags of coffee, minimum $2.90")
    assert reply.split('\n\n')[1].startswith('300 kg of coffee') and "Pickup at Chikanta School" in reply
    assert rt.db.val("SELECT COUNT(*) FROM lots") == 0
    reply = say(rt, gw, "+2609710001", "OK")
    assert "in this week's pool" in reply
    l = rt.db.one("SELECT * FROM lots")
    assert (l["kg"], l["bags"], l["ask_price"]) == (300, 6, 2.9)


def test_missing_quantity_and_pickup_are_asked_for():
    rt, clock, gw = small_market()
    clock.advance(90); rt.step()
    assert "REG" in say(rt, gw, "+2609710009", "hello")
    assert "registered" in say(rt, gw, "+2609710009", "REG Peter Phiri, Mbabala")
    assert "waiting for the Dure officer" in say(rt, gw, "+2609710009", "sell coffee")   # SMS sign-ups are checked first
    p = rt.market.by_phone("+2609710009")
    rt.market.verify_farmer(p["id"]); clock.advance(3); rt.step()
    assert p["farmer_code"] in " ".join(gw.inbox_of["+2609710009"][-2:])
    assert "How much" in say(rt, gw, "+2609710009", "sell coffee")
    assert say(rt, gw, "+2609710009", "4 bags").split('\n\n')[1].startswith('200 kg of coffee')   # pickup came from registration
    rt.market.add_participant("farmer", "No Place", "+2609710008")
    say(rt, gw, "+2609710008", "300 kg coffee")
    assert "Where should the truck" in gw.inbox_of["+2609710008"][-1]
    assert "Pickup at Batoka Junction" in say(rt, gw, "+2609710008", "Batoka Junction")


def test_selling_code_from_another_phone():
    rt, clock, gw = small_market()
    clock.advance(90); rt.step()
    pid = rt.market.add_participant("farmer", "Owner", "+2609710021", "Chikanta School")
    code = rt.market.participant(pid)["farmer_code"]
    reply = say(rt, gw, "+2609710099", f"{code.replace('-', '')} 4 bags dry")
    assert "Replies go to the farmer's own phone" in reply            # the borrowed phone learns nothing
    assert gw.inbox_of["+2609710021"][-1].split('\n\n')[1].startswith('200 kg of coffee')   # the owner confirms on their phone
    assert rt.db.val("SELECT COUNT(*) FROM participants WHERE phone='+2609710099'") == 0


def test_buyer_without_paid_subscription_cannot_bid():
    rt, clock, gw = small_market()
    rt.settings.billing.buyer_monthly_fee = 50
    pid = rt.market.add_participant("buyer", "B", "+2609620001")
    p = rt.market.participant(pid)
    assert not rt.market.subscription_ok(p)
    rt.market.extend_subscription(pid)
    assert rt.market.subscription_ok(rt.market.participant(pid))


def test_edit_and_cancel():
    rt, clock, gw = small_market()
    rt.market.add_participant("farmer", "A", "+2609710001", "X")
    clock.advance(90); rt.step()
    say(rt, gw, "+2609710001", "200 kg coffee grade C"); say(rt, gw, "+2609710001", "OK")
    assert rt.db.one("SELECT prelim_grade FROM lots")["prelim_grade"] == "C"
    assert "is now 250 kg" in say(rt, gw, "+2609710001", "EDIT S-0001 250kg")
    assert rt.db.val("SELECT COUNT(*) FROM lots") == 1             # a change, never a second offer
    assert rt.db.one("SELECT kg FROM lots")["kg"] == 250
    assert "out of the pool" in say(rt, gw, "+2609710001", "CANCEL S-0001")


def test_duplicate_text_is_ignored():
    rt, clock, gw = small_market()
    rt.market.add_participant("farmer", "A", "+2609710001", "X")
    clock.advance(90); rt.step()
    gw.inject("sell", "+2609710001", "300kg dry"); gw.inject("sell", "+2609710001", "300kg dry")
    rt.step()
    assert rt.db.val("SELECT COUNT(*) FROM messages WHERE status='duplicate'") == 1


def test_suspended_farmer_cannot_sell():
    rt, clock, gw = small_market()
    pid = rt.market.add_participant("farmer", "A", "+2609710001", "X")
    rt.db.x("UPDATE participants SET suspended_until='2026-11-20 00:00' WHERE id=?", (pid,))
    clock.advance(90); rt.step()
    assert "again from" in say(rt, gw, "+2609710001", "300kg dry")


# ---------------------------------------------------------------- operator judgement
def test_low_volume_is_postponed_only_with_approval_and_rolls_over():
    s = Simulator(seed=3, farmers=4, buyers=3)
    s.run_until(datetime(2026, 11, 11, 18, 30), operator=False)
    db = s.rt.db
    ap = db.one("SELECT * FROM approvals WHERE action='postpone_week'")
    assert ap and ap["status"] == "pending"
    assert db.one("SELECT phase FROM weeks")["phase"] == "intake"       # nothing happened yet
    s.rt.operator.resolve(ap["id"], True)
    assert db.one("SELECT phase FROM weeks")["phase"] == "postponed"
    offered = db.val("SELECT COUNT(*) FROM lots WHERE status='offered'")
    s.run_until(datetime(2026, 11, 16, 7, 0), operator=False)            # next Monday
    w2 = db.one("SELECT * FROM weeks ORDER BY id DESC")
    assert w2["phase"] == "intake"
    assert db.val("SELECT COUNT(*) FROM lots WHERE week_id=? AND status='offered'", (w2["id"],)) >= offered


def test_rejected_postpone_opens_the_auction_instead():
    s = Simulator(seed=3, farmers=4, buyers=3)
    s.run_until(datetime(2026, 11, 11, 18, 30), operator=False)
    ap = s.rt.db.one("SELECT * FROM approvals WHERE action='postpone_week'")
    s.rt.operator.resolve(ap["id"], False)
    s.step(operator=False)
    assert s.rt.db.one("SELECT * FROM auctions WHERE kind='main'")


def test_bids_far_below_the_opening_price_never_reach_farmers():
    """Buyers bidding far under the fair price are refused at the opening price; if a product still clears under its
    reserve, a person decides. Either way no farmer is offered a low price."""
    s = Simulator(seed=7, reference_price=12.0)   # buyers bid around 9, fair price ~12
    s.ref = 9.0
    s.run_until(datetime(2026, 11, 12, 14, 30), operator=False)
    db = s.rt.db
    assert db.val("SELECT COUNT(*) FROM lots WHERE status='priced'") == 0
    refused = [t for ph, box in s.gw.inbox_of.items() for t in box if "opens at" in t]
    held = db.q("SELECT * FROM approvals WHERE action='accept_below_reserve' AND status='pending'")
    assert refused or held
    for a in held:
        s.rt.operator.resolve(a["id"], False)
    s.run_until(datetime(2026, 11, 12, 16, 0), operator=False)
    assert db.val("SELECT COUNT(*) FROM lots WHERE status='unsold'") > 0


def test_rain_triggers_storage_advice_and_express_auction():
    rt, clock, gw = small_market()
    m = rt.market
    m.add_participant("buyer", "P1", "+2609620001")
    for i in range(3):
        m.add_participant("farmer", f"F{i}", f"+26097200{i:02d}", "Mbabala Market")
    clock.advance(90); rt.step()
    say(rt, gw, "+2609620001", "DEMAND 5000 3.00", "buy")
    for i in range(3):
        say(rt, gw, f"+26097200{i:02d}", "10 bags still drying"); say(rt, gw, f"+26097200{i:02d}", "OK")
    rt.db.set_flag("rain_forecast", True, m.nows())
    advance_to(rt, clock, clock.now() + timedelta(hours=4))
    acts = {d["action"] for d in rt.db.q("SELECT action FROM decisions WHERE executed=1")}
    assert "send_storage_advice" in acts
    assert not rt.db.one("SELECT * FROM approvals WHERE action='express_auction'")      # the day's pooling is not over yet
    advance_to(rt, clock, clock.now().replace(hour=16, minute=30))
    # a new market has no auction history: the brain hands the express deal to a person instead of opening it alone
    task = rt.db.one("SELECT * FROM approvals WHERE action='express_auction' AND status='pending'")
    assert task and "tomorrow" in task["reason"]
    rt.operator.resolve(task["id"], True)
    assert not rt.db.one("SELECT * FROM auctions WHERE kind='express'")                # a yes means tomorrow morning, not now
    advance_to(rt, clock, (clock.now() + timedelta(days=1)).replace(hour=8, minute=30))
    assert rt.db.one("SELECT * FROM auctions WHERE kind='express'")
    assert any("dry it more" in t for t in gw.inbox_of["+2609720000"])


def test_the_quick_sale_question_comes_once_a_day_even_after_a_no():
    st = Settings(); st.guardrails.min_buyers = 1
    rt, clock, gw = small_market(st)
    m = rt.market
    m.add_participant("buyer", "P1", "+2609620001")
    for i in range(3):
        m.add_participant("farmer", f"F{i}", f"+26097200{i:02d}", "Mbabala Market")
    clock.advance(90); rt.step()
    say(rt, gw, "+2609620001", "DEMAND 5000 3.00", "buy")
    for i in range(3):
        say(rt, gw, f"+26097200{i:02d}", "10 bags still drying"); say(rt, gw, f"+26097200{i:02d}", "OK")
    rt.db.set_flag("rain_forecast", True, m.nows())
    n = lambda: rt.db.val("SELECT COUNT(*) FROM approvals WHERE action='express_auction'")
    advance_to(rt, clock, clock.now().replace(hour=16, minute=30))
    assert n() == 1
    rt.operator.resolve(rt.db.one("SELECT id FROM approvals WHERE action='express_auction'")["id"], False)
    advance_to(rt, clock, clock.now().replace(hour=23, minute=0))
    assert n() == 1                                      # a no is not asked again the same evening
    advance_to(rt, clock, (clock.now() + timedelta(days=1)).replace(hour=15, minute=0))
    assert n() == 1                                      # nor tomorrow before the day's pooling is over
    advance_to(rt, clock, clock.now().replace(hour=16, minute=30))
    assert n() == 2                                      # rain that lasts: one question the next day


def test_a_sold_lot_nobody_picked_up_is_put_to_the_operator_and_the_cycle_then_closes():
    rt, clock, gw = small_market()
    m = rt.market
    m.add_participant("farmer", "F0", "+2609730001", "Mbabala Market")
    clock.advance(90); rt.step()
    say(rt, gw, "+2609730001", "10 bags dry"); say(rt, gw, "+2609730001", "OK")
    w = m.week()
    lot = rt.db.one("SELECT * FROM lots LIMIT 1")
    rt.db.x("UPDATE lots SET status='yes' WHERE id=?", (lot["id"],))
    m.set_phase(w["id"], "pickup")
    advance_to(rt, clock, m.times(w)["pickup"] + timedelta(days=1, hours=19))
    task = rt.db.one("SELECT * FROM approvals WHERE action='close_unpicked' AND status='pending'")
    assert task and lot["code"] in task["reason"]
    assert rt.db.val("SELECT phase FROM weeks WHERE id=?", (w["id"],)) == "pickup"
    rt.operator.resolve(task["id"], False)                       # keep waiting: asked again tomorrow, not now
    advance_to(rt, clock, clock.now().replace(hour=23, minute=30))
    assert rt.db.val("SELECT COUNT(*) FROM approvals WHERE action='close_unpicked'") == 1
    advance_to(rt, clock, (clock.now() + timedelta(days=1)).replace(hour=12))
    task = rt.db.one("SELECT * FROM approvals WHERE action='close_unpicked' AND status='pending'")
    assert task
    rt.operator.resolve(task["id"], True)
    assert rt.db.val("SELECT status FROM lots WHERE id=?", (lot["id"],)) == "no"
    rt.step()
    assert "not collected" in gw.inbox_of["+2609730001"][-1] and "record" in gw.inbox_of["+2609730001"][-1]
    assert not rt.db.q("SELECT 1 FROM reputation_events WHERE kind='no_show'")      # nobody knows whose fault it was
    advance_to(rt, clock, clock.now() + timedelta(hours=2))
    assert rt.db.val("SELECT phase FROM weeks WHERE id=?", (w["id"],)) in ("settle", "closed")


def test_buyer_who_does_not_confirm_is_replaced():
    s = Simulator(seed=11)
    for p in [p for p in s.people if p.role == "buyer"][:4]:      # the big buyers win coffee but do not answer the confirmation
        p.traits["confirms"] = False
    s.run_until(datetime(2026, 11, 12, 17, 0))
    db = s.rt.db
    dropped = db.q("SELECT * FROM allocations WHERE dropped=1 AND confirmed=0")
    assert dropped
    events = db.q("SELECT * FROM reputation_events WHERE kind='no_confirm'")
    assert events
    # pay-as-bid: every award, after the re-clearing too, is at a price that buyer bid for that product
    for a in db.q("SELECT * FROM allocations WHERE dropped=0 AND book NOT LIKE 'contract-%'"):
        assert db.val("SELECT COUNT(*) FROM bids WHERE auction_id=? AND buyer_id=? AND book=? AND abs(price-?)<1e-9",
                      (a["auction_id"], a["buyer_id"], a["book"], a["price"])), a


def test_buyer_conditions_but_no_blocking():
    rt, clock, gw = small_market()
    m = rt.market
    bid = m.add_participant("buyer", "Picky", "+2609620001")
    rt.db.x("UPDATE participants SET min_grade='A' WHERE id=?", (bid,))
    for i in range(3):
        m.add_participant("farmer", f"F{i}", f"+26097200{i:02d}", "X", reputation=40)
    clock.advance(90); rt.step()
    for i in range(3):
        say(rt, gw, f"+26097200{i:02d}", "40 bags dry"); say(rt, gw, f"+26097200{i:02d}", "OK")
    pin = m.issue_pin(bid)
    m.open_auction("main")
    assert "PIN is missing" in say(rt, gw, "+2609620001", "BID BLEND 9 2000", "buy")
    assert "can't take a bid" in say(rt, gw, "+2609620001", f"BID BLEND 9 2000 #{pin}", "buy")


# ---------------------------------------------------------------- trucks
def test_truck_retender_then_alert_when_nobody_bids():
    s = Simulator(seed=7, drivers=2, rescue_trucks=False)   # nobody phones a driver: the alert stays
    s.m.s.trucks.auto_book = False                # this test is about the open SMS tender
    for p in s.people:
        if p.role == "driver":
            p.traits["bids"] = False
    s.run_until(datetime(2026, 11, 13, 1, 0))
    db = s.rt.db
    assert db.one("SELECT status FROM truck_jobs")["status"] == "failed"
    assert db.q("SELECT * FROM decisions WHERE action='retender_truck'")
    assert db.q("SELECT * FROM alerts WHERE level='critical'")


def test_driver_who_does_not_accept_is_replaced():
    s = Simulator(seed=7, drivers=4)
    s.m.s.trucks.auto_book = False                # this test is about the open SMS tender
    for p in s.people:
        if p.role == "driver":
            p.traits["bids"] = True
            p.traits["accepts"] = False
    first = None
    s.run_until(datetime(2026, 11, 12, 22, 15))
    j = s.rt.db.one("SELECT * FROM truck_jobs")
    first = j["driver_id"]
    s.run_until(datetime(2026, 11, 12, 23, 0))
    j = s.rt.db.one("SELECT * FROM truck_jobs")
    assert first in json.loads(j["rejected_drivers"])


# ---------------------------------------------------------------- guardrails and AI
def test_guardrails_block_bad_proposals():
    rt, clock, gw = small_market()
    clock.advance(90); rt.step()
    m = rt.market
    assert check(m, "open_main_auction", {}).level == "blocked"         # before close
    assert check(m, "express_auction", {"lots": ["S-9999"]}).level == "blocked"
    assert check(m, "delete_all_lots", {}).level == "blocked"
    assert check(m, "postpone_week", {}).level == "blocked"


def test_brain_in_shadow_mode_only_logs():
    st = Settings(); st.ai.brain_mode = "shadow"
    rt, clock, gw = small_market(st)
    rt.operator.brain = Brain(FakeLLM({"proposals": [{"action": "early_auction", "reason": "test"}]}))
    clock.advance(90); rt.step()
    rows = rt.db.q("SELECT * FROM decisions WHERE source='brain'")
    assert rows and all(r["mode"] == "shadow" and r["executed"] == 0 for r in rows)
    assert rt.db.one("SELECT phase FROM weeks")["phase"] == "intake"
    assert rt.operator.shadow_score()["proposals"] >= 1


def test_a_language_model_never_acts_even_if_settings_ask_for_it():
    st = Settings(); st.ai.brain_mode = "active"; st.ai.brain_actions_enabled = ["send_storage_advice", "early_auction"]
    rt, clock, gw = small_market(st)
    m = rt.market
    m.add_participant("farmer", "A", "+2609710001", "X")
    clock.advance(90); rt.step()
    say(rt, gw, "+2609710001", "300kg not dry"); say(rt, gw, "+2609710001", "OK")
    rt.db.set_flag("rain_forecast", True, m.nows())
    rt.operator.brain = Brain(FakeLLM({"proposals": [
        {"action": "send_storage_advice", "lots": ["S-0001"], "reason": "rain"},
        {"action": "early_auction", "reason": "why not"}]}))
    rt.operator._last_brain_hour = None
    clock.advance(60); rt.step()
    assert not rt.db.q("SELECT * FROM decisions WHERE source='brain' AND executed=1")
    assert not rt.db.one("SELECT * FROM auctions")


def test_guardrails_hold_market_rules_for_any_proposer():
    s = Simulator(seed=3, farmers=4, buyers=3)
    s.run_until(datetime(2026, 11, 11, 18, 30), operator=False)
    m = s.rt.market
    # thin market: opening the auction is not automatic, a person decides
    assert check(m, "open_main_auction", {}).level == "approve"
    s2 = Simulator(seed=7)
    s2.run_until(datetime(2026, 11, 11, 17, 45), operator=False)
    s2.clock.advance(30); s2.m.tick()
    assert check(s2.m, "postpone_week", {}).level == "blocked"   # healthy market: no postponing
    assert check(s2.m, "express_auction", {"lots": ["S-0001"]}).level == "blocked"


def test_small_ai_cannot_invent_numbers():
    """The Small AI may say what a message means; a number it returns is kept only if the message states it."""
    from types import SimpleNamespace
    from dure.ai.understand import Understander
    sa = SimpleNamespace(available=True, model_path="Llama-Dure-reader-v51-3b-q4_k_m.gguf",
                         complete=lambda prompt, max_tokens=48: '{"act": "offer", "kg": 900, "ask": 3.5, "bags": 4}')
    out = Understander(sa).read("selling my coffee, it is dry, the sacks near the road")
    assert out["act"] == "offer"
    assert "kg" not in out and "ask" not in out and "bags" not in out


def test_reader_falls_back_to_rules_when_model_unsure():
    r = Reader(FakeLLM({"intent": "sell", "confidence": 0.2}))
    it = r.read("maybe something", "farmer")
    assert it.parser == "rules"


def test_rule_reader_commands():
    rr = RuleReader()
    assert rr.read("BID W46 A 9.80 4,000", "buyer").fields == {"auction": "W46", "book": "grade-A", "price": 9.8, "kg": 4000.0}
    assert rr.read("bid t-118 1450", "driver").fields == {"job": "T-118", "price": 1450.0}
    assert rr.read("Six bags, still drying, $2.85", "farmer").fields == {"bags": 6, "price": 2.85, "dryness": "not_dry"}


# ---------------------------------------------------------------- robustness
def test_send_failures_are_retried_three_times():
    rt, clock, gw = small_market()
    rt.market.add_participant("farmer", "A", "+2609710001", "X")
    gw.fail_next = 2
    for _ in range(3):
        clock.advance(90 if _ == 0 else 15); rt.step()
    m = rt.db.one("SELECT * FROM messages WHERE direction='out'")
    assert m["status"] == "sent" and m["attempts"] == 3


def test_restart_recovers_mid_week(tmp_path):
    db = tmp_path / "dure.db"
    s = Simulator(seed=7, db_path=str(db))
    s.run_until(datetime(2026, 11, 12, 9, 0))
    before = s.rt.db.val("SELECT COUNT(*) FROM bids")
    # a new runtime on the same file picks up exactly where the old one stopped
    rt2 = build(Settings(), str(db), s.clock, s.gw)
    s.rt, s.m = rt2, rt2.market
    s.run_week()
    assert rt2.db.val("SELECT COUNT(*) FROM bids") >= before
    assert rt2.db.one("SELECT phase FROM weeks")["phase"] == "closed"


def test_dispute_goes_to_a_person():
    s = Simulator(seed=7)
    s.run_until(datetime(2026, 11, 13, 23, 0))
    l = s.rt.db.one("SELECT l.*, p.phone FROM lots l JOIN participants p ON p.id=l.farmer_id "
                    "WHERE l.status IN ('inspected','settled') LIMIT 1")
    s.gw.inject("sell", l["phone"], f"DISPUTE {l['code']} moisture meter was wrong")
    s.rt.step()
    ap = s.rt.db.one("SELECT * FROM approvals WHERE action='resolve_dispute'")
    assert ap and ap["status"] == "pending"


def test_backfill_fills_declined_kg_at_the_same_price_cap():
    """A farmer says NO; an unsold lot in the same book fills the gap at the same price, never higher (whole lots)."""
    st = Settings(); st.guardrails.min_buyers = 1; st.guardrails.allocation = "lots"
    rt, clock, gw = small_market(st)
    m = rt.market
    bid = m.add_participant("buyer", "Processor A", "+260961000001")
    pin = m.issue_pin(bid)
    m.add_participant("driver", "Driver", "+260951000001", capacity_kg=20000)
    phones = [f"+26097300{i:04d}" for i in range(4)]
    for i, ph in enumerate(phones):
        m.add_participant("farmer", f"F{i}", ph, "Mbabala Market", reputation=40)
    clock.advance(90); rt.step()
    say(rt, gw, "+260961000001", "DEMAND 4000 3.00", "buy")
    for ph in phones:
        say(rt, gw, ph, "2000 kg dry"); say(rt, gw, ph, "OK")
    advance_to(rt, clock, datetime(2026, 11, 12, 8, 30))           # intake closed, plan reviewed, bidding open
    au = rt.db.one("SELECT * FROM auctions")
    assert len(m.open_supply(au["id"])) == 1                         # one pool: all four lots are the same grade
    book = next(iter(m.open_supply(au["id"])))
    say(rt, gw, "+260961000001", f"BID {'BLEND' if book == 'blended' else book[-1]} 3.00 4000 #{pin}", "buy")
    advance_to(rt, clock, datetime(2026, 11, 12, 14, 15))          # cleared
    say(rt, gw, "+260961000001", f"CONFIRM #{pin}", "buy")
    advance_to(rt, clock, datetime(2026, 11, 12, 15, 30))          # priced, vote open
    priced = rt.db.q("SELECT l.*, p.phone FROM lots l JOIN participants p ON p.id=l.farmer_id WHERE l.status='priced'")
    unsold = rt.db.q("SELECT l.*, p.phone FROM lots l JOIN participants p ON p.id=l.farmer_id WHERE l.status='unsold'")
    assert len(priced) == 2 and len(unsold) == 2
    price = priced[0]["offered_price"]
    say(rt, gw, priced[0]["phone"], "NO"); say(rt, gw, priced[1]["phone"], "YES")
    advance_to(rt, clock, datetime(2026, 11, 12, 20, 15))          # vote closes: backfill offers go out
    offered = rt.db.q("SELECT l.*, p.phone FROM lots l JOIN participants p ON p.id=l.farmer_id WHERE l.status='priced'")
    assert len(offered) == 1 and offered[0]["offered_price"] <= price
    say(rt, gw, offered[0]["phone"], "YES")
    advance_to(rt, clock, datetime(2026, 11, 12, 22, 0))
    au = rt.db.one("SELECT * FROM auctions")
    assert au["status"] == "done"
    yes_kg = rt.db.val("SELECT SUM(kg) FROM lots WHERE status='yes'")
    assert yes_kg == 4000
    assert rt.db.val("SELECT SUM(kg) FROM allocations WHERE dropped=0") == 4000   # buyer gets the full award
    left = [l for l in unsold if l["code"] != offered[0]["code"]][0]
    assert rt.db.one("SELECT status FROM lots WHERE code=?", (left["code"],))["status"] == "unsold"


def test_express_lots_are_picked_up_the_next_day():
    st = Settings(); st.guardrails.min_buyers = 1
    rt, clock, gw = small_market(st)
    m = rt.market
    bid = m.add_participant("buyer", "P", "+260961000001"); pin = m.issue_pin(bid)
    drv = m.add_participant("driver", "D", "+260951000001", capacity_kg=20000); dpin = m.issue_pin(drv)
    for i in range(3):
        m.add_participant("farmer", f"F{i}", f"+26097400{i:04d}", "Mbabala Market")
    clock.advance(90); rt.step()
    say(rt, gw, "+260961000001", "DEMAND 3000 2.90", "buy")
    for i in range(3):
        say(rt, gw, f"+26097400{i:04d}", "10 bags still drying"); say(rt, gw, f"+26097400{i:04d}", "OK")
    rt.db.set_flag("rain_forecast", True, m.nows())
    advance_to(rt, clock, clock.now().replace(hour=16, minute=30))
    task = rt.db.one("SELECT * FROM approvals WHERE action='express_auction' AND status='pending'")
    if task:                                   # new market: the brain asks first
        rt.operator.resolve(task["id"], True)
    advance_to(rt, clock, (clock.now() + timedelta(days=1)).replace(hour=8, minute=30))      # the quick sale opens next morning
    au = rt.db.one("SELECT * FROM auctions WHERE kind='express'")
    assert au
    book = next(iter(m.open_supply(au["id"])))
    say(rt, gw, "+260961000001", f"BID {'BLEND' if book == 'blended' else book[-1]} 2.90 1500 #{pin}", "buy")
    from dure.clock import parse as p_
    advance_to(rt, clock, p_(au["round2_close"]) + timedelta(minutes=15))     # cleared
    say(rt, gw, "+260961000001", f"CONFIRM #{pin}", "buy")
    advance_to(rt, clock, clock.now() + timedelta(hours=1, minutes=15))
    for l in rt.db.q("SELECT l.*, p.phone FROM lots l JOIN participants p ON p.id=l.farmer_id WHERE l.status='priced'"):
        say(rt, gw, l["phone"], "YES")
    advance_to(rt, clock, clock.now() + timedelta(hours=2, minutes=15))
    job = rt.db.one("SELECT * FROM truck_jobs")
    assert job and job["urgent"] == 1
    tender = gw.inbox_of["+260951000001"][-1]
    assert "truck job" in tender.lower() and (clock.now() + timedelta(days=1)).strftime("%a") in tender


def test_late_start_and_offers_after_close_roll_to_next_week():
    clock = SimClock(datetime(2026, 11, 13, 10, 0))      # a Friday, after offers closed
    gw = SimGateway()
    rt = build(Settings(), ":memory:", clock, gw)
    rt.market.add_participant("farmer", "F", "+260971000001", "X")
    rt.step()
    assert rt.db.one("SELECT phase FROM weeks")["phase"] == "closed"
    say(rt, gw, "+260971000001", "6 bags dry")
    assert "next week" in say(rt, gw, "+260971000001", "OK")
    advance_to(rt, clock, datetime(2026, 11, 16, 7, 0))    # Monday
    w2 = rt.db.one("SELECT * FROM weeks ORDER BY id DESC")
    assert w2["phase"] == "intake"
    assert rt.db.one("SELECT week_id, status FROM lots") == {"week_id": w2["id"], "status": "offered"}


def test_dispute_retest_corrects_pay_and_reverses_penalty():
    s = Simulator(seed=7)
    while s.clock.now() < datetime(2026, 11, 13, 23, 0):           # no operator, except to book the truck if over budget
        s.step(15, operator=False)
        for a in s.rt.db.q("SELECT id FROM approvals WHERE status='pending' AND action='award_truck_over_cap'"):
            s.rt.operator.resolve(a["id"], True)
        s.rescue_failed_trucks()
    db, m = s.rt.db, s.m
    l = db.one("SELECT l.*, p.phone FROM lots l JOIN participants p ON p.id=l.farmer_id WHERE l.status='inspected' "
               "LIMIT 1")
    # suppose intake measured it wet and a penalty was applied
    m.apply_quality_penalty(l["code"])
    assert m.participant(l["farmer_id"])["strikes"] == 1
    before = db.one("SELECT amount FROM settlements WHERE lot_id=?", (l["id"],))["amount"]
    s.gw.inject("sell", l["phone"], f"DISPUTE {l['code']} my beans were dry"); s.rt.step()
    ap = db.one("SELECT * FROM approvals WHERE action='resolve_dispute'")
    s.rt.operator.resolve(ap["id"], True)
    msg = m.retest(l["code"], 10.5, 0.4, 4.0)
    assert "grade A" in msg or "grade B" in msg
    f = m.participant(l["farmer_id"])
    assert f["strikes"] == 0 and f["suspended_until"] is None
    assert db.one("SELECT status FROM disputes")["status"] == "resolved"
    assert db.one("SELECT amount FROM settlements WHERE lot_id=?", (l["id"],))["amount"] >= before
    assert "no re-test" in m.retest(l["code"], 10, 0, 0)        # one re-test per approved dispute


def test_briefing_is_text_only_and_sees_no_sms():
    seen = {}
    def reply(user):
        seen["facts"] = user
        return {"summary": "Week W46 is in intake. Lots are coming in."}
    s = Simulator(seed=7)
    s.run_until(datetime(2026, 11, 10, 9, 0))
    before = s.rt.db.val("SELECT COUNT(*) FROM decisions")
    text = s.rt.operator.write_briefing(FakeLLM(reply))
    assert text.startswith("Week W46")
    facts = s.rt.operator.briefing_facts()
    assert any("rising quality risk" in a for a in facts["attention"]) or facts["fine"]
    assert s.rt.db.flag("briefing")["text"] == text
    assert s.rt.db.val("SELECT COUNT(*) FROM decisions") == before          # no actions taken
    names = [p["name"] for p in s.rt.db.q("SELECT name FROM participants")]
    assert not any(n in seen["facts"] for n in names)                       # no personal data sent to the model
    assert "bags" not in seen["facts"]                                      # no SMS text either


def test_trucks_are_booked_from_the_driver_database():
    s = Simulator(seed=7, drivers=4)
    s.run_until(datetime(2026, 11, 13, 7, 0))
    db = s.rt.db
    jobs = db.q("SELECT * FROM truck_jobs")
    assert jobs and all(j["status"] in ("accepted", "picking", "delivered") for j in jobs)
    assert db.q("SELECT * FROM decisions WHERE action='auto_book_truck'")
    assert not db.q("SELECT * FROM truck_bids")          # booked directly, no open tender needed


def test_credit_approval_is_not_asked_again():
    from dure.sim import Simulator
    s = Simulator(seed=7, db_path=":memory:", settings=Settings.for_profile("coffee-tl"))   # coffee buyers sometimes pay late
    s.rt.settings.trucks.auto_book = True
    for _ in range(4 * 24 * 6):
        s.step(15, operator=False)
        for a in s.rt.db.q("SELECT id FROM approvals WHERE status='pending' AND action='buyer_not_prepaid'"):
            s.rt.operator.resolve(a["id"], True)
    rows = s.rt.db.q("SELECT params, COUNT(*) n FROM approvals WHERE action='buyer_not_prepaid' GROUP BY params")
    assert rows and all(r["n"] == 1 for r in rows), rows


def test_escrow_never_goes_negative():
    """Payouts and fees come only from money buyers paid in, even when the operator lets pickups go ahead on credit."""
    from dure.sim import Simulator
    from dure import ledger
    s = Simulator(seed=7, db_path=":memory:")
    for _ in range(4 * 24 * 6):
        s.step(15, operator=False)
        for a in s.rt.db.q("SELECT id FROM approvals WHERE status='pending'"):
            s.rt.operator.resolve(a["id"], True)
        for au in s.rt.db.q("SELECT id FROM auctions"):
            assert ledger.escrow(s.m, au["id"]) >= -0.01, (au["id"], ledger.escrow(s.m, au["id"]))


def test_sack_count_becomes_kg_and_tetum_is_asked_for_english():
    from dure.sim import Simulator
    from dure.config import Settings
    s = Simulator(seed=7, db_path=":memory:", settings=Settings.for_profile("coffee-tl"))
    s.run_until(s.clock.now().replace(hour=7))
    f = next(p for p in s.people if p.role == "farmer")
    s.held.add(f.pid)
    s.gw.inject("sell", f.phone, "Good morning, I have 2 bags of coffee grade B, price 2.75")
    s.rt.step()
    reply = s.gw.inbox_of[f.phone][-1]
    assert "100 kg" in reply and "2.75" in reply, reply
    s.gw.inject("sell", f.phone, "Bondia, hau iha kafe saku 2 grade B, folin 2.75")      # Tetum: not acted on
    s.rt.step()
    reply = s.gw.inbox_of[f.phone][-1]
    assert "English" in reply, reply
    s.gw.inject("sell", f.phone, "OK")
    s.rt.step()
    assert s.rt.db.val("SELECT COUNT(*) FROM lots WHERE farmer_id=? AND kg=100", (f.pid,)) == 1


def test_buyer_can_bid_with_just_a_price_and_confirm_with_ok():
    from dure.sim import Simulator
    from dure.config import Settings
    from datetime import timedelta
    s = Simulator(seed=7, db_path=":memory:", settings=Settings.for_profile("coffee-tl"))
    s.run_until(s.clock.now().replace(hour=9) + timedelta(days=3))          # Thursday 09:00, round 1 open
    b = next(p for p in s.people if p.role == "buyer")
    s.held.add(b.pid)
    au = s.rt.db.one("SELECT * FROM auctions WHERE status='round1' ORDER BY id DESC LIMIT 1")
    assert au
    n = s.rt.db.val("SELECT COUNT(*) FROM bids WHERE buyer_id=?", (b.pid,))
    s.gw.inject("buy", b.phone, f"2.95 #{b.traits['pin']}")
    s.rt.step()
    assert s.rt.db.val("SELECT COUNT(*) FROM bids WHERE buyer_id=?", (b.pid,)) == n + 1, s.gw.inbox_of[b.phone][-1]
    assert "Got your sealed bid" in s.gw.inbox_of[b.phone][-1]
    s.gw.inject("buy", b.phone, "2.97")                                    # no PIN: refused
    s.rt.step()
    assert "PIN" in s.gw.inbox_of[b.phone][-1]


def test_buyer_same_as_last_week_and_nothing_this_week():
    from dure.sim import Simulator
    from dure.config import Settings
    from datetime import timedelta
    s = Simulator(seed=7, db_path=":memory:", settings=Settings.for_profile("coffee-tl"), history_weeks=1)
    s.run_until(s.clock.now().replace(hour=9))
    b = next(p for p in s.people if p.role == "buyer"); s.held.add(b.pid)
    wk = s.m.week()["id"]
    s.gw.inject("buy", b.phone, "same as last week"); s.rt.step()
    assert any(w in s.gw.inbox_of[b.phone][-1] for w in ("Got it", "earlier order"))
    s.gw.inject("buy", b.phone, "nothing this week"); s.rt.step()
    assert "nothing for you this week" in s.gw.inbox_of[b.phone][-1]
    assert not s.rt.db.val("SELECT COUNT(*) FROM demand WHERE week_id=? AND buyer_id=? AND kg>0", (wk, b.pid))


def test_auction_plan_review_edit_approve_and_deadline():
    from dure.sim import Simulator
    from dure.config import Settings
    s = Simulator(seed=7, db_path=":memory:", settings=Settings.for_profile("coffee-tl"), history_weeks=2)
    s.run_until(datetime(2026, 11, 11, 18, 30), operator=False)
    au = s.rt.db.one("SELECT * FROM auctions WHERE kind='main' AND status='planned'")
    assert au, "the main auction waits for review"
    v = s.m.plan_view(au["id"])
    total = v["total_kg"]
    assert v["start"] and all(x["price"] <= x["fair"] for x in v["start"].values())
    assert s.rt.db.one("SELECT * FROM approvals WHERE action='approve_auction_plan' AND status='pending'")
    # the operator folds grade B into the mixed lot and lowers one opening price: the total stays the same
    b0 = next(b for b in v["start"] if b != "grade-B")      # a book that stays when grade B is folded
    v2 = s.m.edit_plan(au["id"], {"grade-B": 0}, {b0: round(v["start"][b0]["fair"] * 0.9, 2)}, "maria")
    assert abs(v2["total_kg"] - total) < 0.01 and "grade-B" not in v2["books"]
    # the folded grade can be given its pool back, and the opening price the operator set stays through other edits
    assert v2["grades"]["B"]["movable"] > 0 and v2["grades"]["B"]["own"] == 0
    kept = v2["start"][b0]["price"]
    v3 = s.m.edit_plan(au["id"], {"grade-B": v2["grades"]["B"]["movable"]}, {}, "maria")
    assert "grade-B" in v3["books"] and abs(v3["total_kg"] - total) < 0.01
    if b0 in v3["start"]:
        assert v3["start"][b0]["price"] == kept and v3["start"][b0]["set_by"] == "maria"
    v4 = s.m.edit_plan(au["id"], {}, {}, "maria", reset=True)            # back to Dure's first proposal
    assert abs(v4["total_kg"] - total) < 0.01 and not v4["edited"] and set(v4["books"]) == set(v["books"])
    s.m.edit_plan(au["id"], {"grade-B": 0}, {}, "maria")
    # the mixed lot can be set directly: coffee leaving it goes back to the grade pools, the total never changes
    v5 = s.m.plan_view(au["id"])
    mixed = v5["books"]["blended"]["kg"]
    v6 = s.m.edit_plan(au["id"], {"blended": mixed / 2}, {}, "maria")
    assert abs(v6["total_kg"] - total) < 0.01 and v6["books"].get("blended", {"kg": 0})["kg"] <= mixed
    v7 = s.m.edit_plan(au["id"], {"blended": 0}, {}, "maria")               # an empty mixed lot is allowed
    assert abs(v7["total_kg"] - total) < 0.01 and v7["books"].get("blended", {"kg": 0})["kg"] < mixed
    import pytest as _pt
    with _pt.raises(ValueError):                                         # outside the allowed band
        s.m.edit_plan(au["id"], {}, {next(iter(v7["start"])): 0.01}, "maria")
    # nobody approves: bidding opens with the plan at the deadline, and buyers see opening prices
    s.run_until(datetime(2026, 11, 12, 8, 15), operator=False)
    au = s.rt.db.one("SELECT * FROM auctions WHERE id=?", (au["id"],))
    assert au["status"] == "round1" and au["approved_by"]
    assert any(", from $" in t for box in s.gw.inbox_of.values() for t in box)


def test_registry_brief_checks_every_number_and_workbook_is_text_safe(tmp_path):
    import io, zipfile
    from dure.web import registry
    from dure.web.xlsx import workbook
    assert registry.check("Lebudu, W45: 40% of 5 lots (W43-W44: 0%).", [40, 5, 0])
    assert not registry.check("Lebudu, W45: 41% of 5 lots.", [40, 5])
    b = workbook([("Trades", [{"village": "=HYPERLINK(\"x\")", "kg": 50}])])
    xml = zipfile.ZipFile(io.BytesIO(b)).read("xl/worksheets/sheet1.xml").decode()
    assert "<f>" not in xml and 't="inlineStr"' in xml and "&lt;" not in xml.split("HYPERLINK")[0][-5:]


def test_a_loosely_read_withdrawal_is_confirmed_first():
    from dure.config import Settings
    rt, clock, gw = small_market(Settings.for_profile("coffee-tl"), ref=3.0)
    rt.market.add_participant("farmer", "A", "+2609710001", "X")
    clock.advance(90); rt.step()
    say(rt, gw, "+2609710001", "I have 200 kg of coffee"); say(rt, gw, "+2609710001", "yes")
    assert rt.db.one("SELECT status FROM lots")["status"] == "offered"
    real = rt.market.understander.read
    rt.market.understander.read = lambda text, ctx="none": {"act": "withdraw", "by": {"act": "intent model"}}
    assert "Reply YES to withdraw" in say(rt, gw, "+2609710001", "was my offer received?")
    assert rt.db.one("SELECT status FROM lots")["status"] == "offered"
    rt.market.understander.read = real
    assert "stays in the pool" in say(rt, gw, "+2609710001", "no")
    assert rt.db.one("SELECT status FROM lots")["status"] == "offered"
    assert "out of the pool" in say(rt, gw, "+2609710001", "please withdraw my offer")


def test_a_buyer_not_prepaid_alert_clears_once_the_buyer_pays():
    """The question 'allow on credit or drop?' goes away by itself when the money arrives."""
    from dure import ledger
    s = Simulator(seed=7)
    s.run_week()
    m, db = s.m, s.rt.db
    au = db.one("SELECT * FROM auctions WHERE status='done' ORDER BY id DESC LIMIT 1")
    inv = next(i for i in ledger.invoices(m, au["id"]))
    if inv["balance"] > 0.01:
        ledger.record_receipt(m, au["id"], inv["buyer_id"], inv["balance"], "bank transfer (test)")
    params = json.dumps({"auction_id": au["id"], "buyer_id": inv["buyer_id"]}, sort_keys=True)
    db.x("INSERT INTO approvals(created_at,action,params,reason) VALUES(?,?,?,?)", (m.nows(), "buyer_not_prepaid", params, "test"))
    db.x("DELETE FROM flags WHERE key LIKE 'money_closed:%'")
    s.rt.operator.money_tick()
    assert db.val("SELECT status FROM approvals WHERE action='buyer_not_prepaid' AND params=? ORDER BY id DESC", (params,)) == "cleared"


def test_a_reminded_buyer_is_texted_once_and_pays_in_the_simulation():
    """Remind by SMS: one text to the buyer (not again within six hours), and the simulated buyer then pays."""
    from dure import ledger
    s = Simulator(seed=7, settings=Settings.for_profile("coffee-tl"))
    s.LATE_PAYER = 1.0                               # every buyer lets it slip this week
    m, db, op = s.m, s.rt.db, s.rt.operator
    inv = au = None
    for _ in range(7 * 96):                          # until a deal is done and a buyer still owes for it
        s.step(15, operator=False)
        au = db.one("SELECT * FROM auctions WHERE status='done' ORDER BY id DESC LIMIT 1")
        inv = next((i for i in ledger.invoices(m, au["id"]) if i["balance"] > 0.01), None) if au else None
        if inv:
            break
    params = json.dumps({"auction_id": au["id"], "buyer_id": inv["buyer_id"]}, sort_keys=True)
    aid = db.x("INSERT INTO approvals(created_at,action,params,reason) VALUES(?,?,?,?)", (m.nows(), "buyer_not_prepaid", params, "x"))
    assert inv["balance"] > 0.01
    phone = m.participant(inv["buyer_id"])["phone"]
    assert op.remind_buyer(aid) == "reminded"
    assert op.remind_buyer(aid) == "already reminded"
    m.pump_outbox()
    assert db.val("SELECT COUNT(*) FROM messages WHERE direction='out' AND phone=? AND text LIKE 'Reminder from Dure%'", (phone,)) >= 1
    for _ in range(12):
        s.step(15, operator=False)
    paid = next(i for i in ledger.invoices(m, au["id"]) if i["buyer_id"] == inv["buyer_id"])
    assert paid["balance"] <= 0.01
    assert db.val("SELECT status FROM approvals WHERE id=?", (aid,)) in ("pending", "cleared")


def test_a_win_held_below_the_reserve_cannot_be_confirmed():
    """A buyer is never asked to pay for coffee they were not told they won: while the Operator decides on a
    price below the reserve, 'ok' gets 'nothing waiting', not a total and a deposit request."""
    s = Simulator(seed=7, settings=Settings.for_profile("coffee-tl"))
    while not s.rt.db.one("SELECT 1 FROM auctions WHERE status='confirm'"):
        s.step(15, operator=False)
    db, m = s.rt.db, s.m
    au = db.one("SELECT * FROM auctions WHERE status='confirm'")
    res = json.loads(au["result"])
    a = db.one("SELECT * FROM allocations WHERE auction_id=? AND confirmed=0 AND dropped=0", (au["id"],))
    assert a, "no award to test with"
    db.x("UPDATE allocations SET confirmed=1 WHERE auction_id=? AND buyer_id=? AND book<>?", (au["id"], a["buyer_id"], a["book"]))
    res[a["book"]]["held"] = True
    db.x("UPDATE auctions SET result=? WHERE id=?", (json.dumps(res), au["id"]))
    phone = m.participant(a["buyer_id"])["phone"]
    pin = next(x.traits["pin"] for x in s.people if x.pid == a["buyer_id"])
    s.gw.inject(m.s.buy_channel, phone, f"ok thanks #{pin}")
    s.rt.step(); m.pump_outbox()
    last = db.one("SELECT text FROM messages WHERE direction='out' AND phone=? ORDER BY id DESC LIMIT 1", (phone,))["text"]
    assert "nothing waiting" in last
    assert db.val("SELECT confirmed FROM allocations WHERE id=?", (a["id"],)) == 0


def test_a_message_naming_a_lot_is_read_as_about_that_lot():
    """'cancel S-0001, I need the money now' withdraws (not a payment complaint); 'S-0001 ok to sell at 3.10' changes
    the minimum (not a new offer)."""
    from dure.config import Settings
    rt, clock, gw = small_market(Settings.for_profile("coffee-tl"), ref=3.0)
    rt.market.add_participant("farmer", "A", "+67071000001", "X")
    clock.advance(90); rt.step()
    say(rt, gw, "+67071000001", "I have 200 kg coffee grade A, minimum 3.40"); clock.advance(5); say(rt, gw, "+67071000001", "yes")
    clock.advance(5)
    assert "minimum $3.10" in say(rt, gw, "+67071000001", "S-0001 ok to sell at 3.10 now")
    assert rt.db.one("SELECT ask_price FROM lots")["ask_price"] == 3.1
    clock.advance(5)
    assert "out of the pool" in say(rt, gw, "+67071000001", "cancel S-0001, I need the money now")
    assert rt.db.one("SELECT status FROM lots")["status"] == "cancelled"


# ---------------------------------------------------------------- v3.1 market rules
def test_allocation_is_pay_as_bid_in_units_with_a_soft_cap():
    rt, clock, gw = small_market(Settings.for_profile("coffee-tl"), ref=3.0)
    m = rt.market
    bids = [{"buyer_id": 1, "price": 3.2, "kg": 1000, "round": 1}, {"buyer_id": 2, "price": 3.0, "kg": 130, "round": 1}]
    al = {b: (kg, p) for b, kg, p in m.allocate(bids, 1000)}
    # the top bidder is held to half in the first pass; the second takes whole 25 kg units; the rest goes back to the top
    assert al[2] == (125, 3.0) and al[1] == (875, 3.2)
    assert sum(k for k, _ in al.values()) == 1000
    # one bidder alone is not capped
    assert m.allocate(bids[:1], 600) == [(1, 600, 3.2)]


def test_standing_orders_fill_from_good_records_and_keep_a_share_for_newcomers():
    st = Settings.for_profile("coffee-tl"); st.guardrails.min_buyers = 1
    rt, clock, gw = small_market(st, ref=3.0)
    m = rt.market
    b = m.add_participant("buyer", "Roaster", "+67061000001")
    clock.advance(90); rt.step()
    good = [m.add_participant("farmer", f"G{i}", f"+6707300{i:04d}", "Hatugau", reputation=85) for i in range(4)]
    new = [m.add_participant("farmer", f"N{i}", f"+6707400{i:04d}", "Hatugau", reputation=50) for i in range(3)]
    for pid in good + new:
        p = m.participant(pid)
        say(rt, gw, p["phone"], "50 kg grade B dry"); say(rt, gw, p["phone"], "yes")
    with pytest.raises(ValueError):                                    # a new buyer (reputation 50) has not earned a fixed order
        m.propose_standing_order(b, "B", 200, 0.03)
    with pytest.raises(ValueError):                                    # an exception needs a written reason
        m.propose_standing_order(b, "B", 200, 0.03, "ok")
    m.db.x("UPDATE participants SET reputation=72 WHERE id=?", (b,))   # with the record, no exception is needed
    oid = m.propose_standing_order(b, "B", 200, 0.03)
    assert rt.db.val("SELECT status FROM standing_orders WHERE id=?", (oid,)) == "proposed"   # waits for a person
    ap = rt.db.one("SELECT * FROM approvals WHERE action='approve_standing_order'")
    rt.operator.resolve(ap["id"], True)
    assert rt.db.val("SELECT status FROM standing_orders WHERE id=?", (oid,)) == "active"
    aid = m.open_auction("main")
    lots = rt.db.q("SELECT l.*, p.reputation rep FROM lots l JOIN participants p ON p.id=l.farmer_id WHERE pool='contract'")
    assert sum(l["kg"] for l in lots) == 200
    assert sum(1 for l in lots if l["farmer_id"] in new) == 0 or sum(l["kg"] for l in lots if l["farmer_id"] in new) <= 40
    assert any(l["farmer_id"] in new for l in lots) or 200 * st.guardrails.newcomer_share < 50   # 20% of 200 = 40 < one 50 kg lot
    a = rt.db.one("SELECT * FROM allocations WHERE book='contract-B'")
    assert a["buyer_id"] == b and a["confirmed"] == 1 and a["kg"] == 200
    assert "contract-B" not in m.open_supply(aid)                      # nobody bids for standing-order coffee
    # the operator may fill the order with less than it asks for (the plan review slider); the rest goes to the open pool
    rt.db.x("UPDATE auctions SET status='planned' WHERE id=?", (aid,))
    v = m.edit_plan(aid, {"contract-B": 100}, {}, "op")
    assert v["orders"]["B"]["n"] == 1
    assert 0 < v["books"]["contract-B"]["kg"] <= 100 * 1.05
    assert rt.db.val("SELECT SUM(kg) FROM allocations WHERE book='contract-B'") == v["books"]["contract-B"]["kg"]
    v = m.edit_plan(aid, {"contract-B": 0}, {}, "op")
    assert "contract-B" not in v["books"] and rt.db.val("SELECT COUNT(*) FROM allocations WHERE book='contract-B'") == 0
    v = m.edit_plan(aid, {"contract-B": 9999}, {}, "op")             # never more than the orders ask for
    assert v["books"]["contract-B"]["kg"] <= 200 * 1.05


def test_last_call_sells_what_sealed_bids_left_at_a_fixed_price():
    st = Settings.for_profile("coffee-tl"); st.guardrails.min_buyers = 1
    rt, clock, gw = small_market(st, ref=3.0)
    m = rt.market
    b1 = m.add_participant("buyer", "One", "+67061000001"); p1 = m.issue_pin(b1)
    b2 = m.add_participant("buyer", "Two", "+67061000002"); p2 = m.issue_pin(b2)
    clock.advance(90); rt.step()
    for i in range(6):
        ph = f"+6707300{i:04d}"
        m.add_participant("farmer", f"F{i}", ph, "Hatugau")
        say(rt, gw, ph, "100 kg grade B dry"); say(rt, gw, ph, "yes")
    aid = m.open_auction("express")
    book = next(iter(m.open_supply(aid)))
    g = "" if len(m.open_supply(aid)) == 1 else " " + book[-1]
    say(rt, gw, "+67061000001", f"3.10{g} 300kg #{p1}", "buy")
    clock.advance(2); rt.step()                                   # the outbox sends at most 20 texts a minute
    say(rt, gw, "+67061000002", f"3.00{g} 25kg #{p2}", "buy")    # a small sealed bid: buyer Two may take the last call
    clock.advance(2); rt.step()
    assert any("Got your sealed bid" in t for t in gw.inbox_of["+67061000001"])
    au = rt.db.one("SELECT * FROM auctions WHERE id=?", (aid,))
    from dure.clock import parse as p_
    advance_to(rt, clock, p_(au["round1_close"]) + timedelta(minutes=5))
    au = rt.db.one("SELECT * FROM auctions WHERE id=?", (aid,))
    assert au["status"] == "round2"
    lc = json.loads(au["plan"])["last_call"][book]
    assert lc["kg"] == 275 and lc.get("own_bid")                         # no new price: each bidder tops up at its own bid
    assert "your own bid" in gw.inbox_of["+67061000002"][-1] and "$3.00" in gw.inbox_of["+67061000002"][-1]
    assert "Noted" in say(rt, gw, "+67061000002", f"take 200{g} #{p2}", "buy")
    advance_to(rt, clock, p_(au["round2_close"]) + timedelta(minutes=5))
    al = rt.db.q("SELECT * FROM allocations WHERE auction_id=? AND dropped=0", (aid,))
    assert any(a["buyer_id"] == b1 and a["kg"] == 300 and a["price"] == 3.10 for a in al)
    assert sum(a["kg"] for a in al if a["buyer_id"] == b2 and a["price"] == 3.00) == 225     # 25 sealed + 200 more, at its own bid
    # a buyer who never bid hears nothing of the last call and cannot take it
    b3 = m.add_participant("buyer", "Three", "+67061000003"); p3 = m.issue_pin(b3)
    assert not any("your own bid" in t for t in gw.inbox_of.get("+67061000003", []))


def test_farmers_are_always_asked_for_a_photo_and_it_is_kept_without_the_grader():
    st = Settings.for_profile("coffee-tl")
    rt, clock, gw = small_market(st, ref=3.0)
    m = rt.market
    m.grader = None                                           # no photo model installed
    m.add_participant("farmer", "Ana", "+67073000001", "Hatugau")
    clock.advance(90); rt.step()
    say(rt, gw, "+67073000001", "100 kg dry")
    assert "photo" in say(rt, gw, "+67073000001", "yes").lower()
    advance_to(rt, clock, clock.now() + timedelta(hours=2, minutes=30))
    assert any("send a photo" in t for t in gw.inbox_of["+67073000001"][-3:])
    n = len(gw.inbox_of["+67073000001"])
    advance_to(rt, clock, clock.now() + timedelta(hours=3))
    assert not any("send a photo" in t for t in gw.inbox_of["+67073000001"][n:])     # asked once, not again and again
    m.handle_photo(st.sell_channel, "+67073000001", b"not an image at all"); m.pump_outbox()
    assert "couldn't read" in gw.inbox_of["+67073000001"][-1]
    m.handle_photo(st.sell_channel, "+67073000001", b"\xff\xd8\xff" + b"0" * 64); m.pump_outbox()
    assert "saved with your coffee" in gw.inbox_of["+67073000001"][-1]


def test_adb_never_opens_a_console_window_on_windows():
    import subprocess
    from dure import pair
    from dure.sms import gateway
    assert pair.NO_WINDOW is gateway.NO_WINDOW
    import os
    if os.name == "nt":
        assert pair.NO_WINDOW["creationflags"] & subprocess.CREATE_NO_WINDOW


# ---------------------------------------------------------------- v3.2: carried lots, unsold reasons, price questions
def _lot(rt, code, wid, fid, price, grade="B", status="settled", auction=None, created="2026-11-02 08:00"):
    rt.db.x("INSERT INTO lots(code,week_id,farmer_id,kg,bags,dryness,prelim_grade,status,offered_price,auction_id,"
            "created_at,updated_at,pool) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,'grade')",
            (code, wid, fid, 100, 2, "dry", grade, status, price, auction, created, created))


def test_price_question_is_checked_against_the_farmers_record():
    rt, clock, gw = small_market()
    m = rt.market
    fid = m.add_participant("farmer", "Ana Belo", "+2609710031", "Chikanta School")
    wid = m.week()["id"]
    _lot(rt, "S-9001", wid, fid, 2.97)
    _lot(rt, "S-9002", wid, fid, 3.08)
    reply, fell = m.talk.price_check(m.participant(fid), "why only this price? last week was more")
    assert not fell and "up from $2.97" in reply and "$3.08" in reply
    _lot(rt, "S-9003", wid, fid, 2.80)
    reply, fell = m.talk.price_check(m.participant(fid), "the price went down")
    assert fell and "down from $3.08" in reply
    _lot(rt, "S-9004", wid, fid, 2.20, grade="C")
    reply, fell = m.talk.price_check(m.participant(fid), "only 2.20 for a whole sack??")
    assert not fell and "grade B" in reply and "per kg" in reply


def test_unsold_coffee_is_not_carried_into_the_next_pool():
    rt, clock, gw = small_market()
    m = rt.market
    fid = m.add_participant("farmer", "Ana Belo", "+2609710032", "Chikanta School")
    old = rt.db.x("INSERT INTO weeks(label,anchor,phase) VALUES('W45','2026-11-02 00:00','closed')")
    au = rt.db.x("INSERT INTO auctions(week_id,kind,status) VALUES(?,'main','done')", (old,))
    _lot(rt, "S-9010", old, fid, None, status="unsold", auction=au)
    _lot(rt, "S-9011", old, fid, None, status="offered")          # offered early, never auctioned: joins the pool
    m.open_intake(m.week())
    assert rt.db.one("SELECT * FROM lots WHERE code='S-9010'")["status"] == "unsold"
    assert rt.db.one("SELECT week_id FROM lots WHERE code='S-9010'")["week_id"] == old
    assert rt.db.one("SELECT week_id FROM lots WHERE code='S-9011'")["week_id"] == m.week()["id"]
    m.pump_outbox()
    assert "new Dure pool is open" in gw.inbox_of["+2609710032"][-1]


# ---------------------------------------------------------------- HELP menu, hand-off and polite refusals
def test_help_menu_numbers_and_handoff():
    rt, clock, gw = small_market()
    rt.market.add_participant("farmer", "Ana Soares", "+67077000001", "Letefoho")
    menu = say(rt, gw, "+67077000001", "help")
    assert "1 Sell coffee" in menu and "8 Talk to the Dure officer" in menu
    assert "/kg" in say(rt, gw, "+67077000001", "2")                 # 2 = today's price
    clock.advance(10)
    say(rt, gw, "+67077000001", "menu")
    assert "Dure officer" in say(rt, gw, "+67077000001", "8")         # 8 = a person
    assert rt.db.val("SELECT COUNT(*) FROM approvals WHERE action='farmer_followup'") == 1
    assert "HELP" in say(rt, gw, "+67077000001", "tell me a joke about football")


def test_ai_phrased_answers_keep_dures_numbers():
    from dure.ai.phrase import phrase

    class Model:
        available, model_path = True, "dure-reader-v5.gguf"

        def __init__(self, out):
            self.out = out

        def complete(self, prompt, max_tokens=0):
            return self.out
    facts = "Grade B looks like about $2.57-$3.05/kg this week."
    ok = phrase(Model("Your grade B coffee should fetch about $2.57-$3.05 per kg this week."), "price?", facts)
    assert ok[1] == "Small AI"
    assert phrase(Model("About $3.10/kg, sell now!"), "price?", facts) [0] == facts       # a new number: Dure's own text
    assert phrase(Model("Grade B is about $2.57—$3.05 \U0001F600"), "price?", facts)[0] == facts
    other = Model("About $2.57-$3.05/kg"); other.model_path = "some-other-model.gguf"
    assert phrase(other, "price?", facts) == (facts, "Dure")                          # only Dure's fine-tune (v5 and later) writes answers


@pytest.mark.parametrize("unit,sellers", [("auto", 8), ("sack", 4)])
def test_a_small_sale_reaches_more_farmers_with_the_day_sized_turn(unit, sellers):
    """200 kg sold among ten farmers: turns of 25 kg reach eight of them, whole sacks only four."""
    st = Settings(); st.guardrails.min_buyers = 1; st.guardrails.min_auction_kg = 500; st.guardrails.turn_unit = unit
    rt, clock, gw = small_market(st)
    m = rt.market
    bid = m.add_participant("buyer", "Processor A", "+260961000001")
    pin = m.issue_pin(bid)
    m.add_participant("driver", "Driver", "+260951000001", capacity_kg=20000)
    phones = [f"+26097300{i:04d}" for i in range(10)]
    for i, ph in enumerate(phones):
        m.add_participant("farmer", f"F{i}", ph, "Mbabala Market", reputation=65)
    clock.advance(90); rt.step()
    say(rt, gw, "+260961000001", "DEMAND 200 3.00", "buy")
    for ph in phones:
        say(rt, gw, ph, "100 kg dry"); say(rt, gw, ph, "OK")
    advance_to(rt, clock, datetime(2026, 11, 12, 8, 30))
    au = rt.db.one("SELECT * FROM auctions")
    book = next(iter(m.open_supply(au["id"])))
    say(rt, gw, "+260961000001", f"BID {'BLEND' if book == 'blended' else book[-1]} 3.00 200 #{pin}", "buy")
    advance_to(rt, clock, datetime(2026, 11, 12, 14, 15))
    say(rt, gw, "+260961000001", f"CONFIRM #{pin}", "buy")
    advance_to(rt, clock, datetime(2026, 11, 12, 15, 30))
    sold = rt.db.q("SELECT DISTINCT farmer_id FROM lots WHERE status IN ('priced','yes')")
    assert len(sold) == sellers
    if unit == "sack":                      # an unsold farmer moves the coffee to the next pool, once
        l = rt.db.one("SELECT l.*, p.phone FROM lots l JOIN participants p ON p.id=l.farmer_id WHERE l.status='unsold' LIMIT 1")
        assert "NEXT" in gw.inbox_of[l["phone"]][-1]
        assert "next pool" in say(rt, gw, l["phone"], "next")
        new = rt.db.one("SELECT * FROM lots WHERE carried_from=?", (l["code"],))
        assert new and new["status"] == "offered" and new["kg"] == l["kg"]
        assert rt.db.val("SELECT status FROM lots WHERE id=?", (l["id"],)) == "carried"
        from dure.web import views                      # the dashboard's Offers list can tell it from new coffee
        pool = views.pool_detail(m, m.week())
        assert [x["code"] for x in pool["lots"] if x["carried_from"] == l["code"]] == [new["code"]]
        assert "Carried over" in (Path(__file__).parent.parent / "dure/web/static/app.js").read_text(encoding="utf-8")


def test_taking_back_an_automatic_yes_costs_a_little_record_and_says_so():
    st = Settings(); st.guardrails.min_buyers = 1; st.guardrails.min_auction_kg = 300
    rt, clock, gw = small_market(st)
    m = rt.market
    bid = m.add_participant("buyer", "Processor A", "+260961000001")
    pin = m.issue_pin(bid)
    m.add_participant("driver", "Driver", "+260951000001", capacity_kg=20000)
    phones = [f"+26097400{i:04d}" for i in range(4)]
    for i, ph in enumerate(phones):
        m.add_participant("farmer", f"G{i}", ph, "Mbabala Market", reputation=65)
    clock.advance(90); rt.step()
    say(rt, gw, "+260961000001", "DEMAND 400 3.00", "buy")
    for ph in phones:
        say(rt, gw, ph, "100 kg dry, minimum 2.00"); say(rt, gw, ph, "OK")
    advance_to(rt, clock, datetime(2026, 11, 12, 8, 30))
    au = rt.db.one("SELECT * FROM auctions")
    book = next(iter(m.open_supply(au["id"])))
    say(rt, gw, "+260961000001", f"BID {'BLEND' if book == 'blended' else book[-1]} 3.00 400 #{pin}", "buy")
    advance_to(rt, clock, datetime(2026, 11, 12, 14, 15))
    say(rt, gw, "+260961000001", f"CONFIRM #{pin}", "buy")
    advance_to(rt, clock, datetime(2026, 11, 12, 15, 0))
    l = rt.db.one("SELECT l.*, p.phone, p.reputation rep FROM lots l JOIN participants p ON p.id=l.farmer_id WHERE l.status='yes' LIMIT 1")
    assert "lowers your record" in [t for t in gw.inbox_of[l["phone"]] if "sold at" in t][-1]
    reply = say(rt, gw, l["phone"], "NO")
    assert "record goes down" in reply
    assert rt.db.val("SELECT reputation FROM participants WHERE phone=?", (l["phone"],)) == l["rep"] - 3


def test_weekend_messages_are_held_until_monday():
    clock = SimClock(datetime(2026, 11, 14, 10, 0))      # a Saturday
    gw = SimGateway()
    rt = build(Settings(), ":memory:", clock, gw)
    rt.market.add_participant("farmer", "F", "+260971000001", "X")
    rt.step()
    r = say(rt, gw, "+260971000001", "6 bags dry")
    assert "closed on Saturdays and Sundays" in r and "Monday from 06:00" in r
    n = len(gw.inbox_of["+260971000001"])
    say(rt, gw, "+260971000001", "hello")
    assert len(gw.inbox_of["+260971000001"]) == n          # told once per weekend
    assert rt.db.val("SELECT COUNT(*) FROM messages WHERE status='held'") == 2
    advance_to(rt, clock, datetime(2026, 11, 16, 7, 0))    # Monday
    assert rt.db.val("SELECT COUNT(*) FROM messages WHERE status='held'") == 0
    assert len(gw.inbox_of["+260971000001"]) > n           # answered on Monday


def test_plan_skips_weekends():
    from dure.planning import lay_out
    from dure.clock import parse
    t = lay_out("week", "2026-11-14")                       # a Saturday start moves to Monday
    assert all(parse(v).weekday() < 5 for v in t.values())
    assert parse(t["intake_open"]).weekday() == 0
    t2 = lay_out("two_weeks", "2026-11-16")
    assert all(parse(v).weekday() < 5 for v in t2.values())


def test_cycle_briefs_are_written_kept_and_printable(tmp_path):
    from dure.sim import Simulator
    from dure.web import cycle_brief
    s = Simulator(seed=7, db_path=str(tmp_path / "b.db"))
    s.run_until(datetime(2026, 11, 24, 12, 0))
    idx = cycle_brief.index(s.m)
    assert idx and idx[0]["headline"]
    b = cycle_brief.stored(s.m, idx[0]["label"])
    assert b["summary"] and b["recommend"] and len(b["kpis"]) == 4
    assert cycle_brief.pdf(b)[:5] == b"%PDF-"


def test_llama_prefixed_model_name_is_recognised_as_dures_fine_tune():
    """The model carries the 'Llama' prefix the Llama 3.2 licence asks for; both name checks must still accept it."""
    from types import SimpleNamespace
    from dure.ai import phrase
    from dure.ai.understand import Understander
    sa = SimpleNamespace(available=True, model_path="Llama-Dure-reader-v51-3b-q4_k_m.gguf",
                         complete=lambda prompt, max_tokens=48: '{"act": "greeting"}')
    assert phrase.supported(sa)
    assert Understander(sa).read("good morning, hello")["act"] == "greeting"
