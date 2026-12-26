"""A program that also speaks: it asks for what a request leaves open, and says what it has done if that took long.

- It asks once the user has been quiet for a second. If the request breaks off in the middle, it does nothing for three seconds, because more may come.
- If a detail is missing, it asks at once and goes on with all that is clear. If several things fit, or if only the screen can tell what there is to
  choose from, it first goes where that can be seen.
- It asks only once and then waits for the answer. What it does before is what every answer would lead to, and it does that along with the question
  and after it. Only while the screen still has to show what the last action has brought does a question come without an action.
- At the end it says what it has done, together with the end of the task, if LONG seconds have passed since its first action.
- It says about a second of text in each unit, along with the action of that unit, and stops as soon as the user speaks.
"""

import time
from collections.abc import Mapping
from dataclasses import replace
from typing import Any

from closed_loop.tasks import Obs
from desktops.episode import lines
from desktops.voice import WORD_ERR_SECONDS
from sd_server.native.format import Reply
from task_maker.asks import DETAILS, MOST_NAMED

from .made import Open
from .program import FINISH, INTERRUPT, PHASE, Program, spoken

QUIET_SECONDS, BROKEN_OFF_SECONDS = 1.0, 3.0
LONG = 10
# When the answer begins: before the question is over, right after it, or after a while. The first two with their shares.
EARLY, LATE = 0.25, 0.1
SOON_SECONDS, LATE_SECONDS, EARLIEST = (0.3, 1.5), (4.0, 10.0), 0.6
# Only its page tells that a product comes in several of these.
SEEN_ONLY = "color", "size"


class Talker(Program):
    """`asks` has the question and what it is about, and `done` is what is said at the end."""

    def __init__(self, *args: Any, asks: Mapping[str, Any] | None = None, done: str = "", **options: Any):
        super().__init__(*args, **options)
        self.asks, self.done = asks, done
        self.at_once = bool(asks) and asks["what"] in DETAILS and asks["what"] not in SEEN_ONLY and not 0 < len(asks["apart"]) <= MOST_NAMED

    def start(self) -> None:
        super().start()
        self.words: list[str] = []
        self.says: list[dict[str, Any]] = []
        self.began: int | None = None
        self.at_fork = False
        if self.asks:
            self.session.task.parts[0].seen.clear()

    def summary(self) -> dict[str, Any]:
        return {"says": self.says}

    def answer(self) -> Reply:
        self.at_fork = False
        reply = super().answer()
        if reply.action and reply.action != INTERRUPT and self.began is None:
            self.began = self.unit
        if self.speaking:
            self.words = []
        elif self.asks and self.line == 1 and not self.says and self.may_ask():
            self.say("question", self.asks["question"], meanwhile=self.meanwhile(reply))
            self.expect_answer(len(self.words))
        elif reply.action == FINISH and self.done and self.unit - self.began >= LONG:
            self.say("done", self.done)
        if self.words:
            self.says[-1]["units"] += 1
            reply = replace(reply, speech=self.words.pop(0), speech_ends=not self.words)
        return reply

    def say(self, what: str, text: str, **more: str) -> None:
        self.words = spoken(text)
        self.says.append({"what": what, "text": text, "unit": self.unit, "units": 0} | more)

    def meanwhile(self, reply: Reply) -> str:
        """What the computer does at the moment in which it asks."""
        if reply.action:
            return "acts"
        return "waits for the screen" if self.open or not self.at_fork and self.left_to_do() else "nothing is clear"

    def left_to_do(self) -> bool:
        """Whether there are steps that are right whatever the answer is."""
        return bool(self.left or self.session.task.parts[0].next_actions(self.obs))

    def quiet(self, seconds: float) -> bool:
        _, end = self.session.user.last()
        return self.session.voice.zero + (self.unit + 1) * self.settings.unit_seconds - end - WORD_ERR_SECONDS >= seconds

    def may_ask(self) -> bool:
        return (self.at_once or self.at_fork) and self.quiet(BROKEN_OFF_SECONDS if self.asks["broken off"] else QUIET_SECONDS)

    def free(self) -> bool:
        more_may_come = self.asks and self.asks["broken off"] and self.line == 1 and not self.quiet(BROKEN_OFF_SECONDS)
        return super().free() and not more_may_come

    def plan(self, obs: Obs) -> list[Reply]:
        replies, first = super().plan(obs), self.session.task.parts[0] if self.asks else None
        self.at_fork = self.line == 1 and isinstance(first, Open) and not replies and first.fork(obs)
        return replies

    def expect_answer(self, seconds: int) -> None:
        """Settles when the user answers. Like the request, the answer ends neither at the very start nor at the very end of a unit."""
        task, user, begun, kind = self.session.task, self.session.user, time.monotonic(), self.rng.random()
        end = user.clips[lines(task)[1]].asked if user.clips else 0.0
        while True:
            wait = self.rng.uniform(EARLIEST, seconds) if kind < EARLY else seconds + self.rng.uniform(*(LATE_SECONDS if kind < EARLY + LATE else SOON_SECONDS))
            if PHASE[0] <= (begun + wait + end - self.session.voice.zero) / self.settings.unit_seconds % 1 <= PHASE[1]:
                break
        self.asked = self.line
        self.session.desktop.annotate(next_line=(self.line, begun + wait))
