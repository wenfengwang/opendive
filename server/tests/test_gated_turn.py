import threading

import numpy as np
import pytest
from PIL import Image

from sd_server.model.backend import Listening, Text, TurnEnd
from sd_server.model.gated_turn import GatedTurnBackend, Router
from sd_server.model.turn import TurnBackend
from sd_server.model.turn_policy import Draft, DraftGate, Heard, Judged, Plan, Scripted, SilenceWindow

UNIT = 4000
SPEECH = np.full(UNIT, 0.2, np.float32)
SILENCE = np.zeros(UNIT, np.float32)
FRAME = Image.new("RGB", (8, 8))


class Respond:
    def __init__(self, answers):
        self.answers = list(answers)
        self.calls = []
        self.closed = threading.Event()
        self.hold = None

    def __call__(self, system, frame, audio, texts, history):
        self.calls.append((None if audio is None else len(audio), list(texts), len(history)))
        answer = self.answers[min(len(self.calls) - 1, len(self.answers) - 1)]
        try:
            for piece in answer:
                if piece is None:
                    self.hold.wait(5)
                    continue
                yield piece
        finally:
            self.closed.set()


def feed(backend, audio, t):
    backend.prefill(audio, FRAME, t)
    return list(backend.generate())


def text(events):
    return "".join(e.text for e in events if isinstance(e, Text))


def run(backend, units):
    return [feed(backend, audio, 0.25 * (i + 1)) for i, audio in enumerate(units)]


def test_router_reads_verdict_and_gates_by_verb():
    router = Router(frozenset({"say"}))
    router.feed("say \"hi\"\ncl")
    assert router.verdict == "complete" and router.take() == 'say "hi"\n'
    router.feed("ick 1,2\n")
    assert router.take() == "" and "".join(router.held) == "click 1,2\n"
    router.commit()
    assert router.take() == "click 1,2\n"

    waiting = Router(frozenset())
    waiting.feed("wait")
    assert waiting.verdict == "pending"
    waiting.end()
    assert waiting.verdict == "unfinished" and waiting.held == []

    timed = Router(frozenset())
    timed.feed("wait 500\n")
    assert timed.verdict == "complete" and "".join(timed.held) == "wait 500\n"

    none = Router(frozenset())
    none.feed("none")
    none.end()
    assert none.verdict == "none"

    bare = Router(frozenset())
    bare.feed("click 1,1\nfinish")
    bare.end()
    assert "".join(bare.held) == "click 1,1\nfinish"


def test_silence_window_behaves_like_the_turn_backend():
    units = [SILENCE, SPEECH, SPEECH, SILENCE, SILENCE, SILENCE]
    old = TurnBackend(lambda *a: iter(["click 5", "00,300\n"]), silence_units=2)
    old.reset("s")
    new = GatedTurnBackend(Respond([["click 5", "00,300\n"]]), SilenceWindow(0.5))
    new.reset("s")
    assert run(new, units) == run(old, units)


def test_a_draft_holds_clicks_until_the_window_has_passed_and_keeps_its_frame_time():
    respond = Respond([['say "ok"\n', "click 500,300\n"]])
    backend = GatedTurnBackend(respond, DraftGate(0.25, 0.75))
    backend.reset("s")
    out = run(backend, [SPEECH, SPEECH, SILENCE, SILENCE, SILENCE, SILENCE])
    assert out[2][0] == Text('say "ok"\n', 0.75)
    assert out[2][-1] == Listening() and out[3] == [Listening()]
    assert text(out[4]) == "click 500,300\n" and out[4][-2:] == [Text("click 500,300\n", 0.75), TurnEnd()]
    assert all(e.basis == 0.75 for e in out[4] if isinstance(e, Text))
    assert out[5] == [Listening()]
    assert len(respond.calls) == 1


