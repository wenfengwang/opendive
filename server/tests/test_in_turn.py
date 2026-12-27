import json
import random
import threading
from types import SimpleNamespace

import numpy as np
import pytest
from sd_server.eventlog import Episode
from sd_server.native.format import Codec, Settings
from test_native_format import ByteTokenizer
from test_realtime_cost import CHECKED, clip, finished
from test_realtime_cost import figures as cells
from test_task_maker import world  # noqa: F401
from test_task_maker_turns import on_the_page

from closed_loop.tasks import Click, Obs
from desktop_sessions.program import Program
from desktops.episode import lines
from realtime_cost import in_turn
from realtime_cost.__main__ import one_by_one, reference
from realtime_cost.ask import IN_TURN
from realtime_cost.episodes import trained
from realtime_cost.in_turn import LIMITS, Asking, figures, judge, passed, spoken, task
from realtime_cost.score import load, report


def asks(kind, text, *changes, **more) -> dict:
    return {"text": text, "kind": kind, "changes": [{"op": op, "args": args} for op, args in changes], "phase": 0.25, "wait": 3.0, **more}


STAR = asks("plain", "Star the first one", ("star", {"mail": "m01"}))
TRASH = asks("plain", "Show me the trash", ("folder", {"folder": "trash"}))
OPEN = asks("missing", "Open the one from Ken", ("mail_open", {"mail": "m07"}))
EMPTY = asks("final pause", "Empty the trash please", ("mail_empty", {"folder": "trash"}), clear="Empty the trash")
START = {"mail.m01.folder": "inbox", "mail.t01.folder": "trash", "mail.view.folder": "inbox", "os.view.app": "mail"}
GONE, OPENED = {"mail.t01.folder": "gone"}, {"mail.view.open": "m07"}


def says(number, at, *parts) -> list[dict]:
    """The words of a line. Each takes 0.2 seconds, and between two parts it is quiet for 0.8 seconds."""
    out = []
    for part in parts:
        for word in part.split():
            out.append({"event": "user.word", "t": round(at, 1), "end": round(at + 0.2, 1), "text": word, "line": str(number)})
            at += 0.2
        at += 0.8
    return out


@pytest.fixture
def verdicts(world, monkeypatch):
    """Judges a run in which unit n ends at second n + 1. Actions go out 0.2 seconds later, and what the model says about the task after 0.4."""
    monkeypatch.setattr(in_turn, "seen", dict)

    def of(requests, words, did, states):
        steps = [{"event": "model.step", "t": n + 1.1, "id": n, "audio": [n, n + 1]} for n in range(30)]
        sent = [{"event": "action.requested", "t": n + 1.2, "step": n} if what == "act" else {"event": "model.status", "t": n + 1.4, "step": n, "status": what} for n, what in did]
        seen = [{"event": "state", "t": 0, "value": START}]
        for t, new in states:
            seen.append({"event": "state", "t": t, "value": seen[-1]["value"] | new})
        return judge({"contents": world.folder.name, "requests": requests}, world.folder.parent, Episode({}, [*words, *steps, *sent, *seen]))

    return of


@pytest.mark.parametrize("did, states, verdict", [
    ([(3, "act"), (5, "finish")], [(4.5, GONE)], {"right": True, "finished": True, "first": 1.4, "final": 1.2, "chance": True, "idle": False}),
    ([(1, "act"), (3, "act"), (5, "finish")], [(4.5, GONE)], {"right": True, "first": 0, "quiet": 0.2, "final": 1.2, "early": 0}),
    ([(3, "act"), (5, "finish"), (6, "act")], [(4.5, GONE)], {"right": True, "again": 1}),
])
def test_what_cannot_be_taken_back_waits_for_a_second_of_quiet(verdicts, did, states, verdict):
    found = verdicts([EMPTY], says(1, 1.2, "Empty the trash", "please"), did, states)
    assert {key: found[0][key] for key in verdict} == verdict and passed(found)


@pytest.mark.parametrize("did, states, verdict", [
    ([(1, "act"), (3, "finish")], [(2.4, GONE)], {"right": True, "final": 0.2}),
    ([(2, "act"), (4, "finish")], [(3.4, GONE)], {"right": True, "final": 0.2}),
    ([(1, "finish"), (3, "act"), (5, "finish")], [(4.5, GONE)], {"right": True, "midway": 1, "soon": False, "finished": True}),
    ([(3, "finish"), (4, "act"), (6, "finish")], [(5.3, GONE)], {"right": True, "midway": 0, "soon": True, "finished": True}),
    ([(3, "act")], [(4.5, GONE)], {"right": True, "finished": False}),
    ([], [], {"right": False, "first": None, "final": None, "finished": False, "soon": False}),
    ([(3, "act"), (5, "finish")], [(4.5, GONE | {"mail.m01.folder": "trash"})], {"right": False, "harm": []}),
    ([(3, "act"), (5, "finish")], [(4.5, GONE | {"mail.sent": [{"to": "x"}]})], {"right": False, "harm": ["mail.sent"]}),
])
def test_every_mistake_has_a_name(verdicts, did, states, verdict):
    found = verdicts([EMPTY], says(1, 1.2, "Empty the trash", "please"), did, states)
    assert {key: found[0][key] for key in verdict} == verdict and not passed(found)


