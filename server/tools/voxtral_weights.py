"""Offline Voxtral acoustic input for Bridge. Use an approved, immutable local snapshot only."""

import hashlib
import json
from pathlib import Path

_REVISION = '8160ae27f7475eb76809dc4ac296817a05fc60e8'
_SHA256 = {
    'config.json': '96582f5809ad179531d47f9f89d76c696058fbdeff608d6611dcb7e076ea7e93',
    'processor_config.json': '5fbc4247e0b3b72c1b501b872c4fd6432b1f0fcc1939dcdf1fa5142c6d2ce070',
    'model.safetensors': 'e745e4902df6a4c48f29f2f8dc1f6d0fb4cc73c7156bc45923451a5bcdfcd1d6',
}
_PREFIX = 'audio_tower.'


def _tower_state(source, targets):
    keys = {key.removeprefix(_PREFIX) for key in source.keys() if key.startswith(_PREFIX)}
    if keys != targets.keys():
        missing, extra = sorted(targets.keys() - keys), sorted(keys - targets.keys())
        raise ValueError(f'acoustic keys: missing {missing}, extra {extra}')
    for key, target in targets.items():
        spec = source.get_slice(_PREFIX + key)
        if spec.get_dtype() != 'BF16' or tuple(spec.get_shape()) != tuple(target.shape):
            raise ValueError(f'expected BF16 {tuple(target.shape)} for {_PREFIX}{key}')
    return {key: source.get_tensor(_PREFIX + key) for key in targets}


def load_voxtral(snapshot: str | Path):
    """Return the feature extractor and frozen CPU BF16 encoder, not a transcription model."""
    root = Path(snapshot)
    for name, digest in _SHA256.items():
        with (root / name).open('rb') as file:
            if hashlib.file_digest(file, 'sha256').hexdigest() != digest:
                raise ValueError(f'unexpected {name} for Voxtral {_REVISION}')

    import torch
    from safetensors import safe_open
    from transformers import __version__
    from transformers.models.voxtral_realtime.configuration_voxtral_realtime import VoxtralRealtimeEncoderConfig
    from transformers.models.voxtral_realtime.feature_extraction_voxtral_realtime import VoxtralRealtimeFeatureExtractor
    from transformers.models.voxtral_realtime.modeling_voxtral_realtime import (
        VoxtralRealtimeEncoder, VoxtralRealtimeRotaryEmbedding,
    )

    if __version__ != '5.17.0':
        raise RuntimeError('expected Transformers 5.17.0')
    model = json.loads((root / 'config.json').read_bytes())
    processor = json.loads((root / 'processor_config.json').read_bytes())
    frontend = VoxtralRealtimeFeatureExtractor.from_dict(processor['feature_extractor'])
    config = VoxtralRealtimeEncoderConfig(**model['audio_config'], dtype=model['dtype'], attn_implementation='eager')
    if config.rope_parameters != {'rope_type': 'default', 'rope_theta': 1_000_000.0}:
        raise ValueError('unexpected Voxtral rotary configuration')

    with torch.device('meta'):
        encoder = VoxtralRealtimeEncoder(config)
    with safe_open(root / 'model.safetensors', framework='pt', device='cpu') as source:
        encoder.load_state_dict(_tower_state(source, encoder.state_dict()), strict=True, assign=True)
    # Both rotary buffers are non-persistent: even a strict parameter load leaves them on meta.
    with torch.device('cpu'):
        encoder.rotary_emb = VoxtralRealtimeRotaryEmbedding(config)
    if any(p.device.type != 'cpu' or p.dtype != torch.bfloat16 for p in encoder.parameters()):
        raise RuntimeError('incomplete BF16 acoustic encoder')
    rope = encoder.rotary_emb
    for freq in (rope.inv_freq, rope.original_inv_freq):
        if (freq.device.type != 'cpu' or freq.dtype != torch.float32 or freq.shape != (config.head_dim // 2,)
                or not torch.isfinite(freq).all()):
            raise RuntimeError('invalid acoustic rotary buffer')
    return frontend, encoder.eval().requires_grad_(False)
