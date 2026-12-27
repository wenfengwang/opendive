"""What people say while a request for LibreOffice, the file manager or the settings is still being carried out: to leave something out, to do something
else, that a detail was wrong, that nothing of it is wanted, to do one thing more, or words that change nothing. Some change their mind twice.

    python -m ubuntu_tasks turns homes turns.jsonl --tasks tasks.jsonl --kept-out commands.json --writer writer.sock --reader reader.sock

A program picks the moment and what is wanted from then on. One model says it. The other one sees the files, the first request and how far the
computer is, and has to name exactly what is wanted at the end and what becomes of the things that are done already. Then both of them say of
every single thing whether it holds.

Every line counts the things that are finished when it is said, `when.done`, and those that have to be taken back, `undo`, on the list that holds
at that time: the first line on the `changes` of the task, the second one on those of the first line. `changes` and `goal` are what is wanted after it.
Those in `over` are finished as well, but nothing has to be taken back, because what is right now simply comes over them. `back` has the changes that
put what is in `undo` back by hand where no key does: in the settings, and where something that was finished later stays. Those in a document have `steps`.
"""

import json
import random
import re
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from pathlib import Path, PurePosixPath
from typing import Any

from task_maker.model import Model, listed, record, text

from . import colors, switches
from . import home as files
from .compare import norm, reached
from .contents import LANGUAGES
from .desk import Office, Window
from .formulas import OVER
from .functions import APPS, chinese, does, hundredths
from .make import FUNCTIONS, NEW_COLUMN, ONE_CELL, RESULTS, SAY, SORTED, SOUNDS, STAYS, SWITCHED, TRIES, Bad, Picker, Row, about, answers, ask, by_person, called, computer, distance, garbled, is_kept, made_clear, misread, named_folder, notes, overlap, pointless, slip, swapped, together, units, unnamed, unspoken

TURN = SAY["turn"]
KINDS = {"switch": 0.3, "correct": 0.3, "drop": 0.2, "cancel": 0.1, "add": 0.1}
STOPPING = ("switch", "drop", "correct", "cancel")
# When people change their mind: after something is finished that has to be taken back, before anything is finished, or when what is finished may stay.
MOMENTS = {"back": 0.62, "begun": 0.3, "stays": 0.08}
# When they say something else: before anything is finished, after a part of it, or right after the last thing.
OTHER_MOMENTS = {"begun": 0.3, "middle": 0.5, "done": 0.2}
LINES = {1: 0.8, 2: 0.2}
# How often the next thing is being worked on already, how often a new wish is about another file or about the very place of what is off, and how much is taken back at most.
INTO = 0.5
ELSEWHERE = 0.25
SAME_PLACE = 0.35
UNDONE = 3
# How often it is not the last thing that is wrong but one before it, and how often a detail is what somebody wants at a place and not the place.
EARLIER = 0.3
VALUE = 0.5
# How often only the right one is named: at the same place, where there is room for one of them only, and at another one, where nobody says then that the first one goes back.
ONLY = 0.5
UNSAID = 0.5
# With which functions at the same place somebody may put back by hand what one of these has done, if not with the same button. LibreOffice says whether everything is as it was then.
BY_HAND = {
    **{x: (f"no {x}",) for x in ("Bold", "Italic", "UnderlineSingle", "Strikeout", "FormatCellDialog background")}, "UnderlineDouble": ("no UnderlineSingle",), **dict.fromkeys(("CommonAlignHorizontalCenter", "CommonAlignRight", "CommonAlignJustified"), ("no CommonAlignHorizontalCenter",)),
    "LeftPara": ("CenterPara",), "CenterPara": ("LeftPara",), "RightPara": ("LeftPara", "CenterPara"), "DefaultBullet": ("DefaultNumbering",), "DefaultNumbering": ("DefaultBullet",),
}
# If it is done again at the same place, something else moves.
MOVES = ("MoveUp", "MoveDown", "MoveSlideUp", "MoveSlideDown", "Backward")
# How the facts of a file name what these functions set, and where it stands among what they say about a run of letters.
SETS = {"size": ("CharHeight", 7), "font": ("CharFontName", 8), "ColumnWidth": ("Width", 0), "RowHeight": ("Height", 0)}
# LibreOffice does not take these back with its other steps, or takes more than one step to do so. Rows that are deleted and brought back, and a table that is sorted another way, are in our own tests.
LASTING = ("FreezePanes", "FreezePanesRow", "FreezePanesColumn", "ToggleSheetGrid", "HideSlide", "ShowSlide", "DisplayMasterBackground", "DisplayMasterObjects", "DataDataPilotRun", "DeleteRows", "SortAscending", "SortDescending", "DataSort", "InsertPageHeader", "InsertPageFooter")
SORTS = ("SortAscending", "SortDescending", "DataSort")
# Nobody can read beside these how far they were.
SLIDERS = ("System Volume", "Double-Click Delay")
# We let few of them say the word stop, so that it keeps its own meaning. Half of them begin with words that tell at once that something is different, and the others make it clear only later.
STOP = 0.07
EARLY = 0.5
STOP_WORD = {"en": r"\bstop\b", "zh": "停"}
EARLY_WORDS = {"en": r"\W*(\w+\W+){0,1}(stop|no|wait|hold|never|sorry|actually|cancel|forget|scratch|don't|not|leave|skip|drop|instead)\b", "zh": r".{0,3}([停不别算等错]|先别|取消)"}
# What sounds at first as if the work had to end, and what sounds as if all of it had to be done once more.
HALT = {"en": r"\W*(\w+\W+){0,1}(stop|no|wait|hold on|never mind|sorry|cancel|forget|don't)\b", "zh": r".{0,3}(停|不对|不是|不要|不用|别|算了|等等|等一下|错了|取消)"}
AGAIN = {"en": r"\b(start(ing)? (it )?(all )?(over|again)|from scratch|redo|(do|doing|try|run)\b.{0,20}\bagain)\b", "zh": r"重来|重新(开始|来|做)|重做|从头|再[来做]一[遍次]"}
BACK = {"en": r"\b(undo|revert|restore|(put|change|take|switch)\b.{0,40}\bback)\b", "zh": r"撤|恢复|还原|[改退变]回"}
KEEP = {"en": r"\b(don't|do not|no need to|never)\b[^.,;]{0,12}\b(restore|undo|revert|(bring|put)\b.{0,24}\bback)\b", "zh": r"(别|不要|不用|无需|不必)[^，。；]{0,4}(恢复|撤|还原|[改放]回)"}
# What a model writes down as a value if somebody only wants back what was there.
AS_BEFORE = r"\b(was|were|before|original\w*|previous\w*|old|earlier|default|automatic)\b|原|之前|以前|刚才|默认"
# What may also mean, once a thing is done, that it stays as it is now.
LEAVE = {"en": r"\b(don't|do not|no need to) (touch|change|make|bother)\b|\bleave\b", "zh": r"(别|不要|不用|不必|无需)再?[动碰改管]|留着"}
# What tells at all that something wanted before is off, and what sounds as if it were all right.
OFF = {"en": r"\b(stop|no|not|wait|hold|never|sorry|actually|cancel|forget|scratch|\w+n't|leave|skip|drop|instead|undo|revert|restore|back|rather|wrong|mistaken?|meant|changed my mind|ignore)\b", "zh": r"[停不错撤]|(?<![特分性类级区])别|算了|取消|恢复|还原|[改变]回|而是|作废|慢着|打住"}
FINE = {"en": r"\b(is|are|looks?) (just )?(fine|good|okay|ok|perfect|great)\b", "zh": r"[挺很]好|就好|没问题|可以了"}
USUAL = {"en": r"\b(normal|default|usual|standard)\b", "zh": "正常|默认|平常|标准"}
# What tells that nothing is wanted any more, and what asks for something all the same.
NONE = {"en": r"\b(stop|cancel|never ?mind|forget|scratch|skip|undo|revert|restore|back|remove|drop|nothing|leave|no need|no longer|\w+n't|not|off|out|delete|wrong)\b", "zh": r"停|取消|算了|不用|不要|不必|不想|撤[回销掉了]|恢复|还原|删|去掉|作废|别[弄做搞动解管]|[改放变退移挪]回|错"}
WISH = {"en": r"\b(meant|should have|instead|rather)\b", "zh": r"[改换变]成|改为|而是|往[上下]|然后|再把|接着"}
# What sounds as if the first one had been right, and what tells that it was wrong where the right one is somewhere else.
RIGHT = {"en": r"(?<!not )\b(is|was) (right|correct)\b", "zh": r"(?<!不)是对的|(?<!不)没错"}
WRONG = {"en": r"\b(mean|meant|instead|not|wrong|rather|should|mistake\w*|actually|sorry|\w+n't|misspoke|no|mixed|supposed|move|moved)\b", "zh": r"不是|不对|错|而是|应该|[改换]成|不要|别|才是|[改换][到为]|本来|其实|要的是|说的是|[是指]的|[移挪]|不算"}
TAKEN_TWICE = r"(撤回|撤销|取消|恢复){2}"
COUNTED = {"en": r"\b(first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|eleventh|twelfth|last|next|previous|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|\w+teen|(twen|thir|for|fif|six|seven|eigh|nine)ty|hundred|\d+|(row|column|slide|page|paragraph|point|number) one|(column|cell) [a-z])\b", "zh": r"第[一二三四五六七八九十百\d]|[一二三四五六七八九十百\d]+[行列页段到号]|[A-Za-z]\s?列|最后|上一|下一|首行|标题"}
# What puts something in or on that was not there before, and what asks to have it back.
ADDS = re.compile("Insert|Add|formula|DataDataPilotRun")
BROUGHT = {"en": r"\b(put|bring|get)\b (that|the|this|those|these) ([\w'-]+ ){1,4}back\b(?! (to|the way|how|as|like|out)\b)", "zh": r"(公式|批注|图片|照片|图表|[脚尾]注|页脚|页眉|页码|透视表|分页符?|书签|标签页?|工作表|那[列行张])[^，。；]{0,4}(放回|加回|恢复|还原)(?!原|到|成|之前|为)"}
PUT_ON = {"Bold": {"en": "bold", "zh": "加粗|粗体"}, "Italic": {"en": "italic", "zh": "斜体"}, "UnderlineSingle": {"en": "underlin", "zh": "下划线"}, "Strikeout": {"en": "strik|line through", "zh": "删除线"},
          "Protect": {"en": "protect", "zh": "保护"}, **dict.fromkeys(("Hide", "HideSlide"), {"en": "hid(e|den|ing)", "zh": "隐藏"}), "WrapText": {"en": "wrap", "zh": "换行"}, **dict.fromkeys(("MergeCells", "ToggleMergeCells"), {"en": "merg", "zh": "合并"}),
          **dict.fromkeys(("CommonAlignLeft", "LeftPara"), {"en": r"left[- ]align|align\w* (to the )?left", "zh": "左对齐|靠左"}), **dict.fromkeys(("CommonAlignRight", "RightPara"), {"en": r"right[- ]align|align\w* (to the )?right", "zh": "右对齐|靠右"}), **dict.fromkeys(("CommonAlignHorizontalCenter", "CenterPara"), {"en": "cent(er|re)", "zh": "居中"}), **dict.fromkeys(("CommonAlignJustified", "JustifyPara"), {"en": "justif", "zh": "两端对齐|左右对齐"})}
