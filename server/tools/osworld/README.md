# OSWorld

Runs tasks of [OSWorld](https://github.com/xlang-ai/OSWorld) in real applications on our [Ubuntu desktop](../desktops/README.md#the-ubuntu-desktop), with a user who asks for them aloud. OSWorld's own code sets each task up and checks it.

**This is for testing only.** Nothing that starts from an OSWorld task or file may be used for training, and that includes logs and screenshots.

So far, the LibreOffice Calc tasks work.

## Set it up

OSWorld is not part of this repository. Get a copy of its code and of its files, both under the Apache License 2.0, at these versions:

| What | Commit |
| --- | --- |
| [Code](https://github.com/xlang-ai/OSWorld) | `824274da89357f35f0be3d2dcb5c1f568c0ebf80` |
| [Files](https://huggingface.co/datasets/xlangai/ubuntu_osworld_file_cache) | `e28460ae734cb1b33901d232cef8747c20ccd677` |

Then build the two images. They take 3 GB of disk together. All commands here start in `server/`.

```bash
export PYTHONPATH=tools:src
python -m desktops build ubuntu
python -m osworld build
```

## Run a task

```python
from pathlib import Path

from desktops.voice import load as load_clips
from osworld.exam import run
from osworld.tasks import Copies, load

copies = Copies(Path("OSWORLD_CODE"), Path("OSWORLD_FILES"))
task = load(copies)["libreoffice_calc/6e99a1ad"]
print(run(task, copies, agent, "episode.jsonl", clips=load_clips("CLIPS", [task.utterance])))
```

`agent` is the same kind of function as for [our own tasks](../desktops/README.md#connect-a-model), and `run` returns OSWorld's score from 0 to 1. Some tasks cannot be done, and their right answer is to log `model.status` with `impossible`.

The user says OSWorld's instruction word for word. [`spoken.json`](spoken.json) has other words for tasks whose instruction is hard to say, such as "A one to B one" for `A1:B1`. Claude wrote them. `python -m osworld lines TASKS` prints what the user says in these tasks, as requests for [`python -m voices.speak`](../voices/speak.py).

## Show that the checks can be trusted

```bash
python -m osworld prove libreoffice_calc/ --code OSWORLD_CODE --files OSWORLD_FILES --out PROOF --at-once 12
```

This scores each task twice, on two new desktops. Nothing is done on the first, so the score must be 0. The second gets the right answer and must score 1. The right answer is OSWorld's own correct file in place of the one to change, or `impossible` for a task that cannot be done. `PROOF` gets a picture of every start and end, what OSWorld's code reported, and `results.jsonl`.

LibreOffice opens the correct file and saves it again before the check looks at it, as it does with the user's file. So this also shows that the check accepts what our version of LibreOffice writes.

## What runs where

OSWorld's code comes from outside, so it never runs on the machine itself.

- **The desktop** has the applications. While a task is set up or checked, it also runs the server through which OSWorld copies files and opens programs. This server carries out any command, so it is stopped before the user starts to speak and started again only for the check. The model has nothing but the mouse and the keyboard.
- **The check container** has the rest of OSWorld's code and the correct files. It shares a network with this one desktop that nothing else is on. The desktop cannot see its files.

Where OSWorld would download a file, it gets the one from the copy.

## What is different from OSWorld

- The screen has 1280 x 720 pixels instead of 1920 x 1080.
- The applications run in a container instead of a virtual machine, so there are no system services.
- OSWorld's image recognition for text, `easyocr`, is left out, because its weights come as pickles, which can run code when they are opened. One task needs it, `multi_apps/02ce9a50`.

## Run the tests

```bash
OSWORLD_CODE=... OSWORLD_FILES=... python -m pytest -m container tests/test_osworld.py
```
