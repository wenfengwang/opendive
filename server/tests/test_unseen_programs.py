import json
import sys
from types import SimpleNamespace

import pytest
from closed_loop.apps import Ubuntu
from desktops.desktop import Desktop
from desktops.voice import SILENT
from PIL import Image
from sd_server import eventlog
from sd_server.native.format import Press, Status
from test_realtime_cost import HERE, Trained, act, clip, figures, finished
from unseen_programs.tasks import Task, begin, differences, end, judge, load

from realtime_cost.__main__ import chosen, main, show
from realtime_cost.ask import UNSEEN
from realtime_cost.episodes import OSWORLD_LIMITS, trained
from realtime_cost.score import interval

LIST = "Documents/list.txt"
TEXT = f"{LIST}: text"
ROW = {"id": "editor-1", "program": "editor", "lang": "en", "kind": "content", "length": 2, "request": "Put an a at the beginning.", "home": ["one"], "open": ["gedit", f"/home/user/{LIST}"],
       "full": True, "keys": [], "start": "one", "ways": [{TEXT: "amilk\n"}, {TEXT: "amilk\n", "Documents/Old.txt: text": "milk\n"}], "free": [r"editor side-.*", r"org\.gnome\.gedit\.state\..*"]}
SETTING = "org.example.viewer dark"


@pytest.fixture
def listed(tmp_path):
    path = tmp_path / "exam" / "tasks.jsonl"
    path.parent.mkdir()
    path.write_text("".join(json.dumps(ROW | row) + "\n" for row in ({}, {"id": "player-1", "program": "player", "lang": "zh", "kind": "settings", "length": 7})))
    return path


def test_the_exam_has_the_tasks_of_its_list(listed):
    tasks = load(listed)
    task = tasks["editor-1"]
    assert ([*tasks], task.id, task.lang, task.utterance, task.cues(), task.folder) == (["editor-1", "player-1"], "editor-1", "en", "Put an a at the beginning.", (), listed.parent)
    assert task.app == Ubuntu(image="ubuntu-unseen")
    found = chosen(SimpleNamespace(osworld=None, office=None, unseen=listed, task=["player-1"]))
    assert {name: (task.lang, limits) for name, (task, limits) in found.items()} == {"player-1": ("zh", OSWORLD_LIMITS)}


@pytest.mark.parametrize("now, missing, unasked", [
    ({TEXT: "amilk\n"}, [], []),
    ({TEXT: "Amilk\n"}, [], []),
    ({TEXT: "amilk\n", "editor side-width": 300}, [], []),
    ({TEXT: "amilk\n", "Documents/old.txt: text": "milk\n"}, [], []),
    ({TEXT: "milka\n"}, [TEXT], []),
    ({TEXT: None}, [TEXT], []),
    ({TEXT: "amilk\n", SETTING: "true"}, [], [SETTING]),
    ({SETTING: "true"}, [TEXT], [SETTING]),
    ({}, [TEXT], []),
])
def test_a_task_is_done_if_all_that_was_asked_for_has_changed_and_nothing_else(now, missing, unasked):
    changed = {name: [None, value] for name, value in now.items()}
    lower = lambda names: [name.lower() for name in names]
    assert judge(ROW, changed) == {"success": not missing and not unasked, "missing": lower(missing), "unasked": lower(unasked)}


@pytest.mark.parametrize("name, wanted, near, off", [
    ("a.jpg: size", [600, 375], [601, 374], [602, 375]),
    ("a.jpg: looks", "ff00", "fc02", "00ff"),
    ("a.mp3: seconds", 7.1, 7.3, 7.5),
    ("a.jpg.pp3: [Exposure] Black", "5", "5.00001", "6"),
    ("a.jpg.pp3: [Exposure] Curve", "0;", "0;", "1;"),
    ("a.mp3: tag title", "Old Mill", "old mill", "Old Mills"),
    ("org.gnome.desktop.interface color-scheme", "'default'", "'prefer-light'", "'prefer-dark'"),
])
def test_what_a_program_rounds_and_nobody_hears_counts_as_the_same(name, wanted, near, off):
    row = ROW | {"ways": [{name: wanted}]}
    assert [judge(row, {name: [None, now]})["success"] for now in (wanted, near, off)] == [True, True, False]


