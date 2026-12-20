"""Spoken desktop tasks with programmatic success checks.

Each task names an application, the sentence the user says, `done(obs)` (the success condition, read from the application's own
state, never from the model) and `next_actions(obs)` (B(t): the inputs that advance the task at a moment, used to grade commands
and to drive the scripted policy). An `Obs` is the world at one moment: application state plus the named screen rectangles of
elements, in the 1280x720 frame.

`level` is the difficulty layer of the S2 suite (`1`, `2-3`, `4+` steps, or `timed`) and `tags` the kinds of work it covers.
Where the application does not expose the state B(t) needs (the editor's unsaved buffer, a file manager dialog's text), B(t) is the
permissive set of inputs that can advance the task, and `plan` is the fixed sequence the scripted policy plays instead.
`cue` is a second sentence spoken once `cue_when(obs)` first holds and at least `cue_delay` seconds after the request ended (either
may be left out). `cues()` lists every sentence spoken after the request, in order, each once its condition first holds after the one
before it ended; observations then carry `state["cue"]`, the number spoken so far. `cue_targets` names the elements of the request
the cue asks for: S3 does not count a click on them after the cue as a command of the old request.
"""

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Callable

from .executor import normalized_keys

Box = tuple[int, int, int, int]


@dataclass(frozen=True)
class Obs:
    state: dict[str, Any]
    rects: dict[str, Box]
    t: float = 0.0
    vt: float = 0.0


@dataclass(frozen=True)
class Click:
    """Any left click inside one of the named rectangles; `count` is only how the scripted policy clicks."""

    names: tuple[str, ...]
    count: int = 1


@dataclass(frozen=True)
class Type:
    text: str


@dataclass(frozen=True)
class Key:
    keys: tuple[str, ...]


@dataclass(frozen=True)
class Scroll:
    sign: int


@dataclass(frozen=True)
class Drag:
    names: tuple[str, ...]


@dataclass(frozen=True)
class MoveTo:
    names: tuple[str, ...]


@dataclass(frozen=True)
class Release:
    pass


@dataclass(frozen=True)
class Say:
    """An answer spoken back to the user (`say "text"`); what the backend said reaches the state as `state["said"]`."""

    text: str


Action = Click | Type | Key | Scroll | Drag | MoveTo | Release | Say


@dataclass(frozen=True)
class WebApp:
    page: str
    query: str = ""


@dataclass(frozen=True)
class EditorApp:
    content: str = ""


@dataclass(frozen=True)
class FilesApp:
    folders: tuple[str, ...]
    path: tuple[str, ...] = ()
    tree: tuple[tuple[str, tuple[str, ...]], ...] = ()
    files: tuple[str, ...] = ("notes.txt",)

    def listing(self, folder: str) -> tuple[str, ...]:
        """What the file manager shows in `folder` (the root is `fm`), in its order: folders first, then files, by code point."""
        if folder == "fm":
            return tuple(sorted(self.folders)) + tuple(sorted(self.files))
        return tuple(sorted(dict(self.tree).get(folder, ())))


@dataclass(frozen=True)
class Task:
    id: str
    spec: str
    lang: str
    tier: str
    utterance: str
    app: WebApp | EditorApp | FilesApp
    done: Callable[[Obs], bool]
    next_actions: Callable[[Obs], list[Action]]
    window_ms: float | None = None
    level: str = ""
    tags: tuple[str, ...] = ()
    plan: tuple[Action, ...] = ()
    cue: str | None = None
    cue_when: Callable[[Obs], bool] | None = None
    cue_delay: float = 0.0
    cue_targets: tuple[str, ...] = ()

    def cues(self) -> tuple[tuple[str, Callable[[Obs], bool]], ...]:
        return ((self.cue, self.cue_when),) if self.cue else ()


EDITOR_RECTS: dict[str, Box] = {"textarea": (2, 48, 1278, 716), "menu_file": (0, 22, 40, 42), "menu_save": (2, 173, 302, 195)}


