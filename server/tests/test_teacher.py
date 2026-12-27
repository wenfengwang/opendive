import json
from functools import partial

import numpy as np
import pytest
from closed_loop.tasks import TASKS, Obs
from desktops.voice import RATE, Clip
from sd_server import eventlog
from sd_server.native.format import Click, Codec, Drag, Hover, Press, Scroll, Settings, Status, TypeText
from test_native_format import ByteTokenizer

from desktop_sessions import record, replay
from desktop_sessions.__main__ import good
from teacher import ask, solve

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
