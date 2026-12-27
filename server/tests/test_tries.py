import json
from pathlib import Path

import numpy as np
import pytest
from realtime_cost.__main__ import show
from sd_server import eventlog
from sd_server.native.format import Click, Reply, Settings, Status
from sd_server.native.realtime import Sampling
from sd_server.native.session_file import Source, check, read_audio, write
from sd_server.native.stream import Step
from test_desktop_sessions import codec, ran  # noqa: F401
from test_realtime_cost import figures

from desktop_sessions import tries
from desktop_sessions.tries import Try, Way, session, summary

UNIT = 16_000
MODEL = Source("A model", "abc", "Apache-2.0", "all actions")


@pytest.mark.parametrize("name, sampling", [("greedy", None), ("t1", Sampling(1.0, 0)), ("t0.7", Sampling(0.7, 0)), ("t1d2", Sampling(1.0, 2))])
def test_how_the_model_decides(name, sampling):
    assert Way(name, 1).sampling == sampling


def test_every_task_is_tried_once_in_every_way_before_any_is_tried_again():
    todo = tries.tries([{"id": "a"}, {"id": "b"}], [Way("greedy", 1), Way("t1", 2)])
    assert [each.name for each in todo] == ["a--greedy-0", "a--t1-0", "b--greedy-0", "b--t1-0", "a--t1-1", "b--t1-1"]


def test_how_often_it_was_right():
    row = lambda task, way, right: {"task": task, "way": way, "success": right, "stop": "finish"}
    rows = [row("a", "greedy", True), *(row(*each) for each in [("a", "t1", True), ("a", "t1", False), ("b", "t1", True), ("b", "t1", True), ("c", "t1", False), ("c", "t1", False)])]
    assert summary(rows).splitlines() == [
        "greedy: right in 1 of 1 tries, 0 times it said that it was done and it wasn't. Of 1 tasks, 1 always, 0 sometimes and 0 never",
        "t1: right in 3 of 6 tries, 3 times it said that it was done and it wasn't. Of 3 tasks, 1 always, 1 sometimes and 1 never"]


class Model:
    """Clicks beside a button, writes something in a wrong form, clicks again and ends the task."""

    name, settings = "a model", Settings()
    steps = [Step(Reply(), "<|listen|>", None, (-0.1,)), Step(Reply(action=Click((100, 100))), "click", None, (-0.5, -0.25)), Step(Reply(), "clic", "no action"),
             Step(Reply(action=Click((120, 100))), "click", "too much", (-1.123456,)), Step(Reply(), "", None), Step(Reply(action=Status("finish")), "done", None), Step(Reply(), "", None)]

    def start(self, sampling):
        self.sampling, self.left = sampling, iter(self.steps)

    def step(self, sound, screen, result, send, only_listen):
        return next(self.left)


def try_it(monkeypatch, run, clips, out, way=Way("t1", 1)):
    """The run of the other tests, as if this model had made it."""
    row = {"id": "made-1", "request": "Click.", "lang": "en", "app": "scalc", "functions": ["Bold"], "begins": "shown", "sources": {}, "start": {"dock": ["a.desktop"]}}

    def trained(task, limits, engine, said, folder, agent, turn):
        engine.start()
        for number in range(len(Model.steps)):
            engine.step(np.full(UNIT, number / 100, np.float32), None, None, None)
        for path in run.iterdir():
            (folder / {"log.jsonl": f"{folder.name}.jsonl"}.get(path.name, f"screen-{path.name}")).write_bytes(path.read_bytes())
        log = folder / f"{folder.name}.jsonl"
        steps = iter(Model.steps)
        lines = [json.loads(line) for line in log.read_text().splitlines()]
        for line in lines:
            if line.get("event") == "model.step":
                step = next(steps)
                line |= {"wrote": step.wrote} | ({"problem": step.problem} if step.problem else {})
        log.write_text("".join(json.dumps(line) + "\n" for line in lines))
        return {"success": False, "missing": ["bold"], "unasked": [], "lost": [], "taken back": None, "stop": "finish", "actions": 2}

    monkeypatch.setattr(tries, "trained", trained)
    each, engine = Try(row, way, 0), Model()
    return row, tries.attempt(each, engine, None, out, Path(), clips, 1), engine


