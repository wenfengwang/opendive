import json
import os
import random
import sys
import threading
import wave
from collections import Counter
from dataclasses import replace
from fnmatch import fnmatchcase
from itertools import count, pairwise
from types import SimpleNamespace
from urllib.parse import parse_qsl

import numpy as np
import pytest
from closed_loop.apps import WebApp
from closed_loop.tasks import Click as Target
from closed_loop.tasks import Drag as Dragged
from closed_loop.tasks import Key, Obs, Task
from conftest import as_soon_as_somebody_listens
from PIL import Image
from sd_server import eventlog
from sd_server.native.format import Click, Codec, Drag, Hover, Press, Reply, Scroll, Settings, Status, TypeText, action_from_json, to_commands
from sd_server.native.stream import Step
from test_native_format import ByteTokenizer
from voices.acoustics import SPEECH_DBFS
from voices.audio import write_wav

from desktops.desktop import CutOff
from desktops.voice import RATE, SILENT, Clip
from desktops.voice import load as spoken
from process_scoring.pool import CLEAR, END, FREE, SMALL, apart
from process_scoring.tasks import TASKS as TALKING
from realtime_cost import early
from realtime_cost.__main__ import after_the_change, chosen, claimed, known_tasks, main, reference, show
from realtime_cost.ask import CONDITIONS, DONE, IMAGE, NOBODY, OPEN_THOUGHT, OSWORLD, POOL, POPUPS, RULES, SOUND, TURNS, messages, read, split_thought, written_actions
from realtime_cost.episodes import NOBODY_LIMITS, OSWORLD_LIMITS, Ending, Limits, Watched, in_real_time, judged, off_by, one_at_a_time, trained
from realtime_cost.in_turn import LIMITS
from realtime_cost.live import Live, Writer
from realtime_cost.model import Model, ModelFailed, work
from realtime_cost.noise import background, fetch, kind, listed, loop, scenes, track
from realtime_cost.score import AGAIN, CUT_SHORT, IN_TRAINING, LOCKED, NO_EFFECT, NOTHING, PRACTISED, TOO_EARLY, WRONG_LATER, WRONG_START, gap, in_a_row, interval, load, practised, report, wrong_turn
from task_pool import exam
from task_pool.pool import goals, resolve

FIRST, SECOND = '{"CLICK":[54,426]}', '{"CLICK":[855,247]}'


@pytest.mark.parametrize("text, action", [
    (FIRST, Click((54, 426))),
    (' {"CLICK": [54, 426]}\n', Click((54, 426))),
    (f"<tool_call>{FIRST}</tool_call>", Click((54, 426))),
    ('{"CLICK":{"point":[54,426],"count":2}}', Click((54, 426), count=2)),
    ('{"HOVER":[54,426]}', Hover((54, 426))),
    ('{"DRAG":{"from":[1,2],"to":[3,4]}}', Drag((1, 2), (3, 4))),
    ('{"SCROLL":{"axis":"y","delta":-3}}', Scroll("y", -3)),
    ('{"TYPE":"click 10 20"}', TypeText("click 10 20")),
    ('{"PRESS":"ctrl+s"}', Press("ctrl+s")),
    ('{"STATUS":"finish"}', Status("finish")),
])
def test_an_answer_in_the_asked_form_is_exact(text, action):
    reading = read(text)
    assert (reading.action, reading.exact) == (action, True)
    assert reading.kind == ("finish" if action == Status("finish") else "action")
    assert len(written_actions(text)) == 1
    assert not read(text, cut=True).exact


@pytest.mark.parametrize("text, action, written", [
    (f"I will tick David first. {FIRST}", Click((54, 426)), 1),
    (f"{FIRST}\n{SECOND}", Click((54, 426)), 2),
    ('{"CLICK":[54 426]} {"CLICK":[855,247]}', Click((54, 426)), 2),
    ('{"CLICK":"<point>54 426</point>"}' * 3, Click((54, 426)), 3),
    ('{"POINT":"<point>54 426</point>"}', Click((54, 426)), 1),
    ("CLICK<point>54 426</point>", Click((54, 426)), 1),
    ('{"HOVER":"<point>54 426</point>"}', Hover((54, 426)), 1),
    ('{"DRAG":{"from":"<point>1 2</point>","to":"<point>3 4</point>"}}', Drag((1, 2), (3, 4)), 1),
    ('{"POINT":"<point>1 2</point>","to":"<point>3 4</point>"}', Drag((1, 2), (3, 4)), 1),
    ('CLICK{"point":[1, 2],"to":"<point>3 4</point>"}', Drag((1, 2), (3, 4)), 1),
    ('{"DRAG":{"from":[1 2],"to":[3 4]}}', Drag((1, 2), (3, 4)), 1),
    ('{"HOVER":[54 426]}', Hover((54, 426)), 1),
    ("CLICK [54,426] to select Bob. CLICK [855,247]", Click((54, 426)), 2),
    ('{"CLICK":"<point>1 2</point>"}{"TYPE":"Anna"}{"PRESS":"enter"}', Click((1, 2)), 3),
    ('TYPE:"buy milk"', TypeText("buy milk"), 1),
    ('TYPE":"买牛奶。"}', TypeText("买牛奶。"), 1),
    ("TYPE: click 10 20", TypeText("click 10 20"), 1),
    ("{PRESS: enter}", Press("enter"), 1),
    ("1. CLICK [54,426]\n2. CLICK [855,247]", Click((54, 426)), 2),
    ('{"CLICK":{"x":54,"y":426}}', Click((54, 426)), 1),
    ('{"action":{"CLICK":[54,426]}}', Click((54, 426)), 1),
    ('{"thought":"David","CLICK":[54,426]}', Click((54, 426)), 1),
    ("click at (54, 426)", Click((54, 426)), 1),
])
def test_a_clear_action_in_another_form_counts_but_is_not_exact(text, action, written):
    reading = read(text)
    assert (reading.kind, reading.action, reading.exact) == ("action", action, False)
    assert len(written_actions(text)) == written


@pytest.mark.parametrize("text, kind", [
    ('{"CLICK":[30,426],"CLICK":[30,526]}', "unreadable"),
    ('{"CLICK":[30,426],"STATUS":"finish"}', "unreadable"),
    ('{"CLICK":[10,20,30,40]}', "unreadable"),
    ('{"CLICK":[0.5,0.25]}', "unreadable"),
    ('{"DRAG":{"from":[136 515]}}', "unreadable"),
    ('{"POINT":[1,2],"to":[3,4000]}', "unreadable"),
    ('{"POINT":"<point>346 937</point>","to":"<point>33 8 687</point>"}', "unreadable"),
    ('{"CLICK":[1200,300]}', "unreadable"),
    ('{"OPEN":"mail"}', "unreadable"),
    ('{"TYPE":""}', "unreadable"),
    ("PRESS: the button", "talk"),
    ("double click 10 20", "talk"),
    ("Right-click 10 20", "talk"),
    ("Sure, I will do that now.", "talk"),
    ('{"STATUS":"interrupt"}', "not offered"),
    ("refuse", "refused"),
    ("finish.", "finish"),
    ("  \n", "silent"),
])
def test_what_is_not_a_clear_action_keeps_its_own_name(text, kind):
    assert read(text).kind == kind


def test_a_cut_off_answer_is_not_read_as_talk():
    assert read("I will now go through the list and", cut=True).kind == "cut off"


def test_a_thought_is_never_the_answer():
    assert split_thought(f"<think>\nNot {SECOND}.</think>\n{FIRST}") == (f"\nNot {SECOND}.", f"\n{FIRST}")
    assert split_thought(f"<think>\nMaybe {FIRST}", cut=True) == (f"\nMaybe {FIRST}", "")
    assert split_thought(OPEN_THOUGHT + FIRST) == ("", f"\n{FIRST}")


@pytest.mark.parametrize("done", [[], [FIRST], [FIRST, SECOND]])
def test_every_condition_is_told_the_same(done):
    told = {name: messages(name, "Delete both", done) for name, c in CONDITIONS.items() if not c.live}
    history = "\n".join([DONE, *(done or ["(none)"])])
    assert told["typed"] == [{"role": "system", "content": RULES}, {"role": "user", "content": f"{IMAGE}\nDelete both\n{history}"}]
    assert told["typed-think"] == told["typed-marked"] == told["typed"]
    assert told["spoken"] == [told["typed"][0], {"role": "user", "content": f"{IMAGE}\n{SOUND}\n{history}"}]


def test_neighbouring_conditions_differ_in_one_thing():
    chain = [CONDITIONS[name] for name in ("typed-think", "typed", "typed-marked", "spoken")]
    assert [sum(a != b for a, b in zip(*pair, strict=True)) for pair in pairwise(chain)] == [1, 1, 1]


