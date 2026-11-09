"""Score the coffee reader on a hackathon test set (Qamar-econ/Dure ai/coffee/test*.json).

  python tools/eval_coffee_reader.py TEST.json [--model GGUF]

Prints rules engine alone, model alone and the routed hybrid (exact match on every field, the
hackathon's Tetum Benchmark Index rule)."""
import json, os, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from dure.ai.coffee_rules import parse, reading, route_v2, FIELDS

T = json.load(open(sys.argv[1]))
model = sys.argv[sys.argv.index("--model") + 1] if "--model" in sys.argv else None


def eq(f, a, b):
    if f in ("kg", "ask"):
        return (a is None and b is None) or (a is not None and b is not None and abs(float(a) - float(b)) < 1e-6)
    if f == "any":
        return bool(a) == bool(b)
    return a == b


def ok(t, p):
    l = t["label"]
    return all(eq(f, l.get(f), p.get(f)) for f in FIELDS
               if not (l["lang"] == "unknown" and f != "lang") and not (f == "lang" and l["lang"] is None))


R = []
for t in T:
    e = t["expect"] if t["expect"] in ("kg", "ask", "decide") else None
    R.append(reading(parse(t["msg"], e), e))
print(f"rules engine alone: {sum(ok(t, r) for t, r in zip(T, R))}/{len(T)}")
if model:
    from dure.ai.coffee_reader import CoffeeModel
    from dure.security import sha256_file
    cm = CoffeeModel(model, sha256_file(model))
    assert cm.available, cm.llm.error
    t0 = time.time()
    Mo = [cm.read(t["msg"], t["expect"]) for t in T]
    dt = (time.time() - t0) / len(T)
    H = [route_v2(r, m) for r, m in zip(R, Mo)]
    print(f"model alone: {sum(ok(t, m) for t, m in zip(T, Mo))}/{len(T)}   ({dt:.2f} s per message)")
    print(f"rules + model, routing v2: {sum(ok(t, h) for t, h in zip(T, H))}/{len(T)}")
