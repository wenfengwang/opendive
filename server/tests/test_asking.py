import json
import random
import wave
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest
from closed_loop import tasks
from closed_loop.tasks import Scroll, Task, Type
from desktops.voice import clip_id
from sd_server.native.format import Reply, Status, TypeText
from sd_server.native.session_file import SAMPLE_RATE, StoredUnit
from test_desktop_sessions import BUTTONS, FINISH, STUCK, WAIT, Page, at, at_once, click, codec, go_on, on_a_list  # noqa: F401
from test_task_maker import world  # noqa: F401

from desktop_sessions import asking, convert
from desktop_sessions.asking import Talker
from desktop_sessions.convert import OWN_DB, OWN_SECONDS, hear_itself, loudness, right_to_wait
from desktop_sessions.looking import Look
from desktop_sessions.made import Line, Open, Talk, lead

UP, DOWN = Scroll(-1), Scroll(1)
ONE, TWO, THREE = map(click, BUTTONS)
MAILS = {"what": "mail", "apart": ["one", "two"], "broken off": False, "question": "The one about lunch or the one about the car?"}
WHAT = {"what": "words", "apart": [], "broken off": False, "question": "What should it say?"}
GONE = {"what": "cannot", "apart": [], "broken off": False, "question": "There is no such mail in the inbox or the archive."}
ALMOST = {"what": "absent", "apart": ["April"], "broken off": False, "question": "There is none for May, only one for April. Take that?"}


def dialogue(ways, answered, last, react=go_on, named=True, **options):
    """`ways` has for each thing that could be meant what can be done next, by the number that the page shows, and `answered` what is wanted after the answer."""
    page, seen = Page(answered, react, last, **options), set()
    tasks_ = tuple(replace(page.task, next_actions=lambda obs, way=way: way[obs.state["app"]]) for way in ways)
    first = Open("a", "a", "en", "single", "Go", page.task.app, lambda obs: False, lambda obs: lead([way.next_actions(obs) for way in tasks_], named, seen), ways=tasks_, named=named, seen=seen)
    page.task = Talk("a", "a", "en", "single", "Go", page.task.app, page.task.done, first.next_actions, more=(Line("answer", "That one", None),), parts=(first, page.task))
    return page


def search(answered, last, more=(), **options):
    """The page has been looked through once it shows a two. Afterwards `answered` says what can be done, if the user says anything."""
    page = Page(answered, go_on, last, **options)
    first = Look("a", "a", "en", "single", "Go", page.task.app, lambda obs: obs.state["app"] >= 2, lambda obs: [[ONE], [TWO], []][min(obs.state["app"], 2)])
    page.task = Talk("a", "a", "en", "single", "Go", page.task.app, page.task.done, first.next_actions, more=more, parts=(first, page.task)[: 1 + len(more)])
    return page


def early(page, words, clear, steps, last):
    """The user says these words, and the first ones tell what can be done already."""
    page.user.clips = {"Go": SimpleNamespace(words=[{"text": word} for word in words.split()], asked=0.0), "That one": SimpleNamespace(asked=0.0)}
    return replace(page.task.parts[0], done=lambda obs: obs.state["app"] >= last, next_actions=lambda obs: steps[obs.state["app"]]), clear


def play(page, codec, units, asks=None, done="", begins=None):
    model, wrote = Talker(page, codec, random.Random(1), (0, 0), [], False, asks=asks, done=done, begins=begins), []
    model.choice, step = 0, model.step
    model.step = lambda *given: wrote.append(step(*given)) or wrote[-1]
    page.do(model, units)
    return model, [(each.reply.action, each.reply.speech) for each in wrote]


def test_what_is_right_whatever_is_meant_comes_first_and_shows_nothing_yet():
    seen = set()
    assert lead([[THREE], [THREE, ONE]], True, seen) == [THREE] and not seen


def test_it_looks_only_once_for_each_thing_that_the_question_is_going_to_name():
    seen = set()
    assert lead([[ONE], [DOWN]], True, seen) == [DOWN]
    assert lead([[UP], [TWO]], True, seen) == []
    assert lead([[ONE], [DOWN]], True, seen) == []


def test_it_does_not_look_for_what_the_question_does_not_name():
    assert lead([[ONE], [DOWN]], False, set()) == []


def test_it_asks_after_a_second_of_quiet_and_then_waits_for_the_answer(codec):
    page = dialogue([[[ONE], []], [[TWO], []]], [[TWO], []], 1, heard=(1, 1, 1, 1, 1, 1, None, 2))
    model, wrote = play(page, codec, 10, MAILS)
    said = [speech for _, speech in wrote if speech]
    assert [number for number, (_, speech) in enumerate(wrote) if speech] == [*range(1, 1 + len(said))]
    assert "".join(said).split() == MAILS["question"].split()
    assert [action for action, _ in wrote] == [WAIT] * 7 + [at("app.two"), FINISH, WAIT]
    assert model.says == [{"what": "question", "text": MAILS["question"], "unit": 1, "units": len(said), "meanwhile": "nothing is clear"}]
    assert "next_line" in page.notes


