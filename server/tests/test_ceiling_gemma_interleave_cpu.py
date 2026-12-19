"""Optional CPU-only research tests; local metadata and random weights, no task data."""

import json
import os
import unittest
from contextlib import contextmanager
from copy import deepcopy
from hashlib import sha256
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from PIL import Image

from ceiling.gemma_interleave import Interleave
from ceiling.gemma_prefix import _READOUT
from sd_server.native.layout import WAIT, Step


@contextmanager
def capture(net):
    import torch

    sdpa = torch.nn.functional.scaled_dot_product_attention
    trace = SimpleNamespace(rows=[[], []], hidden=[], frames=[], spans=[], offsets=[[], []])
    layer = 0

    def begin(module, args, kwargs):
        nonlocal layer
        layer = 0
        pos = kwargs['position_ids'][0]
        trace.spans.append((int(pos[0]), len(pos)))

    def attention(q, k, v, *args, **kwargs):
        nonlocal layer
        start, length = trace.spans[-1]
        offset = start + length - k.shape[-2]
        mask = kwargs['attn_mask'][0, 0]
        assert mask.dtype == torch.bool and not kwargs['is_causal'] and mask.shape == (length, k.shape[-2])
        trace.offsets[layer].append(offset)
        for block in mask.split(64):
            absolute = np.zeros((len(block), 4096), dtype=bool)
            absolute[:, offset:start + length] = block.numpy()
            trace.rows[layer].extend(sha256(row).digest() for row in np.packbits(absolute, axis=1))
        layer += 1
        return sdpa(q, k, v, *args, **kwargs)

    def language(module, args, kwargs, out):
        assert layer == 2
        trace.hidden.append(out.last_hidden_state[0].clone())

    def decoder(module, args, kwargs, out):
        if 'input_features' in kwargs:
            trace.frames.append(kwargs['input_features'][kwargs['input_features_mask']].clone())
        trace.scores = out.logits[0, -1].clone()

    lm = net.model.language_model
    with lm.register_forward_pre_hook(begin, with_kwargs=True), lm.register_forward_hook(language, with_kwargs=True), \
            net.register_forward_hook(decoder, with_kwargs=True), patch.object(torch.nn.functional, 'scaled_dot_product_attention', attention):
        yield trace


