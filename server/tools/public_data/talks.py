"""Turns the parts of AgentNet tasks (parts.py) into sessions in which the user asks for one thing after the other.

`lines` lists the requests for voices.speak, and `write` puts the recorded actions behind the speech. The times are set by rule,
as in sessions.py:
- Every request is carried out like the one in sessions.py. The model writes `finish` when the last screen arrives, or one to three
  units after the last result if the screen stays the same.
- An action that changes a tenth of the screen or more can take up to 8 seconds, as when a page is loaded.
- The steps of a part that went to a wrong place are not learned, and the next action goes out as soon as this place is there.
- The next request starts 2 to 6 seconds later.
- While the user works alone, the next screen arrives after 1 to 5 seconds, its unit has "by hand" in its info, and the model does
  nothing.
- The session begins at most 3 steps before the first request and ends at most 3 steps after the last one, and 2 to 6 seconds
  later. Parts that don't fit into the context of the model are left out.
"""

import random
import zlib
from collections import Counter, defaultdict
from dataclasses import replace
from pathlib import Path

from sd_server.native.format import Codec
from sd_server.native.session_file import Session, Source, StoredUnit
from sd_server.native.session_file import write as write_list

from public_data import captchas, every_screen, osworld_shown, rules
from public_data.parts import steps_of
from public_data.sample import rank
from public_data.sessions import LEAD, SAME_SCREEN, SCREEN_DELAYS, THOUGHT, WRITER, end_of_request, listed, plan, positions, recording, save_rows, start_of_clip, timeline
from public_data.sources import AGENTNET

PAUSE, OWN, AROUND = (2, 6), (1, 5), 3
LARGE, SLOW = 0.1, (0, 0, 0, 0, 1, 1, 2, 3, 5, 8)
FINISH = {"actions": [{"kind": "finish", "status": "success"}]}


def lines(asked: Path, out: Path, split: str):
    """The sentences to speak. All sentences of a session get the same voice."""
    save_rows(out, (
        {"id": f"{row['id']}-{row['part']}", "lang": row["lang"], "split": split, "text": row["spoken"], "seed": zlib.crc32(row["id"].encode())}
        for row in listed(asked) if row.get("asked")
    ))


def trimmed(rows: list[dict]) -> list[dict]:
    """The parts that belong into the session. What the user does alone in between is one part."""
    asked = [at for at, row in enumerate(rows) if row.get("asked")]
    if not asked:
        return []
    kept = []
    for row in rows:
        if row.get("asked"):
            kept.append(row)
        elif kept and not kept[-1].get("asked"):
            kept[-1] = kept[-1] | {"end": row["end"]}
        else:
            kept.append({"first": row["first"], "end": row["end"]})
    if not kept[0].get("asked"):
        kept[0]["first"] = max(kept[0]["first"], kept[0]["end"] - AROUND)
    if not kept[-1].get("asked"):
        kept[-1]["end"] = min(kept[-1]["end"], kept[-1]["first"] + AROUND)
    return kept


def own(words: list[dict]) -> list[dict]:
    """The words of the user, without those of other people in the room."""
    return [word for word in words if word.get("role") != "other"]


def laid_out(task: dict, rows: list[dict], spoken: dict[int, list[dict]], shown: dict[str, str], codec: Codec, rng: random.Random) -> tuple[list[StoredUnit], list[dict], dict[int, float]]:
    """The units, what the user asks for, and when the clip of each part starts.

    `spoken` has the timed words of each clip, and `shown` the picture for every name.
    """
    steps, last, over, starts, requests = steps_of(task), 0, 0, {}, []
    screen = shown[steps[rows[0]["first"]]["image"]]
    units = {0: StoredUnit(screen=screen)}
    for row in rows:
        mine = steps[row["first"] : row["end"]]
        after = [shown[step["after"]] for step in mine]
        if row.get("asked"):
            words = spoken[row["part"]]
            wait = starts[row["part"]] = start_of_clip(words, rng, *((max(last + 1, over), PAUSE) if last else (0, LEAD)))
            begins, ends, over = wait + own(words)[0]["t"], wait + end_of_request(words), wait + words[-1]["end"]
            delays = [rng.choice(SLOW if share >= LARGE else SCREEN_DELAYS) for share in row["changed"]]
            part = {"id": f"{task['id']}/{row['part']}", "system": task["system"], "steps": [*mine, FINISH]}
            piece = timeline(part, plan(part, [None] * len(part["steps"])), [screen, *after], int(ends), codec, delays=delays, wrong=row.get("wrong", ()))
            units |= {number: unit for number, unit in enumerate(piece) if number >= int(ends)}
            last, screen = len(piece) - 1, after[-1]
            context = {key: row[key] for key in ("back", "full", "kind", "needed") if "back" in row}
            requests.append({"text": row["request"], "starts": round(begins, 3), "ends": round(ends, 3), "steps": len(mine), "asks": row["style"]} | context)
        else:
            for picture in after:
                last += rng.randint(*OWN)
                if picture != screen:
                    units[last], screen = StoredUnit(screen=picture, info={"by hand": True}), picture
    return [units.get(number, StoredUnit()) for number in range(last + 1 + rng.randint(*PAUSE))], requests, starts