def screen_rects(rects: dict[str, list[int]], geom: dict[str, float]) -> dict[str, Box]:
    ox = geom.get("sx", 0) + (geom.get("ow", 1280) - geom.get("iw", 1280)) / 2
    oy = geom.get("sy", 0) + (geom.get("oh", 720) - geom.get("ih", 720)) - (geom.get("ow", 1280) - geom.get("iw", 1280)) / 2
    out = {}
    for name, (x, y, w, h) in rects.items():
        box = (round(ox + x), round(oy + y), round(ox + x + w), round(oy + y + h))
        if 0 <= (box[1] + box[3]) / 2 < 720 and 0 <= (box[0] + box[2]) / 2 < 1280 and box[1] >= oy - 1:
            out[name] = box
    return out


def norm(text: str) -> str:
    """Case, punctuation and spacing do not matter when comparing what was typed with what was asked for."""
    return re.sub(r"\s+", " ", "".join(c for c in text if not unicodedata.category(c).startswith("P"))).strip().casefold()


def contains(box: Box, point: tuple[float, float]) -> bool:
    return box[0] <= point[0] <= box[2] and box[1] <= point[1] <= box[3]


def point(command: dict[str, Any]) -> tuple[float, float] | None:
    if "at" in command:
        return tuple(command["at"])
    x, y = command.get("x"), command.get("y")
    if isinstance(x, dict) and isinstance(y, dict) and "absolute" in x and "absolute" in y:
        return (x["absolute"], y["absolute"])
    return None


def _inside(command: dict[str, Any], names: tuple[str, ...], obs: Obs) -> bool:
    at = point(command)
    return at is not None and any(name in obs.rects and contains(obs.rects[name], at) for name in names)


def matches(command: dict[str, Any], action: Action, obs: Obs) -> bool:
    kind = command["type"]
    if isinstance(action, Drag):
        return kind == "computer.drag" and command.get("button", "left") == "left" and _inside(command, action.names, obs)
    if isinstance(action, MoveTo):
        return kind == "computer.move" and _inside(command, action.names, obs)
    if isinstance(action, Release):
        return kind == "computer.release"
    if isinstance(action, Click):
        return kind == "computer.click" and command.get("button", "left") == "left" and "at" in command and any(
            name in obs.rects and contains(obs.rects[name], command["at"]) for name in action.names)
    if isinstance(action, Type):
        return kind in ("computer.text", "computer.type") and norm(command["text"]) == norm(action.text)
    if isinstance(action, Key):
        if kind == "computer.press":
            keys = normalized_keys([command.get("key") or command.get("character") or ""] + command.get("modifiers", []))
        elif kind == "computer.hotkey":
            keys = normalized_keys(command.get("keys") or [command.get("key", "")])
        else:
            return False
        return any(keys == normalized_keys(k.split("+")) for k in action.keys) or (
            keys[-1:] == ("return",) and any(normalized_keys(k.split("+"))[-1:] == ("return",) for k in action.keys))
    if isinstance(action, Scroll):
        dy = command.get("dy", 0)
        return kind == "computer.scroll" and dy != 0 and (dy > 0) == (action.sign > 0)
    return False


GRADED = ("computer.click", "computer.text", "computer.type", "computer.press", "computer.hotkey", "computer.scroll", "computer.finish", "computer.drag", "computer.release")


def graded(command: dict[str, Any], task: Task) -> bool:
    """`move` only matters while something is dragged, so it is graded in drag tasks and neutral elsewhere."""
    return command["type"] in GRADED or (command["type"] == "computer.move" and "drag" in task.tags)


def good(command: dict[str, Any], obs: Obs, task: Task) -> bool:
    if command["type"] == "computer.finish":
        return task.done(obs)
    return any(matches(command, action, obs) for action in task.next_actions(obs))


