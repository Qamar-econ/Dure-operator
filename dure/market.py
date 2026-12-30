"""The market engine: intake, auctions, seller votes, inspection, settlement, reputation.

The engine carries out mechanics and deadlines. Judgement calls (when to open the auction,
whether to postpone, express auctions, accepting low prices) are made by the Operator, which
calls into this class only after its guardrails pass.
"""
from __future__ import annotations

import json
import re
import statistics
from datetime import datetime, timedelta

from .clock import Clock, at, iso, parse, week_anchor
from .config import Settings
from .db import DB
from .sms.gateway import Gateway
from .sms.text import split, to_gsm
from .ai.reader import Reader, Intent, _lot
from . import messages
from .security import (sanitize_sms, split_pin, redact, verify_secret, hash_secret, new_pin, new_code,
                       valid_phone)

GRADES = ("A", "B", "C")
# Commands that move money or goods: a business participant must add '#PIN'.
PIN_INTENTS = {"buyer": {"bid", "confirm"},
               "driver": {"tbid", "accept", "picked", "missing", "delivered", "paid"},
               "inspector": {"inspect"}}
COMMANDS = ("yes", "no", "ok", "cancel", "status", "price", "edit", "dispute", "help", "reg",
            "register", "sell", "bid", "demand", "confirm", "accept", "picked", "delivered", "paid",
            "missing", "inspect", "received", "not")


CURRENCY = ["$"]          # set from the market's settings when the Market is created. One value for the whole
                          # program: fine while every market is coffee in US dollars; per-market when crops are added


def money(v: float) -> str:
    c = CURRENCY[0]
    if c == "$":
        return f"${v:,.0f}" if v >= 1000 else f"${v:,.2f}"
    return f"{c}{v:,.0f}" if v >= 100 else f"{c}{v:,.2f}"


