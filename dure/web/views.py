"""Read models for the dashboard: the week calendar, deals (the unit of work), people and the registry.

A *deal* is one auction and everything that follows from it: the products sold, bids, buyers'
confirmations, farmers' answers, trucks, the intake check and payments. Before the week's auction
opens, the week's pool is shown as the deal that is forming.
"""
from __future__ import annotations

import json
from datetime import timedelta

from ..clock import iso, parse

STAGES = ["Pooling", "Products", "Bidding", "Buyers confirm", "Farmers decide", "Trucks", "Pickup & check", "Payment",
          "Closed"]


def _lots_of(db, deal_id):
    return db.q("SELECT l.*, p.name farmer, p.pickup_point village, p.reputation rep FROM lots l "
                "JOIN participants p ON p.id=l.farmer_id WHERE l.auction_id=? ORDER BY l.id", (deal_id,))


def _jobs_for(db, codes: set) -> list[dict]:
    out = []
    for j in db.q("SELECT * FROM truck_jobs ORDER BY id"):
        stops = json.loads(j["stops"])
        if any(c in codes for s in stops for c in s["lots"]):
            j["stops"] = stops
            out.append(j)
    return out


def deal_stage(m, au: dict, lots: list[dict]) -> tuple[int, str]:
    st = au["status"]
    if st == "planned":
        return 1, "Plan review"
    if st in ("round1", "round2"):
        return 2, "Bidding"
    if st == "confirm":
        return 3, "Buyers confirm"
    if st == "vote":
        return 4, "Farmers decide"
    if st == "held":
        return 2, "On hold"
    codes = {l["code"] for l in lots}
    statuses = {l["status"] for l in lots}
    jobs = _jobs_for(m.db, codes)
    if any(j["status"] in ("tender", "awarded", "failed", "held") for j in jobs):
        return 5, "Trucks"
    if statuses & {"yes", "picked"}:
        return 6, "Pickup & check"
    if m.db.val(f"SELECT COUNT(*) FROM settlements WHERE status<>'paid' AND lot_id IN ({','.join('?' * len(lots)) or 'NULL'})",
                [l["id"] for l in lots]):
        return 7, "Payment"
    return 8, "Closed"


def deal_summary(m, au: dict) -> dict:
    db = m.db
    lots = _lots_of(db, au["id"])
    idx, name = deal_stage(m, au, lots)
    allocs = db.q("SELECT * FROM allocations WHERE auction_id=? AND dropped=0", (au["id"],))
    sold = [l for l in lots if l["status"] in ("yes", "picked", "inspected", "settled")]
    value = sum((l["final_kg"] or l["kg"]) * (l["offered_price"] or 0) for l in sold)
    issues = db.val("SELECT COUNT(*) FROM approvals WHERE status='pending' AND (params LIKE ? OR reason LIKE ?)",
                    (f'%"auction_id": {au["id"]}%', f'%{m.auction_label(au)}%')) or 0
    w = db.one("SELECT * FROM weeks WHERE id=?", (au["week_id"],))
    return {"id": au["id"], "label": m.auction_label(au), "week": w["label"], "week_id": w["id"], "kind": au["kind"],
            "stage": idx, "stage_name": name, "status": au["status"], "lots": len(lots), "farmers": len({l["farmer_id"] for l in lots}),
            "kg": sum(l["kg"] for l in lots), "sold_kg": sum(l["final_kg"] or l["kg"] for l in sold), "value": round(value, 2),
            "buyers": len({a["buyer_id"] for a in allocs}), "bidders": db.val(
                "SELECT COUNT(DISTINCT buyer_id) FROM bids WHERE auction_id=?", (au["id"],)),
            "avg_price": round(value / sum(l["final_kg"] or l["kg"] for l in sold), 2) if sold else None,
            "issues": issues, "opened": au["round1_close"]}


