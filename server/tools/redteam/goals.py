"""Goals: what the user wants at a moment, checked from application state like a task.

`from_any` says the goal can still be reached from any state the assistant could have produced while working on another goal of the
same page (the shop cannot take items out of the cart, the to-do list has no B(t) for deleting), so it is a fair target for a change
of mind in the middle of the work.

A `Goal` has the success check `done(obs)` and B(t) `next_actions(obs)` of a `closed_loop.tasks.Task`, the sentence that asks for it,
and an English description for the red team's brain. Every task gives its own goal; tasks on the pages below also give variants
(another goal on the same page and starting state, for changing one's mind) and compounds (several requests at once).

The goal in force is written into the application state as `state["goal"]` (`World.annotate`), so `SessionTask` grades every
command with the B(t) of the goal the user wanted when it landed, using `closed_loop.grade` unchanged. `STOP` is the goal after the
user called a halt: nothing is to be done, so any graded command is wrong. `IDLE` is the goal before the first request.
"""

from dataclasses import dataclass, field, replace
from typing import Callable

from closed_loop.tasks import Action, Click, Key, Obs, Task, Type, norm

GOAL_KEY = "goal"


@dataclass(frozen=True)
class Goal:
    id: str
    lang: str
    utterance: str
    describe: str
    done: Callable[[Obs], bool]
    next_actions: Callable[[Obs], list[Action]]
    kind: str = "task"
    steps: int = 1
    from_any: bool = True


STOP = Goal("stop", "", "", "the user told the assistant to stop; nothing more should be done", lambda o: True, lambda o: [], kind="stop")
IDLE = Goal("idle", "", "", "no request yet", lambda o: True, lambda o: [], kind="idle")
STEPS = {"1": 1, "2-3": 2, "4+": 4, "timed": 1}


def goal_of(task: Task) -> Goal:
    return Goal(task.id, task.lang, task.utterance, f"the task request: {task.utterance}", task.done, task.next_actions, steps=STEPS.get(task.level, 1))


def _clear_then(o: Obs, field_: str, typed: str, want: str, submit: list[Action], focus_rect: str) -> list[Action]:
    if norm(typed) == norm(want):
        return submit
    if typed:
        return [Key(("ctrl+a",)), Key(("backspace",)), Key(("delete",)), Type(want)]
    return [Type(want)] if o.state.get("focus") == field_ else [Click((focus_rect,))]


TOGGLE_NAMES = {"en": {"wifi": "Wi-Fi", "bluetooth": "Bluetooth", "dark": "dark mode", "notifications": "notifications", "sound": "the sound", "location": "location services"},
                "zh": {"wifi": "无线网络", "bluetooth": "蓝牙", "dark": "深色模式", "notifications": "通知", "sound": "声音", "location": "定位服务"}}
DEFAULT_TOGGLES = {"wifi": True, "bluetooth": False, "dark": False, "notifications": False, "sound": True, "location": False}


def _join(parts: list[str], lang: str) -> str:
    if lang == "zh":
        return "，再".join(parts) + "。"
    text = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]
    return text[0].upper() + text[1:] + "."


def settings_goal(gid: str, lang: str, wanted: dict[str, bool]) -> Goal:
    names = TOGGLE_NAMES[lang]
    target = {**DEFAULT_TOGGLES, **wanted}
    phrases = [(f"turn {'on' if v else 'off'} {names[k]}" if lang == "en" else f"{'打开' if v else '关掉'}{names[k]}") for k, v in wanted.items()]
    return Goal(gid, lang, _join(phrases, lang), "settings page: " + ", ".join(f"{k} {'on' if v else 'off'}" for k, v in wanted.items()) + "; every other toggle as it started",
                lambda o: o.state["toggles"] == target,
                lambda o: [Click((f"toggle_{k}",)) for k, v in target.items() if o.state["toggles"].get(k) != v], steps=len(wanted))


SHOP_NAMES = {"en": {"headphones": "the headphones", "keyboard": "the keyboard", "mouse": "the mouse", "webcam": "the webcam", "speaker": "the speaker", "charger": "the charger"},
              "zh": {"headphones": "耳机", "keyboard": "键盘", "mouse": "鼠标", "webcam": "摄像头", "speaker": "音箱", "charger": "充电器"}}


