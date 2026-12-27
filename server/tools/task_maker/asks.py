"""Makes requests that leave one thing open, so that the computer has to ask before it can go on.

    python -m task_maker asks worlds asks.jsonl --count 600 --writer writer.sock --reader reader.sock

Several things fit what the request names, or a detail is missing that nobody can look up. A program picks what is open, what could be meant
and what is meant. One model writes what the person and the computer say. Only for the answer it is told what is meant, so neither the request nor
the question can give it away. The other model sees the contents, and has to find that the request alone leaves open just this, and that the whole
dialogue asks for just the change that was picked. Of several wordings for what the computer says it takes only those that somebody who sits next to
the person would really use. With every such task comes a second one with the same change and the same start, in which the request leaves nothing open.

Nothing is asked for that has a good value of its own and is easily changed later, such as the day of something that is to be at nine: it is today.
"""

import json
import random
import re
import tomllib
from collections import Counter, defaultdict
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import suppress
from copy import copy
from dataclasses import dataclass
from datetime import date, timedelta
from functools import partial
from pathlib import Path
from typing import Any

from closed_loop.tasks_world import calendar as cal
from closed_loop.tasks_world.core import CJK, mentions, tok

from . import spoken
from .contents import HERE, SCENES, Bad, says_time
from .kinds import kinds
from .make import CART, TRIES, Picker, alike, by_the_words, exact, faithful, note, plain, understood
from .make import SAY as REQUESTS
from .make import finish as whole_request
from .model import READER, WRITER, Model, Unfinished, listed, record, text
from .operations import OPERATIONS
from .tasks import APPS, Row, merged
from .turns import different
from .world import World

SAY = tomllib.loads((HERE / "asks.toml").read_text(encoding="utf-8"))
# Which of several things is meant, and the details that can be missing, with their shares.
WHICH = {"mail": 26, "product": 12, "cart": 6, "event": 7, "cell": 7}
DETAILS = {"time": 11, "when": 5, "value": 8, "color": 6, "size": 2, "setting": 6, "label": 5, "title": 3, "words": 2}
NEAR, WITH_MORE, BROKEN_OFF = 0.5, 0.2, 0.15
# How many of the requests in which something else is clear begin with what is open, and how many of the mails are by one of two people with the same name.
OPEN_FIRST, NAMESAKES = 1 / 3, 9 / 26
MOST_NAMED = 3
# So many minutes of a day can be seen at once in the calendar.
SHOWN = 540
MOST = 10
# After so many answers that won't do, the question is written anew.
ANSWERS = 3
# How many of the tasks in which something is done have a sentence of the computer at the end.
ENDS = 1 / 2
# So many characters of a title can be read on an event in the calendar.
ROOM = {"en": 15, "zh": 9}
# Where a request can be cut in two.
JOINT = {"en": r"[,;.](?= )|(?= (?:before|and|then|also|but|plus)\b)", "zh": "[，。；、]|(?=然后|再|另外|还有|顺便|同时|并)"}
# The numbers of one row are taken for the same sort of thing if the largest is at most so many times the smallest.
LIKE = 2.5
LONGEST = {"en": 12, "zh": 20}
LONGEST_ANSWER = {"en": 10, "zh": 16}
OTHERS = 3
# So many wordings the writer gives at once for what the computer says.
WORDINGS = 5
STYLES = {lang: [x for x in REQUESTS[lang]["styles"] if "reason" not in x and "原因" not in x] for lang in ("en", "zh")}
# So many words of a title are still said the way they stand there.
TITLE = {"en": 3, "zh": 7}
HOURS = (-240, -150, -90, 90, 150, 240)
# Words of somebody who knows that something is open, to whom it is all the same, or who has spoken about it before.
HINTS = {"en": r"\b(the right one|(i|we) (said|mentioned|discussed|talked)|last time|as before|(any|some) other|(something|anything) (else|different)|(another|a (new|different)) (number|value|amount|figure)|what it should|whenever|whichever|whatever|some ?time|someday|any (time|day|color|size|one)|don't (know|remember)|not sure|no idea|doesn't matter|(you|just) (pick|choose|decide)|(pick|choose) (a|an|any|one|some|something)|haven't (decided|thought)|either|i guess|one of (the|those|these|my) (mails|emails|keyboards|products))\b",
         "zh": "刚才|刚刚|上次|之前说|别的[数值]|[换改]个[数值]|写[上点](东西|什么|内容)|随意|随便|都行|都可以|不确定|不知道|还没想好|先不定|再说吧|你看着|你来[选挑定]|(帮我|给我|你|随手)[挑选]|[挑选]一?[个款种]|哪天|哪个|哪款|哪一|几点|什么时候|不管|任意|忘了|记不清|说不清|没[定想]好?|没确定|怎么[^，。]{1,6}(好|合适)|个不是"}