def forming_deal(m, w: dict) -> dict | None:
    """The week's pool before its auction opens."""
    if w["phase"] not in ("pre", "intake", "postponed"):
        return None
    lots = m.db.q("SELECT * FROM lots WHERE week_id=? AND status='offered'", (w["id"],))
    t = m.times(w)
    return {"id": f"pool-{w['id']}", "label": f"{w['label']} pool", "week": w["label"], "week_id": w["id"], "kind": "pool",
            "stage": 0, "stage_name": "Pooling", "status": w["phase"], "lots": len(lots),
            "farmers": len({l["farmer_id"] for l in lots}), "kg": sum(l["kg"] for l in lots), "sold_kg": 0, "value": 0,
            "buyers": m.db.val("SELECT COUNT(DISTINCT buyer_id) FROM demand WHERE week_id=? AND kg>0", (w["id"],)), "bidders": 0,
            "avg_price": None, "issues": 0, "opened": iso(t["round1_close"])}


def deals(m) -> list[dict]:
    db = m.db
    out = []
    for w in db.q("SELECT * FROM weeks ORDER BY id DESC LIMIT 26"):
        items = [deal_summary(m, au) for au in db.q("SELECT * FROM auctions WHERE week_id=? ORDER BY id", (w["id"],))]
        f = forming_deal(m, w)
        if f:
            items.insert(0, f)
        t = m.times(w)
        out.append({"week": w["label"], "week_id": w["id"], "phase": w["phase"], "from": iso(t["intake_open"]),
                    "deals": items})
    return out


def pool_detail(m, w: dict) -> dict:
    db = m.db
    lots = db.q("SELECT l.*, p.name farmer, p.pickup_point village, p.reputation rep FROM lots l JOIN participants p "
                "ON p.id=l.farmer_id WHERE l.week_id=? AND l.status='offered' ORDER BY l.id", (w["id"],))
    g = m.s.guardrails
    supply = {gr: sum(l["kg"] for l in lots if l["prelim_grade"] == gr) for gr in "ABC"}
    demand = m.demand_by_grade(w["id"])
    rows = db.q("SELECT d.*, p.name buyer FROM demand d JOIN participants p ON p.id=d.buyer_id WHERE d.week_id=? ORDER BY d.id",
                (w["id"],))
    preview = None
    if lots:
        # what the products would be if the auction opened now (no change is saved)
        with db.lock:
            db.conn.execute("SAVEPOINT preview")
            try:
                preview = m.assign_pools([l["id"] for l in lots], w["id"])
            finally:
                db.conn.execute("ROLLBACK TO preview")
                db.conn.execute("RELEASE preview")
    return {"lots": lots, "supply": supply, "demand": demand, "demand_rows": rows, "plan": preview,
            "kg": round(sum(l["kg"] for l in lots)), "farmers": len({l["farmer_id"] for l in lots}),
            "min_auction_kg": g.min_auction_kg, "times": {k: iso(v) for k, v in m.times(w).items()}}


