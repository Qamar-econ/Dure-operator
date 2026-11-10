"""Reads buyers' answers to the weekly demand survey: which grade, how many kg, up to what price.

  "A 2000kg 2.90, B 1000kg 2.50"  ->  [("A", 2000, 2.90), ("B", 1000, 2.50)]

Rules read the usual forms; when they are not sure, the fine-tuned reader (adapter v3, trained on
buyer messages as well as farmers') reads the message, and every number it returns must be one the
message states (tons x 1000, bags x bag size and cents / 100 are allowed).
"""
from __future__ import annotations

import json
import re

SYSTEM = "You read SMS from coffee buyers for Dure. Return one line of JSON only."

GRADES = {
    "A": r"(?:grade[\s-]*a\b|\ba[\s-]*grade|\bclass a\b|\bquality a\b|\baa\b|specialty|top grade|premium|\ba\b)",
    "B": r"(?:grade[\s-]*b\b|\bb[\s-]*grade|\bclass b\b|\bquality b\b|exchange grade|commercial|standard|\bfaq\b|\bb\b)",
    "C": r"(?:grade[\s-]*c\b|\bc[\s-]*grade|\bclass c\b|\bquality c\b|low(?:er)? grade|local grade|\bc\b)",
    "any": r"(?:any (?:grade|quality)|all grades|whatever grade|mixed|\bmix\b|blend(?:ed)?)",
}
NUMW = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
        "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
QTY = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*(kg|kgs|kilos?|kilograms?|t|tons?|tonnes?|mt|bags?|sacks?)\b"
                 r"(?:\s*(?:of|\()?\s*(\d{2})\s*(?:kg|kgs)\b\)?(?:\s*each)?)?", re.I)
PRICE = re.compile(r"(?:\$\s*|usd\s*)(\d+(?:\.\d+)?)|(\d+(?:\.\d+)?)\s*(?:usd|dollars?|/\s*kg|/kg|per\s*k(?:g|ilo))|"
                   r"(?:@|at|max(?:imum)?|up to|around|price|budget|not more than|at most)\s*\$?\s*(\d+(?:\.\d+)?)(?!\d|\s*cents)|"
                   r"(\d{2,3})\s*cents|\b(\d\.\d{1,2})\b", re.I)


CLAUSE = re.compile(r"[;\n]|,(?!\d{3}\b)|\band\b|\balso\b|\+")


def _words(text: str) -> str:
    from .reader import english_amounts
    t = english_amounts(text).lower()
    t = re.sub(r"\b(one|two|three|four|five)\s+dollars?\s+(twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)\b",
               lambda m: f"{NUMW[m.group(1)]}.{NUMW[m.group(2)]}", t)
    return t


def _kg(m, bag_kg: float) -> float:
    n = float(m.group(1).replace(",", ""))
    u = m.group(2).lower()
    if u.startswith(("t", "mt")):
        return n * 1000
    if u.startswith(("bag", "sack")):
        return n * (float(m.group(3)) if m.group(3) else bag_kg)
    return n


def _price(seg: str) -> float | None:
    for m in PRICE.finditer(seg):
        v = next(g for g in m.groups() if g)
        p = float(v) / 100 if m.group(4) else float(v)
        if 0.3 <= p <= 20:
            return round(p, 2)
    return None