BACK_ON = {"en": r"\b(put|bring|get) back ((the|that|this) )?([\w'-]+ ){{0,3}}({look})|\b(put|bring|get) (the|that|this) ([\w'-]+ ){{0,3}}({look})\w*( [\w'-]+){{0,2}} back\b(?! (to|the way|how|as|like|out)\b)|\brestore ((the|that|this) )?([\w'-]+ ){{0,3}}({look})|\bback to (the )?({look})",
           "zh": "(恢复|还原|放回|加回|改回|换回|变回)([成到为回了]|[^，。；！？不没未无取去撤原前初默]{{0,10}})?({look})(?!之?前|以前)|把({look})[^，。；]{{0,4}}(放回|加回|恢复|还原)(?!原|到|成|之前|为)"}
LONGEST = {"en": 34, "zh": 60}
# Whoever wants something else instead has more to say.
MORE = 1.3
# What the file manager takes back with one key, and what else may be wanted instead of something there.
TAKEN_BACK = ("view.new-folder", "view.rename", "view.rename folder", *(f"view.{x}{of}" for x in ("cut", "copy", "move-to-trash") for of in ("", " folder", " several")))
INSTEAD = (*TAKEN_BACK, "view.compress", "view.compress folder", "view.compress several", "view.extract-here", "view.extract-to")
# How somebody says that one of these is to be put back, if they do not just say so.
BACK_WITH = {"view.move-to-trash": "view.restore-from-trash", "view.copy": "view.move-to-trash", "view.new-folder": "view.move-to-trash", "view.compress": "view.move-to-trash"}
# What the folders are called that everybody has.
CALLED = SORTED | {"Desktop": r"\bdesktop\b|桌面", "Music": r"\bmusic\b|音乐", "Videos": r"\bvideos?\b|视频", "": r"\bhome\b|主|个人"}
MEANS = {"nothing": "goes on", "more": "more", "detail": "other detail", "less": "less", "instead": "instead", "off": "all off"}
LISTS, ORDERS = 10, 4
# Longer than any answer about a line, and soon at an end where a model writes on and on.
HEARD = 500
# Numbers that sound almost the same.
TEENS = {(n + 10, 10 * n) for n in range(3, 10)}


def far_from(a: Any, b: Any) -> bool:
    """Whether nobody takes one for the other by hearing it."""
    if isinstance(a, dict):
        other = [k for k in a if k not in ("named", "typed") and a[k] != b.get(k)]
        return len(other) == 1 and far_from(a[other[0]], b[other[0]])
    if isinstance(a, str) and re.match(r"[\d.]+ ", a):
        a, b = hundredths(a), hundredths(b)
    if isinstance(a, int | float):
        low, high = sorted((a, b))
        return low > 0 and high / low >= 1.3 and (low, high) not in TEENS
    return norm(str(a)) not in norm(str(b)) and norm(str(b)) not in norm(str(a))


def still(c: Row) -> bool:
    """Whether everything else stays where it is."""
    f = FUNCTIONS[c["app"], c["function"]]
    return f.looks or f.id in STAYS or f.id.startswith("formula")


def renamed(c: Row) -> Row:
    """The place of a tab once it has its new name."""
    old, new = c["place"]["at"][0]["sheet"], c["value"]
    return c["place"] | {"at": [{"sheet": new}], "says": c["place"]["says"].replace(f"“{old}”", f"“{new}”")}


def full(task: Row) -> list[Row]:
    """The changes, each with its program and its file."""
    return [c | dict(zip(("app", "file"), about(task, c))) for c in task["changes"]]


