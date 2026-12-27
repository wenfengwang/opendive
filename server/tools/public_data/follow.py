"""Says some requests of a session again the way people do who go on talking, so that they depend on what happened before.

The earlier sentences stay as they are. `relation` compares the recorded action of a part with what happened just before it, and an
open model writes the sentence that goes with what it finds:
- again: the same button once more, for the same thing or for another one, or to take back what it did
- back: the screen looks again as it did a few steps before, as when a window is closed
- beside: the thing next to the last one, used in the same way
- there: a text is typed where the last click was
- count, name: something is chosen in the menu or the list that has just opened, by its place or only by its name
- named: the request is about something that a request just before has named

Only parts with one step are said in this way.

A sentence is kept if nobody can know from its words alone what to do, and if somebody who knows what happened before takes it for
the full request and points at the place of the recording.
"""

import json
import random
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from public_data import rules
from public_data.parts import NOTE, TEXT, YES, Part, Service, aloud, changed, fault, opened, packed, plain, ringed, scaled, shape, steps_of
from public_data.sessions import listed
from public_data.thoughts import near
from public_data.wording import COMPUTER

TRIES, LOOK_BACK, RECENT = 3, 6, 2
SAME_PLACE, IN_COLUMN, IN_ROW = (0.012, 0.018), (0.02, 0.12), (0.2, 0.012)
SAME_SCREEN, OTHER_SCREEN, MENU, STAYS = 0.02, 0.04, 0.4, 0.1
A_LIST = re.compile(r"\b(menu|submenu|dropdown|drop-down|list|suggestions|gallery)\b", re.I)
POINTS_BACK = re.compile(
    r"\b(it|its|them|there|here|this one|that one|the one|the same|too|also|again|once more|one more|the (first|second|third|fourth|fifth|sixth|last|next) (one|of them))\b"
    r"|[它也再]|[这那](个|里|儿|边|些|张|行|条|封|页|份|一)|第[一二三四五六七八九十]+[个项条张行]|最后(一|那)?个|下一[个项条张行]|一样|刚才", re.I)
POINTS_THERE = re.compile(r"\b(here|there|it|this|that)\b|[这那](里|儿|个|边)", re.I)
OPENED = re.compile(r"\b(open|opens|opened|appear|appears|appeared|expanded|show|shows|shown|showing|displayed)\b", re.I)
CLOSED = re.compile(r"\b(closed|closes|disappeared|dismissed|hidden|collapsed)\b", re.I)

SENTENCE = """Somebody talks to an assistant that uses their computer. They say one sentence, the assistant does it, and then they say the next one. Some things they do themselves.

What has happened so far:
{before}

Now they want this, and the assistant does it as in the pictures: {full}

{relation}

People who go on talking don't say again what is clear from before. Write the sentence the way they say it at this moment.

- {form}
- It asks for exactly the same. Whoever knows what has happened and sees the first picture knows at once what to do. Whoever only hears this one sentence doesn't know it.
- Never mention the pictures, a ring or an arrow. Write numbers as words.
- Use short and plain words, the way people talk. Use words of your own, not those of the examples.

Examples:
{examples}

Answer in JSON.
"request": the sentence, or "" if nobody would say it like that here.
"back": what was left out, or what the words stand for that point back."""

SENTENCE_CHINESE = """有个人一句一句地让助手操作电脑：他说一句，助手做完，他再说下一句。有些事他自己做。

到现在为止发生了这些事：
{before}

现在他要的是下面这件事，助手会像图里那样去做：{full}

{relation}

人接着说话的时候，不会把前面已经清楚的事再说一遍。写出他这时候会说的那句中文。

- {form}
- 要做的事完全一样。知道前面发生了什么、又看得到第一张图的人，一听就知道该做什么；只听到这一句的人不知道。
- 不提图片、圆圈和箭头。数字用汉字写。
- 用短句和常用词，像平时说话。用自己的话，不要照抄例子。

例子：
{examples}

用 JSON 回答。
"request"：这句话。如果这时候没有人会这么说，写空字符串。
"back"：省掉的是什么，或者指回去的词指的是什么。"""

