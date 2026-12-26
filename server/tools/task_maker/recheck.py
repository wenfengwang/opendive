"""Has two open models look once more at dialogues that are finished, before anybody records them.

    python -m task_maker recheck asks.jsonl worlds kept.jsonl --writer writer.sock --reader reader.sock

One model answers a few questions about each dialogue (recheck.toml). For each it first writes down the words or facts that count, and only then
decides. If it finds something wrong, the other model gets the same question, without knowing that. If that one finds nothing, it is told the
objection, and says whether it is right. A dialogue is dropped once both agree. If nothing but the last sentence of the computer is wrong, only that
is left out.
"""

import json
import tomllib
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from . import spoken
from .absent import ABSENT, CANNOT, where
from .asks import contents, whole
from .contents import HERE, SCENES
from .make import note
from .model import Model, Unfinished, listed, record, text
from .tasks import Row
from .world import World

ASK = tomllib.loads((HERE / "recheck.toml").read_text(encoding="utf-8"))
QUESTIONS = {name: part for name, part in ASK.items() if isinstance(part, dict)}
MOST_THINGS = 4
COLUMNS = "ABCDEFGH"
WHAT = {
    "mail": "which mail is meant", "product": "which one of this kind is meant", "cart": "which one of the things in the shopping cart is meant", "event": "which event is meant", "cell": "which column is meant",
    "time": "at what time it is", "when": "on which day and at what time it is", "value": "what the new number is", "color": "which color", "size": "which size", "setting": "what the setting is to be", "label": "which label",
    "title": "what the new title is", "words": "what is to be written into the notes",
}


def q(name: Any) -> str:
    return f'"{name}"'


def day(w: World, of: str) -> str:
    then, monday = date.fromisoformat(of), w.today - timedelta(days=w.today.weekday())
    days, weeks = (then - w.today).days, (then - monday).days // 7
    near = {-1: "yesterday", 0: "today", 1: "tomorrow", 2: "the day after tomorrow"}.get(days) or {0: "this week", 1: "next week"}.get(weeks) or (f"in {days} days" if days > 0 else f"{-days} days ago")
    return f"{then:%A}, {then:%B} {then.day} ({near})"


def time_of(event: Row) -> str:
    return "all day" if event["allDay"] else event["start"]


def cart(w: World) -> str:
    return "In the shopping cart before: " + (", ".join(f"{count} x {q(w.products[i]['title'])}" for i, count in w.cart.items()) or "nothing") + "."


def choices(w: World, name: str) -> str:
    control = w.controls[name]
    return "It can be anything from 0 to 100 percent." if control.how == "slider" else "All its choices: " + "; ".join(q(control.note(w, str(value))) for value in control.values) + "."


def columns(w: World, sheet: str, row: str) -> str:
    cells = w.sheets[sheet]
    return ", ".join(f"{whole(cells[f'{c}1'])} = {cells.get(f'{c}{row}') or 'empty'}" for c in COLUMNS if cells.get(f"{c}1"))


def mail(w: World, i: str) -> str:
    return f"{q(w.mails[i]['subject'])} from {w.mails[i]['from']['name']}"


def labels(w: World, i: str) -> str:
    return ", ".join(q(w.labels[x]) for x in w.mails[i]["labels"])


