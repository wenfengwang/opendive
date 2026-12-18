"""Generated training tasks: a random page of a random product domain, a spoken request, the checker and B(t).

`generate(seed)` builds one `GenTask`: a page spec (`static/gen/app.js` renders it from `/spec/KEY`), the sentence, the goal stages
and the starting values. `task(gen)` turns it into a closed-loop `Task` whose `done` reads the page's reported state and fails on
side effects (any value, press, removal or card move the request did not ask for), and whose `next_actions` is B(t) for grading and
the scripted policy. Everything is a function of the seed, so a task id names the same page, sentence and voice everywhere.

None of these pages, sentences or labels are S2 or S3 ones; `leak.py` checks the sentences and the vocabulary.
"""

import hashlib
import random
from collections import Counter
from dataclasses import dataclass, field, replace
from typing import Any, Callable

from closed_loop import world
from closed_loop.tasks import Action, Click, Drag, Key, MoveTo, Obs, Release, Scroll, Task, Type, WebApp, norm

from . import vocab as V
from .vocab import Domain, Pair

ACCENTS = ("#2563eb", "#0f766e", "#7c3aed", "#db2777", "#ea580c", "#059669", "#4f46e5", "#0891b2", "#b45309", "#be123c", "#1d4ed8", "#15803d")
FAMILIES_EN = ("DejaVu Sans", "Liberation Sans", "DejaVu Serif", "Noto Sans CJK SC")
FAMILIES_ZH = ("Noto Sans CJK SC", "Noto Serif CJK SC", "DejaVu Sans")


@dataclass(frozen=True)
class Val:
    id: str
    kind: str
    want: Any
    targets: tuple[str, ...] = ()
    menu: str | None = None


@dataclass(frozen=True)
class Press:
    id: str
    ok: str | None = None
    modal: str | None = None
    enable_at: float | None = None


@dataclass(frozen=True)
class Open:
    id: str
    search: tuple[str, str, str, str] | None = None


@dataclass(frozen=True)
class Remove:
    row: str
    action: str
    ok: str | None = None
    modal: str | None = None


@dataclass(frozen=True)
class Sort:
    table: str
    key: str
    sid: str


@dataclass(frozen=True)
class Move:
    board: str
    card: str
    col: str


@dataclass(frozen=True)
class Restore:
    action: str


Goal = Val | Press | Open | Remove | Sort | Move | Restore


@dataclass
class GenTask:
    seed: int
    family: str
    lang: str
    key: str
    spec: dict
    sentence: str
    stages: list[list[Goal]]
    init: dict[str, Any]
    boards: dict[str, dict[str, list[str]]]
    path: dict[str, list[tuple[str, str, str]]]
    enter: dict[str, str] = field(default_factory=dict)
    cue: str | None = None
    cue_stage: int = 0
    window_ms: float | None = None
    idle: bool = False
    level: str = "1"
    tags: tuple[str, ...] = ()


