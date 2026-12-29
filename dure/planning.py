"""Planning: the operator lays out future market cycles; Dure runs them when their time comes.

A cycle is one round of the market for one crop: farmers offer, Dure plans the lots, buyers bid, farmers decide,
a truck is booked, coffee is picked up and checked, everyone is paid. A preset (one week, two weeks, three days)
lays the steps out from a start date; any step can then be moved. Dure Mind checks the plan before it is fixed:
order and minimum lengths of the steps, clashes with other cycles, the harvest season, who is registered for the
crop, rain in the forecast. Once fixed, a cycle runs by itself at its time: no further approval is needed to start
it, and it can be changed or cancelled until its offers open. Money and price decisions inside a cycle still go
to the operator, as always.

Cycles are stored as rows of `weeks` (the market's existing unit) with their own step times, so every part of
the market that asks "what week is it and when does bidding open" follows the plan.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta

from .clock import iso, parse

# The steps of a cycle, in order, with the shortest time each must last (hours) before the next step.
STAGES = [
    ("intake_open", "Offers open", None),
    ("intake_close", "Offers close", 24),          # farmers need at least a day to offer
    ("bidding_open", "Bidding opens", 6),          # the operator gets at least 6 h to review Dure's plan
    ("round1_close", "Sealed bids close", 1),
    ("round2_close", "Last call ends, results", 1),
    ("vote_close", "Farmers decide by", 3),        # confirmations (1 h) plus time for farmers to answer
    ("tender_close", "Truck booked by", 1),
    ("pickup", "Pickup day", 2),
]
STAGE_NAMES = {k: n for k, n, _ in STAGES}

# day offset from the start date, local time
PRESETS = {
    "short": {"label": "3 days", "about": "A quick round at the peak of the harvest: offers for a day and a half.",
              "steps": {"intake_open": (0, "06:00"), "intake_close": (1, "18:00"), "bidding_open": (2, "08:00"),
                        "round1_close": (2, "11:00"), "round2_close": (2, "14:00"), "vote_close": (2, "20:00"),
                        "tender_close": (2, "22:00"), "pickup": (3, "00:00")}},
    "week": {"label": "1 week", "about": "Offers Monday to Wednesday, auction Thursday, pickup Friday. The usual rhythm.",
             "steps": {"intake_open": (0, "06:00"), "intake_close": (2, "18:00"), "bidding_open": (3, "08:00"),
                       "round1_close": (3, "11:00"), "round2_close": (3, "14:00"), "vote_close": (3, "20:00"),
                       "tender_close": (3, "22:00"), "pickup": (4, "00:00")}},
    "two_weeks": {"label": "2 weeks", "about": "Offers stay open for two working weeks so a thin season still fills a truck.",
                  "steps": {"intake_open": (0, "06:00"), "intake_close": (9, "18:00"), "bidding_open": (10, "08:00"),
                            "round1_close": (10, "11:00"), "round2_close": (10, "14:00"), "vote_close": (10, "20:00"),
                            "tender_close": (10, "22:00"), "pickup": (11, "00:00")}},
}

# Crops a market can trade. Dure runs coffee only for now; a new crop is added here (and as a profile in
# config.PROFILES) when it is ready.
CROPS = [
    {"id": "coffee", "name": "Coffee", "season": (5, 10), "note": "Arabica parchment, Ermera highlands"},
]
MAX_REPEAT = 12


def market_crop(m) -> str:
    return m.s.crop if any(c["id"] == m.s.crop for c in CROPS) else "coffee"


def crops(m) -> list[dict]:
    mine = market_crop(m)
    out = []
    for c in CROPS:
        out.append({**c, "season": list(c["season"]), "enabled": c["id"] == mine,
                    "farmers": _count(m, "farmer", c["id"], mine), "buyers": _count(m, "buyer", c["id"], mine)})
    out.sort(key=lambda c: not c["enabled"])
    return out


def _count(m, role: str, crop: str, mine: str) -> int:
    n = 0
    for r in m.db.q("SELECT crops FROM participants WHERE role=? AND active=1", (role,)):
        cs = _crops_of(r["crops"], mine)
        n += crop in cs
    return n


def _crops_of(raw, mine: str) -> list[str]:
    try:
        cs = json.loads(raw) if raw else None
    except (TypeError, ValueError):
        cs = None
    return cs if isinstance(cs, list) and cs else [mine]       # everyone registered so far grows the market's crop


def grows(m, p: dict, crop: str | None = None) -> bool:
    """Whether a farmer or buyer is in a cycle for this crop (used to pick who gets the cycle's texts)."""
    return (crop or market_crop(m)) in _crops_of(p.get("crops"), market_crop(m))


# ------------------------------------------------------------------ building and checking a plan
def lay_out(preset: str, start: str) -> dict:
    """Step times for a preset from a start date (YYYY-MM-DD)."""
    p = PRESETS.get(preset) or PRESETS["week"]
    d0 = next_workday(datetime.strptime(start[:10], "%Y-%m-%d"))
    out = {}
    for k, (day, hm) in p["steps"].items():
        h, mi = (int(x) for x in hm.split(":"))
        out[k] = iso(add_workdays(d0, day) + timedelta(hours=h, minutes=mi))
    return out


# Dure is closed on Saturdays and Sundays: no step of a cycle (offers, bids, votes, trucks, pickup) falls there.
def is_weekend(t: datetime) -> bool:
    return t.weekday() >= 5


def next_workday(d: datetime) -> datetime:
    while is_weekend(d):
        d += timedelta(days=1)
    return d


def add_workdays(d: datetime, n: int) -> datetime:
    """The date n working days after d (preset day offsets count Monday to Friday only)."""
    d = next_workday(d)
    for _ in range(n):
        d = next_workday(d + timedelta(days=1))
    return d


def label_for(times: dict) -> str:
    a, b = parse(times["intake_open"]), parse(times["pickup"])
    wa, wb = a.isocalendar()[1], b.isocalendar()[1]
    return f"W{wa:02d}" if wa == wb else f"W{wa:02d}-{wb:02d}"


# Fixed-date public holidays, by the market's time zone. Timor-Leste: Law 10/2005 as amended (government press
# releases on timor-leste.gov.tl). Holidays that move each year (Good Friday, Corpus Christi, Idul Fitri, Idul Adha)
# are not listed: the operator checks those when planning.
HOLIDAYS = {
    "Asia/Dili": {"01-01": "New Year's Day", "03-03": "Veterans Day", "05-01": "Labour Day",
                  "05-20": "Restoration of Independence Day", "08-30": "Popular Consultation Day", "11-01": "All Saints Day",
                  "11-02": "All Souls Day", "11-12": "National Youth Day", "11-28": "Proclamation of Independence Day",
                  "12-07": "Memorial Day", "12-08": "Immaculate Conception", "12-25": "Christmas Day",
                  "12-31": "National Heroes Day"},
}


def holiday(m, t: datetime) -> str | None:
    return HOLIDAYS.get(getattr(m.s, "timezone", ""), {}).get(t.strftime("%m-%d"))


def check(m, crop: str, times: dict, exclude_id: int | None = None) -> dict:
    """Dure Mind's check of a planned cycle. Errors stop it from being fixed; warnings are for the operator to weigh."""
    errors, warnings, notes = [], [], []
    try:
        t = {k: parse(times[k]) for k, _, _ in STAGES}
    except (KeyError, TypeError, ValueError):
        return {"ok": False, "errors": ["Every step needs a date and time."], "warnings": [], "notes": []}
    if crop not in {c["id"] for c in CROPS}:
        errors.append("Choose a crop.")
    elif crop != market_crop(m):
        errors.append(f"{crop.capitalize()} is not traded in this market yet; Dure runs {market_crop(m)} today.")
    prev = None
    for k, name, gap in STAGES:
        if prev and gap is not None:
            hours = (t[k] - t[prev]).total_seconds() / 3600
            if hours < gap:
                errors.append(f"{name} must come at least {gap} h after {STAGE_NAMES[prev].lower()}"
                              f" (now {max(0, hours):.0f} h).")
        prev = k
    for k, name, _ in STAGES:
        if is_weekend(t[k]):
            errors.append(f"{name} falls on a {t[k]:%A}. Dure is closed at weekends; move it to a weekday.")
        elif holiday(m, t[k]):
            warnings.append(f"{name} falls on {holiday(m, t[k])} ({t[k]:%a %d %b}), a public holiday: buyers, drivers "
                            f"and inspectors may not work. Move it to the next working day.")
    if t["intake_open"] < m.now - timedelta(minutes=1):
        errors.append("Offers would open in the past. Pick a later start, or start now.")
    # clashes: one cycle of a crop at a time, from offers opening to the day after pickup
    for w in m.db.q("SELECT * FROM weeks WHERE phase NOT IN ('cancelled','draft') AND times IS NOT NULL"):
        if exclude_id and w["id"] == exclude_id:
            continue
        if (w["crop"] or market_crop(m)) != crop:
            continue
        o = json.loads(w["times"])
        a, b = parse(o["intake_open"]), parse(o["pickup"]) + timedelta(days=2)
        if t["intake_open"] < b and a < t["pickup"] + timedelta(days=2):
            errors.append(f"It overlaps the {w['label']} cycle ({a:%d %b} to {parse(o['pickup']):%d %b}). "
                          f"Start after {b:%d %b}.")
    # the last automatic week (before planning was switched on) is also a clash while it runs
    run = m.db.one("SELECT * FROM weeks WHERE times IS NULL AND phase NOT IN ('closed','cancelled','postponed','idle') "
                   "ORDER BY id DESC LIMIT 1")
    if run and run["phase"] not in ("pre",) and not exclude_id:
        end = m.times(run)["pickup"] + timedelta(days=2)
        if t["intake_open"] < end:
            warnings.append(f"The {run['label']} cycle is still finishing (pickup {m.times(run)['pickup']:%a %d %b}). "
                            f"Offers for this cycle wait for the farmers in that one.")
    # people
    c = next((x for x in CROPS if x["id"] == crop), None)
    if c and c["id"] == market_crop(m):
        nf, nb = _count(m, "farmer", crop, crop), _count(m, "buyer", crop, crop)
        g = m.s.guardrails
        if nb < g.min_buyers:
            warnings.append(f"Only {nb} active buyer(s) for {crop}; an auction needs {g.min_buyers} to compete.")
        notes.append(f"{nf} farmers and {nb} buyers registered for {crop} will get the cycle's texts.")
        # season
        mo = t["intake_open"].month
        lo, hi = c["season"]
        if not (lo <= mo <= hi):
            warnings.append(f"{t['intake_open']:%B} is outside the main {crop} harvest ({datetime(2000, lo, 1):%B} to "
                            f"{datetime(2000, hi, 1):%B}): expect less coffee than at harvest. The estimate below says "
                            f"whether this length fills an auction.")
        # what the last cycles brought in
        past = m.db.q("SELECT w.id, w.label, COALESCE(SUM(l.kg),0) kg FROM weeks w LEFT JOIN lots l ON l.week_id=w.id "
                      "WHERE w.phase='closed' GROUP BY w.id ORDER BY w.id DESC LIMIT 4")
        past = [p for p in past if p["kg"] > 0]
        if past:
            avg = sum(p["kg"] for p in past) / len(past)
            days = (t["intake_close"] - t["intake_open"]).total_seconds() / 86400
            # a longer window reaches more farmers, but each farm sells its harvest once: supply grows with the square
            # root of the window, not in proportion to it
            exp = avg * (days / 2.5) ** 0.5
            notes.append(f"Recent cycles pooled about {avg:,.0f} kg in 2.5 days; {days:.0f} days likely bring about {exp:,.0f} kg.")
            if exp < g.min_auction_kg:
                warnings.append(f"That is under the {g.min_auction_kg:,.0f} kg an auction needs. Keep offers open longer.")
    # weather inside the forecast
    wx = m.db.flag("weather") or {}
    for d in wx.get("days") or []:
        if d.get("rain_prob", 0) >= 60 and d["date"] in (t["bidding_open"].strftime("%Y-%m-%d"), t["pickup"].strftime("%Y-%m-%d")):
            step = "pickup" if d["date"] == t["pickup"].strftime("%Y-%m-%d") else "the auction"
            warnings.append(f"Rain is likely ({d['rain_prob']}%) on {parse(d['date'] + ' 00:00'):%a %d %b}, the day of {step}.")
    if t["pickup"].weekday() == 6:
        warnings.append("Pickup falls on a Sunday; many drivers and farmers are at church.")
    return {"ok": not errors, "errors": errors, "warnings": warnings, "notes": notes}


def suggest(m) -> dict:
    """Dure Mind's suggestion for the next cycle: when to start and which preset, with the reasons."""
    crop = market_crop(m)
    now = m.now
    last = m.db.one("SELECT * FROM weeks WHERE phase NOT IN ('cancelled','draft','idle') ORDER BY anchor DESC, id DESC LIMIT 1")
    start = now
    why = []
    if last:
        end = m.times(last)["pickup"] + timedelta(days=2)
        if end > start:
            start = end
            why.append(f"the {last['label']} cycle finishes its pickup on {m.times(last)['pickup']:%a %d %b}")
    # start on a whole day: today if it is still early, else the next morning
    day = start.replace(hour=0, minute=0, second=0, microsecond=0)
    if start.hour >= 5:
        day += timedelta(days=1)
    c = next(x for x in CROPS if x["id"] == crop)
    lo, hi = c["season"]
    peak = lo <= day.month <= hi
    preset = "short"                      # the default round is 3 days; the check says if a thin season needs longer
    why.append(f"{day:%B} is {'inside' if peak else 'outside'} the {crop} harvest: a {PRESETS[preset]['label']} round is the "
               f"default" + ("" if peak else ", but a thin season may need 1 or 2 weeks to fill a truck (the check will say)"))
    if not last:
        why.insert(0, "this is the first cycle")
    # no step on a public holiday: move the start a working day at a time (at most two weeks)
    times = lay_out(preset, day.strftime("%Y-%m-%d"))
    skipped: list[str] = []
    for _ in range(10):
        hit = next((holiday(m, parse(v)) for v in times.values() if holiday(m, parse(v))), None)
        if not hit:
            break
        if hit not in skipped:
            skipped.append(hit)
        day = next_workday(day + timedelta(days=1))
        times = lay_out(preset, day.strftime("%Y-%m-%d"))
    if skipped:
        why.append(f"it starts {day:%a %d %b} so that no step falls on {' or '.join(skipped)}")
    return {"crop": crop, "preset": preset, "start": day.strftime("%Y-%m-%d"), "times": times, "why": why}


# ------------------------------------------------------------------ saving
def _row(w) -> dict:
    d = dict(w)
    d["times"] = json.loads(w["times"]) if w["times"] else None
    return d


def cycles(m, past: int = 6) -> list[dict]:
    rows = m.db.q("SELECT * FROM weeks WHERE phase NOT IN ('cancelled','idle') ORDER BY anchor DESC, id DESC LIMIT ?", (past + 40,))
    out = []
    for w in rows:
        d = _row(w)
        if not d["times"]:
            d["times"] = {k: iso(v) for k, v in m.times(w).items()}
            d["auto"] = True
        d["crop"] = d.get("crop") or market_crop(m)
        d["state"] = state_of(m, w)
        d["editable"] = d["state"] in ("planned",)
        out.append(d)
    return list(reversed(out))


def state_of(m, w) -> str:
    if w["phase"] == "planned":
        return "planned"
    if w["phase"] in ("closed", "postponed"):
        return "done"
    return "running"


def create(m, crop: str, preset: str, times: dict, repeat_weeks: int = 0, count: int = 1, note: str = "",
           by: str = "operator") -> list[int]:
    count = max(1, min(MAX_REPEAT, int(count or 1)))
    made = []
    for i in range(count):
        shift = timedelta(weeks=(repeat_weeks or 0) * i)
        t = {k: iso(parse(v) + shift) for k, v in times.items()}
        res = check(m, crop, t)
        if not res["ok"]:
            if not made:
                raise ValueError(res["errors"][0])
            break                                         # later repeats that clash are simply not added
        wid = m.db.x("INSERT INTO weeks(label,anchor,phase,times,crop,preset,series,notes) VALUES(?,?,?,?,?,?,?,?)",
                     (label_for(t), t["intake_open"], "planned", json.dumps(t), crop, preset,
                      json.dumps({"every_weeks": repeat_weeks, "n": i + 1, "of": count}) if count > 1 else None,
                      (note or "")[:200]))
        made.append(wid)
    m.db.set_flag("planning", "planned", m.nows())
    m.journal_note(f"Planned {len(made)} {crop} cycle(s) from {parse(times['intake_open']):%a %d %b}"
                   + (f", every {repeat_weeks} week(s)" if count > 1 else "") + f" ({by}).")
    return made


def update(m, wid: int, times: dict, preset: str | None = None, note: str | None = None) -> None:
    w = m.db.one("SELECT * FROM weeks WHERE id=?", (wid,))
    if not w or w["phase"] != "planned":
        raise ValueError("Only cycles that have not started can be changed.")
    res = check(m, w["crop"] or market_crop(m), times, exclude_id=wid)
    if not res["ok"]:
        raise ValueError(res["errors"][0])
    m.db.x("UPDATE weeks SET times=?, anchor=?, label=?, preset=COALESCE(?,preset), notes=COALESCE(?,notes) WHERE id=?",
           (json.dumps(times), times["intake_open"], label_for(times), preset, note, wid))
    m.journal_note(f"Changed the {label_for(times)} cycle: offers open {parse(times['intake_open']):%a %d %b %H:%M}.")


def cancel(m, wid: int) -> None:
    w = m.db.one("SELECT * FROM weeks WHERE id=?", (wid,))
    if not w or w["phase"] != "planned":
        raise ValueError("Only cycles that have not started can be cancelled.")
    m.db.x("UPDATE weeks SET phase='cancelled' WHERE id=?", (wid,))
    m.journal_note(f"Cancelled the {w['label']} cycle before it started.")
