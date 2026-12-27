import importlib
import json
import os
import random
import sys
import threading
from collections.abc import Iterable
from contextlib import nullcontext
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest
from closed_loop.apps import Ubuntu
from desktops import dock
from desktops.desktop import Desktop
from desktops.voice import RATE, Clip, clip_id
from PIL import Image
from sd_server.native.format import Click, Codec, Hover, Press, Reply, Result, Scroll, Settings, Status, TypeText
from sd_server.native.session_file import StoredUnit, check, write
from test_desktop_sessions import ran  # noqa: F401
from test_native_format import ByteTokenizer

from desktop_programs import alone, checks, pace, sessions
from desktop_programs.eyes import Eyes
from desktop_programs.pace import Pace
from desktop_programs.person import SIZE, Person, Stuck
from desktop_programs.record import record
from desktop_programs.stage import Stage, added, differ, idle, place
from desktop_programs.steps import find, front, seen

FINISH = Status("finish")
DONE = Result("succeeded")


def thing(role, name, box, layer=0, **more):
    return {"role": role, "name": name, "box": box, "under": [], "layer": layer, "on": True, **more}


class Program:
    """A program with one window. `react` says what an action on one of its things does, and gets the thing."""

    def __init__(self, items, react=lambda program, item, action: None):
        self.items, self.react, self.title, self.unit, self.count, self.desktop = items, react, "Paper", 0, 0, self

    def look(self):
        self.count += 1
        return {"windows": [{"app": "a", "role": "frame", "title": self.title, "box": [0, 0, 1000, 800], "active": True, "modal": False, "items": [dict(item) for item in self.items]}], "popups": [], "dialogs": []}

    def under(self, point):
        x, y = point[0] * SIZE[0] / 1000, point[1] * SIZE[1] / 1000
        return next((item for item in reversed(self.items) if item["box"][0] <= x <= item["box"][2] and item["box"][1] <= y <= item["box"][3]), None)

    def take(self, action):
        self.react(self, self.under(action.point) if isinstance(action, Click) else next((item for item in self.items if item.get("focused")), None), action)

    def screen(self):
        pixels = np.zeros((SIZE[1], SIZE[0], 3), np.uint8)
        for item in self.items:
            left, top, right, bottom = item["box"]
            pixels[top:bottom, left:right] = 60 + 100 * bool(item.get("checked")) + 40 * bool(item.get("focused")) + len(item.get("text") or "")
        return SimpleNamespace(pixels=pixels)


def moves(program, row):
    """What a person does for a task when each action has its effect at once."""
    going, look, out = Person(program, random.Random(1)).task(row), None, []
    while True:
        try:
            move = going.send(look)
        except StopIteration:
            return out
        out.append(move)
        program.take(move.action)
        look = program.look()


def ticks(program, item, action):
    if item and isinstance(action, Click):
        item["checked"] = not item.get("checked")


def test_a_thing_is_found_by_what_is_known_of_it():
    save, other = thing("push button", "Save", [10, 10, 90, 40], under=["File"]), thing("push button", "Save", [10, 60, 90, 90], under=["Page"])
    look = Program([thing("label", "Save", [10, 100, 90, 130]), save, other]).look()
    assert find(look, {"role": "push button", "name": "Save"}) == save
    assert find(look, {"role": "push button", "name": "Save", "n": 1}) == find(look, {"name": "Save", "under": "Page"}) == other
    assert find(look, {"role": ["push button"], "like": "^S.v"}) == save and find(look, {"has": "ave", "role": "menu item"}) is None


def test_an_open_menu_takes_the_clicks():
    entry = thing("menu item", "Save", [10, 40, 90, 60], layer=1)
    look = Program([thing("push button", "Save", [300, 10, 390, 40]), entry]).look()
    assert front(look)[1] == [entry] and find(look, {"name": "Save"}) == entry


@pytest.mark.parametrize("part, there", [([10, 10, 90, 40], True), ([10, 36, 90, 40], False), (None, False)])
def test_only_what_is_in_view_can_be_clicked(part, there):
    assert bool(seen(thing("push button", "Save", [10, 10, 90, 40], seen=part))) == there


