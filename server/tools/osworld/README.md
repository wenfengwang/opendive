# OSWorld

Runs tasks of [OSWorld](https://github.com/xlang-ai/OSWorld) in real applications on our [Ubuntu desktop](../desktops/README.md#the-ubuntu-desktop), with a user who asks for them aloud. OSWorld's own code sets each task up and checks it.

**This is for testing only.** Nothing that starts from an OSWorld task or file may be used for training, and that includes logs and screenshots.

## The tasks

| Application | Tasks | The correct file passes | Done with mouse and keyboard, it passes | To test with |
| --- | --- | --- | --- | --- |
| LibreOffice Calc | 47 | 44 | 3 | 47 |
| LibreOffice Impress | 47 | 30 | 15 | 45 |
| LibreOffice Writer | 23 | 17 | 5 | 21 |

A task is only used for testing once two things have been [shown](#show-that-the-checks-can-be-trusted): it scores 0 when nothing is done, and there is a way to score 1. For most tasks that way is OSWorld's correct file. Where there is none, or where it fails after our LibreOffice has saved it, Claude did the task with nothing but the mouse, the keyboard and the pictures of the screen.

These four are left out:

- `libreoffice_impress-5c1a6c3d` and `libreoffice_writer-0a0faba3` fail with their own correct files, and we have not found another way to pass.
- `libreoffice_impress-5d901039` asks for a picture that keeps its proportions, but the check wants one with the proportions of the page.
- `libreoffice_writer-adf5e2c3` has the user dictate a reference with a DOI, which nobody can type correctly from hearing it.

## Set it up

OSWorld is not part of this repository. Get a copy of its code and of its files, both under the Apache License 2.0, at these versions:

| What | Commit |
| --- | --- |
| [Code](https://github.com/xlang-ai/OSWorld) | `824274da89357f35f0be3d2dcb5c1f568c0ebf80` |
| [Files](https://huggingface.co/datasets/xlangai/ubuntu_osworld_file_cache) | `e28460ae734cb1b33901d232cef8747c20ccd677` |

Then build the two images. They take 4.6 GB of disk together. All commands here start in `server/`.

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

tasks = load(Copies(Path("OSWORLD_CODE"), Path("OSWORLD_FILES")))
task = tasks["libreoffice_calc-6e99a1ad_en"]
print(run(task, agent, "episode.jsonl", clips=load_clips("CLIPS", [task.utterance])))
```

`agent` is the same kind of function as for [our own tasks](../desktops/README.md#connect-a-model), and `run` returns OSWorld's score from 0 to 1. Beside the log it leaves `episode.osworld.txt` with what OSWorld's code reported, and `episode.files.tar` with the files the user has at the end, which show what else was changed. Some tasks cannot be done, and their right answer is to log `model.status` with `impossible`.

`load` has every task twice, asked for in English (`_en`) and in Chinese (`_zh`). [`requests.json`](requests.json) has what the user says. Claude wrote it from OSWorld's instructions, in words that can be said aloud, such as "A one to B one" for `A1:B1`. Where the check accepts only one answer that the instruction leaves open, such as one shade of blue or one name for a new column, the request says which. `every` has all of OSWorld's tasks in its own words.

To give the user a voice, turn the requests into speech. Each is said by one of the people we keep for testing. This needs a graphics card; [`speak.py`](../voices/speak.py) says how to set it up.

```bash
python -m osworld lines --code OSWORLD_CODE --files OSWORLD_FILES > requests.jsonl
python -m voices.speak requests.jsonl CLIPS
```

## Test a model

```bash
python -m realtime_cost run RUNS --osworld OSWORLD_CODE OSWORLD_FILES --clips CLIPS -- python -m native_eval model "$MODEL_DIR" {links} --checkpoint CHECKPOINT
```

A trained model does all tasks, and a table shows its scores. The [server's README](../../README.md#what-working-in-real-time-costs) explains the command.

## Show that the checks can be trusted

```bash
python -m osworld prove libreoffice_calc --code OSWORLD_CODE --files OSWORLD_FILES --out PROOF --at-once 12
```

This scores each task twice, on two new desktops. Nothing is done on the first, so the score must be 0. The second gets the right answer and must score 1. The right answer is OSWorld's own correct file in place of the one to change, or `impossible` for a task that cannot be done. `PROOF` gets a picture of every start and end, what OSWorld's code reported, and `results.jsonl`.

LibreOffice opens the correct file and saves it again before the check looks at it, as it does with the user's file. So this also shows that the check accepts what our version of LibreOffice writes.

## What runs where

OSWorld's code comes from outside, so it never runs on the machine itself.

- **The desktop** has the applications. While a task is set up or checked, it also runs the server through which OSWorld copies files and opens programs. This server carries out any command, so it is stopped before the user starts to speak and started again only for the check. The model has nothing but the mouse and the keyboard.
- **The check container** has the rest of OSWorld's code and the correct files. It shares a network with this one desktop that nothing else is on. The desktop cannot see its files.

Where OSWorld would download a file, it gets the one from the copy.

## What is different from OSWorld

- The applications run in a container instead of a virtual machine, so there are no system services.
- OSWorld saves the document with ctrl+S before it checks it. LibreOffice ignores that while a list in its sidebar has the keyboard, so we press ctrl+F6 first, which gives the keyboard back to the document.
- OSWorld's image recognition for text, `easyocr`, is left out, because its weights come as pickles, which can run code when they are opened. One task needs it, `multi_apps/02ce9a50`.

## Run the tests

```bash
OSWORLD_CODE=... OSWORLD_FILES=... python -m pytest -m container tests/test_osworld.py
```