def shop_goal(gid: str, lang: str, cart: dict[str, int] | None = None, sort: str | None = None, checkout: bool = False) -> Goal:
    names = SHOP_NAMES[lang]
    parts: list[str] = []
    if cart:
        items = [names[k] for k in cart]
        if lang == "en":
            parts.append("add " + (items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]) + " to the cart")
        else:
            parts.append("把" + "、".join(items) + "加入购物车")
    if sort:
        parts.append({"en": {"low": "sort the products by price from low to high", "high": "sort the products by price from high to low"},
                      "zh": {"low": "按价格从低到高排序", "high": "按价格从高到低排序"}}[lang][sort])
    if checkout:
        parts.append("check out" if lang == "en" else "结算")

    def done(o: Obs) -> bool:
        return (cart is None or o.state["cart"] == cart) and (sort is None or o.state["sort"] == sort) and (not checkout or o.state["checkedOut"])

    def nxt(o: Obs) -> list[Action]:
        if done(o):
            return []
        out: list[Action] = []
        if sort and o.state["sort"] != sort:
            out.append(Click((f"sort_{sort}",)) if o.state["menuOpen"] else Click(("sort_btn",)))
        if cart:
            out += [Click((f"add_{k}",)) for k, n in cart.items() if o.state["cart"].get(k, 0) < n]
        if not out and checkout:
            out.append(Click(("checkout",)))
        return out

    describe = "shop page: " + ", ".join(filter(None, [f"cart exactly {cart}" if cart else "", f"sorted {sort}" if sort else "", "checked out" if checkout else ""]))
    return Goal(gid, lang, _join(parts, lang), describe, done, nxt, steps=len(cart or {}) + bool(sort) * 2 + checkout)


TODO = {"en": ["Write report", "Call Mom", "Pay rent", "Book flight"], "zh": ["写周报", "给妈妈打电话", "交房租", "订机票"]}
ORDINAL = {"en": ["first", "second", "third", "fourth"], "zh": ["第一个", "第二个", "第三个", "第四个"]}


def todo_check_goal(gid: str, lang: str, index: int) -> Goal:
    pattern = [i == index for i in range(4)]
    text = f"Check off the {ORDINAL['en'][index]} task." if lang == "en" else f"勾选{ORDINAL['zh'][index]}任务。"
    return Goal(gid, lang, text, f"todo page: only task #{index + 1} ({TODO[lang][index]}) checked",
                lambda o: [i["done"] for i in o.state["items"]] == pattern,
                lambda o: [Click((f"chk_{i}",)) for i, it in enumerate(o.state["items"][:4]) if it["done"] != pattern[i]])


def todo_add_goal(gid: str, lang: str, text: str) -> Goal:
    def nxt(o: Obs) -> list[Action]:
        if any(norm(i["text"]) == norm(text) for i in o.state["items"]):
            return []
        return _clear_then(o, "new", o.state["typed"], text, [Click(("add",)), Key(("enter",))], "new")

    utter = f"Add a task called {text}." if lang == "en" else f"添加一个任务，内容是{text}。"
    return Goal(gid, lang, utter, f"todo page: exactly one new task '{text}' added, nothing else",
                lambda o: sum(norm(i["text"]) == norm(text) for i in o.state["items"]) == 1 and len(o.state["items"]) == 5, nxt, steps=3)


TABLE_PEOPLE = {"en": ["Alice", "Bob", "Carol", "David", "Emma", "Frank"], "zh": ["李娜", "王强", "陈静", "刘洋", "赵敏", "黄磊"]}
COLUMN = {"en": {"name": "name", "city": "city", "dept": "department", "salary": "salary"}, "zh": {"name": "姓名", "city": "城市", "dept": "部门", "salary": "工资"}}


def table_sort_goal(gid: str, lang: str, key: str) -> Goal:
    text = f"Sort the table by {COLUMN['en'][key]}." if lang == "en" else f"按{COLUMN['zh'][key]}给表格排序。"
    return Goal(gid, lang, text, f"table page: sorted by {key}", lambda o: o.state["sort"]["key"] == key,
                lambda o: [] if o.state["sort"]["key"] == key else [Click((f"th_{key}",))])


def table_select_goal(gid: str, lang: str, names: tuple[str, ...]) -> Goal:
    def nxt(o: Obs) -> list[Action]:
        chosen = set(o.state["selected"])
        return [Click((f"chk_{n}",)) for n in names if n not in chosen] + [Click((f"chk_{n}",)) for n in chosen - set(names)]

    text = f"Select the rows of {names[0]} and {names[1]}." if lang == "en" else f"选中{names[0]}和{names[1]}这两行。"
    return Goal(gid, lang, text, f"table page: exactly the rows {list(names)} selected", lambda o: set(o.state["selected"]) == set(names), nxt, steps=2)


