"""Chooses the short tasks in which somebody looks in other places first, or does something that has no effect, see Person.find.

    "looks": [{"path": ["Tools"], "dialog": false}, {"deck": "Styles"}]    menus, dialogs and parts of the side bar that do not have the command
    "dead": {"how": "beside", "times": 2, "then": "tool"}                  what is tried in vain, how often, and on which way it goes on afterwards
"""

import random
from collections import Counter

from .commands import Row, at_hand, routes
from .person import LETTERS, PROGRAMS, corners

SEARCHED = IN_VAIN = 0.15
PLACES = {1: 4, 2: 4, 3: 2}
MOST = 0.25
TIMES = {1: 5, 2: 3, 3: 2}
# Something that is open or selected already comes most often, then a place beside the right one, then a command that comes too early.
HOWS = {"dock": 0.17, "tab": 0.06, "again": 0.17, "beside": 0.35, "early": 0.25}
SWITCHES = {"Bold", "Italic", "Underline", "Strikeout", "SuperScript", "SubScript"}


def top(place: Row) -> str:
    return place.get("deck") or place["path"][0]


def look_elsewhere(rows: list[Row], near: dict[str, list[Row]], seed: int, share: float = SEARCHED) -> list[Row]:
    """Gives some tasks one to three wrong places. None of them comes up in more than a quarter of the cases."""
    rng, often, out = random.Random(seed), Counter(), {}
    order = [row for row in rows if near.get(f"{row['app']} {row['command']}")]
    rng.shuffle(order)
    for row in order[: round(share * len(rows))]:
        some: list[Row] = []
        for _ in range(rng.choices([*PLACES], [*PLACES.values()])[0]):
            free = [p for p in near[f"{row['app']} {row['command']}"] if top(p) not in map(top, some) and often[top(p)] < max(2, MOST * often.total())]
            if free:
                some.append(rng.choices(free, [1 / (1 + often[top(p)]) for p in free])[0])
                often[top(some[-1])] += 1
        if some:
            out[row["id"]] = {"looks": [{k: v for k, v in p.items() if k in ("path", "dialog", "deck", "title")} for p in some]}
    return [row | out.get(row["id"], {}) for row in rows]


def chances(row: Row, known: dict) -> list[str]:
    """What can be done in vain in this task."""
    app, at, name = row["app"], row["place"]["at"][0] if row["place"] else {}, row["command"].removeprefix(".uno:")
    opened = row["start"]["open"]
    alone = sum(PROGRAMS[f["file"].rpartition(".")[2]] == app for f in opened) == 1 and opened[-1]["file"] == row["goal"]["file"]
    single = {"scalc": lambda: bool({"cells", "columns", "rows"} & {*at}) and corners(at)[:2] == corners(at)[2:], "simpress": lambda: {*at} == {"slide"}, "swriter": lambda: {*at} == {"paragraphs"} and at["paragraphs"][0] == at["paragraphs"][-1] and name not in LETTERS}[app]
    seen = "tool" in at_hand(known.get(row["command"], []), app, at or None)
    return [how for how, can in {
        "dock": alone, "tab": alone and app == "scalc" and opened[-1]["at"].get("sheet") == at.get("sheet", opened[-1]["at"].get("sheet")), "again": bool(at) and single(),
        "beside": seen, "early": bool({"thing", "table"} & {*at}) and not seen or app == "swriter" and "words" in at and name in SWITCHES and row["begins"] != "selected",
    }.items() if can]


def do_in_vain(rows: list[Row], catalog: Row, seed: int, share: float = IN_VAIN) -> list[Row]:
    rng, out = random.Random(seed), {}
    known = {app: routes(catalog, app) for app in catalog}
    can = {row["id"]: chances(row, known[row["app"]]) for row in rows if "looks" not in row}
    for how, part in sorted(HOWS.items(), key=lambda kv: sum(kv[0] in some for some in can.values())):
        free = [id for id, some in can.items() if how in some and id not in out]
        for id in rng.sample(free, min(len(free), round(part * share * len(rows)))):
            out[id] = {"dead": {"how": how, "times": rng.choices([*TIMES], [*TIMES.values()])[0]}}
    for row in rows:
        if out.get(row["id"], {}).get("dead", {}).get("how") == "beside":
            ways = {r.kind for r in known[row["app"]][row["command"]] if r.kind in ("menu", "keys")}
            out[row["id"]]["dead"]["then"] = rng.choice(["tool", *sorted(ways)])
    return [row | out.get(row["id"], {}) for row in rows]
