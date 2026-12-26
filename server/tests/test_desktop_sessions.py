import json
import random
import time
import wave
from types import SimpleNamespace

import numpy as np
import pytest
from closed_loop import tasks
from closed_loop.apps import WebApp
from closed_loop.tasks import TASKS, Obs, Task
from desktops.voice import RATE, Clip, clip_id
from PIL import Image
from sd_server import eventlog
from sd_server.native.format import Click, Codec, Drag, Hover, Press, Result, Scroll, Settings, Status
from sd_server.native.session_file import check, read_audio, write
from task_maker.make import FIRST_CONVERSATION, Picker
from test_native_format import ByteTokenizer
from test_task_maker import task as row_of
from test_task_maker import world  # noqa: F401

from desktop_sessions import made, program, record
from desktop_sessions.convert import convert
from desktop_sessions.program import Program, beside, coming, spoken

FINISH, STUCK, WAIT = Status("finish"), Status("impossible"), None
DONE = Result("succeeded")
BUTTONS = {"app.one": (100, 200, 200, 240), "app.two": (300, 200, 400, 240), "app.three": (500, 200, 600, 240)}


@pytest.fixture
def codec():
    return Codec(ByteTokenizer(), Settings(max_output=400, max_speech=100))


@pytest.fixture(autouse=True)
def at_once(monkeypatch):
    monkeypatch.setattr(program, "LOOK_SECONDS", 0)
    monkeypatch.setattr(program, "DELAY", (0, 0))


class Page:
    """An application that shows a number. `steps` says for each number what can be done next, and `react` what an action does."""

    def __init__(self, steps, react, last, rects=BUTTONS, unseen=(), speaking=0, query=""):
        self.steps, self.react, self.rects, self.unseen, self.speaking = steps, react, rects, unseen, speaking
        self.number, self.loading, self.unit, self.clock = 0, 0, 0, None
        app = WebApp("world/os.html", query)
        self.task = Task("a", "a", "en", "single", "Go", app, lambda obs: obs.state["app"] == last, lambda obs: self.steps[obs.state["app"]])
        self.user, self.desktop = SimpleNamespace(quiet=lambda: None if self.unit < self.speaking else self.observe()), self

    def observe(self):
        desk = {"active": "app", "loading": self.loading > 0, "unseen": [*self.unseen], "pointer": self.unit}
        return Obs({"os": desk, "app": self.number}, self.rects, vt=7000, t=time.monotonic())

    def screen(self):
        return SimpleNamespace(pixels=np.full((720, 1280, 3), 10 * self.number + 100 * (self.loading > 0), np.uint8))

    def start_clock(self, origin):
        self.clock = origin

    def do(self, model, units):
        """Plays the units as native_eval.play does and returns the actions the model wrote."""
        model.start()
        wrote, shown, is_open = [], None, False
        for self.unit in range(units):
            pixels = self.screen().pixels
            screen = None if shown is not None and np.array_equal(pixels, shown) else Image.fromarray(pixels)
            action = model.step(np.zeros(0), screen, DONE if is_open else None, lambda action: self.react(self, action)).reply.action
            wrote.append(action)
            shown, is_open, self.loading = pixels, action not in (None, FINISH, STUCK), max(0, self.loading - 1)
        return wrote


def model(page, codec, slip=None, stir=False, choice=0):
    out = Program(page, codec, random.Random(1), (0, 0), slip, stir)
    out.choice = choice
    return out


def click(name):
    return tasks.Click((name,))


def at(name):
    left, top, right, bottom = BUTTONS[name]
    return Click((round((left + right) / 2 / 1.28), round((top + bottom) / 2 / 0.72)))


def go_on(page, action):
    page.number += isinstance(action, Click)


def test_it_acts_when_the_request_ends_and_whenever_the_screen_shows_the_outcome(codec):
    page = Page([[click("app.one")], [click("app.two")], []], go_on, last=2, speaking=2)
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


def test_a_click_that_missed_is_made_again(codec):
    def hits(page, action):
        page.number += action == at("app.one")

    page = Page([[click("app.one")], []], hits, last=1)
    first, *rest = page.do(ran := model(page, codec, slip="missed"), 5)
    x, y = first.point[0] * 1.28, first.point[1] * 0.72
    assert not any(tasks.contains(box, (x, y)) for box in BUTTONS.values()) and tasks.contains((80, 180, 220, 260), (x, y))
    assert rest == [WAIT, at("app.one"), FINISH, WAIT]
    assert ran.notes[0]["slip"] == "missed" and "slip" not in ran.notes[2]


