"""Records one task on the web desktop, done by the reference solution at the pace of the model (program.py).

A recording also has what a model meets in real use and must not take for a sign to act: quiet before the request, pages that load late,
and things that happen by themselves at any time, also while nobody has asked for anything and after the task is over.
"""

import json
import random
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode

import numpy as np
from closed_loop.apps import WebApp
from closed_loop.tasks import Click, MoveTo, Obs, Task
from closed_loop.tasks_world.core import DATA, PAGE as WEB_DESKTOP
from desktops.desktop import Desktop
from desktops.episode import Session, lines, run, to_command
from desktops.voice import HISS_DBFS, RATE, Clip
from native_eval.play import play
from PIL import Image
from sd_server import eventlog
from sd_server.native.format import SCROLL_PIXELS_PER_TICK, Codec
from task_maker.play import QUIET

from .alone import address, never
from .program import ARRIVALS, LOOK_SECONDS, PAGE, PHASE, Program, known

# When the user begins to speak: for this share within the first half second. If nobody ever did, a model would learn to take whoever speaks then for somebody else.
AT_ONCE, AT_ONCE_SECONDS, BEFORE_SECONDS = 1 / 3, (0.2, 0.5), (0.5, 6.0)
AFTER_ALONE = (4, 15)
LATEST_ARRIVAL = 60.0
LIMIT_SECONDS = 120.0


def can_record(task: Task) -> bool:
    return isinstance(task.app, WebApp) and task.app.page == WEB_DESKTOP


def later(clip: Clip, rng: random.Random, before: tuple[float, float] | None = None) -> Clip:
    """The clip with as much quiet added or as much of its beginning cut off as it takes for the user to begin at a random time. The request then ends neither at the very start nor at the very end of a unit."""
    before = before or (AT_ONCE_SECONDS if rng.random() < AT_ONCE else BEFORE_SECONDS)
    while True:
        wait = rng.uniform(*before) - clip.words[0]["t"]
        if PHASE[0] <= (wait + clip.asked) % 1 <= PHASE[1]:
            break
    samples = round(wait * RATE)
    hiss = np.random.default_rng(rng.getrandbits(32)).normal(0, 10 ** (HISS_DBFS / 20), max(0, samples)).astype(np.float32)
    words = tuple(word | {"t": word["t"] + wait, "end": word["end"] + wait} for word in clip.words)
    return Clip(np.concatenate([hiss, clip.sound[max(0, -samples):]]), words)


def arrivals(app: WebApp, first: float, rng: random.Random, quiet: bool = False) -> dict[str, str]:
    """Random times for everything that can happen by itself, in seconds after the request. What the task sets stays as it is."""
    asked = parse_qs(app.query, keep_blank_values=True)
    chat, mail = (json.loads((Path(app.data or DATA) / f"{name}.json").read_text(encoding="utf-8")) for name in ("chat", "mail"))
    if app.data is None:
        chat, mail = (each[asked["lang"][0]] for each in (chat, mail))
    new = {"chatin": [message["id"] for message in chat["incoming"]], "newmail": [message["id"] for message in mail["messages"] if message["folder"] == "later"]}

    def time() -> str:
        return f"{rng.uniform(first, LATEST_ARRIVAL):.1f}"

    plan = QUIET if quiet else {name: ",".join(f"{each}@{time()}" for each in new[name]) if name in new else time() for name in ARRIVALS}
    return {name: value for name, value in plan.items() if name not in asked}


def at_rest(desktop: Desktop) -> Obs:
    """The state once nothing is loading and nothing has changed for a moment."""
    before, obs = None, desktop.observe()
    while obs.state["os"]["loading"] or known(obs) != before:
        before = known(obs)
        time.sleep(LOOK_SECONDS)
        obs = desktop.observe()
    return obs


def prepare(desktop: Desktop, inputs: Iterable[Sequence[Any]]) -> None:
    """Leads to a first screen that no address has, with the inputs that elsewhere.py names."""
    for what, name, *ticks in inputs:
        command = to_command(Click((name,)) if what == "click" else MoveTo((name,)), at_rest(desktop))
        if command is None:
            raise ValueError(f"{name} is not on the screen")
        desktop.act(command)
        if ticks:
            desktop.act({"type": "computer.scroll", "dx": 0, "dy": ticks[0] * SCROLL_PIXELS_PER_TICK})
    at_rest(desktop)
    desktop.settle()


def record(task: Task, folder: Path, clips: Mapping[str, Clip], codec: Codec, seed: int, *,
           late: float = 0.0, still: bool = False, stir: bool = False, quiet: bool = False, after: int = 4, before: Iterable[Sequence[Any]] = (), alone: Mapping[str, Any] | None = None,
           worker: Callable[..., Program] = Program, agent: str = "reference") -> dict[str, Any]:
    """The folder gets the log and the pictures the model would have been given.

    `late` is the share of the loads that take one to nine seconds longer, and with `still` nothing turns on the screen in that time.
    After the end the session goes on for `after` units, and with `stir` something happens in them. With `quiet` nothing ever happens
    by itself, unless the task needs it. `before` has inputs that come before the session, so that it starts on another screen.
    `worker` does the task, and `agent` is the name of whoever that is.

    `alone` is for runs in which nobody asks for anything for a while, or never (alone.py). It says what happens by itself, and the
    session goes on for a while longer after the end.
    """
    folder.mkdir(parents=True)
    rng = random.Random(f"{seed}/{folder.name}")
    begins = random.Random(alone["begins"]) if alone else rng
    if alone:
        stir, quiet, after = False, False, rng.randint(*AFTER_ALONE)
    if alone and alone["asks"] is None:
        request, limit = never(alone["ends"]), alone["ends"]
    else:
        request = later(clips[task.utterance], rng, (alone["asks"], alone["asks"] + 1) if alone else None)
        limit = LIMIT_SECONDS * len(lines(task)) + (alone["asks"] if alone else 0)
    comes = address(alone["comes"], begins.uniform(0, 60), request.end) if alone else arrivals(task.app, -request.end, rng, quiet)
    query = {"late": f"{late:g}", "still": int(still), **comes}
    task = replace(task, app=replace(task.app, query=f"{task.app.query}&{urlencode(query)}"))
    pictures: dict[int, Image.Image] = {}
    programs, ended = [], []

    def work(session: Session) -> None:
        x, y = begins.randrange(PAGE[0], PAGE[2]), begins.randrange(PAGE[1], PAGE[3])
        session.desktop.act({"type": "computer.move", "at": [x, y]})
        programs.append(worker(session, codec, rng, (x, y), stir=stir and not quiet))
        ended.append(play(programs[0], session, pictures, after=after))

    work.__name__ = agent
    done = run(task, work, folder / "log.jsonl", clips={**clips, task.utterance: request}, limit=limit, prepare=partial(prepare, inputs=before))
    for number, picture in pictures.items():
        picture.save(folder / f"{number}.png", compress_level=1)
    log = eventlog.load(folder / "log.jsonl")
    given_up = any(event["status"] == "impossible" for event in log.all("model.status"))
    return {"task": task.id, "lines": [line for line in lines(task) if line], "done": done, "ended": "impossible" if given_up else ended[0], "seconds": log.all("end")[0]["t"],
            "late": late, "still": still, "stir": stir, "quiet": quiet, "pointer": log.header["pointer"], "notes": programs[0].notes, "log": eventlog.check(log), **programs[0].summary()}
