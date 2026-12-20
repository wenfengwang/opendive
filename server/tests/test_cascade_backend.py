import time

import numpy as np
import pytest
from PIL import Image

from sd_server.cascade.asr import HttpTranscriber
from sd_server.cascade.backend import RECALL, SPOKE_AGAIN, STAGES, CascadeBackend, cascade_backend
from sd_server.cascade.executor import Executor
from sd_server.cascade.fake import FakeOpenAI, FakeTranscriber
from sd_server.cascade.judge import AudioJudge, TextJudge
from sd_server.cascade.prompt import TEXT_JUDGE_PROMPT
from sd_server.cascade.reflex import Reflex
from sd_server.model.backend import Listening, Text, TurnEnd
from sd_server.model.turn import INTERRUPTED
from sd_server.model.turn_policy import DraftGate, SilenceWindow

UNIT = 4000
SPEECH = np.full(UNIT, 0.2, np.float32)
SILENCE = np.zeros(UNIT, np.float32)
FRAME = Image.new("RGB", (64, 36), "white")


class Models:
    """The fake OpenAI service: the judge answers `judged(text)`, the executor `act(body)`."""

    def __init__(self, act, judged=lambda said: "complete", **options):
        self.act, self.judged = act, judged
        self.server = FakeOpenAI(self._chat, **options)

    def _chat(self, body):
        if body["messages"][0]["content"] == TEXT_JUDGE_PROMPT:
            answer = self.judged(body["messages"][1]["content"])
            return answer if isinstance(answer, list) else [answer]
        return self.act(body)

    @property
    def executor_calls(self):
        return [b for b in self.server.requests if b["messages"][0]["content"] != TEXT_JUDGE_PROMPT]

    @property
    def judge_calls(self):
        return [b["messages"][1]["content"] for b in self.server.requests if b["messages"][0]["content"] == TEXT_JUDGE_PROMPT]


@pytest.fixture
def models():
    made = []

    def make(act=lambda body: ["click 500,500\n"], **options):
        made.append(Models(act, **options))
        return made[-1]

    yield make
    for m in made:
        m.server.close()


def until(predicate, timeout=3.0):
    deadline = time.time() + timeout
    while not predicate():
        assert time.time() < deadline, "timed out"
        time.sleep(0.02)


def backend_for(models, transcriber, *, judge=True, reflex=False, policy=None, executor=None, **options):
    options.setdefault("slice_seconds", 1.0)
    backend = CascadeBackend(
        transcriber, executor or Executor(models.server.url, "m"), policy or DraftGate(0.25, 0.25, use_judge=judge, patience=2.5),
        judge=TextJudge(models.server.url, "m") if judge else None, reflex=Reflex.load() if reflex else None, **options,
    )
    backend.reset("PROMPT")
    return backend


def feed(backend, audio, t):
    backend.prefill(audio, FRAME, t)
    return list(backend.generate())


def run(backend, units, start=0):
    return [feed(backend, audio, 0.25 * (start + i + 1)) for i, audio in enumerate(units)]


def text(events):
    return "".join(e.text for e in events if isinstance(e, Text))


def steps(backend):
    return [(t["outcome"], t.get("said")) for t in backend.trace if t["kind"] == "step"]


def said_in(body):
    return body["messages"][-1]["content"][-1]["text"]


def test_a_request_is_transcribed_once_judged_on_its_text_and_released_on_commit(models):
    m = models()
    asr = FakeTranscriber("click the send button")
    backend = backend_for(m, asr)
    out = run(backend, [SPEECH, SPEECH, SILENCE, SILENCE, SILENCE])
    assert out[:2] == [[Listening()], [Listening()]]
    assert out[2] == [Text("click 500,500\n", 0.75), TurnEnd()]
    assert out[3:] == [[Listening()], [Listening()]]
    assert asr.calls == [0.5]
    assert m.judge_calls == ["click the send button"]
    [call] = m.executor_calls
    assert call["chat_template_kwargs"] == {"enable_thinking": False} and call["messages"][0]["content"] == "PROMPT"
    assert said_in(call) == "The user said: click the send button"
    assert call["messages"][-1]["content"][0]["type"] == "image_url"
    assert steps(backend) == [("committed", "click the send button")]


