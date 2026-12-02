"""Operator console v3: the one-screen Overview, the Price page, the calendar (with export to Google Calendar),
time series for the charts, farmers' photos, and the evidence behind every Dure Mind hand-off.
Everything here reads the market; nothing is invented. The briefing on the Overview is put together from the same
numbers the page shows (no language model writes it)."""
from __future__ import annotations

import json
import re
from datetime import timedelta
from pathlib import Path

from fastapi import Depends, HTTPException
from fastapi.responses import FileResponse, Response
from typing import Literal

from pydantic import BaseModel, Field

from ..clock import iso, parse
from . import views
from ..market import money


class WindowIn(BaseModel):
    id: str = Field(pattern=r"^[A-Za-z0-9_-]{8,64}$")
    prev: str | None = Field(None, pattern=r"^[A-Za-z0-9_-]{8,64}$")
    take: bool = False


class External(BaseModel):
    url: str = Field(min_length=10, max_length=2000)


# only these pages may be opened in the computer's browser from Dure
EXTERNAL_OK = re.compile(r"^https://(calendar\.google\.com/calendar/(render|r/eventedit)\?|www\.google\.com/calendar/render\?)[\w%&=.+\-:/]*$")


STEP_KEYS = ("intake_open", "intake_close", "bidding_open", "round1_close", "round2_close", "vote_close", "tender_close", "pickup")
WHEN = re.compile(r"^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}$")


class PlanIn(BaseModel):
    crop: str = Field(pattern=r"^[a-z]{2,20}$")
    preset: Literal["week", "two_weeks", "short", "custom"] = "week"
    times: dict[str, str]
    repeat_weeks: int = Field(0, ge=0, le=8)
    count: int = Field(1, ge=1, le=12)
    note: str = Field("", max_length=200)


class FormulaIn(BaseModel):
    expr: str = Field(min_length=1, max_length=400)
    params: dict[str, float] = Field(default_factory=dict)
    knobs: dict[str, bool | float] = Field(default_factory=dict)
    note: str = Field("", max_length=200)


def clean_times(t: dict) -> dict:
    if set(t) != set(STEP_KEYS) or not all(isinstance(v, str) and WHEN.match(v) for v in t.values()):
        raise HTTPException(400, "every step needs a date and time")
    out = {k: t[k].replace("T", " ") for k in STEP_KEYS}
    try:
        for v in out.values():
            parse(v)
    except (ValueError, TypeError):
        raise HTTPException(400, "a date is not valid")
    return out


