"""Moves the actions of a session to where their steps are clear, into the middle of what the user says."""

import math
from dataclasses import replace
from typing import Any

import numpy as np

from sd_server.native.format import Reply, Status
from sd_server.native.session_file import SAMPLE_RATE, Session, Source, StoredUnit

from clear_moments.marks import MODEL, PAUSE

MARKER, LEAST = Source(**MODEL), 0.15


def heard(mark: dict[str, Any], words: list[dict[str, Any]]) -> int:
    """The unit in which the word of a step ends, or the next one if hardly any of it is left."""
    t = words[mark["word"]]["end"] + (PAUSE if mark.get("pause") else 0)
    return math.floor(t) if 1 - t % 1 >= LEAST else math.floor(t) + 1


def starts(info: dict[str, Any]) -> list[float]:
    return [request["starts"] for request in info.get("requests", ())] or [info["words"][0]["t"]]


def early(session: Session, sound: np.ndarray, marks: list[dict[str, Any]]) -> tuple[Session, np.ndarray]:
    """`marks` has one entry for each action that was marked: {"n": 0, "word": 7, "hold": false}.

    `n` counts the actions of the session from 0, and `word` is a place in the words of `info`. A step with `hold` waits until the user has
    finished, as in the session given here, and so does the end of a task. An action without a mark goes with the next one that has a mark. Each
    result and each new screen comes as long after its action as before. Every request only moves the actions that follow it, and all sound stays
    where it is. Only the end of the session comes earlier, so its sound is cut there.
    """
    if not marks:
        return session, sound
    units, words = list(session.units), session.info["words"]
    acts = [k for k, unit in enumerate(units) if unit.reply.action]
    known = {acts[mark["n"]]: mark for mark in marks}
    begins = [math.floor(t) for t in starts(session.info)]
    for begin, end in reversed(list(zip(begins, [*begins[1:], len(units)], strict=True))):
        own = [k for k in acts if begin <= k < end]
        if not own or any(units[k].reply.speech for k in range(begin, own[-1])):
            continue
        over, places, mark = own[0], {}, None
        for k in reversed(own):
            mark = known.get(k, mark)
            waits = mark is None or mark.get("hold") or isinstance(units[k].reply.action, Status)
            places[k] = over if waits else min(over, heard(mark, words))
        changed = max((k for k in range(begin, over + 1) if units[k].screen or units[k].result), default=begin)
        new, at, before = {k: units[k] for k in range(begin, changed + 1)}, 0, None
        new[changed] = replace(new[changed], reply=Reply(), info={}, learn=True)
        for k, after in zip(own, [*own[1:], end], strict=True):
            at = max(places[k], begin, changed) if before is None else max(at + k - before, places[k])
            unit, mark = units[k], known.get(k)
            info = unit.info | ({"clear": "end" if mark.get("hold") else mark["word"]} if mark else {})
            new[at] = replace(new.get(at, StoredUnit()), reply=unit.reply, info=info, learn=unit.learn)
            for later in range(k + 1, after):
                new[at + later - k] = units[later]
            if after < end:
                new[at + after - k] = StoredUnit(screen=units[after].screen, result=units[after].result)
            before = k
        last = max(new) + 1
        units[begin:end] = [new.get(k, StoredUnit()) for k in range(begin, end if end < len(units) else last)]
    sources = tuple(dict.fromkeys((*session.sources, MARKER)))
    return replace(session, units=tuple(units), sources=sources), sound[: len(units) * SAMPLE_RATE]