# Titles in the shop that name a color or a size. Whoever asks for another one seems to ask for something else.
LOOK = {"en": r"\b(black|white|gr[ae]y|blue|red|green|brown|tan|olive|navy|pink|orange|yellow|purple|silver|gold|beige|cream|ivory)\b|(?<!\d)(3[3-9]|4\d)(?!\d)", "zh": r"[黑白灰蓝红绿棕褐粉橙黄紫银金青]|(?<!\d)(3[3-9]|4\d)(?!\d)"}
# Something that is said about an event besides its day.
SOME_EVENT = {"en": r"\b(the|that|my) (?!calendar|same|only|whole|other|today|tomorrow|[a-z]+day)[a-z]+ (event|meeting|appointment)\b", "zh": "[^，。、的零一二三四五六七八九十月号日周天今明后晚早上下午那这个把给在我帮你请将]{2,}(的|[那这]个?)?(日程|活动)"}
# Whoever wants one thing gone from the cart says so, or else it sounds as if everything is to go.
ONE_THING = {"en": r"\b(one|something|item|thing|product)\b", "zh": "[一那某][个样件款只]"}
# This only asks how things are.
STATE = {"en": r"^(is|are|was|were|does|do|did|has|have|what|which|why|how|when|where|who)\b", "zh": "是不是|有没有|是否|[是有]多少|[是有]什么"}
# Whoever wants a bit more or less gets it, and nobody asks how much.
RELATIVE = {
    "en": r"\b(a (little|bit|tad|touch)|slightly|bigger|smaller|larger|wider|narrower|higher|lower|taller|shorter|brighter|darker|dimmer|louder|quieter|softer|increase|decrease|enlarge|reduce|raise|shrink|widen|(turn|bring)\b.*\b(up|down))\b",
    "zh": "一[点些]|点儿|[调弄改变放加增减缩拉][大小高低亮暗宽窄长短快慢]|[大小高低亮暗宽窄长短快慢]点|更[大小高低亮暗宽窄长短快慢]",
}
# A reason that somebody has made up, and names of months and days that nobody says that short.
REASON = {"en": r"\b(since|because|so that|in order to|now that)\b|^as (i|we|it|my)\b|running out of|^to \w+ [^,]{3,60},|, so (please|can|could|add|just|let|put|change)\b|\btoday is\b", "zh": "因为|由于|为了|既然|省得|免得|不然|好让|今天是"}
WHOLE = {x[:3].casefold(): x for x in (*spoken.MONTHS, *spoken.DAYS["en"])} | {"sept": "September", "tues": "Tuesday", "thur": "Thursday", "thurs": "Thursday"}
SHORT = rf"\b({'|'.join(x for x in WHOLE if x != 'may')})\b"
COMMON = {*"the and for from with your you our its are was has have this that will new all any not about one two who what when".split()}
OPEN_QUESTION = {"en": r"\b(what|which|when|how)\b", "zh": "几|什么|哪|多少|多[大宽高长]|怎么|怎样|啥"}
# Nobody who spoke of one thing means two of them.
BOTH = {"en": r"\b(both|neither|all of (them|these|those)|all (two|three))\b", "zh": "都要|都是|两[个封样]都|还是都|都[\u4e00-\u9fff]{1,4}[吗么?？]|全(都|部|删|移|挪|归|要|拿)"}
# If it is open which one is meant, somebody who asks for an amount or a time asks for something else.
OTHER = {"en": r"\bhow (much|many|big|large|long|high|wide)\b|\bwhat (time|size|colou?r|number|value|day)\b", "zh": "多少|几点|几号|多[大宽高长]|怎么|什么时候"}
# Sorts of events, which only somebody can name who sees them in a title.
SORTS = {"en": r"\b(meeting|appointment|call|lunch|dinner|breakfast|brunch|class|lesson|session|party|trip|visit|review|workshop)\b", "zh": "会议|开会|聚会|聚餐|[早午晚]饭|[早午晚]餐|上课|课程|约会|预约|培训"}
# Words in a question, and what has to be open for them to fit.
VERBS = (
    ({"en": r"\b(write|writing)\b", "zh": "写|填"}, {"words", "title", "value", "cell", "event"}),
    ({"en": r"\b(remove|delete|drop|get rid)\b", "zh": "删|去掉|拿掉|扔"}, {"mail", "cart"}),
    ({"en": r"\b(change|replace)\b", "zh": "改|换"}, {"title", "words", "value", "setting", "cell", "event"}),
)
# This way nobody says where something is to be written.
MISPLACED = "把[^，。]*里[写加]上?$"
# A sentence has one of these. A headline has none.
SENTENCE = {"en": r"\b(the|an?|your|its|their|this|that|these|those|is|are|was|were|has|have)\b", "zh": "[了有是在着成到已叫变]"}
# These words tell which mail is meant: the newest one.
NEWEST = {"en": r"\b(latest|newest|most recent|just (sent|came|come|arrived|got|received)|that just)\b", "zh": "刚发|刚到|刚收|刚寄|刚来|最新|最近的?那|最近发"}
# Whoever says this means something that is there already: an event, a thing in the cart, or a label that is to go.
MOVED = {"en": r"\b(reschedul|postpon|shift|push back|move)\w*\b", "zh": "挪|改期|推迟|提前到|移到|调到|改到"}
IN_CART = {"en": r"\b(change|switch|swap|make|update|replace)\b((?!\b(and|put|add)\b)[^.,])*\bin (my|the) (shopping )?(cart|basket)\b", "zh": "购物车里面?的?[那这我]"}
NEW_LABEL = {"en": r"\b(chang|replac|switch|swap)\w*\b[^.,]{0,60}\b(label|tag)|\b(label|tag)\b[^.,]{0,30}\b(chang|replac|switch|swap)\w*\b", "zh": "标签[^，。,]{0,8}(换成|改成|改为|换为|变成)|(换成|改成|改为|换为|换个|改个)[^，。,]{0,14}标签"}
SAYS_DAY = {"en": rf"\b(today|tonight|tomorrow|this (morning|afternoon|evening)|{'|'.join(spoken.DAYS['en'])}|the \w+(st|nd|rd|th))\b", "zh": "今天|今晚|今早|明天|明早|明晚|后天|(周|星期|礼拜)[一二三四五六日天末]|[一二三四五六七八九十]+[号日]"}
ASKS_DAY = {"en": r"\b(when|day|date)\b", "zh": "哪天|哪一天|几号|什么时候|何时|(周|星期)几|日期|时间"}
ASKS_HOUR = {"en": r"\b(when|time|hour)\b", "zh": "几点|什么时候|何时|时间|时刻"}
NEAR_DAYS = {"en": ((r"\b(today|tonight|this (morning|afternoon|evening))\b", 0), (r"(?<!day after )\btomorrow\b", 1), (r"\bday after tomorrow\b", 2)), "zh": (("今天(?!太|很|真|好|有点|实在|事)|今晚|今早", 0), ("明天|明早|明晚", 1), ("(?<!大)后天", 2))}
WEEKDAY = {"en": [rf"\b(?P<week>next |this |last )?{day}\b" for day in map(str.lower, spoken.DAYS["en"])], "zh": [f"(?P<week>下下|下个?|这个?|本)?(周|星期|礼拜){day}" for day in ("一", "二", "三", "四", "五", "六", "[日天]")]}
# Some mean the first Friday from now by next Friday, and others the one after it.
WEEKS = {"this ": 0, "这": 0, "这个": 0, "本": 0, "下": 1, "下个": 1, "下下": 2}
# The whole sentence only tells that something is done, and not what.
ONLY_DONE = {"en": r"^((?! (now|and|is|are|has|have|in|on|to) )[^,.])*? (is|are) (all |now |already )?(done|all set|ready|taken care of|sorted|handled|finished|completed?)( now)?[.!]?$", "zh": "^((?!加|定|改|设|归|删|移|放|换|标|打|写|变|安排|关|开|填)[^，。])*(搞定|弄完|弄好|办好|办完|处理好|处理完|完成)了?[。！]?$"}
# After something was opened, the sentence says that it is there. A color or a size is never all that there is to say.
OPENED = {"en": r"\b(open|opened|up|here('s| is| are)|screen|showing|shown|looking at)\b", "zh": "开|屏幕|出来|调出|这[儿里]|显示|搜[到好]|找到"}
OPENS = {"mail_open", "mail_file", "event_open", "photo_open", "product_open", "chat_open"}
# What a thing can be at the end: this tells what was done with it. Everything else after "is" only tells what the thing is like.
AFTER_IS = r"((both|all|already|also|just|always) )*(now|in|on|off|up|out|at|gone|back|away|ready|down|over|there|here|under|called|open|set|put|sent|cut|kept|left|made|taken|written|hidden|done|paid|reset|shut|(?!red\b)\w+ed)\b"
LIKE_THIS = {"en": rf"(?<!\bhere )\b(is|are) (?!{AFTER_IS}|[^.,]*\bnow\b)|^(we|you) have\b|\bthere('s| is| are)\b", "zh": "是[^，。]{0,6}[色码号]的|里有[^了]|(^|[，。])(?!屏幕|这|现在)[^，。]*是[^，。了]*([，。]|$)"}
BY_YOU = {"en": r"^you (just |now )?(put|added|moved|archived|labell?ed|renamed|changed|set|deleted|removed|took|wrote|turned|switched|scheduled|saved|made)\b", "zh": "^你(把|给|刚|已经|改|加|删|设|换|移)"}
# What a sentence at the end can claim, and the changes of which it is true.
CLAIMS = {
    "archive": {"en": r"\barchiv", "zh": "归档|存档"}, "archived": {"en": r"\barchived\b|\b(in|into|to) (the |your |my )?archive\b", "zh": "归档[了好完]|[在到进]归档"}, "read": {"en": r"\bi('ve| have)? (read|checked|reviewed)\b", "zh": "[看读查]过了"}, "save": {"en": r"\bsaved?\b", "zh": "稍后购买|保存"}, "buy": {"en": r"\b(bought|ordered|purchased|order is|checked out)\b", "zh": "(?<!购)买(了|好|到|下)|下单|订好"},
    "delete": {"en": r"\b(deleted|trash|removed|got rid|gone|threw)\b", "zh": "删|扔|清掉|没了|不在了|拿掉|移除|去掉"},
    "new event": {"en": r"\b(added|created|scheduled|made) (a|an|the|your|that) (new )?(event|meeting|appointment)\b|\bnew event\b", "zh": "日程(加好|加上了|建好|排好|安排好)|(加|建|添)了?(个|一个|好)?(新的?)?日程"},
}
TRUE = {
    "archive": lambda c: c["op"] == "mail_move" and c["args"]["to"] == "archive", "archived": lambda c: c["op"] == "mail_move" and c["args"]["to"] == "archive", "read": lambda c: False, "save": lambda c: c["op"] == "saved_for_later", "buy": lambda c: False,
    "delete": lambda c: c["op"] == "mail_move" and c["args"]["to"] == "trash" or c["op"] == "cart" and not c["args"]["count"] or c["op"] in ("saved_for_later", "setting", "event_title"),
    "new event": lambda c: c["op"] == "event_new",
}
# No sentence ends with one of these.
CUT_OFF = {"en": r"\b(in|the|an?|and|or|is|are|was|your|my|from|by)[.!?]?$", "zh": "[把和与在被从或][。！？]?$"}
# This is how forms and announcements talk.
STIFF = {"en": r"\b(is|are) (meant|to be)\b|\b(has|have) been (set|updated|added|changed|completed|successfully)\b|\bsuccessfully\b|\bplease (specify|provide|select)\b|\bas requested\b|\b(re|fwd?):", "zh": "已(?!经)|[按照]要求|设置为|设置完成|成功|请指定|请提供|请选择|需添加|需要添加|[该此](邮件|日程|文件|商品|标签|表格|文档)|\b(re|fwd?)[:：]|(回复|转发)[:：]"}
# Words that tell only that something was done, or where.
EMPTY = {
    "en": {*"calendar event mail email cart shopping label labeled title titled called notes note sheet number column value setting settings archive archived deleted done changed updated added set put now there".split()},
    "zh": {*"日程 日历 历里 邮件 购物 物车 车里 归档 标签 标题 备注 数字 工作 作表 表里 设置 现在 已经 改成 换成 数量 量是 时间 间是 里有 有了 写着 删掉 掉了 留在 在稍 稍后 后购 购买 叫做".split()},
}


@dataclass(frozen=True)
class Gap:
    """`wishes` has the changes that the words would allow. The first one is meant. `names` is how the request speaks of the thing if several
    fit, `apart` tells what fits apart, in the order of the wishes, and `places` has where each of these stands on the screen."""

    what: str
    wishes: tuple[Row, ...]
    names: str = ""
    apart: tuple[str, ...] = ()
    places: tuple[Any, ...] = ()


def whole(head: str) -> str:
    """The head of a column, with months and days the way they are said."""
    return re.sub(r"\d+(?=月)", lambda found: spoken.number(int(found[0]), "zh"), WHOLE.get(head.casefold(), head))


def in_the_calendar(title: str, lang: str) -> str:
    """As much of a title as can be read on an event in the calendar. The last word is known if more than half of it is there."""
    if lang == "zh":
        return title[: ROOM[lang]]
    words, out = title.split(" "), []
    while words and len(" ".join([*out, words[0]])) - ROOM[lang] < len(words[0]) / 2:
        out.append(words.pop(0))
    return " ".join(out) or title[: ROOM[lang]]


def whole_heads(w: World) -> World:
    """The same contents, in which the columns are called what people call them."""
    w = copy(w)
    w.sheets = {name: {ref: whole(v) if ref[1:] == "1" else v for ref, v in cells.items()} for name, cells in w.sheets.items()}
    return w


def wish(op: str, **args) -> Row:
    return {"op": op, "args": args, "route": ""}


