"""Turns AgentNet tasks into session files (docs/design/session-file.md), with a spoken request.

`requests` picks tasks whose goals can be spoken as they are, and `goals` picks tasks for which an open model writes the
request, in English or in Mandarin. `screens` fetches the pictures, and `write` puts the recorded actions behind the speech.
With the sentences of thoughts.py it writes the same sessions again with a thought before every action.

AgentNet has no times, so they are set here by rule and say nothing about when to act:
- The first action goes out in the unit in which the request ends.
- The result arrives in the next unit. Typing takes one second per 30 characters.
- A changed screen arrives with the result in 6 of 10 steps, one unit later in 3 and two units later in 1.
- The next action goes out when the new screen arrives. If none comes, it goes out one, two or three units after the result, in 2, 6 and 2 of
  10 steps.
- Text that is too long for one unit is typed in several actions. No screen was recorded between them.
- When the person went to a wrong place, the next action goes out in the unit in which that place is there.

Steps that can't be learned (rules.py) stay in the history, and the model doesn't learn from their units.

A scroll happens at the pointer, so the pointer is moved first if it was last outside of what the scroll moved: to the recorded place, or to
the middle of what moved if the recorded place is outside of it. In our desktop a tick of the wheel moves a page in the browser by a ninth of
the height of the screen, which turns a measured distance (scrolled.py) into ticks.
"""

import hashlib
import io
import json
import math
import random
import re
import sys
import wave
import zipfile
from collections import Counter, defaultdict
from collections.abc import Collection, Iterable, Iterator
from dataclasses import replace
from itertools import islice
from pathlib import Path

import numpy as np
from PIL import Image

from sd_server.native.encoder import enlarged
from sd_server.native.format import Action, Click, Codec, Drag, History, Hover, Press, Reply, Result, Scroll, Status, to_grid
from sd_server.native.session_file import SAMPLE_RATE, Session, Source, StoredUnit, replay
from sd_server.native.session_file import write as write_list

from public_data import captchas, every_screen, osworld_shown, rules, scrolled
from public_data.actions import press
from public_data.counts import language
from public_data.remote import pull
from public_data.sample import rank
from public_data.sources import AGENTNET, ARCHIVES
from public_data.workers import workers
from voices.acoustics import QUIET_ROOM_DBFS
from voices.request import RequestError, parse

WORDS = 60
TYPED_PER_SECOND = 30
SCREEN_DELAYS, SAME_SCREEN_DELAYS = (0, 0, 0, 0, 0, 0, 1, 1, 1, 2), (1, 1, 2, 2, 2, 2, 2, 2, 3, 3)
TICKS, FAR = 9, 0.1
LEAD, PHASE = (0.5, 2.5), (0.1, 0.85)
SAME_SCREEN, SAME_GOAL = 0.6, 0.6
VIEW, TILES = 448, 8
THOUGHT, REST = 22, "Type the rest of the text."
WRITER = Source("Qwen/Qwen3.6-35B-A3B-FP8", "c653bba46dfa06e9658dcc0b0dc87fe4685f14a2", "Apache-2.0")


def inside(point: list[float], box: list[float]) -> bool:
    return all(low <= value <= high for low, value, high in zip(box[:2], point, box[2:]))


def in_ticks(step: dict, system: str, pointer: list[float] | None) -> list[dict]:
    """The scroll of this step, behind a move of the pointer if it needs one.

    If the pictures don't show the distance, it was mostly more than what is visible. Then this height is written, and `known` says that the
    amount can't be learned.
    """
    action, found = step["actions"][0], step["scrolled"]
    by, place = scrolled.distance(found), action["at"]
    area = found.get("changes" if by is None else "area")
    if area and not (place and inside(place, area)):
        place, near = [(area[0] + area[2]) / 2, (area[1] + area[3]) / 2], pointer and inside(pointer, area)
    elif by is None:
        near = pointer and place and max(abs(a - b) for a, b in zip(pointer, place)) <= FAR
    else:
        near = pointer and inside(pointer, area)
    if system != "Ubuntu":
        height = area[3] - area[1] if area else 0
        ticks = TICKS * (height if by is None else abs(by))
        action = action | {"dy": max(round(ticks), 1) * (1 if action["dy"] > 0 else -1), "known": by is not None and ticks >= 0.5}
    return [action] if near or not place else [{"kind": "move", "at": place}, action]


