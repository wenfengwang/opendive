import json
import math
import random
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest
from desktops import episode
from desktops.episode import User
from desktops.voice import WORD_ERR_SECONDS, Clip
from PIL import Image
from sd_server.native.format import Click, Codec, Hover, Press, Result, Scroll, Settings, Status, TypeText, action_to_json
from sd_server.native.session_file import Source
from test_native_format import ByteTokenizer

from desktop_sessions import midway, program, real
from desktop_sessions.convert import REAL, made_by
from desktop_sessions.made import Line, Talk
from ubuntu_tasks import desk, switches

SIZE = (400, 240)
FINISH, STUCK, WAIT = Status("finish"), Status("impossible"), None
ONE, TWO, SAVE = Click((250, 500)), Click((750, 500)), Press("ctrl+s")


@pytest.fixture
def codec():
    return Codec(ByteTokenizer(), Settings(max_output=400, max_speech=100))


@pytest.fixture(autouse=True)
def at_once(monkeypatch):
    monkeypatch.setattr(real, "LOOK_SECONDS", 0)
    monkeypatch.setattr(program, "DELAY", (0, 0))
    monkeypatch.setattr(program, "WAITS", {1: 1})


def screen(number, cursor=0, frame=0):
    """A window with a big number of stripes in it, the clock above, and perhaps a cursor or a frame."""
    pixels = np.full((SIZE[1], SIZE[0], 3), 255, np.uint8)
    pixels[:real.TOP] = random.randrange(256)
    pixels[real.TOP:, : 20 * number] = 40
    pixels[100:180, 200:203] = 255 - 200 * cursor
    if frame:
        pixels[60:220, 100:300] = 100 * frame
        pixels[66:214, 106:294] = 255
    return pixels


class Desk:
    """Shows the screens one after the other. An action brings the next one, and `slow` has the screens that then come first, one for each unit."""

    def __init__(self, *screens, slow=()):
        self.screens, self.slow, self.at, self.coming, self.looks = screens, slow, 0, [], 0
        self.task, self.voice, self.desktop, self.over = SimpleNamespace(), SimpleNamespace(zero=0), self, threading.Event()
        self.user = SimpleNamespace(heard=lambda until: 1, complete=lambda until: 1, last=lambda: (1, 0.0), words=lambda until: 0, clips=None)

    def screen(self):
        self.looks += 1
        now = self.coming[0] if self.coming else self.screens[self.at]
        return SimpleNamespace(pixels=now() if callable(now) else now)

    def play(self, model, units):
        model.start()
        wrote, is_open = [], False
        for _ in range(units):
            result = Result("succeeded") if is_open else None
            action = model.step(np.zeros(0), Image.fromarray(self.screen().pixels), result, lambda action: None).reply.action
            self.coming = self.coming[1:]
            is_open = action not in (None, FINISH, STUCK)
            if is_open:
                self.at, self.coming = min(self.at + 1, len(self.screens) - 1), [*self.slow]
            wrote.append(action)
        return wrote


def again(desk, codec, *moves):
    return real.Again(desk, codec, random.Random(1), (0, 0), moves=[real.Move(action, then, "", action == SAVE) for action, then in moves])


def test_an_action_waits_until_the_screen_looks_as_it_did_for_the_other_model(codec):
    desk = Desk(screen(1), screen(2), screen(3), slow=[screen(9), screen(8)])
    model = again(desk, codec, (ONE, screen(1)), (TWO, screen(2)), (FINISH, screen(3)))
    assert desk.play(model, 8) == [ONE, WAIT, WAIT, TWO, WAIT, WAIT, FINISH, WAIT]
    assert model.summary()["compared"][3] == (0, 0) and not any("detour" in note for note in model.notes.values())


def test_it_gives_up_if_the_screen_never_looks_like_that_again(codec, monkeypatch):
    monkeypatch.setattr(real, "PATIENCE", 3)
    desk = Desk(screen(1), screen(9))
    assert desk.play(again(desk, codec, (ONE, screen(1)), (TWO, screen(2)), (FINISH, screen(3))), 6) == [ONE, WAIT, WAIT, STUCK, WAIT, WAIT] and desk.over.is_set()


def test_if_nothing_is_to_be_done_it_says_so_after_a_second_of_silence(codec):
    desk = Desk(screen(1))
    desk.user.last = lambda: (1, 0.6)
    model = again(desk, codec, (FINISH, screen(1)))
    assert desk.play(model, 3) == [WAIT, FINISH, WAIT] and model.notes == {0: {"held": True}, 1: {"about": ""}}


def test_what_cannot_be_taken_back_waits_for_a_second_of_silence(codec):
    desk = Desk(screen(1), screen(2), screen(3))
    desk.user.last = lambda: (1, 2.6)
    model = real.Again(desk, codec, random.Random(1), (0, 0), moves=[real.Move(ONE, screen(1)), real.Move(TWO, screen(2), final=True), real.Move(FINISH, screen(3))])
    assert desk.play(model, 6) == [ONE, WAIT, WAIT, TWO, FINISH, WAIT]
    assert model.notes == {0: {"about": ""}, 1: {"held": True}, 2: {"held": True}, 3: {"about": "", "mark": {"undo": False}}, 4: {"about": ""}}


