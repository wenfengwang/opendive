"""Does a task in a program the way a person does it: with the mouse and the keyboard, one move after the other.

`Person.task` yields the moves and gets back what the screen shows after each of them. record.py lets it go at the pace of the model, and `hurry` as fast as the
program allows, which shows what the task changes.
"""

import random
import re
import time
from collections.abc import Callable, Generator
from dataclasses import dataclass
from typing import Any

from desktops import dock
from desktops.desktop import Desktop
from sd_server.native.format import Action, Click, Drag, Hover, Press, Scroll, TypeText, to_commands, to_grid

from .eyes import Box, Eyes, Row, calm, digits
from .steps import MENU, OPEN, above, find, front, label, seen, some, spot

SIZE = (1920, 1080)
# For how many units at most somebody waits for what a click opens, for what the last click changes, and for a program to start.
OPENING, LAST, STARTING = 8, 2, 25
# How often the wheel is turned for one thing at most, how far at once, and how far a tick goes in most programs.
MOST_SCROLLS, MOST_TICKS, TICK_PIXELS = 14, 10, 55
SHOWN = ("on", "checked", "pressed", "selected", "expanded", "text", "value", "name")
TOP = 29
# A thing that is close to the edge of what can be scrolled is still too far away.
EDGE = 12
# How far beside a thing the pointer may be to scroll it into view.
BESIDE = 100
# Things that do nothing when they are clicked.
PLAIN = {"label", "static", "heading", "table cell", "image", "panel", "document frame", "progress bar", "level bar"}
BUTTONS = {"push button", "button", "menu item"}
# What the wheel changes instead of the place on the page, and how close to the edge of what has to move the pointer goes at most.
TURNED, MARGINS, PLACES = {"spin button", "combo box", "slider", "scroll bar", "page tab"}, 0.08, 40
# What can be selected already, and the ways in which something has no effect: a click beside the thing, on what is selected already or switched off, once instead of twice, and words that go nowhere.
CHOSEN = ("tree item", "list item", "page tab", "table cell", "radio button")
DEAD = ("beside", "chosen", "off", "single", "write")
NONE = r"(?!)"
# For how many units nobody does anything after the last of these if the screen stays as it was.
REST = (1, 5)
# What says which thing a step is about.
THING = {"role", "name", "has", "like", "popup", "dialog", "line", "words"}
# The text of the code editor cannot be read from the screen, but its lines and letters have a fixed size, and a tick of the wheel moves it by a fixed distance.
LINE, LETTER, WIDE, MARGIN, ROLL = 19, 8.43, 14.0, 71, 50
Until = Callable[[Row], Any]
Moves = Generator["Move", Row, Any]


class Stuck(RuntimeError):
    """The task cannot be done this way. It is dropped and counted."""


@dataclass(frozen=True)
class Move:
    """`until` tells from a look whether the move has done what it was for. `slip` names what is wrong with a move that nobody should learn.

    `patience` is for how many units at most nobody does anything else before it has done that. If nothing changes at all, nobody does anything for `rest` units.
    What is `final` cannot be taken back. `box` is where the thing is that a click is meant for.
    """

    action: Action
    what: str
    until: Until | None = None
    slip: str = ""
    patience: int = 0
    rest: int = 0
    final: bool = False
    box: Box | None = None


def grid(x: float, y: float) -> tuple[int, int]:
    return to_grid(x, SIZE[0]), to_grid(y, SIZE[1])


def usable(item: Row | None) -> bool:
    """Whether the thing is there and not switched off, like a button that waits a moment before it can be used."""
    return item is not None and (item["role"] not in BUTTONS or bool(item.get("on")))


def shows(look: Row) -> list[tuple]:
    """Everything that can be read from the windows, to see whether anything has changed."""
    return [(w["role"], w["title"], w["active"], *((i["role"], *(i.get(k) for k in SHOWN), *i["box"]) for i in w["items"])) for w in look["windows"]]


