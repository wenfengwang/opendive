"""Cuts AgentNet tasks into parts of one to five steps, and lets an open vision model write what the user says before each one.

Some parts have no request, and the user does them alone: steps that can't be learned (rules.py), texts that nobody would
dictate, steps about which two looks at the screen disagree, and parts for which no request passes the checks.

For each request the model sees the recorded actions with their screens, the screen after the last one, and the earlier
requests of the same session. Nothing that a closed model wrote is used.

With a table of the steps that went to a wrong place, only these places are used. The request is for what the person did right after
leaving them, and the model that writes it doesn't see the wrong turn.
"""

import base64
import io
import json
import random
import re
import unicodedata
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from threading import Semaphore

import numpy as np
from PIL import Image

from public_data import rules
from public_data.actions import press
from public_data.sample import rank
from public_data.sessions import listed, turned
from public_data.thoughts import marked, near
from public_data.wording import COMPUTER
from voices.request import HAN, LATIN, RequestError, parse

LENGTHS, GOES_ON = (1, 1, 1, 1, 1, 2, 2, 3, 4, 5), 3
DICTATED, SIGNS = 60, 3
TRIES = 4
AROUND, VISIBLE = 40, 150
BESIDE, LARGEST = ((0.006, 0.012), (0.04, 0.03)), 0.2
LONGEST = {"en": 40, "zh": 60}

LOOK = """These pictures show one action of an assistant on {computer}: {action}.

Answer in JSON.
"text": the text that is written on the thing it was aimed at, or right next to it, letter for letter. "" if there is none.
"thing": what kind of thing or place it is, and what it belongs to, for example "the box for the subject", "a file on the desktop" or "an empty part of the page".
"effect": in at most 15 words, what is different on the screen after it, with the names of what opened, closed or changed.
"sure": false if you had to guess what the thing is or what the action did, for example because an icon has no name and nothing visible happened."""

AHEAD = """This is the screen of {computer}. Somebody is about to do this: {action}. The second picture shows the place larger.

The red ring and the red arrow were drawn into the pictures to mark the place. They are not on the screen, so say nothing about them. If the mouse pointer is in the way, pass over it.

Look closely at the thing in the ring. Say which letters or shapes are really there, not what would be usual there.

Answer in JSON.
"inside": the text on this thing, letter for letter, or the shapes that you see if it has no text.
"thing": what kind of thing it is, and what it belongs to.
"now": what is on the screen already that matters for it, for example a menu that is open or a box that is ticked, or "".
"will": in at most 15 words, what this action will do."""

AGREE = """Two people describe the same action on a computer: {action}. The first one saw the screen before and after it, the second one only the screen before it.

First: it was aimed at {one}. What is different after it: {effect}
Second: it is aimed at {other}. On the screen already: {now}. What it will do: {will}

Answer in JSON.
"thing": true if both mean the same thing on the screen, also if one of them says it in other words, or less exactly, or names only a part of its text. false if they name different buttons, icons, fields, words, cells, rows or files.
"use": true if both take it for a thing with the same use. The second one can't know everything that will happen, so a wrong guess about a detail doesn't matter. false if they take it for things with another use, such as pausing and muting, or closing and making smaller, or if what the first one saw as a change was there already for the second one."""

WHERE = """This is the screen of {computer}. The person who sits there talks to an assistant that uses the computer for them, and has said:
{talk}

Which thing on this screen does the assistant {verb} now? Answer in JSON.
"thing": the thing, with the text on it.
"box": where it is, as [left, top, right, bottom] in thousandths of the width and height of the screen."""

STEP = """This is the screen of {computer}. An assistant that uses the computer for somebody now does this:
{what}

Which thing on this screen does it {verb}? Answer in JSON.
"thing": the thing, with the text on it.
"box": where it is, as [left, top, right, bottom] in thousandths of the width and height of the screen."""

SHOWN = "These pictures show what an assistant did on {computer} for the person who sits there."

SCENE = """{earlier}

Then the person said one more sentence, and the assistant did exactly the actions in the pictures for it. Nothing else was done.

"""

WRITE = """First say what each action did. Then write the sentence that the person said.

- {style}
- The sentence asks for {all} and for nothing else. What was done before is not asked for again. If the last action only opened a menu, a page or a dialog, the person asked to open it and said nothing about what comes later. If it only typed or chose something and nothing was confirmed yet, the person asked to type or choose it, not to save, create, send or insert it.
- When they said it, the screen looked like the first picture, and nothing of this had happened yet. The sentence has to make clear which things on that screen the assistant should use.
- {typed}Call things by the names that are written on the screen. If a thing has no name, use the word people have for it, such as "the gear icon". If several things have the same name, say what stands next to the right one, such as "the Edit button for Paris".
- Never say where on the screen something is. Never mention the pictures, a ring or an arrow. Say a number only if it was typed or is written on the screen.
- Use short and plain words, the way people talk to a computer. {manner}

Answer in JSON.
"did": for each action, in at most 12 words, which thing it was aimed at, with the text on it, and what that did.
"sensible": false if the actions went wrong or changed nothing that a person would ask for, otherwise true.
"request": the sentence.
"private": what in the sentence is the name of an ordinary person, such as a contact or the one at the computer, or a user name, an email address or a phone number. "" if there is nothing like that."""

