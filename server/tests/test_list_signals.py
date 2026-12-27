import sys
from collections import Counter
from pathlib import Path

import list_signals
import pytest
from list_signals import ACTS, DONE, DOES, FIRST, GOES_ON, INTERRUPTS, LATER, MIDWAY, PLACES, SPEAKS, WAITS, Case, changed, one_sided, signals, spoken, steps, table
from list_totals import DESKTOPS, PEOPLE, REAL, SOURCES

from sd_server.native.format import Click, Press, Reply, Scroll, Status, TypeText
from sd_server.native.session_file import Session, Source, StoredUnit

EXAMPLES = Path(__file__).parents[2] / "docs" / "design" / "session-file"
CLICK, FINISH, INTERRUPT = Reply(action=Click((1, 1))), Reply(action=Status("finish")), Reply(action=Status("interrupt"))


def session(length, units, *said, origin=REAL, **info):
    """Each sentence has its start and its words, of which each takes half a second. The first one is the request."""
    words = [{"t": start + n / 2, "end": start + n / 2 + 0.4, "text": word} for start, text in said for n, word in enumerate(text.split())]
    source = next((name for name, where in SOURCES.items() if where == origin), "Ubuntu")
    stored = [unit if isinstance(unit := units.get(k, StoredUnit()), StoredUnit) else StoredUnit(reply=unit) for k in range(1, length)]
    return Session("some/one", "train", (Source(source, "1", "MIT"),), "one.wav", (StoredUnit(screen="0.png"), *stored), {"words": words, "midway": {"said": [{"starts": start} for start, _ in said[1:]]}, **info})


def cases(number, then, *found, where=MIDWAY):
    return [Case(where, set(found), then, "some", " ".join(found))] * number


@pytest.mark.parametrize(("units", "then"), [
    ({}, WAITS),
    ({3: INTERRUPT}, INTERRUPTS),
    ({3: INTERRUPT, 5: CLICK}, ACTS),
    ({4: Reply(speech="All right."), 5: CLICK}, SPEAKS),
    ({3: StoredUnit(reply=CLICK, learn=False), 6: FINISH}, DONE),
    ({7: CLICK}, WAITS),
    ({k: StoredUnit(learn=False) for k in (3, 4, 5, 6)}, None),
])
def test_what_comes_after_a_sentence(units, then):
    found = [case.then for case in spoken(session(12, {2: CLICK, **units}, (0.5, "open it"), (3.1, "hold")))]
    assert found == [ACTS, *([then] if then else [])]


def test_only_until_the_user_speaks_again():
    found = spoken(session(9, {2: CLICK, 5: CLICK}, (0.5, "open it"), (3.1, "hold"), (5.2, "on")))
    assert [(case.where, case.example, case.then) for case in found] == [(FIRST, "open it", ACTS), (MIDWAY, "hold", WAITS), (MIDWAY, "on", ACTS)]


def test_where_a_sentence_is():
    found = spoken(session(12, {2: CLICK, 5: FINISH, 9: CLICK}, (0.5, "open it"), (3.1, "hold"), (7.0, "hold"), (9.3, "hold")))
    assert [(case.where, "hold" in case.signals) for case in found] == [(FIRST, False), (MIDWAY, True), (LATER, True), (LATER, False)]


def test_signals():
    words = lambda *said: [{"text": text} for text in said]
    assert signals(words("Hold", "on,", "…", "Ann")) == {"hold", "on", "ann", "hold on", "on ann", "hold …", "hold on …"}
    assert signals(words("把", "PDF", "关", "掉。")) == {"把", "pdf", "关", "掉", "把 pdf", "pdf 关", "关掉", "把 …", "把 pdf …"}


def test_what_a_step_is_and_what_comes_next():
    on = lambda action, **info: StoredUnit(reply=Reply(action=action), info=info)
    units = {2: on(Click((1, 1)), target="chat.conv_dm_3"), 3: on(TypeText("Hello")), 4: FINISH, 7: on(Click((1, 1), count=2), target="mail.row_a01"), 8: on(Press("enter"))}
    assert {(case.where, case.then): case.signals for case in steps(session(9, units, (0.5, "write"), (5.1, "next"), origin=DESKTOPS))} == {
        ("our own desktops, chat", GOES_ON): {"click", "click: chat.conv_dm"},
        ("our own desktops, chat", DONE): {"type", "type, after click: chat.conv_dm"},
        ("our own desktops, mail", GOES_ON): {"double click", "double click: mail.row"},
    }
    office = session(6, {2: on(Scroll("y", -5), what="scroll to the row"), 3: on(Press("enter"), what="press enter"), 4: StoredUnit(reply=FINISH, learn=False)}, (0.5, "go"), app="scalc")
    assert [(case.where, case.signals, case.then) for case in steps(office)] == [("LibreOffice", {"scroll", "scroll: scroll to the row"}, GOES_ON)]


def test_a_step_before_the_user_speaks_again_doesnt_count():
    assert [case.where for case in steps(session(9, {2: CLICK, 4: FINISH}, (0.5, "go"), origin=PEOPLE))] == [PEOPLE]
    assert not list(steps(session(9, {2: CLICK, 4: FINISH}, (0.5, "go"), (3.1, "on"), origin=PEOPLE)))


def test_what_has_changed():
    old = cases(60, WAITS, "hold", "on") + cases(100, ACTS, "more") + cases(100, WAITS, "yes") + cases(39, WAITS, "no")
    new = cases(80, ACTS, "hold", "on") + cases(100, ACTS, "more") + cases(96, WAITS, "yes") + cases(4, ACTS, "yes") + cases(50, ACTS, "no") + cases(39, ACTS, "rare")
    assert list(changed(old, new, {})) == [(MIDWAY, "hold")]
    assert list(changed(old, new, {MIDWAY: Counter({WAITS: 199, ACTS: 100})})) == [(MIDWAY, "hold"), (MIDWAY, "no")]
    text = table("Words", "Words | When", DOES, PLACES, old, new)
    assert "|  | everything | during the work | 299 → 369 | " in text and "the first request" not in text
    assert "| 1 | hold | during the work | 60 → 80 | 80 | 100% → 0% | 0% → 100% |  |  |  | some 100% | hold on |\n" in text
    assert "| 2 | no | during the work | 39 → 50 | 33 | 0% | 100% |  |  |  | some 100% | no |" in text


def test_what_is_nearly_always_the_same():
    some = cases(95, DONE, "type") + cases(5, GOES_ON, "type") + cases(99, DONE, "click") + cases(100, GOES_ON, "scroll", where=REAL)
    assert one_sided(some, DONE).splitlines()[4:] == ["| type | during the work | 100 | 95% |"]
    assert one_sided(some, GOES_ON).splitlines()[4:] == [f"| scroll | {REAL} | 100 | 100% |"]


def test_the_examples(monkeypatch, capsys):
    for lists, tables in (["train.jsonl"], 2), (["train.jsonl", "test.jsonl"], 4):
        monkeypatch.setattr(sys, "argv", ["list_signals.py", *(str(EXAMPLES / name) for name in lists)])
        list_signals.main()
        assert capsys.readouterr().out.count("## After which") == tables
