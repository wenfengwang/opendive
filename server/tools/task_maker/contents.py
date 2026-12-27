"""Writes sets of contents for the web desktop: people, mail, a calendar, chats, a shop, a spreadsheet and settings.

    python -m task_maker contents 8 worlds --lang en --socket writer.sock

An open-weight model writes every text. This program decides when things happen, who writes to whom and what has to be mentioned
somewhere, puts it all into the format of closed_loop/static/world/data, and checks it. What fails is written again with another
seed. A folder can be shown with `WebApp(..., data=folder)`.
"""

import json
import random
import re
import tomllib
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from closed_loop.tasks_world.core import CJK, mentions

from .model import Model, Unfinished, listed, record, text
from .spoken import DAYS, MONTHS

HERE = Path(__file__).parent
PROMPTS = tomllib.loads((HERE / "prompts.toml").read_text(encoding="utf-8"))
ATTEMPTS = 6
HOLIDAYS = {"en": {"01-01": "New Year's Day", "02-14": "Valentine's Day", "10-31": "Halloween", "12-25": "Christmas Day"}, "zh": {"01-01": "元旦", "05-01": "劳动节", "10-01": "国庆节", "12-25": "圣诞节"}}
RELATIVE = re.compile(r"\b(today|tomorrow|tonight|next|this (week|month)|(mon|tues|wednes|thurs|fri|satur|sun)day)\b|今天|明天|后天|今晚|明晚|[本上下]周|周[一二三四五六日末]|星期", re.I)
SURNAMES = "王李张刘陈杨黄赵吴周徐孙马朱胡郭何高林罗郑梁谢宋唐许韩冯邓曹彭曾肖田董潘袁蔡蒋余于杜叶程魏苏吕丁任卢姚沈钟姜崔谭陆范汪廖石金韦贾夏付方邹熊白孟秦邱侯江尹薛雷龙黎史陶贺毛段郝顾龚邵武钱戴严莫孔常汤"
INITIALS = "AABBCCDDEEFFGGHHIIJJKKLLMMNNOOPPRRSSTTUVWYZ"
KINDS = [("headphones", "headphones", "耳机"), ("blender", "blender", "搅拌机"), ("kettle", "kettle", "水壶"), ("lamp", "lamp", "台灯"), ("shoe", "shoes", "鞋"),
         ("cable", "cable", "充电线"), ("coffee", "coffee", "咖啡"), ("phonedev", "phone case", "手机壳"), ("mouse", "mouse", "鼠标"), ("bag", "backpack", "背包"), ("watch", "watch", "手表"),
         ("speaker", "speaker", "音箱"), ("keyboard", "keyboard", "键盘"), ("camera", "camera", "相机"), ("monitor", "monitor", "显示器"), ("battery", "power bank", "充电宝"), ("box", "storage box", "收纳盒")]
SCENES = {
    "beach": ("a beach with a parasol", "撑着阳伞的沙滩"), "mountain": ("mountains with snow on top", "顶上有雪的山"), "forest": ("a forest", "树林"), "lake": ("a lake in front of hills", "山前的湖"), "city": ("tall buildings", "高楼"),
    "bridge": ("a bridge", "大桥"), "house": ("a house", "房子"), "garden": ("flowers along a white fence", "白栅栏边的花"), "snow": ("a snowman", "雪人"), "desert": ("a cactus in the desert", "沙漠里的仙人掌"), "boat": ("a sailing boat", "帆船"),
    "bike": ("a bicycle", "自行车"), "car": ("a car", "汽车"), "train": ("a train", "火车"), "plane": ("a plane", "飞机"), "cat": ("a cat", "猫"), "dog": ("a dog", "狗"), "bird": ("a bird on a branch", "树枝上的鸟"), "fish": ("a fish", "鱼"),
    "flower": ("one big flower", "一朵大花"), "cake": ("a cake with candles", "插着蜡烛的蛋糕"), "pizza": ("a pizza", "披萨"), "coffee": ("a cup of coffee", "一杯咖啡"), "fruit": ("a bowl of fruit", "一碗水果"), "book": ("an open book", "翻开的书"),
    "guitar": ("a guitar", "吉他"), "ball": ("a football", "足球"), "balloons": ("balloons", "气球"), "umbrella": ("an umbrella in the rain", "雨里的伞"), "tent": ("a tent at night", "夜里的帐篷"), "fireworks": ("fireworks", "烟花"), "tree": ("a single tree", "一棵树"),
}
PAINT = ["#1a73e8", "#0b8043", "#8e24aa", "#e37400", "#039be5", "#d50000", "#00897b", "#6d4c41", "#5e35b1", "#455a64", "#c62828", "#2e7d32", "#ad1457", "#37474f"]
CALENDARS = {"en": {"work": "Work", "personal": "Personal", "birthdays": "Birthdays", "holidays": "Holidays"}, "zh": {"work": "工作", "personal": "个人", "birthdays": "生日", "holidays": "节假日"}}
TIRED = {"en": ["Aura", "Lumina", "Volt", "Flux", "Nexus", "Zenith", "Vertex", "Apex", "Nova", "Pulse"], "zh": ["云迹", "星野", "极简", "晨光", "拾光", "悦享", "光年", "山野", "云端", "森系"]}
HOURS = ("one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve")
NUMERALS = "零一二三四五六七八九十"

World = dict[str, Any]


class Bad(Exception):
    pass


def day(date: str, lang: str, weekday: bool = True) -> str:
    d = datetime.fromisoformat(date)
    name = DAYS[lang][d.weekday()]
    if lang == "en":
        return (f"{name}, " if weekday else "") + f"{MONTHS[d.month - 1]} {d.day}"
    return f"{d.month}月{d.day}日" + (name if weekday else "")


def clock(hhmm: str, lang: str) -> str:
    h, m = map(int, hhmm.split(":"))
    if lang == "en":
        return f"{(h + 11) % 12 + 1}{f':{m:02d}' if m else ''} {'AM' if h < 12 else 'PM'}"
    part = "上午" if h < 12 else "下午" if h < 18 else "晚上"
    return f"{part}{(h + 11) % 12 + 1}点" + ("半" if m == 30 else f"{m}分" if m else "")


def span(start: str, end: str, lang: str) -> str:
    a, b = clock(start, lang), clock(end, lang)
    if lang == "en":
        return f"from {a[:-3] if a[-2:] == b[-2:] else a} to {b}"
    return f"{a}到{b[2:] if a[:2] == b[:2] else b}"