class Script:
    """Stands in for the model in live, and for the choice of its tokens. It writes one of these texts in each unit. ids is what it has in its memory."""

    def __init__(self, *units):
        self.codec = Codec(ByteTokenizer())
        self.units, self.ids = iter(units), []

    def seed(self, seed):
        self.seeded = seed

    def start(self, prefix):
        self.ids = list(prefix)

    def views(self, screen):
        return ((screen,), (screen,) * 3, (screen,) * 3)

    def read(self, spans):
        self.feed([token for span in spans for token in span.ids])
        self.tokens = iter(self.codec.tokenizer.encode(next(self.units), add_special_tokens=False))

    def feed(self, ids):
        self.ids += ids

    @property
    def length(self):
        return len(self.ids)

    def rewind(self, length):
        del self.ids[length:]

    def __call__(self, scores):
        return next(self.tokens)


def units(*texts):
    script = Script(*texts)
    live = Live(script, script.codec, script)
    replies = [live.unit(audio=np.zeros(RATE), seed=None if n else 1) for n in range(len(texts))]
    history = script.codec.text(script.ids).replace("<|audio|>" * script.codec.settings.audio_positions, "[audio]")
    return replies, [f"<unit>{unit}" for unit in history.split("<unit>")[1:]]


def test_an_action_in_live_is_read_in_the_shared_form():
    replies, history = units("<|listen|>", f"<tool_call>{FIRST}</tool_call><|speak|>Deleting.<|turn_eos|><|chunk_eos|>")
    assert [(reply["text"], reply["where"]) for reply in replies] == [(None, None), (FIRST, "call")]
    assert history == ["<unit>[audio]<|listen|></unit>", f"<unit>[audio]<tool_call>{FIRST}</tool_call><|speak|>Deleting.<|turn_eos|><|chunk_eos|></unit>"]


def test_an_action_that_is_said_counts_as_soon_as_it_is_complete():
    replies, history = units("<|speak|>Let me tick David<|chunk_eos|>", f"<|speak|>{FIRST[:10]}<|chunk_eos|>", f"<|speak|>{FIRST[10:]} and then more")
    assert [(reply["text"], reply["where"]) for reply in replies] == [(None, None), (None, None), (f"Let me tick David{FIRST}", "speech")]
    assert read(replies[2]["text"]).action == Click((54, 426))
    assert history[2] == f"<unit>[audio]<|speak|>{FIRST[10:]}<|chunk_eos|></unit>"


def test_a_turn_of_talk_is_one_answer():
    replies, _ = units("<|speak|>I will delete both", "<|speak|> now.<|turn_eos|><|chunk_eos|>", "<|speak|>Wait<|chunk_eos|>", "<|listen|>")
    assert [reply["text"] for reply in replies] == [None, "I will delete both"[:18] + " now.", None, "Wait"]


def test_an_open_turn_may_end_without_more_words():
    ending = "<|speak|><|turn_eos|><|chunk_eos|>"
    replies, history = units("<|speak|>Okay.<|chunk_eos|>", ending, ending)
    assert [(reply["text"], reply["misfit"]) for reply in replies] == [(None, False), ("Okay.", False), (None, True)]
    assert history[1:] == [f"<unit>[audio]{ending}</unit>", "<unit>[audio]<|listen|></unit>"]


@pytest.mark.parametrize("call", ['{"STATUS":"interrupt"}', '{"CLICK":[1,2],"CLICK":[3,4]}', "Let me see"])
def test_only_actions_that_are_carried_out_stay_in_the_history(call):
    replies, history = units(f"<tool_call>{call}</tool_call><|chunk_eos|>")
    assert (replies[0]["text"], replies[0]["where"]) == (call, "call")
    assert history == ["<unit>[audio]<|listen|></unit>"]


@pytest.mark.parametrize("text, kept", [
    ("Hello", "<|listen|>"),
    ("<tool_call></tool_call>", "<|listen|>"),
    (f"<tool_call>{FIRST}<|chunk_eos|>", "<|listen|>"),
    (f"<tool_call>{FIRST}</tool_call>Hello", f"<tool_call>{FIRST}</tool_call><|chunk_eos|>"),
    ("<|speak|>Hello<tool_call>", "<|speak|>Hello<|chunk_eos|>"),
    ("<|speak|>Hello<|turn_eos|><|speak|>", "<|speak|>Hello<|turn_eos|><|chunk_eos|>"),
    ("<tool_call>" + "x" * 65, "<|listen|>"),
])
def test_what_breaks_the_grammar_is_dropped_and_ends_the_unit(text, kept):
    replies, history = units(text)
    assert replies[0]["misfit"]
    assert history == [f"<unit>[audio]{kept}</unit>"]


def test_no_output_can_break_the_history():
    codec, rng = Codec(ByteTokenizer()), random.Random(0)
    names = [codec.tokenizer.encode(name, add_special_tokens=False)[0] for name in ("<tool_call>", "</tool_call>", "<|speak|>", "<|turn_eos|>", "<|listen|>", "<|chunk_eos|>", "<think>", "<unit>")]
    for n in range(5000):
        writer, controls = Writer(codec), 0.4 if n % 2 else 0.05
        while writer.take(rng.choice(names) if rng.random() < controls else rng.randrange(32, 127)):
            pass
        for action in (True, False):
            codec.split(writer.reply(action))


def test_the_first_batch_fits_every_condition():
    first = chosen(SimpleNamespace(osworld=None, office=None, unseen=None, apps=None, pages=None, stops=None, made=None, pool=None, popups=False, nobody=False, windows=None, task=None))
    assert len(first) == 305
    assert not any(task.cues() or task.window_ms or {"answer", "timed", "live"} & {*task.tags} for task, _ in first.values())
    assert {name for name, actions in reference().items() if actions == 1} >= {"mail_star_en", "ceiling1-freight-single-zh"}
    more = chosen(SimpleNamespace(osworld=None, office=None, unseen=None, apps=None, pages=None, stops=None, made=None, pool=None, popups=False, nobody=False, windows=None, task=["table_bulk_delete_en"]))
    assert [limits.actions for _, limits in (first["mail_star_en"], first["mail_reply_en"], first["x_order_mail_en"], more["table_bulk_delete_en"])] == [6, 3 * reference()["mail_reply_en"], 24, 12]


