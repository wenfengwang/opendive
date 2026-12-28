import json
import random
import threading
from base64 import b64encode
from collections import Counter
from hashlib import sha256
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont
from sd_server.native.format import Click, Codec, Drag, Hover, Press, Reply, Result, Scroll, Settings, Status, TypeText, to_commands
from desktops.episode import User
from desktops.voice import Clip, clip_id
from sd_server.native.session_file import StoredUnit, check, write
from small_office import GRID, SmallOffice, SmallTerminal, SmallWriter, catalog
from test_desktop_sessions import ran  # noqa: F401
from test_native_format import ByteTokenizer
from ubuntu_tasks.compare import differences

from office_sessions import helper, pace
from office_sessions import person as person_module
from office_sessions.commands import Route, at_hand, routes
from office_sessions.convert import after_failing, after_slips, closed_again, convert, idle, in_vain, prompt, said_midway, say, without_waiting
from office_sessions.eyes import FRAME, WRITING, Eyes
from office_sessions.finds import misnamed, unspoken, wrong_places
from office_sessions.helper import Helper, Progress, place_of
from office_sessions.kept_out import asks_for, draw, groups, read
from office_sessions.mix import do_in_vain, look_elsewhere, top
from office_sessions.person import Person, Stuck, can_fail, corners, grid, hurry, letter, on_the_way, steps_in
from office_sessions.record import as_expected, fill_dock, later, luck, plan, said_later
from office_sessions.shown import missing
from office_sessions.survey import effect
from office_sessions.typist import somebody

KNOWN = catalog()


@pytest.fixture(autouse=True)
def at_once(monkeypatch):
    monkeypatch.setattr(person_module, "settle", lambda eyes, until, limit=0: eyes.look())


def step(command, at, **args):
    return {"at": {"sheet": "One"} | at, "command": command, "args": args}


def task(*steps, request="", begins="shown", **more):
    changes = [{"function": s.get("command") or s["name"], "place": {"at": [s["at"]], "says": "", "holds": ""}} for s in steps]
    return {"id": "t", "app": "scalc", "request": request, "begins": begins, "changes": changes, "goal": {"file": "Table.xlsx", "ways": [[*steps]]}} | more


def work(office, row, seed=1, planned=(), **options):
    """Does a task and gives back all moves, each with whether it has done what it was for."""
    person, moves = Person(office, KNOWN, random.Random(seed), **options), []
    person.planned = [*planned]
    hurry(office, person, person.task(row), seen=lambda move, look, right: moves.append((move, right)))
    return moves


def what(moves):
    return [move.what for move, _ in moves]


def marked(office, command):
    return {f"{chr(65 + c)}{r + 1}" for _, c, r, name in office.looks if name == command}


def test_the_ways_to_a_command_come_from_the_configuration_of_the_program():
    known = routes(KNOWN, "scalc")
    assert known[".uno:Bold"] == [Route("menu", ("Format", "Text", "Bold")), Route("tool", ("Formatting", "Bold"), 0), Route("popup", ("cell", "Bold")), Route("keys", ("ctrl+b",))]
    assert at_hand(known[".uno:Bold"], "scalc", {"sheet": "One", "columns": ["B", "B"]}) == {"menu", "tool", "keys"}
    assert at_hand(known[".uno:Strikeout"], "scalc", {"sheet": "One", "cells": "B2"}) == {"menu"}


@pytest.mark.parametrize("at, cells", [({"cells": "B2"}, {"B2"}), ({"cells": "B2:C4"}, {"B2", "B3", "B4", "C2", "C3", "C4"})])
def test_it_selects_the_cells_first_and_then_gives_the_command(at, cells):
    for seed in range(12):
        office = SmallOffice()
        moves = work(office, task(step("Bold", at)), seed)
        assert marked(office, "Bold") == cells and office.given == ["Bold"] and all(right for _, right in moves)


def test_it_mostly_takes_the_button_that_can_be_seen_and_otherwise_the_menu():
    kinds = Counter(what(work(SmallOffice(), task(step(command, {"cells": "B2"})), seed))[-1].partition(":")[0] for command in ("Italic", "Strikeout") for seed in range(60))
    assert 45 <= kinds["tool"] <= 58 and kinds["menu"] >= 60


def test_what_is_selected_already_is_used_at_once():
    office = SmallOffice()
    office.chosen = [(1, 1, 1, 1)]
    assert len(work(office, task(step("Italic", {"cells": "B2"})), seed=2)) == 1 and marked(office, "Italic") == {"B2"}


@pytest.mark.parametrize("slip", ["menu", "dialog"])
def test_a_wrong_menu_is_never_opened_twice_and_nobody_learns_it(slip):
    for seed in range(20):
        office = SmallOffice()
        moves = work(office, task(step("Strikeout", {"cells": "B2"})), seed, [slip])
        opened = [move.what for move, _ in moves if move.what.startswith("open the menu")]
        wrong = [move for move, _ in moves if move.slip]
        assert wrong and {move.slip for move in wrong} == {slip} and len(opened) == len({*opened}) and opened[-1] == "open the menu Format"
        assert marked(office, "Strikeout") == {"B2"} and office.given[-1] == "Strikeout" and len(office.undo) == 1


def test_it_looks_in_other_places_before_the_right_one_and_changes_nothing_there():
    places = [{"path": ["Data", "Sort..."], "dialog": True}, {"path": ["Insert"], "dialog": False}, {"deck": "Styles"}]
    for seed in range(20):
        office = SmallOffice()
        moves = work(office, task(step("Italic", {"cells": "B2"}), step("Strikeout", {"cells": "C2"}), looks=places, looks_at=1), seed)
        looked = [move for move, _ in moves if move.slip]
        assert {move.slip for move in looked} == {"elsewhere"} and [move.what for move in looked] == ["look in the menu Data", "look in Sort", "look in the menu Insert", "look in the side bar Styles"]
        assert what(moves).index("look in the menu Data") > next(n for n, name in enumerate(what(moves)) if "Italic" in name)
        assert marked(office, "Strikeout") == {"C2"} and len(office.undo) == 2 and all(right for _, right in moves) and not isinstance(moves[-1][0].action, Press)


def test_nobody_looks_elsewhere_for_a_button_that_can_be_seen():
    moves = work(SmallOffice(), task(step("Italic", {"cells": "B2"}), looks=[{"path": ["Insert"], "dialog": False}], looks_at=0))
    assert not any(move.slip for move, _ in moves)


@pytest.mark.parametrize("dead, tried", [
    ({"how": "tab", "times": 2}, "go to the tab, which is open already"), ({"how": "dock", "times": 3}, "go to the program, which is open already"), ({"how": "again", "times": 1}, "click on it, although it is selected already"),
    ({"how": "beside", "times": 2, "then": "tool"}, "click beside the button"), ({"how": "beside", "times": 2, "then": "menu"}, "click beside the button"),
])
def test_after_tries_without_effect_it_does_something_else(dead, tried):
    for seed in range(10):
        office = SmallOffice()
        moves = work(office, task(step("Italic", {"cells": "B2"}), dead=dead, dead_at=0), seed)
        tries = [n for n, (move, _) in enumerate(moves) if move.slip]
        assert what(moves)[tries[0] : tries[-1] + 1] == [tried] * dead["times"] and {moves[n][0].slip for n in tries} == {"dead"}
        assert not moves[tries[-1]][0].action == moves[tries[-1] + 1][0].action and marked(office, "Italic") == {"B2"} and len(office.undo) == 1
        assert dead.get("then", "") in what(moves)[-1]


def test_a_gray_entry_is_clicked_in_vain_but_not_one_that_stays_out_of_training():
    row = task(step("Strikeout", {"cells": "B2"}), dead={"how": "entry", "times": 1}, dead_at=0)
    office = SmallOffice(gray=("Italic",))
    assert "click on Italic beside it, which is gray" in what(work(office, row)) and office.given == ["Strikeout"]
    with pytest.raises(Stuck, match="nothing gray"):
        work(SmallOffice(gray=("Italic",)), row, out=[".uno:Italic"])


def test_after_a_click_on_a_button_that_does_nothing_it_goes_another_way():
    for seed in range(20):
        office = SmallOffice()
        moves = work(office, task(step("Italic", {"cells": "B2"})), seed, ["ignored"])
        spots = [move.action.point for move, _ in moves if isinstance(move.action, Click)]
        assert sum(move.slip == "ignored" for move, _ in moves) == 1 and marked(office, "Italic") == {"B2"} and len(spots) == len({*spots})


@pytest.mark.parametrize("slip, given", [("undone", 3), ("short", None)])
def test_it_takes_back_what_was_done_to_other_cells_or_does_the_rest(slip, given):
    for seed in range(15):
        office = SmallOffice()
        moves = work(office, task(step("Italic", {"cells": "B2:B5"})), seed, [slip])
        assert marked(office, "Italic") == {"B2", "B3", "B4", "B5"} and any(move.slip == slip for move, _ in moves)
        assert given is None or len(office.given) == given and office.given[1] == "Undo"


def test_it_reads_the_name_of_a_color_before_it_clicks_on_it(monkeypatch):
    monkeypatch.setattr(person_module, "HABIT", 1)
    counts = set()
    for color in (0xFFBF00, 0x2A6099, 0x81D41A):
        for request in ("Color it", "Paint this cell", "Fill it in", "Please shade it", "Make it stand out", "Give it a color"):
            office, again = SmallOffice(), SmallOffice()
            row = task(step("BackgroundColor", {"cells": "B2"}, BackgroundColor=color), request=request)
            moves = [move for move, _ in work(office, row, 1)]
            name = office.looks["One", 1, 1, "BackgroundColor"]
            here = next(n for n, move in enumerate(moves) if move.what == "open the colors") + 1
            *wrong, right, pick = moves[here:]
            left, top, right_side, bottom = pick.box
            inside = [left < x * 1.92 < right_side and top < y * 1.08 < bottom for x, y in (move.action.point for move in moves[here:])]
            assert pick.what == f"pick {name}" and isinstance(pick.action, Click) and right.what == f"rest on {name}" and not right.slip and inside == [False] * len(wrong) + [True, True]
            assert all(isinstance(move.action, Hover) and move.named for move in [*wrong, right]) and all(move.slip == "color" for move in wrong)
            counts.add(len(wrong))
            assert [move.action for move, _ in work(again, row, 2) if isinstance(move.action, Hover)] == [move.action for move in [*wrong, right]]
    assert len(counts) > 2


def test_a_task_can_say_on_how_many_other_colors_the_pointer_rests_first(monkeypatch):
    monkeypatch.setattr(person_module, "HABIT", 1)
    for count in range(5):
        moves = work(SmallOffice(), task(step("BackgroundColor", {"cells": "B2"}, BackgroundColor=0x2A6099), others=[count]))
        assert sum(move.slip == "color" for move, _ in moves) == count


def test_other_colors_come_closer_and_neither_how_many_there_were_nor_the_last_step_tells_when_it_is_the_right_one():
    square = lambda column, row: {"role": "list item", "name": f"{column} {row}", "box": [18 * column, 18 * row, 18 * column + 16, 18 * row + 16]}
    squares, size = [square(column, row) for row in range(10) for column in range(12)], lambda place: max(map(abs, place))
    onto_it, onto_another, columns, past = Counter(), Counter(), set(), 0
    for seed in range(6000):
        column, row, count = seed % 12, seed // 12 % 10, 1 + seed % 4
        some = on_the_way(random.Random(seed), squares[12 * row + column], squares, count)
        away = [(a - column, b - row) for a, b in ([int(part) for part in i["name"].split()] for i in some)]
        assert len(set(away)) == count and (0, 0) not in away and all(abs(a) <= 6 and abs(b) <= 2 for a, b in away) and all(size(a) >= size(b) for a, b in zip(away, away[1:]))
        onto_it[size(away[-1])] += 1 / 6000
        if count > 1:
            onto_another[size([b - a for a, b in zip(*away[-2:])])] += 1 / 4500
        columns.update(abs(a) for a, _ in away)
        past += any(a[0] * b[0] < 0 for a, b in zip(away, away[1:]))
        below = [b for _, b in away[-2:]] + [0]
        assert below == sorted(below, reverse=True)
    assert columns == {*range(7)} and past > 600 and sum(abs(onto_it[n] - onto_another[n]) for n in range(7)) < 0.1
    assert on_the_way(random.Random(1), squares[40], squares, 0) == []


def test_the_wrong_place_is_the_column_beside_and_never_the_same_column_with_its_heading():
    taken = set()
    for seed in range(30):
        person = Person(SmallOffice(), KNOWN, random.Random(seed))
        taken |= {(cells, person.mistaken({"sheet": "One", "cells": cells})["cells"]) for cells in ("B2:B5", "C2:C5")}
    assert taken == {("B2:B5", "A2:A5"), ("B2:B5", "C2:C5"), ("C2:C5", "B2:B5"), ("C2:C5", "D2:D5")}


def test_a_table_is_only_sorted_wrongly_by_another_column():
    wrong = lambda office, seed: Person(office, KNOWN, random.Random(seed)).mistaken({"sheet": "One", "cells": "B3"}, across=True)
    assert {wrong(SmallOffice(), seed)["cells"] for seed in range(20)} == {"A3", "C3"}
    alone = SmallOffice()
    alone.words = {place: text for place, text in alone.words.items() if place[1] == 1}
    assert not any(wrong(alone, seed) for seed in range(20))


def test_it_points_anywhere_at_the_sheet_before_it_turns_the_wheel_and_goes_about_half_as_far_as_it_sees():
    places = set()
    for seed in range(10):
        office = SmallOffice(used=(3, 80))
        moves = [move for move, _ in work(office, task(step("Italic", {"cells": "B70"}), request="Make the cell under it italic"), seed, planned=["beside"])]
        first = next(n for n, move in enumerate(moves) if isinstance(move.action, Scroll))
        assert isinstance(moves[first - 1].action, Hover) and all(abs(move.action.delta) <= 6 for move in moves if isinstance(move.action, Scroll))
        assert "write the new value" not in [move.what for move in moves] and marked(office, "Italic") == {"B70"}
        places.add(moves[first - 1].action.point)
    left, top, right, bottom = [*grid(*GRID[:2]), *grid(*GRID[2:])]
    assert len(places) == 10 and all(left < x < right and top < y < bottom for x, y in places) and max(x for x, _ in places) - min(x for x, _ in places) > (right - left) / 4


def test_keys_select_a_part_of_a_table_that_goes_on_for_many_screens():
    for seed in range(12):
        office = SmallOffice(used=(3, 400))
        moves = work(office, task(step("Italic", {"cells": "B3:B401"}), request="Everything below the second line in italics"), seed)
        assert marked(office, "Italic") == {f"B{n}" for n in range(3, 402)} and len(moves) <= 8 and all(right for _, right in moves)


def test_the_row_with_the_total_under_a_long_part_is_left_out():
    for seed in range(12):
        for cells, total in (("B3:B400", True), ("B3:C400", True), ("B3:C401", False)):
            office = SmallOffice(used=(3, 400))
            moves = work(office, task(step("Italic", {"cells": cells}), request="Everything below the second line in italics"), seed)
            a, b, c, d = corners({"cells": cells})
            assert marked(office, "Italic") == {f"{letter(column)}{row + 1}" for column in range(a, c + 1) for row in range(b, d + 1)} and ("leave out the row with the total" in what(moves)) == total and all(right for _, right in moves)


