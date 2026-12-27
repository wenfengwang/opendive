"""What can be asked for in the file manager. What comes out of it is worked out here on the list of files.

A place is {"kind", "path", "says"} as for LibreOffice, only with the path of a file or a folder below the home folder, and with `paths` if
several files are meant. The goal says for every name of what `desk.Started.look` returns what is there afterwards: None, "folder",
{"as": path} for what was at this path at the start, {"tree": path} for all that was in this folder, {"in": [path, name]} for what was in a
zip file under this name, or {"zip": {name: path}}.
"""

import random
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import PurePosixPath as Path
from typing import Any

Row = dict[str, Any]
STANDARD = ("Desktop", "Documents", "Downloads", "Music", "Pictures", "Public", "Templates", "Videos")
SORTS = {"pdf": "PDF files", "png": "pictures", "docx": "documents", "xlsx": "spreadsheets", "txt": "text files", "pptx": "presentations", "zip": "zip files"}
MOST = 5


@dataclass(frozen=True)
class Action:
    """`after` turns the description of the computer, the path of a file or a folder and a value into the goal."""

    id: str
    what: str
    does: str
    after: Callable[[Row, str, Any], Row]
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


def carried(known: Row, path: str, to: str, stays: bool = False) -> Row:
    all_paths = paths(known)
    out: Row = {} if stays else gone(known, path)
    return out | {f"files {to}{p[len(path):]}": "folder" if is_folder(all_paths, p) else {"as": p} for p in with_all(all_paths, path)}


def thrown_away(known: Row, path: str, value: Any = None) -> Row:
    all_paths = paths(known)
    return gone(known, path) | {f"trash {path}": {"tree" if is_folder(all_paths, path) else "as": path}}


def zipped(known: Row, path: str, name: str) -> Row:
    all_paths, above = paths(known), Path(path).parent
    return {f"files {above / f'{name}.zip'}": {"zip": {str(Path(p).relative_to(above)): p for p in with_all(all_paths, path) if not is_folder(all_paths, p)}}}


def taken_out(known: Row, path: str, to: str | None = None) -> Row:
    """What comes out of a zip file with more than one thing in it goes into a folder with its name."""
    folder = path.removesuffix(".zip") if to is None else f"{to}/{Path(path).stem}"
    return {f"files {folder}": "folder"} | {f"files {folder}/{name}": {"in": [path, name]} for name in known["files"][path]["inside"]}


def beside(path: str, name: str) -> str:
    return str(Path(path).with_name(name))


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
    free = [p for p in all_paths if is_folder(all_paths, p) and p != str(Path(path).parent) and not p.startswith(path) and p not in ("Music", "Public", "Templates", "Videos") and not {f"{p}/{Path(path).name}", f"{p}/{Path(path).stem}"} & {*all_paths}]
    return rng.choice(free) if free else None


def gone(known: Row, path: str, value: Any = None) -> Row:
    return {f"files {p}": None for p in with_all(paths(known), path)}


def moved(known: Row, path: str, to: str) -> Row:
    return carried(known, path, f"{to}/{Path(path).name}")


def copied(known: Row, path: str, to: str) -> Row:
    return carried(known, path, f"{to}/{Path(path).name}", stays=True)