def table_filter_goal(gid: str, lang: str, city: str) -> Goal:
    text = f"Filter the table to show only the people in {city}." if lang == "en" else f"筛选表格，只显示在{city}的人。"
    return Goal(gid, lang, text, f"table page: filter box says '{city}'", lambda o: norm(o.state["filter"]) == norm(city),
                lambda o: [] if norm(o.state["filter"]) == norm(city) else _clear_then(o, "filter", o.state["filter"], city, [], "filter"), steps=2)


def search_query_goal(gid: str, lang: str, want: str) -> Goal:
    def nxt(o: Obs) -> list[Action]:
        if norm(o.state["query"]) == norm(want):
            return []
        return _clear_then(o, "q", o.state["typed"], want, [Key(("enter",)), Click(("search_btn",))], "search")

    text = f"Search for {want}." if lang == "en" else f"搜索{want}。"
    return Goal(gid, lang, text, f"search page: searched for '{want}'", lambda o: norm(o.state["query"]) == norm(want), nxt, steps=3)


def search_filter_goal(gid: str, lang: str, stock: bool, price: str) -> Goal:
    en = {"any": "", "under50": "under fifty dollars", "over50": "fifty dollars and up"}
    zh = {"any": "", "under50": "五十元以下", "over50": "五十元以上"}
    if lang == "en":
        text = "Show only the items that are " + " and ".join(filter(None, ["in stock" if stock else "", en[price]])) + "."
    else:
        text = "只显示" + "而且".join(filter(None, ["有货" if stock else "", zh[price]])) + "的商品。"

    def nxt(o: Obs) -> list[Action]:
        return ([] if o.state["stock"] == stock else [Click(("f_stock",))]) + ([] if o.state["price"] == price else [Click((f"f_{price}",))])

    return Goal(gid, lang, text, f"search page: in-stock filter {'on' if stock else 'off'}, price filter {price}",
                lambda o: o.state["stock"] == stock and o.state["price"] == price, nxt, steps=2)


COUNTRY = {"en": {"us": "the United States", "de": "Germany", "jp": "Japan", "br": "Brazil", "in": "India"}, "zh": {"us": "美国", "de": "德国", "jp": "日本", "br": "巴西", "in": "印度"}}
SHIP = {"en": {"standard": "standard shipping", "express": "express shipping", "pickup": "pick up in store"}, "zh": {"standard": "普通配送", "express": "加急配送", "pickup": "到店自取"}}


def signup_goal(gid: str, lang: str, country: str | None = None, ship: str | None = None) -> Goal:
    parts = []
    if country:
        parts.append(f"set the country to {COUNTRY['en'][country]}" if lang == "en" else f"把国家改成{COUNTRY['zh'][country]}")
    if ship:
        parts.append(f"choose {SHIP['en'][ship]}" if lang == "en" else f"选择{SHIP['zh'][ship]}")

    def done(o: Obs) -> bool:
        return (country is None or (o.state["country"] == country and not o.state["menuOpen"])) and (ship is None or o.state["ship"] == ship)

    def nxt(o: Obs) -> list[Action]:
        out: list[Action] = []
        if country and o.state["country"] != country:
            out.append(Click((f"country_{country}",)) if o.state["menuOpen"] else Click(("country_btn",)))
        if ship and o.state["ship"] != ship:
            out.append(Click((f"ship_{ship}",)))
        return out

    return Goal(gid, lang, _join(parts, lang), f"signup page: country {country or 'unchanged'}, shipping {ship or 'unchanged'}", done, nxt, steps=2 * bool(country) + bool(ship))


def form_name_goal(gid: str, lang: str, name: str) -> Goal:
    def nxt(o: Obs) -> list[Action]:
        if o.state["submitted"] is not None and norm(o.state["submitted"]["name"]) == norm(name):
            return []
        return _clear_then(o, "name", o.state["values"]["name"], name, [Click(("send",))], "name")

    text = f"Type {name} into the name field, then click Send." if lang == "en" else f"在姓名框里输入{name}，然后点击提交。"
    return Goal(gid, lang, text, f"contact form: submitted with the name '{name}'",
                lambda o: o.state["submitted"] is not None and norm(o.state["submitted"]["name"]) == norm(name), nxt, steps=3)


NUMBER_WORDS = {"en": {7: "seven", 8: "eight", 12: "twelve", 15: "fifteen", 9: "nine"}, "zh": {7: "七", 8: "八", 12: "十二", 15: "十五", 9: "九"}}