def test_every_stage_of_a_committed_step_is_stamped_in_order(models):
    backend = backend_for(models(act=lambda body: [0.05, "click 1,1\n"]), FakeTranscriber("click it", delay=0.05))
    run(backend, [SPEECH, SILENCE, SILENCE])
    [record] = backend.trace
    times = record["times"]
    assert set(times) == set(STAGES) - {"cancel_requested"}
    pipeline = ["started", "transcribed", "exec_started", "first_token", "first_line", "released"]
    assert [times[s] for s in pipeline] == sorted(times[s] for s in pipeline)
    assert times["ended"] >= times["first_line"]
    assert times["judged"] <= times["committed"] <= times["released"]
    assert times["transcribed"] <= times["judged"] and times["speech_end"] == 0.25
    assert record["asr_ms"] >= 50 and record["judge_ms"] > 0 and record["judged"] == "complete" and record["reply"] == "click 1,1\n"


def test_a_pause_the_judge_calls_unfinished_holds_the_draft_and_more_speech_replaces_it(models):
    m = models(judged=lambda said: "complete" if "button" in said else "unfinished")
    asr = FakeTranscriber(lambda seconds: "please click the" if seconds < 1 else "please click the send button")
    backend = backend_for(m, asr)
    out = run(backend, [SPEECH, SPEECH, SILENCE, SILENCE, SILENCE, SPEECH, SPEECH, SILENCE, SILENCE])
    assert text(sum(out[:7], [])) == ""
    assert out[7] == [Text("click 500,500\n", 2.0), TurnEnd()]
    assert asr.calls == [0.5, 1.75]
    assert m.judge_calls == ["please click the", "please click the send button"]
    assert steps(backend) == [("discarded: speech resumed", "please click the"), ("committed", "please click the send button")]


def test_an_unfinished_request_is_released_after_the_patience(models):
    backend = backend_for(models(judged=lambda said: "unfinished"), FakeTranscriber("click the"))
    out = run(backend, [SPEECH] + [SILENCE] * 11)
    assert text(sum(out[:10], [])) == ""
    assert text(out[10]) == "click 500,500\n"


def test_new_speech_cancels_a_running_transcription(models):
    asr = FakeTranscriber("click it", delay=2.0)
    backend = backend_for(models(), asr)
    run(backend, [SPEECH, SILENCE])
    started = time.perf_counter()
    feed(backend, SPEECH, 0.75)
    assert time.perf_counter() - started < 0.3
    until(lambda: asr.cancelled == 1)
    [record] = backend.trace
    until(lambda: "ended" in record["times"])
    assert record["outcome"] == "discarded: speech resumed"
    assert record["times"]["ended"] - record["times"]["cancel_requested"] < 0.1


def test_new_speech_closes_the_executor_request_of_a_held_draft(models):
    m = models(act=lambda body: [0.6, "click 1,1\n"], judged=lambda said: "unfinished")
    backend = backend_for(m, FakeTranscriber("open the"))
    run(backend, [SPEECH, SILENCE])
    time.sleep(0.1)
    feed(backend, SPEECH, 0.75)
    until(lambda: m.server.aborted)
    [record] = backend.trace
    until(lambda: "ended" in record["times"])
    assert "exec_started" in record["times"] and "first_line" not in record["times"]
    assert record["times"]["ended"] - record["times"]["cancel_requested"] < 0.1


