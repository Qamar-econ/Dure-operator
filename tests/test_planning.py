"""Planned cycles: the operator lays out future cycles; Dure runs them at their time."""
from datetime import datetime, timedelta

import pytest

from dure import planning
from dure.config import Settings
from dure.sim import Simulator


def _sim(**kw):
    return Simulator(seed=5, start=datetime(2026, 11, 12, 1, 0), db_path=":memory:",
                     settings=Settings.for_profile("coffee-tl"), farmers=30, history_weeks=2, plan_first=True, **kw)


def test_plan_check_catches_order_overlap_and_other_crops():
    s = _sim()
    m = s.m
    t = planning.lay_out("week", "2026-11-13")
    assert planning.check(m, "coffee", t)["ok"]
    bad = dict(t, bidding_open=t["intake_close"])                       # no time to review the plan
    assert not planning.check(m, "coffee", bad)["ok"]
    assert not planning.check(m, "cocoa", t)["ok"]                      # shown, not tradable yet
    past = planning.lay_out("week", "2026-11-01")
    assert not planning.check(m, "coffee", past)["ok"]
    planning.create(m, "coffee", "week", t)
    clash = planning.lay_out("short", "2026-11-15")
    res = planning.check(m, "coffee", clash)
    assert not res["ok"] and "overlaps" in res["errors"][0]


def test_repeat_creates_a_series_and_a_planned_cycle_can_be_changed_or_cancelled():
    s = _sim()
    m = s.m
    ids = planning.create(m, "coffee", "week", planning.lay_out("week", "2026-11-16"), repeat_weeks=2, count=3)
    assert len(ids) == 3
    rows = [m.db.one("SELECT * FROM weeks WHERE id=?", (i,)) for i in ids]
    assert all(r["phase"] == "planned" for r in rows)
    planning.update(m, ids[1], planning.lay_out("week", "2026-12-01"))
    planning.cancel(m, ids[2])
    assert m.db.one("SELECT phase FROM weeks WHERE id=?", (ids[2],))["phase"] == "cancelled"


def test_a_planned_cycle_runs_by_itself_from_offers_to_payment():
    s = _sim(rescue_trucks=True)
    m = s.m
    m.s.guardrails.min_auction_kg = 1200.0     # 30 farmers in a short week: keep the test off the 1,500 kg edge
    assert m.planning()
    planning.create(m, "coffee", "short", planning.lay_out("short", "2026-11-13"))
    s.run_until(datetime(2026, 11, 13, 12, 0))
    w = m.week()
    assert w["phase"] == "intake" and w["preset"] == "short"
    assert any("pool is open" in t for box in s.gw.inbox_of.values() for t in box)
    s.run_until(datetime(2026, 11, 20, 12, 0))         # Friday start: the steps skip the weekend
    w = m.db.one("SELECT * FROM weeks WHERE preset='short'")
    assert m.db.val("SELECT COUNT(*) FROM auctions WHERE week_id=? AND kind='main'", (w["id"],)) == 1
    assert m.db.val("SELECT COUNT(*) FROM settlements WHERE week_id=?", (w["id"],)) > 0
    # nothing runs between cycles: no new week is created on Monday
    s.run_until(datetime(2026, 11, 24, 12, 0))
    assert not m.db.val("SELECT COUNT(*) FROM weeks WHERE anchor>? AND times IS NULL", ("2026-11-14",))


def test_started_cycles_cannot_be_changed():
    s = _sim()
    m = s.m
    (wid,) = planning.create(m, "coffee", "short", planning.lay_out("short", "2026-11-13"))
    s.run_until(datetime(2026, 11, 13, 8, 0))
    with pytest.raises(ValueError):
        planning.cancel(m, wid)
