#!/usr/bin/env bash
# Finish a v5 run whose training completed but whose merge failed: merge the saved adapter, then GGUF Q4_K_M.
# Needs the adapter folder (v5/adapter) from the earlier run attached to the notebook as input.
set -euo pipefail
ADAPTER="$(find /kaggle/input -type d -path '*v5/adapter' | head -1 || true)"
[ -n "$ADAPTER" ] || { echo "no v5/adapter folder in /kaggle/input"; exit 1; }
OUT=/kaggle/working
HERE="$(cd "$(dirname "$0")" && pwd)"      # merge_v5.py sits next to this script (on Kaggle: /kaggle/working)
pip install -q "transformers>=4.46" peft accelerate sentencepiece
pip uninstall -y -q torchao 2>/dev/null || true
python "$HERE/merge_v5.py" "$ADAPTER" "$OUT/v5/merged"
echo "MERGED_DIR_SIZE: $(du -sh "$OUT/v5/merged" | cut -f1)"
cd "$OUT"
git init -q llama.cpp && git -C llama.cpp fetch -q --depth 1 https://github.com/ggml-org/llama.cpp 4227c9be4268ac844921b90f31595f81236bd317 && git -C llama.cpp checkout -q FETCH_HEAD
# the pinned torch~=2.4 in the requirements file does not exist for Kaggle's Python 3.12, so install what the converter needs
pip install -q gguf protobuf mistral-common
python llama.cpp/convert_hf_to_gguf.py v5/merged --outtype f16 --outfile v5-f16.gguf
cmake -S llama.cpp -B lb -DGGML_NATIVE=OFF -DLLAMA_CURL=OFF > /dev/null && cmake --build lb --target llama-quantize -j 4 > /dev/null
./lb/bin/llama-quantize v5-f16.gguf dure-reader-v5-3b-q4_k_m.gguf Q4_K_M
sha256sum dure-reader-v5-3b-q4_k_m.gguf | tee dure-reader-v5-3b-q4_k_m.gguf.sha256
rm -rf v5-f16.gguf lb llama.cpp v5/merged
ls -la "$OUT"