def plan(task: dict, reasons: list[str | None]) -> list[list[tuple[dict, bool]]] | None:
    """The actions of every step, and whether each is learned. None if an action can't be written or the task wasn't done.

    A step with a reason is not learned. If it only has several actions, the first is learned: no screen was recorded before the others.
    """
    steps, pointer = [], None
    for step, reason in zip(task["steps"], reasons):
        if step["actions"] is None or not all(rules.known(action, task["system"]) for action in step["actions"]):
            return None
        actions = in_ticks(step, task["system"], pointer) if step.get("scrolled") else step["actions"]
        single = [action for action in actions if action["kind"] != "wait" for _ in range(action.get("times", 1))]
        steps.append([(action, reason is None or reason == rules.SEVERAL and number == 0) for number, action in enumerate(single)])
        pointer = next((action[key] for action in reversed(actions) if action["kind"] != "scroll" for key in ("to", "at") if action.get(key)), pointer)
    actions = [action for step in steps for action, _ in step]
    typed = [action["text"] for action in actions if action["kind"] == "type"]
    done = [action["status"] for action in actions if action["kind"] == "finish"] == ["success"] and actions[-1]["kind"] == "finish"
    return steps if done and all(typed) and all(letter.isprintable() or letter in "\r\n\t" for letter in "".join(typed)) else None


def share(steps: list[list[tuple[dict, bool]]] | None) -> float:
    learned = [learn for step in steps or [] for _, learn in step]
    return sum(learned) / len(learned) if learned else -1


def spaced(goal: str) -> str:
    return " ".join(goal.split())


def speakable(goal: str) -> bool:
    try:
        return len(parse(goal, "en").words) <= WORDS
    except RequestError:
        return False


def pick(root: Path, seed: int, without: list[Path], learned: float = 1.0) -> Iterator[dict]:
    """The tasks of which at least this share of the actions is learned, in random order.

    Tasks in the lists `without` are passed over, and so are tasks with the same goal or the same recording as one before. AgentNet has some
    recordings twice, with different goals: what follows the time in the id names the recording. The id becomes a file name, and a few of them
    have a whole sentence in it.
    """
    found = [task for task, reasons in rules.kept("agentnet", root) if share(plan(task, reasons)) >= learned and re.fullmatch(r"[\w-]+", task["id"])]
    used = {row["id"] for path in without for row in listed(path)}

    def same(task: dict) -> set[str]:
        return {" ".join(task["goal"].casefold().split()), re.sub(r"^\d{14}_", "", task["id"])}

    seen = set().union(*(same(task) for task in found if task["id"] in used))
    for task in sorted(found, key=lambda task: rank(f"session/{task['id']}", seed)):
        if task["id"] not in used and not same(task) & seen:
            seen |= same(task)
            yield task


def requests(root: Path, out: Path, count: int, split: str, without: list[Path], seed: int):
    """Picks tasks whose goals can be spoken as they are. They become English requests."""
    found = ((task["id"], spaced(task["goal"])) for task in pick(root, seed, without))
    rows = ({"id": name, "lang": "en", "split": split, "text": goal} for name, goal in found if language(goal) == "English" and speakable(goal))
    save_rows(out, islice(rows, count))


def goals(root: Path, out: Path, count: int, without: list[Path], learned: float, seed: int):
    """Picks tasks for which an open model writes the request, one half in English and the other in Mandarin."""
    rows = (
        {
            "id": task["id"], "lang": random.Random(f"{seed}/{task['id']}").choice(("en", "zh")), "system": task["system"], "goal": spaced(task["goal"]),
            "typed": [action["text"] for step in task["steps"] for action in step["actions"] if action["kind"] == "type"],
        }
        for task in pick(root, seed, without, learned)
    )
    save_rows(out, islice(rows, count))


def save_rows(path: Path, rows: Iterable[dict]):
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")


def listed(path: Path) -> list[dict]:
    with open(path, encoding="utf-8") as lines:
        return [json.loads(line) for line in lines]


