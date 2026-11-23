"""Truck dispatch: build routes, tender them to registered drivers by SMS, pick the best offer,
and send the winning driver an anonymous pickup list (lot codes and pickup codes, no names
or phone numbers)."""
from __future__ import annotations

import json
from datetime import timedelta

from .clock import iso, parse


PROFILE_SQL = """
CREATE TABLE IF NOT EXISTS driver_profiles (
  driver_id INTEGER PRIMARY KEY,
  truck TEXT,                          -- e.g. '3 t pickup', '8 t truck'
  capacity_kg REAL,
  routes TEXT,                         -- json list of pickup points (villages) the driver serves; empty = all
  rate_per_kg REAL,                    -- the driver's usual price per kg on these routes
  min_charge REAL,                     -- smallest job price the driver accepts
  days TEXT,                           -- json list of weekdays available, Monday=0; empty = any
  base TEXT, notes TEXT
);
"""


def ensure(db) -> None:
    with db.lock:
        db.conn.executescript(PROFILE_SQL)


def profiles(m) -> dict[int, dict]:
    out = {}
    for r in m.db.q("SELECT * FROM driver_profiles"):
        r["routes"] = json.loads(r["routes"] or "[]")
        r["days"] = json.loads(r["days"] or "[]")
        out[r["driver_id"]] = r
    return out


def candidates(m, j: dict, exclude: set = frozenset()) -> list[dict]:
    """Drivers who can take this job from their profile: capacity, every stop on their routes, free that day.
    Ordered by expected price adjusted for reliability (reputation 50 is neutral)."""
    stops = json.loads(j["stops"]) if isinstance(j["stops"], str) else j["stops"]
    points = {s["point"] for s in stops}
    day = pickup_day(m, j).weekday()
    out = []
    for did, pr in profiles(m).items():
        d = m.participant(did)
        if not d or not d["active"] or d["id"] in exclude or m.suspended(d) or not d["pin_hash"]:
            continue
        cap = pr["capacity_kg"] or d["capacity_kg"] or 0
        if cap < j["total_kg"] or (pr["routes"] and not points <= set(pr["routes"])) or (pr["days"] and day not in pr["days"]):
            continue
        price = round(max(pr["min_charge"] or 0, (pr["rate_per_kg"] or 0) * j["total_kg"]), 2)
        out.append({"driver_id": did, "name": d["name"], "truck": pr["truck"], "capacity_kg": cap, "price": price,
                    "score": price * (1 + (50 - (d["reputation"] or 50)) / 200)})
    return sorted(out, key=lambda c: (c["score"], c["driver_id"]))


def auto_book(m, j: dict) -> bool:
    """Book the best-fitting driver directly (no tender). Over the cap, or nobody fits: False."""
    if not m.s.trucks.auto_book:
        return False
    rejected = set(json.loads(j["rejected_drivers"] or "[]"))
    cands = candidates(m, j, rejected)
    if not cands:
        return False
    best = cands[0]
    if best["price"] > j["cap"]:
        m.operator.request_approval("award_truck_over_cap",
                                    {"job": j["code"], "driver_id": best["driver_id"], "price": best["price"]},
                                    f"Cheapest fitting driver for {j['code']} ({best['name']}, {best['truck']}) asks "
                                    f"{money(best['price'])}, above the cap {money(j['cap'])}.")
        m.db.x("UPDATE truck_jobs SET status='held' WHERE id=?", (j["id"],))
        return True
    m.operator.log("rules", "auto_book_truck", {"job": j["code"], "driver_id": best["driver_id"], "price": best["price"]},
                   f"{best['name']} fits the route and load ({best['truck']}, {best['capacity_kg']:,.0f} kg); "
                   f"{len(cands)} driver(s) fit.", "auto")
    award(m, j["code"], best["driver_id"], best["price"])
    return True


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
        if not auto_book(m, m.db.one("SELECT * FROM truck_jobs WHERE code=?", (code,))):
            announce(m, code)
        codes.append(code)
    return codes


def pickup_day(m, j: dict):
    """Regular jobs: the week's pickup day. Urgent (express) jobs and late jobs: the next working day."""
    from .planning import next_workday
    w = m.db.one("SELECT * FROM weeks WHERE id=?", (j["week_id"],))
    t = m.times(w)["pickup"]
    if not j.get("urgent") and m.now.date() < t.date():
        return t
    return next_workday((m.now + timedelta(days=1)).replace(hour=0, minute=0))


