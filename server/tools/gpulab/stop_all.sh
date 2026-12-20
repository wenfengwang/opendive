#!/bin/bash
# Stops every service started by the serve_*.sh scripts and shows what is left on the GPU.
. $(dirname $0)/common.sh
for n in asr holo qwen38 qwen3omni; do [ -f $G/logs/$n.pid ] && kill $(cat $G/logs/$n.pid) 2>/dev/null; done
sleep 10
pkill -f "gpulab/venv/bin/(sgl-omni|python -m sglang)" 2>/dev/null
pkill -f "[v]env_v/bin/vllm serve" 2>/dev/null
sleep 5
nvidia-smi --query-compute-apps=pid,used_memory --format=csv,noheader
nvidia-smi --query-gpu=memory.used --format=csv,noheader
