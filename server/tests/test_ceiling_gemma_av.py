import sys
from contextlib import nullcontext
from hashlib import sha256
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest
from PIL import Image

from ceiling.commands import generation_sha256, instruction
from ceiling.gemma_av import _result, factory, no_thinking_factory


class Batch(dict):
    def to(self, device):
        assert device == 'model-device'
        return self


def batch_for(audio=None, *, thinking=False):
    ids = [2, 258880, 258880, 42]
    batch = Batch(pixel_values=np.ones((1, 3, 4)),
                  image_position_ids=np.array([[[0, 0], [0, 1], [-1, -1]]]))
    if audio is not None:
        frames = np.pad(audio, (0, -len(audio) % 640)).reshape(1, -1, 640)
        batch.update(input_features=frames, input_features_mask=np.ones(frames.shape[:2], bool))
        ids += [258881] * frames.shape[1]
    batch['input_ids'] = np.array([[98] + ids + [106, 99] if thinking else ids + [106, 99, 100, 9, 101]])
    return batch


@pytest.fixture
def lab(monkeypatch, tmp_path):
    screen = Image.new('RGB', (1280, 720), (4, 5, 6))
    screen.info['answer'] = 'not an input'
    screen.filename = 'not an input'
    processor = Mock(feature_extractor=SimpleNamespace(sampling_rate=16000, audio_samples_per_token=640),
                     audio_seq_length=750, chat_template='fixture')
    monkeypatch.setattr('ceiling.gemma_av._TEMPLATE_SHA256', sha256(b'fixture').hexdigest())
    processor.apply_chat_template.return_value = batch_for()
    processor.tokenizer.decode.return_value = 'click 0,1000'
    net = Mock(device='model-device', config=SimpleNamespace(
        model_type='gemma4_unified', image_token_id=258880, audio_token_id=258881,
        text_config=SimpleNamespace(max_position_embeddings=262144)))
    net.eval.return_value = net
    net.generate.side_effect = lambda **k: np.array([[*k['input_ids'][0], 10, 11, 106]])
    api = SimpleNamespace(AutoProcessor=Mock(), AutoModelForMultimodalLM=Mock())
    api.AutoProcessor.from_pretrained.return_value = processor
    api.AutoModelForMultimodalLM.from_pretrained.return_value = net
    monkeypatch.setitem(sys.modules, 'torch', SimpleNamespace(inference_mode=nullcontext))
    monkeypatch.setitem(sys.modules, 'transformers', api)
    policy = no_thinking_factory(tmp_path)
    return SimpleNamespace(policy=policy, processor=processor, net=net, screen=screen, api=api)


def test_local_snapshot_only(lab, tmp_path):
    assert factory.audio is no_thinking_factory.audio is True
    for cls in (lab.api.AutoProcessor, lab.api.AutoModelForMultimodalLM):
        args, kwargs = cls.from_pretrained.call_args
        assert args == (tmp_path,)
        assert kwargs['local_files_only'] and not kwargs['trust_remote_code']
    assert lab.api.AutoModelForMultimodalLM.from_pretrained.call_args.kwargs['use_safetensors']
    with pytest.raises(ValueError):
        factory(tmp_path / 'missing')


@pytest.mark.parametrize('samples', [641, 480000])
def test_audio_and_screen_reach_one_generate(lab, samples):
    history = ('click 1,2', 'scroll -1000')
    audio = np.linspace(-0.5, 0.5, samples, dtype=np.float32)
    batch = batch_for(audio)
    lab.processor.apply_chat_template.return_value = batch
    result = lab.policy(image=lab.screen, request=audio, history=history)
    lab.processor.apply_chat_template.assert_called_once()
    (messages,), settings = lab.processor.apply_chat_template.call_args
    assert len(messages) == 1 and messages[0]['role'] == 'user'
    image, text, sound = messages[0]['content']
    assert image['type'] == 'image' and image['image'].tobytes() == lab.screen.tobytes()
    assert not image['image'].info and not getattr(image['image'], 'filename', '')
    assert text == {'type': 'text', 'text': instruction(history)}
    assert set(sound) == {'type', 'audio'} and sound['type'] == 'audio'
    np.testing.assert_array_equal(sound['audio'], audio)
    assert settings['tokenize'] and settings['return_dict'] and settings['add_generation_prompt']
    assert not settings['enable_thinking'] and settings['return_tensors'] == 'pt'
    assert settings['processor_kwargs'] == {'images_kwargs': {'max_soft_tokens': 1120}, 'truncation': False}
    lab.net.generate.assert_called_once()
    sent = lab.net.generate.call_args.kwargs
    assert all(sent[key] is value for key, value in batch.items())
    assert sent['num_beams'] == 1 and sent['do_sample'] is False
    assert sent['max_new_tokens'] == result['max_new_tokens'] == 4096
    lab.processor.tokenizer.decode.assert_called_once_with(
        [10, 11], skip_special_tokens=False, clean_up_tokenization_spaces=False)
    assert result['line'] == result['raw'] == 'click 0,1000'
    assert result['new_tokens'] == 3 and not result['truncated']