def test_speech_during_a_committed_stream_drops_the_lines_not_yet_written_and_tells_the_next_call(models):
    replies = iter([["click 1,1\n", 0.8, "click 2,2\n"], ["click 3,3\n"]])
    m = models(act=lambda body: next(replies))
    heard = iter(["fill the form", "no stop"])
    backend = backend_for(m, FakeTranscriber(lambda seconds: next(heard)), slice_seconds=0.1)
    out = run(backend, [SPEECH, SILENCE])
    assert text(out[1]) == "click 1,1\n" and TurnEnd() not in out[1]
    out = run(backend, [SPEECH, SILENCE, SILENCE], start=2)
    assert "click 2,2" not in text(sum(out, []))
    assert text(sum(out, [])) == "click 3,3\n"
    first, second = m.executor_calls
    assert second["messages"][1]["content"] == "The user said: fill the form" and second["messages"][2]["content"] == "click 1,1\n"
    assert said_in(second) == f"The user said: no stop\n{SPOKE_AGAIN}"
    assert [o for o, _ in steps(backend)] == ["cancelled: speech resumed", "committed"]
    until(lambda: m.server.aborted)


def test_command_results_start_a_follow_up_call_with_the_history_until_the_model_says_none(models):
    replies = iter([["click 1,1\n"], ["none"], ["click 9,9\n"]])
    m = models(act=lambda body: next(replies))
    backend = backend_for(m, FakeTranscriber("open the photos folder"))
    run(backend, [SPEECH, SILENCE])
    backend.add_text("Command results: cmd_1 click at 1,1: succeeded")
    out = feed(backend, SILENCE, 0.75)
    assert out == [TurnEnd()]
    follow = m.executor_calls[1]
    assert said_in(follow) == "Command results: cmd_1 click at 1,1: succeeded"
    assert follow["messages"][1]["content"] == "The user said: open the photos folder"
    backend.add_text("Command results: cmd_2: succeeded")
    assert feed(backend, SILENCE, 1.0) == [Listening()]
    assert len(m.executor_calls) == 2


def test_typed_text_alone_starts_a_call(models):
    m = models()
    backend = backend_for(m, FakeTranscriber(""))
    backend.add_text("open the settings")
    assert text(feed(backend, SILENCE, 0.25)) == "click 500,500\n"
    assert said_in(m.executor_calls[0]) == "open the settings"


def test_a_reflex_phrase_runs_without_the_judge_or_the_executor_and_its_results_wait(models):
    m = models()
    backend = backend_for(m, FakeTranscriber("往下滚一下"), reflex=True)
    out = run(backend, [SPEECH, SILENCE])
    assert out[1] == [Text("scroll 400\n", 0.5), TurnEnd()]
    assert m.server.requests == []
    assert backend.trace[0]["source"] == "reflex:scroll_down" and backend.trace[0]["judge"] == "rule"
    backend.add_text("Command results: cmd_1 scroll: succeeded")
    assert feed(backend, SILENCE, 0.75) == [Listening()]
    backend.transcriber.text = lambda seconds: "再多一点"
    out = run(backend, [SPEECH, SILENCE], start=3)
    assert out[1] == [Text("scroll 400\n", 1.25), TurnEnd()]
    assert m.server.requests == []


def test_with_the_reflex_off_the_phrase_goes_to_the_model(models):
    m = models(act=lambda body: ["scroll 300\n"])
    backend = backend_for(m, FakeTranscriber("scroll down"), reflex=False)
    assert text(run(backend, [SPEECH, SILENCE])[1]) == "scroll 300\n"
    assert said_in(m.executor_calls[0]) == "The user said: scroll down"


def test_a_say_line_leaves_before_the_commit_and_the_click_waits(models):
    m = models(act=lambda body: ['say "Opening it"\n', "click 1,1\n"], judged=lambda said: "unfinished")
    backend = backend_for(m, FakeTranscriber("open it"))
    out = run(backend, [SPEECH, SILENCE])
    time.sleep(0.3)
    out += run(backend, [SILENCE, SILENCE], start=2)
    assert text(sum(out, [])) == 'say "Opening it"\n'
    assert all(e.basis == 0.5 for e in sum(out, []) if isinstance(e, Text))


def test_an_empty_transcript_and_a_none_answer_send_nothing(models):
    m = models(act=lambda body: ["none"])
    backend = backend_for(m, FakeTranscriber(""))
    out = run(backend, [SPEECH, SILENCE, SILENCE])
    assert text(sum(out, [])) == "" and m.server.requests == []
    backend.transcriber.text = lambda seconds: "what a nice day"
    out = run(backend, [SPEECH, SILENCE, SILENCE], start=3)
    assert text(sum(out, [])) == "" and len(m.executor_calls) == 1
    backend.add_text("Command results: late")
    assert feed(backend, SILENCE, 2.0) == [Listening()]


