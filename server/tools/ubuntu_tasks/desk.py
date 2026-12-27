"""Puts a task on the Ubuntu desktop, and says at any time what has changed there since the start.

    task = Started(desktop, row, worlds)
    task.trail()    after any action: {"files", "trash", "bookmarks", "starred", "open": {file: {"undo": [titles, the first one first], "redo": [...]}}}
    task.look()     at the end: {"done": True, "changed": {name: [before, now]}, "unasked": [names], "missing": [names]}
    task.past()     after that: [names] of what nobody asked for and was there at some time, although it is gone again

`look` takes the keyboard away from LibreOffice, and `past` undoes everything, so nobody can go on working after them.
"""

import base64
import io
import json
import re
import secrets
import subprocess
import tarfile
import tempfile
import threading
import time
import zipfile
from functools import cached_property, lru_cache, reduce
from itertools import product
from operator import or_
from pathlib import Path
from typing import Any

import numpy as np
from desktops import desktop as desktops, dock
from desktops.desktop import Desktop, in_time, podman

from .compare import differences, heard, same, settled
from .switches import UNTOUCHED

HERE = Path(__file__).parent
CODE = (HERE / "inside.py").read_text(encoding="utf-8")
OFFICE = ("xlsx", "docx", "pptx")
# As the button at the side of the screen starts it.
BROWSER = ["/usr/bin/google-chrome", "--remote-debugging-port=1337"]
CALM_SECONDS = 0.7
CALM_LIMIT = 6.0
CURSOR_PIXELS = 300
# What nobody says who asks for numbers in a list, two decimals, percent or commas, with the commands behind the lists and dialogs that do: 1) or 1. or (1), with commas or without them, with decimals or without them.
LEFT_OPEN = {"DefaultNumbering": ("SetNumber", (1, 2, 3)), "NumberFormatDecimal": ("NumberFormatValue", (2,)), "NumberFormatPercent": ("NumberFormatValue", (10,)), "NumberFormatThousands": ("NumberFormatValue", (4,))}
Row = dict[str, Any]


def otherwise(steps: list[Row]) -> list[list[Row]]:
    """These steps, and whatever else is as right as they are."""

    def options(one: Row) -> list[Row]:
        command, numbers = LEFT_OPEN.get(one.get("command", ""), ("", ()))
        return [one, *(one | {"command": command, "args": {command: n}} for n in numbers)]

    return [[*some] for some in product(*map(options, steps))]


def fitted(file: str, steps: list[Row], wanted: Row) -> Row:
    """How wide a column gets that fits its text depends on how large the window shows it."""
    names = {f"{file}: sheet {s['at']['sheet']}.{s['at']['columns'][0]}.Width" for s in steps if s.get("name") == "optimal width"}
    return {k: {"about": v} if k in names else v for k, v in wanted.items()}


