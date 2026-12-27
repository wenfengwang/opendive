"""A whole list: moves the page in every session, and checks the new list."""

import hashlib
import json
import os
from collections import Counter
from collections.abc import Iterable
from functools import partial
from itertools import takewhile
from pathlib import Path

import numpy as np
from moved_icons.bar import Stay
from moved_icons.lists import lines_of, spread
from moved_icons.session import action_of, spots, with_picture
from PIL import Image

from .page import DESK, EMPTY, GRAY, HIGH, LOW, NAME, SIZE, TOP, WIDE, is_dark, name_in
from .session import Row, changes_look, move, owner, pixels

MOVED = "moved-page"
# Half the width and height of what is compared around a click, and by how many pixels it may be beside its old place, because places are whole thousandths.
PATCH, OFF = (12, 9), 2


def notes_of(new_list: Path) -> Path:
    return new_list.with_suffix(".page.jsonl")


def read(path: Path) -> np.ndarray:
    with Image.open(path) as image:
        return np.array(image.convert("RGB"))


def paths(session: Row) -> list[str]:
    return list(dict.fromkeys(unit["screen"] for unit in session["units"] if unit.get("screen")))


def save(picture: np.ndarray, out: Path) -> tuple[str, int]:
    name = hashlib.sha256(picture.tobytes()).hexdigest()[:24]
    path = out / MOVED / name[:2] / f"{name}.webp"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_name(f"{name}.{os.getpid()}.part")
        Image.fromarray(picture).save(part, "WEBP", lossless=True, quality=50, method=2)
        part.replace(path)
    return str(path.relative_to(out)), path.stat().st_size


def begins(line: str, root: Path) -> tuple[str, bool | None]:
    """Whose desktop it is, and whether it's dark at the beginning, as far as the pictures before anybody changes the look tell."""
    session = json.loads(line)
    for path in paths(session | {"units": [*takewhile(lambda unit: not changes_look(unit), session["units"])]}):
        with Image.open(root / path) as image:
            if image.size != SIZE:
                break
        if (dark := is_dark(read(root / path))) is not None:
            return owner(session), dark
    return owner(session), None


def with_dark(found: Iterable[tuple[str, bool | None]]) -> set[str]:
    """Those whose desktop is dark in most of their sessions. A single one can begin with a photo."""
    votes = Counter(found)
    return {who for who, dark in votes if dark and votes[who, True] > votes[who, False]}


def change(line: str, root: Path, out: Path, dark: set[str]) -> tuple[str | None, Row]:
    """The new line, or None if the session stays, and a note."""
    session = json.loads(line)
    note = {"id": session["id"]}
    screens = paths(session)
    try:
        if screens and Image.open(root / screens[0]).size != SIZE:
            raise Stay("not on the web desktop")
        units, pictures, drawn = move(session, {path: read(root / path) for path in screens}, owner(session) in dark)
    except Stay as why:
        return None, note | {"stays": str(why)}
    saved = {path: save(picture, out) for path, picture in pictures.items()}
    for unit in units:
        if unit.get("screen") in saved:
            unit["screen"] = saved[unit["screen"]][0]
    return json.dumps(session | {"units": units}, ensure_ascii=False), note | drawn | {"pictures": len(saved), "bytes": sum(size for _, size in saved.values())}


def make(old: Path, new: Path, workers: int) -> list[Row]:
    root, out, lines = old.resolve().parent, new.resolve().parent, lines_of(old)
    out.mkdir(parents=True, exist_ok=True)
    folders = {path.split("/")[0] for line in lines for s in [json.loads(line)] for path in (s.get("audio"), *paths(s)) if path}
    if MOVED in folders:
        raise SystemExit("the pages in this list have already been moved")
    for folder in sorted(folders) if out != root else ():
        if not (out / folder).is_symlink():
            (out / folder).symlink_to((root / folder).resolve())
    dark = with_dark(spread(partial(begins, root=root), lines, workers))
    results = list(spread(partial(change, root=root, out=out, dark=dark), lines, workers))
    notes = [note for _, note in results]
    new.write_text("".join((changed or line) + "\n" for line, (changed, _) in zip(lines, results)), encoding="utf-8")
    notes_of(new).write_text("".join(json.dumps(note, ensure_ascii=False) + "\n" for note in notes), encoding="utf-8")
    return notes


