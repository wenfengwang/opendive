"""What can be asked for that is done by typing commands into the terminal. What comes out of it is worked out by typing the same commands in a container (shell.py).

`texts` in files.json names the plain text files that an open-weight model has made up for this person: {"list": {"path", "more"}, "notes": {"path", "more"},
"log": {"path", "problem"}, "script": {"path"}, "names": [...]}, and `lines` of each of these files says what is in it.

A place is {"kind", "path", "says"} as in home.py, with `paths` and `end` if all files of one sort in a folder are meant, and with `second` for two files. In a
goal, {"is": ...} is what `inside.content` says of a file, and {"names": [...]} a text file with one of these names in every line, in any order.
"""

import json
import os
import random
import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from itertools import product
from pathlib import Path
from typing import Any

from task_maker.model import Model, Unfinished, listed, record, text

from . import home
from .contents import LANGUAGES, PROMPTS, TRIES

Row = dict[str, Any]
Typed = Callable[..., str]
WITHOUT_QUOTES = re.compile(r"[\w.,+@%/:=-]*")
# What means something else to the shell, also between quotes.
STRANGE = re.compile(r"[\"$`\\!\n]")
MOST = 12
NUMBERS = (3, 5, 10, 15, 20)
SAVED = (["ctrl", "o"], ["enter"], ["ctrl", "x"])
FILES = ("list", "notes", "log", "script")


@dataclass(frozen=True)
class Action:
    """`types` gives what is typed for a place and a value: lines that end with Enter, and lists of keys that are pressed together. `runs` gives the same result where nobody can press keys or read what went wrong, and `other` another one that is as right. `value` returns what the reading model has to find in the request besides the place."""

    id: str
    what: str
    does: str
    types: Callable[[Row, Row, Typed], list[Any]]
    value: Callable[[random.Random, Row, Row], Row | None] = lambda rng, known, place: {}
    given: str = ""
    weight: float = 1.0
    runs: Callable[[Row, Row, Typed], list[str]] | None = None
    other: Callable[[Row, Row, Typed], list[str]] | None = None
    makes_text: bool = False


def parent(path: str) -> str:
    return path.rpartition("/")[0]


def last(path: str) -> str:
    return path.rpartition("/")[2]


def ending(path: str) -> str:
    return Path(path).suffix


def folder_of(place: Row) -> str:
    """The folder in which somebody works who does something there."""
    return place["path"] if place["kind"] in ("folder", "files of a sort") else parent(place["path"])


def new(place: Row, name: str) -> str:
    return f"{folder_of(place)}/{name}"


def typed(path: str, pattern: str = "", here: str = "") -> str:
    """A path as somebody types it who is in the folder `here`. A pattern stands outside of the quotes."""
    inside = not here or path == here or path.startswith(f"{here}/")
    near = path if not here or not inside else path[len(here) + 1 :]
    quoted = near if WITHOUT_QUOTES.fullmatch(near) else f'"{near}"'
    whole = ("" if inside else "~/") + quoted
    return f"{whole}/{pattern}" if pattern and whole else pattern or whole or "."


def free(rng: random.Random, known: Row, names: list[str]) -> str | None:
    taken = {Path(p).stem.casefold() for p in home.paths(known)}
    some = [n for n in names if n.casefold() not in taken and not STRANGE.search(n) and "/" not in n]
    return rng.choice(some) if some else None


def named(kind: str) -> Callable[[random.Random, Row, Row], Row | None]:
    def value(rng: random.Random, known: Row, place: Row) -> Row | None:
        name = free(rng, known, known["texts"]["names"] if kind == "texts" else known["short"][kind])
        return {"name": name} if name else None

    return value


def to_folder(rng: random.Random, known: Row, place: Row) -> Row | None:
    all_paths = home.paths(known)
    names = {last(p) for p in place.get("paths", [place["path"]])}
    some = [p for p in all_paths if home.is_folder(all_paths, p) and p != folder_of(place) and p not in ("Music", "Public", "Templates", "Videos") and not any(f"{p}/{n}" in all_paths for n in names) and not STRANGE.search(p)]
    return {"to": rng.choice(some)} if some else None