class Person:
    def __init__(self, eyes: Eyes, rng: random.Random):
        self.eyes, self.rng, self.now, self.slip = eyes, rng, eyes.look(), ""
        self.pointer: tuple[int, int] = (0, 0)
        self.windows = [w["box"] for w in self.now["windows"]]
        self.rolled: dict[str, int] = {}
        self.known: dict[str, tuple[str, Box]] = {}
        self.dead = ""
        self.wrote: tuple[str, Box] | None = None

    def do(self, action: Action, what: str, until: Until | None = None, patience: int = 0, final: bool = False, box: Box | None = None) -> Moves:
        self.now, self.wrote = (yield Move(action, what, until, self.slip, patience, 0, final, box)), None
        self.windows += [w["box"] for w in self.now["windows"]]
        if isinstance(action, Click | Hover | Drag):
            self.pointer = action.end if isinstance(action, Drag) else action.point

    def point(self, box: Box, near: float = 0.2) -> tuple[int, int]:
        shift = lambda a, b: (a + b) / 2 + self.rng.uniform(-near, near) * (b - a)
        return grid(shift(box[0], box[2]), shift(box[1], box[3]))

    def spot(self, item: Row, step: Row) -> Box:
        """Where to click on a thing."""
        box = spot(item, step)
        return digits(self.eyes.desktop.screen().pixels, box) if item["role"] == "spin button" and not {"at", "off"} & {*step} else box

    def over(self, box: Box) -> tuple[int, int]:
        """Where the pointer goes before the wheel is turned: anywhere on what has to move."""
        left, top, right, bottom = box
        turned = [i["box"] for i in front(self.now)[1] if i["role"] in TURNED]
        for _ in range(PLACES):
            x, y = left + self.rng.uniform(MARGINS, 1 - MARGINS) * (right - left), top + self.rng.uniform(MARGINS, 1 - MARGINS) * (bottom - top)
            if not any(b[0] <= x <= b[2] and b[1] <= y <= b[3] for b in turned):
                break
        return grid(x, y)

    def again(self, step: Row) -> Row | None:
        """What this step has used before, which may have another name since then."""
        role, box = self.known.get(str(step), ("", []))
        return next((i for i in front(self.now)[1] if i["role"] == role and i["box"] == box), None)

    def bring(self, step: Row) -> Generator[Move, Row, Row]:
        """Scrolls until the thing is in view. The pointer goes to what has to move before that, because nobody can see where it is."""
        pixels = TICK_PIXELS
        for _ in range(MOST_SCROLLS):
            item = find(self.now, step)
            if item is None:
                # The last look may have been taken while a menu was still opening.
                self.now = self.eyes.look()
                item = find(self.now, step) or self.again(step)
            if item is None and "among" in step and _ < MOST_SCROLLS - 1:
                rows = [i for i in front(self.now)[1] if i["role"] == step["among"] and seen(i) and i.get("clip", i["box"]) and label(i)]
                if not rows:
                    raise Stuck(f"{step} is not there")
                box = seen(rows[len(rows) // 2])
                if not grid(box[0], 0)[0] < self.pointer[0] < grid(box[2], 0)[0] or not grid(0, seen(rows[0])[1])[1] < self.pointer[1] < grid(0, seen(rows[-1])[3])[1]:
                    yield from self.do(Hover(self.over(box)), "point at the list", lambda look: True)
                yield from self.do(Scroll("y", -5), "scroll the list", lambda look, before=shows(self.now): shows(look) != before, 1)
                continue
            if item is None:
                raise Stuck(f"{step} is not there")
            clip = item.get("clip")
            inside = clip is None or clip[3] - clip[1] < 4 * EDGE or clip[1] + EDGE < (item["box"][1] + item["box"][3]) / 2 < clip[3] - EDGE
            if seen(item) and inside or clip is None:
                return item
            across = item["box"][2] <= clip[0] or item["box"][0] >= clip[2]
            # On a page with a list of its parts at the side only what is above and below the thing moves with it.
            part = clip if across else [max(clip[0], item["box"][0] - BESIDE), clip[1], min(clip[2], item["box"][2] + BESIDE), clip[3]]
            (left, top), (right, bottom) = grid(*part[:2]), grid(*part[2:])
            if not (left < self.pointer[0] < right and top < self.pointer[1] < bottom):
                yield from self.do(Hover(self.over(part)), "point at what has to move", lambda look: True)
            low, high, far = (clip[0], clip[2], (item["box"][0] + item["box"][2]) / 2) if across else (clip[1], clip[3], (item["box"][1] + item["box"][3]) / 2)
            away = far - (low + high) / 2
            ticks = max(1, min(MOST_TICKS, round(abs(away) / pixels)))
            sign = (1 if away > 0 else -1) if across else (-1 if away > 0 else 1)
            before = item["box"]
            yield from self.do(Scroll("x" if across else "y", sign * ticks), f"scroll to {label(item)[:40]}", lambda look, before=before: (now := find(look, step)) is None or now["box"] != before, 1)
            now = find(self.now, step)
            if now and (moved := abs(now["box"][0 if across else 1] - before[0 if across else 1])):
                pixels = max(8, moved / ticks)
        raise Stuck(f"{step} does not come into view")

    def line(self, step: Row) -> Generator[Move, Row, Row]:
        """A part of a line in the code editor: `line` is its number, `text` what stands there, `letters` from where to where, `lines` how many the file has."""
        while True:
            window, items = front(self.now)
            pages = [i["box"] for i in items if i["role"] in ("static", "entry") and not label(i) and i["box"][3] - i["box"][1] > 150]
            if not pages:
                raise Stuck("no text is open")
            left, top, right, bottom = max(pages, key=lambda b: (b[2] - b[0]) * (b[3] - b[1]))
            rolled = self.rolled.get(step["file"], 0)
            y = top + (step["line"] - 1) * LINE - rolled
            if top + 6 * LINE * bool(rolled) <= y and y + LINE <= bottom - 12:
                break
            if not self.pointer or not grid(left, top)[0] < self.pointer[0] < grid(right, top)[0] or not grid(left, top)[1] < self.pointer[1] < grid(left, bottom)[1]:
                yield from self.do(Hover(self.over([left + 100, top + 60, right - 100, bottom - 60])), "point at the text", lambda look: True)
            ticks = max(-MOST_TICKS, min(MOST_TICKS, round((y - (top + bottom) / 2) / ROLL))) or (1 if y > top else -1)
            yield from self.do(Scroll("y", -ticks), f"scroll to line {step['line']}", None, 1)
            self.rolled[step["file"]] = max(0, min((step["lines"] - 1) * LINE, rolled + ticks * ROLL))
        width = lambda text: sum(WIDE if ord(c) > 0x2E80 else LETTER for c in text)
        first, last = step.get("letters", (len(step["text"]), len(step["text"]) + 3))
        x = left + MARGIN
        box = [round(x + width(step["text"][:first])), y + 3, round(x + width(step["text"][:last].ljust(last))), y + LINE - 3]
        if box[2] > right - 95:
            raise Stuck(f"line {step['line']} goes beyond the window")
        return {"role": "line", "name": step["text"][first:last] or "the end of the line", "box": box, "under": [], "layer": 0}

    def words(self, step: Row) -> Generator[Move, Row, tuple[Box, Box]]:
        """Where the first and the last letter of some words in a text are, once both are in view."""
        for _ in range(MOST_SCROLLS):
            place = self.eyes.ask("words", words=step["words"], n=step.get("nth", 0))["place"]
            if place is None:
                raise Stuck(f"{step['words'][:40]!r} is not written there")
            first, last, clip = place["first"], place["last"], place["clip"]
            if min(first[2] - first[0], last[3] - last[1]) < 1:
                raise Stuck(f"nobody can say where {step['words'][:40]!r} is")
            if clip[1] - 2 <= first[1] and last[3] <= clip[3] + 2:
                return first, last
            if not (grid(*clip[:2])[0] < self.pointer[0] < grid(*clip[2:])[0] and grid(*clip[:2])[1] < self.pointer[1] < grid(*clip[2:])[1]):
                yield from self.do(Hover(self.over(clip)), "point at the text", lambda look: True)
            away = first[1] - (clip[1] + clip[3]) / 2
            yield from self.do(Scroll("y", (-1 if away > 0 else 1) * max(1, min(MOST_TICKS, round(abs(away) / TICK_PIXELS)))), "scroll the text", None, 1)
        raise Stuck(f"{step['words'][:40]!r} does not come into view")

    def icon(self, program: str) -> Box:
        """Where the dock shows a program now, or the first one that is only there because it is open."""
        for name, icon in dock.icons(self.eyes.desktop).items():
            if name == program or program == OPEN and not icon.own:
                return icon.box
        raise Stuck(f"{program} is not in the dock")

    def step(self, step: Row, following: Row | None = None) -> Moves:
        """One step. It is over when the thing for the following one can be seen, or, with `gone`, when neither the window in front nor one with a title like that is there any more. With `undo` false it cannot be taken back."""
        if step.get("unless") and find(self.now, step["unless"]):
            return
        do = step.get("do", "write" if "write" in step else "press" if "keys" in step else "click")
        before = shows(self.now)
        patience = step.get("patience", OPENING if following else LAST)
        target = following and (following.get("unless") if following.get("unless") else following)
        needs = target and THING & {*target} and not {"line", "words"} & {*target}
        opened = (lambda look: usable(find(look, target)) or following.get("unless") is not None and usable(find(look, following))) if needs else (lambda look: shows(look) != before)
        if "gone" in step:
            title, patience = front(self.now)[0]["title"], OPENING
            opened = lambda look: not any(w["title"] == title or re.search(step["gone"], w["title"]) for w in look["windows"])
        end = {"until": opened, "patience": patience}
        if "dock" in step:
            left, top, right, bottom = self.icon(step["dock"])
            yield from self.do(Click(self.point([left + 15, top + 10, right - 15, bottom - 10])), f"click on {step['dock']} at the side", opened, STARTING)
            return
        if do == "press":
            yield from self.do(Press(step["keys"]), step.get("what", f"press {step['keys']}"), **end)
            return
        if do == "write" and not THING & {*step}:
            yield from self.do(TypeText(step["write"]), step.get("what", "write"), **end)
            return
        if "words" in step:
            first, last = yield from self.words(step)
            text, middle = step["words"], lambda box: [box[0] + 1, (box[1] + box[3]) // 2 - 3, max(box[0] + 2, box[2] - 1), (box[1] + box[3]) // 2 + 3]
            if do == "select":
                left, right = middle(first), middle(last)
                yield from self.do(Drag(grid(left[0], (left[1] + left[3]) / 2), grid(right[2] + 1, (right[1] + right[3]) / 2)), f"draw over “{text[:40]}”", **end)
                return
            where = [last[2] + 1, last[1] + 3, last[2] + 2, last[3] - 3] if step.get("after") else [first[0] + 1, first[1] + 3, max(first[0] + 2, last[2] - 1 if last[1] == first[1] else first[2]), first[3] - 3]
            more = {"double": {"count": 2}, "triple": {"count": 3}, "right": {"button": "right"}}.get(do, {})
            yield from self.do(Click(self.point(self.clear(where)), **more), f"{'' if do == 'click' else do + ' '}click {'behind' if step.get('after') else 'on'} “{text[:40]}”", **end)
            return
        item = yield from (self.line(step) if "line" in step else self.bring(step))
        self.known[str(step)] = item["role"], item["box"]
        name = step.get("what") or label(item)[:60] or item["role"]
        if not usable(item):
            raise Stuck(f"{name} is switched off")
        if do == "click" and item["role"] in CHOSEN and item.get("selected") and needs and not {*some(target.get("role"))} & {*BUTTONS, *MENU} and opened(self.now):
            # The page is open already.
            return
        if do == "write":
            # Whoever has just written there has the cursor in it already, and a click would change nothing.
            if self.wrote != self.known[str(step)] and (not item.get("focused") or item.get("text") and step.get("over")):
                box = self.spot(item, step)
                yield from self.do(Click(self.point(box)), f"put the cursor into {name}", lambda look: True, box=box)
            if step.get("over") and (item.get("text") or item["role"] == "spin button"):
                yield from self.do(Press("ctrl+a"), f"select what {name} says", lambda look: True)
            yield from self.do(TypeText(step["write"]), f"write into {name}", **end)
            self.wrote = self.known[str(step)]
        elif do == "drag":
            there = find(self.now, step["to"])
            if there is None or not seen(there):
                raise Stuck(f"{step['to']} is not in view")
            yield from self.do(Drag(self.point(spot(item, step)), self.point(spot(there, step["to"]))), f"drag {name} to {label(there)[:40]}", **end)
        elif do == "point":
            yield from self.do(Hover(self.point(spot(item, step))), f"point at {name}", **end)
        else:
            more = {"double": {"count": 2}, "triple": {"count": 3}, "right": {"button": "right"}}.get(do, {})
            box = self.clear(self.spot(item, step))
            yield from self.do(Click(self.point(box), **more), f"{'' if do == 'click' else do + ' '}click on {name}", **end, final=not step.get("undo", True), box=box)

    def clear(self, box: Box) -> Box:
        """The bar at the top of the desktop takes the clicks of whatever goes below it."""
        if (box[1] + box[3]) / 2 < TOP:
            raise Stuck("it is below the bar at the top")
        return box

    def beside(self, step: Row, words: bool = True) -> tuple[int, int]:
        """A place close to the thing where nothing is, as if the click had missed it, or on the words that belong to it, which in some programs do as much as the thing itself."""
        item, (window, items) = find(self.now, step), above(self.now, step["window"]) if "window" in step else front(self.now)
        if item is None or not seen(item):
            raise Stuck(f"{step} is not there to miss it")
        left, top, right, bottom = seen(item)
        named = [seen(i) for i in items if i["role"] in ("label", "static") and seen(i) and i["name"].strip(": ") and i["name"].strip(": ") == label(item).strip(": ") and i["box"] != item["box"]]
        taken = [i["box"] for i in items if (i["role"] not in PLAIN or i["role"] in (item["role"], "table cell")) and seen(i) and i["box"] != item["box"]] + [item["box"]] + ([] if words else named)
        inside = window["box"]
        spots = [(x, y) for far in (17, 22, 30) for x, y in ((right + far, (top + bottom) // 2), (left - far, (top + bottom) // 2), ((left + right) // 2, bottom + far), ((left + right) // 2, top - far))]
        good = [(x, y) for x, y in spots if inside[0] + 8 < x < inside[2] - 8 and max(inside[1] + 8, TOP) < y < inside[3] - 8 and not any(b[0] - 4 <= x <= b[2] + 4 and b[1] - 4 <= y <= b[3] + 4 for b in taken)]
        if words and named and (not good or self.rng.random() < 0.6):
            return self.point(named[0])
        if not good:
            raise Stuck(f"nothing is free around {step}")
        return grid(*self.rng.choice(good[:4]))

    def chosen(self, but: str) -> Row:
        """Something that is selected or open already, so that a click on it changes nothing. `but` is a pattern for the names of what does change something."""
        _, items = front(self.now)
        good = [i for i in items if i["role"] in CHOSEN and seen(i) and label(i) and not re.search(but, label(i)) and (i.get("selected") or i["role"] == "radio button" and i.get("checked"))]
        if not good:
            raise Stuck("nothing is selected here")
        return self.rng.choice(good)

    def off(self) -> Row:
        """A button that is switched off."""
        good = [i for i in front(self.now)[1] if i["role"] in BUTTONS and seen(i) and label(i) and not usable(i)]
        if not good:
            raise Stuck("nothing is switched off here")
        return self.rng.choice(good)

    def idle(self, dead: Row, step: Row) -> Moves:
        """What does nothing, once or several times. `how` has some of DEAD, and the first one that is possible here is taken. `but` is for chosen(), `words` for beside()."""
        for how in dead["how"]:
            try:
                if how == "beside":
                    where, what = self.beside(step, dead.get("words", True)), f"click beside {label(find(self.now, step))[:40]}"
                elif how == "chosen":
                    item = self.chosen(dead.get("but", NONE))
                    where, what = self.point(seen(item)), f"click on {label(item)[:40]}, which is selected already"
                elif how == "off":
                    item = self.off()
                    where, what = self.point(seen(item)), f"click on {label(item)[:40]}, which is switched off"
                elif how == "single" and step.get("do") == "double":
                    item = yield from (self.line(step) if "line" in step else self.bring(step))
                    where, what = self.point(self.clear(spot(item, step))), f"click only once on {label(item)[:40]}"
                elif how == "write" and "write" in step and THING & {*step} and (item := find(self.now, step)) and not item.get("focused"):
                    where, what = None, "write without a cursor"
                else:
                    continue
                break
            except Stuck:
                continue
        else:
            raise Stuck("nothing here does nothing")
        self.dead = how
        for left in reversed(range(dead["times"])):
            action = Click(where) if where else TypeText(step["write"])
            self.now = yield Move(action, what, None, "idle", 0, self.rng.randint(*REST) if not left else self.rng.randint(1, 2))
            self.pointer = where or self.pointer

    def task(self, row: Row) -> Moves:
        """`astray` are the places where somebody looks first who does not know the way: before which step, how each is opened, and how it is left again. Opening them is not to be learned, leaving them is.

        `dead` is something that has no effect, before which step, how it goes wrong and how often it is tried. Only what follows it is to be learned. Without anything like that in view it is left out.
        """
        steps = row["steps"]
        for n, step in enumerate(steps):
            following = steps[n + 1] if n + 1 < len(steps) else None
            for place in [p for p in row.get("astray", ()) if p.get("at", 0) == n]:
                self.slip = "elsewhere"
                for one, then in zip(place["open"], [*place["open"][1:], None]):
                    yield from self.step(one, then)
                self.slip = ""
                for one, then in zip(place["leave"], [*place["leave"][1:], step]):
                    yield from self.step(one, then)
            if (dead := row.get("dead")) and dead["at"] == n:
                try:
                    yield from self.idle(dead, step)
                except Stuck:
                    self.now = self.eyes.look()
            yield from self.step(step, following)


def hurry(desktop: Desktop, person: Person, moves: Moves) -> int:
    """Makes all the moves one after the other, each as soon as the one before has done what it was for. Returns how many there were."""
    count, look = 0, None
    while True:
        try:
            move = moves.send(look)
        except StopIteration:
            return count
        for command in to_commands(move.action, SIZE):
            desktop.act(command)
        count += 1
        calm(desktop, 0.25, 3.0)
        look, end = person.eyes.look(), time.monotonic() + max(1, move.patience)
        while move.until and not move.until(look) and time.monotonic() < end:
            time.sleep(0.2)
            look = person.eyes.look()

