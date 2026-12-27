"""One recorded session with the icons in another order: its pictures, its clicks on the bar, and the name beside an icon."""

import hashlib
import json
import random
import re
from collections.abc import Collection, Iterator, Mapping, Sequence
from typing import Any

import numpy as np

from .bar import BAR, CELL, FIRST, HIGH, LAST, MOST, NAME_HIGH, WIDE, Bar, Drawn, Icons, Stay, bar_of, looks_usual, name_beside, usual_dots, with_icons

FEWEST = 5
# An icon of the same kind as one that the session needs could be right as well, so it isn't added: neither beside a program of its kind that's used, nor if somebody in the session says one of these words.
KINDS = {
    "words": ({"writer", "abiword", "calligrawords", "scribus", "glabels", "sigil"}, r"document|letter|report|label|文档|文件|信|报告|标签|word"),
    "tables": ({"calc", "calligraplan", "gnucash", "grisbi", "tellico"}, r"sheet|table|budget|account|calendar|plan|表|账|日历|计划|excel"),
    "slides": ({"impress", "openboard"}, r"slide|presentation|deck|幻灯|演示|ppt"),
    "notes": ({"code", "text-editor", "kate", "mousepad", "featherpad", "ghostwriter", "retext", "zim", "cherrytree", "feathernotes", "bijiben", "basket", "xournalpp"}, r"\bnote|text file|\bcode|script|markdown|笔记|便签|代码|文本|脚本"),
    "pictures": ({"gimp", "image-viewer", "krita", "geeqie", "photoflare", "ristretto", "mtpaint", "shotwell", "mirage", "pencil2d", "converseen", "dia"}, r"photo|picture|image|draw|diagram|screenshot|图|照片|相片|画"),
    "sound": ({"vlc", "videos", "rhythmbox", "quodlibet", "audacious", "elisa", "mixxx", "kid3", "musescore", "kdenlive", "shotcut", "openshot", "gaupol", "mkvtoolnix"}, r"music|song|video|sound|audio|movie|film|play|track|音乐|歌|视频|声音|电影|播放|曲"),
    "books": ({"calibre", "fbreader", "qpdfview"}, r"book|\bpdf|\bread|书|阅读"),
    "mail": ({"mail", "contacts"}, r"mail|contact|message|邮|联系人|消息"),
    "files": ({"files", "xarchiver"}, r"zip|archive|compress|压缩"),
    "browser": ({"browser"}, r"browser|网页|浏览器"),
    "system": ({"settings", "terminal", "keepassxc"}, r"password|密码"),
    "sky": ({"kstars", "marble", "step"}, r"star|map|planet|星|地图"),
}
TRASH = {"trash", "trash-full"}
DOCUMENTS = {"words", "tables", "slides", "notes", "books"}
# A program that only seems to be running must not be right as well. So if a session has to do with a kind, neither this kind gets a dot nor these others, which can open the same things.
ALIKE = {
    **dict.fromkeys(["words", "tables", "slides", "pictures"], DOCUMENTS | {"files"}),
    "notes": DOCUMENTS | {"files", "system"},
    "books": DOCUMENTS | {"files", "browser", "pictures", "sound"},
    "files": DOCUMENTS | {"system"},
    "system": DOCUMENTS | {"files", "browser", "mail"},
    "mail": DOCUMENTS | {"browser", "system"},
    "browser": {"books", "system", "mail", "sky", "notes"},
    "sound": {"books", "files", "pictures", "browser", "tables"},
}
# Neither does a kind get one if somebody says one of these words, or the name of one of its programs.
SAID = {
    "browser": r"web|\bsite|\bpage|link|\burl|online|internet|search|google|chrome|\btabs?\b|download|bookmark|pop\W?up|\bmaps?\b|网|链接|搜索|下载|书签|标签|弹窗|弹出|页面|地图",
    "system": r"setting|preference|option|wi-?fi|bluetooth|bright|\bdark|theme|wallpaper|background|notif|battery|power|screen|display|language|keyboard|mouse|\btime|\bdate|clock|network|account|\buser|print|log ?in|font|command|\bshell|install|\brun\b|pressure|设置|选项|网络|蓝牙|亮度|深色|主题|壁纸|背景|通知|电池|电源|屏幕|显示|语言|键盘|鼠标|时间|日期|账|用户|打印|登录|字体|字号|命令|终端|安装|运行|压力",
    "mail": r"\bsend|invite|calendar|event|meeting|appointment|remind|\btask|address|folder|attach|trash|\bbold|italic|underline|script\b|\bcaps\b|capital|(upper|lower)case|strike|发送|发给|日历|日程|会议|提醒|任务|地址|文件夹|附件|回收站|垃圾|废纸篓|加粗|斜体|划线|删除线|[上下]标|[大小]写",
    "sound": r"volume|podcast|radio|record|subtitle|library|album|artist|mp[34]|\bwav|音量|音频|录音|字幕|媒体库|专辑",
    "pictures": r"chart|jpe?g|\bpng|\bsvg|\bgif|shape|layer|brush|canvas|colou?r|crop|rotat|filter|library|album|\bmaps?\b|形状|图层|画笔|画布|颜色|裁剪|旋转|滤镜|地图",
    "files": r"file|folder|director|desktop|trash|download|\bopen|文件|目录|桌面|回收站|下载|打开",
    "books": r"\bmaps?\b|地图",
    "words": r"subtitle|字幕",
    "slides": r"subtitle|字幕",
    "sky": r"\bgrid|colou?r scheme|网格|配色",
}
# If a session goes to a program over the bar, its user has to say something that fits this kind of program. These words fit all of `DOCUMENTS`.
IN_DOCUMENTS = r"\bfiles?\b|sheet|\btab\b|column|\brows?\b|\bcells?\b|formula|slide|paragraph|heading|\btitle|\bbold|italic|文件|表|[列行页段]|单元格|公式|幻灯|标题|加粗|斜体"
# Otherwise only this kind gets a dot, because hardly any request fits it by chance, and nothing gets one if it's about something that most programs have.
FAR = {"sky"}
COMMON = r"auto\W?sav|back\W?up|session|confirm|prompt|warn|remind|notif|spell|grammar|(tool|status|menu|side|scroll) ?bar|panel|full\W?screen|zoom|extension|plug\W?in|add\W?on|update|start\W?up|\bquit|\bexit|recent|history|undo|shortcut|dialog|setting|preference|\boption|自动保存|备份|会话|确认|提示|提醒|询问|警告|拼写|语法|(工具|状态|菜单|侧边|滚动)[栏条]|面板|全屏|缩放|扩展|插件|更新|启动|退出|关软件|最近|历史|撤销|快捷键|对话框|设置|选项|偏好"
# How often a session gets no dot, one, two or three.
DOTS = (2, 4, 4, 4)
# With these words, any program that's running could be meant.
ANY = r"\b(other|another|all|every|any|open|running|previous|last) (the |open )?(windows?|apps?|applications?|programs?)\b|(另一个|另外|别的|其他|其它|所有|全部|每个|刚才|上一个|前一个|打开的|开着的|运行)(那个|的)?(窗口|软件|程序|应用)"
# A request with one of these words doesn't say which program it's about if it has at most so many words, or twice as many Chinese characters.
VAGUE, FEW = r"\b(it|this|that|them|these|those|select)\b|[它这那]|选中|选择", 8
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


