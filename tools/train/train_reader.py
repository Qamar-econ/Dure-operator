"""LoRA fine-tune of the Dure reader v4 (Llama 3.2 3B Instruct) on CPU, in time-boxed parts that resume (GitHub Actions jobs last at most 6 h).

  python train_reader.py BASE_DIR DATA.jsonl STATE_DIR --minutes 320
Saves the adapter, optimizer and the position in STATE_DIR every 10 steps and when the time box ends.
Writes STATE_DIR/done when the last step is finished.
  python train_reader.py --merge BASE_DIR STATE_DIR OUT_DIR    merges the adapter into the base model (bf16)."""
from __future__ import annotations

import argparse
import json
import math
import os
import random
import time

import torch
from peft import LoraConfig, PeftModel, get_peft_model
from transformers import AutoModelForCausalLM, AutoTokenizer

BS, MB, LR, EPOCHS = 8, 2, 2e-4, 1.0
N = int(os.environ.get("DURE_TRAIN_N", "3600"))
# fp32 on CPU: bf16 has no native support on the runners' CPUs and was ~50x slower (one step took 2.4 h)
DTYPE = {"float32": torch.float32, "bfloat16": torch.bfloat16}[os.environ.get("DURE_DTYPE", "float32")]
# shard "i/k": this runner trains on every k-th example from i; the k adapters are averaged at the end
SHARD = tuple(int(x) for x in os.environ.get("DURE_SHARD", "0/1").split("/"))


