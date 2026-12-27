"""What lists of training sessions teach: the same tables for every list, to look at before a training starts.

    python tools/list_totals.py old.jsonl new.jsonl

The tables need some of the extra fields in docs/design/session-file.md.
"""

import argparse
import re
from collections import Counter
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

from clear_moments.early import heard
from sd_server.native.format import Action, Status, action_to_json
from sd_server.native.session_file import Session, StoredUnit, read

GROUPS = DESKTOPS, SMALL, PEOPLE, REAL = "our own desktops", "small applications", "recorded by people", "other real software"
SOURCES = {"OpenDive desktop applications": DESKTOPS, "OpenDive runtime for made applications": SMALL, "xlangai/AgentNet": PEOPLE, "OS-Copilot/OS-Atlas-data": PEOPLE}
QUIET, FINAL = (0, 0.2, 1, 2, 3, 4, 5, 6), (0, 1, 2, 3)
STEPS = {0: "none", 1: "1", 2: "2 or 3", 4: "4 to 7", 8: "8 or more"}
CONTROLS = (
    (r"os\.(app|grid)_", "open another application"),
    (r"mail\.(row|cb)_", "a mail in the list"),
    (r"(calendar\.ev|chat\.conv)_", "open an event or a conversation"),
    (r"calendar\.(next|prev|mini_|today)", "go to another week"),
    (r"mail\.(folder|label)_|settings\.(nav_|go_|search|wifi_details)|sheet\.tab_|shop\.(cart_btn|nav_|logo)", "go to another page, folder or sheet"),
    (r"calendar\.(create|slot_)", "start a new event"),
    (r"settings\.sel_|calendar\.view_btn|shop\.(sort_btn|cat_btn|qty_btn)", "open a drop-down list"),
    (r"settings\.sw_|calendar\.cal_", "a switch or a tick box"),
    (r"settings\.(ap|style)_", "one of several choices"),
    (r"settings\.(vol|bright|alertvol)", "a slider"),
    (r"sheet\.c_", "a cell in a table"),
    (r"shop\.(search|tile_)", "search the shop"),
    (r"shop\.(save|inc|dec|del|sdel|move|add)_", "a button next to an item"),
    (r"mail\.(m|tb)_", "a button for a mail"),
    (r"os\.note_close_|shop\.nl_nothanks|\w+\.(pop|qc)_(close|x)", "close something in the way"),
)


@dataclass(frozen=True)
class Request:
    """When it starts and ends, in seconds, the unit in which the next one starts, and the units in between that have actions."""

    start: float
    end: float
    until: int
    actions: tuple[int, ...]


def origin(session: Session) -> str:
    names = {source.name for source in session.sources}
    return next((where for name, where in SOURCES.items() if name in names), REAL)


def spans(session: Session) -> list[tuple[float, float]]:
    words = session.info.get("words") or []
    if session.info.get("kind") == "remark" or not words:
        return []
    return [(r["starts"], r["ends"]) for r in session.info.get("requests", ())] or [(words[0]["t"], words[-1]["end"])]


def requests(session: Session) -> list[Request]:
    """The requests whose first action is known. One that comes before the model has done anything for the last one goes together with it. One that comes while the model is still at work is left out."""
    acts, found = [k for k, unit in enumerate(session.units) if unit.reply.action], []
    for start, end in spans(session):
        done = [k for k in acts if k < int(start)]
        if found and not any(k >= int(found[-1][0]) for k in done):
            found[-1][1] = end
        elif not done or isinstance(session.units[done[-1]].reply.action, Status):
            found.append([start, end])
    untils = [*(int(start) for start, _ in found[1:]), len(session.units)]
    return [Request(start, end, until, tuple(k for k in acts if int(start) <= k < until)) for (start, end), until in zip(found, untils)]


def quiet(session: Session, k: int) -> float:
    """How long the user has been quiet at the end of unit k."""
    return max(0.0, k + 1 - max(word["end"] for word in session.info["words"] if word["t"] < k + 1))


def answers(session: Session, request: Request) -> Iterator[tuple[int, str]]:
    """The units from the first word of a request to its first action, and what the model does in them."""
    for k in range(int(request.start), request.actions[0] + 1 if request.actions else request.until):
        unit = session.units[k]
        more = session.info.get("kind") == "unfinished" or any(k + 1 <= word["t"] < request.end for word in session.info["words"])
        yield k, "not learned" if not unit.learn else "acts" if unit.reply.action else "waits for more" if more else "waits after the end"


def kind(action: Action) -> str:
    (name, body), = action_to_json(action).items()
    if name == "CLICK" and isinstance(body, dict):
        return "right click" if body.get("button") == "right" else {2: "double click", 3: "triple click"}.get(body.get("count"), "click")
    return name.lower()


