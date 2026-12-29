"""Answers in the Small AI's own words, grounded in facts it must cite.

Before (v1.0): a question was put in one of 16 topics, talk.py wrote one fixed answer for that topic and the Small AI
could only reword it. Two questions in one SMS lost one; a question outside the topics went to the officer whole.

Now: Dure gathers the facts that could matter (the farmer's coffee and money from talk.py for every topic the message
touches, plus the rule cards in knowledge.py), numbers them F1, F2, ... and lets the Small AI answer the whole
message. Its output is grammar-constrained JSON: the reply, the facts it used, and whether anything was left
unanswered. Dure then checks the reply against the facts it cited:

  - every number, day, date, time and name in the reply must be in a cited fact;
  - it may not say that Dure did something (changed, cancelled, paid, booked ...) or promise a price, payment or
    refund: actions are reported only by Dure's own fixed texts;
  - plain SMS alphabet, at most 320 characters, no lot codes.

A reply that fails is sampled again (up to three tries); if none passes, the caller sends Dure's own text as before.
What the facts do not answer is never guessed: the reply says so and Dure adds its own line that the officer will
reply, and raises a task. So a model mistake can cost wording or a hand-off, never a wrong price, date or promise.
"""
from __future__ import annotations

import hashlib
import re

from ..integrity import non_gsm
from . import knowledge

SYSTEM = (
    "You are Dure, the SMS assistant of a coffee market run for smallholder farmers. Write one short, warm SMS that "
    "answers the farmer's latest message.\n"
    "Rules:\n"
    "1. Use only the FACTS. Every number, price, day, date, time, place and name you write must appear in a fact you "
    "list in \"used\".\n"
    "2. Answer every question in the message, the most important first. If the facts do not answer a part, do not "
    "guess: set \"answered\" to false and say in \"unknown\" what is missing. Dure will pass that part to the officer.\n"
    "3. Never say that you or Dure changed, cancelled, sent, paid, booked or passed on anything, and never promise a "
    "price, a payment date or a refund.\n"
    "4. If the farmer sounds worried or upset, acknowledge it in a few words first. No greeting line, no emoji, no lot "
    "codes, plain English, at most 300 characters.\n"
    "5. If the message takes something for granted that the facts do not show (a price cut, a promise, something Dure "
    "did), do not agree or explain it: say Dure's records do not show it. Do not say what is allowed, safe or going to "
    "happen unless a fact says so. Speak to the farmer as \"you\".")

SCHEMA_BASE = {
    "type": "object",
    "properties": {
        "used": {"type": "array", "items": {"type": "string"}, "maxItems": 6},
        "reply": {"type": "string", "maxLength": 320},
        "answered": {"type": "boolean"},
        "unknown": {"type": "string", "maxLength": 120},
    },
    "required": ["used", "reply", "answered", "unknown"],
}

NUM = re.compile(r"\d+(?:[.,:]\d+)*")
DAYS = r"monday|tuesday|wednesday|thursday|friday|saturday|sunday"
MONTHS = r"january|february|march|april|may|june|july|august|september|october|november|december"
WHEN = re.compile(rf"\b({DAYS}|{MONTHS}|today|tonight|tomorrow|yesterday|next week|last week|this morning|this evening)\b", re.I)
# a claim that something was done: actions are reported only by Dure's own texts, after the code did them
ACTION = re.compile(r"\b(i|we|dure)\s*('ve| have| has| had)?\s*(just\s+|already\s+|now\s+)?(changed|cancell?ed|withdrawn|updated|"
                    r"sent|paid|booked|added|registered|saved|moved|passed|forwarded|refunded|fixed|told|informed|"
                    r"removed|lowered|raised|reserved|called)\b", re.I)
PROMISE = re.compile(r"\b(promise\w*|guarantee\w*|refund\w*|compensat\w*|for sure you will|definitely (get|be paid|sell))\b", re.I)
FORECAST = re.compile(r"\bprices?\s+(will|is going to|are going to|should|must)\s+(go up|go down|rise|fall|drop|increase|decrease|"
                      r"be higher|be lower|improve)\b", re.I)
