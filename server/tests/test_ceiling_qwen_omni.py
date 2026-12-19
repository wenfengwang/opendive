import sys
from contextlib import nullcontext
from hashlib import sha256
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest
from PIL import Image

from ceiling import qwen_omni as omni
from ceiling.commands import generation_sha256, instruction
from ceiling.loop import classify


class Batch(dict):
    def to(self, device, dtype):
        assert (device, dtype) == ('cuda:0', 'bf16')
        return self


class Tokenizer:
    eos_token_id = 151645
    markers = {151655: '<|image_pad|>', 151675: '<|audio_pad|>', 151667: '<think>', 151668: '</think>'}

    def decode(self, ids, *, skip_special_tokens, clean_up_tokenization_spaces):
        assert not skip_special_tokens and not clean_up_tokenization_spaces
        return ''.join(self.markers.get(i, chr(i)) for i in ids)


def process(*, text, images, audio, sampling_rate, return_tensors, truncation):
    assert len(text) == len(images) == 1
    assert (sampling_rate, return_tensors, truncation) == (16000, 'pt', False)
    batch = Batch(image_grid_thw=np.array([[1, 44, 80]]), pixel_values=np.broadcast_to(1., (3520, 1536)))
    prompt = text[0].replace('<|image_pad|>', chr(151655) * 880)
    if audio is not None:
        wave, = audio
        frames = len(wave) // 160
        batch.update(input_features=np.ones((1, 128, frames)), feature_attention_mask=np.ones((1, frames)))
        prompt = prompt.replace('<|audio_pad|>', chr(151675) * sum((min(100, frames - i) + 7) // 8
                                                                    for i in range(0, frames, 100)))
    batch['input_ids'] = np.array([list(map(ord, prompt))])
    batch['attention_mask'] = np.ones_like(batch['input_ids'])
    return batch


@pytest.fixture
def lab(monkeypatch, tmp_path):
    data = b'{"weight_map":{"thinker.layer":"a", "talker.layer":"b", "code2wav.layer":"c"}}'
    index = 'model.safetensors.index.json'
    (tmp_path / index).write_bytes(data)
    monkeypatch.setattr(omni, '_FILES', {index: sha256(data).hexdigest()})
    monkeypatch.setattr(omni, '_TEMPLATE', sha256(b'fixture').hexdigest())
    proc = Mock(side_effect=process, tokenizer=Tokenizer(), chat_template='fixture',
                feature_extractor=SimpleNamespace(sampling_rate=16000))
    config = SimpleNamespace(enable_audio_output=True)
    events = []
    generated = [*map(ord, '\nclick 0,1000  \n'), 151645]

    def generate(**kwargs):
        events.append('generate')
        return np.array([[*kwargs['input_ids'][0], *generated]])

    thinker = Mock(device='cuda:0', config=SimpleNamespace(text_config=SimpleNamespace(max_position_embeddings=65536)))
    thinker.eval.return_value = thinker
    thinker.generate.side_effect = generate
    net = SimpleNamespace(thinker=thinker, has_talker=False, state_dict=lambda: {'thinker.layer': 1}, parameters=lambda: [])
    info = dict(missing_keys=[], unexpected_keys=['talker.layer', 'code2wav.layer'], mismatched_keys=[], error_msgs=[])

    def load(path, **kwargs):
        assert path == tmp_path and kwargs['config'] is config and config.enable_audio_output is False
        assert kwargs['output_loading_info'] and kwargs['use_safetensors'] and kwargs['device_map'] == {'': 'cuda:0'}
        return net, info

    api = SimpleNamespace(__version__='4.57.6', Qwen3OmniMoeConfig=Mock(), Qwen3OmniMoeProcessor=Mock(),
                          Qwen3OmniMoeForConditionalGeneration=Mock())
    api.Qwen3OmniMoeProcessor.from_pretrained.return_value = proc
    api.Qwen3OmniMoeConfig.from_pretrained.return_value = config
    api.Qwen3OmniMoeForConditionalGeneration.from_pretrained.side_effect = load
    cuda = SimpleNamespace(synchronize=lambda device: events.append(('sync', device)))
    monkeypatch.setitem(sys.modules, 'torch', SimpleNamespace(inference_mode=nullcontext, cuda=cuda, bfloat16='bf16'))
    monkeypatch.setitem(sys.modules, 'transformers', api)
    screen = Image.new('RGB', (1280, 720), (1, 2, 3))
    screen.info['target'] = screen.filename = 'not an input'
    return SimpleNamespace(policy=omni.factory(tmp_path), processor=proc, thinker=thinker, api=api, net=net,
                           generated=generated, info=info, screen=screen, events=events)


