"""Puts a spoken request in front of a task that was played in an application (docs/design/session-file.md).

The applications have no time of their own, so all times are set by rule. The shares are close to what was measured in sessions recorded on desktops:
- The first action goes out in the unit in which the request ends, and each later one in the unit in which the screen shows what the one before has done. Some come one
  to three units late, and what happens in between is not learned. A step that goes wrong is not learned either.
- One of five users falls silent for some seconds where everybody can hear that more has to come. Waiting is learned there, but not where what was said so far may be all of the
  first thing.
- A result takes one unit, sometimes two, and typing takes a second more for every 30 characters. The changed screen arrives with the result or one unit later. When the
  computer is slow, the pictures with a sign that turns come first.
- If nothing changes on the screen, the next action follows after one to three units.
- The task ends in the unit that shows that it is done, or one or two units later if hardly anything can be seen of it. After that, the user goes on without asking for anything.
- If the thing is missing (absent.py), the model says that it is impossible in the unit that shows the last part of the list.
"""

import hashlib
import json
import math
import random
import re
import tempfile
import wave
from collections import Counter, defaultdict
from collections.abc import Iterator
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import Any

import numpy as np
from desktop_sessions.convert import save_screen
from PIL import Image
from public_data.sessions import end_of_request, recording, start_of_clip
from sd_server.native.format import Action, Click, Drag, Hover, Press, Reply, Result, Scroll, Status, TypeText
from sd_server.native.session_file import SAMPLE_RATE, Session, Source, StoredUnit, write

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
LENGTHS = (1, "1"), (3, "2 or 3"), (8, "4 to 8"), (math.inf, "more")
PAUSED, SILENT, SEAM, HEARD = {"en": 0.42, "zh": 0.65}, (1.5, 4.5), 0.12, 0.2
# After these words, everybody can hear that more has to come.
UNFINISHED = {
    "en": re.compile(r"\b(the|a|an|my|to|of|from|for|with|into|named|called)$", re.I),
    "zh": re.compile(r"(把|将|叫|名为|改成|改为|设为|设成|设置成|设置为|换成|调到|调成|筛选成|筛成|标为|标成|标记为|移到|拖到|加到|放到|放进|帮我|给我|我要|我想)$|^[^把将]*(打开|删除|选中|选择|搜索|新建|添加|显示|查看|找到|筛选)$"),
}
NEXT = {"en": re.compile(r"and|then|also|plus|after|next", re.I), "zh": re.compile(r"再|然|接|并|还|另|顺|同|最")}
POLITE = {"en": re.compile(r"(please|thanks?|you|for|me|now|okay|right|uh|um|er|just|so|much| )*", re.I), "zh": re.compile(r"(谢|了|吧|啊|呢|嗯|呃|好|吗|的|哦|行|不|可|以|一|下)*")}
FOR_GOOD = re.compile(r"\b(delet|remov|eras|discard|empt|clear|purg|send|sent|submit|pay|paid|publish|invit|shar(e|ing))|删|移除|清空|发送|提交|付款|支付|已付|发布|邀请|分享|公开|转账|注销", re.I)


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


def length(inputs: int) -> str:
    return next(name for most, name in LENGTHS if inputs <= most)


def share(one: Path, other: Path) -> float:
    """How much of the picture is different."""
    with Image.open(one) as a, Image.open(other) as b:
        return float((np.asarray(a.convert("RGB")) != np.asarray(b.convert("RGB"))).any(axis=2).mean())


def may_be_all(clip: Row, several: bool) -> float:
    """From when on what the user has said may already be a whole request: after the first of several things, or when only politeness is left."""
    words, lang = [word for word in clip["words"] if word["role"] == "request"], clip["lang"]
    text, at, broken = clip["intended"].casefold(), 0, []
    for word in words:
        found = text.find(word["text"].casefold(), at, at + len(word["text"]) + 3)
        at = found + len(word["text"]) if found >= 0 else at
        broken.append(found >= 0 and text[at : at + 1] in (*".,;!?，。；！？、",))
    for number in range(1, len(words)):
        rest = ("" if lang == "zh" else " ").join(word["text"] for word in words[number:])
        if several and number > 2 and (broken[number - 1] or NEXT[lang].fullmatch(words[number]["text"])) or POLITE[lang].fullmatch(rest):
            return words[number - 1]["end"]
    return words[-1]["end"]


