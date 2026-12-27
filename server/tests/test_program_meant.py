import json
from argparse import Namespace

import pytest

from desktop_programs import meant
from desktop_programs.__main__ import meant_all, record_all

HIDDEN = {"id": "a", "program": "mail", "view": "hidden", "request": "Star the letter from Ada."}
COVERED = {"id": "b", "program": "kate", "source": {"name": "Kate"}, "view": "covered", "cover": {"command": ["nautilus", "/home/user/Documents"]}, "request": "Rename the archive."}
CLOSED, FRONT = HIDDEN | {"id": "c", "view": "closed"}, HIDDEN | {"id": "d", "view": "front"}


def test_the_question_has_all_that_is_open_and_not_which_is_right():
    text, answers = meant.question(COVERED, 0)
    assert "- Kate (editing texts): it is running, but its window is hidden behind the other one" in text and "- Files (the file manager, showing /home/user/Documents): its window is in front" in text and COVERED["request"] in text
    assert {*answers} == {"Kate", "Files", meant.SYSTEM, meant.UNSURE} and len({tuple(meant.question(COVERED, n)[1]) for n in range(9)}) > 1
    text, answers = meant.question(CLOSED, 0)
    assert text.count("its icon is in the dock") == len(meant.DOCK) == len(answers) - 2 and "Thunderbird" in answers


def test_every_program_has_a_purpose():
    assert len(meant.purposes()) > 90 and all(meant.purposes().values())


def test_only_requests_that_are_understood_every_time_are_recorded(tmp_path, monkeypatch, capsys):
    asked = []

    class Model:
        def __init__(self, *_):
            pass

        def ask(self, text, *, schema, seed, tokens):
            asked.append(text)
            return {"where": "Thunderbird" if "Ada" in text or seed < 2 else "Files"}

    monkeypatch.setattr("desktop_programs.__main__.Model", Model)
    tasks, out = tmp_path / "tasks.jsonl", tmp_path / "clear.jsonl"
    tasks.write_text("".join(json.dumps(row) + "\n" for row in (HIDDEN, COVERED, CLOSED | {"request": "Delete the studio folder."}, FRONT)))
    meant_all(Namespace(tasks=tasks, out=out, model="socket", name="reader", at_once=2))
    assert [json.loads(line) for line in out.read_text().splitlines()] == [HIDDEN | {"meant": True}, FRONT] and len(asked) == 3 * meant.TIMES
    assert "c\tDelete the studio folder.\tThunderbird, Thunderbird, Files" in capsys.readouterr().out


def test_nothing_is_recorded_before_somebody_has_asked(tmp_path):
    tasks = tmp_path / "tasks.jsonl"
    tasks.write_text("".join(json.dumps(row) + "\n" for row in (HIDDEN | {"meant": True}, COVERED, FRONT)))
    with pytest.raises(SystemExit, match=r"meant\):\nb$"):
        record_all(Namespace(tasks=tasks, runs=tmp_path / "runs"))
    assert not (tmp_path / "runs").exists()