def brief(w: World) -> str:
    """What a request can be about, without what stands inside of mails and chats: whether somebody has written about it is for a program to say."""
    price = lambda p: f"{p['id']} | {w.kinds[p['cat']]} | {p['title']} | {p['price']} | {', '.join(c['name'] for c in p['colors'])} | {', '.join(map(str, p['sizes']))}{'' if p['stock'] else ' | sold out'}"
    out = [f"NOW {w.today:%A}, {w.now:%Y-%m-%d %H:%M}", "", "MAIL: id | folder | from | subject | labels", *(f"{i} | {m['folder']} | {m['from']['name']} | {m['subject']} | {', '.join(w.labels[x] for x in m['labels'])}" for i, m in w.mails.items())]
    out += ["LABELS: " + ", ".join(f"{i} = {n}" for i, n in w.labels.items()), "", "CALENDARS: " + ", ".join(f"{i} = {n}" for i, n in w.calendars.items()), "EVENTS: id | day | time | title | calendar"]
    out += [f"{e['id']} | {date.fromisoformat(e['date']):%A} {e['date']} | {'all day' if e['allDay'] else e['start'] + '-' + e['end']} | {e['title']} | {w.calendars[e['cal']]}" for e in sorted(w.events.values(), key=lambda e: (e["date"], e["start"]))]
    out += ["", "KINDS OF PRODUCTS: " + ", ".join(f"{i} = {n}" for i, n in w.kinds.items()), "SHOP: id | kind | title | price | colors | sizes", *map(price, w.products.values())]
    out += ["IN THE CART: " + ", ".join(f"{n} x {i}" for i, n in w.cart.items()), "SAVED FOR LATER: " + ", ".join(w.saved)]
    for name, cells in w.sheets.items():
        rows = ([f"{c}{r} = {cells[f'{c}{r}']}" for c in "ABCDE" if cells.get(f"{c}{r}")] for r in range(1, 12))
        out += ["", f"SHEET {name}", *(" | ".join(row) for row in rows if row)]
    out += ["", "ALBUMS: " + ", ".join(f"{i} = {n}" for i, n in w.albums.items()), "PHOTOS: id | title | what it shows | albums", *(f"{i} | {p['title']} | {SCENES[p['scene']][0]} | {', '.join(w.albums[a] for a in p['albums'])}" for i, p in w.photos.items())]
    out += ["", "CONVERSATIONS: " + ", ".join(f"{i} = {c['name'] if c['kind'] == 'channel' else w.people[c['name']]['name']}" for i, c in w.convs.items()), "", "SETTINGS: name = value now | possible values | what the first one means"]
    out += [f"{n} = {w.setting(n)} | {'0 to 100' if c.how == 'slider' else ', '.join(map(str, c.values))} | {next(iter(c.said.values()))[0]}" for n, c in w.controls.items()]
    return "\n".join(out)


def contents(folder: Path) -> World:
    w = World(folder)
    w.text = brief(w)
    return w


def senders(w: World) -> dict[str, list[str]]:
    """The mails that show in the inbox without scrolling, by what people call the sender. Nobody is left out who has more of them elsewhere, except thrown away."""
    known, out = {p["name"] for p in w.people.values()}, defaultdict(list)
    for i, m in w.mails.items():
        name = m["from"]["name"]
        out[name.split()[0] if w.lang == "en" and name in known else name].append(i)
    return {name: some for name, some in out.items() if all(w.mails[i]["folder"] == "inbox" and not w.far_down(i) for i in some)}


def same_sender(w: World, rng: random.Random) -> Iterator[Gap]:
    for name, mails in senders(w).items():
        if not 2 <= len(mails) <= MOST_NAMED or w.about.get("namesakes") and len({w.mails[m]["from"]["email"] for m in mails}) < 2:
            continue
        if any(c in w.mails[m]["subject"] for m in mails for c in "?？"):
            continue
        mails = rng.sample(mails, len(mails))
        free = [x for x in w.labels if not any(x in w.mails[m]["labels"] for m in mails)]
        apart = tuple(w.say(f'"{w.mails[m]["subject"]}" from {w.mails[m]["from"]["name"]}', f"{w.mails[m]['from']['name']}发来的“{w.mails[m]['subject']}”") for m in mails)
        names, to = w.say(f"the mail from {name}", f"{name}发来的邮件"), rng.choice(("archive", "archive", "trash"))
        places = tuple(sorted(mails, key=lambda m: w.mails[m]["time"], reverse=True).index(m) for m in mails)
        yield Gap("mail", tuple(wish("mail_move", mails=[m], to=to) for m in mails), names, apart, places)
        if free:
            label = rng.choice(free)
            yield Gap("mail", tuple(wish("mail_label", mails=[m], label=label, on=True) for m in mails), names, apart, places)


def same_kind(w: World, rng: random.Random) -> Iterator[Gap]:
    for cat, kind in w.kinds.items():
        some = [i for i, p in w.products.items() if p["cat"] == cat]
        simple = [i for i in some if not w.products[i]["colors"] and not w.products[i]["sizes"]]
        # Not all of them can be seen at once, so there have to be too many to name them, and none may turn out to be sold out.
        if len(some) <= MOST_NAMED or not simple or not all(w.products[i]["stock"] for i in some) or {*some} & {*w.cart, *w.saved, w.deal, w.about["buy"]["product"]}:
            continue
        meant, count = rng.choice(simple), rng.choice((1, 1, 1, 2))
        some = [meant, *(i for i in some if i != meant)]
        looks = lambda p: {"color": next((c["name"] for c in p["colors"]), ""), "size": next(iter(p["sizes"]), 0)}
        apart = tuple(w.say(f'the "{p["title"]}", {p["price"]}', f"“{p['title']}”，{p['price']}") for p in map(w.products.get, some))
        yield Gap("product", tuple(wish("cart", product=i, **looks(w.products[i]), count=count) for i in some), w.say(f"a {kind}", kind), apart, tuple(map([*w.products].index, some)))


def in_the_cart(w: World, rng: random.Random) -> Iterator[Gap]:
    some = rng.sample([*w.cart], len(w.cart))
    if 2 <= len(some) <= MOST_NAMED:
        apart = tuple(w.say(f'the "{w.products[i]["title"]}"', f"“{w.products[i]['title']}”") for i in some)
        names, places = w.say("one of the things in the shopping cart", "购物车里的一样东西"), tuple(map([*w.cart].index, some))
        yield Gap("cart", tuple(wish("cart", product=i, color="", size=0, count=0) for i in some), names, apart, places)
        yield Gap("cart", tuple(wish("saved_for_later", product=i, to="saved") for i in some), names, apart, places)


def at_once(w: World, events: list[str]) -> bool:
    """Whether these events of one day can be seen at the same time."""
    return max(cal.minutes(w.events[i]["end"]) for i in events) - min(cal.minutes(w.events[i]["start"]) for i in events) <= SHOWN


def same_day(w: World, rng: random.Random) -> Iterator[Gap]:
    days = defaultdict(list)
    for i, e in w.events.items():
        days[e["date"]].append(i)
    for day, some in days.items():
        if day < w.today.isoformat() or not 2 <= len(some) <= MOST_NAMED or not {*some} <= {*w.timed} or not at_once(w, some):
            continue
        for op, what, words in (("event_title", "title", w.words["titles"]), ("event_notes", "notes", w.words["notes"])):
            text = [x for i, x in words.items() if i not in some]
            if text and (what == "title" or not any(w.events[x]["desc"] for x in some)):
                order, said = rng.sample(some, len(some)), rng.choice(text)
                read = lambda i: in_the_calendar(w.events[i]["title"], w.lang)
                apart = tuple(w.say(f'"{read(i)}" at {spoken.time(w.events[i]["start"], "en")}', f"{spoken.time(w.events[i]['start'], 'zh')}的“{read(i)}”") for i in order)
                yield Gap("event", tuple(wish(op, event=i, **{what: said}) for i in order), w.say(f"the event on {spoken.date(day, 'en')}", f"{spoken.date(day, 'zh')}的日程"), apart, tuple(w.events[i]["start"] for i in order))


def numbers_of(cells: dict[str, str]) -> dict[str, list[str]]:
    """The cells with a plain number, by row."""
    out = defaultdict(list)
    for ref, value in cells.items():
        if ref[0] != "A" and ref[1:] != "1" and re.fullmatch(r"[1-9]\d*", value) and cells.get(f"A{ref[1:]}") and cells.get(f"{ref[0]}1"):
            out[ref[1:]].append(ref)
    return out


def same_row(w: World, rng: random.Random) -> Iterator[Gap]:
    for sheet, cells in w.sheets.items():
        for number, refs in numbers_of(cells).items():
            label = cells[f"A{number}"]
            now = [int(cells[ref]) for ref in refs]
            if not 2 <= len(refs) <= MOST_NAMED or max(now) > LIKE * min(now) or any(label in other.values() for name, other in w.sheets.items() if name != sheet):
                continue
            # Whoever hears the row could also mean a number that is no candidate here, such as nought.
            if any(ref[0] != "A" and ref[1:] == number and ref not in refs and re.fullmatch(r"-?\d+(\.\d+)?", value) for ref, value in cells.items()):
                continue
            order = rng.sample(refs, len(refs))
            value = str(round(int(cells[order[0]]) * rng.uniform(0.7, 1.4)) + rng.randint(1, 9))
            if any(cells[ref] == value for ref in refs):
                continue
            names = w.say(f'the number for "{label}" in the sheet {sheet}', f"工作表“{sheet}”里“{label}”的数字")
            apart = tuple(w.say(f'the column "{whole(cells[f"{ref[0]}1"])}", now {cells[ref]}', f"“{whole(cells[f'{ref[0]}1'])}”这一列，现在是{cells[ref]}") for ref in order)
            yield Gap("cell", tuple(wish("cell", sheet=sheet, cell=ref, value=value) for ref in order), names, apart, tuple(order))


def told(w: World, thing: str) -> bool:
    """Whether anybody has written about this, so that the missing detail might be looked up: whether two of its words, or its only one, stand in one text."""
    texts = [*(f"{m['subject']} . {m['body']}" for m in w.mails.values()), *(f"{m['text']} . {' . '.join(t['text'] for t in m['thread'])}" for m in w.messages.values()), *(f"{e['title']} . {e['desc']}" for e in w.events.values())]
    words = {x for x in tok(thing).split() if len(x) > 3 and x not in COMMON} if w.lang == "en" else {"".join(p) for p in zip(thing, thing[1:])}
    return any(sum(x in ({*tok(t).split()} if w.lang == "en" else t) for x in words) >= min(2, len(words)) for t in texts)


def new_event(w: World, rng: random.Random) -> Iterator[Gap]:
    """An event lasts one hour if nobody says anything else."""
    for a in OPERATIONS["event_new"].choices(w):
        start, day = cal.minutes(a["start"]), date.fromisoformat(a["date"])
        if cal.minutes(a["end"]) - start != 60 or told(w, a["title"]):
            continue
        at = lambda m: {"start": f"{m // 60:02d}:{m % 60:02d}", "end": f"{m // 60 + 1:02d}:{m % 60:02d}"}
        times = [start + later for later in HOURS if 7 * 60 <= start + later <= 21 * 60 and (day > w.today or start + later > 60 * w.now.hour + 90)]
        if len(times) > 1:
            yield Gap("time", tuple(wish("event_new", **a | more) for more in ({}, *map(at, rng.sample(times, min(3, len(times)))))))
            yield Gap("when", tuple(wish("event_new", **a | more | {"date": (day + timedelta(days=n)).isoformat()}) for n, more in zip((0, *rng.sample((1, 2, 3, 5, 8), 3)), ({}, *map(at, times)))))


