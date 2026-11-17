#!/usr/bin/env bash
set -euo pipefail
cd /workspace/job-extraction
gpu=${1:?Usage: bash serve.sh 0_or_1}
[[ "$gpu" == 0 || "$gpu" == 1 ]]
export CUDA_VISIBLE_DEVICES="$gpu"
llama.cpp/build/bin/llama-server --list-devices 2>&1 | grep -q 'CUDA0'
exec llama.cpp/build/bin/llama-server \
  --model models/Qwen3.5-4B-Q8_0.gguf --alias job-extractor \
  --host 127.0.0.1 --port "$((8000 + gpu))" \
  --n-gpu-layers all --split-mode none --fit off \
  --parallel "${SLOTS:-8}" --ctx-size "${TOTAL_CONTEXT:-65536}" \
  --threads 8 --threads-batch 8 --batch-size 2048 --ubatch-size 512 \
  --jinja --chat-template-kwargs '{"enable_thinking":false}' \
  --reasoning-budget 0 --no-context-shift \
  >> "logs/gpu-${gpu}.log" 2>&1
