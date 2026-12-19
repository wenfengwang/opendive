#!/bin/bash
# Qwen3-ASR-1.7B on SGLang-Omni 0.3.0, OpenAI /v1/audio/transcriptions plus /v1/realtime, port 28902.
. $(dirname $0)/common.sh
FRAC=${FRAC:-0.08}
nohup $G/venv/bin/sgl-omni serve --model-path $G/models/Qwen3-ASR-1.7B --model-name Qwen/Qwen3-ASR-1.7B \
  --enable-realtime --host 127.0.0.1 --port 28902 --mem-fraction-static $FRAC "$@" > $G/logs/asr.log 2>&1 &
echo $! > $G/logs/asr.pid
wait_ready asr 28902 $!