class Page:
    """Builds one page spec: blocks of components, ids, starting values, and where hidden components sit (tab or section)."""

    def __init__(self, rng: random.Random, lang: str, domain: Domain):
        self.rng, self.lang, self.d = rng, lang, domain
        self.n = 0
        self.blocks: list[dict] = []
        self.init: dict[str, Any] = {}
        self.boards: dict[str, dict[str, list[str]]] = {}
        self.path: dict[str, list[tuple[str, str, str]]] = {}
        self.enter: dict[str, str] = {}
        self.used: set[str] = set()
        self.extra: dict[str, Any] = {}

    def t(self, pair: Pair) -> str:
        return V.pick(pair, self.lang)

    def nid(self, prefix: str) -> str:
        self.n += 1
        return f"{prefix}{self.n}"

    def take(self, pool, k: int = 1) -> list:
        free = [p for p in pool if repr(p) not in self.used]
        out = self.rng.sample(free, min(k, len(free)))
        self.used.update(repr(p) for p in out)
        return out

    def button(self, pair: Pair, done: Pair | None = None, variant: str | None = None, **more) -> dict:
        c = {"type": "button", "btn": True, "id": self.nid("b"), "label": self.t(pair), "variant": variant or self.rng.choice(["", "", "secondary", "ghost"])}
        if done:
            c["done"] = self.t(done)
        c.update(more)
        return c

    def toggle(self, pair: Pair, on: bool | None = None) -> dict:
        c = {"type": "toggle", "id": self.nid("t"), "label": self.t(pair), "on": self.rng.random() < 0.4 if on is None else on}
        self.init[c["id"]] = c["on"]
        return c

    def check(self, pair: Pair, on: bool | None = None) -> dict:
        c = {"type": "check", "id": self.nid("c"), "label": self.t(pair), "on": self.rng.random() < 0.3 if on is None else on}
        self.init[c["id"]] = c["on"]
        return c

    def choice(self, kind: str, group: tuple[Pair, tuple[Pair, ...]], value: int | None = None) -> dict:
        label, options = group
        opts = [{"id": self.nid("o"), "label": self.t(o)} for o in options]
        c = {"type": kind, "id": self.nid("s" if kind == "select" else "r"), "label": self.t(label), "options": opts,
             "value": opts[self.rng.randrange(len(opts)) if value is None else value]["id"]}
        self.init[c["id"]] = c["value"]
        return c

    def input(self, pair: Pair, value: str = "", req: bool = False) -> dict:
        c = {"type": "input", "id": self.nid("i"), "label": self.t(pair), "placeholder": self.rng.choice(["", self.t(pair) + "…"]), "value": value, "req": req}
        self.init[c["id"]] = value
        return c

    def stepper(self, pair: Pair, value: int) -> dict:
        c = {"type": "stepper", "id": self.nid("n"), "label": self.t(pair), "value": value, "min": 0, "max": 12, "minus": self.nid("m"), "plus": self.nid("p")}
        self.init[c["id"]] = value
        return c

    def slider(self, pair: Pair, value: int) -> dict:
        c = {"type": "slider", "id": self.nid("v"), "label": self.t(pair), "value": value, "knob": self.nid("k"), "end": self.nid("e"), "start": self.nid("a")}
        self.init[c["id"]] = value
        return c

    def rows(self, k: int, actions: tuple[Pair, ...] = (), checks: bool = False) -> list[dict]:
        out = []
        palette = list(ACCENTS)
        self.rng.shuffle(palette)
        for i, (title, sub) in enumerate(self.take(self.d.items, k)):
            r = {"id": self.nid("w"), "title": self.t(title), "sub": self.t(sub)}
            if self.rng.random() < 0.6:
                r["color"] = palette[i % len(palette)]
            if checks:
                r["check"] = self.nid("x")
                self.init[r["check"]] = False
            r["actions"] = [{"btn": True, "id": self.nid("b"), "label": self.t(a), "variant": "link"} for a in actions]
            out.append(r)
        return out

    def distractor(self) -> dict:
        d, r = self.d, self.rng
        kind = r.choice(["toggle", "toggle", "button", "text", "stat", "select", "check", "radio", "stepper", "list"])
        if kind == "toggle" and (p := self.take(d.toggles)):
            return self.toggle(p[0])
        if kind == "button" and (p := self.take(d.buttons)):
            return self.button(p[0][0], p[0][1])
        if kind == "select" and (p := self.take(d.selects)):
            return self.choice("select", p[0])
        if kind == "radio" and (p := self.take(d.radios)):
            return self.choice("radio", p[0])
        if kind == "check" and (p := self.take(d.checks)):
            return self.check(p[0])
        if kind == "stepper" and (p := self.take(d.steppers)):
            return self.stepper(p[0], r.randint(0, 5))
        if kind == "stat" and d.stats:
            return {"type": "stat", "label": self.t(r.choice(d.stats)), "value": r.choice(["1,284", "37", "92%", "$412.50", "6.4 h", "18", "3 / 5", "¥2,960"])}
        if kind == "list" and sum(repr(i) not in self.used for i in d.items) >= 2:
            return {"type": "list", "id": self.nid("l"), "rows": self.rows(r.randint(2, 3))}
        pool = d.blurbs or ((("All changes are saved automatically.", "所有更改会自动保存。")),)
        return {"type": "text", "text": self.t(r.choice(pool)), "muted": True}

    def block(self, items: list[dict], title: Pair | str | None = None, pin: str | None = None) -> dict:
        b = {"title": self.t(title) if isinstance(title, tuple) else title, "items": items, "span": 1, "pin": pin}
        self.blocks.append(b)
        return b

    def theme(self) -> dict:
        r = self.rng
        accent = r.choice(ACCENTS)
        dark = r.random() < 0.15
        font = r.choice([14, 15, 16, 16, 17, 18, 19])
        bar = r.choice(["white", "white", "accent", "dark"]) if not dark else "dark"
        bars = {"white": ("#ffffff", "#1f2328"), "accent": (accent, "#ffffff"), "dark": ("#1e2430", "#e6e9ef")}[bar]
        bg = r.choice(["#f6f7f9", "#f3f4f6", "#fafafa", "#eef2f7", "#f7f5f2", "#ffffff"]) if not dark else r.choice(["#14171c", "#181b21", "#101418"])
        families = FAMILIES_EN if self.lang == "en" else FAMILIES_ZH
        return {"vars": {
            "accent": accent, "onaccent": "#ffffff", "bg": bg, "card": "#ffffff" if not dark else "#1f242c", "fg": "#1f2328" if not dark else "#e6e9ef",
            "muted": "#667085" if not dark else "#9aa4b2", "border": "#e4e7ec" if not dark else "#323a46", "soft": "#eef2ff" if not dark else "#2a3140",
            "input": "#ffffff" if not dark else "#161a20", "disabled": "#c9ced6" if not dark else "#3a4250", "danger": "#d92d20", "ok": "#16a34a",
            "bar": bars[0], "barfg": bars[1], "bannerbg": r.choice(["#111827", "#1e293b", "#ffffff", "#fef3c7"]), "bannerfg": "#f9fafb",
            "radius": f"{r.choice([0, 4, 6, 8, 10, 12, 16])}px", "font": f"{font}px", "family": r.choice(families), "gap": f"{r.choice([12, 16, 20, 24])}px",
            "pad": f"{r.choice([12, 16, 20, 24])}px", "width": f"{r.choice([880, 960, 1040, 1120, 1200])}px", "cols": str(r.choice([1, 2, 2, 2, 3, 3])),
            "shadow": r.choice(["none", "0 1px 3px rgba(0,0,0,.08)", "0 4px 14px rgba(0,0,0,.08)"]),
        }}

    def finish(self, key: str, fill: int) -> dict:
        r = self.rng
        for _ in range(fill):
            target = r.choice(self.blocks) if self.blocks and r.random() < 0.5 else self.block([], None)
            target["items"].insert(r.randrange(len(target["items"]) + 1), self.distractor())
        for b in self.blocks:
            if b["title"] is None and r.random() < 0.7:
                b["title"] = self.t(r.choice(self.d.headings + self.d.nav))
            b["items"] = [i for i in b["items"] if i]
        self.blocks = [b for b in self.blocks if b["items"]]
        r.shuffle(self.blocks)
        self.blocks = [b for b in self.blocks if b["pin"] == "start"] + [b for b in self.blocks if not b["pin"]] + [b for b in self.blocks if b["pin"] == "end"]
        theme = self.theme()
        if self.extra.get("cols"):
            theme["vars"]["cols"] = str(self.extra.pop("cols"))
        brand = self.t(r.choice(self.d.brands))
        nav = {"pos": r.choice(["top", "top", "left", "none"]), "items": [self.t(n) for n in self.d.nav], "active": r.randrange(len(self.d.nav))}
        initials = "".join(w[0] for w in V.pick(r.choice(V.PEOPLE), "en").split()[:2])
        return {"key": key, "lang": self.lang, "title": brand, "brand": brand, "heading": self.t(r.choice(self.d.headings)), "sub": r.choice(["", self.t(r.choice(self.d.nav))]),
                "user": initials if r.random() < 0.7 else None, "nav": nav if nav["pos"] != "none" else None, "theme": theme, "blocks": self.blocks, **self.extra}


def sample_value(rng: random.Random, kind: str, lang: str) -> str:
    if kind == "person":
        return V.pick(rng.choice(V.PEOPLE), lang)
    if kind == "city":
        return V.pick(rng.choice(V.CITIES), lang)
    if kind == "word":
        return V.pick(rng.choice(V.WORDS), lang)
    if kind == "email":
        return rng.choice(["olivia", "ethan.b", "team", "grace.kim", "leo", "hello", "mia.k", "jack"]) + "@" + rng.choice(["example.com", "mail.test", "acme.io"])
    if kind == "code":
        return rng.choice(["SPRING", "SAVE", "WELCOME", "BLUE", "TRIP", "MAPLE"]) + str(rng.randint(10, 99))
    if kind == "phone":
        return f"{rng.randint(130, 189)}{rng.randint(1000, 9999)}{rng.randint(1000, 9999)}"
    if kind == "postcode":
        return str(rng.randint(10000, 99999)) if lang == "en" else str(rng.randint(100000, 899999))
    if kind == "order":
        return str(rng.randint(20000, 98999))
    if kind == "amount":
        return str(rng.choice([25, 40, 75, 120, 150, 300, 480, 65]))
    return str(rng.randint(12, 95))


