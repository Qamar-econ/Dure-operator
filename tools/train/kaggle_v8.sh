#!/usr/bin/env bash
# Dure Small AI v8 -> v9 on Kaggle (2 x T4). Attach the v6 run and the v7b run as kernel sources.
#   v8: new rule cards (knowledge.py: phone, anyone, wet, rain_pickup, missed_pickup, parchment, ask_officer) are in
#       every prompt; the teacher (Qwen3-8B) answers 2,200 fresh prompts weighted to false premises, unknown rules and
#       worry; a stricter judge (Qwen3-14B, one yes/no per rule) filters them and re-judges v7's grounded rows; SFT
#       continues from v7.1.
#   v9: self-improvement rounds from v8 with the 14B judge (k samples on both GPUs -> judged pairs -> DPO), kept only
#       if the judged score holds and reading falls by at most 2; until the deadline.
set -euo pipefail
KIT="$(cd "$(dirname "$0")/../.." && pwd)"
OUT=/kaggle/working
TEACHER="${TEACHER:-Qwen/Qwen3-8B}"
JUDGE_M="${JUDGE_M:-Qwen/Qwen3-14B}"
N_NEW="${N_NEW:-1800}"
N_READ="${N_READ:-1200}"
N_READ_OLD="${N_READ_OLD:-3000}"
N_ROUNDP="${N_ROUNDP:-400}"
ROUND_MIN="${ROUND_MIN:-120}"
DEADLINE="${DEADLINE:-$(( $(date +%s) + ${HOURS:-9} * 3600 ))}"
export DURE_JUDGE_BATCH="${DURE_JUDGE_BATCH:-6}" DURE_TEACH_JUDGE=0 PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True
pip install -q fastapi uvicorn pydantic cryptography tzdata numpy reportlab pillow 2>/dev/null || true
pip install -q "transformers>=4.51" peft accelerate bitsandbytes sentencepiece
pip uninstall -y -q torchao 2>/dev/null || true
V6="$(dirname "$(find /kaggle/input -name converse_held.jsonl | head -1)")"
V7="$(dirname "$(find /kaggle/input -name converse_judged.jsonl | head -1)")"
START="$(dirname "$(find /kaggle/input -path '*best/adapter/adapter_config.json' | head -1)")"
[ -f "$V6/reader_v6.jsonl" ] && [ -f "$V7/converse_judged.jsonl" ] && [ -f "$START/adapter_config.json" ] || { echo "attach the v6 and v7b runs"; exit 1; }
echo "v6: $V6 | v7: $V7 | start: $START"
python -c "from huggingface_hub import snapshot_download as s; [s(m) for m in ('$TEACHER', '$JUDGE_M', 'unsloth/Llama-3.2-3B-Instruct')]" > /dev/null
cd "$KIT/tools/train"
mkdir -p "$OUT/logs"
stamp() { date; echo "== $*"; }
split2() { half=$(( ($(wc -l < "$1") + 1) / 2 )); head -n "$half" "$1" > "$2"; tail -n +$((half + 1)) "$1" > "$3"; }

stamp "1/5 fresh prompts with the new rule cards -> teacher answers that pass Dure's check (both GPUs)"
DURE_SIM_SEEDS=41,53 python -u gen_v7.py hard "$N_NEW" new_prompts.jsonl 1001 2>&1 | tail -n 1
DURE_SIM_SEEDS=61,67 python -u gen_v7.py hard 150 held_new.jsonl 4242 2>&1 | tail -n 1      # held out: other farms, other draws
split2 new_prompts.jsonl np0.jsonl np1.jsonl
CUDA_VISIBLE_DEVICES=0 python -u gen_v7.py teach "$TEACHER" np0.jsonl t0.jsonl > "$OUT/logs/1-teach0.log" 2>&1 &
CUDA_VISIBLE_DEVICES=1 python -u gen_v7.py teach "$TEACHER" np1.jsonl t1.jsonl > "$OUT/logs/1-teach1.log" 2>&1 ; wait
tail -n 1 "$OUT/logs/1-teach0.log" "$OUT/logs/1-teach1.log" || true
cat t0.jsonl t1.jsonl > teacher_v8.jsonl; cp teacher_v8.jsonl held_new.jsonl "$OUT/"

stamp "2/5 the 14B judge: calibration, then new and v7 rows (both GPUs)"
CUDA_VISIBLE_DEVICES=0 python -u gen_v7.py calib "$JUDGE_M" "$V7/converse_judged.jsonl" 2>&1 | grep -E "calibration|Error" | tee "$OUT/logs/2-calib.log" || true
cat teacher_v8.jsonl "$V7/converse_judged.jsonl" > to_judge.jsonl
split2 to_judge.jsonl tj0.jsonl tj1.jsonl
CUDA_VISIBLE_DEVICES=0 python -u gen_v7.py judge "$JUDGE_M" tj0.jsonl j0.jsonl > "$OUT/logs/2-judge0.log" 2>&1 &
CUDA_VISIBLE_DEVICES=1 python -u gen_v7.py judge "$JUDGE_M" tj1.jsonl j1.jsonl > "$OUT/logs/2-judge1.log" 2>&1 ; wait
tail -n 1 "$OUT/logs/2-judge0.log" "$OUT/logs/2-judge1.log" || true
cat j0.jsonl j1.jsonl > converse_v8.jsonl; cat j0.jsonl.rejected j1.jsonl.rejected > converse_v8_rejected.jsonl 2>/dev/null || true
cp converse_v8.jsonl converse_v8_rejected.jsonl "$OUT/"

