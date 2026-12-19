import json
from types import SimpleNamespace as Obj

import numpy as np
import pytest
from PIL import Image

from sd_server.native.layout import RATE, WAIT, Block, Step, Stream, check_target, training_windows
from sd_server.native.minicpm_encoder import END, LayoutConfig, MiniCPMEncoder


class Tokenizer:
    audio_start = "<a>"
    audio_end = "</a>"
    all_special_ids = [1, 151644]
    additional_special_tokens_ids = [151704]
    added_tokens_decoder = {
        1: Obj(content=END, special=True),
        151644: Obj(content='<|im_start|>', special=True),
        151652: Obj(content='<|vision_start|>', special=True),
        151717: Obj(content='<|turn_eos|>', special=True),
        151704: Obj(content='<|tts_eos|>', special=True),
        151657: Obj(content='<tool_call>', special=False),
        151667: Obj(content='<think>', special=False),
        151663: Obj(content='<|repo_name|>', special=False),
        152000: Obj(content='OpenDive', special=False),
    }

    def encode(self, text, *, add_special_tokens):
        assert not add_special_tokens
        for idx, token in self.added_tokens_decoder.items():
            text = text.replace(token.content, chr(idx))
        return list(map(ord, text))


class Vectors(np.ndarray):
    def detach(self):
        return self


def encoder(history=1., layout='turns'):
    apm = Obj(conv1=Obj(stride=(1,), weight=Obj(device="cpu")), conv2=Obj(stride=(2,)),
              embed_positions=Obj(weight=Obj(shape=(1500,))))
    model = Obj(apm=apm, llm=Obj(config=Obj(eos_token_id=1, max_position_embeddings=8192)),
                config=Obj(audio_pool_step=5))
    processor = Obj(tokenizer=Tokenizer(), audio_processor=Obj(hop_length=160))
    enc = MiniCPMEncoder(model, processor, LayoutConfig(history_seconds=history, layout=layout))
    enc.waves = []

    def project(wave):
        enc.waves.append(wave)
        return wave.reshape(-1, 1600).view(Vectors)

    enc._project = project
    return enc


@pytest.mark.parametrize('history', [0., 1.])
def test_jitter_audio_only_projects_each_new_sample_once(history):
    enc = encoder(history)
    sent = np.empty(0, dtype=np.float32)
    for n in [0, 3200, 3200, 3200, 3200, 3200, 3200, 1, 800, 0, 3199, 1601, 4000, 500001]:
        samples = np.arange(len(sent) + 1, len(sent) + n + 1, dtype=np.float32)
        enc.waves.clear()
        ids, spans = enc.audio(samples)
        assert ids[-len(enc._reply):] == enc._reply
        assert sum(len(v) for _, v in spans) == (n + 1599) // 1600
        used = 0
        for wave, (start, projection) in zip(enc.waves, spans, strict=True):
            assert len(wave) <= 30 * RATE
            assert ids[start:start + len(projection)] == (0,) * len(projection)
            past = wave[:-projection.size]
            size = round(history * RATE)
            np.testing.assert_array_equal(past[past != 0], sent[-size:] if size else [])
            emitted = projection.ravel()
            valid = min(n - used, len(emitted))
            np.testing.assert_array_equal(emitted[:valid], samples[used:used + valid])
            assert not np.any(emitted[valid:])
            used += valid
            sent = np.concatenate((sent, emitted[:valid]))
        assert used == n


def test_segmented_audio_removes_only_the_temporary_readout_and_preserves_projections():
    original = encoder()
    segmented = encoder(layout='segments')
    assert not original.readout and segmented.readout
    for n in (0, 1, 3200, 6700, 0):
        wave = np.arange(n, dtype=np.float32)
        full, vectors = original.audio(wave)
        persistent, spans = segmented.audio(wave)
        assert persistent + segmented.readout == full
        assert persistent[-len(segmented._reply):] == segmented._ids(segmented.tokenizer.audio_end)
        for (i, a), (j, b) in zip(vectors, spans, strict=True):
            assert i == j
            np.testing.assert_array_equal(a, b)


