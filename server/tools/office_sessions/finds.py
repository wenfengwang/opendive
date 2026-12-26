"""Makes short tasks in which one command of LibreOffice has to be found, and the right thing selected first if it is not.

A program picks the command, the file and the place. An open-weight model writes what a person would say, and another one has to find the same command
in the list of all commands of the program, and the same place, from these words alone. What they do not understand in the same way is written again.
"""

import json
import random
import re
import tomllib
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from task_maker.model import READER, WRITER, Model, listed, record, text
from ubuntu_tasks import functions, make

from .commands import plain, routes
from .kept_out import asks_for, drawable, groups, shown_paths

Row = dict[str, Any]
SAY = tomllib.loads((Path(__file__).parent / "finds.toml").read_text(encoding="utf-8"))
KIND = {"xlsx": "scalc", "docx": "swriter", "pptx": "simpress"}
LANGUAGE = {"en": "English", "zh": "Mandarin Chinese, in simplified characters"}
SELECTED = 0.15
INSERTING = ("Insert", "Form")
TRIES = 4
MOST_NAMED = 0.5
LETTERS = "ABCDEFGHIJKLMNOP"
DECKS = {"scalc": ("Styles", "Gallery", "Navigator", "Functions"), "swriter": ("Styles", "Gallery", "Navigator", "Page", "Style Inspector"), "simpress": ("Styles", "Gallery", "Navigator", "Shapes", "Slide Transition", "Animation", "Master Slides")}
SLOW_MENUS = ("File", "Help")
ENDS = ".!?。！？;；:："
NUMBERS = frozenset("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty thirty forty fifty sixty seventy eighty ninety hundred thousand million first second third fourth fifth sixth seventh eighth ninth tenth oh".split())
SMALL = frozenset("a an and as at by for from in into of on or the to with all".split())


def names(row: Row) -> tuple[str, ...]:
    return tuple(row["path"])


def label(row: Row) -> str:
    return row["path"][-1].rstrip(".")


def lead(row: Row) -> str:
    return " > ".join(row["path"])


def question(id: str, system: str, user: str, form: Row, temperature: float, seed: int, tokens: int = 600) -> Row:
    return {"id": id, "system": system, "user": user, "schema": form, "temperature": temperature, "seed": seed, "tokens": tokens}


def need(reachable: list[Row], catalog: Row) -> list[Row]:
    out = []
    for n, row in enumerate(reachable):
        known = catalog[row["app"]]["labels"].get(row["command"], {})
        kinds = {k: v for k, v in SAY["kinds"][row["app"]].items() if k in row.get("kinds", (k,))}
        about = f"LibreOffice explains it as: {plain(known['TooltipLabel'])}" if known.get("TooltipLabel") else ""
        user = SAY["need"]["user"].format(program=SAY["programs"][row["app"]], path=lead(row), about=about, kinds="\n".join(f"- {k} = {v}" for k, v in kinds.items()))
        out.append(question(f"{row['app']} {row['command']}", SAY["need"]["system"], user, record(matters={"enum": ["yes", "no"]}, things=listed({"enum": [*kinds]}, 1, min(3, len(kinds))), plain=text(200), chinese=text(40)), 0.2, n))
    return out


def real(file: Row, place: Row) -> Row | None:
    """The place in a presentation that somebody else has made. There a slide has a number for the box of its title and one for its text, or it is left alone."""
    at = place["at"][0]
    if not any("shapes" in slide for slide in file.get("slides", ())) or place["kind"] == "all slides":
        return place
    shapes = file["slides"][at["slide"]].get("shapes")
    if shapes is None or "shape" in at and shapes[at["shape"]] is None:
        return None
    return place | {"at": [at | {"shape": shapes[at["shape"]]}]} if "shape" in at else place


def named(said: str, people: Iterable[str]) -> str:
    """Whether these words name one of the people that a real file is by or about."""
    return next((name for name in people if (name in said if functions.chinese(name) else re.search(rf"\b{re.escape(name)}\b", said, re.IGNORECASE))), "")


