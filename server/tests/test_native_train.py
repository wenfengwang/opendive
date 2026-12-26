import json
import os
import re
import subprocess
import sys
from collections import Counter, defaultdict
from dataclasses import replace
from itertools import groupby
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from sd_server.native import train
from sd_server.native.format import IGNORE, Codec, History, Settings
from sd_server.native.session_file import read, replay
from sd_server.native.train import (GROUPS, Example, Updates, batch, begin, fill, groups, load, objective, options, plan, rate, require_pairs, share, split, weigh,
                                    write_session)
from test_native_format import ByteTokenizer

ROOT = Path(__file__).parents[2]
EXAMPLES = ROOT / "docs" / "design" / "session-file"


def test_every_pass_takes_each_session_once_in_an_order_of_its_own():
    updates = plan(20, 2, 8, seed=1)
    assert [len(update) for update in updates] == [8, 8, 4] * 2
    first, second = np.concatenate(updates[:3]), np.concatenate(updates[3:])
    assert sorted(first) == sorted(second) == list(range(20))
    assert list(first) != list(second)
    assert np.array_equal(np.concatenate(plan(20, 2, 8, seed=1)), [*first, *second])
    assert not np.array_equal(np.concatenate(plan(20, 2, 8, seed=2)), [*first, *second])


@pytest.mark.parametrize("together", [2, 4])
def test_sessions_that_belong_together_stay_in_one_update_in_every_pass(together):
    updates = plan(28, 2, 12, seed=3, together=together)
    assert [len(update) for update in updates] == [12, 12, 4] * 2
    for one in (updates[:3], updates[3:]):
        blocks = np.concatenate(one).reshape(-1, together)
        assert (blocks == blocks[:, :1] + np.arange(together)).all() and sorted(blocks[:, 0]) == list(range(0, 28, together))
    assert [update.tolist() for update in updates[:3]] != [update.tolist() for update in updates[3:]]


def test_every_update_takes_as_many_sessions_from_the_second_list():
    updates = fill(10, 4, 7, seed=1)
    assert [len(update) for update in updates] == [4] * 7
    taken = np.concatenate(updates)
    assert all(sorted(taken[k:k + 10]) == list(range(10)) for k in (0, 10)) and len(set(taken[20:])) == 8
    assert np.array_equal(taken, np.concatenate(fill(10, 4, 7, seed=1))) and len(np.concatenate(fill(100, 4, 7, seed=1))) == 28


def test_the_cards_share_an_update_evenly():
    lengths = [900, 400, 7000, 900, 400, 3000, 2500, 900]
    shares = share(lengths, 2)
    assert sorted(k for mine in shares for k in mine) == list(range(8))
    assert [sum(lengths[k] for k in mine) for mine in shares] == [7900, 8100]
    assert share(lengths[:1], 2) == [[0], []]
    assert sorted(share(lengths, 1)[0]) == list(range(8))


def test_a_long_session_learns_every_token_once_and_from_the_history_of_serving():
    codec = Codec(ByteTokenizer(), Settings(max_output=170, max_speech=40, context=1350, drop_screens_before=1000))
    session, views = next(read(EXAMPLES / "train.jsonl")), lambda path: ((path.name,), ("tile",))
    stretches = list(write_session(session, EXAMPLES, codec, views))
    learned = [(tuple(t for span in spans for t in span.ids)[:k], label) for spans, labels in stretches for k, label in enumerate(labels) if label != IGNORE]
    history, served = History(codec, codec.prefix()), []
    for unit, reply, _ in replay(session, EXAMPLES, codec.settings, views):
        if not history.fits(unit):
            history.shorten()
        history.observe(unit)
        before = history.ids
        for token in (t for span in codec.encode_reply(reply) for t in span.ids):
            served.append((before, token))
            before += (token,)
        history.answer(reply)
    assert len(stretches) == 3 and learned == served


