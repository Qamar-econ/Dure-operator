"""Merge a saved v5 LoRA adapter into the base model (fp16) so it can be converted to GGUF.

  python merge_v5.py <adapter dir> <output dir>

Used when training finished but the merge at the end of train_v5_gpu.py failed (nothing needs retraining)."""
import os
import sys

import torch
from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer

BASE = os.environ.get("DURE_BASE", "unsloth/Llama-3.2-3B-Instruct")

if __name__ == "__main__":
    adapter, out = sys.argv[1], sys.argv[2]
    tok = AutoTokenizer.from_pretrained(BASE)
    base = AutoModelForCausalLM.from_pretrained(BASE, torch_dtype=torch.float16)
    merged = PeftModel.from_pretrained(base, adapter).merge_and_unload()
    os.makedirs(out, exist_ok=True)
    merged.save_pretrained(out); tok.save_pretrained(out)
    print("merged:", out)
