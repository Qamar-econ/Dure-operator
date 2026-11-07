"""Simulator: virtual farmers, buyers, drivers and an inspector who answer Dure's SMS the
way real people might (including late answers, NO votes, no-shows and dishonest reports).
Used for tests, demos and training the operator before going live."""
from __future__ import annotations

import random
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from .app import Runtime, build
from .clock import SimClock
from .config import Settings
from .sms.gateway import SimGateway

VILLAGES = ["Chikanta School", "Batoka Junction", "Mbabala Market", "Muzoka Clinic", "Kalomo Road Store",
            "Siachitema Church", "Mapanza Mission", "Kanchomba Turnoff"]
FIRST = ["Mary", "Joseph", "Grace", "Peter", "Ruth", "Moses", "Agnes", "John", "Esther", "Paul", "Loveness",
         "Daniel", "Precious", "Mwila", "Chipo", "Bwalya", "Mutinta", "Hamoonga", "Choolwe", "Lubono"]
LAST = ["Banda", "Phiri", "Mwanza", "Hamweemba", "Mudenda", "Siachoono", "Moonga", "Hachonda", "Simwami", "Haamoonga"]


@dataclass
class Person:
    pid: int
    phone: str
    role: str
    seen: int = 0
    rng: random.Random = field(default_factory=random.Random)
    traits: dict = field(default_factory=dict)
    plans: list = field(default_factory=list)     # [(datetime, channel, text)]


