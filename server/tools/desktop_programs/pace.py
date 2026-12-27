"""Makes the moves of person.py at the pace of the model, in the place of the model, so that the log shows what the model should do.

It works in units of one second. The first action goes out in the unit in which the request ends, the next one in the unit that brings the
result and the changed screen, or one to three units later if the screen is still the same. As long as much of the screen moves, no action goes out.
What moves by itself, like a film, is no reason to wait. After each request but the last one it says that it is done, and waits for the next.
Nothing is clicked while the last picture shows something else there than the screen, and nothing is called done before that picture shows how the screen stays.
"""

import random
import time
from collections.abc import Callable, Sequence
from typing import Any

import numpy as np
from desktops.episode import Session
from PIL import Image, ImageFilter
from sd_server.native.format import Action, Click, Codec, Drag, Hover, Reply, Result, Status, TypeText, to_pixel
from sd_server.native.stream import Step

from .eyes import Row
from .person import SIZE, Move, Moves, Person, Stuck, shows

# How long an action of a trained model left after the end of its unit (desktop_sessions/program.py).
DELAY = (0.18, 0.44)
# A request that ends later than this in a unit is answered in the next one.
QUIET_SECONDS = 0.15
# The bar with the clock is so high.
CLOCK = 40
CARET_PIXELS, CARET_WIDTH = 80, 6
# If this share of a thing looks different, it is another one or has gone elsewhere. Without a box, as much as this around the pointer has to look the same.
OTHER, AROUND = 0.04, (40, 12)
# Nobody has to wait for something that is smaller than this and still moves.
SMALL = 8000
# What moves by itself, before anything has been done or as a film, is found in squares of so many points. A film fills this share of the screen, and its time and its words are at most so many squares away from it.
SQUARE, FILM, WORDS = 40, 0.05, 3
# How long after one another three pictures are taken to find a film.
BETWEEN = 0.12
# What still moves after so many units blinks for ever.
LONGEST = 6
# How long the screen is watched before it is called done.
WATCHED_SECONDS = 0.35
# With this share of the screen changed, nobody has to wait to see that something else has happened than what was wanted.
LITTLE = 0.03
# A click without effect changes less of the screen than this.
IDLE_SHARE = 0.01
# How many units after a result that has changed nothing the next action goes out, and how often.
WAITS = {1: 2, 2: 6, 3: 2}


def changes(before: np.ndarray, after: np.ndarray) -> np.ndarray:
    """Which points below the clock differ."""
    return (before[CLOCK:] != after[CLOCK:]).any(axis=2)


def moved(points: np.ndarray) -> bool:
    """Whether this is more than a blinking cursor."""
    columns = np.nonzero(points)[1]
    return len(columns) > CARET_PIXELS and np.ptp(columns) > CARET_WIDTH


