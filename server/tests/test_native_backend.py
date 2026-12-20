import asyncio
import sys
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import MagicMock

import numpy as np
import pytest
from PIL import Image

from sd_server import __main__ as cli
from sd_server.app import CONFIG
from sd_server.model.backend import Listening, Text, TurnEnd
from sd_server.native import backend
from sd_server.native.layout import WAIT

from test_fixed_steps import make_engine, sample


class Encoder:
    end = (1,)
    header = (2,)

    def __init__(self, model, processor, config):
        self.readout = (1, 6) if config.layout == "segments" else ()
        self.audio_seen = []
        self.results_seen = []

    def results(self, texts):
        self.results_seen.append(texts)
        return (3,)

    def image(self, frame):
        assert frame.mode == "RGB"
        return (4,), None

    def audio(self, samples):
        self.audio_seen.append(samples.tolist())
        return (5,), None

    def target(self, line):
        return tuple(map(ord, line))

    def embeddings(self, blocks):
        return np.array([[token for b in blocks for token in b.ids]])


class Cache(list):
    def crop(self, length):
        del self[length:]

    def get_seq_length(self):
        return len(self)


class Decoder:
    def __init__(self):
        self.tokens = []

    def __call__(self, *, past_key_values, use_cache, logits_to_keep, return_dict, inputs_embeds=None, input_ids=None):
        assert use_cache and logits_to_keep == 1 and return_dict
        cache = Cache() if past_key_values is None else past_key_values
        if inputs_embeds is not None:
            cache.extend(inputs_embeds[0])
        elif isinstance(input_ids, list):
            cache.extend(input_ids[0])
        else:
            cache.append(input_ids.item())
        value = self.tokens.pop(0) if self.tokens else 1
        logits = MagicMock()
        logits.__getitem__.return_value.argmax.return_value = SimpleNamespace(item=lambda: value, device="fake")
        return SimpleNamespace(past_key_values=cache, logits=logits)


@pytest.fixture
def setup(monkeypatch):
    model = SimpleNamespace(llm=Decoder(), eval=MagicMock())
    tokenizer = SimpleNamespace(decode=lambda ids, **kwargs: "".join(map(chr, ids)).replace("~", "a"))
    monkeypatch.setattr(backend, "load_base", MagicMock(return_value=(model, SimpleNamespace(tokenizer=tokenizer))))
    monkeypatch.setattr(backend, "MiniCPMEncoder", Encoder)
    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(inference_mode=nullcontext, tensor=lambda x, **kw: x,
                                                             cuda=SimpleNamespace(synchronize=lambda: None)))
    return model


def run(policy, line, frame=None, audio=None, interrupt=False):
    policy.model.llm.tokens = [*map(ord, line), 1]
    if policy._stream.readout:
        policy.model.llm.tokens.insert(0, 0)
    policy.prefill(audio, frame, 1.25)
    if interrupt:
        policy.interrupt()
    return list(policy.generate())


def test_caches_only_new_observations_and_reuses_weights_across_sessions(setup):
    policy = backend.NativeBackend()
    policy.reset("")
    frame = Image.new("RGB", (20, 15))
    policy.add_text("first")
    assert run(policy, WAIT, frame, np.array([0.5], np.float32)) == [Listening()]
    assert run(policy, "click 25,10", frame.copy()) == [Text("click 25,10"), TurnEnd()]
    assert run(policy, "say 你好", Image.new("RGB", frame.size, "red")) == [Text("say 你好"), TurnEnd()]
    encoder = policy._stream.encoder
    assert encoder.results_seen == [("first",), (), ()] and encoder.audio_seen == [[0.5], [], []]
    assert [t["vision_encoded"] for t in policy.trace] == [True, False, True]
    assert [t["input_tokens"] for t in policy.trace] == [4, 2, 3]
    assert policy._cache == [2, 3, 4, 5, *map(ord, WAIT), 1, 3, 5, *map(ord, "click 25,10"), 1, 3, 4, 5, *map(ord, "say 你好"), 1]
    policy.interrupt()
    policy.add_text("stale")
    policy.reset("")
    assert policy._cache is policy._next is None and policy.trace == []
    assert run(policy, WAIT, frame) == [Listening()]
    assert policy._stream.encoder is not encoder and policy._stream.encoder.results_seen == [()]
    assert policy.trace[0]["vision_encoded"] and not policy.trace[0]["interrupted"]
    backend.load_base.assert_called_once()
    policy.close()
    assert policy.model is policy._stream is None


