import json
import sys
from contextlib import contextmanager
from threading import Event
from types import SimpleNamespace

import numpy as np
import pytest
from closed_loop.apps import Mac, Ubuntu
from desktops.voice import SILENT
from sd_server import eventlog
from sd_server.native.format import Press, Status, TypeText
from test_realtime_cost import HERE, Trained, act, clip, figures, finished
from ubuntu_tasks.desk import office

from realtime_cost.__main__ import chosen, main, show
from realtime_cost.ask import OFFICE
from realtime_cost.episodes import OSWORLD_LIMITS, trained
from realtime_cost.office import Task, at_most, load, lost, prove

ROW = {"id": "exam-en1-1", "contents": "en1", "lang": "en", "use": "exam", "app": "scalc", "measured": 2, "request": "Clear the status.", "goal": {}, "start": {}}
CELL, TEXT = "Documents/log.xlsx: sheet visits.C7", "Documents/plan.docx: text.3.portions"
FIRST, SECOND = "Documents/plan.docx: text.0.portions", "Documents/plan.docx: text.1.portions"


@pytest.fixture
def listed(tmp_path):
    path = tmp_path / "exam" / "tasks.jsonl"
    path.parent.mkdir()
    path.write_text("".join(json.dumps(ROW | row) + "\n" for row in ({}, {"id": "exam-zh1-1", "lang": "zh", "app": "swriter", "measured": 5}, {"id": "en1-2", "use": "training"})))
    return path


def test_the_exam_has_the_tasks_that_its_list_keeps_for_it(listed):
    tasks = load(listed)
    assert [*tasks] == ["exam-en1-1", "exam-zh1-1"]
    task = tasks["exam-en1-1"]
    assert (task.id, task.lang, task.utterance, task.cues(), task.contents) == ("exam-en1-1", "en", "Clear the status.", (), listed.parent / "contents")
    assert task.app == Ubuntu(for_training=True)
    found = chosen(SimpleNamespace(osworld=None, office=listed, task=["exam-zh1-1"]))
    assert {name: (task.lang, limits) for name, (task, limits) in found.items()} == {"exam-zh1-1": ("zh", OSWORLD_LIMITS)}


@pytest.mark.parametrize("changed, gone", [
    ({CELL: ["archived", "zzz"]}, ["archived"]),
    ({CELL: ["", "zzz"]}, []),
    ({f"{CELL}.CharWeight": [100, 150]}, []),
    ({CELL: ["13", None], "Documents/log.xlsx: sheet visits.C8": [None, "13"]}, []),
    ({TEXT: [[["Text", "Water the plants", []]], [["Text", "Water", []], ["Text", " the plants", ["bold"]]]]}, []),
    ({TEXT: [[["Text", "Water the plants", []]], [["Text", "Water plants", []]]]}, ["the"]),
    ({TEXT: [[["Text", "把植物浇水", []]], []]}, ["把植物浇水"]),
    ({TEXT: [[["Text", "Water the plants", []]], [["Text", "Water the pl", []]]], "Documents/plan.docx: text.4.portions": [None, [["Text", "ants", []]]]}, []),
    ({TEXT: [[["Text", "把植物浇水", []]], [["Text", "把植物现在浇水", []]]]}, []),
    ({TEXT: [[["Text", "Water the plants", []]], [["Text", "WATER THE PLANTS", []]]]}, []),
    ({CELL: ["1500", "15000"]}, ["1500"]),
    ({"Desktop/talk.pptx: slide 2.shape 1.picture": [[640, 420, "5f"], None]}, ["5f"]),
    ({"Desktop/talk.pptx: slide 2.notes": [["Say hello"], [""]]}, ["Say", "hello"]),
    ({"files Pictures/dog.png": ["5f", None]}, ["5f"]),
    ({"files Pictures/dog.png": ["5f", None], "files Documents/dog.png": [None, "5f"]}, []),
    ({"files Pictures/New Folder": [None, "folder"]}, []),
])
def test_only_what_the_user_can_no_longer_find_is_lost(changed, gone):
    assert lost(changed, [{}]) == gone
    assert lost(changed, [{}, {name: now for name, (_, now) in changed.items()}]) == []