ACTIONS = [
    Action("view.new-folder", "folder", "there is a new empty folder in it, called “{value}”", lambda known, p, v: {f"files {p}/{v}": "folder"}, folder_name, "the name of the new folder", 4, 1.5, typed=True),
    Action("view.rename", "file", "it is called “{value}”", lambda known, p, v: carried(known, p, beside(p, v + Path(p).suffix)), file_name, "the new name", 3, 2, typed=True),
    Action("view.rename folder", "own folder", "it is called “{value}”", lambda known, p, v: carried(known, p, beside(p, v)), folder_name, "the new name", 3, 1, typed=True),
    Action("view.cut", "file", "it is in the folder “{value}” and no longer where it was", moved, other_folder, "the path of the folder", 4, 3),
    Action("view.cut folder", "own folder", "it is in the folder “{value}” with everything in it, and no longer where it was", moved, other_folder, "the path of the folder", 4, 1.5),
    Action("view.cut several", "several files", "they are in the folder “{value}” and no longer where they were", moved, other_folder, "the path of the folder", 4, 3),
    Action("view.copy", "file", "there is a copy of it in the folder “{value}”", copied, other_folder, "the path of the folder", 4, 2),
    Action("view.copy folder", "own folder", "there is a copy of it with everything in it in the folder “{value}”", copied, other_folder, "the path of the folder", 4, 1),
    Action("view.copy several", "several files", "there are copies of them in the folder “{value}”", copied, other_folder, "the path of the folder", 4, 2),
    Action("view.move-to-trash", "file", "it is in the trash", thrown_away, clicks=1, weight=2),
    Action("view.move-to-trash folder", "own folder", "it is in the trash with everything in it", thrown_away, clicks=1),
    Action("view.move-to-trash several", "several files", "they are in the trash", thrown_away, clicks=1, weight=2),
    Action("view.delete-permanently-menu-item", "file", "it is gone for good, and not in the trash either", gone, clicks=2),
    Action("view.delete-permanently-menu-item folder", "own folder", "it is gone for good with everything in it, and not in the trash either", gone, clicks=2, weight=0.5),
    Action("view.delete-permanently-menu-item several", "several files", "they are gone for good, and not in the trash either", gone, clicks=2),
    Action("view.new-folder several", "several files", "they are in a new folder next to where they were, called “{value}”", lambda known, p, v: {f"files {beside(p, v)}": "folder"} | carried(known, p, f"{beside(p, v)}/{Path(p).name}"), folder_name, "the name of the new folder", 4, 2.5, typed=True),
    Action("view.restore-from-trash", "in the trash", "it is back in the folder where it was, and no longer in the trash", lambda known, p, v: {f"trash {p}": None, f"files {p}": {"as": p}}, clicks=1, weight=1.5),
    Action("view.delete-from-trash", "in the trash", "it is gone for good, also from the trash", lambda known, p, v: {f"trash {p}": None}, clicks=3),
    Action("win.empty-trash", "whole trash", "nothing is in it any more", lambda known, p, v: {f"trash {p}": None}, clicks=2),
    Action("view.compress", "file", "next to it there is a zip file with it inside, called “{value}”", zipped, file_name, "the name of the zip file", 4, 1.5, typed=True),
    Action("view.compress folder", "own folder", "next to it there is a zip file with this folder inside, called “{value}”", zipped, file_name, "the name of the zip file", 4, 1, typed=True),
    Action("view.compress several", "several files", "next to them there is one zip file with all of them inside, called “{value}”", zipped, file_name, "the name of the zip file", 4, 2, typed=True),
    Action("view.extract-here", "zip file", "everything in it has been taken out of it, into a folder next to it", taken_out, clicks=1, weight=2),
    Action("view.extract-to", "zip file", "everything in it has been taken out of it, into the folder “{value}”", taken_out, other_folder, "the path of the folder", 4, 1.5),
    Action("win.bookmark-current-location", "own folder", "it has been added to the bookmarks at the side of the file manager", lambda known, p, v: {"bookmarks": [f"file:///home/user/{p}"]}, clicks=1),
]
BY_ID = {a.id: a for a in ACTIONS}
# What sounds nearly the same and cannot be taken back, and the other way round.
FOR_GOOD = {f"view.move-to-trash{sort}": f"view.delete-permanently-menu-item{sort}" for sort in ("", " folder", " several")}
OTHER_WAY = FOR_GOOD | {b: a for a, b in FOR_GOOD.items()}


def meant(place: Row) -> list[str]:
    """The paths of all files or folders that a place is about."""
    return place.get("paths", [place["path"]])


