"""Wires the parts together and runs the market loop."""
from __future__ import annotations

import json
import re
import os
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
    weather: bool = False                  # refresh the forecast each step (the app turns it on)

    def step(self) -> None:
        """One pass: read phones, advance deadlines, make decisions, send texts.

        All changes happen under one lock shared with the dashboard. The brain, which can take a
        minute on a laptop CPU, thinks outside the lock; its proposals are re-checked by the
        guardrails against the market as it is when they are executed."""
        with self.lock:
            if self.weather:
                from .weather import refresh
                refresh(self.market, self.simulated)
            self.market.poll()
            self.market.tick()
            state = self.operator.state()
        brain_props = self.operator.think(state)
        with self.lock:
            self.operator.tick(brain_props)
            self.market.pump_outbox()
        # drafts for the officer (Small AI): written in their own thread, outside the lock, so SMS handling never waits
        t = getattr(self, "_drafter", None)
        if self.market.drafts and not (t and t.is_alive()):
            self._drafter = threading.Thread(target=self.market.write_drafts, args=(self.lock, 5), daemon=True,
                                             name="drafts")
            self._drafter.start()
        # After a cycle closes, its brief is written once and kept (checked numbers; the brain may polish the summary).
        closed = self.db.val("SELECT COUNT(*) FROM weeks WHERE phase='closed'")
        if closed != getattr(self, "_closed_seen", None):
            self._closed_seen = closed
            try:
                from .web import cycle_brief
                with self.lock:
                    cycle_brief.ensure(self.market, self.brain_llm if self.brain_llm.available else None)
            except Exception:
                pass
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


KNOWN_MODELS = json.loads((Path(__file__).parent / "ai" / "known_models.json").read_text(encoding="utf-8"))


def model_dirs() -> list[Path]:
    """Where model packs live: the user's own folder (updates) and the program's folder (shipped with Dure)."""
    import sys
    base = os.environ.get("LOCALAPPDATA") or os.path.join(Path.home(), ".local", "share")
    dirs = [Path(base) / "Dure" / "models", Path(sys.executable).parent / "models", Path(__file__).resolve().parents[1] / "models"]
    if os.environ.get("DURE_MODELS"):
        dirs.insert(0, Path(os.environ["DURE_MODELS"]))
    return dirs


def bundled_model(name: str) -> tuple[str, str]:
    """(path, sha256) of a model shipped with Dure (installer's models folder), or ("", "")."""
    import sys
    dirs = [os.environ.get("DURE_MODELS", ""), str(Path(sys.executable).parent / "models"),
            str(Path(__file__).resolve().parents[1] / "models")]
    for d in dirs:
        f = Path(d) / name if d else None
        if f and f.is_file() and not f.is_symlink():
            return str(f), KNOWN_MODELS[name]["sha256"]
    return "", ""


def coffee_model_paths(settings: Settings) -> dict:
    """Which model files to use. A model set by hand in settings wins; otherwise the chosen model pack, else the
    newest installed pack, else a loose bundled file. Nothing is written back to the settings, so a newer pack is
    picked up at the next start without editing anything."""
    from .ai import packs
    from .ai.photo_grader import MODEL_NAME
    ai, sec = settings.ai, settings.security
    found = packs.installed(*model_dirs())
    out = {}
    for role, path, sha, loose in (("reader", ai.reader_model, sec.reader_model_sha256, "dure-coffee-reader-v3-q8_0.gguf"),
                                   ("photo", ai.photo_model, sec.photo_model_sha256, MODEL_NAME)):
        pack = ""
        if not path:
            path, sha, pack = packs.choose(found, role, ai.pack)
        if not path:
            path, sha = bundled_model(loose)
        out[role] = {"path": path, "sha256": sha, "pack": pack}
    return out


_LOADED: dict = {}


def load_coffee_models(settings: Settings):
    """The SMS reader and the photo grader. Loaded once per file and shared by the live market and the simulation
    (the reader takes about 2 GB of memory; each model has its own lock, so the two markets take turns)."""
    from .ai.coffee_reader import CoffeeModel
    from .ai.photo_grader import PhotoGrader
    p = coffee_model_paths(settings)
    key_r = (p["reader"]["path"], p["reader"]["sha256"])
    key_g = (p["photo"]["path"], p["photo"]["sha256"])
    if p["reader"]["path"] and key_r not in _LOADED:
        _LOADED[key_r] = CoffeeModel(p["reader"]["path"], p["reader"]["sha256"], settings.ai.n_threads)
    if p["photo"]["path"] and key_g not in _LOADED:
        _LOADED[key_g] = PhotoGrader(p["photo"]["path"], p["photo"]["sha256"])
    return (_LOADED.get(key_r) if p["reader"]["path"] else None), (_LOADED.get(key_g) if p["photo"]["path"] else None)


SMALL_AI_FILES = ("Llama-Dure-reader-v51-3b-q4_k_m.gguf", "dure-reader-v51-3b-q4_k_m.gguf")   # Dure's fine-tune (the second is its pre-v1.0 file name); no other Small AI is used (the intent model decides without it)