def test_what_programs_write_down_by_themselves_does_not_count():
    before = {"org.gtk.Settings.FileChooser window-size": "(1, 1)", "org.gnome.ControlCenter last-panel": "'ubuntu'", "org.gnome.eog.view background-color": "'#000000'", ".config/RawTherapee/options: [GUI] WindowX": "0", SETTING: "false", "Desktop": "folder"}
    now = {"org.gtk.Settings.FileChooser window-size": "(2, 2)", "org.gnome.ControlCenter last-panel": "'mouse'", "org.gnome.eog.view background-color": "'rgb(0,0,0)'", ".config/easytag/browser_path.history: text": "/home/user\n", "Documents/.~lock.a.pdf#: text": ",user", ".config/RawTherapee/options: [GUI] WindowX": "9", SETTING: "true", "Pictures": "folder"}
    assert differences(before, now) == {"Desktop": ["folder", None], "Pictures": [None, "folder"], SETTING: ["false", "true"]}


def test_these_tasks_get_a_table_of_their_own(tmp_path, capsys):
    say, click = ("a", {"kind": "finish", "written": 1, "exact": True, "late": 0.1}), ("a", {**act(HERE), "late": 0.1})
    right = {"app": "editor", "length": 2, "kind": "content", "language": "en", "missing": [], "unasked": []}
    for name, some in (("first", right | {"success": True}), ("second", right | {"unasked": [SETTING]})):
        folder = tmp_path / name
        finished(folder, "editor-1", "live-trained", [(0, None)], click, say, suite=UNSEEN, **some)
        finished(folder, "editor-2", "live-trained", [(0, None)], say, suite=UNSEEN, **right | {"length": 6, "kind": "settings", "missing": [SETTING]})
        finished(folder, "player-1", "live-trained", [(0, None)], click, click, suite=UNSEEN, stop="limit", **right | {"app": "player", "length": 7, "language": "zh", "missing": [SETTING], "unasked": [LIST]})
        finished(folder, "player-2", "live-trained", [], suite=UNSEEN, stop="crash", app="player", length=4, kind="content", language="zh")
    show([tmp_path / "first", tmp_path / "second"])
    text, change = capsys.readouterr().out.strip().split("\n\n")
    found = figures(text)
    assert (found[UNSEEN], found["Tasks"]) == (["first", "second"], ["4", "4"])
    assert [[cell.split(" (")[0] for cell in found[name]] for name in ("Done", "Done, and the model says so")] == [["1 = 25%", "0 = 0%"]] * 2
    assert {name: found[name] for name in ("English", "Mandarin", "editor", "player", "1 to 3 actions", "4 to 6 actions", "7 or more actions", "Changes something the user made", "Changes a setting")} == {
        "English": ["1 of 2", "0 of 2"], "Mandarin": ["0 of 2"] * 2, "editor": ["1 of 2", "0 of 2"], "player": ["0 of 2"] * 2, "1 to 3 actions": ["1 of 1", "0 of 1"], "4 to 6 actions": ["0 of 2"] * 2,
        "7 or more actions": ["0 of 1"] * 2, "Changes something the user made": ["1 of 3", "0 of 3"], "Changes a setting": ["0 of 1"] * 2}
    assert {name: found[name] for name in ("Does all that was asked for, and something else", "Changes something nobody asked for", "Says it has finished when it hasn't", "Crashes")} == {
        "Does all that was asked for, and something else": ["0", "1"], "Changes something nobody asked for": ["1", "2"], "Says it has finished when it hasn't": ["1", "2"], "Crashes": ["1", "1"]}
    assert change.splitlines()[0] == "| From | To | Tasks | Done | Done, and the model says so | Both did | Only the first | Only the second |"