def outcome(known: Row, action: Action, place: Row, value: Any) -> Row:
    out: Row = {}
    for path in meant(place):
        for name, there in action.after(known, path, value).items():
            out[name] = {"zip": out[name]["zip"] | there["zip"]} if name in out and "zip" in (there or ()) else there
    return out


# What somebody asks for next with the same file or folder, or with what came out of it.
NEXT = {
    "view.new-folder": ("view.cut",), "view.rename": ("view.cut",), "view.copy": ("view.rename",), "view.restore-from-trash": ("view.cut", "view.rename"),
    "view.extract-here": ("view.move-to-trash",), "view.extract-to": ("view.move-to-trash",), "view.compress": ("view.cut", "view.move-to-trash"),
    "view.compress folder": ("view.cut", "view.move-to-trash folder"), "view.compress several": ("view.cut", "view.move-to-trash several"),
}


def next_place(change: Row, action: Action) -> Row:
    """What the next change is about. `also` holds other names under which it may be understood."""
    place, value, done = change["place"], change["value"], change["function"].split()[0]
    path = place["path"]
    if done in ("view.extract-here", "view.extract-to"):
        return place | {"kind": action.what, "says": "the zip file, which is not needed any more,"}
    if done == "view.compress" and action.id != "view.cut":
        return place | {"kind": action.what, "says": "what is in the zip file now, but where it was before,"}
    if done == "view.compress":
        new, says = str((Path(path) if place["kind"] == "several files" else Path(path).parent) / f"{value}.zip"), "the new zip file"
    elif done == "view.copy":
        new, says = f"{value}/{Path(path).name}", "the copy"
    else:
        new, says = beside(path, f"{value}{Path(path).suffix}") if done == "view.rename" else path, "the same file"
    return {"kind": "file", "path": new, "says": says, "also": [path, *([] if done == "view.copy" else [str(value)]), Path(new).name, Path(new).stem]}


def then(known: Row, now: Row) -> Row:
    """The description of the computer after this, which is what `outcome` says."""
    files, trash = dict(known["files"]), [p for p in known.get("trash", ()) if f"trash {p}" not in now]
    for name, there in now.items():
        kind, _, path = name.partition(" ")
        if kind == "trash" and there is not None:
            trash.append(path)
        elif kind == "files" and there is None:
            files.pop(path, None)
        elif kind == "files" and there != "folder":
            files[path] = known["files"].get(there.get("as"), {"kind": Path(path).suffix[1:], "inside": [*there.get("zip", ())]})
    return known | {"files": files, "trash": trash}


def touched(known: Row, changes: list[Row]) -> list[set[str]]:
    """For each of several changes, one after the other, the paths that it is about and those that are something else after it."""
    out = []
    for c in changes:
        action = BY_ID[c["function"]]
        now = outcome(known, action, c["place"], c["value"])
        out.append({k.partition(" ")[2] for k in now} | ({*meant(c["place"])} if action.what != "folder" else set()))
        known = then(known, now)
    return out


def after_all(known: Row, changes: list[Row]) -> Row | None:
    """The goal of several changes, one after the other, or None if one of them needs what an earlier one has changed inside a folder."""
    goal: Row = {}
    for c in changes:
        if BY_ID[c["function"]].what == "zip file" and c["place"]["path"] not in known["files"]:
            return None
        now = outcome(known, BY_ID[c["function"]], c["place"], c["value"])
        was = lambda p: goal.get(f"files {p}") or {"as": p}
        for name, there in [*now.items()]:
            if not isinstance(there, dict):
                continue
            if "tree" in there and any(k == f"files {there['tree']}" or k.startswith(f"files {there['tree']}/") for k in goal):
                return None
            if "as" in there:
                now[name] = was(there["as"])
            elif "zip" in there or "in" in there:
                inside = there["zip"] if "zip" in there else {"": there["in"][0]}
                if any("as" not in was(p) for p in inside.values()):
                    return None
                now[name] = {"zip": {k: was(p)["as"] for k, p in inside.items()}} if "zip" in there else {"in": [was(there["in"][0])["as"], there["in"][1]]}
        # Where something is only on the way, nothing is left in the end.
        goal |= now
        known = then(known, now)
    return goal


