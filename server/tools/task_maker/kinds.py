"""What a task gets done, as the kind of object and the property that changes, whatever the application, the words or the contents.

A training task may share no kind with our own practice and test tasks. The kinds are read off the facts that change.

There is one exception, and it holds for the batches in `ALLOWED` only. The third training failed at waiting a full second before something that cannot be taken
back, and not one message or mail was sent anywhere in its data. The batch `late` teaches this wait, so its tasks may send a message, answer in a thread or by
mail, and invite guests. With such a batch in training, `apart` names those of our own practice and test tasks that share one of these kinds. They are nine tasks,
eighteen with both languages, and their results are reported on their own. Every other batch is held to the rule, and so is everything that this program makes.
"""

import re
from functools import cache
from typing import Any

from task_pool import pool

# Order matters: the first pattern that fits a fact decides.
KINDS = [(re.compile(pattern), kind) for pattern, kind in (
    (r"mail\.view\.open", "mail opened"), (r"mail\.view\.preview", "file of a mail opened"), (r"mail\.view\.query", "mail searched"), (r"mail\.view\.folder", "mail folder opened"),
    (r"mail\.[^.]+\.folder", "mail: folder"), (r"mail\.[^.]+\.label\..+", "mail: label"), (r"mail\.[^.]+\.starred", "mail: star"), (r"mail\.[^.]+\.unread", "mail: read or unread"),
    (r"calendar\.view\.as", "calendar: view"), (r"calendar\.view\.from", "calendar: days shown"), (r"calendar\.view\.open", "event opened"), (r"calendar\.hidden\..+", "calendar: hidden or shown"),
    (r"calendar\.[^.]+(\.\d.*)?\.guest\..+", "event: guests"), (r"calendar\.[^.]+\.when", "event: date and time"), (r"calendar\.[^.]+\.(title|notes|place|remind|answer)", "event: {}"),
    (r"chat\.view\.open", "conversation opened"), (r"chat\.view\.at", "message found"), (r"chat\.view\.thread", "answers to a message opened"), (r"chat\.view\.details", "about a conversation opened"), (r"chat\.[^.]+\.(deleted|text|pinned|muted)", "message or conversation: {}"),
    (r"chat\.[^.]+\.reaction\..+", "message: reaction"), (r"chat\.[^.]+\.unread", "conversation: read or unread"),
    (r"shop\.view\.query", "shop searched"), (r"shop\.view\.sort", "products: order"), (r"shop\.view\.filter\..+", "products: filter"), (r"shop\.view\.product", "product opened"), (r"shop\.view\.page", "page of the shop opened"),
    (r"shop\.cart\..+", "cart: products"), (r"shop\.saved\..+", "saved list: products"), (r"shop\.order(s|\..+)", "order: placed"), (r"shop\.promo", "order: promo code"), (r"shop\.signup", "newsletter: signed up"),
    (r"sheet\.(title|tabs|filter)", "sheet: {}"), (r"sheet\.view\.tab", "sheet opened"), (r"sheet\..+\.(bold|currency|percent)", "cell: {}"), (r"sheet\..+", "cell: value"),
    (r"settings\.(network|known\..+)", "Wi-Fi: known networks"), (r"settings\.bt\..+", "setting: Bluetooth device"), (r"settings\.locApps\..+", "setting: location of one application"),
    (r"settings\.notif\.[^.]+\.(allow|style)", "setting: notifications of one application, {}"), (r"settings\.inputs\..+", "setting: input languages"), (r"settings\.view\.page", "page of the settings opened"), (r"settings\.([^.]+)", "setting: {}"),
    (r"photos\.view\.open", "photo opened"), (r"photos\.view\.album", "album opened"), (r"photos\.[^.]+\.album\..+", "photo: album"),
    (r"docs\.title", "document: name"), (r"docs\.body", "document: text"), (r"docs\.(access|shared\..+)", "file: access"), (r"docs\..+\.resolved", "document: comment"),
    (r"drive\.view\.(folder|preview|sort)", "files: {}"), (r"drive\.[^.]+\.(name|in|trashed|starred)", "file: {}"), (r"drive\.[^.]+\.(access|shared\..+)", "file: access"),
)]
ADDED = {"drive.new": "file: added", "chat.sent": "message: sent", "mail.sent": "mail: sent", "calendar.new": "event: created"}
ALLOWED = {"late": {"message: sent", "mail: sent", "event: guests"}}
MOVED = {"sheet_sort": {"sheet: order of the rows"}, "sheet_delete_row": {"sheet: row deleted"}}


def kinds(goal: dict[str, Any]) -> set[str]:
    out, facts = set(), goal.get("set", {})
    deleted = {n.rsplit(".", 1)[0] for n, v in facts.items() if n.startswith("calendar.") and n.endswith(".when") and v is None}
    for name in facts:
        found = next(((m, kind) for pattern, kind in KINDS if (m := pattern.fullmatch(name))), None)
        if found is None:
            raise ValueError(f"no kind for {name}")
        gone = any(name.startswith(e + ".") for e in deleted)
        out.add("event: deleted" if gone else found[1].format(*found[0].groups()[-1:]))
    for name, entries in goal.get("add", {}).items():
        for entry in entries:
            out.add(ADDED[name])
            if name == "calendar.new":
                out |= {f"event: {k}" for k in ("place", "guests", "remind", "notes") if k in entry}
    if "say" in goal:
        out.add("question answered aloud")
    # An order empties the cart, and a draft that is sent leaves its folder.
    return out - ({"cart: products"} if "order: placed" in out else set()) - ({"mail: folder"} if any(e.get("kind") == "draft" for e in goal.get("add", {}).get("mail.sent", [])) else set())


def apart(batch: str) -> list[str]:
    """Those of our own practice and test tasks, without their variants, that share a kind with this batch only because it is an exception."""
    return sorted({name for kind in ALLOWED[batch] for name in held_out().get(kind, ()) if "." not in name})


@cache
def held_out(batch: str = "") -> dict[str, list[str]]:
    """{kind: our own practice and test tasks that have it}, without the kinds that this batch may have"""
    out: dict[str, list[str]] = {}
    for name, goal in pool.goals().items():
        if pool.group(name) != "familiar":
            for kind in MOVED.get(pool.spec(name)) or kinds(pool.resolve({k: goal[k] for k in pool.CHECKED if k in goal}, "en")):
                out.setdefault(kind, []).append(name)
    return {kind: names for kind, names in out.items() if kind not in ALLOWED.get(batch, ())}
