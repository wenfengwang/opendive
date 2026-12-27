"""Compares two states of a file (the facts of office.py) the way a person would: what nobody can see or hear does not count."""

import re
from typing import Any

from .colors import tone

Facts = dict[str, Any]

CELL = re.compile(r"^(sheet .*)\.([A-Z]{1,3}[0-9]+)(?:\.(\w+))?$")
LINE = re.compile(r"^(sheet .*)\.([A-Z]{1,3}|[0-9]+)\.(\w+)$")
EMPTY_CELL = ("CellBackColor", "TopBorder", "BottomBorder", "LeftBorder", "RightBorder")
# The letters of a text are compared piece by piece (portions), so what a paragraph or a shape says about all of them together adds nothing.
# Where the colors of the letters and behind them stand among what office.py says about a run of letters.
COLORED = (5, 6)
LETTERS = re.compile(r"^(?:text|slide|page|shape|Footnotes|Endnotes)\b.*\.(?:Char|Hyper|Rub|Dropcap)\w*$")
# What LibreOffice notes about a font besides its name.
FONT = re.compile(r"\.CharFont(?!Name)\w*$")
# What office.py says about every part of the words in a cell, after the words themselves.
OF_PARTS = ("CharWeight", "CharPosture", "CharUnderline", "CharColor", "CharHeight", "CharFontName", "CharStrikeout", "CharShadowed", "CharContoured")
TABLE_CELL = re.compile(r"^(text\.\d+|slide \d+\.shape \d+)\.([A-Z]+\d+)\.")
# Hundredths of a millimetre, or of a percent for the columns of a table. The dialogs know inches with two decimals, so 0.8 cm come out as 0.787.
LENGTH = re.compile(r"(?:^size|\.(?:Width|Height|\w*Margin|\w*Distance|box|separators))$")
# A slide that is deleted or moved and brought back has the same boxes under other numbers.
PLACEHOLDER = re.compile(r"PlaceHolder \d+")
CLOSE = 30
# The widths of three columns that fit their text, at nine sizes of the view between 70 and 200 percent, were at most 6 percent narrower and 10 percent wider than at 100.
ABOUT = 0.1
# Of a new picture or a new chart only what it shows counts, and in a text also the paragraph it belongs to. Where exactly it is and how large does not.
SHAPE = re.compile(r"^(.*?\b(?:shape|chart) \d+)\.(.+)$")
SHOWN = ("kind", "picture", "at", "series", "lines", "title", "subtitle", "X", "Y")
# The cell with the heading of a row of bars, as a chart names it.
HEADING = re.compile(r"^\$(?:'((?:[^']|'')+)'|([^.']+))\.\$([A-Z]+)\$(\d+)$")
# How much room a new header or footer gets depends on the way it was put in.
EDGE = re.compile(r"^(page .*\.(?:Header|Footer))(?!IsOn)\w+$")


def number(value: Any) -> bool:
    try:
        float(value)
        return True
    except (TypeError, ValueError):
        return False


def pieces(portions: list[Any]) -> list[Any]:
    """Runs of letters that look the same. Blanks and full stops go with the letters next to them, because hardly anybody sees how they look."""
    out: list[Any] = []
    for kind, words, look in portions:
        if kind == "Frame":
            continue
        if kind != "Text":
            out.append([kind, words, None if kind == "Annotation" else look])
            continue
        look = [tone(v) if n in COLORED else v for n, v in enumerate(look)]
        for part in re.findall(r"[\W_]+|[^\W_]+", words):
            last = out[-1] if out and out[-1][0] == "Text" else None
            if last and (last[2] == look or not part[0].isalnum()):
                last[1] += part
            elif last and not any(c.isalnum() for c in last[1]):
                last[1:] = [last[1] + part, look]
            else:
                out.append(["Text", part, look])
    return out


