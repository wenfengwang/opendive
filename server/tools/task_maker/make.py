"""Makes tasks for sets of contents: a program picks what has to change, one model says it, another has to understand it.

    python -m task_maker tasks worlds tasks.jsonl --each 20 --writer writer.sock --reader reader.sock

What is picked may share no kind of change with our own practice and test tasks. The model that reads sees only the request and the
contents, and has to name exactly the changes that were picked; otherwise the request is written again, and after a few tries dropped.
"""

import json
import random
import re
import tomllib
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import suppress
from copy import copy
from pathlib import Path
from typing import Any

from closed_loop.tasks_world import calendar as cal
from closed_loop.tasks_world.core import CJK, mentions, tok
from task_pool.facts import Facts

from . import clues, spoken
from .contents import HERE, Bad, says_time
from .kinds import held_out, kinds
from .model import Model, Unfinished, listed, record, text
from .operations import OPERATIONS, in_words
from .tasks import APPS, Row, merged, missing
from .world import World

SAY = tomllib.loads((HERE / "requests.toml").read_text(encoding="utf-8"))
TRIES = 4
# How often a thing that others resemble is named by just what tells it from them.
ALIKE = 0.85
# Words that fit more other things than this do not speak of the thing at all.
MANY = 4
# Nobody calls the computer by their own name.
MYSELF = {"en": r"({name}|(Mr|Mrs|Ms|Miss|Dr|Doctor|Professor)\.? {family})\b", "zh": "{name}|{family}(老师|医生|大夫|护士|律师|教授|经理|师傅|老板|总|工|姐|哥)"}
ACTS = {"en": r" (that |who )?(bought|wants?|sent|ordered|asked|said|needs|has|had|gave)\b", "zh": "(买|发|说|订|寄|送|让)"}
BUYS, CART = {"en": r"\b(buy|order|purchase)", "zh": "买|下单"}, {"en": r"\b(cart|basket|later)\b", "zh": "购物车|稍后|以后"}
LABELS, FOLDER = {"en": r"label|\btag|\bmark|\bflag", "zh": "标|打上|贴"}, {"en": "folder", "zh": "文件夹"}
ONE_DAY = {"en": r"\b(only|just|alone|single|nothing (but|except)|by itself|day view|one day|(whole|full|entire) (day|screen|page))\b", "zh": "只|单独|单看|就看|光看|日视图|[那这]一天|当天|一整天|整天"}
# What makes a new event sound as if it were in the calendar already.
THERE = {"en": r"\b(move|reschedule|push|shift|postpone)\b[^.,;!?]{{0,14}}{title}", "zh": "[把将][^，。；！？]{{0,6}}{title}[^，。；！？]{{0,4}}[挪改移调换推]"}
EDITS = {"en": r"\b(add|update|change|set|pin|edit)\b[^,.]{0,40}\b(description|topic|member count|members|people|info|introduction)", "zh": "置顶|(加上|加个|加一?下|添加|更新|改成|改为|换成|设置?)[^，。]{0,12}(简介|介绍|说明|人数|公告|多少人)|(简介|介绍|说明|人数)[^，。]{0,8}(更新|加上|改)"}
CALLS = {"en": r"(hey|hi|ok|okay)?,? ?({names}), ", "zh": "(嘿|哎|喂|那个)?[，,]?([\u4e00-\u9fff]{{1,3}}(师傅|老师|经理|医生|哥|姐|总|工|叔|阿姨|老板)|({names})[啊呀哎]?)[，,]"}
ALOUD = {"en": r"\b(tell me|let me (know|hear))\b|\bread (it |them |that )?(out|to me)", "zh": "告诉我|跟我说|说给我|念给我|念一下"}
PAGES = ("wifi", "bluetooth", "notifications", "sound", "focus", "general", "appearance", "displays", "battery", "privacy", "datetime")
FIRST_CONVERSATION, CALENDARS = "ch_general", ("week", "week", "month", "day", "month")
# How many changes a task asks for, and whether it starts where the first of them is made.
SIZES = [(1, True, 35), (1, False, 30), (2, True, 10), (2, False, 15), (3, False, 7), (4, False, 3)]
# The share of the tasks that take about so many inputs or fewer. Longer requests are thrown away more often, so more of them are picked.
LENGTHS = [(1, 20), (3, 38), (10, 37), (99, 5)]
OPS = {"mail_move": 5, "mail_label": 5, "mail_open": 1.5, "mail_file": 1, "mail_folder": 2, "mail_all": 1, "mail_next": 1, "mail_find": 1, "event_new": 6, "event_title": 2, "event_notes": 2, "calendar_shown": 1.5, "calendar_to": 3, "event_open": 1.5,
       "chat_answer": 4, "chat_open": 1, "chat_thread": 2, "chat_find": 2, "chat_unread": 2, "chat_details": 1, "cart": 7, "saved_for_later": 3, "shop_look": 4, "product_open": 1.5, "shop_page": 1, "cell": 7, "percent": 1, "sheet_open": 1, "setting": 10, "settings_page": 2, "photo_open": 4, "photo_album": 5, "album_open": 1}
