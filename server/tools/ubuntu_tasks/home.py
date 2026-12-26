"""What can be asked for in the file manager. What comes out of it is worked out here on the list of files.

A place is {"kind", "path", "says"} as for LibreOffice, only with the path of a file or a folder below the home folder. The goal says for
every name of what `desk.Started.look` returns what is there afterwards: None, "folder", {"as": path} for what was at this path at the start,
or {"zip": {name: path}}.
"""

import random
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import PurePosixPath as Path
from typing import Any

Row = dict[str, Any]
STANDARD = ("Desktop", "Documents", "Downloads", "Music", "Pictures", "Public", "Templates", "Videos")


@dataclass(frozen=True)
class Action:
    """`after` turns the paths of the files, one of them and a value into the goal."""

    id: str
    what: str
    does: str
    after: Callable[[list[str], str, Any], Row]
    value: Callable[[random.Random, Row, str], Any] | None = None
    given: str = ""
    clicks: int = 2
    weight: float = 1.0
    typed: bool = False


def paths(known: Row) -> list[str]:
    """All files and all folders with something in them, and the standard ones."""
    files = [p for p in known["files"] if p not in known.get("trash", ())]
    return sorted({*files, *STANDARD, *(str(p) for f in files for p in Path(f).parents if str(p) != ".")})


def is_folder(all_paths: list[str], path: str) -> bool:
    return path in STANDARD or any(p.startswith(f"{path}/") for p in all_paths)


def with_all(all_paths: list[str], path: str) -> list[str]:
    return [p for p in all_paths if p == path or p.startswith(f"{path}/")]


def carried(all_paths: list[str], path: str, to: str, stays: bool = False) -> Row:
    out: Row = {} if stays else {f"files {p}": None for p in with_all(all_paths, path)}
    return out | {f"files {to}{p[len(path):]}": "folder" if is_folder(all_paths, p) else {"as": p} for p in with_all(all_paths, path)}


def folder_name(rng: random.Random, known: Row, path: str) -> str | None:
    taken = {Path(p).name.casefold() for p in paths(known)}
    free = [n for n in known["short"]["folders"] if n.casefold() not in taken]
    return rng.choice(free) if free else None


def file_name(rng: random.Random, known: Row, path: str) -> str | None:
    taken = {Path(p).stem.casefold() for p in paths(known)}
    free = [n for n in known["short"]["names"] if n.casefold() not in taken]
    return rng.choice(free) if free else None


def other_folder(rng: random.Random, known: Row, path: str) -> str | None:
    all_paths = paths(known)
    free = [p for p in all_paths if is_folder(all_paths, p) and p != str(Path(path).parent) and not p.startswith(path) and p not in ("Music", "Public", "Templates", "Videos") and f"{p}/{Path(path).name}" not in all_paths]
    return rng.choice(free) if free else None


def renamed(path: str, to: str) -> str:
    return str(Path(path).with_name(to + Path(path).suffix))


ACTIONS = [
    Action("view.new-folder", "folder", "there is a new empty folder in it, called “{value}”", lambda all_paths, p, v: {f"files {p}/{v}": "folder"}, folder_name, "the name of the new folder", 4, 1.5, typed=True),
    Action("view.rename", "file", "it is called “{value}”", lambda all_paths, p, v: carried(all_paths, p, renamed(p, v)), file_name, "the new name", 3, 2, typed=True),
    Action("view.rename folder", "own folder", "it is called “{value}”", lambda all_paths, p, v: carried(all_paths, p, str(Path(p).with_name(v))), folder_name, "the new name", 3, 1, typed=True),
    Action("view.cut", "file", "it is in the folder “{value}” and no longer where it was", lambda all_paths, p, v: carried(all_paths, p, f"{v}/{Path(p).name}"), other_folder, "the path of the folder", 4, 3),
    Action("view.copy", "file", "there is a copy of it in the folder “{value}”", lambda all_paths, p, v: carried(all_paths, p, f"{v}/{Path(p).name}", stays=True), other_folder, "the path of the folder", 4, 2),
    Action("view.move-to-trash", "file", "it is in the trash", lambda all_paths, p, v: {f"files {q}": None for q in with_all(all_paths, p)} | {f"trash {p}": {"as": p}}, clicks=1, weight=2),
    Action("view.restore-from-trash", "in the trash", "it is back in the folder where it was, and no longer in the trash", lambda all_paths, p, v: {f"trash {p}": None, f"files {p}": {"as": p}}, clicks=1, weight=1.5),
    Action("view.delete-from-trash", "in the trash", "it is gone for good, also from the trash", lambda all_paths, p, v: {f"trash {p}": None}, clicks=3),
    Action("view.compress", "file", "next to it there is a zip file with it inside, called “{value}”", lambda all_paths, p, v: {f"files {Path(p).with_name(v + '.zip')}": {"zip": {Path(p).name: p}}}, file_name, "the name of the zip file", 4, 1.5, typed=True),
    Action("win.bookmark-current-location", "own folder", "it has been added to the bookmarks at the side of the file manager", lambda all_paths, p, v: {"bookmarks": [f"file:///home/user/{p}"]}, clicks=1),
]
BY_ID = {a.id: a for a in ACTIONS}


def places(known: Row) -> list[Row]:
    all_paths = paths(known)
    out = []
    for p in all_paths:
        folder = is_folder(all_paths, p)
        where = f"in the folder “{Path(p).parent}”" if str(Path(p).parent) != "." else "in the home folder"
        if folder:
            out.append({"kind": "folder", "path": p, "says": f"the folder “{Path(p).name}” {where}"})
            if p not in STANDARD:
                out.append({"kind": "own folder", "path": p, "says": f"the folder “{Path(p).name}” {where}"})
        else:
            out.append({"kind": "file", "path": p, "says": f"the file “{Path(p).name}” {where}"})
    return out + [{"kind": "in the trash", "path": p, "says": f"the file “{Path(p).name}” in the trash"} for p in known.get("trash", ())]
