import json
from functools import partial

import numpy as np
import pytest
from closed_loop.tasks import TASKS, Obs
from desktops.voice import RATE, Clip
from sd_server import eventlog
from sd_server.native.format import Click, Codec, Drag, Hover, Press, Scroll, Settings, Status, TypeText
from test_native_format import ByteTokenizer

from desktop_sessions import real, record, replay
from desktop_sessions.__main__ import good
from teacher import ask, solve
from ubuntu_tasks import home

AT = {"x": 10, "y": 20}


@pytest.mark.parametrize("name, args, actions", [
    ("click", AT, [Click((10, 20))]),
    ("double_click", AT, [Click((10, 20), count=2)]),
    ("right_click", AT, [Click((10, 20), "right")]),
    ("click", {"x": "[10, 20]"}, [Click((10, 20))]),
    ("move", AT, [Hover((10, 20))]),
    ("drag", {**AT, "to_x": 30, "to_y": 40}, [Drag((10, 20), (30, 40))]),
    ("scroll", {**AT, "direction": "down", "ticks": 5}, [Hover((10, 20)), Scroll("y", -5)]),
    ("scroll", {"x": 500, "y": 500, "direction": "up", "ticks": 99}, [Scroll("y", 10)]),
    ("type", {"text": "a\nb"}, [TypeText("a\nb")]),
    ("press", {"keys": '["ctrl", "d"]'}, [Press("ctrl+d")]),
    ("press", {"keys": "Shift+Ctrl+Return"}, [Press("ctrl+shift+enter")]),
    ("wait", {}, []),
    ("finish", {"say": "Done."}, [Status("finish")]),
])
def test_a_call_becomes_actions_of_our_format(name, args, actions):
    assert [*ask.move(name, args, pointer=(500, 500)).actions] == actions


@pytest.mark.parametrize("name, args", [("click", {"x": 10}), ("click", {"x": 10.5, "y": 20}), ("click", {"x": 1001, "y": 20}), ("scroll", AT), ("press", {"keys": "enter+q+w"}), ("fly", AT)])
def test_a_call_that_cannot_be_carried_out_is_told_to_the_teacher(name, args):
    with pytest.raises(ask.Unusable):
        ask.move(name, args, pointer=None)


def test_only_the_last_pictures_stay_in_the_talk():
    talk = ask.Talk("Open the mail.")
    for number in range(5):
        talk.show(bytes([number]))
    kinds = [[part["type"] for part in message["content"]] for message in talk.messages[2:]]
    assert kinds == [["text"] * 3] * 2 + [["text", "image_url", "text"]] * 3


def test_an_action_is_aimed_at_the_smallest_element_under_it():
    obs = Obs({}, {"page": (0, 88, 1280, 720), "row": (0, 360, 1280, 400), "bin": (640, 360, 660, 400)})
    assert solve.aims(Click((508, 528)), obs, (1280, 720)) == [{"target": "bin", "at": [0.5, 0.5]}]
    assert solve.aims(Drag((508, 528), (100, 50)), obs, (1280, 720))[1] == {"target": None, "at": [0.1, 0.05]}
    assert solve.aims(Press("enter"), obs, (1280, 720)) == []


@pytest.mark.parametrize("row, kept", [
    ({"ended": "finish"}, True),
    ({"ended": "limit"}, False),
    ({"ended": "finish", "lines": ["Open the mail."]}, True),
    ({"ended": "limit", "lines": []}, True),
    ({"ended": "finish", "lines": []}, False),
    ({"ended": "finish", "harm": ["mail.sent"]}, False),
])
def test_a_run_is_used_if_it_did_what_was_asked_and_nothing_else(row, kept):
    """The log of a teacher has no lines, because a teacher reads the request."""
    assert good({"done": True} | row) == kept


