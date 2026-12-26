import numpy as np
import pytest

from sd_server.native.format import Click, Reply, Result, Status
from sd_server.native.guesses import learned_units, report
from sd_server.native.session_file import SAMPLE_RATE, Session, Source, StoredUnit
from test_native_session_file import draw, record

ACT, FINISH = Reply(action=Click((1, 2))), Reply(action=Status("finish"))
DONE = Result("succeeded")


@pytest.fixture
def folder(tmp_path):
    for name, colour in {"a.png": "red", "b.png": "blue"}.items():
        draw(tmp_path / name, colour)
    return tmp_path


def recorded(folder, name, noisy, units):
    noise = np.random.default_rng(0).integers(-60, 60, (len(units), SAMPLE_RATE))
    record(folder / f"{name}.wav", (noise * np.array(noisy)[:, None]).ravel())
    return Session(name, "train", (Source("Drawings", "1", "MIT"),), f"{name}.wav", tuple(units))


def waiting_then_acting(folder, noisy_waits):
    for k in range(40):
        waits = [StoredUnit("a.png"), *[StoredUnit()] * (k % 4)]
        yield recorded(folder, str(k), [noisy_waits] * len(waits) + [True], [*waits, StoredUnit(reply=ACT)])


def test_a_cue_that_gives_the_answer_away_is_named(folder):
    answers, *cues = report(waiting_then_acting(folder, noisy_waits=False), folder).splitlines()
    assert answers == "before the first action: 140 units, wait 71%, act 29%"
    assert [cue.strip() for cue in cues] == ["the loudness alone raises a guess from 71% to 100% (about -60 dB: act 100%)"]


def test_nothing_is_named_when_no_cue_helps(folder):
    assert report(waiting_then_acting(folder, noisy_waits=True), folder) == "before the first action: 140 units, wait 71%, act 29%"


def test_habits_are_counted_for_each_task_and_each_unit_after_a_result(folder):
    short = [StoredUnit("a.png", reply=ACT), StoredUnit("b.png", DONE, FINISH)]
    longer = [StoredUnit("a.png", reply=ACT), StoredUnit(result=DONE), StoredUnit(), StoredUnit(reply=ACT), StoredUnit("b.png", DONE, FINISH)]
    stored = [recorded(folder, str(k), [True] * len(units), units) for k in range(40) for units in ([*short, *longer] if k % 4 else short,)]
    *_, finish, go_on = report(stored, folder).splitlines()
    assert finish == "finish and not act again, by the number of actions in the task: 1: 57%, 2: 100%"
    assert go_on == "go on and not wait, by the units since a result without a new screen: 0: 0%, 1: 0%, 2: 100%"


def test_only_what_is_learned_counts_and_each_situation_by_itself(folder):
    stored = recorded(folder, "s", [True] * 7, [
        StoredUnit("a.png"), StoredUnit(reply=ACT), StoredUnit("b.png", DONE, ACT, learn=False), StoredUnit("a.png", DONE), StoredUnit(reply=FINISH),
        StoredUnit(), StoredUnit("b.png"),
    ])
    units = list(learned_units(stored, folder))
    assert [(situation, answer) for situation, _, answer in units] == [
        ("before the first action", "wait"),
        ("before the first action", "act"),
        ("later, with a new screen", "wait"),
        ("later, without a new screen", "finish"),
        ("later, without a new screen", "wait"),
        ("later, with a new screen", "wait"),
    ]
    assert [cues["last action"] for _, cues, _ in units] == ["none", "none", "act", "act", "finish", "finish"]
    assert units[2][1] == {
        "last action": "act", "number of actions": "2", "loudness": "about -60 dB", "size of the screen": "64 x 36", "time since the start": "3",
        "time since the last screen": "1", "time since the last result": "0", "time since the last action": "1",
    }
