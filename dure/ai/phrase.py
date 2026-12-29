"""Answers in the Small AI's own words, from Dure's facts only.

Dure first works out the answer from its own records (dure/talk.py): prices, the farmer's lots, pickup times.
The Small AI then rewrites that answer so it speaks to what the farmer actually asked, in plain, friendly English.
The model adds no facts: every number in its SMS must be a number in Dure's answer, the text must fit the plain
SMS alphabet and length, and anything that fails a check is thrown away. The farmer then gets Dure's own answer,
so a model mistake can only cost wording, never a wrong price or date.
"""
from __future__ import annotations

import re

from ..integrity import non_gsm

SYSTEM = ("You are Dure's SMS assistant for smallholder coffee farmers in Timor-Leste. Rewrite FACTS as one short, "
          "friendly SMS that answers the farmer's QUESTION. Use only FACTS: no new numbers, dates, names or advice. "
          "Keep every number exactly as written. Plain English, at most 300 characters, no greeting, no emoji.")
NUM = re.compile(r"\d+(?:[.,]\d+)*")
BAD = re.compile(r"\b(as an ai|language model|i am an ai|http|www\.|guarantee|promise)\b", re.I)


def numbers(text: str) -> set[str]:
    return {n.replace(",", "") for n in NUM.findall(text)}


def check(facts: str, out: str) -> str | None:
    """Why `out` may not be sent ('' would be fine), or None when it passes."""
    if not out or len(out) < 15:
        return "empty"
    if len(out) > 320:
        return "too long"
    if non_gsm(out):
        return "not plain SMS text"
    if BAD.search(out):
        return "off-limits wording"
    extra = numbers(out) - numbers(facts)
    if extra:
        return f"numbers not in Dure's answer: {', '.join(sorted(extra))}"
    if numbers(facts) and not numbers(out):
        return "dropped the numbers"
    # days, dates, names and claims that something was done: the same checks as grounded answers (converse.py),
    # so "today" cannot become "Monday" and no name or promise appears that Dure's answer does not hold
    from .converse import ACTION, FORECAST, OFFICER, PROMISE, WHEN, names
    whens = {w.lower() for w in WHEN.findall(out)} - {w.lower() for w in WHEN.findall(facts)}
    if whens:
        return f"days or dates not in Dure's answer: {', '.join(sorted(whens))}"
    odd = names(out) - names(facts) - {w.lower() for w in re.findall(r"[A-Za-z][A-Za-z'-]*", facts)}
    if odd:
        return f"names not in Dure's answer: {', '.join(sorted(odd))}"
    if (ACTION.search(out) and not ACTION.search(facts)) or PROMISE.search(out) or FORECAST.search(out) or \
            (OFFICER.search(out) and not OFFICER.search(facts)):
        return "a claim or promise not in Dure's answer"
    return None


def supported(llm) -> bool:
    """Phrasing needs a model that learned the 'phrase' task: Dure's fine-tune v5 or later."""
    if llm is None or not getattr(llm, "available", False):
        return False
    path = str(getattr(llm, "model_path", "")).lower()
    return bool(re.search(r"dure-reader-v([5-9]|\d{2,})", path))


def phrase(llm, question: str, facts: str) -> tuple[str, str]:
    """(text, how): the SMS to send and 'Small AI' or 'Dure' (with the reason the model's text was not used)."""
    if not question.strip() or not supported(llm):
        return facts, "Dure"
    from .understand import llama_prompt
    try:
        raw = llm.complete(llama_prompt(SYSTEM, f"QUESTION: {question[:300]}\nFACTS: {facts}"), max_tokens=110) or ""
    except Exception:
        return facts, "Dure (model error)"
    out = " ".join(raw.strip().strip('"').split())
    out = out.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"').replace("–", "-")
    why = check(facts, out)
    return (facts, f"Dure ({why})") if why else (out, "Small AI")