def usable(file: Row, place: Row) -> bool:
    """Real texts have empty lines and lines with pictures or notes in them, in which words are not where their letters are counted."""
    at = place["at"][0]
    if named(place["says"] + place["holds"], file.get("names", ())):
        return False
    if "paragraphs" not in at or at["paragraphs"] == "all" or "thing" in at:
        return True
    some = file["blocks"][at["paragraphs"][0] : at["paragraphs"][1] + 1]
    return all(b.get("words") and not b.get("other") for b in some) and not ("words" in at and any(b.get("mixed") for b in some))


def places(file: Row) -> dict[str, list[Row]]:
    """The places of ubuntu_tasks and a few more, by their kind. A real file names its pictures, links and the like itself."""
    out: dict[str, list[Row]] = {}
    for place in functions.PLACES[file["kind"]](file):
        if place := real(file, place):
            out.setdefault(place["kind"], []).append(place)
    for place in file.get("things", ()):
        out.setdefault(place["kind"], []).append(place)
    if file["kind"] == "xlsx":
        for t in file["tabs"]:
            last, end = t["top"] + len(t["rows"]), functions.letter(len(t["headings"]) - 1)
            out.setdefault("everything", []).append({"kind": "everything", "at": [{"sheet": t["name"], "cells": "A1:AMJ1048576"}], "says": f"everything in the tab “{t['name']}”", "holds": ""})
            if len(t["rows"]) > 25:
                out.setdefault("last cell", []).append({"kind": "last cell", "at": [{"sheet": t["name"], "cells": f"{end}{last}"}], "says": f"the last cell of the table in the tab “{t['name']}”, at the bottom right", "holds": str(t["rows"][-1][-1])})
    elif file["kind"] == "docx":
        for place in out.get("paragraph", []):
            (at,), words = place["at"], place["holds"]
            sentences = [s.strip() for s in re.findall(r"[^。！？]+[。！？]" if functions.chinese(words) else r"[A-Z][^.!?]+[.!?](?= |$)", words)]
            for nth, sentence in enumerate(sentences):
                if len(sentences) > 1 and words.count(sentence) == 1 and not re.search(r"\d\.\d|\b[A-Z][a-z]{0,2}\.", sentence):
                    out.setdefault("sentence", []).append({"kind": "sentence", "at": [at | {"words": sentence}], "says": f"sentence {nth + 1} of {place['says']}, “{sentence}”", "holds": words})
            if not functions.chinese(words):
                for word in {*re.findall(r"\b[a-z]{5,}\b", words)}:
                    if len(re.findall(re.escape(word), words)) == 1:
                        out.setdefault("word", []).append({"kind": "word", "at": [at | {"words": word}], "says": f"the word “{word}” in {place['says']}", "holds": words})
        out["word"] = sorted(out.get("word", []), key=lambda p: p["says"]) or out.get("words", [])
        if ends := out.get("end of a paragraph"):
            if ends[-1]["at"][0]["paragraphs"][0] == len(file["blocks"]) - 1:
                out["end of the text"] = [ends[-1] | {"kind": "end of the text", "says": "the very end of the document"}]
    else:
        for old, new, says in (("slide title", "title box", "the box with the title of slide {n}, “{title}”, as a whole"), ("slide body", "text box", "the box with the text of slide {n}, “{title}”, as a whole")):
            for place in out.get(old, []):
                n = place["at"][0]["slide"]
                out.setdefault(new, []).append(place | {"kind": new, "at": [place["at"][0] | {"whole": True}], "says": says.format(n=n + 1, title=file["slides"][n]["title"])})
        for place in out.get("slide body", []):
            n = place["at"][0]["slide"]
            points = file["slides"][n].get("points", [])
            for line, point in enumerate(points):
                for word in sorted({*re.findall(r"\b[a-z]{5,}\b", point)}):
                    if sum(p.count(word) for p in points) == 1:
                        out.setdefault("slide word", []).append(place | {"kind": "slide word", "at": [place["at"][0] | {"line": line, "words": word}], "says": f"the word “{word}” on slide {n + 1}, “{file['slides'][n]['title']}”", "holds": point})
    return {kind: some for kind, held in out.items() if (some := [place for place in held if usable(file, place)] if "names" in file else held)}


