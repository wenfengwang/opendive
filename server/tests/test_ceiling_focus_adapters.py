import sys
from hashlib import sha256
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest
from PIL import Image

from ceiling import commands, focus_probe as probe, gemma_av, minicpm, qwen_omni, visual_models
from test_ceiling import Tokens
from test_ceiling_gemma_av import batch_for, lab as gemma_lab
from test_ceiling_qwen_omni import lab as omni_lab
from test_ceiling_visual_models import local


VISUAL = ('Qwen/Qwen3.8-27B', 'Qwen/Qwen3.6-27B', 'tencent/UI-Mate-27B')
CLICK = 'click 500,370'
TYPE = 'type "梅a9-一鿿"'


def mini_lab(monkeypatch):
    tokenizer = Tokens()
    llm = SimpleNamespace(config=SimpleNamespace(max_position_embeddings=8192), generate=Mock())
    generate = llm.generate

    def chat(*, msgs, **kwargs):
        assert kwargs['enable_thinking'] and kwargs['use_tts_template'] and not kwargs['generate_audio']
        _, prefix, text = msgs[0]['content']
        llm.generate(inputs_embeds=np.zeros((1, 80, 3)), do_sample=False, num_beams=1, eos_token_id=[2, 3])
        prompt = f'<image>./</image>\n{prefix}\n{text}<|im_end|>\n<|im_start|>assistant\n<|tts_bos|>'
        return TYPE, prompt

    model = Mock(llm=llm, chat=Mock(side_effect=chat))
    model.eval.return_value.cuda.return_value = model
    api = SimpleNamespace(AutoTokenizer=Mock(), AutoModel=Mock())
    api.AutoTokenizer.from_pretrained.return_value = tokenizer
    api.AutoModel.from_pretrained.return_value = model
    monkeypatch.setitem(sys.modules, 'transformers', api)
    monkeypatch.setitem(sys.modules, 'torch', SimpleNamespace(bfloat16='bf16', inference_mode=lambda: lambda f: f))

    def emit(text, fault):
        tokenizer.ids = Tokens.ids + ['\n' + text]
        ids = [7, 8, 9, 10, 4] + ([4] if fault == 'control' else []) + ([] if fault == 'cut' else [2])
        generate.return_value = SimpleNamespace(sequences=np.array([ids]))

    def inputs():
        user, = model.chat.call_args.kwargs['msgs']
        image, prefix, text = user['content']
        return image, prefix + text

    return generate, emit, inputs


@pytest.fixture(params=(*VISUAL, 'gemma', 'omni', 'minicpm'))
def adapter(request, tmp_path, monkeypatch):
    name = request.param
    if name in VISUAL:
        module = visual_models
        lab = request.getfixturevalue('local')
        visual_models._CONFIGS[lab.digest] = name
        generate = lab.net.generate

        def emit(text, fault):
            body = [*map(ord, 'private</think>\n' + text)]
            if fault == 'control':
                body.insert(0, 248046)
            generate.return_value = np.array([[9, 8, *body] + ([] if fault == 'cut' else [248046])])

        def inputs():
            user, = lab.processor.apply_chat_template.call_args.args[0]
            image, = lab.processor.call_args.kwargs['images']
            return image, user['content'][1]['text']

    elif name == 'gemma':
        module = gemma_av
        lab = request.getfixturevalue('gemma_lab')
        lab.processor.apply_chat_template.return_value = batch_for(thinking=True)
        generate = lab.net.generate

        def emit(text, fault):
            ids = [100, 48 if fault == 'control' else 11, 101, 12] + ([] if fault == 'cut' else [106])
            lab.processor.tokenizer.decode.return_value = '<|channel>thought\nprivate<channel|>\n' + text
            generate.side_effect = lambda **kw: np.array([[*kw['input_ids'][0], *ids]])

        def inputs():
            user, = lab.processor.apply_chat_template.call_args.args[0]
            image, text = user['content']
            return image['image'], text['text']

    elif name == 'omni':
        module = qwen_omni
        lab = request.getfixturevalue('omni_lab')
        generate = lab.thinker.generate

        def emit(text, fault):
            lab.generated[:] = [151667, *map(ord, 'private'), 151668, *map(ord, '\n' + text)]
            if fault == 'control':
                lab.generated.insert(1, 151655)
            if fault != 'cut':
                lab.generated.append(151645)

        def inputs():
            call = lab.processor.call_args.kwargs
            assert call['audio'] is None
            prompt, = call['text']
            return call['images'][0], prompt.removeprefix('<|im_start|>user\n' + qwen_omni._IMAGE).removesuffix(
                '<|im_end|>\n<|im_start|>assistant\n')

    else:
        module = minicpm
        generate, emit, inputs = mini_lab(monkeypatch)

    assert not getattr(module.focus_factory, 'audio', False)
    with pytest.raises(TypeError):
        module.focus_factory(tmp_path)
    return SimpleNamespace(policy=module.focus_factory(model=tmp_path), default=lambda: module.factory(tmp_path),
                           generate=generate, emit=emit, inputs=inputs, name=name)


