"""Made tasks from other screens, so that another step has to come first than usual.

Each way to start has a word for what that step is about: to "scroll", to go to another "week" or "page", to open a "list" of values, a "menu"
or a "new" event, to "search" the shop, to find the right "cell" of a table or a "slider", or to make a "choice" among a few buttons. With "done"
a usual step has been taken already and must not be repeated. The request must make sense on each screen, and what the first step needs must
be known from it or from the screen.
"""

import random
import re
from collections import Counter
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from itertools import islice
from pathlib import Path
from typing import Any

from closed_loop.tasks_world.calendar import minutes
from sd_server.native.format import SCROLL_PIXELS_PER_TICK
from task_maker.make import PAGES
from task_maker.operations import OPERATIONS
from task_maker.tasks import world
from task_maker.world import World

Row = dict[str, Any]
Inputs = tuple[tuple[Any, ...], ...]
FOLDERS = ("sent", "drafts", "archive", "spam", "trash")
# How many mails and photos can be seen at once, how high a row of a table is, and the hours that the calendar shows at its two ends, all measured on the pages.
MAILS, PHOTOS, IN_A_LINE, ROW_PIXELS, MORNING, EVENING = 13, 12, 4, 23, 600, 840
# One turn of the wheel by the reference solution, and more than any list is long.
TURN, END = 6, 60
# Words that mean something else on another screen, and words that say on which day an event is.
HERE = re.compile(r"\b(?:this|the current|the open|the selected) (?:e?mail|message|sheet|tab|page|folder|event|photo|picture|album|product|item|one|week|month|view)s?\b|\bon (?:my|the|this) screen\b|\bin front of me\b|"
                  r"\b(?:currently|already) open\b|\bright here\b|这封|这页|这一页|这条|这周|这个?星期(?![一二三四五六日天])|这个月|本周|本月|当前|眼前|屏幕上|正开着|打开着|正在看")
DAY = re.compile(r"\b(?:mon|tues|wednes|thurs|fri|satur|sun)day\b|\b(?:today|tomorrow|tonight)\b|\b(?:january|february|march|april|may|june|july|august|september|october|november|december)\b|"
                 "[周期拜][一二三四五六日天]|[一二三四五六七八九十]号|今天|明天|后天|今晚|明早|明晚", re.I)


@dataclass(frozen=True)
class Start:
    """`query` has the address of a page, and `before` the inputs that lead from there to the first screen. Some starts need another route."""

    first: str
    screen: str
    query: Row = field(default_factory=dict)
    before: Inputs = ()
    route: str | None = None


def mail(w: World, change: Row, rng: random.Random) -> Iterator[Start]:
    mails = change["args"].get("mails") or [change["args"]["mail"]]
    inbox = [m["id"] for m in sorted(w.mails.values(), key=lambda m: m["time"], reverse=True) if m["folder"] == "inbox"]
    if not {*mails} <= {*inbox}:
        return
    place, end = inbox.index(mails[0]), ("scroll", "mail.list", END)
    yield Start("page", "another folder is open", {"mailfolder": rng.choice(FOLDERS)})
    yield Start("page", "another mail is open", before=(("click", f"mail.row_{rng.choice([m for m in inbox[: MAILS - 1] if m not in mails])}"),))
    if place < len(inbox) - MAILS - 1:
        yield Start("scroll", "the mails are scrolled to their end", before=(end,))
    if place >= MAILS:
        yield Start("scroll", "the mails are scrolled to their beginning")
    if change["op"] not in ("mail_label", "mail_move"):
        return
    to_it = [end] if place >= MAILS - 1 else []
    if len(mails) == 1:
        first, screen = ("menu", "the mail is open, the menu of its labels is not") if change["op"] == "mail_label" else ("done", "the mail is open already")
        yield Start(first, screen, before=(*to_it, ("click", f"mail.row_{mails[0]}")), route="open")
    if len(mails) == 1 or all(inbox.index(m) < MAILS - 1 for m in mails):
        yield Start("done", "the mails are ticked already", before=(*to_it, *(("click", f"mail.cb_{m}") for m in mails)), route="tick")


def turned(count: int) -> Inputs:
    return (("click", f"calendar.{'next' if count > 0 else 'prev'}"),) * abs(count)