def test_a_try_becomes_a_session_with_all_that_the_model_wrote_and_nobody_learns_it(ran, codec, tmp_path, monkeypatch):  # noqa: F811
    run, clips = ran
    row, result, engine = try_it(monkeypatch, run, clips, tmp_path / "tries")
    assert engine.sampling == Sampling(1.0, 0) and result["success"] is False and result["run"] == "made-1--t1-0"
    out = session(tmp_path / "tries/made-1--t1-0", "alone", clips, tmp_path, {"made-1": row}, MODEL)
    assert (out.id, out.split, {unit.learn for unit in out.units}) == ("alone-made-1--t1-0", "train", {False})
    # What went out counts, whatever the model wrote.
    assert [unit.reply for unit in out.units] == [step.reply for step in Model.steps]
    assert [(unit.info["wrote"], unit.info.get("problem"), unit.info.get("odds")) for unit in out.units[1:4]] == [("click", None, [-0.5, -0.25]), ("clic", "no action", None), ("click", "too much", [-1.12346])]
    assert out.info | {"way": "t1", "try": 0, "done": False, "end": "finish", "missing": ["bold"], "taken back": None, "pointer": False, "dock": ["a.desktop"]} == out.info and MODEL in out.sources
    write(tmp_path / "alone.jsonl", [out])
    assert check([tmp_path / "alone.jsonl"], codec) == []
    assert [round(float(part.mean()), 2) for part in read_audio(out, tmp_path)] == [number / 100 for number in range(7)]


def test_a_try_that_is_there_is_not_made_again_and_waits_for_no_model(ran, tmp_path, monkeypatch):  # noqa: F811
    first = try_it(monkeypatch, *ran, tmp_path / "tries")[1]
    monkeypatch.setattr(tries, "trained", lambda *given, **more: pytest.fail("tried again"))
    again, options = Try({"id": "made-1", "request": "Click."}, Way("t1", 1), 0), {"out": tmp_path / "tries", "worlds": Path(), "clips": ran[1], "seed": 1}
    assert tries.attempt(again, Model(), None, **options) == first
    assert tries.run([again], [str(tmp_path / "no-model.sock")], 1, **options) == [first]


def test_a_try_that_breaks_off_leaves_no_result(ran, tmp_path, monkeypatch):  # noqa: F811
    def trained(*given, **more):
        raise RuntimeError("the desktop is gone")

    monkeypatch.setattr(tries, "trained", trained)
    row = tries.attempt(Try({"id": "made-1", "request": "Click."}, Way("greedy", 1), 0), Model(), None, tmp_path / "tries", Path(), ran[1], 1)
    assert "the desktop is gone" in row["error"] and not (tmp_path / "tries/made-1--greedy-0/result.json").exists()


def test_the_first_choices_of_two_models_can_be_compared_in_the_table_of_the_exams(tmp_path, monkeypatch, capsys):
    right = {"success": True, "stop": "finish", "actions": 1, "missing": [], "unasked": [], "changed": ["files a.txt"], "lost": [], "taken back": []}
    wrong = right | {"success": False, "missing": ["files a.txt"], "changed": []}
    rows = [{"id": name, "request": name, "lang": lang, "app": app, "steps": steps, "sources": {}} for name, lang, app, steps in [("one", "en", "files", 1), ("two", "zh", "browser", 3), ("three", "en", "several", 9)]]
    monkeypatch.setattr(tries, "spoken", lambda row, clips: ({"words": [{"t": 0, "end": 1, "text": row["request"]}]}, np.zeros(UNIT, "<i2")))
    monkeypatch.setattr(tries, "later", lambda clip, dice: clip)
    for model, ends in (("first", [right, wrong, wrong]), ("second", [right, right, wrong])):
        for row, end in zip(rows, ends):
            for way in (Way("greedy", 1), Way("t1", 1)):
                def trained(task, limits, engine, said, folder, agent, turn, end=end, way=way):
                    engine.start()
                    engine.step(np.zeros(UNIT, np.float32), None, None, None)
                    log = eventlog.Recorder(folder / f"{folder.name}.jsonl", episode="1", task=task.id, agent=agent, err=0.01)
                    log.write("end", 1.0, reason="finished")
                    log.close()
                    return end if way.name == "greedy" else wrong

                monkeypatch.setattr(tries, "trained", trained)
                tries.attempt(Try(row, way, 0), Model(), None, tmp_path / model, Path(), Path(), 1)
    show([tmp_path / "first", tmp_path / "second"])
    text, change = capsys.readouterr().out.strip().split("\n\n")
    found = figures(text)
    assert (found["Ubuntu desktop"], found["Tasks"]) == (["first", "second"], ["3", "3"])
    assert [found[name] for name in ("File manager", "Settings of the web browser", "Two programs", "Mandarin")] == [["1 of 1"] * 2, ["0 of 1", "1 of 1"], ["0 of 1"] * 2, ["0 of 1", "1 of 1"]]
    assert found["Says it has finished when it hasn't"] == ["2", "1"] and change.splitlines()[-1].startswith("| first | second | 3 | +33.3 points")