FORMS = {
    "again": {
        "en": 'They say that it should happen once more, or to the next thing too, or that it should be taken back, whichever is true here.',
        "zh": "他说的是再来一次，或者这一个也一样，或者还是改回去，看这里是哪一种。",
    },
    "back": {
        "en": "They say that it should be closed again, or that they want to go back, whichever is true here. They don't say the name of what is closed.",
        "zh": "他说的是把它关了，或者回到刚才那里，看这里是哪一种。不说关掉的东西叫什么。",
    },
    "beside": {
        "en": 'They don\'t say its name, but where it is from the last one, such as "the one below it" or "the next one". If the same should happen to it, they only say "too" or "the same". Otherwise they say what is different.',
        "zh": "不说它的名字，只说它在刚才那个的哪一边，例如“下面那个”“下一个”“旁边那个”。如果要做的事一样，只说“也”“一样”。不一样的话，说出哪里不一样。",
    },
    "there": {
        "en": 'They only say what to write, with a word such as "here" or "there" for the place. The text is in the sentence, letter for letter, in quotes.',
        "zh": "只说写什么，地方用“这里”“那儿”这样的词代替。要打的字原样出现在句子里，用引号括起来。",
    },
    "count": {
        "en": "They only say which place it has in this list, with the words given above. They don't say its name.",
        "zh": "只说它在这个列表里是第几个，用上面给出的说法。不说它的名字。",
    },
    "name": {
        "en": "They only say its name, as an answer to the list that has just opened. They don't say that it should be clicked or chosen in a menu.",
        "zh": "只说它的名字，像是在回答刚打开的那个列表，例如“就 Georgia 吧”。不说点击，也不说在哪个菜单里选。句子里至少要有一个汉字。",
    },
    "named": {
        "en": 'They use a word such as "it", "that", "there", "the same" or "too" for what was named before. What is new stays in the sentence, with its name.',
        "zh": "前面说过的东西用“它”“那个”“里面”“一样”“也”这样的词代替。新出现的东西留着，名字照原样说。",
    },
}

