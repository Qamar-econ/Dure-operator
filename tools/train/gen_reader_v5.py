"""Training data for the Dure Small AI v5: one model, two tasks.

  read    one farmer SMS -> one line of JSON (as v4), with what the turns market added:
            - topic "other": a question about coffee or Dure that none of Dure's topics answers. Dure does not guess
              an answer to it; the message goes to the Dure officer word for word (dure/market.py _handoff).
            - minimum changes in the words farmers use after the day-before reminder ("minimum 2.60",
              "ok lower my minimum to 2.55", "keep my minimum")
            - (rare) answers that name an internal lot code ("YES S-0012"): farmers are never shown these codes, but
              one relayed by the officer is still understood
            - questions after a partly sold lot or a second chance ("why only 50 kg sold?")
            - more open questions that are not about Dure at all (off_topic) and more noise (unclear)
  phrase  QUESTION + Dure's FACTS -> one short SMS in the model's own words (gen_phrase_v5.py makes these rows)

The v4 builders are reused unchanged; v5 adds its own and mixes them in. The hand-written test sets
(test_reader_v4*.json, test_reader_v5.json) never appear in training.
Usage: python gen_reader_v5.py [n] [phrase_v5.jsonl] [field_v5.jsonl] -> reader_v5.jsonl"""
from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gen_reader_v4 as v4  # noqa: E402
from gen_reader_v4 import R, fill, noise, out, price_val, say_kg, say_price, kg_val  # noqa: E402

SYSTEM = v4.SYSTEM

# questions about coffee or Dure that Dure has no answer for in its own records: a person answers these
OTHER_Q = [
    "can my cousin in same district also sell through dure", "do you give loans for fertiliser", "can dure buy my coffee trees seedlings",
    "is there training on pruning this month", "can i bring my coffee to dili myself", "do buyers want organic coffee, how do i get certified",
    "can women groups sell together as one", "my husband is sick, can my son sell for him", "can you help me fix the road to my farm",
    "where can i buy new coffee seedlings", "how do i become a dure officer", "can i sell cherry instead of parchment next year",
    "is there a dure office in gleno", "do you have tarps to borrow for drying", "can i get paid in rice instead of money",
    "my neighbour stole my sacks, what do i do", "can dure write a letter for my bank", "can the truck also bring fertiliser up",
    "will dure buy coffee from atsabe too", "is my coffee good enough for export to japan",
    "can i sell to dure and to the trader the same week", "how do i change my phone number", "can i put my wife's name on my account",
    "the extension officer has not come, can you call him", "can you test my soil", "do you buy roasted coffee",
    "can coffee grow under eucalyptus shade", "is it better to plant arabica or robusta here",
]
OFF2 = ["what is the meaning of life", "are you a robot", "do you love me", "who is the best singer", "send me credit",
        "can you find me a job in dili", "what time is it in australia", "help me with my homework", "i am bored",
        "tell me a story", "how do i fix my phone", "what is bitcoin price"]
MIN_KEEP = ["keep my minimum", "i keep my price", "no, my minimum stays", "leave my minimum as it is", "keep it the same",
            "my price stays"]


def other_question():
    s = R.choice(v4.GREET) + R.choice(OTHER_Q) + R.choice(v4.TAIL)
    return "none", s, out("question", "other")


def minimum_reply():
    p = price_val()
    r = R.random()
    if r < 0.7:
        s = R.choice([f"minimum {p:.2f}", f"min {p:.2f}", f"ok lower my minimum to {p:.2f}", f"ok then {say_price(p)}",
                      f"put my minimum at {say_price(p)}", f"ok i take {p:.2f} minimum", f"change to {p:.2f} per kilo",
                      f"lower to ${p:.2f}"])
        return "none", s, out("change", None, None, None, p)
    if r < 0.85:
        return "none", R.choice(MIN_KEEP), out("thanks")
    return "none", R.choice(["what price will sell then?", "what minimum should i put", "which price is safe",
                             "how low should i go"]), out("question", "sell_or_wait")


def coded_answer():
    code = R.choice(["S-0012", "s-14", "S0031", "s-0207", "S-9"])
    if R.random() < 0.55:
        return "vote", R.choice([f"yes {code}", f"YES {code}", f"ok {code}", f"yes for {code}", f"{code} yes"]), out("yes")
    return "vote", R.choice([f"no {code}", f"NO {code}", f"{code} no", f"no for {code} please"]), out("no")


def partly_sold():
    k = R.choice([50, 100, 150])
    return "none", R.choice([f"why only {say_kg(k)} sold?", "why not all my coffee", "what about the rest of my coffee",
                             "the other sacks, what now", "can the rest go next week", "why did my neighbour sell and not me",
                             "when is my turn"]), out("question", "my_offer")


def open_noise():
    if R.random() < 0.6:
        return R.choice(["none", "vote"]), R.choice(v4.GREET) + R.choice(OFF2) + R.choice(v4.TAIL), out("off_topic")
    return R.choice(["none", "kg"]), R.choice(["k", "...", "?!", "hmm ok", "xx", "test", "11", "qwe", "lol", "pls"]), out("unclear")


V5 = [(other_question, 9), (minimum_reply, 6), (coded_answer, 1), (partly_sold, 3), (open_noise, 4)]


def make(n: int) -> list:
    rows = v4.make(int(n * 0.75))
    seen = {(r["messages"][1]["content"]) for r in rows}
    total = sum(w for _, w in V5)
    for fn, w in V5:
        target, got, tries = int(n * 0.25) * w // total, 0, 0
        while got < target and tries < target * 40:
            tries += 1
            ctx, s, y = fn()
            s = noise(" ".join(s.split()))
            key = f"ctx={ctx}\n{s}"
            if not s or key in seen:
                continue
            seen.add(key); got += 1
            rows.append({"messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": key},
                                      {"role": "assistant", "content": json.dumps(y, separators=(",", ":"))}]})
    return rows


if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 6000
    rows = make(n) + v4.make_roles(n // 6, n // 12)
    for extra in sys.argv[2:]:                  # phrase rows (gen_phrase_v5.py teach), field rows (field_labels.py rows)
        rows += [json.loads(x) for x in open(extra, encoding="utf-8") if x.strip()]
    here = os.path.dirname(os.path.abspath(__file__))
    held = set()
    for f in ("test_reader_v4.json", "test_reader_v4b.json", "test_reader_v4c.json", "test_reader_v5.json", "test_field.json"):
        p = os.path.join(here, f)
        if os.path.exists(p):
            held |= {t.lower().strip() for _, t, _ in json.load(open(p, encoding="utf-8"))}
    rows = [r for r in rows if r["messages"][1]["content"].split("\n", 1)[-1].lower().strip() not in held]
    R.shuffle(rows)
    with open("reader_v5.jsonl", "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    from collections import Counter
    print(len(rows), Counter(r["messages"][0]["content"][:20] for r in rows).most_common())
