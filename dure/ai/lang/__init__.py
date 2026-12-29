"""Language packs for grounded answers: one module per language code (en.py; a new language adds <code>.py).

pack(code) gives the module or None. Grounded answers run only for a farmer whose language has a pack AND is listed in
settings ai.converse_languages (default ["en"]): a pack can exist before the Small AI has passed that language's test
set, and until it is listed the farmer gets Dure's own fixed texts in their language (messages.py).
"""
from __future__ import annotations

import importlib
import re

_CACHE: dict[str, object] = {}


def pack(code: str | None):
    code = (code or "").lower()
    if not re.fullmatch(r"[a-z]{2,3}", code):
        return None
    if code not in _CACHE:
        try:
            _CACHE[code] = importlib.import_module(f"{__name__}.{code}")
        except ImportError:
            _CACHE[code] = None
    return _CACHE[code]