def test_two_cards_take_the_sequences_of_one_and_share_a_long_session(monkeypatch):
    codec = Codec(ByteTokenizer(), Settings(max_output=170, max_speech=40, context=1350, drop_screens_before=1000))
    sessions = list(read(EXAMPLES / "train.jsonl"))
    monkeypatch.setattr(train, "outline", lambda picture, **_: (((picture, 0, 0),), ((picture, 1, 0),)))
    monkeypatch.setattr(train, "cut", lambda picture, **_: ((np.full((1, 1, 14, 14, 3), len(picture.name), np.uint8),), (np.zeros((2, 1, 14, 14, 3), np.uint8),)))
    monkeypatch.setattr(train, "spectrogram", lambda sound, processor: sound[:, :80, None].repeat(104, 2))

    def taken(card, cards):
        updates = Updates(sessions, EXAMPLES, [np.arange(len(sessions))], 5000, codec, SimpleNamespace(image_processor=None), write_session, card, cards)
        return sorted((part["sessions"][row], ids[ids != 0].tolist(), part["targets"][part["rows"] == row].tolist()) for part in updates[0] for row, ids in enumerate(part["ids"]))

    first, second = taken(0, 2), taken(1, 2)
    assert sorted(first + second) == taken(0, 1)
    assert {session for session, *_ in first} & {session for session, *_ in second}


def test_sessions_that_go_together_fit_with_their_padding():
    lengths = [40, 100, 30, 90, 250, 10]
    parts = split(lengths, 200)
    assert sorted(k for part in parts for k in part) == list(range(6))
    assert parts == [[4], [1, 3], [0, 2, 5]]


def test_the_learning_rate_rises_then_falls_to_the_floor():
    rates = [rate(step, 200, peak=2.0, warmup=0.05, floor=0.1) for step in range(1, 201)]
    assert rates[0] == 0.2 and max(rates) == rates[9] == 2.0
    assert rates[9:] == sorted(rates[9:], reverse=True)
    assert rates[-1] == pytest.approx(0.2)


def test_the_log_counts_each_learned_token_in_its_group():
    codec = Codec(ByteTokenizer(), Settings(max_output=400, max_speech=100))
    session = next(read(EXAMPLES / "train.jsonl"))
    (spans, labels), = write_session(session, EXAMPLES, codec, lambda path: ((path.name,), ("tile",)))
    text = defaultdict(list)
    for label, group in zip(labels, groups(codec, spans), strict=True):
        if label != IGNORE:
            text[GROUPS[group]].append(label)
    assert {name: codec.text(tokens) for name, tokens in text.items()} == {
        "waiting": "<|listen|>" * 2,
        "thoughts": "<think>The search box is at the top.</think>",
        "action start": "<tool_call>" * 4,
        "coordinates": "555118",
        "typing": '{"TYPE":"trains to Oslo"}</tool_call>',
        "speech": "<|speak|>Looking for trains.<|turn_eos|><|speak|>Here are the trains.<|turn_eos|>",
        "other": '{"CLICK":[,]}</tool_call><|chunk_eos|><|chunk_eos|>'
                 '{"PRESS":"enter"}</tool_call><|chunk_eos|>{"STATUS":"finish"}</tool_call><|chunk_eos|>',
    }


def test_a_batch_has_equal_views_once_and_learns_from_the_position_before():
    wide, tall = np.full((2, 3, 14, 14, 3), 7, np.uint8), np.full((4, 2, 14, 14, 3), 9, np.uint8)
    sound = np.zeros((2, 80, 104), np.float32)
    made = batch([
        Example(3, [5, 6, 7, 8], [IGNORE, IGNORE, 7, 8], [1, 1, 1, -0.5], [0, 0, 1, 2], [wide, tall], sound),
        Example(1, [5, 6], [IGNORE, 6], [1, 2], [0, 5], [wide.copy()], sound[:1]),
    ])
    assert made["sessions"] == [3, 1]
    assert made["ids"].tolist() == [[5, 6, 7, 8], [5, 6, 0, 0]]
    assert made["sizes"].tolist() == [[2, 3], [4, 2]] and made["views"].tolist() == [0, 1, 0]
    assert made["patches"].shape == (2, 8, 14, 14, 3)
    assert (made["patches"][0, :6] == 7).all() and not made["patches"][0, 6:].any() and (made["patches"][1] == 9).all()
    assert made["mel"].shape == (3, 80, 104) and made["seconds"] == [2, 1]
    learned = zip(made["rows"], made["columns"], made["targets"], made["groups"], strict=True)
    assert [tuple(map(int, token)) for token in learned] == [(0, 1, 7, 1), (0, 2, 8, 2), (1, 0, 6, 5)]
    assert made["weights"].dtype == np.float32 and made["weights"].tolist() == [1, -0.5, 2]
    assert batch([Example(0, [5], [IGNORE], [1], [0], [wide], sound)])["rows"].tolist() == []


