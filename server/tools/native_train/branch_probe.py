"""Reproduce branch controls offline on single-threaded CPU with synthetic media and random Qwen3 + LoRA."""

import argparse
from contextlib import nullcontext
import os
from pathlib import Path
import sys
from types import SimpleNamespace as Obj

if __name__ == '__main__':
    server = Path(__file__).resolve().parents[2]
    sys.path[:0] = [str(server / 'src'), str(server / 'tools')]
    os.environ.update(CUDA_VISIBLE_DEVICES='', HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1',
                      OMP_NUM_THREADS='1', MKL_NUM_THREADS='1', OPENBLAS_NUM_THREADS='1')

import numpy as np

from native_train.branch_trace import _trace
from native_train.train import prepare
from sd_server.native.layout import Step, WAIT
from sd_server.native.minicpm_encoder import END, LayoutConfig, MiniCPMEncoder


class Tokenizer:
    all_special_ids = [1]
    additional_special_tokens_ids = []
    added_tokens_decoder = {}
    audio_start, audio_end = 'a', 'b'

    def encode(self, text, *, add_special_tokens):
        if text == END:
            return [1]
        if text.startswith('<|im_start|>system'):
            return list(range(4, 74))
        if text.startswith(END):
            return [1, 2, 3, 4, 5]
        if text == WAIT:
            return [10, 11, 12]
        return list(map(ord, text))


class SyntheticEncoder(MiniCPMEncoder):
    def _project(self, wave):
        import torch

        return torch.from_numpy(wave.reshape(-1, 1600)[:, :64].copy()).requires_grad_()


def synthetic_steps(count):
    import torch

    rng = np.random.default_rng(count)
    for i in range(count):
        audio = rng.normal(0, .02, 3200).astype('float32')
        frame = None
        if i in (0, 10, 20):
            vectors = torch.from_numpy(rng.normal(0, .02, (64, 64)).astype('float32')).requires_grad_()
            frame = Obj(size=(2, 2), vectors=vectors)
        yield Step(audio, frame, ('ok',) if i in (11, 21) else ()), 'click 2,3' if i in (9, count - 1) else WAIT


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination', type=Path)
    parser.add_argument('--dtype', choices=('float32', 'bfloat16'), default='bfloat16')
    parser.add_argument('--attention', choices=('sdpa', 'math', 'eager'), default='sdpa')
    args = parser.parse_args()

    import torch
    from torch.nn.attention import SDPBackend, sdpa_kernel
    import transformers

    if transformers.__version__ != '4.51.0':
        parser.error('requires transformers 4.51.0')
    torch.set_num_threads(1)
    torch.set_num_interop_threads(1)
    torch.use_deterministic_algorithms(True)
    torch.manual_seed(22)
    config = transformers.Qwen3Config(vocab_size=256, hidden_size=64, intermediate_size=128,
        num_hidden_layers=4, num_attention_heads=4, num_key_value_heads=1, head_dim=128, eos_token_id=1,
        rope_theta=1000000, max_position_embeddings=40960, sliding_window=None,
        attn_implementation='eager' if args.attention == 'eager' else 'sdpa')
    model = torch.nn.Module()
    model.llm = transformers.Qwen3ForCausalLM(config).to(getattr(torch, args.dtype))
    adapters = prepare(model, rank=4)
    with torch.no_grad():
        for name, parameter in adapters.named_parameters():
            if 'lora_B' in name:
                parameter.normal_(0, .001)
    model.eval()
    model.apm = Obj(conv1=Obj(stride=(1,), weight=Obj(device='cpu')), conv2=Obj(stride=(2,)),
                    embed_positions=Obj(weight=Obj(shape=(1500,))))
    model.config = Obj(audio_pool_step=5)
    model.get_vision_embedding = lambda frame: [[frame.vectors]]
    processor = Obj(tokenizer=Tokenizer(), audio_processor=Obj(hop_length=160),
                    process_image=lambda frame, **kw: Obj(to=lambda device: frame),
                    image_processor=Obj(unk_token='?', image_feature_size=2,
                                        get_slice_image_placeholder=lambda *a, **kw: 'i??j'))
    layout = LayoutConfig(layout='segments')
    with sdpa_kernel(SDPBackend.MATH) if args.attention == 'math' else nullcontext():
        _trace(model, layout, [24, 30], args.destination, lambda: SyntheticEncoder(model, processor, layout),
               synthetic_steps)


if __name__ == '__main__':
    main()