def test_a_miss_lands_beside_the_target_and_on_nothing_else():
    rects = {"page": (0, 88, 1280, 720), "a": (100, 200, 200, 240), "right": (200, 200, 260, 240), "below": (100, 240, 200, 280), "left": (40, 200, 100, 240)}
    points = {beside("a", rects, random.Random(seed)) for seed in range(50)}
    assert all(100 <= x <= 200 and 186 <= y <= 194 for x, y in points)
    assert beside("a", rects | {"above": (100, 160, 200, 200)}, random.Random(1)) is None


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


def test_what_nobody_can_know_comes_last(codec):
    page = Page([[tasks.Key(("e",)), tasks.Scroll(1), tasks.MoveTo(("app.two",))], [tasks.Key(("a+ctrl",))], []], lambda page, action: setattr(page, "number", page.number + 1), last=2)
    assert page.do(model(page, codec), 3) == [Hover((273, 306)), Press("ctrl+a"), FINISH]


def test_it_scrolls_and_drags_as_far_as_the_reference(codec):
    page = Page([[tasks.Scroll(1)], [tasks.Drag(("app.one",), ("app.two",))], []], lambda page, action: setattr(page, "number", page.number + 1), last=2)
    # A step of the wheel moves the page by 50 pixels, and the reference scrolls by 300.
    assert page.do(model(page, codec), 3) == [Scroll("y", -6), Drag(at("app.one").point, at("app.two").point), FINISH]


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


def test_the_request_comes_after_some_quiet_and_does_not_end_with_a_unit():
    clip = Clip(np.ones(RATE, np.float32), ({"t": 0.2, "end": 0.5, "text": "Go"}, {"t": 0.5, "end": 0.9, "text": "on"}))
    for seed in range(50):
        moved = record.later(clip, random.Random(seed))
        wait = moved.words[0]["t"] - 0.2
        assert 1 <= moved.words[0]["t"] <= 3 and moved.end == pytest.approx(0.9 + wait) and 0.1 <= moved.end % 1 <= 0.85
        assert np.array_equal(moved.sound[round(wait * RATE):], clip.sound) and 0 < np.abs(moved.sound[:round(wait * RATE)]).max() < 0.01


def test_things_happen_at_random_times_unless_the_task_sets_them():
    app = WebApp("world/os.html", "lang=zh&app=shop&popat=9999&newmail=")
    plan = record.arrivals(app, -4, random.Random(0))
    assert plan.keys() == {"docpop", "updnote", "chatin"}
    assert [each.partition("@")[0] for each in plan["chatin"].split(",")] == ["in_lisa", "in_general", "in_tom"]
    times = [t for seed in range(200) for t in coming(f"docpop={record.arrivals(app, -4, random.Random(seed))['docpop']}", "docs")]
    assert min(times) < 0 and max(times) > 55 and all(-4 <= t <= 60 for t in times)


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
    (folder / "result.json").write_text(json.dumps({"task": "made-1", "lines": ["Click."], "notes": {"1": {"slip": "missed"}}}))
    return folder, clips


def test_a_run_becomes_a_session_with_the_times_at_which_everything_happened(ran, tmp_path, codec):
    out = convert("a-1", *ran, tmp_path, codec, {})
    white, gray = out.units[0].screen, out.units[4].screen
    assert [(unit.screen, unit.result, unit.reply.action) for unit in out.units] == [
        (white, None, None), (None, None, Click((100, 100))), (None, DONE, None), (None, None, Click((120, 100))), (gray, DONE, None), (None, None, FINISH), (None, None, None)]
    assert [unit.learn for unit in out.units] == [True, False] + [True] * 5
    assert out.units[3].info == {"sent": 4.11, "started": 4.12, "visible": 4.15, "ended": 4.14}
    assert out.info == {"language": "en", "request": "Click.", "words": [{"t": 1.1, "end": 1.2, "text": "Click"}], "timing": "recorded", "agent": "a model", "task": "made-1", "round": 1}
    write(tmp_path / "list.jsonl", [out])
    assert check([tmp_path / "list.jsonl"], codec) == []
    sound = read_audio(out, tmp_path).reshape(-1)
    loud = np.flatnonzero(np.abs(sound) > 0.1)
    # The clip starts 0.2 s before its first word.
    assert (loud[0], loud[-1]) == (round(0.9 * RATE), round(1.4 * RATE) - 1)
    levels = [np.sqrt((sound[a : a + 800] ** 2).mean()) for a in range(0, len(sound), 800) if not loud[0] - 800 < a <= loud[-1]]
    assert min(levels) > 0.0008 and max(levels) < 0.0012