def test_what_is_not_needed_when_a_program_opens_at_once_is_left_out(codec):
    twice, enter = Click((250, 500), count=2), Press("enter")
    closed, opened, over = screen(1), screen(5), screen(9)
    moves = (twice, closed), (twice, closed), (enter, closed), (TWO, opened), (FINISH, over)
    assert (desk := Desk(closed, opened, over)).play(again(desk, codec, *moves), 4) == [twice, TWO, FINISH, WAIT]
    assert (desk := Desk(closed, closed, closed, opened, over)).play(again(desk, codec, *moves), 8) == [twice, WAIT, twice, WAIT, enter, TWO, FINISH, WAIT]


def test_nothing_is_left_out_while_the_screen_has_not_changed_or_if_its_effect_does_not_show(codec, monkeypatch):
    monkeypatch.setattr(real, "PATIENCE", 3)
    menu = Click((250, 500)), screen(1)
    for entry in (TWO, screen(5)), (SAVE, screen(5)):
        desk = Desk(screen(1), screen(1) if entry[0] == TWO else screen(9))
        wrote = desk.play(again(desk, codec, menu, entry, (ONE, screen(1) if entry[0] == TWO else screen(9)), (FINISH, screen(1))), 6)
        assert wrote[0] == menu[0] and wrote.count(STUCK) == 1 and entry[0] not in wrote


def test_a_frame_that_blinks_for_ever_does_not_keep_it_waiting(codec):
    class Blinking(Desk):
        def screen(self):
            self.looks += 1
            return SimpleNamespace(pixels=screen(self.at, frame=1 + self.looks % 2) if self.at else screen(0))

    desk = Blinking(*range(4))
    model = again(desk, codec, (ONE, screen(0)), (TWO, screen(1, frame=1)), (SAVE, screen(2, frame=2)), (FINISH, screen(3, frame=1)))
    assert desk.play(model, 6) == [ONE, WAIT, TWO, SAVE, FINISH, WAIT]


def test_a_blinking_cursor_is_no_change(codec):
    class Typing(Desk):
        def screen(self):
            self.looks += 1
            return SimpleNamespace(pixels=screen(1, cursor=self.looks % 2))

    desk = Typing(0, 0)
    model = again(desk, codec, (SAVE, screen(1)), (ONE, screen(1)), (FINISH, screen(1)))
    assert desk.play(model, 6) == [SAVE, WAIT, ONE, WAIT, FINISH, WAIT]
    model.summary()
    # That a file has been saved is not to be seen. The click has brought nothing.
    assert [note.get("detour", False) for note in model.notes.values()] == [False, True, False]
    assert not real.wide(real.changes(screen(1), screen(1, cursor=1))) and real.wide(real.changes(screen(1), screen(2)))


def test_the_units_of_a_step_in_vain_are_marked_and_a_move_of_the_pointer_brings_no_wait(codec):
    text = "word " * 100
    desk = Desk(*(screen(number) for number in range(1, 9)))
    model = again(desk, codec, (TypeText(text), screen(1)), (Press("ctrl+a"), None), (TypeText("a"), None), (FINISH, None))
    wrote = desk.play(model, 9)
    model.summary()
    pieces = wrote.index(Press("ctrl+a"))
    assert pieces > 1 and [unit for unit, note in model.notes.items() if note.get("detour")] == [*range(pieces)]
    desk = Desk(screen(1), screen(1), screen(2), screen(3))
    model = again(desk, codec, (Hover((500, 500)), screen(1)), (Scroll("y", -5), screen(1)), (ONE, screen(2)), (FINISH, screen(3)))
    assert desk.play(model, 5) == [Hover((500, 500)), Scroll("y", -5), ONE, FINISH, WAIT]
    assert model.summary() and not any("detour" in note for note in model.notes.values())


def steps(*rows):
    """Each row has an action, the screen before it and perhaps whether its effect does not show."""
    return [real.Step(real.Move(action, None, "", *unseen), pixels, np.False_) for action, pixels, *unseen in rows]


def with_box(pixels, left, top, right, bottom):
    pixels = pixels.copy()
    pixels[top:bottom, left:right] = 0
    return pixels


