# Serving

[`realtime.py`](../server/src/sd_server/native/realtime.py) runs the model in real time. Every second it takes in what the user said and, if it has changed, the screen in full resolution. The model's answer has to be complete before the next second is over. It runs on [SGLang-Omni](https://github.com/sgl-project/sglang-omni) 0.3.0.

The [model format](design/model-format.md) decides what the model sees and what it may write, as in training. [`stream.py`](../server/src/sd_server/native/stream.py) is the reference: it has the same calls and the same answers, but runs on the base model's own code and is slower.

There is no connection to the macOS app yet. The service can do [tasks on isolated desktops](../server/README.md#tasks-for-a-trained-model).

## Before you start

- **Packages:** `sglang-omni[minicpm-o]==0.3.0` on Python 3.12. It brings SGLang 1.0.0, PyTorch 2.14.1 and Transformers 5.19.0. Training needs other versions, so give the service an environment of its own. The server package doesn't have to be installed there: `PYTHONPATH=tools:src` from `server/` is enough. The service checks the version of SGLang-Omni, because it replaces parts of it.
- **Compilers:** GCC with the Python headers, ninja and nvcc 13.0. One package is built while it installs, and SGLang builds some of its GPU code the first time it runs.
- **Base model:** the same folder as for [training](training.md#before-you-start). Loading it runs Python code from that folder, so check the code first and run without a network connection.
- **A checkpoint** from training, with `format.json` and `adapter/`. Without one, the base model runs untrained.

## Run it

For tasks on a desktop, add `--realtime` to the [command for the model](../server/README.md#tasks-for-a-trained-model). In a program of your own:

```python
from pathlib import Path
from sd_server.native.realtime import load

engine = load(model_dir, Path("runs/first/final"))  # takes 30 to 50 seconds
engine.start()
step = engine.step(sound, screen, result, send)     # once a second
engine.stop()
```

| | |
|---|---|
| `sound` | One second at 16 kHz, as float32 samples from -1 to 1 |
| `screen` | A PIL image if the screen has changed, otherwise `None`. `ScreenTimer` in the format module decides when one is due |
| `result` | What the desktop said about the last action, if it has answered |
| `send` | A function that gets an action as soon as it is complete, while the model may still be speaking. If it returns `False`, the action didn't leave, and the model is told in the next second |
| `step` | What the model wrote: `step.reply` has the thought, the action and the speech |

`Service` holds the model, and each `Engine` on it is one session. For [several sessions at once](#several-sessions-at-once), make a `Service` with `sessions=2` or more and use each engine in a thread of its own.

The model always writes its first choice. For letting it practice, `engine.start(sampling=Sampling())` draws at random what it does, when, and what it says or types in this session. It draws from all tokens, not only from the likely ones, so that a training can calculate the same chances again. Each step then also has `odds`, the logarithm of the chance of every token that it wrote. Never use this for a score. In [tasks on desktops](../server/README.md#tasks-for-a-trained-model), `Remote.start` takes the same `Sampling`, so runs with and without it can share a service.

A trained model is quite sure of what it does, so a low temperature changes little. In 40 recorded tasks, a temperature of 1 changes 9% of the seconds and 68% of the tasks, if only the most likely 95% can be drawn. With 0.7 and the most likely 80%, it is 4% and 42%.

Points on the screen stay the first choice, because a neighbouring digit can miss the target. That is enough for practice in which a program takes over after a mistake. **Reinforcement learning has to draw the first two digits of each number as well,** with `Sampling(digits=2)`. Otherwise a task that begins with a click in the wrong place almost never goes right. We drew the first action of 244 desktop tasks 24 times each, all of them tasks that have to begin with a click:

| Digits of a point | First choice right, 162 tasks: share of draws that are right too | First choice wrong, 82 tasks: right at least once in 8 draws |
|---|---|---|
| All first choice | 86% | 4% |
| The first two drawn, the last one first choice | 67% | 41% |
| All drawn | 64% | 35% |

The last column is calculated from the share of right draws in each task.

**To go through a session again,** give the model the tokens that it wrote in that second, `engine.step(sound, screen, result, send, given=earlier.ids)`. It writes them whatever it would choose. With the same sound, screens and results, it then has the same history as before, and without `given` it goes on by itself. Somebody else can also take a step for it. `given` then has the tokens of `engine.codec.encode_reply(reply)`.

## What it does

- **Only what is new goes through the model.** What it has computed for everything before stays in GPU memory.
- **A session goes on when its context is full.** Then the [old screens are taken out](design/model-format.md#a-full-context), and the model has to read the rest of the history again. The service does this in advance, while no unit is waiting. See [When the context is full](#when-the-context-is-full).
- **Each token passes the [format's rules](design/model-format.md#what-the-program-around-the-model-does) before the model goes on from it.** So an action leaves as soon as it is complete, and what breaks the form never gets into the history. SGLang-Omni's own rules for the base model are not used.
- **Screens are cut on the GPU.** The pixels are the same as from the base model's own code. A 1920x1080 screen takes 2 ms instead of 52.
- **Only the pictures that changed are encoded again.** On our desktops, 54% of the pictures of a new 1920x1080 screen are the same as in the one before, pixel by pixel. All of them still go into the history.
- **No help from the graphics driver between two answers.** One process takes in sound and screens, and another runs the decoder. The vectors go from one to the other through host memory. So the service goes on while [other programs](#other-programs-on-the-machine) keep the driver busy.
- **The LoRA is added to the weights while the model loads.** If the checkpoint has a [resampler of its own](training.md#training-the-resampler-too), it takes the place of the base model's, and the service prints the SHA-256 of its file. It doesn't start if SGLang-Omni has loaded a decoder without the LoRA, or encoders without the resampler.
- **The last layer runs in float32,** as in training.
- **The base model can forget.** It was trained on short histories. `window=(8000, 6000)` drops the oldest seconds once a history is longer than 8,000 tokens, until 6,000 are left. A trained model doesn't need this.

## Speed

An answer has to be complete one second after its input, or the next one starts late. **In 45 minutes with a new 1920x1080 screen in a random fifth of the seconds, and in 15 minutes with a new one every second, no answer took longer than 370 ms.**

The times are in milliseconds, from the end of a second of sound to the complete answer. A 1920x1080 screen is nine pictures: an overview and eight tiles.

| Run | Seconds | Median | 95% | 99% | Longest |
|---|---|---|---|---|---|
| 45 minutes, sound only | 2,155 | 28 | 250 | 256 | 310 |
| 45 minutes, sound and a new screen | 545 | 119 | 341 | 351 | 370 |
| 15 minutes, a new screen every second | 900 | 118 | 248 | 351 | 365 |

These two runs used the untrained base model with a window of 8,000 tokens. It never acts, so most answers are short. The slowest case is a new screen and an answer that uses all 48 tokens the format allows:

| Tokens in the history | Seconds | Median | Longest |
|---|---|---|---|
| 15,000 | 30 | 758 | 769 |
| 24,000 | 30 | 806 | 811 |
| 39,000, almost the whole context | 30 | 876 | 944 |

**This is why the format allows 48 tokens.** An earlier version allowed 152, and such an answer took 2.2 seconds.

With a trained model on 1280x720 desktops, an answer with an action took 270 ms at the median and never more than 347 ms.

All this is on one RTX PRO 6000 GPU with 96 GB that did nothing else.

### Several sessions at once

**One GPU works in time for eight sessions on our own web tasks, and for four on LibreOffice at 1920x1080.** It depends on how often the model acts and on how long the histories are. Each token of an answer takes a pass through the model, and the longer the history, the slower the pass.

#### Web tasks

We played 118 recorded desktop tasks in real time, each session in an order of its own. A trained model decided what to do, and each action got its result a second later. The screens were scaled to 1920x1080, and about four in ten seconds brought a new one. Every task started a new session, so the histories were short.

| Before an action | Sessions | Minutes | Answers | Median | 99% | Longest | Late |
|---|---|---|---|---|---|---|---|
| nothing | 2 | 2 | 229 | 31 | 422 | 479 | 0 |
| | 4 | 2 | 461 | 38 | 470 | 612 | 0 |
| | 6 | 2 | 678 | 118 | 635 | 746 | 0 |
| | 6 | 10 | 3,451 | 76 | 638 | 833 | 0 |
| | 6 | 10 | 3,468 | 44 | 592 | 806 | 0 |
| | 8 | 10 | 4,649 | 58 | 563 | 799 | 0 |
| | 8 | 10 | 4,631 | 58 | 556 | 776 | 0 |
| a sentence | 4 | 10 | 2,300 | 37 | 693 | 909 | 0 |
| | 4 | 10 | 2,310 | 33 | 658 | 860 | 0 |

Each of the 1,402 actions had a sentence, with 8 tokens at the median and 18 at most. In training they had up to 20. We didn't measure five sessions with them. In a simulation from the recorded times, 3 of 24 runs of ten minutes had a late answer.

With eight sessions, only [the pictures that changed](#what-it-does) were encoded again. The other rows are from before, when a new screen always took the whole work, and eight sessions had six late answers in two minutes.

**Start several sessions a few seconds apart.** If all begin at once, their first actions come at the same time. In an earlier run with eight sessions that took up to 911 ms, six seconds after the start.

**With eight real desktops of 1280x720, no answer was late either.** A trained model did 208 tasks in 11 minutes on one GPU. Of the 4,457 answers, the longest took 861 ms.

**The service needs few processor cores.** With eight sessions and the recorded tasks it used 1.3 on average, and at most 3.7 in any tenth of a second. We also ran eight sessions for ten minutes with only 8 cores. None of the 4,650 answers was late, and the longest took 842 ms.

If the model writes a sentence before each action, four sessions are in time.

#### LibreOffice

A model that works in LibreOffice acts more often. In 113 OSWorld tasks on real desktops of 1920x1080, a trained model acted in half of the seconds, and a third brought a new screen. The histories get longer, too: 19 of the 113 tasks filled the whole context.

| | Sessions | Minutes | Answers | Median | 99% | Longest | Late |
|---|---|---|---|---|---|---|---|
| Real desktops | 6 | 34 | 9,432 | 211 | 875 | 1,536 | 45 |
| Played back | 3 | 10 | 1,794 | 275 | 734 | 911 | 0 |
| | 3 | 10 | 1,795 | 131 | 642 | 752 | 0 |
| | 4 | 10 | 2,392 | 257 | 720 | 897 | 0 |
| | 4 | 10 | 2,389 | 243 | 679 | 826 | 0 |

For the playback we took 84 of these runs, with their screens, results and answers in the same seconds. Each session went on for six minutes, as long as a task may take, and filled its context up to five times.

**Four sessions are close to the limit.** A drag or a double click has 19 to 28 tokens, and it takes up to 0.9 seconds when several sessions write one at once. In a simulation from recorded times, 91 of 100 runs of ten minutes with four sessions had no late answer, and 98 of 100 with three. Its error is 4 to 8 ms at the median, and up to 48 ms for the longest answer of a run.

With four sessions, only [the pictures that changed](#what-it-does) were encoded again. The other rows are from before.

### When the context is full

The history loses its old screens, and the model has to read the rest again from the start, 10,000 to 20,000 tokens. Reading 10,000 takes about 0.4 seconds, and no session gets an answer meanwhile. So the service reads them in advance:

- **Each session has a second one in the decoder.** While no unit is waiting, it reads what will be left, about 500 to 1,000 tokens at a time. A unit that arrives meanwhile waits for one such part, 38 ms at the median and 98 ms at most. The session with the longest history goes first.
- **When the context is full, the two change places.** With a new 1920x1080 screen every second, that was after 65 seconds. The answers right after it took 122 and 120 ms, instead of 544 and 553 ms without reading ahead.
- **All sessions share the memory for this,** as much as two contexts take. If it is used up, a session reads the rest when it is due, and that answer may be late.

### Other programs on the machine

**While a large program ends, everyone on the machine who needs the graphics driver has to wait, whatever card they use.** The driver gives back the memory of the program. When a training on two other cards ended, no call to the driver came back for 1.7 seconds. Work on the GPU, the processors, the memory and the disk went on as usual in that time.

Most of the wait is for host memory that the program has pinned, as PyTorch does with `pin_memory=True`:

| The program that ends holds | Others wait |
|---|---|
| 84 GB of GPU memory | 0.14 to 0.21 s |
| 1 GB of GPU memory and 32 GB of pinned memory | 1.33 s |

**The service doesn't need the driver between two answers.** An earlier version did, because it passed the vectors from one process to the other in GPU memory. We ran both side by side on the same card, one session each, while other programs ended:

| What ended | Others waited | Longest answer, earlier version | Longest answer, now |
|---|---|---|---|
| A program with 40 GB of pinned memory, eight times | 2.6 to 2.8 s | 3,070 ms | 429 ms |
| A training on four other GPUs with `pin_memory=True` | 1.5 s, then 6.1 s | 5,387 ms | 229 ms |

The earlier version was late 22 times and the present one never.

Other programs on the GPU still have to wait. So a program should not pin much memory, or give it back with `torch._C._host_emptyCache()` before it ends. Our [training](training.md) doesn't pin any.

**Many containers at once block Podman, not the service.** We asked for 2, 5, 10 and 15 new containers a second beside the service, each with a browser. No answer was late, and the longest took 416 ms. But Podman managed only about five a second. The others waited for its lock, and so did every other Podman command of the same user, some for more than 20 seconds. So start desktops one after the other.

**Once the services on four GPUs were slow at the same moment, and we don't know why.** It lasted about five seconds. In an earlier run with eight sessions, 6 of 4,622 answers were late then, and the longest took 1,440 ms. About twelve containers a second were starting on that machine, more than twice as many as in our test.

## Memory

| | GPU memory |
|---|---|
| One session with the whole context of 40,960 tokens | 34 GB |
| Four sessions | 59 GB |
| Eight sessions | 84 GB |
| One session with a window of 8,000 tokens | 24 GB |

Each session has room for its whole context, and there are up to two more contexts for [reading ahead](#when-the-context-is-full).

It doesn't grow with time. In the 45-minute run it was the same after 10 minutes and at the end. The process that takes in sound and screens has a limit, 4 GB and half a GB more for each session. It encodes the sound of all sessions in one block that grows every second, and without a limit PyTorch kept a block of every size, 15 GB in all after five minutes with eight sessions.

## Same answers as the reference

We read back what the service had written through the reference, with the same sound and pictures. A token misses if the reference finds it less than 60% as likely as its own first choice. The [limit](design/model-format.md#the-same-choices-in-training-and-serving) is 1%.

| Run | First tokens | Missed | Later tokens | Missed |
|---|---|---|---|---|
| 45 minutes | 2,700 | 1 | 6,224 | 1 |
| 15 minutes, a new screen every second | 900 | 1 | 1,152 | 1 |
| Six tasks on a desktop with a trained model | 211 | 0 | 600 | 0 |
| 60 recorded tasks with a trained model, six sessions at once | 1,348 | 0 | 3,820 | 4 |

In every second of the two long runs, both had read the same number of tokens before the answer.

After a change to `realtime_stages.py` or another version of SGLang-Omni, run the tests that need the model:

```bash
SD_MINICPM_MODEL="$MODEL_DIR" python -m pytest -m gpu tests/test_native_realtime.py tests/test_native_screens.py
```

One of them starts the service with a LoRA that changes the model's first choice, because a LoRA without any effect gives no error.

## What is missing

- **A connection to the macOS app.**
- **Sessions without an end.** Sound and text always stay in the history. After 25 to 40 minutes they fill the context alone, and the session ends.
- **Units of another length.** SGLang-Omni only takes one second.
- **A voice.** Speech comes out as text.
