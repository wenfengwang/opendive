from PIL import Image

from sd_server.model.backend import Listening, TurnEnd
from sd_server.model.gated_turn import GatedTurnBackend
from sd_server.model.qwen_turn import stop_policy
from sd_server.model.stop_policy import Chain, DoneJudge, Followup, LoopGuard, Never, Plan, Reminder, Scripted, clicks, frame_change
from sd_server.model.turn_policy import SilenceWindow

from test_gated_turn import SILENCE, SPEECH, Respond, text

BLANK = Image.new("RGB", (64, 64), "white")
MARKED = BLANK.copy()
MARKED.paste("black", (10, 10, 40, 40))


def start(answers, stop):
    respond = Respond(answers)
    backend = GatedTurnBackend(respond, SilenceWindow(0.25), stop=stop)
    backend.reset("s")
    backend.prefill(SPEECH, BLANK, 0.25)
    backend.generate()
    backend.prefill(SILENCE, BLANK, 0.5)
    assert text(list(backend.generate())) == "click 10,10\n"
    return backend, respond


def follow(backend, frame, t, result="Command results: cmd_1: succeeded"):
    backend.add_text(result)
    backend.prefill(SILENCE, frame, t)
    return list(backend.generate())


def test_a_stop_ends_the_turn_without_calling_the_model_and_the_next_results_wait_for_speech():
    stop = Scripted([Plan(stop=True, note="done")])
    backend, respond = start([["click 10,10\n"], ["click 20,20\n"]], stop)
    assert follow(backend, MARKED, 0.75) == [TurnEnd()]
    assert len(respond.calls) == 1
    assert follow(backend, MARKED, 1.0) == [Listening()]
    assert [t["note"] for t in backend.trace if t["kind"] == "stop"] == ["done"]
    assert stop.seen[0].request is not None and stop.seen[0].replies == ["click 10,10\n"]


def test_a_followup_the_policy_lets_through_reaches_the_model_with_the_texts_it_chose():
    stop = Scripted([Plan(texts=["Command results: reworded"])])
    backend, respond = start([["click 10,10\n"], ["click 20,20\n"]], stop)
    assert text(follow(backend, MARKED, 0.75)) == "click 20,20\n"
    assert respond.calls[1][1] == ["Command results: reworded"]


def test_waiting_is_bounded():
    backend, respond = start([["click 10,10\n"], ["click 20,20\n"]], Scripted([Plan(wait=True)] * 10))
    outcomes = [follow(backend, MARKED, 0.75 + 0.25 * i, "Command results: x" if i else "Command results: y") for i in range(5)]
    assert [o == [Listening()] for o in outcomes] == [True] * 4 + [False]


def test_a_vetoed_answer_is_not_sent_and_counts_as_none():
    backend, respond = start([["click 10,10\n"], ["click 10,10\n"]], Scripted(vets=["repeat"]))
    events = follow(backend, MARKED, 0.75)
    assert text(events) == "" and events[-1] == TurnEnd()
    assert follow(backend, MARKED, 1.0) == [Listening()]
    assert [t["dropped"] for t in backend.trace if t["kind"] == "vet"] == ["repeat"]


def test_an_answer_that_passes_the_vet_is_sent_whole():
    backend, _ = start([["click 10,10\n"], ["click ", "20,20\n"]], Scripted())
    events = follow(backend, MARKED, 0.75)
    assert text(events) == "click 20,20\n" and len(events) == 2


def test_the_done_judge_waits_for_a_settled_screen_then_decides():
    asked = []
    backend, respond = start([["click 10,10\n"], ["click 20,20\n"]], DoneJudge(lambda audio, frame: asked.append(frame) or True))
    assert follow(backend, MARKED, 0.75) == [Listening()]
    assert not asked
    backend.prefill(SILENCE, MARKED, 1.0)
    assert list(backend.generate()) == [TurnEnd()]
    assert len(asked) == 1 and len(respond.calls) == 1


def test_a_judge_that_says_continue_lets_the_model_answer():
    backend, respond = start([["click 10,10\n"], ["click 20,20\n"]], DoneJudge(lambda audio, frame: False))
    follow(backend, MARKED, 0.75)
    backend.prefill(SILENCE, MARKED, 1.0)
    assert text(list(backend.generate())) == "click 20,20\n"


def test_the_loop_guard_drops_a_repeated_click_and_stops_on_a_still_screen():
    backend, respond = start([["click 10,10\n"], ["click 15,15\n"]], LoopGuard(radius=12, unchanged=2))
    backend.prefill(SILENCE, MARKED, 0.75)
    events = follow(backend, MARKED, 1.0)
    assert text(events) == "" and events[-1] == TurnEnd()

    backend, respond = start([["click 10,10\n"], ["click 500,500\n"]], LoopGuard(radius=12, unchanged=1))
    backend.prefill(SILENCE, BLANK, 0.75)
    assert follow(backend, BLANK, 1.0) == [TurnEnd()]
    assert len(respond.calls) == 1


def test_helpers():
    assert clicks("click 1,2\nmove 3,4\ntype \"x\"\ndouble 5, 6\n") == [("click", 1, 2), ("double", 5, 6)]
    assert frame_change(BLANK, BLANK) == 0.0 and 0.1 < frame_change(BLANK, MARKED) < 0.3
    assert Reminder("Done?").follow(Followup(None, None, None, True, ["Command results: a", "other"], [])).texts == ["Command results: a Done?", "other"]
    assert isinstance(stop_policy("none", "u", "m"), Never)
    assert isinstance(stop_policy("judge+loop", "u", "m"), Chain)
    assert isinstance(stop_policy("loop", "u", "m"), LoopGuard)


def test_confirm_stops_only_when_the_judge_agrees():
    from sd_server.model.stop_policy import Confirm

    for agrees in (True, False):
        backend, respond = start([["click 10,10\n"], ["click 15,15\n"]], Confirm(LoopGuard(radius=12, unchanged=9), lambda audio, frame: agrees))
        backend.prefill(SILENCE, MARKED, 0.75)
        events = follow(backend, MARKED, 1.0)
        assert (text(events) == "") is agrees
        assert [t["dropped"] for t in backend.trace if t["kind"] == "vet"] == (["repeat"] if agrees else [""])


def test_the_repeat_rule_alone_never_stops_on_a_still_screen():
    backend, respond = start([["click 10,10\n"], ["click 500,500\n"]], stop_policy("repeat", "u", "m"))
    backend.prefill(SILENCE, BLANK, 0.75)
    assert text(follow(backend, BLANK, 1.0)) == "click 500,500\n"


def test_retry_allows_a_repeated_click_only_when_the_screen_did_not_change():
    backend, respond = start([["click 10,10\n"], ["click 12,12\n"]], stop_policy("retry", "u", "m"))
    assert text(follow(backend, BLANK, 0.75)) == "click 12,12\n"

    backend, respond = start([["click 10,10\n"], ["click 12,12\n"]], stop_policy("retry", "u", "m"))
    assert text(follow(backend, MARKED, 0.75)) == ""
