#!/bin/bash
# Run on the GPU machine: creates /home/user/work/gpulab, an SGLang-Omni 0.3.0 venv (pins sglang 1.0.0) and downloads the weights.
set -u
G=/home/user/work/gpulab
mkdir -p $G/models $G/logs
export PATH=$HOME/.local/bin:$PATH
cd $G
HF=/home/user/work/trackD/venv_v/bin/hf
( $HF download Qwen/Qwen3.8-27B-FP8 --revision c3a462cc3d38cf351f3b26cbd763469eeb74ef81 --local-dir $G/models/Qwen3.8-27B-FP8 > $G/logs/dl_qwen38.log 2>&1; echo "EXIT $?" >> $G/logs/dl_qwen38.log ) &
( $HF download Qwen/Qwen3-ASR-1.7B --revision 7278e1e70fe206f11671096ffdd38061171dd6e5 --local-dir $G/models/Qwen3-ASR-1.7B > $G/logs/dl_asr.log 2>&1; echo "EXIT $?" >> $G/logs/dl_asr.log ) &
( $HF download Hcompany/Holo-3.1-4B --revision 8c88265a5a159bfd1492db9243733dd2e6e04a6e --local-dir $G/models/Holo-3.1-4B > $G/logs/dl_holo.log 2>&1; echo "EXIT $?" >> $G/logs/dl_holo.log ) &
( uv venv $G/venv -p 3.12 && VIRTUAL_ENV=$G/venv uv pip install --prerelease=allow "sglang-omni==0.3.0" ) > $G/logs/install.log 2>&1
echo "INSTALL EXIT $?" >> $G/logs/install.log
wait
echo ALLDONE >> $G/logs/install.log
