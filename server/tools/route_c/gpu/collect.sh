#!/bin/bash
# Teacher (or student) trajectories on generated tasks, resumable: each round runs every worker for at most MAXEP episodes
# (the worker process grows with every episode) and the loop stops when a round adds nothing.
#   OUT=/home/user/work/c1/runs/teacher1 GEN=0:16000 WORKERS=20 URL=http://127.0.0.1:28903/v1 MODEL=qwen38 bash collect.sh
set -u
C=/home/user/work/c1
OUT=${OUT:?}; GEN=${GEN:-0:16000}; WORKERS=${WORKERS:-20}; URL=${URL:-http://127.0.0.1:28903/v1}; MODEL=${MODEL:-qwen38}; MAXEP=${MAXEP:-150}
SPLIT=${SPLIT:-all}; BASE=${BASE:-100}
CLIPS=$(ls -d $C/clips/shard* | head -1); EXTRA=$(ls -d $C/clips/shard* | tail -n +2 | paste -sd,)
mkdir -p $OUT
cd $C/code
for round in $(seq 1 100); do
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
