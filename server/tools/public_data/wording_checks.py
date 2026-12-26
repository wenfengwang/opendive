"""What a program can check about a request that an open model wrote for a recorded task.

`refused` finds tasks nobody should or could say aloud. `faults` compares a request with the task: numbers, dates and times,
names, quoted words, everyday words such as colours and sides, and the way it is said. A task has the goal, the texts that
were typed, and the language of the request.
"""

import difflib
import re

from voices.compare import _HAN_NUMBER, _mandarin
from voices.reading import MONTHS
from voices.request import RequestError, parse

DAYS = "monday tuesday wednesday thursday friday saturday sunday".split()
SHORT = set("pdf ppt word excel app wifi png jpg ok gif url html zip ai pc mac windows ip id csv txt".split())
NUMBERS = {
    word: number
    for words in (
        "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty",
        "- first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth",
    )
    for number, word in enumerate(words.split())
    if word != "-"
} | {"thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90, "hundred": 100, "thousand": 1000}
NUMBERS |= {"half": 0.5, "double": 2, "both": 2, "twice": 2, "pair": 2, "couple": 2, "single": 1}

EMAIL = re.compile(r"[\w.+-]+\s?@\s?[\w-]+|\b\w+@")
PHONE = re.compile(r"(?<![\w.])\+?\d(?:[ ()-]?\d){8,}(?![\w.])")
CARD = re.compile(
    r"\bending (?:in|with|on)\W*\d{3,}|\blast (?:3|4|three|four) digits\b"
    r"|\b(?:card|passport|licen[cs]e|order|booking|tracking|confirmation|reservation|invoice|reference|membership|serial|id|ssn)\s*(?:number|no\.?|code|#|id)?"
    r"\W{0,4}(?:is|of|:|with)?\W{0,3}[A-Z]{0,4}-?\d{4,}\b",
    re.I,
)
QUOTED = re.compile(r"[\"“]([^\"“”]{1,80})[\"”]|(?<!\w)['‘]([^'‘’]{1,80})['’](?!\w)")
ADDRESS = re.compile(r"https?://|\bwww\.\S+/\S|\b[\w-]+\.(?:com|org|net|io|cn|edu|gov)(?:\.\w+)?/\S")

LEXICON = {
    r"desktop(?! (?:app|version|client|site|computer|environment|docker))": ("桌面|desktop", "desktop"),
    r"downloads?(?= folder| directory)": ("下载|download", "download"),
    r"documents(?= folder| directory)": ("文档|documents", "documents"),
    r"bold(?:face|en)?": ("粗|bold", "bold"),
    r"italic(?:s|ize)?": ("斜|italic", "italic"),
    r"underlin\w+": ("下划线|下横线|underlin", "underlin"),
    r"strikethrough": ("删除线|strikethrough", "strike"),
    r"shadow": ("阴影|shadow", "shadow"),
    r"cent(?:er|re)(?:ed|-align\w*)?": ("中|center|centre", "cent"),
    r"horizontal(?:ly)?": ("水平|横|左右|horizontal", "horizontal"),
    r"vertical(?:ly)?": ("垂直|竖|纵|上下|vertical", "vertical"),
    r"(?<!-)left(?! click|-click)": ("左|left", "left"),
    r"right(?= (?:side|corner|of|align\w*|margin|end|pane|panel|arrow|column))|right-align\w*": ("右|right", "right"),
    r"upper|top": ("上|顶|最前|开头|第一|top|upper", "top|upper|above|first"),
    r"bottom": ("下|底|末|bottom", "bottom|end|last|below|lower"),
    r"only": ("只|仅|only|就行|唯一", "only|just"),
    r"except(?: for)?": ("除|except|不包括|其他", "except|but|other than|apart from"),
    r"each|every": ("每|各|都|所有|全|分别", "each|every|all|both"),
    r"all": ("所有|全|都|每|整|一切|all", "all|every|each|whole|entire|both"),
    r"red": ("红|red", "red"),
    r"blue": ("蓝|blue", "blue"),
    r"green": ("绿|green", "green"),
    r"yellow": ("黄|yellow", "yellow"),
    r"orange": ("橙|橘|orange", "orange"),
    r"purple": ("紫|purple", "purple"),
    r"black": ("黑|black|深色", "black"),
    r"white": ("白|white", "white"),
    r"gr[ae]y": ("灰|gray|grey", "gray|grey"),
    r"pink": ("粉|pink", "pink"),
    r"gold(?:en)?": ("金|gold", "gold"),
    r"brown": ("棕|褐|咖啡|brown", "brown"),
    r"dashed": ("虚|dashed", "dash"),
    r"dotted": ("点|dotted", "dot"),
    r"wavy": ("波浪|wavy", "wav"),
    r"gradient": ("渐变|gradient", "gradient"),
    r"transparen\w+": ("透明|transparen", "transparen"),
    r"solid": ("实线|实心|纯色|单色|solid", "solid"),
    r"sav(?:e|ing)": ("存|save", "sav"),
    r"export": ("导出|输出|export", "export"),
    r"print": ("打印|print", "print"),
    r"rename": ("名|叫|rename", "rename|name|call"),
    r"copy": ("复制|拷贝|抄|副本|copy", "copy|copies|duplicate"),
    r"cut": ("剪|裁|切|cut", "cut|trim|crop"),
    r"tomorrow": ("明天|明日|tomorrow", "tomorrow"),
    r"today": ("今天|今日|今晚|today", "today"),
    r"cheap(?:est)?": ("便宜|低价|特价|最低|cheap", "cheap|low"),
    r"highest": ("最高|最大|最贵|highest", "high|most|top|best"),
    r"lowest": ("最低|最小|最便宜|lowest", "low|cheap|least"),
    r"average": ("平均|average", "average|mean"),
    r"descending": ("降|从大到小|从高到低|从新到旧|从晚到早|倒|descending|z to a", "descending|high|new|larg|z to a|reverse"),
    r"ascending": ("升|从小到大|从低到高|从旧到新|从早到晚|ascending|a to z", "ascending|low|old|small|a to z"),
    r"blank|empty": ("空|blank|empty", "blank|empty"),
    r"double": ("双|两|2|二|double", "double|two|twice|2"),
    r"half": ("半|half|1/2|50%", "half|50"),
    r"daily": ("每天|每日|daily", "daily|day"),
    r"weekly": ("周|星期|weekly", "week"),
    r"non-?stop|direct flights?": ("直飞|直达|不经停|nonstop|non-stop|direct", "non-?stop|direct"),
    r"one[- ]way": ("单程|one", "one[- ]way"),
    r"round[- ]trip": ("往返|round", "round"),
    r"recommended": ("推荐|recommended", "recommend"),
    r"latest|newest|most recent": ("最新|最近|latest|newest", "latest|newest|recent|last|new"),
    r"full[- ]?screen": ("全屏|满屏|full[- ]?screen", "full[- ]?screen"),
}

SAY = {
    "en": {
        "lost": "these numbers from the note are missing or wrong: {}", "more": "these numbers are not in the note: {}", "gone": "these names are missing or changed: {}",
        "new": "these names are not in the note, leave them out: {}", "quoted": "these words have to stay exactly as they are: {}", "words": "nothing in it says: {}",
        "polite": 'no "please", "thank you" or "could you"', "language": "write English only", "long": "it is too long", "read": "nobody can read this aloud: {}",
        "copied": "this is the note almost word for word; say it the way this person would say it out loud, and keep everything it asks for",
    },
    "zh": {
        "lost": "说明里的数字没说到或说错了：{}", "more": "说明里没有这些数字：{}", "gone": "屏幕上或说明里的这些名字没有照原样说：{}",
        "new": "说明里没有这些名字，不要说：{}", "quoted": "这些字要一字不差地说到：{}", "words": "这些意思没有说到：{}",
        "polite": "不要用“请”“您”“谢谢”，开头不要加“能不能帮我”“我想让你”", "language": "要用中文说，不是照抄原文", "long": "太长了", "read": "这些念不出来：{}",
        "twice": "有重复的字，句子不通",
    },
}


def plain(text: str) -> str:
    return re.sub(r"[\W_]+", "", text.casefold())


def tidy(said: str) -> str:
    """The request without quotation marks and brackets, which nobody hears."""
    said = re.sub(r"\s*[(（\[{<]\s*", " ", re.sub(r"[)）\]}>“”\"《》「」`*]", "", said))
    return " ".join(re.sub(r"(?<!\w)'|'(?!\w)|‘|(?<!\w)’|’(?!\w)", "", said).split())


def refused(task: dict) -> str | None:
    """Why nobody should or could say this task aloud."""
    typed = [text.strip() for text in task["typed"] if text.strip()]
    everything = "\n".join([task["goal"], *typed])
    if CARD.search(task["goal"]) or EMAIL.search(everything) or PHONE.search(re.sub(r"\d{4}-\d{2}-\d{2}", "", everything)):
        return "personal details"
    if any(text.lower() in ("password", "123456", "admin", "root") for text in typed):
        return "a password is typed"
    if _spelled(task["goal"]) or re.search(r"\b[a-z]*[b-df-hj-np-tv-xz]{6}", everything):
        return "has to be spelled out"
    if re.search(r"[<>≤≥]", task["goal"]):
        return "has a sign that gets lost"
    if any(plain(text) not in plain(task["goal"]) and (len(text) > 120 or text.count("\n") > 1) for text in typed):
        return "a long text is typed that the goal does not give"
    return None


def _spelled(text: str) -> bool:
    """Web addresses with a path, colour codes, and long codes that mix letters and digits."""
    if ADDRESS.search(text) or any(re.search(r"\d", code) and re.search("[a-f]", code, re.I) for code in re.findall(r"#?\b([0-9A-Fa-f]{6}|[0-9A-Fa-f]{8})\b", text)):
        return True
    codes = [word for word in re.findall(r"[A-Za-z0-9]+(?:[-_][A-Za-z0-9]+)*", text) if len(word) > 9 and not re.fullmatch(r"[\d-]+\w{0,2}", word)]
    return any(len(re.findall(r"[A-Za-z]+|\d+", code)) > 4 for code in codes)


def faults(task: dict, said: str) -> list[str]:
    """What is wrong with a request, in its language."""
    zh, goal, found = task["lang"] == "zh", _without_list_numbers(task["goal"]), []

    def add(kind: str, items: list[str] | None = None):
        if items or items is None:
            found.append(SAY[task["lang"]][kind].format(("、" if zh else ", ").join(items or [])))

    lost, more = _numbers(goal, said, task["typed"], zh)
    add("lost", lost)
    add("more", more)
    if not said:
        return [SAY[task["lang"]]["words"].format(goal[:80])]
    if zh:
        polite = re.search(r"请(?!求)|您|谢谢", said) or re.match(r"(能不能|可不可以|可以|能)?.{0,2}帮我.*(吗|么)[？?]?$|^我想让你", said)
        foreign, long = len(re.findall(r"[一-鿿]", said)) < 0.6 * len(re.findall(r"[A-Za-z]+", said)) + 3, len(said) > 260
    else:
        polite = re.search(r"\bplease\b|\bthank you\b|^(could|can|would) you\b", said, re.I)
        foreign, long = re.search(r"[一-鿿]", said), len(said.split()) > 75
    for wrong, kind in ((polite, "polite"), (foreign, "language"), (long, "long")):
        if wrong:
            add(kind)
    if zh and re.search("帮我帮|把把|的的|了了|在在", said):
        add("twice")
    if zh and re.search(r"\bwords?\b", goal, re.I) and "个字" in said and "词" not in said:
        add("words", ["word"])
    heard = plain(said) + "desktop" * ("桌面" in said)
    quoted = [next(filter(None, found)).strip(" .,;:") for found in QUOTED.findall(" ".join(task["goal"].split()))]
    add("quoted", [name for name in dict.fromkeys(quoted) if any(plain(part) not in heard for part in re.split(r"[\\/,，、;]", name)) and not plain(name).isdigit()])
    add("new", _new_names(task, said))
    add("words", lost_words(task, said))
    try:
        parse(said, task["lang"])
    except RequestError as error:
        add("read", [str(error)])
    return found


def names(goal: str) -> list[str]:
    """Words that begin with a capital inside a sentence, or have digits or several capitals in them."""
    found = []
    for word in re.finditer(r"[A-Za-z][\w'+-]*", goal):
        before = goal[: word.start()].rstrip()
        inside = before and before[-1] not in ".!?:;\"“'‘(\n，。"
        if len(word[0]) > 1 and (word[0][0].isupper() and inside or re.search(r"[a-z][A-Z]|\d", word[0]) or word[0].isupper()):
            found.append(word[0])
    skipped = {*map(str.lower, MONTHS), *DAYS, "pm", "am", "english", "chinese"}
    return [word for word in dict.fromkeys(found) if word.lower() not in skipped]


def names_gone(task: dict, said: str) -> list[str]:
    return [name for name in names(task["goal"]) if plain(name) not in plain(said)]


def lost_words(task: dict, said: str) -> list[str]:
    """Everyday words of the goal that the request has nothing for."""
    lost = []
    for word, (mandarin, english) in LEXICON.items():
        found = re.search(rf"\b(?:{word})\b", task["goal"], re.I)
        if found and not re.search(mandarin if task["lang"] == "zh" else rf"\b(?:{english})", said, re.I):
            lost.append(found[0].lower())
    return lost


def copied(task: dict, said: str) -> bool:
    """Whether an English request is the goal almost word for word."""
    goal, words = ([plain(word) for word in text.split()] for text in (task["goal"], said))
    return task["lang"] == "en" and len(goal) > 11 and difflib.SequenceMatcher(None, goal, words, False).ratio() > 0.8


def unheard(task: dict, said: str) -> list[str]:
    """Typed texts that neither the request nor the goal has, not even as the beginning of a word."""
    text, found = f"{said} {task['goal']}", []
    words = [plain(word) for word in re.findall(r"[^\W_]+", text)]
    for typed in dict.fromkeys(typed.strip() for typed in task["typed"]):
        letters = plain(typed)
        begins = any(word.startswith(letters) or letters.startswith(word) and len(word) > 3 for word in words)
        if letters and letters not in plain(text) and not begins and not (len(letters) > 3 and difflib.get_close_matches(letters, words, 1, 0.75)):
            found.append(typed)
    return found


def _new_names(task: dict, said: str) -> list[str]:
    text = " ".join([task["goal"], *task["typed"]])
    words = [plain(word) for word in re.findall(r"[^\W\d_][\w'’]*", text)]
    pattern = r"[A-Za-z][A-Za-z0-9'+-]*" if task["lang"] == "zh" else r"(?<=[^.!?\s] )[A-Z][A-Za-z0-9'’+-]*"
    usual = SHORT | (set() if task["lang"] == "zh" else {*map(str.lower, MONTHS), *DAYS, "pm", "am", "i'm", "i'd", "i'll", "i've"})
    found = [word for word in re.findall(pattern, said) if len(word) > 1 and word.lower() not in usual]
    return [word for word in dict.fromkeys(found) if plain(word) not in plain(text) and not difflib.get_close_matches(plain(word), words, 1, 0.84)]


def _numbers(goal: str, said: str, typed: list[str], zh: bool) -> tuple[list[str], list[str]]:
    """Numbers of the goal that the request lacks, and numbers of the request that come from nowhere."""
    worded = lambda text: {NUMBERS[word] for word in re.findall("[a-z]+", text.lower()) if word in NUMBERS}
    wanted = _digits(goal) | (_months(goal) if zh else set())
    allowed = _digits(goal) | worded(goal) | _months(goal) | {number for text in typed for number in _digits(text)} | {1}
    heard = _months(said) | (_digits(said) | _digits(_HAN_NUMBER.sub(lambda m: f" {_mandarin(m)} ", said.replace("点半", "点30"))) if zh else _digits(said) | worded(said))
    clock, told = _times(goal), _times(said)
    of = lambda times: {part for hour, minute in times for part in (hour, hour + 12, minute)}
    lost = wanted - heard - (of(clock) if clock <= told else set())
    more = _digits(said) - allowed - of(told & clock)
    return sorted(map(str, lost)), sorted(map(str, more))


def _digits(text: str) -> set[float]:
    text = re.sub(r"^\s*[A-Z]{1,2}\d{1,3}\s?[-—–:]\s?(?=[A-Z])|(?<=\d)(?:st|nd|rd|th)\b", "", text)
    found = [float(number.replace(",", "")) for number in re.findall(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?(?!\d)|\d+\.\d+(?!\d|\.\d)|\d+", text)]
    return {int(number) if number == int(number) else number for number in found}


def _times(text: str) -> set[tuple[int, int]]:
    found = {(int(hour) % 12, int(minute)) for hour, minute in re.findall(r"\b(\d{1,2}):(\d{2})", text)}
    found |= {(int(hour) % 12, 0) for hour in re.findall(r"\b(\d{1,2})\s*[ap]\.?m\b", text, re.I)}
    found |= {(int(hour) % 12, 30 if half else 0) for hour, half in re.findall(r"(\d{1,2})\s*点(半)?", text)}
    return found | {(int(hour) % 12, int(minute)) for hour, minute in re.findall(r"(\d{1,2})\s*点\s*(\d{1,2})\s*分?", text)}


def _months(text: str) -> set[int]:
    return {number for number, month in enumerate(MONTHS, 1) if re.search(rf"\b{month}\b|\b{month[:3]}\b\.?", text, 0 if month == "May" else re.I)}


def _without_list_numbers(text: str) -> str:
    """Takes the numbers out of lists such as "1. Open ... 2. Save" and "Step 1: Open ... Step 2: Save"."""
    for mark in (r"\bstep\s*(\d{1,2})\s*[:.)]?", r"(?<![\w.,:/-])\(?(\d{1,2})[.)、:](?!\d)"):
        found = [int(number) for number in re.findall(mark, text, re.I)]
        if len(found) > 1 and found[0] in (0, 1) and found == list(range(found[0], found[0] + len(found))):
            text = re.sub(mark, " ", text, flags=re.I)
    return text