WRITE_CHINESE = """先写出每个操作做了什么，再写出这个人说的那句话。他说的是中文。

- {style}
- 这句话要的就是{all}，一样不少，一样不多。之前已经做过的，不要再说一遍。如果最后一个操作只是打开了一个菜单、页面或者对话框，他要的就是打开它，不要提后面的事。如果只是打了字、选了东西，还没有确认，他要的就是打这些字、选这个东西，不要说成保存、新建、发送或者插入。
- 他说这句话的时候，屏幕还是第一张图的样子，这些操作都还没有发生。助手听了这句话，要能知道用屏幕上的哪个东西。
- {typed}用屏幕上写着的名字来叫东西，英文名称照原样说，不翻译。没有名字的，用大家平时的叫法，例如“齿轮图标”。有几个同名的，就说它旁边是什么，例如“巴黎那一行的编辑”。
- 不说东西在屏幕的什么位置，不提图片、圆圈和箭头。数字只说打进去的，或者屏幕上写着的。
- 用短句和常用词，像平时对着电脑说话，不用“请您”“进行”“将”“该”这类书面说法。{manner}

用 JSON 回答。
"did"：每个操作一句，不超过 20 个字：对准的是哪个东西，上面写着什么，做完以后怎么样了。
"sensible"：如果这些操作做错了，或者没有带来任何人会想要的变化，写 false，否则写 true。
"request"：这个人说的那句话。
"private"：这句话里有没有普通人的名字（例如联系人、用电脑的人自己）、用户名、邮箱地址或者电话号码，有就写出来，没有就写空字符串。"""

CHECK = """Someone claims that the person said this:
{request}

Check it strictly against the pictures.
- Look at the thing in each ring and read the text on it. Is it the thing that the sentence asks for?
- Is everything that the sentence asks for done in the last picture, and was it not done yet in the first one? Opening a menu is not the same as choosing something in it, and typing a name is not the same as saving, creating or sending.
- Did the assistant do or select anything that the sentence does not ask for and that is not needed for it, such as another cell or another file?
- Does the sentence ask again for something that was already done before the first picture?
- Could the assistant know which things to use, from this sentence, from what was said and done before, and from the first picture?

Answer in JSON.
"aimed at": for each action, the text on the thing it was really aimed at, or what that thing is.
"role": for each action, whether the sentence asks for it.
"wrong": in at most 15 words, what does not fit, or "" if everything fits.
"fits": true or false."""

ENDED = """Somebody asked an assistant that uses their computer for something, and it did the steps below. Compare the two, word by word.

- "left": what the request asks for and the steps have not done, or "". Opening a dialog or a menu is not the same as opening a file, saving, or choosing something in it. Typing a name is not the same as saving or creating. Pressing Enter is not the same as typing the text.
- "extra": a step that the request neither asks for nor needs, or "". Steps that lead to what is asked for are needed, such as opening the menu in which something is chosen.

Examples:
{{"request": "Open a file from the Desktop.", "steps": ["press ctrl+o: a dialog for choosing a file opened"]}} -> {{"left": "no file was opened", "extra": ""}}
{{"request": "Show me the files on the Desktop.", "steps": ["press ctrl+o: a dialog with the files on the Desktop opened"]}} -> {{"left": "", "extra": ""}}
{{"request": "Save it as notes.", "steps": ["type \\"notes\\": the file name is notes"]}} -> {{"left": "Save was not clicked", "extra": ""}}
{{"request": "Make the title bold.", "steps": ["click on Format: a menu opened", "click on Bold: the title is bold"]}} -> {{"left": "", "extra": ""}}
{{"request": "Type ls and press Enter.", "steps": ["press enter: the command ls ran"]}} -> {{"left": "ls was not typed", "extra": ""}}
{{"request": "帮我打开 report.docx。", "steps": ["double-click on report.docx: the document opened", "scroll down: the next page is shown"]}} -> {{"left": "", "extra": "scrolled down"}}
{{"request": "把第 4 行删掉。", "steps": ["right-click on 4: a menu opened", "click on Delete Rows: row 4 is gone"]}} -> {{"left": "", "extra": ""}}

Answer in JSON.
{done} ->"""

SHOWS = """Somebody asked an assistant at the computer: "{request}"
The assistant did this: {did}
The first picture is the screen before the last action, the second is the screen after it{third}.
Look at the second screen{part}. Is the last thing that was asked for done there?
- "last": the last thing that was asked for, in a few words
- "after": what the screen after the last action shows about it, in one short sentence
- "state": "done" if that thing has happened, or if it is something that leaves no mark on a screen, such as copying; "not done" if the screen shows that it hasn't happened, for example a menu that should be open isn't there, or a box that should be ticked is empty; "cannot be seen" if something else covers it, such as the window of another program
Answer with JSON."""

SPEAK = """Write this sentence the way it is said aloud, word for word: {request}

It may only have letters, spaces, apostrophes, hyphens and the marks , . ? ! in it. There are no digits, no quotation marks and no other signs in it. Examples:
Open clip_2.mp4. -> Open clip two dot m p four.
Set it to 1.5 lines and 20% grey. -> Set it to one point five lines and twenty percent grey.
Type "2021" in B3. -> Type twenty twenty-one in B three.
Go to yamaha.com and press Ctrl+S. -> Go to yamaha dot com and press control S.
Open the folder 555 and add 12 rows. -> Open the folder five five five and add twelve rows.
Type 'ls -a ~/tmp | sort'. -> Type l s dash a tilde slash t m p pipe sort.
Change the time to 9:30 AM and the format to 16:9. -> Change the time to nine thirty A M and the format to sixteen by nine.

Answer in JSON with "spoken"."""

SPEAK_CHINESE = """把这句话写成念出来的样子，一个词也不能换：{request}

里面只能有汉字、字母、空格和 ，。？！、这几个标点，不能有数字、引号和别的符号。例如：
打开 clip_2.mp4。 -> 打开 clip 二点 mp 四。
行距改成 1.5，灰度 20%。 -> 行距改成一点五，灰度百分之二十。
在 B3 输入“2021”。 -> 在 B 三输入二零二一。
打开名为 v555 的文件夹，加 12 行。 -> 打开名为 v 五五五的文件夹，加十二行。
做一个 3D 图表，打开 yamaha.com，按 Ctrl+S。 -> 做一个三 D 图表，打开 yamaha 点 com，按 Control S。
输入 ls -a ~/tmp | sort。 -> 输入 ls 杠 a 波浪号斜杠 tmp 竖线 sort。
时间改成 9:30，比例改成 16:9。 -> 时间改成九点三十，比例改成十六比九。

用 JSON 回答，字段是 "spoken"。"""

