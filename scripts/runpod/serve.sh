#!/usr/bin/env bash
set -euo pipefail
cd /workspace/job-extraction
exec vllm serve Qwen/Qwen3.5-4B \
  --revision 851bf6e806efd8d0a36b00ddf55e13ccb7b8cd0a \
  --served-model-name job-extractor \
  --host 127.0.0.1 --port 8000 \
  --dtype bfloat16 --language-model-only \
  --tensor-parallel-size 1 --max-model-len "${VLLM_MAX_MODEL_LEN:-8192}" \
  --max-num-seqs "${VLLM_MAX_NUM_SEQS:-8}" \
  --max-num-batched-tokens "${VLLM_MAX_NUM_BATCHED_TOKENS:-8192}" \
  --gpu-memory-utilization 0.90 --enable-prefix-caching
