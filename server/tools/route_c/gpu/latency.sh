#!/bin/bash
# Per-call latency and offline agreement of each candidate executor alone on the card (the ASR service loaded and idle, nothing else),
# one request at a time, on the same recorded requests.
#   SAMPLES=$C/data/sel_zero.jsonl N=150 bash latency.sh qwen38 q4b q9b omni [student:DIR ...]
set -u
C=${C:-$HOME/work/c1}
SAMPLES=${SAMPLES:-$C/data/sel_zero.jsonl}; N=${N:-150}
export G=$C
cd $C/code
mkdir -p $C/runs/latency
for spec in "$@"; do
  name=${spec%%:*}; dir=${spec#*:}
  case $name in
    qwen38) FRAC=0.6 bash $C/scripts/serve_qwen38.sh --speculative-algorithm EAGLE --speculative-num-steps 3 --speculative-eagle-topk 1 --speculative-num-draft-tokens 4 > $C/logs/lat_$name.log 2>&1
            port=28903; extra='{"chat_template_kwargs": {"enable_thinking": false}}'; pidf=$C/logs/qwen38.pid ;;
    omni) nohup $C/vllm/bin/vllm serve $C/models/Qwen3-Omni-30B-A3B-Instruct --served-model-name omni --host 127.0.0.1 --port 28905 --dtype bfloat16 --max-model-len 16384 \
            --gpu-memory-utilization 0.80 --max-num-seqs 8 --enable-prefix-caching --limit-mm-per-prompt '{"image":1,"audio":4,"video":0}' --attention-backend TRITON_ATTN \
            --mm-encoder-attn-backend TORCH_SDPA --moe-backend triton > $C/logs/omni.log 2>&1 &
          echo $! > $C/logs/omni.pid; pidf=$C/logs/omni.pid; port=28905; extra='{}'
          for i in $(seq 1 900); do curl -sf http://127.0.0.1:28905/v1/models > /dev/null && break; sleep 1; done ;;
    *) [ "$dir" = "$spec" ] && dir=$C/models/$( [ $name = q4b ] && echo Qwen3.5-4B || echo Qwen3.5-9B )
       MODEL=$dir NAME=$name PORT=28906 FRAC=0.6 bash $C/scripts/serve_student.sh > $C/logs/lat_$name.log 2>&1
       port=28906; extra='{"chat_template_kwargs": {"enable_thinking": false}}'; pidf=$C/logs/$name.pid ;;
  esac
  model=$name; [ $name = qwen38 ] && model=qwen38
  nvidia-smi --query-gpu=memory.used --format=csv,noheader > $C/runs/latency/$name.mem
  PYTHONPATH=tools:src $C/clvenv/bin/python -m route_c.offline $SAMPLES --url http://127.0.0.1:$port/v1 --model $model --out $C/runs/latency/$name.json --n $N --extra "$extra" \
    > $C/logs/lat_off_$name.log 2>&1
  kill $(cat $pidf); [ $name = omni ] && pkill -f "[v]llm serve"; sleep 20
done
echo LATENCY DONE
