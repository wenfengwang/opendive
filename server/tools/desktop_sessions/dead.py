"""Puts steps that bring nothing into what an open vision model has done in real software. Where a trained model has never seen one, it does the same thing again and again, or waits for ever.

    dead(moves, row, times, rng)    the same moves, but at one place comes a step that brings nothing, `times` times in a row, and after it another action, which works

Which steps bring nothing is a guess from the pictures and from what the other model said it did. So whoever plays these moves has to look whether
anything happens, and has to drop the run then.
"""

import math
import random
import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import replace
from typing import Any

import numpy as np
from sd_server.native.format import Action, Click, Press, Scroll, TypeText, to_grid, to_pixel

from .real import SAME_PLACE, Move

PLAIN, ASIDE, SWITCH_WIDTH = 10, range(30, 111, 4), 45
NEAREST = 6
# A row that is open or selected has another colour than what is this far above and below. Its words are within this box.
ROW, BOX = 44, (40, 9)
# How often each kind is taken where there are several, by what a trained model does wrong most often.
WEIGHTS = {"open already": 40, "beside": 40, "one click": 14, "no selection": 7, "grey button": 14, "no cursor": 14}
# "Click on the dark style to switch to dark mode" is about no switch.
SWITCH, TICK, LIST = (re.compile(rf"(?<!\bto )\b({names})", re.IGNORECASE) for names in ("toggle|switch", "checkbox|check box|radio", "drop-?down|combo"))
STAYS = re.compile(r"\b(side ?bar|(left|side|slides?) (panel|pane|menu)|navigation|tab|thumbnail)\b", re.IGNORECASE)
SELECTS, SHORT = re.compile(r"\bto select (it|the)\b", re.IGNORECASE), 30
# A click beside one of these hits it all the same, or closes the menu that it is in.
WIDE = re.compile(r"\b(menu|option|side ?bar|panel|navigation|entry|item|row|tab|list)\b", re.IGNORECASE)
OPENS = re.compile(r"\b(menu|right-click|drop-?down|combo)\b", re.IGNORECASE)
# The buttons at the left side of the screen touch each other. A click on the one of the program that is in front only shows its name.
DOCK, BUTTONS = 36, {"browser": ("browser", (17, 56)), "files": ("folder", (17, 121)), "settings": ("panel", (17, 375))}
BUTTON_NEAR = 20
FIELD = re.compile(r"\b(search|field|box|bar|input)\b", re.IGNORECASE)
KEYS = {"f2": (re.compile(r"\brename", re.IGNORECASE), "Press F2 to rename it."), "delete": (re.compile(r"\b(trash|delete)\b", re.IGNORECASE), "Press Delete to delete it.")}
CREATE, FOLDER = re.compile(r"\bcreate\b", re.IGNORECASE), re.compile(r"\bnew folder\b", re.IGNORECASE)
# The field for the name of a new folder, as seen from the button. A click on that button while it is grey takes the cursor out of the field.
FIELD_FROM_BUTTON = -100, 87
Way = tuple[str, int, int, list[Move]]


def dead(moves: Sequence[Move], row: Mapping[str, Any], times: int, rng: random.Random) -> list[Move]:
    ways = [way for number in range(len(moves)) for way in found(moves, number, row, times, rng)]
    if not ways:
        return [*moves]
    kinds = [*dict.fromkeys(kind for kind, *_ in ways)]
    kind = rng.choices(kinds, [WEIGHTS[kind] for kind in kinds])[0]
    _, start, end, instead = rng.choice([way for way in ways if way[0] == kind])
    return [*moves[:start], *instead, *moves[end:]]


