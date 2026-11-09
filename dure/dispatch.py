"""Truck dispatch: build routes, tender them to registered drivers by SMS, pick the best offer,
and send the winning driver an anonymous pickup list (lot codes and pickup codes, no names
or phone numbers)."""
from __future__ import annotations

import json
from datetime import timedelta

from .clock import iso, parse


def money(v):
    from .market import CURRENCY
    return f"{CURRENCY[0]}{v:,.0f}" if v >= 100 else f"{CURRENCY[0]}{v:,.2f}"


def build_routes(m, lots: list[dict]) -> list[list[dict]]:
    """Group lots by pickup point, highest risk first, packed into truck-sized jobs."""
    caps = [d["capacity_kg"] or 0 for d in m.db.q("SELECT capacity_kg FROM participants WHERE role='driver' AND active=1")]
    cap = max(caps) if caps else 10000.0
    points: dict[str, dict] = {}
    for l in lots:
        f = m.participant(l["farmer_id"])
        pt = f.get("pickup_point") or "Unknown point"
        s = points.setdefault(pt, {"point": pt, "lots": [], "bags": 0, "kg": 0.0, "risk": 0.0})
        s["lots"].append(l["code"]); s["bags"] += l["bags"] or 0; s["kg"] += l["kg"]; s["risk"] = max(s["risk"], l["risk"])
    stops = sorted(points.values(), key=lambda s: (-s["risk"], s["point"]))
    jobs, cur, kg = [], [], 0.0
    for s in stops:
        if cur and kg + s["kg"] > cap:
            jobs.append(cur); cur, kg = [], 0.0
        cur.append(s); kg += s["kg"]
    if cur:
        jobs.append(cur)
    return jobs


def tender_for_lots(m, week_id: int, lots: list[dict], close, urgent: bool = False) -> list[str]:
    codes = []
    for stops in build_routes(m, lots):
        n = (m.db.val("SELECT MAX(id) FROM truck_jobs") or 0) + 1
        code = f"T-{100 + n:03d}"
        total = sum(s["kg"] for s in stops)
        cap = round(total * m.s.guardrails.truck_cap_per_kg, 0)
        m.db.x("INSERT INTO truck_jobs(code,week_id,stops,total_kg,cap,status,accept_deadline,urgent) "
               "VALUES(?,?,?,?,?,?,?,?)", (code, week_id, json.dumps(stops), total, cap, "tender", iso(close), int(urgent)))
        announce(m, code)
        codes.append(code)
    return codes


def pickup_day(m, j: dict):
    """Regular jobs: the week's pickup day. Urgent (express) jobs and late jobs: the next day."""
    w = m.db.one("SELECT * FROM weeks WHERE id=?", (j["week_id"],))
    t = m.times(w)["pickup"]
    if not j.get("urgent") and m.now.date() < t.date():
        return t
    return (m.now + timedelta(days=1)).replace(hour=0, minute=0)


def announce(m, code: str) -> None:
    j = m.db.one("SELECT * FROM truck_jobs WHERE code=?", (code,))
    stops = json.loads(j["stops"])
    areas = ", ".join(sorted({s["point"] for s in stops})[:3])
    pickup = pickup_day(m, j)
    for d in m.db.q("SELECT * FROM participants WHERE role='driver' AND active=1"):
        if (d["capacity_kg"] or 0) < j["total_kg"] or m.suspended(d):
            continue
        m.send_to(d["id"], f"Truck job {code}: {pickup:%a}, {len(stops)} stops ({areas}), about {j['total_kg']:,.0f} kg, "
                           f"deliver to intake point. Reply BID {code} <total price> by {parse(j['accept_deadline']):%a %H:%M}.")


