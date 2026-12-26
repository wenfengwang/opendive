"""One set of contents: what is there, how things are called, and all of it as text for the model that reads."""

import json
import random
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import cached_property
from pathlib import Path
from typing import Any

from . import spoken
from .contents import SCENES, day

PARTS = ("people", "mail", "chat", "calendar", "shop", "sheet", "settings", "photos", "world")
ON = ("on", "off")
NUMBER = re.compile(r"-?\d+(\.\d+)?")


@dataclass(frozen=True)
class Control:
    """`rect` may hold {} for the value. `said` has how things are at a value, `label` is the name on the screen, both in English and Chinese."""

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
            return w.say(f"{self.said[0][0]} is at about {spoken.number(want, 'en')} percent", f"{self.said[0][1]}在百分之{spoken.number(want, 'zh')}左右")
        return self.said[want][w.lang == "zh"]


def switch(page: str, rect: str, label: tuple[str, str], on: tuple[str, str], off: tuple[str, str], search: tuple[str, str], sub: str | None = None, found: str | None = None) -> Control:
    return Control(page, sub, "switch", rect, (True, False), {True: on, False: off}, search, label, found)


def one_of(page: str, how: str, rect: str, label: tuple[str, str], search: tuple[str, str], values: dict[str, tuple[str, str]], sub: str | None = None, found: str | None = None) -> Control:
    return Control(page, sub, how, rect, tuple(values), values, search, label, found)


def slider(page: str, rect: str, label: tuple[str, str], what: tuple[str, str], search: tuple[str, str]) -> Control:
    return Control(page, None, "slider", rect, tuple(range(0, 101, 10)), {0: what}, search, label)