def test_a_text_goes_into_its_field_and_takes_the_place_of_the_old_one():
    def react(program, item, action):
        if isinstance(action, Click):
            item["focused"] = True
        if isinstance(action, TypeText):
            item["text"] = action.text

    done = moves(Program([thing("text", "Name", [100, 100, 300, 130], text="Old")], react), {"steps": [{"role": "text", "write": "New", "over": True}]})
    assert [type(move.action) for move in done] == [Click, Press, TypeText] and done[-1].action.text == "New"
    assert done[0].box == [100, 100, 300, 130]


def test_what_is_further_down_is_scrolled_into_view_first():
    def react(program, item, action):
        if isinstance(action, Scroll):
            for one in program.items:
                one["box"] = [one["box"][0], one["box"][1] + 55 * action.delta, one["box"][2], one["box"][3] + 55 * action.delta]
                one["seen"] = one["box"] if one["box"][3] < 700 else None

    done = moves(Program([thing("check box", "Grid", [100, 1200, 200, 1220], seen=None, clip=[50, 100, 900, 700])], react), {"steps": [{"name": "Grid"}]})
    assert [type(move.action) for move in done][:2] == [Hover, Scroll] and isinstance(done[-1].action, Click)


def test_the_pointer_may_be_anywhere_on_a_list_but_on_nothing_that_the_wheel_changes():
    items = [thing("combo box", "Size", [0, 300, 1000, 420]), thing("check box", "Wrap", [100, 900, 200, 920], clip=[0, 0, 1000, 800])]
    places = []
    for seed in range(40):
        going = Person(Program(items), random.Random(seed)).task({"steps": [{"name": "Wrap"}]})
        move = next(going)
        assert isinstance(move.action, Hover)
        places.append((move.action.point[0] * SIZE[0] / 1000, move.action.point[1] * SIZE[1] / 1000))
    assert not any(302 < y < 418 for _, y in places) and max(y for _, y in places) - min(y for _, y in places) > 500
    assert max(x for x, _ in places) - min(x for x, _ in places) > 120


def test_a_wrong_place_is_opened_and_left_again_and_only_the_way_back_is_learned():
    program = Program([thing("page tab", "View", [10, 40, 90, 70]), thing("page tab", "Text", [100, 40, 190, 70]), thing("check box", "Wrap", [100, 100, 200, 120])], ticks)
    done = moves(program, {"steps": [{"name": "Wrap"}], "astray": [{"open": [{"name": "View"}], "leave": [{"name": "Text"}]}]})
    assert [(move.what, move.slip) for move in done] == [("click on View", "elsewhere"), ("click on Text", ""), ("click on Wrap", "")]


def test_a_page_that_is_open_already_is_not_clicked():
    page, box, button = thing("page tab", "View", [10, 40, 90, 70], selected=True), thing("check box", "Wrap", [100, 100, 200, 120]), thing("push button", "Close page", [100, 200, 200, 220])
    clicks = lambda *names: [move.what for move in moves(Program([page, box, button]), {"steps": [{"role": item["role"], "name": item["name"]} for item in names]})]
    assert clicks(page, box) == ["click on Wrap"]
    # What a button does may depend on what is selected.
    assert clicks(page, button) == ["click on View", "click on Close page"]
    page["selected"] = False
    assert clicks(page, box) == ["click on View", "click on Wrap"]


def test_a_program_is_clicked_where_the_dock_shows_it_now(monkeypatch):
    shown = {"a.desktop": dock.Icon([0, 33, 70, 97], True), "b.desktop": dock.Icon([0, 169, 70, 233], True), "Trash": dock.Icon([0, 308, 70, 372], True), "Paper": dock.Icon([0, 240, 70, 304], False)}
    monkeypatch.setattr(dock, "icons", lambda desktop: shown)
    where = lambda name: moves(Program([]), {"steps": [{"dock": name}]})[0].action.point[1] * SIZE[1] / 1000
    assert 169 < where("b.desktop") < 233 and 240 < where("running") < 304
    with pytest.raises(Stuck, match="c.desktop is not in the dock"):
        where("c.desktop")


