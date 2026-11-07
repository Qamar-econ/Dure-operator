"""Settings for one Dure market. Every number here is a default the operator can change.

Values are initial assumptions for a Zambia soybean pilot and must be checked with the
partner processor (grade limits) and the field team (times, costs).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field, asdict
from pathlib import Path


@dataclass
class Schedule:
    # weekday: Monday=0 ... Sunday=6, times are local (CAT)
    intake_open: tuple[int, str] = (0, "06:00")
    intake_close: tuple[int, str] = (2, "18:00")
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
    moisture: dict = field(default_factory=lambda: {"A": 12.0, "B": 13.0, "C": 14.0})
    foreign: dict = field(default_factory=lambda: {"A": 1.0, "B": 2.0, "C": 3.0})
    splits: dict = field(default_factory=lambda: {"A": 10.0, "B": 20.0, "C": 30.0})
    # Cold-start relative weights for blended settlement (A = 1.0).
    cold_start_weights: dict = field(default_factory=lambda: {"A": 1.00, "B": 0.95, "C": 0.90})
    # Reserve factors applied to the reference price.
    reserve_factor: dict = field(default_factory=lambda: {"A": 1.00, "B": 0.95, "C": 0.90})


@dataclass
class Guardrails:
    min_auction_kg: float = 5000.0          # about one truckload
    min_buyers: int = 2
    max_postpones_in_a_row: int = 1
    reserve_tolerance: float = 0.0          # clearing below reserve*(1-tol) needs approval
    haul_cost_per_kg: float = 0.30          # ZMW, used in reserve calculation
    truck_cap_per_kg: float = 0.45          # ZMW per kg; tenders above need approval
    express_risk: float = 70.0              # lot risk that triggers an express auction proposal
    advice_risk: float = 50.0               # lot risk that triggers storage advice
    premium_reputation: float = 70.0        # farmer reputation for the premium pool
    deposit_rate: float = 0.10              # share of awarded value buyers deposit
    stale_price_days: int = 14
    max_sms_per_minute: int = 20


@dataclass
class AIConfig:
    reader_model: str = ""                  # path to a GGUF file, empty = rules only
    brain_model: str = ""                   # path to a GGUF file, empty = rule policy only
    brain_mode: str = "shadow"              # off | shadow | active
    # In active mode only these actions may come from the brain; others stay rule-based.
    brain_actions_enabled: list = field(default_factory=list)
    reader_min_confidence: float = 0.6
    n_threads: int = 0                      # 0 = let llama.cpp decide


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
    session_hours: int = 12
    login_max_failures: int = 5             # then login is locked for 15 minutes
    sms_retention_days: int = 180           # raw SMS text is erased after this; trade records stay


@dataclass
class Settings:
    market_name: str = "Dure Soy Pilot"
    crop: str = "soybean"
    currency: str = "K"                     # Zambian kwacha
    bag_kg: float = 50.0
    timezone_label: str = "CAT"
    timezone: str = "Africa/Lusaka"        # schedule runs on this zone, not the laptop's
    sell_channel: str = "sell"
    buy_channel: str = "buy"
    schedule: Schedule = field(default_factory=Schedule)
    grades: Grades = field(default_factory=Grades)
    guardrails: Guardrails = field(default_factory=Guardrails)
    ai: AIConfig = field(default_factory=AIConfig)
    security: Security = field(default_factory=Security)
    # Android relay phones: {"sell": {"serial": "...", "port": 18765, "token": "..."}, "buy": {...}}
    phones: dict = field(default_factory=dict)

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2)

    @classmethod
    def load(cls, path: Path) -> "Settings":
        s = cls()
        if path.exists():
            raw = json.loads(path.read_text())
            for section, klass in (("schedule", Schedule), ("grades", Grades),
                                   ("guardrails", Guardrails), ("ai", AIConfig),
                                   ("security", Security)):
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
        return s

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.to_json())
        from .security import restrict_file      # holds phone relay tokens
        restrict_file(path)
