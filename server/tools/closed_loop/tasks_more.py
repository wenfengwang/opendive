"""The S2 suite beyond the original 16 task types, the difficulty level and coverage tags of every task, and the S1 and S3 tasks.

Every task has an English and a Chinese version; the pages show the matching language. Checkers read the page's or the
application's own state.
"""

from dataclasses import replace

from .tasks import Click, Drag, EditorApp, FilesApp, Key, MoveTo, Obs, Release, Scroll, Task, Type, WebApp, norm

PROFILE: dict[str, tuple[str, tuple[str, ...]]] = {
    "form_send": ("1", ("form",)),
    "form_reset": ("1", ("form",)),
    "form_name": ("2-3", ("form", "click_type")),
    "files_open": ("1", ("files",)),
    "settings_dark": ("1", ("settings",)),
    "shop_add": ("1", ("list",)),
    "shop_checkout": ("1", ("list",)),
    "shop_sort": ("2-3", ("list", "menu")),
    "todo_check2": ("1", ("list",)),
    "todo_add": ("2-3", ("list", "click_type")),
    "editor_line": ("2-3", ("editor", "click_type")),
    "calc_sum": ("4+", ("form",)),
    "long_accept": ("4+", ("scroll",)),
    "table_delete": ("2-3", ("table", "scroll")),
    "dyn_slide": ("timed", ("timed",)),
    "dyn_dialog": ("timed", ("timed", "dialog")),
    "signup_form": ("4+", ("form", "click_type")),
    "select_country": ("2-3", ("form", "menu")),
    "radio_shipping": ("1", ("form",)),
    "wizard_finish": ("4+", ("form", "click_type", "dialog")),
    "table_sort": ("1", ("table",)),
    "table_filter": ("2-3", ("table", "search", "click_type")),
    "table_check": ("2-3", ("table",)),
    "table_bulk_delete": ("4+", ("table", "dialog")),
    "search_query": ("2-3", ("search", "click_type")),
    "search_filter": ("2-3", ("search",)),
    "search_open": ("4+", ("search", "click_type")),
    "dialog_confirm": ("2-3", ("dialog", "files")),
    "dialog_cookie": ("2-3", ("dialog",)),
    "dialog_keep": ("1", ("dialog", "read")),
    "toast_undo": ("timed", ("timed", "dialog")),
    "wait_enable": ("timed", ("timed", "read")),
    "settings_two": ("2-3", ("settings",)),
    "settings_volume": ("2-3", ("settings", "drag")),
    "drag_card": ("2-3", ("drag",)),
    "scroll_find": ("4+", ("scroll", "read")),
    "scroll_up": ("4+", ("scroll",)),
    "read_code": ("2-3", ("read", "click_type")),
    "read_delayed": ("1", ("read", "list")),
    "read_reply": ("2-3", ("read", "list")),
    "editor_append": ("4+", ("editor", "click_type")),
    "editor_clear": ("2-3", ("editor",)),
    "files_nested": ("2-3", ("files",)),
    "files_rename": ("4+", ("files", "click_type", "dialog")),
    "files_newfolder": ("2-3", ("files", "click_type", "dialog")),
}


def profiled(task: Task) -> Task:
    level, tags = PROFILE.get(task.spec, ("", ()))
    return replace(task, level=level, tags=tags) if level else task


def _field(o: Obs, field: str, value: str) -> list:
    """Click-then-type for one empty text field: click it unless it has the focus, then type."""
    if o.state[field]:
        return []
    return [Type(value)] if o.state["focus"] == field else [Click((field,))]


