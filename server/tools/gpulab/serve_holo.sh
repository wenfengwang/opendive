#!/bin/bash
# Holo-3.1-4B (bf16) on SGLang 1.0.0, OpenAI /v1/chat/completions, port 28904.
. $(dirname $0)/common.sh
FRAC=${FRAC:-0.40}
nohup $G/venv/bin/python -m sglang.launch_server --model-path $G/models/Holo-3.1-4B --served-model-name holo \
  --host 127.0.0.1 --port 28904 --mem-fraction-static $FRAC --dtype bfloat16 --context-length 8192 --max-running-requests 8 "$@" > $G/logs/holo.log 2>&1 &
echo $! > $G/logs/holo.pid
wait_ready holo 28904 $!
