import pytest

from sd_server.cascade.backend import CascadeBackend, cascade_backend
from sd_server.cascade.executor import Executor
from sd_server.cascade.fake import FakeOpenAI, FakeTranscriber
from sd_server.cascade.judge import ADDRESSEE_PROMPT, AddresseeJudge, TextJudge
from sd_server.cascade.prompt import TEXT_JUDGE_PROMPT
from sd_server.model.turn_policy import DraftGate

from test_cascade_backend import SILENCE, SPEECH, run, steps, text


@pytest.fixture
def service():
    made = []

    def make(meant: str, delay: float = 0.0):
        def chat(body):
            system, said = body["messages"][0]["content"], body["messages"][-1]["content"]
            if system == TEXT_JUDGE_PROMPT:
                return ["complete"]
            if system == ADDRESSEE_PROMPT:
                return [delay, meant]
            return ["click 500,500\n"]

        made.append(FakeOpenAI(chat))
        return made[-1]

    yield make
    for server in made:
        server.close()


def backend_with(server, said: str, rejoin: float | None = None) -> CascadeBackend:
    backend = CascadeBackend(FakeTranscriber(said), Executor(server.url, "m"), DraftGate(0.25, 0.25, use_judge=True, patience=2.5),
                             judge=TextJudge(server.url, "m"), addressee=AddresseeJudge(server.url, "m"), slice_seconds=1.0, rejoin_window=rejoin)
    backend.reset("PROMPT")
    return backend


def test_speech_meant_for_someone_else_lets_nothing_out_and_is_answered_none_in_the_history(service):
    server = service("other")
    backend = backend_with(server, "mike can you click the blue button on your screen")
    out = run(backend, [SPEECH, SILENCE, SILENCE, SILENCE, SILENCE])
    assert text(sum(out, [])) == ""
    assert steps(backend) == [("cancelled: not addressed", "mike can you click the blue button on your screen")]
    assert backend.trace[0]["addressee"] == "other"
    assert backend._history[-1].reply == "" and backend._history[-1].settled


def test_speech_meant_for_the_assistant_runs_as_before(service):
    server = service("assistant")
    backend = backend_with(server, "click the blue button")
    out = run(backend, [SPEECH, SILENCE, SILENCE, SILENCE])
    assert text(sum(out, [])) == "click 500,500\n"
    assert backend.trace[0]["addressee"] == "assistant" and steps(backend)[0][0] == "committed"


def test_the_release_waits_for_a_slow_addressee_answer(service):
    server = service("other", delay=0.3)
    backend = backend_with(server, "mike click it")
    out = run(backend, [SPEECH, SILENCE, SILENCE, SILENCE, SILENCE])
    assert text(sum(out, [])) == "" and backend.trace[0]["addressee"] == "other"


def test_the_factory_wires_the_addressee_judge_only_beside_a_completeness_judge():
    assert cascade_backend("http://x/v1", "m", "http://y/v1", "a").addressee is None
    assert isinstance(cascade_backend("http://x/v1", "m", "http://y/v1", "a", addressee="text").addressee, AddresseeJudge)
    with pytest.raises(ValueError):
        cascade_backend("http://x/v1", "m", "http://y/v1", "a", addressee="text", judge="off")
