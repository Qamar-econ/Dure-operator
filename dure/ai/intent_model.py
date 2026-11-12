"""Dure's fast intent model: what a farmer's SMS is doing and what it asks about, in under a millisecond.

A fastText-style classifier trained by Dure (tools/train/train_intent.py): hashed word, word-pair and character
n-grams plus the conversation context -> a 32-number average -> one of the labels below. It is the fallback when
the Small AI (the fine-tuned Llama 3.2 3B reader) is not loaded or busy, and a second opinion when it is.
It only names the act and topic; numbers are always read by the rules engine and checked against the message.
Pure numpy, int8 weights, about 0.5 MB.
"""
from __future__ import annotations

import base64
import json
import re
from pathlib import Path

import numpy as np

MODEL = Path(__file__).with_name("intent_model.json")


def norm(t: str) -> str:
    t = t.lower().replace("’", "'").replace("´", "'")
    t = re.sub(r"\d+(?:[.,]\d+)?", " 9 ", t)           # numbers are read by rules; the shape matters, not the value
    t = re.sub(r"[^a-z0-9à-ÿ'$? ]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def fnv(s: str) -> int:
    h = 0x811C9DC5
    for ch in s:
        h ^= ord(ch)
        h = (h * 0x01000193) & 0xFFFFFFFF
    return h


def feats(text: str, ctx: str, B: int) -> list[int]:
    w = norm(text).split()
    f = ["x:" + ctx] + ["w:" + x for x in w] + ["b:" + a + "_" + b for a, b in zip(w, w[1:])]
    f += ["xw:" + ctx + "_" + x for x in w[:2]]                 # "yes" after a price is not "yes" after a read-back
    for x in w:
        x = "<" + x + ">"
        for n in (3, 4, 5):
            f += ["c:" + x[i:i + n] for i in range(len(x) - n + 1)]
    return [fnv(s) % B for s in f] or [0]


class IntentModel:
    def __init__(self, path: Path = MODEL):
        self.available = False
        try:
            j = json.loads(path.read_text(encoding="utf-8"))
            dec = lambda s: np.frombuffer(base64.b64decode(s), dtype=np.int8).astype(np.float32)
            self.B, self.D, self.labels = j["B"], j["D"], j["labels"]
            self.E = dec(j["E"]).reshape(self.B, self.D) * j["es"]
            self.W = dec(j["W"]).reshape(self.D, len(self.labels)) * j["ws"]
            self.b = np.array(j["b"], np.float32)
            self.test = j.get("test")
            self.available = True
        except (OSError, ValueError, KeyError):
            pass

    def predict(self, text: str, ctx: str = "none") -> tuple[str, str | None, float]:
        """(act, topic, confidence)"""
        if not self.available:
            return "unclear", None, 0.0
        z = self.E[feats(text, ctx, self.B)].mean(0) @ self.W + self.b
        p = np.exp(z - z.max())
        p /= p.sum()
        k = int(p.argmax())
        act, _, topic = self.labels[k].partition(":")
        return act, topic or None, float(p[k])
