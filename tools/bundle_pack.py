"""Build step: verify a signed model pack and unpack it into the program's models folder.

  python tools/bundle_pack.py dure-models-2026.11.1.durepack dist/Dure/models [--sha256 HEX] [--no-self-test]

The pack's Ed25519 signature and every file's SHA-256 are checked (dure.ai.packs.unpack), then the models are run
on the pack's own checks. Any failure stops the build, so an installer never ships a model that was not verified.
"""
import argparse, hashlib, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dure.ai import packs  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("pack"); ap.add_argument("dest")
ap.add_argument("--sha256", default="")
ap.add_argument("--no-self-test", action="store_true")
a = ap.parse_args()
if a.sha256:
    h = hashlib.sha256()
    with open(a.pack, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    if h.hexdigest() != a.sha256.lower():
        sys.exit(f"pack fingerprint {h.hexdigest()} is not the expected {a.sha256}")
dest = Path(a.dest)
dest.mkdir(parents=True, exist_ok=True)
m, folder = packs.unpack(Path(a.pack), dest)
print("unpacked", m["pack"], "to", folder)
if not a.no_self_test:
    r = packs.self_test(m, folder)
    print("self-test", r)
    if not r.get("ok"):
        sys.exit("the models failed their checks")
