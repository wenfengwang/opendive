# Desktops

Runs one task application or a whole Ubuntu desktop on its own screen, in a container without a network and without privileges. The program that uses it sends mouse and keyboard commands and looks at screenshots. It needs no graphics card.

## Build the images

It takes rootless podman and Python 3.12 with numpy. All commands here start in `server/`.

```bash
export PYTHONPATH=tools:src
python -m desktops build
python -m desktops build ubuntu
python -m desktops build ubuntu --for-training
```

The first image is for our own task applications and takes about 1.2 GB of disk. The second is for the [Ubuntu desktop](#the-ubuntu-desktop) and takes 3.2 GB. The third is the same desktop without the programs that are only for testing. It is part of the second and takes no more disk. The [exam in applications that no training has shown](../unseen_programs/README.md) has a fourth, and there are two more for [recording sessions in real programs](../desktop_programs/README.md). The recipes are in [`images/`](images).

The image name contains a hash of the recipe, so a desktop never starts from an outdated image. If the start fails with `image not known`, build again.

## Start one and send actions

```python
import time

from closed_loop.tasks import TASKS
from desktops.desktop import Desktop

task = TASKS["form_send_en"]
with Desktop(task.app) as desktop:
    picture = desktop.screen().pixels
    result = desktop.act({"type": "computer.click", "at": [76, 582], "button": "left"})
    time.sleep(0.3)
    print(result.status, task.done(desktop.observe()))
    desktop.reset()
```

- `screen()` takes a new picture, as rows x columns x 3 RGB bytes. It works while an action runs. The mouse pointer is not in it, unless the desktop was opened with `pointer=True`.
- `desktop.app.size` is the width and the height of the screen in pixels: 1280 x 720 for our own applications, and 1920 x 1080 for the Ubuntu desktop.
- `act(command)` waits for the result, which says that the input was delivered. `send(command)` returns at once with an action whose `wait()` gives the result.
- `cancel()` stops every open action.
- `reset()` throws the container away and starts a new one.
- Nobody waits longer than ten minutes for a command of podman. Then `CutOff` is raised and the desktop is closed. Such a run does not count, because nobody knows how it would have gone on. `in_time` does the same for a command of your own.
- `settle()` returns once the screen has stayed the same for a second, or after 15 seconds if something on it always moves.
- `observe()` gives the state of the application and the places of its elements, as the application last reported them. It is for checkers and reference solutions. A model must not see it.

The application reacts a moment after the input, so wait or ask again before judging an action by the screen or the state.

Mousepad, the editor, can claim that a file was "externally modified" when it is saved several times within a few seconds, although nothing else has touched it.

## The Ubuntu desktop

```python
from closed_loop.apps import Ubuntu

with Desktop(Ubuntu()) as desktop:
    desktop.act({"type": "computer.click", "at": [35, 201]})
    time.sleep(1)
    desktop.settle()
    print(desktop.observe().state)
```

This is the desktop of Ubuntu 22.04 with its dock. The click opens the file manager. Commands, screenshots, logs and limits are the same as for the other applications.

| Programs | Where they come from |
| --- | --- |
| Files, Settings, Terminal, LibreOffice Calc, Impress and Writer, a text editor, and viewers for documents, pictures, videos and archives | Ubuntu's archive as it was on 2026-12-20 |
| Chromium 156 | Debian's archive as it was on 2026-12-24. Ubuntu has Chromium only as a snap, which does not run in a container. |
| Only on the desktop for testing: Thunderbird, GIMP and VLC | Ubuntu's archive as it was on 2026-12-20 |
| Only on the desktop for testing: VSCodium 1.91.1, which is VS Code without Microsoft's additions | its own releases on GitHub |

The recipe checks every package against a signature or a hash. It also installs command-line tools such as Git, and a few Python packages from PyPI.

Record training data on `Ubuntu(for_training=True)`. It does not have the last four. Even their icons are missing, so most of the others are higher up in the dock. Sessions in these four, and in a hundred other programs, are recorded on [images of their own](../desktop_programs/README.md).

In recordings every icon has to be able to have any place in the dock. Otherwise a model learns the place and not what the icon looks like. So call `shuffle` before a recording begins, and ask `icons` before each click on the dock:

```python
import random

from desktops import dock

with Desktop(Ubuntu(for_training=True)) as desktop:
    order = dock.shuffle(desktop, random.Random(1), keep=["org.gnome.Nautilus.desktop"])
    left, top, right, bottom = dock.icons(desktop)["org.gnome.Nautilus.desktop"].box
```

- A program goes by the name of its desktop file. `programs(desktop)` has all of them, each with what it is called.
- `shuffle` takes about a second. It puts 6 to 13 programs into the dock: those in `keep`, and others by chance. `among` limits the others. `room` is how many programs will be open without a place of their own, if that is more than one.
- `icons` takes about 0.2 seconds and says where everything in the dock is at the moment. A program that is open without a place of its own comes after the others, with `own` false.
- `put(desktop, order)` sets a certain order.
- All of this changes the setting `favorite-apps` of `org.gnome.shell`. Whoever compares the settings afterwards must not count that.
- A desktop for testing keeps the dock that it comes with.

Older sessions were recorded with the icons always in the same order. They can get another one without being recorded again:

```bash
python -m moved_icons move  last.jsonl moved/last.jsonl --icons icons.npz --fills fills.npz
python -m moved_icons check last.jsonl moved/last.jsonl --icons icons.npz
```

`move` draws an order for each session, changes it in all of its pictures, and moves the clicks along. Up to three icons that the session has nothing to do with also get the dot of a running program. Otherwise the only icon with a dot whose program isn't in front would nearly always be the right one. `check` compares both lists: each click has to hit the same icon as before, and nothing beside the dock may be different. Sessions that can't be changed stay as they are, and the output counts them by reason. `icons.npz` holds what each icon looks like. It isn't in this repository, because the icons belong to the programs. [What the program expects of it](../moved_icons/__init__.py) is written there.

What else to know about this desktop:

- `google-chrome` starts Chromium, which keeps its profile in `~/.config/google-chrome`. `code` starts VSCodium, with its settings in `~/.config/Code`.
- Programs also describe what they show through the accessibility service. Like `observe()`, that is for checkers only.
- `observe().state` holds only the titles of the open windows. What was done is in the files, and [`osworld`](../osworld/README.md) shows one way to check them.
- There is no systemd in the container, and nobody can become the administrator. What needs a system service, such as the menu for the network, does nothing. The volume can be changed, but the sound goes nowhere.
- GIMP sizes itself by the whole machine: one thread for each processor, and half of all memory for pictures. Some filters then take more memory than a desktop may use, and GIMP is killed. So the image sets it to 4 threads and 1 GB.
- The archive manager opens no window in the first seconds after the start, whether from the dock or in another way.
- One desktop with one application open holds up to 14 inotify instances, with which programs watch files. All desktops of an account share `fs.inotify.max_user_instances`, and Linux sets it to 128. With `sudo sysctl fs.inotify.max_user_instances=8192` hundreds fit. When none are left, a start fails and says so.

## A Mac

```python
from pathlib import Path

from desktops.mac import described, open_desktop

with open_desktop(described(Path("mac.json"))) as desktop:
    desktop.act({"type": "computer.click", "at": [960, 540]})
```

A Mac can take the place of the Ubuntu desktop, to see what a model loses when only the system changes. It has the same commands, screenshots, logs and limits. One small program there does it all, and one connection carries everything.

**Every time a desktop opens, all programs on the Mac end without saving, and whatever has come into the home folder since `keep` is deleted.** So this is only for a Mac that nobody needs for anything else.

On the Mac, with the command line tools of Xcode and a screen of 1920 x 1080:

```bash
mac_program/install.sh 7070
mac_program/programs.sh
```

- `install.sh` builds the program and starts it whenever this user logs in. The program needs two things that only the user can allow, in the system settings under Privacy & Security: to record the screen and to control the computer. Without them it does not start. It listens only to the Mac itself.
- `programs.sh` installs LibreOffice, Chromium, Thunderbird, VSCodium and GIMP in the versions that Ubuntu has here, or the closest there are. It gives them the same settings, puts them into the Dock in the same order, and turns off their search for new versions. It also gives the Mac's Python the two packages for pictures that Ubuntu's has.
- By hand: a wallpaper that looks the same all day, and Do Not Disturb.

On the machine that the model runs on, a file such as `mac.json` says how to get there. It isn't for the repository.

```json
{"link": ["ssh", "-F", "mac.config", "-W", "127.0.0.1:{port}", "mac"], "port": 7070}
```

- `link` is a command. Its input and output are a connection to `{port}` on the Mac.
- `restore`, if there is one, is a command that brings back a whole earlier state of the Mac, such as a snapshot of a rented one. It ends once the program there answers again. Then nothing else is put back.
- With `"command_for_control": true`, command is pressed wherever somebody asks for control.

Then keep the state that every task starts from:

```bash
python -m desktops keep mac.json
```

After that, open each program once and answer whatever the system asks about it. Its answers stay, and what the programs have written down is put back.

What is different from Ubuntu:

- `ctrl` is the control key and `cmd` the command key. Most shortcuts want command on a Mac.
- A run starts only when the screen looks as it did when the state was kept. After a minute, `CutOff` is raised.
- `CutOff` is also raised when the connection breaks, so such a run does not count either.
- All times are converted into those of the machine with the model. The log's `err` says how exact that is. For each picture, the log also has `behind`: how many seconds after it was taken it came.
- The mouse pointer is never in the pictures.
- Tasks that ask what LibreOffice shows, and not what is in a file, can only be judged on Ubuntu.

## Commands

Coordinates are pixels.

| Command | What happens |
| --- | --- |
| `{"type": "computer.click", "at": [x, y], "button": "left", "count": 2}` | `button` is `left`, `right` or `middle`. `count` can be left out. |
| `{"type": "computer.move", "x": {"absolute": x}, "y": {"absolute": y}}` | Moves the pointer. It arrives in two inputs: 2 pixels beside the place, and 20 ms later on it. When the pointer goes from one thing with a label to the next, GTK shows the new label only after a second input. |
| `{"type": "computer.drag", "button": "left", "x": {"absolute": x}, "y": {"absolute": y}}` | Presses the button there and holds it. |
| `{"type": "computer.release"}` | Lets go. |
| `{"type": "computer.scroll", "dx": 0, "dy": 100}` | Turns the mouse wheel: one tick for every 50 pixels, and at least one. Positive `dy` is down, positive `dx` is right. How far a tick moves the content is up to the application. In Chromium it is 120 pixels. |
| `{"type": "computer.text", "text": "Hi\n"}` | Types about 30 characters a second. A newline is Enter. With characters that the keyboard lacks, such as Chinese ones, typing can start 50 ms later. |
| `{"type": "computer.press", "key": "enter"}` | Presses one key. |
| `{"type": "computer.hotkey", "keys": ["ctrl", "s"]}` | `cmd` is the same as `ctrl`, but not on a Mac. |

A command ends as `succeeded`, `interrupted` (stopped partway), `skipped` (stopped before any input) or `failed` with a code.

## Stopping

After `cancel()` the running action stops before its next input, and what waits behind it is skipped. No input from an action arrives after its result.

A drag is three commands: press, move, let go. Send them one after the other without waiting, so that `cancel()` reaches all of them. When a drag is stopped, the pointer goes back to where it began and lets go there, so nothing is dropped somewhere halfway. The log has `action.put_back` right before these two inputs. A slider goes back too, which amounts to undoing the drag. Some applications still see a drop: on a board, the card can end up last in its own column. If the pointer had hardly moved yet, the application sees a click.

The Mac app still lets go wherever the pointer is. When the two are brought together, it should do the same as here.

## Logs

```python
log = desktop.record("episode.jsonl", episode="1", task=task.id, agent="reference")
desktop.act({"type": "computer.click", "at": [76, 582], "button": "left"})
desktop.end("finished")
```

This writes the format of [event-log.md](../../../docs/design/event-log.md): screenshots, all stages of every action, cancels and every change of the state. The caller adds what the desktop cannot know with `log.write`, such as `model.step`, and passes `step=` to `send`, `act` or `cancel`. `Desktop(app, facts)` logs `facts(state)` instead of the whole state.

## Run a task with a user who speaks

```bash
python -m desktops lines > requests.jsonl
python -m voices.speak requests.jsonl CLIPS
python -m desktops run form_send_en s3_interrupt_en --agent reference --clips CLIPS --out LOGS
```

The first command writes down everything the user says in all tasks. [`spoken.json`](spoken.json) has the lines with digits or symbols as they are said aloud. The second command turns the lines into speech and needs a graphics card; [`speak.py`](../voices/speak.py) says how to set it up. The third starts a new desktop for each task and plays the user's voice in real time.

- `LOGS` gets one log per task. Its `results.jsonl` says for each task whether it was done at the end, how long it took and what `eventlog.check` found.
- Without names, all tasks run. `--at-once 16` runs 16 of them at a time.
- The user never waits for the agent. The next line comes as soon as the state of the application calls for it, even in the middle of an action.
- Nothing on the screen shows when the user has finished. What the web desktop does by itself, such as its clock, a new mail or a pop-up, counts from the moment the user starts to speak, and every task starts at a second of its own. Only what a task is about, such as the reminder it asks to open, comes at a fixed time after the request.
- A word goes into the log once it has been said. Its `err` is 0.1 s, and at least 95% of the word times in the clips are that exact.
- Without `--clips` the user makes no sound, and a line counts as said the moment it is due.

`--agent` knows two programs. `reference` reads the state and shows that a task can be done. It waits half a second after the user has finished, so the log leaves no doubt that it had heard everything. `nothing` never acts.

## Connect a model

`run` in [`episode.py`](episode.py) does the same for any agent: a function that gets a `Session` and returns when it is done. After `limit` seconds, 120 unless you say otherwise, the episode ends anyway. `run` returns whether the task was done at the end. For models that our training has exported, [`native_eval`](../../README.md#tasks-for-a-trained-model) has such a function.

```python
import time
from itertools import count

from closed_loop.tasks import TASKS
from desktops.episode import lines, run
from desktops.voice import load
from sd_server.native.format import to_commands


def agent(session):
    desktop, voice, log = session.desktop, session.voice, session.log
    for step in count():
        start, end = voice.zero + step, voice.zero + step + 1
        sound = voice.hear(start, end)
        screen = desktop.screen()
        if session.over.is_set():
            return
        asked = time.monotonic()
        action = model(sound, screen.pixels)
        answered = time.monotonic()
        log.write("model.step", log.at(asked), id=step, end=log.at(answered), audio=[log.at(start), log.at(end)], screens=[screen.id])
        if action:
            for command in to_commands(action, desktop.app.size):
                desktop.send(command, requested=answered, step=step)


task = TASKS["form_send_en"]
print(run(task, agent, "episode.jsonl", clips=load("CLIPS", lines(task))))
```

`hear` returns only when that second has passed, so nobody can listen ahead. A `Status` of the model sends no command: call `desktop.cancel(step=step)` for `interrupt`, and log `finish` and `impossible` as `model.status`. If the model speaks, log `model.speech`, and pass everything it has said so far to `desktop.annotate(said=[...])`, because some tasks ask for a spoken answer.

## Check the times in a log

```bash
python -m desktops timing --tries 20 --out TIMES
```

A second program in the container asks the X server when each input arrived, and paints a small window, so it knows when the screen changed. The command then sends actions, stops some of them partway, and prints how far the log was from what this program and the page saw. One try takes about ten seconds.

- A row such as `action.started` shows how far those times were off at most. That includes up to 2 ms by which the X server's own times are uncertain. `wrong` counts times that were off by more than their `err`.
- A row such as `dragging, the last input` shows how long after the cancel the last input of the stopped action arrived. `dragging, finished` shows when the log says it ended.
- The last line counts inputs that arrived outside any action.

## How many run at once

Our own applications, with each desktop doing one spoken task after another, on 192 CPU threads:

| Desktops at once | 16 | 32 | 64 |
| --- | --- | --- | --- |
| Tasks done | 446 of 446 | 446 of 446 | 446 of 446 |
| Episodes a minute | 114 | 217 | 443 |
| CPU cores for one desktop | 0.37 | 0.46 | 0.42 |
| Memory for one desktop, median and most | 299 and 366 MB | 298 and 367 MB | 298 and 366 MB |

Ubuntu desktops with a spreadsheet open, on 40 CPU threads. "In use" means one action and two screenshots a second:

| Desktops at once | 12 | 24 | 48 |
| --- | --- | --- | --- |
| Starts that worked | 120 of 120 | 240 of 240 | 240 of 240 |
| Time to start, median and longest | 2.3 and 3.0 s | 2.7 and 4.2 s | 5.3 and 8.9 s |
| Time for a screenshot, median and longest | 6 and 17 ms | 7 and 66 ms | 6 and 77 ms |
| CPU cores for one desktop, left alone and in use | 0.02 and 0.09 | 0.01 and 0.11 | 0.02 and 0.10 |
| Memory for one desktop, median and most | 583 and 590 MB | 584 and 593 MB | 583 and 591 MB |

Other jobs ran on the machine at the same time.

Up to 100 times a second, a desktop asks the X server whether a program has painted anything, and copies its screen only then. So a desktop on which nothing moves costs almost nothing.

## Run the tests

```bash
python -m pytest -m container
```

These start real desktops and need both images. An ordinary `python -m pytest` leaves them out.

The tests for a Mac need no Mac. On Linux, the program from [`mac_program`](mac_program) shows a plain gray screen on which every input leaves a mark. Swift builds it, and without Swift these tests are left out.

## What the container allows

There is no network besides the container's own loopback, no capability, no way to gain privileges, a filter for system calls, a read-only file system with two or three directories in memory, and a limit on processes, memory and CPU. The program in the container checks the first five before it opens anything, and does not start if one is missing. The browser of our own applications has no developer tools and opens only the task's pages. Chromium on the Ubuntu desktop opens whatever is there.

The sandboxes that Chromium and VSCodium bring along do not start under these limits, so both run without, and the container alone keeps a page away from the machine. That is good enough only for pages we wrote ourselves. **Ask the maintainers before you run web pages or software from anywhere else.**
