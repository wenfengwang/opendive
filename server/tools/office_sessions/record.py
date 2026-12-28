"""Records one task in LibreOffice or in the terminal: a voice says the request, and person.py or typist.py does it at the pace of the model.

A row is one of ubuntu_tasks with its `request`. The desktop starts anew for each, and ubuntu_tasks says at the end whether everything is right.
"""

import json
import random
import re
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np
from closed_loop.apps import Ubuntu
from desktop_sessions.made import Line, Talk
from desktops import dock, episode
from desktops.desktop import Desktop
from desktops.voice import HISS_DBFS, RATE, Clip
from native_eval.play import play
from PIL import Image
from sd_server import eventlog
from sd_server.native.format import Codec
from ubuntu_tasks.desk import Started, calm, inside

from .commands import SIDE, Route, at_hand
from .eyes import BUTTONS, Eyes, Row
from .pace import Pace, Series, at_once
from .person import HABIT, IN_PARTS, LETTERS, PROGRAMS, SIZE, SLIPS, WAYS, alike, dialogs, grid, steps_in
from .typist import somebody

BEFORE_SECONDS = (1.0, 3.0)
AFTER, LONG_AFTER, LONG = (3, 6), (11, 13), 0.1
MOVED_BEFORE, MOVED_AFTER = 0.15, 0.25
LIMIT_SECONDS, OPENS_SECONDS = 240.0, 60.0
# Between the starts of two desktops. Starting and stopping containers keeps the whole machine busy for a moment.
BETWEEN_SECONDS = 1.0
FULL = 0.5
WIDTHS, HEIGHTS = (1180, 1720), (740, 960)
PLANNED = 0.5
WRITTEN, PICKED, IN_DIALOG = {"FontHeight", "CharFontName"}, {"Color", "BackgroundColor", "value", "typed", "words", "formula"}, {"RowHeight", "ColumnWidth", "InsertTable", "replace", "page", "columns"}
SHOWS = {"Presentation", "PresentationCurrentSlide"}
IN_MENUS = {"menu", "dialog", "submenu"}
# How many moves into a step somebody says that it is off.
INTO = (2, 2, 3)
ZOOMS = {"scalc": (75, 85, 90, 110, 120, 135), "swriter": (75, 85, 90, 110, 120, 130), "simpress": ()}


def take_turns(shared: Any) -> None:
    """For every process that starts desktops, with the time at which the next one may start."""
    global next_start
    next_start = shared


def wait_for_turn() -> None:
    with next_start.get_lock():
        start = max(time.time(), next_start.value)
        next_start.value = start + BETWEEN_SECONDS
    time.sleep(max(0.0, start - time.time()))


def later(clip: Clip, rng: random.Random, begins: float | None = None) -> Clip:
    """The clip after a while of quiet, so that the request can end at any moment of a unit, or so that it begins at the second `begins`."""
    wait = rng.uniform(*BEFORE_SECONDS) - clip.words[0]["t"]
    wait += (rng.random() - (wait + clip.end)) % 1
    wait = max(begins - clip.words[0]["t"], 0.0) if begins is not None else wait
    hiss = np.random.default_rng(rng.getrandbits(32)).normal(0, 10 ** (HISS_DBFS / 20), round(wait * RATE)).astype(np.float32)
    words = tuple(word | {"t": word["t"] + wait, "end": word["end"] + wait} for word in clip.words)
    return Clip(np.concatenate([hiss, clip.sound]), words)


def steps_of(row: Row) -> list[tuple[str, Row]]:
    """All steps of a task, each with the program that it is done in."""
    return [(PROGRAMS[file.rpartition(".")[2]], step) for file, step in steps_in(row["goal"])]


def ends_of(wanted: Row) -> list[int]:
    """After how many steps each number of changes is done. A formula with a heading is one change in two steps."""
    steps, ends = [step for _, step in steps_in(wanted["goal"])], [0]
    for _ in wanted["changes"]:
        at = ends[-1]
        ends.append(at + (2 if steps[at].get("name") == "value" and steps[at + 1 : at + 2] and steps[at + 1].get("name") == "formula" and len(steps) > len(wanted["changes"]) else 1))
    return ends