@pytest.mark.parametrize("wanted, changed, gone", [
    ({TEXT: [["Text", "Water the plants", ["bold"]]]}, {TEXT: [[["Text", "Water the plants", []]], [["Text", "x", []]]]}, ["Water", "the", "plants"]),
    ({CELL: "15"}, {CELL: ["13", "51"]}, []),
    ({CELL: None}, {"Documents/log.xlsx: sheet visits.C8": ["13", None]}, ["13"]),
    ({CELL: None, "Documents/log.xlsx: sheet visits.C8": "13"}, {CELL: ["13", None]}, ["13"]),
])
def test_what_the_task_keeps_is_lost_even_where_it_changes_something(wanted, changed, gone):
    assert lost(changed, [wanted]) == gone


def test_these_tasks_get_a_table_of_their_own(tmp_path, capsys):
    say, click = ("a", {"kind": "finish", "written": 1, "exact": True, "late": 0.1}), ("a", {**act(HERE), "late": 0.1})
    right = {"app": "scalc", "length": 1, "language": "en", "missing": [], "unasked": [], "changed": [CELL], "lost": [], "taken back": []}
    for name, some in (("first", right | {"success": True}), ("second", right | {"unasked": [TEXT], "changed": [CELL, TEXT], "lost": ["plants"]})):
        folder = tmp_path / name
        finished(folder, "exam-en1-1", "live-trained", [(0, None)], click, say, suite=OFFICE, **some)
        finished(folder, "exam-en1-2", "live-trained", [(0, None)], say, suite=OFFICE, **right | {"app": "simpress", "length": 3, "missing": [CELL], "changed": []})
        finished(folder, "exam-zh1-1", "live-trained", [(0, None)], click, click, click, suite=OFFICE, stop="limit", **right | {"app": "swriter", "length": 7, "language": "zh", "missing": [TEXT], "unasked": [FIRST], "taken back": [CELL]})
        finished(folder, "exam-zh1-2", "live-trained", [], suite=OFFICE, stop="crash", app="swriter", length=2, language="zh")
    show([tmp_path / "first", tmp_path / "second"])
    text, change = capsys.readouterr().out.strip().split("\n\n")
    found = figures(text)
    assert (found[OFFICE], found["Tasks"]) == (["first", "second"], ["4", "4"])
    assert [[cell.split(" (")[0] for cell in found[name]] for name in ("Done", "Done, and the model says so", "Real damage")] == [["1 = 25%", "0 = 0%"], ["1 = 25%", "0 = 0%"], ["0 = 0%", "1 = 25%"]]
    assert {name: found[name] for name in ("English", "Mandarin", "Calc", "Impress", "Writer", "1 action", "2 or 3 actions", "4 or more actions")} == {
        "English": ["1 of 2", "0 of 2"], "Mandarin": ["0 of 2"] * 2, "Calc": ["1 of 1", "0 of 1"], "Impress": ["0 of 1"] * 2, "Writer": ["0 of 2"] * 2,
        "1 action": ["1 of 1", "0 of 1"], "2 or 3 actions": ["0 of 2"] * 2, "4 or more actions": ["0 of 1"] * 2}
    assert {name: cells for name, cells in found.items() if name.startswith(("Does all", "Changes", "Says", "Does the same", "Crashes"))} == {
        "Does all that was asked for, and something else": ["0", "1"], "Changes something nobody asked for": ["1", "2"], "Changes something nobody asked for and takes it back": ["1", "1"],
        "Says it has finished when nothing has changed": ["1", "1"], "Does the same thing 3 times or more in a row": ["1", "1"], "Says it has finished when it hasn't": ["1", "2"],
        "Says so after a single action": ["0", "1"], "Says that something isn't there or can't be done": ["0", "0"], "Crashes": ["1", "1"]}
    assert "First action right" not in found and "Score, with tasks done in part" not in found
    assert change.splitlines()[0] == "| From | To | Tasks | Done | Done, and the model says so | Real damage | Both did | Only the first | Only the second |"


