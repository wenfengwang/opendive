"""A trained model does every task in LibreOffice several times by itself and in real time. Nobody helps it, and nobody takes over. Only what is different in the user's files at the end decides whether it was right.

All tries of a task have the same recording, the same beginning and the same first screen, so they differ only in what the model draws at random.
Several desktops take turns with one session of the model, because it is needed only while somebody speaks and it works, and not while a desktop starts or is looked through.
"""

import json
import random
import shutil
import time
import traceback
import wave
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import AbstractContextManager
from dataclasses import dataclass, replace
from functools import partial
from multiprocessing import Process, Value
from pathlib import Path
from threading import Lock
from typing import Any

import numpy as np
from desktops.voice import RATE, clip_id, load
from native_eval.link import Remote
from PIL import Image
from realtime_cost import office
from realtime_cost.episodes import OSWORLD_LIMITS, trained
from sd_server import eventlog
from sd_server.native.format import Action, Codec, Reply, Result
from sd_server.native.realtime import Sampling
from sd_server.native.session_file import Session, Source
from sd_server.native.stream import Step

from .convert import made_by, read_clip, units
from .record import later

APART_SECONDS = 1.0
FIRST = "greedy"
Row = dict[str, Any]


@dataclass(frozen=True)
class Way:
    """How the model decides. With `greedy` it takes its first choice, with `t1` it draws at a temperature of 1, and with `t1d2` the first two digits of each number of a point are drawn, too."""

    name: str
    times: int

    @property
    def sampling(self) -> Sampling | None:
        warm, _, digits = self.name.removeprefix("t").partition("d")
        return None if self.name == FIRST else Sampling(float(warm), int(digits or 0))


@dataclass(frozen=True)
class Try:
    row: Row
    way: Way
    number: int

    @property
    def name(self) -> str:
        return f"{self.row['id']}--{self.way.name}-{self.number}"


def tries(rows: Iterable[Row], ways: Sequence[Way]) -> list[Try]:
    """Every task once in every way first, then every task a second time, so that what there is at any moment stands for all of it."""
    return sorted((Try(row, way, number) for row in rows for way in ways for number in range(way.times)), key=lambda each: each.number)


class Alone:
    """The engine of a model for one try. It keeps what the model has heard, and how likely every token was that it has drawn."""

    def __init__(self, engine: Remote, sampling: Sampling | None):
        self.engine, self.settings, self.sampling = engine, engine.settings, sampling
        self.heard: list[np.ndarray] = []
        self.odds: list[tuple[float, ...]] = []

    def start(self) -> None:
        self.engine.start(self.sampling)

    def step(self, sound: np.ndarray, screen: Image.Image | None, result: Result | None, send: Callable[[Action], bool], only_listen: bool = False) -> Step:
        self.heard.append(sound)
        done = self.engine.step(sound, screen, result, send, only_listen)
        self.odds.append(done.odds)
        return done


