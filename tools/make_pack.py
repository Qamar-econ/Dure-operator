"""Build a Dure model pack (.durepack). No key is needed: a pack is a zip with a manifest and the model files.

  python tools/make_pack.py models-2026.11.2 OUT.durepack \
      --reader dure-coffee-reader-v3-q8_0.gguf --photo clip_vision_int8.onnx --notes "what changed"

The pack carries its own checks: 16 held-out farmer texts and 4 buyer texts the reader must read correctly
(at least reader_min), and the three sample photos with their grades. Dure runs them before switching.
"""
import argparse, hashlib, json, os, sys, zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ap = argparse.ArgumentParser()
ap.add_argument("pack"); ap.add_argument("out")
ap.add_argument("--reader"); ap.add_argument("--photo"); ap.add_argument("--small-ai"); ap.add_argument("--notes", default="")
ap.add_argument("--verifier", help="folder from tools/export_nli.py (nli_int8.onnx, nli_tokenizer.json, nli_labels.json)")
ap.add_argument("--reader-min", type=float, default=0.75); ap.add_argument("--min-app", default="0.2.0")
a = ap.parse_args()


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


models = []
if a.reader:
    models.append({"role": "reader", "file": Path(a.reader).name, "sha256": sha(a.reader), "bytes": os.path.getsize(a.reader), "src": a.reader})
if a.small_ai:
    models.append({"role": "small_ai", "file": Path(a.small_ai).name, "sha256": sha(a.small_ai), "bytes": os.path.getsize(a.small_ai), "src": a.small_ai})
if a.photo:
    models.append({"role": "photo", "file": Path(a.photo).name, "sha256": sha(a.photo), "bytes": os.path.getsize(a.photo), "src": a.photo})
if a.verifier:
    for role, f in (("verifier", "nli_int8.onnx"), ("verifier_tokenizer", "nli_tokenizer.json"), ("verifier_labels", "nli_labels.json")):
        src = str(Path(a.verifier) / f)
        models.append({"role": role, "file": f, "sha256": sha(src), "bytes": os.path.getsize(src), "src": src})
checks = {"reader_min": a.reader_min}
if a.reader:
    checks["reader"] = json.loads((ROOT / "tools" / "pack_checks.json").read_text())
if a.small_ai:                                   # the fresh test messages, never used in training
    checks["small_ai"] = json.loads((ROOT / "tools" / "train" / "test_reader_v4c.json").read_text())
    checks["small_ai_min"] = 0.85
if a.photo:
    checks["photo"] = [{"file": f"sample_{g}.jpg", "grade": g, "sha256": sha(ROOT / "dure" / "ai" / "samples" / f"sample_{g}.jpg")} for g in "ABC"]
man = {"pack": a.pack, "created": datetime.now(timezone.utc).isoformat(timespec="seconds"), "min_app": a.min_app,
       "models": [{k: v for k, v in m.items() if k != "src"} for m in models], "checks": checks, "notes": a.notes}
body = json.dumps(man, indent=1).encode()
with zipfile.ZipFile(a.out, "w", zipfile.ZIP_STORED) as z:
    z.writestr("manifest.json", body)
    for m in models:
        z.write(m["src"], m["file"])
    for c in checks.get("photo", []):
        z.write(ROOT / "dure" / "ai" / "samples" / c["file"], c["file"])
print("wrote", a.out, os.path.getsize(a.out) // 1_000_000, "MB")
