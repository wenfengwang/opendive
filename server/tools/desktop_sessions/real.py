"""Does again in real software, at the pace of the model, what an open vision model has done there one still screen at a time (../teacher).

Nothing tells this program what is on the screen, so it goes by the pictures that the other model was shown. An action goes out only once the
screen looks as it did then, above all at the point where the action goes. The other rules are those of program.py. What has changed in the files
is looked up when everything is over, because a look into LibreOffice takes the keyboard away from it.

If the user says more, the other model has heard each line after a certain step (midway.py). Here all steps before that one are made before a word
tells that something is off, and the others once the user has finished.
"""

import gzip
import json
import math
import random
import re
import time
import tomllib
from collections.abc import Callable, Iterable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from itertools import chain, pairwise, takewhile
from pathlib import Path
from typing import Any

import numpy as np
from closed_loop.apps import Ubuntu
from desktops import episode
from desktops.desktop import Desktop
from desktops.voice import Clip
from native_eval.play import play
from PIL import Image
from sd_server import eventlog
from sd_server.native.format import Action, Click, Codec, Drag, Hover, Press, Reply, Scroll, TypeText, action_from_json, to_grid, to_pixel
from ubuntu_tasks import desk

from .made import ADDING, Line, Talk, turning
from .midway import Finished, at_last
from .program import AMID_SECONDS, BETWEEN_SECONDS, FINISH, LOOK_SECONDS, PHASE, SPARE, STUCK, Program
from .record import later
from .replay import detours

LIMIT_SECONDS, UNDO_LIMIT_SECONDS, WRITE_SECONDS = 240.0, 60.0, 20.0
# The clock of the desktop is above this.
TOP = 40
CURSOR_WIDTH = 4
# Tool tips and lists that have been opened by accident may differ, but not what an action goes to.
MOST, MOST_NEAR, NEAR = 0.05, 0.25, (40, 16)
# To leave out a move takes a screen that is nearly the same as after it, and so does it to go on after a wrong menu.
MOST_AHEAD, MOST_LEFT_OUT = 0.01, 3
# After a look at a wrong page of the settings, most of the window is different.
MOST_ASTRAY = 0.35
# Something may light up or a hint may show after a step that brings nothing. Nobody can know at once that this was all, so it takes this many units until the next step.
MOST_DEAD, DEAD_WAITS = 0.01, (1, 5)
# An application may take this many units to open.
PATIENCE = 20
# These have an effect that the screen does not show, or only much later, and so have the entries of a menu that do the same.
UNSEEN, UNSEEN_ENTRY = ("ctrl+c", "ctrl+x", "ctrl+s", "ctrl+shift+c", "ctrl+d"), re.compile(r"\b(copy|cut|save|bookmarks?)\b", re.IGNORECASE)
SAME_PLACE = 5
SAVE, SAVING = Press("ctrl+s"), re.compile(r"\bsave\b|保存|存盘", re.IGNORECASE)
BOOKMARK = Press("ctrl+d")
# A new name for a file, with its ending, and how somebody gets to the field for it and empties that.
NAMED, RENAME, EMPTIES = re.compile(r"(.+?)(\.tar)?\.[A-Za-z][A-Za-z0-9]{1,4}"), re.compile(r"\brename\b", re.IGNORECASE), (Press("ctrl+a"), Press("backspace"), Press("delete"))
# The buttons of the programs are left of this.
DOCK = 36
# So long a step may take while the user begins to speak. The word that calls it off must not come before the last one.
SLOW_SECONDS = 2.0
# The menus of LibreOffice, by their distance from the left. Its windows fill the desktop, so they are always there.
MENUS = {"file": 45, "edit": 69, "view": 92, "insert": 118, "format": 150}
MENUS_OF = {
    "scalc": MENUS | {"styles": 180, "sheet": 211, "data": 237, "tools": 263, "window": 296},
    "swriter": MENUS | {"styles": 180, "table": 211, "tools": 263, "window": 296},
    "simpress": MENUS | {"slide": 181, "tools": 250, "window": 284},
}
MENU_ROW, MENU_NEAR = 68, 7
WRONG_MENUS = tomllib.loads((Path(__file__).parent / "wrong_menus.toml").read_text(encoding="utf-8"))
# The pages at the side of the settings, by how far down they are. Only the distance from one to another counts, because the window may be anywhere.
PAGES = {
    "settings": {"Network": 212, "Background": 303, "Appearance": 348, "Notifications": 393, "Search": 438, "Multitasking": 483, "Privacy": 574, "Online Accounts": 619, "Sharing": 664, "Sound": 710,
                 "Power": 755, "Displays": 800, "Mouse & Touchpad": 845, "Keyboard": 890, "Color": 1025, "Region & Language": 1071, "Accessibility": 1116, "Users": 1161, "Default Applications": 1206,
                 "Date & Time": 1251, "About": 1296},
    "browser": {"You and Google": 345, "Autofill and passwords": 385, "Privacy and security": 425, "Performance": 465, "AI innovations": 505, "Appearance": 545, "Search engine": 585, "Default browser": 625,
                "On startup": 665, "Languages": 722, "Downloads": 762, "Accessibility": 802, "System": 842},
}
AT_THE_SIDE = re.compile(r"^(?!.*\bscroll).*\b(side ?bar|left (panel|pane|menu|side)|navigation)\b", re.IGNORECASE)
# A page can be opened if its words are there, on the same ground as those of the right one. The page that is open now has another ground.
ENTRY, SAME_GROUND, GROUND, WORDS, EDGE = (60, 13), 12, 0.6, 0.02, 0.3
# In a narrow window the pages of the browser settings are behind a button, and gone again once one is open.
DRAWER = re.compile(r"\bhamburger\b|\bmenu (icon|button)\b", re.IGNORECASE)
WRONG_PAGES = tomllib.loads((Path(__file__).parent / "wrong_pages.toml").read_text(encoding="utf-8"))