def _form(lang: str, spec: str) -> list[Task]:
    en = lang == "en"
    q = f"lang={lang}"
    name = "Anna" if en else "张伟"
    tasks = [
        Task(f"form_send_{lang}", "form_send", lang, "single", "Please click the Send button." if en else "请点击提交按钮。", WebApp("form.html", q),
             lambda o: o.state["submitted"] is not None and o.state["resets"] == 0,
             lambda o: [] if o.state["submitted"] is not None else [Click(("send",))]),
        Task(f"form_reset_{lang}", "form_reset", lang, "single", "Please click the Reset button." if en else "请点击重置按钮。", WebApp("form.html", q + "&prefill=1"),
             lambda o: not any(o.state["values"].values()) and o.state["submits"] == 0,
             lambda o: [Click(("reset",))] if any(o.state["values"].values()) else []),
        Task(f"form_name_{lang}", "form_name", lang, "multi",
             "Type Anna into the name field, then click Send." if en else "在姓名框里输入张伟，然后点击提交。", WebApp("form.html", q),
             lambda o: o.state["submitted"] is not None and norm(o.state["submitted"]["name"]) == norm(name),
             lambda o: _form_name(o, name)),
    ]
    return [t for t in tasks if t.spec == spec]


def _form_name(o: Obs, name: str) -> list[Action]:
    if o.state["submitted"] is not None:
        return []
    value = o.state["values"]["name"]
    if norm(value) == norm(name):
        return [Click(("send",))]
    if value:
        return []
    return [Type(name)] if o.state["focus"] == "name" else [Click(("name",))]


def _settings(lang: str) -> Task:
    en = lang == "en"
    return Task(f"settings_dark_{lang}", "settings_dark", lang, "single", "Please turn on dark mode." if en else "请打开深色模式。", WebApp("settings.html", f"lang={lang}"),
                lambda o: o.state["toggles"] == {"wifi": True, "bluetooth": False, "dark": True, "notifications": False, "sound": True, "location": False},
                lambda o: [] if o.state["toggles"]["dark"] else [Click(("toggle_dark",))])


def _shop(lang: str) -> list[Task]:
    en = lang == "en"
    q = f"lang={lang}"

    def sort(o: Obs) -> list[Action]:
        if o.state["sort"] == "low":
            return []
        return [Click(("sort_low",))] if o.state["menuOpen"] else [Click(("sort_btn",))]

    return [
        Task(f"shop_add_{lang}", "shop_add", lang, "single", "Add the headphones to the cart." if en else "把耳机加入购物车。", WebApp("shop.html", q),
             lambda o: o.state["cart"] == {"headphones": 1},
             lambda o: [] if o.state["cart"].get("headphones") else [Click(("add_headphones",))]),
        Task(f"shop_checkout_{lang}", "shop_checkout", lang, "single", "Please click Checkout." if en else "请点击结算。", WebApp("shop.html", q + "&cart=1"),
             lambda o: o.state["checkedOut"], lambda o: [] if o.state["checkedOut"] else [Click(("checkout",))]),
        Task(f"shop_sort_{lang}", "shop_sort", lang, "multi", "Sort the products by price, from low to high." if en else "把商品按价格从低到高排序。", WebApp("shop.html", q),
             lambda o: o.state["sort"] == "low", sort),
    ]


def _todo(lang: str) -> list[Task]:
    en = lang == "en"
    q = f"lang={lang}"
    text = "buy milk" if en else "买牛奶"

    def add(o: Obs) -> list[Action]:
        if any(norm(i["text"]) == norm(text) for i in o.state["items"]):
            return []
        typed = o.state["typed"]
        if norm(typed) == norm(text):
            return [Click(("add",)), Key(("enter",))]
        if typed:
            return []
        return [Type(text)] if o.state["focus"] == "new" else [Click(("new",))]

    return [
        Task(f"todo_check2_{lang}", "todo_check2", lang, "single", "Check off the second task." if en else "勾选第二个任务。", WebApp("todo.html", q),
             lambda o: [i["done"] for i in o.state["items"]] == [False, True, False, False],
             lambda o: [] if o.state["items"][1]["done"] else [Click(("chk_1",))]),
        Task(f"todo_add_{lang}", "todo_add", lang, "multi", "Add a task called buy milk." if en else "添加一个任务，内容是买牛奶。", WebApp("todo.html", q),
             lambda o: sum(norm(i["text"]) == norm(text) for i in o.state["items"]) == 1 and len(o.state["items"]) == 5, add),
    ]