def test_the_dock_keeps_what_the_steps_need_and_a_closed_program_stays_out_of_it(monkeypatch, tmp_path):
    asked = []
    monkeypatch.setattr(dock, "icons", lambda desktop: {"a.desktop": dock.Icon([0, 33, 70, 97], True), "open.desktop": dock.Icon([0, 101, 70, 165], False)})
    monkeypatch.setattr(dock, "programs", lambda desktop: dict.fromkeys(["a.desktop", "b.desktop", "c.desktop", "open.desktop"], ""))
    monkeypatch.setattr(dock, "shuffle", lambda desktop, rng, keep, among, room: asked.append(({*keep}, {*among}, room)) or ["b.desktop"])
    kept = {"kept": {"setting org/gnome/shell favorite-apps": "['b.desktop']", "wrap": 1}}
    monkeypatch.setattr(Program, "ask", lambda program, what, **more: {"usual": {"setting org/gnome/shell favorite-apps": "['a.desktop', 'b.desktop']"}, "left": 0, "noise": []} | kept, raising=False)
    (tmp_path / "start.json").write_text(json.dumps({"name": ""}))
    (tmp_path / "idle.json").write_text(json.dumps({"kept": {}, "moving": []}))
    stage = Stage(program := Program([]), program, tmp_path)
    stage.start, stage.saves, stage.cover = {"name": ""}, (), None
    steps = {"dock": "1/a/dock", "steps": [{"dock": "running"}], "then": [{"steps": [{"dock": "b.desktop"}]}]}
    stage.shuffle(steps | {"view": "hidden"}, random.Random(1))
    stage.shuffle(steps | {"view": "closed"}, random.Random(1))
    assert asked == [({"b.desktop"}, {"a.desktop", "b.desktop", "c.desktop"}, 1), ({"b.desktop"}, {"a.desktop", "b.desktop"}, 1)]
    assert stage.end() == {"wrap": [None, 1]}
    kept["kept"]["setting org/gnome/shell favorite-apps"] = "['b.desktop', 'c.desktop']"
    assert "setting org/gnome/shell favorite-apps" in stage.end()


def test_every_try_of_a_task_has_the_same_dock(monkeypatch, tmp_path):
    drawn = []
    for name in ("Desktop", "Eyes"):
        monkeypatch.setattr(alone, name, lambda *given, **more: nullcontext())
    monkeypatch.setattr(alone, "Stage", lambda *given: SimpleNamespace(begin=lambda row: None, shuffle=lambda row, rng: drawn.append(rng.random())))
    for row in ({}, {"dock": "1/a/dock"}, {"dock": "1/a/dock"}):
        with alone.ready(alone.Task({"id": "a", "image": "programs"} | row, tmp_path)):
            pass
    assert drawn == [random.Random("1/a/dock").random()] * 2


def test_a_number_is_clicked_on_its_digits():
    class Numbers(Program):
        def screen(self):
            shown = super().screen()
            for left, right in digits:
                shown.pixels[108:122, left:right] = 255
            return shown

    size, digits = thing("spin button", "Size", [100, 100, 260, 130]), [(180, 188), (191, 199), (240, 250)]
    click = moves(Numbers([size]), {"steps": [{"name": "Size", "write": "12", "over": True}]})[0]
    assert click.box == [180, 100, 199, 130] and 180 < click.action.point[0] * SIZE[0] / 1000 < 200
    # The buttons for more and less are not the number.
    digits = digits[2:]
    assert moves(Numbers([size]), {"steps": [{"name": "Size", "write": "12", "over": True}]})[0].box == [100, 100, 140, 130]


def test_after_a_step_without_effect_comes_another_one():
    done = moves(Program([thing("check box", "Wrap", [100, 100, 200, 120])]), {"steps": [{"name": "Wrap"}], "dead": {"at": 0, "how": ["beside"], "times": 2}})
    assert [move.slip for move in done] == ["idle", "idle", ""] and done[0].action == done[1].action != done[2].action
    assert all(1 <= move.rest <= 5 for move in done[:2])


def test_nobody_goes_on_with_what_is_not_there():
    with pytest.raises(Stuck):
        moves(Program([thing("push button", "Save", [10, 10, 90, 40], on=False)]), {"steps": [{"name": "Save"}]})
    with pytest.raises(Stuck):
        moves(Program([]), {"steps": [{"name": "Save"}]})


@pytest.fixture
def codec():
    return Codec(ByteTokenizer(), Settings(max_output=400, max_speech=100))


