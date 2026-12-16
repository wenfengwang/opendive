#!/bin/sh
R=/home/user/work/trackD/server/tools/explore_d
C=/home/user/work/trackD/clips_piper2
export SD_OPENAI_MODEL=qwen3omni SD_OPENAI_EXTRA='{}'
$R/run.sh qwen3omni_desktop $R/hit_duplex.py openai results/qwen3omni_desktop.jsonl --set desktop --per-group 20 --clips $C
$R/run.sh qwen3omni_beh_none $R/behaviour.py openai results/qwen3omni_beh_none.jsonl --clips $C --prompt $R/prompt_none.txt
