"""Simulator: virtual farmers, buyers, drivers and an inspector who answer Dure's SMS the
way real people might (including late answers, NO votes, no-shows and dishonest reports).
Used for tests, demos and training the operator before going live."""
from __future__ import annotations

import json
import math
import random
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from .app import Runtime, build
from .clock import SimClock, parse
from .config import Settings
from .sms.gateway import SimGateway

COFFEE = {"villages": ["Letefoho church", "Hatugau school", "Haupu market", "Eraulo kiosk", "Catrai Leten chapel",
                       "Lauana junction", "Goulolo school", "Ducurai market"],
          "first": ["Maria", "Joao", "Ana", "Domingos", "Teresa", "Francisco", "Lucia", "Agostinho", "Rosa", "Mateus",
                    "Noor", "Jacinta", "Armando", "Filomena", "Celestino", "Joana", "Manuel", "Isabel", "Tomas", "Ermelinda"],
          "last": ["da Costa", "Soares", "Pereira", "Ximenes", "Guterres", "Amaral", "Belo", "dos Santos", "Martins", "Fernandes"],
          "cc": "+670", "buyers": ["Dili Export Co", "Highland Roasters", "Tasi Coffee Trading", "Uma Coffee Exports",
                                       "Lorosae Bean Co", "Maubisse Roastery", "Ermera Green Traders", "Atauro Coffee House",
                                       "Baucau Specialty", "Tais Coffee Imports"], "ref": 2.80}
# A harvest season for the simulated market. Ermera picks from May to September: coffee comes in a flush with a
# peak in the middle and a long thin tail of stored or late coffee; export buyers fill orders all year, so their
# demand moves much less than supply. One simulated year is 26 four-weekly steps long here (SEASON_WEEKS weeks,
# then the cycle starts again), and the live week is placed at the peak so the operator starts in a busy market.
SIM_PIN_ITERATIONS = 2_000     # made-up players only: a practice market holds no real PINs, and 600,000 rounds make every simulated text slow
SEASON_WEEKS = 26
SEASON_PEAK = 9


def season_f(week_id: int) -> float:
    """Supply of this week against the peak week (1.0): a bell around the peak over a floor of late coffee."""
    pos = (week_id + 3) % SEASON_WEEKS
    d = min(abs(pos - SEASON_PEAK), SEASON_WEEKS - abs(pos - SEASON_PEAK))
    return 0.35 + 0.65 * math.exp(-((d / 6.0) ** 2))


SEASON_SUM = sum(0.35 + 0.65 * math.exp(-((min(abs(k - SEASON_PEAK), SEASON_WEEKS - abs(k - SEASON_PEAK)) / 6.0) ** 2))
                 for k in range(SEASON_WEEKS))