EXAMPLES = {
    "again": {
        "en": (
            ("Turn on the ruler.", "Turn off the ruler.", "No, turn it off again.", "it = the ruler"),
            ("Zoom in on the map.", "Zoom in on the map.", "A bit more.", "zoom in"),
            ("Delete the first mail.", "Delete the mail from the bank.", "This one too, please.", "delete"),
            ("Go to the next slide.", "Go to the next slide.", "And one more.", "go to the next slide"),
        ),
        "zh": (
            ("把标尺打开。", "把标尺关掉。", "算了，还是关掉吧。", "标尺"),
            ("把地图放大。", "把地图放大。", "再大一点。", "放大地图"),
            ("把第一封邮件删掉。", "把银行发来的邮件删掉。", "这封也不要了。", "删掉"),
            ("翻到下一页。", "翻到下一页。", "再往后翻一页。", "翻到下一页"),
        ),
    },
    "back": {
        "en": (
            ("Show me the history.", "Close the history panel.", "Okay, close that again.", "that = the history panel"),
            ("Open the article about Rome.", "Go back to the search results.", "Go back to where we were.", "the search results"),
            ("Make the title red.", "Undo the change of the colour.", "No, undo that.", "that = the red title"),
        ),
        "zh": (
            ("让我看看历史记录。", "把历史记录面板关掉。", "好了，把它关了。", "历史记录面板"),
            ("打开讲罗马的那篇文章。", "回到搜索结果页面。", "回到刚才那一页。", "搜索结果页面"),
            ("把标题改成红色。", "撤销标题颜色的修改。", "不好看，撤回来吧。", "标题改成红色"),
        ),
    },
    "beside": {
        "en": (
            ("Tick Breakfast.", "Tick Parking.", "And the one below it.", "tick, below Breakfast"),
            ("Turn on Wi-Fi.", "Turn off Bluetooth.", "Turn the next one off.", "the next switch, Bluetooth"),
            ("Show me the photos.", "Show me the videos.", "Now what's right next to it.", "it = the photos"),
        ),
        "zh": (
            ("把早餐勾上。", "把停车勾上。", "下面那个也勾上。", "早餐下面的停车"),
            ("打开无线网。", "关掉蓝牙。", "下一个关掉。", "无线网下面的蓝牙"),
            ("看一下照片。", "看一下视频。", "再看看旁边那个。", "照片旁边的视频"),
        ),
    },
    "there": {
        "en": (
            ("Click the cell next to Paris.", "Type 2019 in the cell next to Paris.", "Put \"2019\" in there.", "there = the cell next to Paris"),
            ("Click the search box.", "Type blue shoes in the search box.", "Write \"blue shoes\" here.", "here = the search box"),
            ("Click the name of the list.", "Type groceries as the name of the list.", "Call it \"groceries\".", "it = the list"),
        ),
        "zh": (
            ("点一下巴黎旁边的格子。", "在巴黎旁边的格子里输入 2019。", "这里填“2019”。", "巴黎旁边的格子"),
            ("点一下搜索框。", "在搜索框里输入 blue shoes。", "在这儿写“blue shoes”。", "搜索框"),
            ("点一下列表的名称。", "把列表的名称写成“买菜”。", "就叫“买菜”吧。", "列表的名称"),
        ),
    },
    "count": {
        "en": (
            ("Open the list of fonts.", "Choose Georgia in the list of fonts.", "Take the third one.", "the third font, Georgia"),
            ("Show me the sizes.", "Choose A5 as the size.", "The last one, please.", "the last size, A5"),
            ("(they opened the View menu)", "Click Zoom in the View menu.", "The second one there.", "the second entry, Zoom"),
        ),
        "zh": (
            ("打开字体列表。", "在字体列表里选 Georgia。", "选第三个。", "第三个字体 Georgia"),
            ("看看有哪些尺寸。", "尺寸选 A5。", "就要最后那个。", "最后一个尺寸 A5"),
            ("（他自己打开了视图菜单）", "点视图菜单里的缩放。", "点里面第二个。", "第二项：缩放"),
        ),
    },
    "name": {
        "en": (
            ("Open the list of fonts.", "Choose Georgia in the list of fonts.", "Georgia, please.", "choose it in the list of fonts"),
            ("(they opened the menu for the year)", "Set the year to 2019.", "Twenty nineteen.", "set the year to it"),
            ("Show me the sizes.", "Choose A5 as the size.", "I'll take A5.", "as the size"),
        ),
        "zh": (
            ("打开字体列表。", "在字体列表里选 Georgia。", "Georgia 吧。", "在字体列表里选它"),
            ("（他自己打开了年份菜单）", "把年份设为二零一九。", "二零一九。", "把年份设为它"),
            ("看看有哪些尺寸。", "尺寸选 A5。", "就 A5。", "尺寸选它"),
        ),
    },
    "named": {
        "en": (
            ("Download budget.xlsx.", "Open the file budget.xlsx.", "Okay, now open it.", "it = budget.xlsx"),
            ("Make the title bold.", "Make the title red.", "And make it red.", "it = the title"),
            ("Set Alerts to Off.", "Set Reminders to Off.", "Reminders too.", "set to Off"),
            ("Open the folder Trips.", "Open Rome.jpg in the folder Trips.", "Show me Rome.jpg in there.", "there = the folder Trips"),
        ),
        "zh": (
            ("下载 budget.xlsx。", "打开 budget.xlsx。", "好，把它打开。", "budget.xlsx"),
            ("把标题加粗。", "把标题改成红色。", "再改成红色。", "标题"),
            ("把提醒改成关闭。", "把通知改成关闭。", "通知也一样。", "改成关闭"),
            ("打开旅行文件夹。", "打开旅行文件夹里的 Rome.jpg。", "看看里面的 Rome.jpg。", "旅行文件夹"),
        ),
    },
}

