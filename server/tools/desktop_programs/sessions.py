"""Turns the recordings of record.py that are right into sessions (docs/design/session-file.md)."""

import json
import random
import re
import wave
from collections import defaultdict
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import replace
from pathlib import Path

import numpy as np
from desktop_sessions.convert import further, needless, read_clip, units, written
from desktops.voice import HISS_DBFS
from PIL import Image
from sd_server import eventlog
from sd_server.native.format import Codec, Status
from sd_server.native.session_file import SAMPLE_RATE, Session, Source, StoredUnit

from .eyes import Row

FINISH = Status("finish")
TIMES = ("sent", "started", "visible", "ended")
UBUNTU = Source("Ubuntu", "22.04", "GPL-3.0 and others", "the desktop, its fonts and its pictures")
PROGRAMS = {
    "mail": Source("Thunderbird", "140.7.1esr", "MPL-2.0", "the program and its interface"),
    "code": Source("VSCodium", "1.91.1.24193", "MIT", "the program and its interface"),
    "picture": Source("GIMP", "2.10.30", "GPL-3.0", "the program and its interface"),
    "player": Source("VLC", "3.0.16", "GPL-2.0", "the program and its interface"),
}
# After so many tasks that want something else from a program, whatever is always different comes from the program itself.
SEVERAL = 3
# Why a step had no effect, and what helps, by the name that person.py has for it.
WHY = {"beside": ("beside", "the right place"), "chosen": ("open already", "the next step"), "off": ("grey button", "the next step"), "single": ("one click", "two clicks"), "write": ("no cursor", "a click into it first")}
# With less of the screen changed than this, nobody can see that something has happened.
SAME = 0.0002
# Nobody has to learn to wait longer than this for a picture that does not change.
MOST_WAITING = 3


def plain(key: str) -> str:
    return re.sub(r"\d+", "#", key)


def besides(rows: Iterable[Row], results: Mapping[str, Row]) -> set[tuple[str, str]]:
    """What each program writes down by itself, whatever is done in it. What any of the tasks is about does not belong to it."""
    seen, wanted = defaultdict(set), set()
    for row in rows:
        changed = {key: value for part in (row, *row.get("then", ())) for key, value in part["changed"].items()}
        wanted |= {(row["program"], plain(key)) for key in changed}
        for key in results[row["id"]]["unasked"]:
            seen[row["program"], plain(key)].add(json.dumps(changed, sort_keys=True))
    return {key for key, tasks in seen.items() if len(tasks) >= SEVERAL} - wanted


def right(row: Row, result: Row, usual: Collection[tuple[str, str]] = ()) -> bool:
    """Whether a recording is what was asked for: everything is different that should be, and nothing else apart from what is `usual`."""
    return result["done"] and result["ended"] == "finish" and not result["problem"] and not result["log"] and all((row["program"], plain(key)) in usual for key in result["unasked"])


def far(one: Path, other: Path) -> float:
    """How much of the screen below the clock looks different."""
    a, b = (np.asarray(Image.open(path).convert("RGB"))[40:].astype(int) for path in (one, other))
    return float((np.abs(a - b) > 12).any(2).mean())


def slow(stored: Sequence[StoredUnit], heard: Callable[[int], float]) -> set[int]:
    """The units in which nothing is done although the screen shows already what went wrong. If it had gone right, that would be said in the first of them, and nobody may be able to tell the two apart by counting. `heard` says when the last word before a unit was over."""
    out: set[int] = set()
    acts = [number for number, unit in enumerate(stored) if unit.reply.action]
    for one, two in zip(acts, acts[1:]):
        wrong = stored[one].info.get("slip") or any(unit.info.get("rest") for unit in stored[one + 1 : two])
        if not wrong or stored[two].info.get("slip") or not any(unit.screen for unit in stored[one + 1 : two + 1]):
            continue
        seen = next(number for number in range(one + 1, two + 1) if stored[number].screen or stored[number].result)
        if heard(two) <= seen and not any(unit.result for unit in stored[seen + 1 : two + 1]):
            out |= {*range(seen, two)}
    return out


