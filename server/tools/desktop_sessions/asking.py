"""A program that also speaks: it asks for what a request leaves open, and says what it has done if that took long.

- It asks once the user has been quiet for a second. If the request breaks off in the middle, it does nothing for three seconds, because more may come.
- If a detail is missing, it asks at once and goes on with all that is clear. If several things fit, or if only the screen can tell what there is to
  choose from, it first goes where that can be seen.
- It asks only once and then waits for the answer. What it does before is what every answer would lead to, and it does that along with the question
  and after it. Only while the screen still has to show what the last action has brought does a question come without an action.
- If the part of a request that comes first is clear, it can do that while the user still speaks, once the next word has shown that this part is over.
- If the thing isn't there, it first looks everywhere (looking.py). If something is much like it, it says so and asks whether to take that.
  Otherwise it says that it can't be done, along with the status that means the same. The user can then ask for something else.
- At the end it says what it has done, together with the end of the task, if LONG seconds have passed since its first action.
- It says about a second of text in each unit, along with the action of that unit, and stops as soon as the user speaks.
"""

import math
import time
from collections.abc import Mapping
from dataclasses import replace
from typing import Any

from closed_loop.tasks import Action, Obs, Task
from desktops.episode import lines
from desktops.voice import WORD_ERR_SECONDS
from sd_server.native.format import Reply
from task_maker.asks import DETAILS, MOST_NAMED

from .looking import AT_ONCE, Look
from .made import Open, Talk
from .program import FINISH, INTERRUPT, PHASE, STUCK, Program, spoken

QUIET_SECONDS, BROKEN_OFF_SECONDS = 1.0, 3.0
LONG = 10
# When the answer begins: before the question is over, right after it, or after a while. The first two with their shares.
EARLY, LATE = 0.25, 0.1
SOON_SECONDS, LATE_SECONDS, EARLIEST = (0.3, 1.5), (4.0, 10.0), 0.6
# Only its page tells that a product comes in several of these.
SEEN_ONLY = "color", "size"
CANNOT = "cannot"
# What stays as it is when the request is over but the work has begun already.
GOING_ON = "left", "acts", "counted", "before", "tried"


class Talker(Program):
    """`asks` has what the computer says and what that is about, and `done` is what it says at the end. `begins` has the task that is clear before
    the request is over, and the words that tell it."""

    def __init__(self, *args: Any, asks: Mapping[str, Any] | None = None, done: str = "", begins: tuple[Task, str] | None = None, **options: Any):
        super().__init__(*args, **options)
        self.asks, self.done, self.begins = asks, done, begins
        self.at_once = bool(asks) and asks["what"] in DETAILS and asks["what"] not in SEEN_ONLY and not 0 < len(asks["apart"]) <= MOST_NAMED

    def start(self) -> None:
        super().start()
        self.words: list[str] = []
        self.says: list[dict[str, Any]] = []
        self.began: int | None = None
        self.early: int | None = None
        self.at_fork = False
        self.first = self.session.task.parts[0] if isinstance(self.session.task, Talk) else self.session.task
        if isinstance(self.first, Open | Look):
            self.first.seen.clear()
        self.clear_from = self.words_until_clear()

    def summary(self) -> dict[str, Any]:
        return {"says": self.says} | ({"early": self.early} if self.early is not None else {}) | ({"at once": AT_ONCE in self.first.seen} if isinstance(self.first, Look) else {})

    def words_until_clear(self) -> float:
        """How many words of the request have to be over for the first step to be clear: those that tell it, and the next one."""
        if not (self.begins and self.session.user.clips):
            return math.inf
        letters, told = lambda text: sum(map(str.isalnum, text)), 0
        for number, word in enumerate(self.session.user.clips[lines(self.session.task)[0]].words, 1):
            told += 0 if word.get("role") == "aside" else letters(word["text"])
            if told >= letters(self.begins[1]):
                return number + 1
        return math.inf

    def take_in(self, heard: int) -> None:
        kept = {name: getattr(self, name) for name in GOING_ON} if heard == 1 and self.began is not None else {}
        if self.over:
            self.began = None
        super().take_in(heard)
        vars(self).update(kept)

    def answer(self) -> Reply:
        self.at_fork = False
        reply = super().answer()
        if reply.action and reply.action != INTERRUPT and self.began is None:
            self.began = self.unit
            self.early = self.early if self.line else self.unit
        if self.speaking:
            self.words = []
        elif self.asks and self.line == 1 and not self.says and self.may_ask():
            if self.asks["what"] == CANNOT:
                self.say(CANNOT, self.asks["question"])
                reply = Reply(action=STUCK)
            else:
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
        return bool(self.left or self.first.next_actions(self.obs))

    def until(self) -> float:
        return self.session.voice.zero + (self.unit + 1) * self.settings.unit_seconds

    def quiet(self, seconds: float = QUIET_SECONDS) -> bool:
        _, end = self.session.user.last()
        return self.until() - end - WORD_ERR_SECONDS >= seconds

    def may_ask(self) -> bool:
        return (self.at_once or self.at_fork) and self.quiet(BROKEN_OFF_SECONDS if self.asks["broken off"] else QUIET_SECONDS)

    def free(self) -> bool:
        if not self.line:
            return self.session.user.words(self.until()) >= self.clear_from and not self.open
        more_may_come = self.asks and self.asks["broken off"] and self.line == 1 and not self.quiet(BROKEN_OFF_SECONDS)
        return super().free() and not more_may_come

    def steps(self, task: Task, obs: Obs) -> list[Action]:
        return super().steps(task if self.line else self.begins[0], obs)

    def plan(self, obs: Obs) -> list[Reply]:
        if not self.line and self.begins[0].done(obs):
            return []
        replies = super().plan(obs)
        if self.asks and self.line == 1:
            nowhere = isinstance(self.first, Look) and self.first.done(obs)
            self.at_fork = nowhere or isinstance(self.first, Open) and not replies and self.first.fork(obs)
            return [] if nowhere else replies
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