ALONE = """Somebody says one sentence to an assistant that uses their computer. You only hear this sentence. You don't know what was said or done before it, and you don't see the screen.

Do the words themselves say what to do, and with which thing? Write what is missing, or "" if nothing is missing. That the thing has to be found on the screen first is fine.

Examples:
"Open the File menu." -> ""
"Open it." -> "what to open"
"Type that name in the search box." -> "which name"
"Click the button that says Next." -> ""
"Off, please." -> "what to turn off"
"The next one too." -> "what to do, and the next one of what"
"Write 2019 here." -> "where to write it"
"Choose Georgia as the font." -> ""
"Georgia, please." -> "what to do with Georgia"
"Take the second one." -> "the second one of what"
"保存文件。" -> ""
"就选那个。" -> "选哪个"
"通知也一样。" -> "要做什么"
"点击它。" -> "点击什么"
"把标题改成红色。" -> ""
"再来一次。" -> "再做一次什么"

Answer in JSON with "missing".
{request} ->"""


PLACES = {
    "en": (("first", "second", "third", "fourth", "fifth"), "last", "second to last"),
    "zh": (("第一", "第二", "第三", "第四", "第五"), "最后", "倒数第二"),
}

COUNTED = re.compile("|".join(sorted({word for words, *ends in PLACES.values() for word in (*words, *ends)}, key=len, reverse=True)), re.I)

ENTRIES = """On this screen a menu or a list has just opened. The mouse pointer is on it or close to it.

Answer in JSON.
"entries": all entries of this menu or list from the top to the bottom, each one as it is written there. Leave out headings, lines between them and boxes to type in.
"column": true if the entries are one below the other in one column, false if they are in several columns or in a grid.
"more": true if the list can be scrolled, or is cut off at the bottom, so that there can be more entries."""

NEIGHBOURS = """Two things on this screen have a red ring. The second picture shows the same place larger. The rings are drawn into the pictures and are not on the screen.

Answer in JSON.
"first", "second": the two things, with the text on them.
"between": the other things of the same kind that are between the two, such as other entries of the list, other rows, other tabs or other switches.
"alike": true if both are things of the same kind in the same row, list, table or group."""

DOES = """This is the screen of {computer}. The person who sits there talks to an assistant that uses the computer for them.
{before}
Now they say: {request}

What exactly does this sentence ask the assistant to do? Answer in JSON.
"does": in at most 30 words, everything that it asks for, with the names of the things and the text to type. If that isn't clear, your best guess."""

SAME = """Somebody wants this from an assistant that uses their computer: {one}

The assistant understood them like this: {other}

Did it understand them right? It did if it goes for the same thing with the same result, also if it says how, such as "click the X to close the window" for "close the window". It did not if it goes for another thing, uses another text or value, or leaves something out.

Answer in JSON with "same"."""


