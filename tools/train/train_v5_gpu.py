"""Dure Small AI v5 on one GPU (Kaggle or Colab T4, about 1-2 hours): read + phrase in one LoRA on Llama 3.2 3B.

In a Kaggle/Colab notebook with a T4, from the repository folder:

  (or one cell: !git clone -q --depth 1 -b fix-small-ai-both-markets https://github.com/Qamar-econ/Dure-operator && bash Dure-operator/tools/train/kaggle_v5.sh)
  !pip -q install transformers peft accelerate bitsandbytes
  %cd tools/train
  !python gen_phrase_v5.py prompts 1500                  # Dure's facts from the simulation (CPU, a few minutes)
  !python gen_phrase_v5.py teach phrase_prompts.jsonl    # teacher writes the SMS, Dure's check filters them
  !python gen_reader_v5.py 6000 phrase_v5.jsonl          # -> reader_v5.jsonl (reading + phrasing rows)
  !python train_v5_gpu.py reader_v5.jsonl out_v5         # QLoRA, then a merged fp16 model in out_v5/merged

Then GGUF (same llama.cpp commit as .github/workflows/train-reader.yml), and score it before it replaces v4:
  python llama.cpp/convert_hf_to_gguf.py out_v5/merged --outtype f16 --outfile v5-f16.gguf
  llama-quantize v5-f16.gguf dure-reader-v5-3b-q4_k_m.gguf Q4_K_M
  DURE_TEST=test_reader_v5.json python eval_reader_v4.py dure-reader-v5-3b-q4_k_m.gguf   # and the v4 test sets
Ship it (python tools/make_pack.py) only if it beats v4 on every test set and the 'confidently wrong' count falls.
"""
from __future__ import annotations

import json
import os
import random
import sys

import torch
from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig

BASE = os.environ.get("DURE_BASE", "unsloth/Llama-3.2-3B-Instruct")      # ungated copy of meta-llama/Llama-3.2-3B-Instruct
# v6 rows with facts are about 1,200 tokens: DURE_ACC=4 keeps two sequences per step on a T4
EPOCHS = float(os.environ.get("DURE_EPOCHS", "1.0"))
LR, BS, ACC = float(os.environ.get("DURE_LR", "2e-4")), 8, int(os.environ.get("DURE_ACC", "2"))
INIT = os.environ.get("DURE_INIT_ADAPTER", "")      # v7: continue from v6's adapter instead of a fresh LoRA
NO_MERGE = os.environ.get("DURE_NO_MERGE") == "1"    # v7: DPO comes after, it merges


def llama_prompt(system: str, user: str) -> str:
    """The exact layout Dure uses at run time (dure/ai/understand.py)."""
    return ("<|begin_of_text|><|start_header_id|>system<|end_header_id|>\n\n" + system + "<|eot_id|>"
            "<|start_header_id|>user<|end_header_id|>\n\n" + user + "<|eot_id|>"
            "<|start_header_id|>assistant<|end_header_id|>\n\n")


def encode(tok, row):
    m = row["messages"]
    p = tok(llama_prompt(m[0]["content"], m[1]["content"]), add_special_tokens=False)["input_ids"]
    a = tok(m[2]["content"] + "<|eot_id|>", add_special_tokens=False)["input_ids"]
    return p + a, [-100] * len(p) + a                      # learn the answer only


def main(data: str, out: str) -> None:
    tok = AutoTokenizer.from_pretrained(BASE)
    model = AutoModelForCausalLM.from_pretrained(BASE, device_map={"": 0} if torch.cuda.is_available() else "cpu", quantization_config=BitsAndBytesConfig(
        load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_compute_dtype=torch.float16))
    model = prepare_model_for_kbit_training(model)
    if INIT:
        from peft import PeftModel
        model = PeftModel.from_pretrained(model, INIT, is_trainable=True)
    else:
        model = get_peft_model(model, LoraConfig(r=16, lora_alpha=32, lora_dropout=0.05, task_type="CAUSAL_LM",
                                                 target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"]))
    rows = [json.loads(x) for x in open(data, encoding="utf-8") if x.strip()]
    ex = [encode(tok, r) for r in rows]
    opt = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=LR)
    steps = int(len(ex) * EPOCHS / BS)
    sched = torch.optim.lr_scheduler.LambdaLR(opt, lambda s: min(1.0, (s + 1) / 20) * max(0.0, 1 - s / max(1, steps)))
    model.train()
    rnd = random.Random(7)
    for step in range(steps):
        batch = rnd.sample(ex, BS)
        for i in range(0, BS, BS // ACC):
            part = batch[i:i + BS // ACC]
            n = max(len(x) for x, _ in part)
            ids = torch.tensor([x + [tok.eos_token_id] * (n - len(x)) for x, _ in part]).to(model.device)
            lab = torch.tensor([y + [-100] * (n - len(y)) for _, y in part]).to(model.device)
            att = torch.tensor([[1] * len(x) + [0] * (n - len(x)) for x, _ in part]).to(model.device)
            loss = model(input_ids=ids, attention_mask=att, labels=lab).loss / ACC
            loss.backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
        opt.step(); sched.step(); opt.zero_grad()
        if step % 20 == 0:
            print(f"step {step}/{steps} loss {loss.item() * ACC:.3f}", flush=True)
    os.makedirs(out, exist_ok=True)
    model.save_pretrained(os.path.join(out, "adapter"))
    if NO_MERGE:
        print("done:", out)
        return
    # merge into a full fp16 model for GGUF conversion
    del model; torch.cuda.empty_cache()
    from peft import PeftModel
    base = AutoModelForCausalLM.from_pretrained(BASE, torch_dtype=torch.float16)
    merged = PeftModel.from_pretrained(base, os.path.join(out, "adapter")).merge_and_unload()
    merged.save_pretrained(os.path.join(out, "merged")); tok.save_pretrained(os.path.join(out, "merged"))
    print("done:", out)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