def one_line(rng: random.Random, known: Row, place: Row) -> Row | None:
    return {"line": rng.choice(next(t["more"] for t in known["texts"].values() if isinstance(t, dict) and t["path"] == place["path"]))}


def with_word(rng: random.Random, known: Row, place: Row) -> Row | None:
    name = named("texts")(rng, known, place)
    return name and {"word": known["texts"]["log"]["problem"]} | name


def some_lines(rng: random.Random, known: Row, place: Row) -> Row | None:
    name, all_lines = named("texts")(rng, known, place), len(known["files"][place["path"]]["lines"])
    return name and {"number": rng.choice([n for n in NUMBERS if n < all_lines - 1])} | name


def quoted(words: str) -> str:
    return words if WITHOUT_QUOTES.fullmatch(words) else f'"{words}"'


FIRST_LINE = "path: the text file; line: the new line"
A_PART = "path: the text file; number: how many lines; name: the new file"
ACTIONS = [
    Action("mkdir", "folder", "there is a new empty folder in it, called “{name}”", lambda p, v, q: [f"mkdir {q(new(p, v['name']))}"], named("folders"), "path: the folder that it is in; name: the new folder", 1.5),
    Action("touch", "folder", "there is a new empty text file in it, called “{name}”", lambda p, v, q: [f"touch {q(new(p, v['file']))}"], named("texts"), "path: the folder that it is in; name: the new file", makes_text=True),
    Action("cp", "file", "there is a copy of it next to it, called “{name}”", lambda p, v, q: [f"cp {q(p['path'])} {q(new(p, v['name'] + ending(p['path'])))}"], named("names"), "path: the file; name: what the copy is called", 1.5),
    Action("cp folder", "own folder", "there is a copy of it next to it with everything in it, called “{name}”", lambda p, v, q: [f"cp -r {q(p['path'])} {q(new(p, v['name']))}"], named("folders"), "path: the folder; name: what the copy is called"),
    Action("cp several", "files of a sort", "there are copies of them in the folder “{to}”", lambda p, v, q: [f"cp {q(p['path'], f'*.{p['end']}')} {q(v['to'])}"], to_folder, "path: the folder that they are in; ending: what their names end with; to: the path of the folder that gets the copies", 2),
    Action("mv", "file", "it is called “{name}”", lambda p, v, q: [f"mv {q(p['path'])} {q(new(p, v['name'] + ending(p['path'])))}"], named("names"), "path: the file; name: the new name", 1.5),
    Action("mv file", "file", "it is in the folder “{to}” and no longer where it was", lambda p, v, q: [f"mv {q(p['path'])} {q(v['to'])}"], to_folder, "path: the file; to: the path of the folder that it goes to", 1.5),
    Action("mv several", "files of a sort", "they are in the folder “{to}” and no longer where they were", lambda p, v, q: [f"mv {q(p['path'], f'*.{p['end']}')} {q(v['to'])}"], to_folder, "path: the folder that they are in; ending: what their names end with; to: the path of the folder that they go to", 2),
    Action("rm", "file", "it is gone for good, and not in the trash either", lambda p, v, q: [f"rm {q(p['path'])}"], given="path: the file", weight=0.6),
    Action("rm folder", "own folder", "it is gone for good with everything in it, and not in the trash either", lambda p, v, q: [f"rm -r {q(p['path'])}"], given="path: the folder", weight=0.4),
    Action("rm several", "files of a sort", "they are gone for good, and not in the trash either", lambda p, v, q: [f"rm {q(p['path'], f'*.{p['end']}')}"], given="path: the folder that they are in; ending: what their names end with", weight=0.8),
    Action("unzip", "zip file", "everything in it has been taken out of it, into the folder “{to}”", lambda p, v, q: [f"unzip {q(p['path'])} -d {q(v['to'])}"], to_folder, "path: the zip file; to: the path of the folder", 1.5, other=lambda p, v, q: [f"unzip {q(p['path'])} -d {q(v['to'] + '/' + Path(p['path']).stem)}"]),
    Action("ls", "folder", "there is a new text file in it, called “{name}”, with the names of everything that is in this folder", lambda p, v, q: [f"ls {q(p['path'])} > {q(new(p, v['file']))}"], named("texts"), "path: the folder; name: the new file", 1.5, makes_text=True),
    Action("cat", "two texts", "there is a new text file next to them, called “{name}”, with all lines of the first one and after them all lines of the second one", lambda p, v, q: [f"cat {q(p['path'])} {q(p['second'])} > {q(new(p, v['file']))}"], named("texts"), "path: the first file; to: the path of the second file; name: the new file", 1.5, makes_text=True),
    Action("echo", "text", "it has one more line, at its end: “{line}”", lambda p, v, q: [f"echo {quoted(v['line'])} >> {q(p['path'])}"], one_line, FIRST_LINE, 2),
    Action("nano", "text", "it has one more line, at the very top: “{line}”", lambda p, v, q: [f"nano {q(p['path'])}", v["line"], *SAVED], one_line, FIRST_LINE, 2, lambda p, v, q: [f"sed -i {quoted('1i ' + v['line'])} {q(p['path'])}"]),
    Action("grep", "log", "there is a new text file next to it, called “{name}”, with only those of its lines that have “{word}” in them", lambda p, v, q: [f"grep {quoted(v['word'])} {q(p['path'])} > {q(new(p, v['file']))}"], with_word, "path: the file; word: what the lines have in them; name: the new file", 2.5, makes_text=True),
    Action("head", "long text", "there is a new text file next to it, called “{name}”, with only its first {number} lines", lambda p, v, q: [f"head -n {v['number']} {q(p['path'])} > {q(new(p, v['file']))}"], some_lines, A_PART, makes_text=True),
    Action("tail", "long text", "there is a new text file next to it, called “{name}”, with only its last {number} lines", lambda p, v, q: [f"tail -n {v['number']} {q(p['path'])} > {q(new(p, v['file']))}"], some_lines, A_PART, 1.5, makes_text=True),
    Action("chmod", "script", "it may be run as a program", lambda p, v, q: [f"chmod +x {q(p['path'])}"], given="path: the script", weight=1.0),
    Action("bash", "script", "it has been run once, in the folder where it is", lambda p, v, q: [f"bash {q(p['path'])}"], given="path: the script", weight=1.5, runs=lambda p, v, q: [f"bash -e {q(p['path'])}"]),
]
BY_ID = {a.id: a for a in ACTIONS}
SORTS = {"folder": "a folder", "own folder": "a folder", "file": "a file", "files of a sort": "all files of one sort in a folder", "zip file": "a zip file", "text": "a text file", "long text": "a text file", "log": "a text file", "two texts": "two text files", "script": "a script"}