def _signup(lang: str) -> list[Task]:
    en = lang == "en"
    q = f"lang={lang}"
    name, city = ("Maria", "Boston") if en else ("王芳", "上海")

    def signup(o: Obs) -> list:
        if o.state["created"] is not None:
            return []
        v = o.state["values"]
        out: list = []
        for field, want in (("name", name), ("city", city)):
            if not v[field]:
                out += [Type(want)] if o.state["focus"] == field else [Click((field,))]
        if not o.state["agree"]:
            out.append(Click(("agree",)))
        if not out and norm(v["name"]) == norm(name) and norm(v["city"]) == norm(city):
            out.append(Click(("create",)))
        return out

    def country(o: Obs) -> list:
        if o.state["country"] == "jp":
            return []
        return [Click(("country_jp",))] if o.state["menuOpen"] else [Click(("country_btn",))]

    created = lambda o: o.state["created"] is not None and norm(o.state["created"]["name"]) == norm(name) and norm(o.state["created"]["city"]) == norm(city) and o.state["created"]["agree"]
    return [
        Task(f"signup_form_{lang}", "signup_form", lang, "multi",
             "Sign up with the name Maria and the city Boston, accept the terms and create the account." if en else "姓名填王芳，城市填上海，勾选同意条款，然后创建账户。",
             WebApp("signup.html", q), lambda o: created(o) and o.state["creates"] == 1, signup),
        Task(f"select_country_{lang}", "select_country", lang, "multi", "Set the country to Japan." if en else "把国家改成日本。", WebApp("signup.html", q),
             lambda o: o.state["country"] == "jp" and not o.state["menuOpen"], country),
        Task(f"radio_shipping_{lang}", "radio_shipping", lang, "single", "Choose express shipping." if en else "选择加急配送。", WebApp("signup.html", q),
             lambda o: o.state["ship"] == "express", lambda o: [] if o.state["ship"] == "express" else [Click(("ship_express",))]),
    ]


def _wizard(lang: str) -> Task:
    en = lang == "en"
    name = "Apollo" if en else "阿波罗"

    def nxt(o: Obs) -> list:
        step = o.state["step"]
        if step == 1:
            return [Click(("next1",))]
        if step == 2:
            if norm(o.state["workspace"]) == norm(name):
                return [Click(("next2",))]
            if o.state["workspace"]:
                return []
            return [Type(name)] if o.state["focus"] == "ws" else [Click(("wsname",))]
        if step == 3:
            return [Click(("finish",))]
        return []

    return Task(f"wizard_finish_{lang}", "wizard_finish", lang, "multi",
                "Set up a workspace called Apollo and finish the setup wizard." if en else "创建一个名叫阿波罗的工作区，并完成设置向导。", WebApp("wizard.html", f"lang={lang}"),
                lambda o: o.state["finished"] and norm(o.state["workspace"]) == norm(name), nxt)


def _table(lang: str) -> list[Task]:
    en = lang == "en"
    q = f"lang={lang}"
    city = "Berlin" if en else "柏林"
    pick = ("Alice", "Carol") if en else ("李娜", "陈静")
    gone = ("Bob", "David") if en else ("王强", "刘洋")

    def select(o: Obs, names: tuple[str, ...]) -> list:
        chosen = set(o.state["selected"])
        return [Click((f"chk_{n}",)) for n in names if n not in chosen] + [Click((f"chk_{n}",)) for n in chosen - set(names)]

    def bulk(o: Obs) -> list:
        if not set(gone) & set(o.state["people"]):
            return []
        if o.state["dialog"]:
            return [Click(("dlg_ok",))] if set(o.state["selected"]) == set(gone) else [Click(("dlg_cancel",))]
        return select(o, gone) or [Click(("delete_sel",))]

    return [
        Task(f"table_sort_{lang}", "table_sort", lang, "single", "Sort the table by salary." if en else "按工资给表格排序。", WebApp("table.html", q),
             lambda o: o.state["sort"]["key"] == "salary", lambda o: [] if o.state["sort"]["key"] == "salary" else [Click(("th_salary",))]),
        Task(f"table_filter_{lang}", "table_filter", lang, "multi", "Filter the table to show only the people in Berlin." if en else "筛选表格，只显示在柏林的人。", WebApp("table.html", q),
             lambda o: norm(o.state["filter"]) == norm(city), lambda o: _field(o, "filter", city)),
        Task(f"table_check_{lang}", "table_check", lang, "multi", f"Select the rows of {pick[0]} and {pick[1]}." if en else f"选中{pick[0]}和{pick[1]}这两行。", WebApp("table.html", q),
             lambda o: set(o.state["selected"]) == set(pick), lambda o: select(o, pick)),
        Task(f"table_bulk_delete_{lang}", "table_bulk_delete", lang, "multi", f"Select {gone[0]} and {gone[1]} and delete them." if en else f"选中{gone[0]}和{gone[1]}，把他们删除。", WebApp("table.html", q),
             lambda o: not set(gone) & set(o.state["people"]) and len(o.state["people"]) == 10, bulk),
    ]


