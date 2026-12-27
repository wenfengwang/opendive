import json

import pytest

from desktop_programs import gates
from desktop_programs.judge import ANY, by_itself, judge

BOLD, TOOLS, SIZE = ".config/pad.conf: bold", ".config/pad.conf: toolbar", ".config/pad.conf: width 1"
TASK = {"id": "pad-1", "program": "pad", "kind": "set", "call": "Bold", "start": "pad", "steps": [{"name": "View"}, {"name": "Bold"}], "changed": {BOLD: [None, True]}, "besides": {}}


def after(**changed):
    return {"changed": {{"bold": BOLD, "tools": TOOLS, "size": SIZE, "own": "Documents/a.txt: whole text"}[name]: [None, value] for name, value in changed.items()}, "problem": None}


def function(call, steps, start="pad", **changed):
    return {"id": call, "program": "pad", "start": start, "kind": "set", "call": call, "steps": [{"name": name} for name in steps]} | {"changed": after(**changed)["changed"]}


@pytest.mark.parametrize("changed, besides, done", [
    ({"bold": True}, {}, True), ({}, {}, False), ({"bold": False}, {}, False), ({"bold": True, "tools": False}, {}, False),
    ({"bold": True, "tools": False}, {TOOLS: False}, True), ({"bold": True, "tools": True}, {TOOLS: False}, False), ({"bold": True, "tools": True}, {TOOLS: ANY}, True), ({"bold": True, "size": 7}, {}, True)])
def test_a_task_is_done_if_all_that_it_names_is_different_and_nothing_else(changed, besides, done):
    assert judge(TASK | {"besides": besides}, after(**changed)["changed"], {".config/pad.conf: width #": [7]})["done"] is done


def test_any_value_but_the_old_one_is_right_where_a_program_computes_it():
    row = {"changed": {"a.png: painted": ["1f", ANY]}}
    assert judge(row, {"a.png: painted": ["1f", "2c"]}, {})["done"] and not judge(row, {"a.png: painted": ["1f", "1f"]}, {})["done"]


def test_capitals_cannot_be_heard():
    row = {"changed": {"Music/a.mp3: artist": ["The Aces", "The Pop Stars"], "file Documents/Travel plan.txt": [None, True]}}
    assert judge(row, {"Music/a.mp3: artist": ["The Aces", "the pop stars"], "file Documents/travel plan.txt": [None, True]}, {})["done"]
    assert not judge(row, {"Music/a.mp3: artist": ["The Aces", "the popstars"], "file Documents/travel plan.txt": [None, True]}, {})["done"]
    renamed = {"file a.txt": [True, None], "file A.txt": [None, True]}
    assert judge({"changed": renamed}, renamed, {})["done"] and not judge({"changed": renamed}, {}, {})["done"]


@pytest.mark.parametrize("name", [".cache/pad.log: line 3", "file .config/pad.conf", ".config/padrc:  screen Height 1920x1080", ".config/padrc:  State", ".config/pad.conf: [MainWindow] xPosition", ".local/share/pad/a.session: [View 0] CursorLine"])
def test_logs_and_the_places_of_windows_do_not_count(name):
    assert by_itself(name, 1, {})


@pytest.mark.parametrize("name", ["file Documents/a.txt", ".config/padrc: [General] State", ".config/pad.conf: [MainWindow] toolbar"])
def test_everything_else_counts(name):
    assert not by_itself(name, 1, {})


def test_a_program_may_write_only_the_values_that_are_known():
    assert by_itself(".config/pad.conf: width 90", 7, {".config/pad.conf: width #": [ANY]}) and not by_itself(BOLD, True, {BOLD: [False]})
    calendar = ".mail/{}.default-release/prefs.js: calendar.registry.{}.type"
    known = {".mail/~.default-release/prefs.js: calendar.registry.~.type": ["storage"]}
    assert by_itself(calendar.format("0a1b2c3d", "0f8fad5b-d9cb-469f-a165-70867728950e"), "storage", known)


def test_what_is_always_different_comes_from_the_program():
    rows = [TASK | {"id": f"pad-{n}", "changed": {f".config/pad.conf: {name}": [None, 1]}} for n, name in enumerate(("bold", "font", "zoom"))]
    replays = {row["id"]: [{"changed": row["changed"] | {TOOLS: [None, False], SIZE: [None, n], **({"once": [None, 1]} if n else {})}}] for n, row in enumerate(rows)}
    functions = {"pad": [function(call, [call], tools=False) | {"changed": {".config/pad.conf: ruler": [None, True], "Documents/a.txt: whole text": [None, "x"]}} for call in ("A", "B", "C")]}
    assert gates.usual(rows, replays, {"pad": {"changed": {"date": [1, 2]}}}, {}, functions) == {"pad": {"date": [ANY], TOOLS: [False], ".config/pad.conf: width #": [ANY], ".config/pad.conf: ruler": [True]}}


def test_what_comes_with_several_other_functions_is_not_what_a_task_is_about():
    along = ".config/pad.conf: recent"
    rows = [TASK | {"id": f"pad-{call}", "call": call, "changed": {f".config/pad.conf: {call}": [None, 1], along: [None, "x"], "file .config/pad.conf": [None, True]}} for call in ("bold", "font", "zoom", "ruler")]
    rows += [TASK | {"id": "pad-again", "call": "bold", "changed": {along: [None, "x"]}}, TASK | {"id": "pad-other", "call": "file", "changed": {along: [None, "y"]}}]
    replays = {row["id"]: [{"changed": row["changed"]}] * 2 for row in rows}
    assert [[*row["changed"]] for row in gates.about(rows, replays)] == [[f".config/pad.conf: {call}"] for call in ("bold", "font", "zoom", "ruler")] + [[along], [along]]