def test_steps_that_nobody_would_miss():
    page, menu, tip = screen(1), with_box(screen(1), 200, 100, 300, 200), with_box(screen(1), 10, 60, 60, 80)
    in_menu, elsewhere, twice, right = Click((625, 600)), Click((900, 900)), Click((252, 500), count=2), Click((500, 500), "right")
    for rows, wanted in (
        # Away and back again. The way back is worth learning.
        ([(TWO, page), (TWO, screen(5)), (TWO, page), (ONE, page), (FINISH, screen(2))], [0, 2]),
        # A menu is opened to copy something. That can't be seen afterwards.
        ([(TWO, page), (in_menu, menu, True), (ONE, page), (FINISH, screen(2))], []),
        ([(TWO, page), (in_menu, menu), (ONE, page), (FINISH, screen(2))], [0]),
        # The name of a button shows until the pointer goes on.
        ([(TWO, page), (elsewhere, tip), (FINISH, with_box(page, 300, 180, 400, 240))], [0]),
        ([(TWO, page), (elsewhere, tip), (FINISH, with_box(tip, 300, 180, 400, 240))], []),
        ([(TWO, page), (in_menu, menu), (FINISH, with_box(page, 10, 60, 60, 80))], []),
        ([(TypeText("24"), page), (Press("ctrl+a"), screen(2)), (TypeText("24"), screen(3)), (FINISH, screen(4))], [0]),
        ([(TypeText("24"), page), (Press("ctrl+a"), screen(2)), (Press("ctrl+b"), screen(3)), (FINISH, screen(4))], []),
        ([(ONE, page), (twice, screen(2)), (FINISH, screen(4))], [0]),
        ([(ONE, page), (elsewhere, screen(2)), (FINISH, screen(4))], []),
        # The menu has gone, but the file that it was about is still selected.
        ([(right, page), (Press("escape"), menu), (TWO, screen(2)), (FINISH, screen(3))], [0]),
        ([(ONE, page), (Hover((500, 500)), screen(2)), (Scroll("y", -5), screen(2)), (FINISH, screen(3))], [1, 2]),
        # The user has said something else, so the menu is closed again.
        ([(ONE, page), (right, screen(2)), (Press("escape"), screen(3))], []),
    ):
        assert real.in_vain(steps(*rows)) == wanted


def test_a_menu_that_is_left_for_another_one_is_in_vain():
    page = screen(1)
    sheet_menu, data_menu = (with_box(with_box(page, x, 45, x + 10, 55), x + 5, 60, x + 95, 200) for x in (75, 90))
    submenu = with_box(sheet_menu, 200, 100, 300, 160)
    sheet, entry, data = real.Move(Click((200, 200)), None, menu="sheet"), real.Move(Click((400, 400)), None), real.Move(Click((237, 200)), None, menu="data")
    end = (real.Move(ONE, None), data_menu), (real.Move(FINISH, None), screen(5))
    for rows, wanted in (([(sheet, page), (data, sheet_menu)], [0]), ([(sheet, page), (entry, sheet_menu), (data, submenu)], [0, 1]), ([(sheet, page), (sheet, sheet_menu)], [])):
        assert real.in_vain([real.Step(move, pixels, np.False_) for move, pixels in (*rows, *end)]) == wanted


def test_a_step_that_changed_a_setting_is_not_in_vain():
    page, menu, tick = screen(1), with_box(screen(1), 10, 60, 100, 200), Click((500, 500))
    rows = (ONE, page), (TWO, menu), (tick, screen(5)), (Press("escape"), screen(6)), (FINISH, page)
    for states, wanted in (((0, 0, 0, 0, 0), [0, 1, 2]), ((0, 0, 0, 1, 1), []), ((0, 0, 0, 1, 0), [0, 1, 2])):
        out = steps(*rows)
        for step, state in zip(out, states):
            step.state = state
        assert real.in_vain(out) == wanted


def test_marking_a_folder_is_in_vain_if_nothing_has_changed_until_it_is_done_again():
    mark = Press("ctrl+d")
    rows = (mark, screen(1), True), (ONE, screen(1)), (mark, screen(2), True), (FINISH, screen(2))
    for states, wanted in (((0, 0, 0, 1), [0]), ((0, 1, 1, 2), []), ((0, 0, 0, 0), [])):
        out = steps(*rows)
        for step, state in zip(out, states):
            step.state = state
        assert real.in_vain(out) == wanted


def chart(*names):
    """What a teacher does who opens these menus of the spreadsheet, the last of them to insert a chart."""
    opens = [Click((real.MENUS_OF["scalc"][name], real.MENU_ROW + 1)) for name in names]
    return [real.Move(ONE, screen(1)), *(real.Move(click, screen(2), menu=real.menu(click, "scalc")) for click in opens), real.Move(TWO, screen(3)), real.Move(FINISH, screen(4))]


