"""Fine-tune the tier-1 reader with LoRA, then export a quantised GGUF for the laptop.

Run on a free GPU (Google Colab T4 or Kaggle). It does not run on the field laptop.

  pip install "transformers==4.57.*" "peft==0.17.*" "datasets==4.*" accelerate
  git clone --depth 1 https://github.com/ggml-org/llama.cpp && pip install -r llama.cpp/requirements.txt
  python tools/make_reader_data.py --n 4000
  python tools/finetune_reader.py --data data/reader_train.jsonl --out out/

Then copy out/dure-reader-q4_k_m.gguf to the laptop's models folder, and register the printed
SHA-256 in dure/ai/known_models.json (or paste it in the dashboard). Before switching, run
tools/eval_reader.py on data/reader_holdout.jsonl and keep the model only if it beats the
current one with zero invented fields.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

BASE = "Qwen/Qwen2.5-0.5B-Instruct"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", default="out")
    ap.add_argument("--epochs", type=float, default=2.0)
    ap.add_argument("--llama-cpp", default="llama.cpp")
    a = ap.parse_args()
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)

    import torch
    from datasets import load_dataset
    from peft import LoraConfig, get_peft_model
    from transformers import AutoModelForCausalLM, AutoTokenizer, DataCollatorForLanguageModeling, Trainer, TrainingArguments

    tok = AutoTokenizer.from_pretrained(BASE)
    model = AutoModelForCausalLM.from_pretrained(BASE, torch_dtype=torch.float16 if torch.cuda.is_available() else torch.float32)
    model = get_peft_model(model, LoraConfig(r=16, lora_alpha=32, lora_dropout=0.05, task_type="CAUSAL_LM",
                                             target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"]))

    def encode(ex):
        text = tok.apply_chat_template(ex["messages"], tokenize=False)
        prompt = tok.apply_chat_template(ex["messages"][:-1], tokenize=False, add_generation_prompt=True)
        ids = tok(text, truncation=True, max_length=512)["input_ids"]
        n_prompt = len(tok(prompt)["input_ids"])
        labels = [-100] * n_prompt + ids[n_prompt:]          # learn only the JSON answer
        return {"input_ids": ids, "labels": labels[:len(ids)], "attention_mask": [1] * len(ids)}

    ds = load_dataset("json", data_files=a.data)["train"].map(encode, remove_columns=["messages"]).train_test_split(0.05, seed=1)
    args = TrainingArguments(output_dir=str(out / "ckpt"), num_train_epochs=a.epochs, per_device_train_batch_size=16,
                             gradient_accumulation_steps=2, learning_rate=2e-4, lr_scheduler_type="cosine", warmup_ratio=0.05,
                             logging_steps=20, eval_strategy="epoch", save_strategy="no", fp16=torch.cuda.is_available(),
                             report_to=[])
    collator = DataCollatorForLanguageModeling(tok, mlm=False)

    def pad(batch):
        m = max(len(b["input_ids"]) for b in batch)
        return {k: torch.tensor([b[k] + [(-100 if k == "labels" else (tok.pad_token_id if k == "input_ids" else 0))] * (m - len(b[k]))
                                 for b in batch]) for k in ("input_ids", "labels", "attention_mask")}

    Trainer(model=model, args=args, train_dataset=ds["train"], eval_dataset=ds["test"], data_collator=pad).train()
    merged = out / "merged"
    model.merge_and_unload().save_pretrained(merged)
    tok.save_pretrained(merged)

    f16 = out / "dure-reader-f16.gguf"
    q4 = out / "dure-reader-q4_k_m.gguf"
    subprocess.run([sys.executable, f"{a.llama_cpp}/convert_hf_to_gguf.py", str(merged), "--outfile", str(f16), "--outtype", "f16"], check=True)
    quant = next(Path(a.llama_cpp).rglob("llama-quantize*"), None)
    if quant is None:
        sys.exit("build llama.cpp first (cmake -B build && cmake --build build --target llama-quantize)")
    subprocess.run([str(quant), str(f16), str(q4), "Q4_K_M"], check=True)
    h = hashlib.sha256(q4.read_bytes()).hexdigest()
    print(json.dumps({q4.name: {"tier": "reader", "sha256": h, "source": f"fine-tuned from {BASE}", "license": "Apache-2.0"}}, indent=2))


if __name__ == "__main__":
    main()
