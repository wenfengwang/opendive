"""A trained model does a task in real time, and the program takes over once the model goes wrong.

The program looks at the same screens and knows what should be done at every moment. It checks each action of the model before it goes
out. In some runs the first useless actions may go out if they can't do harm, so that a session also shows the way out of them. The
program takes over

- instead of any other useless action,
- if the model has clicked the same place a second time and that has changed nothing either,
- if the model acts before the request is over, while something loads, or once the task is done,
- if it says that the task is over although it isn't,
- if it has done nothing for some seconds although there was something to do, from the start or later.

From then on the program works alone, so the history that the model has of its own answers never has to change. `notes` says which
units nobody should learn: useless steps, and steps that came too early or too late. If something is changed that nobody asked for,
the run ends at once, because no session comes from it. `handover` says why the program took over. If that was because of an action, it
also says which one was held back (`held`) and whether that could have changed something (`risky`).
"""

import copy
import math
import re
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Protocol

import numpy as np
from closed_loop import tasks
from closed_loop.tasks import Obs, Task, contains, matches, norm
from PIL import Image
from sd_server.native.format import Action, Click, Drag, Hover, Reply, Result, Scroll, Settings, Status, TypeText, action_to_json, to_commands
from sd_server.native.stream import Step

from .program import DELAY, FINISH, HARMLESS, PAGE, SCREEN, SPARE, STUCK, Point, Program, known

PATIENCE = 5
SAME_PIXELS = 20
AGAIN = "clicks the same place again"
# Elements that only show something else.
SHOWING = re.compile(r"os\.(app_.+|launcher|bell|tray|note_.+)|mail\.(row_.+|folder_.+|label_.+|list|back|m_(back|next|prev|text|subject)|pg_.+|search_.+|settings|help)|"
                     r"calendar\.(next|prev|today|mini_.+|day_.+|grid|search|res_.+|pop_close|menu|settings|help)|chat\.(conv_.+|nav_.+|hist|msgs|members|ch_.+|help|results)|"
                     r"shop\.(tile_.+|title_.+|card_.+|thumb_.+|hero.*|logo|nav_.+|cat_btn|cart_btn|panel_(cart|close)|search_btn|page|account|see_reviews)|"
                     r"sheet\.(grid|tab_\w+|all_sheets|title)|settings\.(nav_.+|back|fwd|sr_.+|search_box|content)|photos\.(grid|close)")


class Model(Protocol):
    settings: Settings

    def start(self) -> None: ...

    def step(self, sound: np.ndarray, screen: Image.Image | None, result: Result | None, send: Callable[[Action], bool]) -> Step: ...


def pixels(point: tuple[int, int]) -> Point:
    return point[0] * SCREEN[0] / 1000, point[1] * SCREEN[1] / 1000


def rest(want: str, text: str) -> str | None:
    """What is still to be typed after this beginning, or None if it is not a beginning."""
    if want.startswith(text):
        return want[len(text):]
    ends = [end for end in range(1, len(want) + 1) if norm(text) and norm(want[:end]) == norm(text)]
    return want[min(ends, key=lambda end: want[end - 1].casefold() != text[-1].casefold()):] if ends else None