# What tells that a request comes back to a thing it has named, and that the first thing is asked for by itself.
WAYS = {"refers": {"en": r"\b(it|its|them|their|those|these|that|this|the same|there|ones?)\b", "zh": "它|那里|那儿|里面|那[一几两三]?[封个张条件项天些行只款]|这[一几两三]?[封个张条件项天些行只款]|同一|[这那]俩"},
        "later": {"en": r"[.?!…]\s+\w", "zh": r"[。？！…]\s*\w"}}


class Picker:
    def __init__(self, w: World, seed: int, app: str | None = None):
        self.w, self.rng, self.app = w, random.Random(f"{w.name} {seed}"), app
        self.held, self.dropped = held_out(), Counter[str]()
        self.choices = {name: op.choices(w) for name, op in OPERATIONS.items()}
        self.used: set[str] = set()

    def change(self, apps: tuple[str, ...], look: bool) -> Row | None:
        """One change that is not a kind of our practice or test tasks."""
        names = [n for n in OPS if OPERATIONS[n].app in apps and (look or not OPERATIONS[n].look) and self.choices[n]]
        if not names:
            return None
        name = self.rng.choices(names, [OPS[n] for n in names])[0]
        op = OPERATIONS[name]
        if name == "setting":
            controls = sorted({c["name"] for c in self.choices[name]})
            group = self.rng.choice(sorted({".".join([c.split(".")[0], *c.split(".")[2:]]) for c in controls}))
            args = self.rng.choice([c for c in self.choices[name] if ".".join([c["name"].split(".")[0], *c["name"].split(".")[2:]]) == group])
        else:
            args = self.rng.choice(self.choices[name])
        change = self.routed({"op": name, "args": args})
        if shared := kinds(op.goal(self.w, **args)) & self.held.keys():
            self.dropped.update(shared)
            return None
        return change

    def told(self) -> list[Row]:
        """The changes whose details stand in a mail or a chat."""
        about = self.w.about
        options = [{"op": "event_new", "args": {k: e[k] for k in ("title", "date", "start", "end")}, "read": e["told"]} for e in about["new_events"]]
        options += [{"op": "cell", "args": {k: n[k] for k in ("sheet", "cell", "value")}, "read": n["told"]} for n in (about["number"], *about.get("numbers", []))]
        there = {*self.w.cart, *self.w.saved, self.w.deal}
        return options + [{"op": "cart", "args": {"product": b["product"], "color": "", "size": 0, "count": b["n"]}, "read": b["told"]} for b in (about["buy"], *about.get("buys", [])) if b["product"] not in there]

    def routed(self, change: Row) -> Row | None:
        """With one way to do it, and with what tells each thing from all others, or None if nothing does. `like` has the things it is easily taken for."""
        by: dict[str, list[str]] = {}
        if "read" in change:
            like = {c["read"]["id"] for c in self.told() if c["op"] == change["op"] and c["read"] != change["read"] and (teller(self.w, c) == teller(self.w, change) or clues.near(c["args"].get("title", "a"), change["args"].get("title", "b"), self.w.lang))}
        else:
            like = set()
            for kind, i in clues.things(change):
                ways = clues.ways(self.w, kind, i)
                if not ways:
                    return None
                alike = [way for way in ways if way[1]]
                names, others = self.rng.choice(alike if alike and self.rng.random() < ALIKE else ways)
                by[i] = [*names]
                like |= {*others}
        return change | {"route": self.way(change["op"], OPERATIONS[change["op"]].routes(self.w, **change["args"]))} | ({"by": by} if by else {}) | ({"like": sorted(like)} if like else {})

    def way(self, op: str, routes: list[str]) -> str:
        return self.rng.choice(routes)

    def together(self, size: int) -> list[Row] | None:
        w, rng = self.w, self.rng
        if size > 1 and not self.app and rng.random() < 0.3:
            first = self.routed(rng.choice(self.told()))
        else:
            first = self.change((self.app,) if self.app else APPS, size == 1)
        if first is None:
            return None
        changes = [first]
        apps = [OPERATIONS[changes[0]["op"]].app]
        if size > 1 and rng.random() < 0.45:
            apps.append(rng.choice([a for a in APPS if a != apps[0]]))
        while len(changes) < size:
            last = len(changes) == size - 1
            here = apps[0] if len(apps) == 1 or len(changes) < size // 2 else apps[1]
            change = self.change((here,), last and rng.random() < 0.5)
            if change is None or merged(w, [*changes, change]) is None or not self.agree(changes, change):
                return None
            changes.append(change)
        # Night Shift, a menu or a thread that was just used is closed by the next step, so the order can stay as it was picked.
        return changes

    def agree(self, changes: list[Row], new: Row) -> bool:
        """Some changes put another one out of reach. One mail can be labelled and also opened or archived, and nothing else twice."""
        w = self.w
        for old in changes:
            hidden = {c["args"]["calendar"] for c in (old, new) if c["op"] == "calendar_shown"}
            if hidden & {w.events[c["args"]["event"]]["cal"] for c in (old, new) if "event" in c["args"]}:
                return False
            if old["op"] == new["op"] and ({old["args"].get("title", 0)} & {new["args"].get("title", 1)} or {old["args"].get("message", 0)} & {new["args"].get("message", 1)}):
                return False
            if old["op"] == new["op"] == "cell" and old["args"]["sheet"] == new["args"]["sheet"] and old["args"]["cell"][0] == new["args"]["cell"][0] and "=" in old["args"]["value"][:1] + new["args"]["value"][:1]:
                return False
            if OPERATIONS[old["op"]].goal(w, **old["args"]).get("set", {}).keys() & OPERATIONS[new["op"]].goal(w, **new["args"]).get("set", {}).keys():
                return False
            if old["op"] == new["op"] == "setting":
                a, b = (c["args"]["name"] for c in (old, new))
                if w.needed(a) == b or w.needed(b) == a:
                    return False
            talks = [{c["args"].get("conversation"), c.get("read", {}).get("conv"), w.messages[c["args"]["message"]]["conv"] if "message" in c["args"] else None} - {None} for c in (old, new)]
            if "chat_unread" in (old["op"], new["op"]) and talks[0] & talks[1]:
                return False
            lists = [{c["args"]["list"], *["archive"] * (c["args"]["to"] == "archive")} if c["op"] == "mail_all" else {c["args"].get("to"), f"label:{c['args'].get('label')}"} for c in (old, new)]
            mails = [mails_of(w, c) for c in (old, new)]
            if "mail_all" in (old["op"], new["op"]) and (lists[0] & lists[1] or mails[0] & mails[1]):
                return False
            if "mail_next" in (old["op"], new["op"]) and mails[0] & mails[1]:
                return False
            if any({c.get("read", {}).get("id")} & some and other["args"].get("to") in ("trash", "spam") for c, some, other in ((old, mails[1], new), (new, mails[0], old))):
                return False
            same_mail = mails[0] & mails[1]
            if same_mail and (old["op"] == new["op"] or "mail_label" not in (old["op"], new["op"]) or {old["args"].get("to"), new["args"].get("to")} & {"trash", "spam"}):
                return False
            if old["op"] in ("cart", "saved_for_later") and new["op"] in ("cart", "saved_for_later", "product_open") and old["args"]["product"] == new["args"]["product"]:
                return False
        return True

    def start(self, changes: list[Row], near: bool) -> tuple[Row, int]:
        """The first screen, and how many inputs it saves to start there."""
        w, rng, saved = self.w, self.rng, 0
        first = changes[0]
        app, args = OPERATIONS[first["op"]].app, first["args"]
        near = near and "read" not in first
        query: Row = {}
        if not near:
            app = rng.choice([a for a in APPS if a != app] if "read" in first or rng.random() < 0.6 else [app])
        if near and first["op"] == "setting":
            control = w.controls[args["name"]]
            query["setpage"] = control.sub or control.page
            saved = 3 if first["route"].startswith("search") else 1 + bool(control.sub)
        elif near and first["op"] in ("cart", "saved_for_later") and (args["product"] in w.cart or args["product"] in w.saved):
            query["shoppage"], saved = "cart", 1
        elif near and first["op"] in ("chat_answer", "chat_thread", "chat_unread"):
            query["chatopen"] = args.get("conversation") or w.messages[args["message"]]["conv"]
        elif near and first["op"] == "cell":
            query["sheettab"] = saved = [*w.sheets].index(args["sheet"])
        elif near and first["op"] == "mail_move" and args["to"] == "inbox":
            query["mailfolder"], saved = w.mails[args["mails"][0]]["folder"], 1
        elif near and app == "calendar":
            query["calview"] = rng.choice(CALENDARS)
        elif not near:
            query |= {"settings": {"setpage": rng.choice(PAGES)}, "chat": {"chatopen": rng.choice([*w.convs])}, "sheet": {"sheettab": rng.randrange(2)}, "calendar": {"calview": rng.choice(CALENDARS)}}.get(app, {})
        if query.get("calview") == "month" and any(OPERATIONS[c["op"]].app == "calendar" and c["route"].startswith("search") for c in changes):
            # What is found there scrolls the page so far that its bar cannot be reached any more.
            query["calview"] = "week"
        if any(c["op"] == "shop_page" and c["args"]["page"] == "home" for c in changes):
            query["shoppage"] = rng.choice(["cart", "orders", "deals"])
        shopping = any(OPERATIONS[c["op"]].app == "shop" for c in changes)
        # An offer that covers the page shows up while somebody shops.
        popup = {"popat": str(rng.choice([0, 1, 2]))} if shopping and rng.random() < 0.12 else {}
        return {"apps": ",".join(APPS), "app": app, **query, **popup, "cookie": "0" if rng.random() < (0.6 if shopping else 0.8) else "1"}, saved

    def there(self, change: Row, start: Row) -> bool:
        """Whether the applications show from the start what somebody wants to see."""
        first: Facts = {"chat.view.open": start.get("chatopen", FIRST_CONVERSATION), "mail.view.folder": start.get("mailfolder", "inbox"), "calendar.view.as": start.get("calview", "week"),
                        "calendar.view.from": cal.monday(self.w.today.isoformat()), "sheet.view.tab": [*self.w.sheets][start.get("sheettab", 0)], "settings.view.page": start.get("setpage", "general"), "shop.view.page": start.get("shoppage", "home")}
        op = OPERATIONS[change["op"]]
        return op.look and not missing(op.goal(self.w, **change["args"]), first, first)

    def inputs(self, changes: list[Row], app: str) -> int:
        """About how many inputs the reference takes, starting in this application."""
        w, n = self.w, 0
        for c in changes:
            op = OPERATIONS[c["op"]]
            if "read" in c:
                n += (app != c["read"]["app"]) + 1 + 2 * (c["read"]["app"] == "mail" and w.far_down(c["read"]["id"]))
                app = c["read"]["app"]
            n += (app != op.app) + op.inputs(w, c["route"], **c["args"])
            app = op.app
        return n

    def tasks(self, count: int) -> list[Row]:
        rng, out = self.rng, []
        left = Counter(rng.choices(range(len(LENGTHS)), [share for _, share in LENGTHS], k=count))
        for _ in range(200 * count):
            if not +left:
                break
            [(size, near, _)] = rng.choices(SIZES, [share for *_, share in SIZES])
            changes = self.together(size)
            goal = merged(self.w, changes) if changes else None
            if goal is None or (key := json.dumps(goal, sort_keys=True)) in self.used:
                continue
            start, saved = self.start(changes, near)
            if any(self.there(c, start) for c in changes):
                continue
            inputs = self.inputs(changes, start["app"]) - saved
            length = next(i for i, (most, _) in enumerate(LENGTHS) if inputs <= most)
            if left[length] <= 0:
                continue
            left[length] -= 1
            self.used.add(key)
            apps = {start["app"], *(OPERATIONS[c["op"]].app for c in changes), *(c["read"]["app"] for c in changes if "read" in c)}
            out.append({"contents": self.w.name, "lang": self.w.lang, "apps": sorted(apps), "start": start, "changes": changes, "goal": goal, "kinds": sorted(kinds(goal))})
        return out