def told(w: World, change: Row) -> str:
    """What was done, how it had been before, and what one could take it for although it was not done."""
    op, a = change["op"], change["args"]
    if op == "mail_move":
        means = {"trash": " (that means it was deleted)", "archive": " (it was archived)"}.get(a["to"], "")
        return " ".join(f"The mail {mail(w, i)} was moved from the {w.mails[i]['folder']} to the {a['to']}{means}." for i in a["mails"])
    if op == "mail_label":
        new = q(w.labels[a["label"]])
        had = lambda i: f"It also keeps the labels that it had before: {labels(w, i)}." if w.mails[i]["labels"] else "It had no label before."
        return " ".join(f"The mail {mail(w, i)} " + (f"got the label {new}. {had(i)}" if a["on"] else f"lost the label {new}.") + f" It stays in the {w.mails[i]['folder']}: it was not archived, moved or deleted." for i in a["mails"])
    if op in ("cart", "saved_for_later"):
        product = w.products[a["product"]]
        name = f"{q(product['title'])} (kind: {w.kinds[product['cat']]}" + "".join(f", {x}: {a[x]}" for x in ("color", "size") if a.get(x)) + ")"
        if op == "saved_for_later":
            there, here = "the shopping cart", "the list of things saved for later"
            if a["to"] == "gone":
                return f"{name} was taken off {here}. It did not go into the cart. {cart(w)}"
            return f"{name} was moved from " + (f"{there} to {here}" if a["to"] == "saved" else f"{here} to {there}") + f". {cart(w)}"
        if not a["count"]:
            return f"{name} was taken out of the shopping cart. {cart(w)}"
        return f"{spoken.number(a['count'], 'en')} x {name} went into the shopping cart. It was not ordered or bought. {cart(w)}"
    if op in ("event_title", "event_notes"):
        event = w.events[a["event"]]
        what = f"the event {q(event['title'])} on {day(w, event['date'])} at {time_of(event)}"
        if op == "event_title":
            return f"The title of {what} was changed to {q(a['title'])}."
        return f"The words {q(a['notes'])} were written into the notes of {what}. " + (f"Before, these notes were: {q(event['desc'])}." if event.get("desc") else "They were empty before.")
    if op == "event_new":
        return f"A new event {q(a['title'])} was put into the calendar on {day(w, a['date'])} from {a['start']} to {a['end']}."
    if op == "cell":
        cells, letter, row = w.sheets[a["sheet"]], a["cell"][0], a["cell"][1:]
        return f"In the sheet {q(a['sheet'])}, in the row {q(cells.get(f'A{row}'))}, the column {q(whole(cells.get(f'{letter}1') or letter))} was changed from {q(cells.get(a['cell'], ''))} to {q(a['value'])}. The whole row before: {columns(w, a['sheet'], row)}."
    if op in ("photo_open", "photo_album"):
        photo = w.photos[a["photo"]]
        what = f"The photo {q(photo['title'])}, which shows {SCENES[photo['scene']][0]} ({SCENES[photo['scene']][1]}),"
        return f"{what} was opened and is large on the screen now." if op == "photo_open" else f"{what} was put into the album {q(w.albums[a['album']])}."
    if op == "setting":
        control = w.controls[a["name"]]
        before, now = (q(control.note(w, str(value))) for value in (w.setting(a["name"]), a["value"]))
        return f"The setting {q(control.label[0])} ({control.label[1]}) was changed. Before: {before}. Now: {now}. {choices(w, a['name'])}"
    return f"{note(w, change, True)}."


def fitting(w: World, what: str, a: Row) -> str:
    """Everything that the person could mean."""
    if what == "mail":
        name = w.mails[a["mails"][0]]["from"]["name"]
        same = lambda other: other == name or w.about.get("namesakes") and other.split()[0] == name.split()[0]
        some = sorted((i for i, m in w.mails.items() if m["folder"] == "inbox" and same(m["from"]["name"])), key=lambda i: w.mails[i]["time"], reverse=True)
        return "Mails in the inbox that fit, the newest one first: " + "; ".join(f"{mail(w, i)}, {w.mails[i]['time'].replace('T', ' ')[:16]}" for i in some) + "."
    if what == "product":
        kind = w.products[a["product"]]["cat"]
        return f"Everything of this kind ({w.kinds[kind]}) in the shop: " + "; ".join(q(p["title"]) for p in w.products.values() if p["cat"] == kind) + f". They are on the screen when the computer asks. There are too many to name them, so it only asks which one. {cart(w)}"
    if what == "cart":
        return cart(w)
    if what in ("color", "size"):
        product = w.products[a["product"]]
        return f"The shop has {q(product['title'])} in these colors: {', '.join(c['name'] for c in product['colors']) or 'only one'}; and sizes: {', '.join(map(str, product['sizes'])) or 'only one'}. {cart(w)}"
    if what in ("event", "time", "when"):
        of = w.events[a["event"]]["date"] if what == "event" else a["date"]
        some = "; ".join(f"{q(e['title'])} at {time_of(e)}" for e in sorted(w.events.values(), key=lambda e: e["start"] or "") if e["date"] == of)
        there = f"Events on {day(w, of)}: {some or 'none'}."
        return there if what == "event" else f"There is no event {q(a['title'])} yet. " + (there if what == "time" else "")
    if what in ("title", "words"):
        event = w.events[a["event"]]
        return f"The event is {q(event['title'])} on {day(w, event['date'])} at {time_of(event)}. " + (f"Its notes are: {q(event['desc'])}." if event.get("desc") else "It has no notes.")
    if what in ("cell", "value"):
        row = a["cell"][1:]
        return f"In the sheet {q(a['sheet'])}, the row {q(w.sheets[a['sheet']].get(f'A{row}'))} has: {columns(w, a['sheet'], row)}."
    if what == "setting":
        control = w.controls[a["name"]]
        return f"The setting {q(control.label[0])} ({control.label[1]}) is now: {q(control.note(w, str(w.setting(a['name']))))}. {choices(w, a['name'])}"
    i = a["mails"][0]
    return f"The mail {mail(w, i)} has these labels: {labels(w, i) or 'none'}. All labels that there are: {', '.join(map(q, w.labels.values()))}."


