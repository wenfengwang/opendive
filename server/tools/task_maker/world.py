"""One set of contents: what is there, how things are called, and all of it as text for the model that reads."""

import json
import random
import re
from dataclasses import dataclass
from datetime import datetime
from functools import cached_property
from pathlib import Path
from typing import Any

from .contents import clock, day

PARTS = ("people", "mail", "chat", "calendar", "shop", "sheet", "settings", "world")
ON = ("on", "off")
NUMBER = re.compile(r"-?\d+(\.\d+)?")


@dataclass(frozen=True)
class Control:
    """`rect` may hold {} for the value. `said` gives what to say for a value, in English and Chinese."""

    page: str
    sub: str | None
    how: str
    rect: str
    values: tuple[Any, ...]
    said: dict[Any, tuple[str, str]]
    search: tuple[str, str]
    label: tuple[str, str]
    found: str | None = None

    def parse(self, value: str) -> Any:
        return next((v for v in self.values if str(v) == value), value)

    def note(self, w: "World", value: str) -> str:
        want = self.parse(value)
        if self.how == "slider":
            return w.say(f"set {self.label[0]} to about {want} percent", f"把{self.label[1]}调到百分之{want}左右")
        return self.said[want][w.lang == "zh"]


def switch(page: str, rect: str, en: str, zh: str, search: tuple[str, str], sub: str | None = None, found: str | None = None) -> Control:
    return Control(page, sub, "switch", rect, (True, False), {True: (f"turn on {en}", f"打开{zh}"), False: (f"turn off {en}", f"关闭{zh}")}, search, (en, zh), found)


def one_of(page: str, how: str, rect: str, en: str, zh: str, search: tuple[str, str], values: dict[str, tuple[str, str]], sub: str | None = None, found: str | None = None) -> Control:
    said = {v: (f"set {en} to: {a}", f"把{zh}设为：{b}") for v, (a, b) in values.items()}
    return Control(page, sub, how, rect, tuple(values), said, search, (en, zh), found)