def exact(w: World, c: Row) -> list[str]:
    """Words that have to be in the request as they are, because they are typed."""
    return [c["args"][k] for k in ("title", "notes", "text", "value", "words") if k in c["args"] and c["op"] != "setting" and not re.match(r"=|\d+(\.\d+)?$", c["args"][k])]


def mails_of(w: World, c: Row) -> set[str]:
    """The mails that a change is about."""
    a, op = c["args"], OPERATIONS[c["op"]]
    return {*a.get("mails", []), *([a["mail"]] if "mail" in a else []), *(op.mails(w, a["list"]) if c["op"] == "mail_all" else []), *([op.other(w, **a)] if c["op"] == "mail_next" else [])}


def mistaken(w: World, changes: list[Row], c: Row, said: str) -> str | None:
    """What to say if the request fits another thing as well as the one that is meant. Whoever reads it has to tell apart two that are both meant."""
    if "read" in c:
        return None
    rest, meant = said, {t for x in changes for t in clues.things(x)}
    for x in exact(w, c):
        rest = re.sub(re.escape(x), " ", rest, flags=re.I)
    # Days and hours that belong to the other changes.
    elsewhere = {v for x in changes if x is not c for v in (x["args"].get("date"), x["args"].get("start"), *(w.events[x["args"]["event"]][k] for k in ("date", "start") if "event" in x["args"])) if v}
    for kind, i in clues.things(c):
        if others := [j for j in clues.unclear(w, (kind, i), rest, elsewhere) if (kind, j) not in meant]:
            if len(others) > MANY:
                return SAY[w.lang]["not_asked"].format(points=note(w, c))
            mine, other = (clues.described(w, kind, x) for x in (i, others[0]))
            return SAY[w.lang]["unclear"].format(mine=mine, other=other)
    return None