def held(place: Row | None) -> list[Any] | None:
    """The pictures, shapes or charts that have to be selected by their names or numbers if this place is selected at the start."""
    at = place["at"][0] if place else {}
    return at.get("shapes") or ([at["shape"] if "slide" in at else at["thing"]] if "thing" in at else None)


def start_at(rng: random.Random, file: Row, place: Row, some: dict[str, list[Row]], how: str) -> tuple[Row, Row | None] | None:
    """What the window shows at the start, and what is selected there if somebody would notice it."""
    at = place["at"][0]
    if "shapes" in at and how != "selected":
        # Nobody can hold a key while clicking, so two shapes at once are selected already.
        return None
    if how == "selected":
        there = {k: at[k] for k in ("slide", "paragraphs") if k in at} if held(place) and "sheet" not in at else make.selection({k: v for k, v in at.items() if k not in ("whole", "thing", "menu")})
        return (there | ({"row": max(0, make.spot(file, at)[1] - 20)} if file["kind"] == "xlsx" else {}), place) if there and not {"line", "cell"} & {*at} else None
    if how == "another":
        others = [p for p in some[place["kind"]] if p["at"][0] != at and p["at"][0].get("sheet") == at.get("sheet") and p["says"] != place["says"]]
        got = start_at(rng, file, other := rng.choice(others), some, "selected") if others else None
        return got and (got[0], other)
    there = make.elsewhere(rng, file, at) if how == "elsewhere" else make.shown(rng, file, at, near=how == "shown")
    return there and (there, None)


def replaces(row: Row, at: Row) -> bool:
    """Whether the command would delete what is selected."""
    return row["app"] != "scalc" and row["effect"] in ("undo", "view") and row["path"][0] in INSERTING and row["path"][-1] != "Comment" and bool({"words", "shape", "select"} & {*at} or at.get("paragraphs") == "all")


def draw(reachable: list[Row], needs: dict[str, Row], contents: Path, rounds: int, seed: int) -> list[Row]:
    """Rows without a request. Each command comes up in both languages, by its name in one of them at most, and again in later rounds if it is used on something."""
    rng = random.Random(seed)
    known = {p.parent.name: json.loads(p.read_text(encoding="utf-8")) for p in sorted(contents.glob("*/files.json"))}
    files = {(lang, app): [(person, path) for person, k in known.items() if k["lang"] == lang for path, f in k["files"].items() if KIND.get(f["kind"]) == app] for lang in LANGUAGE for app in KIND.values()}
    todo = []
    for turn in range(rounds):
        some = [(row, lang) for row in reachable for lang in LANGUAGE if files[lang, row["app"]] and (not turn or needs[f"{row['app']} {row['command']}"]["matters"] == "yes")]
        rng.shuffle(some)
        todo += some
    out, first = [], {}
    seen: dict[tuple[str, str], dict[str, list[Row]]] = {}
    for row, lang in todo:
        need = needs[f"{row['app']} {row['command']}"]
        for _ in range(60):
            person, path = rng.choice(files[lang, row["app"]])
            file = known[person]["files"][path]
            some = seen[person, path] = seen.get((person, path)) or places(file)
            kind = rng.choices(need["things"], [3, 2, 1][: len(need["things"])])[0]
            if need["matters"] == "no":
                kinds = [k for k in some if k in SAY["kinds"][row["app"]] and k not in ("tab", "everything", "whole text", "slide word")]
                if not kinds:
                    continue
                place = rng.choice(some[rng.choice(kinds)])
                got = start_at(rng, file, place, some, "selected")
                begins, thing = "nothing", None
            else:
                if kind not in some:
                    continue
                place = thing = rng.choice(some[kind])
                if replaces(row, place["at"][0]):
                    continue
                begins = "selected" if rng.random() < SELECTED else rng.choices(["another", "shown", "far", "elsewhere"], [4, 3, 2, 2])[0]
                got = start_at(rng, file, place, some, begins)
            if got and not (thing is None and replaces(row, got[0])):
                break
        else:
            continue
        named = first.setdefault(row["command"] + row["app"], rng.random() < 0.45)
        first[row["command"] + row["app"]] = False if named else first[row["command"] + row["app"]]
        at, noticed = got
        things = held(noticed) if begins in ("another", "nothing", "selected") else None
        out.append({
            "id": f"find-{lang}-{row['app']}-{len(out):04}", "contents": person, "lang": lang, "use": "training", "app": row["app"], "command": row["command"], "path": row["path"], "effect": row["effect"], "title": row.get("title"),
            "place": thing, "begins": begins, "selected": noticed["says"] if noticed else place["says"] if begins in ("selected", "nothing") else None, "start": {"open": [{"file": path, "at": at}]} | ({"things": things} if things else {}),
            "goal": {"file": path, "ways": [[]]}, "said_by": "name" if named else "effect", "style": rng.choice(make.SAY["styles"]), "seed": rng.getrandbits(31),
        })
    return out