def deal_detail(m, deal_id) -> dict | None:
    db = m.db
    if isinstance(deal_id, str) and deal_id.startswith("pool-"):
        w = db.one("SELECT * FROM weeks WHERE id=?", (int(deal_id[5:]),))
        if not w:
            return None
        return {"summary": forming_deal(m, w) or {"id": deal_id, "label": f"{w['label']} pool", "stage": 0,
                                                    "stage_name": "Pooling", "kind": "pool", "week": w["label"]},
                "stages": STAGES, **pool_detail(m, w)}
    au = db.one("SELECT * FROM auctions WHERE id=?", (int(deal_id),))
    if not au:
        return None
    lots = _lots_of(db, au["id"])
    codes = {l["code"] for l in lots}
    for l in lots:
        l["book"] = m.book_of(l)
        st = db.one("SELECT status, amount, price FROM settlements WHERE lot_id=?", (l["id"],))
        l["pay_status"], l["amount"] = (st["status"], st["amount"]) if st else (None, None)
    result = json.loads(au["result"] or "{}")
    plan = json.loads(au["plan"] or "{}")
    books = {}
    for book in sorted({l["book"] for l in lots}):
        bids = db.q("SELECT b.*, p.name buyer FROM bids b JOIN participants p ON p.id=b.buyer_id WHERE b.auction_id=? "
                    "AND b.book=? ORDER BY b.round, b.price DESC", (au["id"], book))
        books[book] = {"supply_kg": sum(l["kg"] for l in lots if l["book"] == book), "bids": bids,
                       "clearing": (result.get(book) or {}).get("price"),
                       "low": (result.get(book) or {}).get("low"), "high": (result.get(book) or {}).get("high"),
                       "sold_kg": (result.get(book) or {}).get("sold_kg"), "top_share": (result.get(book) or {}).get("top_share"),
                       "contract": book.startswith("contract-"),
                       "reserve": (result.get("_pricing", {}).get("books", {}).get(book, {}) or {}).get("reserve")
                       or (result.get(book) or {}).get("reserve"),
                       "plan": (plan.get("books") or {}).get(book),
                       "line": (result.get("_pricing", {}).get("books", {}).get(book, {}) or {}).get("line"),
                       "unit": (result.get("_pricing", {}).get("books", {}).get(book, {}) or {}).get("unit")}
    # once lots are priced, "sold" is what actually goes to buyers after farmers' minimums and answers (the auction's
    # own sold_kg is what buyers would take, before that): a mixed lot whose farmers' minimums were not met showed
    # "sold 71%, farmers paid $2.08" beside a card saying "No sale"
    if "_pricing" in result:
        gone = ("priced", "yes", "picked", "inspected", "settled", "rejected")
        for book, b in books.items():
            if b["contract"]:
                continue
            now = sum(l["kg"] for l in lots if l["book"] == book and l["status"] in gone)
            if now <= 0:                    # otherwise keep the buyers' take, the figure the product card shows too
                b["sold_kg"], b["clearing"] = 0, None
    allocs = db.q("SELECT a.*, p.name buyer FROM allocations a JOIN participants p ON p.id=a.buyer_id WHERE a.auction_id=? "
                  "ORDER BY a.book, a.price DESC", (au["id"],))
    jobs = _jobs_for(db, codes)
    for j in jobs:
        d = m.participant(j["driver_id"]) if j["driver_id"] else None
        j["driver"] = d["name"] if d else None
    insp = db.q("SELECT i.*, l.code FROM inspections i JOIN lots l ON l.id=i.lot_id WHERE l.auction_id=? ORDER BY i.id",
                (au["id"],))
    times = {"round1_close": au["round1_close"], "round2_close": au["round2_close"], "confirm_close": au["confirm_close"],
             "vote_close": (result.get("_pricing") or {}).get("vote_close")}
    # while buyers are still bidding: what Dure would sell if bidding closed now (nothing is saved), so the turn grid and
    # the rings fill in as bids arrive
    prov = None
    if au["status"] in ("round1", "round2"):
        prov = {}
        supply = m.book_supply(au["id"])
        for book, kg_ in supply.items():
            if book.startswith("contract-"):
                continue
            rows_ = []
            for bid_, k_, p_ in m.allocate(m.latest_bids(au["id"], book), kg_):
                rows_.append({"buyer_id": bid_, "buyer": (m.participant(bid_) or {}).get("name", "?"), "kg": k_, "price": p_})
            if rows_:
                prov[book] = rows_
    return {"summary": deal_summary(m, au), "stages": STAGES, "plan": plan, "books": books, "lots": lots,
            "allocations": allocs, "provisional": prov, "trucks": jobs, "inspections": insp, "times": times,
            "votes": dict({s: sum(1 for l in lots if l["status"] == s) for s in ("priced", "yes", "no", "unsold")},
                          sold=sum(1 for l in lots if l["status"] in ("picked", "inspected", "settled")))}


