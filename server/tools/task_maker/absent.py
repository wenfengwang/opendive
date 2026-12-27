"""Makes requests about things that aren't there, so that the computer has to look for them and then say so.

    python -m task_maker absent worlds absent.jsonl --count 600 --writer writer.sock --reader reader.sock

A program picks one thing and takes it out of a copy of the contents: a mail, a color, a column of a table. The request is written while it is still
there, so it means just this one. If something much like it stays, the computer says that the thing is missing and asks whether to take the other one.
Otherwise it says what is missing and where it has looked, and ends the request as one that can't be done. With every such task comes a second one with
the same request, in which the thing is there but can't be seen at first. So only looking for it tells the two apart.

Many things that other computers can do are missing in the settings. One model names some of them, and the other one has to agree that they aren't there.
"""

import json
import random
import re
import tomllib
from collections import Counter, defaultdict
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from copy import copy
from dataclasses import dataclass
from datetime import date, timedelta
from functools import cache, partial
from pathlib import Path
from threading import Lock
from typing import Any

from closed_loop.tasks_world import calendar as cal
from closed_loop.tasks_world.core import mentions

from . import asks, spoken
from .asks import ENDS, MOST_NAMED, REASON, SHORT, marks, named, size, whole, wish
from .contents import HERE, SCENES, Bad
from .kinds import kinds
from .make import SAY as REQUESTS
from .make import Picker, by_the_words, note
from .make import finish as whole_request
from .model import Model, Unfinished, listed, record, text
from .operations import OPERATIONS
from .tasks import APPS, Row, merged
from .world import World

SAY = tomllib.loads((HERE / "absent.toml").read_text(encoding="utf-8"))
PAGE = HERE.parent / "closed_loop/static/world/settings.html"
ABSENT, CANNOT = "absent", "cannot"
# What the request is about. Something much like it stays if it is one of the first, and nothing if it is one of the second.
ALIKE = "mail", "product", "color", "size", "event", "column"
ALONE = "sender", "own event", "row", "label", "chat", "photo", "device", "in the cart", "kind", "calendar", "function"
# How many tasks end with one of the things that are there, if there are any, and what comes once something can't be done.
TAKES_ANOTHER = 2 / 3
AFTERWARDS = "nothing", "another way", "something else"
TRIES = 4
OTHERS = 6
# So many photos can be seen without scrolling, and the last row of a table that moves up when one above it goes. The total stays where it is.
PHOTOS, LAST = 12, 10
FUNCTIONS = 14
# Two events are much alike if they share so much of the shorter title.
LIKENESS = 0.4
# Out of so many functions the other model has to find the one that a request asks for.
AMONG = 5
NOT = {"en": r"\b(no|not|none|nothing|nobody|isn't|aren't|doesn't|don't|didn't|can't|couldn't|hasn't|haven't|wasn't)\b", "zh": "没|不"}
EXCUSE = {"en": r"\b(sorry|afraid|unfortunately|apologi\w+|maybe|perhaps|must have|might have|probably)\b", "zh": "抱歉|对不起|不好意思|遗憾|可能|也许|大概|恐怕"}
# Where the computer can say that it has looked.
WHERE = {"en": r"\b(mails?|emails?|e-mails?|inbox|archive|trash|calendars?|week|shop|store|page|cart|basket|sheets?|table|tabs?|spreadsheet|list|labels?|chats?|channels?|messages?|photos?|pictures?|library|bluetooth|devices?|settings?|albums?|saved|rows?|columns?)\b",
         "zh": "邮件|邮箱|收件箱|归档|回收站|垃圾箱|日历|日程|商店|商城|店里|页面|这页|页上|购物车|表|列表|标签|聊天|频道|消息|照片|相册|图库|蓝牙|设备|设置|稍后购买|这[一]?周|那[一]?周|下[一]?周|搜"}
# What the folders of the mail are called, and words that stand for the other places in which the computer has looked.
FOLDERS = {"en": {"inbox": "inbox", "archive": "archive", "spam": "spam|junk", "trash": "trash|bin"}, "zh": {"inbox": "收件箱", "archive": "归档", "spam": "垃圾邮件", "trash": "垃圾箱|回收站|废纸篓|已删除"}}
FOLDER = {"en": rf"\b({'|'.join(FOLDERS['en'].values())})\b", "zh": "|".join(FOLDERS["zh"].values())}
ONLY_THERE = {"en": rf"\b({'|'.join(FOLDERS['en'].values())}) (anywhere|everywhere)\b", "zh": f"({'|'.join(FOLDERS['zh'].values())})里?(哪|到处|都?翻遍)"}
EVERYWHERE = {"en": r"\b(any other|all (the |of the |your |my )?(e?-?mails?|folders|sheets|tabs)|any of (the|your) (\w+ )?(folders|sheets|tabs)|(the|your) (whole|entire) mailbox|anywhere|everywhere|search\w*)\b", "zh": "所有|到处|哪|搜|别的|其他|其它|全部?邮|整个|邮箱里?都|遍"}
SEVERAL = {"en": r"\b(sheets|tabs|tables|any (sheet|tab|table)|neither|both|either)\b", "zh": "[两三四几]张|每|都"}
ONE_WEEK = {"en": r"\bweek\b|\bweek's\b", "zh": "周|星期|礼拜"}
# A search in the mail goes through these.
SEARCHED = "inbox", "archive"
# Only a search goes through everything.
THOROUGH = {"en": r"\b(all|every\w*|whole|entire\w*|anywhere|nowhere|through|search\w*)\b", "zh": "遍|全(?=[都部看翻查找列相])|所有|整个|到处|哪[儿里]?都|搜"}
# Only things for sale are taken. Nobody takes a mail or an event.
TAKEN = "cart", "product_open", "saved_for_later"
# Nobody says about a mail that is to be deleted that they take it.
PICKED = {"en": r"\b(want|take|use|need)\b", "zh": "(?<!不)用|拿|要(?!删)"}
# Among many others there may be a few that are missing as well.
EVERY_OTHER = {"en": r"\b(all|every) (of )?(the )?(other|rest)", "zh": "都(有|在|还在|齐)|全(有|在)"}
IN_SETTINGS = {"en": r"\b(settings?|search\w*)\b", "zh": "设置|搜"}
# What is missing takes one sentence. If there is something like it, that has to be said as well, and then comes the question.
LONGEST = {"en": 12, "zh": 20}
LONGEST_OFFER = {"en": 16, "zh": 26}
# How somebody talks who saves words: parts without a verb, "Take it?" and "Got a blue one", and in Mandarin things right after the word for not.
VERB = r"\b(is|are|was|were|isn't|aren't|wasn't|weren't|there's|that's|it's|here's|don't|doesn't|didn't|can't|couldn't|see|found|find|have|has|haven't|hasn't|got|came|comes?|looked|checked|searched)\b"
TELEGRAM = {"en": r"(^|[.!?;:,] )((got|found|see|have) |(take|pick|use|choose|open|add|go with)\b[^.!?]*\?$|want( \w+)?\?$|(is|are|was|does|do) (it|that|this|they)\?$)|\bthere's (other|two|three|several|some|more)\b",
            "zh": "没(?!有|找|看|见|搜|收|翻|查|发现|瞧|碰|着落|能|了|这|再|什么|在|出|列|听)|稍后(?!购买|再买|买)|(?<!吗|么|呢|哪|行|好|啥)(?<!哪.|什么|不要|可以|不是)(?<!哪..)[?？]$"}
PARTS = r"(?<!\b[A-Z])(?<!\b[DM]r)(?<!\bMrs)[.!?;]\s+"
# This is how to look for something and not what is to be different.
TYPING = {"en": r"^(please |can you |could you )*(type|search|enter|look up|look for|find)\b", "zh": "^(请|麻烦|帮我|帮忙)*(输入|搜|查找|找)"}
# Whoever wants none of the things that are there lets it go. After a mere no, the computer cannot know whether to look further.
CALLS_OFF = {"en": r"^(?!yes|sure|fine|right|correct|ok)(?=.*\b(never mind|forget|leave|ignore|disregard|skip|stop|nothing|don't|let (it|that) (be|go)|that's all|no need)\b)", "zh": "^(?!对|好|行|是的|可以)(?=.*(算了|不用|不要|别|不办|不了|不必))"}
# Whoever says this wants the friend to look again.
STILL_WANTS = {"en": r"\b(I|we)('m| am| are|'re)? (need|want|wanted|meant|mean|looking)\b|\b(find|look for|look again|keep looking)\b", "zh": "我(说的)?是?要|我说的|要的是|再(找|看|搜|查)|得是"}
# A title that can be typed the way it is said, and one word of it.
TITLES = {"en": r"[A-Za-z' ]+", "zh": "[\u4e00-\u9fff]{2,}"}
WORD = {"en": r"[A-Za-z']{3,}", "zh": "[\u4e00-\u9fff]{2,4}"}
# If one thing is left, there is no choice, and of several only one is meant.
WHICH_ONE, THOSE = {"en": r"\bwhich\b", "zh": "哪"}, r"(?<!of )\b(these|those|them)\?$"
THAT_ONE = {"en": r"^(?!.*\bwhich\b).*\b(it|that|this)\b", "zh": "^(?!.*哪).*[这那它][^，。]*[?？]$"}
COPYING = Lock()


