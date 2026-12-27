import hashlib
import json
import os
import random
from pathlib import Path

import numpy as np
import pytest
from PIL import Image
from test_native_format import EXAMPLES, SUCCEEDED, ByteTokenizer, write
from test_native_stream import Script

from sd_server.native import stream
from sd_server.native.base import RESAMPLER
from sd_server.native.format import (
    ACTION, ACTION_END, LISTEN, REPLY_END, SPEAK, SPEECH_END, THINK, THINK_END, UNIT, Click, Codec, ContextFull, Drag, History, Press, Reply, Result,
    Scroll, Settings, TypeText, Unit, Writer, action_to_json,
)
from sd_server.native.realtime import SAMPLE_RATE, Engine, Feed, _Session, drop_oldest, is_drawn, load, unread

MODEL = os.environ.get("SD_MINICPM_MODEL")
SOUND, SCREEN = np.zeros(SAMPLE_RATE, np.float32), Image.new("RGB", (4, 2))
SMALL = Settings(max_output=24, max_speech=4)


@pytest.fixture
def codec():
    return Codec(ByteTokenizer(), Settings(max_output=400, max_speech=100))


def run(history, picks):
    """One unit in an engine that goes on from each token it is given."""
    feed = Feed(Writer(history, lambda action: True))
    while not feed.writer.done:
        feed.take(picks[len(feed.picked)])
    return feed


def written(feed):
    """What the engine has in its memory of a unit once the next one starts."""
    kept = feed.fed if feed.stays else []
    return kept + feed.writer.ids[len(kept):]


@pytest.mark.parametrize("title", EXAMPLES)
def test_the_engine_goes_on_from_what_the_model_wrote(codec, title):
    history = History(codec, codec.prefix("Help the user."))
    for unit, reply in EXAMPLES[title]:
        history.observe(unit)
        picks = [token for span in codec.encode_reply(reply) for token in span.ids]
        feed = run(history, picks)
        assert written(feed) == picks == feed.picked + picks[len(feed.picked):]
        assert feed.stays
        history.generated(feed.writer.ids)
    assert history.ids == write(codec, EXAMPLES[title]).ids


@pytest.mark.parametrize("picks, kept, stays", [
    ("<think>Not for me.</think><|listen|>", "<think>Not for me.</think><|listen|>", True),
    ("<think>a\n(b)</think><|listen|>", "<think>a\n(b)</think><|listen|>", True),
    ("<think></think><|speak|>Hi.<|chunk_eos|>", "<|speak|>Hi.<|chunk_eos|>", False),
    ("<tool_call>{]</tool_call>", "<|listen|>", False),
    ("<think>Click.</think><tool_call>{]</tool_call>", "<think>Click.</think><|listen|>", False),
    ("<|speak|>Hi.<|turn_eos|>", "<|speak|>Hi.<|turn_eos|><|chunk_eos|>", True),
    ("<|speak|>Hi.<unit>", "<|speak|>Hi.<|chunk_eos|>", True),
    ("Hi.", "<|listen|>", True),
])
def test_what_the_writer_takes_out_leaves_the_engine_too(codec, picks, kept, stays):
    history = History(codec, codec.prefix("Help the user."))
    history.observe(Unit())
    feed = run(history, codec._ids(picks))
    assert (codec.text(written(feed)), feed.stays) == (kept, stays)
    history.generated(feed.writer.ids)


@pytest.mark.parametrize("picks, problem", [("<think>", "it could only listen"), ("<tool_call>", "it could only listen"), ("<|listen|>", None)])
def test_the_engine_goes_on_from_listening_if_the_model_can_do_nothing_else(codec, picks, problem):
    history = History(codec, codec.prefix("Help the user."))
    history.observe(Unit())
    feed = Feed(Writer(history, None, only_listen=True))
    feed.take(*codec._ids(picks))
    assert (codec.text(feed.fed), codec.text(feed.picked), feed.stays, feed.writer.problem) == ("<|listen|>", picks, True, problem)


def test_the_engine_does_not_work_for_what_the_writer_adds_at_the_limit():
    codec = Codec(ByteTokenizer(), Settings(max_output=8))
    history = History(codec, codec.prefix("Help the user."))
    history.observe(Unit())
    feed = run(history, codec._ids("<think>1234567"))
    assert codec.text(feed.fed) == "<think>12345"
    assert codec.text(written(feed)) == "<think>12345</think><|listen|>"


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
            assert len(feed.fed) < SMALL.max_output
            assert written(feed) == feed.writer.ids
            assert (codec.text(feed.picked), feed.writer.problem) == (done.wrote, done.problem)
        assert history.ids == reference.history.ids


def test_the_rest_of_a_history_starts_at_any_token(codec):
    history = History(codec, codec.prefix("Help the user."))
    history.observe(Unit("sound", (("overview",), ("left", "right"))))
    history.answer(Reply("Look.", Click((1, 2))))
    for count in range(len(history.ids) + 1):
        rest = [*unread(history.spans, count)]
        assert history.ids[:count] + tuple(token for span in rest for token in span.ids) == history.ids
        assert all(span.payload is None or span.ids for span in rest)
    assert [span.payload for span in unread(history.spans, 1) if span.payload] == [("overview", "left", "right"), "sound"]


