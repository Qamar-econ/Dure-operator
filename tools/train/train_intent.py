"""Train Dure's fast intent model (dure/ai/intent_model.py) on the farmer part of the reader data.
  python train_intent.py [reader_v5.jsonl]   -> dure/ai/intent_model.json, scored on the hand-written test set"""
import base64
import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from dure.ai.intent_model import feats  # noqa: E402

B, D = 1 << 15, 32
FARMER_SYS = "Read this SMS to Dure, a coffee market. Reply with one line of JSON."


def label(y: dict) -> str:
    if y["act"] in ("question", "complaint"):
        return f"{y['act']}:{y.get('topic')}"
    return y["act"]


def load_train(p):
    out = []
    for l in open(p, encoding="utf-8"):
        m = json.loads(l)["messages"]
        if m[0]["content"] != FARMER_SYS:
            continue
        ctx, text = m[1]["content"].split("\n", 1)
        out.append((text, ctx[4:], label(json.loads(m[2]["content"]))))
    return out


def load_extra(p):
    """Hand-written messages for thin acts and topics (intent_extra.tsv); kept apart from the test sets: any line
    closer than 0.75 (difflib ratio) to a test message was removed when the file was written."""
    out = []
    for l in open(p, encoding="utf-8"):
        if l.strip() and not l.startswith("#"):
            ctx, text, lab = l.rstrip("\n").split("\t")
            out.append((text, ctx, lab))
    return out


def train(data, labs, epochs=25, lr=0.4, seed=0, keep=0.75):
    rng = np.random.default_rng(seed)
    E = (rng.standard_normal((B, D)) * 0.05).astype(np.float32)
    W = np.zeros((D, len(labs)), np.float32)
    b = np.zeros(len(labs), np.float32)
    X = [np.array(feats(t, c, B)) for t, c, _ in data]
    Y = np.array([labs.index(l) for _, _, l in data])
    for ep in range(epochs):
        a = lr * (1 - ep / epochs)
        for i in rng.permutation(len(X)):
            ids = X[i]
            k = ids[rng.random(len(ids)) < keep]
            ids = k if len(k) else ids
            h = E[ids].mean(0)
            z = h @ W + b
            p = np.exp(z - z.max()); p /= p.sum()
            g = p.copy(); g[Y[i]] -= 1
            gh = W @ g
            W -= a * np.outer(h, g); b -= a * g
            np.subtract.at(E, ids, a * gh / len(ids))
    used = np.zeros(B, bool)
    for ids in X:
        used[ids] = True
    E[~used] = 0
    return E, W, b


def predict(m, labs, t, c):
    E, W, b = m
    z = E[feats(t, c, B)].mean(0) @ W + b
    p = np.exp(z - z.max()); p /= p.sum()
    return labs[int(p.argmax())], float(p.max())


if __name__ == "__main__":
    here = Path(__file__).parent
    tr = load_train(here / (sys.argv[1] if len(sys.argv) > 1 else "reader_v4.jsonl"))
    extra = load_extra(here / "intent_extra.tsv")
    tr += extra * 3                                   # hand-written lines count three times against the generated ones
    labs = sorted({l for _, _, l in tr})
    te = [(t, c, label(y)) for c, t, y in json.load(open(here / "test_reader_v4.json"))]
    m = train(tr, labs)
    ok = sum(predict(m, labs, t, c)[0] == l for t, c, l in te)
    print(f"train {len(tr)}  labels {len(labs)}  test {ok}/{len(te)} = {ok / len(te):.0%}")
    for t, c, l in te:
        p, cf = predict(m, labs, t, c)
        if p != l:
            print(f"  miss [{c}] {t!r}: want {l}, got {p} ({cf:.2f})")
    E, W, b = m
    q = lambda a: (np.clip(np.round(a / (np.abs(a).max() / 127)), -127, 127).astype(np.int8), float(np.abs(a).max() / 127))
    Eq, es = q(E); Wq, ws = q(W)
    out = {"B": B, "D": D, "labels": labs, "es": es, "ws": ws, "b": [round(float(x), 5) for x in b],
           "E": base64.b64encode(Eq.tobytes()).decode(), "W": base64.b64encode(Wq.tobytes()).decode(),
           "test": f"{ok}/{len(te)}"}
    mq = (Eq.astype(np.float32) * es, Wq.astype(np.float32) * ws, b)
    okq = sum(predict(mq, labs, t, c)[0] == l for t, c, l in te)
    print(f"int8 {okq}/{len(te)}")
    (ROOT / "dure" / "ai" / "intent_model.json").write_text(json.dumps(out))
