"""Puts an application together: one file that holds the runtime, the icons and what the model has written."""

import html
import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

HERE = Path(__file__).parent
OWN = re.compile(r"\b(function|const|let|var)\s+(icon|esc|TODAY)\b")
BRANDS = (HERE / "brands.txt").read_text(encoding="utf-8").split()
BRAND = re.compile("|".join(rf"(?<![\w-]){re.escape(name)}(?![\w-])" if name.isascii() else name for name in BRANDS))
ALSO = {other: name for name, *others in map(str.split, (HERE / "icons.txt").read_text(encoding="utf-8").splitlines()) for other in others}


class Unusable(ValueError):
    pass


OFF, STILL = re.compile(r"const OFF = (\[.*\]);[^\n]*\n"), 6


def whole(js: str) -> bool:
    return all(re.search(rf"\b{name}\s*[=(]", js) for name in ("state", "view", "act"))


def parts(answer: str) -> tuple[str, str]:
    """The CSS and the JavaScript in the answer of the model. It may give an outline first, or the JavaScript in several blocks."""
    css, js = (re.findall(rf"```(?:{name})\s*\n(.*?)```", answer, re.S) for name in ("css", "js|javascript"))
    if not css or not whole("\n".join(js)):
        raise Unusable("the answer does not have a CSS block and a JavaScript block")
    return max(css, key=len).strip(), max([code for code in js if whole(code)] or ["\n\n".join(js)], key=len).strip()


def edits(answer: str) -> list[tuple[str, str]]:
    found = re.findall(r"<{5,} FIND\n(.*?)\n?={5,}\n(.*?)\n?>{5,} END", answer, re.S)
    return [(old, new) for old, new in found if not re.search(r"^[<=>]{5,}", new, re.M)]


def brands(code: str) -> list[str]:
    """Names of real products and companies in what the model has written."""
    return [*dict.fromkeys(BRAND.findall(code))]


def edited(text: str, old: str, new: str) -> str | None:
    """The text with the change, or nothing if the lines are not there or not unique."""
    if not old.strip():
        return None
    if text.count(old) == 1:
        return text.replace(old, new)
    lines = r"\s*\n\s*".join(re.escape(line.strip()) for line in old.strip().splitlines())
    found = [*re.finditer(lines, text)]
    return text[: found[0].start()] + new.strip() + text[found[0].end():] if len(found) == 1 else None


def mended(css: str, js: str, answer: str, parses: Callable[[str], bool]) -> tuple[str, str, int, int]:
    """The code after the changes in an answer, with how many were made and left out. A change is left out if the JavaScript could not be read any more."""
    changes, made = edits(answer), 0

    def change(old: str, new: str) -> bool:
        nonlocal css, js
        if (other := edited(css, old, new)) is not None and edited(js, old, new) is None:
            css = other
            return True
        if (other := edited(js, old, new)) is not None:
            js = other
            return True
        return False

    before = css, js
    made = sum(change(old, new) for old, new in changes)
    if parses(before[1]) and not parses(js):
        css, js = before
        made = 0
        for old, new in changes:
            before = css, js
            if change(old, new):
                if parses(js):
                    made += 1
                else:
                    css, js = before
    return css, js, made, len(changes) - made


def chosen(icons: dict[str, Any], row: dict[str, Any]) -> dict[str, Any]:
    """The icons of a set under their usual names, and those that were drawn for a row of buttons in this application under their own."""
    return icons["icons"] | {name: icons["rows"][name] for names in (row.get("icon_row") or {"groups": ()})["groups"] for name in names}


def page(css: str, js: str, row: dict[str, Any], icons: dict[str, Any]) -> str:
    fields = {
        "lang": "zh-CN" if row["language"] == "zh" else "en", "title": html.escape(row["id"]), "css": css.replace("</style", ""), "code": OWN.sub(r"\1 own_\2", js).replace("</script", "<\\/script"),
        "given": json.dumps({"today": row["today"], "icons": icons, "also": ALSO}).replace("</", "<\\/"), "runtime": (HERE / "runtime.js").read_text(encoding="utf-8"),
    }
    return re.sub(r"\{(lang|title|css|code|given|runtime)\}", lambda found: fields[found[1]], (HERE / "shell.html").read_text(encoding="utf-8"))


def mark(js: str, unmarked: list[list[str]]) -> str:
    """Adds to menus and dialogs what tells that they are open over the page. They are found by their classes."""
    js = re.sub(r'(data-frame="modal")(?!\s*data-modal)', r"\1 data-modal", js)
    for name, kind in unmarked:
        first = re.escape(name.split()[0])
        js = re.sub(rf'(class="{first}(?=[ "])[^"]*")(?!\s*data-(?:popup|modal))', rf"\1 data-{kind}", js)
    return js


def still(js: str, names: list[str]) -> str:
    """Names controls that turned out not to work, so that they are greyed out."""
    found = OFF.match(js)
    names = sorted({*(json.loads(found[1]) if found else []), *names})
    return f"const OFF = {json.dumps(names)}; // greyed out\n{js[found.end():] if found else js}"


def renamed(css: str, js: str) -> str:
    """Rules that ask for a frame, although the code gives that name as a class."""
    def meant(found: re.Match[str]) -> str:
        name = found[1] or "data-frame"
        there = re.search(rf'\sdata-frame="{re.escape(name)}"' if found[1] else r'\sdata-frame[\s=>]', js)
        return f".{name}" if not there and re.search(rf'class="(?:[^"]*[\s}}])?{re.escape(name)}[\s"$]', js) else found[0]
    return re.sub(r"""\[data-frame(?:=["']?([\w-]+)["']?)?\]""", meant, css)


def improved(css: str, js: str, found: dict[str, Any]) -> list[tuple[str, str]]:
    """What a program can put right after a look: menus and dialogs without a mark, a few controls that do not work, rules under a wrong name, and texts that are cut off or can hardly be read."""
    marked = mark(js, found["unmarked"])
    if 0 < len(found["faulty"]) <= STILL:
        marked = still(marked, found["faulty"])
    rules = "".join(f"\n{rule}" for rule in found["better"] if rule not in css)
    right = renamed(css, js)
    return [each for each in dict.fromkeys([(right + rules, marked), (right, marked), (css + rules, marked), (css, marked)]) if each != (css, js)]
