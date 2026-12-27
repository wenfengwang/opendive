"""The reference solution of a task takes the place of the model and works at its pace, so that the log shows what the model should do.

It sees the state of the application, but it acts only when the model could know what to do. The rules are those of
public_data/sessions.py, except that here nobody makes up how long anything takes:
- The first action goes out in the unit in which the request ends.
- The next one goes out in the unit that brings the result and the changed screen, or one to three units after the result if nothing
  has changed, or only a little and not what was wanted.
- As long as the screen moves or something is loading, no action goes out.
- It uses only what the screen shows. If a button appears only under the pointer, the pointer goes there first. The pointer itself is not
  to be seen, so before the first scroll it goes to what is to be scrolled, unless an action has put it there.
- Text that is too long for one unit is typed in several actions.

The user can say more after the request, also while the program is at work. It learns of this no sooner than the model does. A line that
only adds something does not disturb it. Any other line calls off what it does as soon as a word tells so. From then on no new action goes
out, and one that is still going on is interrupted, unless what is wanted now needs it too. Once the user has finished, the program goes on
from what it finds. Until the user has been quiet for a second, it does not say that the task is over. If the next request follows at once, the
work on the one before begins in the pause between them and goes on while the user speaks.

A reference solution never goes wrong, so a slip can be put into its work: a click that lands beside its target, one that does not even
reach the application, one on another element that does no harm, or one on something that looks alike, such as the same meeting on another
day. The program finds out the way the model does: nothing changes, or not what was wanted. After a click that did not reach the
application it takes another way, and what a click has opened by mistake it closes again.
"""

import math
import random
import re
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from itertools import chain
from typing import Any, Literal
from urllib.parse import parse_qs

import numpy as np
from closed_loop import tasks
from closed_loop.tasks import Obs
from closed_loop.tasks_world.calendar import monday
from desktops.episode import Session, lines, said
from PIL import Image
from sd_server.native.format import MODIFIERS, SCROLL_PIXELS_PER_TICK, Action, Click, Codec, Drag, Hover, Press, Reply, Result, Scroll, Status, TypeText, to_commands, to_grid
from sd_server.native.stream import Step

from .final import QUIET_SECONDS, is_final
from .looking import Look
from .made import ADDING, Talk, turning

SCREEN = (1280, 720)
PAGE = (0, 88, 1280, 720)
# Nine of ten actions of a trained model left this long after the end of their unit. It served six desktops on one 96 GB GPU and made 1,997 actions.
DELAY = (0.18, 0.44)
LOOK_SECONDS = 0.3
CARET_PIXELS = 80
SPARE = 22
FINISH, STUCK, INTERRUPT = Status("finish"), Status("impossible"), Status("interrupt")
STIR_SECONDS = (0.3, 3.0)
# When the user goes on: after an action has had its effect, after a task is over, and after the line before. Where in a unit somebody may stop speaking.
AMID_SECONDS, BETWEEN_SECONDS, PAUSE_SECONDS, PHASE = (0.0, 1.5), (3.0, 8.0), (0.2, 0.9), (0.1, 0.85)
# What the pages can do by themselves at a time that their address sets, and where it shows if not everywhere.
ARRIVALS = {"popat": "shop", "docpop": "docs", "updnote": None, "chatin": None, "newmail": None}
MISS_PIXELS = (6, 10, 14)
# Where the pointer may stay for scrolling: not in this share of what is scrolled at each side of it. So many places are tried.
MARGIN, PLACES = 0.1, 20
# How many units after a result that has changed nothing the next action goes out, and how often. It is the same if a step has gone
# wrong and changed only this share of the screen.
WAITS, LITTLE = {1: 2, 2: 6, 3: 2}, 0.05
# The chance that a slip happens at a click where it can, and the largest element that may light up under the pointer.
SLIP_NOW, LARGEST = 0.4, 0.25
LAST_WAY = 0.3
MOST_TRIES = 4
# Elements that a wrong click can hit without changing any data: it ticks or selects something, puts the cursor into a field, or opens a small menu.
HARMLESS = re.compile(r"mail\.(cb_.+|search|selmenu|more|tb_label|m_more)|calendar\.(view_btn|ev_.+|search_btn)|chat\.(composer|search|emoji_btn)|"
                      r"shop\.(search|sort_btn|qty_btn)|sheet\.(c_.+|col_.+|row_.+|fx|namebox|menu_.+)|settings\.search")