OFFICER = re.compile(r"\bofficer\b.{0,25}\b(will|is going to|shall)\s+(call|reply|phone|contact|text)\b", re.I)
CODE = re.compile(r"\b[SB]-?\d{3,5}\b")
BAD = re.compile(r"\b(as an ai|language model|i am an ai|http|www\.|insert|placeholder)\b|[\[\]{}<>]", re.I)
CAP_OK = {"I", "Dure", "YES", "NO", "NEXT", "HELP", "OK", "SMS", "REG", "A", "B", "C", "Grade", "Thank", "Thanks", "Sorry",
          "Please", "Good", "Your", "You", "The", "This", "That", "It", "If", "When", "We", "Yes", "No"}
# common words that start a sentence or come before a comma, not names
COMMON = set("however also sorry yes no okay ok well so but and please thanks thank hello hi dear good great sure "
             "unfortunately first then now today tomorrow next last right fine alright of course i'm i'll i've i'd "
             "don't can't won't it's that's there's let's you're we're they're".split())
# admitting a mistake Dure's records do not show, or offering to look into something: both are for the officer
# v6 wrote about the farmer in the third person ("The farmer should cover the sacks") to the farmer himself
THIRD = re.compile(r"\bthe (farmer|seller|user)('s)?\b", re.I)
ADMIT = re.compile(r"\b((i|we) (made|have made) a mistake|my mistake|our mistake|our fault|my fault|sorry for the (mistake|error)|"
                   r"let me (check|look|find out|see)|i('ll| will) (check|look into|find out|ask)|we('ll| will) (check|look into))\b", re.I)
HANDOFF_TAIL = "I've passed the rest of your message to the Dure officer, who will reply soon."


def nums(text: str) -> set[float]:
    out = set()
    for n in NUM.findall(text or ""):
        n = n.replace(",", "")
        if ":" in n:                                    # 08:00 is a time: keep its parts as written
            out.update(float(x) for x in n.split(":") if x)
            continue
        try:
            out.add(round(float(n), 4))
        except ValueError:
            pass
    return out


def names(text: str) -> set[str]:
    """Capitalised words that could be a name or place: not the first word of a sentence (unless it is followed by a
    comma, as in 'Ana, ...'), not a known word of Dure's."""
    out = set()
    for s in re.split(r"(?<=[.!?\n])\s+", text or ""):
        toks = re.findall(r"[A-Za-z][A-Za-z'-]*[,]?", s)
        for i, t in enumerate(toks):
            w = t.rstrip(",")
            if not w[:1].isupper() or w in CAP_OK or w.lower() in COMMON or w.isupper() and len(w) <= 4:
                continue
            if i == 0 and not t.endswith(","):
                continue
            out.add(w.lower())
    return out


GENERIC = {"coffee", "dure", "your", "farmer", "farmers", "about", "week", "this", "they", "them", "their", "will", "just",
           "text", "tell", "please", "also", "only"}
SENT = re.compile(r"(?<=[.!?;])\s+|\n+")


def tokens_of(sentence: str) -> tuple[set[float], set[str]]:
    return nums(sentence), {w.lower() for w in WHEN.findall(sentence)}


def aligned(reply: str, cited: list[str]) -> str | None:
    """A number, day or time must keep the meaning it has in the facts: the reply sentence that uses it has to share a
    content word with a fact sentence that holds it ("the truck comes 08:00" is refused when 08:00 is when buyers bid).
    Returns the first value used out of place, or None."""
    fact_sents = [x for f in cited for x in SENT.split(f) if x.strip()]
    for rs in SENT.split(reply):
        rn, rw = tokens_of(rs)
        if not rn and not rw:
            continue
        rwords = knowledge.words(WHEN.sub(" ", rs)) - GENERIC          # the day itself is not a shared meaning
        for v in list(rn) + list(rw):
            homes = [fs for fs in fact_sents if (v in nums(fs) if isinstance(v, float) else v in fs.lower())]
            if not homes or any(rwords & (knowledge.words(WHEN.sub(" ", fs)) - GENERIC) for fs in homes):
                continue
            # or the word right next to it is the same as in the facts: "45 kg", "Thursday 08:00", "$3.10/kg"
            mine = neighbours(rs, v)
            if any(mine & neighbours(fs, v) for fs in homes):
                continue
            return f"{v:g}" if isinstance(v, float) else v
    return None


def neighbours(sentence: str, v) -> set[str]:
    toks = re.findall(r"[A-Za-z]+|\d+(?:[.,:]\d+)*", sentence.lower())
    out = set()
    for i, t in enumerate(toks):
        hit = (v in nums(t)) if isinstance(v, float) else (t == v.split()[0])
        if hit:
            for j in (i - 1, i + 1):
                if 0 <= j < len(toks) and not toks[j][0].isdigit() and toks[j] not in knowledge.STOP:
                    out.add(toks[j])
    return out