def test_only_tasks_from_the_training_list_become_training_data(ran, tmp_path, codec):
    model = {"name": "Writer", "version": "2", "license": "Apache-2.0"}
    assert convert("a-1", *ran, tmp_path, codec, {}).split == "test"
    assert convert("a-1", *ran, tmp_path, codec, {"made-2": {"request": "Click.", "sources": [model]}}).split == "test"
    made = convert("a-1", *ran, tmp_path, codec, {"made-1": {"request": "Click.", "sources": [model]}})
    assert made.split == "train" and [source.name for source in made.sources] == ["OpenDive desktop applications", "Writer", "Voices"]
    with pytest.raises(ValueError, match="another request for made-1"):
        convert("a-1", *ran, tmp_path, codec, {"made-1": {"request": "Click twice.", "sources": [model]}})


def test_a_task_starts_on_another_screen_the_second_time(world):  # noqa: F811
    for row in Picker(world, 1).tasks(40):
        again = made.from_elsewhere(row, world.folder.parent, random.Random(1))
        assert {name for name in row if row[name] != again[name]} == {"start"}
        assert {name for name in row["start"] | again["start"] if row["start"].get(name) != again["start"].get(name)} - {"cookie", "apps"}
        assert again["start"].get("chatopen", FIRST_CONVERSATION) not in [change["args"].get("conversation") for change in row["changes"]]


def test_after_an_ignored_click_only_ways_that_the_request_allows_are_left(world):  # noqa: F811
    row = row_of(world, ("mail_move", {"mails": [next(iter(world.mails))], "to": "trash"}), ("product_open", {"product": next(iter(world.products))}))
    ways = made.other_routes(row | {"contents": world.name}, world.folder.parent)
    # Another way to the product types words that nobody has said.
    assert [[change["route"] for change in way["changes"]] for way in ways] == [["tick", "brand"], ["open", "brand"]]


def test_harm_is_what_nobody_asked_for_even_if_it_is_put_back(world, monkeypatch):  # noqa: F811
    monkeypatch.setattr(made, "world", lambda folder: (world, {"a": 1, "b": 1}))
    monkeypatch.setattr(made, "facts", lambda state: state)
    row = {"contents": world.name, "goal": {"set": {"a": 2}}}
    assert made.harm(row, world.folder.parent, [{"a": 1, "b": 1}, {"a": 3, "b": 1}, {"a": 2, "b": 1}]) == []
    assert made.harm(row, world.folder.parent, [{"a": 1, "b": 1}, {"a": 1, "b": 2}, {"a": 2, "b": 1}]) == ["b changed from 1 to 2"]


@pytest.mark.container
def test_a_slip_and_late_loads_on_a_real_desktop(tmp_path, codec, monkeypatch):
    monkeypatch.undo()
    task = TASKS["mail_open_en"]
    clip = Clip(np.zeros(RATE, np.float32), ({"t": 0.2, "end": 0.8, "text": "Open"},))
    row = record.record(task, tmp_path / "run", {line: clip for line in [task.utterance]}, codec, seed=1, late=1.0, stir=True, after=5, slip="missed")
    assert (row["done"], row["ended"], row["log"]) == (True, "finish", [])
    steps = eventlog.load(tmp_path / "run" / "log.jsonl").all("model.step")
    wrote = [codec.read_reply(codec.split(codec.tokenizer.encode(step["wrote"], add_special_tokens=False))).action for step in steps]
    first, second, end = (unit for unit, action in enumerate(wrote) if action)
    assert row["notes"][first]["slip"] == "missed" and row["notes"][first]["target"] == row["notes"][second]["target"]
    assert (second - first, wrote[end], len(steps) - 1 - end) == (2, FINISH, 5)
    # The mail took at least one second longer to open, and something came in after the end.
    assert end - second >= 2 and any("screens" in step for step in steps[end + 1:])