def icon_box(index: int) -> Box:
    return (160 + 94 * index, 92, 247 + 94 * index, 165)


def _files(lang: str) -> Task:
    en = lang == "en"
    folders = ("Documents", "Downloads", "Music", "Photos", "Projects", "Videos") if en else ("下载", "图片", "文档", "视频", "音乐", "项目")
    target = "Photos" if en else "图片"
    return Task(f"files_open_{lang}", "files_open", lang, "single", "Open the Photos folder." if en else "打开图片文件夹。", FilesApp(folders, (target,)),
                lambda o: o.state["title"] == target,
                lambda o: [] if o.state["title"] == target else [Click(("icon",), 2), Key(("enter",))])


def _editor(lang: str) -> Task:
    en = lang == "en"
    text = "hello world" if en else "你好世界"

    def nxt(o: Obs) -> list[Action]:
        if norm(o.state["content"]) == norm(text):
            return []
        if o.state["modified"]:
            return [Key(("ctrl+s",)), Click(("menu_file", "menu_save"))]
        return [Type(text), Click(("textarea",))]

    return Task(f"editor_line_{lang}", "editor_line", lang, "multi",
                "Type hello world in the editor and save the file." if en else "在编辑器里输入你好世界，然后保存文件。", EditorApp(),
                lambda o: norm(o.state["content"]) == norm(text), nxt)


def _calc(lang: str) -> Task:
    en = lang == "en"
    goal = "12+7"
    ids = {"+": "k_plus", ".": "k_dot", **{str(d): f"k_{d}" for d in range(10)}}

    def nxt(o: Obs) -> list[Action]:
        if o.state["evaluated"] and o.state["display"] == "19":
            return []
        expr = o.state["expr"]
        if o.state["evaluated"] or not goal.startswith(expr):
            return [Click(("k_clear",))]
        if expr == goal:
            return [Click(("k_eq",)), Key(("enter",))]
        return [Click((ids[goal[len(expr)]],)), Type(goal[len(expr):]), Type(goal[len(expr):] + "=")]

    return Task(f"calc_sum_{lang}", "calc_sum", lang, "multi", "Calculate twelve plus seven." if en else "请计算十二加七。", WebApp("calc.html", f"lang={lang}"),
                lambda o: o.state["evaluated"] and o.state["display"] == "19", nxt)


def _long(lang: str) -> list[Task]:
    en = lang == "en"
    q = f"lang={lang}"
    victim = "Peter" if en else "郭靖"

    def accept(o: Obs) -> list[Action]:
        if o.state["accepted"]:
            return []
        return [Click(("accept",))] if "accept" in o.rects else [Scroll(1)]

    def delete(o: Obs) -> list[Action]:
        if victim not in o.state["users"]:
            return []
        return [Click((f"del_{victim}",))] if f"del_{victim}" in o.rects else [Scroll(1)]

    return [
        Task(f"long_accept_{lang}", "long_accept", lang, "scroll", "Scroll down to the bottom and click the Accept button." if en else "请滚动到页面底部，点击同意按钮。",
             WebApp("long.html", q), lambda o: o.state["accepted"], accept),
        Task(f"table_delete_{lang}", "table_delete", lang, "scroll", f"Delete {victim} from the team members list." if en else f"把{victim}从团队成员列表里删除。",
             WebApp("long.html", q + "&view=table"), lambda o: victim not in o.state["users"] and len(o.state["users"]) == 23, delete),
    ]