def paced(monkeypatch, codec, program, rows, ends, units, **options):
    """What goes out in each unit. `ends` has the moments at which the requests are over."""
    monkeypatch.setattr(pace, "DELAY", (0, 0))
    monkeypatch.setattr(pace, "BETWEEN", 0)
    monkeypatch.setattr(pace, "WAITS", {1: 1})
    monkeypatch.setattr(pace, "WATCHED_SECONDS", 0)
    session = SimpleNamespace(desktop=program, voice=SimpleNamespace(zero=0.0), user=SimpleNamespace(complete=lambda until: sum(end <= until for end in ends)))
    hands = Pace(session, codec, random.Random(1), Person(program, random.Random(1)), [lambda person, row=row: person.task(row) for row in rows], (0, 0), **options)
    hands.start()
    out, open_, shown = [], False, None
    for _ in range(units):
        pixels = program.screen().pixels
        action = hands.step(np.zeros(0), None if shown is not None and np.array_equal(shown, pixels) else Image.fromarray(pixels), DONE if open_ else None, program.take).reply.action
        shown, open_ = pixels, action not in (None, FINISH)
        out.append(action)
    return out, hands


def test_it_acts_when_the_request_is_over_and_ends_when_that_can_be_seen(monkeypatch, codec):
    out, hands = paced(monkeypatch, codec, Program([thing("check box", "Wrap", [100, 100, 300, 160])], ticks), [{"steps": [{"name": "Wrap"}]}], [2.5], 6)
    assert [type(action) for action in out[:4]] == [type(None), type(None), Click, Status] and out[4:] == [None, None] and hands.problem is None
    assert hands.notes[2]["box"] == [100, 100, 300, 160]


def test_nothing_is_clicked_where_the_last_picture_shows_something_else(monkeypatch, codec):
    class Moving(Program):
        pictures = 0

        def screen(self):
            shown = super().screen()
            self.pictures += 1
            if self.pictures == 1:
                shown.pixels[110:150, 110:290] = 255
            return shown

    out, hands = paced(monkeypatch, codec, Moving([thing("check box", "Wrap", [100, 100, 300, 160])], ticks), [{"steps": [{"name": "Wrap"}]}], [0.5], 4)
    assert [type(action) for action in out] == [type(None), Click, Status, type(None)] and hands.notes[0] == {"behind": True} and hands.notes[1]["what"] == "click on Wrap"


@pytest.mark.parametrize("pictures, units", [(0, 1), (15, 4), (1000, pace.LONGEST + 1)])
def test_nothing_is_called_done_before_the_screen_stays_as_it_is(monkeypatch, codec, pictures, units):
    class Drawing(Program):
        drawn = 0

        def screen(self):
            shown = super().screen()
            if self.items[0].get("checked") and self.drawn < pictures:
                self.drawn += 1
            shown.pixels[400:460, 400:460] = self.drawn % 200
            return shown

    out, hands = paced(monkeypatch, codec, Drawing([thing("check box", "Wrap", [100, 100, 300, 160])], ticks), [{"steps": [{"name": "Wrap"}]}], [0.5], 12)
    done = out.index(FINISH)
    assert done - out.index(next(action for action in out if action)) == units and [hands.notes[unit] for unit in range(1, done)] == [{"unsettled": True}] * (units - 1)


@pytest.mark.parametrize("wide, always", [(1200, True), (1200, False), (60, True)])
def test_nobody_waits_for_what_moves_by_itself(monkeypatch, codec, wide, always):
    class Film(Program):
        pictures = 0

        def screen(self):
            shown = super().screen()
            if always or self.items[0].get("checked"):
                self.pictures += 1
                shown.pixels[400:1000, 400:400 + wide] = self.pictures % 200
            return shown

    out, hands = paced(monkeypatch, codec, Film([thing("check box", "Play", [100, 100, 300, 160])], ticks), [{"steps": [{"name": "Play"}]}], [2.5], 5)
    assert [type(action) for action in out] == [type(None), type(None), Click, Status, type(None)] and hands.problem is None