def test_a_row_many_screens_away_is_searched_for_by_a_name_that_somebody_has_said():
    for seed in range(10):
        office = SmallOffice(used=(3, 400))
        office.words |= {("One", 0, 90): "Ora Ford (old)", ("One", 0, 250): "Ora Ford"}
        row = task(step("Italic", {"cells": "C251"}), request="make the price of ora ford italic")
        row["changes"][0]["place"]["says"] = "cell C251, column “price” of the row “Ora Ford”, in the tab “One”"
        moves = what(work(office, row, seed))
        assert marked(office, "Italic") == {"C251"} and moves[:5] == ["open the search", "write what to look for", "look for it", "look for it", "close the search"]


def test_the_wheel_is_not_turned_up_to_a_row_that_nobody_can_know_to_be_there():
    for seed in range(10):
        for row, begins, scrolls in ((30, 60, False), (12, 40, False), (45, 40, False), (2, 40, True)):
            office = SmallOffice(used=(3, 80))
            office.words["One", 0, row], office.top = "Ora Ford", begins
            wanted = task(step("Italic", {"cells": f"C{row + 1}"}), request="make the price of ora ford italic")
            wanted["changes"][0]["place"]["says"] = f"cell C{row + 1}, column “price” of the row “Ora Ford”, in the tab “One”"
            moves = work(office, wanted, seed)
            up = [move for move, _ in moves if isinstance(move.action, Scroll) and move.action.delta > 0]
            assert marked(office, "Italic") == {f"C{row + 1}"} and bool(up) == scrolls and ("look for it" in what(moves)) == (row < begins and not scrolls)


def test_a_long_part_that_begins_far_down_is_reached_by_the_number_of_its_first_row():
    for seed in range(10):
        for request in ("Italic for column B from row two hundred and fifty-one down to the end", "把 B 列从第二百五十一行到最后都变成斜体", "everything from cell b251 down to the last one in italics"):
            office = SmallOffice(used=(3, 900))
            moves = work(office, task(step("Italic", {"cells": "B251:B901"}), request=request), seed)
            assert marked(office, "Italic") == {f"B{n}" for n in range(251, 902)} and all(right for _, right in moves)
            assert "go there" in what(moves) and "select down to the last cell" in what(moves) and not any(isinstance(move.action, Scroll) for move, _ in moves)


def test_it_only_goes_to_a_cell_by_its_name_when_somebody_has_said_it_or_it_can_be_seen():
    by_name = lambda request: sum("go there" in what(work(SmallOffice(used=(3, 80)), task(step("Italic", {"cells": "B70"}), request=request), seed)) for seed in range(30))
    assert by_name("Make cell B 70 italic") > 5 and by_name("Make the last price italic") == 0


def test_a_formula_goes_into_the_first_cell_and_is_copied_down():
    for seed in range(20):
        office = SmallOffice()
        work(office, task({"at": {"sheet": "One", "cells": "E2:E8"}, "name": "formula", "args": {"formula": "=B2*2"}}), seed)
        assert [office.words["One", 4, row] for row in range(1, 8)] == ["=B2*2"] * 7 and ("One", 4, 8) not in office.words


@pytest.mark.parametrize("name, args, cell, keys", [
    ("value", {"value": "0042"}, "E2", ["'0042"]), ("value", {"value": 42}, "E2", ["42"]), ("value", {"value": "March 2026"}, "E2", ["'March 2026"]), ("value", {"value": "May"}, "E2", ["May"]), ("value", {"value": "0042"}, "G2", ["0042"]),
    ("typed", {"words": "2026-03-01"}, "E2", ["2026-03-01"]), ("value", {"value": "B1"}, "B12", ["B1", "delete"]), ("value", {"value": "B1"}, "E2", ["B1"]),
    ("value", {"value": 7}, "H2", ["7", "delete"]),
])
def test_what_is_written_stays_as_it_is_unless_it_is_meant_to_become_a_number_or_a_date(name, args, cell, keys):
    office = SmallOffice()
    office.looks["One", 6, 1, "text"] = True
    office.words["One", 7, 8] = "7月"
    moves = [move.action for move, _ in work(office, task({"at": {"sheet": "One", "cells": cell}, "name": name, "args": args}))]
    assert [a.text if isinstance(a, TypeText) else a.keys for a in moves[-1 - len(keys) :]] == [*keys, "enter"]


def test_only_what_can_be_seen_to_have_been_added_is_taken_away():
    row = task({"at": {"sheet": "One", "cells": "B12"}, "name": "value", "args": {"value": "B1"}})
    assert ["take away what LibreOffice has added" in what(work(SmallOffice(adds=adds), row)) for adds in (True, False)] == [True, False]


def typed(name, value, cells):
    return {"at": {"sheet": "One", "cells": cells}, "name": name, "args": {"words" if name == "typed" else name: value}}


def before_writing(office, row, seed):
    """What has been done before anything is written into a cell, with what is selected after each move and the last row in view."""
    seen, person = [], Person(office, KNOWN, random.Random(seed))
    hurry(office, person, person.task(row), seen=lambda move, look, right: seen.append((move.what, look["chosen"]["cells"][0].partition(":")[0], look["chosen"]["seen"][3])))
    return seen[: [name for name, *_ in seen].index("write into the cell")]


@pytest.mark.parametrize("last", [9, 80])
def test_a_key_goes_to_the_last_row_before_a_formula_even_if_it_can_be_seen_already(last):
    for seed in range(20):
        office = SmallOffice(used=(3, last))
        formula = f'=SUMIF(B2:B{last + 1},"B7",D2:D{last + 1})'
        seen = before_writing(office, task(typed("formula", formula, "F2")), seed)
        assert office.words["One", 5, 1] == formula and seen[0][:2] == ("go to the last row", f"D{last + 1}") and seen[-1][:2] == ("click on the cell", "F2")


def test_the_first_row_is_looked_at_too_if_it_was_out_of_view():
    for seed in range(20):
        office = SmallOffice(used=(3, 80))
        office.top = 40
        rows = [row for *_, row in before_writing(office, task(typed("formula", "=SUM(B2:B81)", "B82"), request="Add them up below"), seed)]
        assert rows[0] > 80 and min(rows) == 30


@pytest.mark.parametrize("below, up", [({0: "Total"}, 1), ({0: "合计", 1: "7"}, 1), ({}, 0)])
def test_a_row_with_a_total_is_not_part_of_the_table(below, up):
    for seed in range(20):
        office = SmallOffice(used=(3, 80))
        office.words |= {("One", column, 81): text for column, text in below.items()}
        seen = before_writing(office, task(typed("formula", "=SUM(B2:B81)", "F2")), seed)
        assert [name for name, *_ in seen][: up + 1] == ["go to the last row", *["go up to the last row of the table"] * up] and seen[up][1].endswith("81")


@pytest.mark.parametrize("last", [83, 200])
def test_the_wheel_goes_to_rows_that_end_where_no_key_stops(last):
    for seed in range(20):
        office = SmallOffice(used=(3, last))
        seen = before_writing(office, task(typed("formula", "=SUM(B2:B81)", "F2")), seed)
        assert "go to the last row" not in [name for name, *_ in seen] and any(row > 81 for *_, row in seen)


def test_a_cell_that_is_selected_from_the_start_stays_selected_while_somebody_looks_for_the_last_row():
    for seed in range(20):
        office = SmallOffice(used=(3, 80))
        office.chosen = [(5, 1, 5, 1)]
        seen = before_writing(office, task(typed("formula", "=SUM(B2:B81)", "F2"), begins="selected"), seed)
        assert {cell for _, cell, _ in seen} == {"F2"} and max(row for *_, row in seen) > 80 and seen[-1][2] < 60


def test_nobody_goes_back_to_a_last_row_that_was_on_the_screen_at_the_beginning():
    for seed in range(20):
        office = SmallOffice(used=(3, 80))
        office.chosen, office.top = [(5, 1, 5, 1)], 60
        rows = [row for *_, row in before_writing(office, task(typed("formula", "=SUM(B2:B81)", "F2"), begins="selected"), seed)]
        assert rows == sorted(rows, reverse=True) and office.top == 0


def test_the_wheel_changes_its_direction_only_once_from_the_middle_of_a_table():
    for seed in range(20):
        office = SmallOffice(used=(3, 120))
        office.chosen, office.top = [(5, 1, 5, 1)], 50
        rows = [row for *_, row in before_writing(office, task(typed("formula", "=SUM(B2:B121)", "F2"), begins="selected"), seed)]
        highest = rows.index(max(rows))
        assert max(rows) > 120 and rows[: highest + 1] == sorted(rows[: highest + 1]) and rows[highest:] == sorted(rows[highest:], reverse=True) and office.top == 0


def test_the_first_row_below_frozen_headings_is_brought_back_although_the_headings_are_in_view():
    ticks = Person(SmallOffice(), KNOWN, random.Random(1)).ticks
    assert ticks(3, 4, 120, 150, 4, 3) > 0
    assert not any(ticks(first, last, 120, 150, 4, 3) for first, last in ((0, 3), (-1, -1), (3, 130), (3, 500)))


def test_a_window_without_the_keyboard_counts_as_open_a_moment_later(monkeypatch):
    monkeypatch.setattr(Person, "listed", lambda person, name: {"role": "canvas", "box": [600, 300, 700, 400]})
    person, look = Person(SmallOffice(), KNOWN, random.Random(1)), lambda t, **more: {"title": "", "open": [], "windows": [], "front": False, "t": t} | more
    person.now |= {"manager": {"title": "Home", "front": True}}
    opened, own = lambda: next(person.open("Documents/List.xlsx")).until, {"title": "List.xlsx - LibreOffice Calc", "open": ["List.xlsx"]}
    first, second, behind = opened(), opened(), opened()
    assert opened()(look(1, front=True, **own)) and [first(look(0)), first(look(1, **own)), first(look(2, **own))] == [False, False, True]
    beside_another = {"title": "Old.xlsx - LibreOffice Calc", "open": ["Old.xlsx", "List.xlsx"], "windows": [{"role": "frame", "title": own["title"], "box": [72, 27, 1920, 1080]}]}
    assert [second(look(1, front=True, **beside_another)), second(look(2, **beside_another))] == [False, True]
    assert [behind(look(t, open=["List.xlsx"])) for t in range(4)] == [False, False, False, True]


@pytest.mark.parametrize("files, frame, listed, first", [
    ([105, 240, 885, 790], None, None, "open the file on the desktop"),
    ([105, 240, 1010, 790], None, None, "open the file on the desktop"),
    ([105, 240, 1011, 790], None, None, "search for the file"),
    ([105, 240, 1100, 790], None, None, "search for the file"),
    ([105, 240, 993, 460], [72, 27, 1920, 1080], None, "search for the file"),
    ([105, 240, 800, 790], None, {"role": "canvas", "name": "List.xlsx", "box": [600, 300, 700, 400]}, "open the file"),
])
def test_a_file_whose_icon_nothing_covers_is_opened_on_the_desktop(monkeypatch, files, frame, listed, first):
    person, icon = Person(SmallOffice(), KNOWN, random.Random(3)), {"picture": [1028, 400, 1092, 464], "name": [1010, 470, 1110, 516]}
    monkeypatch.setattr(person.eyes, "ask", lambda what, **_: {"icons": {"List.xlsx": icon}, "files": {"items": [], "box": files}}[what], raising=False)
    monkeypatch.setattr(Person, "listed", lambda *_: listed)
    monkeypatch.setattr(person.rng, "random", lambda: 0.9)
    person.now |= {"manager": {"title": "Home", "front": True}, "title": "", "open": [], "windows": [], "frame": frame}
    move = next(person.open("Desktop/List.xlsx"))
    assert move.what == first
    if first == "open the file on the desktop":
        assert move.action.count == 2 and move.box == icon["picture"]


def test_a_new_window_is_clicked_on_at_its_title_whatever_libreoffice_says_about_its_place():
    person, old, full = Person(SmallOffice(), KNOWN, random.Random(1)), [347, 44, 2001, 1032], [72, 27, 1920, 1080]
    for others, frame, title in (([], full, [272, 39, 772, 55]), ([], [267, 149, 2115, 1202], [272, 39, 772, 55]), ([], [267, 149, 1467, 949], [467, 161, 967, 177]), ([("New.docx - LibreOffice Writer", full), ("Notes.docx - LibreOffice Writer", old)], old, [272, 39, 772, 55])):
        person.now |= {"front": False, "title": "Old.xlsx - LibreOffice Calc", "frame": frame, "windows": [{"role": "frame", "title": name, "box": box} for name, box in others]}
        assert next(person.awake("New.docx")).box == title


def test_somebody_looks_at_a_column_before_the_heading_and_the_formula_beside_it():
    for seed in range(10):
        moves = lambda formula, cells, seed=seed: what(work(SmallOffice(), task(typed("value", "Share", "E1"), typed("formula", formula, cells)), seed))
        writes = ["click on the cell", "write into the cell", "take it", "write into the cell", "take it"]
        assert moves("=B2/SUM(B$2:B$10)", "E2:E10")[:6] == ["go to the last row", *writes]
        assert moves("=B2*2", "E2:E10")[:6] == ["go to the last row", *writes] and moves("=B2*2", "E2")[:5] == writes


def test_only_an_address_that_somebody_has_said_is_written_into_the_name_box():
    for name, value in (("value", 42), ("formula", "=B2*2"), ("typed", "2026-03-01")):
        moves = lambda request: what(work(SmallOffice(), task(typed(name, value, "F6"), request=request)))
        assert "go there" in moves("Put it into F6") and "click on the cell" not in moves("Put it into F6")
        assert "go there" not in moves("Put it into the 6th row") and "click on the cell" in moves("Put it into the 6th row")
    italic = lambda request: [what(work(SmallOffice(), task(step("Italic", {"cells": "B6"}), request=request), seed)) for seed in range(20)]
    assert any("go there" in moves for moves in italic("Make B6 italic")) and all("click on the cell" in moves for moves in italic("Make the price in the 6th row italic"))


def test_a_heading_that_has_been_in_view_is_not_looked_at_again():
    for seed in range(12):
        office, row = SmallOffice(used=(3, 80)), task(typed("formula", "=SUM(B2:B81)", "B82"), request="Under Price, put the sum of all of them")
        row["changes"][0]["place"]["says"], office.words["One", 1, 0] = "the empty cell under the column “Price”", "Price"
        last_in_view = [last for *_, last in before_writing(office, row, seed)]
        assert last_in_view == sorted(last_in_view)


def test_a_cell_is_clicked_on_if_the_one_beside_it_is_to_be_taken_first():
    for seed in range(10):
        office = SmallOffice()
        moves = [move for move, _ in work(office, task(typed("value", 42, "E6"), request="Put 42 into E6"), seed, planned=["beside"])]
        assert [(move.what, move.slip) for move in moves[:2]] in ([("click on the cell", "beside"), (f"go one row {key}", "")] for key in ("up", "down")) and office.words["One", 4, 5] == "42"


def keys(moves):
    return [move.action.keys for move in moves if isinstance(move.action, Press)]


@pytest.mark.parametrize("at, pressed", [({"cells": "C3:C6"}, ["shift+down"] * 3), ({"rows": [3, 6]}, ["shift+down"] * 3 + ["shift+space"]), ({"cells": "C3:C12"}, ["f8", "f8"]), ({"rows": [3, 12]}, ["f8", "f8", "shift+space"])])
def test_cells_of_one_column_and_rows_are_selected_with_keys_from_the_first_one_down(at, pressed):
    clicks = set()
    for seed in range(12):
        office = SmallOffice(used=(3, 30))
        moves = [move for move, right in work(office, task(step("Italic", at)), seed) if right]
        some = [n for n, move in enumerate(moves) if move.what in ("click on the first cell", "click on the last cell")]
        first, last = 3, int(str(at).rpartition("6")[1] and 6 or 12)
        assert len(some) == 1 + ("f8" in pressed) and keys(moves[some[0] :])[: len(pressed)] == pressed and not any(isinstance(move.action, Drag) for move in moves)
        assert marked(office, "Italic") == {f"{letter(c)}{r}" for c in (range(21) if "rows" in at else [2]) for r in range(first, last + 1)}
        clicks.add(moves[some[0]].action.point)
    assert len(clicks) > 6


