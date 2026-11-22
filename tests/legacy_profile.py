"""The Zambia soybean pilot profile (kwacha), removed from Dure in 3.2.1: Dure ships coffee in US dollars only.

The market engine is crop-neutral, and many engine tests were written against this soybean SMS flow. They keep running
on it here so that path stays covered, and it is the template for adding a crop profile back later."""
from dure.config import PROFILES, Settings

SOY = {
    "market_name": "Dure Soy Pilot", "crop": "soybean", "currency": "K", "currency_name": "kwacha",
    "bag_kg": 50.0, "timezone_label": "CAT", "timezone": "Africa/Lusaka", "languages": ["en"],
    "measures": {"moisture": "Moisture (%)", "foreign": "Foreign matter (%)", "splits": "Split beans (%)"},
    "grades": {"moisture": {"A": 12.0, "B": 13.0, "C": 14.0}, "foreign": {"A": 1.0, "B": 2.0, "C": 3.0},
               "splits": {"A": 10.0, "B": 20.0, "C": 30.0}},
    "guardrails": {"min_auction_kg": 5000.0, "haul_cost_per_kg": 0.30, "truck_cap_per_kg": 0.45},
    "example_offer": "6 bags dry K9 per kg",
    "network": {"latitude": -16.81, "longitude": 26.98},
}


def soy() -> Settings:
    PROFILES.setdefault("soy-zm", SOY)
    return Settings.for_profile("soy-zm")