@pytest.fixture
def one_view(monkeypatch):
    monkeypatch.setattr(train, "outline", lambda picture, **_: (((picture, 0, 0),), ()))
    monkeypatch.setattr(train, "cut", lambda picture, **_: ((np.zeros((1, 1, 14, 14, 3), np.uint8),), ()))
    monkeypatch.setattr(train, "spectrogram", lambda sound, processor: sound[:, :80, None].repeat(104, 2))


def test_what_comes_after_the_last_learned_token_is_left_out(monkeypatch, one_view):
    codec, session = Codec(ByteTokenizer(), Settings(max_output=170, max_speech=40, context=1350, drop_screens_before=1000)), next(read(EXAMPLES / "train.jsonl"))

    def taken(weights):
        units = tuple(replace(unit, learn=weight) for unit, weight in zip(session.units, weights, strict=True))
        parts = Updates([replace(session, units=units)], EXAMPLES, [np.arange(1)], 5000, codec, SimpleNamespace(image_processor=None), write_session)[0]
        learned = [(part["ids"][row, :column + 1].tolist(), target) for part in parts for row, column, target in zip(part["rows"], part["columns"], part["targets"].tolist())]
        return sorted(learned), sorted(seconds for part in parts for seconds in part["seconds"])

    some = [1, 1, 1, 1, 1, 1], [1, 1, 0, 0, 0, 0], [0, 0, 1, 0, 0, 0]
    learned, seconds = zip(*map(taken, some))
    assert seconds == ([5, 6], [2], [3]) and taken([0] * 6) == ([], [])
    monkeypatch.setattr(train, "until_learned", lambda spans, labels: (tuple(spans), list(labels)))
    whole, longer = zip(*map(taken, some))
    assert learned == whole and longer == ([5, 6],) * 3


def test_every_token_has_the_weight_of_its_unit_and_unwanted_ones_are_counted_apart(one_view):
    codec, session = Codec(ByteTokenizer(), Settings(max_output=400, max_speech=100)), next(read(EXAMPLES / "train.jsonl"))

    def learned(weights):
        units = tuple(replace(unit, learn=weight) for unit, weight in zip(session.units, weights, strict=True))
        part, = Updates([replace(session, units=units)], EXAMPLES, [np.arange(1)], 5000, codec, SimpleNamespace(image_processor=None), write_session)[0]
        return [(weight, GROUPS[group], codec.text((token,))) for weight, group, token in zip(part["weights"].tolist(), part["groups"], part["targets"].tolist(), strict=True)]

    def lengths(weights):
        return [(weight, sum(1 for _ in some)) for weight, some in groupby(weight for weight, *_ in learned(weights))]

    plain = learned([True] * 6)
    assert {weight for weight, *_ in plain} == {1} and "unwanted" not in {group for _, group, _ in plain}
    first, click, typed, enter, wait, done = (length for _, length in lengths([1, 2, 3, 4, 5, 6]))
    assert lengths([0.5, -0.25, False, 2, 0, True]) == [(0.5, first), (-0.25, click), (2, enter), (1, done)]
    mixed = learned([0.5, -0.25, True, 2, 1, True])
    assert [text for *_, text in mixed] == [text for *_, text in plain]
    assert Counter(group == "unwanted" for _, group, _ in mixed)[True] == click and all((weight < 0) == (group == "unwanted") for weight, group, _ in mixed)


def test_weights_of_one_change_nothing_and_others_are_divided_by_the_number_of_tokens():
    torch = pytest.importorskip("torch")
    scores = torch.randn(5000, 11, generator=torch.Generator().manual_seed(0), requires_grad=True)
    loss = torch.nn.functional.cross_entropy(scores, torch.arange(5000) % 11, reduction="none")
    tokens, ones = torch.tensor(7001), torch.from_numpy(np.ones(5000, np.float32))
    before, after = loss.sum() / tokens, objective(loss, ones, tokens)
    assert torch.equal(before, after)
    assert torch.equal(*(torch.autograd.grad(value, scores, retain_graph=True)[0] for value in (before, after)))
    weights = torch.linspace(-1, 2, 5000)
    assert objective(loss, weights, tokens).item() == pytest.approx(sum(w * l for w, l in zip(weights.tolist(), loss.tolist())) / 7001, abs=1e-6)


