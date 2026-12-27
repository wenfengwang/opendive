"""Turns a recording into a session (docs/design/session-file.md). The log says when everything really happened."""

import json
import random
import wave
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
from desktop_sessions.convert import further, needless, read_clip, units, written
from desktops.voice import HISS_DBFS
from PIL import Image
from sd_server import eventlog
from sd_server.native.format import Click, Codec, Press, TypeText
from sd_server.native.session_file import SAMPLE_RATE, Session, Source, StoredUnit

Row = dict[str, Any]
CLOCK_PIXELS = 40
TIMES = ("sent", "started", "visible", "ended")
LIBREOFFICE = Source("LibreOffice", "7.3.7.2", "MPL-2.0", "the program and its interface")
# What was done without effect, see person.py, and what helped then, by how it is called in the notes.
WHY = {"dock": "open already", "tab": "open already", "again": "selected already", "beside": "beside", "words": "beside", "entry": "gray", "early": "gray"}
HELPS = {"tool: ": "a button", "side: ": "a button", "open the menu of the right button": "the right button", "open the menu ": "the menu", "menu: ": "the menu", "keys: ": "a key"}
# What can be seen after the last step has failed, see Person.fail.
FAILED = {"value": "something else", "range": "something else", "dialog": "nothing there", "empty": "nothing there"}
UBUNTU = Source("Ubuntu", "22.04", "GPL-3.0 and others", "the desktop, its fonts and its pictures")


def made_by(row: Row) -> list[Source]:
    """The open-weight models that wrote the contents and the request, or checked it, and the files that come from somebody else."""
    out = []
    for file in row["sources"].get("files", {}).values():
        authors = "; ".join(file.get("authors", []))
        out.append(Source(file["title_of_source"], file["version"], file["license"], f"{file['source']}, by {authors}" if authors else file["source"]))
    for part in ("contents", "request", "understood"):
        maker = row["sources"].get(part, "")
        name, _, version = maker.rpartition(" ")
        if name and maker != "see files":
            out.append(Source(name, version, row["sources"]["license"], f"{part} of {row['id']}"))
    return out


def idle(stored: Sequence[StoredUnit], out: Path) -> set[int]:
    """The clicks after which everything on the screen but the clock is as before. One that puts the cursor somewhere is needed for what is written next."""
    look = lambda name: np.asarray(Image.open(out / name))[CLOCK_PIXELS:]
    found, shown, clicked = set(), None, None
    for number, unit in enumerate(stored):
        if unit.screen and clicked is not None and (look(unit.screen) != look(shown)).any():
            clicked = None
        shown = unit.screen or shown
        if action := unit.reply.action:
            if clicked is not None and not isinstance(action, TypeText | Press):
                found.add(clicked)
            clicked = number if isinstance(action, Click) and unit.learn else None
    return found


def prompt(stored: Sequence[StoredUnit]) -> list[StoredUnit]:
    """The units without those in which the recorder was late for no reason, as if each action had gone out at once. Nothing happens in them."""
    out: list[StoredUnit] = []
    held: list[StoredUnit] = []
    gone = 0
    for unit in stored:
        if unit.info.get("late"):
            held.append(unit)
            continue
        gone += len(held)
        together = [unit, *reversed(held)]
        times = {name: round(unit.info[name] - gone, 3) for name in TIMES if name in unit.info}
        out.append(replace(unit, screen=next((u.screen for u in together if u.screen), None), result=next((u.result for u in together if u.result), None), info=unit.info | times))
        held = []
    return out


def without_waiting(stored: Sequence[StoredUnit]) -> list[StoredUnit]:
    """Nothing is to be learned from the wait after a click that has done nothing."""
    out, waits = [], False
    for unit in stored:
        waits = bool(unit.info.get("idle")) if unit.reply.action else waits
        out.append(replace(unit, learn=False) if waits else unit)
    return out


def after_slips(stored: Sequence[StoredUnit]) -> list[StoredUnit]:
    """Once the picture shows that something went wrong, nothing is to be learned from the wait before it is put right."""
    out, slipped, is_open = [], False, False
    for unit in stored:
        is_open = is_open and not unit.result
        if unit.reply.action:
            slipped, is_open = bool(unit.info.get("slip")) and not unit.learn, True
        out.append(replace(unit, learn=False) if slipped and not is_open and not unit.reply.action else unit)
    return out


def closed_again(stored: Sequence[StoredUnit]) -> list[StoredUnit]:
    """It was wrong to open a menu that is closed again with nothing chosen from it."""
    out, opened = [*stored], None
    for n, unit in enumerate(stored):
        if unit.reply.action:
            what = unit.info.get("what", "")
            if opened is not None and what.startswith("close the menu"):
                out[opened] = replace(out[opened], learn=False)
            opened = n if what.startswith("open the menu") else None
    return out


def after_failing(stored: Sequence[StoredUnit], what: str) -> list[StoredUnit]:
    """The units with what can be seen after the last step has failed, and without anything to learn until somebody has seen it."""
    out, waits = [], False
    for unit in stored:
        if unit.reply.action:
            waits = unit.info.get("slip") == "failed"
            out.append(replace(unit, info=unit.info | {"failed": what}) if waits else unit)
        else:
            out.append(replace(unit, learn=False, info=unit.info | {"quiet": True}) if waits else unit)
    return out


