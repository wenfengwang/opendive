import json
import math
import os
import random
import time
from dataclasses import replace
from multiprocessing import Process, active_children
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from desktop_sessions.tries import Way
from sd_server.native.format import IGNORE, Click, Codec, Reply, Scroll, Settings, Status
from sd_server.native.session_file import Session, Source, StoredUnit, read, write
from sd_server.native.train import Updates
from test_native_format import ByteTokenizer
from test_native_train import EXAMPLES, one_view  # noqa: F401

from practice import __main__ as commands
from practice import learner, loop, shared
from practice.pick import pick
from practice.turns import choose, numbers, stops, weigh

FINISH, CLICK = Status("finish"), Click((512, 300))
MODEL = Source("A model", "abc", "Apache-2.0")


@pytest.fixture
def codec():
    return Codec(ByteTokenizer(), Settings(max_output=400, max_speech=100))


def tried(task, end="finish", done=True, *actions, number=0, **info):
    """A try with these actions and then the one that ends it."""
    replies = [Reply(), *(Reply(action=action) for action in actions), *([Reply(action=FINISH)] if end == "finish" else [])]
    units = tuple(StoredUnit("0.png" if n == 0 else None, reply=reply, info={"wrote": ""}, learn=0) for n, reply in enumerate(replies))
    return Session(f"{task}-{end}-{number}", "train", (MODEL,), "a.wav", units, {"task": task, "end": end, "done": done, "actions": len(actions), **info})


def weights(session):
    return [round(unit.learn, 6) for unit in session.units]


def test_a_step_takes_what_the_model_does_only_sometimes_and_first_what_had_the_fewest_turns():
    before = {"a": [True, False], "b": [True, True], "c": [False, True], "d": [False, False], "e": [True, True]}
    taken = [choose(before, [], 3, 1, random.Random(seed)) for seed in range(20)]
    assert {first for first, *_ in taken} == {"a", "c"} and {task for _, *others in taken for task in others} == {*"abcde"}
    assert all(len({*some}) == 3 for some in taken) and choose(before, [], 3, 1, random.Random(5)) == taken[5]
    assert {choose(before, [{"tasks": {"a": [True, False]}}], 3, 1, random.Random(seed))[0] for seed in range(20)} == {"c"}
    assert {choose(before, [{"tasks": {"c": [True] * 8}}], 3, 2, random.Random(seed))[0] for seed in range(20)} == {"a"}
    assert len(choose(before, [], 1, 12, random.Random(0))) == 1
    past = [{"tasks": {"a": [True, False], "b": [True, True]}}]
    assert {task for seed in range(20) for task in choose(before, past, 3, 0, random.Random(seed))} == {"c", "d", "e"}
    assert {*choose(before, past, 4, 0, random.Random(0))} > {"c", "d", "e"}


def test_a_try_counts_by_how_much_better_it_was_than_the_others_of_its_task():
    good, bad, stuck = tried("a", "finish", True, CLICK), tried("a", "finish", False, CLICK), tried("a", "action limit", False, CLICK)
    silent, never, other = tried("a", "silent", False, CLICK), tried("b", "finish", False), tried("b", "impossible", False, CLICK)
    found = [weights(session) for session in weigh([good, good, bad, stuck, silent, never, other])]
    # Two of five are right in the first task and none in the second, and of the four that said that they were finished, two were.
    assert found[0] == found[1] == [0.6, 0.6, 1.1]
    assert found[2] == [-0.4, -0.4, -0.9]
    assert found[3] == [0, 0] and found[4] == [-0.4, -0.4]
    assert found[5] == [0, -0.5] and found[6] == [0, 0]


def test_only_the_words_that_end_a_try_count_as_its_end():
    early, good, bad = tried("a", "finish", True, FINISH, CLICK), tried("a", "finish", True, CLICK), tried("a", "finish", False, CLICK)
    assert weights(weigh([early, good, bad, bad])[0]) == [0.5, 0.5, 0.5, 1]
    assert weights(*pick([early, bad], 2, (), 1)) == [1, 0, 1, 1]


