"""A whole list: moves the icons in every session, looks into other sessions for what is under a name, and checks the new list."""

import hashlib
import json
import os
import re
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator, Sequence
from functools import partial
from multiprocessing import Pool
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from .bar import BAR, FIRST, LAST, NAME_HIGH, Bar, Drawn, Icons, Stay, bar_of, name_beside, read, usual_dots
from .session import AROUND, Box, Needs, Row, action_of, covers, key_around, move, pixels, spots, with_picture

MOVED = "moved"
_job: Callable[[Any], Any]


def _start(job: Callable[[Any], Any]) -> None:
    global _job
    _job = job


def _run(task: Any) -> Any:
    return _job(task)


def spread(job: Callable[[Any], Any], tasks: Iterable[Any], workers: int) -> Iterator[Any]:
    """The results in the order of the tasks. Each worker gets the job only once, because it carries all the icons with it."""
    with Pool(workers, _start, (job,)) as pool:
        yield from pool.imap(_run, tasks, chunksize=4)


def lines_of(path: Path) -> list[str]:
    return [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def notes_of(new_list: Path) -> Path:
    return new_list.with_suffix(".icons.jsonl")


def load(session: Row, root: Path) -> dict[str, np.ndarray | None]:
    return {path: read(root / path) for path in dict.fromkeys(u["screen"] for u in session["units"] if u.get("screen"))}


def clicks(session: Row) -> int:
    return sum(x < BAR and FIRST <= y < LAST for unit in session["units"] for _, spot, _ in spots(action_of(unit)) for x, y in [pixels(spot)])


def save(picture: np.ndarray, old: Path, note: Row, out: Path) -> tuple[str, int]:
    name = hashlib.sha256(json.dumps(["icons 2", os.path.realpath(old), note["was"], note["is"], note["dots"], note["after"]]).encode()).hexdigest()[:24]
    path = out / MOVED / name[:2] / f"{name}.webp"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_name(f"{name}.{os.getpid()}.part")
        Image.fromarray(picture).save(part, "WEBP", lossless=True, quality=50, method=2)
        part.replace(path)
    return str(path.relative_to(out)), path.stat().st_size


def change(line: str, root: Path, out: Path, icons: Icons, fills: dict[str, np.ndarray]) -> tuple[str | None, Row, list[tuple[Box, str]]]:
    """The new line, or None if the session stays, a note, and the names under which nothing is known yet."""
    session = json.loads(line)
    note = {"id": session["id"], "clicks on the bar": clicks(session)}
    try:
        units, pictures, drawn = move(session, load(session, root), icons, fills)
    except Stay as why:
        return None, note | {"stays": str(why)}, []
    except Needs as needs:
        return None, note | {"stays": "nothing shows what is under a name"}, needs.args[0]
    saved = {path: save(picture, root / path, drawn, out) for path, picture in pictures.items()}
    for unit in units:
        if unit.get("screen") in saved:
            unit["screen"] = saved[unit["screen"]][0]
    return json.dumps(session | {"units": units}, ensure_ascii=False), note | drawn | {"pictures": len(saved), "bytes": sum(size for _, size in saved.values())}, []


def without_name(task: tuple[Path, str], icons: Icons, want: dict[Box, set[str]]) -> list[tuple[str, np.ndarray]]:
    """What the pictures of a session show in the wanted boxes while no name is there."""
    root, line = task
    paths, found = list(dict.fromkeys(u["screen"] for u in json.loads(line)["units"] if u.get("screen"))), []
    seen = lambda path: (picture := read(root / path)) is not None and (bar := bar_of(picture, icons)) and (picture, bar)
    if not any(seen(path) for path in dict.fromkeys(paths[:1] + paths[-1:])):
        return []
    for picture, bar in filter(None, map(seen, paths)):
        for box, keys in want.items():
            (left, top, right, low), (up, down, side) = box, AROUND
            if not covers(picture, bar, (left, top - up, right + side, low + down)) and (key := key_around(picture, box)) in keys:
                found.append((key, picture[top : low + 1, left : right + 1].copy()))
    return found


def search(want: dict[Box, set[str]], lists: Sequence[Path], icons: Icons, workers: int) -> dict[str, np.ndarray]:
    """What is under each wanted name, if nine out of ten pictures agree. It's empty if none shows it."""
    tasks = {json.loads(line)["id"]: (path.resolve().parent, line) for path in reversed(lists) for line in lines_of(path)}
    seen: dict[str, Counter[bytes]] = defaultdict(Counter)
    shapes = {}
    for found in spread(partial(without_name, icons=icons, want=want), tasks.values(), workers):
        for key, inside in found:
            seen[key][inside.tobytes()] += 1
            shapes[key] = inside.shape
    fills = {key: np.zeros(0, np.uint8) for keys in want.values() for key in keys}
    for key, looks in seen.items():
        (best, times), = looks.most_common(1)
        if times >= 0.9 * looks.total():
            fills[key] = np.frombuffer(best, np.uint8).reshape(shapes[key])
    return fills


def make(old: Path, new: Path, icons: Icons, fills_file: Path | None, more: Sequence[Path], workers: int) -> list[Row]:
    root, out, lines = old.resolve().parent, new.resolve().parent, lines_of(old)
    out.mkdir(parents=True, exist_ok=True)
    folders = {path.split("/")[0] for line in lines for s in [json.loads(line)] for path in (s.get("audio"), *(u.get("screen") for u in s["units"])) if path}
    if MOVED in folders:
        raise SystemExit("the icons in this list have already been moved")
    for folder in sorted(folders) if out != root else ():
        if not (out / folder).is_symlink():
            (out / folder).symlink_to((root / folder).resolve())
    fills = dict(np.load(fills_file)) if fills_file and fills_file.exists() else {}
    results = list(spread(partial(change, root=root, out=out, icons=icons, fills=fills), lines, workers))
    want: dict[Box, set[str]] = defaultdict(set)
    for _, _, needs in results:
        for box, key in needs:
            want[box].add(key)
    if want:
        fills |= search(want, [old, *more], icons, workers)
        if fills_file:
            np.savez_compressed(fills_file, **{key: fill for key, fill in fills.items() if fill.size})
        again = [k for k, (_, _, needs) in enumerate(results) if needs]
        for k, result in zip(again, spread(partial(change, root=root, out=out, icons=icons, fills=fills), [lines[k] for k in again], workers), strict=True):
            results[k] = result
    notes = [note for _, note, _ in results]
    new.write_text("".join((changed or line) + "\n" for line, (changed, _, _) in zip(lines, results)), encoding="utf-8")
    notes_of(new).write_text("".join(json.dumps(note, ensure_ascii=False) + "\n" for note in notes), encoding="utf-8")
    return notes


def table(notes: Iterable[Row]) -> str:
    kind = lambda note: note.get("stays") or f"changed, {len(note['dots'])} dots more"
    count = Counter((kind(note), note["clicks on the bar"] > 0) for note in notes)
    reasons = sorted({why for why, _ in count}, key=lambda why: -count[why, True] - count[why, False])
    return "\n".join([f"{'with clicks on the bar':>24}{'without':>10}", *(f"{count[why, True]:>24}{count[why, False]:>10}  {why}" for why in reasons)])


def compare(task: tuple[str, str, Row], root: Path, out: Path, icons: Icons) -> list[str]:
    """What is wrong with a session of the new list."""
    old, new, note = json.loads(task[0]), json.loads(task[1]), task[2]
    if "stays" in note:
        return [] if old == new else ["it should have stayed as it was"]
    if ["screen" in unit for unit in old["units"]] != ["screen" in unit for unit in new["units"]]:
        return ["the pictures are in other units"]
    drawn = Drawn(note["was"], note["is"], note["dots"], note["after"])
    before, after, wrong = load(old, root), load(new, out), []
    bars, bars2 = ({path: bar_of(picture, icons) for path, picture in pictures.items()} for pictures in (before, after))
    if any(name in drawn.dots for bar in filter(None, bars.values()) for name, *used in zip(drawn.was, bar.open, bar.lit) if any(used)):
        wrong.append("a dot at a program that was running already")
    for path, path2 in {(u["screen"], v["screen"]) for u, v in zip(old["units"], new["units"], strict=True) if u.get("screen")}:
        wrong += different(before[path], after[path2], bars[path], bars2[path2], drawn)
    for (k, unit, path), (_, unit2, path2) in zip(with_picture(old["units"]), with_picture(new["units"]), strict=True):
        bar, bar2, moved = bars.get(path), bars2.get(path2), False
        action, action2 = action_of(unit), action_of(unit2)
        for (_, spot, _), (_, spot2, _) in zip(spots(action), spots(action2), strict=True):
            (x, y), (_, y2) = pixels(spot), pixels(spot2)
            if x < BAR and bar and bar2 and bar.top <= y < LAST:
                (here, by), (there, by2) = place(bar, drawn.was, y), place(bar2, drawn.now, y2)
                if here != there or abs(by - by2) > 1.1:
                    wrong.append(f"{k}: a click on {here} is now on {there}")
                if here in drawn.dots:
                    wrong.append(f"{k}: a click on a program that got a dot")
                spot2[1], moved = spot[1], True
        box, box2 = ((u.get("info") or {}).get("box") for u in (unit, unit2))
        if moved and box and box2 and box2[3] - box2[1] == box[3] - box[1]:
            unit2["info"]["box"] = box
        unit2["action"], unit["action"] = action2, action
        if unit | {"screen": 0} != unit2 | {"screen": 0}:
            wrong.append(f"{k}: something else in it has changed")
        unit.clear(), unit2.clear()
    return wrong if old == new else [*wrong, "something else has changed"]


def place(bar: Bar, names: Sequence[str], y: float) -> tuple[str, float]:
    """The icon at this height, and how far below the top of its cell. `names` are those with a fixed place."""
    cell = bar.cell_at(y)
    return ("nothing", y) if cell is None else ([*names, *bar.after][cell], y - bar.tops()[cell])


def different(old: np.ndarray, new: np.ndarray, bar: Bar | None, bar2: Bar | None, drawn: Drawn) -> list[str]:
    """What is wrong with a new picture."""
    if not bar or not bar2:
        return [] if np.array_equal(old, new) else ["the bar can't be read any more"]
    wrong, same = [], np.ones(old.shape[:2], bool)
    same[:LAST, :BAR] = False
    if any(a and a != b for a, b in zip(bar2.names, drawn.now, strict=True)) or bar2.names.count(None) > bar.names.count(None):
        wrong.append("other icons than drawn")
    if bar2.after != [bar.after[k] for k in drawn.places(bar.after)]:
        wrong.append("other icons after the line than drawn")
    names, names2 = [*drawn.was, *bar.after], [*drawn.now, *bar2.after]
    if sorted(name for name, lit in zip(names2, bar2.lit) if lit) != sorted(name for name, lit in zip(names, bar.lit) if lit):
        wrong.append("another program is in front")
    if sorted(name for name, dot in zip(names2, bar2.open) if dot) != sorted([*drawn.dots, *(name for name, dot in zip(names, bar.open) if dot)]):
        wrong.append("other dots than drawn")
    if drawn.dots and not usual_dots(new, bar2):
        wrong.append("dots of two colors")
    name, name2 = name_beside(old, bar), name_beside(new, bar2)
    if bool(name) != bool(name2):
        wrong.append("a name is missing")
    elif name:
        if names[name[0]] != names2[name2[0]]:
            wrong.append("a name is beside another icon")
        for _, top, end in (name, name2):
            same[top : top + NAME_HIGH, BAR : end + 3] = False
    if not np.array_equal(old[same], new[same]):
        wrong.append("something outside the bar has changed")
    return wrong


def check(old: Path, new: Path, icons: Icons, workers: int) -> tuple[list[Row], dict[str, list[str]]]:
    """The notes, and what is wrong with each session that isn't right."""
    lines, lines2, notes = lines_of(old), lines_of(new), [json.loads(line) for line in lines_of(notes_of(new))]
    ids = [[json.loads(line)["id"] for line in some] for some in (lines, lines2)] + [[note["id"] for note in notes]]
    if ids[0] != ids[1] or ids[0] != ids[2]:
        raise SystemExit("these aren't the same sessions in the same order")
    found = spread(partial(compare, root=old.resolve().parent, out=new.resolve().parent, icons=icons), zip(lines, lines2, notes), workers)
    return notes, {name: wrong for name, wrong in zip(ids[0], found, strict=True) if wrong}


def without_number(problem: str) -> str:
    return re.sub(r"^\d+: ", "", problem)
