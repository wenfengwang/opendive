import json

import numpy as np
import pytest
from moved_icons.bar import BAR, CELL, FIRST, HIGH, LINE, NAME_HIGH, WIDE, Icons, Stay, bar_of, name_beside
from moved_icons.lists import check, make, notes_of, without_number
from moved_icons.session import KINDS, TRASH, Needs, draw, may_run, move, spots
from PIL import Image

NAMES = ["browser", "files", "calc", "impress", "writer", "settings", "terminal"]
ALL = sorted({"trash"}.union(*(group for group, _ in KINDS.values())))
GLASS = 24


@pytest.fixture(scope="session")
def file(tmp_path_factory):
    """Artificial icons: squares of 8×8 pixels in random colors."""
    rng = np.random.default_rng(1)
    icons = np.zeros((len(ALL), CELL, BAR, 3), np.int16)
    for icon in icons:
        icon[14:54, 15:55] = np.kron(rng.integers(70, 220, (5, 5, 3)), np.ones((8, 8, 1), int))
    empty = np.full((HIGH, BAR, 3), GLASS, np.int16)
    empty[:, :] += np.linspace(0, 6, HIGH).astype(np.int16)[:, None, None]
    path = tmp_path_factory.mktemp("icons") / "icons.npz"
    np.savez(path, bg=empty, names=np.array(ALL), icons=icons)
    return path


@pytest.fixture(scope="session")
def icons(file):
    return Icons(file)


