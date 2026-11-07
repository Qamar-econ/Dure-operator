"""Wires the parts together and runs the market loop."""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from .ai.brain import Brain
from .ai.llm import LocalLLM
from .ai.reader import Reader
from .clock import Clock, SimClock
from .config import Settings
from .db import DB
from .market import Market
from .operator import Operator
from .sms.gateway import Gateway


@dataclass
class Runtime:
    settings: Settings
    db: DB
    clock: Clock
    gateway: Gateway
    market: Market
    operator: Operator
    reader_llm: LocalLLM
    brain_llm: LocalLLM
    lock: threading.Lock = field(default_factory=threading.Lock)
    _briefing_day: str = ""

    def step(self) -> None:
        """One pass: read phones, advance deadlines, make decisions, send texts.

        All changes happen under one lock shared with the dashboard. The brain, which can take a
        minute on a laptop CPU, thinks outside the lock; its proposals are re-checked by the
        guardrails against the market as it is when they are executed."""
        with self.lock:
            self.market.poll()
            self.market.tick()
            state = self.operator.state()
        brain_props = self.operator.think(state)
        with self.lock:
            self.operator.tick(brain_props)
            self.market.pump_outbox()
        # Once a day from 06:00 the brain (if loaded) writes the operator's briefing. Text only, and in
        # its own thread so a slow model never delays SMS handling.
        now = self.market.now
        today = now.strftime("%Y-%m-%d")
        if self.brain_llm.available and now.hour >= 6 and self._briefing_day != today and \
                (self.db.flag("briefing") or {}).get("at", "")[:10] != today:
            self._briefing_day = today
            threading.Thread(target=self.operator.write_briefing, args=(self.brain_llm,), daemon=True).start()

    @property
    def simulated(self) -> bool:
        return isinstance(self.clock, SimClock)


def build(settings: Settings, db_path: str | Path, clock: Clock, gateway: Gateway) -> Runtime:
    db = DB(db_path)
    ai = settings.ai
    sec = settings.security
    reader_llm = LocalLLM(ai.reader_model, n_ctx=1024, n_threads=ai.n_threads, max_tokens=160,
                          expected_sha256=sec.reader_model_sha256)
    brain_llm = LocalLLM(ai.brain_model, n_ctx=4096, n_threads=ai.n_threads, max_tokens=400,
                         expected_sha256=sec.brain_model_sha256)
    market = Market(db, settings, clock, gateway, Reader(reader_llm, ai.reader_min_confidence))
    op = Operator(market, Brain(brain_llm))
    return Runtime(settings, db, clock, gateway, market, op, reader_llm, brain_llm)


class Loop(threading.Thread):
    """Runs the market every `interval` seconds in the background (live mode)."""

    def __init__(self, rt: Runtime, interval: float = 20.0):
        super().__init__(daemon=True)
        self.rt, self.interval = rt, interval
        self.stop_flag = threading.Event()
        self.last_error: str | None = None

    def run(self) -> None:
        while not self.stop_flag.is_set():
            try:
                self.rt.step()
                self.last_error = None
            except Exception as e:  # keep the market alive; show the error on the dashboard
                self.last_error = repr(e)
                self.rt.market.alert(f"Loop error: {e!r}", "critical")
            self.stop_flag.wait(self.interval)
