"""Time source. The live app uses the computer clock; the simulator moves time itself."""
from __future__ import annotations

import threading
from datetime import datetime, timedelta


class Clock:
    def now(self) -> datetime:
        return datetime.now().replace(second=0, microsecond=0)


class SimClock(Clock):
    def __init__(self, start: datetime):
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


def parse(s: str | None) -> datetime | None:
    return datetime.strptime(s, "%Y-%m-%d %H:%M") if s else None
