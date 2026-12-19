import hashlib
from unittest.mock import patch

from PIL import Image

from .commands import DESKTOP, FOCUS, decode, generation_sha256

TTS_END = '<|tts_eos|>'
END = ('<|im_end|>', '<|endoftext|>')


def answer(tokenizer, ids, budget, *, parse=decode):
    eos = {tokenizer.convert_tokens_to_ids(x) for x in END}
    separator = tokenizer.convert_tokens_to_ids(TTS_END)
    if None in eos or len(eos) != 2 or separator is None or separator in eos:
        raise RuntimeError('unexpected MiniCPM special tokens')
    stats = dict(generation_sha256=generation_sha256(ids), new_tokens=len(ids), max_new_tokens=budget,
                 truncated=True, stop_reason='length' if len(ids) == budget else 'no_eos', tts_separator=False)
    if not ids or ids[-1] not in eos:
        return {**decode(''), **stats}
    body = ids[:-1]
    stats.update(truncated=False, stop_reason='eos')
    text = tokenizer.decode(body, skip_special_tokens=False, clean_up_tokenization_spaces=False)
    tail = body[-1:] == [separator] and body.count(separator) == 1
    if eos.intersection(body) or any(marker in text for marker in END) or (
        (separator in body or TTS_END in text) and not (tail and text.endswith(TTS_END) and text.count(TTS_END) == 1)
    ):
        return {**decode(''), **stats, 'boundary_error': 'invalid_special_token'}
    result = parse(text.removesuffix(TTS_END) if tail else text)
    if tail:
        stats['tts_separator'] = True
        if not result['raw'].strip() and not result['boundary_error']:
            result['boundary_error'] = 'empty_template'
    return {**result, **stats}


def chat(model, tokenizer, *, image, request, history, actions=DESKTOP):
    if actions is FOCUS:
        if not isinstance(request, str) or not request.strip():
            raise ValueError('Expected a complete text request')
        if not isinstance(image, Image.Image) or image.mode != 'RGB' or image.size != (1280, 720):
            raise ValueError('Expected one 1280x720 RGB screenshot')
        if not actions.valid_history(history):
            raise ValueError('Expected only previously executed canonical click/type actions')
        image = Image.frombytes('RGB', image.size, image.tobytes())
    prefix = actions.instruction(history)
    generate = model.llm.generate
    stats = {}

    def measured(**kwargs):
        width = kwargs['inputs_embeds'].shape[-2]
        budget = min(4096, model.llm.config.max_position_embeddings - width)
        if (stats or budget <= 0 or width >= 8192 or kwargs['do_sample'] or kwargs['num_beams'] != 1
                or set(kwargs['eos_token_id']) != {tokenizer.convert_tokens_to_ids(x) for x in END}):
            raise RuntimeError('unexpected MiniCPM decoder or input length')
        kwargs['max_new_tokens'] = budget
        output = generate(**kwargs)
        ids = output.sequences[0].tolist()
        stats.update(input_tokens=width, **answer(tokenizer, ids, budget, parse=actions.decode))
        return output

    # Official chat() strips all ID 0 and cuts at the first TTS delimiter. Only score the original generated IDs.
    with patch.object(model.llm, 'generate', measured), patch.object(model, '_decode_text', lambda *_: ['']):
        _, prompt = model.chat(msgs=[{'role': 'user', 'content': [image, prefix, request]}], tokenizer=tokenizer,
                               do_sample=False, num_beams=1, max_new_tokens=4096, max_inp_length=8192,
                               enable_thinking=True, use_tts_template=True, generate_audio=False, return_prompt=True)
    payload = request if isinstance(request, str) else '<audio>./</audio>'
    suffix = f'<image>./</image>\n{prefix}\n{payload}<|im_end|>\n<|im_start|>assistant\n<|tts_bos|>'
    if not stats or not prompt.endswith(suffix):
        raise RuntimeError('unexpected MiniCPM prompt template or missing decoder result')
    template = prompt[:-len(suffix)] + suffix.replace(payload, '<request>')
    return dict(**stats, enable_thinking=True, use_tts_template=True, do_sample=False, num_beams=1,
                template_sha256=hashlib.sha256(template.encode()).hexdigest())


def _load(model, actions):
    import torch
    from transformers import AutoModel, AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(str(model), local_files_only=True, trust_remote_code=True)
    base = AutoModel.from_pretrained(str(model), local_files_only=True, trust_remote_code=True,
                                    attn_implementation='sdpa', torch_dtype=torch.bfloat16, init_tts=False).eval().cuda()

    @torch.inference_mode()
    def policy(*, image, request, history):
        return chat(base, tokenizer, image=image, request=request, history=history, actions=actions)

    return policy


def factory(model):
    return _load(model, DESKTOP)


def focus_factory(*, model):
    return _load(model, FOCUS)


factory.audio = True