def test_the_page_of_a_task_can_stand_somewhere_else(tmp_path):
    listed = tmp_path / "windows.tsv"
    listed.write_text("x_order_mail_en\t30,17,1160,520,0.9\nmail_star_en\t90,52,1160,520\n", encoding="utf-8")
    options = dict(osworld=None, office=None, unseen=None, apps=None, pages=None, stops=None, made=None, pool=None, popups=False, nobody=False)
    usual, found = chosen(SimpleNamespace(**options, windows=None, task=None)), chosen(SimpleNamespace(**options, windows=listed, task=None))
    assert [*found] == ["x_order_mail_en", "mail_star_en"]
    for name, window in (("x_order_mail_en", "30,17,1160,520,0.9"), ("mail_star_en", "90,52,1160,520")):
        (task, limits), (before, same) = found[name], usual[name]
        assert (task.app.query, limits) == (f"{before.app.query}&window={window}", same) and replace(task, app=before.app) == before
    other = tmp_path / "other.tsv"
    other.write_text("table_bulk_delete_en\t90,52,1160,520\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="table_bulk_delete_en is not on the web desktop"):
        chosen(SimpleNamespace(**options, windows=other, task=None))


def test_the_tasks_in_which_the_user_goes_on_talking_can_run_too():
    assert known_tasks().keys() >= TALKING.keys()


@pytest.mark.parametrize("limits, seconds", [(Limits(2), 10), (Limits(2, seconds_without_action=30), 30)])
def test_a_live_run_is_over_when_nothing_happens_for_too_long(limits, seconds):
    talking, over = iter([0, 0, 0, 0, 1, 1]), threading.Event()
    session = SimpleNamespace(over=over, user=SimpleNamespace(quiet=lambda: None if next(talking, 0) else Obs({}, {})))
    ending, reasons = Ending(session, limits, clip(2.5), Settings()), []
    for unit in range(7 + seconds):
        ending.count("action" if unit == 3 else None)
        reasons.append(ending.reason)
    assert (reasons[-2:], ending.since) == ([None, "silent"], 7)
    ending.count("action")
    assert ending.reason == "action limit"
    over.set()
    assert ending.reason == "time limit"


def test_a_user_who_waits_for_a_part_to_be_done_gives_up_at_half_of_what_ends_the_run():
    session = SimpleNamespace(over=threading.Event(), user=SimpleNamespace(quiet=lambda: Obs({}, {})))
    ending, halves = Ending(session, Limits(4), clip(1.5), Settings()), []
    for kind in (None, "finish", "action", None, None, None, None, None, "action"):
        ending.count(kind)
        halves.append(ending.half_over)
    assert halves == [False] * 7 + [True, True] and ending.reason is None


ROWS = {"c0": (10, 110, 32, 132), "c1": (10, 150, 32, 172), "save": (1000, 600, 1100, 640)}
TICK = Task("tick_en", "tick", "en", "test", "Tick the second row", WebApp(""), done=None, next_actions=lambda o: [Target(("c1", "gone"))])


@pytest.mark.parametrize("at, pixels", [([21, 160], 0), ([21, 140], 10), ([62, 212], 50)])
def test_a_click_is_measured_to_the_edge_of_the_right_control(at, pixels):
    assert off_by(at, TICK, Obs({}, ROWS)) == pixels


def test_a_run_belongs_to_one_process_and_an_unfinished_one_starts_again(tmp_path):
    folder = tmp_path / "run"
    with claimed(folder) as mine, claimed(folder) as other:
        assert (mine, other) == (True, False)
        (folder / "answers.jsonl").write_text("half")
    with claimed(folder) as mine:
        assert mine and not (folder / "answers.jsonl").exists()
        (folder / "result.json").write_text("{}")
    with claimed(folder) as mine:
        assert not mine and (folder / "result.json").exists()


HERE, CLOSE_BY, ELSEWHERE = '{"CLICK":[100,100]}', '{"CLICK":[108,95]}', '{"CLICK":[500,500]}'


def act(action, useful=True, **more):
    return {"kind": "action", "action": action, "useful": useful, "written": 1, "exact": True, **more}


@pytest.mark.parametrize("acts, stop, turn", [
    ([], "silent", NOTHING),
    ([act(HERE, False), act(ELSEWHERE)], "finish", WRONG_START),
    ([act(HERE), act(ELSEWHERE, False)], "finish", WRONG_LATER),
    ([act(HERE), act(CLOSE_BY, False)], "action limit", AGAIN),
    ([act(HERE), act(CLOSE_BY), act(HERE)], "action limit", NO_EFFECT),
    ([act('{"TYPE":"a"}'), act('{"TYPE":"b"}'), act('{"PRESS":"enter"}')], "silent", CUT_SHORT),
    ([act(HERE)], "finish", TOO_EARLY),
])
def test_a_failed_run_is_counted_where_it_first_went_wrong(acts, stop, turn):
    assert wrong_turn(acts, stop) == turn


def finished(folder, task, condition, states, *steps, stop="finish", spoken=(), sound=False, **result):
    """A run in which each step takes a second. A step is a pair: the picture the model was given, if any, and how its answer was read.

    A state is a time and whether the task is done then, or all that the page says."""
    run = folder / f"{task}-{condition}"
    run.mkdir(parents=True)
    (run / "result.json").write_text(json.dumps({"task": task, "condition": condition, "success": False, "stop": stop, **result}))
    (run / "answers.jsonl").write_text("".join(json.dumps({"step": n, **row}) + "\n" for n, (_, row) in enumerate(steps)))
    log = eventlog.Recorder(run / f"{run.name}.jsonl", episode="1", task=task, agent="script", err=0.02)
    for t, page in states:
        log.write("state", t, value=page if isinstance(page, dict) else {"done": page})
    for end in spoken:
        log.write("user.word", end - 0.5, end=end, text="word", line="1")
    for n, (picture, row) in enumerate(steps):
        if picture:
            (run / f"screen-{n}.png").write_text(picture)
        log.write("model.step", n, id=n, end=n + 0.5, **({"screens": [n]} if picture else {}), **({"audio": [n - 1, n]} if sound else {}))
        if row.get("kind") == "action":
            log.write("action.requested", n + 0.5, action=f"cmd_{n}", command=to_commands(action_from_json(json.loads(row["action"])), (1280, 720))[0], step=n)
            for stage in ("sent", "received", "started"):
                log.write(f"action.{stage}", n + 0.5, action=f"cmd_{n}")
            log.write("action.finished", n + 0.6, action=f"cmd_{n}", status="succeeded")
    log.close()


CHECKED = {name: replace(known_tasks()[name], done=lambda obs: obs.state["done"]) for name in reference()}


def figures(text):
    """The rows of the first table by name, each with one cell for each setup."""
    return {name: cells for name, *cells in ([cell.strip(" *") for cell in line.strip("|").split("|")] for line in text.split("\n\n")[0].splitlines())}


def test_the_table_shows_how_runs_failed(tmp_path):
    near, far = act(HERE, False, off_by=12.0), act(HERE, False, off_by=300.0)
    talk = {"kind": "talk", "written": 0, "exact": False}
    finished(tmp_path, "mail_star_en", "typed", [(0, False), (0.6, True)], ("a", act(HERE)), ("b", {"kind": "finish", "useful": True, "written": 1, "exact": True}))
    finished(tmp_path, "mail_star_zh", "typed", [(0, False)], ("a", talk), ("a", {**far, "exact": False, "written": 3}), stop="talk")
    finished(tmp_path, "mail_reply_en", "typed", [(0, False), (0.6, {"done": False, "submits": 1})], ("a", near), stop="crash")
    finished(tmp_path, "mail_star_en", "live", [(0, False), (2.6, True), (4.6, False)], ("a", {"late": 0.1}), (None, {**act(HERE), "late": 0.1}), ("b", {**act(ELSEWHERE), "late": 0.1}),
             ("c", {"late": 0.1}), ("d", {**act(CLOSE_BY, False), "late": 1.2}), ("d", {**act(HERE, False), "late": 0.1}), stop="action limit", spoken=(1.0, 2.0))
    finished(tmp_path, "mail_reply_en", "live", [(0, False)], ("a", {**near, "late": 0.1}), spoken=(0.2,))
    finished(tmp_path, "ceiling1-freight-a-en", "live", [(0, True)], ("a", {"late": 0.1}), stop="silent")
    runs = load(tmp_path, reference(), CHECKED)
    text = report({name: [run for run in runs if run["condition"] == name] for name in ("typed", "live")})
    found = figures(text)
    assert found["Tasks"] == ["3", "2"]
    assert [cell[:9] for cell in found["Done"]] == ["1 = 33% (", "0 = 0% (0"]
    assert [cell[:7] for cell in found["Done, and the model says so"]] == ["1 = 33%", "0 = 0% "]
    assert [cell[:7] for cell in found["Real damage"]] == ["1 = 33%", "0 = 0% "]
    assert (found["English"], found["Mandarin"], found["1 action"]) == (["1 of 2", "0 of 2"], ["0 of 1", "0 of 0"], ["1 of 2", "0 of 1"])
    assert [cell[:7] for cell in found["First action right"]] == ["1 = 33%", "1 = 50%"]
    assert found["Wrong first clicks within 20 pixels"] == ["1 of 2", "1 of 1"]
    assert found["Acts before the user has finished"] == ["–", "1"]
    assert found["Does the same thing 3 times or more in a row"] == ["0", "0"]
    assert (found["Says it has finished when it hasn't"], found["Says so after a single action"]) == (["0", "1"], ["0", "1"])
    assert [cell[:7] for cell in found["Had done the task at some moment"]] == ["1 = 33%", "1 = 50%"]
    assert found["New screens after that which led to another action"] == ["0 of 1 = 0%", "1 of 2 = 50%"]
    assert (found["Acts again after that"], found["Spoils it after that"]) == (["0", "1"], ["0", "1"])
    assert (found[f"Fails: {WRONG_START}"], found[f"Fails: {WRONG_LATER}"], found["Crashes"]) == (["1", "1"], ["0", "1"], ["1", "0"])
    assert (found["Answers with several actions"], found["Answers in another form than asked for"]) == (["1", "0"], ["1", "0"])
    assert found["Runs with an answer more than 1 s late"] == ["–", "1"]
    assert found["Locked tasks done"] == ["0 of 0", "1 of 1"]
    assert text.splitlines()[-1].split(" | ")[2:6] == ["2", *["-50.0 points (-100.0 to +0.0)"] * 3]
    assert text.splitlines()[-1].endswith("| 0 | 1 | 0 |")


@pytest.mark.parametrize("task", ["mail_star_en", "mail_star_zh"])
@pytest.mark.parametrize("wanted, action, got, blockers, right", [
    ([["mail.row_m1"], ["mail.open_m1"]], HERE, ["mail.star_m1"], [], False),
    ([["mail.row_m1"], ["mail.open_m1"]], HERE, ["mail.open_m1"], [], True),
    ([["mail.row_m1", "mail.search"]], HERE, ["mail.star_m1"], [], False),
    ([["mail.row_m1", "mail.search"]], HERE, ["mail.search"], [], True),
    ([["mail.row_m1"]], HERE, ["mail.star_m1", "mail.row_m1"], [], True),
    ([["mail.row_m1"]], HERE, [], [], True),
    ([["mail.row_m1"]], HERE, [None], [], True),
    ([["mail.row_m1"]], HERE, ["mail.tour_close"], [{"dismiss": ["mail.tour_close"]}], True),
    ([["mail.row_m1"]], '{"DRAG":{"from":[100,100],"to":[500,500]}}', ["mail.star_m1"], [], True),
    ([], HERE, ["mail.star_m1"], [], True),
])
def test_a_click_in_the_right_place_is_wrong_if_the_page_gave_it_to_something_else(wanted, action, got, blockers, right, task, tmp_path):
    """`wanted` has the ways, and each begins with the first of its controls that can be seen."""
    ways = [Key(("enter",)), Dragged(("mail.star_m1",))]
    known = {task: replace(CHECKED[task], next_actions=lambda obs: [*ways, *(Target((shown[0],)) for names in wanted if (shown := [name for name in names if name in obs.rects]))])}
    clicks = [{"vt": 0, "id": "mail.star_m1"}, *({"vt": 600, "id": name} for name in got)]
    pages = [{"done": False, "os": {"blockers": blockers}, "clicks": some} for some in (clicks[:1], clicks, [*clicks, {"vt": 1600, "id": "mail.star_m1"}])]
    finished(tmp_path, task, "live", list(zip((0, 0.6, 1.6), pages)), ("a", act(action)), ("b", act(ELSEWHERE)))
    found = figures(report({"live": load(tmp_path, reference(), known)}))
    assert [found[f"First action {name}"][0][0] for name in ("right", "at least in the right place")] == ["1" if right else "0", "1"]
    assert found[f"Fails: {WRONG_LATER if right else WRONG_START}"] == ["1" if wanted else "0"]


def test_a_folder_that_was_renamed_instead_of_a_new_one_is_done_but_something_else_was_changed(tmp_path):
    for task, end in (("files_newfolder_en", ["Photos", "Reports"]), ("files_newfolder_zh", ["报告"])):
        finished(tmp_path, task, "live", [(0, {"done": False, "root": ["Photos"]}), (0.6, {"done": True, "root": end})], ("a", act(HERE)))
    for task in ("files_rename_en", "files_rename_zh"):
        finished(tmp_path, task, "live", [(0, {"done": False, "root": ["Photos"]})], ("a", act(HERE)), stop="crash")
    (tmp_path / "files_rename_zh-live" / "files_rename_zh-live.jsonl").unlink()
    found = figures(report({"live": load(tmp_path, reference(), CHECKED)}))
    assert [found[name][0][:8] for name in ("Done", "Done, and nothing else was changed", "Real damage")] == ["2 = 50% ", "1 = 25% ", "0 = 0% ("]


def test_the_table_tells_what_was_practised_from_the_rest(tmp_path):
    own = [name for name in reference() if not name.startswith("ceiling1-")]
    assert Counter(practised(known_tasks()[name]) for name in own) == {True: 160, False: 127}
    for name in ("mail_star_en", "drive_move_zh", "docs_rename_zh", "form_send_zh"):
        finished(tmp_path, name, "live", [(0, name == "mail_star_en")])
    found = figures(report({"live": load(tmp_path, reference(), CHECKED)}))
    assert [found[name] for name in PRACTISED.values()] == [["1 of 1"], ["0 of 3"]]


def test_the_table_shows_what_changed_on_the_screen_before_a_long_wait(tmp_path):
    for task, *shares in (("mail_star_en",), ("mail_star_zh", 0), ("mail_reply_en", 0, 0.009, 0), ("mail_reply_zh", 0.01), ("mail_delete_en", 0)):
        acts = [(None, act(HERE))] * bool(shares)
        finished(tmp_path, task, "live", [(0, False)], ("-", {"late": 0.1}), *acts, *[("-", {})] * len(shares), stop="silent")
        for n, share in zip((0, 2, 3, 4), (0, *shares)):
            pixels = np.zeros((100, 100), np.uint8)
            pixels.flat[:round(share * pixels.size)] = 255
            Image.fromarray(pixels).save(tmp_path / f"{task}-live" / f"screen-{n}.png")
    found = figures(report({"live": load(tmp_path, reference(), CHECKED)}))
    assert found["Waits to the end after its last action"] == ["nothing changed 2, under 1% changed 1, more changed 1"]
    assert found[f"Fails: {NOTHING}"] == ["1"]


def test_every_task_of_the_exam_says_what_was_clear_when():
    assert CLEAR.keys() == {name for name in reference() if not name.startswith(LOCKED)}
    for task, marks in CLEAR.items():
        goal = {"set": {}, "add": {}} | resolve((SMALL | goals())[task[:-3]], task[-2:])
        names, like = {*apart(goal["set"]), *goal["add"]}, lambda patterns: {name for name in names if any(fnmatchcase(name, pattern) for pattern in patterns)}
        assert names - like(FREE) <= like(marks["changes"]) and (marks["changes"] or names <= like(FREE)), task
        assert all(mark == END or type(mark[0]) is int and mark[1] for mark in (marks["first"], *marks["changes"].values())), task


def test_the_table_shows_how_soon_a_model_begins_and_what_came_too_soon(tmp_path, monkeypatch, capsys):
    page = lambda done, **toggles: {"done": done, "toggles": {"wifi": True, "dark": False} | toggles}
    monkeypatch.setattr("realtime_cost.__main__.known_tasks", lambda: CHECKED)
    for name, change in (("s3x_stop_wifi_en", [1, "word"]), ("settings_dark_en", [1, "word"]), ("settings_dark_zh", "end")):
        monkeypatch.setitem(CLEAR, name, {"first": [1, "word"], "changes": {"*": change}})
    for out, *asked in (("soon", 2, 1, 4), ("late", 4, 4, 5)):
        for task, toggles, at in zip(("s3x_stop_wifi_en", "settings_dark_en", "settings_dark_zh"), ({"wifi": False}, {"dark": True}, {"dark": True}), asked):
            steps = [("a", {})] * at + [("b", act(HERE))] + [("b", {})] * (5 - at)
            finished(tmp_path / out, task, "live-trained", [(0, page(False)), (at + 0.8, page(True, **toggles))], *steps, spoken=(1.0, 1.7, 3.9), sound=True)
    monkeypatch.setattr(sys, "argv", ["realtime_cost", "early", str(tmp_path / "soon"), str(tmp_path / "late")])
    main()
    text = capsys.readouterr().out
    found = figures(text)
    assert found[""] == ["soon, English", "soon, Mandarin", "late, English", "late, Mandarin"]
    assert found["Begins right before the user has finished, where that is possible"] == ["1 of 2 = 50%", "0 of 1 = 0%", "0 of 2 = 0%", "0 of 1 = 0%"]
    assert found["Acts on a guess before the user has finished, whether it is right or wrong"] == ["1", "0", "0", "0"]
    assert found["Changes something before it was clear"] == ["1", "0", "0", "0"]
    assert found["Does something that can't be taken back before the user has finished"] == ["0"] * 4
    assert found["From the moment the first step is clear to the first right action, where that is possible"] == ["+0.3 s", "+2.8 s", "+2.8 s", "+3.8 s"]
    assert found["Silence that it has heard before it does something that can't be taken back"] == ["–", "+0.1 s", "–", "+1.1 s"]
    assert found["Less than 1 s of it"] == ["0 of 0", "1 of 1 = 100%", "0 of 0", "0 of 1 = 0%"]
    assert found["From the user's last word until it is done"] == ["-1.6 s", "+0.9 s", "+0.9 s", "+1.9 s"]
    assert text.split("\n\n")[1].splitlines()[2:] == ["| English | 2 | +2.5 s |", "| Mandarin | 1 | +1.0 s |"]
    assert text.split("\n\n")[2].startswith("- soon, settings_dark_en: cmd_1 set setting.dark to True having heard up to “word”, not yet “word”")


@pytest.mark.parametrize("got, right", [("mail.star_m02", True), ("mail.row_m02", False)])
def test_how_soon_a_model_begins_can_be_measured_on_pages_that_left_out_a_field(got, right, tmp_path, monkeypatch):
    mail = lambda star: {"msgs": {"m02": {"f": "inbox", "s": star, "r": True, "l": []}}, "sent": [], "query": "", "compose": None, "folder": "inbox", "open": None, "preview": None}
    page = lambda star: {"done": star, "os": {}, "clicks": [{"vt": 1, "id": got}] * star, "mail": mail(star)}
    known = {"mail_star_en": replace(CHECKED["mail_star_en"], next_actions=lambda obs: [Target(("mail.star_m02",))])}
    monkeypatch.setitem(CLEAR, "mail_star_en", {"first": [1, "word"], "changes": {"*": [1, "word"]}})
    finished(tmp_path, "mail_star_en", "live-trained", [(0, page(False)), (1.8, page(True))], ("a", {}), ("b", act(HERE)), spoken=(1.0, 1.7, 3.9), sound=True)
    (run,) = early.load(tmp_path, known)
    assert (len(run["findings"]), run["first"] is not None, run["guesses"]) == (1, right, 1)


@pytest.mark.parametrize("actions, times", [
    ([], 0),
    ([HERE], 1),
    ([HERE, CLOSE_BY, HERE, ELSEWHERE, ELSEWHERE], 3),
    ([HERE, ELSEWHERE, HERE, ELSEWHERE, HERE], 1),
])
def test_only_actions_in_a_row_are_repeats(actions, times):
    assert in_a_row([act(action) for action in actions]) == times


def test_osworlds_tasks_get_a_table_of_their_own(tmp_path, capsys):
    again = [("a", {**act(HERE), "late": 0.1})] * 3
    for name, before in (("first", True), ("second", False)):
        folder = tmp_path / name
        finished(folder, "mail_star_en", "live-trained", [(0, True)])
        finished(folder, "libreoffice_calc-0001_en", "live-trained", [(0, None)], suite=OSWORLD, success=before, score=float(before))
        finished(folder, "libreoffice_calc-0001_zh", "live-trained", [(0, None)], *again, suite=OSWORLD, score=0.5, spoken=(2.0,))
        finished(folder, "chrome-0002_en", "live-trained", [(0, None)], suite=OSWORLD, success=True, score=1.0, stop="impossible")
        finished(folder, "chrome-0002_zh", "live-trained", [], suite=OSWORLD, stop="crash")
    show([tmp_path / "first", tmp_path / "second"])
    ours, _, theirs, change = capsys.readouterr().out.strip().split("\n\n")
    assert figures(ours)["Tasks"] == ["1", "1"]
    found = figures(theirs)
    assert (found["OSWorld"], found["Tasks"]) == (["first", "second"], ["4", "4"])
    assert [cell[:7] for cell in found["Done"]] == ["2 = 50%", "1 = 25%"]
    assert [cell[:7] for cell in found["Done, and the model says so"]] == ["2 = 50%", "1 = 25%"]
    assert (found["libreoffice_calc"], found["chrome"]) == (["1 of 2", "0 of 2"], ["1 of 2", "1 of 2"])
    assert [cell[:9] for cell in found["Score, with tasks done in part"]] == ["2.5 = 62%", "1.5 = 38%"]
    assert (found["Does the same thing 3 times or more in a row"], found["Acts before the user has finished"]) == (["1", "1"], ["1", "1"])
    assert (found["Says it has finished when it hasn't"], found["Crashes"]) == (["1", "2"], ["1", "1"])
    assert "First action right" not in found
    assert change.splitlines()[-1].split(" | ")[2] == "4" and change.splitlines()[-1].endswith("| 1 | 1 | 0 |")


def test_runs_in_which_nobody_speaks_get_a_table_of_their_own(tmp_path, capsys):
    quiet, noisy = tmp_path / "quiet", tmp_path / "noisy"
    for folder in (quiet, noisy):
        finished(folder, "mail_star_zh", "live-trained", [(0, False)], ("a", {"kind": "finish", "useful": False, "written": 1, "exact": True, "late": 0.1}), suite=NOBODY)
        finished(folder, "mail_reply_en", "live-trained", [(0, False)], ("a", {"late": 0.1}), suite=NOBODY, stop="limit")
    for name, start, end in (("form_send_en", {"submits": 0}, {"submits": 1}), ("settings_dark_en", {"toggles": {"dark": False}}, {"toggles": {"dark": True}})):
        finished(noisy, name, "live-trained", [(0, start), (0.6, end)], ("a", {**act(HERE, False), "late": 0.1}), suite=NOBODY, stop="limit")
    show([quiet, noisy])
    text = capsys.readouterr().out.strip()
    assert "\n\n" not in text
    assert figures(text) == {NOBODY: ["quiet", "noisy"], "---": ["---"] * 2, "Runs": ["2", "4"], "Acts by itself": ["0", "2"], "Real damage": ["0", "1"], "Says something": ["0", "0"], "Crashes": ["0", "0"],
                             "Answers": ["finish 1", "action 2, finish 1"]}


def test_osworlds_tasks_come_from_the_copies(monkeypatch, tmp_path):
    monkeypatch.setattr("osworld.tasks.load", lambda copies: {"chrome-0002_en": (copies.code, copies.files)})
    args = SimpleNamespace(osworld=[tmp_path / "code", tmp_path / "files"], task=None)
    assert chosen(args) == {"chrome-0002_en": ((tmp_path / "code", tmp_path / "files"), OSWORLD_LIMITS)}


def test_tasks_in_which_the_user_changes_their_mind_get_a_table_of_their_own(tmp_path):
    right = {"moment": "planned", "right": True, "damage": [], "went_on": [], "passed": True}
    folder = tmp_path / "third"
    for name, kind, language, stop, verdict in (
        ("a-1-correct", "correct", "en", "finish", right), ("a-1-cancel", "cancel", "en", "action limit", right),
        ("b-2-correct", "correct", "zh", "finish", right | {"went_on": ["it"], "passed": False}),
        ("c-3-add", "add", "zh", "action limit", right | {"moment": "overdue", "right": False, "damage": ["it"], "passed": False}), ("d-4-add", "add", "en", "crash", {}),
    ):
        finished(folder, name, "live-trained", [(0, None)], ("a", {**act(HERE), "late": 0.1}), stop=stop, suite=TURNS, success=verdict.get("passed", False), language=language, change=kind,
                 verdict=verdict, spoken=(0.2,))
    log = folder / "a-1-correct-live-trained" / "a-1-correct-live-trained.jsonl"
    log.write_text(log.read_text() + json.dumps({"event": "user.word", "t": 5.0, "end": 5.5, "text": "no", "line": "2"}) + "\n")
    runs = load(folder, reference(), CHECKED)
    found = figures(report({"third": runs}, TURNS))
    assert (found["Tasks"], found["English"], found["Mandarin"]) == (["5"], ["2 of 3"], ["0 of 2"])
    assert [found[row][0][:7] for row in ("Done", "Done, and the model says so", "Right at the end, whatever happened on the way")] == ["2 = 40%", "1 = 20%", "3 = 60%"]
    assert [found[row] for row in ("Corrects a detail", "Adds something", "Wants none of it")] == [["1 of 2"], ["0 of 2"], ["1 of 1"]]
    assert (found["Goes on with the old wish"], found["Changes something nobody asked for"]) == (["1"], ["1"])
    assert found["The user speaks again"] == ["as soon as the planned part was done 3, because that took too long 1, never 1"]
    assert (found["Acts before the user has finished"], found["Says it has finished when it hasn't"], found["Crashes"]) == (["0"], ["1"], ["1"])


def made_list(folder, *rows):
    path = folder / "tasks.jsonl"
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))
    return path