class Turner:
    """What may be said while a task in LibreOffice is at work."""

    def __init__(self, picker: Picker, task: Row):
        self.picker, self.rng, self.task = picker, picker.rng, task
        self.known = picker.known | {"trash": task["start"].get("trash", [])}
        self.old, self.some = full(task), units(task)

    def lasting(self, c: Row) -> bool:
        """Whether this cannot be taken back in one step."""
        return c["function"] in LASTING

    def replaces(self, first: Row, second: Row) -> bool:
        """Whether nothing is left of the first one once the second one is done at the same place, so that nobody has to take it back before."""
        path, there = first["file"], second | ({"place": renamed(first)} if first["function"] == "RenameTable" else {})
        with suppress(Bad):
            return self.picker.after(path, [*self.picker.steps_for(path, first), *self.picker.steps_for(path, there)]) == self.picker.after(path, self.picker.steps_for(path, second))
        return False

    def away(self, c: Row) -> list[Row]:
        """What somebody does at the same place so that everything is as it was before this change."""
        path, id, place = c["file"], c["function"], c["place"]
        steps = self.picker.steps_for(path, c)
        some = [(x, None) for x in (*BY_HAND.get(id, ()), *([id] if c["value"] is None and id not in MOVES else []))]
        if id == "RenameTable":
            some, place = [(id, place["at"][0]["sheet"])], renamed(c)
        elif id.startswith("formula") or id == "write" or id in ONE_CELL:
            some = self.held(path, place)
        elif id.split()[-1] in SETS:
            some = [(id, value) for value in self.former(path, steps, *SETS[id.split()[-1]])]
        for function, value in some:
            if (c["app"], function) in FUNCTIONS:
                back = plain(c) | {"function": function, "place": place, "value": value}
                its = self.picker.steps_for(path, back)
                with suppress(Bad):
                    if not self.picker.after(path, [*steps, *its]):
                        return [back | {"steps": its}]
        raise Bad("nobody puts it back by hand")

    def held(self, path: str, place: Row) -> list[tuple[str, Row | None]]:
        """What brings back what stood in a cell, if it is what the place says about it."""
        at, holds = place["at"][0], place.get("holds", "")
        was = self.picker.before[path].get(f"sheet {at.get('sheet')}.{at.get('cells')}", "")
        if not was:
            return [("Delete", None)]
        if re.fullmatch(r"\d{4}-\d\d-\d\d", holds):
            return [("write", {"value": holds, "named": f"the date {holds}", "day": True})]
        number = re.fullmatch(r"-?\d+(\.\d+)?", was)
        return [("write", {"value": json.loads(was) if number else was, "named": f"the number {was}" if number else f"“{was}”"})] if was == holds else []

    def former(self, path: str, steps: list[Row], name: str, n: int) -> list[Any]:
        """What this was set to before, if it was the same everywhere."""
        gone = {k: was for k, (was, _) in self.picker.after(path, steps).items()}
        had = {was for k, was in gone.items() if re.search(rf"\.{name}(Asian|Complex)?$", k)} | {run[2][n] for k, was in gone.items() if n and k.endswith(".portions") for run in was or () if len(run) == 3 and run[0] == "Text" and run[1].strip()}
        if len(had) != 1 or not (was := had.pop()):
            return []
        # The dialogs show inches with two decimals, whatever the language.
        return [f"{was / 2540:.2f} inches" if not n else int(was) if isinstance(was, float) and was.is_integer() else was]

    def by_hand(self, undo: list[int], done: list[int]) -> list[Row]:
        """What puts these back where no key does. A key only takes back what was done last in a file."""
        there = [i for i in done if undo and self.old[i]["file"] == self.old[undo[-1]]["file"]]
        return [] if undo == there[len(there) - len(undo) :] else [c for i in undo for c in self.away(self.old[i])]

    def leans(self, j: int, i: int) -> bool:
        """Whether a change is about what an earlier one has brought."""
        later, earlier = self.old[j], self.old[i]
        file = self.known["files"][earlier["file"]]
        return later["file"] == earlier["file"] and (later["place"]["kind"] in RESULTS or earlier["place"]["kind"] in NEW_COLUMN and "new column" in later["place"]["says"] or overlap(file, earlier["place"], later["place"]))

    def fresh(self, keep: list[Row], here: Row, last: bool, instead: Row | None = None) -> Row:
        """A change that nothing which is kept gets in the way of, in this file or in another one. Sometimes the same cells or words get something else `instead`."""
        rng, known, old = self.rng, self.known, self.old
        same = instead["place"] if instead and rng.random() < SAME_PLACE else None
        path = here["file"] if same is None and rng.random() >= ELSEWHERE else instead["file"] if same else rng.choice(sorted(p for p in self.picker.places if p != here["file"]))
        file, app = known["files"][path], APPS[known["files"][path]["kind"]]
        if any(c["file"] == path and not still(c) for c in keep):
            raise Bad("what it is about may have moved")
        fits = lambda p: p["kind"] != "corrected cell" and (same is None or (p["kind"], p["at"][0]) == (same["kind"], same["at"][0])) and all(c["file"] != path or not overlap(file, c["place"], p) for c in keep)
        only = lambda f: (last or f.looks or f.id in STAYS or f.id.startswith("formula")) and (same is None or f.id not in (instead["function"], "Delete")) and not (f.id in SORTS and any(c["function"] in SORTS for c in old))
        return self.picker.change(path, False, fits=fits, only=only) | {"app": app, "file": path}

    def corrected(self, c: Row, others: list[Row]) -> Row:
        """The same with one detail different: another place of the same kind nearby, another value, or another number about the same cells."""
        rng, file = self.rng, self.known["files"][c["file"]]
        f, place, value = FUNCTIONS[c["app"], c["function"]], c["place"], c["value"]
        name = f.id.removeprefix("formula ")
        calculated, here = f.id.startswith("formula"), []
        if calculated and name in OVER:
            here = [c | {"function": f"formula {n}", "value": value | {"formula": value["formula"].replace(f"{name}(", f"{n}("), "words": value["words"].replace(OVER[name], OVER[n])}} for n in OVER if n != name]
        if c["function"] in (*SORTS, "SearchDialog", "look up", "fill the empty cells") or calculated and name not in OVER:
            raise Bad("no other detail")
        column = lambda p: p["at"][0]["cells"].rstrip("0123456789") if c["function"] == "write" else ""
        same = lambda p: p["kind"] == place["kind"] and p["at"][0] != place["at"][0] and p["at"][0].get("sheet") == place["at"][0].get("sheet") and column(p) == column(place) and all(o["file"] != c["file"] or not overlap(file, o["place"], p) for o in others)
        near = []
        for p in sorted((p for p in self.picker.places[c["file"]] if same(p)), key=lambda p: distance(file, place, p))[:4]:
            v = f.value(rng, self.known, file, p) if calculated else value
            if v is not None or not calculated:
                near.append(c | {"place": p, "value": v})
        if f.value and not calculated:
            tries = [f.value(rng, self.known, file, place) for _ in range(20)]
            here = [c | {"value": v} for v in tries if v is not None and far_from(value, v) and not colors.counts(v, value) and not colors.counts(value, v)]
        return self.one_of(here, near)

    def one_of(self, here: list[Row], near: list[Row]) -> Row:
        """Something else at the same place, or the same at another one. How much the picture changes is not known yet."""
        if not here and not near:
            raise Bad("no other detail")
        return plain(self.rng.choice(here if here and (not near or self.rng.random() < VALUE) else near))

    def turn(self, kind: str, moment: str, least: int = 0, going_on: bool = False, others: tuple[list[Row], ...] = ()) -> Row:
        """What is wanted after the line, and when it is said: not before so many changes are finished, and with exactly these only if the computer is `going_on` with something new. Whoever does what is in the `others` has not listened."""
        rng, some, old = self.rng, self.some, self.old
        sizes = [sum(map(len, some[:n])) for n in range(len(some) + 1)]
        moments = [n for n in {"begun": [0], "back": [*range(1, len(some) + 1)], "done": [len(some)]}.get(moment, [*range(1, len(some))]) if sizes[n] > least or sizes[n] == least and (going_on and n < len(some) or not others)]
        if not moments:
            raise Bad("too few changes")
        n = rng.choice(moments)
        done, left, everything = [i for u in some[:n] for i in u], [i for u in some[n:] for i in u], [*range(len(old))]
        how, new, off, later = "", [], [], bool(some[n + 1 :])
        wrong = some[n - 1] if n < 2 or rng.random() >= EARLIER else rng.choice(some[: n - 1])
        if kind == "drop":
            ways = {"back": ["back"] * (len(some) > 1) + ["back_rest"] * bool(left and n > 1), "begun": ["one"] * 2 * later + ["only"] * (len(some) > 2), "stays": ["rest"] * 3 + ["one"] * later}[moment]
            if not ways:
                raise Bad("too few changes")
            how = rng.choice(ways)
            off = {"rest": left, "one": rng.choice(some[n:] or [[]]), "only": [i for u in some[1:] for i in u], "back": wrong, "back_rest": some[n - 1] + left}[how]
        elif kind == "switch":
            how = rng.choice({"back": ["all_back"] * (1 if left else 2) + ["one_back"] * 2 * (len(some) > 1), "begun": ["all"] * 6 + ["one"] * 4 * later, "stays": ["stays", *["one"] * later]}[moment])
            off = {"all": everything, "all_back": everything, "stays": left, "one": rng.choice(some[n:] or [[]]), "one_back": wrong}[how]
            keep = [c for i, c in enumerate(old) if i not in off]
            new = [self.fresh(keep, old[(left or done)[0 if left else -1]], not any(i > max(off) for i in everything if i not in off), old[off[0]])]
        elif kind == "correct":
            single = [u[0] for u in ([wrong] if moment == "back" else [some[n]] * 3 + some[n + 1 :]) if len(u) == 1]
            if not single:
                raise Bad("no other detail")
            off, how = [rng.choice(single)], "back" if moment == "back" else ""
            new = [self.corrected(old[off[0]], [c for j, c in enumerate(old) if j != off[0]])]
        elif kind == "cancel":
            if moment == "stays":
                raise Bad("what is finished may stay")
            off, how = everything, "back" if done else ""
        elif kind == "add":
            new = [self.fresh(old, old[left[0] if left else -1], True)]
        else:
            how = "yes" if rng.random() < 0.4 else rng.choice(("aside", "remark"))
        gone = [i for i in done if i in off]
        same = kind == "correct" and new[0]["place"] == old[off[0]]["place"]
        over = gone if same and gone and self.replaces(old[off[0]], new[0]) else []
        undo = [i for i in gone if i not in over]
        if len(undo) > UNDONE or any(self.lasting(old[i]) or old[i]["file"] != old[undo[-1]]["file"] for i in undo):
            raise Bad("it cannot be taken back")
        if any(self.leans(j, i) for i in off for j in everything if j > i and j not in off):
            raise Bad("the rest is about what is off")
        if any(plain(c) in map(plain, [*old, *(x for some in others for x in some)]) for c in new):
            raise Bad("nothing new")
        back = self.by_hand(undo, done)
        final = [old[i] for i in done if i not in off] + (new if kind != "add" and gone else [])
        for i in left:
            final += [old[i]] if i not in off else new if kind != "add" and not gone and i == min(off) else []
        final += new if kind == "add" else []
        goal = self.goal([*old, *(c for some in others for c in some)], final)
        before = [old[i] for i in done]
        if back and not self.passes(goal, [*before, *back, *final[len(done) - len(gone) :]]):
            raise Bad("it is not as before when it is put back by hand")
        # Whoever does what is right as well at the same place has listened, because there is room for one of them only.
        if any(self.passes(goal, some) for some in others) or kind != "nothing" and any(some != final and self.passes(goal, some) for some in [old, before, *([] if same else [[*old, *new], [*before, *new]])]):
            raise Bad("somebody who does not listen gets the same")
        line = {"kind": kind, "how": how, "when": {"done": len(done), "into": bool(left) and (sizes[n] == least and going_on or rng.random() < INTO)}, "undo": undo, "off": off, "changes": final, "goal": goal}
        line |= ({"over": over} if over else {}) | ({"back": back} if back else {})
        if any(c["function"].startswith("formula") for c in new):
            line["asked"] = self.task.get("asked", "formula") if kind == "correct" else rng.choice(("formula", "result"))
        return line

    def again(self, line: Row, kind: str, moment: str) -> Row:
        """A second change of mind, about what holds after the first one."""
        done, begun = line["when"]["done"], line["when"]["into"]
        kept = done - len(line["undo"]) - len(line.get("over", ()))
        next_one = line["changes"][kept] if kept < len(line["changes"]) else None
        out = type(self)(self.picker, after(self.task, line)).turn(kind, moment, kept, next_one is not None and not line["undo"] and not (begun and next_one == self.old[done]), (self.old,))
        if "back" in line and "back" not in out and any(i < kept for i in out["undo"]):
            raise Bad("a key would first take back what was put back by hand")
        return out

    def goal(self, ever: list[Row], final: list[Row]) -> Row:
        parts, typed = [], []
        for path in dict.fromkeys(c["file"] for c in [*ever, *final]):
            mine = [c for c in final if c["file"] == path]
            changes = [{k: v for k, v in c.items() if k != "app"} for c in mine]
            part = self.picker.judged(APPS[self.known["files"][path]["kind"]], path, changes)[0] if changes else {"file": path, "ways": [[]]}
            for c, seen in zip(mine, changes):
                if c not in self.old and "alters" in seen:
                    c["alters"] = seen["alters"]
            typed += part.pop("typed", [])
            parts.append(part)
        return (parts[0] if len(parts) == 1 else {"parts": parts}) | ({"typed": typed} if typed else {})

    def passes(self, goal: Row, changes: list[Row]) -> bool:
        """Whether somebody who does only this would have met the goal."""
        for part in goal.get("parts", [goal]):
            steps = [s for c in changes if c["file"] == part["file"] for s in self.picker.steps_for(part["file"], c)]
            now = self.picker.after(part["file"], steps)
            if not any(reached(now, self.picker.after(part["file"], way)) for way in part["ways"]):
                return False
        return True


