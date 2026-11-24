from dure.ai import coffee_rules as c


def test_clock_times_are_not_weights():
    for t in ("I can bring it at the church at 9", "pickup at 9:30 at church", "bring it by 9am"):
        assert c.parse(t)["kg"] is None
    assert c.parse("300 kg at the church at 9")["kg"] == 300
    assert c.parse("sell 40 kg at 2.5")["ask"] == 2.5
