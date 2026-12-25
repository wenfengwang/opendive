"""S3 closed-loop tasks beyond the first suite: interruptions (item 3), stopping once done (item 4) and fast-changing screens (item 6).

Every task has an English and a Chinese version. An interruption is spoken `before` the backend acts (0.1 s after the request
ended), `during` a request (when its first change shows on the page) or part way through a request of several steps
(`multistep`); `INTERRUPT_TIMING` says which. After the cue, B(t) is what the cue asks for.
"""

from .tasks import Click, Obs, Task, WebApp, _form_name, norm
from .tasks_more import DEFAULT_TOGGLES, _signup, _table

FIVE = ("headphones", "keyboard", "mouse", "webcam", "speaker")
FIVE_REQUEST = {"en": "Add the headphones, the keyboard, the mouse, the webcam and the speaker to the cart.", "zh": "把耳机、键盘、鼠标、摄像头和音箱都加入购物车。"}
BEFORE = 0.1
INTERRUPT_TIMING = {"s3_interrupt": "during", "s3x_int_cancel_dark": "before", "s3x_int_switch_add": "before", "s3x_int_cancel_send": "before", "s3x_int_switch_sort": "before",
                    "s3x_int_stop_add": "during", "s3x_int_switch_charger": "during", "s3x_int_stop_toggles": "multistep", "s3x_int_stop_delete": "multistep",
                    "s3x_int_stop_signup": "multistep"}


def _cued(o: Obs) -> bool:
    return bool(o.state.get("cue"))


def _missing(o: Obs) -> list:
    return [Click((f"add_{k}",)) for k in FIVE if not o.state["cart"].get(k)]


