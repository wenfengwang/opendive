#!/bin/sh
# Every run behind docs/research/explore-d-bases.md, in the order it was made. Paths and environments are listed in the "Reproducing" section of the document.
R=/home/user/work/trackD/server/tools/explore_d
T=/home/user/work/trackD
C=$T/clips_piper2
S=$T/ss2
P=$R/prompt_none.txt
H=$T/venv_h/bin/python

PYTHONPATH=$T/server/src:$T/server/tools/explore_d:$T/server/tools $T/venv_tts/bin/python $R/make_clips.py $T/voices $C

duplex_suite() { # tag backend [flags]
  tag=$1; be=$2; shift 2
  $R/run.sh ${tag}_en_piper $R/hit_duplex.py $be results/${tag}_en_piper.jsonl --clips $C "$@"
  $R/run.sh ${tag}_zh_piper $R/hit_duplex.py $be results/${tag}_zh_piper.jsonl --clips $C --zh "$@"
  $R/run.sh ${tag}_desktop $R/hit_duplex.py $be results/${tag}_desktop.jsonl --clips $C --set desktop --per-group 20 "$@"
  $R/run.sh ${tag}_ss $R/hit_duplex.py $be results/${tag}_ss.jsonl --clips $C --set screenspot --screenspot $S --per-group 12 "$@"
  $R/run.sh ${tag}_beh_piper $R/behaviour.py $be results/${tag}_beh_piper.jsonl --clips $C "$@"
  $R/run.sh ${tag}_beh_none $R/behaviour.py $be results/${tag}_beh_none.jsonl --clips $C --prompt $P "$@"
}

duplex_suite m minicpm
duplex_suite g_tools gander --gander-mode tools
duplex_suite g_text gander --gander-mode text

export PY=$H
export SD_HF_MODEL=$T/models/gemma-4-E4B-it
duplex_suite gemma4_e4b gemma
export SD_HF_MODEL=$T/models/gemma-4-12B-it
duplex_suite gemma4_12b gemma
export SD_HF_MODEL=$T/models/ROMA
duplex_suite roma roma
unset PY

VLLM_FLAGS="--limit-mm-per-prompt {\"image\":1,\"audio\":1,\"video\":0} --max-num-seqs 4 --attention-backend TRITON_ATTN --mm-encoder-attn-backend TORCH_SDPA --moe-backend triton"
$R/serve_vllm.sh qwen3omni $T/models/Qwen3-Omni-30B-A3B-Instruct --dtype bfloat16 --max-model-len 16384 --gpu-memory-utilization 0.9 $VLLM_FLAGS
export SD_OPENAI_MODEL=qwen3omni SD_OPENAI_EXTRA='{}'
duplex_suite qwen3omni openai
$R/run.sh qwen3omni_ssnative $R/hit_duplex.py openai results/qwen3omni_ssnative.jsonl --clips $C --set screenspot --screenspot $S --per-group 12 --native
$R/stop_vllm.sh

$R/serve_vllm.sh nemotron $T/models/Nemotron-FP8 --trust-remote-code --max-model-len 8192 --gpu-memory-utilization 0.45 $VLLM_FLAGS
export SD_OPENAI_MODEL=nemotron SD_OPENAI_EXTRA='{"top_k":1,"chat_template_kwargs":{"enable_thinking":false}}'
duplex_suite nemotron_fp8 openai
$R/run.sh nemotron_fp8_ssnative $R/hit_duplex.py openai results/nemotron_fp8_ssnative.jsonl --clips $C --set screenspot --screenspot $S --per-group 12 --native
$R/stop_vllm.sh