def relation(part: Part, rows: list[dict], rng: random.Random) -> list[tuple[str, str, str]]:
    """What a part has to do with what happened just before: each kind of sentence that goes with it, the reason, and what has to be in it."""
    row, step, before, found = part.row, part.mine[0], part.steps[max(0, part.row["first"] - LOOK_BACK) : part.row["first"]], []
    last, now = before[-1], step["actions"][0]
    then = last["actions"][0] if last["actions"] else {"kind": "wait"}
    moved, reason = changed(opened(part.folder, last["image"]), opened(part.folder, step["image"]), [])[0], f"Just before, this happened: {effect(last)}"
    if now["kind"] == "click" and then["kind"] in ("click", "type") and moved <= MENU and A_LIST.search(effect(last)) and OPENED.search(effect(last)):
        if place := place_in_list(part, rng):
            found.append(("count", f"{reason} Now they choose something in it. Its place in this list: {place}.", place))
        found.append(("name", f"{reason} Now they choose something in it.", ""))
    elif same(now, then):
        found.append(("again", f"It is the same action at the same place as just before. {reason} Now this happens: {effect(step)}", ""))
    elif (side := beside(now, then)) and moved <= STAYS and next_to_it(part, last):
        found.append(("beside", f"It is aimed at the thing right {side} the one from just before. {reason}", ""))
    elif now["kind"] == "type" and then["kind"] == "click" and (moved or rows[-1].get("asked")):
        found.append(("there", f"The text is typed at the place that was clicked just before: {effect(last)}", ""))
    if earlier := next((earlier for earlier in reversed(before) if taken_back(earlier, step, part.folder)), None):
        found.append(("back", f"After it, the screen looks again as it did before this: {effect(earlier)}", ""))
    for earlier in reversed(rows):
        if row["first"] - earlier["end"] > RECENT:
            break
        if earlier.get("asked") and (shared := names(row["request"]) & names(earlier.get("full", earlier["request"]))):
            found.append(("named", f"The person has talked about this before, so they don't say it again: {', '.join(sorted(shared))}.", ""))
            break
    return found


def taken_back(earlier: dict, step: dict, folder: Path) -> bool:
    """Whether a step closes what an earlier one has opened, or leads back to the screen before it."""
    start = opened(folder, earlier["image"])
    if changed(start, opened(folder, step["after"]), [])[0] <= SAME_SCREEN and changed(start, opened(folder, step["image"]), [])[0] >= OTHER_SCREEN:
        return True
    return bool(CLOSED.search(effect(step)) and OPENED.search(effect(earlier)) and names(effect(step)) & names(effect(earlier)) - SHOWN)


def effect(step: dict) -> str:
    return (step.get("look") or {}).get("effect") or "something changed on the screen."


def same(now: dict, then: dict) -> bool:
    if now["kind"] != then["kind"] or now["kind"] not in ("click", "keys", "scroll"):
        return False
    if now["kind"] == "click":
        return (now["button"], now["count"]) == (then["button"], then["count"]) and all(abs(a - b) <= far for a, b, far in zip(now["at"], then["at"], SAME_PLACE))
    return now["keys"] == then["keys"] if now["kind"] == "keys" else (now["dx"] > 0, now["dy"] > 0) == (then["dx"] > 0, then["dy"] > 0)


def beside(now: dict, then: dict) -> str | None:
    """On which side of the last click this one is, if both are in one column or one row."""
    if now["kind"] != "click" or then["kind"] != "click" or (now["button"], now["count"]) != (then["button"], then["count"]) or same(now, then):
        return None
    across, down = now["at"][0] - then["at"][0], now["at"][1] - then["at"][1]
    if abs(across) <= IN_COLUMN[0] and abs(down) <= IN_COLUMN[1]:
        return "below" if down > 0 else "above"
    if abs(across) <= IN_ROW[0] and abs(down) <= IN_ROW[1]:
        return "to the right of" if across > 0 else "to the left of"
    return None


SHOWN = {"opened", "closed", "showing", "shows", "displayed", "appeared", "disappeared", "with", "was", "more", "including", "like", "screen", "panel", "sidebar", "popup"}
COMMON = {
    "below", "above", "next", "first", "last", "new", "all", "search", "one", "text", "field", "cell", "the", "and", "for", "with", "from", "into", "then", "now", "okay", "please", "can", "could", "you", "want", "need", "this", "that", "click", "open", "type", "press", "select", "choose",
    "show", "turn", "set", "add", "put", "make", "take", "button", "menu", "option", "options", "tab", "page", "box", "dropdown", "icon", "dialog", "window", "file", "list", "settings",
}