def test_local_only_no_talker_or_external_template(lab, tmp_path):
    assert omni.factory.audio is True
    for cls in (lab.api.Qwen3OmniMoeProcessor, lab.api.Qwen3OmniMoeConfig, lab.api.Qwen3OmniMoeForConditionalGeneration):
        args, kwargs = cls.from_pretrained.call_args
        assert args == (tmp_path,) and kwargs['local_files_only'] and not kwargs['trust_remote_code']
    lab.processor.chat_template = 'another template'
    with pytest.raises(ValueError, match='template'):
        omni.factory(tmp_path)
    (tmp_path / 'model.safetensors.index.json').write_bytes(b'{}')
    with pytest.raises(ValueError, match='snapshot'):
        omni.factory(tmp_path)
    with pytest.raises(ValueError, match='local'):
        omni.factory(tmp_path / 'missing')
    lab.api.Qwen3OmniMoeForConditionalGeneration.from_pretrained.assert_called_once()


@pytest.mark.parametrize('field', ['missing_keys', 'unexpected_keys', 'mismatched_keys', 'error_msgs'])
def test_partial_or_unexpected_weights_are_fatal(lab, tmp_path, field):
    lab.info[field].append('thinker.layer')
    with pytest.raises(RuntimeError, match='Thinker weights'):
        omni.factory(tmp_path)


def test_require_exact_unused_keys_and_no_speech_modules(lab, tmp_path):
    lab.info['unexpected_keys'].remove('talker.layer')
    with pytest.raises(RuntimeError):
        omni.factory(tmp_path)
    lab.info['unexpected_keys'].append('talker.layer')
    lab.net.code2wav = object()
    with pytest.raises(RuntimeError):
        omni.factory(tmp_path)


