#!/usr/bin/env bash
# Dure Small AI v5 on a Kaggle notebook (GPU T4 x1, Internet on). One cell:
#   !git clone -q --depth 1 -b fix-small-ai-both-markets https://github.com/Qamar-econ/Dure-operator && bash Dure-operator/tools/train/kaggle_v5.sh
# Writes /kaggle/working/dure-reader-v5-3b-q4_k_m.gguf (about 2 GB) plus its sha256 and the training logs.
# Roughly: prompts 5 min, teacher answers 60-80 min, training 20-40 min, merge and GGUF 15 min.
set -euo pipefail
N_PROMPTS="${N_PROMPTS:-900}"
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
OUT=/kaggle/working
cd "$REPO"
pip install -q fastapi uvicorn pydantic cryptography tzdata 2>/dev/null || true
pip install -q "transformers>=4.46" peft accelerate bitsandbytes sentencepiece
# Kaggle ships an old torchao that peft refuses at merge time; Dure does not use it
pip uninstall -y -q torchao 2>/dev/null || true
cd tools/train
echo "== 1/5 Dure's facts from the simulation"
python gen_phrase_v5.py prompts "$N_PROMPTS" 2>&1 | tee "$OUT/1-prompts.log"
echo "== 2/5 teacher (Qwen2.5-7B-Instruct, 4-bit) writes the SMS; Dure's check keeps the good ones"
python gen_phrase_v5.py teach Qwen/Qwen2.5-7B-Instruct phrase_prompts.jsonl 2>&1 | tee "$OUT/2-teach.log"
echo "== 3/5 training data: reading + phrasing"
python gen_reader_v5.py 6000 phrase_v5.jsonl 2>&1 | tee "$OUT/3-data.log"
cp phrase_v5.jsonl reader_v5.jsonl "$OUT/"
echo "== 4/5 QLoRA on Llama 3.2 3B, then a merged fp16 model"
python train_v5_gpu.py reader_v5.jsonl "$OUT/v5" 2>&1 | tee "$OUT/4-train.log"
echo "== 5/5 GGUF Q4_K_M (the llama.cpp Dure's runtime is built from)"
cd "$OUT"
git init -q llama.cpp && git -C llama.cpp fetch -q --depth 1 https://github.com/ggml-org/llama.cpp 4227c9be4268ac844921b90f31595f81236bd317 && git -C llama.cpp checkout -q FETCH_HEAD
pip install -q -r llama.cpp/requirements/requirements-convert_hf_to_gguf.txt || true
python llama.cpp/convert_hf_to_gguf.py v5/merged --outtype f16 --outfile v5-f16.gguf
cmake -S llama.cpp -B lb -DGGML_NATIVE=OFF -DLLAMA_CURL=OFF > /dev/null && cmake --build lb --target llama-quantize -j 4 > /dev/null
./lb/bin/llama-quantize v5-f16.gguf dure-reader-v5-3b-q4_k_m.gguf Q4_K_M
sha256sum dure-reader-v5-3b-q4_k_m.gguf | tee dure-reader-v5-3b-q4_k_m.gguf.sha256
rm -rf v5-f16.gguf lb llama.cpp v5/merged
ls -la "$OUT"
echo "== done: download dure-reader-v5-3b-q4_k_m.gguf from the Output panel"
