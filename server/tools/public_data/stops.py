"""Lets the user say something in the middle of a finished session, whatever program it was recorded in.

midway.py does this for sessions made from AgentNet, and puts their sound together again. Here a session is cut between two steps, and its own sound and its own pictures are used. Nothing is
recorded again but what the user says. There are five kinds of `orders`:

- go on: the user says stop, is quiet for a few seconds, and says that the model may go on. The work goes on where it stopped.
- rest: the user says stop, and that the rest isn't needed any more. After a second of quiet the model says that it is done. What has been done stays.
- talk: the user says stop, and then talks to somebody else or to themselves. The model does nothing any more.
- then: "stop, and do that instead" was said in one breath. Now the user is quiet for a few seconds between the two.
- remark: the user says something that isn't for the computer. The model works on as if nothing had been said.

From the unit in which it is clear that the model has to stop, nothing is done. If an action is still open then, the model writes `interrupt`. This comes too late, and the action happens, or it comes
in time (`undone`), and the action is done again when the work goes on. What the model does while the user has only begun to say it stays, but isn't learned.
"""

import math
import os
import random
import wave
from collections import Counter, defaultdict
from collections.abc import Iterator, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import numpy as np

from public_data.midway import clips_of, end_of
from public_data.parts import plain
from public_data.sample import rank
from public_data.sessions import PHASE, WRITER, listed
from public_data.workers import workers
from sd_server.native.format import Reply, Result, Status
from sd_server.native.session_file import SAMPLE_RATE, Session, Source, StoredUnit, read
from sd_server.native.session_file import write as write_list

Row = dict[str, Any]
STOP, FINISH, CANCELLED = Reply("", Status("interrupt")), Reply("", Status("finish")), Result("skipped", "cancelled")
SOONEST, PAUSE, QUIET, SILENCE, TALK, AFTER, TAIL = 0.5, 0.1, 1.0, (2.0, 6.0), (0.8, 5.0), (4, 10), (3, 6)
LOUDER, PEAK, TRIES, FRAME = (-1.0, 3.0), 31_000, 200, 0.02


@dataclass(frozen=True)
class Clip:
    """What the user says, and what is known about the recording: its words with their times, and who made it."""

    row: Row
    sound: np.ndarray

    @property
    def words(self) -> list[Row]:
        return [word for word in self.row["words"] if word["role"] != "other"]


@dataclass(frozen=True)
class Cut:
    """Where the user says stop: between action number `after`, from 0, and the next one. This action takes `late` seconds longer than recorded, so that it is still open. If it is `undone`, it never happens."""

    after: int
    late: int = 0
    undone: bool = False


def steps(session: Session) -> list[int]:
    return [n for n, unit in enumerate(session.units) if unit.reply.action]


def request_ends(session: Session) -> float:
    return max(word["end"] for word in session.info["words"])


def fields(unit: StoredUnit) -> Row:
    return {"screen": unit.screen, "result": unit.result, "reply": unit.reply, "info": unit.info, "learn": unit.learn}


def without_news(unit: StoredUnit) -> Row:
    """What the model does in this unit, without what came in it."""
    return {"reply": unit.reply, "info": unit.info, "learn": unit.learn}


def news(units: Sequence[StoredUnit], first: int, last: int) -> Iterator[tuple[int, str, Any]]:
    for n in range(first + 1, last + 1):
        yield from ((n, name, thing) for name, thing in (("result", units[n].result), ("screen", units[n].screen)) if thing)


def is_open(units: Sequence[StoredUnit], at: int) -> bool:
    """Has the last action before this unit still no result in it?"""
    sent = [n for n, unit in enumerate(units[:at]) if unit.reply.action and not isinstance(unit.reply.action, Status)]
    return bool(sent) and not any(unit.result for unit in units[sent[-1] + 1 : at + 1])


