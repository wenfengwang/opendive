"""The `world` suite: spoken tasks on a desktop of eight product-like web applications (mail, calendar, chat, shop, sheets, docs,
drive, settings) that run in one shell page (`static/world/os.html`), with a taskbar, notifications, cookie banners, popups,
loading delays and content that changes over time.

State contract: the shell reports one state per page, `{"os": {...}, "<app>": {...}, ...}`. `os` holds the active application,
the visible notifications, the focused element (`focus`, a rect name) and the text and selection of a focused input (`field`),
the scroll region under the pointer (`pointer`) and `blockers`: overlays not asked for (cookie banners, popups, notifications)
with the rect names that dismiss them. Rect names are `<app>.<name>` for application elements and `os.<name>` for the shell.
World time is zero when the request ends, so a page event scheduled at `t` seconds happens `t` seconds after the user stopped talking.

Every task carries, besides the `Task` fields, `goal_variants` (other goals in the same world, each with the sentence a user says to
switch to it and its own checker and B(t), for changing one's mind or interrupting), `ask_points` (questions about what is on the
screen, with the answers that count) and `turns` (further requests spoken one after another in a long session).
"""

from .. import tasks  # noqa: F401
from .core import AskPoint, GoalVariant, WorldTask, mentions

__all__ = ["AskPoint", "GoalVariant", "WorldTask", "mentions"]
