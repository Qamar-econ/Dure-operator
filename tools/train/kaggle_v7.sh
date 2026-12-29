#!/usr/bin/env bash
# Dure Small AI v7 on Kaggle (2 x T4, Internet on), continuing from v6 (attach the v6 run as a kernel source).
#   1 judge v6's grounded-answer data (GPU 0)  |  targeted prompts -> teacher -> check -> judge (GPU 1), in parallel
#   2 reading rows for the patterns v6 misread
#   3 SFT from v6's adapter (GPU 0)  |  v6 baselines on the judged score and the new reading set (GPU 1), in parallel
#   4 v7-SFT answers its own fresh prompts (k samples + greedy) -> judge -> chosen/rejected pairs
#   5 DPO from v7-SFT -> merged model
#   6 scores: reading (all sets), judged grounded answers on v6's held-out prompts -> GGUF Q4_K_M
set -euo pipefail
KIT="$(cd "$(dirname "$0")/../.." && pwd)"
OUT=/kaggle/working
TEACHER="${TEACHER:-Qwen/Qwen3-8B}"
N_HARD="${N_HARD:-900}"
N_READ="${N_READ:-1200}"
N_READ_OLD="${N_READ_OLD:-4000}"
N_PAIRP="${N_PAIRP:-520}"
pip install -q fastapi uvicorn pydantic cryptography tzdata numpy reportlab pillow 2>/dev/null || true
pip install -q "transformers>=4.51" peft accelerate bitsandbytes sentencepiece
pip uninstall -y -q torchao 2>/dev/null || true
V6="$(dirname "$(find /kaggle/input -name converse_v6.jsonl | head -1)")"
[ -f "$V6/converse_v6.jsonl" ] && [ -d "$V6/v6/adapter" ] || { echo "attach the v6 run (converse_v6.jsonl, v6/adapter)"; exit 1; }
echo "v6 run: $V6"; ls "$V6"
# one download before two processes load the teacher at once
python -c "from huggingface_hub import snapshot_download as s; s('$TEACHER'); s('unsloth/Llama-3.2-3B-Instruct')" > /dev/null
cd "$KIT/tools/train"
mkdir -p "$OUT/logs"
stamp() { date; echo "== $*"; }

stamp "1/6 judge v6 data (GPU 0) | targeted prompts + teacher (GPU 1)"
python -u gen_v7.py hard "$N_HARD" hard_prompts.jsonl 2>&1 | tail -n 2
python -u gen_v7.py hard "$N_PAIRP" pair_prompts.jsonl 808 2>&1 | tail -n 2
(CUDA_VISIBLE_DEVICES=1 python -u gen_v7.py teach "$TEACHER" hard_prompts.jsonl hard_v7.jsonl > "$OUT/logs/1b-teach.log" 2>&1; echo "teach exit $?" >> "$OUT/logs/1b-teach.log") &
CUDA_VISIBLE_DEVICES=0 python -u gen_v7.py judge "$TEACHER" "$V6/converse_v6.jsonl" converse_judged.jsonl 2>&1 | grep --line-buffered -E "judge|Error" | tee "$OUT/logs/1a-judge.log"
wait
grep -E "kept|Error|exit" "$OUT/logs/1b-teach.log" | tail -n 3 || true
cp converse_judged.jsonl converse_judged.jsonl.rejected hard_v7.jsonl "$OUT/" 2>/dev/null || true

stamp "2/6 reading rows"
python -u gen_v7.py reading "$N_READ" reading_v7.jsonl

stamp "3/6 SFT from v6 (GPU 0) | v6 baselines (GPU 1)"
python - "$V6/reader_v6.jsonl" "$N_READ_OLD" <<'PY'
import json, random, sys
sys.path.insert(0, "../..")
from dure.ai import converse
r = random.Random(7)
old = [json.loads(l) for l in open(sys.argv[1], encoding="utf-8") if l.strip()]
read = [x for x in old if not x["messages"][0]["content"].startswith("You are Dure, the SMS assistant")]
read = r.sample(read, min(int(sys.argv[2]), len(read)))
conv = [json.loads(l) for f in ("converse_judged.jsonl", "hard_v7.jsonl") for l in open(f, encoding="utf-8") if l.strip()]
for x in conv:                                   # the answer prompt now has rule 5 (false premises, no made-up rules)
    x["messages"][0]["content"] = converse.SYSTEM
    x.pop("kind", None)