@dataclass(frozen=True)
class Thing:
    """`gone` says what is taken out, `change` what somebody wants with it, and `target` in which elements it shows. `words` tell it apart from everything
    else, and `name` is how the computer hears of it. `near` has the same change for each thing that stays and is much like it, in the order on the
    screen, `apart` what these are called, and `fits` the same in full."""

    sort: str
    gone: tuple[str, ...]
    change: Row
    target: tuple[str, ...]
    words: str
    name: str
    near: tuple[Row, ...] = ()
    apart: tuple[str, ...] = ()
    fits: tuple[str, ...] = ()


def part(folder: Path, name: str) -> Any:
    return json.loads((folder / f"{name}.json").read_text(encoding="utf-8"))


def words_of(text: str, lang: str) -> set[str]:
    return marks([text], "", lang)[0]


def alike(w: World, a: str, b: str) -> bool:
    return bool(words_of(a, w.lang) & words_of(b, w.lang))


def names_it(w: World, thing: Thing, said: str) -> bool:
    """Whether this names the thing with a word that nothing like it has."""
    own = marks([thing.words, *thing.apart], "", w.lang)[0] or words_of(thing.words, w.lang)
    return mentions(said, thing.words) or named(said, own, w.lang)


def as_said(words: str, request: str, lang: str) -> str:
    """The longest part of a name that the person has used, or all of it."""
    each = words.split() if lang == "en" else [*words]
    parts = ((" " if lang == "en" else "").join(each[n : n + many]) for many in range(len(each), 0, -1) for n in range(len(each) - many + 1))
    return next((x for x in parts if words_of(x, lang) and mentions(request, x)), words)


def told(w: World) -> set[str]:
    """The mails, messages and conversations in which something is that another task has to look up."""
    return {source[k] for source in (*(e["told"] for e in w.about["new_events"]), w.about["number"]["told"], w.about["buy"]["told"]) for k in ("id", "conv") if k in source}


def mails(w: World, rng: random.Random) -> Iterator[Thing]:
    """A mail far down in the inbox or in the archive, by somebody who has written nothing else or one or two others."""
    known, late = told(w), {m["from"]["name"] for m in part(w.folder, "mail")["messages"] if m["folder"] == "later"}
    for i, m in w.mails.items():
        who, folder = m["from"]["name"], m["folder"]
        near = [x for x, other in w.mails.items() if x != i and other["from"]["name"] == who and other["folder"] != "sent"]
        if i in known or who in late or len(near) > 2 or not (folder == "archive" or folder == "inbox" and w.far_down(i)) or any(w.mails[x]["folder"] != folder for x in near):
            continue
        near, some = sorted(near, key=lambda x: w.mails[x]["time"], reverse=True), [i, *near]
        ways: dict[str, list[Callable[[str], Row]]] = {"mail_open": [lambda x: wish("mail_open", mail=x)]}
        ways["mail_move"] = [lambda x, to=to: wish("mail_move", mails=[x], to=to) for to in (("archive", "trash") if folder == "inbox" else ("inbox",))]
        if free := [x for x in w.labels if not any(x in w.mails[y]["labels"] for y in some)]:
            ways["mail_label"] = [lambda x, label=label: wish("mail_label", mails=[x], label=label, on=True) for label in free]
        if folder == "inbox" and all(w.mails[x]["attachments"] for x in some):
            ways["mail_file"] = [lambda x: wish("mail_file", mail=x)]
        about = lambda x: w.say(f'the one about "{w.mails[x]["subject"]}"', f"“{w.mails[x]['subject']}”那封")
        for op in ways.values():
            change = rng.choice(op)
            name = w.say(f'a mail from {who} about "{m["subject"]}"', f"{who}发来的、讲“{m['subject']}”的邮件") if near else w.say(f"a mail from {who}", f"{who}发来的邮件")
            yield Thing("mail" if near else "sender", ("mail", i), change(i), (f"mail.row_{i}",), m["subject"] if near else who, name, tuple(map(change, near)), tuple(map(about, near)), tuple(asks.thing(w, "mail", x) for x in near))


def shown(w: World) -> set[str]:
    """The products that the shop shows on its first page, that are in the cart or on the list below it, or that somebody has written about."""
    front = part(w.folder, "shop")["front"]
    return {*front["picks"], *front["others"], *w.cart, *w.saved, w.deal, front["bought"], w.about["buy"]["product"]}


def products(w: World, rng: random.Random) -> Iterator[Thing]:
    """The only product of its kind by this brand, and whole kinds of products."""
    busy, tiles = shown(w), {tile[0] for tile in part(w.folder, "shop")["front"]["tiles"]}
    for cat, kind in w.kinds.items():
        some = [i for i, p in w.products.items() if p["cat"] == cat]
        simple = not any(w.products[i]["colors"] or w.products[i]["sizes"] or not w.products[i]["stock"] for i in some) and not {*some} & {*w.cart, *w.saved, w.deal}
        into = lambda x: wish("cart", product=x, color="", size=0, count=1)
        ways = [lambda x: wish("product_open", product=x), *([into] if simple else [])]
        brands = Counter(w.products[i]["brand"] for i in some)
        for i in some:
            near, brand = [x for x in some if x != i], w.products[i]["brand"]
            if i not in busy and brands[brand] == 1 and 1 <= len(near) <= MOST_NAMED and not any(alike(w, brand, w.products[x]["title"]) for x in near):
                change = rng.choice(ways)
                apart = tuple(w.say(f"the one by {w.products[x]['brand']}", f"{w.products[x]['brand']}的") for x in near)
                yield Thing("product", ("product", i), change(i), (f"shop.title_{i}",), brand, w.say(f"a {kind} by {brand}", f"{brand}的{kind}"), tuple(map(change, near)), apart, tuple(asks.thing(w, "product", x) for x in near))
        if not {*some} & busy and cat not in tiles and not any(alike(w, kind, other) for other in w.kinds.values() if other != kind):
            i = rng.choice(some)
            looks = [a for a in OPERATIONS["shop_look"].choices(w) if a["kind"] == cat and not a["brand"]]
            for change in (*(way(i) for way in ways), wish("shop_look", **rng.choice(looks))):
                yield Thing("kind", ("kind", cat), change, tuple(f"shop.title_{x}" for x in some), kind, w.say(f"a {kind}", kind))


def looks(w: World, rng: random.Random) -> Iterator[Thing]:
    """One of the colors or sizes of a product, and things in the cart."""
    for i, p in w.products.items():
        if not p["stock"] or i in (w.deal, *w.saved, *w.cart, w.about["buy"]["product"]) or asks.looks_told(w, i):
            continue
        title, colors, sizes = p["title"], p["colors"], [*p["sizes"]]
        into = lambda color="", size=0: wish("cart", product=i, color=color, size=size, count=1)
        for c in colors:
            near = [x["name"] for x in colors if x is not c]
            if not 1 <= len(near) <= MOST_NAMED or any(alike(w, x, c["name"]) for x in near):
                continue
            one = rng.choice(sizes or [0])
            fits = tuple(w.say(f'the "{title}" in {x}', f"{x}的“{title}”") for x in near)
            yield Thing("color", ("color", i, c["id"]), into(c["name"], one), (f"shop.color_{c['id']}",), c["name"], w.say(f"the {p['brand']} {w.kind(i)} in {c['name']}", f"{c['name']}的{p['brand']}{w.kind(i)}"), tuple(into(x, one) for x in near), tuple(near), fits)
        for one in sizes:
            if near := [x for x in sizes if x != one]:
                color = rng.choice([c["name"] for c in colors] or [""])
                said = lambda x: w.say(f"size {spoken.number(x, 'en')}", f"{spoken.number(x, 'zh')}码")
                fits = tuple(w.say(f'the "{title}" in {said(x)}', f"{said(x)}的“{title}”") for x in near)
                yield Thing("size", ("size", i, str(one)), into(color, one), (f"shop.size_{one}",), spoken.number(one, w.lang), w.say(f"the {p['brand']} {w.kind(i)} in {said(one)}", f"{said(one)}的{p['brand']}{w.kind(i)}"), tuple(into(color, x) for x in near), tuple(map(said, near)), fits)
    lines = {**{i: f"shop.del_l{n}" for n, i in enumerate(w.cart, 1)}, **{i: f"shop.sdel_{i}" for i in w.saved}}
    for i, line in lines.items():
        if len(lines) > 1 and not any(w.products[x]["cat"] == w.products[i]["cat"] or x != i and w.products[x]["brand"] == w.products[i]["brand"] for x in lines if x != i):
            where = w.say("in the shopping cart", "购物车里") if i in w.cart else w.say("on the list saved for later", "“稍后购买”里")
            for change in (wish("cart", product=i, color="", size=0, count=0), wish("saved_for_later", product=i, to="saved")) if i in w.cart else (wish("saved_for_later", product=i, to="gone"),):
                yield Thing("in the cart", ("cart", i), change, (line,), w.kind(i), w.say(f"a {w.kind(i)} {where}", f"{where}的{w.kind(i)}"))