def test_wrong_menus_are_opened_and_closed_before_the_right_one():
    row, rng = {"app": "scalc", "functions": ["InsertObjectChart"]}, random.Random(1)
    first, entry, *rest = chart("insert")
    for number, most in ((1, 1), (2, 2), (3, 3)):
        out = real.astray([first, entry, *rest], row, number, rng)
        assert out[0] == first and out[-3:] == [entry, *rest]
        looks = out[1:-3]
        assert [move.action for move in looks[1::2]] == [Press("escape")] * most and all(move.screen is entry.screen for move in looks[::2])
        names = [move.menu for move in looks[::2]]
        assert all(move.wrong for move in looks[::2]) and len({*names}) == most and [name for name in ("data", "format", "tools") if name in names] == names
        assert [move.action.point[0] for move in looks[::2]] == [real.MENUS_OF["scalc"][name] for name in names]
    # The teacher has looked into one of them anyway. No menu is open before that.
    out = real.astray(chart("data", "insert"), row, 3, rng)
    assert [move.menu for move in out] == ["", "format", "", "tools", "", "data", "insert", "", ""] and [move.wrong for move in out].count(True) == 2
    # Another document is chosen, the function is on a toolbar, or nobody knows where else it might be.
    for moves, other in ((chart("window"), row), (chart(), row), (chart("insert"), row | {"functions": ["InsertObjectChart", "Bold"]}), (chart("insert"), row | {"app": "files"})):
        assert real.astray(moves, other, 2, rng) == moves


def test_a_wrong_menu_is_not_learned_and_has_to_leave_everything_as_it_was(codec, monkeypatch):
    monkeypatch.setattr(real, "PATIENCE", 3)
    page, lit = screen(1), with_box(screen(1), 280, 64, 300, 88)
    moves = real.astray([real.Move(Click((118, 68)), page, menu="insert"), real.Move(TWO, screen(3)), real.Move(FINISH, screen(4))], {"app": "simpress", "functions": ["InsertGraphic"]}, 2, random.Random(1))
    wrote = [move.action for move in moves]
    desk = Desk(page, screen(2), lit, screen(5), lit, screen(3), screen(4))
    model = real.Again(desk, codec, random.Random(1), (0, 0), moves=moves)
    assert [action for action in desk.play(model, 12) if action != WAIT] == wrote and len(wrote) == 7
    assert model.summary()["astray"] == [moves[0].menu, moves[2].menu]
    assert [note.get("detour", False) for note in model.notes.values()] == [True, False, True, False, False, False, False]
    # Something else is open afterwards.
    desk = Desk(page, screen(2), with_box(page, 300, 180, 400, 240), screen(5))
    assert [action for action in desk.play(real.Again(desk, codec, random.Random(1), (0, 0), moves=moves), 10) if action != WAIT] == [*wrote[:2], STUCK]


def settings(opened, up=0):
    """The settings of the system. Their list has been moved up by so much, and behind them is another white window with words in it."""
    pixels = np.full((1080, 1920, 3), 90, np.uint8)
    pixels[60:700, 80:900] = 255
    pixels[60:700, 540:620:9] = 0
    pixels[141:959, 504:1486], pixels[142:189, 505:1485], pixels[189:958, 505:1485] = 150, 235, 255
    for number, (name, down) in enumerate(real.PAGES["settings"].items()):
        shown = 200 < down - up < 945
        if name == opened:
            pixels[220:900, 800:820 + 24 * number] = 200
            pixels[down - up - 22:down - up + 22 * shown, 505:747] = 233, 84, 32
        if shown:
            pixels[down - up - 5:down - up + 5, 547:620:3] = 40
    return pixels


def page(name, up=0):
    return Click((306, round((real.PAGES["settings"][name] - up) / 1.08)))


def test_wrong_pages_of_the_settings_come_before_the_right_one():
    def looks(name, function, opened, up=0, about="Click on {} in the left sidebar.", first=(), request="Change it, please."):
        moves = [*first, real.Move(page(name, up), settings(opened, up), about.format(name)), real.Move(FINISH, settings(name, up))]
        out = real.astray(moves, {"app": "settings", "functions": [function], "request": request}, 3, random.Random(1))
        assert out[:len(first)] == [*first] and out[-2:] == moves[-2:] and all(move.wrong for move in out[len(first):-2])
        assert all(abs(move.action.point[1] - page(move.menu, up).point[1]) <= 1 for move in out[len(first):-2])
        return [move.menu for move in out[len(first):-2]]

    assert looks("Accessibility", "Accessibility: Screen Keyboard", "Appearance", 359) == ["Keyboard", "Displays"]
    # One of them is open already.
    assert looks("Multitasking", "Multitasking: Hot Corner", "Appearance") == ["Displays", "Mouse & Touchpad"]
    # One of them is further up than the window shows, and the window behind has words there.
    assert looks("Privacy", "Privacy, File History & Trash: File History", "Appearance", 359) == ["Sharing", "Online Accounts"]
    # The request names the page, or the click went to another one, to something else, or to a list that closes after it.
    assert looks("Sound", "Sound: Over-Amplification", "Appearance") == ["Notifications"] and looks("Sound", "Sound: Over-Amplification", "Appearance", request="Open the sound settings.") == []
    assert looks("Sharing", "Privacy, Location: Location", "Appearance", about="Click on {} in the left sidebar, Privacy may be there.") == []
    assert looks("Sound", "Sound: Over-Amplification", "Appearance", about="Click on the switch for {}.") == []
    assert looks("Sound", "Sound: Over-Amplification", "Appearance", about="Scroll down in the left sidebar to find {}.") == []
    assert looks("Sound", "Sound: Over-Amplification", "Appearance", first=[real.Move(ONE, settings("Appearance"), "Click on the hamburger icon.")]) == []
    assert looks("Sound", "Sound: Over-Amplification", "Appearance", first=[real.Move(Click(ONE.point, "right"), settings("Appearance"), "Click on the trash.")]) == []