def found(moves: Sequence[Move], number: int, row: Mapping[str, Any], times: int, rng: random.Random) -> Iterator[Way]:
    """What could come instead of some moves from this one on: the kind, the first and the last of them, and the new ones."""
    app, move, following = row["app"], moves[number], moves[number + 1] if number + 1 < len(moves) else None
    if move.screen is None or following is None:
        return
    action, before = move.action, moves[number - 1] if number else None

    def way(kind: str, vain: Action, *then: Move, helps: str, instead: int = 1) -> Iterator[Way]:
        if not same(vain, then[0].action):
            steps = [Move(vain, None, f"This brings nothing: {kind}.", dead=kind, helps=helps) for _ in range(times)]
            yield kind, number, number + instead, [replace(steps[0], screen=move.screen), *steps[1:], *then]

    # A click elsewhere closes a menu, and takes the pointer off what is to be scrolled and the cursor out of a field.
    free = not (before and (isinstance(before.action, Click) and before.action.button == "right" or OPENS.search(before.about))) and not isinstance(action, Scroll | TypeText)
    for point in [one.action.point for one in moves[:number] if stays(one) and lit(move.screen, one.action.point) or one is before and selects(one)][-1:] + in_front(moves[:number], row):
        if free:
            yield from way("open already", Click(point), replace(move, screen=None), helps="the next step")
    if isinstance(action, Click) and action.count == 2:
        once, enter = Click(action.point), Move(Press("enter"), None, "Press Enter to open what is selected.")
        yield from way("one click", once, replace(move, screen=None), helps="two clicks")
        if app == "files":
            yield from way("one click", once, enter, helps="a key")
            yield from way("no selection", enter.action, Move(once, None, "Select it first."), enter, helps="to select it first")
    if isinstance(action, Click):
        for key, (name, about) in KEYS.items():
            if action.button == "right" and isinstance(following.action, Click) and name.search(following.about):
                yield from way("no selection", Press(key), Move(Click(action.point), None, "Select it first."), Move(Press(key), None, about), helps="to select it first", instead=2)
                yield from way("no selection", Press(key), move, helps="the menu")
            elif action.button == "left" and following.action == Press(key):
                yield from way("no selection", Press(key), move, helps="to select it first")
        if isinstance(following.action, TypeText) and len(following.action.text) <= SHORT and action.button == "left" and FIELD.search(move.about):
            yield from way("no cursor", following.action, move, helps="a click into it first")
        # In the settings of the browser a whole row is lit up under the pointer, and too much changes when that ends.
        if free and not (app == "browser" and before and not stays(before)) and (point := beside(move, rng)):
            yield from way("beside", Click(point), replace(move, screen=None), helps="the right place")
    if isinstance(action, TypeText) and before and FOLDER.search(before.about) and isinstance(following.action, Click) and CREATE.search(following.about):
        x, y, height, width = place_of(following.action, move.screen)
        field = Click(grid((x + FIELD_FROM_BUTTON[0], y + FIELD_FROM_BUTTON[1]), width, height))
        yield from way("grey button", following.action, Move(field, None, "Click into the field for the name.", unseen=True), replace(move, screen=None), helps="to type the name first")


def same(one: Action, other: Action) -> bool:
    if isinstance(one, Click) and isinstance(other, Click):
        return math.dist(one.point, other.point) <= SAME_PLACE and (one.button, one.count) == (other.button, other.count)
    return one == other


def in_front(done: Sequence[Move], row: Mapping[str, Any]) -> list[tuple[int, int]]:
    """The button of the program that is being used, if that has been opened with it before, or had been open from the beginning."""
    start, button = BUTTONS.get(row["app"], ("", None))
    opened = button and (start in row["start"] or any(isinstance(move.action, Click) and math.dist(move.action.point, button) <= BUTTON_NEAR for move in done))
    return [button] if opened else []


def simple(action: Action) -> bool:
    return isinstance(action, Click) and (action.button, action.count) == ("left", 1) and action.point[0] >= DOCK


def stays(move: Move) -> bool:
    """Whether this was a click on something that is open from then on, such as a folder at the side of the window."""
    return simple(move.action) and bool(STAYS.search(move.about)) and not SWITCH.search(move.about)


def selects(move: Move) -> bool:
    return simple(move.action) and bool(SELECTS.search(move.about))


def lit(screen: np.ndarray, point: tuple[int, int]) -> bool:
    """Whether the row at this point has a colour of its own."""
    height, width = screen.shape[:2]
    x, y = to_pixel(point[0], width), to_pixel(point[1], height)
    here, *around = ([tuple(color) for color in screen[at - BOX[1]:at + BOX[1], max(0, x - BOX[0]):x + BOX[0]].reshape(-1, 3)] for at in (y, y - ROW, y + ROW) if BOX[1] <= at < height - BOX[1])
    return all(max(set(here), key=here.count) != max(set(other), key=other.count) for other in around)


def beside(move: Move, rng: random.Random) -> tuple[int, int] | None:
    """A blank place next to what the move goes to. The whole row of a switch may react, so there it is one behind the edge of the box around the row."""
    at_the_end = SWITCH.search(move.about) or LIST.search(move.about)
    if move.action.point[0] < DOCK or not at_the_end and (WIDE.search(move.about) or TICK.search(move.about)):
        return None
    x, y, height, width = place_of(move.action, move.screen)
    if at_the_end:
        spots = [(x + far, y) for far in ASIDE if far > SWITCH_WIDTH and plain(move.screen, x + far, y) and (move.screen[y, x + SWITCH_WIDTH // 2:x + far] != move.screen[y, x + far]).any()]
    else:
        spots = [(x + across * far, y + down * far) for far in ASIDE for across, down in ((1, 0), (-1, 0), (0, 1), (0, -1)) if plain(move.screen, x + across * far, y + down * far)]
    return grid(rng.choice(spots[:NEAREST]), width, height) if spots else None


def place_of(action: Click, screen: np.ndarray) -> tuple[int, int, int, int]:
    height, width = screen.shape[:2]
    return to_pixel(action.point[0], width), to_pixel(action.point[1], height), height, width


def grid(point: tuple[int, int], width: int, height: int) -> tuple[int, int]:
    return to_grid(point[0], width), to_grid(point[1], height)


def plain(screen: np.ndarray, x: int, y: int) -> bool:
    """Whether everything around this point has the same colour."""
    part = screen[max(0, y - PLAIN):y + PLAIN + 1, max(0, x - PLAIN):x + PLAIN + 1]
    return part.shape[:2] == (2 * PLAIN + 1, 2 * PLAIN + 1) and bool((part == part[0, 0]).all())