def calendar(w: World, change: Row, rng: random.Random) -> Iterator[Start]:
    args, new = change["args"], change["op"] == "event_new"
    if not new and "event" not in args:
        return
    event = args if new else w.events[args["event"]]
    monday, start = w.today - timedelta(days=w.today.weekday()), minutes(event["start"])
    weeks, route = (date.fromisoformat(event["date"]) - monday).days // 7, "slot" if new else None
    yield Start("week", "the calendar shows another week", before=turned(weeks + rng.choice((-3, -2, -2, -1, -1, 1, 1, 2, 2, 3))), route=route)
    if weeks:
        yield Start("done", "the calendar shows the week of the event already", before=turned(weeks), route=route)
    if (start + 30 if new else minutes(event["end"])) <= EVENING:
        yield Start("scroll", "the calendar shows the evening", before=(*turned(weeks), ("scroll", "calendar.grid", END)), route=route)
    if start >= MORNING:
        yield Start("scroll", "the calendar shows the early morning", before=(*turned(weeks), ("scroll", "calendar.grid", -END)), route=route)
    if new:
        yield Start("new", "no event is being written", before=turned(rng.choice((-1, 0, 1, 2))), route="button")
    else:
        days = rng.choice([n for n in (-1, 0, 1, 2) if (w.today + timedelta(days=n)).isoformat() != event["date"]])
        yield Start("menu", "the calendar shows one other day", before=(("click", "calendar.view_btn"), ("click", "calendar.view_day"), *turned(days)))


def shop(w: World, change: Row, rng: random.Random) -> Iterator[Start]:
    args = change["args"]
    product = args.get("product")
    other = rng.choice([i for i, p in w.products.items() if p["cat"] != (args.get("kind") or w.products[product]["cat"])])
    home, cart, *found = {"shoppage": "home"}, {"shoppage": "cart"}, {"shoppage": "search", "shopq": w.kinds[w.products[other]["cat"]]}, {"shoppage": "product", "shopproduct": other}
    if product not in w.cart and product not in w.saved:
        yield Start("search", "another page of the shop is open", rng.choice([cart, *found]))
    else:
        yield Start("page", "another page of the shop is open", rng.choice([home, *found]))
        if product in [*w.cart][:-1]:
            yield Start("scroll", "the cart is scrolled to its end", cart, (("scroll", "shop.page", END),))
        if product in w.saved:
            yield Start("scroll", "the cart is scrolled to its beginning", cart)
    if change["op"] == "cart" and product not in w.cart and product not in w.saved:
        colors, page = {c["name"]: c["id"] for c in w.products[product]["colors"]}, {"shoppage": "product", "shopproduct": product}
        chosen = [*([f"shop.color_{colors[args['color']]}"] if args["color"] else []), *([f"shop.size_{args['size']}"] if args["size"] else [])]
        if args["count"] > 1:
            yield Start("list", "the product is open, the list of quantities is not", page, tuple(("click", name) for name in chosen))
        if chosen:
            yield Start("choice", "the product is open, what it should be like is not chosen", page)
        else:
            yield Start("done", "the product is open already", page)
    if change["op"] == "shop_look":
        done = {"shoppage": "search", "shopq": w.kinds[args["kind"]]}
        if args["sort"] and not args["filter"] and not args["brand"]:
            yield Start("list", "the search is done, the list of orders is closed", done)
        if args["filter"] or args["brand"]:
            yield Start("done", "the search is done already", done)
        if args["sort"] or args["filter"]:
            yield Start("scroll", "the search is done and its page is scrolled to its end", done, (("scroll", "shop.page", END),))


def sheet(w: World, change: Row, rng: random.Random) -> Iterator[Start]:
    names, row = [*w.sheets], int(change["args"]["cell"][1:])
    here = names.index(change["args"]["sheet"])
    yield Start("page", "another sheet is open", {"sheettab": rng.choice([n for n in range(len(names)) if n != here])})
    # Whenever the cell comes into sight again, so does the first row, which has the names of the columns.
    if ticks := [n for n in range(2, TURN + 1) if (n - 1) * SCROLL_PIXELS_PER_TICK > row * ROW_PIXELS]:
        yield Start("scroll", "the rows of the table are scrolled out of sight", {"sheettab": here}, (("scroll", "sheet.grid", rng.choice([*ticks, END])),))
    others = [ref for ref in w.sheets[names[here]] if ref != change["args"]["cell"] and ref[1:] != "1"]
    yield Start("cell", "another cell of the table is chosen", {"sheettab": here}, (("click", f"sheet.c_{rng.choice(others)}"),))
    yield Start("done", "the cell is chosen already", {"sheettab": here}, (("click", f"sheet.c_{change['args']['cell']}"),), route="type")


