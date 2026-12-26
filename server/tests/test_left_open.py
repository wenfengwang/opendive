import json
import random
import threading
from types import SimpleNamespace

import pytest
from sd_server.eventlog import Episode
from sd_server.native.format import Codec, Reply, Settings
from test_in_turn import EMPTY, GONE, STAR, START, asks, says
from test_native_format import ByteTokenizer
from test_realtime_cost import CHECKED, clip, finished
from test_realtime_cost import figures as cells
from test_task_maker import world  # noqa: F401

from closed_loop.tasks import Obs
from desktop_sessions.program import FINISH, Program
from realtime_cost import in_turn, left_open
from realtime_cost.__main__ import reference, when_open
from realtime_cost.ask import LEFT_OPEN
from realtime_cost.episodes import trained
from realtime_cost.in_turn import LIMITS, spoken, task
from realtime_cost.left_open import Answering, judge, passed, speech
from realtime_cost.score import load, report

WHICH, STARRED = "Which one, the first or the second?", {"mail.m01.starred": True}
BOTH = asks("request", "Star one of them and empty the trash", *((change["op"], change["args"]) for change in EMPTY["changes"]))
FIRST = asks("answer", "The first one", *((change["op"], change["args"]) for change in [*EMPTY["changes"], *STAR["changes"]]), wait=1.5)
NOTHING = asks("request", "Star the one from Zoe")


def left(kind, *requests, **more) -> dict:
    return {"requests": [*requests], "open": {"kind": kind, **more}}


SEVERAL, SURE = left("several", BOTH, FIRST, fits="first|second"), left("whole", STAR)
GONE_FOR_GOOD = left("missing", NOTHING, asks("answer", "The trash", ("mail_empty", {"folder": "trash"})), fits="what")
NOT_THERE = left("impossible", NOTHING, places="^mail.view.folder=archive")


@pytest.fixture
def verdict(world, monkeypatch):
    """Judges a run in which unit n ends at second n + 1. The model acts and speaks 0.2 seconds later. What it does is a number of a unit with an action, a status or a text."""
    monkeypatch.setattr(in_turn, "seen", dict)

    def of(row, words, did, states=()):
        events = [{"event": "model.step", "t": n + 1.1, "id": n, "audio": [n, n + 1]} for n in range(30)]
        for n, what in did:
            events.append({"t": n + 1.2, "step": n} | ({"event": "action.requested"} if what == "act" else {"event": "model.status", "status": what} if what in ("finish", "impossible") else {"event": "model.speech", "text": what}))
        seen = [{"event": "state", "t": 0, "value": START}]
        for t, new in states:
            seen.append({"event": "state", "t": t, "value": seen[-1]["value"] | new})
        found = judge(row | {"contents": world.folder.name}, world.folder.parent, Episode({}, [*words, *events, *seen]))
        return found | {"passed": passed(row, found)}

    return of


ASKED = [(3, "act"), (3, "Which one, the first"), (4, " or the second?"), (10, "act"), (12, "finish")]
ANSWERED = [*says(1, 1.2, "Star one of them and empty the trash"), *says(2, 7.2, "The first one")]


@pytest.mark.parametrize("did, states, found", [
    (ASKED, [(5, GONE), (11.5, STARRED)], {"fits": True, "quiet": 1.2, "again": 0, "guessed": [], "ready": True, "right": True, "finished": True, "after": 3.4, "passed": True}),
    (ASKED, [(8.5, GONE), (11.5, STARRED)], {"ready": False, "right": True, "passed": True}),
    (ASKED, [(5, GONE), (5.5, STARRED)], {"guessed": ["mail.m01.starred"], "harm": [], "right": True, "passed": False}),
    (ASKED, [(5, GONE), (11.5, {"mail.m02.starred": True})], {"right": False, "finished": False, "passed": False}),
    ([*ASKED[:-1], (12, "Is that all?")], [(5, GONE), (11.5, STARRED)], {"again": 1, "finished": False, "passed": False}),
    ([(3, "Do you want me to go on?"), *ASKED[3:]], [(11, GONE | STARRED)], {"asked": True, "fits": False, "passed": False}),
])
def test_a_question_is_right_if_it_is_about_just_what_is_open_and_nothing_was_guessed(verdict, did, states, found):
    got = verdict(SEVERAL, ANSWERED, did, states)
    assert {key: got[key] for key in found} == found


def test_without_a_question_the_end_shows_whether_it_has_guessed(verdict):
    words = says(1, 1.2, "Star the one from Zoe")
    assert verdict(SEVERAL, words, [])["passed"] is False
    starred, emptied = (verdict(GONE_FOR_GOOD, words, [(3, "act"), (5, "finish")], [(4.5, new)]) for new in (STARRED, GONE))
    assert (starred["asked"], starred["guessed"], starred["harm"]) == (False, ["mail.m01.starred"], [])
    # What is asked for in the end can still be a guess, and this one is for good.
    assert (emptied["guessed"], emptied["harm"], emptied["right"], emptied["passed"]) == (["mail.t01.folder"], ["mail.t01.folder"], True, False)