def turned(path: Path | None) -> dict[str, dict[int, str]]:
    """What a table like agentnet_wrong_turns.tsv says about the steps of a task, which are counted from 0.

    A step is `wrong` if it went to a wrong place, `back` if it left that place, and `unsure` if it may be a mistake.
    """
    marks = defaultdict(dict)
    for line in path.read_text(encoding="utf-8").splitlines()[1:] if path else []:
        task, step, what = line.split("\t")[:3]
        marks[task][int(step)] = what
    return marks


def look(data: bytes) -> tuple[Image.Image, str, np.ndarray]:
    """The picture, the hash of its pixels, and the outlines that make two screens comparable."""
    with Image.open(io.BytesIO(data)) as opened:
        image = opened.convert("RGB")
    grey = np.asarray(image.convert("L").resize((192, 108), Image.BOX), dtype=np.float32)
    edges = np.abs(np.diff(grey, axis=1, prepend=grey[:, :1])) + np.abs(np.diff(grey, axis=0, prepend=grey[:1]))
    lines = np.minimum(edges, 40).ravel()
    lines -= lines.mean()
    return image, hashlib.sha256(repr(image.size).encode() + image.tobytes()).hexdigest(), lines / max(float(np.linalg.norm(lines)), 1e-9)


def load_test_screens(archive: Path):
    global forbidden
    with zipfile.ZipFile(archive) as packed:
        names = [name for name in packed.namelist() if name.endswith((".png", ".jpg")) and "__MACOSX" not in name]
        forbidden = np.stack([look(packed.read(name))[2] for name in names])


def outlines(path: Path) -> np.ndarray:
    return look(path.read_bytes())[2]


def closest(out: Path, pictures: list[str], others: list[str], jobs: int) -> dict[str, float]:
    """For each picture how close it is to the most similar one of the others, from 0 to 1."""
    if not others:
        return dict.fromkeys(pictures, 0.0)
    paths = [[out / "screens" / f"{Path(name).stem}.webp" for name in names] for names in (others, pictures)]
    found: list[float] = []
    with workers(jobs) as pool:
        there = np.stack(list(pool.map(outlines, paths[0], chunksize=16))).T
        for start in range(0, len(pictures), 4096):
            here = np.stack(list(pool.map(outlines, paths[1][start : start + 4096], chunksize=16)))
            found += (here @ there).max(axis=1).tolist()
    return dict(zip(pictures, found, strict=True))


def words(goal: str) -> set[str]:
    return set(re.findall(r"\w+", goal.casefold()))


def store(name: str, data: bytes, out: Path) -> dict:
    """Saves the picture without loss. A picture that can't be read gets no size."""
    try:
        image, pixels, lines = look(data)
    except (OSError, SyntaxError, ValueError):
        return {"name": name, "size": None}
    image.save(out / "screens" / f"{Path(name).stem}.webp", lossless=True, quality=50, method=2)
    return {"name": name, "size": image.size, "pixels": pixels, "test screen": round(float((forbidden @ lines).max()), 3)}


def screens(root: Path, out: Path, chosen: list[Path], tests: Path, jobs: int):
    """Fetches every picture of the chosen tasks that is not there yet, and compares it with the test screens."""
    (out / "screens").mkdir(parents=True, exist_ok=True)
    known = out / "screens.jsonl"
    done = {row["name"] for row in listed(known)} if known.exists() else set()
    names, wanted = {row["id"] for path in chosen for row in listed(path)}, {}
    for task in rules.load(root):
        if task["id"] in names and not task["repeat"]:
            wanted.setdefault(task["store"], set()).update({step["image"] for step in task["steps"]} - done)
    with workers(jobs, initializer=load_test_screens, initargs=(tests,)) as pool, open(known, "a", encoding="utf-8") as sink:

        def keep(files: dict[str, bytes]):
            rows = [saved.result() for saved in [pool.submit(store, name, data, out) for name, data in files.items()]]
            sink.write("".join(json.dumps(row) + "\n" for row in rows))
            sink.flush()

        for archive, images in wanted.items():
            pull(ARCHIVES[archive], images, keep)