def test_speech_after_a_draft_discards_it_and_the_next_draft_hears_everything():
    respond = Respond([["click 1,1\n"], ["click 2,2\n"]])
    backend = GatedTurnBackend(respond, DraftGate(0.25, 0.5))
    backend.reset("s")
    out = run(backend, [SPEECH, SILENCE, SPEECH, SILENCE, SILENCE])
    assert text(sum(out[:4], [])) == ""
    assert respond.closed.wait(2)
    assert text(out[4]) == "click 2,2\n"
    assert [c[0] for c in respond.calls] == [2 * UNIT, 4 * UNIT]
    outcomes = [t["outcome"] for t in backend.trace if t["kind"] == "draft"]
    assert outcomes == ["discarded: speech resumed", "committed"]


def test_an_unfinished_verdict_keeps_the_turn_open_until_the_user_speaks_again():
    respond = Respond([["wait"], ["click 3,3\n"]])
    backend = GatedTurnBackend(respond, DraftGate(0.25, 0.25, use_verdict=True))
    backend.reset("s")
    out = run(backend, [SPEECH, SILENCE, SILENCE, SILENCE, SPEECH, SILENCE])
    assert all(events == [Listening()] for events in out[:5])
    assert text(out[5]) == "click 3,3\n" and out[5][-1] == TurnEnd()
    assert len(respond.calls) == 2


def test_a_complete_verdict_commits_in_the_unit_that_drafted():
    backend = GatedTurnBackend(Respond([["click 4,4", "\n"]]), DraftGate(0.25, 0.25, use_verdict=True))
    backend.reset("s")
    out = run(backend, [SPEECH, SILENCE, SILENCE])
    assert text(out[1]) == "click 4,4\n" and out[1][-1] == TurnEnd()
    assert out[2] == [Listening()]


def test_a_none_verdict_ends_the_turn_without_text_and_settles_it():
    backend = GatedTurnBackend(Respond([["none"]]), DraftGate(0.25, 0.25, use_verdict=True))
    backend.reset("s")
    out = run(backend, [SPEECH, SILENCE, SILENCE])
    assert out[1] == [TurnEnd()] and out[2] == [Listening()]


def test_a_forced_commit_on_an_unfinished_draft_gives_the_turn_up():
    backend = GatedTurnBackend(Respond([["wait"]]), Scripted([Plan(speculate=True), Plan(commit=True)]))
    backend.reset("s")
    out = run(backend, [SPEECH, SILENCE, SILENCE])
    assert out[1] == [Listening()] and out[2] == [Listening()]
    assert [t["outcome"] for t in backend.trace] == ["gave up"]


def test_results_alone_trigger_a_call_unless_the_last_answer_settled_the_request():
    respond = Respond([["click 1,1\n"], ["finish"]])
    backend = GatedTurnBackend(respond, SilenceWindow(0.25))
    backend.reset("s")
    run(backend, [SPEECH, SILENCE])
    backend.add_text("Command results: cmd_1: succeeded")
    assert text(feed(backend, SILENCE, 1.0)) == "finish"
    backend.add_text("Command results: cmd_2: succeeded")
    assert feed(backend, SILENCE, 1.25) == [Listening()]
    assert respond.calls[1][1] == ["Command results: cmd_1: succeeded"]


def test_interrupt_drops_the_draft_and_the_next_call_says_so():
    from sd_server.model.turn import INTERRUPTED

    respond = Respond([["click 1,1\n"], ["click 2,2\n"]])
    backend = GatedTurnBackend(respond, DraftGate(0.25, 0.75))
    backend.reset("s")
    run(backend, [SPEECH, SILENCE])
    backend.interrupt()
    out = run(backend, [SPEECH, SILENCE, SILENCE, SILENCE])
    assert text(out[-1]) == "click 2,2\n"
    assert respond.calls[1][1] == [INTERRUPTED]


def test_a_draft_that_is_still_streaming_at_commit_is_followed_to_its_end():
    respond = Respond([["click 1,1\n", None, "click 2,2\n"]])
    respond.hold = threading.Event()
    backend = GatedTurnBackend(respond, DraftGate(0.25, 0.5))
    backend.reset("s")
    run(backend, [SPEECH, SILENCE])
    threading.Timer(0.2, respond.hold.set).start()
    out = feed(backend, SILENCE, 0.75)
    assert text(out) == "click 1,1\nclick 2,2\n" and out[-1] == TurnEnd()


