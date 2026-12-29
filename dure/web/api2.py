"""Dashboard API v2: home, deals, tasks, people with their SMS thread, registry and brief, money,
pricing, network, weather, simulation speed and switching between simulation and live operation."""
from __future__ import annotations

import base64
import csv
import io
import json
import os
import subprocess
import sys
import threading
import time
from typing import Literal

from fastapi import Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from .. import ledger, net
from ..clock import iso, parse
from datetime import timedelta
from ..security import csv_safe
from . import registry, views

TASK_KIND = {
    "farmer_followup": ("people", "Call a farmer back"),
    "review_reply": ("people", "Check Dure's answer"),
    "accept_below_reserve": ("price", "Low price"), "award_truck_over_cap": ("truck", "Truck over budget"),
    "apply_quality_penalty": ("people", "Quality penalty"), "resolve_dispute": ("people", "Grade dispute"),
    "postpone_week": ("market", "Postpone the auction"), "early_auction": ("market", "Early auction"),
    "pay_farmers": ("money", "Pay farmers"), "pay_drivers": ("money", "Pay drivers"), "refund_buyer": ("money", "Refund buyer"),
    "buyer_not_prepaid": ("money", "Buyer has not prepaid"), "verify_farmer": ("people", "New farmer"),
    "review_competition": ("market", "Check competition"), "review_photo": ("quality", "Same photo twice"), "express_auction": ("market", "Express auction"),
    "approve_auction_plan": ("market", "Auction plan"), "close_unpicked": ("truck", "Pickup not confirmed"),
}
APPROVE_LABEL = {"farmer_followup": "Done, I replied", "review_reply": "Send it", "pay_farmers": "Money sent", "pay_drivers": "Money sent", "refund_buyer": "Money sent", "verify_farmer": "Approve farmer",
                 "buyer_not_prepaid": "Allow on credit", "accept_below_reserve": "Accept price",
                 "award_truck_over_cap": "Book truck", "apply_quality_penalty": "Apply penalty",
                 "resolve_dispute": "Order re-test", "postpone_week": "Postpone", "early_auction": "Open auction",
                 "review_competition": "Note on record", "review_photo": "Note on record", "approve_auction_plan": "Approve plan",
                 "close_unpicked": "Close without it"}
REJECT_LABEL = {"farmer_followup": "Not needed", "review_reply": "I'll reply myself", "buyer_not_prepaid": "Drop buyer", "verify_farmer": "Refuse", "accept_below_reserve": "Refuse price",
                "resolve_dispute": "Keep result", "review_competition": "Normal", "review_photo": "Different photos", "pay_farmers": "Not yet",
                "pay_drivers": "Not yet", "refund_buyer": "Not yet", "approve_auction_plan": "Review", "close_unpicked": "Keep waiting"}


class SmsIn(BaseModel):
    text: str = Field(min_length=1, max_length=480)
    as_person: bool = False


class Receipt(BaseModel):
    buyer_id: int = Field(gt=0)
    amount: float = Field(gt=0, le=10_000_000)
    method: str = Field(default="bank transfer", max_length=40, pattern=r"^[\w .,'()-]{1,40}$")


class Photo(BaseModel):
    data: str = Field(min_length=100, max_length=12_000_000)      # base64 JPEG/PNG/WebP, decoded size checked again


class Months(BaseModel):
    months: int = Field(ge=1, le=12)


class DriverProfile(BaseModel):
    truck: str = Field(max_length=30, pattern=r"^[\w .,'()/-]{0,30}$")
    capacity_kg: float = Field(gt=0, le=60000)
    routes: list[str] = Field(default_factory=list, max_length=40)
    rate_per_kg: float = Field(ge=0, le=1000)
    min_charge: float = Field(ge=0, le=1_000_000)
    days: list[int] = Field(default_factory=list, max_length=7)


class NetworkIn(BaseModel):
    enabled: bool
    weather: bool = True
    payments_host: str = Field(default="", max_length=80, pattern=r"^([a-z0-9-]+\.)+[a-z]{2,}$|^$")


class Speed(BaseModel):
    # market minutes per real minute (0 = paused); 480 runs a 3-day cycle in about 9 minutes, 1440 in about 3 minutes
    multiplier: Literal[0, 1, 60, 120, 240, 480, 1440]


# Tasks the simulation always stops for when it runs fast: decisions only the operator makes (money, prices,
# penalties, disputes, trucks over budget, signs of collusion). It runs on by itself once they are done. A call-back, a new
# farmer's registration and the auction plan (which runs within the operator's limits) do not stop it.
HOLD_FOR = ("accept_below_reserve", "award_truck_over_cap", "apply_quality_penalty", "resolve_dispute", "postpone_week",
            "early_auction", "express_auction", "pay_farmers", "pay_drivers", "refund_buyer", "buyer_not_prepaid",
            "review_competition", "review_photo", "close_unpicked")


class Mode(BaseModel):
    mode: Literal["sim", "live"]



class PlanEdit(BaseModel):
    targets: dict[Literal["grade-A", "grade-B", "grade-C", "blended", "contract-A", "contract-B", "contract-C"], float] = Field(default_factory=dict)
    starts: dict[Literal["grade-A", "grade-B", "grade-C", "blended"], float | None] = Field(default_factory=dict)
    reset: bool = False


class Theme(BaseModel):
    theme: Literal["dark", "light"]