def moments(session: Session) -> list[int]:
    """The actions after which the user can say stop. The request is over by then, the result is there before the next step, and at least one more action is left besides "finish"."""
    acts, over = steps(session), request_ends(session)
    return [
        at for at, (here, following) in enumerate(zip(acts, acts[1:-1]))
        if following >= over + SOONEST and any(name == "result" for _, name, _ in news(session.units, here, following))
    ]


def starts_so(words: list[Row], text: str, unit: int, rng: random.Random) -> float:
    """When a clip starts so that this beginning of it ends in this unit, but not at its edge."""
    return round(unit + rng.uniform(*PHASE) - end_of(words, text), 3)


def starts_between(words: list[Row], earliest: float, latest: float, rng: random.Random) -> float:
    """When a clip starts so that its first word comes between these two times, and its last one doesn't end at the edge of a unit."""
    for _ in range(TRIES):
        start = rng.uniform(earliest, latest) - words[0]["t"]
        if PHASE[0] <= (start + words[-1]["end"]) % 1 <= PHASE[1]:
            break
    return round(start, 3)


def told(part: Row, clip: Clip, start: float) -> Row:
    clear = {"clear": round(start + end_of(clip.words, part.get("clear") or part["text"]), 3)} if part["kind"] in ("stop", "rest") else {}
    return {"kind": part["kind"], "text": part["text"], "starts": round(start + clip.words[0]["t"], 3), "ends": round(start + clip.words[-1]["end"], 3)} | clear


def stopped(session: Session, order: Row, clips: Mapping[str, Clip], rng: random.Random) -> tuple[list[StoredUnit], list[tuple[str, float]], Row] | None:
    """The units with an order to stop, when each clip starts, and what was said when. None if there is no room for it after the request."""
    units, acts, cut, said = session.units, steps(session), Cut(**order["cut"]), order["said"]
    here, following, words = acts[cut.after], acts[cut.after + 1], clips[said[0]["clip"]].words
    came = [*news(units, here, following)]
    result = next(n for n, name, _ in came if name == "result")
    came = [(n + cut.late if n >= result else n, name, thing) for n, name, thing in came]
    clear = rng.randint(here + 1, result + cut.late - 1) if cut.late else rng.randint(result, following)
    start = starts_so(words, said[0].get("clear") or said[0]["text"], clear, rng)
    if start + words[0]["t"] < request_ends(session) + SOONEST:
        return None
    if cut.undone:
        came = [(clear + 1, "result", CANCELLED)]
    made: dict[int, Row] = {n: fields(units[n]) for n in range(here + 1)} | {n: without_news(units[n]) for n in range(here + 1, min(clear, following))}
    for n in range(int(start + words[0]["t"]), clear):
        if n in made and made[n]["reply"].action:
            made[n]["learn"] = False
    if cut.undone:
        made[here]["info"] = made[here]["info"] | {"cancelled": True}
    for n, name, thing in came:
        made.setdefault(n, {})[name] = thing
    if cut.late:
        made.setdefault(clear, {})["reply"] = STOP
    calm, silent, starts = max(clear, *(n for n, _, _ in came)), start + words[-1]["end"], [start]
    note = {"kind": order["kind"], "stops": clear, "open": bool(cut.late), "skipped": cut.undone}
    for part in said[1:]:
        words = clips[part["clip"]].words
        wide = SILENCE if part["kind"] == "go on" else TALK
        for _ in range(TRIES):
            start = starts_between(words, silent + wide[0], silent + wide[1], rng)
            if part["kind"] != "go on" or start + words[-1]["end"] >= calm:
                break
        else:
            return None
        starts, silent = [*starts, start], start + words[-1]["end"]
    if order["kind"] == "go on":
        note["goes on"], again = int(silent), here if cut.undone else following
        for n in range(again, len(units)):
            made.setdefault(n + int(silent) - again, {}).update(without_news(units[n]) if n == again else fields(units[n]))
    elif order["kind"] == "rest":
        done = max(math.ceil(silent + QUIET) - 1, calm)
        made.setdefault(done, {})["reply"] = FINISH
        made.setdefault(done + rng.randint(*TAIL), {})
    else:
        made.setdefault(max(int(silent) + rng.randint(*AFTER), calm + TAIL[0]), {})
    note["said"] = [told(part, clips[part["clip"]], start) for part, start in zip(said, starts)]
    return [StoredUnit(**{name: thing for name, thing in made.get(n, {}).items() if thing is not None}) for n in range(max(made) + 1)], [(part["clip"], start) for part, start in zip(said, starts)], note