def prompt(stored: Iterable[StoredUnit], without: Collection[int] = ()) -> tuple[list[StoredUnit], list[int]]:
    """Without the units in which it was late for no reason, and the numbers of those."""
    done, held, left = [], [], []
    for number, unit in enumerate(stored):
        if unit.info.get("late") or number in without:
            held.append(unit)
            left.append(number)
            continue
        together = [unit, *reversed(held)]
        times = {name: round(unit.info[name] - len(left), 3) for name in TIMES if name in unit.info}
        done.append(replace(unit, screen=next((u.screen for u in together if u.screen), None), result=next((u.result for u in together if u.result), None), info=unit.info | times))
        held = []
    return done, left


def not_learned(unit: StoredUnit) -> StoredUnit:
    return replace(unit, learn=False, info=unit.info | {"late": True}) if unit.learn else unit


def patient(stored: Sequence[StoredUnit], looks_different: Callable[[str, str], bool]) -> list[StoredUnit]:
    """Leaves out of what is learned the waiting that a picture gives no reason for, and lets it be done only once that can be seen."""
    out = [*stored]
    acts = [number for number, unit in enumerate(out) if unit.reply.action]
    shown = [number for number, unit in enumerate(out) if unit.screen]
    last = lambda number: max((n for n in shown if n <= number), default=None)

    def pairs() -> Iterable[tuple[int, int]]:
        acts = [number for number, unit in enumerate(out) if unit.reply.action]
        return [(one, two) for one, two in zip(acts, acts[1:]) if out[one].reply.action != FINISH]

    for one, two, after in zip(acts, acts[1:], [*acts[2:], len(out)]):
        if out[two].reply.action != FINISH or out[one].reply.action == FINISH:
            continue
        before, now, then = last(one), last(two), next((n for n in shown if two < n < after), None)
        if then is None or before is None or before != now and looks_different(out[before].screen, out[now].screen) or not looks_different(out[now].screen, out[then].screen):
            continue
        out[then], out[two] = replace(out[then], reply=replace(out[then].reply, action=FINISH)), replace(out[two], reply=replace(out[two].reply, action=None))
    for one, two in pairs():
        if out[one].learn:
            continue
        # A field can have the cursor without showing it. The click into it is right, although nothing can be seen after it.
        field = out[two].info.get("what", "").removeprefix("write into ")
        if out[one].info.get("idle") and not out[one].info.get("slip") and out[one].info.get("what") == f"put the cursor into {field}":
            out[one] = replace(out[one], learn=True, info={name: value for name, value in out[one].info.items() if name != "idle"})
        # After a step that did nothing or went wrong there is nothing to wait for.
        out[one + 1 : two] = map(not_learned, out[one + 1 : two])
    for one, two in pairs():
        first = two
        while first - 1 > one and not out[first - 1].screen and not out[first - 1].info.get("rest"):
            first -= 1
        out[first + MOST_WAITING : two] = map(not_learned, out[first + MOST_WAITING : two])
        # Once a picture shows what the step has done, there is nothing to wait for.
        seen = next((number for number in range(one + 1, two) if out[number].screen), two)
        for number in range(seen, two):
            if not looks_different(out[last(number)].screen, out[last(two)].screen):
                out[number] = not_learned(out[number])
    return out


def called(step: Row) -> str:
    """What a step looks for, without what makes a pattern of it and without the keys that belong to it."""
    words = next((words for key in ("name", "has", "like") if (words := step.get(key))), "")
    return re.sub(r"\\(.)", r"\1", re.sub(r"^\^|\(,\|\$\)$| ?\(Ctrl.*$| ?\($|\$$", "", words))


def taken_back(parts: Sequence[Row], heard: Sequence[Sequence[Row]]) -> Row:
    """What there is to say about later requests for something that nobody can take back, in the form of desktop_sessions. `breaks off` of a request says after how many words the user calls it off, and has both halves."""
    if not any("quiet" in part or "breaks off" in part for part in parts[1:]):
        return {}
    said = [("", parts[0]["request"], heard[0])]
    for part, line in zip(parts[1:], heard[1:]):
        off = part.get("breaks off", {"after": len(line), "halves": [part["request"]]})
        said += zip(("ask", "cancel"), off["halves"], (line[: off["after"]], line[off["after"] :]))
    kinds, texts, lines = zip(*said)
    return further(kinds[1:], texts, lines, 0.0)


