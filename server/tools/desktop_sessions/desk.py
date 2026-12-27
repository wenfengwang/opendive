"""Every session on the web desktop has a desk of its own: its programs stand in another order, and the page has another place, size and zoom.

If something is in the same place in all recordings, a model learns the place and not what the thing looks like. The desktops for testing keep the desk that they come with.
"""

import random
from typing import Any

# What lies between the address and the bar on a screen of 1280 x 720, below its first rows, and how much of it stays free at least. Before the zoom, a page is about as wide and high as usual.
TOP, AREA, FREE = 87, (1280, 589), (40, 20)
SIZES, ZOOMS = ((1100, 1300), (530, 610)), (0.85, 1.05)


def window(rng: random.Random) -> str:
    """The left and the upper edge of the page, its width and height on the screen, and its zoom."""
    zoom = round(rng.uniform(*ZOOMS), 2)
    sides = [round(rng.uniform(least * zoom, min(most * zoom, whole - free))) for (least, most), whole, free in zip(SIZES, AREA, FREE)]
    return ",".join(map(str, [*(rng.randint(0, whole - side) for whole, side in zip(AREA, sides)), *sides, zoom]))


def with_desk(row: dict[str, Any], name: str, number: int) -> dict[str, Any]:
    """The same desk for all runs that only the words or the contents tell apart. What the start of the task sets itself stays as it is."""
    alike = row.get("alone", {}).get("begins") or row.get("twin") or name
    rng, programs = random.Random(f"desk/{number}/{alike}"), row["start"]["apps"].split(",")
    return row | {"start": {"bar": ",".join(rng.sample(programs, len(programs))), "window": window(rng)} | row["start"]}