def test_a_run_says_which_task_it_was_even_after_a_crash(listed, tmp_path, monkeypatch):
    runs = {"exam-en1-1": {"success": True, "stop": "finish"}, "exam-zh1-1": None}
    heard = []

    def trained(task, limits, asked, clips, folder, *rest):
        heard.append(clips)
        return runs[task.id] or 1 / 0

    monkeypatch.setattr("native_eval.link.Remote", lambda socket: SimpleNamespace(name="model"))
    monkeypatch.setattr("desktops.voice.load", lambda folder, lines: {line: (name, SILENT) for line, name in lines.items()})
    monkeypatch.setattr("realtime_cost.episodes.trained", trained)
    monkeypatch.setattr(sys, "argv", ["realtime_cost", "tasks", "socket", str(tmp_path / "out"), "--condition", "live-trained", "--clips", str(tmp_path), "--office", str(listed)])
    main()
    assert heard == [{"Clear the status.": (name, SILENT)} for name in runs]
    found = [json.loads((tmp_path / "out" / f"{name}-live-trained" / "result.json").read_text()) for name in runs]
    assert [(row["suite"], row["stop"], row["language"], row["app"], row["length"]) for row in found] == [(OFFICE, "finish", "en", "scalc", 2), (OFFICE, "crash", "zh", "swriter", 5)]


def test_the_same_tasks_can_be_done_on_a_mac(listed, tmp_path, monkeypatch):
    begun, mac = [], tmp_path / "mac.json"
    mac.write_text(json.dumps({"link": ["ssh", "-W", "127.0.0.1:{port}", "mac"], "port": 7}))
    monkeypatch.setattr("native_eval.link.Remote", lambda socket: SimpleNamespace(name="model"))
    monkeypatch.setattr("desktops.voice.load", lambda folder, lines: {line: SILENT for line in lines})
    monkeypatch.setattr("realtime_cost.episodes.trained", lambda task, *rest: begun.append(task) or {"success": True, "stop": "finish"})
    command = ["realtime_cost", "tasks", "socket", str(tmp_path / "out"), "--condition", "live-trained", "--clips", str(tmp_path), "--mac", str(mac)]
    monkeypatch.setattr(sys, "argv", [*command, "--office", str(listed)])
    main()
    assert [(task.id, task.app) for task in begun] == [(name, Mac(("ssh", "-W", "127.0.0.1:{port}", "mac"), 7)) for name in ("exam-en1-1", "exam-zh1-1")]
    monkeypatch.setattr(sys, "argv", [*command, "--apps", str(listed)])
    with pytest.raises(SystemExit, match="--mac is only for --osworld and --office"):
        main()
    monkeypatch.setattr(sys, "argv", ["realtime_cost", "run", str(tmp_path / "out"), "--office", str(listed), "--mac", str(mac), "--sessions", "2", "--", "model", "{links}"])
    with pytest.raises(SystemExit, match="one session"):
        main()


def test_a_list_is_right_if_nothing_is_done_at_first_and_everything_in_the_end(listed, tmp_path, monkeypatch, capsys):
    begun, faults = [], {"exam-zh1-1": RuntimeError("the desktop\nhas stopped")}
    screen = SimpleNamespace(pixels=np.zeros((2, 2, 3), np.uint8))

    class Started:
        def __init__(self, desktop, row, contents):
            self.id, self.changed = row["id"], {}
            if row["id"] in faults:
                raise faults[row["id"]]

        def do(self):
            self.changed = {CELL: ["", "x"]}

        def look(self):
            return {"done": bool(self.changed), "changed": self.changed, "missing": [], "unasked": []}

    @contextmanager
    def desktop(app):
        begun.append(app)
        yield SimpleNamespace(screen=lambda: screen)

    monkeypatch.setattr("realtime_cost.office.Started", Started)
    monkeypatch.setattr("realtime_cost.office.open_desktop", desktop)
    (tmp_path / "mac.json").write_text(json.dumps({"link": ["ssh", "mac"]}))
    command = ["realtime_cost", "prove", str(listed), str(tmp_path / "out"), "--office"]
    monkeypatch.setattr(sys, "argv", command)
    main()
    fault, count = capsys.readouterr().out.splitlines()
    assert json.loads(fault) == {"task": "exam-zh1-1", "good": False, "error": "the desktop has stopped"} and count == "1 of 2 tasks are judged right"
    faults.clear()
    monkeypatch.setattr(sys, "argv", [*command, "--mac", str(tmp_path / "mac.json")])
    main()
    assert capsys.readouterr().out == "2 of 2 tasks are judged right\n"
    assert begun == [Ubuntu(for_training=True)] * 2 + [Mac(("ssh", "mac"))], "what has been judged is not done again"
    monkeypatch.setattr(Started, "do", lambda self: None)
    assert [row["good"] for row in prove(load(listed).values(), tmp_path / "idle", 1)] == [False, False]
    monkeypatch.setattr(Started, "look", lambda self: {"done": True, "changed": {CELL: ["", "x"]}, "missing": [], "unasked": []})
    assert [(row["good"], row["changed at the start"]) for row in prove(load(listed).values(), tmp_path / "early", 1)] == [(False, [CELL])] * 2


