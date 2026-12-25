import json
import threading
from pathlib import Path

import pytest

from sd_server import eventlog

EXAMPLES = Path(__file__).parents[2] / "docs/design/event-log"
NAMES = ["click-before-hearing", "correction-zh", "stop-while-typing", "work-while-listening"]


def example(name):
    return eventlog.load(EXAMPLES / f"{name}.jsonl")


def find(episode, event, **fields):
    return next(e for e in episode.all(event) if fields.items() <= e.items())


def recorder(path):
    return eventlog.Recorder(path, episode="e1", task="t1", agent="nothing", err=0.002)


def test_every_example_is_complete_and_consistent():
    assert sorted(p.stem for p in EXAMPLES.glob("*.jsonl")) == NAMES
    assert {name: eventlog.check(example(name)) for name in NAMES} == dict.fromkeys(NAMES, [])


def test_the_log_shows_how_long_stopping_took():
    episode = example("stop-while-typing")
    stop, action = find(episode, "user.word", text="Stop"), episode.actions()["cmd_1"]
    assert action["finished"]["status"] == "interrupted"
    assert action["finished"]["t"] - stop["end"] == pytest.approx(0.573, abs=0.001)
    assert [s["value"] for s in episode.all("state")][-1]["note"] != action["requested"]["command"]["text"]


def test_the_log_shows_what_the_model_had_heard():
    episode = example("click-before-hearing")
    asked = episode.actions()["cmd_1"]["requested"]
    step = find(episode, "model.step", id=asked["step"])
    heard = [w["text"] for w in episode.all("user.word") if w["end"] <= step["audio"][1]]
    said = [w["text"] for w in episode.all("user.word") if w["end"] <= asked["t"]]
    assert (heard, said) == (["Delete", "this", "draft"], ["Delete", "this", "draft", "No"])


