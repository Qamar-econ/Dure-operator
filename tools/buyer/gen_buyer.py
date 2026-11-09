"""Synthetic buyer SMS for the buyer-demand reader (Dure demand survey, Mon-Thu).

Each example: a message a coffee buyer might send in reply to "What do you want this week?",
and the JSON the reader must return:
  {"intent":"demand","items":[["A",2000,2.8],["B",1000,null]]}   grade A/B/C/any, kg, max price per kg (USD) or null
  {"intent":"status"|"help"|"other","items":[]}
Usage: python gen_buyer.py OUT.jsonl N SEED
"""
import json, random, sys

SYSTEM = "You read SMS from coffee buyers for Dure. Return one line of JSON only."
OUT, N, SEED = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
r = random.Random(SEED)

GRADE_W = {"A": ["A", "grade A", "A grade", "specialty", "specialty grade", "top grade", "premium", "grade-A", "quality A", "class A", "AA"],
           "B": ["B", "grade B", "B grade", "exchange grade", "commercial", "standard", "grade-B", "quality B", "class B", "FAQ"],
           "C": ["C", "grade C", "C grade", "low grade", "local grade", "grade-C", "quality C", "class C", "lower grade"],
           "any": ["any grade", "mixed", "blend", "blended", "any quality", "all grades", "whatever grade", "mix"]}
CROP = ["", "", "coffee ", "parchment ", "green coffee ", "parchment coffee ", "kafe "]
GREET = ["", "", "", "Hi. ", "Hello Dure, ", "Good morning. ", "Bondia, ", "hi dure ", "Thanks for asking. ", "OK. "]
TAIL = ["", "", "", " thanks", " pls", ". Thank you", " for this week", " this week", ", can deliver Dili", " if quality is good"]


def kg_text(kg):
    opts = [(f"{kg} kg", 1), (f"{kg}kg", 1), (f"{kg:,} kg", 1), (f"{kg} kilos", 1)]
    if kg % 1000 == 0:
        t = kg // 1000
        opts += [(f"{t} tons", 2), (f"{t}t", 1), (f"{t} tonnes", 1), (f"{t} MT", 1), (f"{t} ton", 1)]
    if kg % 500 == 0 and kg % 1000:
        opts += [(f"{kg/1000:g} tons", 2), (f"{kg/1000:g}t", 1)]
    if kg % 60 == 0 and kg <= 3000:
        opts += [(f"{kg//60} bags of 60kg", 1), (f"{kg//60} sacks (60 kg)", 1)]
    t, = r.choices([o for o, w in opts], [w for o, w in opts])
    return t


def price_text(p):
    c = int(round(p * 100))
    return r.choice([f"${p:.2f}", f"{p:.2f}", f"${p:.2f}/kg", f"{p:.2f} per kg", f"max {p:.2f}", f"up to ${p:.2f}",
                     f"around {p:.2f}", f"at {p:.2f}", f"{c} cents", f"USD {p:.2f}", f"${p:g}", f"not more than {p:.2f}"])


def item():
    g = r.choices(["A", "B", "C", "any"], [4, 4, 2, 2])[0]
    kg = r.choice([300, 500, 600, 800, 1000, 1200, 1500, 2000, 2400, 2500, 3000, 4000, 5000, 6000, 8000, 10000])
    base = {"A": 2.9, "B": 2.5, "C": 1.9, "any": 2.4}[g]
    p = round(base + r.uniform(-0.45, 0.45), 2) if r.random() < 0.75 else None
    return g, kg, p


def render(g, kg, p):
    gw, kt, ct = r.choice(GRADE_W[g]), kg_text(kg), r.choice(CROP)
    pt = price_text(p) if p is not None else ""
    forms = [f"{kt} {ct}{gw}" + (f" {pt}" if pt else ""), f"{gw} {ct}{kt}" + (f", {pt}" if pt else ""),
             f"need {kt} of {gw}" + (f" at {pt}" if pt else ""), f"we want {kt} {gw} {ct}".strip() + (f" {pt}" if pt else ""),
             f"{gw}: {kt}" + (f" @ {pt}" if pt else ""), f"looking for {kt} {gw}" + (f", price {pt}" if pt else "")]
    if p is None:
        forms += [f"{kt} {gw}, price open", f"{kt} {gw} best price", f"{gw} {kt} market price"]
    return r.choice(forms)


OTHER = [("status", ["when is the auction?", "what is the status of my bid", "status", "did we win the lot?", "how much coffee is in the pool now",
                     "when is pickup?", "is the auction open", "what happened to W45 auction", "any news on the lot?"]),
         ("help", ["help", "how do I bid?", "what should I reply?", "how does this work", "?", "how to send demand"]),
         ("other", ["ok thanks", "noted", "call me please", "wrong number", "good morning", "thank you dure", "will reply later",
                    "not this week", "no demand this week", "we are full this week, nothing", "sorry no"])]


def example():
    if r.random() < 0.18:
        intent, msgs = r.choice(OTHER)
        m = r.choice(msgs)
        if r.random() < 0.3:
            m = m.capitalize()
        return m, {"intent": intent, "items": []}
    n = r.choices([1, 2, 3], [6, 3, 1])[0]
    items, seen = [], set()
    while len(items) < n:
        it = item()
        if it[0] in seen:
            continue
        seen.add(it[0]); items.append(it)
    parts = [render(*it) for it in items]
    sep = r.choice([", ", " and ", "; ", ". Also ", " + ", "\n"])
    msg = r.choice(GREET) + sep.join(parts) + r.choice(TAIL)
    if r.random() < 0.15:
        msg = msg.lower()
    if r.random() < 0.08:
        msg = msg.upper()
    if r.random() < 0.1:        # small typo
        i = r.randrange(len(msg) - 1)
        if msg[i].isalpha() and msg[i + 1].isalpha():
            msg = msg[:i] + msg[i + 1] + msg[i] + msg[i + 2:]
    return msg, {"intent": "demand", "items": [[g, kg, p] for g, kg, p in items]}


with open(OUT, "w") as f:
    seen = set()
    while len(seen) < N:
        m, lab = example()
        if m in seen:
            continue
        seen.add(m)
        f.write(json.dumps({"messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": f"msg: {m}"},
                                         {"role": "assistant", "content": json.dumps(lab, separators=(",", ":"))}]}) + "\n")
print("wrote", len(seen))