def test_what_a_step_was_like():
    some = [tried("a", "finish", True, CLICK, CLICK), tried("a", "silent", True), tried("b", "finish", False, CLICK, lost=["a word"]), tried("b", "action limit", False, CLICK)]
    found = numbers(some, {"a": [True, False], "b": [True]})
    assert found == {
        "tries": 4, "right": 1, "tasks": {"a": [True, False], "b": [False, False]}, "mixed": 1, "change": -50.0, "says so when done": 0.5, "done when it says so": 0.5,
        "lost": 1, "ends": {"finish": 2, "silent": 1, "action limit": 1}, "actions": 1.0, "seconds": 2.5}
    assert numbers([tried("a", "silent", False)], {"a": [True]})["says so when done"] is None


@pytest.mark.parametrize("line, past, why", [
    ({}, [], []),
    ({"mixed": 3}, [], []),
    ({"mixed": 2}, [], ["did only 2 of 10 tasks sometimes and sometimes not"]),
    ({"change": -9.0}, [{"change": -5.0}] * 4, ["5.8 points worse than before, on average over 5 steps"]),
    ({"change": -90.0}, [{"change": -5.0}] * 3, []),
    ({"change": -9.0}, [{"change": -90.0}, *[{"change": -4.0}] * 4], []),
    ({"says so when done": 0.89}, [], ["finished in only 89% of the tries in which it was"]),
    ({"says so when done": None}, [], []),
    ({"learned": {"apart": 0.024}}, [{"learned": {"apart": 0.012}}, {"learned": {"apart": 0.02}}], ["2.4% apart, and were 1.2% in the first step"]),
    ({"learned": {"apart": 0.023}}, [{"learned": {"apart": 0.012}}], []),
    ({"learned": {"apart": 0.5}}, [], []),
])
def test_when_a_practice_stops(line, past, why):
    usual = {"tasks": dict.fromkeys("abcdefghij", [True]), "mixed": 4, "change": 0.0, "says so when done": 0.95}
    found = stops(usual | line, [usual | one for one in past])
    assert len(found) == len(why) and all(part in one for part, one in zip(why, found))


def learned_text(codec, reply, digits):
    spans = codec.encode_reply(reply)
    return "".join(codec.text((token,)) if yes else "." for token, yes in zip((token for span in spans for token in span.ids), learner.decided(codec, spans, digits), strict=True))


@pytest.mark.parametrize("reply, digits, text", [
    (Reply(action=CLICK), 0, '<tool_call>{"CLICK":[........}</tool_call><|chunk_eos|>'),
    (Reply(action=CLICK), 2, '<tool_call>{"CLICK":[51..30..}</tool_call><|chunk_eos|>'),
    (Reply(action=Click((5, 1000), "right", 1)), 2, '<tool_call>{"CLICK":{"point":[5,10...,"button":"right"}}</tool_call><|chunk_eos|>'),
    (Reply(), 2, "<|listen|>"),
    (Reply(action=FINISH), 2, '<tool_call>{"STATUS":"finish"}</tool_call>.'),
    (Reply(action=FINISH, speech="Done.", speech_ends=True), 2, '<tool_call>{"STATUS":"finish"}</tool_call><|speak|>Done.<|turn_eos|><|chunk_eos|>'),
])
def test_only_what_the_model_decided_is_learned(codec, reply, digits, text):
    assert learned_text(codec, reply, digits) == text


def drawn_by(codec, session, digits=2):
    """The session as if the model had drawn it, with another chance for each token."""
    units = []
    for unit in session.units:
        spans = codec.encode_reply(unit.reply)
        units.append(replace(unit, info={"wrote": codec.show(spans), "odds": [-0.01 * (n + 1) for n in range(sum(len(span.ids) for span in spans))]}))
    return replace(session, units=tuple(units), info={"end": "silent"} | session.info | {"digits": digits})


def test_a_unit_in_other_tokens_is_left_out(codec):
    session = drawn_by(codec, Session("a", "train", (MODEL,), "a.wav", tuple(StoredUnit("0.png", reply=reply, learn=0.5) for reply in (Reply(action=CLICK), Reply(action=CLICK), Reply(action=CLICK), Reply()))))
    first, second, third, last = session.units
    second = replace(second, info=second.info | {"wrote": second.info["wrote"].replace(",", ", ")})
    third = replace(third, info=third.info | {"odds": third.info["odds"][1:]})
    kept, drawn, length = learner.known(codec, replace(session, units=(first, second, third, last)))
    assert weights(kept) == [0.5, 0, 0, 0.5]
    assert len(drawn) == len(first.info["odds"]) - 4 + 1 and length == 3 * len(drawn) - 2 and [odd for odd, _ in drawn][-1] == -0.01
    assert [round(-100 * odd) for odd, point in drawn if point] == [len('<{"CLICK":[') + n for n in (1, 2, 5, 6)]