@pytest.mark.parametrize("bad", ["click 20,40\nfinish", "click Submit", "<wait><|tts_eos|>", "", "type " + "1" * 45])
def test_never_dispatches_invalid_or_unterminated_output(setup, bad):
    policy = backend.NativeBackend()
    policy.reset("")
    assert run(policy, bad) == [Listening()]
    record = policy.trace[-1]
    assert record["invalid"] and record["raw"] == bad[:48] and record["terminated"] == (len(bad) < 48)
    assert policy._cache == [2, 3, 5, *map(ord, WAIT), 1]
    assert run(policy, "finish", interrupt=True) == []
    assert policy.trace[-1]["interrupted"]
    assert run(policy, "finish") == [Text("finish"), TurnEnd()]


@pytest.mark.parametrize("layout", ["turns", "segments"])
def test_offline_replay_cannot_withdraw_or_commit_a_live_control(setup, layout):
    policy = backend.NativeBackend(layout=layout)
    policy.reset("")
    assert run(policy, "press tab") == [Text("press tab"), TurnEnd()]
    assert run(policy, "<cancel>") == [Listening()]
    assert policy.trace[-1]["invalid"] and policy.trace[-1]["line"] == WAIT
    assert run(policy, "finish") == [Text("finish"), TurnEnd()]
    assert "<cancel>" not in "".join(map(chr, policy._cache))


@pytest.mark.parametrize("bad", ["say hello<|tts_eos|>", "type text<|turn_eos|>"])
def test_rejected_text_never_emits_or_leaves_its_tokens_in_the_next_step(setup, bad):
    policy = backend.NativeBackend()
    policy.reset("")
    encoder = policy._stream.encoder
    target = encoder.target

    def checked(line):
        if line == bad:
            raise ValueError("reserved token")
        return target(line)

    encoder.target = checked
    assert run(policy, bad) == [Listening()]
    assert policy.trace[-1]["raw"] == bad and policy.trace[-1]["invalid"]
    assert run(policy, "press tab") == [Text("press tab"), TurnEnd()]
    assert policy._cache == [2, 3, 5, *map(ord, WAIT), 1, 3, 5, *map(ord, "press tab"), 1]


def test_noncanonical_tokenization_rebuilds_canonical_history(setup):
    policy = backend.NativeBackend()
    policy.reset("")
    assert run(policy, "s~y hello") == [Text("say hello"), TurnEnd()]
    run(policy, WAIT)
    assert policy.trace[-1]["reset"] and ord("~") not in policy._cache
    assert policy._cache == [2, 3, 5, *map(ord, "say hello"), 1, 3, 5, *map(ord, WAIT), 1]


def test_rebuild_reuses_visual_projection_without_reencoding_the_image(setup):
    policy = backend.NativeBackend()
    policy.config = backend.LayoutConfig(context=23, max_output=10)
    policy.reset("")
    frame = Image.new("RGB", (20, 15))
    for i in range(3):
        run(policy, WAIT, frame)
    assert [t["reset"] for t in policy.trace] == [True, False, True]
    assert [t["vision_encoded"] for t in policy.trace] == [True, False, False]
    assert [t["vision_tokens"] for t in policy.trace] == [1, 0, 1]
    assert policy._cache == [2, 3, 4, 5, *map(ord, WAIT), 1]


def test_segmented_replay_keeps_only_observations_and_actions_across_late_results_and_resets(setup):
    policy = backend.NativeBackend(layout="segments")
    frame = Image.new("RGB", (20, 15))
    for _ in range(2):
        policy.reset("")
        assert not policy.trace and policy._cache is policy._next is None
        assert run(policy, WAIT, frame) == [Listening()]
        assert policy._cache == [2, 3, 4, 5]
        assert run(policy, "finish", frame, np.array([0.5], np.float32)) == [Text("finish"), TurnEnd()]
        action = [2, 3, 4, 5, 5, 1, 6, *map(ord, "finish"), 1]
        assert policy._cache == action
        assert run(policy, WAIT, frame) == [Listening()]
        assert policy._cache == [*action, 3, 5]
        policy.add_text("late")
        assert run(policy, WAIT, frame, np.empty(0, np.float32)) == [Listening()]
        assert policy._cache == [*action, 3, 5, 1, 3, 5]
        assert policy._stream.encoder.results_seen == [(), (), ("late",)]
        assert policy._stream.encoder.audio_seen == [[], [0.5], [], []]
        assert [r["input_tokens"] for r in policy.trace] == [4, 1, 2, 3]
        assert [r["observed_tokens"] for r in policy.trace] == [4, 5, 16, 19]
        assert [r["cache_tokens"] for r in policy.trace] == [4, 14, 16, 19]
        assert [r["vision_encoded"] for r in policy.trace] == [True, False, False, False]
        assert all(not r["invalid"] and not r["interrupted"] for r in policy.trace)
        policy.interrupt()
        policy.add_text("stale")
    backend.load_base.assert_called_once()