def test_judged_asks_once_per_audio_and_commits_on_yes():
    asked = []
    answers = iter([False, True])
    policy = Judged(lambda audio: asked.append(len(audio)) or next(answers))
    backend = GatedTurnBackend(Respond([["click 1,1\n"]]), policy)
    backend.reset("s")
    out = run(backend, [SPEECH, SILENCE, SILENCE, SPEECH, SILENCE])
    assert asked == [2 * UNIT, 5 * UNIT]
    assert text(out[4]) == "click 1,1\n"


def test_policies_decide_from_silence_and_the_draft():
    heard = lambda s: Heard(SPEECH, s)
    assert SilenceWindow(0.5).decide(heard(0.25), None) == Plan()
    assert SilenceWindow(0.5).decide(heard(0.5), None) == Plan(commit=True)
    gate = DraftGate(0.25, 0.75)
    assert gate.decide(heard(0.0), None) == Plan()
    assert gate.decide(heard(0.25), None) == Plan(speculate=True)
    assert gate.decide(heard(0.75), None) == Plan(speculate=True, commit=True)


def test_warm_is_called_once_when_speech_starts_with_the_frame_and_history():
    import time

    calls = []
    backend = GatedTurnBackend(Respond([["click 1,1\n"]]), SilenceWindow(0.25), warm=lambda system, frame, history: calls.append((system, frame, len(history))))
    backend.reset("s")
    run(backend, [SILENCE, SPEECH, SPEECH, SILENCE])
    time.sleep(0.1)
    assert calls == [("s", FRAME, 0)]


def test_qwen_backend_wires_the_policy_and_the_judge():
    from sd_server.model.qwen_turn import qwen_backend

    silence = qwen_backend("http://127.0.0.1:1/v1", "m", "silence", 0.5)
    assert isinstance(silence.policy, SilenceWindow) and silence.policy.seconds == 0.5 and silence.judge is None
    draft = qwen_backend("http://127.0.0.1:1/v1", "m", "draft", 0.75)
    assert isinstance(draft.policy, DraftGate) and (draft.policy.release_at, draft.policy.use_judge) == (0.75, True)
    assert draft.judge is not None and draft.warm is not None


def test_completeness_judge_reads_the_first_word():
    from sd_server.model.openai_chat import completeness_judge

    seen = []
    chat = lambda system, frame, audio, texts, history: iter(seen.append(frame) or ["Unfin", "ished."])
    assert completeness_judge(chat, "p")(SPEECH) is False
    assert completeness_judge(lambda *a: iter(["complete"]), "p")(SPEECH) is True
    assert seen == [None]


def test_canonical_audio_does_not_depend_on_the_silence_around_the_speech():
    from sd_server.model.openai_chat import canonical

    speech = np.full(8000, 0.2, np.float32)
    a = canonical(np.concatenate([np.zeros(500, np.float32), speech, np.zeros(1000, np.float32)]))
    b = canonical(np.concatenate([np.zeros(6000, np.float32), speech, np.zeros(9000, np.float32)]))
    assert len(a) == len(b) == 3200 + 8000 + 4800 and np.array_equal(a, b)
    assert np.array_equal(canonical(np.zeros(100, np.float32)), np.zeros(100, np.float32))



def default_draft_backend(answers, judge, **options):
    from sd_server.model.qwen_turn import qwen_backend

    backend = qwen_backend("http://127.0.0.1:1/v1", "m", "draft", 0.25, **options)
    backend.respond, backend.judge, backend.warm = Respond(answers), judge, None
    backend.reset("s")
    return backend


def drafts(backend):
    return [(t["outcome"], t["judged"]) for t in backend.trace if t["kind"] == "draft"]