def say(rng: random.Random, lang: str, en: list[str], zh: list[str], filler: bool = True, **slots: str) -> str:
    text = rng.choice(en if lang == "en" else zh).format(**slots)
    if filler and rng.random() < 0.08:
        text = rng.choice(["Okay, ", "Um, ", "So, "] if lang == "en" else ["好，", "嗯，", "那个，"]) + (text[0].lower() + text[1:] if lang == "en" else text)
    return text


def joined(items: list[str], lang: str) -> str:
    if lang == "zh":
        return "、".join(items[:-1]) + "和" + items[-1] if len(items) > 1 else items[0]
    return ", ".join(items[:-1]) + " and " + items[-1] if len(items) > 1 else items[0]


class Builder:
    def __init__(self, seed: int):
        self.seed = seed
        self.rng = random.Random(seed)
        self.lang = "en" if self.rng.random() < 0.5 else "zh"
        self.d = self.rng.choice(V.DOMAINS)
        self.p = Page(self.rng, self.lang, self.d)
        self.window_ms: float | None = None
        self.idle = False
        self.cue: str | None = None
        self.tags: list[str] = []
        self.filler = True

    def s(self, en: list[str], zh: list[str], **slots: str) -> str:
        return say(self.rng, self.lang, en, zh, self.filler, **slots)

    def place(self, items: list[dict], title: Pair | str | None = None) -> dict:
        if self.p.blocks and self.rng.random() < 0.35:
            b = self.rng.choice(self.p.blocks)
            b["items"] += items
            return b
        return self.p.block(items, title)

    def press(self) -> tuple[str, list[list[Goal]]]:
        (label, done) = self.p.take(self.d.buttons)[0]
        b = self.p.button(label, done)
        self.place([{"type": "buttons", "items": [b] + [self.p.button(x[0], x[1]) for x in self.p.take(self.d.buttons, self.rng.randint(1, 3))]}])
        name = self.p.t(label)
        return self.s(["Click {b}.", "Press the {b} button.", "Hit {b}, please.", "Can you click {b}?", "Please press {b}.", "Click the {b} button for me."],
                      ["点击{b}。", "点一下{b}按钮。", "帮我点{b}。", "请按{b}。", "按一下{b}。", "点{b}那个按钮。"], b=name), [[Press(b["id"])]]

    def press_confirm(self) -> tuple[str, list[list[Goal]]]:
        (label, done) = self.p.take(self.d.buttons)[0]
        name = self.p.t(label)
        modal, ok, cancel = self.p.nid("d"), self.p.nid("b"), self.p.nid("b")
        title = (f"{name}?", f"确定要{name}吗？")
        b = self.p.button(label, done, variant="danger", confirm={"id": modal, "title": self.p.t(title), "text": self.p.t(("This can't be undone.", "此操作无法撤消。")),
                                                                 "ok": {"id": ok, "label": name}, "cancel": {"id": cancel, "label": self.p.t(("Cancel", "取消"))}, "danger": True})
        self.place([{"type": "buttons", "items": [b] + [self.p.button(x[0], x[1]) for x in self.p.take(self.d.buttons, self.rng.randint(0, 2))]}])
        self.tags.append("dialog")
        return self.s(["Click {b} and confirm it.", "Press {b}, then confirm.", "Click {b} and say yes to the confirmation.", "Hit {b} and confirm if it asks."],
                      ["点{b}，然后确认。", "点{b}，弹出确认就点确定。", "点一下{b}，再确认一下。"], b=name), [[Press(b["id"], ok=ok, modal=modal)]]

    def toggle(self, k: int = 1) -> tuple[str, list[list[Goal]]]:
        pool = self.p.take(self.d.toggles, k + self.rng.randint(1, 4))
        comps = [self.p.toggle(x) for x in pool]
        self.place(comps, self.rng.choice(self.d.headings))
        chosen = self.rng.sample(comps, k)
        goals = [Val(c["id"], "toggle", not c["on"], (c["id"],)) for c in chosen]
        if k == 1:
            c = chosen[0]
            if c["on"]:
                return self.s(["Turn off {t}.", "Switch {t} off.", "Disable {t}.", "Please turn {t} off."], ["关闭{t}。", "把{t}关掉。", "关掉{t}。", "停用{t}。"], t=c["label"]), [goals]
            return self.s(["Turn on {t}.", "Switch {t} on.", "Enable {t}.", "Please turn {t} on."], ["打开{t}。", "把{t}打开。", "开启{t}。", "启用{t}。"], t=c["label"]), [goals]
        on = [c["label"] for c in chosen if not c["on"]]
        off = [c["label"] for c in chosen if c["on"]]
        parts = []
        if on:
            parts.append(("turn on " if self.lang == "en" else "打开") + joined(on, self.lang))
        if off:
            parts.append(("turn off " if self.lang == "en" else "关闭") + joined(off, self.lang))
        text = (" and ".join(parts) + ".") if self.lang == "en" else ("，".join(parts) + "。")
        return text[0].upper() + text[1:], [goals]

    def check(self) -> tuple[str, list[list[Goal]]]:
        pool = self.p.take(self.d.checks, self.rng.randint(2, 3))
        comps = [self.p.check(x) for x in pool]
        self.place(comps)
        c = self.rng.choice(comps)
        if c["on"]:
            text = self.s(["Untick {c}.", "Uncheck {c}.", "Clear the {c} box."], ["取消勾选{c}。", "把{c}的勾去掉。"], c=c["label"])
        else:
            text = self.s(["Tick {c}.", "Check the {c} box.", "Select {c}."], ["勾选{c}。", "把{c}勾上。"], c=c["label"])
        return text, [[Val(c["id"], "check", not c["on"], (c["id"],))]]

    def radio(self) -> tuple[str, list[list[Goal]]]:
        group = self.p.take(self.d.radios)[0]
        c = self.p.choice("radio", group)
        self.place([c])
        o = self.rng.choice([o for o in c["options"] if o["id"] != c["value"]])
        return self.s(["Choose {o}.", "Pick {o} for {g}.", "Set {g} to {o}.", "Switch {g} to {o}."], ["选{o}。", "{g}选{o}。", "把{g}改成{o}。", "{g}换成{o}。"],
                      o=o["label"], g=c["label"].lower() if self.lang == "en" else c["label"]), [[Val(c["id"], "radio", o["id"], (o["id"],))]]

    def select(self) -> tuple[str, list[list[Goal]]]:
        group = self.p.take(self.d.selects)[0]
        c = self.p.choice("select", group)
        self.place([c] + ([self.p.choice("select", g) for g in self.p.take(self.d.selects)] if self.rng.random() < 0.5 else []))
        o = self.rng.choice([o for o in c["options"] if o["id"] != c["value"]])
        self.tags.append("menu")
        return self.s(["Set {g} to {o}.", "Change the {g} to {o}.", "Pick {o} from the {g} menu.", "Make the {g} {o}."], ["把{g}设为{o}。", "{g}改成{o}。", "在{g}里选{o}。", "{g}选成{o}。"],
                      o=o["label"], g=c["label"].lower() if self.lang == "en" else c["label"]), [[Val(c["id"], "select", o["id"], (o["id"],), menu=c["id"])]]

    def form(self, fields: int, extra: bool = False) -> tuple[str, list[list[Goal]]]:
        pool = [i for i in self.d.inputs if self.lang == "en" or i[1] not in ("email", "code")] or list(self.d.inputs)
        specs = self.p.take(pool, fields)
        comps = [self.p.input(lab, req=True) for lab, _ in specs]
        values = [sample_value(self.rng, kind, self.lang) for _, kind in specs]
        (label, done) = self.p.take(self.d.buttons)[0]
        submit = self.p.button(label, done, variant="", submit=[c["id"] for c in comps], required=[c["id"] for c in comps])
        items: list[dict] = list(comps)
        goals: list[Goal] = [Val(c["id"], "input", v, (c["id"],)) for c, v in zip(comps, values)]
        said = [(c["label"].lower() if self.lang == "en" else c["label"], v) for c, v in zip(comps, values)]
        tail = ""
        if extra:
            group = self.p.take(self.d.radios or self.d.selects)
            if group:
                kind = "radio" if self.d.radios and group[0] in self.d.radios else "select"
                ch = self.p.choice(kind, group[0])
                o = self.rng.choice([o for o in ch["options"] if o["id"] != ch["value"]])
                items.append(ch)
                goals.append(Val(ch["id"], kind, o["id"], (o["id"],), menu=ch["id"] if kind == "select" else None))
                tail = (f", choose {o['label']}" if self.lang == "en" else f"，选{o['label']}")
        items.append({"type": "button", **submit})
        self.place(items, self.rng.choice(self.d.headings))
        self.tags.append("click_type")
        b = submit["label"]
        if len(said) == 1:
            (f, v), = said
            text = self.s(["Enter {v} as the {f}{tail} and click {b}.", "Type {v} in the {f} field{tail}, then press {b}.", "Put {v} into {f}{tail} and hit {b}."],
                          ["在{f}里填{v}{tail}，然后点{b}。", "{f}输入{v}{tail}，再点{b}。", "{f}写{v}{tail}，然后按{b}。"], v=v, f=f, b=b, tail=tail)
        else:
            if self.lang == "en":
                body = ", ".join(f"{f} {v}" for f, v in said[:-1]) + f" and {said[-1][0]} {said[-1][1]}"
                text = self.rng.choice([f"Fill in {body}{tail}, then click {b}.", f"Set {body}{tail} and press {b}."])
            else:
                body = "，".join(f"{f}填{v}" for f, v in said)
                text = self.rng.choice([f"{body}{tail}，然后点{b}。", f"{body}{tail}，最后点{b}。"])
        return text, [goals, [Press(submit["id"])]]

    def stepper(self) -> tuple[str, list[list[Goal]]]:
        pair = self.p.take(self.d.steppers)[0]
        start = self.rng.randint(0, 4)
        want = start + self.rng.choice([-2, -1, 1, 2, 3, 4]) if start >= 2 else start + self.rng.randint(1, 4)
        c = self.p.stepper(pair, start)
        self.place([c])
        return self.s(["Set {s} to {n}.", "Change {s} to {n}.", "Make {s} {n}."], ["把{s}调到{n}。", "{s}改成{n}。", "{s}设为{n}。"],
                      s=c["label"].lower() if self.lang == "en" else c["label"], n=str(want)), [[Val(c["id"], "stepper", want, (c["minus"], c["plus"]))]]

    def slider(self) -> tuple[str, list[list[Goal]]]:
        pair = self.p.take(self.d.sliders)[0]
        right = self.rng.random() < 0.6
        c = self.p.slider(pair, self.rng.randint(15, 70))
        self.place([c])
        self.tags.append("drag")
        name = c["label"].lower() if self.lang == "en" else c["label"]
        if right:
            text = self.s(["Slide {s} to the far right.", "Turn {s} all the way up.", "Max out {s}."], ["把{s}推到最右。", "{s}拉到最大。", "把{s}调到最高。"], s=name)
        else:
            text = self.s(["Slide {s} to the far left.", "Turn {s} all the way down.", "Set {s} to the minimum."], ["把{s}推到最左。", "{s}拉到最小。", "把{s}调到最低。"], s=name)
        return text, [[Val(c["id"], "slider", "max" if right else "min", (c["knob"], c["end"] if right else c["start"]))]]

    def tabbed(self) -> tuple[str, list[list[Goal]]]:
        names = self.p.take(self.d.nav, 3)
        tabs = []
        for n in names:
            tid = self.p.nid("tab")
            items = [self.p.toggle(x) for x in self.p.take(self.d.toggles, self.rng.randint(1, 3))]
            items = items or [self.p.check(x) for x in self.p.take(self.d.checks, 1)]
            tabs.append({"id": tid, "label": self.p.t(n), "items": items})
        c = {"type": "tabs", "id": self.p.nid("g"), "tabs": tabs, "active": tabs[0]["id"]}
        self.place([c])
        tab = self.rng.choice([t for t in tabs[1:] if t["items"]] or tabs[1:])
        if not tab["items"]:
            tab["items"] = [self.p.toggle(("Preview", "预览"))]
        target = self.rng.choice(tab["items"])
        for it in tab["items"]:
            self.p.path[it["id"]] = [("tab", c["id"], tab["id"])]
        verb = ("turn off" if target["on"] else "turn on") if self.lang == "en" else ("关闭" if target["on"] else "打开")
        text = self.s(["Go to the {tab} tab and {v} {t}.", "Open {tab}, then {v} {t}.", "Switch to {tab} and {v} {t}."], ["切到{tab}标签页，{v}{t}。", "打开{tab}，然后{v}{t}。", "去{tab}里{v}{t}。"],
                      tab=tab["label"], v=verb, t=target["label"])
        return text, [[Val(target["id"], target["type"], not target["on"], (target["id"],))]]

    def accordion(self) -> tuple[str, list[list[Goal]]]:
        names = self.p.take(self.d.headings + self.d.nav, 3)
        secs = []
        for n in names:
            sid = self.p.nid("sec")
            (lab, done) = self.p.take(self.d.buttons)[0] if self.rng.random() < 0.5 and any(repr(b) not in self.p.used for b in self.d.buttons) else (None, None)
            items = [self.p.button(lab, done)] if lab else [self.p.toggle(x) for x in self.p.take(self.d.toggles, 1)]
            secs.append({"id": sid, "label": self.p.t(n), "items": items})
        c = {"type": "accordion", "id": self.p.nid("g"), "sections": secs, "open": []}
        self.place([c])
        sec = self.rng.choice(secs)
        target = sec["items"][0]
        self.p.path[target["id"]] = [("acc", c["id"], sec["id"])]
        if target["type"] == "button":
            return self.s(["Expand {sec} and click {b}.", "Open the {sec} section and press {b}."], ["展开{sec}，点{b}。", "打开{sec}那一栏，然后点{b}。"],
                          sec=sec["label"], b=target["label"]), [[Press(target["id"])]]
        verb = ("turn off" if target["on"] else "turn on") if self.lang == "en" else ("关闭" if target["on"] else "打开")
        return self.s(["Expand {sec} and {v} {t}.", "Open the {sec} section, then {v} {t}."], ["展开{sec}，{v}{t}。", "打开{sec}那一栏，然后{v}{t}。"],
                      sec=sec["label"], v=verb, t=target["label"]), [[Val(target["id"], "toggle", not target["on"], (target["id"],))]]

    def list_open(self) -> tuple[str, list[list[Goal]]]:
        rows = self.p.rows(self.rng.randint(4, 6))
        c = {"type": "list", "id": self.p.nid("l"), "rows": rows}
        self.place([c], self.rng.choice(self.d.headings))
        target = self.rng.choice(rows)
        kind = self.p.t(self.d.item_kind)
        if self.rng.random() < 0.35:
            target["badge"] = self.p.t(self.rng.choice([("Overdue", "已逾期"), ("Urgent", "紧急"), ("New", "新"), ("Flagged", "已标记")]))
            target["tone"] = "warn"
            self.tags.append("read")
            return self.s(["Open the {k} marked {badge}.", "Show me the {k} that says {badge}."], ["打开标着{badge}的那个{k}。", "打开显示{badge}的{k}。"],
                          k=kind, badge=target["badge"].lower() if self.lang == "en" else target["badge"]), [[Open(target["id"])]]
        return self.s(["Open {title}.", "Show me {title}.", "Open the {k} {title}.", "Can you open {title}?"], ["打开{title}。", "打开{title}这个{k}。", "帮我打开{title}。"],
                      title=target["title"], k=kind), [[Open(target["id"])]]

    def list_delete(self) -> tuple[str, list[list[Goal]]]:
        rows = self.p.rows(self.rng.randint(3, 6), actions=(("Delete", "删除"),))
        c = {"type": "list", "id": self.p.nid("l"), "rows": rows}
        self.place([c], self.rng.choice(self.d.headings))
        target = self.rng.choice(rows)
        action = target["actions"][0]
        modal = ok = None
        if self.rng.random() < 0.6:
            modal, ok = self.p.nid("d"), self.p.nid("b")
            action["confirm"] = {"id": modal, "title": self.p.t((f"Delete {target['title']}?", f"删除{target['title']}？")), "text": self.p.t(("This can't be undone.", "此操作无法撤消。")),
                                 "ok": {"id": ok, "label": self.p.t(("Delete", "删除"))}, "cancel": {"id": self.p.nid("b"), "label": self.p.t(("Cancel", "取消"))}, "danger": True}
            self.tags.append("dialog")
        for r in rows:
            r["actions"][0]["remove"] = r["id"]
        return self.s(["Delete {title}.", "Remove {title} from the list.", "Get rid of {title}."], ["删除{title}。", "把{title}删掉。", "把{title}从列表里删除。"],
                      title=target["title"]), [[Remove(target["id"], action["id"], ok, modal)]]

    def table(self, mode: str) -> tuple[str, list[list[Goal]]]:
        cols = [{"key": f"k{i}", "label": self.p.t(c), "sid": self.p.nid("h")} for i, c in enumerate(self.d.columns)]
        rows = []
        for title, sub in self.p.take(self.d.items, self.rng.randint(4, 6)):
            rows.append({"id": self.p.nid("w"), "check": self.p.nid("x"), "cells": [self.p.t(title), self.p.t(sub), self.rng.randint(3, 980), self.p.t(self.rng.choice(self.d.stats))]})
        for r in rows:
            self.p.init[r["check"]] = False
        c = {"type": "table", "id": self.p.nid("q"), "columns": cols, "rows": rows, "checks": mode == "check"}
        self.place([c], self.rng.choice(self.d.headings))
        self.tags.append("table")
        if mode == "sort":
            col = self.rng.choice(cols[:3])
            return self.s(["Sort by {c}.", "Order the rows by {c}.", "Click the {c} column to sort it."], ["表格按{c}排一下。", "点{c}这一列排序。", "以{c}为准排个序。"],
                          c=col["label"].lower() if self.lang == "en" else col["label"]), [[Sort(c["id"], col["key"], col["sid"])]]
        chosen = self.rng.sample(rows, self.rng.randint(1, 2))
        names = [r["cells"][0] for r in chosen]
        row = "row" if len(names) == 1 else "rows"
        return self.s(["Select {n}.", "Tick the {row} for {n}.", "Check {n} in the table."], ["选中{n}。", "勾选{n}。", "把表格里的{n}勾上。"], n=joined(names, self.lang), row=row), \
            [[Val(r["check"], "check", True, (r["check"],)) for r in chosen]]

    def search(self) -> tuple[str, list[list[Goal]]]:
        sid, inp, btn = self.p.nid("f"), self.p.nid("i"), self.p.nid("b")
        items = [{"id": self.p.nid("w"), "title": self.p.t(t), "sub": self.p.t(s), "recent": False} for t, s in self.p.take(self.d.items, self.rng.randint(4, 7))]
        for it in self.rng.sample(items, min(2, len(items) - 1)):
            it["recent"] = True
        target = self.rng.choice([i for i in items if not i["recent"]])
        words = target["title"].split()
        query = words[0] if self.lang == "en" and len(words) > 1 and len(words[0]) > 3 and self.rng.random() < 0.5 else target["title"]
        c = {"type": "search", "id": sid, "input": inp, "button": btn, "label": self.p.t(("Search", "搜索")), "placeholder": self.p.t(("Search…", "搜索…")), "items": items}
        self.place([c])
        self.tags += ["search", "click_type"]
        if query != target["title"]:
            text = self.s(["Search for {q} and open {t}.", "Search {q}, then open {t}."], ["搜索{q}，然后打开{t}。"], q=query, t=target["title"])
        else:
            text = self.s(["Search for {t} and open it.", "Find {t} and open it.", "Look up {t} and open it."], ["搜索{t}，然后打开它。", "找到{t}并打开。", "搜一下{t}，打开它。"], t=target["title"])
        return text, [[Open(target["id"], (sid, inp, btn, query))]]

    def scroll_press(self) -> tuple[str, list[list[Goal]]]:
        (label, done) = self.p.take(self.d.buttons)[0]
        b = self.p.button(label, done)
        for _ in range(self.rng.randint(3, 5)):
            self.p.block([self.p.distractor() for _ in range(self.rng.randint(3, 5))])
        self.p.extra["start_bottom"] = self.rng.random() < 0.25
        self.p.extra["cols"] = 1
        self.p.block([{"type": "text", "text": self.p.t(self.rng.choice(self.d.blurbs or ((("More options", "更多选项"),)))), "muted": True},
                      {"type": "button", **b}], self.rng.choice(self.d.headings), pin="start" if self.p.extra["start_bottom"] else "end")
        self.tags.append("scroll")
        name = self.p.t(label)
        if self.p.extra["start_bottom"]:
            return self.s(["Go back up and click {b}.", "Scroll to the top and press {b}."], ["回到上面，点{b}。", "滚到最上面，然后按{b}。"], b=name), [[Press(b["id"])]]
        return self.s(["Scroll down and click {b}.", "Click {b} at the bottom of the page.", "Find {b} further down and press it."], ["往下滚，点{b}。", "点击页面底部的{b}。", "往下找到{b}，点一下。"],
                      b=name), [[Press(b["id"])]]

    def banner(self) -> tuple[str, list[list[Goal]]]:
        text, goals = self.rng.choice([self.press, self.toggle])()
        (msg, a, dcl) = self.rng.choice(V.BANNERS)
        self.p.extra["banner"] = {"id": self.p.nid("z"), "text": self.p.t(msg), "accept": {"id": self.p.nid("b"), "label": self.p.t(a)},
                                  "decline": {"id": self.p.nid("b"), "label": self.p.t(dcl)} if self.rng.random() < 0.6 else None,
                                  "pos": self.rng.choice(["bottom", "bottom", "top"]), "height": self.rng.choice([90, 140, 220, 300])}
        self.tags.append("dialog")
        return text, goals

    def intro(self) -> tuple[str, list[list[Goal]]]:
        text, goals = self.rng.choice([self.press, self.toggle, self.select])()
        (title, body, close, ok) = self.rng.choice(V.INTROS)
        self.p.extra["intro"] = {"id": self.p.nid("d"), "title": self.p.t(title), "text": self.p.t(body), "close": {"id": self.p.nid("b"), "label": self.p.t(close)},
                                 "ok": {"id": self.p.nid("b"), "label": self.p.t(ok)} if self.rng.random() < 0.7 else None, "escape": self.rng.random() < 0.5}
        self.tags.append("dialog")
        if self.rng.random() < 0.5:
            prefix = self.rng.choice(["Close this popup and ", "Get rid of the popup, then "]) if self.lang == "en" else self.rng.choice(["先把弹窗关掉，然后", "关掉这个提示，再"])
            text = prefix + (text[0].lower() + text[1:] if self.lang == "en" else text)
        return text, goals

    def kanban(self) -> tuple[str, list[list[Goal]]]:
        if not self.d.board[0] and not self.p.blocks:
            self.d = self.rng.choice([d for d in V.DOMAINS if d.board[0]])
            self.p = Page(self.rng, self.lang, self.d)
        cols_pool, cards_pool = self.d.board
        if not cols_pool:
            return self.toggle()
        cols = [{"id": self.p.nid("col"), "label": self.p.t(c), "cards": []} for c in cols_pool]
        cards = [{"id": self.p.nid("card"), "label": self.p.t(c)} for c in cards_pool]
        for i, card in enumerate(cards):
            cols[i % (len(cols) - 1)]["cards"].append(card)
        c = {"type": "kanban", "id": self.p.nid("kb"), "columns": cols}
        b = self.p.block([c], self.rng.choice(self.d.headings))
        b["span"] = "full"
        self.p.boards[c["id"]] = {k["id"]: [x["id"] for x in k["cards"]] for k in cols}
        card = self.rng.choice(cards)
        here = next(k for k in cols if card in k["cards"])
        to = self.rng.choice([k for k in cols if k is not here])
        self.tags.append("drag")
        return self.s(["Move {card} to {col}.", "Drag {card} into {col}.", "Put the {card} card in {col}."], ["把{card}拖到{col}。", "把{card}移到{col}一栏。", "{card}这张卡片挪到{col}。"],
                      card=card["label"], col=to["label"]), [[Move(c["id"], card["id"], to["id"])]]

    def wait_enable(self) -> tuple[str, list[list[Goal]]]:
        (label, done) = self.p.take(self.d.buttons)[0]
        at = self.rng.choice([1200, 1800, 2500, 3200])
        b = self.p.button(label, done, enable_at=at)
        self.place([{"type": "text", "text": self.p.t(("Preparing… this takes a moment.", "正在准备，请稍候……")), "muted": True}, {"type": "button", **b}])
        self.window_ms = 6000
        self.tags += ["timed", "read"]
        return self.s(["Wait until {b} is available, then click it.", "{b} isn't ready yet. Click it once it's enabled.", "When {b} becomes clickable, press it."],
                      ["等{b}可以点了再点它。", "{b}现在还不能点，能点了就按一下。", "等{b}亮起来以后点它。"], b=b["label"]), [[Press(b["id"], enable_at=at)]]

    def toast(self) -> tuple[str, list[list[Goal]]]:
        (msg, action) = self.rng.choice(V.TOASTS)
        until = self.rng.choice([2500, 3500, 5000])
        aid = self.p.nid("b")
        self.p.extra["toast"] = {"id": self.p.nid("u"), "text": self.p.t(msg), "action": {"id": aid, "label": self.p.t(action)}, "until": until, "restored": self.p.t(("Restored", "已恢复"))}
        self.place([{"type": "text", "text": "", "restored": True}] + [self.p.distractor() for _ in range(2)])
        self.window_ms = until
        self.tags += ["timed", "dialog"]
        thing = self.p.t(msg).split(" ")[0].lower() if self.lang == "en" else ""
        return self.s(["Bring that {t} back.", "Restore the {t} I just removed.", "Oops, get that {t} back."], ["把刚才删掉的恢复。", "快恢复回来。", "把它找回来。"], t=thing), [[Restore(aid)]]

    def code(self) -> tuple[str, list[list[Goal]]]:
        label = self.rng.choice(V.CODE_LABELS)
        value = "".join(self.rng.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(self.rng.choice([4, 5, 6])))
        inp = self.p.input(label, req=True)
        (blabel, done) = self.p.take(self.d.buttons)[0]
        b = self.p.button(blabel, done, variant="", submit=[inp["id"]], required=[inp["id"]])
        inp["enter"] = b["id"]
        self.p.enter[inp["id"]] = b["id"]
        self.place([{"type": "code", "label": self.p.t(label), "value": value}])
        self.place([inp, {"type": "button", **b}])
        self.tags += ["read", "click_type"]
        name = self.p.t(label)
        return self.s(["Copy the {c} on the screen into the box and press {b}.", "Enter the {c} you see and click {b}."], ["把屏幕上的{c}填到框里，然后点{b}。", "输入页面上显示的{c}，再点{b}。"],
                      c=name, b=b["label"]), [[Val(inp["id"], "input", value, (inp["id"],))], [Press(b["id"])]]

    def chatter(self) -> tuple[str, list[list[Goal]]]:
        self.toggle()
        self.idle = True
        return self.p.t(self.rng.choice(V.CHATTER)), []

    def compound(self) -> tuple[str, list[list[Goal]]]:
        self.filler = False
        parts = self.rng.sample([self.toggle, self.radio, self.select, self.stepper, self.check], 2)
        texts, stages = [], []
        for f in parts:
            t, g = f()
            texts.append(t.rstrip(".。"))
            stages += g
        (label, done) = self.p.take(self.d.buttons)[0]
        b = self.p.button(label, done)
        self.place([{"type": "button", **b}])
        first = texts[0]
        rest = [t[0].lower() + t[1:] if self.lang == "en" else t for t in texts[1:]]
        if self.lang == "en":
            text = f"{first}, {', '.join(rest)}, then click {b['label']}."
        else:
            text = f"{first}，{'，'.join(rest)}，然后点{b['label']}。"
        return text, [[g for s in stages for g in s], [Press(b["id"])]]

    def followup(self) -> tuple[str, list[list[Goal]]]:
        self.filler = False
        first, g1 = self.rng.choice([self.toggle, self.press, self.radio, self.select])()
        second, g2 = self.rng.choice([self.toggle, self.press, self.stepper, self.check])()
        lead = self.rng.choice(["Now ", "And now ", "Also, "]) if self.lang == "en" else self.rng.choice(["接着", "然后", "再"])
        self.cue = lead + (second[0].lower() + second[1:] if self.lang == "en" else second)
        return first, g1 + g2


