"""Training rows for the Small AI's second task, "phrase": QUESTION + Dure's FACTS -> one short SMS.

Two steps, because good target answers need a bigger model than the one being trained:

  python gen_phrase_v5.py prompts 1500             -> phrase_prompts.jsonl
      Runs the market simulation and, for real situations (prices, lots, pickups, payments, weather), asks Dure's
      own answer code (dure/talk.py) the farmer questions from the reader templates. Each row: question + facts.

  python gen_phrase_v5.py teach TEACHER phrase_prompts.jsonl   (on a GPU, e.g. Kaggle T4)
      A larger instruct model (default Qwen/Qwen2.5-7B-Instruct in 4-bit) writes the SMS. Every answer goes through
      the same check Dure uses at run time (dure/ai/phrase.py: no number that is not in the facts, plain SMS
      alphabet, length); answers that fail are dropped. -> phrase_v5.jsonl (chat rows, added to reader_v5.jsonl)
"""
from __future__ import annotations

import json
import os
import random
import sys
from datetime import timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

from dure.ai.phrase import SYSTEM, check  # noqa: E402

TOPICS = ["price_now", "sell_or_wait", "price_why", "forecast", "my_offer", "pickup", "payment", "weather", "care", "pool",
          "fees", "how_it_works", "my_record", "buyers", "quality"]


def prompts(n: int) -> None:
    import gen_reader_v4 as v4
    from dure.sim import Simulator
    r = random.Random(5)
    rows, seen = [], set()
    for seed in (3, 7, 11, 23):
        s = Simulator(seed=seed)
        m = s.m
        farmers = [p for p in m.db.q("SELECT * FROM participants WHERE role='farmer'")]
        t = s.clock.now()
        for step in range(14):                    # the week at different moments: intake, auction, pickup, paid
            s.run_until(t + timedelta(hours=12 * (step + 1)))
            for _ in range(n // 56 + 1):
                p = dict(r.choice(farmers))
                topic = r.choice(TOPICS)
                q = v4.fill(r.choice(v4.Q[topic])) if topic in v4.Q else "how does dure work"
                try:
                    facts = m.talk.answer(p, topic, q, f"{p['id']}:{q}")
                except Exception:
                    continue
                if not facts or (q, facts) in seen:
                    continue
                seen.add((q, facts))
                rows.append({"question": q, "facts": facts, "topic": topic})
    r.shuffle(rows)
    with open("phrase_prompts.jsonl", "w", encoding="utf-8") as f:
        for x in rows[:n]:
            f.write(json.dumps(x, ensure_ascii=False) + "\n")
    print(len(rows[:n]), "prompts")


FEW = [("will my coffee sell this week?",
        "This week grade B looks like about $2.57-$3.05/kg. Your minimum $2.90 is inside that, so it will likely sell.",
        "Likely yes: grade B should fetch about $2.57-$3.05/kg this week, and your minimum of $2.90 is inside that range."),
       ("when do i get my money",
        "Your 100 kg of grade A coffee was checked on Thu. The payment of $312.00 is on its way; I'll text you when it is sent.",
        "Your 100 kg of grade A was checked on Thu. Your $312.00 is on its way - I'll text you as soon as it's sent.")]


def teach(teacher: str, path: str) -> None:
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig
    tok = AutoTokenizer.from_pretrained(teacher)
    model = AutoModelForCausalLM.from_pretrained(teacher, device_map="auto", quantization_config=BitsAndBytesConfig(
        load_in_4bit=True, bnb_4bit_compute_dtype=torch.float16))
    rows = [json.loads(x) for x in open(path, encoding="utf-8") if x.strip()]
    kept = dropped = 0
    with open("phrase_v5.jsonl", "w", encoding="utf-8") as f:
        for x in rows:
            msgs = [{"role": "system", "content": SYSTEM}]
            for q, fa, a in FEW:
                msgs += [{"role": "user", "content": f"QUESTION: {q}\nFACTS: {fa}"}, {"role": "assistant", "content": a}]
            user = f"QUESTION: {x['question']}\nFACTS: {x['facts']}"
            msgs.append({"role": "user", "content": user})
            enc = tok.apply_chat_template(msgs, add_generation_prompt=True, return_tensors="pt", return_dict=True)
            ids = enc["input_ids"].to(model.device)
            outp = model.generate(ids, max_new_tokens=120, do_sample=True, temperature=0.7, top_p=0.9)
            ans = " ".join(tok.decode(outp[0][ids.shape[1]:], skip_special_tokens=True).strip().strip('"').split())
            for a, b in (("’", "'"), ("‘", "'"), ("“", '"'), ("”", '"'), ("–", "-"), ("—", "-")):
                ans = ans.replace(a, b)
            if check(x["facts"], ans):
                dropped += 1
                continue
            kept += 1
            f.write(json.dumps({"messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user},
                                             {"role": "assistant", "content": ans}]}, ensure_ascii=False) + "\n")
    print(f"kept {kept}, dropped {dropped} (failed Dure's check)")


if __name__ == "__main__":
    if sys.argv[1] == "prompts":
        prompts(int(sys.argv[2]) if len(sys.argv) > 2 else 1500)
    else:
        teach(sys.argv[2] if len(sys.argv) > 2 and not sys.argv[2].endswith(".jsonl") else "Qwen/Qwen2.5-7B-Instruct",
              sys.argv[-1])