@dataclass(frozen=True)
class Move:
    """`screen` is what was there before the action. The second action of a step has none. `unseen` is whether its effect may not show,
    `menu` is the menu that it opens, and `wrong` is whether that is only a look, because the function isn't there.
    `dead` says why the action brings nothing, if that is what it is there for, and `helps` what does in the end (dead.py).
    `step` is the step of the other model that it belongs to, and `part` how many lines the user has said after the request before it comes.
    `final` is whether it can't be taken back, so that it has to wait for a second of silence."""

    action: Action
    screen: np.ndarray | None
    about: str = ""
    unseen: bool = False
    menu: str = ""
    wrong: bool = False
    dead: str = ""
    helps: str = ""
    step: int = 0
    part: int = 0
    final: bool = False


def moves(folder: Path, request: str, app: str) -> list[Move]:
    """The actions of one run, the last of them the one that ended it. No file is saved if the request does not ask for that. A step without a picture goes with any screen."""
    out = []
    for row in map(json.loads, (folder / "steps.jsonl").read_text(encoding="utf-8").splitlines()):
        at = folder / f"{row['step']}.png"
        for number, action in enumerate(map(action_from_json, row["actions"])):
            screen = None
            if not number and at.exists():
                with Image.open(at) as picture:
                    screen = np.asarray(picture.convert("RGB"))
            unseen = action.keys in UNSEEN if isinstance(action, Press) else isinstance(action, Click) and bool(UNSEEN_ENTRY.search(f"{row['sentence']} {row['element']}"))
            out.append(Move(action, screen, row["sentence"] or row["element"], unseen, menu(action, app), step=row["step"], final=row.get("final", False)))
    return directly([move for move in out if move.action != SAVE or SAVING.search(request)], app)


def directly(moves: Sequence[Move], app: str) -> list[Move]:
    """The same moves without two habits of the other model that somebody could learn from it.

    - It clicks once what it then clicks twice.
    - It types a new name with the ending. In the field the old name is selected without that, so the ending is there twice, and it types everything again. Only the name is enough.
    """
    out: list[Move] = []
    number = 0
    while number < len(moves):
        move, before = moves[number], out[-1] if out else None
        if before and isinstance(move.action, Click) and move.action.count == 2 and isinstance(before.action, Click) and before.action.count == 1 and same_place(before.action, move.action):
            move = replace(move, screen=out.pop().screen)
        elif before and app not in MENUS_OF and (before.action == Press("f2") or isinstance(before.action, Click) and RENAME.search(before.about)) and isinstance(move.action, TypeText):
            still = [*takewhile(lambda other: isinstance(other.action, TypeText) or other.action in EMPTIES or isinstance(other.action, Click) and other.action.button == "left", moves[number + 1:])]
            again = [at for at, other in enumerate(still, 1) if other.action == move.action]
            if again and (name := NAMED.fullmatch(move.action.text)):
                move, number = replace(move, action=TypeText(name[1])), number + again[-1]
        out.append(move)
        number += 1
    return out


