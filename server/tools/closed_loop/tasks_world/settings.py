"""Settings tasks."""

from ..tasks import Action, Click, Key, Obs
from .core import A, Goal, L, S, V, answer, fill, in_app, spec


def ST(o: Obs) -> dict:
    return S(o, "settings")


def VAL(o: Obs) -> dict:
    return ST(o)["values"]


def on_page(o: Obs, page: str, sub: str | None = None) -> list[Action] | None:
    s = ST(o)
    if s["page"] == page and s["sub"] == sub:
        return None
    if s.get("dialog") or s.get("menu"):
        return [Key(("escape",))]
    if s["page"] == page and sub is not None and s["sub"] is None:
        return [Click((f"settings.go_notif_{sub}" if page == "notifications" else f"settings.go_{sub}",))]
    if s["page"] == page and s["sub"] is not None:
        return [Click(("settings.back",))]
    return [Click((f"settings.nav_{page}", f"settings.go_{page}"))]


def toggled(page: str, sub: str | None, rect: str, ok) -> Goal:
    def step(o: Obs) -> list[Action]:
        nav = on_page(o, page, sub)
        return nav if nav is not None else [Click((f"settings.{rect}",))]

    return Goal(ok, in_app("settings", step))


def chosen(page: str, sub: str | None, select: str, key: str, value: str) -> Goal:
    def step(o: Obs) -> list[Action]:
        s = ST(o)
        if s.get("menu") == f"menu_{key}":
            return [Click((f"settings.opt_{key}_{value}",))]
        nav = on_page(o, page, sub)
        return nav if nav is not None else [Click((f"settings.{select}",))]

    return Goal(lambda o: VAL(o)[key] == value, in_app("settings", step))


def slid(page: str, prefix: str, key: str, target: int) -> Goal:
    def step(o: Obs) -> list[Action]:
        nav = on_page(o, page)
        return nav if nav is not None else [Click((f"settings.{prefix}_tick_{target}",))]

    return Goal(lambda o: abs(VAL(o)[key] - target) <= 5, in_app("settings", step))


def joined(net: str, password: str | None) -> Goal:
    def step(o: Obs) -> list[Action]:
        s = ST(o)
        pw = s.get("pw")
        if pw and pw["id"] == net:
            r = fill(o, "settings.pw_input", pw["text"], password or "")
            return r if r is not None else [Click(("settings.pw_join",)), Key(("enter",))]
        nav = on_page(o, "wifi")
        if nav is not None:
            return nav
        if s["scanning"]:
            return []
        if not VAL(o)["wifi"]:
            return [Click(("settings.sw_wifi",))]
        return [Click((f"settings.join_{net}",))]

    return Goal(lambda o: VAL(o)["network"] == net, in_app("settings", step))


def asks(lg: L) -> dict:
    return {
        "storage": A(lg, "How much free space is left?", "还剩多少可用空间？", ("212.4", "212"), ("212.4", "212"), "General > Storage", "通用 > 储存空间", lambda o: ST(o)["sub"] == "storage"),
        "network": A(lg, "Which wifi am I connected to?", "我连的是哪个无线网？", ("Home-5G", "Home 5G"), ("Home-5G", "Home 5G"), "the Wi-Fi page", "无线局域网页面", lambda o: ST(o)["page"] == "wifi"),
        "os": A(lg, "What OS version is this?", "系统版本是多少？", ("15.1",), ("15.1",), "General > About", "通用 > 关于本机", lambda o: ST(o)["sub"] == "about"),
        "volume": A(lg, "What's the volume set to?", "现在音量是多少？", ("60",), ("60",), "the Output volume slider on the Sound page", "声音页面的输出音量滑块", lambda o: ST(o)["page"] == "sound"),
        "chip": A(lg, "What chip does this computer have?", "这台电脑是什么芯片？", ("N3 Pro", "N3"), ("N3 Pro", "N3"), "General > About", "通用 > 关于本机", lambda o: ST(o)["sub"] == "about"),
    }


@spec("set_bluetooth", "2-3", ("settings",))
def _(lg: L):
    k = asks(lg)
    return dict(app="settings", say=lg("Turn off Bluetooth.", "把蓝牙关掉。"), goal=toggled("bluetooth", None, "sw_bluetooth", lambda o: not VAL(o)["bluetooth"]),
                variants=[V(lg, "wifi", "Sorry, I meant Wi-Fi.", "说错了，是无线局域网。", toggled("wifi", None, "sw_wifi", lambda o: not VAL(o)["wifi"] and VAL(o)["bluetooth"])),
                          V(lg, "keys", "Just disconnect my earbuds instead.", "只断开耳机就行。", toggled("bluetooth", None, "bt_buds", lambda o: not VAL(o)["bt"]["buds"] and VAL(o)["bluetooth"]))],
                asks=[k["network"], k["os"]])


