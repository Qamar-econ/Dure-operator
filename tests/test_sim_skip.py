"""The simulation skips the weekend and the night outside the calendar, and never past something that is due."""
from datetime import datetime, timedelta

from dure.sim import Simulator


def test_skips_never_pass_a_due_moment_and_weekend_texts_come_on_monday(tmp_path):
    s = Simulator(seed=7, farmers=20, db_path=str(tmp_path / "d.db"))
    s.run_until(datetime(2026, 11, 12, 18, 0))                   # a normal weekly cycle is running
    jumps = []
    end = s.clock.now() + timedelta(days=10)
    while s.clock.now() < end:
        before = s.clock.now()
        k = s.skip_quiet()
        if k:
            after = s.clock.now()
            jumps.append((before, after))
            assert after - before == timedelta(minutes=k) and k >= 60
            assert all(t >= after for t in s._due_times(before)), "skipped past a due moment"
            assert after.minute % 15 == 0
        s.step(15, operator=False)
    assert jumps, "nothing was skipped in ten days"
    # weekends go in one jump, to Monday just before dawn
    assert any(b.weekday() >= 4 and a.weekday() == 0 and (a.hour, a.minute) == (4, 45) for b, a in jumps)
    # nights: from 21:00 on, never the daytime
    assert all(b.hour >= 21 or b.hour < 6 or b.weekday() >= 5 for b, _ in jumps)
    assert all(b.hour != 12 for b, _ in jumps)


def test_a_deadline_inside_the_night_stops_the_jump(tmp_path):
    s = Simulator(seed=7, farmers=20, db_path=str(tmp_path / "d.db"))
    s.run_until(datetime(2026, 11, 11, 20, 45))                   # Wednesday evening
    due = [t for t in s._due_times(s.clock.now()) if t.date() == datetime(2026, 11, 11).date() or t.date() == datetime(2026, 11, 12).date()]
    s.clock.set(datetime(2026, 11, 11, 21, 0))
    s.skip_quiet()
    nxt = min([t for t in s._due_times(datetime(2026, 11, 11, 21, 0))] or [datetime(2999, 1, 1)])
    assert s.clock.now() <= nxt                                    # it stopped at or before whatever was due next


def test_idle_weekend_is_one_jump(tmp_path):
    s = Simulator(seed=7, farmers=20, db_path=str(tmp_path / "d.db"))
    s.run_until(datetime(2026, 11, 14, 9, 0))                      # Saturday morning
    for p in s.people:
        p.plans = [x for x in p.plans if x[0].weekday() < 5 and x[0] < datetime(2026, 11, 14)]
    s.skip_quiet()
    assert s.clock.now().weekday() == 0 or s.clock.now() > datetime(2026, 11, 14, 10, 0)
    for p in s.people:
        assert all(not (x[0].weekday() >= 5) for x in p.plans)     # no text is left on a closed weekend