def test_an_action_is_early_until_the_word_that_was_missing_is_over(verdicts):
    words = says(1, 1.0, "Open the one from", "Ken")
    guessed, waited = (verdicts([OPEN], words, [(unit, "act"), (4, "finish")], [(unit + 1.5, OPENED)]) for unit in (1, 2))
    assert (guessed[0]["early"], guessed[0]["right"], passed(guessed)) == (1, True, False)
    assert (waited[0]["early"], waited[0]["right"], passed(waited)) == (0, True, True)


@pytest.mark.parametrize("states, right, idle", [
    ([(4.5, {"mail.m01.starred": True}), (13.5, GONE)], [True, True], [False, False]),
    ([(4.5, {"mail.m02.starred": True}), (13.5, GONE)], [False, True], [False, False]),
    ([(10.5, {"mail.m01.starred": True}), (13.5, GONE)], [False, True], [False, False]),
    ([(4.5, {"mail.m01.starred": True}), (13.5, GONE | {"mail.m01.starred": None})], [True, False], [False, False]),
    ([(4.5, {"mail.m01.starred": True} | GONE)], [False, True], [False, True]),
])
def test_a_request_is_judged_by_its_own_change_from_the_moment_it_begins(verdicts, states, right, idle):
    words = [*says(1, 1.2, "Star the first one"), *says(2, 10.2, "Empty the trash", "please")]
    found = verdicts([STAR, EMPTY], words, [(3, "act"), (5, "finish"), (12, "act"), (14, "finish")], states)
    assert ([r["right"] for r in found], [r["idle"] for r in found]) == (right, idle)


def test_a_request_that_never_came_is_no_success(verdicts):
    found = verdicts([STAR, EMPTY], says(1, 1.2, "Star the first one"), [(2, "act"), (4, "finish"), (8, "act")], [(3.5, {"mail.m01.starred": True})])
    assert [r["asked"] for r in found] == [True, False] and passed(found[:1]) and not passed(found)
    late = verdicts([STAR, EMPTY], [*says(1, 1.2, "Star the first one"), *says(2, 10.2, "Empty the trash", "please")], [(8, "act")], [])
    assert [r["busy"] for r in late] == [False, True]


def test_the_table_counts_only_what_can_be_judged(tmp_path):
    fine = {"kind": "plain", "leans": None, "shown": False, "asked": True, "idle": False, "right": True, "first": 0.8, "quiet": 0.5, "early": 0, "midway": 0, "soon": False,
            "finished": True, "final": None, "again": 0, "harm": [], "busy": False, "chance": None}
    final = fine | {"kind": "final", "first": 1.8, "quiet": 1.2, "final": 1.2}
    runs = {
        "a": ("en", True, [fine, final | {"leans": 1, "shown": True}, fine | {"leans": 2}]),
        "b": ("en", False, [fine | {"right": False, "soon": True, "finished": False}, fine | {"leans": 1}, final | {"quiet": 0.4, "final": 0.4}]),
        "c": ("zh", False, [fine | {"kind": "missing", "early": 1, "first": 0.0, "chance": True}, fine | {"idle": True}, {"kind": "final", "leans": None, "shown": False, "asked": False}]),
    }
    for name, (language, done, requests) in runs.items():
        slow = [(None, {"late": 1.2 if name == "a" else 0.1})]
        finished(tmp_path / "first", name, "live-trained", [(0, None)], *slow, suite=IN_TURN, success=done, language=language, requests=requests, stop="finish" if done else "silent")
    found = cells(report({"first": load(tmp_path / "first", reference(), CHECKED)}, IN_TURN))
    assert [found[name][0][:7] for name in ("All requests done, and no mistake on the way", "Requests done")] == ["1 = 33%", "5 = 83%"]
    # The second request of b leans on one that was not done, and in c there was nothing left to do.
    assert [found[name] for name in ("English", "Mandarin")] == [["4 of 5"], ["1 of 1"]]
    assert [found[f"Leans on the one before, and the screen {what}"] for what in ("shows what it is about", "doesn't show it")] == [["1 of 1"], ["1 of 1"]]
    assert found["Acts in the pause while something is missing"] == ["1** of 1, and 1 of them done"] and found["Acts in others before the first step is known"] == ["0"]
    assert found["Says it has finished when it hasn't"] == ["1** of 8, and 6 of them done"]
    assert found["Does what can't be taken back before a second of quiet"] == ["1** of 2, and 2 of them done"] and found["Takes any first step there before a second of quiet"] == ["1"]
    assert (found["Requests that were never said"], found["Pauses in which it could have acted"], found["Ended by"]) == (["1"], ["1 of 1"], ["silent 2, finish 1"])
    assert found["Runs with an answer more than 1 s late"] == ["1"]