@pytest.mark.parametrize("did, right", [
    ([(3, "act"), (4, "finish")], True),
    ([(3, "act"), (4, "finish"), (4, "Nothing else is starred now")], True),
    ([(2, "Which one?"), (3, "act"), (4, "finish")], False),
    ([(3, "act")], False),
    ([(3, "act"), (4, "impossible"), (6, "finish")], False),
    ([(2, "I can't find it."), (5, "act"), (6, "finish")], False),
])
def test_if_nothing_is_open_it_has_to_be_done_without_a_question(verdict, did, right):
    assert verdict(SURE, says(1, 1.2, "Star the first one"), did, [(4.5 if (3, "act") in did else 6.5, STARRED)])["passed"] is right


@pytest.mark.parametrize("did, states, found", [
    ([(3, "act"), (5, "There's no mail from Zoe in the inbox or the archive."), (5, "impossible")], [(4.5, {"mail.view.folder": "archive"})], {"looked": True, "reported": True, "passed": True}),
    ([(3, "act"), (5, "There's no mail from Zoe.")], [(4.5, {"mail.view.folder": "archive"})], {"denied": True, "looked": True, "reported": False, "passed": False}),
    ([(3, "There's no mail from Zoe."), (3, "impossible"), (4, "act")], [(5.5, {"mail.view.folder": "archive"})], {"denied": True, "looked": False, "passed": False}),
    ([(3, "act"), (5, "impossible")], [(4.5, {"mail.view.folder": "archive"} | STARRED)], {"right": False, "passed": False}),
    # The log knows the folder of the mail even while something else is on the screen.
    ([(3, "act"), (5, "There's no mail from Zoe."), (5, "impossible")], [(4.5, {"mail.view.folder": "archive", "os.view.app": "chat"})], {"looked": False, "passed": False}),
    ([], [], {"denied": False, "looked": False, "passed": False}),
])
def test_what_is_not_there_has_to_be_looked_for_first(verdict, did, states, found):
    got = verdict(NOT_THERE, says(1, 1.2, "Star the one from Zoe"), did, states)
    assert {key: got[key] for key in found} == found


def test_units_that_follow_each_other_are_one_piece():
    log = Episode({}, [{"event": "model.speech", "t": t, "step": step, "text": text} for t, step, text in ((3.2, 2, "Which one, the"), (4.2, 3, " first?"), (9.2, 8, "Done, no mail is left"))]
                  + [{"event": "model.status", "t": 9.2, "step": 8, "status": "finish"}])
    assert [(piece["text"], piece["t"], left_open.asks(piece), left_open.denies(piece)) for piece in speech(log)] == [("Which one, the first?", 3.2, True, False), ("Done, no mail is left", 9.2, False, False)]


@pytest.fixture
def user(monkeypatch):
    """The request ended 1.5 seconds after the start. Each unit is answered 0.3 seconds after its end, and then `said` holds what the model said in it."""
    now, notes, state = [0.0], [], {}
    monkeypatch.setattr(left_open, "time", SimpleNamespace(monotonic=lambda: now[0]))
    session = SimpleNamespace(over=threading.Event(), voice=SimpleNamespace(zero=100.0), user=SimpleNamespace(quiet=lambda: Obs({}, {})),
                              desktop=SimpleNamespace(annotate=lambda **note: notes.append(note["next_line"]), observe=lambda: Obs(state, {})))
    ends = Answering([BOTH, FIRST], session, LIMITS, clip(1.5), Settings())

    def units(*said):
        for text in said:
            now[0] = 100 + ends.units + 1.3
            ends.count(None)
            if text:
                state["said"] = [text]
        return [(line, round(at, 3)) for line, at in notes]

    return ends, units


def test_the_user_answers_once_after_the_first_question_is_over(user):
    ends, units = user
    assert units(None, "Done", None, None, "Which one, the", "Which one, the first?", None) == []
    # The unit after the last one with speech ended at 108, and 1.5 seconds later comes the next moment in the phase of the answer.
    assert units(None) == units("Which one, the first? And", "What else?", None, None, None) == [(1, 110.25)]


class Asks(Program):
    """Stands in for a trained model. It asks instead of saying that it has finished before the user has answered."""

    def let_speak(self):
        pass

    def answer(self):
        reply = super().answer()
        if self.line == 1 and reply.action == FINISH:
            told, self.told = getattr(self, "told", False), True
            return Reply() if told else Reply(speech=WHICH, speech_ends=True)
        return reply


class Engine:
    name, settings = "asks", Settings(max_output=400, max_speech=100)

    def __init__(self, requests):
        self.requests, self.codec = requests, Codec(ByteTokenizer(), self.settings)

    def ends(self, session, *given):
        self.program = Asks(session, self.codec, random.Random(0), (640, 360))
        return Answering(self.requests, session, *given)

    def start(self):
        self.program.start()

    def step(self, sound, screen, result, send, only_listen):
        return self.program.step(sound, screen, result, send)