def table(notes: Iterable[Row]) -> str:
    count = Counter(note.get("stays") or ("changed, with the page right above the bar" if note.get("attached") else "changed") for note in notes)
    return "\n".join(f"{number:>7}  {what}" for what, number in count.most_common())


def compare(task: tuple[str, str, Row], root: Path, out: Path) -> list[str]:
    """What is wrong with a session of the new list."""
    old, new, note = json.loads(task[0]), json.loads(task[1]), task[2]
    if "stays" in note:
        return [] if old == new else ["it should have stayed as it was"]
    if ["screen" in unit for unit in old["units"]] != ["screen" in unit for unit in new["units"]]:
        return ["the pictures are in other units"]
    before, after = ({path: read(where / path) for path in paths(session)} for session, where in ((old, root), (new, out)))
    wrong = [problem for path, path2 in dict.fromkeys((u["screen"], v["screen"]) for u, v in zip(old["units"], new["units"]) if u.get("screen")) for problem in different(before[path], after[path2], note)]
    dark, asked = note.get("dark", False), False
    for k, unit in enumerate(new["units"]):
        if path := unit.get("screen"):
            if (now := dark_around(after[path], note)) != dark and not asked:
                wrong.append(f"{k}: another color around the page")
            dark, asked = now, False
        asked = asked or changes_look(unit)
    for (k, unit, path), (_, unit2, path2) in zip(with_picture(old["units"]), with_picture(new["units"]), strict=True):
        action, action2 = action_of(unit), action_of(unit2)
        box, box2 = ((u.get("info") or {}).get("box") for u in (unit, unit2))
        for (_, spot, _), (_, spot2, _) in zip(spots(action), spots(action2), strict=True):
            here, there = pixels(spot), [value * size / 1000 for value, size in zip(spot2, note["screen"])]
            if not looks_alike(without_name(before[path]), without_name(after[path2]), here, there):
                wrong.append(f"{k}: something else is where the action goes")
            if box and box2 and inside(spot, box) != inside(spot2, box2):
                wrong.append(f"{k}: the place of the action isn't in its box any more")
            spot2[:] = spot
        if box and box2 and all(abs((b2 - a2) * new_size - (b - a) * old_size) < 3000 for a, b, a2, b2, old_size, new_size in zip(box[:2], box[2:], box2[:2], box2[2:], SIZE, note["screen"])):
            unit2["info"]["box"] = box
        unit2["action"], unit["action"] = action2, action
        if unit | {"screen": 0} != unit2 | {"screen": 0}:
            wrong.append(f"{k}: something else in it has changed")
        unit.clear(), unit2.clear()
    return wrong if old == new else [*wrong, "something else has changed"]


def inside(spot: list[float], box: list[int]) -> bool:
    return box[0] <= spot[0] <= box[2] and box[1] <= spot[1] <= box[3]


def without_name(picture: np.ndarray) -> np.ndarray:
    """The picture with -1 where a name above the bar is, because what it hides differs between the two screens."""
    up = picture.shape[0] - HIGH
    if name := name_in(picture[up:, :WIDE]):
        picture = picture.astype(np.int16)
        picture[NAME.start + up : NAME.stop + up, name] = -1
    return picture