def test_segmented_mid_token_interrupt_preserves_late_result_for_next_observation(setup, monkeypatch):
    policy = backend.NativeBackend(layout="segments")
    policy.reset("")
    audio = policy._stream.encoder.audio
    forward = policy._forward

    def observe(samples):
        policy.add_text("late")
        return audio(samples)

    def stop_on_first_token(**inputs):
        token = forward(**inputs)
        if policy._cache[-1] == ord("f"):
            policy.interrupt()
        return token

    with monkeypatch.context() as patch:
        patch.setattr(policy._stream.encoder, "audio", observe)
        patch.setattr(policy, "_forward", stop_on_first_token)
        assert run(policy, "finish") == []
    record = policy.trace[-1]
    assert record["interrupted"] and not record["terminated"] and not record["invalid"]
    assert record["raw"] == "f" and record["output_tokens"] == 1
    assert policy._cache == [2, 3, 5]
    assert run(policy, WAIT) == [Listening()]
    assert policy._stream.encoder.results_seen == [(), ("late",)]
    assert policy._cache == [2, 3, 5, 1, 3, 5]


def test_segmented_rebuild_replays_observations_without_rerunning_vision(setup):
    policy = backend.NativeBackend(layout="segments")
    policy.config = backend.LayoutConfig(layout="segments", context=24, max_output=10)
    policy.reset("")
    frame = Image.new("RGB", (20, 15))
    for line in ("finish", WAIT, WAIT):
        run(policy, line, frame)
    assert [r["reset"] for r in policy.trace] == [True, True, False]
    assert [r["vision_encoded"] for r in policy.trace] == [True, False, False]
    assert [r["vision_tokens"] for r in policy.trace] == [1, 1, 0]
    assert policy._cache == [2, 3, 4, 5, 5]
    assert len(policy._cache) == policy._stream.used == policy.trace[-1]["cache_tokens"]


@pytest.mark.parametrize("line", ["", "click Submit", "click 5,6\nfinish", "say " + "a" * 44, "say ~", "<wait><|tts_eos|>"])
def test_segmented_rejects_invalid_control_and_unterminated_outputs_without_committing_wait(setup, line):
    policy = backend.NativeBackend(layout="segments")
    policy.reset("")
    policy._stream.encoder.control_ids = {1, ord("~")}
    decode = MagicMock(side_effect=policy.processor.tokenizer.decode)
    policy.processor.tokenizer.decode = decode
    assert run(policy, line) == [Listening()]
    record = policy.trace[-1]
    assert record["invalid"] and not record["interrupted"] and record["line"] == WAIT
    assert record["terminated"] == (len(line) < 48) and record["raw"] == line.replace("~", "a")
    assert not decode.call_args.kwargs["skip_special_tokens"] and not decode.call_args.kwargs["clean_up_tokenization_spaces"]
    assert policy._cache == [2, 3, 5]
    assert run(policy, WAIT) == [Listening()]
    assert policy._cache == [2, 3, 5, 5]


def test_segmented_noncanonical_action_rewrites_only_answer_before_next_step(setup):
    policy = backend.NativeBackend(layout="segments")
    policy.reset("")
    policy.processor.tokenizer.decode = lambda ids, **kw: "".join(map(chr, ids)).replace("#", "say")
    assert run(policy, "# hi") == [Text("say hi"), TurnEnd()]
    expected = [2, 3, 5, 1, 6, *map(ord, "say hi"), 1]
    assert policy._cache == expected
    record = policy.trace[-1]
    assert record["raw"] == record["line"] == "say hi" and record["output_tokens"] == 5
    assert record["cache_tokens"] == policy._stream.used == len(expected)
    assert run(policy, WAIT) == [Listening()]
    assert not policy.trace[-1]["reset"] and policy._cache == [*expected, 3, 5]


@pytest.mark.parametrize("layout", ["turns", "segments"])
async def test_interrupt_before_worker_prefill_cannot_commit_an_unsent_action(setup, layout, monkeypatch):
    policy = backend.NativeBackend(layout=layout)
    policy.reset("")
    engine = make_engine()
    engine.backend = policy
    steps = asyncio.Queue()
    sample(engine, steps, 1, [])
    step = steps.get_nowait()
    policy.model.llm.tokens = ([0] if policy._stream.readout else []) + [*map(ord, "press enter"), 1]

    async def after_interrupt(work):
        await engine.interrupt()
        work()

    loop = asyncio.get_running_loop()
    monkeypatch.setattr(loop, "run_in_executor", lambda pool, work: asyncio.create_task(after_interrupt(work)))
    async with asyncio.timeout(2):
        await engine._unit(0, step.end, 0, snapshot=step)
    assert not engine.timings[0].ready_ids
    assert run(policy, "press tab") == [Text("press tab"), TurnEnd()]
    history = "".join(map(chr, policy._cache))
    assert "press tab" in history
    assert "press enter" not in history