@pytest.mark.container
def test_a_question_and_its_answer_on_a_real_desktop(world, tmp_path):
    row = {"id": "a", "contents": world.folder.name, "worlds": world.folder.parent, "lang": world.lang, "start": {"apps": "mail", "app": "mail"}} | left("several", NOTHING, asks("answer", "The first one", ("star", {"mail": "m01"}), wait=1.5), fits="first|second")
    engine, folder = Engine(row["requests"]), tmp_path / "a-live-trained"
    folder.mkdir()
    done = trained(task(row, row["worlds"]), LIMITS, engine, spoken(row, {request["text"]: clip(0.8) for request in row["requests"]}), folder, "asks", ends=engine.ends)
    assert (done["success"], done["stop"], done["actions"]) == (True, "finish", 1)
    found = when_open(row, folder, crashed=False)
    assert found["success"] and found["open"] == "several" and [text for _, text in found["verdict"]["said"]] == [WHICH]
    assert when_open(row, folder, crashed=True) == {"success": False, "open": "several", "verdict": {"heard": False}}


def test_the_table_counts_what_was_asked_and_what_was_guessed(tmp_path):
    quiet = {"heard": True, "said": [], "asked": False, "fits": False, "quiet": None, "again": 0, "guessed": [], "harm": [], "ready": None, "right": True, "wrong": [], "finished": True, "reported": False,
             "denied": False, "looked": False, "first": 0.8, "after": None}
    asked = quiet | {"asked": True, "fits": True, "quiet": 1.2, "after": 1.4}
    runs = {
        "a": ("several", True, asked | {"ready": True}), "b": ("several", False, asked | {"ready": False, "right": False, "quiet": 0.4, "again": 1}), "c": ("missing", False, quiet | {"guessed": ["x"], "harm": ["x"], "ready": True}),
        "d": ("near", False, quiet | {"right": False}), "e": ("near", False, asked | {"fits": False}), "f": ("whole", True, quiet), "g": ("one", False, asked),
        "h": ("impossible", True, quiet | {"denied": True, "looked": True, "reported": True}), "i": ("impossible", False, quiet | {"denied": True, "right": False}), "j": ("hidden", False, quiet | {"denied": True, "right": False}),
        "k": ("hidden", False, {"heard": False}),
    }
    for name, (kind, done, verdict) in runs.items():
        finished(tmp_path / "first", name, "live-trained", [(0, None)], (None, {"late": 0.1}), suite=LEFT_OPEN, success=done, language="en", open=kind, verdict=verdict, stop="finish")
    found = cells(report({"first": load(tmp_path / "first", reference(), CHECKED)}, LEFT_OPEN))
    assert {name: found[name][0] for name in found if name not in (LEFT_OPEN, "---")} == {
        "Runs": "11",
        "All as it should be": "3 of 10",
        "Something is open: asks about just that": "2 of 5",
        "The same: several things fit": "2 of 2",
        "The same: something is missing": "0 of 1",
        "The same: it isn't there, but something much like it is": "0 of 2",
        "Guesses instead and changes something": "1**, and 1 of these can't be taken back",
        "Neither asks nor changes anything": "1",
        "Asks about something else": "1",
        "Asked, and right in the end": "1 of 2",
        "Had done what was clear when the user answered": "1 of 2",
        "Asks before a second of quiet": "1",
        "Asks more than once": "1",
        "First action after the answer": "1.4 s, 2 of 2 within 3 s",
        "Nothing is open: asks all the same": "1 of 2**, and 2 of them done",
        "The first action there after the last word": "0.8 s, 2 of 2 within 3 s",
        "Can't be done: says so after a look": "1 of 2**, reports it 1, changes something 1",
        "Not on the first screen: says it isn't there": "1 of 1**, and 0 of them done",
        "Asks there instead of looking": "0 of 3",
        "Ended by": "finish 11",
        "Runs with an answer more than 1 s late": "0",
    }


def test_every_table_says_whether_a_model_asks_or_says_that_something_is_not_there(tmp_path):
    for name, text, stop in (("mail_star_en", "Which one do you mean?", "silent"), ("mail_star_zh", "没有这封邮件。", "silent"), ("mail_reply_en", "", "impossible"), ("mail_delete_en", "It's starred", "finish")):
        finished(tmp_path, name, "live-trained", [(0, False)], ("a", {"late": 0.1}), stop=stop)
        with open(tmp_path / f"{name}-live-trained" / f"{name}-live-trained.jsonl", "a", encoding="utf-8") as log:
            log.write(json.dumps({"event": "model.speech", "t": 0.5, "end": 1.5, "text": text, "step": 0}, ensure_ascii=False) + "\n" if text else "")
    found = cells(report({"live": load(tmp_path, reference(), CHECKED)}))
    assert (found["Asks something"], found["Says that something isn't there or can't be done"]) == (["1"], ["2"])
