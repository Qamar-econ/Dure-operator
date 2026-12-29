"""DPO on Dure's grounded answers (Small AI v7), on one T4.

  python dpo_v7.py SFT_ADAPTER pairs.jsonl OUT

pairs.jsonl rows: {"user": prompt text, "chosen": answer JSON, "rejected": answer JSON} (gen_v7.py pairs). The
policy starts from the SFT adapter; the reference is the same adapter before training, its log-probabilities
computed once up front (no second model in memory). Loss: DPO (beta 0.1) plus a small NLL term on the chosen
answer, which keeps the JSON format and the facts from drifting. Then a merged fp16 model in OUT/merged for GGUF.
"""
from __future__ import annotations

import json
import os
import random
import sys

import torch
import torch.nn.functional as F

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
from dure.ai import converse  # noqa: E402
from dure.ai.understand import llama_prompt  # noqa: E402

BASE = os.environ.get("DURE_BASE", "unsloth/Llama-3.2-3B-Instruct")
BETA = float(os.environ.get("DURE_BETA", "0.1"))
ALPHA = float(os.environ.get("DURE_NLL", "0.2"))
LR = float(os.environ.get("DURE_DPO_LR", "2e-5"))
ACC = int(os.environ.get("DURE_DPO_ACC", "8"))
EPOCHS = float(os.environ.get("DURE_DPO_EPOCHS", "1"))


def main(sft: str, data: str, out: str) -> None:
    from peft import PeftModel, prepare_model_for_kbit_training
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig
    cuda = torch.cuda.is_available()
    tok = AutoTokenizer.from_pretrained(BASE)
    eot = "<|eot_id|>" if "<|eot_id|>" in tok.get_vocab() else (tok.eos_token or "")
    if cuda:
        model = AutoModelForCausalLM.from_pretrained(BASE, device_map={"": 0}, quantization_config=BitsAndBytesConfig(
            load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_compute_dtype=torch.float16))
        model = prepare_model_for_kbit_training(model)
    else:
        model = AutoModelForCausalLM.from_pretrained(BASE, torch_dtype=torch.float32)
    model = PeftModel.from_pretrained(model, sft, is_trainable=True)
    dev = next(model.parameters()).device

    rows = [json.loads(x) for x in open(data, encoding="utf-8") if x.strip()]
    ex = []
    for r in rows:
        p = tok(llama_prompt(converse.SYSTEM, r["user"]), add_special_tokens=False)["input_ids"]
        c = tok(r["chosen"] + eot, add_special_tokens=False)["input_ids"]
        j = tok(r["rejected"] + eot, add_special_tokens=False)["input_ids"]
        if len(p) + max(len(c), len(j)) <= 2048:
            ex.append((p, c, j))
    print(f"pairs {len(ex)} of {len(rows)}", flush=True)

    def logp(p, a):
        ids = torch.tensor([p + a], device=dev)
        logits = model(input_ids=ids).logits[0, len(p) - 1:-1].float()
        lp = torch.log_softmax(logits, -1).gather(1, torch.tensor(a, device=dev)[:, None])[:, 0]
        return lp.sum(), lp.mean()

    model.eval()
    ref = []
    with torch.no_grad():
        for i, (p, c, j) in enumerate(ex):
            ref.append((logp(p, c)[0].item(), logp(p, j)[0].item()))
            if i % 100 == 0:
                print(f"reference {i}/{len(ex)}", flush=True)
    model.train()
    opt = torch.optim.AdamW([q for q in model.parameters() if q.requires_grad], lr=LR)
    order = list(range(len(ex)))
    rnd = random.Random(7)
    steps = max(1, int(len(ex) * EPOCHS) // ACC)
    sched = torch.optim.lr_scheduler.LambdaLR(opt, lambda s: min(1.0, (s + 1) / 10) * max(0.05, 1 - s / steps))
    k, acc_hits, margins = 0, 0, []
    for step in range(steps):
        if k + ACC > len(order):
            rnd.shuffle(order); k = 0
        for idx in order[k:k + ACC]:
            p, c, j = ex[idx]
            rc, rj = ref[idx]
            pc, pc_mean = logp(p, c)
            pj, _ = logp(p, j)
            margin = BETA * ((pc - rc) - (pj - rj))
            loss = (-F.logsigmoid(margin) - ALPHA * pc_mean) / ACC
            loss.backward()
            acc_hits += margin.item() > 0
            margins.append(margin.item())
        k += ACC
        torch.nn.utils.clip_grad_norm_([q for q in model.parameters() if q.requires_grad], 1.0)
        opt.step(); sched.step(); opt.zero_grad()
        if step % 10 == 0 or step == steps - 1:
            last = margins[-ACC * 10:]
            print(f"dpo step {step}/{steps} margin {sum(last) / len(last):.3f} "
                  f"chosen>rejected {sum(m > 0 for m in last)}/{len(last)}", flush=True)
    os.makedirs(out, exist_ok=True)
    model.save_pretrained(os.path.join(out, "adapter"))
    if os.environ.get("DURE_NO_MERGE") == "1":
        print("done:", out); return
    del model, opt
    if cuda:
        torch.cuda.empty_cache()
    base = AutoModelForCausalLM.from_pretrained(BASE, torch_dtype=torch.float16)
    merged = PeftModel.from_pretrained(base, os.path.join(out, "adapter")).merge_and_unload()
    merged.save_pretrained(os.path.join(out, "merged")); tok.save_pretrained(os.path.join(out, "merged"))
    print("done:", out, flush=True)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3])
