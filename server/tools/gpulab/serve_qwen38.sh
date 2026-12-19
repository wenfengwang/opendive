#!/bin/bash
# Qwen3.8-27B-FP8 on SGLang 1.0.0, OpenAI /v1/chat/completions, port 28903. Thinking is chosen per request
# (chat_template_kwargs.enable_thinking); the qwen3 reasoning parser moves thinking text to reasoning_content.
. $(dirname $0)/common.sh
FRAC=${FRAC:-0.55}
nohup $G/venv/bin/python -m sglang.launch_server --model-path $G/models/Qwen3.8-27B-FP8 --served-model-name qwen38 \
  --host 127.0.0.1 --port 28903 --mem-fraction-static $FRAC --context-length 32768 --max-running-requests 8 \
  --reasoning-parser qwen3 "$@" > $G/logs/qwen38.log 2>&1 &
echo $! > $G/logs/qwen38.pid
wait_ready qwen38 28903 $!