def rules(text: str, bag_kg: float = 50.0) -> dict:
    """{"intent", "items": [[grade, kg, price]], "sure"}. Each quantity takes the nearest grade word in its
    stretch of the message and the first price after it (or before it, if none follows)."""
    low = _words(text)
    if re.match(r"\s*(help|\?)\s*$", low) or re.search(r"\bhow (do|to|does|can)\b", low):
        return {"intent": "help", "items": [], "sure": True}
    qs = list(QTY.finditer(low))
    bare = []
    if not qs:   # "grade B 1500, 2.55": a whole number of 100 or more next to a grade word is kilograms
        bare = [m for m in re.finditer(r"(?<![\d.$])(\d{3,6})(?![\d.])(?!\s*cents)", low)]
    spans = [(m.start(), m.end(), _kg(m, bag_kg)) for m in qs] + [(m.start(), m.end(), float(m.group(1))) for m in bare]
    spans.sort()
    masked = low
    for a, b, _ in spans:
        masked = masked[:a] + " " * (b - a) + masked[b:]
    grades = sorted((m.start(), k) for k in ("any", "A", "B", "C") for m in re.finditer(GRADES[k], masked)
                    if not (k != "any" and any(m.start() >= g.start() and m.end() <= g.end()
                                               for g in re.finditer(GRADES["any"], masked))))
    prices = []
    for m in PRICE.finditer(masked):
        v = next(g for g in m.groups() if g)
        p = float(v) / 100 if m.group(4) else float(v)
        if 0.3 <= p <= 20:
            prices.append((m.start(), round(p, 2)))
    items, used_g, used_p = [], set(), set()
    # "grade A 1000kg 3.00 grade B 3000kg 2.50": when a grade word comes before the first quantity, each quantity
    # takes the grade before it; otherwise ("1000kg A, 500kg B") the one after it.
    lead = bool(spans) and any(pos < spans[0][0] for pos, _ in grades)
    for i, (a, b, kg) in enumerate(spans):
        lo = spans[i - 1][1] if i else 0
        hi = spans[i + 1][0] if i + 1 < len(spans) else len(low)
        cand = [(abs(pos - a if pos < a else pos - b), pos, g) for pos, g in grades if lo <= pos < hi and pos not in used_g]
        # prefer a grade word in the same clause (between commas, semicolons or 'and')
        cl_lo = max([lo] + [m.end() for m in CLAUSE.finditer(low, 0, a)])
        nxt = CLAUSE.search(low, b)
        cl_hi = min(hi, nxt.start() if nxt else len(low))
        same = [c for c in cand if cl_lo <= c[1] < cl_hi]
        cand = same or cand
        side = [c for c in cand if (c[1] < a) == lead]
        cand = side or cand
        if not cand:
            continue
        _, pos, g = min(cand)
        used_g.add(pos)
        after = [(pos_, pr) for pos_, pr in prices if b <= pos_ < hi and pos_ not in used_p]
        before = [(pos_, pr) for pos_, pr in prices if lo <= pos_ < a and pos_ not in used_p]
        pick = after[0] if after else (before[-1] if before else None)
        if pick:
            used_p.add(pick[0])
        items.append([g, kg, pick[1] if pick else None])
    # prices listed together after the items ("prices 3.00 and 2.50") go to items without one, in order
    tail = [pr for pos, pr in prices if spans and pos > spans[-1][1]]
    if len(items) >= 2 and len(tail) == len(items) and re.search(r"\bprices\b", low):
        for it, pr in zip(items, tail):          # "600kg A and 1200kg B, prices 3.00 and 2.50"
            it[2] = pr
        used_p |= {pos for pos, pr in prices if pos > spans[-1][1]}
    rest = [pr for pos, pr in prices if pos not in used_p]
    if rest and len(rest) == sum(1 for it in items if it[2] is None):
        for it in items:
            if it[2] is None:
                it[2] = rest.pop(0)
    if not items:
        if re.search(r"\b(status|when|auction|pool|bid|won|pickup|accepted)\b", low) and ("?" in low or low.strip() == "status"):
            return {"intent": "status", "items": [], "sure": True}
        return {"intent": "other", "items": [], "sure": not re.search(r"\d", low)}
    sure = len(items) == len(spans) and not bare and not rest
    return {"intent": "demand", "items": items, "sure": sure}


def stated_numbers(text: str, bag_kg: float) -> set[float]:
    low = _words(text)
    nums = {float(x.replace(",", "")) for x in re.findall(r"\d[\d,]*(?:\.\d+)?", low)}
    out = set(nums)
    for n in nums:
        out |= {n * 1000, n * bag_kg, n * 60, n * 50, round(n / 100, 2)}
    return out


def clean_model(txt: str | None, text: str, bag_kg: float) -> dict | None:
    try:
        d = json.loads((txt or "").strip().split("\n")[0])
    except (ValueError, IndexError):
        return None
    if not isinstance(d, dict) or d.get("intent") not in ("demand", "status", "help", "other"):
        return None
    ok = stated_numbers(text, bag_kg)
    items = []
    for it in d.get("items") or []:
        if not (isinstance(it, list) and len(it) == 3 and it[0] in ("A", "B", "C", "any")):
            return None
        g, kg, p = it
        if not isinstance(kg, (int, float)) or isinstance(kg, bool) or not (0 < kg <= 200000) or float(kg) not in ok:
            return None        # an amount the message does not state: do not trust this reading
        if p is not None and (not isinstance(p, (int, float)) or not (0.3 <= p <= 20) or round(float(p), 2) not in ok):
            p = None
        items.append([g, float(kg), p])
    return {"intent": d["intent"], "items": items}


class BuyerReader:
    def __init__(self, model=None, bag_kg: float = 50.0):
        self.model, self.bag_kg = model, bag_kg     # model: a LocalLLM (chat) or None

    def read(self, text: str) -> dict:
        r = rules(text, self.bag_kg)
        if r["sure"] or not (self.model and getattr(self.model, "available", False)):
            return {**r, "parser": "rules"}
        msg = " ".join(text.split())[:320]
        m = clean_model(self.model.chat([{"role": "system", "content": SYSTEM}, {"role": "user", "content": f"msg: {msg}"}],
                                        max_tokens=90), text, self.bag_kg)
        if m and (m["intent"] != "demand" or len(m["items"]) >= len(r["items"])):
            return {**m, "sure": True, "parser": "model"}
        return {**r, "parser": "rules"}
