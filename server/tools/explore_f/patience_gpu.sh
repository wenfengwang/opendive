#!/bin/sh
# usage: patience_gpu.sh OUT STAGE...     stages: replay loop report
#
# Measures the judge's patience (--turn-patience) against the behaviour without it, on a GPU box with the Qwen3-Omni vLLM service.
#   replay: tools/explore_f/replay.py, speech shifted against the unit grid; C1k = patience off (the old default), C1kP25 = the new
#           default 2.5 s, C1kP20 = 2.0 s (expected to act early on the 2.0 s pause). Needs CLIPS_F (make_clips.py output).
#   loop:   the closed loop of explore-i, headline tasks and the dialog ladder, gated configuration with --turn-patience off and with
#           the default, run at the same time so that both see the same load. Needs CLIPS (closed_loop.tts output), Xvfb, openbox,
#           xdotool, wmctrl, mousepad and CL_CHROME.
#   report: analyze.py and stop_report tables plus patience_report.py, into OUT/tables.
# Run from server/ with PYTHONPATH=tools:src and SD_OPENAI_URL set. Re-running resumes.
set -e
OUT=$1; shift
URL=${SD_OPENAI_URL:-http://127.0.0.1:8000/v1}
REPS=${REPS:-10}
W=${WORKERS:-3}
LADDER=ladder_dialog_1100_en,ladder_dialog_1400_en,ladder_dialog_1700_en
mkdir -p $OUT/tables
for stage in "$@"; do
  case $stage in
    replay) python tools/explore_f/replay.py $OUT/replay C1k C1kP25 C1kP20 --clips $CLIPS_F --url $URL --workers $W --reps 8 --phase \
              --scenario full pause03 pause06 pause10 pause20 half chatter noise varied_done varied_cut ;;
    loop)   cond() { name=$1; base=$2; shift 2
              for tasks in headline $LADDER; do
                tools/closed_loop/keep_going.sh $OUT/loop/$name --workers $W --display-base $base --cond $name --clips $CLIPS --tasks $tasks \
                  --reps $REPS --backend qwen --turn draft --prompt turn "$@"
              done > $OUT/$name.log 2>&1; }
            cond patience_off 100 --turn-patience off &
            cond patience_25 120 &
            wait ;;
    report) [ -d $OUT/replay ] && python tools/explore_f/analyze.py $OUT/replay --matrix > $OUT/tables/replay_matrix.md \
              && python tools/explore_f/analyze.py $OUT/replay --by-lang > $OUT/tables/replay_by_lang.md
            if [ -d $OUT/loop ]; then
              mkdir -p $OUT/regraded $OUT/packed
              for c in patience_off patience_25; do
                python -m closed_loop.regrade $OUT/loop/$c $OUT/regraded/$c
                python -m closed_loop.pack $OUT/regraded/$c $OUT/packed/$c.jsonl.gz
              done
              python -m closed_loop.stop_report $OUT/packed patience_off patience_25 --ref patience_off --tiers --tasks > $OUT/tables/loop.md
            fi
            python3 -I tools/explore_f/patience_report.py $([ -d $OUT/replay ] && echo --replay $OUT/replay) \
              $([ -d $OUT/packed ] && echo --loop $OUT/packed/patience_off.jsonl.gz $OUT/packed/patience_25.jsonl.gz) > $OUT/tables/patience.md ;;
  esac
done
