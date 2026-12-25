#!/bin/bash
# After a preemption: bring the ASR and teacher services back, then whatever jobs are named.
#   bash resume.sh collect select
set -u
C=${C:-$HOME/work/c1}
export G=$C
cd $C
FRAC=0.08 bash scripts/serve_asr.sh
FRAC=0.5 bash scripts/serve_qwen38.sh --speculative-algorithm EAGLE --speculative-num-steps 3 --speculative-eagle-topk 1 --speculative-num-draft-tokens 4 --max-running-requests 48
for job in "$@"; do
  case $job in
    collect) (OUT=$C/runs/teacher1 GEN=0:16000 WORKERS=16 BASE=100 MAXEP=15 nohup bash scripts/collect.sh --quiet 5.0 >> logs/collect_teacher1.log 2>&1 < /dev/null &) ;;
    select) (N=800 nohup bash scripts/select.sh >> logs/select.log 2>&1 < /dev/null &) ;;
  esac
done
echo RESUMED $(date -u +%FT%TZ)
