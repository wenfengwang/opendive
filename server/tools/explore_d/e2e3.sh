#!/bin/sh
# Needs the Qwen3-Omni server of serve_vllm.sh on port 8000. Skips runs whose report exists.
R=/home/user/work/trackD/server/tools/explore_d
T=/home/user/work/trackD
export SD_OPENAI_MODEL=qwen3omni SD_OPENAI_EXTRA='{}'
e2e() { name=$1; shift; [ -f $T/results/e2ew_$name.json ] || $R/run.sh e2ew_$name $R/e2e_turn.py results/e2ew_$name.json "$@"; }
for seed in 1 2 3 4; do
  e2e u025_$seed --silence-units 1 --utterance "Please click the blue Submit button." --target Submit --seed $seed --unit-seconds 0.25 --prompt $R/prompt_wait.txt
  e2e u1_$seed --silence-units 1 --utterance "Please click the blue Submit button." --target Submit --seed $seed --unit-seconds 1.0 --prompt $R/prompt_wait.txt
  e2e pause06_wait_$seed --silence-units 1 --utterance "Please click the gray Cancel button." --target Cancel --seed $seed --unit-seconds 0.25 --pause 0.6 --prompt $R/prompt_wait.txt
  e2e pause06_none_$seed --silence-units 1 --utterance "Please click the gray Cancel button." --target Cancel --seed $seed --unit-seconds 0.25 --pause 0.6 --prompt $R/prompt_none.txt
  e2e pause06_s4_$seed --silence-units 4 --utterance "Please click the gray Cancel button." --target Cancel --seed $seed --unit-seconds 0.25 --pause 0.6 --prompt $R/prompt_none.txt
  e2e nopause_s4_$seed --silence-units 4 --utterance "Please click the gray Cancel button." --target Cancel --seed $seed --unit-seconds 0.25 --prompt $R/prompt_none.txt
  e2e pause06_s6_$seed --silence-units 6 --utterance "Please click the gray Cancel button." --target Cancel --seed $seed --unit-seconds 0.25 --pause 0.6 --prompt $R/prompt_wait.txt
  e2e pause12_s6_$seed --silence-units 6 --utterance "Please click the gray Cancel button." --target Cancel --seed $seed --unit-seconds 0.25 --pause 1.2 --prompt $R/prompt_none.txt
done
