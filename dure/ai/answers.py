"""Dure's assembled answers: the Small AI picks which answers a message needs; Dure's own texts say them.

A farmer's SMS often holds more than one question ("when is pickup, and can my wife hand over the sacks?"), and a
worry with it. Dure answers all of it in one SMS, but every sentence it sends is one Dure wrote: the market's own
numbers from talk.py (this farmer's coffee, this week's prices and dates) and the rule cards in knowledge.py, said
to the farmer. The model's job is only to choose: up to three answers from a fixed list, how the farmer feels, and
whether part of the message is something none of them answers. That is a reading task, checked against a list, so a
wrong pick shows as a wrong answer to a question, never as a rule the model made up.

Why not let the model write the reply: in the v6-v9 tests (12/2026) a third of the free answers that passed every
check were still wrong or misleading, some the exact opposite of a rule card. Free writing is kept for the operator's
drafts (market.py, drafts), where a person reads it before anything is sent.

Without a model, rules pick: the topic cues and a keyword match over the cards, clause by clause.
"""
from __future__ import annotations

import hashlib
import re

from . import knowledge

# Dure's own answers from the market's numbers (talk.py a_<topic>), with how the picker sees each one
TOPICS = {
    "price_now": "today's price, or what my coffee would fetch",
    "price_why": "why my price is what it is, or who sets prices",
    "forecast": "whether prices will go up or down",
    "sell_or_wait": "whether to sell now or wait",
    "buyers": "who is buying this week",
    "weather": "the weather or rain forecast",
    "quality": "my grade or quality",
    "care": "drying, fermenting or storing coffee",
    "pool": "how much coffee is in this week's pool",
    "my_offer": "what happened to my coffee or my offer",
    "pickup": "when and where my pickup is, my pickup code, or who can hand over the sacks",
    "payment": "when I will be paid, or how much",
    "how_it_works": "how Dure works, step by step",
    "fees": "what Dure costs or whether farmers pay a fee",
    "my_record": "my record or reputation",
}
# rule cards the picker may choose, with how it sees each one (the duplicates of a topic above are left out)
CARDS = {
    "join": "how to join or register",
    "sell": "how to offer coffee for sale",
    "minimum": "what a minimum price means",
    "auction": "how the auction and buyers' bids work",
    "turns": "how coffee is shared out when buyers take less",
    "newcomer": "how new farmers are treated",
    "change_mind": "changing my mind after a YES",
    "withdraw": "taking my coffee out of the pool",
    "unsold": "what happens to coffee that did not sell",
    "second_chance": "what happens when other farmers say NO",
    "grade": "how the grade is checked at pickup",
    "dispute": "disagreeing with my checked grade",
    "weekend": "weekends and opening days",
    "officer": "talking to a person, the Dure officer",
    "scope": "loans, seeds, fertiliser, tree disease or other crops",
    "phone": "selling for someone else, or with someone else's phone",
    "anyone": "who may join: women, small or large farms",
    "wet": "wet or damp coffee, moisture",
    "rain_pickup": "rain on pickup day",
    "missed_pickup": "a truck that did not come",
    "parchment": "cherries or what kind of coffee Dure buys",
    "privacy": "who sees my name, or paying to another number",
}
FEELINGS = ("none", "worried", "upset", "confused", "happy")
OPENING = {
    "worried": ["I understand the worry.", "That's a fair worry.", "I see why you're asking."],
    "upset": ["I'm sorry this is frustrating.", "Sorry, I understand this is upsetting."],
    "confused": ["Sure, let me explain.", "Good question."],
    "happy": ["Glad to hear it!", "That's good to hear!"],
}
FEEL = [
    ("upset", re.compile(r"\b(angry|upset|annoyed|frustrated|unfair|fed up|not happy|disappointed|cheat(ed|ing)?)\b")),
    ("worried", re.compile(r"\b(worr(y|ied|ying)|afraid|scared|nervous|concerned|fear|panic|anxious)\b")),
    ("confused", re.compile(r"\b(confus(ed|ing)|don'?t understand|do not understand|not sure how|lost)\b")),
    ("happy", re.compile(r"\b(happy|glad|great news|excited|thank god|good news)\b")),
]
SYSTEM = ("Pick the answers this SMS to Dure, a coffee market, needs, from the list. Reply with JSON: up to three answer "
          "ids, how the farmer feels, and whether part of the message is something none of the answers covers.")