def screen(row: Row, known: Row) -> str:
    said = make.screen(known, {"open": row["start"]["open"]}, [])
    return " ".join([said, *([SAY["screen"]["other"].format(says=row["selected"][0].upper() + row["selected"][1:])] if row["selected"] else []), *([row["just"]] if row.get("just") else [])])


def near(row: Row, reachable: list[Row]) -> str:
    """The commands beside it in the same menu."""
    beside = [label(r) for r in reachable if r["app"] == row["app"] and r["path"][:-1] == row["path"][:-1] and r["path"] != row["path"]]
    words = {*label(row).casefold().split()} - SMALL
    alike = [label(r) for r in reachable if r["app"] == row["app"] and r["path"][:-1] != row["path"][:-1] and words & {*label(r).casefold().split()}]
    return "; ".join(dict.fromkeys(beside[:12] + alike[:8])) or "none"


def write(row: Row, need: Row, reachable: list[Row], known: Row, why: str = "") -> Row:
    program, language = SAY["programs"][row["app"]], LANGUAGE[row["lang"]]
    called = f"“{label(row)}”" + (f" or “{need['chinese']}”" if row["lang"] == "zh" else "")
    says = row["place"]["says"] if row["place"] else ""
    few = row["place"] and "words" in row["place"]["at"][0] and not whole(row["place"])
    thing = SAY["thing"]["nothing" if not row["place"] else "selected" if row["begins"] == "selected" else "words" if few else "other"].format(says=says[:1].upper() + says[1:] if row["begins"] == "selected" else says)
    user = SAY["write"]["user"].format(
        path=lead(row), plain=need["plain"], effect=SAY["effect"][{True: "off", False: "on"}.get(row.get("switch"), row["effect"])].format(title=row["title"]), near=near(row, reachable), screen=screen(row, known), thing=thing,
        way=SAY["way"][row["said_by"]].format(names=called), style=row["style"], again=SAY["again"]["text"].format(why=why) if why else "",
    )
    return question(row["id"], SAY["write"]["system"].format(program=program, language=language), user, record(request=text(300, 2)), 0.8, row["seed"])


def uses_name(row: Row, need: Row, request: str) -> bool:
    """Whether the request has the name of the command in it, in either language."""
    said = request.casefold()
    words = [w for w in re.findall(r"[a-z]+", label(row).casefold()) if w not in SMALL]
    whole = bool(words) and re.search(r"\W+(?:\w+\W+)?".join(rf"\b{re.escape(w[:-1] if len(w) > 4 and w.endswith('s') else w)}\w*" for w in words), said) is not None
    chinese = need["chinese"].strip(".…。 ").casefold()
    return whole or row["lang"] == "zh" and len(chinese) > 1 and chinese in said


def whole(place: Row) -> bool:
    """Whether the words of a place are a sentence, a line or a paragraph as a whole."""
    words, text = place["at"][0]["words"].strip(), place["holds"].strip()
    before, found, after = text.partition(words)
    return bool(found) and (not before or before.rstrip()[-1:] in ENDS) and (not after.strip() or words[-1] in ENDS or after.lstrip()[:1] in "。！？" or re.match(r"[.!?](\s|$)", after) is not None)


