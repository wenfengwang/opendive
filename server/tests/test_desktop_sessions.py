import json
import random
import re
import shutil
import threading
import time
import wave
from collections import Counter
from dataclasses import replace
from functools import partial
from types import SimpleNamespace

import numpy as np
import pytest
from closed_loop import tasks
from closed_loop.apps import WebApp
from closed_loop.tasks import TASKS, Obs, Task
from desktops.desktop import Desktop
from desktops.episode import User, opened
from desktops.voice import RATE, SILENT, Clip, Voice, clip_id
from PIL import Image
from sd_server import eventlog
from sd_server.native.format import SCROLL_PIXELS_PER_TICK, Click, Codec, Hover, Press, Reply, Result, Scroll, Settings, Status, TypeText, action_to_json
from sd_server.native.session_file import StoredUnit, check, read_audio, write
from sd_server.native.stream import Step
from task_maker.make import FIRST_CONVERSATION, Picker
from task_maker.tasks import merged
from task_pool.facts import facts
from test_native_format import ByteTokenizer
from test_task_maker import task as row_of
from test_task_maker import world  # noqa: F401

from desktop_sessions import final, made, program, record, replay
from desktop_sessions.__main__ import listed
from desktop_sessions.convert import convert, further, needless
from desktop_sessions.desk import with_desk
from desktop_sessions.elsewhere import END, ROW_PIXELS, STARTS, elsewhere, makes_sense, pick
from desktop_sessions.made import Line, Talk, turning
from desktop_sessions.practice import Practice, rest
from desktop_sessions.program import Program, beside, coming, lookalike, resting, spoken

FINISH, STUCK, INTERRUPT, WAIT = Status("finish"), Status("impossible"), Status("interrupt"), None
DONE = Result("succeeded")
BUTTONS = {"app.one": (100, 200, 200, 240), "app.two": (300, 200, 400, 240), "app.three": (500, 200, 600, 240)}


@pytest.fixture
def codec():
    return Codec(ByteTokenizer(), Settings(max_output=400, max_speech=100))


@pytest.fixture(autouse=True)
def at_once(monkeypatch):
    monkeypatch.setattr(program, "LOOK_SECONDS", 0)
    monkeypatch.setattr(program, "DELAY", (0, 0))
    monkeypatch.setattr(program, "WAITS", {1: 1})
    monkeypatch.setattr(program, "SLIP_NOW", 1)


class Page:
    """An application that shows a number. `steps` says for each number what can be done next, and `react` what an action does.

    `heard` has for each unit how many lines have been heard by then, and `words` how many words of the last one. The last of them stays.
    `whole` has the number of whole lines for the units in which the user speaks, if that is not the last one in `heard`."""

    def __init__(self, steps, react, last, rects=BUTTONS, unseen=(), heard=(1,), words=(0,), whole=(), query="", focus=None):
        self.steps, self.react, self.rects, self.unseen, self.focus = steps, react, rects, unseen, focus
        self.number, self.loading, self.unit, self.clock, self.blockers, self.notes, self.busy = 0, 0, 0, None, [], {}, ()
        app = WebApp("world/os.html", query)
        self.task = Task("a", "a", "en", "single", "Go", app, lambda obs: obs.state["app"] == last, lambda obs: self.steps[obs.state["app"]])
        now = lambda values: values[min(self.unit, len(values) - 1)]
        complete = lambda until: now(whole) if whole else max(number or 0 for number in heard[: self.unit + 1])
        self.user = SimpleNamespace(heard=lambda until: now(heard), words=lambda until: now(words), complete=complete, last=lambda: (0, 0.0), clips=None)
        self.voice, self.desktop = SimpleNamespace(zero=0), self

    def observe(self):
        desk = {"active": "app", "loading": self.loading > 0, "unseen": [*self.unseen], "pointer": self.unit, "blockers": self.blockers, "focus": self.focus}
        return Obs({"os": desk, "app": self.number, **self.notes}, self.rects, vt=7000, t=time.monotonic())

    def screen(self):
        return SimpleNamespace(pixels=np.full((720, 1280, 3), 10 * self.number + 100 * (self.loading > 0), np.uint8))

    def start_clock(self, origin):
        self.clock = origin

    def annotate(self, **notes):
        self.notes |= notes

    def then(self, line, last, steps):
        """The user says something after the request, and from then on something else is wanted."""
        first = self.task
        second = replace(first, done=lambda obs: obs.state["app"] == last, next_actions=lambda obs: steps)
        self.task = Talk("a", "a", "en", "single", "Go", first.app, second.done, first.next_actions, more=(line,), parts=(first, second))
        return self

    def do(self, model, units):
        """Plays the units as native_eval.play does and returns the actions the model wrote. An action goes on in the units that are `busy`."""
        model.start()
        wrote, shown, is_open = [], None, False
        for self.unit in range(units):
            pixels = self.screen().pixels
            screen = None if shown is not None and np.array_equal(pixels, shown) else Image.fromarray(pixels)
            is_open, ended = is_open and self.unit in self.busy, is_open and self.unit not in self.busy
            action = model.step(np.zeros(0), screen, DONE if ended else None, lambda action: self.react(self, action)).reply.action
            wrote.append(action)
            shown, is_open, self.loading = pixels, is_open or action not in (None, FINISH, STUCK), max(0, self.loading - 1)
        return wrote


def model(page, codec, slip=None, stir=False, choice=0):
    out = Program(page, codec, random.Random(1), (0, 0), [slip] if slip else [], stir)
    out.choice = choice
    return out


def on_a_list(page, name):
    """The page says that the pointer is over this list already."""
    observe = page.observe

    def there():
        obs = observe()
        obs.state["os"]["pointer"] = name
        return obs

    page.observe = there
    return page


def click(name):
    return tasks.Click((name,))


def at(name):
    left, top, right, bottom = BUTTONS[name]
    return Click((round((left + right) / 2 / 1.28), round((top + bottom) / 2 / 0.72)))


def go_on(page, action):
    page.number += isinstance(action, Click)


def test_it_acts_when_the_request_ends_and_whenever_the_screen_shows_the_outcome(codec):
    page = Page([[click("app.one")], [click("app.two")], []], go_on, last=2, heard=(0, None, 1))
    assert page.do(model(page, codec), 7) == [WAIT, WAIT, at("app.one"), at("app.two"), FINISH, WAIT, WAIT]


def test_nothing_goes_out_while_something_loads(codec):
    def slow(page, action):
        page.number, page.loading = page.number + 1, 4

    page = Page([[click("app.one")], [click("app.two")], []], slow, last=1)
    assert page.do(model(page, codec), 7) == [at("app.one"), WAIT, WAIT, WAIT, FINISH, WAIT, WAIT]


def test_after_an_ignored_click_it_takes_another_way_one_unit_later(codec):
    page = Page([[click("app.one"), click("app.two")], []], go_on, last=1)
    ran = model(page, codec, slip="ignored")
    assert page.do(ran, 5) == [at("app.one"), WAIT, at("app.two"), FINISH, WAIT]
    assert {unit: (note["target"], note.get("slip")) for unit, note in ran.notes.items()} == {0: ("app.one", "ignored"), 2: ("app.two", None)}


class Script:
    """A trained model that writes these actions, one for each unit."""

    def __init__(self, codec, *actions):
        self.settings, self.codec, self.actions = codec.settings, codec, actions

    def start(self):
        self.left = [*self.actions]

    def step(self, sound, screen, result, send):
        action = self.left.pop(0) if self.left else None
        reply = Reply(action=action if action and send(action) is not False else None)
        return Step(reply, self.codec.show(self.codec.encode_reply(reply)), None)


def hits(page, action):
    """Each number has a button of its own, and only that one does something."""
    page.number += isinstance(action, Click) and action.point == at([*BUTTONS][page.number]).point


def practise(page, codec, *actions, allowed=0, units=8, routes=None, harmed=lambda obs: False, **options):
    ran = Practice(page, codec, random.Random(1), (350, 220), model=Script(codec, *actions), routes=routes or [page.task], allowed=allowed, harmed=harmed, **options)
    ran.choice = 0
    wrote = page.do(ran, units)
    return ran, wrote, [unit for unit, note in ran.notes.items() if note.get("learn") is False]


ONE, TWO, THREE = map(at, BUTTONS)
NOWHERE, ELSEWHERE, TWO_POINTED = Click((900, 900)), Click((500, 900)), Hover(TWO.point)


def two_steps(**options):
    return Page([[click("app.one")], [click("app.two")], []], hits, last=2, **options)


def test_a_model_that_does_everything_right_is_left_alone(codec):
    ran, wrote, unlearned = practise(two_steps(heard=(0, 1)), codec, WAIT, ONE, TWO, FINISH, units=6)
    assert (wrote, unlearned, ran.handover) == ([WAIT, ONE, TWO, FINISH, WAIT, WAIT], [], None)


def test_the_program_takes_over_in_the_unit_in_which_the_model_goes_wrong(codec):
    for actions, wrote, why in (
        ([NOWHERE], [ONE, TWO, FINISH, WAIT], "useless"),
        ([ONE, ONE], [ONE, TWO, FINISH, WAIT], "clicks the same place again"),
        ([ONE, FINISH], [ONE, TWO, FINISH, WAIT], "says that the task is over"),
        ([ONE, TWO, TWO], [ONE, TWO, FINISH, WAIT], "acts though the task is done"),
        ([ONE, TWO, FINISH, TWO], [ONE, TWO, FINISH, WAIT], "acts after the end"),
    ):
        page = two_steps()
        ran, did, unlearned = practise(page, codec, *actions, units=4)
        assert (did, unlearned, ran.handover) == (wrote, [], {"unit": len(actions) - 1, "why": why, "held": action_to_json(actions[-1]), "risky": actions[-1] in (ONE, TWO)})
        assert page.number == 2


def test_nobody_learns_the_useless_actions_that_may_go_out(codec):
    third = Click((700, 500))
    ran, wrote, unlearned = practise(two_steps(), codec, NOWHERE, WAIT, ELSEWHERE, WAIT, third, allowed=2)
    assert (wrote, unlearned) == ([NOWHERE, WAIT, ELSEWHERE, WAIT, ONE, TWO, FINISH, WAIT], [0, 1, 2])
    assert ran.summary() == {"allowed": 2, "useless": 3, "handover": {"unit": 4, "why": "useless", "held": action_to_json(third), "risky": False}}


def test_what_the_model_has_done_in_vain_a_moment_before_never_goes_out_again(codec):
    near, others = Click((910, 890)), [Click((900, 500)), Click((900, 700)), Click((700, 900)), Click((500, 500))]
    for actions, why in (
        ([NOWHERE, near], "clicks the same place again"),
        ([NOWHERE, ELSEWHERE, near], "does an earlier step again"),
        ([NOWHERE, Hover((900, 900)), Hover((905, 900))], "does an earlier step again"),
        ([NOWHERE, *others[:3], near], "does an earlier step again"),
        ([ONE, NOWHERE, ONE], "does an earlier step again"),
        ([NOWHERE, *others, near], None),
        ([NOWHERE, Hover((900, 900)), Click((900, 940))], None),
    ):
        ran, wrote, _ = practise(two_steps(), codec, *actions, allowed=6, units=len(actions))
        assert ran.handover == (why and {"unit": len(actions) - 1, "why": why, "held": action_to_json(actions[-1]), "risky": actions[-1] == ONE})
        assert wrote[:-1] == actions[:-1] and (wrote[-1] == actions[-1]) == (why is None)


