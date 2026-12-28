"""One recorded session on a larger screen: its pictures, its clicks and their boxes."""

import json
import random
import re
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np
from moved_icons.bar import Stay
from moved_icons.session import action_of, spots

from .page import SIZE, Place, is_dark, is_desktop, moved, name_in, under_name

# A screen grows by so many times 16×9 pixels. Up to 1456×819, the model still gets it in six tiles. One in ten stays as it is, because a page often does fill the screen.
STEPS = 0, *range(3, 12)
# A click on one of the looks in the settings.
LOOK = re.compile(r"settings\.ap_")
Row = dict[str, Any]


def draw(name: str, attached: bool) -> Place:
    """The same session always gets the same place. If the page is `attached`, it stays at the left and right above the bar."""
    rng = random.Random(f"page 1 {name}")
    steps = rng.choice(STEPS)
    wide, high = more = 16 * steps, 9 * steps
    return Place(more, (0, high) if attached else (rng.randint(0, wide), rng.randint(0, high)))


def on_new(place: Place, spot: Sequence[float], by: tuple[int, int]) -> list[int]:
    """A place in thousandths of the old screen in thousandths of the new one."""
    return [round((value * old / 1000 + add) * 1000 / (old + more)) for value, old, add, more in zip(spot, SIZE, by, place.more)]


def pixels(spot: Sequence[float]) -> tuple[float, float]:
    return spot[0] * SIZE[0] / 1000, spot[1] * SIZE[1] / 1000


def owner(session: Row) -> str:
    """Whose desktop it is. All sessions with the same one begin in the same look."""
    found = re.search(r"(?:en|zh)\d{3}b?(?=-)", session["id"])
    return found[0] if found else session["id"]


def looks(units: Sequence[Row], pictures: Mapping[str, np.ndarray], dark: bool) -> dict[str, bool]:
    """Whether the desktop is dark in each picture. Only a click on another look changes that, and the next picture shows it. Other pictures don't count, because a photo or a shade can cover the page."""
    out, asked = {}, False
    for unit in units:
        if path := unit.get("screen"):
            now = is_dark(pictures[path]) if asked else None
            dark = out.setdefault(path, dark if now is None else now)
            asked = False
        asked = asked or changes_look(unit)
    return out


def changes_look(unit: Row) -> bool:
    return bool(LOOK.match(str((unit.get("info") or {}).get("target"))))


def move(session: Row, pictures: Mapping[str, np.ndarray], dark: bool = False) -> tuple[list[Row], dict[str, np.ndarray], Row]:
    """The session's units and pictures on a larger screen, and a note about it. `pictures` are in the order in which they're shown, and `dark` is how the desktop looks at the beginning."""
    if "window" in session["info"]:
        raise Stay("recorded with a window of its own")
    if not pictures:
        raise Stay("no pictures")
    if not all(shown := [is_desktop(picture) for picture in pictures.values()]):
        raise Stay("something else besides the web desktop" if any(shown) else "not on the web desktop")
    names = {path: name_in(picture) for path, picture in pictures.items()}
    under = {path: under_name(path, pictures, names) for path, name in names.items() if name}
    attached = any(what is None for what in under.values())
    place = draw(session["id"], attached)
    if not any(place.more):
        raise Stay("drawn to stay")

    look = looks(session["units"], pictures, dark)
    new = {path: moved(picture, place, look[path], None if attached else names[path], under.get(path)) for path, picture in pictures.items()}

    units = json.loads(json.dumps(session["units"]))
    for unit in units:
        if action := action_of(unit):
            for _, spot, _ in spots(action):
                spot[:] = on_new(place, spot, place.by(*pixels(spot)))
            unit["action"] = json.dumps(action, ensure_ascii=False) if isinstance(unit["action"], str) else action
        if box := (unit.get("info") or {}).get("box"):
            by = place.by(*pixels([(box[0] + box[2]) / 2, (box[1] + box[3]) / 2]))
            box[:] = on_new(place, box[:2], by) + on_new(place, box[2:], by)
    return units, new, {"screen": [old + more for old, more in zip(SIZE, place.more)], "page": [*place.page], **({"dark": True} if dark else {}), **({"attached": True} if attached else {})}