def places(known: Row) -> list[Row]:
    texts = {kind: t["path"] for kind, t in known["texts"].items() if kind != "names"}
    all_paths = [p for p in home.paths(known) if not STRANGE.search(p)]
    out = [p for p in home.places(known) if p["path"] in all_paths and (p["kind"] in ("own folder", "zip file") or p["kind"] == "file" and p["path"] not in (texts["log"], texts["script"]) or p["kind"] == "folder" and 2 < sum(parent(x) == p["path"] for x in all_paths) <= MOST)]
    for folder in (p for p in all_paths if home.is_folder(all_paths, p)):
        inside = [p for p in all_paths if parent(p) == folder]
        for end, sort in home.SORTS.items():
            some = [p for p in inside if p.endswith(f".{end}")]
            if 1 < len(some) < len(inside):
                out.append({"kind": "files of a sort", "path": folder, "paths": some, "end": end, "says": f"all {sort} in the folder “{folder}”, which are {home.in_words(some)},"})
    where = lambda path: f"in the folder “{last(parent(path))}”"
    for kind, name in (("text", "list"), ("text", "notes"), ("long text", "list"), ("long text", "log"), ("log", "log"), ("script", "script")):
        out.append({"kind": kind, "path": texts[name], "says": f"the {'script' if kind == 'script' else 'text file'} “{last(texts[name])}” {where(texts[name])}"})
    return out + [{"kind": "two texts", "path": texts[a], "second": texts[b], "says": f"the text files “{last(texts[a])}” and “{last(texts[b])}” {where(texts[a])}"} for a, b in (("list", "notes"), ("notes", "list"))]