# Somebody whom the event is with or for, and not who wrote about it.
MEETS = {"en": r"(?<!chat )\b(?:with|for) {name}\b(?!'s)(?!.{{0,40}}\b(?:said|says|wrote|sent|told|mentioned|messages?|mails?|emails?|chats?|gave|asked)\b)", "zh": r"(?:和|跟|与){name}(?!.{{0,5}}(?:聊天|消息|说|提|发|约|定|写))"}


def teller(w: World, c: Row) -> str:
    """Whose mail or message holds the details."""
    where = c["read"]
    return w.mails[where["id"]]["from"]["name"] if where["app"] == "mail" else w.people[w.messages[where["id"]]["from"]]["name"]


def note(w: World, c: Row, looked_up: bool = False) -> str:
    """How things are afterwards. Details that stand in a mail or a chat are left out, unless they have been looked up."""
    line = OPERATIONS[c["op"]].note(w, **c["args"])
    if "read" not in c:
        return line
    where, who = c["read"], teller(w, c)
    if looked_up:
        return SAY[w.lang]["looked_up"].format(who=who, app=SAY[w.lang]["in_" + where["app"]], line=line)
    known = {"event_new": SAY[w.lang]["told_event"], "cell": SAY[w.lang]["told_number"], "cart": SAY[w.lang]["told_buy"]}[c["op"]]
    cells = w.sheets.get(c["args"].get("sheet"), {})
    ref = c["args"].get("cell", "A1")
    return known.format(who=who, app=SAY[w.lang]["in_" + where["app"]], title=c["args"].get("title"), row=cells.get(f"A{ref[1:]}"), head=in_words(cells.get(f"{ref[0]}1", ""), w.lang), sheet=c["args"].get("sheet"))


