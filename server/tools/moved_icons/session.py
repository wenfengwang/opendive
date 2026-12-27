"""One recorded session with the icons in another order: its pictures, its clicks on the bar, and the name beside an icon."""

import hashlib
import json
import random
import re
from collections.abc import Collection, Iterator, Mapping, Sequence
from typing import Any

import numpy as np

from .bar import BAR, CELL, HIGH, LAST, MOST, NAME_HIGH, WIDE, Bar, Icons, Stay, bar_of, looks_usual, name_beside, with_icons

FEWEST = 5
# An icon of the same kind as one that the session needs could be right as well, so it isn't added: neither beside a program of its kind that's used, nor if somebody in the session says one of these words.
KINDS = {
    "words": ({"writer", "abiword", "calligrawords", "scribus", "glabels", "sigil"}, r"document|letter|report|label|文档|文件|信|报告|标签|word"),
    "tables": ({"calc", "calligraplan", "gnucash", "grisbi", "tellico"}, r"sheet|table|budget|account|calendar|plan|表|账|日历|计划|excel"),
    "slides": ({"impress", "openboard"}, r"slide|presentation|deck|幻灯|演示|ppt"),
    "notes": ({"code", "text-editor", "kate", "mousepad", "featherpad", "ghostwriter", "retext", "zim", "cherrytree", "feathernotes", "bijiben", "basket", "xournalpp"}, r"\bnote|text file|\bcode|script|markdown|笔记|便签|代码|文本|脚本"),
    "pictures": ({"gimp", "image-viewer", "krita", "geeqie", "photoflare", "ristretto", "mtpaint", "shotwell", "mirage", "pencil2d", "converseen", "dia"}, r"photo|picture|image|draw|diagram|screenshot|图|照片|相片|画"),
    "sound": ({"vlc", "videos", "rhythmbox", "quodlibet", "audacious", "elisa", "mixxx", "kid3", "musescore", "kdenlive", "shotcut", "openshot", "gaupol", "mkvtoolnix"}, r"music|song|video|sound|audio|movie|film|play|track|音乐|歌|视频|声音|电影|播放|曲"),
    "books": ({"calibre", "fbreader", "qpdfview"}, r"book|\bpdf|read|书|阅读"),
    "mail": ({"mail", "contacts"}, r"mail|contact|message|邮|联系人|消息"),
    "files": ({"files", "xarchiver"}, r"zip|archive|compress|压缩"),
    "browser": ({"browser"}, r"browser|网页|浏览器"),
    "system": ({"settings", "terminal", "keepassxc"}, r"password|密码"),
    "sky": ({"kstars", "marble", "step"}, r"star|map|planet|星|地图"),
}
TRASH = {"trash", "trash-full"}
# How much around a name has to be the same in two pictures, in pixels above, below and to the right of its box.
AROUND = (12, 6, 7)

Row = dict[str, Any]
Box = tuple[int, int, int, int]


class Needs(Exception):
    """The session doesn't show what is under these names: the box and the key of each."""


def action_of(unit: Row) -> Row | None:
    action = unit.get("action")
    return json.loads(action) if isinstance(action, str) else action


def spots(action: Row | None) -> Iterator[tuple[str, list[float], str]]:
    """Every place that an action names, in thousandths of the picture. Changing the list changes the action."""
    for name, value in (action or {}).items():
        if isinstance(value, list) and len(value) == 2 and all(isinstance(v, (int, float)) for v in value):
            yield name, value, "left"
        elif isinstance(value, dict):
            yield from ((name, value[key], value.get("button", "left")) for key in ("point", "from", "to") if isinstance(value.get(key), list))


def pixels(spot: Sequence[float]) -> tuple[float, float]:
    return spot[0] * WIDE / 1000, spot[1] * HIGH / 1000


def with_picture(units: Sequence[Row]) -> Iterator[tuple[int, Row, str | None]]:
    """Each unit with its number and the picture that the model sees in it."""
    last = None
    for k, unit in enumerate(units):
        last = unit.get("screen") or last
        yield k, unit, last


def draw(session: Row, attempt: int, names: Sequence[str], used: set[str], running: set[str], known: Collection[str], room: int) -> list[str]:
    """Another order: everything that is used, some of the others, and some icons of other programs. The same session always gets the same one. The two of a pair draw alike, because only the screen of the program may tell them apart."""
    rng = random.Random(f"icons 1 {session['info'].get('pair') or session['id']} {attempt}")
    units = session["units"]
    words = json.dumps([session["info"], [u.get("speech") for u in units], [(u.get("info") or {}).get("said") for u in units]], ensure_ascii=False).lower()
    unclear = {name for group, said in KINDS.values() if group & (used | running) or re.search(said, words) for name in group}
    others = sorted(name for group, _ in KINDS.values() for name in group if name in known and name not in unclear | {*names} | running | TRASH)
    spare = [name for name in names if name not in used]
    most = min(max(room, len(used)), len(used) + len(spare) + len(others))
    count = rng.randint(min(max(FEWEST, len(used)), most), most)
    rng.shuffle(spare)
    rng.shuffle(others)
    more = count - len(used)
    kept = rng.randint(max(0, more - len(others)), min(len(spare), more)) if more > 0 else 0
    order = [name for name in names if name in used] + spare[:kept] + others[: more - kept]
    rng.shuffle(order)
    return order