def commands(rng: random.Random, changes: list[Row], start: Row) -> list[Row]:
    """What somebody types who begins like this. A name is only typed when it has been on the screen, so `ls` comes before it, and after every change a look at what has come of it. Some go to every folder, and others name it in every command."""
    goes, here = rng.random() < 0.7, start.get("terminal", "")
    seen, out = {here} if start.get("listed") else set(), []

    def go(folder: str) -> None:
        nonlocal here
        if folder != here:
            out.append(f"cd {typed(folder, here=here)}")
            here = folder

    def look(folder: str, how: str = "ls") -> None:
        out.append(how if folder == here else f"{how} {typed(folder, here=here)}")
        seen.add(folder)

    def find(path: str, going: bool) -> None:
        if path and path not in home.STANDARD and not f"{here}/".startswith(f"{path}/") and parent(path) not in seen:
            find(parent(path), going)
            if going:
                go(parent(path))
            look(parent(path))

    for c in changes:
        action, place, value = BY_ID[c["function"]], c["place"], c["value"] | {"file": f"{c['value'].get('name')}.txt"}
        folder, to = folder_of(place), value.get("to")
        find(folder, goes)
        # rm refuses the folder in which the terminal is, whose name is “.” there.
        if goes or action.id == "bash" or place["kind"] == "own folder" and f"{here}/".startswith(f"{place['path']}/"):
            go(folder)
        if place["kind"] != "folder" and folder not in seen:
            look(folder)
        if to:
            find(to, False)
        q = lambda path, pattern="", here=here: typed(path, pattern, here)
        out += action.types(place, value, q)
        if text := new(place, value["file"]) if action.makes_text and action.id != "touch" else place["path"] if place["kind"] == "text" else "":
            out.append(f"cat {q(text)}")
        else:
            look(to or folder, "ls -l" if action.id == "chmod" else "ls")
    return [{"type": x} if isinstance(x, str) else {"keys": x} for x in out]


def ways(changes: list[Row]) -> list[list[str]]:
    """What the shell does for these changes, from the home folder, for every way that is as right as the others. Not everybody says that the name of a new text file ends with txt."""
    def options(change: Row) -> list[str]:
        action, folder = BY_ID[change["function"]], folder_of(change["place"])
        path = lambda p, pattern="": typed(p, pattern, folder)
        some = [how(change["place"], change["value"] | {"file": f"{change['value'].get('name')}{end}"}, path) for how in (action.runs or action.types, action.other) if how for end in ((".txt", "") if action.makes_text else ("",))]
        return ["\n".join(["(", "set -e", f"cd {typed(folder)}", *lines, ")"]) for lines in some]

    return [[*some] for some in product(*map(options, changes))]


def clash(changes: list[Row], after: list[Row]) -> bool:
    """Whether a change is about something that an earlier one has changed, or puts something into a folder that was listed. `after` is what is different after the first, after the first two, and so on."""
    seen: Row = {}
    listed: set[str] = set()
    for c, now in zip(changes, after):
        place = c["place"]
        about = {f"files {p}" for p in (place["path"], place.get("second"), c["value"].get("to"), *place.get("paths", ()))}
        inside = place["kind"] == "folder" and c["function"] == "ls" or place["kind"] in ("files of a sort", "script")
        if about & {*seen} or inside and any(parent(k.removeprefix("files ")) == folder_of(place) for k in seen) or any(now.get(k) != v for k, v in seen.items()) or any(k not in seen and parent(k.removeprefix("files ")) in listed for k in now):
            return True
        seen = now
        listed |= {folder_of(place)} if c["function"] == "ls" else set()
    return False