def same_place(one: Click, other: Click) -> bool:
    return one.button == other.button and math.dist(one.point, other.point) <= SAME_PLACE


def in_parts(moves: Sequence[Move], cuts: Sequence[Mapping[str, Any]]) -> tuple[list[Move], list[int]]:
    """The moves with the number of lines that come before them, and after how many moves the user begins to say each line. If everything was done by then, somebody has said so."""
    out: list[Move] = []
    begins: list[int] = []
    for part, (since, until) in enumerate(pairwise([0, *(each["ends"] for each in cuts), math.inf])):
        out += [replace(move, part=part) for move in moves if since < move.step <= until]
        if part < len(cuts):
            if cuts[part]["over"]:
                out.append(Move(FINISH, next(move.screen for move in moves if move.step > until), part=part))
            begins.append(sum(move.step <= cuts[part]["begins"] for move in out))
    return out, begins


def simple(action: Action) -> bool:
    return isinstance(action, Click) and (action.button, action.count) == ("left", 1) and action.point[0] >= DOCK


def unready(move: Move) -> bool:
    """Whether a list lies over the window after it, so that the next click only closes this list."""
    return bool(DRAWER.search(move.about)) or isinstance(move.action, Click) and move.action.button != "left"


def menu(action: Action, app: str) -> str:
    """The menu of LibreOffice that an action opens."""
    if not isinstance(action, Click) or action.button != "left" or abs(action.point[1] - MENU_ROW) > MENU_NEAR:
        return ""
    return next((name for name, x in MENUS_OF.get(app, {}).items() if abs(action.point[0] - x) <= MENU_NEAR), "")


def astray(moves: Sequence[Move], row: Mapping[str, Any], number: int, rng: random.Random) -> list[Move]:
    """The same moves, but before the first menu is opened, up to `number` wrong ones are, one after the other, and each is closed again.
    If the function has been found without a menu, nothing is added. In the settings it is the same with the pages, but those need not be closed,
    and the request must not name the right one."""
    if row["app"] in PAGES:
        return elsewhere(moves, row, number, rng)
    wrong = WRONG_MENUS.get(row["app"], {}).get("+".join(row["functions"]), "").split()
    opened = [move.menu for move in moves]
    left = [name for name in wrong if name not in opened]
    if not {*opened} - {*wrong, "file", "window", ""}:
        return [*moves]
    entry = next(number for number, name in enumerate(opened) if name and (name in wrong or name not in ("file", "window")))
    looks = []
    for name in (left[place] for place in sorted(rng.sample(range(len(left)), min(number, len(left))))):
        look = Click((MENUS_OF[row["app"]][name], MENU_ROW))
        looks += [Move(look, moves[entry].screen, f"Open the {name} menu.", menu=name, wrong=True), Move(Press("escape"), None, f"Close the {name} menu.")]
    return [*moves[:entry], *looks, *moves[entry:]]


def elsewhere(moves: Sequence[Move], row: Mapping[str, Any], number: int, rng: random.Random) -> list[Move]:
    pages, functions = PAGES[row["app"]], {re.split("[,:]", name)[0]: name for name in reversed(row["functions"])}
    named = [first(pages, move.about) if AT_THE_SIDE.search(move.about) else "" for move in moves]
    entry = next((at for at, move in enumerate(moves) if named[at] in functions and move.screen is not None and simple(move.action) and not (at and unready(moves[at - 1]))), None)
    if entry is None or re.search(WRONG_PAGES["said"][named[entry]], row["request"], re.IGNORECASE):
        return [*moves]
    screen, (x, y) = moves[entry].screen, moves[entry].action.point
    height, width = screen.shape[:2]
    down = {page: to_pixel(y, height) + at - pages[named[entry]] for page, at in pages.items()}
    left = [page for page in WRONG_PAGES[row["app"]].get(functions[named[entry]], []) if page not in {*functions, *named} and listed(screen, to_pixel(x, width), down[page], to_pixel(y, height))]
    looks = [Move(Click((x, to_grid(down[page], height))), screen, f"Click on {page} in the left sidebar.", menu=page, wrong=True)
             for page in (left[place] for place in sorted(rng.sample(range(len(left)), min(number, len(left)))))]
    return [*moves[:entry], *looks, *moves[entry:]]