def one_row(bars: Sequence[Bar]) -> list[str]:
    """The icons with a fixed place, which have to be the same in all pictures of the session."""
    names = list(bars[0].names)
    for bar in bars[1:]:
        if len(names) != len(bar.names) or any(a and b and a != b for a, b in zip(names, bar.names)):
            raise Stay("the icons on the bar change")
        names = [a or b for a, b in zip(names, bar.names)]
    if None in names or len({*names}) != len(names):
        raise Stay("an icon isn't known")
    return names


def covers(picture: np.ndarray, bar: Bar | None, box: Box) -> bool:
    """Does a name in this picture lie over the box or right beside it?"""
    name = name_beside(picture, bar) if bar else None
    return bool(name) and name[1] + NAME_HIGH + 6 >= box[1] and name[1] - 6 <= box[3]


def uncover(path: str, pictures: Mapping[str, np.ndarray], bars: Mapping[str, Bar | None], box: Box) -> np.ndarray | None:
    """What was under a name: from the nearest picture of the session that is the same all around it."""
    order, (left, top, right, low) = list(pictures), box
    above, below, beside = max(top - 5, 28), min(low + 6, HIGH), min(right + 7, WIDE)
    here, at = pictures[path][above:below, left:beside].astype(np.int16), order.index(path)
    for other in sorted(order, key=lambda p: (abs(order.index(p) - at), order.index(p) < at)):
        if other == path or covers(pictures[other], bars[other], box):
            continue
        same = np.abs(here - pictures[other][above:below, left:beside]).max(2) <= 2
        same[top - above : low + 1 - above, : right + 1 - left] = True
        if same.all():
            return pictures[other][top : low + 1, left : right + 1].copy()
    return None


def key_around(picture: np.ndarray, box: Box) -> str:
    """A key for what is all around a box, whatever is in it."""
    (left, top, right, low), (up, down, side) = box, AROUND
    above = max(top - up, 28)
    part = picture[above : min(low + down + 1, HIGH), left : min(right + side, WIDE)].copy()
    y, x = np.mgrid[0:NAME_HIGH, 0 : right + 1 - left] + 0.5
    r = NAME_HIGH / 2
    part[top - above : low + 1 - above, : right + 1 - left][_beside_round_ends(x, y, right - 1 - left) <= r + 1.5] = 0
    return f"{left}_{top}_{right}_{low}_" + hashlib.md5(part.tobytes()).hexdigest()


def _beside_round_ends(x: np.ndarray, y: np.ndarray, width: int) -> np.ndarray:
    """How far each point is from the middle line of a box with round ends."""
    r = NAME_HIGH / 2
    return np.sqrt(np.maximum(np.maximum(r - x, x - (width - r)), 0) ** 2 + (y - r) ** 2)


def _covered(width: int) -> np.ndarray:
    """How much of each pixel a box with round ends covers. The last two columns are free."""
    fine = 4
    y, x = np.mgrid[0 : NAME_HIGH * fine, 0 : width * fine] / fine + 0.5 / fine
    inside = (_beside_round_ends(x, y, width) <= NAME_HIGH / 2).astype(float)
    return np.pad(inside.reshape(NAME_HIGH, fine, width, fine).mean((1, 3)), ((0, 0), (0, 2)))[..., None]


def put_name(picture: np.ndarray, new: np.ndarray, box: Box, under: np.ndarray, by: int) -> None:
    """Moves a name in the new picture, with its round ends, and shows what was under it."""
    left, top, right, low = box
    cover, here = _covered(right - 1 - left), (slice(top, low + 1), slice(left, right + 1))
    color = np.clip((picture[here].astype(float) - (1 - cover) * under) / np.maximum(cover, 0.05), 0, 255)
    new[here] = under
    there = (slice(top + by, top + by + NAME_HIGH), slice(left, right + 1))
    new[there] = np.round(cover * color + (1 - cover) * new[there].astype(float)).astype(np.uint8)