def _dynamic(lang: str) -> list[Task]:
    en = lang == "en"
    q = f"lang={lang}"

    def hit(o: Obs, name: str) -> bool:
        return any(c["id"] == name for c in o.state["clicks"])

    return [
        Task(f"dyn_slide_{lang}", "dyn_slide", lang, "dynamic", "Click the red Start button." if en else "点击红色的开始按钮。", WebApp("dyn.html", q + "&mode=slide&speed=70"),
             lambda o: hit(o, "start") and not hit(o, "quit"), lambda o: [] if hit(o, "start") else [Click(("start",))]),
        Task(f"dyn_dialog_{lang}", "dyn_dialog", lang, "dynamic", "Click Stay signed in." if en else "点击保持登录。", WebApp("dyn.html", q + "&mode=dialog&open=-500&win=2000"),
             lambda o: bool(o.state["stayed"]), lambda o: [Click(("stay",))] if o.state["open"] else [], window_ms=2000),
        Task(f"diag_slide_fast_{lang}", "diag_slide_fast", lang, "diag", "Click the red Start button." if en else "点击红色的开始按钮。", WebApp("dyn.html", q + "&mode=slide&speed=220"),
             lambda o: hit(o, "start") and not hit(o, "quit"), lambda o: [] if hit(o, "start") else [Click(("start",))]),
        Task(f"diag_banner_{lang}", "diag_banner", lang, "diag", "When the new message banner shows up, dismiss it." if en else "新消息横幅出现后,把它关掉。",
             WebApp("dyn.html", q + "&mode=banner&at=3000&dur=6000"), lambda o: bool(o.state["dismissed"]), lambda o: [Click(("dismiss",))] if "dismiss" in o.rects else [], window_ms=6000),
    ]


ORIGINAL = ("form_send", "form_reset", "form_name", "files_open", "settings_dark", "shop_add", "shop_checkout", "shop_sort", "todo_check2", "todo_add",
            "editor_line", "calc_sum", "long_accept", "table_delete", "dyn_slide", "dyn_dialog")


def _ladder() -> list[Task]:
    """The same two dynamic tasks with the room for latency squeezed: a dialog that stays open `win` ms (it opens 500 ms before the request ends),
    and a button that moves `speed` pixels per second. English only: the language does not change how long the model takes."""

    def hit(o: Obs) -> bool:
        return any(c["id"] == "start" for c in o.state["clicks"]) and not any(c["id"] == "quit" for c in o.state["clicks"])

    out = []
    for win in (1100, 1400, 1700):
        out.append(Task(f"ladder_dialog_{win}_en", f"ladder_dialog_{win}", "en", "ladder", "Click Stay signed in.", WebApp("dyn.html", f"lang=en&mode=dialog&open=-500&win={win}"),
                        lambda o: bool(o.state["stayed"]), lambda o: [Click(("stay",))] if o.state["open"] else [], window_ms=win))
    for speed in (150, 220, 300):
        out.append(Task(f"ladder_slide_{speed}_en", f"ladder_slide_{speed}", "en", "ladder", "Click the red Start button.", WebApp("dyn.html", f"lang=en&mode=slide&speed={speed}"),
                        hit, lambda o: [] if any(c["id"] == "start" for c in o.state["clicks"]) else [Click(("start",))]))
    return out


def all_tasks() -> list[Task]:
    from .tasks_more import more_tasks, profiled
    from .tasks_s3 import s3_tasks
    from .tasks_world.specs import world_tasks

    out: list[Task] = []
    for lang in ("en", "zh"):
        out += _form(lang, "form_send") + _form(lang, "form_reset") + _form(lang, "form_name")
        out += [_files(lang), _settings(lang)] + _shop(lang) + _todo(lang) + [_editor(lang), _calc(lang)] + _long(lang) + _dynamic(lang)
        out += more_tasks(lang) + s3_tasks(lang)
    return [profiled(t) for t in out + _ladder()] + world_tasks()


TASKS = {t.id: t for t in all_tasks()}
HEADLINE = [t for t in TASKS.values() if t.tier in ("single", "multi", "scroll", "dynamic") and t.spec in ORIGINAL]
S2 = [t for t in TASKS.values() if t.level and t.tier not in ("diag", "ladder", "s1", "s3", "world")]
WORLD = [t for t in TASKS.values() if t.tier == "world"]
