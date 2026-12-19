"""Every world task, in English and Chinese."""

from . import calendar, chat, cross, docs, drive, mail, settings, sheet, shop  # noqa: F401
from .core import SPECS, WorldTask, build


def world_tasks() -> list[WorldTask]:
    return [build(name, level, tags, fn, lang) for lang in ("en", "zh") for name, level, tags, fn in SPECS]