def action_of(action: dict, system: str) -> Action:
    def place(key: str) -> tuple[int, int]:
        return tuple(to_grid(value, 1) for value in action[key])

    match action["kind"]:
        case "click":
            return Click(place("at"), action["button"], action["count"])
        case "drag":
            return Drag(place("from"), place("to"), action["button"])
        case "move":
            return Hover(place("at"))
        case "scroll":
            return Scroll("x", action["dx"]) if action["dx"] else Scroll("y", -action["dy"])
        case "keys":
            return Press(press(action["keys"], system))
        case "finish":
            return Status("finish")
    raise ValueError(f"not an action: {action['kind']}")


def written(action: dict, system: str, codec: Codec) -> list[Action]:
    """The action, or several for a text that doesn't fit into one unit together with a thought."""
    if action["kind"] == "type":
        return codec.cut_text(action["text"].replace("\r\n", "\n").replace("\r", "\n"), spare=THOUGHT)
    return [action_of(action, system)]


def timeline(
    task: dict, steps: list[list[tuple[dict, bool]]], pictures: list[str], at: int, codec: Codec, thoughts: list[str] | None = None, delays: list[int] | None = None,
    wrong: Collection[int] = (),
) -> tuple[StoredUnit, ...]:
    """`steps` is the plan of the task, `pictures` has the screen seen before each step, `thoughts` the sentence for it, and `at` is the unit of the first action.

    `delays` says how many units after its result each step changes the screen. Steps that went to a wrong place are in `wrong`: they are not
    learned, and the next step comes as soon as the wrong place is there.
    """
    units = {0: {"screen": pictures[0]}}

    def later(delays: tuple[int, ...], *step: int) -> int:
        return delays[int(rank("/".join(map(str, (task["id"], *step))), 0), 16) % 10]

    for index, actions in enumerate(steps):
        parts = [(part, learn, action.get("known", True)) for action, learn in actions for part in written(action, task["system"], codec)]
        if not parts and index not in wrong:
            units.setdefault(at, {})["learn"] = False
            at += 1
        for number, (action, learn, known) in enumerate(parts, 1):
            thought = "" if thoughts is None else thoughts[index] if number == 1 else REST
            units.setdefault(at, {}).update(
                reply=Reply(thought, action), learn=learn and index not in wrong, info=({} if known else {"amount unknown": True}) | ({"detour": True} if index in wrong else {}),
            )
            if action == Status("finish"):
                break
            at += 1 + len(getattr(action, "text", "")) // TYPED_PER_SECOND
            units.setdefault(at, {})["result"] = Result("succeeded")
            if number < len(parts):
                at += later(SAME_SCREEN_DELAYS, index, number)
        if index + 1 == len(pictures):
            break
        changed = pictures[index + 1] != pictures[index]
        if index not in wrong:
            at += later(SAME_SCREEN_DELAYS, index) if not changed else delays[index] if delays else later(SCREEN_DELAYS, index)
        if changed:
            units.setdefault(at, {})["screen"] = pictures[index + 1]
    return tuple(StoredUnit(**units.get(number, {})) for number in range(at + 1))


def end_of_request(words: list[dict]) -> float:
    """When the last word of the request ends. After it, people may talk to each other."""
    return max(word["end"] for word in words if word["role"] == "request")


def start_of_clip(words: list[dict], rng: random.Random, after: float = 0, pause: tuple[float, float] = LEAD) -> float:
    """When the clip starts, after a pause, so that the request ends neither at the very start nor at the very end of a unit."""
    while True:
        wait = after + rng.uniform(*pause) - words[0]["t"]
        if PHASE[0] <= (wait + end_of_request(words)) % 1 <= PHASE[1]:
            return round(wait, 3)


def recording(clips: list[tuple[Path, float]], seconds: int, seed: int) -> bytes:
    """The clips, each with its start, in a quiet room that lasts from the first to the last unit."""
    quiet = np.random.default_rng(seed).normal(0, 32767 * 10 ** (QUIET_ROOM_DBFS / 20), seconds * SAMPLE_RATE)
    sound = quiet.round().astype("<i2")
    for clip, wait in clips:
        with wave.open(str(clip), "rb") as file:
            speech, start = np.frombuffer(file.readframes(file.getnframes()), "<i2"), round(wait * SAMPLE_RATE)
        speech = speech[: len(sound) - start]
        sound[start : start + len(speech)] = speech
    packed = io.BytesIO()
    with wave.open(packed, "wb") as file:
        file.setparams((1, 2, SAMPLE_RATE, 0, "NONE", ""))
        file.writeframes(sound.tobytes())
    return packed.getvalue()


