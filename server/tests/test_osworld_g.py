import json
from pathlib import Path

import pytest

from clicks import osworld_g
from sd_server.native.format import Click, Drag, Hover, Press, Status, action_to_json
from sd_server.native.session_file import write
from test_clicks import click_session

ROWS = [
    {"id": "box-0", "image_path": "a.png", "image_size": [2000, 1000], "instruction": "Click a.", "box_type": "bbox", "box_coordinates": [200, 100, 40, 20]},
    {"id": "corner-0", "image_path": "b.png", "image_size": [1000, 1000], "instruction": "Click b.", "box_type": "polygon", "box_coordinates": [100, 100, 300, 100, 100, 300]},
    {"id": "gone-0", "image_path": "b.png", "image_size": [1000, 1000], "instruction": "Click c.", "box_type": "refusal", "box_coordinates": [0, 0, 0, 0]},
]
GROUPS = {"text_matching": ["box-0", "gone-0"], "element_recognition": ["corner-0"], "layout_understanding": ["box-0"], "fine_grained_manipulation": [], "refusal": ["gone-0"]}


@pytest.fixture
def benchmark(tmp_path):
    rows = {row["id"]: row for row in ROWS}
    (tmp_path / "OSWorld-G.json").write_text(json.dumps(ROWS))
    (tmp_path / "classification_result.json").write_text(json.dumps({"classified": {group: [rows[id] for id in ids] for group, ids in GROUPS.items()}, "unclassified": []}))
    return tmp_path


def asked(id, **info):
    """The instruction ends in the third second, and there are 8 more to act."""
    return click_session(id=f"{id}-{info.get('size', 'full')}", ends=2.4, box=None, target=id, **info)


def did(unit, action):
    return {"unit": unit, "action": action and action_to_json(action)}


@pytest.mark.parametrize("id, unit, action, expected", [
    ("box-0", 2, Click((100, 100)), "right"),
    ("box-0", 9, Click((120, 120), "right", 2), "right"),
    ("box-0", 2, Click((121, 120)), "wrong place"),
    ("box-0", 2, Hover((110, 110)), "right"),
    ("box-0", 2, Drag((110, 110), (900, 900)), "right"),
    ("box-0", 2, Drag((900, 900), (110, 110)), "wrong place"),
    ("box-0", 2, Press("enter"), "command without a place"),
    ("box-0", 2, Status("impossible"), "refused"),
    ("box-0", 1, Click((110, 110)), "too early, but would be right"),
    ("box-0", 1, Click((900, 900)), "too early"),
    ("box-0", 10, Click((110, 110)), "too late"),
    ("box-0", None, None, "no command"),
    ("corner-0", 2, Click((150, 150)), "right"),
    ("corner-0", 2, Click((250, 250)), "wrong place"),
    ("gone-0", 2, Status("impossible"), "right"),
    ("gone-0", 2, Click((0, 0)), "wrong place"),
    ("gone-0", 1, Status("impossible"), "too early, but would be right"),
    ("gone-0", None, None, "no command"),
])
def test_what_counts_as_right(benchmark, id, unit, action, expected):
    assert osworld_g.verdict(osworld_g.items(benchmark)[id], asked(id), did(unit, action)) == expected


def test_every_size_and_every_group_gets_a_score(benchmark):
    sessions = [asked(id, size=size) for size in ("1280", "full") for id in ("box-0", "corner-0", "gone-0")]
    answers = {"box-0-1280": did(2, Click((110, 110))), "corner-0-1280": did(3, Click((900, 900))), "gone-0-1280": did(2, Status("impossible")),
               "box-0-full": did(2, Click((110, 110))), "corner-0-full": did(None, None), "gone-0-full": did(4, Click((5, 5)))}
    found = osworld_g.report(osworld_g.items(benchmark), sessions, {"main": answers})
    small, full = found["1280"]["main"], found["full"]["main"]
    assert small["right"] == pytest.approx(2 / 3) and full["right"] == pytest.approx(1 / 3)
    assert {group: values["right"] for group, values in small["groups"].items()} == {"text_matching": 1, "element_recognition": 0, "layout_understanding": 1, "refusal": 1}
    assert full["groups"]["text_matching"] == {"instructions": 2, "right": 0.5}
    assert full["counts"] == {"right": 1, "no command": 1, "wrong place": 1}


def test_only_refusals_may_be_left_out(benchmark):
    items, sessions = osworld_g.items(benchmark), [asked(id) for id in ("box-0", "corner-0", "gone-0")]
    answers = {"box-0-full": did(2, Click((110, 110))), "corner-0-full": did(2, Click((150, 150)))}
    assert osworld_g.report(items, sessions, {"reference": answers})["as given"]["reference"]["counts"] == {"right": 2, "not asked": 1}
    with pytest.raises(ValueError, match="no answer for 1 sessions, such as corner-0-full"):
        osworld_g.report(items, sessions, {"main": {"box-0-full": did(None, None)}})


def test_the_command_prints_a_table(benchmark, tmp_path, monkeypatch, capsys):
    write(tmp_path / "list.jsonl", [asked("box-0"), asked("gone-0")])
    (tmp_path / "main.jsonl").write_text("".join(json.dumps({"id": id, **did(2, Click((110, 110)))}) + "\n" for id in ("box-0-full", "gone-0-full")))
    monkeypatch.setattr("sys.argv", ["osworld_g", *map(str, (tmp_path / "list.jsonl", benchmark, tmp_path / "main.jsonl")), "--json", str(tmp_path / "out.json")])
    osworld_g.main()
    printed = capsys.readouterr().out
    assert "| main | 50.0 ± " in printed and "main: 1 right, 1 wrong place of 2" in printed
    assert json.loads(Path(tmp_path / "out.json").read_text())["as given"]["main"]["instructions"] == 2