def first(names: Iterable[str], text: str) -> str:
    """The name that comes first in the text."""
    return min((name for name in names if name.lower() in text.lower()), key=lambda name: text.lower().index(name.lower()), default="")


def listed(screen: np.ndarray, x: int, y: int, right: int) -> bool:
    """Whether there is an entry of the same list at `y` as at `right`: words on the same ground, which ends at the same place on the left."""
    across, down = ENTRY
    if not TOP + down <= y < screen.shape[0] - down:
        return False
    here, there = (screen[at - down:at + down, :x + across].astype(int) for at in (y, right))
    colors, counts = np.unique(there[:, max(0, x - across):].reshape(-1, 3), axis=0, return_counts=True)
    ground, other = ((np.abs(part - colors[counts.argmax()]) <= SAME_GROUND).all(axis=2) for part in (here, there))
    ends = [max(np.flatnonzero(part[:, :x].mean(axis=0) < EDGE), default=-1) for part in (ground, other)]
    return GROUND <= ground[:, max(0, x - across):].mean() <= 1 - WORDS and abs(ends[0] - ends[1]) <= 2


def changes(before: np.ndarray, after: np.ndarray) -> np.ndarray:
    """Which points below the clock differ."""
    return (before[TOP:] != after[TOP:]).any(axis=2)


def wide(points: np.ndarray) -> bool:
    """Whether this is more than a blinking cursor. In large letters it is large, too, but it is always thin."""
    across = np.flatnonzero(points.any(axis=0))
    return bool(across.size) and bool(across[-1] - across[0] >= CURSOR_WIDTH)


def points(action: Action) -> list[tuple[int, int]]:
    return [action.point] if isinstance(action, Click | Hover) else [action.start, action.end] if isinstance(action, Drag) else []


@dataclass
class Step:
    """`screen` is what this program saw before the move, `blinking` is where that never stands still, and `at` is the time by the clock.
    `state` is the same number whenever the files and the settings are the same."""

    move: Move
    screen: np.ndarray
    blinking: np.ndarray
    at: float = 0.0
    state: int = 0
    units: list[int] = field(default_factory=list)


def differ(one: Step, other: Step) -> np.ndarray:
    return changes(one.screen, other.screen) & ~(one.blinking | other.blinking)