NEAREST = 6
# Things of which there are many. A click on another one of them can be put right: it shows or selects it, or sets what the task is about to another value.
ALIKE = re.compile(r"(calendar\.(?:ev|slot|dp|mini|st|et)|chat\.conv_(?:ch|dm)|mail\.(?:row|cb)|shop\.title|sheet\.c|sheet\.tab(?!_menu_)|settings\.\w+_tick|os\.app)_(?!next$|prev$).+")
# What a trained model often clicks instead of these: "close" instead of "edit", and the buttons at the other end of the bar.
MIXED_UP = {"calendar.pop_edit": ("calendar.pop_close",), "calendar.view_btn": ("calendar.today", "calendar.prev", "calendar.next")}
CLOSEST = 3
GRID = "calendar.grid"
Slip = Literal["missed", "ignored", "wrong", "alike"]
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


def resting(name: str, obs: Obs, rng: random.Random) -> Point:
    """Anywhere on what is to be scrolled, but not at its edge, nor where a message or a menu of the desktop lies over it."""
    left, top, right, bottom = obs.rects[name]
    across, down = (right - left) * MARGIN, (bottom - top) * MARGIN
    places = [(rng.uniform(left + across, right - across), rng.uniform(top + down, bottom - down)) for _ in range(PLACES)]
    over = [box for other, box in obs.rects.items() if other.split(".")[0] != name.split(".")[0]]
    return next((place for place in places if not any(tasks.contains(box, place) for box in over)), middle(obs.rects[name]))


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


def pixels(point: tuple[int, int]) -> Point:
    return point[0] * SCREEN[0] / 1000, point[1] * SCREEN[1] / 1000


def under(point: Point, obs: Obs) -> str | None:
    """The element that gets a click at this point: the smallest one there."""
    hit = [(box, name) for name, box in obs.rects.items() if tasks.contains(box, point)]
    return min(hit, key=lambda each: (each[0][2] - each[0][0]) * (each[0][3] - each[0][1]))[1] if hit else None


def rest(want: str, text: str) -> str | None:
    """What is still to be typed after this beginning, or None if it is not a beginning."""
    if want.startswith(text):
        return want[len(text):]
    ends = [end for end in range(1, len(want) + 1) if tasks.norm(text) and tasks.norm(want[:end]) == tasks.norm(text)]
    return want[min(ends, key=lambda end: want[end - 1].casefold() != text[-1].casefold()):] if ends else None


def belongs(action: Action, ways: Sequence[tasks.Action], obs: Obs, pointer: Point) -> bool:
    """Whether this action is one of these steps. A click on something smaller inside the right element, such as the star of a mail, is not."""
    def on(names: Sequence[str], point: Point) -> bool:
        return any(tasks.contains(obs.rects[name], point) for name in names if name in obs.rects)

    for way in ways:
        if isinstance(way, tasks.Type) and isinstance(action, TypeText):
            fits = rest(way.text, action.text) is not None
        elif not tasks.matches(to_commands(action, SCREEN)[0], way, obs):
            fits = False
        elif isinstance(action, Click):
            fits = action.count == way.count and under(pixels(action.point), obs) in way.names
        elif isinstance(action, Drag):
            fits = not way.to or on(way.to, pixels(action.end))
        elif isinstance(action, Scroll):
            fits = all(on(move.names, pointer) for move in ways if isinstance(move, tasks.MoveTo))
        else:
            fits = True
        if fits:
            return True
    return False


def coming(query: str, active: str) -> list[float]:
    """When something happens by itself that shows in this application, in seconds after the request."""
    times = parse_qs(query)
    plans = [times[name][0] for name, place in ARRIVALS.items() if name in times and place in (None, active)]
    return sorted(float(each.rpartition("@")[2]) for plan in plans for each in plan.split(",") if each != "off")


