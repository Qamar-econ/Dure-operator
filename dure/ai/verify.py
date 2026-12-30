"""Fact verifier: a second check on the Small AI's grounded answers (dure/ai/converse.py).

The first check (converse.check) is exact: numbers, days, names and words for actions or promises must come from the
cited facts. It cannot see a sentence that adds a rule or a reassurance in plain words ("your neighbour can sell
through your number", "the coffee will be kept safe"), which is how v6 and v7 went wrong. This check reads each
sentence of the reply with a small natural-language-inference model (DeBERTa-v3 base, MIT licence, int8 ONNX, about
200 MB, about 0.4 s an answer on two cores) and asks whether it follows from the cited facts. A sentence that does
not makes the reply fall back to Dure's own text. The same idea runs in IDinsight's Ask A Question (a factual
consistency score on every generated answer, with a fallback to the source content).

On the calibration set (v7 answers with an invented rule or a false premise planted in them) it caught 32 of 32,
where the Qwen3-14B judge caught 14 of 24. It is strict: it also turns down some faithful paraphrases, which then
fall back to Dure's text, the safe side. English only for now: another language needs a multilingual NLI model.
"""
from __future__ import annotations

import json
import re
import threading
from pathlib import Path

THRESHOLD = 0.5
# sentences that state no fact: a greeting, thanks, empathy, an invitation, or the hand-off line Dure adds itself
NO_FACT = re.compile(r"^(hello|hi|dear|good (morning|afternoon|evening)|thank|thanks|i understand|i'm sorry|sorry|"
                     r"don't worry|no problem|you're welcome|let me know|feel free|i've passed|i have passed|"
                     r"the (dure )?officer will|i've kept)", re.I)


def sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text or "") if s.strip()]


def as_fact(sentence: str) -> str:
    """The facts speak of 'the farmer'; the reply speaks to 'you'."""
    s = re.sub(r"\byour\b", "the farmer's", sentence, flags=re.I)
    s = re.sub(r"\byou're\b", "the farmer is", s, flags=re.I)
    s = re.sub(r"\byou\b", "the farmer", s, flags=re.I)
    return re.sub(r"\b(I'll|I will)\b", "Dure will", s)


class FactVerifier:
    def __init__(self, model_path: str, model_sha256: str, tokenizer_path: str, tokenizer_sha256: str, threads: int = 2):
        self.available, self.error = False, ""
        self._lock = threading.Lock()
        mp, tp = Path(model_path or ""), Path(tokenizer_path or "")
        if not mp.is_file() or not tp.is_file():
            self.error = "fact verifier files not found"
            return
        from ..security import sha256_file
        if sha256_file(str(mp)).lower() != (model_sha256 or "").lower() or \
                sha256_file(str(tp)).lower() != (tokenizer_sha256 or "").lower():
            self.error = "fact verifier fingerprint does not match; not loaded"
            return
        try:
            import onnxruntime as ort
            from tokenizers import Tokenizer
            o = ort.SessionOptions()
            o.intra_op_num_threads = threads
            self._sess = ort.InferenceSession(str(mp), o, providers=["CPUExecutionProvider"])
            labels = mp.with_name("nli_labels.json")
            lab = json.loads(labels.read_text()) if labels.is_file() else {"0": "entailment"}
            seq = int(lab.pop("seq", 320))                 # the model was exported for a fixed length
            self._tok = Tokenizer.from_file(str(tp))
            self._tok.enable_truncation(seq)
            self._tok.enable_padding(length=seq, pad_id=0)
            self._entail = int(next(k for k, v in lab.items() if v == "entailment"))
            self.available = True
        except Exception as e:                       # a broken install leaves grounded answers on the first check
            self.error = f"fact verifier unavailable: {e}"

    def entail(self, premise: str, hypothesis: str) -> float:
        import numpy as np
        enc = self._tok.encode(premise, hypothesis)
        ids = np.array([enc.ids], dtype=np.int64)
        mask = np.array([enc.attention_mask], dtype=np.int64)
        with self._lock:
            logits = self._sess.run(["logits"], {"input_ids": ids, "attention_mask": mask})[0][0]
        e = np.exp(logits - logits.max())
        return float(e[self._entail] / e.sum())

    def check(self, reply: str, facts: list[str]) -> str | None:
        """Why the reply may not be sent (the first sentence no cited fact supports), or None."""
        if not self.available:
            return None
        facts = [f for f in facts if f]
        if not facts:
            return None
        joined = " ".join(facts)
        for s in sentences(reply):
            if NO_FACT.match(s) or len(s.split()) <= 3:
                continue
            words = re.findall(r"[A-Za-z]{3,}", s)
            if len(re.findall(r"\d", s)) >= 4 and len(words) <= 5:
                continue        # a line of figures ("Grade A: $2.88-$3.42"): the first check compares every number exactly
            h = as_fact(s)
            best = self.entail(joined, h)
            for f in facts:
                if best >= THRESHOLD:
                    break
                best = max(best, self.entail(f, h))
            if best < THRESHOLD:
                return f"a sentence the facts do not support: \u201c{s[:80]}\u201d"
        return None