def new_value(w: World, rng: random.Random) -> Iterator[Gap]:
    known = w.about["number"]
    for a in OPERATIONS["cell"].choices(w):
        label = w.sheets[a["sheet"]].get(f"A{a['cell'][1:]}")
        if a["value"].isdigit() and (a["sheet"], a["cell"]) != (known["sheet"], known["cell"]) and label and not told(w, label):
            others = {str(int(a["value"]) + n) for n in rng.sample(range(1, 40), 3)} - {w.sheets[a["sheet"]][a["cell"]]}
            yield Gap("value", tuple(wish("cell", **a | {"value": v}) for v in (a["value"], *sorted(others))))


def looks_told(w: World, product: str) -> bool:
    """Whether the title of a product says already which color or size it has."""
    p = w.products[product]
    return bool(re.search(LOOK[w.lang], p["title"], re.I)) or any(mentions(p["title"], c["name"]) for c in p["colors"])


def looks(w: World, rng: random.Random) -> Iterator[Gap]:
    """The shop does not show which color or size it takes if nobody picks one."""
    for i, p in w.products.items():
        if not p["stock"] or i in (w.deal, *w.saved, *w.cart, w.about["buy"]["product"]) or looks_told(w, i) or told(w, p["title"]):
            continue
        colors, sizes = [c["name"] for c in p["colors"]], [*p["sizes"]]
        some = {"product": i, "count": 1}
        if len(colors) > 1:
            size = rng.choice(sizes or [0])
            colors = rng.sample(colors, len(colors))
            yield Gap("color", tuple(wish("cart", **some, color=c, size=size) for c in colors), apart=tuple(colors), places=tuple(map([c["name"] for c in p["colors"]].index, colors)))
        if len(sizes) > 1:
            color = rng.choice(colors or [""])
            sizes = rng.sample(sizes, len(sizes))
            yield Gap("size", tuple(wish("cart", **some, color=color, size=s) for s in sizes), apart=tuple(spoken.number(s, w.lang) for s in sizes), places=tuple(map([*p["sizes"]].index, sizes)))


def new_setting(w: World, rng: random.Random) -> Iterator[Gap]:
    for name, control in w.controls.items():
        options = [v for v in control.values if v != w.setting(name) and (control.how != "slider" or abs(v - w.setting(name)) >= 20)]
        if len(options) < 2 or not w.reachable(name) or told(w, control.label[w.lang == "zh"]):
            continue
        options = rng.sample(options, len(options))
        apart = () if control.how == "slider" else tuple(control.note(w, str(v)) for v in options)
        yield Gap("setting", tuple(wish("setting", name=name, value=str(v)) for v in options[:4]), control.label[w.lang == "zh"], apart, tuple(map([*control.values].index, options)) if apart else ())


def new_label(w: World, rng: random.Random) -> Iterator[Gap]:
    for mails in senders(w).values():
        mail = w.mails[mails[0]]
        free = [x for x in w.labels if x not in mail["labels"]]
        if len(mails) == 1 and len(free) > 1 and not any(mentions(f"{mail['subject']} . {mail['body']}", w.labels[x]) for x in free):
            free = rng.sample(free, len(free))
            yield Gap("label", tuple(wish("mail_label", mails=mails, label=x, on=True) for x in free), apart=tuple(w.labels[x] for x in free), places=tuple(map([*w.labels].index, free)))


def new_words(w: World, rng: random.Random) -> Iterator[Gap]:
    for op, what, words in (("event_title", "title", w.words["titles"]), ("event_notes", "notes", w.words["notes"])):
        for event, said in words.items():
            if (what == "title" or not w.events[event]["desc"]) and event in w.timed and not (what == "title" and told(w, said)):
                others = [x for x in words.values() if x != said]
                yield Gap("title" if what == "title" else "words", tuple(wish(op, event=event, **{what: x}) for x in (said, *others[:2])))


GAPS: tuple[Callable[[World, random.Random], Iterator[Gap]], ...] = (same_sender, same_kind, in_the_cart, same_day, same_row, new_event, new_value, looks, new_setting, new_label, new_words)


def gaps(w: World, rng: random.Random) -> list[Gap]:
    """Everything that a request about these contents can leave open. If two people share a name here, it is about them."""
    return [gap for find in ((same_sender,) if w.about.get("namesakes") else GAPS) for gap in find(w, rng) if len(gap.wishes) > 1]


def namesakes(folder: Path, out: Path, rng: random.Random) -> Path | None:
    """The same contents, but two people who have written share a name: the first name in English, the whole name in Mandarin."""
    w = World(folder)
    names = {p["name"]: i for i, p in w.people.items() if i != "me"}
    wrote = Counter(m["from"]["name"] for m in w.mails.values())
    once = [names[m["from"]["name"]] for i, m in w.mails.items() if m["folder"] == "inbox" and not w.far_down(i) and m["from"]["name"] in names and wrote[m["from"]["name"]] == 1]
    if len(once) < 2:
        return None
    pair = rng.sample(once, 2)
    a, b = (w.people[i]["name"] for i in pair)
    (_, *last), (first, *_) = b.split(), a.split()
    new = " ".join([first, *last]) if w.lang == "en" else a
    swaps = [(b, new)] + ([(rf"\b{b.split()[0]}\b", first)] if w.lang == "en" else [])
    place = out / f"{w.name}-{pair[0]}-{pair[1]}"
    place.mkdir(parents=True)
    for path in folder.glob("*.json"):
        words = path.read_text(encoding="utf-8")
        for old, now in swaps:
            words = re.sub(old, now, words)
        if path.stem == "world":
            words = json.dumps(json.loads(words) | {"name": place.name, "namesakes": pair}, ensure_ascii=False)
        (place / path.name).write_text(words, encoding="utf-8")
    return place


def copies(worlds: Path, out: Path, seed: int) -> None:
    exam = left_out(worlds)
    made = [namesakes(p.parent, out, random.Random(f"{p.parent.name} {seed}")) for p in sorted(worlds.glob("*/world.json")) if p.parent.name not in exam]
    print(f"{sum(map(bool, made))} copies of {len(made)} sets of contents")


def left_out(worlds: Path) -> set[str]:
    """The sets of contents that no training task may start from: those on the list in this folder, and copies in which something is missing or stands a second time."""
    listed = {name for path in worlds.glob("exam.txt") for name in path.read_text(encoding="utf-8").split()}
    copied = (path for way in ("*-no-*", "*-and-*") for path in worlds.glob(f"{way}/world.json"))
    return listed | {path.parent.name for path in copied if {"lacks", "also"} & json.loads(path.read_text(encoding="utf-8")).keys()}


def task(w: World, picker: Picker, gap: Gap, name: str, more: float = WITH_MORE, broken: float = BROKEN_OFF) -> Row | None:
    """The task until the person answers, with what is wanted then as its line. None if this start or what comes with it does not fit.
    `more` is the share of requests that also ask for something clear, and `broken` that of the requests for want of a detail that break off."""
    rng, first = picker.rng, []
    ops = [OPERATIONS[c["op"]] for c in gap.wishes]
    routes = [r for r in ops[0].routes(w, **gap.wishes[0]["args"]) if all(r in op.routes(w, **c["args"]) for op, c in zip(ops, gap.wishes))]
    routes = [r for r in routes if r != "slot" and not r.startswith("search")]
    if gap.what == "product":
        routes = [r for r in routes if r == "kind"]
    if not routes:
        return None
    route = rng.choice(routes)
    wishes = [c | {"route": route} for c in gap.wishes]
    if rng.random() < more:
        clear = picker.change(tuple(a for a in APPS if a != "photos"), False)
        # The reader does not know what stands in the chats.
        if clear is None or clear["op"] == "chat_answer" or clear["op"] == "event_new" and cal.minutes(clear["args"]["end"]) - cal.minutes(clear["args"]["start"]) != 60 or not all(picker.agree([clear], c) and merged(w, [clear, c]) for c in wishes):
            return None
        first = [clear]
    changes = [*first, wishes[0]]
    goal = merged(w, changes)
    if goal is None or kinds(goal) & picker.held.keys():
        return None
    start, _ = picker.start(changes, rng.random() < NEAR)
    breaks = gap.what in DETAILS and rng.random() < broken
    row = {
        "id": name, "contents": w.name, "lang": w.lang, "apps": sorted({start["app"], *(OPERATIONS[c["op"]].app for c in changes)}), "start": start, "kinds": sorted(kinds(goal)),
        "changes": first, "goal": merged(w, first), "lines": [{"kind": "answer", "when": {}, "changes": changes, "goal": goal}],
        "asks": {"what": gap.what, "names": gap.names, "apart": [*gap.apart], "places": [*gap.places], "others": wishes[1:], "broken off": breaks, "open first": bool(first) and not breaks and rng.random() < OPEN_FIRST},
    }
    # Nobody can leave open which one is meant if a word for just one of them has to be said anyway.
    told, own = " . ".join([vague(w, row), *(plainly(w, c) for c in first)]), marks([*gap.apart], gap.names, w.lang)
    # Nor can anybody ask which one it is if one of them has no word of its own.
    return None if any(named(told, each, w.lang) for each in own) or gap.what in WHICH and len(own) <= MOST_NAMED and not all(own) else row


def marks(some: list[str], names: str, lang: str) -> list[set[str]]:
    """The words of each of these that none of the others has and that the request does not use for all of them. In Mandarin two characters in a row are a word."""
    words = [{*tok(x).split()} for x in some] if lang == "en" else [{"".join(p) for p in zip(x, x[1:]) if CJK.search(p[0]) and CJK.search(p[1])} | {*re.findall(r"[A-Za-z0-9]+", x.lower())} for x in some]
    known = {*tok(names).split()} if lang == "en" else names.lower()
    return [{x for x in own if (lang == "zh" or len(x) > 2) and x not in COMMON and x not in known and not any(x in other for j, other in enumerate(words) if j != i)} for i, own in enumerate(words)]


