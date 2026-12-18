from sd_server.cascade.backend import acts
from sd_server.cascade.fake import FakeTranscriber

from test_cascade_backend import SILENCE, SPEECH, backend_for, models, run, said_in, steps, text

__all__ = ["models"]

PAUSED = [SPEECH, SILENCE, SILENCE, SPEECH, SILENCE, SILENCE, SILENCE, SILENCE]


def heard(seconds: float) -> str:
    return "mike" if seconds < 0.5 else "mike can you click the blue button on your screen"


def test_speech_soon_after_a_step_that_did_nothing_is_heard_with_it_as_one_sentence(models):
    m = models(act=lambda body: ["none"])
    backend = backend_for(m, FakeTranscriber(heard), rejoin_window=1.0)
    run(backend, PAUSED)
    assert [said_in(b) for b in m.executor_calls] == ["The user said: mike", "The user said: mike can you click the blue button on your screen"]
    assert len(m.executor_calls[1]["messages"]) == 2
    assert steps(backend) == [("committed", "mike"), ("committed", "mike can you click the blue button on your screen")]
    assert backend.trace[0]["corrected"] and backend._history[-1].said == "mike can you click the blue button on your screen" and len(backend._history) == 1


def test_without_the_window_the_pause_splits_the_sentence_into_two_requests(models):
    m = models(act=lambda body: ["none"])
    backend = backend_for(m, FakeTranscriber(lambda seconds: "mike" if not m.executor_calls else "can you click the blue button on your screen"))
    run(backend, PAUSED)
    assert [o for o, _ in steps(backend)] == ["committed", "committed"]
    assert said_in(m.executor_calls[1]) == "The user said: can you click the blue button on your screen"
    assert len(m.executor_calls[1]["messages"]) == 4


def test_a_step_that_clicked_is_not_reopened(models):
    replies = iter([["click 1,1\n"], ["click 2,2\n"]])
    m = models(act=lambda body: next(replies))
    backend = backend_for(m, FakeTranscriber(lambda seconds: "open it" if not m.executor_calls else "now close it"), rejoin_window=1.0)
    out = run(backend, PAUSED)
    assert text(sum(out, [])) == "click 1,1\nclick 2,2\n"
    assert said_in(m.executor_calls[1]) == "The user said: now close it"
    assert [o for o, _ in steps(backend)] == ["committed", "committed"]


def test_speech_after_the_window_is_a_new_request(models):
    m = models(act=lambda body: ["none"])
    backend = backend_for(m, FakeTranscriber(lambda seconds: "mike" if not m.executor_calls else "what a day"), rejoin_window=0.5)
    run(backend, [SPEECH, SILENCE, SILENCE, SILENCE, SPEECH, SILENCE, SILENCE, SILENCE])
    assert [o for o, _ in steps(backend)] == ["committed", "committed"]
    assert said_in(m.executor_calls[1]) == "The user said: what a day"


def test_only_say_move_wait_and_none_count_as_doing_nothing():
    assert not acts("") and not acts("none\n") and not acts('say "ok"\nmove 1,2\nwait 100\n')
    assert acts("move 1,2\nclick 1,2\n") and acts('type "hi"\n')