def test_opposite_weights_give_the_difference_of_two_gradients():
    torch = pytest.importorskip("torch")
    torch.manual_seed(0)
    layer, inputs = torch.nn.Linear(7, 11), torch.randn(2, 7)

    def gradient(*weights):
        loss = torch.nn.functional.cross_entropy(layer(inputs), torch.tensor([3, 5]), reduction="none")
        return torch.autograd.grad(objective(loss, torch.tensor(weights), torch.tensor(2)), layer.weight)[0]

    assert torch.allclose(gradient(1.0, -1.0), gradient(1.0, 0.0) - gradient(0.0, 1.0))
    assert gradient(1.0, -1.0).abs().max() > 0.01


@pytest.mark.parametrize("gained", [(2, 1, 5, -3, 0.5, 4), (4, -9, -2, 3, -30, -31)])
@pytest.mark.parametrize("others", [(), (1.0, 1.0, 0.5, 2.0)])
@pytest.mark.parametrize("teach", [False, True])
def test_an_update_with_pairs_has_the_gradient_of_its_loss(gained, others, teach):
    torch = pytest.importorskip("torch")
    torch.manual_seed(0)
    beta, hold, count, lengths = 0.1, 0.7, 0.4, torch.tensor([3, 3, 7, 5, 2, 2])
    session, learned = torch.arange(6).repeat_interleave(lengths), torch.tensor(others)
    layer, tokens = torch.nn.Linear(5, 11).double(), len(session) + len(others)
    loss = torch.nn.functional.cross_entropy(layer(torch.randn(tokens, 5, dtype=torch.double)), torch.arange(tokens) % 11, reduction="none")
    of_pairs, alone = loss.split([len(session), len(others)])
    now = torch.zeros(6, dtype=torch.double).index_add(0, session, -of_pairs)
    before = now.detach() - torch.tensor(gained)
    first, second = (now - before).reshape(-1, 2).T
    wanted = count * (hold * (-first / lengths[::2]).clamp(min=0) - torch.nn.functional.logsigmoid(beta * (first - second))).mean()
    if imitated := [alone * learned, *([of_pairs[session % 2 == 0]] if teach else [])]:
        wanted = wanted + torch.cat(imitated).sum() / max(1, sum(map(len, imitated)))

    middle = 11
    pairs = [{"sessions": numbers, "rows": rows, "targets": rows, "groups": torch.zeros_like(rows), "weights": torch.ones(len(rows))}
             for numbers, rows in (([0, 1, 2], session[:middle]), ([2, 3, 4, 5], session[middle:] - 2))]
    rest = [{"targets": some, "weights": some.clone()} for some in learned.split(3) if len(some)]
    weigh(pairs, rest, now.detach(), before, lengths.double(), beta, hold, count, teach)
    weights = torch.cat([part["weights"] for part in pairs + rest])
    got = objective(loss, weights, tokens)
    assert torch.allclose(*(torch.autograd.grad(value, layer.weight, retain_graph=True)[0] for value in (wanted, got)), rtol=1e-6)
    assert [GROUPS[group] for part in pairs for group in part["groups"]] == [("wanted", GROUPS[0])[number % 2] for number in session.tolist()]


