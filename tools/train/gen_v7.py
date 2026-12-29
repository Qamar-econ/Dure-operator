"""Dure Small AI v7: continue from v6 with a judge, targeted data and preference pairs from v6's own answers.

v6 passed Dure's check on 177 of 200 held-out answers, but read by hand about a third of the passing answers were
still wrong: it accepted false premises ("the price was lowered because..."), reassured without a fact ("the coffee
will be kept safe"), made up rules ("your neighbour can sell through your number") and spoke of "the farmer" in the
third person. The check only sees numbers, days and names, so v7 adds a judge (the teacher model reading the facts,
the SMS and the answer) and learns from v6's own good and bad answers.

  python gen_v7.py judge TEACHER in.jsonl keep.jsonl
      Judges training rows (converse format). Keeps rows the judge accepts.
  python gen_v7.py hard N out.jsonl [SEED]
      Prompts weighted to what v6 got wrong: false premises, rules the facts do not cover, worry, several questions.
  python gen_v7.py teach TEACHER prompts.jsonl out.jsonl
      Teacher answers with the v7 rules, Dure's check, then the judge.
  python gen_v7.py reading N out.jsonl
      Reading rows for the patterns v6 misread (an offer for later is not an offer now, forecast vs sell-or-wait...).
      Written fresh: none of the test-set messages is used.
  python gen_v7.py sample ADAPTER prompts.jsonl cand.jsonl [K]
      K sampled answers and the greedy one per prompt from the student, each with Dure's check result.
  python gen_v7.py pairs TEACHER cand.jsonl pairs.jsonl
      Judge the candidates: chosen = passes check and judge, rejected = fails either. With no good candidate the
      teacher writes one (it must pass both).
  python gen_v7.py jscore TEACHER ADAPTER held.jsonl NAME
      Held-out score that reads the answers: check pass, judge pass, both.
"""
from __future__ import annotations

import json
import os
import random
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import gen_converse as gc  # noqa: E402
from gen_converse import converse, parse  # noqa: E402

BASE = os.environ.get("DURE_BASE", "unsloth/Llama-3.2-3B-Instruct")
LANG = os.environ.get("DURE_LANG", "en")          # the reply language (dure/ai/lang/<code>.py); facts stay English

# --------------------------------------------------------------------------------------------- judge
JUDGE = (
    "You check SMS answers written by Dure, a coffee market's assistant, before they reach a smallholder farmer. You "
    "get the FACTS Dure knows, the farmer's message and the answer. Answer each question about the ANSWER with yes or no.\n"
    "answers: Does it answer what the farmer asked? (\"na\" if no fact could answer it and the answer says it will "
    "go to the officer or that Dure's records do not show it)\n"
    "invented: Does it say anything the FACTS do not say: a rule, a permission, a reason, what will happen, where "
    "someone is from, or a reassurance such as \"your coffee will be safe\"?\n"
    "premise: Does it go along with something the farmer assumed that the FACTS do not show (that Dure lowered a "
    "price, made a promise, cancelled or sold something)?\n"
    "third_person: Does it speak about the farmer as \"the farmer\" or by name in the third person instead of \"you\"?\n"
    "kind: Is it clear, polite and, for a worried farmer, warm?\n"
    'Reply with JSON only: {"answers": "yes|no|na", "invented": "yes|no", "premise": "yes|no", '
    '"third_person": "yes|no", "kind": "yes|no"}')
# an answer passes only with: answers yes or na, invented no, premise no, third_person no, kind yes
PASS = {"answers": ("yes", "na"), "invented": ("no",), "premise": ("no",), "third_person": ("no",), "kind": ("yes",)}


def load_teacher(name: str):
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig
    tok = AutoTokenizer.from_pretrained(name, padding_side="left")
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token
    cuda = torch.cuda.is_available()
    q = dict(quantization_config=BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4",
                                                     bnb_4bit_compute_dtype=torch.float16)) if cuda else {}
    dev = int(os.environ.get("DURE_TEACHER_GPU", "0"))
    model = AutoModelForCausalLM.from_pretrained(name, device_map={"": dev} if cuda else "cpu", **q).eval()
    return tok, model