class Simulator:
    def __init__(self, seed: int = 7, start: datetime | None = None, db_path: str = ":memory:",
                 settings: Settings | None = None, farmers: int = 40, buyers: int = 4, drivers: int = 6,
                 reference_price: float = 9.0):
        self.rng = random.Random(seed)
        start = start or datetime(2026, 11, 9, 5, 0)   # a Monday, before intake opens
        self.clock = SimClock(start)
        self.gw = SimGateway()
        self.rt: Runtime = build(settings or Settings(), db_path, self.clock, self.gw)
        self.m = self.rt.market
        self.ref = reference_price
        self.people: list[Person] = []
        self.events: list[str] = []
        self.rt.db.x("INSERT INTO market_prices(date,source,price,note) VALUES(?,?,?,?)",
                     (start.strftime("%Y-%m-%d"), "Simulated processor posted price", reference_price, "sim"))
        for i in range(farmers):
            name = f"{self.rng.choice(FIRST)} {self.rng.choice(LAST)}"
            rep = self.rng.choice([40, 50, 50, 55, 60, 72, 78, 85])
            phone = f"+26097{1000000 + i:07d}"
            pid = self.m.add_participant("farmer", name, phone, self.rng.choice(VILLAGES), reputation=rep)
            r = random.Random(seed * 1000 + i)
            self.people.append(Person(pid, phone, "farmer", rng=r, traits={
                "sells": r.random() < 0.9, "bags": r.choice([2, 3, 4, 6, 8, 10, 12, 20]),
                "dry": r.random() < 0.8, "honest": r.random() < 0.9, "ask": r.choice([None, 8.5, 9.0, 9.5, 10.5]),
                "answers": r.random() < 0.93, "shows_up": r.random() < 0.95, "style": r.randint(0, 6)}))
        for i in range(buyers):
            phone = f"+26096{2000000 + i:07d}"
            pid = self.m.add_participant("buyer", f"Processor {chr(65 + i)}", phone)
            r = random.Random(seed * 2000 + i)
            self.people.append(Person(pid, phone, "buyer", rng=r, traits={"pin": self.m.issue_pin(pid),
                "need": r.choice([8000, 12000, 15000, 20000]), "aggr": r.uniform(0.93, 1.07),
                "confirms": r.random() < 0.9, "declares": r.random() < 0.9}))
        for i in range(drivers):
            phone = f"+26095{3000000 + i:07d}"
            pid = self.m.add_participant("driver", f"Driver {i + 1}", phone, capacity_kg=self.rng.choice([10000, 15000, 20000]))
            r = random.Random(seed * 3000 + i)
            self.people.append(Person(pid, phone, "driver", rng=r, traits={"pin": self.m.issue_pin(pid),
                "rate": r.uniform(0.25, 0.5), "bids": r.random() < 0.8, "accepts": r.random() < 0.9}))
        pid = self.m.add_participant("inspector", "Intake inspector", "+260950000001")
        self.people.append(Person(pid, "+260950000001", "inspector", rng=random.Random(seed)))
        self.truth: dict[str, dict] = {}   # lot code -> real quality

    # ------------------------------------------------------------------
    def say(self, p: Person, text: str, delay_min: int = 0) -> None:
        ch = "sell" if p.role == "farmer" else "buy"
        if p.role in ("buyer", "driver"):
            text = f"{text} #{p.traits['pin']}"
        p.plans.append((self.clock.now() + timedelta(minutes=delay_min), ch, text))

    def offer_text(self, p: Person) -> str:
        t = p.traits
        bags, ask = t["bags"], t["ask"]
        dry = "dry" if t["dry"] or not t["honest"] else "still drying"
        kg = bags * 50
        price = f" K{ask}" if ask else ""
        return [f"I have {bags} bags soya {dry}{price}",
                f"hi i want to sell {kg}kg soybean, {dry}, {('want ' + str(ask) + ' per kg') if ask else 'best price'}",
                f"SELL {bags} bags {dry}{price}",
                f"{kg} kg soya beans {dry}{(' asking K' + str(ask)) if ask else ''}",
                f"soybeans {bags} bags{price}",
                "Good morning, the soya harvest is ready, can Dure buy it?",
                f"Muli shani. My beans are {dry} now and I would like to sell them through Dure"][t["style"]]

    def react(self, p: Person, text: str) -> None:
        r, t, now = p.rng, p.traits, self.clock.now()
        low = text.lower()
        if p.role == "farmer":
            if "open. sell soybean" in low and t["sells"]:
                self.say(p, self.offer_text(p), r.randint(30, 60 * 50))
            elif low.startswith("check:"):
                self.say(p, "OK", r.randint(1, 30))
            elif "how much soybean" in low:
                self.say(p, f"{t['bags']} bags", r.randint(1, 30))
            elif "where should the truck" in low:
                self.say(p, self.m.participant(p.pid)["pickup_point"] or "Chikanta School", r.randint(1, 30))
            elif "best price k" in low and t["answers"]:
                m = re.search(r"best price k([\d.,]+)/kg", low)
                price = float(m.group(1).replace(",", "")) if m else 0
                ok = (t["ask"] is None or price >= t["ask"] * 0.97) or r.random() < 0.3
                self.say(p, "YES" if ok else "NO", r.randint(5, 240))
            elif low.startswith("lot s-") and "saved" in low:
                code = re.search(r"(s-\d{4})", low).group(1).upper()
                real_dry = t["dry"]
                self.truth[code] = {"moist": r.uniform(10.5, 12.0) if real_dry else r.uniform(13.2, 15.0),
                                    "fm": r.uniform(0.3, 1.2) if t["honest"] else r.uniform(1.5, 3.5),
                                    "splits": r.uniform(4, 12), "shows": t["shows_up"], "pid": p.pid}
        elif p.role == "buyer":
            if "intake open" in low and t["declares"]:
                self.say(p, f"DEMAND {t['need']} {round(self.ref * 1.05, 1)}", r.randint(30, 600))
            elif "auction" in low and " open:" in low:
                books = re.findall(r"(grade [abc]|blended) ([\d,]+) kg", low)
                for name, kg in books:
                    kg = float(kg.replace(",", ""))
                    g = name[-1].upper() if name.startswith("grade") else "BLEND"
                    mult = {"A": 1.04, "B": 0.99, "C": 0.93, "BLEND": 0.97}[g]
                    price = round(self.ref * mult * t["aggr"] * r.uniform(0.97, 1.02), 2)
                    take = min(kg, t["need"] * r.uniform(0.3, 0.8))
                    if r.random() < 0.85:
                        self.say(p, f"BID {g} {price} {int(take)}", r.randint(5, 120))
                    t.setdefault("bids", {})[g] = (price, int(take))
            elif "round 1 best prices" in low:
                for g, (price, take) in t.get("bids", {}).items():
                    if r.random() < 0.5:
                        self.say(p, f"BID {g} {round(price * r.uniform(1.005, 1.03), 2)} {take}", r.randint(5, 120))
            elif low.startswith("awarded") and t["confirms"]:
                m = re.search(r"confirm (w\d+-\d+)", low)
                self.say(p, f"CONFIRM {m.group(1).upper()}", r.randint(2, 40))
        elif p.role == "driver":
            m = re.search(r"truck job (t-\d+).*?about ([\d,]+) kg", low)
            if m and t["bids"]:
                kg = float(m.group(2).replace(",", ""))
                self.say(p, f"BID {m.group(1).upper()} {round(kg * t['rate'] * r.uniform(0.9, 1.1))}", r.randint(5, 90))
            m = re.search(r"you won (t-\d+)", low)
            if m and t["accepts"]:
                self.say(p, f"ACCEPT {m.group(1).upper()}", r.randint(1, 20))
            if "pickup list" in low and "code" in low:
                t.setdefault("lists", []).append(text)
            m = re.match(r"(?:\d+/\d+ )?(t-\d+) pickup list", low)
            if m:
                t["job"] = m.group(1).upper()
            for code in re.findall(r"(s-\d{4}) (\d+)bags", low):
                t.setdefault("todo", []).append((code[0].upper(), int(code[1])))
            if "report picked" in low and t.get("job"):
                self.schedule_pickup(p)

    def schedule_pickup(self, p: Person) -> None:
        t, r = p.traits, p.rng
        now = self.clock.now()
        start = (now + timedelta(days=1)).replace(hour=8, minute=0) if now.hour >= 8 else now.replace(hour=8, minute=0)
        k = 0
        for code, bags in t.pop("todo", []):
            k += 1
            tr = self.truth.get(code, {})
            when = start + timedelta(minutes=20 * k)
            pin = t["pin"]
            if tr.get("shows", True):
                p.plans.append((when, "buy", f"PICKED {code} {bags} #{pin}"))
                self.truth.setdefault(code, {})["delivered_by"] = when + timedelta(hours=4)
            else:
                p.plans.append((when, "buy", f"MISSING {code} #{pin}"))
        p.plans.append((start + timedelta(minutes=20 * k + 180), "buy", f"DELIVERED {t.pop('job')} #{t['pin']}"))

    def inspector_step(self) -> None:
        """The intake inspector enters results on the dashboard (inspection by SMS is off by default)."""
        insp = next(p for p in self.people if p.role == "inspector")
        now = self.clock.now()
        for l in self.rt.db.q("SELECT * FROM lots WHERE status='picked'"):
            tr = self.truth.get(l["code"], {})
            if tr.get("delivered_by") and now >= tr["delivered_by"]:
                kg = round(l["kg"] * insp.rng.uniform(0.97, 1.01))
                self.m.inspect(l["code"], kg, round(tr.get("moist", 11.5), 1), round(tr.get("fm", 0.8), 1),
                               round(tr.get("splits", 8), 1), insp.pid)

    def operator_step(self) -> None:
        """A cautious human operator: approves most things after a while, pays settlements."""
        op = self.rt.operator
        now = self.clock.now()
        from .clock import parse
        for a in self.rt.db.q("SELECT * FROM approvals WHERE status='pending'"):
            if now - parse(a["created_at"]) >= timedelta(minutes=30):
                approve = a["action"] != "accept_below_reserve" or self.rng.random() < 0.5
                op.resolve(a["id"], approve)
                self.events.append(f"{now:%a %H:%M} operator {'approved' if approve else 'rejected'} {a['action']}")
        if now.weekday() == 5 and now.hour == 10 and now.minute == 0:
            for s in self.rt.db.q("SELECT * FROM settlements WHERE status='pending'"):
                self.m.mark_paid(s["id"], "mobile money")

    def step(self, minutes: int = 15, operator: bool = True) -> None:
        self.clock.advance(minutes)
        now = self.clock.now()
        for p in self.people:
            due = [x for x in p.plans if x[0] <= now]
            p.plans = [x for x in p.plans if x[0] > now]
            for _, ch, text in due:
                self.gw.inject(ch, p.phone, text)
        self.inspector_step()
        self.rt.step()
        for p in self.people:
            box = self.gw.inbox_of.get(p.phone, [])
            for text in box[p.seen:]:
                self.react(p, text)
            p.seen = len(box)
        if operator:
            self.operator_step()

    def run_until(self, t: datetime, minutes: int = 15, operator: bool = True) -> None:
        while self.clock.now() < t:
            self.step(minutes, operator)

    def run_week(self, operator: bool = True) -> None:
        self.run_until(self.clock.now() + timedelta(days=6), operator=operator)


def demo_runtime(db_path: str, seed: int = 7) -> Simulator:
    return Simulator(seed=seed, db_path=db_path)