def says_time(words: str, hhmm: str, lang: str) -> bool:
    h, m = map(int, hhmm.split(":"))
    h12 = (h + 11) % 12 + 1
    if lang == "en":
        name = HOURS[h12 - 1]
        spelled = rf"\b({name} thirty|{name}-thirty|half past {name})\b" if m == 30 else rf"\b{name}\b(?!.(thirty|fifteen|forty))"
        return bool(re.search(rf"\b(0?{h}|{h12}){f':{m:02d}' if m else '(:00)?'}\s*([ap]\.?m\b|\b)", words, re.I) or re.search(spelled, words, re.I)) or (hhmm == "12:00" and "noon" in words.casefold())
    spoken = "两" if h12 == 2 else NUMERALS[h12] if h12 <= 10 else "十" + NUMERALS[h12 - 10]
    minute = {0: "", 30: "(半|三十)", 15: "一刻", 45: "三刻"}.get(m, f"{m}分?")
    return bool(re.search(rf"(?<![\d十])({h}|{h12}|{spoken})(:{m:02d}|点{minute}|点{m}分)", words)) if m else bool(re.search(rf"(?<![\d十])({h}|{h12}|{spoken})(:00|点(?!半|\d|[一二三四五]))", words))


def says_day(words: str, date: str, lang: str) -> bool:
    d = datetime.fromisoformat(date)
    if lang == "zh":
        return bool(re.search(rf"(?<!\d){d.month}月{d.day}[日号]", words))
    return bool(re.search(rf"\b{MONTHS[d.month - 1][:3]}[a-z]*\.? {d.day}(st|nd|rd|th)?\b|\b{d.day}(st|nd|rd|th)?( of)? {MONTHS[d.month - 1][:3]}", words, re.I))


def plain(words: str, lang: str, longest: int, name: str, empty: bool = False) -> str:
    words = words.strip()
    if not words and empty:
        return ""
    if not words or len(words) > longest:
        raise Bad(f"{name}: {len(words)} characters")
    if re.search(r"[\[\]{}<>]|\*\*|https?://", words):
        raise Bad(f"{name}: marks in {words[:40]!r}")
    if (lang == "en") == bool(CJK.search(words)):
        raise Bad(f"{name}: wrong language in {words[:40]!r}")
    return words


def different(names: list[str], what: str) -> None:
    keys = [" ".join(n.casefold().split()) for n in names]
    if len({*keys}) < len(keys):
        raise Bad(f"{what} appear twice: {sorted({k for k in keys if keys.count(k) > 1})}")


