from types import SimpleNamespace

import numpy as np
import pytest

import native_clock
from native_clock import Journal, annotate, length, ticks
from native_probe import arrange
from sd_server.native.layout import Block, Step, WAIT


class Encoder:
    header = (2,)
    end = (1,)
    tokenizer = SimpleNamespace(audio_start="a", audio_end="b", encode=lambda s, **kwargs: [ord(s)])

    def __init__(self, context=512):
        self.config = SimpleNamespace(max_output=24, context=context)
        self.samples = []

    def results(self, texts):
        return (3,) + tuple(map(ord, "".join(texts)))

    def audio(self, samples):
        self.samples.extend(samples)
        if not len(samples):
            return (97, 98, 5), ()
        return (97, 0, 0, 98, 5), ((1, (samples[0], samples[-1])),)

    def image(self, frame):
        return (frame,), ()

    def target(self, text):
        return tuple(map(ord, text))


def flatten(blocks):
    return tuple(token for b in blocks for token in b.ids)


def finish(j, line, interrupt=False):
    return j.finish(line, j.enc.target(line) + j.enc.end, interrupt)


@pytest.mark.parametrize("mode", ["flat", "segments"])
def test_observation_prefix_matches_offline_control_after_wait_rejection_or_interrupt(mode):
    enc = Encoder()
    j = Journal(enc, mode)
    pcm = np.arange(4 * 3200, dtype=np.float32)
    stream = ticks(pcm, {0: 6})
    cache = ()
    for i, line in enumerate([WAIT, "bad", "click 100,200", WAIT]):
        step = next(stream)
        assert not np.shares_memory(step.audio, pcm)
        delta, rebuilt = j.observe(step)
        cache += flatten(delta)
        assert not rebuilt and cache == flatten(j.blocks())
        probe = arrange(enc, Block("image", (6,)), (97,), (98, 5), [(0, 0)] * (i + 1), mode)
        assert cache + j.readout == flatten(probe.blocks)
        assert finish(j, line, i == 2) == (None, i == 1)
        assert j.used == len(cache) and len(enc.samples) == (i + 1) * 3200


@pytest.mark.parametrize("mode", ["flat", "segments"])
def test_screen_switch_results_and_only_accepted_actions_enter_in_order(mode):
    j = Journal(Encoder(), mode)
    first, _ = j.observe(Step(np.ones(2), 6))
    assert 7 not in flatten(first)
    finish(j, WAIT)
    next_step, _ = j.observe(Step(np.ones(2), 7))
    assert flatten(next_step) == (() if mode == "segments" else (98,)) + (7, 97, 0, 0) + (() if mode == "flat" else (98,))
    answer, invalid = finish(j, "click 250,500")
    assert not invalid and answer == j.enc.target("click 250,500") + j.enc.end
    before = flatten(j.blocks())
    assert before[-len(answer):] == answer
    assert 8 not in before
    delta, _ = j.observe(Step(np.array([]), 8, ("OK",)))
    assert flatten(delta)[:4] == (3, ord("O"), ord("K"), 8)
    finish(j, WAIT)
    delta, _ = j.observe(Step(np.ones(2), None, ("later",)))
    assert flatten(delta)[:2 if mode == "segments" else 3] == ((1, 3) if mode == "segments" else (98, 1, 3))
    finish(j, WAIT)
    assert j.used == length(j.blocks())


@pytest.mark.parametrize("mode", ["flat", "segments"])
def test_bounded_rebuild_keeps_only_the_image_visible_at_the_retained_boundary(mode):
    j = Journal(Encoder(54), mode)
    seen = 0
    for i in range(50):
        delta, rebuilt = j.observe(Step(np.ones(2), 6 if i == 0 else 7 if i == 22 else None))
        frames = [b.ids[0] for b in j.blocks() if b.kind == "image"]
        assert frames[-1] == (6 if i < 22 else 7)
        if rebuilt:
            seen += 1
            assert flatten(delta) == flatten(j.blocks())
        finish(j, WAIT)
        assert j.used == length(j.blocks()) <= 54 - 24 - len(j.readout)
    assert seen >= 2 and frames == [7]


def test_clock_never_skips_even_when_decode_lags_and_does_not_expose_future_samples(monkeypatch):
    clock = SimpleNamespace(now=0.0)
    clock.perf_counter = lambda: clock.now
    clock.sleep = lambda dt: setattr(clock, "now", clock.now + dt)
    monkeypatch.setattr(native_clock, "time", clock)
    seen = []

    def decide(step):
        seen.append((step.audio[0], step.audio[-1]))
        clock.now += 0.45 if len(seen) == 1 else 0.1
        return {}

    pcm = np.repeat(np.arange(4, dtype=np.float32), 3200)
    rows = native_clock.replay(SimpleNamespace(decide=decide), ticks(pcm, {}))
    assert seen == [(i, i) for i in range(4)]
    assert [r["cutoff"] for r in rows] == [0.2, 0.4, 0.6, 0.8]
    assert [r["started"] for r in rows] == pytest.approx([0.2, 0.65, 0.75, 0.85])
    assert [r["finished"] for r in rows] == pytest.approx([0.65, 0.75, 0.85, 0.95])


def test_stale_old_audio_and_wrong_after_correction_are_separate():
    def point(cutoff, finish):
        return dict(line="click 250,500", raw="click 250,500", invalid=False, interrupted=False, cutoff=cutoff, finished=finish)
    rows = [point(1.4, 2.9), point(1.6, 3.1), point(2.8, 3.4)]
    annotate(rows, "en", 1, 0, 2.75, change=1.4)
    assert [r["stale"] for r in rows] == [True, False, False]
    assert [r["wrong_after"] for r in rows] == [False, False, True]
    assert [r["early"] for r in rows] == [True, True, False]
    assert [r["hit"] for r in rows] == [True, False, False]


def test_wait_is_not_an_action_and_invalid_output_is_not_a_wait_decision():
    rows = [dict(line=WAIT, raw=raw, invalid=invalid, interrupted=False, cutoff=1, finished=2)
            for raw, invalid in [(WAIT, False), ("click 250,500\nfinish", True)]]
    annotate(rows, "en", None, 0, None)
    assert not any(r["action"] or r["hit"] or r["mention"] for r in rows)
    assert [r["invalid"] for r in rows] == [False, True]