class Moves(Turner):
    """The same for the file manager. `confirm` says what of it asks whether something may go for good when it is taken back."""

    def turn(self, *how: Any) -> Row:
        line = super().turn(*how)
        asks = [i for i in line["undo"] if self.old[i]["function"].startswith(("view.new-folder", "view.copy"))]
        return line | ({"confirm": asks} if asks else {})

    def lasting(self, c: Row) -> bool:
        return c["function"] not in TAKEN_BACK

    def replaces(self, first: Row, second: Row) -> bool:
        """Whatever has another name now or is somewhere else just goes on from there."""
        return first["function"].split()[0] in ("view.rename", "view.cut")

    def away(self, c: Row) -> list[Row]:
        (does, _, what), out = c["function"].partition(" "), []
        for path in map(PurePosixPath, files.meant(c["place"])):
            if does == "view.move-to-trash":
                function, now, value, says = "view.restore-from-trash", path, None, "in the trash"
            elif does == "view.rename":
                function, now, value, says = c["function"], path.with_name(c["value"] + path.suffix * (what != "folder")), path.name if what == "folder" else path.stem, f"called “{c['value']}”"
            elif does == "view.cut":
                function, now, value, says = c["function"].removesuffix(" several"), PurePosixPath(c["value"]) / path.name, str(path.parent), f"in the folder “{c['value']}”"
            else:
                raise Bad("nobody puts it back by hand")
            out.append({"function": function, "place": {"kind": files.BY_ID[function].what, "path": str(now), "says": f"“{path.name}”, which is {says} now"}, "value": value, "app": "files", "file": None})
        return out

    def leans(self, j: int, i: int) -> bool:
        paths, c = files.touched(self.known, self.old), self.old[j]
        action = files.BY_ID[c["function"]]
        return bool(paths[i] & (paths[j] | ({c["value"]} if action.given.startswith("the path") else {c["place"]["path"]} if action.what == "folder" else set())))

    def fresh(self, keep: list[Row], here: Row, last: bool, instead: Row | None = None) -> Row:
        rng, known, old = self.rng, self.known, self.old
        paths = {p for some in files.touched(known, old) for p in some}
        paths |= {c["value"] for c in old if files.BY_ID[c["function"]].given.startswith("the path")}
        some = [files.BY_ID[id] for id in INSTEAD]
        if instead and rng.random() < SAME_PLACE and instead["place"]["kind"] != "folder" and "also" not in instead["place"] and not any({*files.meant(instead["place"])} & p for c, p in zip(old, files.touched(known, old)) if c in keep):
            place = instead["place"]
            some = [a for a in some if a.what == place["kind"] and a.id != instead["function"]]
            if not some:
                raise Bad("nothing else to do with it")
            action = rng.choices(some, [a.weight for a in some])[0]
            value = action.value(rng, known, files.meant(place)[0]) if action.value else None
            if action.value and value is None:
                raise Bad("no value")
            change = {"function": action.id, "place": place, "value": value}
        else:
            change = self.picker.at_home(known, rng.choices(some, [a.weight for a in some])[0], tuple(paths))
        return change | {"app": "files", "file": None}

    def corrected(self, c: Row, others: list[Row]) -> Row:
        rng, known, action, place, value = self.rng, self.known, files.BY_ID[c["function"]], c["place"], c["value"]
        there = files.paths(known)
        if "also" in place or action.id not in INSTEAD or not all(p in there for p in files.meant(place)):
            raise Bad("no other detail")
        to = action.given.startswith("the path")
        last = lambda v: PurePosixPath(v).name if to else v
        tries = [action.value(rng, known, files.meant(place)[0]) for _ in range(20)] if action.value else []
        here = [c | {"value": v} for v in tries if v and far_from(last(value), last(v))]
        taken = {p for some in files.touched(known, others) for p in some}
        near = [p for p in files.places(known) if p["kind"] == place["kind"] and PurePosixPath(files.meant(p)[0]).parent == PurePosixPath(files.meant(place)[0]).parent and not {*files.meant(p)} & {*files.meant(place), *taken}] if action.what != "folder" else []
        # Where it goes there may be something with this name already.
        near = [c | {"place": p} for p in near if not {k.partition(" ")[2] for k, now in files.outcome(known, action, p, value).items() if now is not None and k.startswith("files ")} & {*there} and not (to and any(value == m or value.startswith(f"{m}/") for m in files.meant(p)))]
        return self.one_of(here, near)

    def goal(self, ever: list[Row], final: list[Row]) -> Row:
        typed = [c["value"] for c in final if files.BY_ID[c["function"]].typed]
        way = files.after_all(self.known, final)
        if way is None or len({*typed}) < len(typed):
            raise Bad("the changes get in each other's way")
        return {"ways": [way]} | ({"typed": typed} if typed else {})

    def passes(self, goal: Row, changes: list[Row]) -> bool:
        return self.changed(files.after_all(self.known, changes)) in map(self.changed, goal["ways"])

    def changed(self, way: Row | None) -> Row | None:
        """Without what is as it was at the start: what has come back to its place, and what was somewhere on the way only."""
        there = {f"files {p}" for p in files.paths(self.known)} | {f"trash {p}" for p in self.known["trash"]}
        back = [k for k, now in (way or {}).items() if k in there and now == {"as": k.partition(" ")[2]}]
        return way and {k: now for k, now in way.items() if k not in back and not (k in there and now == "folder") and not k.startswith(tuple(f"{b}/" for b in back)) and (now is not None or k in there)}