def check(reply: str, used: list[str], facts: dict[str, str], msg: str = "") -> str | None:
    """Why `reply` may not be sent, or None when it passes."""
    r = " ".join((reply or "").split())
    if len(r) < 8:
        return "empty"
    if len(r) > 320:
        return "too long"
    if non_gsm(r):
        return "not plain SMS text"
    if BAD.search(r) or CODE.search(r):
        return "off-limits wording"
    unknown = [u for u in used if u not in facts]
    if unknown:
        return f"cited facts that do not exist: {', '.join(unknown)}"
    cited = " ".join(facts[u] for u in used)
    extra = nums(r) - nums(cited)
    if extra:
        return f"numbers not in the cited facts: {', '.join(f'{x:g}' for x in sorted(extra))}"
    whens = {w.lower() for w in WHEN.findall(r)} - {w.lower() for w in WHEN.findall(cited)}
    if whens:
        return f"days or dates not in the cited facts: {', '.join(sorted(whens))}"
    known = names(cited) | {w.lower() for w in re.findall(r"[A-Za-z][A-Za-z'-]*", cited + " " + msg)}
    odd = names(r) - known
    if odd:
        return f"names not in the facts: {', '.join(sorted(odd))}"
    loose = aligned(r, [facts[u] for u in used])
    if loose:
        return f"'{loose}' is in the facts, but about something else"
    if ACTION.search(r):
        return "says Dure did something (only Dure's own texts report actions)"
    if PROMISE.search(r) or FORECAST.search(r):
        return "a promise or a price forecast"
    if THIRD.search(r):
        return "speaks of the farmer as someone else"
    if ADMIT.search(r):
        return "admits a mistake or offers to look into something (the officer does that)"
    if OFFICER.search(r):
        return "promises an officer call (Dure adds that line itself)"
    return None


# ---------------------------------------------------------------------------------------------- facts
def topics_for(text: str, given: list[str] | tuple = ()) -> list[str]:
    from .understand import TOPIC_CUES
    low = (text or "").lower()
    out = [t for t in given if t]
    for t, rx in TOPIC_CUES:
        if rx.search(low) and t not in out:
            out.append(t)
    if re.search(r"\b(sell or wait|should i sell|wait for|hold)\b", low) and "sell_or_wait" not in out:
        out.append("sell_or_wait")
    if re.search(r"\b(record|reputation|score)\b", low) and "my_record" not in out:
        out.append("my_record")
    return out


def bundle(m, p, text: str, topics: list[str] | tuple = (), extra: list[str] | tuple = ()) -> dict[str, str]:
    """F1, F2, ...: Dure's own answers for each topic the message touches, the farmer's coffee, and rule cards."""
    talk = m.talk
    facts: list[str] = []
    first = (p.get("name") or "").split(" ")[0]
    facts.append(f"The farmer's name is {first}. Their pickup point is {talk.pickup_place(p)}.")
    facts.extend(x for x in extra if x)
    seed = f"{p['id']}:{text}"
    done = set()
    for t in ["my_offer"] + topics_for(text, topics)[:5]:
        t = {"price": "price_now", "grade": "quality", "service": "how_it_works"}.get(t, t)
        fn = getattr(talk, f"a_{t}", None)
        if not fn or t in done:
            continue
        done.add(t)
        try:
            s = fn(p, text, seed)
        except Exception:                                # a fact Dure cannot work out is left out, never guessed
            continue
        if s and s not in facts:
            facts.append(" ".join(s.split()))
    for c in knowledge.search(m, text, 3):
        if c["text"] not in facts:
            facts.append(c["text"])
    out, size = {}, 0
    for f in facts:
        if size + len(f) > 1700:              # about 450 tokens: the prompt stays quick on a laptop CPU
            break
        out[f"F{len(out) + 1}"] = f
        size += len(f)
    return out