SAMPLES = Path(__file__).parent / "ai" / "samples"
BANK = SAMPLES / "bank"            # real coffee photos (Wikimedia Commons) the grader never trained on, graded beforehand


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
                 settings: Settings | None = None, farmers: int = 40, buyers: int | None = None, drivers: int = 6,
                 reference_price: float | None = None, history_weeks: int = 0, progress=None, plan_first: bool = False,
                 rescue_trucks: bool = True, cartel: float | None = None):
        self.rng = random.Random(seed)
        # a stress test: every buyer agrees to bid this share below the opening price (0 = all at the opening price)
        self.cartel = cartel
        self.seed = seed
        self.rescue_trucks = rescue_trucks       # the simulated operator phones a driver when a tender fails
        start = start or datetime(2026, 11, 9, 5, 0)   # a Monday, before intake opens
        live_start = start
        start = start - timedelta(weeks=history_weeks)
        self.clock = SimClock(start)
        self.gw = SimGateway()
        settings = settings or Settings()
        # the minimum auction of a district is set for its size: the profile's is for 100 farms; a smaller simulated
        # district (the tests use 40) gets a smaller one, in proportion and a little under, a larger one keeps it
        g = settings.guardrails
        if 20 <= farmers < 100:
            g.min_auction_kg = max(50.0, round(g.min_auction_kg * farmers / 100 * 0.7 / 50) * 50)
            g.min_book_kg = max(25.0, round(g.min_book_kg * farmers / 100 * 0.7 / 25) * 25)
        P = COFFEE                          # Dure trades coffee only for now; a new crop adds its own table here
        self.rt: Runtime = build(settings, db_path, self.clock, self.gw)
        self.m = self.rt.market
        self.rt.weather = True              # Ermera's climate drives the simulated forecast (dure/weather.py)
        self.ref = reference_price or P["ref"]
        self.people: list[Person] = []
        self.held: set[int] = set()          # people a human is playing on the Dure Test Phone: no automatic replies
        self.events: list[str] = []
        self.rt.db.x("INSERT INTO market_prices(date,source,price,note) VALUES(?,?,?,?)",
                     (start.strftime("%Y-%m-%d"), "Simulated buyer posted price", self.ref, "sim"))
        cc = P["cc"]
        for i in range(farmers):
            name = f"{self.rng.choice(P['first'])} {self.rng.choice(P['last'])}"
            rep = self.rng.choice([40, 50, 50, 55, 60, 72, 78, 85])
            phone = f"{cc}7{1000000 + i:07d}"
            pid = self.m.add_participant("farmer", name, phone, self.rng.choice(P["villages"]), reputation=rep)
            r = random.Random(seed * 1000 + i)
            self.people.append(Person(pid, phone, "farmer", rng=r, traits={
                "sells": r.random() < 0.9, "bags": r.choice([2, 3, 4, 6, 8, 10, 12, 20]),
                # parchment a household harvests in a year: national yields are about 200 kg of green coffee a hectare
                # on plots of about one hectare; the farmers a pilot enrols tend theirs better, so 120 to 1,050 kg
                "crop": r.choices([120, 180, 260, 360, 500, 720, 1050], [2, 3.5, 4, 3, 2, 1, 0.3])[0],
                "link": r.uniform(0.55, 0.95),           # the share it sells through Dure: the rest feeds the family or goes to a trader at the door
                "stock": r.uniform(5, 30),               # coffee dried and waiting when the simulation starts (the season is under way)
                "kg": 0,
                "grade": r.choices("ABC", [3, 5, 2])[0], "photo": r.random() < 0.85,
                "dry": r.random() < 0.8, "honest": r.random() < 0.9,
                "ask": r.choice([None, None, 2.4, 2.6, 2.8, 3.0]),
                "answers": r.random() < 0.93, "shows_up": r.random() < 0.95, "style": r.randint(0, 6)}))
        if buyers is None:
            buyers = 10
        # who buys Timor-Leste coffee: exporters that fill container orders (a few hundred kg a week each from a district of a hundred farms),
        # Dili traders and wholesalers, and roasters or cafés that buy a few sacks. Together they ask for a little
        # more than the district offers at the peak, so the sealed bids compete. `need` is kg a cycle at the peak.
        KINDS = [("exporter", 340, {"A": 0.45, "B": 0.55}), ("exporter", 280, {"B": 0.6, "C": 0.4}),
                 ("trader", 170, {"B": 0.7, "A": 0.3}), ("trader", 130, {"C": 0.4, "any": 0.6}),
                 ("trader", 100, {"B": 0.5, "C": 0.5}), ("roaster", 80, {"A": 0.8, "B": 0.2}),
                 ("roaster", 60, {"A": 1.0}), ("roaster", 50, {"A": 0.6, "B": 0.4}),
                 ("cafe", 50, {"A": 1.0}), ("cafe", 50, {"any": 1.0})]
        scale = farmers / 100                  # the buyers' orders are sized for a district of 100 farms
        for i in range(buyers):
            phone = f"{cc}6{2000000 + i:07d}"
            pid = self.m.add_participant("buyer", P["buyers"][i % len(P["buyers"])], phone)
            r = random.Random(seed * 2000 + i)
            kind, need, want = KINDS[i % len(KINDS)]
            self.people.append(Person(pid, phone, "buyer", rng=r, traits={"pin": self.m.issue_pin(pid, iterations=SIM_PIN_ITERATIONS),
                "need": need * scale * r.uniform(0.9, 1.1), "kind": kind,
                "want": want, "aggr": r.uniform(0.93, 1.07),
                "confirms": r.random() < 0.9, "declares": r.random() < 0.9}))
        # two buyers hold standing orders (approved by the operator in an earlier season): steady demand for good
        # records, filled first by farmers with a reputation of 70+ and partly by farmers new to Dure
        bs = [p for p in self.people if p.role == "buyer"]
        for b_, (g_, kg_, prem) in zip(bs[:2], [("A", max(25, round(100 * scale / 25) * 25), 0.04), ("B", max(25, round(150 * scale / 25) * 25), 0.03)]):
            self.m.db.x("INSERT INTO standing_orders(buyer_id,grade,kg,premium,status,created_at,approved_by) "
                        "VALUES(?,?,?,?,?,?,?)", (b_.pid, g_, kg_, prem, "active", self.m.nows(), "operator (earlier season)"))
            # a buyer with a fixed order has the record for it: reputation 70 or more
            self.m.db.x("UPDATE participants SET reputation=MAX(reputation,72) WHERE id=?", (b_.pid,))
        for i in range(drivers):
            phone = f"{cc}5{3000000 + i:07d}"
            cap = [3000, 5000, 8000][i % 3]
            pid = self.m.add_participant("driver", f"Driver {i + 1}", phone, capacity_kg=cap)
            r = random.Random(seed * 3000 + i)
            self.people.append(Person(pid, phone, "driver", rng=r, traits={"pin": self.m.issue_pin(pid, iterations=SIM_PIN_ITERATIONS),
                "rate": r.uniform(0.03, 0.07),
                "bids": r.random() < 0.8, "accepts": r.random() < 0.9}))
        pid = self.m.add_participant("inspector", "Intake inspector", f"{cc}50000001")
        self.people.append(Person(pid, f"{cc}50000001", "inspector", rng=random.Random(seed)))
        self.truth: dict[str, dict] = {}   # lot code -> real quality
        self.step_minutes = 15
        try:
            self.bank = json.loads((BANK / "bank.json").read_text(encoding="utf-8"))["photos"]
        except (OSError, ValueError, KeyError):
            self.bank = []
        self.bank_owner: dict[str, int] = {}
        # the driver database: truck, routes, usual rate (two drivers serve every village)
        trucks = ["3 t pickup", "5 t truck", "8 t truck"]
        for k, d in enumerate([p for p in self.people if p.role == "driver"]):
            cap = self.m.participant(d.pid)["capacity_kg"]
            routes = [] if k < 2 else sorted(self.rng.sample(P["villages"], 5))
            if k == 1:                       # one big truck serves every village on every day (a full week fits)
                cap = max(cap, 8000)
                self.rt.db.x("UPDATE participants SET capacity_kg=? WHERE id=?", (cap, d.pid))
            self.rt.db.x("INSERT INTO driver_profiles(driver_id,truck,capacity_kg,routes,rate_per_kg,min_charge,days,base) "
                         "VALUES(?,?,?,?,?,?,?,?)", (d.pid, "8 t truck" if k == 1 else trucks[k % 3], cap, json.dumps(routes),
                                                     round(d.traits["rate"], 3), round(d.traits["rate"] * cap * 0.15, 0),
                                                     json.dumps([3, 4, 5, 6] if k % 2 and k > 1 else []), self.rng.choice(P["villages"])))
        if history_weeks:
            # Earlier weeks are played out in full before the operator arrives, so the dashboard, the price engine and
            # Dure Mind have a past. Messages in these weeks are read by the rules and Dure's fast intent model (the
            # Small AI takes about 2 s a message, too slow for five weeks of a whole district); photos from the bank
            # carry the grade the photo model gave them beforehand.
            self.m.understander.fast = True
            t0, end = self.clock.now(), live_start - timedelta(minutes=15)
            total = (end - t0).total_seconds() or 1
            from .clock import week_anchor
            plan_at = week_anchor(live_start)       # this week is the operator's to plan: history stops at last week
            while self.clock.now() < end:
                if plan_first and self.clock.now() + timedelta(minutes=31) >= plan_at and not self.m.planning():
                    self.m.db.set_flag("planning", "planned", self.m.nows())
                self.step(30)
                if progress:
                    progress((self.clock.now() - t0).total_seconds() / total, self.clock.now())
            self.m.understander.fast = False
        if plan_first and not self.m.planning():
            self.m.db.set_flag("planning", "planned", self.m.nows())

    # ------------------------------------------------------------------
    # how a farmer types (its own random stream per farmer and message, so the rest of the simulation is unchanged):
    # most write carefully; some text the way people really do, lower case, short forms, a slipped letter, a Tetum
    # greeting. Short replies (YES, NO, NEXT, a number, a code) stay as they are: those decide money and are rarely mistyped.
    SHORT = {"pls": "please", "thx": "thank you", "u": "you", "r": "are", "wat": "what", "wen": "when", "hw": "how"}
    FIXED = re.compile(r"^(yes|no|next|ok|cancel|deal|correct|\d+|1|2|3|[a-z]-\d{4})\b", re.I)

    def typed(self, p: Person, text: str) -> str:
        pid = p.pid
        kind = p.traits.get("typing")
        if kind is None:
            x = random.Random(f"{self.seed}-typing-{pid}").random()
            kind = p.traits["typing"] = "careful" if x < 0.6 else "casual" if x < 0.9 else "messy"
        n = p.traits["typed_n"] = p.traits.get("typed_n", 0) + 1
        if kind == "careful" or self.FIXED.match(text.strip()) or len(text) < 12:
            return text
        r = random.Random(f"{self.seed}-typed-{pid}-{n}")
        t = text.lower().rstrip(".!")
        rev = {v: k for k, v in self.SHORT.items()}
        for long, short in rev.items():
            if r.random() < 0.5:
                t = re.sub(rf"\b{long}\b", short, t)
        t = re.sub(r"(\d+) ?(kg|kilos?)\b", lambda mm: mm.group(1) + r.choice(["kg", "kgs", " kilo", "kg"]), t)
        if r.random() < (0.3 if kind == "casual" else 0.6):          # one slipped letter in a longer word
            ws = [i for i, w in enumerate(t.split()) if len(w) >= 6 and w.isalpha()]
            if ws:
                parts = t.split(); i = r.choice(ws); w = parts[i]; j = r.randrange(1, len(w) - 1)
                parts[i] = r.choice([w[:j] + w[j + 1:], w[:j] + w[j] + w[j:], w[:j - 1] + w[j] + w[j - 1] + w[j + 1:]])
                t = " ".join(parts)
        if kind == "messy" and r.random() < 0.4:
            t = r.choice(["bondia ", "bondia dure ", "botarde "]) + t
        if kind == "messy" and r.random() < 0.3:
            t += r.choice([" obrigadu", " ok", "??"])
        return t

    def say(self, p: Person, text: str, delay_min: int = 0) -> None:
        ch = "sell" if p.role == "farmer" else "buy"
        if p.role == "farmer":
            text = self.typed(p, text)
        if p.role in ("buyer", "driver"):
            text = f"{text} #{p.traits['pin']}"
        when = self.clock.now() + timedelta(minutes=delay_min)
        if p.role == "buyer" and when.weekday() >= 5:      # traders keep office days: Dure is closed on weekends
            mon = (when + timedelta(days=7 - when.weekday())).replace(hour=6, minute=5, second=0, microsecond=0)
            when = mon + timedelta(minutes=p.rng.randint(0, 180))
        p.plans.append((when, ch, text))

    def offer_text(self, p: Person) -> str:
        t = p.traits
        # simulated farmers write English (the market's language for now; Tetum can be added with its own texts)
        kg, ask, g = t["kg"], t["ask"], t["grade"]
        word = {"A": "very good", "B": "normal", "C": "some bad beans"}[g]
        return [f"good morning! coffee {kg}kg {word}.. can sell at {ask}?" if ask else f"good morning! coffee {kg}kg {word}",
                f"coffee {kg} kilos, minimum {ask}" if ask else f"coffee {kg} kilos, any price",
                f"coffee {kg}kg grade {g}" + (f" {ask}" if ask else ""),
                f"I want to sell {kg} kilo coffee",
                f"I have {kg} kg parchment coffee, {'good' if g == 'A' else 'ok' if g == 'B' else 'some damaged'} quality",
                f"coffee {kg}kg {g}" + (f" {ask}" if ask else ""),
                f"hello, {kg} kilo of coffee to sell"][t["style"]]

    def need_now(self, t: dict) -> float:
        """What a buyer asks for this cycle: export and trade orders move little with the harvest (a quarter of the
        swing), roasters and cafés buy more when there is coffee to taste."""
        w = self.m.week()
        f = season_f(w["id"]) if w else 1.0
        k = 0.25 if t.get("kind") in ("exporter", "trader") else 0.5
        return t["need"] * (1 - k + k * f)

    def demand_text(self, p: Person) -> str:
        """How a trader actually answers: 'grade A 1200kg up to 3.10, and 600kg of B at 2.80 max'."""
        t, r = p.traits, p.rng
        mult = {"A": 1.12, "B": 1.0, "C": 0.76, "any": 0.95}
        parts = []
        need = self.need_now(t) * r.uniform(0.75, 1.2)    # a buyer's order moves a little from cycle to cycle
        for g, share in t["want"].items():
            kg = max(50, int(round(need * share / 50) * 50))
            price = round(self.ref * mult[g] * t["aggr"] * r.uniform(1.0, 1.06), 2)
            unit = f"{kg}kg"
            name = "any grade" if g == "any" else f"grade {g}"
            parts.append(r.choice([f"{name} {unit} up to {price}", f"{unit} of {name}, max {price}", f"{name} {unit} {price}"]))
        lead = r.choice(["", "hi, ", "this week ", "we need "])
        return lead + " and ".join(parts)

    BUYER_Q = ["where are we?", "how much coffee is coming this week?", "when does bidding open?", "status?"]

    def buyer_policy(self, p: Person) -> None:
        """A virtual buyer acts on where the market is: says what it needs once the survey is out, bids while an
        auction is open (raising a little in the second round), and accepts its wins."""
        if p.pid in self.held or p.plans:
            return
        t, r, m, now = p.traits, p.rng, self.m, self.clock.now()
        done = t.setdefault("done", set())
        w = m.week()
        if w["phase"] == "intake" and t["declares"] and ("demand", w["id"]) not in done and \
                not m.db.val("SELECT 1 FROM demand WHERE week_id=? AND buyer_id=?", (w["id"], p.pid)):
            done.add(("demand", w["id"]))
            close = m.times(w)["intake_close"]
            room = max(90, int((close - self.clock.now()).total_seconds() // 60) - 120)
            later = int(r.triangular(60, room, 60 + 0.3 * (room - 60)))   # buyers answer over hours and days, not at once
            if r.random() < 0.15 and m.db.val("SELECT 1 FROM demand WHERE buyer_id=? AND week_id<?", (p.pid, w["id"])):
                self.say(p, "same as last week", later)
            else:
                self.say(p, self.demand_text(p), later)
            return
        au = m.db.one("SELECT * FROM auctions WHERE status IN ('round1','round2') ORDER BY id DESC LIMIT 1")
        if au:
            supply = m.open_supply(au["id"])
            starts = (json.loads(au["plan"] or "{}").get("start") or {})
            rnd = 1 if au["status"] == "round1" else 2
            if rnd == 2:                     # last call: coffee left after the sealed bids, at a fixed price
                last = (json.loads(au["plan"] or "{}").get("last_call") or {})
                for book, lc in sorted(last.items()):
                    key = ("take", au["id"], book)
                    if key in done:
                        continue
                    done.add(key)
                    g = book.split("-")[1] if book.startswith("grade-") else "BLEND"
                    share = t["want"].get(g, 0) if g != "BLEND" else t["want"].get("any", 0) + 0.3
                    if r.random() > (0.45 if share else 0.15):
                        continue
                    take = int(min(lc["kg"], self.need_now(t) * r.uniform(0.2, 0.6)) // 25 * 25) or 25
                    word = "" if len(last) == 1 else (" mixed" if g == "BLEND" else f" {g}")
                    room = int((parse(au["round2_close"]) - now).total_seconds() // 60) - 20
                    if room < 1:
                        continue
                    self.say(p, r.choice([f"take {take}{word}", f"ok take {take} kg{word}", f"yes {take}kg{word}"]),
                             r.randint(1, max(1, min(90, room))))
                    return
                supply = {}
            for book, kg in sorted(supply.items()):
                if book.startswith("contract-"):
                    continue
                key = ("bid", au["id"], book, rnd)
                if key in done:
                    continue
                done.add(key)
                g = book.split("-")[1] if book.startswith("grade-") else "BLEND"
                M = {"A": 1.12, "B": 1.0, "C": 0.76}
                if g == "BLEND":         # a trader values a mixed lot by what is in it (Dure's text says), less a sorting discount
                    mix = m.blend_mix(au["id"]) or {"B": 1.0}
                    mult = 0.97 * sum(M.get(k, 1.0) * v for k, v in mix.items())
                else:
                    mult = M[g]
                # a buyer bids for what it needs of this grade (its survey answer), at what the coffee is worth to it
                share = t["want"].get(g, 0) if g != "BLEND" else t["want"].get("any", 0)
                if not share and len(supply) > 1 and r.random() > 0.3:
                    continue                 # not a grade this buyer uses
                if r.random() > 0.9:
                    continue
                price = round(self.ref * mult * t["aggr"] * r.uniform(0.97, 1.02), 2)
                st0 = round((starts.get(book) or {}).get("price", 0), 2)
                if self.cartel is not None and st0:
                    price = round(st0 * (1 - self.cartel), 2)
                elif price < st0:
                    # the coffee is worth less to this buyer than the opening price: it either stays out or, needing
                    # the coffee, bids a little above the opening price (not all to the same cent)
                    if r.random() < 0.4:
                        continue
                    price = round(st0 + r.choice([0.0, 0.01, 0.02, 0.03, 0.05, 0.08]), 2)
                need = self.need_now(t) * (share or r.uniform(0.2, 0.4)) * r.uniform(0.85, 1.15)
                take = int(min(kg, max(25, need)) // 25 * 25) or int(kg)
                t.setdefault("bids", {})[(au["id"], book)] = (price, take)
                word = "" if len(supply) == 1 else (" mixed" if g == "BLEND" else f" {g}")
                txt = r.choice([f"{price}{word} {take}kg", f"{price:.2f}{word} for {take} kg", f"bid {price}{word} {take}kg"])
                close = parse(au["round1_close"] if rnd == 1 else (au["round2_close"] or au["round1_close"]))
                room = int((close - now).total_seconds() // 60) - 35
                if room < 1:
                    continue
                self.say(p, txt, r.randint(1, max(1, min(120, room))))
                return
        rows = m.db.q(
                "SELECT a.id, a.book, u.result FROM allocations a JOIN auctions u ON u.id=a.auction_id WHERE a.buyer_id=? "
                "AND a.confirmed=0 AND a.dropped=0 AND u.status='confirm'", (p.pid,))
        # only wins the buyer has been told about: a product held for the Operator (below the reserve) is not announced yet
        waiting = ",".join(str(x["id"]) for x in rows
                           if not ((json.loads(x["result"] or "{}").get(x["book"]) or {}).get("held")))
        if t["confirms"] and waiting and ("ok", waiting) not in done:
            done.add(("ok", waiting))
            self.say(p, r.choice(["ok", "OK confirmed", "yes, confirmed", "ok thanks"]), r.randint(2, 25))
            return
        if r.random() < 0.0008:
            self.say(p, r.choice(self.BUYER_Q), r.randint(1, 30))

    def react(self, p: Person, text: str) -> None:
        r, t, now = p.rng, p.traits, self.clock.now()
        low = re.sub(r"^\d+/\d+ ", "", text.lower())        # long texts arrive in numbered parts
        if p.role == "farmer":
            return                       # farmers act on what they know (farmer_policy), not on Dure's wording
        elif p.role == "buyer":
            return                       # buyers act on the market's state (buyer_policy), not on Dure's wording
        elif p.role == "driver":
            return                       # drivers act on their jobs (driver_policy), not on Dure's wording

    # ------------------------------------------------------------------ farmers
    YES_WORDS = ["yes", "Yes please", "ok sell it", "YES", "yes sell", "ok", "Yes thank you", "deal", "ok good"]
    NO_WORDS = ["no", "NO", "no thanks, I keep it", "not at that price", "no, too low", "No"]
    CONFIRM = ["yes", "Yes that's right", "ok", "YES", "correct", "yes please list it", "ok thanks"]
    QUESTIONS = {
        "any": ["what is the price this week?", "will it rain tomorrow?", "how many buyers this week?", "how does dure work?",
                "is it a good time to sell?", "how much coffee is in the pool?", "when do I get paid?", "is the road ok?",
                "what makes grade A?", "how long can I store parchment?", "my beans got wet yesterday, what should I do?",
                "do you think prices will go up next week?", "why did the price go down?", "how do I get a better grade?",
                "can my son bring the coffee to pickup?", "what is my rating?", "how much did I sell this year?",
                # what farmers asked that early Small AI versions answered by making up a rule (knowledge.py has them now)
                "can my neighbour sell his coffee with my phone?", "what happens if it rains on pickup day?",
                "can women join dure?", "can I sell red cherries?", "what if the truck does not come?"],
        "offered": ["did you get my coffee?", "is my coffee in the lot?", "when do buyers bid?", "should I wait or sell now?"],
        "priced": ["is this a good price?", "why only this price? last week was more", "how much will I get in total?",
                   "if I say no will the price be better next week?"],
        "yes": ["when is the truck coming?", "where do I bring my sacks?", "I forgot my pickup code"],
        "inspected": ["when will the money come?", "how will you pay me?"],
        "odd": ["who won the football", "can you lend me 20 dollars", "are you a person?", "my motorbike is broken",
                "do you buy vanilla?", "hello", "thank you dure", "good morning!", "write me a song",
                "you promised 3.50 this week", "why did you cancel my coffee?"],          # false premises: nothing of the kind happened
        "complaint": ["the truck did not come, I waited all morning", "you paid me less than the message said",
                      "my coffee was grade A not B, not fair", "nobody answers my questions"],
    }

    def price_reaction(self, p: Person, l: dict) -> str:
        """What a farmer says when the price comes in, from what really happened to their price: a fall brings a
        complaint, a rise mostly a question; some farmers complain anyway (they remember the wrong week, compare
        another grade, or think of the price per sack)."""
        r = p.rng
        prev = self.m.db.one("SELECT offered_price, prelim_grade FROM lots WHERE farmer_id=? AND id<? AND offered_price "
                             "IS NOT NULL ORDER BY id DESC LIMIT 1", (p.pid, l["id"]))
        now_p = l["offered_price"] or 0
        if prev and now_p < prev["offered_price"] - 0.005:
            return r.choice(["why only this price? last week was more", "the price went down, why?",
                             f"last time I got {prev['offered_price']:.2f}, now less. not fair"])
        x = r.random()
        if prev and x < 0.25:                                  # misremembers: complains though the price rose or held
            return r.choice(["why only this price? last week was more", "price is lower than before?"])
        if x < 0.35:
            return r.choice([f"only {now_p:.2f} for a whole sack??", "is that price per bag or per kilo?"])
        if prev and prev["prelim_grade"] != l["prelim_grade"] and x < 0.5:
            return "my neighbour got more than me, why?"
        return r.choice(self.QUESTIONS["priced"])

    def farmer_policy(self, p: Person) -> None:
        """A virtual farmer acts on their own situation, like a person who knows where their coffee is. Everything
        they do still goes through Dure as SMS (or MMS for photos), so the record matches what was said."""
        if p.pid in self.held or any(ch in ("sell", "photo") for _, ch, _ in p.plans):
            return
        t, r, m, now = p.traits, p.rng, self.m, self.clock.now()
        done = t.setdefault("done", set())
        st = m.convo(p.phone)
        ask = st.get("ask")
        if st.get("choices"):
            self.say(p, "1", r.randint(1, 20)); return
        if ask == "kg":
            self.say(p, f"{t['kg']} kg", r.randint(1, 30)); return
        if ask == "pickup":
            self.say(p, m.participant(p.pid)["pickup_point"] or "Letefoho church", r.randint(1, 30)); return
        if ask == "confirm":
            self.say(p, r.choice(self.CONFIRM), r.randint(1, 25)); return
        if ask == "withdraw":                      # Dure asked to confirm taking the coffee out
            self.say(p, r.choice(["yes", "yes take it out", "YES"]), r.randint(2, 40)); return
        lots = m.db.q("SELECT id, code, status, offered_price, kg, prelim_grade, carried_from FROM lots WHERE farmer_id=? ORDER BY id DESC LIMIT 6",
                      (p.pid,))
        for l in lots:
            if l["code"] not in self.truth:
                self.new_truth(p, l)
            if l["status"] == "priced" and ("vote", l["id"]) not in done and t["answers"]:
                done.add(("vote", l["id"]))
                if r.random() < 0.18:
                    self.say(p, self.price_reaction(p, l), r.randint(3, 40))
                price = l["offered_price"] or 0
                ok = t["ask"] is None or price >= t["ask"] * 0.97 or r.random() < 0.3
                self.say(p, r.choice(self.YES_WORDS if ok else self.NO_WORDS), r.randint(45, 240))
                return
        # Dure's day-before reminder that a minimum is above this week's range: about half lower it to the middle
        w0 = m.week()
        if w0["phase"] == "intake" and m.db.flag(f"min_check:{w0['id']}") and ("min_high", w0["id"]) not in done:
            mine = [l for l in lots if l["status"] == "offered"]
            if mine and t["ask"]:
                done.add(("min_high", w0["id"]))
                try:
                    from .pricing import estimate
                    e = estimate(m).get("grades", {}).get(mine[0]["prelim_grade"])
                except Exception:
                    e = None
                # its own random stream, so the reminder does not reshuffle the rest of the simulated week
                r2 = random.Random(f"{self.seed}-{p.pid}-{w0['id']}")
                if e and t["ask"] > e["high"] and r2.random() < 0.5:
                    t["ask"] = round((e["low"] + e["high"]) / 2, 2)
                    self.say(p, r2.choice([f"minimum {t['ask']:.2f}", f"ok lower my minimum to {t['ask']:.2f}"]), r2.randint(10, 300))
        for l in [x for x in lots if x["status"] == "unsold" and not x.get("carried_from")]:
            if ("carry", l["id"]) not in done:
                done.add(("carry", l["id"]))
                r3 = random.Random(f"{self.seed}-carry-{l['id']}")      # its own stream, as for the reminder
                if r3.random() < 0.6:
                    self.say(p, r3.choice(["NEXT", "next", "next pool", "ok next"]), r3.randint(30, 600))
                    return
        if m.db.val("SELECT COUNT(*) FROM settlements WHERE farmer_id=? AND status='cash_reported'", (p.pid,)) and \
                ("cash", now.date()) not in done:
            done.add(("cash", now.date()))
            self.say(p, "received, thank you" if r.random() < 0.95 else "I did not get the money", r.randint(10, 120)); return
        w = m.week()
        # coffee that did not sell last time is the farmer's again: at the next pool a real farmer offers it again,
        # often a little cheaper, sells it to a trader, or first asks why it did not sell
        if w["phase"] == "intake" and lots and lots[0]["status"] == "unsold" and ("unsold", lots[0]["id"]) not in done:
            done.add(("unsold", lots[0]["id"]))
            x = r.random()
            if x < 0.2:
                self.say(p, r.choice(["why did nobody buy my coffee last week?", "will my coffee sell this time?"]),
                         r.randint(30, 600))
            if x < 0.3:
                t["sells_off"] = w["id"]                 # sold it to a trader instead; back next cycle
            elif t["ask"] and x < 0.65:
                t["ask"] = round(t["ask"] * r.uniform(0.9, 0.95), 2)
            if x >= 0.3:
                t["stock"] = t.get("stock", 0) + (lots[0]["kg"] or 0)     # the unsold coffee is the farmer's again
        if t.get("sells_off") == w["id"]:
            return
        has_open = any(l["status"] in ("offered", "in_auction", "priced") for l in lots)
        if w["phase"] == "intake" and t["sells"] and ("offer", w["id"]) not in done and not has_open:
            done.add(("offer", w["id"]))
            # this week's picking goes into the farmer's stock; it offers once it has a sack (25 kg) to sell,
            # most of what it has, a few weeks at a time (not every farmer sells every week)
            t["stock"] = t.get("stock", 0) + t["crop"] * t["link"] * season_f(w["id"]) / SEASON_SUM * r.uniform(0.7, 1.3)
            if t["stock"] < 25 or r.random() > 0.75:
                return
            t["kg"] = int(min(t["stock"], 600) // 5 * 5)
            t["stock"] -= t["kg"]
            close = m.times(w)["intake_close"]
            room = max(30, int((close - now).total_seconds() // 60) - 120)
            if r.random() < 0.85:     # offers trickle in over the window: a few at once, most over the next day or two
                self.say(p, self.offer_text(p), int(r.triangular(30, room, 30 + 0.35 * (room - 30))))
            return
        # now and then, a question (most about their own coffee), small talk, or a complaint
        per_step = self.step_minutes / (24 * 60)
        if r.random() < 0.2 * per_step and 7 <= now.hour <= 20:     # about one question a farmer every five days
            stt = lots[0]["status"] if lots else None
            pool = self.QUESTIONS.get(stt) if stt in self.QUESTIONS and r.random() < 0.6 else self.QUESTIONS["any"]
            self.say(p, r.choice(pool), r.randint(1, 30))
        elif r.random() < 0.006 * per_step and 7 <= now.hour <= 20:
            self.say(p, r.choice(self.QUESTIONS["odd"]), r.randint(1, 30))
        elif r.random() < 0.002 * per_step and lots and lots[0]["status"] in ("inspected", "settled", "yes"):
            self.say(p, r.choice(self.QUESTIONS["complaint"]), r.randint(1, 30))

    def driver_policy(self, p: Person) -> None:
        """A virtual driver: prices open jobs, takes the ones they win, collects at each farm with the farmer's pickup
        code (or reports the farmer missing), then reports delivery. Everything goes through SMS."""
        if p.pid in self.held or p.plans:
            return
        t, r, m, now = p.traits, p.rng, self.m, self.clock.now()
        done = t.setdefault("done", set())
        pin = t["pin"]
        st = m.convo(p.phone)
        j = m.db.one("SELECT * FROM truck_jobs WHERE code=?", (st.get("job"),)) if st.get("job") else None
        if j and j["status"] == "tender" and ("bid", j["id"]) not in done:
            done.add(("bid", j["id"]))
            if t["bids"]:
                price = round(j["total_kg"] * t["rate"] * r.uniform(0.9, 1.1))
                self.say(p, r.choice([f"{price}", f"I can do it for ${price}", f"my price {price} dollars", f"${price}"]), r.randint(5, 35))
            return
        mine = m.db.one("SELECT * FROM truck_jobs WHERE driver_id=? AND status='awarded'", (p.pid,))
        if mine and ("accept", mine["id"]) not in done:
            done.add(("accept", mine["id"]))
            if t["accepts"]:
                self.say(p, r.choice(["yes", "Yes, I take the job", "ok", "accept"]), r.randint(1, 20))
            return
        open_jobs = m.db.q("SELECT * FROM truck_jobs WHERE driver_id=? AND status IN ('accepted','picking') ORDER BY id", (p.pid,))
        # a job whose lots are all collected but whose 'delivered' text was sent on a weekend (Dure is closed) is sent again
        for oj in open_jobs:
            if ("run", oj["id"]) in done and now.weekday() < 5 and 8 <= now.hour < 17 and ("redeliver", oj["id"], now.date()) not in done \
                    and not any(m.lot(c) and m.lot(c)["status"] == "yes" for s_ in json.loads(oj["stops"]) for c in s_["lots"]):
                done.add(("redeliver", oj["id"], now.date()))
                self.say(p, r.choice(["delivered", "all delivered", "arrived, unloaded"]), r.randint(1, 20))
                return
        # the next job still to be collected (an older job waiting on its delivery text must not hide a newer one)
        job = next((x for x in open_jobs if ("run", x["id"]) not in done), None)
        if job and ("run", job["id"]) not in done:
            from .dispatch import pickup_day
            days = t.setdefault("days", {})
            day = days.setdefault(job["id"], pickup_day(m, job))     # the day the pickup list named (fixed once known)
            start = day.replace(hour=8, minute=0)
            if now < start - timedelta(minutes=30):
                return
            done.add(("run", job["id"]))
            k = 0
            for s_ in json.loads(job["stops"]):
                for c in s_["lots"]:
                    l = m.lot(c)
                    if not l or l["status"] != "yes":
                        continue
                    k += 1
                    tr = self.truth.get(c, {})
                    when = max(now, start) + timedelta(minutes=20 * k)
                    if tr.get("shows", True):
                        p.plans.append((when, "buy", r.choice([f"picked {l['bags']} bags code {l['pickup_code']}",
                                                                 f"got {l['bags']} sacks, code {l['pickup_code']}",
                                                                 f"code {l['pickup_code']} {l['bags']} bags loaded"]) + f" #{pin}"))
                        self.truth.setdefault(c, {})["delivered_by"] = when + timedelta(hours=4)
                    else:
                        p.plans.append((when, "buy", f"farmer {k} was not there #{pin}"))
            p.plans.append((max(now, start) + timedelta(minutes=20 * k + 180), "buy", r.choice(["delivered", "all delivered", "arrived, unloaded"]) + f" #{pin}"))

    def new_truth(self, p: Person, l: dict) -> None:
        """The real quality of a farmer's new lot (what the intake check will find), and maybe a photo of it."""
        t, r, now = p.traits, p.rng, self.clock.now()
        code = l["code"]
        g = t["grade"]
        # what the check finds, on its own stream per lot so the rest of the simulated week is unchanged.
        # Most lots are what the farmer said; about one in eight slips a grade (foreign matter or wet beans). Before,
        # grade B's foreign matter ran 0.5-1.4% across the 1.0% B limit, so half of all B coffee was checked as C and
        # buyers were refunded 12-17% of what they paid every week.
        q = random.Random(f"{self.seed}-truth-{code}")
        fm = {"A": q.uniform(0.1, 0.45), "B": q.uniform(0.5, 0.95), "C": q.uniform(0.6, 1.8)}[g]
        if g != "C" and q.random() < 0.08:
            fm = q.uniform(1.05, 1.5)                                 # a dirty batch: one grade down
        moist = q.uniform(10.5, 11.4) if g != "C" else q.uniform(11.6, 12.4)
        if not t.get("dry", True):
            # a farmer who does not dry well brings wet coffee about half the time: it slips a grade or is refused.
            # After coffee of theirs was refused, most learn to dry it properly.
            refused = self.m.db.val("SELECT COUNT(*) FROM lots WHERE farmer_id=? AND status='rejected'", (p.pid,))
            if refused and q.random() < 0.7:
                t["dry"] = True
            elif q.random() < 0.5:
                moist += q.uniform(0.8, 1.8)
        self.truth[code] = {"moist": moist, "fm": fm,
                            "splits": {"A": r.uniform(1, 5), "B": r.uniform(7, 22), "C": r.uniform(25, 80)}[g],
                            "shows": t["shows_up"], "pid": p.pid}
        if t["photo"] and (self.m.grader or self.bank):
            p.plans.append((now + timedelta(minutes=r.randint(2, 60)), "photo", g))

    def bank_photo(self, p: Person, grade: str) -> tuple[bytes, dict | None]:
        """A real photo for this farmer from the bank, with the grade the photo grader gave it beforehand. Each photo
        belongs to one farmer (no two farmers send the same picture); most farmers' photos match their real grade."""
        r = p.rng
        mine = [b for b in self.bank if self.bank_owner.get(b["file"]) == p.pid]
        free = [b for b in self.bank if b["file"] not in self.bank_owner]
        pool = mine if mine and r.random() < 0.5 else free or mine
        if not pool:
            data, src = self.own_photo(p, grade)
            if src is None:
                return data, None
            return data, {"kind": src["kind"], "grade": src.get("grade"), "conf": src.get("conf"), "reason": src.get("reason"),
                          "probs": src.get("probs") or {}, "precomputed": True, "source": src.get("credit")}
        fit = [b for b in pool if b.get("grade") == grade]
        b = r.choice(fit if fit and r.random() < 0.8 else pool)
        self.bank_owner[b["file"]] = p.pid
        res = {"kind": b["kind"], "grade": b.get("grade"), "conf": b.get("conf"), "reason": b.get("reason"),
               "probs": b.get("probs") or {}, "precomputed": True, "source": b.get("credit")}
        return (BANK / b["file"]).read_bytes(), res

    def own_photo(self, p: Person, grade: str) -> bytes:
        """Each virtual farmer's own picture once the bank is used up: a close-up of green beans of that grade from the
        bank, cropped closer (as a farmer holding the phone near the beans would) and lit a little differently."""
        import io
        from PIL import Image, ImageEnhance
        r = p.rng
        same = [b for b in self.bank if b.get("grade") == grade] or list(self.bank)
        entry = r.choice(same) if same else None
        src = BANK / entry["file"] if entry else SAMPLES / f"sample_{grade}.jpg"
        im = Image.open(src).convert("RGB")
        w, h = im.size
        zoom = r.uniform(0.55, 0.8)                     # keep 55-80% of the frame: the beans fill the picture
        cw, ch = int(w * zoom), int(h * zoom)
        dx, dy = r.randint(0, w - cw), r.randint(0, h - ch)
        im = im.crop((dx, dy, dx + cw, dy + ch))
        im = ImageEnhance.Brightness(im).enhance(r.uniform(0.92, 1.08))
        buf = io.BytesIO(); im.save(buf, "JPEG", quality=r.randint(80, 92))
        return buf.getvalue(), entry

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
            if a["action"] == "buyer_not_prepaid":          # remind first; credit only if the money still has not come
                age = now - parse(a["created_at"])
                if age >= timedelta(minutes=30) and not self.rt.db.flag("reminded:{auction_id}:{buyer_id}".format(**json.loads(a["params"]))):
                    op.remind_buyer(a["id"], "operator (simulated)")
                    self.events.append(f"{now:%a %H:%M} operator reminded a buyer by SMS")
                elif age >= timedelta(hours=4):
                    op.resolve(a["id"], True, "operator (simulated)")
                    self.events.append(f"{now:%a %H:%M} operator allowed a buyer credit")
                continue
            if now - parse(a["created_at"]) >= timedelta(minutes=30):
                approve = True
                if a["action"] == "accept_below_reserve":
                    # like a real operator: a price a little under the reserve is taken, a much lower one is refused
                    # and the coffee waits for the next auction (a coin flip here made supply swing week to week)
                    pa = json.loads(a["params"])
                    au = self.rt.db.one("SELECT result FROM auctions WHERE id=?", (pa["auction_id"],))
                    r = (json.loads(au["result"] or "{}") if au else {}).get(pa["book"]) or {}
                    approve = bool(r.get("price") and r.get("reserve") and r["price"] >= 0.94 * r["reserve"])
                    if pa.get("why") == "opening_price":         # likely collusion: taken only at the reserve or above
                        approve = bool(r.get("price") and r.get("reserve") and r["price"] >= r["reserve"])
                op.resolve(a["id"], approve, "operator (simulated)")
                self.events.append(f"{now:%a %H:%M} operator {'approved' if approve else 'rejected'} {a['action']}")
        if self.rescue_trucks:
            self.rescue_failed_trucks()

    def rescue_failed_trucks(self) -> None:
        """A truck job nobody took: the operator phones the big-truck driver and assigns it (as on the Deals page)."""
        from . import dispatch
        from .clock import parse
        now = self.clock.now()
        for j in self.rt.db.q("SELECT * FROM truck_jobs WHERE status='failed'"):
            failed_at = self.rt.db.val("SELECT MAX(created_at) FROM alerts WHERE text LIKE ?", (f"No driver for {j['code']} %",))
            if not failed_at or now - parse(failed_at) < timedelta(hours=2):
                continue                         # the operator needs a while to find a truck by phone
            big = next((p for p in self.people if p.role == "driver" and self.m.participant(p.pid)["capacity_kg"] >= j["total_kg"]
                        and p.traits.get("accepts")), None)
            if big:
                price = round(j["total_kg"] * big.traits["rate"] * 1.1, 2)
                dispatch.award(self.m, j["code"], big.pid, price)
                self.rt.db.x("UPDATE truck_jobs SET status='accepted' WHERE code=?", (j["code"],))
                dispatch.send_pickup_list(self.m, j["code"])
                self.m.journal_note(f"Operator arranged {j['code']} by phone with {self.m.participant(big.pid)['name']} at "
                                    f"{price:.2f} (simulated).")

    LATE_PAYER = 0.4     # share of buyers who let a deal's prepayment slip until reminded (alerts at about half the old rate)

    def buyers_pay(self) -> None:
        """Virtual buyers pay their invoices by bank transfer. Most pay within an hour or two of the farmers' answer.
        About four in ten let it slip: they pay soon after Dure's SMS reminder, or slowly once allowed credit."""
        from . import ledger
        db = self.rt.db
        for au in db.q("SELECT id FROM auctions WHERE status='done'"):
            for inv in ledger.invoices(self.m, au["id"]):
                if inv["balance"] <= 0.01:
                    continue
                late = random.Random(f"{self.seed}:{au['id']}:{inv['buyer_id']}").random() < self.LATE_PAYER
                if late and db.flag(f"reminded:{au['id']}:{inv['buyer_id']}"):
                    chance = 0.5                                  # the reminder works
                elif late:
                    credit = db.val("SELECT 1 FROM approvals WHERE action='buyer_not_prepaid' AND status='approved' AND params=?",
                                    (json.dumps({"auction_id": au["id"], "buyer_id": inv["buyer_id"]}, sort_keys=True),))
                    chance = 0.05 if credit else 0.01        # pays in the end, but late, unless reminded
                else:
                    chance = 0.6
                if self.rng.random() < chance:
                    ledger.record_receipt(self.m, au["id"], inv["buyer_id"], inv["balance"], "bank transfer (simulated)")

    def step(self, minutes: int = 15, operator: bool = True) -> None:
        self.step_minutes = minutes
        self.clock.advance(minutes)
        now = self.clock.now()
        if now.weekday() == 0 and now.hour == 5 and now.minute < minutes:
            # buyers post a new reference price every Monday (a random walk around the season's level)
            self.ref = round(self.ref * math.exp(self.rng.gauss(0, 0.025)), 2)
            self.rt.db.x("INSERT INTO market_prices(date,source,price,note) VALUES(?,?,?,?)",
                         (now.strftime("%Y-%m-%d"), "Simulated buyer posted price", self.ref, "sim"))
        for p in self.people:
            due = [x for x in p.plans if x[0] <= now]
            p.plans = [x for x in p.plans if x[0] > now]
            if p.pid in self.held:
                continue
            for _, ch, text in due:
                if ch == "photo":
                    data, pre = self.bank_photo(p, text)
                    self.m.handle_photo(self.m.s.sell_channel, p.phone, data, pre)
                else:
                    self.gw.inject(ch, p.phone, text)
        self.inspector_step()
        self.rt.step()
        for p in self.people:
            box = self.gw.inbox_of.get(p.phone, [])
            for text in box[p.seen:]:
                if p.pid not in self.held:
                    self.react(p, text)
            p.seen = len(box)
        for p in self.people:
            if p.role == "farmer":
                self.farmer_policy(p)
            elif p.role == "driver":
                self.driver_policy(p)
            elif p.role == "buyer":
                self.buyer_policy(p)
        self.buyers_pay()
        if operator:
            self.operator_step()

    # ------------------------------------------------------------------ skipping the hours when nothing can happen
    NIGHT_FROM, DAWN = 21, (5, 45)          # the calendar shows 06:00-21:00: nothing is planned outside it

    def _due_times(self, now: datetime) -> list[datetime]:
        """Every moment after `now` at which something is due: a person's planned text, a cycle's step, an auction's or truck's deadline."""
        db, m, out = self.rt.db, self.m, []
        for p in self.people:
            if p.pid not in self.held:
                out += [x[0] for x in p.plans if x[0] > now]
        for w in db.q("SELECT * FROM weeks WHERE phase NOT IN ('closed','cancelled','postponed','draft','idle')"):
            t = m.times(w)
            out += list(t.values()) + [t["pickup"] + timedelta(days=1, hours=18), t["intake_close"] - timedelta(hours=24)]
        for a in db.q("SELECT round1_close, round2_close, confirm_close, result FROM auctions WHERE status<>'done'"):
            out += [parse(a[k]) for k in ("round1_close", "round2_close", "confirm_close") if a[k]]
            try:
                vc = (json.loads(a["result"] or "{}").get("_pricing") or {}).get("vote_close")
                out += [parse(vc)] if vc else []
            except (ValueError, TypeError):
                pass
        out += [parse(j["accept_deadline"]) for j in db.q("SELECT accept_deadline FROM truck_jobs WHERE accept_deadline IS NOT NULL AND status NOT IN ('delivered','failed')")]
        hours = timedelta(hours=self.m.s.guardrails.change_mind_hours)
        out += [parse(l["updated_at"]) + hours for l in db.q("SELECT updated_at FROM lots WHERE status IN ('yes','no') AND updated_at IS NOT NULL")]
        return [t for t in out if t > now]

    def skip_quiet(self, limit: datetime | None = None) -> int:
        """Jump over a stretch of time in which nothing can happen: the weekend (Dure is closed) and the night outside the calendar
        (21:00 to 05:45, Monday 04:45 so the buyers' Monday price still comes at 05:00). It stops before anything that is due, and
        weekend texts from the simulated people arrive on Monday morning, when Dure answers them. Returns the minutes skipped."""
        now = self.clock.now()
        wd, hm = now.weekday(), (now.hour, now.minute)
        if wd >= 5 or (wd == 4 and now.hour >= self.NIGHT_FROM):
            land = (now + timedelta(days=(7 - wd) % 7 or 7)).replace(hour=4, minute=45)       # Monday dawn
            if wd == 4:
                land = (now + timedelta(days=3)).replace(hour=4, minute=45)
            weekend = True
        elif now.hour >= self.NIGHT_FROM or hm < self.DAWN:
            nxt = now + timedelta(days=1) if now.hour >= self.NIGHT_FROM else now
            land = nxt.replace(hour=self.DAWN[0], minute=self.DAWN[1])
            if nxt.weekday() == 0:
                land = land.replace(hour=4, minute=45)
            weekend, land = False, land
        else:
            return 0
        if limit is not None:
            land = min(land, limit)
        if land - now < timedelta(minutes=60):
            return 0
        if self.rt.db.val("SELECT COUNT(*) FROM messages WHERE direction='out' AND status IN ('queued','retry')"):
            return 0                                     # a text is still being sent: let the minutes run
        if weekend:                                      # what the people would have texted on Saturday or Sunday arrives on Monday morning
            for p in self.people:
                p.plans = [((land + timedelta(minutes=75 + p.rng.randint(0, 150)), ch, txt) if when.weekday() >= 5 and when >= now else (when, ch, txt))
                           for when, ch, txt in p.plans]
        due = self._due_times(now)
        if due:
            land = min(land, min(due))
        land = land.replace(minute=land.minute - land.minute % 15, second=0, microsecond=0)    # stop on a quarter hour, before the due moment
        if land - now < timedelta(minutes=60):
            return 0
        minutes = int((land - now).total_seconds() // 60)
        self.clock.advance(minutes)
        return minutes

    def run_until(self, t: datetime, minutes: int = 15, operator: bool = True) -> None:
        while self.clock.now() < t:
            self.step(minutes, operator)

    def run_week(self, operator: bool = True) -> None:
        self.run_until(self.clock.now() + timedelta(days=6), operator=operator)


def demo_runtime(db_path: str, seed: int = 7) -> Simulator:
    return Simulator(seed=seed, db_path=db_path)
