"""Time source. The live app uses the computer clock; the simulator moves time itself."""
from __future__ import annotations

import threading
from functools import lru_cache
from datetime import datetime, timedelta


class Clock:
    """Market time in the market's own time zone, whatever the laptop's clock is set to."""

    def __init__(self, tz: str = "Africa/Lusaka"):
        from zoneinfo import ZoneInfo     # Windows needs the tzdata package (in requirements.txt)
        self.tz = ZoneInfo(tz)

    def now(self) -> datetime:
        return datetime.now(self.tz).replace(second=0, microsecond=0, tzinfo=None)


class SimClock(Clock):
    def __init__(self, start: datetime):  # noqa: super().__init__ not needed: simulated time has no zone
        self._t = start.replace(second=0, microsecond=0)
        self._lock = threading.Lock()

    def now(self) -> datetime:
        with self._lock:
            return self._t

    def advance(self, minutes: int = 15) -> datetime:
        with self._lock:
            self._t += timedelta(minutes=minutes)
            return self._t

    def set(self, t: datetime) -> None:
        with self._lock:
            self._t = t


def week_anchor(t: datetime) -> datetime:
    """Monday 00:00 of the week containing t."""
    d = t - timedelta(days=t.weekday())
    return d.replace(hour=0, minute=0, second=0, microsecond=0)


def at(anchor: datetime, spec: tuple[int, str]) -> datetime:
    day, hm = spec
    h, m = (int(x) for x in hm.split(":"))
    return anchor + timedelta(days=day, hours=h, minutes=m)


def iso(t: datetime | None) -> str | None:
    return t.strftime("%Y-%m-%d %H:%M") if t else None


@lru_cache(maxsize=8192)
def _parse(s: str) -> datetime:
    if len(s) == 16 and s[4] == "-" and s[10] == " ":
        return datetime.fromisoformat(s)                       # fast path, same format as below
    return datetime.strptime(s, "%Y-%m-%d %H:%M")


def parse(s: str | None) -> datetime | None:
    return _parse(s) if s else None