def history(m, p, text: str, n: int = 4) -> str:
    rows = m.db.q("SELECT direction, text FROM messages WHERE phone=? ORDER BY id DESC LIMIT ?", (p["phone"], n + 2))
    rows = list(reversed(rows))
    if rows and rows[-1]["direction"] == "in" and " ".join(rows[-1]["text"].split()) == " ".join(text.split()):
        rows = rows[:-1]                                 # the message being answered is shown on its own
    lines = [("Farmer: " if r["direction"] == "in" else "Dure: ") + " ".join(r["text"].split())[:200] for r in rows[-n:]]
    return "\n".join(lines)


def supported(llm) -> bool:
    """Dure's fine-tunes before v6 never learned this task (on the test messages v5.1 wrote placeholders and
    answers no fact supports), so they keep v1.0's answers. v6 and later, and general instruct models, may answer."""
    v = re.search(r"dure-reader-v(\d+)", str(getattr(llm, "model_path", "")), re.I)
    return not (v and v.group(1) in {"1", "2", "3", "4", "5", "51"})


def usable(m) -> object | None:
    llm = m.small_ai
    if not getattr(m.s.ai, "converse", True) or m.understander.fast or llm is None or not getattr(llm, "available", False):
        return None
    return llm if supported(llm) else None


def build(m, p, text: str, topics: list[str] | tuple = (), extra: list[str] | tuple = (), focus: str = "") -> tuple:
    """(user prompt, facts, schema): the same for the market and for the training data (tools/train/gen_converse.py)."""
    facts = bundle(m, p, text, topics, extra)
    schema = {**SCHEMA_BASE, "properties": {**SCHEMA_BASE["properties"],
                                            "used": {"type": "array", "items": {"type": "string", "enum": list(facts)},
                                                     "maxItems": 6}}}
    convo = history(m, p, text)
    user = ("FACTS:\n" + "\n".join(f"{k}: {v}" for k, v in facts.items())
            + (f"\n\nEARLIER MESSAGES:\n{convo}" if convo else "")
            + (f"\n\nNOTE: {focus}" if focus else "")
            + f"\n\nFARMER NOW: {' '.join(text.split())[:320]}")
    return user, facts, schema


def generate(llm, user: str, schema: dict, temperature: float, seed: int) -> dict | None:
    """Dure's fine-tune gets the prompt in its training layout (llama_prompt) with the JSON grammar; any other model
    gets its own chat template."""
    fine_tuned = bool(re.search(r"dure-reader-v\d", str(getattr(llm, "model_path", "")), re.I))
    if fine_tuned and hasattr(llm, "complete_json"):
        from .understand import llama_prompt
        return llm.complete_json(llama_prompt(SYSTEM, user), schema, max_tokens=220, temperature=temperature,
                                 top_p=0.9, seed=seed)
    try:
        return llm.json(SYSTEM, user, schema, max_tokens=220, temperature=temperature, top_p=0.9, seed=seed)
    except TypeError:                                    # an older wrapper without sampling options
        return llm.json(SYSTEM, user, schema, max_tokens=220)


def clean_reply(text: str) -> str:
    r = " ".join(str(text or "").split())
    for a, b in (("’", "'"), ("‘", "'"), ("“", '"'), ("”", '"'), ("–", "-"), ("—", "-")):
        r = r.replace(a, b)
    return r


def answer(m, p, text: str, topics: list[str] | tuple = (), extra: list[str] | tuple = (), focus: str = "",
           llm=None) -> dict | None:
    """{'text', 'answered', 'unknown', 'used', 'how', 'tries'} or None when no model may answer (the caller then uses
    Dure's own text). `focus` tells the model what was already handled ("the offer is being read back separately")."""
    llm = llm or usable(m)
    if llm is None or not (text or "").strip():
        return None
    user, facts, schema = build(m, p, text, topics, extra, focus)
    base = int(hashlib.sha256(f"{p['id']}:{text}".encode()).hexdigest()[:8], 16)
    why = "no reply"
    for i, temp in enumerate((0.4, 0.7, 0.7)):
        out = generate(llm, user, schema, temp, base + i)
        if not isinstance(out, dict):
            why = "no reply"
            continue
        reply = clean_reply(out.get("reply"))
        used = [u for u in (out.get("used") or []) if isinstance(u, str)]
        why = check(reply, used, facts, text)
        if why is None:
            answered = bool(out.get("answered", True))
            return {"text": reply, "answered": answered, "unknown": str(out.get("unknown") or "")[:120],
                    "used": used, "facts": facts, "how": "Small AI" + (f" (try {i + 1})" if i else ""), "tries": i + 1}
    m.last_converse_fail = why
    return None
