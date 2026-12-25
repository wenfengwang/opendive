#!/bin/bash
# Student selection: the same short LoRA run (N train samples) on each candidate, then offline agreement on the dev split for the
# base and the tuned model. Runs next to the teacher collection (shared GPU: the agreement numbers hold, the timings do not).
#   N=1000 CANDIDATES="Qwen3.5-4B Qwen3.5-9B" bash select.sh
set -u
C=${C:-$HOME/work/c1}
N=${N:-1000}; CANDIDATES=${CANDIDATES:-"Qwen3.5-4B Qwen3.5-9B"}
export G=$C
cd $C/code
[ -s $C/data/sel_dev.jsonl ] || { PYTHONPATH=tools:src $C/clvenv/bin/python -m route_c.dataset $C/data/sel.jsonl $C/runs/teacher1 --judge > $C/logs/sel_dataset.log
python3 -c "
import json
rows = [json.loads(l) for l in open('$C/data/sel.jsonl')]
dev = [r for r in rows if r['split'] == 'dev' and r['kind'] == 'exec']
open('$C/data/sel_dev.jsonl', 'w').write(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in dev))
print('dev exec samples', len(dev))
"; }
port=28910
for M in $CANDIDATES; do
  R=$C/runs/sel_$M
  [ -d $R/final ] || PYTHONPATH=tools:src $C/train/bin/python -m route_c.train --model $C/models/$M --data $C/data/sel.jsonl --dev $C/data/sel_dev.jsonl --eval-n 200 --out $R \
    --mode lora --rank 64 --alpha 128 --lr 1e-4 --limit $N --keep-none 0.35 --epochs 1 --accum 8 --eval-every 1000 --save-every 20 --workers 6 >> $C/logs/sel_train_$M.log 2>&1
  for V in base tuned; do
    P=$C/models/$M; [ $V = tuned ] && P=$R/final
    [ -s $C/runs/sel_${M}_$V.json ] && continue
    MODEL=$P NAME=sel PORT=$port FRAC=0.6 bash $C/scripts/serve_student.sh > $C/logs/sel_serve_${M}_$V.log 2>&1
    PYTHONPATH=tools:src $C/clvenv/bin/python -m route_c.offline $C/data/sel_dev.jsonl --url http://127.0.0.1:$port/v1 --model sel --out $C/runs/sel_${M}_$V.json --n 400 > $C/logs/sel_off_${M}_$V.log 2>&1
    kill $(cat $C/logs/sel.pid); sleep 15
    port=$((port + 1))
  done
done
echo SELECT DONE
