#!/bin/sh
T=${T:-$HOME/work/trackD}
kill $(cat $T/logs/vllm.pid) 2>/dev/null
sleep 8
pkill -f "[v]env_v/bin/vllm" 2>/dev/null
sleep 5
nvidia-smi --query-gpu=memory.used --format=csv,noheader