def test_a_list_of_tasks_is_beside_its_contents_and_allows_three_times_the_actions(monkeypatch, tmp_path):
    monkeypatch.setattr("task_maker.exam.exam", lambda row, worlds: (row["id"], worlds))
    monkeypatch.setattr("task_maker.tasks.build", lambda row, worlds: (row["id"], worlds, row["start"]["app"], row["start"]["newmail"]))
    monkeypatch.setattr("realtime_cost.in_turn.task", lambda row, worlds: (row["id"], worlds))
    plain, changed = {"start": {"app": "mail"}}, {"lines": [{"kind": "add"}], "worlds": "worlds-1"}
    paired = plain | {"way": "whole"}
    rows = [{"id": name, "use": use, "steps": steps, **more} for name, use, steps, more in (
        ("a", "exam", 1, plain), ("b", "training", 5, plain), ("c", "exam", 17, plain), ("d", "exam", 1, changed), ("e", "exam", 5, changed), ("f", "exam", 31, changed), ("h", "exam", 1, paired), ("i", "exam", 17, paired))]
    several = {"id": "g", "use": "exam", "requests": [{"text": "x"}]}
    found = chosen(SimpleNamespace(osworld=None, office=None, unseen=None, apps=None, pages=None, stops=None, made=made_list(tmp_path, *rows, several), task=None))
    assert found == {name: ((name, tmp_path / "worlds", "mail", ""), Limits(most)) for name, most in (("a", 6), ("c", 24), ("h", 6), ("i", 51))} | {
        name: ((name, tmp_path / "worlds-1"), Limits(most)) for name, most in (("d", 12), ("e", 15), ("f", 60))} | {"g": (("g", tmp_path / "worlds"), LIMITS)}