@unittest.skipUnless(os.environ.get('OD_GEMMA_PROCESSOR'), 'requires pinned offline Unified metadata')
class InterleaveCPU(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import test_ceiling_gemma_prefix_cpu as fixture

        fixture.UnifiedCPU.setUpClass.__func__(cls)
        cls.tok = cls.processor.tokenizer
        cls.neutral, = cls.tok.encode('.', add_special_tokens=False)
        cls.new = Image.new('RGB', cls.photo.size, (232, 59, 27))

    def kernel(self, **kwargs):
        return Interleave(self.processor, self.net, **kwargs)

    def reply(self, kernel, line, end=106):
        seq = self.tok.encode(line, add_special_tokens=False) + [end]
        with patch.object(kernel, '_pick', side_effect=seq):
            return kernel.read()

    def reference(self, text, photos, waves, *, budget=1120, pending=0):
        import torch

        with torch.inference_mode():
            b = dict(self.processor(text=self.tok.bos_token + text + _READOUT, images=[photos], audio=waves,
                                    sampling_rate=16000, add_special_tokens=False, return_tensors='pt',
                                    truncation=False, images_kwargs={'max_soft_tokens': budget}))
            self.assertTrue(b.pop('attention_mask').all())
            if pending:
                cut = b['input_ids'][0].tolist().index(258883) + 1
                for key, token in (('input_ids', self.neutral), ('mm_token_type_ids', 0)):
                    t = b[key]
                    b[key] = torch.cat((t[:, :cut], t.new_full((1, pending), token), t[:, cut:]), 1)
            kinds = b['mm_token_type_ids']
            pos = torch.arange(kinds.shape[1])[None]
            cfg = deepcopy(self.net.config)
            cfg.text_config._attn_implementation = 'eager'
            masks = self.net.create_masks_for_generate(cfg, torch.empty(1, kinds.shape[1], 0), torch.ones_like(kinds),
                                                        None, pos, kinds, is_first_iteration=True)
            for key in masks:
                masks[key] = masks[key].eq(0)
            with capture(self.net) as result:
                self.net(**b, attention_mask=masks, position_ids=pos, use_cache=False, logits_to_keep=1, return_dict=True)
            return result

    def equivalent(self, actual, full):
        import torch

        start = actual.spans[0][0]
        for layer in range(2):
            self.assertTrue(actual.rows[layer] == full.rows[layer][start:])
        h = torch.cat(actual.hidden)
        torch.testing.assert_close(h, full.hidden[0][start:], rtol=0, atol=1e-5)
        torch.testing.assert_close(actual.scores, full.scores, rtol=0, atol=1e-5)

    def test_cross_window_whole_images_and_clean_rollback(self):
        import torch

        p = self.kernel()
        first = self.wave[:3200]
        second = (((np.arange(3200)*37+11) % 257)-128).astype(np.float32)/256
        p.observe(Step(first, self.photo))
        with capture(self.net) as continued, patch.object(p, '_pick', side_effect=[self.neutral]*4+[106]):
            self.assertTrue(p.advance())
            anchor = p._anchor.cache
            frozen = [(layer.keys.clone(), layer.values.clone(), layer.get_seq_length()) for layer in anchor.layers]
            for _ in range(3):
                self.assertTrue(p.advance())
            p.observe(Step(second, self.new))
            self.assertEqual(p.read().status, 'invalid')
        self.assertIsNone(p._work)
        self.assertEqual(continued.spans[-4:], [(1114, 1102), (2216, 6), (2222, 1), (2223, 9)])
        self.assertEqual(continued.offsets[0][-4:], [91, 1193, 1199, 1200])
        self.assertFalse(any(continued.offsets[1]))
        self.assertEqual([layer.keys.shape[-2] for layer in anchor.layers], [1023, 1109])
        for layer, (key, value, length) in zip(anchor.layers, frozen, strict=True):
            self.assertEqual(layer.get_seq_length(), length)
            self.assertTrue(torch.equal(key, layer.keys) and torch.equal(value, layer.values))
        text = (self.processor.image_token + self.processor.audio_token)*2
        photos, waves = [self.photo, self.new], [first, second]
        self.equivalent(continued, self.reference(text, photos, waves, pending=4))
        with capture(self.net) as replay, patch.object(p, '_pick', return_value=106):
            p.read()
        self.assertEqual(replay.spans[:2], [(1109, 1), (1110, 1102)])
        self.assertEqual(replay.offsets[0][:2], [86, 87])
        self.equivalent(replay, self.reference(text, photos, waves))

    def test_wait_reopens_partial_frame_then_feedback_seals_it(self):
        import torch

        p = self.kernel(image_tokens=70)
        p.observe(Step(self.wave[:3201], self.photo))
        with patch.object(p, '_pick', return_value=self.neutral):
            self.assertTrue(p.advance())
        suffix = self.wave[3201:3840].copy()
        p.observe(Step(suffix))
        suffix.fill(0)
        self.assertEqual(self.reply(p, WAIT).status, 'wait')
        self.assertIsNone(p._work)
        results = ('applied', '<|audio|>')
        p.observe(Step(self.wave[3840:], results=results))
        with capture(self.net) as actual, patch.object(p, '_pick', return_value=1):
            p.read()
        self.assertEqual([len(x) for x in actual.frames], [1, 1])
        self.assertTrue(torch.equal(actual.frames[0][0], torch.from_numpy(self.wave[3200:3840])))
        self.assertEqual(actual.frames[1][0, 0], self.wave[-1])
        self.assertFalse(actual.frames[1][0, 1:].any())
        data = json.dumps(results).replace('<', '\\u003c').replace('>', '\\u003e')
        text = self.processor.image_token + self.processor.audio_token + f'\nResults: {data}\n' + self.processor.audio_token
        self.equivalent(actual, self.reference(text, [self.photo], [self.wave[:3840], self.wave[3840:]], budget=70))
        p.observe(Step(self.wave[:639]))
        with capture(self.net) as resumed, patch.object(p, '_pick', return_value=106):
            p.read()
        self.assertEqual([len(x) for x in resumed.frames], [1])
        self.assertTrue(torch.equal(resumed.frames[0][0], torch.from_numpy(np.r_[self.wave[-1:], self.wave[:639]])))

    def test_feedback_screen_and_new_waves_during_private_step(self):
        p = self.kernel(image_tokens=70)
        p.observe(Step(self.wave[:3201], self.photo))
        results = ('received', 'updated')
        with capture(self.net) as actual, patch.object(p, '_pick', side_effect=[self.neutral, 106]):
            self.assertTrue(p.advance())
            p.observe(Step(self.wave[3201:3202], self.new, results))
            p.observe(Step(self.wave[3202:3840]))
            p.observe(Step(self.wave[3840:]))
            self.assertEqual(p.read().status, 'invalid')
        self.assertEqual([len(x) for x in actual.frames], [5, 1, 1])
        media = self.processor.image_token + self.processor.audio_token
        text = media + f'\nResults: {json.dumps(results)}\n' + media
        self.equivalent(actual, self.reference(text, [self.photo, self.new],
                                               [self.wave[:3201], self.wave[3201:]], budget=70, pending=1))

    def test_audio_segment_boundary_and_incomplete_answer(self):
        p = self.kernel(image_tokens=70, max_new_tokens=2)
        wave = np.linspace(-.25, .5, 480001, dtype=np.float32)
        p.observe(Step(wave[:479999], self.photo))
        p.observe(Step(wave[479999:]))
        with capture(self.net) as actual, patch.object(p, '_pick', return_value=106):
            p.read()
        self.assertEqual([len(x) for x in actual.frames], [749, 1, 1])
        text = self.processor.image_token + self.processor.audio_token*2
        self.equivalent(actual, self.reference(text, [self.photo], [wave[:-1], wave[-1:]], budget=70))
        with patch.object(p, '_pick', return_value=self.neutral):
            ticket = p.read()
        self.assertEqual(ticket.status, 'invalid')
        self.assertIsNone(p.take(ticket))

    def test_current_candidate_only_once_and_never_cross_episode(self):
        a, b = self.kernel(image_tokens=70), self.kernel(image_tokens=70)
        for p in (a, b):
            p.observe(Step(self.wave[:640], self.photo))
        old = self.reply(a, 'finish')
        self.assertEqual(old.status, 'candidate')
        self.assertIsNone(b.take(old))
        a.observe(Step(self.wave[640:641]))
        self.assertIsNone(a.take(old))
        current = self.reply(a, 'click 3,20', end=1)
        self.assertIsNone(a.take(old))
        self.assertEqual(a.take(current), 'click 3,20')
        self.assertIsNone(a.take(current))
        second = self.reply(b, 'finish')
        b.interrupt()
        self.assertIsNone(b.take(second))
        self.assertEqual(self.reply(a, 'finish', end=50).status, 'invalid')
        self.assertEqual(self.reply(a, 'click 3,20\nfinish').status, 'invalid')

    def test_mid_forward_receipt_revokes_readout_and_interrupt_discards_work(self):
        p = self.kernel(image_tokens=70)
        p.observe(Step(self.wave[:640], self.photo))
        with patch.object(p, '_pick', return_value=self.neutral):
            self.assertTrue(p.advance())
        with self.net.register_forward_hook(lambda *_: p.observe(Step(self.wave[640:1280]))):
            self.assertEqual(self.reply(p, 'finish').status, 'stale')
        self.assertIsNotNone(p._work)
        with self.net.register_forward_hook(lambda *_: p.interrupt()):
            self.assertEqual(self.reply(p, 'finish').status, 'interrupted')
        self.assertIsNone(p._work)
        with capture(self.net) as restored, patch.object(p, '_pick', return_value=1):
            p.read()
        self.assertEqual([len(x) for x in restored.frames], [1])
        self.equivalent(restored, self.reference(self.processor.image_token+self.processor.audio_token,
                                                 [self.photo], [self.wave[:1280]], budget=70))

    def test_model_selects_private_step_without_decoding(self):
        p = self.kernel(image_tokens=70)
        p.observe(Step(self.wave[:640], self.photo))
        self.assertEqual(self.reply(p, WAIT).status, 'wait')
        with patch.object(self.tok, 'decode', side_effect=AssertionError), patch.object(p, '_pick', wraps=p._pick) as pick:
            self.assertTrue(p.advance())
            self.assertEqual(pick.call_count, 1)
        self.assertEqual(p._work.kinds.shape[1], p._anchor.kinds.shape[1]+2)

    def test_bad_media_context_and_model_failure_fail_closed(self):
        p = self.kernel(image_tokens=70)
        p.observe(Step(self.wave[:640], self.photo))
        ticket = self.reply(p, 'finish')
        with self.assertRaises(ValueError):
            p.observe(Step(np.array([np.nan], np.float32)))
        self.assertIsNone(p.take(ticket))
        with self.assertRaises(RuntimeError):
            p.read()
        limited = self.kernel(context=64, image_tokens=70)
        limited.observe(Step(self.wave, self.photo))
        with self.assertRaisesRegex(ValueError, 'context limit'):
            limited.advance()
        with self.assertRaises(RuntimeError):
            limited.read()
        broken = self.kernel(image_tokens=70)
        broken.observe(Step(self.wave, self.photo))

        def corrupt(module, args, out):
            out.logits.fill_(float('nan'))

        with self.net.register_forward_hook(corrupt), self.assertRaises(FloatingPointError):
            broken.read()
        with self.assertRaises(RuntimeError):
            broken.advance()
