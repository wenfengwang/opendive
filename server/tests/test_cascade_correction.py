import time

from sd_server.cascade.fake import FakeTranscriber
from sd_server.model.backend import Listening, Text, TurnEnd

from test_cascade_backend import SILENCE, SPEECH, backend_for, feed, models, run, said_in, steps, text

__all__ = ["models"]


def test_a_click_waits_out_the_window_after_the_speech_and_its_target_is_shown_at_once(models):
    backend = backend_for(models(), FakeTranscriber("click the send button"), correction_window=1.0)
    out = run(backend, [SPEECH, SILENCE, SILENCE, SILENCE, SILENCE, SILENCE])
    assert out[1] == [Text("move 500,500\n", 0.5)]
    assert out[2:4] == [[], []]
    assert out[4] == [Text("click 500,500\n", 0.5), TurnEnd()]
    assert out[5] == [Listening()]
    assert backend.trace[0]["reply"] == "move 500,500\nclick 500,500\n"


def test_speech_inside_the_window_drops_the_click_and_the_next_step_hears_request_and_correction_together(models):
    replies = iter([["click 100,100\n"], ["click 900,900\n"]])
    m = models(act=lambda body: next(replies))
    asr = FakeTranscriber(lambda seconds: "click submit" if seconds < 0.6 else "click submit no not that one click cancel")
    backend = backend_for(m, asr, correction_window=1.25)
    out = run(backend, [SPEECH, SILENCE, SILENCE, SILENCE, SPEECH, SILENCE, SILENCE, SILENCE, SILENCE, SILENCE, SILENCE, SILENCE])
    released = text(sum(out, []))
    assert "click 100,100" not in released
    assert released == "move 100,100\nmove 900,900\nclick 900,900\n"
    first, second = m.executor_calls
    assert said_in(second) == "The user said: click submit no not that one click cancel"
    assert len(second["messages"]) == 2
    assert steps(backend) == [("cancelled: corrected", "click submit"), ("committed", "click submit no not that one click cancel")]
    assert backend.trace[0]["corrected"]


def test_reversible_lines_leave_at_once_and_everything_after_a_held_line_keeps_its_order(models):
    m = models(act=lambda body: ['say "on it"\n', "click 10,10\n", "move 20,20\n", 'type "hi"\n'])
    backend = backend_for(m, FakeTranscriber("type hi in the box"), correction_window=0.5)
    out = run(backend, [SPEECH, SILENCE, SILENCE, SILENCE])
    assert text(out[1]) == 'say "on it"\nmove 10,10\n'
    assert text(out[2]) + text(out[3]) == 'click 10,10\nmove 20,20\ntype "hi"\n'


def test_a_follow_up_on_command_results_is_not_held(models):
    replies = iter([["click 1,1\n"], ["click 2,2\n"]])
    backend = backend_for(models(act=lambda body: next(replies)), FakeTranscriber("open it"), correction_window=0.5)
    run(backend, [SPEECH, SILENCE, SILENCE, SILENCE])
    backend.add_text("Command results: cmd_1 click at 1,1: succeeded")
    assert text(feed(backend, SILENCE, 1.25)) == "click 2,2\n"


def test_speech_after_the_window_is_a_new_request(models):
    replies = iter([["click 1,1\n"], ["click 2,2\n"]])
    heard = iter(["open it", "now close it"])
    m = models(act=lambda body: next(replies))
    backend = backend_for(m, FakeTranscriber(lambda seconds: next(heard)), correction_window=0.5)
    run(backend, [SPEECH, SILENCE, SILENCE, SILENCE, SILENCE])
    out = run(backend, [SPEECH, SILENCE, SILENCE, SILENCE, SILENCE], start=5)
    assert text(sum(out, [])) == "move 2,2\nclick 2,2\n"
    assert m.executor_calls[1]["messages"][1]["content"] == "The user said: open it"
    assert [o for o, _ in steps(backend)] == ["committed", "committed"]


def test_an_interrupt_inside_the_window_drops_the_click_and_does_not_reopen(models):
    backend = backend_for(models(), FakeTranscriber("click it"), correction_window=1.0)
    run(backend, [SPEECH, SILENCE])
    backend.interrupt()
    out = run(backend, [SILENCE, SILENCE, SILENCE, SILENCE], start=2)
    assert "click" not in text(sum(out, []))
    assert backend._reopen is None


def test_speech_in_the_unit_the_window_ends_is_still_a_correction_while_the_click_is_held(models):
    replies = iter([["click 100,100\n"], ["click 900,900\n"]])
    asr = FakeTranscriber(lambda seconds: "click submit" if seconds < 0.4 else "click submit no click cancel")
    backend = backend_for(models(act=lambda body: next(replies)), asr, correction_window=0.5)
    out = run(backend, [SPEECH, SILENCE, SPEECH, SILENCE, SILENCE, SILENCE, SILENCE])
    assert "click 100,100" not in text(sum(out, []))
    assert [o for o, _ in steps(backend)][:1] == ["cancelled: corrected"]


def test_a_step_that_only_holds_lines_does_not_hold_up_the_unit(models):
    backend = backend_for(models(), FakeTranscriber("click it"), correction_window=2.0)
    run(backend, [SPEECH, SILENCE])
    started = time.perf_counter()
    assert feed(backend, SILENCE, 0.75) == []
    assert time.perf_counter() - started < 0.2