def test_only_the_right_page_is_learned(codec):
    first, right = settings("Appearance"), settings("Multitasking")
    moves = real.astray([real.Move(page("Multitasking"), first, "Click on Multitasking in the left sidebar."), real.Move(FINISH, right)], {"app": "settings", "functions": ["Multitasking: Workspaces"], "request": "Use only one workspace."}, 3, random.Random(1))
    model = real.Again(Desk(first, settings("Displays"), settings("Keyboard"), right), codec, random.Random(1), (0, 0), moves=moves)
    assert [action for action in model.session.desktop.play(model, 12) if action != WAIT] == [move.action for move in moves] and len(moves) == 4
    assert model.summary()["astray"] == ["Displays", "Keyboard"]
    assert [note.get("detour", False) for note in model.notes.values()] == [True, True, False, False]


def test_a_look_at_the_finished_work_is_marked(codec):
    desk = Desk(*(screen(number) for number in range(1, 4)))
    model = again(desk, codec, (ONE, screen(1)), (TWO, screen(2)), (FINISH, screen(3)))
    desk.play(model, 4)
    model.seen = [{"at": model.done[0].at - 1, "files": {}}, {"at": (model.done[0].at + model.done[1].at) / 2, "files": {"notes": "new"}}]
    model.summary()
    assert [note.get("detour", False) for note in model.notes.values()] == [False, True, False] and [step.state for step in model.done] == [0, 1, 1]
    model.seen = [*model.seen, {"at": (model.done[1].at + model.done[2].at) / 2, "files": {}}]
    model.summary()
    assert [step.state for step in model.done] == [0, 1, 0]


def test_a_long_text_goes_out_in_pieces(codec):
    text = "word " * 100
    desk = Desk(*(screen(number) for number in range(1, 9)))
    typed = [action.text for action in desk.play(again(desk, codec, (TypeText(text), screen(1)), (FINISH, None)), 9) if isinstance(action, TypeText)]
    assert len(typed) > 1 and "".join(typed) == text


def test_the_moves_come_from_the_folder_of_a_teacher(tmp_path):
    rows = [([ONE, TWO], "Open the file.", ""), ([], "", ""), ([SAVE], "", ""), ([ONE], "", "the entry Copy"), ([FINISH], "", "the end")]
    (tmp_path / "steps.jsonl").write_text("".join(json.dumps({"step": number, "actions": [*map(action_to_json, actions)], "sentence": sentence, "element": element, "final": number == 4}) + "\n"
                                                  for number, (actions, sentence, element) in enumerate(rows, 1)))
    for number in range(1, 5):
        Image.fromarray(screen(number)).save(tmp_path / f"{number}.png")
    saved, *others = [[(move.action, move.about, move.screen is None, move.unseen) for move in real.moves(tmp_path, request, "swriter")] for request in ("Copy it and save it.", "Copy it.", "It is safe.")]
    assert saved == [
        (ONE, "Open the file.", False, False), (TWO, "Open the file.", True, False), (SAVE, "", False, True), (ONE, "the entry Copy", False, True), (FINISH, "the end", True, False)]
    assert [move.final for move in real.moves(tmp_path, "Copy it and save it.", "swriter")] == [False, False, False, True, False]
    # Nobody has asked for the file to be saved.
    assert others == [[move for move in saved if move[0] != SAVE]] * 2


def test_a_click_that_comes_again_twice_is_left_out():
    twice = Click((252, 500), count=2)
    before, after = screen(1), screen(2)
    for first, wanted in ((ONE, [(twice, before)]), (TWO, [(TWO, before), (twice, after)]), (Click((250, 500), "right"), [(Click((250, 500), "right"), before), (twice, after)])):
        found = real.directly([real.Move(first, before), real.Move(twice, after)], "files")
        assert [(move.action, move.screen) for move in found] == wanted


