"""v10 data: teach the Small AI to pick Dure's answers (dure/ai/answers.py) instead of writing them.

  python gen_v10.py msgs  TEACHER out.jsonl [per_style] [seed]   teacher writes farmer SMS for each answer, and for none
  python gen_v10.py check TEACHER in.jsonl out.jsonl             teacher picks again, blind; keep rows where both agree
  python gen_v10.py rows  in.jsonl train.jsonl held.jsonl [seed] picker rows: singles, two-question SMS, partly off-topic
  python gen_v10.py score ADAPTER held.jsonl NAME                student picks on held rows: clean / covered

Labels come from what the teacher was asked to write, checked by a blind second pick, so a row's label is not the
student's guess. The test sets test_answers_v10*.json are written by hand and never used here.
"""
from __future__ import annotations

import json
import os
import random
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from dure.ai import answers  # noqa: E402

STYLES = [
    "Most are short and casual, like real texts: lower case, little punctuation, a few spelling mistakes, sometimes "
    "'u' for 'you'.",
    "Some are polite and longer, mentioning their family, village, sacks or harvest; some sound worried or annoyed.",
    "Ask it in indirect ways, without the obvious words: describe their situation and ask what to do or what happens.",
]
NONE_TOPIC = ("something that is not about selling coffee through Dure: personal news, jokes, sport, politics, other "
              "businesses, health, school, or a request Dure cannot do (a song, a phone credit top-up, a job)")


def ask(oid: str, desc: str, n: int, style: str) -> list[dict]:
    from dure.ai import knowledge
    say = {c["id"]: c["say"] for c in knowledge.cards(_market())}.get(oid, "")
    about = desc + (f". Dure's answer would be: {say}" if say else "")
    return [{"role": "system", "content": "You write realistic test data. Output only the messages, one per line, no "
                                          "numbering, no quotes."},
            {"role": "user", "content": f"Write {n} different SMS that smallholder coffee farmers in Timor-Leste might "
                                        f"send, in English, to Dure, an SMS service that sells their coffee to buyers. "
                                        f"Each message asks about: {about}. {style} Each under 160 characters. Do not "
                                        f"ask about anything else in the same message."}]


_M = None


def _market():
    global _M
    if _M is None:
        from datetime import datetime
        from dure.app import build
        from dure.clock import SimClock
        from dure.config import Settings
        from dure.sms.gateway import SimGateway
        _M = build(Settings(), ":memory:", SimClock(datetime(2026, 11, 10, 10)), SimGateway()).market
    return _M


def lines(text: str) -> list[str]:
    out = []
    for l in text.splitlines():
        l = re.sub(r"^\s*(\d+[.)]|[-*•])\s*", "", l).strip().strip('"').strip()
        if 8 <= len(l) <= 200 and not l.lower().startswith(("here are", "sure", "note")):
            out.append(l)
    return out


def msgs(teacher: str, out: str, per: int = 14, seed: int = 10) -> None:
    from gen_v7 import chat, load_teacher
    tok, model = load_teacher(teacher)
    jobs = [(oid, d) for oid, d in answers.options().items()] + [("none", NONE_TOPIC)] * 3
    convs = [(oid, ask(oid, d, per, st), i) for oid, d in jobs for i, st in enumerate(STYLES)]
    part = os.environ.get("DURE_PART")                    # "0/2": this process writes every other job (two GPUs)
    if part:
        k, n = (int(x) for x in part.split("/"))
        convs = convs[k::n]
    seen, rows = set(), []
    with open(out, "w", encoding="utf-8") as f:
        for b in range(0, len(convs), 6):
            batch = convs[b:b + 6]
            for (oid, _, i), txt in zip(batch, chat(tok, model, [c for _, c, _ in batch], 900, temp=0.8)):
                for l in lines(txt):
                    k = l.lower()
                    if k in seen:
                        continue
                    seen.add(k)
                    r = {"text": l, "label": oid, "style": i}
                    rows.append(r)
                    f.write(json.dumps(r, ensure_ascii=False) + "\n")
            print(f"msgs {b + len(batch)}/{len(convs)}: {len(rows)} messages", flush=True)


def blind(tok, model, texts: list[str]) -> list[list[str]]:
    from gen_v7 import chat
    menu = "\n".join(f"{k}: {v}" for k, v in answers.options().items())
    convs = [[{"role": "system", "content": "A farmer sent this SMS to Dure, a coffee market. Which of these answers "
                                            "does it need? Reply with the ids, comma separated, at most two, or 'none' if "
                                            "no answer fits.\n\n" + menu},
              {"role": "user", "content": t}] for t in texts]
    out = []
    for txt in chat(tok, model, convs, 24):
        ids = [x.strip().lower() for x in re.split(r"[,\s]+", txt) if x.strip()]
        out.append([x for x in ids if x in answers.options() or x == "none"])
    return out


