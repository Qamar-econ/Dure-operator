#!/usr/bin/env bash
# Dure Small AI v10 on Kaggle (2 x T4): the reader learns to pick Dure's answers (dure/ai/answers.py).
# Attach the v6 run and the v7b run as kernel sources (v7.1 adapter, the best reader so far; v6 reading rows).
#   1. the teacher (Qwen3-8B) writes farmer SMS for each of Dure's 37 answers and for messages no answer covers
#   2. the teacher picks again, blind; only rows where both agree are kept
#   3. picker rows (singles, two questions in one SMS, partly off-topic) + reading rows -> SFT from v7.1
#   4. picks scored on held rows for v7.1 and v10; reading on A + v7; GGUF
set -euo pipefail
KIT="$(cd "$(dirname "$0")/../.." && pwd)"
OUT=/kaggle/working
TEACHER="${TEACHER:-Qwen/Qwen3-8B}"
PER="${PER:-14}"
N_READ="${N_READ:-1200}"
N_READ_OLD="${N_READ_OLD:-3000}"
export PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True
pip install -q fastapi uvicorn pydantic cryptography tzdata numpy reportlab pillow 2>/dev/null || true
pip install -q "transformers>=4.51" peft accelerate bitsandbytes sentencepiece
pip uninstall -y -q torchao 2>/dev/null || true
V6="$(dirname "$(find /kaggle/input -name reader_v6.jsonl | head -1)")"
START="$(dirname "$(find /kaggle/input -path '*best/adapter/adapter_config.json' | head -1)")"
[ -f "$V6/reader_v6.jsonl" ] && [ -f "$START/adapter_config.json" ] || { echo "attach the v6 and v7b runs"; exit 1; }
echo "v6: $V6 | start: $START"
python -c "from huggingface_hub import snapshot_download as s; [s(m) for m in ('$TEACHER', 'unsloth/Llama-3.2-3B-Instruct')]" > /dev/null
cd "$KIT/tools/train"
mkdir -p "$OUT/logs"
stamp() { date; echo "== $*"; }
split2() { half=$(( ($(wc -l < "$1") + 1) / 2 )); head -n "$half" "$1" > "$2"; tail -n +$((half + 1)) "$1" > "$3"; }

stamp "1/4 teacher writes farmer SMS for each answer (both GPUs)"
DURE_PART=0/2 DURE_TEACHER_GPU=0 python -u gen_v10.py msgs "$TEACHER" m0.jsonl "$PER" 10 > "$OUT/logs/1-msgs0.log" 2>&1 &
DURE_PART=1/2 DURE_TEACHER_GPU=1 python -u gen_v10.py msgs "$TEACHER" m1.jsonl "$PER" 11 > "$OUT/logs/1-msgs1.log" 2>&1 ; wait
tail -n 1 "$OUT/logs/1-msgs0.log" "$OUT/logs/1-msgs1.log"
cat m0.jsonl m1.jsonl > msgs_v10.jsonl; cp msgs_v10.jsonl "$OUT/"

stamp "2/4 blind second pick (both GPUs)"
split2 msgs_v10.jsonl c0.jsonl c1.jsonl
DURE_TEACHER_GPU=0 python -u gen_v10.py check "$TEACHER" c0.jsonl k0.jsonl > "$OUT/logs/2-check0.log" 2>&1 &
DURE_TEACHER_GPU=1 python -u gen_v10.py check "$TEACHER" c1.jsonl k1.jsonl > "$OUT/logs/2-check1.log" 2>&1 ; wait
tail -n 1 "$OUT/logs/2-check0.log" "$OUT/logs/2-check1.log"
cat k0.jsonl k1.jsonl > checked_v10.jsonl; cp checked_v10.jsonl "$OUT/"