STYLES = {
    "en": {
        "what": 'They say what to do, for example "Open the File menu." or "Type blue shoes in the search box and press Enter."',
        "why": 'They say what they want to get, not what to click, for example "Save this as a PDF.", "Make the title bold." or "Show me the pictures from last week."',
    },
    "zh": {
        "what": "他直接说要做什么操作，例如“打开文件菜单”“在搜索框里输入 blue shoes，然后按回车”。",
        "why": "他说的是想要什么结果，不说点哪里，例如“存成 PDF”“把标题加粗”“我想看上周的照片”。",
    },
}
MANNERS = {
    "en": ("Say it as a plain command.",) * 5 + ('Start with "Can you" or "Could you".', 'Start with "Now" or "Okay".', 'Start with "I want" or "I need".', 'Put "please" in it.', "Say it casually, the way you would to a friend."),
    "zh": ("直接说，不加开头。",) * 5 + ("用“帮我”开头。", "说成一句问话，例如用“能不能”“可以……吗”。", "用“然后”“现在”或者“好”接着上一件事说。", "语气随便一点，可以带上“一下”“吧”。", "用“我想”或者“我要”开头。"),
}
WORDS = {
    "en": {"one": "this action", "all": "all {count} actions", "typed": "The text that was typed has to be in the sentence, letter for letter. "},
    "zh": {"one": "这个操作", "all": "这 {count} 个操作", "typed": "打进去的字必须原样出现在这句话里，一个字母都不能改。"},
}
FIRST = {"en": (0, 5, 7, 8, 9), "zh": (0, 5, 6, 8, 9)}
CLICKS = {("left", 1): "click", ("left", 2): "double-click", ("left", 3): "triple-click", ("right", 1): "right-click", ("middle", 1): "click with the middle button on"}


VERBS = {("left", 1): "click", ("left", 2): "double-click", ("left", 3): "triple-click", ("right", 1): "right-click", ("middle", 1): "click with the middle button"}
TEXT, NOTE, YES = {"type": "string", "maxLength": 300}, {"type": "string", "maxLength": 160}, {"type": "boolean"}
BOX = {"type": "array", "minItems": 4, "maxItems": 4, "items": {"type": "integer", "minimum": 0, "maximum": 1000}}


def shape(**fields: dict) -> dict:
    return {"type": "object", "required": [*fields], "additionalProperties": False, "properties": fields}


GIVES_AWAY = re.compile(
    r"\bred (ring|circle|arrow)\b|\bthe (ring|arrow)\b|\bpictures? \d|\bclose-up\b|\bcoordinates?\b|\b(top|upper|bottom|lower)[- ](left|right)\b|\b(top|bottom|left|right)(-hand)? (corner|side|edge|panel|pane|sidebar|bar|menu|column)\b"
    r"|红圈|圆圈|箭头|放大图|坐标|图 ?\d|[左右][上下]角|[左右]边|[左右]侧|[上下]方|顶部|底部|最[上下左右]", re.I)


def changed(before: Image.Image, after: Image.Image, places: list) -> tuple[float, bool]:
    """The share of the screen that is different, and whether anything is different away from the places."""
    if before.size != after.size:
        return 1.0, True
    differs = np.abs(np.asarray(before, np.int16) - np.asarray(after, np.int16)).max(axis=2) > 16
    share = float(differs.mean())
    for x, y in places:
        column, row = round(x * before.width), round(y * before.height)
        differs[max(0, row - AROUND) : row + AROUND, max(0, column - AROUND) : column + AROUND] = False
    return round(share, 4), int(differs.sum()) >= VISIBLE