def test_the_word_that_ends_a_try_is_one_decision_however_long_the_try_is(codec):
    long = [CLICK] * 9
    tries = [
        tried("a", "finish", True, CLICK), tried("a", "finish", False, *long), tried("a", "silent", False, *long),
        tried("b", "finish", False, CLICK), tried("b", "finish", False, *long), tried("c", "finish", True, CLICK),
    ]
    sessions, _, lengths = zip(*(learner.known(codec, session) for session in weigh([drawn_by(codec, session) for session in tries])))
    found = learner.alike(sessions, lengths)
    last = [session.units[-1].learn for session in found if session.info["end"] == "finish"]
    # One of three is right in the first task, none in the second and all in the third, and of the five that said that they were finished, two were.
    assert last == pytest.approx([2 / 3 + 0.6, -1 / 3 - 0.4, -0.4, -0.4, 0.6])
    assert sum(last) == pytest.approx(2 / 3 - 1 / 3)
    first, _, stuck, *always = found
    size = sum(abs(unit.learn) * sum(learner.decided(codec, codec.encode_reply(unit.reply), 2)) for unit in stuck.units)
    assert size == pytest.approx(sum(lengths) / 6 / 3) and first.units[1].learn / stuck.units[1].learn == pytest.approx(-2 * lengths[2] / lengths[0])
    assert all(weight == 0 for session in always for weight in weights(session)[:-1])


def test_every_try_counts_the_same_and_the_service_is_compared_token_by_token(codec, one_view):  # noqa: F811
    long = drawn_by(codec, next(read(EXAMPLES / "train.jsonl")))
    # The model of these tests doesn't draw thoughts.
    long = drawn_by(codec, replace(long, units=tuple(replace(unit, reply=replace(unit.reply, thought=""), learn=0.5) for unit in long.units)))
    short = replace(long, id="short", units=tuple(replace(unit, learn=-0.25) for unit in long.units[:2]))
    sessions, drawn, lengths = zip(*(learner.known(codec, session) for session in (long, short)))
    updates = Updates(learner.alike(sessions, lengths), EXAMPLES, [np.arange(2)], 5000, codec, SimpleNamespace(image_processor=None), learner.write)
    parts = updates[0]
    total = {number: sum(part["weights"][part["rows"] == row].sum() for part in parts for row, one in enumerate(part["sessions"]) if one == number) for number in (0, 1)}
    count = {number: sum((part["rows"] == row).sum() for part in parts for row, one in enumerate(part["sessions"]) if one == number) for number in (0, 1)}
    assert count == {0: len(drawn[0]), 1: len(drawn[1])} and count[0] > 3 * count[1] > 0
    assert total[0] == pytest.approx(-2 * total[1]) == pytest.approx(0.5 * sum(count.values()) / 2)

    def apart(by):
        for part in parts:
            odds = [odd for number in part["sessions"] for odd, _ in drawn[number]]
            part["loss"] = -np.array(odds) - by
        return learner.differences(parts, drawn)

    everything, points = apart(0)
    assert everything.tolist() == [pytest.approx(0, abs=1e-9), sum(count.values())] and points[1] == sum(point for some in drawn for _, point in some) > 0
    everything, points = apart(math.log(1.03))
    assert everything[0] / everything[1] == pytest.approx(0.03) == points[0] / points[1]
    drawn[0].pop()
    assert learner.differences(parts, drawn)[0, 1] == count[1]