def misleading(w: World, changes: list[Row], said: str) -> str | None:
    """Words that promise more than the changes, such as buying where something only goes into the cart."""
    ops, says = {c["op"] for c in changes}, lambda words: bool(re.search(words[w.lang], said, re.I))
    if ops & {"cart", "saved_for_later"} and says(BUYS) and not says(CART):
        return "bought"
    if any(c["op"] == "calendar_to" and c["args"]["view"] == "day" for c in changes) and not says(ONE_DAY):
        return "not_alone"
    if any(c["op"] == "event_new" and re.search(THERE[w.lang].format(title=re.escape(c["args"]["title"])), said, re.I) for c in changes):
        return "moved"
    if "chat_details" in ops and says(EDITS):
        return "edited"
    if says(ALOUD):
        return "aloud"
    return "labelled" if "mail_label" in ops and (not says(LABELS) or says(FOLDER) and "mail_move" not in ops) else None


def unsaid(w: World, changes: list[Row], said: str) -> Row | None:
    """The first change for which no word says what should become of the thing."""
    for c in changes:
        words = SAY[w.lang]["verbs"].get(c["op"], SAY[w.lang]["verbs"]["show"] if OPERATIONS[c["op"]].look else "")
        if isinstance(words, dict):
            words = words[str(c["args"].get("to", c["args"].get("on"))).lower()]
        if not re.search(words, said, re.I):
            return c
    return None


def cut_short(w: World, changes: list[Row], said: str) -> tuple[str, str] | None:
    """A head such as Mar that is read out as it stands, or put as if it were a part of the row."""
    for c in changes:
        if c["op"] in ("cell", "percent"):
            head = w.sheets[c["args"]["sheet"]].get(f"{c['args'].get('column') or c['args']['cell'][0]}1", "")
            whole = in_words(head, w.lang)
            if whole != head and re.search(rf"\b{head}\b" if w.lang == "en" else head, said, re.I) or whole in spoken.MONTHS and re.search(rf"\b{whole} of\b", said, re.I):
                return head, whole
    return None


def plain(w: World, said: str) -> str:
    """Only words that somebody can say, in the right language."""
    if (w.lang == "en") == bool(CJK.search(said)) or any(c in said for c in "[]{}<>*#_/\\$=|") or "\n" in said:
        raise Bad(f"{said!r}: " + ("only plain English, without marks" if w.lang == "en" else "只用中文，不要符号"))
    if re.search(r"(?<![A-Za-z\d])[\d][\d.,:]*(?![A-Za-z\d])|\b\d+(st|nd|rd|th)\b", said):
        raise Bad(f"{said!r}: " + ("write numbers as words, not with digits" if w.lang == "en" else "数字要写成汉字，不能有阿拉伯数字"))
    if re.match(MYSELF[w.lang].format(name=re.escape(me := w.people["me"]["name"]), family=re.escape(me[0] if w.lang == "zh" else me.split()[-1])), said) or re.search(r"对(着)?电脑说|说话。|talking to|to the computer", said):
        raise Bad(f"{said[:60]!r}: " + ("only the words that are spoken" if w.lang == "en" else "只写说出口的话"))
    names = {n for p in w.people.values() for n in ([p["name"].split()[0]] if w.lang == "en" else [p["name"], p["name"][1:]]) if len(n) > 1}
    if re.match(CALLS[w.lang].format(names="|".join(re.escape(n) for n in sorted(names))), said, re.I):
        raise Bad(f"{said[:60]!r}: " + ("calls somebody by name" if w.lang == "en" else "叫了人的名字，电脑不是人"))
    return said


# People say these again and again within one request.
OFTEN = ("then", "and", "然后")