@pytest.mark.parametrize("at", [{"cells": "C3:C6"}, {"rows": [3, 6]}, {"cells": "C3:C12"}, {"rows": [3, 12]}])
def test_one_row_too_many_or_too_few_is_seen_and_put_right_with_a_key(at):
    wrong, right = set(), set()
    for seed in range(30):
        office = SmallOffice(used=(3, 30))
        moves = [move for move, _ in work(office, task(step("Italic", at)), seed, planned=["beside"])]
        slips = [n for n, move in enumerate(moves) if move.slip]
        assert len(slips) == 1 and len(office.undo) == 1 and {r for r in range(1, 31) if f"C{r}" in marked(office, "Italic")} == {*range(3, 7 if "6" in str(at) else 13)}
        n = slips[0] + (moves[slips[0] + 1].what == "end the selection")
        wrong.add(moves[slips[0]].what)
        right.add(moves[n + 1].what)
    assert wrong == {"click on the cell above or below", "take one row too many" if "6" in str(at) else "click on the cell above or below the last one"} and right >= {"go one row up", "go one row down", "leave out the last row"}


def test_the_menu_of_the_right_button_opens_on_the_right_cell_after_a_correction():
    for seed in range(20):
        office, moves = SmallOffice(), []
        person = Person(office, KNOWN, random.Random(seed), ways=dict.fromkeys(("menu", "tool", "side", "keys"), 1e-9) | {"popup": 1.0})
        person.habit, person.planned = 0, ["beside"]
        hurry(office, person, person.task(task(step("Bold", {"cells": "C7"}))), seen=lambda move, look, right: moves.append(move))
        assert moves[1].what in ("go one row up", "go one row down") and moves[2].action.button == "right" and marked(office, "Bold") == {"C7"}


def test_after_a_search_keys_go_along_the_row_to_the_right_cell():
    for seed in range(12):
        office = SmallOffice(used=(3, 400))
        office.words["One", 0, 299] = "maple"
        moves = [move for move, right in work(office, task(step("Italic", {"cells": "D300"}), request="Put the price of the maple in italics") | {"changes": [{"function": "Italic", "place": {"at": [{"sheet": "One", "cells": "D300"}], "says": "the column “price” of the row “maple”"}}]}, seed) if right]
        after = moves[next(n for n, move in enumerate(moves) if move.what == "close the search") + 1 :]
        assert keys(after)[:3] == ["right"] * 3 and marked(office, "Italic") == {"D300"} and not any(move.what == "click on the cell" for move in moves)


def test_a_row_is_selected_at_its_head_to_freeze_those_above_it():
    office = SmallOffice()
    moves = work(office, task(step("FreezePanes", {"cells": "A4"})))
    assert moves[0][0].what == "select it at its head" and office.chosen == [(0, 3, 1023, 3)] and office.given == ["FreezePanes"]


def test_nothing_is_selected_to_freeze_the_first_row():
    office = SmallOffice()
    assert what(work(office, task(step("FreezePanesRow", {"cells": "A2"})))) == ["open the menu View", "menu: View > FreezePanesRow"] and office.given == ["FreezePanesRow"]


FILLED = {"at": {"sheet": "One", "cells": "E2:E8"}, "name": "formula", "args": {"formula": "=B2*2"}}


@pytest.mark.parametrize("how, then, one", [
    ("value", "undo", step("Bold", {"cells": "B2"})), ("value", "another way", step("Bold", {"cells": "B2"})), ("value", "at once", {"at": {"sheet": "One", "cells": "E2"}, "name": "value", "args": {"value": "4125"}}), ("value", "undo", FILLED),
    ("range", "at once", step("Bold", {"cells": "B2:B6"})), ("range", "undo", step("Bold", {"rows": [2, 4]})), ("range", "another way", step("Bold", {"cells": "B2:B6"})), ("range", "at once", FILLED), ("range", "undo", FILLED), ("range", "another way", FILLED),
    ("dialog", "at once", step("RowHeight", {"rows": [2, 3]}, RowHeight=1000)), ("dialog", "another way", step("RowHeight", {"rows": [2, 3]}, RowHeight=1000)),
])
def test_a_last_step_that_fails_is_seen_and_put_right(how, then, one):
    right = SmallOffice()
    work(right, task(one))
    for seed in range(15):
        office = SmallOffice()
        moves = work(office, task(one, fails={"how": how, "then": then}), seed)
        wrong = [n for n, (move, _) in enumerate(moves) if move.slip]
        assert wrong and {moves[n][0].slip for n in wrong} == {"failed"} and moves[wrong[-1] + 1][0].action != moves[wrong[-1]][0].action
        assert office.looks == right.looks and office.words == right.words
        assert then != "undo" or moves[wrong[-1] + 1][0].what == "take it back"


def test_only_what_can_be_seen_to_be_wrong_fails():
    filled = lambda cells: can_fail({"at": {"sheet": "One", "cells": cells}, "name": "formula", "args": {}})
    assert "range" in filled("E2:E8") and "range" not in filled("E2:E90") and "range" not in filled("E2")
    assert can_fail(step("Bold", {"cells": "B2"}))["value"] == ("undo", "another way") and can_fail({"at": {"slide": 1, "shape": 0}, "command": "Bold", "args": {}}) == {}
    assert "range" in can_fail(step("Bold", {"cells": "B2:B6"})) and "range" not in can_fail(step("Bold", {"cells": "B2:B6", "also": {"cells": "D2"}}))


def test_two_parts_that_get_the_same_are_selected_together():
    row = task(step("Italic", {"columns": ["B", "B"]}), step("Italic", {"columns": ["D", "D"]}))
    some = [work(office := SmallOffice(), row, seed) and office for seed in range(20)]
    assert all({cell[0] for cell in marked(office, "Italic")} == {"B", "D"} for office in some) and {len(office.undo) for office in some} == {1, 2}


def test_the_longer_of_two_parts_is_selected_first_and_two_long_ones_are_not_selected_together():
    every = lambda *parts: {f"{letter(c)}{r + 1}" for a, b, d, e in map(lambda cells: corners({"cells": cells}), parts) for c in range(a, d + 1) for r in range(b, e + 1)}
    for parts, times in ((("B3:B5", "D3:D101"), {1, 2}), (("B3:B101", "D3:D101"), {2}), (("B3:B5", "D3:D401"), {2})):
        some = [work(office := SmallOffice(used=(3, corners({"cells": parts[1]})[3])), task(*(step("Italic", {"cells": cells}) for cells in parts), request="Everything in italics"), seed) and office for seed in range(20)]
        assert all(marked(office, "Italic") == every(*parts) for office in some) and {len(office.undo) for office in some} == times


def test_a_click_on_what_is_selected_already_is_not_made_while_two_parts_are():
    row = task(step("Italic", {"cells": "B2"}), step("Italic", {"cells": "D4"}), dead={"how": "again", "times": 2}, dead_at=0)
    for seed in range(20):
        office = SmallOffice()
        assert sum(move.slip == "dead" for move, _ in work(office, row, seed)) == 2 and marked(office, "Italic") == {"B2", "D4"} and len(office.undo) == 2


@pytest.mark.parametrize(("pointer", "box", "covered"), [((18, 186), [74, 172, 211, 194], True), ((18, 186), [74, 400, 211, 420], False), ((18, 186), [900, 172, 960, 194], False), ((18, 186), [10, 190, 60, 212], False), ((300, 186), [74, 172, 211, 194], False)])
def test_the_pointer_leaves_the_dock_before_a_click_on_what_its_label_covers(pointer, box, covered):
    person = Person(SmallOffice(), KNOWN, random.Random(1))
    person.pointer, moves = pointer, []
    steps = person.click(box, "click on it")
    try:
        moves.append(next(steps))
        while True:
            moves.append(steps.send(person.now))
    except StopIteration:
        pass
    assert [type(m.action) for m in moves] == ([Hover, Click] if covered else [Click])


LONG = "Every volunteer brings a pair of gloves, a bottle of water and something to eat for the break at noon. The tools are in the shed behind the old mill."
TEXT = ("Garden day", "Please bring the green bags to the gate before nine.", LONG, "What to bring", "The green bags are for leaves only. Glass goes into the green bags of room 214.", "Thank you!")


def in_writer(at, command="Bold", request="", seed=1, planned=(), text=TEXT, **start):
    """Does one step in a text and gives back the program and the moves."""
    writer = SmallWriter(*text)
    for name, value in start.items():
        setattr(writer, name, value)
    row = task({"at": at, "command": command, "args": {}}, request=request) | {"app": "swriter", "goal": {"file": "Text.docx", "ways": [[{"at": at, "command": command, "args": {}}]]}}
    return writer, work(writer, row, seed, planned)


def test_words_are_selected_by_searching_for_them():
    writer, moves = in_writer({"paragraphs": [2, 2], "words": "bottle of water"}, request="make bottle of water bold")
    assert what(moves)[:4] == ["open the search", "write what to look for", "look for it", "close the search"] and all(right for _, right in moves)
    assert writer.bold() == {2: "bottle of water"} and not any(isinstance(move.action, Drag) for move, _ in moves)


@pytest.mark.parametrize("n, first, times", [(1, 0, 1), (4, 0, 2), (4, 3, 1)])
def test_it_goes_on_until_the_right_one_of_several_places_is_selected(n, first, times):
    writer, moves = in_writer({"paragraphs": [n, n], "words": "green bags"}, request="make green bags bold", ends=[[first, 0], [first, 0]])
    assert what(moves).count("look for it") == times and writer.bold() == {n: "green bags"}


def test_it_only_writes_what_has_been_said_or_can_be_seen():
    text = (*TEXT[:4], *[f"Line {n} is only here to fill the page." for n in range(40)], TEXT[4], "请姜伟协助确认，提升整体响应速度。")
    for n, words, request, scrolls in (
        (44, "for leaves only", "make for leaves only bold", False), (44, "room 214", "make room two hundred fourteen bold", True), (44, "for leaves only", "make the last part of the sentence bold", True),
        (45, "提升整体响应速度", "把提升整体响应速度加粗", False), (45, "请姜伟协助确认", "把请姜伟协助确认加粗", True),
    ):
        writer, moves = in_writer({"paragraphs": [n, n], "words": words}, request=request, text=text)
        assert any(isinstance(move.action, Scroll) for move, _ in moves) == scrolls and what(moves).index("open the search") == (0 if not scrolls else len(moves) - 5) and writer.bold() == {n: words}


PARTS = ("Costs", "We order green bags in spring.", *[f"Line {n} is only here to fill the page." for n in range(24)], "Dates", *[f"Day {n} begins at nine." for n in range(12)], "We order green bags in autumn.", *[f"Note {n} is only here to fill the page." for n in range(30)])


def test_the_heading_is_in_view_before_one_of_several_places_is_taken():
    for seed in range(12):
        writer, moves = in_writer({"paragraphs": [39, 39], "words": "green bags"}, request="under dates, make green bags bold", seed=seed, text=PARTS, headings=(0, 26))
        search = what(moves)[: what(moves).index("close the search")]
        assert search[:4] == ["open the search", "write what to look for", "look for it", "look for it"] and {*search[4:]} == {"point at what has to move", "scroll up to the heading"}
        assert all(right for _, right in moves) and writer.bold() == {39: "green bags"} and {"26", "39"} <= writer.place()["shown"].keys()


@pytest.mark.parametrize("top, up", [(0, False), (22, False), (32, True)])
def test_the_heading_above_a_paragraph_has_been_in_view_before_somebody_clicks_there(top, up):
    for seed in range(12):
        writer, moves = in_writer({"paragraphs": [39, 39]}, seed=seed, text=PARTS, headings=(0, 26), top=top)
        assert ("scroll up to the heading" in what(moves)) == up and all(right for _, right in moves) and writer.bold() == {39: PARTS[39]}


def test_it_goes_on_from_a_cell_of_a_table_to_a_paragraph():
    writer = SmallWriter(*PARTS)
    writer.headings = (0, 26)
    person = Person(writer, KNOWN, random.Random(1))
    person.now["chosen"]["from"] = person.now["chosen"]["to"] = ["Table1", "A3"]
    hurry(writer, person, person.reach({"paragraphs": [39, 39]}, "Bold"))
    assert person.now["chosen"]["words"] == PARTS[39]


def test_a_single_word_is_clicked_on_twice_about_half_of_the_time():
    done = [in_writer({"paragraphs": [2, 2], "words": "gloves"}, request="make gloves bold", seed=seed) for seed in range(30)]
    assert all(writer.bold() == {2: "gloves"} for writer, _ in done) and 8 < sum(what(moves)[0] == "select the word" for _, moves in done) < 22
    assert what(in_writer({"paragraphs": [4, 4], "words": "Glass goes into the green bags of room 214."})[1])[0] == "select the sentence"
    far = (*TEXT[:2], *[f"Line {n} is only here to fill the page." for n in range(40)], LONG)
    assert not any(isinstance(move.action, Scroll | Click) for seed in range(12) for move, _ in in_writer({"paragraphs": [42, 42], "words": "gloves"}, request="make gloves bold", seed=seed, text=far)[1][:4])


@pytest.mark.parametrize("at, keys, high", [([3, 3], ["home", "shift+end"], 8), ([2, 2], ["ctrl+up", "ctrl+shift+down"], 60), ([1, 3], ["ctrl+up"] + ["ctrl+shift+down"] * 3, 14)])
def test_whole_paragraphs_are_selected_with_keys_after_a_click_anywhere_into_them(at, keys, high):
    clicks = set()
    for seed in range(12):
        writer, moves = in_writer({"paragraphs": at}, seed=seed)
        assert isinstance(moves[0][0].action, Click) and [move.action.keys for move, _ in moves[1 : len(keys) + 1]] == keys and all(right for _, right in moves)
        assert writer.bold() == {n: TEXT[n] for n in range(at[0], at[1] + 1)}
        clicks.add(moves[0][0].action.point)
    assert len(clicks) > 8 and high / 3 < max(y for _, y in clicks) - min(y for _, y in clicks) < high


NARROW = [300, 200, 720, 920]


@pytest.mark.parametrize("words, request_, sides", [("bottle", "make bottle bold", []), ("bottle of water", "make bottle of water bold", []), ("bottle of water", "make the drink bold", [3, 3]), ("The tools are in the shed behind the old mill.", "", [3])])
def test_what_stands_behind_the_side_bar_is_neither_clicked_nor_read(words, request_, sides):
    for seed in range(12):
        writer, moves = in_writer({"paragraphs": [2, 2], "words": words}, request=request_, seed=seed, page=NARROW)
        assert [move.action.delta for move, _ in moves if isinstance(move.action, Scroll)] == sides and all(right for _, right in moves) and writer.bold() == {2: words}


@pytest.mark.parametrize("reach", ["reach_first_line", "reach_beginning"])
def test_if_no_letter_can_be_seen_it_says_so(monkeypatch, reach):
    monkeypatch.setattr(person_module, "visible", lambda box, page: False)
    person = Person(office := SmallWriter(*TEXT), KNOWN, random.Random(1))
    with pytest.raises(Stuck, match="no letter of the (line|paragraph) can be seen"):
        hurry(office, person, getattr(person, reach)(2))


