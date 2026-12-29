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
N_HARD="${N_HARD:-600}"
N_READ="${N_READ:-1200}"
N_READ_OLD="${N_READ_OLD:-3000}"
N_ROUNDP="${N_ROUNDP:-240}"
ROUND_MIN="${ROUND_MIN:-85}"                  # a round takes about this long; none starts if it would end after the deadline
# rounds stop starting so that the best version is scored and in GGUF by about 07:50 KST (12/30), and within Kaggle's 12 h
DEADLINE="${DEADLINE:-$(date -d 2026-12-29T22:05:00Z +%s)}"
CAP=$(( $(date +%s) + 10 * 3600 )); [ "$DEADLINE" -gt "$CAP" ] && DEADLINE=$CAP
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

if [ -z "${RESUME:-}" ]; then
stamp "1/6 judge v6 data (GPU 0) | targeted prompts + teacher (GPU 1)"
python -u gen_v7.py hard "$N_HARD" hard_prompts.jsonl 2>&1 | tail -n 2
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
head -n "${N_HELD_R:-120}" held.jsonl > held_r.jsonl
(CUDA_VISIBLE_DEVICES=1 bash -c "DURE_SETS=test_reader_v4.json,test_reader_v7.json python -u eval_hf.py '$V6/v6/adapter' v6 2>&1 | grep -E 'all fields|total|Error'; python -u gen_v7.py jscore '$TEACHER' '$V6/v6/adapter' held_r.jsonl v6 2>&1 | grep -E '^v6|Error'" > "$OUT/logs/3b-v6-baseline.log" 2>&1) &
CUDA_VISIBLE_DEVICES=0 DURE_INIT_ADAPTER="$V6/v6/adapter" DURE_LR=1e-4 DURE_ACC=4 DURE_EPOCHS=0.7 DURE_NO_MERGE=1 python -u train_v5_gpu.py train_v7.jsonl "$OUT/v7sft" 2>&1 | grep --line-buffered -E "step [0-9]*00/|done|Error|error" | tee "$OUT/logs/3a-sft.log"
wait
cat "$OUT/logs/3b-v6-baseline.log" || true

else
  # RESUME=1: a later run picks up the best adapter of an earlier v7 run (attached as a kernel source) and only does rounds
  START="$(dirname "$(find /kaggle/input -path '*best/adapter/adapter_config.json' | head -1)")"
  [ -f "$START/adapter_config.json" ] || { echo "RESUME: attach an earlier v7 run (best/adapter)"; exit 1; }
  echo "resuming from $START"
  cp "$V6/converse_held.jsonl" held.jsonl
fi
stamp "4/5 self-improvement rounds until the deadline: the model answers fresh prompts, the judge picks good and bad, DPO"
# each round: policy -> k samples + greedy on new prompts (both GPUs) -> check + judge (both GPUs) -> DPO -> scores.
# A round is kept only if the judged score does not fall and reading does not fall by more than 2; two misses in a row stop.
score_read() {  # adapter name -> "ok/n" on A (v4) + the fresh v7 set
  DURE_SETS=test_reader_v4.json,test_reader_v7.json python -u eval_hf.py "$1" "$2" 2>&1 | grep -E "all fields|Error" | tee -a "$OUT/logs/rounds.log" |
    python -c "import sys,re; t=[re.search(r'(\d+)/(\d+)',l) for l in sys.stdin]; t=[m for m in t if m]; print(sum(int(m[1]) for m in t))"
}
score_judged() {  # adapter name -> number of held answers that pass check and judge
  python -u gen_v7.py jscore "$TEACHER" "$1" held_r.jsonl "$2" 2>&1 | grep -E "^$2:|Error" | tee -a "$OUT/logs/rounds.log" |
    python -c "import sys,re; m=re.search(r'both (\d+)/', sys.stdin.read()); print(m[1] if m else 0)"
}
head -n "${N_HELD_R:-120}" held.jsonl > held_r.jsonl
BEST="${START:-$OUT/v7sft/adapter}"; BEST_NAME="${START_NAME:-v7sft}"
BJ=$(CUDA_VISIBLE_DEVICES=0 score_judged "$BEST" "$BEST_NAME"); BR=$(CUDA_VISIBLE_DEVICES=0 score_read "$BEST" "$BEST_NAME")
echo -e "version\tjudged_of_${N_HELD_R:-120}\treading_A+v7\tpairs" | tee "$OUT/rounds.tsv"
echo -e "$BEST_NAME\t$BJ\t$BR\t-" | tee -a "$OUT/rounds.tsv"
R=1; FAILS=0
set +e                                     # a failed round ends the loop, not the run: the best version still ships
while :; do
  now=$(date +%s)
  if [ $((now + ROUND_MIN * 60)) -gt "$DEADLINE" ]; then echo "no time for round $R"; break; fi
  stamp "round $R from $BEST_NAME"
  python -u gen_v7.py hard "$N_ROUNDP" rp.jsonl $((900 + R)) 2>&1 | tail -n 1
  half=$(( $(wc -l < rp.jsonl) / 2 )); head -n "$half" rp.jsonl > rp0.jsonl; tail -n +$((half + 1)) rp.jsonl > rp1.jsonl
  CUDA_VISIBLE_DEVICES=0 python -u gen_v7.py sample "$BEST" rp0.jsonl c0.jsonl 3 > "$OUT/logs/r$R-s0.log" 2>&1 &
  CUDA_VISIBLE_DEVICES=1 python -u gen_v7.py sample "$BEST" rp1.jsonl c1.jsonl 3 > "$OUT/logs/r$R-s1.log" 2>&1 ; wait
  CUDA_VISIBLE_DEVICES=0 python -u gen_v7.py pairs "$TEACHER" c0.jsonl p0.jsonl > "$OUT/logs/r$R-p0.log" 2>&1 &
  CUDA_VISIBLE_DEVICES=1 python -u gen_v7.py pairs "$TEACHER" c1.jsonl p1.jsonl > "$OUT/logs/r$R-p1.log" 2>&1 ; wait
  tail -n 1 "$OUT/logs/r$R-p0.log" "$OUT/logs/r$R-p1.log" || true
  cat p0.jsonl p1.jsonl > "pairs_r$R.jsonl"; NP=$(wc -l < "pairs_r$R.jsonl"); cp "pairs_r$R.jsonl" "$OUT/"
  if [ "$NP" -lt 40 ]; then echo "round $R: only $NP pairs, stop"; break; fi
  CUDA_VISIBLE_DEVICES=0 DURE_NO_MERGE=1 python -u dpo_v7.py "$BEST" "pairs_r$R.jsonl" "$OUT/v7r$R" 2>&1 | grep --line-buffered -E "pairs|dpo step|done|Error" | tee "$OUT/logs/r$R-dpo.log"
  [ -f "$OUT/v7r$R/adapter/adapter_config.json" ] || { echo "round $R: DPO failed, stop"; break; }
  J=$(CUDA_VISIBLE_DEVICES=0 score_judged "$OUT/v7r$R/adapter" "v7r$R") &&
  RD=$(CUDA_VISIBLE_DEVICES=1 score_read "$OUT/v7r$R/adapter" "v7r$R")
  echo -e "v7.$R\t$J\t$RD\t$NP" | tee -a "$OUT/rounds.tsv"
  if [ "$J" -ge "$BJ" ] && [ "$RD" -ge $((BR - 2)) ]; then
    BEST="$OUT/v7r$R/adapter"; BEST_NAME="v7r$R"; BJ=$J; BR=$RD; echo "round $R kept"
    FAILS=0
  else
    FAILS=$((FAILS + 1))
    echo "round $R not better (judged $J vs $BJ, reading $RD vs $BR): kept $BEST_NAME, $FAILS in a row"
    [ "$FAILS" -ge 2 ] && { echo "two rounds in a row did not help: stop"; break; }
  fi
  R=$((R + 1))