def controls(devices: dict[str, str]) -> dict[str, Control]:
    sound, screen, power, clock_page = ("sound", "声音"), ("displays", "显示器"), ("battery", "电池"), ("date", "日期")
    notes, night, place, quiet = ("notifications", "通知"), ("night shift", "夜览"), ("location", "定位"), ("do not disturb", "勿扰")
    out = {
        "wifi": switch("wifi", "sw_wifi", ("Wi-Fi", "无线局域网"), ("Wi-Fi is on", "无线局域网开着"), ("Wi-Fi is off", "无线局域网关着"), ("wi-fi", "无线局域网")),
        "bluetooth": switch("bluetooth", "sw_bluetooth", ("Bluetooth", "蓝牙"), ("Bluetooth is on", "蓝牙开着"), ("Bluetooth is off", "蓝牙关着"), ("bluetooth", "蓝牙")),
        "previews": one_of("notifications", "menu", "sel_previews", ("Show previews", "显示预览"), notes,
                           {"always": ("notifications always show a preview of what is in them", "通知里总是能看到内容预览"), "whenUnlocked": ("notifications show a preview of what is in them only while the computer is unlocked", "只有电脑解锁时，通知里才能看到内容预览"),
                            "never": ("the previews in notifications are gone, they never show what a message says", "通知里不再出现内容预览")}),
        "volume": slider("sound", "vol", ("Output volume", "输出音量"), ("the volume of the computer", "电脑的音量"), sound),
        "mute": switch("sound", "sw_mute", ("Mute", "静音"), ("the computer is muted, without touching the volume", "电脑静音了，音量本身没动"), ("the computer is no longer muted", "电脑不再静音"), sound),
        "alertVolume": slider("sound", "alertvol", ("Alert volume", "提示音量"), ("the volume of the alert sounds", "提示音的音量"), sound),
        "startup": switch("sound", "sw_startup", ("Play sound on startup", "启动时播放声音"), ("the computer plays its sound when it starts up", "电脑开机时会响一声"), ("the computer makes no sound any more when it starts up", "电脑开机时不再响那一声"), sound),
        "dnd": switch("focus", "sw_dnd", ("Do Not Disturb", "勿扰模式"), ("Do Not Disturb is on", "勿扰模式开着"), ("Do Not Disturb is off", "勿扰模式关着"), quiet),
        "dndUntil": one_of("focus", "menu", "sel_dnd_until", ("Turn off", "关闭时间"), quiet,
                           {"hour": ("Do Not Disturb, which is on now, ends by itself in an hour", "正开着的勿扰模式一小时后自动结束"), "evening": ("Do Not Disturb, which is on now, ends by itself this evening", "正开着的勿扰模式到今晚自动结束"),
                            "tomorrow": ("Do Not Disturb, which is on now, ends by itself tomorrow morning", "正开着的勿扰模式到明天早上自动结束"), "manual": ("Do Not Disturb stays on until it is turned off by hand", "勿扰模式一直开着，等手动关")}),
        "appearance": one_of("appearance", "card", "ap_{}", ("Appearance", "外观"), ("appearance", "外观"),
                             {"light": ("the whole system has its light look", "整个系统是浅色的"), "dark": ("the whole system has its dark look", "整个系统是深色的"), "auto": ("the system changes between its light and dark look by itself with the time of day", "系统按时间自己在浅色和深色之间换")}),
        "brightness": slider("displays", "bright", ("Brightness", "亮度"), ("the brightness of the screen", "屏幕的亮度"), screen),
        "autoBright": switch("displays", "sw_autoBright", ("Automatically adjust brightness", "自动调节亮度"), ("the screen adjusts its brightness to the light in the room by itself", "屏幕会随环境光自己调亮度"), ("the screen no longer adjusts its brightness by itself", "屏幕不再自己调亮度"), screen),
        "nightShift": switch("displays", "sw_nightshift", ("Turn on until tomorrow", "开启直到明天"), ("Night Shift, the warmer colors for the eyes, is on right now, until tomorrow", "夜览（屏幕颜色变暖）现在就开着，到明天为止"), ("Night Shift, the warmer colors, is off right now", "夜览（屏幕颜色变暖）现在关着"), night, "nightshift", "nightshift"),
        "nsSchedule": one_of("displays", "menu", "sel_ns_schedule", ("Schedule", "时间表"), night,
                             {"off": ("Night Shift, the warmer colors, has no schedule any more", "夜览（屏幕颜色变暖）不再定时开启"), "sunset": ("Night Shift, the warmer colors, comes on by itself every day from sunset to sunrise", "夜览（屏幕颜色变暖）每天从日落到日出自动开启"),
                              "custom": ("Night Shift, the warmer colors, has a custom schedule", "夜览（屏幕颜色变暖）的定时改成自定义")}, "nightshift", "nightshift"),
        "lowPower": one_of("battery", "menu", "sel_lowpower", ("Low Power Mode", "低电量模式"), power,
                           {"never": ("Low Power Mode never comes on", "低电量模式永远不启用"), "always": ("Low Power Mode is always on, plugged in or not", "低电量模式一直启用，不管有没有插电"), "battery": ("Low Power Mode is on only while the computer runs on its battery", "只有用电池的时候才启用低电量模式")}),
        "optimized": switch("battery", "sw_optimized", ("Optimized battery charging", "优化电池充电"), ("the computer charges in the gentle way that makes the battery last longer (optimized charging)", "电脑用保护电池的方式充电（优化充电）"),
                            ("the computer no longer uses the gentle way of charging (optimized charging)", "电脑不再用保护电池的方式充电（优化充电）"), power),
        "location": switch("privacy", "sw_location", ("Location Services", "定位服务"), ("the location services of the whole computer are on", "整台电脑的定位服务开着"), ("the location services of the whole computer are off, for every application", "整台电脑的定位服务关着，所有应用都用不了"), place, "location", "location"),
        "autoTime": switch("datetime", "sw_autoTime", ("Set time and date automatically", "自动设置日期与时间"), ("the computer sets its date and time by itself", "电脑自动对准日期和时间，不用手动调"), ("the computer no longer sets its date and time by itself", "电脑不再自动对准日期和时间"), clock_page),
        "clock24": switch("datetime", "sw_24h", ("24-hour time", "24小时制"), ("the clock in the corner shows the time the twenty-four-hour way, without AM and PM", "时钟用二十四小时制"), ("the clock in the corner shows the time with AM and PM, not the twenty-four-hour way", "时钟用十二小时制，分上午下午"), clock_page),
        "tz": one_of("datetime", "menu", "sel_tz", ("Time zone", "时区"), clock_page, {k: (f"the time zone of the computer is that of {en}", f"电脑的时区是{zh}") for k, en, zh in (("la", "Los Angeles", "洛杉矶"), ("ny", "New York", "纽约"), ("london", "London", "伦敦"), ("sh", "Shanghai", "上海"), ("tokyo", "Tokyo", "东京"))}),
    }
    for i, name in devices.items():
        out[f"bt.{i}"] = Control("bluetooth", None, "button", f"bt_{i}", (True, False), {True: (f"{name} is connected over Bluetooth", f"{name}已通过蓝牙连上"), False: (f"{name} is disconnected, Bluetooth itself stays on", f"{name}断开了，蓝牙本身还开着")}, ("bluetooth", "蓝牙"), (name, name))
    for i, en, zh in (("mail", "Mail", "邮件"), ("calendar", "Calendar", "日历"), ("chat", "Chat", "聊天"), ("shop", "Marketly", "优选商城")):
        out[f"notif.{i}.allow"] = switch("notifications", f"sw_notif_{i}", (en, zh), (f"the application {en} may send notifications", f"“{zh}”这个应用可以发通知"), (f"the application {en} sends no notifications any more", f"“{zh}”这个应用不再发通知"), notes, i)
        out[f"notif.{i}.style"] = one_of("notifications", "button", f"style_{i}_{{}}", ("Alert style", "提醒样式"), notes,
                                         {"banners": (f"notifications of the application {en} appear as banners, which go away by themselves", f"“{zh}”这个应用的通知用横幅，过一会儿自己消失"), "alerts": (f"notifications of the application {en} appear as alerts, which stay until they are closed", f"“{zh}”这个应用的通知用提醒，不关就一直在")}, i)
    for i, en, zh in (("weather", "Weather", "天气"), ("maps", "Maps", "地图"), ("calendar", "Calendar", "日历"), ("camera", "Camera Pro", "专业相机"), ("ride", "Rideshare", "打车")):
        out[f"locApps.{i}"] = switch("privacy", f"sw_loc_{i}", (en, zh), (f"the application {en} may use the location", f"“{zh}”这个应用可以用位置信息"), (f"the application {en} may not use the location any more, others still can", f"“{zh}”这个应用不能再用位置信息，别的应用照旧"), place, "location", "location")
    return out


