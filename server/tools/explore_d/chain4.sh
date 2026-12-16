#!/bin/sh
R=/home/user/work/trackD/server/tools/explore_d
export SD_OPENAI_MODEL=qwen3omni SD_OPENAI_EXTRA='{}'
$R/run.sh qwen3omni_en $R/hit_duplex.py openai results/qwen3omni_en.jsonl
$R/run.sh qwen3omni_zh $R/hit_duplex.py openai results/qwen3omni_zh.jsonl --zh
$R/run.sh qwen3omni_beh $R/behaviour.py openai results/qwen3omni_beh.jsonl