class Settings(Turner):
    """The same for the settings of the computer."""

    def switch(self, c: Row) -> switches.Switch:
        return switches.BY_ID["settings", c["function"]]

    def now(self, s: switches.Switch) -> str:
        return s.now(self.task["start"].get("settings", {}))

    def lasting(self, c: Row) -> bool:
        """What it was before stands beside its name, if it is one of the choices."""
        s = self.switch(c)
        return self.now(s) not in s.options or s.name in SLIDERS

    def replaces(self, first: Row, second: Row) -> bool:
        return True

    def away(self, c: Row) -> list[Row]:
        return [c | {"value": self.now(self.switch(c))}]

    def by_hand(self, undo: list[int], done: list[int]) -> list[Row]:
        return [c for i in undo for c in self.away(self.old[i])]

    def leans(self, j: int, i: int) -> bool:
        return False

    def free(self, but: list[Row], like: switches.Switch) -> list[switches.Switch]:
        """The switches in the same window that none of these changes is about."""
        keys, names = {k for c in but for k in self.switch(c).keys}, {self.switch(c).name for c in but}
        return [s for s in switches.SWITCHES if s.app == "settings" and (s.at == "nautilus") == (like.at == "nautilus") and s.daily and not s.left_out and s.name not in switches.LAST and s.id not in self.picker.kept_out.get("settings", ())
                and not s.keys & keys and not any({s.name, name} in switches.APART for name in names)]

    def fresh(self, keep: list[Row], here: Row, last: bool, instead: Row | None = None) -> Row:
        like = self.switch(here)
        some = self.free(self.old, like)
        near = [s for s in some if s.page == like.page]
        if not some:
            raise Bad("no other switch")
        s = self.rng.choice(near if near and self.rng.random() < 0.6 else some)
        return {"function": s.id, "place": s.place, "value": self.rng.choice([o for o in s.options if o != self.now(s)]), "app": "settings", "file": None}

    def corrected(self, c: Row, others: list[Row]) -> Row:
        s = self.switch(c)
        other = [x for x in self.free([c, *others], s) if x.page == s.page and c["value"] in x.options and self.now(x) != c["value"]]
        return self.one_of([c | {"value": o} for o in s.options if o not in (c["value"], self.now(s))], [c | {"function": x.id, "place": x.place} for x in other])

    def goal(self, ever: list[Row], final: list[Row]) -> Row:
        return {"ways": [switches.goal([(self.switch(c), c["value"]) for c in final])]}

    def passes(self, goal: Row, changes: list[Row]) -> bool:
        """The last choice counts, and none at all if it is as it was at the start."""
        chosen = {s.id: (s, c["value"]) for c in changes for s in [self.switch(c)]}
        return switches.goal([(s, value) for s, value in chosen.values() if value != self.now(s)]) in goal["ways"]


def turner(picker: Picker, task: Row) -> Turner:
    apps = {app for app, _ in (about(task, c) for c in task["changes"])}
    if apps <= {*APPS.values()}:
        return Turner(picker, task)
    if apps == {"files"}:
        return Moves(picker, task)
    if apps == {"settings"}:
        return Settings(picker, task)
    raise Bad("too many programs")


def plain(change: Row) -> Row:
    """A change without how much of the picture it alters."""
    return {k: v for k, v in change.items() if k != "alters"}


def after(task: Row, line: Row) -> Row:
    """What is asked for from this line on, as a task of its own."""
    old = full(task)
    pair = [line["changes"].index(old[n]) for n in together(task) if old[n] in line["changes"]]
    kept = {k: v for k, v in task.items() if k not in ("together", "changes")}
    several = {"app": "several"} if len({c["file"] for c in line["changes"]}) > 1 else {}
    said = {"request": f"{task['request']}” A little later the same person said: “{line['text']}"} if "text" in line else {}
    gone = [x for x, u in zip(notes(task).split("\n"), units(task)) if old[u[0]] not in line["changes"]]
    return kept | several | said | {"changes": line["changes"], "gone": gone} | {k: line[k] for k in ("asked",) if k in line} | ({"together": pair} if len(pair) == 2 else {})


def part_of(task: Row, line: Row, changes: list[Row], front: str | None) -> Row:
    """These changes as a task of their own, for somebody who has this file on the screen."""
    asked = {"asked": line["asked"]} if "asked" in line and any(c["function"].startswith("formula") for c in changes) else {}
    whole = {"functions": [c["function"] for c in changes], "changes": changes, "what": "table work"} | asked
    if front is None:
        return whole | {"app": changes[0]["app"], "goal": {}, "start": {k: v for k, v in task["start"].items() if k in ("trash", "settings")}}
    return whole | {"app": "several" if {c["file"] for c in changes} - {front} else changes[0]["app"], "goal": {"file": changes[0]["file"]}, "start": {"open": [{"file": front, "at": {}}]}}


def come(old: list[Row], line: Row) -> list[Row]:
    return [c for c in line["changes"] if c not in old]


def far(task: Row, line: Row, listing: list[str]) -> str:
    """How far the computer is, with these words for each of the things that were asked for."""
    count = sum(u[-1] < line["when"]["done"] for u in units(task))
    done, left = listing[:count], listing[count:]
    out = [TURN["gone"].format(things="\n".join(task["gone"]))] if task.get("gone") else []
    out.append(TURN["all_done" if not left else "some_done"].format(things="\n".join(done)) if done else TURN["none_done"])
    return "\n".join([*out, *([TURN["to_come"].format(things="\n".join(left))] if done and left else []), *([TURN["into"].format(thing=left[0].removeprefix("- "))] if line["when"]["into"] else [])])


def heard(task: Row, line: Row, old: list[Row], known: Row, front: str | None, said: str, reader: Model, picker: Picker) -> str:
    """Why the line is no good, or nothing. The reading model says what it does to the request, and what is new."""
    new, kind = come(old, line), line["kind"]
    whole = part_of(task, line, [*old, *new], front)
    listing, one, where = answers(whole, known)
    numbered = [f"{n}. {x.removeprefix('- ')}" for n, x in enumerate(notes(task).split("\n"), 1)]
    # What is off has fields of its own, because otherwise it is listed among what is new.
    form = record(sounds=SOUNDS, means={"enum": [*MEANS.values()]}, numbers=listed({"enum": [*range(1, len(numbered) + 1)]}, 0, len(numbered)), finished={"enum": ["undone", "kept", "unsaid"]}, new=listed(one, 0, 4))
    prompt = TURN["read"].format(changes=listing, where=where, contents=computer(known, whole), request=task["request"], things="\n".join(numbered), far=far(task, line, numbered), line=said)
    got = ask(reader, SAY["reader"], prompt, form, 0.0, 0, HEARD)
    means = next(k for k, v in MEANS.items() if v == got["means"])
    if got["sounds"] in ("odd", "wrong") and line["how"] not in ("aside", "remark"):
        return {"odd": "some words in it do not fit together", "wrong": "something that it says about a thing is not so"}[got["sounds"]]
    if kind in ("nothing", "add") and means != {"nothing": "nothing", "add": "more"}[kind]:
        return f"somebody who hears it takes it for something else ({got['means']})"
    more = [a for a in got["new"] if not puts_back(a, line, old, new, known | {"trash": task["start"].get("trash", [])})]
    if not new:
        return "it asks for something new" if any(a["change"] != "open" for a in more) else ""
    part = part_of(task, line, new, front)
    return "; ".join(misread(known, part, {"sounds": got["sounds"], "changes": more}, lambda c, formula: picker.right_formula(part, c, formula)))


