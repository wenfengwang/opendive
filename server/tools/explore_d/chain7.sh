#!/bin/sh
R=/home/user/work/trackD/server/tools/explore_d
C=/home/user/work/trackD/clips_piper3
S=/home/user/work/trackD/ss2
export SD_OPENAI_MODEL=qwen3omni SD_OPENAI_EXTRA='{}'
$R/run.sh qwen3omni_ss $R/hit_duplex.py openai results/qwen3omni_ss.jsonl --set screenspot --screenspot $S --per-group 12 --clips $C
$R/run.sh qwen3omni_ssnative $R/hit_duplex.py openai results/qwen3omni_ssnative.jsonl --set screenspot --screenspot $S --per-group 12 --clips $C --native