def need(session: Session, unit: StoredUnit) -> str:
    """What a step needs: on our own desktops by the control, in small applications as their maker says, and in other sessions by the kind of action."""
    where, target, name = origin(session), unit.info.get("target") or "", kind(unit.reply.action)
    if where == DESKTOPS:
        if name == "hover" and re.search(r"\.(list|page|grid|rail|side|main)$", target):
            name = "scroll"
        return next((what for rule, what in CONTROLS if re.match(rule, target)), name)
    return session.info.get("first", name) if where == SMALL else name


def program(session: Session, k: int) -> str:
    """Which program unit k is about, by the last request before it or by the session."""
    begun = [request for request in session.info.get("requests", ()) if int(request["starts"]) <= k]
    return begun and begun[-1].get("app") or session.info.get("app", "not given")


def span(bounds: Sequence[float], seconds: float) -> str:
    k = max(n for n, bound in enumerate(bounds) if bound <= seconds)
    return f"{bounds[k]} to {bounds[k + 1]} s" if k + 1 < len(bounds) else f"{bounds[k]} s or more"


def ends(session: Session) -> Iterator[tuple[str, str]]:
    """For each action, how many steps the model has taken since it last said that a task was done or can't be done, and whether it says so now or goes on. An interrupt is neither of them, and it isn't a step."""
    steps = 0
    for unit in session.units:
        if unit.reply.action and unit.reply.action != Status("interrupt"):
            done = isinstance(unit.reply.action, Status)
            yield next(name for least, name in reversed(STEPS.items()) if least <= steps), ("done" if done else "goes on") + ("" if unit.learn else ", not learned")
            steps = 0 if done else steps + 1


def count(session: Session) -> Counter:
    counts: Counter = Counter()
    units, info, found, where = session.units, session.info, requests(session), origin(session)
    folder = session.id.rpartition("/")[0] or "no folder"
    begun = [request for request in found if request.actions]
    mark = lambda k: units[k].info.get("mark") or {}
    marked = [request for request in begun if "word" in mark(request.actions[0])]
    learning = [k for k, unit in enumerate(units) if unit.learn and unit.reply.action]
    learned, made = len(learning), where in (DESKTOPS, SMALL)
    for part in ("all", "made" if made else "real"):
        counts.update({(part, "sessions"): 1, (part, "learned"): learned})
    counts.update(("program", where, "all" if made else program(session, k)) for k in learning)
    counts.update(("steps", where, *end) for end in ends(session))
    if wrong := info.get("wrong_places"):
        counts["wrong places", min(wrong, 3), where] += 1
    counts.update({
        "hours": len(units) * session.unit_seconds / 3600, "requests": len(spans(session)), "known": len(found), "marked": len(marked), "nobody asks": int(not found),
        ("language", info.get("language", "not given")): 1, ("folder", folder, "sessions"): 1, ("folder", folder, "learned"): learned, ("folder", folder, "known"): len(found), ("folder", folder, "marked"): len(marked),
        "early": sum(request.actions[0] + 1 <= request.end for request in begun),
    })
    for request in marked:
        first = request.actions[0]
        if mark(first).get("hold"):
            counts["hold", first + 1 <= request.end] += 1
            continue
        clear = max(int(request.start), heard(mark(first), info["words"]))
        does = "acts" if first == clear else "acts before" if first < clear else "waits" if units[clear].learn else "not learned"
        for part in ("all", folder):
            counts.update({("clear", part, "requests"): 1, ("clear", part, does): 1})
    for request in found:
        counts.update(("quiet", span(QUIET, quiet(session, k)), does) for k, does in answers(session, request))
        step = next((k for k in request.actions if units[k].learn and not isinstance(units[k].reply.action, Status)), None)
        if step is not None:
            counts.update({("first", where, need(session, units[step])): 1, ("firsts", where): 1})
        for k in request.actions:
            if mark(k).get("undo") is False:
                counts["final", span(FINAL, quiet(session, k)), ("first" if k == request.actions[0] else "later") + ("" if units[k].learn else ", not learned")] += 1
    return counts


def share(part: float, whole: float) -> str:
    return f"{part / whole:.0%}" if whole else ""