def events(w: World, rng: random.Random) -> Iterator[Thing]:
    """An event of another week. If the title of another one shares a word with it, that is what the computer finds."""
    monday = (w.today + timedelta(days=7 - w.today.weekday())).isoformat()
    for i in w.timed:
        e = w.events[i]
        near = sorted((x for x in w.events if x != i and alike(w, w.events[x]["title"], e["title"])), key=lambda x: (w.events[x]["date"], w.events[x]["start"]))
        if e["date"] < monday or len(near) > 2 or any(w.events[x]["allDay"] or w.events[x]["date"] < w.today.isoformat() for x in near) or not words_of(e["title"], w.lang):
            continue
        # One search has to bring up all of them.
        if near and not (shared_words(w, i, near) and all(likeness(w, i, x) >= LIKENESS for x in near)):
            continue
        ways = [lambda x: wish("event_open", event=x)]
        for op, what, stands in (("event_title", "title", w.words["titles"]), ("event_notes", "notes", w.words["notes"])):
            said = [x for k, x in stands.items() if k not in (i, *near) and not alike(w, x, e["title"])]
            if said and (what == "title" or not any(w.events[x]["desc"] for x in (i, *near))):
                ways.append(lambda x, op=op, new={what: rng.choice(said)}: wish(op, event=x, **new))
        about = lambda x: w.say(f'"{w.events[x]["title"]}" on {spoken.date(w.events[x]["date"], "en")}', f"{spoken.date(w.events[x]['date'], 'zh')}的“{w.events[x]['title']}”")
        for change in ways:
            yield Thing("event" if near else "own event", ("event", i), change(i), (f"calendar.res_{i}", f"calendar.ev_{i}"), e["title"], w.say(f'an event "{e["title"]}"', f"叫“{e['title']}”的日程"), tuple(map(change, near)), tuple(map(about, near)), tuple(asks.thing(w, "event", x) for x in near))


def moved(ref: str, line: str, end: bool = False) -> str:
    """Where a cell is once this row or this column is out. The end of a range moves back if it was on it."""
    column, row = ref[0], int(ref[1:])
    if line.isdigit():
        return f"{column}{row - (int(line) < row <= LAST or end and row == int(line))}"
    return f"{chr(ord(column) - (column > line or end and column == line))}{row}"


def lines(w: World, rng: random.Random) -> Iterator[Thing]:
    """A row of a table, or one of the columns that are added up."""
    known = w.about["number"]
    for number, (sheet, cells) in enumerate(w.sheets.items()):
        choices = defaultdict(list)
        for a in OPERATIONS["cell"].choices(w):
            if a["sheet"] == sheet and not a["value"].startswith("="):
                choices[a["cell"]].append(a)
        labels = {ref[1:]: v for ref, v in cells.items() if ref[0] == "A" and 1 < int(ref[1:]) <= LAST and v}
        elsewhere = [v for name, other in w.sheets.items() if name != sheet for v in other.values()]
        for row, label in labels.items():
            here = [a for ref, some in choices.items() if ref[1:] == row for a in some]
            if here and words_of(label, w.lang) and len(labels) > 3 and (sheet, row) != (known["sheet"], known["cell"][1:]) and not any(alike(w, label, x) for r, x in labels.items() if r != row) and label not in elsewhere:
                yield Thing("row", ("row", str(number), row), wish("cell", **rng.choice(here)), (f"sheet.c_A{row}",), label, w.say(f'a row "{label}" in the sheet {sheet}', f"工作表“{sheet}”里“{label}”这一行"))
        added = {m[1]: [chr(c) for c in range(ord(m[1][0]), ord(m[2][0]) + 1)] for v in cells.values() if (m := re.fullmatch(r"=SUM\(([A-Z])2:([A-Z])2\)", v))}
        for some in added.values():
            heads = {c: whole(cells.get(f"{c}1", "")) for c in some}
            for c, head in heads.items():
                near = [x for x in some if x != c]
                if not near or not head or not words_of(head, w.lang) or any(alike(w, head, heads[x]) for x in near) or known["sheet"] == sheet and known["cell"][0] == c:
                    continue
                full = [r for r in labels if all(re.fullmatch(r"[1-9]\d*", cells.get(f"{x}{r}", "")) for x in some)]
                if not full:
                    continue
                row = rng.choice(full)
                value = str(round(int(cells[f"{c}{row}"]) * rng.uniform(0.7, 1.4)) + rng.randint(1, 9))
                if value in (cells[f"{x}{row}"] for x in some):
                    continue
                into = lambda x: wish("cell", sheet=sheet, cell=moved(f"{x}{row}", c), value=value)
                fits = tuple(w.say(f'the number for "{labels[row]}" in the column "{heads[x]}"', f"“{labels[row]}”在“{heads[x]}”那一列的数字") for x in near)
                yield Thing("column", ("column", str(number), c), wish("cell", sheet=sheet, cell=f"{c}{row}", value=value), (f"sheet.c_{c}1",), head, w.say(f'a column "{head}" in the sheet {sheet}', f"工作表“{sheet}”里“{head}”这一列"), tuple(map(into, near)), tuple(heads[x] for x in near), fits)


def names(w: World, rng: random.Random) -> Iterator[Thing]:
    """What a list shows by its name only: labels, conversations, calendars, devices and photos."""
    known = told(w)
    other = lambda some, i: not any(alike(w, some[i], x) for k, x in some.items() if k != i) and bool(words_of(some[i], w.lang))
    for i, label in w.labels.items():
        # Without such a label, somebody who wants it on a mail wants the mail to go into that folder.
        if other(w.labels, i) and not re.search(FOLDER[w.lang], label, re.I) and (free := [m for m, x in w.mails.items() if x["folder"] == "inbox" and i not in x["labels"] and not w.far_down(m)]):
            yield Thing("label", ("label", i), wish("mail_label", mails=[rng.choice(free)], label=i, on=True), (f"mail.lab_{i}", f"mail.label_{i}"), label, w.say(f"a label called {label}", f"叫“{label}”的标签"))
    called = {i: c["name"] if c["kind"] == "channel" else w.people[c["name"]]["name"] for i, c in w.convs.items()}
    for i, name in called.items():
        if i == next(iter(w.convs)) or i in known or not other(called, i):
            continue
        answers = [a for a in OPERATIONS["chat_answer"].choices(w) if w.messages[a["message"]]["conv"] == i and a["message"] not in known]
        for change in (wish("chat_open", conversation=i), *([wish("chat_answer", **rng.choice(answers))] if answers else [])):
            yield Thing("chat", ("chat", i), change, (f"chat.conv_{i}",), name, w.say(f"a channel called {name}", f"叫“{name}”的频道") if w.convs[i]["kind"] == "channel" else w.say(f"a chat with {name}", f"和{name}的聊天"))
    for i, name in w.calendars.items():
        if i not in ("work", "birthdays", "holidays") and other(w.calendars, i):
            yield Thing("calendar", ("calendar", i), wish("calendar_shown", calendar=i, shown=False), (f"calendar.cal_{i}",), name, w.say(f"a calendar called {name}", f"叫“{name}”的日历"))
    for i, name in w.devices.items():
        # For a device to connect, the page never stops searching, so nobody can tell from it that there is none.
        if w.setting(f"bt.{i}") and w.reachable(f"bt.{i}") and other(w.devices, i):
            yield Thing("device", ("device", i), wish("setting", name=f"bt.{i}", value="False"), (f"settings.bt_{i}",), name, w.say(f"a device called {name}", f"叫“{name}”的设备"))
    order = sorted(w.photos, key=lambda x: w.photos[x]["date"], reverse=True)
    for i, p in w.photos.items():
        if order.index(i) >= PHOTOS and sum(x["scene"] == p["scene"] for x in w.photos.values()) == 1:
            scene = SCENES[p["scene"]][w.lang == "zh"]
            for change in (wish("photo_open", photo=i), *([wish("photo_album", photo=i, album=w.loose[i])] if i in w.loose else [])):
                yield Thing("photo", ("photo", i), change, (f"photos.{i}",), scene, w.say(f"a photo that shows {scene}", f"拍了{scene}的照片"))


