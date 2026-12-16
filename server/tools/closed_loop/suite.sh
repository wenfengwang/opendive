#!/bin/sh
# usage: suite.sh OUT_ROOT STAGE...      stages: main pause ladder gates prompt tempo scripted report; join stages with + to run them at the same time (main+pause)
#
# Needs: the Qwen3-Omni vLLM service (SD_OPENAI_URL, SD_OPENAI_MODEL), Xvfb, openbox, xdotool, wmctrl, mousepad and a Chromium
# (CL_CHROME), and CLIPS, the directory `python -m closed_loop.tts VOICES CLIPS` wrote. Run from server/ with PYTHONPATH=tools:src.
# Re-running resumes: finished episodes are skipped. Conditions that are compared run at the same time so both see the same load.
set -e
OUT=$1; shift
CLIPS=${CLIPS:-$OUT/clips}
REPS=${REPS:-10}
W=${WORKERS:-3}
run() { cond=$1; base=$2; shift 2; python -u -m closed_loop.run --workers $W --display-base $base --cond $cond --out $OUT/$cond --clips $CLIPS "$@" > $OUT/$cond.log 2>&1 & }
LADDER=ladder_dialog_1100_en,ladder_dialog_1400_en,ladder_dialog_1700_en,ladder_slide_150_en,ladder_slide_220_en,ladder_slide_300_en
DYN=dyn_slide_en,dyn_slide_zh,dyn_dialog_en,dyn_dialog_zh,diag_slide_fast_en,diag_slide_fast_zh
mkdir -p $OUT
for group in "$@"; do
 for stage in $(echo $group | tr + ' '); do
  case $stage in
    main)    run live 100 --tasks all --reps $REPS --backend qwen ;;
    pause)   run freeze 120 --tasks all --reps $REPS --backend qwen --freeze ;;
    gates)   run gate_swift 140 --tasks headline --reps 5 --backend qwen --gate swift
             run gate_off 160 --tasks headline --reps 5 --backend qwen --gate off ;;
    prompt)  run prompt_closed 180 --tasks headline --reps $REPS --backend qwen --prompt prompt_closed.txt
             run prompt_reminder 190 --tasks headline --reps $REPS --backend qwen --prompt prompt_closed.txt --reminder
             run unit1s 200 --tasks headline --reps 5 --backend qwen --unit-seconds 1.0 --silence-units 1 ;;
    ladder)  run ladder_live 220 --tasks $LADDER --reps $REPS --backend qwen
             run ladder_freeze 240 --tasks $LADDER --reps $REPS --backend qwen --freeze ;;
    tempo)   run tempo_half 260 --tasks $LADDER --reps $REPS --backend qwen --tempo 0.5
             run tempo_double 280 --tasks $LADDER --reps $REPS --backend qwen --tempo 2.0 ;;
    scripted) for L in 0.3 1.0 2.0; do
               run scripted_live_$L 300 --tasks $DYN,$LADDER --reps 6 --backend scripted --scripted "{\"latency\":$L,\"jitter\":0.1}"
               run scripted_freeze_$L 320 --tasks $DYN,$LADDER --reps 6 --backend scripted --freeze --scripted "{\"latency\":$L,\"jitter\":0.1}"
               wait
              done ;;
    report)  mkdir -p $OUT/regraded $OUT/packed $OUT/tables
             for d in $OUT/*/; do
               c=$(basename $d)
               [ -f $d/episodes_0.jsonl ] || continue
               python -m closed_loop.regrade $d $OUT/regraded/$c
               python -m closed_loop.pack $OUT/regraded/$c $OUT/packed/$c.jsonl.gz
               python -m closed_loop.report $OUT/packed/$c.jsonl.gz > $OUT/tables/$c.md
             done
             pair() { python -m closed_loop.report --pair $OUT/packed/$1.jsonl.gz $OUT/packed/$2.jsonl.gz > $OUT/tables/pair_$1_$2.md; }
             pair live freeze; pair live gate_swift; pair live gate_off; pair live prompt_closed; pair live prompt_reminder; pair live unit1s
             pair ladder_live ladder_freeze ;;
  esac
 done
 wait
done