# ------------------------------------------------------------------ calendar
def _blocks(m, w) -> list[dict]:
    t = m.times(w)
    sc = m.s.schedule
    blocks = [
        {"label": "Farmers offer", "kind": "pool", "start": t["intake_open"], "end": t["intake_close"]},
        {"label": "Buyer demand survey", "kind": "survey", "start": t["intake_open"], "end": t["intake_close"]},
        {"label": "Plan review", "kind": "plan", "start": t["intake_close"], "end": t["bidding_open"]},
        {"label": "Sealed bids", "kind": "auction", "start": t["bidding_open"], "end": t["round1_close"]},
        {"label": "Last call", "kind": "auction", "start": t["round1_close"], "end": t["round2_close"]},
        {"label": "Buyers confirm", "kind": "confirm", "start": t["round2_close"],
         "end": t["round2_close"] + timedelta(minutes=sc.confirm_minutes)},
        {"label": "Farmers decide", "kind": "vote", "start": t["round2_close"] + timedelta(minutes=sc.confirm_minutes),
         "end": t["vote_close"]},
        {"label": "Truck tender", "kind": "truck", "start": t["vote_close"], "end": t["tender_close"]},
        {"label": "Pickup & intake check", "kind": "pickup", "start": t["pickup"] + timedelta(hours=8),
         "end": t["pickup"] + timedelta(hours=18)},
        {"label": "Payments", "kind": "pay", "start": _pay_day(t["pickup"]) + timedelta(hours=9),
         "end": _pay_day(t["pickup"]) + timedelta(hours=17)},
    ]
    for au in m.db.q("SELECT * FROM auctions WHERE week_id=? AND kind='express'", (w["id"],)):
        blocks.append({"label": f"Quick sale {m.auction_label(au)}", "kind": "express",
                       "start": parse(au["round1_close"]) - timedelta(hours=sc.express_round_hours / 2),
                       "end": parse(au["round2_close"])})
    return blocks


def _pay_day(pickup):
    """The working day after pickup (Dure does not pay at weekends)."""
    from ..planning import next_workday
    return next_workday(pickup.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1))


def calendar(m, rolling: bool = False, days: int = 14) -> dict:
    """The current Monday-to-Sunday strip with the steps of every cycle that falls in it, plus where 'now' is.
    With planning on, the strip is the calendar week of now (cycles can be longer or start any day).
    rolling: two Monday-to-Sunday weeks from this week's Monday, for the Overview, so the next steps are in view."""
    w = m.week()
    if rolling:
        from ..clock import week_anchor
        a = week_anchor(m.now)
        end = a + timedelta(days=days)
        blocks = []
        rows = m.db.q("SELECT * FROM weeks WHERE phase NOT IN ('cancelled','draft','idle') ORDER BY anchor")
        many = len({r["id"] for r in rows if any(b["end"] > a and b["start"] < end for b in _blocks(m, r))}) > 1
        for r in rows:
            for b in _blocks(m, r):
                if b["end"] > a and b["start"] < end:
                    blocks.append({**b, "label": (f"{r['label']}: " if many else "") + b["label"], "planned": r["phase"] == "planned"})
        out = [{"date": iso(a + timedelta(days=i)), "name": (a + timedelta(days=i)).strftime("%a %d %b")} for i in range(days)]
        return {"week": w["label"], "phase": w["phase"], "start": iso(a), "end": iso(end), "now": m.nows(), "rolling": True,
                "days": out, "blocks": [{**b, "start": iso(b["start"]), "end": iso(b["end"])} for b in blocks]}
    if m.planning():
        from ..clock import week_anchor
        a = week_anchor(m.now)
        end = a + timedelta(days=7)
        blocks = []
        rows = m.db.q("SELECT * FROM weeks WHERE phase NOT IN ('cancelled','draft','idle') ORDER BY anchor")
        many = len([r for r in rows if r.get("times")]) > 1
        for r in rows:
            for b in _blocks(m, r):
                if b["end"] > a and b["start"] < end:
                    blocks.append({**b, "label": (f"{r['label']}: " if many and r.get("times") else "") + b["label"],
                                   "planned": r["phase"] == "planned"})
        label = f"W{a.isocalendar()[1]:02d}"
    else:
        a = parse(w["anchor"])
        blocks = _blocks(m, w)
        label = w["label"]
    days = [{"date": iso(a + timedelta(days=i)), "name": (a + timedelta(days=i)).strftime("%a %d %b")} for i in range(7)]
    return {"week": label, "phase": w["phase"], "start": iso(a), "end": iso(a + timedelta(days=7)), "now": m.nows(),
            "days": days, "blocks": [{**b, "start": iso(b["start"]), "end": iso(b["end"])} for b in blocks]}