class Maker:
    def __init__(self, model: Model, reader: Model, lang: str, name: str, life: dict[str, str]):
        self.model, self.reader, self.lang, self.name, self.life = model, reader, lang, name, life
        self.rng = random.Random(name)
        self.say = PROMPTS[lang]
        self.tries: dict[str, list[str]] = {}
        date = datetime(2026, 1, 5) + timedelta(weeks=self.rng.randrange(104), days=self.rng.randrange(5))
        self.now = date + timedelta(minutes=self.rng.randrange(8 * 60, 18 * 60))

    def ask(self, part: str, schema: dict[str, Any], accept: Any, tokens: int = 6000, prompt: str | None = None, **values: Any) -> Any:
        """Asks until `accept` returns something instead of raising Bad."""
        tries = self.tries.setdefault(part, [])
        for attempt in range(ATTEMPTS):
            seed = random.Random(f"{self.name} {part} {attempt}").randrange(2**31)
            wanted = self.say[prompt or part].format(**values) + (self.say["again"].format(why="; ".join(tries)) if tries else "")
            try:
                return accept(self.model.ask(self.say["write"], wanted, schema, temperature=0.9, seed=seed, tokens=tokens))
            except (Bad, Unfinished) as problem:
                tries.append(str(problem) or type(problem).__name__)
        raise Bad(f"{self.name}: {part} failed {ATTEMPTS} times: {tries}")

    def invented(self, names: list[str]) -> None:
        """Another model points out what it knows to be real."""
        known = self.reader.ask(self.say["write"], self.say["real"].format(names="\n".join(names)), record(real=listed(text(60), 0, 20)), temperature=0, seed=1, tokens=800)["real"]
        if found := [n for n in names if n in known]:
            raise Bad(f"real names: {found}")

    @property
    def today(self) -> str:
        return day(self.now.date().isoformat(), self.lang) + (f", {self.now.year}" if self.lang == "en" else f"，{self.now.year}年")

    def date(self, days: int) -> str:
        return (self.now + timedelta(days=days)).date().isoformat()

    def cast(self) -> World:
        rng, lang = self.rng, self.lang
        letters = rng.sample(SURNAMES, 13) if lang == "zh" else rng.sample(INITIALS, 13)
        schema = record(
            people=listed(record(first=text(12, 1), last=text(14, 1), mailbox=text(20, 2), role=text(40, 1), side={"enum": ["work", "outside", "private"]}), 13),
            company=record(name=text(30, 2), domain=text(30, 4)), street=text(70, 8),
            senders=listed(record(name=text(30, 2), mailbox=text(20, 2), domain=text(30, 4), what=text(80, 2)), 9), spam=listed(record(name=text(30, 2), mailbox=text(20, 2), domain=text(30, 4)), 2),
            labels=listed(text(16, 2), 5), calendars=listed(text(18, 2), 2), channels=listed(record(name=text(14, 2), topic=text(60, 2)), 4),
            networks=listed(text(20, 3), 7), banners=listed(text(50, 4), 3))

        def accept(c: World) -> World:
            people = []
            sides = ["me", *["work"] * 7, *["outside"] * 2, *["private"] * 3]
            for i, (p, letter, side) in enumerate(zip(c["people"], letters, sides)):
                last = letter if lang == "zh" else p["last"].strip()
                first = p["first"].strip().removeprefix(last if lang == "zh" else " ")
                if lang == "en" and not first.upper().startswith(letter):
                    raise Bad(f"{first} does not start with {letter}")
                plain(first, lang, 14, "first name")
                box = re.sub(r"[^a-z0-9.]", "", p["mailbox"].lower()).strip(".") or f"user{i}"
                domain = re.sub(r"[^a-z0-9.-]", "", c["company"]["domain"].lower()) if side in ("me", "work") else rng.choice(["postbox.example", "mailhaus.example", "inbox.example"])
                people.append({"id": "me" if i == 0 else f"p{i:02d}", "name": last + first if lang == "zh" else f"{first} {last}", "first": last + first if lang == "zh" and len(first) == 1 else first,
                               "email": f"{box}@{domain}", "title": plain(p["role"], lang, 40, "role"), "side": side})
            different([p["name"] for p in people], "names")
            different([p["first"] for p in people], "first names")
            different([p["email"] for p in people], "mail addresses")
            different(c["labels"], "labels")
            different([x["name"] for x in c["channels"]] + c["networks"] + c["calendars"], "names of channels, networks and calendars")
            different([s["name"] for s in c["senders"]], "senders")
            self.invented([c["company"]["name"], *(s["name"] for s in c["senders"])])
            for s in c["senders"] + c["spam"]:
                plain(s["name"], lang, 30, "sender")
                s["email"] = re.sub(r"[^a-z0-9.-]", "", s["mailbox"].lower()) + "@" + re.sub(r"[^a-z0-9.-]", "", s["domain"].lower())
            return c | {"people": people}

        return self.ask("cast", schema, accept, letters=" ".join(letters), **self.life)

    def slots(self, count: int, taken: dict[str, list[tuple[int, int]]], first_day: int, last_day: int) -> list[World]:
        """Free times on different days, in half hours."""
        out: list[World] = []
        while len(out) < count:
            date = self.date(self.rng.randint(first_day, last_day))
            weekend = datetime.fromisoformat(date).weekday() > 4
            cal = "personal" if weekend else self.rng.choices(["work", "personal", "third", "fourth"], [6, 2, 1, 1])[0]
            start = 30 * (self.rng.randint(17, 33) if cal == "work" else self.rng.randint(18, 40) if weekend else self.rng.randint(35, 41))
            length = self.rng.choices([30, 60, 90, 120], [3, 5, 2, 1])[0]
            busy = taken.setdefault(date, [])
            if len(busy) < 3 and all(start >= b or start + length <= a for a, b in busy):
                busy.append((start, start + length))
                out.append({"date": date, "start": f"{start // 60:02d}:{start % 60:02d}", "end": f"{(start + length) // 60:02d}:{(start + length) % 60:02d}", "cal": cal})
        return sorted(out, key=lambda s: (s["date"], s["start"]))

    def about(self, cast: World) -> dict[str, str]:
        return self.who(cast["people"][0]["name"], cast["people"][0]["first"], cast["company"]["name"])

    def who(self, me: str, first: str, company: str) -> dict[str, str]:
        life = f"{self.life['job']} at {company} in {self.life['city']}" if self.lang == "en" else f"{self.life['city']}{company}的{self.life['job']}"
        return {"me": me, "first": first, "about": life, "today": self.today}

    def names(self, people: list[World]) -> str:
        return (", " if self.lang == "en" else "，").join(f"{p['name']} ({p['title']})" if self.lang == "en" else f"{p['name']}（{p['title']}）" for p in people)

    def events(self, cast: World) -> World:
        lang, people = self.lang, cast["people"][1:]
        ids = {p["name"]: p["id"] for p in people} | {p["first"]: p["id"] for p in people}
        monday = -self.now.weekday()
        taken: dict[str, list[tuple[int, int]]] = {}
        slots = self.slots(10, taken, monday, monday + 6) + self.slots(4, taken, monday + 7, monday + 13) + self.slots(2, taken, monday - 7, monday - 1)
        fresh = self.slots(3, taken, 1, 9)
        label = {**CALENDARS[lang], "third": cast["calendars"][0], "fourth": cast["calendars"][1]}
        shown = "\n".join(f"{i}. {day(s['date'], lang)}, {span(s['start'], s['end'], lang)}, {label[s['cal']]}" for i, s in enumerate(slots, 1))
        schema = record(events=listed(record(title=text(40, 2), place=text(40), guests=listed({"enum": [p["name"] for p in people if p["side"] != "private"]}, 0, 3), notes=text(120)), len(slots)),
                        new=listed(record(title=text(40, 2), place=text(40), by={"enum": [p["name"] for p in people]}), 3))

        def accept(e: World) -> World:
            different([x["title"] for x in e["events"] + e["new"]], "event titles")
            for x in e["events"] + e["new"]:
                x["title"], x["place"] = plain(x["title"], lang, 40, "event title"), plain(x["place"], lang, 40, "place", empty=True)
            timed = [x["title"] for x in e["events"] + e["new"] if re.search(r"\d\s*(am|pm)|\d:\d\d|\d点", x["title"], re.I) or RELATIVE.search(x["title"])]
            if len(timed) > 4 or sum(x["title"] in timed for x in e["new"]) > 1:
                raise Bad(f"a day or a time in the titles {timed}")
            out = []
            for i, (s, x) in enumerate(zip(slots, e["events"]), 1):
                if x["title"] in timed:
                    continue
                out.append({"id": f"e_{i:02d}", **s, "title": x["title"], "allDay": False, "repeat": "", "until": "", "location": x["place"], "organizer": "me", "rsvp": "yes", "notify": 10,
                            "guests": list(dict.fromkeys(ids[g] for g in x["guests"])) if s["cal"] == "work" else [], "desc": plain(x["notes"], lang, 160, "notes", empty=True)})
            return {"events": out, "new": [s | {"title": x["title"], "place": x["place"], "by": ids[x["by"]]} for s, x in zip(fresh, e["new"]) if x["title"] not in timed]}

        made = self.ask("events", schema, accept, slots=shown, people=self.names(people), new=3, **self.about(cast))
        friend = self.rng.choice([p for p in people if p["side"] != "outside"])
        whole = {"start": "", "end": "", "allDay": True, "repeat": "", "until": "", "location": "", "organizer": "me", "rsvp": "yes", "notify": 10, "guests": [], "desc": ""}
        made["events"].append({"id": "e_birthday", "date": self.date(self.rng.choice([1, 2, 4, 5])), "cal": "birthdays", "title": f"{friend['first']}'s birthday" if lang == "en" else f"{friend['name']}生日"} | whole)
        made["events"] += [{"id": f"e_holiday{i}", "date": f"{self.now.year}-{date}", "cal": "holidays", "title": title} | whole for i, (date, title) in enumerate(HOLIDAYS[lang].items(), 1)]
        return made

    def shop(self) -> World:
        lang, rng = self.lang, self.rng
        kinds = rng.sample(KINDS, 8)
        word = lambda k: k[1 if lang == "en" else 2]
        product = record(brand=text(16, 2), title=text(80, 4), price={"type": "number", "minimum": 3, "maximum": 9000}, colors=listed(text(16, 1), 0, 4), sizes=listed({"type": "integer", "minimum": 20, "maximum": 50}, 0, 5))
        made: list[World] = []

        def part(some: list[tuple[str, str, str]], number: int) -> list[World]:
            before = [p["brand"] for p in made]

            def accept(out: World) -> list[World]:
                kept, taken = [], {b.casefold() for b in before}
                for kind, group in zip(some, out["kinds"]):
                    fresh = [*{p["brand"].strip().casefold(): p for p in reversed(group["products"]) if p["brand"].strip().casefold() not in taken and len(p["title"]) <= (80 if lang == "en" else 34)}.values()][::-1][:4]
                    if len(fresh) < 4:
                        raise Bad(f"too few new brands or too long titles for {word(kind)}: {[p['brand'] for p in group['products']]}")
                    taken |= {p["brand"].strip().casefold() for p in fresh}
                    for n, p in enumerate(fresh, 1):
                        title, brand = plain(p["title"], lang, 80, "product title"), p["brand"].strip()
                        if not title.casefold().startswith(brand.casefold()):
                            title = f"{brand} {title}"
                        price = float(p["price"]) if p["price"] % 1 or p["price"] > 200 else p["price"] - 0.01
                        colors = [{"id": f"c{i}", "name": plain(c, lang, 16, "color")} for i, c in enumerate(dict.fromkeys(p["colors"]), 1)]
                        old = round(price * rng.choice([1.15, 1.25, 1.4]), 2) if rng.random() < 0.5 else None
                        kept.append({"id": f"p_{kind[0]}{n}", "cat": kind[0], "brand": brand, "title": title, "price": round(price, 2), "old": old, "rating": rng.choice([3.6, 3.9, 4.1, 4.2, 4.3, 4.4, 4.5, 4.6, 4.7, 4.8]),
                                     "reviews": rng.randint(40, 30000), "free": rng.random() < 0.7, "stock": n < 3 or rng.random() < 0.85, "icon": kind[0], "color": rng.choice(PAINT), "keywords": f"{word(kind)} {title}".lower(),
                                     "colors": colors if len(colors) > 1 else [], "sizes": sorted({*p["sizes"]}) if kind[0] == "shoe" else [], "reviewList": []})
                different([p["title"] for p in kept], "products")
                self.invented([p["brand"] for p in kept])
                return kept

            schema = record(kinds=listed(record(products=listed(product, 5)), len(some)))
            letters = rng.sample(sorted({*INITIALS}), 20)
            lines = [f"{i}. {word(k)}" + (f" (the five brands start with {', '.join(letters[5 * i - 5 : 5 * i])})" if lang == "en" else "") for i, k in enumerate(some, 1)]
            return self.ask(f"shop {number}", schema, accept, prompt="shop", kinds="\n".join(lines), n=5, before=(", " if lang == "en" else "、").join([*before, *rng.sample(TIRED[lang], 5)]))

        for number in range(2):
            made += part(kinds[4 * number : 4 * number + 4], number + 1)
        for p in rng.sample([p for p in made if not p["sizes"]], 16):
            p["colors"] = []
        simple = [p["id"] for p in made if p["stock"] and not p["colors"] and not p["sizes"]]
        rng.shuffle(simple)
        return {"products": made, "kinds": {k[0]: word(k) for k in kinds}, "cart": [[p, rng.choice([1, 1, 2, 3])] for p in simple[:3]], "saved": simple[3:5], "deal": simple[-1]}

    def sheet(self, cast: World) -> World:
        lang = self.lang
        number = {"type": "number", "minimum": 0, "maximum": 200000}
        schema = record(title=text(30, 2), first=record(name=text(12, 2), corner=text(14, 1), periods=listed(text(14, 1), 3), total=text(14, 1), rows=listed(record(label=text(26, 1), numbers=listed(number, 3)), 8), sum=text(14, 1)),
                        second=record(name=text(12, 2), heads=listed(text(16, 1), 5), rows=listed(listed(text(26), 5), 9)))

        def accept(s: World) -> World:
            a, b = s["first"], s["second"]
            different([a["name"], b["name"]], "sheets")
            different([r["label"] for r in a["rows"]], "rows")
            different([r[0] for r in b["rows"]], "rows of the list")
            different(b["heads"], "heads")
            different([a["corner"], *a["periods"], a["total"]], "heads")
            for t in (s["title"], a["name"], a["corner"], b["name"], *(r["label"] for r in a["rows"])):
                plain(t, lang, 30, "table text")
            show = lambda v: str(int(v)) if float(v) == int(v) else str(round(v, 2))
            one = {"A1": a["corner"], **{f"{c}1": p for c, p in zip("BCD", a["periods"])}, "E1": a["total"], "A11": a["sum"]}
            for i, r in enumerate(a["rows"], 2):
                one |= {f"A{i}": r["label"], **{f"{c}{i}": show(v) for c, v in zip("BCD", r["numbers"])}, f"E{i}": f"=SUM(B{i}:D{i})"}
            two = {f"{c}{i}": v.strip() for i, row in enumerate([b["heads"], *b["rows"]], 1) for c, v in zip("ABCDE", row) if v.strip()}
            return {"title": s["title"], "sheets": [{"name": a["name"], "cells": one}, {"name": b["name"], "cells": two}]}

        return self.ask("sheet", schema, accept, **self.about(cast))

    def when(self, time: datetime) -> str:
        date, hhmm = time.date().isoformat(), time.strftime("%H:%M")
        return f"{day(date, self.lang)}, {clock(hhmm, self.lang)}" if self.lang == "en" else f"{day(date, self.lang)}{clock(hhmm, self.lang)}"

    def fact(self, what: str, values: World) -> World:
        """Something that has to be mentioned: how the model is told, and how it is found again."""
        lang = self.lang
        if what == "event":
            place = self.say["at"].format(place=values["place"]) if values["place"] else ""
            words = self.say["event"].format(title=values["title"], day=day(values["date"], lang), span=span(values["start"], values["end"], lang), place=place)
            there = lambda t: says_day(t, values["date"], lang) and says_time(t, values["start"], lang) and says_time(t, values["end"], lang)
        elif what == "number":
            words, value = self.say["number"].format(**values), values["value"]
            there = lambda t: mentions(t.replace(values["period"], " ").replace(values["label"], " ").replace(",", ""), value) and mentions(t, values["label"]) and mentions(t, values["period"])
        else:
            words, n = self.say["buy"].format(**values), values["n"]
            count = {"en": ["", "one", "two", "three", "four"], "zh": ["", "一", "两", "三", "四"]}[lang][n]
            there = lambda t: mentions(t, values["brand"]) and (mentions(t, str(n)) or mentions(t, count))
        return {"what": what, "words": words, "there": there, "values": values}

    def told(self, fact: World, words: str) -> None:
        """The words hold what has to be mentioned, and another model finds the same in them."""
        if not fact["there"](words):
            raise Bad(f"does not say that {fact['words']}")
        v = fact["values"]
        asked = self.say["found_" + fact["what"]].format(message=words, **v)
        if fact["what"] == "event":
            clocks = {"type": "string", "pattern": r"^\d{2}:\d{2}$"}
            schema, right = record(day={"type": "string", "pattern": r"^\d{2}-\d{2}$"}, start=clocks, end=clocks), {"day": v["date"][5:], "start": v["start"], "end": v["end"]}
        else:
            schema, right = record(number={"type": "integer"}), {"number": int(v["value"] if fact["what"] == "number" else v["n"])}
        if (found := self.reader.ask(self.say["write"], asked, schema, temperature=0, seed=1, tokens=100)) != right:
            raise Bad(f"not clear that {fact['words']}; a reader finds {found}")

    def sound(self, words: str, sent: datetime) -> None:
        """The program shows when something was sent, so the text does not."""
        hhmm = sent.strftime("%H:%M")
        if sent.minute % 15 and says_time(words, hhmm, self.lang) or re.match(r"\W*(\w+day|\d+月\d+日)[^.!?。！？]{0,16}\d+[:点]", words):
            raise Bad(f"says when it was sent: {words[:40]!r}")
        if mentions(words, self.say["question"][:12]):
            raise Bad(f"repeats the instruction: {words[:40]!r}")

    def letters(self, cast: World, part: str, some: list[World]) -> list[World]:
        """The texts of these mails."""
        lang, say, me, labels = self.lang, self.say, cast["people"][0], cast["labels"]
        item = record(subject=text(80, 2), body=text(900, 10), file=text(50), label={"enum": ["", *labels]})

        def line(n: int, s: World) -> str:
            what = say["says"].format(fact=s["fact"]["words"]) if "fact" in s else s["what"]
            who = s.get("to") or s["from"]
            role = who.get("title") or who.get("what")
            name = who["name"] + ("" if not role else f" ({role})" if lang == "en" else f"（{role}）")
            return say["to" if "to" in s else "from"].format(n=n, who=name, when=self.when(s["time"]), what=what, me=me["name"])

        def accept(out: World) -> list[World]:
            for s, m in zip(some, out["mails"]):
                m["subject"], m["body"] = plain(m["subject"], lang, 80, "subject"), re.sub(r"\n{3,}", "\n\n", plain(m["body"], lang, 900, "body"))
                if "fact" in s:
                    self.told(s["fact"], m["subject"] + "\n" + m["body"])
                if "check" in s:
                    s["check"](m)
                if "to" in s or "title" in s["from"]:
                    self.sound(m["body"], s["time"])
                if "to" not in s and re.search(rf"({re.escape(me['first'])}|{re.escape(me['name'])})\W*$", m["body"], re.I):
                    raise Bad(f"signed with the name of {me['first']}")
            different([m["subject"] for m in out["mails"]], "subjects")
            return out["mails"]

        for s in some:
            if s["folder"] == "spam":
                s["from"].setdefault("what", "spam")
        return self.ask(part, record(mails=listed(item, len(some))), accept, prompt="mail", n=len(some), slots="\n".join(line(i, s) for i, s in enumerate(some, 1)),
                        labels=(", " if lang == "en" else "、").join(labels), **self.about(cast))

    def mail(self, cast: World, facts: list[tuple[str, World]]) -> World:
        lang, rng, say = self.lang, self.rng, self.say
        by = {p["id"]: p for p in cast["people"]}
        me, people = cast["people"][0], cast["people"][1:]
        slots: list[World] = [{"from": by[pid], "fact": fact, "folder": "inbox"} for pid, fact in facts]
        topics = rng.sample(say["person"], 12)
        slots += [{"from": p, "what": t, "folder": f} for p, t, f in zip(rng.sample(people, 11), topics, ["inbox"] * 8 + ["archive"] * 2 + ["trash"])]
        slots += [{"from": s, "what": say["machine_mail"].format(what=f"{s['what']}, {t}" if lang == "en" else f"{s['what']}，{t}"), "folder": f}
                  for s, t, f in zip(rng.sample(cast["senders"], 9), rng.sample(say["machine"], 8) + ["…"], ["inbox"] * 8 + ["archive"])]
        slots += [{"from": s, "what": say["spam"], "folder": "spam"} for s in cast["spam"]]
        slots += [{"from": me, "to": p, "what": say["sent"].format(first=me["first"], what=t), "folder": "sent"} for p, t in zip(rng.sample(people, 2), rng.sample(say["person"], 2))]
        rng.shuffle(slots)
        time = self.now
        for s in slots:
            time -= timedelta(minutes=rng.randint(25, 700))
            if not 6 <= time.hour <= 22:
                time -= timedelta(hours=(time.hour - 21) % 24, minutes=rng.randint(0, 59))
            s["time"] = time
        labels = cast["labels"]
        parts = [slots[i : i + 5] for i in range(0, len(slots), 5)]
        with ThreadPoolExecutor(len(parts)) as pool:
            texts = [m for part in pool.map(lambda n, some: self.letters(cast, f"mail {n}", some), range(1, len(parts) + 1), parts) for m in part]
        different([m["subject"] for m in texts], "subjects")
        messages, number = [], 0
        for s, m in zip(slots, texts):
            number += 1
            sent = s["folder"] == "sent"
            kind = {"pdf": "pdf", "jpg": "image", "jpeg": "image", "png": "image", "xlsx": "sheet", "csv": "sheet"}.get(m["file"].rsplit(".", 1)[-1].lower(), "doc")
            files = [{"name": m["file"].strip(), "size": f"{rng.randint(20, 900)} KB", "kind": kind}] if "." in m["file"] and s["folder"] != "spam" else []
            messages.append({"id": f"s{number:02d}" if sent else f"n{number:02d}", "from": {k: s["from"][k] for k in ("id", "name", "email", "title") if k in s["from"]}, "to": [(s["to"] if sent else me)["email"]],
                             "time": s["time"].strftime("%Y-%m-%dT%H:%M"), "folder": s["folder"], "read": sent or s["folder"] != "inbox" or rng.random() < 0.6, "starred": False,
                             "labels": [f"l{labels.index(m['label']) + 1}"] if m["label"] and s["folder"] in ("inbox", "archive") and rng.random() < 0.6 else [], "attachments": files, "subject": m["subject"], "body": m["body"]})
            if "fact" in s:
                s["fact"]["values"]["told"] = {"app": "mail", "id": messages[-1]["id"]}
        return {"messages": messages, "labels": [[f"l{i}", name, PAINT[i]] for i, name in enumerate(labels, 1)]}

    def texts(self, cast: World, c: World, slots: list[World]) -> list[World]:
        """The messages of one conversation, or some more of them."""
        lang, say, me = self.lang, self.say, cast["people"][0]
        person = next((p for p in cast["people"] if p["id"] == c["name"]), None)
        known = f"{person['name']} ({person['title']})" if person and lang == "en" else f"{person['name']}（{person['title']}）" if person else ""
        lines = [say["direct"].format(first=me["first"], who=known) if person else say["channel"].format(name=c["name"], topic=c["topic"])]
        for n, s in enumerate(slots, 1):
            what = say["says"].format(fact=s["fact"]["words"]) if "fact" in s else say["question"] if "question" in s else ""
            lines.append(say["under"].format(n=n, who=s["from"]["name"], k=s["under"]) if "under" in s else say["message"].format(n=n, who=s["from"]["name"], when=self.when(s["time"])) + (f": {what}" if what else ""))

        def accept(out: World) -> list[World]:
            for s, t in zip(slots, out["texts"]):
                s["text"] = plain(t["text"], lang, 220, "message")
                if "fact" in s:
                    self.told(s["fact"], s["text"])
                if "time" in s:
                    self.sound(s["text"], s["time"])
            different([s["text"] for s in slots], "messages")
            return slots

        item = record(who={"enum": [*dict.fromkeys(s["from"]["name"] for s in slots)]}, text=text(220, 1))
        return self.ask(f"chat {c['id']}", record(texts=listed(item, len(slots))), accept, prompt="chat", slots="\n".join(lines), **self.about(cast))

    def chat(self, cast: World, facts: list[tuple[str, World]]) -> World:
        lang, rng, say = self.lang, self.rng, self.say
        me, people = cast["people"][0], cast["people"][1:]
        by = {p["id"]: p for p in cast["people"]}
        work = [p for p in people if p["side"] == "work"]
        tellers = list(dict.fromkeys(pid for pid, _ in facts))
        others = [p["id"] for p in rng.sample(people, 12) if p["id"] not in tellers]
        convs = [{"id": f"ch_{i}", "kind": "channel", "name": c["name"].strip().lower().replace(" ", "-"), "members": rng.randint(5, 40), "topic": c["topic"]} for i, c in zip(("general", "b", "c", "d"), cast["channels"])]
        convs += [{"id": f"dm_{pid}", "kind": "dm", "name": pid, "members": 2, "topic": ""} for pid in [*tellers, *others][:6]]
        def talk(c: World) -> list[World]:
            """One conversation. What its last message has to say, and which one asks something, is decided here."""
            luck = random.Random(f"{self.name} {c['id']}")
            person = by.get(c["name"])
            told = [f for pid, f in facts if c["id"] == f"dm_{pid}"]
            count = luck.randint(2, 3) if person else 5 if c["id"] == "ch_general" else 3
            speakers = [luck.choice([me, person]) if i < count - 1 and not told else person for i in range(count)] if person else luck.sample(work, count - 1) + [luck.choice(work)]
            time, slots = self.now - timedelta(days=luck.randint(1, 3), hours=luck.randint(0, 5)), []
            for i, who in enumerate(speakers):
                time = min(time + timedelta(minutes=luck.randint(3, 500)), self.now - timedelta(minutes=8 * (count - i)))
                slots.append({"conv": c["id"], "from": who, "time": time} | ({"fact": told[0]} if told and i == count - 1 else {}) | ({"question": True} if not person and i == count - 2 else {}))
            if not person:
                slots += [{"under": count - 1, "from": who} for who in luck.sample([p for p in work if p is not speakers[-2]], luck.randint(0, 2))]
            return self.texts(cast, c, slots)

        with ThreadPoolExecutor(len(convs)) as pool:
            talks = [*pool.map(talk, convs)]
        messages, i = [], 0
        for s in (s for slots in talks for s in slots):
            if "under" in s:
                messages[-2]["thread"].append({"from": s["from"]["id"], "text": s["text"]})
                continue
            i += 1
            fans = {rng.choice(["thumbsup", "tada", "heart", "pray"]): [p["id"] for p in rng.sample(work, rng.randint(1, 4))]} if s["conv"].startswith("ch_") and rng.random() < 0.25 else {}
            messages.append({"id": f"c{i:02d}", "conv": s["conv"], "from": s["from"]["id"], "time": s["time"].strftime("%Y-%m-%dT%H:%M"), "text": s["text"], "reactions": fans, "image": None, "thread": []} | ({"question": True} if s.get("question") else {}))
            if "fact" in s:
                s["fact"]["values"]["told"] = {"app": "chat", "id": f"c{i:02d}", "conv": s["conv"]}
        for c in convs:
            theirs = [m for m in messages if m["conv"] == c["id"]]
            c["unread"] = rng.choice([0, 0, 1, 2]) if theirs[-1]["from"] != "me" and c["id"] != "ch_general" else 0
        return {"convs": convs, "messages": messages, "incoming": [], "replies": {}}

    def notes(self, cast: World, events: World, chat: World) -> World:
        """What the person might write: appointments of their own, other titles and notes for events, answers in the channels."""
        lang, rng = self.lang, self.rng
        by = {p["id"]: p["name"] for p in cast["people"]}
        mine = rng.sample([e for e in events["events"] if not e["allDay"]], 8)
        asked = rng.sample([m for m in chat["messages"] if m["conv"].startswith("ch_") and m["from"] != "me"], 6)
        lines = [f"{i}. {e['title']}" for i, e in enumerate(mine, 1)] + [f"{i}. {by[m['from']]}: {m['text']}" for i, m in enumerate(asked, 1)]
        plan = record(title=text(40, 2), start={"enum": [f"{h:02d}:{m}" for h in range(7, 22) for m in ("00", "30")]}, minutes={"enum": [30, 60, 90, 120]})
        schema = record(plans=listed(plan, 12), titles=listed(text(40, 2), 4), notes=listed(text(80, 2), 4), answers=listed(text(80, 2), 6))

        def accept(n: World) -> World:
            timeless = lambda title: 1 < len(title) <= (40 if lang == "en" else 14) and not RELATIVE.search(title) and not re.search(r"\d|周末|weekend", title, re.I)
            there = {e["title"].casefold() for e in events["events"]}
            n["plans"] = [*{p["title"].strip().casefold(): p | {"title": p["title"].strip()} for p in n["plans"] if timeless(p["title"].strip()) and p["title"].strip().casefold() not in there}.values()]
            short = lambda words: not re.search(r"\d", plain(words, lang, 200, "note")) and len(words) <= (70 if lang == "en" else 26)
            titles = {e["id"]: t.strip() for e, t in zip(mine, n["titles"]) if timeless(t.strip()) and t.strip().casefold() not in there}
            notes = {e["id"]: t.strip() for e, t in zip(mine[4:], n["notes"]) if short(t)}
            answers = {m["id"]: t.strip() for m, t in zip(asked, n["answers"]) if short(t)}
            if len(n["plans"]) < 6 or len(titles) < 2 or len(notes) < 2 or len(answers) < 3:
                raise Bad(f"days, times, numbers or titles that are there already: {[p['title'] for p in n['plans']]}, {n['titles']}, {n['notes']}, {n['answers']}")
            different([*titles.values(), *notes.values(), *answers.values()], "titles and notes")
            return {"plans": n["plans"], "titles": titles, "notes": notes, "answers": answers}

        return self.ask("notes", schema, accept, titled="\n".join(lines[:4]), noted="\n".join(f"{i}. {e['title']}" for i, e in enumerate(mine[4:], 1)), asked="\n".join(lines[8:]), **self.about(cast))

    def settings(self, cast: World) -> World:
        rng, lang, me = self.rng, self.lang, cast["people"][0]
        nets = [[f"w{i}", name.strip(), i % 3 != 2, "" if i < 3 else f"{rng.choice(['river', 'copper', 'maple', 'tulip'])}{rng.randint(100, 999)}"] for i, name in enumerate(cast["networks"])]
        flip = lambda usual, share=0.35: usual if rng.random() > share else not usual
        values = {"network": "w0", "known": ["w0", "w1", "w2"], "wifi": flip(True, 0.15), "bluetooth": flip(True), "bt": {"buds": flip(True), "keys": flip(False)}, "dnd": flip(False, 0.25), "volume": 10 * rng.randint(1, 9), "mute": flip(False, 0.25),
                  "alertVolume": 10 * rng.randint(1, 9), "startup": flip(True), "brightness": 10 * rng.randint(2, 9), "autoBright": flip(True), "nightShift": flip(False), "nsSchedule": rng.choice(["off", "off", "sunset", "custom"]),
                  "appearance": rng.choice(["light", "light", "light", "dark", "auto"]), "notif": {a: {"allow": flip(True, 0.25), "style": rng.choice(["banners", "banners", "alerts"])} for a in ("mail", "calendar", "chat", "shop")}, "lowPower": rng.choice(["never", "never", "always", "battery"]), "optimized": flip(True), "location": flip(True, 0.2),
                  "locApps": {k: flip(True) for k in ("weather", "maps", "calendar", "camera", "ride")}, "previews": rng.choice(["always", "always", "whenUnlocked", "never"]), "clock24": flip(lang == "zh"), "autoTime": flip(True),
                  "tz": rng.choice(["la", "ny", "london", "sh", "tokyo"])}
        name = me["first"]
        words = {"en": (cast["company"]["name"], f"{name}'s Laptop", f"{name}'s Earbuds", "Desk Keyboard"), "zh": (cast["company"]["name"], f"{name}的笔记本", f"{name}的耳机", "桌面键盘")}[lang]
        return {"account": words[0], "laptop": words[1], "devices": [["buds", words[2]], ["keys", words[3]]], "known": nets[:3], "networks": nets[3:], "values": values}

    def arriving(self, made: World) -> None:
        """Adds mails and messages that come in while somebody works. Their senders and chats are not those a request points to."""
        lang, rng = self.lang, random.Random(f"{self.name} arriving")
        me, people = made["people"]["me"], {p["id"]: p for p in made["people"]["people"]}
        letters, talk, told = made["mail"]["messages"], made["chat"], made["world"]
        busy = {f["told"].get("conv") for f in (*told["new_events"], told["number"], told["buy"])}
        senders = sorted({m["from"]["name"] for m in letters})
        slots = []
        for c in rng.sample([c for c in talk["convs"] if c["id"] not in busy], 4):
            spoke = sorted({m["from"] for m in talk["messages"] if m["conv"] == c["id"]} - {"me"})
            slots.append((c, people[c["name"] if c["kind"] == "dm" else rng.choice(spoke)]))
        lines = [self.say["message_in" if c["kind"] == "channel" else "message_to"].format(n=n, who=f"{p['name']} ({p['title']})" if lang == "en" else f"{p['name']}（{p['title']}）", name=c["name"], topic=c["topic"]) for n, (c, p) in enumerate(slots, 1)]
        letter = record(name=text(30, 2), mailbox=text(20, 2), domain=text(30, 4), subject=text(80, 2), body=text(400, 10))
        schema = record(mails=listed(letter, 3), texts=listed(record(who={"enum": [*dict.fromkeys(p["name"] for _, p in slots)]}, text=text(160, 1)), 4))

        def accept(out: World) -> World:
            different([m["name"] for m in out["mails"]] + senders, "senders")
            self.invented([m["name"] for m in out["mails"]])
            for m in out["mails"]:
                m["name"], m["subject"], m["body"] = plain(m["name"], lang, 30, "sender"), plain(m["subject"], lang, 80, "subject"), plain(m["body"], lang, 400, "body")
            for t in out["texts"]:
                t["text"] = plain(t["text"], lang, 160, "message")
            different([t["text"] for t in out["texts"]], "messages")
            return out

        got = self.ask("arriving", schema, accept, senders=("、" if lang == "zh" else ", ").join(senders), slots="\n".join(lines), **self.who(me["name"], told["first_names"]["me"], made["settings"]["account"]))
        clean = lambda s: re.sub(r"[^a-z0-9.-]", "", s.lower())
        made["mail"]["messages"] += [{"id": f"a{i:02d}", "from": {"name": m["name"], "email": f"{clean(m['mailbox'])}@{clean(m['domain'])}"}, "to": [me["email"]], "time": None, "folder": "later", "read": False, "starred": False, "labels": [], "attachments": [],
                                      "subject": m["subject"], "body": m["body"]} for i, m in enumerate(got["mails"], 1)]
        talk["incoming"] = [{"id": f"in_{i}", "conv": c["id"], "from": p["id"], "text": t["text"]} for i, ((c, p), t) in enumerate(zip(slots, got["texts"]), 1)]

    def photos(self, who: dict[str, str]) -> World:
        """A photo library. Some photos are not in the album yet that they belong to."""
        lang, rng = self.lang, random.Random(f"{self.name} photos")
        schema = record(albums=listed(text(24, 2), 5), photos=listed(record(scene={"enum": [*SCENES]}, title=text(40, 2), album={"type": "integer", "minimum": 1, "maximum": 5}), 20))

        def accept(out: World) -> World:
            different(out["albums"], "albums")
            different([p["title"] for p in out["photos"]], "titles of photos")
            for t in [*out["albums"], *(p["title"] for p in out["photos"])]:
                if re.search(r"\d", plain(t, lang, 40, "title")):
                    raise Bad(f"a number in {t}")
            if len({p["album"] for p in out["photos"]}) < 4 or len({p["scene"] for p in out["photos"]}) < 10:
                raise Bad("the same album or the same scene too often")
            return out

        got = self.ask("photos", schema, accept, scenes=", ".join(SCENES), interests=self.life["interests"], **who)
        loose = rng.sample(range(20), 9)
        days = sorted(rng.sample(range(2, 420), 20))
        made = [{"id": f"ph{i:02d}", "scene": p["scene"], "title": p["title"].strip(), "date": self.date(-days[i]), "albums": [] if i in loose else [f"al{p['album']}"]} for i, p in enumerate(got["photos"])]
        return {"albums": [{"id": f"al{i}", "name": n.strip()} for i, n in enumerate(got["albums"], 1)], "photos": made, "belongs": {f"ph{i:02d}": f"al{got['photos'][i]['album']}" for i in loose}}

    def world(self) -> World:
        rng = self.rng
        cast = self.cast()
        with ThreadPoolExecutor(3) as pool:
            events, shop, sheet = (f.result() for f in [pool.submit(self.events, cast), pool.submit(self.shop), pool.submit(self.sheet, cast)])
        first = sheet["sheets"][0]["cells"]
        row, col = rng.randint(2, 9), rng.choice("BCD")
        old = float(first[f"{col}{row}"])
        value = old
        while value == old:
            value = round(old * rng.uniform(0.7, 1.4) + rng.randint(1, 9))
        workers = [p["id"] for p in cast["people"] if p["side"] == "work"]
        number = {"label": first[f"A{row}"], "period": first[f"{col}1"], "value": str(int(value)), "cell": f"{col}{row}", "sheet": sheet["sheets"][0]["name"], "by": rng.choice(workers)}
        wanted = rng.choice([p for p in shop["products"] if p["stock"] and p["id"] not in [x for x, _ in shop["cart"]] and not p["colors"] and not p["sizes"]] or [p for p in shop["products"] if p["stock"]])
        buy = {"product": wanted["id"], "brand": wanted["brand"], "word": shop["kinds"][wanted["cat"]], "n": rng.randint(1, 3), "first": cast["people"][0]["first"], "by": rng.choice([p["id"] for p in cast["people"] if p["side"] == "private"])}
        facts = [(e["by"], self.fact("event", e)) for e in events["new"]] + [(number["by"], self.fact("number", number)), (buy["by"], self.fact("buy", buy))]
        rng.shuffle(facts)
        in_chat: list[tuple[str, World]] = []
        for pid, fact in facts:
            if len(in_chat) < 2 and pid not in [p for p, _ in in_chat]:
                in_chat.append((pid, fact))
        with ThreadPoolExecutor(2) as pool:
            mail, chat = (f.result() for f in [pool.submit(self.mail, cast, [f for f in facts if f not in in_chat]), pool.submit(self.chat, cast, in_chat)])

        words = self.notes(cast, events, chat)
        lang, me = self.lang, cast["people"][0]
        simple = [p["id"] for p in shop["products"] if p["stock"]]
        rng.shuffle(simple)
        tiles = [[k, w.capitalize(), w] for k, w in rng.sample(sorted(shop["kinds"].items()), 4)]
        deal = next(p for p in shop["products"] if p["id"] == shop["deal"])
        post = cast["street"].split()[-1]
        front = {"city": f"{self.life['city'].split(',')[0]} {post}", "street": cast["street"], "heroes": cast["banners"], "tiles": tiles, "deal": [deal["id"], round(deal["price"] * 0.8, 2)], "picks": simple[:8], "others": simple[8:12], "cart": shop["cart"], "saved": shop["saved"], "bought": simple[12]}
        colors = dict(zip(("work", "personal", "third", "fourth", "birthdays", "holidays"), ["#1a73e8", "#0b8043", "#8e24aa", "#e37400", "#039be5", "#d50000"]))
        names = {**CALENDARS[lang], "third": cast["calendars"][0], "fourth": cast["calendars"][1]}
        files = [{"id": f"f_{m['id']}", "parent": "root", "kind": a["kind"], "name": a["name"], "owner": "me", "modified": m["time"], "size": a["size"], "starred": False, "trashed": False, "shared": [], "access": "restricted"} for m in mail["messages"] for a in m["attachments"]]
        person = lambda p: {k: p[k] for k in ("id", "name", "email", "title")}
        made = {
            "people": {"me": {k: me[k] for k in ("id", "name", "email")}, "people": [person(p) for p in cast["people"][1:]]},
            "mail": mail, "chat": chat, "calendar": {"events": events["events"], "calendars": [[k, names[k], c] for k, c in colors.items()]}, "shop": {"front": front, "products": shop["products"]},
            "sheet": sheet, "settings": self.settings(cast), "drive": {"files": files, "quota": {"used": 2.1, "total": 15}},
            "world": {"name": self.name, "lang": lang, "now": self.now.strftime("%Y-%m-%dT%H:%M"), "life": self.life, "first_names": {p["id"]: p["first"] for p in cast["people"]}, "new_events": events["new"], "number": number, "buy": buy, "kinds": shop["kinds"], "words": words,
                      "writer": self.model.name, "reader": self.reader.name, "tries": self.tries},
        }
        self.arriving(made)
        made["photos"] = self.photos(self.about(cast))
        return made