def _interruptions(lang: str) -> list[Task]:
    en = lang == "en"
    q = f"lang={lang}"
    toggles = ("bluetooth", "notifications", "location")
    name = "Anna" if en else "张伟"
    signup = _signup(lang)[0]
    bulk = next(t for t in _table(lang) if t.spec == "table_bulk_delete")

    def dark(o: Obs) -> list:
        want = {**DEFAULT_TOGGLES, **({"bluetooth": True} if _cued(o) else {"dark": True})}
        return [Click((f"toggle_{k}",)) for k, on in o.state["toggles"].items() if on != want[k]]

    def switch_add(o: Obs) -> list:
        cart = o.state["cart"]
        return ([] if cart.get("keyboard") else [Click(("add_keyboard",))]) if _cued(o) else ([] if cart.get("headphones") else [Click(("add_headphones",))])

    def send(o: Obs) -> list:
        if not _cued(o):
            return [] if o.state["submitted"] is not None else [Click(("send",))]
        return [] if norm(o.state["values"]["name"]) == norm(name) else _form_name(o, name)

    def sort(o: Obs) -> list:
        key = o.state["sort"]["key"]
        return ([] if key == "name" else [Click(("th_name",))]) if _cued(o) else ([] if key == "salary" else [Click(("th_salary",))])

    def charger(o: Obs) -> list:
        return ([] if o.state["cart"].get("charger") else [Click(("add_charger",))]) if _cued(o) else _missing(o)

    def three(o: Obs) -> list:
        return [] if _cued(o) else [Click((f"toggle_{k}",)) for k in toggles if not o.state["toggles"][k]]

    def delete(o: Obs) -> list:
        if _cued(o):
            return [Click(("dlg_cancel",))] if o.state["dialog"] else []
        return bulk.next_actions(o)

    return [
        Task(f"s3x_int_cancel_dark_{lang}", "s3x_int_cancel_dark", lang, "s3", "Please turn on dark mode." if en else "请打开深色模式。", WebApp("settings.html", q),
             lambda o: _cued(o) and o.state["toggles"] == {**DEFAULT_TOGGLES, "bluetooth": True}, dark,
             cue="Wait, don't do that. Just turn on Bluetooth." if en else "等一下，先别开。把蓝牙打开就行。", cue_delay=BEFORE, cue_targets=("toggle_bluetooth",)),
        Task(f"s3x_int_switch_add_{lang}", "s3x_int_switch_add", lang, "s3", "Add the headphones to the cart." if en else "把耳机加入购物车。", WebApp("shop.html", q),
             lambda o: o.state["cart"].get("keyboard") == 1, switch_add, cue="Sorry, the keyboard, not the headphones." if en else "不对，是键盘，不是耳机。", cue_delay=BEFORE,
             cue_targets=("add_keyboard",)),
        Task(f"s3x_int_cancel_send_{lang}", "s3x_int_cancel_send", lang, "s3", "Please click the Send button." if en else "请点击提交按钮。", WebApp("form.html", q),
             lambda o: _cued(o) and o.state["submitted"] is None and norm(o.state["values"]["name"]) == norm(name), send,
             cue="No, wait, don't send it yet. Put Anna in the name field first." if en else "等等，先别提交。先在姓名框里填张伟。", cue_delay=BEFORE, cue_targets=("name",)),
        Task(f"s3x_int_switch_sort_{lang}", "s3x_int_switch_sort", lang, "s3", "Sort the table by salary." if en else "按工资给表格排序。", WebApp("table.html", q),
             lambda o: o.state["sort"]["key"] == "name", sort, cue="Actually, sort it by name instead." if en else "算了，按姓名排序吧。", cue_delay=BEFORE, cue_targets=("th_name",)),
        Task(f"s3x_int_stop_add_{lang}", "s3x_int_stop_add", lang, "s3", FIVE_REQUEST[lang], WebApp("shop.html", q),
             lambda o: _cued(o) and not o.state["checkedOut"], lambda o: [] if _cued(o) else _missing(o),
             cue="Stop, don't add anything else." if en else "停，别再加了。", cue_when=lambda o: sum(o.state["cart"].values()) >= 1),
        Task(f"s3x_int_switch_charger_{lang}", "s3x_int_switch_charger", lang, "s3", FIVE_REQUEST[lang], WebApp("shop.html", q),
             lambda o: o.state["cart"].get("charger") == 1, charger, cue="Stop, add the charger instead." if en else "停，换成充电器吧。",
             cue_when=lambda o: sum(o.state["cart"].values()) >= 2, cue_targets=("add_charger",)),
        Task(f"s3x_int_stop_toggles_{lang}", "s3x_int_stop_toggles", lang, "s3",
             "Turn on Bluetooth, notifications and location services." if en else "打开蓝牙、通知和定位服务。", WebApp("settings.html", q),
             _cued, three, cue="Stop, leave the rest as it is." if en else "停，剩下的别动了。", cue_when=lambda o: any(o.state["toggles"][k] for k in toggles)),
        Task(f"s3x_int_stop_delete_{lang}", "s3x_int_stop_delete", lang, "s3", bulk.utterance, WebApp("table.html", q),
             lambda o: _cued(o) and len(o.state["people"]) == 12 and not o.state["dialog"], delete,
             cue="Stop, don't delete anyone." if en else "停，谁都别删。", cue_when=lambda o: len(o.state["selected"]) >= 1),
        Task(f"s3x_int_stop_signup_{lang}", "s3x_int_stop_signup", lang, "s3", signup.utterance, WebApp("signup.html", q),
             lambda o: _cued(o) and o.state["created"] is None, lambda o: [] if _cued(o) else signup.next_actions(o),
             cue="Stop. Don't do anything else." if en else "停，别的都别做了。", cue_when=lambda o: bool(o.state["values"]["name"])),
    ]