def settings(w: World, change: Row, rng: random.Random) -> Iterator[Start]:
    control = w.controls[change["args"]["name"]]
    yield Start("page", "another page of the settings is open", {"setpage": rng.choice([page for page in PAGES if page != control.page])})
    if control.sub:
        yield Start("page", "the page above is open", {"setpage": control.page})
    if control.how == "menu":
        yield Start("list", "the setting is there, the list of its values is closed", {"setpage": control.sub or control.page})
    if control.how == "slider":
        yield Start("slider", "the slider is there", {"setpage": control.page}, route=rng.choice(("side click", "side drag")))
    if "{}" in control.rect:
        yield Start("choice", "the choices are there", {"setpage": control.sub or control.page})


def photos(w: World, change: Row, rng: random.Random) -> Iterator[Start]:
    photo = change["args"]["photo"]
    place, lines = [*w.photos].index(photo), -(-len(w.photos) // IN_A_LINE)
    if place < lines * IN_A_LINE - PHOTOS:
        yield Start("scroll", "the photos are scrolled to their end", before=(("scroll", "photos.grid", END),))
    if place >= PHOTOS:
        yield Start("scroll", "the photos are scrolled to their beginning")
    if albums := [a for a in w.albums if a not in w.photos[photo]["albums"]]:
        yield Start("page", "an album is open that lacks the photo", before=(("click", f"photos.{rng.choice(albums)}"),))


STARTS = {f.__name__: f for f in (mail, calendar, shop, sheet, settings, photos)}
# What a change is about if it can begin on another screen. Opening a folder or a tab can not.
ABOUT = {"mail": {"mail", "mails"}, "calendar": {"event", "start"}, "shop": {"product", "kind"}, "sheet": {"cell"}, "settings": {"name"}, "photos": {"photo"}}


def makes_sense(row: Row, w: World) -> bool:
    """Whether the request means the same on every screen, and whether it tells how to find an event that is not in this week."""
    change = row["changes"][0]
    event = w.events.get(change["args"].get("event"))
    week = w.today - timedelta(days=w.today.weekday())
    far = event and not week <= date.fromisoformat(event["date"]) < week + timedelta(days=7)
    return "read" not in change and not HERE.search(row["request"]) and not (far and not DAY.search(row["request"]))


def elsewhere(row: Row, w: World, rng: random.Random) -> list[Row]:
    """The task from every such screen. `before` has the inputs that lead there."""
    first, *others = row["changes"]
    app = OPERATIONS[first["op"]].app
    if app not in STARTS or not ABOUT[app] & first["args"].keys() or not makes_sense(row, w):
        return []
    out = []
    for start in STARTS[app](w, first, rng):
        query = {"apps": row["start"]["apps"], "app": app, **start.query, "cookie": row["start"]["cookie"]}
        changes = [first | ({"route": start.route} if start.route else {}), *others]
        out.append(row | {"changes": changes, "start": query, "before": start.before, "first": start.first, "from": start.screen})
    return out


def in_turns(screens: Sequence[Sequence[Row]]) -> Iterator[Row]:
    """One task from each screen after the other, and none twice."""
    waiting, taken = [iter(some) for some in screens], set()
    while waiting:
        for some in [*waiting]:
            row = next((row for row in some if row["id"] not in taken), None)
            if row:
                taken.add(row["id"])
                yield row
            else:
                waiting.remove(some)


def pick(rows: Sequence[Row], worlds: Path, want: Mapping[str, int], times: int, rng: random.Random, earlier: Iterable[Row] = ()) -> list[Row]:
    """So many tasks for each kind of first step, half of them in each language and as evenly as possible from all screens. No task comes more than
    `times` times, those in `earlier` lists included, so the rarest kinds should come first. `as` names each use of a task."""
    out: list[Row] = []
    used = Counter(row["id"] for row in earlier)
    for first, count in want.items():
        for lang in ("en", "zh"):
            found: list[Row] = []
            for _ in range(times):
                screens: dict[str, list[Row]] = {}
                for row in rng.sample(rows, len(rows)):
                    if row["lang"] == lang and used[row["id"]] < times:
                        for each in elsewhere(row, world(worlds / row["contents"])[0], rng):
                            if each["first"] == first:
                                screens.setdefault(each["from"], []).append(each)
                seldom = [sorted(some, key=lambda row: used[row["id"]]) for some in screens.values()]
                for row in islice(in_turns(seldom), count // 2 - len(found)):
                    used[row["id"]] += 1
                    found.append(row | {"as": f"{row['id']}-{used[row['id']]}"})
            out += found
    return out