def llama_prompt(system: str, user: str) -> str:
    """The exact Llama 3 chat layout, written by hand so training and the app use the same tokens (the library's
    template would add today's date to the system turn)."""
    return ("<|begin_of_text|><|start_header_id|>system<|end_header_id|>\n\n" + system + "<|eot_id|>"
            "<|start_header_id|>user<|end_header_id|>\n\n" + user + "<|eot_id|>"
            "<|start_header_id|>assistant<|end_header_id|>\n\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("base"); ap.add_argument("data"); ap.add_argument("state"); ap.add_argument("more", nargs="*")
    ap.add_argument("--minutes", type=float, default=320)
    ap.add_argument("--merge", action="store_true")
    a = ap.parse_args()
    torch.set_num_threads(os.cpu_count() or 4)
    if a.merge:
        return merge(a.base, a.data, [a.state] + a.more)      # --merge BASE OUT STATE [STATE ...]
    t_end = time.time() + a.minutes * 60
    os.makedirs(a.state, exist_ok=True)
    if os.path.exists(os.path.join(a.state, "done")):
        print("already done"); return
    tok = AutoTokenizer.from_pretrained(a.base)
    model = AutoModelForCausalLM.from_pretrained(a.base, dtype=DTYPE, low_cpu_mem_usage=True)
    model.config.use_cache = False          # SMS are short (under 100 tokens): no gradient checkpointing needed
    ad = os.path.join(a.state, "adapter")
    if os.path.exists(os.path.join(ad, "adapter_config.json")):
        model = PeftModel.from_pretrained(model, ad, is_trainable=True)
    else:
        model = get_peft_model(model, LoraConfig(r=16, lora_alpha=32, lora_dropout=0.05, task_type="CAUSAL_LM",
                                                 target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"]))
    for p in model.parameters():
        if p.requires_grad:
            p.data = p.data.float()           # LoRA weights train in fp32; the frozen base stays bf16
    model.print_trainable_parameters()

    rows = [json.loads(l) for l in open(a.data, encoding="utf-8")][:N]
    rows = rows[SHARD[0]::SHARD[1]]

    def enc(ex):
        m = ex["messages"]
        prompt = llama_prompt(m[0]["content"], m[1]["content"])
        full = prompt + m[2]["content"] + "<|eot_id|>"
        p_ids = tok(prompt, add_special_tokens=False)["input_ids"]; f_ids = tok(full, add_special_tokens=False)["input_ids"]
        assert f_ids[:len(p_ids)] == p_ids
        return f_ids, [-100] * len(p_ids) + f_ids[len(p_ids):]
    pad = tok.pad_token_id if tok.pad_token_id is not None else tok.eos_token_id
    data = [enc(r) for r in rows]
    steps = math.ceil(len(data) * EPOCHS / BS)
    rng = random.Random(0)
    order = []
    for _ in range(math.ceil(EPOCHS) + 1):
        order += rng.sample(range(len(data)), len(data))
    st_path = os.path.join(a.state, "state.json")
    start = json.load(open(st_path))["step"] if os.path.exists(st_path) else 0
    opt = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=LR, weight_decay=0.0)
    op = os.path.join(a.state, "opt.pt")
    if start and os.path.exists(op):
        opt.load_state_dict(torch.load(op))
    lr_at = lambda s: LR * min(1, (s + 1) / 20) * max(0.05, 1 - s / steps)
    print(f"{len(data)} examples, {steps} steps, resuming at {start}", flush=True)
    model.train(); t0 = time.time(); done_here = 0

    def save(step):
        model.save_pretrained(ad); torch.save(opt.state_dict(), op)
        json.dump({"step": step, "steps": steps}, open(st_path, "w"))

    for step in range(start, steps):
        for g in opt.param_groups:
            g["lr"] = lr_at(step)
        batch = [data[i] for i in order[step * BS:(step + 1) * BS]]
        tot = 0.0
        for k in range(0, len(batch), MB):
            mb = batch[k:k + MB]; L = max(len(b[0]) for b in mb)
            ids = torch.tensor([b[0] + [pad] * (L - len(b[0])) for b in mb])
            lab = torch.tensor([b[1] + [-100] * (L - len(b[1])) for b in mb])
            att = torch.tensor([[1] * len(b[0]) + [0] * (L - len(b[0])) for b in mb])
            loss = model(input_ids=ids, attention_mask=att, labels=lab).loss / math.ceil(len(batch) / MB)
            loss.backward(); tot += loss.item()
        torch.nn.utils.clip_grad_norm_([p for p in model.parameters() if p.requires_grad], 1.0)
        opt.step(); opt.zero_grad(); done_here += 1
        el = time.time() - t0
        if step % 5 == 0 or step == steps - 1 or done_here <= 3:
            print(f"step {step + 1}/{steps} loss {tot:.4f} {el / done_here:.1f}s/step eta {el / done_here * (steps - step - 1) / 60:.0f} min", flush=True)
        if (step + 1) % 10 == 0:
            save(step + 1)
        if time.time() + 2 * el / done_here > t_end and step + 1 < steps:
            save(step + 1); print("time box ended, saved at", step + 1)
            open(os.path.join(a.state, "partial"), "w").write(f"{step + 1}/{steps}")
            return
    save(steps)
    open(os.path.join(a.state, "done"), "w").write("ok")
    print("training finished")


def merge(base, out, states):
    """Merge one adapter, or average several trained on different shards (their weight changes are added with
    equal weights, so the result is the mean of the shards' updates)."""
    tok = AutoTokenizer.from_pretrained(base)
    model = AutoModelForCausalLM.from_pretrained(base, dtype=torch.float32, low_cpu_mem_usage=True)
    states = [s for s in states if os.path.exists(os.path.join(s, "adapter", "adapter_config.json"))]
    if not states:
        raise SystemExit("no adapter found")
    model = PeftModel.from_pretrained(model, os.path.join(states[0], "adapter"), adapter_name="s0")
    for i, st in enumerate(states[1:], 1):
        model.load_adapter(os.path.join(st, "adapter"), adapter_name=f"s{i}")
    if len(states) > 1:
        names = [f"s{i}" for i in range(len(states))]
        model.add_weighted_adapter(names, [1.0 / len(names)] * len(names), "avg", combination_type="cat")
        model.set_adapter("avg")
        for n in names:
            model.delete_adapter(n)
    model = model.merge_and_unload().to(torch.bfloat16)
    model.save_pretrained(out, safe_serialization=True); tok.save_pretrained(out)
    print("merged", len(states), "adapter(s) into", out)


if __name__ == "__main__":
    main()
