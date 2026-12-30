"""Model packs: upgrade Dure's AI without reinstalling the program.

A pack is a .durepack file (a zip) with:
  manifest.json   {"pack": "models-2026.11.1", "created": ..., "min_app": "0.2.0",
                   "models": [{"role": "reader"|"photo"|"small_ai"|"verifier"|"verifier_tokenizer"|"verifier_labels",
                               "file": "...", "sha256": "...", "bytes": n}],
                   "checks": {"reader": [{"expect": "none", "msg": "...", "label": {...}}], "reader_min": 0.8,
                              "photo": [{"file": "sample_A.jpg", "grade": "A"}],
                              "small_ai": [["ctx", "message", {"act": ..., "kg": ...}]], "small_ai_min": 0.85},
                   "notes": "what changed, scores"}
  <model files>   named in the manifest
Installing a pack: choose the file on Settings > AI (or copy it into the models folder). Dure then
  1. checks every file's SHA-256 against the manifest,
  2. unpacks into its own folder and runs the pack's checks with the new models (SMS readings must reach
     reader_min; photos must get their expected grades), and only then
  3. switches to the new models. The previous pack stays on disk, so going back is one click.
There is no secret key: anyone can read a pack, check it and build their own (tools/make_pack.py). To know that
a pack is the one Dure published, compare its SHA-256 with the one on the release page (SHA256SUMS.txt).
"""
from __future__ import annotations

import hashlib
import json
import shutil
import zipfile
from pathlib import Path

MAX_PACK = 4 * 1024 ** 3


class PackError(Exception):
    pass


ROLES = ("reader", "photo", "small_ai", "verifier", "verifier_tokenizer", "verifier_labels")

def read_manifest(path: Path) -> dict:
    if path.stat().st_size > MAX_PACK:
        raise PackError("pack too large")
    with zipfile.ZipFile(path) as z:
        try:
            man = z.read("manifest.json")
        except KeyError:
            raise PackError("not a Dure model pack (no manifest)")
        try:
            m = json.loads(man)
            pack, models = m["pack"], m["models"]
        except (ValueError, KeyError, TypeError):
            raise PackError("not a Dure model pack (unreadable manifest)")
        if not isinstance(pack, str) or not pack.replace("-", "").replace(".", "").isalnum():
            raise PackError("bad pack name")
        if not isinstance(models, list) or not models:
            raise PackError("the pack lists no models")
        names = set(z.namelist())
        for f in models:
            if f.get("role") not in ROLES or len(str(f.get("sha256", ""))) != 64:
                raise PackError(f"every model needs a role and a SHA-256: {f.get('file')}")
            if f["file"] not in names or "/" in f["file"] or "\\" in f["file"] or f["file"].startswith("."):
                raise PackError(f"pack file missing or unsafe name: {f['file']}")
        return m


def unpack(path: Path, models_dir: Path) -> tuple[dict, Path]:
    """Verify and unpack into models_dir/<pack>/. Returns (manifest, folder)."""
    m = read_manifest(path)
    pack = m["pack"]
    if not pack.replace("-", "").replace(".", "").isalnum():
        raise PackError("bad pack name")
    dest = models_dir / pack
    tmp = models_dir / (pack + ".partial")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    with zipfile.ZipFile(path) as z:
        for f in m["models"] + [{"file": c["file"]} for c in m.get("checks", {}).get("photo", [])]:
            h = hashlib.sha256()
            with z.open(f["file"]) as src, open(tmp / f["file"], "wb") as out:
                for chunk in iter(lambda: src.read(1 << 20), b""):
                    h.update(chunk)
                    out.write(chunk)
            if "sha256" in f and h.hexdigest() != f["sha256"]:
                shutil.rmtree(tmp, ignore_errors=True)
                raise PackError(f"{f['file']} does not match its fingerprint in the manifest")
        (tmp / "manifest.json").write_bytes(z.read("manifest.json"))
    shutil.rmtree(dest, ignore_errors=True)
    tmp.rename(dest)
    return m, dest