def test_what_has_stopped_does_not_move_by_itself_any_more(monkeypatch, codec):
    class Drawing(Program):
        pictures = 0

        def screen(self):
            shown = super().screen()
            self.pictures += self.pictures < 4 or self.items[0].get("checked", False) and self.pictures < 20
            shown.pixels[400:460, 400:460] = self.pictures
            return shown

    out, hands = paced(monkeypatch, codec, Drawing([thing("check box", "Wrap", [100, 100, 300, 160])], ticks), [{"steps": [{"name": "Wrap"}]}], [7.5], 14)
    done = out.index(FINISH)
    assert isinstance(out[7], Click) and done > 9 and all(hands.notes[unit] == {"unsettled": True} for unit in range(8, done))


def test_what_cannot_be_taken_back_waits_for_a_second_of_quiet(monkeypatch, codec):
    program = Program([thing("push button", "Send", [100, 100, 300, 160]), thing("check box", "Copy", [100, 300, 300, 360])], ticks)
    rows = [{"steps": [{"name": "Copy"}]}, {"steps": [{"name": "Send", "undo": False}]}]
    out, hands = paced(monkeypatch, codec, program, rows, [0.5, 5.5], 10, quiet=[pace.QUIET_SECONDS, 1.0])
    sent = [unit for unit, action in enumerate(out) if isinstance(action, Click)][1]
    assert sent == 6 and hands.notes[5] == {"held": True} and hands.notes[6]["mark"] == {"undo": False}


def unit(action=None, screen=None, learn=True, result=None, **info):
    return StoredUnit(screen=screen, result=result, reply=Reply(action=action), info=info, learn=learn)


CLICK = Click((100, 100))


def learned(units: Iterable[StoredUnit]) -> list[bool]:
    return [one.learn for one in units]


def test_nobody_learns_to_wait_once_the_outcome_can_be_seen():
    stored = [unit(CLICK, "a"), unit(), unit(None, "b"), unit(), unit(CLICK, None), unit(FINISH, "c")]
    different = lambda one, other: one != other
    assert learned(sessions.patient(stored, different)) == [True, True, False, False, True, True]
    # A picture that is still on its way is a reason to wait.
    assert learned(sessions.patient([unit(CLICK, "a"), unit(None, "b"), unit(CLICK, "c")], different)) == [True, True, True]


def test_nobody_learns_to_wait_long_for_a_picture_that_does_not_change():
    stored = [unit(CLICK, "a"), *(unit() for _ in range(5)), unit(CLICK, None)]
    assert learned(sessions.patient(stored, lambda one, other: one != other)) == [True, True, True, True, False, False, True]


def test_the_next_unit_gets_what_came_in_one_that_is_cut_out():
    first, second = sessions.prompt([unit(None, "a"), unit(None, "b"), unit(CLICK, None, sent=2.5)], {1})
    assert (first.screen, second.screen, second.info["sent"]) == ("a", "b", 1.5)


RIGHT = {"done": True, "ended": "finish", "problem": None, "log": [], "unasked": {}}


def test_a_recording_counts_if_nothing_else_has_changed():
    row = {"id": "a", "program": "notes", "changed": {"wrap": ["off", "on"]}}
    assert sessions.right(row, RIGHT)
    assert not sessions.right(row, RIGHT | {"unasked": {"font": ["a", "b"]}}) and not sessions.right(row, RIGHT | {"done": False}) and not sessions.right(row, RIGHT | {"ended": "limit"})


def test_a_window_has_opened_although_a_small_one_has_closed():
    def window(app, title, box, role="frame"):
        return {"app": app, "role": role, "title": title, "box": box}

    player, tip, words = window("player", "Songs", [100, 100, 900, 700]), window("player", "", [300, 200, 420, 230], "window"), window("words", "Letter", [0, 0, 800, 600])
    assert not added([player], [player | {"title": "Songs (2)"}]) and not added([player], [player | {"box": [0, 0, 1920, 1080]}])
    assert not added([player], [player, window("player", "Plays the song", [300, 200, 420, 230], "tool tip")]) and not added([player, tip], [player])
    assert added([player, tip], [player, words]) == [words] and added([tip], [player]) == [player] and added([words], [words, words]) == [words]