def clicked(session: Row, bars: Mapping[str, Bar | None]) -> tuple[dict[int, int | str], list[tuple[Bar, float]]]:
    """The cell that is clicked in each unit that has a click on the bar, and the clicks below the last icon."""
    cells: dict[int, int | str] = {}
    empty = []
    for k, unit, path in with_picture(session["units"]):
        bar = bars.get(path)
        for name, spot, button in spots(action_of(unit)):
            x, y = pixels(spot)
            if x >= BAR or not bar or not bar.top <= y < LAST:
                continue
            if button != "left" or name == "DRAG":
                raise Stay("a right click or a drag on the bar")
            cell = bar.cell_at(y)
            if cell is not None:
                cells[k] = cell
            elif y <= bar.last + 12:
                raise Stay("a click between two parts of the bar")
            else:
                empty.append((bar, y))
    return cells, empty


def down(cell: int | str, names: Sequence[str], order: Sequence[str]) -> int:
    """How many pixels an icon moves down."""
    return CELL * (order.index(names[cell]) - cell) if isinstance(cell, int) and cell < len(names) else CELL * (len(order) - len(names))


def in_the_way(session: Row, names: Sequence[str], order: Sequence[str], shown: Mapping[str, tuple[int, Box, np.ndarray]]) -> bool:
    """Would a name in its new place lie over something that is used while it's shown?"""
    for _, unit, path in with_picture(session["units"]):
        if path in shown:
            cell, (left, top, right, _), _ = shown[path]
            top += down(cell, names, order)
            if any(left - 10 <= x <= right + 10 and top - 10 <= y <= top + NAME_HIGH + 10 for _, spot, _ in spots(action_of(unit)) for x, y in [pixels(spot)]):
                return True
    return False


def move(session: Row, pictures: Mapping[str, np.ndarray | None], icons: Icons, fills: Mapping[str, np.ndarray]) -> tuple[list[Row], dict[str, np.ndarray], Row]:
    """The session's units and pictures with another order of the icons, and a note about it. `pictures` are in the order in which they're shown."""
    if session["info"].get("dock"):
        raise Stay("recorded with an order of its own")
    if not pictures:
        raise Stay("no pictures")
    if any(picture is None for picture in pictures.values()):
        raise Stay("no bar in any picture" if all(picture is None for picture in pictures.values()) else "a picture of another size")
    bars = {path: bar_of(picture, icons) for path, picture in pictures.items()}
    shown, unread = [bar for bar in bars.values() if bar], [path for path, bar in bars.items() if not bar]
    if any(looks_usual(pictures[path], icons) for path in (unread if shown else [unread[0], unread[len(unread) // 2], unread[-1]])):
        raise Stay("the bar isn't the usual one")
    if not shown:
        raise Stay("no bar in any picture")
    names = one_row(shown)

    beside: dict[str, tuple[int, Box, np.ndarray]] = {}
    needs = []
    for path, bar in bars.items():
        if bar and (name := name_beside(pictures[path], bar)):
            cell, top, end = name
            box = (BAR, top, min(end + 2, WIDE - 1), top + NAME_HIGH - 1)
            under = uncover(path, pictures, bars, box)
            if under is None:
                key = key_around(pictures[path], box)
                if key not in fills:
                    needs.append((box, key))
                    continue
                if not (under := fills[key]).size:
                    raise Stay("nothing shows what is under a name")
            beside[path] = cell, box, under
    if needs:
        raise Needs(needs)

    cells, empty = clicked(session, bars)
    used = {names[k] for bar in shown for k in range(len(names)) if bar.open[k] or bar.lit[k]} | {names[cell] for cell in cells.values() if cell != "after"}
    running, room = {name for bar in shown for name in bar.after}, MOST - max(1, *(len(bar.after) for bar in shown))
    for attempt in range(40):
        order = draw(session, attempt, names, used, running, icons.icons, room)
        by = down("after", names, order)
        if order != names and all(y > bar.last + by + 12 for bar, y in empty) and not in_the_way(session, names, order, beside):
            break
    else:
        raise Stay("no order leaves the next click free")

    new = {}
    for path, bar in bars.items():
        if bar:
            new[path] = pictures[path].copy()
            new[path][:, :BAR] = with_icons(pictures[path], bar, names, order, icons)
            if path in beside:
                cell, box, under = beside[path]
                put_name(pictures[path], new[path], box, under, down(cell, names, order))
    units = json.loads(json.dumps(session["units"]))
    for k, cell in cells.items():
        by = round(down(cell, names, order) * 1000 / HIGH)
        action = action_of(units[k])
        for _, spot, _ in spots(action):
            if pixels(spot)[0] < BAR:
                spot[1] += by
        units[k]["action"] = json.dumps(action, ensure_ascii=False) if isinstance(units[k]["action"], str) else action
        if box := (units[k].get("info") or {}).get("box"):
            if pixels(box[2:])[0] > BAR + 1:
                raise Stay("a box that isn't on the bar")
            box[1] += by
            box[3] += by
    return units, new, {"was": names, "is": order}
