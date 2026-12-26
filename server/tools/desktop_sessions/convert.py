"""Turns the log of a run on a desktop into a session (docs/design/session-file.md) with everything at the time at which it really happened.

It does not matter who acted. The run can be one of `record` or one that native_eval has made with a trained model.
"""

import hashlib
import json
import os
import random
import wave
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import replace
from functools import cache
from pathlib import Path
from typing import Any

import numpy as np
from desktops.voice import HISS_DBFS, WORD_ERR_SECONDS, clip_id
from PIL import Image
from sd_server import eventlog
from sd_server.native.format import Codec, Result, to_result
from sd_server.native.session_file import SAMPLE_RATE, Session, Source, StoredUnit

from .made import ADDING, turning
from .program import FINISH, LOOK_SECONDS

# Lines that are a request by themselves.
WHOLE = ("switch", *ADDING)
PAGES = Path(__file__).parents[1] / "closed_loop" / "static" / "world"
REAL = (Source("LibreOffice", "7.3.7.2", "MPL-2.0", "the program and its interface"), Source("Ubuntu", "22.04", "GPL-3.0 and others", "the desktop, its fonts and its pictures"))


@cache
def pages() -> str:
    """A hash of the applications, because the pages have no version of their own."""
    files = sorted(path for path in PAGES.rglob("*") if path.is_file())
    return hashlib.sha256(b"".join(hashlib.sha256(path.read_bytes()).digest() for path in files)).hexdigest()[:12]


def read_clip(folder: Path, name: str) -> tuple[dict[str, Any], np.ndarray]:
    rows = map(json.loads, (folder / "clips.jsonl").read_text(encoding="utf-8").splitlines())
    with wave.open(str(folder / "clips" / f"{name}.wav")) as file:
        return next(row for row in rows if row["id"] == name), np.frombuffer(file.readframes(file.getnframes()), "<i2")


def save_screen(picture: Image.Image, out: Path) -> str:
    """The same picture gets the same name in all sessions, and another process may be saving it right now."""
    name = f"screens/{hashlib.sha256(picture.tobytes()).hexdigest()[:20]}.webp"
    if not (out / name).exists():
        part = out / f"{name}.{os.getpid()}"
        picture.save(part, "WEBP", lossless=True, quality=50, method=2)
        part.replace(out / name)
    return name


def units(log: eventlog.Episode, folder: Path, out: Path, codec: Codec, notes: Mapping[str, dict[str, Any]]) -> list[StoredUnit]:
    """`notes` can say more about a unit. A click that missed by accident belongs to the session, but nobody should learn it."""
    actions, zero = log.actions(), log.all("model.step")[0]["audio"][0]
    sent: dict[int, list[dict[str, dict[str, Any]]]] = {}
    for stages in actions.values():
        sent.setdefault(stages["requested"].get("step"), []).append(stages)
    units, shown = [], None
    for step in log.all("model.step"):
        fields: dict[str, Any] = {}
        for number in step.get("screens", ()):
            with Image.open(folder / f"{number}.png") as picture:
                name = save_screen(picture.convert("RGB"), out)
            if name != shown:
                fields["screen"] = shown = name
        if "results" in step:
            ended = [actions[name]["finished"] for name in step["results"]]
            fields["result"] = to_result([Result(event["status"], event.get("code")) for event in ended])
        reply = codec.read_reply(codec.split(codec.tokenizer.encode(step["wrote"], add_special_tokens=False)))
        info = dict(notes.get(str(step["id"]), {}))
        learn = info.pop("learn", True) and "slip" not in info and not info.get("detour")
        if commands := sent.get(step["id"]):
            times = {"sent": commands[0]["sent"], "started": commands[0].get("started"), "visible": commands[0].get("visible"), "ended": commands[-1].get("finished")}
            info = info | {name: round(event["t"] - zero, 3) for name, event in times.items() if event}
        units.append(StoredUnit(**fields, reply=reply, info=info, learn=learn))
    return units


def needless(log: eventlog.Episode, stored: Sequence[StoredUnit], ends: Iterable[float]) -> set[int]:
    """The units in which nothing went out although somebody had just said all of a line, no action was open and nothing was loading.

    `ends` has the times at which the lines were over. A program can have good reasons to wait there, but none that a model could see.
    """
    heard = [step["audio"][1] for step in log.all("model.step")]
    loading = [(event["t"], event["value"].get("os", {}).get("loading", False)) for event in log.all("state")]

    def loads(t: float) -> bool:
        return next((value for at, value in reversed(loading) if at <= t), False)

    out, over, is_open = set(), False, False
    for number, unit in enumerate(stored):
        over = over or any(end <= heard[number] and (not number or end > heard[number - 1]) for end in ends)
        is_open = is_open and not unit.result
        if unit.reply.action:
            over, is_open = False, unit.reply.action != FINISH
        elif over and not is_open and not loads(heard[number]) and not loads(heard[number] + LOOK_SECONDS):
            out.add(number)
    return out