def test_it_does_what_is_clear_in_the_second_in_which_it_asks_and_after_it(codec):
    page = dialogue([[[ONE], [THREE], [DOWN], []]] * 2, [[ONE], [THREE], [TWO], []], 3, heard=(1,) * 9)
    page.steps = [[ONE], [THREE], [], []]
    model, wrote = play(page, codec, 4, WHAT)
    assert [action for action, _ in wrote][:2] == [at("app.one"), at("app.three")]
    assert wrote[1][1] and model.says[0]["meanwhile"] == "acts"


@pytest.mark.parametrize("clear", (0, 1, 2, 5))
def test_after_a_request_that_breaks_off_it_does_what_is_clear_and_asks_after_three_seconds(codec, clear):
    page = dialogue([[[ONE]] * clear + [[]]] * 2, [[ONE]] * clear + [[THREE], []], clear + 1, heard=(1,))
    model, wrote = play(page, codec, 6, WHAT | {"broken off": True})
    assert [action for action, _ in wrote] == [at("app.one")] * clear + [WAIT] * (6 - clear)
    assert [number for number, (_, speech) in enumerate(wrote) if speech][0] == model.says[0]["unit"] == 3


def test_its_words_stop_as_soon_as_the_user_speaks(codec):
    page = dialogue([[[ONE], []], [[TWO], []]], [[TWO], []], 1, heard=(1, 1, None, 2))
    model, wrote = play(page, codec, 6, MAILS)
    assert [bool(speech) for _, speech in wrote] == [False, True, False, False, False, False]
    assert model.says[0]["units"] == 1


def test_it_says_what_it_has_done_only_if_that_took_long(codec):
    for steps, spoken in ((asking.LONG, True), (asking.LONG - 1, False)):
        page = Page([[ONE]] * steps + [[]], go_on, last=steps)
        model, wrote = play(page, codec, steps + 4, done="All of it is done")
        assert wrote[steps][0] == FINISH and bool(wrote[steps][1]) == spoken
        assert [each["what"] for each in model.says] == ["done"] * spoken


def test_what_is_clear_is_done_while_the_user_still_speaks(codec):
    page = dialogue([[[ONE], [TWO], []], [[ONE], [THREE], []]], [[ONE], [THREE], []], 2, heard=(None,) * 5 + (1,), words=(1, 2, 3, 4, 5, 5))
    model, wrote = play(page, codec, 8, MAILS, begins=early(page, "Open it, and move that mail", "Open it,", [[ONE], [], []], 1))
    # The third word tells that the first part is over. Nothing is finished as long as the user speaks.
    assert [action for action, _ in wrote] == [WAIT, WAIT, at("app.one")] + [WAIT] * 5
    assert [number for number, (_, speech) in enumerate(wrote) if speech][0] == 5
    assert model.summary()["early"] == 2


def test_text_that_it_types_while_the_user_speaks_is_typed_to_the_end(codec):
    text = "word " * 200
    typing = lambda page, action: setattr(page, "typed", page.typed + action.text) or setattr(page, "number", int(page.typed == text)) if isinstance(action, TypeText) else go_on(page, action)
    page = dialogue([[[Type(text)], [TWO], []], [[Type(text)], [THREE], []]], [[Type(text)], [THREE], []], 2, react=typing, heard=(None, None, 1), words=(9,))
    page.typed = ""
    _, wrote = play(page, codec, 9, MAILS, begins=early(page, "Write it, and move that mail", "Write it,", [[Type(text)], [], []], 1))
    pieces = [action.text for action, _ in wrote if isinstance(action, TypeText)]
    assert wrote[0][0].text == pieces[0] and len(pieces) > 2 and "".join(pieces) == text


def test_without_a_clear_part_it_waits_for_the_end_of_the_request(codec):
    page = dialogue([[[ONE], []], [[TWO], []]], [[TWO], []], 1, heard=(None, None, 1), words=(9,))
    page.user.clips = {"Go": SimpleNamespace(words=[{"text": "Go"}], asked=0.0), "That one": SimpleNamespace(asked=0.0)}
    model, wrote = play(page, codec, 4, MAILS)
    assert [action for action, _ in wrote] == [WAIT] * 4 and "early" not in model.summary()


def test_it_looks_everywhere_before_it_says_that_something_cannot_be_done(codec):
    model, wrote = play(search([], 9, heard=(1,)), codec, 9, GONE)
    said = [number for number, (_, speech) in enumerate(wrote) if speech]
    assert [action for action, _ in wrote] == [at("app.one"), at("app.two"), STUCK] + [WAIT] * 6
    assert said[0] == 2 and "".join(speech for _, speech in wrote).split() == GONE["question"].split()
    assert model.says[0] | {"units": 0} == {"what": "cannot", "text": GONE["question"], "unit": 2, "units": 0}