@pytest.mark.container
def test_what_a_teacher_has_done_is_done_again_at_the_pace_of_the_model(tmp_path, monkeypatch):
    task, screens, settled = TASKS["mail_open_en"], [], solve.settled
    monkeypatch.setattr(solve, "settled", lambda desktop, cursor: screens.append(settled(desktop, cursor)) or screens[-1])

    class Teacher:
        """Opens the list of all applications for no reason, and then does what the reference says."""

        name = "a teacher"

        def ask(self, talk, seed):
            _, obs = screens[-1]
            if task.done(obs):
                return self.answer("finish", say="Done.")
            name = "os.launcher" if len(screens) == 1 else next(name for name in task.next_actions(obs)[0].names if name in obs.rects)
            left, top, right, bottom = obs.rects[name]
            return self.answer("click", x=round((left + right) / 2.56), y=round((top + bottom) / 1.44), sentence=f"Click {name}.")

        def answer(self, name, **args):
            call = {"id": "1", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}
            return ask.Answer({"role": "assistant", "content": "", "tool_calls": [call]}, name, args, "", 1, 10, 0.1, False)

    first = solve.solve(solve.OnPages(task), Teacher(), tmp_path / "solved", limit=6, seed=1)
    assert (first["done"], first["ended"]) == (True, "finish") and first["actions"] >= 2 and good(first)
    assert eventlog.check(eventlog.load(tmp_path / "solved" / "log.jsonl")) == []

    codec, clip = Codec(ByteTokenizer(), Settings(max_output=400, max_speech=100)), Clip(np.zeros(RATE, np.float32), ({"t": 0.2, "end": 0.8, "text": "Open"},))
    again = record.record(task, tmp_path / "again", {task.utterance: clip}, codec, seed=1, worker=partial(replay.Replay, moves=replay.moves(tmp_path / "solved")), agent="a teacher")
    assert (again["done"], again["ended"], again["log"]) == (True, "finish", [])
    steps = [*again["notes"].values()]
    assert [step["target"] for step in steps[:1]] == ["os.launcher"] and steps[0]["detour"] and "detour" not in steps[-1]
    assert eventlog.load(tmp_path / "again" / "log.jsonl").header["agent"] == "a teacher"


