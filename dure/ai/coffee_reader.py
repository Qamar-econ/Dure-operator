"""The fine-tuned coffee reader (Qwen2.5-0.5B-Instruct + LoRA v2 from the hackathon, merged, 8-bit GGUF).

It answers with one line of JSON: lang, crop, kg, ask, any, grade, yn. Used only when the rules engine is not sure;
route_v2() in coffee_rules decides which reader to trust, field by field."""
from __future__ import annotations

import json
import re

SYSTEM = "You read SMS from coffee farmers for Dure. Return one line of JSON only."
KEYS = {"lang": (str, type(None)), "crop": (str, type(None)), "kg": (int, float, type(None)), "ask": (int, float, type(None)),
        "any": (bool,), "grade": (str, type(None)), "yn": (str, type(None))}
ALLOWED = {"lang": {"tet", "en", "unknown", None}, "crop": {"coffee", "other", None}, "grade": {"A", "B", "C", None},
           "yn": {"yes", "no", None}}


class CoffeeModel:
    def __init__(self, path: str, expected_sha256: str, threads: int = 0):
        from .llm import LocalLLM
        self.llm = LocalLLM(path, n_ctx=512, n_threads=threads, expected_sha256=expected_sha256)
        self.available = self.llm.available

    def read(self, msg: str, expect: str = "none") -> dict:
        expect = expect if expect in ("none", "kg", "ask", "decide", "grade") else "none"
        msg = " ".join(str(msg).split())[:320]
        txt = self.llm.chat([{"role": "system", "content": SYSTEM},
                             {"role": "user", "content": f"expect={expect}\nmsg: {msg}"}], max_tokens=60)
        return clean(txt) if txt is not None else {}


def clean(txt: str) -> dict:
    """Keep only well-formed fields with allowed values; anything else counts as 'not read'."""
    try:
        txt = re.sub(r"<think>.*?</think>", "", txt or "", flags=re.S)     # Qwen3 may open an empty thinking block
        d = json.loads(txt.strip().split("\n")[0])
    except (ValueError, IndexError):
        return {}
    if not isinstance(d, dict):
        return {}
    out = {}
    for k, types in KEYS.items():
        v = d.get(k)
        if not isinstance(v, types) or (k in ALLOWED and v not in ALLOWED[k]):
            v = False if k == "any" else None
        if k in ("kg", "ask") and v is not None and (isinstance(v, bool) or not (0 < v < 100000)):
            v = None
        out[k] = v
    return out