@pytest.mark.parametrize('request_text', ['点击左上角', 'Click the top left corner'])
def test_text_is_not_used_as_media_path(lab, request_text):
    lab.processor.tokenizer.decode.return_value = 'finish'
    result = lab.policy(image=lab.screen, request=request_text, history=())
    content = lab.processor.apply_chat_template.call_args.args[0][0]['content']
    assert [part['type'] for part in content] == ['image', 'text']
    assert content[1]['text'] == instruction(()) + request_text
    assert 'input_features' not in lab.net.generate.call_args.kwargs
    assert result['line'] == 'finish' and 'success' not in result


@pytest.mark.parametrize('wave', [np.ones(480001, np.float32), np.ones((1, 640), np.float32),
                                  np.ones(10), np.array([np.nan], np.float32), np.array([], np.float32)])
def test_bad_audio_never_reaches_processor(lab, wave):
    result = lab.policy(image=lab.screen, request=wave, history=())
    assert result['line'] is None and result['unsupported'] and result['new_tokens'] == 0
    lab.processor.apply_chat_template.assert_not_called()
    lab.net.generate.assert_not_called()


def test_only_current_rgb_screen_and_executed_history(lab):
    for image in (Image.new('RGBA', (1280, 720)), Image.new('RGB', (64, 64))):
        assert lab.policy(image=image, request='click', history=())['line'] is None
    for line in ('finish', 'scroll 0', 'click 123,456\nask', 'hint', 'click 01,2', 'click 1001,0'):
        assert lab.policy(image=lab.screen, request='click', history=(line,))['line'] is None
    lab.processor.apply_chat_template.assert_not_called()


@pytest.mark.parametrize('missing', ['input_features', 'input_features_mask', 'pixel_values',
                                     'image_position_ids', 'input_ids'])
def test_missing_modality_stops_before_generation(lab, missing):
    wave = np.ones(641, np.float32)
    batch = batch_for(wave)
    del batch[missing]
    lab.processor.apply_chat_template.return_value = batch
    result = lab.policy(image=lab.screen, request=wave, history=())
    assert result['line'] is None and result['stop_reason'] and result['new_tokens'] == 0
    lab.net.generate.assert_not_called()


@pytest.mark.parametrize('change', ['sample', 'frame', 'mask', 'audio_id', 'image_id'])
def test_incomplete_input_stops_before_generation(lab, change):
    wave = np.ones(642, np.float32)
    batch = batch_for(wave)
    if change == 'sample':
        batch['input_features'][0, 1, 1] = 0
    elif change == 'frame':
        batch = batch_for(wave[:640])
    elif change == 'mask':
        batch['input_features_mask'][0, 1] = False
    else:
        batch['input_ids'][0, 4 if change == 'audio_id' else 1] = 0
    lab.processor.apply_chat_template.return_value = batch
    result = lab.policy(image=lab.screen, request=wave, history=())
    assert result['line'] is None and result['unsupported']
    lab.net.generate.assert_not_called()