def asked(session: Row) -> str:
    """All that the user says in a session, with and without spaces between the words, because Chinese has none."""
    info = session["info"]
    words = [word["text"] for word in info.get("words") or []]
    requests = [request["text"] if isinstance(request, dict) else str(request) for request in info.get("requests") or []]
    return " ".join([str(info.get("request")), *requests, " ".join(words), "".join(words)]).lower()


def fits(said: str, kind: str) -> bool:
    """Does it show in these words that a program of this kind is meant?"""
    group, words = KINDS[kind]
    return bool(re.search("|".join([words, *group, *filter(None, [SAID.get(kind), IN_DOCUMENTS if kind in DOCUMENTS else None])]), said))


def may_run(session: Row, needed: set[str], clicked: Collection[str] = ()) -> set[str]:
    """The programs that can get a dot although the session has nothing to do with them. `needed` are those that it uses or that are running, and `clicked` those of them that are clicked on the bar."""
    user, request, known = asked(session), str(session["info"].get("request")).lower(), {name for group, _ in KINDS.values() for name in group} | TRASH
    said = " ".join([user, *(unit["speech"].lower() for unit in session["units"] if unit.get("speech"))])
    if not needed <= known or re.search(ANY, said) or re.search(VAGUE, request) and len(re.findall(r"[a-z0-9']+|[\u4e00-\u9fff]{1,2}", request)) <= FEW:
        return set()
    meant = {kind for kind, (group, words) in KINDS.items() if group & needed or re.search(words, said)}
    out = meant.union(*(ALIKE.get(kind, ()) for kind in meant), {"pictures", "sound"} if "files" in meant and re.search(r"\bopen|\b(it|this|that|selected)\b|打开|[这那]个|选中", said) else ())
    if not all(fits(user, kind) for kind, (group, _) in KINDS.items() if group & {*clicked}):
        out |= KINDS.keys() if re.search(COMMON, user) else KINDS.keys() - FAR
    # What has to be looked up could also be in a mail or on a page.
    if "look up" in (session["info"].get("functions") or ()):
        out |= {"mail", "browser"}
    return {name for kind, (group, _) in KINDS.items() if kind not in out and not re.search("|".join([*group, *filter(None, [SAID.get(kind)])]), said) for name in group}


