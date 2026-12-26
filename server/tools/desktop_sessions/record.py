"""Records one task on the web desktop, done by the reference solution at the pace of the model (program.py).

A recording also has what a model meets in real use and must not take for a sign to act: quiet before the request, pages that load late,
and things that happen by themselves at any time, also while nobody has asked for anything and after the task is over.
"""

import json
import random
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode

import numpy as np
from closed_loop.apps import WebApp
from closed_loop.tasks import Task
from closed_loop.tasks_world.core import DATA, PAGE as WEB_DESKTOP
from desktops.episode import Session, lines, run
from desktops.voice import HISS_DBFS, RATE, Clip
from native_eval.play import play
from PIL import Image
from sd_server import eventlog
from sd_server.native.format import Codec

from .program import ARRIVALS, PAGE, Program, Slip

BEFORE_SECONDS, PHASE = (1.0, 3.0), (0.1, 0.85)
LATEST_ARRIVAL = 60.0
LIMIT_SECONDS = 120.0


def can_record(task: Task) -> bool:
    return isinstance(task.app, WebApp) and task.app.page == WEB_DESKTOP


def later(clip: Clip, rng: random.Random) -> Clip:
    """The clip after a while of quiet. The request then ends neither at the very start nor at the very end of a unit."""
    while True:
        wait = rng.uniform(*BEFORE_SECONDS) - clip.words[0]["t"]
        if PHASE[0] <= (wait + clip.end) % 1 <= PHASE[1]:
            break
    hiss = np.random.default_rng(rng.getrandbits(32)).normal(0, 10 ** (HISS_DBFS / 20), round(wait * RATE)).astype(np.float32)
    words = tuple(word | {"t": word["t"] + wait, "end": word["end"] + wait} for word in clip.words)
    return Clip(np.concatenate([hiss, clip.sound]), words)


def arrivals(app: WebApp, first: float, rng: random.Random) -> dict[str, str]:
    """Random times for everything that can happen by itself, in seconds after the request. What the task sets stays as it is."""
    asked = parse_qs(app.query, keep_blank_values=True)
    chat, mail = (json.loads((Path(app.data or DATA) / f"{name}.json").read_text(encoding="utf-8")) for name in ("chat", "mail"))
    if app.data is None:
        chat, mail = (each[asked["lang"][0]] for each in (chat, mail))
    new = {"chatin": [message["id"] for message in chat["incoming"]], "newmail": [message["id"] for message in mail["messages"] if message["folder"] == "later"]}

    def time() -> str:
        return f"{rng.uniform(first, LATEST_ARRIVAL):.1f}"

    return {name: ",".join(f"{each}@{time()}" for each in new[name]) if name in new else time() for name in ARRIVALS if name not in asked}


def record(task: Task, folder: Path, clips: Mapping[str, Clip], codec: Codec, seed: int, *,
           late: float = 0.0, still: bool = False, stir: bool = False, after: int = 4, slip: Slip | None = None) -> dict[str, Any]:
    """The folder gets the log and the pictures the model would have been given.

    `late` is the share of the loads that take one to nine seconds longer, and with `still` nothing turns on the screen in that time.
    After the end the session goes on for `after` units, and with `stir` something happens in them. `slip` is what goes wrong once.
    """
    folder.mkdir(parents=True)
    rng = random.Random(f"{seed}/{folder.name}")
    request = later(clips[task.utterance], rng)
    query = {"late": f"{late:g}", "still": int(still), **arrivals(task.app, -request.end, rng)}
    task = replace(task, app=replace(task.app, query=f"{task.app.query}&{urlencode(query)}"))
    pictures: dict[int, Image.Image] = {}
    programs, ended = [], []

    def reference(session: Session) -> None:
        x, y = rng.randrange(PAGE[0], PAGE[2]), rng.randrange(PAGE[1], PAGE[3])
        session.desktop.act({"type": "computer.move", "at": [x, y]})
        programs.append(Program(session, codec, rng, (x, y), slip, stir))
        ended.append(play(programs[0], session, pictures, after=after))

    done = run(task, reference, folder / "log.jsonl", clips={**clips, task.utterance: request}, limit=LIMIT_SECONDS)
    for number, picture in pictures.items():
        picture.save(folder / f"{number}.png", compress_level=1)
    log = eventlog.load(folder / "log.jsonl")
    return {"task": task.id, "lines": lines(task), "done": done, "ended": ended[0], "seconds": log.all("end")[0]["t"],
            "late": late, "still": still, "stir": stir, "notes": programs[0].notes, "log": eventlog.check(log)}