def controls(devices: dict[str, str]) -> dict[str, Control]:
    sound, screen, power, clock_page = ("sound", "声音"), ("displays", "显示器"), ("battery", "电池"), ("date", "日期")
    notes, night, place = ("notifications", "通知"), ("night shift", "夜览"), ("location", "定位")
    percent = tuple(range(0, 101, 10))
    out = {
        "wifi": switch("wifi", "sw_wifi", "Wi-Fi", "无线局域网", ("wi-fi", "无线局域网")),
        "bluetooth": switch("bluetooth", "sw_bluetooth", "Bluetooth", "蓝牙", ("bluetooth", "蓝牙")),
        "previews": one_of("notifications", "menu", "sel_previews", "message previews in notifications", "通知里的内容预览", notes, {"always": ("always", "始终显示"), "whenUnlocked": ("only when unlocked", "解锁时才显示"), "never": ("never", "永不显示")}),
        "volume": Control("sound", None, "slider", "vol", percent, {}, sound, ("the volume", "音量")),
        "mute": Control("sound", None, "switch", "sw_mute", (True, False), {True: ("mute the sound", "把声音静音"), False: ("unmute the sound", "取消静音")}, sound, ("mute", "静音")),
        "alertVolume": Control("sound", None, "slider", "alertvol", percent, {}, sound, ("the volume of alerts", "提示音的音量")),
        "startup": switch("sound", "sw_startup", "the sound the computer plays when it starts", "开机时播放的声音", sound),
        "dnd": switch("focus", "sw_dnd", "Do Not Disturb", "勿扰模式", ("do not disturb", "勿扰")),
        "dndUntil": one_of("focus", "menu", "sel_dnd_until", "when Do Not Disturb ends", "勿扰模式的结束时间", ("do not disturb", "勿扰"),
                           {"hour": ("in an hour", "一小时后"), "evening": ("this evening", "今晚"), "tomorrow": ("tomorrow morning", "明天早上"), "manual": ("only when turned off by hand", "手动关闭为止")}),
        "appearance": one_of("appearance", "card", "ap_{}", "the look of the system", "系统外观", ("appearance", "外观"), {"light": ("light", "浅色"), "dark": ("dark", "深色"), "auto": ("changes automatically with the time of day", "随时间自动切换")}),
        "brightness": Control("displays", None, "slider", "bright", percent, {}, screen, ("the brightness of the screen", "屏幕亮度")),
        "autoBright": switch("displays", "sw_autoBright", "automatic brightness", "自动调节亮度", screen),
        "nightShift": switch("displays", "sw_nightshift", "Night Shift, the warmer colors in the evening, right now", "夜览（让屏幕颜色变暖），现在就开始", night, "nightshift", "nightshift"),
        "nsSchedule": one_of("displays", "menu", "sel_ns_schedule", "the schedule of Night Shift (warmer colors at night)", "夜览（让屏幕颜色变暖）的时间表", night,
                             {"off": ("no schedule", "不设时间表"), "sunset": ("from sunset to sunrise", "日落到日出"), "custom": ("custom hours", "自定义时间")}, "nightshift", "nightshift"),
        "lowPower": one_of("battery", "menu", "sel_lowpower", "Low Power Mode", "低电量模式", power, {"never": ("never", "永不使用"), "always": ("always on", "始终使用"), "battery": ("only when running on battery", "只在使用电池时")}),
        "optimized": switch("battery", "sw_optimized", "optimized battery charging, which protects the battery", "优化电池充电（保护电池）", power),
        "location": switch("privacy", "sw_location", "location services for the whole computer", "整台电脑的定位服务", place, "location", "location"),
        "autoTime": switch("datetime", "sw_autoTime", "setting the date and time automatically", "自动设置日期与时间", clock_page),
        "clock24": Control("datetime", None, "switch", "sw_24h", (True, False), {True: ("show the time in 24-hour format", "时间改用24小时制显示"), False: ("show the time in 12-hour format", "时间改用12小时制显示")}, clock_page, ("24-hour time", "24小时制")),
        "tz": one_of("datetime", "menu", "sel_tz", "the time zone", "时区", clock_page, {"la": ("Los Angeles", "洛杉矶"), "ny": ("New York", "纽约"), "london": ("London", "伦敦"), "sh": ("Shanghai", "上海"), "tokyo": ("Tokyo", "东京")}),
    }
    for i, name in devices.items():
        out[f"bt.{i}"] = Control("bluetooth", None, "button", f"bt_{i}", (True, False), {True: (f"connect {name} over Bluetooth", f"通过蓝牙连接{name}"), False: (f"disconnect {name}", f"断开{name}的连接")}, ("bluetooth", "蓝牙"), (name, name))
    for i, en, zh in (("mail", "Mail", "邮件"), ("calendar", "Calendar", "日历"), ("chat", "Chat", "聊天"), ("shop", "Marketly", "优选商城")):
        out[f"notif.{i}.allow"] = switch("notifications", f"sw_notif_{i}", f"notifications from {en}", f"“{zh}”的通知", notes, i)
        out[f"notif.{i}.style"] = one_of("notifications", "button", f"style_{i}_{{}}", f"the style of notifications from {en}", f"“{zh}”通知的样式", notes, {"banners": ("banners", "横幅"), "alerts": ("alerts", "提醒")}, i)
    for i, en, zh in (("weather", "Weather", "天气"), ("maps", "Maps", "地图"), ("calendar", "Calendar", "日历"), ("camera", "Camera Pro", "专业相机"), ("ride", "Rideshare", "打车")):
        out[f"locApps.{i}"] = Control("privacy", "location", "switch", f"sw_loc_{i}", (True, False), {True: (f"let {en} use the location", f"允许“{zh}”使用位置"), False: (f"do not let {en} use the location", f"不让“{zh}”使用位置")}, place, (en, zh), "location")
    return out


