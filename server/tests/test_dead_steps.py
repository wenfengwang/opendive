import random
from collections import Counter
from dataclasses import replace

import numpy as np
import pytest
from sd_server.native.format import Click, Press, Scroll, Status, TypeText, to_grid
from test_real_software import Desk, at_once, codec, screen  # noqa: F401

from desktop_sessions import dead, real

WIDTH, HEIGHT = 1920, 1080
FINISH, STUCK = Status("finish"), Status("impossible")


def at(x, y):
    return to_grid(x, WIDTH), to_grid(y, HEIGHT)


def window(*boxes):
    pixels = np.full((HEIGHT, WIDTH, 3), 250, np.uint8)
    for left, top, right, bottom, color in boxes:
        pixels[top:bottom, left:right] = color
    return pixels


def ways(app, *moves, start=None, times=1):
    """What could come instead of these moves, by its kind. The rest stays as it is."""
    out = {}
    for number in range(len(moves)):
        for kind, first, last, instead in dead.found(moves, number, {"app": app, "start": start or {}}, times, random.Random(number)):
            assert [move.dead for move in instead[:times]] == [kind] * times and not any(move.dead for move in instead[times:])
            assert instead[0].screen is moves[first].screen and all(move.screen is None for move in instead[1:times])
            out.setdefault(kind, []).append([move.action for move in [*moves[:first], *instead, *moves[last:]]])
    return out


PAGE = window()
TWICE, RIGHT = Click(at(600, 400), count=2), Click(at(600, 400), button="right")
ONCE, ENTER, DONE = Click(at(600, 400)), Press("enter"), real.Move(FINISH, PAGE)


def test_one_click_where_two_are_needed_or_a_key_with_nothing_selected():
    found = ways("files", real.Move(TWICE, PAGE, "Double-click on the folder to open it"), DONE)
    assert found["one click"] == [[ONCE, TWICE, FINISH], [ONCE, ENTER, FINISH]]
    assert found["no selection"] == [[ENTER, ONCE, ENTER, FINISH]]
    assert ways("scalc", real.Move(TWICE, PAGE, "Double-click on the cell"), DONE)["one click"] == [[ONCE, TWICE, FINISH]]


def test_a_key_with_nothing_selected_before_the_menu_or_with_it():
    entry, name = Click(at(640, 520)), TypeText("plan")
    found = ways("files", real.Move(RIGHT, PAGE, "Right-click on the file"), real.Move(entry, PAGE, "Click on Rename... in the menu"), real.Move(name, PAGE), DONE)
    assert found["no selection"] == [[Press("f2"), ONCE, Press("f2"), name, FINISH], [Press("f2"), RIGHT, entry, name, FINISH]]
    found = ways("files", real.Move(ONCE, PAGE, "Click on the file to select it"), real.Move(Press("delete"), PAGE), DONE)
    assert found["no selection"] == [[Press("delete"), ONCE, Press("delete"), FINISH]]


def test_typing_before_the_cursor_is_in_the_field_or_a_button_that_is_still_grey():
    field, words = Click(at(900, 200)), TypeText("spring")
    found = ways("browser", real.Move(field, PAGE, "Click into the search field"), real.Move(words, PAGE), DONE)
    assert found["no cursor"] == [[words, field, words, FINISH]]
    assert "no cursor" not in ways("browser", real.Move(field, PAGE, "Click into the search field"), real.Move(TypeText("a" * 31), PAGE), DONE)
    create = Click(at(700, 380))
    found = ways("files", real.Move(ONCE, PAGE, "Click on New Folder in the menu"), real.Move(words, PAGE), real.Move(create, PAGE, "Click on Create"), DONE)
    into = Click(at(700 + dead.FIELD_FROM_BUTTON[0], 380 + dead.FIELD_FROM_BUTTON[1]))
    assert found["grey button"] == [[ONCE, create, into, words, create, FINISH]]