def register(app, ctx: dict) -> None:
    rt, session, audit = ctx["rt"], ctx["session"], ctx["audit"]
    db, m, op = rt.db, rt.market, rt.operator
    write_lock = ctx["write_lock"]

    # ---------------------------------------------------------------- one Dure window at a time
    from .instance import WINDOWS

    @app.post("/api/client/claim")
    def client_claim(body: WindowIn, s=Depends(session)):
        return {"owner": WINDOWS.claim(body.id, body.prev, body.take)}

    @app.post("/api/client/beat")
    def client_beat(body: WindowIn, s=Depends(session)):
        return {"owner": WINDOWS.beat(body.id)}

    @app.post("/api/client/release")
    def client_release(body: WindowIn, s=Depends(session)):
        WINDOWS.release(body.id)
        return {"ok": True}

    @app.get("/api/instance")
    def instance_state():
        """Whether a Dure page is open right now (no sign-in: a second launch of the program asks before it opens another)."""
        return {"active": WINDOWS.active()}

    # ---------------------------------------------------------------- where the cycle is, and what to show for it
    STEPS = [("offers", "Offers"), ("review", "Plan review"), ("auction", "Auction"), ("decide", "Farmers decide"),
             ("pickup", "Pickup"), ("pay", "Payments")]

    def stage_view(w: dict) -> dict:
        """The step the market is in, with the numbers that step is about (the Overview changes with it)."""
        from ..pricing import estimate
        live = db.one("SELECT * FROM auctions WHERE week_id=? AND status<>'done' ORDER BY (kind='main') DESC, id DESC LIMIT 1", (w["id"],))
        ph = w["phase"]
        if live and live["status"] == "planned":
            st = "review"
        elif live and live["status"] in ("round1", "round2"):
            st = "auction"
        elif live and live["status"] in ("confirm", "vote", "held"):
            st = "decide"
        elif ph in ("tender", "pickup"):
            st = "pickup"
        elif ph == "settle":
            st = "pay"
        elif ph in ("intake", "auction"):
            st = "offers" if ph == "intake" else "review"
        else:
            st = "idle"
        out = {"stage": st, "steps": [{"key": k, "name": n} for k, n in STEPS]}
        est = (estimate(m).get("grades") or {})
        base = {b: (est.get(b[-1]) or est.get("B") or {}).get("price") if b.startswith("grade-") else (est.get("B") or {}).get("price")
                for b in ("grade-A", "grade-B", "grade-C", "blended")}
        au = live or db.one("SELECT * FROM auctions WHERE week_id=? ORDER BY (kind='main') DESC, id DESC LIMIT 1", (w["id"],))
        if au:
            plan = json.loads(au["plan"] or "{}")
            res = json.loads(au["result"] or "{}")
            lots = db.q("SELECT * FROM lots WHERE auction_id=?", (au["id"],))
            books = {}
            for l in lots:
                books.setdefault(m.book_of(l), 0)
                books[m.book_of(l)] += l["kg"]
            rows = []
            wres = json.loads(db.val("SELECT reserve FROM weeks WHERE id=?", (au["week_id"],)) or "{}")
            for b, kg in sorted(books.items()):
                bids = db.q("SELECT buyer_id, price, created_at FROM bids WHERE auction_id=? AND book=? ORDER BY id", (au["id"], b))
                best, path = None, []
                for x in bids:
                    if best is None or x["price"] > best:
                        best = x["price"]
                        path.append({"t": x["created_at"], "v": best})
                r = res.get(b) if isinstance(res.get(b), dict) else {}
                # the sealed bids as they stand (only the operator sees them), and what Dure would allocate right now
                ladder, prov_kg, prov_val = [], 0.0, 0.0
                if b.startswith("contract-"):           # standing orders: already sold at their agreed price
                    for a_ in db.q("SELECT kg, price FROM allocations WHERE auction_id=? AND book=? AND dropped=0", (au["id"], b)):
                        prov_kg += a_["kg"]; prov_val += a_["kg"] * a_["price"]
                else:
                    lb = m.latest_bids(au["id"], b)
                    got = {}
                    for bid_, k_, p_ in m.allocate(lb, kg):
                        got[(bid_, p_)] = got.get((bid_, p_), 0) + k_
                    for x in lb:
                        g_ = got.pop((x["buyer_id"], x["price"]), 0)
                        ladder.append({"buyer": (m.participant(x["buyer_id"]) or {}).get("name", "?"), "buyer_id": x["buyer_id"],
                                       "price": x["price"], "kg": x["kg"], "got": g_, "last_call": x["round"] != 1})
                        prov_kg += g_; prov_val += g_ * x["price"]
                rows.append({"contract": b.startswith("contract-"), "ladder": ladder, "prov_kg": prov_kg,
                             "prov_price": round(prov_val / prov_kg, 2) if prov_kg else None,
                             "last_call": (plan.get("last_call") or {}).get(b),
                             "reserve": r.get("reserve") or m.book_reserve(au["id"], b, wres), "book": b, "name": m.book_words(b), "kg": kg, "open": ((plan.get("start") or {}).get(b) or {}).get("price"),
                             "fair": ((plan.get("start") or {}).get(b) or {}).get("fair"), "baseline": base.get(b),
                             "best": best, "bidders": len({x["buyer_id"] for x in bids}), "bids": len(bids), "path": path,
                             "price": r.get("price"), "sold_kg": r.get("sold_kg"), "held": r.get("held"), "rejected": r.get("rejected")})
            out["auction"] = {"id": au["id"], "label": m.sale_words(au), "kind": au["kind"], "status": au["status"],
                              "opens_at": au["opens_at"], "round1_close": au["round1_close"], "round2_close": au["round2_close"],
                              "confirm_close": au["confirm_close"], "books": rows,
                              "approval": db.val("SELECT id FROM approvals WHERE status='pending' AND action='approve_auction_plan'")}
            cnt = {}
            for l in lots:
                k = {"priced": "waiting", "yes": "yes", "picked": "yes", "inspected": "yes", "settled": "yes", "no": "no"}.get(l["status"])
                if k:
                    c = cnt.setdefault(k, {"n": 0, "kg": 0})
                    c["n"] += 1; c["kg"] += l["kg"]
            out["confirms"] = [{"buyer": (m.participant(a["buyer_id"]) or {}).get("name", "?"), "name": m.book_words(a["book"]),
                                "kg": a["kg"], "price": a["price"], "confirmed": bool(a["confirmed"])}
                               for a in db.q("SELECT * FROM allocations WHERE auction_id=? AND dropped=0 ORDER BY id", (au["id"],))]
            vc = (res.get("_pricing") or {}).get("vote_close")
            out["votes"] = {"counts": cnt, "vote_close": vc}
        if st in ("pickup", "pay", "decide"):
            jobs = []
            for j in db.q("SELECT * FROM truck_jobs WHERE week_id=? ORDER BY id", (w["id"],)):
                codes = [c for s_ in json.loads(j["stops"]) for c in s_["lots"]]
                ls = [m.lot(c) for c in codes]
                ls = [l for l in ls if l]
                due = [l for l in ls if l["status"] in ("yes", "picked", "inspected", "settled")]
                got = [l for l in due if l["status"] in ("picked", "inspected", "settled")]
                drv = m.participant(j["driver_id"]) if j["driver_id"] else None
                jobs.append({"code": j["code"], "status": j["status"], "driver": drv["name"] if drv else None,
                             "stops": len(json.loads(j["stops"])), "lots": len(due), "picked": len(got),
                             "kg": sum(l["kg"] for l in due), "kg_picked": sum(l["kg"] for l in got), "price": j["price"]})
            out["jobs"] = jobs
            pipe = {k: db.val(f"SELECT COALESCE(SUM(kg),0) FROM lots WHERE week_id=? AND status IN ({v})", (w["id"],))
                    for k, v in (("sold", "'yes','picked','inspected','settled'"), ("picked", "'picked','inspected','settled'"),
                                 ("checked", "'inspected','settled'"), ("paid", "'settled'"))}
            out["pipeline"] = pipe
        pays = {r["status"]: r for r in db.q("SELECT status, COUNT(*) n, COALESCE(SUM(amount),0) amt FROM settlements "
                                              "WHERE week_id=? GROUP BY status", (w["id"],))}
        out["payments"] = {k: {"n": v["n"], "amount": round(v["amt"], 2)} for k, v in pays.items()}
        if st == "idle":
            nxt = db.one("SELECT * FROM weeks WHERE phase='planned' ORDER BY anchor LIMIT 1")
            out["next"] = {"label": nxt["label"], "crop": nxt["crop"], "times": json.loads(nxt["times"])} if nxt and nxt["times"] else None
            last = db.one("SELECT w.label, COALESCE(SUM(s.kg),0) kg, COALESCE(SUM(s.amount),0) amt, COUNT(DISTINCT s.farmer_id) farmers "
                          "FROM weeks w LEFT JOIN settlements s ON s.week_id=w.id WHERE w.phase='closed' AND w.id IN "
                          "(SELECT week_id FROM settlements) GROUP BY w.id ORDER BY w.id DESC LIMIT 1")
            out["last"] = last
            out["needs_plan"] = m.planning() and not out["next"]
            if ctx.get("sim") is None:                 # a real market: what is still missing before the first cycle
                from ..clock import parse as _p
                lb = db.flag("last_backup")
                out["setup"] = [
                    {"key": "phones", "done": bool(getattr(rt.settings, "phones", None)), "label": "Connect the sell and buy phones",
                     "href": "#/settings/phones"},
                    {"key": "farmers", "done": db.val("SELECT COUNT(*) FROM participants WHERE role='farmer' AND active=1") >= 5,
                     "label": "Register at least 5 farmers", "href": "#/registry/farmer"},
                    {"key": "buyers", "done": db.val("SELECT COUNT(*) FROM participants WHERE role='buyer' AND active=1") >= m.s.guardrails.min_buyers,
                     "label": f"Add at least {m.s.guardrails.min_buyers} buyers", "href": "#/registry/buyer"},
                    {"key": "drivers", "done": db.val("SELECT COUNT(*) FROM participants WHERE role='driver' AND active=1") >= 1,
                     "label": "Add a truck driver", "href": "#/registry/driver"},
                    {"key": "price", "done": m.reference_price() is not None and (m.reference_age_days() or 99) <= 14,
                     "label": "Enter this week's reference price", "href": "#/settings/prices"},
                    {"key": "backup", "done": bool(lb), "label": "Make a first encrypted backup", "href": "#/settings/safety"},
                    {"key": "plan", "done": bool(out["next"]), "label": "Plan the first cycle", "href": "#/plan"},
                ]
        return out

    # ---------------------------------------------------------------- the Overview (one screen)
    def intraday(week_id: int, anchor, until) -> list[dict]:
        """Kg newly offered in this cycle, hour by hour from the moment its offers opened (cancelled offers and coffee
        carried over unsold from an earlier cycle left out, so two cycles compare like for like). Each point carries the
        total and the same running sum for grades A, B and C."""
        rows = db.q("SELECT kg, prelim_grade g, created_at FROM lots WHERE week_id=? AND status<>'cancelled' AND created_at>=? ORDER BY created_at",
                    (week_id, iso(anchor)))
        out, acc, i = [], {"kg": 0.0, "A": 0.0, "B": 0.0, "C": 0.0}, 0
        h = anchor
        while h <= until:
            while i < len(rows) and parse(rows[i]["created_at"]) <= h:
                acc["kg"] += rows[i]["kg"]
                if rows[i]["g"] in acc:
                    acc[rows[i]["g"]] += rows[i]["kg"]
                i += 1
            out.append({"t": iso(h), **{k: round(v) for k, v in acc.items()}})
            h += timedelta(hours=1)
        return out

    def inbox_rows():
        """What a person has to look at: decisions waiting, problems, and the latest texts (the Alerts and Live messages panels)."""
        return {"tasks": db.q("SELECT id, action, reason, created_at FROM approvals WHERE status='pending' "
                              "ORDER BY action<>'approve_auction_plan', id LIMIT 6"),
                "n_tasks": db.val("SELECT COUNT(*) FROM approvals WHERE status='pending'"),
                "feed": db.q("SELECT m.id, m.direction, m.phone, m.text, m.parser, m.created_at, m.media, p.id pid, p.name, p.role FROM messages m "
                             "LEFT JOIN participants p ON p.phone=m.phone ORDER BY m.id DESC LIMIT 14"),
                "problems": db.q("SELECT id, level, text, created_at FROM alerts WHERE seen=0 AND level IN ('critical','warn') "
                                 "ORDER BY CASE level WHEN 'critical' THEN 0 ELSE 1 END, created_at DESC, id DESC LIMIT 4")}

    @app.get("/api/inbox")
    def inbox(s=Depends(session)):
        return {**inbox_rows(), "now": m.nows()}

    @app.get("/api/glance")
    def overview(s=Depends(session)):
        from ..pricing import estimate
        w = m.week()
        t = m.times(w)
        now = m.now
        a = t["intake_open"]                  # each cycle is read from the moment its offers opened
        # the cycle to compare with: the last one before this that had an auction, not a placeholder or a cancelled plan
        prev = db.one("SELECT w.* FROM weeks w WHERE w.id<? AND w.phase NOT IN ('cancelled','draft','idle','planned') "
                      "AND EXISTS (SELECT 1 FROM auctions u WHERE u.week_id=w.id AND u.kind='main') ORDER BY w.id DESC LIMIT 1", (w["id"],))
        cur_series = intraday(w["id"], a, min(now, a + timedelta(days=7)))
        last_series = []
        if prev:
            pa = m.times(prev)["intake_open"]
            last_series = intraday(prev["id"], pa, pa + timedelta(days=7))
        carried = db.val("SELECT COALESCE(SUM(kg),0) FROM lots WHERE week_id=? AND status<>'cancelled' AND created_at<?", (w["id"], iso(a)))
        carried_by = {g: round(db.val("SELECT COALESCE(SUM(kg),0) FROM lots WHERE week_id=? AND status<>'cancelled' AND created_at<? AND prelim_grade=?",
                                      (w["id"], iso(a), g)) or 0) for g in ("A", "B", "C")}
        same_time_last = next((x["kg"] for x in reversed(last_series) if parse(x["t"]) - parse(last_series[0]["t"]) <= now - a), 0) if last_series else 0
        lots_now = db.q("SELECT * FROM lots WHERE week_id=? AND status<>'cancelled'", (w["id"],))
        offered = sum(l["kg"] for l in lots_now)
        farms = len({l["farmer_id"] for l in lots_now})
        demand = db.val("SELECT COALESCE(SUM(kg),0) FROM demand WHERE week_id=? AND kg>0", (w["id"],))
        buyers = db.val("SELECT COUNT(DISTINCT buyer_id) FROM demand WHERE week_id=? AND kg>0", (w["id"],))
        by_grade = {g: {"offered": sum(l["kg"] for l in lots_now if (l["photo_grade"] or l["prelim_grade"]) == g),
                        "asked": db.val("SELECT COALESCE(SUM(kg),0) FROM demand WHERE week_id=? AND COALESCE(grade,'any')=?", (w["id"], g))}
                    for g in "ABC"}
        by_grade["any"] = {"offered": 0, "asked": db.val("SELECT COALESCE(SUM(kg),0) FROM demand WHERE week_id=? AND COALESCE(grade,'any')='any'", (w["id"],))}
        est = estimate(m)
        owed = db.val("SELECT COALESCE(SUM(amount),0) FROM settlements WHERE status<>'paid'")
        held = db.val("SELECT COALESCE(SUM(CASE WHEN debit='escrow' THEN amount ELSE -amount END),0) FROM ledger "
                      "WHERE debit='escrow' OR credit='escrow'")
        paid_week = db.val("SELECT COALESCE(SUM(amount),0) FROM settlements WHERE status='paid' AND week_id=?", (w["id"],))
        ib = inbox_rows()
        tasks, n_tasks, feed = ib["tasks"], ib["n_tasks"], ib["feed"]
        # what is happening now, and what is next
        cal = views.calendar(m, rolling=True)
        nxt = sorted([(parse(b["end"]), "ends", b["label"]) for b in cal["blocks"] if parse(b["end"]) > now] +
                     [(parse(b["start"]), "starts", b["label"]) for b in cal["blocks"] if parse(b["start"]) > now])
        nowb = [b["label"] for b in cal["blocks"] if parse(b["start"]) <= now < parse(b["end"])]
        # the briefing: sentences built from the numbers above
        brief = []
        ph = w["phase"]
        if ph in ("pre", "intake"):
            hrs = max(0, round((t["intake_close"] - now).total_seconds() / 3600))
            brief.append(f"Offers are open for another {hrs} h. {offered:,.0f} kg from {farms} farm{'s' if farms != 1 else ''} so far"
                         + (f", {offered / demand * 100:.0f}% of the {demand:,.0f} kg {buyers} buyer{'s' if buyers != 1 else ''} asked for."
                            if demand else ", and no buyer has said what they need yet."))
            new_kg = cur_series[-1]["kg"] if cur_series else 0
            if same_time_last and new_kg:
                d = (new_kg / same_time_last - 1) * 100
                brief.append(f"New offers are {abs(d):.0f}% {'ahead of' if d >= 0 else 'behind'} the last cycle at the same point."
                             if abs(d) >= 5 else "New offers are on pace with the last cycle.")
        elif nowb:
            brief.append(f"Now: {', '.join(nowb).lower()}.")
        if nxt:
            tn, kind, lab = nxt[0]
            brief.append(f"Next: {lab.lower()} {kind} {views_when(m, tn)}.")
        if n_tasks:
            brief.append(f"{n_tasks} alert{'s' if n_tasks != 1 else ''} wait{'s' if n_tasks == 1 else ''} for you.")
        if db.flag("rain_forecast"):
            brief.append("Heavy rain is likely within 48 h: farmers with coffee on offer get storage advice.")
        sv = stage_view(w)
        st = sv["stage"]
        say = None
        au = sv.get("auction")
        if st == "review" and au:
            say = (f"Dure's auction plan is ready: {len(au['books'])} product{'s' if len(au['books']) != 1 else ''}, "
                   f"{sum(b['kg'] for b in au['books']):,.0f} kg. Bidding opens {views_when(m, parse(au['opens_at']))}"
                   + ("; review it before then, or it opens as planned." if au.get("approval") else ".") if au.get("opens_at") else "")
        elif st == "auction" and au:
            op = [b for b in au["books"] if not b.get("contract")]
            kg_on, kg_sell = sum(b["kg"] for b in op), sum(b.get("prov_kg") or 0 for b in op)
            if au["status"] == "round1":
                say = (f"Sealed bids close {views_when(m, parse(au['round1_close']))}. "
                       + (f"As the bids stand, {kg_sell:,.0f} of {kg_on:,.0f} kg would sell"
                          + "".join(f"; {b['name']} at {money(b['prov_price'])}" for b in op if b.get("prov_price")) + "."
                          if kg_sell else "No bids yet; buyers have the products and opening prices."))
            else:
                lc = [b for b in op if b.get("last_call")]
                say = (f"Sealed bids are in: {kg_sell:,.0f} of {kg_on:,.0f} kg would sell. "
                       + (f"Last call until {views_when(m, parse(au['round2_close']))} for "
                          + ", ".join(f"{b['last_call']['kg']:,.0f} kg of {b['name']}" for b in lc) + ", for the buyers who bid, at their own bids."
                          if lc else f"Results go out {views_when(m, parse(au['round2_close']))}."))
        elif st == "decide":
            v = (sv.get("votes") or {}).get("counts") or {}
            if au and au["status"] == "confirm" and sv.get("confirms"):
                okn = sum(c["confirmed"] for c in sv["confirms"])
                say = f"Bidding is done. Buyers are confirming their wins: {okn} of {len(sv['confirms'])} so far."
            elif au and any(b.get("held") for b in au["books"]):
                say = "Some prices came in below the minimum price: accept them or keep the coffee for the next auction."
            else:
                yes, tot = (v.get("yes") or {}).get("n", 0), sum(x["n"] for x in v.values())
                vc = (sv.get("votes") or {}).get("vote_close")
                say = f"Farmers are answering: {yes} of {tot} said yes so far" + (f"; answers close {views_when(m, parse(vc))}." if vc else ".")
        elif st == "pickup":
            jobs = sv.get("jobs") or []
            lots, got = sum(j["lots"] for j in jobs), sum(j["picked"] for j in jobs)
            nodrv = [j["code"] for j in jobs if not j["driver"]]
            say = (f"Pickup: {got} of {lots} farmers collected." if jobs else "Booking the truck for pickup.") + \
                  (f" {', '.join(nodrv)} still has no driver." if nodrv else "")
        elif st == "pay":
            P = sv.get("payments") or {}
            paid, wait = P.get("paid", {"n": 0, "amount": 0}), P.get("pending", {"n": 0, "amount": 0})
            say = f"Paying farmers: {paid['n']} paid ({money(paid['amount'])})" + (f", {wait['n']} still to pay ({money(wait['amount'])})." if wait["n"] else ", everyone paid.")
        if say:
            brief = [say] + [x for x in brief if x.startswith("Next:") or "alert" in x or "rain" in x.lower()]
        if m.planning() and ph in ("closed", "idle"):
            nxt = db.one("SELECT * FROM weeks WHERE phase='planned' ORDER BY anchor LIMIT 1")
            brief = ["No cycle is running."] + ([f"Next: {nxt['label']} offers open {views_when(m, parse(json.loads(nxt['times'])['intake_open']))}."]
                                               if nxt and nxt["times"] else ["Plan the next cycle on the Plan page."])
            if n_tasks:
                brief.append(f"{n_tasks} alert{'s' if n_tasks != 1 else ''} wait{'s' if n_tasks == 1 else ''} for you.")
        return {"now": m.nows(), "week": w["label"], "phase": ph, "brief": brief, "calendar": cal,
                "kpi": {"offered": round(offered), "offered_last_same_time": same_time_last, "farms": farms,
                        "asked": round(demand), "buyers": buyers, "owed": round(owed, 2), "escrow": round(held, 2),
                        "paid_week": round(paid_week, 2),
                        "farmers_total": db.val("SELECT COUNT(*) FROM participants WHERE role='farmer' AND active=1"),
                        "buyers_total": db.val("SELECT COUNT(*) FROM participants WHERE role='buyer' AND active=1"),
                        "new_farms": db.val("SELECT COUNT(DISTINCT l.farmer_id) FROM lots l WHERE l.week_id=? AND NOT EXISTS "
                                            "(SELECT 1 FROM lots o WHERE o.farmer_id=l.farmer_id AND o.week_id<?)", (w["id"], w["id"])),
                        "by_buyer": [dict(r) for r in db.q(
                            "SELECT p.name, SUM(d.kg) kg FROM demand d JOIN participants p ON p.id=d.buyer_id "
                            "WHERE d.week_id=? AND d.kg>0 GROUP BY d.buyer_id ORDER BY kg DESC", (w["id"],))],
                        "owed_farmers": db.val("SELECT COUNT(DISTINCT farmer_id) FROM settlements WHERE status<>'paid'")},
                "series": {"this": cur_series, "last": last_series, "carried": round(carried), "carried_by": carried_by},
                "grades": by_grade, "price": {g: e for g, e in (est.get("grades") or {}).items()},
                "tasks": tasks, "n_tasks": n_tasks, "feed": feed, "weather": db.flag("weather"),
                "problems": ib["problems"],
                "rain": bool(db.flag("rain_forecast")), "stage": sv}

    def views_when(m_, t_):
        from ..talk import when
        return when(m_, t_)

    # ---------------------------------------------------------------- Price
    @app.get("/api/price")
    def price(s=Depends(session)):
        from ..price_engine import PriceEngine
        pe = PriceEngine(m)
        est = pe.estimate()
        hist = pe.history()
        candles = []
        for au in db.q("SELECT a.*, w.label wk FROM auctions a JOIN weeks w ON w.id=a.week_id WHERE a.result IS NOT NULL ORDER BY a.id"):
            res = json.loads(au["result"] or "{}")
            plan = json.loads(au["plan"] or "{}")
            for book, r in res.items():
                if book.startswith("_") or not isinstance(r, dict) or r.get("contract"):
                    continue                     # standing orders are not auctioned: no candle
                bids = [b["price"] for b in db.q("SELECT price FROM bids WHERE auction_id=? AND book=?", (au["id"], book))]
                st = (plan.get("start") or {}).get(book) or {}
                if not bids and not r.get("price"):
                    continue
                candles.append({"t": au["round2_close"] or au["round1_close"], "week": au["wk"], "deal": m.auction_label(au),
                                "book": book, "open": st.get("price"), "high": max(bids) if bids else r.get("price"),
                                "low": min(bids) if bids else r.get("price"), "close": r.get("price"),
                                "kg": r.get("kg") or r.get("sold_kg") or 0, "bids": len(bids),
                                "fair": st.get("fair") or ((plan.get("books") or {}).get(book) or {}).get("fair")})
        refs = [dict(r) for r in db.q("SELECT date, source, price, note FROM market_prices ORDER BY date DESC, id DESC LIMIT 20")]
        from .. import price_formula as pf
        return {"estimate": est, "history": hist, "candles": candles, "references": refs, "now": m.nows(),
                "formula": {"latex": pf.latex(pf.parse(pe.formula["expr"], pe.formula["params"])), "custom": pe.formula["custom"],
                            "params": pe.formula["params"]}}

    # ---------------------------------------------------------------- the fair-price formula (Settings > Prices)
    from .. import price_formula as pf

    def formula_view(est: dict) -> dict:
        cur = pf.current(db)
        k = pf.knobs(db)
        env = est.get("env") or {}
        return {"expr": cur["expr"], "params": cur["params"], "custom": cur["custom"], "standard": pf.STANDARD,
                "latex": pf.latex(pf.parse(cur["expr"], cur["params"])), "standard_latex": pf.latex(pf.parse(pf.STANDARD)),
                "knobs": [{"key": n, **spec, "value": k[n]} for n, spec in pf.KNOBS.items()], "learn": k["learn"],
                "learned": {"fit": est.get("fit"), "shade": est.get("shade"), "elasticity": est.get("elasticity")},
                "vars": [{"name": n, "symbol": sym, "about": about, "unit": unit,
                          "values": {g: (env.get(g) or {}).get(n) for g in "ABC"}} for n, (sym, about, unit) in pf.VARS.items()],
                "funcs": list(pf.FUNCS), "week": est.get("week"),
                "log": list(reversed(db.flag("price_formula_log") or []))[:12]}

    def formula_engines(body: FormulaIn):
        from ..price_engine import PriceEngine
        try:
            params = pf.check_params(body.params)
            tree = pf.parse(body.expr, params)
            kn = pf.check_knobs(body.knobs)
        except pf.FormulaError as e:
            raise HTTPException(400, str(e))
        custom = body.expr.replace(" ", "") != pf.STANDARD.replace(" ", "") or bool(params)
        new = PriceEngine(m, knobs=kn, formula={"expr": body.expr, "params": params, "custom": custom})
        return tree, params, kn, new

    @app.get("/api/price/formula")
    def formula_get(s=Depends(session)):
        from ..price_engine import PriceEngine
        return formula_view(PriceEngine(m).estimate())

    @app.post("/api/price/formula/try")
    def formula_try(body: FormulaIn, s=Depends(session)):
        """What this formula and these weights would give this week, and how they would have done in past weeks
        (walk-forward: each week only with what was known before it). Nothing is saved."""
        from ..price_engine import PriceEngine
        tree, params, kn, new = formula_engines(body)
        cur = PriceEngine(m)
        a, b = cur.estimate(), new.estimate()
        ha, hb = cur.history(), new.history()
        grades = {g: {"now": (a["grades"].get(g) or {}).get("price"), "new": (b["grades"].get(g) or {}).get("price"),
                      "low": (b["grades"].get(g) or {}).get("low"), "high": (b["grades"].get(g) or {}).get("high"),
                      "fallback": any(x.get("fallback") for x in (b["grades"].get(g) or {}).get("steps", []))} for g in "ABC"}
        weeks = [{"week": x["week"], "now": {g: x["grades"][g]["est"] for g in "ABC"}, "new": {g: y["grades"][g]["est"] for g in "ABC"},
                  "actual": {g: x["grades"][g]["actual"] for g in "ABC"}} for x, y in zip(ha["weeks"], hb["weeks"])]
        return {"latex": pf.latex(tree), "used": pf.used(tree), "grades": grades, "weeks": weeks,
                "backtest": {"now": {"coverage": ha["coverage"], "error": ha["mean_error_pct"], "n": ha["checked"]},
                             "new": {"coverage": hb["coverage"], "error": hb["mean_error_pct"], "n": hb["checked"]}}}

    @app.post("/api/price/formula")
    def formula_save(body: FormulaIn, s=Depends(session), _l=Depends(write_lock)):
        if (db.one("SELECT role FROM users WHERE id=?", (s["user_id"],)) or {}).get("role") != "admin":
            raise HTTPException(403, "only the administrator can change how the fair price is worked out")
        if len(body.note.strip()) < 5:
            raise HTTPException(400, "say in a few words why (it goes into the audit log)")
        ctx["fresh"](s)
        tree, params, kn, _ = formula_engines(body)
        now = m.nows()
        db.set_flag("price_formula", {"expr": body.expr.strip(), "params": params}, now)
        db.set_flag("price_knobs", kn, now)
        log = (db.flag("price_formula_log") or [])[-29:]
        log.append({"at": now, "by": s["username"], "expr": body.expr.strip(), "params": params, "knobs": kn,
                    "note": body.note.strip()})
        db.set_flag("price_formula_log", log, now)
        audit(s["username"], "price_formula", {"expr": body.expr.strip(), "params": params, "knobs": kn, "note": body.note.strip()})
        from ..price_engine import PriceEngine
        return formula_view(PriceEngine(m).estimate())

    # ---------------------------------------------------------------- calendar: Google Calendar layout and export
    def cal_events():
        cal = views.calendar(m)
        return cal, [b for b in cal["blocks"]]

    @app.get("/api/calendar.ics")
    def ics(s=Depends(session)):
        cal, evs = cal_events()
        tz = rt.settings.timezone or "Asia/Dili"
        lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Dure//Market operator//EN", "CALSCALE:GREGORIAN",
                 f"X-WR-CALNAME:Dure market {cal['week']}"]
        for i, b in enumerate(evs):
            st, en = parse(b["start"]), parse(b["end"])
            lines += ["BEGIN:VEVENT", f"UID:dure-{cal['week']}-{i}-{st:%Y%m%d%H%M}@dure.local",
                      f"DTSTAMP:{m.now:%Y%m%dT%H%M%S}", f"DTSTART;TZID={tz}:{st:%Y%m%dT%H%M%S}",
                      f"DTEND;TZID={tz}:{en:%Y%m%dT%H%M%S}", "SUMMARY:" + _ics(f"Dure: {b['label']}"),
                      "DESCRIPTION:" + _ics(f"{rt.settings.market_name} market week {cal['week']}"), "END:VEVENT"]
        lines.append("END:VCALENDAR")
        audit(s["username"], "calendar_export", {"week": cal["week"]})
        return Response("\r\n".join(lines) + "\r\n", media_type="text/calendar",
                        headers={"Content-Disposition": f'attachment; filename="dure-{cal["week"]}.ics"'})

    @app.post("/api/open-external")
    def open_external(body: External, s=Depends(session)):
        """Open a Google Calendar 'add event' page in the computer's own browser (nothing else may be opened)."""
        if not EXTERNAL_OK.match(body.url):
            raise HTTPException(400, "only Google Calendar links can be opened")
        import webbrowser
        webbrowser.open(body.url)
        audit(s["username"], "open_external", {"host": "calendar.google.com"})
        return {"ok": True}

    # ---------------------------------------------------------------- Plan: future cycles
    from .. import planning

    @app.get("/api/plan")
    def plan(s=Depends(session)):
        return {"now": m.nows(), "planning": m.planning(), "crops": planning.crops(m),
                "presets": {k: {"label": v["label"], "about": v["about"]} for k, v in planning.PRESETS.items()},
                "stages": [{"key": k, "name": n, "min_hours": g} for k, n, g in planning.STAGES],
                "cycles": planning.cycles(m), "suggestion": planning.suggest(m),
                "lay_outs": {k: planning.lay_out(k, planning.suggest(m)["start"]) for k in planning.PRESETS}}

    @app.get("/api/plan/layout")
    def plan_layout(preset: Literal["week", "two_weeks", "short"], start: str, s=Depends(session)):
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", start):
            raise HTTPException(400, "start must be a date")
        return planning.lay_out(preset, start)

    @app.post("/api/plan/check")
    def plan_check(body: PlanIn, s=Depends(session)):
        return planning.check(m, body.crop, clean_times(body.times))

    @app.post("/api/plan")
    def plan_create(body: PlanIn, s=Depends(session), _l=Depends(write_lock)):
        try:
            ids = planning.create(m, body.crop, body.preset, clean_times(body.times), body.repeat_weeks, body.count,
                                  body.note, s["username"])
        except ValueError as e:
            raise HTTPException(400, str(e))
        audit(s["username"], "plan_cycles", {"ids": ids, "crop": body.crop, "preset": body.preset})
        return {"ok": True, "ids": ids}

    @app.post("/api/plan/{wid}")
    def plan_update(wid: int, body: PlanIn, s=Depends(session), _l=Depends(write_lock)):
        try:
            planning.update(m, wid, clean_times(body.times), body.preset, body.note)
        except ValueError as e:
            raise HTTPException(400, str(e))
        audit(s["username"], "plan_change", {"id": wid})
        return {"ok": True}

    @app.post("/api/plan/{wid}/cancel")
    def plan_cancel(wid: int, s=Depends(session), _l=Depends(write_lock)):
        try:
            planning.cancel(m, wid)
        except ValueError as e:
            raise HTTPException(400, str(e))
        audit(s["username"], "plan_cancel", {"id": wid})
        return {"ok": True}

    # ---------------------------------------------------------------- photos farmers sent
    @app.get("/api/photos/{name}")
    def photo_file(name: str, s=Depends(session)):
        if not re.fullmatch(r"S-\d{4,5}-[0-9a-f]{12}\.jpg", name) or not m.photo_dir:
            raise HTTPException(404)
        f = Path(m.photo_dir) / name
        if not f.is_file():
            raise HTTPException(404)
        return FileResponse(f, media_type="image/jpeg")

    # ---------------------------------------------------------------- the evidence behind a hand-off
    @app.get("/api/tasks/{tid}/evidence")
    def evidence(tid: int, s=Depends(session)):
        a = db.one("SELECT * FROM approvals WHERE id=?", (tid,))
        if not a:
            raise HTTPException(404)
        p = json.loads(a["params"] or "{}")
        out = {"id": tid, "action": a["action"], "reason": a["reason"], "params": p, "items": []}
        codes = p.get("lots") or ([p["lot"]] if p.get("lot") else [])
        if codes:
            ph = ",".join("?" * len(codes))
            for l in db.q(f"SELECT l.code, l.kg, l.status, l.prelim_grade, l.photo_grade, l.photo_conf, l.photo_file, l.risk, "
                          f"l.dryness, l.created_at, p.name, p.pickup_point FROM lots l JOIN participants p ON p.id=l.farmer_id "
                          f"WHERE l.code IN ({ph})", codes):
                out["items"].append({"kind": "lot", **l})
        if p.get("auction_id"):
            out["deal"] = p["auction_id"]
            out["bids"] = db.q("SELECT b.book, b.price, b.kg, b.round, b.created_at, p.name FROM bids b JOIN participants p "
                               "ON p.id=b.buyer_id WHERE b.auction_id=? ORDER BY b.id DESC LIMIT 20", (p["auction_id"],))
        if p.get("farmer_id"):
            out["person"] = db.one("SELECT id, name, phone, pickup_point, reputation FROM participants WHERE id=?", (p["farmer_id"],))
            out["messages"] = db.q("SELECT direction, text, created_at, media FROM messages WHERE phone=? ORDER BY id DESC LIMIT 8",
                                   (out["person"]["phone"],)) if out["person"] else []
        dec = db.one("SELECT * FROM decisions WHERE id=?", (a["decision_id"],)) if a.get("decision_id") else None
        if dec:
            out["decision"] = {"source": dec["source"], "created_at": dec["created_at"], "verdict": dec["verdict"]}
        w = db.flag("weather")
        if a["action"] in ("express_auction", "send_storage_advice") and w:
            out["weather"] = w.get("days")
        return out


def _ics(s: str) -> str:
    return s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")[:300]
