from functools import wraps
from unittest.mock import patch

from .commands import decode, instruction


def chat(model, tokenizer, *, image, request, history):
    prefix = instruction(history)
    content = [image, prefix + request] if isinstance(request, str) else [image, prefix, request]
    generate = model.llm.generate
    stats = {}

    # chat() may choose beam search when sampling=False. Keep its multimodal formatting,
    # but pin the actual decoder and count generated IDs before special tokens are stripped.
    @wraps(generate)
    def measured(*args, **kwargs):
        ids = kwargs.get('input_ids')
        if ids is None and args:
            ids = args[0]
        embedded = kwargs.get('inputs_embeds')
        width = embedded.shape[-2] if embedded is not None else ids.shape[-1]
        budget = min(4096, model.llm.config.max_position_embeddings - width)
        if stats or budget <= 0:
            raise RuntimeError('unexpected MiniCPM generation count or context overflow')
        kwargs.update(do_sample=False, num_beams=1, max_new_tokens=budget)
        output = generate(*args, **kwargs)
        sequence = getattr(output, 'sequences', output)[0]
        count = len(sequence) - (ids.shape[-1] if ids is not None else 0)
        eos = kwargs.get('eos_token_id', tokenizer.eos_token_id)
        ended = bool(count and int(sequence[-1]) in (eos if isinstance(eos, (tuple, list)) else [eos]))
        stats.update(input_tokens=width, new_tokens=count, max_new_tokens=budget, truncated=count >= budget and not ended,
                     stop_reason='eos' if ended else 'length' if count >= budget else 'other')
        return output

    with patch.object(model.llm, 'generate', measured):
        raw = model.chat(msgs=[{'role': 'user', 'content': content}], tokenizer=tokenizer,
                         sampling=False, max_new_tokens=4096, use_tts_template=False, generate_audio=False)
    if not stats or not isinstance(raw, str):
        raise RuntimeError('unexpected MiniCPM chat API; no comparable output')
    return {**decode(raw), **stats}


def factory(model):
    import torch
    from transformers import AutoModel, AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(str(model), local_files_only=True, trust_remote_code=True)
    base = AutoModel.from_pretrained(str(model), local_files_only=True, trust_remote_code=True,
                                    attn_implementation='sdpa', torch_dtype=torch.bfloat16, init_tts=False).eval().cuda()

    @torch.inference_mode()
    def policy(**inputs):
        return chat(base, tokenizer, **inputs)

    return policy


factory.audio = True
