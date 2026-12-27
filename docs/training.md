# Training

[`train.py`](../server/src/sd_server/native/train.py) teaches the model to answer as the [sessions](design/session-file.md) in a list do. The base model is MiniCPM-o 4.5. Training adds a small set of weights to its language part, a LoRA, and changes nothing else. The encoders for sound and pictures stay as they are. If you ask for it, the [resampler](#training-the-resampler-too) learns as well.

It runs on one GPU or on several in the same machine.

## Before you start

- **Packages:** the server package, PyTorch and torchaudio 2.8.0, Transformers 4.51.0, minicpmo-utils 1.0.6, Accelerate, and PEFT 0.22.0.
- **A C++ compiler, for more speed:** `g++` and `gcc`, or those that `CXX` and `CC` name, and the headers of Python. On Ubuntu they are in the packages `g++` and `python3-dev`. With them, PyTorch [compiles the layers of the model](#speed-and-memory). Without them, the program says so and trains more slowly.
- **Base model:** a folder with [openbmb/MiniCPM-o-4_5 at revision `fb09628`](https://huggingface.co/openbmb/MiniCPM-o-4_5/tree/fb09628e98b1f55d8d5b863e0eccfcdd11bff499). Loading it runs Python code from that folder, so check the code first and train without a network connection.
- **Sessions:** a list for training and, if you like, a second one to watch. [Check them](design/session-file.md#using-the-module) before a long run.

## Run it

```bash
python -m sd_server.native.train my-data/train.jsonl runs/first --model "$MODEL_DIR" --watch my-data/dev.jsonl
```

This learns every session twice and puts the result in `runs/first/final`. With two GPUs, start it like this:

```bash
python -m torch.distributed.run --standalone --nproc-per-node 2 -m sd_server.native.train my-data/train.jsonl runs/first ...
```

These options matter most, and `--help` lists the rest:

| Option | Default | Meaning |
|---|---|---|
| `--max-views` | 9 | What the model sees of a screen. `1` is only the overview, `9` adds up to eight tiles in full size |
| `--max-output` | 48 | The most tokens that the model writes in one second. That's enough for an action and some speech. A list with thoughts can need more. The checkpoint keeps the number, and serving follows it |
| `--passes` | 2 | How many times each session is learned |
| `--first` | all | Use only this many sessions from the start of the list |
| `--watch` | none | Sessions whose loss is logged but not learned |
| `--adapter` | none | A LoRA that goes on learning, such as `runs/first/final/adapter`. It keeps its rank, alpha and layers. Without it, a new one begins |
| `--positions` | 7000 | How much goes through a GPU at once. It decides the [speed and memory](#speed-and-memory) and doesn't change what is learned |
| `--learning-rate` | 0.0001 | Highest learning rate |
| `--resampler-learning-rate` | none | Highest learning rate of the [resampler](#training-the-resampler-too). Without it, the resampler doesn't learn |
| `--rank` | 32 | Size of a new LoRA |
| `--seed` | 0 | Decides the first LoRA weights, the order of the sessions and the dropout |

## What it does

- **It learns what the model writes:** waiting, thoughts, actions and speech. Sound, screens and results are only read. The [model format](design/model-format.md) says which tokens these are.
- **A session is read up to the last token that is learned.** What comes after it can't change what is learned, so leaving it out only saves time.
- **An update takes eight sessions.** Its loss is the average over all their learned tokens, so each token counts the same, unless the list gives it another [weight](#weights). Several GPUs share these sessions so that each has about the same work, and learn the same as one.
- **A pass takes each session once, in an order of its own.** The order depends only on the seed and the number of sessions, so runs with one view and with nine see the same order. The last update of a pass can be smaller.
- **A session that outgrows the context becomes several sequences.** Each token is learned once, from the history that serving would have. The sequences can be learned on different GPUs. The [model format](design/model-format.md#a-full-context) says which screens are left out.
- **Sound is encoded second by second, as in a live session.** Encoding a whole recording at once gives other vectors.
- **The last layer runs in float32.** Serving has to do the same. In bf16 the scores for coordinates are so coarse that several digits tie, and the model picks other points.

## Weights

A list can say how much each unit counts, with a number as its [`learn`](design/session-file.md#a-unit). That is for sessions that the model has run itself: what led to a good result can count more, and what led to a bad one can count against it. [Pairs](#learning-from-pairs) use weights, too.

- **All tokens that the model wrote in a unit have the weight of the unit.**
- **The loss of an update is the sum of weight times loss over its learned tokens, divided by their number.** Each of them counts as one there, whatever its weight, so the size of a weight matters. The number takes in all sessions and GPUs, so a token in a long session counts as much as one in a short session.
- **A weight of 0 is the same as `false`.** The token isn't learned and isn't part of the number.
- **A negative weight makes what the model wrote less likely.** Its loss has no upper limit, so such weights can push the model far away from sensible answers. Keep them small and watch `unwanted` in the [log](#output).

With a weight of 1 everywhere, training does exactly the same as without weights.

A program that runs sessions and learns from them in turn can keep the model on the GPUs and call `learn()` in [`train.py`](../server/src/sd_server/native/train.py) for each update. [`practice`](../server/tools/practice/README.md) does that on live desktops.

## Learning from pairs

In recorded sessions, the screen nearly always shows what the last step was meant to do. So a model that only imitates them can guess the next step without looking. With `--pairs`, it learns from sessions that come in twos, a right one and a wrong one. The right answer has to become likelier than the wrong one. This is the training of [Grounded Policy Learning](https://arxiv.org/abs/2612.04357), here with the settings of that paper:

```bash
python -m sd_server.native.train my-data/pairs.jsonl runs/second ... --adapter runs/first/final/adapter --pairs \
    --passes 1 --sessions 64 --learning-rate 0.00001 --warmup 0.05 --floor 0 --betas 0.9 0.95 --dropout 0
```

**Two sessions that follow each other in the list are a pair.** The first has `learn: true` where it answers, the second `learn: -1`, and everything else has `learn: false`. An update has whole pairs, so 64 sessions are 32 pairs. A pair can have

- **another picture:** both sessions give the same answers, and the second one shows something for which they are wrong,
- **or another answer:** both sessions are the same up to one unit, and the second one has a wrong answer there.

**What counts is how much likelier an answer has become since the start of the training.** The gain is the rise of its log-probability. The loss of a pair is −log σ(`--beta` × (gain in the first − gain in the second)). It gets close to zero once the first has gained far more than the second.

**The right answer may not get less likely.** Whatever it loses for each token is added to the loss, `--hold` times. Otherwise the model could make both answers less likely, only the wrong one faster.

**A pair only says which of two is better.** A third answer can gain more than both. There are three ways to teach more, and they can be used together:

- **`--teach`** also imitates the first session of each pair.
- **`--together 4`** keeps four sessions that follow each other in one update. That is for two pictures and two answers, each of them right for one of the pictures: the first picture with its own answer and with the other one, then the second picture with its own answer and with the first one.
- **`--beside`** is a second list. Each update takes `--beside-sessions` from it and imitates them. That keeps up what the model could do before.

The loss of an update is then `--pairs-weight` times the average over its pairs, plus the average over all tokens that it imitates.

**It takes about 1.7 times as long as imitating.** Before the first update, all pairs go through the model once, to measure the start. And in each update, the pairs go through it once without a gradient before they are learned. On eight 96 GB GPUs, 5,052 sessions of 6,000 positions on average took 26 minutes, 19 of them for the updates. The sessions of `--beside` take no longer than usual, but have their own `--workers`, so the [shared memory](#speed-and-memory) fills up faster.

**Pairs alone can go too far.** In our first training of this kind, there was nothing but pairs with another picture, and most were about saying that the task is finished. With 165 other pairs, the model then said or did the same on the wrong picture in 35 cases, and not in all 165 as before. But in 99 recordings of other tasks, it also said less often that it had finished when it really had, 85 times instead of 95.

The log has the mean `gains` of the first and the second sessions. Their tokens are the groups `wanted` and `unwanted`, and the loss of `unwanted` should rise.

## Training the resampler too

The picture encoder describes a view with about 1,000 vectors. The next layer, the resampler, turns them into the 64 that the language part reads. A LoRA can't bring back what gets lost there. DuplexOne trained this layer in both of its phases, in the second one with half the learning rate of the language part. This does the same:

```bash
python -m sd_server.native.train my-data/train.jsonl runs/first ... --resampler-learning-rate 0.000025
```

- **All of its 89 million weights learn.** There is no LoRA for them. The encoder before them stays as it is.
- **They learn in float32 and are rounded to bf16 each time they are used,** as in serving. At this learning rate, an update is too small to change most of them in bf16.
- **Its gradient has a limit of its own,** the same as the one for the LoRA. The log has its size as `resampler_gradient_norm`.
- **The result is `adapter/resampler.safetensors`,** next to the LoRA and as large, 0.36 GB. Everything that takes a checkpoint uses it: the [real-time service](serving.md), the reference and the tools. If there is none, they use the one of the base model.
- **A training that goes on from this adapter starts with this resampler.** It learns further only with the option, and is copied to the new result otherwise.

We haven't measured yet whether a model gets better this way.

## Output

```text
runs/first/
  run.json       base model, format, lists with their hashes, settings, hash of the code
  log.jsonl      one line every 10 updates, and one for each look at the watched sessions
  checkpoints/   the last two, deleted at the end
  final/
    adapter/     the LoRA in PEFT format, not merged into the base model, and resampler.safetensors if a resampler was trained
    format.json  settings of the model format
    run.json
```

A line of the log counts the learned tokens since the line before, all together and by kind: `waiting`, `thoughts`, `action start`, `coordinates`, `typing`, `speech` and `other`. Those with a negative weight are in none of these, but in `unwanted`. The right answers of [pairs](#learning-from-pairs) are in `wanted`. `loss` is without the weights. `right` is the share that was the model's first choice. This one is shortened:

```json
{"step": 40, "of": 40, "learned": {"all": {"tokens": 302, "loss": 0.645, "right": 0.772}, "coordinates": {"tokens": 91, "loss": 2.071, "right": 0.242}}}
```

It also has the learning rate, the size of the gradient, sessions and positions per second, the share of time spent waiting for data, the highest memory use and the hours so far.

The watched sessions are looked at before the first update, every 200 updates and at the end. `sessions_all_right` is the number of sessions in which every learned token was the first choice.

## Stopping and going on

The program writes a checkpoint every 30 minutes. Run the same command again after an interruption, and it goes on from the last one. It refuses to go on if the lists, the settings or the code have changed.

Some GPU algorithms add numbers in a different order each time, so two runs with the same settings are never quite equal. Without an interruption, the losses in two logs differed by up to 2.6%. A run that was killed and went on differed from them by no more than that. With PyTorch limited to repeatable algorithms, the logs of an interrupted run and an uninterrupted one were identical. That was without compiled layers. After a restart PyTorch may compile other versions of them, which round differently.

## Speed and memory

Measured with the default settings and compiled layers on RTX PRO 6000 GPUs with 96 GB. The longer sessions are short ones joined together, with a new screen about every six seconds.

| Session | Positions | Positions per second on one GPU | Highest memory use |
|---|---|---|---|
| 8 seconds, one view | 381 | 6,450 | 46 GB |
| 8 seconds, nine views | 909 | 5,500 | 72 GB |
| 44 seconds with 7 screens, nine views | 5,040 | 4,940 | 63 GB |
| 88 seconds with 14 screens, nine views | 9,940 | 4,290 | 72 GB |
| 3 minutes with 28 screens, nine views | 19,700 | 3,440 | 68 GB |
| 6 minutes with 56 screens, nine views | 39,200 | 2,670 | 64 GB |
| 6 minutes with 56 screens, one view | 9,500 | 4,920 | 74 GB |

A position is one token or one vector of a picture or sound. A waiting second takes 13, a view about 66 and the system prompt 198.

The model takes about 20 GB, and each 1,000 positions that go through it at once another 8 GB. `--positions` limits them. A longer session goes through alone. To fit it into the same memory, the program doesn't keep what some of the model's layers have computed, and computes it again when it needs it. The longer the session, the more layers this affects, and the slower it gets. On a smaller GPU, lower `--positions`.

**Compiled layers make training about 1.25 times as fast.** The language part has the same layer 36 times, so PyTorch compiles one and uses it for all. The first update then takes half a minute to a minute longer. PyTorch makes a version of the layer for each kind of batch, for example for one long sequence and for several shorter ones. A normal run needs seven, and the worst order of batches that we tried needed eight. That is also the limit. If a run ever needs more, PyTorch logs `torch._dynamo hit config.recompile_limit`, and new kinds of batches go through without compiling. With `TORCH_LOGS=recompiles` it logs every version.

**One GPU has room for the longest session that the context holds, 40,960 positions.** With nine views that is about six and a half minutes if a new screen comes every six seconds, and nine minutes if the screen doesn't change.

**Two GPUs were 1.83 times as fast as one.** That was a run with nine views and 2,287 sessions of up to 7,100 positions. One GPU did 4,080 positions per second, two did 7,480, both without compiled layers. The program shares out the sequences of an update by how long each should take. With more GPUs, eight sessions are too few to share evenly, so raise `--sessions`. With recorded tasks of up to 37,700 positions, two GPUs did 6,400 positions per second with eight sessions in an update, and four did 10,900 with 16, again without compiled layers.

**Eight GPUs did 34,000 positions per second,** with compiled layers. That was a run with 42,232 sessions of 6,900 positions on average, 32 in an update and `--positions 7500`. It took 2.4 hours and at most 82 GB on a GPU. The GPUs waited for new data 1% of the time.

**Training the resampler too takes 2% longer and 1.7 GB more.** On one GPU, 25 updates of four recorded tasks each took 249 instead of 244 seconds, and at most 81.9 GB instead of 80.2. Four of the 120 tasks were longer than the context.

**Updates wait in shared memory.** Each GPU has four processes that read sessions, and each of them keeps two updates ready in `/dev/shm`. With six GPUs and 24 sessions in an update, that is up to 12 GB for our longest list. With 16 processes for each GPU it would be about 40 GB. With eight GPUs and 32 sessions, 16 updates that we tried took up to 11 GB. PyTorch stops with a "Bus error" when the shared memory is full. Then give it more, or lower `--workers`.

### What a large run costs

DuplexOne was trained on 21.4 billion tokens in 4.57 million sessions, then on another 1.0 billion in 155,000 ([paper](https://arxiv.org/abs/2612.40869)). A session has 4,700 or 6,500 tokens on average. It counts like we do: a second of sound with a nine-view screen is 606.

GPU hours = positions / (positions per second × 3,600)

| | Positions | Positions per second | GPU hours |
|---|---|---|---|
| A LoRA, nine views, sessions of 5,000 positions | 22.4 billion | 4,940 | 1,260 |
| The whole language part, as in DuplexOne | 22.4 billion | 2,990 | 2,080 |

This leaves out experiments, failed runs, evaluation and reinforcement learning. The second row is only a reference, because this program doesn't train the whole language part. It was measured without compiled layers, and with weights, gradients and optimizer in bf16, which took 75 GB. Such a run would normally keep them in float32. That is 121 GB for them alone, so it needs at least two GPUs.

## Learning something else

`main` takes a function that turns a session into one or more sequences of tokens. With another function, the same program can train on typed requests instead of speech, for example:

```python
from sd_server.native.train import main

def write(session, folder, codec, views):
    """Yields the spans of a sequence, and for each token its id if it is learned or else IGNORE."""
    ...

main(["my-data/train.jsonl", "runs/typed", "--model", model_dir], write=write)
```

`write_session` in the module is the one for the model format. `views(picture)` gives a name for each view of a picture, in rows. The pixels are cut later, and only on the GPU that learns from them.

## What was checked

All checks used real desktop screens and synthetic speech in English and Chinese. In the first three, each session had one click and was 4 to 9 seconds long.

- **It can learn sessions completely.** Every one of the 439 learned tokens in 24 sessions became the first choice, after 45 updates with one view and 60 with nine.
- **The exported model gives the same answers.** In a new process, all 439 first choices were the same again. This held for the whole session at once and step by step as in serving, with the LoRA beside the weights and merged into them.
- **Step by step stays close on new sessions too.** Another LoRA was trained on 160 sessions and read back on 69 that it hadn't seen. Step by step, 1 of 1,293 choices was clearly different from training with the last layer in float32, and 16 with bf16. Clearly different means that training finds the choice less than 60% as likely as its own.
- **It doesn't matter how many layers are computed twice.** With PyTorch limited to repeatable algorithms and without compiled layers, four updates with all layers computed twice had the same losses and gradients to the last digit as with only as many as necessary.
- **Compiled layers learn the same.** Nine runs learned the same 408 sessions in 51 updates. The loss over all updates was 0.3081 to 0.3083 in the three with compiled layers, and 0.3079 to 0.3103 in the six without.
- **The gradient of one update depends a lot on rounding, with or without compiled layers.** For four updates of eight sessions, it was 24% to 50% away from the one in float32 with compiled layers, and 23% to 51% without. The same sessions in other batches changed it by 4% to 56%. The nine runs above show that this evens out.
- **Two GPUs learn the same as one.** Over the first 60 updates of the same run, no line of the two logs differed by more than 0.8% in the loss. Dropout is drawn separately on each GPU, so they can't be equal.
- **The resampler learns what it should.** Its gradient was compared with one computed in float32 through the base model's own code: both had a size of 4.14, and the angle between them was 1.9 degrees. Two GPUs had the same gradients as one, except for rounding. A run that was killed after two of three updates and went on ended with the same weights as one without a break, bit by bit. All of this was without compiled layers, and the last two with repeatable algorithms.
- **Training, the reference and the real-time service see the same with a trained resampler.** For 12 screens, their vectors differed by 2% to 3% in the middle case, which is the rounding of bf16. With the resampler of the base model it was as much. Training had changed the vectors by 30%. Read back second by second on 57 sessions, 6 of 4,279 choices were clearly different from training.

These checks show that the program works, not that the model can use a computer. After training on 160 sessions, only 17% of the digits in new clicks were right.

Two earlier experiments used other programs and formats: [LoRA with one view per screen](research/explore-e-sft.md) and the [first updates with steps of 0.2 seconds](research/first-lora-updates.md).

## What is missing

- **Use from the macOS app.** The [real-time service](serving.md) runs the result, but isn't connected to the app yet. For now it can do [tasks on isolated desktops](../server/README.md#tasks-for-a-trained-model).
