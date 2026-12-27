"""A picture of our web desktop, and the same one on a larger screen with its page at another place."""

import math
from collections.abc import Mapping
from dataclasses import dataclass

import numpy as np

SIZE = WIDE, HIGH = 1280, 720
# The page is between the frame of the browser and the bar. Both are empty in one column, and a larger screen has more of it.
TOP, LOW, EMPTY = 87, 676, 800
BAR, DESK = (32, 33, 36), {False: (223, 227, 234), True: (30, 31, 34)}
# The backgrounds that the pages have in dark mode, and the upper edge of the shop, which looks the same in both.
PANELS = (24, 25, 28), (27, 28, 31), (30, 30, 33), (30, 31, 34), (34, 35, 39), (35, 35, 38), (38, 39, 43), (42, 43, 47), (43, 43, 47)
SHOP = 19, 25, 33
# The shadow around a page that doesn't fill the screen, as os.js draws it: how far down it lies, how soft it is, and how dark.
SHADOW = 1, 6, 0.35
# The name of a program shows above its button on the bar while the pointer is there: its rows, its color, and the middle of the first button and of the next.
NAME, GRAY, BUTTONS = slice(651, 672), (60, 64, 67), range(85, 85 + 42 * 10, 42)
AROUND = 8

Spot = tuple[float, float]


@dataclass(frozen=True)
class Place:
    """How much wider and higher the new screen is, and how far the page is from the left and the upper edge of its part of the screen."""

    more: tuple[int, int]
    page: tuple[int, int]

    def by(self, x: float, y: float) -> tuple[int, int]:
        """How far something moves that is here on the old screen."""
        return self.page if TOP <= y < LOW else (self.more[0] * (x >= EMPTY), self.more[1] * (y >= LOW))


def is_desktop(picture: np.ndarray) -> bool:
    beside = slice(EMPTY - 20, EMPTY + 20)
    return picture.shape == (HIGH, WIDE, 3) and bool((picture[LOW:, [*range(6), *range(EMPTY - 20, EMPTY + 20)]] == BAR).all() and (picture[:TOP, beside] == picture[:TOP, EMPTY : EMPTY + 1]).all())


def is_dark(picture: np.ndarray) -> bool | None:
    """Whether the desktop is in dark mode. None if the page doesn't tell."""
    some = picture[TOP:LOW:4, ::4]
    if sum((some == color).all(2).mean() for color in PANELS) >= 0.1:
        return True
    return None if (picture[TOP + 4, 4] == SHOP).all() or (some.min(2) >= 120).mean() < 0.2 else False


def name_in(picture: np.ndarray) -> slice | None:
    """The columns of the name above the bar, with those at its edge that it only covers in part."""
    row, sides = (picture[NAME.start + 2] == GRAY).all(1), (picture[NAME.start + 5 : NAME.stop - 5] == GRAY).all((0, 2))
    for x in BUTTONS:
        if (picture[[NAME.start + 1, NAME.stop - 2], x - 6 : x + 7] == GRAY).all():
            left = right = x
            while left and (row[left - 1] or sides[left - 1]):
                left -= 1
            while right < WIDE - 1 and (row[right + 1] or sides[right + 1]):
                right += 1
            return slice(max(left - 1, 0), right + 2)
    return None


def around(picture: np.ndarray, name: slice) -> np.ndarray:
    """What is around a name, and nothing where it is itself."""
    left = max(name.start - AROUND, 0)
    part = picture[NAME.start - AROUND : LOW, left : name.stop + AROUND].astype(np.int16)
    part[AROUND : AROUND + NAME.stop - NAME.start, name.start - left : name.stop - left] = -1
    return part


def under_name(path: str, pictures: Mapping[str, np.ndarray], names: Mapping[str, slice | None]) -> np.ndarray | None:
    """What a name hides: the same place in the nearest picture of the session that is the same all around it, or one color if that is all there is around it."""
    order, name = list(pictures), names[path]
    here, at = around(pictures[path], name), order.index(path)
    for other in sorted(order, key=lambda p: abs(order.index(p) - at)):
        its = names[other]
        if (not its or its.stop + AROUND < name.start or name.stop + AROUND < its.start) and np.abs(here - around(pictures[other], name)).max() <= 2:
            return pictures[other][NAME, name]
    outside = here[here[:, :, 0] >= 0]
    return np.broadcast_to(outside[0].astype(np.uint8), (NAME.stop - NAME.start, name.stop - name.start, 3)) if np.ptp(outside, axis=0).max() <= 2 else None


def ground(place: Place, dark: bool) -> np.ndarray:
    """The part of the new screen between the frame of the browser and the bar, with the shadow of the page and without the page."""
    down, soft, strength = SHADOW

    def shade(begins: int, length: int, whole: int) -> np.ndarray:
        inside = lambda at: math.erf((at - begins) / soft / math.sqrt(2)) / 2
        return np.array([inside(at + 0.5) - inside(at + 0.5 - length) for at in range(whole)])

    (right, below), (wide, high) = place.page, place.more
    rows, columns = shade(below + down, LOW - TOP, LOW - TOP + high), shade(right, WIDE, WIDE + wide)
    return np.round(np.array(DESK[dark]) * (1 - strength * np.outer(rows, columns)[..., None])).astype(np.uint8)


def moved(picture: np.ndarray, place: Place, dark: bool, name: slice | None, under: np.ndarray | None) -> np.ndarray:
    """The picture on the new screen. A name stays above its button, and `under` is what it has hidden."""
    (wide, high), (right, below) = place.more, place.page
    page = picture[TOP:LOW].copy()
    if name:
        page[NAME.start - TOP : NAME.stop - TOP, name] = under
    middle = ground(place, dark)
    middle[below : below + LOW - TOP, right : right + WIDE] = page
    frame, bar = (np.concatenate([part[:, :EMPTY], np.repeat(part[:, EMPTY : EMPTY + 1], wide, 1), part[:, EMPTY:]], 1) for part in (picture[:TOP], picture[LOW:]))
    out = np.concatenate([frame, middle, bar])
    if name:
        there = slice(NAME.start + high, NAME.stop + high), name
        cover = covers(picture[NAME, name].astype(float), under.astype(float))
        out[there] = np.round(np.where(cover < 1, cover * GRAY + (1 - cover) * out[there], picture[NAME, name])).astype(np.uint8)
    return out


def covers(shown: np.ndarray, under: np.ndarray) -> np.ndarray:
    """How much of each pixel a name covers. It has round corners, and its first and last column may be covered only in part."""
    cover, edge = np.ones((*shown.shape[:2], 1)), np.zeros(shown.shape[:2], bool)
    edge[:, [0, -1]] = True
    for rows in (slice(None, 5), slice(-5, None)):
        edge[rows, :6] = edge[rows, -6:] = True
    to_gray = np.array(GRAY) - under[edge]
    cover[edge, 0] = np.clip(((shown[edge] - under[edge]) * to_gray).sum(1) / np.maximum((to_gray**2).sum(1), 1), 0, 1)
    return cover