def test_a_useless_action_that_could_change_something_never_goes_out(codec):
    def why(action, **rects):
        page = Page([[click("app.one")], []], hits, last=1, rects=BUTTONS | {"page": (0, 88, 1280, 720)} | rects)
        ran, _, _ = practise(page, codec, action, allowed=1, units=3)
        return ran.handover and ran.handover["why"]

    there = (600, 300, 700, 340)
    assert [why(at("app.two"), **{name: BUTTONS["app.two"]}) for name in ("mail.row_m1", "calendar.next", "sheet.c_B2")] == ["useless"] * 3
    aim = Click((508, 444))
    assert [why(aim, **{name: there}) for name in ("mail.row_m1", "calendar.next", "sheet.c_B2")] == [None] * 3
    assert [why(aim, **{name: there}) for name in ("mail.m_trash", "chat.send", "settings.sw_wifi")] == ["useless"] * 3
    assert [why(action) for action in (Hover((508, 444)), Press("enter"), TypeText("a"), Click((508, 60)), replace(aim, button="right"))] == [None] + ["useless"] * 4


def test_the_run_ends_as_soon_as_something_is_changed_that_nobody_asked_for(codec):
    ran, wrote, _ = practise(two_steps(), codec, ONE, NOWHERE, allowed=1, units=6, harmed=lambda obs: obs.state["app"] == 1)
    assert (wrote, ran.handover) == ([ONE, STUCK, WAIT, WAIT, WAIT, WAIT], {"unit": 1, "why": "has done harm"})


def test_a_click_on_something_smaller_inside_the_right_element_is_useless(codec):
    for star, why in (((100, 200, 110, 240), None), ((145, 215, 155, 225), "useless")):
        ran, wrote, _ = practise(two_steps(rects=BUTTONS | {"app.star": star}), codec, ONE, TWO, FINISH, units=3)
        assert (wrote, ran.handover and ran.handover["why"]) == ([ONE, TWO, FINISH], why)


def test_the_model_may_not_act_too_early(codec):
    ran, wrote, _ = practise(two_steps(heard=(0, None, 1)), codec, WAIT, ONE, units=6)
    assert (wrote, ran.handover) == ([WAIT, WAIT, ONE, TWO, FINISH, WAIT], {"unit": 1, "why": "acts before the request is over", "held": action_to_json(ONE), "risky": True})

    def slow(page, action):
        hits(page, action)
        page.loading = 3

    ran, wrote, _ = practise(Page([[click("app.one")], [click("app.two")], []], slow, last=2), codec, ONE, TWO, units=8)
    assert (wrote[:4], ran.handover) == ([ONE, WAIT, WAIT, TWO], {"unit": 1, "why": "acts while something loads", "held": action_to_json(TWO), "risky": True})


def test_nobody_learns_to_be_late_and_after_some_seconds_the_program_goes_on(codec):
    ran, wrote, unlearned = practise(two_steps(), codec, WAIT, WAIT, ONE, TWO, FINISH, units=6)
    assert (wrote, unlearned, ran.handover) == ([WAIT, WAIT, ONE, TWO, FINISH, WAIT], [0, 1, 2], None)
    ran, wrote, unlearned = practise(two_steps(), codec, units=8)
    assert (wrote, unlearned, ran.handover) == ([WAIT] * 4 + [ONE, TWO, FINISH, WAIT], [0, 1, 2, 3], {"unit": 4, "why": "never begins"})
    ran, wrote, unlearned = practise(two_steps(), codec, ONE, units=8)
    assert (wrote, unlearned, ran.handover) == ([ONE] + [WAIT] * 4 + [TWO, FINISH, WAIT], [1, 2, 3, 4], {"unit": 5, "why": "stops halfway"})


def test_the_model_may_take_another_way_and_the_program_goes_on_with_it(codec):
    here, there = two_steps(), Page([[click("app.three")], [click("app.one")], []], go_on, last=2)
    there.do(model := Practice(there, codec, random.Random(1), (0, 0), model=Script(codec, THREE, NOWHERE), routes=[here.task, there.task], allowed=0, harmed=lambda obs: False), 1)
    assert (model.route, model.handover) == (1, None)
    page = Page([[click("app.one")], [click("app.two")], []], go_on, last=2)
    ran, wrote, unlearned = practise(page, codec, THREE, NOWHERE, units=4, routes=[here.task, there.task])
    assert (wrote, unlearned, ran.handover["unit"]) == ([THREE, ONE, FINISH, WAIT], [], 1)


def test_pointing_at_a_list_before_the_first_scroll_is_useful_and_nobody_learns_to_scroll_without_it(codec):
    def page():
        def react(page, action):
            page.number += isinstance(action, Scroll)

        return on_a_list(Page([[tasks.Scroll(1)], [tasks.Scroll(1)], []], react, last=2), "app.two")

    down = Scroll("y", -3)
    ran, wrote, unlearned = practise(page(), codec, TWO_POINTED, down, down, FINISH, units=4)
    assert (wrote, unlearned, ran.handover) == ([TWO_POINTED, down, down, FINISH], [], None)
    ran, wrote, unlearned = practise(page(), codec, down, down, FINISH, units=3)
    assert (wrote, unlearned, ran.handover) == ([down, down, FINISH], [0, 1], None)
    ran, _, _ = practise(page(), codec, TWO_POINTED, TWO_POINTED, units=3)
    assert ran.handover["why"] == "does an earlier step again"


def test_the_model_may_search_with_words_of_its_own(codec):
    def types(page, action):
        page.number += isinstance(action, TypeText) and action.text == "green tea" or isinstance(action, Press)

    def tries(*actions):
        page = Page([[tasks.Type("tea")], [tasks.Key(("ctrl+a",))], []], types, last=2)
        own = replace(page.task, next_actions=lambda obs: [[tasks.Type("green tea")], [tasks.Key(("enter",))], []][obs.state["app"]])
        return practise(page, codec, *actions, units=len(actions), worded=lambda words: [own] if words == "green tea" else [])

    ran, wrote, unlearned = tries(TypeText("green tea"), Press("enter"), FINISH)
    assert (wrote, unlearned, ran.handover) == ([TypeText("green tea"), Press("enter"), FINISH], [], None)
    ran, wrote, _ = tries(TypeText("coffee"))
    assert (wrote, ran.handover["why"]) == ([TypeText("tea")], "useless")


def test_the_model_may_cut_a_text_where_it_likes(codec):
    def types(page, action):
        page.number += isinstance(action, TypeText)

    steps = [tasks.Type("Hello there")], [tasks.Key(("ctrl+a",))], []
    ran, wrote, unlearned = practise(Page(steps, types, last=2), codec, TypeText("Hel"), TypeText("lo there"), FINISH, units=4)
    assert (wrote, unlearned, ran.handover) == ([TypeText("Hel"), TypeText("lo there"), FINISH, WAIT], [], None)
    ran, wrote, _ = practise(Page(steps, types, last=2), codec, TypeText("hello"), TypeText("Hello"), units=4)
    assert (wrote, ran.handover) == ([TypeText("hello"), TypeText(" there"), FINISH, WAIT], {"unit": 1, "why": "useless", "held": {"TYPE": "Hello"}, "risky": True})
    assert [rest("Hello, you.", text) for text in ("Hello, you.", "hello you", "hello,", "you", " ", "!")] == ["", ".", " you.", None, None, None]


def spoken_by_the_user(*lines):
    return {line: Clip(np.zeros(0), tuple({"t": n, "end": n + 1, "text": word} for n, word in enumerate(re.findall(r"[\u3400-\u9fff]|[^\W\u3400-\u9fff]+", line)))) for line in lines}


def test_the_old_task_goes_on_until_a_word_calls_it_off_and_the_new_one_begins_once_all_of_the_line_has_been_heard(codec):
    page = Page([[click("app.one")]] * 9, go_on, last=9, heard=(1, None, None, None, None, 2), words=(0, 0, 1, 2, 3, 3))
    page.user.clips = spoken_by_the_user("Go", "Uh no three")
    page.then(Line("correct", "Uh no three", 1), 5, [click("app.three")])
    assert page.do(model(page, codec), 9) == [ONE, ONE, ONE, WAIT, WAIT, THREE, THREE, FINISH, WAIT]


def test_the_old_task_goes_on_while_the_user_adds_something_and_is_not_over_before_the_line_is(codec):
    page = Page([[click("app.one")], [click("app.one")], []], go_on, last=2, heard=(1, None, None, None, 2), words=(0, 1, 2, 3))
    page.user.clips = spoken_by_the_user("Go", "And no three")
    page.then(Line("add", "And no three", 0), 3, [click("app.three")])
    assert page.do(model(page, codec), 7) == [ONE, ONE, WAIT, WAIT, THREE, FINISH, WAIT]


def test_the_work_on_a_request_goes_on_while_the_next_one_follows_and_nothing_is_over_in_between(codec):
    at_once = Line("ask", "And three.", None, soon=True)
    page = Page([[click("app.one")], [click("app.one")], []], go_on, last=2, heard=(None,) * 6 + (2,), whole=(0, 1, 1, 1, 1, 1, 2)).then(at_once, 3, [click("app.three")])
    assert page.do(model(page, codec), 9) == [WAIT, ONE, ONE, WAIT, WAIT, WAIT, THREE, FINISH, WAIT]
    # Between the two requests nobody speaks for a moment.
    page = Page([[click("app.one")], []], go_on, last=1, heard=(1, 1, None, 2)).then(at_once, 2, [click("app.three")])
    assert page.do(model(page, codec), 5) == [ONE, WAIT, WAIT, THREE, FINISH]
    # The first task takes longer than the second request.
    page = Page([[click("app.one")]] * 3 + [[]], go_on, last=3, heard=(None, 2), whole=(1, 2)).then(at_once, 4, [click("app.three")])
    assert page.do(model(page, codec), 6) == [ONE, ONE, ONE, THREE, FINISH, WAIT]


