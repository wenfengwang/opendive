# Sessions in real desktop programs

Records [training sessions](../../../docs/design/session-file.md) in the programs that people really use: VS Code, GIMP, VLC, Thunderbird, and a hundred others from Ubuntu's archive. A voice asks for something. A program then does it with the mouse and the keyboard, at the pace of the model, on a [desktop](../desktops/README.md) without a network. The recording counts only if the user's settings and files say afterwards that this was done and nothing else.

## Build the desktops

It takes rootless podman and Python 3.12 with numpy. All commands here start in `server/`.

```bash
export PYTHONPATH=tools:src
python -m desktops build ubuntu
python -m desktops build ubuntu-four
python -m desktops build ubuntu-hundred
```

| Image | Programs | Size |
| --- | --- | --- |
| `ubuntu-four` | VSCodium 1.91.1, GIMP 2.10.30, VLC 3.0.16 and Thunderbird 140.7.1 | 3.2 GB |
| `ubuntu-hundred` | the same four and [a hundred others](programs.tsv), each with its version and license | 7.5 GB |

They come from Ubuntu's archive as it was on one fixed day, and VSCodium from its own releases. The programs of the [exam in applications that no training has shown](../unseen_programs/README.md) are in neither image. The second recipe also keeps them from coming in as a part of something else.

## Record

```bash
python -m desktop_programs meant asked.jsonl tasks.jsonl --model gemma.sock --name gemma --at-once 24
python -m desktop_programs record tasks.jsonl RUNS --image ubuntu-four --starts STARTS --clips CLIPS --tokenizer "$MODEL_DIR/tokenizer.json" --at-once 20
python -m desktop_programs sessions tasks.jsonl RUNS SESSIONS first --clips CLIPS --tokenizer "$MODEL_DIR/tokenizer.json" --at-once 20
python -m desktop_programs check SESSIONS/first.jsonl RUNS --at-once 20
```

- `meant` leaves out tasks whose request doesn't tell which program is meant while another window is in front, or none. "Rename the archive folder" fits the file manager that everybody sees better than the mail program behind it. An open-weight model gets the list of what is open and the request, and has to find the right program three times out of three. `record` takes no such task that has not been through this.
- `record` starts one desktop after the other, up to `--at-once`, and records 15 tasks on each. If it is stopped, the same command goes on with the tasks that are left.
- `sessions` makes the list `SESSIONS/first.jsonl` of all recordings that are right, and names the others. What is different after three tasks that want different things is taken for something that the program writes down by itself.
- `check` looks at every session for things that nobody should learn. [`checks.py`](checks.py) says which.
- `CLIPS` are folders that `python -m voices.speak` has written. The name of a clip is the `id` of its task.

### Let a model do them

A trained model can also do the tasks alone, for practice or to be measured. Then a program has to know from the settings and files alone whether a task has been done. First find out for which of the tasks from `meant` it can. This needs no model:

```bash
python -m desktop_programs gates tasks.jsonl GATES --starts WORLDS/starts --functions functions.jsonl --at-once 20
cp GATES/usual.json WORLDS
python -m desktop_sessions try GATES/passed.jsonl TRIES --sockets runs/a/link runs/b/link --worlds WORLDS --clips CLIPS --ways t1d2=4
```

A task gets into `passed.jsonl` only if it passes three gates:

1. **Again.** The steps of the task are done twice, each time from the same beginning. Both times everything in `changed` has to be different, and both times the same.
2. **Nothing.** The program is opened and closed, and nobody does anything. The task must not count as done.
3. **Beside.** Another function of the program is used instead. The task must not count as done after the one next to it, nor after any other that is known, unless that one sets exactly the same.

`gates.tsv` says which gate each of the other tasks failed, and why. Each line of `functions.jsonl` is one function of a program: `program`, `start`, `call` (its name), `kind`, the `steps` to it and what it has `changed`. The tasks need the `image` of their program, too.

A try is right if everything in `changed` is as it should be and nothing else is different ([`judge.py`](judge.py)). Four things don't count:

- What the right way changes as well (`besides`, which `gates` adds to the task). Many dialogs write down all of their settings when they are closed. What comes with several other functions as well is therefore taken out of `changed`. If the right way also changes the user's own files and the task doesn't say so, the task is left out.
- What the programs write down by themselves (`usual.json`). A model that looks for a function also opens other pages of the settings and other programs from the dock, so `gates` opens and closes each of them once without setting anything.
- Logs, the places of windows and the widths of columns.
- Whether a letter is a capital. Nobody can hear that.

The limits of a try are those of the exam on OSWorld: 360 seconds, 100 actions, and 30 seconds without an action.

### Tasks

