"""Puts a spoken request in front of a task that was played in an application (docs/design/session-file.md).

The applications have no time of their own, so all times are set by rule. The shares are close to what was measured in sessions recorded on desktops:
- The first action goes out in the unit in which the request ends, and each later one in the unit in which the screen shows what the one before has done. Some come one
  to three units late, and what happens in between is not learned.
- A result takes one unit, sometimes two, and typing takes a second more for every 30 characters. The changed screen arrives with the result or one unit later. When the
  computer is slow, the pictures with a sign that turns come first.
- If nothing changes on the screen, the next action follows after one to three units.
- The task ends in the unit that shows that it is done, or one or two units later if hardly anything can be seen of it. After that, the user goes on without asking for anything.
"""

import hashlib
import json
import random
from collections import Counter, defaultdict
from collections.abc import Iterator
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from pathlib import Path
from typing import Any

import numpy as np
from desktop_sessions.convert import save_screen
from PIL import Image
from public_data.sessions import end_of_request, recording, start_of_clip
from sd_server.native.format import Action, Click, Drag, Hover, Press, Reply, Result, Scroll, Status, TypeText
from sd_server.native.session_file import Session, Source, StoredUnit, write

from .model import READER, WRITER
from .steps import USABLE, last

HERE = Path(__file__).parent
Row = dict[str, Any]
TYPED_PER_SECOND = 30
LATE, FIRST_LATE, NEXT_LATE = (1, 3), 0.15, 0.10
SLOW_RESULT, SLOW_SCREEN = 0.04, 0.15
UNCHANGED = (1, 2, 3), (0.2, 0.6, 0.2)
LITTLE = 0.002
AFTER, LONG_AFTER, LONG = (3, 6), (11, 13), 0.1
BEFORE = 0, 0, 1, 1, 2


def action(line: Row) -> Action:
    at = tuple(line.get("grid", ()))
    match line["kind"]:
        case "move":
            return Hover(at)
        case "click":
            return Click(at, line.get("button", "left"), line.get("count", 1))
        case "drag":
            return Drag(tuple(line["from"]), at)
        case "scroll":
            return Scroll(line["axis"], line["ticks"])
        case "type":
            return TypeText(line["text"])
        case "press":
            return Press(line["keys"])
    raise ValueError(f"not an input: {line['kind']}")


def share(one: Path, other: Path) -> float:
    """How much of the picture is different."""
    with Image.open(one) as a, Image.open(other) as b:
        return float((np.asarray(a.convert("RGB")) != np.asarray(b.convert("RGB"))).any(axis=2).mean())


def timeline(task: Row, spoken: float, little: bool, rng: random.Random) -> list[StoredUnit]:
    """`spoken` is when the request ends, and `little` says that the last input changes hardly anything on the screen."""
    units: dict[int, Row] = defaultdict(dict)
    at, shots, log = int(spoken), task["shots"], task["log"]

    def late(chance: float) -> int:
        wait = rng.randint(*LATE) if rng.random() < chance else 0
        for unit in range(at, at + wait):
            units[unit]["learn"] = False
        return wait

    first = [*task["before"], shots[0]][-1 - rng.choice(BEFORE):]
    changes = sorted(rng.sample(range(1, at), min(len(first), at) - 1))
    first = first[-1 - len(changes):]
    for unit, picture in zip((0, *changes), first):
        units[unit]["screen"] = picture
    at += late(FIRST_LATE)
    for number, (line, old, new) in enumerate(zip(log, shots, shots[1:]), 1):
        info = {key: line[key] for key in ("box", "to", "label", "slip") if line.get(key)}
        units[at] |= {"reply": Reply(action=action(line)), "info": info, "learn": line.get("slip") != "missed"}
        at += (2 if rng.random() < SLOW_RESULT else 1) + len(line.get("text", "")) // TYPED_PER_SECOND
        units[at]["result"] = Result("succeeded")
        for picture in line.get("busy", ()):
            units[at]["screen"] = picture
            at += rng.choice((1, 1, 2))
        if new != old:
            at += not line.get("busy") and rng.random() < SLOW_SCREEN
            units[at]["screen"] = new
        else:
            at += rng.choices(*UNCHANGED)[0]
        if number < len(log):
            at += late(NEXT_LATE)
        elif new != old and little:
            at += rng.randint(0, 2)
    units[at]["reply"] = Reply(action=Status("finish"))
    rest = rng.randint(*(LONG_AFTER if rng.random() < LONG else AFTER))
    pictures = task["after"][:rest]
    for unit, picture in zip(sorted(rng.sample(range(at + 1, at + rest), min(len(pictures), rest - 1))), pictures):
        units[unit]["screen"] = picture
    return [StoredUnit(**units.get(unit, {})) for unit in range(at + rest + 1)]


