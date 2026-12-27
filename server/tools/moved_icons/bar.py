"""The bar at the left of the Ubuntu desktop in a picture with 1920×1080 pixels."""

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image

SIZE = WIDE, HIGH = 1920, 1080
# All in pixels: how wide the bar is, how high the cell of an icon, where the first cell begins, and where the button for all programs does.
BAR, CELL, FIRST, LAST = 70, 68, 31, 1005
# With large text, the cells begin 7 pixels lower.
LOWER = (0, 7)
# This line divides the programs with a fixed place from what comes after them: programs that are only there because they're open, and the trash.
LINE = 3
MOST = 14
# How far below the top of its cell the box with an icon's name begins. It's 31 for the settings.
NAME_TOPS, NAME_HIGH = (18, 31), 31


class Stay(Exception):
    """The session keeps its pictures, and why."""


class Icons:
    """The empty bar in its two looks, and each icon as what it adds to that."""

    def __init__(self, path: Path):
        with np.load(path) as file:
            glass, names, icons = file["bg"].astype(np.int16), file["names"], file["icons"].astype(np.int16)
        solid = np.full_like(glass, 19)
        solid[LAST:] = glass[LAST:]
        self.empty = {"glass": glass, "solid": solid}
        self.icons = {str(name): icon for name, icon in zip(names, icons, strict=True)}
        self.points = {name: np.nonzero(np.abs(icon).max(2) > 60) for name, icon in self.icons.items()}
        self.colors = {name: self.icons[name][where] for name, where in self.points.items()}

    def name(self, cell: np.ndarray) -> str | None:
        """Which icon a cell shows, by what it adds to the empty bar."""
        share, name = max((float((np.abs(cell[where] - self.colors[name]).max(1) <= 14).mean()), name) for name, where in self.points.items())
        return name if share >= 0.85 else None


