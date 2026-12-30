"""Export the fact verifier (a small NLI model) to int8 ONNX for the laptop.

  python tools/export_nli.py OUT_DIR [HF_MODEL]

Default model: MoritzLaurer/DeBERTa-v3-base-mnli-fever-anli (MIT licence, about 184M parameters). Writes
nli_int8.onnx and nli_tokenizer.json, and prints their SHA-256 for a model pack (roles "verifier" and
"verifier_tokenizer"). The verifier reads a premise (Dure's facts) and a hypothesis (one sentence of a reply) and
says how likely the sentence follows from the facts; dure/ai/verify.py uses it as a second check on grounded answers.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

SEQ = 320            # tokens: the cited facts and one sentence fit easily (dure/ai/verify.py pads to this)


def main(out: str, name: str = "MoritzLaurer/DeBERTa-v3-base-mnli-fever-anli") -> None:
    import torch
    from onnxruntime.quantization import QuantType, quantize_dynamic
    from transformers import AutoModelForSequenceClassification, AutoTokenizer
    o = Path(out); o.mkdir(parents=True, exist_ok=True)
    tok = AutoTokenizer.from_pretrained(name)
    m = AutoModelForSequenceClassification.from_pretrained(name, dtype=torch.float32).eval().float()   # the hub weights are fp16
    # a fixed length: DeBERTa's relative positions do not trace correctly with a dynamic sequence axis (the output
    # was wrong); every input is padded or cut to SEQ tokens instead
    enc = tok("Buyers bid on Thursday.", "The auction is on Thursday.", return_tensors="pt", padding="max_length",
              max_length=SEQ, truncation=True)
    fp32 = o / "nli_fp32.onnx"
    class Logits(torch.nn.Module):
        def __init__(self, m):
            super().__init__()
            self.m = m

        def forward(self, input_ids, attention_mask):
            return self.m(input_ids=input_ids, attention_mask=attention_mask).logits

    torch.onnx.export(Logits(m), (enc["input_ids"], enc["attention_mask"]), str(fp32), input_names=["input_ids", "attention_mask"],
                      output_names=["logits"], opset_version=17, dynamo=False)
    quantize_dynamic(str(fp32), str(o / "nli_int8.onnx"), weight_type=QuantType.QInt8, op_types_to_quantize=["MatMul", "Gather"], per_channel=True)   # per tensor broke DeBERTa (all "neutral")
    fp32.unlink()
    for extra in o.glob("nli_fp32.onnx*"):
        extra.unlink()
    tok.backend_tokenizer.save(str(o / "nli_tokenizer.json"))
    labels = {int(k): v.lower() for k, v in m.config.id2label.items()}
    (o / "nli_labels.json").write_text(json.dumps({**labels, "seq": SEQ}))
    # the exported model must agree with the original
    import numpy as np
    import onnxruntime as ort
    sess = ort.InferenceSession(str(o / "nli_int8.onnx"))
    for prem, hyp in (("Farmers pay nothing to use Dure, not even the truck.", "The farmer pays nothing to use Dure."),
                      ("Farmers pay nothing to use Dure.", "The farmer's neighbour can sell through his number.")):
        e = tok(prem, hyp, return_tensors="pt", padding="max_length", max_length=SEQ, truncation=True)
        ref = m(**e).logits.softmax(-1)[0].tolist()
        lo = sess.run(["logits"], {"input_ids": e["input_ids"].numpy(), "attention_mask": e["attention_mask"].numpy()})[0][0]
        print("check", [round(x, 3) for x in ref], [round(float(x), 3) for x in np.exp(lo) / np.exp(lo).sum()])
    for f in ("nli_int8.onnx", "nli_tokenizer.json"):
        h = hashlib.sha256((o / f).read_bytes()).hexdigest()
        print(f, (o / f).stat().st_size // 1024, "KB", h)
    print("labels", labels)


if __name__ == "__main__":
    main(*sys.argv[1:])
