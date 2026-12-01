"""One Dure window at a time.

Every open Dure page (the app window or a browser tab) claims the market with a random id and keeps it with a
heartbeat. A second page that opens while the first is alive is told so and shows "Dure is open in another window"
instead of the dashboard; its operator can take over with one click, which tells the first page the same.
Only ever one page holds the claim, so two people (or two tabs) never work on the market side by side by accident.
"""
from __future__ import annotations

import re
import threading
import time

STALE_AFTER = 75.0        # seconds without a heartbeat: a hidden tab is throttled by the browser, so be generous
ID_OK = re.compile(r"^[A-Za-z0-9_-]{8,64}$")


class Windows:
    def __init__(self, clock=time.monotonic, stale_after: float = STALE_AFTER):
        self._clock, self._stale = clock, stale_after
        self._lock = threading.Lock()
        self.owner: str | None = None
        self._seen = 0.0

    def _free(self, now: float) -> bool:
        return self.owner is None or now - self._seen > self._stale

    def claim(self, cid: str, prev: str | None = None, take: bool = False) -> bool:
        """A page opens. `prev` is the id this same tab had before a reload, so a reload never blocks itself."""
        with self._lock:
            now = self._clock()
            if take or self._free(now) or self.owner == cid or (prev is not None and self.owner == prev):
                self.owner, self._seen = cid, now
                return True
            return False

    def beat(self, cid: str) -> bool:
        with self._lock:
            now = self._clock()
            if self.owner == cid or self._free(now):
                self.owner, self._seen = cid, now
                return True
            return False

    def release(self, cid: str) -> None:
        with self._lock:
            if self.owner == cid:
                self.owner = None

    def active(self) -> bool:
        with self._lock:
            return not self._free(self._clock())


WINDOWS = Windows()