def check(teacher: str, path: str, out: str, batch: int = 12) -> None:
    from gen_v7 import load_teacher
    tok, model = load_teacher(teacher)
    rows = [json.loads(l) for l in open(path, encoding="utf-8") if l.strip()]
    kept = 0
    with open(out, "w", encoding="utf-8") as f:
        for b in range(0, len(rows), batch):
            part = rows[b:b + batch]
            for r, got in zip(part, blind(tok, model, [x["text"] for x in part])):
                ok = (got == ["none"] or not got) if r["label"] == "none" else (r["label"] in got and len(got) <= 2)
                if ok:
                    kept += 1
                    f.write(json.dumps(dict(r, blind=got), ensure_ascii=False) + "\n")
            if (b // batch) % 20 == 0:
                print(f"check {b + len(part)}/{len(rows)}: kept {kept}", flush=True)
    print(f"check done: kept {kept}/{len(rows)}", flush=True)


def row(text: str, ans: list[str], other: bool) -> dict:
    return {"messages": [{"role": "system", "content": answers.system_text()},
                         {"role": "user", "content": answers.user_text(text)},
                         {"role": "assistant", "content": answers.target(ans, answers.feeling_of(text), other)}],
            "kind": "pick"}


JOIN = [lambda a, b: f"{a} {b}", lambda a, b: f"{a.rstrip('?.!')}, and {b[0].lower() + b[1:]}",
        lambda a, b: f"{a.rstrip('?.!')}? also {b[0].lower() + b[1:]}", lambda a, b: f"{a}\n{b}"]


def rows(path: str, train: str, held: str, seed: int = 10) -> None:
    r = random.Random(seed)
    xs = [json.loads(l) for l in open(path, encoding="utf-8") if l.strip()]
    r.shuffle(xs)
    cut = max(60, len(xs) // 10)
    parts = {"held": xs[:cut], "train": xs[cut:]}
    for name, out in (("train", train), ("held", held)):
        pool = parts[name]
        qs = [x for x in pool if x["label"] != "none"]
        none = [x for x in pool if x["label"] == "none"]
        res = [row(x["text"], [x["label"]], False) for x in qs] + [row(x["text"], [], True) for x in none]
        for _ in range(len(qs) // 2):                          # two questions in one SMS
            a, b = r.sample(qs, 2)
            if a["label"] != b["label"]:
                res.append(row(r.choice(JOIN)(a["text"], b["text"]), [a["label"], b["label"]], False))
        for _ in range(len(none) // 2):                        # a question and something Dure does not answer
            a, b = r.choice(qs), r.choice(none)
            t = r.choice(JOIN)(*((a["text"], b["text"]) if r.random() < 0.5 else (b["text"], a["text"])))
            res.append(row(t, [a["label"]], True))
        r.shuffle(res)
        with open(out, "w", encoding="utf-8") as f:
            f.writelines(json.dumps(x, ensure_ascii=False) + "\n" for x in res)
        print(f"{name}: {len(res)} rows ({len(qs)} single, {len(none)} none)", flush=True)


def score(adapter: str, path: str, name: str, batch: int = 8) -> None:
    import torch
    from gen_v7 import load_student
    tok, m = load_student(adapter)
    tok.padding_side = "left"
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token
    xs = [json.loads(l) for l in open(path, encoding="utf-8") if l.strip()][:400]
    clean = cov = 0
    for b in range(0, len(xs), batch):
        part = xs[b:b + batch]
        from dure.ai.understand import llama_prompt
        texts = [llama_prompt(x["messages"][0]["content"], x["messages"][1]["content"]) for x in part]
        enc = tok(texts, return_tensors="pt", padding=True, add_special_tokens=False).to(m.device)
        with torch.no_grad():
            g = m.generate(**enc, max_new_tokens=48, do_sample=False, pad_token_id=tok.pad_token_id)
        for x, s in zip(part, g):
            want = json.loads(x["messages"][2]["content"])
            try:
                got = json.loads(tok.decode(s[enc["input_ids"].shape[1]:], skip_special_tokens=True).strip().split("\n")[0])
            except ValueError:
                got = {}
            ga, wa = set(got.get("answers") or []), set(want["answers"])
            cov += wa <= ga
            clean += ga == wa and bool(got.get("other")) == want["other"]
    print(f"{name}: pick clean {clean}/{len(xs)}, covered {cov}/{len(xs)}", flush=True)


if __name__ == "__main__":
    cmd, *a = sys.argv[1:]
    if cmd == "msgs":
        msgs(a[0], a[1], int(a[2]) if len(a) > 2 else 14, int(a[3]) if len(a) > 3 else 10)
    elif cmd == "check":
        check(a[0], a[1], a[2])
    elif cmd == "rows":
        rows(a[0], a[1], a[2], int(a[3]) if len(a) > 3 else 10)
    elif cmd == "score":
        score(a[0], a[1], a[2])
    else:
        raise SystemExit(__doc__)