def looks_alike(old: np.ndarray, new: np.ndarray, here: tuple[float, float], there: list[float]) -> bool:
    """Is what is around the new place the same as what was around the old one? Only what is on the same side of the edge of the page counts."""
    (x, y), (x2, y2) = map(int, here), map(int, there)
    first, last = next((a, b) for a, b in ((0, TOP), (TOP, LOW), (LOW, HIGH)) if a <= min(y, HIGH - 1) < b)
    left, right, up, down = min(PATCH[0], x), min(PATCH[0], WIDE - 1 - x), min(PATCH[1], y - first), min(PATCH[1], last - 1 - y)
    part = old[y - up : y + down + 1, x - left : x + right + 1]
    return any(
        0 <= x2 + dx - left and 0 <= y2 + dy - up and (other := new[y2 + dy - up : y2 + dy + down + 1, x2 + dx - left : x2 + dx + right + 1]).shape == part.shape and ((part == other) | (part < 0) | (other < 0)).all()
        for dx in range(-OFF, OFF + 1) for dy in range(-OFF, OFF + 1))


def around_page(new: np.ndarray, note: Row) -> np.ndarray:
    """Which part of a new picture is beside the page, above the bar."""
    right, below = note["page"]
    beside = np.zeros(new.shape[:2], bool)
    beside[TOP : new.shape[0] - (HIGH - LOW)] = True
    beside[TOP + below : LOW + below, right : right + WIDE] = False
    return beside


def dark_around(new: np.ndarray, note: Row) -> bool:
    return bool(np.median(new[around_page(new, note)]) < 128)


def different(old: np.ndarray, new: np.ndarray, note: Row) -> list[str]:
    """What is wrong with a new picture."""
    (wide, high), (right, below) = note["screen"], note["page"]
    if new.shape != (high, wide, 3):
        return ["a picture of another size than drawn"]
    more, low, wrong = wide - WIDE, high - (HIGH - LOW), []
    for part, part2 in ((old[:TOP], new[:TOP]), (old[LOW:], new[low:])):
        if not (np.array_equal(part[:, :EMPTY], part2[:, :EMPTY]) and np.array_equal(part[:, EMPTY:], part2[:, EMPTY + more :]) and (part2[:, EMPTY : EMPTY + more] == part2[:, EMPTY - 1 : EMPTY]).all()):
            wrong.append("the frame or the bar has changed")
    page, beside = np.zeros(new.shape[:2], bool), around_page(new, note)
    page[TOP + below : LOW + below, right : right + WIDE] = True
    expected = new.copy()
    expected[page] = old[TOP:LOW].reshape(-1, 3)
    # The lower left corner of the new screen has the same bar as the old one, and names in the same place.
    name, name2 = name_in(old), name_in(new[high - HIGH :, :WIDE])
    if name != name2:
        wrong.append("another name above the bar, or none")
    elif name:
        up = high - HIGH
        if np.abs(old[NAME, name].astype(int) - new[NAME.start + up : NAME.stop + up, name])[:, 6:-6].any():
            wrong.append("the name above the bar has changed")
        for down, across in ((below, right), (up, 0)):
            place = slice(NAME.start + down, NAME.stop + down), slice(name.start + across, name.stop + across)
            page[place] = beside[place] = False
        if (below, right) != (up, 0) and (new[NAME.start + below : NAME.stop + below, name.start + right : name.stop + right] == GRAY).all(2).mean() > 0.5 and (abs(up - below) > 21 or right > name.stop - name.start):
            wrong.append("the name is still where it was")
    if (new[page] != expected[page]).any():
        wrong.append("the page has changed")
    if beside.any() and min(np.abs(new[beside].astype(int) - color).max() for color in DESK.values()) > 80:
        wrong.append("something else is beside the page")
    return wrong


def check(old: Path, new: Path, workers: int) -> tuple[list[Row], dict[str, list[str]]]:
    """The notes, and what is wrong with each session that isn't right."""
    lines, lines2, notes = lines_of(old), lines_of(new), [json.loads(line) for line in lines_of(notes_of(new))]
    ids = [[json.loads(line)["id"] for line in some] for some in (lines, lines2)] + [[note["id"] for note in notes]]
    if ids[0] != ids[1] or ids[0] != ids[2]:
        raise SystemExit("these aren't the same sessions in the same order")
    found = spread(partial(compare, root=old.resolve().parent, out=new.resolve().parent), zip(lines, lines2, notes), workers)
    return notes, {name: wrong for name, wrong in zip(ids[0], found, strict=True) if wrong}