def goals(changes: list[Row], found: list[Row]) -> list[Row]:
    """What is different afterwards, for every way that is right, from what the shell has done for each of `ways`."""
    out: list[Row] = []
    for facts in found:
        options: list[Row] = [{k: {"is": v} if isinstance(v, dict) else v for k, v in facts.items()}]
        for c in changes:
            place = c["place"]
            if c["function"] == "ls":
                file = next(k for end in (".txt", "") if (k := f"files {new(place, c['value']['name'] + end)}") in facts)
                others = [n for n in facts[file]["text"] if n != last(file)]
                options = [o | {file: {"names": names}} for o in options for names in (others, [*others, last(file)])]
            if c["function"].startswith("rm"):
                options += [o | {f"trash {p}": {"tree" if place["kind"] == "own folder" else "as": p} for p in place.get("paths", [place["path"]])} for o in options]
        out += [o for o in options if o not in out]
    return out


def begin(rng: random.Random, known: Row, changes: list[Row], other: Callable[[], str]) -> dict[str, tuple[Row, int, bool]]:
    """All ways to begin, how many steps it takes to have the terminal in front, and whether it is there already. With `listed`, it shows what is in its folder. `other` names a file to work on in the meantime."""
    all_paths, folder = home.paths(known), folder_of(changes[0]["place"])
    elsewhere = rng.choice(["", *(p for p in all_paths if home.is_folder(all_paths, p) and p != folder and p not in home.STANDARD)])
    showing = {"listed": True} if rng.random() < 0.5 else {}
    return {"shown": ({"terminal": folder} | showing, 0, True), "elsewhere": ({"terminal": elsewhere}, 0, False), "far": ({"folder": folder}, 1, False), "nothing": ({}, 1, False),
            "behind": ({"terminal": rng.choice((folder, "")), "open": [{"file": other(), "at": {}}]} | showing, 1, False)}


def words(change: Row) -> list[str]:
    """What the person has to say as it is."""
    return [change["value"][k] for k in ("name", "line", "word") if k in change["value"]]


def told(change: Row) -> str:
    return BY_ID[change["function"]].does.format(**change["value"])


def listing(known: Row, changes: list[Row]) -> str:
    """What is in the text files that somebody asks for, for the model that reads a request."""
    some = dict.fromkeys(p for c in changes for p in (c["place"]["path"], c["place"].get("second")) if p in known["files"] and "lines" in known["files"][p])
    return "".join(f"\n\nWhat stands in “{path}”:\n" + "\n".join(known["files"][path]["lines"]) for path in some)


def understood(change: Row, answer: Row) -> str:
    """What is not clear about a change to somebody who has only heard the request, or nothing."""
    norm = lambda words: re.sub(r"[\W_]+", "", str(words)).casefold()
    place, value = change["place"], change["value"]
    path = re.sub(r"/?\*?\.?\w{2,4}$" if place["kind"] == "files of a sort" and "*" in answer["path"] else r"/+$", "", answer["path"].strip().removeprefix("~").removeprefix("/home/user").strip("/"))
    there = lambda got, path: norm(got.strip("/ ")) in (norm(path), norm(last(path)))
    right = there(path, place["path"]) and answer["ending"].strip("*. ") == place.get("end", "") and ("second" not in place or there(answer["to"], place["second"]))
    for key, wanted in value.items():
        got = answer[key]
        right = right and (got == wanted if key == "number" else there(got, wanted) if key == "to" else norm(got).removesuffix("txt") == norm(wanted).removesuffix("txt"))
    return "" if right else f"it is not clear that this is meant: {place['says']}: {told(change)}"


def seen(start: Row) -> bool:
    """Whether the terminal is on the screen at the start. A document in front of it covers all of it."""
    return "terminal" in start and not start.get("open")


def away(task: Row) -> list[str]:
    """The names of new text files that go to another folder than the one in which the terminal is, so that somebody has to say so."""
    makes = [c for c in task["changes"] if BY_ID[c["function"]].makes_text and c["function"] != "touch"]
    return [c["value"]["name"] for c in makes if task["start"].get("terminal") != folder_of(c["place"])]


