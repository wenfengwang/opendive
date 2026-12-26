"""The reference solution of a task takes the place of the model and works at its pace, so that the log shows what the model should do.

It sees the state of the application, but it acts only when the model could know what to do. The rules are those of
public_data/sessions.py, except that here nobody makes up how long anything takes:
- The first action goes out in the unit in which the request ends.
- The next one goes out in the unit that brings the result and the changed screen, or one unit after the result if nothing has changed.
- As long as the screen moves or something is loading, no action goes out.
- It uses only what the screen shows. If a button appears only under the pointer, the pointer goes there first.
- Text that is too long for one unit is typed in several actions.

A reference solution never goes wrong, so a slip can be put into its work: a click that lands beside its target, or one that the
application ignores. The program finds out the way the model does: nothing changes. After an ignored click it takes another way.
"""

import random
import re
import time
from collections.abc import Callable, Mapping
from typing import Any, Literal
from urllib.parse import parse_qs

import numpy as np
from closed_loop import tasks
from closed_loop.tasks import Obs
from desktops.episode import Session, said
from PIL import Image
from sd_server.native.format import MODIFIERS, SCROLL_PIXELS_PER_TICK, Action, Click, Codec, Drag, Hover, Press, Reply, Result, Scroll, Status, to_grid
from sd_server.native.stream import Step

SCREEN = (1280, 720)
PAGE = (0, 88, 1280, 720)
# Nine of ten actions of a trained model left this long after the end of their unit. It ran on one 96 GB GPU and made 151 actions.
DELAY = (0.36, 0.88)
LOOK_SECONDS = 0.3
CARET_PIXELS = 80
SPARE = 22
FINISH, STUCK = Status("finish"), Status("impossible")
STIR_SECONDS = (0.3, 3.0)
# What the pages can do by themselves at a time that their address sets, and where it shows if not everywhere.
ARRIVALS = {"popat": "shop", "docpop": "docs", "updnote": None, "chatin": None, "newmail": None}
MISS_PIXELS = (6, 10, 14)
LAST_WAY = 0.3
MOST_TRIES = 4
Slip = Literal["missed", "ignored"]
Point = tuple[float, float]
HAN = "\u3400-\u9fff"
WORD = re.compile(rf"\s*(?:[{HAN}]|[^\W{HAN}]+(?:[^\w\s]+[^\W{HAN}]+)*|[^\w\s])[^\w\s]*")


def moved(before: np.ndarray, after: np.ndarray) -> bool:
    """Whether more than a blinking cursor differs."""
    return np.count_nonzero((before != after).any(axis=2)) > CARET_PIXELS


def known(obs: Obs) -> tuple[Any, ...]:
    """What is open and where everything is, without what a click that does nothing changes."""
    desk = obs.state["os"]
    return {name: value for name, value in desk.items() if name not in ("pointer", "hover", "unseen")}, obs.state.get(desk["active"]), obs.rects


def unseen(obs: Obs) -> list[str]:
    """Elements that show only once the pointer is over them."""
    return obs.state["os"].get("unseen", [])


def middle(box: tasks.Box) -> Point:
    return (box[0] + box[2]) / 2, (box[1] + box[3]) / 2


def aim(way: tasks.Action, obs: Obs) -> tasks.Action | str:
    """The element that a click or move goes to. Two ways can have the same one."""
    names = [name for name in way.names if name in obs.rects] if isinstance(way, tasks.Click | tasks.MoveTo) else []
    return min(names, key=lambda name: name in unseen(obs), default=way)


def around(name: str, obs: Obs) -> str:
    """The smallest element on the screen that has this one in it."""
    boxes = {other: box for other, box in obs.rects.items() if other not in unseen(obs) and tasks.contains(box, middle(obs.rects[name]))}
    return min(boxes, key=lambda other: (boxes[other][2] - boxes[other][0]) * (boxes[other][3] - boxes[other][1]))