@pytest.mark.parametrize(('tokens', 'raw', 'truncated'), [
    ([10] * 4096, 'finish', True), ([10], 'click 0,0', True),
    ([10, 50], 'finish<|tool_response>', True), ([10, 1], 'click 0,1\nfinish', False),
    ([10, 106], 'scroll 0', False), ([10, 106], 'click 1001,0', False),
    ([10, 106], 'refuse', False), ([10, 106], 'type text', False),
])
def test_bad_output_is_preserved_but_not_executed(lab, tokens, raw, truncated):
    lab.net.generate.side_effect = lambda **k: np.array([[*k['input_ids'][0], *tokens]])
    lab.processor.tokenizer.decode.return_value = raw
    result = lab.policy(image=lab.screen, request='click', history=())
    assert result['line'] is None and result['raw'] == ('' if truncated else raw)
    assert result['new_tokens'] == len(tokens) and result['truncated'] is truncated
    assert result['generation_sha256'] == generation_sha256(tokens)
    assert result['refusal'] == (raw == 'refuse')
    assert result['unsupported'] == (raw == 'type text' or tokens[-1] == 50)
    if tokens[-1] == 50:
        assert result['stop_reason'] == 'tool_response'


def test_template_digest_and_thinking_mode_must_match(lab, tmp_path):
    policy = factory(tmp_path)
    assert policy(image=lab.screen, request='go', history=())['stop_reason'] == 'thinking_mode_mismatch'
    lab.net.generate.assert_not_called()
    lab.processor.chat_template = 'different'
    with pytest.raises(ValueError, match='template'):
        factory(tmp_path)
    lab.processor.apply_chat_template.assert_called_once()


@pytest.mark.parametrize('final', ['\nscroll -12\n', ''])
def test_thinking_actions_are_never_executed_or_exposed(lab, tmp_path, final):
    policy = factory(tmp_path)
    wave = np.arange(641, dtype=np.float32) / 1000
    lab.processor.apply_chat_template.return_value = batch_for(wave, thinking=True)
    tokens = [100, 11, 12, 101] + ([13] if final else []) + [106]
    lab.net.generate.side_effect = lambda **k: np.array([[*k['input_ids'][0], *tokens]])
    lab.processor.tokenizer.decode.return_value = '<|channel>thought\nclick 8,9<channel|>' + final
    result = policy(image=lab.screen, request=wave, history=('scroll 12',))
    assert lab.processor.apply_chat_template.call_args.kwargs['enable_thinking'] is True
    assert result['enable_thinking'] and result['thinking_tokens'] == 4
    assert result['new_tokens'] == len(tokens) and result['max_new_tokens'] == 4096
    assert result['generation_sha256'] == generation_sha256(tokens)
    assert result['raw'] == final and 'click 8,9' not in str(result)
    assert result['line'] == ('scroll -12' if final else None)
    assert result['boundary_error'] == (None if final else 'missing_final')
    assert not result['refusal'] and not result['unsupported']


@pytest.mark.parametrize(('ids', 'text'), [
    ([12, 1], 'click 1,2'),
    ([100, 12, 1], '<|channel>thought\nclick 1,2'),
    ([100, 11, 101, 101, 12, 1], '<|channel>thought\nx<channel|><channel|>click 1,2'),
    ([100, 11, 101, 12, 1], '<|channel>other\nx<channel|>click 1,2'),
    ([100, 11, 101, 12, 1], '<|channel>thought\nx<channel|><think>y</think>click 1,2'),
    ([100, 11, 101, 12], '<|channel>thought\nx<channel|>click 1,2'),
    ([11, 12, 1], '<|channel>thought\nx<channel|>click 1,2'),
])
def test_ambiguous_final_is_not_a_command_or_refusal(ids, text):
    tok = Mock()
    tok.decode.return_value = text
    result = _result(tok, ids, True)
    assert result['raw'] == '' and result['line'] is None and result['boundary_error']
    assert not result['refusal'] and not result['unsupported']


def test_tool_inside_channel_blocks_action_and_budget_includes_eos():
    tok = Mock()
    tok.decode.return_value = '<|channel>thought\n<|tool_call>x<tool_call|><channel|>finish'
    result = _result(tok, [100, 48, 11, 49, 101, 12, 106], True)
    assert result['line'] is None and result['unsupported'] and result['stop_reason'] == 'tool_call'
    tok.decode.return_value = '<|channel>thought\nx<channel|>finish'
    result = _result(tok, [100] + [11] * 4092 + [101, 12, 106], True)
    assert result['line'] == 'finish' and result['new_tokens'] == 4096 and not result['truncated']
