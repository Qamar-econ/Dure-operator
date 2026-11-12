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
           "&hourly=temperature_2m,precipitation_probability,weather_code"
           "&daily=weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum,precipitation_probability_max"
           "&timezone=auto&forecast_days=4")
    d = net.fetch_json(url)
    cur, dl = d.get("current", {}), d.get("daily", {})
    days = [{"date": dl["time"][i], "code": int(dl["weather_code"][i]), "kind": kind(int(dl["weather_code"][i])),
             "tmax": dl["temperature_2m_max"][i], "tmin": dl["temperature_2m_min"][i],
             "rain_mm": dl["precipitation_sum"][i] or 0, "rain_prob": dl["precipitation_probability_max"][i] or 0}
            for i in range(len(dl.get("time", [])))]
    code = int(cur.get("weather_code", 0))
    hl = d.get("hourly", {})
    now_h = cur.get("time", "")[:13]
    times = hl.get("time", [])
    i0 = next((i for i, t in enumerate(times) if t[:13] >= now_h), 0)
    hours = [{"t": times[i][11:16], "temp": hl["temperature_2m"][i], "rain": hl["precipitation_probability"][i] or 0,
              "kind": kind(int(hl["weather_code"][i]))} for i in range(i0, min(len(times), i0 + 24))]
    return {"source": "Open-Meteo forecast", "at": m.nows(), "hours": hours, "now": {"temp": cur.get("temperature_2m"), "code": code,
            "kind": kind(code), "text": CODES.get(code, "weather"), "wind": cur.get("wind_speed_10m"),
            "rain_mm": cur.get("precipitation")}, "days": days, "rain_soon": _rain_flag(days)}


CLIMATE = None


def climate() -> dict:
    """Ermera's weather statistics (dure/weather_ermera.json): for each month, how likely a rainy day (5 mm or more)
    follows a rainy or a dry day, how much it rains, and the day and night temperatures at about 1,500 m.
    From the ERA5 reanalysis, 2001-2024."""
    global CLIMATE
    if CLIMATE is None:
        import json
        from pathlib import Path
        CLIMATE = json.loads((Path(__file__).with_name("weather_ermera.json")).read_text(encoding="utf-8"))
    return CLIMATE


def _day(d, seed: int = 11) -> dict:
    """The simulated weather of one date: a rain chain that remembers yesterday (rainy spells last, as they do in
    Ermera), drawn the same way every time for the same date."""
    c = climate()["months"]
    wet = False
    out = None
    for k in range(20, -1, -1):                              # start the chain 20 days back so today's state is settled
        dd = d - timedelta(days=k)
        mo = c[str(dd.month)]
        r = random.Random(seed * 100003 + dd.toordinal())
        pw = mo["p_wet_after_wet"] if wet else mo["p_wet_after_dry"]
        wet = r.random() < pw
        if k == 0:
            q = mo["amount_q"]
            u = r.random()
            mm = q[0] if u < .1 else q[1] if u < .25 else q[2] if u < .5 else q[3] if u < .75 else q[4] if u < .9 else q[5]
            out = {"wet": wet, "mm": round(mm * r.uniform(0.85, 1.15), 1) if wet else round(r.uniform(0, 2.5), 1),
                   "tmax": round(mo["tmax"] + r.gauss(0, mo["tmax_sd"]) - (1.2 if wet else 0), 1),
                   "tmin": round(mo["tmin"] + r.gauss(0, mo["tmin_sd"]), 1), "p_ww": mo["p_wet_after_wet"],
                   "p_wd": mo["p_wet_after_dry"]}
    return out


def simulated(m) -> dict:
    """Weather for the simulation, drawn from Ermera's own climate statistics. The forecast for the next days is
    the chance of rain given today (what a forecaster would say); what actually happens is drawn from the same chain."""
    now = m.now
    days = []
    today = _day(now.date())
    p_next = 1.0 if today["wet"] else 0.0
    for i in range(4):
        d = (now + timedelta(days=i)).date()
        w = _day(d)
        if i == 0:
            prob = 85 if w["wet"] else 12
        else:
            p_next = p_next * w["p_ww"] + (1 - p_next) * w["p_wd"]
            prob = round(100 * p_next)
        code = (65 if w["mm"] >= 25 else 63 if w["mm"] >= 10 else 61) if w["wet"] else (2 if w["mm"] > 0.8 else 1)
        days.append({"date": d.isoformat(), "code": code, "kind": kind(code), "tmax": round(w["tmax"]), "tmin": round(w["tmin"]),
                     "rain_mm": w["mm"] if w["wet"] or i == 0 else round(w["mm"] * prob / 100, 1), "rain_prob": prob})
    hour = now.hour + now.minute / 60
    t0 = days[0]
    temp = round(t0["tmin"] + (t0["tmax"] - t0["tmin"]) * max(0.0, math.sin((hour - 6) / 12 * math.pi)), 1)
    wet_now = today["wet"] and 12 <= hour <= 19                # highland rain mostly falls in the afternoon
    code = t0["code"] if wet_now else (1 if 6 <= hour <= 18 else 0)
    hours = []
    for k in range(24):
        t = now + timedelta(hours=k)
        dd = days[min(3, (t.date() - now.date()).days)]
        hh = t.hour + 0.0
        tk = round(dd["tmin"] + (dd["tmax"] - dd["tmin"]) * max(0.0, math.sin((hh - 6) / 12 * math.pi)), 1)
        wet = dd["rain_prob"] >= 50 and 12 <= hh <= 19
        hours.append({"t": t.strftime("%H:00"), "temp": tk, "rain": dd["rain_prob"] if 12 <= hh <= 19 else max(5, dd["rain_prob"] // 4),
                      "kind": "rain" if wet else ("sun" if dd["kind"] == "sun" else "cloud")})
    return {"source": "simulated from Ermera's climate (ERA5 2001-2024)", "at": m.nows(), "hours": hours,
            "now": {"temp": temp, "code": code, "kind": kind(code), "text": CODES.get(code, ""), "wind": 8,
                    "rain_mm": t0["rain_mm"] if wet_now else 0, "night": not 6 <= hour <= 18},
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