def test_the_click_before_everything_is_selected_is_beside_the_side_bar():
    for seed in range(12):
        writer = SmallWriter(LONG, LONG)
        writer.page = [300, 200, 500, 920]
        first = next(Person(writer, KNOWN, random.Random(seed)).reach({"paragraphs": "all"}, "Bold"))
        assert first.what == "click into the text" and first.action.point[0] < person_module.grid(500, 0)[0]


def test_the_beginning_of_a_line_comes_back_after_the_window_has_gone_to_its_end():
    for seed in range(12):
        writer, moves = in_writer({"paragraphs": [2, 3]}, seed=seed, page=NARROW, left=15)
        assert [move.action.delta for move, _ in moves if isinstance(move.action, Scroll)] == [-3, -3] and all(right for _, right in moves) and writer.bold() == {2: LONG, 3: TEXT[3]}


def test_the_text_is_above_a_note_below_which_nothing_can_be_seen():
    writer = SmallWriter(*TEXT)
    writer.top = 40
    person = Person(writer, KNOWN, random.Random(1))
    person.now["chosen"]["from"] = None
    ticks = []
    hurry(writer, person, person.show({"paragraphs": [3, 3]}), seen=lambda move, look, right: ticks.append(getattr(move.action, "delta", 1)))
    assert min(ticks) > 0 and person.in_view({"paragraphs": [3, 3]})


def test_the_cursor_only_stands_in_a_paragraph_whose_lines_are_aligned_but_several_are_selected():
    for seed in range(12):
        writer = SmallWriter(*TEXT)
        person = Person(writer, KNOWN, random.Random(seed))
        hurry(writer, person, person.reach({"paragraphs": [2, 2]}, "CommonAlignRight"))
        assert writer.ends[0] == writer.ends[1] and writer.ends[0][0] == 2
        hurry(writer, person, person.reach({"paragraphs": [1, 4]}, "CommonAlignRight"))
        assert writer.ends == [[1, 0], [4, len(TEXT[4])]]


def test_a_click_into_a_paragraph_stays_away_from_its_beginning():
    writer = SmallWriter(*TEXT)
    writer.click({"at": [writer.box(2, 0)[0], writer.box(2, 0)[1] + 5], "button": "left"})
    writer.press("ctrl+up")
    assert writer.ends == [[1, 0], [1, 0]]
    for seed in range(40):
        writer, moves = in_writer({"paragraphs": [2, 3]}, seed=seed)
        assert all(right for _, right in moves) and writer.bold() == {2: LONG, 3: TEXT[3]}


def test_the_cursor_gets_in_front_of_a_paragraph_by_a_key():
    for seed in range(12):
        writer = SmallWriter(*TEXT)
        person = Person(writer, KNOWN, random.Random(seed))
        hurry(writer, person, person.reach({"paragraphs": [3, 3], "cursor": "start"}, "InsertPagebreak"))
        assert writer.ends == [[3, 0], [3, 0]] and isinstance(person.last, Press)


@pytest.mark.parametrize("n, keys", [(1, [["home", "shift+end", "end"]]), (2, [["ctrl+up", "ctrl+shift+down", "end"]]), (len(TEXT) - 1, [["ctrl+end"], ["home", "shift+end", "end"]])])
@pytest.mark.parametrize("planned", [[], ["beside"]])
def test_a_paragraph_is_selected_before_the_cursor_goes_to_its_end(n, keys, planned):
    lines = set()
    for seed in range(20):
        writer = SmallWriter(*TEXT)
        person, moves = Person(writer, KNOWN, random.Random(seed)), []
        person.planned = [*planned]
        hurry(writer, person, person.reach({"paragraphs": [n, n], "cursor": "end"}, "InsertPagebreak"), seen=lambda move, look, right: moves.append(move))
        assert writer.ends == [[n, len(TEXT[n])]] * 2 and (planned or [m.action.keys for m in moves if isinstance(m.action, Press)] in keys)
        lines |= {m.action.point[1] for m in moves if isinstance(m.action, Click)}
    assert len(lines) > 2 or n != 2


@pytest.mark.parametrize("n, words, slips", [
    (2, "bottle of water", {"drag across the words, but not to the right letters"}),
    (4, "green bags", {"close the search at the wrong place", "go on after the right place"}),
    (1, "green bags", {"go on after the right place"}),
    (4, "Glass goes into the green bags of room 214.", {"select a word in the wrong paragraph"}),
])
def test_a_wrong_selection_is_seen_and_made_again_before_the_command(n, words, slips):
    seen = set()
    for seed in range(12):
        writer, moves = in_writer({"paragraphs": [n, n], "words": words}, request=f"make {words} bold", seed=seed, planned=["beside"])
        wrong = [move.what for move, _ in moves if move.slip]
        assert len(wrong) == 1 and writer.bold() == {n: words} and writer.given == ["Bold"] and ("go back to the place before" in what(moves)) == (wrong == ["go on after the right place"])
        seen |= {*wrong}
    assert seen == slips


@pytest.mark.parametrize("at, ways", [([3, 3], {("go one paragraph down",), ("go to the beginning of the paragraph", "go one paragraph up")}), ([1, 2], {("go one paragraph down",), ("go to the beginning of the paragraph", "go one paragraph up"), ("go back over the last paragraph", "leave out the last paragraph")})])
def test_a_wrong_paragraph_is_seen_and_put_right_with_keys(at, ways):
    seen = set()
    for seed in range(30):
        writer, moves = in_writer({"paragraphs": at}, seed=seed, planned=["beside"])
        after = what(moves)[max(k for k, (move, _) in enumerate(moves) if move.slip) + 1 :]
        assert writer.bold() == {n: TEXT[n] for n in range(at[0], at[1] + 1)} and writer.given == ["Bold"] and all(right for move, right in moves)
        seen.add(tuple(after[: next((k for k, name in enumerate(after) if name.startswith("select down")), 2)]))
    assert seen == ways


def test_a_paragraph_that_goes_on_on_the_next_page_is_clicked_on_within_one_of_its_parts(monkeypatch):
    here, there = [[100, 700 + 18 * k, 110, 716 + 18 * k] for k in range(2)], [[100, 960 + 18 * k, 110, 976 + 18 * k] for k in range(3)]
    for seed in range(12):
        writer = SmallWriter(*TEXT)
        person = Person(writer, KNOWN, random.Random(seed))
        monkeypatch.setattr(person, "some_letters", lambda *_: dict(enumerate([*here, *there], 5)))
        move = next(person.reach_beginning(2))
        x, y = move.action.point
        assert 100 <= x * 1.92 <= 111 and 960 <= y * 1.08 <= 1012


def test_nobody_looks_for_a_sheet_by_the_name_that_it_had_before():
    person = Person(SmallOffice(), KNOWN, random.Random(1))
    assert not [*person.check_on({"name": "rename sheet", "at": {"sheet": "Old"}, "args": {"to": "One"}})]
    with pytest.raises(Stuck):
        [*person.check_on(step("Italic", {"sheet": "Old", "cells": "B2"}))]


def test_it_writes_over_what_stands_in_a_field():
    for planned, more in (((), {("select what stands in the field", 3)}), (("field",), set())):
        some = [work(SmallOffice(used=(3, 80)), task(step("Italic", {"cells": "B70"}), request="B 70"), seed, planned) for seed in range(50)]
        some = [move for moves in some if "go there" in what(moves) for move, _ in moves[: what(moves).index("go there")]]
        assert {(move.what, getattr(move.action, "count", 0)) for move in some} == {("click into the field", 1), ("write the new value", 0)} | more
    for seed in range(10):
        office = SmallOffice()
        office.height = ""
        moves = what(work(office, task(step("RowHeight", {"rows": [2, 5]}, RowHeight=1000)), seed))
        assert "select what stands in the field" not in moves and moves[moves.index("click into the field") + 1] == "write the new value"
        moves = work(SmallOffice(), task(step("RowHeight", {"rows": [2, 5]}, RowHeight=1000)), seed)
        assert what(moves)[what(moves).index("write the new value") - 1] == "select what stands in the field"
        assert all(move.action.point[0] * 1.92 < 830 for move, _ in moves if "field" in move.what and isinstance(move.action, Click))
        ready = what(work(SmallOffice(ready=True), task(step("RowHeight", {"rows": [2, 5]}, RowHeight=1000)), seed))
        assert ready[ready.index("write the new value") - 1].endswith("Height...")


class Begun:
    """A task in the small program, as ubuntu_tasks would look at it. What a cell without words looks like does not show in `look`, but it does in the file."""

    def __init__(self, office, row, folder, monkeypatch):
        self.desktop, self.office, self.row, self.home, self.words = office, office, row, folder / "home", []
        self.home.mkdir()
        (self.home / "Table.xlsx").write_text(self.copy())
        monkeypatch.setattr(helper, "Eyes", lambda desktop: desktop)
        monkeypatch.setattr(helper, "office", lambda: self)
        monkeypatch.setattr(helper, "untouched", lambda path: self.after(path, []))
        monkeypatch.setattr(helper, "otherwise", lambda steps: [steps])
        monkeypatch.setattr(helper, "inside", lambda desktop, command, copy: {"copies": {"Table.xlsx": {"file": b64encode(self.copy().encode()).decode()}}})

    def copy(self):
        return json.dumps([[[*cell], text] for cell, text in self.office.words.items()] + [[[*look], None] for look in self.office.looks])

    def after(self, path, steps):
        known = {tuple(name): text for name, text in json.loads(path.read_text())}
        for one in steps:
            a, b, c, d = person_module.corners(one["at"])
            for cell in ((one["at"]["sheet"], column, row) for column in range(a, c + 1) for row in range(b, d + 1)):
                known |= {(*cell, one["command"]): None} if "command" in one else {cell: one["args"]["value"]}
        name = lambda sheet, column, row, *look: ".".join((f"sheet {sheet}", f"{person_module.letter(column)}{row + 1}", *look))
        return {name(*key): text or True for key, text in known.items() if key[:3] in known}

    def look(self):
        now = self.home / "now"
        now.write_text(self.copy())
        both = differences(self.after(self.home / "Table.xlsx", []), self.after(now, []))
        return {"changed": {f"Table.xlsx: {name}": change for name, change in both.items()}}

    def trail(self):
        return {"open": {"Table.xlsx": {"undo": [title for title, _ in self.office.undo]}}}


def value(cell, text):
    return {"at": {"sheet": "One", "cells": cell}, "name": "value", "args": {"value": text}}


def go_on(begun, *mistakes, seed=1):
    """Does something else first, step by step or with a function, and lets the helper do the rest. Gives back what it said, why, and its moves."""
    office, acted, moves = begun.office, [], []
    for mistake in mistakes:
        if callable(mistake):
            mistake(office)
        else:
            person = Person(office, KNOWN, random.Random(seed))
            hurry(office, person, person.task(task(mistake)), seen=lambda move, look, right: acted.append(move.action))
    with Helper(begun, seed, KNOWN) as own:
        while not isinstance(action := own.next(acted), Status):
            moves.append(own.move.what)
            acted.append(action)
            for command in to_commands(action, person_module.SIZE):
                office.act(command)
    return action.value, own.problem, moves


ITALIC, STRUCK = step("Italic", {"cells": "B2"}), step("Strikeout", {"cells": "C3:C4"})


@pytest.fixture
def begin(tmp_path, monkeypatch):
    monkeypatch.setattr(helper, "settle", lambda eyes, until, limit=0: eyes.look())
    monkeypatch.setattr(SmallOffice, "__exit__", lambda *_: None, raising=False)
    return lambda *steps, **more: Begun(SmallOffice(**more), task(*steps), tmp_path, monkeypatch)


def test_the_helper_keeps_what_is_right_in_any_order_and_does_the_rest(begin):
    begun = begin(ITALIC, STRUCK)
    said, _, moves = go_on(begun, STRUCK)
    assert said == "finish" and marked(begun.office, "Italic") == {"B2"} and marked(begun.office, "Strikeout") == {"C3", "C4"} and "take it back" not in moves
    assert go_on(begun) == ("finish", "", [])


def test_the_helper_takes_back_what_nobody_has_asked_for(begin):
    begun = begin(ITALIC)
    said, _, moves = go_on(begun, step("Italic", {"cells": "B3"}))
    assert said == "finish" and moves[0] == "take it back" and marked(begun.office, "Italic") == {"B2"}


def test_the_helper_first_goes_to_what_is_wrong_if_it_cannot_be_seen(begin):
    begun = begin(ITALIC, used=(3, 80))
    said, _, moves = go_on(begun, step("Italic", {"cells": "B70"}), lambda office: setattr(office, "top", 0))
    assert said == "finish" and moves.index("scroll to the row") < moves.index("take it back")


def open_window(office):
    office.window = "Format Cells"


def write_somewhere(office):
    office.typed = "12"


@pytest.mark.parametrize("mistake, first", [(open_window, "close the dialog"), (write_somewhere, "stop writing or drawing"), (lambda office: office.menus.append(("Format",)), "close the menu")])
def test_the_helper_leaves_what_is_open_and_confirms_nothing(begin, mistake, first):
    begun = begin(ITALIC)
    office = begun.office
    office.look = lambda look=office.look: look() | {"busy": bool(office.typed)}
    said, _, moves = go_on(begun, mistake)
    assert said == "finish" and moves[0] == first and office.given == ["Italic"] and len(office.undo) == 1


def test_the_helper_takes_back_the_look_of_an_empty_cell_before_it_writes_there(begin):
    begun = begin(value("E2", "7"))
    said, _, moves = go_on(begun, step("Italic", {"cells": "E2"}))
    assert said == "finish" and moves[0] == "take it back" and not begun.office.looks and begun.office.words["One", 4, 1] == "7"


def test_the_helper_gives_up_when_it_would_take_back_too_much(begin):
    begun = begin(ITALIC, STRUCK, step("WrapText", {"cells": "A1"}))
    said, why, moves = go_on(begun, step("Italic", {"cells": "D9"}), ITALIC, STRUCK)
    assert said == "impossible" and "too much of what is right" in why


def test_the_helper_gives_up_after_six_steps_back(begin):
    begun = begin(ITALIC)
    said, why, moves = go_on(begun, *(step("Italic", {"cells": f"D{row}"}) for row in range(2, 9)))
    assert (said, moves.count("take it back")) == ("impossible", 6) and "too much is different" in why


def test_the_helper_knows_where_something_is_from_its_name():
    assert place_of("sheet My tab.C4.CharWeight") == {"sheet": "My tab", "cells": "C4"} and place_of("sheet One.12.Height") == {"sheet": "One", "rows": [12, 12]}
    assert place_of("text.7.portions") == {"paragraphs": [7, 7]} and place_of("slide 2.shape 1.line 0.ParaAdjust") == {"slide": 2} and place_of("page Standard.Width") is None


@pytest.fixture
def codec():
    return Codec(ByteTokenizer(), Settings(max_output=400, max_speech=100))


@pytest.fixture(autouse=True)
def on_time(monkeypatch):
    for name, value in {"DELAY": (0, 0), "LATE_AT_FIRST": 0, "LATE_LATER": 0, "WAITS": {2: 1}, "QUIET_UNITS": (2, 2)}.items():
        monkeypatch.setattr(pace, name, value)


