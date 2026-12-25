import json
import random
import threading
from itertools import count, pairwise
from types import SimpleNamespace

import numpy as np
import pytest
from closed_loop.apps import WebApp
from closed_loop.tasks import Click as Target
from closed_loop.tasks import Obs, Task
from sd_server import eventlog
from sd_server.native.format import Click, Codec, Drag, Hover, Press, Reply, Scroll, Settings, Status, TypeText
from sd_server.native.stream import Step
from test_native_format import ByteTokenizer

from desktops.voice import RATE, Clip
from process_scoring.tasks import TASKS as TALKING
from realtime_cost.__main__ import claimed, known_tasks, most_actions, reference
from realtime_cost.ask import CONDITIONS, DONE, IMAGE, OPEN_THOUGHT, RULES, SOUND, messages, read, split_thought, written_actions
from realtime_cost.episodes import LIVE_LIMIT_SECONDS, WAIT_SECONDS, Ending, in_real_time, off_by, one_at_a_time, trained
from realtime_cost.live import Live, Writer
from realtime_cost.model import Model, ModelFailed, work
from realtime_cost.score import gap, interval, load, report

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
    chosen = {name: known_tasks()[name] for name in reference()}
    assert len(chosen) == 305
    assert not any(task.cues() or task.window_ms or {"answer", "timed", "live"} & {*task.tags} for task in chosen.values())
    assert {name for name, actions in reference().items() if actions == 1} >= {"mail_star_en", "ceiling1-freight-single-zh"}
    assert [most_actions(name) for name in ("mail_star_en", "mail_reply_en", "x_order_mail_en", "table_bulk_delete_en")] == [6, 3 * reference()["mail_reply_en"], 24, 12]


def test_the_tasks_in_which_the_user_goes_on_talking_can_run_too():
    assert known_tasks().keys() >= TALKING.keys()


def test_a_live_run_is_over_after_ten_seconds_in_which_nothing_happened():
    talking, over = iter([0, 0, 0, 0, 1, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0]), threading.Event()
    session = SimpleNamespace(over=over, user=SimpleNamespace(quiet=lambda: None if next(talking, 0) else Obs({}, {})))
    ending, reasons = Ending(session, 2, clip(2.5), Settings()), []
    for unit in range(17):
        ending.count(unit == 3)
        reasons.append(ending.reason)
    assert (reasons[-2:], ending.since) == ([None, "silent"], 7)
    ending.count(True)
    assert ending.reason == "action limit"
    over.set()
    assert ending.reason == "time limit"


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


def finished(folder, task, condition, success, *answers, **more):
    run = folder / f"{task}-{condition}"
    run.mkdir(parents=True)
    (run / "result.json").write_text(json.dumps({"task": task, "condition": condition, "success": success, "stop": "finish", "actions": 1, "answers": len(answers), **more}))
    (run / "answers.jsonl").write_text("".join(json.dumps(answer) + "\n" for answer in answers))


def test_the_report_keeps_unusable_answers_and_near_misses_apart(tmp_path):
    right = {"kind": "action", "action": FIRST, "useful": True, "off_by": 0, "written": 1, "exact": True}
    near, far = ({**right, "useful": False, "off_by": pixels} for pixels in (12.0, 300.0))
    talk = {"kind": "talk", "action": None, "written": 0, "exact": False}
    finished(tmp_path, "mail_star_en", "typed", True, right)
    finished(tmp_path, "mail_star_zh", "typed", True, talk, right)
    finished(tmp_path, "mail_reply_en", "typed", False, {**near, "written": 3})
    finished(tmp_path, "mail_reply_zh", "typed", False, {**far, "exact": False}, right, {**right, "useful": False, "done": True}, right)
    for name, acted in (("mail_star_en", 1.9), ("mail_star_zh", 2.1), ("mail_reply_en", None), ("mail_reply_zh", None)):
        finished(tmp_path, name, "live", False, {"late": 0.2}, {**talk, "late": 0.6}, stop="talk", actions=0)
        log = eventlog.Recorder(tmp_path / f"{name}-live" / f"{name}-live.jsonl", episode="1", task=name, agent="script", err=0.02)
        for end in (1.0, 2.0):
            log.write("user.word", end - 0.5, end=end, text="word", line="1")
        if acted:
            log.write("action.requested", acted, action="cmd_1", command={"type": "computer.release"})
        log.close()
    finished(tmp_path, "ceiling1-freight-a-en", "typed", True, right)
    found = report(load(tmp_path, reference()))
    typed, live = found["tasks"]["typed"], found["tasks"]["live"]
    assert (typed["done"]["mean"], typed["language"], typed["length"]) == (0.5, {"en": "1 of 2", "zh": "1 of 2"}, {"1 action": "2 of 2", "4 or more actions": "0 of 2"})
    assert (typed["first action right"]["mean"], typed["wrong first clicks"], typed["of them within 20 pixels"]) == (0.5, 2, 1)
    assert (typed["done at some point"]["mean"], typed["the same action three times or more"]) == (0.75, 1)
    assert (typed["answers"], typed["with several actions"], typed["in another form"]) == ({"action": 7, "talk": 1}, 1, 1)
    assert (live["first action right"]["mean"], live["answers"], live["seconds late"]) == (0, {"talk": 4}, {"median": 0.4, "95%": 0.6, "most": 0.6})
    assert live["acted before the user had finished"] == 1 and "acted before the user had finished" not in typed
    assert found["gaps"]["typed to live"]["done"]["mean"] == -0.5
    assert found["locked tasks"] == {"typed": "1 of 1"}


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

    working = threading.Thread(target=lambda: (wait_for(tmp_path / "model.sock"), work(answer, address)))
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
        wait_for(tmp_path / "model.sock")
        with pytest.raises(ValueError):
            work(fail, address)

    working = threading.Thread(target=serve)
    working.start()
    model = Model(address)
    with pytest.raises(ModelFailed, match="out of memory"):
        model.ask(done=[])
    working.join(5)
    with pytest.raises(ModelFailed, match="gone"):
        model.ask(done=[])


