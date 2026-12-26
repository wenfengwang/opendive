import json
import random
import time
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image
from sd_server.native.format import Click, Codec, Hover, Press, Result, Scroll, Settings, Status, TypeText, action_to_json
from sd_server.native.session_file import Source
from test_native_format import ByteTokenizer

from desktop_sessions import program, real
from desktop_sessions.convert import REAL, made_by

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
        self.task, self.voice, self.desktop = SimpleNamespace(), SimpleNamespace(zero=0), self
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
    assert desk.play(again(desk, codec, (ONE, screen(1)), (TWO, screen(2)), (FINISH, screen(3))), 6) == [ONE, WAIT, WAIT, STUCK, WAIT, WAIT]


def test_if_nothing_is_to_be_done_it_says_so_after_a_second_of_silence(codec):
    desk = Desk(screen(1))
    desk.user.last = lambda: (1, 0.6)
    model = again(desk, codec, (FINISH, screen(1)))
    assert desk.play(model, 3) == [WAIT, FINISH, WAIT] and model.notes == {0: {"held": True}, 1: {"about": ""}}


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
    (tmp_path / "steps.jsonl").write_text("".join(json.dumps({"step": number, "actions": [*map(action_to_json, actions)], "sentence": sentence, "element": element}) + "\n"
                                                  for number, (actions, sentence, element) in enumerate(rows, 1)))
    for number in range(1, 5):
        Image.fromarray(screen(number)).save(tmp_path / f"{number}.png")
    saved, *others = [[(move.action, move.about, move.screen is None, move.unseen) for move in real.moves(tmp_path, request, "swriter")] for request in ("Copy it and save it.", "Copy it.", "It is safe.")]
    assert saved == [
        (ONE, "Open the file.", False, False), (TWO, "Open the file.", True, False), (SAVE, "", False, True), (ONE, "the entry Copy", False, True), (FINISH, "the end", True, False)]
    # Nobody has asked for the file to be saved.
    assert others == [[move for move in saved if move[0] != SAVE]] * 2


def test_nobody_uses_a_run_if_it_is_unknown_what_was_changed_on_the_way(monkeypatch):
    monkeypatch.setattr(real, "UNDO_LIMIT_SECONDS", 0.05)

    def broken():
        raise RuntimeError("undo failed")

    assert real.past(SimpleNamespace(past=lambda: ["bookmarks"])) == ["bookmarks"]
    assert real.past(SimpleNamespace(past=broken)) == ["unknown: RuntimeError undo failed"]
    assert real.past(SimpleNamespace(past=lambda: time.sleep(0.3)))[0].startswith("unknown: TimeoutError")


def test_a_session_names_the_programs_and_the_models_behind_the_task():
    made = {"functions": ["Bold"], "sources": {"contents": "maker/model 1a", "task": "a program", "request": "maker/model 1a", "understood": "other/model 2b", "license": "Apache-2.0"}}
    assert made_by("en000-1-000", made) == [*REAL, Source("maker/model", "1a", "Apache-2.0", "contents of en000-1-000"), Source("maker/model", "1a", "Apache-2.0", "request of en000-1-000"),
                                            Source("other/model", "2b", "Apache-2.0", "understood of en000-1-000")]