@pytest.mark.parametrize("layout", ["turns", "segments"])
@pytest.mark.parametrize("when", ["before", "during", "after"])
def test_interrupt_at_commit_boundary_keeps_trace_cache_and_dispatch_consistent(setup, layout, when, monkeypatch):
    policy = backend.NativeBackend(layout=layout)
    policy.reset("")
    decode = policy.processor.tokenizer.decode
    finish = policy._stream.finish

    def decoding(*args, **kwargs):
        policy.interrupt()
        return decode(*args, **kwargs)

    def committing(*args, **kwargs):
        result = finish(*args, **kwargs)
        policy.interrupt()
        return result

    with monkeypatch.context() as patch:
        if when == "during":
            patch.setattr(policy.processor.tokenizer, "decode", decoding)
        if when == "after":
            patch.setattr(policy._stream, "finish", committing)
        events = run(policy, "finish", interrupt=when == "before")
    committed = when == "after"
    record = policy.trace[-1]
    assert events == ([Text("finish"), TurnEnd()] if committed else [])
    assert record["interrupted"] != committed and not record["invalid"]
    assert record["raw"] == ("" if when == "before" else "finish")
    assert record["line"] == ("finish" if committed else WAIT)
    suffix = [*policy._stream.readout, *map(ord, "finish"), 1] if committed else []
    if not committed and layout == "turns":
        suffix = [*map(ord, WAIT), 1]
    assert policy._cache == [2, 3, 5, *suffix]
    assert record["cache_tokens"] == policy._stream.used == len(policy._cache)
    assert run(policy, "press tab") == [Text("press tab"), TurnEnd()]


@pytest.mark.parametrize("layout, other", [("turns", "segments"), ("segments", "turns")])
def test_export_loads_only_matching_layout_and_merges_once(setup, tmp_path, monkeypatch, layout, other):
    peft = MagicMock()
    monkeypatch.setitem(sys.modules, "peft", peft)
    backend.LayoutConfig(history_seconds=1, layout=layout).save(tmp_path)
    (tmp_path / "adapter").mkdir()
    (tmp_path / "adapter" / "adapter_model.safetensors").touch()
    with pytest.raises(ValueError):
        backend.NativeBackend(checkpoint=tmp_path, layout=layout, step_seconds=0.1)
    with pytest.raises(ValueError, match="checkpoint layout"):
        backend.NativeBackend(checkpoint=tmp_path, layout=other)
    with pytest.raises(ValueError, match="unknown native layout"):
        backend.NativeBackend(layout="auto")
    backend.load_base.assert_not_called()
    llm = setup.llm
    policy = backend.NativeBackend(checkpoint=tmp_path, layout=layout)
    assert policy.config.history_seconds == 1 and policy.config.layout == layout
    peft.PeftModel.from_pretrained.assert_called_once_with(llm, str(tmp_path / "adapter"))
    assert policy.model.llm is peft.PeftModel.from_pretrained.return_value.merge_and_unload.return_value


@pytest.mark.parametrize("options, layout", [([], "turns"), (["--native-layout", "segments"], "segments")])
def test_cli_uses_the_same_fixed_clock_as_evaluation(setup, monkeypatch, tmp_path, options, layout):
    made = {}
    monkeypatch.setattr(cli.web, "run_app", lambda app, **kwargs: made.update(app[CONFIG]))
    monkeypatch.setattr(sys, "argv", ["sd_server", "--backend", "native", "--model", str(tmp_path), "--untrained", *options])
    cli.main()
    backend.load_base.assert_called_once_with(str(tmp_path))
    assert made["backend"]().config.layout == layout
    engine = made["engine"]
    assert engine == made["backend"]().engine_config()
    assert engine.fixed_steps and engine.unit_seconds == 0.2 and engine.result_frame_wait == engine.result_batch_wait == 0
    assert made["max_sessions"] == 1 and not made["grounder"] and not made["system_prompt"]


def test_cli_rejects_invalid_native_options(setup, monkeypatch, tmp_path):
    monkeypatch.setattr(cli.web, "run_app", lambda *args, **kwargs: pytest.fail("unexpected server start"))
    for option in ("--max-sessions 2", "--track-lead 0", "--grounder-url test", "--result-frame-wait 0.1",
                   "--audio-rate 8000", "--native-layout auto"):
        monkeypatch.setattr(sys, "argv", ["sd_server", "--backend", "native", "--model", str(tmp_path), "--untrained", *option.split()])
        with pytest.raises(SystemExit):
            cli.main()
    backend.load_base.assert_not_called()