def handle_driver(m, p: dict, it) -> None:
    f = it.fields
    ph = p["phone"]
    if it.intent == "help":
        m.send(ph, "Driver: BID T-118 <amount>; ACCEPT T-118; PICKED S-0412 <bags>; MISSING S-0412; DELIVERED T-118; PAID S-0412.")
        return
    if it.intent == "tbid":
        j = m.db.one("SELECT * FROM truck_jobs WHERE code=?", (f["job"],))
        if not j or j["status"] != "tender":
            m.send(ph, f"{f['job']} is not open for bids.")
            return
        m.db.x("INSERT INTO truck_bids(job_id,driver_id,price,created_at) VALUES(?,?,?,?)", (j["id"], p["id"], f["price"], m.nows()))
        m.send(ph, f"Bid for {j['code']} noted: {money(f['price'])}.")
        return
    if it.intent == "accept":
        j = m.db.one("SELECT * FROM truck_jobs WHERE driver_id=? AND status='awarded' ORDER BY id LIMIT 1", (p["id"],)) \
            if not f.get("job") else m.db.one("SELECT * FROM truck_jobs WHERE code=?", (f["job"],))
        if not j or j["driver_id"] != p["id"] or j["status"] != "awarded":
            m.send(ph, "No job is waiting for your acceptance.")
            return
        m.db.x("UPDATE truck_jobs SET status='accepted' WHERE id=?", (j["id"],))
        send_pickup_list(m, j["code"])
        return
    if it.intent == "picked":
        l = m.lot(f["lot"])
        if not l or l["status"] != "yes":
            m.send(ph, f"{f['lot']} is not on your list.")
            return
        m.db.x("UPDATE lots SET status='picked', updated_at=? WHERE id=?", (m.nows(), l["id"]))
        if f["bags"] != (l["bags"] or 0):
            m.alert(f"{l['code']}: driver picked {f['bags']} bags, farmer reported {l['bags']}. Check at intake.")
        m.send(ph, f"{l['code']} picked ({f['bags']} bags).")
        return
    if it.intent == "missing":
        l = m.lot(f["lot"])
        if l and l["status"] == "yes":
            m.db.x("UPDATE lots SET status='no', updated_at=? WHERE id=?", (m.nows(), l["id"]))
            m.rep(l["farmer_id"], "no_show", -10, l["code"])
            m.alert(f"{l['code']}: farmer not at pickup point. Counted as a no-show after a YES vote.")
            m.send(ph, f"{l['code']} marked missing.")
        return
    if it.intent == "delivered":
        j = m.db.one("SELECT * FROM truck_jobs WHERE code=?", (f["job"],))
        if j and j["driver_id"] == p["id"]:
            m.db.x("UPDATE truck_jobs SET status='delivered' WHERE id=?", (j["id"],))
            m.rep(p["id"], "delivered", 3, j["code"])
            m.send(ph, f"{j['code']} delivered. Thank you. Payment {money(j['price'])} follows.")
        return
    if it.intent == "paid":
        l = m.lot(f["lot"])
        s = m.db.one("SELECT * FROM settlements WHERE lot_id=?", (l["id"],)) if l else None
        if s and s["status"] == "pending":
            m.report_cash(s["id"])
            m.send(ph, f"Cash payment for {l['code']} noted; waiting for the farmer to confirm.")
        return
    m.send(ph, "Not understood. Reply HELP for driver commands.")


def send_pickup_list(m, code: str) -> None:
    j = m.db.one("SELECT * FROM truck_jobs WHERE code=?", (code,))
    stops = json.loads(j["stops"])
    day = pickup_day(m, j)
    lines = [f"{code} pickup list {day:%a} {m.s.schedule.pickup_window}:"]
    for i, s in enumerate(stops, 1):
        parts = []
        for c in s["lots"]:
            l = m.lot(c)
            if l["status"] == "yes":
                parts.append(f"{c} {l['bags']}bags code {l['pickup_code']}")
        if parts:
            lines.append(f"{i}) {s['point']}:")
            lines.extend(parts)
    lines.append("Check the code with each farmer. Report PICKED <lot> <bags>, then DELIVERED " + code)
    m.send_to(j["driver_id"], "\n".join(lines))
    for s in stops:
        for c in s["lots"]:
            l = m.lot(c)
            if l["status"] == "yes":
                m.send_to(l["farmer_id"], f"Truck booked for {c}: {day:%a} {m.s.schedule.pickup_window} at "
                                          f"{s['point']}. Give the driver code {l['pickup_code']}.")


