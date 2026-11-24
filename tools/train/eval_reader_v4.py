"""Score Dure's understanding on the hand-written test messages (tools/train/test_reader_v4.json).

    python tools/train/eval_reader_v4.py                    # intent model only (no Small AI)
    python tools/train/eval_reader_v4.py path/to/model.gguf # with the Small AI

Scores: act (what the message is), topic (for questions and complaints), numbers (kg, bags, asking price, grade
when the message states them). A message counts as right only when every expected field matches."""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from dure.ai.understand import Understander  # noqa: E402


def main() -> None:
    llm = None
    if len(sys.argv) > 1:
        from dure.ai.llm import LocalLLM
        from dure.security import sha256_file
        llm = LocalLLM(sys.argv[1], n_ctx=2048, max_tokens=48, expected_sha256=sha256_file(sys.argv[1]))
        if not llm.available:
            raise SystemExit(f"model did not load: {llm.error}")
    u = Understander(llm)
    name = os.environ.get("DURE_TEST", "test_reader_v4.json")
    cases = json.loads((ROOT / "tools/train" / name).read_text())
    n = ok_act = ok_topic = n_topic = ok_all = 0
    misses = []
    t0 = time.time()
    for ctx, text, exp in cases:
        got = u.read(text, ctx)
        if got.pop("handoff", None):         # a question sent to the Dure officer is topic 'other'
            got["topic"] = "other"
        n += 1
        a = got.get("act") == exp.get("act")
        ok_act += a
        if "topic" in exp:
            n_topic += 1
            ok_topic += got.get("topic") == exp["topic"]
        def same(a, b):
            try:
                return abs(float(a) - float(b)) < 1e-6
            except (TypeError, ValueError):
                return str(a) == str(b)
        fields = all(same(got.get(k), v) for k, v in exp.items() if k not in ("lang",))
        ok_all += fields
        if not fields:
            misses.append((ctx, text, exp, {k: v for k, v in got.items() if k != "by"}))
    dt = (time.time() - t0) / max(1, n)
    print(f"{'Small AI + rules' if llm else 'intent model + rules'}: act {ok_act}/{n} ({ok_act / n:.0%}), "
          f"topic {ok_topic}/{n_topic}, all fields {ok_all}/{n} ({ok_all / n:.0%}), {dt * 1000:.0f} ms per message")
    for m in misses[:40]:
        print("  MISS", m)


if __name__ == "__main__":
    main()
