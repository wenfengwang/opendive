"""Makes the moves of person.py at the pace of the model, in the place of the model, so that the log shows what the model should do.

It works in units of one second. The first action goes out in the unit in which the request ends, the next one in the unit that brings the
result and the changed screen, or one to three units later if the screen is still the same. As long as much of the screen moves, no action goes out.
Sometimes it is late without any reason, and those units are not to be learned.
"""

import math
import random
import re
import time
from collections.abc import Callable, Sequence
from itertools import chain
from typing import Any

import numpy as np
from desktop_sessions.made import TAKING_BACK, turning
from desktops.episode import Session
from PIL import Image
from sd_server.native.format import Action, Click, Codec, Drag, Hover, Point, Press, Reply, Result, Scroll, Status, TypeText, to_commands, to_pixel
from sd_server.native.stream import Step

from .eyes import Row
from .person import SIZE, Move, Moves, Person, Stuck, grid, steps_in

# How long an action of a trained model left after the end of its unit (desktop_sessions/program.py).
DELAY = (0.18, 0.44)
QUIET_SECONDS = 0.15
CARET_PIXELS, CARET_WIDTH, CARET_HEIGHT, DARK = 80, 6, 8, 100
# The label with the name of the thing under the pointer has white letters on black. It is drawn this far below the pointer, and in a side bar more to the left than to the right.
LABEL_BELOW, LABEL_ASIDE, LABEL_WIDTH, LABEL_DARK, LABEL_LIGHT = (24, 60), 150, 30, 90, 200
SMALL = 8000
# What still moves after so many units blinks for ever.
LONGEST = 6
LITTLE = 0.03
WAITS = {1: 2, 2: 6, 3: 2}
LATE_AT_FIRST, LATE_LATER, LATE_UNITS = 0.15, 0.1, (1, 3)
QUIET_UNITS, NOTHING = (1, 5), 0.01
IN_VAIN = ("dead", "ignored")
SPARE = 0
# How long a click waits until its place is drawn, and how far around it something has to be seen.
EMPTY_UNITS, AROUND = 8, (70, 14)
STIR = (2, 5)
# Keys after which the picture is the same, although they have done something.
SILENT = {"f8", "shift+f8", "home", "end"}
# What is hard to take back, so it waits until everything has been said.
FOR_GOOD = re.compile("(?i)move|sort|paste|cut|merge|replace|protect|delete|clear|close|save")
# How long somebody waits before asking for the next thing.
NEXT_SECONDS = (1.0, 6.0)
# How long after the last effect somebody goes on speaking, and at which part of a second that is over.
AMID_SECONDS, INTO_SECONDS, PHASE = (0.0, 1.5), (0.0, 0.8), (0.1, 0.85)


def at_once(row: Row) -> list[Row]:
    """The parts of a request after which the work can begin, see `Pace`. The first step that is hard to take back and all after it wait for the whole request."""
    steps = [step for _, step in steps_in(row["goal"])]
    most = next((n for n, step in enumerate(steps) if FOR_GOOD.search(f"{step.get('command')} {step.get('name')}")), len(steps))
    parts = [part | {"steps": min(part["steps"], most)} for part in row.get("first", ())]
    return [part for part in parts if part["asks"] or part["steps"]]


def changes(before: np.ndarray, after: np.ndarray) -> np.ndarray:
    """Which points below the clock differ."""
    return (before[40:] != after[40:]).any(axis=2)


def moved(points: np.ndarray) -> bool:
    """Whether this is more than a blinking cursor."""
    columns = np.nonzero(points)[1]
    return len(columns) > CARET_PIXELS and np.ptp(columns) > CARET_WIDTH


def empty(picture: np.ndarray, point: Point) -> bool:
    """Whether everything around a point has the same color."""
    height, width = picture.shape[:2]
    (x, y), (far, high) = (to_pixel(point[0], width), to_pixel(point[1], height)), AROUND
    part = picture[max(0, y - high) : y + high, max(0, x - far) : x + far]
    return bool((part == part[0, 0]).all())


def lit(picture: np.ndarray, box: Sequence[float]) -> bool:
    """Whether an empty line shows the cursor, which blinks."""
    left, top, right, bottom = (max(0, round(edge)) for edge in box)
    dark = (picture[top:bottom, max(0, left - CARET_WIDTH) : right + CARET_WIDTH] < DARK).all(axis=2)
    return bool((dark.sum(axis=0) >= CARET_HEIGHT).any())