@pytest.mark.parametrize("kind, before, line, clear", [
    ("correct", "Set the volume to twenty percent", "Uh wait make it ten", 2),
    ("correct", "Set the volume to twenty percent", "Make it ten percent", 2),
    ("correct", "Set the volume to twenty percent", "The volume to ten not twenty", 4),
    ("correct", "Set the volume to twenty percent", "Volume to twenty percent", 4),
    ("switch", "Delete the mail from Bob", "Just open the calendar instead", 5),
    ("switch", "Delete the mail from Bob", "Sorry no problem open the calendar", 6),
    ("cancel", "Delete the mail from Bob", "Never mind", 2),
    ("correct", "把声音调到百分之二十", "哎不对调到百分之三十", 2),
    ("correct", "把声音调到百分之二十", "那个声音三十", 5),
    ("correct", "把声音调到百分之二十", "等一下三十", 3),
    ("drop", "把声音调到百分之二十", "不好意思声音那个算了", 10),
    ("drop", "把特别的分别给别人", "特别的分别给别人那个别给了", 11),
])
def test_what_tells_that_the_old_task_is_off(kind, before, line, clear):
    said = [[word["text"] for word in clip.words] for clip in spoken_by_the_user(before, line).values()]
    assert turning(kind, said[1], said[0]) == clear


def test_a_remark_to_somebody_else_tells_nothing(codec):
    page = Page([[click("app.one")]] * 9, go_on, last=9, heard=(1, None, None, 2), words=(0, 1, 3)).then(Line("cancel", "One no two", 0), 2, [click("app.three")])
    page.user.clips = spoken_by_the_user("Go", "One no two")
    page.user.clips["One no two"].words[1]["role"] = "aside"
    assert page.do(ran := model(page, codec), 1) == [ONE] and ran.clear == 3


def test_an_action_that_the_new_task_needs_too_is_not_interrupted(codec):
    for ways, does in (([click("app.three")], INTERRUPT), ([click("app.three"), click("app.one")], WAIT)):
        page = Page([[click("app.one")], [click("app.two")], []], go_on, last=2, heard=(1, 2)).then(Line("switch", "Three.", 0), 2, ways)
        page.busy = (1, 2)
        assert page.do(model(page, codec), 5) == [ONE, does, WAIT, THREE, FINISH]


def test_an_action_that_is_no_longer_wanted_is_interrupted(codec):
    for adds, does in ((False, [at("app.one"), INTERRUPT, WAIT, at("app.three"), FINISH]), (True, [at("app.one"), WAIT, WAIT, at("app.three"), FINISH])):
        page = Page([[click("app.one")], [click("app.two")], []], go_on, last=2, heard=(1, 2)).then(Line("add" if adds else "drop", "And three.", 0), 2, [click("app.three")])
        page.busy = (1, 2)
        assert page.do(model(page, codec), 5) == does


def test_a_long_text_is_typed_to_the_end_only_if_it_is_still_wanted(codec):
    def write(page, action):
        page.number += 1

    text = "word " * 150
    first, *rest = codec.cut_text(text, spare=program.SPARE)
    for adds, does in ((False, [first, WAIT, ONE]), (True, [first, *rest, ONE])):
        page = Page([[tasks.Type(text)], [], []], write, last=9, heard=(1, None, 2)).then(Line("add" if adds else "drop", "And one.", 0), 9, [click("app.one")])
        assert page.do(model(page, codec), len(does)) == does


def test_a_text_counts_as_one_action_however_often_it_is_cut(codec):
    page = Page([[tasks.Type("word " * 150)], [], [], []], lambda page, action: setattr(page, "number", page.number + 1), last=9)
    ran = model(page, codec)
    page.do(ran, 5)
    assert (page.number, ran.acts) == (3, 1)


@pytest.mark.parametrize("acts, seconds", [(0, program.AMID_SECONDS), (1, program.AMID_SECONDS), (2, program.AMID_SECONDS), (None, program.BETWEEN_SECONDS)])
def test_the_user_goes_on_after_so_many_actions_or_when_the_task_is_over(codec, acts, seconds):
    page = Page([[click("app.one")], []], go_on, last=1).then(Line("switch", "Two.", acts), 2, [click("app.two")])
    page.user.clips = {"Go": SILENT, "Two.": Clip(np.zeros(0), ({"t": 0.2, "end": 0.7, "text": "Two"},))}
    ran = model(page, codec)
    ran.start()
    for page.unit in range(3):
        ran.step(np.zeros(0), Image.fromarray(page.screen().pixels), DONE if page.unit else None, lambda action: go_on(page, action))
        if "next_line" in page.notes:
            break
    number, at_time = page.notes["next_line"]
    assert (page.unit, number) == ({0: 0, 1: 1}.get(acts, 1), 1)
    assert seconds[0] - 0.1 < at_time - time.monotonic() < seconds[1] and program.PHASE[0] <= (at_time + 0.7) % 1 <= program.PHASE[1]
    assert not made.due(1, page.observe()) and not made.due(2, page.observe())
    page.annotate(next_line=(1, time.monotonic()))
    assert made.due(1, page.observe())


def test_the_user_waits_until_what_the_line_takes_for_done_is_done(codec):
    for units, comes in ((2, False), (3, True)):
        page = Page([[click("app.one")], [click("app.two")], []], go_on, last=9).then(Line("switch", "Two.", 1, holds=lambda obs: obs.state["app"] == 2), 2, [])
        page.do(model(page, codec), units)
        assert (page.number, "next_line" in page.notes) == (2, comes)


def test_the_next_request_can_follow_after_less_than_a_second(codec):
    page = Page([[click("app.one")], []], go_on, last=1, heard=(0,)).then(Line("ask", "Two.", None, soon=True), 2, [click("app.two")])
    page.user.clips = {"Go": SILENT, "Two.": Clip(np.zeros(0), ({"t": 0.25, "end": 0.75, "text": "Two"},))}
    page.user.last, begins = lambda: (1, 3.5), set()
    for seed in range(40):
        ran = Program(page, codec, random.Random(seed), (0, 0))
        page.do(ran, 2)
        number, begins_at = page.notes["next_line"]
        begins.add(begins_at + 0.25)
        assert number == 1 and program.PHASE[0] <= (begins_at + 0.75) % 1 <= program.PHASE[1]
    assert len(begins) == 40 and 3.7 <= min(begins) < max(begins) <= 4.4


@pytest.mark.parametrize("way, wrote", [(click("app.two"), [WAIT, TWO, FINISH, WAIT]), (click("mail.c_send"), [WAIT, WAIT, TWO, FINISH]), (tasks.Key(("enter",)), [WAIT, WAIT, Press("enter"), FINISH])])
def test_only_what_cannot_be_taken_back_waits_for_a_second_of_silence(codec, way, wrote):
    def react(page, action):
        page.number += action not in (FINISH, None)

    page = Page([[way], []], react, last=1, rects=BUTTONS | {"mail.c_send": BUTTONS["app.two"]}, heard=(None, 1), focus="chat.composer")
    page.user.last, waits = lambda: (1, 1.4), way != click("app.two")
    ran = model(page, codec)
    assert page.do(ran, 4) == wrote
    assert [unit for unit, note in ran.notes.items() if note.get("held")] == [n for n in (1,) if waits]
    assert [note["mark"] for note in ran.notes.values() if "mark" in note] == [{"undo": False}] * waits


def test_it_says_that_everything_is_done_only_after_a_second_of_silence(codec):
    page = Page([[]], go_on, last=0, heard=(None, 1))
    page.user.last = lambda: (1, 1.4)
    ran = model(page, codec)
    assert page.do(ran, 4) == [WAIT, WAIT, FINISH, WAIT]
    assert ran.notes == {1: {"held": True}}


def test_to_save_an_event_and_to_delete_a_mail_can_be_taken_back_or_not():
    event = lambda *guests: Obs({"calendar": {"editor": {"id": "e1", "guests": [*guests]}, "events": [{"id": "e1", "guests": ["p1"]}]}}, {})
    folder = lambda name: Obs({"mail": {"folder": name}}, {})
    assert [final.is_final("calendar.ed_save", event(*guests)) for guests in (("p1",), (), ("p1", "p2"))] == [False, False, True]
    assert [final.is_final("mail.tb_delete", folder(name)) for name in ("inbox", "trash")] == [False, True]


def test_enter_sends_only_what_is_written_in_the_chat():
    at_field = lambda name: Obs({"os": {"focus": name}}, {})
    assert [final.is_final(tasks.Key((keys,)), at_field(name)) for keys, name in (("enter", "chat.composer"), ("enter", "chat.th_composer"), ("enter", "mail.c_to"), ("ctrl+a", "chat.composer"))] == [True, True, False, False]


def test_a_correction_that_follows_at_once_changes_what_is_wanted_at_once(codec):
    page = Page([[click("app.one")]] * 9, go_on, last=9, heard=(1, None, 2), whole=(1, 1, 2)).then(Line("correct", "No three", None, soon=True), 3, [click("app.three")])
    page.user.clips = spoken_by_the_user("Go", "No three")
    assert page.do(model(page, codec), 5)[2] == THREE