def without_numbers(name: str) -> str:
    """Nobody reads out the number of an invoice."""
    short = re.sub(r"\s{2,}", " ", re.sub(r"[#№(（]*[A-Za-z]{0,4}-?\d[\d,./-]{2,}\w*[)）]*", "", name)).strip(" -:：，,")
    return short if len(short) > 5 else name


def setting(values: dict[str, Any], name: str) -> Any:
    for part in name.split("."):
        values = values[part]
    return values


class World:
    def __init__(self, folder: Path):
        self.folder, self.name = folder, folder.name
        people, letters, talk, calendar, store, table, prefs, library, about = (json.loads((folder / f"{p}.json").read_text(encoding="utf-8")) for p in PARTS)
        self.lang, self.now, self.words, self.kinds, self.about = about["lang"], datetime.fromisoformat(about["now"]), about["words"], about["kinds"], about
        self.rng, self.brief, self.called = random.Random(folder.name), None, {}
        # {id: the clues a request names this thing by}, see clues.py. Without them a thing gets its full name.
        self.by: dict[str, list[str]] = {}
        self.today = self.now.date()
        self.people = {"me": people["me"]} | {p["id"]: p for p in people["people"]}
        self.mails = {m["id"]: m for m in letters["messages"] if m["folder"] != "later"}
        self.labels = {i: name for i, name, _ in letters["labels"]}
        # As the list shows them, the newest first.
        self.inbox = sorted((m for m in self.mails if self.mails[m]["folder"] == "inbox"), key=lambda m: self.mails[m]["time"], reverse=True)
        self.convs, self.messages = {c["id"]: c for c in talk["convs"]}, {m["id"]: m for m in talk["messages"]}
        self.events = {e["id"]: e for e in calendar["events"]}
        self.timed = [i for i, e in self.events.items() if not e["allDay"]]
        self.calendars = {i: name for i, name, _ in calendar["calendars"]}
        self.products = {p["id"]: p for p in store["products"]}
        self.cart, self.saved, self.deal = dict(store["front"]["cart"]), store["front"]["saved"], store["front"]["deal"][0]
        self.tiles = {k: word for k, _, word in store["front"]["tiles"]}
        self.sheets = {s["name"]: s["cells"] for s in table["sheets"]}
        self.table = table["title"]
        self.prefs, self.devices = prefs["values"], dict(prefs["devices"])
        self.controls = controls(self.devices)
        self.photos, self.albums, self.loose = {p["id"]: p for p in library["photos"]}, {a["id"]: a["name"] for a in library["albums"]}, library["belongs"]

    def say(self, en: str, zh: str) -> str:
        return en if self.lang == "en" else zh

    def join(self, words: list[str]) -> str:
        return " and ".join(words) if self.lang == "en" else "和".join(words)

    def far_down(self, mail: str) -> bool:
        """Whether a mail can only be seen after scrolling."""
        m = self.mails[mail]
        return sum(x["folder"] == m["folder"] and x["time"] > m["time"] for x in self.mails.values()) > 11

    def away(self, date: str, start: str) -> int:
        """How many more inputs it takes to see this time in the calendar."""
        monday = self.today - timedelta(days=self.today.weekday())
        return abs((datetime.fromisoformat(date).date() - monday).days // 7) + 2 * (not "08" <= start < "17")

    def briefly(self, alone: bool, i: str = "") -> bool:
        """Whether a request names a thing by less than its full name, which only works if no other thing fits. The same thing keeps its name."""
        if not alone or self.brief is None:
            return False
        out = self.called.get(i, self.brief.random() < 0.6)
        if i:
            self.called[i] = out
        return out

    def mail(self, i: str) -> str:
        m = self.mails[i]
        who, about = m["from"]["name"], without_numbers(m["subject"])
        by = self.by.get(i) or (["from"] if self.briefly(sum(x["from"]["name"] == who for x in self.mails.values()) == 1, i) else ["from", "about"])
        if "about" not in by:
            return self.say(f"the mail from {who}", f"{who}发来的邮件")
        return self.say(f'the mail "{about}"' + (f" from {who}" if "from" in by else ""), (f"{who}发来的" if "from" in by else "") + f"邮件“{about}”")

    def event(self, i: str) -> str:
        e = self.events[i]
        by = self.by.get(i) or (["title"] if self.briefly(sum(x["title"] == e["title"] for x in self.events.values()) == 1, i) else ["title", "day"])
        en = [f'the event "{e["title"]}"' if "title" in by else "the event", f"on {spoken.date(e['date'], 'en')}" if "day" in by else "", f"at {spoken.time(e['start'], 'en')}" if "hour" in by else ""]
        zh = [spoken.date(e["date"], "zh") if "day" in by else "", spoken.time(e["start"], "zh") if "hour" in by else ""]
        return self.say(" ".join(filter(None, en)), "".join(zh) + ("的" if any(zh) else "") + (f"日程“{e['title']}”" if "title" in by else "那个日程"))

    def message(self, i: str) -> str:
        m = self.messages[i]
        who, c = self.people[m["from"]]["name"], self.convs[m["conv"]]
        text = "" if "about" not in self.by.get(i, ["about"]) else self.say(f' ("{m["text"]}")', f"（“{m['text']}”）")
        if c["kind"] == "dm":
            return self.say(f"what {who} wrote in the private chat{text}", f"{who}私聊发来的那条消息{text}")
        return self.say(f"what {who} wrote in the channel {c['name']}{text}", f"频道“{c['name']}”里{who}那条消息{text}")

    def conv(self, i: str) -> str:
        c = self.convs[i]
        return self.say(f"the channel {c['name']}", f"频道“{c['name']}”") if c["kind"] == "channel" else self.say(f"the chat with {self.people[c['name']]['name']}", f"和{self.people[c['name']]['name']}的聊天")

    def photo(self, i: str) -> str:
        p = self.photos[i]
        if self.briefly(sum(x["scene"] == p["scene"] for x in self.photos.values()) == 1, i):
            return self.say(f"the photo that shows {SCENES[p['scene']][0]}", f"拍了{SCENES[p['scene']][1]}的那张照片")
        return self.say(f'the photo "{p["title"]}"', f"照片“{p['title']}”")

    def product(self, i: str) -> str:
        p = self.products[i]
        if self.briefly(sum((x["brand"], x["cat"]) == (p["brand"], p["cat"]) for x in self.products.values()) == 1, i):
            return self.say(f"the {p['brand']} {self.kind(i)}", f"{p['brand']}的{self.kind(i)}")
        return self.say(f'the "{self.products[i]["title"]}"', f"“{self.products[i]['title']}”")

    def kind(self, i: str) -> str:
        return self.kinds[self.products[i]["cat"]]

    def search(self, i: str, route: str) -> str:
        """What is typed to find a product. A route in quotation marks is the words themselves."""
        if route.startswith('"'):
            return route[1:-1]
        return self.kind(i) if route.startswith("kind") else self.products[i]["brand"].lower()

    def finds(self, i: str, words: str) -> bool:
        """Whether the shop shows a product for these words, by the rule of results() in shop.html."""
        known, words = self.products[i]["keywords"], words.lower().strip()
        return bool(words) and (words in known or all(word in known for word in words.split()))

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
        return setting(self.prefs | {"dndUntil": "manual"}, name)

    def needed(self, name: str) -> str | None:
        """Some controls are only there, or only show their value, while another one is on."""
        return name.removesuffix("style") + "allow" if name.endswith(".style") else {"dndUntil": "dnd", "bt": "bluetooth", "locApps": "location"}.get(name.split(".")[0])

    def reachable(self, name: str) -> bool:
        other = self.needed(name)
        return other is None or self.setting(other) is True

    @cached_property
    def text(self) -> str:
        """Everything a request can be about."""
        who = lambda i: "me" if i == "me" else self.people[i]["name"]
        monday = self.today - timedelta(days=self.today.weekday())
        weeks = [f"{name} {monday + timedelta(days=7 * n)} to {monday + timedelta(days=7 * n + 6)}" for n, name in ((-1, "last week"), (0, "this week"), (1, "next week"), (2, "the week after next, 下下周,"))]
        out = [f"NOW {day(self.today.isoformat(), 'en')}, {self.now.year}, {self.now:%H:%M}", f"WEEKS begin on Monday: {'; '.join(weeks)}", "", "MAIL, the newest first, which is on top of the list: id | folder | from | subject | labels | file", *(
            f"{m['id']} | {m['folder']} | {m['from']['name']} | {m['subject']} | {', '.join(self.labels[x] for x in m['labels'])} | {', '.join(a['name'] for a in m['attachments'])}\n    {' '.join(m['body'].split())}" for m in sorted(self.mails.values(), key=lambda m: m["time"], reverse=True))]
        out += ["LABELS: " + ", ".join(f"{i} = {n}" for i, n in self.labels.items()), "", "CHAT"]
        for c in self.convs.values():
            out.append(f"{c['id']} = " + (f"channel {c['name']}" if c["kind"] == "channel" else f"private chat with {self.people[c['name']]['name']}"))
            for m in self.messages.values():
                if m["conv"] == c["id"]:
                    out += [f"    {m['id']} | {who(m['from'])} | {m['text']}", *(f"        answer by {who(t['from'])}: {t['text']}" for t in m["thread"])]
        out += ["", "CALENDARS: " + ", ".join(f"{i} = {n}" for i, n in self.calendars.items()), "EVENTS: id | day | time | title | calendar | place | notes", *(
            f"{e['id']} | {e['date']} {day(e['date'], 'en').split(',')[0]} | {'all day' if e['allDay'] else e['start'] + '-' + e['end']} | {e['title']} | {self.calendars[e['cal']]} | {e['location']} | {e['desc']}" for e in sorted(self.events.values(), key=lambda e: (e["date"], e["start"])))]
        out += ["", "KINDS OF PRODUCTS: " + ", ".join(f"{i} = {n}" for i, n in self.kinds.items()), "SHOP: id | kind | title | price | stars | colors | sizes", *(
            f"{p['id']} | {self.kinds[p['cat']]} | {p['title']} | {p['price']} | {p['rating']} | {', '.join(c['name'] for c in p['colors'])} | {', '.join(map(str, p['sizes']))}{'' if p['stock'] else ' | sold out'}" for p in self.products.values()),
            "IN THE CART: " + ", ".join(f"{n} x {i}" for i, n in self.cart.items()), "SAVED FOR LATER: " + ", ".join(self.saved)]
        for name, cells in self.sheets.items():
            out += ["", f"SHEET {name}"]
            for r in range(1, 12):
                if row := [f"{c}{r}{f' ({cells[f'{c}1']})' if r > 1 and c != 'A' else ''} = {cells[f'{c}{r}']}" for c in "ABCDEF" if cells.get(f"{c}{r}")]:
                    out.append(" | ".join(row))
        out += ["", "ALBUMS: " + ", ".join(f"{i} = {n}" for i, n in self.albums.items()), "PHOTOS: id | title | what it shows | day | albums", *(
            f"{p['id']} | {p['title']} | {SCENES[p['scene']][0]} | {p['date']} | {', '.join(self.albums[a] for a in p['albums'])}" for p in self.photos.values())]
        out += ["", "SETTINGS: name = value now; what each value means"]
        for n, c in self.controls.items():
            means = f"0 to 100: {c.said[0][0]}" if c.how == "slider" else "; ".join(f"{v}: {c.said[v][0]}" for v in c.values)
            out.append(f"{n} = {self.setting(n)}; {means}")
        return "\n".join(out)