@pytest.mark.parametrize("app, name, between, wanted", [
    ("files", "Plan 2.docx", [Press("ctrl+a")], ["Plan 2"]),
    ("files", "Plan.tar.gz", [ONE, TypeText("ctrl+a"), Press("ctrl+a"), TypeText("Plan.tar.gz"), Press("ctrl+a")], ["Plan"]),
    ("files", "Plan", [Press("ctrl+a")], ["Plan", Press("ctrl+a"), "Plan"]),
    ("files", "Plan.docx", [Press("enter"), Press("f2")], ["Plan.docx", Press("enter"), Press("f2"), "Plan.docx"]),
    ("scalc", "Plan.docx", [Press("ctrl+a")], ["Plan.docx", Press("ctrl+a"), "Plan.docx"]),
])
def test_a_new_name_is_typed_without_the_ending_if_that_would_be_there_twice(app, name, between, wanted):
    end = [Press("enter"), FINISH]
    wanted = [TypeText(each) if isinstance(each, str) else each for each in wanted]
    for start in real.Move(Press("f2"), None), real.Move(ONE, None, "Click on the Rename option in the menu"):
        found = real.directly([start, *(real.Move(action, None) for action in (TypeText(name), *between, TypeText(name), *end))], app)
        assert [move.action for move in found] == [start.action, *wanted, *end]


def test_a_name_that_was_right_at_once_or_that_is_typed_elsewhere_stays_as_it_is():
    everything = Press("ctrl+a"), TypeText("Plan.docx"), Press("enter")
    for actions in ((Press("f2"), *everything[1:]), (Press("f2"), *everything), (ONE, TypeText("Plan.docx"), *everything)):
        assert [move.action for move in real.directly([real.Move(action, None, "Click on the name") for action in actions], "files")] == [*actions]


def test_nobody_uses_a_run_if_it_is_unknown_what_was_changed_on_the_way(monkeypatch):
    monkeypatch.setattr(real, "UNDO_LIMIT_SECONDS", 0.05)

    def broken():
        raise RuntimeError("undo failed")

    assert real.past(SimpleNamespace(past=lambda: ["bookmarks"])) == ["bookmarks"]
    assert real.past(SimpleNamespace(past=broken)) == ["unknown: RuntimeError undo failed"]
    assert real.past(SimpleNamespace(past=lambda: time.sleep(0.3)))[0].startswith("unknown: TimeoutError")


def test_the_last_change_is_awaited_until_the_desktop_has_written_it_down(tmp_path, monkeypatch):
    before, after = {"files": {"a": "one"}}, {"files": {"b": "one"}}
    written = iter([[], [{"at": 1.0, **before}], [{"at": 1.0, **before}, {"at": 2.0, **after}]])
    monkeypatch.setattr(desk, "inside", lambda desktop, command, **more: after | {"copies": {}} if command == "look" else {"seen": next(written)})
    started = SimpleNamespace(desktop=None, also={})
    assert [now["at"] for now in real.written_down(started, tmp_path)] == [1.0, 2.0] and (tmp_path / "seen.json.gz").exists()
    monkeypatch.setattr(real, "WRITE_SECONDS", 0)
    with pytest.raises(TimeoutError):
        real.written_down(started, tmp_path)


def test_a_session_names_the_programs_and_the_models_behind_the_task():
    made = {"functions": ["Bold"], "sources": {"contents": "maker/model 1a", "task": "a program", "request": "maker/model 1a", "understood": "other/model 2b", "license": "Apache-2.0"}}
    assert made_by("en000-1-000", made) == [*REAL, Source("maker/model", "1a", "Apache-2.0", "contents of en000-1-000"), Source("maker/model", "1a", "Apache-2.0", "request of en000-1-000"),
                                            Source("other/model", "2b", "Apache-2.0", "understood of en000-1-000")]


class Talking(Desk):
    """The user says more while the program works. A unit is over one second after the other by the clock of this desk, and each word takes half a second."""

    def __init__(self, *screens, lines, **more):
        super().__init__(*screens, **more)
        self.now, self.next = 0.0, None
        texts = ["Go", *(text for _, text in lines)]
        clips = {text: Clip(np.zeros(0), tuple({"t": n / 2, "end": n / 2 + 0.5, "text": word} for n, word in enumerate(text.split()))) for text in texts}
        self.task = Talk("a", "", "en", "", "Go", None, None, None, more=tuple(Line(kind, text, None) for kind, text in lines))
        self.user = User(self.task, self, None, clips, None, None)
        self.user._times, self.user._ends = [(-9.0, -8.5)], [-8.5]

    def annotate(self, next_line):
        self.next = next_line

    def play(self, model, units, monkeypatch):
        monkeypatch.setattr(real, "time", SimpleNamespace(monotonic=lambda: self.now, time=lambda: self.now, sleep=lambda seconds: None))
        model.start()
        wrote, is_open = [], False
        for unit in range(units):
            self.now = unit + 1.3
            if self.next and self.next[1] <= unit + 1:
                clip = self.user.clips[episode.lines(self.task)[self.next[0]]]
                self.user._times.append((self.next[1], self.next[1] + clip.asked))
                self.user._ends, self.next = [self.next[1] + word["end"] for word in clip.words], None
            action = model.step(np.zeros(0), Image.fromarray(self.screen().pixels), Result("succeeded") if is_open else None, lambda action: None).reply.action
            self.coming = self.coming[1:]
            is_open = action not in (None, FINISH, STUCK)
            if is_open:
                self.at, self.coming = min(self.at + 1, len(self.screens) - 1), [*self.slow]
            wrote.append(action)
        return wrote


