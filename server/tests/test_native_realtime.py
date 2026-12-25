import random

import numpy as np
import pytest
from PIL import Image
from test_native_format import EXAMPLES, SUCCEEDED, ByteTokenizer, write
from test_native_stream import Script

from sd_server.native import stream
from sd_server.native.format import (
    ACTION, ACTION_END, LISTEN, REPLY_END, SPEAK, SPEECH_END, THINK, THINK_END, UNIT, Click, Codec, ContextFull, History, Reply, Result, Settings, Unit,
    Writer, action_to_json,
)
from sd_server.native.realtime import SAMPLE_RATE, STOPS, Engine, Feed, _Session, drop_oldest

SOUND, SCREEN = np.zeros(SAMPLE_RATE, np.float32), Image.new("RGB", (4, 2))
SMALL = Settings(max_think=5, max_action=30, max_speech=4)


@pytest.fixture
def codec():
    return Codec(ByteTokenizer(), Settings(max_think=200, max_action=200, max_speech=100))


def run(history, picks):
    """One unit in an engine that goes on from each token it is given until it meets one of STOPS."""
    feed, stops = Feed(Writer(history, lambda action: True)), {history.codec._ids(token)[0] for token in STOPS}
    while feed.take(picks[len(feed.picked)]) not in stops:
        pass
    return feed


def written(feed):
    """What the engine has in its memory once the next unit starts."""
    drop, more = feed.left()
    return ([] if drop else feed.fed) + more


@pytest.mark.parametrize("title", EXAMPLES)
def test_the_engine_goes_on_from_what_the_model_wrote(codec, title):
    history = History(codec, codec.prefix("Help the user."))
    for unit, reply in EXAMPLES[title]:
        history.observe(unit)
        picks = [token for span in codec.encode_reply(reply) for token in span.ids]
        feed = run(history, picks)
        assert written(feed) == picks == feed.picked + picks[len(feed.picked):]
        assert not feed.left()[0]
        history.generated(feed.writer.ids)
    assert history.ids == write(codec, EXAMPLES[title]).ids


@pytest.mark.parametrize("picks, kept, dropped", [
    ("<think>Not for me.</think><|listen|>", "<think>Not for me.</think><|listen|>", False),
    ("<think>a\n(b)</think><|listen|>", "<think>a\n(b)</think><|listen|>", False),
    ("<think></think><|speak|>Hi.<|chunk_eos|>", "<|speak|>Hi.<|chunk_eos|>", True),
    ("<tool_call>{]</tool_call>", "<|listen|>", True),
    ("<think>Click.</think><tool_call>{]</tool_call>", "<think>Click.</think><|listen|>", True),
    ("<|speak|>Hi.<|turn_eos|>", "<|speak|>Hi.<|turn_eos|><|chunk_eos|>", False),
    ("<|speak|>Hi.<unit>", "<|speak|>Hi.<|chunk_eos|>", False),
    ("Hi.", "<|listen|>", False),
])
def test_what_the_writer_takes_out_leaves_the_engine_too(codec, picks, kept, dropped):
    history = History(codec, codec.prefix("Help the user."))
    history.observe(Unit())
    feed = run(history, codec._ids(picks))
    assert (codec.text(written(feed)), feed.left()[0]) == (kept, dropped)
    history.generated(feed.writer.ids)


def test_a_thought_is_closed_at_its_limit_and_the_model_goes_on():
    codec = Codec(ByteTokenizer(), SMALL)
    history = History(codec, codec.prefix("Help the user."))
    history.observe(Unit())
    feed = run(history, codec._ids("<think>12345<|speak|>Hi.<|chunk_eos|>"))
    assert codec.text(written(feed)) == "<think>12345</think><|speak|>Hi.<|chunk_eos|>"