def slip(changes: list[Row], start: Row, request: str) -> str:
    """What the reading model lets pass although nobody says it like this or it could mean something else, or nothing."""
    if m := re.search(r"\b(mkdir|chmod|grep|cp|mv|rm|ls|sudo|bash|executable bit|stdout|regex)\b", request, re.IGNORECASE):
        return f"“{m[0]}” is a word for the terminal, and not one that people say"
    first = re.split(r"[.?!。！？;；]", request)[0] if len(changes) > 1 else request
    if not seen(start) and not re.search(r"\bterminal\b|command line|终端|命令行", first, re.IGNORECASE):
        return "it does not say that all of this is to be done in the terminal, which nobody sees"
    if any(re.search(r"[到进在][^，。；]{0,20}%s\s?(这个|那个)?(文件夹)?(里|下|中|内)|\binto\b[^.,;]{0,30}\b%s\b" % ((re.escape(last(c["place"]["path"])),) * 2), request, re.IGNORECASE) for c in changes if c["function"] == "cp folder"):
        return "the copy goes next to the folder, and not into it"
    if any(c["function"] in ("echo", "nano") for c in changes):
        ends = {c["function"]: re.search({"echo": r"\b(end|bottom|last|append)\b|末|最后|结尾|底", "nano": r"\b(top|first|start|beginning)\b|顶|最前|第一行|开头|最上"}[c["function"]], request, re.IGNORECASE) for c in changes if c["function"] in ("echo", "nano")}
        if not all(ends.values()):
            return "it does not say whether the new line goes to the top or to the end"
    return ""


def sound(plan: Row, lang: str) -> Row:
    """What the model has made up, without anything that is there twice, cannot be typed or does not belong together."""
    fine = lambda words: bool(re.search("[\u4e00-\u9fff]" if lang == "zh" else "[a-z]", words)) and not STRANGE.search(words) and not re.search(r"[/|*<>{}\[\]_#~'&;“”]", words)
    clean = lambda some: [*dict.fromkeys(re.sub(r"^([-*•]|\d+[.、)])\s*", "", s).strip() for s in some if fine(re.sub(r"^([-*•]|\d+[.、)])\s*", "", s)))]
    name = lambda words: re.sub(r"\.\w{2,4}$", "", words).strip()
    out: Row = {"names": [n for n in clean(map(name, plan["names"])) if "." not in n]}
    for kind, least in (("list", 11), ("notes", 6)):
        some = clean(plan[kind]["lines"])
        out[kind] = {"file": name(plan[kind]["file"]), "lines": some, "more": [m for m in clean(plan[kind]["more"]) if m not in some]}
        if len(some) < least or not out[kind]["more"]:
            raise ValueError(f"there are not enough good lines in the {kind}")
    messages, problem = clean(plan["log"]["messages"]), plan["log"]["problem"].strip()
    if len(messages) < 5 or not 0 < sum(problem in m for m in messages) < len(messages) / 2 or any(problem.casefold() in m.casefold() and problem not in m for m in messages) or not fine(problem):
        raise ValueError("the word to look for has to stand in one, two or three of the messages, always written alike")
    out["log"] = {"file": name(plan["log"]["file"]), "messages": messages, "problem": problem}
    script = [s.strip() for s in plan["script"]["lines"] if s.strip() and not s.startswith("#!")]
    if not all(re.fullmatch(r"#.*|(mkdir|cp|mv|echo|ls|cat)\b[^;&|`$(]*", s) for s in script) or len(script) < 2 or re.search(r"\bdate\b", " ".join(script)):
        raise ValueError("the script may only use mkdir, cp, mv, echo, ls and cat, one in every line")
    out["script"] = {"file": name(plan["script"]["file"]), "lines": script}
    files = [out[k]["file"] for k in FILES]
    if not all(map(fine, files)) or len({f.casefold() for f in (*files, *out["names"])}) < 4 + len(out["names"]) or len(out["names"]) < 3:
        raise ValueError("there are not enough different names of files")
    return out