def test_what_is_open_already_is_clicked_again():
    place, file = Click(at(150, 300)), Click(at(900, 500))
    open_ = window((0, 280, 300, 320, 200))
    moves = real.Move(place, PAGE, "Click on Documents in the left sidebar"), real.Move(file, open_, "Click on the menu button"), replace(DONE, screen=open_)
    assert ways("files", *moves)["open already"] == [[place, place, file, FINISH]]
    assert "open already" not in ways("files", moves[0], replace(moves[1], screen=PAGE), DONE)
    button, lower, folder = Click((18, 123)), Click((18, 186)), {"folder": "Documents"}
    assert ways("files", moves[1], DONE, start=folder)["open already"] == [[button, file, FINISH]]
    order = ["google-chrome.desktop", "gnome-control-center.desktop", "org.gnome.Nautilus.desktop"]
    assert ways("files", moves[1], DONE, start=folder | {"dock": order})["open already"] == [[lower, file, FINISH]]
    assert "open already" not in ways("files", moves[1], DONE)
    # A click elsewhere would close the menu.
    for opens in replace(moves[0], about="Open the drop-down menu"), replace(moves[0], action=RIGHT, about="Right-click on it"):
        assert ways("files", opens, moves[1], DONE, start=folder)["open already"] == [[button, opens.action, file, FINISH]]
    assert "open already" not in ways("files", moves[0], real.Move(Scroll("y", -3), open_), DONE)


def test_a_click_beside_it_goes_to_a_blank_place():
    page = window((880, 480, 920, 520, 30))
    [[beside, right, _]] = ways("files", real.Move(Click(at(900, 500)), page, "Click on the button"), DONE)["beside"]
    assert right == Click(at(900, 500)) and dead.plain(page, *(round(part * size / 1000) for part, size in zip(beside.point, (WIDTH, HEIGHT))))
    assert "beside" not in ways("files", real.Move(Click(at(900, 500)), page, "Click on the entry in the menu"), DONE)
    # The whole row of a switch may react, up to the edge of the box around it.
    page = window((500, 470, 950, 530, 255), (880, 490, 920, 510, 30))
    [[beside, *_]] = ways("settings", real.Move(Click(at(900, 500)), page, "Click on the toggle to turn it on"), DONE)["beside"]
    assert beside.point[0] > at(950, 500)[0]


def test_one_place_of_a_run_gets_the_step_and_the_action_after_it_is_another_one():
    moves = [real.Move(TWICE, PAGE, "Double-click on the folder to open it"), real.Move(RIGHT, PAGE, "Right-click on the file"), real.Move(ONCE, PAGE, "Click on Delete in the menu"), DONE]
    kinds = Counter()
    for seed in range(60):
        out = dead.dead(moves, {"app": "files", "start": {}}, 3, random.Random(seed))
        vain = [number for number, move in enumerate(out) if move.dead]
        assert vain == [*range(vain[0], vain[0] + 3)] and len({out[number].action for number in vain}) == 1
        assert not dead.same(out[vain[0]].action, out[vain[-1] + 1].action) and out[-1].action == FINISH
        kinds[out[vain[0]].dead] += 1
    assert {"one click", "no selection"} <= {*kinds}
    assert dead.dead([DONE], {"app": "files", "start": {}}, 1, random.Random(1)) == [DONE]


def replay(desk, codec, *moves):  # noqa: F811
    return real.Again(desk, codec, random.Random(1), (0, 0), moves=moves)


@pytest.mark.parametrize("cursor", [0, 1])
def test_such_a_step_and_the_seconds_after_it_are_not_learned(codec, monkeypatch, cursor):  # noqa: F811
    monkeypatch.setattr(real, "DEAD_WAITS", (3, 3))
    once, twice = Click((250, 500)), Click((250, 500), count=2)
    vain = real.Move(once, None, "This brings nothing: one click.", dead="one click", helps="two clicks")
    desk = Desk(screen(1), screen(1, cursor), screen(1, cursor), screen(2))
    model = replay(desk, codec, replace(vain, screen=screen(1)), vain, real.Move(twice, None), real.Move(FINISH, screen(2)))
    wrote = desk.play(model, 14)
    acts = [unit for unit, action in enumerate(wrote) if action]
    assert [wrote[unit] for unit in acts] == [once, once, twice, FINISH] and acts[1] - acts[0] == acts[2] - acts[1] == 4
    summary = model.summary()
    assert summary["dead"] == {"why": "one click", "times": 2, "helps": "two clicks", "changed": [pytest.approx(cursor * .0025, abs=.001), 0]}
    assert [unit for unit, note in model.notes.items() if note.get("detour")] == acts[:2]
    assert sorted(unit for unit, note in model.notes.items() if note.get("learn") is False) == [unit for unit in range(acts[0], acts[2]) if unit not in acts]


def test_it_gives_up_if_something_happens_after_all(codec):  # noqa: F811
    vain = real.Move(Click((250, 500)), screen(1), "This brings nothing: beside.", dead="beside", helps="the right place")
    desk = Desk(screen(1), screen(2))
    assert [action for action in desk.play(replay(desk, codec, vain, real.Move(Click((750, 500)), None), real.Move(FINISH, screen(3))), 12) if action] == [vain.action, STUCK]