def silence(clip: Row, sound: Path, before: float, rng: random.Random) -> tuple[float, float, int] | None:
    """Where the user can fall silent although more has to come: the quietest moment between two words of which the first needs another one, for how long, and the number of the word after it."""
    with wave.open(str(sound), "rb") as file:
        speech = np.frombuffer(file.readframes(file.getnframes()), "<i2").astype(float)
    words, step = [word for word in clip["words"] if word["role"] != "other"], SAMPLE_RATE // 100
    loud = np.sqrt(np.square(speech[: len(speech) // step * step].reshape(-1, step)).mean(1))
    usual, places, said = np.sqrt(np.square(loud[loud > loud.max() / 20]).mean()), [], ""
    for number, (word, after) in enumerate(zip(words, words[1:]), 1):
        said += ("" if clip["lang"] == "zh" else " ") + word["text"]
        if word["role"] == after["role"] == "request" and after["t"] <= before and UNFINISHED[clip["lang"]].search(said):
            first, last = int((word["end"] - 0.02) * 100), int((after["t"] + 0.02) * 100) + 1
            moment = first + int(np.argmin(loud[first:last]))
            if loud[moment] < SEAM * usual:
                places.append((moment / 100 + 0.005, round(rng.uniform(*SILENT), 1), number))
    return rng.choice(places) if places else None


def parted(sound: Path, moment: float, folder: Path) -> list[Path]:
    """The recording as two, which go quiet towards the moment at which it is cut."""
    with wave.open(str(sound), "rb") as file:
        form, speech = file.getparams(), np.frombuffer(file.readframes(file.getnframes()), "<i2")
    cut, fade = round(moment * form.framerate), np.linspace(1, 0, 80)
    ways = folder / "first.wav", folder / "second.wav"
    for path, part in zip(ways, (np.concatenate([speech[: cut - 80], speech[cut - 80 : cut] * fade]), np.concatenate([speech[cut : cut + 80] * fade[::-1], speech[cut + 80 :]]))):
        with wave.open(str(path), "wb") as file:
            file.setparams(form)
            file.writeframes(part.astype("<i2").tobytes())
    return [*ways]


def gaps(words: list[Row], spoken: float) -> list[float]:
    """How long the user says nothing after each word, up to the end of the request."""
    return [after["t"] - word["end"] if after["t"] < spoken else 0 for word, after in zip(words, words[1:])] or [0]


def timeline(task: Row, spoken: float, little: bool, rng: random.Random, late: bool = True) -> list[StoredUnit]:
    """`spoken` is when the request ends, and `little` says that the last input changes hardly anything on the screen. Without `late`, every action comes at once."""
    units: dict[int, Row] = defaultdict(dict)
    at, shots, log = int(spoken), task["shots"], task["log"]

    def waited(chance: float) -> int:
        wait = rng.randint(*LATE) if late and rng.random() < chance else 0
        for unit in range(at, at + wait):
            units[unit]["learn"] = False
        return wait

    first = [*task["before"], shots[0]][-1 - rng.choice(BEFORE):]
    changes = sorted(rng.sample(range(1, at), min(len(first), at) - 1))
    first = first[-1 - len(changes):]
    for unit, picture in zip((0, *changes), first):
        units[unit]["screen"] = picture
    at += waited(FIRST_LATE)
    for number, (line, old, new) in enumerate(zip(log, shots, shots[1:]), 1):
        info = {name: line[key] for name, key in (("box", "box"), ("to", "to"), ("target", "label"), ("slip", "slip")) if line.get(key)}
        if line.get("saved") and FOR_GOOD.search(" ".join((line.get("label", ""), *task["asked"]))):
            info["mark"] = {"undo": False}
        units[at] |= {"reply": Reply(action=action(line)), "info": info, "learn": "slip" not in line}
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
            at += waited(NEXT_LATE)
        elif new != old and little:
            at += rng.randint(0, 2)
    units[at]["reply"] = Reply(action=Status("impossible" if "absent" in task else "finish"))
    rest = rng.randint(*(LONG_AFTER if rng.random() < LONG else AFTER))
    pictures = task["after"][:rest]
    for unit, picture in zip(sorted(rng.sample(range(at + 1, at + rest), min(len(pictures), rest - 1))), pictures):
        units[unit]["screen"] = picture
    return [StoredUnit(**units.get(unit, {})) for unit in range(at + rest + 1)]


def sources(design: Row, task: str, icons: Row, runtime: str, clip: Row) -> tuple[Source, ...]:
    return tuple(dict.fromkeys((
        Source(**WRITER, item=design["id"]), Source(**READER, item=task), Source(icons["name"], icons["version"], icons["license"]), Source("OpenDive runtime for made applications", runtime, "MIT"),
        Source("Fonts of Debian 12", "20261220", "listed in server/tools/desktops/images/made-apps"), *(Source(**source) for source in clip["sources"]),
    )))


def build(job: tuple[Path, Row, Row, Path], out: Path, icons: Path, runtime: str, name: str, seed: int, late: bool) -> Session:
    app, task, clip, sound = job
    design = json.loads((app / "design.json").read_text(encoding="utf-8"))
    title = called(name, task)
    rng, shots = random.Random(f"{seed}/{title}"), [app / "play" / "frames" / f"{shot}.png" for shot in task["shots"]]
    wait, whole, spoken = start_of_clip(clip["words"], rng), may_be_all(clip, len(task["goals"]) > 1), end_of_request(clip["words"])
    words = [word for word in clip["words"] if word["role"] != "other"]
    moment, longer, number = (rng.random() < PAUSED[clip["lang"]] and max(gaps(words, spoken)) < 1 and silence(clip, sound, whole, rng)) or (0, 0, 0)
    words = [{"t": round(word["t"] + wait + by, 3), "end": round(word["end"] + wait + by, 3), "text": word["text"]} for place, word in enumerate(words) for by in [longer if place >= number else 0]]
    whole, spoken = whole + wait + longer, spoken + wait + longer
    units, names, quiet = timeline(task, spoken, share(*shots[-2:]) < LITTLE, rng, late), {}, gaps(words, spoken)
    for word, gap in zip(words, quiet):
        for end in range(math.ceil(word["end"] + HEARD), math.ceil(word["end"] + gap)):
            if word["end"] > whole - 0.01:
                units[end - 1] = replace(units[end - 1], learn=False)
    for unit in units:
        if unit.screen and unit.screen not in names:
            with Image.open(app / "play" / "frames" / f"{unit.screen}.png") as picture:
                names[unit.screen] = save_screen(picture.convert("RGB"), out)
    units = [StoredUnit(unit.screen and names[unit.screen], unit.result, unit.reply, unit.info, unit.learn) for unit in units]
    audio = out / "audio" / f"{title}.wav"
    with tempfile.TemporaryDirectory() as folder:
        clips = [(sound, wait)] if not longer else [(part, wait + later) for part, later in zip(parted(sound, moment, Path(folder)), (0, moment + longer))]
        audio.write_bytes(recording(clips, len(units), rng.getrandbits(32)))
    return Session(
        id=title, split=clip["split"], audio=f"audio/{audio.name}", units=tuple(units),
        sources=sources(design, task["id"], json.loads((icons / f"{design['icons']}.json").read_text(encoding="utf-8"))["source"], runtime, clip),
        info={
            "language": clip["lang"], "request": clip["intended"], "timing": "set by rule, not recorded", "pointer": False, "app": design["id"], "app language": design["language"], "look": design["look"], "pixels": design["screen"][:2],
            "task": task["id"], "version": task.get("version", 1), "asked": task["asked"], "goals": [goal for goal, _ in task["goals"]], "saves": not task["look"] and "absent" not in task, "inputs": task["inputs"], "length": length(task["inputs"]), "first": task.get("first", ""), "easily mixed up": task.get("near", False), "words": words,
        } | {key: task[key] for key in ("absent", "pair") if key in task} | ({"pause": {"seconds": round(max(quiet), 1), "before word": quiet.index(max(quiet)) + 1}} if max(quiet) >= 1 else {}),
    )


def called(name: str, task: Row) -> str:
    return f"{name}-{task['id']}" + (f"v{task['version']}" if "version" in task else "") + ("x" if "absent" in task else "")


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
            tasks = [task for name in ("tasks", "versions") if (path := app / "play" / f"{name}.jsonl").exists() for task in listed(path)]
            yield from ((app, task, *clips[said[task["id"]]]) for task in tasks if said.get(task["id"]) in clips)


def pairs(root: Path, absent: Path, speech: list[Path], count: int, seed: int, only: set[str] | None) -> list[tuple[Path, Row, Row, Path]]:
    """Played tasks, each followed by the same request in an application that lacks the thing it is about. They come from as many applications as there are, and `only` has the names of those that may be taken."""
    done = {(app.name, task["id"], task.get("version", 1)): (app, task, clip, sound) for app, task, clip, sound in jobs(root, speech) if only is None or called("", task).lstrip("-") in only}
    found: dict[str, list[Row]] = {}
    for path in sorted(absent.glob("*/play/absent.jsonl")):
        name = path.parts[-3]
        found[name] = [task for task in listed(path) if (name, task["id"], task.get("version", 1)) in done]
    rng, out, asked = random.Random(seed), [], set()
    for tasks in found.values():
        rng.shuffle(tasks)
    while len(out) < 2 * count and any(found.values()):
        for name in rng.sample([*found], len(found)):
            while found[name] and len(out) < 2 * count:
                task = found[name].pop()
                if (name, task["id"]) in asked:
                    continue
                asked.add((name, task["id"]))
                app, twin, clip, sound = done[name, task["id"], task.get("version", 1)]
                pair = f"pair-{len(out) // 2 + 1:03d}"
                out += [(app, twin | {"pair": pair}, clip, sound), (absent / name, task | {"pair": pair}, clip, sound)]
                break
    return out


def version() -> str:
    """A hash of the program that runs the applications, because it has no version of its own."""
    return hashlib.sha256(b"".join((HERE / name).read_bytes() for name in ("runtime.js", "shell.html"))).hexdigest()[:12]


def build_all(todo: list[tuple[Path, Row, Row, Path]], icons: Path, out: Path, name: str, seed: int, at_once: int, late: bool = True) -> Counter:
    for each in ("audio", "screens"):
        (out / each).mkdir(parents=True, exist_ok=True)
    with ProcessPoolExecutor(at_once) as pool:
        sessions = [*pool.map(partial(build, out=out, icons=icons, runtime=version(), name=name, seed=seed, late=late), todo, chunksize=8)]
    write(out / f"{name}.jsonl", sessions)
    return Counter(session.split for session in sessions)