def test_history_survives_decoder_rebuild_but_not_another_session():
    for first in (1, 101):
        enc = encoder()
        stream = Stream(enc, len(enc.header) + 59, 10)
        for i in range(10):
            pref = stream.observe(Step(np.full(3200, first + i, np.float32)))
            assert pref.reset
            assert len(enc.waves) == i + 1
            assert enc.waves[-1][::3200].tolist() == list(range(first + max(0, i - 5), first + i + 1))
            assert len(pref.blocks[-1].payload[0][1]) == 2
            assert stream.finish(WAIT).ids[-1:] == enc.end


def image_slices(enc, slices):
    enc.processor.process_image = lambda frame, max_slice_nums: Obj(to=lambda device: frame)
    enc.processor.image_processor = Obj(unk_token="?", image_feature_size=2,
        get_slice_image_placeholder=lambda *a, **kw: "<i>??</i><s>??</s>")
    enc.model.get_vision_embedding = lambda batch: [slices]
    return Image.new("RGB", (8, 8))


def test_dynamic_image_spans_and_protected_role_boundary():
    enc = encoder()
    frame = image_slices(enc, [np.arange(k).view(Vectors) for k in (2, 3)])
    ids, spans = enc.image(frame)
    assert "".join(map(chr, ids)) == "<i>\0\0</i><s>\0\0\0</s>"
    assert [(start, len(vec)) for start, vec in spans] == [(3, 2), (12, 3)]
    assert enc.end[0] not in enc.results((f"error: {END}",))
    with pytest.raises(ValueError, match="control token"):
        enc.target(f"type {END}")


@pytest.mark.parametrize('marker', [END, '<|tts_eos|>', '<|im_start|>', '<|turn_eos|>',
                                    '<|vision_start|>', '<think>', '<tool_call>', '<|repo_name|>'])
def test_rejects_controls_in_labels_and_both_directions_of_noncanonical_generation(marker):
    enc = encoder()
    step = Step(np.empty(0, np.float32))
    stream = Stream(enc, 2048, 48)
    stream.observe(step)
    for prefix in ('say hello', 'type 你好'):
        line = prefix + marker
        with pytest.raises(ValueError, match='control token'):
            list(training_windows([(step, line)], enc, 2048, 48))
        with pytest.raises(ValueError, match='control token'):
            check_target(line, enc)
        with pytest.raises(ValueError, match='control token'):
            stream.finish(line, generated_ids=tuple(map(ord, line)) + enc.end)
        with pytest.raises(ValueError, match='control token'):
            stream.finish(prefix, generated_ids=enc._ids(line) + enc.end)
    fallback = stream.finish(WAIT)
    next_prefix = stream.observe(step)
    assert not next_prefix.reset
    assert [b for b in next_prefix.blocks if b.kind == 'target'] == [fallback]
    assert fallback.ids == enc.target(WAIT) + enc.end


def test_only_one_final_terminator_and_ordinary_added_words_are_allowed():
    enc = encoder()
    assert 152000 in enc.target('say OpenDive')
    for line in (WAIT, 'type 你好 OpenDive', 'say Hello, 世界', 'click 123,234', 'type <div>'):
        body = enc._ids(line)
        assert check_target(line, enc, generated_ids=body + enc.end) == body
        for malformed in (body, enc.end, body + enc.end + enc.end, body + enc.end + (42,)):
            with pytest.raises(ValueError):
                check_target(line, enc, generated_ids=malformed)
    stream = Stream(enc, 2048, 48)
    step = Step(np.empty(0, np.float32))
    stream.observe(step)
    answer = stream.finish('say OpenDive', generated_ids=tuple(map(ord, 'say OpenDive')) + enc.end)
    rebuilt = stream.observe(step)
    assert rebuilt.reset and answer in rebuilt.delta and 152000 in answer.ids