def test_only_what_is_a_file_is_read(monkeypatch, tmp_path):
    monkeypatch.setitem(sys.modules, "gi", SimpleNamespace())
    monkeypatch.setitem(sys.modules, "gi.repository", SimpleNamespace(Gio=None))
    monkeypatch.delitem(sys.modules, "desktop_programs.kept", raising=False)
    kept = importlib.import_module("desktop_programs.kept")
    monkeypatch.delitem(sys.modules, "desktop_programs.kept")
    monkeypatch.setattr(kept, "HOME", tmp_path)
    (tmp_path / "Music").mkdir()
    os.mkfifo(tmp_path / "Music" / "control")
    (tmp_path / "Music" / "list.txt").write_text("one\n")
    found = []
    reading = threading.Thread(target=lambda: found.append([name for name in kept.files() if name.startswith("file ")]), daemon=True)
    reading.start()
    reading.join(20)
    assert found == [["file Music/list.txt"]]


def test_what_changes_whatever_is_done_comes_from_the_program():
    rows = [{"id": str(number), "program": "notes", "changed": {f"option {'abc'[number]}": ["off", "on"]}} for number in range(3)]
    results = {row["id"]: RIGHT | {"unasked": {f"opened {number}": [1, 2], "option a": [1, 2]}} for number, row in enumerate(rows)}
    usual = sessions.besides(rows, results)
    assert usual == {("notes", "opened #")}
    assert not sessions.right(rows[0], results["0"], usual) and sessions.right(rows[0], RIGHT | {"unasked": {"opened 9": [1, 2]}}, usual)


def picture(folder, name, *boxes):
    pixels = np.zeros((SIZE[1], SIZE[0], 3), np.uint8)
    for left, top, right, bottom in boxes:
        pixels[top:bottom, left:right] = 200
    Image.fromarray(pixels).save(folder / name)
    return name


def found(folder, units, **info):
    return [kind for kind, _ in checks.steps({"units": units, "info": info}, folder)]


def test_the_check_finds_what_nobody_should_learn(tmp_path):
    before, after = picture(tmp_path, "a.png"), picture(tmp_path, "b.png", (100, 100, 300, 300))
    click = {"action": {"CLICK": [100, 100]}, "info": {"what": "click on Wrap"}}
    good = [click | {"screen": before}, {"action": {"STATUS": "finish"}, "screen": after}]
    assert found(tmp_path, good) == []
    assert found(tmp_path, [click | {"screen": before}, {"action": {"STATUS": "finish"}}]) == ["unchanged", "unseen"]
    slip = click | {"screen": before, "info": {"what": "click beside Wrap", "slip": "idle"}}
    assert found(tmp_path, [slip | {"learn": False}, *good]) == ["again"]
    other = click | {"action": {"CLICK": [400, 400]}}
    assert found(tmp_path, [slip | {"learn": False}, other, good[1]]) == [] and "learned" in found(tmp_path, [slip, other, good[1]])
    assert found(tmp_path, [good[0], *({} for _ in range(8)), good[1]]) == ["gap"]


def test_a_thing_that_was_called_off_must_not_be_done(tmp_path):
    before, after = picture(tmp_path, "a.png"), picture(tmp_path, "b.png", (100, 100, 300, 300))
    done, ends = {"action": {"CLICK": [100, 100]}, "info": {"what": "click on Send"}, "screen": before}, {"action": {"STATUS": "finish"}, "screen": after}
    assert found(tmp_path, [done, ends, {"action": {"STATUS": "finish"}}], kinds=["do", "stop"]) == []
    assert "called off" in found(tmp_path, [done, ends, done | {"action": {"CLICK": [700, 700]}}, {"action": {"STATUS": "finish"}}], kinds=["do", "stop"])


def test_a_setting_is_read_from_its_own_box(monkeypatch, tmp_path):
    monkeypatch.setattr(Program, "ask", lambda program, what: {what: {}}, raising=False)
    program = Program([thing("check box", "Wrap", [100, 100, 200, 120], checked=True), thing("check box", "Toolbar", [100, 200, 200, 220]), thing("combo box", "Font", [100, 300, 200, 320], text="Mono")])
    stands = lambda role, name, **want: Stage(program, program, tmp_path).stands({"path": [], "control": {"role": role, "name": name}, "want": want})
    assert stands("check box", "Toolbar", ticked=False) and not stands("check box", "Toolbar", ticked=True) and stands("check box", "Wrap", ticked=True)
    assert stands("combo box", "Font", says="Mono") and not stands("combo box", "Font", says="Sans") and not stands("check box", "Ruler", ticked=False)