def convert(row: Row, folder: Path, clips: Mapping[str, Path], out: Path, codec: Codec, listed: str) -> Session:
    """`folder` has the recording of `row`, and `clips` says in which folder each clip is. The recording of the session and its pictures go into `out`.

    `row["source"]` says which program it is, unless that is one of PROGRAMS.
    """
    name, parts = f"{listed}-{row['id']}", [row, *row.get("then", ())]
    log, result = eventlog.load(folder / "log.jsonl"), json.loads((folder / "result.json").read_text(encoding="utf-8"))
    zero, said = log.all("model.step")[0]["audio"][0], log.all("user.word")
    lines = [[word for word in said if word["line"] == str(number)] for number in range(1, len(parts) + 1)]
    stored = units(log, folder, out, written(log, codec), {unit: {name: value for name, value in note.items() if name != "box"} for unit, note in result["notes"].items()})
    waited = needless(log, stored, [line[-1]["end"] for line in lines]) - {number for number, unit in enumerate(stored) if unit.info.get("held")}
    stored = [replace(unit, learn=False) if number in waited else unit for number, unit in enumerate(stored)]
    stored, late = prompt(stored, slow(stored, lambda unit: max((word["end"] - zero for word in said if word["t"] - zero < unit), default=0)))
    stored = patient(stored, lambda one, other: far(out / one, out / other) >= SAME)
    sound = np.random.default_rng(random.Random(name).getrandbits(32)).normal(0, 32767 * 10 ** (HISS_DBFS / 20), len(stored) * SAMPLE_RATE).round().astype("<i2")
    words, heard, requests, spoken = [], [], [], []
    for part, line in zip(parts, lines):
        clip, speech = read_clip(clips[part.get("clip", part["id"])], part.get("clip", part["id"]))
        spoken.append(clip)
        away = zero + sum(number < line[0]["t"] - zero for number in late)
        start = round((line[0]["t"] - clip["words"][0]["t"] - away) * SAMPLE_RATE)
        speech, start = speech[max(0, -start) :], max(0, start)
        speech = speech[: len(sound) - start]
        sound[start : start + len(speech)] = speech
        heard.append([{"t": round(word["t"] - away, 3), "end": round(word["end"] - away, 3), "text": word["text"]} for word in line])
        words += heard[-1]
        requests.append({"starts": heard[-1][0]["t"], "ends": heard[-1][-1]["end"], "text": part["request"]})
    if len({clip.get("voice") for clip in spoken}) > 1:
        raise ValueError(f"{name} has more than one voice")
    with wave.open(str(out / "audio" / f"{name}.wav"), "wb") as file:
        file.setparams((1, 2, SAMPLE_RATE, 0, "NONE", ""))
        file.writeframes(sound.tobytes())
    sources = [Source(**row["source"]) if "source" in row else PROGRAMS[row["program"]], UBUNTU, *(Source(**source) for made in [*parts, *spoken] for source in made["sources"])]
    dead = {"dead": dict(zip(("why", "helps"), WHY[result["dead"]])) | {"times": len(result["shares"]), "changed": [round(share, 5) for share in result["shares"]]}, "pauses": "recorded"} if result["shares"] else {}
    return Session(
        id=f"programs/{listed}/{row['id']}", split="train", audio=f"audio/{name}.wav", units=tuple(stored), sources=tuple(dict.fromkeys(sources)),
        info={
            "language": row["lang"], "request": row["request"], "words": words,
            **({"requests": requests, "tasks": [part["id"] for part in parts], "kinds": [part["kind"] for part in parts]} | taken_back(parts, heard) if len(parts) > 1 else {}),
            "timing": "recorded", "agent": "desktop_programs", "task": row["id"], "app": row["program"], "kind": row["kind"], "begins": row["view"],
            "astray": [called(step) for part in parts for place in part.get("astray", ()) for step in place["open"]],
            "names the function": row["says"], "pointer": result["pointer"], **dead, **{name: row[name] for name in ("where", "stays open") if name in row},
        },
    )