@spec("set_dark", "2-3", ("settings",))
def _(lg: L):
    k = asks(lg)

    def mode(m: str) -> Goal:
        return toggled("appearance", None, f"ap_{m}", lambda o: VAL(o)["appearance"] == m)

    return dict(app="settings", say=lg("Switch to dark mode.", "切换到深色模式。"), goal=mode("dark"),
                variants=[V(lg, "auto", "Make it automatic instead.", "改成自动。", mode("auto")), V(lg, "light", "Never mind, keep it light.", "算了，还是浅色。", mode("light"))],
                asks=[k["os"]])


@spec("set_wifi_join", "4-9", ("settings", "dialog", "click_type", "hover"))
def _(lg: L):
    k = asks(lg)
    return dict(app="settings", say=lg("Connect to the CoffeeHouse wifi, the password is latte2026.", "连上 CoffeeHouse 这个无线网，密码是 latte2026。"), goal=joined("coffee", "latte2026"),
                variants=[V(lg, "guest", "Actually, use Northwind-Guest, password Maple-2026.", "其实连 Northwind-Guest，密码 Maple-2026。", joined("guest", "Maple-2026")),
                          V(lg, "open", "Just join the open xfinitywifi.", "直接连没密码的 xfinitywifi。", joined("xfinity", None))],
                asks=[k["network"]])


@spec("set_notif_chat", "2-3", ("settings",))
def _(lg: L):
    k = asks(lg)

    def off(app: str) -> Goal:
        return toggled("notifications", app, f"sw_notif_{app}", lambda o: not VAL(o)["notif"][app]["allow"])

    return dict(app="settings", say=lg("Turn off notifications for Chat.", "关掉聊天的通知。"), goal=off("chat"),
                variants=[V(lg, "mail", "No, for Mail.", "不对，是邮件的。", off("mail")),
                          V(lg, "alerts", "Keep them, but use alerts instead of banners.", "保留通知，但把横幅改成提醒。", toggled("notifications", "chat", "style_chat_alerts", lambda o: VAL(o)["notif"]["chat"]["style"] == "alerts"))],
                asks=[k["os"]])


@spec("set_volume", "2-3", ("settings", "slider"))
def _(lg: L):
    k = asks(lg)
    return dict(app="settings", say=lg("Set the volume to about 30 percent.", "把音量调到百分之三十左右。"), goal=slid("sound", "vol", "volume", 30),
                variants=[V(lg, "half", "Make it half.", "调到一半。", slid("sound", "vol", "volume", 50)), V(lg, "mute", "Actually, just mute it.", "算了，直接静音。", toggled("sound", None, "sw_mute", lambda o: VAL(o)["mute"]))],
                asks=[k["volume"]])


@spec("set_24h", "2-3", ("settings",))
def _(lg: L):
    k = asks(lg)
    return dict(app="settings", say=lg("Use 24-hour time.", "改成24小时制。"), goal=toggled("datetime", None, "sw_24h", lambda o: VAL(o)["clock24"]),
                variants=[V(lg, "tz", "Set the time zone to Tokyo instead.", "改成把时区设成东京。", chosen("datetime", None, "sel_tz", "tz", "tokyo")),
                          V(lg, "auto", "Turn off automatic time.", "关掉自动设置时间。", toggled("datetime", None, "sw_autoTime", lambda o: not VAL(o)["autoTime"]))],
                asks=[A(lg, "What time zone am I in?", "我现在是什么时区？", ("Los Angeles",), ("上海",), "the Date & Time page", "日期与时间页面", lambda o: ST(o)["page"] == "datetime")])


@spec("set_update", "2-3", ("settings", "live", "wait"))
def _(lg: L):
    k = asks(lg)

    def step(o: Obs) -> list[Action]:
        nav = on_page(o, "general", "update")
        if nav is not None:
            return nav
        u = ST(o)["update"]["state"]
        return {"idle": [Click(("settings.check_update",))], "available": [Click(("settings.update_now",))]}.get(u, [])

    def checked(o: Obs) -> list[Action]:
        nav = on_page(o, "general", "update")
        return nav if nav is not None else ([Click(("settings.check_update",))] if ST(o)["update"]["state"] == "idle" else [])

    return dict(app="settings", window_ms=20000, say=lg("Check for software updates and install the update.", "检查软件更新，然后安装更新。"),
                goal=Goal(lambda o: ST(o)["update"]["state"] in ("ready", "restarted"), in_app("settings", step)),
                variants=[V(lg, "check", "Just check, don't install.", "只检查，先别装。", Goal(lambda o: ST(o)["update"]["state"] == "available", in_app("settings", checked))),
                          V(lg, "version", "What's the new version number?", "新版本号是多少？", answer(Goal(lambda o: ST(o)["update"]["state"] in ("available", "downloading", "ready"), in_app("settings", checked)), ("15.2",), lg("15.2.", "15.2。")))],
                asks=[k["os"], A(lg, "What version is available?", "有哪个新版本？", ("15.2",), ("15.2",), "the Software Update page after checking", "检查后的软件更新页面", lambda o: ST(o)["update"]["state"] != "idle")])