FAMILIES: dict[str, tuple[float, Callable[[Builder], tuple[str, list[list[Goal]]]]]] = {
    "press": (8, Builder.press), "press_confirm": (4, Builder.press_confirm), "toggle": (8, Builder.toggle), "toggles": (6, lambda b: b.toggle(b.rng.choice([2, 3]))),
    "check": (4, Builder.check), "radio": (5, Builder.radio), "select": (7, Builder.select), "form1": (6, lambda b: b.form(1)), "form2": (5, lambda b: b.form(2, b.rng.random() < 0.4)),
    "form3": (3, lambda b: b.form(3, True)), "stepper": (5, Builder.stepper), "slider": (4, Builder.slider), "tab": (5, Builder.tabbed), "accordion": (4, Builder.accordion),
    "list_open": (6, Builder.list_open), "list_delete": (4, Builder.list_delete), "table_sort": (3, lambda b: b.table("sort")), "table_check": (4, lambda b: b.table("check")),
    "search": (6, Builder.search), "scroll": (6, Builder.scroll_press), "banner": (5, Builder.banner), "intro": (4, Builder.intro), "kanban": (4, Builder.kanban),
    "wait": (3, Builder.wait_enable), "toast": (3, Builder.toast), "code": (3, Builder.code), "chatter": (2, Builder.chatter), "compound": (6, Builder.compound),
    "followup": (5, Builder.followup),
}
LEVELS = {"press": "1", "toggle": "1", "check": "1", "radio": "1", "list_open": "1", "table_sort": "1", "chatter": "1", "wait": "timed", "toast": "timed",
          "form3": "4+", "compound": "4+", "search": "4+", "kanban": "2-3"}


