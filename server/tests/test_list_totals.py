import sys
from pathlib import Path

import list_totals
import pytest
from list_totals import DESKTOPS, PEOPLE, REAL, SMALL, SOURCES, Request, count, need, report, requests

from sd_server.native.format import Click, Drag, Hover, Reply, Status
from sd_server.native.session_file import Session, Source, StoredUnit

EXAMPLES = Path(__file__).parents[2] / "docs" / "design" / "session-file"
CLICK, FINISH = Reply(action=Click((1, 1))), Reply(action=Status("finish"))


def said(*spoken):
    return [{"t": t, "end": end, "text": "word"} for t, end in spoken]


def session(length, acts, words, origin=REAL, **info):
    units = StoredUnit(screen="0.png"), *(acts.get(k, StoredUnit()) for k in range(1, length))
    source = next((name for name, where in SOURCES.items() if where == origin), "Ubuntu")
    return Session("some/one", "train", (Source(source, "1", "MIT"),), "one.wav", units, {"words": words, **info})


def asks(*spans):
    return {"words": said(*spans), "requests": [{"starts": start, "ends": end} for start, end in spans]}


def test_requests_start_when_the_last_one_is_done():
    acts = {k: StoredUnit(reply=reply) for k, reply in {2: CLICK, 4: FINISH, 10: CLICK, 14: FINISH, 17: FINISH}.items()}
    some = session(18, acts, **asks((0.5, 1.9), (6.1, 7.5), (8.0, 9.5), (12.2, 13.0), (15.0, 16.2)))
    assert requests(some) == [Request(0.5, 1.9, 6, (2, 4)), Request(6.1, 9.5, 15, (10, 14)), Request(15.0, 16.2, 18, (17,))]
    counts = count(some)
    assert (counts["requests"], counts["known"]) == (5, 3)


def test_a_session_without_a_request():
    for some in session(3, {}, []), session(3, {}, said((0.5, 1.9)), kind="remark"):
        assert requests(some) == [] and count(some)["nobody asks"] == 1


def test_what_the_model_does_while_the_user_is_quiet():
    some = session(9, {5: StoredUnit(learn=False), 7: StoredUnit(reply=CLICK), 8: StoredUnit(reply=FINISH)}, said((0.4, 0.9), (4.1, 4.9)))
    assert {key[1:]: n for key, n in count(some).items() if key[0] == "quiet"} == {
        ("0 to 0.2 s", "waits for more"): 1, ("1 to 2 s", "waits for more"): 1, ("2 to 3 s", "waits for more"): 1, ("3 to 4 s", "waits for more"): 1,
        ("0 to 0.2 s", "waits after the end"): 1, ("1 to 2 s", "not learned"): 1, ("2 to 3 s", "waits after the end"): 1, ("3 to 4 s", "acts"): 1}
    never = count(session(3, {}, said((0.4, 0.9)), kind="unfinished"))
    assert never["quiet", "1 to 2 s", "waits for more"] == never["quiet", "2 to 3 s", "waits for more"] == 1


@pytest.mark.parametrize(("first", "clear", "does"), [(3, None, "acts"), (5, None, "waits"), (5, False, "not learned"), (2, None, "acts before")])
def test_the_second_in_which_the_first_step_is_clear(first, clear, does):
    acts = {first: StoredUnit(reply=CLICK, info={"mark": {"word": 1}})} | ({3: StoredUnit(learn=clear)} if clear is not None else {})
    counts = count(session(9, acts, said((0.4, 0.9), (3.0, 3.6), (6.0, 6.5))))
    assert (counts["known"], counts["marked"], counts["early"]) == (1, 1, 1)
    assert counts["clear", "all", does] == counts["clear", "some", does] == counts["clear", "all", "requests"] == 1


def test_first_steps_that_have_to_wait():
    for first, before in (4, True), (6, False):
        counts = count(session(9, {first: StoredUnit(reply=CLICK, info={"mark": {"word": 1, "hold": True}})}, said((0.4, 0.9), (5.0, 6.5))))
        assert counts["hold", before] == 1 and not counts["clear", "all", "requests"]