def self_test(m: dict, folder: Path) -> dict:
    """Run the pack's own checks with its models. Returns {"ok", "reader", "photo"}."""
    from . import coffee_rules as cr
    out = {"ok": True}
    files = {f["role"]: f for f in m["models"]}
    if "reader" in files and m.get("checks", {}).get("reader"):
        from .coffee_reader import CoffeeModel
        cm = CoffeeModel(str(folder / files["reader"]["file"]), files["reader"]["sha256"])
        if not cm.available:
            return {"ok": False, "error": "reader model did not load: " + cm.llm.error}
        cases = m["checks"]["reader"]
        good = 0
        for c in cases:
            e = c["expect"] if c["expect"] in ("kg", "ask", "decide") else None
            r = cr.reading(cr.parse(c["msg"], e), e)
            h = cr.route_v2(r, cm.read(c["msg"], c["expect"]) if not r["_sure"] else None)
            lab = c["label"]
            good += all((h.get(k) == v) if k not in ("kg", "ask") else
                        (v is None and h.get(k) is None) or (v is not None and h.get(k) is not None and abs(v - h[k]) < 1e-6)
                        for k, v in lab.items() if not (lab["lang"] == "unknown" and k != "lang"))
        out["reader"] = {"correct": good, "of": len(cases)}
        out["ok"] &= good / max(1, len(cases)) >= m["checks"].get("reader_min", 0.8)
    if "small_ai" in files and m.get("checks", {}).get("small_ai"):
        from .llm import LocalLLM
        from .understand import Understander
        llm = LocalLLM(str(folder / files["small_ai"]["file"]), n_ctx=2048, max_tokens=48,
                       expected_sha256=files["small_ai"]["sha256"])
        if not llm.available:
            return {"ok": False, "error": "Small AI model did not load: " + llm.error}
        u, good, cases = Understander(llm), 0, m["checks"]["small_ai"]
        for ctx, text, exp in cases:
            got = u.read(text, ctx)
            good += all(_same(got.get(k), v) for k, v in exp.items() if k != "lang")
        out["small_ai"] = {"correct": good, "of": len(cases)}
        out["ok"] &= good / max(1, len(cases)) >= m["checks"].get("small_ai_min", 0.85)
    if "photo" in files and m.get("checks", {}).get("photo"):
        from .photo_grader import PhotoGrader
        g = PhotoGrader(str(folder / files["photo"]["file"]), files["photo"]["sha256"])
        if not g.available:
            return {"ok": False, "error": "photo model did not load: " + g.error}
        res = [(c["grade"], g.grade_bytes((folder / c["file"]).read_bytes()).get("grade")) for c in m["checks"]["photo"]]
        out["photo"] = {"correct": sum(a == b for a, b in res), "of": len(res)}
        out["ok"] &= all(a == b for a, b in res)
    return out


def _same(a, b) -> bool:
    try:
        return abs(float(a) - float(b)) < 1e-6
    except (TypeError, ValueError):
        return str(a) == str(b)


def installed(*dirs: Path) -> list[dict]:
    """Unpacked packs with a readable manifest, newest first (each model is checked against its SHA-256 when it loads)."""
    out, seen = [], set()
    for models_dir in dirs:
        if not models_dir or not Path(models_dir).is_dir():
            continue
        for d in sorted(Path(models_dir).glob("*/manifest.json")):
            try:
                m = json.loads(d.read_bytes())
            except (OSError, ValueError, KeyError, PackError):
                continue
            if m["pack"] in seen:
                continue
            seen.add(m["pack"])
            out.append({"pack": m["pack"], "created": m.get("created", ""), "notes": m.get("notes", ""),
                        "folder": str(d.parent), "models": m["models"],
                        "bundled": "Program" in str(d.parent) or "_internal" in str(d.parent)})
    return sorted(out, key=lambda p: p["created"], reverse=True)


def choose(packs: list[dict], role: str, wanted: str = "") -> tuple[str, str, str]:
    """(path, sha256, pack name) of the model for a role: the chosen pack if it has one, else the newest pack."""
    order = [p for p in packs if p["pack"] == wanted] + [p for p in packs if p["pack"] != wanted]
    for p in order:
        for f in p["models"]:
            if f["role"] == role and (Path(p["folder"]) / f["file"]).is_file():
                return str(Path(p["folder"]) / f["file"]), f["sha256"], p["pack"]
    return "", "", ""


def found_files(models_dir: Path) -> list[dict]:
    """Pack files waiting in the models folder to be installed."""
    out = []
    for f in sorted(Path(models_dir).glob("*.durepack")):
        try:
            m = read_manifest(f)
            out.append({"file": f.name, "pack": m["pack"], "created": m.get("created"), "notes": m.get("notes", ""),
                        "mb": round(f.stat().st_size / 1e6), "ok": True})
        except (PackError, OSError, ValueError, KeyError, zipfile.BadZipFile) as e:
            out.append({"file": f.name, "ok": False, "error": str(e)[:160]})
    return out