def attempt(each: Try, engine: Remote, turn: AbstractContextManager, out: Path, worlds: Path, clips: Path, seed: int) -> Row:
    folder = out / each.name
    if (folder / "result.json").exists():
        return json.loads((folder / "result.json").read_text(encoding="utf-8"))
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    task, alone = office.Task(each.row, worlds), Alone(engine, each.way.sampling)
    try:
        said = later(load(clips, [task.utterance])[task.utterance], random.Random(f"{seed}/{task.id}"))
        row = trained(task, OSWORLD_LIMITS, alone, {task.utterance: said}, folder, engine.name, turn=turn)
    except Exception:
        return {"run": each.name, "error": traceback.format_exc()}
    with wave.open(str(folder / "audio.wav"), "wb") as file:
        file.setparams((1, 2, RATE, 0, "NONE", ""))
        file.writeframes(np.clip(np.round(np.concatenate(alone.heard) * 32768), -32768, 32767).astype("<i2").tobytes())
    (folder / "odds.json").write_text(json.dumps([[round(one, 5) for one in odds] for odds in alone.odds]), encoding="utf-8")
    row = {"run": each.name, "task": task.id, "way": each.way.name, "number": each.number, "request": task.utterance, "model": engine.name} | row
    (folder / "result.json").write_text(json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8")
    return row


def work(socket: str, todo: Sequence[Try], taken: Any, desks: int, **options: Any) -> None:
    """One session of the model with several desktops."""
    engine, turn = Remote(socket), Lock()

    def take() -> int:
        # Podman gets in the way of everybody on the machine if many containers start at the same time.
        with taken.get_lock():
            time.sleep(APART_SECONDS)
            taken.value += 1
            return taken.value - 1

    def go_on() -> None:
        while (number := take()) < len(todo):
            print(json.dumps(attempt(todo[number], engine, turn, **options), ensure_ascii=False), flush=True)

    with ThreadPoolExecutor(desks) as pool:
        for ended in [pool.submit(go_on) for _ in range(desks)]:
            ended.result()


def run(todo: Sequence[Try], sockets: Sequence[str], desks: int, **options: Any) -> list[Row]:
    """All tries, each with its result. The same command goes on where it was stopped."""
    taken = Value("i", 0)
    workers = [Process(target=partial(work, socket, todo, taken, desks, **options)) for socket in sockets]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join()
    paths = [options["out"] / each.name / "result.json" for each in todo]
    return [json.loads(path.read_text(encoding="utf-8")) for path in paths if path.exists()]


def summary(rows: Iterable[Row]) -> str:
    """How often each way was right, and in how many tasks it was right only sometimes."""
    ways: dict[str, dict[str, list[Row]]] = defaultdict(lambda: defaultdict(list))
    for row in rows:
        ways[row["way"]][row["task"]].append(row)
    lines = []
    for way, tasks in ways.items():
        every, right = [row for some in tasks.values() for row in some], [sum(row["success"] for row in some) for some in tasks.values()]
        sometimes = sum(0 < count < len(some) for count, some in zip(right, tasks.values()))
        lines.append(f"{way}: right in {sum(right)} of {len(every)} tries, {sum(row['stop'] == 'finish' and not row['success'] for row in every)} times it said that it was done and it wasn't. "
                     f"Of {len(tasks)} tasks, {sum(count == len(some) for count, some in zip(right, tasks.values()))} always, {sometimes} sometimes and {right.count(0)} never")
    return "\n".join(lines)


def session(folder: Path, name: str, clips: Path, out: Path, codec: Codec, listed: Mapping[str, Row], source: Source) -> Session:
    """The sound and the pictures are those that the model got. Right or wrong, nobody should learn it as it is, so no unit is there to be learned."""
    row, log = json.loads((folder / "result.json").read_text(encoding="utf-8")), eventlog.load(folder / f"{folder.name}.jsonl")
    odds, steps, made = json.loads((folder / "odds.json").read_text(encoding="utf-8")), log.all("model.step"), listed[row["task"]]
    if made["request"] != row["request"]:
        raise ValueError(f"the list has another request for {row['task']}")
    stored = []
    for unit, step, drawn in zip(units(log, folder, out, codec, {}, "screen-{}.png"), steps, odds, strict=True):
        about = {"wrote": step["wrote"], **({"odds": drawn} if drawn else {}), **({"problem": step["problem"]} if "problem" in step else {})}
        stored.append(replace(unit, info=about | unit.info, learn=False))
    zero, name = steps[0]["audio"][0], f"{name}-{folder.name}"
    shutil.copyfile(folder / "audio.wav", out / "audio" / f"{name}.wav")
    spoken, _ = read_clip(clips, clip_id(row["request"]))
    return Session(
        id=name, split="train", audio=f"audio/{name}.wav", units=tuple(stored),
        sources=tuple(dict.fromkeys([*made_by(row["task"], made), *(Source(**each) for each in spoken["sources"]), source])),
        info={
            "language": made["lang"], "request": row["request"], "words": [{"t": round(word["t"] - zero, 3), "end": round(word["end"] - zero, 3), "text": word["text"]} for word in log.all("user.word")],
            "timing": "recorded", "agent": log.header["agent"], "task": row["task"], "way": row["way"], "try": row["number"], "end": row["stop"], "done": row["success"],
            **{key: row[key] for key in ("missing", "unasked", "taken back", "lost", "actions")}, **{key: made[key] for key in ("app", "functions", "begins") if key in made}, "pointer": False, "slips": [],
        },
    )