MODEL_FROM = 10             # v7.1 untrained on this task picked cleanly 15 of 60 test messages, the rules 52 (12/30)
MAX_CHARS = 480             # three SMS at most; the rest is "Text HELP for more."


def options() -> dict[str, str]:
    return {**TOPICS, **CARDS}


def schema(n: int = 3) -> dict:
    return {"type": "object", "properties": {
        "answers": {"type": "array", "items": {"type": "string", "enum": list(options())}, "maxItems": n},
        "feeling": {"type": "string", "enum": list(FEELINGS)},
        "other": {"type": "boolean"}}, "required": ["answers", "feeling", "other"]}


def system_text() -> str:
    """The picker's system prompt: the task and the list of answers (the same text in training, tools/train/gen_v10.py)."""
    return SYSTEM + "\n\nAnswers:\n" + "\n".join(f"{k}: {v}" for k, v in options().items())


def user_text(text: str) -> str:
    return " ".join(str(text).split())[:320]


def target(answers: list[str], feeling: str = "none", other: bool = False) -> str:
    """The picker's answer line, as the model writes it."""
    return __import__("json").dumps({"answers": list(answers), "feeling": feeling, "other": bool(other)})


def prompt(text: str) -> str:
    from .understand import llama_prompt
    return llama_prompt(system_text(), user_text(text))


def feeling_of(text: str) -> str:
    low = (text or "").lower()
    return next((f for f, rx in FEEL if rx.search(low)), "none")


CLAUSE = re.compile(r"[?!.;]+|\b(?:and also|also|and)\b(?=\s+(?:when|what|how|who|why|where|which|can|could|is|are|will|"
                    r"do|does|should|my|i)\b)", re.I)
# cues checked before the reader's own topic cues: answers its list lacks, and words its order gets wrong
CUES = [
    ("fees", re.compile(r"\b(fee|fees|commission|charge|cost to use|pay dure|how much do i pay)\b")),
    ("my_record", re.compile(r"\b(record|reputation|my score)\b")),
    ("unsold", re.compile(r"\b(did ?n[o']?t sell|not sold|unsold|didn'?t get sold|try again next)\b")),
    ("withdraw", re.compile(r"\b(take (it |my coffee |my \w+ )?out|withdraw|pull out)\b")),
    ("wet", re.compile(r"\b(wet|damp|moist|moisture|still drying|got rain)\b")),
    ("missed_pickup", re.compile(r"\b(never came|did ?n[o']?t come|not come|no truck|didn'?t show|was late)\b")),
    ("rain_pickup", re.compile(r"\brain\w*\b.*\b(pickup|truck)\b|\b(pickup|truck)\b.*\brain")),
    ("phone", re.compile(r"\b(through my phone|my (phone|number)|use my (phone|number)|sell (through|for) (me|him|her))\b")),
    ("dispute", re.compile(r"\b(grade is wrong|wrong grade|checked again|re-?test|unfair)\b")),
    ("join", re.compile(r"\b(join|register|sign up)\b")),
    ("pool", re.compile(r"\bin the pool\b|\bpool (size|this week)\b")),
    ("price_why", re.compile(r"\bwhy\b.*\bprice\b|\bprice\b.*\b(so low|low|dropped|why)\b")),
    ("sell_or_wait", re.compile(r"\bsell now or wait|wait for a better price\b")),
    ("quality", re.compile(r"\bwhat grade|my grade\b")),
    ("pickup", re.compile(r"\b(truck come|pickup|pick up|collect)\b")),
]
# words too common to tie a clause to one card
GENERIC = {"coffee", "dure", "price", "sell", "farmer", "pool", "week", "buyer", "will", "get", "want", "have", "now", "time"}


