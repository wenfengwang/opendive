import json

import numpy as np
import pytest
from moved_icons.bar import Stay
from moved_page.lists import around_page, check, dark_owner, make, notes_of
from moved_page.page import AROUND, BAR, DESK, EMPTY, GRAY, HIGH, LOW, NAME, PANELS, TOP, WIDE, Place, is_dark, moved, name_in
from moved_page.session import STEPS, draw, move
from PIL import Image

BUTTON = 40
LETTERS = np.kron(np.random.default_rng(9).integers(0, 2, (3, 6)), np.ones((3, 3), int)).astype(bool)


def squares(seed, low, high, rows, columns, size=8):
    """Squares in random colors."""
    small = np.random.default_rng(seed).integers(low, high, (rows // size + 1, columns // size + 1, 3))
    return np.kron(small, np.ones((size, size, 1), int))[:rows, :columns]


def picture(seed=1, name=None, dark=False, under=None):
    """The web desktop with squares on its page, its programs on the bar, and perhaps the name of the program with this number."""
    p = np.zeros((HIGH, WIDE, 3), np.uint8)
    p[:TOP] = squares(2, 100, 250, TOP, WIDE)
    p[:TOP, EMPTY - 60 : EMPTY + 60] = 211, 227, 253
    p[TOP:LOW] = squares(seed, *((20, 60) if dark else (130, 250)), LOW - TOP, WIDE)
    if dark:
        p[TOP + 100 : LOW - 100, 200:1200] = PANELS[0]
    if under:
        p[NAME.start - AROUND : LOW, :300] = under
    p[LOW:] = BAR
    for k in range(7):
        p[LOW + 2 : LOW + 2 + BUTTON, 65 + 42 * k : 65 + 42 * k + BUTTON] = squares(10 + k, 60, 250, BUTTON, BUTTON)
    p[LOW + 10 : LOW + 30, 1150:1270] = squares(20, 60, 250, 20, 120)
    if name is not None:
        middle = 85 + 42 * name
        p[NAME, middle - 20 : middle + 20] = GRAY
        p[NAME.start + 6 : NAME.start + 15, middle - 9 : middle + 9][LETTERS] = 255
    return p


def session(*units, **info):
    return {"id": "some/one", "audio": "sound/one.wav", "info": {"request": "Look at the stars", **info}, "units": [dict(unit) for unit in units]}


def thousandths(x, y, size=(WIDE, HIGH)):
    return [round(value * 1000 / whole) for value, whole in zip((x, y), size)]


def showing(pictures):
    """A session that shows these pictures one after the other."""
    return session(*({"screen": path} for path in pictures))


def drawn(attached=False, stays=False):
    """An id that gets another place, or none."""
    return next(name for k in range(1000) if any((place := draw(name := f"s/{k}", attached)).more) != stays and (stays or attached or min(place.page) > 30))


def test_the_page_moves_and_stays_the_same():
    old = picture()
    new = moved(old, Place((96, 54), (40, 30)), False, None, None)
    assert new.shape == (HIGH + 54, WIDE + 96, 3)
    assert (new[TOP + 30 : LOW + 30, 40 : 40 + WIDE] == old[TOP:LOW]).all()
    for part, part2 in ((old[:TOP], new[:TOP]), (old[LOW:], new[LOW + 54 :])):
        assert (part2[:, :EMPTY] == part[:, :EMPTY]).all() and (part2[:, EMPTY + 96 :] == part[:, EMPTY:]).all()
        assert (part2[:, EMPTY : EMPTY + 96] == part[:, EMPTY : EMPTY + 1]).all()
    assert (new[TOP + 1, 0] == DESK[False]).all() and (new[TOP + 300, 39] < DESK[False]).all()


def test_dark_and_light():
    assert is_dark(picture(dark=True)) is True
    assert is_dark(picture()) is False


def test_the_desktop_around_the_page_is_dark_until_somebody_changes_that():
    # In dark mode, a photo that covers the page looks like a light page.
    pictures = {"page": picture(dark=True), "photo": picture(), "later": picture(dark=True)}
    looks_light = {"info": {"target": "settings.ap_light"}}
    for click, expected in (({}, [True, True, True]), (looks_light, [True, False, False])):
        units = [{"screen": "page"} | click, {"screen": "photo"}, {"screen": "later"}, {"screen": "photo"}]
        _, new, note = move(session(*units) | {"id": drawn()}, pictures, dark=True)
        assert note["dark"] and [bool((new[path][around_page(new[path], note)].max(1) < 40).any()) for path in pictures] == expected


def test_whose_desktop_is_dark(tmp_path):
    for name in ("light", "dark"):
        Image.fromarray(picture(dark=name == "dark")).save(tmp_path / name, "WEBP", lossless=True)
    looks_dark = {"info": {"target": "settings.ap_dark"}}
    for units, expected in (
        ([{"screen": "light"}, {"screen": "dark"}], "zh007b"),
        ([{"screen": "light"}], None),
        ([{"screen": "light"} | looks_dark, {"screen": "dark"}], None),
    ):
        assert dark_owner(json.dumps(session(*units) | {"id": "own/some-1-zh007b-21-003"}), tmp_path) == expected


def test_everything_that_is_clicked_moves_along():
    old = picture()
    places = {"in the page": (600, 300), "a button": (85 + 42 * 3, 698), "the clock": (1200, 694), "the address": (300, 60), "close": (1270, 20)}
    units = [{"screen": "a.webp", "action": {"CLICK": thousandths(*place)}} for place in places.values()]
    units += [
        {"action": json.dumps({"DRAG": {"from": thousandths(100, 100), "to": thousandths(1200, 600)}})},
        {"info": {"box": [*thousandths(560, 280), *thousandths(640, 320)]}, "action": {"SCROLL": {"point": thousandths(600, 300), "down": 3}}},
        {"action": {"TYPE": "Hello"}, "speech": "Done."},
    ]
    before = json.dumps(units)
    moved_units, pictures, note = move(session(*units) | {"id": drawn()}, {"a.webp": old})
    assert json.dumps(units) == before
    new, size, (right, below) = pictures["a.webp"], note["screen"], note["page"]
    assert [*new.shape[1::-1]] == size
    for (name, (x, y)), unit in zip(places.items(), moved_units):
        x2, y2 = (round(value * whole / 1000) for value, whole in zip(unit["action"]["CLICK"], size))
        assert (new[y2 - 2 : y2 + 3, x2 - 2 : x2 + 3] == old[y, x]).all(2).any(), name
    drag, scroll, box = json.loads(moved_units[5]["action"])["DRAG"], moved_units[6]["action"]["SCROLL"], moved_units[6]["info"]["box"]
    for spot, (x, y) in ((drag["from"], (100, 100)), (drag["to"], (1200, 600)), (scroll["point"], (600, 300)), (box[:2], (560, 280)), (box[2:], (640, 320))):
        assert np.abs(np.subtract(spot, thousandths(x + right, y + below, size))).max() <= 1
    assert scroll["down"] == 3 and moved_units[7] == units[7]


def test_a_name_stays_above_its_button_and_the_page_shows_what_it_hid():
    page, with_name = picture(), picture(name=2)
    place = Place((96, 54), (40, 0))
    name = name_in(with_name)
    assert name == slice(85 + 84 - 21, 85 + 84 + 21) and name_in(page) is None
    new = moved(with_name, place, False, name, page[NAME, name])
    assert (new[TOP : LOW, 40 : 40 + WIDE] == page[TOP:LOW]).all()
    assert (new[NAME.start + 54 : NAME.stop + 54, 85 + 84 - 20 : 85 + 84 + 20] == with_name[NAME, 85 + 84 - 20 : 85 + 84 + 20]).all()


def test_what_a_name_hides_comes_from_another_picture():
    name = drawn()
    with_name, later, other = picture(name=2), picture(), picture(seed=5)
    _, pictures, note = move(showing("abc") | {"id": name}, {"a": with_name, "b": other, "c": later})
    (right, below), up = note["page"], note["screen"][1] - HIGH
    if up - below > 25:
        assert (pictures["a"][TOP + below : LOW + below, right : right + WIDE] == later[TOP:LOW]).all()
    assert "attached" not in note
    _, pictures, note = move(showing("a") | {"id": name}, {"a": picture(name=2, under=(250, 250, 250))})
    assert "attached" not in note and (pictures["a"][NAME.start + below : NAME.stop + below, right + 140 : right + 200] == 250).all()


def test_if_nothing_says_what_a_name_hides_the_page_stays_right_above_the_bar():
    with_name = picture(name=2)
    _, pictures, note = move(showing("ab") | {"id": drawn(attached=True)}, {"a": with_name, "b": picture(seed=5)})
    up = note["screen"][1] - HIGH
    assert note["attached"] and note["page"] == [0, up]
    assert (pictures["a"][TOP + up : LOW + up, :WIDE] == with_name[TOP:LOW]).all()


def test_some_sessions_stay_as_they_are():
    web, photo = picture(), squares(3, 0, 255, HIGH, WIDE).astype(np.uint8)
    for pictures, info, name, why in (
        ({"a": photo}, {}, drawn(), "not on the web desktop"),
        ({"a": web, "b": photo}, {}, drawn(), "something else"),
        ({"a": web}, {"window": {"box": [10, 97, 1100, 500], "zoom": 1}}, drawn(), "a window of its own"),
        ({"a": web}, {}, drawn(stays=True), "drawn to stay"),
        ({}, {}, drawn(), "no pictures"),
    ):
        with pytest.raises(Stay, match=why):
            move(session(**info) | {"id": name}, pictures)


def test_where_a_page_may_stand():
    places = [draw(f"s/{k}", False) for k in range(2000)]
    assert places == [draw(f"s/{k}", False) for k in range(2000)]
    assert {place.more for place in places} == {(16 * k, 9 * k) for k in STEPS}
    assert all(0 <= at <= more for place in places for at, more in zip(place.page, place.more))
    assert max(place.more for place in places) == (1456 - WIDE, 819 - HIGH)
    assert 150 < sum(place.more == (0, 0) for place in places) < 250
    attached = [draw(f"s/{k}", True) for k in range(100)]
    assert all(place.page == (0, place.more[1]) for place in attached)


def test_a_whole_list_is_moved_and_checked(tmp_path):
    old, new = tmp_path / "old", tmp_path / "new"
    (old / "web").mkdir(parents=True), (old / "sound").mkdir()
    for name, some in {"plain": picture(), "named": picture(name=2), "photo": squares(3, 0, 255, HIGH, WIDE)}.items():
        Image.fromarray(some.astype(np.uint8)).save(old / "web" / f"{name}.webp", lossless=True)
    first = session({"screen": "web/named.webp"}, {"action": {"CLICK": thousandths(700, 400)}, "info": {"box": [*thousandths(650, 380), *thousandths(750, 420)]}}, {"screen": "web/plain.webp", "action": {"CLICK": thousandths(85, 698)}}) | {"id": drawn()}
    second = session({"screen": "web/photo.webp", "action": {"CLICK": [500, 500]}}) | {"id": drawn()}
    third = session({"screen": "web/plain.webp"}) | {"id": drawn(stays=True)}
    (old / "list.jsonl").write_text("".join(json.dumps(s) + "\n" for s in (first, second, third)))
    notes = make(old / "list.jsonl", new / "list.jsonl", 1)
    assert [note.get("stays") for note in notes] == [None, "not on the web desktop", "drawn to stay"]
    assert notes == [json.loads(line) for line in notes_of(new / "list.jsonl").read_text().splitlines()]
    rows = [json.loads(line) for line in (new / "list.jsonl").read_text().splitlines()]
    assert rows[1:] == [second, third] and Image.open(new / rows[0]["units"][0]["screen"]).size == tuple(notes[0]["screen"])
    assert check(old / "list.jsonl", new / "list.jsonl", 1) == (notes, {})

    def wrong(change):
        changed = json.loads(json.dumps(rows))
        change(changed[0]["units"])
        (new / "list.jsonl").write_text("".join(json.dumps(s) + "\n" for s in changed))
        return check(old / "list.jsonl", new / "list.jsonl", 1)[1].get(first["id"], [])

    def click_elsewhere(units):
        units[1]["action"]["CLICK"][0] += 12

    def say_something(units):
        units[1]["speech"] = "Oh"

    def same_picture_twice(units):
        units[2]["screen"] = units[0]["screen"]

    def another_color(units):
        some = np.array(Image.open(new / units[2]["screen"]))
        some[around_page(some, notes[0])] = DESK[True]
        Image.fromarray(some).save(new / "dark.webp", lossless=True)
        units[2]["screen"] = "dark.webp"

    assert any("where the action goes" in problem for problem in wrong(click_elsewhere))
    assert any("another color" in problem for problem in wrong(another_color))
    assert any("something else in it has changed" in problem for problem in wrong(say_something))
    assert any("name above the bar" in problem for problem in wrong(same_picture_twice))