def untied(said: str, lang: str, kept: str) -> str:
    """The request without the words that tie one wish to the next, except the one that was picked, which stays once. Models use the same few of them all the time."""
    for word, (_, looks) in sorted(SAY[lang]["ties"].items(), key=lambda tie: tie[0] == "and"):
        if looks and (word != kept or word not in OFTEN):
            tie = re.compile(rf"(?:{looks})[,:，：]?\s*", re.I)
            last = [m.start() for m in tie.finditer(said)][-1:] if word == kept else []
            # Within a clause these two join things and not wishes.
            joins = {"plus": "and ", "还有": "和"}.get(word, "")
            said = tie.sub(lambda m: m[0] if m.start() in last else joins if re.search(r"[^\s.,:;?!，。：；？！、]\s*$", m.string[: m.start()]) else "", said)
    for old, new in ((r"\band and\b", "and"), (r"\s+([.,?!;])", r"\1"), (r"[,，、]\s*([.,?!;，。！？；])", r"\1"), (r"([.?!;])\s*,\s*", r"\1 "), (r"([。！？；])[，、]", r"\1"), (r"^[\s,，、.。]+", "")):
        said = re.sub(old, new, said)
    return said.strip() if lang == "zh" else re.sub(r"(^|[.?!]\s+)([a-z])", lambda m: m[1] + m[2].upper(), said.strip())


def faithful(w: World, changes: list[Row], said: str, alone: bool = True) -> None:
    """What a program can tell about whether these changes are what is asked for. Words that are not alone may come back to what was said before, or have a rule of
    their own that tells the thing from others."""
    if lost := [x for c in changes for x in exact(w, c) if not mentions(said, x)]:
        raise Bad(f"{said!r}: lacks the words {lost}")
    if wrong := [c["args"]["start"] for c in changes if c["op"] == "event_new" and "read" not in c and c["args"]["start"] and not says_time(said, c["args"]["start"], w.lang)]:
        raise Bad(f"{said!r}: does not say the time {spoken.time(wrong[0], w.lang)}")
    if wrong := [v for c in changes if c["op"] == "cell" and "read" not in c and (v := c["args"]["value"]).isdigit() and not spoken.says(said, int(v), w.lang)]:
        raise Bad(f"{said!r}: does not say {spoken.number(int(wrong[0]), w.lang)}")
    if lost := [why for c in changes if (alone or c["op"] == "event_title") and (why := mistaken(w, changes, c, said))]:
        raise Bad(f"{said!r}: {lost[0]}")
    if alive := [b for c in changes if "product" in c["args"] and re.search(rf"{re.escape(b := w.products[c['args']['product']]['brand'])}{ACTS[w.lang]}", said, re.I)]:
        raise Bad(f"{said!r}: " + SAY[w.lang]["brand"].format(brand=alive[0]))
    if wrong_words := misleading(w, changes, said):
        raise Bad(f"{said!r}: " + SAY[w.lang][wrong_words])
    if alone and (c := unsaid(w, changes, said)):
        raise Bad(f"{said!r}: " + SAY[w.lang]["unsaid"].format(points=note(w, c)))
    if head := cut_short(w, changes, said):
        raise Bad(f"{said!r}: " + SAY[w.lang]["short"].format(short=head[0], full=head[1]))
    rest = re.sub("|".join(re.escape(x) for c in changes for x in exact(w, c)) or "^$", " ", said, flags=re.I)
    if silent := [who for c in changes if "read" in c and (who := teller(w, c)) and (not mentions(said, name := who if w.lang == "zh" else who.split()[0]) or c["op"] == "event_new" and re.search(MEETS[w.lang].format(name=re.escape(name)), rest, re.I))]:
        raise Bad(f"{said!r}: " + SAY[w.lang]["silent"].format(who=silent[0]))


def in_full(w: World, changes: list[Row]) -> World:
    """The contents, with everything that tells a thing from others in the name it gets."""
    w = copy(w)
    w.by = {i: [*clues.SETS[kind][-1]] for c in changes for kind, i in clues.things(c)}
    return w