def test_a_complete_request_the_judge_calls_unfinished_is_released_after_the_patience():
    backend = default_draft_backend([["click 317,500\n"]], lambda audio: False)
    out = run(backend, [SPEECH, SPEECH] + [SILENCE] * 14)
    assert all(events == [Listening()] for events in out[:11])
    assert out[11] == [Text("click 317,500\n", 0.75), TurnEnd()]
    assert all(events == [Listening()] for events in out[12:])
    assert drafts(backend) == [("committed", "unfinished")]


def test_without_patience_the_held_draft_is_given_up_and_nothing_is_sent():
    backend = default_draft_backend([["click 317,500\n"]], lambda audio: False, patience=None)
    out = run(backend, [SPEECH, SPEECH] + [SILENCE] * 40)
    assert text(sum(out, [])) == ""
    assert drafts(backend) == [("discarded: gave up", "unfinished")]


@pytest.mark.parametrize("pause_units", [1, 2, 4, 8, 9])
def test_a_pause_inside_the_request_shorter_than_the_patience_releases_nothing(pause_units):
    respond = [["click 1,1\n"], ["click 2,2\n"]]
    backend = default_draft_backend(respond, lambda audio: len(audio) > (2 + pause_units) * UNIT)
    out = run(backend, [SPEECH, SPEECH] + [SILENCE] * pause_units + [SPEECH, SILENCE, SILENCE])
    assert text(sum(out[:-2], [])) == ""
    assert text(out[-2] + out[-1]) == "click 2,2\n"
    assert backend.respond.calls[-1][0] == (3 + pause_units + 1) * UNIT
    assert drafts(backend)[-1] == ("committed", "complete")
    assert all(outcome == "discarded: speech resumed" for outcome, _ in drafts(backend)[:-1])


def test_speech_just_before_the_patience_drops_the_held_draft():
    backend = default_draft_backend([["click 1,1\n"], ["click 2,2\n"]], lambda audio: False)
    out = run(backend, [SPEECH, SPEECH] + [SILENCE] * 9 + [SPEECH] + [SILENCE] * 9)
    assert text(sum(out, [])) == ""
    assert drafts(backend) == [("discarded: speech resumed", "unfinished")]
    out = run(backend, [SILENCE])
    assert text(out[0]) == "click 2,2\n"
    assert backend.respond.calls[-1][0] == 13 * UNIT


def test_at_the_patience_a_draft_the_model_itself_answered_with_wait_gives_the_turn_up():
    backend = default_draft_backend([["wait"]], lambda audio: False)
    out = run(backend, [SPEECH] + [SILENCE] * 12)
    assert text(sum(out, [])) == ""
    assert drafts(backend) == [("gave up", "unfinished")]


def test_draft_gate_patience_boundaries():
    heard = lambda s: Heard(SPEECH, s)
    held = Draft("complete", "unfinished", 1.0)
    gate = DraftGate(0.25, 0.25, use_judge=True, patience=2.5)
    assert gate.decide(heard(2.25), held) == Plan(speculate=True)
    assert gate.decide(heard(2.5), held) == Plan(speculate=True, commit=True)
    assert gate.decide(heard(2.5), None) == Plan(speculate=True)
    assert gate.decide(heard(0.25), Draft("complete", "complete", 0.1)) == Plan(speculate=True, commit=True)
    assert gate.decide(heard(2.5), Draft("pending", "pending", 2.2)) == Plan(speculate=True, commit=True)
    assert DraftGate(0.25, 0.25, use_judge=True).decide(heard(7.75), held) == Plan(speculate=True)
    slow = DraftGate(0.25, 3.0, use_judge=True, patience=2.5)
    assert slow.decide(heard(2.75), held) == Plan(speculate=True)
    assert slow.decide(heard(3.0), held) == Plan(speculate=True, commit=True)


def test_turn_patience_flag():
    from sd_server.model.qwen_turn import PATIENCE, parse_patience, qwen_backend

    assert parse_patience("off") is None and parse_patience("1.75") == 1.75
    assert qwen_backend("http://127.0.0.1:1/v1", "m", "draft", 0.25).policy.patience == PATIENCE == 2.5
    assert qwen_backend("http://127.0.0.1:1/v1", "m", "draft", 0.25, patience=None).policy.patience is None