def remarked(session: Session, order: Row, clips: Mapping[str, Clip], rng: random.Random) -> tuple[list[StoredUnit], list[tuple[str, float]], Row] | None:
    """The same units, and when the remark comes: while the model works, so that no unit ends as long as it sounds like an order to stop, and at least a second before "finish"."""
    (part,), acts = order["said"], steps(session)
    words = clips[part["clip"]].words
    sounds, settles = (end_of(words, part[name]) if name in part else None for name in ("sounds", "settles"))
    first, last = max(request_ends(session) + SOONEST, acts[0]), acts[-2]
    for _ in range(TRIES):
        start = round(rng.uniform(first, max(first, last)) - words[0]["t"], 3)
        if start + words[-1]["end"] <= acts[-1] and (sounds is None or int(start + sounds) == int(start + settles)):
            return [*session.units], [(part["clip"], start)], {"kind": "remark", "said": [told(part, clips[part["clip"]], start)]}
    return None


def parted(session: Session, at: float, seconds: int) -> tuple[list[StoredUnit], list[Row]]:
    """The units and the words if the user is quiet for so many more seconds at this moment. What had happened before is still seen at once, and all that the model does afterwards comes later."""
    units, last = session.units, int(at)
    following = next(n for n in steps(session) if n > last)
    made: dict[int, Row] = {n: fields(units[n]) for n in range(last + 1)}
    for n in range(last + 1, len(units)):
        made[n + seconds] = without_news(units[n]) if n <= following else fields(units[n])
    for n, name, thing in news(units, last, following):
        made.setdefault(n, {})[name] = thing
    words = [word | {"t": round(word["t"] + seconds, 3), "end": round(word["end"] + seconds, 3)} if word["t"] >= at else word for word in session.info["words"]]
    return [StoredUnit(**{name: thing for name, thing in made.get(n, {}).items() if thing is not None}) for n in range(len(units) + seconds)], words