def names(request: str) -> set[str]:
    """The things that a request talks about: its longer words, and in Chinese the names in Latin letters and in quotes."""
    quoted = {name.strip().casefold() for name in re.findall(r"[“\"'‘]([^”\"'’]{2,40})[”\"'’]", request)}
    return quoted | {word for word in (word.strip(".-").casefold() for word in re.findall(r"[A-Za-z][\w.\-]+", request)) if len(word) > 2 and word not in COMMON}


def happened(steps: list[dict], rows: list[dict]) -> list[str]:
    """What was said and done before, a line for each part."""
    lines = []
    for row in rows:
        done = " ".join(effect(step) for step in steps[row["first"] : row["end"]] if step.get("look"))
        lines.append(f"They said: {row['request']} The assistant did it. {done}" if row.get("asked") else f"They did something without the assistant. {done}")
    return lines[-6:]


def written(kind: str, reason: str, part: Part, before: list[str], temperature: float, rng: random.Random) -> dict | None:
    lang = part.lang
    examples = "\n".join(
        json.dumps({"before": said, "now": now}, ensure_ascii=False) + " -> " + json.dumps({"request": request, "back": back}, ensure_ascii=False)
        for said, now, request, back in rng.sample(EXAMPLES[kind][lang], 3)
    )
    text = (SENTENCE if lang == "en" else SENTENCE_CHINESE).format(
        before="\n".join(f"- {line}" for line in before), full=part.row["request"], relation=reason, form=FORMS[kind][lang], examples=examples)
    answer = part.service([*part.shown, *packed([text])], shape(request=TEXT, back=NOTE), temperature)
    return answer if answer and answer["request"] and plain(answer["request"]) != plain(part.row["request"]) else None


def place_in_list(part: Part, rng: random.Random) -> str | None:
    """Which place the thing has in the list that has just opened, in the words that people use, if they would count at all."""
    name, (from_top, last, before_last) = plain(part.mine[0]["look"]["text"]), PLACES[part.lang]
    entries = {"type": "array", "items": NOTE, "maxItems": 60}
    found = part.service(packed([opened(part.folder, part.mine[0]["image"]), ENTRIES]), shape(entries=entries, column=YES, more=YES), 0)
    if not found or not found["column"] or not name:
        return None
    written = [plain(entry) for entry in found["entries"]]
    alike = [at for at, entry in enumerate(written) if entry == name] or [at for at, entry in enumerate(written) if entry and (entry.startswith(name) or name.startswith(entry))]
    if len(alike) != 1:
        return None
    at, end = alike[0], len(written) - 1
    if at == end > 1 and not found["more"]:
        return last
    words = [*from_top[at : at + 1], *([before_last] if at == end - 1 > 2 and not found["more"] else [])]
    return rng.choice(words) if words else None


def next_to_it(part: Part, last: dict) -> bool:
    """Whether the last thing is still there and nothing of the same kind is between it and this one."""
    whole, place = opened(part.folder, part.mine[0]["image"]), part.mine[0]["actions"][0]["at"]
    pictures = [ringed(whole, [last["actions"][0]["at"], place], min(1280, whole.width), 14), ringed(*near(whole, [last["actions"][0]["at"], place]), 960, 26)]
    found, name = part.service(packed([*pictures, NEIGHBOURS]), shape(first=NOTE, second=NOTE, between={"type": "array", "items": NOTE, "maxItems": 12}, alike=YES), 0), plain((last.get("look") or {}).get("text", ""))
    return bool(found and found["alike"] and not found["between"] and name and name in plain(found["first"] + found["second"]))


def understood(part: Part, request: str, before: list[str]) -> bool:
    """Whether somebody who sees the screen and knows only this much takes a sentence for the same as the full request."""
    talk = "What has happened so far:\n" + "\n".join(f"- {line}" for line in before) if before else ""
    text = DOES.format(computer=COMPUTER["en"][part.system], before=talk, request=json.dumps(request, ensure_ascii=False))
    found = part.service(packed([scaled(opened(part.folder, part.mine[0]["image"]), 1280), text]), shape(does=NOTE), 0)
    judged = found and part.service(packed([SAME.format(one=part.row.get("full", part.row["request"]), other=found["does"])]), shape(same=YES), 0)
    return bool(judged and judged["same"])