def test_every_step_of_a_search_says_to_which_place_it_leads(codec):
    page, toward = search([], 9, heard=(1,)), []
    ways = page.task.next_actions
    steps = lambda obs: toward.__setitem__(slice(None), [obs.state["app"]] if obs.state["app"] < 2 else []) or ways(obs)
    page.task = replace(page.task, next_actions=steps, parts=(replace(page.task.parts[0], next_actions=steps, toward=toward),))
    model, wrote = play(page, codec, 4, GONE)
    assert [action for action, _ in wrote] == [at("app.one"), at("app.two"), STUCK, WAIT]
    assert {number: note["place"] for number, note in model.notes.items() if "place" in note} == {0: 0, 1: 1}


def test_after_that_it_does_what_the_user_asks_for_next(codec):
    page = search([[], [], [THREE], []], 3, (Line("ask", "That one", None),), heard=(1,) * 7 + (2,))
    _, wrote = play(page, codec, 11, GONE)
    assert [action for action, _ in wrote] == [at("app.one"), at("app.two"), STUCK] + [WAIT] * 4 + [at("app.three"), FINISH, WAIT, WAIT]


def test_if_something_like_it_is_there_it_asks_and_does_not_give_up(codec):
    page = search([[], [], [THREE], []], 3, (Line("answer", "That one", None),), heard=(1,) * 8 + (2,))
    model, wrote = play(page, codec, 11, ALMOST)
    assert [action for action, _ in wrote] == [at("app.one"), at("app.two")] + [WAIT] * 6 + [at("app.three"), FINISH, WAIT]
    assert wrote[2][1] and model.says[0]["what"] == "question" and model.says[0]["meanwhile"] == "nothing is clear"


def unit(action=None, speech=""):
    return StoredUnit(reply=Reply(action=action, speech=speech))


def test_waiting_for_the_answer_is_right_if_nothing_was_clear_before_the_question():
    quiet, asks, acts = unit(), unit(speech="Which one?"), unit(Status("finish"))
    question = [{"what": "question", "unit": 2}]
    assert right_to_wait([quiet, quiet, asks, quiet, quiet, acts], question, 4.6) == range(4)
    assert right_to_wait([quiet, quiet, acts, quiet, quiet, acts], question, 4.6) == range(0)
    assert right_to_wait([quiet, acts, asks, quiet, quiet, acts], question, 4.6) == range(0)
    assert right_to_wait([quiet, quiet, acts], [{"what": "done", "unit": 2}], 0.0) == range(0)


@pytest.fixture
def clips(tmp_path):
    """The computer says one sentence of three seconds."""
    (tmp_path / "clips").mkdir()
    text, sound = "The one about lunch or the car?", (8000 * np.sin(np.arange(3 * SAMPLE_RATE) / 9)).astype("<i2")
    with wave.open(str(tmp_path / "clips" / f"{clip_id(text)}.wav"), "wb") as file:
        file.setparams((1, 2, SAMPLE_RATE, 0, "NONE", ""))
        file.writeframes(sound.tobytes())
    (tmp_path / "clips.jsonl").write_text(json.dumps({"id": clip_id(text), "sources": [{"name": "a voice", "version": "1", "license": "Apache-2.0"}]}) + "\n", encoding="utf-8")
    return tmp_path, text


def test_the_microphone_hears_the_computer_a_little_later_and_quieter_than_the_user(clips):
    folder, text = clips
    for seed in range(20):
        sound = np.zeros(10 * SAMPLE_RATE, "<i2")
        (heard,), sources = hear_itself(sound, [{"text": text, "unit": 4, "units": 9}], 3000.0, folder, random.Random(seed))
        loud = np.flatnonzero(np.abs(sound) > 0)
        assert OWN_SECONDS[0] <= loud[0] / SAMPLE_RATE - 5 <= OWN_SECONDS[1] + 0.01 and abs(loud[-1] / SAMPLE_RATE - heard["ends"]) < 0.01
        db = 20 * np.log10(loudness(sound[loud[0] : loud[-1]]) / 3000)
        assert abs(db - heard["db"]) < 1 and (heard["db"] == 0 or OWN_DB[0] <= heard["db"] <= OWN_DB[1])
        assert sources == [{"name": "a voice", "version": "1", "license": "Apache-2.0"}]


def test_the_microphone_hears_only_what_the_computer_has_said(clips, monkeypatch):
    folder, text = clips
    monkeypatch.setattr(convert, "OWN_LOUD", 1)
    sound = np.zeros(10 * SAMPLE_RATE, "<i2")
    (heard,), _ = hear_itself(sound, [{"text": text, "unit": 1, "units": 1}], 3000.0, folder, random.Random(1))
    assert abs(heard["ends"] - heard["starts"] - 1) < 0.01 and not np.any(sound[round((heard["ends"] + 0.001) * SAMPLE_RATE) :])