def said_later(row: Row, rng: random.Random) -> list[Row]:
    """What the user says after the request, and after how many steps of what is wanted until then. The steps `over` get another value, and those that are `undone` have steps `by_hand` that undo them, as something that stays has been done since."""
    if row.get("points"):
        return [*row["lines"]]
    out, wanted, more = [], row, 0
    for line in row.get("lines", ()):
        steps, ends = steps_in(wanted["goal"]), ends_of(wanted)
        some = lambda numbers, steps=steps, ends=ends: [step for n in numbers for step in steps[ends[n] : ends[n + 1]]]
        over, by_hand = some(line.get("over", ())), [(change["file"], step) for change in line.get("back", ()) for step in change["steps"]]
        if line["when"]["into"] and not line.get("undo") and "goal" in line:
            # What is being done may have come to its end before the user has.
            over += [one for one in some([line["when"]["done"]]) if any(alike(one, other) and one != other for other in steps_in(line["goal"]))]
        when = {"steps": more + ends[line["when"]["done"]], "into": rng.choice(INTO) if line["when"]["into"] else 0}
        out.append(line | {"when": when, "over": over, "undone": some(line["undo"]) if by_hand else [], "by_hand": by_hand})
        wanted, more = line if "goal" in line else wanted, more + len(by_hand)
    return out


def dress(rng: random.Random, app: str, steps: list[tuple[str, Row]]) -> Row:
    """How large the window is and where, the zoom, and whether the side bar is open. What is missing stays as LibreOffice has it."""
    out: Row = {}
    if rng.random() > FULL:
        width, height = rng.randint(*WIDTHS), rng.randint(*HEIGHTS)
        out["box"] = [rng.randint(72, SIZE[0] - width), rng.randint(34, SIZE[1] - 30 - height), width, height]
    if ZOOMS[app] and rng.random() < 0.5:
        out["zoom"] = rng.choice(ZOOMS[app])
    if rng.random() < 0.5:
        # Impress has the fields and the colors for letters only there.
        fields = any(step.get("command") in ("FontHeight", "CharFontName", "Color") for _, step in steps)
        out["side"] = rng.random() < 0.7 if app != "simpress" else fields or rng.random() < 0.3
    return out


def chances(step: Row, app: str, routes: dict[str, list[Route]]) -> set[str]:
    """What can go wrong while the command of a step is given."""
    name = (step.get("command") or step["name"]).removeprefix(".uno:")
    at = step["at"] or {}
    parts = at.get("cells", "").partition(":")[2] or at.get("rows", [0])[0] != at.get("rows", [0])[-1] or at.get("paragraphs", [0])[0] != at.get("paragraphs", [0])[-1] or "words" in at and "paragraphs" in at and len(at["words"].split()) > 1
    short = {"short"} if parts and (IN_PARTS.match(name) or name == "formula") else set()
    if name in WRITTEN | PICKED:
        return short | ({"field"} if name in WRITTEN else set())
    known = routes.get(name if ":" in name else f".uno:{name}", [])
    ways = at_hand(known, app, step["at"])
    if "tool" in ways or name in SIDE:
        ways -= {"menu"}
    deep = "menu" in ways and any(r.kind == "menu" and len(r.path) > 2 for r in known)
    return short | ({"menu", "dialog"} if "menu" in ways else set()) | ({"submenu"} if deep else set()) | ({"ignored"} if "tool" in ways else set()) | ({"field"} if name in IN_DIALOG else set()) | ({"undone"} if step.get("command") else set())


def plan(rng: random.Random, row: Row, routes: dict[str, dict[str, list[Route]]], ways: dict[str, float] = WAYS) -> tuple[list[str], dict[str, float]]:
    """What is to go wrong, and how much each way to a command is preferred. A row with `slips` says itself what goes wrong.

    Short tasks whose command is not only in the menus are there for the other ways, so nothing goes wrong in a menu there.
    """
    steps = steps_of(row)
    if "effect" in row:
        app, at = row["app"], row["place"] and row["place"]["at"][0]
        can = chances({"command": row["command"], "at": at}, app, routes[app])
        if row["effect"] != "undo" or row["begins"] == "selected":
            can.discard("undone")
        if at_hand(routes[app].get(row["command"], []), app, at) - {"menu", "keys"}:
            can, ways = can - IN_MENUS, ways | {"menu": 0.03}
    else:
        can = set().union(*(chances(step, app, routes[app]) for app, step in steps))
    if by := row.get("by"):
        can, ways = can - {"menu": {"ignored"}, "tool": IN_MENUS, "side": IN_MENUS}.get(by, IN_MENUS | {"ignored"}), {kind: 1.0 if kind == by else 1e-4 for kind in WAYS}
    if "slips" in row:
        return [*row["slips"]], ways
    if row["begins"] not in ("selected", "nothing") or len(steps) > 1:
        can.add("beside")
    else:
        can.discard("undone")
    kinds = {kind: share for kind, share in SLIPS.items() if kind in can}
    if not kinds or any(row.get(what) for what in ("looks", "dead", "fails", "right", "lines", "look")) or rng.random() >= PLANNED:
        return [], ways
    return rng.choices([*kinds], [*kinds.values()], k=2 if len(steps) > 2 and rng.random() < 0.4 else 1), ways


