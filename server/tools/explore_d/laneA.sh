#!/bin/sh
R=/home/user/work/trackD/server/tools/explore_d
T=/home/user/work/trackD
C2=$T/clips_piper2
C3=$T/clips_piper3
S=$T/ss2
P=$R/prompt_none.txt
while pgrep -f "[b]ehaviour.py minicpm results/m_beh_none" >/dev/null; do sleep 3; done
export SD_OPENAI_MODEL=nemotron SD_OPENAI_EXTRA='{"top_k":1,"chat_template_kwargs":{"enable_thinking":false}}'
$R/run.sh nemotron_fp8_desktop $R/hit_duplex.py openai results/nemotron_fp8_desktop.jsonl --clips $C2 --set desktop --per-group 20
$R/run.sh m_desktop $R/hit_duplex.py minicpm results/m_desktop.jsonl --clips $C2 --set desktop --per-group 20
suite() {
  tag=$1; be=$2; shift 2
  $R/run.sh ${tag}_en_piper $R/hit_duplex.py $be results/${tag}_en_piper.jsonl --clips $C3 "$@"
  $R/run.sh ${tag}_zh_piper $R/hit_duplex.py $be results/${tag}_zh_piper.jsonl --clips $C3 --zh "$@"
  $R/run.sh ${tag}_desktop $R/hit_duplex.py $be results/${tag}_desktop.jsonl --clips $C2 --set desktop --per-group 20 "$@"
  $R/run.sh ${tag}_ss $R/hit_duplex.py $be results/${tag}_ss.jsonl --clips $C3 --set screenspot --screenspot $S --per-group 12 "$@"
  $R/run.sh ${tag}_beh_piper $R/behaviour.py $be results/${tag}_beh_piper.jsonl --clips $C3 "$@"
}
suite g_tools gander --gander-mode tools
suite g_text gander --gander-mode text
$R/run.sh g_text_beh_none $R/behaviour.py gander results/g_text_beh_none.jsonl --clips $C3 --gander-mode text --prompt $P
