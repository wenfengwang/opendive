#!/bin/bash
# Qwen3-Omni-30B-A3B-Instruct (bf16) on the existing vLLM 0.35.0 venv of track D, port 28905. Flags from docs/research/explore-d-bases.md.
. $(dirname $0)/common.sh
T=${T:-$HOME/work/trackD}
export PATH=$T/venv_v/bin:$PATH
nohup $T/venv_v/bin/vllm serve $T/models/Qwen3-Omni-30B-A3B-Instruct --served-model-name qwen3omni --host 127.0.0.1 --port 28905 \
  --dtype bfloat16 --max-model-len 16384 --gpu-memory-utilization 0.90 --max-num-seqs 8 --enable-prefix-caching \
  --limit-mm-per-prompt '{"image":1,"audio":4,"video":0}' --attention-backend TRITON_ATTN --mm-encoder-attn-backend TORCH_SDPA --moe-backend triton \
  "$@" > $G/logs/qwen3omni.log 2>&1 &
echo $! > $G/logs/qwen3omni.pid
wait_ready qwen3omni 28905 $!
