"""A trained model does every task several times by itself and in real time. Nobody helps it, and nobody takes over. Only what is different in the user's files and settings at the end decides whether it was right.

The tasks are in the usual programs of the Ubuntu desktop (ubuntu_tasks) or in those of desktop_programs.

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
from dataclasses import asdict, dataclass, replace
from functools import partial
from multiprocessing import Process, Value
from pathlib import Path
from threading import Lock
from typing import Any

import numpy as np
from desktop_programs import alone
from desktops.voice import RATE, Clip, clip_id
from native_eval.link import Remote
from PIL import Image
from realtime_cost import office
from realtime_cost.ask import UBUNTU
from realtime_cost.episodes import OSWORLD_LIMITS, trained
from sd_server import eventlog
from sd_server.native.format import Action, Reply, Result, action_from_json, action_to_json
from sd_server.native.realtime import Sampling
from sd_server.native.session_file import Session, Source
from sd_server.native.stream import Step

from .convert import desk, made_by, read_clip, units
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
    """The engine of a model for one try. It keeps what the model has heard and said."""

    def __init__(self, engine: Remote, sampling: Sampling | None):
        self.engine, self.settings, self.sampling = engine, engine.settings, sampling
        self.heard: list[np.ndarray] = []
        self.steps: list[Step] = []

    def start(self) -> None:
        self.engine.start(self.sampling)

    def step(self, sound: np.ndarray, screen: Image.Image | None, result: Result | None, send: Callable[[Action], bool], only_listen: bool = False) -> Step:
        self.heard.append(sound)
        self.steps.append(self.engine.step(sound, screen, result, send, only_listen))
        return self.steps[-1]

    def said(self) -> list[Row]:
        """What came of each unit, which the text that the model wrote doesn't tell if there was a problem with it, its tokens, and how likely every token was that was drawn."""
        return [{"reply": asdict(done.reply) | {"action": done.reply.action and action_to_json(done.reply.action)}, "ids": done.ids, "odds": [round(one, 5) for one in done.odds]} for done in self.steps]


def task_of(row: Row, worlds: Path) -> office.Task | alone.Task:
    """For a task in a program, `worlds` has the folder `starts` and what the programs write down by themselves (usual.json)."""
    if "program" not in row:
        return office.Task(row, worlds)
    return alone.Task(row, worlds / "starts", json.loads((worlds / "usual.json").read_text(encoding="utf-8")).get(row["program"], {}))


def scored(each: Try) -> Row:
    """What `python -m realtime_cost score` has to know to compare the first choices of two models. What was drawn at random is never a score."""
    row = each.row
    return {} if each.way.sampling or "program" in row else {"suite": UBUNTU, "condition": "live-trained", "language": row["lang"], "app": row["app"], "length": row["steps"]}


def spoken(row: Row, clips: Path) -> tuple[Row, np.ndarray]:
    """What the user says in this task. A row can name the `clip` and the folder that has it (`clips`)."""
    return read_clip(clips / row.get("clips", ""), row.get("clip") or clip_id(row["request"]))


def attempt(each: Try, engine: Remote, turn: AbstractContextManager, out: Path, worlds: Path, clips: Path, seed: int) -> Row:
    folder = out / each.name
    if (folder / "result.json").exists():
        return json.loads((folder / "result.json").read_text(encoding="utf-8"))
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    task, model = task_of(each.row, worlds), Alone(engine, each.way.sampling)
    try:
        clip, sound = spoken(each.row, clips)
        said = later(Clip(sound.astype("float32") / 32768, tuple(clip["words"])), random.Random(f"{seed}/{task.id}"))
        row = trained(task, OSWORLD_LIMITS, model, {task.utterance: said}, folder, engine.name, turn=turn)
    except Exception:
        return {"run": each.name, "error": traceback.format_exc()}
    with wave.open(str(folder / "audio.wav"), "wb") as file:
        file.setparams((1, 2, RATE, 0, "NONE", ""))
        file.writeframes(np.clip(np.round(np.concatenate(model.heard) * 32768), -32768, 32767).astype("<i2").tobytes())
    (folder / "said.json").write_text(json.dumps(model.said(), ensure_ascii=False), encoding="utf-8")
    row = {"run": each.name, "task": task.id, "way": each.way.name, "number": each.number, "request": task.utterance, "model": engine.name, **scored(each)} | row
    (folder / "result.part").write_text(json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8")
    (folder / "result.part").rename(folder / "result.json")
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
    paths = [options["out"] / each.name / "result.json" for each in todo]
    missing, taken = [each for each, path in zip(todo, paths) if not path.exists()], Value("i", 0)
    workers = [Process(target=partial(work, socket, missing, taken, desks, **options)) for socket in sockets if missing]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join()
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


def session(folder: Path, name: str, clips: Path, out: Path, listed: Mapping[str, Row], source: Source) -> Session:
    """The sound and the pictures are those that the model got. Right or wrong, nobody should learn it as it is, so no unit is there to be learned."""
    row, log = json.loads((folder / "result.json").read_text(encoding="utf-8")), eventlog.load(folder / f"{folder.name}.jsonl")
    said, steps, made = json.loads((folder / "said.json").read_text(encoding="utf-8")), log.all("model.step"), listed[row["task"]]
    if made["request"] != row["request"]:
        raise ValueError(f"the list has another request for {row['task']}")
    replies = [Reply(**each["reply"] | {"action": each["reply"]["action"] and action_from_json(each["reply"]["action"])}) for each in said]
    stored = []
    for unit, step, each in zip(units(log, folder, out, replies, {}, "screen-{}.png"), steps, said):
        about = {"wrote": step["wrote"], **({"odds": each["odds"]} if each["odds"] else {}), **({"problem": step["problem"]} if "problem" in step else {})}
        stored.append(replace(unit, info=about | unit.info, learn=False))
    zero, name = steps[0]["audio"][0], f"{name}-{folder.name}"
    shutil.copyfile(folder / "audio.wav", out / "audio" / f"{name}.wav")
    clip, _ = spoken(made, clips)
    return Session(
        id=name, split="train", audio=f"audio/{name}.wav", units=tuple(stored),
        sources=tuple(dict.fromkeys([*made_by(row["task"], made), *(Source(**each) for each in clip["sources"]), source])),
        info={
            "language": made["lang"], "request": row["request"], "words": [{"t": round(word["t"] - zero, 3), "end": round(word["end"] - zero, 3), "text": word["text"]} for word in log.all("user.word")],
            "timing": "recorded", "agent": log.header["agent"], "task": row["task"], "way": row["way"], "try": row["number"], "end": row["stop"], "done": row["success"], **desk(made.get("start")),
            **{key: row[key] for key in ("missing", "unasked", "taken back", "lost", "actions", "dock") if key in row}, **{key: made[key] for key in ("app", "program", "functions", "begins") if key in made}, "pointer": False, "slips": [],
        },
    )