def beside(name: str, rects: Mapping[str, tasks.Box], rng: random.Random) -> tuple[int, int] | None:
    """A point of the page just outside the element with nothing under it that could light up."""
    left, top, right, bottom = rects[name]
    small = [box for box in rects.values() if (box[2] - box[0]) * (box[3] - box[1]) < LARGEST * (PAGE[2] - PAGE[0]) * (PAGE[3] - PAGE[1])]
    x, y = rng.uniform(left, right), rng.uniform(top, bottom)
    points = [point for d in MISS_PIXELS for point in ((x, top - d), (x, bottom + d), (left - d, y), (right + d, y))]
    blank = [point for point in points if tasks.contains(PAGE, point) and not any(tasks.contains(box, point) for box in small)]
    return tuple(round(value) for value in rng.choice(blank)) if blank else None


def stray(name: str, ways: Sequence[tasks.Action], obs: Obs, rng: random.Random) -> str | None:
    """Another element not far from this one that does no harm."""
    wanted = {each for way in ways if isinstance(way, tasks.Click | tasks.MoveTo) for each in way.names}
    x, y = middle(obs.rects[name])
    others = [other for other in obs.rects if HARMLESS.fullmatch(other) and other not in wanted and other != name and other not in unseen(obs)]
    others.sort(key=lambda other: (middle(obs.rects[other])[0] - x) ** 2 + (middle(obs.rects[other])[1] - y) ** 2)
    return rng.choice(others[:NEAREST]) if others else None


def lookalike(name: str, obs: Obs, rng: random.Random) -> str | None:
    """What is easily taken for this: a meeting with the same name, at the same time on another day or next to it, or one of the closest things of the same kind. On a slider it is one of the two closest values.
    Instead of scrolling the calendar to an hour, it is one that is on the screen."""
    if name in MIXED_UP or name == GRID:
        others = MIXED_UP.get(name) or [other for other in obs.rects if other.startswith("calendar.slot_") and under(middle(obs.rects[other]), obs) == other]
        return rng.choice([other for other in others if other in obs.rects] or [None])
    kind, state = ALIKE.fullmatch(name), obs.state
    if not kind:
        return None
    here = {f"{things}_{state[app][key]}" for things, app, key in (("os.app", "os", "active"), ("chat.conv", "chat", "active"), ("sheet.tab", "sheet", "sheet")) if app in state}
    others = [other for other in obs.rects if (same := ALIKE.fullmatch(other)) and same[1] == kind[1] and other not in {name, *here, *unseen(obs)}]
    x, y = middle(obs.rects[name])
    others.sort(key=lambda other: (middle(obs.rects[other])[0] - x) ** 2 + (middle(obs.rects[other])[1] - y) ** 2)
    if kind[1] == "calendar.ev":
        events = {f"calendar.ev_{event['id']}": event for event in state["calendar"]["events"]}
        this = events[name]
        same_name = [other for other in others if events[other]["title"] == this["title"]]
        same_time = [other for other in others if events[other]["start"] == this["start"] and events[other]["date"] != this["date"]]
        same_day = [other for other in others if events[other]["date"] == this["date"]][:2]
        others = rng.choice([some for some in (same_name, same_time, same_day) if some] or [others])
    if kind[1] == "sheet.c":
        cells = state["sheet"]["cells"][state["sheet"]["sheet"]]
        others = [other for ref in cells if (other := f"sheet.c_{ref}") in others and ref[0] == name[len("sheet.c_")] and ref[1:] != "1"]
        others.sort(key=lambda other: abs(middle(obs.rects[other])[1] - y))
    if kind[1] == "calendar.mini":
        others = [other for other in others if monday(other[-10:]) != monday(name[-10:])]
    return rng.choice(others[: 2 if kind[1].endswith("_tick") else CLOSEST]) if others else None


def press(keys: str) -> Press:
    names = keys.split("+")
    return Press("+".join([*(name for name in MODIFIERS if name in names), *(name for name in names if name not in MODIFIERS)]))