def test_the_trace_keeps_the_model_text_that_no_command_came_out_of(models):
    m = models(act=lambda body: ["I cannot see that button.\n", "none"])
    backend = backend_for(m, FakeTranscriber("click the blue button"))
    out = run(backend, [SPEECH, SILENCE, SILENCE])
    assert text(sum(out, [])) == ""
    until(lambda: backend.trace[0].get("raw") is not None)
    assert backend.trace[0]["raw"] == "I cannot see that button.\nnone"


def test_with_settle_a_follow_up_waits_while_the_screen_moves_and_at_most_settle_units(models):
    m = models(act=lambda body: ["click 1,1\n"])
    backend = backend_for(m, FakeTranscriber("open the photos folder"), settle=0.01, settle_units=2)
    run(backend, [SPEECH, SILENCE])
    black, white = Image.new("RGB", (64, 36), "black"), FRAME
    backend.add_text("Command results: cmd_1: succeeded")
    backend.prefill(SILENCE, black, 0.75)
    assert list(backend.generate()) == [Listening()]
    backend.prefill(SILENCE, black, 1.0)
    out = list(backend.generate())
    assert text(out) == "click 1,1\n" and len(m.executor_calls) == 2
    backend.add_text("Command results: cmd_2: succeeded")
    for t, frame in ((1.25, white), (1.5, black)):
        backend.prefill(SILENCE, frame, t)
        assert list(backend.generate()) == [Listening()]
    backend.prefill(SILENCE, white, 1.75)
    assert text(list(backend.generate())) == "click 1,1\n" and len(m.executor_calls) == 3


def test_without_settle_a_follow_up_starts_at_once_on_a_moving_screen(models):
    m = models(act=lambda body: ["click 1,1\n"])
    backend = backend_for(m, FakeTranscriber("open the photos folder"))
    run(backend, [SPEECH, SILENCE])
    backend.add_text("Command results: cmd_1: succeeded")
    backend.prefill(SILENCE, Image.new("RGB", (64, 36), "black"), 0.75)
    assert text(list(backend.generate())) == "click 1,1\n"


def test_with_recall_a_follow_up_repeats_the_request_it_continues(models):
    m = models(act=lambda body: ["click 1,1\n"])
    backend = backend_for(m, FakeTranscriber("search for laptop and open the second result"), recall=True)
    run(backend, [SPEECH, SILENCE])
    backend.add_text("Command results: cmd_1: succeeded")
    feed(backend, SILENCE, 0.75)
    assert said_in(m.executor_calls[1]) == f"Command results: cmd_1: succeeded\n{RECALL}search for laptop and open the second result"
    backend.add_text("Command results: cmd_2: succeeded")
    feed(backend, SILENCE, 1.0)
    assert said_in(m.executor_calls[2]).endswith(f"{RECALL}search for laptop and open the second result")


def test_without_recall_a_follow_up_carries_only_the_results(models):
    m = models(act=lambda body: ["click 1,1\n"])
    backend = backend_for(m, FakeTranscriber("search for laptop and open the second result"))
    run(backend, [SPEECH, SILENCE])
    backend.add_text("Command results: cmd_1: succeeded")
    feed(backend, SILENCE, 0.75)
    assert said_in(m.executor_calls[1]) == "Command results: cmd_1: succeeded"