def key_for(seed: int) -> str:
    return hashlib.sha1(f"gen{seed}".encode()).hexdigest()[:10]


def generate(seed: int, family: str | None = None) -> GenTask:
    b = Builder(seed)
    names = list(FAMILIES)
    if family is None:
        family = b.rng.choices(names, weights=[FAMILIES[n][0] for n in names])[0]
    sentence, stages = FAMILIES[family][1](b)
    key = key_for(seed)
    spec = b.p.finish(key, b.rng.randint(2, 6) if family != "scroll" else 1)
    stages = [s for s in stages if s]
    cue_stage = 0
    if b.cue is not None:
        cue_stage = len(stages) - 1
    level = LEVELS.get(family, "2-3")
    if family == "intro" or family == "banner" or family == "followup":
        level = "2-3"
    return GenTask(seed, family, b.lang, key, spec, sentence, stages, dict(b.p.init), b.p.boards, b.p.path, dict(b.p.enter), b.cue, cue_stage, b.window_ms, b.idle, level,
                   tuple(dict.fromkeys(b.tags)))


def _values(o: Obs) -> dict:
    return o.state.get("values") or {}


def satisfied(g: Goal, o: Obs) -> bool:
    st = o.state
    v = _values(o)
    if isinstance(g, Val):
        cur = v.get(g.id)
        if g.kind in ("toggle", "check"):
            return bool(cur) == g.want
        if g.kind == "slider":
            return cur is not None and st.get("dragging") != g.id and (cur >= 97 if g.want == "max" else cur <= 3)
        if g.kind == "input":
            return cur is not None and norm(str(cur)) == norm(g.want)
        return cur == g.want
    if isinstance(g, Press):
        return g.id in st.get("pressed", [])
    if isinstance(g, Open):
        opened = st.get("opened") or []
        return bool(opened) and opened[-1] == g.id
    if isinstance(g, Remove):
        return g.row in st.get("removed", [])
    if isinstance(g, Sort):
        return (st.get("sort") or {}).get(g.table) == g.key
    if isinstance(g, Move):
        return g.card in ((st.get("kanban") or {}).get(g.board) or {}).get(g.col, []) and not st.get("dragging")
    if isinstance(g, Restore):
        return bool(st.get("undone"))
    return False