@dataclass(frozen=True)
class Bar:
    """`names` are those with a fixed place, and `after` those after the line. `end` is where the fixed ones end, and `last` where everything ends."""

    look: str
    top: int
    names: list[str | None]
    after: list[str]
    end: int
    last: int
    open: list[bool]
    lit: list[bool]

    def tops(self) -> list[int]:
        return [self.top + CELL * k for k in range(len(self.names))] + [self.end + LINE + CELL * k for k in range(len(self.after))]

    def cell_at(self, y: float) -> int | str | None:
        """The number of a cell with a fixed place, or "after" for everything after the line."""
        if self.top <= y < self.end:
            return int((y - self.top) // CELL)
        return "after" if self.after and self.end <= y < self.last + 12 else None


def read(path: Path) -> np.ndarray | None:
    with Image.open(path) as image:
        return np.array(image.convert("RGB")) if image.size == SIZE else None


def bar_of(picture: np.ndarray, icons: Icons) -> Bar | None:
    strip = picture[:, :BAR].astype(np.int16)
    for look, empty in icons.empty.items():
        if np.abs(strip[60:LAST, 1:3] - empty[60:LAST, 1:3]).max(2).mean() > 1:
            continue
        rest = np.abs(strip - empty)
        for top in (FIRST + lower for lower in LOWER):
            divided = next((n for n in range(1, MOST) if _line(strip, empty, rest, top + CELL * n)), None)
            count = divided or next((n for n in range(MOST) if rest[top + CELL * n : top + CELL * (n + 1), 10:60].max() < 12), MOST)
            edges = [top + CELL * k + e for k in range(count) for e in (0, 1, CELL - 2, CELL - 1)]
            if not count or rest[edges, 3:60].max() > 6:
                continue
            added = lambda y: strip[y : y + CELL] - empty[y : y + CELL]
            tops = [top + CELL * k for k in range(count)]
            names = [icons.name(added(y)) for y in tops]
            if sum(name is not None for name in names) * 2 < count:
                continue
            end = top + CELL * count
            full = np.nonzero(rest[end:LAST, 3:66].max((1, 2)) > 6)[0]
            after, y = [], end + LINE
            while divided and y + CELL <= LAST and rest[y : y + CELL, 10:60].max() >= 12:
                after.append(icons.name(added(y)) or "?")
                y += CELL
            colorful = lambda y: bool((np.ptp(strip[y : y + CELL, 2:10], axis=2) > 60).any())
            return Bar(look, top, names, after, end, end + int(full[-1]) + 1 if len(full) else end, [colorful(y) for y in tops], [bool(rest[y + 4, 20:50].min() > 15) for y in tops])
    return None


def _line(strip: np.ndarray, empty: np.ndarray, rest: np.ndarray, y: int) -> bool:
    line = strip[y + 1, 12:58]
    return bool(np.ptp(line, axis=0).max() <= 3 and np.abs(line - empty[y + 1, 12:58]).min() > 9 and rest[y - 2 : y + 1, 3:66].max() <= 6 and rest[y + 2, 3:66].max() <= 6)


def with_icons(picture: np.ndarray, bar: Bar, names: Sequence[str], order: Sequence[str], icons: Icons) -> np.ndarray:
    """The bar's part of a picture with the icons in this order. Those that it already shows move with their dots and their light background."""
    empty, strip = icons.empty[bar.look], picture[:, :BAR].astype(np.int16)
    by, out = CELL * (len(order) - len(names)), strip.copy()
    clear = slice(bar.top, max(bar.last, bar.last + by, bar.end, bar.end + by))
    out[clear] = empty[clear]

    def put(here: slice, there: slice) -> None:
        out[there] = _behind(strip[here], empty[here], empty[there])

    for k, name in enumerate(order):
        cell = slice(bar.top + CELL * k, bar.top + CELL * (k + 1))
        if name in names:
            y = bar.top + CELL * names.index(name)
            put(slice(y, y + CELL), cell)
        else:
            icon = icons.icons[name]
            out[cell] = np.clip(np.where(np.abs(icon).max(2, keepdims=True) > 3, icon + empty[cell], empty[cell]), 0, 255)
    if bar.last > bar.end:
        put(slice(bar.end, bar.last), slice(bar.end + by, bar.last + by))
    return out.astype(np.uint8)


def _behind(part: np.ndarray, old: np.ndarray, new: np.ndarray) -> np.ndarray:
    """A part of the bar with another background: the less it differs from the old one, the more of the new one shows."""
    difference = np.abs(part - old).max(2, keepdims=True)
    return np.clip(np.round(part + (1 - np.minimum(difference / 40, 1)) * (new - old)), 0, 255)


def _name_end(picture: np.ndarray, top: int) -> int | None:
    """Where the box of a name ends if one begins at this height beside the bar."""
    if top + NAME_HIGH >= HIGH:
        return None
    part = picture[top : top + NAME_HIGH].astype(np.int16)
    if np.abs(part[4:-4, 79:82] - 34).max() > 6 or np.abs(part[[0, -1], 88:96] - 70).max() > 8 or np.abs(part[1, 88:96] - 34).max() > 14:
        return None
    x = 88
    while x < 700 and np.abs(part[[0, -1], x] - 70).max() <= 8:
        x += 1
    return x + 13


def name_beside(picture: np.ndarray, bar: Bar) -> tuple[int, int, int] | None:
    """The name of an icon if one is shown: the number of its cell, counted from the top over the line, and the top and the right end of its box."""
    found = [(k, y + by, end) for k, y in enumerate(bar.tops()) for by in NAME_TOPS if (end := _name_end(picture, y + by))]
    if len(found) > 1:
        raise Stay("two names are shown")
    return found[0] if found else None


def looks_usual(picture: np.ndarray, icons: Icons) -> bool:
    """Does it have the usual bar with something over it, or one of the usual icons anywhere?"""
    edge = picture[60:LAST, 1:3].astype(np.int16)
    return any(np.abs(edge - empty[60:LAST, 1:3]).max(2).mean() <= 1 for empty in icons.empty.values()) or any(_anywhere(picture, icons, name) for name in ("settings", "files", "browser", "terminal"))


def _anywhere(picture: np.ndarray, icons: Icons, name: str) -> bool:
    ys, xs = icons.points[name]
    found = np.ones((HIGH - CELL, WIDE - BAR), bool)
    for k in np.linspace(0, len(ys) - 1, 90).astype(int):
        view = picture[ys[k] : ys[k] + HIGH - CELL, xs[k] : xs[k] + WIDE - BAR]
        found &= (np.abs(view.astype(np.int16) - icons.colors[name][k] - 22) <= 12).all(2)
        if not found.any():
            return False
    return True