def test_media_embeddings_replace_only_spans_and_keep_text_gradients():
    torch = pytest.importorskip('torch')
    enc = encoder()
    lookup = torch.nn.Embedding.from_pretrained(torch.arange(20.).reshape(10, 2))
    enc.model.llm.get_input_embeddings = lambda: lookup
    outputs = []
    lookup.register_forward_hook(lambda module, args, out: outputs.append(out.requires_grad_()))
    table = lookup.weight
    blocks = (Block('header', (0, 1)),
              Block('image', (2, 0, 0, 3, 0), ((1, table[6:8]), (4, table[8:9]))),
              Block('audio', (0, 4), ((0, table[9:]),)), Block('target', (5,)))
    mixed = enc.embeddings(blocks)
    assert torch.equal(mixed[0], table[[0, 1, 2, 6, 7, 3, 8, 9, 4, 5]])
    mixed.sum().backward()
    mask = torch.tensor([1., 1., 1., 0., 0., 1., 0., 0., 1., 1.])
    assert torch.equal(outputs[-1].grad, mask[:, None].expand(-1, 2))
    assert table.grad is None
    for mode in (torch.no_grad, torch.inference_mode):
        with mode():
            inferred = enc.embeddings(blocks)
            assert torch.equal(inferred, mixed)
            assert inferred.data_ptr() == outputs[-1].data_ptr()
    text = enc.embeddings(blocks[:1])
    assert text.data_ptr() == outputs[-1].data_ptr()
    assert enc.embeddings(()).shape == (1, 0, 2)


@pytest.mark.parametrize('layout', ['turns', 'segments'])
def test_checkpointed_qwen_media_loss_updates_only_lora(layout, monkeypatch):
    torch = pytest.importorskip('torch')
    transformers = pytest.importorskip('transformers', minversion='4.51.0')
    pytest.importorskip('peft')
    from native_train.train import loss_for_window, prepare

    monkeypatch.setattr(Tokenizer, 'added_tokens_decoder', {1: Tokenizer.added_tokens_decoder[1]})
    enc = encoder(layout=layout)
    model = torch.nn.Module()
    config = transformers.Qwen3Config(vocab_size=128, hidden_size=16, intermediate_size=32,
        num_hidden_layers=1, num_attention_heads=2, num_key_value_heads=1, head_dim=8, eos_token_id=1)
    with torch.random.fork_rng(devices=[]):
        torch.manual_seed(0)
        model.llm = transformers.Qwen3ForCausalLM(config)
        adapters = prepare(model, rank=2)
    enc.model.llm = model.llm
    assert model.llm.is_gradient_checkpointing
    audio = torch.ones(2, 16, requires_grad=True)
    image = torch.full((5, 16), -1., requires_grad=True)
    enc._project = lambda wave: audio
    frame = image_slices(enc, image.split([2, 3]))
    steps = [(Step(np.zeros(3200, np.float32), frame), WAIT), (Step(np.empty(0, np.float32)), 'finish')]
    window, = training_windows(steps, enc, 1024, 48, layout=layout)
    assert bool(window.wait_spans) == (layout == 'segments')
    params = {n: p for n, p in adapters.named_parameters() if p.requires_grad}
    assert params and all('lora_' in n for n in params)
    before = {n: p.detach().clone() for n, p in adapters.named_parameters()}
    optimizer = torch.optim.AdamW(params.values(), lr=1e-4, weight_decay=0.)
    model.llm.eval()
    with torch.no_grad():
        expected, count = loss_for_window(model.llm, enc, window, None)
    model.llm.train()
    loss, tokens = loss_for_window(model.llm, enc, window, None)
    assert tokens == count > 0
    torch.testing.assert_close(loss, expected)
    loss.backward()
    assert image.grad is None and audio.grad is None
    assert all(p.grad is not None and torch.isfinite(p.grad).all() for p in params.values())
    optimizer.step()
    assert any(not torch.equal(p, before[n]) for n, p in params.items())
    for n, p in adapters.named_parameters():
        if n not in params:
            assert p.grad is None and torch.equal(p, before[n])