def perform(office, codec, moves, units, quiet_since=0.5, seed=1, slow=0, row=None, **more):
    """What is done in each unit, and what is noted about it. The result comes one unit after an action, and the screen `slow` units later. The user says one word in each unit, up to its end."""
    session = SimpleNamespace(desktop=office, voice=SimpleNamespace(zero=0), user=SimpleNamespace(quiet_since=quiet_since, words=int))
    person = somebody(row or {}, office, KNOWN, random.Random(seed))
    hand = pace.Pace(session, codec, random.Random(seed), person, moves or (lambda who: who.task(row)), (0, 0), first=(row or {}).get("first", ()), **more)
    hand.start()
    wrote, shown, waiting = [], None, []

    def send(action):
        waiting.append((len(wrote) + slow, action))
        return True

    for unit in range(units):
        for due, action in [w for w in waiting if w[0] < unit]:
            waiting.remove((due, action))
            for command in to_commands(action, person_module.SIZE):
                office.act(command)
        pixels = office.screen().pixels
        new = shown is None or (pixels != shown).any()
        wrote.append(hand.step(None, Image.fromarray(pixels) if new else None, Result("succeeded") if wrote and wrote[-1] else None, send).reply.action)
        shown = pixels
    return wrote, hand


def italic(person):
    yield from person.task(task(ITALIC))


@pytest.mark.parametrize("quiet_since, first", [(2.3, 2), (2.84, 2), (2.9, 3)])
def test_the_first_action_goes_out_when_the_request_is_over_and_the_last_word_right_after_the_change(codec, quiet_since, first):
    office = SmallOffice()
    wrote, hand = perform(office, codec, italic, 9, quiet_since)
    done = [action for action in wrote if action]
    assert wrote[:first] == [None] * first and wrote[first : first + len(done)] == done and done[-1] == Status("finish") and len(done) == 3 and not hand.missed


@pytest.mark.parametrize("first, early", [([(3, ["Two"], 0)], {3: "go to the tab"}), ([(3, [], 1)], {3: "go to the tab", 4: "click on the cell", 5: "Italic"}), ([(3, ["Two"], 0), (9, ["Two"], 1)], {3: "go to the tab", 9: "click on the cell", 10: "Italic"}), ([(3, [], 0)], {})])
def test_what_somebody_has_asked_for_is_done_while_they_still_speak(codec, monkeypatch, first, early):
    monkeypatch.setattr(pace, "LATE_AT_FIRST", 1)
    office, two = SmallOffice(), [step("Italic", {"sheet": "Two", "cells": "B2"}), step("Bold", {"sheet": "Two", "cells": "D4"})]
    office.words |= {("Two", column, row): "x" for column in range(5) for row in range(9)}
    wrote, hand = perform(office, codec, None, 40, quiet_since=20.5, row=task(*two, first=[{"words": words, "asks": asks, "steps": steps} for words, asks, steps in first]))
    assert {n: hand.notes[n]["what"].rpartition(" > ")[2] for n, action in enumerate(wrote) if action and n < 20} == early
    assert marked(office, "Italic") == {"B2"} and marked(office, "Bold") == {"D4"} and not any(note.get("late") for n, note in hand.notes.items() if n < 20)


@pytest.mark.parametrize("second, steps", [("Bold", [1, 2]), (".uno:DeleteRows", [1, 1]), ("SortAscending", [1, 1]), ("MergeCells", [1, 1])])
def test_what_is_hard_to_take_back_waits_for_the_whole_request(second, steps):
    row = task(step("Italic", {"sheet": "Two", "cells": "B2"}), step(second, {"sheet": "Two", "cells": "D4"}), first=[{"words": 3, "asks": ["Two"], "steps": 1}, {"words": 9, "asks": ["Two"], "steps": 2}])
    assert [part["steps"] for part in pace.at_once(row)] == steps and pace.at_once(task(step(second, {}))) == []
    alone = task(step("DeleteRows", {"sheet": "Two", "cells": "D4"}), first=[{"words": 3, "asks": ["Two"], "steps": 1}, {"words": 9, "asks": [], "steps": 1}])
    assert pace.at_once(alone) == [{"words": 3, "asks": ["Two"], "steps": 0}]


def test_when_it_is_late_without_a_reason_nobody_learns_these_seconds(codec, monkeypatch):
    monkeypatch.setattr(pace, "LATE_AT_FIRST", 1)
    wrote, hand = perform(SmallOffice(), codec, italic, 9)
    late = next(n for n, action in enumerate(wrote) if action)
    assert 1 <= late <= 3 and all(hand.notes[n] == {"late": True, "learn": False} for n in range(late))


@pytest.mark.parametrize("front", [True, False])
def test_when_the_user_turns_the_wheel_the_pointer_is_above_the_document_and_not_above_a_field(codec, monkeypatch, front):
    office, sent = SmallOffice(), []
    act, look = office.act, office.look
    left, top, right, bottom = office.place()["grid"]
    monkeypatch.setattr(office, "act", lambda command: (sent.append(command), act(command)))
    wrote, hand = perform(office, codec, italic, 5, after=3)
    monkeypatch.setattr(office, "look", lambda **more: look(**more) | {"front": front})
    count = len(sent)
    hand.over, hand.unit = True, hand.ended + 2
    hand.step(None, None, None, None)
    *moved, turned = sent[count:]
    assert turned["type"] == "computer.scroll" and [c["type"] for c in moved] == ["computer.move"] * front
    assert all(left < c["x"]["absolute"] < right and top < c["y"]["absolute"] < bottom for c in moved)


def test_it_waits_for_what_the_last_action_was_for_if_that_can_take_long(codec):
    def slowly(person):
        yield from person.click([80, 66, 150, 86], "open the menu Edit", lambda s: s["menus"], patience=5)
        yield from person.press("escape", "close the menu", lambda s: not s["menus"])

    wrote, hand = perform(SmallOffice(), codec, slowly, 9, slow=3)
    assert [n for n, action in enumerate(wrote) if action][:2] == [0, 4] and "open the menu Edit" not in hand.missed


def test_if_nothing_changes_it_goes_on_after_a_moment_and_nobody_learns_the_click(codec):
    def nowhere(person):
        yield from person.click([1500, 900, 1540, 940], "click where nothing is")
        yield from person.press("ctrl+b", "make it bold", lambda s: s["undo"] != [0])

    wrote, hand = perform(SmallOffice(), codec, nowhere, 9)
    assert [n for n, action in enumerate(wrote) if action][:2] == [0, 3] and hand.missed == []
    assert hand.notes[0].items() >= {"what": "click where nothing is", "idle": True, "learn": False}.items() and hand.notes[0]["box"] == pace.on_grid([1500, 900, 1540, 940])


def test_a_click_can_wait_until_something_is_drawn_at_its_place():
    picture = np.zeros((1080, 1920, 3), np.uint8)
    assert pace.empty(picture, (500, 500))
    picture[545, 990] = 255
    assert not pace.empty(picture, (500, 500)) and pace.empty(picture, (100, 500))


class Writing(SmallOffice):
    """Every picture has an empty line. Its cursor can be seen from the sixth picture after the key for a new line on."""

    pictures = 0

    def screen(self):
        pixels = super().screen().pixels.repeat(4, 0).repeat(4, 1)
        pixels[800:820, 900:1100] = 255
        self.pictures += any(command.get("key") == "enter" for command in self.commands)
        if self.pictures > 5:
            pixels[800:818, 1003] = 0
        return SimpleNamespace(pixels=pixels)


def test_in_an_empty_line_it_goes_on_when_the_cursor_can_be_seen_and_nobody_learns_the_wait(codec, monkeypatch):
    monkeypatch.setattr(pace, "WAITS", {0: 1})

    def write(person):
        yield from person.do(Press("enter"), "start a new line", caret=lambda: [1002, 800, 1002, 818])
        yield from person.press("ctrl+b", "make it bold", lambda s: s["undo"] != [0])

    wrote, hand = perform(Writing(), codec, write, 9)
    first, second = [n for n, action in enumerate(wrote) if action][:2]
    assert second == first + 4 and all(hand.notes[n] == {"late": True, "learn": False} for n in range(first + 1, second)) and not hand.missed


class Thin(SmallWriter):
    """All that can be seen of the text is its cursor, a thin line."""

    def screen(self):
        pixels = np.full((1080, 1920, 3), 255, np.uint8)
        left, top, _, bottom = self.box(*self.ends[1])
        pixels[top:bottom, left] = 0
        return SimpleNamespace(pixels=pixels)


def test_when_only_the_cursor_has_moved_it_goes_on_at_once(codec, monkeypatch):
    monkeypatch.setattr(pace, "WAITS", {3: 1})
    monkeypatch.setattr(pace, "LATE_LATER", 0)

    def down(person):
        for n in (1, 2, 3):
            yield from person.press("ctrl+down", "go to the next paragraph", lambda s, n=n: s["chosen"]["from"] == [n, 0])

    wrote, _ = perform(Thin(*TEXT), codec, down, 9)
    first, second, third = [n for n, action in enumerate(wrote) if isinstance(action, Press)]
    assert (second, third) == (first + 1, first + 2)


def test_a_name_is_read_when_a_black_label_with_white_letters_has_come_up_below_the_pointer():
    bare = np.full((1080, 1920, 3), 250, np.uint8)
    label, dark = bare.copy(), bare.copy()
    label[560:604, 930:990] = dark[560:604, 930:990] = 20
    label[575:590, 940:980:4] = 255
    point = grid(960, 540)
    assert pace.named(bare, label, point) and not pace.named(label, label, point) and not pace.named(bare, dark, point) and not pace.named(bare, bare, point) and not pace.named(bare, label, grid(700, 540))
    assert pace.named(bare, np.roll(label, -60, axis=1), point) and pace.named(np.roll(label, 20, axis=1), label, point)


class Naming(SmallOffice):
    """The name of what is under the pointer comes with the fourth picture after a move."""

    pictures = 0

    def screen(self):
        pixels = super().screen().pixels.repeat(4, 0).repeat(4, 1)
        self.pictures += self.pointer != (0, 0)
        if self.pictures > 3:
            x, y = self.pointer
            pixels[y + 20 : y + 64, x - 30 : x + 30] = 20
            pixels[y + 35 : y + 50, x - 20 : x + 20 : 4] = 255
        return SimpleNamespace(pixels=pixels)


def test_a_picture_in_a_text_gets_a_line_of_its_own_and_what_comes_after_it_is_counted_from_there():
    picture = lambda at, **more: {"at": at, "name": "picture", "args": {"path": "a.png"} | more}
    bold = lambda n: {"at": {"paragraphs": [n, n]}, "command": "Bold", "args": {}}
    text, slide = {"paragraphs": [2, 2]}, {"slide": 2}
    assert steps_in({"file": "a.docx", "ways": [[picture(text), bold(5)], [picture(text, below=True), bold(6)]]}) == [("a.docx", picture(text, below=True)), ("a.docx", bold(6))]
    assert steps_in({"file": "a.docx", "ways": [[bold(5)], [bold(6)]]}) == [("a.docx", bold(5))]
    assert steps_in({"file": "a.pptx", "ways": [[picture(slide)], [picture(slide, below=True)]]}) == [("a.pptx", picture(slide))]


def test_letters_are_only_where_the_picture_shows_them():
    page = Image.new("RGB", (1920, 1080), "white")
    ImageDraw.Draw(page).text((300, 200), "Software Updates and Fixes", fill="black", font=ImageFont.load_default(40))
    eyes = Eyes.__new__(Eyes)
    eyes.desktop = SimpleNamespace(screen=lambda: SimpleNamespace(pixels=np.asarray(page)))
    assert eyes.written([300, 200, 780, 245]) and not eyes.written([300, 250, 780, 295]) and not eyes.written([20, 200, 200, 245])


def test_selected_text_and_the_entry_under_the_pointer_can_be_seen():
    page = Image.new("RGB", (1920, 1080), "white")
    draw = ImageDraw.Draw(page)
    draw.rectangle([300, 200, 500, 224], outline=FRAME, width=2)
    draw.rectangle([310, 305, 360, 320], fill=FRAME)
    draw.text((310, 410), "HILL 11", fill="black", font=ImageFont.load_default(14))
    draw.rectangle([400, 405, 440, 422], fill=WRITING)
    draw.rectangle([600, 225, 900, 249], fill=(228, 228, 228))
    eyes = Eyes.__new__(Eyes)
    eyes.desktop = SimpleNamespace(screen=lambda: SimpleNamespace(pixels=np.asarray(page)))
    assert eyes.marked([300, 300, 500, 324]) and not eyes.marked([300, 200, 500, 224]) and not eyes.marked([300, 300, 500, 324], WRITING)
    assert eyes.marked([300, 402, 600, 424], WRITING) and not eyes.marked([300, 402, 390, 424], WRITING)
    assert eyes.raised([600, 225, 900, 250], [600, 200, 900, 225]) and not eyes.raised([600, 250, 900, 275], [600, 200, 900, 225])


def test_it_waits_for_the_name_of_what_is_under_the_pointer(codec, monkeypatch):
    def rest(person):
        yield from person.do(Hover(grid(960, 540)), "rest on it", named=True)
        yield from person.press("ctrl+b", "make it bold", lambda s: s["undo"] != [0])

    wrote, hand = perform(Naming(), codec, rest, 9)
    assert [n for n, action in enumerate(wrote) if action][:2] == [0, 3] and not hand.missed and not any(note.get("late") for note in hand.notes.values())
    monkeypatch.setattr(pace, "LABEL_LIGHT", 255)
    assert perform(Naming(), codec, rest, 12)[1].missed == ["rest on it"]


def test_after_tries_in_vain_there_are_quiet_seconds_that_nobody_learns(codec):
    office = SmallOffice()
    wrote, hand = perform(office, codec, lambda person: person.task(task(ITALIC, begins="selected", dead={"how": "tab", "times": 2}, dead_at=0)), 14)
    first, second = [n for n, note in hand.notes.items() if note.get("slip") == "dead"]
    assert wrote[first] == wrote[second] and all(hand.notes[n] == {"quiet": True, "learn": False} for n in (second + 1, second + 2)) and marked(office, "Italic") == {"B2"} and wrote[-1] is None


def test_what_the_program_cannot_do_ends_the_recording(codec):
    wrote, hand = perform(SmallOffice(), codec, lambda person: person.command("Nothing"), 3)
    assert wrote[0] == Status("impossible") and "no way to .uno:Nothing" in hand.problem


FIRST, SECOND, OTHER = step("Italic", {"cells": "B2"}), step("Bold", {"cells": "D4"}), step("WrapText", {"cells": "C6"})
LATER = [
    ("drop", [SECOND], {"Bold": {"D4"}}, "no not the italics after all"), ("cancel", [], {}, "stop that and leave it as it was"), ("switch", [OTHER, SECOND], {"Bold": {"D4"}, "WrapText": {"C6"}}, "forget the italics wrap C 6 instead"),
    ("correct", [step("Italic", {"cells": "B3"}), SECOND], {"Italic": {"B3"}, "Bold": {"D4"}}, "wait B 3 is what I meant"), ("add", [FIRST, SECOND, OTHER], {"Italic": {"B2"}, "Bold": {"D4"}, "WrapText": {"C6"}}, "and please wrap the text in C 6 as well"),
    ("nothing", [FIRST, SECOND], {"Italic": {"B2"}, "Bold": {"D4"}}, "the kettle is boiling over again"),
]


def both(line, steps=(FIRST, SECOND)):
    """Somebody wants two things, and later says something more."""
    return task(*steps, request="make B 2 italic and D 4 bold", lines=[line])