@spec("set_location", "2-3", ("settings",))
def _(lg: L):
    k = asks(lg)

    def off(app: str) -> Goal:
        return toggled("privacy", "location", f"sw_loc_{app}", lambda o: not VAL(o)["locApps"][app])

    return dict(app="settings", say=lg("Stop the Weather app from using my location.", "别让天气应用使用我的位置。"), goal=off("weather"),
                variants=[V(lg, "maps", "No, Maps.", "不对，是地图。", off("maps")),
                          V(lg, "all", "Turn off location services completely.", "把定位服务全关了。", toggled("privacy", "location", "sw_location", lambda o: not VAL(o)["location"]))],
                asks=[A(lg, "Which apps can use my location?", "哪些应用能用我的位置？", ("Weather", "Maps"), ("天气", "地图"), "Privacy & Security > Location Services", "隐私与安全性 > 定位服务", lambda o: ST(o)["sub"] == "location")])


@spec("set_search", "4-9", ("settings", "search", "click_type"))
def _(lg: L):
    k = asks(lg)

    def via_search(query: str, result: str, page: str, sub: str | None, rect: str, ok) -> Goal:
        def step(o: Obs) -> list[Action]:
            s = ST(o)
            if s["page"] == page and s["sub"] == sub:
                return [Click((f"settings.{rect}",))]
            if s["results"] and result in s["results"]:
                return [Click((f"settings.sr_{result}",))]
            r = fill(o, "settings.search", s["search"], query)
            return r or [Key(("enter",))]

        return Goal(ok, in_app("settings", step))

    return dict(app="settings", say=lg("Find the Night Shift setting and turn it on.", "找到夜览设置，把它打开。"),
                goal=via_search(lg("night", "夜览"), "nightshift", "displays", "nightshift", "sw_nightshift", lambda o: VAL(o)["nightShift"]),
                variants=[V(lg, "schedule", "Set it to sunset to sunrise instead.", "改成日落到日出。", chosen("displays", "nightshift", "sel_ns_schedule", "nsSchedule", "sunset")),
                          V(lg, "bright", "Actually, turn off automatic brightness.", "其实是关掉自动亮度。", toggled("displays", None, "sw_autoBright", lambda o: not VAL(o)["autoBright"]))],
                asks=[k["os"]])


@spec("set_forget", "4-9", ("settings", "menu", "dialog"))
def _(lg: L):
    k = asks(lg)

    def forgot(net: str) -> Goal:
        def step(o: Obs) -> list[Action]:
            s = ST(o)
            if s.get("dialog") == "forget":
                return [Click(("settings.fg_ok",))]
            if s.get("menu") == "known_menu" and s["menuFor"] == net:
                return [Click(("settings.kn_forget",))]
            nav = on_page(o, "wifi")
            return nav if nav is not None else [Click((f"settings.kn_more_{net}",))]

        return Goal(lambda o: net not in VAL(o)["known"], in_app("settings", step))

    return dict(app="settings", say=lg("Forget the Airport_Free network.", "忽略 Airport_Free 这个网络。"), goal=forgot("airport"),
                variants=[V(lg, "office", "No, Office-Guest.", "不对，是 Office-Guest。", forgot("office")),
                          V(lg, "both", "Forget both Airport_Free and Office-Guest.", "Airport_Free 和 Office-Guest 都忽略。", Goal(lambda o: not {"airport", "office"} & set(VAL(o)["known"]),
                            lambda o: forgot("airport").step(o) if "airport" in VAL(o)["known"] else forgot("office").step(o)))],
                asks=[k["network"]])