def job_words(m, j: dict) -> str:
    """A truck job as a driver thinks of it: 'Friday's pickup: 5 stops around Letefoho church, Hatugau school,
    about 2,300 kg'."""
    stops = json.loads(j["stops"]) if isinstance(j["stops"], str) else j["stops"]
    areas = ", ".join(sorted({s["point"] for s in stops})[:3]) + (" and more" if len({s["point"] for s in stops}) > 3 else "")
    return f"{pickup_day(m, j):%A}'s pickup: {len(stops)} stop{'s' if len(stops) != 1 else ''} ({areas}), about {j['total_kg']:,.0f} kg"


def announce(m, code: str) -> None:
    j = m.db.one("SELECT * FROM truck_jobs WHERE code=?", (code,))
    stops = json.loads(j["stops"])
    areas = ", ".join(sorted({s["point"] for s in stops})[:3])
    pickup = pickup_day(m, j)
    prof = profiles(m)
    points = {s["point"] for s in stops}
    for d in m.db.q("SELECT * FROM participants WHERE role='driver' AND active=1"):
        if (d["capacity_kg"] or 0) < j["total_kg"] or m.suspended(d):
            continue
        pr = prof.get(d["id"])
        if pr and pr["routes"] and not points <= set(pr["routes"]):
            continue                      # not on this driver's routes
        m.send_to(d["id"], f"New truck job - {job_words(m, j)}, delivered to the intake point. What is your price for the whole "
                           f"trip? Reply with the amount and your PIN, e.g. '80 #PIN', by {parse(j['accept_deadline']):%a %H:%M}.")
        m.set_convo(d["phone"], {"job": code})


def my_job(m, p: dict, statuses=("accepted", "picking")):
    return m.db.one(f"SELECT * FROM truck_jobs WHERE driver_id=? AND status IN ({','.join('?' * len(statuses))}) ORDER BY id DESC LIMIT 1",
                    (p["id"], *statuses))


def lot_on_job(m, j: dict, text: str):
    """The lot a driver means: by the farmer's pickup code, else by the farmer's name, among this job's stops."""
    import re
    codes = [c for s in json.loads(j["stops"]) for c in s["lots"]]
    lots = [m.lot(c) for c in codes]
    pc = re.findall(r"\b(\d{4})\b", text)
    for l in lots:
        if l and l.get("pickup_code") and l["pickup_code"] in pc:
            return l
    low = text.lower()
    k = re.search(r"\bfarmer\s*(?:no\.?\s*)?(\d{1,2})\b", low)      # 'farmer 3' as numbered on the pickup list
    if k:
        order = m.db.flag(f"pickup_list:{j['code']}") or []
        if 1 <= int(k.group(1)) <= len(order):
            return m.lot(order[int(k.group(1)) - 1])
    for l in lots:
        if not l:
            continue
        name = (m.participant(l["farmer_id"]) or {}).get("name", "").lower()
        if name and (name in low or name.split(" ")[0] in low.split()):
            return l
    return None


