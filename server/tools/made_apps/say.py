"""Lets one model put tasks into spoken words, and keeps a request only if another model, which sees nothing but the screen and the request, names the same changes.

Both models get the text on the screen. The changes are statements such as 'The invoice 2041 for "Harbour Cafe" has the status "Paid".', and the
second model has to find the right ones among up to twenty of the same application.
"""

import random
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from voices.compare import numbers
from voices.request import RequestError, parse

from .design import ASK, LANGUAGES, fill
from .model import Model, Unfinished

TRIES = 4
# How often somebody speaks another language than the screen has. Two of three of them speak Chinese in front of an English screen.
OTHER_LANGUAGE = {"en": 0.34, "zh": 0.33}
LONGEST = 60
SCREEN = 1800
# Of 200 requests that were read one by one, 19 were not good. 16 of them are among the 40% that this leaves out.
MARKED, DOUBTFUL = 4, 0.12
CJK = re.compile(r"[\u3400-\u9fff]")
Row = dict[str, Any]


class Bad(ValueError):
    pass


def flat(text: str) -> str:
    return " ".join(re.sub(r"[^\w\u3400-\u9fff]+", " ", text.casefold()).split())


def language(row: Row, screen: str) -> str:
    """Mostly the language of the screen. What is typed has to be said as it is, so it can't be Chinese when the user speaks English."""
    other = "zh" if screen == "en" else "en"
    typed = any(CJK.search(text) for text in row["typed"])
    return other if random.Random(f"language/{row['id']}").random() < OTHER_LANGUAGE[screen] and not (typed and other == "en") else screen


def strange(said: str, row: Row, lang: str) -> list[str]:
    """Numbers that nobody has mentioned, and in Chinese also English words that are not a name on the screen."""
    names = " ".join([row["screen"], *row["typed"], *re.findall(r'"([^"]*)"', " ".join(row["asked"]))]).casefold()
    digits = re.sub(r"(?<=\d)[^\w\s]+(?=\d)", "", " ".join([names, *row["asked"]]))
    return [n for n in numbers(said, lang) if len(n) > 1 and n not in digits] + [word for word in re.findall(r"[a-z]{2,}", said.casefold()) if lang == "zh" and word not in names]


def written(row: Row, design: Row, lang: str, writer: Model, seed: int, tries: list[str], later: int) -> str:
    rng = random.Random(f"{row['id']}/{seed}")
    typed = [text for text in row["typed"] if text and not re.search(r"\d", text)]
    rules = [*([ASK["rules"][f"order_{lang}"]] if len(row["asked"]) > 1 else []), *([fill(ASK["rules"][f"exact_{lang}"], words=" / ".join(typed))] if typed else []), *([ASK["rules"][f"other_{lang}"]] if lang != design["language"] else []),
             *([fill(ASK["rules"][f"again_{lang}"], why="; ".join(tries[-2:]))] if tries else [])]
    ask = fill(ASK["ask"][lang], what=design["purpose"], screen=row["screen"][:SCREEN], asked="\n".join(f"- {line}" for line in row["asked"]), style=rng.choice(ASK["styles"][lang]), rules="".join("\n" + rule for rule in rules))
    schema = {"type": "object", "properties": {"request": {"type": "string", "minLength": 4, "maxLength": 400}}, "required": ["request"], "additionalProperties": False}
    said = " ".join(writer.ask(ask, system=ASK["say"][lang], schema=schema, temperature=0.8, seed=rng.randrange(2**31), tokens=400, later=later)["request"].split())
    if re.search(r"\d", said):
        raise Bad(f"{said!r}: " + ("write every number in words" if lang == "en" else "数字要写成汉字"))
    if (lang == "en") == bool(CJK.search(said)):
        raise Bad(f"{said!r}: " + ("only English" if lang == "en" else "要用中文说"))
    if re.search(r"[\[\]{}<>*#_/\\\"“”|@=+~^%$&]", said):
        raise Bad(f"{said!r}: " + ("no symbols or quotation marks" if lang == "en" else "不要符号和引号"))
    if re.search(r"\b(click|right-click|double-click|press|button|menu|checkbox|dropdown|drop-down)\b|点击|双击|右键|单击|按钮|下拉|菜单|勾选框|点(一下|下)?(确定|确认|保存|取消|关闭)", said, re.I):
        raise Bad(f"{said!r}: " + ("say what is wanted, not where to click" if lang == "en" else "说想要什么，不说点哪里"))
    if unsaid := re.search(r"(?i:\b(ltd|dept|approx|qty|etc|dash|hyphen|underscore)\b)|\bid\b", said if lang == "en" else ""):
        raise Bad(f"{said!r}: write {unsaid[0]!r} the way people say it, or leave it out")
    if (its := "computer" if lang == "en" else "电脑") in said.casefold() and its not in (row["screen"] + " ".join(row["asked"])).casefold():
        raise Bad(f"{said!r}: " + ("the computer is not mentioned" if lang == "en" else "不提“电脑”"))
    if lost := [text for text in typed if flat(text).replace(" ", "") not in flat(said).replace(" ", "")]:
        raise Bad(f"{said!r}: " + ("lacks the words " if lang == "en" else "缺少原词 ") + " / ".join(lost))
    if odd := strange(said, row, lang):
        raise Bad(f"{said!r}: " + (f"nothing here has the number {' or '.join(odd)}" if lang == "en" else f"屏幕上没有 {'、'.join(odd)}"))
    try:
        if len(parse(said, lang).words) > LONGEST:
            raise Bad(f"{said!r}: " + ("too long" if lang == "en" else "太长"))
    except RequestError as error:
        raise Bad(f"{said!r}: {error}") from None
    return said