def talked(codec, monkeypatch, row, seed, units=40):
    """What is done in each unit while the user says one thing after the other, on a clock that only goes on between units."""
    office, now = SmallOffice(), SimpleNamespace(t=0.0)
    monkeypatch.setattr(pace, "time", SimpleNamespace(monotonic=lambda: now.t, sleep=lambda seconds: None))
    said = [row["request"], *(line["text"] for line in row["lines"])]
    words = {text: tuple({"t": 0.3 * n, "end": 0.3 * n + 0.2, "text": word} for n, word in enumerate(text.split())) for text in said}
    user = User(None, office, None, {text: Clip(np.zeros(0, np.float32), some) for text, some in words.items()}, None, threading.Event())

    def say_it(number, start):
        some = words[said[number]]
        user._times.append((start + some[0]["t"], start + some[-1]["end"]))
        user._ends = [start + word["end"] for word in some]

    say_it(0, 0.0)
    user.quiet_since = user._ends[-1]
    office.annotate = lambda next_line: say_it(*next_line)
    session = SimpleNamespace(desktop=office, voice=SimpleNamespace(zero=0.0), user=user, over=threading.Event(), task=SimpleNamespace(utterance=row["request"]))
    kind, moves, more = (pace.Series, lambda person: person.point(row["points"][0]), {"points": row["points"]}) if "points" in row else (pace.Pace, lambda person: person.talk(row), {})
    hand = kind(session, codec, random.Random(seed), Person(office, KNOWN, random.Random(seed)), moves, (0, 0), lines=said_later(row, random.Random(seed)), **more)
    hand.start()
    wrote, shown = [], None

    def send(action):
        for command in to_commands(action, person_module.SIZE):
            office.act(command)
        return True

    while len(wrote) < units and not session.over.is_set():
        now.t = len(wrote) + 0.9
        pixels = office.screen().pixels
        wrote.append(hand.step(None, Image.fromarray(pixels) if shown is None or (pixels != shown).any() else None, Result("succeeded") if wrote and wrote[-1] else None, send).reply.action)
        shown = pixels
    return office, wrote, hand, user


def test_another_value_is_written_over_the_first_one_without_taking_that_back(codec, monkeypatch):
    for seed in range(4):
        line = {"kind": "correct", "text": "wait make that twelve", "when": {"done": 1, "into": False}, "undo": [], "over": [0], "changes": task(value("B2", "twelve"), SECOND)["changes"], "goal": {"file": "Table.xlsx", "ways": [[value("B2", "twelve"), SECOND]]}}
        office, _, hand, _ = talked(codec, monkeypatch, both(line, (value("B2", "ten"), SECOND)), seed)
        assert office.words["One", 1, 1] == "twelve" and marked(office, "Bold") == {"D4"} and "Undo" not in office.given and not hand.problem and not hand.missed
        # Both values belong to the same wish, so both are gone if it is dropped.
        line |= {"changes": line["changes"][:1], "goal": {"file": "Table.xlsx", "ways": [[value("B2", "twelve")]]}}
        drop = {"kind": "cancel", "text": "no leave that cell as it was", "when": {"done": 1, "into": False}, "undo": [0], "changes": [], "goal": {"file": "Table.xlsx", "ways": [[]]}}
        office, _, hand, _ = talked(codec, monkeypatch, both(line, (value("B2", "ten"),)) | {"lines": [line, drop]}, seed, 60)
        assert office.words["One", 1, 1] == "B2" and office.given.count("Undo") == 2 and not hand.problem and not hand.missed


def test_what_is_going_on_is_finished_before_an_earlier_value_is_written_over(codec, monkeypatch):
    crossed, late = step("Strikeout", {"cells": "D4"}), "the first one has to be twelve as ten was the number of last week and that is no longer what we need"
    twice = 0
    for seed in range(6):
        for text, when, over in (("wait make that first one twelve", {"done": 1, "into": True}, [0]), (late, {"done": 0, "into": True}, [])):
            line = {"kind": "correct", "text": text, "when": when, "undo": [], "over": over, "changes": task(value("B2", "twelve"), crossed)["changes"], "goal": {"file": "Table.xlsx", "ways": [[value("B2", "twelve"), crossed]]}}
            office, _, hand, _ = talked(codec, monkeypatch, both(line, (value("B2", "ten"), crossed)), seed, 60)
            whats = [note["what"] for note in hand.notes.values() if "what" in note]
            assert office.words["One", 1, 1] == "twelve" and marked(office, "Strikeout") == {"D4"} and "Undo" not in office.given and not hand.problem and not hand.missed
            assert "close the menu" not in whats
            twice += whats.count("take it") == 2
    assert twice


def called(name):
    return {"at": {"sheet": "One"}, "name": "rename sheet", "args": {"to": name}}


def test_a_tab_gets_another_name_once_more_and_is_found_under_it(codec, monkeypatch):
    for seed in range(4):
        for when, over in (({"done": 1, "into": False}, [0]), ({"done": 0, "into": True}, [])):
            line = {"kind": "correct", "text": "wait call it stock", "when": when, "undo": [], "over": over, "changes": task(called("Stock"), SECOND)["changes"], "goal": {"file": "Table.xlsx", "ways": [[called("Stock"), SECOND]]}}
            office, _, hand, _ = talked(codec, monkeypatch, both(line, (called("Goods"), SECOND)), seed)
            assert office.tabs == ("Stock", "Two") and marked(office, "Bold") == {"D4"} and "Undo" not in office.given and not hand.problem and not hand.missed
        # A tab that has got its old name back is looked for under that one.
        other = {"kind": "switch", "text": "no leave the name and make D 4 bold", "when": {"done": 1, "into": False}, "undo": [0], "changes": task(SECOND)["changes"], "goal": {"file": "Table.xlsx", "ways": [[SECOND]]}}
        office, _, hand, _ = talked(codec, monkeypatch, both(other, (called("Goods"),)), seed)
        assert office.tabs == ("One", "Two") and marked(office, "Bold") == {"D4"} and office.given.count("Undo") == 1 and not hand.problem and not hand.missed


GOLD, TEAL = (step("BackgroundColor", {"cells": "B2"}, BackgroundColor=color) for color in (0xFFBF00, 0x158466))
LOW, HIGH = (step("RowHeight", {"rows": [2, 2]}, RowHeight=height) for height in (1000, 2000))


@pytest.mark.parametrize("first, second, holds", [(GOLD, TEAL, lambda office: office.looks["One", 1, 1, "BackgroundColor"] == "Teal"), (LOW, HIGH, lambda office: office.height == "2 cm")])
def test_another_value_goes_into_what_is_still_open_for_the_first_one(codec, monkeypatch, first, second, holds):
    monkeypatch.setattr(pace, "named", lambda *_: True)
    opened = Counter()
    for seed in range(8):
        line = {"kind": "correct", "text": "wait make that the other one", "when": {"done": 0, "into": True}, "undo": [], "changes": task(second)["changes"], "goal": {"file": "Table.xlsx", "ways": [[second]]}}
        office, _, hand, _ = talked(codec, monkeypatch, task(first, request="change B 2", lines=[line]), seed)
        whats = [note["what"] for note in hand.notes.values() if "what" in note]
        assert holds(office) and "Undo" not in office.given and not hand.problem and not hand.missed and not {"close the list", "close the dialog", *(["close the menu"] if first is LOW else [])} & {*whats}
        opened[sum(what.startswith(("open the colors", "menu: Format > Rows")) for what in whats)] += 1
    assert opened[1] and max(opened) <= 2


def test_what_is_still_selected_gets_another_value_right_away(codec, monkeypatch):
    left, back = [], Person.back
    monkeypatch.setattr(Person, "back", lambda person: left.append(person) or back(person))
    monkeypatch.setattr(pace, "named", lambda *_: True)
    for seed in range(4):
        line = {"kind": "correct", "text": "make that the other one", "when": {"done": 1, "into": False}, "undo": [], "over": [0], "changes": task(TEAL)["changes"], "goal": {"file": "Table.xlsx", "ways": [[TEAL]]}}
        office, _, hand, _ = talked(codec, monkeypatch, task(GOLD, request="change B 2", lines=[line]), seed)
        assert office.looks["One", 1, 1, "BackgroundColor"] == "Teal" and not left and "Undo" not in office.given and not hand.problem and not hand.missed


@pytest.mark.parametrize("back", [step("Italic", {"cells": "B2"}, Italic=False), step("Italic", {"cells": "B2"})])
def test_what_was_done_before_something_that_stays_is_undone_by_hand(codec, monkeypatch, back):
    plain = [{"function": "Italic", "file": "Table.xlsx", "place": {}, "steps": [back]}]
    for seed in range(4):
        line = {"kind": "drop", "text": "no not the italics after all", "when": {"done": 2, "into": False}, "undo": [0], "back": plain, "changes": task(SECOND)["changes"], "goal": {"file": "Table.xlsx", "ways": [[SECOND]]}}
        office, _, hand, _ = talked(codec, monkeypatch, both(line), seed)
        assert marked(office, "Italic") == set() and marked(office, "Bold") == {"D4"} and "Undo" not in office.given and not hand.problem and not hand.missed
        # With the bold letters, the italics would come back too.
        drop = {"kind": "cancel", "text": "stop that and leave it as it was", "when": {"done": 1, "into": False}, "undo": [0], "changes": [], "goal": {"file": "Table.xlsx", "ways": [[]]}}
        assert "taken back too" in talked(codec, monkeypatch, both(line) | {"lines": [line, drop]}, seed, 60)[2].problem


@pytest.mark.parametrize("kind, wanted, looks, text", LATER)
@pytest.mark.parametrize("when", [{"done": 0, "into": True}, {"done": 1, "into": False}, {"done": 2, "into": False}])
def test_somebody_who_says_more_gets_what_they_want_in_the_end(codec, monkeypatch, kind, wanted, looks, text, when):
    working, steps = 0, (FIRST, SECOND) if when["done"] < 2 else (SECOND, FIRST)
    for seed in range(4):
        line = {"kind": kind, "text": text, "when": when, "changes": [], "goal": {"file": "Table.xlsx", "ways": [wanted]}}
        office, wrote, hand, user = talked(codec, monkeypatch, both(line, steps), seed)
        assert {name: marked(office, name) for name in ("Italic", "Bold", "WrapText") if marked(office, name)} == looks and not hand.problem and not hand.missed
        begin, end = user._times[1]
        busy = [n for n, action in enumerate(wrote) if action and int(begin) <= n < int(end)]
        if kind in ("add", "nothing"):
            working += bool(busy)
        else:
            clear = user._ends[pace.turning(kind, text.split(), "make B 2 italic and D 4 bold".split()) - 1]
            assert not [n for n in busy if n >= int(clear + 0.2)] and wrote[int(end + 0.1)]
        assert [action for action in wrote if action][-1] == Status("finish")
    assert working or kind not in ("add", "nothing") or when["done"] == 2


def test_it_gives_up_if_something_that_stays_would_be_taken_back_too(codec, monkeypatch):
    kind, wanted, _, text = LATER[0]
    office, _, hand, _ = talked(codec, monkeypatch, both({"kind": kind, "text": text, "when": {"done": 2, "into": False}, "changes": [], "goal": {"file": "Table.xlsx", "ways": [wanted]}}), 1)
    assert "would be taken back too" in hand.problem and marked(office, "Bold") == {"D4"} and "Undo" not in office.given


def test_a_remark_after_the_end_of_the_work_ends_the_recording_without_another_word(codec, monkeypatch):
    line = {"kind": "nothing", "text": "that looks good", "when": {"done": 2, "into": False}, "changes": [], "goal": {"file": "Table.xlsx", "ways": [[FIRST, SECOND]]}}
    for seed in range(4):
        _, wrote, hand, user = talked(codec, monkeypatch, both(line), seed)
        assert wrote.count(Status("finish")) == 1 and hand.session.over.is_set() and len(wrote) <= user._times[1][1] + 6


def test_a_number_from_another_file_is_read_there_first_when_somebody_may_say_more(monkeypatch):
    office, went = SmallOffice(), []
    monkeypatch.setattr(Person, "front", lambda person, file: iter(went.append(file) or ()))
    monkeypatch.setattr(Person, "look_up", lambda person, value, says: iter(went.append(value["line"]) or ()))
    row = task(step("Bold", {"cells": "D4"}), {"at": {"sheet": "One", "cells": "B2"}, "name": "value", "args": {"value": "7"}})
    row["changes"][1] |= {"function": "look up", "value": {"value": "7", "line": 3, "path": "News.docx"}, "place": {"at": [{"sheet": "One", "cells": "B2"}], "says": "cell B2, column “B1” of the row “A2”", "holds": ""}}
    person = Person(office, KNOWN, random.Random(1))
    hurry(office, person, person.talk(row))
    assert went[:4] == ["Table.xlsx", "News.docx", 3, "Table.xlsx"] and office.words["One", 1, 1] == "7" and marked(office, "Bold") == {"D4"}


def test_what_somebody_asks_for_first_comes_before_a_number_from_another_file(codec, monkeypatch):
    monkeypatch.setattr(pace, "LATE_AT_FIRST", 1)
    monkeypatch.setattr(Person, "to_window", lambda person, file: person.press("f5", "go to the news") if file == "News.docx" else iter(()))
    monkeypatch.setattr(Person, "look_up", lambda person, value, says: iter(()))
    monkeypatch.setattr(Person, "readable", lambda person, wanted: True)
    office = SmallOffice()
    office.window, office.words = "Row Height", office.words | {("Two", column, row): "x" for column in range(5) for row in range(9)}
    row = task({"at": {"sheet": "Two", "cells": "B2"}, "name": "value", "args": {"value": "7"}}, first=[{"words": 3, "asks": ["close"], "steps": 0}, {"words": 7, "asks": ["close", "Table.xlsx", "Two"], "steps": 0}])
    row["changes"][0] |= {"function": "look up", "value": {"value": "7", "line": 3, "path": "News.docx"}, "place": {"at": [{"sheet": "Two", "cells": "B2"}], "says": "cell B2, column “B1” of the row “A2”", "holds": ""}}
    wrote, hand = perform(office, codec, None, 40, quiet_since=20.5, row=row)
    did = {n: hand.notes[n]["what"] for n, action in enumerate(wrote) if action and action != Status("finish")}
    assert [*did.values()][:3] == ["close the dialog", "go to the tab", "go to the news"] and [*did][:2] == [3, 7] and [*did][2] >= 20 and office.words["Two", 1, 1] == "7"


def test_every_number_from_another_file_is_looked_up_only_once(monkeypatch):
    office, went = SmallOffice(), []
    monkeypatch.setattr(Person, "front", lambda person, file: iter(()))
    monkeypatch.setattr(Person, "readable", lambda person, wanted: True)
    monkeypatch.setattr(Person, "look_up", lambda person, value, says: iter(went.append(value["line"]) or ()))
    row = task(*({"at": {"sheet": "One", "cells": cell}, "name": "value", "args": {"value": "7"}} for cell in ("B2", "B4")), step("Bold", {"cells": "B4"}))
    for change, cell, line in zip(row["changes"], ("B2", "B4", "B4"), (3, 5, 5)):
        change["value"], change["place"] = {"value": "7", "line": line, "path": "News.docx"}, {"at": [{"sheet": "One", "cells": cell}], "says": f"cell {cell}, column “B1” of the row “A{cell[1]}”", "holds": ""}
    for change in row["changes"][:2]:
        change["function"] = "look up"
    row["changes"][2]["place"]["corrected"] = row["changes"][1]["value"]
    person = Person(office, KNOWN, random.Random(1))
    hurry(office, person, person.task(row))
    assert went == [3, 5] and office.words["One", 1, 1] == office.words["One", 1, 3] == "7" and marked(office, "Bold") == {"B4"}