def in_vain(steps: Sequence[Step]) -> list[int]:
    """The steps that nobody would miss, by their number. The last step ends the run, or it is the first one after the user has said something else.
    What it does then says nothing about the steps before it.

    - Nothing was different after them.
    - They led away from a screen to which a later step came back. The step that came back is not one of them.
    - What they changed was gone after the next step, which went elsewhere. Often that is just the name of a button that shows under the pointer.
    - They typed something that was typed over at once, or clicked once what the next step clicked twice.
    - They put the cursor into a text, and the next step put it elsewhere.
    - They opened a menu that the next step closed again, or left for another menu.
    - They only looked around before the end.
    - They should have marked a folder, but nothing has changed until this was done again.

    A step that changed a file or a setting is none of them, unless that was put back, even if the screen looks as before.
    """
    places: list[int] = []
    since = 0
    for number, step in enumerate(steps):
        back = next((earlier for earlier in reversed(range(since, number)) if steps[earlier].state == step.state and not wide(differ(steps[earlier], step))), None)
        # A click may have moved nothing but the cursor in a text.
        places.append(number if back is None or back == number - 1 and differ(steps[back], step).any() else places[back])
        if step.move.unseen:
            since = number + 1
    actions = [step.move.action for step in steps]
    lasts = [step.state != following.state and step.state not in {later.state for later in steps[number + 1:]} for number, (step, following) in enumerate(pairwise(steps))]
    useful = [step.move.unseen or last or isinstance(action, Hover) and isinstance(following, Scroll) for step, last, action, following in zip(steps, lasts, actions, actions[1:])]
    out = {*detours(places, range(len(places)), useful)}
    marks = [number for number, action in enumerate(actions) if action == BOOKMARK]
    out |= {number for number, following in pairwise(marks) if steps[number].state == steps[following].state != steps[-1].state}
    for number, (action, following, third) in enumerate(zip(actions, actions[1:-1], actions[2:])):
        if useful[number]:
            continue
        if isinstance(action, TypeText):
            over = following == Press("ctrl+a") and (isinstance(third, TypeText) or third in (Press("backspace"), Press("delete")))
        elif isinstance(action, Click) and isinstance(following, Click) and math.dist(action.point, following.point) <= SAME_PLACE:
            over = (action.count, following.count) == (1, 2)
        elif isinstance(action, Click) and action.button == "right" and following == Press("escape"):
            over = True
        else:
            over = passing(*steps[number:number + 3])
        if over:
            out.add(number)
    kept = [number for number in range(len(steps)) if number not in out]
    for number, following, third in zip(kept, kept[1:], kept[2:]):
        if all(isinstance(actions[one], Click) and moved_the_cursor(steps[one], steps[after]) for one, after in ((number, following), (following, third))):
            out.add(number)
    out |= {number for number, following in zip(kept, kept[1:-1]) if steps[number].move.menu and steps[following].move.menu not in ("", steps[number].move.menu)}
    if actions[-1:] == [FINISH]:
        out |= {*takewhile(lambda number: isinstance(actions[number], Hover | Scroll), reversed(range(len(steps) - 1)))}
    return sorted(number for number in out if not lasts[number])


def moved_the_cursor(before: Step, after: Step) -> bool:
    changed = differ(before, after)
    return bool(changed.any()) and not wide(changed)


def passing(before: Step, after: Step, later: Step) -> bool:
    """Whether everything that the first step changed looks as before once the next step has gone to another place."""
    changed = differ(before, after)
    rows, columns = np.nonzero(changed)
    width = changed.shape[1]
    height = changed.shape[0] + TOP
    aims = [(to_pixel(x, width), to_pixel(y, height) - TOP) for x, y in points(after.move.action)]
    if not aims or not len(rows) or any(columns.min() <= x <= columns.max() and rows.min() <= y <= rows.max() for x, y in aims):
        return False
    return not wide(differ(before, later) & changed)


def shares(other: np.ndarray, action: Action) -> tuple[float, float]:
    """How much of the screen is not as it should be, and how much just around the points of the action."""
    height, width = other.shape
    near = [other[max(0, y - NEAR[1]):y + NEAR[1], max(0, x - NEAR[0]):x + NEAR[0]] for x, y in ((to_pixel(x, width), to_pixel(y, height + TOP) - TOP) for x, y in points(action))]
    return round(float(other.mean()), 4), round(max((float(part.mean()) for part in near if part.size), default=0.0), 4)


