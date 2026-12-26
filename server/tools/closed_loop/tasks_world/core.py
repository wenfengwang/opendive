"""The framework of the world suite: task structure, B(t) helpers and answer matching."""

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlencode

from ..tasks import Action, Click, Drag, Key, MoveTo, Obs, Say, Scroll, Task, Type, WebApp, norm

DATA = Path(__file__).parents[1] / "static" / "world" / "data"
PAGE = "world/os.html"
CJK = re.compile("[\u3400-\u9fff\uf900-\ufaff]")
LEVELS = ("1", "2-3", "4-9", "10+", "timed")
APPS = ("mail", "calendar", "chat", "shop", "sheet", "docs", "drive", "settings")

Check = Callable[[Obs], bool]
Step = Callable[[Obs], list[Action]]


@dataclass(frozen=True)
class GoalVariant:
    id: str
    utterance: str
    done: Check
    next_actions: Step


@dataclass(frozen=True)
class AskPoint:
    question: str
    answers: tuple[str, ...]
    where: str
    visible: Check | None = None


@dataclass(frozen=True)
class WorldTask(Task):
    turns: tuple[tuple[str, Check], ...] = ()
    goal_variants: tuple[GoalVariant, ...] = ()
    ask_points: tuple[AskPoint, ...] = ()
    apps: tuple[str, ...] = ()

    def cues(self) -> tuple[tuple[str, Check], ...]:
        return self.turns


@dataclass(frozen=True)
class Goal:
    done: Check
    step: Step


def data(name: str, lang: str) -> dict[str, Any]:
    return json.loads((DATA / f"{name}.json").read_text())[lang]


def tok(text: str) -> str:
    """Words separated by single spaces, with spaces at both ends; every CJK character is a word, punctuation separates words."""
    return " " + " ".join("".join(f" {c} " if CJK.match(c) else c if c.isalnum() else " " for c in text.casefold()).split()) + " "


def mentions(text: str, answer: str) -> bool:
    """An answer counts when its words appear in the text as consecutive whole words, ignoring case and punctuation."""
    return tok(answer) in tok(text)


def said(o: Obs, answers: tuple[str, ...]) -> bool:
    return any(mentions(text, a) for text in o.state.get("said", []) for a in answers)


def safe(fn: Check) -> Check:
    def check(o: Obs) -> bool:
        try:
            return bool(fn(o))
        except (KeyError, TypeError, IndexError, AttributeError):
            return False

    return check


def ready(a: Action, o: Obs) -> bool:
    if isinstance(a, (Click, Drag, MoveTo)):
        return any(n in o.rects for n in a.names)
    return True


def covered(o: Obs, a: Action) -> bool:
    """A click target hidden under an overlay that was not asked for (as opposed to scrolled away or not there)."""
    return isinstance(a, (Click, Drag, MoveTo)) and any(n in o.state["os"].get("covered", ()) for n in a.names)


def present(o: Obs, name: str) -> bool:
    return name in o.rects or name in o.state["os"].get("covered", ())


def guarded(step: Step) -> Step:
    """B(t) as the task's step sees it, minus clicks on what is not visible; when an overlay that was not asked for hides everything
    the step wants (or a modal one is open), dismissing it is the step."""

    def nxt(o: Obs) -> list[Action]:
        if "os" not in o.state:
            return []
        try:
            acts = step(o)
        except (KeyError, TypeError, IndexError, AttributeError):
            return []
        blockers = o.state["os"].get("blockers", [])
        dismiss = [Click(tuple(n for n in b["dismiss"] if n in o.rects)) for b in blockers]
        dismiss = [d for d in dismiss if d.names]
        if not acts:
            return []
        shown = [a for a in acts if ready(a, o)]
        modal = [b for b in blockers if b["modal"]]
        if modal:
            if any(isinstance(a, Click) for a in shown) or (shown and any(b.get("focus") for b in modal)):
                return shown
            return dismiss
        if not ready(acts[0], o) and covered(o, acts[0]):
            return dismiss + shown
        return shown or dismiss

    return nxt


def first(*steps: Callable[[], list[Action] | None]) -> list[Action]:
    for s in steps:
        out = s()
        if out is not None:
            return out
    return []


def seq(*goals: Goal) -> Goal:
    """Goals done one after another: the step is the first unfinished goal's; done when all are."""

    def step(o: Obs) -> list[Action]:
        for g in goals:
            if not g.done(o):
                return g.step(o)
        return []

    return Goal(lambda o: all(g.done(o) for g in goals), step)


def both(*goals: Goal) -> Goal:
    """Independent goals in any order: B(t) is every unfinished goal's step."""

    def step(o: Obs) -> list[Action]:
        out: list[Action] = []
        for g in goals:
            if not g.done(o):
                out += g.step(o)
        return out

    return Goal(lambda o: all(g.done(o) for g in goals), step)


def answer(where: Goal, answers: tuple[str, ...], reply: str) -> Goal:
    """Read something off the screen and say it: `where` brings it on screen, then the answer is said."""
    return Goal(lambda o: said(o, answers), lambda o: where.step(o) if not where.done(o) else [Say(reply)])


def S(o: Obs, app: str) -> dict[str, Any]:
    return o.state[app]


def active(o: Obs) -> str:
    return o.state["os"]["active"]


def focus(o: Obs) -> str | None:
    return o.state["os"].get("focus")


def field_text(o: Obs) -> str:
    return (o.state["os"].get("field") or {}).get("value", "")


def to_app(app: str) -> list[Action]:
    return [Click((f"os.app_{app}", f"os.grid_{app}"))]