def named(before: np.ndarray, picture: np.ndarray, point: Point) -> bool:
    """Whether a label has come up below a point that says what is there. It can lie where the label of the last place was."""
    x, y = to_pixel(point[0], picture.shape[1]), to_pixel(point[1], picture.shape[0])
    old, new = (image[y + LABEL_BELOW[0] : y + LABEL_BELOW[1], max(0, x - LABEL_ASIDE) : x + LABEL_ASIDE] for image in (before, picture))
    dark = np.concatenate(([False], (new.max(axis=2) < LABEL_DARK).mean(axis=0) > 0.5, [False]))
    ends = np.flatnonzero(dark[1:] != dark[:-1])
    first, last = max(zip(ends[::2], ends[1::2]), key=lambda run: run[1] - run[0], default=(0, 0))
    return last - first > LABEL_WIDTH and bool((new[:, first:last].min(axis=2) > LABEL_LIGHT).any()) and bool((old != new)[:, first:last].any())


def same(before: Row, after: Row) -> bool:
    """Whether LibreOffice is as it was: the cursor, what is selected, the menus and the dialogs."""
    return all(before[k] == after[k] for k in ("title", "chosen", "undo")) and all(len(before[k]) == len(after[k]) for k in ("menus", "windows"))


def only_the_cursor(before: Row, after: Row) -> bool:
    """Whether nothing has happened in a text but that its cursor stands somewhere else. In the picture that is a thin line."""
    alone = [s["chosen"].get("from") and s["chosen"]["from"] == s["chosen"].get("to") for s in (before, after)]
    return bool(all(alone)) and before["chosen"]["from"] != after["chosen"]["from"] and same(before | {"chosen": after["chosen"]}, after)


def on_grid(box: Sequence[float]) -> list[int]:
    """A box of pixels on the grid of the model. Each whole point in it is inside of the thing."""
    (left, top, right, bottom), (width, height) = box, SIZE
    return [math.ceil(left * 1000 / width), math.ceil(top * 1000 / height), math.floor(right * 1000 / width), math.floor(bottom * 1000 / height)]


