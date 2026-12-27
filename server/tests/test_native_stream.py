import numpy as np
import pytest
from PIL import Image
from test_native_format import EXAMPLES, INTERRUPTED, SUCCEEDED, ByteTokenizer, write

from sd_server.native.format import Click, Codec, Reply, Settings, Status, TypeText
from sd_server.native.stream import Engine

SOUND, SCREEN = np.zeros(16_000, np.float32), Image.new("RGB", (1280, 720))


class Script:
    """Stands in for the weights. The token it wants to write next has the highest score. ids is what the model has in its memory."""

    def __init__(self, codec):
        self.codec, self.ids, self.wants = codec, [], iter(())

    def start(self, prefix):
        self.ids = list(prefix)

    def views(self, screen):
        return ((screen,), (screen, screen))

    def read(self, spans):
        return self.feed([token for span in spans for token in span.ids])

    def feed(self, ids):
        self.ids += ids
        scores = np.zeros(300)
        scores[next(self.wants, 0)] = 1
        return scores

    @property
    def length(self):
        return len(self.ids)

    def rewind(self, length):
        del self.ids[length:]


@pytest.fixture
def engine():
    codec = Codec(ByteTokenizer(), Settings(max_output=400, max_speech=100))
    engine = Engine(Script(codec), codec)
    engine.start("Help the user.")
    return engine


def step(engine, wants, **given):
    engine.stream.wants = iter(engine.codec._ids(wants))
    done = engine.step(SOUND, **given)
    assert engine.stream.ids == list(engine.history.ids)
    return done


@pytest.mark.parametrize("title", EXAMPLES)
def test_a_live_session_has_the_tokens_of_training(engine, title):
    sent = []
    for unit, reply in EXAMPLES[title]:
        wants = engine.codec.show(engine.codec.encode_reply(reply))
        done = step(engine, wants, screen=SCREEN if unit.views else None, result=unit.result, send=lambda action: sent.append(action) or True)
        assert (done.reply, done.problem) == (reply, None) and wants.startswith(done.wrote)
    assert engine.history.ids == write(engine.codec, EXAMPLES[title]).ids
    assert sent == [reply.action for _, reply in EXAMPLES[title] if reply.action]


def test_the_model_can_go_on_listening_after_anything(engine):
    assert step(engine, "<think>Not for me.</think><|listen|>").reply == Reply("Not for me.")
    assert step(engine, '<tool_call>{"CLICK":[1,2]}</tool_call><|chunk_eos|>').reply.action == Click((1, 2))
    assert step(engine, "<|listen|>").reply == Reply()
    assert step(engine, "<|speak|>I will<|chunk_eos|>", result=SUCCEEDED).reply == Reply(speech="I will")
    assert step(engine, "<|listen|>").reply == Reply()


@pytest.mark.parametrize("text", ["(a)\n(b)", "f(x)\r\n\t{y}", "第一行\n（第二行）"])
def test_line_breaks_and_parentheses_can_be_written(engine, text):
    reply = Reply(text, TypeText(text), text, True)
    assert step(engine, engine.codec.show(engine.codec.encode_reply(reply))).reply == reply


def test_an_action_leaves_before_the_model_goes_on(engine):
    seen = []
    step(engine, '<tool_call>{"CLICK":[1,2]}</tool_call><|speak|>Sure.<|turn_eos|>', send=lambda action: seen.append(engine.codec.text(engine.stream.ids)) or True)
    assert seen[0].endswith('<tool_call>{"CLICK":[1,2]}')


@pytest.mark.parametrize("wants, kept, problem", [
    ('<think>Click.</think><tool_call>{"CLICK":[1,2]}</tool_call>', "<think>Click.</think><|listen|>", "the action was not sent"),
    ("<think></think><|speak|>Hi.<|chunk_eos|>", "<|speak|>Hi.<|chunk_eos|>", None),
    ("<|speak|>Hi.<tool_call>", "<|speak|>Hi.<|chunk_eos|>", "a token that does not belong there"),
])
def test_what_is_taken_out_also_leaves_the_memory(engine, wants, kept, problem):
    prefix = engine.codec.text(engine.history.ids)
    done = step(engine, wants, send=lambda action: False)
    assert (done.wrote, done.problem) == (wants, problem)
    assert engine.codec.text(engine.stream.ids).removeprefix(prefix).endswith("<|audio|>" + kept + "</unit>")


def test_the_model_writes_what_is_given_and_then_goes_on_by_itself(engine):
    sent, given = [], '<think>Look.</think><tool_call>{"CLICK":[1,'
    done = step(engine, "x" * len(engine.codec._ids(given)) + "2]}</tool_call><|speak|>Sure.<|chunk_eos|>", given=engine.codec._ids(given), send=lambda action: sent.append(action) or True)
    assert done.reply == Reply("Look.", Click((1, 2)), "Sure.") and sent == [Click((1, 2))]


def test_with_the_same_tokens_a_session_has_the_same_history_again(engine):
    wants = ["<think></think><|speak|>Hi.<|chunk_eos|>", '<tool_call>{"CLICK":[1,2]}</tool_call><|chunk_eos|>', "<tool_call>{]</tool_call>", "<|speak|>Hi.<tool_call>", "a"]
    first, history = [step(engine, text) for text in wants], engine.history.ids
    engine.start("Help the user.")
    assert [step(engine, "<|listen|>", given=done.ids) for done in first] == first and engine.history.ids == history


def test_a_long_thought_goes_on_in_the_next_unit(engine):
    engine.codec.settings = Settings(max_output=8)
    assert step(engine, "<think>1234567").reply == Reply("12345")
    assert step(engine, "<think>67</think><|speak|>Hi").reply == Reply("67", speech="Hi")


def test_a_new_session_remembers_nothing(engine):
    step(engine, '<tool_call>{"TYPE":"hello"}</tool_call><|chunk_eos|>')
    step(engine, '<tool_call>{"STATUS":"interrupt"}</tool_call><|chunk_eos|>')
    assert step(engine, "<|listen|>", result=INTERRUPTED).reply == Reply()
    engine.start("Help the user.")
    assert step(engine, '<tool_call>{"STATUS":"finish"}</tool_call><|chunk_eos|>', screen=SCREEN).reply.action == Status("finish")
