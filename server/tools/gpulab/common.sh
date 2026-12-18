# Sourced by the serve_*.sh scripts. G is the work directory on the GPU machine.
# SGLang 1.0 reads --mem-fraction-static as a share of the GPU memory that is free when the process starts.
# Start order used: serve_asr.sh (0.08 of 96 GB), serve_qwen38.sh (0.55 of the rest), serve_holo.sh (0.40 of the rest).
G=${G:-/home/user/work/gpulab}
export HF_HUB_OFFLINE=1 TOKENIZERS_PARALLELISM=false SGLANG_OMNI_STARTUP_TIMEOUT=3600 OMP_NUM_THREADS=8
mkdir -p $G/logs
export PATH=$G/venv/bin:$PATH CUDA_HOME=$G/cuda13
wait_ready() {  # wait_ready NAME PORT PID
  local name=$1 port=$2 pid=$3 t0=$(date +%s.%N)
  for i in $(seq 1 1200); do
    if curl -sf http://127.0.0.1:$port/v1/models >/dev/null 2>&1; then
      echo "$name ready after $(python3 -c "print(round($(date +%s.%N)-$t0,1))") s (port $port, pid $pid)"
      nvidia-smi --query-compute-apps=pid,used_memory --format=csv,noheader
      nvidia-smi --query-gpu=memory.used,memory.total --format=csv,noheader
      return 0
    fi
    kill -0 $pid 2>/dev/null || { echo "$name exited"; tail -40 $G/logs/$name.log; return 1; }
    sleep 1
  done
  echo "$name timeout"; return 1
}