class Again(Program):
    """`moves` is what to do. `seen` has the files and the settings each time that they changed, if that is known. The units of a step
    that was in vain get a mark in `notes`, and so do those of the steps after the last change.

    `begins` says after how many moves the user begins to say each further line, and `spoken` when that was and when it was over."""

    def __init__(self, *args: Any, moves: Sequence[Move], begins: Sequence[int] = (), **options: Any):
        super().__init__(*args, **options)
        self.moves, self.begins = moves, begins

    def start(self) -> None:
        super().start()
        self.todo, self.missed, self.compared = [*self.moves], 0, {}
        self.spoken: list[tuple[float, float]] = []
        self.done: list[Step] = []
        self.moving = self.blinking = np.False_
        self.seen: list[dict[str, Any]] = []

    def summary(self) -> dict[str, Any]:
        dead = [number for number, step in enumerate(self.done) if step.move.dead]
        if self.done and self.done[-1].move.action == FINISH:
            begins = [sum(step.move.part < part for step in self.done) for part in range(len(self.begins) + 1)]
            late = [number for number, step in enumerate(self.done[:-1]) if self.seen and step.at > self.seen[-1]["at"] and (not self.begins or number >= begins[-1] and self.seen[-1]["at"] > self.done[begins[-1]].at)]
            states = [{name: value for name, value in now.items() if name != "at"} for now in self.seen]
            for step in self.done:
                step.state = states.index(states[max(sum(now["at"] <= step.at for now in self.seen) - 1, 0)]) if states else 0
            wrong = {number for number, step in enumerate(self.done) if step.move.wrong}
            # What was done for a wish that has been taken back since was not in vain.
            ends = [end + (self.done[end - 1].move.action != FINISH) for end in (*begins[1:], len(self.done))]
            vain = {begin + number for begin, end in zip(begins, ends) for number in in_vain(self.done[begin:end])}
            for unit in (unit for number in {*vain, *late} - {number + 1 for number in wrong} | wrong | {*dead} for unit in self.done[number].units):
                self.notes[unit] = self.notes.get(unit, {}) | {"detour": True}
            for step, following in ((self.done[number], self.done[number + 1]) for number in dead):
                self.notes |= {unit: {"learn": False} for unit in range(step.units[-1] + 1, following.units[0])}
        first = self.done[dead[0]].move if dead else None
        changed = [round(float(differ(*self.done[number:number + 2]).mean()), 5) for number in dead if number + 1 < len(self.done)]
        return {"compared": self.compared, "astray": [step.move.menu for step in self.done if step.move.wrong],
                **({"dead": {"why": first.dead, "times": len(dead), "helps": first.helps, "changed": changed}} if first else {})}

    def went(self, action: Action) -> None:
        super().went(action)
        if self.done and self.done[-1].move.dead:
            self.waits = self.rng.randint(*DEAD_WAITS)

    def answer(self) -> Reply:
        """What was asked for first is off as soon as a word tells so, and by then all of its moves have to be made."""
        line, is_open = self.line, self.open
        if self.listen():
            if self.left or any(move.part < line for move in self.todo):
                return self.give_up()
            if is_open:
                self.notes[self.unit] = {"learn": False}
        return self.next() if self.free() else Reply()

    def give_up(self) -> Reply:
        """Whatever the user would still say, nobody will use this run."""
        self.session.over.set()
        return Reply(action=STUCK)

    def take_in(self, heard: int) -> None:
        super().take_in(heard)
        self.waits = 0

    def let_speak(self) -> None:
        """Settles when the user says the next line, once the moves before it have had their effect."""
        user, unit, now = self.session.user, self.settings.unit_seconds, time.monotonic()
        if self.asked == self.line or self.line > len(self.begins) or len(self.moves) - len(self.todo) < self.begins[self.line - 1]:
            return
        *before, line = (user.clips[line].words for line in episode.lines(self.session.task)[: self.line + 1])
        clip, kind, least = user.clips[episode.lines(self.session.task)[self.line]], self.session.task.more[self.line - 1].kind, 0.0
        if kind not in ADDING:
            left = sum(len(self.pieces(move.action)) for move in self.todo if move.part < self.line)
            least = left * SLOW_SECONDS + line[0]["t"] - line[turning(kind, [word["text"] for word in line], [word["text"] for word in chain(*before)]) - 1]["end"]
        while True:
            at = now + max(self.rng.uniform(*(BETWEEN_SECONDS if self.over else AMID_SECONDS)), least + self.rng.random()) - line[0]["t"]
            if PHASE[0] <= (at + clip.asked - self.session.voice.zero) / unit % 1 <= PHASE[1]:
                break
        self.asked = self.line
        self.spoken.append((time.time() - now + at + line[0]["t"], time.time() - now + at + clip.asked))
        self.session.desktop.annotate(next_line=(self.line, at))

    def pieces(self, action: Action) -> list[Action]:
        return self.codec.cut_text(action.text, spare=SPARE) if isinstance(action, TypeText) else [action]

    def alive(self) -> bool:
        """Whether the last step should have brought nothing, but something has happened."""
        return bool(self.done) and bool(self.done[-1].move.dead) and changes(self.done[-1].screen, self.screen).mean() > MOST_DEAD

    def back(self) -> bool:
        """Whether the screen is as it was, if the last step has closed a wrong menu. What the pointer was on before is no longer lit up, and a toolbar may only now show where the cursor is.
        Whether anything has changed in the files is looked up in the end."""
        closed = len(self.done) > 1 and self.done[-2].move.wrong and self.done[-1].move.action == Press("escape")
        return not closed or changes(self.done[-2].screen, self.screen).mean() <= MOST_AHEAD

    def still(self) -> bool:
        """Whether nothing moves any more. The frame of a text on a slide keeps blinking, always at the same points."""
        time.sleep(LOOK_SECONDS)
        moving = changes(self.screen, self.session.desktop.screen().pixels)
        if not wide(moving):
            return True
        if not (wide(moving ^ self.moving) and wide(moving ^ self.blinking)):
            self.blinking = moving
            return True
        self.moving = moving
        return False

    def ahead(self) -> int | None:
        """How many moves to leave out before one that goes with the screen. While a program was slow to open, the other model may have tried more
        than it takes, and this time the program is there at once."""
        moved_on = bool(self.done) and changes(self.done[-1].screen, self.screen).mean() > MOST
        most = MOST_ASTRAY if self.done and self.done[-1].move.wrong else MOST
        for number, move in enumerate(self.todo[:MOST_LEFT_OUT + 1 if moved_on else 1]):
            if move.part != self.todo[0].part:
                break
            if move.screen is not None:
                far, near = shares(changes(self.screen, move.screen) & ~self.blinking, move.action)
                fits = far <= (MOST_AHEAD if number else most) and near <= MOST_NEAR
                if fits or not number:
                    self.compared[self.unit] = far, near
                if fits:
                    return number
            elif not number:
                return 0
            if move.unseen:
                break
        return None

    def next(self) -> Reply:
        if not self.still():
            return Reply()
        if self.waits and not isinstance(self.done[-1].move.action, Hover) and (self.done[-1].move.dead or not wide(changes(self.shown, self.screen) & ~self.blinking)):
            self.waits -= 1
            return Reply()
        if self.alive():
            return self.give_up()
        if not self.left:
            self.let_speak()
            if self.todo[0].part >= self.line:
                # Nothing is left to do of what was asked for so far, but nobody can know yet that this is so, unless the user only adds something.
                self.notes[self.unit] = {"held": True} if self.speaking and self.clear == math.inf else {"learn": False}
                return Reply()
            left_out = self.ahead() if self.back() else None
            if left_out is None:
                self.missed += 1
                return self.give_up() if self.missed == PATIENCE else Reply()
            self.missed = 0
            del self.todo[:left_out]
            if (self.todo[0].final or self.todo[0].action == FINISH) and not self.quiet():
                self.notes[self.unit] = {"held": True}
                return Reply()
            move = self.todo.pop(0)
            self.done.append(Step(move, self.screen, self.blinking, time.time()))
            self.notes[self.unit] = {"about": move.about} | ({"mark": {"undo": False}} if move.final else {})
            self.left = [Reply(action=piece) for piece in self.pieces(move.action)]
        self.done[-1].units.append(self.unit)
        return self.left.pop(0)


