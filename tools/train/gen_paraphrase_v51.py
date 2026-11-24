"""Training rows for Small AI v5.1: the reading task in farmers' natural wording, not only Dure's templates.

v5's reading rows come from templates (gen_reader_v4/v5). Here a larger instruct model (the teacher) rewrites a sample
of them the way a farmer would really text: other words and order, a small detail of their life, typos and short forms.
The label stays the template's label, so the teacher is told what the message must still mean, and a rewrite is kept
only if Dure's own rules read exactly the same numbers from it (kg, bags, price) and it carries none of the words that
would change the act. A few hand-made rows cover the mix-ups seen on the B set (fees vs payment, complaint vs question,
joining vs how it works).

  python gen_paraphrase_v51.py TEACHER reader_v5.jsonl N   (GPU)  -> paraphrase_v51.jsonl
"""
from __future__ import annotations

import json
import os
import random
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, HERE)

from dure.ai.reader import english_amounts  # noqa: E402

READ_SYSTEM = "Read this SMS to Dure, a coffee market. Reply with one line of JSON."
NUM = re.compile(r"\d+(?:\.\d+)?")
ACT_WORDS = {
    "offer": "the farmer wants to sell coffee through Dure",
    "change": "the farmer changes an offer already made (amount or minimum price)",
    "withdraw": "the farmer cancels an offer",
    "yes": "the farmer says yes / agrees", "no": "the farmer says no / refuses",
    "question": "the farmer asks a question", "complaint": "the farmer complains",
    "greeting": "the farmer only says hello", "thanks": "the farmer only says thanks",
    "register": "the person wants to join Dure", "off_topic": "a message not about selling coffee through Dure",
    "other_crop": "the farmer wants to sell a crop that is not coffee", "unclear": "a message with no clear meaning",
}
TOPIC_WORDS = {
    "sell_or_wait": "whether to sell now or wait", "price_why": "why the price is what it is", "price_now": "today's price",
    "forecast": "what the price will do", "buyers": "who the buyers are", "weather": "the weather",
    "quality": "what makes a grade", "care": "drying, fermenting or storing coffee", "pool": "how and when the pool works",
    "my_offer": "the state of their own offer", "pickup": "the pickup or the truck", "payment": "getting paid",
    "how_it_works": "how Dure works", "fees": "what Dure charges", "my_record": "their own record",
    "other": "something about coffee or Dure that none of the usual topics covers", "grade": "the grade they got",
    "price": "the price they got", "service": "Dure's service",
}
CTX_WORDS = {"none": "", "kg": "Dure had just asked how much coffee they have. ", "confirm": "Dure had just read their offer back. ",
             "vote": "Dure had just offered a price and waits for YES or NO. ", "pickup": "Dure had just told them the pickup time. "}
TEACH = ("You write SMS the way smallholder coffee farmers in Timor-Leste really text in simple English. Rewrite the SMS "
         "below in other words: change the wording and order, you may add one short natural detail (family, village, "
         "weather, work) that changes nothing, and sometimes use short forms or small typos. Keep every number exactly "
         "as written and add no new number. Keep the same meaning: {what}. Reply with the SMS only.")


def numbers(s: str) -> list[str]:
    return sorted(NUM.findall(english_amounts(s)))


# the mix-ups on the B set, as hand-made rows with their labels
EXTRA = [
    ("none", "do farmers pay any fee to Dure", {"act": "question", "topic": "fees"}),
    ("none", "how much does Dure take from us", {"act": "question", "topic": "fees"}),
    ("none", "is there a cost for selling with you", {"act": "question", "topic": "fees"}),
    ("none", "who pays the dure commission, me or the buyer", {"act": "question", "topic": "fees"}),
    ("none", "do i pay something for the truck", {"act": "question", "topic": "fees"}),
    ("none", "my coffee was grade A, why did the check say B", {"act": "complaint", "topic": "grade"}),
    ("none", "you put my coffee as C but it is clean", {"act": "complaint", "topic": "grade"}),
    ("none", "the inspector gave me B, that is wrong, my beans are A", {"act": "complaint", "topic": "grade"}),
    ("none", "why my grade went down, it was the same coffee as last time", {"act": "complaint", "topic": "grade"}),
    ("none", "how do I join Dure? my neighbour uses it", {"act": "register"}),
    ("none", "i want to sign up too", {"act": "register"}),
    ("none", "can i become a member, i grow coffee in Ermera", {"act": "register"}),
    ("none", "please add me to dure", {"act": "register"}),
    ("none", "when do buyers bid on the pool", {"act": "question", "topic": "pool"}),
    ("none", "how long until the auction for my coffee", {"act": "question", "topic": "pool"}),
    ("none", "when does the pool close", {"act": "question", "topic": "pool"}),
]