THREE, FOUR = Click((500, 250)), Click((500, 750))


def in_two(desk, codec, *moves, begins, over=False, ends):
    cuts = [{"begins": begins, "ends": ends, "over": over}]
    todo, starts = real.in_parts([real.Move(action, screen(number), step=number) for number, action in enumerate(moves, 1)], cuts)
    return real.Again(desk, codec, random.Random(1), (0, 0), moves=todo, begins=starts)


def test_the_moves_for_the_old_wish_are_made_until_a_word_calls_it_off_and_the_new_ones_once_the_user_has_finished(codec, monkeypatch):
    desk = Talking(*(screen(number) for number in range(1, 7)), lines=[("switch", "Uh no do the other one now")])
    model = in_two(desk, codec, ONE, TWO, THREE, FOUR, FINISH, begins=1, ends=3)
    wrote = desk.play(model, 16, monkeypatch)
    begin, end = desk.user._times[-1]
    clear, over = math.floor(begin + 1.0 + WORD_ERR_SECONDS), math.floor(end)
    # The user speaks once the first click has had its effect. The other clicks for the old wish follow each other, although somebody speaks.
    assert wrote[:3] == [ONE, TWO, THREE] and 2 <= begin and [action for action in wrote if action] == [ONE, TWO, THREE, FOUR, FINISH] and 3 <= clear
    assert wrote.index(FOUR) == math.ceil(end) - 1 and over <= wrote.index(FOUR)
    # Nobody learns to do nothing before that word comes, but everybody learns to listen after it.
    assert {unit for unit, note in model.notes.items() if not note.get("learn", True)} == {*range(3, clear)}
    assert [step.move.part for step in model.done] == [0, 0, 0, 1, 1]


def test_a_run_is_given_up_if_the_old_wish_is_off_before_all_of_its_moves_are_made(codec, monkeypatch):
    monkeypatch.setattr(real, "SLOW_SECONDS", 0)
    desk = Talking(*(screen(number) for number in range(1, 7)), lines=[("cancel", "Stop it")], slow=[screen(9), screen(8)])
    wrote = desk.play(in_two(desk, codec, ONE, TWO, THREE, FOUR, FINISH, begins=0, ends=3), 9, monkeypatch)
    assert STUCK in wrote and FOUR not in wrote


def test_what_the_user_only_adds_disturbs_nothing(codec, monkeypatch):
    desk = Talking(*(screen(number) for number in range(1, 7)), lines=[("add", "And no other one")])
    model = in_two(desk, codec, ONE, TWO, THREE, FOUR, FINISH, begins=0, ends=2)
    wrote = desk.play(model, 12, monkeypatch)
    assert wrote[:2] == [ONE, TWO] and wrote.index(THREE) == math.ceil(desk.user._times[-1][1]) - 1
    assert [model.notes[unit] for unit in range(2, wrote.index(THREE))] in ([{"held": True}] * (wrote.index(THREE) - 2), [{"learn": False}] + [{"held": True}] * (wrote.index(THREE) - 3))


def test_if_the_user_speaks_after_everything_is_done_the_work_is_over_twice(codec, monkeypatch):
    desk = Talking(*(screen(number) for number in range(1, 7)), lines=[("drop", "No put the last one back")])
    model = in_two(desk, codec, ONE, TWO, THREE, FINISH, begins=2, ends=2, over=True)
    wrote = desk.play(model, 20, monkeypatch)
    begin, _ = desk.user._times[-1]
    assert [action for action in wrote if action] == [ONE, TWO, FINISH, THREE, FINISH] and wrote[:3] == [ONE, TWO, FINISH]
    assert program.BETWEEN_SECONDS[0] <= begin - 3.3 <= program.BETWEEN_SECONDS[1] and not any(note.get("learn") is False for note in model.notes.values())


def test_what_is_taken_back_later_was_not_in_vain(codec, monkeypatch):
    desk = Talking(screen(1), screen(5), screen(1), lines=[("drop", "No put it back")])
    todo, begins = real.in_parts([real.Move(ONE, screen(1), step=1), real.Move(TWO, screen(5), step=2), real.Move(FINISH, screen(1), step=3)], [{"begins": 1, "ends": 1, "over": False}])
    model = real.Again(desk, codec, random.Random(1), (0, 0), moves=todo, begins=begins)
    desk.play(model, 12, monkeypatch)
    model.summary()
    assert [step.move.action for step in model.done] == [ONE, TWO, FINISH] and not any(note.get("detour") for note in model.notes.values())