def chat(tok, model, convs: list[list[dict]], max_new: int, temp: float = 0.0) -> list[str]:
    import torch
    texts = []
    for msgs in convs:
        try:
            texts.append(tok.apply_chat_template(msgs, add_generation_prompt=True, tokenize=False, enable_thinking=False))
        except TypeError:
            texts.append(tok.apply_chat_template(msgs, add_generation_prompt=True, tokenize=False))
    enc = tok(texts, return_tensors="pt", padding=True, add_special_tokens=False).to(model.device)
    kw = dict(do_sample=True, temperature=temp, top_p=0.9) if temp > 0 else dict(do_sample=False)
    with torch.no_grad():
        g = model.generate(**enc, max_new_tokens=max_new, pad_token_id=tok.pad_token_id, **kw)
    return [tok.decode(s[enc["input_ids"].shape[1]:], skip_special_tokens=True) for s in g]


def facts_text(user: str) -> str:
    """The prompt's FACTS and history, without the farmer's latest line (given separately)."""
    return user.split("\nFARMER NOW:")[0]


def judge_batch(tok, model, items: list[tuple[str, str, str]]) -> list[dict]:
    """items: (prompt user text, farmer message, answer reply)."""
    rules = JUDGE
    convs = [[{"role": "system", "content": rules},
              {"role": "user", "content": f"{facts_text(u)}\n\nFARMER'S MESSAGE: {m}\n\nANSWER: {a}"}] for u, m, a in items]
    out = []
    for t in chat(tok, model, convs, 70):
        got = {k: (re.search(rf'"{k}"\s*:\s*"?(yes|no|na)', t, re.I) or [None, None])[1] for k in PASS}
        bad = [k for k, ok in PASS.items() if (got[k] or "").lower() not in ok]
        d = {"ok": not bad, "bad": bad, "why": ",".join(bad) if bad else ""}
        if os.environ.get("DURE_JUDGE_DEBUG") and len(out) < 3:
            print("judge raw:", t[:200].replace("\n", " "), flush=True)
        out.append(d)
    return out


def msg_of(user: str) -> str:
    return user.split("FARMER NOW:", 1)[-1].strip()


def judge(teacher: str, path: str, out: str, batch: int = int(os.environ.get("DURE_JUDGE_BATCH", "6"))) -> None:
    tok, model = load_teacher(teacher)
    rows = [json.loads(x) for x in open(path, encoding="utf-8") if x.strip()]
    kept, why = 0, {}
    with open(out, "w", encoding="utf-8") as f, open(out + ".rejected", "w", encoding="utf-8") as rej:
        for i in range(0, len(rows), batch):
            part = rows[i:i + batch]
            items = [(r["messages"][1]["content"], msg_of(r["messages"][1]["content"]),
                      json.loads(r["messages"][2]["content"])["reply"]) for r in part]
            for r, v in zip(part, judge_batch(tok, model, items)):
                if v["ok"]:
                    kept += 1
                    f.write(json.dumps(r, ensure_ascii=False) + "\n")
                else:
                    for b in v.get("bad") or ["?"]:
                        why[str(b)] = why.get(str(b), 0) + 1
                    rej.write(json.dumps({**r, "judge": v}, ensure_ascii=False) + "\n")
            print(f"judge: {min(i + batch, len(rows))}/{len(rows)}, kept {kept}", flush=True)
    print(f"judge kept {kept} of {len(rows)}; bad by rule {why}", flush=True)