class Market:
    def __init__(self, db: DB, settings: Settings, clock: Clock, gateway: Gateway, reader: Reader):
        self.db, self.s, self.clock, self.gw, self.reader = db, settings, clock, gateway, reader
        self.operator = None          # set by Operator
        self.grader = None            # coffee photo grader, set by build() when the model is loaded
        self.photo_dir = None
        CURRENCY[0] = settings.currency
        self._sent_this_minute: tuple[str, int] = ("", 0)
        from .talk import Talk
        from .ai.understand import Understander
        self.talk = Talk(self)
        # the Small AI (Llama 3.2 3B, loaded by app.build) reads meaning; without it the intent model does
        self.small_ai = None
        self.verifier = None          # dure/ai/verify.py: second check on grounded answers
        self.drafts: list[dict] = []  # operator drafts waiting for the Small AI (write_drafts, outside the lock)
        self.understander = Understander(lambda: self.small_ai)
        self.understander.tetum = "tet" in settings.languages

    # ------------------------------------------------------------------ basics
    @property
    def now(self) -> datetime:
        return self.clock.now()

    def nows(self) -> str:
        return iso(self.now)

    def journal_note(self, text: str, source: str = "operator") -> None:
        """A line in Dure's journal for something the operator decided outside the policies (e.g. a plan)."""
        self.db.x("INSERT INTO decisions(created_at,source,mode,action,params,reason,verdict,executed) VALUES(?,?,?,?,?,?,?,?)",
                  (self.nows(), source, "acted", "plan_cycles", "{}", text, "act", 1))

    def alert(self, text: str, level: str = "warn") -> None:
        # the same unread alert within the hour is not repeated (a phone that stays unplugged, a loop error every 20 s)
        if self.db.val("SELECT 1 FROM alerts WHERE text=? AND seen=0 AND created_at>=?",
                       (text, iso(self.now - timedelta(hours=1)))):
            return
        self.db.x("INSERT INTO alerts(created_at,level,text) VALUES(?,?,?)", (self.nows(), level, text))

    def participant(self, pid: int) -> dict | None:
        return self.db.one("SELECT * FROM participants WHERE id=?", (pid,))

    def by_phone(self, phone: str) -> dict | None:
        return self.db.one("SELECT * FROM participants WHERE phone=? AND active=1", (phone,))

    def add_participant(self, role: str, name: str, phone: str, pickup_point: str | None = None,
                        capacity_kg: float | None = None, reputation: float = 50.0, verified: bool = True) -> int:
        if role not in ("farmer", "buyer", "driver", "inspector"):
            raise ValueError("unknown role")
        if not valid_phone(phone):
            raise ValueError("phone must be digits with country code, e.g. +260971234567")
        code = self.new_farmer_code() if role == "farmer" else None
        return self.db.x(
            "INSERT INTO participants(role,name,phone,pickup_point,capacity_kg,reputation,created_at,farmer_code,crops,verified) "
            "VALUES(?,?,?,?,?,?,?,?,?,?)", (role, name[:60], phone, (pickup_point or None) and pickup_point[:40],
                                            capacity_kg, reputation, self.nows(), code,
                                            self.s.crop if role == "farmer" else None, int(verified)))

    def new_farmer_code(self) -> str:
        """A personal selling code (D-1234): a farmer can sell from any phone by starting the text with it."""
        import secrets
        while True:
            c = f"D-{secrets.randbelow(9000) + 1000}"
            if not self.db.val("SELECT 1 FROM participants WHERE farmer_code=?", (c,)):
                return c

    def by_code(self, text: str) -> dict | None:
        import re as _re
        m = _re.match(r"\s*d-?(\d{4})\b", text, _re.I)
        if not m:
            return None
        return self.db.one("SELECT * FROM participants WHERE farmer_code=? AND role='farmer' AND active=1",
                           (f"D-{m.group(1)}",))

    def verify_farmer(self, pid: int) -> None:
        p = self.participant(pid)
        if not p or p["role"] != "farmer" or p["verified"]:
            return
        self.db.x("UPDATE participants SET verified=1 WHERE id=?", (pid,))
        self.welcome_farmer(pid)

    def welcome_farmer(self, pid: int) -> None:
        """The registration text with the farmer's selling code (after an SMS sign-up is checked, or when the
        operator registers a farmer on the dashboard)."""
        p = self.participant(pid)
        if not p or p["role"] != "farmer" or not p.get("farmer_code"):
            return
        self.send_to(pid, f"You are registered with Dure. Your code is {p['farmer_code']}. To sell, text e.g. "
                          f"'{self.s.example_offer}'. From another phone, start with your code: "
                          f"'{p['farmer_code'].replace('-', '')} {self.s.example_offer}'.")

    def subscription_ok(self, p: dict) -> bool:
        b = self.s.billing
        if p["role"] != "buyer" or b.buyer_monthly_fee <= 0:
            return True
        until = parse(p["subscription_until"]) if p.get("subscription_until") else None
        return bool(until and self.now <= until + timedelta(days=b.fee_grace_days))

    def extend_subscription(self, pid: int, months: int = 1) -> str:
        p = self.participant(pid)
        start = max(self.now, parse(p["subscription_until"])) if p.get("subscription_until") else self.now
        until = start + timedelta(days=30 * months)
        self.db.x("UPDATE participants SET subscription_until=? WHERE id=?", (iso(until), pid))
        return iso(until)

    def issue_pin(self, pid: int, iterations: int | None = None) -> str:
        """Create a new PIN for a buyer, driver or inspector. Shown once to the operator; only a hash is kept."""
        pin = new_pin(6)
        self.db.x("UPDATE participants SET pin_hash=?, pin_failures=0, locked_until=NULL WHERE id=?", (hash_secret(pin, iterations) if iterations else hash_secret(pin), pid))
        return pin

    def check_pin(self, p: dict, pin: str | None) -> str:
        """'ok', 'locked' or 'bad'. Too many wrong PINs lock the participant for 24 hours."""
        if p.get("locked_until") and parse(p["locked_until"]) > self.now:
            return "locked"
        if pin and verify_secret(pin, p.get("pin_hash")):
            self.db.x("UPDATE participants SET pin_failures=0 WHERE id=?", (p["id"],))
            return "ok"
        fails = (p.get("pin_failures") or 0) + 1
        if fails >= self.s.security.pin_max_failures:
            self.db.x("UPDATE participants SET pin_failures=0, locked_until=? WHERE id=?",
                      (iso(self.now + timedelta(hours=24)), p["id"]))
            self.alert(f"{p['role'].title()} {p['name']} locked for 24 h after {fails} wrong PINs. "
                       f"Someone may be impersonating this number.", "critical")
            return "locked"
        self.db.x("UPDATE participants SET pin_failures=? WHERE id=?", (fails, p["id"]))
        return "bad"

    def channel_for(self, p: dict | None) -> str:
        return self.s.sell_channel if (p is None or p["role"] == "farmer") else self.s.buy_channel

    def send(self, phone: str, text: str, channel: str | None = None) -> None:
        if channel is None:
            channel = self.channel_for(self.by_phone(phone))
        # One message: the relay phone sends long texts as a single joined SMS (up to 4 parts), so people
        # read it as one message instead of "1/2" fragments.
        # A very long text (a driver's pickup list) becomes several such messages, split between lines.
        chunks, cur = [], ""
        for line in to_gsm(text).strip().split("\n"):
            while len(line) > 600:                  # split between words, never inside one
                cut = line.rfind(" ", 0, 600)
                cut = cut if cut > 400 else 600
                chunks.append(line[:cut].rstrip()); line = line[cut:].lstrip()
            if cur and len(cur) + 1 + len(line) > 600:
                chunks.append(cur); cur = line
            else:
                cur = f"{cur}\n{line}" if cur else line
        if cur:
            chunks.append(cur)
        for c in chunks:
            self.db.x("INSERT INTO messages(direction,channel,phone,text,status,created_at) "
                      "VALUES('out',?,?,?,'queued',?)", (channel, phone, c, self.nows()))

    def lang_of(self, who) -> str:
        p = who if isinstance(who, dict) else (self.participant(who) if isinstance(who, int) else self.by_phone(who))
        lang = (p or {}).get("lang")
        if lang in self.s.languages:
            return lang
        return self.s.languages[0] if (p or {}).get("role", "farmer") == "farmer" and len(self.s.languages) == 1 else "en"

    def english_only(self, it):
        """While the market runs in English only (settings.languages), a message the reader recognised as Tetum is not
        acted on: the sender is asked to write in English. Tetum support stays in the reader for when it is switched on."""
        if it.fields.get("lang") == "tet" and "tet" not in self.s.languages:
            return Intent("other_language", {}, 1.0, it.parser)
        return it

    def tr(self, who, key: str, **kw) -> str:
        """A farmer-facing text in that farmer's language. A lot is named the way a farmer thinks of it
        ("your 40 kg of grade B coffee"), never by its code."""
        kw.setdefault("crop", self.s.crop)
        kw.setdefault("example", self.s.example_offer)
        if "code" in kw and "lot" not in kw:
            l = self.lot(kw["code"]) if isinstance(kw["code"], str) else None
            kw["lot"] = self.talk.describe(l) if l else "your coffee"
        return messages.text(self.lang_of(who), key, **kw)

    def send_to(self, pid: int, text: str) -> None:
        p = self.participant(pid)
        if p:
            self.send(p["phone"], text, self.channel_for(p))

    SEND_TRIES = 6           # one try, then retries after 1, 2, 4, 8 and 16 minutes (about half an hour in all)

    def pump_outbox(self) -> int:
        """Send queued texts, respecting a per-minute rate limit to avoid carrier blocks. A phone that is unplugged
        or off does not use up a text's tries: its texts wait until it is back. A send that fails is retried with a
        growing pause; after the last try the operator is told which text did not go out."""
        minute = self.nows()
        used = self._sent_this_minute[1] if self._sent_this_minute[0] == minute else 0
        room = max(0, self.s.guardrails.max_sms_per_minute - used)
        try:
            st = self.gw.status() or {}
        except Exception:
            st = {}
        down = {ch for ch, v in st.items() if isinstance(v, dict) and v.get("connected") is False}
        rows = self.db.q("SELECT * FROM messages WHERE direction='out' AND status IN ('queued','retry') "
                         "AND (next_at IS NULL OR next_at<=?) ORDER BY id LIMIT ?", (minute, room + 50))
        fails, sent, broken = 0, 0, set(down)
        for m in rows:
            if sent >= room:
                break
            if m["channel"] in broken:
                continue                                  # the phone is not there: try again when it is
            try:
                ok = self.gw.send(m["channel"], m["phone"], m["text"])
            except Exception:
                ok = False
            sent += 1
            attempts = m["attempts"] + 1
            if ok:
                self.db.x("UPDATE messages SET status='sent', attempts=?, next_at=NULL WHERE id=?", (attempts, m["id"]))
                continue
            fails += 1
            broken.add(m["channel"])                      # one failure: leave this phone's other texts for later
            if attempts >= self.SEND_TRIES:
                self.db.x("UPDATE messages SET status='failed', attempts=? WHERE id=?", (attempts, m["id"]))
                who = self.by_phone(m["phone"])
                self.alert(f"An SMS to {who['name'] if who else m['phone']} could not be sent after {attempts} tries: "
                           f"\u201c{m['text'][:80]}\u201d. Check the {m['channel']} phone, then send it again from their page.")
            else:
                nxt = self.now + timedelta(minutes=2 ** (attempts - 1))
                self.db.x("UPDATE messages SET status='retry', attempts=?, next_at=? WHERE id=?", (attempts, iso(nxt), m["id"]))
        for ch in down:
            waiting = self.db.val("SELECT COUNT(*) FROM messages WHERE direction='out' AND channel=? AND status IN "
                                  "('queued','retry') AND created_at<=?", (ch, iso(self.now - timedelta(minutes=10))))
            if waiting:
                self.alert(f"The {ch} phone is not connected: {waiting} SMS waiting. Check its USB cable and the Dure "
                           f"Relay app.", "critical")
        if fails >= 3:
            self.alert(f"{fails} SMS failed to send in one batch. Check the phones and carrier limits.")
        self._sent_this_minute = (minute, used + sent)
        return sent

    def poll(self) -> int:
        # The phones keep 30 days of SMS. Where we stopped reading is saved in the database, so a
        # restart or power cut never feeds old messages (an old YES or BID) through again.
        cursor = getattr(self.gw, "last_id", None)
        if cursor is not None:
            saved = self.db.flag("relay_cursor", {}) or {}
            for ch in cursor:
                cursor[ch] = max(cursor[ch], int(saved.get(ch, 0)))
        n = 0
        done = dict(self.db.flag("relay_cursor", {}) or {})
        for m in self.gw.receive():
            if getattr(m, "photo", None):
                self.handle_photo(m.channel, m.phone, m.photo)
                if m.text.strip():
                    self.handle_inbound(m.channel, m.phone, m.text)
            else:
                self.handle_inbound(m.channel, m.phone, m.text)
            if m.rid is not None:            # saved after every message, so a crash replays nothing
                done[m.channel] = max(int(done.get(m.channel, 0)), m.rid)
                self.db.set_flag("relay_cursor", done, self.nows())
            n += 1
        return n

    # ------------------------------------------------------------------ weeks
    def times(self, w: dict) -> dict:
        if w.get("times"):                           # a planned cycle carries its own step times
            o = json.loads(w["times"]) if isinstance(w["times"], str) else w["times"]
            t = {k: parse(v) for k, v in o.items()}
            p = t["pickup"]
            t["pickup"] = p.replace(hour=0, minute=0)
            return t
        a = parse(w["anchor"])
        sc = self.s.schedule
        return {"intake_open": at(a, sc.intake_open), "intake_close": at(a, sc.intake_close),
                "bidding_open": at(a, sc.bidding_open), "round1_close": at(a, sc.round1_close), "round2_close": at(a, sc.round2_close),
                "vote_close": at(a, sc.vote_close), "tender_close": at(a, sc.tender_close),
                "pickup": a + timedelta(days=sc.pickup_day)}

    def planning(self) -> bool:
        """True once the operator plans cycles; before that the market runs a cycle every week by itself."""
        return self.db.flag("planning", "auto") == "planned"

    def active_cycles(self) -> list[dict]:
        """Cycles that have started and are not finished, oldest first."""
        if not self.planning():
            return [self.week()]
        now = self.nows()
        rows = self.db.q("SELECT * FROM weeks WHERE anchor<=? AND phase NOT IN ('closed','cancelled','postponed','idle') "
                         "ORDER BY anchor, id", (now,))
        for r in rows:
            if r["phase"] == "planned":
                self.set_phase(r["id"], "pre")
                r["phase"] = "pre"
        return rows

    def week(self) -> dict:
        """The current market cycle. With planning on, the newest cycle that has started (or, between cycles, the
        last one, so offers wait for the next); otherwise this calendar week, created at intake open on Monday."""
        if self.planning():
            rows = self.db.q("SELECT * FROM weeks WHERE anchor<=? AND phase NOT IN ('cancelled','draft') "
                             "ORDER BY anchor DESC, id DESC LIMIT 1", (self.nows(),))
            if rows:
                w = rows[0]
                if w["phase"] == "planned":
                    self.set_phase(w["id"], "pre")
                    w["phase"] = "pre"
                return w
            # nothing planned yet: a quiet placeholder so offers made now have a home (they roll into the first cycle)
            wid = self.db.x("INSERT INTO weeks(label,anchor,phase) VALUES(?,?,'idle')", (f"W{self.now.isocalendar()[1]:02d}", self.nows()))
            return self.db.one("SELECT * FROM weeks WHERE id=?", (wid,))
        a = week_anchor(self.now)
        w = self.db.one("SELECT * FROM weeks WHERE anchor=?", (iso(a),))
        if w:
            return w
        label = f"W{a.isocalendar()[1]:02d}"
        wid = self.db.x("INSERT INTO weeks(label,anchor,phase) VALUES(?,?,'pre')", (label, iso(a)))
        return self.db.one("SELECT * FROM weeks WHERE id=?", (wid,))

    def set_phase(self, wid: int, phase: str) -> None:
        self.db.x("UPDATE weeks SET phase=? WHERE id=?", (phase, wid))

    def open_intake(self, w: dict) -> None:
        # Offers made before this cycle opened (or in a postponed cycle) were never auctioned: they join this pool.
        # Coffee that went to auction and did not sell is not carried over: it is the farmer's again, and they offer
        # it anew if they want buyers to bid on it in this cycle.
        rolled = self.db.q("SELECT * FROM lots WHERE status='offered' AND auction_id IS NULL AND week_id<>?", (w["id"],))
        for l in rolled:
            self.db.x("UPDATE lots SET week_id=?, updated_at=? WHERE id=?", (w["id"], self.nows(), l["id"]))
        self.set_phase(w["id"], "intake")
        ref = self.reference_price()
        close = self.times(w)["intake_close"]
        ranges = ""
        try:
            from .pricing import estimate
            est = estimate(self).get("grades", {})
            if all(g in est for g in GRADES):
                ranges = ("\n\nThis week's guide price per kg:\n" + "\n".join(
                    f"Grade {g}: {money(est[g]['low'])}-{money(est[g]['high'])}" for g in GRADES) +
                          "\nThe auction sets the real price.")
        except Exception:
            ranges = ""
        from .planning import grows
        # a close more than six days away is named with its date: "Mon 18:00" would read as this coming Monday
        close_txt = f"{close:%a %d %b %H:%M}" if (close - self.now).days >= 6 else f"{close:%a %H:%M}"
        for f in self.db.q("SELECT * FROM participants WHERE role='farmer' AND active=1"):
            if self.suspended(f) or not grows(self, f, w.get("crop")):
                continue
            ref_txt = ranges or (self.tr(f, "open_ref", p=money(ref)) if ref else "")
            self.send(f["phone"], self.tr(f, "open", week=w["label"], close=close_txt, ref=ref_txt),
                      self.s.sell_channel)
        self.demand_survey(w)

    # ------------------------------------------------------------------ prices and risk
    def reference_price(self) -> float | None:
        r = self.db.one("SELECT price FROM market_prices ORDER BY date DESC, id DESC LIMIT 1")
        return r["price"] if r else None

    def reference_age_days(self) -> int | None:
        r = self.db.one("SELECT date FROM market_prices ORDER BY date DESC, id DESC LIMIT 1")
        if not r:
            return None
        return (self.now.date() - datetime.strptime(r["date"][:10], "%Y-%m-%d").date()).days

    def grade_weights(self) -> dict:
        return self.db.flag("grade_weights") or dict(self.s.grades.cold_start_weights)

    def reserve(self) -> dict:
        ref = self.reference_price()
        g = self.s.guardrails
        res = {}
        if ref:
            haul = 0.0 if self.s.billing.freight_paid_by == "buyer" else g.haul_cost_per_kg
            for gr in GRADES:
                res[gr] = round(ref * self.s.grades.reserve_factor[gr] - haul, 2)
        past = [r["price"] for r in self.db.q(
            "SELECT a.price FROM allocations a JOIN auctions u ON u.id=a.auction_id "
            "WHERE a.book='grade-B' AND a.dropped=0 ORDER BY a.id DESC LIMIT 4")]
        if past:
            floor_b = statistics.median(past)
            w = self.grade_weights()
            for gr in GRADES:
                res[gr] = max(res.get(gr, 0), round(floor_b * w[gr] / w["B"] * 0.9, 2))
        from .pricing import estimate
        est = estimate(self).get("grades", {})
        for gr, e in est.items():
            # a reserve above what the market is expected to pay would hold every fair auction: keep it a little
            # under the baseline, which already reflects this week's supply and demand
            if gr in res and e.get("price"):
                res[gr] = min(res[gr], round(e["price"] * 0.97, 2))
        if self.s.ai.price_model:
            # the fair-price estimate's lower bound, once it rests on at least three past results for the grade
            for gr, e in est.items():
                if e["history"] >= 3:
                    res[gr] = max(res.get(gr, 0), min(e["low"], round(e["price"] * 0.97, 2)))
        return res

    def update_risk(self) -> None:
        rain = bool(self.db.flag("rain_forecast", False))
        now, upd = self.now, []
        for l in self.db.q("SELECT l.id, l.dryness, l.created_at, l.risk, p.strikes FROM lots l JOIN participants p "
                           "ON p.id=l.farmer_id WHERE l.status IN ('offered','in_auction','priced','yes')"):
            base = {"dry": 10, "not_dry": 45, "unknown": 25}.get(l["dryness"], 25)
            age = (now - parse(l["created_at"])).total_seconds() / 86400
            risk = float(round(min(100, base + 3 * age + (25 if rain else 0) + 10 * (l["strikes"] or 0))))   # whole points
            if risk != l["risk"]:
                upd.append((risk, l["id"]))
        self.db.many("UPDATE lots SET risk=? WHERE id=?", upd)        # one batch per tick, only the lots that changed

    def suspended(self, p: dict) -> bool:
        return bool(p.get("suspended_until")) and parse(p["suspended_until"]) > self.now

    # ------------------------------------------------------------------ reputation
    def rep(self, pid: int, kind: str, delta: float, note: str = "") -> None:
        self.db.x("INSERT INTO reputation_events(participant_id,kind,delta,note,created_at) VALUES(?,?,?,?,?)",
                  (pid, kind, delta, note, self.nows()))
        self.db.x("UPDATE participants SET reputation=MAX(0,MIN(100,reputation+?)) WHERE id=?", (delta, pid))

    def apply_quality_penalty(self, lot_code: str) -> None:
        l = self.lot(lot_code)
        f = self.participant(l["farmer_id"])
        strikes = (f["strikes"] or 0) + 1
        days = 7 * 2 ** (strikes - 1)
        until = self.now + timedelta(days=days)
        self.db.x("UPDATE participants SET strikes=?, suspended_until=? WHERE id=?", (strikes, iso(until), f["id"]))
        self.rep(f["id"], "quality_mismatch", -8, lot_code)
        lw = self.talk.describe(self.lot(lot_code)) if self.lot(lot_code) else "your coffee"
        self.send_to(f["id"], f"At the check, {lw} did not match the quality you reported. Warning {strikes}: "
                              f"you can sell again from {until:%d %b}. Good deliveries reduce warnings.")

    def retest(self, code: str, moisture: float, foreign: float, splits: float) -> str:
        """Second measurement of the sealed sample after an approved dispute. The re-test decides."""
        l = self.lot(code)
        d = self.db.one("SELECT * FROM disputes WHERE lot_id=? AND status='retest_ordered' ORDER BY id DESC LIMIT 1",
                        (l["id"],)) if l else None
        if not d:
            return f"{code}: no re-test was ordered."
        first = self.db.one("SELECT * FROM inspections WHERE lot_id=? ORDER BY id LIMIT 1", (l["id"],))
        kg = first["weight_kg"]
        grade = self.grade_of(moisture, foreign, splits)
        self.db.x("INSERT INTO inspections(lot_id,inspector_id,weight_kg,moisture,foreign_pct,splits_pct,grade,sample_code,"
                  "buyer_id,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                  (l["id"], None, kg, moisture, foreign, splits, grade, (first["sample_code"] or "") + "-R",
                   first["buyer_id"], self.nows()))
        old_grade = first["grade"]
        msg = f"{code} re-test: grade {grade or 'rejected'} (first test {old_grade or 'rejected'})."
        st = self.db.one("SELECT * FROM settlements WHERE lot_id=?", (l["id"],))
        if grade and (st is None or st["status"] == "pending"):
            price = self.price_for(l, grade)
            amount = round(price * kg, 2)
            self.db.x("INSERT OR REPLACE INTO settlements(id,week_id,lot_id,farmer_id,kg,price,amount,status) "
                      "VALUES((SELECT id FROM settlements WHERE lot_id=?),?,?,?,?,?,?,'pending')",
                      (l["id"], l["week_id"], l["id"], l["farmer_id"], kg, price, amount))
            self.db.x("UPDATE lots SET status='inspected', final_grade=?, final_kg=? WHERE id=?", (grade, kg, l["id"]))
            msg += f" Pay {money(amount)}."
        elif grade and st and st["status"] == "paid" and st["price"] < self.price_for(l, grade):
            extra = round((self.price_for(l, grade) - st["price"]) * kg, 2)
            self.alert(f"{code}: re-test raised the grade after payment. Pay the farmer {money(extra)} more.", "warn")
            msg += f" A top-up of {money(extra)} will be paid."
        # a penalty given for this lot is reversed if the re-test clears the farmer's report
        cleared = grade is not None and moisture <= self.s.grades.moisture["B"]
        pen = self.db.one("SELECT * FROM reputation_events WHERE participant_id=? AND kind='quality_mismatch' AND note=?",
                          (l["farmer_id"], code))
        if cleared and pen:
            self.db.x("UPDATE participants SET strikes=MAX(0,strikes-1), suspended_until=NULL WHERE id=?", (l["farmer_id"],))
            self.rep(l["farmer_id"], "penalty_reversed", 8, code)
            msg += " Your warning for this lot is removed."
        self.db.x("UPDATE disputes SET status='resolved' WHERE id=?", (d["id"],))
        self.send_to(l["farmer_id"], msg)
        return msg

    def recover_strikes(self, farmer_id: int) -> None:
        clean = self.db.val("SELECT COUNT(*) FROM reputation_events WHERE participant_id=? AND kind='fulfilled' "
                            "AND id > COALESCE((SELECT MAX(id) FROM reputation_events WHERE participant_id=? "
                            "AND kind IN ('quality_mismatch','strike_recovered')),0)", (farmer_id, farmer_id))
        f = self.participant(farmer_id)
        if f["strikes"] and clean >= 4:
            self.db.x("UPDATE participants SET strikes=strikes-1 WHERE id=?", (farmer_id,))
            self.rep(farmer_id, "strike_recovered", 0, "4 clean deliveries")

    # ------------------------------------------------------------------ lots
    def lot(self, code: str) -> dict | None:
        return self.db.one("SELECT * FROM lots WHERE code=?", (code,))

    def next_lot_code(self) -> str:
        n = (self.db.val("SELECT MAX(id) FROM lots") or 0) + 1
        return f"S-{n:04d}"

    def prelim_grade(self, farmer: dict, dryness: str, stated: str | None = None) -> str:
        # the farmer's own word until a photo is graded; the intake check decides the pay
        return stated if stated in GRADES else "B"

    def create_lot(self, farmer: dict, w: dict, f: dict) -> dict:
        kg = f.get("kg") or (f.get("bags", 0) * self.s.bag_kg)
        bags = f.get("bags") or max(1, round(kg / self.s.bag_kg))
        dry = f.get("dryness", "unknown")
        code = self.next_lot_code()
        stated = f.get("grade") if f.get("grade") in GRADES else None
        self.db.x("INSERT INTO lots(code,week_id,farmer_id,kg,bags,dryness,ask_price,prelim_grade,stated_grade,status,"
                  "created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,'offered',?,?)",
                  (code, w["id"], farmer["id"], kg, bags, dry, f.get("price"),
                   self.prelim_grade(farmer, dry, stated), stated, self.nows(), self.nows()))
        if f.get("pickup") and f["pickup"] != farmer.get("pickup_point"):
            self.db.x("UPDATE participants SET pickup_point=? WHERE id=?", (f["pickup"], farmer["id"]))
        return self.lot(code)

    # ------------------------------------------------------------------ photos (coffee)
    def grade_photo(self, code: str, data: bytes, notify: bool = True, msg_id: int | None = None) -> dict:
        """Grade a photo of a lot's beans. The result is a first look: it sets the lot's preliminary grade
        while the lot is still on offer; the intake check at pickup decides what the farmer is paid.
        The photo is kept (re-encoded, no metadata) with the grader's evidence, so the operator can see both."""
        import secrets
        import hashlib                               # exact fingerprint: the same file sent for two farmers' lots
        l = self.lot(code)
        if not l:
            raise ValueError("lot not found")
        if not self.grader or not self.grader.available:
            raise ValueError("photo grader not loaded (see the AI page)")
        res = self.grader.grade_bytes(data)          # validates size and format before decoding
        return self.record_photo(l, data, res, notify, msg_id, hashlib.sha256(data).hexdigest()[:32], secrets.token_hex(6))

    def record_photo(self, l: dict, data: bytes, res: dict, notify: bool, msg_id: int | None, fp: str, tag: str) -> dict:
        fname = None
        if self.photo_dir:
            self.photo_dir.mkdir(parents=True, exist_ok=True)
            fname = f"{l['code']}-{tag}.jpg"
            if self.grader and getattr(self.grader, "available", False):
                self.grader.open_image(data).save(self.photo_dir / fname, "JPEG", quality=85)   # re-encoded: no metadata kept
            else:
                (self.photo_dir / fname).write_bytes(data)
        ev = {"kind": res["kind"], "grade": res.get("grade"), "conf": res.get("conf"), "reason": res.get("reason"),
              "probs": {k: round(float(v), 3) for k, v in (res.get("probs") or {}).items()},
              "model": res.get("model", "CLIP ViT-B/32 int8 + Dure grade heads"), "precomputed": bool(res.get("precomputed"))}
        self.db.x("UPDATE lots SET photo_hash=?, photo_probs=?, photo_file=COALESCE(?, photo_file) WHERE id=?",
                  (fp, json.dumps(ev), fname, l["id"]))
        if msg_id:
            self.db.x("UPDATE messages SET media=?, parsed=?, parser='photo grader', text=? WHERE id=?",
                      (fname, json.dumps(ev), f"[photo of the beans: {ev['reason'] or ev['kind']}]", msg_id))
        if res["kind"] == "graded":
            upd = "prelim_grade=?, " if l["status"] == "offered" else ""
            args = ([res["grade"]] if upd else []) + [res["grade"], res["conf"], self.nows(), l["id"]]
            self.db.x(f"UPDATE lots SET {upd}photo_grade=?, photo_conf=?, updated_at=? WHERE id=?", args)
            if notify:
                self.send_to(l["farmer_id"], self.tr(l["farmer_id"], "photo_graded", code=l["code"], g=res["grade"],
                                                     conf=round(res["conf"] * 100)))
        elif notify:
            key = "photo_roasted" if res["kind"] == "roasted" else "photo_retake"
            self.send_to(l["farmer_id"], self.tr(l["farmer_id"], key, why=res.get("reason", "")))
        self.alert(f"Photo from {self.participant(l['farmer_id'])['name']}: " +
                   (f"grade {res['grade']} ({res['conf']:.0%})" if res["kind"] == "graded" else res.get("reason", res["kind"])), "info")
        return res

    # ------------------------------------------------------------ weekends: Dure is closed
    def reopens(self) -> datetime:
        """Monday 06:00 after now (when held weekend messages are answered)."""
        d = (self.now + timedelta(days=7 - self.now.weekday())).replace(hour=6, minute=0, second=0, microsecond=0)
        return d

    def _weekend_hold(self, mid: int, channel: str, phone: str) -> None:
        """A message at the weekend is kept and answered on Monday morning. The sender hears so once per weekend.
        Farmers' messages are replayed on Monday; business lines (PIN) are asked to send again, since the PIN
        is never stored."""
        p = self.by_phone(phone)
        farmer = channel == self.s.sell_channel and (not p or p["role"] == "farmer")
        if not p and channel != self.s.sell_channel:
            self.db.x("UPDATE messages SET status='rejected' WHERE id=?", (mid,))
            return
        self.db.x("UPDATE messages SET status=? WHERE id=?", ("held" if farmer else "closed", mid))
        key = f"weekend_told:{phone}:{self.reopens():%Y-%m-%d}"
        if self.db.flag(key):
            return
        self.db.set_flag(key, True, self.nows())
        when = f"Monday from {self.reopens():%H:%M}"
        if farmer:
            self.send(phone, self.tr(p["id"], "weekend", when=when) if p else messages.text("en", "weekend", when=when), channel)
        else:
            self.send(phone, messages.text(self.lang_of(p["id"]), "weekend_buyer", when=when), channel)

    def release_weekend(self) -> None:
        """Monday from 06:00: answer the farmers' messages that arrived at the weekend, oldest first."""
        if self.now.weekday() >= 5 or self.now.hour < 6:
            return
        held = self.db.q("SELECT * FROM messages WHERE direction='in' AND status='held' ORDER BY id")
        for r in held:
            self.db.x("UPDATE messages SET status='replayed' WHERE id=?", (r["id"],))
            self._replaying = True
            try:
                self.handle_inbound(r["channel"], r["phone"], r["text"])
            finally:
                self._replaying = False

    def handle_photo(self, channel: str, phone: str, data: bytes, precomputed: dict | None = None) -> None:
        """A photo a farmer sent (MMS): it is graded for their newest lot on offer. In the simulation the bank's
        photos carry the grade the same grader worked out for them beforehand (precomputed)."""
        p = self.by_phone(phone)
        if not p or p["role"] != "farmer" or channel != self.s.sell_channel:
            return
        mid = self.db.x("INSERT INTO messages(direction,channel,phone,text,status,created_at) VALUES('in',?,?,?,?,?)",
                        (channel, phone, "[photo of the beans]", "handled", self.nows()))
        l = self.db.one("SELECT * FROM lots WHERE farmer_id=? AND status='offered' ORDER BY id DESC LIMIT 1",
                        (p["id"],))
        if not l:
            self.send(phone, self.tr(p, "photo_no_lot"))
            return
        try:
            if precomputed or not self.grader or not getattr(self.grader, "available", False):
                import hashlib
                import secrets
                # without the photo grader the photo is still kept for the inspector, and the farmer is thanked
                res = precomputed or {"kind": "kept", "reason": "kept for the inspector (photo grader not loaded)"}
                if len(data) > 8 * 1024 * 1024 or not (data[:3] == b"\xff\xd8\xff" or data[:8] == b"\x89PNG\r\n\x1a\n"
                                                        or (data[:4] == b"RIFF" and data[8:12] == b"WEBP")):
                    raise ValueError("not a photo")          # only real JPEG, PNG or WebP files are kept
                self.record_photo(l, data, res, not res["kind"] == "kept", mid, hashlib.sha256(data).hexdigest()[:32], secrets.token_hex(6))
                if res["kind"] == "kept":
                    self.send(phone, self.tr(p, "photo_kept"))
            else:
                self.grade_photo(l["code"], data, msg_id=mid)
        except ValueError:
            self.send(phone, self.tr(p, "photo_retake", why="the photo could not be read"))

    def pool_totals(self, week_id: int) -> dict:
        rows = self.db.q("SELECT prelim_grade g, SUM(kg) kg, COUNT(*) n FROM lots WHERE week_id=? "
                         "AND status='offered' GROUP BY g", (week_id,))
        return {r["g"]: {"kg": r["kg"], "lots": r["n"]} for r in rows}

    # ------------------------------------------------------------------ inbound
    def convo(self, phone: str) -> dict:
        r = self.db.one("SELECT state FROM convo WHERE phone=?", (phone,))
        return json.loads(r["state"]) if r else {}

    def set_convo(self, phone: str, state: dict) -> None:
        self.db.x("INSERT INTO convo(phone,state,updated_at) VALUES(?,?,?) ON CONFLICT(phone) DO UPDATE SET "
                  "state=excluded.state, updated_at=excluded.updated_at", (phone, json.dumps(state), self.nows()))

    def handle_inbound(self, channel: str, phone: str, text: str) -> None:
        sec = self.s.security
        if channel not in (self.s.sell_channel, self.s.buy_channel) or not valid_phone(phone):
            return
        text, pin = split_pin(sanitize_sms(text, sec.max_sms_chars))
        stored = redact(text)
        hour_ago = iso(self.now - timedelta(hours=1))
        recent = self.db.val("SELECT COUNT(*) FROM messages WHERE direction='in' AND phone=? AND created_at>=?",
                             (phone, hour_ago))
        if recent >= sec.max_inbound_per_hour:
            if recent == sec.max_inbound_per_hour:
                self.alert(f"Too many messages from {phone} in one hour; further messages ignored for now.")
            self.db.x("INSERT INTO messages(direction,channel,phone,text,status,created_at) VALUES('in',?,?,?,?,?)",
                      (channel, phone, stored, "rate_limited", self.nows()))
            return
        # A repeat of an accepted message within 2 minutes is a re-delivery; a rejected one may be retried.
        dup = self.db.one("SELECT id FROM messages WHERE direction='in' AND phone=? AND text=? AND created_at>=? "
                          "AND status IN ('received','handled')",
                          (phone, stored, iso(self.now - timedelta(minutes=2))))
        mid = self.db.x("INSERT INTO messages(direction,channel,phone,text,status,created_at) VALUES('in',?,?,?,?,?)",
                        (channel, phone, stored, "duplicate" if dup else "received", self.nows()))
        if dup or not text:
            return
        if self.now.weekday() >= 5 and not getattr(self, "_replaying", False):
            self._weekend_hold(mid, channel, phone)
            return
        p = self.by_phone(phone)
        on_behalf = None
        if channel == self.s.sell_channel and (not p or p["role"] == "farmer"):
            coded = self.by_code(text)
            if coded and (not p or coded["id"] != p["id"]):
                on_behalf, p = phone, coded       # a farmer selling from someone else's phone with their code
            if coded:
                text = re.sub(r"^\s*d-?\d{4}[\s,:.-]*", "", text, flags=re.I) or "status"
        role = p["role"] if p else ("farmer" if channel == self.s.sell_channel else "unknown")
        state = self.convo(phone)
        first = text.strip().lower().split(" ")[0] if text.strip() else ""

        # Answers to a question we just asked are read in that context.
        expect = None
        if p and role == "farmer":
            expect = {"kg": "kg", "confirm": "confirm"}.get(state.get("ask"))
            if not expect and self.db.val("SELECT COUNT(*) FROM lots WHERE farmer_id=? AND status='priced'", (p["id"],)):
                expect = "vote"
        if p and role == "farmer" and state.get("ask") != "pickup":
            it = self.understand(p, text, state, expect)
        elif p and role == "farmer" and state.get("ask") == "pickup" and first not in COMMANDS:
            it = Intent("sell", {"pickup": text.strip()[:40]})
        elif p and role == "farmer" and state.get("ask") == "kg" and first not in COMMANDS:
            it = self.english_only(self.reader.read(text, role, expect))
            if it.intent == "unknown":
                it = Intent("sell", {})
        else:
            it = self.english_only(self.reader.read(text, role if role != "unknown" else "farmer", expect))
        if p and role == "buyer":
            it = self.natural_buyer(p, text, it)
        self.db.x("UPDATE messages SET parsed=?, parser=?, status='handled' WHERE id=?",
                  (json.dumps({"intent": it.intent, **it.fields, "confidence": it.confidence}), it.parser, mid))

        if p and p["role"] != "farmer" and channel != self.s.buy_channel:
            self.send(phone, "Please use the Dure buyer/driver number.", channel)
            return
        if p and p["role"] in PIN_INTENTS and it.intent in PIN_INTENTS[p["role"]] and sec.require_business_pin:
            if p["role"] == "inspector" and not sec.sms_inspection:
                self.db.x("UPDATE messages SET status='rejected' WHERE id=?", (mid,))
                self.send(phone, "Inspection results are entered on the Dure dashboard only.", channel)
                return
            verdict = self.check_pin(p, pin)
            if verdict != "ok":
                self.db.x("UPDATE messages SET status='rejected' WHERE id=?", (mid,))
                self.send(phone, "This number is locked for 24 h. Contact the Dure operator." if verdict == "locked"
                          else "That PIN is missing or wrong. Please add your PIN at the end of the message, e.g. '... #PIN'.", channel)
                return
        if not p:
            regs = self.db.val("SELECT COUNT(*) FROM participants WHERE created_at>=? AND role='farmer'", (hour_ago,))
            if channel == self.s.sell_channel and it.intent == "register" and regs >= sec.max_registrations_per_hour:
                if regs == sec.max_registrations_per_hour:
                    self.alert("Unusually many new registrations this hour; new sign-ups paused for an hour.", "warn")
                self.send(phone, "Registration is busy. Please try again later.", channel)
                return
            if channel != self.s.sell_channel:
                # Unknown numbers on the business line get no reply: a spoofed sender cannot make
                # Dure text strangers (SMS reflection) or learn anything.
                self.db.x("UPDATE messages SET status='rejected' WHERE id=?", (mid,))
                return
            replies = self.db.val("SELECT COUNT(*) FROM messages m WHERE direction='out' AND created_at>=? AND "
                                  "NOT EXISTS (SELECT 1 FROM participants p WHERE p.phone=m.phone)", (hour_ago,))
            if replies >= sec.max_registrations_per_hour * 2:
                self.db.x("UPDATE messages SET status='rate_limited' WHERE id=?", (mid,))
                return
            if it.intent == "register" and it.fields.get("name"):
                check = sec.verify_sms_registration
                pid = self.add_participant("farmer", it.fields["name"][:60], phone, (it.fields.get("village") or "")[:40] or None,
                                           verified=not check)
                if it.fields.get("lang") in self.s.languages:
                    self.db.x("UPDATE participants SET lang=? WHERE id=?", (it.fields["lang"], pid))
                if check:
                    self.send(phone, f"Thanks {it.fields['name'][:30]}. You are registered once the Dure officer has checked "
                                     f"your details; we will text you your selling code.", channel)
                    self.alert(f"New farmer registration by SMS: {it.fields['name'][:30]} ({it.fields.get('village') or '?'}). "
                               f"Check and approve on the Sellers page.", "warn")
                else:
                    self.send(phone, self.tr(pid, "welcome", name=it.fields["name"][:30]), channel)
                self.rep(pid, "registered", 0)
            else:
                lang = it.fields.get("lang") if it.fields.get("lang") in self.s.languages else self.s.languages[0]
                self.send(phone, messages.text(lang, "register"), channel)
            return
        state = dict(state, _text=text)
        getattr(self, f"_in_{role}")(p, it, state)
        if role == "farmer" and it.intent in self.SIDE_AFTER:
            self._side_question(p, it, text)
        if on_behalf:
            self.send(on_behalf, f"Received for Dure farmer {p['farmer_code']}. Replies go to the farmer's own phone.", channel)

    # ---------------- farmer messages
    def understand(self, p, text: str, state: dict, expect: str | None) -> Intent:
        """A coffee farmer's message, read by the rules, the Small AI and the intent model (dure/ai/understand.py)."""
        if state.get("choices") and re.fullmatch(r"\s*\d\s*", text):
            k = int(text.strip()) - 1
            ch = state["choices"]
            if 0 <= k < len(ch["lots"]):
                return Intent(ch["intent"], dict(ch.get("fields") or {}, lot=ch["lots"][k]), 1.0, "rules")
        if re.fullmatch(r"\s*(next|next (pool|week|time|auction)|yes next|ok next)\s*[.!]*\s*", text, re.I):
            return Intent("carry", {}, 1.0, "rules")
        if re.fullmatch(r"\s*(help|menu|\?+|ajuda|ajudu)\s*[.!]*\s*", text, re.I):
            return Intent("help", {}, 1.0, "rules")
        if state.get("menu") and re.fullmatch(r"\s*[1-8]\s*[.)]?\s*", text) and not expect:
            return Intent("menu", {"n": int(text.strip().rstrip(".)"))}, 1.0, "rules")
        if self.db.val("SELECT COUNT(*) FROM settlements WHERE farmer_id=? AND status='cash_reported'", (p["id"],)):
            low = text.lower()
            if re.search(r"\b(not|never|didn'?t|did not|no)\b.*\b(receiv|got|get|paid)", low):
                return Intent("not_received", {}, 1.0, "rules")
            if re.fullmatch(r"\s*(received|got it|yes,? (i )?(got|received) it|yes)\W*", low):
                return Intent("received", {}, 1.0, "rules")
        # a message that names one of the farmer's own lots and says what to do with it is read by rules first:
        # "cancel S-0086, I need the money now" is a withdrawal, not a payment complaint, and
        # "S-0081 ok to sell at 2.45 now" changes that lot's minimum, it is not a new offer
        low = text.lower()
        mcode = re.search(r"\bs-?(\d{3,5})\b", low)
        if mcode:
            code = f"S-{int(mcode.group(1)):04d}"
            yn = re.fullmatch(r"\s*(yes|y|ok|okay|no|n)\b[\s,.:-]*s-?\d{3,5}\s*[.!]*\s*", low)
            if yn:                                   # "YES S-0001": the answer is for that lot, not the latest one
                return Intent("no" if yn.group(1) in ("no", "n") else "yes", {"lot": code}, 1.0, "rules")
            if re.search(r"\b(dispute|re-?check|re-?test|wrong grade|not fair|unfair)\b", low):
                return Intent("dispute", {"lot": code, "note": text[:200]}, 1.0, "rules")
            if re.search(r"\b(cancel|withdraw|remove|delete|take\b.{0,20}\bout|pull\b.{0,12}\bout)\b", low) and "?" not in low:
                return Intent("cancel", {"lot": code}, 1.0, "rules")
            pm = re.search(r"(?:\$\s*)?\b(\d{1,2}\.\d{1,2})\b", low)
            if pm and re.search(r"\b(min|minimum|lowest|price|sell at|ok at|lower|change)\b", low) and \
                    not re.search(r"\d\s*(kg|kilo|bags?|sacks?)\b", low):
                return Intent("edit", {"lot": code, "price": float(pm.group(1))}, 1.0, "rules")
        ctx = {"kg": "kg", "confirm": "confirm", "vote": "vote"}.get(expect or "", "none")
        u = self.understander.read(text, ctx)
        act, by = u["act"], u.get("by", {})
        f = {k: u[k] for k in ("kg", "bags", "grade", "any") if u.get(k) is not None}
        if u.get("ask") is not None:
            f["price"] = u["ask"]
        if act in ("offer", "change"):
            # dryness, read by rules from the farmer's own words (it feeds the quality-risk score and storage advice)
            if re.search(r"\b(still drying|not (yet )?dry|wet|damp|drying)\b|\bbokon\b|\bseidauk maran\b", low):
                f["dryness"] = "not_dry"                    # Tetum: bokon = wet, seidauk maran = not dry yet
            elif re.search(r"\b(dry|dried)\b|\bmaran\b", low):
                f["dryness"] = "dry"
        conf = 0.9
        own = None
        if mcode:
            own = self.db.one("SELECT code FROM lots WHERE code=? AND farmer_id=? AND status='offered'",
                              (f"S-{int(mcode.group(1)):04d}", p["id"]))
        if act == "offer" and own:
            # "S-0001 250kg" / "EDIT S-0001 250kg" names coffee already on offer: a change to it, never a second offer
            it = Intent("edit", dict(f, lot=own["code"]), conf)
        elif act == "offer":
            it = Intent("sell", dict(f, topic=u.get("topic")) if u.get("topic") else f, conf)
        elif act == "change":
            it = Intent("edit", f, conf)
        elif act == "withdraw":
            it = Intent("cancel", {}, conf)
        elif act in ("yes", "no"):
            it = Intent(act, {}, conf)
        elif act == "question" and u.get("handoff"):
            it = Intent("handoff", {}, 0.4)
        elif act == "question":
            it = Intent("question", {"topics": [u.get("topic") or "how_it_works"]}, conf)
        elif act == "complaint":
            it = Intent("complaint", {"topic": u.get("topic")}, conf)
        elif act == "register":
            r = self.reader.rules.read(text, "farmer")
            it = r if r.intent == "register" else Intent("register", {}, 0.5)
        elif act == "unclear":
            it = Intent("other_language" if u.get("lang") == "other" else "unknown", {}, 0.3)
        else:
            it = Intent(act, {}, conf)          # greeting, thanks, off_topic, other_crop
        it.parser = by.get("act", "rules")
        it.fields["_read"] = {"by": by, "second": u.get("second")}
        return it

    def _choose_lot(self, p, intent: str, fields: dict, statuses: tuple) -> dict | None:
        """The farmer's one lot in these statuses, or None after asking which one (numbered list)."""
        ls = self.db.q(f"SELECT * FROM lots WHERE farmer_id=? AND status IN ({','.join('?' * len(statuses))}) "
                       "ORDER BY id DESC LIMIT 4", (p["id"], *statuses))
        if len(ls) <= 1:
            return ls[0] if ls else None
        opts = "\n".join(f"{i}) {self.talk.describe(l)}" for i, l in enumerate(ls, 1))
        self.set_convo(p["phone"], {"choices": {"intent": intent, "fields": {k: v for k, v in fields.items() if not k.startswith("_")},
                                                "lots": [l["code"] for l in ls]}})
        self.send(p["phone"], self.tr(p, "which_lot", options=opts))
        return None

    def _in_farmer(self, p, it: Intent, state: dict) -> None:
        w = self.week()
        ph = p["phone"]
        i = it.intent
        if not p.get("verified", 1):
            self.send(ph, "Your registration is waiting for the Dure officer's check. We will text you your selling code.")
            return
        if it.fields.get("lang") in self.s.languages and it.fields["lang"] != p.get("lang"):
            self.db.x("UPDATE participants SET lang=? WHERE id=?", (it.fields["lang"], p["id"]))
            p = self.participant(p["id"])
        if i == "help":
            self.set_convo(ph, {"menu": 1})
            self.send(ph, self.tr(p, "help"))
            return
        if i == "menu":
            self.set_convo(ph, {})
            n = it.fields["n"]
            if n == 1:
                self.send(ph, self.tr(p, "menu_sell"))
            elif n == 8:
                self._handoff(p, "asked to talk to the Dure officer (HELP 8)")
            else:
                t = {2: "price_now", 3: "my_offer", 4: "pickup", 5: "payment", 6: "weather", 7: "care"}[n]
                self.send(ph, self.talk.answer(p, t, "", f"{p['id']}:menu{n}"))
            return
        if i == "handoff":
            # a question outside Dure's topics: the facts and rule cards may still answer it (or part of it);
            # what they do not answer goes to the officer, as before
            if self._converse(p, state.get("_text", ""), []):
                return
            if self._answer(p, state.get("_text", ""), [], need_pick=True):
                return
            return self._handoff(p, state.get("_text", ""))
        if i == "carry":
            return self._carry(p)
        if i == "price":
            ref = self.reference_price()
            tot = sum(v["kg"] for v in self.pool_totals(w["id"]).values())
            self.send(ph, self.tr(p, "price", ref=self.tr(p, "price_ref", p=money(ref)) if ref else self.tr(p, "price_none"),
                                  kg=f"{tot:,.0f}"))
            return
        if i == "question":
            if state.get("choices"):
                self.set_convo(ph, {k: v for k, v in state.items() if k not in ("choices", "_text")})
            if self._converse(p, state.get("_text", ""), it.fields.get("topics") or []):
                return
            if self._answer(p, state.get("_text", ""), it.fields.get("topics") or []):
                return
            if (it.fields.get("topics") or ["other"])[0] == "other":
                return self._handoff(p, state.get("_text", ""))     # no answer of Dure's fits: a person, not a guess
            return self._questions(p, it.fields.get("topics") or ["help"], state.get("_text", ""))
        if i == "complaint":
            return self._complaint(p, it.fields.get("topic"), state.get("_text", ""))
        if i in ("greeting", "thanks", "off_topic"):
            if self._converse(p, state.get("_text", ""), [], focus={
                    "greeting": "The farmer is greeting Dure. Greet back by name in one sentence and add what matters "
                                "about their coffee, if anything.",
                    "thanks": "The farmer is thanking Dure. Reply in one short, friendly sentence.",
                    "off_topic": "The message is not about coffee or Dure. Decline kindly in one or two sentences, say "
                                 "what Dure can help with, and mention HELP."}[i], hand_off=False):
                return
            fn = {"greeting": self.talk.greeting, "thanks": self.talk.thanks, "off_topic": self.talk.off_topic}[i]
            self.send(ph, fn(p, state.get("_text", ""), f"{p['id']}:{state.get('_text', '')}"))
            return
        if i == "other_language":
            self.send(ph, self.tr(p, "other_language" if "tet" in self.s.languages else "english_only"))
            return
        if i == "other_crop":
            self.send(ph, self.tr(p, "only_crop"))
            return
        if i == "status":
            self.send(ph, self.talk.a_my_offer(p, state.get("_text", ""), ""))
            return
        if i in ("yes", "no") and state.get("ask") == "withdraw":
            self.set_convo(ph, {})
            l = self.lot(state.get("lot") or "")
            if i == "yes" and l and l["farmer_id"] == p["id"] and l["status"] == "offered":
                self.db.x("UPDATE lots SET status='cancelled', updated_at=? WHERE id=?", (self.nows(), l["id"]))
                self.send(ph, self.tr(p, "withdrawn", code=l["code"]))
            elif i == "yes":
                self.send(ph, self.tr(p, "lot_not_found"))
            else:
                self.send(ph, "Fine, it stays in the pool. Nothing has changed.")
            return
        if i in ("yes", "no"):
            if state.get("ask") == "confirm" and i == "yes":
                return self._confirm_offer(p, state)
            if state.get("ask") == "confirm" and i == "no":
                self.send(ph, "No problem. Tell me what to change, or say 'cancel' to drop it.")
                return
            return self._vote(p, it)
        if i == "ok":
            if state.get("ask") == "confirm":
                return self._confirm_offer(p, state)
            self.send(ph, self.tr(p, "nothing_confirm"))
            return
        if i == "cancel":
            if state.get("ask"):
                self.set_convo(ph, {})
                self.send(ph, self.tr(p, "draft_cancelled"))
                return
            code = it.fields.get("lot")
            l = self.lot(code) if code else self._choose_lot(p, "cancel", {}, ("offered",))
            if not code and l is None and self.db.val("SELECT COUNT(*) FROM lots WHERE farmer_id=? AND status IN "
                                                      "('offered')", (p["id"],)) > 1:
                return                                   # asked which one
            if l is None and not code:
                l = self.db.one("SELECT * FROM lots WHERE farmer_id=? AND status IN ('in_auction','priced') ORDER BY id DESC "
                                "LIMIT 1", (p["id"],))
            if not l or l["farmer_id"] != p["id"]:
                self.send(ph, self.tr(p, "lot_not_found"))
            elif l["status"] == "offered":
                txt = state.get("_text", "")
                plain = re.search(r"\b(withdraw|cancel|remove|delete|take (it |my \w+ )?(out|back)|pull (it )?out|"
                                  r"(do not|don'?t|not) (want to )?sell|keep (it|my coffee))\b", txt.lower())
                if not plain or "?" in txt:
                    # a withdrawal read from a looser message is confirmed first: an offer is never dropped by mistake
                    self.set_convo(ph, {"ask": "withdraw", "lot": l["code"]})
                    self.send(ph, f"Do you want to take {self.talk.describe(l)} out of this week's pool? "
                                  f"Reply YES to withdraw it, or NO to keep it in.")
                    return
                self.db.x("UPDATE lots SET status='cancelled', updated_at=? WHERE id=?", (self.nows(), l["id"]))
                self.send(ph, self.tr(p, "withdrawn", code=l["code"]))
            else:
                self.send(ph, self.tr(p, "in_auction", code=l["code"]))
            return
        if i in ("received", "not_received"):
            code = it.fields.get("lot")
            l = self.lot(code) if code else None
            st = (self.db.one("SELECT * FROM settlements WHERE lot_id=? AND status='cash_reported'", (l["id"],)) if l else
                  self.db.one("SELECT * FROM settlements WHERE farmer_id=? AND status='cash_reported' ORDER BY id DESC LIMIT 1",
                              (p["id"],)))
            if st and not l:
                l = self.db.one("SELECT * FROM lots WHERE id=?", (st["lot_id"],))
                code = l["code"]
            if not st or l["farmer_id"] != p["id"]:
                self.send(ph, "No cash payment is waiting for your confirmation.")
            elif i == "received":
                self.mark_paid(st["id"], "cash by driver")
            else:
                self.db.x("UPDATE settlements SET status='disputed' WHERE id=?", (st["id"],))
                self.alert(f"Farmer says cash for {code} was NOT received, but the driver reported paying.", "critical")
                self.send(ph, self.tr(p, "followup", what="the missing cash"))
            return
        if i == "dispute":
            code = it.fields.get("lot")
            l = self.lot(code) if code else None
            if not l or l["farmer_id"] != p["id"] or l["status"] not in ("inspected", "settled", "rejected"):
                return self._complaint(p, "grade", it.fields.get("note", ""))   # nothing checked yet to dispute
            if self.db.val("SELECT 1 FROM disputes WHERE lot_id=? AND status<>'resolved'", (l["id"],)):
                self.send(ph, f"Your disagreement about {self.talk.describe(l)} is already recorded. I'll text you the re-test result.")
                return                                                            # one open dispute per lot
            did = self.db.x("INSERT INTO disputes(lot_id,status,note,created_at) VALUES(?,?,?,?)",
                            (l["id"], "open", it.fields.get("note", ""), self.nows()))
            self.operator.request_approval("resolve_dispute", {"dispute_id": did, "lot": code},
                                           f"Farmer disputes the grade of {code}: {it.fields.get('note','')}".strip())
            self.send(ph, f"I've recorded that you disagree with the check of {self.talk.describe(l)}. The sealed sample will be "
                          f"re-tested by a different person, and I'll text you the result.")
            return
        if i == "edit" and state.get("ask") in ("kg", "pickup", "confirm"):
            return self._sell(p, it, state, w)              # a correction to the offer being written
        if i == "edit":
            if not it.fields.get("lot"):
                l = self._choose_lot(p, "edit", it.fields, ("offered",))
                if l is None:
                    if not self.db.val("SELECT COUNT(*) FROM lots WHERE farmer_id=? AND status='offered'", (p["id"],)):
                        busy = self.db.one("SELECT * FROM lots WHERE farmer_id=? AND status IN ('in_auction','priced') "
                                           "ORDER BY id DESC LIMIT 1", (p["id"],))
                        self.send(ph, self.tr(p, "no_change", code=busy["code"]) if busy else self.tr(p, "no_lots"))
                    return
                it.fields["lot"] = l["code"]
            return self._edit(p, it)
        if i in ("sell", "edit") or state.get("ask") in ("kg", "pickup"):
            return self._sell(p, it, state, w)
        if i == "register":
            self.send(ph, self.tr(p, "already_registered"))
            return
        self.set_convo(ph, {"menu": 1})
        if i == "unknown" and self._converse(p, state.get("_text", ""), [], hand_off=False, focus=(
                "Dure could not tell what this message wants. If the facts answer it, answer. Otherwise ask one short "
                "question to find out, and mention that they can text how much coffee they have, or HELP.")):
            return
        self.send(ph, self.tr(p, "not_understood"))

    # farmer intents after which a question in the same SMS is answered too ("150 kg, and when is pickup?")
    SIDE_AFTER = ("sell", "edit", "cancel", "carry", "yes", "no")
    QPART = re.compile(r"(?:^|(?<=[.!?,;]))\s*([^.!?;]*\?)|(?:^|(?<=[.!?]))\s*((?:when|what|how|who|why|where|which|can|could|is|are|"
                       r"will|do|does|should)\b[^.!?]*)", re.I)

    def _side_question(self, p, it, text: str) -> None:
        """An action and a question in one SMS: the action was handled by Dure's own texts; the question gets a
        grounded answer as a second SMS. Only a clear question part counts, and nothing that is about the action."""
        if not text or "?" not in text and not re.search(r"[.!,;]\s*(when|what|how|who|why|where|which)\b", text, re.I):
            return
        parts = [(a or b).strip() for a, b in self.QPART.findall(text) if (a or b).strip()]
        qs = [q for q in parts if len(q.split()) >= 3 and not re.fullmatch(r"(?i)\W*(ok|okay|right|yes|no)\W*\?*", q)]
        if not qs:
            return
        q = " ".join(qs)[:240]
        if self._converse(p, q, [], hand_off=True, focus=(
                f"The farmer's {it.intent.replace('_', ' ')} request in the same SMS (\"{' '.join(text.split())[:160]}\") "
                "was already handled by another message. Answer only the question below, in one or two sentences.")):
            return
        if len(q) >= 0.8 * len(" ".join(text.split())):
            return                  # the question is the whole message, already read as the action: nothing to add
        self._answer(p, q, [], need_pick=True, skip=self.ABOUT_ACTION)

    def _converse(self, p, text: str, topics: list, extra: list | tuple = (), focus: str = "", hand_off: bool = True) -> bool:
        """A grounded answer in the Small AI's own words (dure/ai/converse.py). False when no model may answer or no
        reply passed the checks: the caller then sends Dure's own text. What the facts do not answer goes to the
        officer as a task, and Dure adds its own line saying so."""
        from .ai import converse
        if not text or not text.strip():
            return False
        r = converse.answer(self, p, text, topics, extra, focus)
        if not r:
            return False
        msg = r["text"]
        if not r["answered"] and hand_off:
            msg += "\n" + converse.handoff_tail(r.get("lang"))
            if self.operator:
                self.operator.request_approval(
                    "farmer_followup", {"farmer_id": p["id"], "topic": "question", "at": self.nows()},
                    f"{p['name']} asked: \u201c{text[:200]}\u201d Dure answered what its records cover"
                    + (f"; missing: {r['unknown']}" if r["unknown"] else "") + ". Reply or call them, and note what you did.")
            self.set_convo(p["phone"], {"menu": 1})
        self._send_ai(p, msg, text, f"answer: {r['how']}, facts {' '.join(r['used']) or '-'}"
                      + ("" if r["answered"] else ", rest to officer"))
        return True

    # answers that only repeat what the action's own reply says (left out of a side answer)
    ABOUT_ACTION = ("my_offer", "sell", "withdraw", "change_mind", "minimum", "unsold")

    def _answer(self, p, text: str, topics: list, need_pick: bool = False, skip: tuple = ()) -> bool:
        """Dure's assembled answer (dure/ai/answers.py): the Small AI (or the rules) picks which of Dure's answers the
        SMS needs, and Dure's own sentences say them, in one SMS. A part no answer covers goes to the officer, as a
        task with a draft reply the Small AI writes for the officer to check. False when nothing was picked (with
        need_pick) or nothing could be said: the caller then answers as before."""
        from .ai import answers
        if not text or not text.strip():
            return False
        picked = answers.pick(self, text, [] if need_pick else topics)
        picked["answers"] = [a for a in picked["answers"] if a not in skip]
        if need_pick and not picked["answers"]:
            return False
        body = answers.compose(self, p, picked, text)
        if not body:
            return False
        how = f"answer: Dure, picked by {picked['by']} ({', '.join(picked['answers'])})"
        if picked.get("other"):
            from .ai import converse
            body += "\n" + converse.handoff_tail(self.lang_of(p) if hasattr(self, "lang_of") else "en")
            self._followup(p, text, f"Dure answered what its own texts cover ({', '.join(picked['answers'])}); the rest "
                                    "needs you.")
            how += ", rest to officer"
        self.set_convo(p["phone"], {"menu": 1})
        self.send(p["phone"], body)
        self.db.x("UPDATE messages SET parser=? WHERE id=(SELECT MAX(id) FROM messages WHERE phone=? AND direction='out')",
                  (how, p["phone"]))
        return True

    def _followup(self, p, text: str, note: str) -> None:
        """An officer task for a question Dure could not fully answer, with a Small AI draft once one is written."""
        if not self.operator:
            return
        aid = self.operator.request_approval("farmer_followup", {"farmer_id": p["id"], "topic": "question", "at": self.nows()},
                                             f"{p['name']} asked: \u201c{text[:200]}\u201d {note} Reply or call them, and "
                                             "note what you did.")
        self.queue_draft(aid, p, text)

    def queue_draft(self, approval_id: int | None, p, text: str) -> None:
        """Ask the Small AI for a draft reply to a question that went to the officer (settings: ai.drafts). The draft
        is written later, outside the market's lock (write_drafts), and only ever shown to the officer."""
        if not approval_id or not getattr(self.s.ai, "drafts", True) or self.understander.fast:
            return
        from .ai import converse
        try:
            job = converse.draft_job(self, p, text)
        except Exception:
            job = None
        if job:
            self.drafts.append(dict(job, approval_id=approval_id, farmer_id=p["id"]))
            del self.drafts[:-20]                        # never a backlog: the newest twenty at most

    def write_drafts(self, lock=None, limit: int = 1) -> int:
        """Write waiting drafts: the model outside `lock`, the task update inside it. A draft turns the officer's task
        into "Check Dure's answer": Send it (as written or fixed) or reply in your own words."""
        from .ai import converse
        n = 0
        while self.drafts and n < limit:
            job = self.drafts.pop(0)
            try:
                d = converse.write_draft(self, job)
            except Exception:
                d = None
            n += 1
            if not d:
                continue
            ctx = lock if lock is not None else __import__("contextlib").nullcontext()
            with ctx:
                a = self.db.one("SELECT * FROM approvals WHERE id=? AND status='pending' AND action='farmer_followup'",
                                (job["approval_id"],))
                if not a:
                    continue                             # the officer already handled it
                params = dict(json.loads(a["params"]), text=d["text"], asked=job["text"][:300], draft=True)
                self.db.x("UPDATE approvals SET action='review_reply', params=?, reason=? WHERE id=?",
                          (json.dumps(params, sort_keys=True), a["reason"] + f" The Small AI wrote a draft: read it, fix "
                           f"it if needed, and send it, or reply in your own words. Draft: \u201c{d['text']}\u201d", a["id"]))
        return n

    def _send_ai(self, p, msg: str, asked: str, parser: str) -> None:
        """Send an answer the Small AI wrote, or in review mode (settings: ai.review_replies) hand it to the operator
        first: "Send it" sends it word for word, otherwise the operator replies in their own words."""
        if getattr(self.s.ai, "review_replies", False) and self.operator:
            self.operator.request_approval(
                "review_reply", {"farmer_id": p["id"], "text": msg, "asked": asked[:300], "at": self.nows()},
                f"{p['name']} wrote: \u201c{asked[:200]}\u201d The Small AI wrote an answer from Dure's records: "
                f"read it, fix it if needed, and send it. Answer: \u201c{msg}\u201d")
            return
        self.send(p["phone"], msg)
        self.db.x("UPDATE messages SET parser=? WHERE id=(SELECT MAX(id) FROM messages WHERE phone=? AND direction='out')",
                  (parser, p["phone"]))

    def _questions(self, p, topics: list, text: str = "") -> None:
        """Answer a farmer's question from the market's own numbers (dure/talk.py)."""
        alias = {"price": "price_now", "pay": "payment", "help": "how_it_works"}
        t = alias.get(topics[0], topics[0]) if topics else "how_it_works"
        facts = self.talk.answer(p, t, text, f"{p['id']}:{text}")
        msg, how = facts, "Dure"
        if self.s.ai.phrase_answers and text and not self.understander.fast:
            from .ai.phrase import phrase
            msg, how = phrase(self.small_ai, text, facts)
        self.send(p["phone"], msg)
        self.db.x("UPDATE messages SET parser=? WHERE id=(SELECT MAX(id) FROM messages WHERE phone=? AND direction='out')",
                  (f"answer: {how}", p["phone"]))

    def _carry(self, p) -> None:
        """NEXT after an unsold lot: the same coffee (kg, minimum, grade) goes into the next pool, once, and stands
        ahead of the line there: its turns count one turn earlier, because it already waited a cycle."""
        l = self.db.one("SELECT * FROM lots WHERE farmer_id=? AND status='unsold' AND updated_at>=? ORDER BY id DESC LIMIT 1",
                        (p["id"], iso(self.now - timedelta(days=10))))
        if not l:
            self.send(p["phone"], self.tr(p, "carry_none"))
            return
        if l.get("carried_from"):
            self.send(p["phone"], self.tr(p, "carry_once"))
            return
        w = self.week()
        new = self.create_lot(self.participant(p["id"]), w, {"kg": l["kg"], "price": l["ask_price"], "dryness": l["dryness"],
                                                              "grade": l["stated_grade"]})
        self.db.x("UPDATE lots SET carried_from=?, prelim_grade=?, photo_grade=? WHERE id=?",
                  (l["code"], l["prelim_grade"], l.get("photo_grade"), new["id"]))
        self.db.x("UPDATE lots SET status='carried', updated_at=? WHERE id=?", (self.nows(), l["id"]))
        self.send(p["phone"], self.tr(p, "carried", code=new["code"], ask=money(l["ask_price"]) if l["ask_price"] else "any price"))

    def _handoff(self, p, text: str) -> None:
        """A message about coffee or Dure that Dure cannot answer from its own records goes to a person, word for word.
        Dure does not guess an answer; it says who will reply and what it can answer by itself (HELP)."""
        self._followup(p, text, "Dure could not answer this by itself.")
        self.set_convo(p["phone"], {"menu": 1})
        self.send(p["phone"], self.tr(p, "handoff"))

    def _complaint(self, p, topic: str | None, text: str) -> None:
        """A complaint goes to a person: an Alerts task with the farmer's words, and a kind reply. A complaint about a
        grade that was checked becomes a formal re-test of the sealed sample."""
        chk_sent = False
        if topic == "grade":
            l = self.db.one("SELECT * FROM lots WHERE farmer_id=? AND status IN ('inspected','settled','rejected') "
                            "AND updated_at>=? ORDER BY updated_at DESC LIMIT 1",
                            (p["id"], iso(self.now - timedelta(days=14))))
            if l and not self.db.val("SELECT 1 FROM disputes WHERE lot_id=?", (l["id"],)):
                return self._in_farmer(p, Intent("dispute", {"lot": l["code"], "note": text[:200]}), {})
        if topic == "price":
            chk = self.talk.price_check(p, text)
            if chk and not chk[1]:
                # the record does not bear the complaint out (the price rose, held, or it was another grade): answer
                # with the numbers instead of an apology and a call; the farmer can still ask for a person
                self.send(p["phone"], chk[0] + "\nIf something else is wrong, tell me and the Dure officer will call you.")
                return
            if chk:
                self.send(p["phone"], chk[0])
                chk_sent = True
        what = {"payment": "your payment", "grade": "your grade", "pickup": "the pickup", "price": "the price"}.get(topic or "", "this")
        lot = self.db.one("SELECT code FROM lots WHERE farmer_id=? ORDER BY updated_at DESC LIMIT 1", (p["id"],))
        if self.operator:
            self.operator.request_approval("farmer_followup", {"farmer_id": p["id"], "topic": topic or "service",
                                                               "lot": lot["code"] if lot else None, "at": self.nows()},
                                           f"{p['name']} ({topic or 'general'}): \u201c{text[:200]}\u201d Call them back and note what you did.")
        from .ai import converse
        r = None if chk_sent else converse.answer(self, p, text, [topic] if topic else [], focus=(
            "This is a complaint. Acknowledge it kindly in a few words and give the facts that bear on it. Do not "
            "say the officer will call: Dure adds that line itself."))
        if r:
            self._send_ai(p, r["text"] + "\n" + converse.lang_pack(r.get("lang")).COMPLAINT_TAIL, text,
                          f"complaint: {r['how']}, facts {' '.join(r['used']) or '-'}")
            return
        self.send(p["phone"], self.tr(p, "followup", what=what))

    def _sell(self, p, it: Intent, state: dict, w: dict) -> None:
        ph = p["phone"]
        if self.suspended(p):
            self.send(ph, self.tr(p, "suspended", date=f"{parse(p['suspended_until']):%d %b}"))
            return
        offer = dict(state.get("offer", {}))
        new = {k: v for k, v in it.fields.items() if k != "lot"}
        if "bags" in new and "kg" not in new:
            offer.pop("kg", None)          # "make it 8 bags": the amount is now 8 bags, not the old kg
        if "kg" in new and "bags" not in new:
            offer.pop("bags", None)
        offer.update(new)
        ref = self.reference_price()
        if offer.get("price") and ref and not (ref / 3 <= offer["price"] <= ref * 3):
            bad = offer.pop("price")
            self.send(ph, self.tr(p, "unusual_price", bad=money(bad), ref=money(ref)))
        if offer.get("kg") and offer["kg"] > 50000 or offer.get("bags") and offer["bags"] > 1000:
            self.set_convo(ph, {"ask": "kg", "offer": {}})
            self.send(ph, self.tr(p, "too_large"))
            return
        if not offer.get("kg") and not offer.get("bags"):
            self.set_convo(ph, {"ask": "kg", "offer": offer})
            self.send(ph, self.tr(p, "how_much"))
            return
        pickup = offer.get("pickup") or p.get("pickup_point")
        if not pickup:
            self.set_convo(ph, {"ask": "pickup", "offer": offer})
            self.send(ph, self.tr(p, "ask_pickup"))
            return
        offer["pickup"] = pickup
        kg = offer.get("kg") or offer["bags"] * self.s.bag_kg
        bags = offer.get("bags") or max(1, round(kg / self.s.bag_kg))
        extra = self.tr(p, "check_grade", g=offer["grade"]) if offer.get("grade") else ""
        price = (self.tr(p, "asking", p=money(offer["price"])) if offer.get("price")
                 else self.tr(p, "any_price") if offer.get("any") else self.tr(p, "no_min"))
        self.set_convo(ph, {"ask": "confirm", "offer": {k: v for k, v in offer.items() if k != "topic"}})
        tip = self.talk.suggestion(p, offer)
        self.send(ph, self.tr(p, "check", kg=f"{kg:,.0f}", bags=f"{bags} bag{'' if bags == 1 else 's'}" if self.lang_of(p) == "en"
                              else f"saku {bags}", extra=extra, price=price, pickup=pickup, tip=(tip + "\n\n") if tip else ""))
        if offer.get("topic"):          # "200 kg - will it rain on Thursday?": answer that too
            self.send(ph, self.talk.answer(p, offer["topic"], state.get("_text", ""), f"{p['id']}:{state.get('_text', '')}"))

    def _edit(self, p, it: Intent) -> None:
        l = self.lot(it.fields["lot"])
        if not l or l["farmer_id"] != p["id"]:
            self.send(p["phone"], self.tr(p, "lot_not_found"))
            return
        if l["status"] != "offered":
            self.send(p["phone"], self.tr(p, "no_change", code=l["code"]))
            return
        f = it.fields
        kg = f.get("kg") or (f["bags"] * self.s.bag_kg if f.get("bags") else l["kg"])
        bags = f.get("bags") or (max(1, round(kg / self.s.bag_kg)) if f.get("kg") else l["bags"])
        dry = f.get("dryness", l["dryness"])
        price = None if f.get("any") else f.get("price", l["ask_price"])
        grade = l.get("photo_grade") or self.prelim_grade(p, dry, f.get("grade") or l.get("stated_grade"))
        self.db.x("UPDATE lots SET kg=?, bags=?, dryness=?, ask_price=?, prelim_grade=?, advice_sent=0, updated_at=? "
                  "WHERE id=?", (kg, bags, dry, price, grade, self.nows(), l["id"]))
        self.send(p["phone"], self.tr(p, "updated", code=l["code"], kg=f"{kg:,.0f}",
                                      ask=f", minimum {money(price)}/kg" if price else ", any price"))

    def _confirm_offer(self, p, state: dict) -> None:
        w = self.week()
        l = self.create_lot(self.participant(p["id"]), w, state["offer"])
        self.set_convo(p["phone"], {})
        if w["phase"] not in ("intake", "pre"):
            # Offers are welcome any day; after intake close they wait for next week's auction.
            self.send(p["phone"], self.tr(p, "saved_next", code=l["code"]))
            return
        tot = sum(v["kg"] for v in self.pool_totals(w["id"]).values())
        from .talk import when
        others = max(0, tot - l["kg"])
        self.send(p["phone"], self.tr(p, "saved", code=l["code"], kg=f"{others:,.0f}",
                                      others=f", with {others:,.0f} kg from your neighbours so far" if others else
                                      " - you're the first this week",
                                      bid=when(self, self.times(w)["bidding_open"]))
                  + (self.tr(p, "saved_photo") if not l.get("photo_grade") and not l.get("photo_file") else ""))

    def _vote_open(self, l: dict) -> datetime | None:
        """The vote close time if this lot's vote is still open, else None."""
        au = self.db.one("SELECT * FROM auctions WHERE id=?", (l["auction_id"],)) if l.get("auction_id") else None
        if not au or au["status"] != "vote":
            return None
        vc = parse(json.loads(au["result"])["_pricing"]["vote_close"])
        return vc if self.now < vc else None

    def _vote(self, p, it: Intent) -> None:
        code = it.fields.get("lot")
        l = self.lot(code) if code else self.db.one(
            "SELECT * FROM lots WHERE farmer_id=? AND status='priced' ORDER BY id LIMIT 1", (p["id"],))
        if not l and it.intent == "no":
            # 'NO' with no code after an automatic YES: the farmer's lot in the auction still open for answers
            l = self.db.one("SELECT l.* FROM lots l JOIN auctions a ON a.id=l.auction_id WHERE l.farmer_id=? "
                            "AND l.status='yes' AND a.status='vote' ORDER BY l.id DESC LIMIT 1", (p["id"],))
        if not l and it.intent == "yes":
            # a farmer may take back a NO (accidental, or sent by someone else) while the vote is open
            l = self.db.one("SELECT * FROM lots WHERE farmer_id=? AND status='no' AND auction_id IS NOT NULL "
                            "ORDER BY updated_at DESC LIMIT 1", (p["id"],))
        if not l or l["farmer_id"] != p["id"]:
            self.send(p["phone"], self.tr(p, "no_price_waiting"))
            return
        vc = self._vote_open(l)
        if l["status"] == "yes" and it.intent == "no" and vc:
            # an automatic YES can be withdrawn for a short time only: after that the buyer is counting on the coffee,
            # and the time left in the vote goes to the second chance for other farmers
            if self.now > parse(l["updated_at"]) + timedelta(hours=self.s.guardrails.change_mind_hours):
                self.send(p["phone"], self.tr(p, "sold_final", code=l["code"]))
                return
        elif l["status"] not in ("priced", "no") or (l["status"] == "no" and (it.intent != "yes" or not vc)):
            self.send(p["phone"], self.tr(p, "no_price_waiting"))
            return
        if it.intent == "yes":
            code_pin = new_code(4)
            self.db.x("UPDATE lots SET status='yes', pickup_code=?, updated_at=? WHERE id=?", (code_pin, self.nows(), l["id"]))
            self.send(p["phone"], self.tr(p, "vote_yes", code=l["code"], p=money(l["offered_price"]), pin=code_pin))
        else:
            was_auto = l["status"] == "yes"                 # the minimum was met: an automatic YES taken back
            self.db.x("UPDATE lots SET status='no', pickup_code=NULL, updated_at=? WHERE id=?", (self.nows(), l["id"]))
            if was_auto:
                pen = self.s.guardrails.change_mind_penalty
                self.rep(p["id"], "auto_yes_withdrawn", -pen, l["code"])
                self.send(p["phone"], self.tr(p, "vote_no_auto", code=l["code"], pen=f"{pen:g}"))
                return
            until = self.tr(p, "vote_no_until", code=l["code"], t=f"{vc:%a %H:%M}") if vc else ""
            self.send(p["phone"], self.tr(p, "vote_no", code=l["code"], until=until))

    # ---------------- buyer messages
    def natural_buyer(self, p, text: str, it: Intent) -> Intent:
        """Buyers answer the way the demo shows: '2.81' while an auction is open is a bid, 'ok' or 'yes' while an
        award waits is a confirmation. Product and kg come from the message if given, else from the buyer's last bid
        or survey answer. The PIN is still required for both (checked after this)."""
        low = text.lower().strip()
        if it.intent == "unknown" and re.search(r"\b(where are we|status|what'?s happening|any news|update\??$|"
                                                 r"my (bid|order|win)s?\b)", low):
            return Intent("status", {}, 0.9, "rules")
        if it.intent == "unknown" and re.fullmatch(r"(ok|okay|yes|confirm(ed)?|agreed?|deal)( confirmed| thanks| thank you)?[.!]*|"
                                                   r"(yes|ok),? confirmed[.!]*|(thanks|thank you|great|noted)[.! ]*", low):
            if not re.match(r"(thanks|thank you|great|noted)", low) and self.db.val("SELECT COUNT(*) FROM allocations a JOIN auctions u ON u.id=a.auction_id WHERE a.buyer_id=? "
                           "AND a.confirmed=0 AND a.dropped=0 AND u.status='confirm'", (p["id"],)):
                return Intent("confirm", {}, 0.9, "rules")
        au = self.db.one("SELECT * FROM auctions WHERE status IN ('round1','round2') ORDER BY id DESC LIMIT 1")
        if not au or it.intent not in ("unknown", "bid", "demand"):
            return it
        if it.intent == "bid" and it.fields.get("book"):
            return it
        if au["status"] == "round2":
            mt = re.search(r"\b(?:take|buy|want|yes|ok)\b[^\d]*(\d+(?:\.\d+)?)\s*(?:kg|kgs|kilos?)?(?:\s*(?:of\s*)?(?:grade\s*)?([abc]\b|mixed|mix))?", low)
            if mt:
                last = (json.loads(au["plan"] or "{}").get("last_call") or {})
                g = (mt.group(2) or "").lower()
                book = ("blended" if g in ("mixed", "mix") else f"grade-{g.upper()}" if g else
                        (next(iter(last)) if len(last) == 1 else None))
                if book:
                    return Intent("bid", {"book": book, "price": (last.get(book) or {}).get("price") or 0, "kg": float(mt.group(1))}, 0.85, "rules")
        nums = re.findall(r"\$?\s*(\d+(?:\.\d+)?)\s*(kg|kgs|kilos?|t|tons?)?", low)
        prices = [float(n) for n, u in nums if not u and 0.3 <= float(n) <= 20]
        kgs = [float(n) * (1000 if u.startswith("t") else 1) for n, u in nums if u]
        if it.intent == "demand" and it.fields.get("items") and len(it.fields["items"]) == 1:
            g, k, pr = it.fields["items"][0]
            prices = [pr] if pr else prices
            kgs = [k] if k else kgs
            letter = g
        else:
            m = re.search(r"\b(?:grade\s*)?([abc])\b|\b(blend|mixed|mix|any)\b", low)
            letter = (m.group(1) or "").upper() if m and m.group(1) else ("any" if m else None)
        if len(prices) != 1:
            return it
        supply = self.open_supply(au["id"])
        last = self.db.one("SELECT * FROM bids WHERE auction_id=? AND buyer_id=? ORDER BY id DESC LIMIT 1", (au["id"], p["id"]))
        dem = self.db.one("SELECT * FROM demand WHERE week_id=? AND buyer_id=? ORDER BY kg DESC LIMIT 1", (au["week_id"], p["id"]))
        book = None
        if letter in ("A", "B", "C"):
            book = f"grade-{letter}" if f"grade-{letter}" in supply else "blended"
        elif letter == "any":
            book = "blended"
        elif last:
            book = last["book"]
        elif dem:
            g = dem["grade"] or "any"
            book = f"grade-{g}" if f"grade-{g}" in supply else "blended"
        elif len(supply) == 1:
            book = next(iter(supply))
        if not book or book not in supply:
            return it
        kg = kgs[0] if kgs else (last["kg"] if last and last["book"] == book else (dem["kg"] if dem else supply[book]))
        return Intent("bid", {"book": book, "price": prices[0], "kg": min(kg, supply[book])}, 0.85, "rules")

    def _in_buyer(self, p, it: Intent, state: dict) -> None:
        w = self.week()
        ph = p["phone"]
        if it.intent == "help":
            self.send(ph, f"Hi {p['name'].split()[0]}, just text me in your own words. To tell me what you need this week: "
                          f"'grade A, 2 tonnes, up to {(self.reference_price() or 2.85) * 1.05:.2f}'. When an auction is open, send your price "
                          f"and PIN, e.g. '{(self.reference_price() or 2.85):.2f} #PIN'. "
                          f"To accept a win: 'ok #PIN'. Ask 'where are we?' any time.")
            return
        low = (state.get("_text") or "").lower()
        if it.intent in ("demand", "bid") and w["phase"] not in ("pre", "intake") and \
                not self.db.val("SELECT 1 FROM auctions WHERE status IN ('round1','round2')") and \
                not re.search(r"\b(need|want|looking|order|up to|max|top|tonnes?|tons?|week)\b", low):
            last = self.db.one("SELECT * FROM auctions WHERE week_id=? AND status NOT IN ('planned','round1','round2') "
                               "ORDER BY id DESC LIMIT 1", (w["id"],))
            if last:                       # a price sent after bidding closed is a late bid, not next week's order
                close = parse(last["round2_close"] or last["round1_close"])
                self.send(ph, f"Bidding in {self.sale_words(last)} closed at {close:%H:%M}, so that price wasn't counted. "
                              f"I'll text you when the next auction opens.")
                return
        if it.intent == "demand" and it.fields.get("items"):
            return self.record_demand(p, it.fields["items"])
        if it.intent in ("other", "unknown") and re.search(r"\bsame as (last|previous) week\b|\bsame again\b|\bsame order\b", low):
            prev = self.db.one("SELECT week_id FROM demand WHERE buyer_id=? AND week_id<? ORDER BY week_id DESC LIMIT 1", (p["id"], w["id"]))
            if not prev:
                self.send(ph, "I don't have an earlier order from you yet. Tell me the grade, how much and your top price, "
                              "e.g. 'grade A, 2 tonnes, up to 2.90'.")
                return
            rows = self.db.q("SELECT grade, kg, price FROM demand WHERE buyer_id=? AND week_id=?", (p["id"], prev["week_id"]))
            return self.record_demand(p, [[r["grade"] or "any", r["kg"], r["price"]] for r in rows], "same as last week")
        if it.intent in ("other", "unknown") and re.search(r"\b(no need|nothing|none|not this week|no coffee|skip)\b", low):
            self.db.x("DELETE FROM demand WHERE week_id=? AND buyer_id=?", (w["id"], p["id"]))
            self.db.x("INSERT INTO demand(week_id,buyer_id,grade,kg,price,text,created_at) VALUES(?,?,?,?,?,?,?)",
                      (w["id"], p["id"], "any", 0.0, None, "nothing this week", self.nows()))
            self.send(ph, "Understood, nothing for you this week. You're still welcome to bid when the auction opens, "
                          "and you can change your mind any time.")
            return
        if it.intent == "bid" and it.fields.get("book"):
            return self._bid(p, it.fields)
        if it.intent == "confirm":
            rows = self.db.q("SELECT a.*, u.result FROM allocations a JOIN auctions u ON u.id=a.auction_id "
                             "WHERE a.buyer_id=? AND a.confirmed=0 AND a.dropped=0 AND u.status='confirm'", (p["id"],))
            # a win still held for the Operator (price below the reserve) was never announced: it cannot be confirmed yet
            rows = [a for a in rows if not ((json.loads(a["result"] or "{}").get(a["book"]) or {}).get("held"))]
            if not rows:
                self.send(ph, "You have nothing waiting for your OK right now.")
                return
            for a in rows:
                self.db.x("UPDATE allocations SET confirmed=1 WHERE id=?", (a["id"],))
            self.rep(p["id"], "confirmed_on_time", 2)
            total = sum(a["kg"] * a["price"] for a in rows)
            dep = total * self.s.guardrails.deposit_rate
            self.send(ph, f"Thank you, it's confirmed. The total is about {money(total)}. Please send the {money(dep)} deposit "
                          f"to Dure now and the rest before pickup. I'll text the final weights once the farmers have handed over.")
            return
        if it.intent == "status":
            self.send(ph, self.buyer_status(p))
            return
        text = state.get("_text", "") if isinstance(state, dict) else ""
        if re.search(r"(?<![\d.])\$?\d+(?:\.\d+)?(?![\d.])", text) and not self.db.val(
                "SELECT 1 FROM auctions WHERE status IN ('round1','round2')"):
            nxt = self.times(w).get("bidding_open")
            self.send(ph, "No auction is open for bids right now."
                          + (f" The next one opens {nxt:%a %H:%M}; I'll text you the lots." if nxt and nxt > self.now else
                             " I'll text you when the next one opens."))
            return
        if re.fullmatch(r"\W*(ok|okay|thanks|thank you|ok thanks|great|noted|good)\W*", low):
            self.send(ph, "You're welcome. I'll text you when there's news.")
            return
        ans = self.buyer_answer(p, low)
        if ans:
            self.send(ph, ans)
            return
        rp = self.reference_price() or 2.85
        self.send(ph, f"Sorry, I didn't catch that. To bid, send your price and PIN, e.g. '{rp:.2f} #PIN'. To tell me what "
                      f"you need this week: 'grade A, 1 tonne, up to {rp * 1.08:.2f}'. "
                      f"Or ask me where the market stands.")

    def buyer_status(self, p) -> str:
        """A plain-language answer to 'where are we?' for a buyer."""
        w = self.week()
        t = self.times(w)
        au = self.db.one("SELECT * FROM auctions WHERE status IN ('round1','round2','confirm') ORDER BY id DESC LIMIT 1")
        mine = self.db.q("SELECT a.*, u.status st FROM allocations a JOIN auctions u ON u.id=a.auction_id "
                         "WHERE a.buyer_id=? AND a.dropped=0 AND u.week_id=?", (p["id"], w["id"]))
        if au and au["status"] in ("round1", "round2"):
            close = parse(au["round2_close"] if au["status"] == "round2" and au["round2_close"] else au["round1_close"])
            bids = self.db.q("SELECT book, MAX(price) pr FROM bids WHERE auction_id=? AND buyer_id=? GROUP BY book",
                             (au["id"], p["id"]))
            yours = "; ".join(f"{self.book_words(b['book'])} at {money(b['pr'])}/kg" for b in bids)
            return (f"{self.sale_words(au).capitalize()} is open until {close:%a %H:%M}. "
                    + (f"Your bids: {yours}." if yours else "You haven't bid yet."))
        if mine:
            open_ = [a for a in mine if not a["confirmed"]]
            kg = sum(a["kg"] for a in mine)
            return (f"This week you've won {kg:,.0f} kg."
                    + (f" {len(open_)} win(s) still need your OK and PIN." if open_ else " Everything is confirmed; pickup details follow."))
        d = self.db.q("SELECT grade, kg, price FROM demand WHERE week_id=? AND buyer_id=? AND kg>0", (w["id"], p["id"]))
        nxt = t.get("bidding_open")
        when_ = f" Bidding opens {nxt:%a %H:%M}." if nxt and nxt > self.now else ""
        if d:
            return f"I have your order for this week ({self._demand_words(d)}).{when_}"
        return f"I don't have your order for this week yet.{when_} Tell me what you need, e.g. 'grade A, 2 tonnes, up to 2.90'."

    def buyer_answer(self, p, low: str) -> str | None:
        """Grounded answers to a buyer's questions: every number comes from this market. Nothing about other
        buyers is shared except how many there are."""
        w = self.week()
        t = self.times(w)
        first = p["name"].split()[0]
        if re.fullmatch(r"\W*(hi|hello|hey|good (morning|afternoon|evening)|bom dia|bondia)\W*(\w+)?\W*", low):
            return f"Hello {first}. " + self.buyer_status(p)
        if re.search(r"\b(other buyers?|who (else|is) (buying|bidding)|competitor|who bids)\b", low):
            n = self.db.val("SELECT COUNT(DISTINCT buyer_id) FROM demand WHERE week_id=? AND kg>0", (w["id"],))
            return (f"I don't share who else is buying; every buyer gets the same texts and the same rules. "
                    f"{n} buyer{'s' if n != 1 else ''} told me what they need this week.")
        if re.search(r"\b(discount|cheaper|negotiat|special price|better price|deal for me)\b", low):
            return ("Prices are set in the auction and are the same for every buyer of a product: there are no private "
                    "discounts. Send one sealed bid with what the coffee is worth to you; if you win, you pay the price you bid.")
        if re.search(r"\b(what do you have|how much coffee|supply|on offer|in the pool|coming this week|available)\b", low):
            pt = self.pool_totals(w["id"])
            tot = sum(v["kg"] for v in pt.values())
            if w["phase"] not in ("intake", "pre") or not tot:
                au = self.db.one("SELECT * FROM auctions WHERE status IN ('planned','round1','round2') ORDER BY id DESC LIMIT 1")
                if au:
                    sup = self.open_supply(au["id"])
                    return ("In " + self.sale_words(au) + ": " + "; ".join(f"{kg:,.0f} kg of {self.book_words(b)}" for b, kg in sorted(sup.items()))
                            + ".")
                return "Nothing is on offer right now. I'll text you when farmers start offering for the next auction."
            by = ", ".join(f"grade {g} {v['kg']:,.0f} kg" for g, v in sorted(pt.items()) if g)
            return (f"So far farmers have offered {tot:,.0f} kg ({by}). Offers close {t['intake_close']:%a %H:%M} and "
                    f"bidding opens {t['bidding_open']:%a %H:%M}.")
        if re.search(r"\b(price|how much (is|for)|per kg|rate)\b", low):
            from .pricing import estimate
            est = estimate(self).get("grades") or {}
            g = (re.search(r"\bgrade\s*([abc])\b|\b([abc])\s*grade\b", low) or [None])
            gs = [x.upper() for x in (g.groups() if hasattr(g, "groups") else []) if x] or [k for k in GRADES if k in est]
            parts = [f"grade {k} about {money(est[k]['price'])}/kg ({money(est[k]['low'])}-{money(est[k]['high'])})" for k in gs if k in est]
            if not parts:
                return "I don't have enough recent sales to give a baseline yet. The auction will set the price."
            return "Dure's baseline this week: " + "; ".join(parts) + ". It's an estimate from recent auctions and buyers' answers; the auction sets the real price."
        if re.search(r"\b(when|what time|what day)\b", low):
            if re.search(r"\b(pick ?up|collect|deliver)", low):
                return f"Pickup is {t['pickup']:%A} {self.s.schedule.pickup_window}; every sack is weighed and checked at intake."
            if re.search(r"\b(pay|invoice|deposit)", low):
                return "Pay the deposit when you confirm a win, and the rest before pickup. Your invoice follows the intake check."
            return (f"This cycle: offers close {t['intake_close']:%a %H:%M}, bidding opens {t['bidding_open']:%a %H:%M} "
                    f"and closes {t['round2_close']:%a %H:%M}, pickup {t['pickup']:%A}.")
        if re.search(r"\b(invoice|owe|balance|deposit|pay|payment)\b", low):
            from . import ledger
            due = 0.0
            for au in self.db.q("SELECT id FROM auctions WHERE status='done' ORDER BY id DESC LIMIT 6"):
                for inv in ledger.invoices(self, au["id"]):
                    if inv["buyer_id"] == p["id"]:
                        due += max(0.0, inv["balance"])
            return (f"You have {money(due)} still to pay to Dure." if due > 0.01 else "You have nothing to pay right now.") + \
                " Pay by bank transfer to Dure's account; the operator confirms it."
        if re.search(r"\b(grade|quality|moisture|defects?|check)\b", low):
            return ("Every lot is weighed and checked at intake: moisture, foreign matter and defects. The checked grade "
                    "decides what you pay; delivered weight can differ by up to 10%.")
        return None

    def _demand_words(self, items) -> str:
        out = []
        for r in items:
            g, kg, price = (r["grade"], r["kg"], r["price"]) if isinstance(r, dict) or hasattr(r, "keys") else r
            tn = float(kg) / 1000
            amt = (("1 tonne" if abs(tn - 1) < 0.05 else f"{tn:,.1f} tonnes".replace(".0 ", " ")) if float(kg) >= 1000
                   else f"{float(kg):,.0f} kg")
            out.append(f"{'any grade' if g in (None, 'any') else 'grade ' + g}, {amt}" + (f", up to {money(price)}/kg" if price else ""))
        return "; ".join(out)

    def record_demand(self, p, items: list, text: str = "") -> None:
        """A buyer's answer to the demand survey. A new answer replaces the buyer's earlier one this week."""
        w = self.week()
        self.db.x("DELETE FROM demand WHERE week_id=? AND buyer_id=?", (w["id"], p["id"]))
        for g, kg, price in items[:6]:
            self.db.x("INSERT INTO demand(week_id,buyer_id,grade,kg,price,text,created_at) VALUES(?,?,?,?,?,?,?)",
                      (w["id"], p["id"], g, float(kg), price, text[:200], self.nows()))
        desc = self._demand_words(items[:6])
        au_day = self.times(w)["round1_close"]
        self.send(p["phone"], f"Got it: {desc}. I'll build {au_day:%A}'s auction around that and text you when "
                              f"bidding opens. Just reply if it changes.")

    def demand_by_grade(self, week_id: int) -> dict:
        rows = self.db.q("SELECT COALESCE(grade,'any') g, SUM(kg) kg, COUNT(DISTINCT buyer_id) n, MAX(price) top "
                         "FROM demand WHERE week_id=? AND kg>0 GROUP BY g", (week_id,))
        return {r["g"]: {"kg": r["kg"], "buyers": r["n"], "top_price": r["top"]} for r in rows}

    def demand_survey(self, w: dict, reminder: bool = False) -> None:
        ex = "grade A, 2 tonnes, up to 2.90"
        answered = {r["buyer_id"] for r in self.db.q("SELECT DISTINCT buyer_id FROM demand WHERE week_id=?", (w["id"],))}
        from .planning import grows
        for b in self.db.q("SELECT * FROM participants WHERE role='buyer' AND active=1"):
            if (reminder and b["id"] in answered) or not grows(self, b, w.get("crop")):
                continue
            first = b["name"].split()[0]
            lead = (f"Hi {first}, a quick reminder: how much {self.s.crop} do you need this week?" if reminder else
                    f"Good morning {first}. How much {self.s.crop} do you need this week, and at what top price?")
            self.send(b["phone"], f"{lead} For example: '{ex}', or 'same as last week'. Your answer shapes the lots in "
                                  f"{self.times(w)['round1_close']:%A}'s auction.", self.s.buy_channel)

    def price_band(self, book: str) -> tuple[float, float] | None:
        """Accepted bid range per kg: 60% to 140% of the fair-price estimate (exchange-style price band)."""
        from .pricing import estimate
        est = estimate(self).get("grades", {})
        g = book[-1] if book.startswith("grade-") else "B"
        if g not in est:
            return None
        return round(est[g]["price"] * 0.6, 2), round(est[g]["price"] * 1.4, 2)

    def _bid(self, p, f: dict) -> None:
        au = self.db.one("SELECT * FROM auctions WHERE status IN ('round1','round2') ORDER BY id DESC LIMIT 1")
        if not au:
            pl = self.db.one("SELECT * FROM auctions WHERE status='planned' ORDER BY id DESC LIMIT 1")
            self.send(p["phone"], f"Bidding opens {parse(pl['opens_at']):%a %H:%M}. I'll text you the products and opening prices."
                      if pl and pl["opens_at"] else "No auction is open right now; I'll text you when the next one opens.")
            return
        book = f["book"]
        supply = self.open_supply(au["id"])
        if au["status"] == "round2":
            self._take(p, au, book, f)
            return
        # Buyers can set conditions, but cannot block individual farmers.
        if p.get("min_grade"):
            allowed = GRADES[:GRADES.index(p["min_grade"]) + 1]
            if book == "blended" or book.split("-")[1] not in allowed:
                self.send(p["phone"], f"You asked for grade {p['min_grade']} or better only, so I can't take a bid on {self.book_words(book)}.")
                return
        if book not in supply:
            self.send(p["phone"], f"There's no {self.book_words(book)} in this auction. On offer: {', '.join(self.book_words(b) for b in supply) or 'nothing'}.")
            return
        if not self.subscription_ok(p):
            self.send(p["phone"], f"Your Dure buyer subscription ({money(self.s.billing.buyer_monthly_fee)}/month) is not paid, "
                                  f"so I can't take bids yet. The Dure operator can help you sort it out.")
            self.alert(f"{p['name']} tried to bid without a paid subscription.", "warn")
            return
        # pre-trade price band: a bid far from this week's fair-price range is taken only when sent twice
        band = self.price_band(book)
        if band and not (band[0] <= f["price"] <= band[1]):
            key = f"bid_confirm:{p['id']}:{book}:{f['price']}"
            if not self.db.flag(key):
                self.db.set_flag(key, True, self.nows())
                self.send(p["phone"], f"{money(f['price'])}/kg for {self.book_words(book)} is far outside this week's range "
                                      f"({money(band[0])} to {money(band[1])}). If you meant it, send the same bid again.")
                return
        st = (json.loads(au["plan"] or "{}").get("start") or {}).get(book)
        if st and f["price"] < st["price"] - 1e-9:
            self.send(p["phone"], f"Bidding for {self.book_words(book)} starts at {money(st['price'])}/kg. "
                                  f"Please send a price at or above that.")
            return
        kg = min(float(f["kg"]), supply[book])
        self.db.x("INSERT INTO bids(auction_id,buyer_id,book,price,kg,round,created_at) VALUES(?,?,?,?,?,?,?)",
                  (au["id"], p["id"], book, f["price"], kg, 1, self.nows()))
        self.send(p["phone"], f"Got your sealed bid: {money(f['price'])}/kg for up to {kg:,.0f} kg of {self.book_words(book)}. "
                              f"If you win you pay that price. To change it, send a new bid before {parse(au['round1_close']):%a %H:%M}; "
                              f"the last one counts.")

    def _take(self, p, au: dict, book: str, f: dict) -> None:
        """Last call: the coffee left after the sealed bids goes to the buyers who bid, at their own bids, higher first."""
        last = (json.loads(au["plan"] or "{}").get("last_call") or {})
        if book not in last:
            book = next(iter(last)) if len(last) == 1 else book
        if book not in last:
            self.send(p["phone"], "Sealed bidding is closed. Still available to the buyers who bid, at their own bids: " + ("; ".join(
                f"{v['kg']:,.0f} kg of {self.book_words(b)}" for b, v in sorted(last.items())) or "nothing")
                + ". Reply 'take' with the kg and your PIN.")
            return
        lc = last[book]
        own = self.db.one("SELECT * FROM bids WHERE auction_id=? AND buyer_id=? AND book=? AND round=1 ORDER BY id DESC LIMIT 1",
                          (au["id"], p["id"], book))
        if not own:
            # more coffee goes only to the buyers who bid for it: waiting for leftovers without bidding must not pay
            self.send(p["phone"], f"Only buyers who placed a sealed bid for {self.book_words(book)} in this auction can buy more of it, "
                                  f"at their own bid. Bid in the next auction to take part.")
            return
        u = self.s.guardrails.unit_kg
        kg = min(float(f.get("kg") or lc["kg"]), lc["kg"])
        kg = (kg // u) * u if kg < lc["kg"] else kg
        if kg <= 0:
            self.send(p["phone"], f"Please send at least {u:,.0f} kg, e.g. 'take {u:,.0f}'.")
            return
        # one request per buyer and product (a new one replaces the old); the higher bids are served first when it closes
        self.db.x("DELETE FROM bids WHERE auction_id=? AND buyer_id=? AND book=? AND round=2", (au["id"], p["id"], book))
        self.db.x("INSERT INTO bids(auction_id,buyer_id,book,price,kg,round,created_at) VALUES(?,?,?,?,?,?,?)",
                  (au["id"], p["id"], book, own["price"], kg, 2, self.nows()))
        self.send(p["phone"], f"Noted: up to {kg:,.0f} kg more of {self.book_words(book)} at your bid, {money(own['price'])}/kg. "
                              f"Higher bids are served first; you'll hear how much is yours at {parse(au['round2_close']):%a %H:%M}.")

    # ---------------- driver and inspector messages
    def _in_driver(self, p, it: Intent, state: dict) -> None:
        from . import dispatch
        it.fields["_text"] = state.get("_text", "")
        dispatch.handle_driver(self, p, it)

    def _in_inspector(self, p, it: Intent, state: dict) -> None:
        if it.intent == "inspect":
            f = it.fields
            msg = self.inspect(f["lot"], f["kg"], f["moisture"], f["foreign"], f["splits"], p["id"])
            self.send(p["phone"], msg)
        else:
            self.send(p["phone"], "Inspector: INSPECT <lot> <kg> <moisture%> <foreign%> <splits%>")

    # ------------------------------------------------------------------ auctions
    def book_words(self, book: str) -> str:
        """'grade-A' -> 'grade A coffee', 'blended' -> 'mixed-grade coffee' (buyer texts never show book codes)."""
        if book.startswith("grade-"):
            return f"grade {book.split('-')[1]} {self.s.crop}"
        if book.startswith("contract-"):
            return f"grade {book.split('-')[1]} {self.s.crop} for fixed buyers"
        return f"mixed-grade {self.s.crop}"

    def sale_words(self, au: dict) -> str:
        """How buyers hear about an auction: 'Wednesday's coffee auction' or 'the quick coffee sale'."""
        if au.get("kind") == "express":
            return f"the quick {self.s.crop} sale"
        d = parse(au["round1_close"]) if au.get("round1_close") else self.now
        return f"{d:%A}'s {self.s.crop} auction"

    def auction_label(self, au: dict) -> str:
        w = self.db.one("SELECT label FROM weeks WHERE id=?", (au["week_id"],))
        return f"{w['label']}-{au['id']}"

    def assign_pools(self, lot_ids: list[int], week_id: int | None = None, contracts: dict | None = None) -> dict:
        """Design the products (books) of a deal: one open pool per grade, for every farmer.

        Lots already taken by standing orders stay in their contract product. Every other lot goes into the pool of
        its grade, so all buyers compete for the same coffee (no product is cut to one buyer's size, which would let
        buyers split the market between them) and every farmer of a grade is paid the same price per kg. A grade
        with too little coffee, or that no buyer asked for, is sold in the mixed lot instead.
        Returns the plan, which is stored with the deal and shown on the dashboard."""
        g = self.s.guardrails
        lots = [self.db.one("SELECT l.*, p.reputation rep FROM lots l JOIN participants p ON p.id=l.farmer_id WHERE l.id=?",
                            (lid,)) for lid in lot_ids]
        wid = week_id or (lots[0]["week_id"] if lots else None)
        demand = self.demand_by_grade(wid) if wid else {}
        pl = self.planner() if wid else None
        if pl and pl.ready and demand:      # what buyers will really take, from their record, not only what they said
            demand = pl.effective_demand(wid)
        surveyed = bool(demand)
        plan = {"surveyed": surveyed, "books": {}}
        for b, c in (contracts or {}).items():
            plan["books"][b] = dict(c, open=True)
        spot = [l for l in lots if l["pool"] != "contract"]
        pool = {l["id"]: "blended" for l in spot}
        for gr in GRADES:
            mine = [l for l in spot if l["prelim_grade"] == gr]
            if not mine:
                continue
            sup = sum(l["kg"] for l in mine)
            dem = (demand.get(gr) or {}).get("kg", 0)
            book = {"supply_kg": sup, "demand_kg": dem, "stated_kg": (demand.get(gr) or {}).get("stated_kg"),
                    "buyers": (demand.get(gr) or {}).get("buyers", 0), "top_price": (demand.get(gr) or {}).get("top_price")}
            # the survey sets expectations (and the opening price), not whether a grade is sold on its own: a grade
            # pool any buyer can bid on sells better than the same coffee hidden in a mixed lot
            if sup < g.min_book_kg:
                book.update(open=False, reason=f"only {sup:,.0f} kg of grade {gr}: sold in the mixed lot")
            else:
                for l in mine:
                    pool[l["id"]] = "grade"
                book.update(open=True, kg=sup, reason=f"all grade {gr} in one pool: every buyer bids for it, every farmer "
                                                      f"gets the same price per kg")
            plan["books"][f"grade-{gr}"] = book
        blended_kg = sum(l["kg"] for l in spot if pool[l["id"]] == "blended")
        plan["books"]["blended"] = {"open": blended_kg > 0, "kg": blended_kg, "supply_kg": blended_kg,
                                    "demand_kg": (demand.get("any") or {}).get("kg", 0),
                                    "buyers": (demand.get("any") or {}).get("buyers", 0),
                                    "top_price": (demand.get("any") or {}).get("top_price"),
                                    "reason": "the grades too small for their own pool, together, paid by grade weight"}
        for lid, pl_ in pool.items():
            self.db.x("UPDATE lots SET pool=? WHERE id=?", (pl_, lid))
        return plan

    # ------------------------------------------------------------------ standing orders (the contract market)
    def propose_standing_order(self, buyer_id: int, grade: str, kg: float, premium: float, note: str = "",
                               by: str = "operator") -> int:
        """A buyer's order for the same coffee every cycle at the fair price plus a premium. It is a money decision, so
        it only starts once a person approves it."""
        b = self.participant(buyer_id)
        if not b or b["role"] != "buyer":
            raise ValueError("not a buyer")
        if grade not in GRADES:
            raise ValueError("grade must be A, B or C")
        need = self.s.guardrails.buyer_fixed_reputation
        if (b["reputation"] or 0) < need and len((note or "").strip()) < 10:
            raise ValueError(f"{b['name']}'s reputation is {b['reputation']:.0f}; a fixed order needs {need:.0f} or more. "
                             f"To make an exception, write the reason (at least a few words) in the note.")
        kg = float(kg); premium = float(premium)
        if not (self.s.guardrails.unit_kg <= kg <= 5000):
            raise ValueError(f"kg per cycle must be between {self.s.guardrails.unit_kg:,.0f} and 5,000")
        if not (0 <= premium <= 0.15):
            raise ValueError("the premium must be between 0% and 15%")
        oid = self.db.x("INSERT INTO standing_orders(buyer_id,grade,kg,premium,status,created_at,note) VALUES(?,?,?,?,?,?,?)",
                        (buyer_id, grade, kg, premium, "proposed", self.nows(), (note or "")[:200]))
        self.operator.request_approval(
            "approve_standing_order", {"order_id": oid},
            f"{b['name']} wants a fixed order: {kg:,.0f} kg of grade {grade} {self.s.crop} every cycle at Dure's fair "
            f"price +{premium * 100:.0f}%. {'Reputation ' + format(b['reputation'], '.0f') + ' is under the ' + format(need, '.0f') + ' needed; exception: ' + (note or '').strip()[:120] + '. ' if (b['reputation'] or 0) < need else ''}Approve to start it from the next deal; it is filled first by farmers with a "
            f"reputation of {self.s.guardrails.premium_reputation:.0f}+, with {self.s.guardrails.newcomer_share * 100:.0f}% "
            f"kept for farmers new to Dure.", "rules")
        return oid

    def set_standing_order(self, oid: int, active: bool, by: str = "operator") -> None:
        o = self.db.one("SELECT * FROM standing_orders WHERE id=?", (oid,))
        if not o:
            return
        self.db.x("UPDATE standing_orders SET status=?, approved_by=? WHERE id=?",
                  ("active" if active else "ended", by[:40], oid))
        if active:
            self.send_to(o["buyer_id"], f"Your fixed order is on: {o['kg']:,.0f} kg of grade {o['grade']} {self.s.crop} "
                                        f"every cycle at Dure's fair price +{o['premium'] * 100:.0f}%. No bidding needed; "
                                        f"I'll text you the kg and price when each deal opens.")
        elif o["status"] == "active":
            self.send_to(o["buyer_id"], f"Your fixed order for grade {o['grade']} {self.s.crop} has ended. "
                                        f"You can still bid in every auction.")

    def newcomer(self, farmer_id: int) -> bool:
        n = self.db.val("SELECT COUNT(*) FROM settlements WHERE farmer_id=?", (farmer_id,)) or 0
        return n < self.s.guardrails.newcomer_sales

    def fill_contracts(self, aid: int, only: dict | None = None) -> dict:
        """Fill the active standing orders from this deal's lots before the auction opens.

        The farmers with a reputation at or above the threshold come first (highest first), so a good record leads
        to a steady buyer and a better price; a share of every order is kept for farmers new to Dure, so the standing
        orders never become a closed club. Each contract product is paid out like a pool: same grade, same price."""
        orders = self.db.q("SELECT * FROM standing_orders WHERE status='active' ORDER BY id")
        if not orders:
            return {}
        from .pricing import estimate
        est = estimate(self).get("grades", {})
        res = self.reserve()
        g = self.s.guardrails
        lots = self.db.q("SELECT l.*, p.reputation rep, p.strikes strikes FROM lots l JOIN participants p ON p.id=l.farmer_id "
                         "WHERE l.auction_id=? AND l.status='in_auction'", (aid,))
        out = {}
        for gr in GRADES:
            ords = [o for o in orders if o["grade"] == gr]
            fair = (est.get(gr) or {}).get("price")
            if not ords or not fair:
                continue
            want = sum(o["kg"] for o in ords)
            if only is not None and gr in only:                     # the operator fills less than the orders ask for
                want = max(0.0, min(want, float(only[gr])))
                if want <= 0:
                    continue
            mine = [l for l in lots if l["prelim_grade"] == gr]
            new = sorted([l for l in mine if self.newcomer(l["farmer_id"]) and not (l["strikes"] or 0)], key=lambda l: l["id"])
            good = sorted([l for l in mine if l["rep"] >= g.premium_reputation and l not in new], key=lambda l: (-l["rep"], l["id"]))
            chosen, cum, cum_new = [], 0.0, 0.0
            for l in new:                                           # the newcomers' share first, so it is never crowded out
                if cum_new + l["kg"] <= want * g.newcomer_share:
                    chosen.append(l); cum_new += l["kg"]
            cum = cum_new
            bag = self.s.bag_kg
            for l in good + [l for l in new if l not in chosen]:
                if cum + l["kg"] <= want * 1.05:
                    chosen.append(l); cum += l["kg"]
                elif want - cum >= bag:
                    # the order is filled by the sack: the sacks that fit are sold to it, the rest of the lot stays
                    # in the auction as its own lot
                    keep = int((want - cum) / bag) * bag
                    self._split_rest(l, keep, "in_auction")
                    chosen.append(dict(l, kg=keep)); cum += keep
            if not chosen:
                continue
            left = cum
            for o in ords:
                if left <= 0:
                    break
                price = round(max(fair * (1 + o["premium"]), res.get(gr, 0)), 2)
                take = min(o["kg"], left)
                left -= take
                self.db.x("INSERT INTO allocations(auction_id,buyer_id,book,price,kg,confirmed) VALUES(?,?,?,?,?,1)",
                          (aid, o["buyer_id"], f"contract-{gr}", price, take))
            if left > 0:                                            # the last sack's extra kg goes to the last order
                self.db.x("UPDATE allocations SET kg=kg+? WHERE id=(SELECT MAX(id) FROM allocations WHERE auction_id=? "
                          "AND book=?)", (left, aid, f"contract-{gr}"))
            for l in chosen:
                self.db.x("UPDATE lots SET pool='contract' WHERE id=?", (l["id"],))
            out[f"contract-{gr}"] = {"kg": cum, "supply_kg": cum, "demand_kg": want, "orders": len(ords),
                                     "newcomer_kg": cum_new, "fair": round(fair, 2),
                                     "reason": f"{len(ords)} fixed order(s) for {want:,.0f} kg; filled by reputation "
                                               f"{g.premium_reputation:.0f}+ first, {cum_new:,.0f} kg from farmers new to Dure"}
        return out

    def _split_rest(self, l: dict, keep: float, status: str, reason: str | None = None) -> str:
        """Keep `keep` kg on lot l; the rest becomes a new lot of the same farmer with this status. Returns its code."""
        bag = self.s.bag_kg
        rest = round(l["kg"] - keep, 3)
        code = self.next_lot_code()
        self.db.x("INSERT INTO lots(code,week_id,farmer_id,kg,bags,dryness,ask_price,prelim_grade,stated_grade,status,"
                  "pool,risk,auction_id,unsold_reason,created_at,updated_at) "
                  "SELECT ?,week_id,farmer_id,?,?,dryness,ask_price,prelim_grade,stated_grade,?,pool,risk,auction_id,?,"
                  "created_at,? FROM lots WHERE id=?",
                  (code, rest, max(1, int(round(rest / bag))), status, reason, self.nows(), l["id"]))
        self.db.x("UPDATE lots SET kg=?, bags=? WHERE id=?", (keep, max(1, int(round(keep / bag))), l["id"]))
        return code

    def open_supply(self, auction_id: int) -> dict:
        """The products buyers bid for (standing-order coffee is already sold)."""
        return {b: k for b, k in self.book_supply(auction_id).items() if not b.startswith("contract-")}

    def shrink_awards(self, auction_id: int, book: str, kg: float) -> None:
        """Coffee a farmer will not hand over after all (a no-show at pickup): the awards of that pool shrink by its kg,
        lowest price first, the same rule as when farmers say NO. Invoices already follow the coffee checked."""
        left = kg
        for a in self.db.q("SELECT * FROM allocations WHERE auction_id=? AND book=? AND confirmed=1 AND dropped=0 AND kg>0 "
                           "ORDER BY price, id DESC", (auction_id, book)):
            if left <= 1e-9:
                break
            cut = min(a["kg"], left)
            left -= cut
            self.db.x("UPDATE allocations SET kg=? WHERE id=?", (round(a["kg"] - cut, 3), a["id"]))

    def release_unpicked(self, codes: list[str]) -> int:
        """Sold coffee nobody picked up, given back to its farmer without a penalty (nobody knows whose fault it was):
        the awards follow the coffee there is, the farmer is told, and the cycle can close."""
        n = 0
        for c in codes:
            l = self.lot(c)
            if not l or l["status"] != "yes":
                continue
            self.db.x("UPDATE lots SET status='no', updated_at=? WHERE id=?", (self.nows(), l["id"]))
            self.shrink_awards(l["auction_id"], self.book_of(l), l["kg"])
            self.send_to(l["farmer_id"], self.tr(l["farmer_id"], "unpicked_released", lot=self.talk.describe(l)))
            n += 1
        return n

    def book_of(self, l: dict) -> str:
        if l["pool"] in ("grade", "contract"):
            return f"{l['pool']}-{l['prelim_grade']}"
        return "blended"

    def book_supply(self, auction_id: int) -> dict:
        out: dict = {}
        for l in self.db.q("SELECT * FROM lots WHERE auction_id=? AND status='in_auction'", (auction_id,)):
            b = self.book_of(l)
            out[b] = out.get(b, 0) + l["kg"]
        return out

    def open_auction(self, kind: str, lot_codes: list[str] | None = None, review: bool = False) -> int | None:
        """review=True (the scheduled main auction): the products and starting prices wait for the operator's review
        until the bidding time; otherwise (early or express auctions, tests) bidding opens now."""
        w = self.week()
        if lot_codes:
            lots = [self.lot(c) for c in lot_codes]
            lots = [l for l in lots if l and l["status"] == "offered"]
        else:
            lots = self.db.q("SELECT * FROM lots WHERE week_id=? AND status='offered'", (w["id"],))
        if not lots:
            return None
        t = self.times(w)
        if kind == "main":
            r1, r2 = max(t["round1_close"], self.now + timedelta(hours=1)), max(t["round2_close"], self.now + timedelta(hours=2))
        else:
            h = self.s.schedule.express_round_hours
            r1, r2 = self.now + timedelta(hours=h / 2), self.now + timedelta(hours=h)
        opens = None
        if kind == "main" and review:
            opens = max(t.get("bidding_open", self.now), self.now)
            if opens > self.now + timedelta(minutes=1) and r1 - opens < timedelta(hours=2):
                r1, r2 = opens + timedelta(hours=3), opens + timedelta(hours=6)
        planned = kind == "main" and opens and opens > self.now
        # an auction under way answers the questions that asked whether to open it early or postpone it: clear them, so
        # an "open the auction now, 6 h early" task does not wait in Alerts a day after the auction opened
        if kind == "main":
            self.db.x("UPDATE approvals SET status='cleared', resolved_at=?, resolved_by=? WHERE status='pending' AND "
                      "action IN ('early_auction','postpone_week')", (self.nows(), "Dure (auction opened)"))
        aid = self.db.x("INSERT INTO auctions(week_id,kind,status,round1_close,round2_close,opens_at) VALUES(?,?,?,?,?,?)",
                        (w["id"], kind, "planned" if planned else "round1", iso(r1), iso(r2), iso(opens) if opens else None))
        ids = [l["id"] for l in lots]
        self.db.x(f"UPDATE lots SET status='in_auction', auction_id=?, updated_at=? WHERE id IN ({','.join('?'*len(ids))})",
                  (aid, self.nows(), *ids))
        contracts = self.fill_contracts(aid) if kind == "main" else {}
        plan = self.assign_pools(ids, w["id"], contracts)
        plan["start"] = self.start_prices(aid, plan)
        if getattr(self, "operator", None):
            plan["brain"] = self.operator.conductor.plan_confidence(plan)
        self.db.x("UPDATE auctions SET plan=? WHERE id=?", (json.dumps(plan), aid))
        self.db.x("UPDATE weeks SET reserve=? WHERE id=?", (json.dumps(self.reserve()), w["id"]))
        if kind == "main":
            self.set_phase(w["id"], "auction")
        if planned:
            self.operator.request_approval("approve_auction_plan", {"auction_id": aid},
                                           f"{self.auction_label(self.db.one('SELECT * FROM auctions WHERE id=?', (aid,)))}: Dure has "
                                           f"designed the products and starting prices (confidence: {plan.get('brain', {}).get('level', 'n/a')}"
                                           + "".join(f"; {r}" for r in plan.get('brain', {}).get('reasons', [])[:2])
                                           + f"). Review and adjust them before {opens:%a %H:%M}; if nobody does, "
                                           f"bidding opens with Dure's plan.")
            from .talk import when
            tot, farms = sum(l["kg"] for l in lots), len({l["farmer_id"] for l in lots})
            for l in lots:
                self.send_to(l["farmer_id"], f"This week's pool is closed: {tot:,.0f} kg from {farms} farms, including "
                                             f"{self.talk.describe(l)}.\n\nBuyers bid {when(self, opens)}.\nI'll text you the price.")
            return aid
        self.announce_auction(aid)
        return aid

    def announce_auction(self, aid: int) -> None:
        au = self.db.one("SELECT * FROM auctions WHERE id=?", (aid,))
        kind, r1 = au["kind"], parse(au["round1_close"])
        plan = json.loads(au["plan"] or "{}")
        starts = plan.get("start", {})
        lots = self.db.q("SELECT * FROM lots WHERE auction_id=? AND status='in_auction'", (aid,))
        supply = self.open_supply(aid)
        mix = self.blend_mix(aid)
        mixw = ", ".join(f"{g} {v * 100:.0f}%" for g, v in sorted(mix.items()) if v >= 0.05)
        books = "\n".join(f"- {kg:,.0f} kg of {self.book_words(b)}" + (f" ({mixw})" if b == "blended" and mixw else "")
                          + (f", from {money(starts[b]['price'])}/kg" if starts.get(b) else "") for b, kg in sorted(supply.items()))
        sale = self.sale_words(au)
        ex = next(iter(sorted(supply)), "blended")
        exg = "" if len(supply) == 1 else (" mixed" if ex == "blended" else " " + ex.split("-")[1])
        exp = f"{(starts.get(ex) or {}).get('price') or self.reference_price() or 2.85:.2f}"
        for a in self.db.q("SELECT * FROM allocations WHERE auction_id=? AND book LIKE 'contract-%' AND dropped=0", (aid,)):
            self.send_to(a["buyer_id"], f"Your fixed order this cycle: {a['kg']:,.0f} kg of grade {a['book'][-1]} "
                                        f"{self.s.crop} at {money(a['price'])}/kg (Dure's fair price plus your premium). "
                                        f"Nothing to do; the farmers confirm by Friday and I'll text you the final kg.")
        if supply:
            for b in self.db.q("SELECT * FROM participants WHERE role='buyer' AND active=1"):
                lead = ("Rain is coming, so Dure is selling some coffee early." if kind == "express" else
                        f"{sale.capitalize()} is open.").replace("coffee", self.s.crop)
                self.send(b["phone"], f"{lead} On offer:\n{books}\nSend one sealed bid by {r1:%a %H:%M}: your price per kg, "
                                      f"the kg you want and your PIN, e.g. '{exp}{exg} 200kg #PIN'. Nobody sees your bid; "
                                      f"the highest prices are served first and each buyer pays the price they bid.")
        if kind == "express":           # a main auction was already announced to farmers when the pool closed
            from .talk import when
            for l in lots:
                self.send_to(l["farmer_id"], f"Rain is coming, so Dure opened a quick sale for {self.talk.describe(l)}.\n\n"
                                             f"Buyers bid until {when(self, parse(au['round2_close'] or au['round1_close']))}.\n"
                                             f"I'll text you the best price and you decide.")

    # ------------------------------------------------------------------ starting prices and the plan review
    def start_prices(self, aid: int, plan: dict) -> dict:
        """Opening price per product, with its reasons.

        fair  : this week's fair-price estimate for the product (grade, or kg-weighted grades for the mixed lot)
        asks  : farmers' minimum prices in the product, outliers (outside 60%-140% of fair) left out, kg-weighted
        start : a little under fair so buyers compete upward, never above fair (buyers stay free to bid what they
                think); the margin is smaller when competition is weak, so the price is held up; and not far under
                what most farmers asked, so most will say yes.
        """
        from .pricing import estimate
        est = estimate(self).get("grades", {})
        out = {}
        for book, kg in self.open_supply(aid).items():
            lots = [l for l in self.db.q("SELECT * FROM lots WHERE auction_id=? AND status='in_auction'", (aid,))
                    if self.book_of(l) == book]
            if not lots:
                continue
            fair_g = {g: est[g]["price"] for g in GRADES if g in est}
            if book == "blended":
                tot = sum(l["kg"] for l in lots) or 1
                fair = sum(fair_g.get(l["prelim_grade"], fair_g.get("B", 0)) * l["kg"] for l in lots) / tot if fair_g else None
            else:
                fair = fair_g.get(book[-1])
            if not fair:
                continue
            asks = [(l["ask_price"], l["kg"]) for l in lots if l["ask_price"]]
            kept = [(p, k) for p, k in asks if 0.6 * fair <= p <= 1.4 * fair]
            out_n = len(asks) - len(kept)
            ask_mid = None
            if kept:
                kept.sort(); half = sum(k for _, k in kept) / 2; acc = 0
                for p, k in kept:
                    acc += k
                    if acc >= half:
                        ask_mid = p; break
            pb = (plan.get("books") or {}).get(book, {})
            dem, buyers = pb.get("demand_kg") or 0, pb.get("buyers") or 0
            ratio = dem / kg if kg else 0
            comp = "strong" if ratio >= 1.0 and buyers >= 2 else "fair" if ratio >= 0.6 and buyers >= 1 else "weak"
            margin = {"strong": 0.06, "fair": 0.04, "weak": 0.02}[comp]
            start = fair * (1 - margin)
            if ask_mid:
                start = max(start, min(ask_mid * 0.98, fair))
            # never open above what most buyers said they would pay: the opening price is a starting line, and a line
            # most buyers cannot cross leaves the farmers with no bids at all
            g_ = None if book == "blended" else book[-1]
            tops = [r["price"] for r in self.db.q("SELECT price FROM demand WHERE week_id=(SELECT week_id FROM auctions "
                                                  "WHERE id=?) AND price IS NOT NULL AND kg>0" +
                                                  ("" if g_ is None else " AND COALESCE(grade,'any') IN (?, 'any')"),
                                                  (aid,) if g_ is None else (aid, g_))]
            cap = round(statistics.median(tops) * 0.97, 2) if tops else None
            if cap and start > cap:
                start = cap
            start = round(min(start, fair), 2)
            accept = sum(k for p, k in asks if p <= fair) + sum(l["kg"] for l in lots if not l["ask_price"])
            out[book] = {"price": start, "fair": round(fair, 2), "ask_mid": ask_mid, "outliers": out_n,
                         "competition": comp, "demand_kg": dem, "buyers": buyers, "kg": kg,
                         "accept_share": round(accept / kg, 2) if kg else None,
                         "buyer_cap": cap,
                         "why": f"fair {money(fair)}" + (f", farmers' middle ask {money(ask_mid)}" if ask_mid else ", no asks")
                                + (f", kept under buyers' stated prices (median less 3%: {money(cap)})" if cap and cap < fair else "")
                                + (f", {out_n} outlier ask(s) left out" if out_n else "") + f", {comp} competition"}
            pl = self.planner()
            if pl.ready:                    # learned buyers + simulated auction decide the opening price, inside the bounds
                fc = pl.forecast(book, fair, kg, seed=aid)
                if fc.get("p_sale"):
                    ai_start, ai_why = pl.opening_price(fair, fc, ask_mid)
                    if cap and ai_start > cap:
                        ai_start = cap                       # the rule line below already says why
                    o = out[book]
                    o.update(rule_price=o["price"], price=ai_start, ai=fc, by="Dure AI",
                             why=ai_why + "; " + o["why"],
                             accept_share=round((sum(k for p_, k in asks if p_ <= fc["p50"]) +
                                                 sum(l["kg"] for l in lots if not l["ask_price"])) / kg, 2) if kg else None)
        return out

    def planner(self):
        """Learned buyer behaviour, refitted from the market's own history (once per clock minute)."""
        from .ai.planner import Planner
        key = (self.nows(), self.db.val("SELECT COUNT(*) FROM bids"))
        if getattr(self, "_planner_key", None) != key:
            self._planner, self._planner_key = Planner(self).fit(), key
        return self._planner

    def plan_view(self, aid: int) -> dict:
        """Everything the plan review needs: products, their grade mix and kg, starting prices, demand, requests."""
        au = self.db.one("SELECT * FROM auctions WHERE id=?", (aid,))
        plan = json.loads(au["plan"] or "{}")
        lots = self.db.q("SELECT l.*, p.reputation rep, p.name fname FROM lots l JOIN participants p ON p.id=l.farmer_id "
                         "WHERE l.auction_id=? AND l.status='in_auction'", (aid,))
        books = {}
        for l in lots:
            b = books.setdefault(self.book_of(l), {"kg": 0.0, "mix": {"A": 0.0, "B": 0.0, "C": 0.0}, "lots": 0})
            b["kg"] += l["kg"]; b["mix"][l["prelim_grade"]] += l["kg"]; b["lots"] += 1
        # how much of each grade could go into its own product (eligible = any lot of that grade)
        movable = {g: sum(l["kg"] for l in lots if l["prelim_grade"] == g and l["pool"] != "contract") for g in GRADES}
        # every grade with spot coffee, whether or not it has its own pool right now (a grade folded into the mixed lot
        # keeps a row here, so the operator can give it its pool back)
        grades = {g: {"movable": movable[g], "own": sum(l["kg"] for l in lots if l["prelim_grade"] == g and l["pool"] == "grade")}
                  for g in GRADES if movable[g] > 0}
        dem = self.db.q("SELECT p.name buyer, d.grade, d.kg, d.price, d.text FROM demand d JOIN participants p ON p.id=d.buyer_id "
                        "WHERE d.week_id=? AND d.kg>0 ORDER BY p.name", (au["week_id"],))
        fixed = {}
        for o in self.db.q("SELECT grade, kg FROM standing_orders WHERE status='active'"):
            e = fixed.setdefault(o["grade"], {"kg": 0.0, "n": 0}); e["kg"] += o["kg"]; e["n"] += 1
        return {"id": aid, "label": self.auction_label(au), "status": au["status"], "opens_at": au["opens_at"], "orders": fixed,
                "approved_by": au["approved_by"], "approved_at": au["approved_at"], "books": books, "plan": plan.get("books", {}),
                "start": plan.get("start", {}), "brain": plan.get("brain"), "movable": movable, "grades": grades, "requests": dem,
                "spot_lots": [{"g": l["prelim_grade"], "kg": l["kg"], "farmer": l["farmer_id"], "name": l["fname"], "pool": l["pool"]}
                              for l in sorted((x for x in lots if x["pool"] != "contract"), key=lambda x: (-(x["rep"] or 0), x["id"]))], "total_kg": sum(l["kg"] for l in lots),
                "min_book_kg": self.s.guardrails.min_book_kg, "buyer_cap": self.s.guardrails.buyer_cap, "edited": plan.get("edited")}

    def edit_plan(self, aid: int, targets: dict, starts: dict, by: str, reset: bool = False) -> dict:
        """The operator's changes: kg per grade product (the rest of each grade goes to the mixed lot, so the total never
        changes) and starting prices. Products under the minimum size are folded into the mixed lot.

        A price the operator set stays set while other products change (only Dure's own suggestion is recalculated),
        unless it no longer fits the product's allowed band. reset=True goes back to Dure's first proposal."""
        au = self.db.one("SELECT * FROM auctions WHERE id=?", (aid,))
        if not au or au["status"] != "planned":
            raise ValueError("this auction can no longer be changed")
        plan = json.loads(au["plan"] or "{}")
        if reset:
            ids = [l["id"] for l in self.db.q("SELECT id FROM lots WHERE auction_id=? AND status='in_auction'", (aid,))]
            contracts = {b: v for b, v in (plan.get("books") or {}).items() if b.startswith("contract-")}
            fresh_plan = self.assign_pools(ids, au["week_id"], contracts)
            plan["books"] = fresh_plan["books"]
            plan["surveyed"] = fresh_plan.get("surveyed")
            targets, starts = {}, {}
            prev_start = {}
        else:
            prev_start = plan.get("start") or {}
        g_min = self.s.guardrails.min_book_kg
        cts = {k[-1]: max(0.0, float(v)) for k, v in targets.items() if k.startswith("contract-") and k[-1] in GRADES}
        if cts and not reset:
            # fixed orders: the operator fills each order grade with less than it asks for (never more). The released
            # coffee goes back to that grade's auction pool; the orders are filled again, earliest order first.
            for gr in cts:
                self.db.x("UPDATE lots SET pool='grade' WHERE auction_id=? AND status='in_auction' AND prelim_grade=? AND pool='contract'", (aid, gr))
                self.db.x("DELETE FROM allocations WHERE auction_id=? AND book=?", (aid, f"contract-{gr}"))
                plan.get("books", {}).pop(f"contract-{gr}", None)
            filled = self.fill_contracts(aid, only=cts)
            plan.setdefault("books", {}).update(filled)
            for gr in cts:                                          # a released grade too small for its own pool joins the mixed lot
                own = self.db.val("SELECT COALESCE(SUM(kg),0) FROM lots WHERE auction_id=? AND status='in_auction' AND prelim_grade=? AND pool='grade'", (aid, gr)) or 0
                if 0 < own < g_min:
                    self.db.x("UPDATE lots SET pool='blended' WHERE auction_id=? AND status='in_auction' AND prelim_grade=? AND pool='grade'", (aid, gr))
            targets = {k: v for k, v in targets.items() if not k.startswith("contract-")}
        if "blended" in targets and not reset:
            # the mixed lot is set directly: coffee leaving it goes back to each grade's own pool by that grade's share of
            # the mixed lot, and coffee joining it comes out of the grade pools by their share
            spot = self.db.q("SELECT * FROM lots WHERE auction_id=? AND status='in_auction' AND COALESCE(pool,'')<>'contract'", (aid,))
            own = {g: sum(l["kg"] for l in spot if l["prelim_grade"] == g and l["pool"] == "grade") for g in GRADES}
            inb = {g: sum(l["kg"] for l in spot if l["prelim_grade"] == g and l["pool"] != "grade") for g in GRADES}
            cur, total = sum(inb.values()), sum(own.values()) + sum(inb.values())
            d = cur - max(0.0, min(total, float(targets["blended"])))
            if d > 0 and cur > 0:
                give = {g: d * inb[g] / cur for g in GRADES}
                ok = [g for g in GRADES if own[g] + give[g] >= g_min]
                if not ok:                      # no grade gets enough on its share: all of it goes to the biggest one if that is enough
                    top = max(GRADES, key=lambda g: inb[g]); amt = min(d, inb[top])
                    give = {g: (amt if g == top else 0.0) for g in GRADES}
                    ok = [top] if own[top] + amt >= g_min else []
                elif len(ok) < len(GRADES):     # a share too small for its own pool moves to the grades that can use it
                    lost = sum(give[g] for g in GRADES if g not in ok)
                    room = {g: max(0.0, inb[g] - give[g]) for g in ok}
                    for g in ok:
                        give[g] += min(room[g], lost * room[g] / (sum(room.values()) or 1))
                targets = {**targets, **{f"grade-{g}": own[g] + (give[g] if g in ok else 0.0) for g in GRADES}}
            elif d < 0 and sum(own.values()) > 0:
                targets = {**targets, **{f"grade-{g}": own[g] * (1 + d / sum(own.values())) for g in GRADES}}
        for g in GRADES:
            if f"grade-{g}" not in targets:
                continue
            want = max(0.0, float(targets[f"grade-{g}"]))
            lots = self.db.q("SELECT l.*, p.reputation rep FROM lots l JOIN participants p ON p.id=l.farmer_id "
                             "WHERE l.auction_id=? AND l.status='in_auction' AND l.prelim_grade=? AND COALESCE(l.pool,'')<>'contract' "
                             "ORDER BY p.reputation DESC, l.id",
                             (aid, g))
            cum = 0.0
            for l in lots:
                take = want >= g_min and (cum + l["kg"] <= want * 1.05 or cum == 0)
                self.db.x("UPDATE lots SET pool=? WHERE id=?", ("grade" if take else "blended", l["id"]))
                cum += l["kg"] if take else 0
        fresh = self.start_prices(aid, plan)
        est_floor = {b: v["fair"] * 0.6 for b, v in fresh.items()}
        start = {}
        for b, v in fresh.items():
            s_ = dict(v)
            old_ = prev_start.get(b) or {}
            if b not in starts and old_.get("set_by") and est_floor[b] <= old_.get("price", 0) <= v["fair"] * 1.1:
                s_["price"], s_["set_by"] = old_["price"], old_["set_by"]      # the operator's own price stays
            if b in starts and starts[b] is not None:
                p = round(float(starts[b]), 2)
                if not (est_floor[b] <= p <= v["fair"] * 1.1):
                    raise ValueError(f"{b}: starting price must be between {money(est_floor[b])} and {money(v['fair'] * 1.1)}")
                s_["price"], s_["set_by"] = p, by
            start[b] = s_
        plan["start"] = start
        if reset:
            plan.pop("edited", None)
        else:
            plan["edited"] = {"by": by, "at": self.nows()}
        self.db.x("UPDATE auctions SET plan=? WHERE id=?", (json.dumps(plan), aid))
        return self.plan_view(aid)

    def approve_plan(self, aid: int, by: str) -> None:
        self.db.x("UPDATE auctions SET approved_by=?, approved_at=? WHERE id=? AND status='planned'", (by[:40], self.nows(), aid))

    def latest_bids(self, auction_id: int, book: str, exclude: set[int] = frozenset()) -> list[dict]:
        """Each buyer's sealed bid (the last one sent counts) and any last-call takes, best price first."""
        rows = self.db.q("SELECT * FROM bids WHERE auction_id=? AND book=? ORDER BY id", (auction_id, book))
        sealed: dict[int, dict] = {}
        takes = []
        for r in rows:
            if r["buyer_id"] in exclude:
                continue
            if r["round"] == 1:
                sealed[r["buyer_id"]] = r
            else:
                takes.append(r)
        return sorted(list(sealed.values()) + takes, key=lambda r: (-r["price"], r["round"], r["id"]))

    def allocate(self, bids: list[dict], supply_kg: float, cap: bool = True) -> list[tuple[int, float, float]]:
        """Pay-as-bid allocation of one product: (buyer, kg, price) with each buyer paying the price they bid.

        Highest price first, in units of unit_kg. In a first pass no buyer takes more than buyer_cap of the product
        when two or more buyers bid (one buyer cannot corner a grade); a second pass offers what is left to the
        capped buyers again, best price first, so the cap never leaves coffee unsold."""
        g = self.s.guardrails
        u = g.unit_kg
        left = supply_kg
        per: dict[int, float] = {}
        got = [0.0] * len(bids)
        limit = supply_kg * g.buyer_cap if cap and len({b["buyer_id"] for b in bids}) >= 2 else supply_kg
        for pas in (0, 1):
            for i, b in enumerate(bids):
                if left <= 1e-6:
                    break
                room = b["kg"] - got[i]
                if pas == 0:
                    room = min(room, limit - per.get(b["buyer_id"], 0))
                take = min(room, left)
                if take < left:                 # whole units, except the very last remainder of the product
                    take = (take // u) * u
                if take <= 0:
                    continue
                got[i] += take; left -= take
                per[b["buyer_id"]] = per.get(b["buyer_id"], 0) + take
        out = [(b["buyer_id"], got[i], b["price"]) for i, b in enumerate(bids) if got[i] > 0]
        # a sliver under one unit left over goes to the last buyer served, within the 10% delivery tolerance
        if 0 < left < u and out and left <= 0.1 * out[-1][1]:
            out[-1] = (out[-1][0], out[-1][1] + left, out[-1][2])
        merged: dict[tuple, float] = {}
        for bid, kg, pr in out:                # one row per buyer and price
            merged[(bid, pr)] = merged.get((bid, pr), 0) + kg
        return [(bid, kg, pr) for (bid, pr), kg in merged.items()]

    def end_round1(self, au: dict) -> None:
        """Sealed bidding is over. If coffee would be left unsold, offer it once at a fixed price (first come, first
        served) instead of a second round of bidding; otherwise clear now."""
        res = json.loads(self.db.val("SELECT reserve FROM weeks WHERE id=?", (au["week_id"],)) or "{}")
        plan = json.loads(au["plan"] or "{}")
        last = {}
        for book, kg in self.open_supply(au["id"]).items():
            al = self.allocate(self.latest_bids(au["id"], book), kg)
            sold = sum(k for _, k, _ in al)
            left = kg - sold
            if left < max(50.0, 2 * self.s.guardrails.unit_kg):
                continue
            # no new price: each buyer who bid may buy more at its own sealed bid (pay as bid, as before), so waiting
            # never beats bidding and nothing has to be guessed about how much the leftover is worth
            last[book] = {"kg": round(left), "price": None, "own_bid": True}
        if not au["round2_close"] or parse(au["round2_close"]) <= self.now:
            self.clear(au)
            return
        # the results come at the published time either way (round2_close), so the calendar never moves
        plan["last_call"] = last
        self.db.x("UPDATE auctions SET status='round2', plan=? WHERE id=?", (json.dumps(plan), au["id"]))
        if not last:
            return
        # only the buyers who bid hear of it, each with its own bid for the products it bid on
        for b in self.db.q("SELECT DISTINCT p.* FROM participants p JOIN bids x ON x.buyer_id=p.id AND x.auction_id=? AND x.round=1 "
                           "WHERE p.role='buyer' AND p.active=1", (au["id"],)):
            mine = {}
            for bk in last:
                r = self.db.one("SELECT * FROM bids WHERE auction_id=? AND buyer_id=? AND book=? AND round=1 ORDER BY id DESC LIMIT 1",
                                (au["id"], b["id"], bk))
                if r:
                    mine[bk] = r
            if not mine:
                continue
            lines = "\n".join(f"- {last[bk]['kg']:,.0f} kg of {self.book_words(bk)}: more at your bid, {money(r['price'])}/kg"
                              for bk, r in sorted(mine.items()))
            ex = sorted(mine)[0]
            exg = "" if len(last) == 1 else (" mixed" if ex == "blended" else " " + ex.split("-")[1])
            self.send(b["phone"], f"Sealed bids for {self.sale_words(au)} are in and some coffee is left. You can buy more at your own "
                                  f"bid until {parse(au['round2_close']):%a %H:%M}; the higher bids are served first:\n{lines}\n"
                                  f"Reply with the kg and your PIN, e.g. 'take 100{exg} #PIN'.")

    def clear(self, au: dict) -> None:
        """Pay-as-bid allocation per product; checks the reserve; opens the confirmation window.

        Standing-order products are already sold at their agreed price. The farmers of a product are paid its
        kg-weighted average price (the pool price), whichever buyer took their sacks."""
        res = json.loads(self.db.val("SELECT reserve FROM weeks WHERE id=?", (au["week_id"],)) or "{}")
        supply = self.book_supply(au["id"])
        result = {}
        for book, kg in supply.items():
            if book.startswith("contract-"):
                al = self.db.q("SELECT * FROM allocations WHERE auction_id=? AND book=? AND dropped=0", (au["id"], book))
                sold = sum(a["kg"] for a in al)
                result[book] = {"price": round(sum(a["kg"] * a["price"] for a in al) / sold, 2) if sold else None,
                                "sold_kg": sold, "supply_kg": kg, "contract": True, "bidders": len({a["buyer_id"] for a in al})}
                continue
            r = self._clear_book(au, book, kg, set())
            result[book] = r
            reserve = self.book_reserve(au["id"], book, res)
            r["reserve"] = reserve
            st = ((json.loads(au["plan"] or "{}").get("start") or {}).get(book) or {}).get("price")
            top: dict = {}
            for b in self.db.q("SELECT buyer_id, price FROM bids WHERE auction_id=? AND book=?", (au["id"], book)):
                top[b["buyer_id"]] = max(top.get(b["buyer_id"], 0), b["price"])
            if r["price"] and st and len(top) >= 3 and not r.get("held") and \
                    sum(1 for v in top.values() if v <= st * 1.01) / len(top) >= 0.8:
                # nearly every sealed bid sits on the opening price: buyers may have agreed not to compete. The
                # product waits for a person, who can accept it or keep the coffee for the next auction.
                r["held"] = True
                self.operator.request_approval(
                    "accept_below_reserve", {"auction_id": au["id"], "book": book, "why": "opening_price"},
                    f"{self.book_words(book)[:1].upper() + self.book_words(book)[1:]}: {len(top)} buyers, nearly all bidding "
                    f"the opening price {money(st)}/kg; they may have agreed not to compete. Accept {money(r['price'])}/kg "
                    f"or keep the coffee for the next auction.")
            elif r["price"] and reserve and r["price"] < reserve * (1 - self.s.guardrails.reserve_tolerance):
                r["held"] = True
                self.operator.request_approval(
                    "accept_below_reserve", {"auction_id": au["id"], "book": book},
                    f"{self.book_words(book)[:1].upper() + self.book_words(book)[1:]} sold at an average of {money(r['price'])}/kg in the auction, below the lowest price farmers should get ({money(reserve)}/kg). Accept it or keep the coffee for the next auction.")
        self.db.x("UPDATE auctions SET status='confirm', confirm_close=?, result=? WHERE id=?",
                  (iso(self.now + timedelta(minutes=self.s.schedule.confirm_minutes)), json.dumps(result), au["id"]))
        for book, r in result.items():
            if not r.get("held") and not r.get("contract"):
                self._notify_awards(au, book)

    def book_reserve(self, auction_id: int, book: str, res: dict) -> float | None:
        if not res:
            return None
        if book.startswith("grade-"):
            return res.get(book[-1])
        rows = self.db.q("SELECT prelim_grade g, SUM(kg) kg FROM lots WHERE auction_id=? AND pool='blended' "
                         "AND status='in_auction' GROUP BY g", (auction_id,))
        tot = sum(r["kg"] for r in rows) or 1
        # buyers pay a little less for a mixed lot than for the same grades sold apart (they sort it themselves)
        return round(sum(res.get(r["g"], 0) * r["kg"] for r in rows) / tot * 0.97, 2)

    def blend_mix(self, auction_id: int) -> dict:
        """Grade shares of the mixed lot, so buyers know what they bid on."""
        rows = self.db.q("SELECT COALESCE(photo_grade, prelim_grade) g, SUM(kg) kg FROM lots WHERE auction_id=? AND "
                         "pool='blended' AND status='in_auction' GROUP BY g", (auction_id,))
        tot = sum(r["kg"] for r in rows) or 1
        return {r["g"]: r["kg"] / tot for r in rows if r["g"]}

    def _clear_book(self, au: dict, book: str, supply_kg: float, exclude: set[int]) -> dict:
        self.db.x("DELETE FROM allocations WHERE auction_id=? AND book=? AND dropped=0", (au["id"], book))
        bids = self.latest_bids(au["id"], book, exclude)
        al = self.allocate(bids, supply_kg)
        for buyer_id, kg, price in al:
            self.db.x("INSERT INTO allocations(auction_id,buyer_id,book,price,kg) VALUES(?,?,?,?,?)",
                      (au["id"], buyer_id, book, price, kg))
        sold = sum(k for _, k, _ in al)
        return {"price": round(sum(k * p for _, k, p in al) / sold, 2) if sold else None,
                "low": min((p for _, _, p in al), default=None), "high": max((p for _, _, p in al), default=None),
                "sold_kg": sold, "supply_kg": supply_kg, "bidders": len({b["buyer_id"] for b in bids}),
                "top_share": round(max(sum(k for b_, k, _ in al if b_ == x) for x in {a[0] for a in al}) / sold, 2) if sold else None}

    def _notify_awards(self, au: dict, book: str) -> None:
        mins = self.s.schedule.confirm_minutes
        for a in self.db.q("SELECT * FROM allocations WHERE auction_id=? AND book=? AND dropped=0 AND confirmed=0",
                           (au["id"], book)):
            self.send_to(a["buyer_id"], f"Congratulations, you won {a['kg']:,.0f} kg of {self.book_words(book)} at "
                                        f"{money(a['price'])}/kg in {self.sale_words(au)}. Delivered weight can differ by up to 10%; "
                                        f"you pay only for what is delivered and checked. Reply 'ok' with your PIN within {mins} minutes "
                                        f"to confirm, e.g. 'ok #PIN'.")

    def resolve_reserve(self, auction_id: int, book: str, accept: bool) -> None:
        au = self.db.one("SELECT * FROM auctions WHERE id=?", (auction_id,))
        result = json.loads(au["result"])
        result[book]["held"] = False
        if accept:
            result[book]["accepted_below_reserve"] = True
            self.db.x("UPDATE auctions SET result=?, confirm_close=? WHERE id=?",
                      (json.dumps(result), iso(self.now + timedelta(minutes=self.s.schedule.confirm_minutes)), auction_id))
            self._notify_awards(au, book)
        else:
            result[book]["rejected"] = True
            self.db.x("UPDATE allocations SET dropped=1 WHERE auction_id=? AND book=?", (auction_id, book))
            self.db.x("UPDATE auctions SET result=? WHERE id=?", (json.dumps(result), auction_id))
            for b in {a["buyer_id"] for a in self.db.q("SELECT buyer_id FROM bids WHERE auction_id=? AND book=?",
                                                         (auction_id, book))}:
                self.send_to(b, f"No sale of {self.book_words(book)} this time: the bids stayed below the lowest price the farmers would accept. "
                                 f"I'll text you about the next auction.")

    def end_confirm(self, au: dict) -> None:
        """Drop unconfirmed awards, re-clear once without those buyers, then price the lots."""
        result = json.loads(au["result"])
        if any(r.get("held") for k, r in result.items() if not k.startswith("_")):
            return  # wait for the operator's decision on low prices
        dropped = self.db.q("SELECT * FROM allocations WHERE auction_id=? AND confirmed=0 AND dropped=0", (au["id"],))
        if dropped and not result.get("_reclear_done"):
            for a in dropped:
                self.db.x("UPDATE allocations SET dropped=1 WHERE id=?", (a["id"],))
                self.rep(a["buyer_id"], "no_confirm", -10, self.auction_label(au))
                self.send_to(a["buyer_id"], f"I didn't get your OK in time, so your win of {a['kg']:,.0f} kg of "
                                            f"{self.book_words(a['book'])} went to the next buyer. Bid again next time!")
            books = {a["book"] for a in dropped}
            excl = {a["buyer_id"] for a in dropped}
            supply = self.book_supply(au["id"])
            for book in books:
                confirmed_kg = self.db.val("SELECT COALESCE(SUM(kg),0) FROM allocations WHERE auction_id=? AND book=? "
                                           "AND confirmed=1 AND dropped=0", (au["id"], book))
                left = supply[book] - confirmed_kg
                keep = self.db.q("SELECT * FROM allocations WHERE auction_id=? AND book=? AND confirmed=1 AND dropped=0",
                                 (au["id"], book))
                excl_book = excl | {k["buyer_id"] for k in keep}
                bids = self.latest_bids(au["id"], book, excl_book)
                taken = self.allocate(bids, left, cap=False)
                for buyer_id, take, pr in taken:      # each pays what they bid; confirmed buyers keep their price
                    self.db.x("INSERT INTO allocations(auction_id,buyer_id,book,price,kg) VALUES(?,?,?,?,?)",
                              (au["id"], buyer_id, book, pr, take))
                rows = self.db.q("SELECT kg, price FROM allocations WHERE auction_id=? AND book=? AND dropped=0", (au["id"], book))
                tot = sum(r["kg"] for r in rows)
                price = round(sum(r["kg"] * r["price"] for r in rows) / tot, 2) if tot else None
                result.setdefault(book, {})["price"] = price
                reserve = result.get(book, {}).get("reserve")
                if price and reserve and price < reserve * (1 - self.s.guardrails.reserve_tolerance):
                    result[book]["held"] = True
                    result[book]["price"] = price
                    self.operator.request_approval(
                        "accept_below_reserve", {"auction_id": au["id"], "book": book},
                        f"After a buyer dropped out, {self.book_words(book)} re-cleared at {money(price)}/kg, below reserve {money(reserve)}/kg.")
                else:
                    self._notify_awards(au, book)
            result["_reclear_done"] = True
            self.db.x("UPDATE auctions SET result=?, confirm_close=? WHERE id=?",
                      (json.dumps(result), iso(self.now + timedelta(minutes=self.s.schedule.confirm_minutes)), au["id"]))
            return
        for a in dropped:   # second lapse: just drop
            self.db.x("UPDATE allocations SET dropped=1 WHERE id=?", (a["id"],))
            self.rep(a["buyer_id"], "no_confirm", -10, self.auction_label(au))
        self.price_lots(au)

    @staticmethod
    def blend_wavg(lots: list, weights: dict, bp: float) -> float:
        """The grade-weight average the mixed lot will be settled with (pay = pool price x weight / average), worked
        out over the lots whose minimum that pay meets. Settlement uses the lots that sold, so the minimum check uses
        the same rule: comparing with the grade B weight wrongly turned away coffee in a mixed lot of mostly grade C."""
        pool = [l for l in lots if l.get("kg")]
        if not pool or not bp:
            return weights.get("B") or 1.0
        avg = lambda xs: sum(weights[l["prelim_grade"]] * l["kg"] for l in xs) / (sum(l["kg"] for l in xs) or 1)
        w = avg(pool)
        for _ in range(8):                                     # settles in two or three rounds
            ok = [l for l in pool if not l.get("ask_price") or l["ask_price"] <= bp * weights[l["prelim_grade"]] / w + 1e-9]
            nw = avg(ok) if ok else w
            if abs(nw - w) < 1e-9:
                break
            w = nw
        return w or 1.0

    def _take_turns(self, au, book, lots, bp, weights, sold, gname):
        """Who sells when farmers offered more than buyers took ("turns" allocation): every sack of every farmer whose
        minimum the pool price meets stands in one line. Everyone's first sack comes before anyone's second; within a
        turn a farmer with a poor record (below poor_reputation) goes last, then the lower minimum goes first ("any price" counts as the pool's floor), then the better record, then a
        weekly draw. A lot that is only partly reached is split: the sacks reached are sold, the rest stays unsold."""
        import random
        res = json.loads(self.db.val("SELECT reserve FROM weeks WHERE id=?", (au["week_id"],)) or "{}")
        floor = self.book_reserve(au["id"], book, res) or 0.0
        draw = random.Random(f"{au['id']}:{book}")
        luck = {}
        why, sacks = {}, []
        bag = self.s.bag_kg
        turn_of: dict = {}                              # sacks each farmer already has in the line (across lots)
        tier: dict = {}                                 # 0 newcomer, 1 proven, 2 proven with a poor record
        ok = []
        bw = self.blend_wavg(lots, weights, bp) if book == "blended" else 1.0
        for l in sorted(lots, key=lambda x: x["id"]):
            est = bp * (weights[l["prelim_grade"]] / bw if book == "blended" else 1)
            if l["ask_price"] and l["ask_price"] > est + 1e-9:
                what = f"grade {l['prelim_grade']} coffee in the mixed lot" if book == "blended" else f"{gname} coffee"
                why[l["id"]] = f"The price for {what} ({money(est)}/kg) was below your minimum of {money(l['ask_price'])}/kg."
                continue
            ok.append(l)
        # the size of a turn follows the day: sold kg shared by the farmers who can sell, in 25 kg steps between
        # 25 kg and one sack, so a small sale reaches more farmers instead of a few whole sacks
        step = self.s.guardrails.unit_kg
        farmers = len({l["farmer_id"] for l in ok}) or 1
        unit = min(bag, max(step, int(sold / farmers / step) * step)) if self.s.guardrails.turn_unit == "auto" else bag
        for l in ok:
            luck.setdefault(l["farmer_id"], draw.random())
            n = max(1, int(round(l["kg"] / unit)))
            per = l["kg"] / n
            done = turn_of.get(l["farmer_id"], 0)
            turn_of[l["farmer_id"]] = done + n
            early = 1 if l.get("carried_from") else 0       # coffee carried from an unsold week stands one turn ahead
            for k in range(n):
                a = l["ask_price"] or floor
                band = self.s.guardrails.turn_band
                if band:
                    a = round(int((a + 1e-9) / band) * band, 4)  # minimums in the same band count as equal
                # until a farmer has sold through Dure a few times (newcomer_sales), their record says little: they
                # go first in each turn. After that a poor record (below poor_reputation) goes last.
                if l["farmer_id"] not in tier:
                    tier[l["farmer_id"]] = 0 if (self.newcomer(l["farmer_id"]) and not l.get("strikes")) else \
                        (2 if (l["rep"] if l["rep"] is not None else 50) < self.s.guardrails.poor_reputation else 1)
                poor = tier[l["farmer_id"]]
                sacks.append(((done + k + 1 - early), poor, a, -(l["rep"] or 0), luck[l["farmer_id"]], l["id"], per))
        sacks.sort()
        fid = {l["id"]: l["farmer_id"] for l in lots}
        # the line as it stood, for the dashboard: farmer, turn and kg of every share, in order (who got it follows
        # from what each farmer sold). Farmers whose minimum the price did not meet are not in it.
        self._last_line = {"unit": unit, "line": [[fid[lid], turn, round(kg, 2), poor] for turn, poor, ask, nrep, lk, lid, kg in sacks]}
        cap = sold * 1.10
        got, cum = {}, 0.0
        for turn, poor, ask, nrep, lk, lid, kg in sacks:
            if cum + kg > cap + 1e-6:
                continue
            got[lid] = got.get(lid, 0.0) + kg
            cum += kg
        chosen = []
        for l in lots:
            if l["id"] in why:
                continue
            g = round(got.get(l["id"], 0.0), 3)
            if g <= 0:
                why[l["id"]] = (f"Buyers took {sold:,.0f} kg of {gname} coffee and the pool had more. Everyone sells one sack "
                                f"per turn; your turn did not come this week.")
                continue
            if g < l["kg"] - 1e-6:                      # partly reached: the rest becomes its own unsold lot
                rest = round(l["kg"] - g, 3)
                code = self.next_lot_code()
                self.db.x("INSERT INTO lots(code,week_id,farmer_id,kg,bags,dryness,ask_price,prelim_grade,stated_grade,status,"
                          "pool,risk,auction_id,unsold_reason,created_at,updated_at) "
                          "SELECT ?,week_id,farmer_id,?,?,dryness,ask_price,prelim_grade,stated_grade,'unsold',pool,risk,auction_id,?,"
                          "created_at,? FROM lots WHERE id=?",
                          (code, rest, max(1, int(round(rest / bag))),
                           f"Buyers took part of your coffee; {rest:,.0f} kg was left when the turns ran out.", self.nows(), l["id"]))
                self.db.x("UPDATE lots SET kg=?, bags=? WHERE id=?", (g, max(1, int(round(g / bag))), l["id"]))
                self.send_to(l["farmer_id"], self.tr(l["farmer_id"], "partly_sold", sold=f"{g:,.0f}", rest=f"{rest:,.0f}"))
            chosen.append(l)
        return chosen, why

    def price_lots(self, au: dict) -> None:
        """Turn confirmed awards into per-lot prices and ask each farmer YES or NO."""
        result = json.loads(au["result"])
        weights = self._weights_from_auction(au, result)
        vote_close = (self.times(self.week())["vote_close"] if au["kind"] == "main"
                      else self.now + timedelta(hours=2))
        if vote_close <= self.now:
            vote_close = self.now + timedelta(hours=2)
        meta = {"weights": weights, "vote_close": iso(vote_close), "books": {}}
        for book in self.book_supply(au["id"]):
            allocs = self.db.q("SELECT * FROM allocations WHERE auction_id=? AND book=? AND confirmed=1 AND dropped=0",
                               (au["id"], book))
            sold = sum(a["kg"] for a in allocs)
            if not allocs:
                meta["books"][book] = {"price": None, "sold": 0}
            else:
                avg = sum(a["kg"] * a["price"] for a in allocs) / sold
                meta["books"][book] = {"price": round(avg, 2), "sold": sold}
            lots = self.db.q("SELECT l.*, p.reputation rep, p.strikes strikes FROM lots l JOIN participants p ON p.id=l.farmer_id "
                             "WHERE l.auction_id=? AND l.status='in_auction' ORDER BY l.risk DESC, l.id", (au["id"],))
            lots = [l for l in lots if self.book_of(l) == book]
            # who gets the sold kilograms when there is more coffee than buyers took: first the farmers whose minimum
            # the price already meets (they will say YES), then those with no minimum, then the rest; within each, a
            # reputation of the standing-order level or more first (a good record sells first), then the lots most
            # at risk of losing quality
            bp = meta["books"][book]["price"]
            bw = self.blend_wavg(lots, weights, bp) if book == "blended" else 1.0
            def _fits(l):
                if not bp:
                    return 1
                want = l["ask_price"]
                if want is None:
                    return 1
                est = bp * (weights[l["prelim_grade"]] / bw if book == "blended" else 1)
                return 0 if want <= est else 2
            # a farmer with a strike (a grade that did not match) goes behind everyone else, as in the turns rule:
            # the quality-risk score counts strikes (+10 each), so on its own it would sell their coffee first
            lots.sort(key=lambda l: (_fits(l), 1 if (l.get("strikes") or 0) else 0,
                                     0 if (l["rep"] or 0) >= self.s.guardrails.premium_reputation else 1,
                                     -((l["risk"] or 0) - 10 * (l.get("strikes") or 0)), l["id"]))
            cum, chosen, why = 0.0, [], {}
            cap = sold * 1.10                                   # within the buyers' ±10% delivery tolerance
            gname = {"blended": "mixed-grade"}.get(book, f"grade {book[-1]}" if book.startswith("grade-") else book)
            turns = self.s.guardrails.allocation == "turns"
            if turns and allocs:
                chosen, why = self._take_turns(au, book, lots, bp, weights, sold, gname)
                meta["books"][book].update(getattr(self, "_last_line", {}))
                lots = self.db.q("SELECT l.*, p.reputation rep FROM lots l JOIN participants p ON p.id=l.farmer_id "
                                 "WHERE l.auction_id=? AND l.status='in_auction' ORDER BY l.id", (au["id"],))
                lots = [l for l in lots if self.book_of(l) == book]
                ids = {c["id"] for c in chosen}
                chosen = [l for l in lots if l["id"] in ids]
                cum = sum(l["kg"] for l in chosen)
            for l in ([] if turns and allocs else lots):
                if allocs and cum + l["kg"] <= cap:
                    chosen.append(l); cum += l["kg"]
                elif not allocs:
                    why[l["id"]] = f"No buyer bid for {gname} coffee in this auction."
                else:
                    left = max(0.0, cap - cum)
                    why[l["id"]] = (f"Buyers took {sold:,.0f} kg of {gname} coffee and the pool had more. "
                                    + (f"Only {left:,.0f} kg was left when your turn came, too little for your "
                                       f"{l['kg']:,.0f} kg (sacks are not split)." if left >= 1 else
                                       "Lots ahead in line filled it: first those whose minimum the price met, then "
                                       "farmers without a warning, then reputation 70+, then the lots most at risk of "
                                       "losing quality."))
            wavg = (sum(weights[l["prelim_grade"]] * l["kg"] for l in chosen) / cum) if cum else 1.0
            meta["books"][book]["wavg"] = wavg
            for l in lots:
                if l in chosen:
                    p = meta["books"][book]["price"]
                    if book == "blended":
                        p = round(p * weights[l["prelim_grade"]] / wavg, 2)
                    est = p * l["kg"]
                    if (l["ask_price"] and p >= l["ask_price"]) or (turns and not l["ask_price"]):
                        # the farmer's minimum is a standing order: met, so it is a YES without another text
                        pin = new_code(4)
                        self.db.x("UPDATE lots SET status='yes', offered_price=?, pickup_code=?, updated_at=? WHERE id=?",
                                  (p, pin, self.nows(), l["id"]))
                        until = min(vote_close, self.now + timedelta(hours=self.s.guardrails.change_mind_hours))
                        self.send_to(l["farmer_id"], self.tr(l["farmer_id"], "auto_yes", code=l["code"], p=money(p),
                                                             ask=money(l["ask_price"]) if l["ask_price"] else "any price", est=money(est), pin=pin,
                                                             t=f"{until:%a %H:%M}"))
                        continue
                    self.db.x("UPDATE lots SET status='priced', offered_price=?, updated_at=? WHERE id=?",
                              (p, self.nows(), l["id"]))
                    self.send_to(l["farmer_id"], self.tr(l["farmer_id"], "priced", code=l["code"], p=money(p),
                                                         g=l["prelim_grade"], est=money(est), t=f"{vote_close:%a %H:%M}"))
                else:
                    self.db.x("UPDATE lots SET status='unsold', unsold_reason=?, updated_at=? WHERE id=?",
                              (why.get(l["id"]), self.nows(), l["id"]))
                    self.send_to(l["farmer_id"], self.tr(l["farmer_id"], "unsold", code=l["code"],
                                                         why=why.get(l["id"], "")))
        result["_pricing"] = meta
        self.db.x("UPDATE auctions SET status='vote', result=? WHERE id=?", (json.dumps(result), au["id"]))
        if au["kind"] == "main":
            self.set_phase(au["week_id"], "vote")

    def _weights_from_auction(self, au: dict, result: dict) -> dict:
        w = dict(self.grade_weights())
        pa = result.get("grade-A", {}).get("price")
        got = {g: result.get(f"grade-{g}", {}).get("price") for g in GRADES}
        if pa and all(got.values()):
            w = {g: round(got[g] / pa, 3) for g in GRADES}
            self.db.set_flag("grade_weights", w, self.nows())
        return w

    def vote_reminders(self, au: dict) -> int:
        n = 0
        for l in self.db.q("SELECT * FROM lots WHERE auction_id=? AND status='priced'", (au["id"],)):
            self.send_to(l["farmer_id"], self.tr(l["farmer_id"], "reminder", code=l["code"], p=money(l["offered_price"])))
            n += 1
        return n

    def start_backfill(self, au: dict) -> bool:
        """Offer kilograms that farmers declined to unsold lots in the same book, at the same price.

        The price is never higher than the clearing price, so voting NO to wait for a backfill
        never pays (the strategic-NO problem in the original design)."""
        result = json.loads(au["result"])
        meta = result["_pricing"]
        offered = False
        for book in meta["books"]:
            allocs = self.db.q("SELECT * FROM allocations WHERE auction_id=? AND book=? AND confirmed=1 AND dropped=0",
                               (au["id"], book))
            if not allocs:
                continue
            awarded = sum(a["kg"] for a in allocs)
            yes_kg = sum(l["kg"] for l in self.db.q("SELECT * FROM lots WHERE auction_id=? AND status='yes'", (au["id"],))
                         if self.book_of(l) == book)
            gap = awarded - yes_kg
            if gap <= 0:
                continue
            asked = set(result.get("_backfill_asked", []))          # a farmer who let one offer pass is not asked again
            cands = [l for l in self.db.q("SELECT l.*, p.reputation rep FROM lots l JOIN participants p ON p.id=l.farmer_id "
                                          "WHERE l.auction_id=? AND l.status='unsold' ORDER BY l.risk DESC, l.id",
                                          (au["id"],)) if self.book_of(l) == book and l["code"] not in asked]
            turns = self.s.guardrails.allocation == "turns"
            if turns:
                # second chance, in the same order as the line: first the sacks whose minimum the price met (their turn
                # just ran out), then those whose minimum was higher than this week's price; within each, the lower
                # minimum and then the better record; a lot bigger than the gap offers the sacks that fit
                bp = meta["books"][book]["price"] or 0
                cands.sort(key=lambda l: (1 if (l["ask_price"] or 0) > bp + 1e-9 else 0, l["ask_price"] or 0, -(l["rep"] or 0), l["id"]))
            for l in cands:
                if gap <= 0:
                    break
                step = self.s.guardrails.unit_kg if turns else self.s.bag_kg
                if l["kg"] > gap * 1.05:
                    if not turns or gap < step:
                        continue
                    keep = int(gap // step) * step
                    rest = round(l["kg"] - keep, 3)
                    code = self.next_lot_code()
                    self.db.x("INSERT INTO lots(code,week_id,farmer_id,kg,bags,dryness,ask_price,prelim_grade,stated_grade,status,"
                              "pool,risk,auction_id,unsold_reason,created_at,updated_at) SELECT ?,week_id,farmer_id,?,?,dryness,"
                              "ask_price,prelim_grade,stated_grade,'unsold',pool,risk,auction_id,unsold_reason,created_at,? "
                              "FROM lots WHERE id=?", (code, rest, max(1, int(round(rest / self.s.bag_kg))), self.nows(), l["id"]))
                    self.db.x("UPDATE lots SET kg=?, bags=? WHERE id=?", (keep, max(1, int(round(keep / self.s.bag_kg))), l["id"]))
                    l = dict(l, kg=keep)
                price = meta["books"][book]["price"]
                if book == "blended":
                    price = round(price * meta["weights"][l["prelim_grade"]] / meta["books"][book]["wavg"], 2)
                self.db.x("UPDATE lots SET status='priced', offered_price=?, updated_at=? WHERE id=?", (price, self.nows(), l["id"]))
                self.send_to(l["farmer_id"], self.tr(l["farmer_id"], "backfill", code=l["code"], p=money(price)))
                gap -= l["kg"]
                offered = True
        result["_backfill_round"] = result.get("_backfill_round", 0) + 1
        if offered:
            meta["vote_close"] = iso(self.now + timedelta(minutes=90))
            now_asked = [l["code"] for l in self.db.q("SELECT code FROM lots WHERE auction_id=? AND status='priced'", (au["id"],))]
            result["_backfill_lots"] = now_asked
            result["_backfill_asked"] = sorted(set(result.get("_backfill_asked", [])) | set(now_asked))
            self.db.set_flag(f"reminded:{meta['vote_close']}", True, self.nows())   # no reminder for this short window
        self.db.x("UPDATE auctions SET result=? WHERE id=?", (json.dumps(result), au["id"]))
        return offered

    def end_vote(self, au: dict) -> None:
        """No answer counts as NO; shortfalls get up to two second-chance rounds; buyers learn the final kg; trucks are tendered."""
        backfill = set(json.loads(au["result"]).get("_backfill_lots", []))
        for l in self.db.q("SELECT * FROM lots WHERE auction_id=? AND status='priced'", (au["id"],)):
            if l["code"] in backfill:      # an unanswered second-chance offer: the lot simply stays listed
                self.db.x("UPDATE lots SET status='unsold', offered_price=NULL, updated_at=? WHERE id=?", (self.nows(), l["id"]))
                continue
            self.db.x("UPDATE lots SET status='no', updated_at=? WHERE id=?", (self.nows(), l["id"]))
            self.send_to(l["farmer_id"], self.tr(l["farmer_id"], "no_answer", code=l["code"]))
        r0 = json.loads(au["result"])
        if r0.get("_backfill_round", 2 if r0.get("_backfill_done") else 0) < self.s.guardrails.backfill_rounds and \
                self.start_backfill(dict(au, result=json.dumps(r0))):
            return   # the vote stays open 90 more minutes for the second-chance offers
        shrunk: set = set()                 # buyers whose award the farmers' answers made smaller
        for book in {self.book_of(l) for l in self.db.q("SELECT * FROM lots WHERE auction_id=?", (au["id"],))}:
            yes_kg = sum(l["kg"] for l in self.db.q("SELECT * FROM lots WHERE auction_id=? AND status='yes'", (au["id"],))
                         if self.book_of(l) == book)
            allocs = self.db.q("SELECT * FROM allocations WHERE auction_id=? AND book=? AND confirmed=1 AND dropped=0 "
                               "ORDER BY price DESC, id", (au["id"], book))
            left = yes_kg
            for a in allocs:
                final = min(a["kg"], max(0.0, left))
                left -= final
                self.db.x("UPDATE allocations SET kg=? WHERE id=?", (final, a["id"]))
                pick = self.times(self.db.one("SELECT * FROM weeks WHERE id=?", (au["week_id"],)))["pickup"]
                what = self.book_words(book)
                if final < a["kg"]:
                    shrunk.add(a["buyer_id"])
                if final <= 0:
                    # the farmers kept all of it: nothing to collect and nothing to pay for this product
                    self.send_to(a["buyer_id"], f"The farmers have answered: they kept all {a['kg']:,.0f} kg of {what} you "
                                                f"won at {money(a['price'])}/kg, so there is nothing to collect or pay for it.")
                elif final < a["kg"]:
                    self.send_to(a["buyer_id"], f"The farmers have answered: {final:,.0f} kg of the {a['kg']:,.0f} kg of {what} "
                                                f"you won is yours, at {money(a['price'])}/kg. Pickup is {pick:%A}, and every "
                                                f"sack is weighed and checked at intake.")
                else:
                    self.send_to(a["buyer_id"], f"All set: the farmers confirmed all {final:,.0f} kg of {what} at "
                                                f"{money(a['price'])}/kg. Pickup is {pick:%A}, and every sack is weighed "
                                                f"and checked at intake.")
        # what each buyer whose award shrank now owes: they were told a total when they confirmed, before the farmers
        # answered, and paying that old total is why most deals ended with refunds of 15 to 20% of what came in
        if shrunk:
            from . import ledger
            for inv in ledger.invoices(self, au["id"]):
                if inv["buyer_id"] not in shrunk:
                    continue
                due = round(inv["total"] - inv["received"], 2)
                self.send_to(inv["buyer_id"], f"Your total for this deal is now about {money(inv['total'])}"
                                              + (f" and you have paid {money(inv['received'])}" if inv["received"] > 0.004 else "")
                                              + (f": please send {money(due)} before pickup." if due > 0.004 else
                                                 ": nothing more is due, and what you paid over comes back after the check."
                                                 if inv["received"] > 0.004 else "."))
        self.db.x("UPDATE auctions SET status='done' WHERE id=?", (au["id"],))
        from . import dispatch
        lots = self.db.q("SELECT * FROM lots WHERE auction_id=? AND status='yes'", (au["id"],))
        if lots:
            close = (self.times(self.week())["tender_close"] if au["kind"] == "main" else self.now + timedelta(hours=2))
            if close <= self.now:
                close = self.now + timedelta(hours=2)
            dispatch.tender_for_lots(self, au["week_id"], lots, close, urgent=au["kind"] == "express")
        if au["kind"] == "main":
            self.set_phase(au["week_id"], "tender")

    # ------------------------------------------------------------------ inspection & settlement
    def grade_of(self, moisture: float, foreign: float, splits: float) -> str | None:
        g = self.s.grades
        for gr in GRADES:
            if moisture <= g.moisture[gr] and foreign <= g.foreign[gr] and splits <= g.splits[gr]:
                return gr
        return None

    def price_for(self, l: dict, grade: str) -> float:
        au = self.db.one("SELECT * FROM auctions WHERE id=?", (l["auction_id"],))
        meta = json.loads(au["result"])["_pricing"]
        w = meta["weights"]
        book = self.book_of(l)
        if book == "blended":
            b = meta["books"]["blended"]
            return round(b["price"] * w[grade] / b["wavg"], 2)
        if book.startswith("contract-") and grade == l["prelim_grade"] and meta["books"].get(book, {}).get("price"):
            return meta["books"][book]["price"]
        own = meta["books"].get(f"grade-{grade}", {}).get("price")
        if own:
            return own
        return round(l["offered_price"] * w[grade] / w[l["prelim_grade"]], 2)

    def inspect(self, code: str, kg: float, moisture: float, foreign: float, splits: float,
                inspector_id: int | None = None) -> str:
        l = self.lot(code)
        if not l or l["status"] not in ("yes", "picked"):
            return f"{code}: not expected at intake."
        if not (0 < kg <= l["kg"] * 1.5 and 0 <= moisture <= 40 and 0 <= foreign <= 100 and 0 <= splits <= 100):
            return f"{code}: values out of range, please re-enter."
        grade = self.grade_of(moisture, foreign, splits)
        sample = f"{code}-{new_code(4)}"
        buyer = self.db.val("SELECT buyer_id FROM allocations WHERE auction_id=? AND book=? AND dropped=0 AND kg>0 "
                            "ORDER BY price DESC LIMIT 1", (l["auction_id"], self.book_of(l)))
        self.db.x("INSERT INTO inspections(lot_id,inspector_id,weight_kg,moisture,foreign_pct,splits_pct,grade,sample_code,"
                  "buyer_id,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                  (l["id"], inspector_id, kg, moisture, foreign, splits, grade, sample, buyer, self.nows()))
        if grade is None:
            self.db.x("UPDATE lots SET status='rejected', final_kg=?, updated_at=? WHERE id=?", (kg, self.nows(), l["id"]))
            m = self.s.measures
            why = (f"{m['moisture'].split(' (')[0].lower()} {moisture:g}, {m['foreign'].split(' (')[0].lower()} {foreign:g}, "
                   f"{m['splits'].split(' (')[0].lower()} {splits:g}")
            self.send_to(l["farmer_id"], self.tr(l["farmer_id"], "rejected", code=code, why=why, sample=sample))
            if l["dryness"] == "dry" and moisture > self.s.grades.moisture["B"]:
                self.operator.request_approval("apply_quality_penalty", {"lot": code},
                                               f"{code} reported dry but failed intake (moisture {moisture}%).")
            self.audit_inspectors()
            return f"{code} rejected. Sample {sample}."
        price = self.price_for(l, grade)
        amount = round(price * kg, 2)
        self.db.x("UPDATE lots SET status='inspected', final_grade=?, final_kg=?, updated_at=? WHERE id=?",
                  (grade, kg, self.nows(), l["id"]))
        self.db.x("INSERT OR REPLACE INTO settlements(week_id,lot_id,farmer_id,kg,price,amount,status) "
                  "VALUES(?,?,?,?,?,?,'pending')", (l["week_id"], l["id"], l["farmer_id"], kg, price, amount))
        self.send_to(l["farmer_id"], self.tr(l["farmer_id"], "inspected", code=code, kg=f"{kg:,.0f}", g=grade,
                                             amount=money(amount), p=money(price), sample=sample))
        # Penalties only where the farmer's own report was wrong (reported dry, measured wet).
        if l["dryness"] == "dry" and moisture > self.s.grades.moisture["B"]:
            self.operator.request_approval("apply_quality_penalty", {"lot": code},
                                           f"{code} reported dry but measured {moisture}% moisture at intake.")
        else:
            self.rep(l["farmer_id"], "fulfilled", 3, code)
            self.recover_strikes(l["farmer_id"])
        self.audit_inspectors()
        return f"{code}: grade {grade}, {kg:,.0f} kg, {money(amount)}. Sample {sample}."

    def audit_inspectors(self) -> list[dict]:
        """Flag an inspector whose downgrades are unusually frequent or fall on one buyer's lots."""
        rows = self.db.q("SELECT i.inspector_id, i.buyer_id, i.grade, l.prelim_grade FROM inspections i "
                         "JOIN lots l ON l.id=i.lot_id")
        if len(rows) < 10:
            return []
        def down(r):
            return r["grade"] is None or GRADES.index(r["grade"]) > GRADES.index(r["prelim_grade"])
        overall = sum(down(r) for r in rows) / len(rows)
        flags = []
        for ins in {r["inspector_id"] for r in rows}:
            mine = [r for r in rows if r["inspector_id"] == ins]
            rate = sum(down(r) for r in mine) / len(mine)
            if len(mine) >= 8 and rate > max(0.25, overall * 1.8):
                flags.append({"inspector_id": ins, "downgrade_rate": round(rate, 2), "overall": round(overall, 2)})
        known = set(self.db.flag("flagged_inspectors", []))
        for f in flags:
            if f["inspector_id"] not in known:
                self.alert(f"Inspector #{f['inspector_id']} downgrades {f['downgrade_rate']:.0%} of lots "
                           f"(all inspectors {f['overall']:.0%}). Review recent inspections.", "warn")
                known.add(f["inspector_id"])
        self.db.set_flag("flagged_inspectors", sorted(known), self.nows())
        return flags

    def report_cash(self, settlement_id: int) -> None:
        """A driver says cash was paid. It counts only after the farmer confirms with RECEIVED."""
        s = self.db.one("SELECT * FROM settlements WHERE id=?", (settlement_id,))
        if not s or s["status"] != "pending":
            return
        self.db.x("UPDATE settlements SET status='cash_reported' WHERE id=?", (settlement_id,))
        code = self.db.val("SELECT code FROM lots WHERE id=?", (s["lot_id"],))
        self.send_to(s["farmer_id"], self.tr(s["farmer_id"], "cash_reported", amount=money(s["amount"]), code=code))

    def mark_paid(self, settlement_id: int, method: str = "mobile money") -> None:
        s = self.db.one("SELECT * FROM settlements WHERE id=?", (settlement_id,))
        if not s or s["status"] in ("paid", "disputed"):
            return
        self.db.x("UPDATE settlements SET status='paid', method=?, paid_at=? WHERE id=?", (method, self.nows(), settlement_id))
        self.db.x("UPDATE lots SET status='settled', updated_at=? WHERE id=?", (self.nows(), s["lot_id"]))
        code = self.db.val("SELECT code FROM lots WHERE id=?", (s["lot_id"],))
        self.send_to(s["farmer_id"], self.tr(s["farmer_id"], "paid", amount=money(s["amount"]), code=code, method=method))

    # ------------------------------------------------------------------ deadlines
    def tick(self) -> None:
        """Advance every deadline that has passed. Judgement calls are left to the Operator."""
        now = self.now
        self.release_weekend()
        w = self.week()
        t = self.times(w)
        if w["phase"] == "pre" and now >= t["intake_close"]:
            self.set_phase(w["id"], "closed")      # started after this cycle's intake: wait for the next one
            w = self.week()
        elif w["phase"] == "pre" and now >= t["intake_open"]:
            self.open_intake(w)
            w = self.week()
        self.update_risk()
        remind_at = t["intake_open"] + (t["intake_close"] - t["intake_open"]) * 0.55
        if w["phase"] == "intake" and now >= remind_at and not self.db.flag(f"survey_reminder:{w['id']}"):
            self.db.set_flag(f"survey_reminder:{w['id']}", True, self.nows())
            self.demand_survey(w, reminder=True)
        if w["phase"] == "intake":
            for l in self.db.q("SELECT * FROM lots WHERE week_id=? AND status='offered' AND photo_file IS NULL "
                               "AND photo_grade IS NULL AND created_at<=?", (w["id"], iso(now - timedelta(hours=2)))):
                if not self.db.flag(f"photo_ask:{l['id']}"):
                    self.db.set_flag(f"photo_ask:{l['id']}", True, self.nows())
                    self.send_to(l["farmer_id"], self.tr(l["farmer_id"], "photo_ask"))
            t_ = self.times(w)
            if t_["intake_close"] - timedelta(hours=24) <= now < t_["intake_close"] and not self.db.flag(f"min_check:{w['id']}"):
                # a day before offers close: a farmer whose minimum is above this week's likely range hears it once,
                # so a minimum set without knowing the market can still be changed (nobody is pushed to change it)
                self.db.set_flag(f"min_check:{w['id']}", True, self.nows())
                try:
                    from .pricing import estimate
                    est = estimate(self).get("grades", {})
                except Exception:
                    est = {}
                for l in self.db.q("SELECT * FROM lots WHERE week_id=? AND status='offered' AND ask_price IS NOT NULL", (w["id"],)):
                    e = est.get(l["prelim_grade"])
                    if e and l["ask_price"] > e["high"]:
                        self.send_to(l["farmer_id"], self.tr(l["farmer_id"], "min_high", lot=self.talk.describe(l),
                                                             ask=money(l["ask_price"]), low=money(e["low"]), high=money(e["high"]),
                                                             close=f"{t_['intake_close']:%a %H:%M}"))
        day = now.strftime("%Y-%m-%d")
        if self.db.flag("retention_day") != day:     # once a day: erase old SMS text (data minimisation)
            cutoff = iso(now - timedelta(days=self.s.security.sms_retention_days))
            self.db.x("UPDATE messages SET text='[erased after retention period]', parsed=NULL "
                      "WHERE created_at<? AND text<>'[erased after retention period]'", (cutoff,))
            self.db.x("DELETE FROM convo WHERE updated_at<?", (cutoff,))
            self.db.set_flag("retention_day", day, self.nows())
        for au in self.db.q("SELECT * FROM auctions WHERE status='planned'"):
            if au["opens_at"] and now >= parse(au["opens_at"]):
                if not au["approved_by"]:
                    self.db.x("UPDATE auctions SET approved_by=?, approved_at=? WHERE id=?", ("Dure (no change by the deadline)", self.nows(), au["id"]))
                    self.alert(f"{self.auction_label(au)} opened with Dure's plan: nobody reviewed it before {parse(au['opens_at']):%a %H:%M}.", "info")
                for a in self.db.q("SELECT id FROM approvals WHERE status='pending' AND action='approve_auction_plan' AND params=?",
                                   (json.dumps({"auction_id": au["id"]}, sort_keys=True),)):
                    self.db.x("UPDATE approvals SET status='approved', resolved_at=?, resolved_by=? WHERE id=?",
                              (self.nows(), "Dure (deadline)", a["id"]))
                self.db.x("UPDATE auctions SET status='round1' WHERE id=?", (au["id"],))
                self.announce_auction(au["id"])
        for au in self.db.q("SELECT * FROM auctions WHERE status IN ('round1','round2','confirm','vote')"):
            if au["status"] == "round1" and now >= parse(au["round1_close"]):
                self.end_round1(au)
            elif au["status"] == "round2" and now >= parse(au["round2_close"]):
                self.clear(au)
            elif au["status"] == "confirm" and au["confirm_close"] and now >= parse(au["confirm_close"]):
                self.end_confirm(au)
            elif au["status"] == "vote":
                vc = parse(json.loads(au["result"])["_pricing"]["vote_close"])
                if now >= vc:
                    self.end_vote(au)
        from . import dispatch
        dispatch.tick(self)
        for cw in (self.active_cycles() if self.planning() else [w]):
            self._advance(cw)

    def _advance(self, w: dict) -> None:
        """Move one cycle through truck booking, pickup and payment to closed."""
        now, t = self.now, self.times(w)
        reread = lambda: self.db.one("SELECT * FROM weeks WHERE id=?", (w["id"],))
        if w["phase"] == "tender" and not self.db.val(
                "SELECT COUNT(*) FROM truck_jobs WHERE week_id=? AND status IN ('tender','awarded')", (w["id"],)):
            self.set_phase(w["id"], "pickup")
            w = reread()
        if w["phase"] == "pickup" and not self.db.val(
                "SELECT COUNT(*) FROM lots WHERE week_id=? AND status IN ('yes','picked')", (w["id"],)):
            self.set_phase(w["id"], "settle")      # also when nothing sold: the cycle must still close
            codes = {l["code"] for l in self.db.q("SELECT code FROM lots WHERE week_id=?", (w["id"],))}
            # the alert reads "27 lots not picked up or not checked: ..." (it once began "Lots not picked up"), so match
            # the phrase anywhere: the old match never cleared it and every cycle left a stale warning behind
            for a in self.db.q("SELECT id, text FROM alerts WHERE seen=0 AND text LIKE '%not picked up%'"):
                if any(c in a["text"] for c in codes):  # the overdue pickup has been dealt with
                    self.db.x("UPDATE alerts SET seen=1 WHERE id=?", (a["id"],))
            w = reread()
        # overdue from the evening of the next working day after pickup: a Friday pickup is checked on Monday (Dure is
        # closed at weekends), so a Saturday warning about coffee "not checked" was raised for every normal cycle
        # (in the old automatic weekly mode the cycle stops being advanced when the next week starts on Monday, so
        # there the warning keeps its Saturday evening)
        from .planning import add_workdays
        due = (add_workdays(t["pickup"].replace(hour=0, minute=0), 1) + timedelta(hours=18) if self.planning()
               else t["pickup"] + timedelta(days=1, hours=18))
        if w["phase"] == "pickup" and now >= due:
            left = self.db.q("SELECT code, status, kg FROM lots WHERE week_id=? AND status IN ('yes','picked')", (w["id"],))
            if left and not self.db.flag(f"pickup_overdue:{w['id']}"):
                codes = [l["code"] for l in left]
                self.alert(f"{len(codes)} lot{'s' if len(codes) != 1 else ''} not picked up or not checked: "
                           + (", ".join(codes) if len(codes) <= 4 else f"{codes[0]} to {codes[-1]}") + ". See Deals for the list.", "warn")
                self.db.set_flag(f"pickup_overdue:{w['id']}", True, self.nows())
            # sold coffee that nobody has confirmed picking up keeps the cycle open for good: once a day, ask the
            # operator whether to close it without that coffee (the driver may still report, so it is a question, not a rule)
            on_a_truck = {c for j in self.db.q("SELECT stops FROM truck_jobs WHERE week_id=? AND status IN ('tender','awarded','accepted','picking')",
                                               (w["id"],)) for s_ in json.loads(j["stops"] or "[]") for c in s_.get("lots", [])}
            gone = [l for l in left if l["status"] == "yes" and l["code"] not in on_a_truck]     # a late truck is still coming for the rest
            day = now.strftime("%Y-%m-%d")
            if gone and getattr(self, "operator", None) and self.db.flag(f"unpicked_asked:{w['id']}") != day:
                self.db.set_flag(f"unpicked_asked:{w['id']}", day, self.nows())
                names = ", ".join(l["code"] for l in gone[:4]) + (f" and {len(gone) - 4} more" if len(gone) > 4 else "")
                self.operator.request_approval("close_unpicked", {"lots": [l["code"] for l in gone]},
                    f"{len(gone)} sold lot{'s' if len(gone) != 1 else ''} ({names}, {sum(l['kg'] for l in gone):,.0f} kg) "
                    f"{'were' if len(gone) != 1 else 'was'} never confirmed as picked up, and everything else is settled. "
                    f"Close the cycle without {'them' if len(gone) != 1 else 'it'}: the buyer's award shrinks to the coffee that "
                    f"arrived, the farmer gets the coffee back with no mark on the record. Or keep waiting for the driver; Dure asks again tomorrow.")
        if w["phase"] == "settle" and not self.db.val(
                "SELECT COUNT(*) FROM settlements WHERE week_id=? AND status='pending'", (w["id"],)):
            self.set_phase(w["id"], "closed")
