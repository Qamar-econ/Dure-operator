"""Score how well a reader picks Dure's answers (dure/ai/answers.py) on tools/train/test_answers_v10.json.

  python tools/eval_answers.py                       # rules only
  python tools/eval_answers.py --model reader.gguf   # the Small AI

A message passes when every question in it got one of its right answers and nothing else was picked ("clean").
"covered" counts messages where every question was answered, extra picks allowed.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dure.ai import answers  # noqa: E402
from dure.app import build  # noqa: E402
from dure.clock import SimClock  # noqa: E402
from dure.config import Settings  # noqa: E402
from dure.sms.gateway import SimGateway  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="")
    ap.add_argument("--set", default=str(Path(__file__).parent / "train" / "test_answers_v10.json"))
    ap.add_argument("--show", action="store_true")
    a = ap.parse_args()
    from datetime import datetime
    rt = build(Settings(), ":memory:", SimClock(datetime(2026, 11, 10, 10, 0)), SimGateway())
    m = rt.market
    llm = None
    if a.model:
        from dure.ai.llm import LocalLLM
        from dure.security import sha256_file
        llm = LocalLLM(a.model, n_ctx=2048, expected_sha256=sha256_file(a.model))
        assert llm.available, llm.error
    items = json.loads(Path(a.set).read_text(encoding="utf-8"))
    clean = covered = feel = feel_n = other_ok = other_n = 0
    t0 = time.time()
    for it in items:
        r = (answers.model_pick(llm, it["text"]) if llm else None) or answers.rule_pick(m, it["text"])
        got = set(r["answers"])
        need = [set(g) for g in it["need"]]
        allowed = set().union(*need) if need else set()
        cov = all(g & got for g in need)
        ok = cov and got <= allowed and (bool(need) or not got)
        covered += cov
        clean += ok
        if "feeling" in it:
            feel_n += 1
            feel += (answers.feeling_of(it["text"]) if answers.feeling_of(it["text"]) != "none" else r["feeling"]) == it["feeling"]
        if it.get("other"):
            other_n += 1
            other_ok += bool(r["other"]) and not got
        if a.show or not ok:
            print(("ok  " if ok else "MISS") + f" {it['text'][:60]:60} -> {sorted(got)} other={r['other']} feel={r['feeling']}"
                  + ("" if ok else f"   want {[sorted(g) for g in need]}"))
    n = len(items)
    print(f"\n{'Small AI' if llm else 'rules'}: clean {clean}/{n}, covered {covered}/{n}, feeling {feel}/{feel_n}, "
          f"nothing-to-pick {other_ok}/{other_n}, {(time.time() - t0) / n * 1000:.0f} ms per message")


if __name__ == "__main__":
    main()