def spoken(text: str) -> list[str]:
    """The words that begin in each second, if a Mandarin character takes 0.2 s, a digit 0.3 s and any other letter 0.07 s."""
    seconds: dict[int, str] = {}
    at = 0.0
    for word in WORD.findall(text):
        seconds[int(at)] = seconds.get(int(at), "") + word
        at += sum(0.3 if char.isdigit() else 0.2 if re.match(f"[{HAN}]", char) else 0.07 for char in word if char.isalnum())
    return list(seconds.values())


def coming(query: str, active: str) -> list[float]:
    """When something happens by itself that shows in this application, in seconds after the request."""
    times = parse_qs(query)
    plans = [times[name][0] for name, place in ARRIVALS.items() if name in times and place in (None, active)]
    return sorted(float(each.rpartition("@")[2]) for plan in plans for each in plan.split(",") if each != "off")


def beside(name: str, rects: Mapping[str, tasks.Box], rng: random.Random) -> tuple[int, int] | None:
    """A point of the page just outside the element that is not on any other one."""
    left, top, right, bottom = rects[name]
    others = [box for other, box in rects.items() if other != name and not (box[0] <= left and box[1] <= top and box[2] >= right and box[3] >= bottom)]
    x, y = rng.uniform(left, right), rng.uniform(top, bottom)
    points = [point for d in MISS_PIXELS for point in ((x, top - d), (x, bottom + d), (left - d, y), (right + d, y))]
    free = [point for point in points if tasks.contains(PAGE, point) and not any(tasks.contains(box, point) for box in others)]
    return tuple(round(value) for value in rng.choice(free)) if free else None


def press(keys: str) -> Press:
    names = keys.split("+")
    return Press("+".join([*(name for name in MODIFIERS if name in names), *(name for name in names if name not in MODIFIERS)]))