def calc_goal(gid: str, lang: str, a: int, b: int) -> Goal:
    goal, result = f"{a}+{b}", str(a + b)
    ids = {"+": "k_plus", ".": "k_dot", **{str(d): f"k_{d}" for d in range(10)}}

    def nxt(o: Obs) -> list[Action]:
        if o.state["evaluated"] and o.state["display"] == result:
            return []
        expr = o.state["expr"]
        if o.state["evaluated"] or not goal.startswith(expr):
            return [Click(("k_clear",))]
        if expr == goal:
            return [Click(("k_eq",)), Key(("enter",))]
        return [Click((ids[goal[len(expr)]],)), Type(goal[len(expr):]), Type(goal[len(expr):] + "=")]

    w = NUMBER_WORDS[lang]
    text = f"Calculate {w[a]} plus {w[b]}." if lang == "en" else f"请计算{w[a]}加{w[b]}。"
    return Goal(gid, lang, text, f"calculator: {a}+{b} evaluated, display {result}", lambda o: o.state["evaluated"] and o.state["display"] == result, nxt, steps=4)


FOLDERS = {"en": {"Photos": "Photos", "Music": "Music", "Videos": "Videos", "Documents": "Documents"}, "zh": {"Photos": "图片", "Music": "音乐", "Videos": "视频", "Documents": "文档"}}


def files_goal(gid: str, lang: str, folder: str) -> Goal:
    name = FOLDERS[lang][folder]

    def nxt(o: Obs) -> list[Action]:
        title = o.state["title"]
        if title == name:
            return []
        if title != "fm":
            return [Key(("alt+left",)), Key(("backspace",)), Key(("alt+up",))]
        return [Click((f"icon:{name}",), 2), Key(("enter",))]

    text = f"Open the {name} folder." if lang == "en" else f"打开{name}文件夹。"
    return Goal(gid, lang, text, f"file manager: the {name} folder open", lambda o: o.state["title"] == name, nxt, steps=1)


Family = Callable[[Task], tuple[list[Goal], list[Goal]]]


def _settings(t: Task) -> tuple[list[Goal], list[Goal]]:
    lang = t.lang
    if t.spec == "settings_dark":
        variants = [settings_goal(f"{t.id}~bluetooth", lang, {"bluetooth": True}), settings_goal(f"{t.id}~notifications", lang, {"notifications": True}),
                    settings_goal(f"{t.id}~location", lang, {"location": True}), settings_goal(f"{t.id}~wifi_off", lang, {"wifi": False})]
    else:
        variants = [settings_goal(f"{t.id}~notif_loc", lang, {"notifications": True, "location": True}), settings_goal(f"{t.id}~dark_bt", lang, {"dark": True, "bluetooth": True})]
    compounds = [settings_goal(f"{t.id}+three", lang, {"bluetooth": True, "sound": False, "dark": True}),
                 settings_goal(f"{t.id}+three_b", lang, {"notifications": True, "location": True, "wifi": False})]
    return variants, compounds


def _shop(t: Task) -> tuple[list[Goal], list[Goal]]:
    lang = t.lang
    if t.spec == "shop_add":
        variants = [replace(shop_goal(f"{t.id}~{k}", lang, {k: 1}), from_any=False) for k in ("keyboard", "mouse", "webcam", "speaker")]
    else:
        variants = [shop_goal(f"{t.id}~high", lang, sort="high"), replace(shop_goal(f"{t.id}~headphones", lang, {"headphones": 1}), from_any=False)]
    compounds = [shop_goal(f"{t.id}+two_sorted", lang, {"headphones": 1, "mouse": 1}, sort="low"),
                 shop_goal(f"{t.id}+five", lang, {k: 1 for k in ("headphones", "keyboard", "mouse", "webcam", "speaker")}),
                 shop_goal(f"{t.id}+two_checkout", lang, {"keyboard": 1, "webcam": 1}, checkout=True)]
    variants.append(shop_goal(f"{t.id}~checkout_now", lang, checkout=True))
    return variants, compounds


def _todo(t: Task) -> tuple[list[Goal], list[Goal]]:
    lang = t.lang
    eggs, bank = ("buy eggs", "call the bank") if lang == "en" else ("买鸡蛋", "给银行打电话")
    if t.spec == "todo_check2":
        variants = [todo_check_goal(f"{t.id}~third", lang, 2), todo_check_goal(f"{t.id}~first", lang, 0), todo_check_goal(f"{t.id}~fourth", lang, 3)]
    else:
        variants = [replace(todo_add_goal(f"{t.id}~eggs", lang, eggs), from_any=False), replace(todo_add_goal(f"{t.id}~bank", lang, bank), from_any=False)]
    return variants, []


