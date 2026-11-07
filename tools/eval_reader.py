"""Compare the SMS reader with rules only against rules + local model on a labelled set.

Reports, per setup: intent accuracy, field accuracy, and invented fields (a field the
reader returned that the message does not state). Invented fields are the number that
matters most for safety; it should be zero.

  python tools/eval_reader.py data/reader_eval.jsonl --model path/to/model.gguf --sha256 <hash>
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dure.ai.llm import LocalLLM            # noqa: E402
from dure.ai.reader import Reader           # noqa: E402

FIELDS = ("kg", "bags", "price", "dryness", "pickup", "lot")


def score(reader: Reader, rows: list[dict]) -> dict:
    n = len(rows)
    intent_ok = field_ok = field_total = invented = 0
    used_model, secs, misses = 0, 0.0, []
    for r in rows:
        t0 = time.time()
        it = reader.read(r["text"], "farmer")
        secs += time.time() - t0
        used_model += it.parser == "model"
        intent_ok += it.intent == r["intent"] or (r["intent"] == "unknown" and not it.fields and it.intent != "sell")
        for k in FIELDS:
            gold, got = r.get(k), it.fields.get(k)
            if gold is not None:
                field_total += 1
                ok = got is not None and (str(got).lower() == str(gold).lower() or
                                          (isinstance(gold, (int, float)) and got == gold))
                field_ok += ok
                if not ok:
                    misses.append((r["text"], k, gold, got))
            elif got is not None:
                invented += 1
                misses.append((r["text"], k, None, got))
    return {"messages": n, "intent_accuracy": round(intent_ok / n, 3),
            "field_accuracy": round(field_ok / max(1, field_total), 3), "fields": field_total,
            "invented_fields": invented, "model_answers": used_model,
            "avg_seconds": round(secs / n, 2), "misses": misses}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("data")
    ap.add_argument("--model", default="")
    ap.add_argument("--sha256", default="")
    ap.add_argument("--show-misses", action="store_true")
    a = ap.parse_args()
    rows = [json.loads(l) for l in Path(a.data).read_text().splitlines() if l.strip()]
    results = {"rules only": score(Reader(None), rows)}
    if a.model:
        llm = LocalLLM(a.model, n_ctx=1024, max_tokens=160, expected_sha256=a.sha256)
        if not llm.available:
            sys.exit(f"model not loaded: {llm.error}")
        results["rules + model"] = score(Reader(llm), rows)
    for name, r in results.items():
        print(f"\n== {name} ==")
        for k, v in r.items():
            if k != "misses":
                print(f"  {k:16} {v}")
        if a.show_misses:
            for m in r["misses"]:
                print("   miss:", m)


if __name__ == "__main__":
    main()
