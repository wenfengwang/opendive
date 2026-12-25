# Training

[`train.py`](../server/src/sd_server/native/train.py) teaches the model to answer as the [sessions](design/session-file.md) in a list do. The base model is MiniCPM-o 4.5. Training adds a small set of weights to its language part, a LoRA, and changes nothing else. The encoders for sound and pictures stay as they are.

It runs on one GPU. Several GPUs and sessions of several minutes are [still missing](#what-is-missing).

## Before you start

- **Packages:** the server package, PyTorch and torchaudio 2.8.0, Transformers 4.51.0, minicpmo-utils 1.0.6, Accelerate, and PEFT 0.22.0.
- **Base model:** a folder with [openbmb/MiniCPM-o-4_5 at revision `fb09628`](https://huggingface.co/openbmb/MiniCPM-o-4_5/tree/fb09628e98b1f55d8d5b863e0eccfcdd11bff499). Loading it runs Python code from that folder, so check the code first and train without a network connection.
- **Sessions:** a list for training and, if you like, a second one to watch. [Check them](design/session-file.md#using-the-module) before a long run.

## Run it

```bash
python -m sd_server.native.train my-data/train.jsonl runs/first --model "$MODEL_DIR" --watch my-data/dev.jsonl
```

This learns every session twice and puts the result in `runs/first/final`. These options matter most, and `--help` lists the rest:

| Option | Default | Meaning |
|---|---|---|
| `--max-views` | 9 | What the model sees of a screen. `1` is only the overview, `9` adds up to eight tiles in full size |
| `--passes` | 2 | How many times each session is learned |
| `--first` | all | Use only this many sessions from the start of the list |
| `--watch` | none | Sessions whose loss is logged but not learned |
| `--positions` | 4000 | How much goes through the model at once. It decides the [memory](#speed-and-memory) and doesn't change what is learned |
| `--learning-rate` | 0.0001 | Highest learning rate |
| `--rank` | 32 | Size of the LoRA |
| `--seed` | 0 | Decides the first LoRA weights, the order of the sessions and the dropout |

## What it does

- **It learns what the model writes:** waiting, thoughts, actions and speech. Sound, screens and results are only read. The [model format](design/model-format.md) says which tokens these are.
- **An update takes eight sessions.** Its loss is the average over all their learned tokens, so each token counts the same.
- **A pass takes each session once, in an order of its own.** The order depends only on the seed and the number of sessions, so runs with one view and with nine see the same order. The last update of a pass can be smaller.
- **Sound is encoded second by second, as in a live session.** Encoding a whole recording at once gives other vectors.
- **The last layer runs in float32.** Serving has to do the same. In bf16 the scores for coordinates are so coarse that several digits tie, and the model picks other points.

## Output

```text
runs/first/
  run.json       base model, format, lists with their hashes, settings, hash of the code
  log.jsonl      one line every 10 updates, and one for each look at the watched sessions
  checkpoints/   the last two, deleted at the end
  final/
    adapter/     the LoRA in PEFT format, not merged into the base model
    format.json  settings of the model format
    run.json
```

A line of the log counts the learned tokens since the line before, all together and by kind: `waiting`, `action start`, `coordinates`, `typing`, `speech` and `other`. `right` is the share that was the model's first choice. This one is shortened:

```json
{"step": 40, "of": 40, "learned": {"all": {"tokens": 302, "loss": 0.645, "right": 0.772}, "coordinates": {"tokens": 91, "loss": 2.071, "right": 0.242}}}
```

It also has the learning rate, the size of the gradient, sessions and positions per second, the share of time spent waiting for data, the highest memory use and the hours so far.

The watched sessions are looked at before the first update, every 200 updates and at the end. `sessions_all_right` is the number of sessions in which every learned token was the first choice.

## Stopping and going on

The program writes a checkpoint every 30 minutes. Run the same command again after an interruption, and it goes on from the last one. It refuses to go on if the lists, the settings or the code have changed.

Some GPU algorithms add numbers in a different order each time, so two runs with the same settings are never quite equal. Without an interruption, the losses in two logs differed by up to 2.6%. A run that was killed and went on differed from them by no more than that. With PyTorch limited to repeatable algorithms, the logs of an interrupted run and an uninterrupted one were identical.

## Speed and memory

Measured on one RTX PRO 6000 with 96 GB, with eight sessions of 8 seconds in each update, one screen in each session, and the default settings:

| | Positions in a session | Sessions per second | Highest memory use |
|---|---|---|---|
| One view | 381 | 13.9 | 51 GB |
| Nine views | 909 | 4.8 | 57 GB |

A position is one token or one vector of a picture or sound. A waiting second takes 13, a view about 66 and the system prompt 198.

The model takes about 20 GB, and each 1,000 positions that go through it at once another 10 GB. On a smaller GPU, lower `--positions`. A session is never split, so the longest one has to fit.

## Learning something else

`main` takes a function that turns a session into tokens. With another function, the same program can train on typed requests instead of speech, for example:

```python
from sd_server.native.train import main

def write(session, folder, codec, views):
    """The spans of a session, and for each token its id if it is learned or else IGNORE."""
    ...

main(["my-data/train.jsonl", "runs/typed", "--model", model_dir], write=write)
```

`write_session` in the module is the one for the model format.

## What was checked

All checks used real desktop screens, synthetic speech in English and Chinese, and one click in each session. The sessions were 4 to 9 seconds long.

- **It can learn sessions completely.** Every one of the 439 learned tokens in 24 sessions became the first choice, after 45 updates with one view and 60 with nine.
- **The exported model gives the same answers.** In a new process, all 439 first choices were the same again. This held for the whole session at once and step by step as in serving, with the LoRA beside the weights and merged into them.
- **Step by step stays close on new sessions too.** Another LoRA was trained on 160 sessions and read back on 69 that it hadn't seen. Step by step, 1 of 1,293 choices was clearly different from training with the last layer in float32, and 16 with bf16. Clearly different means that training finds the choice less than 60% as likely as its own.

These checks show that the program works, not that the model can use a computer. After training on 160 sessions, only 17% of the digits in new clicks were right.

Two earlier experiments used other programs and formats: [LoRA with one view per screen](research/explore-e-sft.md) and the [first updates with steps of 0.2 seconds](research/first-lora-updates.md).

## What is missing

- **Several GPUs.**
- **Sessions of several minutes.** By the numbers above, a GPU with 96 GB has room for sessions of about 7,000 positions. With nine views and a new screen every five seconds, that is less than a minute. A session longer than the 40,960 positions of the context is refused.
- **Serving.** The [server](../server/README.md) still reads an earlier layout and can't load the result yet. The [evaluation](../server/README.md#tasks-for-a-trained-model) can, and lets it do tasks on a desktop.