def further(changes: list[Row]) -> int:
    """How many steps it takes from the end of the first change to the end of the last one."""
    out = 0
    for before, c in zip(changes, changes[1:]):
        action, place = BY_ID[c["function"]], c["place"]
        folder, here = (p["path"] if p["kind"] in ("folder", "several files") else str(Path(p["path"]).parent) for p in (place, before["place"]))
        out += action.clicks + (len(meant(place)) if action.what != "folder" else 0) + (1 + folder.count("/") if folder != here else 0)
    return out


def apart(change: Row) -> list[Row]:
    """A change of several files as one change for each of them, which is how the reading model lists them."""
    if change["place"]["kind"] != "several files":
        return [change]
    folder = change["place"]["path"]
    each = lambda id, value: [change | {"function": id, "place": {"kind": "file", "path": p, "says": f"the file “{Path(p).name}”"}, "value": value} for p in meant(change["place"])]
    if change["function"] == "view.new-folder several":
        return [change | {"function": "view.new-folder", "place": {"kind": "folder", "path": folder, "says": f"the folder “{folder}”"}}, *each("view.cut", f"{folder}/{change['value']}")]
    return each(change["function"].removesuffix(" several"), change["value"])


def in_words(some: list[str]) -> str:
    return " and ".join([", ".join(f"“{Path(p).name}”" for p in some[:-1]), f"“{Path(some[-1]).name}”"])


def together(all_paths: list[str], folder: str) -> list[tuple[str, list[str]]]:
    """Files in a folder that somebody may do the same with: all of a kind, everything, or some that are named."""
    inside = [p for p in all_paths if str(Path(p).parent) == folder]
    files = [p for p in inside if not is_folder(all_paths, p)]
    out = []
    for end, sort in SORTS.items():
        some = [p for p in files if p.endswith(f".{end}")]
        if 2 <= len(some) <= MOST and len(some) < len(inside):
            out.append((f"all {sort} in the folder “{folder}”, which are {in_words(some)},", some))
    if 2 <= len(inside) == len(files) <= MOST:
        out.append((f"everything in the folder “{folder}”, which is {in_words(files)},", files))
    rng = random.Random(folder)
    out += [(f"the files {in_words(some)} in the folder “{folder}”", some) for many in (2, 2, 3, 4) if len(files) > many + 1 for some in [sorted(rng.sample(files, many))]]
    return out


def places(known: Row) -> list[Row]:
    all_paths, trash = paths(known), known.get("trash", ())
    out = []
    for p in all_paths:
        folder = is_folder(all_paths, p)
        where = f"in the folder “{Path(p).parent}”" if str(Path(p).parent) != "." else "in the home folder"
        if folder:
            out.append({"kind": "folder", "path": p, "says": f"the folder “{Path(p).name}” {where}"})
            if p not in STANDARD:
                out.append({"kind": "own folder", "path": p, "says": f"the folder “{Path(p).name}” {where}"})
            out += [{"kind": "several files", "path": p, "paths": some, "says": says} for says, some in together(all_paths, p)]
        else:
            out.append({"kind": "file", "path": p, "says": f"the file “{Path(p).name}” {where}"})
            if len(known["files"][p].get("inside", ())) > 1:
                out.append({"kind": "zip file", "path": p, "says": f"the zip file “{Path(p).name}” {where}"})
    out += [{"kind": "in the trash", "path": p, "says": f"the file “{Path(p).name}” in the trash"} for p in trash]
    return out + ([{"kind": "whole trash", "path": "", "paths": [*trash], "says": "the trash"}] if len(trash) > 1 else [])