def in_vain(row: Row, units: Sequence[tuple[bool, Row]]) -> Row:
    """What was tried without effect and how often, what helped then, and how much of the picture was different all the same. Each unit is whether something is done in it, and its `info`."""
    tries = [n for n, (_, info) in enumerate(units) if info.get("slip") in ("dead", "ignored")]
    if not tries:
        return {}
    after = next((info["what"] for acts, info in units[tries[-1] + 1 :] if acts and info.get("what")), "")
    helps = next((name for start, name in HELPS.items() if after.startswith(start)), "to select it first")
    return {"dead": {"why": WHY.get(row.get("dead", {}).get("how"), "missed"), "times": len(tries), "helps": helps, "changed": max(units[n][1].get("changed", 0) for n in tries)}}


def say(name: str, words: Sequence[Row], clips: Sequence[tuple[Row, np.ndarray]], seconds: int, zero: float) -> np.ndarray:
    """The sound of a session: everything that was said, at its time, and the same quiet hiss in between."""
    quiet = np.random.default_rng(random.Random(name).getrandbits(32)).normal(0, 32767 * 10 ** (HISS_DBFS / 20), seconds * SAMPLE_RATE)
    sound = quiet.round().astype("<i2")
    for number, (clip, speech) in enumerate(clips, 1):
        start = round((next(word["t"] for word in words if word["line"] == str(number)) - clip["words"][0]["t"] - zero) * SAMPLE_RATE)
        speech = speech[: len(sound) - start]
        sound[start : start + len(speech)] = speech
    return sound


def said_midway(row: Row, words: Sequence[Row], zero: float) -> Row:
    """What the user said after the request, and from when on the model stops and goes on because of it."""
    if not (more := row.get("lines")):
        return {}
    kinds = [line.get("kind", "ask") for line in more]
    lines = [[word for word in words if word["line"] == str(number)] for number in range(1, len(more) + 2)]
    if row.get("points"):
        ends = [[word for word in line if word["text"]] for line in lines]
        return {"requests": [{"text": text, "starts": round(line[0]["t"] - zero, 3), "ends": round(line[-1]["end"] - zero, 3)} for text, line in zip([row["request"], *(line["text"] for line in more)], ends)]}
    # Somebody who says something for nobody takes nothing back.
    out = further(["add" if kind == "nothing" else kind for kind in kinds], [row["request"], *(line["text"] for line in more)], lines, zero)
    out["midway"]["kind"] = kinds[0]
    for kind, one in zip(kinds, out["midway"]["said"]):
        one["kind"] = kind
    out["requests"] = [out["requests"][0], *(one for one in out["requests"][1:] if one["text"] not in [line["text"] for line in more if line["kind"] == "nothing"])]
    return out


def convert(name: str, folder: Path, row: Row, clips: Sequence[tuple[Path, str]], out: Path, codec: Codec) -> Session:
    """`clips` has the folder and the name of everything that is said, the request first."""
    log, result = eventlog.load(folder / "log.jsonl"), json.loads((folder / "result.json").read_text(encoding="utf-8"))
    zero = log.all("model.step")[0]["audio"][0]
    said = log.all("user.word")
    stored = units(log, folder, out, written(log, codec), result["notes"])
    # Nothing on the screen or in the sound explains why nobody acts there.
    waited = needless(log, stored, [max(word["end"] for word in said if word["line"] == number) for number in {word["line"] for word in said}])
    stored = prompt([replace(unit, learn=False) if n in waited else unit for n, unit in enumerate(stored)])
    useless = idle(stored, out)
    stored = after_slips(without_waiting(closed_again([replace(unit, learn=False, info=unit.info | {"idle": True}) if n in useless else unit for n, unit in enumerate(stored)])))
    if fails := row.get("fails"):
        stored = after_failing(stored, FAILED[fails["how"]])
    spoken = [read_clip(*clip) for clip in clips]
    sound = say(name, said, spoken, len(stored), zero)
    with wave.open(str(out / "audio" / f"{name}.wav"), "wb") as file:
        file.setparams((1, 2, SAMPLE_RATE, 0, "NONE", ""))
        file.writeframes(sound.tobytes())
    sources = [*([LIBREOFFICE] if row["app"] != "terminal" or row["start"].get("open") else []), UBUNTU, *made_by(row), *(Source(**source) for clip, _ in spoken for source in clip["sources"])]
    return Session(
        id=name, split="train", audio=f"audio/{name}.wav", units=tuple(stored), sources=tuple(dict.fromkeys(sources)),
        info={
            "language": row["lang"], "request": row["request"], "words": [{"t": round(w["t"] - zero, 3), "end": round(w["end"] - zero, 3), "text": w["text"]} for w in said],
            "timing": "recorded", "agent": "office_sessions", "task": row["id"], "group": row.get("group", row["id"].partition("-again")[0]), "app": row["app"], "kind": "find" if "effect" in row else "cells" if row.get("points") else "look up" if "look up" in row["functions"] else "task", "seed": result["seed"],
            **said_midway(row, said, zero), **({"failed": fails, "twin": row.get("twin", "")} if fails else {}), **({"pair": row["pair"], "look": row["look"], "nothing": row["nothing"]} if row.get("look") else {}), "pointer": result["pointer"], "slips": result["slips"], "window": result["clothes"], **({"dock": result["dock"]} if result.get("dock") else {}), "begins": row["begins"], "looks": sum(n.get("slip") == "elsewhere" and n["what"].startswith(("look in the menu", "look in the side bar")) for n in result["notes"].values()), **in_vain(row, [(unit.reply.action is not None, unit.info) for unit in stored]), **({"functions": [row["command"].removeprefix(".uno:")], "said_by": row["said_by"]} if "effect" in row else {"functions": row["functions"]}),
        },
    )