def listing(w: World, ops: set[str]) -> str:
    """Everything of the kinds that these changes are about."""
    out = []
    if any(op.startswith("mail") for op in ops):
        out += ["Mails (folder | from | subject | time | labels):", *(f"- {m['folder']} | {m['from']['name']} | {m['subject']} | {m['time'].replace('T', ' ')[:16]} | {labels(w, i) or '-'}" for i, m in w.mails.items()), "Labels: " + ", ".join(w.labels.values())]
    if any(op.startswith(("event", "calendar")) for op in ops):
        out += ["Events (day | time | title):", *(f"- {day(w, e['date'])} | {time_of(e)} | {e['title']}" for e in sorted(w.events.values(), key=lambda e: (e["date"], e["start"] or ""))), "Calendars: " + ", ".join(w.calendars.values())]
    if ops & {"cart", "saved_for_later"}:
        out += ["Shop (kind | title | colors | sizes):", *(f"- {w.kinds[p['cat']]} | {p['title']} | {', '.join(c['name'] for c in p['colors']) or '-'} | {', '.join(map(str, p['sizes'])) or '-'}" for p in w.products.values())]
        out += [cart(w), "Saved for later: " + (", ".join(q(w.products[i]["title"]) for i in w.saved) or "nothing")]
    if "cell" in ops:
        for name, cells in w.sheets.items():
            out += [f"Sheet {q(name)}:", *(f"- {columns(w, name, ref[1:])}" for ref in cells if ref[0] == "A" and ref != "A1")]
    if "setting" in ops:
        out += ["Settings:", *(f"- {c.label[0]} ({c.label[1]}), now {q(c.note(w, str(w.setting(name))))}. {choices(w, name)}" for name, c in w.controls.items())]
    return "\n".join(out)


def kind(row: Row) -> str:
    return "whole" if "asks" not in row else "missing" if row["asks"]["what"] in (ABSENT, CANNOT) else "asks"


def last_changes(row: Row) -> list[Row]:
    """What is done in the end."""
    return row["lines"][-1]["changes"] if row.get("lines") else row["changes"]


def facts(w: World, row: Row) -> dict[str, str]:
    """The dialogue and all that the questions tell about it."""
    asks, changes = row.get("asks"), last_changes(row)
    out = {"now": f"{w.today:%A}, {w.today:%B} {w.today.day}, {w.now:%H:%M}", "request": row["request"], "done": row.get("done", ""), "changes": "\n".join(f"- {told(w, c)}" for c in changes) or "- nothing at all"}
    out |= {"listing": listing(w, {c["op"] for c in changes}), "broken": "", "cut": "", "question": "", "answer": "", "talk": "", "after": "", "function": row.get("function", "")}
    out["end"] = ASK["end"].format(**out) if out["done"] else ""
    if kind(row) == "missing":
        out |= {"question": asks["question"], "where": where(w, row["looks"]["places"]), "answer": row["lines"][0]["text"] if row["lines"] else "", "fits": out["listing"] or ASK["not_there"]}
        out |= {"talk": ASK["says_missing"].format(**out) + (ASK["goes_on"].format(**out) if row["lines"] else ""), "after": ASK["after"].format(**out)}
    elif asks:
        out |= {"question": asks["question"], "answer": row["lines"][0]["text"], "open": WHAT[asks["what"]], "fits": fitting(w, asks["what"], changes[-1]["args"])}
        out |= {"broken": ASK["broken"], "cut": ASK["cut"]} if asks["broken off"] else {}
        out["talk"] = ASK["talk"].format(**out)
    else:
        out["fits"] = out["listing"]
    return out | {"start": ASK["start"].format(**out), "then": ASK["then"].format(**out)}