def test_only_what_is_different_is_compared():
    assert differ({"a": 1, "b": 2}, {"a": 1, "b": 3, "c": 4}, {"c": 4}) == {"b": [2, 3], "c": [4, 4]}
    boxes = [place(random.Random(seed), 0)["box"] for seed in range(50)]
    assert all(x >= 70 and y >= 27 and x + wide <= 1920 and y + high <= 1080 for x, y, wide, high in boxes)


def test_a_recording_becomes_a_session(ran, tmp_path, codec):  # noqa: F811
    folder, clips = ran
    for number, colour in ((1, "white"), (2, "gray"), (3, "gray")):
        Image.new("RGB", (64, 100), colour).save(folder / f"{number}.png")
    notes = {"1": {"what": "click beside Wrap", "slip": "missed", "learn": False}, "3": {"what": "click on Wrap", "box": [100, 100, 300, 160]}}
    (folder / "result.json").write_text(json.dumps({"notes": notes, "shares": [], "pointer": False, "dock": ["a.desktop"]}))
    row = {"id": "wrap", "clip": clip_id("Click."), "program": "mail", "kind": "set", "lang": "en", "request": "Click.", "sources": [], "says": False, "view": "front"}
    out = sessions.convert(row, folder, {row["clip"]: clips}, tmp_path, codec, "list")
    assert [(type(unit.reply.action), unit.learn) for unit in out.units if unit.reply.action] == [(Click, False), (Click, True), (Status, True)]
    assert out.units[3].info["what"] == "click on Wrap" and "box" not in out.units[3].info
    write(tmp_path / "list.jsonl", [out])
    assert check([tmp_path / "list.jsonl"], codec) == []


@pytest.mark.container
def test_a_setting_of_a_real_program_becomes_a_session(tmp_path, codec):
    row = {
        "id": "lines", "program": "editor", "kind": "set", "lang": "en", "request": "Hide the line numbers.", "sources": [], "says": False, "start": "editor", "view": "front", "place": {"full": True},
        "steps": [{"role": "toggle button", "name": "Menu"}, {"role": "push button", "name": "Preferences"}, {"role": "check box", "name": "Display line numbers"}, {"role": "push button", "name": "Close"}],
        "changed": {"setting org/gnome/gedit/preferences/editor display-line-numbers": ["true", "false"]},
        "source": {"name": "gedit", "version": "41.0", "license": "GPL-2.0-or-later", "item": "the program and its interface"},
    }
    starts = tmp_path / "starts"
    (starts / "editor").mkdir(parents=True)
    with Desktop(Ubuntu(for_training=True, folders=((str(starts), "/starts"),))) as desktop, Eyes(desktop) as eyes:
        eyes.ask("start", at="/tmp/editor")
        (starts / "editor" / "start.json").write_text(json.dumps({"name": "editor", "command": ["gedit"]}), encoding="utf-8")
        stage = Stage(desktop, eyes, starts, "/tmp")
        (starts / "editor" / "idle.json").write_text(json.dumps(idle(stage, "editor", [{}, {}])), encoding="utf-8")
        words = ({"t": 0.2, "end": 0.8, "text": "Hide the line numbers."},)
        out = record(row, stage, tmp_path / "runs" / "lines", [Clip(np.zeros(RATE, np.float32), words)], codec, 1)
    assert sessions.right(row, out), out
    clips = tmp_path / "clips"
    (clips / "clips").mkdir(parents=True)
    (clips / "clips.jsonl").write_text(json.dumps({"id": "lines", "words": words, "sources": [], "voice": "a"}) + "\n", encoding="utf-8")
    import wave

    with wave.open(str(clips / "clips" / "lines.wav"), "wb") as file:
        file.setparams((1, 2, RATE, 0, "NONE", ""))
        file.writeframes(bytes(2 * RATE))
    for folder in ("audio", "screens"):
        (tmp_path / "out" / folder).mkdir(parents=True)
    session = sessions.convert(row, tmp_path / "runs" / "lines", {"lines": clips}, tmp_path / "out", codec, "list")
    write(tmp_path / "out" / "list.jsonl", [session])
    assert checks.check(tmp_path / "out" / "list.jsonl", [tmp_path / "runs"], 1) == {"lines": []}