class Program:
    """Answers one unit after the other, like the engine of a model. `notes` has what it aimed at in each unit with an action.

    Where there are several ways, it takes either the first or the last of them all the time, until one has no effect.
    Changing between them for no reason would lead back and forth.
    """

    def __init__(self, session: Session, codec: Codec, rng: random.Random, pointer: Point, slip: Slip | None = None, stir: bool = False):
        self.session, self.codec, self.settings, self.rng, self.pointer, self.slip, self.stir = session, codec, codec.settings, rng, pointer, slip, stir
        self.choice = -1 if rng.random() < LAST_WAY else 0
        self.notes: dict[int, dict[str, Any]] = {}

    def start(self) -> None:
        self.unit, self.open, self.over, self.waited, self.ignored = -1, False, False, False, False
        self.before: tuple[Any, ...] | None = None
        self.left: list[Reply] = []
        self.tried: list[tasks.Action | str] = []

    def step(self, sound: np.ndarray, screen: Image.Image | None, result: Result | None, send: Callable[[Action], bool]) -> Step:
        begun = time.monotonic()
        self.unit += 1
        if screen is not None:
            self.screen = np.asarray(screen)
        if result:
            self.open = False
        reply = Reply() if self.open or self.over else self.next()
        if reply.action:
            time.sleep(max(0.0, begun + self.rng.uniform(*DELAY) - time.monotonic()))
            self.ignored = self.notes.get(self.unit, {}).get("slip") == "ignored"
            send(Hover(reply.action.point) if self.ignored else reply.action)
            self.open, self.over, self.waited = not isinstance(reply.action, Status), isinstance(reply.action, Status), False
            if self.over and self.stir:
                self.hurry()
        return Step(reply, self.codec.show(self.codec.encode_reply(reply)), None)

    def next(self) -> Reply:
        """What the model should write now. Nothing, as long as it can't know the request or the outcome of the last action."""
        if self.left and self.left[0].speech:
            return self.left.pop(0)
        if self.session.user.quiet() is None:
            return Reply()
        # The state may reach the program a moment later than the screen. If the screen is still the same then, the two belong together.
        time.sleep(LOOK_SECONDS)
        obs = self.session.user.quiet()
        if obs is None or obs.state["os"]["loading"] or moved(self.screen, self.session.desktop.screen().pixels):
            return Reply()
        if self.before != known(obs) and not self.ignored:
            self.tried = []
        elif not self.waited:
            self.waited = True
            return Reply()
        if not self.left:
            self.left = self.plan(obs)
        if not self.left:
            return Reply()
        reply = self.left.pop(0)
        self.before = None if isinstance(reply.action, Hover) else known(obs)
        return reply

    def plan(self, obs: Obs) -> list[Reply]:
        task = self.session.task
        if said(obs) == len(task.cues()) and task.done(obs):
            return [Reply(action=FINISH)]
        ways = self.best(task.next_actions(obs), obs)
        if not ways:
            return []
        if self.tried:
            self.choice = -1 - self.choice
        wanted = ways[self.choice]
        if aim(wanted, obs) in self.tried or len(self.tried) == MOST_TRIES:
            return [Reply(action=STUCK)]
        self.tried.append(aim(wanted, obs))
        if isinstance(wanted, tasks.Say):
            *pieces, last = spoken(wanted.text)
            return [*(Reply(speech=piece) for piece in pieces), Reply(action=FINISH, speech=last, speech_ends=True)]
        if isinstance(wanted, tasks.Type):
            return [Reply(action=action) for action in self.codec.cut_text(wanted.text, spare=SPARE)]
        if isinstance(wanted, tasks.Key):
            return [Reply(action=press(wanted.keys[0]))]
        if isinstance(wanted, tasks.Scroll):
            return [Reply(action=Scroll("y", -wanted.sign * max(1, round(wanted.pixels / SCROLL_PIXELS_PER_TICK))))]
        if isinstance(wanted, tasks.Drag):
            start, end = (middle(next(obs.rects[name] for name in names if name in obs.rects)) for names in (wanted.names, wanted.to))
            self.pointer = end
            return [Reply(action=Drag(*((to_grid(x, SCREEN[0]), to_grid(y, SCREEN[1])) for x, y in (start, end))))]
        if isinstance(wanted, tasks.Click | tasks.MoveTo):
            name, click = aim(wanted, obs), isinstance(wanted, tasks.Click)
            if name in unseen(obs):
                name, click = around(name, obs), False
            at = middle(obs.rects[name])
            note = {"target": name, "box": [to_grid(value, side) for value, side in zip(obs.rects[name], SCREEN * 2)]}
            if click and self.slip == "missed" and (miss := beside(name, obs.rects, self.rng)):
                self.slip, self.tried, at = None, [], miss
                note["slip"] = "missed"
            elif click and self.slip == "ignored" and len({aim(way, obs) for way in ways if isinstance(way, tasks.Click)}) > 1:
                self.slip = None
                note["slip"] = "ignored"
            self.notes[self.unit], self.pointer = note, at
            point = to_grid(at[0], SCREEN[0]), to_grid(at[1], SCREEN[1])
            return [Reply(action=Click(point, count=wanted.count) if click else Hover(point))]
        raise ValueError(f"no way to write {wanted}")

    def best(self, ways: list[tasks.Action], obs: Obs) -> list[tasks.Action]:
        """The ways that are equally good. Best is what the screen shows and what has not been tried in vain, and worst a shortcut that nobody can know."""
        # The page learns where the pointer is only once it moves, so it may ask for a move to where the pointer has been all the time.
        ways = [way for way in ways if not (isinstance(way, tasks.MoveTo) and tasks.contains(obs.rects[aim(way, obs)], self.pointer))] or ways
        elsewhere = any(isinstance(way, tasks.MoveTo) for way in ways)

        def drawback(way: tasks.Action) -> tuple[bool, bool, bool]:
            unknown = isinstance(way, tasks.Key) and len(way.keys[0]) == 1 or isinstance(way, tasks.Scroll) and elsewhere
            return aim(way, obs) in self.tried, unknown, aim(way, obs) in unseen(obs)

        return [way for way in ways if drawback(way) == min(map(drawback, ways))]

    def hurry(self) -> None:
        """Moves the clock of the pages on to just before the next thing that happens by itself, such as a message that comes in."""
        obs, now = self.session.desktop.observe(), time.monotonic()
        passed = obs.vt / 1000 + now - obs.t
        due = next((t for t in coming(self.session.task.app.query, obs.state["os"]["active"]) if t > passed + STIR_SECONDS[1]), None)
        if due:
            self.session.desktop.start_clock(now + self.rng.uniform(*STIR_SECONDS) - due)