def puts_back(a: Row, line: Row, old: list[Row], new: list[Row], known: Row) -> bool:
    """Whether an answer only names what becomes of something that is off, as if that were a wish of its own."""
    off = [old[i] for i in line["off"]]
    if not off:
        return False
    if any(c["app"] in SWITCHED for c in off):
        return a["change"] in {c["function"] for c in off} - {c["function"] for c in new}
    if any(c["app"] != "files" for c in off):

        def back(c: Row) -> bool:
            # A tab gets its old name again, and a place is without what was given to it, or as it was.
            tab, value = c["place"]["at"][0].get("sheet", ""), a.get("value", "")
            had = [str(x["value"]["value"] if isinstance(x["value"], dict) else x["value"]) for x in line.get("back", ()) if x["function"] == c["function"] and x["value"]]
            return norm(value) == norm(tab) if c["function"] == "RenameTable" else a["tab"] == tab and (FUNCTIONS[c["app"], c["function"]].value is None or not value or norm(value) in map(norm, had) or bool(re.search(AS_BEFORE, value, re.IGNORECASE)))

        return any(a["change"] == called(c["function"]) and a["file"] == c["file"] and back(c) for c in off) and a["change"] not in {called(c["function"]) for c in new}
    paths, path = files.touched(known, old), a["file"].strip("/ ")
    names = lambda some: {x for p in some for x in (p, PurePosixPath(p).name, PurePosixPath(p).stem)}
    ways = {i: old[i]["function"].split()[0] for i in line["off"]}
    return any(a["change"] in (called(way), called(BACK_WITH.get(way, way))) and path in names(paths[i]) for i, way in ways.items()) and not any(called(c["function"]) == a["change"] and path in names(files.meant(c["place"])) for c in new)


def spot(c: Row) -> tuple[Any, Any]:
    """Where a change is made, whatever is changed there."""
    return c["file"], c["place"].get("at") or c["place"].get("path") or c["function"]


def elsewhere_back(to: str, gone: list[Row]) -> bool:
    """Whether these words for where something goes back to name another place than the one where it was, or another name than it had."""
    was = [PurePosixPath(p) for c in gone for p in files.meant(c["place"])]
    return bool(norm(to)) and not any(named_folder(x, to) or re.search(CALLED.get(x, "$^"), to, re.IGNORECASE) for p in was for x in (*(p.parent.parts or ("",)), p.stem))


def becomes(task: Row, line: Row, old: list[Row], known: Row, front: str | None, said: str, *models: Model) -> str:
    """What one of the models understands in another way when it is asked about every single thing: whether it holds, whether what is finished has to be taken back, and where to."""
    some, listing, done = units(task), notes(task).split("\n"), line["when"]["done"]
    state = lambda u: "finished" if u[-1] < done else "the computer has just begun with it" if line["when"]["into"] and u[0] == done else "not finished yet"
    things = "\n".join(f"{n}. {x.removeprefix('- ')} [{state(u)}]" for n, (x, u) in enumerate(zip(listing, some), 1))
    moved = [old[i] for i in line["undo"] if old[i]["app"] == "files"]
    chosen = {f"again_{n}": c for n, u in enumerate(some, 1) for c in line.get("back", ()) if c["app"] == "settings" and u[0] in line["undo"] and c["function"] == old[u[0]]["function"]}
    prompt = "\n".join([TURN["each"].format(contents=computer(known, part_of(task, line, [*old, *come(old, line)], front)), request=task["request"], things=things, line=said), *([TURN["back_to"]] if moved else []), *([TURN["again"]] if chosen else [])])
    form = record(wants=text(200), **{f"thing_{n}": {"enum": ["stays", "back", "wanted", "off", "other", "unclear"]} for n in range(1, len(some) + 1)}, **({"back_to": text(120)} if moved else {}), **{k: {"enum": [*switches.BY_ID["settings", c["function"]].options, "not named"]} for k, c in chosen.items()})

    def right(u: list[int]) -> set[str]:
        if u[0] not in line["off"]:
            return {"stays", "wanted"}
        # Something else about the same place may be heard as the same wish in another way.
        other = {"other"} if line["kind"] == "correct" or any(spot(c) == spot(old[u[0]]) for c in come(old, line)) else set()
        return other | ({"back"} if u[0] in line["undo"] and line["kind"] != "correct" else {"back", "off"})

    for model in models:
        got = ask(model, SAY["reader"], prompt, form, 0.0, 1, HEARD)
        for n, u in enumerate(some, 1):
            if got[f"thing_{n}"] not in right(u):
                return f"it is not clear what becomes of this: {listing[n - 1].removeprefix('- ')} (understood: {got[f'thing_{n}']})"
        if moved and elsewhere_back(got["back_to"], moved):
            return f"it goes back to where it was before, and nowhere else (understood: {got['back_to']})"
        if wrong := next((k for k, c in chosen.items() if got[k] not in (c["value"], "not named")), ""):
            return f"it was “{chosen[wrong]['value']}” before, and nothing else (understood: {got[wrong]})"
    return ""


def opening(kind: str, how: str, lang: str, words: dict[str, list[str]], rng: random.Random) -> tuple[str, bool | None]:
    """The first words, or none, and whether the word stop has to be there."""
    if kind not in STOPPING:
        some = words["more"] if kind == "add" else words["off"] if how == "aside" else []
        return (rng.choice(some) if some and rng.random() < (0.6 if kind == "add" else 0.3) else ""), None
    how = rng.random()
    return (rng.choice(words["stop" if how < STOP else "off"]) if how < EARLY else ""), how < STOP


def say(task: Row, line: Row, picker: Picker, writer: Model, reader: Model, words: dict[str, list[str]], rng: random.Random) -> Row:
    """Has the line written, and written again until the reading model understands exactly what was meant."""
    known, lang, kind, how = picker.known, picker.known["lang"], line["kind"], line["how"]
    old = full(task)
    new, now = come(old, line), min(line["when"]["done"], len(old) - 1)
    front = old[now]["file"]
    part = part_of(task, line, new, front) if new else None
    if part and (why := pointless(part, known, reader, writer)):
        raise Bad(f"nobody would want it: {why}")
    contents = computer(known, part_of(task, line, [*old, *new], front))
    listing = notes(task).split("\n")
    of = lambda some: "\n".join(x for x, u in zip(listing, units(task)) if u[0] in some)
    # Where there is only room for one of them, some name the right one and nothing else.
    only = kind == "correct" and spot(new[0]) == spot(old[line["off"][0]]) and rng.random() < ONLY and turner(picker, task).replaces(old[line["off"][0]], new[0])
    elsewhere = kind == "correct" and bool(line["undo"]) and spot(new[0]) != spot(old[line["off"][0]])
    how = "only" if only else "unsaid" if elsewhere and rng.random() < UNSAID else how
    first, stop = ("", False) if only else opening(kind, how, lang, words, rng)
    typed = [t for c in new if c["app"] == "files" and files.BY_ID[c["function"]].typed or c["app"] in APPS.values() and FUNCTIONS[c["app"], c["function"]].typed for t in (c["value"]["typed"] if isinstance(c["value"], dict) else [c["value"]])]
    rules = made_clear(part, known) if part and kind != "correct" else []
    rules += [SAY["exact"].format(words=", ".join(map(str, typed)))] if typed else []
    if first:
        rules.append(TURN["first"].format(words=first))
    elif kind in STOPPING and not only:
        rules.append(TURN["late"])
    if stop is not None:
        rules.append(TURN["with_stop" if stop else "without_stop"].format(word={"en": "stop", "zh": "停"}[lang]))
    if any(c["file"] and known["files"][c["file"]].get("names") for c in old):
        rules.append(SAY["no_people"])
    what = TURN["what"][f"{kind}_{how}" if how else kind].format(old=of(line["off"]), new=notes(part) if part else "", about=rng.choice(TURN["about"]))
    style, problems, seen = rng.choice(TURN["styles"]), [], []
    for n in range(TRIES):
        again = [SAY["again"].format(why="; ".join(dict.fromkeys(p.split(" (understood")[0] for p in problems)))] if problems else []
        prompt = TURN["say"].format(job=known["me"]["job"] or "an office worker", request=task["request"], far=far(task, line, listing), what=what, rules="".join(f"{r}\n" for r in dict.fromkeys([*rules, *again])), style=style)
        said = ask(writer, TURN["write"].format(language=LANGUAGES[lang]), prompt, record(request=text(300, 1)), 0.9, rng.randrange(1 << 30))["request"]
        said = re.sub("[“”\"]", "", said).strip()
        # A model that has something to mend often forgets with which words it had to begin.
        clear = lambda model: becomes(task, line, old, known, front, said, model) if kind != "nothing" else ""
        # The model that is quicker to ask comes first.
        if why := unsaid(said, lang, line, first if n < 2 else "", bool(first) if first or n < 3 else None, stop, typed, task["request"]) or repeated(said, task["request"]) or brought(said, lang, [old[i] for i in line["undo"]]) or (elsewhere and not re.search(WRONG[lang], said, re.IGNORECASE) and "nothing tells that the first one was wrong and has to be taken back") or (how == "unsaid" and re.search(BACK[lang], said, re.IGNORECASE) and "it speaks of putting something back, and this time nobody says that") or next((w for c in new if (w := misplaced(c["place"], said, kind))), "") or (kind == "correct" and new[0]["app"] in APPS.values() and spot(new[0]) != spot(old[line["off"][0]]) and nameless(new[0]["place"], said, lang)) or once_more(task, part, said) or (read_out(said, [*old, *new]) and "it reads out the notes, and nobody speaks like that") or unspoken(known, contents, [w for w in (first, *map(str, typed)) if w], said) or garbled([*old, *new], known, said) or (part and (unnamed(part, known, said) or slip(part | {"what": "a line"}, known, said) if kind != "correct" else "")) or clear(writer) or heard(task, line, old, known, front, said, reader, picker) or clear(reader):
            problems.append(why)
            seen.append(f"{said} -> {why}")
            continue
        return {"text": said, "tries": n + 1, "opening": first}
    raise Bad("nobody understands it:" + "".join(f"\n        {x}" for x in seen))