def plan(known: Row, writer: Model, rng: random.Random) -> Row:
    """What an open-weight model makes up for the text files of this person."""
    line, name = text(44, 2), text(28, 2)
    form = record(list=record(file=name, lines=listed(text(28, 2), 14, 18), more=listed(text(28, 2), 3)), notes=record(file=name, lines=listed(line, 8, 10), more=listed(line, 3)),
                  log=record(file=name, messages=listed(text(50, 6), 7, 8), problem=text(16, 2)), script=record(file=name, lines=listed(text(60, 4), 3, 6)), names=listed(name, 6))
    taken = {Path(p).stem.casefold(): Path(p).stem for p in known["files"]}
    files = "\n".join(f"- {name}" for name in taken.values())
    prompt = PROMPTS["texts"].format(name=known["me"]["name"], job=known["me"]["job"] or "an office worker", files=files, language=LANGUAGES[known["lang"]])
    problems: list[str] = []
    for _ in range(TRIES):
        told = f"\n\nAn earlier answer was refused: {problems[-1]}." if problems else ""
        try:
            made = sound(writer.ask(PROMPTS["writer"].format(language=LANGUAGES[known["lang"]]), prompt + told, form, temperature=0.8, seed=rng.randrange(1 << 30), tokens=3000), known["lang"])
            if there := [made[k]["file"] for k in FILES if made[k]["file"].casefold() in taken]:
                raise ValueError(f"there are files with these names already: {', '.join(there)}")
            return made
        except (Unfinished, ValueError) as problem:
            problems.append(str(problem))
    raise ValueError(f"nothing useful after {TRIES} tries: {'; '.join(problems)}")


def put(known: Row, made: Row, rng: random.Random) -> tuple[Row, dict[str, str]]:
    """The description of the computer with the new files, and what is in them. In the list some lines are there twice."""
    all_paths = home.paths(known)
    folder = rng.choice([p for p in all_paths if home.is_folder(all_paths, p) and p not in home.STANDARD and not STRANGE.search(p)])
    some = made["list"]["lines"]
    twice = [*some, *rng.sample(some, 2)]
    rng.shuffle(twice)
    now, log = datetime.combine(date.fromisoformat(known["today"]), datetime.min.time()) - timedelta(days=3), []
    for _ in range(rng.randint(34, 56)):
        now += timedelta(minutes=rng.randint(4, 170))
        rare = rng.random() < 0.25
        log.append(f"{now:%Y-%m-%d %H:%M} {rng.choice([m for m in made['log']['messages'] if (made['log']['problem'] in m) == rare])}")
    files = {
        "list": (f"{folder}/{made['list']['file']}.txt", twice), "notes": (f"{folder}/{made['notes']['file']}.txt", made["notes"]["lines"]),
        "log": (f"{rng.choice((folder, folder, 'Downloads'))}/{made['log']['file']}.log", log), "script": (f"{folder}/{made['script']['file']}.sh", ["#!/bin/bash", *made["script"]["lines"]]),
    }
    if any(path in known["files"] for path, _ in files.values()):
        raise ValueError("a file with this name is there already")
    texts: Row = {k: {"path": path} | {x: made[k][x] for x in ("more", "problem") if x in made[k]} for k, (path, _) in files.items()} | {"names": made["names"]}
    return known | {"files": known["files"] | {path: {"kind": Path(path).suffix[1:], "lines": there} for path, there in files.values()}, "texts": texts}, {path: "\n".join(there) + "\n" for path, there in files.values()}


def write(homes: Path, writer: Model, at_once: int) -> None:
    """Text files for everybody who has a home folder and no such files yet."""
    def one(folder: Path) -> str:
        known, rng = json.loads((folder / "files.json").read_text(encoding="utf-8")), random.Random(f"{folder.name} texts")
        if "texts" in known:
            return f"{folder.name}: there already"
        try:
            known, texts = put(known, plan(known, writer, rng), rng)
        except ValueError as problem:
            return f"{folder.name}: {problem}"
        for path, there in texts.items():
            (folder / "home" / path).write_text(there, encoding="utf-8")
        # The old file may be the same one as in another folder with homes.
        (folder / "files.new").write_text(json.dumps(known, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(folder / "files.new", folder / "files.json")
        return f"{folder.name}: {', '.join(texts)}"

    with ThreadPoolExecutor(at_once) as pool:
        for line in pool.map(one, [p.parent for p in sorted(homes.glob("*/files.json"))]):
            print(line, flush=True)