def further(kinds: Sequence[str], texts: Sequence[str], lines: Sequence[Sequence[Mapping[str, Any]]], zero: float) -> dict[str, Any]:
    """What the user said after the request and when, in seconds, and the units from which the model stops and goes on because of it."""
    said, note = [], {"kind": kinds[0]}
    for number, (text, line) in enumerate(zip(texts, lines)):
        heard = [word for word in line if word["text"]]
        said.append({"text": text, "starts": round(heard[0]["t"] - zero, 3), "ends": round(heard[-1]["end"] - zero, 3)})
        if number and (kind := kinds[number - 1]) not in ADDING:
            clear = line[turning(kind, [word["text"] for word in line], [word["text"] for before in lines[:number] for word in before]) - 1]["end"] - zero
            said[-1]["clear"] = round(clear, 3)
            note |= {"stops": int(clear + WORD_ERR_SECONDS), "goes on": int(heard[-1]["end"] - zero + WORD_ERR_SECONDS)}
    whole = [said[0], *(part for part, kind in zip(said[1:], kinds) if kind in WHOLE)]
    return {
        "requests": [{name: part[name] for name in ("text", "starts", "ends")} for part in whole],
        "midway": note | {"said": [{"kind": kind} | part for kind, part in zip(kinds, said[1:])]},
    }


def made_by(task: str, made: Mapping[str, Any]) -> list[Source]:
    """The programs in the picture, and whoever made the task. The lists of ubuntu_tasks name the models in a way of their own."""
    known = made.get("sources", ())
    if "functions" not in made:
        return [Source("OpenDive desktop applications", pages(), "MIT", task), *(Source(**source) for source in known)]
    models = [(part, *known[part].rpartition(" ")) for part in ("contents", "request", "understood") if " " in known.get(part, "")]
    return [*REAL, *(Source(name, version, known["license"], f"{part} of {task}") for part, name, _, version in models)]


def convert(name: str, folder: Path, clips: Path, out: Path, codec: Codec, training: Mapping[str, dict[str, Any]]) -> Session:
    """`folder` has the log, the pictures and the result of one run. The files of the session go into `out`.

    `training` has the tasks that were made for training. A run of any other task becomes a test session, because the tasks of
    closed_loop measure models and a closed model wrote them.
    """
    log, row = eventlog.load(folder / "log.jsonl"), json.loads((folder / "result.json").read_text(encoding="utf-8"))
    made = training.get(row["task"])
    if made and made["request"] != "".join(row["lines"][:1]):
        raise ValueError(f"the list has another request for {row['task']}")
    zero = log.all("model.step")[0]["audio"][0]
    stored = units(log, folder, out, codec, row.get("notes", {}))

    said = log.all("user.word")
    quiet = np.random.default_rng(random.Random(name).getrandbits(32)).normal(0, 32767 * 10 ** (HISS_DBFS / 20), len(stored) * SAMPLE_RATE)
    sound, spoken, lines = quiet.round().astype("<i2"), [], []
    for number, clip_name in enumerate(row.get("clips") or map(clip_id, row["lines"]), 1):
        if words := [word for word in said if word["line"] == str(number)]:
            clip, speech = read_clip(clips, clip_name)
            first = next(word["t"] for word in clip["words"] if word["role"] != "other")
            start = round((words[0]["t"] - first - zero) * SAMPLE_RATE)
            speech = speech[: len(sound) - start]
            sound[start : start + len(speech)] = speech
            spoken.append(clip)
            aside = [word["role"] == "aside" for word in clip["words"] if word["role"] != "other"]
            lines.append([word | ({"text": ""} if other else {}) for word, other in zip(words, aside)])
    ends = [max(word["end"] for word in line if word["text"]) for line in lines]
    late = needless(log, stored, ends)
    stored = [replace(unit, learn=False) if number in late else unit for number, unit in enumerate(stored)]
    with wave.open(str(out / "audio" / f"{name}.wav"), "wb") as file:
        file.setparams((1, 2, SAMPLE_RATE, 0, "NONE", ""))
        file.writeframes(sound.tobytes())
    sources = [*made_by(row["task"], made or {}), *(Source(**source) for source in [*row.get("sources", ()), *(source for clip in spoken for source in clip["sources"])])]
    return Session(
        id=name, split="train" if made else "test", audio=f"audio/{name}.wav", units=tuple(stored),
        sources=tuple(dict.fromkeys(sources)),
        info={
            **({"language": spoken[0]["lang"], "request": spoken[0]["intended"]} if spoken else {"language": made["lang"], "kind": "nobody asks"}),
            "words": [{"t": round(word["t"] - zero, 3), "end": round(word["end"] - zero, 3), "text": word["text"]} for word in said],
            "timing": "recorded", "agent": log.header["agent"], "task": row["task"], "round": row.get("round", 1),
            "pointer": row.get("pointer", True), "slips": [unit.info["slip"] for unit in stored if "slip" in unit.info],
            **({"by itself": made["alone"]["comes"]} if made and "alone" in made else {}),
            **(further([line["kind"] for line in made["lines"]], [clip["intended"] for clip in spoken], lines, zero) if made and len(lines) > 1 else {}),
            **{name: row[name] for name in ("allowed", "useless", "handover", "from", "astray", "dead") if name in row},
            **({name: made[name] for name in ("app", "functions", "begins")} if made and "functions" in made else {}),
        },
    )