def written(w: World, row: Row, writer: Model, seed: int, tries: list[str]) -> tuple[str, list[str]]:
    """The request, and what is done then. The first tries name things by just what tells them apart, the last ones by everything."""
    rng, last = random.Random(f"{row['id']} {seed}"), seed >= TRIES // 2
    say, changes = SAY[w.lang], row["changes"]
    w = in_full(w, changes if last else [])
    w.brief, w.called, w.by = rng, {}, w.by or {i: names for c in changes for i, names in c.get("by", {}).items()}
    names, way = [x for c in changes if (x := OPERATIONS[c["op"]].shown(w, **c["args"]))], row.get("way")
    other = [rng.choice(names)] if names and not last and rng.random() < 0.6 else []
    words = [x for c in changes for x in exact(w, c)]
    notes = [note(w, c) for c in changes]
    ties = say["ties"]
    tie = rng.choices([*ties], [often for often, _ in ties.values()])[0] if len(changes) > 1 else ""
    prompt = say["request"].format(
        me=w.people["me"]["name"], job=w.about["life"]["job"], today=spoken.date(w.today.isoformat(), w.lang),
        notes="\n".join(f"- {x}" for x in notes), style=rng.choice(say["styles"]),
        rules="".join(["\n" + row["rule"] if "rule" in row else "", "\n" + say["exact"].format(words=" / ".join(words)) if words else "", "\n" + say["other"].format(names=other[0]) if other else "", "\n" + say["ways"][way] if way else "", "\n" + (say["tie"].format(word=tie) if tie else say["loose"]) if len(changes) > 1 else "", "\n" + say["again"].format(why="; ".join(tries)) if tries else ""]))
    said = plain(w, writer.ask(say["write"], prompt, record(request=text(400, 4)), temperature=0.8, seed=rng.randrange(2**31), tokens=400)["request"].strip())
    if len(changes) > 1 and not any(re.search(looks, x, re.I) for _, looks in ties.values() if looks for x in words):
        first, rest = re.match(r"([^.?!。？！]*[.?!。？！]\s*)?(.*)", said).groups() if way == "later" else ("", said)
        said = (" " if w.lang == "en" else "").join([untied(first or "", w.lang, ""), untied(rest, w.lang, tie)]).strip()
    faithful(w, changes, said, "rule" not in row)
    if row.get("start", {}).get("app", "sheet") != "sheet" and any(OPERATIONS[c["op"]].app == "sheet" for c in changes) and not re.search(spoken.A_TABLE[w.lang], said, re.I):
        raise Bad(f"{said!r}: " + say["no_table"])
    if other and mentions(said, other[0]):
        raise Bad(f"{said!r}: uses the name on the screen: {other[0]}")
    if len(tok(said)) < len(tok("".join(words))) + (8 if w.lang == "zh" else 15):
        raise Bad(f"{said!r}: " + ("does not ask for anything" if w.lang == "en" else "没有说要做什么"))
    if way in WAYS and not re.search(WAYS[way][w.lang], said, re.I):
        if not last:
            raise Bad(f"{said!r}: " + (say["ways"]["not_refers"] if way == "refers" else say["one_go"]))
        row["way"] = "whole"
    row["renamed"] = any(not mentions(said, x) for x in names)
    done = [note(w, c, True) if "read" in c else x for c, x in zip(changes, notes)]
    return said if w.lang == "zh" else re.sub(r"\bi\b", "I", said[0].upper() + said[1:]), done


def confirmed(w: World, request: str, done: list[str], reader: Model) -> None:
    """Asked the other way round: whether somebody who said this has asked for all that was done, and for nothing else."""
    schema, points = record(points=listed({"enum": ["yes", "no"]}, len(done)), more={"enum": ["yes", "no"]}), "\n".join(f"{i}. {x}" for i, x in enumerate(done, 1))
    got = reader.ask(SAY["reader"], SAY["confirm"].format(today=spoken.date(w.today.isoformat(), "en"), request=request, done=points), schema, temperature=0, seed=1, tokens=80)
    if lost := [x for x, asked in zip(done, got["points"]) if asked == "no"]:
        raise Bad(f"{request!r}: " + SAY[w.lang]["not_asked"].format(points="; ".join(lost)))
    if got["more"] == "yes":
        raise Bad(f"{request!r}: " + SAY[w.lang]["asks_more"])


def understood(w: World, request: str, reader: Model) -> tuple[str, list[Row]]:
    options = [record(op={"const": name}, **OPERATIONS[name].fields(w)) for name in OPS]
    prompt = SAY["read"].format(contents=w.text, operations="\n".join(f"{n}: {SAY['operations'][n]}" for n in OPS), request=request)
    got = reader.ask(SAY["reader"], prompt, record(sounds={"enum": ["clear", "odd", "no request"]}, changes=listed({"anyOf": options}, 0, 6)), temperature=0, seed=1, tokens=900)
    return got["sounds"], the_same(w, [{"op": c["op"], "args": {k: v for k, v in c.items() if k != "op"}} for c in got["changes"]])


def sensible(w: World, request: str, listeners: list[Model]) -> None:
    """Asks models that know nothing but the words whether they hold together. It is enough if one of them finds a fault."""
    faults = record(**{k: text(120) for k in ("joined", "unclear", "order", "strange")})
    prompt = SAY["listen"].format(request=request, language={"en": "English", "zh": "Chinese"}[w.lang])
    for model in listeners:
        for fault, words in model.ask(SAY["listener"], prompt, faults, temperature=0, seed=1, tokens=300).items():
            if words.strip(' ".').casefold() not in ("no", "none", ""):
                raise Bad(f"{request!r}: " + SAY[w.lang]["unclear_act" if fault == "unclear" else fault].format(words=words))


def the_same(w: World, changes: list[Row]) -> list[Row]:
    """What the reader says, without two ways to say more than is meant: a whole day with its hours, and a chat that is open because a message in it is."""
    inside = {w.messages[c["args"]["message"]]["conv"] for c in changes if c["op"] in ("chat_find", "chat_thread") and c["args"]["message"] in w.messages}
    whole = lambda c: c["op"] == "event_new" and c["args"]["start"] == "00:00" and c["args"]["end"] in ("00:00", "23:59", "24:00")
    return [c | {"args": c["args"] | {"start": "", "end": ""}} if whole(c) else c for c in changes if not (c["op"] == "chat_open" and c["args"]["conversation"] in inside)]