def window(seed=2):
    """Squares of 40×40 pixels in random colors."""
    return np.kron(np.random.default_rng(seed).integers(60, 250, (HIGH // 40, WIDE // 40, 3)), np.ones((40, 40, 1), int)).astype(np.uint8)


def picture(icons, open_=(), after=("trash",), name=None, low=0, wide=90, seed=2, gray=None):
    """The bar beside a window, with dots at open programs, and perhaps a name beside an icon."""
    p = window(seed).astype(np.int16)
    if gray is not None:
        p[:] = gray
    p[:, :BAR] = empty = icons.empty["glass"]
    top = FIRST + low
    line = top + CELL * len(NAMES)
    tops = {n: top + CELL * k for k, n in enumerate(NAMES)} | {n: line + LINE + CELL * k for k, n in enumerate(after)}
    for n, y in tops.items():
        p[y : y + CELL, :BAR] = empty[y : y + CELL] + icons.icons[n]
        if n in open_:
            p[y + 30 : y + 36, 4:8] = 233, 84, 32
    p[line + 1, 10:60] = 60
    if name:
        r = NAME_HIGH / 2
        y, x = np.mgrid[0:NAME_HIGH, 0:wide] + 0.5
        away = np.hypot(np.maximum(np.maximum(r - x, x - wide + r), 0), y - r)
        box = p[tops[name] + 18 :, BAR:][:NAME_HIGH, :wide]
        box[away <= r] = 70
        box[away <= r - 1] = 34
    return np.clip(p, 0, 255).astype(np.uint8)


def session(*units, **info):
    """Each unit is a picture, an action, or both."""
    return {"id": "some/one", "audio": "sound/one.wav", "info": {"request": "Look at the stars", **info}, "units": [dict(unit) for unit in units]}


def at(name, x=18):
    """The place of an icon in thousandths, as in an action."""
    return [x, round((FIRST + CELL * NAMES.index(name) + CELL / 2) * 1000 / HIGH)]


def icon(place, order):
    return order[int((place[1] * HIGH / 1000 - FIRST) // CELL)]


def dotted(bar):
    return [name for name, is_open in zip([*bar.names, *bar.after], bar.open, strict=True) if is_open]


def test_what_is_on_the_bar(icons):
    bar = bar_of(picture(icons, open_=["files"], after=["vlc", "trash"]), icons)
    assert (bar.look, bar.top, bar.names, bar.after) == ("glass", FIRST, NAMES, ["vlc", "trash"])
    assert dotted(bar) == ["files"]
    assert [bar.cell_at(y + CELL / 2) for y in bar.tops()] == [*range(9)] and bar.cell_at(bar.tops()[-1] + 2 * CELL) is None
    assert bar_of(picture(icons, low=7), icons).top == FIRST + 7
    assert bar_of(np.full((HIGH, WIDE, 3), 128, np.uint8), icons) is None


def test_a_click_a_dot_and_a_box_move_with_the_icon(icons):
    start, later = picture(icons), picture(icons, open_=["calc"])
    old = session({"screen": "a"}, {}, {"action": {"CLICK": at("calc")}, "info": {"box": [0, 155, 36, 218]}}, {"screen": "b", "action": {"CLICK": [500, 500]}})
    units, pictures, note = move(old, {"a": start, "b": later}, icons, {})
    order = note["is"]
    assert note["was"] == NAMES and order != NAMES and "calc" in order and 5 <= len(order) <= 13
    place = units[2]["action"]["CLICK"]
    assert icon(place, order) == "calc" and place[0] == 18
    by = place[1] - at("calc")[1]
    assert units[2]["info"]["box"] == [0, 155 + by, 36, 218 + by] and units[3]["action"] == {"CLICK": [500, 500]}
    for path, before in (("a", start), ("b", later)):
        bar = bar_of(pictures[path], icons)
        assert bar.names == order and bar.after == ["trash"]
        assert {*dotted(bar)} == {*note["dots"], *(["calc"] if path == "b" else [])}
        assert np.array_equal(pictures[path][:, BAR:], before[:, BAR:])
    assert old["units"][2]["action"]["CLICK"] == at("calc")


def test_the_programs_after_the_line_change_places_too(icons):
    line = FIRST + CELL * len(NAMES) + LINE
    click = lambda cell: {"action": json.dumps({"DOUBLE_CLICK": {"point": [18, round((line + CELL * (cell + 0.5)) * 1000 / HIGH)]}})}
    pictures = {"a": picture(icons, open_=["vlc", "gimp"], after=["vlc", "gimp", "trash"]), "b": picture(icons, after=["vlc", "gimp", "krita", "trash"])}
    orders = set()
    for k in range(6):
        units, new, note = move(session({"screen": "a", **click(0)}, {"screen": "b", **click(2)}, click(3)) | {"id": f"n{k}"}, pictures, icons, {})
        first, later = (bar_of(new[path], icons) for path in "ab")
        assert first.after == [*note["after"], "trash"] and later.after == [*note["after"], "krita", "trash"]
        assert {*dotted(first)} == {"vlc", "gimp", *note["dots"]}
        for unit, bar, name in zip(units, (first, later, later), ("vlc", "krita", "trash"), strict=True):
            place = json.loads(unit["action"])["DOUBLE_CLICK"]["point"]
            assert [*bar.names, *bar.after][bar.cell_at(place[1] * HIGH / 1000)] == name
        orders.add((*note["after"],))
    assert orders == {("vlc", "gimp"), ("gimp", "vlc")}


def test_a_new_dot_looks_like_a_real_one(icons):
    pictures = {"a": picture(icons), "b": picture(icons, open_=["calc"])}
    notes = {}
    for k in range(40):
        _, new, note = move(session({"screen": "a"}, {"screen": "b"}) | {"id": f"n{k}"}, pictures, icons, {})
        assert {*dotted(bar_of(new["a"], icons))} == {*note["dots"]} and {*dotted(bar_of(new["b"], icons))} == {"calc", *note["dots"]}
        notes[k] = note, new["a"]
    assert {len(note["dots"]) for note, _ in notes.values()} == {0, 1, 2, 3}
    note, new = next(both for both in notes.values() if both[0]["dots"])
    y = FIRST + CELL * note["is"].index(note["dots"][0])
    dot = new[y + 30 : y + 38, 2:10].astype(int)
    around = icons.empty["glass"][y + 30 : y + 38, 2:10]
    assert (dot[2:6, 2:6] == (233, 84, 32)).all() and (dot[[0, -1]] == around[[0, -1]]).all() and (dot[:, [0, -1]] == around[:, [0, -1]]).all()


@pytest.mark.parametrize(("request_", "needed", "can", "cannot"), [
    ("Make the title bold", {"writer"}, {"browser", "vlc", "gimp", "settings"}, {"calc", "impress", "text-editor", "qpdfview", "files", "mail"}),
    ("Change the color of the title", {"calc"}, {"browser", "vlc"}, {"gimp", "writer", "files"}),
    ("Put the song that I like into the playlist", {"writer"}, {"kstars"}, {"vlc", "rhythmbox", "files"}),
    ("把字体改成黑体", {"impress"}, {"browser", "vlc"}, {"settings", "terminal", "calc"}),
    ("Rename the budget to Old Budget", {"files"}, {"vlc", "browser"}, {"terminal", "calc", "text-editor"}),
    ("Turn on the hot corner", {"settings"}, {"vlc", "kstars"}, {"browser", "terminal", "files", "mail"}),
    ("Open Holiday in Pictures", {"files"}, {"kstars"}, {"gimp", "vlc"}),
    ("Turn off the outline of the subtitles", {"vlc"}, {"mail", "terminal"}, {"impress", "writer"}),
    ("Set the artist of this song to The Night Owls", {"vlc"}, {"mail", "writer"}, {"tellico", "browser"}),
    ("把清单移到回收站", {"files"}, {"browser", "vlc"}, {"mail"}),
])
def test_which_programs_can_get_a_dot(request_, needed, can, cannot):
    found = may_run(session(request=request_), needed | {"trash"})
    assert found >= can and not found & (cannot | needed | TRASH)


@pytest.mark.parametrize(("request_", "clicked", "can", "cannot"), [
    ("Make the column wider", "calc", {"mail", "kstars", "vlc", "browser"}, {"writer"}),
    ("Delete the folder Family Trips", "files", {"browser", "kstars", "vlc"}, {"mail"}),
    ("Show me The Old Lighthouse", "calibre", {"kstars"}, {"mail", "vlc", "gimp", "settings"}),
    ("Show me Bread and Stone", "calibre", {"kstars"}, {"mail"}),
    ("Save the session when I leave", "krita", set(), ALL),
])
def test_the_user_says_which_icon_is_meant(request_, clicked, can, cannot):
    """If not, only programs that hardly any request fits get a dot, or none."""
    found = may_run(session(request=request_), {clicked}, {clicked})
    assert found >= can and not found & {*cannot}


def test_what_is_looked_up_could_be_in_a_mail():
    request = "Put the total from the budget file into cell B3"
    assert may_run(session(request=request), {"files"}, {"files"}) > {"mail", "browser"}
    found = may_run(session(request=request, functions=["look up"]), {"files"}, {"files"})
    assert found and not found & {"mail", "browser"}


@pytest.mark.parametrize(("request_", "needed"), [
    ("Go back to the other window", {"writer"}),
    ("把别的窗口都关掉", {"writer"}),
    ("Please put this in the trash", {"files"}),
    ("把它删掉", {"files"}),
    ("Make the title bold", {"writer", "?"}),
])
def test_no_dot_if_another_program_could_be_right(request_, needed):
    assert not may_run(session(request=request_), needed)


def test_no_dots_where_they_would_show(icons):
    """Not if the user has chosen another color for the desktop, and not in a session that looks at all running programs at once."""
    blue = picture(icons, open_=["calc"])
    y = FIRST + CELL * NAMES.index("calc")
    blue[y + 30 : y + 36, 4:8] = 0, 115, 229
    for k in range(20):
        assert not move(session({"screen": "a"}) | {"id": f"n{k}"}, {"a": blue}, icons, {})[2]["dots"]
        for action in ({"PRESS": "alt+tab"}, {"CLICK": [10, 10]}, {"CLICK": [18, 960]}):
            assert not move(session({"screen": "a", "action": action}) | {"id": f"n{k}"}, {"a": picture(icons)}, icons, {})[2]["dots"]
    # A program with two windows has two dots.
    two = picture(icons)
    two[y + 22 : y + 28, 4:8] = two[y + 38 : y + 44, 4:8] = 233, 84, 32
    assert any(move(session({"screen": "a"}) | {"id": f"n{k}"}, {"a": two}, icons, {})[2]["dots"] for k in range(20))


def test_a_session_with_an_order_of_its_own_only_gets_dots(icons):
    p = picture(icons, open_=["calc"], name="calc")
    y = FIRST + CELL * NAMES.index("terminal")
    p[y + 14 : y + 54, 15:55] = p[y + 14 : y + 54, 15:55][::-1]
    assert bar_of(p, icons).names[-1] is None
    one = session({"screen": "a", "action": {"CLICK": at("calc")}}, dock=["calc.desktop"], request="Make the column bold")
    dots = []
    for k in range(30):
        try:
            units, new, note = move(one | {"id": f"n{k}"}, {"a": p}, icons, {})
        except Stay as why:
            assert "nothing to add" in str(why)
            continue
        assert units == one["units"] and note["was"] == note["is"] and {*dotted(bar_of(new["a"], icons))} == {"calc", *note["dots"]}
        assert np.array_equal(new["a"][:, 10:], p[:, 10:])
        dots += note["dots"]
    assert {"settings", "browser"} == {*dots}


def test_a_name_moves_with_its_icon_and_shows_what_was_under_it(icons):
    plain, named = picture(icons), picture(icons, name="writer")
    _, pictures, note = move(session({"screen": "a"}, {"screen": "b"}), {"a": plain, "b": named}, icons, {})
    bar = bar_of(pictures["b"], icons)
    cell, top, end = name_beside(pictures["b"], bar)
    assert note["is"][cell] == "writer"
    free = np.ones((HIGH, WIDE), bool)
    free[:, :BAR] = free[top : top + NAME_HIGH, BAR : end + 3] = False
    assert np.array_equal(pictures["b"][free], plain[free])


@pytest.mark.parametrize("gray", [None, 0, 34, 69, 70, 255])
def test_where_a_name_ends(icons, gray):
    for wide in (56, 90, 255):
        p = picture(icons, name="writer", wide=wide, gray=gray)
        assert name_beside(p, bar_of(p, icons))[2] == BAR + wide - 1


def test_a_name_that_no_picture_of_the_session_explains(icons):
    one = session({"screen": "a"})
    pictures = {"a": picture(icons, name="writer")}
    with pytest.raises(Needs) as needs:
        move(one, pictures, icons, {})
    ((box, key),) = needs.value.args[0]
    left, top, right, low = box
    under = picture(icons)[top : low + 1, left : right + 1]
    _, new, _ = move(one, pictures, icons, {key: under})
    assert not name_beside(new["a"], bar_of(new["a"], icons))[1] == top and np.array_equal(new["a"][top : low + 1, left : right + 1], under)
    with pytest.raises(Stay, match="nothing shows what is under a name"):
        move(one, pictures, icons, {key: np.zeros(0, np.uint8)})


@pytest.mark.parametrize(("units", "info", "why"), [
    ([{"screen": "a", "action": {"CLICK": {"point": [18, 50], "button": "right"}}}], {}, "right click"),
    ([{"screen": "a", "action": {"CLICK": [18, round((FIRST + CELL * 9) * 1000 / HIGH)]}}], {}, None),
])
def test_what_stays(icons, units, info, why):
    pictures = {"a": picture(icons)}
    if why:
        with pytest.raises(Stay, match=why):
            move(session(*units, **info), pictures, icons, {})
    else:
        # A click on the empty part of the bar stays where it is, and no icon comes there.
        new, _, note = move(session(*units, **info), pictures, icons, {})
        assert new == [dict(unit) for unit in units] and FIRST + CELL * len(note["is"]) + LINE + CELL < FIRST + CELL * 9


def test_pictures_without_the_bar_stay(icons):
    for p in (window(), None):
        with pytest.raises(Stay, match="no bar in any picture"):
            move(session({"screen": "a"}), {"a": p}, icons, {})


def test_the_draw():
    orders = [draw(session(request="Open it") | {"id": f"n{k}"}, 0, NAMES, {"files"}, {"trash"}, ALL, 13) for k in range(300)]
    assert draw(session(request="Open it") | {"id": "n0"}, 0, NAMES, {"files"}, {"trash"}, ALL, 13) == orders[0]
    assert all("files" in order and 5 <= len(order) <= 13 and len({*order}) == len(order) for order in orders)
    assert {len(order) for order in orders} == {*range(5, 14)}
    assert {order.index("files") for order in orders} >= {*range(10)}
    # If there have to be enough programs that can get a dot, only as many icons as needed are different.
    for k, order in enumerate(orders):
        other = draw(session(request="Open it") | {"id": f"n{k}"}, 0, NAMES, {"files"}, {"trash"}, ALL, 13, {"kstars", "marble", "step", "browser"}, 2)
        there = lambda some: sum(name in {"kstars", "marble", "step", "browser"} for name in some)
        assert there(other) >= 2 and sum(a != b for a, b in zip(order, other, strict=True)) == max(0, 2 - there(order))
    # Another program for the same thing could be right as well.
    assert not any("xarchiver" in order for order in orders)
    assert not any("rhythmbox" in draw(session(request="Play a song") | {"id": f"n{k}"}, 0, NAMES, set(), {"trash"}, ALL, 13) for k in range(200))


@pytest.fixture
def written(tmp_path, icons):
    """Writes a list with its pictures, and returns where it is and where the new one goes."""

    def write(pictures, rows):
        for folder in ("screens", "sound"):
            (tmp_path / "old" / folder).mkdir(parents=True)
        (tmp_path / "old" / "sound" / "one.wav").write_bytes(b"")
        for name, p in pictures.items():
            Image.fromarray(p).save(tmp_path / "old" / "screens" / f"{name}.webp", lossless=True, method=0)
        path = tmp_path / "old" / "list.jsonl"
        path.write_text("".join(json.dumps(session(*units) | {"id": name}) + "\n" for name, units in rows.items()))
        return path, tmp_path / "new" / "list.jsonl"

    return write


def shown(name, **more):
    return {"screen": f"screens/{name}.webp", **more}


def test_a_list(written, icons, tmp_path):
    pictures = {"plain": picture(icons), "open": picture(icons, open_=["files"]), "named": picture(icons, name="files"), "other": picture(icons, name="files", seed=3), "window": window()}
    old, new = written(pictures, {
        "click": [shown("plain"), {"action": {"CLICK": at("files")}}, shown("open")],
        "elsewhere": [shown("named")],
        "nowhere": [shown("other")],
        "window": [shown("window", action={"CLICK": [18, 100]})],
    })
    fills = tmp_path / "fills.npz"
    notes = make(old, new, icons, fills, [], 2)
    assert [note.get("stays") for note in notes] == [None, None, "nothing shows what is under a name", "no bar in any picture"]
    assert [note["clicks on the bar"] for note in notes] == [1, 0, 0, 1]
    before, after = ([json.loads(line) for line in path.read_text().splitlines()] for path in (old, new))
    assert after[2:] == before[2:] and (new.parent / "sound" / "one.wav").exists() and (new.parent / after[3]["units"][0]["screen"]).exists()
    assert after[0]["units"][0]["screen"].startswith("moved/") and icon(after[0]["units"][1]["action"]["CLICK"], notes[0]["is"]) == "files"
    assert check(old, new, icons, 2) == (notes, {})
    text = new.read_text()
    assert make(old, new, icons, fills, [], 2) == notes and new.read_text() == text
    # What this list doesn't show can still come from another one later.
    there = tmp_path / "there.webp"
    Image.fromarray(picture(icons, seed=3)).save(there, lossless=True, method=0)
    more = there.with_suffix(".jsonl")
    more.write_text(json.dumps(session({"screen": there.name}) | {"id": "there"}))
    assert "stays" not in make(old, new, icons, fills, [more], 2)[2]
    with pytest.raises(SystemExit, match="already"):
        make(new, tmp_path / "third" / "list.jsonl", icons, None, [], 1)


@pytest.mark.parametrize(("spoil", "found"), [
    (lambda s, root: next(spots(s["units"][1]["action"]))[1].__setitem__(1, at("files")[1] + 63), "a click on files is now on"),
    (lambda s, root: s["units"][1].update(learn=False), "something else in it has changed"),
    (lambda s, root: s["info"].update(request="Open it"), "something else has changed"),
    (lambda s, root: _paint(root / s["units"][0]["screen"], (500, 900)), "something outside the bar has changed"),
    (lambda s, root: _paint(root / s["units"][0]["screen"], (FIRST + 20, 20)), "other icons than drawn"),
    (lambda s, root: _dot(root / s["units"][0]["screen"]), "other dots than drawn"),
])
def test_the_check_finds_what_is_wrong(written, icons, spoil, found):
    old, new = written({"plain": picture(icons)}, {"click": [shown("plain"), {"action": {"CLICK": at("files")}}]})
    make(old, new, icons, None, [], 1)
    rows = [json.loads(line) for line in new.read_text().splitlines()]
    spoil(rows[0], new.parent)
    new.write_text("".join(json.dumps(row) + "\n" for row in rows))
    _, wrong = check(old, new, icons, 1)
    assert list(wrong) == ["click"] and any(without_number(problem).startswith(found) for problem in wrong["click"])


def _paint(path, place):
    """Another square of 40×40 pixels in a saved picture."""
    p = np.array(Image.open(path).convert("RGB"))
    y, x = place
    p[y : y + 40, x : x + 40] = np.roll(p[y : y + 40, x : x + 40], 9, 0)
    Image.fromarray(p).save(path, lossless=True, method=0)


def _dot(path):
    """One more dot in a saved picture, or one less."""
    p = np.array(Image.open(path).convert("RGB"))
    p[FIRST + 30 : FIRST + 38, 2:10] = GLASS if np.ptp(p[FIRST + 30 : FIRST + 38, 2:10], axis=2).max() > 60 else (233, 84, 32)
    Image.fromarray(p).save(path, lossless=True, method=0)


def test_notes_lie_beside_the_list(tmp_path):
    assert notes_of(tmp_path / "list.jsonl") == tmp_path / "list.icons.jsonl"