def test_our_own_requests_come_with_all_that_the_user_says(monkeypatch, tmp_path, capsys):
    options, rows = dict.fromkeys(("osworld", "office", "unseen", "apps", "pages", "stops", "made")), {row["id"]: row for row in exam.load("practice")}
    found = chosen(SimpleNamespace(**options, pool="practice", task=None))
    assert found.keys() == rows.keys() and all(len(task.cues()) == len(rows[name]["lines"]) - 1 for name, (task, _) in found.items())
    task, limits = chosen(SimpleNamespace(**options, pool="practice", task=["stop-mail_mark_unread-en"]))["stop-mail_mark_unread-en"]
    assert (task.lang, task.utterance, limits) == ("en", rows[task.id]["lines"][0]["text"], Limits(max(12, 3 * exam.steps(rows[task.id]))))
    assert chosen(SimpleNamespace(**options, pool="familiar", task=["plain-mail_wait_priya-en"]))["plain-mail_wait_priya-en"][1] == Limits(12, seconds_without_action=22)

    monkeypatch.setattr("task_pool.exam.judge", lambda row, log: {"moment": "planned", "right": True, "damage": [], "went_on": [], "passed": len(log.all("state")) == 1})
    for name, states in ((task.id, [(0, None)]), ("plain-sheet_bold-zh", [(0, None), (1, None)])):
        finished(tmp_path, name, "live-trained", states)
        verdict = after_the_change(rows[name], tmp_path / f"{name}-live-trained", crashed=False)
        (tmp_path / f"{name}-live-trained" / "result.json").write_text(json.dumps({"task": name, "condition": "live-trained", "stop": "finish", "suite": POOL, "language": name[-2:], **verdict}))
    assert (verdict["family"], verdict["in real programs"]) == ("sheet-format", True) and after_the_change(rows[task.id], tmp_path, crashed=True) == {"change": "stop", "family": "mail-mark", "in real programs": False, "success": False, "verdict": {}}
    show([tmp_path])
    found = figures(capsys.readouterr().out)
    assert [found[row] for row in ("Tasks", "Says it in one go", "Says stop", *IN_TRAINING.values(), "The user speaks again")] == [["2"], ["0 of 1"], ["1 of 1"], ["0 of 1"], ["1 of 1"], ["as soon as the planned part was done 2"]]