def alike(a: Any, b: Any, name: str = "") -> bool:
    if isinstance(a, str) and isinstance(b, str):
        # The exact title is in the request already, and the reader may leave out a part of it.
        return tok(a) == tok(b) or name == "title" and min(len(a), len(b)) > 1 and (mentions(a, b) or mentions(b, a))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(alike(a[k], b[k], k.split(".")[-1]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        order = lambda x: str(x).casefold()
        return len(a) == len(b) and all(map(alike, sorted(a, key=order), sorted(b, key=order)))
    return a == b


def by_the_words(w: World, changes: list[Row], request: str) -> list[Row] | None:
    """The changes with routes that search only for words of the request, or None if there is no such route."""
    out = []
    for c in changes:
        op = OPERATIONS[c["op"]]
        fits = [way for r in dict.fromkeys([c["route"], *op.routes(w, **c["args"])]) if (way := op.heard(w, r, request, **c["args"])) is not None]
        if not fits:
            return None
        out.append(c | {"route": fits[0]})
    return out


def in_order(w: World, changes: list[Row], got: list[Row]) -> list[Row]:
    """The changes in the order in which the request asks for them. What has to stay on the screen comes last."""
    goals = [merged(w, [c]) for c in got]
    place = lambda c: next((i for i, g in enumerate(goals) if g and alike(g, merged(w, [c]))), len(goals))
    return sorted(changes, key=lambda c: (OPERATIONS[c["op"]].look, place(c)))


def mixed_up(w: World, changes: list[Row], got: list[Row]) -> str | None:
    """What to say if the reader has taken another thing for the one that is meant, or has taken it as well."""
    mine, theirs = ([(c["op"], kind, i) for c in some for kind, i in clues.things(c)] for some in (changes, got))
    for op, kind, other in theirs:
        same = sorted((x for x in mine if x[:2] == (op, kind)), key=lambda x: x in theirs)
        if same and (op, kind, other) not in mine:
            return SAY[w.lang]["unclear"].format(mine=clues.described(w, kind, same[0][2]), other=clues.described(w, kind, other))
    return None


def finish(w: World, row: Row, writer: Model, reader: Model) -> Row:
    """Adds the request, or the reasons why there is none."""
    tries: list[str] = []
    for seed in range(TRIES):
        try:
            said, done = written(w, row, writer, seed, tries)
            confirmed(w, said, done, reader)
            sounds, got = understood(w, said, reader)
            if sounds != "clear":
                raise Bad(f"{said!r}: " + SAY[w.lang][sounds.replace(" ", "_")])
        except (Bad, Unfinished) as problem:
            tries.append(str(problem) or "cut off")
            continue
        try:
            goal = merged(w, got)
        except (KeyError, ValueError, AttributeError, TypeError, RecursionError):
            goal = None
        if goal is not None and alike(goal, row["goal"]):
            if (changes := by_the_words(w, in_order(w, row["changes"], got), said)) is None:
                tries.append(f"{said!r}: " + SAY[w.lang]["search"])
                continue
            try:
                sensible(w, said, [writer, reader])
            except (Bad, Unfinished) as problem:
                tries.append(str(problem) or "cut off")
                continue
            return row | {"changes": changes, "request": said, "tries": tries}
        tries.append(f"{said!r}: {mixed_up(w, row['changes'], got) or 'was understood as ' + json.dumps(got, ensure_ascii=False)}")
    return row | {"tries": tries}


def make(worlds: Path, out: Path, each: int, writer: Model, reader: Model, at_once: int, seed: int, app: str | None) -> None:
    dropped, done, count = Counter[str](), 0, 0

    def one(folder: Path) -> list[Row]:
        w = World(folder)
        picker = Picker(w, seed, app)
        rows = [{"id": f"{folder.name}-{seed}-{i:03d}"} | r for i, r in enumerate(picker.tasks(each))]
        dropped.update(picker.dropped)
        # The server keeps the contents that it has read once, but only if the first question about them is asked alone.
        with suppress(Unfinished):
            understood(w, "", reader)
        with ThreadPoolExecutor(16) as pool:
            return [*pool.map(lambda r: finish(w, r, writer, reader), rows)]

    with ThreadPoolExecutor(max(1, at_once // 16)) as pool, out.open("w", encoding="utf-8") as f, out.with_suffix(".dropped.jsonl").open("w", encoding="utf-8") as g:
        for ended in as_completed([pool.submit(one, p.parent) for p in sorted(worlds.glob("*/world.json"))]):
            rows = ended.result()
            for row in rows:
                (f if "request" in row else g).write(json.dumps(row, ensure_ascii=False) + "\n")
            f.flush()
            done, count = done + sum("request" in row for row in rows), count + len(rows)
    print(f"{done} of {count} requests were understood; {sum(dropped.values())} picks were of a kind held out for practice or test: {dict(dropped)}")