def even(said: str) -> str:
    """Words without marks, and with one sign for every number, which is spoken in another way than it is written."""
    said = said.casefold().replace("%", " percent ")
    if functions.chinese(said):
        return re.sub(r"\W+", "", re.sub(r"(百分之)?[零〇一二三四五六七八九十百千万两点\d][零〇一二三四五六七八九十百千万两点\d.,:年月日号]*( percent)?", "0", said))
    return " ".join(re.sub(r"(\b0 )+", "0 ", " ".join("0" if w[0].isdigit() or {*w.split("-")} <= NUMBERS else w for w in re.findall(r"\w+(?:-\w+)*", said.replace("'", "").replace("’", ""))) + " ").split())


def misnamed(place: Row, request: str) -> str:
    """Whether a request about a few words leaves them out, or sounds as if the sentence, the line or the paragraph around them were meant."""
    if "words" not in place["at"][0] or whole(place):
        return ""
    words, said = even(place["at"][0]["words"]), even(request)
    before, found, after = said.partition(words)
    if not found:
        return f"it does not say the words themselves, which are {place['at'][0]['words']}"
    if functions.chinese(said):
        wide = re.match(r"(所在)?的?(那|这)?[0整]?(行|段|条|部分|内容|句子)", after) or re.search(r"(关于|提到|讲到?|说到?|谈到|有关|涉及|写到|包?含有?|带有|里有)\w{0,6}$", before) and re.match(r"\w{0,4}(句|行|段|条|部分|内容|地方)", after)
    else:
        wide = re.match(r"\s*(sentence|line|paragraph|section|part|bullet|point)\b", after) or re.search(r"\b(sentence|line|paragraph|section|bullet|point|part|bit|passage)s?\s+(\w+\s+){0,3}(about|where|mention\w*|regarding|on|that|which|with|contain\w*|talk\w*|saying|says|starting|reading|of)\s+(\w+\s+){0,4}$", before)
    return "it sounds as if a whole sentence, line or paragraph were meant, and not only these words" if wide else ""


def unspoken(row: Row, need: Row, request: str, people: Iterable[str] = ()) -> str:
    """What is wrong with the words themselves, or nothing."""
    if name := named(request, people):
        return f"it names a person: {name}"
    if functions.chinese(request) != (row["lang"] == "zh"):
        return "it is in the wrong language"
    if re.search(r"[\"“”‘()（）\[\]{}<>]|\.(xlsx|docx|pptx)\b", request):
        return "it has quotation marks, brackets or the ending of a file"
    if clicks := [w for w in re.findall(r"\b(?:click|menu|button|shortcut|toolbar)|点击|点开|菜单|按钮|快捷键|工具栏", request.casefold()) if w not in f"{label(row)} {need['chinese']}".casefold()]:
        return f"it says where to click: {clicks[0]}"
    if row["place"] and row["begins"] != "selected" and (wrong := misnamed(row["place"], request)):
        return wrong
    if row["said_by"] == "effect" and uses_name(row, need, request):
        return f"it has the name of the command in it: {request}"
    return ""


def numbered(app: str, catalog: Row, shown: dict[str, set[tuple[str, ...]]]) -> list[tuple[str, str]]:
    """All commands in the menus of a program, once each, also those that stay out of training."""
    out, there = {}, {path[:n] for path in shown[app] for n in range(1, len(path) + 1)}
    for command, some in routes(catalog, app).items():
        for route in some:
            if route.kind == "menu" and route.path in there:
                out.setdefault(command, " > ".join(route.path))
    return sorted(out.items(), key=lambda kv: kv[1])