FINDERS: tuple[Callable[[World, random.Random], Iterator[Thing]], ...] = (mails, products, looks, events, lines, names)


def things(w: World, rng: random.Random, held: Sequence[str]) -> list[Thing]:
    """Everything here that somebody could ask for and that can be taken out."""
    return [thing for find in FINDERS for thing in find(w, rng) if not kinds(merged(w, [thing.change])) & {*held}]


def drop(parts: dict[str, Any], name: str, key: str, *ids: str) -> None:
    parts[name][key] = [x for x in parts[name][key] if (x["id"] if isinstance(x, dict) else x[0]) not in ids]


def forget(parts: dict[str, Any], app: str, *ids: str) -> None:
    """Takes these out of the facts at the start, and out of what tasks can be made of."""
    parts["facts"] = {k: v for k, v in parts["facts"].items() if not (k.startswith(f"{app}.") and {*ids} & {*k.split(".")})}
    words = parts["world"]["words"]
    parts["world"]["words"] = {k: {i: x for i, x in v.items() if i not in ids} if isinstance(v, dict) else v for k, v in words.items()}


def without_mail(parts: dict[str, Any], i: str) -> None:
    drop(parts, "mail", "messages", i)
    forget(parts, "mail", i)


def without_product(parts: dict[str, Any], i: str) -> None:
    drop(parts, "shop", "products", i)


def without_kind(parts: dict[str, Any], cat: str) -> None:
    parts["shop"]["products"] = [p for p in parts["shop"]["products"] if p["cat"] != cat]
    del parts["world"]["kinds"][cat]


def without_look(parts: dict[str, Any], i: str, look: str) -> None:
    """Takes out a color or a size of a product."""
    p = next(p for p in parts["shop"]["products"] if p["id"] == i)
    p["colors"], p["sizes"] = [c for c in p["colors"] if c["id"] != look], [x for x in p["sizes"] if str(x) != look]


def without_line_in_the_cart(parts: dict[str, Any], i: str) -> None:
    front = parts["shop"]["front"]
    front["cart"], front["saved"] = [x for x in front["cart"] if x[0] != i], [x for x in front["saved"] if x != i]
    forget(parts, "shop", i)


def without_event(parts: dict[str, Any], *ids: str) -> None:
    drop(parts, "calendar", "events", *ids)
    forget(parts, "calendar", *ids)


def without_calendar(parts: dict[str, Any], i: str) -> None:
    drop(parts, "calendar", "calendars", i)
    without_event(parts, i, *(e["id"] for e in parts["calendar"]["events"] if e["cal"] == i))


def without_label(parts: dict[str, Any], i: str) -> None:
    drop(parts, "mail", "labels", i)
    for m in parts["mail"]["messages"]:
        m["labels"] = [x for x in m["labels"] if x != i]
    forget(parts, "mail", i)


def without_chat(parts: dict[str, Any], i: str) -> None:
    talk = parts["chat"]
    ids = [m["id"] for m in talk["messages"] if m["conv"] == i]
    drop(parts, "chat", "convs", i)
    for key in ("messages", "incoming"):
        talk[key] = [m for m in talk[key] if m["conv"] != i]
    forget(parts, "chat", i, *ids)


def without_photo(parts: dict[str, Any], i: str) -> None:
    drop(parts, "photos", "photos", i)
    parts["photos"]["belongs"].pop(i, None)
    forget(parts, "photos", i)


def without_device(parts: dict[str, Any], i: str) -> None:
    """The settings always have a value for each device that they know, and show only those of the list."""
    drop(parts, "settings", "devices", i)


def without_line(parts: dict[str, Any], number: str, line: str) -> None:
    """Takes out a row or a column of a table. What stands behind it moves up, and so do the formulas."""
    sheet = parts["sheet"]["sheets"][int(number)]
    on = lambda ref: line in (ref[0], ref[1:])
    formula = lambda v: re.sub(r"=SUM\((\w+):(\w+)\)", lambda m: f"=SUM({moved(m[1], line)}:{moved(m[2], line, True)})", v)
    sheet["cells"] = cells = {moved(ref, line): formula(v) for ref, v in sheet["cells"].items() if not on(ref)}
    head, known = f"sheet.{sheet['name']}.", parts["world"]["number"]
    parts["facts"] = {k: v for k, v in parts["facts"].items() if not k.startswith(head)} | {head + ref: v for ref, v in World.values(None, cells).items()}
    if known["sheet"] == sheet["name"]:
        known["cell"] = moved(known["cell"], line)


WITHOUT: dict[str, Callable[..., None]] = {
    "mail": without_mail, "product": without_product, "kind": without_kind, "color": without_look, "size": without_look, "cart": without_line_in_the_cart, "event": without_event, "calendar": without_calendar,
    "label": without_label, "chat": without_chat, "photo": without_photo, "device": without_device, "row": without_line, "column": without_line,
}


def altered(folder: Path, name: str, change: Callable[[dict[str, Any]], None]) -> Path:
    """A copy of these contents, next to them, with one change. No other task may start from it."""
    place = folder.with_name(f"{folder.name}-{name}")
    with COPYING:
        if not (place / "world.json").exists():
            parts = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in folder.glob("*.json")}
            change(parts)
            parts["world"] |= {"name": place.name}
            place.mkdir(exist_ok=True)
            for name, value in sorted(parts.items()):
                (place / f"{name}.json").write_text(json.dumps(value, ensure_ascii=False, indent=1), encoding="utf-8")
    return place


def take_out(folder: Path, gone: Sequence[str]) -> Path:
    """The same contents, in which this is missing."""

    def change(parts: dict[str, Any]) -> None:
        WITHOUT[gone[0]](parts, *gone[1:])
        parts["world"] |= {"lacks": [*gone]}

    return altered(folder, "-".join(["no", *gone]), change)


def first_said(said: str, *some: str) -> str:
    """The first of these words that the person has used."""
    return next((x for x in some if x and mentions(said, x)), "")


def places(w: World, thing: Thing, said: str, rng: random.Random, word: str = "") -> list[list[str]] | None:
    """Where the computer looks, one place after the other. It searches only for words that the person has used. None if there is no such word.
    What is like the thing is on the screen in the last place, so that the person sees it when the computer asks.
    `word` is the one that somebody types to find an event of which the whole name brings up nothing."""
    a, lang = thing.change["args"], w.lang
    match thing.sort:
        case "mail" | "sender":
            m = w.mails[thing.gone[1]]
            who, home = first_said(said, m["from"]["name"], m["from"]["name"].split()[0]), ["mail.folder", m["folder"]]
            search, trash = ["mail.search", who], ["mail.folder", "trash"]
            ways = ([home, search], [trash, search]) if thing.near else ([home, search], [search, trash], [["mail.folder", "inbox"], ["mail.folder", "archive"]])
            return rng.choice(ways) if who else None
        case "product" | "kind":
            kind, brand = first_said(said, *kind_words(w, thing)), first_said(said, *brand_words(w, thing))
            if thing.change["op"] == "shop_look":
                return [["shop.search", a["kind"] and w.kinds[a["kind"]]]]
            ways = [["shop.search", x] for x in ((brand, kind) if thing.near else rng.sample((kind, brand), 2)) if x]
            return ways if ways and (kind or thing.sort == "kind") else None
        case "color" | "size":
            p = w.products[thing.gone[1]]
            words = first_said(said, p["brand"].lower(), w.kind(p["id"]))
            return [["shop.product", p["id"], words]] if words else None
        case "in the cart":
            return [["shop.cart"]]
        case "event" | "own event":
            e = w.events[thing.gone[1]]
            words = shared_words(w, thing.gone[1], [c["args"]["event"] for c in thing.near]) if thing.near else [*[e["title"]] * bool(re.fullmatch(TITLES[lang], e["title"])), word]
            searches, week = [["calendar.search", x] for x in words if x and mentions(said, x)], ["calendar.week", cal.monday(e["date"])]
            if searches and spoken.says_date(said, e["date"], lang):
                return [week, searches[0]] if thing.near else rng.choice(([week, searches[0]], [searches[0], week]))
            return searches[: 1 if thing.near else 2] or None
        case "column" | "row":
            tab, *more = [["sheet.tab", a["sheet"]], *(["sheet.tab", x] for x in w.sheets if x != a["sheet"])]
            return [tab] if mentions(said, a["sheet"]) else [*more, tab]
        case "label":
            return [["mail.labels", a["mails"][0]]]
        case "chat":
            return [["chat.names"]]
        case "photo":
            return [["photos.all"]]
        case "calendar":
            return [["calendar.names"]]
    words = w.say("bluetooth", "蓝牙")
    return [["settings.search", words], ["settings.page", "bluetooth"]] if mentions(said, words) else [["settings.page", "bluetooth"]]


