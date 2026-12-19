import time

import numpy as np
import pytest

from sd_server.cascade.backend import CascadeBackend
from sd_server.cascade.executor import Executor
from sd_server.cascade.fake import FakeTranscriber
from sd_server.cascade.judge import TextJudge
from sd_server.model.backend import Listening, Text, TurnEnd
from sd_server.model.turn_policy import DraftGate

from test_cascade_backend import FRAME, models, said_in, text  # noqa: F401

UNIT = 1600
SPEECH = np.full(UNIT, 0.2, np.float32)
SILENCE = np.zeros(UNIT, np.float32)
TAILED = np.concatenate([np.full(UNIT - 960, 0.2, np.float32), np.zeros(960, np.float32)])


def fast_backend(m, asr, *, speculate_at=0.1, trailing_silence=False):
    backend = CascadeBackend(asr, Executor(m.server.url, "m"), DraftGate(speculate_at, 0.25, use_judge=True, patience=2.5), judge=TextJudge(m.server.url, "m"),
                             slice_seconds=0.05, trailing_silence=trailing_silence)
    backend.reset("PROMPT")
    return backend


def unit(backend, audio, t):
    backend.prefill(audio, FRAME, t)
    return list(backend.generate())


def run(backend, units, start=0, pause=0.0):
    out = []
    for i, audio in enumerate(units):
        out.append(unit(backend, audio, 0.1 * (start + i + 1)))
        time.sleep(pause)
    return out


def test_a_step_starts_after_the_first_quiet_unit_and_its_click_waits_for_the_commit(models):
    m = models(act=lambda body: ["click 500,500\n"])
    backend = fast_backend(m, FakeTranscriber("click send"))
    out = run(backend, [SPEECH, SPEECH, SILENCE], pause=0.15)
    assert len(m.executor_calls) == 1 and len(backend.trace) == 1
    out += run(backend, [SILENCE], start=3, pause=0.15)
    assert text(sum(out, [])) == "" and backend.trace[0]["outcome"] is None
    [line, end] = run(backend, [SILENCE], start=4)[0]
    assert line.text == "click 500,500\n" and line.basis == pytest.approx(0.3) and end == TurnEnd()
    assert backend.trace[0]["outcome"] == "committed"


def test_speech_after_a_speculative_start_throws_the_step_away_and_hears_the_whole_request(models):
    m = models(act=lambda body: ["click 500,500\n"])
    asr = FakeTranscriber(lambda seconds: "click" if seconds < 0.3 else "click send")
    backend = fast_backend(m, asr)
    out = run(backend, [SPEECH, SPEECH, SILENCE, SPEECH, SILENCE, SILENCE, SILENCE], pause=0.1)
    assert text(sum(out, [])) == "click 500,500\n"
    assert [(s["outcome"], s.get("said")) for s in backend.trace] == [("discarded: speech resumed", "click"), ("committed", "click send")]
    assert said_in(m.executor_calls[-1]) == "The user said: click send"


def test_a_speculative_start_does_not_wait_for_the_judge(models):
    m = models(act=lambda body: ["click 500,500\n"], judged=lambda said: [0.4, "complete"])
    backend = fast_backend(m, FakeTranscriber("click send"))
    run(backend, [SPEECH, SPEECH])
    started = time.perf_counter()
    unit(backend, SILENCE, 0.3)
    assert time.perf_counter() - started < 0.1
    out = []
    for i in range(3):
        out += unit(backend, SILENCE, 0.4 + 0.1 * i)
    assert text(out) == "click 500,500\n"


def test_the_quiet_end_of_a_loud_unit_counts_as_silence(models):
    m = models(act=lambda body: ["click 500,500\n"])
    backend = fast_backend(m, FakeTranscriber("click send"), trailing_silence=True)
    assert backend._quiet_tail(TAILED) == pytest.approx(0.06)
    assert backend._quiet_tail(SPEECH) == 0.0
    out = run(backend, [SPEECH, TAILED, SILENCE], pause=0.15)
    [step] = backend.trace
    assert step["times"]["speech_end"] == pytest.approx(0.2 - 0.06)
    out += run(backend, [SILENCE], start=3)
    assert text(out[3]) == "click 500,500\n" and text(sum(out[:3], [])) == ""


def test_without_trailing_silence_the_same_speech_commits_a_unit_later(models):
    m = models(act=lambda body: ["click 500,500\n"])
    backend = fast_backend(m, FakeTranscriber("click send"))
    out = run(backend, [SPEECH, TAILED, SILENCE, SILENCE], pause=0.15)
    assert text(sum(out, [])) == ""
    assert text(run(backend, [SILENCE], start=4)[0]) == "click 500,500\n"


def test_the_default_gate_still_waits_for_the_verdict_in_the_unit_that_starts_the_step(models):
    m = models(act=lambda body: ["click 500,500\n"], judged=lambda said: [0.2, "complete"])
    backend = fast_backend(m, FakeTranscriber("click send"), speculate_at=0.25)
    run(backend, [SPEECH, SPEECH, SILENCE, SILENCE])
    out = unit(backend, SILENCE, 0.5)
    assert out[-1] == TurnEnd() and text(out) == "click 500,500\n"
    assert all(isinstance(e, Listening) for e in sum(run(backend, [SILENCE], start=5), []))


def test_the_factory_scales_the_executor_frame_to_image_longest():
    from sd_server.cascade.backend import cascade_backend

    backend = cascade_backend("http://127.0.0.1:9/v1", "m", "http://127.0.0.1:9/v1", "a", image_longest=640)
    assert backend.executor.longest == 640
    assert cascade_backend("http://127.0.0.1:9/v1", "m", "http://127.0.0.1:9/v1", "a").executor.longest == 1280