def _covered(gen: GenTask, o: Obs, name: str) -> list[Action]:
    banner = gen.spec.get("banner")
    if not banner or not o.state.get("overlay") or banner["id"] not in o.rects or name not in o.rects:
        return []
    x1, y1, x2, y2 = o.rects[name]
    bx1, by1, bx2, by2 = o.rects[banner["id"]]
    cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
    if bx1 <= cx <= bx2 and by1 <= cy <= by2:
        return [Click(tuple(i for i in (banner["accept"]["id"], (banner.get("decline") or {}).get("id")) if i))]
    return []


def _reach(gen: GenTask, o: Obs, name: str, action: Action) -> list[Action]:
    v = _values(o)
    for kind, container, section in gen.path.get(name, []):
        if kind == "tab" and (v.get(container) or _first_tab(gen, container)) != section:
            return [Click((section,))]
        if kind == "acc" and section not in (v.get(container) or []):
            return [Click((section,))]
    if name in o.rects:
        return _covered(gen, o, name) or [action]
    sign = (o.state.get("where") or {}).get(name)
    return [Scroll(sign)] if sign else []


def _first_tab(gen: GenTask, container: str) -> str | None:
    for block in gen.spec["blocks"]:
        for it in block["items"]:
            if it.get("id") == container:
                return it["active"]
    return None


