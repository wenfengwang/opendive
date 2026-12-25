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

## Commands

Coordinates are pixels.

| Command | What happens |
| --- | --- |
| `{"type": "computer.click", "at": [x, y], "button": "left", "count": 2}` | `button` is `left`, `right` or `middle`. `count` can be left out. |
| `{"type": "computer.move", "x": {"absolute": x}, "y": {"absolute": y}}` | Moves the pointer. |
| `{"type": "computer.drag", "button": "left", "x": {"absolute": x}, "y": {"absolute": y}}` | Presses the button there and holds it. |
| `{"type": "computer.release"}` | Lets go. |
| `{"type": "computer.scroll", "dx": 0, "dy": 100}` | Positive `dy` scrolls down. One wheel tick is 50 pixels. |
| `{"type": "computer.text", "text": "Hi\n"}` | Types about 30 characters a second. A newline is Enter. |
| `{"type": "computer.press", "key": "enter"}` | Presses one key. |
| `{"type": "computer.hotkey", "keys": ["ctrl", "s"]}` | `cmd` is the same as `ctrl`. |

A command ends as `succeeded`, `interrupted` (stopped partway), `skipped` (stopped before any input) or `failed` with a code.

## Stopping

After `cancel()` the running action stops before its next input, and what waits behind it is skipped. No input from an action arrives after its result.

A drag is three commands: press, move, let go. Send them one after the other without waiting, so that `cancel()` reaches all of them. When a drag is stopped, the pointer goes back to where it began and lets go there, so nothing is dropped somewhere halfway.

## Logs

```python
log = desktop.record("episode.jsonl", episode="1", task=task.id, agent="reference")
desktop.act({"type": "computer.click", "at": [76, 582], "button": "left"})
desktop.end("finished")
```

This writes the format of [event-log.md](../../../docs/design/event-log.md): screenshots, all stages of every action, cancels and every change of the state. The caller adds what the desktop cannot know with `log.write`, such as `model.step`, and passes `step=` to `send` or `act`.

## What the container allows

There is no network besides the container's own loopback, no capability, a read-only file system with two directories in memory, and a limit on processes, memory and CPU. Of all web addresses and files, the browser opens only the task's pages, and it has no developer tools. Chromium's own sandbox does not start under these limits, so it runs without it, and the container is what keeps a page away from the machine.