def handle_driver(m, p: dict, it) -> None:
    f = it.fields
    ph = p["phone"]
    text = f.get("_text", "")
    if it.intent == "help":
        m.send(ph, "Hello! I send you truck jobs. Reply with your price to bid (e.g. '80'), 'yes' to take a job you won, "
                   "'picked 3 bags code 4821' at each farm (the farmer shows you the code), and 'delivered' at the end.")
        return
    if it.intent == "tbid" and not f.get("job"):
        st = m.convo(ph)
        f["job"] = st.get("job") or (m.db.one("SELECT code FROM truck_jobs WHERE status='tender' ORDER BY id DESC LIMIT 1") or {}).get("code")
    if it.intent == "delivered" and not f.get("job"):
        j = my_job(m, p)
        f["job"] = j["code"] if j else None
    if it.intent in ("picked", "missing") and not f.get("lot"):
        j = my_job(m, p)
        l = lot_on_job(m, j, text) if j else None
        if not l:
            m.send(ph, "Which farmer? Please include the pickup code the farmer shows you, e.g. 'picked 3 bags code 4821'.")
            return
        f["lot"] = l["code"]
        if it.intent == "picked" and not f.get("bags"):
            f["bags"] = l["bags"] or 1
    if it.intent == "tbid":
        j = m.db.one("SELECT * FROM truck_jobs WHERE code=?", (f["job"],)) if f.get("job") else None
        if not j or j["status"] != "tender":
            m.send(ph, "That job is no longer open for prices. I'll text you the next one.")
            return
        m.db.x("INSERT INTO truck_bids(job_id,driver_id,price,created_at) VALUES(?,?,?,?)", (j["id"], p["id"], f["price"], m.nows()))
        m.send(ph, f"Thanks, your price of {money(f['price'])} for {job_words(m, j)} is in. I'll tell you by "
                   f"{parse(j['accept_deadline']):%a %H:%M} if you have the job.")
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
        who = (m.participant(l["farmer_id"]) or {}).get("name", "the farmer") if l else ""
        if not l or l["status"] != "yes":
            m.send(ph, "That coffee is not on your list for today. Check the pickup code with the farmer.")
            return
        m.db.x("UPDATE lots SET status='picked', updated_at=? WHERE id=?", (m.nows(), l["id"]))
        if f["bags"] != (l["bags"] or 0):
            m.alert(f"{who}: driver picked {f['bags']} bags, the farmer offered {l['bags']}. Check at intake ({l['code']}).")
        m.send(ph, f"Got it: {f['bags']} bag{'s' if f['bags'] != 1 else ''}" + (f", code {l['pickup_code']}." if l.get("pickup_code") else "."))
        return
    if it.intent == "missing":
        l = m.lot(f["lot"])
        if l and l["status"] == "yes":
            m.db.x("UPDATE lots SET status='no', updated_at=? WHERE id=?", (m.nows(), l["id"]))
            m.shrink_awards(l["auction_id"], m.book_of(l), l["kg"])   # the buyer's award follows the coffee there is
            m.rep(l["farmer_id"], "no_show", -10, l["code"])
            m.send_to(l["farmer_id"], m.tr(l["farmer_id"], "missed_pickup", lot=m.talk.describe(l)))
            who = (m.participant(l["farmer_id"]) or {}).get("name", "the farmer")
            m.alert(f"{who} was not at the pickup point ({l['code']}). Counted as a no-show after saying yes.")
            m.send(ph, "Noted, that farmer was not there. Go on to the next stop.")
        return
    if it.intent == "delivered":
        j = m.db.one("SELECT * FROM truck_jobs WHERE code=?", (f["job"],))
        if j and j["driver_id"] == p["id"]:
            m.db.x("UPDATE truck_jobs SET status='delivered' WHERE id=?", (j["id"],))
            m.rep(p["id"], "delivered", 3, j["code"])
            m.send(ph, f"Delivered - thank you! Your payment of {money(j['price'])} follows.")
        return
    if it.intent == "problem":
        j = my_job(m, p, ("awarded", "accepted", "picking"))
        m.alert(f"Driver {p['name']} reports a problem{' on ' + pickup_day(m, j).strftime('%A') + chr(39) + 's pickup' if j else ''}: "
                f"\u201c{text[:160]}\u201d. Call the driver.", "critical")
        m.send(ph, "Thanks for telling me. The Dure officer will call you. Stay safe.")
        return
    if it.intent == "decline":
        j = my_job(m, p, ("awarded",))
        if j:
            m.db.x("UPDATE truck_jobs SET accept_deadline=? WHERE id=?", (m.nows(), j["id"]))   # passes to the next driver at once
            m.send(ph, "OK, no problem. I'll offer it to another driver.")
        else:
            m.send(ph, "OK, noted.")
        return
    if it.intent == "paid":
        l = m.lot(f["lot"])
        s = m.db.one("SELECT * FROM settlements WHERE lot_id=?", (l["id"],)) if l else None
        if s and s["status"] == "pending":
            m.report_cash(s["id"])
            m.send(ph, f"Cash payment for {l['code']} noted; waiting for the farmer to confirm.")
        return
    ans = driver_answer(m, p, text)
    if ans:
        m.send(ph, ans)
        return
    m.send(ph, "Sorry, I didn't get that. Reply with your price to bid, 'yes' to take a job you won, "
               "'picked 3 bags code 4821' at each farm, or 'delivered'.")