def select_and_award(m, j: dict) -> None:
    rejected = set(json.loads(j["rejected_drivers"] or "[]"))
    bids = [b for b in m.db.q("SELECT b.*, p.reputation rep, p.capacity_kg cap FROM truck_bids b JOIN participants p "
                              "ON p.id=b.driver_id WHERE b.job_id=? ORDER BY b.id", (j["id"],))
            if b["driver_id"] not in rejected]
    if not bids:
        if j["tender_round"] == 1:
            new_cap = round(j["cap"] * 1.15)
            m.db.x("UPDATE truck_jobs SET tender_round=2, cap=?, accept_deadline=? WHERE id=?",
                   (new_cap, iso(m.now + timedelta(hours=1)), j["id"]))
            m.operator.log("rules", "retender_truck", {"job": j["code"], "cap": new_cap}, "No driver bids; tender again.", "auto")
            announce(m, j["code"])
        else:
            m.db.x("UPDATE truck_jobs SET status='failed' WHERE id=?", (j["id"],))
            m.alert(f"No driver for {j['code']} after two tenders. Arrange a truck by phone.", "critical")
        return
    # Price first, adjusted for driver reliability (rep 50 is neutral). Earliest bid breaks ties.
    def score(b):
        return b["price"] * (1 + (50 - (b["rep"] or 50)) / 200)
    best = min(bids, key=lambda b: (score(b), b["id"]))
    if best["price"] > j["cap"]:
        m.operator.request_approval("award_truck_over_cap",
                                    {"job": j["code"], "driver_id": best["driver_id"], "price": best["price"]},
                                    f"Best driver offer for {j['code']} is {money(best['price'])}, above the cap {money(j['cap'])}.")
        m.db.x("UPDATE truck_jobs SET status='held' WHERE id=?", (j["id"],))
        return
    award(m, j["code"], best["driver_id"], best["price"])


def award(m, code: str, driver_id: int, price: float) -> None:
    j = m.db.one("SELECT * FROM truck_jobs WHERE code=?", (code,))
    deadline = m.now + timedelta(minutes=m.s.schedule.accept_minutes)
    m.db.x("UPDATE truck_jobs SET status='awarded', driver_id=?, price=?, accept_deadline=? WHERE id=?",
           (driver_id, price, iso(deadline), j["id"]))
    m.send_to(driver_id, f"You won {code} at {money(price)}. Reply ACCEPT {code} within {m.s.schedule.accept_minutes} min.")
    for b in m.db.q("SELECT DISTINCT driver_id FROM truck_bids WHERE job_id=? AND driver_id<>?", (j["id"], driver_id)):
        m.send_to(b["driver_id"], f"{code} went to another driver. Thank you for bidding.")


def tick(m) -> None:
    now = m.now
    for j in m.db.q("SELECT * FROM truck_jobs WHERE status IN ('tender','awarded')"):
        if now < parse(j["accept_deadline"]):
            continue
        if j["status"] == "tender":
            select_and_award(m, j)
        else:  # awarded but not accepted in time
            rej = json.loads(j["rejected_drivers"] or "[]") + [j["driver_id"]]
            m.rep(j["driver_id"], "no_accept", -5, j["code"])
            m.db.x("UPDATE truck_jobs SET status='tender', driver_id=NULL, price=NULL, rejected_drivers=? WHERE id=?",
                   (json.dumps(rej), j["id"]))
            select_and_award(m, m.db.one("SELECT * FROM truck_jobs WHERE id=?", (j["id"],)))