class Practice(Program):
    """`routes` has the task once for each way to do it, and `allowed` is how many useless actions may go out.

    `harmed` tells whether something is different on a desktop that nobody has asked for."""

    def __init__(self, *args: Any, model: Model, routes: Sequence[Task], allowed: int, harmed: Callable[[Obs], bool], **options: Any):
        super().__init__(*args, **options)
        self.model, self.routes, self.allowed, self.harmed = model, routes, allowed, harmed

    def start(self) -> None:
        super().start()
        self.model.start()
        self.route, self.useless, self.idle, self.typing, self.handover, self.last = 0, 0, 0, "", None, None
        self.begun, self.again = False, False
        self.clicked: Point | None = None

    def steps(self, task: Task, obs: Obs) -> list[tasks.Action]:
        return self.routes[self.route].next_actions(obs)

    def summary(self) -> dict[str, Any]:
        return {"allowed": self.allowed, "useless": self.useless, "handover": self.handover}

    def step(self, sound: np.ndarray, screen: Image.Image | None, result: Result | None, send: Callable[[Action], bool]) -> Step:
        begun, went, held = time.monotonic(), [], {}
        self.see(screen, result)
        if not self.over and self.harmed(self.session.desktop.observe()):
            self.handover = self.handover or {"unit": self.unit, "why": "has done harm"}
            return self.act(Reply(action=STUCK), begun, send)
        if self.again and result and not self.handover and self.looks_the_same():
            self.handover = {"unit": self.unit, "why": AGAIN}
        if self.handover:
            return self.act(self.answer(), begun, send)
        with ThreadPoolExecutor(1) as pool:
            looking = pool.submit(self.look)

            def allow(action: Action) -> bool:
                self.handover = self.objection(action, looking.result())
                if self.handover:
                    held.update(held=action_to_json(action), risky=self.risky(action))
                    return False
                time.sleep(max(0.0, begun + self.rng.uniform(*DELAY) - time.monotonic()))
                went.append(action)
                return send(action)

            done = self.model.step(sound, screen, result, allow)
            right = looking.result()
        if not went and not self.handover and right.action:
            self.handover = self.missed()
        if self.handover:
            handover = {"unit": self.unit, "why": self.handover, **held}
            vars(self).update(vars(self.shadow) | {"handover": handover, "useless": self.useless})
            return self.act(right, begun, send)
        if went:
            self.follow(went[0])
        if done.reply.speech or done.problem:
            self.note(self.unit, learn=False, **({"problem": done.problem, "wrote": done.wrote} if done.problem else {}))
        return Step(done.reply, self.codec.show(self.codec.encode_reply(done.reply)), None)

    def look(self) -> Reply:
        """What the program would write now. It decides on a copy of itself, which takes its place if it takes over."""
        self.obs, self.shadow = None, None
        self.listen()
        ready = self.outcome() if self.free() else None
        self.shadow = copy.copy(self)
        self.shadow.tried, self.shadow.notes = [*self.tried], {**self.notes}
        self.shadow.left = [Reply(action=piece) for piece in self.codec.cut_text(self.typing, spare=SPARE)] if self.typing else []
        return self.shadow.choose(ready) if ready else Reply()

    def objection(self, action: Action, right: Reply) -> str | None:
        """Why this action must not go out."""
        if not self.line:
            return "acts before the request is over"
        if self.over:
            return "acts after the end"
        if self.obs is None:
            self.note(self.unit, learn=False)
            return None
        if self.obs.state["os"]["loading"]:
            return "acts while something loads"
        if self.session.task.done(self.obs):
            if action != FINISH:
                return "acts though the task is done"
        elif isinstance(action, Status):
            return "says that the task is over"
        elif (route := self.useful(action)) is None:
            self.useless += 1
            self.idle = 0
            if self.useless > self.allowed or not self.harmless(action):
                return AGAIN if self.repeats(action) else "useless"
            # Only what comes after the last of several useless actions in a row shows how to go on.
            for unit in range(self.unit if self.last is None else self.last, self.unit + 1):
                self.note(unit, learn=False)
            self.note(self.unit, useless=self.useless)
            self.last = self.unit
            return None
        else:
            self.route, self.last = route, None
        if self.idle or not right.action:
            self.note(self.unit, learn=False)
        self.idle = 0
        return None

    def missed(self) -> str | None:
        """The model has done nothing, although there was something to do."""
        self.idle += 1
        self.note(self.unit, learn=False)
        return ("stops halfway" if self.begun else "never begins") if self.idle == PATIENCE else None

    def repeats(self, action: Action) -> bool:
        """Whether this is a click on the same place as the action before."""
        return isinstance(action, Click) and self.clicked is not None and math.dist(pixels(action.point), self.clicked) <= SAME_PIXELS

    def risky(self, action: Action) -> bool:
        """Whether an action that has not gone out could have changed something."""
        self.obs = self.obs or self.session.desktop.observe()
        return not isinstance(action, Status) and not self.harmless(action)

    def harmless(self, action: Action) -> bool:
        """Whether this action can't change any data, whatever it does."""
        if not isinstance(action, Click):
            return isinstance(action, Hover | Scroll)
        name = self.under(pixels(action.point))
        return action.button == "left" and contains(PAGE, pixels(action.point)) and (name is None or bool(HARMLESS.fullmatch(name) or SHOWING.fullmatch(name)))

    def under(self, point: Point) -> str | None:
        """The element that gets a click at this point: the smallest one there."""
        hit = [(box, name) for name, box in self.obs.rects.items() if contains(box, point)]
        return min(hit, key=lambda each: (each[0][2] - each[0][0]) * (each[0][3] - each[0][1]))[1] if hit else None

    def useful(self, action: Action) -> int | None:
        """The route to which this action belongs, the one that the model is on if possible."""
        if self.typing:
            return self.route if isinstance(action, TypeText) and rest(self.typing, action.text) is not None else None
        routes = sorted(range(len(self.routes)), key=lambda route: route != self.route)
        return next((route for route in routes if self.belongs(action, self.routes[route].next_actions(self.obs))), None)

    def belongs(self, action: Action, ways: Sequence[tasks.Action]) -> bool:
        def on(names: Sequence[str], point: Point) -> bool:
            return any(contains(self.obs.rects[name], point) for name in names if name in self.obs.rects)

        for way in ways:
            if isinstance(way, tasks.Type) and isinstance(action, TypeText):
                fits = rest(way.text, action.text) is not None
            elif not matches(to_commands(action, SCREEN)[0], way, self.obs):
                fits = False
            elif isinstance(action, Click):
                fits = action.count == way.count and self.under(pixels(action.point)) in way.names
            elif isinstance(action, Drag):
                fits = not way.to or on(way.to, pixels(action.end))
            elif isinstance(action, Scroll):
                fits = all(on(move.names, self.pointer) for move in ways if isinstance(move, tasks.MoveTo))
            else:
                fits = True
            if fits:
                return True
        return False

    def follow(self, action: Action) -> None:
        """The model has acted, and the program waits for what this brings."""
        if isinstance(action, TypeText):
            wanted = [self.typing] if self.typing else [way.text for way in self.steps(self.session.task, self.obs) if isinstance(way, tasks.Type)]
            left = next((left for text in wanted if (left := rest(text, action.text)) is not None), "")
            self.typing = left if norm(left) else ""
        else:
            self.typing = ""
        if isinstance(action, Click | Hover | Drag):
            self.pointer = pixels(action.end if isinstance(action, Drag) else action.point)
        self.before = None if isinstance(action, Hover) or self.obs is None else known(self.obs)
        self.went(action)
        self.begun, self.failed = True, self.last == self.unit
        self.again = self.failed and self.repeats(action)
        self.clicked = pixels(action.point) if isinstance(action, Click) else None

    def note(self, unit: int, **more: Any) -> None:
        self.notes[unit] = self.notes.get(unit, {}) | more