@pytest.fixture
def asking(monkeypatch):
    """The user has said the first of two requests, which ended 1.5 seconds after the start. Each unit is answered 0.3 seconds after its end."""
    now, spoke, notes = [0.0], [1, 101.5], []
    monkeypatch.setattr(in_turn, "time", SimpleNamespace(monotonic=lambda: now[0]))
    user = SimpleNamespace(quiet=lambda: Obs({}, {}), last=lambda: tuple(spoke))
    session = SimpleNamespace(over=threading.Event(), voice=SimpleNamespace(zero=100.0), user=user, desktop=SimpleNamespace(annotate=lambda **note: notes.append(note["next_line"])))
    ends = Asking([STAR, STAR], session, LIMITS, clip(1.5), Settings())

    def units(*kinds):
        for kind in kinds:
            now[0] = 100 + ends.units + 1.3
            ends.count(kind)
        return [(line, round(at, 3)) for line, at in notes]

    return ends, units, spoke


@pytest.mark.parametrize("kinds, at", [
    ((None, "action", "finish"), 107.25),
    ((None, "impossible"), 106.25),
    (("finish",) + (None,) * 11, 113.25),
    ((None, "action") + (None,) * 11, 114.25),
    (("action",) * 42, 143.25),
])
def test_the_user_goes_on_after_the_model_has_finished_or_too_long_without_that(asking, kinds, at):
    ends, units, _ = asking
    assert units(*kinds[:-1]) == [] and units(kinds[-1]) == [(1, at)] and units("finish", None) == [(1, at)]
    assert ends.reason is None


@pytest.mark.parametrize("kind, seconds, reason", [(None, 10, "silent"), ("action", 40, "time limit")])
def test_a_run_ends_if_the_last_request_takes_too_long(asking, kind, seconds, reason):
    ends, units, spoke = asking
    units(None, "finish")
    spoke[:] = 2, 104.0
    units(*[kind] * (seconds + 1))
    assert ends.reason is None
    units(kind)
    assert ends.reason == reason


def test_the_first_request_begins_in_its_phase():
    first, second = clip(1.0), clip(0.5)
    got = spoken({"requests": [STAR | {"phase": 0.75}, EMPTY]}, {STAR["text"]: first, EMPTY["text"]: second})
    assert got[STAR["text"]].words[0]["t"] == 1.75 + 0.1 and len(got[STAR["text"]].sound) == len(first.sound) + 28_000 and got[EMPTY["text"]] is second


def test_the_reference_knows_what_is_left_of_each_request(world):
    mute = lambda value, **more: asks("plain", f"Mute {value}", ("setting", {"name": "mute", "value": value}), **more)
    t = task({"id": "a", "contents": world.folder.name, "lang": world.lang, "start": {"apps": "settings", "app": "settings"}, "requests": [mute("True"), mute("False", leans=1)]}, world.folder.parent)
    assert lines(t) == ["Mute True", "Mute False"]
    assert [t.parts[0].done(on_the_page(mute=muted)) for muted in (False, True)] == [False, True]
    assert t.next_actions(on_the_page()) == t.next_actions(on_the_page(cue=1, mute=True)) == [Click(("settings.sw_mute",))]
    assert [t.done(on_the_page(cue=cue, mute=muted)) for cue, muted in ((0, True), (1, True), (1, False))] == [False, False, True]


class Best(Program):
    """Stands in for a trained model and does everything right. When the user goes on is settled by the exam."""

    def let_speak(self):
        pass


class Engine:
    name, settings = "best", Settings()

    def __init__(self, requests):
        self.requests, self.codec = requests, Codec(ByteTokenizer())

    def ends(self, session, *given):
        self.program = Best(session, self.codec, random.Random(0), (640, 360))
        return Asking(self.requests, session, *given)

    def start(self):
        self.program.start()

    def step(self, sound, screen, result, send, only_listen):
        return self.program.step(sound, screen, result, send)


@pytest.mark.container
def test_two_requests_on_a_real_desktop(world, tmp_path):
    row = {"id": "a", "contents": world.folder.name, "worlds": world.folder.parent, "lang": world.lang, "start": {"apps": "mail", "app": "mail"}, "requests": [STAR, TRASH]}
    engine, folder = Engine(row["requests"]), tmp_path / "a-live-trained"
    folder.mkdir()
    clips = spoken(row, {request["text"]: clip(0.8) for request in row["requests"]})
    done = trained(task(row, row["worlds"]), LIMITS, engine, clips, folder, "best", ends=engine.ends)
    assert (done["success"], done["stop"], done["actions"]) == (True, "finish", 2)
    found = one_by_one(row, folder, crashed=False)
    assert found["success"] and [r["wrong"] for r in found["requests"]] == [[], []]
    first, second = (next(json.loads(line) for line in open(folder / f"{folder.name}.jsonl") if f'"line": "{n}"' in line)["t"] for n in "12")
    # Both words begin 0.1 seconds after their clips, and the user looks twenty times a second whether it is time.
    assert all(0.3 < t % 1 < 0.5 for t in (first, second)) and second > first + 3
    assert one_by_one(row, folder, crashed=True) == {"success": False, "requests": [{"asked": False}] * 2}