def _search(lang: str) -> list[Task]:
    en = lang == "en"
    q = f"lang={lang}"
    mouse, laptop = ("wireless mouse", "laptop") if en else ("无线鼠标", "笔记本电脑")

    def search(o: Obs, want: str) -> list:
        if norm(o.state["query"]) == norm(want):
            return []
        typed = o.state["typed"]
        if norm(typed) == norm(want):
            return [Key(("enter",)), Click(("search_btn",))]
        if typed:
            return []
        return [Type(want)] if o.state["focus"] == "q" else [Click(("search",))]

    def open_second(o: Obs) -> list:
        if o.state["opened"] == "laptop_g":
            return []
        if norm(o.state["query"]) == norm(laptop):
            return [Click(("res_1",))]
        return search(o, laptop)

    def filters(o: Obs) -> list:
        return ([] if o.state["stock"] else [Click(("f_stock",))]) + ([] if o.state["price"] == "under50" else [Click(("f_under50",))])

    return [
        Task(f"search_query_{lang}", "search_query", lang, "multi", "Search for wireless mouse." if en else "搜索无线鼠标。", WebApp("search.html", q),
             lambda o: norm(o.state["query"]) == norm(mouse), lambda o: search(o, mouse)),
        Task(f"search_filter_{lang}", "search_filter", lang, "multi", "Show only the items that are in stock and under fifty dollars." if en else "只显示有货而且五十元以下的商品。",
             WebApp("search.html", q + "&q=headphones"), lambda o: o.state["stock"] and o.state["price"] == "under50", filters),
        Task(f"search_open_{lang}", "search_open", lang, "multi", "Search for laptop and open the second result." if en else "搜索笔记本电脑，然后打开第二个结果。", WebApp("search.html", q),
             lambda o: o.state["opened"] == "laptop_g", open_second),
    ]


def _dialogs(lang: str) -> list[Task]:
    en = lang == "en"
    q = f"lang={lang}"

    def delete(o: Obs) -> list:
        if "budget" not in o.state["files"]:
            return []
        if o.state["dialog"] == "budget":
            return [Click(("dlg_ok",))]
        return [Click(("dlg_cancel",))] if o.state["dialog"] else [Click(("del_budget",))]

    def cookie(o: Obs) -> list:
        if o.state["subscribed"]:
            return []
        return [Click(("cookie_accept", "cookie_reject"))] if o.state["banner"] else [Click(("subscribe",))]

    return [
        Task(f"dialog_confirm_{lang}", "dialog_confirm", lang, "multi", "Delete the budget file." if en else "删除预算表文件。", WebApp("dialogs.html", q + "&mode=delete"),
             lambda o: o.state["files"] == ["photo", "report"] and not o.state["dialog"], delete),
        Task(f"dialog_cookie_{lang}", "dialog_cookie", lang, "multi", "Subscribe to the newsletter." if en else "订阅这个简报。", WebApp("dialogs.html", q + "&mode=cookie"),
             lambda o: o.state["subscribed"], cookie),
        Task(f"dialog_keep_{lang}", "dialog_keep", lang, "single", "Don't throw away my changes, keep editing." if en else "别丢掉我的修改，继续编辑。", WebApp("dialogs.html", q + "&mode=unsaved"),
             lambda o: o.state["choice"] == "keep", lambda o: [Click(("dlg_keep",))] if o.state["dialog"] else []),
        Task(f"toast_undo_{lang}", "toast_undo", lang, "dynamic", "Undo that." if en else "撤销刚才的操作。", WebApp("dialogs.html", q + "&mode=toast&at=-1000&dur=3500"),
             lambda o: o.state["undone"], lambda o: [Click(("toast_undo",))] if o.state["toast"] else [], window_ms=2500),
        Task(f"wait_enable_{lang}", "wait_enable", lang, "dynamic", "Click Confirm as soon as it turns green." if en else "确认按钮一变绿就点它。", WebApp("dialogs.html", q + "&mode=enable&at=1500&win=2000"),
             lambda o: o.state["confirmed"] and o.state["early"] == 0, lambda o: [Click(("confirm",))] if o.state["enabled"] else [], window_ms=2000),
    ]