def test_interrupt_cancels_the_running_step_and_the_next_call_says_so(models):
    replies = iter([["click 1,1\n", 1.0, "click 2,2\n"], ["click 3,3\n"]])
    m = models(act=lambda body: next(replies))
    backend = backend_for(m, FakeTranscriber("do it"), slice_seconds=0.1)
    out = run(backend, [SPEECH, SILENCE])
    assert text(out[1]) == "click 1,1\n"
    backend.interrupt()
    out = run(backend, [SILENCE, SILENCE], start=2)
    assert text(sum(out, [])) == ""
    backend.add_text("Command results: cmd_1: interrupted (user_took_control)")
    assert text(feed(backend, SILENCE, 1.25)) == "click 3,3\n"
    assert said_in(m.executor_calls[1]) == f"{INTERRUPTED}\nCommand results: cmd_1: interrupted (user_took_control)"
    assert steps(backend)[0][0] == "cancelled: interrupted"


def test_a_transcription_timeout_ends_the_turn_without_commands(models):
    m = models(asr_delay=1.0)
    backend = backend_for(m, HttpTranscriber(m.server.url, "asr", timeout=0.2))
    out = run(backend, [SPEECH, SILENCE, SILENCE])
    assert text(sum(out, [])) == ""
    assert m.executor_calls == []
    [record] = backend.trace
    assert record["outcome"] == "error" and "timed out" in record["error"]


def test_an_executor_timeout_ends_the_turn_without_commands(models):
    m = models(act=lambda body: [1.0, "click 1,1\n"])
    backend = backend_for(m, FakeTranscriber("click it"), executor=Executor(m.server.url, "m", timeout=0.2))
    out = run(backend, [SPEECH, SILENCE, SILENCE, SILENCE])
    assert text(sum(out, [])) == ""
    assert backend.trace[0]["outcome"] == "error"


def test_a_judge_that_fails_lets_the_draft_through(models):
    m = models(act=lambda body: ["click 1,1\n"], judged=lambda said: [0.5, "unfinished"])
    backend = backend_for(m, FakeTranscriber("click it"))
    backend.judge = TextJudge(m.server.url, "m", timeout=0.1)
    out = run(backend, [SPEECH, SILENCE, SILENCE])
    assert text(sum(out, [])) == "click 1,1\n"
    assert "judge_error" in backend.trace[0]


def test_a_silence_window_answers_without_a_draft(models):
    m = models()
    backend = backend_for(m, FakeTranscriber("click it"), judge=False, policy=SilenceWindow(0.5))
    out = run(backend, [SPEECH, SILENCE, SILENCE])
    assert out[1] == [Listening()] and text(out[2]) == "click 500,500\n"


def test_long_silence_gives_the_utterance_up(models):
    m = models(judged=lambda said: "unfinished")
    backend = backend_for(m, FakeTranscriber("click the"), policy=DraftGate(0.25, 0.25, use_judge=True, patience=None), give_up_seconds=1.0)
    out = run(backend, [SPEECH] + [SILENCE] * 6)
    assert text(sum(out, [])) == ""
    assert steps(backend) == [("discarded: gave up", "click the")]
    assert out[-1] == [Listening()]


def test_the_factory_wires_the_judges_the_reflex_and_the_gate():
    backend = cascade_backend("http://127.0.0.1:1/v1", "qwen3.8", "http://127.0.0.1:2/v1", "asr", seconds=0.5, patience=None)
    assert isinstance(backend.judge, TextJudge) and isinstance(backend.reflex, Reflex) and isinstance(backend.transcriber, HttpTranscriber)
    assert (backend.policy.draft_at, backend.policy.release_at, backend.policy.use_judge, backend.policy.patience) == (0.25, 0.5, True, None)
    assert backend.executor.extra == {"chat_template_kwargs": {"enable_thinking": False}} and backend.executor.max_lines == 4
    audio = cascade_backend("u", "m", "a", "r", judge="audio", judge_url="http://127.0.0.1:3/v1", judge_model="qwen3omni", reflex=False, extra={})
    assert isinstance(audio.judge, AudioJudge) and audio.reflex is None and audio.executor.extra == {}
    assert backend.settle is None and not backend.recall and backend.executor.longest == 1280
    off = cascade_backend("u", "m", "a", "r", judge="off", lines=2, settle=0.01, recall=True, image_longest=960)
    assert off.judge is None and off.policy.use_judge is False and off.executor.max_lines == 2
    assert off.settle == 0.01 and off.recall and off.executor.longest == 960