@pytest.mark.parametrize('samples', [0, 16161, 480000])
def test_one_joint_generation_and_synchronous_boundaries(lab, samples):
    history = ('click 1,2', 'scroll -1000')
    request = np.linspace(-1, 1, samples, dtype=np.float32) if samples else '  点击按钮\n'
    reply = lab.policy(image=lab.screen, request=request, history=history)
    lab.processor.assert_called_once()
    lab.processor.apply_chat_template.assert_not_called()
    args = lab.processor.call_args.kwargs
    screen, = args['images']
    assert not screen.info and not getattr(screen, 'filename', '') and screen.tobytes() == lab.screen.tobytes()
    assert reply['rgb_sha256'] == sha256(screen.tobytes()).hexdigest()
    payload = '<|audio_start|><|audio_pad|><|audio_end|>' if samples else request
    assert args['text'] == ['<|im_start|>user\n<|vision_start|><|image_pad|><|vision_end|>' + instruction(history)
                            + payload + '<|im_end|>\n<|im_start|>assistant\n']
    lab.thinker.generate.assert_called_once()
    sent = lab.thinker.generate.call_args.kwargs
    assert 'pixel_values' in sent and 'image_grid_thw' in sent
    assert reply['audio_samples'] == samples
    if samples:
        wave, = args['audio']
        np.testing.assert_array_equal(wave, request)
        assert reply['audio_f32le_sha256'] == sha256(wave.tobytes()).hexdigest()
        assert sent['input_features'].shape == (1, 128, samples // 160) and sent['feature_attention_mask'].all()
    else:
        assert args['audio'] is None and 'input_features' not in sent and reply['audio_f32le_sha256'] is None
    assert not sent['do_sample'] and sent['num_beams'] == 1 and sent['forced_eos_token_id'] is None
    assert sent['eos_token_id'] == 151645 and sent['pad_token_id'] == 151643 and sent['max_new_tokens'] == 4096
    sync = ('sync', 'cuda:0')
    assert lab.events == [sync, sync, 'generate', sync] and reply['inference_ms'] >= 0
    assert reply['input_ids_sha256'] == generation_sha256(sent['input_ids'][0])
    assert reply['generation_sha256'] == generation_sha256(lab.generated)
    assert reply['new_tokens'] == len(lab.generated) and classify(reply) == 'action'
    assert reply['line'] == 'click 0,1000' and reply['raw'] == '\nclick 0,1000  \n'


def test_never_substitute_input_or_reuse_history(lab):
    for request in ('', '  ', '<|audio_pad|>', np.ones(1000), np.ones((1, 201), np.float32),
                    np.full(201, np.nan, np.float32), np.zeros(200, np.float32), np.zeros(480001, np.float32)):
        reply = lab.policy(image=lab.screen, request=request, history=())
        assert reply['line'] is None and reply['raw'] == '' and reply['new_tokens'] == 0
    assert classify(reply) == 'truncated'
    for history in (['click 1,2'], ('finish',), ('click 01,2',), ('scroll 0',), ('click 1,2\nfinish',)):
        assert lab.policy(image=lab.screen, request='x', history=history)['stop_reason'] == 'invalid_history'
    for screen in (Image.new('RGBA', (1280, 720)), Image.new('RGB', (720, 1280))):
        assert lab.policy(image=screen, request='x', history=())['stop_reason'] == 'invalid_screen'
    lab.processor.assert_not_called()
    lab.policy(image=lab.screen, request='first', history=('click 1,2',))
    lab.policy(image=lab.screen, request='second', history=())
    prompt, = lab.processor.call_args.kwargs['text']
    assert instruction(()) + 'second' in prompt and 'click 1,2' not in prompt and 'first<' not in prompt


@pytest.mark.parametrize('change', ['pixel_values', 'image_grid_thw', 'input_features', 'feature_attention_mask',
                                    'mask', 'prompt', 'audio_id', 'context'])
def test_missing_or_truncated_inputs_do_not_generate(lab, change):
    def damage(**kwargs):
        batch = process(**kwargs)
        if change == 'mask':
            batch['feature_attention_mask'][0, -1] = 0
        elif change == 'prompt':
            batch['input_ids'][0, -1] = 1
        elif change == 'audio_id':
            batch['input_ids'][batch['input_ids'] == 151675] = 1
        elif change == 'context':
            lab.thinker.config.text_config.max_position_embeddings = 4096
        else:
            del batch[change]
        return batch

    lab.processor.side_effect = damage
    reply = lab.policy(image=lab.screen, request=np.ones(16000, np.float32), history=())
    assert not reply['raw'] and reply['line'] is None and reply['new_tokens'] == 0 and reply['unsupported']
    lab.thinker.generate.assert_not_called()


def test_never_slice_an_unverified_prefix(lab):
    lab.thinker.generate.side_effect = lambda **kwargs: np.array([[1, 151645]])
    with pytest.raises(RuntimeError, match='prefix'):
        lab.policy(image=lab.screen, request='click', history=())


@pytest.mark.parametrize('body, kind', [('click 1,2\nfinish', 'parse_error'), ('click 1001,0', 'parse_error'),
                                        ('scroll -3', 'action'), ('refuse', 'refusal'), ('type x', 'unsupported'),
                                        ('finish', 'finish'), ('failure', 'failure'), ('', 'empty')])
def test_only_one_legal_action(body, kind):
    reply = omni._answer(Tokenizer(), [*map(ord, body), 151645])
    assert classify(reply) == kind and reply['raw'] == body and 'success' not in reply
    assert (reply['line'] is not None) == (kind in ('action', 'finish'))


@pytest.mark.parametrize('ids', [[], [151643], [*map(ord, 'finish')], [32] * 4090 + list(map(ord, 'finish'))],
                         ids=['empty', 'pad', 'no_eos', 'at_budget'])
def test_no_end_never_emits_text_or_action(ids):
    reply = omni._answer(Tokenizer(), ids)
    assert classify(reply) == 'truncated' and reply['raw'] == '' and reply['line'] is None
    assert reply['generation_sha256'] == generation_sha256(ids)


def test_final_slot_eos_and_hidden_reasoning():
    block = [151667, *map(ord, 'hidden click 2,3'), 151668]
    ids = block + [32] * (4096 - len(block) - 7) + [*map(ord, 'finish'), 151645]
    reply = omni._answer(Tokenizer(), ids)
    assert reply['new_tokens'] == 4096 and not reply['truncated'] and reply['line'] == 'finish'
    assert 'hidden' not in str(reply) and reply['generation_sha256'] == generation_sha256(ids)
    for invalid in ([151643], [151645], [151675], [151667], [151668], [151667, 151668], block * 2,
                    block + [151667], [151667, *block, 151668], list(map(ord, '<think>hidden</think>')),
                    list(map(ord, '<|im_end|>'))):
        reply = omni._answer(Tokenizer(), [*invalid, *map(ord, 'finish'), 151645])
        assert reply['boundary_error'] and reply['raw'] == '' and reply['line'] is None and 'hidden' not in str(reply)