def read_out(said: str, changes: list[Row]) -> bool:
    """Whether half a sentence of the notes stands in it."""
    words = lambda x: re.findall(r"[^\W\d_]+|§", x.casefold())
    here = f" {' '.join(words(said))} "
    for c in changes:
        if c["app"] in SWITCHED:
            continue
        told = words(files.BY_ID[c["function"]].does.format(value="§") if c["app"] == "files" else does(FUNCTIONS[c["app"], c["function"]], dict.fromkeys(c["value"], "§") if isinstance(c["value"], dict) else "§"))
        if any("§" not in told[n : n + 6] and f" {' '.join(told[n : n + 6])} " in here for n in range(len(told) - 5)):
            return True
    return False


def once_more(task: Row, part: Row | None, said: str) -> str:
    """Why nobody would say it who has let go of something before, or nothing."""
    names = lambda some: {norm(re.sub(r"\.\w{2,4}$", "", w)) for x in some for w in re.findall("“([^”]+)”", x)}
    here = "\n".join(names([notes(task), *([notes(part)] if part else [])]))
    off = next((w for w in sorted(names(task.get("gone", ()))) if len(w) > (1 if chinese(w) else 3) and w not in here and w in norm(said)), "")
    return f"it speaks once more of what has been off since before (“{off}”)" if off else ""


def shares(said: str, request: str) -> bool:
    """Whether words that are not for the computer are about its work all the same."""
    if chinese(said):
        said, request = norm(said), norm(request)
        return any(said[n : n + 3] in request for n in range(len(said) - 2))
    words = lambda x: {w for w in re.findall(r"[^\W\d_]{5,}", x.casefold()) if w not in ("please", "could", "would", "there", "their", "about", "which", "where", "these", "those", "first", "after", "before", "right", "again")}
    return bool(words(said) & words(request))


def unsaid(said: str, lang: str, line: Row, first: str, early: bool | None, stop: bool | None, typed: list[Any], request: str) -> str:
    """What is wrong with the words themselves, or nothing."""
    kind, size = line["kind"], len(re.findall(r"[\u4e00-\u9fff]|[^\W_\u4e00-\u9fff]+", said))
    if kind in ("nothing", "add") and re.match(HALT[lang], said, re.IGNORECASE):
        return "it sounds at first as if the work had to end"
    if line["how"] in ("aside", "remark") and shares(said, request):
        return "it is about the work on the screen"
    if kind in STOPPING and re.search(AGAIN[lang], said, re.IGNORECASE):
        return "it sounds as if everything had to be done once more"
    if kind in STOPPING and not line["undo"] and not (line["when"]["into"] and line["when"]["done"] in line["off"]) and re.search(BACK[lang], said, re.IGNORECASE):
        return "it speaks of something that has to be taken back, and nothing has"
    if kind == "switch" and not re.search(OFF[lang], said, re.IGNORECASE):
        return "it sounds like one thing more, and nothing tells that something is off"
    if kind == "cancel" and re.search(FINE[lang], said, re.IGNORECASE):
        return "it sounds as if this were all right as it is"
    if kind == "cancel" and not re.search(NONE[lang], said, re.IGNORECASE):
        return "it does not say that nothing is wanted any more"
    if kind == "cancel" and re.search(WISH[lang], said, re.IGNORECASE):
        return "it asks for something, and nothing is wanted any more"
    if kind in STOPPING and re.search(RIGHT[lang], said, re.IGNORECASE):
        return "it says that something was right"
    if re.search(TAKEN_TWICE, said):
        return "it takes something back twice"
    if line["undo"] and re.search(KEEP[lang], said, re.IGNORECASE):
        return "it says that something is not to be put back"
    if line["undo"] and kind == "drop" and re.search(LEAVE[lang], said, re.IGNORECASE) and not re.search(BACK[lang], said, re.IGNORECASE):
        return "it is done already, and it sounds as if it could stay as it is now"
    if any(c["app"] == "settings" and c["value"] != switches.BY_ID["settings", c["function"]].default for c in line.get("back", ())) and re.search(USUAL[lang], said, re.IGNORECASE):
        return "what it was before is not what it is for most people"
    if size > LONGEST[lang] * (MORE if kind == "switch" else 1):
        return "far too long for somebody who breaks in"
    if first and not norm(said).startswith(norm(first)[:2] if lang == "zh" else norm(first.split()[0])):
        return f"the first words are not “{first}”"
    if not first and early is not None and kind in STOPPING and bool(re.match(EARLY_WORDS[lang], said, re.IGNORECASE)) != early:
        return "the first words do not tell that something is off" if early else f"it begins with “{' '.join(said.split()[:2]) if lang == 'en' else said[:3]}”, which tells at once that something is off, and not with the thing itself or with a reason"
    if stop is not None and bool(re.search(STOP_WORD[lang], said, re.IGNORECASE)) != stop:
        return f"the word {'stop' if lang == 'en' else '停'} {'is missing' if stop else 'occurs'}"
    missing = [str(t) for t in typed if norm(str(t)) not in norm(said)]
    return f"these words are missing: {', '.join(missing)}" if missing else ""


def repeated(said: str, before: str) -> str:
    """Why nobody would say it who has been heard already, or nothing."""
    long = lambda x: len(norm(x)) >= 8 if chinese(x) else len(x.split()) >= 5
    parts = lambda words: {norm(x): x.strip() for x in re.split(r"[,.;!?，。；！？“”]", words) if long(x) and not re.match(r"\s*(in|on|under|from)\b", x, re.IGNORECASE)}
    again = parts(said).keys() & parts(before).keys()
    return f"these words have been said before: {parts(said)[min(again)]}" if again else ""


def brought(said: str, lang: str, gone: list[Row]) -> str:
    """Why nobody would say it who wants something to go that was only just put in or on, or nothing."""
    looks = [PUT_ON[c["function"]][lang] if c["function"] in PUT_ON else re.escape(c["value"]) for c in gone if c["function"] in PUT_ON or c["function"].startswith(("FontDialog", "FormatCellDialog")) and isinstance(c["value"], str)]
    asked = any(ADDS.match(c["function"]) for c in gone) and re.search(BROUGHT[lang], said, re.IGNORECASE) or looks and re.search(BACK_ON[lang].format(look="|".join(looks)), said, re.IGNORECASE)
    return "it asks for something back that was not there before" if asked else ""


def misplaced(place: Row, said: str, kind: str) -> str:
    """Why these words do not find a place that is new, or nothing."""
    if place["kind"] == "paragraph" and re.search(r"第[一二三四五六七八九十\d]+点|\b\w+ (bullet|point)\b", said, re.IGNORECASE):
        return "it is a paragraph and not a point of a list"
    if kind != "correct" and "columns “" in place["says"] and ":" in place["at"][0].get("cells", ""):
        heads = re.findall("“(.*?)”", place["says"].split("columns", 1)[1])[:2]
        if not any(norm(h) in norm(said) for h in heads) and not re.search(r"\b(same|those|these) (cells|columns|ones|numbers|values)|[那这]些|同样|[那这]几|那两列", said, re.IGNORECASE):
            return "it does not say which columns are meant"
    return ""


