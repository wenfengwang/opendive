# Desktops

Runs one task application on its own screen, in a container without a network and without privileges. The program that uses it sends mouse and keyboard commands and looks at screenshots. It needs no graphics card.

## Build the image

It takes rootless podman, Python 3.12 with numpy, and about 1.2 GB of disk. All commands here start in `server/`.

```bash
export PYTHONPATH=tools:src
python -m desktops build
```

The image name contains a hash of the `Containerfile`, so a desktop never starts from an outdated image. If the start fails with `image not known`, build again.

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

- `screen()` takes a new picture of 720 x 1280 x 3 RGB bytes with the pointer in it. It works while an action runs.
- `act(command)` waits for the result, which says that the input was delivered. `send(command)` returns at once with an action whose `wait()` gives the result.
- `cancel()` stops every open action.
- `reset()` throws the container away and starts a new one.
- `observe()` gives the state of the application and the places of its elements, as the application last reported them. It is for checkers and reference solutions. A model must not see it.

The application reacts a moment after the input, so wait or ask again before judging an action by the screen or the state.

Mousepad, the editor, can claim that a file was "externally modified" when it is saved several times within a few seconds, although nothing else has touched it.

## Commands

Coordinates are pixels.

| Command | What happens |
| --- | --- |
| `{"type": "computer.click", "at": [x, y], "button": "left", "count": 2}` | `button` is `left`, `right` or `middle`. `count` can be left out. |
| `{"type": "computer.move", "x": {"absolute": x}, "y": {"absolute": y}}` | Moves the pointer. |
| `{"type": "computer.drag", "button": "left", "x": {"absolute": x}, "y": {"absolute": y}}` | Presses the button there and holds it. |
| `{"type": "computer.release"}` | Lets go. |
| `{"type": "computer.scroll", "dx": 0, "dy": 100}` | Turns the mouse wheel: one tick for every 50 pixels, and at least one. Positive `dy` is down, positive `dx` is right. How far a tick moves the content is up to the application. In Chromium it is 120 pixels. |
| `{"type": "computer.text", "text": "Hi\n"}` | Types about 30 characters a second. A newline is Enter. With characters that the keyboard lacks, such as Chinese ones, typing can start 50 ms later. |
| `{"type": "computer.press", "key": "enter"}` | Presses one key. |
| `{"type": "computer.hotkey", "keys": ["ctrl", "s"]}` | `cmd` is the same as `ctrl`. |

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

The first command writes down everything the user says in all tasks. [`spoken.json`](spoken.json) has the lines with digits or symbols as they are said aloud. Claude wrote them, so they are for testing only. The second command turns the lines into speech and needs a graphics card; [`speak.py`](../voices/speak.py) says how to set it up. The third starts a new desktop for each task and plays the user's voice in real time.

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
            for command in to_commands(action, (1280, 720)):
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

## Run the tests

```bash
python -m pytest -m container
```

These start real desktops and need the image. An ordinary `python -m pytest` leaves them out.

## What the container allows

There is no network besides the container's own loopback, no capability, no way to gain privileges, a filter for system calls, a read-only file system with two directories in memory, and a limit on processes, memory and CPU. The program in the container checks the first five before it opens anything, and does not start if one is missing. Of all web addresses and files, the browser opens only the task's pages, and it has no developer tools.

Chromium's own sandbox does not start under these limits, so it runs without it, and the container alone keeps a page away from the machine. That is good enough only for pages we wrote ourselves. **Ask the maintainers before you run web pages or software from anywhere else.**