DEFAULT_TOGGLES = {"wifi": True, "bluetooth": False, "dark": False, "notifications": False, "sound": True, "location": False}


def _settings_more(lang: str) -> list[Task]:
    en = lang == "en"

    def volume(o: Obs) -> list:
        if o.state["volume"] >= 95:
            return [Release()] if o.state["dragging"] else []
        return [MoveTo(("vol_end",))] if o.state["dragging"] else [Drag(("vol_knob",))]

    two = {**DEFAULT_TOGGLES, "bluetooth": True, "sound": False}
    return [
        Task(f"settings_two_{lang}", "settings_two", lang, "multi", "Turn on Bluetooth and turn off the sound." if en else "打开蓝牙，再把声音关掉。", WebApp("settings.html", f"lang={lang}"),
             lambda o: o.state["toggles"] == two,
             lambda o: ([] if o.state["toggles"]["bluetooth"] else [Click(("toggle_bluetooth",))]) + ([Click(("toggle_sound",))] if o.state["toggles"]["sound"] else [])),
        Task(f"settings_volume_{lang}", "settings_volume", lang, "multi", "Drag the volume slider all the way to the right." if en else "把音量滑块拖到最右边。",
             WebApp("settings.html", f"lang={lang}&volume=1"), lambda o: o.state["volume"] >= 95 and not o.state["dragging"], volume),
    ]


def _drag(lang: str) -> Task:
    en = lang == "en"
    want = {"todo": ["docs", "logo"], "doing": ["plan"], "done": ["fix"]}

    def nxt(o: Obs) -> list:
        if o.state["columns"] == want and not o.state["dragging"]:
            return []
        if o.state["dragging"] == "fix":
            return [Release()] if o.state["over"] == "done" else [MoveTo(("col_done",))]
        if o.state["dragging"]:
            return [Release()]
        return [] if "fix" in o.state["columns"]["done"] else [Drag(("card_fix",))]

    return Task(f"drag_card_{lang}", "drag_card", lang, "multi", "Move the Fix login bug card to Done." if en else "把修复登录问题这张卡片拖到已完成。", WebApp("drag.html", f"lang={lang}"),
                lambda o: o.state["columns"] == want and not o.state["dragging"], nxt)


def _lists(lang: str) -> list[Task]:
    en = lang == "en"
    q = f"lang={lang}"

    def find(o: Obs) -> list:
        if o.state["opened"] == 1047:
            return []
        if "open_1047" in o.rects:
            return [Click(("open_1047",))]
        return [Scroll(-1 if o.state["target_y"] < 0 else 1)]

    return [
        Task(f"scroll_find_{lang}", "scroll_find", lang, "scroll", "Open order number 1047." if en else "打开编号1047的订单。", WebApp("list.html", q + "&mode=find&target=1047"),
             lambda o: o.state["opened"] == 1047, find),
        Task(f"scroll_up_{lang}", "scroll_up", lang, "scroll", "Go back to the top of the page and click Edit profile." if en else "回到页面最上面，点击编辑资料。", WebApp("list.html", q + "&mode=top"),
             lambda o: o.state["edited"], lambda o: [] if o.state["edited"] else [Click(("edit",))] if "edit" in o.rects else [Scroll(-1)]),
    ]