def judge(started: desk.Started, folder: Path, on_the_way: Sequence[dict[str, Any]] = ()) -> dict[str, Any]:
    """What has changed in the end, and what was changed on the way and taken back. The folder keeps what the checker read, so that it can judge the run again.
    `on_the_way` has what may be different for a while, because it was wanted then."""
    ask, seen = desk.inside, []

    def inside(desktop: Desktop, command: str, /, **more: Any) -> dict[str, Any]:
        seen.append(ask(desktop, command, **more))
        return seen[-1]

    desk.inside = inside
    try:
        last = started.look()
    finally:
        desk.inside = ask
    started.ways = [*started.ways, *on_the_way]
    with gzip.open(folder / "looks.json.gz", "wt", encoding="utf-8") as file:
        json.dump({"begun": started.begun, "now": seen}, file, ensure_ascii=False)
    return {"done": last["done"], "harm": [*dict.fromkeys(last["unasked"] + past(started))], "unasked": last["unasked"], "missing": last["missing"], "changed": last["changed"]}


def written_down(started: desk.Started, folder: Path) -> list[dict[str, Any]]:
    """What has changed and when, with the last change. A desktop that has a lot to do is slow to write down what it sees. The folder keeps it."""
    now = desk.inside(started.desktop, "look", copy=[], **started.also)
    end = time.monotonic() + WRITE_SECONDS
    while time.monotonic() < end:
        seen = desk.inside(started.desktop, "seen")["seen"]
        if seen and all(now[name] == value for name, value in seen[-1].items() if name != "at"):
            with gzip.open(folder / "seen.json.gz", "wt", encoding="utf-8") as file:
                json.dump(seen, file, ensure_ascii=False)
            return seen
        time.sleep(LOOK_SECONDS)
    raise TimeoutError("nobody has written down the last change")