def squares(points: np.ndarray) -> np.ndarray:
    """The squares of the screen in which any of these points are, if they are more than a blinking cursor."""
    high, wide = (side // SQUARE for side in points.shape)
    return points[:high * SQUARE, :wide * SQUARE].reshape(high, SQUARE, wide, SQUARE).any(axis=(1, 3)) & moved(points)


class Pace:
    """Answers one unit after the other, like the engine of a model.

    `moves` has what is done for each request. `ends` gets the moments at which it says that one is done.

    `notes` says more about units, by their number, and `shares` how much of the screen each click without effect has changed. `at` is where the pointer is at the start.

    `quiet` says for each request how long it has to be quiet before anything is done for it. More than QUIET_SECONDS is for what cannot be taken back.
    """

    def __init__(self, session: Session, codec: Codec, rng: random.Random, person: Person, moves: Sequence[Callable[[Person], Moves]], at: tuple[int, int], quiet: Sequence[float] = ()):
        self.session, self.codec, self.settings, self.rng, self.person, self.make, self.at = session, codec, codec.settings, rng, person, moves, at
        self.quiet = quiet or [QUIET_SECONDS] * len(moves)
        self.ends: list[float] = []
        self.notes: dict[int, Row] = {}
        self.missed: list[str] = []
        self.problem: str | None = None

    def start(self) -> None:
        self.unit, self.ended, self.open, self.over = -1, -1, False, False
        self.moves: Moves | None = None
        self.move: Move | None = None
        self.left: list[Action] = []
        self.waits, self.moving, self.waited, self.rest, self.behind = 0, 0, 0, 0, 0
        self.shares: list[float] = []
        self.moves_at = self.blinks_at = self.film = self.stirs = np.False_
        self.screen: np.ndarray | None = None

    def step(self, sound: np.ndarray, screen: Image.Image | None, result: Result | None, send: Callable[[Action], bool]) -> Step:
        begun = time.monotonic()
        self.unit += 1
        last = self.screen
        if screen is not None:
            self.screen = np.asarray(screen)
        if last is not None:
            now = squares(changes(last, self.screen))
            if self.ended < self.unit - 1:
                self.watch(self.stirs, now, 0 if self.ended < 0 else FILM)
            if not np.any(self.film & (self.stirs | now)):
                self.film = np.False_
            self.stirs = now
        if result:
            self.open = False
        action = None if self.open or self.over or not self.asked() else self.next()
        if action:
            time.sleep(max(0.0, begun + self.rng.uniform(*DELAY) - time.monotonic()))
            send(action)
            self.at = action.point if isinstance(action, Click | Hover) else action.end if isinstance(action, Drag) else self.at
            self.open, self.shown = not isinstance(action, Status), self.screen
            self.moving, self.waited, self.rest, self.behind, self.ended = 0, 0, 0, 0, self.unit
            self.waits = self.rng.choices([*WAITS], [*WAITS.values()])[0]
            if isinstance(action, Status):
                self.ends.append(time.monotonic())
                self.moves, self.move, self.over = None, None, action != Status("finish") or len(self.ends) == len(self.make)
        reply = Reply(action=action)
        return Step(reply, self.codec.show(self.codec.encode_reply(reply)), None)

    def asked(self) -> bool:
        """Whether the request that is next is over by the end of this unit, and quiet has followed."""
        until, number = self.session.voice.zero + (self.unit + 1) * self.settings.unit_seconds, len(self.ends)
        if self.session.user.complete(until - self.quiet[number]) > number:
            return True
        if self.quiet[number] > QUIET_SECONDS and self.session.user.complete(until) > number:
            self.notes[self.unit] = {"held": True}
        return False

    def watch(self, one: np.ndarray, two: np.ndarray, least: float) -> None:
        """What changes twice in a row in the same squares moves by itself, if it is at least this share of the screen. A bar that shows how far something has got is less."""
        if (one & two).mean() >= least:
            self.film = self.film | one & two

    def steady(self, points: np.ndarray) -> np.ndarray:
        """These points without those that move by themselves."""
        if not np.any(self.film):
            return points
        around = 2 * (WORDS if self.film.mean() >= FILM else 1) + 1
        film = Image.fromarray(self.film).convert("L").filter(ImageFilter.MaxFilter(around)).resize(points.shape[::-1], Image.Resampling.NEAREST)
        return points & (np.asarray(film) == 0)

    def still(self) -> bool:
        """Whether nothing large moves any more but a film. The frame of a text on a slide blinks for ever, always at the same points."""
        first = self.session.desktop.screen().pixels
        now = self.steady(changes(self.screen, first))
        if moved(now):
            time.sleep(BETWEEN)
            second = self.session.desktop.screen().pixels
            time.sleep(BETWEEN)
            third = self.session.desktop.screen().pixels
            self.watch(squares(changes(first, second)), squares(changes(second, third)), FILM)
            now = self.steady(changes(self.screen, third))
        if moved(now) and moved(now ^ self.moves_at) and moved(now ^ self.blinks_at):
            self.moves_at = now
            return np.count_nonzero(now) < SMALL
        if moved(now):
            self.blinks_at = now
        return True

    def shown_there(self, action: Action) -> bool:
        """Whether the last picture shows the same as the screen where this action goes. A list may have moved since then."""
        if not isinstance(action, Click | Hover | Drag):
            return True
        points = [action.start, action.end] if isinstance(action, Drag) else [action.point]
        middles = [[to_pixel(value, side) for value, side in zip(point, SIZE)] for point in points]
        boxes = [self.move.box] if self.move.box else [(x - AROUND[0], y - AROUND[1], x + AROUND[0], y + AROUND[1]) for x, y in middles]
        now = self.steady(changes(self.screen, self.session.desktop.screen().pixels))
        for left, top, right, bottom in boxes:
            part = now[max(0, top - CLOCK):max(0, bottom - CLOCK), max(0, left):right]
            if np.count_nonzero(part) > max(CARET_PIXELS, OTHER * part.size):
                return False
        return True

    def settled(self) -> bool:
        """Whether the last picture shows how the screen stays. A report may still be blank."""
        before = self.session.desktop.screen().pixels
        time.sleep(WATCHED_SECONDS)
        after = self.session.desktop.screen().pixels
        return self.unit - self.ended > LONGEST or not moved(self.steady(changes(before, after))) and not moved(self.steady(changes(self.screen, after)))

    def next(self) -> Action | None:
        """What the model should do now. Nothing, as long as the screen does not show the outcome of the last action."""
        look = None
        if self.move and not self.left:
            look = self.person.eyes.look()
            if self.moving < LONGEST and not self.still():
                self.moving += 1
                return None
            if self.rest < self.move.rest and not changes(self.shown, self.screen).any():
                self.rest += 1
                self.notes[self.unit] = {"rest": True, "learn": False}
                return None
            if self.move.slip == "idle":
                self.shares.append(float(changes(self.shown, self.screen).mean()))
                if self.shares[-1] >= IDLE_SHARE:
                    self.problem = f"{self.move.what} has changed {self.shares[-1]:.1%} of the screen"
                    return Status("impossible")
            right = self.move.until is None or bool(self.move.until(look))
            if not right and self.waited < self.move.patience:
                self.waited += 1
                return None
            changed = changes(self.shown, self.screen) & ~self.blinks_at
            typed = isinstance(self.move.action, TypeText) and changed.any()
            if self.waits and not self.move.rest and not (changed.mean() > LITTLE or right and (typed or np.count_nonzero(changed) > CARET_PIXELS)):
                self.waits -= 1
                return None
            if not right and not self.move.slip and self.move.what not in self.missed:
                self.missed.append(self.move.what)
            if isinstance(self.move.action, Click) and not changed.any() and shows(self.person.now) == shows(look):
                self.notes[self.ended] |= {"idle": True, "learn": False}
        if not self.left:
            try:
                if self.moves is None:
                    self.person.now = self.person.eyes.look()
                    self.moves = self.make[len(self.ends)](self.person)
                self.move = self.moves.send(look)
            except StopIteration:
                if self.settled():
                    return Status("finish")
                self.notes[self.unit] = {"unsettled": True}
                return None
            except (Stuck, RuntimeError) as problem:
                self.problem = f"{type(problem).__name__}: {problem}"[:2000]
                return Status("impossible")
            self.left = self.codec.cut_text(self.move.action.text) if isinstance(self.move.action, TypeText) else [self.move.action]
        if self.behind < LONGEST and not self.shown_there(self.left[0]):
            self.behind += 1
            self.notes[self.unit] = {"behind": True}
            return None
        self.notes[self.unit] = {"what": self.move.what, **({"patient": True} if self.move.patience else {}), **({"slip": self.move.slip, "learn": False} if self.move.slip else {}), **({"mark": {"undo": False}} if self.move.final else {}), **({"box": self.move.box} if self.move.box else {})}
        return self.left.pop(0)