def test_latest_pixels_and_only_executed_actions_reach_the_loaded_model(adapter):
    frames = {}
    for lang, variant, clicks in [('zh', 'focused', 0), ('en', 'empty', 1), ('en', 'drop', 2)]:
        case = next(c for c in probe.cases() if c.lang == lang and c.variant == variant)
        lines = (CLICK,) * clicks + (f'type "{case.value}"', 'finish')
        seen = []

        def step(*, image, request, history):
            assert history == lines[:len(seen)] and request == case.request
            image.info['target'] = image.filename = 'not an input'
            line = lines[len(seen)]
            adapter.emit(line, None)
            reply = adapter.policy(image=image, request=request, history=history)
            assert reply['line'] == line and reply['raw'] == '\n' + line and 'private' not in str(reply)
            actual, prompt = adapter.inputs()
            assert prompt == probe.instruction(history) + request and 'scroll' not in prompt
            assert actual is not image and not actual.info and not getattr(actual, 'filename', '')
            seen.append(sha256(actual.tobytes()).hexdigest())
            return reply

        row = probe.episode(case, step)
        assert row['immediate_finish'] and row['recovered'] == (variant == 'drop')
        assert seen == [s['input']['rgb_sha256'] for s in row['steps']]
        frames[variant] = seen
    assert frames['empty'][0] == frames['drop'][0]
    assert frames['empty'][1] != frames['drop'][1] and frames['empty'][1:] == frames['drop'][2:]
    assert adapter.generate.call_count == sum(map(len, frames.values()))


def test_no_unsafe_input_or_fallback(adapter):
    valid = dict(image=Image.new('RGB', (1280, 720)), request='请填写', history=(CLICK, TYPE))
    for bad in (dict(request='  '), dict(request=np.zeros(640, np.float32)), dict(image=Image.new('L', (1280, 720))),
                dict(image=Image.new('RGB', (1, 1))), dict(history=[CLICK]), dict(history=('finish',)),
                dict(history=('scroll -1',)), dict(history=('click 00,1',)), dict(history=('type "a"\nfinish',)),
                dict(history=('type "a\x00b"',)), dict(history=('type "1234567"',))):
        if adapter.name in VISUAL or adapter.name == 'minicpm':
            with pytest.raises(ValueError):
                adapter.policy(**(valid | bad))
        else:
            reply = adapter.policy(**(valid | bad))
            assert reply['unsupported'] and reply['line'] is None and not reply['new_tokens']
    adapter.generate.assert_not_called()
    flags = {'refuse': 'refusal', 'failure': 'failure', 'scroll -10': 'unsupported'}
    bad_text = [*flags, TYPE + '\nfinish', 'refuse\n' + TYPE, 'type "a\x00b"', 'type "1234567"',
                '<think>again</think>' + TYPE]
    outputs = [(TYPE, 'cut'), (TYPE, 'control')] + [(text, None) for text in bad_text]
    for call, (text, fault) in enumerate(outputs, 1):
        adapter.emit(text, fault)
        reply = adapter.policy(**valid)
        assert reply['line'] is None and adapter.generate.call_count == call
        if fault == 'cut':
            assert reply['truncated'] and reply['raw'] == ''
        elif fault == 'control':
            assert reply['boundary_error'] or reply['unsupported']
        elif text in flags:
            assert reply[flags[text]]


def test_opt_in_does_not_change_the_default_adapter(adapter):
    default = adapter.default()
    common = dict(image=Image.new('RGB', (1280, 720)), request='go', history=())
    for text in (TYPE, 'scroll 5'):
        adapter.emit(text, None)
        focus = adapter.policy(**common)
        ordinary = default(**common)
        assert adapter.inputs()[1] == commands.instruction(()) + 'go'
        assert focus['line'] == (TYPE if text == TYPE else None)
        assert ordinary['line'] == (None if text == TYPE else text)
        assert ordinary['unsupported'] == (text == TYPE)
        assert focus.keys() == ordinary.keys()
        assert focus['generation_sha256'] == ordinary['generation_sha256']