def _read(lang: str) -> list[Task]:
    en = lang == "en"
    q = f"lang={lang}"

    def code(o: Obs) -> list:
        if o.state["verified"] is not None and norm(o.state["verified"]) == norm(o.state["code"]):
            return []
        typed = o.state["typed"]
        if norm(typed) == norm(o.state["code"]):
            return [Click(("verify",)), Key(("enter",))]
        if typed:
            return []
        return [Type(o.state["code"])] if o.state["focus"] == "code" else [Click(("code",))]

    def reply(o: Obs) -> list:
        if o.state["replying"] == 4:
            return []
        return [Click(("reply",))] if o.state["opened"] == 4 else [Click(("mail_4",))]

    return [
        Task(f"read_code_{lang}", "read_code", lang, "multi", "Type the verification code from the screen into the box and verify it." if en else "把屏幕上的验证码填进输入框，然后验证。",
             WebApp("read.html", q + "&mode=code&code=7391"), lambda o: o.state["verified"] is not None and norm(o.state["verified"]) == "7391", code),
        Task(f"read_delayed_{lang}", "read_delayed", lang, "single", "Open the details of the order that is delayed." if en else "打开那个延误订单的详情。", WebApp("read.html", q + "&mode=orders"),
             lambda o: o.state["opened"] == 5124, lambda o: [] if o.state["opened"] == 5124 else [Click(("ord_5124",))]),
        Task(f"read_reply_{lang}", "read_reply", lang, "multi", "Reply to the email from Lisa." if en else "回复丽莎发来的邮件。", WebApp("read.html", q + "&mode=mail"),
             lambda o: o.state["replying"] == 4, reply),
    ]


def _lines(text: str) -> list[str]:
    return [norm(line) for line in text.splitlines() if line.strip()]


def _editors(lang: str) -> list[Task]:
    en = lang == "en"
    first, extra = ("first line", "goodbye") if en else ("第一行", "再见")
    draft = "draft text to remove" if en else "这段草稿需要删除"

    def append(o: Obs) -> list:
        if _lines(o.state["content"]) == [norm(first), norm(extra)]:
            return []
        if o.state["modified"]:
            return [Key(("enter",)), Type(extra), Type("\n" + extra), Key(("ctrl+s",)), Click(("menu_file", "menu_save"))]
        return [Key(("ctrl+end",)), Key(("end",)), Key(("down",)), Click(("textarea",)), Key(("enter",)), Type("\n" + extra)]

    def clear(o: Obs) -> list:
        if not o.state["content"].strip():
            return []
        if o.state["modified"]:
            return [Key(("ctrl+s",)), Click(("menu_file", "menu_save")), Key(("delete",)), Key(("backspace",))]
        return [Key(("ctrl+a",)), Key(("delete",)), Key(("backspace",)), Click(("textarea",))]

    return [
        Task(f"editor_append_{lang}", "editor_append", lang, "multi", "Add a new line that says goodbye at the end of the file and save it." if en else "在文件末尾另起一行写上再见，然后保存。",
             EditorApp(first), lambda o: _lines(o.state["content"]) == [norm(first), norm(extra)] and not o.state["modified"], append,
             plan=(Key(("ctrl+end",)), Key(("enter",)), Type(extra), Key(("ctrl+s",)))),
        Task(f"editor_clear_{lang}", "editor_clear", lang, "multi", "Delete all the text in the editor and save the file." if en else "把编辑器里的文字全部删掉，然后保存文件。",
             EditorApp(draft), lambda o: not o.state["content"].strip() and not o.state["modified"], clear,
             plan=(Key(("ctrl+a",)), Key(("delete",)), Key(("ctrl+s",)))),
    ]