def heard(row: Row, design: Row, said: str, reader: Model, later: int = 0) -> tuple[str, list[tuple[str, int]], list[int]]:
    """How the request sounds to the second model, which statement it finds for each of its parts, and which are right."""
    rng = random.Random(f"options/{row['id']}")
    options = [*dict.fromkeys([*row["asked"], *row["same"], *row["others"]])]
    rng.shuffle(options)
    part = {"type": "object", "properties": {"asks": {"type": "string", "maxLength": 40}, "is": {"type": "integer", "minimum": 0, "maximum": len(options)}}, "required": ["asks", "is"], "additionalProperties": False}
    schema = {"type": "object", "properties": {"sounds": {"enum": ["clear", "odd", "no request"]}, "parts": {"type": "array", "items": part, "maxItems": 8}}, "required": ["sounds", "parts"], "additionalProperties": False}
    ask = fill(ASK["hear"]["ask"], what=design["purpose"], screen=row["screen"][:SCREEN], request=said, options="\n".join(f"{i}. {text}" for i, text in enumerate(options, 1)))
    got = reader.ask(ask, system=ASK["hear"]["system"], schema=schema, temperature=0, tokens=600, later=later)
    return got["sounds"], [(part["asks"], part["is"]) for part in got["parts"]], [options.index(text) + 1 for text in row["asked"]]


def doubt(row: Row, design: Row, said: str, lang: str, model: Model, later: int = 0) -> float:
    """How far a model is on average from giving a request the best marks, from 0 to 1. It does not see the screen, because what is meant may be further down in a list or on another page."""
    ask = fill(ASK["doubt"], what=design["purpose"], asked="\n".join(f"- {line}" for line in row["asked"]), lang=LANGUAGES[lang].split(" (")[0], request=said)
    marks = {name: {"enum": [1, 2, 3, 4, 5]} for name in ("clear", "natural")}
    schema = {"type": "object", "properties": marks, "required": [*marks], "additionalProperties": False}
    found = [model.ask(ask, schema=schema, temperature=0.7 if seed else 0, seed=seed, tokens=200, later=later) for seed in range(MARKED)]
    return sum(5 - got[name] for got in found for name in marks) / (4 * len(marks) * MARKED)


def say(row: Row, design: Row, writer: Model, reader: Model, later: int = 0) -> Row:
    """The task with its request, or with the reasons why it has none."""
    tries: list[str] = []
    lang = language(row, design["language"])
    for seed in range(TRIES):
        try:
            said = written(row, design, lang, writer, seed, tries, later)
            sounds, parts, right = heard(row, design, said, reader, later)
            got, more = [*dict.fromkeys(number for _, number in parts if number)], [words for words, number in parts if not number]
            if sounds != "clear":
                raise Bad(f"{said!r}: " + ("sounds odd" if lang == "en" else "听着不像人话"))
            if more:
                raise Bad(f"{said!r}: " + (f"nobody wants this: {more[0]}" if lang == "en" else f"没有要办这件事：{more[0]}"))
            if {*got} != {*right}:
                raise Bad(f"{said!r}: " + (("asks for something else as well" if {*got} - {*right} else "leaves something out") if lang == "en" else ("听的人会以为还要别的，或分不清是哪一个" if {*got} - {*right} else "漏了要办的事")))
            if got != right:
                raise Bad(f"{said!r}: " + ("asks for the things in another order" if lang == "en" else "先后次序不对"))
            if doubt(row, design, said, lang, writer, later) >= DOUBTFUL:
                raise Bad(f"{said!r}: " + ("not clear, or not what a person would say" if lang == "en" else "不够清楚，或者不像真人会说的话"))
        except (Bad, Unfinished) as problem:
            tries.append(str(problem) or "cut off")
            continue
        return row | {"lang": lang, "request": said, "tries": tries}
    return row | {"lang": lang, "tries": tries}


class Saying:
    """The step that turns the played tasks of an application into requests. Tasks that need something rare come first, those of all applications before the other ones."""

    def __init__(self, writer: Model, reader: Model, at_once: int):
        self.writer, self.reader, self.pools = writer, reader, [ThreadPoolExecutor(at_once), ThreadPoolExecutor(at_once)]

    def asked(self, row: Row, tasks: list[Row], later: int) -> list[Row]:
        said = [*self.pools[later].map(lambda task: say(task, row["design"], self.writer, self.reader, later), tasks)]
        return [{key: task[key] for key in ("id", "lang", "request", "tries") if key in task} for task in said]

    def say(self, folder: Path, row: Row) -> Row:
        rare = [task for task in row["tasks"] if task.get("rare", True)]
        return {"said": self.asked(row, rare, 0), "next": "ready" if len(rare) == len(row["tasks"]) else "say_rest"}

    def say_rest(self, folder: Path, row: Row) -> Row:
        done = {task["id"] for task in row["said"]}
        return {"said": [*row["said"], *self.asked(row, [task for task in row["tasks"] if task["id"] not in done], 1)], "next": "ready"}
