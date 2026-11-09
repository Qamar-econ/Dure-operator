"""Weather for the market location.

Live mode with the network on: the Open-Meteo forecast (current conditions, next 4 days), refreshed hourly.
Simulation: a made-up but consistent forecast for the simulated week (a rainy spell mid-week).
The rain outlook feeds the market: when heavy rain is likely within 48 hours, lots at risk get storage advice
and the operator AI considers an express auction (the operator can still override the rain flag).
"""
from __future__ import annotations

import math
import random
from datetime import datetime, timedelta

from . import net
from .clock import iso, parse

CODES = {0: "clear", 1: "mostly clear", 2: "partly cloudy", 3: "cloudy", 45: "fog", 48: "fog", 51: "drizzle",
         53: "drizzle", 55: "drizzle", 61: "light rain", 63: "rain", 65: "heavy rain", 80: "showers", 81: "showers",
         82: "heavy showers", 95: "thunderstorm", 96: "thunderstorm", 99: "thunderstorm"}


def kind(code: int) -> str:
    if code in (0, 1):
        return "sun"
    if code in (2, 3, 45, 48):
        return "cloud"
    if code >= 95:
        return "storm"
    return "rain"


def _rain_flag(days: list[dict]) -> bool:
    return any(d["rain_prob"] >= 60 or d["rain_mm"] >= 8 for d in days[:2])


def fetch_live(m) -> dict | None:
    n = m.s.network
    url = (f"https://{net.WEATHER_HOST}/v1/forecast?latitude={n.latitude:.3f}&longitude={n.longitude:.3f}"
           "&current=temperature_2m,weather_code,precipitation,wind_speed_10m"
           "&daily=weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum,precipitation_probability_max"
           "&timezone=auto&forecast_days=4")
    d = net.fetch_json(url)
    cur, dl = d.get("current", {}), d.get("daily", {})
    days = [{"date": dl["time"][i], "code": int(dl["weather_code"][i]), "kind": kind(int(dl["weather_code"][i])),
             "tmax": dl["temperature_2m_max"][i], "tmin": dl["temperature_2m_min"][i],
             "rain_mm": dl["precipitation_sum"][i] or 0, "rain_prob": dl["precipitation_probability_max"][i] or 0}
            for i in range(len(dl.get("time", [])))]
    code = int(cur.get("weather_code", 0))
    return {"source": "Open-Meteo forecast", "at": m.nows(), "now": {"temp": cur.get("temperature_2m"), "code": code,
            "kind": kind(code), "text": CODES.get(code, "weather"), "wind": cur.get("wind_speed_10m"),
            "rain_mm": cur.get("precipitation")}, "days": days, "rain_soon": _rain_flag(days)}


def simulated(m) -> dict:
    now = m.now
    days = []
    for i in range(4):
        d = (now + timedelta(days=i)).date()
        r = random.Random(d.toordinal())
        wet = d.weekday() in (2, 3) or r.random() < 0.2      # a rainy spell mid-week
        prob = r.randint(65, 90) if wet else r.randint(5, 35)
        code = r.choice([61, 63, 80]) if wet else r.choice([0, 1, 2, 3])
        days.append({"date": d.isoformat(), "code": code, "kind": kind(code), "tmax": round(24 + r.uniform(-3, 3)),
                     "tmin": round(15 + r.uniform(-2, 2)), "rain_mm": round(r.uniform(6, 25), 1) if wet else 0.0,
                     "rain_prob": prob})
    hour = now.hour + now.minute / 60
    t0 = days[0]
    temp = round(t0["tmin"] + (t0["tmax"] - t0["tmin"]) * max(0.0, math.sin((hour - 6) / 12 * math.pi)), 1)
    code = t0["code"] if 7 <= hour <= 19 or t0["kind"] == "rain" else 0
    return {"source": "simulated weather", "at": m.nows(), "now": {"temp": temp, "code": code, "kind": kind(code),
            "text": CODES.get(code, ""), "wind": 8, "rain_mm": 1.2 if t0["kind"] == "rain" else 0, "night": not 6 <= hour <= 18},
            "days": days, "rain_soon": _rain_flag(days)}


def refresh(m, simulated_mode: bool) -> dict | None:
    """Update the stored forecast if it is older than an hour. Returns the forecast or None."""
    last = m.db.flag("weather")
    if last and parse(last["at"]) > m.now - timedelta(hours=1):
        return last
    try:
        w = simulated(m) if simulated_mode else (fetch_live(m) if m.s.network.enabled and m.s.network.weather else None)
    except Exception as e:     # offline, refused or bad answer: keep the last forecast
        m.db.set_flag("weather_error", str(e)[:200], m.nows())
        return last
    if w:
        m.db.set_flag("weather", w, m.nows())
        if not m.db.flag("rain_manual"):
            m.db.set_flag("rain_forecast", bool(w["rain_soon"]), m.nows())
    return w