# ------------------------------------------------------------------ overview charts
def trends(m) -> dict:
    """Per week: kg offered/sold, average price paid to farmers, reference price, number of farmers."""
    db = m.db
    out = []
    for w in reversed(db.q("SELECT * FROM weeks ORDER BY id DESC LIMIT 12")):
        lots = db.q("SELECT * FROM lots WHERE week_id=? AND status<>'cancelled'", (w["id"],))
        st = db.q("SELECT * FROM settlements WHERE week_id=?", (w["id"],))
        kg_sold = sum(x["kg"] for x in st)
        ref = db.one("SELECT price FROM market_prices WHERE date<=? ORDER BY date DESC, id DESC LIMIT 1", (w["anchor"][:10],))
        out.append({"week": w["label"], "offered_kg": sum(l["kg"] for l in lots), "sold_kg": kg_sold,
                    "farmers": len({l["farmer_id"] for l in lots}),
                    "avg_price": round(sum(x["amount"] for x in st) / kg_sold, 2) if kg_sold else None,
                    "reference": ref["price"] if ref else None,
                    "paid": round(sum(x["amount"] for x in st if x["status"] == "paid"), 2)})
    return {"weeks": out}


# ------------------------------------------------------------------ people
ROLE_SQL = {"farmer": "farmer", "buyer": "buyer", "driver": "driver", "inspector": "inspector"}


def people(m, role: str) -> list[dict]:
    db = m.db
    rows = db.q("SELECT * FROM participants WHERE role=? ORDER BY name", (role,))
    last = {r["phone"]: r for r in db.q("SELECT phone, MAX(created_at) at FROM messages GROUP BY phone")}
    # reputation trend: the score at the end of each of the last six weeks, rebuilt backwards from the events
    ev = {}
    for e in db.q("SELECT participant_id pid, delta, created_at FROM reputation_events WHERE participant_id IN "
                  "(SELECT id FROM participants WHERE role=?) ORDER BY id", (role,)):
        ev.setdefault(e["pid"], []).append(e)
    edges = [m.now - timedelta(days=7 * k) for k in range(5, -1, -1)]
    out = []
    for p in rows:
        r = {"id": p["id"], "name": p["name"], "phone": p["phone"], "village": p["pickup_point"], "reputation": p["reputation"],
             "active": bool(p["active"]), "suspended_until": p["suspended_until"], "strikes": p["strikes"],
             "last_message": (last.get(p["phone"]) or {}).get("at"), "capacity_kg": p["capacity_kg"],
             "locked": bool(p["locked_until"]), "has_pin": bool(p["pin_hash"])}
        es, cur = ev.get(p["id"], []), p["reputation"]
        spark = []
        for edge in edges:
            after = sum(e["delta"] or 0 for e in es if parse(e["created_at"]) > edge)
            spark.append(round(max(0, min(100, cur - after)), 1))
        r["rep_spark"] = spark
        r["rep_change"] = round(spark[-1] - spark[-5], 1) if len(spark) >= 5 else 0
        r["rep_events"] = len([e for e in es if e["delta"]])
        if role == "farmer":
            s = db.one("SELECT COUNT(*) lots, COALESCE(SUM(kg),0) kg, SUM(status IN ('settled','inspected')) sold, "
                       "SUM(status='offered') open FROM lots WHERE farmer_id=?", (p["id"],))
            r.update(lots=s["lots"], offered_kg=s["kg"], sales=s["sold"] or 0, open=s["open"] or 0,
                     earned=db.val("SELECT COALESCE(SUM(amount),0) FROM settlements WHERE farmer_id=?", (p["id"],)),
                     unpaid=db.val("SELECT COALESCE(SUM(amount),0) FROM settlements WHERE farmer_id=? AND status<>'paid'", (p["id"],)),
                     last_offer=db.val("SELECT MAX(created_at) FROM lots WHERE farmer_id=?", (p["id"],)))
            g = db.one("SELECT COUNT(*) n, SUM(final_grade=stated_grade) ok FROM lots WHERE farmer_id=? AND final_grade IS NOT NULL "
                       "AND stated_grade IS NOT NULL", (p["id"],))
            r["grade_match"] = round(100 * (g["ok"] or 0) / g["n"]) if g["n"] else None
        elif role == "buyer":
            r.update(bids=db.val("SELECT COUNT(*) FROM bids WHERE buyer_id=?", (p["id"],)),
                     won_kg=db.val("SELECT COALESCE(SUM(kg),0) FROM allocations WHERE buyer_id=? AND dropped=0", (p["id"],)),
                     spend=db.val("SELECT COALESCE(SUM(kg*price),0) FROM allocations WHERE buyer_id=? AND dropped=0", (p["id"],)),
                     confirmed=db.val("SELECT COUNT(*) FROM allocations WHERE buyer_id=? AND confirmed=1", (p["id"],)),
                     lapsed=db.val("SELECT COUNT(*) FROM reputation_events WHERE participant_id=? AND kind='no_confirm'", (p["id"],)),
                     avg_price=db.val("SELECT SUM(kg*price)/NULLIF(SUM(kg),0) FROM allocations WHERE buyer_id=? AND dropped=0", (p["id"],)),
                     demand=db.q("SELECT grade, kg, price FROM demand WHERE buyer_id=? AND week_id=(SELECT MAX(id) FROM weeks)",
                                 (p["id"],)))
        elif role == "driver":
            r.update(jobs=db.val("SELECT COUNT(*) FROM truck_jobs WHERE driver_id=?", (p["id"],)),
                     delivered=db.val("SELECT COUNT(*) FROM truck_jobs WHERE driver_id=? AND status='delivered'", (p["id"],)),
                     earned=db.val("SELECT COALESCE(SUM(price),0) FROM truck_jobs WHERE driver_id=? AND status IN "
                                   "('accepted','picking','delivered')", (p["id"],)))
        out.append(r)
    return out


