"""Opt in with OD_VOXTRAL_RANDOM_CPU=1 in a verified offline Transformers 5.17.0 CPU environment.

This checks synthetic PCM and a random encoder only. No pretrained weights, speech
recognition, model quality or end-to-end latency are evaluated.
"""

import os
import unittest

import numpy as np

from voxtral_stream import VoxtralStream


@unittest.skipUnless(os.environ.get('OD_VOXTRAL_RANDOM_CPU') == '1', 'opt-in random acoustic tower')
class VoxtralCPU(unittest.TestCase):
    def test_stream_against_the_uncached_encoder(self):
        import torch
        from transformers.models.voxtral_realtime.configuration_voxtral_realtime import VoxtralRealtimeEncoderConfig
        from transformers.models.voxtral_realtime.feature_extraction_voxtral_realtime import VoxtralRealtimeFeatureExtractor
        from transformers.models.voxtral_realtime.modeling_voxtral_realtime import VoxtralRealtimeEncoder

        self.assertEqual(torch.get_num_threads(), 1)
        with torch.random.fork_rng(devices=[]), torch.device('cpu'), torch.inference_mode():
            torch.random.default_generator.manual_seed(261220)
            config = VoxtralRealtimeEncoderConfig(hidden_size=16, num_hidden_layers=2, num_attention_heads=2,
                head_dim=8, intermediate_size=32, sliding_window=750, attn_implementation='eager',
                rope_parameters={'rope_type': 'default', 'rope_theta': 10000.0})
            encoder = VoxtralRealtimeEncoder(config).eval()
            frontend = VoxtralRealtimeFeatureExtractor()
            t = np.arange(266440) / 16000
            wave = (0.12*np.sin(2*np.pi*(223*t+47*t*t)) + 0.06*np.sin(2*np.pi*761*t)
                    + np.random.default_rng(12731).uniform(-0.065, 0.065, len(t))).astype(np.float32)

            def features(pcm, center=True):
                return frontend(pcm, sampling_rate=16000, center=center, padding=False,
                                truncation=False, return_tensors='pt').input_features

            mel = features(wave)[..., :1664].contiguous()
            expected = encoder(input_features=mel, use_cache=False, use_padding_cache=False).last_hidden_state[0]
            self.assertEqual(expected.shape, (832, 16))
            cuts = [0, 201, 359, 360, 360, 8960, 9000, 9160, 10280, 10440, 239720, 240000, 240040, 240360]
            for arrivals in ([], cuts, [9000, *range(10440, len(wave), 1280)]):
                stream = VoxtralStream(frontend, encoder)
                start = emitted = 0
                for end in [*arrivals, len(wave)]:
                    batch = stream.push(wave[start:end])
                    ends = range(360, end + 1, 320)
                    self.assertEqual(batch.sample_ends, ends[emitted:])
                    self.assertEqual(batch.held_samples, end - (ends[-1] if ends else 0))
                    np.testing.assert_allclose(batch.states, expected[emitted:len(ends)].numpy(), rtol=0, atol=2e-5)
                    start, emitted = end, len(ends)
                self.assertEqual(stream._kv.get_seq_length(), 832)
                for layer in stream._kv.layers:
                    self.assertEqual(layer.keys.shape[-2], 749)
                    self.assertEqual(layer.get_mask_sizes(1), (750, 83))

            # Processor geometry with six delay tokens and eight mel frames per token, excluding tokenizer padding.
            torch.testing.assert_close(features(wave[:9000]), mel[..., :56])
            packet = wave[8760:10440].copy()
            next_mel = features(packet, False)
            torch.testing.assert_close(next_mel, mel[..., 56:64])
            self.assertEqual(features(packet[:-160], False).shape[-1], 7)
            packet[-160:] = 0.8
            self.assertTrue(torch.equal(features(packet, False), next_mel))
            self.assertFalse(torch.allclose(features(wave[:8960])[..., -1], mel[..., 55]))

            changed = wave.copy()
            changed[240040:] = 0.8
            other = encoder(input_features=features(changed)[..., :1664].contiguous(),
                            use_cache=False, use_padding_cache=False).last_hidden_state[0]
            self.assertTrue(torch.equal(other[:750], expected[:750]))
            self.assertFalse(torch.allclose(other[750], expected[750]))

            for split, keep_kv, keep_conv in [(56, True, False), (56, False, True), (57, True, True)]:
                first = encoder(input_features=mel[..., :split], use_cache=True, use_padding_cache=True)
                more = encoder(input_features=mel[..., split:], use_cache=keep_kv, use_padding_cache=keep_conv,
                               past_key_values=first.past_key_values if keep_kv else None,
                               padding_cache=first.padding_cache if keep_conv else None)
                self.assertEqual(first.last_hidden_state.shape[1] + more.last_hidden_state.shape[1], 832 - split % 2)
                self.assertFalse(torch.allclose(more.last_hidden_state[0, 0], expected[28], atol=2e-5, rtol=0))