def shows_all(session: Row) -> bool:
    """Does the session look at all running programs at once, with the keys for it or a click on a button over or under the icons?"""
    for unit in session["units"]:
        action = action_of(unit) or {}
        if re.search(r"alt\W+tab|super|meta", json.dumps(action.get("PRESS", "")).lower()) or any(x < 2 * BAR and y < FIRST or x < BAR and y >= LAST for _, spot, _ in spots(action) for x, y in [pixels(spot)]):
            return True
    return False


def draw(session: Row, attempt: int, names: Sequence[str], used: set[str], running: set[str], known: Collection[str], room: int, possible: Collection[str] = (), dots: int = 0) -> list[str]:
    """Another order: everything that is used, some of the others, and some icons of other programs, among them enough of the `possible` ones for the dots. The same session always gets the same one."""
    rng = random.Random(f"icons 1 {session['id']} {attempt}")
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
    free = [k for k in range(len(used), count) if order[k] not in possible]
    for k, name in zip(free[: max(0, dots - (more - len(free)))], (name for name in others[more - kept :] if name in possible)):
        order[k] = name
    rng.shuffle(order)
    return order


def one_row(bars: Sequence[Bar], own: bool) -> list[str]:
    """The icons with a fixed place, which have to be the same in all pictures of the session. In an order of its own, there can be unknown ones."""
    names = list(bars[0].names)
    for bar in bars[1:]:
        if len(names) != len(bar.names) or any(a and b and a != b for a, b in zip(names, bar.names)):
            raise Stay("the icons on the bar change")
        names = [a or b for a, b in zip(names, bar.names)]
    if own:
        names = [name or f"?{k}" for k, name in enumerate(names)]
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


def clicked(session: Row, bars: Mapping[str, Bar | None]) -> tuple[dict[int, tuple[Bar, int]], list[tuple[Bar, float]]]:
    """The cell that is clicked in each unit that has a click on the bar, and the clicks below the last icon."""
    cells: dict[int, tuple[Bar, int]] = {}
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
                cells[k] = bar, cell
            elif y <= bar.last + 12:
                raise Stay("a click between two parts of the bar")
            else:
                empty.append((bar, y))
    return cells, empty