def test_steps_that_cant_be_taken_back():
    gone = {"mark": {"undo": False}}
    acts = {1: StoredUnit(reply=CLICK, info=gone), 2: StoredUnit(reply=CLICK), 3: StoredUnit(reply=CLICK, info=gone), 5: StoredUnit(reply=CLICK, info=gone, learn=False)}
    counts = count(session(6, acts, said((0.4, 1.5))))
    assert {key[1:]: n for key, n in counts.items() if key[0] == "final"} == {("0 to 1 s", "first"): 1, ("2 to 3 s", "later"): 1, ("3 s or more", "later, not learned"): 1}
    assert counts["marked"] == 0


@pytest.mark.parametrize(("origin", "action", "target", "expected"), [
    (DESKTOPS, Click((1, 1)), "os.app_mail", "open another application"),
    (DESKTOPS, Hover((1, 1)), "mail.list", "scroll"),
    (DESKTOPS, Drag((1, 1), (2, 2)), None, "drag"),
    (SMALL, Click((1, 1)), None, "slider"),
    (PEOPLE, Click((1, 1), count=2), None, "double click"),
])
def test_what_the_first_step_needs(origin, action, target, expected):
    assert need(session(1, {}, [], origin, first="slider"), StoredUnit(reply=Reply(action=action), info={"target": target})) == expected


def test_which_program_an_action_is_in():
    acts = {k: StoredUnit(reply=reply) for k, reply in {2: CLICK, 3: FINISH, 6: CLICK}.items()}
    spans = asks((0.4, 1.2), (4.1, 5.0))
    spans["requests"][1]["app"] = "mail"
    assert {key[1:]: n for key, n in count(session(7, acts, origin=PEOPLE, app="player", **spans)).items() if key[0] == "program"} == {(PEOPLE, "player"): 2, (PEOPLE, "mail"): 1}
    assert count(session(4, {2: StoredUnit(reply=CLICK)}, [], SMALL, app="a0001"))["program", SMALL, "all"] == 1


def test_how_many_steps_come_before_it_says_that_its_done():
    replies = CLICK, FINISH, CLICK, Reply(action=Status("interrupt")), CLICK, FINISH, CLICK, Reply(action=Status("impossible"))
    acts = {k: StoredUnit(reply=reply, learn=k not in (6, 7)) for k, reply in enumerate(replies, 1)}
    counts = count(session(9, acts, said((0.2, 0.9)), PEOPLE))
    assert {key[2:]: n for key, n in counts.items() if key[0] == "steps"} == {
        ("none", "goes on"): 2, ("1", "done"): 2, ("1", "goes on"): 1, ("2 or 3", "done, not learned"): 1, ("none", "goes on, not learned"): 1}
    text = report({"one": counts})
    assert "| recorded by people: 1 | 2 | 67% | 0 |\n| recorded by people: 2 or 3 | 0 |  | 1 |" in text and "recorded by people: none" not in text


def test_how_many_wrong_places_come_first():
    counts = count(session(1, {}, [], wrong_places=1)) + count(session(1, {}, [], wrong_places=5)) + count(session(1, {}, [], SMALL))
    assert {key[1:]: n for key, n in counts.items() if key[0] == "wrong places"} == {(1, REAL): 1, (3, REAL): 1}
    assert "| Wrong places | other real software |\n| --- | --- |\n| 1 | 1 |\n| 3 or more | 1 |" in report({"one": counts})


def test_lists_stand_next_to_each_other():
    old, new = count(session(4, {2: StoredUnit(reply=CLICK)}, said((0.4, 0.9)))), count(session(4, {1: StoredUnit(reply=CLICK)}, said((0.4, 0.9)), DESKTOPS))
    text = report({"old": old, "new": new + new})
    assert "|  | old: number | new: number | old: share | new: share |" in text
    assert "| Sessions with real software | 1 | 0 | 100% | 0% |" in text
    assert "| other real software: click | 1 | 0 | 100% |  |" in text
    assert "3 to 4 s" not in text
    assert "|  | number | share |" in report({"new": new})


def test_the_examples(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["list_totals.py", str(EXAMPLES / "train.jsonl"), str(EXAMPLES / "test.jsonl")])
    list_totals.main()
    assert "train: number | test: number" in capsys.readouterr().out
