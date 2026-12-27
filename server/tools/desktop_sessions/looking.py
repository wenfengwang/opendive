"""Looks for the thing that a request is about in all places where it could be, one after the other.

In a task with `looks`, the thing can't be seen when the user asks for it. `places` has where to look, first to last, and `target` the elements in
which it shows. Once one of them is in view, the usual steps of the task go on from there. If the thing isn't there at all, everything in these places
has to have been in view before the computer says so, and nothing may be changed.

The first of the places can be `wrong`. Then the thing is only found further on. The way to such a place stays in the session, but nobody learns it.
What is learned is to go on to the next place once it is clear that the thing isn't in this one.
"""

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from closed_loop.tasks import Action, Click, Obs, Task, norm
from closed_loop.tasks_world import calendar, mail, settings, sheet, shop
from closed_loop.tasks_world.core import active, fill, guarded, scroll, to_app
from task_maker.operations import OPERATIONS, entered, found, searched
from task_maker.tasks import build, world
from task_maker.world import World

Row = dict[str, Any]
BEGUN, FOUND, AT_ONCE = "begun", "found", "at once"


@dataclass(frozen=True)
class Place:
    """`way` has the next step toward it, or None once it is on the screen. `things` has the elements that can be in view there, and `region` what is scrolled to see them all."""

    app: str
    way: Callable[..., list[Action] | None]
    things: Callable[..., Iterable[str]] = lambda w, o, *what: ()
    region: str = ""


@dataclass(frozen=True)
class Look(Task):
    """A task that begins with a search. `seen` has what has been in view so far, and `toward` the number of the place to which the last step leads.
    If the thing isn't there, the task is done once that is certain."""

    seen: set[Any] = field(default_factory=set)
    toward: list[int] = field(default_factory=list)


def folder(w: World, o: Obs, name: str) -> list[Action] | None:
    s = mail.M(o)
    return None if (s["view"], s["folder"]) == ("list", name) else [Click((f"mail.folder_{name}",))]


def mails_with(w: World, o: Obs, words: str) -> list[Action] | None:
    s = mail.M(o)
    return None if s["view"] == "search" and norm(s["query"]) == norm(words) else entered(o, "mail.search", s["qtext"], words)


def label_menu(w: World, o: Obs, of: str) -> list[Action] | None:
    return None if mail.M(o).get("menu") == "label_menu" else OPERATIONS["mail_label"].step(w, o, "tick", mails=[of], label="", on=True)


def file_of(w: World, o: Obs, i: str) -> list[Action] | None:
    s = mail.M(o)
    return None if (s["view"], s["open"]) == ("msg", i) else mail.opened(i).step(o)


def week(w: World, o: Obs, monday: str) -> list[Action] | None:
    c = calendar.C(o)
    if (c["view"], c["week"]) == ("week", monday):
        return None
    choosing = c.get("menu") == "view_menu" and c["view"] != "week"
    return (None if choosing else calendar.leave(o)) or calendar.week_of(o, monday)


def events_with(w: World, o: Obs, words: str) -> list[Action] | None:
    c = calendar.C(o)
    if c["view"] == "search" and norm(c["search"]["query"]) == norm(words):
        return None
    return entered(o, "calendar.search", c["qtext"], words) if "calendar.search" in o.rects else [Click(("calendar.search_btn",))]


def products_with(w: World, o: Obs, words: str) -> list[Action] | None:
    s = shop.SH(o)
    return None if s["page"] == "search" and norm(s["query"]) == norm(words) else searched(o, words)


def product(w: World, o: Obs, i: str, words: str) -> list[Action] | None:
    s = shop.SH(o)
    return None if (s["page"], s["product"]) == ("product", i) else found(o, i, words)


def looks_of(w: World, o: Obs, i: str, words: str) -> list[str]:
    return [*(f"shop.color_{c['id']}" for c in w.products[i]["colors"]), *(f"shop.size_{x}" for x in w.products[i]["sizes"])]


def names_in(w: World, o: Obs, name: str) -> list[str]:
    """The names of the rows and columns."""
    return [f"sheet.c_{ref}" for ref, value in w.sheets[name].items() if value and (ref[0] == "A" or ref[1:] == "1")]


def all_photos(w: World, o: Obs) -> list[Action] | None:
    s = o.state["photos"]
    return [Click(("photos.close",))] if s["open"] else [Click(("photos.all",))] if s["album"] else None


def settings_with(w: World, o: Obs, words: str) -> list[Action] | None:
    return fill(o, "settings.search", settings.ST(o)["search"], words)


def page(w: World, o: Obs, name: str, sub: str = "") -> list[Action] | None:
    return settings.on_page(o, name, sub or None)