@pytest.mark.parametrize('attention,sliding,changed', [
    ('sdpa', None, False), ('eager', None, True), ('sdpa', 32, False),
])
def test_branch_trace_localizes_media_and_causal_mask_differences(tmp_path, monkeypatch, attention, sliding, changed):
    torch = pytest.importorskip('torch')
    transformers = pytest.importorskip('transformers', minversion='4.51.0')
    if transformers.__version__ != '4.51.0':
        pytest.skip('the decoder hooks and sliding mask control target Transformers 4.51.0')
    from native_train import branch_trace, branches

    monkeypatch.setattr(Tokenizer, 'added_tokens_decoder', {1: Tokenizer.added_tokens_decoder[1]})
    config = transformers.Qwen3Config(vocab_size=128, hidden_size=16, intermediate_size=32,
        num_hidden_layers=2, num_attention_heads=2, num_key_value_heads=1, head_dim=8, eos_token_id=1,
        attn_implementation=attention, sliding_window=sliding, use_sliding_window=False)
    model = torch.nn.Module()
    with torch.random.fork_rng(devices=[]):
        torch.manual_seed(0)
        model.llm = transformers.Qwen3ForCausalLM(config)
    model.eval()
    enc = encoder(history=0., layout='segments')
    enc.model.llm = model.llm
    enc.header = (2, 3)
    frame = image_slices(enc, [torch.ones(2, 16), torch.ones(3, 16)])
    rows = [(Step(np.ones(3200, np.float32), frame), WAIT),
            (Step(np.ones(3200, np.float32)), 'say a long test sentence')]

    def encoders(*args):
        from copy import copy

        current = copy(enc)
        current._project = lambda wave: torch.full((2, 16), float(wave[0]))
        return current

    def steps():
        yield rows
        yield [(Step(-rows[0][0].audio, frame), WAIT), rows[1]] if changed else rows

    for module in (branch_trace, branches):
        monkeypatch.setattr(module, 'MiniCPMEncoder', encoders)
        replay = steps()
        monkeypatch.setattr(module, 'read_steps', lambda path, replay=replay: next(replay))
    out = tmp_path / 'steps.jsonl'
    branch_trace.trace_branches(model, None, enc.config, [None], out)
    first, second = [json.loads(line) for line in out.read_text().splitlines()]
    assert [first['step'], second['step']] == [0, 1]
    assert first['targets'][0]['packed_query'] == first['targets'][0]['reference_query']
    assert second['targets'][0]['packed_query'] - second['targets'][0]['reference_query'] == (
        len(enc.readout) + len(enc.target(WAIT)) + 1)
    for row in (first, second):
        assert row['rotary_max_abs'] == row['packed_mask_errors'] == 0
        assert bool(row['reference_mask_errors']) == bool(sliding)
        assert not row['packed_implicit_causal']
        assert row['implicit_causal'] == (attention == 'sdpa' and not sliding)
        assert bool(row['first_layer_max_abs']['v_proj']) == changed
        assert [x['kind'] for x in row['input_changes']] == (['audio', 'audio'] if changed else [])
        assert all(t['isolate']['max_abs_logit'] == 0 for t in row['targets'])
        assert any(t['causal']['max_abs_logit'] for t in row['targets']) == bool(sliding)
        assert any(t['embeddings']['max_abs_logit'] for t in row['targets']) == changed
        for target in row['targets']:
            assert len(target['layer_max_abs']) == 2
            assert target['worst_is_label'] == (target['reference']['vocab_index'] == target['label'])
            for name in ('packed', 'reference'):
                repeat = target['repeat_' + name]
                assert repeat['max_abs_logit'] == repeat['max_abs_hidden'] == repeat['abs_loss'] == 0
                assert not repeat['top1_changed']
                assert target[name + '_correct'] == (target[name + '_top1'] == target['label'])
                worst = target[name + '_worst']
                assert 1 <= worst['rank'] <= config.vocab_size
                assert (worst['rank'] == 1) == (worst['gap_to_top'] == 0)
    targets = [t['reference'] for row in (first, second) for t in row['targets']]
    checks = {key: branches.Difference() for key in ('reference', 'past_wait', 'future_media')}
    with torch.no_grad():
        branches._episode(model, None, enc.config, None, checks)
    assert checks['reference'] == branches.Difference(
        tokens=len(targets), max_abs_logit=max(t['max_abs_logit'] for t in targets),
        max_abs_loss=max(t['abs_loss'] for t in targets), top1_changes=sum(t['top1_changed'] for t in targets))


def test_layout_roundtrip_rejects_other_versions_and_session_settings(tmp_path):
    config = LayoutConfig(history_seconds=1., context=4096, max_slice_nums=4)
    config.save(tmp_path)
    load = LayoutConfig.load
    assert load(tmp_path, step_seconds=.2, max_output=48) == config
    for step, budget in ((.1, 48), (.2, 40)):
        with pytest.raises(ValueError):
            load(tmp_path, step_seconds=step, max_output=budget)
    for key in ('revision', 'version', 'base', 'system', 'end', 'max_slice_nums', 'history_seconds'):
        manifest = config.manifest()
        manifest[key] = -1
        (tmp_path / 'layout.json').write_text(json.dumps(manifest))
        with pytest.raises(ValueError):
            load(tmp_path, step_seconds=.2, max_output=48)
