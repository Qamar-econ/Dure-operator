"""Settings for one Dure market. Every number here is a default the operator can change.

Values come from a crop profile (PROFILES) and are initial assumptions that must be checked with
the partner buyers (grade limits) and the field team (times, costs).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field, asdict
from pathlib import Path


@dataclass
class Schedule:
    # weekday: Monday=0 ... Sunday=6, times are local (Timor-Leste time)
    intake_open: tuple[int, str] = (0, "06:00")
    intake_close: tuple[int, str] = (2, "18:00")
    bidding_open: tuple[int, str] = (3, "08:00")     # the plan can be reviewed from intake close until this time
    round1_close: tuple[int, str] = (3, "11:00")
    round2_close: tuple[int, str] = (3, "14:00")
    confirm_minutes: int = 60
    vote_close: tuple[int, str] = (3, "20:00")
    tender_close: tuple[int, str] = (3, "22:00")
    accept_minutes: int = 30
    pickup_day: int = 4
    pickup_window: str = "08:00-12:00"
    express_round_hours: int = 3


@dataclass
class Grades:
    # Grade limits (max values). A lot that misses C is rejected.
    moisture: dict = field(default_factory=lambda: {"A": 11.5, "B": 12.0, "C": 12.5})
    foreign: dict = field(default_factory=lambda: {"A": 0.5, "B": 1.0, "C": 2.0})
    splits: dict = field(default_factory=lambda: {"A": 5.0, "B": 23.0, "C": 86.0})
    # Cold-start relative weights for blended settlement (A = 1.0).
    cold_start_weights: dict = field(default_factory=lambda: {"A": 1.12, "B": 1.00, "C": 0.76})
    # Reserve factors applied to the reference price.
    reserve_factor: dict = field(default_factory=lambda: {"A": 1.10, "B": 0.97, "C": 0.72})


@dataclass
class Guardrails:
    min_auction_kg: float = 600.0           # a pickup load of parchment
    min_buyers: int = 2
    max_postpones_in_a_row: int = 1
    reserve_tolerance: float = 0.0          # clearing below reserve*(1-tol) needs approval
    haul_cost_per_kg: float = 0.05          # $ per kg, used in the reserve calculation
    truck_cap_per_kg: float = 0.08          # $ per kg; tenders above need approval
    express_risk: float = 70.0              # lot risk that triggers an express auction proposal
    express_ask_hour: int = 16              # the one daily question about a quick sale is asked from this hour (pooling for the day is over)
    express_open_hour: int = 8              # an approved quick sale opens at this hour the next day
    advice_risk: float = 50.0               # lot risk that triggers storage advice
    buyer_fixed_reputation: float = 70.0    # buyer reputation needed for a fixed order (an operator can make a written exception)
    premium_reputation: float = 70.0        # farmer reputation that qualifies for standing orders (and is sold first)
    min_book_kg: float = 150.0              # smallest product (book) worth auctioning on its own
    buyer_cap: float = 0.5                  # first pass of the allocation: no buyer takes more than this share of a product
    unit_kg: float = 25.0                   # coffee is allocated to buyers in units of this many kg
    newcomer_share: float = 0.2             # share of every standing order kept for farmers new to Dure
    newcomer_sales: int = 3                 # a farmer with fewer sales than this counts as new
    allocation: str = "turns"               # who sells when there is more coffee than buyers took:
                                            # "turns" - one share per farmer per turn; in a turn newcomers first, a poor record last,
                                            #           then the lower minimum first ("any price" = the pool's floor),
                                            #           then the better record, then a weekly draw
                                            # "lots"  - (older) whole lots: minimum met, then reputation 70+, then quality risk
    turn_unit: str = "auto"                 # "turns": "auto" = sold kg / farmers, 25-50 kg in 25 kg steps; "sack" = always 50 kg
    poor_reputation: float = 60.0           # "turns": a proven farmer below this record sells after everyone else in the turn
    change_mind_hours: float = 2.0          # an automatic YES (minimum met) can be turned into NO for this long
    change_mind_penalty: float = 3.0        # record points lost for turning an automatic YES into a NO
    backfill_rounds: int = 2                # second-chance rounds after farmers say NO (90 minutes each)
    turn_band: float = 0.0                  # "turns": minimums within this many $ of each other count as equal
    deposit_rate: float = 0.10              # share of awarded value buyers deposit
    stale_price_days: int = 14
    max_sms_per_minute: int = 20


@dataclass
class AIConfig:
    reader_model: str = ""                  # path to a GGUF file, empty = rules only
    brain_model: str = ""                   # path to a GGUF file, empty = rule policy only
    brain_mode: str = "shadow"              # off | shadow (a model only gives a logged second opinion)
    # In active mode only these actions may come from the brain; others stay rule-based.
    brain_actions_enabled: list = field(default_factory=list)
    reader_min_confidence: float = 0.6
    pack: str = ""                          # model pack in use (empty = the newest installed pack)
    price_model: bool = True                # reserves also respect the fair-price estimate (dure/pricing.py)
    photo_model: str = ""                   # CLIP int8 ONNX for coffee photo grading, empty = no photo grading
    n_threads: int = 0                      # 0 = let llama.cpp decide
    phrase_answers: bool = False            # answers in the Small AI's words, numbers checked (dure/ai/phrase.py); off since 12/30: Dure's own texts
    # grounded answers: the Small AI answers the whole SMS from cited facts (dure/ai/converse.py). Off by default since
    # the v9 test (12/30): its answers were still wrong or misleading about a third of the time, and invented rules
    # slipped past both checks. Replies come from Dure's own texts; turn this on only with review_replies.
    converse: bool = False
    # languages the Small AI may answer in: each needs dure/ai/lang/<code>.py and a passed test set (docs/LANGUAGES.md)
    converse_languages: list = field(default_factory=lambda: ["en"])
    verify_facts: bool = True                # each sentence of a grounded answer must follow from its facts (dure/ai/verify.py, when installed)
    pick_answers: bool = True               # the Small AI (v10 and later) picks which of Dure's answers an SMS needs (dure/ai/answers.py)
    drafts: bool = True                     # the Small AI drafts a reply for the officer when a question goes to them
    review_replies: bool = False            # pilot start: each grounded answer waits for the operator's OK before it is sent


@dataclass
class Security:
    require_business_pin: bool = True       # buyers, drivers must add '#PIN' to binding commands
    sms_inspection: bool = False            # inspection results only from the logged-in dashboard
    pin_max_failures: int = 5               # then the participant is locked for 24 h
    max_inbound_per_hour: int = 30          # per phone number
    max_registrations_per_hour: int = 30    # new farmer sign-ups by SMS
    max_sms_chars: int = 480
    reader_model_sha256: str = ""           # model files load only if their hash matches
    brain_model_sha256: str = ""
    photo_model_sha256: str = ""
    session_hours: int = 12
    login_max_failures: int = 5             # then login is locked for 15 minutes
    sms_retention_days: int = 180           # raw SMS text is erased after this; trade records stay
    verify_sms_registration: bool = True    # farmers who register by SMS can sell after the officer checks them


@dataclass
class Trucks:
    auto_book: bool = True                  # book the best-fitting driver from the driver database; tender only as fallback


@dataclass
class Billing:
    freight_paid_by: str = "buyer"          # buyer: truck cost is added to buyers' invoices, farmers pay nothing
    buyer_monthly_fee: float = 0.0          # buyers' monthly service fee; 0 = not charged yet
    fee_grace_days: int = 7                 # bids are still accepted this many days after the fee is due
    service_fee_rate: float = 0.015         # Dure's fee on the goods value, paid by the buyer (farmers pay nothing)
    sms_cost: float = 0.02                  # cost of one outgoing SMS, for the unit economics
    prepay_before_pickup: bool = True       # a buyer's share is picked up only once it is prepaid into escrow


@dataclass
class Network:
    # Dure works offline. With this on, it may reach only these services, over HTTPS:
    enabled: bool = False
    weather: bool = True                    # Open-Meteo forecast for the market location (no account, no personal data)
    payments_host: str = ""                 # the mobile-money provider's API host, once a contract exists
    latitude: float = -8.84                 # Letefoho, Ermera
    longitude: float = 125.32


# Crop profiles: what the market trades, where, in which money and language, and how the intake
# check grades it. A new market starts from one profile; every value can then be edited.
DEFAULT_PROFILE = "coffee-tl"
# Version of the market rules the profiles define (grades, guardrails, schedule, money). A settings file saved under an
# older version is not allowed to override them: its old limits (a 5,000 kg minimum auction, say)
# made weeks of a small coffee market fall through. Phones, security, AI and network choices are always kept.
SETTINGS_REV = 4
PROFILE_OWNED = ("guardrails", "grades", "schedule", "measures", "currency", "currency_name", "example_offer", "bag_kg",
                 "timezone", "timezone_label", "languages", "market_name", "crop")
PROFILES = {
    # Timor-Leste parchment coffee (the hackathon build): Tetum and English SMS, photo grading,
    # fine-tuned SMS reader. Grades follow the SCA green coffee defect count per 350 g sample.
    "coffee-tl": {
        "market_name": "Dure", "crop": "coffee", "currency": "$", "currency_name": "US dollars",
        "bag_kg": 50.0, "timezone_label": "TLT", "timezone": "Asia/Dili", "languages": ["en"],
        "measures": {"moisture": "Moisture (%)", "foreign": "Foreign matter (%)", "splits": "Defects per 350 g (SCA)"},
        "grades": {"moisture": {"A": 11.5, "B": 12.0, "C": 12.5}, "foreign": {"A": 0.5, "B": 1.0, "C": 2.0},
                   "splits": {"A": 5.0, "B": 23.0, "C": 86.0},
                   "cold_start_weights": {"A": 1.12, "B": 1.00, "C": 0.76},
                   "reserve_factor": {"A": 1.10, "B": 0.97, "C": 0.72}},
        "guardrails": {"min_auction_kg": 600.0, "haul_cost_per_kg": 0.05, "truck_cap_per_kg": 0.08, "min_book_kg": 150.0},
        "example_offer": "I have 50 kg of coffee, minimum $2.60",
        "network": {"latitude": -8.84, "longitude": 125.32},
    },
    # Other crops are added here as new profiles later. Until then
    # Dure is coffee in US dollars only; settings saved under a removed profile are moved to coffee-tl at start.
}


@dataclass
class Settings:
    profile: str = "coffee-tl"
    rev: int = SETTINGS_REV
    market_name: str = "Dure"
    crop: str = "coffee"
    currency: str = "$"                     # US dollars (Timor-Leste's currency)
    currency_name: str = "US dollars"
    bag_kg: float = 50.0
    timezone_label: str = "TLT"
    timezone: str = "Asia/Dili"            # schedule runs on this zone, not the laptop's
    languages: list = field(default_factory=lambda: ["en"])
    measures: dict = field(default_factory=lambda: dict(PROFILES["coffee-tl"]["measures"]))
    example_offer: str = "I have 50 kg of coffee, minimum $2.60"
    sell_channel: str = "sell"
    buy_channel: str = "buy"
    schedule: Schedule = field(default_factory=Schedule)
    grades: Grades = field(default_factory=Grades)
    guardrails: Guardrails = field(default_factory=Guardrails)
    ai: AIConfig = field(default_factory=AIConfig)
    security: Security = field(default_factory=Security)
    billing: Billing = field(default_factory=Billing)
    trucks: Trucks = field(default_factory=Trucks)
    network: Network = field(default_factory=Network)
    # Android relay phones: {"sell": {"serial": "...", "port": 18765, "token": "..."}, "buy": {...}}
    phones: dict = field(default_factory=dict)
    # Dure Test Phone (simulation only): {"serial": "...", "token": "..."}; it reaches Dure through `adb reverse`
    testphone: dict = field(default_factory=dict)

    def __post_init__(self):
        # Settings() is a complete market of its profile (grades, guardrails, network too), not only its currency
        if self.profile in PROFILES:
            self._apply(PROFILES[self.profile])

    @classmethod
    def for_profile(cls, name: str) -> "Settings":
        """New settings for a crop profile (PROFILES)."""
        return cls(profile=name)

    def _apply(self, prof: dict) -> None:
        s = self
        for k, v in prof.items():
            if k == "grades":
                for g, lim in v.items():
                    setattr(s.grades, g, dict(lim))
            elif k in ("guardrails", "network"):
                for g, val in v.items():
                    setattr(getattr(s, k), g, val)
            else:
                setattr(s, k, v if not isinstance(v, (dict, list)) else json.loads(json.dumps(v)))

    @property
    def coffee(self) -> bool:
        return self.crop == "coffee"

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2)

    @classmethod
    def load(cls, path: Path, profile: str = "coffee-tl") -> "Settings":
        """Settings from path; a new market (no file yet) starts from `profile`."""
        s = cls.for_profile(profile if profile in PROFILES else DEFAULT_PROFILE)
        s.migrated_from = ""
        s.rules_reset = False
        if path.exists():
            raw = json.loads(path.read_text(encoding="utf-8"))
            if raw.get("profile") in PROFILES:
                s = cls.for_profile(raw["profile"])
                s.migrated_from, s.rules_reset = "", False
                if int(raw.get("rev") or 0) < SETTINGS_REV:
                    for k in PROFILE_OWNED:          # an older file: the profile's current rules, not the saved ones
                        raw.pop(k, None)
                    s.rules_reset = True
                raw.pop("rev", None)
            else:
                # a profile Dure does not ship: start from coffee in US dollars and keep
                # only what is not about the crop (phone pairing, security, AI choice, network switch)
                s.migrated_from = str(raw.get("profile") or "unknown")
                raw = {k: raw[k] for k in ("phones", "testphone", "security", "ai") if k in raw}
            for section, klass in (("schedule", Schedule), ("grades", Grades),
                                   ("guardrails", Guardrails), ("ai", AIConfig),
                                   ("security", Security), ("billing", Billing), ("network", Network),
                                   ("trucks", Trucks)):
                if section in raw:
                    vals = raw.pop(section)
                    for k, v in vals.items():
                        if isinstance(getattr(klass(), k, None), tuple):
                            v = tuple(v)
                        if hasattr(getattr(s, section), k):
                            setattr(getattr(s, section), k, v)
            for k, v in raw.items():
                if hasattr(s, k):
                    setattr(s, k, v)
            # money is defined by the profile, not by a saved file: an older settings.json could still carry the
            # currency of an older version and show it on a coffee market that trades in US dollars
            prof = PROFILES.get(s.profile)
            if prof:
                s.currency, s.currency_name = prof["currency"], prof["currency_name"]
                if s.currency not in str(s.example_offer):
                    s.example_offer = prof["example_offer"]
        return s

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.to_json(), encoding="utf-8")
        from .security import restrict_file      # holds phone relay tokens
        restrict_file(path)