def controls_on(w: World, o: Obs, name: str, sub: str = "") -> list[str]:
    return [f"settings.{c.rect.format(c.values[0])}" for i, c in w.controls.items() if (c.page, c.sub or "") == (name, sub) and w.reachable(i)]


PLACES = {
    "mail.folder": Place("mail", folder, lambda w, o, *_: map(mail.row, mail.M(o)["list"]), "mail.list"),
    "mail.search": Place("mail", mails_with, lambda w, o, *_: map(mail.row, mail.M(o)["list"]), "mail.list"),
    "mail.labels": Place("mail", label_menu, lambda w, o, *_: [f"mail.lab_{i}" for i in w.labels]),
    "mail.file": Place("mail", file_of, lambda w, o, *_: ["mail.att_0"], "mail.msg"),
    "calendar.week": Place("calendar", week),
    "calendar.search": Place("calendar", events_with, lambda w, o, *_: [f"calendar.res_{i}" for i in calendar.C(o)["search"]["results"]], "calendar.results"),
    "calendar.names": Place("calendar", lambda w, o: None, lambda w, o: [f"calendar.cal_{i}" for i in w.calendars]),
    "shop.search": Place("shop", products_with, lambda w, o, *_: [f"shop.title_{i}" for i in shop.SH(o)["results"] or ()], "shop.page"),
    "shop.product": Place("shop", product, looks_of, "shop.page"),
    "shop.cart": Place("shop", lambda w, o: shop.in_cart_page(o), lambda w, o: [*(f"shop.del_{x['line']}" for x in shop.SH(o)["cart"]), *(f"shop.sdel_{i}" for i in shop.SH(o)["saved"])], "shop.page"),
    "sheet.tab": Place("sheet", lambda w, o, name: sheet.tab(o, name), names_in, "sheet.grid"),
    "chat.names": Place("chat", lambda w, o: None, lambda w, o: [f"chat.conv_{i}" for i in w.convs], "chat.side"),
    "photos.all": Place("photos", all_photos, lambda w, o: [f"photos.{i}" for i in o.state["photos"]["shown"]], "photos.grid"),
    "settings.search": Place("settings", settings_with, lambda w, o, *_: [f"settings.sr_{i}" for i in settings.ST(o)["results"] or ()]),
    "settings.page": Place("settings", page, controls_on, "settings.content"),
}


def next_look(w: World, places: Sequence[Sequence[str]], seen: set[Any], toward: list[int], o: Obs) -> list[Action]:
    """What it takes until everything in these places has been in view. Nothing once it has, and while something loads."""
    for number, (name, *what) in enumerate(places):
        place = PLACES[name]
        if number in seen:
            continue
        toward[:] = [number]
        if active(o) != place.app or place.app not in o.state:
            return to_app(place.app)
        if o.state[place.app].get("loading"):
            return []
        if (steps := place.way(w, o, *what)) is not None:
            return steps
        things = {*place.things(w, o, *what)}
        if (number, BEGUN) not in seen:
            seen |= {(number, BEGUN), *((number, BEGUN, name) for name in things)}
        # A mail that comes in only now is at the top of a list that has been scrolled down.
        things = {name for name in things if (number, BEGUN, name) in seen}
        seen |= {(number, name) for name in things & o.rects.keys()}
        if hidden := sorted(name for name in things if (number, name) not in seen and name in o.state["os"].get("covered", ())):
            # `guarded` first closes what covers it.
            return [Click((hidden[0],))]
        if any((number, name) not in seen for name in things):
            return scroll(o, place.region, 1) if place.region else []
        seen.add(number)
    return []


def look_task(row: Row, worlds: Path) -> Task:
    """The request of a task with `looks`. With a question or a sentence of the computer in `asks`, the thing isn't there."""
    w, task, places, target = world(worlds / row["contents"])[0], build(row, worlds), row["looks"]["places"], {*row["looks"]["target"]}
    seen: set[Any] = set()
    toward: list[int] = []
    tabs = {change["args"]["sheet"] for change in row["changes"] if "sheet" in change["args"]}

    def steps(o: Obs) -> list[Action]:
        # In contents without the thing, something else can have the name of its element.
        if "asks" not in row and target & o.rects.keys() and (not tabs or o.state["sheet"]["sheet"] in tabs):
            seen.update({FOUND} if BEGUN in seen else {FOUND, AT_ONCE})
        seen.add(BEGUN)
        if FOUND not in seen:
            return guarded(lambda o: next_look(w, places, seen, toward, o))(o)
        toward.clear()
        return task.next_actions(o)

    def nowhere(o: Obs) -> bool:
        return {*range(len(places))} <= seen and FOUND not in seen and task.done(o)

    return Look(row["id"], task.spec, row["lang"], "made", row["request"], task.app, nowhere if "asks" in row else task.done, steps, seen=seen, toward=toward)