stamp "3/4 rows and SFT from v7.1"
python -u gen_v10.py rows checked_v10.jsonl pick_train.jsonl pick_held.jsonl 10
cp pick_train.jsonl pick_held.jsonl "$OUT/"
python -u gen_v7.py reading "$N_READ" reading_v7.jsonl
python - "$V6/reader_v6.jsonl" "$N_READ_OLD" <<'PY'
import json, random, sys
r = random.Random(10)
old = [json.loads(l) for l in open(sys.argv[1], encoding="utf-8") if l.strip()]
read = [x for x in old if not x["messages"][0]["content"].startswith("You are Dure, the SMS assistant")]
read = r.sample(read, min(int(sys.argv[2]), len(read)))
new = [json.loads(l) for l in open("reading_v7.jsonl", encoding="utf-8") if l.strip()]
pick = [json.loads(l) for l in open("pick_train.jsonl", encoding="utf-8") if l.strip()]
rows = read + new + pick
r.shuffle(rows)
open("train_v10.jsonl", "w", encoding="utf-8").writelines(json.dumps(x, ensure_ascii=False) + "\n" for x in rows)
print(f"training rows {len(rows)}: old reading {len(read)}, new reading {len(new)}, picks {len(pick)}")
PY
(CUDA_VISIBLE_DEVICES=1 python -u gen_v10.py score "$START" pick_held.jsonl v7.1 2>&1 | grep -E "^v7.1|Error" > "$OUT/logs/3-v71-pick.log") &
CUDA_VISIBLE_DEVICES=0 DURE_INIT_ADAPTER="$START" DURE_LR=1e-4 DURE_ACC=4 DURE_EPOCHS=1.0 DURE_NO_MERGE=1 python -u train_v5_gpu.py train_v10.jsonl "$OUT/v10" 2>&1 | grep --line-buffered -E "step [0-9]*00/|done|Error|error" | tee "$OUT/logs/3-sft.log"
wait
[ -f "$OUT/v10/adapter/adapter_config.json" ] || { echo "SFT failed"; exit 1; }

stamp "4/4 scores, merge and GGUF"
(CUDA_VISIBLE_DEVICES=1 python -u gen_v10.py score "$OUT/v10/adapter" pick_held.jsonl v10 2>&1 | grep -E "^v10|Error" > "$OUT/logs/4-v10-pick.log") &
CUDA_VISIBLE_DEVICES=0 DURE_SETS=test_reader_v4.json,test_reader_v7.json python -u eval_hf.py "$OUT/v10/adapter" v10 2>&1 | grep -E "all fields|Error" | tee "$OUT/logs/4-v10-read.log"
wait
{ echo "v7.1 reading A+v7: 173"; cat "$OUT/logs/3-v71-pick.log" "$OUT/logs/4-v10-pick.log" "$OUT/logs/4-v10-read.log"; } | tee "$OUT/scores.txt"
GG=Llama-Dure-reader-v10-3b
python - "$OUT/v10/adapter" "$OUT/best/merged" <<'PY'
import os, sys, torch
from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer
b = os.environ.get("DURE_BASE", "unsloth/Llama-3.2-3B-Instruct")
m = PeftModel.from_pretrained(AutoModelForCausalLM.from_pretrained(b, torch_dtype=torch.float16), sys.argv[1]).merge_and_unload()
m.save_pretrained(sys.argv[2]); AutoTokenizer.from_pretrained(b).save_pretrained(sys.argv[2]); print("merged", sys.argv[1])
PY
mkdir -p "$OUT/best"; cp -r "$OUT/v10/adapter" "$OUT/best/adapter"
cd "$OUT"
git init -q llama.cpp && git -C llama.cpp fetch -q --depth 1 https://github.com/ggml-org/llama.cpp 4227c9be4268ac844921b90f31595f81236bd317 && git -C llama.cpp checkout -q FETCH_HEAD
pip install -q gguf protobuf mistral-common
python llama.cpp/convert_hf_to_gguf.py best/merged --outtype f16 --outfile f16.gguf
cmake -S llama.cpp -B lb -DGGML_NATIVE=OFF -DLLAMA_CURL=OFF > /dev/null && cmake --build lb --target llama-quantize -j 4 > /dev/null
./lb/bin/llama-quantize f16.gguf "$GG-q4_k_m.gguf" Q4_K_M
sha256sum "$GG-q4_k_m.gguf" | tee "$GG-q4_k_m.gguf.sha256"
rm -rf f16.gguf lb llama.cpp best/merged
stamp "done"; cat "$OUT/scores.txt"