def report(lists: dict[str, Counter]) -> str:
    every = list(lists.values())

    def known(*start: str) -> list[str]:
        """The names that come next in the keys that start like this, the most frequent first."""
        most: Counter = Counter()
        for counts in every:
            for key, number in counts.items():
                if isinstance(key, tuple) and key[:len(start)] == start and len(key) > len(start):
                    most[key[len(start)]] = max(most[key[len(start)]], number)
        return [name for name, _ in most.most_common()]

    def table(title: str, head: str, columns: Sequence[str], rows: Sequence[tuple[str, Callable[[Counter], Sequence[str]]]]) -> str:
        """Each column once for every list, next to each other. Rows without any number are left out."""
        heads = [head, *(f"{name}: {column}" if len(lists) > 1 else column for column in columns for name in lists)]
        lines = [f"## {title}", "", f"| {' | '.join(heads)} |", "|" + " --- |" * len(heads)]
        for label, cells in rows:
            each = [cells(counts) for counts in every]
            if any(cell not in ("", "0", "0%") for some in each for cell in some):
                lines.append(f"| {' | '.join([label, *(some[c] for c in range(len(columns)) for some in each)])} |")
        return "\n".join(lines)

    part = lambda what, whole: lambda c: (f"{c[what]:,}", share(c[what], c[whole]))
    numbers = lambda *start, of: lambda c: [f"{c[(*start, what)]:,}" for what in of]
    folders = sorted(known("folder"), key=lambda name: -max(c["folder", name, "learned"] for c in every))
    places = [where for where in GROUPS if any(c["wrong places", n, where] for c in every for n in (1, 2, 3))]
    now, does, when = ("requests", "acts", "waits", "not learned", "acts before"), ("acts", "waits for more", "waits after the end", "not learned"), ("first", "later", "first, not learned", "later, not learned")
    return "\n\n".join([
        table("The whole list", "", ("number", "share"), [
            ("Sessions", lambda c: (f"{c['all', 'sessions']:,}", "")),
            ("Hours", lambda c: (f"{c['hours']:.1f}", "")),
            ("Learned actions", lambda c: (f"{c['all', 'learned']:,}", "")),
            *((f"Sessions in {name}", part(("language", name), ("all", "sessions"))) for name in known("language")),
            ("Sessions with real software", part(("real", "sessions"), ("all", "sessions"))),
            ("Learned actions in real software", part(("real", "learned"), ("all", "learned"))),
            ("Sessions in which nobody asks for anything", part("nobody asks", ("all", "sessions"))),
            ("Requests", lambda c: (f"{c['requests']:,}", "")),
            ("Requests that come before the last one is done", lambda c: (f"{c['requests'] - c['known']:,}", share(c["requests"] - c["known"], c["requests"]))),
            ("Other requests, which the tables below count", part("known", "requests")),
            ("Of these, with a mark at the first step", part("marked", "known")),
            ("Of these, begun before the user has finished", part("early", "known")),
        ]),
        table("Where the sessions come from", "Folder in the id", ("sessions", "learned actions", "first steps with a mark"), [
            (name, lambda c, name=name: (f"{c['folder', name, 'sessions']:,}", share(c["folder", name, "learned"], c["all", "learned"]), share(c["folder", name, "marked"], c["folder", name, "known"])))
            for name in folders
        ]),
        table("Which program the learned actions are in", "Program", ("learned actions", "share"), [
            (f"{where}: {name}", part(("program", where, name), ("all", "learned"))) for where in GROUPS for name in known("program", where)
        ]),
        table("In the second in which the first step is clear", "Requests whose first step can come before the end", now, [(name, numbers("clear", name, of=now)) for name in known("clear")]),
        table("First steps that have to wait until the user has finished", "", ("requests",), [("They wait", lambda c: (f"{c['hold', False]:,}",)), ("They come before", lambda c: (f"{c['hold', True]:,}",))]),
        table("How long the user has been quiet, from the first word of a request to its first action", "Quiet for", does, [(name, numbers("quiet", name, of=does)) for name in (span(QUIET, bound) for bound in QUIET)]),
        table("The first step that a request teaches", "What it needs", ("requests", "share"), [
            (f"{where}: {what}", part(("first", where, what), ("firsts", where))) for where in GROUPS for what in known("first", where)
        ]),
        table("How many wrong places in a row the model goes to before it finds the right one", "Wrong places", places, [
            (label, lambda c, n=n: [f"{c['wrong places', n, where]:,}" for where in places]) for n, label in ((1, "1"), (2, "2"), (3, "3 or more"))
        ]),
        table("How many steps come before the model says that it's done, or that it can't be done", "Steps", ("it says so", "share of what it learns there", "it says so, but that isn't learned"), [
            (f"{where}: {name}", lambda c, at=("steps", where, name): (f"{c[*at, 'done']:,}", share(c[*at, "done"], c[*at, "done"] + c[*at, "goes on"]), f"{c[*at, 'done, not learned']:,}"))
            for where in GROUPS for name in STEPS.values()
        ]),
        table("How long the user has been quiet before a step that can't be taken back", "Quiet for", when, [(name, numbers("final", name, of=when)) for name in (span(FINAL, bound) for bound in FINAL)]),
    ])


def main() -> None:
    parser = argparse.ArgumentParser(description="Count what lists of training sessions teach.")
    parser.add_argument("lists", type=Path, nargs="+")
    lists: dict[str, Counter] = {}
    for path in parser.parse_args().lists:
        counts = lists[path.stem if path.stem not in lists else str(path)] = Counter()
        for session in read(path):
            counts.update(count(session))
    print(report(lists))


if __name__ == "__main__":
    main()