def test_what_was_read_ahead_is_the_start_of_the_shortened_history():
    codec, dice = Codec(ByteTokenizer(), Settings(max_views=1, context=4000, drop_screens_before=3000)), random.Random(0)
    history, ahead, shortened = History(codec, codec.prefix("Help the user.")), [], 0
    for _ in range(150):
        unit = Unit("sound", (("overview",),) if dice.random() < 0.5 else ())
        if not history.fits(unit):
            history.shorten()
            assert history.ids[:len(ahead)] == tuple(ahead)
            ahead, shortened = [], shortened + 1
        history.observe(unit)
        history.answer(Reply())
        if dice.random() < 0.7:
            ahead += [token for span in unread(history.without_old_screens(), len(ahead)) for token in span.ids]
    assert shortened == 2


def test_dropping_the_oldest_units_keeps_the_prompt(codec):
    prefix = codec.prefix("Help the user.")
    long, short = History(codec, prefix), History(codec, prefix)
    for number in range(5):
        for history in (long, short)[:1 if number < 2 else 2]:
            history.observe(Unit(views=(("overview",), ("left", "right")) if number % 2 else ()))
            history.answer(Reply(speech=f"{number}"))
    drop_oldest(long, 2)
    assert long.spans == short.spans


@pytest.mark.parametrize("action", [
    Click((512, 30)), Click((0, 1000), "right"), Click((7, 8), count=2), Drag((1, 2), (30, 400)), Scroll("y", -300), TypeText("9,5"), Press("ctrl+1"),
])
def test_of_a_point_only_the_first_digits_of_each_number_are_drawn(action):
    text = json.dumps(action_to_json(action), separators=(",", ":"))
    for before in (text[:end] for end in range(len(text))):
        inside, written = before.count("[") > before.count("]"), len(before) - len(before.rstrip("0123456789"))
        assert [is_drawn(before, digits) for digits in (0, 2)] == [not inside, not inside or written < 2]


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
            session.events.put((session.units, {"ids": ids, "picked": ids, "problem": None, "odds": [-0.5] * len(ids)}))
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
    assert first.odds == (-0.5,) * len(codec._ids(first.wrote))
    assert first.wrote == '<think>Look.</think><tool_call>{"CLICK":[1,2]}</tool_call><|speak|>Sure.<|turn_eos|><|chunk_eos|>'
    assert engine.step(SOUND, result=SUCCEEDED).reply == Reply()
    assert [unit["images"] for unit in service.units] == [[{"size": (4, 2), "pixels": bytes(24)}], []]
    assert [unit["result"] for unit in service.units] == [None, {"status": "succeeded", "code": None}]


def test_an_action_that_did_not_leave_is_reported_in_the_next_unit(codec):
    service, engine = play(codec, Reply(action=Click((1, 2))), Reply(), Reply())
    engine.step(SOUND, send=lambda action: False)
    engine.step(SOUND)
    engine.step(SOUND)
    assert [unit["result"] and Result(**unit["result"]) for unit in service.units] == [None, Result("skipped", "not_sent"), None]


def test_the_service_learns_when_the_model_can_only_listen(codec):
    service, engine = play(codec, Reply(), Reply())
    engine.step(SOUND, only_listen=True)
    engine.step(SOUND)
    assert [unit["only_listen"] for unit in service.units] == [True, False]


def test_the_service_gets_the_tokens_that_the_model_has_to_write(codec):
    service, engine = play(codec, Reply("Look."), Reply())
    first = engine.step(SOUND)
    assert codec.text(first.ids) == first.wrote == "<think>Look.</think><|listen|>"
    engine.step(SOUND, given=first.ids)
    assert [unit["given"] for unit in service.units] == [[], [*first.ids]]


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


@pytest.mark.gpu
@pytest.mark.skipif(not MODEL, reason="SD_MINICPM_MODEL is not set")
def test_the_model_runs_with_the_weights_of_the_checkpoint(tmp_path, capfd):
    """This LoRA swaps two tokens in the last layer, so the model starts a thought where the base model would only listen.

    SGLang-Omni can load a decoder or a perception of its own instead of ours. That gives no error, but then the LoRA or the resampler is missing.
    """
    pytest.importorskip("sglang_omni")
    import torch
    from safetensors import safe_open
    from safetensors.torch import save_file
    from transformers import AutoTokenizer

    listen, think = AutoTokenizer.from_pretrained(MODEL, trust_remote_code=True).convert_tokens_to_ids([LISTEN, THINK])
    layer, files = "llm.lm_head.weight", json.loads((Path(MODEL) / "model.safetensors.index.json").read_text())["weight_map"]
    with safe_open(Path(MODEL) / files[layer], "pt") as file:
        weight = file.get_slice(layer)
        down, up = weight[listen:listen + 1].float() - weight[think:think + 1].float(), torch.zeros(weight.get_shape()[0], 1)
    up[think], up[listen] = 1, -1
    adapter = tmp_path / "adapter"
    adapter.mkdir()
    save_file({f"base_model.model.lm_head.lora_{part}.weight": tensor for part, tensor in (("A", down), ("B", up))}, adapter / "adapter_model.safetensors")
    (adapter / "adapter_config.json").write_text(json.dumps({"r": 1, "lora_alpha": 1}))
    parts = [name for name in files if name.startswith("resampler.")]
    with safe_open(Path(MODEL) / files[parts[0]], "pt") as file:
        save_file({name.removeprefix("resampler."): file.get_tensor(name).float() for name in parts}, adapter / RESAMPLER)
    Settings().save(tmp_path)

    engine = load(MODEL, tmp_path)
    assert f"resampler read: {hashlib.sha256((adapter / RESAMPLER).read_bytes()).hexdigest()}" in capfd.readouterr().out
    engine.start()
    assert engine.step(SOUND).wrote.startswith(THINK)
    engine.service.close()