def within(cell: str, area: list[int]) -> bool:
    letters, row = re.fullmatch(r"([A-Z]+)(\d+)", cell).groups()
    column = sum((ord(x) - 64) * 26**i for i, x in enumerate(reversed(letters))) - 1
    return area[0] <= column <= area[2] and area[1] <= int(row) - 1 <= area[3]


def only_heading(facts: Facts, series: list[Any] | None) -> str | None:
    """The heading of the only row of bars in a chart, which LibreOffice makes the title of the chart by itself."""
    rows = [row for kind in series or () for row in kind[3]]
    m = HEADING.match(rows[0][0] or "") if len(rows) == 1 else None
    return facts.get(f"sheet {m[1].replace("''", "'") if m[1] else m[2]}.{m[3]}{m[4]}") if m else None


def settled(facts: Facts) -> Facts:
    """The facts that count. Of an empty cell only its background and its borders do, and of a table without any words only its size."""
    cells: dict[str, dict[str, bool]] = {}
    for name, value in facts.items():
        if m := TABLE_CELL.match(name):
            cells.setdefault(m[1], {}).setdefault(m[2], True)
            if name.endswith(".portions") and any(kind != "Text" or words.strip() for kind, words, _ in value):
                cells[m[1]][m[2]] = False
    empty = {f"{at}.": [*some] for at, some in cells.items() if all(some.values())}
    out: Facts = {f"{at}cells": some for at, some in empty.items()}
    # A pivot table counts by what it adds up, and not by where it is and by the cells that show it.
    pivots = facts.get("pivots", ())
    whole = {f"sheet {p['sheet']}" for p in pivots if p["alone"]}
    parts = {f"sheet {p['sheet']}": p["area"] for p in pivots if not p["alone"]}
    out |= {f"pivot of {p['source']}": p["fields"] for p in pivots}
    if pivots:
        facts = {k: v for k, v in facts.items() if k != "pivots" and not k.startswith(tuple(f"{sheet}." for sheet in whole))} | {"sheets": [s for s in facts["sheets"] if f"sheet {s}" not in whole]}
    for name, value in facts.items():
        if name == "pivots" or parts and (cell := CELL.match(name)) and cell[1] in parts and within(cell[2], parts[cell[1]]):
            continue
        if LETTERS.match(name) or FONT.search(name) or name.startswith(tuple(empty)):
            continue
        if name.endswith(".portions"):
            out[name] = pieces(value) if value and len(value[0]) == 3 else value
            continue
        if cell := CELL.match(name):
            text = facts.get(f"{cell[1]}.{cell[2]}", "")
            if cell[3] is None and value == "" or cell[3] == "NumberFormat" and not number(text):
                continue
            if cell[3] and text == "" and (cell[3] not in EMPTY_CELL or value in (-1, "", None) or "Border" in cell[3] and not re.search(r"Width = [1-9]", str(value))):
                continue
        if name.endswith(".title") and value and value == only_heading(facts, facts.get(f"{name.removesuffix('.title')}.series")):
            value = None
        out[name] = tone(value) if name.endswith("Color") else [tone(v) for v in value] if name.endswith(".background") and value else value
    return out


def same(name: str, a: Any, b: Any) -> bool:
    if isinstance(b, dict) and "anywhere" in b:
        # What has come into a folder of bookmarks may stand between any two of the others.
        return isinstance(a, list) and sorted(a) == sorted(b["others"] + b["anywhere"]) and [x for x in a if x not in b["anywhere"]] == b["others"]
    if isinstance(b, dict) and "names" in b:
        # A list of files may have their paths in it, and any order.
        listed = lambda some: sorted(norm(line.rstrip("/").rpartition("/")[2]) for line in some if line.strip())
        return isinstance(a, dict) and listed(a.get("text", ())) == listed(b["names"])
    if isinstance(a, dict) and isinstance(b, dict) and "text" in a and "text" in b:
        return [norm(line) for line in a["text"]] == [norm(line) for line in b["text"]]
    if isinstance(b, dict) and "about" in b:
        return number(a) and abs(a - b["about"]) <= ABOUT * b["about"]
    if name.endswith((".Name", ".LinkDisplayName")) and all(isinstance(x, str) and PLACEHOLDER.fullmatch(x) for x in (a, b)):
        return True
    if a == b:
        return True
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(same(name, x, y) for x, y in zip(a, b))
    if isinstance(a, tuple) or isinstance(b, tuple):
        # Colors. The first name of the wanted one is what was asked for.
        return (b if isinstance(b, tuple) else (b,))[0] in (a if isinstance(a, tuple) else (a,))
    return bool(LENGTH.search(name)) and isinstance(a, int | float) and isinstance(b, int | float) and abs(a - b) <= CLOSE


def norm(text: str) -> str:
    return re.sub(r"[\W_]+", "", text).casefold()


def heard(facts: Facts, typed: list[str]) -> Facts:
    """Nobody hears capitals and full stops, so a text that was typed from what was said counts as the text that was meant."""
    meant = {norm(t): t for t in typed}
    name = lambda t: meant.get(norm(t), t)

    def path(t: str) -> str:
        return "/".join(name(part) if norm(part) in meant or "." not in part else ".".join((name(part.rpartition(".")[0]), part.rpartition(".")[2])) for part in t.split("/"))

    def value(v: Any) -> Any:
        if isinstance(v, str):
            return name(v)
        return [value(x) for x in v] if isinstance(v, list) else {path(k): value(x) for k, x in v.items()} if isinstance(v, dict) else v

    sheets = {f"sheet {s}.": f"sheet {name(s)}." for s in facts.get("sheets", ()) if name(s) != s}
    start = lambda k: next((new + k[len(old):] for old, new in sheets.items() if k.startswith(old)), k)
    return {start(k) if "sheets" in facts else path(k): value(v) for k, v in facts.items()}


def differences(before: Facts, now: Facts) -> dict[str, tuple[Any, Any]]:
    """What is not the same, by name, as (before, now). Both are settled. A row or a column that only one of them mentions is empty."""
    def passing(k: str) -> bool:
        m = EDGE.match(k)
        if m and now.get(f"{m[1]}IsOn") and not before.get(f"{m[1]}IsOn"):
            return True
        m = SHAPE.match(k)
        return bool(m) and m[2] not in SHOWN and f"{m[1]}.kind" not in before and (f"{m[1]}.series" in now or f"{m[1]}.picture" in now)

    return {k: (before.get(k), now.get(k)) for k in sorted({*before, *now}) if not same(k, before.get(k), now.get(k)) and not (LINE.match(k) and (k not in before or k not in now)) and not passing(k)}


def left_behind(before: Facts, now: Facts, cells: list[str]) -> list[str]:
    """Which of these cells have words that did not get the new look of the others. LibreOffice notes a look of their own for words in some cells, for example for each part of a text with both Chinese and other letters, and these keep it when the cells get another one."""
    among, looks = {*cells}, dict[str, list[Any]]()
    for name, (_, look) in differences(before, now).items():
        if (cell := CELL.match(name)) and cell[3] in OF_PARTS and f"{cell[1]}.{cell[2]}" in among:
            looks.setdefault(cell[3], []).append(look)
    shown = lambda part, name: tone(part[1 + OF_PARTS.index(name)]) if name.endswith("Color") else part[1 + OF_PARTS.index(name)]
    return [cell for cell in cells if any(part[0].strip() and not any(same(name, shown(part, name), look) for look in new) for part in now.get(f"{cell}.portions", ()) for name, new in looks.items())]


def reached(now: dict[str, tuple[Any, Any]], goal: dict[str, tuple[Any, Any]]) -> bool:
    """Whether what is different now is all of what is to be different, and nothing else."""
    return now.keys() == goal.keys() and all(same(k, now[k][1], goal[k][1]) for k in goal)