def lives(model: Model, lang: str, folder: Path) -> list[dict[str, str]]:
    path = folder / f"lives-{lang}.json"
    if not path.exists():
        say = PROMPTS[lang]
        schema = record(lives=listed(record(job=text(60, 2), workplace=text(100, 2), city=text(40, 2), interests=text(100, 2)), 40))
        path.write_text(json.dumps(model.ask(say["write"], say["lives"].format(n=40), schema, temperature=0.9, seed=1, tokens=8000)["lives"], ensure_ascii=False, indent=1), encoding="utf-8")
    return json.loads(path.read_text(encoding="utf-8"))


def write(model: Model, reader: Model, lang: str, count: int, out: Path, at_once: int) -> None:
    out.mkdir(parents=True, exist_ok=True)
    known = lives(model, lang, out)

    def one(i: int) -> str:
        name = f"{lang}{i:03d}"
        folder = out / name
        if (folder / "world.json").exists():
            return f"{name}: is there"
        try:
            made = Maker(model, reader, lang, name, known[i % len(known)]).world()
        except Bad as problem:
            return f"{name}: {problem}"
        folder.mkdir(exist_ok=True)
        for part, value in made.items():
            (folder / f"{part}.json").write_text(json.dumps(value, ensure_ascii=False, indent=1), encoding="utf-8")
        return f"{name}: written, {sum(map(len, made['world']['tries'].values()))} parts were written again"

    with ThreadPoolExecutor(at_once) as pool:
        for line in pool.map(one, range(count)):
            print(line, flush=True)