new = [json.loads(l) for l in open("reading_v7.jsonl", encoding="utf-8") if l.strip()]
rows = read + new + conv
r.shuffle(rows)
open("train_v7.jsonl", "w", encoding="utf-8").writelines(json.dumps(x, ensure_ascii=False) + "\n" for x in rows)
print(f"training rows {len(rows)}: old reading {len(read)}, new reading {len(new)}, grounded answers {len(conv)}")
PY
cp "$V6/converse_held.jsonl" held.jsonl
(CUDA_VISIBLE_DEVICES=1 bash -c "DURE_SETS=test_reader_v7.json python -u eval_hf.py '$V6/v6/adapter' v6 2>&1 | grep -E 'all fields|total|Error'; python -u gen_v7.py jscore '$TEACHER' '$V6/v6/adapter' held.jsonl v6 2>&1 | grep -E '^v6|Error'" > "$OUT/logs/3b-v6-baseline.log" 2>&1) &
CUDA_VISIBLE_DEVICES=0 DURE_INIT_ADAPTER="$V6/v6/adapter" DURE_LR=1e-4 DURE_ACC=4 DURE_NO_MERGE=1 python -u train_v5_gpu.py train_v7.jsonl "$OUT/v7sft" 2>&1 | grep --line-buffered -E "step [0-9]*00/|done|Error|error" | tee "$OUT/logs/3a-sft.log"
wait
cat "$OUT/logs/3b-v6-baseline.log"

stamp "4/6 v7-SFT answers fresh prompts, the teacher judges them -> pairs"
CUDA_VISIBLE_DEVICES=0 python -u gen_v7.py sample "$OUT/v7sft/adapter" pair_prompts.jsonl cands.jsonl 3 2>&1 | grep --line-buffered -E "sample: [0-9]*0/|Error" | tee "$OUT/logs/4a-sample.log"
CUDA_VISIBLE_DEVICES=0 python -u gen_v7.py pairs "$TEACHER" cands.jsonl pairs_v7.jsonl 2>&1 | grep --line-buffered -E "pairs|Error" | tee "$OUT/logs/4b-pairs.log"
cp cands.jsonl pairs_v7.jsonl "$OUT/"

stamp "5/6 DPO"
CUDA_VISIBLE_DEVICES=0 python -u dpo_v7.py "$OUT/v7sft/adapter" pairs_v7.jsonl "$OUT/v7" 2>&1 | grep --line-buffered -E "pairs|dpo step|done|Error|error" | tee "$OUT/logs/5-dpo.log"

stamp "6/6 scores and GGUF"
(CUDA_VISIBLE_DEVICES=0 python -u eval_hf.py "$OUT/v7/adapter" v7 2>&1 | grep -E "all fields|total|Error" | tee "$OUT/logs/6a-read.log") || true
(CUDA_VISIBLE_DEVICES=0 python -u gen_v7.py jscore "$TEACHER" "$OUT/v7sft/adapter" held.jsonl v7sft 2>&1 | grep -E "^v7sft|Error" | tee "$OUT/logs/6b-judged.log") || true
(CUDA_VISIBLE_DEVICES=0 python -u gen_v7.py jscore "$TEACHER" "$OUT/v7/adapter" held.jsonl v7 2>&1 | grep -E "^v7|Error" | tee -a "$OUT/logs/6b-judged.log") || true
cp jscore_*.json eval_*.json "$OUT/" 2>/dev/null || true
cd "$OUT"
git init -q llama.cpp && git -C llama.cpp fetch -q --depth 1 https://github.com/ggml-org/llama.cpp 4227c9be4268ac844921b90f31595f81236bd317 && git -C llama.cpp checkout -q FETCH_HEAD
pip install -q gguf protobuf mistral-common
python llama.cpp/convert_hf_to_gguf.py v7/merged --outtype f16 --outfile v7-f16.gguf
cmake -S llama.cpp -B lb -DGGML_NATIVE=OFF -DLLAMA_CURL=OFF > /dev/null && cmake --build lb --target llama-quantize -j 4 > /dev/null
./lb/bin/llama-quantize v7-f16.gguf Llama-Dure-reader-v7-3b-q4_k_m.gguf Q4_K_M
sha256sum Llama-Dure-reader-v7-3b-q4_k_m.gguf | tee Llama-Dure-reader-v7-3b-q4_k_m.gguf.sha256
rm -rf v7-f16.gguf lb llama.cpp v7/merged
stamp "done"; ls -la "$OUT"; cat "$OUT"/logs/*.log | grep -E "kept|judge kept|total|all fields|check|pairs done|training rows" || true