def test_a_number_that_another_file_needs_is_selected_where_it_stands():
    office = SmallOffice(used=(3, 80))
    ask = office.ask
    office.ask = lambda what, **more: {"sheet": "One", "cells": "C60", "holds": "42"} if what == "entry" else ask(what, **more)
    person, moves = Person(office, KNOWN, random.Random(1)), []
    hurry(office, person, person.look_up({"value": 42, "what": "number", "words": "42"}, "cell B2, column “Price” of the row “Boat”"), seen=lambda move, look, right: moves.append(move.what))
    assert office.chosen == [(2, 59, 2, 59)] and moves[-1] == "click on the number" and "scroll to the row" in moves


SEARCH = ["open the search", "write what to look for", "look for it", "close the search"]


@pytest.mark.parametrize("row", [5, 60])
def test_the_name_of_a_row_is_searched_for_even_if_it_can_be_seen_already(row):
    office = SmallOffice(used=(3, 80))
    ask, office.words["One", 0, row - 1] = office.ask, "Old boat"
    office.ask = lambda what, **more: {"sheet": "One", "cells": f"C{row}", "holds": "42"} if what == "entry" else ask(what, **more)
    person, moves = Person(office, KNOWN, random.Random(1)), []
    person.request = "Take the price of the old boat from the list"
    hurry(office, person, person.look_up({"value": 42, "what": "number", "words": "42"}, "cell B2, column “Price” of the row “Old boat”"), seen=lambda move, look, right: moves.append(move.what))
    assert moves == [*SEARCH, "click on the number"] and office.chosen == [(2, row - 1, 2, row - 1)]


def test_the_name_of_a_line_is_searched_for_before_the_number_in_it():
    for request, looked in (("Take the price of the paint", SEARCH), ("Take the first price", [])):
        writer, moves = SmallWriter("Corrections", "Paint - Price: 48"), []
        person = Person(writer, KNOWN, random.Random(1))
        person.request = request
        hurry(writer, person, person.look_up({"value": 48, "what": "number", "line": 1}, "cell B2, column “Price” of the row “Paint”"), seen=lambda move, look, right, moves=moves: moves.append(move.what))
        assert moves[: len(looked)] == looked and "open the search" not in moves[len(looked) :] and writer.look()["chosen"]["words"] == "48"


def test_a_name_that_nobody_says_can_be_read_where_the_number_is_needed(monkeypatch):
    monkeypatch.setattr(Person, "front", lambda person, file: iter(()))
    monkeypatch.setattr(Person, "look_up", lambda person, value, says: iter(()))
    monkeypatch.setattr(Person, "readable", lambda person, wanted: True)
    for left, known in ((0, {"A2"}), (1, set())):
        office = SmallOffice()
        office.left = left
        row = task({"at": {"sheet": "One", "cells": "B2"}, "name": "value", "args": {"value": "7"}}, request="Fill that in from the news")
        row["changes"][0] |= {"function": "look up", "value": {"value": "7", "line": 3, "path": "News.docx"}, "place": {"at": [{"sheet": "One", "cells": "B2"}], "says": "cell B2, column “B1” of the row “A2”", "holds": ""}}
        person = Person(office, KNOWN, random.Random(1))
        hurry(office, person, person.task(row))
        assert person.read == known


def test_the_heading_above_a_number_has_been_in_view_before_it_is_selected():
    for top in (0, 30, 50):
        office, tops = SmallOffice(used=(3, 80)), [top]
        ask, office.top, office.words["One", 2, 0] = office.ask, top, "Price"
        office.ask = lambda what, ask=ask, **more: {"sheet": "One", "cells": "C60", "holds": "42"} if what == "entry" else ask(what, **more)
        person = Person(office, KNOWN, random.Random(1))
        hurry(office, person, person.look_up({"value": 42, "what": "number", "words": "42"}, "cell B2, column “Price” of the row “Boat”"), seen=lambda move, look, right, tops=tops: tops.append(look["chosen"]["seen"][1]))
        assert office.chosen == [(2, 59, 2, 59)] and 0 in tops and tops[tops.index(0) :] == sorted(tops[tops.index(0) :])


def test_nobody_goes_back_to_the_headings_before_the_next_number_in_the_same_columns():
    office, moves = SmallOffice(used=(3, 80)), []
    ask, office.words = office.ask, office.words | {("One", 2, 0): "Price", ("One", 0, 59): "Boat", ("One", 0, 29): "Bike"}
    person = Person(office, KNOWN, random.Random(1))
    person.request = "Take the prices of the boat and of the bike from the list"
    for name, cell in (("Boat", "C60"), ("Bike", "C30")):
        office.ask = lambda what, cell=cell, **more: {"sheet": "One", "cells": cell, "holds": "42"} if what == "entry" else ask(what, **more)
        hurry(office, person, person.look_up({"value": 42, "what": "number", "words": "42"}, f"cell B2, column “Price” of the row “{name}”"), seen=lambda move, look, right: moves.append(move.what))
        assert office.chosen == [corners({"cells": cell})]
    assert moves == 2 * [*SEARCH, "click on the number"]


def test_what_stands_at_the_end_of_a_line_is_selected_as_a_whole():
    ways = Counter()
    for seed in range(20):
        for value in ("48", "12.5", "not yet paid"):
            writer, moves = SmallWriter("Corrections", f"Paint - Price: {value}"), []
            person = Person(writer, KNOWN, random.Random(seed))
            hurry(writer, person, person.look_up({"value": value, "what": "number", "line": 1}, "cell B2, column “Price” of the row “Paint”"), seen=lambda move, look, right: moves.append(move.what))
            assert writer.look()["chosen"]["words"] == value
            ways[value, *moves] += 1
    by_key = ("click in front of it", "select up to the end of the line")
    assert 5 < ways["48", "select the number"] < 18 and ways["12.5", *by_key] == ways["not yet paid", *by_key] == 20


def test_a_number_behind_the_side_bar_is_looked_at_before_it_is_selected():
    for seed in range(12):
        writer, moves = SmallWriter("Corrections", "Paint for the shed and for the old bridge - Price: 12.5"), []
        writer.page = NARROW
        person = Person(writer, KNOWN, random.Random(seed))
        hurry(writer, person, person.look_up({"value": "12.5", "what": "number", "line": 1}, "cell B2, column “Price” of the row “Paint”"), seen=lambda move, look, right: moves.append(move.what))
        assert writer.look()["chosen"]["words"] == "12.5" and "scroll to the side" in moves[: moves.index("click in front of it")]


def test_a_formula_with_a_heading_is_one_change_in_two_steps():
    heading, formula = {"at": {"sheet": "One", "cells": "F1"}, "name": "value", "args": {}}, {"at": {"sheet": "One", "cells": "F2:F9"}, "name": "formula", "args": {}}
    row = task(heading, formula, FIRST, lines=[{"kind": "drop", "when": {"done": 1, "into": False}}, {"kind": "drop", "when": {"done": 1, "into": True}}]) | {"changes": [{}, {}]}
    first, second = said_later(row, random.Random(1))
    assert first["when"] == {"steps": 2, "into": 0} and second["when"]["steps"] == 2 and second["when"]["into"] in (2, 3)


def test_what_is_said_second_counts_by_what_was_said_first():
    heading, formula = {"at": {"sheet": "One", "cells": "F1"}, "name": "value", "args": {}}, {"at": {"sheet": "One", "cells": "F2:F9"}, "name": "formula", "args": {}}
    first = {"kind": "switch", "when": {"done": 1, "into": False}, "changes": [{}, {}], "goal": {"file": "Table.xlsx", "ways": [[heading, formula, SECOND]]}}
    row = task(FIRST, SECOND, lines=[first, {"kind": "drop", "when": {"done": 1, "into": False}}])
    assert [line["when"]["steps"] for line in said_later(row, random.Random(1))] == [1, 2]


POINTS = [
    {"at": {"sheet": "One", "cells": "B2"}, "by": "address"}, {"at": {"sheet": "One", "cells": "B6"}, "first": {"sheet": "One", "cells": "B5"}, "by": "relative"},
    {"at": {"sheet": "One", "rows": [3, 4]}, "by": "head"}, {"at": {"sheet": "One", "cells": "B2:D4"}, "by": "address"},
]


def test_each_sentence_asks_for_one_place_and_the_next_one_comes_when_it_is_selected(codec, monkeypatch):
    row = task(request="click on B 2", points=POINTS, lines=[{"kind": "ask", "text": text} for text in ("the fourth cell below that", "both of these rows", "and from B 2 to D 4")])
    for seed in range(3):
        office, wrote, hand, user = talked(codec, monkeypatch, row, seed, 60)
        done = [(n, action) for n, action in enumerate(wrote) if action]
        assert [hand.notes[n]["points_by"] for n, action in done if not isinstance(action, Status)] == ["address", "relative", "relative", "head", "address"] and not hand.problem and not hand.missed
        assert [type(action).__name__ for _, action in done] == ["Click", "Status", "Click", "Click", "Status", "Drag", "Status", "Drag", "Status"]
        assert office.chosen == [(1, 1, 3, 3)] and [n for n, note in hand.notes.items() if note.get("slip")] == [done[2][0]] and hand.notes[done[2][0]]["learn"] is False
        for n, action in done:
            box = hand.notes.get(n, {}).get("box")
            for point, (left, top, right, bottom) in zip([action.point] if isinstance(action, Click) else [action.start, action.end], [box] if isinstance(action, Click) else box) if box else ():
                assert left <= point[0] <= right and top <= point[1] <= bottom
        ends = [n for n, action in done if isinstance(action, Status)]
        assert all(end < start for end, (start, _) in zip(ends, user._times[1:])) and len(user._times) == 4


def test_nothing_is_scrolled_to_reach_a_place_that_somebody_points_at(codec, monkeypatch):
    row = task(request="click on B 90", points=[{"at": {"sheet": "One", "cells": "B90"}, "by": "address"}], lines=[])
    _, wrote, hand, _ = talked(codec, monkeypatch, row, 1, 6)
    assert "not on the screen" in hand.problem and [action for action in wrote if action] == [Status("impossible")]


def test_a_task_in_which_nothing_is_to_be_done_is_over_at_once():
    assert work(SmallOffice(), task()) == []


def spoken(text, start):
    return [{"t": start + 0.5 * n, "end": start + 0.5 * n + 0.4, "text": word} for n, word in enumerate(text.split())]


def test_a_session_says_when_somebody_has_changed_their_mind(tmp_path):
    row = {"request": "make it bold", "lines": [{"kind": "drop", "text": "no leave it"}]}
    said = [word | {"line": "1"} for word in spoken("make it bold", 100.6)] + [word | {"line": "2"} for word in spoken("no leave it", 106.2)]
    more = said_midway(row, said, 100.0)
    assert more["midway"]["kind"] == "drop" and more["midway"]["stops"] == 6 and more["midway"]["goes on"] == 7 and [one["text"] for one in more["requests"]] == ["make it bold"]
    remark = said_midway({"request": "make it bold", "lines": [{"kind": "nothing", "text": "no leave it"}]}, said, 100.0)
    assert remark["midway"]["kind"] == remark["midway"]["said"][0]["kind"] == "nothing" and "stops" not in remark["midway"] and len(remark["requests"]) == 1 and said_midway({}, said, 100.0) == {}


def test_everything_that_was_said_is_in_the_sound_at_its_time():
    clip = lambda level: ({"words": [{"t": 0.25}]}, np.full(8000, level, "<i2"))
    sound = say("name", [{"line": "1", "t": 101.0}, {"line": "1", "t": 101.3}, {"line": "2", "t": 104.0}], [clip(5000), clip(-7000)], 6, 100.0)
    loud = lambda level: np.flatnonzero(sound == level)
    assert (loud(5000)[0], len(loud(5000)), loud(-7000)[0], len(loud(-7000)), len(sound)) == (12000, 8000, 60000, 8000, 96000) and np.abs(sound[:12000]).max() < 400


def unit(action=None, learn=True, screen=None, result=None, **info):
    return StoredUnit(screen=screen, result=result, reply=Reply(action=action), info=info, learn=learn)


def test_seconds_that_were_late_without_a_reason_are_cut_out():
    late = {"late": True, "learn": False}
    some = [unit(screen="a"), unit(**late), unit(screen="b", result=Result("succeeded"), **late), unit(Press("enter"), sent=3.2, started=3.3), unit(screen="c", late=True, learn=False), unit(Status("finish"), sent=5.2)]
    first, second, last = prompt(some)
    assert (second.reply.action, second.screen, second.result, second.info) == (Press("enter"), "b", Result("succeeded"), {"sent": 1.2, "started": 1.3}) and (last.screen, last.info) == ("c", {"sent": 2.2}) and first == some[0]


def test_a_click_after_which_everything_looks_the_same_is_not_learned_unless_something_is_written_then(tmp_path):
    for name, value in (("a", 0), ("b", 200)):
        Image.fromarray(np.full((100, 100, 3), value, np.uint8)).save(tmp_path / f"{name}.png")
    clock = np.zeros((100, 100, 3), np.uint8)
    clock[:30] = 90
    Image.fromarray(clock).save(tmp_path / "clock.png")
    there, other = Click((10, 10)), Click((20, 20))
    assert idle([unit(there, screen="a.png"), unit(screen="clock.png"), unit(other)], tmp_path) == {0}
    assert idle([unit(there, screen="a.png"), unit(screen="b.png"), unit(other)], tmp_path) == set()
    assert idle([unit(there, screen="a.png"), unit(TypeText("x"))], tmp_path) == set()


def test_nobody_learns_the_wait_after_a_click_that_did_nothing_or_after_the_step_that_failed():
    some = [unit(Click((1, 1)), learn=False, idle=True), unit(), unit(Press("enter")), unit(), unit(Press("escape"), learn=False, slip="failed"), unit(screen="a"), unit(Press("ctrl+z"), screen="b"), unit()]
    assert [one.learn for one in without_waiting(some)] == [False, False, True, True, False, True, True, True]
    after = after_failing(some, "nothing there")
    assert [one.learn for one in after[4:]] == [False, False, True, True] and after[4].info["failed"] == "nothing there" and after[5].info == {"quiet": True} and after[7].info == {}


def test_a_run_becomes_a_session(ran, codec, tmp_path):  # noqa: F811
    run, clips = ran
    for number, colour in ((1, "white"), (2, "gray"), (3, "gray")):
        Image.new("RGB", (64, 72), colour).save(run / f"{number}.png")
    (run / "result.json").write_text(json.dumps({"notes": {"1": {"slip": "missed", "what": "menu: Format"}}, "seed": 1, "pointer": False, "slips": ["missed"], "clothes": "maximized"}))
    row = task(step(".uno:Bold", {"cells": "B2"}), request="Click.", lang="en", functions=[".uno:Bold"], sources={"contents": "see files", "files": {"a.xlsx": {"title_of_source": "A table", "version": "v1", "license": "CC-BY-4.0", "source": "https://example.org/1"}}, "license": "Apache-2.0"})
    out = convert("office-1", run, row, [(clips, clip_id("Click."))], tmp_path, codec)
    assert [(unit.reply.action, unit.learn) for unit in out.units if unit.reply.action] == [(Click((100, 100)), False), (Click((120, 100)), True), (Status("finish"), True)]
    assert (out.info["request"], out.info["words"], out.info["window"]) == ("Click.", [{"t": 1.1, "end": 1.2, "text": "Click"}], "maximized")
    assert "A table" in (names := [source.name for source in out.sources]) and "see" not in names
    write(tmp_path / "office.jsonl", [out])
    assert check([tmp_path / "office.jsonl"], codec) == []


def test_nobody_learns_the_wait_before_a_mistake_is_put_right_once_it_can_be_seen():
    some = [unit(Click((1, 1)), learn=False, slip="beside"), unit(), unit(screen="b", result=Result("succeeded")), unit(), unit(Press("ctrl+z")), unit(result=Result("succeeded")), unit()]
    assert [one.learn for one in after_slips(some)] == [False, True, False, False, True, True, True]


