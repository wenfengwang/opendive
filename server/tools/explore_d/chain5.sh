#!/bin/sh
R=/home/user/work/trackD/server/tools/explore_d
C=/home/user/work/trackD/clips_piper
export SD_OPENAI_MODEL=qwen3omni SD_OPENAI_EXTRA='{}'
$R/run.sh qwen3omni_zh_piper $R/hit_duplex.py openai results/qwen3omni_zh_piper.jsonl --zh --clips $C
$R/run.sh qwen3omni_en_piper $R/hit_duplex.py openai results/qwen3omni_en_piper.jsonl --clips $C
$R/run.sh qwen3omni_beh_piper $R/behaviour.py openai results/qwen3omni_beh_piper.jsonl --clips $C