def things(row: Row, known: Row) -> tuple[str, str]:
    """Letters for what could be meant, and the right ones among them."""
    rng = random.Random(row["seed"])
    some = places(known["files"][row["goal"]["file"]])
    right = row["place"]
    whole = ("tab", "everything", "whole text", "table", "whole table")
    options = {"what is selected now": row["begins"] in ("selected", "nothing"), "nothing on the screen in particular, or the file or window as a whole": row["begins"] == "nothing" or bool(right) and right["kind"] in whole}
    if right and row["begins"] != "selected":
        options[right["says"]] = True
    alike = [p for p in some.get(right["kind"] if right else "", []) if p["says"] != (right or {}).get("says")]
    others = [p for k, ps in some.items() if k in SAY["kinds"][row["app"]] and k not in whole and (not right or k != right["kind"]) for p in rng.sample(ps, 1)]
    rng.shuffle(alike)
    rng.shuffle(others)
    for p in [*alike[:3], *others]:
        if len(options) < 8 and p["says"] not in options:
            options[p["says"]] = False
    order = [*options]
    rng.shuffle(order)
    return "\n".join(f"{letter} = {what}" for letter, what in zip(LETTERS, order)), "".join(letter for letter, what in zip(LETTERS, order) if options[what])


def check(row: Row, request: str, known: Row, commands: list[tuple[str, str]]) -> Row:
    program = SAY["programs"][row["app"]]
    listing = "\n".join(path for _, path in commands)
    options, _ = things(row, known)
    # The model writes odd JSON when it meets straight quotation marks.
    user = SAY["check"]["user"].format(program=program, commands=listing, screen=screen(row, known), request=request.replace('"', "'"), things=options)
    form = record(command=text(200), thing={"enum": [*LETTERS[: options.count("\n") + 1]]}, sound={"enum": ["clear", "vague", "odd", "clicks"]})
    return question(row["id"], SAY["check"]["system"].format(program=program), user, form, 0.0, row["seed"], 200)


def got(row: Row, request: str, known: Row) -> Row | None:
    """Whether it is all done when a window or a list has opened. Commands that do something at once need no such question."""
    if row["effect"] not in ("dialog", "menus"):
        return None
    done = SAY["got"][row["effect"]].format(title=row["title"], name=label(row))
    user = SAY["got"]["user"].format(screen=screen(row, known), request=request.replace('"', "'"), done=done)
    return question(f"{row['id']} got", SAY["got"]["system"], user, record(got={"enum": ["all", "part", "other"]}), 0.0, row["seed"], 60)


def misread(row: Row, answer: Row, known: Row, commands: list[tuple[str, str]], alike: dict[str, frozenset[str]]) -> str:
    """How the reading model has understood it differently, or nothing."""
    said = answer["command"].strip()
    # The model sometimes puts the right name below another menu.
    same = [command for command, path in commands if path == said] or [command for command, path in commands if path.split(" > ")[-1] == said.split(" > ")[-1]]
    got = same[0] if len(same) == 1 else None
    if got != row["command"] and got not in alike.get(row["command"], ()):
        return f"it was understood as the command {answer['command']}"
    options, right = things(row, known)
    if answer["thing"] not in right:
        return f"it was understood to be about {dict(line.split(' = ', 1) for line in options.splitlines())[answer['thing']]}"
    return "" if answer["sound"] == "clear" else f"it sounds {answer['sound']}"


def elsewhere(reachable: list[Row], app: str) -> list[Row]:
    """The menus, dialogs and parts of the side bar in which somebody can look for a command without changing anything."""
    own = [r for r in reachable if r["app"] == app and r.get("by", "menu") == "menu" and len(r["path"]) > 1 and r["path"][0] not in (*SLOW_MENUS, "Window")]
    menus: dict[tuple[str, ...], list[str]] = {}
    for r in own:
        for n in range(1, len(r["path"])):
            menus.setdefault(tuple(r["path"][:n]), []).append(r["path"][n].rstrip("."))
    out = [{"path": [*path], "dialog": False, "holds": [*dict.fromkeys(names)]} for path, names in menus.items()]
    out += [{"path": r["path"], "dialog": True, "title": r["title"], "command": r["command"]} for r in own if r["effect"] == "dialog"]
    return sorted(out, key=lambda p: p["path"]) + [{"deck": name} for name in DECKS[app]]


