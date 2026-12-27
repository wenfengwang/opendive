"""Which tries the next big training can learn from, next to its other sessions."""

import random
from collections import defaultdict
from collections.abc import Collection, Iterable
from dataclasses import replace
from itertools import pairwise

from realtime_cost.ask import spell
from realtime_cost.score import OFTEN, same
from sd_server.native.format import Click, Status
from sd_server.native.session_file import Session

from .turns import mixed, right


def insists(session: Session) -> bool:
    """Whether the model clicked on the same spot three times in a row. Even if it did the task in the end, nobody should learn that."""
    actions, times = [unit.reply.action for unit in session.units if unit.reply.action], 1
    for one, other in pairwise(actions):
        times = times + 1 if isinstance(one, Click) and same(spell(one), spell(other)) else 1
        if times == OFTEN:
            return True
    return False


def pick(sessions: Iterable[Session], most: int, without: Collection[str], seed: int) -> list[Session]:
    """At most this many right tries of each task that the model did sometimes and sometimes not. What the model wrote in a wrong form is not learned, and neither is that it was finished when the user hadn't said everything yet."""
    tasks = defaultdict(list)
    for session in sessions:
        if session.info["task"] not in without:
            tasks[session.info["task"]].append(session)
    picked = []
    for task in sorted(tasks):
        good = [right(session.info["done"], session.info["end"]) for session in tasks[task]]
        fit = [session for session, is_right in zip(tasks[task], good) if is_right and not insists(session)] if mixed(good) else []
        picked += random.Random(f"{seed}/{task}").sample(fit, min(most, len(fit)))

    def learned(session: Session) -> Session:
        *units, end = session.units
        return replace(session, units=(*(replace(unit, learn="problem" not in unit.info and unit.reply.action != Status("finish")) for unit in units), replace(end, learn="problem" not in end.info)))

    return [*map(learned, picked)]
