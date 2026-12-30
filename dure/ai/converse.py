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
from . import lang as _lang

_SYSTEM = (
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
    "codes, {style}, at most 300 characters.\n"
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
# the language-specific words and lines live in lang/<code>.py; these names are English, for older callers
EN = _lang.pack("en")
DAYS, MONTHS, WHEN, ACTION, PROMISE, FORECAST, OFFICER = EN.DAYS, EN.MONTHS, EN.WHEN, EN.ACTION, EN.PROMISE, EN.FORECAST, EN.OFFICER
CODE, BAD, CAP_OK, COMMON, THIRD, ADMIT, HANDOFF_TAIL = EN.LOTCODE, EN.BAD, EN.CAP_OK, EN.COMMON, EN.THIRD, EN.ADMIT, EN.HANDOFF_TAIL


def lang_pack(code: str | None):
    return _lang.pack(code) or EN


def system(code: str | None = "en") -> str:
    """The answer prompt in the farmer's language. The facts stay English; the reply is written in the pack's language."""
    L = lang_pack(code)
    s = _SYSTEM.replace("{style}", L.STYLE)
    if L is not EN:
        s += (f"\n6. Write the reply in {L.NAME}. The FACTS are in English: carry their numbers, prices, days and names "
              "over exactly, in the farmer's language.")
    return s


SYSTEM = system("en")


def handoff_tail(code: str | None = "en") -> str:
    return lang_pack(code).HANDOFF_TAIL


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


def names(text: str, L=None) -> set[str]:
    """Capitalised words that could be a name or place: not the first word of a sentence (unless it is followed by a
    comma, as in 'Ana, ...'), not a known word of Dure's."""
    out = set()
    for s in re.split(r"(?<=[.!?\n])\s+", text or ""):
        toks = re.findall(r"[A-Za-z][A-Za-z'-]*[,]?", s)
        for i, t in enumerate(toks):
            w = t.rstrip(",")
            L = L or EN
            if not w[:1].isupper() or w in L.CAP_OK or w.lower() in L.COMMON or w.isupper() and len(w) <= 4 \
                    or (L is not EN and L.WHEN.fullmatch(w)):          # a day word in the reply's language
                continue
            if i == 0 and not t.endswith(","):
                continue
            out.add(w.lower())
    return out


GENERIC = EN.GENERIC
SENT = re.compile(r"(?<=[.!?;])\s+|\n+")


def whens(text: str, L=None) -> set[str]:
    """Day and time words, as the English word the facts use (a word with two meanings, like Hindi 'kal', gives both
    joined by '|')."""
    L = L or EN
    out = set()
    for w in L.WHEN.findall(text or ""):
        c = L.CANON.get(w.lower(), w.lower())
        out.add("|".join(c) if isinstance(c, (tuple, list)) else c)
    return out


def tokens_of(sentence: str) -> tuple[set[float], set[str]]:
    return nums(sentence), whens(sentence)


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


def check(reply: str, used: list[str], facts: dict[str, str], msg: str = "", lang: str | None = "en") -> str | None:
    """Why `reply` may not be sent, or None when it passes. `lang`: the reply's language (its pack's word lists)."""
    L = lang_pack(lang)
    r = " ".join((reply or "").split())
    if len(r) < 8:
        return "empty"
    if len(r) > 320:
        return "too long"
    if non_gsm(r):
        return "not plain SMS text"
    if L.BAD.search(r) or L.LOTCODE.search(r) or (L is not EN and (EN.BAD.search(r) or EN.LOTCODE.search(r))):
        return "off-limits wording"
    unknown = [u for u in used if u not in facts]
    if unknown:
        return f"cited facts that do not exist: {', '.join(unknown)}"
    cited = " ".join(facts[u] for u in used)
    extra = nums(r) - nums(cited)
    if extra:
        return f"numbers not in the cited facts: {', '.join(f'{x:g}' for x in sorted(extra))}"
    in_facts = whens(cited)
    odd_when = {w for w in whens(r, L) if not set(w.split("|")) & in_facts}
    if odd_when:
        return f"days or dates not in the cited facts: {', '.join(sorted(odd_when))}"
    known = names(cited) | {w.lower() for w in re.findall(r"[A-Za-z][A-Za-z'-]*", cited + " " + msg)}
    odd = names(r, L) - known
    if odd:
        return f"names not in the facts: {', '.join(sorted(odd))}"
    # meaning alignment compares reply words with the English facts: English replies only, for now (docs/LANGUAGES.md)
    loose = aligned(r, [facts[u] for u in used]) if L is EN else None
    if loose:
        return f"'{loose}' is in the facts, but about something else"
    if L.ACTION.search(r):
        return "says Dure did something (only Dure's own texts report actions)"
    if L.PROMISE.search(r) or L.FORECAST.search(r):
        return "a promise or a price forecast"
    if L.THIRD.search(r):
        return "speaks of the farmer as someone else"
    if L.ADMIT.search(r):
        return "admits a mistake or offers to look into something (the officer does that)"
    if L.OFFICER.search(r):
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


def usable(m, lang: str | None = "en") -> object | None:
    llm = m.small_ai
    if not getattr(m.s.ai, "converse", True) or m.understander.fast or llm is None or not getattr(llm, "available", False):
        return None
    if (lang or "en") not in (getattr(m.s.ai, "converse_languages", None) or ["en"]) or _lang.pack(lang) is None:
        return None                     # no pack, or the Small AI has not passed this language yet: Dure's own texts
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


def generate(llm, user: str, schema: dict, temperature: float, seed: int, lang: str | None = "en") -> dict | None:
    """Dure's fine-tune gets the prompt in its training layout (llama_prompt) with the JSON grammar; any other model
    gets its own chat template."""
    fine_tuned = bool(re.search(r"dure-reader-v\d", str(getattr(llm, "model_path", "")), re.I))
    if fine_tuned and hasattr(llm, "complete_json"):
        from .understand import llama_prompt
        return llm.complete_json(llama_prompt(system(lang), user), schema, max_tokens=220, temperature=temperature,
                                 top_p=0.9, seed=seed)
    try:
        return llm.json(system(lang), user, schema, max_tokens=220, temperature=temperature, top_p=0.9, seed=seed)
    except TypeError:                                    # an older wrapper without sampling options
        return llm.json(system(lang), user, schema, max_tokens=220)


def clean_reply(text: str) -> str:
    r = " ".join(str(text or "").split())
    for a, b in (("’", "'"), ("‘", "'"), ("“", '"'), ("”", '"'), ("–", "-"), ("—", "-")):
        r = r.replace(a, b)
    return r


def draft_job(m, p, text: str, topics: list[str] | tuple = (), lang: str | None = None) -> dict | None:
    """What the model needs to write a draft for the operator, read from the market now (under the market's lock)."""
    llm = getattr(m, "small_ai", None)
    if llm is None or not getattr(llm, "available", False) or not supported(llm) or not (text or "").strip():
        return None
    lang = lang or (m.lang_of(p) if hasattr(m, "lang_of") else "en")
    if _lang.pack(lang) is None:
        return None
    user, facts, schema = build(m, p, text, topics, (), "The Dure officer will read this draft and fix it before "
                                                        "anything is sent.")
    return {"user": user, "facts": facts, "schema": schema, "text": text, "lang": lang,
            "seed": int(hashlib.sha256(f"{p['id']}:{text}".encode()).hexdigest()[:8], 16)}


def write_draft(m, job: dict) -> dict | None:
    """The draft itself: the model only, no database, so it runs outside the market's lock. The same checks as an
    answer; a draft that fails them all is not offered."""
    llm = getattr(m, "small_ai", None)
    if llm is None or not getattr(llm, "available", False):
        return None
    for i, temp in enumerate((0.4, 0.7)):
        out = generate(llm, job["user"], job["schema"], temp, job["seed"] + i, job["lang"])
        if not isinstance(out, dict):
            continue
        reply = clean_reply(out.get("reply"))
        used = [u for u in (out.get("used") or []) if isinstance(u, str)]
        why = check(reply, used, job["facts"], job["text"], job["lang"])
        ver = getattr(m, "verifier", None)
        if why is None and ver is not None and getattr(ver, "available", False) and lang_pack(job["lang"]) is EN:
            why = ver.check(reply, [job["facts"][u] for u in used])
        if why is None:
            return {"text": reply, "used": used, "answered": bool(out.get("answered", True))}
    return None


def answer(m, p, text: str, topics: list[str] | tuple = (), extra: list[str] | tuple = (), focus: str = "",
           llm=None, lang: str | None = None) -> dict | None:
    """{'text', 'answered', 'unknown', 'used', 'how', 'tries'} or None when no model may answer (the caller then uses
    Dure's own text). `focus` tells the model what was already handled ("the offer is being read back separately")."""
    if lang is None:
        lang = m.lang_of(p) if hasattr(m, "lang_of") else "en"
    llm = llm or usable(m, lang)
    if llm is None or not (text or "").strip():
        return None
    user, facts, schema = build(m, p, text, topics, extra, focus)
    base = int(hashlib.sha256(f"{p['id']}:{text}".encode()).hexdigest()[:8], 16)
    why = "no reply"
    for i, temp in enumerate((0.4, 0.7, 0.7)):
        out = generate(llm, user, schema, temp, base + i, lang)
        if not isinstance(out, dict):
            why = "no reply"
            continue
        reply = clean_reply(out.get("reply"))
        used = [u for u in (out.get("used") or []) if isinstance(u, str)]
        why = check(reply, used, facts, text, lang)
        ver = getattr(m, "verifier", None)
        if why is None and ver is not None and getattr(ver, "available", False) and lang_pack(lang) is EN \
                and getattr(m.s.ai, "verify_facts", True):
            why = ver.check(reply, [facts[u] for u in used])      # second check: does each sentence follow from them
        if why is None:
            answered = bool(out.get("answered", True))
            return {"text": reply, "answered": answered, "lang": lang, "unknown": str(out.get("unknown") or "")[:120],
                    "used": used, "facts": facts, "how": "Small AI" + (f" (try {i + 1})" if i else ""), "tries": i + 1}
    m.last_converse_fail = why
    return None