def called(place: Row, holds: bool = False) -> str:
    if "deck" in place:
        return SAY["place"]["deck"].format(name=place["deck"])
    names = SAY["place"]["holds"].format(names="; ".join(place["holds"])) if holds and place.get("holds") else ""
    if "popup" in place:
        return SAY["place"]["popup"].format(name=place["popup"]) + names
    if "page" in place:
        return SAY["place"]["page"].format(page=place["page"], title=place["title"], name=" > ".join(place["path"])) + names
    if place["dialog"]:
        return SAY["place"]["dialog"].format(title=place["title"], name=" > ".join(place["path"]))
    return SAY["place"]["menu"].format(name=" > ".join(place["path"])) + names


def wrong_places(row: Row, places: list[Row], ways: list[Any]) -> list[Row]:
    """The places that are in none of the menus with the command."""
    right = {r.path[0] for r in ways if r.kind == "menu"}
    return [p for p in places if "deck" in p or p["path"][0] not in right]


def where(row: Row, need: Row, places: list[Row], seed: int) -> Row:
    user = SAY["where"]["user"].format(program=SAY["programs"][row["app"]], plain=need["plain"], path=lead(row), places="\n".join(f"{n} = {called(p)}" for n, p in enumerate(places, 1)))
    return question(f"{row['app']} {row['command']}", SAY["where"]["system"], user, record(places=listed({"type": "integer", "minimum": 1, "maximum": len(places)}, 1, 8)), 0.4, seed)


def there(row: Row, need: Row, places: list[Row], seed: int) -> Row:
    user = SAY["there"]["user"].format(program=SAY["programs"][row["app"]], plain=need["plain"], path=lead(row), places="\n".join(f"{letter} = {called(p, True)}" for letter, p in zip(LETTERS, places)))
    return question(f"{row['app']} {row['command']}", SAY["there"]["system"], user, record(**{letter: {"enum": ["there", "close", "far"]} for letter in LETTERS[: len(places)]}), 0.0, seed, 200)


SOURCES = {"task": "a program", "command": "the menus of LibreOffice 7.3.7.2, MPL-2.0", "request": f"{WRITER['name']} {WRITER['version'][:12]}", "understood": f"{READER['name']} {READER['version'][:12]}", "license": "Apache-2.0"}


def ask(model: Model, questions: list[Row], at_once: int) -> dict[str, Row]:
    def one(q: Row) -> tuple[str, Row | None]:
        try:
            return q["id"], model.ask(q["system"], q["user"], q["schema"], temperature=q["temperature"], seed=q["seed"], tokens=q["tokens"])
        except Exception as problem:
            print(json.dumps({"question": q["id"], "failed": f"{type(problem).__name__}: {problem}"[:300]}), flush=True)
            return q["id"], None

    with ThreadPoolExecutor(at_once) as pool:
        return {id: answer for id, answer in pool.map(one, questions) if answer is not None}


class Menus:
    """What a survey has found: the commands that do something, all names in the menus, and the commands that do the same."""

    def __init__(self, folder: Path, links: str):
        self.catalog, menus = (json.loads((folder / name).read_text(encoding="utf-8")) for name in ("catalog.json", "menus.json"))
        shown = {app: shown_paths(tree) for app, tree in menus.items()}
        self.reachable = [json.loads(line) for line in (folder / "commands.jsonl").read_text(encoding="utf-8").splitlines()]
        self.lists = {app: numbered(app, self.catalog, shown) for app in shown}
        some = groups({app: drawable(routes(self.catalog, app), shown[app]) for app in shown}, links, self.catalog)
        self.alike = {command: frozenset(group) for group in some for command in group}