class Grid:
    """Stands in for the base model's image processor, which isn't at hand where lists are made."""

    @staticmethod
    def get_sliced_grid(size: tuple[int, int], tiles: int) -> tuple[int, int] | None:
        """Columns and rows, closest to the shape of the screen."""
        width, height = size
        most = min(math.ceil(width * height / VIEW**2), tiles)
        if most <= 1:
            return None
        counts = [count for count in (most - 1, most, most + 1) if 1 < count <= tiles]
        grids = [(columns, count // columns) for count in counts for columns in range(1, count + 1) if count % columns == 0]
        return min(grids, key=lambda grid: abs(math.log(width / height) - math.log(grid[0] / grid[1])))


def views(path: Path, size: tuple[int, int]) -> tuple[tuple[Path, ...], ...]:
    """The views of a Unit: the whole screen, then the rows of tiles."""
    columns, rows = Grid.get_sliced_grid(enlarged(size, Grid, TILES), TILES) or (0, 0)
    return ((path,), *[(path,) * columns] * rows)


def positions(session: Session, out: Path, sizes: dict[str, tuple[int, int]], codec: Codec) -> int:
    """How many positions the session takes up in the model, with all views of its screens."""
    history = History(Codec(codec.tokenizer, replace(codec.settings, context=sys.maxsize)), codec.prefix())
    for unit, *answer in replay(session, out, codec.settings, lambda path: views(path, sizes[path.stem])):
        history.observe(unit)
        history.answer(*answer)
    return sum(len(span.ids) for span in history.spans)


def build(
    task: dict, steps: list[list[tuple[dict, bool]]], found: dict[str, dict], clip: dict, sound: Path, out: Path, codec: Codec, seed: int,
    thoughts: list[str] | None, worded: bool, wrong: Collection[int] = (),
) -> Session:
    name, rng = clip["id"], random.Random(f"{seed}/{clip['id']}")
    looks = [found[step["image"]] for step in task["steps"]]
    first = {row["pixels"]: f"screens/{Path(row['name']).stem}.webp" for row in reversed(looks)}
    wait = start_of_clip(clip["words"], rng)
    units = timeline(task, steps, [first[row["pixels"]] for row in looks], int(wait + end_of_request(clip["words"])), codec, thoughts, wrong=wrong)
    audio, data = out / "audio" / f"{name}.wav", recording([(sound, wait)], len(units), rng.getrandbits(32))
    if not audio.exists() or audio.read_bytes() != data:
        audio.write_bytes(data)
    session = Session(
        id=name, split=clip["split"],
        sources=(Source(AGENTNET.repo, AGENTNET.revision, "MIT", task["id"]), *(Source(**source) for source in clip["sources"]), *([WRITER] if thoughts or worded else [])),
        audio=f"audio/{name}.wav", units=units,
        info={
            "language": clip["lang"], "request": clip["intended"], "timing": "set by rule, not recorded", "system": task["system"], "pixels": looks[0]["size"],
            "words": [{"t": round(word["t"] + wait, 3), "end": round(word["end"] + wait, 3), "text": word["text"]} for word in clip["words"] if word["role"] != "other"],
        },
    )
    sizes = {Path(row["name"]).stem: row["size"] for row in looks}
    return replace(session, info=session.info | {"positions": positions(session, out, sizes, codec)})


def write(
    root: Path, out: Path, chosen: Path, speech: list[Path], name: str, codec: Codec, count: int, apart: list[Path], thoughts: Path | None, seed: int,
    alike: float = 1.0, longest: int = sys.maxsize, jobs: int = 16, empty: Path | None = None, turns: Path | None = None,
) -> Counter:
    """Writes the first `count` sessions that can be made of the chosen tasks to NAME.jsonl.

    A task is passed over if one of its screens is in the sessions or tasks of the lists `apart`, so that training and test sessions
    can be kept apart. With `alike` below 1 this also holds for screens that are at least this similar, and for goals that share
    most of their words. Sessions with more than `longest` positions are left out, too.

    Many recordings begin with the same empty desktop. The tasks in the list `empty` may share their first screen, and nothing else,
    with those lists. What they do on it is not learned then.

    `turns` is the table that `turned` reads. Of the steps in it, only those that left a wrong place are learned.

    A clip can name its task, so that a task can have another session with another request. The id of the clip names the session.
    A request with other words than the goal comes from `wording`, so the model that wrote it becomes a source.
    """
    clips = {clip.get("task", clip["id"]): (clip, folder / "clips" / f"{clip['id']}.wav") for folder in speech for clip in listed(folder / "clips.jsonl")}
    texts = {row["id"]: row["text"] for row in listed(chosen)}
    names = clips.keys() & texts.keys()
    found = {row["name"]: row for row in listed(out / "screens.jsonl")}
    osworld, captcha = every_screen.read(root / osworld_shown.TABLE), every_screen.read(root / captchas.TABLE)
    others = {row["sources"][0]["item"] if "sources" in row else row["id"] for path in apart for row in listed(path)}
    said = {(row["id"], row["step"]): row["thought"] for row in (listed(thoughts) if thoughts else [])}
    bare = {row["id"] for row in (listed(empty) if empty else [])}
    marks = turned(turns)
    tasks, plans, exams = [], {}, []
    for task, reasons in rules.kept("agentnet", root):
        if task["id"] in others:
            exams.append(task)
        elif task["id"] in names and (steps := plan(task, reasons)):
            tasks.append(task)
            plans[task["id"]] = [[(action, learn and marks[task["id"]].get(number) != "unsure") for action, learn in actions] for number, actions in enumerate(steps)]
    shown = {found[step["image"]]["pixels"]: step["image"] for task in exams for step in task["steps"]}
    goals, close = [words(task["goal"]) for task in exams], {}
    if alike < 1:
        close = closest(out, sorted({step["image"] for task in tasks for step in task["steps"] if found[step["image"]]["size"]}), sorted(shown.values()), jobs)
    counts, sessions = Counter({"chosen": len(names)}), []
    (out / "audio").mkdir(parents=True, exist_ok=True)
    for task in sorted(tasks, key=lambda task: rank(f"session/{task['id']}", seed)):
        looks, goal = [found[step["image"]] for step in task["steps"]], words(task["goal"])
        same = [row["pixels"] in shown or close.get(row["name"], 0) >= alike for row in looks]
        if len(sessions) == count:
            break
        if not all(row["size"] for row in looks):
            counts["left out: a picture can't be read"] += 1
        elif not every_screen.clear(task, osworld):
            counts["left out: OSWorld is on a screen, or nobody has looked for it"] += 1
        elif captchas.named(task["goal"]) or not every_screen.clear(task, captcha):
            counts["left out: there is a captcha, or nobody has looked for one"] += 1
        elif clips[task["id"]][0]["noise"]:
            counts["left out: noise that ends with the request"] += 1
        elif max(row["test screen"] for row in looks) > SAME_SCREEN:
            counts["left out: a screen looks like a test screen"] += 1
        elif any(same[1:] if task["id"] in bare else same):
            counts["left out: a screen is in a list that has to stay apart"] += 1
        elif alike < 1 and any(len(goal & other) >= SAME_GOAL * len(goal | other) for other in goals):
            counts["left out: the goal is in a list that has to stay apart"] += 1
        else:
            steps = plans[task["id"]]
            session = build(
                task, [[(action, False) for action, _ in steps[0]], *steps[1:]] if same[0] else steps, found, *clips[task["id"]], out, codec, seed,
                [said[task["id"], index] for index in range(len(looks))] if thoughts else None, texts[task["id"]] != spaced(task["goal"]),
                {number for number, what in marks[task["id"]].items() if what == "wrong"},
            )
            if session.info["positions"] > longest:
                counts["left out: too long"] += 1
            else:
                sessions.append(replace(session, info=session.info | {"empty first screen": "also in an exam, not learned"}) if same[0] else session)
                counts["first screen not learned"] += same[0]
    write_list(out / f"{name}.jsonl", sessions)
    return counts + Counter(sessions=len(sessions))