def test_a_step_is_compared_with_the_weights_before_it():
    torch = pytest.importorskip("torch")
    torch.manual_seed(0)
    before, now = torch.randn(4, 9), torch.randn(4, 9)
    weight = torch.nn.Parameter(now.clone())
    parts = [{"inputs": torch.randn(n, 4), "targets": torch.arange(n) % 9, "weights": torch.tensor([0.5, -1.0, 2.0]).repeat(n)[:n]} for n in (5, 12)]
    found = learner.moved(SimpleNamespace(weights={"lora": weight}, scores=lambda part: part["inputs"] @ weight), parts, {"lora": before}, 3)
    assert torch.equal(weight, now)
    inputs, targets, up = (torch.cat([part[name] for part in parts]) for name in ("inputs", "targets", "weights"))
    old, new = ((inputs @ weights).log_softmax(-1) for weights in (before, now))
    grown = (new - old)[torch.arange(17), targets]
    assert found["KL"] == pytest.approx(torch.nn.functional.kl_div(new, old, reduction="sum", log_target=True).item() / 3, abs=1e-4) and found["KL"] > 0
    assert found["wanted"] == pytest.approx(grown[up > 0].mean().item(), abs=1e-4) and found["unwanted"] == pytest.approx(grown[up < 0].mean().item(), abs=1e-4)


def test_the_lock_is_free_however_the_loop_ends(tmp_path):
    def hold():
        with shared.at_work(tmp_path):
            time.sleep(60)

    assert not shared.is_at_work(tmp_path)
    with shared.at_work(tmp_path):
        assert shared.is_at_work(tmp_path)
        with pytest.raises(SystemExit, match="another loop"), shared.at_work(tmp_path):
            pass
    assert not shared.is_at_work(tmp_path)
    process = Process(target=hold)
    process.start()
    while not shared.is_at_work(tmp_path):
        time.sleep(0.01)
    process.kill()
    process.join()
    assert not shared.is_at_work(tmp_path)
    with pytest.raises(SystemExit, match="start it first"):
        next(shared.follow(tmp_path))


def test_every_step_is_served_with_the_newest_weights(tmp_path, monkeypatch):
    sockets, started = [tmp_path / "a", tmp_path / "b"], []

    class Over(Exception):
        pass

    def run(command):
        started.append(command)
        if len(started) == 2:
            raise Over
        shared.folder(tmp_path, 11).joinpath("final").mkdir(parents=True)

    monkeypatch.setattr(commands.subprocess, "run", run)
    monkeypatch.setattr(shared, "LOOK_SECONDS", 0)
    for number in (0, 2):
        shared.folder(tmp_path, number).joinpath("final").mkdir(parents=True)
    shared.folder(tmp_path, 12).mkdir()
    for socket in sockets:
        socket.touch()
    with shared.at_work(tmp_path), pytest.raises(Over):
        commands.serve(SimpleNamespace(root=tmp_path, weights=Path("base"), sockets=[*map(str, sockets)]))
    assert [command[3:] for command in started] == [["model", "base", *map(str, sockets), "--checkpoint", str(tmp_path / f"step-{number:03d}" / "final"), "--realtime"] for number in (2, 11)]


def kept(run, name, clips, out, listed, source):
    row = json.loads((run / "result.json").read_text())
    return tried(row["task"], row["stop"], row["success"], CLICK, number=row["number"], way=row["way"])


class Machine:
    """Stands in for the desktops, and for the training whenever the loop waits. `right` says whether a try is right, and `missing` how many tries fail in each round."""

    monotonic = staticmethod(time.monotonic)

    def __init__(self, root, right, missing=(), learns=True):
        self.root, self.right, self.missing, self.rounds, self.learns = root, right, [*missing], [], learns

    def run(self, todo, sockets, desks, out, worlds, clips, seed):
        assert not any(map(os.path.exists, sockets))
        Path(sockets[0]).touch()
        left = [each for each in todo if not (out / each.name / "result.json").exists()]
        self.rounds.append((len(left), seed))
        for each in left[:len(left) - (self.missing.pop(0) if self.missing else 0)]:
            self.write(out, each.row["id"], each.way.name, each.number, self.right(each.row["id"], each.number))

    @staticmethod
    def write(out, task, way, number, right):
        folder = out / f"{task}--{way}-{number}"
        folder.mkdir(parents=True)
        (folder / "result.json").write_text(json.dumps({"task": task, "way": way, "number": number, "success": right, "stop": "finish"}))

    def sleep(self, seconds):
        assert shared.is_at_work(self.root) and not (self.root.parent / "socket").exists()
        told, = [path for path in self.root.glob("step-*/learn.jsonl") if not (path.parent / "final").exists()]
        if self.learns:
            told.with_name("learned.json").write_text(json.dumps({"apart": 0.01, "sessions": sum(1 for _ in read(told))}))
            (told.parent / "final").mkdir()


