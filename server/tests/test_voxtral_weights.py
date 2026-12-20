"""Local fixtures only. OD_VOXTRAL_WEIGHTS_CPU=1 opts into the tiny random encoder test."""

import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

import voxtral_weights as weights


class VoxtralWeights(unittest.TestCase):
    def test_each_complete_file_must_match_before_model_imports(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            files = {'config.json': b'config', 'processor_config.json': b'processor',
                     'model.safetensors': b'header' + bytes(300000)}
            pins = {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}
            for name, data in files.items():
                (root / name).write_bytes(data)
            with patch.object(weights, '_SHA256', pins):
                for name, data in files.items():
                    with self.subTest(name=name):
                        (root / name).write_bytes(data[:-1] + b'!')
                        with self.assertRaisesRegex(ValueError, name):
                            weights.load_voxtral(root)
                        (root / name).write_bytes(data)

    def setUp(self):
        self.targets = {f'layers.{i}.self_attn.{p}_proj.weight': SimpleNamespace(shape=(4, 2))
                        for i in (2, 10) for p in ('q', 'k')}
        self.names = ['audio_tower.' + key for key in self.targets]
        self.source = Mock()
        self.source.keys.return_value = ['language_model.model.norm.weight', *reversed(self.names),
                                         'multi_modal_projector.linear_1.weight']
        self.source.get_slice.return_value.get_shape.return_value = [4, 2]
        self.source.get_slice.return_value.get_dtype.return_value = 'BF16'
        self.source.get_tensor.side_effect = lambda key: key

    def test_only_named_acoustic_tensors_are_read_once(self):
        state = weights._tower_state(self.source, self.targets)
        self.assertEqual(state, {key: 'audio_tower.' + key for key in self.targets})
        for method in (self.source.get_slice, self.source.get_tensor):
            self.assertCountEqual(method.call_args_list, [call(name) for name in self.names])

    def test_reject_missing_extra_or_relabelled_keys_before_reading(self):
        for names in (self.names[:-1], [*self.names, 'audio_tower.extra'],
                      [*self.names[:-1], 'model.' + self.names[-1]], [*self.names[:-1], 'audio_tower.wrong']):
            self.source.keys.return_value = names
            with self.assertRaisesRegex(ValueError, 'acoustic keys'):
                weights._tower_state(self.source, self.targets)
        self.source.get_tensor.assert_not_called()

    def test_validate_all_shapes_and_dtypes_before_reading(self):
        for shape, dtype in (([2, 4], 'BF16'), ([4, 2], 'F16')):
            bad = Mock()
            bad.get_shape.return_value, bad.get_dtype.return_value = shape, dtype
            self.source.get_slice.side_effect = [self.source.get_slice.return_value] * 3 + [bad]
            with self.assertRaisesRegex(ValueError, 'layers.10.self_attn.k_proj'):
                weights._tower_state(self.source, self.targets)
        self.source.get_tensor.assert_not_called()


@unittest.skipUnless(os.environ.get('OD_VOXTRAL_WEIGHTS_CPU') == '1', 'opt-in tiny BF16 roundtrip')
class VoxtralWeightsCPU(unittest.TestCase):
    def test_tiny_encoder_roundtrip(self):
        import torch
        from safetensors.torch import save_file
        from transformers.models.voxtral_realtime.configuration_voxtral_realtime import VoxtralRealtimeEncoderConfig
        from transformers.models.voxtral_realtime.modeling_voxtral_realtime import VoxtralRealtimeEncoder

        self.assertEqual(torch.get_num_threads(), 1)
        self.assertEqual(torch.get_default_device().type, 'cpu')
        audio = dict(model_type='voxtral_realtime_encoder', hidden_size=16, num_hidden_layers=2,
                     num_attention_heads=2, num_key_value_heads=2, head_dim=8, intermediate_size=32,
                     sliding_window=750, num_mel_bins=128, rope_parameters={'rope_type': 'default', 'rope_theta': 1_000_000.0})
        with tempfile.TemporaryDirectory() as tmp, torch.random.fork_rng(devices=[]):
            root = Path(tmp)
            torch.random.default_generator.manual_seed(261220)
            config = VoxtralRealtimeEncoderConfig(**audio, attn_implementation='eager')
            reference = VoxtralRealtimeEncoder(config).eval()
            self.assertEqual(sum(p.numel() for p in reference.parameters()), 12272)
            expected = {k: t.bfloat16() for k, t in reference.state_dict().items()}
            reference.load_state_dict(expected, strict=True)
            tensors = {'audio_tower.' + k: t for k, t in expected.items()}
            tensors['language_model.model.norm.weight'] = torch.zeros(1, dtype=torch.bfloat16)
            tensors['multi_modal_projector.linear_1.weight'] = torch.ones(1, dtype=torch.bfloat16)
            save_file(tensors, str(root / 'model.safetensors'))
            (root / 'config.json').write_text(json.dumps(dict(audio_config=audio, dtype='bfloat16')))
            (root / 'processor_config.json').write_text(json.dumps({'feature_extractor': {'global_log_mel_max': 1.75}}))
            pins = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in root.iterdir()}
            with patch.object(weights, '_SHA256', pins):
                frontend, encoder = weights.load_voxtral(root)
            self.assertEqual(frontend.global_log_mel_max, 1.75)
            self.assertFalse(encoder.training or any(p.requires_grad for p in encoder.parameters()))
            self.assertEqual(encoder.state_dict().keys(), expected.keys())
            for key, value in encoder.state_dict().items():
                torch.testing.assert_close(value, expected[key], atol=0, rtol=0)
            for key, value in encoder.named_buffers():
                torch.testing.assert_close(value, reference.get_buffer(key), atol=0, rtol=0)
            features = torch.randn(1, 128, 16)
            with torch.inference_mode():
                out = encoder.float()(input_features=features, use_cache=False).last_hidden_state
                target = reference(input_features=features, use_cache=False).last_hidden_state
                torch.testing.assert_close(out, target, atol=0, rtol=0)