def test_a_line_has_been_heard_once_its_last_word_is_over():
    clip = Clip(np.zeros(RATE // 2, np.float32), ({"t": 0.05, "end": 0.3, "text": "Go"},))
    desktop = SimpleNamespace(start_clock=lambda t: None, annotate=lambda **notes: None)
    log = SimpleNamespace(write=lambda *args, **more: None, at=float)
    user = User(SimpleNamespace(utterance="Go", cues=lambda: ()), desktop, Voice(), {"Go": clip}, log, threading.Event())
    begun = time.monotonic()
    user._say(0, "Go")
    assert [user.heard(begun + t) for t in (0, 0.1, 0.2, 0.28, 0.4)] == [0, 0, None, None, 1]
    assert [user.words(begun + t) for t in (0, 0.28, 0.45)] == [0, 0, 1]
    assert user.last() == (1, pytest.approx(begun + 0.3, abs=0.05))
    user.clips["Go on"] = replace(clip, words=(clip.words[0] | {"t": 0.0, "end": 5.0},))
    threading.Timer(0.02, user.over.set).start()
    user._say(1, "Go on")
    assert (user.heard(begun + 1), user.complete(begun + 1), user.last()[0]) == (None, 1, 2)


def test_a_click_that_missed_is_made_again(codec):
    def hits(page, action):
        page.number += action == at("app.one")

    page = Page([[click("app.one")], []], hits, last=1)
    first, *rest = page.do(ran := model(page, codec, slip="missed"), 5)
    x, y = first.point[0] * 1.28, first.point[1] * 0.72
    assert not any(tasks.contains(box, (x, y)) for box in BUTTONS.values()) and tasks.contains((80, 180, 220, 260), (x, y))
    assert rest == [WAIT, at("app.one"), FINISH, WAIT]
    assert ran.notes[0]["slip"] == "missed" and "slip" not in ran.notes[2]


def test_after_a_wrong_click_it_does_what_it_should_have_done(codec):
    rects = {"mail.row_m1": (300, 200, 900, 240), "mail.row_m2": (300, 240, 900, 280), "mail.cb_m2": (310, 250, 330, 270), "mail.star_m2": (340, 250, 360, 270)}

    def react(page, action):
        page.ticked = action == Click((250, 361))
        page.rects = {**rects, "mail.selected": (0, 0, 9, 9)} if page.ticked else rects
        page.number += action == Click((469, 306))

    page = Page([[click("mail.row_m1")], []], react, last=1, rects=rects)
    page.screen = lambda: SimpleNamespace(pixels=np.pad(np.full((20, 1280, 3), 9 * page.ticked, np.uint8), ((0, 700), (0, 0), (0, 0)), constant_values=100 * page.number))
    page.ticked = False
    ran = model(page, codec, slip="wrong")
    assert page.do(ran, 5) == [Click((250, 361)), WAIT, Click((469, 306)), FINISH, WAIT]
    assert ran.notes[0] == {"target": "mail.row_m1", "box": [234, 278, 703, 333], "slip": "wrong", "learn": False, "hit": "mail.cb_m2"} and "slip" not in ran.notes[2]


def test_what_is_easily_taken_for_the_right_one():
    def found(name, state, *others, unseen=()):
        rects = {each: (100, 100 + 40 * n, 200, 130 + 40 * n) for n, each in enumerate([name, *others])}
        obs = Obs(state={"os": {"active": "chat", "unseen": [*unseen]}} | state, rects=rects, vt=0.0, t=0.0)
        return {lookalike(name, obs, random.Random(seed)) for seed in range(60)}

    events = [{"id": id, "title": title, "date": f"2027-07-{day:02}", "start": start} for id, title, day, start in (
        ("a", "Yoga", 5, "18:00"), ("b", "Lunch", 5, "12:00"), ("c", "Call", 6, "18:00"), ("d", "Yoga", 7, "09:00"), ("e", "Review", 8, "10:00"))]
    ev = lambda *ids: [f"calendar.ev_{id}" for id in ids]
    calendar = {"calendar": {"events": events}}
    assert found(*ev("a"), calendar, *ev("b", "c", "d", "e"), "calendar.create") == {*ev("b", "c", "d")}
    assert found(*ev("a"), calendar, *ev("e")) == {*ev("e")} and found(*ev("a"), calendar, *ev("d"), unseen=ev("d")) == {None}
    assert found("calendar.pop_edit", calendar, "calendar.pop_close", "calendar.pop_delete") == {"calendar.pop_close"}

    chat = {"chat": {"active": "ch_b"}}
    assert found("chat.conv_ch_a", chat, "chat.conv_ch_b", "chat.conv_ch_c", "chat.conv_dm_p01", "chat.search") == {"chat.conv_ch_c"}
    assert found("os.app_mail", chat, "os.app_chat", "os.app_sheet") == {"os.app_sheet"}

    sheet = {"sheet": {"sheet": "Tasks", "cells": {"Tasks": dict.fromkeys(("A1", "A2", "A3", "A4", "B1", "B2", "B3", "B4"), {})}}}
    cells = [f"sheet.c_{ref}" for ref in ("B1", "B2", "B4", "B5", "A3")]
    assert found("sheet.c_B3", sheet, *cells) == {"sheet.c_B2", "sheet.c_B4"}
    assert found("sheet.tab_Team", sheet, "sheet.tab_Tasks", "sheet.tab_menu_Tasks", "sheet.tab_Costs") == {"sheet.tab_Costs"}
    assert found("mail.m_archive", {}, "mail.m_delete") == {None}

    # What a trained model often gets wrong in the calendar, in a list and on a slider
    assert found("calendar.view_btn", {}, "calendar.today", "calendar.next", "calendar.create") == {"calendar.today", "calendar.next"}
    assert found("calendar.dp_2027-07-08", {}, "calendar.dp_2027-07-07", "calendar.dp_next", "calendar.mini_2027-07-09") == {"calendar.dp_2027-07-07"}
    assert found("calendar.mini_2027-07-08", {}, "calendar.mini_2027-07-05", "calendar.mini_2027-07-11", "calendar.mini_2027-07-12") == {"calendar.mini_2027-07-12"}
    assert found("calendar.st_09:30", {}, "calendar.st_10:00", "calendar.et_10:00") == {"calendar.st_10:00"}
    assert found("mail.cb_m1", {}, "mail.cb_m2", "mail.row_m1") == {"mail.cb_m2"} and found("shop.title_a", {}, "shop.title_b", "shop.add_b") == {"shop.title_b"}
    volume = [f"settings.vol_tick_{value}" for value in (90, 70, 100, 60, 0)]
    assert found("settings.vol_tick_80", {}, "settings.alertvol_tick_80", *volume, "settings.vol_thumb") == {*volume[:2]}


def test_instead_of_scrolling_to_an_hour_it_clicks_one_that_is_on_the_screen(codec):
    grid = {"calendar.grid": (300, 100, 1200, 700), "calendar.slot_2027-07-08_09:00": (500, 200, 600, 230), "calendar.slot_2027-07-08_09:30": (500, 230, 600, 260), "calendar.ev_a": (510, 202, 590, 228)}
    free, closing, there = Click((430, 340)), Click((547, 153)), Hover((586, 556))
    page = Page([[tasks.MoveTo(("calendar.grid",))], [click("calendar.qc_close")], [tasks.MoveTo(("calendar.grid",))], []],
                lambda page, action: setattr(page, "number", {free: 1, closing: 2, there: 3}.get(action, page.number)), last=3, rects=grid | {"calendar.qc_close": (690, 100, 710, 120)})
    ran = model(page, codec, slip="alike")
    assert page.do(ran, 5) == [free, closing, there, FINISH, WAIT]
    assert ran.notes[0]["hit"] == "calendar.slot_2027-07-08_09:30" and [note.get("learn", True) for note in ran.notes.values()] == [False, True, True]
    # No other slip can take the place of a move.
    page.number, other = 0, model(page, codec, slip="missed")
    assert page.do(other, 1) == [there] and not any("slip" in note for note in other.notes.values())


def test_a_slip_comes_only_where_it_may(codec):
    page = Page([[click("app.one")], [click("app.two")], []], lambda page, action: setattr(page, "number", page.number + 1), last=2)
    ran = model(page, codec, slip="missed")
    ran.at = r"app\.two"
    page.do(ran, 3)
    assert [note.get("slip") for note in ran.notes.values()] == [None, "missed"]


def test_it_leaves_what_it_opened_by_mistake_and_opens_the_right_one(codec):
    rects = {"mail.row_m1": (300, 200, 900, 240), "mail.row_m2": (300, 240, 900, 280), "mail.back": (100, 100, 140, 140)}
    right, wrong, back = Click((469, 306)), Click((469, 361)), Click((94, 167))

    def react(page, action):
        page.number = {right: 2, wrong: 1, back: 0}.get(action, page.number)

    page = Page([[click("mail.row_m1")], [click("mail.back")], []], react, last=2, rects=rects)
    ran = model(page, codec, slip="alike")
    assert page.do(ran, 5) == [wrong, back, right, FINISH, WAIT]
    assert [(note["target"], note.get("hit"), note.get("slip"), note.get("learn", True)) for note in ran.notes.values()] == [
        ("mail.row_m1", "mail.row_m2", "alike", False), ("mail.back", None, None, True), ("mail.row_m1", None, None, True)]


def test_after_a_result_that_changed_nothing_it_waits_as_long_as_agreed(codec, monkeypatch):
    monkeypatch.setattr(program, "WAITS", {1: 2, 2: 6, 3: 2})
    waits = Counter()
    for seed in range(40):
        ran = Program(page := two_steps(), codec, random.Random(seed), (0, 0), ["missed"])
        waits[page.do(ran, 5).index(ONE) - 1] += 1
    assert waits.keys() == {1, 2, 3} and waits[2] > 20


def test_a_slip_can_come_at_any_step(codec, monkeypatch):
    monkeypatch.setattr(program, "SLIP_NOW", 0.5)
    units = set()
    for seed in range(10):
        ran = Program(page := two_steps(), codec, random.Random(seed), (0, 0), ["missed"])
        page.do(ran, 6)
        units |= {unit for unit, note in ran.notes.items() if "slip" in note}
    assert units == {0, 1}


def test_two_slips_never_follow_each_other(codec, monkeypatch):
    monkeypatch.setattr(program, "SLIP_NOW", 1.0)
    ran = Program(page := two_steps(), codec, random.Random(1), (0, 0), ["missed", "missed"])
    page.do(ran, 9)
    assert [note.get("slip") for note in ran.notes.values()] == ["missed", None, "missed", None]


def test_a_miss_lands_beside_the_target_and_on_nothing_else():
    rects = {"page": (0, 88, 1280, 720), "a": (100, 200, 200, 240), "right": (200, 200, 260, 240), "below": (100, 240, 200, 280), "left": (40, 200, 100, 240)}
    points = {beside("a", rects, random.Random(seed)) for seed in range(50)}
    assert all(100 <= x <= 200 and 186 <= y <= 194 for x, y in points)
    assert beside("a", rects | {"above": (100, 160, 200, 200)}, random.Random(1)) is None
    row = {"page": (0, 88, 1280, 720), "row": (0, 200, 600, 240), "a": (560, 205, 598, 235)}
    assert not any(tasks.contains(row["row"], beside("a", row, random.Random(seed))) for seed in range(50))


def test_it_gives_up_when_no_way_has_an_effect(codec):
    page = Page([[click(name) for name in BUTTONS]], lambda page, action: None, last=1)
    assert page.do(model(page, codec), 8) == [at("app.one"), WAIT, at("app.three"), WAIT, at("app.two"), WAIT, STUCK, WAIT]


def test_the_pointer_goes_to_a_button_before_it_can_be_seen(codec):
    rects = {"app.row": (100, 200, 900, 240), "app.bin": (840, 210, 860, 230), "app": (0, 88, 1280, 720)}

    def hover(page, action):
        if isinstance(action, Hover):
            page.unseen = ()
        go_on(page, action)

    page = Page([[click("app.bin")], []], hover, last=1, rects=rects, unseen=("app.bin",))
    assert page.do(model(page, codec), 4) == [Hover((391, 306)), Click((664, 306)), FINISH, WAIT]


@pytest.mark.parametrize("first, wrote", [([], Hover), ([click("app.two")], Click)])
def test_the_pointer_goes_to_a_list_before_the_first_scroll_unless_a_click_has_put_it_there(codec, first, wrote):
    def react(page, action):
        page.number += not isinstance(action, Hover)

    steps = [*([first] if first else []), [tasks.Scroll(1)], [tasks.Scroll(1)], []]
    page = on_a_list(Page(steps, react, last=len(steps) - 1, rects=BUTTONS | {"app.list": (300, 88, 1280, 720)}), "app.list")
    start, *then = page.do(model(page, codec), 5)
    assert isinstance(start, wrote) and then == [Scroll("y", -6), Scroll("y", -6), FINISH, WAIT]


def test_for_scrolling_the_pointer_goes_anywhere_on_the_list_but_not_to_a_message_over_it():
    rects = {"app.list": (300, 100, 1300, 700), "app.row_1": (300, 300, 1300, 340), "os.note": (900, 100, 1300, 700)}
    obs = Obs({"os": {}}, rects, vt=0, t=0)
    places = {resting("app.list", obs, random.Random(seed)) for seed in range(200)}
    assert len(places) == 200 and all(400 <= x <= 900 and 160 <= y <= 640 for x, y in places)
    assert min(x for x, _ in places) < 450 and max(x for x, _ in places) > 850 and min(y for _, y in places) < 200 and max(y for _, y in places) > 600
    assert resting("app.list", replace(obs, rects=rects | {"os.note": (0, 0, 1300, 700)}), random.Random(1)) == (800, 400)


@pytest.mark.parametrize("wanted", [[tasks.Scroll(1)], [click("app.two")]])
def test_it_asks_what_comes_after_a_move_to_know_what_the_move_is_for(codec, wanted):
    page = Page([[tasks.MoveTo(("app.list",))]], lambda page, action: None, last=1, rects=BUTTONS | {"app.list": (300, 88, 1280, 720)})
    page.task = replace(page.task, next_actions=lambda obs: wanted if obs.state["os"]["pointer"] == "app.list" else page.steps[0])
    [move] = page.do(model(page, codec), 1)
    assert isinstance(move, Hover) and (move == Hover((617, 561))) == (wanted != [tasks.Scroll(1)])


def test_what_nobody_can_know_comes_last(codec):
    page = Page([[tasks.Key(("e",)), tasks.Scroll(1), tasks.MoveTo(("app.two",))], [tasks.Key(("a+ctrl",))], []], lambda page, action: setattr(page, "number", page.number + 1), last=2)
    first, *then = page.do(model(page, codec), 3)
    assert isinstance(first, Hover) and then == [Press("ctrl+a"), FINISH]


def test_it_takes_the_last_way_all_the_time_if_it_began_with_it(codec):
    page = Page([[click("app.one"), click("app.two")]] * 2 + [[]], go_on, last=2)
    assert page.do(model(page, codec, choice=-1), 3) == [at("app.two"), at("app.two"), FINISH]


def test_an_answer_is_said_second_by_second(codec):
    page = Page([[tasks.Say("The all-hands meeting is at 4:30 in the big room.")]], go_on, last=1)
    ran, said = model(page, codec), []
    ran.start()
    for page.unit in range(5):
        said.append(ran.step(np.zeros(0), Image.fromarray(page.screen().pixels), None, lambda action: None).reply)
    assert [reply.speech for reply in said] == ["The all-hands meeting", " is at 4:30", " in the big", " room.", ""]
    assert [reply.action for reply in said] == [WAIT, WAIT, WAIT, FINISH, WAIT] and said[3].speech_ends


@pytest.mark.parametrize("text, pieces", [
    ("好的。", ["好的。"]),
    ("会议在明天下午3点，地点是二号会议室。", ["会议在明天", "下午3点，地", "点是二号会", "议室。"]),
])
def test_words_begin_in_the_second_in_which_they_are_spoken(text, pieces):
    assert spoken(text) == pieces and "".join(pieces) == text


def test_the_clock_of_the_pages_moves_on_after_the_end(codec):
    query = "popat=9&docpop=8&updnote=40&chatin=in_lisa%4020,in_tom%4050&newmail="
    assert coming(query, "shop") == [9, 20, 40, 50] and coming(query, "docs") == [8, 20, 40, 50] and coming("popat=off", "shop") == []
    page = Page([[]], go_on, last=0, query=query)
    page.do(model(page, codec, stir=True), 1)
    # 7 seconds have passed since the request, and the next message comes after 20.
    low, high = program.STIR_SECONDS
    assert low - 0.5 < page.clock + 20 - time.monotonic() < high
    page = Page([[]], go_on, last=0, query="updnote=8")
    page.do(model(page, codec, stir=True), 1)
    assert page.clock is None


@pytest.mark.parametrize("first", [0.2, 0.45, 3.0])
def test_a_third_of_the_users_begin_within_the_first_half_second_whatever_comes_before_them_in_the_clip(first):
    sound = np.linspace(0.1, 1, round((first + 0.7) * RATE), dtype=np.float32)
    clip = Clip(sound, ({"t": first, "end": first + 0.3, "text": "Go"}, {"t": first + 0.3, "end": first + 0.7, "text": "on"}))
    begins = []
    for seed in range(600):
        moved = record.later(clip, random.Random(seed))
        begins.append(moved.words[0]["t"])
        assert moved.end == pytest.approx(begins[-1] + 0.7) and 0.1 <= moved.end % 1 <= 0.85
        added = round((begins[-1] - first) * RATE)
        assert np.array_equal(moved.sound[max(0, added):], sound[max(0, -added):]) and np.abs(moved.sound[:max(0, added)]).max(initial=0) < 0.01
    assert min(begins) >= 0.2 and max(begins) > 5.5 and sum(t <= 0.5 for t in begins) / 600 == pytest.approx(1 / 3, abs=0.05)
    others = [t for t in begins if t > 0.5]
    assert all(sum(low < t <= low + 1.1 for t in others) / len(others) == pytest.approx(0.2, abs=0.07) for low in (0.5, 1.6, 2.7, 3.8, 4.9))


def test_things_happen_at_random_times_unless_the_task_sets_them():
    app = WebApp("world/os.html", "lang=zh&app=shop&popat=9999&newmail=")
    plan = record.arrivals(app, -4, random.Random(0))
    assert plan.keys() == {"docpop", "updnote", "chatin"}
    assert [each.partition("@")[0] for each in plan["chatin"].split(",")] == ["in_lisa", "in_general", "in_tom"]
    times = [t for seed in range(200) for t in coming(f"docpop={record.arrivals(app, -4, random.Random(seed))['docpop']}", "docs")]
    assert min(times) < 0 and max(times) > 55 and all(-4 <= t <= 60 for t in times)
    assert record.arrivals(app, -4, random.Random(0), quiet=True) == {"chatin": "", "updnote": "99999"}


def again(page, codec, monkeypatch, *moves):
    monkeypatch.setattr(replay, "facts", lambda state: {"number": state["app"], "mail.m1.unread": time.monotonic()})
    known = [{"action": action, "aims": [{"target": target, "at": [0.25, 0.5]}] if target else [], "about": about} for action, target, about in moves]
    return replay.Replay(page, codec, random.Random(1), (0, 0), moves=known)


CLICK = {"CLICK": [1, 1]}


def test_what_somebody_did_is_done_again_at_the_pace_of_the_model(codec, monkeypatch):
    steps = [[click("app.one")], [tasks.Type("words")], [tasks.Key(("enter",))], []]
    page = Page(steps, lambda page, action: setattr(page, "number", page.number + 1), last=3, heard=(None, 1), rects={"app.one": (400, 300, 800, 340)})
    ran = again(page, codec, monkeypatch, (CLICK, "app.one", "Open it."), ({"TYPE": "a word"}, None, "Type it."), ({"PRESS": "enter"}, None, "Send it."), (CLICK, "app.one", "Again."))
    assert page.do(ran, 6) == [WAIT, Click((391, 444)), TypeText("a word"), Press("enter"), FINISH, WAIT]
    assert ran.notes == {1: {"about": "Open it.", "target": "app.one"}, 2: {"about": "Type it."}, 3: {"about": "Send it."}}


def test_steps_that_brought_nothing_are_marked(codec, monkeypatch):
    numbers = iter((2, 0, 0, 1))
    page = Page([[click("app.one")], [], [click("app.three")]], lambda page, action: setattr(page, "number", next(numbers, 1)), last=1)
    ran = again(page, codec, monkeypatch, *((CLICK, name, "") for name in ("app.two", "app.three", "app.two", "app.one")))
    assert page.do(ran, 7)[-2:] == [FINISH, WAIT]
    assert [note.get("detour", False) for note in ran.notes.values()] == [True, False, True, False]


def test_a_click_on_something_smaller_inside_the_right_element_brings_nothing(codec, monkeypatch):
    for star, useful in (((190, 200, 200, 240), True), ((120, 215, 130, 225), False)):
        page = Page([[click("app.one")], []], lambda page, action: None, last=1, rects=BUTTONS | {"app.star": star})
        ran = again(page, codec, monkeypatch, ({"CLICK": [1, 1]}, "app.one", ""))
        page.do(ran, 1)
        assert ran.useful == [useful]


def test_pointing_at_a_list_before_the_first_scroll_brings_something(codec, monkeypatch):
    page = on_a_list(Page([[tasks.Scroll(1)], []], lambda page, action: setattr(page, "number", int(isinstance(action, Scroll))), last=1), "app.two")
    ran = again(page, codec, monkeypatch, ({"HOVER": [1, 1]}, "app.two", ""), ({"SCROLL": {"axis": "y", "delta": -3}}, None, ""))
    assert page.do(ran, 4) == [Hover((254, 306)), Scroll("y", -3), FINISH, WAIT]
    assert ran.useful == [True, True] and not any("detour" in note for note in ran.notes.values())


@pytest.mark.parametrize("places, wanted, useful, brought_nothing", [
    ("abac", "xyx", "...", [0]),       # there and back
    ("abac", "xyx", "g..", []),        # there to read something, and back
    ("aabcdb", "xxyzv", ".....", [0, 2, 3]),
    ("abcd", "xxx", "...", [0, 1]),    # somewhere else, but still the same to do
])
def test_what_brings_nothing(places, wanted, useful, brought_nothing):
    assert replay.detours(places, [*wanted, None], [each == "g" for each in useful]) == brought_nothing


def test_a_replay_gives_up_if_an_element_does_not_come_back(codec, monkeypatch):
    page = Page([[]], go_on, last=1)
    assert page.do(again(page, codec, monkeypatch, (CLICK, "app.nine", "")), 6) == [WAIT, WAIT, WAIT, STUCK, WAIT, WAIT]


def test_a_replay_closes_what_covers_its_target(codec, monkeypatch):
    def close(page, action):
        page.blockers, page.rects = [], BUTTONS
        page.number += action == Click((98, 306))

    page = Page([[], []], close, last=1, rects={"app.two": BUTTONS["app.two"]})
    page.blockers = [{"id": "note", "modal": False, "dismiss": ["app.two"]}]
    assert page.do(again(page, codec, monkeypatch, (CLICK, "app.one", "")), 4) == [at("app.two"), Click((98, 306)), FINISH, WAIT]


@pytest.fixture
def ran(tmp_path):
    """The folder of a run in which somebody clicked beside a button, then on it, and ended the task, and the folder with the speech."""
    clips, folder, name = tmp_path / "clips", tmp_path / "run", clip_id("Click.")
    for each in (clips / "clips", folder, tmp_path / "audio", tmp_path / "screens"):
        each.mkdir(parents=True)
    row = {"id": name, "lang": "en", "intended": "Click.", "sources": [{"name": "Voices", "version": "1", "license": "MIT", "item": "anna"}],
           "words": [{"t": 0.05, "end": 0.15, "text": "Hush", "role": "other"}, {"t": 0.2, "end": 0.3, "text": "Click", "role": "request"}]}
    (clips / "clips.jsonl").write_text(json.dumps(row) + "\n")
    with wave.open(str(clips / "clips" / f"{name}.wav"), "wb") as file:
        file.setparams((1, 2, RATE, 0, "NONE", ""))
        file.writeframes(np.full(RATE // 2, 8000, "<i2").tobytes())

    log = eventlog.Recorder(folder / "log.jsonl", episode="1", task="made-1", agent="a model", err=0.01)
    log.write("user.word", 1.6, end=1.7, text="Click", line="1", err=0.1)
    wrote = {1: '<tool_call>{"CLICK":[100,100]}</tool_call><|chunk_eos|>', 3: '<tool_call>{"CLICK":[120,100]}</tool_call><|chunk_eos|>', 5: '<tool_call>{"STATUS":"finish"}</tool_call><|chunk_eos|>'}
    seen = {0: {"screens": [1]}, 2: {"results": ["cmd_1"]}, 4: {"screens": [2], "results": ["cmd_2"]}, 5: {"screens": [3]}}
    for unit in range(7):
        log.write("model.step", unit + 1.5, id=unit, end=unit + 1.6, audio=[unit + 0.5, unit + 1.5], wrote=wrote.get(unit, "<|listen|>"), **seen.get(unit, {}))
    for number, unit in ((1, 1), (2, 3)):
        log.write("action.requested", unit + 1.6, action=f"cmd_{number}", command={"type": "computer.click"}, step=unit)
        for t, stage in ((1.61, "sent"), (1.62, "started"), (1.65, "visible")):
            log.write(f"action.{stage}", unit + t, action=f"cmd_{number}")
        log.write("action.finished", unit + 1.64, action=f"cmd_{number}", status="succeeded")
    log.close()
    for number, colour in ((1, "white"), (2, "gray"), (3, "gray")):
        Image.new("RGB", (64, 36), colour).save(folder / f"{number}.png")
    (folder / "result.json").write_text(json.dumps({"task": "made-1", "lines": ["Click."], "notes": {"1": {"slip": "missed", "learn": False}}}))
    return folder, clips


def test_a_run_becomes_a_session_with_the_times_at_which_everything_happened(ran, tmp_path, codec):
    out = convert("a-1", *ran, tmp_path, codec, {})
    white, gray = out.units[0].screen, out.units[4].screen
    assert [(unit.screen, unit.result, unit.reply.action) for unit in out.units] == [
        (white, None, None), (None, None, Click((100, 100))), (None, DONE, None), (None, None, Click((120, 100))), (gray, DONE, None), (None, None, FINISH), (None, None, None)]
    assert [unit.learn for unit in out.units] == [True, False] + [True] * 5
    assert out.units[3].info == {"sent": 4.11, "started": 4.12, "visible": 4.15, "ended": 4.14}
    assert out.info == {"language": "en", "request": "Click.", "words": [{"t": 1.1, "end": 1.2, "text": "Click"}], "timing": "recorded", "agent": "a model", "task": "made-1", "round": 1, "pointer": True, "slips": ["missed"]}
    write(tmp_path / "list.jsonl", [out])
    assert check([tmp_path / "list.jsonl"], codec) == []
    sound = read_audio(out, tmp_path).reshape(-1)
    loud = np.flatnonzero(np.abs(sound) > 0.1)
    # The clip starts 0.2 s before its first word.
    assert (loud[0], loud[-1]) == (round(0.9 * RATE), round(1.4 * RATE) - 1)
    levels = [np.sqrt((sound[a : a + 800] ** 2).mean()) for a in range(0, len(sound), 800) if not loud[0] - 800 < a <= loud[-1]]
    assert min(levels) > 0.0008 and max(levels) < 0.0012


def test_a_clip_that_was_cut_begins_with_the_session(ran, tmp_path, codec):
    log = ran[0] / "log.jsonl"
    log.write_text(log.read_text().replace('"t": 1.6, "end": 1.7', '"t": 0.6, "end": 0.7'))
    out = convert("a-1", *ran, tmp_path, codec, {})
    assert out.info["words"] == [{"t": 0.1, "end": 0.2, "text": "Click"}]
    loud = np.flatnonzero(np.abs(read_audio(out, tmp_path).reshape(-1)) > 0.1)
    assert (loud[0], loud[-1]) == (0, round(0.4 * RATE) - 1)


def test_nobody_learns_to_wait_once_the_user_has_finished_unless_something_loads():
    act, wait = StoredUnit(reply=Reply(action=Click((100, 100)))), StoredUnit()
    stored = [wait, wait, wait, act, replace(wait, result=DONE), StoredUnit(reply=Reply(action=FINISH)), wait, wait, wait, act, wait, replace(act, result=DONE), wait]
    steps = [{"audio": [10 + n, 11 + n]} for n in range(len(stored))]
    states = [{"t": t, "value": {"os": {"loading": loads}}} for t, loads in ((10, False), (12.9, True), (13.2, False), (19.2, True), (19.5, False))]
    log = SimpleNamespace(all={"model.step": steps, "state": states}.get)
    assert needless(log, stored, [11.4]) == {1} and needless(log, stored, [12]) == {1} and needless(log, stored, [11.4, 17.5]) == {1, 7}
    # The user speaks while an action is open.
    assert needless(log, stored, [20.5]) == set()


def test_a_session_says_when_the_old_task_was_called_off_and_when_the_new_one_was_known():
    line = lambda *words: [{"t": t, "end": t + 0.4, "text": text} for t, text in words]
    first, second = line((11, "Open"), (11.5, "it")), line((20, "No"), (20.6, "close"), (21.2, "it"), (22, ""))
    asked = {"text": "Open it.", "starts": 1, "ends": 1.9}
    then = {"text": "No, close it. Hi, Tom!", "starts": 10, "ends": 11.6}
    texts = [asked["text"], then["text"]]
    assert further(["switch"], texts, [first, second], 10) == {
        "requests": [asked, then], "midway": {"kind": "switch", "stops": 10, "goes on": 11, "said": [{"kind": "switch"} | then | {"clear": 10.4}]}}
    assert further(["correct"], texts, [first, second], 10)["requests"] == [asked]
    assert further(["add"], texts, [first, second], 10) == {"requests": [asked, then], "midway": {"kind": "add", "said": [{"kind": "add"} | then]}}


def test_only_tasks_from_the_training_list_become_training_data(ran, tmp_path, codec):
    model = {"name": "Writer", "version": "2", "license": "Apache-2.0"}
    assert convert("a-1", *ran, tmp_path, codec, {}).split == "test"
    assert convert("a-1", *ran, tmp_path, codec, {"made-2": {"request": "Click.", "sources": [model]}}).split == "test"
    made = convert("a-1", *ran, tmp_path, codec, {"made-1": {"request": "Click.", "sources": [model]}})
    assert "dock" not in made.info
    for start in ({"dock": ["mail", "chat"]}, {"bar": "mail,chat"}):
        info = convert("a-1", *ran, tmp_path, codec, {"made-1": {"request": "Click.", "sources": [model], "start": start}}).info
        assert info["dock"] == ["mail", "chat"] and "window" not in info
    assert made.split == "train" and [source.name for source in made.sources] == ["OpenDive desktop applications", "Writer", "Voices"]
    with pytest.raises(ValueError, match="another request for made-1"):
        convert("a-1", *ran, tmp_path, codec, {"made-1": {"request": "Click twice.", "sources": [model]}})


def test_a_session_says_where_the_page_was(ran, tmp_path, codec):
    for window, zoom in (("60,12,1120,540,0.97", 0.97), ("60,12,1120,540", 1)):
        row = {"task": "made-1", "lines": ["Click."], "start": {"bar": "chat,mail", "window": window}}
        (ran[0] / "result.json").write_text(json.dumps(row))
        info = convert("a-1", *ran, tmp_path, codec, {"made-1": {"request": "Click.", "sources": [], "start": {"apps": "mail,chat"}}}).info
        assert (info["dock"], info["window"]) == (["chat", "mail"], {"box": [60, 99, 1120, 540], "zoom": zoom})


def test_a_session_in_real_software_says_which_other_one_it_is_a_pair_with(ran, tmp_path, codec):
    says = {"app": "files", "functions": ["view.star"], "begins": "there", "pair": "made-1b", "look": {"decides": "what"}, "nothing": False}
    info = convert("a-1", *ran, tmp_path, codec, {"made-1": says | {"request": "Click.", "sources": {}}}).info
    assert {name: info[name] for name in says} == says


@pytest.mark.parametrize("wrong, learned", [(0, [True, True]), (1, [False, True]), (2, [False, False])])
def test_nobody_learns_to_go_to_a_place_where_the_thing_is_not(ran, tmp_path, codec, wrong, learned):
    (ran[0] / "result.json").write_text(json.dumps({"task": "made-1", "lines": ["Click."], "notes": {"1": {"place": 0}, "3": {"place": 1}}}))
    row = {"request": "Click.", "sources": {}, "looks": {"places": [["mail.folder", "inbox"], ["mail.search", "Tom"], ["mail.folder", "spam"]], "target": ["mail.row_m1"], "wrong": wrong}, "twin": "made-0"}
    out = convert("a-1", *ran, tmp_path, codec, {"made-1": row})
    assert [unit.learn for unit in out.units] == [True, learned[0], True, learned[1], True, True, True] and (out.info["looks"], out.info["twin"]) == (1, "made-0")
    # If it is nowhere, all of these places have been looked at.
    assert convert("a-1", *ran, tmp_path, codec, {"made-1": row | {"asks": {"what": "cannot", "broken off": False}}}).info["looks"] == 3


def test_a_task_starts_on_another_screen_the_second_time(world, monkeypatch):  # noqa: F811
    for row in Picker(world, 1).tasks(40):
        again = made.from_elsewhere(row, world.folder.parent, random.Random(1))
        assert {name for name in row if row[name] != again[name]} == {"start"}
        assert {name for name in row["start"] | again["start"] if row["start"].get(name) != again["start"].get(name)} - {"cookie", "apps"}
        assert again["start"].get("chatopen", FIRST_CONVERSATION) not in [change["args"]["conversation"] for change in row["changes"] if change["op"] == "chat_open"]
    monkeypatch.setattr("task_maker.make.Picker.there", lambda *_: True)
    assert made.from_elsewhere(row, world.folder.parent, random.Random(1)) == row


def test_every_session_has_a_desk_of_its_own(world):  # noqa: F811
    rows = [*Picker(world, 1).tasks(40)]
    windows = set()
    for number, row in enumerate(rows):
        start = with_desk(row, f"task-{number}", 1)["start"]
        left, top, width, height, zoom = json.loads(f"[{start['window']}]")
        assert min(left, top) >= 0 and left + width <= 1280 and top + height <= 589
        assert 1099 < width / zoom < 1301 and 529 < height / zoom < 611
        assert sorted(start["bar"].split(",")) == sorted(start["apps"].split(","))
        assert start | row["start"] == start
        windows.add(start["window"])
    assert len(windows) == len(rows)


def test_runs_that_only_the_words_or_the_contents_tell_apart_have_the_same_desk():
    row = {"start": {"apps": "mail,calendar,chat,shop"}}
    first = with_desk(row, "a", 1)["start"]
    assert first == with_desk(row | {"twin": "a"}, "a-there", 1)["start"]
    assert first not in (with_desk(row, "b", 1)["start"], with_desk(row, "a", 2)["start"])
    silent, asked = (with_desk(row | {"alone": {"begins": "c", "asks": asks}}, name, 1)["start"] for name, asks in (("c-1", None), ("c-2", 20)))
    assert silent == asked
    own = {"apps": "mail,chat", "bar": "chat,mail", "window": "0,0,1280,589"}
    assert with_desk({"start": own}, "a", 1)["start"] == own


def starts(world, app, op, first, seed=1, **args):  # noqa: F811
    return [start for start in STARTS[app](world, {"op": op, "args": args}, random.Random(seed)) if start.first == first]


def test_a_mail_is_out_of_sight_from_every_end_of_the_list_at_which_a_task_starts(world):  # noqa: F811
    inbox = sorted((mail for mail in world.mails.values() if mail["folder"] == "inbox"), key=lambda mail: mail["time"], reverse=True)
    ways = [[start.before for start in starts(world, "mail", "mail_open", "scroll", mail=mail["id"])] for mail in inbox]
    end, beginning = (("scroll", "mail.list", END),), ()
    # One more mail can come in, which moves all others down.
    assert (len(inbox), ways[0], ways[12], ways[13], ways[-1]) == (27, [end], [end], [beginning], [beginning])


def test_a_step_that_is_done_already_is_one_of_the_task(world):  # noqa: F811
    first, second, *_, last = [mail["id"] for mail in sorted((mail for mail in world.mails.values() if mail["folder"] == "inbox"), key=lambda mail: mail["time"], reverse=True)]
    ways = lambda *mails: [(start.route, [name for _, name, *_ in start.before]) for start in starts(world, "mail", "mail_move", "done", mails=[*mails], to="trash")]
    assert ways(first) == [("open", [f"mail.row_{first}"]), ("tick", [f"mail.cb_{first}"])]
    assert ways(last) == [("open", ["mail.list", f"mail.row_{last}"]), ("tick", ["mail.list", f"mail.cb_{last}"])]
    assert ways(first, second) == [("tick", [f"mail.cb_{first}", f"mail.cb_{second}"])] and ways(first, last) == []
    for change in made.OPERATIONS["cart"].choices(world):
        found = {start.first for first in ("done", "choice", "list") for start in starts(world, "shop", "cart", first, **change)}
        choose = bool(change["color"] or change["size"])
        assert found == (set() if change["product"] in world.cart else {"choice" if choose else "done"} | ({"list"} if change["count"] > 1 else set()))


def test_tasks_of_earlier_lists_count_as_used(world):  # noqa: F811
    tasks = [row | {"id": f"t{n}", "request": "On Monday."} for n, row in enumerate(Picker(world, 1).tasks(60))]
    lists = []
    for _ in range(3):
        lists.append(pick(tasks, world.folder.parent, {"page": 100}, 2, random.Random(1), [row for rows in lists for row in rows]))
    names = [row["as"] for rows in lists for row in rows]
    assert len({*names}) == len(names) and {*Counter(row["id"] for rows in lists for row in rows).values()} == {2} and len(lists[0]) == 50 > len(lists[2])


def test_another_week_is_never_the_week_of_the_event(world):  # noqa: F811
    turn = {"calendar.next": 1, "calendar.prev": -1}
    for event, weeks in (("e_standup", -1), ("e_planning", 0), ("e_quarterly", 1)):
        shown = {sum(turn[name] for _, name in start.before) for seed in range(30) for start in starts(world, "calendar", "event_open", "week", seed, event=event)}
        assert len(shown) > 3 and weeks not in shown


def test_a_cell_is_out_of_sight_until_the_names_of_the_columns_are_back(world):  # noqa: F811
    ticks = lambda row: {start.before[0][2] for seed in range(30) for start in starts(world, "sheet", "cell", "scroll", seed, sheet=next(iter(world.sheets)), cell=f"B{row}", value="1")}
    for row in (2, 9, 10):
        # One turn of the wheel can get lost.
        assert (min(ticks(row)) - 1) * SCROLL_PIXELS_PER_TICK > row * ROW_PIXELS and END in ticks(row)
    assert ticks(12) == set()


@pytest.mark.parametrize("request_, event, same", [
    ("Archive the mail from Ana about the trip.", None, True), ("Archive this email.", None, False), ("把这封归档", None, False), ("把当前页面上的单价改成五十", None, False), ("打开星期三的例会", "e_quarterly", True),
    ("Open the planning meeting.", "e_planning", True), ("Open the quarterly review.", "e_quarterly", False), ("Open the quarterly review on Tuesday.", "e_quarterly", True), ("打开季度总结", "e_quarterly", False),
])
def test_a_request_has_to_mean_the_same_on_every_screen(world, request_, event, same):  # noqa: F811
    assert makes_sense({"request": request_, "changes": [{"op": "event_open" if event else "mail_move", "args": {"event": event} if event else {}}]}, world) == same


def test_a_list_of_starts_changes_nothing_but_the_screen_and_the_way(world, tmp_path):  # noqa: F811
    old = {f"t{n}": row | {"id": f"t{n}", "request": "On Monday."} for n, row in enumerate(Picker(world, 1).tasks(80))}
    rows = pick([*old.values()], world.folder.parent, {"scroll": 20, "page": 60}, 2, random.Random(1))
    # These contents are in one language only, and half of each number is meant for the other one.
    assert Counter(row["first"] for row in rows) == {"scroll": 10, "page": 30} and max(Counter(row["id"] for row in rows).values()) == 2
    there = Counter(each["from"] for row in old.values() for each in elsewhere(row, world, random.Random(1)) if each["first"] == "page")
    taken = Counter(row["from"] for row in rows if row["first"] == "page")
    assert all(taken[screen] >= min(2, count // 3) for screen, count in there.items())
    for row in rows:
        same = old[row["id"]]
        assert {name for name in same if row[name] != same[name]} <= {"start", "changes"} and row["start"]["apps"] == same["start"]["apps"]
        assert [change | {"route": ""} for change in row["changes"]] == [change | {"route": ""} for change in same["changes"]]
    (tmp_path / "list.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows))
    assert [*listed(tmp_path / "list.jsonl")] == [row["as"] for row in rows]


def test_the_way_to_the_first_screen_waits_for_each_page_and_stops_at_what_is_missing():
    sent, looks = [], []

    def act(command):
        sent.append((command["type"], len(looks) and looks[-1]))
        looks.clear()

    def observe():
        looks.append(len(looks) > 1)
        return Obs({"os": {"active": "app", "loading": len(looks) < 3}, "app": min(len(looks), 4)}, BUTTONS, vt=0, t=0)

    desktop = SimpleNamespace(observe=observe, act=act, settle=lambda: sent.append("still"))
    record.prepare(desktop, [("click", "app.one"), ("scroll", "app.two", 60)])
    assert sent == [("computer.click", True), ("computer.move", True), ("computer.scroll", 0), "still"]
    with pytest.raises(ValueError, match="app.four is not on the screen"):
        record.prepare(desktop, [("click", "app.four")])


def test_after_an_ignored_click_only_ways_that_the_request_allows_are_left(world):  # noqa: F811
    row = row_of(world, ("mail_move", {"mails": [next(iter(world.mails))], "to": "trash"}), ("product_open", {"product": next(iter(world.products))}))
    ways = made.other_routes(row | {"contents": world.name}, world.folder.parent)
    # Another way to the product types words that nobody has said.
    assert [[change["route"] for change in way["changes"]] for way in ways] == [["tick", "brand"], ["open", "brand"]]


def test_other_words_that_find_the_product_make_a_way_of_their_own(world, monkeypatch):  # noqa: F811
    monkeypatch.setattr(made, "build", lambda row, worlds, every: row["changes"])
    product = next(i for i in world.products if i not in world.cart)
    buy, dark = ("cart", {"product": product, "color": "", "size": 0, "count": 1}), ("setting", {"name": "appearance", "value": "dark"})
    row = row_of(world, buy, dark) | {"contents": world.name}
    words = " ".join(reversed(world.products[product]["title"].split()[:2]))
    (first, second), = made.worded(row, world.folder.parent, words)
    assert (world.search(product, first["route"]), second) == (words, row["changes"][1])
    assert made.worded(row, world.folder.parent, "something else") == []


def test_harm_is_what_nobody_asked_for_even_if_it_is_put_back(world, monkeypatch):  # noqa: F811
    monkeypatch.setattr(made, "world", lambda folder: (world, {"a": 1, "b": 1}))
    monkeypatch.setattr(made, "facts", lambda state: state)
    row = {"contents": world.name, "goal": {"set": {"a": 2}}}
    assert made.harm(row, world.folder.parent, [{"a": 1, "b": 1}, {"a": 3, "b": 1}, {"a": 2, "b": 1}]) == []
    assert made.harm(row, world.folder.parent, [{"a": 1, "b": 1}, {"a": 1, "b": 2}, {"a": 2, "b": 1}]) == ["b changed from 1 to 2"]


def test_each_line_of_the_user_has_a_goal_of_its_own(world):  # noqa: F811
    first, second = (row_of(world, ("mail_open", {"mail": mail})) for mail in [*world.mails][:2])
    line = {"kind": "correct", "text": "No, the other one.", "when": {"acts": 2}, "changes": second["changes"], "goal": second["goal"]}
    talk = made.made_task(first | {"contents": world.name, "lang": "en", "start": {"app": "mail"}, "request": "Open it.", "lines": [line, line | {"kind": "add", "when": {}}]}, world.folder.parent, False)
    assert [text for text, _ in talk.cues()] == [line["text"]] * 2 and talk.more == (Line("correct", line["text"], 2), Line("add", line["text"], None))
    assert [part.utterance for part in talk.parts] == ["Open it.", line["text"], line["text"]]


def called_off(world, kind, done, **more):  # noqa: F811
    """Two mails were to be deleted. Then the user says something that is not about the second one any more, but about a third."""
    one, two, three = [*world.mails][:3]
    first, second = (row_of(world, *(("mail_move", {"mails": [mail], "to": "trash"}) for mail in mails)) for mails in ((one, two), (three,)))
    line = {"kind": kind, "text": "Not the second one.", "when": {"acts": 2, "done": done}, "changes": second["changes"], "goal": second["goal"]} | more
    return first | {"contents": world.name, "lines": [line]}, *({f"mail.{mail}.folder": "trash"} for mail in (one, two, three))


def test_what_was_called_off_has_to_be_gone_in_the_end_even_if_the_rest_may_stay(world):  # noqa: F811
    row, one, two, three = called_off(world, "switch", [0], stays=True)
    _, part = made.wanted(row, world.folder.parent)
    problems = lambda now: made.wrong(part["goal"], {}, now, part["spare"])
    assert problems(three) == problems(one | three) == []
    assert problems(one | two | three) and problems(two | three) and problems(one)


def test_a_line_waits_only_for_what_it_takes_for_done_and_what_lasts(world, monkeypatch):  # noqa: F811
    row, one, two, _ = called_off(world, "switch", [0])
    monkeypatch.setattr(made, "world", lambda folder: (world, {}))
    monkeypatch.setattr(made, "facts", lambda state: state)
    waits = lambda row: [not made.holds(row, world.folder.parent, 1)(SimpleNamespace(state=now)) for now in ({}, two, one, one | two)]
    assert waits(row) == [True, True, False, False]
    seen = row_of(world, ("mail_open", {"mail": next(iter(world.mails))}))["changes"]
    assert waits(row | {"changes": seen}) == waits(row | {"lines": [{"kind": "ask"}]}) == [False] * 4


@pytest.mark.parametrize("kind, done, before, after, found", [
    ("switch", [0], (0,), (0,), []), ("switch", [0], (0,), (0, 1), ["done"]), ("cancel", [0], (0, 1), (0, 1), ["done"]), ("cancel", [0], (), (0,), ["not done"]), ("correct", [0], (), (0, 1), []),
])
def test_a_line_whose_words_do_not_fit_what_is_done_by_then_is_found(world, monkeypatch, kind, done, before, after, found):  # noqa: F811
    row, *facts = called_off(world, kind, done)
    monkeypatch.setattr(made, "world", lambda folder: (world, {}))
    monkeypatch.setattr(made, "facts", lambda state: {k: v for number in state for k, v in facts[number].items()})
    log = {"user.word": [{"t": 2.0, "end": 2.5, "line": "2"}, {"t": 2.5, "end": 3.0, "line": "2"}], "state": [{"t": 0.0, "value": ()}, {"t": 1.9, "value": before}, {"t": 2.7, "value": after}, {"t": 3.1, "value": (0, 1, 2)}]}
    assert made.misplaced(row, world.folder.parent, SimpleNamespace(all=log.get)) == [f"line 1 comes with mail_move {how}" for how in found]


def test_a_series_asks_for_one_task_after_the_other(world):  # noqa: F811
    rows = [row | {"id": f"t{number}", "request": f"Do {number}.", "sources": [{"name": "Writer"}]} for number, row in enumerate(Picker(world, 1).tasks(40))]
    for row in made.in_series(rows, world.folder.parent, 10, random.Random(1)):
        first, *more = (next(each for each in rows if each["id"] == name) for name in row["id"].split("+"))
        assert (row["request"], row["changes"]) == (first["request"], first["changes"]) and row["sources"] == [{"name": "Writer"}]
        assert [line["text"] for line in row["lines"]] == [each["request"] for each in more] and all(line["kind"] == "ask" and "when" not in line for line in row["lines"])
        # What was asked for before has to stay.
        assert row["lines"][-1]["goal"] == made.merged(world, row["lines"][-1]["changes"])
        assert all(change in row["lines"][-1]["changes"] for each in (first, *more) for change in each["changes"] if not made.OPERATIONS[change["op"]].look)


def test_the_requests_of_a_series_can_follow_each_other_at_once(world):  # noqa: F811
    rows = [row | {"id": f"t{number}", "request": f"Do {number}.", "sources": []} for number, row in enumerate(Picker(world, 1).tasks(40))]
    series = made.in_series(rows, world.folder.parent, 10, random.Random(1), soon=0.5)
    assert {line.get("when", {}).get("soon", False) for row in series for line in row["lines"]} == {False, True}
    for row in series:
        assert [line.soon for line in made.made_task(row, world.folder.parent, False).more] == ["when" in line for line in row["lines"]]


def test_nobody_goes_on_speaking_while_something_is_sent(world):  # noqa: F811
    rows = Picker(world, 1).tasks(8)
    rows += [rows[0] | row_of(world, ("chat_answer", {"message": message, "text": "Fine."})) for message in ("g1", "g2", "g3")]
    rows = [row | {"id": f"t{number}", "request": f"Do {number}.", "sources": []} for number, row in enumerate(rows)]
    series = made.in_series(rows, world.folder.parent, 40, random.Random(1), soon=1.0)
    assert {(before in ("t8", "t9", "t10"), "when" in line) for row in series for before, line in zip(row["id"].split("+"), row["lines"])} == {(False, True), (True, False)}


def test_the_request_before_is_still_wanted_if_the_next_one_follows_at_once(world, monkeypatch):  # noqa: F811
    row, first, second, _ = called_off(world, "ask", [])
    monkeypatch.setattr(made, "world", lambda folder: (world, {}))
    monkeypatch.setattr(made, "facts", lambda state: state)
    log = {"user.word": [{"t": 2.0, "end": 3.0, "line": "2"}], "state": [{"t": 0.0, "value": {}}, {"t": 6.0, "value": first | second}]}
    late = lambda: made.late(row, world.folder.parent, SimpleNamespace(all=log.get))
    assert len(late()) == 2
    row["lines"][0]["when"] = {"soon": True}
    assert late() == []


def test_nobody_asks_for_the_same_thing_twice_in_a_series(world):  # noqa: F811
    rows = Picker(world, 1).tasks(40)
    only_looks = [row for row in rows if all(made.OPERATIONS[change["op"]].look for change in row["changes"])]
    assert only_looks and not any(made.follow(world, [row, other, row]) for row in only_looks for other in rows)
    assert any(made.follow(world, [row, other]) for row in only_looks for other in rows)


def written(folder, codec):
    """The actions of a run and their units."""
    steps = eventlog.load(folder / "log.jsonl").all("model.step")
    actions = [codec.read_reply(codec.split(codec.tokenizer.encode(step["wrote"], add_special_tokens=False))).action for step in steps]
    return [(unit, action) for unit, action in enumerate(actions) if action]


@pytest.mark.container
def test_a_slip_and_late_loads_on_a_real_desktop(tmp_path, codec, monkeypatch):
    monkeypatch.undo()
    monkeypatch.setattr(program, "WAITS", {1: 1})
    monkeypatch.setattr(program, "SLIP_NOW", 1)
    task = TASKS["mail_open_en"]
    clip = Clip(np.zeros(RATE, np.float32), ({"t": 0.2, "end": 0.8, "text": "Open"},))
    row = record.record(task, tmp_path / "run", {line: clip for line in [task.utterance]}, codec, seed=1, late=1.0, stir=True, after=5, worker=partial(Program, slips=["missed"]))
    assert (row["done"], row["ended"], row["log"]) == (True, "finish", [])
    steps = eventlog.load(tmp_path / "run" / "log.jsonl").all("model.step")
    (first, _), (second, _), (end, last) = written(tmp_path / "run", codec)
    assert row["notes"][first]["slip"] == "missed" and row["notes"][first]["target"] == row["notes"][second]["target"]
    assert (second - first, last, len(steps) - 1 - end) == (2, FINISH, 5)
    # The mail took at least one second longer to open, and something came in after the end.
    assert end - second >= 2 and any("screens" in step for step in steps[end + 1:])


@pytest.mark.container
def test_a_meeting_opened_by_mistake_is_closed_again_on_a_real_desktop(tmp_path, codec, monkeypatch):
    monkeypatch.undo()
    monkeypatch.setattr(program, "SLIP_NOW", 1)
    task = TASKS["cal_location_en"]
    clip = Clip(np.zeros(RATE, np.float32), ({"t": 0.2, "end": 0.8, "text": "Change"},))
    row = record.record(task, tmp_path / "run", {task.utterance: clip}, codec, seed=1, quiet=True, worker=partial(Program, slips=["alike"]))
    assert (row["done"], row["ended"], row["log"]) == (True, "finish", [])
    wrong, back, right, *_ = row["notes"].values()
    assert wrong["hit"].startswith("calendar.ev_") and wrong["hit"] != wrong["target"] == right["target"] and back["target"] == "calendar.pop_close"


@pytest.mark.container
def test_a_session_begins_where_the_inputs_before_it_lead_on_a_real_desktop(tmp_path, codec, monkeypatch):
    monkeypatch.undo()
    task = TASKS["mail_open_en"]
    clip = Clip(np.zeros(RATE, np.float32), ({"t": 0.2, "end": 0.8, "text": "Open"},))
    row = record.record(task, tmp_path / "run", {task.utterance: clip}, codec, seed=1, quiet=True, before=[("scroll", "mail.list", END)])
    assert (row["done"], row["ended"], row["log"]) == (True, "finish", [])
    # The pointer has to be on the list before the wheel can turn it.
    assert [*dict.fromkeys(type(action) for _, action in written(tmp_path / "run", codec))] == [Hover, Scroll, Click, Status]


@pytest.mark.container
def test_cookies_that_are_in_the_way_are_declined_on_a_real_desktop(tmp_path, codec, monkeypatch):
    monkeypatch.undo()
    task = TASKS["shop_cookie_lamp_en"]
    clip = Clip(np.zeros(RATE, np.float32), ({"t": 0.2, "end": 0.8, "text": "Add"},))
    # The banner covers the button of the lamp there.
    row = record.record(task, tmp_path / "run", {task.utterance: clip}, codec, seed=1, quiet=True, before=[("scroll", "shop.page", 4)])
    assert (row["done"], row["ended"], row["log"]) == (True, "finish", [])
    assert [note["target"] for note in row["notes"].values()] == ["shop.cookie_reject", "shop.add_p_lamp_nimbus"]


@pytest.mark.container
def test_a_message_is_sent_once_the_user_agrees_and_has_been_quiet_for_a_second_on_a_real_desktop(world, tmp_path, codec, monkeypatch):  # noqa: F811
    monkeypatch.undo()
    args = {"conversation": next(name for name in world.convs if name.startswith("dm_")), "text": "On my way"}
    prepare, last = ([{"op": name, "args": args}] for name in ("chat_write", "chat_send"))
    row = {
        "id": "a", "final": "chat", "contents": "a", "lang": world.lang, "start": {"apps": "mail,chat", "app": "mail", "cookie": "0"}, "changes": prepare, "goal": merged(world, prepare), "request": "Write it.",
        "lines": [{"kind": "ask", "text": "Send it.", "when": {"done": []}, "changes": last, "goal": merged(world, last)}],
    }
    with Desktop(opened(made.made_task(row | {"contents": world.name}, world.folder.parent, any_route=False))) as desktop:
        shutil.copytree(world.folder, tmp_path / "a")
        (tmp_path / "a" / "facts.json").write_text(json.dumps(facts(record.at_rest(desktop).state)), encoding="utf-8")
    clip = Clip(np.zeros(RATE, np.float32), ({"t": 0.2, "end": 0.8, "text": "Go"},))
    out = record.record(made.made_task(row, tmp_path, any_route=False), tmp_path / "run", {"Write it.": clip, "Send it.": clip}, codec, seed=1, quiet=True)
    assert (out["done"], out["ended"], out["log"]) == (True, "finish", [])
    (sent, note), = ((int(unit), note) for unit, note in out["notes"].items() if note.get("target") == "chat.send")
    log = eventlog.load(tmp_path / "run" / "log.jsonl")
    agreed = max(word["end"] for word in log.all("user.word") if word["line"] == "2")
    assert note["mark"] == {"undo": False} and log.all("model.step")[sent]["audio"][1] - agreed >= final.QUIET_SECONDS
