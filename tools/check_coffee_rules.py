"""Prove the Python coffee rules engine reads exactly like the hackathon JavaScript engine.

  python tools/check_coffee_rules.py <path to Qamar-econ/Dure>/ai/coffee

Needs Node.js. Runs rules_detail.js and dure.ai.coffee_rules on every test set and on every training
message, and lists any field that differs. Exit code 1 if there is a difference.
"""
import json, os, subprocess, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from dure.ai.coffee_rules import parse, reading

src = sys.argv[1]
cases = []
for f in sorted(os.listdir(src)):
    if f.startswith("test") and f.endswith(".json"):
        cases += [{"expect": t["expect"], "msg": t["msg"]} for t in json.load(open(os.path.join(src, f)))]
for line in open(os.path.join(src, "train.jsonl")):
    u = json.loads(line)["messages"][1]["content"]
    exp, msg = u.split("\n", 1)
    cases.append({"expect": exp.split("=", 1)[1], "msg": msg[len("msg: "):]})
with tempfile.TemporaryDirectory() as td:
    tf, of = os.path.join(td, "t.json"), os.path.join(td, "o.json")
    json.dump(cases, open(tf, "w"))
    subprocess.run(["node", os.path.join(src, "rules_detail.js"), of, tf], check=True)
    js = json.load(open(of))
bad = 0
for c, j in zip(cases, js):
    e = c["expect"] if c["expect"] in ("kg", "ask", "decide") else None
    p = reading(parse(c["msg"], e), e)
    diff = {k: (j.get(k), p.get(k)) for k in j if not (j.get(k) == p.get(k) or
            (isinstance(j.get(k), (int, float)) and isinstance(p.get(k), (int, float)) and abs(j[k] - p[k]) < 1e-9))}
    if diff:
        bad += 1
        if bad <= 25:
            print(repr(c["msg"]), c["expect"], diff)
print(f"{len(cases)} messages, {bad} differ")
sys.exit(1 if bad else 0)
