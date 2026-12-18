#!/bin/bash
# Teacher (or student) trajectories on generated tasks, resumable: each round runs every worker for at most MAXEP episodes
# (a worker process grows by about 200 MB per episode) and the loop stops when a round adds nothing, a model server is down or
# memory runs low.
#   OUT=/home/user/work/c1/runs/teacher1 GEN=0:16000 WORKERS=20 URL=http://127.0.0.1:28903/v1 MODEL=qwen38 bash collect.sh
set -u
C=/home/user/work/c1
OUT=${OUT:?}; GEN=${GEN:-0:16000}; WORKERS=${WORKERS:-20}; URL=${URL:-http://127.0.0.1:28903/v1}; MODEL=${MODEL:-qwen38}; MAXEP=${MAXEP:-15}
SPLIT=${SPLIT:-all}; BASE=${BASE:-100}
CLIPS=$(ls -d $C/clips/shard* | head -1); EXTRA=$(ls -d $C/clips/shard* | tail -n +2 | paste -sd,)
mkdir -p $OUT
cd $C/code
for round in $(seq 1 100); do
  curl -sf -m 10 ${URL%/}/models > /dev/null && curl -sf -m 10 http://127.0.0.1:28902/v1/models > /dev/null || { echo "model server down $(date -u +%FT%TZ)"; break; }
  free=$(free -g | awk '/Mem:/{print $7}'); [ "$free" -gt 20 ] || { echo "low memory ($free GB) $(date -u +%FT%TZ)"; break; }
  before=$(cat $OUT/episodes_*.jsonl 2>/dev/null | wc -l)
  echo "round $round start $(date -u +%FT%TZ) episodes $before"
  PYTHONPATH=tools:src $C/clvenv/bin/python -u -m route_c.collect --workers $WORKERS --display-base $BASE --gen $GEN --split $SPLIT \
    --chat-url $URL --chat-model $MODEL --asr-url http://127.0.0.1:28902/v1 --out $OUT --clips $CLIPS --extra-clips $EXTRA \
    --reps 1 --max-episodes $MAXEP --cond collect "$@" > $OUT/round_$round.log 2>&1
  after=$(cat $OUT/episodes_*.jsonl 2>/dev/null | wc -l)
  echo "round $round end $(date -u +%FT%TZ) episodes $after"
  [ "$after" -gt "$before" ] || break
done
echo COLLECT DONE
