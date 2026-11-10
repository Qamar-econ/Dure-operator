"""Score the buyer-demand reader on tools/buyer/buyer_test.json (hand-written, never trained on).
  python tools/buyer/eval_buyer.py [--model GGUF]"""
import json, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
from dure.ai.buyer_reader import BuyerReader, rules

T = json.load(open(os.path.join(os.path.dirname(__file__), os.environ.get("BUYER_TEST", "buyer_test.json"))))


def same(a, b):
    if a["intent"] != b["intent"]:
        return False
    A = sorted((g, round(float(k)), None if p is None else round(float(p), 2)) for g, k, p in a["items"])
    B = sorted((g, round(float(k)), None if p is None else round(float(p), 2)) for g, k, p in b["items"])
    return A == B


R = [rules(t["msg"], 60) for t in T]
print(f"rules alone: {sum(same(t['label'], r) for t, r in zip(T, R))}/{len(T)}  (sure on {sum(r['sure'] for r in R)})")
if "-v" in sys.argv:
    for t, r in zip(T, R):
        if not same(t["label"], r):
            print("  x", t["msg"], "->", r)
if "--model" in sys.argv:
    from dure.ai.llm import LocalLLM
    from dure.security import sha256_file
    path = sys.argv[sys.argv.index("--model") + 1]
    llm = LocalLLM(path, n_ctx=512, expected_sha256=sha256_file(path))
    assert llm.available, llm.error
    br = BuyerReader(llm, 60)
    from dure.ai.buyer_reader import clean_model, SYSTEM
    M = [clean_model(llm.chat([{"role": "system", "content": SYSTEM}, {"role": "user", "content": "msg: " + t["msg"]}], 90), t["msg"], 60)
         or {"intent": "?", "items": []} for t in T]
    H = [br.read(t["msg"]) for t in T]
    print(f"model alone: {sum(same(t['label'], m) for t, m in zip(T, M))}/{len(T)}")
    print(f"rules + model: {sum(same(t['label'], h) for t, h in zip(T, H))}/{len(T)}")
    if "-v" in sys.argv:
        for t, h in zip(T, H):
            if not same(t["label"], h):
                print("  x", t["msg"], "->", h)
