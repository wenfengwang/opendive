from types import SimpleNamespace

import numpy as np
import pytest

from native_action import Layout, Policy, WAIT, Write, action_ids, labels
from sd_server.native.layout import Step


class Encoder:
    header = (1,)
    readout = (5, 6)
    end = (7,)
    config = SimpleNamespace(max_output=32)

    def results(self, texts):
        return (2,) + tuple(map(ord, "".join(texts)))

    def image(self, image):
        return (image,), ()

    def audio(self, samples):
        return (3, int(samples[0]), 4), ()

    def target(self, text):
        return (10, 11, 12) if text == WAIT else tuple(map(ord, text))


def flatten(blocks):
    return tuple(v for b in blocks for v in b.ids)


@pytest.mark.parametrize("route", ["R1", "R2", "probe"])
@pytest.mark.parametrize("feedback,write", [("none", ()), ("one", (0,)), ("three", (10, 11, 12))])
def test_feedback_never_reopens_user_or_exposes_a_later_result(route, feedback, write):
    layout = Layout(Encoder(), route, feedback)
    assert flatten(layout.observe(Step([20], 15))) == (1, 2, 15, 3, 20, 4)
    with pytest.raises(RuntimeError):
        layout.observe(Step([21]))
    assert layout.commit(WAIT).ids == write
    assert flatten(layout.observe(Step([21]))) == (3, 21, 4)
    assert layout.commit("click 100,200").ids == (write if route == "probe" else (1, 103, 1204))
    assert flatten(layout.observe(Step([22], 16, ("K",)))) == (75, 16, 3, 22, 4)
    assert layout.commit("bad", invalid=True).ids == write
    with pytest.raises(RuntimeError):
        layout.commit(WAIT)


def test_reference_reopens_user_only_after_a_durable_action():
    layout = Layout(Encoder(), "R0", "none")
    layout.observe(Step([20]))
    assert not layout.commit(WAIT).ids
    assert flatten(layout.observe(Step([21]))) == (3, 21, 4)
    assert layout.commit("click 1,2").ids == (5, 6) + Encoder().target("click 1,2") + (7,)
    assert flatten(layout.observe(Step([22]))) == (2, 3, 22, 4)


def test_coordinate_vocabulary_is_disjoint_and_lossless():
    assert action_ids(labels(WAIT)) == (0,)
    xs, ys = set(), set()
    for i in range(1001):
        kind, x, y = action_ids(labels(f"click {i},{1000-i}"))
        assert kind == 1 and x - 3 == i and y - 1004 == 1000 - i
        xs.add(x)
        ys.add(y)
    assert xs.isdisjoint(ys) and len(xs) == len(ys) == 1001
    for line in ("click 1001,0", "click -1,100", "click 2,3\nsay ok", "say ", "type x\ny"):
        with pytest.raises(ValueError):
            labels(line)
    with pytest.raises(ValueError):
        action_ids((1, 0))


@pytest.mark.parametrize("line", ["type hello", "say 你好"])
def test_text_never_quantized(line):
    layout = Layout(Encoder(), "R1", "none")
    layout.observe(Step(np.zeros(1)))
    assert labels(line) == (2,)
    assert layout.commit(line) == Write("text", Encoder().target(line) + Encoder.end)


def test_autoregressive_training_features_precede_their_own_labels():
    policy = Policy.__new__(Policy)
    policy.route = "R1"
    policy.enc = Encoder()
    policy.collect = [[], [], []]
    policy.head = lambda i, h: np.array([2, 1])
    calls = []

    def hidden(index):
        return SimpleNamespace(detach=lambda: SimpleNamespace(clone=lambda: index))

    def append(write):
        calls.append(write)
        return hidden(len(calls))

    policy._append = append
    assert policy._compact(hidden(0), "click 20,40")[0] == "click 20,40"
    assert calls == [Write("action", (1,)), Write("action", (23,))]
    assert policy.collect == [[(0, 1)], [(1, 20)], [(2, 40)]]