def nameless(place: Row, said: str, lang: str) -> str:
    """Why nobody finds the place that is right instead of another one, or nothing: it has to be called by its name, or at least by the beginning of it, or by a number."""
    names = [norm(n) for n in re.findall("“([^”]+)”", re.split(r",? in the tab “|, in the file ", place["says"])[0]) if len(norm(n)) > 1]
    if not names or any(n[: max(4, len(n) // 2)] in norm(said) for n in names) or re.search(COUNTED[lang], said, re.IGNORECASE):
        return ""
    return "it does not say by a name or a number which one is right instead"


def openings(writer: Model, reader: Model, lang: str) -> dict[str, list[str]]:
    """With which words people begin, the first ones that come to the writing model. If it has to go on for long, it makes up what nobody says. Both models have to take them for what they are."""
    out, language = {}, LANGUAGES[lang]
    bare = lambda x: re.sub(r"(please|now|啊|哦|呢|呀|喽|了|啦|吧|哎|嘛|嗯)+$", "", norm(x))

    def fits(x: str, group: str) -> bool:
        words = x.casefold().replace(",", "").split()
        return chinese(x) == (lang == "zh") and len(x) <= (6 if lang == "zh" else 24) and len(words) == len({*words}) and bool(re.search(STOP_WORD[lang], x, re.IGNORECASE)) == (group == "stop") and not re.search(AGAIN[lang], x, re.IGNORECASE)

    for group in ("stop", "off", "more"):
        some: list[str] = []
        for seed in range(LISTS):
            prompt = TURN["openings"][group].format(language=language, stop={"en": "stop", "zh": "停"}[lang], taken=", ".join(some[-12:]) if seed % 2 else "nothing")
            for x in (re.sub(r"[\s.,!?，。！？…]+$", "", x.strip()) for x in ask(writer, TURN["opener"].format(language=language), prompt, record(openings=listed(text(40, 1), 10, 20)), 0.9, seed)["openings"]):
                if bare(x) and bare(x) not in map(bare, some) and fits(x, group):
                    some.append(x)
        # Words before one more thing are judged with a thing behind them.
        ends = [f"{comma}{TURN['openings']['thing'][lang]}" for comma in {"en": (", ", " "), "zh": ("，", "")}[lang]] if group == "more" else [""]
        some = [x for x in some if any(all(taken(x + end, model, language) in {"stop": ("stop",), "off": ("stop", "different"), "more": ("more",)}[group] for model in (reader, writer)) for end in ends)]
        out[group] = [x for x in some if x not in strange(some, group, reader, language) | strange(some, group, writer, language)] if some else []
    return out


def taken(words: str, model: Model, language: str) -> str:
    """What somebody who hears these words thinks at once, or nothing if hardly anybody says them."""
    got = ask(model, SAY["reader"], TURN["openings"]["taken"].format(words=words, language=language), record(thinks={"enum": ["stop", "later", "different", "more", "go on", "nothing", "odd"]}, said={"enum": ["often", "sometimes", "hardly ever"]}), 0.0, 0)
    return "" if got["said"] == "hardly ever" else got["thinks"]


def strange(words: list[str], group: str, model: Model, language: str) -> set[str]:
    """Words that a model takes for wrong at such a moment when it sees all of them side by side, whatever the order."""
    named: Counter = Counter()
    for seed in range(ORDERS):
        some = random.Random(seed).sample(words, len(words))
        prompt = TURN["openings"]["strange"].format(when=TURN["openings"]["when"][group], language=language, words="\n".join(f"{n}. {x}" for n, x in enumerate(some, 1)))
        got = ask(model, SAY["reader"], prompt, record(numbers=listed({"enum": [*range(1, len(some) + 1)]}, 0, len(some))), 0.0, seed)
        named.update({some[n - 1] for n in got["numbers"]})
    return {x for x, count in named.items() if count >= ORDERS / 2}


def pick(picker: Picker, rows: list[Row], count: int, kinds: dict[str, float] = KINDS) -> tuple[list[tuple[Row, Row, Row | None]], Counter]:
    """So many tasks with what is said later, of the kinds and at the moments there are too few of so far, and for some of them what is said after that."""
    rng, out, used, given_up = picker.rng, [], set(), Counter()
    had: Counter = Counter()

    def rare(what: str, shares: dict[Any, float]) -> Any:
        so_far, whole = sum(had[what, k] for k in shares), sum(shares.values())
        return rng.choices([*shares], [max(0.01, share / whole * (so_far + 2) - had[what, k]) for k, share in shares.items()])[0]

    def some(kinds: dict[str, float]) -> tuple[str, str, str]:
        kind = rare("kind", kinds)
        when = "change of mind" if kind in STOPPING else "other"
        return kind, when, rare(when, MOMENTS if kind in STOPPING else OTHER_MOMENTS)

    for _ in range(count):
        many = rare("lines", LINES)
        # Whoever wants nothing at all has nothing to change afterwards.
        kind, when, moment = some({k: v for k, v in kinds.items() if many == 1 or k != "cancel"})
        for _ in range(40):
            task = rng.choice(rows)
            if task["id"] in used:
                continue
            try:
                if swapped(task):
                    raise Bad("the request names things in another order than they are done")
                line = turner(picker, task).turn(kind, moment)
                second = next_line(picker, task, line, lambda: some(kinds)) if many == 2 else None
            except Bad as problem:
                given_up[f"{kind}: {str(problem)[:120]}"] += 1
                continue
            used.add(task["id"])
            had.update((("kind", kind), (when, moment), ("lines", many)))
            if second:
                had.update((("kind", second["kind"]), ("change of mind" if second["kind"] in STOPPING else "other", second.pop("moment"))))
            out.append((task, line, second))
            break
    return out, given_up


def next_line(picker: Picker, task: Row, line: Row, some: Callable[[], tuple[str, str, str]]) -> Row:
    """What is said after the first line, of the first kind that is possible then."""
    for _ in range(12):
        kind, _, moment = some()
        with suppress(Bad):
            return turner(picker, task).again(line, kind, moment) | {"moment": moment}
    raise Bad("no second change of mind")


def for_one(folder: Path, rows: list[Row], count: int, seed: int, kept_out: dict[str, set[str]], writer: Model, reader: Model, words: Row, at_once: int = 4) -> tuple[list[Row], list[str]]:
    with Office() as office, Window() as window:
        picker = Picker(folder, office, random.Random(f"{folder.name} {seed} turns"), kept_out, window=window)
        picked, given_up = pick(picker, rows, count)

        def one(some: tuple[Row, Row, Row | None]) -> tuple[Row | None, str]:
            task, *lines = some
            now, out, why = task, [], ""
            for line in filter(None, lines):
                try:
                    said = say(now, line, picker, writer, reader, words[task["lang"]], random.Random(f"{task['id']} {line['kind']} {len(out)} {seed}"))
                except Bad as problem:
                    why = f"{task['id']} {line['kind']} {line['how']}, line {len(out) + 1}: {problem}"
                    break
                out.append({"text": said["text"]} | {k: v for k, v in line.items() if k != "off"})
                now = after(now, out[-1])
            return (task | {"id": "-".join([task["id"], *(x["kind"] for x in out)]), "lines": out} if out else None), why

        with ThreadPoolExecutor(at_once) as pool:
            done = [*pool.map(one, picked)]
    return [t for t, _ in done if t], [why for _, why in done if why] + [f"{n} times: {why}" for why, n in given_up.most_common()]


def write(homes: Path, out: Path, tasks: list[Path], each: int, seed: int, writer: Model, reader: Model, kept_out: dict[str, set[str]], kept_homes: set[str], at_once: int) -> None:
    """Lines for the tasks of everybody."""
    by: dict[str, list[Row]] = {}
    for row in (json.loads(line) for path in tasks for line in path.read_text(encoding="utf-8").splitlines()):
        if not is_kept(row["contents"], kept_homes):
            by.setdefault(row["contents"], []).append(row)
    words = {lang: openings(writer, reader, lang) for lang in LANGUAGES}
    out.with_suffix(".openings.json").write_text(json.dumps(words, ensure_ascii=False, indent=1), encoding="utf-8")
    done = by_person(out, [(for_one, homes / name, rows, each, seed, kept_out, writer, reader, words) for name, rows in sorted(by.items())], at_once, "tasks with lines")
    print(dict(Counter(line["kind"] for row in done for line in row["lines"])))
