#!/bin/sh
R=/home/user/work/trackD/server/tools/explore_d
T=/home/user/work/trackD
$R/run.sh g_tools_en $R/hit_duplex.py gander results/g_tools_en.jsonl --gander-mode tools

vllm_eval() { # name dir extra-env-json serve-args...
  name=$1; dir=$2; extra=$3; shift 3
  $R/serve_vllm.sh $name $dir "$@" || return
  export SD_OPENAI_MODEL=$name SD_OPENAI_EXTRA="$extra"
  $R/run.sh ${name}_en $R/hit_duplex.py openai results/${name}_en.jsonl
  $R/run.sh ${name}_zh $R/hit_duplex.py openai results/${name}_zh.jsonl --zh
  $R/run.sh ${name}_beh $R/behaviour.py openai results/${name}_beh.jsonl
  $R/stop_vllm.sh
}

vllm_eval qwen3omni $T/models/Qwen3-Omni-30B-A3B-Instruct '{}' --dtype bfloat16 --max-model-len 16384 --gpu-memory-utilization 0.9 --limit-mm-per-prompt '{"image":1,"audio":1,"video":0}' --max-num-seqs 4
vllm_eval nemotron $T/models/Nemotron-3-Nano-Omni-30B-A3B-Reasoning-BF16 '{"top_k":1,"chat_template_kwargs":{"enable_thinking":false}}' --trust-remote-code --max-model-len 16384 --gpu-memory-utilization 0.9 --limit-mm-per-prompt '{"image":1,"audio":1,"video":0}' --max-num-seqs 4 --moe-backend triton

hf_eval() { # kind dir
  export SD_HF_MODEL=$2
  PY=$T/venv_h/bin/python $R/run.sh $1_en $R/hit_duplex.py $1 results/$1_en.jsonl
  PY=$T/venv_h/bin/python $R/run.sh $1_zh $R/hit_duplex.py $1 results/$1_zh.jsonl --zh
}
hf_eval gemma $T/models/gemma-4-E4B-it
mv results/gemma_en.jsonl results/gemmae4b_en.jsonl; mv results/gemma_zh.jsonl results/gemmae4b_zh.jsonl
hf_eval gemma $T/models/gemma-4-12B-it
mv results/gemma_en.jsonl results/gemma12b_en.jsonl; mv results/gemma_zh.jsonl results/gemma12b_zh.jsonl
hf_eval roma $T/models/ROMA

$R/run.sh g_text_en $R/hit_duplex.py gander results/g_text_en.jsonl --gander-mode text
$R/run.sh m_zh $R/hit_duplex.py minicpm results/m_zh.jsonl --zh
$R/run.sh g_tools_zh $R/hit_duplex.py gander results/g_tools_zh.jsonl --gander-mode tools --zh
$R/run.sh m_beh $R/behaviour.py minicpm results/m_beh.jsonl
$R/run.sh g_beh $R/behaviour.py gander results/g_beh.jsonl --gander-mode tools