def rule_pick(m, text: str) -> dict:
    """Without a model: each clause gets its cue or, failing that, the card sharing the most words with it (two or more,
    the common words left out)."""
    from .understand import TOPIC_CUES
    picks: list[str] = []
    other = False
    clauses = 0
    for part in [c.strip() for c in CLAUSE.split(text or "") if c and c.strip()]:
        low = part.lower()
        if len(low.split()) < 2:
            continue
        clauses += 1
        cue = next((t for t, rx in CUES if rx.search(low)), None)
        q = knowledge.words(part) - GENERIC
        best = max(((len(q & c["keys"]), c["id"]) for c in knowledge.cards(m) if c["id"] in CARDS), default=(0, None))
        got = cue or (best[1] if best[0] >= 2 else None) or next((t for t, rx in TOPIC_CUES if rx.search(low)), None)
        if got and got not in picks:
            picks.append(got)
        elif not got and ("?" in text or len(low.split()) >= 4):
            other = True
    return {"answers": picks[:3], "feeling": feeling_of(text), "other": other or not picks, "by": "rules",
            "clauses": clauses}


def model_pick(llm, text: str) -> dict | None:
    out = llm.complete_json(prompt(text), schema(), max_tokens=60, temperature=0.0)
    if not isinstance(out, dict):
        return None
    opts = options()
    ans = []
    for a in out.get("answers") or []:
        if a in opts and a not in ans:
            ans.append(a)
    feel = out.get("feeling") if out.get("feeling") in FEELINGS else "none"
    return {"answers": ans[:3], "feeling": feel, "other": bool(out.get("other")) or not ans, "by": "Small AI"}


def usable(m):
    llm = getattr(m, "small_ai", None)
    if llm is None or not getattr(llm, "available", False) or not getattr(m.s.ai, "pick_answers", True):
        return None
    if getattr(getattr(m, "understander", None), "fast", False):
        return None
    v = re.search(r"dure-reader-v(\d+)", str(getattr(llm, "model_path", "")), re.I)
    if not v or int(v.group(1)) < MODEL_FROM:
        return None                 # only a fine-tune that learned this list (v10 on); older readers: the rules pick
    return llm


def pick(m, text: str, hint: list | tuple = ()) -> dict:
    """{'answers': [ids], 'feeling', 'other', 'by'}. `hint` is the reader's topic for the message.

    With a v10+ reader the model picks. Without one, rules and the reader's topic are combined the way that did best
    on held-out messages (12/30: 24 of 40, against 19 for the rules alone and 18 for the reader's topic alone): two or
    more questions take the rules' pick for each; one question takes a rule card if one fits, else the reader's
    topic, else the rules' topic."""
    llm = usable(m)
    r = model_pick(llm, text) if llm is not None else None
    if r is None:
        r = rule_pick(m, text)
        ru = r["answers"]
        h = [t for t in hint if t in TOPICS]
        if len(ru) < 2:
            cards = [a for a in ru if a in CARDS]
            r["answers"] = cards or h[:1] or ru
            if r.get("clauses", 0) <= 1:
                r["other"] = not r["answers"]       # one question: answered by the reader's topic, nothing left over
    rx = feeling_of(text)
    if rx != "none":
        r["feeling"] = rx           # a feeling the farmer names in words wins over the model's guess
    if not r["answers"]:
        h = [t for t in hint if t in TOPICS]
        if h:
            r["answers"], r["other"] = h[:1], False
    r.pop("clauses", None)
    return r


def compose(m, p, picked: dict, text: str) -> str:
    """One SMS from Dure's own sentences: an opening line for the feeling, then each picked answer."""
    seed = f"{p['id']}:{text}"
    cards = {c["id"]: c for c in knowledge.cards(m)}
    parts: list[str] = []
    for a in picked["answers"]:
        if a in TOPICS:
            s = m.talk.answer(p, a, text, seed)
        else:
            s = cards.get(a, {}).get("say", "")
        s = (s or "").strip()
        if s and s not in parts:
            parts.append(s)
    head = ""
    opts = OPENING.get(picked.get("feeling") or "none")
    if opts and parts:
        head = opts[int(hashlib.sha256(seed.encode()).hexdigest()[:6], 16) % len(opts)]
    out, more = [], False
    for s in parts:
        trial = "\n".join(([head] if head else []) + out + [s])
        if out and len(trial) > MAX_CHARS:
            more = True
            break
        out.append(s)
    if not out:
        return ""
    body = (head + " " if head and "\n" not in out[0] else (head + "\n" if head else "")) + "\n".join(out)
    if more:
        body += "\nText HELP for more."
    return body
