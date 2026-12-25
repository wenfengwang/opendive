#!/bin/sh
# usage: serve_vllm.sh NAME MODEL_DIR [vllm serve args...]  -- starts the server in the background and waits until it answers
T=${T:-$HOME/work/trackD}
name=$1; model=$2; shift 2
cd $T
export PATH=$T/venv_v/bin:$PATH VLLM_LOGGING_LEVEL=INFO
nohup $T/venv_v/bin/vllm serve $model --served-model-name $name --port 8000 --host 127.0.0.1 --allowed-local-media-path / "$@" > logs/vllm_$name.log 2>&1 &
echo $! > logs/vllm.pid
for i in $(seq 1 240); do
  curl -sf http://127.0.0.1:8000/health >/dev/null && echo "ready after $((i*5))s" && exit 0
  kill -0 $(cat logs/vllm.pid) 2>/dev/null || { echo "vllm exited"; tail -30 logs/vllm_$name.log; exit 1; }
  sleep 5
done
echo timeout; exit 1