def as_expected(row: Row, opened: list[str], changed: Row) -> bool:
    """Whether a short task has ended with what its command does: the same window as when all commands were tried, and a file in which nothing else differs."""
    if row["effect"] == "dialog":
        return bool(opened) and opened[-1].split()[:1] == row["title"].split()[:1] and not changed
    at = row["place"]["at"][0] if row["place"] else {}
    name = row["command"].removeprefix(".uno:")
    if name in SHOWS:
        return len(opened) == 1 and opened[0].startswith("Presenting: ") and not changed
    # What is done to the letters of a box while somebody is writing in it cannot be taken back one by one.
    own = f"slide {at['slide']}.shape {at['shape']}." if "shape" in at else None
    if own and (row["effect"] == "undo" or name in LETTERS | {"Grow", "Shrink"}) and not changed:
        return False
    return not opened and (row["effect"] == "undo" or all(part.endswith((".frozen", ".comments", ".Visible")) or own and part.partition(": ")[2].startswith(own) for part in changed))


def read_catalog() -> Row:
    """The menus, tool bars and shortcuts of LibreOffice, from a desktop of its own. They are the same on all of them."""
    with Desktop(Ubuntu(for_training=True)) as desktop:
        inside(desktop, "prepare")
        inside(desktop, "launch", command=["soffice", "--calc"])
        with Eyes(desktop) as eyes:
            end = time.monotonic() + OPENS_SECONDS
            while not eyes.look()["app"]:
                if time.monotonic() > end:
                    raise TimeoutError("LibreOffice does not start")
                time.sleep(1)
            return eyes.ask("catalog")


def luck(row: Row, seed: int, part: str = "") -> random.Random:
    """What a recording leaves to chance. It is the same for both halves of a pair, so they begin with the same picture, except for what the request depends on."""
    return random.Random(f"{seed}/{min(row['id'], row['pair']) if row.get('pair') else row['id']}{part}")


def beside(row: Row) -> list[str]:
    """The programs that need a place at the side of the screen, the same ones for both halves of a pair."""
    used = {*PROGRAMS.values()} if row.get("pair") else {PROGRAMS[kind] for kind in re.findall(r"\.(xlsx|pptx|docx)\b", json.dumps(row))}
    return [BUTTONS[program] for program in ("files", *sorted(used), *(["terminal"] if "commands" in row else []))]


def fill_dock(desktop: Desktop, row: Row, seed: int) -> None:
    """The programs that the task names itself, or those of the earlier recording. Only if nobody says any, others in every recording."""
    before = row.get("as_before", {})
    if order := row["start"].get("dock") or before.get("dock"):
        dock.put(desktop, order)
    elif not before:
        dock.shuffle(desktop, luck(row, seed, "/dock"), beside(row))