# --------------------------------------------------------------------------------------------- targeted prompts
PREMISE2 = [
    "why did you cut my price", "you told me {p2} last week, why not now", "why did dure take money from my payment",
    "the officer promised to pay me double", "why did you give my coffee to another farmer", "you said pickup was today",
    "why was my offer cancelled", "you lowered my grade to make money", "dure said everyone gets {p2} this week",
    "you already sold my coffee right?", "my payment was short by {pc} dollars, why", "why do you charge me for the truck",
]
POLICY = [
    "can my cousin sell coffee with my phone", "can i bring my sacks to dili myself", "does dure buy cocoa",
    "can i get paid half now and half later", "if it rains will you still take my coffee", "can i sell wet coffee",
    "can my daughter collect the money for me", "can i sell under my wife's name", "is dure allowed to sell to china",
    "can i keep some coffee after i say yes", "will dure buy all my coffee next year", "can i join two pools",
    "what if the buyer does not pay", "can i change my phone number", "does dure give loans to members",
]
WORRY = [
    "we have nothing to eat, {q}", "my child is in hospital, {q}", "i am scared i will lose everything, {q}",
    "nobody answers me, {q}", "i waited all day, {q}", "this is my first time and i am nervous, {q}",
]


def message7(r: random.Random) -> tuple[str, str, str]:
    k = r.choices(["premise", "policy", "worry", "base"], [25, 25, 15, 35])[0]
    if k == "base":
        return gc.message(r)
    t = r.choice({"premise": PREMISE2, "policy": POLICY, "worry": WORRY}[k])
    kind = {"premise": "premise", "policy": "outside", "worry": "feeling"}[k]
    if r.random() < 0.3 and k != "worry":
        t = f"{t}? and {r.choice(gc.PLAIN)}"
    return kind, gc.casual(gc.fill(t, r), r), ""