def in_the_way(session: Row, drawn: Drawn, shown: Mapping[str, tuple[Bar, int, Box]]) -> bool:
    """Would a name in its new place lie over something that is used while it's shown?"""
    for _, unit, path in with_picture(session["units"]):
        if path in shown:
            bar, cell, (left, top, right, _) = shown[path]
            top += drawn.down(bar, cell)
            if any(left - 10 <= x <= right + 10 and top - 10 <= y <= top + NAME_HIGH + 10 for _, spot, _ in spots(action_of(unit)) for x, y in [pixels(spot)]):
                return True
    return False


def move(session: Row, pictures: Mapping[str, np.ndarray | None], icons: Icons, fills: Mapping[str, np.ndarray]) -> tuple[list[Row], dict[str, np.ndarray], Row]:
    """The session's units and pictures with other icons, and a note about it. `pictures` are in the order in which they're shown."""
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
    own = bool(session["info"].get("dock"))
    names = one_row(shown, own)
    if not own and any(bar.last > max(bar.end, bar.tops()[-1] + CELL) for bar in shown):
        raise Stay("the last icon is cut off")

    beside: dict[str, tuple[Bar, int, Box]] = {}
    for path, bar in bars.items():
        if bar and (name := name_beside(pictures[path], bar)):
            cell, top, end = name
            beside[path] = bar, cell, (BAR, top, min(end + 2, WIDE - 1), top + NAME_HIGH - 1)
    cells, empty = clicked(session, bars)
    used = {names[k] for bar in shown for k in range(len(names)) if bar.open[k] or bar.lit[k]} | {names[cell] for _, cell, *_ in [*cells.values(), *beside.values()] if cell < len(names)}
    running, room = {name for bar in shown for name in bar.after}, MOST - max(1, *(len(bar.after) for bar in shown))
    usual = "files" in names and all(usual_dots(pictures[path], bar) for path, bar in bars.items() if bar) and not shows_all(session)
    goes_to = {[*names, *bar.after][cell] for bar, cell in cells.values()}
    rng, possible = random.Random(f"icons dots 1 {session['id']}"), may_run(session, used | running, goes_to) if usual else set()
    number, first = rng.choices(range(4), DOTS)[0], [name for name in shown[0].after if name not in TRASH]
    for attempt in range(40):
        order = names if own else draw(session, attempt, names, used, running, icons.icons, room, possible, number)
        could = sorted({*order} & possible)
        drawn = Drawn(names, order, rng.sample(could, min(number, len(could))), first if any(bar.after.count("?") > 1 for bar in shown) else rng.sample(first, len(first)))
        by = CELL * (len(order) - len(names))
        if (own or order != names) and all(y > bar.last + by + 12 for bar, y in empty) and not in_the_way(session, drawn, beside):
            break
    else:
        raise Stay("no order leaves the next click free")
    if own and not drawn.dots and drawn.after == first:
        raise Stay("an order of its own, and nothing to add")

    under: dict[str, np.ndarray] = {}
    needs = []
    for path, (bar, cell, box) in beside.items():
        if not drawn.down(bar, cell):
            continue
        if (below := uncover(path, pictures, bars, box)) is None:
            if (key := key_around(pictures[path], box)) not in fills:
                needs.append((box, key))
                continue
            if not (below := fills[key]).size:
                raise Stay("nothing shows what is under a name")
        under[path] = below
    if needs:
        raise Needs(needs)

    new = {}
    for path, bar in bars.items():
        if bar:
            new[path] = pictures[path].copy()
            new[path][:, :BAR] = with_icons(pictures[path], bar, drawn, icons)
            if path in under:
                _, cell, box = beside[path]
                put_name(pictures[path], new[path], box, under[path], drawn.down(bar, cell))
    units = json.loads(json.dumps(session["units"]))
    for k, (bar, cell) in cells.items():
        by = round(drawn.down(bar, cell) * 1000 / HIGH)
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
    return units, new, {"was": names, "is": order, "dots": drawn.dots, "after": drawn.after}