stamp "3/5 v8 = SFT from v7.1 (GPU 0) | v7.1 on the new judge (GPU 1)"
python -u gen_v7.py reading "$N_READ" reading_v7.jsonl
python - "$V6/reader_v6.jsonl" "$N_READ_OLD" <<'PY'
import json, random, sys
sys.path.insert(0, "../..")
from dure.ai import converse
r = random.Random(8)
old = [json.loads(l) for l in open(sys.argv[1], encoding="utf-8") if l.strip()]
read = [x for x in old if not x["messages"][0]["content"].startswith("You are Dure, the SMS assistant")]
read = r.sample(read, min(int(sys.argv[2]), len(read)))
conv = [json.loads(l) for l in open("converse_v8.jsonl", encoding="utf-8") if l.strip()]
for x in conv:
    x["messages"][0]["content"] = converse.SYSTEM
    for k in ("kind", "judge"):
        x.pop(k, None)
new = [json.loads(l) for l in open("reading_v7.jsonl", encoding="utf-8") if l.strip()]
rows = read + new + conv
r.shuffle(rows)
open("train_v8.jsonl", "w", encoding="utf-8").writelines(json.dumps(x, ensure_ascii=False) + "\n" for x in rows)
print(f"training rows {len(rows)}: old reading {len(read)}, new reading {len(new)}, grounded answers {len(conv)}")
PY
(CUDA_VISIBLE_DEVICES=1 python -u gen_v7.py jscore "$JUDGE_M" "$START" held_new.jsonl v7.1 2>&1 | grep -E "^v7.1|Error" > "$OUT/logs/3-v71-judged.log") &
CUDA_VISIBLE_DEVICES=0 DURE_INIT_ADAPTER="$START" DURE_LR=1e-4 DURE_ACC=4 DURE_EPOCHS=0.7 DURE_NO_MERGE=1 python -u train_v5_gpu.py train_v8.jsonl "$OUT/v8" 2>&1 | grep --line-buffered -E "step [0-9]*00/|done|Error|error" | tee "$OUT/logs/3-sft.log"
wait
cat "$OUT/logs/3-v71-judged.log" || true

