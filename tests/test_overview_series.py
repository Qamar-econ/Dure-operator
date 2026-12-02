"""The Overview chart of coffee offered: the total and grades A, B and C, each as its own running sum."""
from tests.test_security import login, make


def test_glance_series_carry_the_total_and_each_grade(tmp_path):
    rt, c, sim = make(tmp_path, sim=True)
    login(c)
    g = c.get("/api/glance").json()["series"]
    assert set(g["carried_by"]) == {"A", "B", "C"}
    assert sum(g["carried_by"].values()) <= g["carried"]
    for pt in g["this"] + g["last"]:
        assert {"t", "kg", "A", "B", "C"} <= set(pt)
        assert pt["A"] + pt["B"] + pt["C"] <= pt["kg"] + 3          # rounding only: the grades never add up to more than the total
    for key in ("kg", "A", "B", "C"):
        run = [pt[key] for pt in g["this"]]
        assert run == sorted(run)                                   # a running sum never goes down