def build(task: dict, rows: list[dict], found: dict[str, dict], clips: dict[int, tuple[dict, Path]], split: str, out: Path, codec: Codec, seed: int) -> Session | None:
    """The session with as many whole parts as fit into the context, together with a thought before every action."""
    rows = trimmed(rows)
    names = {name for step in steps_of(task) for name in (step["image"], step["after"])}
    first = {found[name]["pixels"]: f"screens/{Path(name).stem}.webp" for name in sorted(names, reverse=True)}
    shown, sizes = {name: first[found[name]["pixels"]] for name in names}, {Path(name).stem: found[name]["size"] for name in names}
    while rows:
        rng = random.Random(f"{seed}/{task['id']}")
        units, requests, starts = laid_out(task, rows, {part: clip["words"] for part, (clip, _) in clips.items()}, shown, codec, rng)
        words = [
            {"t": round(word["t"] + wait, 3), "end": round(word["end"] + wait, 3), "text": word["text"]}
            for part, wait in starts.items() for word in own(clips[part][0]["words"])
        ]
        sound = recording([(clips[part][1], wait) for part, wait in starts.items()], len(units), rng.getrandbits(32))
        (out / "audio" / f"{task['id']}.wav").write_bytes(sound)
        voices = {tuple(sorted(source.items())): Source(**source) for part in starts for source in clips[part][0]["sources"]}
        session = Session(
            id=task["id"], split=split, sources=(Source(AGENTNET.repo, AGENTNET.revision, "MIT", task["id"]), *voices.values(), WRITER),
            audio=f"audio/{task['id']}.wav", units=tuple(units),
            info={
                "language": next(row["lang"] for row in rows if row.get("asked")), "requests": requests, "timing": "set by rule, not recorded",
                "system": task["system"], "pixels": found[steps_of(task)[0]["image"]]["size"], "words": words,
            },
        )
        taken = positions(session, out, sizes, codec)
        room = codec.settings.context - THOUGHT * sum(unit.reply.action is not None for unit in units)
        if taken <= room:
            return replace(session, info=session.info | {"positions": taken})
        rows = trimmed(rows[: min(len(rows) - 1, len(rows) * room // taken)])
    return None


def write(root: Path, out: Path, asked: Path, speech: list[Path], name: str, split: str, codec: Codec, count: int, apart: list[Path], seed: int) -> Counter:
    """Writes the first `count` sessions that can be made to NAME.jsonl.

    A task that shares a picture with the lists `apart` is passed over. The user does a part alone if its clip is missing, or if
    its request leans on an earlier one and there is none.
    A noise that is only in the clips would tell the model when a sentence is over, so clips with one are not used.
    """
    clips, rows, counts, sessions = defaultdict(dict), defaultdict(list), Counter(), []
    for folder in speech:
        for clip in listed(folder / "clips.jsonl"):
            task, _, part = clip["id"].rpartition("-")
            if clip.get("noise"):
                counts["clips left out: a noise that stops with the clip"] += 1
            else:
                clips[task][int(part)] = clip, folder / "clips" / f"{clip['id']}.wav"
    for row in listed(asked):
        before = rows[row["id"]]
        said = row["part"] in clips[row["id"]] and ("back" not in row or any(earlier.get("asked") for earlier in before))
        before.append(row if said else row | {"asked": False})
    found = {row["name"]: row for row in listed(out / "screens.jsonl")}
    osworld, captcha = every_screen.read(root / osworld_shown.TABLE), every_screen.read(root / captchas.TABLE)
    seen = {unit["screen"] for path in apart for session in listed(path) for unit in session["units"] if "screen" in unit}
    taken = {row["pixels"] for row in found.values() if f"screens/{Path(row['name']).stem}.webp" in seen}
    tasks = [task for task, _ in rules.kept("agentnet", root) if task["id"] in rows]
    (out / "audio").mkdir(parents=True, exist_ok=True)
    for task in sorted(tasks, key=lambda task: rank(f"session/{task['id']}", seed)):
        looks = [found[name] for step in steps_of(task) for name in (step["image"], step["after"])]
        if max(row["test screen"] for row in looks) > SAME_SCREEN:
            counts["left out: a screen looks like a test screen"] += 1
        elif not every_screen.clear(task, osworld):
            counts["left out: OSWorld is on a screen, or nobody has looked for it"] += 1
        elif captchas.named(task["goal"]) or not every_screen.clear(task, captcha):
            counts["left out: there is a captcha, or nobody has looked for one"] += 1
        elif taken & {row["pixels"] for row in looks}:
            counts["left out: a picture is in a list that has to stay apart"] += 1
        elif len(sessions) < count:
            session = build(task, rows[task["id"]], found, clips[task["id"]], split, out, codec, seed)
            sessions += [session] if session else []
            counts["left out: no request"] += not session
    write_list(out / f"{name}.jsonl", sessions)
    return counts + Counter(sessions=len(sessions))