class Pace:
    """Answers one unit after the other, like the engine of a model.

    `notes` says more about units, by their number. `at` is where the pointer is at the start.

    With `before` the user turns the wheel before asking for anything, and with `after` that many units after the end. Nobody should do anything then.

    With `first`, the work begins before the request is over. Each part of it says after how many `words` somebody has asked for what is in `asks`: files and
    tabs that are to come up, and "close" for a dialog. The first `steps` can be done then too. All else waits until more has been said.

    `lines` are what the user says after the request. Each has its `text`, the `goal` that is wanted from then on, and `when` it is said: after so many
    `steps`, or if it says `into`, in the middle of the next one. From the word that tells that something is off until the end of the line nothing is done.
    """

    def __init__(self, session: Session, codec: Codec, rng: random.Random, person: Person, moves: Callable[[Person], Moves], at: tuple[int, int], before: bool = False, after: int = 0, lines: Sequence[Row] = (), first: Sequence[Row] = ()):
        self.session, self.codec, self.settings, self.rng, self.person, self.make, self.at = session, codec, codec.settings, rng, person, moves, at
        self.before, self.after, self.lines, self.first = before, after, lines, first
        self.notes: dict[int, Row] = {}
        self.missed: list[str] = []
        self.problem: str | None = None

    def start(self) -> None:
        self.unit, self.open, self.over = -1, False, False
        self.moves: Moves | None = None
        self.move: Move | None = None
        self.left: list[Action] = []
        self.whole, self.part = False, None
        self.late, self.waits, self.moving, self.waited, self.quiet, self.held, self.unlit, self.unnamed = self.lateness(LATE_AT_FIRST), 0, 0, 0, 0, 0, 0, 0
        self.moves_at = self.blinks_at = np.False_
        self.heard, self.called, self.clear = 0, 0, math.inf
        self.speaking, self.off, self.through, self.leaves = False, False, False, math.inf

    def lateness(self, share: float) -> int:
        return self.rng.randint(*LATE_UNITS) if not self.lines and (self.whole or not self.first) and self.rng.random() < share else 0

    def step(self, sound: np.ndarray, screen: Image.Image | None, result: Result | None, send: Callable[[Action], bool]) -> Step:
        begun = time.monotonic()
        self.unit += 1
        if screen is not None:
            self.screen = np.asarray(screen)
        if result:
            self.open = False
        if self.lines:
            self.listen()
        if self.unit >= self.leaves:
            # What was said last was not for the model, so it has nothing more to say.
            self.session.over.set()
        self.whole, self.part = self.asked(), self.told()
        action = None if self.open or self.over or self.off or not self.whole and not self.part else self.next()
        if self.before and self.unit == 0 or self.after and self.over and self.unit == self.ended + self.after:
            ticks = self.rng.randint(*STIR) * self.rng.choice((1, -1) if self.unit else (-1,))
            if box := self.person.document():
                # Above a field or a list the wheel changes what is chosen there.
                self.at = grid(*(self.rng.uniform(a + (b - a) / 5, b - (b - a) / 5) for a, b in zip(box[:2], box[2:])))
            for command in chain(to_commands(Hover(self.at), SIZE) if box else (), to_commands(Scroll("y", ticks), SIZE)):
                self.session.desktop.act(command)
            self.notes[self.unit] = {"stir": ticks}
        if action:
            time.sleep(max(0.0, begun + self.rng.uniform(*DELAY) - time.monotonic()))
            # A click that does nothing never reaches LibreOffice.
            send(Hover(self.at) if self.notes.get(self.unit, {}).get("slip") == "ignored" else action)
            self.at = action.point if isinstance(action, Click | Hover) else action.end if isinstance(action, Drag) else self.at
            self.over, self.open, self.shown = isinstance(action, Status), not isinstance(action, Status), self.screen
            self.moving, self.waited, self.held, self.unlit, self.unnamed, self.ended = 0, 0, 0, 0, 0, self.unit
            self.waits, self.late = self.rng.choices([*WAITS], [*WAITS.values()])[0], self.lateness(LATE_LATER)
            if isinstance(action, Hover) or isinstance(action, Press) and action.keys in SILENT:
                self.waits = 0
            self.quiet = self.rng.randint(*QUIET_UNITS) if self.notes.get(self.unit, {}).get("slip") in IN_VAIN else 0
        reply = Reply(action=action)
        return Step(reply, self.codec.show(self.codec.encode_reply(reply)), None)

    def listen(self) -> None:
        """Takes in what the user has said by the end of this unit."""
        user, until = self.session.user, self.session.voice.zero + (self.unit + 1) * self.settings.unit_seconds
        self.speaking, heard = user.heard(until) is None, user.complete(until)
        if heard > max(self.heard, 1):
            line, self.off, self.clear = self.lines[heard - 2], False, math.inf
            if moves := self.person.turn(line, self.through) if line["kind"] != "nothing" else None:
                self.moves, self.move, self.left, self.through = moves, None, [], False
                self.over = False
            elif self.over:
                self.leaves = self.unit + self.rng.randint(*QUIET_UNITS)
        elif self.speaking and heard and user.words(until) >= self.clear:
            self.off = True
        self.heard = heard

    def let_speak(self) -> None:
        """Settles when the user says the next line, if it is time for it. Like the request, it ends neither at the very start nor at the very end of a unit."""
        if self.called == len(self.lines) or self.heard <= self.called:
            return
        line, user = self.lines[self.called], self.session.user
        steps, into = line["when"]["steps"], line["when"]["into"]
        if not self.through and len(self.person.past) <= steps and (len(self.person.past) < steps or into and self.person.since < into):
            return
        clip = user.clips[line["text"]]
        while True:
            at = time.monotonic() + self.rng.uniform(*(INTO_SECONDS if into else AMID_SECONDS)) - clip.words[0]["t"]
            if PHASE[0] <= (at + clip.asked - self.session.voice.zero) / self.settings.unit_seconds % 1 <= PHASE[1]:
                break
        self.called += 1
        if line["kind"] in TAKING_BACK or line["kind"] == "correct":
            before = [user.clips[text].words for text in (self.session.task.utterance, *(each["text"] for each in self.lines[: self.called - 1]))]
            self.clear = turning(line["kind"], [word["text"] for word in clip.words], [word["text"] for word in chain(*before)])
        self.session.desktop.annotate(next_line=(self.called, at))

    def asked(self) -> bool:
        """Whether the request is over by the end of this unit, and quiet has followed."""
        quiet, until = self.session.user.quiet_since, self.session.voice.zero + (self.unit + 1) * self.settings.unit_seconds
        return bool(quiet) and quiet + QUIET_SECONDS <= until

    def told(self) -> Row | None:
        """What can be done by the end of this unit although the request goes on."""
        until = self.session.voice.zero + (self.unit + 1) * self.settings.unit_seconds - QUIET_SECONDS
        return next((part for part in reversed(self.first) if self.session.user.words(until) >= part["words"]), None)

    def still(self) -> bool:
        """Whether nothing large moves any more. The frame of a text on a slide blinks for ever, always at the same points."""
        now = changes(self.screen, self.session.desktop.screen().pixels)
        if moved(now) and moved(now ^ self.moves_at) and moved(now ^ self.blinks_at):
            self.moves_at = now
            return np.count_nonzero(now) < SMALL
        if moved(now):
            self.blinks_at = now
        return True

    def next(self) -> Action | None:
        """What the model should do now. Nothing, as long as the screen does not show the outcome of the last action."""
        look = None
        if self.move and not self.left and self.move.slip in IN_VAIN:
            changed = float(changes(self.shown, self.screen).mean())
            self.notes[self.ended]["changed"] = max(changed, self.notes[self.ended].get("changed", 0))
            if changed >= NOTHING and self.move.what not in self.missed:
                self.missed.append(self.move.what)
            if self.quiet:
                self.quiet -= 1
                self.notes[self.unit] = {"quiet": True, "learn": False}
                return None
            self.waits, self.late, self.moving = 0, 0, LONGEST
        if self.move and not self.left:
            look = self.person.eyes.look()
            if self.moving < LONGEST and not self.still():
                self.moving += 1
                return None
            right = self.move.until is None or bool(self.move.until(look))
            if not right and self.waited < self.move.patience:
                self.waited += 1
                return None
            changed = changes(self.shown, self.screen) & ~self.blinks_at
            little = changed.any() and (isinstance(self.move.action, TypeText) or only_the_cursor(self.person.now, look))
            if self.waits and not (changed.mean() > LITTLE or right and (little or np.count_nonzero(changed) > CARET_PIXELS)):
                self.waits -= 1
                return None
            if self.move.caret and self.unlit < LONGEST and (box := self.move.caret()) and not lit(self.screen, box):
                self.unlit, self.late = self.unlit + 1, 0
                self.notes[self.unit] = {"late": True, "learn": False}
                return None
            if self.move.named and not named(self.shown, self.screen, self.move.action.point):
                if self.unnamed < LONGEST:
                    self.unnamed += 1
                    return None
                self.missed.append(self.move.what)
            if not right and not self.move.slip and self.move.what not in self.missed:
                self.missed.append(self.move.what)
            if isinstance(self.move.action, Click) and not changed.any() and same(self.person.now, look):
                self.notes[self.ended] |= {"idle": True, "learn": False}
        if self.late:
            self.late -= 1
            self.notes[self.unit] = {"late": True, "learn": False}
            return None
        came = not self.left
        if came:
            before = self.move and self.move.slip in IN_VAIN
            try:
                if self.moves is None:
                    self.moves = self.make(self.person)
                self.move = self.moves.send(look)
            except StopIteration:
                self.through = True
                self.let_speak()
                return None if self.speaking else Status("finish")
            except (Stuck, RuntimeError) as problem:
                self.problem = f"{type(problem).__name__}: {problem}"[:2000]
                if self.lines:
                    self.session.over.set()
                return Status("impossible")
            self.let_speak()
            self.left = self.codec.cut_text(self.move.action.text, spare=SPARE) if isinstance(self.move.action, TypeText) else [self.move.action]
        if not self.whole and self.person.stage not in self.part["asks"] and self.person.done >= self.part["steps"]:
            return None
        if came and self.move.slip in IN_VAIN and look and not before:
            # What the last action has done has to be over, so that it is clear that this one does nothing.
            self.notes[self.unit] = {"late": True, "learn": False}
            return None
        if self.move.drawn and self.held < EMPTY_UNITS and empty(self.screen, self.move.action.point):
            self.held += 1
            return None
        box = self.move.box
        where = {"box": [on_grid(end) for end in box] if isinstance(box, tuple) else on_grid(box)} if box else {}
        self.notes[self.unit] = {"what": self.move.what, **where, **({"patient": True} if self.move.patience else {}), **({"slip": self.move.slip, "learn": False} if self.move.slip else {})}
        return self.left.pop(0)


