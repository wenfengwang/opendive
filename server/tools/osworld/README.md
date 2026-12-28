# OSWorld

Runs tasks of [OSWorld](https://github.com/xlang-ai/OSWorld) in real applications on our [Ubuntu desktop](../desktops/README.md#the-ubuntu-desktop), with a user who asks for them aloud. OSWorld's own code sets each task up and checks it.

**This is for testing only.** Nothing that starts from an OSWorld task or file may be used for training, and that includes logs and screenshots.

## The tasks

268 of OSWorld's 368 tasks can be used here, each in English and in Chinese. They are in two groups. Tasks of the second group need VS Code, GIMP, VLC or Thunderbird, which the [desktop for training](../desktops/README.md#the-ubuntu-desktop) does not have. `Task.needs_test_desktop` says which group a task is in. **Neither group shows how a model does in a program that is new to it.** We train on public recordings that show these four, and since the fourth main training also on 1,886 sessions of our own ([#116](https://github.com/wenfengwang/opendive/issues/116)). For new programs, there is [an exam of its own](../unseen_programs/README.md).

| Application | Tasks | OSWorld's answer passes | Done with mouse and keyboard, it passes | To test with |
| --- | --- | --- | --- | --- |
| **The desktop for training has these programs** | | | | **173** |
| LibreOffice Calc | 47 | 44 | 3 | 47 |
| LibreOffice Impress | 47 | 30 | 15 | 45 |
| LibreOffice Writer | 23 | 17 | 5 | 21 |
| Chromium | 45 | 3 | 11 | 14 |
| Files, settings and the terminal | 24 | 5 | 16 | 21 |
| Several of these | 66 | 16 | 9 | 25 |
| **Only the desktop for testing has these** | | | | **95** |
| VS Code | 23 | 6 | 12 | 18 |
| GIMP | 26 | 11 | 14 | 25 |
| VLC | 17 | 4 | 11 | 15 |
| Thunderbird | 15 | 0 | 15 | 15 |
| One of these four together with others | 35 | 13 | 9 | 22 |

A task is only used for testing once two things have been [shown](#show-that-the-checks-can-be-trusted): it scores 0 when nothing is done, and there is a way to score 1. For most tasks that way is OSWorld's own answer: a correct file, or, for the 26 tasks that cannot be done, to say so. Where there is none, or where it fails, Claude did the task with nothing but the mouse, the keyboard and the pictures of the screen.

### What is left out

80 tasks need the internet, an account or an extension store. These 20 have other reasons:

- The right result does not pass. `libreoffice_impress-5c1a6c3d` and `libreoffice_writer-0a0faba3` fail with their own correct files, and we have not found another way. `libreoffice_impress-5d901039` asks for a picture that keeps its proportions, but the check wants one with the proportions of the page. `multi_apps-f7dfbef3` gets 0.99999 at most.
- Nothing has to be done. `chrome-99146c54` scores 1 at the start.
- The setup does not work here. `os-5812b315` needs an administrator and `os-b6781586` a system service. `multi_apps-2fe4b718`, `multi_apps-47f7c0ce` and `multi_apps-881deb30` want files from other versions of the dataset. The mail for `multi_apps-c2751594` is only on a mail server. `vlc-5ac2891a` wants an option to be switched off, but its setup only changes the settings file of a VLC that is already open, so the option looks switched off from the start.
- The programs differ. GIMP cannot open the raw photo of `gimp-dbbf4b99`, and the shortcut that `vs_code-ea98c5d7` wants to have removed does not exist in this version.
- They do not suit a spoken request or a run of a few minutes. `libreoffice_writer-adf5e2c3` has the user dictate a reference with a DOI, which nobody can type correctly from hearing it. `multi_apps-185f29bd` and `multi_apps-aceb0368` take about 100 actions or more, and `multi_apps-2373b66a` waits for 30 seconds.
- `multi_apps-82e3c869` asks to recognise a person in photos, and the check of `multi_apps-02ce9a50` needs [`easyocr`](#what-is-different-from-osworld).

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

`agent` is the same kind of function as for [our own tasks](../desktops/README.md#connect-a-model), and `run` returns OSWorld's score from 0 to 1. The check starts 20 seconds after the agent has ended, as in OSWorld's own program, so that the applications can finish what they are doing. Beside the log it leaves `episode.osworld.txt` with what OSWorld's code reported, and `episode.files.tar` with the files the user has at the end, which show what else was changed. Some tasks cannot be done, and their right answer is to log `model.status` with `impossible`.

`load` has every task twice, asked for in English (`_en`) and in Chinese (`_zh`). [`requests.json`](requests.json) has what the user says. Claude wrote it from OSWorld's instructions, in words that can be said aloud, such as "A one to B one" for `A1:B1`. Where the check accepts only one answer that the instruction leaves open, such as one shade of blue or one name for a new column, the request says which. So 32 of the 268 requests say more than OSWorld's instruction, and a score here can't be compared task by task with what others report for OSWorld. `every` has all of OSWorld's tasks in its own words.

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

OSWorld has no correct files for some tasks, such as those that change a setting. Do such a task by hand once and keep the files that the check looks at: with `--answers FOLDER`, `FOLDER/TASK/.config/Code/User/settings.json` is the correct version of `~/.config/Code/User/settings.json` for this task.

## The same tasks on a Mac

```bash
python -m osworld prove libreoffice_calc --code OSWORLD_CODE --files OSWORLD_FILES --out PROOF --mac mac.json
python -m realtime_cost run RUNS --osworld OSWORLD_CODE OSWORLD_FILES --clips CLIPS --mac mac.json --task libreoffice_calc-6e99a1ad_en -- python -m native_eval model "$MODEL_DIR" {links} --checkpoint CHECKPOINT
```

`mac.json` says how to reach [a Mac that has the same programs](../desktops/README.md#a-mac). Tasks run there one after the other.

- **OSWorld's code stays as it is.** It believes that it talks to its own server on an Ubuntu desktop. That server is [`mac.py`](mac.py) here, on the machine with the model, and does the same on the Mac.
- **Most commands run on the Mac as they are.** The programs have their settings where they are on Ubuntu, and [`names.sh`](names.sh) stands in for the programs that only Ubuntu has. The home folder has another name, which `mac.py` replaces.
- **What OSWorld does with the keyboard before a check** goes through the hands of the desktop, with command in the place of control. The model gets no such help.
- **The check container has no network.** Two sockets in a folder take it to that server and to Chromium.

This has been shown for 166 tasks, the ones that [MacArena](https://arxiv.org/abs/2606.06560) also has on a Mac. An Ubuntu desktop stood in for the Mac, reached in the same way and without the names of Ubuntu's programs. Every task scored 0 untouched, and the same 107 passed with OSWorld's answer as without the detour. **What a real Mac does differently, only the same proof on that Mac shows, so run it before any exam there.**

A Mac is on the internet and our Ubuntu desktop isn't.

## Keep training tasks away from the tests

A task for training must not be one of the tests in other words. `near` compares a list that [`ubuntu_tasks`](../ubuntu_tasks) has made with the tests and says which tasks to leave out:

```bash
python -m osworld near TASKS TESTS OUT --others EARLIER_TASKS
```

A program decides this, so that every list is treated alike. A task goes if one of these holds:

- **It calculates the same as a test, or as a part of one.** The formulas are compared by their form: the functions, whether they take a cell, a row, a column or a block, and how they are put together. So `=C2*D2/E2` and `=H9/L9*K9` are the same. The sum of one column doesn't count, because everybody who uses tables needs it.
- **It says the same as a test about the same program.** What many requests have in common, such as "add a column to the right and call it", is taken out first. Otherwise it would hide the rest.
- **Another change it asks for is described like a test**, or it is of a kind that nearly always is. The meaning is compared with [the model and the limits](../../../docs/research/public-data.md#anything-close-to-osworld) that we use for public recordings.

**How well it finds them.** Claude read 104 tasks with formulas and found 15 that were too close to a test. The program was written with these in view. It finds all of them, and 12 more. In a second list of 113, it takes out 28. Claude read the other 85 and found none that should have gone, too.

**It only keeps out what repeats a test.** A task that practises something a test needs too, such as making a heading bold, may stay.

`OUT/drop.txt` has only the ids of the tasks, so it can go to whoever makes them. `OUT/why.jsonl` names the tests, so it can't. Nor can `TESTS`, which is why it is not in this repository. It is a JSON file with

- `texts`: the `id`, the `app` (such as `libreoffice_calc`) and a `text` for every wording of every test
- `formulas`: for each test the formulas that its right result has and its start file doesn't. Where the right result has only numbers, somebody who tests writes down the formula
- `kinds`: the kinds of change that are nearly always too close, each as `[program, command, language]`

## What runs where

OSWorld's code comes from outside, so it never runs on the machine itself.

- **The desktop** has the applications. While a task is set up or checked, it also runs the server through which OSWorld copies files and opens programs. This server carries out any command, so it is stopped before the user starts to speak and started again only for the check. The model has nothing but the mouse and the keyboard.
- **The check container** has the rest of OSWorld's code and the correct files. It shares a network with this one desktop that nothing else is on. The desktop cannot see its files.

Where OSWorld would download a file, it gets the one from the copy.

## What is different from OSWorld

- The applications run in a container instead of a virtual machine, so there are no system services, and nobody can become the administrator. What OSWorld would install while it sets a task up is there already.
- The browser is Chromium instead of Chrome, and VSCodium stands in for VS Code. The user still says "VS Code".
- When OSWorld has started a program, we wait for its window before the setup goes on.
- OSWorld saves the document with ctrl+S before it checks it. LibreOffice ignores that while a list in its sidebar has the keyboard, so we press ctrl+F6 first, which gives the keyboard back to the document.
- OSWorld's image recognition for text, `easyocr`, is left out, because its weights come as pickles, which can run code when they are opened. One task needs it, `multi_apps/02ce9a50`.

## Run the tests

```bash
OSWORLD_CODE=... OSWORLD_FILES=... python -m pytest -m container tests/test_osworld.py
```