class TpSend(BaseModel):
    pid: int = Field(gt=0)
    text: str = Field(min_length=1, max_length=480)


class TpPhoto(BaseModel):
    pid: int = Field(gt=0)
    data: str = Field(min_length=100, max_length=12_000_000)


class TpHold(BaseModel):
    pid: int = Field(gt=0)


class PackFile(BaseModel):
    file: str = Field(pattern=r"^[\w.-]{1,120}\.durepack$")


class PackName(BaseModel):
    pack: str = Field(default="", pattern=r"^[\w.-]{0,80}$")


def register(app, ctx: dict) -> None:
    rt, data_dir, port, sim = ctx["rt"], ctx["data_dir"], ctx["port"], ctx["sim"]
    session, write_lock, audit = ctx["session"], ctx["write_lock"], ctx["audit"]
    db, m, op = rt.db, rt.market, rt.operator
    state = {"speed": 0, "hold": None, "rate": 0.0}
    hold_sql = ("SELECT id, action FROM approvals WHERE status='pending' AND action IN (" + ",".join("?" * len(HOLD_FOR)) +
                ") ORDER BY id LIMIT 1")

    def holding() -> dict | None:
        """The first operator task the fast simulation waits for, or None."""
        if state["speed"] <= 1:
            return None
        a = db.one(hold_sql, HOLD_FOR)
        if not a:
            return None
        n = db.val("SELECT COUNT(*) FROM approvals WHERE status='pending' AND action IN (" + ",".join("?" * len(HOLD_FOR)) + ")", HOLD_FOR)
        return {"id": a["id"], "what": TASK_KIND.get(a["action"], ("", a["action"]))[1], "count": n}

    # ---------------------------------------------------------------- simulation clock runner
    if sim is not None:
        default_mode = getattr(m.understander, "mode", "all")

        def run_sim():
            """Market time moves at the chosen multiple of real time, at a steady rate (no hidden fast-forward), in
            steps of 1 minute at slow speeds up to 15 at the fastest. The clock never moves backwards. Running fast, it
            stops while an operator task waits (HOLD_FOR) and goes on by itself when the task is done. When the laptop
            cannot keep up, time runs as fast as it can and the shortfall is dropped, not saved up for a jump."""
            acc, last = 0.0, time.monotonic()
            window = []                                   # (real seconds, market minutes) for the measured rate
            while True:
                time.sleep(0.2)
                now_ = time.monotonic()
                dt, last = now_ - last, now_
                sp = state["speed"]
                if sp <= 0:
                    acc, state["hold"], state["rate"] = 0.0, None, 0.0
                    window.clear()
                    continue
                try:
                    state["hold"] = holding()
                except Exception:
                    state["hold"] = None
                if state["hold"]:
                    acc = 0.0
                    window.clear(); state["rate"] = 0.0
                    continue
                # the Small AI takes about 2 s a message: at the fastest speeds it reads only the messages the
                # fast intent model is unsure about, so a cycle still runs in minutes
                m.understander.mode = "unsure" if sp >= 480 else default_mode
                acc += sp * dt
                step = 1 if sp <= 60 else 5 if sp <= 480 else 15
                moved, t_end = 0, time.monotonic() + 0.6
                while acc >= step * 60 and time.monotonic() < t_end:
                    acc -= step * 60
                    try:
                        if sp > 1:
                            sim.skip_quiet()            # weekends and the night outside the calendar pass in one jump
                        sim.step(step, operator=False)  # the person at the dashboard makes the decisions
                    except Exception as e:      # keep running; the error is shown on the dashboard
                        m.alert(f"Simulation error: {e!r}", "critical")
                        state["speed"] = 0
                        break
                    moved += step
                    if sp > 1 and db.val(hold_sql.replace("id, action", "1"), HOLD_FOR):
                        acc = 0.0                       # a task has just appeared: stop on this step
                        break
                if acc >= step * 60:
                    acc = acc % (step * 60)              # could not keep up: drop the shortfall rather than jump later
                window.append((time.monotonic(), moved))
                window[:] = [w for w in window if w[0] > time.monotonic() - 4]
                span = max(1.0, time.monotonic() - window[0][0]) if window else 1.0
                state["rate"] = round(sum(w[1] for w in window) / span * 60, 1)    # market minutes per real minute
        threading.Thread(target=run_sim, daemon=True).start()

    # ---------------------------------------------------------------- the header strip
    def needs_plan() -> bool:
        """Planning is on and nothing is running or planned: the operator should plan the next cycle."""
        if not m.planning():
            return False
        return not db.val("SELECT COUNT(*) FROM weeks WHERE phase NOT IN ('closed','cancelled','postponed','draft','idle')")

    def next_step() -> dict | None:
        """The next deadline of any started or planned cycle, for the header ('Bidding in 5 h')."""
        from ..planning import STAGES
        short = {"intake_open": "Offers open", "intake_close": "Offers close", "bidding_open": "Bidding",
                 "round1_close": "Sealed bids close", "round2_close": "Results", "vote_close": "Farmers' answers due",
                 "tender_close": "Truck booked", "pickup": "Pickup"}
        best = None
        for w in db.q("SELECT * FROM weeks WHERE phase NOT IN ('closed','cancelled','postponed','draft','idle') ORDER BY anchor LIMIT 4"):
            t = m.times(w)
            for k, _, _ in STAGES:
                at = t[k] + (timedelta(hours=8) if k == "pickup" else timedelta(0))
                if at > m.now and (best is None or at < best[0]):
                    best = (at, short[k])
        return {"at": iso(best[0]), "what": best[1]} if best else None

    @app.get("/api/clock")
    def clock_(s=Depends(session)):
        """Just the clock, for the header to poll several times a second while the simulation runs."""
        return {"mode": "sim" if sim is not None else "live", "now": m.nows(), "speed": state["speed"],
                "hold": bool(state["hold"])}

    @app.get("/api/state")
    def state_(s=Depends(session)):
        w = m.week()
        return {"mode": "sim" if sim is not None else "live", "now": m.nows(), "speed": state["speed"], "hold": state["hold"], "rate": state["rate"],
                "paused": bool(db.flag("paused")), "theme": db.flag("theme") or "light", "market": rt.settings.market_name, "crop": rt.settings.crop,
                "currency": rt.settings.currency, "profile": rt.settings.profile, "week": w["label"], "phase": w["phase"], "timezone": rt.settings.timezone, "needs_plan": needs_plan(), "next": next_step(),
                "tasks": db.val("SELECT COUNT(*) FROM approvals WHERE status='pending'"),
                "critical": db.val("SELECT COUNT(*) FROM alerts WHERE seen=0 AND level='critical'"),
                "phones": rt.gateway.status(), "weather": db.flag("weather"), "rain": bool(db.flag("rain_forecast")),
                "network": rt.settings.network.enabled, "user": s["username"],
                "weather_widget": rt.settings.network.enabled and rt.settings.network.weather,
                "lat": rt.settings.network.latitude, "lon": rt.settings.network.longitude,
                "ai": {"reader": rt.reader_llm.info(), "photo": bool(m.grader and m.grader.available),
                       "coffee_reader": bool(getattr(m.reader.coffee_model, "available", False))}}

    @app.get("/api/home")
    def home(s=Depends(session)):
        from ..pricing import estimate
        w = m.week()
        cal = views.calendar(m)
        all_deals = views.deals(m)
        current = all_deals[0]["deals"] if all_deals else []
        recent = [d for wk in all_deals[1:3] for d in wk["deals"]]
        pool = views.pool_detail(m, w) if w["phase"] in ("pre", "intake", "postponed") else None
        if pool:
            pool = {k: pool[k] for k in ("supply", "demand", "plan", "min_auction_kg")}
        held = db.val("SELECT COALESCE(SUM(CASE WHEN debit='escrow' THEN amount ELSE -amount END),0) FROM ledger "
                      "WHERE debit='escrow' OR credit='escrow'")
        owed = db.val("SELECT COALESCE(SUM(amount),0) FROM settlements WHERE status<>'paid'")
        paid_week = db.val("SELECT COALESCE(SUM(amount),0) FROM settlements WHERE status='paid' AND week_id=?", (w["id"],))
        journal = db.q("SELECT id, created_at, source, action, reason, verdict, executed FROM decisions "
                       "WHERE mode<>'shadow' ORDER BY id DESC LIMIT 12")
        alerts = db.q("SELECT * FROM alerts WHERE seen=0 ORDER BY CASE level WHEN 'critical' THEN 0 WHEN 'warn' THEN 1 ELSE 2 END, "
                      "id DESC LIMIT 12")
        return {"calendar": cal, "current": current, "recent": recent, "pool": pool, "trends": views.trends(m),
                "estimate": estimate(m), "money": {"escrow": round(held, 2), "owed_farmers": round(owed, 2),
                                                   "paid_this_week": round(paid_week, 2)},
                "economics": ledger.economics(m)["weeks"][-6:], "tasks": tasks_list(limit=5), "journal": journal,
                "alerts": alerts, "weather": db.flag("weather"),
                "quality": registry.villages(m),
                "people": {r["role"]: r["n"] for r in db.q("SELECT role, COUNT(*) n FROM participants WHERE active=1 GROUP BY role")}}

    # ---------------------------------------------------------------- deals
    @app.get("/api/deals")
    def deals(s=Depends(session)):
        return views.deals(m)

    @app.get("/api/deals/{deal_id}")
    def deal(deal_id: str, s=Depends(session)):
        if not (deal_id.isdigit() or (deal_id.startswith("pool-") and deal_id[5:].isdigit())):
            raise HTTPException(404)
        d = views.deal_detail(m, deal_id)
        if not d:
            raise HTTPException(404)
        if deal_id.isdigit():
            d["money"] = ledger.deal_money(m, int(deal_id))
            d["journal"] = db.q("SELECT created_at, source, action, reason, verdict FROM decisions WHERE params LIKE ? "
                                "ORDER BY id DESC LIMIT 30", (f'%"auction_id": {int(deal_id)}%',))
        return d

    @app.post("/api/deals/{deal_id}/receipt")
    def receipt(deal_id: int, body: Receipt, s=Depends(session), _l=Depends(write_lock)):
        if not db.one("SELECT 1 FROM allocations WHERE auction_id=? AND buyer_id=?", (deal_id, body.buyer_id)):
            raise HTTPException(400, "this buyer has no award in this deal")
        ledger.record_receipt(m, deal_id, body.buyer_id, body.amount, body.method, s["username"])
        audit(s["username"], "receipt", {"deal": deal_id, "buyer": body.buyer_id, "amount": body.amount})
        return {"ok": True}

    # ---------------------------------------------------------------- tasks (what the AI hands to a person)
    def tasks_list(limit: int = 200, done: bool = False) -> list[dict]:
        rows = db.q("SELECT * FROM approvals WHERE status" + ("<>'pending'" if done else "='pending'") +
                    " ORDER BY " + ("" if done else "action<>'approve_auction_plan', ") + "id " + ("DESC" if done else "ASC") + " LIMIT ?", (limit,))
        out = []
        for a in rows:
            p = json.loads(a["params"] or "{}")
            cat, title = TASK_KIND.get(a["action"], ("market", a["action"].replace("_", " ").capitalize()))
            if a["action"] == "farmer_followup" and p.get("topic") == "question":
                title = "Farmer asked something Dure can't answer"       # a hand-off: reply or call
            elif a["action"] == "accept_below_reserve" and p.get("why") == "opening_price":
                title = "Buyers may not be competing"                    # nearly all bids on the opening price
            deal_id = p.get("auction_id")
            if not deal_id and p.get("lot"):
                deal_id = db.val("SELECT auction_id FROM lots WHERE code=?", (p["lot"],))
            person = p.get("farmer_id") or p.get("buyer_id") or p.get("driver_id")
            out.append({"id": a["id"], "action": a["action"], "category": cat, "title": title, "reason": a["reason"],
                        "created_at": a["created_at"], "status": a["status"], "resolved_by": a.get("resolved_by"),
                        "deal_id": deal_id, "person_id": person, "person_name": (m.participant(person) or {}).get("name") if person else None, "params": p,
                        "approve_label": APPROVE_LABEL.get(a["action"], "Approve"),
                        "reject_label": REJECT_LABEL.get(a["action"], "Reject"),
                        "money": a["action"] in ("pay_farmers", "pay_drivers", "refund_buyer", "buyer_not_prepaid"),
                        "remind": a["action"] == "buyer_not_prepaid"})
        return out

    @app.get("/api/tasks")
    def tasks(s=Depends(session)):
        return {"open": tasks_list(), "done": tasks_list(50, True)}

    # ---------------------------------------------------------------- people
    @app.get("/api/people")
    def people(role: Literal["farmer", "buyer", "driver", "inspector"] = "farmer", s=Depends(session)):
        rows = views.people(m, role)
        if role == "farmer":
            codes = {r["id"]: r for r in db.q("SELECT id, farmer_code, verified FROM participants WHERE role='farmer'")}
            for r in rows:
                r["code"] = codes[r["id"]]["farmer_code"]; r["verified"] = bool(codes[r["id"]]["verified"])
        if role == "buyer":
            subs = {r["id"]: r["subscription_until"] for r in db.q("SELECT id, subscription_until FROM participants WHERE role='buyer'")}
            for r in rows:
                r["subscription_until"] = subs.get(r["id"])
                r["subscription_ok"] = m.subscription_ok(m.participant(r["id"]))
        if role == "driver":
            from ..dispatch import profiles
            pr = profiles(m)
            for r in rows:
                r["profile"] = pr.get(r["id"])
        return rows

    @app.get("/api/people/{pid}")
    def person(pid: int, s=Depends(session)):
        d = views.person(m, pid)
        if not d:
            raise HTTPException(404)
        p = m.participant(pid)
        d["profile"]["code"] = p.get("farmer_code")
        d["profile"]["verified"] = bool(p.get("verified", 1))
        d["profile"]["subscription_until"] = p.get("subscription_until")
        if p["role"] == "driver":
            from ..dispatch import profiles
            d["truck"] = profiles(m).get(pid)
        d["tasks"] = [t for t in tasks_list() if t["person_id"] == pid]
        return d

    @app.get("/api/people/{pid}/sms")
    def thread(pid: int, s=Depends(session)):
        if not m.participant(pid):
            raise HTTPException(404)
        return views.conversation(m, pid)

    @app.post("/api/people/{pid}/sms")
    def send_sms(pid: int, body: SmsIn, s=Depends(session), _l=Depends(write_lock)):
        p = m.participant(pid)
        if not p:
            raise HTTPException(404)
        if body.as_person:
            if sim is None:
                raise HTTPException(400, "writing as the person is for simulation only")
            ch = m.s.sell_channel if p["role"] == "farmer" else m.s.buy_channel
            sim.held.add(pid)               # you are playing this person now: the simulation stops answering for them
            rt.gateway.inject(ch, p["phone"], body.text)
            m.poll(); m.tick(); op.tick(); m.pump_outbox()
        else:
            m.send(p["phone"], body.text.strip(), m.channel_for(p))
            m.pump_outbox()
            audit(s["username"], "sms_to_person", {"id": pid})
        return {"ok": True}

    @app.post("/api/people/{pid}/call")
    def call_person(pid: int, s=Depends(session)):
        """Ring this person from the relay phone: the laptop only asks, the phone dials and the operator talks on it."""
        p = m.participant(pid)
        if not p:
            raise HTTPException(404)
        if not p.get("phone"):
            raise HTTPException(400, "this person has no phone number")
        ch = m.channel_for(p)
        status = rt.gateway.call(ch, p["phone"])
        audit(s["username"], "call_person", {"id": pid, "status": status})
        return {"status": status, "phone": p["phone"], "name": p["name"], "channel": ch}

    @app.post("/api/people/{pid}/verify")
    def verify(pid: int, s=Depends(session), _l=Depends(write_lock)):
        m.verify_farmer(pid)
        for a in db.q("SELECT id FROM approvals WHERE status='pending' AND action='verify_farmer' AND params=?",
                      (json.dumps({"farmer_id": pid}, sort_keys=True),)):
            db.x("UPDATE approvals SET status='approved', resolved_at=?, resolved_by=? WHERE id=?", (m.nows(), s["username"], a["id"]))
        audit(s["username"], "verify_farmer", {"id": pid})
        return {"ok": True}

    @app.post("/api/people/{pid}/subscription")
    def subscription(pid: int, body: Months, s=Depends(session), _l=Depends(write_lock)):
        ctx["fresh"](s)
        p = m.participant(pid)
        if not p or p["role"] != "buyer":
            raise HTTPException(400, "subscriptions are for buyers")
        until = m.extend_subscription(pid, body.months)
        fee = rt.settings.billing.buyer_monthly_fee * body.months
        if fee > 0:
            ledger.post(m, "dure:fees", f"buyer:{pid}", fee, "subscription", None, f"{body.months} month(s)", s["username"])
        audit(s["username"], "subscription", {"id": pid, "months": body.months})
        return {"until": until}

    @app.post("/api/drivers/{pid}/profile")
    def driver_profile(pid: int, body: DriverProfile, s=Depends(session), _l=Depends(write_lock)):
        p = m.participant(pid)
        if not p or p["role"] != "driver":
            raise HTTPException(400, "not a driver")
        if any(d not in range(7) for d in body.days):
            raise HTTPException(400, "days are 0 (Monday) to 6 (Sunday)")
        db.x("INSERT OR REPLACE INTO driver_profiles(driver_id,truck,capacity_kg,routes,rate_per_kg,min_charge,days) "
             "VALUES(?,?,?,?,?,?,?)", (pid, body.truck, body.capacity_kg, json.dumps([r[:40] for r in body.routes]),
                                      body.rate_per_kg, body.min_charge, json.dumps(sorted(set(body.days)))))
        db.x("UPDATE participants SET capacity_kg=? WHERE id=?", (body.capacity_kg, pid))
        audit(s["username"], "driver_profile", {"id": pid})
        return {"ok": True}

    # ---------------------------------------------------------------- photos (coffee)
    @app.post("/api/lots/{code}/photo")
    def photo(code: str, body: Photo, s=Depends(session), _l=Depends(write_lock)):
        import re
        if not re.fullmatch(r"S-\d{4,5}", code):
            raise HTTPException(404)
        try:
            data = base64.b64decode(body.data.split(",", 1)[-1], validate=True)
            res = m.grade_photo(code, data, notify=True)
        except (ValueError, OSError) as e:
            raise HTTPException(400, str(e)[:160])
        audit(s["username"], "photo", {"lot": code, "result": res.get("kind")})
        m.pump_outbox()
        return res

    # ---------------------------------------------------------------- registry and brief
    @app.get("/api/registry/{tab}")
    def reg(tab: Literal["farmers", "trades", "signals", "villages", "market"], s=Depends(session)):
        return registry.table(m, tab)

    @app.get("/api/export/{tab}.csv")
    def export(tab: Literal["farmers", "trades", "signals", "villages", "market"], s=Depends(session)):
        rows = registry.table(m, tab)
        buf = io.StringIO()
        if rows:
            w = csv.writer(buf)
            w.writerow(list(rows[0].keys()))
            for r in rows:
                w.writerow([csv_safe(v) for v in r.values()])
        audit(s["username"], "export", {"tab": tab})
        return Response(buf.getvalue(), media_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="dure-{tab}.csv"'})

    @app.get("/api/export/registry.xlsx")
    def export_xlsx(s=Depends(session)):
        from .xlsx import workbook
        sheets = [(t.capitalize(), registry.table(m, t)) for t in ("market", "signals", "farmers", "trades")]
        audit(s["username"], "export", {"tab": "workbook"})
        return Response(workbook(sheets), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": 'attachment; filename="dure-registry.xlsx"'})

    @app.get("/api/brain")
    def brain_feed(s=Depends(session)):
        return op.conductor.feed()

    @app.get("/api/brief")
    def brief_(s=Depends(session)):
        return registry.brief(m)

    # cycle briefs: one A4 page per finished cycle, kept as written
    from . import cycle_brief

    def _llm():
        return rt.brain_llm if getattr(rt, "brain_llm", None) is not None and rt.brain_llm.available else None

    @app.get("/api/briefs")
    def briefs_(s=Depends(session)):
        with rt.lock:
            cycle_brief.ensure(m, _llm())
        return cycle_brief.index(m)

    @app.get("/api/briefs/{label}")
    def brief_one(label: str, s=Depends(session)):
        b = cycle_brief.stored(m, label[:20])
        if not b:
            raise HTTPException(404, "no brief for that cycle")
        return b

    @app.get("/api/briefs/{label}/pdf")
    def brief_pdf(label: str, inline: int = 0, s=Depends(session)):
        b = cycle_brief.stored(m, label[:20])
        if not b:
            raise HTTPException(404, "no brief for that cycle")
        name = "".join(ch for ch in b["label"] if ch.isalnum() or ch == "-")
        return Response(cycle_brief.pdf(b), media_type="application/pdf",
                        headers={"Content-Disposition": f'{"inline" if inline else "attachment"}; filename="Dure-brief-{name}.pdf"'})

    # ---------------------------------------------------------------- money, pricing
    @app.get("/api/money")
    def money_(s=Depends(session)):
        rows = db.q("SELECT l.*, (SELECT label FROM weeks w JOIN auctions a ON a.week_id=w.id WHERE a.id=l.auction_id) wk "
                    "FROM ledger l ORDER BY l.id DESC LIMIT 300")
        names = {f"{r['role']}:{r['id']}": r["name"] for r in db.q("SELECT id, role, name FROM participants")}
        for r in rows:
            r["from"] = names.get(r["credit"], r["credit"]); r["to"] = names.get(r["debit"], r["debit"])
            if r.get("ref") in names:                     # "buyer:103" on a fee line: say whose payment it came from
                r["ref"] = names[r["ref"]]
        return {"ledger": rows, "economics": ledger.economics(m), "live": ledger.live(m),
                "escrow": round(ledger.balance(m, "escrow"), 2), "fees": round(ledger.balance(m, "dure:fees"), 2)}

    @app.get("/api/pricing")
    def pricing(s=Depends(session)):
        from ..pricing import estimate
        return {"estimate": estimate(m), "reserve": m.reserve(), "reference": m.reference_price()}

    @app.get("/api/journal")
    def journal(s=Depends(session)):
        return db.q("SELECT * FROM decisions ORDER BY id DESC LIMIT 300")

    # ---------------------------------------------------------------- control: pause, network, speed, mode
    @app.post("/api/pause")
    def pause(body: dict, s=Depends(session), _l=Depends(write_lock)):
        on = bool(body.get("on"))
        db.set_flag("paused", on, m.nows())
        m.alert(("Market paused by " if on else "Market resumed by ") + s["username"], "critical" if on else "info")
        audit(s["username"], "pause", {"on": on})
        return {"paused": on}

    @app.get("/api/network")
    def network(s=Depends(session)):
        n = rt.settings.network
        return {"enabled": n.enabled, "weather": n.weather, "payments_host": n.payments_host,
                "allowed": sorted(net.allowed_hosts(rt.settings)), "log": net.log()[:60],
                "weather_error": db.flag("weather_error")}

    @app.post("/api/network")
    def set_network(body: NetworkIn, s=Depends(session), _l=Depends(write_lock)):
        ctx["fresh"](s)
        n = rt.settings.network
        n.enabled, n.weather, n.payments_host = body.enabled, body.weather, body.payments_host
        rt.settings.save(data_dir / "settings.json")
        net.configure(rt.settings)
        audit(s["username"], "network", {"enabled": n.enabled, "weather": n.weather, "payments_host": n.payments_host})
        return {"allowed": sorted(net.allowed_hosts(rt.settings))}

    @app.post("/api/sim/speed")
    def speed(body: Speed, s=Depends(session)):
        if sim is None:
            raise HTTPException(404, "not in simulation mode")
        state["speed"] = body.multiplier
        return {"speed": state["speed"]}


    # ---------------------------------------------------------------- model packs (upgrade the AI without reinstalling)
    from pathlib import Path as _P
    from ..ai import packs as _packs
    from ..app import model_dirs, coffee_model_paths, load_coffee_models
    user_models = model_dirs()[1] if os.environ.get("DURE_MODELS") else model_dirs()[0]
    state["pack_job"] = None

    def reload_models():
        """Switch to the installed models in every market of this program. The live market and the simulation run
        side by side (the simulation is prepared at start-up), so a pack installed on one screen must reach the other
        too; before 3.2.1 the other market kept the models it started with until Dure was restarted."""
        from ..app import load_small_ai
        hub = getattr(app.state, "hub", None)
        runtimes = [rt] + [r for r in (getattr(hub, "rts", {}) or {}).values() if r is not None and r is not rt]
        for r in runtimes:
            cm, g = load_coffee_models(r.settings)
            sa = load_small_ai(r.settings)
            with r.lock:
                r.market.reader.coffee_model, r.market.grader = cm, g
                r.market.small_ai = sa
                if cm:
                    r.reader_llm = cm.llm

    @app.get("/api/packs")
    def packs_(s=Depends(session)):
        user_models.mkdir(parents=True, exist_ok=True)
        act = coffee_model_paths(rt.settings)
        sa = getattr(m, "small_ai", None)
        active = {k: {"pack": v["pack"], "file": _P(v["path"]).name if v["path"] else None} for k, v in act.items()}
        active["small_ai"] = {"file": _P(sa.model_path).name if sa is not None and getattr(sa, "model_path", "") else None}
        return {"folder": str(user_models), "installed": _packs.installed(*model_dirs()), "files": _packs.found_files(user_models),
                "active": active,
                "chosen": rt.settings.ai.pack, "job": state["pack_job"]}

    @app.post("/api/packs/upload")
    async def pack_upload(request: Request, s=Depends(session)):
        """The operator chooses a .durepack file in Dure; it is streamed into the models folder (nothing is installed
        until its signature, fingerprints and checks pass). Administrator only."""
        if (db.one("SELECT role FROM users WHERE id=?", (s["user_id"],)) or {}).get("role") != "admin":
            raise HTTPException(403, "only the administrator can add AI models")
        ctx["fresh"](s)
        import re as _re
        name = request.headers.get("x-filename", "")
        if not _re.fullmatch(r"[\w.-]{1,120}\.durepack", name):
            raise HTTPException(400, "choose a .durepack file")
        size = int(request.headers.get("content-length") or 0)
        if size <= 0 or size > _packs.MAX_PACK:
            raise HTTPException(413, "the file is empty or too large for a model pack")
        if state["pack_job"] and state["pack_job"].get("status") == "running":
            raise HTTPException(409, "an install is already running")
        user_models.mkdir(parents=True, exist_ok=True)
        dest, part = user_models / name, user_models / (name + ".upload")
        import asyncio as _aio

        async def retry(fn):
            # Windows: an antivirus scan holds a freshly written file for a few seconds (PermissionError); wait it out
            for wait in (0.5, 1, 2, 4, 8, 0):
                try:
                    return fn()
                except PermissionError:
                    if not wait:
                        raise
                    await _aio.sleep(wait)

        async def drop():
            try:
                await retry(lambda: part.unlink(missing_ok=True))
            except OSError:
                pass                                      # a leftover .upload is overwritten by the next try
        got = 0
        try:
            with open(part, "wb") as out:
                async for chunk in request.stream():
                    got += len(chunk)
                    if got > _packs.MAX_PACK:
                        raise HTTPException(413, "too large for a model pack")
                    out.write(chunk)
            if got != size:
                raise HTTPException(400, "the upload was cut off; try again")
            _packs.read_manifest(part)                    # refuse anything that is not a well-formed pack before keeping it
            await retry(lambda: part.replace(dest))
        except _packs.PackError as e:
            await drop()
            raise HTTPException(400, str(e))
        except HTTPException:
            await drop()
            raise
        except PermissionError:
            await drop()
            raise HTTPException(409, "Windows kept the file busy (often a virus scan of the new file). Wait a minute and choose it again.")
        except Exception:
            await drop()
            raise HTTPException(400, "not a Dure model pack")
        audit(s["username"], "model_pack_uploaded", {"file": name, "bytes": got})
        return {"ok": True, "file": name}

    @app.post("/api/packs/install")
    def pack_install(body: PackFile, s=Depends(session)):
        ctx["fresh"](s)
        f = user_models / body.file
        if f.parent.resolve() != user_models.resolve() or not f.is_file() or f.is_symlink():
            raise HTTPException(400, "put the .durepack file in the models folder first")
        if state["pack_job"] and state["pack_job"].get("status") == "running":
            raise HTTPException(409, "an install is already running")
        state["pack_job"] = {"file": body.file, "status": "running", "step": "checking the signature"}
        user = s["username"]

        def work():
            job = state["pack_job"]
            try:
                man, folder = _packs.unpack(f, user_models)
                job["step"] = "testing the new models on the pack's own checks"
                res = _packs.self_test(man, folder)
                job["result"] = res
                if not res.get("ok"):
                    import shutil
                    shutil.rmtree(folder, ignore_errors=True)
                    job.update(status="failed", step="the new models did not pass their checks; nothing was changed")
                    return
                rt.settings.ai.pack = man["pack"]
                rt.settings.save(data_dir / "settings.json")
                reload_models()
                f.unlink(missing_ok=True)                 # unpacked and checked: the 2 GB copy is no longer needed
                job.update(status="done", step=f"now using {man['pack']}", pack=man["pack"])
                audit(user, "model_pack_installed", {"pack": man["pack"], "checks": res})
                m.alert(f"AI models updated to {man['pack']} by {user}.", "info")
            except Exception as e:
                job.update(status="failed", step=str(e)[:200])
        threading.Thread(target=work, daemon=True).start()
        return {"started": True}

    @app.post("/api/packs/use")
    def pack_use(body: PackName, s=Depends(session)):
        ctx["fresh"](s)
        names = {p["pack"] for p in _packs.installed(*model_dirs())}
        if body.pack and body.pack not in names:
            raise HTTPException(400, "pack not installed")
        rt.settings.ai.pack = body.pack
        rt.settings.save(data_dir / "settings.json")
        reload_models()
        audit(s["username"], "model_pack_used", {"pack": body.pack or "newest"})
        return {"ok": True}

    # ---------------------------------------------------------------- Dure Test Phone (simulation only, over USB)
    import hmac as _hmac

    def phone_auth(request: Request):
        tp = rt.settings.testphone or {}
        if sim is None:
            raise HTTPException(404, "the test phone works in simulation mode only")
        tok = request.headers.get("x-dure-token", "")
        if not tp.get("token") or len(tp["token"]) < 32 or not _hmac.compare_digest(tok, tp["token"]):
            raise HTTPException(401, "test phone not paired")
        tp_seen["at"] = time.time()
        return True

    def persona(pid: int) -> dict:
        p = m.participant(pid)
        if not p or p["role"] not in ("farmer", "buyer", "driver"):
            raise HTTPException(404, "no such person")
        return p

    @app.get("/api/testphone/people")
    def tp_people(_a=Depends(phone_auth)):
        return [{"id": p["id"], "name": p["name"], "role": p["role"], "phone": p["phone"], "village": p["pickup_point"]}
                for p in db.q("SELECT * FROM participants WHERE role IN ('farmer','buyer','driver') AND active=1 ORDER BY role DESC, name")]

    @app.get("/api/testphone/thread")
    def tp_thread(pid: int, _a=Depends(phone_auth)):
        p = persona(pid)
        rows = db.q("SELECT id, direction, text, status, created_at FROM messages WHERE phone=? AND status NOT IN ('rate_limited') "
                    "ORDER BY id DESC LIMIT 200", (p["phone"],))
        return {"now": m.nows(), "line": "sell" if p["role"] == "farmer" else "buy", "messages": list(reversed(rows))}

    def pin_for(p):
        for x in getattr(sim, "people", []):
            if x.pid == p["id"]:
                return x.traits.get("pin")
        return None

    @app.post("/api/testphone/hold")
    def tp_hold(body: TpHold, _a=Depends(phone_auth), _l=Depends(write_lock)):
        """The phone now plays this person: the simulator stops answering for them."""
        persona(body.pid)
        sim.held = {body.pid}
        tp_seen["at"] = time.time(); tp_seen["pid"] = body.pid
        return {"ok": True}

    tp_seen = {"at": 0.0, "pid": None}

    @app.get("/api/testphone/status")
    def tp_status(s=Depends(session)):
        tp = rt.settings.testphone or {}
        p = m.participant(tp_seen["pid"]) if tp_seen["pid"] else None
        return {"available": sim is not None, "paired": bool(tp.get("token")),
                "seen_seconds": round(time.time() - tp_seen["at"]) if tp_seen["at"] else None,
                "playing": p["name"] if p else None}

    @app.post("/api/testphone/pair")
    def tp_pair(s=Depends(session)):
        if sim is None:
            raise HTTPException(400, "the test phone works in simulation mode only")
        if (db.one("SELECT role FROM users WHERE id=?", (s["user_id"],)) or {}).get("role") != "admin":
            raise HTTPException(403, "only an administrator can pair a phone")
        from ..pair import pair_testphone
        try:
            r = pair_testphone(data_dir, port, rt.settings)
        except SystemExit as e:
            raise HTTPException(400, str(e))
        audit(s["username"], "pair_testphone", r)
        if not tp_seen.get("link"):
            from ..pair import reverse

            def keep_link(serial=r["serial"]):
                while True:
                    time.sleep(15)
                    reverse(serial, port)
            tp_seen["link"] = True
            threading.Thread(target=keep_link, daemon=True).start()
        return {"ok": True}

    @app.post("/api/testphone/send")
    def tp_send(body: TpSend, _a=Depends(phone_auth), _l=Depends(write_lock)):
        p = persona(body.pid)
        text = body.text.strip()
        pin = pin_for(p)
        if p["role"] in ("buyer", "driver") and pin and "#" not in text:
            text += f" #{pin}"          # the virtual buyer's or driver's PIN, so binding commands work from the test phone
        rt.gateway.inject(m.s.sell_channel if p["role"] == "farmer" else m.s.buy_channel, p["phone"], text)
        m.poll(); m.tick(); op.tick(); m.pump_outbox()
        return {"ok": True}

    @app.post("/api/testphone/photo")
    def tp_photo(body: TpPhoto, _a=Depends(phone_auth), _l=Depends(write_lock)):
        p = persona(body.pid)
        try:
            data = base64.b64decode(body.data, validate=True)
        except ValueError:
            raise HTTPException(400, "bad photo")
        m.handle_photo(m.s.sell_channel, p["phone"], data)
        m.pump_outbox()
        return {"ok": True}

    @app.post("/api/theme")
    def set_theme(body: Theme, s=Depends(session)):
        db.set_flag("theme", body.theme, m.nows())
        return {"ok": True}

    # ---------------------------------------------------------------- auction plan review (Wed evening to Thu morning)
    @app.get("/api/deals/{deal_id}/plan")
    def plan_get(deal_id: int, s=Depends(session)):
        if not db.one("SELECT id FROM auctions WHERE id=?", (deal_id,)):
            raise HTTPException(404)
        return m.plan_view(deal_id)

    @app.post("/api/deals/{deal_id}/plan")
    def plan_set(deal_id: int, body: PlanEdit, s=Depends(session), _l=Depends(write_lock)):
        try:
            v = m.edit_plan(deal_id, body.targets, body.starts, s["username"], body.reset)
        except ValueError as e:
            raise HTTPException(400, str(e))
        audit(s["username"], "edit_auction_plan", {"deal": deal_id, "targets": body.targets, "starts": body.starts, "reset": body.reset})
        return v

    @app.post("/api/deals/{deal_id}/plan/approve")
    def plan_approve(deal_id: int, s=Depends(session), _l=Depends(write_lock)):
        ctx["fresh"](s)
        au = db.one("SELECT * FROM auctions WHERE id=?", (deal_id,))
        if not au or au["status"] != "planned":
            raise HTTPException(400, "this plan can no longer be approved")
        m.approve_plan(deal_id, s["username"])
        for a in db.q("SELECT id FROM approvals WHERE status='pending' AND action='approve_auction_plan' AND params=?",
                      (json.dumps({"auction_id": deal_id}, sort_keys=True),)):
            db.x("UPDATE approvals SET status='approved', resolved_at=?, resolved_by=? WHERE id=?", (m.nows(), s["username"], a["id"]))
        audit(s["username"], "approve_auction_plan", {"deal": deal_id})
        return {"ok": True}

    @app.get("/api/mode")
    def mode_get():
        return {"mode": "sim" if sim is not None else "live"}
