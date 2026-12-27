# Practice

Lets a trained model practice on live desktops. In each step it does some tasks several times, all by itself. Then it learns once: what led to a good try becomes likelier, and what led to a bad one less likely. The next step begins with the new weights.

**We don't know yet whether a model gets better this way.** It has only run for [a few steps](#measured-so-far). The [simpler way](#without-practicing-step-by-step), which is to put good tries into the list of the next training, has helped.

## Before you start

- **Tasks** for [real programs](../../README.md#training-tasks-for-real-programs) or for [a hundred others](../desktop_programs/README.md), with their contents (`worlds`) and the requests as speech (`CLIPS`). To learn from results is to train, so take no task that is kept for a test.
- **Two GPUs with 96 GB.** One does the tasks, and the other keeps the training. More of them make it faster.
- **What the model did before.** Let it do every task at least twice, in the same way as in the practice:

  ```bash
  python -m desktop_sessions try tasks.jsonl BEFORE --sockets runs/a/link runs/b/link --worlds worlds --clips CLIPS --ways t1d2=4
  ```

  One half of these tries tells which tasks the model does only sometimes. The other half is what the practice is compared with. It takes two halves, because a task that was chosen for how it went looks better or worse the next time, even if nothing has changed.

## Run it

Three programs share the folder `ROOT`. The loop needs podman for the desktops. The other two run the code that comes with the base model, so they can be in containers without a network that have only this folder, the base model and our code.

```bash
# First the loop. Once it says that it is at work, start the other two. They end when it does.
python -m practice loop ROOT tasks.jsonl --checkpoint runs/first/final --before BEFORE --worlds worlds --clips CLIPS \
    --sockets ROOT/a ROOT/b ROOT/c ROOT/d --source '{"name": ..., "version": ..., "license": ...}' --steps 50
# The real-time service, in another terminal and on one GPU.
CUDA_VISIBLE_DEVICES=0 python -m practice serve ROOT "$MODEL_DIR" ROOT/a ROOT/b ROOT/c ROOT/d
# The training, in a third one and on another GPU.
CUDA_VISIBLE_DEVICES=1 python -m practice learn ROOT "$MODEL_DIR"
```

- Each socket is a session of the model. One GPU keeps up with [four of them in LibreOffice](../../../docs/serving.md#several-sessions-at-once).
- To do the tasks on more GPUs, start `serve` once for each of them, every time with other sockets. The loop gets all of these sockets. To learn on more, start `learn` with `python -m torch.distributed.run --standalone --nproc-per-node 2 -m practice learn ...`.
- The same commands go on where they were stopped, even in the middle of a step.
- `--help` lists how many tasks and tries a step has, how many desktops take turns with a session of the model, and how long to wait for something that hangs.

To see whether it has helped, let the model before and the model after do tasks that were not practiced, and [compare their first choices](../../README.md#sessions-recorded-on-desktops).

## What a step does

1. **It chooses 16 tasks.** Up to 12 of them are tasks that the model did sometimes and sometimes not in its last eight tries, Only such tasks show what makes the difference. The others can be any that are left, so that the log also shows if something else gets worse. Those with the fewest turns come first, in both. So with `--mixed 0`, no task comes twice before all have had a turn.
2. **The model does each of them eight times,** in real time. It draws at random what it does, when, and the first two digits of each number of a point (`t1d2`). A try is right if the task is done, nothing else has changed, and the model has said that it is finished.
3. **Every try gets a weight:** one if it was right and zero if not, minus the average of all tries of its task. If the model always gets a task wrong, that is zero, and nothing would tell it to stop saying that it is finished. So where it ends the try by saying so, the weight also has how much better the try was than all others that ended like this. A try that goes on until its last action teaches nothing. It is the longest of all and says the same again and again.
4. **The model learns once from all of them,** as in any training with [weights](../../../docs/training.md#weights). Every try counts the same, however long it is, or a few long ones would decide nearly everything. Only the word that ends a try keeps its own weight, because it is one decision in a long try as in a short one. Only what was drawn is learned.

The practice ends by itself with a step in which

- fewer than 30% of the tasks were done sometimes and sometimes not, because the others teach little,
- the tasks went more than five points worse than before the practice, on average over five steps,
- the model said that it was finished in fewer than 90% of the tries in which it was,
- or the chances that the service and the training give to the same tokens are twice as far apart as in the first step. Then the model would learn from something that it didn't do.

## What it writes

`ROOT/log.jsonl` has a line for each step. `tasks` says how each try went, and `mixed` in how many tasks some tries were right and some wrong. `change` is by how many points the tasks went better than before the practice. `learned` has what the training says, such as how far it is from the service (`apart`).

`ROOT/moved.jsonl` says how far each step has moved the model. The training measures that on half of the tries that it has just learned from, while the next ones are being made. `KL` is that of a learned second, from the weights before to the new ones. `wanted` and `unwanted` say by how much the logarithm of a token's chance has grown where it should, and where it shouldn't.

`ROOT/step-NNN` has the sessions with their weights (`learn.jsonl`), the new model (`final`) and the state of the optimizer. Only every tenth step and the last one are kept.

## Without practicing step by step

The next training can learn from good tries, too, next to its other sessions. This makes a list of them from what [`try` and `keep`](../../README.md#sessions-recorded-on-desktops) have written:

```bash
python -m practice pick SESSIONS/alone.jsonl right
```

It takes only right tries, at most two of a task, and only of tasks that the model did sometimes and sometimes not. It leaves out a try with three clicks on the same spot in a row, and with `--without` all tries of the tasks that a file names. Seconds in which the model wrote something in a wrong form, or said that it was finished before the user had said everything, are not learned.

In [our trial](https://github.com/wenfengwang/opendive/issues/53#issuecomment-8112952431), a short training with such tries and older sessions did 72.0% of 796 new tasks. The same training with only older sessions did 68.2%. The difference is 3.8 points, with a 95% interval from 1.0 to 6.6. The model before both did 70.0%, so a training of its own didn't pay. On new tasks, we couldn't tell learning each try three times from learning it once.

## Measured so far

We have tried the loop on two 96 GB GPUs, with 16 tasks in a step, eight tries of each and eight sessions of the model at once.

- **The first step** took 16 minutes. The tries took 11 of them, including the start of the service, and the learning almost five, with up to 67 GB. The chances in the service and in the training were 1.3% apart on average, and 3.7% in the digits of points.
- **The second step** had 108 of its 128 tries when we stopped it. After the first learning, 48 of them were right, and before the practice, 18 of 48 tries of the same tasks. So we can't tell whether they went better. But they took longer, with 24 actions on average instead of 17. The 95% interval of the difference goes from 1 to 18.
- **We weigh the tries in another way since then.** In the first step of this trial, the word that ends a try had 40% of all weight, and it was pushed down 1.8 times as much as up. Most of the push down came from three tasks that always went wrong. Weighed as today, the word has 12% in the same tries and is pushed up about as much as down.
- **The old way can explain the longer tries.** We have learned once more from the same 128 tries, now with today's weights. Then we looked at the seconds in which the model did something else than end the try, and at how likely it would have been to end it there instead:

  | Tasks that went | Tries | Before | After the old way | After today's |
  | --- | --- | --- | --- | --- |
  | right in some tries, wrong in others (12) | 94 | 0.92% | 0.27% | 0.88% |
  | always wrong (3) | 20 | 1.44% | 0.04% | 0.82% |
  | always right (1) | 8 | 0.23% | 0.02% | 0.14% |

  In the first group, the old way made this 71% less likely (95% interval: 64% to 81%), and a second learning in the old way came out the same. For 24 actions instead of 17, about 30% would be enough. After today's way, it's 4% less likely (from 20% less to 18% more), so we can't tell it from no change. In the tasks that always went wrong, it still falls, by 43% (21% to 45%).
- **One learning moves the model far.** The KL of a learned second is 0.050 after the old way and 0.059 after today's. For one update, 0.01 to 0.05 is usual. So the next trial takes a smaller learning rate.
- **We haven't practiced with today's weights yet.** What we have compared are 122 of the same tries that the model has just learned from, without the six that are too long for its context. That shows what a learning changes, but not whether the model gets better.
- **Eight sessions were too many for one GPU.** In the first step, 19 of 3,428 answers came more than a second late. In the second one, with its longer tries, 234 of 4,549 did.

An earlier version went through three whole steps. The chances were 1.2% to 1.3% apart in them, and 3.2% to 3.9% in the digits of points.
