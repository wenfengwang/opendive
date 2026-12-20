#!/bin/sh
# usage: keep_going.sh OUT_DIR run-options...     runs `closed_loop.run` in passes of at most 15 episodes per desktop until a pass records nothing new
OUT=$1; shift
n() { cat $OUT/episodes_*.jsonl 2>/dev/null | wc -l; }
for pass in $(seq 1 30); do
  before=$(n)
  python -u -m closed_loop.run --out $OUT --max-episodes 15 "$@"
  [ "$(n)" -gt "$before" ] || break
done
