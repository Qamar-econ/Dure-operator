"""The simulation behaves like real farmers where it matters for testing Dure."""
from dure.sim import Simulator


def test_farmers_type_like_people_but_money_replies_stay_exact():
    s = Simulator(seed=7, farmers=20, history_weeks=0)
    p = next(x for x in s.people if x.role == "farmer")
    p.traits["typing"] = "messy"
    for word in ("YES", "no", "NEXT", "120", "1"):
        assert s.typed(p, word) == word
    out = {s.typed(p, "good morning! I have 120 kg parchment coffee, please sell it") for _ in range(12)}
    assert len(out) > 3 and all("120" in o for o in out)        # varied wording, the amount never changes
    p.traits["typing"] = "careful"
    assert s.typed(p, "When will the truck come?") == "When will the truck come?"


def test_checked_grades_mostly_match_what_farmers_said():
    s = Simulator(seed=7, farmers=100, history_weeks=3, plan_first=True)
    rows = s.m.db.q("SELECT l.prelim_grade pg, i.grade g FROM inspections i JOIN lots l ON l.id=i.lot_id WHERE l.prelim_grade='B'")
    assert rows
    same = sum(r["g"] == "B" for r in rows) / len(rows)
    assert same > 0.75, same          # it was about half: B's foreign matter ran across the B limit


def test_coffee_refused_at_the_check_is_not_an_integrity_error():
    from dure.integrity import check
    s = Simulator(seed=31, farmers=100, history_weeks=4, plan_first=True)
    assert s.m.db.val("SELECT COUNT(*) FROM lots WHERE status='rejected'") > 0
    assert check(s.m) == []


def test_a_deal_says_why_buyers_got_money_back():
    from dure import ledger
    s = Simulator(seed=31, farmers=100, history_weeks=4, plan_first=True)
    why = [ledger.refund_reasons(s.m, a["id"]) for a in s.m.db.q("SELECT id FROM auctions WHERE status='done'")]
    flat = " ".join(" ".join(w) for w in why)
    assert "refused at the intake check" in flat and "not at the pickup point" in flat
