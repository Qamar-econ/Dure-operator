"""Coffee photo grader v3 (from the hackathon build, Qamar-econ/Dure site/src/assets/grader_v2.js).

CLIP ViT-B/32 image encoder (int8 ONNX, 89 MB) + two small heads trained by us:
kind (green/parchment coffee, not coffee, roasted) and grade (A/B/C, SCA defects a photo can show).
Each photo is read as 6 views (full, mirror, 4 overlapping quarters) and the probabilities averaged.
It asks for another photo when the picture is too dark, too blurry or shows no coffee beans.

The grade is preliminary: the intake check at pickup decides what the farmer is paid.
Runs on the laptop with onnxruntime; the photo never leaves it.
"""
from __future__ import annotations

import io
import json
import threading
from pathlib import Path

HEAD_FILE = Path(__file__).with_name("coffee_grader_head.json")
MODEL_NAME = "clip_vision_int8.onnx"
CLASSES = ["A", "B", "C", "N", "R"]
S = 224
MEAN = [0.48145466, 0.4578275, 0.40821073]
STD = [0.26862954, 0.26130258, 0.27577711]
CONFIG = dict(nThr=0.5, darkLuma=25, blurLap=6)
MAX_BYTES = 8 * 1024 * 1024          # bigger uploads are refused before decoding
MAX_PIXELS = 40_000_000              # decompression-bomb guard


def rects(w: int, h: int):
    cw, ch = w // 2 + w // 8, h // 2 + h // 8
    ox, oy = w // 2 - w // 8, h // 2 - h // 8
    return [(0, 0, w, h, False), (0, 0, w, h, True), (0, 0, cw, ch, False), (ox, 0, cw, ch, False),
            (0, oy, cw, ch, False), (ox, oy, cw, ch, False)]


class PhotoGrader:
    def __init__(self, model_path: str, expected_sha256: str, threads: int = 2):
        self.available, self.error, self._sess = False, "", None
        self._lock = threading.Lock()
        p = Path(model_path) if model_path else None
        if not p or not p.exists():
            self.error = "photo model file not found"
            return
        from ..security import sha256_file
        if not expected_sha256 or sha256_file(str(p)).lower() != expected_sha256.lower():
            self.error = "photo model fingerprint does not match; not loaded"
            return
        try:
            import numpy as np  # noqa: F401
            import onnxruntime as ort
            from PIL import Image  # noqa: F401
            o = ort.SessionOptions()
            o.intra_op_num_threads = threads
            self._sess = ort.InferenceSession(str(p), o, providers=["CPUExecutionProvider"])
            h = json.loads(HEAD_FILE.read_text(encoding="utf-8"))
            assert h["classes"] == CLASSES
            self._kind, self._grade = h["kind"], h["grade"]
            self.available = True
        except Exception as e:
            self.error = f"photo grader unavailable: {e}"

    # --- image handling -------------------------------------------------------------------
    @staticmethod
    def open_image(data: bytes):
        """Decode an uploaded or received photo safely (size limits, JPEG/PNG/WebP only)."""
        from PIL import Image, ImageOps
        if not data or len(data) > MAX_BYTES:
            raise ValueError("photo is empty or larger than 8 MB")
        Image.MAX_IMAGE_PIXELS = MAX_PIXELS
        im = Image.open(io.BytesIO(data))
        if im.format not in ("JPEG", "PNG", "WEBP"):
            raise ValueError("photo must be JPEG, PNG or WebP")
        im.load()
        im = ImageOps.exif_transpose(im)        # phone photos: honour the camera rotation
        return im.convert("RGB")

    def _views(self, im):
        import numpy as np
        from PIL import Image, ImageOps
        out = []
        for x, y, sw, sh, flip in rects(*im.size):
            side = min(sw, sh)
            x0, y0 = x + (sw - side) // 2, y + (sh - side) // 2
            v = im.crop((x0, y0, x0 + side, y0 + side)).resize((S, S), Image.LANCZOS)
            if flip:
                v = ImageOps.mirror(v)
            out.append(np.asarray(v, dtype=np.uint8))
        return out

    @staticmethod
    def _stats(d):
        L = d[..., 0] * .299 + d[..., 1] * .587 + d[..., 2] * .114
        lap = L[:-2, 1:-1] + L[2:, 1:-1] + L[1:-1, :-2] + L[1:-1, 2:] - 4 * L[1:-1, 1:-1]
        return float(L.mean()), float(lap.std())

    @staticmethod
    def _soft(H, e):
        import numpy as np
        z = np.asarray(H["W"], np.float64) @ e + np.asarray(H["b"], np.float64)
        z = np.exp(z - z.max())
        return z / z.sum()

    def grade_bytes(self, data: bytes) -> dict:
        import hashlib
        key = hashlib.sha256(data).hexdigest()
        cache = self.__dict__.setdefault("_cache", {})
        if key not in cache:                    # the same photo sent twice is graded once
            if len(cache) > 64:
                cache.pop(next(iter(cache)))
            cache[key] = self.grade(self.open_image(data))
        return dict(cache[key])

    def grade(self, im) -> dict:
        import numpy as np
        if not self.available:
            return {"kind": "unavailable", "grade": None, "reason": self.error, "probs": {}}
        V = self._views(im)
        luma, lap = self._stats(V[0])
        x = np.stack(V).astype(np.float32).transpose(0, 3, 1, 2) / 255.0
        x = (x - np.array(MEAN, np.float32)[None, :, None, None]) / np.array(STD, np.float32)[None, :, None, None]
        with self._lock:
            E = self._sess.run(["image_embeds"], {"pixel_values": x})[0].astype(np.float64)
        acc = np.zeros(5)
        for e in E:
            e = e / max(np.linalg.norm(e), 1e-12)
            k, g = self._soft(self._kind, e), self._soft(self._grade, e)
            acc += np.array([k[0] * g[0], k[0] * g[1], k[0] * g[2], k[1], k[2]]) / len(E)
        P = {c: round(float(v), 3) for c, v in zip(CLASSES, acc)}
        if luma < CONFIG["darkLuma"]:
            return {"kind": "retake", "grade": None, "reason": "too dark", "probs": P}
        if lap < CONFIG["blurLap"]:
            return {"kind": "retake", "grade": None, "reason": "too blurry", "probs": P}
        best = CLASSES[int(np.argmax(acc))]
        if best == "N":
            if P["N"] >= CONFIG["nThr"]:
                return {"kind": "retake", "grade": None, "reason": "no coffee beans recognised", "probs": P}
            best = max(["A", "B", "C", "R"], key=lambda c: P[c])
        if best == "R":
            return {"kind": "roasted", "grade": None, "reason": "roasted beans: grading is for green/parchment coffee", "probs": P}
        return {"kind": "graded", "grade": best, "reason": f"grade {best}", "probs": P, "conf": P[best]}
