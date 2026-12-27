"""Requests that can't be taken back, such as to send, to invite somebody or to delete for good, when the button for it is already on the screen.

Before such a click, the user has to be quiet for a second. Everything else can be done at once.
"""

from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from closed_loop.apps import WebApp
from closed_loop.tasks import Action, Key, Obs, Task
from closed_loop.tasks_world.core import active, focus, guarded, to_app
from task_maker.final import Prepared, known
from task_maker.tasks import PAGE, at_first, missing, world, wrong
from task_pool.facts import facts

QUIET_SECONDS = 1.0
BETWEEN_SECONDS = (1.0, 12.0)
BUTTONS = ("chat.send", "chat.th_send", "mail.c_send", "mail.empty_ok")
# Enter sends what is written there.
FIELDS = ("chat.composer", "chat.th_composer")


def is_final(name: Any, obs: Obs) -> bool:
    """Whether a click on this, or this key, can't be taken back."""
    if isinstance(name, Key):
        return name.keys[0] == "enter" and focus(obs) in FIELDS
    if name == "calendar.ed_save":
        new = obs.state["calendar"]["editor"]
        old = next((event["guests"] for event in obs.state["calendar"]["events"] if event["id"] == new["id"]), [])
        return not {*new["guests"]} <= {*old}
    return name in BUTTONS or name == "mail.tb_delete" and obs.state["mail"]["folder"] == "trash"


def build(row: dict[str, Any], worlds: Path) -> Task:
    """One part of a row, with only the next step of the reference."""
    folder = worlds / row["contents"]
    w, start = world(folder)
    start = at_first(row, start)
    app = WebApp(PAGE, urlencode({"lang": row["lang"], "now": w.now.strftime("%Y-%m-%dT%H:%M"), **row["start"]}), str(folder))

    def left(obs: Obs) -> list[dict[str, Any]]:
        now, out = facts(obs.state), []
        for change in row["changes"]:
            op, args = known(change["op"]), change["args"]
            if missing(op.goal(w, **args), start, now) or isinstance(op, Prepared) and not op.holds(obs, **args):
                out.append(change)
        return out

    def done(obs: Obs) -> bool:
        return not left(obs) and not wrong(row["goal"], start, facts(obs.state))

    def step(obs: Obs) -> list[Action]:
        if not (todo := left(obs)):
            return []
        op = known(todo[0]["op"])
        return op.step(w, obs, todo[0].get("route", ""), **todo[0]["args"])[:1] if active(obs) == op.app else to_app(op.app)

    return Task(row["id"], "+".join(change["op"] for change in row["changes"]), row["lang"], "made", row.get("request", ""), app, done, guarded(step))