class Program:
    """Answers one unit after the other, like the engine of a model. `notes` has what it aimed at in each unit with an action.

    Where there are several ways, it takes either the first or the last of them all the time, until one has no effect.
    Changing between them for no reason would lead back and forth.
    """

    def __init__(self, session: Session, codec: Codec, rng: random.Random, pointer: Point, slips: Sequence[Slip] = (), stir: bool = False, at: str = ".+"):
        self.session, self.codec, self.settings, self.rng, self.pointer, self.slips, self.stir, self.at = session, codec, codec.settings, rng, pointer, [*slips], stir, at
        self.choice = -1 if rng.random() < LAST_WAY else 0
        self.notes: dict[int, dict[str, Any]] = {}

    def summary(self) -> dict[str, Any]:
        """What else is to be known about the run."""
        return {}

    def start(self) -> None:
        self.unit, self.line, self.part, self.acts, self.asked, self.clear = -1, 0, 0, 0, 0, 0
        self.open, self.over, self.off, self.speaking, self.failed, self.counted, self.waits, self.placed = False, False, False, False, False, True, 0, False
        self.before: tuple[Any, ...] | None = None
        self.left: list[Reply] = []
        self.tried: list[tasks.Action | str] = []
        self.toward: list[int] = []

    def step(self, sound: np.ndarray, screen: Image.Image | None, result: Result | None, send: Callable[[Action], bool]) -> Step:
        begun = time.monotonic()
        self.see(screen, result)
        return self.act(self.answer(), begun, send)

    def see(self, screen: Image.Image | None, result: Result | None) -> None:
        self.unit += 1
        if screen is not None:
            self.screen = np.asarray(screen)
        if result:
            self.open = False

    def answer(self) -> Reply:
        if self.listen() and self.open and not self.still_wanted():
            return Reply(action=INTERRUPT)
        return self.next() if self.free() else Reply()

    def free(self) -> bool:
        return bool(self.line) and not (self.off or self.open or self.over)

    def listen(self) -> bool:
        """Takes in what the user has said by now. Returns whether this calls off the old task."""
        user, until, off, calls_off = self.session.user, self.session.voice.zero + (self.unit + 1) * self.settings.unit_seconds, self.off, False
        self.let_go_on()
        self.speaking = user.heard(until) is None
        heard = user.complete(until)
        if heard != self.line:
            calls_off = bool(self.line) and not off and self.clear < math.inf
            self.take_in(heard)
        if self.speaking:
            self.off = self.off or bool(self.line) and user.words(until) >= self.clear
        return calls_off or self.off and not off

    def act(self, reply: Reply, begun: float, send: Callable[[Action], bool]) -> Step:
        if reply.action:
            time.sleep(max(0.0, begun + self.rng.uniform(*DELAY) - time.monotonic()))
            slip = self.notes.get(self.unit, {}).get("slip")
            send(Hover((to_grid(self.pointer[0], SCREEN[0]), to_grid(self.pointer[1], SCREEN[1]))) if slip == "ignored" else reply.action)
            self.went(reply.action)
            self.failed = slip is not None
        return Step(reply, self.codec.show(self.codec.encode_reply(reply)), None)

    def went(self, action: Action) -> None:
        self.open, self.over = action not in (FINISH, STUCK), action in (FINISH, STUCK)
        self.waits, self.failed, self.shown = self.rng.choices([*WAITS], [*WAITS.values()])[0], False, self.screen
        self.counted = isinstance(action, Hover | Status)
        self.placed = self.placed or isinstance(action, Click | Drag | Hover)
        if self.over:
            self.let_speak()
            if self.stir:
                self.hurry()

    def take_in(self, heard: int) -> None:
        """The user has said another line."""
        if self.clear < math.inf:
            self.left = []
        self.line, self.acts, self.over, self.off, self.counted, self.before, self.tried = heard, 0, False, False, True, None, []
        task, clips = self.session.task, self.session.user.clips
        if not (isinstance(task, Talk) and heard > 1 and task.more[heard - 2].soon and task.more[heard - 2].kind == "ask"):
            self.part = heard - 1
        self.clear = math.inf
        if isinstance(task, Talk) and heard <= len(task.more) and (kind := task.more[heard - 1].kind) not in ADDING:
            *before, line = (["" if word.get("role") == "aside" else word["text"] for word in clips[each].words] if clips else [] for each in lines(task)[: heard + 1])
            self.clear = turning(kind, line, chain(*before))

    def still_wanted(self) -> bool:
        """Whether the action that is going on is also a step of the task as it is wanted now."""
        task = self.session.task.parts[self.line if self.speaking else self.line - 1]
        return self.aimed in [aim(way, self.obs) for way in self.steps(task, self.obs)]

    def let_go_on(self) -> None:
        """Settles when the user says the next line, if that follows the one that is being said now at once."""
        task, user, unit = self.session.task, self.session.user, self.settings.unit_seconds
        begun, quiet = user.last()
        if isinstance(task, Talk) and self.asked < begun <= len(task.more) and task.more[begun - 1].soon:
            clip = user.clips[lines(task)[begun]]
            while True:
                at = quiet + self.rng.uniform(*PAUSE_SECONDS) - clip.words[0]["t"]
                if PHASE[0] <= (at + clip.asked - self.session.voice.zero) / unit % 1 <= PHASE[1]:
                    break
            self.asked = begun
            self.session.desktop.annotate(next_line=(begun, at))

    def let_speak(self) -> None:
        """Settles when the user says the next line, if it is time for it. Like the request, it ends neither at the very start nor at the very end of a unit."""
        task, user, unit = self.session.task, self.session.user, self.settings.unit_seconds
        if self.asked == self.line or not isinstance(task, Talk) or self.line > len(task.more):
            return
        acts, holds = task.more[self.line - 1].acts, task.more[self.line - 1].holds
        if self.over or acts is not None and self.acts >= acts and holds(self.obs):
            end = user.clips[lines(task)[self.line]].asked if user.clips else 0.0
            while True:
                at = time.monotonic() + self.rng.uniform(*((task.between or BETWEEN_SECONDS) if acts is None else AMID_SECONDS))
                if PHASE[0] <= (at + end - self.session.voice.zero) / unit % 1 <= PHASE[1]:
                    break
            self.asked = self.line
            self.session.desktop.annotate(next_line=(self.line, at))

    def next(self) -> Reply:
        """What the model should write now. Nothing, as long as it can't know the request or the outcome of the last action."""
        if self.left and self.left[0].speech:
            return self.left.pop(0)
        obs = self.outcome()
        return self.choose(obs) if obs else Reply()

    def outcome(self) -> Obs | None:
        """The state, once the screen shows what the last action has brought."""
        # The state may reach the program a moment later than the screen. If the screen is still the same then, the two belong together.
        time.sleep(LOOK_SECONDS)
        self.obs = obs = self.session.desktop.observe()
        if obs.state["os"]["loading"] or moved(self.screen, self.session.desktop.screen().pixels):
            return None
        if self.before != known(obs) and not (self.failed and self.looks_the_same()):
            self.tried = []
            if not self.counted and not self.left:
                self.acts, self.counted = self.acts + 1, True
            self.let_speak()
        elif self.waits:
            self.waits -= 1
            return None
        return obs

    def quiet(self) -> bool:
        """Whether the user has said nothing for long enough to do what can't be taken back, or to say that everything is done."""
        until = self.session.voice.zero + (self.unit + 1) * self.settings.unit_seconds
        return not self.speaking and until - self.session.user.last()[1] >= QUIET_SECONDS

    def looks_the_same(self) -> bool:
        """Whether the screen has changed at most a little since the last action went out."""
        return (self.screen != self.shown).any(axis=2).mean() < LITTLE

    def choose(self, obs: Obs) -> Reply:
        if not self.left:
            self.left = self.plan(obs)
        if not self.left:
            return Reply()
        reply = self.left.pop(0)
        self.before = None if isinstance(reply.action, Hover) else known(obs)
        if self.toward and not isinstance(reply.action, Status):
            self.notes[self.unit] = self.notes.get(self.unit, {}) | {"place": self.toward[0]}
        return reply

    def plan(self, obs: Obs) -> list[Reply]:
        whole, more = self.session.task, False
        task = whole
        if isinstance(whole, Talk):
            while self.part < self.line - 1 and whole.parts[self.part].done(obs):
                self.part += 1
            task, more = whole.parts[self.part], any(line.soon for line in whole.more[self.line - 1 : self.line])
        if task.done(obs) and (task is not whole or said(obs) == len(whole.cues())):
            if self.quiet() and not more:
                return [Reply(action=FINISH)]
            if not (self.speaking or more):
                self.notes[self.unit] = {"held": True}
            return []
        ways = self.best(self.steps(task, obs), obs)
        self.toward = [*task.toward] if isinstance(task, Look) else []
        if not ways:
            return []
        if self.tried:
            self.choice = -1 - self.choice
        wanted = ways[self.choice]
        if is_final(aim(wanted, obs), obs) and not self.quiet():
            self.notes[self.unit] = {"held": True}
            return []
        if aim(wanted, obs) in self.tried or len(self.tried) == MOST_TRIES:
            return [Reply(action=STUCK)]
        self.aimed = aim(wanted, obs)
        self.tried.append(self.aimed)
        if isinstance(wanted, tasks.Say):
            *pieces, last = spoken(wanted.text)
            return [*(Reply(speech=piece) for piece in pieces), Reply(action=FINISH, speech=last, speech_ends=True)]
        if isinstance(wanted, tasks.Type):
            return [Reply(action=action) for action in self.codec.cut_text(wanted.text, spare=SPARE)]
        if isinstance(wanted, tasks.Key):
            if is_final(wanted, obs):
                self.notes[self.unit] = {"mark": {"undo": False}}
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
            at = resting(name, obs, self.rng) if not click and self.scrolls(name, task, obs) else middle(obs.rects[name])
            note = {"target": name, "box": [to_grid(value, side) for value, side in zip(obs.rects[name], SCREEN * 2)]} | ({"mark": {"undo": False}} if is_final(name, obs) else {})
            fitting = [slip for slip in self.slips if click or slip == "alike" and name == GRID] if re.fullmatch(self.at, name) else []
            slips = fitting if fitting and not self.failed and self.rng.random() < SLIP_NOW else []
            for slip in self.rng.sample(slips, len(slips)):
                if slip == "missed" and (miss := beside(name, obs.rects, self.rng)):
                    self.tried, at = [], miss
                elif slip == "wrong" and (other := stray(name, ways, obs, self.rng)):
                    self.tried, at, wanted = [], middle(obs.rects[other]), tasks.Click((other,))
                    note["hit"] = other
                elif slip == "alike" and (other := lookalike(name, obs, self.rng)):
                    self.tried, at, wanted, click = [], middle(obs.rects[other]), tasks.Click((other,), wanted.count if click else 1), True
                    note["hit"] = other
                elif slip != "ignored" or len({aim(way, obs) for way in ways if isinstance(way, tasks.Click)}) < 2:
                    continue
                self.slips.remove(slip)
                note |= {"slip": slip, "learn": False}
                break
            self.notes[self.unit] = note
            if "ignored" not in note.values():
                self.pointer = at
            point = to_grid(at[0], SCREEN[0]), to_grid(at[1], SCREEN[1])
            return [Reply(action=Click(point, count=wanted.count) if click else Hover(point))]
        raise ValueError(f"no way to write {wanted}")

    def steps(self, task: tasks.Task, obs: Obs) -> list[tasks.Action]:
        return task.next_actions(obs)

    def scrolls(self, name: str, task: tasks.Task, obs: Obs) -> bool:
        """Whether a scroll comes next once the pointer is there. A task may name only the move, and other moves make buttons show."""
        there = replace(obs, state=obs.state | {"os": obs.state["os"] | {"pointer": name}})
        return any(isinstance(way, tasks.Scroll) for way in self.steps(task, there))

    def pointed(self, ways: list[tasks.Action], obs: Obs) -> list[tasks.Action]:
        """Before the first scroll comes a move to what is to be scrolled, even if the pointer happens to be there."""
        pointer = obs.state["os"].get("pointer")
        if self.placed or pointer not in obs.rects or not any(isinstance(way, tasks.Scroll) for way in ways):
            return ways
        return [tasks.MoveTo((pointer,)), *ways]

    def best(self, ways: list[tasks.Action], obs: Obs) -> list[tasks.Action]:
        """The ways that are equally good. Best is what the screen shows and what has not been tried in vain, and worst a shortcut that nobody can know."""
        ways = self.pointed(ways, obs)
        if self.placed:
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