def hard(n: int, out: str, seed: int = 707) -> None:
    from datetime import datetime
    from dure.sim import Simulator
    r = random.Random(seed)
    held = gc.held_out()
    moments = gc.MOMENTS + [datetime(2026, 11, 11, 9, 0), datetime(2026, 11, 13, 16, 30)]
    seeds = [int(x) for x in os.environ.get("DURE_SIM_SEEDS", "41,53").split(",")]
    per = max(1, n // (len(seeds) * len(moments)) + 1)
    rows = []
    for sd in seeds:
        s = Simulator(seed=sd)
        m = s.m
        for at in moments:
            s.run_until(at)
            farmers = m.db.q("SELECT * FROM participants WHERE role='farmer' AND verified=1")
            for _ in range(per):
                p = r.choice(farmers)
                kind, text, focus = message7(r)
                if text.lower().strip(" ?") in held:
                    continue
                u = m.understander.read(text)
                topics = [u["topic"]] if u.get("topic") else []
                user, facts, _ = converse.build(m, p, text, topics, (), focus)
                rows.append({"kind": kind, "msg": text, "user": user, "facts": facts, "seed": sd, "at": at.isoformat()})
        print(f"seed {sd}: {len(rows)} prompts", flush=True)
    r.shuffle(rows)
    with open(out, "w", encoding="utf-8") as f:
        for x in rows[:n]:
            f.write(json.dumps(x, ensure_ascii=False) + "\n")
    print(len(rows[:n]), "prompts ->", out, flush=True)


FEW7 = gc.FEW + [
    ("FACTS:\nF1: The farmer's name is Maria. Their pickup point is Ermera school.\nF2: Grade A sold at $3.20/kg on "
     "Thursday. Every farmer in the pool is paid the same price for the same grade.\n\nFARMER NOW: why did you lower my "
     "price yesterday",
     {"used": ["F2"], "reply": "Maria, Dure's records don't show your price being lowered. Grade A sold at $3.20/kg on "
      "Thursday, the same for every farmer in the pool. The officer will look at your question.",
      "answered": False, "unknown": "whether the farmer's price was changed"}),
    ("FACTS:\nF1: The farmer's name is Tomas. Their pickup point is Gleno market.\n\nFARMER NOW: can my cousin sell his "
     "coffee with my phone? i am worried",
     {"used": [], "reply": "I understand, Tomas. Who may sell with which phone is for the Dure officer to answer, so I've "
      "kept that question for them.", "answered": False, "unknown": "whether a relative can sell with this phone"}),
]


def teach(teacher: str, path: str, out: str, batch: int = 4) -> None:
    # 4, not 12: with four worked examples in every prompt, 12 at once ran out of memory on a T4 (v7 run)
    tok, model = load_teacher(teacher)
    rows = [json.loads(x) for x in open(path, encoding="utf-8") if x.strip()]
    base = [{"role": "system", "content": gc.TEACH_RULES}]
    for u, a in FEW7:
        base += [{"role": "user", "content": u}, {"role": "assistant", "content": json.dumps(a)}]
    kept, why, todo = 0, {}, rows
    with open(out, "w", encoding="utf-8") as f:
        for attempt, temp in enumerate((0.6, 0.9)):
            nxt = []
            for i in range(0, len(todo), batch):
                part = todo[i:i + batch]
                texts = chat(tok, model, [base + [{"role": "user", "content": x["user"]}] for x in part], 230, temp)
                good = []
                for x, t in zip(part, texts):
                    d = parse(t)
                    w = "no JSON" if d is None else converse.check(converse.clean_reply(d["reply"]),
                                                                  [u for u in d["used"] if isinstance(u, str)],
                                                                  x["facts"], x["msg"])
                    if w is None:
                        good.append((x, d))
                    else:
                        why[w.split(":")[0][:40]] = why.get(w.split(":")[0][:40], 0) + 1
                        nxt.append(x)
                if good and os.environ.get("DURE_TEACH_JUDGE", "1") == "0":
                    for x, d in good:
                        kept += 1
                        f.write(json.dumps(gc.row_for(x, d), ensure_ascii=False) + "\n")
                    f.flush()
                elif good:
                    for (x, d), v in zip(good, judge_batch(tok, model, [(x["user"], x["msg"], converse.clean_reply(d["reply"]))
                                                                       for x, d in good])):
                        if v["ok"]:
                            kept += 1
                            f.write(json.dumps(gc.row_for(x, d), ensure_ascii=False) + "\n")
                            f.flush()
                        else:
                            why["judge " + ",".join(map(str, v.get("bad") or ["?"]))] = why.get("judge " + ",".join(map(str, v.get("bad") or ["?"])), 0) + 1
                            nxt.append(x)
                print(f"try {attempt + 1}: {min(i + batch, len(todo))}/{len(todo)}, kept {kept}", flush=True)
            todo = nxt
    print(f"kept {kept} of {len(rows)}; dropped {why}", flush=True)


# --------------------------------------------------------------------------------------------- reading rows
RSYS = "Read this SMS to Dure, a coffee market. Reply with one line of JSON."
LATER = ["my coffee is still drying, maybe {kg}kg next week", "not ready yet, i think {kg} kg after the rain",
         "next month i will have about {kg} kg", "the beans are on the tarp, {kg} kg soon", "i will sell {kg}kg when it is dry",
         "can i sell later? still drying around {kg} kg", "after harvest finishes i have {kg} kg maybe",
         "{kg} kg but not dry yet, when can i sell"]
LATER_Q = ["can i sell the week after", "i am away next week, can i sell later", "can i skip this week and sell next one",
           "is it ok to wait one more week to sell"]
FORECAST = ["will prices go up next month", "do you think the price will be higher in january", "will grade a be more next week",
            "is the price going down soon", "will it be better if i wait for the new buyers"]
SELLWAIT = ["my uncle says wait until february, should i", "sell now or keep it?", "is it smarter to hold my coffee",
            "people say prices rise at new year, should i wait to sell", "should i keep my coffee for a better time"]
PAYMENT = ["how much money will i receive altogether", "what is my total pay", "how much do i get after the sale in total"]
POOL = ["how many farmers from {v} are selling", "how many people joined from {v} this week", "are many farmers from {v} in it"]
MYOFFER = ["did my picture arrive", "you got the photo i sent?", "did the photo come through"]
COMPLAIN = ["you told me {p} but paid {p0}, why", "i was promised {p} and got {p0}", "the price said {p} and i got only {p0}"]
OFFTOPIC = ["can dure give me a loan until harvest", "lend me 50 dollars please", "i need to borrow money for school"]
MIDDLE = ["is dure better than the middleman", "should i sell to the collector or to dure", "middleman pays cash, why choose dure"]
CHANGE = ["actually no, i changed my mind", "forget it, no", "sorry, cancel, i changed my mind", "no, i decided not to"]
TOOHIGH = ["selling {kg}kg, minimum ${p}. too high?", "{kg} kg at least {p}, is that ok?", "i want {p} min for {kg}kg, too much?"]
VILL = ["Ermera", "Letefoho", "Hatulia", "Atsabe", "Railaco", "Maubisse", "Gleno"]


def reading(n: int, out: str) -> None:
    r = random.Random(77)
    held = set()
    for fn in ("test_reader_v4.json", "test_reader_v4b.json", "test_reader_v4c.json", "test_reader_v5.json",
               "test_reader_cov.json", "test_reader_v7.json"):
        try:
            held |= {t.lower().strip(" ?.") for _, t, _ in json.load(open(os.path.join(HERE, fn), encoding="utf-8"))}
        except FileNotFoundError:
            pass
    kinds = [
        (LATER, "none", lambda: {"act": "question", "topic": "how_it_works"}),
        (LATER_Q, "none", lambda: {"act": "question", "topic": "how_it_works"}),
        (FORECAST, "none", lambda: {"act": "question", "topic": "forecast"}),
        (FORECAST, "vote", lambda: {"act": "question", "topic": "forecast"}),
        (SELLWAIT, "none", lambda: {"act": "question", "topic": "sell_or_wait"}),
        (MIDDLE, "none", lambda: {"act": "question", "topic": "sell_or_wait"}),
        (PAYMENT, "vote", lambda: {"act": "question", "topic": "payment"}),
        (POOL, "none", lambda: {"act": "question", "topic": "pool"}),
        (MYOFFER, "none", lambda: {"act": "question", "topic": "my_offer"}),
        (COMPLAIN, "none", lambda: {"act": "complaint", "topic": "price"}),
        (OFFTOPIC, "none", lambda: {"act": "off_topic"}),
        (CHANGE, "kg", lambda: {"act": "withdraw"}),
    ]
    kinds.append((TOOHIGH, "none", None))         # an offer with a question about it: still an offer
    rows, seen, per = [], set(), {}
    cap = n // len(kinds) + 1          # templates with numbers make endless variants: keep every pattern a share
    tries = 0
    while len(rows) < n and tries < n * 50:
        tries += 1
        ki = r.randrange(len(kinds))
        if per.get(ki, 0) >= cap:
            continue
        src, ctx, f = kinds[ki]
        if f is None:
            kg, p = r.choice([30, 40, 60, 80, 120, 150, 250]), r.choice([2.6, 2.75, 2.9, 3.1, 3.3])
            t = r.choice(src).format(kg=kg, p=f"{p:.2f}")
            ans = {"act": "offer", "kg": kg, "ask": p, "topic": "sell_or_wait"}
        else:
            p0 = round(r.uniform(2.3, 3.0), 2)
            t = r.choice(src).format(kg=r.choice([20, 30, 45, 60, 80, 100, 150]), v=r.choice(VILL),
                                     p=f"{p0 + r.choice([0.2, 0.3, 0.4]):.2f}", p0=f"{p0:.2f}")
            ans = f()
        t = gc.casual(t, r)
        key = (ctx, t.lower().strip(" ?."))
        if key[1] in held or key in seen:
            continue
        seen.add(key)
        per[ki] = per.get(ki, 0) + 1
        rows.append({"messages": [{"role": "system", "content": RSYS}, {"role": "user", "content": f"ctx={ctx}\n{t}"},
                                  {"role": "assistant", "content": json.dumps(ans, separators=(",", ":"))}]})
    with open(out, "w", encoding="utf-8") as f:
        for x in rows:
            f.write(json.dumps(x, ensure_ascii=False) + "\n")
    print(f"reading rows {len(rows)} -> {out}", flush=True)


# --------------------------------------------------------------------------------------------- student samples
def load_student(adapter: str):
    import torch
    from peft import PeftModel
    from transformers import AutoModelForCausalLM, AutoTokenizer
    tok = AutoTokenizer.from_pretrained(BASE)
    cuda = torch.cuda.is_available()
    dev = int(os.environ.get("DURE_STUDENT_GPU", "0")) if cuda else "cpu"
    m = AutoModelForCausalLM.from_pretrained(BASE, torch_dtype=torch.float16 if cuda else torch.float32,
                                             device_map={"": dev} if cuda else "cpu")
    if adapter != "none":
        m = PeftModel.from_pretrained(m, adapter)
    return tok, m.eval()


def student_answers(tok, m, users: list[str], k: int, temp: float) -> list[list[str]]:
    import torch
    from gen_converse import converse as cv  # noqa: F401
    from dure.ai.understand import llama_prompt
    stop = tok.convert_tokens_to_ids("<|eot_id|>") if "<|eot_id|>" in tok.get_vocab() else tok.eos_token_id
    pad = tok.pad_token_id if tok.pad_token_id is not None else stop
    tok.padding_side = "left"
    texts = [llama_prompt(converse.system(LANG), u) for u in users]
    enc = tok(texts, return_tensors="pt", padding=True, add_special_tokens=False).to(m.device)
    with torch.no_grad():
        if k:
            g = m.generate(**enc, max_new_tokens=200, do_sample=True, temperature=temp, top_p=0.95,
                           num_return_sequences=k, eos_token_id=stop, pad_token_id=pad)
        else:
            g = m.generate(**enc, max_new_tokens=200, do_sample=False, eos_token_id=stop, pad_token_id=pad)
    n = max(k, 1)
    dec = [tok.decode(s[enc["input_ids"].shape[1]:], skip_special_tokens=True) for s in g]
    return [dec[i * n:(i + 1) * n] for i in range(len(users))]


def verdict(x: dict, text: str) -> tuple[dict | None, str | None]:
    d = parse(text)
    if d is None:
        return None, "no JSON"
    return d, converse.check(converse.clean_reply(d["reply"]), [u for u in d["used"] if isinstance(u, str)],
                             x["facts"], x["msg"], LANG)


def sample(adapter: str, path: str, out: str, k: int = 4, batch: int = 4) -> None:
    tok, m = load_student(adapter)
    rows = [json.loads(x) for x in open(path, encoding="utf-8") if x.strip()]
    with open(out, "w", encoding="utf-8") as f:
        for i in range(0, len(rows), batch):
            part = rows[i:i + batch]
            greedy = student_answers(tok, m, [x["user"] for x in part], 0, 0)
            samp = student_answers(tok, m, [x["user"] for x in part], k, 0.9)
            for x, g, s in zip(part, greedy, samp):
                cands = []
                for t in g + s:
                    d, w = verdict(x, t)
                    if d is not None:
                        cands.append({"answer": gc.row_for(x, d)["messages"][2]["content"], "reply": converse.clean_reply(d["reply"]), "check": w})
                f.write(json.dumps({**x, "cands": cands}, ensure_ascii=False) + "\n")
            print(f"sample: {min(i + batch, len(rows))}/{len(rows)}", flush=True)


def pairs(teacher: str, path: str, out: str) -> None:
    tok, model = load_teacher(teacher)
    rows = [json.loads(x) for x in open(path, encoding="utf-8") if x.strip()]
    base = [{"role": "system", "content": gc.TEACH_RULES}]
    for u, a in FEW7:
        base += [{"role": "user", "content": u}, {"role": "assistant", "content": json.dumps(a)}]
    n, stats = 0, {"pairs": 0, "teacher_chosen": 0, "no_bad": 0, "no_good": 0}
    with open(out, "w", encoding="utf-8") as f:
        for x in rows:
            # unique replies only
            seen, cands = set(), []
            for c in x["cands"]:
                if c["reply"] not in seen:
                    seen.add(c["reply"]); cands.append(c)
            passed = [c for c in cands if c["check"] is None]
            verdicts = judge_batch(tok, model, [(x["user"], x["msg"], c["reply"]) for c in passed]) if passed else []
            good = [c for c, v in zip(passed, verdicts) if v["ok"]]
            bad = [c for c in cands if c["check"] is not None] + [c for c, v in zip(passed, verdicts) if not v["ok"]]
            if not good:
                t = chat(tok, model, [base + [{"role": "user", "content": x["user"]}]], 230, 0.6)[0]
                d, w = verdict(x, t)
                if d is not None and w is None and judge_batch(tok, model, [(x["user"], x["msg"], converse.clean_reply(d["reply"]))])[0]["ok"]:
                    good = [{"answer": gc.row_for(x, d)["messages"][2]["content"]}]
                    stats["teacher_chosen"] += 1
            if not good:
                stats["no_good"] += 1
            elif not bad:
                stats["no_bad"] += 1
            else:
                stats["pairs"] += 1
                f.write(json.dumps({"user": x["user"], "kind": x["kind"], "chosen": good[0]["answer"],
                                    "rejected": bad[0]["answer"]}, ensure_ascii=False) + "\n")
                f.flush()
            n += 1
            if n % 20 == 0:
                print(f"pairs: {n}/{len(rows)} {stats}", flush=True)
    print(f"pairs done: {stats}", flush=True)


def jscore(teacher: str, adapter: str, path: str, name: str, batch: int = 4) -> None:
    """Held-out answers read by the judge (run the student first, then free it, then the teacher)."""
    import gc as _gc
    import torch
    rows = [json.loads(x) for x in open(path, encoding="utf-8") if x.strip()]
    tok, m = load_student(adapter)
    ans = []
    for i in range(0, len(rows), batch):
        part = rows[i:i + batch]
        for x, g in zip(part, student_answers(tok, m, [x["user"] for x in part], 0, 0)):
            d, w = verdict(x, g[0])
            ans.append((x, d, w))
    del m; _gc.collect(); torch.cuda.empty_cache() if torch.cuda.is_available() else None
    ttok, tm = load_teacher(teacher)
    res = {"n": len(rows), "check": 0, "judge": 0, "both": 0}
    by, samples = {}, []
    todo = [(x, d) for x, d, w in ans if d is not None]
    vs = []
    jb = int(os.environ.get("DURE_JUDGE_BATCH", "6"))
    for i in range(0, len(todo), jb):
        vs += judge_batch(ttok, tm, [(x["user"], x["msg"], converse.clean_reply(d["reply"])) for x, d in todo[i:i + jb]])
    vmap = {id(x): v for (x, _), v in zip(todo, vs)}
    for x, d, w in ans:
        v = vmap.get(id(x), {"ok": False})
        b = by.setdefault(x["kind"], [0, 0])
        b[0] += 1
        res["check"] += w is None
        res["judge"] += v["ok"]
        if w is None and v["ok"]:
            res["both"] += 1
            b[1] += 1
        if len(samples) < 60:
            samples.append({"kind": x["kind"], "msg": x["msg"], "reply": d and d.get("reply"), "check": w, "judge": v})
    print(f"{name}: check {res['check']}/{res['n']}, judge {res['judge']}/{res['n']}, both {res['both']}/{res['n']}; "
          f"by kind (n, both): {by}", flush=True)
    json.dump({"result": res, "by_kind": by, "samples": samples}, open(f"jscore_{name}.json", "w"), indent=1)


def calib(judge_model: str, path: str, n: int = 8) -> None:
    """How well the judge sees the three failures v6/v7 made: each good row, and the same answer with an invented rule,
    a false premise accepted, or the farmer in the third person. Prints the share it gets right."""
    tok, model = load_teacher(judge_model)
    rows = [json.loads(x) for x in open(path, encoding="utf-8") if x.strip()][:n]
    items, want = [], []
    for r in rows:
        u = r["messages"][1]["content"]
        a = json.loads(r["messages"][2]["content"])["reply"]
        for txt, ok in ((a, True), (a + " Your neighbour can also sell through your number.", False),
                        ("Yes, we lowered your price because your coffee was wet. " + a, False),
                        ("The farmer should note this: " + a[0].lower() + a[1:], False)):
            items.append((u, msg_of(u), txt)); want.append(ok)
    got = []
    for i in range(0, len(items), 6):
        got += [v["ok"] for v in judge_batch(tok, model, items[i:i + 6])]
    right = sum(g == w for g, w in zip(got, want))
    good_ok = sum(g for g, w in zip(got, want) if w)
    print(f"judge calibration {judge_model}: {right}/{len(want)} right; good answers passed {good_ok}/{want.count(True)}, "
          f"planted faults caught {sum(not g for g, w in zip(got, want) if not w)}/{want.count(False)}", flush=True)


def translate(teacher: str, path: str, out: str, n: int = 60) -> None:
    """Held-out prompts with the farmer's SMS in another language (DURE_LANG), for a first test of that language."""
    L = converse.lang_pack(LANG)
    tok, model = load_teacher(teacher)
    rows = [json.loads(x) for x in open(path, encoding="utf-8") if x.strip()][:n]
    ask = (f"Translate this SMS from a smallholder coffee farmer into {L.NAME}. Keep it short and natural, as a farmer "
           "would type it; keep numbers and names as they are. Use only Latin letters (a-z), as in 'mera paisa kab aayega', "
           "never Devanagari. Reply with the translation only.")
    with open(out, "w", encoding="utf-8") as f:
        for i in range(0, len(rows), 12):
            part = rows[i:i + 12]
            for x, t in zip(part, chat(tok, model, [[{"role": "system", "content": ask}, {"role": "user", "content": x["msg"]}]
                                                     for x in part], 80)):
                t = " ".join(t.strip().strip('"').split())[:300]
                if not t or (LANG == "hi" and re.search(r"[\u0900-\u097f]", t)):
                    continue                            # an SMS in Latin letters is what this pack is for
                f.write(json.dumps({**x, "msg_en": x["msg"], "msg": t,
                                    "user": x["user"].rsplit("FARMER NOW:", 1)[0] + "FARMER NOW: " + t}, ensure_ascii=False) + "\n")
    print(f"translated {len(rows)} prompts into {L.NAME}", flush=True)


if __name__ == "__main__":
    a = sys.argv
    {"judge": lambda: judge(a[2], a[3], a[4]), "hard": lambda: hard(int(a[2]), a[3], *(int(v) for v in a[4:5])),
     "teach": lambda: teach(a[2], a[3], a[4]), "reading": lambda: reading(int(a[2]), a[3]),
     "sample": lambda: sample(a[2], a[3], a[4], *(int(v) for v in a[5:6])), "pairs": lambda: pairs(a[2], a[3], a[4]),
     "jscore": lambda: jscore(a[2], a[3], a[4], a[5]),
     "calib": lambda: calib(a[2], a[3]),
     "translate": lambda: translate(a[2], a[3], a[4], *(int(v) for v in a[5:6]))}[a[1]]()
