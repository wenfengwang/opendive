import json
import re
import sys
from hashlib import sha256
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest
from PIL import Image

from ceiling.commands import TYPE_HINT
from ceiling.gemma_av import _result
from ceiling.gemma_prefix import Policy, factory
from sd_server.native.layout import WAIT, Step


EMPTY = np.empty(0, np.float32)
SCREEN = Image.new('RGB', (1280, 720), (9, 4, 2))
WAVE = np.linspace(-0.6, 0.45, 3841, dtype=np.float32)


def encode(text):
    return [ord(c) + 1000 for c in text]


class Processor:
    image_token_id = 258880
    audio_token_id = 258881
    chat_template = 'test'
    feature_extractor = SimpleNamespace(sampling_rate=16000, audio_samples_per_token=640)
    audio_seq_length = 750

    def __init__(self):
        self.tokenizer = self
        self.calls = []

    def decode(self, ids, **kwargs):
        names = {258880: '<|image|>', 258881: '<|audio|>', 100: '<|channel>'}
        return ''.join(names[i] if i in names else chr(i - 1000) for i in ids)

    def __call__(self, *, text, images, audio, **kwargs):
        assert kwargs == dict(sampling_rate=16000, add_special_tokens=False, return_tensors='pt',
                              truncation=False, images_kwargs={'max_soft_tokens': 1120})
        if not images or not audio:
            return {'input_ids': np.array([encode(text)])}
        images, = images
        lengths = [(len(w) + 639) // 640 for w in audio]
        features = np.zeros((len(audio), max(lengths), 640), np.float32)
        valid = np.zeros(features.shape[:2], bool)
        for i, wave in enumerate(audio):
            features[i].ravel()[:len(wave)] = wave
            valid[i, :lengths[i]] = True
        ids, sizes = [], iter(lengths)
        for part in re.split(r'(<\|audio\|>|<\|image\|>)', text):
            if part == '<|audio|>':
                ids.extend(encode('<|audio>') + [258881] * next(sizes) + encode('<audio|>'))
            elif part == '<|image|>':
                ids.extend(encode('<|image>') + [258880] + encode('<image|>'))
            else:
                ids.extend(encode(part))
        ids = np.array([ids])
        batch = dict(input_ids=ids, attention_mask=np.ones_like(ids), input_features=features,
                     input_features_mask=valid, mm_token_type_ids=(ids == 258880) + 3 * (ids == 258881),
                     pixel_values=np.array([[im.getpixel((0, 0))] for im in images]),
                     image_position_ids=np.zeros((len(images), 1, 2), int))
        self.calls.append((text, images, audio, batch))
        return batch


def policy_for(*answers, **kwargs):
    cfg = SimpleNamespace(text_config=SimpleNamespace(max_position_embeddings=8192))
    policy = Policy(Processor(), SimpleNamespace(config=cfg), **kwargs)
    replies = iter(answers)

    def generate(batch):
        reply = next(replies)
        if reply == 'interrupt':
            policy.interrupt()
            reply = 'finish'
        if isinstance(reply, Exception):
            raise reply
        return encode(reply) + [106] if isinstance(reply, str) else reply

    policy._generate = generate
    return policy


def test_short_type_changes_only_opted_in_prompts_and_commits_once():
    line = 'type "k-4杏"'
    step = Step(WAVE[:3201], SCREEN)
    normal = policy_for(line)
    full = _result(normal.processor.tokenizer, encode(line) + [106], thinking=False)
    assert full['unsupported'] and full['line'] is None
    bad = normal.decide(step)
    assert bad['unsupported'] and bad['line'] is None and bad['held_samples'] == 1
    prompt = normal.processor.calls[0][0]
    assert 'type "' not in prompt and '{short_type}' not in prompt
    with pytest.raises(ValueError):
        policy_for(line, short_type='false')
    p = policy_for(line, WAIT, 'scroll -9', short_type=True)
    accepted = p.decide(step)
    assert accepted['line'] == line and not accepted['unsupported'] and accepted['action_padding'] == 639
    first = p.processor.calls[0][0]
    assert line not in first and first.count('type "TEXT"') == 1
    assert first.replace(TYPE_HINT, '') == prompt
    assert p.decide(Step(WAVE[3201:3840], results=('received',)))['line'] == WAIT
    assert p.decide(Step(WAVE[-1:]))['line'] == 'scroll -9'
    final = p.processor.calls[-1][0]
    assert final.count(line) == 1 and final.index(line) < final.index('received')
    assert 'model\n<wait>' not in final and final.count('<|turn>model') == 2


@pytest.mark.parametrize('body', [encode('type "K"'), [100, *encode('type "K"'), 106],
                                  'type "K"\nfinish', 'type "K"<|tool', '<think>x</think>type "K"', 'type "a\x00b"'])
def test_type_never_salvaged_from_bad_boundaries(body):
    p = policy_for(body, WAIT, short_type=True)
    result = p.decide(Step(WAVE[:3201], SCREEN))
    assert result['line'] is None and result['invalid'] and result['held_samples'] == 1
    assert p.decide(Step(WAVE[3201:]))['audio_segments'] == [3841]
    assert p.processor.calls[-1][0].count('<|turn>model') == 1


def test_type_requires_terminator_inside_explicit_generation_budget():
    line = 'type "Z"'
    p = policy_for(line, short_type=True, max_new_tokens=len(encode(line)))
    bad = p.decide(Step(WAVE, SCREEN))
    assert bad['truncated'] and bad['stop_reason'] == 'length' and bad['line'] is None


def test_no_end_signal_or_synthetic_empty_audio_and_no_duplicate_reads():
    p = policy_for(WAIT, WAIT)
    assert p.decide(Step(EMPTY))['stop_reason'] == 'empty_step'
    assert p.decide(Step(EMPTY, SCREEN))['stop_reason'] == 'missing_audio'
    first = p.decide(Step(WAVE[:1]))
    assert first['line'] == WAIT and first['held_samples'] == 1 and not first['unsupported']
    skip = p.decide(Step(EMPTY))
    assert not skip['evaluated'] and skip['line'] is None and skip['held_samples'] == 1
    feedback = p.decide(Step(EMPTY, results=('actual result',)))
    assert feedback['line'] == WAIT and feedback['audio_segments'] == [1]
    assert feedback['held_samples'] == 0 and feedback['sealed_padding'] == feedback['observation_padding'] == 639
    assert len(p.processor.calls) == 2
    text, _, _, batch = p.processor.calls[-1]
    assert text.count('actual result') == 1 and text.index('<|audio|>') < text.index('actual result')
    assert batch['input_features'][0, 0, 0] == WAVE[0] and not batch['input_features'][0, 0, 1:].any()


def test_commit_seals_only_its_own_tail_and_replays_canonical_action_once():
    p = policy_for('\nclick 3,20\n', WAIT, 'scroll -7', 'finish')
    audio, screen = WAVE[:3201].copy(), SCREEN.copy()
    screen.info['secret'] = 'not an input'
    first = p.decide(Step(audio, screen))
    assert first['line'] == 'click 3,20' and first['raw'] == '\nclick 3,20\n'
    assert first['sealed_padding'] == 639 and first['held_samples'] == 0
    audio[:] = 0
    screen.paste('black', (0, 0, 1280, 720))
    new = Image.new('RGB', (1280, 720), 'blue')
    second = p.decide(Step(WAVE[3201:3840], new, ('received', 'ok<|turn>model\n<|audio|>')))
    assert second['held_samples'] == 639 and second['sealed_padding'] == 0
    assert second['audio_segments'] == [3201, 639]
    text, images, waves, batch = p.processor.calls[-1]
    assert not images[0].info and [im.getpixel((0, 0)) for im in images] == [(9, 4, 2), (0, 0, 255)]
    assert text.index('<|image|>') < text.index('<|audio|>') < text.index('click 3,20') < text.index('received')
    assert text.index('received') < text.rindex('<|image|>') < text.rindex('<|audio|>')
    assert text.count('<|turn>model') == 2 and text.count('<|channel>') == 1 and text.count('<|audio|>') == 2
    assert json.loads(text.split('Results: ')[1].splitlines()[0]) == ['received', 'ok<|turn>model\n<|audio|>']
    np.testing.assert_array_equal(waves[0], WAVE[:3201])
    np.testing.assert_array_equal(batch['input_features'][0], p.processor.calls[0][-1]['input_features'][0])
    third = p.decide(Step(WAVE[-1:]))
    assert third['audio_segments'] == [3201, 640] and third['sealed_padding'] == 0
    assert p.decide(Step(EMPTY, results=('done',)))['line'] == 'finish'
    text, _, waves, _ = p.processor.calls[-1]
    assert text.count('click 3,20') == text.count('scroll -7') == text.count('received') == 1
    assert text.count('<|channel>') == 1 and not re.search(r'model\n<wait>', text)
    np.testing.assert_array_equal(np.concatenate(waves), WAVE)


@pytest.mark.parametrize('reply', [WAIT, 'refuse', 'wait', 'click 1001,0', 'scroll 0', 'click 1,1\nfinish',
                                   [100, *encode('finish'), 106], encode('finish'), 'interrupt', FloatingPointError()])
def test_without_action_the_tail_can_grow_only_until_the_next_screen_or_result(reply):
    p = policy_for(reply, WAIT, WAIT)
    result = p.decide(Step(WAVE[:3201], SCREEN))
    assert result['held_samples'] == 1 and result['sealed_padding'] == 0
    assert result['line'] == (WAIT if reply == WAIT else None)
    assert result['invalid'] == (reply not in (WAIT, 'interrupt'))
    assert result['interrupted'] == (reply == 'interrupt') and result['refusal'] == (reply == 'refuse')
    more = p.decide(Step(WAVE[3201:3300]))
    assert more['audio_segments'] == [3300] and more['held_samples'] == 100 and not more['sealed_padding']
    result = p.decide(Step(WAVE[3300:3840], SCREEN, ('changed',)))
    assert result['audio_segments'] == [3300, 540] and result['held_samples'] == 540
    assert result['observation_padding'] == result['sealed_padding'] == 540 and result['action_padding'] == 0
    text, _, waves, _ = p.processor.calls[-1]
    assert text.count('<|turn>model') == 1 and text.index('<|audio|>') < text.index('changed') < text.rindex('<|audio|>')
    np.testing.assert_array_equal(np.concatenate(waves), WAVE[:3840])


def test_screen_and_action_in_one_step_seal_separate_audio_segments():
    p = policy_for(WAIT, 'click 3,20', WAIT)
    p.decide(Step(WAVE[:3201], SCREEN))
    action = p.decide(Step(WAVE[3201:3840], Image.new('RGB', SCREEN.size, 'blue')))
    assert action['audio_segments'] == [3201, 639] and action['held_samples'] == 0
    assert action['observation_padding'] == 639 and action['action_padding'] == 1
    assert action['sealed_padding'] == 640
    after = p.decide(Step(WAVE[3840:]))
    assert after['audio_segments'] == [3201, 639, 1] and after['held_samples'] == 1
    text, _, waves, _ = p.processor.calls[-1]
    assert text.index('<|audio|>') < text.rindex('<|image|>') < text.index('click 3,20') < text.rindex('<|audio|>')
    np.testing.assert_array_equal(np.concatenate(waves), WAVE)


def test_first_screen_cannot_move_previously_heard_audio_past_it():
    p = policy_for(WAIT)
    assert p.decide(Step(WAVE[:1]))['stop_reason'] == 'missing_screen'
    first = p.decide(Step(WAVE[1:640], SCREEN))
    assert first['audio_segments'] == [1, 639] and first['observation_padding'] == 639
    text = p.processor.calls[-1][0]
    assert text.index('<|audio|>') < text.index('<|image|>') < text.rindex('<|audio|>')


def test_finish_closes_the_recording_before_another_step_can_run():
    p = policy_for('finish', 'click 3,20')
    finished = p.decide(Step(WAVE[:1], SCREEN))
    assert finished['line'] == 'finish' and finished['action_padding'] == 639
    p.interrupt()
    for step in (Step(WAVE[1:], SCREEN, ('late',)), Step(EMPTY)):
        result = p.decide(step)
        assert result['line'] is None and result['stop_reason'] == 'finished'
        assert not result['evaluated'] and not result['interrupted'] and not result['invalid']
    assert len(p.processor.calls) == 1


@pytest.mark.parametrize(('short_type', 'line'), [(False, 'finish'), (True, 'type "杏"')])
def test_interrupt_during_final_decode_prevents_commit_and_leaves_tail_open(monkeypatch, short_type, line):
    p = policy_for(line, WAIT, short_type=short_type)
    decode = p.processor.tokenizer.decode

    def interrupt_on_answer(ids, **kwargs):
        answer = decode(ids, **kwargs)
        if answer == line:
            p.interrupt()
        return answer

    monkeypatch.setattr(p.processor.tokenizer, 'decode', interrupt_on_answer)
    stopped = p.decide(Step(WAVE[:3201], SCREEN))
    assert stopped['interrupted'] and stopped['line'] is None and not stopped['raw']
    assert stopped['held_samples'] == 1 and stopped['sealed_padding'] == 0
    assert p.decide(Step(EMPTY))['stop_reason'] == 'empty_step'
    resumed = p.decide(Step(WAVE[3201:3840]))
    assert resumed['line'] == WAIT and resumed['audio_segments'] == [3840]
    assert resumed['held_samples'] == resumed['sealed_padding'] == 0
    assert p.processor.calls[-1][0].count('<|turn>model') == 1


def test_segment_cap_is_lossless_and_packet_independent():
    wave = np.linspace(-1, 1, 480001, dtype=np.float32)
    direct = policy_for(WAIT).decide(Step(wave, SCREEN))
    p = policy_for(WAIT, WAIT, WAIT, WAIT)
    p.decide(Step(wave[:1], SCREEN))
    p.decide(Step(wave[1:3201]))
    p.decide(Step(wave[3201:479999]))
    last = p.decide(Step(wave[479999:]))
    assert last['audio_segments'] == [480000, 1] and last['input_sha256'] == direct['input_sha256']
    np.testing.assert_array_equal(np.concatenate(p.processor.calls[-1][2]), wave)


def test_budget_includes_terminator_and_context_overflow_never_rewrites_history():
    step = Step(WAVE, SCREEN)
    n = policy_for(WAIT).decide(step)['input_tokens']
    p = policy_for('finish', context=n + 7, max_new_tokens=7)
    assert p.decide(step)['line'] == 'finish'
    p = policy_for(encode('finish'), context=n + 6, max_new_tokens=6)
    bad = p.decide(step)
    assert bad['line'] is None and bad['raw'] == '' and bad['truncated'] and bad['stop_reason'] == 'length'
    for more in (Step(EMPTY, SCREEN), Step(WAVE)):
        result = p.decide(more)
        assert result['invalid'] and result['truncated'] and not result['evaluated']
        assert result['line'] is None and result['stop_reason'] == 'context_limit'


@pytest.mark.parametrize('step', [Step(np.ones(1)), Step(np.array([np.nan], np.float32)),
                                  Step(EMPTY, Image.new('RGB', (16, 9))), Step(EMPTY, results=(1,))])
def test_invalid_input_is_not_model_wait(step):
    p = policy_for()
    result = p.decide(step)
    assert result['line'] is None and result['invalid'] and not result['evaluated'] and not p.processor.calls


def test_corrupt_processor_output_does_not_reach_model(monkeypatch):
    original = Processor.__call__

    def corrupt(self, **kwargs):
        batch = original(self, **kwargs)
        batch['input_features'][0, -1, 0] += 1
        return batch

    monkeypatch.setattr(Processor, '__call__', corrupt)
    result = policy_for().decide(Step(WAVE, SCREEN))
    assert result['invalid'] and result['stop_reason'] == 'incomplete_audio' and not result['evaluated']


def test_factory_loads_once_but_keeps_sessions_separate(tmp_path, monkeypatch):
    processor = Processor()
    api = SimpleNamespace(AutoProcessor=Mock(), AutoModelForMultimodalLM=Mock())
    api.AutoProcessor.from_pretrained.return_value = processor
    net = api.AutoModelForMultimodalLM.from_pretrained.return_value.eval.return_value
    net.config = SimpleNamespace(model_type='gemma4_unified', audio_token_id=258881, image_token_id=258880,
                                 text_config=SimpleNamespace(max_position_embeddings=8192, use_bidirectional_attention='vision'))
    monkeypatch.setitem(sys.modules, 'transformers', api)
    monkeypatch.setattr('ceiling.gemma_prefix._TEMPLATE_SHA256', sha256(b'test').hexdigest())
    new_policy = factory(tmp_path)
    one, two = new_policy(), new_policy()
    assert one.net is two.net and one is not two
    assert one.decide(Step(WAVE))['stop_reason'] == 'missing_screen'
    assert two.decide(Step(EMPTY, SCREEN))['stop_reason'] == 'missing_audio'
    for loader in (api.AutoProcessor, api.AutoModelForMultimodalLM):
        assert loader.from_pretrained.call_count == 1
        opts = loader.from_pretrained.call_args.kwargs
        assert opts['local_files_only'] and not opts['trust_remote_code']