def agree(rows: list[Row], menus: Menus, needs: dict[str, Row], known: dict[str, Row], writer: Model, reader: Model, at_once: int) -> list[Row]:
    """The rows with a request that both models understand in the same way. In the last round a command that nobody can describe may be called by its name."""
    good, why = {}, {}
    need_of = lambda r: needs[f"{r['app']} {r['command']}"]
    for turn in range(TRIES):
        left = [dict(r) for r in rows if r["id"] not in good]
        if turn == TRIES - 1:
            room = MOST_NAMED * len(rows) - sum(r["said_by"] == "name" for r in rows)
            for r in left:
                if room >= 1 and "name of the command" in why.get(r["id"], ""):
                    r["said_by"], room = "name", room - 1
        for r in left:
            r["seed"] = (r["seed"] + 1000003 * turn) % 2**31
        said = ask(writer, [write(r, need_of(r), menus.reachable, known[r["contents"]], why.get(r["id"], "")) for r in left], at_once)
        plausible = []
        for r in left:
            r["request"] = said.get(r["id"], {}).get("request", "")
            if wrong := unspoken(r, need_of(r), r["request"], known[r["contents"]]["files"][r["goal"]["file"]].get("names", ())):
                why[r["id"]] = wrong
            else:
                plausible.append(r)
        read = ask(reader, [check(r, r["request"], known[r["contents"]], menus.lists[r["app"]]) for r in plausible], at_once)
        understood = []
        for r in plausible:
            wrong = misread(r, read[r["id"]], known[r["contents"]], menus.lists[r["app"]], menus.alike) if r["id"] in read else "nobody has answered"
            if wrong:
                why[r["id"]] = f"{wrong}: {r['request']}"
            else:
                understood.append(r)
        ended = ask(reader, [q for r in understood if (q := got(r, r["request"], known[r["contents"]]))], at_once)
        for r in understood:
            if r["effect"] in ("dialog", "menus") and ended.get(f"{r['id']} got", {}).get("got") != "all":
                why[r["id"]] = f"it sounds as if the computer should make the change, but they only want to be shown the window or list for it, to do the rest themselves: {r['request']}"
            else:
                good[r["id"]] = r | {"sources": SOURCES}
        print(f"round {turn + 1}: {len(good)} of {len(rows)} are understood", flush=True)
    return [good[r["id"]] for r in rows if r["id"] in good]


def nearly(menus: Menus, needs: dict[str, Row], writer: Model, reader: Model, at_once: int, seed: int) -> dict[str, list[Row]]:
    """For each command the places where somebody could look for it although it is not there: near in name or purpose, as both models say."""
    out, asked = {}, {}
    for n, row in enumerate(menus.reachable):
        places = wrong_places(row, elsewhere(menus.reachable, row["app"]), routes(menus.catalog, row["app"]).get(row["command"], []))
        asked[f"{row['app']} {row['command']}"] = row, places, seed + n
    first = ask(writer, [where(row, needs[id], places, number) for id, (row, places, number) in asked.items()], at_once)
    some = {id: [asked[id][1][n - 1] for n in dict.fromkeys(answer["places"])][: len(LETTERS)] for id, answer in first.items()}
    second = ask(reader, [there(asked[id][0], needs[id], places, asked[id][2]) for id, places in some.items()], at_once)
    for id, answer in second.items():
        if close := [place for letter, place in zip(LETTERS, some[id]) if answer[letter] == "close"]:
            out[id] = close
    return out


def make_all(folder: Path, links: Path, homes: Path, rounds: int, seed: int, out_of_training: frozenset[str], writer: Model, reader: Model, at_once: int) -> tuple[list[Row], dict[str, list[Row]]]:
    menus = Menus(folder, links.read_text(encoding="utf-8"))
    menus.reachable = [row for row in menus.reachable if row["command"] not in out_of_training]
    needs = ask(writer, need(menus.reachable, menus.catalog), at_once)
    menus.reachable = [row for row in menus.reachable if f"{row['app']} {row['command']}" in needs]
    rows = [row for row in draw(menus.reachable, needs, homes, rounds, seed) if not asks_for(row) & out_of_training]
    known = {who: json.loads((homes / who / "files.json").read_text(encoding="utf-8")) for who in {row["contents"] for row in rows}}
    return agree(rows, menus, needs, known, writer, reader, at_once), nearly(menus, needs, writer, reader, at_once, seed)