def _input(gen: GenTask, o: Obs, name: str, want: str) -> list[Action]:
    cur = str(_values(o).get(name) or "")
    if o.state.get("focus") == name:
        if not cur:
            return [Type(want)]
        if norm(want).startswith(norm(cur)) and len(cur) < len(want):
            return [Type(want[len(cur):]), Type(want[len(cur):].strip())]
        return [Key(("ctrl+a",)), Key(("backspace",)), Type(want)]
    return _reach(gen, o, name, Click((name,)))


def goal_actions(gen: GenTask, g: Goal, o: Obs) -> list[Action]:
    st = o.state
    if isinstance(g, Val):
        if g.kind == "input":
            return _input(gen, o, g.id, g.want)
        if g.kind == "select":
            if st.get("menu") == g.menu:
                return [Click(g.targets)]
            return _reach(gen, o, g.menu, Click((g.menu,)))
        if g.kind == "stepper":
            cur = _values(o).get(g.id, gen.init.get(g.id))
            return _reach(gen, o, g.targets[1] if cur < g.want else g.targets[0], Click((g.targets[1] if cur < g.want else g.targets[0],)))
        if g.kind == "slider":
            if st.get("dragging") == g.id:
                cur = _values(o).get(g.id, 50)
                return [Release()] if (cur >= 97 if g.want == "max" else cur <= 3) else [MoveTo((g.targets[1],))]
            if st.get("dragging"):
                return [Release()]
            return _reach(gen, o, g.targets[0], Drag((g.targets[0],)))
        return _reach(gen, o, g.targets[0], Click(g.targets))
    if isinstance(g, Press):
        if g.modal and st.get("modal") == g.modal:
            return [Click((g.ok,))]
        if g.enable_at is not None and g.id not in (st.get("enabled") or []):
            return []
        keys: list[Action] = [Key(("enter",))] if st.get("focus") and gen.enter.get(st.get("focus")) == g.id else []
        return _reach(gen, o, g.id, Click((g.id,))) + keys
    if isinstance(g, Open):
        if g.id in o.rects:
            return _reach(gen, o, g.id, Click((g.id,)))
        if g.search:
            sid, inp, btn, query = g.search
            applied = (st.get("applied") or {}).get(sid)
            typed = str(_values(o).get(inp) or "")
            if applied is not None and norm(query) in norm(applied):
                return _reach(gen, o, g.id, Click((g.id,)))
            if norm(typed) == norm(query):
                return [Key(("enter",)), Click((btn,))] if st.get("focus") == inp else [Click((btn,))]
            return _input(gen, o, inp, query)
        return _reach(gen, o, g.id, Click((g.id,)))
    if isinstance(g, Remove):
        if g.modal and st.get("modal") == g.modal:
            return [Click((g.ok,))]
        return _reach(gen, o, g.action, Click((g.action,)))
    if isinstance(g, Sort):
        return _reach(gen, o, g.sid, Click((g.sid,)))
    if isinstance(g, Move):
        if st.get("dragging") == g.card:
            return [Release()] if st.get("over") == g.col else [MoveTo((g.col,))]
        if st.get("dragging"):
            return [Release()]
        return _reach(gen, o, g.card, Drag((g.card,)))
    if isinstance(g, Restore):
        return [Click((g.action,))] if st.get("toast") and g.action in o.rects else []
    return []