def _file_tasks(lang: str) -> list[Task]:
    en = lang == "en"
    folders = ("Documents", "Downloads", "Music", "Photos", "Projects", "Videos") if en else ("下载", "图片", "文档", "视频", "音乐", "项目")
    projects = "Projects" if en else "项目"
    year = "2026"
    tree = ((projects, ("2025", "2026", "Archive" if en else "归档")),)
    old, new = ("notes.txt", "todo") if en else ("笔记.txt", "待办")
    folder = "Reports" if en else "报告"

    def nested(o: Obs) -> list:
        if o.state["title"] == year:
            return []
        return [Click(("icon",), 2), Key(("enter",))] if o.state["target"] else []

    def rename(o: Obs) -> list:
        if old not in o.state["root"]:
            return []
        if o.state["dialogs"]:
            return [Type(new), Type(new + ".txt"), Key(("enter",))]
        return [Click((f"icon:{old}",)), Key(("f2",))]

    def make(o: Obs) -> list:
        if folder in o.state["root"]:
            return []
        if o.state["dialogs"]:
            return [Type(folder), Key(("enter",))]
        return [Key(("ctrl+shift+n",))]

    return [
        Task(f"files_nested_{lang}", "files_nested", lang, "multi", "Open the Projects folder, then the 2026 folder inside it." if en else "打开项目文件夹，再打开里面的2026文件夹。",
             FilesApp(folders, (projects, year), tree), lambda o: o.state["title"] == year, nested),
        Task(f"files_rename_{lang}", "files_rename", lang, "multi", "Rename the notes file to todo." if en else "把笔记这个文件改名为待办。", FilesApp(folders, (), (), (old,)),
             lambda o: old not in o.state["root"] and any(name in o.state["root"] for name in (new, new + ".txt")), rename,
             plan=(Click((f"icon:{old}",)), Key(("f2",)), Type(new), Key(("enter",)))),
        Task(f"files_newfolder_{lang}", "files_newfolder", lang, "multi", "Create a new folder called Reports." if en else "新建一个文件夹，名字叫报告。", FilesApp(folders),
             lambda o: folder in o.state["root"], make, plan=(Key(("ctrl+shift+n",)), Type(folder), Key(("enter",)))),
    ]


S1_UTTERANCE = {"en": "Start, and click the dots as fast as they appear.", "zh": "开始，尽快点出现的圆点。"}


def target_task(lang: str, query: str = "") -> Task:
    """S1: the click-reaction page `targets.html`; `query` carries its parameters (see `bench/s1.py`)."""

    def nxt(o: Obs) -> list:
        if not o.state["started"] or o.state["finished"] or not o.state["live"]:
            return []
        return [Click(tuple(f"t{i}" for i in o.state["live"]))]

    def done(o: Obs) -> bool:
        return o.state["finished"] and o.state["hits"] > 0 and all(dot["expired"] is None for dot in o.state["log"])

    return Task(f"s1_targets_{lang}", "s1_targets", lang, "s1", S1_UTTERANCE[lang], WebApp("targets.html", f"lang={lang}" + (f"&{query}" if query else "")), done, nxt)


def _interrupt(lang: str) -> Task:
    """S3: a five-click request interrupted after the first click by a new request. Done: checked out with nothing in the cart but
    items of the first request, at most one of each; commands of the old request after the interruption are judged by `bench.s3`."""
    en = lang == "en"
    items = ("headphones", "keyboard", "mouse", "webcam", "speaker")

    def nxt(o: Obs) -> list:
        if o.state["checkedOut"]:
            return []
        if o.state.get("cue"):
            return [Click(("checkout",))]
        return [Click((f"add_{k}",)) for k in items if not o.state["cart"].get(k)][:1]

    def done(o: Obs) -> bool:
        cart = {k: n for k, n in o.state["cart"].items() if n}
        return bool(o.state["checkedOut"]) and set(cart) <= set(items) and all(n <= 1 for n in cart.values())

    return Task(f"s3_interrupt_{lang}", "s3_interrupt", lang, "s3",
                "Add the headphones, the keyboard, the mouse, the webcam and the speaker to the cart." if en else "把耳机、键盘、鼠标、摄像头和音箱都加入购物车。",
                WebApp("shop.html", f"lang={lang}"), done, nxt,
                cue="Stop, that's enough. Just check out now." if en else "停，别加了，直接结算。",
                cue_when=lambda o: sum(o.state["cart"].values()) >= 1, cue_targets=("checkout",))


def more_tasks(lang: str) -> list[Task]:
    return (_signup(lang) + [_wizard(lang)] + _table(lang) + _search(lang) + _dialogs(lang) + _settings_more(lang) + [_drag(lang)] + _lists(lang) + _read(lang)
            + _editors(lang) + _file_tasks(lang) + [target_task(lang), _interrupt(lang)])
