#!/bin/bash
# Fresh GPU machine for route C: desktop packages, the closed-loop venv (with Piper), SGLang-Omni (SGLang 1.0.0), vLLM for
# Qwen3-Omni, the training venv, and the weights. Everything under $C. Safe to run again after a preemption: finished parts are skipped.
set -u
C=${C:-$HOME/work/c1}
mkdir -p $C/models $C/logs $C/runs $C/data
[ -f $C/logs/apt.done ] || {
sudo DEBIAN_FRONTEND=noninteractive apt-get update -q
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -q xvfb openbox xdotool mousepad pcmanfm wmctrl x11-utils x11-xserver-utils x11-xkb-utils fonts-noto-cjk fonts-dejavu fonts-liberation python3.12-venv python3-pip
echo "APT EXIT $?"; touch $C/logs/apt.done
} > $C/logs/apt.log 2>&1
python3 -m pip install --user --break-system-packages -q uv "huggingface_hub[cli]" > $C/logs/uv.log 2>&1
export PATH=$HOME/.local/bin:$PATH
dl() { grep -q "EXIT 0" $C/logs/dl_$3.log 2>/dev/null || ( hf download $1 --revision $2 --local-dir $C/models/$3 > $C/logs/dl_$3.log 2>&1; echo "EXIT $?" >> $C/logs/dl_$3.log ) & }
dl Qwen/Qwen3.8-27B-FP8 c3a462cc3d38cf351f3b26cbd763469eeb74ef81 Qwen3.8-27B-FP8
dl Qwen/Qwen3-ASR-1.7B 7278e1e70fe206f11671096ffdd38061171dd6e5 Qwen3-ASR-1.7B
dl Qwen/Qwen3.5-4B 851bf6e806efd8d0a36b00ddf55e13ccb7b8cd0a Qwen3.5-4B
dl Qwen/Qwen3.5-9B c202236235762e1c871ad0ccb60c8ee5ba337b9a Qwen3.5-9B
[ -f $C/logs/clvenv.done ] || ( uv venv --allow-existing $C/clvenv -p 3.12 && VIRTUAL_ENV=$C/clvenv uv pip install aiohttp==3.14.5 aiortc==1.17.2 av==19.1.0 mss==10.2.0 numpy==2.5.5 pillow==13.0.0 piper-tts==1.9.2 onnxruntime==1.32.0 \
  pypinyin pypinyin-dict==0.9.0 g2pw==0.1.2 jieba==0.42.1 unicode-rbnf==2.5.2 sentence-stream==1.4.0 cn2an==0.5.24 torch==2.16.0 --index-strategy unsafe-best-match --extra-index-url https://download.pytorch.org/whl/cpu \
  playwright pytest==9.2.0 pytest-asyncio==1.5.0 && $C/clvenv/bin/playwright install --with-deps chromium && touch $C/logs/clvenv.done; echo "CLVENV EXIT $?" ) > $C/logs/clvenv.log 2>&1 &
[ -f $C/logs/sgl.done ] || ( uv venv --allow-existing $C/sgl -p 3.12 && VIRTUAL_ENV=$C/sgl uv pip install --prerelease=allow "sglang-omni==0.3.0" && VIRTUAL_ENV=$C/sgl uv pip install "nvidia-cuda-nvcc==13.0.88" "nvidia-nvvm==13.0.88" && touch $C/logs/sgl.done; echo "SGL EXIT $?" ) > $C/logs/sgl.log 2>&1 &
[ -f $C/logs/train.done ] || ( uv venv --allow-existing $C/train -p 3.12 && VIRTUAL_ENV=$C/train uv pip install torch torchvision --index-url https://download.pytorch.org/whl/cu130 && \
  VIRTUAL_ENV=$C/train uv pip install transformers peft accelerate flash-linear-attention datasets pillow safetensors sentencepiece tensorboard matplotlib && touch $C/logs/train.done; echo "TRAIN EXIT $?" ) > $C/logs/train.log 2>&1 &
wait
P=$C/sgl/lib/python3.12/site-packages/nvidia/cu13; H=$C/cuda13
mkdir -p $H/lib64
for d in bin include nvvm cccl; do ln -sfn $P/$d $H/$d; done
for f in $P/lib/*; do ln -sf $f $H/lib64/$(basename $f); done
ln -sf $P/lib/libcudart.so.13 $H/lib64/libcudart.so
ln -sfn $H/lib64 $H/lib
echo ALLDONE > $C/logs/setup.done
