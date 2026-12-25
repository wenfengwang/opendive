#!/bin/sh
# usage: run.sh LOGNAME python-args...   (venv python; sets paths for the track D layout)
T=${T:-$HOME/work/trackD}
name=$1; shift
export PYTHONPATH=$T/server/src:$T/server/tools:$T/repo/minicpm_ft
export SD_MINICPM_MODEL=$T/models/MiniCPM-o-4_5 SD_GANDER_THINKER=$T/models/Gander/thinker SD_GANDER_REPO=$T/repo
export TOKENIZERS_PARALLELISM=false USE_HUB_KERNELS=0 HF_HUB_OFFLINE=1
cd $T
${PY:-$T/venv_m/bin/python} "$@" > logs/$name.log 2>&1
echo DONE >> logs/$name.log