def test_recorder_writes_whole_lines_from_many_threads(tmp_path):
    log = recorder(tmp_path / "log.jsonl")

    def write(k):
        for i in range(200):
            log.write("screen", log.now(), id=1000 * k + i)

    threads = [threading.Thread(target=write, args=(k,)) for k in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    log.write("end", log.now(), reason="finished")
    log.close()
    episode = eventlog.load(tmp_path / "log.jsonl")
    assert len(episode.all("screen")) == 1600
    assert eventlog.check(episode) == []
    assert (episode.header["agent"], episode.events[0]["err"]) == ("nothing", 0.002)


def test_recorder_refuses_incomplete_events_and_existing_logs(tmp_path):
    log = recorder(tmp_path / "log.jsonl")
    with pytest.raises(ValueError, match="action.finished needs status"):
        log.write("action.finished", 1.0, action="cmd_1")
    with pytest.raises(KeyError):
        log.write("action.begun", 1.0, action="cmd_1")
    with pytest.raises(ValueError):
        log.write("state", 1.0, value={"x": float("nan")})
    with pytest.raises(FileExistsError):
        recorder(tmp_path / "log.jsonl")


def test_load_sorts_by_time_and_drops_a_line_cut_off_by_a_crash(tmp_path):
    lines = [{"format": eventlog.FORMAT, "err": 0.002}, {"event": "screen", "t": 2.0, "id": 2, "err": 0.01}, {"event": "screen", "t": 1.0, "id": 1}]
    path = tmp_path / "log.jsonl"
    path.write_text("".join(json.dumps(x) + "\n" for x in lines) + '{"event": "scr')
    episode = eventlog.load(path)
    assert [(e["id"], e["err"]) for e in episode.events] == [(1, 0.002), (2, 0.01)]
    assert eventlog.check(episode) == ["expected one end event with a known reason, found none"]


def test_load_refuses_another_format(tmp_path):
    (tmp_path / "log.jsonl").write_text('{"format": "opendive-events/0", "err": 0}\n')
    with pytest.raises(ValueError, match="opendive-events/1"):
        eventlog.load(tmp_path / "log.jsonl")


@pytest.mark.parametrize(("event", "match", "change", "problem"), [
    ("end", {}, {"reason": "tired"}, "expected one end event with a known reason, found ['tired']"),
    ("user.word", {"text": "Stop"}, {"end": 6.0}, "user.word at 6.24 ends before it starts"),
    ("screen", {"id": 3}, {"id": 2}, "screen 2 is logged 2 times"),
    ("model.speech", {}, {"step": 99}, "model.speech at 8.27 names step 99, which is not logged"),
    ("model.step", {"id": 4}, {"audio": [3.0, 4.5]}, "step 4 was given audio from after it began"),
    ("model.step", {"id": 5}, {"screens": [4]}, "step 5 was given screen 4 before it existed"),
    ("model.step", {"id": 8}, {"results": ["cmd_9"]}, "step 8 was given the result of cmd_9, which is not logged"),
    ("model.step", {"id": 7}, {"results": ["cmd_1"]}, "step 7 was given the result of cmd_1 before it existed"),
    ("model.speech", {}, {"t": 7.9}, "model.speech at 7.9 comes before step 8 began"),
    ("action.requested", {}, {"t": 3.9}, "action.requested at 3.9 comes before step 4 began"),
    ("action.sent", {}, {"t": 4.6}, "cmd_1 has sent earlier than requested"),
    ("action.received", {}, {"event": "ignored"}, "cmd_1 has started without received"),
    ("action.started", {}, {"event": "ignored"}, "cmd_1 interrupted without started"),
    ("action.started", {}, {"t": 7.9}, "cmd_1 has finished earlier than started"),
    ("action.finished", {}, {"status": "skipped"}, "cmd_1 was skipped after it started"),
    ("action.finished", {}, {"status": "done"}, "cmd_1 finished with unknown status done"),
    ("cancel.received", {}, {"t": 7.1}, "cmd_1 has cancel.received earlier than cancel.sent"),
])
def test_check_reports_what_is_wrong(event, match, change, problem):
    episode = example("stop-while-typing")
    find(episode, event, **match).update(change)
    assert problem in eventlog.check(episode)


def test_the_model_can_say_only_that_it_is_done_or_that_it_cannot_be():
    episode = example("work-while-listening")
    said = find(episode, "model.status", status="finish")
    said["status"] = "impossible"
    assert eventlog.check(episode) == []
    said["status"] = "succeeded"
    assert eventlog.check(episode) == ["model.status at 6.201 has unknown status succeeded"]


def test_a_stopped_drag_is_put_back_after_it_started_and_before_it_finished():
    episode = example("stop-while-typing")
    started, finished = find(episode, "action.started"), find(episode, "action.finished")
    back = {**finished, "event": "action.put_back", "at": [412, 300]}
    episode.events.append(back)
    assert eventlog.check(episode) == []
    back["t"] = started["t"] - 1
    assert eventlog.check(episode) == ["cmd_1 has put_back earlier than started"]
    back["t"] = finished["t"] + 1
    assert eventlog.check(episode) == ["cmd_1 has finished earlier than put_back"]
    back["t"], finished["status"] = finished["t"], "succeeded"
    assert eventlog.check(episode) == ["cmd_1 succeeded although it was put back"]


def test_check_names_missing_fields():
    episode = example("stop-while-typing")
    del find(episode, "action.requested")["command"]
    assert eventlog.check(episode) == ["action.requested at 4.671 lacks command"]


def test_times_closer_than_their_errors_are_not_out_of_order():
    episode = example("stop-while-typing")
    sent, requested = find(episode, "action.sent"), find(episode, "action.requested")
    sent["t"] = requested["t"] - 0.0039
    assert eventlog.check(episode) == []
    sent["t"] = requested["t"] - 0.0041
    assert eventlog.check(episode) == ["cmd_1 has sent earlier than requested"]


def test_clock_offset_bound_holds_when_one_direction_is_slower():
    true = 5000.0
    exchanges = [(t, t + there + true, t + there + back) for t, there, back in [(1.0, 0.030, 0.002), (2.0, 0.0001, 0.004), (3.0, 0.050, 0.050)]]
    offset, err = eventlog.clock_offset(exchanges)
    assert err == pytest.approx(0.00205)
    assert abs(offset - true) <= err