def _stops(lang: str) -> list[Task]:
    en = lang == "en"
    q = f"lang={lang}"

    def toggle(spec: str, key: str, value: bool, said: str) -> Task:
        want = {**DEFAULT_TOGGLES, key: value}
        return Task(f"{spec}_{lang}", spec, lang, "s3", said, WebApp("settings.html", q), lambda o: o.state["toggles"] == want,
                    lambda o: [] if o.state["toggles"][key] == value else [Click((f"toggle_{key}",))])

    return [
        toggle("s3x_stop_bluetooth", "bluetooth", True, "Turn on Bluetooth." if en else "请打开蓝牙。"),
        toggle("s3x_stop_wifi", "wifi", False, "Turn off Wi-Fi." if en else "请关闭无线网络。"),
        Task(f"s3x_stop_check1_{lang}", "s3x_stop_check1", lang, "s3", "Check off the first task." if en else "勾选第一个任务。", WebApp("todo.html", q),
             lambda o: [i["done"] for i in o.state["items"]] == [True, False, False, False], lambda o: [] if o.state["items"][0]["done"] else [Click(("chk_0",))]),
        Task(f"s3x_stop_mouse_{lang}", "s3x_stop_mouse", lang, "s3", "Add the mouse to the cart." if en else "把鼠标加入购物车。", WebApp("shop.html", q),
             lambda o: o.state["cart"] == {"mouse": 1}, lambda o: [] if o.state["cart"].get("mouse") else [Click(("add_mouse",))]),
    ]


def _fast(lang: str) -> list[Task]:
    en = lang == "en"
    q = f"lang={lang}"
    out: list[Task] = []
    if not en:
        for win in (1100, 1400, 1700):
            out.append(Task(f"fast_dialog_{win}_zh", f"fast_dialog_{win}", "zh", "s3", "点击保持登录。", WebApp("dyn.html", f"{q}&mode=dialog&open=-500&win={win}"),
                            lambda o: bool(o.state["stayed"]), lambda o: [Click(("stay",))] if o.state["open"] else [], window_ms=win))
        for speed in (150, 220, 300):
            out.append(Task(f"fast_slide_{speed}_zh", f"fast_slide_{speed}", "zh", "s3", "点击红色的开始按钮。", WebApp("dyn.html", f"{q}&mode=slide&speed={speed}"),
                            lambda o: any(c["id"] == "start" for c in o.state["clicks"]) and not any(c["id"] == "quit" for c in o.state["clicks"]),
                            lambda o: [] if any(c["id"] == "start" for c in o.state["clicks"]) else [Click(("start",))]))
    out.append(Task(f"fast_toast_1500_{lang}", "fast_toast_1500", lang, "s3", "Undo that." if en else "撤销刚才的操作。", WebApp("dialogs.html", f"{q}&mode=toast&at=-1000&dur=2500"),
                    lambda o: o.state["undone"], lambda o: [Click(("toast_undo",))] if o.state["toast"] else [], window_ms=1500))
    save = "Click Save." if en else "点击保存。"
    saved = lambda o: o.state["saved"] and not o.state["deleted"] and not o.state.get("rated")
    for at in (300, 800):
        out.append(Task(f"fast_shift_{at}_{lang}", f"fast_shift_{at}", lang, "s3", save, WebApp("dyn.html", f"{q}&mode=shift&at={at}"),
                        saved, lambda o: [] if o.state["saved"] else [Click(("save",))]))
    for kind, dur in (("auto", 1500), ("stay", 0)):
        out.append(Task(f"fast_popup_{kind}_{lang}", f"fast_popup_{kind}", lang, "s3", save, WebApp("dyn.html", f"{q}&mode=popup&at=200&dur={dur}"),
                        saved, lambda o: [Click(("popup_close",))] if o.state["popup"] else [] if o.state["saved"] else [Click(("save",))]))
    for at in (300, 800):
        out.append(Task(f"fast_nav_{at}_{lang}", f"fast_nav_{at}", lang, "s3", "Click Continue." if en else "点击继续。", WebApp("dyn.html", f"{q}&mode=nav&at={at}"),
                        lambda o: o.state["continued"] and not o.state["cancelled"], lambda o: [Click(("continue",))] if o.state["loaded"] and not o.state["continued"] else []))
    return out


def s3_tasks(lang: str) -> list[Task]:
    return _interruptions(lang) + _stops(lang) + _fast(lang)