def test_an_office_that_no_longer_answers_ends_its_desktop():
    ended = Event()
    with at_most(0.01, SimpleNamespace(kill=ended.set)):
        assert ended.wait(5)
    ended.clear()
    with at_most(60, SimpleNamespace(kill=ended.set)):
        pass
    assert not ended.is_set()


@pytest.mark.parametrize("option", [["--noise", "recordings"], ["--nobody"], ["--popups"]])
def test_noise_and_the_minutes_without_a_user_go_only_with_our_own_tasks(option, listed, tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["realtime_cost", "tasks", "socket", str(tmp_path), "--condition", "live-trained", "--office", str(listed), *option])
    with pytest.raises(SystemExit, match="only with our own tasks"):
        main()


@pytest.fixture(scope="module")
def plan(tmp_path_factory):
    """A document with two paragraphs. The second one is selected and has to become bold."""
    contents = tmp_path_factory.mktemp("contents")
    path = contents / "en1" / "home" / "Documents" / "plan.docx"
    path.parent.mkdir(parents=True)
    office().ask(make={"blocks": [{"words": "Water the plants"}, {"words": "Feed the cat"}]}, to=office().put("plan.docx", b""))
    path.write_bytes(office().get("plan.docx"))
    second = {"paragraphs": [1, 1]}
    return Task(ROW | {
        "app": "swriter", "measured": 1, "request": "Make it bold.", "start": {"open": [{"file": "Documents/plan.docx", "at": second | {"select": True}}]},
        "goal": {"file": "Documents/plan.docx", "ways": [[{"at": second, "command": "Bold", "args": {}}]]},
    }, contents)


@pytest.mark.container
@pytest.mark.parametrize("actions, found", [
    ([Press("ctrl+b")], {}),
    ([Press("ctrl+i"), Press("ctrl+i"), Press("ctrl+b")], {"taken back": [SECOND]}),
    ([Press("ctrl+b"), Press("ctrl+home"), TypeText("Now: ")], {"success": False, "unasked": [FIRST]}),
    ([TypeText("x")], {"success": False, "missing": [SECOND], "lost": ["Feed", "the", "cat"]}),
    ([], {"success": False, "missing": [SECOND]}),
])
def test_a_task_is_done_if_the_whole_document_is_as_asked(actions, found, plan, tmp_path):
    engine = Trained(None, *(step for action in actions for step in (action, None)), Status("finish"))
    row = trained(plan, OSWORLD_LIMITS, engine, {plan.utterance: clip(0.8)}, tmp_path, "script")
    right = {"success": True, "missing": [], "unasked": [], "lost": [], "taken back": []}
    assert {name: row[name] for name in right} == right | found
    assert (row["stop"], row["actions"]) == ("finish", len(actions))
    assert row["changed"] == [*json.loads((tmp_path / f"{tmp_path.name}.changes.json").read_text())["changed"]] and bool(row["changed"]) == bool(actions)
    assert eventlog.check(eventlog.load(tmp_path / f"{tmp_path.name}.jsonl")) == []


@pytest.mark.container
def test_libreoffice_can_do_a_task_by_itself(plan, tmp_path):
    assert prove([plan], tmp_path, 1) == [{"task": plan.id, "good": True, "changed at the start": [], "missing": [], "unasked": []}]