def past(started: desk.Started) -> list[str]:
    """LibreOffice may not answer while a dialog is open. Nobody knows then what has been changed, so nobody should use the run."""
    pool = ThreadPoolExecutor(1)
    try:
        return pool.submit(started.past).result(UNDO_LIMIT_SECONDS)
    except (TimeoutError, RuntimeError, ValueError) as problem:
        return [f"unknown: {type(problem).__name__} {problem}"[:300]]
    finally:
        pool.shutdown(wait=False)


def moments(row: dict[str, Any], progress: Finished, spoken: Sequence[tuple[float, float]], seen: Sequence[dict[str, Any]]) -> list[str]:
    """The lines whose words do not fit what is done when the user says them."""
    out = []
    for number, (line, times) in enumerate(zip(row["lines"], spoken)):
        if line["kind"] not in ADDING:
            done = [progress.counts([now for now in seen if now["at"] <= max(at, seen[0]["at"])][-1])[number] for at in times]
            if {*done} != {line["when"]["done"]}:
                out.append(f"line {number + 1} comes after {done[0]} and is over after {done[1]} changes instead of {line['when']['done']}")
    return out


def record(row: dict[str, Any], worlds: Path, folder: Path, clips: Sequence[Clip], codec: Codec, seed: int, *, worker: Callable[..., Program], agent: str, after: int) -> dict[str, Any]:
    """The folder gets the log and the pictures the model would have been given. `row` is a task of ubuntu_tasks, and `clips` has the request and then each further line."""
    folder.mkdir(parents=True)
    rng = random.Random(f"{seed}/{folder.name}")
    pictures: dict[int, Image.Image] = {}
    programs, ended = [], []

    def work(session: episode.Session) -> None:
        programs.append(worker(session, codec, rng, (0, 0)))
        ended.append(play(programs[0], session, pictures, after=after))

    work.__name__ = agent
    lines = row.get("lines", ())
    with Desktop(Ubuntu(for_training=True)) as desktop:
        started = desk.Started(desktop, at_last(row) if lines else row, worlds)
        task = Talk(row["id"], "", row["lang"], "", row["request"], desktop.app, lambda obs: True, lambda obs: [], more=tuple(Line(line["kind"], line["text"], None) for line in lines))
        said = {row["request"]: later(clips[0], rng)} | {line["text"]: clip for line, clip in zip(lines, clips[1:])}
        episode.play(task, desktop, work, folder / "log.jsonl", clips=said, limit=LIMIT_SECONDS * (1 + len(lines)))
        if row["app"] in ("files", "settings"):
            programs[0].seen = written_down(started, folder)
        progress = Finished(started, row, worlds) if lines else None
        verdict = judge(started, folder, progress.all) | {"misplaced": moments(row, progress, programs[0].spoken, programs[0].seen)} if progress else judge(started, folder)
    for number, picture in pictures.items():
        picture.save(folder / f"{number}.png", compress_level=1)
    log = eventlog.load(folder / "log.jsonl")
    return {"task": row["id"], "lines": [row["request"], *(line["text"] for line in lines)], **verdict, "ended": ended[0] if ended else "limit", "seconds": log.all("end")[0]["t"],
            "pointer": log.header["pointer"], **programs[0].summary(), "notes": programs[0].notes, "log": eventlog.check(log)}