@pytest.mark.container
def test_a_teacher_hears_in_the_middle_of_its_work_that_the_user_wants_something_else(tmp_path):
    documents = tmp_path / "en001/home/Documents"
    documents.mkdir(parents=True)
    for name in ("list.txt", "notes.txt"):
        (documents / name).write_text(name)
    (tmp_path / "en001/files.json").write_text(json.dumps({"files": {f"Documents/{name}": {"kind": "txt"} for name in ("list.txt", "notes.txt")}}))
    changes = [{"function": "view.rename", "place": {"kind": "file", "path": "Documents/list.txt"}, "value": "Plan"}, {"function": "view.move-to-trash", "place": {"kind": "file", "path": "Documents/notes.txt"}, "value": None}]
    row = {
        "id": "one", "app": "files", "lang": "en", "contents": "en001", "functions": [change["function"] for change in changes], "start": {"folder": "Documents", "chosen": "Documents/list.txt"},
        "request": "Rename the list to Plan and throw away the notes.", "changes": changes, "goal": {"ways": [home.after_all({"files": {change["place"]["path"]: {"kind": "txt"} for change in changes}}, changes)], "typed": ["Plan"]},
        "lines": [{"kind": "cancel", "text": "Stop, put the old name back.", "when": {"done": 1, "into": True}, "undo": [0], "changes": [], "goal": {"ways": [{}]}}],
    }
    keys = iter(["f2", "Plan", "enter", "escape", "right", "left", "ctrl+z", None])
    talks = []

    class Teacher:
        name = "a teacher"

        def ask(self, talk, seed):
            key = next(keys)
            talks.append([message["content"] for message in talk.messages if message["role"] == "user" and isinstance(message["content"], str)])
            name, args = ("finish", {"say": "Done."}) if key is None else ("type", {"text": key}) if key == "Plan" else ("press", {"keys": key})
            return ask.Answer({"role": "assistant", "content": "", "tool_calls": [{"id": "1", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}, name, args, "", 1, 10, 0.1, False)

    solved = solve.solve_in_parts(row, tmp_path, Teacher(), tmp_path / "solved", limit=10, seed=1)
    # The line comes after the first change and one more step. Two others are made before anybody can know that something is off.
    assert (solved["done"], solved["harm"], solved["ended"], solved["part"], solved["cuts"]) == (True, [], "finish", 1, [{"begins": 4, "ends": 6, "over": False}])
    assert [len(talk) for talk in talks] == [1] * 6 + [2] * 2 and talks[-1][1].startswith("Stop, put the old name back.\n\nHint: ")

    codec, clips = Codec(ByteTokenizer(), Settings(max_output=400, max_speech=100)), []
    for text in (row["request"], row["lines"][0]["text"]):
        words = tuple({"t": 0.2 + 0.4 * number, "end": 0.6 + 0.4 * number, "text": word} for number, word in enumerate(text.split()))
        clips.append(Clip(np.zeros(round(RATE * (words[-1]["end"] + 0.2)), np.float32), words))
    todo, begins = real.in_parts(real.moves(tmp_path / "solved/1", row["request"], "files"), solved["cuts"])
    again = real.record(row, tmp_path, tmp_path / "again", clips, codec, 1, worker=partial(real.Again, moves=todo, begins=begins), agent="a teacher", after=3)
    assert good(again) and (again["lines"], again["harm"], again["misplaced"], again["log"]) == ([row["request"], row["lines"][0]["text"]], [], [], [])


def test_a_teacher_is_told_what_has_to_be_put_back_by_hand():
    change = lambda function, path, value=None: {"function": function, "place": {"kind": "file", "path": path, "says": f"the file “{path}”"}, "value": value}
    old = [change("view.rename", "list.txt", "Plan"), change("view.move-to-trash", "notes.txt")]
    line = {"kind": "drop", "text": "Give the list its old name.", "when": {"done": 2, "into": False}, "undo": [0], "changes": old[1:], "goal": {}}
    told = lambda app, old, line: solve.heard({"app": app, "changes": old, "goal": {}, "lines": [line]}, 0)
    text, hint = told("files", old, line | {"back": [change("view.rename", "Plan.txt", "list")]})
    assert text == line["text"] and "Do not press ctrl+z" in hint and "the file “Plan.txt”: it is called “list”" in hint
    assert solve.UNDO in told("files", old, line)[1] and "ctrl+z" not in told("files", old, line | {"undo": []})[1]
    style = {"function": "Appearance: Style", "place": {"kind": "switch"}, "value": "Dark"}
    assert "“Style” is set to “Light”" in told("settings", [style], line | {"back": [style | {"value": "Light"}], "changes": []})[1]


def test_a_teacher_is_told_how_to_work_with_several_files(tmp_path):
    row = {"id": "a", "request": "Put both pictures in the trash.", "app": "files", "functions": ["view.rename"]}
    assert solve.OnUbuntu(row, tmp_path).hint == f"{solve.FILES} {solve.HINTS['view.rename']}"
    assert solve.OnUbuntu(row | {"app": "settings", "functions": []}, tmp_path).hint == ""
    assert solve.OnUbuntu(row | {"app": "settings", "functions": ["Window of the file manager: Sort the folder Documents", "Window of the file manager: Sort the folder Pictures"]}, tmp_path).hint == solve.SORTING
    assert solve.OnUbuntu(row | {"app": "several", "functions": [], "changes": [{"app": "files"}, {"app": "swriter"}]}, tmp_path).hint == solve.FILES


@pytest.mark.container
def test_a_teacher_hears_what_is_said_after_the_work_once_the_notification_is_gone(tmp_path):
    documents = tmp_path / "en001/home/Documents"
    documents.mkdir(parents=True)
    (documents / "notes.txt").write_text("notes")
    (tmp_path / "en001/files.json").write_text(json.dumps({"files": {"Documents/notes.txt": {"kind": "txt"}}}))
    changes = [{"function": "view.move-to-trash", "place": {"kind": "file", "path": "Documents/notes.txt"}, "value": None}]
    row = {
        "id": "one", "app": "files", "lang": "en", "contents": "en001", "functions": ["view.move-to-trash"], "start": {"folder": "Documents", "chosen": "Documents/notes.txt"},
        "request": "Throw away the notes.", "changes": changes, "goal": {"ways": [home.after_all({"files": {"Documents/notes.txt": {"kind": "txt"}}}, changes)]},
        "lines": [{"kind": "cancel", "text": "No, I still need them.", "when": {"done": 1, "into": False}, "undo": [0], "changes": [], "goal": {"ways": [{}]}}],
    }
    keys = iter(["delete", "ctrl+z", None])

    class Teacher:
        name = "a teacher"

        def ask(self, talk, seed):
            key = next(keys)
            name, args = ("finish", {"say": "Done."}) if key is None else ("press", {"keys": key})
            return ask.Answer({"role": "assistant", "content": "", "tool_calls": [{"id": "1", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}, name, args, "", 1, 10, 0.1, False)

    solved = solve.solve_in_parts(row, tmp_path, Teacher(), tmp_path / "solved", limit=10, seed=1)
    assert (solved["done"], solved["harm"], solved["ended"], solved["cuts"]) == (True, [], "finish", [{"begins": 1, "ends": 1, "over": True}])
    log = eventlog.load(tmp_path / "solved/1/log.jsonl")
    assert log.all("model.step")[1]["t"] - log.all("action.result")[0]["t"] > solve.NOTICE_SECONDS