def shared_words(w: World, i: str, near: Sequence[str]) -> list[str]:
    """What somebody can type so that an event and all of these come up: in English the words that they share, and in Mandarin the longest run of characters."""
    title, others = w.events[i]["title"], [w.events[x]["title"] for x in near]
    if w.lang == "en":
        return [x for x in re.findall(r"[A-Za-z]{4,}", title) if x.lower() not in asks.COMMON and all(mentions(other, x) for other in others)]
    runs = (title[n : n + many] for many in range(len(title), 1, -1) for n in range(len(title) - many + 1))
    return [x for x in runs if re.fullmatch(TITLES["zh"], x) and all(x in other for other in others)][:1]


def likeness(w: World, i: str, other: str) -> float:
    a, b = (w.events[x]["title"] for x in (i, other))
    if w.lang == "en":
        return len(words_of(a, "en") & words_of(b, "en")) / min(len(words_of(x, "en")) or 1 for x in (a, b))
    return max(map(len, shared_words(w, i, [other])), default=0) / min(len(a), len(b))


def word_of(w: World, title: str, said: str, writer: Model, rng: random.Random) -> str:
    """The word of a title that somebody types once the whole title has brought up nothing, or nothing if the person has not said it."""
    say = SAY[w.lang]
    got = asks.write(w, writer, rng, say["write_word"], say["word"].format(title=title), [], record(word=text(24, 2)))["word"].strip()
    return got if re.fullmatch(WORD[w.lang], got) and got.lower() != title.lower() and mentions(title, got) and mentions(said, got) else ""


def kind_words(w: World, thing: Thing) -> list[str]:
    return [w.kinds[thing.gone[1]] if thing.gone[0] == "kind" else w.kind(thing.gone[1])]


def brand_words(w: World, thing: Thing) -> list[str]:
    a = thing.change["args"]
    return [w.products[a["product"]]["brand"].lower()] if "product" in a else []


@cache
def page_texts(lang: str) -> dict[str, str]:
    """All words on the pages of the settings, under the names that they have there."""
    html = PAGE.read_text(encoding="utf-8")
    return dict(re.findall(r'(\w+): "([^"]*)"', re.search(rf"^  {lang}: \{{(.*?)^(?:  zh:|\}};)", html, re.S | re.M)[1]))


def folders(looks: Sequence[Sequence[str]]) -> set[str]:
    """The folders of the mail that have been in view."""
    return {x for name, *what in looks for x in (SEARCHED if name == "mail.search" else what if name == "mail.folder" else ())}