def main(teacher: str, path: str, n: int) -> None:
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig
    r = random.Random(51)
    rows = [json.loads(x) for x in open(path, encoding="utf-8") if x.strip()]
    rows = [x for x in rows if x["messages"][0]["content"] == READ_SYSTEM]
    pick = []
    for x in rows:
        y = json.loads(x["messages"][2]["content"])
        if "grade" in y or "any" in y or y.get("lang") or y["act"] in ("unclear",):
            continue                                    # quality words and "any price" must stay exact: not rewritten
        ctx, sms = x["messages"][1]["content"].split("\n", 1)
        pick.append((ctx.replace("ctx=", ""), sms, y))
    r.shuffle(pick)
    pick = pick[:n]
    tok = AutoTokenizer.from_pretrained(teacher)
    tok.padding_side = "left"
    model = AutoModelForCausalLM.from_pretrained(teacher, device_map="auto", quantization_config=BitsAndBytesConfig(
        load_in_4bit=True, bnb_4bit_compute_dtype=torch.float16))
    kept = dropped = 0
    out = open("paraphrase_v51.jsonl", "w", encoding="utf-8")
    B = 24
    for i in range(0, len(pick), B):
        part = pick[i:i + B]
        prompts = []
        for ctx, sms, y in part:
            what = ACT_WORDS[y["act"]] + (f", about {TOPIC_WORDS.get(y['topic'], y['topic'])}" if y.get("topic") else "")
            msgs = [{"role": "system", "content": TEACH.format(what=what)},
                    {"role": "user", "content": CTX_WORDS.get(ctx, "") + "SMS: " + sms}]
            prompts.append(tok.apply_chat_template(msgs, add_generation_prompt=True, tokenize=False))
        enc = tok(prompts, return_tensors="pt", padding=True).to(model.device)
        with torch.no_grad():
            gen = model.generate(**enc, max_new_tokens=70, do_sample=True, temperature=0.8, top_p=0.9, pad_token_id=tok.eos_token_id)
        for (ctx, sms, y), g in zip(part, gen):
            new = " ".join(tok.decode(g[enc["input_ids"].shape[1]:], skip_special_tokens=True).strip().strip('"').split())
            for a, b in (("’", "'"), ("‘", "'"), ("“", '"'), ("”", '"'), ("–", "-"), ("—", "-")):
                new = new.replace(a, b)
            new = re.sub(r"^(sms|rewritten sms|rewrite)\s*:\s*", "", new, flags=re.I)
            ok = (5 <= len(new) <= 220 and new.lower() != sms.lower() and numbers(new) == numbers(sms)
                  and not re.search(r"[^\x20-\x7e]", new))
            if not ok:
                dropped += 1
                continue
            kept += 1
            out.write(json.dumps({"messages": [{"role": "system", "content": READ_SYSTEM}, {"role": "user", "content": f"ctx={ctx}\n{new}"},
                                               {"role": "assistant", "content": json.dumps(y, separators=(",", ":"))}]}, ensure_ascii=False) + "\n")
        print(f"{i + len(part)}/{len(pick)} kept {kept} dropped {dropped}", flush=True)
    for ctx, sms, y in EXTRA:
        for _ in range(3):
            out.write(json.dumps({"messages": [{"role": "system", "content": READ_SYSTEM}, {"role": "user", "content": f"ctx={ctx}\n{sms}"},
                                               {"role": "assistant", "content": json.dumps(y, separators=(",", ":"))}]}, ensure_ascii=False) + "\n")
    out.close()
    print(f"kept {kept}, dropped {dropped}, plus {len(EXTRA)} hand-made rows x3")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 2000)