def wait_for(path):
    while not path.exists():
        threading.Event().wait(0.01)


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

    row = in_real_time(task, 9, ask, {task.utterance: clip(2.5)}, tmp_path, "script")
    assert (row["success"], row["stop"], row["actions"]) == (True, "finish", len(DELETING))
    assert given == [(RATE, True, None), *[(RATE, False, None)] * 3, *[(RATE, True, {"status": "succeeded"})] * len(DELETING)]
    assert eventlog.check(eventlog.load(tmp_path / f"{tmp_path.name}.jsonl")) == []


class Trained:
    """Stands in for a trained model. It does one of these things in each unit."""

    name, settings = "script", Settings()

    def __init__(self, *actions):
        self.actions, self.given = iter(actions), []

    def start(self):
        self.given.clear()

    def step(self, sound, screen, result, send):
        self.given.append((len(sound), screen is not None, result and result.status))
        action = next(self.actions, None)
        assert action is None or send(action)
        return Step(Reply(action=action), "", None)


@pytest.mark.container
def test_a_trained_model_is_judged_like_the_others(tmp_path):
    task = known_tasks()["table_bulk_delete_en"]
    clicks = [Click(tuple(json.loads(text)["CLICK"])) for text in DELETING]
    engine = Trained(None, None, None, Click((500, 990)), *(step for click in clicks for step in (click, None)), Status("finish"))
    row = trained(task, 9, engine, {task.utterance: clip(2.5)}, tmp_path, "script")
    assert row == {"success": True, "stop": "finish", "actions": 5, "answers": 13}
    assert engine.given[:4] == [(RATE, True, None), *[(RATE, False, None)] * 3] and engine.given[4][2] == "succeeded"
    rows = [json.loads(line) for line in (tmp_path / "answers.jsonl").read_text().splitlines()]
    assert [row["useful"] for row in rows if "useful" in row] == [False, *[True] * 5]
    assert not any(row.get("done") for row in rows)
    assert rows[3]["off_by"] > 20 and rows[4]["off_by"] == 0
    assert eventlog.check(eventlog.load(tmp_path / f"{tmp_path.name}.jsonl")) == []


@pytest.mark.container
def test_a_trained_model_that_does_nothing_ends_like_the_others(tmp_path):
    task = known_tasks()["table_bulk_delete_en"]
    row = trained(task, 9, Trained(), {task.utterance: clip(1.5)}, tmp_path, "script")
    assert row == {"success": False, "stop": "silent", "actions": 0, "answers": 2 + WAIT_SECONDS}


@pytest.mark.container
def test_live_ends_when_the_model_does_nothing(tmp_path):
    silent = {"text": None, "where": None, "said": "", "wrote": "", "kept": "", "misfit": False, "width": 0, "seconds": 0.0}
    task = known_tasks()["table_bulk_delete_en"]
    row = in_real_time(task, 9, lambda **_: {**silent}, {task.utterance: clip(1.5)}, tmp_path, "script")
    assert row == {"success": False, "stop": "silent", "actions": 0, "answers": 2 + WAIT_SECONDS}
    assert WAIT_SECONDS < LIVE_LIMIT_SECONDS