def test_what_is_written_when_somebody_only_looks_does_not_count():
    place = ".mail/{}.default-release/prefs.js: "
    looks = {"pad": [{"changed": {place.format("a1b2c3d4") + "first": [None, 1], place.format("a1b2c3d4") + "time": [None, 5], BOLD: [None, False]}}, {"changed": {f"Documents/a.txt: line {n}": [None, n] for n in range(4)}}]}
    looks |= {f"other-{n}": [{"changed": {place.format(f"a1b2c3d{n}") + "time": [None, n]}}] for n in range(2)}
    known = gates.usual([TASK], {"pad-1": []}, {"pad": {"changed": {}}}, looks, {"pad": []})["pad"]
    assert known == {BOLD: [False], ".mail/~.default-release/prefs.js: first": [1], ".mail/~.default-release/prefs.js: time": [ANY], "Documents/a.txt: line #": [0, 1, 2, 3]}
    assert by_itself(place.format("zzzz0000") + "first", 1, known) and not by_itself(place.format("zzzz0000") + "first", 2, known)


def test_a_page_of_settings_is_opened_and_closed_without_setting_anything():
    def way(*steps, kind="set-check", changed="tools"):
        return function("x", ()) | {"kind": kind, "steps": [dict(zip(("name", "role"), step, strict=True)) for step in steps], "changed": after(**{changed: 1} if changed else {})["changed"]}
    edit, view, sound, okay = ("Edit", "menu"), ("View", "page tab"), ("Sound", "check box"), ("OK", "push button")
    listed = [way(edit, view, ("Ruler", "check box"), okay), way(edit, view, ("Zoom", "spin button"), okay), way(edit, ("Ruler", "check box"), okay), way(edit, ("Ruler", "check box")),
              way(edit, ("Copy", "check box"), okay, changed="own"), way(edit, ("Print", "check box"), okay, changed=None), way(edit, ("Blur", "spin button"), okay, kind="filter"), way(("Ruler", "check box"), okay),
              *(way(edit, sound, (name, "check box"), okay) for name in ("Loud", "Mono", "Bass", "Bass"))]
    assert [[step["name"] for step in page["steps"]] for page in gates.pages(listed)] == [["Edit", "View", "OK"], ["Edit", "OK"], ["Edit", "Sound", "OK"]]
    assert gates.pages(listed[-2:] * 2) == [{"steps": [listed[-1]["steps"][0], listed[-1]["steps"][-1]]}]


def test_the_next_function_shares_the_way_there():
    listed = [function("Zoom", ["View", "Zoom"], start="other", tools=1), function("Print", ["File", "Print"], tools=2), function("Bold", ["View", "Bold"], bold=True), function("Ruler", ["View", "Ruler"], tools=3), function("Nothing", ["View", "Nothing"])]
    assert [each["call"] for each in gates.others(TASK, {"pad": listed})] == ["Bold", "Ruler", "Print", "Zoom"]


@pytest.mark.parametrize("first, second, idle, functions, why", [
    ({"bold": True}, {"bold": True}, {}, [function("Ruler", ["View", "Ruler"], tools=False)], ""),
    ({"bold": True}, {}, {}, [], "something is not different that should be"),
    ({"bold": True, "tools": False}, {"bold": True}, {}, [], "not the same both times"),
    ({"bold": True, "own": "x"}, {"bold": True, "own": "x"}, {}, [], "the user's own files change, too, and nobody has asked for that"),
    ({"bold": True}, {"bold": True}, {"bold": True}, [], "done although nobody did anything"),
    ({"bold": True}, {"bold": True}, {}, [], "no other function is known"),
    ({"bold": True}, {"bold": True}, {}, [function("Strong", ["View", "Strong"], bold=True), function("Ruler", ["View", "Ruler"], tools=False)], ""),
    ({"bold": True, "tools": False}, {"bold": True, "tools": False}, {}, [function("Ruler", ["View", "Ruler"], tools=False), function("Both", ["View", "Both"], bold=True, tools=False)], "done after another function")])
def test_a_task_has_to_pass_every_gate(first, second, idle, functions, why):
    replays = [after(**first), after(**second)]
    row = TASK | {"besides": gates.besides(TASK, replays, {})}
    assert gates.verdict(row, replays, after(**idle), {"pad": functions}, {})[1] == why


def test_a_way_that_cannot_be_gone_is_told_from_a_desktop_that_broke_down():
    reasons = [gates.verdict(TASK, [after(bold=True), after() | {"problem": problem}], after(), {"pad": []}, {})[1] for problem in ("Bold is not there", f"{gates.BROKEN}: Traceback")]
    assert reasons == ["the way there can't be gone", gates.BROKEN]


def test_what_is_there_is_counted(tmp_path):
    (tmp_path / "replays").mkdir()
    for name in ("pad--nothing", "pad--around", "pad--page0", "pad--page10", "pad-1--1", "pad-1--2", "pad-2--1"):
        (tmp_path / "replays" / f"{name}.json").write_text(json.dumps(after(bold=True)))
    (tmp_path / "replays" / "pad--page11.json").write_text(json.dumps(after(own="x")))
    replays, idle, looks = gates.load([TASK, TASK | {"id": "pad-2"}], tmp_path)
    assert {name: len(some) for name, some in (replays | looks).items()} == {"pad-1": 2, "pad": 3} and [*idle] == ["pad"]
    assert gates.table({"a": ("", ""), "b": ("", ""), "c": ("again", "why")}).splitlines()[2:] == ["| passed all |  | 2 |", "| again | why | 1 |"]