def named(said: str, own: set[str], lang: str) -> bool:
    here = {*tok(said).split()} if lang == "en" else said.lower()
    return any(x in here for x in own)


def size(said: str, lang: str) -> int:
    return len(said.split()) if lang == "en" else sum(c.isalnum() for c in said)


def gives_away(w: World, row: Row, request: str) -> bool:
    """Whether the request already says what it is to leave open."""
    asks, a = row["asks"], row["lines"][0]["changes"][-1]["args"]
    match asks["what"]:
        case "time" | "when":
            return says_time(request, a["start"], w.lang) or asks["what"] == "when" and spoken.says_date(request, a["date"], w.lang)
        case "value":
            return spoken.says(request, int(a["value"]), w.lang)
        case "setting":
            return False
        case "title" | "words":
            return mentions(request, a["title" if asks["what"] == "title" else "notes"])
        case "color" | "size" | "label":
            return any(mentions(request, x) for x in asks["apart"])
    return named(request, marks(asks["apart"], asks["names"], w.lang)[0], w.lang)


def names(w: World, changes: list[Row]) -> str:
    """All that these changes name or type, in which a word tells nothing about what was done."""
    args = [c["args"] for c in changes]
    found = [str(x) for a in args for x in a.values()] + [w.labels[a["label"]] for a in args if "label" in a] + [w.products[a["product"]]["title"] for a in args if "product" in a]
    return " . ".join(found + [w.mails[m]["subject"] for a in args for m in a.get("mails", ())] + [f"{e['title']} . {e.get('desc') or ''}" for a in args if "event" in a for e in (w.events[a["event"]],)])


