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


def test_shape_schedule_balanced_and_distinct_from_synthetic_fit():
    from collections import Counter

    from native_head import schedule
    from native_head_fit import synthetic

    stream = list(schedule(20))
    counts = Counter((s.frame is not None, line == WAIT) for s, line in stream)
    assert len(counts) == 4 and set(counts.values()) == {5}
    assert all(len(s.audio) == 3200 for s, line in stream)
    assert all(s.frame is None or s.frame.size == (1280, 720) for s, line in stream)
    for episode in synthetic():
        assert [labels(line)[0] for s, line in episode] == [0, 1, 0]
        assert episode[0][0].frame.size == (1000, 1000)
        assert episode[1][1] != "click 512,300"
        assert [s.results for s, line in episode] == [(), (), ("ok",)]


def test_readout_rejects_absent_zero_or_nonfinite_norms():
    from native_head_fit import checked_norms

    def tensor(value):
        return SimpleNamespace(norm=lambda: SimpleNamespace(item=lambda: value))

    for name in ("gradient", "update"):
        for bad in (None, tensor(0), tensor(float("nan")), tensor(float("inf"))):
            with pytest.raises(RuntimeError, match=f"{name}: y"):
                checked_norms({"x": tensor(1), "y": bad}, name)
        assert checked_norms({"x": tensor(1)}, name) == {"x": 1}
    assert checked_norms({"x": tensor(0)}, "gradient", allow_zero=True) == {"x": 0}


def test_tiny_cpu_head_updates_and_roundtrip(tmp_path, monkeypatch):
    torch = pytest.importorskip("torch")
    pytest.importorskip("safetensors.torch")
    from native_action import make_head
    from native_head_fit import optimize, roundtrip

    with torch.random.fork_rng(devices=[]):
        torch.manual_seed(73)
        enc = Encoder()
        table = torch.nn.Embedding(256, 5)
        enc.model = SimpleNamespace(llm=SimpleNamespace(get_input_embeddings=lambda: table))
        head = make_head(enc)
        data = [[(torch.randn(5), y) for y in ys] for ys in ((0, 1, 2, 0), (1, 2), (3, 4))]
        info = optimize(head, data)
        assert info["counts"] == [4, 2, 2] and table.weight.grad is None
        assert len(info["update_norm"]) == 6 and min(info["update_norm"].values()) > 0
        assert sum(info["trace"][0]["losses"]) > sum(info["trace"][-1]["losses"])
        restored, digest = roundtrip(enc, head, "R2", tmp_path / "head.safetensors")
        assert len(digest) == 64 and torch.equal(restored(0, data[0][0][0]), head(0, data[0][0][0]))
        monkeypatch.setattr(torch.optim.AdamW, "step", lambda self: None)
        with pytest.raises(RuntimeError, match="update"):
            optimize(make_head(enc), data)
        with pytest.raises(RuntimeError, match="gradient"):
            optimize(make_head(enc), [data[0], data[1][:1], data[2][:1]])


def test_clock_charges_commit_queue_and_final_write(monkeypatch):
    import native_head

    timer = SimpleNamespace(now=0.0)
    timer.perf_counter = lambda: timer.now
    timer.sleep = lambda dt: setattr(timer, "now", timer.now + dt)
    monkeypatch.setattr(native_head, "time", timer)

    def decide(step):
        timer.now += 0.25
        return dict(ready_clock=timer.now - 0.10, committed_clock=timer.now)

    first, last = native_head.clock(SimpleNamespace(decide=decide), native_head.schedule(2))
    assert first["queue_ms"] == pytest.approx(0)
    assert first["send_ms"] == pytest.approx(150)
    assert first["next_ms"] == pytest.approx(250)
    assert last["queue_ms"] == pytest.approx(50)
    assert last["send_ms"] == pytest.approx(200)
    assert last["next_ms"] == pytest.approx(300)
    assert last["done"] == pytest.approx(0.7)


def test_invalid_mention_and_second_hit_never_count_as_a_first_hit():
    from native_head_stats import paired

    episodes = []
    for lang in ("en", "zh"):
        for target in (0, 1):
            for swap in (0, 1):
                n = (11 - target) if lang == "en" else 9
                rows = [dict(cutoff=i / 5, invalid=i == n, mention="target" if i == n else "none",
                             action=i in (n - 1, n + 1), hit=i == n + 1, next_ms=10) for i in range(1, n + 6)]
                episodes.append(dict(lang=lang, target=target, swap=swap, end=n / 5, records=rows))
    stats = paired(episodes)
    assert stats["strict"][:2] == [0, 8]
    assert stats["target"][:2] == stats["boundary_invalid"][:2] == [8, 8]
    assert stats["early"][:2] == [8, 70]
    with pytest.raises(ValueError):
        paired(episodes[:-1])


def test_nearest_rank_and_strict_budget():
    from native_head_stats import TIMES, timing

    blocks = [[dict.fromkeys(TIMES, 175 + 5 * i + j) for j in range(5)] for i in range(6)]
    result = timing(blocks)
    assert result["times"]["next_ms"] == [189, 201]
    assert result["over"]["next_ms"][:2] == [4, 30]
    with pytest.raises(ValueError):
        timing(blocks[:-1])