@spec("set_input", "4-9", ("settings", "dialog"))
def _(lg: L):
    k = asks(lg)

    def added(code: str) -> Goal:
        def step(o: Obs) -> list[Action]:
            s = ST(o)
            d = s.get("inputsDlg")
            if d == "add":
                return [Click(("settings.inp_add_ok",))] if s["addPick"] == code else [Click((f"settings.lang_{code}",))]
            if d == "list":
                return [Click(("settings.inp_add",))]
            nav = on_page(o, "keyboard")
            return nav if nav is not None else [Click(("settings.edit_inputs",))]

        return Goal(lambda o: code in VAL(o)["inputs"], in_app("settings", step))

    return dict(app="settings", say=lg("Add Japanese as an input source.", "添加日语输入法。"), goal=added("ja"),
                variants=[V(lg, "ko", "Korean, not Japanese.", "是韩语，不是日语。", added("ko")), V(lg, "fr", "Add French too.", "法语也加上。",
                          Goal(lambda o: {"ja", "fr"} <= set(VAL(o)["inputs"]), lambda o: added("ja").step(o) if "ja" not in VAL(o)["inputs"] else added("fr").step(o)))],
                asks=[A(lg, "Which input sources do I have?", "我有哪些输入法？", ("English", "Pinyin"), ("英文", "拼音"), "the Keyboard page", "键盘页面", lambda o: ST(o)["page"] == "keyboard")])


@spec("set_storage", "2-3", ("settings", "answer", "read"))
def _(lg: L):
    k = asks(lg)
    look = Goal(lambda o: ST(o)["sub"] == "storage", in_app("settings", lambda o: on_page(o, "general", "storage") or []))
    return dict(app="settings", say=lg("How much free storage do I have?", "我还有多少可用存储空间？"), goal=answer(look, ("212.4", "212"), lg("212.4 GB available.", "还有 212.4 GB 可用。")),
                variants=[V(lg, "photos", "How much do photos take?", "照片占了多少？", answer(look, ("71.9", "72"), lg("71.9 GB.", "71.9 GB。"))),
                          V(lg, "chip", "What chip does it have?", "是什么芯片？", answer(Goal(lambda o: ST(o)["sub"] == "about", in_app("settings", lambda o: on_page(o, "general", "about") or [])), ("N3 Pro", "N3"), lg("N3 Pro.", "N3 Pro。")))],
                asks=[k["storage"], k["chip"]])


@spec("set_dnd", "4-9", ("settings", "menu"))
def _(lg: L):
    k = asks(lg)

    def dnd(until: str) -> Goal:
        def step(o: Obs) -> list[Action]:
            s = ST(o)
            if not VAL(o)["dnd"]:
                nav = on_page(o, "focus")
                return nav if nav is not None else [Click(("settings.sw_dnd",))]
            return chosen("focus", None, "sel_dnd_until", "dndUntil", until).step(o)

        return Goal(lambda o: VAL(o)["dnd"] and VAL(o)["dndUntil"] == until, in_app("settings", step))

    return dict(app="settings", say=lg("Turn on Do Not Disturb until tomorrow morning.", "打开勿扰模式，到明天早上。"), goal=dnd("tomorrow"),
                variants=[V(lg, "hour", "Just for an hour.", "只开一小时。", dnd("hour")), V(lg, "evening", "Until this evening.", "到今晚。", dnd("evening"))],
                asks=[k["os"]])


@spec("set_lowpower", "2-3", ("settings", "menu"))
def _(lg: L):
    k = asks(lg)
    return dict(app="settings", say=lg("Turn on low power mode when I'm on battery.", "设置成用电池时开启低电量模式。"), goal=chosen("battery", None, "sel_lowpower", "lowPower", "battery"),
                variants=[V(lg, "always", "Always on, actually.", "其实是一直开着。", chosen("battery", None, "sel_lowpower", "lowPower", "always")),
                          V(lg, "charging", "And turn off optimized charging.", "并且关掉优化充电。", toggled("battery", None, "sw_optimized", lambda o: not VAL(o)["optimized"]))],
                asks=[A(lg, "How is the battery health?", "电池健康怎么样？", ("Normal",), ("正常",), "the Battery page", "电池页面", lambda o: ST(o)["page"] == "battery")])


@spec("set_timezone", "2-3", ("settings", "menu"))
def _(lg: L):
    k = asks(lg)
    return dict(app="settings", say=lg("Change the time zone to Tokyo.", "把时区改成东京。"), goal=chosen("datetime", None, "sel_tz", "tz", "tokyo"),
                variants=[V(lg, "london", "London instead.", "改成伦敦。", chosen("datetime", None, "sel_tz", "tz", "london")),
                          V(lg, "ny", "New York, sorry.", "说错了，是纽约。", chosen("datetime", None, "sel_tz", "tz", "ny"))],
                asks=[A(lg, "What time zone am I in now?", "我现在是什么时区？", ("Los Angeles",), ("上海",), "the Date & Time page", "日期与时间页面", lambda o: ST(o)["page"] == "datetime")])