def other_day(w: World, changes: list[Row], said: str) -> str:
    """Words for a day on which nothing is changed, although something else is changed in the calendar."""
    some = [date.fromisoformat(a["date"] if "date" in a else w.events[a["event"]]["date"]) for a in (c["args"] for c in changes) if "date" in a or "event" in a]
    if not some:
        return ""
    for name in filter(None, names(w, changes).split(" . ")):
        said = re.sub(re.escape(name), " ", said, flags=re.I)
    for words, later in NEAR_DAYS[w.lang]:
        if (found := re.search(words, said, re.I)) and w.today + timedelta(days=later) not in some:
            return found[0]
    monday = w.today - timedelta(days=w.today.weekday())
    for n, words in enumerate(WEEKDAY[w.lang]):
        weeks = {(day - monday).days // 7 for day in some if day.weekday() == n}
        for found in re.finditer(words, said, re.I):
            week = WEEKS.get((found["week"] or "").lower())
            if not weeks or week is not None and week not in weeks:
                return found[0]
    return ""


def keeps_labels(w: World, changes: list[Row]) -> bool:
    """Whether a mail gets one more label than it has."""
    return any(c["op"] == "mail_label" and c["args"]["on"] and any(w.mails[m]["labels"] for m in c["args"]["mails"]) for c in changes)


def untrue(w: World, changes: list[Row], said: str) -> str:
    """What a program finds wrong with what the computer says that it has done: the name of the reason in asks.toml, or nothing."""
    if re.search(ONLY_DONE[w.lang], said, re.I):
        return "says_nothing"
    if re.search(BY_YOU[w.lang], said, re.I):
        return "by_you"
    if other_day(w, changes, said):
        return "other_day"
    if re.search(LIKE_THIS[w.lang], said, re.I) or {c["op"] for c in changes} & OPENS and not re.search(OPENED[w.lang], said, re.I):
        return "describes"
    if keeps_labels(w, changes) and re.search(NEW_LABEL[w.lang], said, re.I):
        return "one_more_label"
    known = names(w, changes)
    return "not_done" if any(re.search(words[w.lang], said, re.I) and not re.search(words[w.lang], known, re.I) and not any(map(TRUE[claim], changes)) for claim, words in CLAIMS.items()) else ""


def unfit(w: World, row: Row, request: str) -> str:
    """What a program finds wrong with a request that is to leave something open: the name of the reason in asks.toml, or nothing."""
    what, changes = row["asks"]["what"], row["lines"][0]["changes"]
    changed = changes[-1]
    if gives_away(w, row, request) or what == "mail" and re.search(NEWEST[w.lang], request, re.I):
        return "gives_away"
    if re.search(HINTS[w.lang], request, re.I):
        return "hints"
    if re.search(STATE[w.lang], request, re.I):
        return "no_request"
    if re.search(REASON[w.lang], request, re.I):
        return "reason"
    if what == "setting" and re.search(RELATIVE[w.lang], request, re.I):
        return "relative"
    if what == "cart" and not re.search(CART[w.lang], request, re.I):
        return "no_cart"
    if what == "cart" and not re.search(ONE_THING[w.lang], request, re.I):
        return "one_thing"
    if what == "words" and w.lang == "zh" and re.search(MISPLACED, request):
        return "odd"
    if any(c["op"] == "cart" and c["args"]["count"] and c["args"]["product"] not in w.cart for c in changes) and re.search(IN_CART[w.lang], request, re.I):
        return "not_there"
    if [c["op"] for c in changes] == ["event_new"] and re.search(MOVED[w.lang], request, re.I):
        return "moved"
    if keeps_labels(w, changes) and re.search(NEW_LABEL[w.lang], request, re.I):
        return "one_more_label"
    if other_day(w, changes, request):
        return "other_day"
    if what == "time" and not spoken.says_date(request, changed["args"]["date"], w.lang) and not re.search(SAYS_DAY[w.lang], request, re.I):
        return "no_day"
    return "no_number" if what == "cell" and not spoken.says(request, int(changed["args"]["value"]), w.lang) else ""


def picks(w: World, row: Row, answer: str) -> bool:
    """Whether the answer has a word by which the one that is meant can be told from the others."""
    asks = row["asks"]
    own = marks(asks["apart"], asks["names"], w.lang)[0] if asks["what"] in WHICH else set()
    return not own or named(answer, own | {spoken.number(int(x), w.lang) for x in own if x.isdigit()}, w.lang)


def plainly(w: World, c: Row) -> str:
    """How things are afterwards. Nobody mentions that an event lasts an hour."""
    a = c["args"]
    return SAY[w.lang]["event"].format(title=a["title"], date=spoken.date(a["date"], w.lang), time=spoken.time(a["start"], w.lang)) if c["op"] == "event_new" and cal.minutes(a["end"]) - cal.minutes(a["start"]) == 60 else note(w, c)


def vague(w: World, row: Row) -> str:
    """How things are afterwards, with the open point left out."""
    say, asks, c = SAY[w.lang]["open"], row["asks"], row["lines"][0]["changes"][-1]
    a, what = c["args"], asks["what"]
    known = {"names": asks["names"]} | {k: str(v) for k, v in a.items() if k in ("title", "notes", "sheet")}
    match what:
        case "mail" | "event":
            return say[c["op"]].format(**known, to=say.get(f"in_{a.get('to')}"), label=w.labels.get(a.get("label")))
        case "product":
            return say["product"].format(count=spoken.number(a["count"], w.lang), kind=w.kind(a["product"]))
        case "cart":
            return say[c["op"]]
        case "cell" | "value":
            cells, ref = w.sheets[a["sheet"]], a["cell"]
            return say[what].format(sheet=a["sheet"], row=cells[f"A{ref[1:]}"], head=whole(cells.get(f"{ref[0]}1", "")), value=spoken.number(int(a["value"]), w.lang), old=spoken.number(round(float(cells[ref])), w.lang))
        case "time":
            return say[what].format(**known, date=spoken.date(a["date"], w.lang))
        case "when":
            return say[what].format(**known)
        case "color" | "size":
            return say[what].format(product=w.product(a["product"]), size=say["with_size"].format(size=a["size"]) if a["size"] else "", color=say["with_color"].format(color=a["color"]) if a["color"] else "")
        case "setting":
            return say[what].format(**known, now=w.controls[a["name"]].note(w, str(w.setting(a["name"]))))
        case "label":
            return say[what].format(mail=w.mail(a["mails"][0]))
    return say[what].format(event=w.event(a["event"]))


def write(w: World, writer: Model, rng: random.Random, system: str, prompt: str, tries: list[str], schema: Row) -> Any:
    """What the model writes, as somebody says it."""
    if tries:
        prompt += "\n" + REQUESTS[w.lang]["again"].format(why="; ".join(tries))
    return writer.ask(system, prompt, schema, temperature=0.8, seed=rng.randrange(2**31), tokens=500)


def tidy(w: World, said: str) -> str:
    said = plain(w, said.strip())
    if w.lang == "zh":
        if re.search("[A-Za-z]减", said):
            raise Bad(f"{said!r}: " + SAY["zh"]["minus"])
        return said
    if short := re.search(SHORT, said, re.I):
        raise Bad(f"{said!r}: " + SAY["en"]["short_name"].format(short=short[0], whole=WHOLE[short[0].casefold()]))
    return re.sub(r"\bi\b", "I", said[0].upper() + said[1:])


def wordings(w: World, writer: Model, rng: random.Random, system: str, prompt: str, tries: list[str], check: Callable[[str], str]) -> list[str]:
    """Those of the wordings that pass a check by a program. It returns the sentence in its final form."""
    good, why = [], []

    def one(said: str) -> str:
        said = tidy(w, said)
        if re.search(STIFF[w.lang], said, re.I):
            raise Bad(f"{said!r}: " + SAY[w.lang]["stiff"])
        if re.search(CUT_OFF[w.lang], said, re.I):
            raise Bad(f"{said!r}: " + SAY[w.lang]["odd"])
        if re.search('["“”「」『』]', said):
            raise Bad(f"{said!r}: " + SAY[w.lang]["quotes"])
        return check(said)

    for said in write(w, writer, rng, system, prompt, tries, record(said=listed(text(240, 2), WORDINGS)))["said"]:
        try:
            good.append(one(said))
        except Bad as problem:
            why.append(str(problem))
    if not good:
        raise Bad("; ".join(why[:2]))
    return [*dict.fromkeys(good)]


def natural(reader: Model, moment: str, request: str, said: list[str]) -> list[str]:
    """Those sentences that somebody who sits next to the person would really use. `moment` is `question` or `done`."""
    some = "\n".join(f"{n}. {x}" for n, x in enumerate(said, 1))
    got = reader.ask(SAY["listener"], SAY["read_sounds"].format(request=request, moment=SAY["moments"][moment], some=some), record(sounds=listed({"enum": ["natural", "stiff", "clipped", "odd"]}, len(said))), temperature=0, seed=1, tokens=200)
    return [x for x, sounds in zip(said, got["sounds"]) if sounds == "natural"]


def asked(w: World, row: Row, writer: Model, reader: Model, rng: random.Random, tries: list[str]) -> str:
    """The request, by somebody who is not told what is meant."""
    say, asks, *clear, changed = SAY[w.lang], row["asks"], *row["lines"][0]["changes"]
    what = asks["what"]
    words = [x for c in clear for x in exact(w, c)] + [x for x in exact(w, changed) if what not in ("title", "words")]
    last = rng.choice(say["breaks"][what]) if asks["broken off"] else ""
    notes = [*(plainly(w, c) for c in clear), vague(w, row)]
    rules = [say["broken_off"].format(last=last)] * bool(last) + [REQUESTS[w.lang]["exact"].format(words=" / ".join(words))] * bool(words)
    prompt = say["request"].format(
        me=w.people["me"]["name"], job=w.about["life"]["job"], today=spoken.date(w.today.isoformat(), w.lang), notes="\n".join(f"- {x}" for x in (notes[::-1] if asks["open first"] else notes)),
        left=say["left"].get(what, say["which_short"]), style=rng.choice(STYLES[w.lang]), rules="".join(f"\n{x}" for x in rules))
    said = tidy(w, write(w, writer, rng, REQUESTS[w.lang]["write"], prompt, tries, record(request=text(300, 4)))["request"])
    if last:
        said = said.rstrip(".,。，… —-?？!！")
    if last and not tok(said).rstrip().endswith(tok(last).rstrip()):
        raise Bad(f"{said!r}: " + say["not_broken_off"].format(last=last))
    if why := unfit(w, row, said):
        raise Bad(f"{said!r}: " + say[why])
    if lost := [x for x in words if not mentions(said, x)]:
        raise Bad(f"{said!r}: lacks the words {lost}")
    if unknown := spoken.numbers(said, w.lang) - spoken.numbers(prompt, w.lang):
        raise Bad(f"{said!r}: " + REQUESTS[w.lang]["unknown"].format(numbers=" / ".join(unknown)))
    if why := (left_open if what in WHICH else lacks)(w, row, said, reader):
        raise Bad(f"{said!r}: {why}")
    if by_the_words(w, row["lines"][0]["changes"], said) is None:
        raise Bad(f"{said!r}: " + REQUESTS[w.lang]["search"])
    return said


def in_order(said: str, own: list[set[str]], lang: str) -> bool:
    """Whether these are named in this order."""
    flat = f" {tok(said)} " if lang == "en" else said.lower()
    first = [min(at) for some in own if (at := [flat.find(x) for x in (f" {word} " if lang == "en" else word for word in some) if x in flat])]
    return first == sorted(first)


def ask_for(w: World, row: Row, request: str) -> str:
    """What the writer is told so that it can ask. What fits stands there in the order in which it is on the screen."""
    say, asks = SAY[w.lang], row["asks"]
    what, apart, many = asks["what"], asks["apart"], len(asks["apart"]) > MOST_NAMED
    bare = (lambda x: re.search('["“].+["”]', x)[0]) if what == "event" else str
    fits = "\n".join(f"- {bare(x)}" for _, x in sorted(zip(asks["places"], apart)))
    left = say["which"].format(fits=fits) if what in WHICH else say["left"][what] + (f"\n{fits}" if fits and not many else "")
    deed = "" if what in WHICH else say["deed"].format(deed=vague(w, row))
    return say["question"].format(request=request, deed=deed, left=left, rules=f"\n{say['many']}" if many else "")


def question(w: World, row: Row, request: str, said: str) -> str:
    """The question in its final form, unless a program finds something wrong with it."""
    say, asks = SAY[w.lang], row["asks"]
    what, apart, many = asks["what"], [x for _, x in sorted(zip(asks["places"], asks["apart"]))], len(asks["apart"]) > MOST_NAMED
    if said[-1] not in "?？":
        said = said.rstrip(".。") + w.say("?", "？")
    if sum(c in "?？" for c in said) > 1 or len(re.findall(OPEN_QUESTION[w.lang], said, re.I)) > 1 + (what == "when"):
        raise Bad(f"{said!r}: " + say["one_question"])
    if size(said, w.lang) > LONGEST[w.lang]:
        raise Bad(f"{said!r}: " + say["too_long"])
    if re.search(BOTH[w.lang], said, re.I):
        raise Bad(f"{said!r}: " + say["both"])
    if what == "when" and not (re.search(ASKS_DAY[w.lang], said, re.I) and re.search(ASKS_HOUR[w.lang], said, re.I)):
        raise Bad(f"{said!r}: " + say["day_and_hour"])
    own = marks(apart, asks["names"], w.lang)
    here = [mentions(said, x) or named(said, some, w.lang) for x, some in zip(apart, own)]
    if many and any(here):
        raise Bad(f"{said!r}: " + say["too_many"])
    if what == "event" and (unseen := [x for x in re.findall(SORTS[w.lang], said, re.I) if not mentions(" . ".join([request, *apart]), x)]):
        raise Bad(f"{said!r}: " + say["unseen"].format(words=" / ".join(unseen)))
    if other := [found[0] for words, fitting in VERBS if what not in fitting and (found := re.search(words[w.lang], said, re.I)) and found[0].lower() not in " ".join(apart).lower()]:
        raise Bad(f"{said!r}: " + say["other_verb"].format(words=" / ".join(other)))
    if what in WHICH and re.search(OTHER[w.lang], said, re.I):
        raise Bad(f"{said!r}: " + say["which_only"])
    if what in WHICH and not many:
        if not all(here):
            raise Bad(f"{said!r}: " + say["name_them"].format(fits=" / ".join(apart)))
        if any(size(x, w.lang) > TITLE[w.lang] and mentions(said, x) for whole in apart for x in re.findall('["“](.+?)["”]', whole)):
            raise Bad(f"{said!r}: " + say["read_out"])
    if what in DETAILS:
        if any(here) and not all(here):
            raise Bad(f"{said!r}: " + say["all_or_none"])
        guessed = spoken.numbers(said, w.lang) - spoken.numbers(" ".join([request, *apart]), w.lang) or any(day in said and day not in request for day in spoken.DAYS[w.lang])
        if guessed or not any(here) and not re.search(OPEN_QUESTION[w.lang], said, re.I):
            raise Bad(f"{said!r}: " + say["no_guess"])
    if all(here) and not in_order(said, own, w.lang):
        raise Bad(f"{said!r}: " + say["other_order"].format(fits=" / ".join(apart)))
    return said


# A question with one of these leaves it to the person.
CHOICE = r"\b(or|what|which|when|how)\b|还是|或|几|什么|哪|多少|多[大宽高长]|怎么|怎样|啥"


def open_point(w: World, row: Row) -> str:
    """What the request leaves open, for the reader."""
    asks = row["asks"]
    return f"which of these is meant: {' / '.join(asks['apart'])}" if asks["what"] in WHICH else SAY["en"]["left"][asks["what"]]


def asks_right(reader: Model, cases: list[dict[str, str]]) -> list[str]:
    """Whether each question asks for the point that is open: `right`, or what is wrong with it."""
    names = [f"case {n}" for n in range(1, len(cases) + 1)]
    some = "\n\n".join(SAY["a_question"].format(name=name.capitalize(), **case) for name, case in zip(names, cases))
    got = reader.ask(SAY["reader"], SAY["read_questions"].format(cases=some), record(**{n: {"enum": ["right", "other", "wrong verb", "no match", "all", "guess", "unclear"]} for n in names}), temperature=0, seed=1, tokens=14 * len(cases) + 40)
    return ["right" if got[n] == "guess" and re.search(CHOICE, case["question"], re.I) else got[n] for n, case in zip(names, cases)]


def questioned(w: World, row: Row, request: str, writer: Model, reader: Model, rng: random.Random, tries: list[str]) -> str:
    """The question, by a computer that does not know what is meant either."""
    some = wordings(w, writer, rng, SAY[w.lang]["write_question"], ask_for(w, row, request), tries, partial(question, w, row, request))
    if not (good := natural(reader, "question", request, some)):
        raise Bad(f"{some[0]!r}: " + SAY[w.lang]["stiff"])
    return rng.choice(good)


def tells(w: World, change: Row, done: str) -> bool:
    """Whether this names what has changed, or what it is now."""
    words = note(w, change, True)
    own = ({*tok(words).split()} if w.lang == "en" else {"".join(x) for x in zip(words, words[1:]) if all(map(CJK.search, x))} | {*re.findall(r"[A-Za-z0-9]+", words.lower())}) - EMPTY[w.lang] - COMMON
    return named(done, own, w.lang)


def answered(w: World, row: Row, said: dict[str, str], writer: Model, rng: random.Random, tries: list[str]) -> str:
    """The answer of the person, who knows what is meant."""
    say, asks, changes = SAY[w.lang], row["asks"], row["lines"][0]["changes"]
    a, what = changes[-1]["args"], asks["what"]
    typed = exact(w, changes[-1]) if what in ("title", "words") else []
    at = lambda: f"{spoken.date(a['date'], w.lang)}{w.say(' at ', '')}{spoken.time(a['start'], w.lang)}"
    meant = {"time": lambda: spoken.time(a["start"], w.lang), "when": at, "value": lambda: spoken.number(int(a["value"]), w.lang), "color": lambda: a["color"], "size": lambda: spoken.number(a["size"], w.lang),
             "label": lambda: w.labels[a["label"]], "title": lambda: a["title"], "words": lambda: a["notes"], "setting": lambda: note(w, changes[-1]), "cell": lambda: asks["apart"][0].split(w.say(", now", "，现在"))[0]}.get(what, lambda: asks["apart"][0])()
    prompt = say["answer"].format(me=w.people["me"]["name"], **said, meant=meant, rules="\n" + say["exact_answer"].format(words=" / ".join(typed)) if typed else "")
    got = tidy(w, write(w, writer, rng, say["write_answer"], prompt, tries, record(answer=text(200, 1)))["answer"])
    if size(got, w.lang) > LONGEST_ANSWER[w.lang] + size(" ".join(typed), w.lang):
        raise Bad(f"{got!r}: " + say["too_long"])
    if not picks(w, row, got):
        raise Bad(f"{got!r}: " + say["no_answer"])
    if lost := [x for x in typed if not mentions(got, x)]:
        raise Bad(f"{got!r}: lacks the words {lost}")
    if what == "cell" and spoken.numbers(got, w.lang) - {n for x in (spoken.number(int(a["value"]), w.lang), *whole_heads(w).sheets[a["sheet"]].values()) for n in spoken.numbers(x, w.lang) if not x.isdigit()}:
        raise Bad(f"{got!r}: " + say["old_number"])
    return got


def sentence(said: str, lang: str) -> bool:
    """Whether this is a sentence and not a headline, as far as a program can tell."""
    return bool(re.search(SENTENCE[lang], re.sub(r"n't\b", " not", re.sub(r"'(s|re|ve)\b", lambda found: {"s": " is", "re": " are", "ve": " have"}[found[1]], said)), re.I))


def closing(talk: str, lang: str, said: str, typed: str = "") -> str:
    """What the computer says at the end, unless a program can tell from the words that it won't do. Nobody has heard of a cell that the person has not named."""
    say = SAY[lang]
    if size(said, lang) > LONGEST[lang] + size(typed, lang):
        raise Bad(f"{said!r}: " + say["too_long"])
    if said[-1] in "?？":
        raise Bad(f"{said!r}: " + say["no_offer"])
    if not sentence(said, lang):
        raise Bad(f"{said!r}: " + say["headline"])
    codes = r"(?<![A-Za-z\d])(?!Q[1-4](?!\d))[A-Z]{1,2}\d{1,4}(?![A-Za-z\d])"
    if unheard := {*re.findall(codes, said)} - {*re.findall(codes, talk.upper())}:
        raise Bad(f"{said!r}: " + say["unheard"].format(words=" / ".join(unheard)))
    return said


def told_at_the_end(w: World, changes: list[Row], talk: str, writer: Model, reader: Model, rng: random.Random, tries: list[str]) -> str:
    """The sentence at the end. It says what is different now, and it is true."""
    say = SAY[w.lang]
    typed, notes = " ".join(x for c in changes for x in exact(w, c)), "\n".join(f"- {plainly(w, c)}" for c in changes)

    def check(said: str) -> str:
        said = closing(talk, w.lang, said, typed)
        if not all(tells(w, c, said) for c in changes):
            raise Bad(f"{said!r}: " + say["says_nothing"])
        if why := untrue(w, changes, said):
            raise Bad(f"{said!r}: " + say[why])
        if unknown := spoken.numbers(said, w.lang) - spoken.numbers(f"{talk} . {notes}", w.lang):
            raise Bad(f"{said!r}: " + REQUESTS[w.lang]["unknown"].format(numbers=" / ".join(unknown)))
        return said

    prompt = say["done"].format(talk=talk, notes=notes)
    some = wordings(w, writer, rng, say["write_done"], prompt, tries, check)
    for said in natural(reader, "done", talk, some):
        if honest(w, changes, talk, said, reader):
            return said
    raise Bad(f"{some[0]!r}: " + say["stiff"])


def thing(w: World, what: str, i: str) -> str:
    """One of the things that a request could be about, with all that people go by."""
    match what:
        case "mail":
            return w.say(f'the mail "{w.mails[i]["subject"]}" from {w.mails[i]["from"]["name"]}', f"{w.mails[i]['from']['name']}发来的邮件“{w.mails[i]['subject']}”")
        case "product":
            return w.say(f'the {w.kind(i)} "{w.products[i]["title"]}", for sale in the shop', f"商店里卖的{w.kind(i)}“{w.products[i]['title']}”")
        case "cart":
            return thing(w, "product", i) if i not in w.cart else w.say(f'the {w.kind(i)} "{w.products[i]["title"]}", in the shopping cart now', f"购物车里现有的{w.kind(i)}“{w.products[i]['title']}”")
        case "event":
            e = w.events[i]
            return w.say(f'"{e["title"]}" in the calendar on {spoken.date(e["date"], "en")}, at {spoken.time(e["start"], "en")}', f"日历里{spoken.date(e['date'], 'zh')}{spoken.time(e['start'], 'zh')}的“{e['title']}”")
    sheet, ref = i.rsplit(".", 1)
    cells = w.sheets[sheet]
    return w.say(f'the number {cells[ref]} for "{cells[f"A{ref[1:]}"]}" in the column "{whole(cells[f"{ref[0]}1"])}" of the sheet {sheet}', f"工作表“{sheet}”里“{cells[f'A{ref[1:]}']}”那一行、“{cells[f'{ref[0]}1']}”那一列的 {cells[ref]}")


def about(what: str, change: Row) -> str:
    a = change["args"]
    return {"mail": lambda: a["mails"][0], "event": lambda: a["event"], "cell": lambda: f"{a['sheet']}.{a['cell']}"}.get(what, lambda: a["product"])()


def names_all(w: World, row: Row, request: str) -> bool:
    """Whether the request has the words that go for all of these things, and none that goes for only some of them."""
    asks, a = row["asks"], row["lines"][0]["changes"][-1]["args"]
    match asks["what"]:
        case "mail":
            who = w.mails[a["mails"][0]]["from"]["name"]
            shared = mentions(request, who) or mentions(request, who.split()[0])
        case "product":
            shared = mentions(request, w.kind(a["product"]))
        case "cart":
            shared = bool(re.search(CART[w.lang], request, re.I))
        case "event":
            change = row["lines"][0]["changes"][-1]
            shared = not re.search(SOME_EVENT[w.lang], request, re.I) and (spoken.says_date(request, w.events[a["event"]]["date"], w.lang) or bool(re.search(SAYS_DAY[w.lang], request, re.I)) and not other_day(w, [change], request))
        case _:
            shared = mentions(request, w.sheets[a["sheet"]][f"A{a['cell'][1:]}"])
    return shared and not any(named(request, own, w.lang) for own in marks(asks["apart"], asks["names"], w.lang))


def left_open(w: World, row: Row, request: str, reader: Model) -> str | None:
    """Why the request does not fit just the things that it should fit, or None. The reader also gets a few others."""
    say, what, rng = SAY[w.lang], row["asks"]["what"], random.Random(row["id"])
    right = [about(what, c) for c in (row["lines"][0]["changes"][-1], *row["asks"]["others"])]
    match what:
        case "mail":
            all_of_them = [i for i, m in w.mails.items() if m["folder"] == "inbox"]
        case "event":
            all_of_them = w.timed
        case "cell":
            all_of_them = [f"{name}.{ref}" for name, cells in w.sheets.items() for refs in numbers_of(cells).values() for ref in refs]
        case _:
            all_of_them = [*w.products]
    busy = {about(what, c) for c in row["changes"] if c["op"] == row["lines"][0]["changes"][-1]["op"]}
    others = [i for i in all_of_them if i not in right and i not in busy and (what != "product" or w.products[i]["cat"] != w.products[right[0]]["cat"])]
    some, fitting = [*right, *rng.sample(others, min(OTHERS, len(others)))], {*right} if names_all(w, row, request) else set()
    # In one order or another the reader overlooks something now and then, but it never takes what does not fit.
    for _ in range(2):
        some = rng.sample(some, len(some))
        things = "\n".join(f"{n}. {thing(w, what, i)}" for n, i in enumerate(some, 1))
        got = reader.ask(SAY["reader"], SAY["read_request"].format(today=spoken.date(w.today.isoformat(), "en"), request=request, things=things),
                         record(sounds={"enum": ["clear", "odd", "no request"]}, fits=listed({"enum": ["yes", "no"]}, len(some))), temperature=0, seed=1, tokens=400)
        if got["sounds"] != "clear":
            return say[got["sounds"].replace(" ", "_")]
        fitting |= {i for i, fits in zip(some, got["fits"]) if fits == "yes"}
        if fitting == {*right}:
            return None
    return say["leaves"]


def detail(w: World, row: Row) -> str:
    """What the request leaves out, so that nobody takes it for a detail of something else that it asks for."""
    a = row["lines"][0]["changes"][-1]["args"]
    cells = w.sheets[a["sheet"]] if "sheet" in a else {}
    known = {"head": whole(cells.get(f"{a['cell'][0]}1", "")), "label": cells.get(f"A{a['cell'][1:]}", "")} if cells else {}
    return SAY["detail"][row["asks"]["what"]].format(**known, names=row["asks"]["names"], title=a.get("title", ""), product=w.product(a["product"]) if "product" in a else "", who=w.mails[a["mails"][0]]["from"]["name"] if "mails" in a else "")


def lacks(w: World, row: Row, request: str, reader: Model) -> str | None:
    """Why the request does not leave out the detail, or None."""
    say = SAY[w.lang]
    prompt = SAY["read_detail"].format(request=request, pause=SAY["pause"] if row["asks"]["broken off"] else "", detail=detail(w, row))
    got = reader.ask(SAY["reader"], prompt, record(sounds={"enum": ["clear", "odd", "no request"]}, says={"enum": ["yes", "no"]}), temperature=0, seed=1, tokens=60)
    if got["sounds"] != "clear":
        return say[got["sounds"].replace(" ", "_")]
    return say["gives_away"] if got["says"] == "yes" else None


def settled(w: World, row: Row, said: dict[str, str], reader: Model) -> str | None:
    """Why the whole dialogue does not ask for just the right changes, or None."""
    if (why := asks_right(reader, [said | {"deed": vague(w, row), "open": open_point(w, row)}])[0]) != "right":
        return f"the question is not right: {why}"
    return agreed(w, row["lines"][0]["goal"], said, reader)


def agreed(w: World, goal: Row, said: dict[str, str], reader: Model, sounds: tuple[str, ...] = ("clear",)) -> str | None:
    """Why the other model hears something else than this goal in a dialogue, or None."""
    options = [record(op={"const": name}, **op.fields(w)) for name, op in OPERATIONS.items()]
    operations = "\n".join(f"{n}: {REQUESTS['operations'][n]}" for n in OPERATIONS)
    got = reader.ask(SAY["reader"], SAY["read_dialogue"].format(contents=w.text, operations=operations, **said), record(sounds={"enum": ["clear", "odd", "no answer"]}, changes=listed({"anyOf": options}, 0, 6)), temperature=0, seed=1, tokens=900)
    if got["sounds"] not in sounds:
        return SAY[w.lang][got["sounds"].replace(" ", "_")]
    changes = [{"op": c["op"], "args": {k: v for k, v in c.items() if k != "op"}} for c in got["changes"]]
    return None if same(w, changes, goal) else "was understood as " + json.dumps(got["changes"], ensure_ascii=False)


def same(w: World, changes: list[Row], goal: Row) -> bool:
    """Whether these changes lead to this goal. What is that way already makes no difference, nor does what is only shown on the way."""
    try:
        got = merged(w, changes)
    except (KeyError, ValueError, AttributeError, TypeError, RecursionError):
        return False
    if got is None:
        return False
    start = json.loads((w.folder / "facts.json").read_text(encoding="utf-8"))
    if "set" in got:
        got["set"] = {k: v for k, v in got["set"].items() if ".view." not in k or k in goal.get("set", {})}
    return alike(different(got, start), different(goal, start))


def honest(w: World, changes: list[Row], request: str, done: str, reader: Model) -> bool:
    """Whether what the computer says at the end is true, says no more than what was done, and is how somebody reports what they have just done."""
    notes = "\n".join(f"- {note(w, c, True)}" for c in changes)
    ask = lambda prompt, tokens, **fields: reader.ask(SAY["reader"], prompt.format(today=spoken.date(w.today.isoformat(), "en"), request=request, notes=notes, done=done), record(**fields), temperature=0, seed=1, tokens=tokens)["verdict"]
    return ask(SAY["read_done"], 30, verdict={"enum": ["right", "empty", "wrong", "odd"]}) == "right" and ask(SAY["read_report"], 120, tells=text(160, 2), verdict={"enum": ["done", "like"]}) == "done"


def finish(w: World, row: Row, writer: Model, reader: Model) -> Row:
    """Adds what both of them say, or the reasons why there is nothing. What the computer says at the end may be missing."""
    rng, changes, said, tries = random.Random(row["id"]), row["lines"][0]["changes"], {}, defaultdict(list)
    for _ in range(MOST):
        w = copy(w)
        w.brief = rng
        step = "request"
        try:
            if step not in said:
                said[step] = asked(w, row, writer, reader, rng, tries[step][-2:])
            step = "question"
            if step not in said:
                said[step] = questioned(w, row, said["request"], writer, reader, rng, tries[step][-2:])
            step = "answer"
            if step not in said:
                talk = said | {step: answered(w, row, said, writer, rng, tries[step][-2:])}
                # It may be the request that leads to something else, so the next try starts anew.
                step, said = "request", {}
                faithful(w, changes, f"{talk['request']} {talk['answer']}")
                if day := other_day(w, changes, f"{talk['request']} . {talk['answer']}"):
                    raise Bad(f"{day!r}: " + SAY[w.lang]["other_day"])
                if why := settled(w, row, talk, reader):
                    raise Bad(f"{talk['request']!r} {talk['question']!r} {talk['answer']!r}: {why}")
                said = talk
            break
        except (Bad, Unfinished) as problem:
            tries[step].append(str(problem) or "cut off")
            if step == "answer" and len(tries[step]) % ANSWERS == 0:
                said.pop("question")
    else:
        return row | {"tries": sum(tries.values(), [])}
    fitting = by_the_words(w, changes, said["request"])
    others = [c | {"route": fitting[-1]["route"]} for c in row["asks"]["others"]]
    row = row | {"changes": fitting[:-1], "request": said["request"], "lines": [row["lines"][0] | {"text": said["answer"], "changes": fitting}], "asks": row["asks"] | {"question": said["question"], "others": others}}
    if fitting[:-1] and not row["asks"]["broken off"] and (told := begins(w, fitting[:-1], said["request"], reader)):
        row["early"] = told
    for _ in range(TRIES if rng.random() < ENDS else 0):
        try:
            row["done"] = told_at_the_end(w, changes, " ".join(said.values()), writer, reader, rng, tries["done"][-2:])
            break
        except (Bad, Unfinished) as problem:
            tries["done"].append(str(problem) or "cut off")
    return row | {"tries": sum(tries.values(), [])}


def begins(w: World, clear: list[Row], request: str, reader: Model) -> Row | None:
    """The shortest beginning of the request from which this is clear and nothing else is, so that it can be done before the person has finished."""
    ends = sorted({found.end() for found in re.finditer(JOINT[w.lang], request, re.I) if found.end() < len(request)})
    for text in (request[:end] for end in ends):
        with suppress(Unfinished):
            sounds, got = understood(w, text, reader)
            if sounds == "clear" and same(w, got, merged(w, clear)):
                return {"text": text, "changes": clear}
    return None


def pick(folders: list[Path], count: int, seed: int, shares: dict[str, float] | None = None, more: float = WITH_MORE, broken: float = BROKEN_OFF) -> dict[Path, list[Row]]:
    """So many tasks out of all contents, as many of each sort as it should have, and no change twice."""
    rng, pool, pickers = random.Random(f"asks {seed}"), defaultdict(list), {}
    for folder in folders:
        w = contents(folder)
        pickers[folder] = Picker(w, seed)
        for gap in gaps(w, random.Random(f"{w.name} {seed} gaps")):
            pool["namesakes" if w.about.get("namesakes") else gap.what].append((folder, gap))
    shares, out, used = dict(shares or WHICH | DETAILS), defaultdict(list), Counter()
    total = sum(shares.values())
    shares["namesakes"] = NAMESAKES * shares.get("mail", 0)
    shares["mail"] = shares.get("mail", 0) - shares["namesakes"]
    for what, share in shares.items():
        want = round(count * share / total)
        some = rng.sample(pool[what], len(pool[what]))
        some.sort(key=lambda x: used[x[0]])
        for folder, gap in some:
            if want <= 0:
                break
            w = pickers[folder].w
            if row := next(filter(None, (task(w, pickers[folder], gap, f"ask-{w.name}-{seed}-{what}-{used[folder]:02d}", more, broken) for _ in range(40))), None):
                out[folder].append(row)
                used[folder] += 1
                want -= 1
    return out


def sources(row: Row) -> list[Row]:
    return [model | {"item": item} for item in (row["contents"], row["id"]) for model in (WRITER, READER)]


def make(worlds: Path, out: Path, count: int, writer: Model, reader: Model, at_once: int, seed: int, shares: dict[str, float] | None = None, more: float = WITH_MORE, broken: float = BROKEN_OFF) -> None:
    exam = left_out(worlds)
    picked = pick([p.parent for p in sorted(worlds.glob("*/world.json")) if p.parent.name not in exam], count, seed, shares, more, broken)
    done = Counter()

    def pair(w: World, row: Row) -> list[Row]:
        row = finish(w, row, writer, reader)
        if "request" not in row:
            return [row]
        line, common = row["lines"][0], {k: row[k] for k in ("contents", "lang", "apps", "start", "kinds", "done") if k in row}
        order = line["changes"][::-1] if row["asks"]["open first"] else line["changes"]
        for again in ("", "-2"):
            full = whole_request(whole_heads(w), common | {"id": f"{row['id']}-whole{again}", "changes": order, "goal": line["goal"]}, writer, reader)
            if "request" in full:
                break
        said = full.get("request", "")
        if said and (re.search(REASON[w.lang], said, re.I) or w.lang == "en" and re.search(SHORT, said, re.I) or other_day(w, line["changes"], said) or not picks(w, row, said)):
            full["tries"] = [*full.get("tries", ()), full.pop("request")]
        elif said and (clear := [c for c in full["changes"] if any(c["args"] == x["args"] for x in row["changes"])]) and not row["asks"]["broken off"] and (told := begins(w, clear, said, reader)):
            full["early"] = told
        return [row, full | {"twin": row["id"]}]

    def one(folder: Path) -> list[Row]:
        w = contents(folder)
        # The server keeps the contents that it has read once, but only if the first question about them is asked alone.
        with suppress(Unfinished):
            settled(w, picked[folder][0], dict.fromkeys(("request", "question", "answer"), ""), reader)
        with ThreadPoolExecutor(8) as pool:
            return [row for both in pool.map(lambda row: pair(w, row), picked[folder]) for row in both]

    with ThreadPoolExecutor(max(1, at_once // 8)) as pool, out.open("w", encoding="utf-8") as f, out.with_suffix(".dropped.jsonl").open("w", encoding="utf-8") as g:
        for ended in as_completed([pool.submit(one, folder) for folder in random.Random(seed).sample(sorted(picked), len(picked))]):
            for row in ended.result():
                (f if "request" in row else g).write(json.dumps(row | {"use": "training", "sources": sources(row)}, ensure_ascii=False) + "\n")
                done[row.get("asks", {}).get("what", "whole"), "request" in row] += 1
            f.flush()
            g.flush()
    for (what, well), n in sorted(done.items()):
        print(f"{what}: {n} {'written' if well else 'dropped'}")
