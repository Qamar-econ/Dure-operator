#!/usr/bin/env bash
# Dure Small AI v6 on Kaggle (GPU T4, Internet on): read + phrase + converse (grounded answers) in one LoRA.
# Input: the v5 notebook's output (reader_v5.jsonl) attached as a kernel source.
# Steps: grounded-answer prompts from the simulation -> teacher answers, Dure's check filters them -> paraphrased
# reading rows (as in v5.1) -> QLoRA on Llama 3.2 3B -> score reading and grounded answers -> merge -> GGUF Q4_K_M.
set -euo pipefail
KIT="$(cd "$(dirname "$0")/../.." && pwd)"
OUT=/kaggle/working
N_CONV="${N_CONV:-1800}"
N_HELD="${N_HELD:-200}"
N_PARA="${N_PARA:-1600}"
TEACHER="${TEACHER:-Qwen/Qwen3-8B}"
pip install -q fastapi uvicorn pydantic cryptography tzdata numpy reportlab pillow 2>/dev/null || true
pip install -q "transformers>=4.51" peft accelerate bitsandbytes sentencepiece
pip uninstall -y -q torchao 2>/dev/null || true
V5DATA="$(find /kaggle/input -name reader_v5.jsonl | head -1 || true)"
[ -n "$V5DATA" ] || { echo "no reader_v5.jsonl in /kaggle/input"; exit 1; }
echo "v5 data: $V5DATA ($(wc -l < "$V5DATA") rows)"
cd "$KIT/tools/train"

date; echo "== 1/7 grounded-answer prompts from the simulation (CPU)"
python gen_converse.py prompts "$N_CONV" converse_prompts.jsonl 2>&1 | tail -n 3 | tee "$OUT/1-prompts.log"
tail -n "$N_HELD" converse_prompts.jsonl > converse_held.jsonl
head -n -"$N_HELD" converse_prompts.jsonl > converse_train_prompts.jsonl
cp converse_held.jsonl "$OUT/"

date; echo "== 2/7 teacher answers ($TEACHER), Dure's check keeps the good ones"
# a finished teacher file from an earlier run, attached as input, is reused (resume)
PREV="$(find /kaggle/input -name converse_v6.jsonl | head -1 || true)"
if [ -n "$PREV" ]; then cp "$PREV" converse_v6.jsonl; echo "reusing $PREV ($(wc -l < converse_v6.jsonl) rows)" | tee "$OUT/2-teach.log"
else python -u gen_converse.py teach "$TEACHER" converse_train_prompts.jsonl converse_v6.jsonl 2>&1 | grep --line-buffered -E "kept|Error|error" | tee "$OUT/2-teach.log"; fi
cp converse_v6.jsonl "$OUT/"; head -n 30 converse_v6.jsonl > "$OUT/converse_sample.jsonl"

date; echo "== 3/7 reading rows in farmers' words (as v5.1)"
PREVP="$(find /kaggle/input -name paraphrase_v51.jsonl | head -1 || true)"
if [ -n "$PREVP" ]; then cp "$PREVP" paraphrase_v51.jsonl; echo "reusing $PREVP" | tee "$OUT/3-paraphrase.log"
else python -u gen_paraphrase_v51.py Qwen/Qwen2.5-7B-Instruct "$V5DATA" "$N_PARA" 2>&1 | grep --line-buffered -vE "^\s*$" | tee "$OUT/3-paraphrase.log"; fi
cp paraphrase_v51.jsonl "$OUT/" 2>/dev/null || true

date; echo "== 4/7 training data"
python - "$V5DATA" <<'PY'
import json, random, sys
read = [l for l in open(sys.argv[1], encoding="utf-8") if l.strip()]
para = [l for l in open("paraphrase_v51.jsonl", encoding="utf-8") if l.strip()]
conv = [json.dumps({"messages": json.loads(l)["messages"]}, ensure_ascii=False) + "\n"
        for l in open("converse_v6.jsonl", encoding="utf-8") if l.strip()]
held = set()
for f in ("test_reader_v4.json", "test_reader_v4b.json", "test_reader_v4c.json", "test_reader_v5.json", "test_reader_cov.json", "test_field.json"):
    try: held |= {t.lower().strip() for _, t, _ in json.load(open(f, encoding="utf-8"))}
    except FileNotFoundError: pass
rows = [r for r in read + para if json.loads(r)["messages"][1]["content"].split("\n", 1)[-1].lower().strip() not in held]
rows += conv
random.Random(6).shuffle(rows)
open("reader_v6.jsonl", "w", encoding="utf-8").writelines(r if r.endswith("\n") else r + "\n" for r in rows)
print(f"training rows {len(rows)}: reading/phrase {len(rows) - len(conv)}, grounded answers {len(conv)}")
PY
cp reader_v6.jsonl "$OUT/" 2>/dev/null || true

date; echo "== 5/7 QLoRA on Llama 3.2 3B"
DURE_ACC=4 python -u train_v5_gpu.py reader_v6.jsonl "$OUT/v6" 2>&1 | grep --line-buffered -E "step [0-9]*00/|done|Error|error" | tee "$OUT/5-train.log"

date; echo "== 6/7 score: reading (same as the app) and grounded answers on held-out prompts"
# scoring never stops the run: the GGUF is built either way, and a failed score shows in the log
(python eval_hf.py "$OUT/v6/adapter" v6 2>&1 | grep -E "all fields|total|Error" | tee "$OUT/6-eval.log") || true
(python gen_converse.py score "$OUT/v6/adapter" converse_held.jsonl v6 2>&1 | grep -E "^v6|Error" | tee -a "$OUT/6-eval.log") || true
(python gen_converse.py score none converse_held.jsonl base 2>&1 | grep -E "^base|Error" | tee -a "$OUT/6-eval.log") || true
cp score_*.json eval_*.json "$OUT/" 2>/dev/null || true

date; echo "== 7/7 GGUF Q4_K_M"
cd "$OUT"
git init -q llama.cpp && git -C llama.cpp fetch -q --depth 1 https://github.com/ggml-org/llama.cpp 4227c9be4268ac844921b90f31595f81236bd317 && git -C llama.cpp checkout -q FETCH_HEAD
pip install -q gguf protobuf mistral-common
python llama.cpp/convert_hf_to_gguf.py v6/merged --outtype f16 --outfile v6-f16.gguf
cmake -S llama.cpp -B lb -DGGML_NATIVE=OFF -DLLAMA_CURL=OFF > /dev/null && cmake --build lb --target llama-quantize -j 4 > /dev/null
./lb/bin/llama-quantize v6-f16.gguf Llama-Dure-reader-v6-3b-q4_k_m.gguf Q4_K_M
sha256sum Llama-Dure-reader-v6-3b-q4_k_m.gguf | tee Llama-Dure-reader-v6-3b-q4_k_m.gguf.sha256
rm -rf v6-f16.gguf lb llama.cpp v6/merged
echo "== done"; ls -la "$OUT"; cat "$OUT/6-eval.log"
