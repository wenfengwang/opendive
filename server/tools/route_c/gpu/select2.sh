#!/bin/bash
# Generalization check for student selection: the same short LoRA run on each candidate, trained on split "train" only, then
# offline agreement on (a) whole task families the run never saw (split "holdout", gen.HOLDOUT) and (b) the teacher's own steps on
# S2 (split "other": evaluation only, never trained on), for the base and the tuned model.
#   N=800 CANDIDATES="Qwen3.5-4B Qwen3.5-9B" bash select2.sh
set -u
C=${C:-$HOME/work/c1}
N=${N:-800}; CANDIDATES=${CANDIDATES:-"Qwen3.5-4B Qwen3.5-9B"}
export G=$C
cd $C/code
[ -s $C/data/sel2.jsonl ] || PYTHONPATH=tools:src $C/clvenv/bin/python -m route_c.dataset $C/data/sel2.jsonl $C/runs/teacher1 --judge > $C/logs/sel2_dataset.log
[ -s $C/data/sel2_holdout.jsonl ] || python3 -c "
import json, random
rows = [json.loads(l) for l in open('$C/data/sel2.jsonl')]
out = [r for r in rows if r['kind'] == 'exec' and r['split'] == 'holdout']
random.Random(0).shuffle(out)
open('$C/data/sel2_holdout.jsonl', 'w').write(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in out[:300]))
print('holdout samples', len(out))
"
port=28920
for M in $CANDIDATES; do
  R=$C/runs/sel2_$M
  [ -d $R/final ] || PYTHONPATH=tools:src $C/train/bin/python -m route_c.train --model $C/models/$M --data $C/data/sel2.jsonl --dev $C/data/sel2_holdout.jsonl --eval-n 100 --out $R \
    --mode lora --rank 64 --alpha 128 --lr 1e-4 --limit $N --keep-none 0.35 --epochs 1 --accum 8 --eval-every 1000 --save-every 20 --workers 6 >> $C/logs/sel2_train_$M.log 2>&1
  for V in base tuned; do
    P=$C/models/$M; [ $V = tuned ] && P=$R/final
    MODEL=$P NAME=sel2 PORT=$port FRAC=0.6 bash $C/scripts/serve_student.sh > $C/logs/sel2_serve_${M}_$V.log 2>&1
    for S in sel2_holdout s2_teacher; do
      [ -s $C/data/$S.jsonl ] || continue
      [ -s $C/runs/sel2_${M}_${V}_$S.json ] && continue
      PYTHONPATH=tools:src $C/clvenv/bin/python -m route_c.offline $C/data/$S.jsonl --url http://127.0.0.1:$port/v1 --model sel2 --out $C/runs/sel2_${M}_${V}_$S.json --n 400 > $C/logs/sel2_off_${M}_${V}_$S.log 2>&1
    done
    kill $(cat $C/logs/sel2.pid); sleep 15
    port=$((port + 1))
  done
done
echo SELECT2 DONE