def inside(desktop: Desktop, command: str, /, **ask: Any) -> Row:
    """Runs a command of inside.py in the container of the desktop."""
    run = podman("exec", "-i", "--workdir", "/home/user", desktop.name, "python3", "-I", "-c", CODE, command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    with in_time(run):
        out, err = run.communicate(json.dumps(ask).encode())
    if run.returncode:
        raise RuntimeError(f"{command} failed: {err.decode(errors='replace')[-800:]}")
    return json.loads(out)


def packed(home: Path) -> bytes:
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w") as tar:
        tar.add(home, ".", filter=lambda i: i.replace(uid=1000, gid=1000, mode=0o755 if i.isdir() else 0o644, deep=False))
    return data.getvalue()


def copy_home(desktop: Desktop, home: Path) -> None:
    run = podman("exec", "-i", desktop.name, "tar", "-xf", "-", "-C", "/home/user", "--no-same-owner", stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    with in_time(run):
        _, err = run.communicate(packed(home))
    if run.returncode:
        raise RuntimeError(f"the files could not be copied: {err.decode(errors='replace')[-500:]}")


def in_one(book: bytes) -> bytes:
    """The same workbook with texts in one piece. LibreOffice cuts a text with both Chinese and other letters into pieces with a font each, and these keep their look when the cell gets a new one. Pieces that differ in more than the font stay."""
    def whole(text: re.Match[str]) -> str:
        looks = {re.sub(r"<(?:rFont|family|charset|scheme) [^>]*/>", "", look) for look in re.findall(r"<rPr>(.*?)</rPr>", text[0])}
        return text[0] if len(looks) > 1 else f'<si><t xml:space="preserve">{"".join(re.findall(r"<t(?: [^>]*)?>(.*?)</t>", text[0], re.DOTALL))}</t></si>'

    with zipfile.ZipFile(io.BytesIO(book)) as old, zipfile.ZipFile(out := io.BytesIO(), "w", zipfile.ZIP_DEFLATED) as new:
        for part in old.infolist():
            data = old.read(part)
            new.writestr(part, re.sub(r"<si><r>.*?</si>", whole, data.decode(), flags=re.DOTALL).encode() if part.filename == "xl/sharedStrings.xml" else data)
    return out.getvalue()


class Office:
    """LibreOffice without a screen, in a container of its own, which is started when something is asked for the first time. office.py says what it can be asked."""

    program = "office.py"

    def __init__(self) -> None:
        self.busy, self.name = threading.Lock(), f"opendive-office-{secrets.token_hex(4)}"
        self.folder = tempfile.TemporaryDirectory(prefix="ubuntu-tasks")
        Path(self.folder.name).chmod(0o777)

    @cached_property
    def process(self) -> subprocess.Popen[str]:
        name = desktops.image(desktops.IMAGES / "ubuntu", "training")
        return podman("run", "--rm", "-i", "--name", self.name, "--replace", "--pull", "never", "--network", "none", "--cap-drop=all", "--security-opt=no-new-privileges", "--log-driver", "none", "--entrypoint", "python3",
                              "-v", f"{HERE}:/code:ro", "-v", f"{self.folder.name}:/files", name, "-I", f"/code/{self.program}", stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)

    def __enter__(self) -> "Office":
        return self

    def __exit__(self, *_: Any) -> None:
        if "process" in vars(self):
            with in_time(self.process, self.name):
                self.process.communicate()
        self.folder.cleanup()

    def ask(self, **ask: Any) -> Row:
        if "process" in vars(self) and self.process.poll() is not None:
            del self.process
        with in_time(self.process, self.name):
            self.process.stdin.write(json.dumps(ask) + "\n")
            self.process.stdin.flush()
            answer = json.loads(self.process.stdout.readline())
        if "error" in answer:
            raise ValueError(answer["error"])
        return answer["facts"]

    def put(self, name: str, content: bytes) -> str:
        """Makes a file known to the office and returns its path there."""
        path = Path(self.folder.name) / name
        path.write_bytes(content)
        path.chmod(0o666)
        return f"/files/{name}"

    def get(self, name: str) -> bytes:
        """A file that LibreOffice has written, for somebody to work with."""
        written = (Path(self.folder.name) / name).read_bytes()
        return in_one(written) if name.endswith(".xlsx") else written

    def after(self, path: Path, steps: list[Row]) -> Row:
        """What counts in a file after these steps."""
        with self.busy:
            return settled(self.ask(open=self.put(f"start{path.suffix}", path.read_bytes()), steps=self.with_pictures(path, steps)))

    def with_pictures(self, path: Path, steps: list[Row]) -> list[Row]:
        """Pictures are named by their paths below the home folder."""
        home = next((p for p in path.parents if p.name == "home"), path.parent)
        known = lambda s: s | {"args": s["args"] | {"path": self.put(f"picture {Path(s['args']['path']).name}", (home / s["args"]["path"]).read_bytes())}} if s.get("name") == "picture" else s
        return [known(s) for s in steps]


class Window(Office):
    """LibreOffice in a window on a screen that nobody looks at."""

    program = "window.py"

    def seen(self, path: Path, changes: list[list[Row]]) -> list[int]:
        """How many points of the picture are different after each of these changes, one after the other, where the change was made."""
        with self.busy:
            return self.ask(open=self.put(f"start{path.suffix}", path.read_bytes()), changes=[self.with_pictures(path, steps) for steps in changes])

    def apart(self, one: Path, other: Path, at: Row) -> int:
        """How many points of the picture are different between two files, with this place on the screen."""
        with self.busy:
            return self.ask(open=self.put(f"one{one.suffix}", one.read_bytes()), other=self.put(f"other{other.suffix}", other.read_bytes()), at=at)


class Shell(Office):
    """The shell of the desktop without a screen."""

    program = "shell.py"

    def after(self, home: Path, ways: list[list[str]]) -> list[Row]:
        """What is different among the files after the commands of each way."""
        with self.busy:
            return self.ask(home=self.put("home.tar", packed(home)), ways=ways)


@lru_cache(1)
def office() -> Office:
    return Office()


@lru_cache(64)
def untouched(path: Path) -> Row:
    return office().after(path, [])


def calm(desktop: Desktop, limit: float = CALM_LIMIT) -> None:
    """Waits until the picture below the clock shows nothing new. A cursor may blink, and so does the frame of a selected box on a slide."""
    end, known, since = time.monotonic() + limit, [], time.monotonic()
    while time.monotonic() < end:
        now = desktop.screen().pixels[40:]
        if all(np.count_nonzero((now != picture).any(2)) > CURSOR_PIXELS for picture in known):
            known, since = [*known[-3:], now], time.monotonic()
        elif time.monotonic() - since > CALM_SECONDS:
            return
        time.sleep(0.15)


class Started:
    """One task on one desktop that nobody has used yet."""

    def __init__(self, desktop: Desktop, row: Row, worlds: str | Path):
        self.desktop, self.row, self.home = desktop, row, Path(worlds) / row["contents"] / "home"
        start = row["start"]
        copy_home(desktop, self.home)
        inside(desktop, "prepare", **{k: start[k] for k in ("trash", "settings", "preferences", "bookmarks", "web") if k in start})
        if "dock" in start:
            dock.put(desktop, start["dock"])
        self.also = {"settings": {"settings": True}, "browser": {"preferences": [*UNTOUCHED]}, "browsing": {"preferences": [*UNTOUCHED], "web": True}}.get(row["app"], {})
        self.begun = inside(desktop, "look", copy=[], **self.also)
        goals = [row["goal"], *([row["instead"]] if "instead" in row else [])]
        self.words = [t for goal in goals for t in goal.get("typed", [])]
        self.ways, *self.instead = [self._ways(goal) for goal in goals]
        # Where a list has numbers already, any other numbers are what the other half asks for, and those that are there are nothing that was done.
        self.instead = [[way for way in ways if way] for ways in self.instead]
        if "folder" in start:
            place = start["folder"] if ":" in start["folder"] else f"/home/user/{start.get('chosen') or start['folder']}".rstrip("/")
            inside(desktop, "launch", command=["nautilus", *(["--select"] if start.get("chosen") else []), place])
            self._window(1)
        if "terminal" in start:
            inside(desktop, "launch", command=["gnome-terminal", f"--working-directory=/home/user/{start['terminal']}"])
            self._window(1)
            if start.get("listed"):
                calm(desktop)
                desktop.act({"type": "computer.text", "text": "ls"})
                desktop.act({"type": "computer.hotkey", "keys": ["enter"]})
        for n, one in enumerate(start.get("open", ()), 1):
            inside(desktop, "launch", command=["soffice", f"/home/user/{one['file']}"])
            inside(desktop, "office", file=one["file"], at=one.get("at", {}))
        if "panel" in start:
            inside(desktop, "launch", command=["gnome-control-center", start["panel"]])
            self._window(1)
        if "browser" in start:
            inside(desktop, "launch", command=BROWSER)
            self._window(1)
            inside(desktop, "browse", page=start["browser"])
        calm(desktop)
        for keys in start.get("keys", ()):
            desktop.act({"type": "computer.hotkey", "keys": keys})
            calm(desktop)
        inside(desktop, "launch", command=["python3", "-I", "-c", CODE, "watch", json.dumps({"settings": row["app"] == "settings", "web": row["app"] == "browsing"})])

    def _ways(self, goal: Row) -> list[Row]:
        return [reduce(or_, some) for some in product(*(self._wanted(part) for part in goal.get("parts", [goal])))]

    def _wanted(self, goal: Row) -> list[Row]:
        """What is different afterwards, for every way to do it."""
        if "file" not in goal:
            return [heard({k: self._content(v) for k, v in way.items()}, self.words) for way in goal["ways"]]
        file = goal["file"]
        before = heard(untouched(self.home / file), self.words)
        return [fitted(file, steps, {f"{file}: {k}": now for k, (_, now) in differences(before, heard(office().after(self.home / file, steps), self.words)).items()}) for way in goal["ways"] for steps in otherwise(way)]

    def _content(self, wanted: Any) -> Any:
        """What home.py and terminal.py say of files, as the contents of these files."""
        known = self.begun["files"] | self.begun["trash"]
        if not isinstance(wanted, dict) or "anywhere" in wanted or "names" in wanted:
            return wanted
        if "is" in wanted:
            return wanted["is"]
        if "tree" in wanted:
            above = f"{wanted['tree']}/"
            return {path.removeprefix(above): there for path, there in known.items() if path.startswith(above)}
        if "in" in wanted:
            path, name = wanted["in"]
            return known[path][name]
        return known[wanted["as"]] if "as" in wanted else {name: known[path] for name, path in wanted["zip"].items()}

    def _window(self, count: int) -> None:
        end = time.monotonic() + 30
        while len(self.desktop.observe().state["windows"]) < count:
            if time.monotonic() > end:
                raise TimeoutError("no window has opened")
            time.sleep(0.2)

    def _changed(self, file: str, copy: Row) -> Row:
        with office().busy:
            saved = office().put(f"now.{copy['kind']}", base64.b64decode(copy["file"]))
            facts = settled(office().ask(open=saved, **({"steps": []} if copy["kind"] == "pptx" else {})))
        return {f"{file}: {k}": [a, b] for k, (a, b) in differences(heard(untouched(self.home / file), self.words), heard(facts, self.words)).items()}

    def trail(self) -> Row:
        """What has happened so far, without getting in the way of whoever is working."""
        return inside(self.desktop, "trail")

    def past(self) -> list[str]:
        """What was changed at some time on the way although nobody asked for it, from what was written down on the way, and by undoing everything that was done in the open files.

        While somebody still writes in a box on a slide, LibreOffice does not give back how its letters looked before. `trail` shows how often they changed.
        """
        out = dict.fromkeys(name for then in inside(self.desktop, "seen")["seen"] for name in self._moved(then) if all(self._elsewhere(name, way) for way in self.ways))
        for file, some in self.trail()["open"].items():
            for _ in some["undo"]:
                copy = inside(self.desktop, "undo", file=file)
                changed = self._changed(file, copy) if copy else {}
                out |= dict.fromkeys(k for k, (before, then) in changed.items() if all(self._aside(k, before, then, way) for way in self.ways))
        return [*out]

    @staticmethod
    def _aside(name: str, before: Any, then: Any, way: Row) -> bool:
        """Whether this does not lead to the goal. What the goal changes too may have been half done at that time, but letters may only look like before or like in the end."""
        # A pivot table is taken back in two steps. After the first one its new tab is still there, without anything in it.
        if any(": pivot of " in k for k in way) and (": sheet Pivot Table_" in name or name.endswith(": sheets") and [s for s in then if not s.startswith("Pivot Table_")] == before):
            return False
        if name not in way or not name.endswith(".portions"):
            return name not in way and not name.endswith((".Name", ".LinkDisplayName"))
        looks = lambda runs: [(n, v) for run in runs or () for n, v in enumerate((run[2] if len(run) == 3 else run[1:]) or ())]
        fine = looks(before) + looks(way[name])
        return any(not any(n == m and same("", v, w) for m, w in fine) for n, v in looks(then))

    @staticmethod
    def _elsewhere(name: str, way: Row) -> bool:
        """Whether this file is none of those that the goal is about. A folder that is made on the desktop has a name of its own at first, and what goes for good may go through the trash."""
        place, _, last = name.rpartition("/")
        return name not in way and not (last == "New Folder" and any(k.rpartition("/")[0] == place and now == "folder" for k, now in way.items())) and not (name.startswith("trash ") and way.get(f"files {name.removeprefix('trash ')}", "") is None)

    def _moved(self, now: Row) -> Row:
        """What is different among the files, the trash, the bookmarks, the stars and the settings. What is in the files of LibreOffice is looked up elsewhere."""
        out = {}
        for kind in ("files", "trash"):
            a, b = heard(self.begun[kind], self.words), heard(now[kind], self.words)
            out |= {f"{kind} {k}": [a.get(k), b.get(k)] for k in sorted({*a, *b}) if a.get(k) != b.get(k) and not (k in a and k in b and Path(k).suffix[1:] in OFFICE)}
        a, b = ({k: UNTOUCHED.get(k) if v is None else v for k, v in some.get("settings", {}).items()} for some in (self.begun, now))
        out |= {f"setting {k}": [a.get(k), b.get(k)] for k in sorted({*a, *b}) if b and a.get(k) != b.get(k)}
        for kind in ("web bookmarks", "web history"):
            a, b = heard(self.begun.get(kind, {}), self.words), heard(now.get(kind, {}), self.words)
            out |= {f"{kind}: {k}": [a.get(k), b.get(k)] for k in sorted({*a, *b}) if kind in now and a.get(k) != b.get(k)}
        return out | {kind: [self.begun[kind], now[kind]] for kind in ("bookmarks", "starred") if self.begun[kind] != now[kind]}

    def look(self) -> Row:
        """What is different from the start, what of it nobody asked for, and what is still missing. `done` is whether everything is right, and `instead` whether it is what `instead` in the row says."""
        now = inside(self.desktop, "look", **self.also, copy=[str(p.relative_to(self.home)) for p in self.home.rglob("*") if p.suffix[1:] in OFFICE])
        changed: Row = {}
        for file, copy in now["copies"].items():
            if copy["open"] or now["files"].get(file) != self.begun["files"].get(file):
                changed |= self._changed(file, copy)
        changed |= self._moved(now)
        # Of the settings that belong to one choice, some may have been right from the start.
        there = {f"setting {k}": UNTOUCHED.get(k) if v is None else v for k, v in now.get("settings", {}).items()} | {k: then for k, (_, then) in changed.items()}
        # Where something only was on the way, there is nothing at the start and nothing in the end.
        there |= {k: None for ways in (self.ways, *self.instead) for way in ways for k, v in way.items() if v is None and k not in there and (kind := k.partition(" ")[0]) in ("files", "trash") and k.partition(" ")[2] not in heard(now[kind], self.words)}

        def nearest(ways: list[Row]) -> Row:
            best = min(({"missing": [k for k, v in way.items() if k not in there or not same(k, there[k], v)], "unasked": [k for k in changed if k not in way]} for way in ways), key=lambda r: (len(r["unasked"]), len(r["missing"])))
            return {"done": not best["missing"] and not best["unasked"], "changed": changed} | best

        return nearest(self.ways) | {"instead": nearest(ways)["done"] for ways in self.instead}