def test_a_menu_is_not_learned_if_it_is_closed_again_with_nothing_chosen():
    whats = ["open the menu of the right button", "", "close the menu", "open the menu Format", "open Text", "close the menu"]
    some = [unit(Click((1, 1)) if what else None, what=what) for what in whats]
    assert [one.learn for one in closed_again(some)] == [False, True, True, True, True, True]


def test_a_session_says_what_was_tried_in_vain_and_what_helped():
    units = [(True, {"slip": "dead", "changed": 0.002}), (False, {"quiet": True}), (True, {"slip": "dead", "changed": 0.0}), (True, {"what": "open the menu Format"})]
    assert in_vain({"dead": {"how": "beside"}}, units) == {"dead": {"why": "beside", "times": 2, "helps": "the menu", "changed": 0.002}} and in_vain({}, units[3:]) == {}


LINKS = "cmd/lc_strikeout.png cmd/lc_italic.png"


def test_commands_with_one_picture_or_one_name_of_two_words_belong_together():
    known = {"scalc": {".uno:Bold": [], ".uno:Italic": [], ".uno:Strikeout": [], ".uno:WrapText": [], ".uno:Folded": []}}
    labels = {"scalc": {"labels": {".uno:WrapText": {"Label": "Wrap Text"}, ".uno:Folded": {"Label": "~Wrap Text"}}}}
    assert groups(known, LINKS, labels) == [[".uno:Bold"], [".uno:Folded", ".uno:WrapText"], [".uno:Italic", ".uno:Strikeout"]]


def test_the_commands_for_tests_are_drawn_from_those_that_nobody_has_practiced():
    names = [f".uno:Made{n}" for n in range(40)]
    apps = {"scalc": dict.fromkeys(names, ()), "swriter": dict.fromkeys([*names[:20], ".uno:Undo"], ())}
    labels = {app: {"labels": {}} for app in apps}
    drawn = draw(apps, "", labels, practiced=names[:5], checked={"scalc": {*names[30:33]}}, seed="a")
    assert len(drawn) == 6 and {*names[30:33]} <= {*drawn} and not {*drawn} & {*names[:5], ".uno:Undo"} and sum(name in apps["swriter"] for name in drawn) <= 3
    assert drawn == draw(apps, "", labels, names[:5], {"scalc": {*names[30:33]}}, "a") != draw(apps, "", labels, names[:5], {}, "b")


def test_the_list_is_only_read_with_the_right_checksum(tmp_path, capsys):
    text = json.dumps({"commands": {"scalc": [".uno:Made"], "swriter": [".uno:Made", ".uno:Up"]}})
    (tmp_path / "list.json").write_text(text)
    assert read(tmp_path / "list.json", sha256(text.encode()).hexdigest()) == {".uno:Made", ".uno:Up"}
    with pytest.raises(SystemExit, match="SHA-256"):
        read(tmp_path / "list.json", "0" * 64)
    assert read(None, None) == frozenset() and "no command is left out" in capsys.readouterr().out


def test_what_a_task_needs_can_be_compared_with_that_list():
    assert asks_for({"effect": "undo", "command": ".uno:Bold"}) == {".uno:Bold"}
    row = task(ITALIC, value("C3", "7")) | {"functions": ["Italic", "value"]}
    assert asks_for(row) == {".uno:Italic", ".uno:value"} == asks_for(row | {"goal": {"parts": [{"file": "Table.xlsx", "ways": row["goal"]["ways"]}]}})
    lines = [{"kind": "add", "goal": {"file": "Table.xlsx", "ways": [[step("WrapText", {"cells": "C6"})]]}}, {"kind": "nothing"}]
    assert asks_for(row | {"lines": lines}) == {".uno:Italic", ".uno:value", ".uno:WrapText"}
    assert not asks_for(lines_of("ls") | {"functions": ["ls"], "goal": {"ways": [{"files Notes": "folder"}]}})


def find(n, command="Italic", kind="cell", at=None, **more):
    at = {"sheet": "One", "cells": "B2"} if at is None else at
    return {"id": f"find-{n}", "app": "scalc", "command": f".uno:{command}", "path": ["Format", command], "effect": "undo", "title": None, "place": {"kind": kind, "at": [at], "says": "", "holds": ""}, "begins": "shown",
            "start": {"open": [{"file": "Table.xlsx", "at": {"sheet": "One"}}]}, "goal": {"file": "Table.xlsx", "ways": [[]]}} | more


def test_somebody_rests_on_an_entry_with_a_name_like_the_next_one_before_the_click():
    for rests in (True, False):
        office, moves = SmallOffice(), []
        person = Person(office, KNOWN, random.Random(1))
        hurry(office, person, person.find(find(1, "Strikeout", request="", rests=rests)), seen=lambda move, look, right: moves.append((move, right)))
        *before, last = what(moves)
        assert last == "menu: Format > Text > Strikeout" and marked(office, "Strikeout") == {"B2"} and before[-1] == ("rest on Strikeout" if rests else "open Text")
        assert not rests or moves[-2][1] and isinstance(moves[-2][0].action, Hover)


def test_no_wrong_place_comes_up_in_more_than_a_quarter_of_the_cases():
    near = {"scalc .uno:Strikeout": [{"path": [name], "dialog": False} for name in ("Edit", "View", "Insert", "Data", "Sheet")] + [{"deck": "Styles"}]}
    rows = look_elsewhere([find(n, "Strikeout") for n in range(400)] + [find(1000 + n) for n in range(100)], near, seed=1)
    some = [row["looks"] for row in rows if "looks" in row]
    often = Counter(top(place) for looks in some for place in looks)
    many = Counter(map(len, some))
    assert len(some) == 75 and not any("looks" in row for row in rows if row["command"] == ".uno:Italic") and max(often.values()) <= 0.27 * often.total()
    assert many[1] > many[3] < many[2] and all(len({top(p) for p in looks}) == len(looks) for looks in some)


def test_what_is_tried_in_vain_fits_the_task():
    rows = do_in_vain([find(n, command, at={"sheet": "One", "cells": "B2"} if n % 2 else {"sheet": "One", "columns": ["B", "C"]}) for n, command in enumerate(["Italic", "Strikeout"] * 200)], KNOWN, seed=1)
    dead = [row for row in rows if "dead" in row]
    assert len(dead) == 45 and all(row["command"] == ".uno:Italic" and row["dead"]["then"] in ("tool", "menu") for row in dead if row["dead"]["how"] == "beside")
    assert all("cells" in row["place"]["at"][0] for row in dead if row["dead"]["how"] == "again") and {row["dead"]["times"] for row in dead} == {1, 2, 3}


def test_a_mistake_is_only_planned_where_it_can_happen():
    known = {"scalc": routes(KNOWN, "scalc")}
    planned = lambda row: {slip for seed in range(80) for slip in plan(random.Random(seed), row, known)[0]}
    assert planned(task(value("B2", "7")) | {"functions": []}) == {"beside"}
    assert planned(task(step("RowHeight", {"rows": [2, 5]}))) == {"menu", "dialog", "submenu", "field", "short", "undone", "beside"}
    assert planned(task(step("Italic", {"cells": "B2"}))) == {"ignored", "undone", "beside"} and planned(task(ITALIC, looks=[{"deck": "Styles"}])) == set()
    assert planned(task(ITALIC, slips=["beside"])) == {"beside"} and planned(task(ITALIC, slips=[])) == set()


def test_both_halves_of_a_pair_begin_alike():
    half, first = {"id": "t-b", "pair": "t-a"}, lambda row: luck(row, 1).random()
    assert first(half) == first(half | {"id": "t-a", "pair": "t-b"}) != first({"id": "t-b"})


def test_a_short_task_is_right_when_the_window_has_opened_and_nothing_else_has_changed():
    dialog = find(1, "DataSort", effect="dialog", title="Sort")
    assert as_expected(dialog, ["Sort"], {}) and not as_expected(dialog, [], {}) and not as_expected(dialog, ["Sort"], {"Table.xlsx: sheet One.B2": 1})
    assert as_expected(find(2), [], {}) and not as_expected(find(2), ["Sort"], {}) and not as_expected(find(3, effect="view"), [], {"Table.xlsx: sheet One.B2": 1})


def test_the_request_can_end_at_any_moment_of_a_second():
    clip = Clip(np.zeros(16000, np.float32), ({"t": 0.1, "end": 0.4, "text": "Go"}, {"t": 0.5, "end": 0.9, "text": "on"}))
    ends = [later(clip, random.Random(seed)).words[-1]["end"] % 1 for seed in range(400)]
    assert all(70 <= count <= 130 for count in Counter(int(end * 4) for end in ends).values()) and 1 <= later(clip, random.Random(1)).words[0]["t"] <= 4
    assert [later(clip, random.Random(seed), 2.35).words[0]["t"] for seed in range(3)] == [pytest.approx(2.35)] * 3


def test_the_survey_tells_what_a_command_has_done():
    office = SmallOffice()
    before = office.look()
    office.run("Italic")
    assert effect(before, office.look(), 0.1) == {"effect": "undo", "title": None} and effect(before, before, 0.1) == {"effect": "view", "title": None} and effect(before, before, 0) is None
    office.run("DataSort")
    assert effect(before, office.look(), 0.1) == {"effect": "dialog", "title": "Sort"}


@pytest.mark.parametrize("request_, wrong", [
    ("Make the words sent on Friday bold", ""), ("Make the sentence about sent on Friday bold", "whole"), ("Make the line with sent on Friday bold", "whole"), ("Make the date bold", "does not say"), ("Make sent on Friday, that line, bold", ""),
])
def test_a_request_about_a_few_words_says_these_words(request_, wrong):
    place = {"at": [{"paragraphs": [1, 1], "words": "sent on Friday"}], "holds": "The parcel was sent on Friday by plane."}
    got = misnamed(place, request_)
    assert wrong in got and bool(got) == bool(wrong)


def test_a_request_does_not_say_where_to_click_or_what_the_command_is_called():
    row, need = find(1, "Strikeout", said_by="effect", lang="en"), {"chinese": "删除线"}
    row["path"] = ["Format", "Text", "Strikethrough"]
    assert unspoken(row, need, "Put a line through the old price") == "" and "where to click" in unspoken(row, need, "Open the menu and put a line through it")
    assert "name of the command" in unspoken(row, need, "Give the old price a strikethrough") and unspoken(row | {"said_by": "name"}, need, "Give the old price a strikethrough") == ""
    assert "wrong language" in unspoken(row, need, "把旧价格划掉") and "names a person" in unspoken(row, need, "Put a line through what Ann wrote", ["Ann"])


def test_somebody_only_looks_in_menus_that_do_not_have_the_command():
    places = [{"path": ["Format", "Text"], "dialog": False}, {"path": ["Insert"], "dialog": False}, {"deck": "Styles"}]
    assert wrong_places(find(1), places, routes(KNOWN, "scalc")[".uno:Italic"]) == places[1:]


def test_the_dock_is_only_drawn_if_nobody_says_what_is_in_it(monkeypatch):
    done = []
    monkeypatch.setattr("desktops.dock.put", lambda desktop, order: done.append(order))
    monkeypatch.setattr("desktops.dock.shuffle", lambda desktop, rng, keep: done.append(keep))
    own, earlier = ["b", "a"], {"dress": {}, "speaks": 1.0}
    for start, before, filled in (({"dock": own}, earlier | {"dock": ["a", "b"]}, [own]), ({}, earlier | {"dock": ["a", "b"]}, [["a", "b"]]), ({}, earlier, []), ({}, None, [["org.gnome.Nautilus.desktop"]])):
        done.clear()
        fill_dock(None, {"id": "t", "start": start} | ({"as_before": before} if before else {}), 1)
        assert done == filled


def test_a_program_that_is_not_in_the_dock_is_not_clicked_on():
    office = SmallOffice()
    office.button = lambda program: None
    with pytest.raises(Stuck, match="scalc is not in the dock"):
        Person(office, KNOWN, random.Random(1)).button("scalc")


@pytest.mark.parametrize("goal, left", [
    ({"window": "Format Cells"}, []),
    ({"window": "Page Style"}, ["window Page Style"]),
    ({"switch": {".uno:GridVisible": True}}, []),
    ({"switch": {".uno:GridVisible": False, ".uno:Ruler": True}}, ["switch .uno:GridVisible", "switch .uno:Ruler"]),
    ({"chosen": {"cells": ["A7:AMJ7"], "sheet": "Costs"}}, ["chosen sheet"]),
])
def test_what_libreoffice_does_not_show_yet_is_missing(goal, left):
    look = {"windows": [{"role": "frame", "title": "Page Style"}, {"role": "dialog", "title": "Format Cells"}], "chosen": {"cells": ["A7:AMJ7"], "sheet": "Orders"}}
    assert missing({"ways": [{}]} | goal, look, {".uno:GridVisible": True, ".uno:Ruler": None}) == left


def test_letters_are_half_done_when_each_looks_as_before_or_as_in_the_end():
    runs = lambda *some: [["Text", words, look] for words, look in some]
    way = lambda now, end: Progress.on_the_way("text.3.portions", runs(("two words", ["plain"])), runs(*now), {"text.3.portions": runs(*end)}, [])
    bold = [("two words", ["bold"])]
    assert way([("two ", ["bold"]), ("words", ["plain"])], bold) and not way([("two ", ["red"]), ("words", ["plain"])], bold)
    assert not way(bold, [("two words and more", ["bold"])]) and not way([("two words more", ["plain"])], bold)


def lines_of(*typed):
    return {"id": "t", "app": "terminal", "request": "", "begins": "shown", "commands": [{"keys": one} if isinstance(one, list) else {"type": one} for one in typed]}


def type_all(office, row, seed=1):
    person, moves = somebody(row, office, KNOWN, random.Random(seed)), []
    hurry(office, person, person.task(row), seen=lambda move, look, right: moves.append((move, right)))
    return moves


def test_in_the_terminal_it_types_one_command_after_the_other_and_works_in_the_editor():
    office = SmallTerminal()
    moves = type_all(office, lines_of("ls", "nano list.txt", "eggs", ["ctrl", "o"], ["enter"], ["ctrl", "x"], "cat list.txt"))
    assert office.commands == ["ls", "nano list.txt", "cat list.txt"] and office.lines == ["eggs", "milk"] and all(right for _, right in moves)
    assert what(moves) == [*["type the command", "run the command"] * 2, "write the new line", "end the line", "save the file", "keep its name", "leave the editor", "type the command", "run the command"]


def test_it_brings_the_terminal_to_the_front_and_opens_one_if_there_is_none():
    firsts = {type_all(SmallTerminal(hidden=True), lines_of("ls"), seed)[0][0].what for seed in range(6)}
    opened = {(move.what, type(move.action)) for seed in range(12) for move, right in type_all(SmallTerminal(there=False), lines_of("ls"), seed)[:1] if right}
    assert firsts == {"go to the terminal"} and opened == {("open the terminal", Click), ("open the terminal", Press)}


def test_nobody_types_while_a_command_is_still_running(codec):
    row = lines_of("unzip photos.zip", "ls")
    wrote, hand = perform(office := SmallTerminal(slow=5), codec, None, 16, row=row)
    acts = [(n, action) for n, action in enumerate(wrote) if action]
    assert [action for _, action in acts] == [TypeText("unzip photos.zip"), Press("enter"), TypeText("ls"), Press("enter"), Status("finish")] and not hand.missed
    assert acts[2][0] - acts[1][0] > 4 and office.commands == ["unzip photos.zip", "ls"]