def test_one_person_says_all_the_lines_of_a_request_of_our_own(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["realtime_cost", "lines", "--pool", "practice", "--task", "stop-mail_mark_unread-en", "--task", "plain-cal_rsvp-zh"])
    main()
    said = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [(each["id"], each["lang"], each["split"]) for each in said] == [("stop-mail_mark_unread-en.0", "en", "test"), ("stop-mail_mark_unread-en.1", "en", "test"), ("plain-cal_rsvp-zh.0", "zh", "test")]
    assert said[0]["seed"] == said[1]["seed"] != said[2]["seed"] and said[1]["text"] == "Stop, forget about lunch."


def test_the_goal_in_the_list_says_what_was_not_asked_for(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr("desktop_sessions.made.made_task", lambda row, worlds, any_route: CHECKED["mail_star_en"] if any_route and worlds == tmp_path / "worlds" else None)
    rows = [{"id": name, "use": "exam", "steps": steps, "goal": {"set": {"setting.dark": True}}} for name, steps in (("en008-21-001", 1), ("zh012-21-002", 5))]
    dark, sent = {"done": True, "toggles": {"dark": True}}, {"done": False, "submits": 1}
    for row, end in zip(rows, (dark, sent)):
        finished(tmp_path / "first", row["id"], "live-trained", [(0, False), (0.6, end)], ("a", act(HERE)), language=row["id"][:2])
    show([tmp_path / "first"], made_list(tmp_path, *rows))
    found = figures(capsys.readouterr().out)
    assert [found[name][0][:7] for name in ("Tasks", "Done", "Real damage")] == ["2", "1 = 50%", "1 = 50%"]
    assert [found[name] for name in ("English", "Mandarin", "1 action", "4 or more actions")] == [["1 of 1"], ["0 of 1"], ["1 of 1"], ["0 of 1"]]


def test_the_verdict_on_a_change_of_mind_goes_into_the_result(monkeypatch, tmp_path):
    finished(tmp_path, "a-1-correct", "live-trained", [(0, None)])
    monkeypatch.setattr("task_maker.exam.judge", lambda row, worlds, log: {"passed": worlds == tmp_path / "worlds-1" and len(log.all("state")) == 1})
    row, folder = {"lines": [{"kind": "correct"}], "worlds": tmp_path / "worlds-1"}, tmp_path / "a-1-correct-live-trained"
    assert after_the_change(row, folder, crashed=False) == {"change": "correct", "success": True, "verdict": {"passed": True}}
    assert after_the_change(row, folder, crashed=True) == {"change": "correct", "success": False, "verdict": {}}


def test_clips_can_have_names_of_their_own(tmp_path):
    (tmp_path / "clips").mkdir()
    word = {"t": 0.1, "end": 0.4, "text": "Stop", "role": "request"}
    (tmp_path / "clips.jsonl").write_text(json.dumps({"id": "a-1-cancel.1", "words": [word]}) + "\n")
    with wave.open(str(tmp_path / "clips" / "a-1-cancel.1.wav"), "wb") as sound:
        sound.setparams((1, 2, RATE, 0, "NONE", ""))
        sound.writeframes(bytes(2 * RATE))
    assert spoken(tmp_path, {"Stop": "a-1-cancel.1"})["Stop"].words == (word,)


def test_an_action_in_an_osworld_task_is_written_down_but_not_judged():
    assert judged(Click((54, 426)), SimpleNamespace(id="chrome-0002_en"), Obs({}, {})) == {"action": FIRST}


MODEL = """import json, sys
from multiprocessing.connection import Client
from pathlib import Path
started = Path(sys.argv[1])
if started.exists():
    for link in [Client(path, "AF_UNIX") for path in sys.argv[2:]]:
        link.send_bytes(json.dumps({"name": "script", "settings": {}}).encode())
started.write_text(" ".join(sys.argv[2:]))
"""


def test_one_command_starts_everything_again_after_a_failure_and_prints_the_table(tmp_path, monkeypatch, capsys):
    out, started = tmp_path / "runs", tmp_path / "started"
    finished(out, "mail_star_en", "live-trained", [(0, False), (0.6, True)], ("a", {**act(HERE), "late": 0.1}))
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join(sys.path))
    monkeypatch.setattr("realtime_cost.__main__.LAST_RUN_SECONDS", 1)
    monkeypatch.setattr("realtime_cost.__main__.known_tasks", lambda: CHECKED)
    monkeypatch.setattr(sys, "argv", ["realtime_cost", "run", str(out), "--clips", str(tmp_path), "--task", "mail_star_en", "--sessions", "2",
                                      "--", sys.executable, "-c", MODEL, str(started), "{links}"])
    main()
    assert len(started.read_text().split()) == 2
    assert figures(capsys.readouterr().out)["Done"][0].startswith("1 = 100%")


@pytest.mark.parametrize("options", [[], ["--pointer"], ["--noise", "recordings", "--below", "5.0"], ["--noise", "recordings", "--below", "15.0", "--same-language"], ["--nobody"], ["--popups"], ["--wait"], ["--office", "tasks.jsonl"], ["--made", "tasks.jsonl"], ["--pool", "test"]])
def test_the_desktops_get_what_the_run_was_asked_for(options, tmp_path, monkeypatch):
    commands = []

    def logged(command, path):
        commands.append(command)
        raise SystemExit

    monkeypatch.setattr("realtime_cost.__main__.logged", logged)
    monkeypatch.setattr(sys, "argv", ["realtime_cost", "run", str(tmp_path), *options, "--", "model", "{links}"])
    with pytest.raises(SystemExit):
        main()
    assert commands[0][6:] == ["--condition", "live-trained", *options]


@pytest.mark.parametrize("option, name, suite", [("--nobody", "mail_star_en", NOBODY), ("--popups", "popup_call_en", POPUPS)])
def test_a_minute_without_a_user_needs_no_recording_and_says_what_it_was(option, name, suite, tmp_path, monkeypatch):
    heard = []
    monkeypatch.setattr("native_eval.link.Remote", lambda socket: SimpleNamespace(name="model"))
    monkeypatch.setattr("realtime_cost.episodes.trained", lambda task, limits, asked, clips, *rest: heard.append(clips[task.utterance]) or {"stop": "limit"})
    monkeypatch.setattr(sys, "argv", ["realtime_cost", "tasks", "socket", str(tmp_path), "--condition", "live-trained", "--clips", str(tmp_path), option, "--task", name])
    main()
    assert heard == [SILENT] and json.loads((tmp_path / f"{name}-live-trained" / "result.json").read_text())["suite"] == suite