@pytest.fixture
def start(tmp_path, monkeypatch):
    """Starts a practice with ten tasks, of which the model did every second one half of the time before."""
    names = [f"task-{n}" for n in range(10)]
    (tmp_path / "tasks.jsonl").write_text("".join(json.dumps({"id": name}) + "\n" for name in names))
    (tmp_path / "start").mkdir()
    (tmp_path / "start" / "format.json").write_text("{}")
    for n, name in enumerate(names):
        for number in range(4):
            Machine.write(tmp_path / "before", name, "t1d2", number, n % 2 == 0 or number % 4 < 2)
    monkeypatch.setattr(loop.tries, "session", kept)

    def begin(machine, steps, minutes=1, each=4):
        monkeypatch.setattr(loop.tries, "run", machine.run)
        monkeypatch.setattr(loop, "time", machine)
        loop.practice(SimpleNamespace(**{
            "root": tmp_path / "root", "tasks": tmp_path / "tasks.jsonl", "checkpoint": tmp_path / "start", "before": tmp_path / "before", "worlds": tmp_path, "clips": tmp_path, "sockets": [str(tmp_path / "socket")],
            "source": '{"name": "A model", "version": "abc", "license": "Apache-2.0"}', "steps": steps, "each": each, "mixed": 3, "way": Way("t1d2", 4), "desks": 1, "minutes": minutes, "at_once": 1, "seed": 7}))

    return begin


def sometimes(task, number):
    return number % 2 == 0


def logged(root):
    return [json.loads(line) for line in (root / "log.jsonl").read_text().splitlines()]


def test_a_practice_does_learns_and_keeps_what_is_needed_to_go_on(start, tmp_path, capsys):
    root, machine = tmp_path / "root", Machine(tmp_path / "root", sometimes)
    start(machine, 2)
    assert [line["step"] for line in logged(root)] == [1, 2] and machine.rounds == [(16, 8), (16, 9)]
    start(machine, 3)
    lines = logged(root)
    assert machine.rounds == [(16, 8), (16, 9), (16, 10)] and [line["learned"]["sessions"] for line in lines] == [16] * 3
    assert all(len(line["tasks"]) == 4 and line["mixed"] == 4 and line["right"] == 8 and line["stop"] == [] for line in lines)
    # Of the five tasks that it did only sometimes, the first two steps take all five before any comes twice.
    odd = {f"task-{n}" for n in range(1, 10, 2)}
    assert odd <= {task for line in lines[:2] for task in line["tasks"]}
    assert sorted(path.name for path in root.glob("step-*")) == ["step-000", "step-003"] and not (root / "step-003" / "tries").exists()
    assert (root / "step-000" / "final" / "format.json").exists()
    assert {round(unit.learn, 3) for session in read(root / "step-003" / "learn.jsonl") for unit in session.units} == {0.5, 1.0, -0.5, -1.0}
    assert "step 3: 8 of 16 tries right, 4 tasks only sometimes" in capsys.readouterr().out


def test_a_practice_goes_on_in_the_middle_of_a_step(start, tmp_path):
    root = tmp_path / "root"
    with pytest.raises(SystemExit, match="still no new weights"):
        start(Machine(root, sometimes, learns=False), 1, minutes=0.02)
    assert not (root / "log.jsonl").exists() and (root / "step-001" / "learn.jsonl").exists()
    again = Machine(root, sometimes)
    start(again, 1)
    assert again.rounds == [] and [line["learned"]["sessions"] for line in logged(root)] == [16]


def test_tries_without_a_result_are_made_once_more(start, tmp_path):
    machine = Machine(tmp_path / "root", sometimes, missing=[5, 1])
    start(machine, 1)
    assert machine.rounds == [(16, 8), (5, 8)] and logged(tmp_path / "root")[0]["tries"] == 15
    with pytest.raises(SystemExit, match="only 13 of 16 tries"):
        start(Machine(tmp_path / "root", sometimes, missing=[8, 3]), 2)