def doubt(kind: str, part: Part, answer: dict, needs: str, before: list[str], earlier: list[str]) -> str | None:
    """Why a sentence is not good: it needs nothing from before, or it doesn't lead to what was done."""
    request, name = answer["request"], plain(part.mine[0]["look"]["text"])
    if wrong := fault(part.row | answer, part.mine, part.lang, earlier):
        return wrong
    if kind == "count" and ({word.casefold() for word in COUNTED.findall(request)} != {needs} or name in plain(request)):
        return "counts in another way"
    if kind == "there" and not POINTS_THERE.search(request):
        return "says the place itself"
    if kind not in ("there", "count", "beside") or not POINTS_BACK.search(request):
        alone = part.service(packed([ALONE.format(request=json.dumps(request, ensure_ascii=False))]), shape(missing=NOTE), 0)
        if not alone or not alone["missing"]:
            return "says everything itself"
    if wrong := part.astray([*before, request], part.row["did"], kind == "count"):
        return wrong
    return None if understood(part, request, before) else "not clear from what happened"


def follow(task: dict, rows: list[dict], folder: Path, service: Service) -> list[dict]:
    """The parts again, with the requests that can depend on what happened before. The full request stays in `full`."""
    steps = [step | {"look": None} for step in steps_of(task)[: rows[-1]["end"]]]
    for row in rows:
        for step, look in zip(steps[row["first"] : row["end"]], row["looks"]):
            step["look"] = look or None
    done = []
    for row in rows:
        done.append(row := {**row})
        if not row.get("asked") or not row["first"] or row["end"] - row["first"] > 1:
            continue
        rng, part, row["tried"] = random.Random(f"follow/{row['id']}/{row['part']}"), Part(task["system"], steps, row, folder, service), []
        found, before = relation(part, done[:-1], rng), happened(steps, done[:-1])
        earlier = [other["request"] for other in done[:-1] if other.get("asked")]
        for attempt in range(TRIES if found else 0):
            kind, reason, needs = found[attempt % len(found)]
            answer = written(kind, reason, part, before, 0.8 if attempt >= len(found) else 0, rng)
            if not answer:
                continue
            wrong = doubt(kind, part, answer, needs, before, earlier)
            spoken = None if wrong else aloud(answer["request"], row["lang"], service)
            wrong = wrong or (None if spoken else "can't be said")
            row["tried"].append(answer | {"kind": kind, "wrong": wrong})
            if not wrong:
                needed, look = not understood(part, answer["request"], []), part.mine[0]["look"]
                back = (look["text"] or look["thing"]) if kind in ("count", "beside") else answer["back"]
                row |= {"full": row["request"], "request": answer["request"], "spoken": spoken, "back": back, "kind": kind, "needed": needed}
                break
    return done


def write(root: Path, folder: Path, asked: Path, out: Path, service: Service) -> Counter:
    """Adds the parts of every task in `asked` to `out`. Goes on where it stopped."""
    known, counts, rows = {row["id"] for row in listed(out)} if out.exists() else set(), Counter(), {}
    for row in listed(asked):
        rows.setdefault(row["id"], []).append(row)
    with ThreadPoolExecutor(service.at_once) as pool, open(out, "a", encoding="utf-8") as sink:
        waiting = [pool.submit(follow, task, rows[task["id"]], folder, service) for task, _ in rules.kept("agentnet", root) if task["id"] in rows and task["id"] not in known]
        for ready in as_completed(waiting):
            done = ready.result()
            sink.write("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in done))
            sink.flush()
            counts["tasks"] += 1
            counts.update(f"depends: {row['kind']}" if "kind" in row else "asked" if row.get("asked") else "alone" for row in done)
    return counts