def sources(design: Row, task: str, icons: Row, runtime: str, clip: Row) -> tuple[Source, ...]:
    return tuple(dict.fromkeys((
        Source(**WRITER, item=design["id"]), Source(**READER, item=task), Source(icons["name"], icons["version"], icons["license"]), Source("OpenDive runtime for made applications", runtime, "MIT"),
        Source("Fonts of Debian 12", "20261220", "listed in server/tools/made_apps/image"), *(Source(**source) for source in clip["sources"]),
    )))


def build(job: tuple[Path, Row, Row, Path], out: Path, icons: Path, runtime: str, name: str, seed: int) -> Session:
    app, task, clip, sound = job
    design = json.loads((app / "design.json").read_text(encoding="utf-8"))
    rng, shots = random.Random(f"{seed}/{name}/{task['id']}"), [app / "play" / "frames" / f"{shot}.png" for shot in task["shots"]]
    wait = start_of_clip(clip["words"], rng)
    units, names = timeline(task, wait + end_of_request(clip["words"]), share(*shots[-2:]) < LITTLE, rng), {}
    for unit in units:
        if unit.screen and unit.screen not in names:
            with Image.open(app / "play" / "frames" / f"{unit.screen}.png") as picture:
                names[unit.screen] = save_screen(picture.convert("RGB"), out)
    units = [StoredUnit(unit.screen and names[unit.screen], unit.result, unit.reply, unit.info, unit.learn) for unit in units]
    audio = out / "audio" / f"{name}-{task['id']}.wav"
    audio.write_bytes(recording(sound, wait, len(units), rng.getrandbits(32)))
    return Session(
        id=f"{name}-{task['id']}", split=clip["split"], audio=f"audio/{audio.name}", units=tuple(units),
        sources=sources(design, task["id"], json.loads((icons / f"{design['icons']}.json").read_text(encoding="utf-8"))["source"], runtime, clip),
        info={
            "language": clip["lang"], "request": clip["intended"], "timing": "set by rule, not recorded", "pointer": False, "app": design["id"], "app language": design["language"], "task": task["id"], "asked": task["asked"],
            "goals": [goal for goal, _ in task["goals"]], "inputs": task["inputs"], "look": design["look"], "pixels": design["screen"][:2],
            "words": [{"t": round(word["t"] + wait, 3), "end": round(word["end"] + wait, 3), "text": word["text"]} for word in clip["words"] if word["role"] != "other"],
        },
    )


def listed(path: Path) -> list[Row]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def spoken(task: Row) -> str:
    """What the recording of a request is called. It changes with the words, because an application can get other tasks later."""
    return f"{task['id']}-{hashlib.sha256(task['request'].encode()).hexdigest()[:6]}"


def requests(root: Path, out: Path, size: int, without: set[str]) -> int:
    """Writes the requests for training that are not in `without` as lists for voices.casual, each with up to `size` of them."""
    rows = []
    for app in sorted(path.parent for path in root.glob("*/steps")):
        row = last(app)
        if row["next"] in USABLE and row["design"]["use"] == "training":
            rows += [{"id": spoken(task), "lang": task["lang"], "split": "train", "text": task["request"]} for task in row["said"] if "request" in task and spoken(task) not in without]
    random.Random(len(without)).shuffle(rows)
    out.mkdir(parents=True, exist_ok=True)
    for start in range(0, len(rows), size):
        (out / f"p{len(without) + start:06d}.jsonl").write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows[start : start + size]), encoding="utf-8")
    return len(rows)


def good(folder: Path) -> set[str] | None:
    """The recordings that a second listener understood, if one has listened."""
    path = folder / "fine.txt"
    return set(path.read_text(encoding="utf-8").split()) if path.exists() else None


def jobs(root: Path, speech: list[Path]) -> Iterator[tuple[Path, Row, Row, Path]]:
    clips = {clip["id"]: (clip, folder / "clips" / f"{clip['id']}.wav") for folder in speech for fine in [good(folder)] for clip in listed(folder / "clips.jsonl") if not clip["noise"] and (fine is None or clip["id"] in fine)}
    for app in sorted(path.parent for path in root.glob("*/steps")):
        row = last(app)
        if row["next"] in USABLE:
            said = {task["id"]: spoken(task) for task in row["said"] if "request" in task}
            yield from ((app, task, *clips[said[task["id"]]]) for task in listed(app / "play" / "tasks.jsonl") if said.get(task["id"]) in clips)


def version() -> str:
    """A hash of the program that runs the applications, because it has no version of its own."""
    return hashlib.sha256(b"".join((HERE / name).read_bytes() for name in ("runtime.js", "shell.html"))).hexdigest()[:12]


def build_all(root: Path, speech: list[Path], icons: Path, out: Path, name: str, seed: int, at_once: int) -> Counter:
    for each in ("audio", "screens"):
        (out / each).mkdir(parents=True, exist_ok=True)
    todo = [*jobs(root, speech)]
    with ProcessPoolExecutor(at_once) as pool:
        sessions = [*pool.map(partial(build, out=out, icons=icons, runtime=version(), name=name, seed=seed), todo, chunksize=8)]
    write(out / f"{name}.jsonl", sessions)
    return Counter(session.split for session in sessions)