def test_a_pair_has_one_answer_twice_or_two_answers_to_the_same():
    session = next(read(EXAMPLES / "train.jsonl"))

    def one(*weights, reply=None, before=None):
        units = [replace(unit, learn=weight) for unit, weight in zip(session.units, weights, strict=True)]
        for place, other in ((1, reply), (0, before)):
            if other is not None:
                units[place] = replace(units[place], reply=units[other].reply)
        return replace(session, units=tuple(units))

    first, second = one(0, 1, 0, 0, 0, 0), one(0, -1, 0, 0, 0, 0)
    another_answer, another_history = one(0, -1, 0, 0, 0, 0, reply=3), one(0, -1, 0, 0, 0, 0, reply=3, before=3)
    require_pairs([first, second, first, another_answer], 4)
    require_pairs([one(0, 1, 0, 1, 0, 0), one(0, -1, 0, -1, 0, 0)], 2)
    for wrong in ([second, first], [first, first], [first, another_history], [first, one(0, 0, 0, -1, 0, 0)], [first, one(0, 0, 0, 0, 0, 0)], [one(0, 1, 0, 1, 0, 0), another_answer],
                  [one(0, 0.5, 0, 0, 0, 0), second]):
        with pytest.raises(ValueError, match="aren't a pair"):
            require_pairs(wrong, 2)
    for wrong, together in (([first], 2), ([first, second], 4)):
        with pytest.raises(ValueError, match="stay together"):
            require_pairs(wrong, together)


@pytest.mark.parametrize("wrong", ["--pairs --sessions 9", "--pairs --sessions 10 --together 4", "--pairs --sessions 9 --together 3", "--teach", "--beside other.jsonl"])
def test_options_for_pairs_that_dont_fit_are_refused(wrong, capsys):
    options(["list.jsonl", "out", *"--pairs --teach --sessions 8 --together 4 --beside other.jsonl".split()])
    with pytest.raises(SystemExit):
        options(["list.jsonl", "out", *wrong.split()])
    assert "--together" in capsys.readouterr().err


def test_a_lora_that_goes_on_learning_brings_its_rank_alpha_and_layers(tmp_path):
    (tmp_path / "adapter_config.json").write_text(json.dumps({"r": 64, "lora_alpha": 128, "target_modules": ["v_proj", "q_proj"]}))

    def kind(*more):
        args = options(["list.jsonl", "out", *more])
        return args.rank, args.alpha, args.layers

    assert kind() == (32, 64, list(train.LAYERS))
    assert kind("--adapter", str(tmp_path)) == (64, 128, ["q_proj", "v_proj"])
    assert kind("--adapter", str(tmp_path), "--rank", "32") == (32, 128, ["q_proj", "v_proj"])


def test_a_run_goes_on_only_with_the_same_settings(tmp_path):
    begin(tmp_path / "run", {"seed": 1, "betas": (0.9, 0.99)})
    begin(tmp_path / "run", {"seed": 1, "betas": (0.9, 0.99)})
    with pytest.raises(SystemExit, match="Different: seed"):
        begin(tmp_path / "run", {"seed": 2, "betas": (0.9, 0.99)})
    assert json.loads((tmp_path / "run" / "run.json").read_text())["seed"] == 1


def test_a_test_session_is_never_learned():
    sessions, about = load(EXAMPLES / "train.jsonl", ("train",), first=1)
    assert len(sessions) == about["sessions"] == 1
    with pytest.raises(ValueError, match="with split train"):
        load(EXAMPLES / "test.jsonl", ("train",))


def test_the_launcher_for_several_cards_takes_no_option_for_one_of_its_own(capsys):
    launcher = """event-log-handler local-addr local-ranks-filter log-dir logs-specs master-addr master-port max-restarts module monitor-interval nnodes
        no-python node-rank nproc-per-node rdzv-backend rdzv-conf rdzv-endpoint rdzv-id redirects role run-path standalone start-method tee"""
    with pytest.raises(SystemExit):
        options(["--help"])
    ours = set(re.findall(r"--([a-z-]+)", capsys.readouterr().out)) - {"help"}
    assert {"adapter", "positions"} < ours
    assert not [(name, theirs) for name in ours for theirs in launcher.split() if theirs.startswith(name)]


def test_the_documented_start_on_two_cards_reaches_the_program():
    pytest.importorskip("torch")
    line = next(line for line in (ROOT / "docs/training.md").read_text().splitlines() if "torch.distributed.run" in line)
    command = [sys.executable, *line.removesuffix("...").split()[1:], "--adapter", "runs/earlier/final/adapter", "--help"]
    run = subprocess.run(command, env=os.environ | {"PYTHONPATH": str(ROOT / "server/src")}, capture_output=True, text=True)
    assert run.returncode == 0 and run.stdout.count("usage: python -m sd_server.native.train") == 2