def send_pickup_list(m, code: str) -> None:
    j = m.db.one("SELECT * FROM truck_jobs WHERE code=?", (code,))
    stops = json.loads(j["stops"])
    day = pickup_day(m, j)
    lines = [f"Your pickup list for {day:%A} {m.s.schedule.pickup_window}:"]
    n, order = 0, []
    for i, s in enumerate(stops, 1):
        parts = []
        for c in s["lots"]:
            l = m.lot(c)
            if l["status"] == "yes":
                n += 1
                order.append(c)
                parts.append(f"- farmer {n}: {l['bags']} bag{'s' if l['bags'] != 1 else ''}")   # no names: privacy
        if parts:
            lines.append(f"{i}) {s['point']}:")
            lines.extend(parts)
    lines.append("Each farmer shows you a 4-digit pickup code. Text 'picked <bags> code <code>' at each farm and 'delivered' at the end.")
    m.db.set_flag(f"pickup_list:{code}", order, m.nows())     # 'farmer 3' in the driver's replies means order[2]
    m.send_to(j["driver_id"], "\n".join(lines))
    for s in stops:
        for c in s["lots"]:
            l = m.lot(c)
            if l["status"] == "yes":
                m.send_to(l["farmer_id"], f"The truck for {m.talk.describe(l)} comes {day:%A} {m.s.schedule.pickup_window}, "
                                          f"to {s['point']}.\n\nYour pickup code: {l['pickup_code']}\nShow it to the driver.")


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
    # the "no driver" alert is answered once the job has a driver
    m.db.x("UPDATE alerts SET seen=1 WHERE seen=0 AND text LIKE ?", (f"No driver for {code} %",))
    deadline = m.now + timedelta(minutes=m.s.schedule.accept_minutes)
    m.db.x("UPDATE truck_jobs SET status='awarded', driver_id=?, price=?, accept_deadline=? WHERE id=?",
           (driver_id, price, iso(deadline), j["id"]))
    stops = json.loads(j["stops"])
    areas = ", ".join(sorted({s["point"] for s in stops})[:3])
    m.send_to(driver_id, f"Good news: the job is yours at {money(price)} - {job_words(m, j)}, {m.s.schedule.pickup_window}. "
                         f"Reply 'yes' and your PIN within {m.s.schedule.accept_minutes} min to take it.")
    d = m.participant(driver_id)
    if d:
        m.set_convo(d["phone"], {"job": code})
    for b in m.db.q("SELECT DISTINCT driver_id FROM truck_bids WHERE job_id=? AND driver_id<>?", (j["id"], driver_id)):
        m.send_to(b["driver_id"], f"Thanks for your price. {pickup_day(m, j):%A}'s job went to another driver this time.")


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
            j2 = m.db.one("SELECT * FROM truck_jobs WHERE id=?", (j["id"],))
            if not auto_book(m, j2):          # next driver on the list; when none fits, an open tender by SMS
                m.db.x("UPDATE truck_jobs SET accept_deadline=? WHERE id=?", (iso(now + timedelta(hours=1)), j["id"]))
                announce(m, j["code"])
            select_and_award(m, m.db.one("SELECT * FROM truck_jobs WHERE id=?", (j["id"],)))


def driver_answer(m, p: dict, text: str) -> str | None:
    """Plain answers for drivers, from their own jobs. Road and safety reports go to the operator."""
    import re
    low = (text or "").lower()
    first = p["name"].split()[0]
    j = my_job(m, p, ("awarded", "accepted", "picking")) or \
        m.db.one("SELECT * FROM truck_jobs WHERE status='tender' ORDER BY id DESC LIMIT 1")
    if re.fullmatch(r"\W*(thanks?|thank you|ok|okay|good)\W*", low):
        return "You're welcome. Drive safe."
    if re.search(r"\b(road|bridge|landslide|flood|blocked|police|checkpoint)\b", low) and "?" in low:
        return ("I don't have road reports. If a road on your route is blocked, text me what you see and I'll tell the "
                "operator straight away.")
    if re.fullmatch(r"\W*(hi|hello|hey|good (morning|afternoon|evening)|bom dia|bondia)\W*(\w+)?\W*", low) or \
            re.search(r"\b(what is the job|which job|my job|any job|what job)\b", low):
        if not j:
            return f"Hello {first}. There is no truck job for you right now; I'll text you when there is one."
        st = {"tender": f"open for prices until {parse(j['accept_deadline']):%a %H:%M}" if j["accept_deadline"] else "open for prices",
              "awarded": "yours if you reply 'yes'", "accepted": "yours", "picking": "in progress"}.get(j["status"], j["status"])
        return f"Hello {first}. {job_words(m, j)}: {st}."
    if re.search(r"\b(how much|pay|price|rate|money)\b", low):
        if j and j["driver_id"] == p["id"] and j["price"]:
            if j["status"] == "awarded":
                return f"Dure offers you the job at {money(j['price'])} for the whole trip. Reply 'yes' and your PIN to take it."
            return f"The job is yours at {money(j['price'])} for the whole trip, paid after delivery."
        return "You set the price: reply with what you want for the whole trip, e.g. '80'. Dure picks the best offer, also by reliability."
    if re.search(r"\b(where|deliver|drop|address|intake)\b", low):
        return "Bring the coffee to Dure's intake point, where every sack is weighed and checked. The operator meets you there."
    return None