def record(row: Row, worlds: Path, folder: Path, clips: Sequence[Clip], codec: Codec, catalog: Row, seed: int, **options: Any) -> Row:
    """The folder gets the log and the pictures the model would have been given. `clips` has the request, and then whatever the user says after it.

    With `points` in the row, the request and each line only ask for a place in the table, one after the other.
    With `as_before`, the window is dressed and the dock is filled as in another recording of this task, and the user begins to speak at the same moment.
    With `dock` in `start`, these programs are in the dock, and with `icons`, the files on the desktop have these places.
    With `first`, somebody begins before the request is over, see `at_once`.
    """
    folder.mkdir(parents=True)
    rng = luck(row, seed)
    pictures: dict[int, Image.Image] = {}
    hands: list[Pace] = []
    ended: list[str] = []
    pointer = [rng.randrange(200, SIZE[0] - 200), rng.randrange(200, SIZE[1] - 200)]
    after = rng.randint(*(LONG_AFTER if rng.random() < LONG else AFTER))
    lines, further, points, before = said_later(row, rng), [line for line in row.get("lines", ()) if "goal" in line], row.get("points"), row.get("as_before", {})
    # What happens by chance from unit to unit does not change what the person does next.
    pace = random.Random(rng.random())
    with Desktop(Ubuntu(for_training=True)) as desktop:
        # What the desktop is set to is compared with this at the end, so the dock is filled first.
        fill_dock(desktop, row, seed)
        started = Started(desktop, row | {"goal": further[-1]["goal"]} if further else row, worlds)
        order = [program for program, icon in dock.icons(desktop).items() if icon.own and program.endswith(".desktop")]
        with Eyes(desktop) as eyes:
            if icons := row["start"].get("icons"):
                eyes.ask("arrange", icons=icons)
                calm(desktop)
            app = eyes.look()["app"]
            clothes = before["dress"] if before else row["dress"] if points or row.get("look") else dress(rng, app, steps_of(row)) | row.get("dress", {}) if app and "commands" not in row else {}
            if clothes:
                eyes.ask("dress", **clothes)
                calm(desktop)
            if things := row["start"].get("things"):
                eyes.ask("choose", things=things)
                calm(desktop)
            person = somebody(row, eyes, catalog, rng, **options)
            person.planned, person.ways = ([], person.ways) if points or "commands" in row else plan(rng, row, person.routes, person.ways)
            person.habit = 0 if row.get("by") else HABIT
            planned = [*person.planned]
            begun = [w["title"] for w in dialogs(person.now)]

            def program(session: episode.Session) -> None:
                if points:
                    hands.append(Series(session, codec, pace, person, lambda who: who.point(points[0]), grid(*pointer), lines=lines, points=points))
                    ended.append(play(hands[0], session, pictures, after=after))
                    return
                moves = lambda who: who.find(row) if "effect" in row else who.talk(row) if lines else who.task(row)
                hands.append(Pace(session, codec, pace, person, moves, grid(*pointer), rng.random() < MOVED_BEFORE and not row.get("look"), rng.randint(1, after - 1) if not lines and rng.random() < MOVED_AFTER else 0, lines, at_once(row)))
                ended.append(play(hands[0], session, pictures, after=after))

            desktop.act({"type": "computer.move", "at": pointer})
            calm(desktop)
            more = tuple(Line(line.get("kind", "ask"), line["text"], None) for line in lines)
            task = Talk(row["id"], row["app"], row["lang"], "", row["request"], desktop.app, lambda obs: True, lambda obs: [], more=more)
            said = {row["request"]: later(clips[0], rng, before.get("speaks"))} | {line["text"]: clip for line, clip in zip(lines, clips[1:])}
            episode.play(task, desktop, program, folder / "log.jsonl", clips=said, limit=LIMIT_SECONDS)
            opened = [w["title"] for w in dialogs(eyes.look()) if w["title"] not in begun]
        verdict = started.look()
    for number, picture in pictures.items():
        picture.save(folder / f"{number}.png", compress_level=1)
    log = eventlog.load(folder / "log.jsonl")
    out = {
        "task": row["id"], "request": row["request"], "ended": "finish" if hands[0].leaves <= hands[0].unit else ended[0] if ended else "limit", "done": verdict["done"], "missing": verdict["missing"], "unasked": verdict["unasked"], "problem": hands[0].problem,
        "right": as_expected(row, opened, verdict["changed"]) if "effect" in row else verdict["done"], "opened": opened, "changed": [*verdict["changed"]][:20], "missed": hands[0].missed, "clothes": clothes, "dock": order, "seconds": log.all("end")[0]["t"], "pointer": log.header["pointer"], "log": eventlog.check(log), "notes": hands[0].notes, "slips": [n["slip"] for n in hands[0].notes.values() if n.get("slip")], "planned": planned, "seed": seed,
    }
    (folder / "result.json").write_text(json.dumps(out, ensure_ascii=False) + "\n", encoding="utf-8")
    return out
