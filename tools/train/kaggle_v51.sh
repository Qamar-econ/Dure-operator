#!/usr/bin/env bash
# Dure Small AI v5.1 on Kaggle (GPU T4, Internet on). Inputs: this kit (code) and the v5 notebook's output
# (reader_v5.jsonl with the phrase rows, and v5/adapter for the side-by-side score).
# Steps: teacher rewrites reading rows in farmers' words -> QLoRA on base -> score v5 and v5.1 on GPU -> merge -> GGUF.
set -euo pipefail
KIT="$(cd "$(dirname "$0")/../.." && pwd)"
OUT=/kaggle/working
N_PARA="${N_PARA:-2400}"
pip install -q fastapi uvicorn pydantic cryptography tzdata numpy 2>/dev/null || true
pip install -q "transformers>=4.46" peft accelerate bitsandbytes sentencepiece
pip uninstall -y -q torchao 2>/dev/null || true
V5DATA="$(find /kaggle/input -name reader_v5.jsonl | head -1 || true)"
V5AD="$(find /kaggle/input -type d -path '*v5/adapter' | head -1 || true)"
[ -n "$V5DATA" ] || { echo "no reader_v5.jsonl in /kaggle/input"; exit 1; }
echo "v5 data: $V5DATA ($(wc -l < "$V5DATA") rows); v5 adapter: ${V5AD:-none}"
cd "$KIT/tools/train"
echo "== 1/5 teacher rewrites reading rows in farmers' words"
python gen_paraphrase_v51.py Qwen/Qwen2.5-7B-Instruct "$V5DATA" "$N_PARA" 2>&1 | tail -n 5 | tee "$OUT/1-paraphrase.log"
head -n 20 paraphrase_v51.jsonl > "$OUT/paraphrase_sample.jsonl"; cp paraphrase_v51.jsonl "$OUT/"
python - "$V5DATA" <<'PY'
import json, random, sys
rows = [l for l in open(sys.argv[1], encoding="utf-8") if l.strip()] + [l for l in open("paraphrase_v51.jsonl", encoding="utf-8") if l.strip()]
held = set()
for f in ("test_reader_v4.json", "test_reader_v4b.json", "test_reader_v4c.json", "test_reader_v5.json", "test_reader_cov.json", "test_field.json"):
    try: held |= {t.lower().strip() for _, t, _ in json.load(open(f, encoding="utf-8"))}
    except FileNotFoundError: pass
rows = [r for r in rows if json.loads(r)["messages"][1]["content"].split("\n", 1)[-1].lower().strip() not in held]
random.Random(51).shuffle(rows)
open("reader_v51.jsonl", "w", encoding="utf-8").writelines(r if r.endswith("\n") else r + "\n" for r in rows)
print("training rows", len(rows))
PY
echo "== 2/5 QLoRA on Llama 3.2 3B"
python train_v5_gpu.py reader_v51.jsonl "$OUT/v51" 2>&1 | grep -E "step [0-9]*0/|done|Error|error" | tee "$OUT/2-train.log"
echo "== 3/5 score v5 and v5.1 on the GPU, same prompt and rules as the app"
[ -n "$V5AD" ] && python eval_hf.py "$V5AD" v5 2>&1 | grep -E "all fields|total" | tee "$OUT/3-eval.log"
python eval_hf.py "$OUT/v51/adapter" v51 2>&1 | grep -E "all fields|total" | tee -a "$OUT/3-eval.log"
echo "== 4/5 GGUF Q4_K_M"
cd "$OUT"
git init -q llama.cpp && git -C llama.cpp fetch -q --depth 1 https://github.com/ggml-org/llama.cpp 4227c9be4268ac844921b90f31595f81236bd317 && git -C llama.cpp checkout -q FETCH_HEAD
pip install -q gguf protobuf mistral-common
python llama.cpp/convert_hf_to_gguf.py v51/merged --outtype f16 --outfile v51-f16.gguf
cmake -S llama.cpp -B lb -DGGML_NATIVE=OFF -DLLAMA_CURL=OFF > /dev/null && cmake --build lb --target llama-quantize -j 4 > /dev/null
./lb/bin/llama-quantize v51-f16.gguf dure-reader-v51-3b-q4_k_m.gguf Q4_K_M
sha256sum dure-reader-v51-3b-q4_k_m.gguf | tee dure-reader-v51-3b-q4_k_m.gguf.sha256
rm -rf v51-f16.gguf lb llama.cpp v51/merged
echo "== 5/5 done"; ls -la "$OUT"; cat "$OUT/3-eval.log"