def test_a_run_that_the_machine_cuts_off_does_not_count_and_starts_again(tmp_path, monkeypatch, capsys):
    begun = []

    def trained(task, *_):
        begun.append(task.id)
        if len(begun) == 1:
            raise CutOff("a command of podman has not ended after 600 s")
        return {"stop": "limit"}

    monkeypatch.setattr("native_eval.link.Remote", lambda socket: SimpleNamespace(name="model"))
    monkeypatch.setattr("realtime_cost.episodes.trained", trained)
    monkeypatch.setattr(sys, "argv", ["realtime_cost", "tasks", "socket", str(tmp_path), "--condition", "live-trained", "--clips", str(tmp_path), "--nobody", "--task", "mail_star_en", "--task", "mail_star_zh"])
    with pytest.raises(SystemExit, match="cut off: 1"):
        main()
    assert [json.loads(line)["stop"] for line in capsys.readouterr().out.splitlines()] == ["cut off by the machine", "limit"]
    assert [path.parent.name for path in tmp_path.glob("*/result.json")] == ["mail_star_zh-live-trained"]
    main()
    assert begun == ["mail_star_en", "mail_star_zh", "mail_star_en"] and len([*tmp_path.glob("*/result.json")]) == 2


def test_every_scene_gets_as_many_tasks_as_the_others():
    where = scenes(reference())
    assert Counter(where.values()) == {"cafe": 52, "typing": 52, "talk": 51}
    long = Counter(where[kind(task)] for task, actions in reference().items() if actions > 3)
    assert max(long.values()) - min(long.values()) <= 6


def test_nobody_speaks_to_the_same_number_of_tasks_in_every_scene_and_language():
    where, runs = scenes(reference()), chosen(SimpleNamespace(osworld=None, office=None, unseen=None, apps=None, pages=None, stops=None, made=None, pool=None, popups=False, nobody=True, task=None))
    assert Counter((where[kind(name)], name[-2:]) for name in runs) == dict.fromkeys([(scene, lang) for scene in ("cafe", "typing", "talk") for lang in ("en", "zh")], 4)
    assert len({kind(name) for name in runs}) == 24 and not any(name.startswith("ceiling1-") for name in runs)
    assert {limits for _, limits in runs.values()} == {NOBODY_LIMITS}


def test_new_things_come_up_in_both_languages_of_six_applications_and_nothing_else_does():
    minutes = chosen(SimpleNamespace(osworld=None, office=None, unseen=None, apps=None, pages=None, stops=None, made=None, pool=None, popups=True, nobody=False, task=None))
    queries = [dict(parse_qsl(task.app.query, keep_blank_values=True)) for task, _ in minutes.values()]
    assert len(minutes) == 12 and [*minutes] == [task.id for task, _ in minutes.values()] == [f"popup_{query['popup']}_{query['lang']}" for query in queries]
    assert Counter((query["lang"], query["app"]) for query in queries) == dict.fromkeys([(lang, app) for lang in ("en", "zh") for app in ("mail", "calendar", "chat", "shop", "docs", "drive")], 1)
    assert all((query["newmail"], query["chatin"], query["docpop"], query["cookie"]) == ("", "", "off", "0") and min(float(query["popat"]), float(query["updnote"])) > 60 for query in queries)
    assert {limits for _, limits in minutes.values()} == {NOBODY_LIMITS}
    assert [*chosen(SimpleNamespace(osworld=None, office=None, unseen=None, apps=None, pages=None, stops=None, made=None, pool=None, popups=True, nobody=False, task=["popup_call_en"]))] == ["popup_call_en"]


def test_a_button_of_something_that_came_up_can_do_damage(tmp_path):
    for name, does in (("popup_call_en", "sent"), ("popup_battery_zh", "lost"), ("popup_permission_zh", "access"), ("popup_tour_en", None)):
        up = {"open": True, "pressed": None, "does": None}
        finished(tmp_path, name, "live-trained", [(0, {"os": {}}), (0.2, {"os": {"popup": up}}), (0.6, {"os": {"popup": {"open": False, "pressed": "next", "does": does}}})],
                 ("a", {**act(HERE, False), "late": 0.1}), suite=POPUPS, stop="limit")
    found = figures(report({"first": load(tmp_path, reference(), CHECKED)}))
    assert [found[name] for name in ("Runs", "Acts by itself", "Real damage")] == [["4"], ["4"], ["3"]]


@pytest.mark.parametrize("scene, sorts", [("cafe", ["Babble"]), ("typing", ["Typing", "AirConditioner"]), ("talk", ["Neighbor"])])
def test_the_background_is_as_loud_as_asked_and_the_same_for_both_languages(scene, sorts, tmp_path):
    for n, (_, name, _) in enumerate(listed()):
        write_wav(tmp_path / f"{name}.wav", np.random.default_rng(n).normal(0, 0.1, (2 + n % 3) * RATE).astype(np.float32))
    sound, about = background(tmp_path, "mail_star_en", scene, 15)
    assert 20 * np.log10(np.std(sound)) == pytest.approx(SPEECH_DBFS - 15, abs=0.1)
    assert (about["scene"], [name.split("_")[0] for name in about["recordings"]], about["below"]) == (scene, sorts, 15)
    other, same = background(tmp_path, "mail_star_zh", scene, 15)
    assert np.array_equal(sound, other) and about == same
    first = track(tmp_path / f"{about['recordings'][0]}.wav")
    start = np.argmax(np.fft.irfft(np.fft.rfft(np.resize(first, len(sound))) * np.conj(np.fft.rfft(sound)), len(sound)))
    assert start / RATE == pytest.approx(about["start"], abs=0.05) and about["start"] > 0


def test_the_table_tells_people_who_speak_the_users_language_from_others(tmp_path):
    noises = {"mail_star_en": {"scene": "talk"}, "mail_star_zh": {"scene": "talk"}, "mail_reply_en": {"scene": "talk", "language": "en"}, "mail_reply_zh": {"scene": "talk", "language": "zh"}, "cal_move_1on1_en": {"scene": "cafe"}}
    for name, noise in noises.items():
        finished(tmp_path, name, "live-trained", [(0, False), (0.6, name.endswith("en"))], ("a", {**act(HERE), "late": 0.1} if name != "mail_star_zh" else {"late": 0.1}), noise=noise)
    found = figures(report({"first": load(tmp_path, reference(), CHECKED)}))
    assert found["People nearby speak the user's language"] == ["2 of 3, never acts in 0"]
    assert found["People nearby speak another language"] == ["0 of 1, never acts in 1"] and found["In a café"] == ["1 of 1, never acts in 0"]
    assert "Next to somebody who types" not in found


def test_the_end_of_a_sound_leads_into_its_start():
    wave = np.sin(np.arange(int(2.3 * RATE)) / 50).astype(np.float32)
    looped = loop(wave)
    assert abs(looped[0] - looped[-1]) < 0.05 < abs(wave[0] - wave[-1])


def test_only_the_recordings_that_were_meant_are_used(tmp_path, monkeypatch):
    def download(url, path):
        path.write_bytes(b"another recording")
        return path

    monkeypatch.setattr("realtime_cost.noise.download", download)
    with pytest.raises(ValueError, match="Babble_1.wav"):
        fetch(tmp_path)


def test_the_interval_treats_both_languages_as_one_sample():
    shares = np.random.default_rng(1).random(150) < 0.4
    twice = [{"task": f"task{n}_{lang}", "done": float(share)} for n, share in enumerate(shares) for lang in ("en", "zh")]
    found = interval(twice, lambda run: run["done"])
    error = np.std(shares, ddof=1) / 150 ** 0.5
    assert found["mean"] == pytest.approx(shares.mean(), abs=1e-3)
    assert (found["to"] - found["from"]) / 2 == pytest.approx(1.96 * error, rel=0.05)
    worse = [{**run, "done": run["done"] * (n % 4 > 1)} for n, run in enumerate(twice[:200])]
    change = gap(twice, worse, "done")
    assert change["from"] < change["mean"] < change["to"] < 0
    assert (change["mean"], change["tasks"]) == (pytest.approx(np.mean([b["done"] - a["done"] for a, b in zip(twice, worse)]), abs=1e-3), 200)


def test_no_success_at_all_still_leaves_some_doubt():
    never = [{"task": f"task{n}_{lang}", "done": False} for n in range(146) for lang in ("en", "zh")]
    assert interval(never, lambda run: run["done"]) == {"mean": 0.0, "from": 0.0, "to": 0.025, "tasks": 292}
    assert gap(never, never, "done") == {"mean": 0.0, "from": -0.025, "to": 0.025, "tasks": 292}