POINTS = re.compile(r"[那这]([个张条份篇段行列页]|一)|刚才|\b(that|those|the one)\b", re.I)
AGREED = re.compile("(ok|okay|yes|good|great|好|的|行|嗯|对)+")
UNSPOKEN = re.compile(rf"[^{HAN}{LATIN}\s,.!?;:，。！？；：、…—–\"'“”‘’《》「」()（）-]|(?<![{LATIN}])-|-(?![{LATIN}])|\w:\w")
SPELLED = re.compile(r"(\b[a-z]\b[ ,]*){6}", re.I)
NAMES = re.compile("(名为|名叫|叫|叫做|名字是|名称是|命名为|编号|代号|房间|账号|密码|文件夹|文件|电话|邮编|型号|订单|航班)$")
AMOUNT, UNIT = re.compile("(第|数量|金额|价格|改成|改为|设成|设为|调到|调成|等于|大于|小于)$"), re.compile("[个行列页张份条次倍人天年月日号点分秒元块度%名位]|小时|像素|公里|米")
NUMBERS = {word: value for value, word in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split())}
NUMBERS |= {word: 10 * value for value, word in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
NUMBERS |= {re.sub("ty$", "tie", word) + "th": value for word, value in NUMBERS.items() if value > 3}
NUMBERS |= {"first": 1, "second": 2, "third": 3, "thirds": 3, "fifth": 5, "eighth": 8, "ninth": 9, "twelfth": 12, "两": 2} | {digit: value for value, digit in enumerate("零一二三四五六七八九")}
SCALES = {"hundred": 100, "thousand": 1000, "十": 10, "百": 100, "千": 1000}
WRITTEN = {
    "dot": ".", "point": ".", "points": ".", "pt": ".", "点": ".", "underscore": "_", "slash": "/", "backslash": "\\", "tilde": "~", "pipe": "|", "plus": "+", "加": "+", "equals": "=", "percent": "%", "@": "at", "control": "ctrl",
    "negative": "minus", "负": "minus", "megabytes": "mb", "megabyte": "mb", "ounces": "oz", "ounce": "oz", "pixels": "px", "pixel": "px",
    **{f"{size}met{end}{many}": sign for size, sign in (("centi", "cm"), ("milli", "mm")) for end in ("er", "re") for many in ("", "s")},
} | dict.fromkeys(["dash", "hyphen", "杠", "and", "&", "和", "与", "dollars", "dollar", "$", "o'clock", "space", "colon", *"，。？！、,?!'\"“”‘’()（）[]【】<>《》:：;；—#…"], "")
SIGNS_IN_CHINESE = {"空格": "", "冒号": "", "反斜杠": "\\", "斜杠": "/", "下划线": "_", "波浪号": "~", "竖线": "|", "等于": "=", "百分号": "%", "美元": "", "厘米": "cm", "毫米": "mm", "像素": "px"}
NAMED = {
    "Enter": re.compile(r"\b(press|hit|tap)\w* (the )?(enter|return)\b|回车", re.I),
    "a right-click": re.compile(r"\bright[- ]click|右键点|右键单击|右击", re.I),
    "a double-click": re.compile(r"\bdouble[- ]click|双击", re.I),
    "dragging": re.compile(r"\bdrag(ging)?\b|拖", re.I),
    "scrolling": re.compile(r"\bscroll(ing)?\b(?! ?bar)|滚动(?!条)|往下翻|往上翻", re.I),
}
PAGING = {"pageup", "pagedown", "home", "end", "up", "down", "space"}
PASTES = re.compile(r"\bpast(e|ing)\b|贴|ctrl ?\+ ?v", re.I)


def looked(step: dict, system: str, folder: Path, service: "Service") -> dict | None:
    """What an action was aimed at and what it did, seen without knowing any request."""
    before, after, action = opened(folder, step["image"]), opened(folder, step["after"]), step["actions"][0]
    places = [action[key] for key in ("at", "from", "to") if action.get(key)]
    content = ["The screen before it:", ringed(before, places, min(1280, before.width), 16) if places else scaled(before, 1280)]
    if places:
        content += ["The same place up close:", ringed(*near(before, places), 672, 24)]
    content += ["The screen after it:", scaled(after, 1280)]
    if places and after.size == before.size:
        content += ["The same place up close after it:", scaled(near(after, places)[0], 672)]
    text = LOOK.format(computer=COMPUTER["en"][system], action=described(action, system))
    answer, (share, elsewhere) = service(packed([*content, text]), shape(text=NOTE, thing=NOTE, effect=NOTE, sure=YES), 0), changed(before, after, places)
    if not answer:
        return None
    ahead = expected(before, places, action, system, service) if action["kind"] in ("click", "drag") else None
    sure = answer["sure"] and (elsewhere or not places or bool(answer["text"])) and (not ahead or agree(answer, ahead, action, system, service))
    return answer | {"changed": share, "sure": sure, "ahead": ahead}


def expected(before: Image.Image, places: list, action: dict, system: str, service: "Service") -> dict:
    """The same place again for somebody who doesn't know what happened: what is there, and what the action will do."""
    if len(places) == 1:
        (x, y), wide = places[0], round(before.width / 6)
        high = round(wide * 9 / 16)
        left, top = min(max(0, round(x * before.width) - wide // 2), before.width - wide), min(max(0, round(y * before.height) - high // 2), before.height - high)
        close = ringed(before.crop((left, top, left + wide, top + high)), [((x * before.width - left) / wide, (y * before.height - top) / high)], 960, 96)
    else:
        close = ringed(*near(before, places), 960, 34)
    text = AHEAD.format(computer=COMPUTER["en"][system], action=described(action, system))
    return service(packed([ringed(before, places, min(1280, before.width), 16), close, text]), shape(inside=NOTE, thing=NOTE, now=NOTE, will=NOTE), 0) or {}


def agree(look: dict, ahead: dict, action: dict, system: str, service: "Service") -> bool:
    if not ahead:
        return False
    one, other = look["thing"] + (f" {json.dumps(look['text'], ensure_ascii=False)}" if look["text"] else ""), f"{ahead['thing']} ({ahead['inside']})"
    text = AGREE.format(action=described(action, system), one=one, effect=look["effect"], other=other, now=ahead["now"] or "nothing special", will=ahead["will"])
    found = service(packed([text]), shape(thing=YES, use=YES), 0)
    return bool(found and found["thing"] and found["use"])


def steps_of(task: dict) -> list[dict]:
    """The steps that do something and have a screen after them."""
    steps = []
    for step in task["steps"]:
        if step["actions"] and step["actions"][0]["kind"] == "finish" or not step["after"]:
            break
        steps.append(step)
    return steps


def aimed(step: dict, system: str) -> str:
    """The action in words, with the name of the thing that `looked` found."""
    look = step["look"]
    return described(step["actions"][0], system).replace("the thing in the red ring", look["thing"] + (f" {json.dumps(look['text'], ensure_ascii=False)}" if look["text"] else ""))


def can_ask(step: dict, reason: str | None) -> bool:
    if reason:
        return False
    text = step["actions"][0].get("text")
    return text is None or bool(plain(text)) and len(text) <= DICTATED and text.isprintable() and len(re.findall(r"[^\w\s,.?!'，。？！、]", text)) <= SIGNS


def cut(name: str, fine: list[bool], seed: int) -> list[dict]:
    """The parts in order: the first step, the step after the last one, and how the user asks for it, or None.

    `fine` says for each step whether the user can ask for it.
    """
    rng, parts, at = random.Random(f"{seed}/parts/{name}"), [], 0
    while at < len(fine):
        end, style = min(at + rng.choice(LENGTHS), len(fine)), rng.choice(("what", "why"))
        if fine[at]:
            end = next((index for index in range(at, end) if not fine[index]), end)
            parts.append({"first": at, "end": end, "style": style})
        elif parts and not parts[-1]["style"]:
            end = parts[-1]["end"] = at + 1
        else:
            end = at + 1
            parts.append({"first": at, "end": end, "style": None})
        at = end
    return parts


def opened(folder: Path, name: str) -> Image.Image:
    with Image.open(folder / "screens" / f"{Path(name).stem}.webp") as image:
        return image.convert("RGB")


def scaled(image: Image.Image, width: int) -> Image.Image:
    width = min(width, image.width)
    return image.resize((width, round(image.height * width / image.width)), Image.LANCZOS)


def ringed(image: Image.Image, places: list, width: int, radius: int) -> Image.Image:
    """The ring lets the text under it show through."""
    drawn = marked(image, places, width, radius)
    return Image.blend(image.resize(drawn.size, Image.LANCZOS), drawn, 0.6)


def seen(folder: Path, steps: list[dict], system: str) -> list[str | Image.Image]:
    """Every action with the screen before it, and the screen after the last one."""
    found = []
    for number, step in enumerate(steps, 1):
        whole, action = opened(folder, step["image"]), step["actions"][0]
        places = [action[key] for key in ("at", "from", "to") if action.get(key)]
        found.append(f"Action {number}: {aimed(step, system)}. Afterwards: {step['look']['effect']} The screen before it, with a red ring at that place:" if places else f"Action {number}: {aimed(step, system)}. Afterwards: {step['look']['effect']} The screen before it:")
        if not places:
            found.append(scaled(whole, 1280))
        elif len(steps) <= 3:
            found += [ringed(whole, places, min(1280, whole.width), 16), "The same place up close:", ringed(*near(whole, places), 672, 24)]
        else:
            full, close = ringed(whole, places, min(1024, whole.width), 16), ringed(*near(whole, places), 512, 24)
            panel = Image.new("RGB", (full.width + 16 + close.width, max(full.height, close.height)), "white")
            panel.paste(full, (0, 0))
            panel.paste(close, (full.width + 16, 0))
            found += [panel, "On the right is the same place up close."]
    return [*found, "The screen after the last action:", scaled(opened(folder, steps[-1]["after"]), 1280)]


def described(action: dict, system: str) -> str:
    match action["kind"]:
        case "click":
            return CLICKS.get((action["button"], action["count"]), "click") + " the thing in the red ring"
        case "drag":
            return "drag from the red ring to the tip of the red arrow"
        case "move":
            return "move the mouse pointer onto the thing in the red ring, without clicking"
        case "scroll":
            return "scroll " + (("right" if action["dx"] > 0 else "left") if action["dx"] else ("down" if action["dy"] > 0 else "up"))
        case "keys":
            return f"press {press(action['keys'], system)}"
        case "type":
            return f"type {json.dumps(action['text'], ensure_ascii=False)}"
    raise ValueError(f"not an action: {action['kind']}")


def told(steps: list[dict], system: str) -> str:
    """What the user did alone, as far as it can be said without the screens."""
    words = {"click": "clicked something", "drag": "dragged something", "move": "moved the mouse", "wait": "waited"}
    actions = [step["actions"][0] if step["actions"] else {"kind": "wait"} for step in steps]
    return ", ".join(words.get(action["kind"]) or described(action, system) for action in actions)


def scene(system: str, steps: list[dict], earlier: list[dict]) -> str:
    """What happened before a part. The user did the parts without a request."""
    lines = [
        f"{number}. The person said: {part['request']} The assistant did it: {'; '.join(part['did'])}" if part.get("asked")
        else f"{number}. The person used the computer without the assistant: {told(steps[part['first'] : part['end']], system)}"
        for number, part in enumerate(earlier, 1)
    ]
    return SCENE.format(earlier="\n".join(["This had happened before:", *lines[-8:]]) if lines else "The person had just started.")


def order(steps: list[dict], lang: str, style: str, manner: int) -> str:
    words, count = WORDS[lang], len(steps)
    return (WRITE if lang == "en" else WRITE_CHINESE).format(
        style=STYLES[lang][style], all=words["one"] if count == 1 else words["all"].format(count=count), manner=MANNERS[lang][manner],
        typed=words["typed"] if any(step["actions"][0]["kind"] == "type" for step in steps) else "",
    )


def plain(text: str) -> str:
    return "".join(letter for letter in text.casefold() if letter.isalnum())


def names(action: dict) -> set[str]:
    """What people who name the kind of an action may call this one."""
    match action["kind"]:
        case "click":
            return {"a right-click"} if action["button"] == "right" else {"a double-click"} if action["count"] == 2 else set()
        case "drag":
            return {"dragging", "scrolling"}
        case "scroll":
            return {"scrolling"}
        case "keys":
            return ({"Enter"} if "enter" in action["keys"] else set()) | ({"scrolling"} if PAGING & {*action["keys"]} else set())
    return set()


def fault(answer: dict, steps: list[dict], lang: str, earlier: list[str]) -> str | None:
    """What is wrong with a request, as far as a program can see it."""
    request, typed = answer["request"], [step["actions"][0]["text"] for step in steps if step["actions"][0]["kind"] == "type"]
    if any(plain(text) not in plain(request) for text in typed):
        return "typed text is missing"
    done = set().union(*(names(step["actions"][0]) for step in steps))
    if found := next((what for what, said in NAMED.items() if what not in done and said.search(re.sub(r"[\"“'‘].*?[\"”'’]", "", request))), None):
        return f"asks for {found}, which was not done"
    if any(step["actions"][0].get("keys", ())[1:] == ["v"] for step in steps) and not PASTES.search(request):
        return "says nothing about pasting"
    if found := GIVES_AWAY.search(request) or re.search(r"[\w.+-]+@[\w-]+|帮我.?帮", request):
        return f"says {found[0]}"
    if found := set(re.findall(r"[<>|\\~^=*#{}\[\]→]", request)) - set("".join(typed)):
        return f"says {found.pop()}"
    if len(plain(request)) < 3 or AGREED.fullmatch(plain(request)):
        return "says nothing"
    if plain(request) in map(plain, earlier):
        return "asked before"
    if set(re.findall(r"\d+", request)) - set(re.findall(r"\d+", " ".join([*typed, *answer["did"]]))):
        return "a number from nowhere"
    if (lang == "zh") != bool(re.search(r"[一-鿿]", re.sub(r"[\"“'‘].*?[\"”'’]", "", request))):
        return "the wrong language"
    return None


def can_say(text: str, lang: str) -> bool:
    """Whether all words are written out. A digit or a sign could be read in several ways."""
    try:
        return len(parse(text, lang).words) <= LONGEST[lang] and not UNSPOKEN.search(text)
    except RequestError:
        return False


def in_chinese(number: str, name: bool = False) -> str:
    """A number that is a name, or that nobody would round, is said digit by digit."""
    whole, _, rest = number.partition(".")
    digits, places = "零一二三四五六七八九", ("", "十", "百", "千")
    if name or len(whole) > 4 or whole[:2] in ("19", "20") and len(whole) == 4 or whole[0] == "0" and len(whole) > 1:
        said = "".join(digits[int(digit)] for digit in whole)
    else:
        said = "".join(digits[int(digit)] + (places[len(whole) - 1 - at] if digit != "0" else "") for at, digit in enumerate(whole))
        said = re.sub("零+", "零", said).rstrip("零") or "零"
        said = said.removeprefix("一") if said.startswith("一十") else said
    return said + ("点" + "".join(digits[int(digit)] for digit in rest) if rest else "")


def is_name(found: re.Match) -> bool:
    """Whether a number in a Chinese sentence is a name or a code, such as the folder 555, and no amount."""
    before, number, after = found.string[: found.start()].rstrip(" “\"'‘"), found[2], found.string[found.end() :].lstrip(" ”\"'’")
    if NAMES.search(before):
        return True
    return len(number) >= 3 and number.isdigit() and number[-1] != "0" and not AMOUNT.search(before) and not UNIT.match(after)


def covers(box: list[int], place: list[float], beside: tuple[float, float]) -> bool:
    """Whether a place is inside a box that is given in thousandths, or right beside it."""
    (left, top, right, bottom), (x, y), (wide, high) = (edge / 1000 for edge in box), place, beside
    return (right - left) * (bottom - top) <= LARGEST and left - wide <= x <= right + wide and top - high <= y <= bottom + high


def bare(text: str, lang: str) -> str:
    """The letters, digits and signs of a request or of its spoken form, so that the two can be compared."""
    text = "".join(letter for letter in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(letter))
    for said, sign in SIGNS_IN_CHINESE.items():
        text = text.replace(said, sign)
    for found, want in (
        (r"百分之([零一二三四五六七八九十百点\d.]+)", r"\1%"), (r"(?<![\w.])[-−–](?=[\d零一二三四五六七八九十])", " minus "), (r"[-−–]", " "), (r"(?<![a-z])(ctrl|control|alt|shift|cmd|command|win)\s*(?:\+|plus|加)", r"\1 "),
        (r"(\d)(?:st|nd|rd|th)s?\b", r"\1"), (r"\b([ap])\.m\b", r"\1m"), (r"\ba (?=hundred|thousand)", "one "), (r"(?<=\d),(?=\d{3}\b)", ""), (r"(?<=\d):00(?!\d)", " 点 " if lang == "zh" else ""), (r"(?<=\d):(?=\d)", " 点 " if lang == "zh" else " "), (r"(?<![\w)])\.|\.(?!\w)", " "),
    ):
        text = re.sub(found, want, text)
    out, number, last, room = "", None, 0, 0
    for word in [*re.findall(r"o'clock|[a-z]+|\d|\S", text), ""]:
        value = NUMBERS.get(word)
        if word in SCALES:
            number, last, room = (number or 1) + (last or 1) * (SCALES[word] - 1), (last or 1) * SCALES[word], SCALES[word]
            continue
        if number is not None and room and (word == "and" or value == 0):
            continue
        if number is not None and (value is None or value >= room):
            out, number, last, room = out + str(number), None, 0, 0
        if value is None:
            out += WRITTEN.get(word, word)
        else:
            number, last, room = (number or 0) + value, value, 10 if value >= 20 else 0
    return re.sub(r"(?<=\d)(?:x|×|by|比)(?=\d)", "." if lang == "zh" else "", out)


def aloud(request: str, lang: str, service: "Service") -> str | None:
    """The request in the words that are spoken, without digits and signs."""
    if lang == "zh":
        request = re.sub(r"(\d+(?:\.\d+)?)%", r"百分之\1", request)
        request = re.sub(r"\$(\d+(?:\.\d+)?)", r"\1美元", request)
        request = re.sub(r"(?<![\w.])[-−–](?=\d)", "负", request)
        request = re.sub(r"(?<![\w.:])([A-Z]{0,2})(\d+(?:\.\d+)?)(?!\w*\d|\.\w|:\d)", lambda found: f"{found[1]} {in_chinese(found[2], is_name(found))} ".strip(), request, flags=re.ASCII)
    if can_say(request, lang):
        return request
    text = (SPEAK if lang == "en" else SPEAK_CHINESE).format(request=request)
    for attempt in range(TRIES):
        answer = service(packed([text]), shape(spoken=TEXT), 0.7 if attempt else 0)
        if answer and can_say(answer["spoken"], lang) and bare(answer["spoken"], lang) == bare(request, lang) and not SPELLED.search(answer["spoken"]):
            return answer["spoken"]
    return None


class Service:
    """An open model behind the chat interface of vLLM."""

    def __init__(self, address: str, model: str, priority: int, at_once: int):
        self.address, self.model, self.priority, self.at_once = address, model, priority, at_once
        self.free = Semaphore(at_once)

    def __call__(self, content: list[dict], form: dict, temperature: float) -> dict | None:
        body = {
            "model": self.model, "messages": [{"role": "user", "content": content}], "temperature": temperature, "top_p": 0.9, "max_tokens": 500,
            "priority": self.priority, "chat_template_kwargs": {"enable_thinking": False}, "response_format": {"type": "json_schema", "json_schema": {"name": "answer", "schema": form}},
        }
        asked = urllib.request.Request(f"{self.address}/v1/chat/completions", json.dumps(body).encode(), {"Content-Type": "application/json"})
        with self.free, urllib.request.urlopen(asked, timeout=3600) as answer:
            written = json.load(answer)["choices"][0]["message"]["content"]
        try:
            return json.loads(written)
        except ValueError:
            return None


def packed(content: list[str | Image.Image]) -> list[dict]:
    parts = []
    for part in content:
        if isinstance(part, str):
            parts.append({"type": "text", "text": part})
        else:
            data = io.BytesIO()
            part.save(data, "JPEG", quality=95)
            parts.append({"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(data.getvalue()).decode()}})
    return parts


def ask(task: dict, reasons: list[str | None], count: int, folder: Path, service: Service, seed: int) -> list[dict]:
    """The parts of the first `count` steps with their requests. The user does those alone that get no good request.

    In some recordings the clicks are written down at a wrong place. If the looks disagree about most of them, nothing is asked for.
    """
    steps, lang, rows = steps_of(task)[:count], language(task["id"]), []
    fine = [can_ask(step, reason) for step, reason in zip(steps, reasons)]
    with ThreadPoolExecutor(len(steps)) as pool:
        looks = pool.map(lambda step, can: looked(step, task["system"], folder, service) if can else None, steps, fine)
        steps = [step | {"look": look} for step, look in zip(steps, looks)]
    aims = [step["look"]["sure"] for step in steps if step["look"] and step["look"]["ahead"] is not None]
    shifted = 2 * sum(aims) < len(aims)
    for number, part in enumerate(cut(task["id"], [bool(step["look"] and step["look"]["sure"]) and not shifted for step in steps], seed)):
        looks = [step["look"] or {} for step in steps[part["first"] : part["end"]]]
        row = {"id": task["id"], "part": number, "lang": lang, **part, "changed": [look.get("changed") for look in looks], "looks": looks}
        rows.append(row)
        if not part["style"]:
            continue
        rng = random.Random(f"request/{task['id']}/{number}")
        row |= Part(task["system"], steps, row, folder, service).ordinary(rows[:-1], rng)
    return rows


def ask_behind(task: dict, reasons: list[str | None], marks: dict[int, str], count: int, folder: Path, service: Service, seed: int) -> list[dict]:
    """A part for every way into a wrong place and out of it, with a request for the one to three steps right behind it.

    `marks` are those of `turned`. The user does alone what lies between two parts.
    """
    steps, lang, rows, at = steps_of(task)[:count], language(task["id"]), [], 0
    fine = [can_ask(step, reason) and number not in marks for number, (step, reason) in enumerate(zip(steps, reasons))]
    for first in range(len(steps)):
        if first < at or marks.get(first) != "wrong":
            continue
        right = next((number for number in range(first, len(steps)) if marks.get(number) not in ("wrong", "back")), len(steps))
        sure, last = right, right if any(reasons[first:right]) else min(right + GOES_ON, len(steps))
        while sure < last and fine[sure] and (look := looked(steps[sure], task["system"], folder, service)) and look["sure"]:
            steps[sure] = steps[sure] | {"look": look}
            sure += 1
        if rows and at < first:
            rows.append({"id": task["id"], "part": len(rows), "lang": lang, "first": at, "end": first, "style": None})
        at, rng = right, random.Random(f"{seed}/behind/{task['id']}/{first}")
        row = {"id": task["id"], "part": len(rows), "lang": lang, "style": rng.choice(("what", "why")), "asked": False, "faults": [] if sure > right else ["no step to ask for"]}
        for end in rng.sample(range(right + 1, sure + 1), sure - right):
            found = Part(task["system"], steps, row | {"first": right, "end": end}, folder, service).ordinary(rows, rng)
            row |= found | {"faults": row["faults"] + found["faults"]}
            if row["asked"]:
                at = end
                row["changed"] = [changed(opened(folder, step["image"]), opened(folder, step["after"]), [])[0] for step in steps[first:end]]
                break
        rows.append(row | {"first": first, "end": at, "wrong": [number - first for number in range(first, right) if marks[number] == "wrong"]})
    return rows


class Part:
    """The questions about one part. They all start with the same pictures, so the service has to read them only once."""

    def __init__(self, system: str, steps: list[dict], row: dict, folder: Path, service: Service):
        self.system, self.steps, self.row, self.folder, self.service = system, steps, row, folder, service
        self.mine, self.lang = steps[row["first"] : row["end"]], row["lang"]
        self.shown = packed([SHOWN.format(computer=COMPUTER["en"][system]), *seen(folder, self.mine, system)])

    def question(self, earlier: list[dict], text: str, form: dict, temperature: float = 0) -> dict | None:
        return self.service([*self.shown, *packed([scene(self.system, self.steps, earlier) + text])], form, temperature)

    def trouble(self, answer: dict, earlier: list[dict]) -> str | None:
        talk = [row["request"] for row in earlier if row.get("asked")]
        if wrong := fault(answer, self.mine, self.lang, talk):
            return wrong
        if found := POINTS.search(answer["request"]):
            return f"points to something: {found[0]}"
        if wrong := self.astray([*talk, answer["request"]], answer["did"]):
            return wrong
        each = {"type": "array", "minItems": len(self.mine), "maxItems": len(self.mine)}
        found = self.question(earlier, CHECK.format(request=answer["request"]), shape(**{"aimed at": each | {"items": NOTE}}, role=each | {"items": {"enum": ["asked for", "needed for it", "not asked for"]}}, wrong=NOTE, fits=YES))
        if not found or not found["fits"] or "not asked for" in found["role"]:
            return f"does not fit: {found and found['wrong']}"
        return self.uneven(answer["request"]) or self.unseen(answer["request"])

    def uneven(self, request: str) -> str | None:
        """What a request asks for that was not done, or what was done without being asked for."""
        steps = [f"{aimed(step, self.system)}: {step['look']['effect']}" for step in self.mine]
        done = json.dumps({"request": request, "steps": steps}, ensure_ascii=False)
        found = self.service(packed([ENDED.format(done=done)]), shape(left=NOTE, extra=NOTE), 0)
        return None if found and not found["left"] and not found["extra"] else f"not the same: {found and (found['left'] or found['extra'])}"

    def unseen(self, request: str) -> str | None:
        """Why the last screen doesn't show that the request was carried out."""
        step = self.mine[-1]
        action, before, after = step["actions"][0], opened(self.folder, step["image"]), opened(self.folder, step["after"])
        places = [action[key] for key in ("at", "from", "to") if action.get(key)]
        close, third, part = ([near(after, places)[0]], ", and the third is a part of the second, around the place of that action", " and the part of it") if places else ([], "", "")
        did = "; ".join(described(step["actions"][0], self.system).replace("the thing in the red ring", "on something") for step in self.mine)
        text = SHOWS.format(request=request, did=did, third=third, part=part)
        found = self.service(packed([scaled(before, 1280), scaled(after, 1280), *close, text]), shape(last=NOTE, after=NOTE, state={"enum": ["done", "cannot be seen", "not done"]}), 0)
        return None if found and found["state"] == "done" else f"not seen: {found and found['after']}"

    def astray(self, talk: list[str], did: list[str], by_name: bool = False) -> str | None:
        """Whether somebody who only knows the words and the screen would use another thing than the recording.

        For a request with several steps, the words are those of each step. `by_name` asks for the same text on it, too.
        """
        for step, what in zip(self.mine, did):
            action = step["actions"][0]
            if action["kind"] not in ("click", "drag"):
                continue
            verb = "start to drag" if action["kind"] == "drag" else VERBS.get((action["button"], action["count"]), "click")
            if len(self.mine) == 1:
                text = WHERE.format(computer=COMPUTER["en"][self.system], talk="\n".join(f"- {sentence}" for sentence in talk), verb=verb)
            else:
                text = STEP.format(computer=COMPUTER["en"][self.system], what=what, verb=verb)
            found = self.service(packed([opened(self.folder, step["image"]), text]), shape(thing=NOTE, box=BOX), 0)
            named = found and plain(step["look"]["text"]) and plain(step["look"]["text"]) in plain(found["thing"])
            if not found or not covers(found["box"], action.get("at") or action["from"], BESIDE[bool(named)]) or by_name and not named:
                return f"leads to something else: {found and found['thing']}"
        return None

    def ordinary(self, earlier: list[dict], rng: random.Random) -> dict:
        """A request that says everything itself."""
        first = not any(row.get("asked") for row in earlier)
        text, found = order(self.mine, self.lang, self.row["style"], rng.choice(FIRST[self.lang] if first else range(len(MANNERS[self.lang])))), {"asked": False, "faults": []}
        each = {"type": "array", "minItems": len(self.mine), "maxItems": len(self.mine), "items": NOTE}
        for attempt in range(TRIES):
            answer = self.question(earlier, text, shape(did=each, sensible=YES, request=TEXT, private=NOTE), 0.7 if attempt else 0)
            wrong = "no answer" if not answer else "not sensible" if not answer["sensible"] else "a private detail" if answer["private"] else self.trouble(answer, earlier)
            found |= answer or {}
            if not wrong:
                found["spoken"] = aloud(answer["request"], self.lang, self.service)
                wrong = None if found["spoken"] else "can't be said"
            if not wrong:
                return found | {"asked": True}
            found["faults"].append(wrong)
        return found


def language(name: str) -> str:
    return "zh" if int(rank(f"language/{name}", 56), 16) % 2 else "en"


def write(root: Path, folder: Path, wanted: Path, out: Path, service: Service, count: int, seed: int, turns: Path | None = None) -> Counter:
    """Adds the parts of the wanted tasks to `out`, for the first `count` steps of each. Goes on where it stopped. `turns` is the table that `turned` reads."""
    known, counts, names = {row["id"] for row in listed(out)} if out.exists() else set(), Counter(), {row["id"] for row in listed(wanted)}
    marks = turned(turns)
    there = {row["name"] for row in listed(folder / "screens.jsonl") if row["size"]}
    with ThreadPoolExecutor(service.at_once) as pool, open(out, "a", encoding="utf-8") as sink:
        waiting = []
        for task, reasons in rules.kept("agentnet", root):
            pictures = {name for step in steps_of(task)[:count] for name in (step["image"], step["after"])}
            if task["id"] not in names or task["id"] in known:
                continue
            if pictures and pictures <= there:
                waiting.append(pool.submit(ask_behind, task, reasons, marks[task["id"]], count, folder, service, seed) if turns else pool.submit(ask, task, reasons, count, folder, service, seed))
            else:
                counts["a picture is missing" if pictures else "no steps"] += 1
        for done in as_completed(waiting):
            rows = done.result()
            sink.write("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows))
            sink.flush()
            counts["tasks"] += 1
            for row in rows:
                counts["alone" if not row["style"] else "asked" if row["asked"] else f"given up: {row['faults'][-1].partition(':')[0]}"] += 1
    return counts
