"""Score a LoRA adapter on Dure's test sets on a GPU (transformers, fp16), the same rules and prompt as the app.

  python eval_hf.py ADAPTER_DIR NAME     -> one line per test set, and eval_NAME.json with the misses
Faster than the GGUF on a CPU; the 4-bit GGUF can differ by a message or two, so the final check stays eval_reader_v4.py."""
from __future__ import annotations

import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)

import torch  # noqa: E402
from peft import PeftModel  # noqa: E402
from transformers import AutoModelForCausalLM, AutoTokenizer  # noqa: E402

from dure.ai.understand import Understander  # noqa: E402

BASE = os.environ.get("DURE_BASE", "unsloth/Llama-3.2-3B-Instruct")
SETS = ["test_reader_v4.json", "test_reader_v4b.json", "test_reader_v4c.json", "test_reader_v5.json", "test_reader_cov.json", "test_reader_v7.json"]
if os.environ.get("DURE_SETS"):
    SETS = os.environ["DURE_SETS"].split(",")


class HF:
    available = True

    def __init__(self, adapter: str, name: str):
        self.model_path = f"dure-reader-{name}"
        self.tok = AutoTokenizer.from_pretrained(BASE)
        base = AutoModelForCausalLM.from_pretrained(BASE, torch_dtype=torch.float16, device_map="cuda")
        self.m = PeftModel.from_pretrained(base, adapter).eval()
        self.stop = self.tok.convert_tokens_to_ids("<|eot_id|>")

    def complete(self, prompt: str, max_tokens: int = 48, stop=None) -> str:
        ids = self.tok(prompt, add_special_tokens=False, return_tensors="pt").input_ids.to("cuda")
        with torch.no_grad():
            g = self.m.generate(ids, max_new_tokens=max_tokens, do_sample=False, eos_token_id=self.stop, pad_token_id=self.stop)
        return self.tok.decode(g[0][ids.shape[1]:], skip_special_tokens=True).split("\n")[0]


def same(a, b):
    try:
        return abs(float(a) - float(b)) < 1e-6
    except (TypeError, ValueError):
        return str(a) == str(b)


def main(adapter: str, name: str) -> None:
    u = Understander(HF(adapter, name))
    res = {}
    for s in SETS:
        cases = json.load(open(os.path.join(HERE, s), encoding="utf-8"))
        ok = 0; miss = []; t0 = time.time()
        for ctx, text, exp in cases:
            got = u.read(text, ctx)
            if got.pop("handoff", None):
                got["topic"] = "other"
            good = all(same(got.get(k), v) for k, v in exp.items() if k != "lang")
            ok += good
            if not good:
                miss.append([ctx, text, exp, {k: v for k, v in got.items() if k not in ("by", "second")}])
        res[s] = {"ok": ok, "n": len(cases), "miss": miss}
        print(f"{name} {s}: all fields {ok}/{len(cases)} ({ok / len(cases):.0%}), {(time.time() - t0) / len(cases) * 1000:.0f} ms each", flush=True)
    json.dump(res, open(f"/kaggle/working/eval_{name}.json" if os.path.isdir("/kaggle/working") else f"eval_{name}.json", "w"), indent=1)
    print(name, "total", sum(r["ok"] for r in res.values()), "/", sum(r["n"] for r in res.values()))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
