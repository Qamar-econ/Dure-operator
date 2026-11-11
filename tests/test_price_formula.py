import math
import pytest
from dure import price_formula as pf


def test_standard_formula_parses_and_renders():
    t = pf.parse(pf.STANDARD)
    assert "\\omega_g" in pf.latex(t)
    env = {"kalman": 3.0, "buyers": None, "w_buyers": 0.0, "beta": 0.08, "pressure": 0.0, "cap": 0.15}
    assert pf.evaluate(t, env) == pytest.approx(3.0)


@pytest.mark.parametrize("bad", ["__import__('os')", "kalman.real", "x + 1", "(lambda: 1)()", "[1]", "kalman; 1",
                                  "open(1)", "kalman if 1 and 2 else 3", "not kalman", "a" * 500, "f'{kalman}'"])
def test_anything_but_arithmetic_is_refused(bad):
    with pytest.raises(pf.FormulaError):
        pf.parse(bad)


def test_runaway_numbers_become_missing_not_crashes():
    assert math.isnan(pf.evaluate(pf.parse("9^9^9"), {}))
    assert math.isnan(pf.evaluate(pf.parse("kalman / 0"), {"kalman": 3}))
    assert pf.evaluate(pf.parse("ifnull(last, kalman)"), {"kalman": 3, "last": None}) == 3


def test_parameters_are_checked():
    pf.check_params({"alpha": 0.6})
    for bad in ({"kalman": 1}, {"Alpha": 1}, {"x": float("inf")}, {f"p{i}": 1 for i in range(9)}):
        with pytest.raises(pf.FormulaError):
            pf.check_params(bad)
    with pytest.raises(pf.FormulaError):
        pf.check_knobs({"q": 5})