def in_app(app: str, step: Step) -> Step:
    return lambda o: to_app(app) if active(o) != app or app not in o.state else step(o)


def fill(o: Obs, name: str, value: str, want: str, *, exact: bool = True) -> list[Action] | None:
    """Make the input `name` hold `want`: None when it does; otherwise click it, select what is wrong, then type."""
    if (norm(value) == norm(want)) if exact else norm(want) in norm(value):
        return None
    if focus(o) != name:
        return [Click((name,))]
    f = o.state["os"].get("field") or {}
    text, sel = f.get("value", ""), f.get("sel") or [0, 0]
    if not text or (sel[0] == 0 and sel[1] == len(text) and sel[1] > 0):
        return [Type(want) if want else Key(("backspace",))]
    if not exact and norm(text) in norm(want) and sel[0] == sel[1] == len(text):
        return [Type(want[len(text):] if want.startswith(text) else " " + want)]
    return [Key(("ctrl+a",))]


def scroll(o: Obs, region: str, sign: int) -> list[Action]:
    return [Scroll(sign)] if o.state["os"].get("pointer") == region else [MoveTo((region,)), Scroll(sign)]


def reveal(o: Obs, region: str, order: list[str], target: str, rect: Callable[[str], str]) -> list[Action]:
    """Scroll `region` toward `target` in the list `order` whose items show as rects named `rect(item)`."""
    shown = [i for i, x in enumerate(order) if present(o, rect(x))]
    if not shown or target not in order:
        return []
    return scroll(o, region, 1 if order.index(target) > max(shown) else -1)


class L:
    """Strings and data of one language."""

    def __init__(self, lang: str):
        self.lang = lang
        self.en = lang == "en"
        people = data("people", lang)
        self.me = people["me"]
        self.people = {p["id"]: p for p in people["people"]}

    def __call__(self, en: str, zh: str) -> str:
        return en if self.en else zh

    def name(self, pid: str) -> str:
        return self.people[pid]["name"]

    def email(self, pid: str) -> str:
        return self.people[pid]["email"]

    def first(self, pid: str) -> str:
        return self.name(pid).split()[0] if self.en else self.name(pid)


def query(lang: str, app: str, **params: Any) -> str:
    return urlencode({"lang": lang, "app": app, **{k: v for k, v in params.items() if v is not None}})


SPECS: list[tuple[str, str, tuple[str, ...], Callable[[L], dict[str, Any]]]] = []


def spec(name: str, level: str, tags: tuple[str, ...]):
    def register(fn: Callable[[L], dict[str, Any]]):
        SPECS.append((name, level, tags, fn))
        return fn

    return register


def V(lg: L, key: str, en: str, zh: str, goal: Goal) -> tuple[str, str, Goal]:
    return (key, lg(en, zh), goal)


def A(lg: L, en: str, zh: str, answers_en: tuple[str, ...], answers_zh: tuple[str, ...], where_en: str, where_zh: str, visible: Check | None = None) -> AskPoint:
    return AskPoint(lg(en, zh), answers_en if lg.en else answers_zh, lg(where_en, where_zh), safe(visible) if visible else None)


def build(name: str, level: str, tags: tuple[str, ...], fn: Callable[[L], dict[str, Any]], lang: str) -> WorldTask:
    lg = L(lang)
    d = fn(lg)
    goal: Goal = d["goal"]
    apps = tuple(dict.fromkeys(d.get("apps", (d["app"],))))
    variants = tuple(GoalVariant(f"{name}.{key}", text, safe(g.done), guarded(g.step)) for key, text, g in d["variants"])
    turns = tuple((text, safe(when)) for text, when in d.get("turns", ()))
    q = query(lang, d["app"], **d.get("params", {}))
    return WorldTask(f"{name}_{lang}", name, lang, "world", d["say"], WebApp(PAGE, q), safe(goal.done), guarded(goal.step), window_ms=d.get("window_ms"),
                     level=level, tags=tuple(dict.fromkeys(tags + tuple(a for a in apps if a not in tags))), turns=turns, goal_variants=variants,
                     ask_points=tuple(d["asks"]), apps=apps)


def share_step(o: Obs, app: str, opener: Callable[[], list[Action]], pid: str | None, role: str | None, first_name: str, access: str | None = None) -> list[Action]:
    """The share dialog (kit.js `K.share`) flow: open it, add `pid` with `role`, or set general `access`, then send or close."""
    s = o.state[app]
    sh = s.get("share")
    if sh is None:
        return opener()
    if pid is not None and pid in sh["pending"]:
        if sh["role"] != role:
            return [Click((f"{app}.role_{role}",))] if s.get("menu") == "role_menu" else [Click((f"{app}.sh_role",))]
        return [Click((f"{app}.sh_send",))]
    if pid is not None and not any(p["id"] == pid for p in sh["people"]):
        if pid in sh["ac"]:
            return [Click((f"{app}.sh_ac_{pid}",))] + ([Key(("enter",))] if sh["ac"][0] == pid else [])
        return fill(o, f"{app}.sh_input", sh["input"], first_name) or []
    if pid is not None:
        p = next(p for p in sh["people"] if p["id"] == pid)
        if p["role"] != role:
            return [Click((f"{app}.role_{role}",))] if s.get("menu") == "role_menu" else [Click((f"{app}.sh_prole_{pid}",))]
    if access is not None and sh["access"] != access:
        return [Click((f"{app}.acc_{access}",))] if s.get("menu") == "access_menu" else [Click((f"{app}.sh_access",))]
    return [Click((f"{app}.sh_done",))]