Each line of `tasks.jsonl` is one task:

```json
{"id": "code-minimap-1", "program": "code", "kind": "set", "lang": "en", "request": "Hide that tiny preview of the file at the right.", "says": false,
 "sources": [{"name": "Qwen/Qwen3.6-35B-A3B-FP8", "version": "c653bba46dfa06e9658dcc0b0dc87fe4685f14a2", "license": "Apache-2.0", "item": "code-minimap-1"}],
 "start": "code-0", "view": "front", "place": {"full": true},
 "steps": [{"role": "menu item", "name": "View"}, {"role": "menu item", "name": "Appearance"}, {"role": "check menu item", "name": "Minimap"}],
 "changed": {".config/Code/User/settings.json: editor.minimap.enabled": [null, false]}}
```

| Field | What it says |
| --- | --- |
| `steps` | The way there. [`steps.py`](steps.py) has everything that a step can say. |
| `changed` | What is different in the settings and files afterwards, as `[before, after]`. `"*"` stands for any new value. [`kept.py`](kept.py) gives every value a name that can be read. |
| `look` | For what no file tells: the `path` to the thing that a setting is set with, the `control`, and how it has to stand (`want`). It is looked up in the program before that is closed. |
| `view`, `place`, `cover` | The program is in `front`, `covered` by the window of another one (`cover` has its `command` and `place`), `hidden`, or still `closed`. Its window fills the screen or lies anywhere in any size. |
| `meant` | The request tells which program is meant although that is not in front. `python -m desktop_programs meant` writes this. |
| `astray` | Wrong places in which somebody looks first: before which step (`at`), how each is opened (`open`), and how it is left again (`leave`). |
| `dead` | A step that has no effect, before the right one: `at`, `how` (a list of `beside`, `chosen`, `off`, `single` and `write`), and how many `times`. |
| `then` | What the same user asks for afterwards, as tasks of their own with clips in the same voice. Everything is checked at the end, so none of them may undo an earlier one. `quiet` says for how many seconds nobody may speak before it is done, and a step with `"undo": false` can't be taken back. |
| `says` | Whether the request names the function as the program does. |
| `sources` | The models that wrote the request and checked it, each with its version and license. |
| `source` | Name, version, license and item of the program, if it is not one of the four. |

### Starts

`STARTS` has a folder for each `start` of a task:

- `home` and `settings`: the user's files and settings. `{"ask": "start"}` in [`inside.py`](inside.py) saves them from a desktop.
- `start.json`: `name`, the `command` that opens the program, the keys that save everything (`saves`), how many seconds it needs to close (`closes`), the steps that close what it shows at every start (`greets`), and commands that run beside it (`beside`).
- `idle.json`: what is written down when the program is only opened and closed. `idle` in [`stage.py`](stage.py) finds that out.

## What is in the sessions

- **The user begins at any time.** In 40% of the sessions the first word comes within half a second, and in the others after up to 6 seconds. A second request comes 1 to 12 seconds after the end of the first task.
- **An action goes out in the second in which the request ends**, and the next one as soon as the screen shows the outcome. What can't be taken back, such as sending a letter, waits for a full second of quiet, and those seconds are marked with `held`.
- **Wrong places count only half.** The click that opens one has `"learn": false`. Closing it and going elsewhere is learned.
- **A step without effect** and the one to five quiet seconds after it have `"learn": false`. The next step is always another one, and it is learned.
- **Nobody learns to wait for nothing.** Once a picture shows what a step has done, further quiet seconds have `"learn": false`, and so has any wait of more than three seconds for a picture that stays the same.
- **The end comes only when the outcome is on the screen.** While a report is still being filled in or a filter is at work, the model waits. What moves by itself, like a film or a clock, is no reason to wait. If anything else doesn't stop changing, the end comes after six seconds.
- **A click fits the picture that the model got.** If a list has moved since then, the click waits for the next picture.
- **The dock has other programs in another order in every session** (`dock` in the session's `info`), so no icon can be found by its place. A click on the dock goes where the desktop says that the icon is.
- What is open or selected already isn't clicked again on the way to a setting. A number is clicked on its digits, away from its buttons for more and less.
- Before a list is scrolled, the pointer goes anywhere on it, but not on a number or a dropdown list, which the wheel would change.
- Positions come from the accessibility service, but the model gets only the pictures, and the mouse pointer isn't in them.

## How the tasks were made

A program went through the menus and windows of every application, tried each setting and command on a desktop of its own, and wrote down what was different afterwards. Open-weight models then wrote what somebody would say who wants just that, and a second one had to find the right function from the request alone. No task comes from OSWorld, and requests that come close to one of its tasks were left out. The scripts for all this are not here yet.
