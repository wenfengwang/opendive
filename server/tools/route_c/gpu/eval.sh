#!/bin/bash
# Scorecard of one executor in the cascade (S1 3 x 60 s, S2 90 tasks x 3, S3 full) on the code of one commit, GPU exclusive.
#   SHA=abc1234 GROUP=student URL=http://127.0.0.1:28906/v1 MODEL=student NOTE="..." bash eval.sh
# The commit's server/ must be unpacked in $C/evalcode/$SHA (git archive). Results: $C/eval/res/$GROUP.
set -u
C=/home/user/work/c1
SHA=${SHA:?}; GROUP=${GROUP:?}; URL=${URL:?}; MODEL=${MODEL:?}; NOTE=${NOTE:-}
S=$C/evalcode/$SHA
export PYTHONPATH=$S/tools:$S/src SD_VERSION=$SHA
CASC=$(python3 -c "import json,sys; print(json.dumps({'chat_url': sys.argv[1], 'chat_model': sys.argv[2], 'asr_url': 'http://127.0.0.1:28902/v1', 'asr_model': 'Qwen/Qwen3-ASR-1.7B'}))" $URL $MODEL)
mkdir -p $C/eval/res
cd $S
$C/clvenv/bin/python -u -m bench.run_scorecard $C/eval/res/$GROUP --backend cascade --cascade "$CASC" --full --s2-reps 3 --clips $C/eval/clips --clips-f $C/eval/clips_f \
  --label "$GROUP: cascade, Qwen3-ASR-1.7B + $MODEL executor" --gpu "RTX PRO 6000 Blackwell 96 GB x1 (opendive-gpu-6), only this run on the card" --note "$NOTE"
echo "EVAL DONE $GROUP $(date -u +%FT%TZ)"