class Series(Pace):
    """One sentence after the other asks for a place on the screen, each some seconds after the one before has been done. `points` says for each what is meant, see `Person.point`."""

    def __init__(self, *args: Any, points: Sequence[Row], **more: Any):
        super().__init__(*args, **more)
        self.points = points

    def listen(self) -> None:
        user, until = self.session.user, self.session.voice.zero + (self.unit + 1) * self.settings.unit_seconds
        self.speaking, heard = user.heard(until) is None, user.complete(until)
        if heard > max(self.heard, 1):
            self.moves, self.move, self.left, self.over, self.through = self.person.point(self.points[heard - 1]), None, [], False, False
        self.heard = heard

    def let_speak(self) -> None:
        if not self.through or self.called == len(self.lines):
            return
        clip = self.session.user.clips[self.lines[self.called]["text"]]
        while True:
            at = time.monotonic() + self.rng.uniform(*NEXT_SECONDS) - clip.words[0]["t"]
            if PHASE[0] <= (at + clip.asked - self.session.voice.zero) / self.settings.unit_seconds % 1 <= PHASE[1]:
                break
        self.called += 1
        self.session.desktop.annotate(next_line=(self.called, at))

    def next(self) -> Action | None:
        action = super().next()
        if action and not isinstance(action, Status):
            self.notes[self.unit]["points_by"] = self.points[max(self.heard, 1) - 1]["by"]
        return action