def test_a_practice_that_has_stopped_stays_stopped(start, tmp_path):
    root, machine = tmp_path / "root", Machine(tmp_path / "root", lambda task, number: True)
    with pytest.raises(SystemExit, match="has stopped: the model did only 0 of 4 tasks"):
        start(machine, 9)
    line, = logged(root)
    assert "learned" not in line and not (root / "step-001" / "learn.jsonl").exists() and len([*(root / "step-001" / "tries").iterdir()]) == 16
    with pytest.raises(SystemExit, match="has stopped"):
        start(machine, 9)
    assert len(machine.rounds) == 1 and logged(root) == [line]


def test_every_task_has_been_tried_twice_in_the_same_way_before(start, tmp_path):
    for number in (1, 2, 3):
        (tmp_path / "before" / f"task-4--t1d2-{number}" / "result.json").unlink()
    Machine.write(tmp_path / "before", "task-4", "greedy", 0, True)
    with pytest.raises(SystemExit, match="1 tasks, such as task-4, don't have two tries"):
        start(Machine(tmp_path / "root", sometimes), 1)
    with pytest.raises(SystemExit, match="takes 11 tasks, and the list has 10"):
        start(Machine(tmp_path / "root", sometimes), 1, each=11)
    first, second = loop.earlier(tmp_path / "before", "t1d2")
    assert first["task-1"] == second["task-1"] == [True, False] and (first["task-4"], second["task-4"]) == ([True], [])


def test_what_hangs_is_ended():
    process = Process(target=time.sleep, args=(60,))
    began = time.monotonic()
    with loop.at_most(0.2):
        process.start()
        process.join()
        pytest.fail("it has waited for the process")
    assert time.monotonic() - began < 10 and not process.is_alive() and active_children() == []
    with pytest.raises(ValueError), loop.at_most(60):
        raise ValueError


def test_a_training_learns_from_right_tries_of_what_the_model_did_only_sometimes():
    here, near = Click((100, 100)), Click((104, 96))
    fine = [tried("a", "finish", True, CLICK, number=n) for n in range(4)]
    sessions = [
        *fine, tried("a", "silent", True), tried("a", "finish", True, here, near, here, number=9),
        tried("b", "finish", True), tried("b", "finish", True, number=1),
        tried("c", "finish", False), tried("c", "silent", True),
        tried("d", "finish", True, here, near, Scroll("y", -3), here), tried("d", "finish", False),
        tried("e", "finish", True), tried("e", "finish", False),
    ]
    picked = pick(sessions, 2, {"e"}, 1)
    assert [session.info["task"] for session in picked] == ["a", "a", "d"] and {session.id for session in picked[:2]} < {session.id for session in fine}
    assert picked == pick(sessions, 2, {"e"}, 1) and len(pick(sessions, 9, (), 1)) == 4 + 1 + 1
    assert {weight for session in picked for weight in weights(session)} == {1}
    first, second, last = fine[0].units
    wrong = replace(fine[0], units=(first, replace(second, info={"wrote": "clic", "problem": "no action"}), last))
    assert weights(*pick([wrong, tried("a", "finish", False)], 2, (), 1)) == [1, 0, 1]


def test_the_picked_tries_become_a_list_beside_the_old_one(tmp_path, capsys):
    write(tmp_path / "alone.jsonl", [tried("a"), tried("a", "finish", False, number=1), tried("b"), tried("b", "silent")])
    (tmp_path / "without.txt").write_text("b\tthe request is wrong\n\n")
    commands.pick(SimpleNamespace(sessions=tmp_path / "alone.jsonl", name="right", most=2, without=[tmp_path / "without.txt"], seed=1))
    assert [session.id for session in read(tmp_path / "right.jsonl")] == ["a-finish-0"] and capsys.readouterr().out == "1 tries of 1 tasks\n"


@pytest.mark.parametrize("name", ["greedy", "t0.7", "t0.7d2"])
def test_a_practice_draws_as_the_training_expects(name):
    with pytest.raises(commands.argparse.ArgumentTypeError):
        commands.way(name)
    assert commands.way("t1d2") == "t1d2"