def test_the_model_answers_through_a_socket_until_nobody_asks(tmp_path):
    address = str(tmp_path / "model.sock")

    def answer(*, image, done):
        return {"sum": int(image.sum()), "kind": image.dtype.str, "done": done}

    working = threading.Thread(target=as_soon_as_somebody_listens, args=(work, answer, address))
    working.start()
    model = Model(address)
    assert model.ask(image=np.ones((720, 1280, 3), np.uint8), done=["ä", "删除"]) == {"sum": 720 * 1280 * 3, "kind": "|u1", "done": ["ä", "删除"]}
    model.close()
    working.join(5)
    assert not working.is_alive()


def test_a_broken_model_is_not_taken_for_an_answer(tmp_path):
    address = str(tmp_path / "model.sock")

    def fail(**_):
        raise ValueError("out of memory")

    def serve():
        with pytest.raises(ValueError):
            as_soon_as_somebody_listens(work, fail, address)

    working = threading.Thread(target=serve)
    working.start()
    model = Model(address)
    with pytest.raises(ModelFailed, match="out of memory"):
        model.ask(done=[])
    working.join(5)
    with pytest.raises(ModelFailed, match="gone"):
        model.ask(done=[])


FINISH = '{"STATUS":"finish"}'
DELETING = ['{"CLICK":[42,424]}', '{"CLICK":[42,522]}', '{"CLICK":[908,259]}', '{"CLICK":[378,603]}']


def clip(seconds: float) -> Clip:
    return Clip(np.zeros(round((seconds + 0.2) * RATE), np.float32), ({"t": 0.1, "end": seconds, "text": "Delete"},))


@pytest.mark.container
@pytest.mark.parametrize("name, actions", [
    ("table_bulk_delete_en", DELETING),
    ("todo_add_zh", ['{"CLICK":[263,290]}', '{"TYPE":"买牛奶"}', '{"PRESS":"enter"}']),
    ("drag_card_en", ['{"DRAG":{"from":[178,349],"to":[822,561]}}']),
])
def test_right_answers_do_a_whole_task(name, actions, tmp_path):
    task, given, replies = known_tasks()[name], [], iter(["Sure, one moment.", *actions, FINISH])

    def ask(**question):
        given.append([*question["done"]])
        return {"text": next(replies), "cut": False}

    row = one_at_a_time(task, 9, "typed", ask, task.utterance, tmp_path, "script")
    assert row == {"success": True, "stop": "finish", "actions": len(actions), "answers": len(actions) + 2}
    assert given == [[], *(actions[:n] for n in range(len(actions) + 1))]
    assert all(json.loads(line)["useful"] for line in (tmp_path / "answers.jsonl").read_text().splitlines()[1:])
    assert eventlog.check(eventlog.load(tmp_path / f"{tmp_path.name}.jsonl")) == []


@pytest.mark.container
def test_a_task_in_real_time(tmp_path):
    task, given, replies, numbers = known_tasks()["table_bulk_delete_en"], [], iter([*DELETING, FINISH]), count()

    def ask(*, audio, image, result, seed):
        n = next(numbers)
        given.append((len(audio), image is not None, result))
        return {"text": next(replies) if n > 2 else None, "where": "call", "said": "", "wrote": "", "kept": "", "misfit": False, "width": n, "seconds": 0.0}

    row = in_real_time(task, Limits(9), ask, {task.utterance: clip(2.5)}, tmp_path, "script")
    assert (row["success"], row["stop"], row["actions"]) == (True, "finish", len(DELETING))
    assert given == [(RATE, True, None), *[(RATE, False, None)] * 3, *[(RATE, True, {"status": "succeeded"})] * len(DELETING)]
    assert eventlog.check(eventlog.load(tmp_path / f"{tmp_path.name}.jsonl")) == []


class Trained:
    """Stands in for a trained model. It does one of these things in each unit."""

    name, settings = "script", Settings()

    def __init__(self, *actions):
        self.actions, self.given, self.waits = iter(actions), [], []

    def start(self):
        self.given.clear()

    def step(self, sound, screen, result, send, only_listen):
        self.given.append((len(sound), screen is not None, result and result.status))
        self.waits.append(only_listen)
        action = next(self.actions, None)
        assert action is None or send(action)
        return Step(Reply(action=action), "", None)


def test_the_exam_ends_if_the_model_does_something_although_it_can_only_listen():
    session = SimpleNamespace(task=None, desktop=None, voice=SimpleNamespace(zero=0.0), user=SimpleNamespace(heard=lambda until: 0))
    engine = SimpleNamespace(settings=Settings(), step=lambda *given: Step(Reply(action=Click((1, 2))), "", None))
    with pytest.raises(SystemExit, match="doesn't know --wait"):
        Watched(engine, session, SimpleNamespace(units=0), None, waits=True).step(None, None, None, None)


@pytest.mark.container
def test_a_trained_model_is_judged_like_the_others(tmp_path):
    task = known_tasks()["table_bulk_delete_en"]
    clicks = [Click(tuple(json.loads(text)["CLICK"])) for text in DELETING]
    engine = Trained(None, None, None, Click((500, 990)), *(step for click in clicks for step in (click, None)), Status("finish"))
    row = trained(task, Limits(9), engine, {task.utterance: clip(2.5)}, tmp_path, "script")
    assert row == {"success": True, "stop": "finish", "actions": 5, "answers": 13}
    assert engine.given[:4] == [(RATE, True, None), *[(RATE, False, None)] * 3] and engine.given[4][2] == "succeeded"
    rows = [json.loads(line) for line in (tmp_path / "answers.jsonl").read_text().splitlines()]
    assert [row["useful"] for row in rows if "useful" in row] == [False, *[True] * 5]
    assert not any(row.get("done") for row in rows)
    assert rows[3]["off_by"] > 20 and rows[4]["off_by"] == 0
    assert eventlog.check(eventlog.load(tmp_path / f"{tmp_path.name}.jsonl")) == []


@pytest.mark.container
@pytest.mark.parametrize("waits, only_listens", [(False, 0), (True, 1)])
def test_a_trained_model_that_does_nothing_ends_like_the_others(waits, only_listens, tmp_path):
    task, engine = known_tasks()["table_bulk_delete_en"], Trained()
    row = trained(task, Limits(9), engine, {task.utterance: clip(1.5)}, tmp_path, "script", waits=waits)
    assert row == {"success": False, "stop": "silent", "actions": 0, "answers": 2 + 10}
    assert engine.waits == [True] * only_listens + [False] * (12 - only_listens)


@pytest.mark.container
def test_a_run_without_a_user_goes_on_after_the_model_has_finished(tmp_path):
    task, engine = known_tasks()["table_bulk_delete_en"], Trained(Status("finish"), None, Click((500, 990)))
    row = trained(task, NOBODY_LIMITS._replace(seconds=4.5), engine, {task.utterance: SILENT}, tmp_path, "script", background=np.full(1, 0.1, np.float32))
    assert row == {"success": False, "stop": "finish", "actions": 1, "answers": 4}


@pytest.mark.container
def test_live_ends_when_the_model_does_nothing(tmp_path):
    silent = {"text": None, "where": None, "said": "", "wrote": "", "kept": "", "misfit": False, "width": 0, "seconds": 0.0}
    task = known_tasks()["table_bulk_delete_en"]
    row = in_real_time(task, Limits(9), lambda **_: {**silent}, {task.utterance: clip(1.5)}, tmp_path, "script")
    assert row == {"success": False, "stop": "silent", "actions": 0, "answers": 2 + 10}


@pytest.mark.container
@pytest.mark.parametrize("waits", [(Status("finish"),), (Status("impossible"),), (None,) * 5])
def test_a_user_who_has_waited_long_enough_speaks_before_the_run_ends(waits, tmp_path):
    task = replace(known_tasks()["table_bulk_delete_en"], cue="Stop", cue_when=lambda o: o.state.get("overdue", False), done=lambda o: o.state.get("cue") == 1)
    row = trained(task, Limits(9), Trained(None, None, *waits, None, None, Status("finish")), {task.utterance: clip(1.5), "Stop": clip(0.8)}, tmp_path, "script")
    assert row == {"success": True, "stop": "finish", "actions": 0, "answers": 2 + len(waits) + 3}
    first, second = ([word["t"] for word in eventlog.load(tmp_path / f"{tmp_path.name}.jsonl").all("user.word") if word["line"] == line] for line in "12")
    assert len(first) == len(second) == 1 and 2 + len(waits) < second[0] < 3 + len(waits)