def read_sound(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as file:
        if (file.getframerate(), file.getnchannels(), file.getsampwidth()) != (SAMPLE_RATE, 1, 2):
            raise ValueError(f"{path} is not 16 kHz, mono and 16 bits")
        return np.frombuffer(file.readframes(file.getnframes()), "<i2")


def write_sound(path: Path, sound: np.ndarray) -> None:
    with wave.open(str(path), "wb") as file:
        file.setparams((1, 2, SAMPLE_RATE, 0, "NONE", ""))
        file.writeframes(np.clip(np.round(sound), -32768, 32767).astype("<i2").tobytes())


def frames(sound: np.ndarray) -> np.ndarray:
    """The level of each fiftieth of a second."""
    size = round(FRAME * SAMPLE_RATE)
    return np.sqrt(np.mean(sound[: len(sound) // size * size].reshape(-1, size).astype(float) ** 2, axis=1))


def loudness(sound: np.ndarray, words: Sequence[Row]) -> float:
    """How loud these words are. Pauses in them don't count."""
    levels = np.concatenate([frames(sound[round(word["t"] * SAMPLE_RATE) : round(word["end"] * SAMPLE_RATE)]) for word in words])
    return float(np.sqrt(np.mean(levels[levels >= levels.max() / 10] ** 2)))


def hiss(sound: np.ndarray, count: int, seed: int) -> np.ndarray:
    """So many samples of the same quiet room."""
    return np.random.default_rng(seed).normal(0, float(np.percentile(frames(sound), 20)), count)


def spoken_over(session: Session, sound: np.ndarray, seconds: int, clips: Sequence[tuple[Clip, float]], rng: random.Random) -> np.ndarray:
    """The sound of the session, as long as it now is, with these clips. The user speaks about as loud as in the request, or a little louder."""
    out, wanted = hiss(sound, seconds * SAMPLE_RATE, rng.getrandbits(32)), loudness(sound, session.info["words"])
    out[: len(sound)] = sound[: len(out)]
    for clip, start in clips:
        first = round(start * SAMPLE_RATE)
        speech = clip.sound[: len(out) - first].astype(float)
        out[first : first + len(speech)] = speech * min(wanted / loudness(clip.sound, clip.words) * 10 ** (rng.uniform(*LOUDER) / 20), PEAK / np.abs(speech).max())
    return out


def with_words(session: Session, clips: Sequence[tuple[Clip, float]]) -> list[Row]:
    return session.info["words"] + [{"t": round(word["t"] + start, 3), "end": round(word["end"] + start, 3), "text": word["text"]} for clip, start in clips for word in clip.words]


def requests(session: Session) -> list[Row]:
    words = session.info["words"]
    return session.info.get("requests") or [{"text": session.info["request"], "starts": words[0]["t"], "ends": words[-1]["end"]}]


def build(session: Session, order: Row, clips: Mapping[str, Clip], folder: Path, name: str, audio: Path, seed: int) -> tuple[Session, np.ndarray] | None:
    """The new session and its sound. `folder` is where the old one has its sound."""
    rng = random.Random(f"{seed}/{name}")
    made = (remarked if order["kind"] == "remark" else stopped)(session, order, clips, rng)
    if made is None:
        return None
    units, starts, note = made
    placed = [(clips[clip], start) for clip, start in starts]
    sound = spoken_over(session, read_sound(folder / session.audio), len(units), placed, rng)
    voices = [Source(**source) for clip, _ in placed for source in clip.row["sources"]]
    written = [WRITER] if any(part.get("written", True) for part in order["said"]) else []
    more = [{key: part[key] for key in ("text", "starts", "ends")} for part in note["said"] if part["kind"] == "go on"]
    info = session.info | {"requests": requests(session) + more, "words": with_words(session, placed), "midway": note, "cut from": session.id}
    if order["kind"] in ("rest", "talk") and "functions" in info:
        info["functions"] = []
    return replace(session, id=name, audio=str(audio), units=tuple(units), sources=tuple(dict.fromkeys([*session.sources, *voices, *written])), info=info), sound


def in_two(session: Session, first: str, second: str) -> tuple[float, Row, Row] | None:
    """Where the line that the user says first after the request can be cut into these two parts: the moment between them, and both parts with their times. None if there is no pause, or if other words are said there."""
    line = session.info["midway"]["said"][0]
    words = [word for word in session.info["words"] if line["starts"] - 0.01 <= word["t"] and word["end"] <= line["ends"] + 0.01]
    count = next((count for count in range(len(words)) if "".join(plain(word["text"]) for word in words[:count]) == plain(first)), 0)
    if not count or not plain(second).startswith(plain(words[count]["text"])) or words[count]["t"] - words[count - 1]["end"] < PAUSE:
        return None
    ends, following = words[count - 1]["end"], words[count]["t"]
    parts = {"kind": "stop", "text": first, "starts": line["starts"], "ends": ends, "clear": line["clear"]}, {"kind": line["kind"], "text": second, "starts": following, "ends": line["ends"]}
    return round((ends + following) / 2, 3), *parts


def build_parted(session: Session, first: str, second: str, seconds: int, folder: Path, name: str, audio: Path, seed: int) -> tuple[Session, np.ndarray] | None:
    """The session with a pause of so many more seconds between "stop" and what the user wants instead. Everything that they say later comes later, too. None if there is no pause, or if the model doesn't stop."""
    if not (cut := in_two(session, first, second)):
        return None
    at, *parts = cut
    units, words = parted(session, at, seconds)
    clear = int(parts[0]["clear"])
    if units[clear].reply.action not in (None, STOP.action) or units[clear].reply != STOP and is_open(units, clear):
        return None
    units = [replace(unit, learn=False) if unit.reply.action and int(parts[0]["starts"]) <= n < clear else unit for n, unit in enumerate(units)]
    old, here = read_sound(folder / session.audio), round(at * SAMPLE_RATE)
    sound = np.concatenate([old[:here], hiss(old, seconds * SAMPLE_RATE, random.Random(f"{seed}/{name}").getrandbits(32)), old[here:]])

    def later(row: Row) -> Row:
        return row | {key: round(row[key] + seconds, 3) for key in ("starts", "ends", "clear") if key in row}

    said, asked = session.info["midway"]["said"], requests(session)
    second_part = later(parts[1])
    note = {"kind": "then", "stops": clear, "goes on": next(n for n, unit in enumerate(units) if unit.reply.action and n > int(at)), "said": [parts[0], second_part, *map(later, said[1:])]}
    new = [later(row) if row["starts"] >= at else row for row in asked if abs(row["starts"] - parts[0]["starts"]) > 0.05] + [{key: second_part[key] for key in ("text", "starts", "ends")}]
    info = session.info | {"requests": sorted(new, key=lambda row: row["starts"]), "words": words, "midway": note, "cut from": session.id}
    return replace(session, id=name, audio=str(audio), units=tuple(units), info=info), sound


def make(session: Session, order: Row, spoken: Mapping[str, tuple[Row, Path]], folder: Path, out: Path, seed: int) -> Session | None:
    audio = Path("audio") / f"{order['name'].replace('/', '-')}.wav"
    if order["kind"] == "then":
        made = build_parted(session, order["first"], order["second"], order["seconds"], folder, order["name"], audio, seed)
    else:
        made = build(session, order, {name: Clip(row, read_sound(sound)) for name, (row, sound) in spoken.items()}, folder, order["name"], audio, seed)
    if made is None:
        return None
    changed, sound = made
    write_sound(out / audio, sound)
    for picture in {unit.screen for unit in changed.units if unit.screen}:
        (out / picture).parent.mkdir(parents=True, exist_ok=True)
        with suppress(FileExistsError):
            os.link((folder / picture).resolve(), out / picture)
    return changed


def write(sessions: Path, planned: Path, said: Sequence[Path], out: Path, name: str, seed: int, jobs: int) -> Counter:
    """Writes the planned sessions. Their pictures are links, so `out` is on the same disk as the old list.

    A row of the plan has the `id` of the old session, the `name` of the new one and its `kind`. For "then", it has the `first` and the `second` part of what the user says and the `seconds` between them. For
    the others, it has what is `said`, as in midway.py, and where the session is `cut`.
    """
    orders, clips, counts, asked = defaultdict(list), clips_of(said), Counter(), []
    for row in listed(planned):
        orders[row["id"]].append(row)
    (out / "audio").mkdir(parents=True, exist_ok=True)
    for session in read(sessions):
        for order in orders.pop(session.id, ()):
            wanted = [part["clip"] for part in order.get("said", ())]
            if all(clips[clip] for clip in wanted):
                asked.append((session, order, {clip: clips[clip][0] for clip in wanted}, sessions.parent, out, seed))
            else:
                counts["left out: a sentence was not spoken"] += 1
    counts["left out: not in the list"] = sum(map(len, orders.values()))
    with workers(jobs) as pool:
        made = [done.result() for done in [pool.submit(make, *one) for one in asked]]
    kept = sorted((session for session in made if session), key=lambda session: rank(session.id, seed))
    counts["left out: no room for it"] = len(made) - len(kept)
    write_list(out / f"{name}.jsonl", kept)
    return counts + Counter(f"{session.info['language']} {session.info['midway']['kind']}" for session in kept) + Counter(sessions=len(kept))