done
set -e
echo "best: $BEST_NAME" | tee -a "$OUT/rounds.tsv"

stamp "5/5 full reading score of the best version | first Hindi test (no Hindi training yet), merge, GGUF"
# Hindi in Latin letters (dure/ai/lang/hi.py): the farmer's SMS translated by the teacher, the best version answers
# in Hindi from the English facts, Dure's Hindi check and the judge (also: is it Hindi?) score it. Same 60 prompts in
# English for comparison.
(set +e; head -n 60 held_r.jsonl > held_60.jsonl
 CUDA_VISIBLE_DEVICES=1 DURE_LANG=hi python -u gen_v7.py translate "$TEACHER" held_60.jsonl held_hi.jsonl 60
 CUDA_VISIBLE_DEVICES=1 DURE_LANG=hi python -u gen_v7.py jscore "$TEACHER" "$BEST" held_hi.jsonl best_hi
 CUDA_VISIBLE_DEVICES=1 python -u gen_v7.py jscore "$TEACHER" "$BEST" held_60.jsonl best_en60
 cp held_hi.jsonl jscore_best_hi.json jscore_best_en60.json "$OUT/") > "$OUT/logs/5-hindi.log" 2>&1 &
HI_PID=$!
(CUDA_VISIBLE_DEVICES=0 python -u eval_hf.py "$BEST" best 2>&1 | grep -E "all fields|total|Error" | tee "$OUT/logs/5-read.log") || true
python - "$BEST" "$OUT/best/merged" <<'PY'
import os, sys, torch
from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer
b = os.environ.get("DURE_BASE", "unsloth/Llama-3.2-3B-Instruct")
m = PeftModel.from_pretrained(AutoModelForCausalLM.from_pretrained(b, torch_dtype=torch.float16), sys.argv[1]).merge_and_unload()
m.save_pretrained(sys.argv[2]); AutoTokenizer.from_pretrained(b).save_pretrained(sys.argv[2]); print("merged", sys.argv[1])
PY
cp -r "$BEST" "$OUT/best/adapter"
wait "$HI_PID" || true
grep -E "^best_|translated|Error" "$OUT/logs/5-hindi.log" || true
cp jscore_*.json eval_*.json "$OUT/" 2>/dev/null || true
cd "$OUT"
git init -q llama.cpp && git -C llama.cpp fetch -q --depth 1 https://github.com/ggml-org/llama.cpp 4227c9be4268ac844921b90f31595f81236bd317 && git -C llama.cpp checkout -q FETCH_HEAD
pip install -q gguf protobuf mistral-common
python llama.cpp/convert_hf_to_gguf.py best/merged --outtype f16 --outfile v7-f16.gguf
cmake -S llama.cpp -B lb -DGGML_NATIVE=OFF -DLLAMA_CURL=OFF > /dev/null && cmake --build lb --target llama-quantize -j 4 > /dev/null
./lb/bin/llama-quantize v7-f16.gguf ${GGUF_NAME:-Llama-Dure-reader-v7-3b}-q4_k_m.gguf Q4_K_M
sha256sum ${GGUF_NAME:-Llama-Dure-reader-v7-3b}-q4_k_m.gguf | tee ${GGUF_NAME:-Llama-Dure-reader-v7-3b}-q4_k_m.gguf.sha256
rm -rf v7-f16.gguf lb llama.cpp best/merged
stamp "done"; ls -la "$OUT"; cat "$OUT"/logs/*.log | grep -E "kept|judge kept|total|all fields|check|pairs done|training rows" || true