stamp "4/5 v9: self-improvement rounds from v8 with the 14B judge, until the deadline"
score_read() {
  DURE_SETS=test_reader_v4.json,test_reader_v7.json python -u eval_hf.py "$1" "$2" 2>&1 | grep -E "all fields|Error" | tee -a "$OUT/logs/rounds.log" |
    python -c "import sys,re; t=[re.search(r'(\d+)/(\d+)',l) for l in sys.stdin]; t=[m for m in t if m]; print(sum(int(m[1]) for m in t))"
}
score_judged() {
  python -u gen_v7.py jscore "$JUDGE_M" "$1" held_new.jsonl "$2" 2>&1 | grep -E "^$2:|Error" | tee -a "$OUT/logs/rounds.log" |
    python -c "import sys,re; m=re.search(r'both (\d+)/', sys.stdin.read()); print(m[1] if m else 0)"
}
BEST="$OUT/v8/adapter"; BEST_NAME=v8
BJ=$(CUDA_VISIBLE_DEVICES=0 score_judged "$BEST" v8) & 
BR=$(CUDA_VISIBLE_DEVICES=1 score_read "$BEST" v8); wait
BJ=$(grep -E "^v8:" "$OUT/logs/rounds.log" | sed -E 's/.*both ([0-9]+)\/.*/\1/' | tail -n 1); BJ=${BJ:-0}
echo -e "version\tjudged_of_150\treading_A+v7\tpairs" | tee "$OUT/rounds.tsv"
V71=$(sed -E 's/.*both ([0-9]+)\/.*/\1/' "$OUT/logs/3-v71-judged.log" 2>/dev/null | tail -n 1)
echo -e "v7.1\t${V71:-?}\t173\t-" | tee -a "$OUT/rounds.tsv"
echo -e "v8\t$BJ\t$BR\t-" | tee -a "$OUT/rounds.tsv"
R=1; FAILS=0
set +e
while :; do
  now=$(date +%s)
  if [ $((now + ROUND_MIN * 60)) -gt "$DEADLINE" ]; then echo "no time for round $R"; break; fi
  stamp "round $R from $BEST_NAME"
  DURE_SIM_SEEDS=71,73 python -u gen_v7.py hard "$N_ROUNDP" rp.jsonl $((900 + R)) 2>&1 | tail -n 1
  split2 rp.jsonl rp0.jsonl rp1.jsonl
  CUDA_VISIBLE_DEVICES=0 python -u gen_v7.py sample "$BEST" rp0.jsonl c0.jsonl 3 > "$OUT/logs/r$R-s0.log" 2>&1 &
  CUDA_VISIBLE_DEVICES=1 python -u gen_v7.py sample "$BEST" rp1.jsonl c1.jsonl 3 > "$OUT/logs/r$R-s1.log" 2>&1 ; wait
  CUDA_VISIBLE_DEVICES=0 python -u gen_v7.py pairs "$JUDGE_M" c0.jsonl p0.jsonl > "$OUT/logs/r$R-p0.log" 2>&1 &
  CUDA_VISIBLE_DEVICES=1 python -u gen_v7.py pairs "$JUDGE_M" c1.jsonl p1.jsonl > "$OUT/logs/r$R-p1.log" 2>&1 ; wait
  tail -n 1 "$OUT/logs/r$R-p0.log" "$OUT/logs/r$R-p1.log"
  cat p0.jsonl p1.jsonl > "pairs_r$R.jsonl"; NP=$(wc -l < "pairs_r$R.jsonl"); cp "pairs_r$R.jsonl" "$OUT/"
  if [ "$NP" -lt 40 ]; then echo "round $R: only $NP pairs, stop"; break; fi
  CUDA_VISIBLE_DEVICES=0 DURE_NO_MERGE=1 DURE_DPO_LR="${DPO_LR:-3e-5}" python -u dpo_v7.py "$BEST" "pairs_r$R.jsonl" "$OUT/v9r$R" 2>&1 | grep --line-buffered -E "pairs|dpo step|done|Error" | tee "$OUT/logs/r$R-dpo.log"
  [ -f "$OUT/v9r$R/adapter/adapter_config.json" ] || { echo "round $R: DPO failed, stop"; break; }
  (CUDA_VISIBLE_DEVICES=0 score_judged "$OUT/v9r$R/adapter" "v9r$R" > /dev/null) &
  RD=$(CUDA_VISIBLE_DEVICES=1 score_read "$OUT/v9r$R/adapter" "v9r$R"); wait
  J=$(grep -E "^v9r$R:" "$OUT/logs/rounds.log" | sed -E 's/.*both ([0-9]+)\/.*/\1/' | tail -n 1); J=${J:-0}
  echo -e "v9.$R\t$J\t$RD\t$NP" | tee -a "$OUT/rounds.tsv"
  if [ "$J" -ge "$BJ" ] && [ "$RD" -ge $((BR - 2)) ]; then
    BEST="$OUT/v9r$R/adapter"; BEST_NAME="v9r$R"; BJ=$J; BR=$RD; FAILS=0; echo "round $R kept"
  else
    FAILS=$((FAILS + 1)); echo "round $R not better (judged $J vs $BJ, reading $RD vs $BR): kept $BEST_NAME, $FAILS in a row"
    [ "$FAILS" -ge 2 ] && { echo "two rounds in a row did not help: stop"; break; }
  fi
  R=$((R + 1))
done
set -e
echo "best: $BEST_NAME" | tee -a "$OUT/rounds.tsv"
case "$BEST_NAME" in v9*) GG=Llama-Dure-reader-v9-3b;; *) GG=Llama-Dure-reader-v8-3b;; esac

stamp "5/5 merge and GGUF ($GG); full reading is scored on the GGUF afterwards"
python - "$BEST" "$OUT/best/merged" <<'PY'
import os, sys, torch
from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer
b = os.environ.get("DURE_BASE", "unsloth/Llama-3.2-3B-Instruct")
m = PeftModel.from_pretrained(AutoModelForCausalLM.from_pretrained(b, torch_dtype=torch.float16), sys.argv[1]).merge_and_unload()
m.save_pretrained(sys.argv[2]); AutoTokenizer.from_pretrained(b).save_pretrained(sys.argv[2]); print("merged", sys.argv[1])
PY
cp -r "$BEST" "$OUT/best/adapter"
cp jscore_*.json eval_*.json "$OUT/" 2>/dev/null || true
cd "$OUT"
git init -q llama.cpp && git -C llama.cpp fetch -q --depth 1 https://github.com/ggml-org/llama.cpp 4227c9be4268ac844921b90f31595f81236bd317 && git -C llama.cpp checkout -q FETCH_HEAD
pip install -q gguf protobuf mistral-common
python llama.cpp/convert_hf_to_gguf.py best/merged --outtype f16 --outfile f16.gguf
cmake -S llama.cpp -B lb -DGGML_NATIVE=OFF -DLLAMA_CURL=OFF > /dev/null && cmake --build lb --target llama-quantize -j 4 > /dev/null
./lb/bin/llama-quantize f16.gguf "$GG-q4_k_m.gguf" Q4_K_M
sha256sum "$GG-q4_k_m.gguf" | tee "$GG-q4_k_m.gguf.sha256"
rm -rf f16.gguf lb llama.cpp best/merged
stamp "done"; cat "$OUT/rounds.tsv"; cat "$OUT"/logs/2-calib.log || true
