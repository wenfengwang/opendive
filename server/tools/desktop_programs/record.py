"""Records what somebody asks for in a program of the desktop: a voice says the request, and person.py does it at the pace of the model."""

import json
import random
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from closed_loop.tasks import Obs, Task
from desktops import episode
from desktops.voice import HISS_DBFS, RATE, Clip
from native_eval.play import play
from PIL import Image
from sd_server import eventlog
from sd_server.native.format import Codec

from .eyes import Row, calm
from .pace import QUIET_SECONDS, Pace
from .person import SIZE, Person, grid
from .stage import Stage

# When the first word comes: this often at once, and otherwise after any time.
AT_ONCE, SOON, LATER = 0.4, (0.2, 0.5), (0.5, 6.0)
# How long it is quiet between the end of one task and the next request.
BETWEEN = (1.0, 12.0)
AFTER = (3, 6)
LIMIT_SECONDS = 120.0
# Stands for any value but the old one, where a program computes a slightly different one each time.
ANY = "*"


@dataclass(frozen=True)
class Talk(Task):
    """`more` has what the user asks for afterwards, each with whether that is said now."""

    more: tuple[tuple[str, Callable[[Obs], bool]], ...] = ()

    def cues(self) -> tuple[tuple[str, Callable[[Obs], bool]], ...]:
        return self.more


def moved(clip: Clip, begins: float, rng: random.Random) -> Clip:
    """The clip with its first word at this second. What is quiet before that is cut off, or made longer."""
    wait = begins - clip.words[0]["t"]
    hiss = np.random.default_rng(rng.getrandbits(32)).normal(0, 10 ** (HISS_DBFS / 20), max(0, round(wait * RATE))).astype(np.float32)
    words = tuple(word | {"t": word["t"] + wait, "end": word["end"] + wait} for word in clip.words)
    return Clip(np.concatenate([hiss, clip.sound[max(0, round(-wait * RATE)):]]), words)


def record(row: Row, stage: Stage, folder: Path, clips: Sequence[Clip], codec: Codec, seed: int) -> Row:
    """The folder gets the log and the pictures the model would have been given. `row["changed"]` is what is different when all is done right, and `row["look"]` where that can be seen in the program (stage.py).

    `row["then"]` has the tasks that the same user asks for afterwards, one after the other, and `clips` what is said for each. `quiet` of a task says how long
    it has to be quiet after the request, if that is more than usual.
    """
    folder.mkdir(parents=True)
    rng, desktop, eyes = random.Random(f"{seed}/{row['id']}"), stage.desktop, stage.eyes
    pictures: dict[int, Image.Image] = {}
    parts, hands = [row, *row.get("then", ())], []
    first, *more = [rng.uniform(*(SOON if rng.random() < AT_ONCE else LATER)), *(rng.uniform(*BETWEEN) for _ in parts[1:])]
    ended: list[str] = []
    pointer = [rng.randrange(200, SIZE[0] - 200), rng.randrange(200, SIZE[1] - 200)]
    stage.begin(row)
    person = Person(eyes, rng)

    def work(session: episode.Session) -> None:
        hands.append(Pace(session, codec, rng, person, [lambda who, part=part: who.task(part) for part in parts], grid(*pointer), quiet=[part.get("quiet", QUIET_SECONDS) for part in parts]))
        ended.append(play(hands[0], session, pictures, after=rng.randint(*AFTER)))

    def rested(number: int) -> Callable[[Obs], bool]:
        return lambda obs: bool(hands) and len(hands[0].ends) > number and time.monotonic() > hands[0].ends[number] + more[number]

    desktop.act({"type": "computer.move", "at": pointer})
    # The desktop still remembers how many lines the user of the last recording has said.
    desktop.annotate(cue=0)
    calm(desktop)
    task = Talk(row["id"], row["program"], row["lang"], "", row["request"], desktop.app, lambda obs: True, lambda obs: [], more=tuple((part["request"], rested(n)) for n, part in enumerate(parts[1:])))
    said = {part["request"]: moved(clip, 0 if n else first, rng) for n, (part, clip) in enumerate(zip(parts, clips))}
    episode.play(task, desktop, work, folder / "log.jsonl", clips=said, limit=LIMIT_SECONDS * len(parts))
    Image.fromarray(desktop.screen().pixels).save(folder / "end.png")
    stands = all([stage.stands(part["look"]) for part in parts if "look" in part])
    changed = stage.end()
    for number, picture in pictures.items():
        picture.save(folder / f"{number}.png", compress_level=1)
    log, wanted = eventlog.load(folder / "log.jsonl"), {key: value for part in parts for key, value in part["changed"].items()}
    right = {k: k in changed and (changed[k][1] == v[1] or v[1] == ANY and changed[k][1] != v[0]) for k, v in wanted.items()}
    out = {
        "task": row["id"], "request": row["request"], "ended": ended[0] if ended else "limit", "problem": hands[0].problem, "missed": hands[0].missed,
        "done": stands and all(right.values()), "unasked": {k: v for k, v in changed.items() if k not in wanted},
        "missing": {k: [v[1], changed.get(k, [None, None])[1]] for k, v in wanted.items() if not right[k]}, "left": stage.left,
        "seconds": log.all("end")[0]["t"], "log": eventlog.check(log), "pointer": log.header["pointer"], "notes": hands[0].notes, "dead": person.dead, "shares": hands[0].shares, "seed": seed,
        "windows": [min(b[0] for b in person.windows), min(b[1] for b in person.windows), max(b[2] for b in person.windows), max(b[3] for b in person.windows)] if person.windows else [0, 0, *SIZE],
    }
    (folder / "result.json").write_text(json.dumps(out, ensure_ascii=False) + "\n", encoding="utf-8")
    return out
