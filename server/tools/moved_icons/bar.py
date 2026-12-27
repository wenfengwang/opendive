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
# The dot of a running program: how many hundredths of each pixel it covers, from which row and column of the cell on, and its color.
DOT = np.array([[3, 53, 83, 80, 43, 0], [56, 100, 100, 100, 100, 39], [91, 100, 100, 100, 100, 74], [91, 100, 100, 100, 100, 73], [56, 100, 100, 100, 100, 39], [2, 52, 83, 80, 42, 0]])
DOT_AT, DOT_COLOR = (31, 3), (233, 84, 32)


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
    """`names` are those with a fixed place, and `after` those after the line. `end` is where the fixed ones end, and `last` where everything ends. `open` and `lit` say for each cell, first the fixed ones, whether it has a dot and a light background."""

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

    def cell_at(self, y: float) -> int | None:
        """The number of the cell at this height. Those after the line are counted on."""
        if self.top <= y < self.end:
            return int((y - self.top) // CELL)
        if not self.after or not self.end <= y < self.last + 12:
            return None
        return len(self.names) + min(max(0, int((y - self.end - LINE) // CELL)), len(self.after) - 1)


@dataclass(frozen=True)
class Drawn:
    """What is drawn for a session: the icons with a fixed place as they were and as they are now, those that get a dot, and another order of the programs after the line that run from the beginning."""

    was: list[str]
    now: list[str]
    dots: list[str]
    after: list[str]

    def places(self, after: Sequence[str]) -> list[int]:
        """Which of the cells after the line comes first, second and so on. Programs that were started later stay behind the others, and the trash stays the last."""
        return sorted(range(len(after)), key=lambda k: self.after.index(after[k]) if after[k] in self.after else len(self.after))

    def down(self, bar: Bar, cell: int) -> int | None:
        """How many pixels an icon moves down, or None if it's gone."""
        fixed = len(self.was)
        if cell < fixed:
            return CELL * (self.now.index(self.was[cell]) - cell) if self.was[cell] in self.now else None
        return CELL * (len(self.now) - fixed + self.places(bar.after).index(cell - fixed) - (cell - fixed))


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
            tops += [end + LINE + CELL * k for k in range(len(after))]
            colorful = lambda y: bool((np.ptp(strip[y : y + CELL, 2:10], axis=2) > 60).any())
            return Bar(look, top, names, after, end, end + int(full[-1]) + 1 if len(full) else end, [colorful(y) for y in tops], [bool(rest[y + 4, 20:50].min() > 15) for y in tops])
    return None


def _line(strip: np.ndarray, empty: np.ndarray, rest: np.ndarray, y: int) -> bool:
    line = strip[y + 1, 12:58]
    return bool(np.ptp(line, axis=0).max() <= 3 and np.abs(line - empty[y + 1, 12:58]).min() > 9 and rest[y - 2 : y + 1, 3:66].max() <= 6 and rest[y + 2, 3:66].max() <= 6)


def with_icons(picture: np.ndarray, bar: Bar, drawn: Drawn, icons: Icons) -> np.ndarray:
    """The bar's part of a picture with the icons as drawn. Those that it already shows move with their dots and their light background."""
    empty, strip = icons.empty[bar.look], picture[:, :BAR].astype(np.int16)
    by, out, old = CELL * (len(drawn.now) - len(drawn.was)), strip.copy(), bar.tops()
    clear = slice(bar.top, max(bar.last, bar.last + by, bar.end, bar.end + by))
    out[clear] = empty[clear]

    def put(top: int, end: int, down: int) -> None:
        here, there = slice(top, end), slice(top + down, end + down)
        out[there] = _behind(strip[here], empty[here], empty[there])

    for cell, y in enumerate(old):
        if (down := drawn.down(bar, cell)) is not None:
            put(y, min(y + CELL, max(bar.end, bar.last)), down)
    if bar.last > bar.end:
        put(bar.end, bar.end + LINE, by)
        put(old[-1] + CELL, max(old[-1] + CELL, bar.last), by)
    for k, name in enumerate(drawn.now):
        y = bar.top + CELL * k
        if name not in drawn.was:
            icon, cell = icons.icons[name], slice(y, y + CELL)
            out[cell] = np.where(np.abs(icon).max(2, keepdims=True) > 3, icon + empty[cell], empty[cell])
        if name in drawn.dots:
            dot = slice(y + DOT_AT[0], y + DOT_AT[0] + DOT.shape[0]), slice(DOT_AT[1], DOT_AT[1] + DOT.shape[1])
            out[dot] = np.round(out[dot] + DOT[..., None] / 100 * (np.array(DOT_COLOR) - out[dot]))
    return np.clip(out, 0, 255).astype(np.uint8)


def usual_dots(picture: np.ndarray, bar: Bar) -> bool:
    """Do all dots have the usual color? It's another one if the user has chosen another color for the desktop. A program with several windows has several dots."""
    return all((np.abs(picture[y : y + CELL, 2:10].astype(int) - DOT_COLOR).max(2) <= 2).any() for y, dot in zip(bar.tops(), bar.open) if dot)


def _behind(part: np.ndarray, old: np.ndarray, new: np.ndarray) -> np.ndarray:
    """A part of the bar with another background: the less it differs from the old one, the more of the new one shows."""
    difference = np.abs(part - old).max(2, keepdims=True)
    return np.clip(np.round(part + (1 - np.minimum(difference / 40, 1)) * (new - old)), 0, 255)


def _name_end(picture: np.ndarray, top: int) -> int | None:
    """Where the box of a name ends if one begins at this height beside the bar. Some windows have the color of its frame, so its dark inside shows the end."""
    if top + NAME_HIGH >= HIGH:
        return None
    part = picture[top : top + NAME_HIGH].astype(np.int16)
    if np.abs(part[4:-4, 79:82] - 34).max() > 6 or np.abs(part[[0, -1], 88:96] - 70).max() > 8 or np.abs(part[1, 88:96] - 34).max() > 14:
        return None
    dark = part[3, 88:].max(1) <= 50
    return None if dark.all() else 88 + int(dark.argmin()) + 6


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
