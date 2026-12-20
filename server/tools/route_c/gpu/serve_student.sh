#!/bin/bash
# A student (or any Qwen3.5-architecture model directory) on SGLang 1.0.0, OpenAI /v1/chat/completions.
#   MODEL=DIR NAME=student PORT=28906 FRAC=0.3 MTP=1 bash serve_student.sh [extra sglang flags]
# MTP=1 turns on the model's own multi-token-prediction head as the speculative draft (as for Qwen3.8 in eval1).
. $(dirname $0)/common.sh
NAME=${NAME:-student}; PORT=${PORT:-28906}; FRAC=${FRAC:-0.3}
SPEC=""
[ "${MTP:-1}" = "1" ] && SPEC="--speculative-algorithm EAGLE --speculative-num-steps 3 --speculative-eagle-topk 1 --speculative-num-draft-tokens 4"
nohup $G/venv/bin/python -m sglang.launch_server --model-path $MODEL --served-model-name $NAME --host 127.0.0.1 --port $PORT \
  --mem-fraction-static $FRAC --context-length 32768 --max-running-requests ${MAXREQ:-16} --reasoning-parser qwen3 $SPEC "$@" > $G/logs/$NAME.log 2>&1 &
echo $! > $G/logs/$NAME.pid
wait_ready $NAME $PORT $!