def test_the_user_may_want_something_else_before_anything_is_done(codec, monkeypatch):
    desk = Talking(screen(1), screen(2), lines=[("correct", "No the other one")])
    model = in_two(desk, codec, ONE, FINISH, begins=0, ends=0)
    wrote = desk.play(model, 12, monkeypatch)
    model.summary()
    assert [action for action in wrote if action] == [ONE, FINISH] and wrote.index(ONE) == math.ceil(desk.user._times[-1][1]) - 1
    assert not any(note.get("detour") for note in model.notes.values())


@pytest.mark.parametrize("done, when, kind, count, wanted", [
    # Two more steps are made while the user begins to speak, but never one that finishes the next change.
    ([0, 0, 1, 1, 1, 1], (1, False), "drop", 3, (2, 4)),
    ([0, 0, 1, 1, 2], (1, False), "drop", 3, (2, 3)),
    ([0, 0, 1, 1, 1], (1, True), "drop", 3, None),
    ([0, 0, 1, 1, 1, 1], (1, True), "drop", 3, (3, 5)),
    ([0, 0, 1, None], (1, False), "switch", 3, (2, 2)),
    ([0, 0, 0], (0, True), "switch", 3, None),
    ([0, None, 1], (0, False), "correct", 1, (0, 0)),
    # What is added comes after everything else.
    ([0, 0, 1, 1], (1, True), "add", 2, None),
    ([0, 0, 1, 1, 2], (1, True), "add", 2, (3, 4)),
    ([0, 0, 1, 1, 2], (2, False), "cancel", 2, (4, 4, True)),
    # Another change was made first.
    ([0, None, 2], (1, False), "drop", 3, None),
    # The next change takes one step only.
    ([0, 1, 2], (1, True), "drop", 3, (1, 1)),
    ([0, 1], (0, True), "switch", 1, (0, 0)),
])
def test_where_a_line_comes(done, when, kind, count, wanted):
    line = {"kind": kind, "when": dict(zip(("done", "into"), when))}
    assert midway.cut(done, line, count, 0, 2) == (wanted and midway.Cut(*wanted))


def test_nobody_knows_that_something_is_off_before_a_word_says_so():
    row = {"request": "Rename the notes and delete the photo.", "lines": [{"kind": "drop", "text": "Stop, leave the photo."}, {"kind": "drop", "text": "The notes with the photo from the summer and everything else, no."}]}
    assert [midway.meanwhile(row, number) for number in (0, 1)] == [2, 3]


def test_how_many_changes_are_finished(tmp_path):
    (tmp_path / "en001").mkdir()
    (tmp_path / "en001/files.json").write_text(json.dumps({"files": {name: {"kind": "txt"} for name in ("Documents/a.txt", "Documents/b.txt")}}))
    changes = [{"function": "view.rename", "place": {"kind": "file", "path": "Documents/a.txt"}, "value": "Plan"}, {"function": "view.move-to-trash", "place": {"kind": "file", "path": "Documents/b.txt"}, "value": None}]
    row = {"app": "files", "contents": "en001", "start": {}, "changes": changes, "goal": {"ways": [], "typed": ["Plan"]}, "lines": [{"kind": "drop", "changes": changes[1:], "goal": {"ways": []}}]}
    started = desk.Started.__new__(desk.Started)
    started.words, started.begun = ["Plan"], {"files": {"Documents/a.txt": "one", "Documents/b.txt": "two"}, "trash": {}, "bookmarks": [], "starred": []}
    progress = midway.Finished(started, row, tmp_path)
    renamed, thrown = {"Documents/plan.txt": "one", "Documents/b.txt": "two"}, {"files": {"Documents/a.txt": "one"}, "trash": {"Documents/b.txt": "two"}}
    counts = [progress.counts(started.begun | now) for now in ({}, {"files": renamed}, {"files": {"Documents/plan.txt": "one"}, "trash": thrown["trash"]}, thrown, {"files": {"Documents/a.txt": "one"}})]
    assert counts == [[0, 0], [1, None], [2, None], [None, 1], [None, None]] and midway.at_last(row)["goal"] == {"ways": [], "typed": ["Plan"]}


def test_how_many_switches_are_set(tmp_path):
    one, two = [switch for switch in switches.SWITCHES if switch.app == "settings" and [*switch.options] == ["on", "off"]][:2]
    change = lambda switch: {"function": switch.id, "place": switch.place, "value": "on" if switch.default == "off" else "off"}
    row = {"app": "settings", "start": {}, "changes": [change(one), change(two)], "goal": {}, "lines": [{"kind": "cancel", "changes": [], "goal": {}}]}
    started = desk.Started.__new__(desk.Started)
    before = one.options[one.default] | two.options[two.default]
    started.words, started.begun = [], {"files": {}, "trash": {}, "bookmarks": [], "starred": [], "settings": before}
    now = lambda *done: started.begun | {"settings": before | {key: value for switch in done for key, value in switch.options[change(switch)["value"]].items()}}
    assert [midway.Finished(started, row, tmp_path).counts(each) for each in (now(), now(one), now(two), now(one, two))] == [[0, 0], [1, None], [None, None], [2, None]]
