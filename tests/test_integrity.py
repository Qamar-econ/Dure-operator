"""Whole simulated weeks, checked end to end: SMS -> lot -> pool -> auction -> settlement -> ledger (dure/integrity.py)."""
import pytest

from dure.integrity import check, non_gsm
from dure.sim import Simulator


@pytest.mark.parametrize("seed", [7, 23])
def test_simulated_weeks_keep_every_record_consistent(seed):
    s = Simulator(seed=seed, farmers=60, history_weeks=2, plan_first=True, rescue_trucks=True)
    s.run_week()
    assert check(s.m) == []
    bad = [t for t in (r["text"] for r in s.rt.db.q("SELECT text FROM messages WHERE direction='out'")) if non_gsm(t)]
    assert not bad, f"{len(bad)} SMS use characters outside the SMS alphabet, e.g. {non_gsm(bad[0])}: {bad[0][:80]}"