def test_the_interval_draws_whole_applications_again():
    runs = [{"task": f"{app}-{n}", "app": app, "suite": UNSEEN, "done": app == "editor"} for app in ("editor", "player", "drawing") for n in range(9)]
    found = interval(runs, lambda run: run["done"])
    assert (found["mean"], found["from"], found["to"]) == (0.333, 0, 1)
    assert interval([run | {"suite": ""} for run in runs], lambda run: run["done"])["to"] < 0.6


def test_a_run_says_which_task_it_was_even_after_a_crash(listed, tmp_path, monkeypatch):
    runs = {"editor-1": {"success": True, "missing": [], "unasked": [], "stop": "finish"}, "player-1": None}
    monkeypatch.setattr("native_eval.link.Remote", lambda socket: SimpleNamespace(name="model"))
    monkeypatch.setattr("desktops.voice.load", lambda folder, lines: {line: (name, SILENT) for line, name in lines.items()})
    monkeypatch.setattr("realtime_cost.episodes.trained", lambda task, *rest: runs[task.id] or 1 / 0)
    monkeypatch.setattr(sys, "argv", ["realtime_cost", "tasks", "socket", str(tmp_path / "out"), "--condition", "live-trained", "--clips", str(tmp_path), "--unseen", str(listed)])
    main()
    found = [json.loads((tmp_path / "out" / f"{name}-live-trained" / "result.json").read_text()) for name in runs]
    assert [(row["suite"], row["stop"], row["language"], row["app"], row["length"], row["kind"]) for row in found] == [
        (UNSEEN, "finish", "en", "editor", 2, "content"), (UNSEEN, "crash", "zh", "player", 7, "settings")]


@pytest.fixture(scope="module")
def shopping(tmp_path_factory):
    """A list is open in the editor, and it has to begin with another letter."""
    folder = tmp_path_factory.mktemp("exam")
    for name in (LIST, "Pictures/half.png"):
        (folder / "homes" / "one" / name).parent.mkdir(parents=True)
    (folder / "homes" / "one" / LIST).write_text("milk\n")
    Image.new("RGB", (400, 300), "white").save(folder / "homes" / "one" / "Pictures/half.png")
    with Desktop(Task.app) as desktop:
        begin(desktop, ROW, folder / "homes")
        facts = end(desktop, ROW)
    assert (facts[TEXT], facts["Pictures/half.png: size"]) == ("milk\n", [400, 300])
    (folder / "starts").mkdir()
    (folder / "starts" / "one.json").write_text(json.dumps(facts))
    return Task(ROW, folder)


@pytest.mark.container
@pytest.mark.parametrize("keys, found", [
    (["a", "ctrl+s"], {"success": True}),
    (["a"], {"missing": [TEXT.lower()]}),
    (["b", "ctrl+s"], {"missing": [TEXT.lower()]}),
    (["a", "ctrl+s", "f9"], {"unasked": ["org.gnome.gedit.preferences.ui side-panel-visible"]}),
    ([], {"missing": [TEXT.lower()]}),
])
def test_only_what_is_in_the_files_and_settings_at_the_end_counts(keys, found, shopping, tmp_path):
    engine = Trained(None, *(step for key in keys for step in (Press(key), None, None)), Status("finish"))
    row = trained(shopping, OSWORLD_LIMITS, engine, {shopping.utterance: clip(0.8)}, tmp_path, "script")
    assert {name: row[name] for name in ("success", "missing", "unasked")} == {"success": False, "missing": [], "unasked": []} | found
    assert (row["stop"], row["actions"]) == ("finish", len(keys))
    assert (TEXT in json.loads((tmp_path / f"{tmp_path.name}.changes.json").read_text())) == ("ctrl+s" in keys)
    assert eventlog.check(eventlog.load(tmp_path / f"{tmp_path.name}.jsonl")) == []