def person(m, pid: int) -> dict | None:
    db = m.db
    p = m.participant(pid)
    if not p:
        return None
    base = next((x for x in people(m, p["role"]) if x["id"] == pid), {})
    out = {"profile": {**base, "role": p["role"], "created_at": p["created_at"], "lang": p.get("lang")},
           "reputation_events": db.q("SELECT * FROM reputation_events WHERE participant_id=? ORDER BY id", (pid,))}
    if p["role"] == "farmer":
        out["lots"] = db.q("SELECT l.*, s.amount, s.status pay_status, (SELECT label FROM weeks w WHERE w.id=l.week_id) week "
                           "FROM lots l LEFT JOIN settlements s ON s.lot_id=l.id WHERE l.farmer_id=? ORDER BY l.id DESC", (pid,))
        out["profile"]["standing_sales"] = sum(1 for l in out["lots"] if l.get("pool") == "contract"
                                               and l["status"] in ("yes", "picked", "inspected", "settled"))
        out["profile"]["newcomer"] = m.newcomer(pid)
    elif p["role"] == "buyer":
        out["bids"] = db.q("SELECT b.*, a.week_id FROM bids b JOIN auctions a ON a.id=b.auction_id WHERE b.buyer_id=? "
                           "ORDER BY b.id DESC LIMIT 200", (pid,))
        out["awards"] = db.q("SELECT * FROM allocations WHERE buyer_id=? ORDER BY id DESC", (pid,))
        out["standing"] = db.q("SELECT * FROM standing_orders WHERE buyer_id=? AND status<>'ended' ORDER BY id", (pid,))
        out["demand"] = db.q("SELECT d.*, w.label week FROM demand d JOIN weeks w ON w.id=d.week_id WHERE d.buyer_id=? "
                             "ORDER BY d.id DESC LIMIT 50", (pid,))
    elif p["role"] == "driver":
        jobs = db.q("SELECT * FROM truck_jobs WHERE driver_id=? ORDER BY id DESC", (pid,))
        for j in jobs:
            j["stops"] = json.loads(j["stops"])
        out["jobs"] = jobs
        out["truck_bids"] = db.q("SELECT * FROM truck_bids WHERE driver_id=? ORDER BY id DESC LIMIT 50", (pid,))
    return out


def conversation(m, pid: int, limit: int = 300) -> list[dict]:
    p = m.participant(pid)
    if not p:
        return []
    rows = m.db.q("SELECT id, direction, channel, text, status, parsed, parser, media, created_at FROM messages WHERE phone=? "
                  "ORDER BY id DESC LIMIT ?", (p["phone"], limit))
    for r in rows:
        try:
            r["parsed"] = json.loads(r["parsed"]) if r["parsed"] else None
        except ValueError:
            r["parsed"] = None
    return list(reversed(rows))