def schema(fields: dict[str, Any]) -> dict[str, Any]:
    def one(what: Any) -> dict[str, Any]:
        if isinstance(what, list):
            return listed(record(words=text(what[0]), really=text(what[1]), called={"enum": ["right", "wrong"]}), 1, MOST_THINGS)
        return text(what) if isinstance(what, int) else {"enum": [*what]}

    return record(**{name: one(what) for name, what in fields.items()})


def objections(fields: dict[str, Any], said: Row, known: dict[str, str]) -> list[str]:
    """What an answer finds wrong, in words."""
    out = []
    for name, what in fields.items():
        if isinstance(what, list):
            out += [what[2].format(**known | thing) for thing in said[name] if thing["called"] == "wrong"]
        elif isinstance(what, dict) and what[said[name]]:
            out.append(what[said[name]].format(**known | said | {"words": said.get("words") or known["request"]}))
    return out


def wrong(w: World, row: Row, writer: Model, reader: Model) -> list[str]:
    """The objections on which both models agree."""
    known, sort, changed = facts(w, row), kind(row), {c["op"] for line in (row, *row.get("lines", ())) for c in line["changes"]}
    # The program that picks what is open has made sure that a question names everything that fits. Only the choices of a setting are named freely.
    all_named = sort == "asks" and row["asks"]["what"] != "setting"
    # What nobody has done or said cannot be judged.
    judged = {"deed": bool(changed), "number": "cell" in changed, "closing": "done" in row, "function": "function" in row}

    def found(model: Model, question: dict[str, Any]) -> list[str]:
        try:
            said = model.ask(ASK["system"], question["ask"].format(**known), schema(question["fields"]), temperature=0, seed=1, tokens=420)
        except Unfinished:
            return []
        return [] if all_named and said.get("verdict") == "incomplete" else objections(question["fields"], said, known)

    def right(objection: str) -> bool:
        prompt = known["start"] + known["talk"] + ASK["confirm"].format(**known, objection=objection)
        with suppress(Unfinished):
            return reader.ask(ASK["system"], prompt, record(verdict={"enum": ["right", "fussy"]}), temperature=0, seed=1, tokens=30)["verdict"] == "right"
        return False

    out = []
    for name, question in QUESTIONS.items():
        if sort in question["of"] and judged.get(name, True) and (some := found(writer, question)):
            out += [f"{name}: {each}" for each in (some if found(reader, question) else filter(right, some))]
    return out


def recheck(tasks: Path, worlds: Path, out: Path, writer: Model, reader: Model, at_once: int) -> None:
    rows = [json.loads(line) for line in tasks.open(encoding="utf-8")]
    count = Counter()
    with ThreadPoolExecutor(at_once) as pool, out.open("w", encoding="utf-8") as f, out.with_suffix(".dropped.jsonl").open("w", encoding="utf-8") as g:
        for row, found in zip(rows, pool.map(lambda row: wrong(contents(worlds / row["contents"]), row, writer, reader), rows)):
            about = {why.split(":")[0] for why in found}
            kept = about <= {"closing"}
            if found:
                row = {k: v for k, v in row.items() if k != "done" or not kept} | {"wrong": found}
            (f if kept else g).write(json.dumps(row, ensure_ascii=False) + "\n")
            count.update([*about, "kept" if kept else "dropped"])
    print(", ".join(f"{name} {n}" for name, n in count.most_common()))