def where(w: World, looks: Sequence[Sequence[str]]) -> str:
    """Where the computer has looked, in words."""
    say, out = SAY[w.lang]["where"], []
    if folders(looks) == {*FOLDERS[w.lang]}:
        return say["all_mail"]
    if len(looks) == len(w.sheets) > 2 and all(name == "sheet.tab" for name, *_ in looks):
        return say["all_sheets"].format(spoken.number(len(looks), w.lang))
    several = sum(name == "calendar.week" for name, *_ in looks) > 1
    for name, *what in looks:
        if name == "mail.search" and [["mail.folder", x] for x in SEARCHED] == [[*x] for x in looks[:2]]:
            continue
        if several and name == "calendar.week":
            out.append(say["weeks"][(date.fromisoformat(what[0]) - w.today + timedelta(days=w.today.weekday())).days // 7])
            continue
        what = [say[what[0]]] if name == "mail.folder" else [page_texts(w.lang)[what[0]]] if name == "settings.page" else what
        out.append(say[name].format(*what))
    return w.say(", then ", "，然后").join(out)


def hidden(w: World, thing: Thing, start: Row) -> bool:
    """Whether the thing can't be seen on this first screen."""
    if start["app"] != OPERATIONS[thing.change["op"]].app:
        return True
    match thing.sort:
        case "column" | "row":
            return start.get("sheettab", 0) != [*w.sheets].index(thing.change["args"]["sheet"])
        case "device":
            return start.get("setpage") != "bluetooth"
    return thing.sort not in ("label", "chat", "calendar")


def first_screen(w: World, picker: Picker, thing: Thing) -> Row:
    while not hidden(w, thing, start := picker.start([thing.change | {"route": ""}], False)[0]):
        pass
    return start


def others(w: World, thing: Thing) -> list[str]:
    """What there is of the same sort."""
    match thing.sort:
        case "mail" | "sender":
            return [asks.thing(w, "mail", i) for i, m in w.mails.items() if m["folder"] in ("inbox", "archive")]
        case "product" | "kind":
            return [asks.thing(w, "product", i) for i in w.products]
        case "in the cart":
            return [asks.thing(w, "product", i) + w.say(", in the cart or on the list saved for later", "，在购物车或“稍后购买”里") for i in (*w.cart, *w.saved)]
        case "event" | "own event":
            return [asks.thing(w, "event", i) for i in w.timed]
        case "row":
            return [asks.thing(w, "cell", f"{name}.{ref}") for name, cells in w.sheets.items() for refs in asks.numbers_of(cells).values() for ref in refs]
        case "label":
            return [w.say(f"the label {x}", f"标签“{x}”") for x in w.labels.values()]
        case "chat":
            return [w.conv(i) for i in w.convs]
        case "calendar":
            return [w.say(f"the calendar {x}", f"日历“{x}”") for x in w.calendars.values()]
        case "device":
            return [w.say(f"the device {x}", f"设备“{x}”") for x in w.devices.values()]
        case "photo":
            return [w.say(f'the photo "{p["title"]}", which shows {SCENES[p["scene"]][0]}', f"拍了{SCENES[p['scene']][1]}的照片“{p['title']}”") for p in w.photos.values()]
    return []


def read(reader: Model, prompt: str, tokens: int, **fields: Any) -> Row:
    return reader.ask(asks.SAY["reader"], prompt, record(**fields), temperature=0, seed=1, tokens=tokens)


SOUNDS, NEXT = {"enum": ["clear", "odd", "no request"]}, {"enum": ["stop", "go on", "do it"]}


def only_this(w: World, left: World, thing: Thing, said: str, reader: Model, rng: random.Random) -> str | None:
    """Why the request could also mean something that stays, or None."""
    say = SAY[w.lang]
    more = [x for x in others(left, thing) if x not in thing.fits]
    some = [*thing.fits, *rng.sample(more, min(OTHERS - len(thing.fits), len(more)))]
    rng.shuffle(some)
    got = read(reader, asks.SAY["read_request"].format(today=spoken.date(w.today.isoformat(), "en"), request=said, things="\n".join(f"{n}. {x}" for n, x in enumerate(some, 1))), 300, sounds=SOUNDS, fits=listed({"enum": ["yes", "no"]}, len(some)))
    if got["sounds"] != "clear":
        return asks.SAY[w.lang][got["sounds"].replace(" ", "_")]
    return say["fits_others"] if "yes" in got["fits"] else None


def wanted(w: World, left: World, thing: Thing, name: str, start: Row, writer: Model, reader: Model, rng: random.Random, tries: list[str]) -> tuple[Row, list[list[str]]]:
    """The task on the contents that have the thing, with the request that both tasks share, and where the computer looks."""
    say, change = SAY[w.lang], thing.change
    w = asks.whole_heads(w)
    # Of several mails by one person the request has to say which one, and what nothing else is like needs only a short name.
    if thing.sort in ("mail", "event"):
        w.briefly = lambda alone, i="": False
    elif thing.sort not in ("color", "size", "column", "row"):
        w.briefly = lambda alone, i="": alone
    route = rng.choice(straight(w, change))
    goal = merged(w, [change])
    row = {"id": f"{name}.{len(tries)}", "contents": w.name, "lang": w.lang, "apps": sorted({start["app"], OPERATIONS[change["op"]].app}), "start": start, "kinds": sorted(kinds(goal)), "changes": [change | {"route": route}], "goal": goal}
    row = whole_request(w, row, writer, reader)
    if "request" not in row:
        raise Bad("; ".join(row["tries"][-2:]))
    said = row["request"]
    if not names_it(w, thing, said):
        raise Bad(f"{said!r}: " + say["no_words"].format(words=thing.words))
    if re.search(REASON[w.lang], said, re.I) or w.lang == "en" and re.search(SHORT, said, re.I) or asks.other_day(w, [change], said):
        raise Bad(f"{said!r}: " + asks.SAY[w.lang]["odd"])
    looks = places(w, thing, said, rng, word_of(w, thing.words, said, writer, rng) if thing.sort == "own event" else "")
    if looks is None:
        raise Bad(f"{said!r}: " + say["no_words"].format(words=thing.words))
    if why := only_this(w, left, thing, said, reader, rng):
        raise Bad(f"{said!r}: {why}")
    return row | {"id": f"{name}-there", "twin": name, "looks": {"places": looks, "target": [*thing.target]}}, looks


def unsaid(w: World, thing: Thing, request: str, said: str) -> list[str]:
    """What the computer calls the missing thing although nobody has told it so. It only knows the words of the person and what it sees."""
    known = " . ".join([request, *thing.apart, *thing.fits])
    return [x for x in sorted(words_of(thing.words, w.lang) - asks.EMPTY[w.lang]) if named(said, {x}, w.lang) and not named(known, {x}, w.lang)]


def half(w: World, looks: list[list[str]], said: str) -> bool:
    """Whether this tells of one of the places in which the computer has looked and is silent about another one."""
    names = [name for name, *_ in looks]
    if len(looks) < 2 or re.search(EVERYWHERE[w.lang], said, re.I) and not re.search(ONLY_THERE[w.lang], said, re.I):
        return False
    if names[0].startswith("mail."):
        told = {x for x, words in FOLDERS[w.lang].items() if re.search(words, said, re.I)}
        return bool(told) and not folders(looks) <= told
    if names[0] == "sheet.tab":
        told = {tab for _, tab in looks if mentions(said, tab)}
        return len(told) < len(looks) and (bool(told) or not re.search(SEVERAL[w.lang], said, re.I))
    if names.count("calendar.week") > 1:
        return bool(re.search(ONE_WEEK[w.lang], said, re.I))
    return names == ["settings.search", "settings.page"] and not re.search(IN_SETTINGS[w.lang], said, re.I)


def deletes(change: Row) -> bool:
    return change.get("op") == "mail_move" and change["args"]["to"] == "trash"


def clipped(said: str, lang: str) -> bool:
    """Whether somebody who says this saves words that belong there."""
    parts = re.split(PARTS, said) if lang == "en" else []
    return bool(re.search(TELEGRAM[lang], said, re.I)) or not all(re.search(VERB, x, re.I) for x in (parts[:-1] if said[-1] == "?" else parts))


def fitting(w: World, thing: Thing, looks: list[list[str]], request: str, said: str) -> str:
    """The sentence in its final form, unless a program finds something wrong with it."""
    say, more, near, many = SAY[w.lang], asks.SAY[w.lang], thing.apart, len(thing.apart) > MOST_NAMED
    if said[-1] not in ".。!！?？":
        said += w.say("?", "？") if near else w.say(".", "。")
    if near and (said[-1] not in "?？" or sum(c in "?？" for c in said) > 1):
        raise Bad(f"{said!r}: " + more["one_question"])
    if near and (re.search(asks.BOTH[w.lang], said, re.I) or re.search(THOSE, said, re.I) or many and not re.search(asks.OPEN_QUESTION[w.lang], said, re.I)):
        raise Bad(f"{said!r}: " + more["both"])
    if len(near) == 1 and re.search(WHICH_ONE[w.lang], said, re.I):
        raise Bad(f"{said!r}: " + say["just_one"])
    if len(near) > 1 and re.search(THAT_ONE[w.lang], re.split(r"[.!;]\s+|[。！；，]", said)[-1], re.I):
        raise Bad(f"{said!r}: " + say["just_which"])
    if not near and re.search("[?？]", said):
        raise Bad(f"{said!r}: " + say["question_only"])
    if size(said, w.lang) > (LONGEST_OFFER if near else LONGEST)[w.lang]:
        raise Bad(f"{said!r}: " + more["too_long"])
    if clipped(said, w.lang):
        raise Bad(f"{said!r}: " + say["telegram"])
    if not re.search(NOT[w.lang], said, re.I):
        raise Bad(f"{said!r}: " + say["says_so"])
    if re.search(EXCUSE[w.lang], said, re.I):
        raise Bad(f"{said!r}: " + say["excuse"])
    if not names_it(w, thing, said):
        raise Bad(f"{said!r}: " + say["names_it"].format(words=thing.words))
    if unknown := unsaid(w, thing, request, said):
        raise Bad(f"{said!r}: " + say["unsaid"].format(words=" / ".join(unknown)))
    if not near and not re.search(FOLDER[w.lang] + "|" + EVERYWHERE[w.lang] if looks[0][0].startswith("mail.") and thing.sort != "label" else WHERE[w.lang], said, re.I) and not any(mentions(said, x) for name, *what in looks for x in what if name == "sheet.tab"):
        raise Bad(f"{said!r}: " + say["says_where"])
    if not near and half(w, looks, said):
        raise Bad(f"{said!r}: " + say["half"].format(where=where(w, looks)))
    if near and "拿" in said and thing.change["op"] not in TAKEN:
        raise Bad(f"{said!r}: " + say["taken"])
    if near and deletes(thing.change) and (re.search(PICKED[w.lang], said, re.I) or w.lang == "zh" and "删" not in said):
        raise Bad(f"{said!r}: " + say["deletes"])
    if many and re.search(EVERY_OTHER[w.lang], said, re.I):
        raise Bad(f"{said!r}: " + say["every_other"])
    if not any(name.endswith(".search") for name, *_ in looks) and folders(looks) != {*FOLDERS[w.lang]} and re.search(THOROUGH[w.lang], said, re.I):
        raise Bad(f"{said!r}: " + say["thorough"])
    if not asks.sentence(said, w.lang):
        raise Bad(f"{said!r}: " + more["headline"])
    own = marks([*near], "", w.lang)
    # "Thirty-eight" names none of the other sizes in the thirties.
    here = [mentions(said, x) or named(said, some - words_of(thing.words, w.lang), w.lang) for x, some in zip(near, own)]
    if many and any(here):
        raise Bad(f"{said!r}: " + more["too_many"])
    if not many and not all(here):
        raise Bad(f"{said!r}: " + more["name_them"].format(fits=" / ".join(near)))
    if not many and not asks.in_order(said, own, w.lang):
        raise Bad(f"{said!r}: " + more["other_order"].format(fits=" / ".join(near)))
    return said


def sentence(w: World, thing: Thing, said: str, looks: list[list[str]], writer: Model, reader: Model, rng: random.Random, tries: list[str]) -> str:
    """What the computer says once it has looked everywhere."""
    say, places = SAY[w.lang], where(w, looks)
    near = say["instead"].format(fits="\n".join(f"- {x}" for x in thing.apart)) + (say["many"] if len(thing.apart) > MOST_NAMED else "") if thing.apart else ""
    some = asks.wordings(w, writer, rng, say["write_near" if thing.apart else "write_nothing"], say["missing"].format(request=said, name=thing.name.replace(thing.words, as_said(thing.words, said, w.lang)), where=places, near=near), tries, partial(fitting, w, thing, looks, said))
    if some := asks.natural(reader, "missing", said, some):
        there = SAY["near"].format(fits=" / ".join(thing.fits)) if thing.fits else SAY["no_near"]
        prompt = SAY["read_missing"].format(today=spoken.date(w.today.isoformat(), "en"), request=said, name=thing.name, where=places, near=there, some="\n".join(f"{n}. {x}" for n, x in enumerate(some, 1)))
        got = read(reader, prompt, 200, verdicts=listed({"enum": ["right", "wrong", "empty", "odd"]}, len(some)))
        some = [x for x, verdict in zip(some, got["verdicts"]) if verdict == "right"]
    if not some:
        raise Bad(asks.SAY[w.lang]["stiff"])
    return rng.choice(some)


def heard(left: World, changes: list[Row], talk: dict[str, str], reader: Model) -> None:
    """Whether the other model hears the same from the whole dialogue. Nobody has to answer a sentence that is no question."""
    if why := asks.agreed(left, merged(left, changes), talk, reader, ("clear", "no answer")):
        raise Bad(f"{talk['answer']!r}: {why}")


def answer(left: World, thing: Thing, meant: int | None, said: str, sentence: str, writer: Model, reader: Model, rng: random.Random, tries: list[str]) -> Row:
    """The person takes one of the things that are there, or none."""
    say, more = SAY[left.lang], asks.SAY[left.lang]
    text = say["leaves_it"] if meant is None else say["takes_it" if len(thing.near) == 1 else "takes_one"].format(meant=thing.apart[meant])
    prompt = more["answer"].format(me=left.people["me"]["name"], request=said, question=sentence, meant=text, rules="")
    got = asks.tidy(left, asks.write(left, writer, rng, more["write_answer"], prompt, tries, record(answer=ANSWER))["answer"])
    if size(got, left.lang) > asks.LONGEST_ANSWER[left.lang]:
        raise Bad(f"{got!r}: " + more["too_long"])
    if meant is not None and len(thing.near) > 1 and not (mentions(got, thing.apart[meant]) or named(got, marks([*thing.apart], "", left.lang)[meant], left.lang)):
        raise Bad(f"{got!r}: " + more["no_answer"])
    if meant is None and (not re.search(CALLS_OFF[left.lang], got, re.I) or re.search(STILL_WANTS[left.lang], got, re.I)):
        raise Bad(f"{got!r}: " + say["says_no"])
    if meant is None and read(reader, SAY["read_answer"].format(request=said, question=sentence, answer=got), 60, next=NEXT)["next"] != "stop":
        raise Bad(f"{got!r}: " + say["says_no"])
    if meant is not None and deletes(thing.change) and re.search(PICKED[left.lang], got, re.I):
        raise Bad(f"{got!r}: " + say["deletes"])
    changes = [] if meant is None else routed(left, [thing.near[meant]], f"{said} . {got}", rng)
    heard(left, changes, {"request": said, "question": sentence, "answer": got}, reader)
    return {"kind": "answer", "text": got, "when": {}, "changes": changes, "goal": merged(left, changes)}


def straight(w: World, change: Row) -> list[str]:
    """The ways to do this that don't look up once more what the computer has found by then."""
    ways = OPERATIONS[change["op"]].routes(w, **change["args"])
    return [way for way in ways if not way.startswith("search")] or ways


def routed(w: World, changes: list[Row], said: str, rng: random.Random) -> list[Row]:
    """The changes with ways that search only for what the person has said."""
    ways = by_the_words(w, [c | {"route": rng.choice(straight(w, c))} for c in changes], said)
    if ways is None:
        raise Bad(f"{said!r}: " + REQUESTS[w.lang]["search"])
    return ways


def another(left: World, thing: Thing, held: Sequence[str], rng: random.Random) -> Row | None:
    """The same with something that is there."""
    op, a = thing.change["op"], thing.change["args"]
    same = ("to", "shown") if op != "saved_for_later" else ("to",)
    some = [x for x in OPERATIONS[op].choices(left) if all(x[k] == a[k] for k in same if k in a) and len(x.get("mails", "1")) == 1 and x.get("on", True) and not x.get("value", "").startswith("=")]
    if op == "setting":
        some = [x for x in some if x["name"].startswith("bt.")]
    if op == "mail_label":
        some = [x for x in some if x["mails"] == a["mails"]] if thing.sort == "label" else [x for x in some if x["label"] == a["label"]]
    if thing.sort == "in the cart" and op == "cart":
        some = [x for x in some if x["product"] in left.cart and not x["count"]]
    some = [x for x in some if x != a and not kinds(merged(left, [wish(op, **x)])) & {*held}]
    return wish(op, **rng.choice(some)) if some else None


def put_right(left: World, change: Row, said: str, sentence: str, writer: Model, reader: Model, rng: random.Random, tries: list[str]) -> Row:
    """The person has had it wrong and says what is really meant."""
    say, more = SAY[left.lang], asks.SAY[left.lang]
    w = copy(left)
    w.brief = rng
    typed = asks.exact(left, change)
    rules = "\n" + more["exact_answer"].format(words=" / ".join(typed)) if typed else ""
    got = asks.tidy(left, asks.write(left, writer, rng, say["write_next"], say["next"].format(me=left.people["me"]["name"], request=said, sentence=sentence, notes=f"- {note(w, change)}", rules=rules), tries, record(said=ANSWER))["said"])
    if size(got, left.lang) > LONGEST_NEXT[left.lang] + size(" ".join(typed), left.lang) or re.search("[?？]", got):
        raise Bad(f"{got!r}: " + more["too_long"])
    if "发错" in got:
        raise Bad(f"{got!r}: " + more["odd"])
    if lost := [x for x in typed if not mentions(got, x)]:
        raise Bad(f"{got!r}: lacks the words {lost}")
    changes = routed(left, [change], f"{said} . {got}", rng)
    heard(left, changes, {"request": said, "question": sentence, "answer": got}, reader)
    return {"kind": "ask", "text": got, "when": {}, "changes": changes, "goal": merged(left, changes)}


def something_else(left: World, picker: Picker, name: str, writer: Model, reader: Model) -> Row:
    """A request that has nothing to do with the first one."""
    change = next(c for c in iter(lambda: picker.change(APPS, True), 0) if c and c["op"] != "chat_answer")
    goal = merged(left, [change])
    row = whole_request(left, {"id": name, "contents": left.name, "lang": left.lang, "changes": [change], "goal": goal}, writer, reader)
    if "request" not in row or re.search(REASON[left.lang], row["request"], re.I):
        raise Bad("; ".join(row["tries"][-2:]) or "a reason")
    return {"kind": "ask", "text": row["request"], "when": {}, "changes": row["changes"], "goal": goal}


ANSWER = text(200, 1)
LONGEST_NEXT = {"en": 20, "zh": 30}


def tried(step: Callable[[list[str]], Any], tries: list[str], most: int = TRIES) -> Any:
    """What a step gives, after some tries, or None."""
    here: list[str] = []
    for _ in range(most):
        try:
            return step(here[-2:])
        except (Bad, Unfinished) as problem:
            here.append(str(problem) or "cut off")
            tries.append(here[-1])
    return None


def at_the_end(w: World, changes: list[Row], talk: str, writer: Model, reader: Model, rng: random.Random, tries: list[str]) -> Row:
    """What the computer says once everything is done. Nothing in some tasks, and if no try was good."""
    done = tried(partial(asks.told_at_the_end, w, changes, talk, writer, reader, rng), tries) if changes and rng.random() < ENDS else None
    return {"done": done} if done else {}


def both(w: World, thing: Thing, name: str, seed: int, writer: Model, reader: Model) -> list[Row]:
    """The task in which the thing is missing, and the one in which it is there. Only the reasons if one of them cannot be written."""
    rng, tries = random.Random(f"{name} {thing.change}"), []
    left = asks.contents(take_out(w.folder, thing.gone)) if thing.gone else w
    picker = Picker(left, f"{seed} {name}")
    start = first_screen(w, picker, thing)
    row = {"id": name, "contents": left.name, "lang": w.lang, "sort": thing.sort, "start": start}
    dropped = lambda: [row | {"tries": tries, "change": thing.change}]
    if (found := tried(lambda _: wanted(w, left, thing, name, start, writer, reader, rng, tries), tries, 2)) is None:
        return dropped()
    there, looks = found
    said = there["request"]
    if (missing := tried(partial(sentence, left, thing, said, looks, writer, reader, rng), tries)) is None:
        return dropped()
    line, what = None, ABSENT if thing.near else CANNOT
    if thing.near:
        meant = rng.randrange(len(thing.near)) if rng.random() < TAKES_ANOTHER else None
        line = tried(partial(answer, left, thing, meant, said, missing, writer, reader, rng), tries)
        after = "answer"
    else:
        after, change = rng.choice(AFTERWARDS), another(left, thing, picker.held, rng)
        if after == "another way" and change is not None:
            line = tried(partial(put_right, left, change, said, missing, writer, reader, rng), tries)
        elif after != "nothing":
            line = tried(lambda _: something_else(left, picker, f"{name} {len(tries)}", writer, reader), tries)
    if line is None and after != "nothing":
        return dropped()
    talk = line["text"] if after == "something else" else f"{said} {missing} {line['text'] if line else ''}"
    ends = at_the_end(left, line["changes"], talk, writer, reader, rng, tries) if line else {}
    there |= at_the_end(w, there["changes"], said, writer, reader, rng, tries)
    apps = {start["app"], *(OPERATIONS[c["op"]].app for c in (thing.change, *(line["changes"] if line else [])))}
    row |= {"apps": sorted(apps), "kinds": there["kinds"], "changes": [], "goal": {}, "request": said, "lines": [line] if line else [], "looks": there["looks"], "tries": tries, **ends,
            "asks": {"what": what, "names": "", "apart": [*thing.apart], "places": [*range(len(thing.apart))], "others": [], "broken off": False, "question": missing}}
    return [row, there | {"sort": thing.sort}]


def functions(lang: str, number: int, writer: Model, seed: int) -> list[Row]:
    """What people do in the settings of other computers, about one of the topics. What the pages name already is left out."""
    say, texts, out = SAY[lang], page_texts(lang), {}
    pages, known = {texts[name]: name for name in SETTINGS}, (", " if lang == "en" else "、").join(dict.fromkeys(texts.values()))
    each = record(name=text(40, 2), after=text(160, 6), word=text(24, 2), page={"enum": [*pages]})
    prompt = say["functions"].format(settings=known, count=FUNCTIONS, about=say["about"][number])
    try:
        got = writer.ask(say["write_functions"], prompt, record(functions=listed(each, FUNCTIONS)), temperature=0.9, seed=100 * seed + number, tokens=3000)["functions"]
    except Unfinished:
        return []
    for f in got:
        word = f["word"].strip()
        if mentions(f["name"], word) and not any(word.lower() in x.lower() for x in texts.values()):
            out.setdefault(word.lower(), f | {"word": word, "page": pages[f["page"]]})
    return [*out.values()]


def asked_for(w: World, f: Row, others: list[Row], writer: Model, reader: Model, rng: random.Random, tries: list[str]) -> str:
    """The request for something that the settings lack. The other model has to tell from it what this is."""
    say, more = REQUESTS[w.lang], asks.SAY[w.lang]
    prompt = say["request"].format(me=w.people["me"]["name"], job=w.about["life"]["job"], today=spoken.date(w.today.isoformat(), w.lang), notes=f"- {f['after']}", style=rng.choice(asks.STYLES[w.lang]), rules="\n" + say["exact"].format(words=f["word"]))
    said = asks.tidy(w, asks.write(w, writer, rng, say["write"], prompt, tries, record(request=text(300, 4)))["request"])
    if not mentions(said, f["word"]):
        raise Bad(f"{said!r}: lacks the words {[f['word']]}")
    if re.search(REASON[w.lang], said, re.I) or re.search(asks.STATE[w.lang], said, re.I):
        raise Bad(f"{said!r}: " + more["reason"])
    if re.search(TYPING[w.lang], said, re.I):
        raise Bad(f"{said!r}: " + SAY[w.lang]["typing"])
    if (last := re.search(r"[.!?。！？]\s*([\w']+)\W*$", said)) and mentions(said[: last.start()], last[1]):
        raise Bad(f"{said!r}: " + more["odd"])
    some = rng.sample(others, min(AMONG - 1, len(others)))
    some.insert(rng.randrange(len(some) + 1), f)
    after = "\n".join(f"{n}. {x['after']}" for n, x in enumerate(some, 1))
    settings = w.say(", ", "、").join(dict.fromkeys(page_texts(w.lang).values()))
    got = read(reader, SAY["read_function"].format(settings=settings, request=said, some=after), 60, sounds=SOUNDS, wants={"enum": [*range(len(some) + 1)]}, there={"enum": ["yes", "no"]})
    if got["sounds"] != "clear":
        raise Bad(f"{said!r}: " + more[got["sounds"].replace(" ", "_")])
    if got["wants"] != some.index(f) + 1:
        raise Bad(f"{said!r}: " + SAY[w.lang]["other_function"].format(after=f["after"]))
    if got["there"] == "yes":
        raise Bad(f"{said!r}: " + SAY[w.lang]["no_function"])
    return said


def no_function(w: World, f: Row, others: list[Row], name: str, seed: int, writer: Model, reader: Model) -> list[Row]:
    """A request for something that the settings lack, and one for something that they have, which is looked for in the same way."""
    rng, tries, picker = random.Random(f"{name} {f['name']}"), [], Picker(w, f"{seed} {name}")
    thing = Thing("function", (), {}, (), f["word"], w.say(f"a setting for this: {f['name']}", f"“{f['name']}”这项设置"))
    looks = [["settings.search", f["word"]], ["settings.page", f["page"]]]
    row = {"id": name, "contents": w.name, "lang": w.lang, "sort": thing.sort, "function": f["after"], "start": picker.start([wish("setting", name="wifi", value="")], False)[0]}
    dropped = lambda: [row | {"tries": tries, "change": f}]
    if (said := tried(partial(asked_for, w, f, others, writer, reader, rng), tries)) is None or (missing := tried(partial(sentence, w, thing, said, looks, writer, reader, rng), tries)) is None:
        return dropped()
    line, ends = None, {}
    if rng.random() < 0.5:
        if (line := tried(lambda _: something_else(w, picker, f"{name} {len(tries)}", writer, reader), tries)) is None:
            return dropped()
        ends = at_the_end(w, line["changes"], line["text"], writer, reader, rng, tries)
    change = next(filter(None, (picker.change(("settings",), False) for _ in range(50))))
    control, goal = w.controls[change["args"]["name"]], merged(w, [change])
    start = next(s for s in iter(lambda: picker.start([change], False)[0], None) if s["app"] != "settings" or s.get("setpage") != (control.sub or control.page))
    there = whole_request(w, {"id": f"{name}-there", "contents": w.name, "lang": w.lang, "apps": sorted({start["app"], "settings"}), "start": start, "kinds": sorted(kinds(goal)), "changes": [change], "goal": goal}, writer, reader)
    if "request" not in there or re.search(REASON[w.lang], there["request"], re.I):
        tries += there["tries"]
        return dropped()
    words = control.search[w.lang == "zh"]
    ways = [["settings.search", words]] * mentions(there["request"], words) + [["settings.page", control.page, control.sub or ""]]
    there |= {"twin": name, "sort": thing.sort, "looks": {"places": ways, "target": [*dict.fromkeys(f"settings.{control.rect.format(value)}" for value in control.values)]}, **at_the_end(w, there["changes"], there["request"], writer, reader, rng, tries)}
    apps = {row["start"]["app"], "settings", *(OPERATIONS[c["op"]].app for c in (line["changes"] if line else []))}
    row |= {"apps": sorted(apps), "kinds": [], "changes": [], "goal": {}, "request": said, "lines": [line] if line else [], "looks": {"places": looks, "target": []}, "tries": tries, **ends,
            "asks": {"what": CANNOT, "names": "", "apart": [], "places": [], "others": [], "broken off": False, "question": missing}}
    return [row, there]


SETTINGS = "wifi", "bluetooth", "notifications", "sound", "focus", "general", "appearance", "displays", "battery", "privacy", "keyboard", "datetime"


def pick(folders: list[Path], near: int, nothing: int, seed: int) -> list[tuple[Path, Thing]]:
    """So many things out of all contents: the same share of every sort, and of every operation within it. Functions come later."""
    rng, held, pool, out = random.Random(f"absent {seed}"), Picker(World(folders[0]), seed).held, defaultdict(lambda: defaultdict(list)), []
    for folder in folders:
        w = World(folder)
        for thing in things(w, random.Random(f"{w.name} {seed} things"), [*held]):
            pool[thing.sort][thing.change["op"]].append((folder, thing))
    used = Counter[Any]()
    for sorts, count in ((ALIKE, near), (ALONE, nothing)):
        for sort in sorts:
            some = {op: rng.sample(each, len(each)) for op, each in sorted(pool[sort].items())}
            for _ in range(min(round(count / len(sorts)), sum(map(len, some.values())))):
                # What has been used the least comes next: first the operation, then the thing, then the contents.
                op = min((op for op in some if some[op]), key=lambda op: used[sort, op])
                folder, thing = best = min(some[op], key=lambda x: (used[x[0], x[1].gone], used[x[0]]))
                some[op].remove(best)
                out.append(best)
                used.update([(sort, op), (folder, thing.gone), folder])
    return out


def make(worlds: Path, out: Path, near: int, nothing: int, writer: Model, reader: Model, at_once: int, seed: int) -> None:
    exam, done = asks.left_out(worlds), Counter()
    folders = [p.parent for p in sorted(worlds.glob("*/world.json")) if p.parent.name not in exam and "namesakes" not in part(p.parent, "world")]
    picked, count, rng = pick(folders, near, nothing, seed), round(nothing / len(ALONE)), random.Random(f"functions {seed}")
    langs = {folder: part(folder, "world")["lang"] for folder in folders}
    jobs: list[Callable[[], list[Row]]] = [partial(lambda folder, thing, name: both(asks.contents(folder), thing, name, seed, writer, reader), folder, thing, f"absent-{folder.name}-{seed}-{n:04d}") for n, (folder, thing) in enumerate(picked)]
    with ThreadPoolExecutor(at_once) as pool, out.open("w", encoding="utf-8") as f, out.with_suffix(".dropped.jsonl").open("w", encoding="utf-8") as g:
        lacks = {lang: [each for some in pool.map(lambda number: functions(lang, number, writer, seed), range(len(SAY[lang]["about"]) if count else 0)) for each in some] for lang in sorted({*langs.values()})}
        for n in range(count):
            folder = rng.choice(folders)
            if some := lacks[langs[folder]]:
                wants = some[n % len(some)]
                others = [x for x in some if x["name"] != wants["name"]]
                jobs.append(partial(lambda folder, wants, others, name: no_function(asks.contents(folder), wants, others, name, seed, writer, reader), folder, wants, others, f"absent-{folder.name}-{seed}-f{n:03d}"))
        for ended in as_completed([pool.submit(job) for job in rng.sample(jobs, len(jobs))]):
            for row in ended.result():
                (f if "request" in row else g).write(json.dumps(row | {"use": "training", "sources": asks.sources(row)}, ensure_ascii=False) + "\n")
                done[row["sort"], "asks" in row, "request" in row] += 1
            f.flush()
            g.flush()
    for (sort, missing, well), n in sorted(done.items()):
        print(f"{sort}, {'dropped' if not well else 'missing' if missing else 'there'}: {n}")