class World:
    def __init__(self, folder: Path):
        self.folder, self.name = folder, folder.name
        people, letters, talk, calendar, store, table, prefs, about = (json.loads((folder / f"{p}.json").read_text(encoding="utf-8")) for p in PARTS)
        self.lang, self.now, self.words, self.kinds, self.about = about["lang"], datetime.fromisoformat(about["now"]), about["words"], about["kinds"], about
        self.rng = random.Random(folder.name)
        self.today = self.now.date()
        self.people = {"me": people["me"]} | {p["id"]: p for p in people["people"]}
        self.mails = {m["id"]: m for m in letters["messages"]}
        self.labels = {i: name for i, name, _ in letters["labels"]}
        self.convs, self.messages = {c["id"]: c for c in talk["convs"]}, {m["id"]: m for m in talk["messages"]}
        self.events = {e["id"]: e for e in calendar["events"]}
        self.timed = [i for i, e in self.events.items() if not e["allDay"]]
        self.calendars = {i: name for i, name, _ in calendar["calendars"]}
        self.products = {p["id"]: p for p in store["products"]}
        self.cart, self.saved, self.deal = dict(store["front"]["cart"]), store["front"]["saved"], store["front"]["deal"][0]
        self.sheets = {s["name"]: s["cells"] for s in table["sheets"]}
        self.table = table["title"]
        self.prefs, self.devices = prefs["values"], dict(prefs["devices"])
        self.controls = controls(self.devices)

    def say(self, en: str, zh: str) -> str:
        return en if self.lang == "en" else zh

    def join(self, words: list[str]) -> str:
        return " and ".join(words) if self.lang == "en" else "和".join(words)

    def mail(self, i: str) -> str:
        m = self.mails[i]
        return self.say(f'the mail "{m["subject"]}" from {m["from"]["name"]}', f"{m['from']['name']}的邮件“{m['subject']}”")

    def event(self, i: str) -> str:
        e = self.events[i]
        return self.say(f'the event "{e["title"]}" on {day(e["date"], "en")}', f"{day(e['date'], 'zh')}的日程“{e['title']}”")

    def conv(self, i: str) -> str:
        c = self.convs[i]
        return self.say(f"the channel {c['name']}", f"频道“{c['name']}”") if c["kind"] == "channel" else self.say(f"the chat with {self.people[c['name']]['name']}", f"和{self.people[c['name']]['name']}的聊天")

    def product(self, i: str) -> str:
        return self.say(f'the "{self.products[i]["title"]}"', f"“{self.products[i]['title']}”")

    def kind(self, i: str) -> str:
        return self.kinds[self.products[i]["cat"]]

    def values(self, cells: dict[str, str]) -> dict[str, Any]:
        """What the cells show, with the formulas worked out as the page does."""
        out: dict[str, Any] = {}

        def value(ref: str) -> Any:
            raw = cells.get(ref, "")
            if raw.startswith("="):
                a, b = re.fullmatch(r"=SUM\((\w+):(\w+)\)", raw).groups()
                inside = [value(f"{chr(c)}{r}") for r in range(int(a[1:]), int(b[1:]) + 1) for c in range(ord(a[0]), ord(b[0]) + 1)]
                return round(sum(v for v in inside if isinstance(v, int | float)), 6)
            return float(raw) if NUMBER.fullmatch(raw) else raw

        for ref in cells:
            if cells[ref] != "":
                out[ref] = value(ref)
        return out

    def setting(self, name: str) -> Any:
        value: Any = self.prefs | {"dndUntil": "manual"}
        for part in name.split("."):
            value = value[part]
        return value

    def reachable(self, name: str) -> bool:
        """Some controls are only there, or only show their value, while another one is on."""
        needs = {"dndUntil": "dnd", "bt": "bluetooth", "locApps": "location"}.get(name.split(".")[0])
        if name.endswith(".style"):
            needs = name.removesuffix("style") + "allow"
        return needs is None or self.setting(needs) is True

    @cached_property
    def text(self) -> str:
        """Everything a request can be about."""
        who = lambda i: "me" if i == "me" else self.people[i]["name"]
        out = [f"NOW {day(self.today.isoformat(), 'en')}, {self.now.year}, {self.now:%H:%M}", "", "MAIL: id | folder | from | subject | labels | file", *(
            f"{m['id']} | {m['folder']} | {m['from']['name']} | {m['subject']} | {', '.join(self.labels[x] for x in m['labels'])} | {', '.join(a['name'] for a in m['attachments'])}\n    {' '.join(m['body'].split())}" for m in self.mails.values())]
        out += ["LABELS: " + ", ".join(f"{i} = {n}" for i, n in self.labels.items()), "", "CHAT"]
        for c in self.convs.values():
            out.append(f"{c['id']} = " + (f"channel {c['name']}" if c["kind"] == "channel" else f"private chat with {self.people[c['name']]['name']}"))
            for m in self.messages.values():
                if m["conv"] == c["id"]:
                    out += [f"    {m['id']} | {who(m['from'])} | {m['text']}", *(f"        answer by {who(t['from'])}: {t['text']}" for t in m["thread"])]
        out += ["", "CALENDARS: " + ", ".join(f"{i} = {n}" for i, n in self.calendars.items()), "EVENTS: id | day | time | title | calendar | place | notes", *(
            f"{e['id']} | {e['date']} {day(e['date'], 'en').split(',')[0]} | {'all day' if e['allDay'] else e['start'] + '-' + e['end']} | {e['title']} | {self.calendars[e['cal']]} | {e['location']} | {e['desc']}" for e in sorted(self.events.values(), key=lambda e: (e["date"], e["start"])))]
        out += ["", "SHOP: id | kind | title | price | stars | colors | sizes", *(
            f"{p['id']} | {self.kinds[p['cat']]} | {p['title']} | {p['price']} | {p['rating']} | {', '.join(c['name'] for c in p['colors'])} | {', '.join(map(str, p['sizes']))}{'' if p['stock'] else ' | sold out'}" for p in self.products.values()),
            "IN THE CART: " + ", ".join(f"{n} x {i}" for i, n in self.cart.items()), "SAVED FOR LATER: " + ", ".join(self.saved)]
        for name, cells in self.sheets.items():
            out += ["", f"SHEET {name}"]
            for r in range(1, 12):
                if row := [f"{c}{r}={cells[f'{c}{r}']}" for c in "ABCDE" if cells.get(f"{c}{r}")]:
                    out.append(" | ".join(row))
        out += ["", "SETTINGS: name = value now (possible values)", *(f"{n} = {self.setting(n)} ({c.label[0]}; {', '.join(map(str, c.values))})" for n, c in self.controls.items())]
        return "\n".join(out)