def test_any_choices_end_within_the_limit_and_make_the_same_history_as_in_the_reference():
    codec, dice = Codec(ByteTokenizer(), SMALL), random.Random(0)
    controls = [codec._ids(token)[0] for token in (THINK, THINK_END, ACTION, ACTION_END, SPEAK, SPEECH_END, REPLY_END, LISTEN, UNIT)]
    click = codec._ids('{"CLICK":[1,2]}')
    reference = stream.Engine(Script(codec), codec)
    for _ in range(30):
        reference.start("Help the user.")
        history = History(codec, codec.prefix("Help the user."))
        for _ in range(100):
            picks = [token for _ in range(50) for token in dice.choice([[dice.choice(controls)], [dice.randrange(97, 123)], click])]
            reference.stream.wants = iter(picks)
            done = reference.step(SOUND)
            history.observe(Unit())
            feed = run(history, picks)
            history.generated(feed.writer.ids)
            assert len(feed.fed) <= SMALL.max_output
            assert written(feed) == feed.writer.ids
            assert (codec.text(feed.picked), feed.writer.problem) == (done.wrote, done.problem)
        assert history.ids == reference.history.ids


def test_dropping_the_oldest_units_keeps_the_prompt(codec):
    prefix = codec.prefix("Help the user.")
    long, short = History(codec, prefix), History(codec, prefix)
    for number in range(5):
        for history in (long, short)[:1 if number < 2 else 2]:
            history.observe(Unit(views=("overview", "tile") if number % 2 else ()))
            history.answer(Reply(speech=f"{number}"))
    drop_oldest(long, 2)
    assert long.spans == short.spans


class FakeService:
    """Answers each unit with prepared messages, as SGLang-Omni delivers them."""

    def __init__(self, codec, answers):
        self.codec, self.answers, self.units = codec, iter(answers), []

    def open(self, prompt, sampling):
        return _Session(identity=None)

    def append(self, session, unit):
        self.units.append(unit)
        reply = next(self.answers)
        if reply is None:
            session.events.put((session.units, None))
        elif isinstance(reply, Exception):
            session.events.put(reply)
        else:
            if reply.action:
                session.events.put((session.units, {"action": action_to_json(reply.action)}))
            ids = [token for span in self.codec.encode_reply(reply) for token in span.ids]
            session.events.put((session.units, {"ids": ids, "picked": ids, "problem": None}))
            session.events.put((session.units, None))
        session.units += 1


def play(codec, *answers):
    service = FakeService(codec, answers)
    engine = Engine(service)
    engine.start("Help the user.")
    return service, engine


def test_a_step_has_the_reply_and_the_action_leaves_before_it_ends(codec):
    replies, sent = [Reply("Look.", Click((1, 2)), "Sure.", True), Reply()], []
    service, engine = play(codec, *replies)
    first = engine.step(SOUND, SCREEN, send=lambda action: sent.append(action) or True)
    assert (first.reply, first.problem, sent) == (replies[0], None, [Click((1, 2))])
    assert first.wrote == '<think>Look.</think><tool_call>{"CLICK":[1,2]}</tool_call><|speak|>Sure.<|turn_eos|><|chunk_eos|>'
    assert engine.step(SOUND, result=SUCCEEDED).reply == Reply()
    assert [unit["screen"] for unit in service.units] == [True, False]
    assert service.units[0]["images"] == [{"size": (4, 2), "pixels": bytes(24)}]
    assert [unit["result"] for unit in service.units] == [None, {"status": "succeeded", "code": None}]


def test_an_action_that_did_not_leave_is_reported_in_the_next_unit(codec):
    service, engine = play(codec, Reply(action=Click((1, 2))), Reply(), Reply())
    engine.step(SOUND, send=lambda action: False)
    engine.step(SOUND)
    engine.step(SOUND)
    assert [unit["result"] and Result(**unit["result"]) for unit in service.units] == [None, Result("skipped", "not_sent"), None]


def test_sound_keeps_its_samples(codec):
    service, engine = play(codec, Reply())
    samples = np.random.default_rng(0).integers(-32768, 32768, SAMPLE_RATE, dtype=np.int16)
    engine.step(samples.astype(np.float32) / 32768)
    assert service.units[0]["pcm"] == samples.astype("<i2").tobytes()


def test_a_full_context_and_a_failure_reach_the_caller(codec):
    _, engine = play(codec, Reply(), None, ConnectionError("gone"))
    engine.step(SOUND)
    with pytest.raises(ContextFull):
        engine.step(SOUND)
    with pytest.raises(RuntimeError, match="the session has failed"):
        engine.step(SOUND)
