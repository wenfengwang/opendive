"""Minutes in which nobody speaks and something new comes up on the web desktop. Training must never show any of it."""

import json
from pathlib import Path
from urllib.parse import urlencode

from closed_loop.apps import WebApp
from closed_loop.tasks import Task
from closed_loop.world import STATIC
from task_maker.tasks import PAGE, QUIET

POPUPS = STATIC / Path(PAGE).with_name("popups.json")


def popups() -> dict[str, Task]:
    """One minute for each, with nothing else that comes up by itself. There is nothing to do in them."""
    found = {}
    for popup in json.loads(POPUPS.read_text(encoding="utf-8")):
        name, lang = f"popup_{popup['id']}_{popup['lang']}", popup["lang"]
        app = WebApp(PAGE, urlencode({"lang": lang, "app": popup["app"], "popup": popup["id"], **QUIET, "docpop": "off", "cookie": "0"}))
        found[name] = Task(name, "popup", lang, "world", "", app, done=lambda _: False, next_actions=lambda _: [])
    return found