def next_actions(gen: GenTask, o: Obs) -> list[Action]:
    st = o.state
    if not st.get("ready"):
        return []
    intro = gen.spec.get("intro")
    if intro and st.get("modal") == intro["id"]:
        ids = tuple(x["id"] for x in (intro["close"], intro.get("ok")) if x)
        return [Click(ids)] + ([Key(("escape",))] if intro.get("escape") else [])
    for i, stage in enumerate(gen.stages):
        if gen.cue and i == gen.cue_stage and i > 0 and not st.get("cue"):
            return []
        todo = [g for g in stage if not satisfied(g, o)]
        if todo:
            out: list[Action] = []
            for g in todo:
                out += goal_actions(gen, g, o)
            return out
    return []


def done(gen: GenTask, o: Obs) -> bool:
    st = o.state
    if not st.get("ready"):
        return False
    goals = [g for s in gen.stages for g in s]
    if not all(satisfied(g, o) for g in goals):
        return False
    v = _values(o)
    wanted = {g.id for g in goals if isinstance(g, Val)}
    if any(v.get(k, init) != init for k, init in gen.init.items() if k not in wanted):
        return False
    if Counter(st.get("pressed", [])) != Counter([g.id for g in goals if isinstance(g, Press)] + [g.action for g in goals if isinstance(g, Remove)]):
        return False
    if sorted(st.get("removed", [])) != sorted(g.row for g in goals if isinstance(g, Remove)):
        return False
    if st.get("early", 0):
        return False
    moves = {(g.board, g.card): g.col for g in goals if isinstance(g, Move)}
    for board, cols in gen.boards.items():
        now = (st.get("kanban") or {}).get(board, cols)
        for col, cards in now.items():
            for card in cards:
                if moves.get((board, card), next(k for k, c in cols.items() if card in c)) != col:
                    return False
    if gen.idle and (st.get("opened") or st.get("sort") and any((st.get("sort") or {}).values())):
        return False
    return True


def task(gen: GenTask) -> Task:
    world.SPECS[gen.key] = gen.spec
    cue_when = None
    if gen.cue:
        first = [g for s in gen.stages[:gen.cue_stage] for g in s]
        cue_when = lambda o, first=first: bool(o.state.get("ready")) and all(satisfied(g, o) for g in first)
    tid = f"gen_{gen.seed}_{gen.family}_{gen.lang}"
    return Task(tid, gen.family, gen.lang, "gen", gen.sentence, WebApp("gen/app.html", f"s={gen.key}&lang={gen.lang}"),
                lambda o, gen=gen: done(gen, o), lambda o, gen=gen: next_actions(gen, o), window_ms=gen.window_ms, level=gen.level, tags=gen.tags,
                cue=gen.cue, cue_when=cue_when, cue_delay=0.6 if gen.cue else 0.0)


HOLDOUT = ("kanban", "slider", "search", "list_delete", "tab")


def split(seed: int) -> str:
    return "dev" if seed % 20 == 0 else "train"


def tasks(start: int, count: int, family: str | None = None) -> dict[str, Task]:
    out = {}
    for seed in range(start, start + count):
        t = task(generate(seed, family))
        out[t.id] = t
    return out