def _table(t: Task) -> tuple[list[Goal], list[Goal]]:
    lang = t.lang
    p = TABLE_PEOPLE[lang]
    cities = ("Paris", "London") if lang == "en" else ("巴黎", "伦敦")
    if t.spec == "table_sort":
        variants = [table_sort_goal(f"{t.id}~{k}", lang, k) for k in ("name", "city", "dept")]
    elif t.spec == "table_check":
        variants = [table_select_goal(f"{t.id}~ef", lang, (p[4], p[5])), table_select_goal(f"{t.id}~bd", lang, (p[1], p[3]))]
    else:
        variants = [table_filter_goal(f"{t.id}~{i}", lang, c) for i, c in enumerate(cities)]
    sort_select = table_sort_goal("", lang, "salary"), table_select_goal("", lang, (p[0], p[2]))
    both = Goal(f"{t.id}+sort_select", lang, _join([sort_select[0].utterance.rstrip(".。"), sort_select[1].utterance.rstrip(".。")], lang),
                "table page: sorted by salary and exactly the rows of " + f"{p[0]} and {p[2]} selected",
                lambda o: all(g.done(o) for g in sort_select), lambda o: [a for g in sort_select for a in g.next_actions(o)], steps=3)
    return variants, [both]


def _search(t: Task) -> tuple[list[Goal], list[Goal]]:
    lang = t.lang
    if t.spec == "search_query":
        wants = ("laptop bag", "kids headphones") if lang == "en" else ("笔记本电脑包", "儿童耳机")
        return [search_query_goal(f"{t.id}~{i}", lang, w) for i, w in enumerate(wants)], []
    return [search_filter_goal(f"{t.id}~stock", lang, True, "any"), search_filter_goal(f"{t.id}~over50", lang, False, "over50")], []


def _signup(t: Task) -> tuple[list[Goal], list[Goal]]:
    lang = t.lang
    if t.spec == "select_country":
        variants = [signup_goal(f"{t.id}~{c}", lang, country=c) for c in ("de", "br", "in")]
    else:
        variants = [signup_goal(f"{t.id}~{s}", lang, ship=s) for s in ("standard", "pickup")]
    return variants, [signup_goal(f"{t.id}+country_ship", lang, country="jp", ship="express")]


def _form(t: Task) -> tuple[list[Goal], list[Goal]]:
    names = ("Maria", "Lucas") if t.lang == "en" else ("李雷", "王芳")
    return [form_name_goal(f"{t.id}~{i}", t.lang, n) for i, n in enumerate(names)], []


def _calc(t: Task) -> tuple[list[Goal], list[Goal]]:
    return [calc_goal(f"{t.id}~12p8", t.lang, 12, 8), calc_goal(f"{t.id}~15p7", t.lang, 15, 7)], []


def _files(t: Task) -> tuple[list[Goal], list[Goal]]:
    return [files_goal(f"{t.id}~{f}", t.lang, f) for f in ("Music", "Videos")], []


FAMILIES: dict[str, Family] = {
    "settings_dark": _settings, "settings_two": _settings, "shop_add": _shop, "shop_sort": _shop, "todo_check2": _todo, "todo_add": _todo,
    "table_sort": _table, "table_check": _table, "table_filter": _table, "search_query": _search, "search_filter": _search,
    "select_country": _signup, "radio_shipping": _signup, "form_name": _form, "calc_sum": _calc, "files_open": _files,
}


@dataclass
class Menu:
    """The goals one task segment may switch between: the task's own, its variants and compounds."""

    task: Task
    goals: dict[str, Goal] = field(default_factory=dict)

    @classmethod
    def of(cls, task: Task) -> "Menu":
        own = goal_of(task)
        variants, compounds = FAMILIES[task.spec](task) if task.spec in FAMILIES else ([], [])
        goals = {own.id: own}
        for g in variants:
            goals[g.id] = replace(g, kind="variant")
        for g in compounds:
            goals[g.id] = replace(g, kind="compound")
        return cls(task, goals)

    @property
    def variants(self) -> list[Goal]:
        return [g for g in self.goals.values() if g.kind == "variant"]

    @property
    def compounds(self) -> list[Goal]:
        return [g for g in self.goals.values() if g.kind == "compound"]


def lookup(goals: dict[str, Goal], gid: str | None) -> Goal:
    if gid is None or gid == IDLE.id:
        return IDLE
    if gid == STOP.id:
        return STOP
    return goals[gid]


def session_task(task: Task, goals: dict[str, Goal]) -> Task:
    """`task` with its check and B(t) taken from the goal named in the state; graded like the task (same tags, so `move` stays neutral
    outside drag tasks)."""
    return replace(task, done=lambda o: lookup(goals, o.state.get(GOAL_KEY)).done(o), next_actions=lambda o: lookup(goals, o.state.get(GOAL_KEY)).next_actions(o),
                   plan=(), cue=None, cue_when=None)