def small_ai_ctx(path: str) -> int:
    """Context for the Small AI. Reading one SMS needs under 300 tokens, but a grounded answer (dure/ai/converse.py)
    carries the facts, the last few messages and the reply: about 1,200 tokens. 2048 costs about 170 MB more than 512,
    well inside the 16 GB Dure asks for."""
    return 2048


def load_verifier(settings: Settings):
    """The fact verifier (dure/ai/verify.py) from a model pack: an int8 ONNX model and its tokenizer. None if absent;
    grounded answers then rely on the first check alone."""
    if os.environ.get("DURE_NO_SMALL_AI"):
        return None
    from .ai import packs
    found = packs.installed(*model_dirs())
    mp, ms, _ = packs.choose(found, "verifier", settings.ai.pack)
    tp, ts, _ = packs.choose(found, "verifier_tokenizer", settings.ai.pack)
    if not mp or not tp:
        return None
    key = ("verifier", mp)
    if key not in _LOADED:
        from .ai.verify import FactVerifier
        _LOADED[key] = FactVerifier(mp, ms, tp, ts, settings.ai.n_threads)
    return _LOADED[key]


def load_small_ai(settings: Settings):
    """The Small AI that reads meaning (Llama 3.2 3B with Dure's fine-tune v5.1), from a model pack or the models
    folder. Loaded once and shared by the live market and the simulation. None if absent."""
    if os.environ.get("DURE_NO_SMALL_AI"):
        return None
    from .ai import packs
    path, sha, _ = packs.choose(packs.installed(*model_dirs()), "small_ai", settings.ai.pack)
    if path:                                              # a model pack (the usual way to get the 3B)
        key = ("small_ai", path)
        if key not in _LOADED:
            _LOADED[key] = LocalLLM(path, n_ctx=small_ai_ctx(path), n_threads=settings.ai.n_threads, max_tokens=48, expected_sha256=sha)
        if _LOADED[key].available:
            return _LOADED[key]
    for name in SMALL_AI_FILES:
        for d in model_dirs():
            f = Path(d) / name
            if f.is_file() and not f.is_symlink():
                key = ("small_ai", str(f))
                if key not in _LOADED:
                    sha = (KNOWN_MODELS.get(name) or {}).get("sha256", "")
                    _LOADED[key] = LocalLLM(str(f), n_ctx=small_ai_ctx(str(f)), n_threads=settings.ai.n_threads, max_tokens=48,
                                            expected_sha256=sha)
                llm = _LOADED[key]
                if llm.available:
                    return llm
    return None


def build(settings: Settings, db_path: str | Path, clock: Clock, gateway: Gateway, key: bytes | None = None) -> Runtime:
    db = DB(db_path, key=key)
    ai = settings.ai
    sec = settings.security
    coffee_model = grader = None
    coffee_model, grader = load_coffee_models(settings)
    reader_llm = (coffee_model.llm if coffee_model else
                  LocalLLM(ai.reader_model, n_ctx=1024, n_threads=ai.n_threads, max_tokens=160,
                           expected_sha256=sec.reader_model_sha256))
    brain_llm = LocalLLM(ai.brain_model, n_ctx=4096, n_threads=ai.n_threads, max_tokens=400,
                         expected_sha256=sec.brain_model_sha256)
    market = Market(db, settings, clock, gateway, Reader(None, ai.reader_min_confidence,
                                                         coffee_model=coffee_model, crop=settings.crop))
    market.grader = grader
    market.small_ai = load_small_ai(settings)
    market.verifier = load_verifier(settings)
    market.photo_dir = Path(db_path).parent / "photos"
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
            except Exception as e:  # keep the market alive; show the error on the dashboard (once an hour, see alert)
                self.last_error = repr(e)
                self.rt.market.alert(f"Loop error: {e!r}", "critical")
            try:
                self.snapshot()
            except Exception as e:
                self.rt.market.alert(f"Daily safety copy failed: {e!r}", "warn")
            self.stop_flag.wait(self.interval)

    KEEP_SNAPSHOTS = 7

    def snapshot(self) -> None:
        """Once a day, a copy of the database next to it (snapshots/dure-YYYY-MM-DD.db, the last seven kept), so a
        damaged disk file or a mistake costs at most a day. It stays in the same owner-only folder as the database;
        the encrypted backup for taking off the laptop is still made by the operator on Settings."""
        db = self.rt.db
        if db.path == ":memory:":
            return
        today = self.rt.market.now.strftime("%Y-%m-%d")
        folder = Path(db.path).parent / "snapshots"
        target = folder / f"dure-{today}.db"
        if target.exists():
            return
        folder.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(".tmp")
        db.backup(tmp)
        tmp.replace(target)
        from .security import restrict_file
        restrict_file(target)
        for old in sorted(folder.glob("dure-*.db"))[:-self.KEEP_SNAPSHOTS]:
            old.unlink(missing_ok=True)
