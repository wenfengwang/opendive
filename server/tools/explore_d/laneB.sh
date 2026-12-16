#!/bin/sh
R=/home/user/work/trackD/server/tools/explore_d
T=/home/user/work/trackD
C2=$T/clips_piper2
C3=$T/clips_piper3
S=$T/ss2
P=$R/prompt_none.txt
export PY=$T/venv_h/bin/python
while pgrep -f "[h]it_duplex.py gemma results/gemma4_e4b_en_piper" >/dev/null; do sleep 3; done
hf_rest() { # tag dir [skip-en]
  t=$1; export SD_HF_MODEL=$2
  [ -z "$3" ] && $R/run.sh ${t}_en_piper $R/hit_duplex.py gemma results/${t}_en_piper.jsonl --clips $C3
  $R/run.sh ${t}_zh_piper $R/hit_duplex.py gemma results/${t}_zh_piper.jsonl --clips $C3 --zh
  $R/run.sh ${t}_desktop $R/hit_duplex.py gemma results/${t}_desktop.jsonl --clips $C2 --set desktop --per-group 20
  $R/run.sh ${t}_ss $R/hit_duplex.py gemma results/${t}_ss.jsonl --clips $C3 --set screenspot --screenspot $S --per-group 12
  $R/run.sh ${t}_beh_piper $R/behaviour.py gemma results/${t}_beh_piper.jsonl --clips $C3
  $R/run.sh ${t}_beh_none $R/behaviour.py gemma results/${t}_beh_none.jsonl --clips $C3 --prompt $P
}
hf_rest gemma4_e4b $T/models/gemma-4-E4B-it skip
hf_rest gemma4_12b $T/models/gemma-4-12B-it
