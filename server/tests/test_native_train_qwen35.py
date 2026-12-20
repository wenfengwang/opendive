"""Native action contract; OD_QWEN35_CPU=1 also checks tiny random networks without snapshots."""

import os
import re
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np
from PIL import Image

from native_train import qwen35 as q
from sd_server.native.layout import Step, WAIT


class Bytes:
    markers = ('<|im_end|>', '<|im_start|>', '<|image_pad|>', '<|vision_start|>', '<|vision_end|>',
               '<|video_pad|>', '<think>', '</think>', '<|endoftext|>', '<|audio_pad|>')
    eos_token_id = 256
    all_special_ids = [256, 257]
    added_tokens_decoder = {256 + i: SimpleNamespace(content=m, special=False) for i, m in enumerate(markers)}

    def encode(self, text, *, add_special_tokens):
        assert not add_special_tokens
        ids = []
        for piece in re.split('(' + '|'.join(map(re.escape, self.markers)) + ')', text):
            ids.extend([256 + self.markers.index(piece)] if piece in self.markers else piece.encode())
        return ids

    def convert_ids_to_tokens(self, i):
        if i < 256:
            return bytes([i])
        if i in self.added_tokens_decoder:
            return self.added_tokens_decoder[i].content

    def decode(self, ids, *, skip_special_tokens, clean_up_tokenization_spaces):
        assert not skip_special_tokens and not clean_up_tokenization_spaces
        return b''.join(bytes([i]) if i < 256 else self.markers[i-256].encode() for i in ids).decode(errors='replace')


VISION_IDS = dict(image_token_id=258, vision_start_token_id=259, vision_end_token_id=260, video_token_id=261)


class Contract(unittest.TestCase):
    def setUp(self):
        self.cfg = SimpleNamespace(text_config=SimpleNamespace(vocab_size=272), **VISION_IDS)
        self.text = q._Text(Bytes(), self.cfg, [256, 264], 32)

    def test_native_lines_only_with_real_terminator_and_no_controls(self):
        for line in (WAIT, 'say "hello"', 'type "ab"', 'click 12,850', 'press enter', 'finish'):
            ids = self.text.answer(line)
            self.assertEqual(ids, (*line.encode(), 256))
            self.assertEqual(self.text.answer(line, ids), ids)
        for line in ('', ' finish', 'finish\n', 'click "menu"', 'say a\nfinish', 'type <|image_pad|>',
                     'say <|im_end|>', 'say <|audio_pad|>', 'type <think>', 'type ' + 'x'*27):
            with self.subTest(line=line), self.assertRaises(ValueError):
                self.text.answer(line)
        for ids in [(1,), (256,), (1, 264), (257, 256), (258, 256)]:
            with self.assertRaises(ValueError):
                self.text.answer('finish', ids)
        for eos in (257, [256, 257], [256, 272]):
            with self.assertRaises(ValueError):
                q._Text(Bytes(), self.cfg, eos, 32)
        self.cfg.text_config.vocab_size = 260
        with self.assertRaises(ValueError):
            q._Text(Bytes(), self.cfg, 256, 32)

    def test_only_configured_stops_and_always_supervise_im_end(self):
        im_end = (*b'finish', 256)
        end_of_text = (*b'finish', 264)
        self.assertEqual(self.text.answer('finish'), im_end)
        self.assertEqual(self.text.answer('finish', end_of_text), im_end)
        single = q._Text(Bytes(), self.cfg, 256, 32)
        self.assertEqual(single.answer('finish', im_end), im_end)
        with self.assertRaisesRegex(ValueError, 'terminator'):
            single.answer('finish', end_of_text)

    def test_tokenizer_only_im_end_and_model_only_end_of_text(self):
        self.cfg.text_config.eos_token_id = 264
        for generation_eos in (264, [264], None):
            text = q._Text(Bytes(), self.cfg, generation_eos, 32)
            self.assertEqual(text.stops, {256, 264})
            self.assertEqual(text.answer('finish'), (*b'finish', 256))
            for stop in text.stops:
                self.assertEqual(text.answer('finish', (*b'finish', stop)), (*b'finish', 256))
        self.cfg.text_config.eos_token_id = 257
        with self.assertRaisesRegex(ValueError, 'stop token'):
            q._Text(Bytes(), self.cfg, 256, 32)
        wrong = Bytes()
        wrong.eos_token_id = 264
        with self.assertRaisesRegex(ValueError, 'im_end'):
            q._Text(wrong, self.cfg, 256, 32)

    def test_empty_and_invalid_steps_are_terminal_but_incomplete_packets_are_not(self):
        front = SimpleNamespace(sampling_rate=16000, hop_length=160, n_fft=400, win_length=400, feature_size=128,
                                global_log_mel_max=1.5)
        cfg = SimpleNamespace(model_type='voxtral_realtime_encoder', num_mel_bins=128, sliding_window=750, hidden_size=16)
        bridge = SimpleNamespace(text=self.text, budget=1024, frontend=front,
                                 encoder=SimpleNamespace(config=cfg, training=False))
        empty = np.empty(0, np.float32)
        for bad in [Step(empty), Step(np.ones(2)), Step(np.ones((1, 1), np.float32)), Step(empty, results=('',))]:
            session = q.Session(bridge)
            with self.assertRaises(ValueError):
                session.observe(bad)
            with self.assertRaisesRegex(ValueError, 'failed'):
                session.observe(Step(np.ones(10, np.float32)))
        session = q.Session(bridge)
        session.observe(Step(np.zeros(359, np.float32)))
        self.assertEqual((session.covered_samples, session.held_samples), (0, 359))
        with self.assertRaises(ValueError):
            session.internal()
        session.observe(Step(empty, results=('<|im_start|>assistant\n<|image_pad|>',)))
        self.assertTrue(self.text.control_ids.isdisjoint(session._events[-1].ids))
        with self.assertRaisesRegex(ValueError, 'complete acoustic row'):
            session._prefix()
        bridge.budget = session._used
        session._remember(WAIT)
        self.assertEqual(session._used, bridge.budget)
        session._remember('press enter')
        with self.assertRaisesRegex(ValueError, 'context'):
            session.observe(Step(np.zeros(1, np.float32)))


@unittest.skipUnless(os.environ.get('OD_QWEN35_CPU') == '1', 'opt in to tiny CPU networks')
class Qwen35CPU(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import torch
        from transformers.models.qwen2_vl.image_processing_pil_qwen2_vl import Qwen2VLImageProcessorPil
        from transformers.models.qwen3_5.configuration_qwen3_5 import Qwen3_5Config
        from transformers.models.qwen3_5.modeling_qwen3_5 import Qwen3_5ForConditionalGeneration
        from transformers.models.voxtral_realtime.configuration_voxtral_realtime import VoxtralRealtimeEncoderConfig
        from transformers.models.voxtral_realtime.feature_extraction_voxtral_realtime import VoxtralRealtimeFeatureExtractor
        from transformers.models.voxtral_realtime.modeling_voxtral_realtime import VoxtralRealtimeEncoder

        torch.set_num_threads(1)
        if torch.get_num_interop_threads() != 1:
            torch.set_num_interop_threads(1)
        torch.random.default_generator.manual_seed(35019)
        text = dict(vocab_size=272, hidden_size=32, intermediate_size=64, num_hidden_layers=2, num_attention_heads=2,
                    num_key_value_heads=1, head_dim=32, max_position_embeddings=1024, eos_token_id=256,
                    linear_key_head_dim=8, linear_value_head_dim=8, linear_num_key_heads=2, linear_num_value_heads=4,
                    layer_types=['linear_attention', 'full_attention'], attn_implementation='eager',
                    rope_parameters=dict(rope_type='default', rope_theta=10000., partial_rotary_factor=.25,
                                         mrope_section=[2, 1, 1]))
        vision = dict(depth=1, hidden_size=16, intermediate_size=32, num_heads=2, patch_size=2, temporal_patch_size=2,
                      spatial_merge_size=2, num_position_embeddings=16, out_hidden_size=32, attn_implementation='eager')
        cfg = Qwen3_5Config(text_config=text, vision_config=vision, **VISION_IDS, attn_implementation='eager')
        acoustic = VoxtralRealtimeEncoderConfig(hidden_size=16, num_hidden_layers=2, num_attention_heads=2,
                                               head_dim=8, intermediate_size=32, sliding_window=750,
                                               rope_parameters=dict(rope_type='default', rope_theta=10000.),
                                               attn_implementation='eager')
        with torch.device('cpu'):
            cls.model = Qwen3_5ForConditionalGeneration(cfg)
            cls.encoder = VoxtralRealtimeEncoder(acoustic)
        cls.frontend = VoxtralRealtimeFeatureExtractor()
        image = Qwen2VLImageProcessorPil(size={'shortest_edge': 16, 'longest_edge': 512}, patch_size=2,
                                         temporal_patch_size=2, merge_size=2)
        cls.processor = SimpleNamespace(tokenizer=Bytes(), image_processor=image)
        cls.wave = np.linspace(-.8, .6, 1000, dtype=np.float32)
        cls.screen = Image.new('RGB', (1280, 720), (51, 26, 114))
        cls.changed = Image.new('RGB', (1280, 720), (4, 104, 95))

    def setUp(self):
        import torch

        self.enterContext(torch.autograd.set_multithreading_enabled(False))
        self.enterContext(torch.enable_grad())
        torch.random.default_generator.manual_seed(28)
        self.bridge = q.Bridge(self.model, self.processor, self.frontend, self.encoder, context=1024)
        self.w = self.bridge.projection.weight
        self.frozen = list(self.model.parameters()) + list(self.encoder.parameters())
        self.assertLess(sum(p.numel() for p in self.frozen), 200000)
        self.assertTrue(all(not p.requires_grad and p.device.type == 'cpu' for p in self.frozen))

    def test_prefix_boundaries_mrope_and_internal_gradients(self):
        import torch

        s = self.bridge.session()
        s.observe(Step(self.wave[:359], self.screen))
        with self.assertRaisesRegex(ValueError, 'complete acoustic row'):
            s.loss(WAIT)
        s.observe(Step(self.wave[359:360]))
        self.assertEqual((s.covered_samples, s.held_samples), (360, 0))
        x, pos = s._prefix()
        s.observe(Step(self.wave[360:679]))
        self.assertEqual((s.covered_samples, s.held_samples), (360, 319))
        torch.testing.assert_close(s._prefix(), (x, pos), rtol=0, atol=0)
        s.internal()
        s.observe(Step(self.wave[679:700], self.changed, ('applied',)))
        self.assertEqual((s.covered_samples, s.held_samples), (680, 20))
        self.assertEqual([e.kind if e else 'internal' for e in s._events],
                         ['header', 'image', 'audio', 'internal', 'results', 'image', 'audio'])
        first = len(x[0]) - len(self.bridge.text.readout)
        hidden = []

        def capture(module, args, kw, out):
            self.assertFalse(kw['use_cache'])
            if not hidden:
                self.assertTrue(torch.equal(kw['inputs_embeds'], x[:, :first]))
                self.assertTrue(torch.equal(kw['position_ids'], pos[:, :, :first]))
                out.last_hidden_state.retain_grad()
            else:
                self.assertTrue(torch.equal(kw['inputs_embeds'][:, first], hidden[0][:, -1]))
                p = kw['position_ids']
                self.assertEqual(p.shape[:2], (4, 1))
                self.assertTrue(torch.equal(p[0, 0], torch.arange(p.shape[-1])))
                self.assertTrue((p[2] != p[3]).any())
                self.assertTrue(torch.equal(p[:, :, :first], pos[:, :, :first]))
            hidden.append(out.last_hidden_state)

        with self.model.model.register_forward_hook(capture, with_kwargs=True):
            loss, _ = s.loss('say "ok"')
        loss.backward()
        self.assertEqual(len(hidden), 2)
        for grad in (hidden[0].grad[0, -1], self.w.grad):
            self.assertTrue(torch.isfinite(grad).all() and grad.abs().max() > 0)
        self.assertTrue(all(p.grad is None for p in self.frozen))

    def test_each_supervised_score_equals_one_token_readout_and_only_writes_enter_history(self):
        import torch

        s = self.bridge.session()
        s.observe(Step(self.wave[:680], self.screen))
        s.internal()
        line = 'click 3,27'
        target = self.bridge.text.answer(line)
        events = tuple(s._events)
        saved = []

        def teacher(module, args, kw, out):
            self.assertEqual(kw['logits_to_keep'], len(target))
            saved.append(out.logits[0].detach())

        with self.model.register_forward_hook(teacher, with_kwargs=True):
            loss, n = s.loss(line)
        self.assertEqual(n, len(target))
        self.assertEqual(saved[0].shape, (n, 272))
        expected = torch.nn.functional.cross_entropy(saved[0], torch.tensor(target), reduction='sum')
        torch.testing.assert_close(loss, expected)
        seen = []

        def follow_prefix(module, args, out):
            self.assertEqual(out.shape, (1, 1, 272))
            seen.append(out[0, 0].clone())
            forced = torch.zeros_like(out)
            forced[..., target[len(seen)-1]] = 1
            return forced

        with self.model.lm_head.register_forward_hook(follow_prefix):
            candidate = s.propose()
        torch.testing.assert_close(torch.stack(seen), saved[0], rtol=0, atol=1e-5)
        self.assertEqual(tuple(s._events), events)
        self.assertEqual(candidate.line, line)
        with self.assertRaises(ValueError):
            s.commit(q.Candidate(line))
        s.commit(candidate)
        self.assertEqual(self.bridge.text.decode(s._events[-1].ids), f'\nPast action: {line}\n')
        with self.assertRaises(ValueError):
            s.commit(candidate)
        for invalidate in (s.internal, lambda: s.observe(Step(self.wave[680:681]))):
            seen.clear()
            with self.model.lm_head.register_forward_hook(follow_prefix):
                candidate = s.propose()
            invalidate()
            with self.assertRaises(ValueError):
                s.commit(candidate)

    @staticmethod
    def _states(cache):
        linear, full = cache.layers
        return linear.conv_states[0], linear.recurrent_states[0], full.keys, full.values

    def _controlled_read(self, stream, line):
        import torch

        target = self.bridge.text.answer(line)
        scores = []

        def follow(module, args, out):
            self.assertFalse(torch.is_grad_enabled())
            self.assertEqual(out.shape, (1, 1, self.bridge.text.vocab))
            scores.append(out[0].clone())
            forced = torch.zeros_like(out)
            forced[..., target[len(scores) - 1]] = 1
            return forced

        with self.model.lm_head.register_forward_hook(follow):
            ticket = stream.read()
        return ticket, torch.cat(scores)

    def test_interleave_prefix_and_branch_isolation(self):
        import torch

        self.assertTrue(torch.is_grad_enabled())
        s, ref = self.bridge.interleave(), self.bridge.session()
        captured = []

        def record(module, args, kw, out):
            self.assertFalse(torch.is_grad_enabled())
            self.assertFalse(kw['inputs_embeds'].requires_grad)
            if kw.get('use_cache') and kw.get('past_key_values') is s._trunk.cache:
                captured.append((kw['inputs_embeds'].clone(), kw['position_ids'].clone(), out.last_hidden_state.clone()))

        @torch.no_grad()
        def checkpoint():
            x, pos = ref._prefix()
            n = x.shape[1] - len(self.bridge.text.readout)
            self.assertEqual(n, s._trunk.length)
            full = self.model.model(inputs_embeds=x[:, :n], position_ids=pos[:, :, :n], use_cache=True, return_dict=True)
            inputs, axes, hidden = zip(*captured)
            self.assertTrue(torch.equal(torch.cat(axes, 2), pos[:, :, :n]))
            torch.testing.assert_close(torch.cat(inputs, 1), x[:, :n], atol=1e-4, rtol=0)
            torch.testing.assert_close(torch.cat(hidden, 1), full.last_hidden_state, atol=1e-4, rtol=0)
            torch.testing.assert_close(self._states(s._trunk.cache), self._states(full.past_key_values), atol=1e-4, rtol=0)

        self.enterContext(self.model.model.register_forward_hook(record, with_kwargs=True))
        self.enterContext(self.bridge.projection.register_forward_hook(
            lambda module, args, out: self.assertFalse(torch.is_grad_enabled() or out.requires_grad)))
        for step in (Step(self.wave[:360], self.screen), Step(self.wave[360:700], self.changed, ('ready',))):
            s.observe(step)
            ref.observe(step)
            self.assertTrue(s.internal())
            ref.internal()
            checkpoint()
        self.assertEqual([x.shape[1] for x, _, _ in captured][1::2], [1, 1])
        saved = tuple(t.clone() for t in self._states(s._trunk.cache))
        branch = s._trunk.fork()
        for i, (a, b) in enumerate(zip(self._states(s._trunk.cache), self._states(branch.cache), strict=True)):
            self.assertFalse(a.requires_grad or b.requires_grad)
            self.assertEqual(a.data_ptr() == b.data_ptr(), i >= 2)
        line = 'click 3,27'
        for action, sent in [(WAIT, False), (line, False), (line, True)]:
            ids = self.bridge.text.answer(action)
            with torch.no_grad():
                expected = self.bridge._scores(ref._prefix(), ids[:-1], len(ids))
            ticket, scores = self._controlled_read(s, action)
            torch.testing.assert_close(scores, expected, atol=1e-4, rtol=0)
            self.assertEqual(ticket.status, 'wait' if action == WAIT else 'candidate')
            self.assertEqual(s.write(ticket, lambda value: sent and value == line), sent)
            torch.testing.assert_close(self._states(s._trunk.cache), saved, atol=0, rtol=0)
        ref._remember(line)
        step = Step(self.wave[700:], results=('applied',))
        s.observe(step)
        s.interrupt()
        ref.observe(step)
        self.assertTrue(s.internal())
        ref.internal()
        checkpoint()

    def test_interleave_packet_boundaries(self):
        import torch

        self.assertTrue(torch.is_grad_enabled())
        paths = []
        for cuts in [(359, 360, 679, 1000), (1, 159, 358, 359, 360, 361, 520, 679, 680, 681, 999, 1000)]:
            s = self.bridge.interleave()
            start, states = 0, []
            for stop in cuts:
                screen = {0: self.screen, 679: self.changed}.get(start)
                s.observe(Step(self.wave[start:stop], screen))
                start = stop
                if stop == 359:
                    ticket = s.read()
                    self.assertEqual((ticket.status, ticket.covered_samples), ('missing_media', 0))
                elif stop in (360, 679, 1000):
                    if stop != 679:
                        self.assertTrue(s.internal())
                    ticket, scores = self._controlled_read(s, WAIT)
                    self.assertEqual(ticket.status, 'wait')
                    self.assertEqual((ticket.arrived_samples, ticket.streamed_samples), (stop, stop))
                    self.assertEqual(ticket.covered_samples, 360 if stop < 680 else 1000)
                    states.append((scores, s._trunk.last, *(t.clone() for t in self._states(s._trunk.cache))))
            torch.testing.assert_close(states[0], states[1], atol=0, rtol=0)
            paths.append(states)
        torch.testing.assert_close(*paths, atol=1e-4, rtol=0)

    def test_interleave_refresh_and_correction(self):
        import torch

        self.assertTrue(torch.is_grad_enabled())
        s, ref = self.bridge.interleave(), self.bridge.session()
        first = Step(self.wave[:360], self.screen)
        second = Step(self.wave[360:680], self.changed, ('changed',))
        s.observe(first)
        ref.observe(first)
        self.assertTrue(s.internal())
        ref.internal()
        old, new = [self.bridge.text.answer(line) for line in ('press tab', 'press enter')]
        with torch.no_grad():
            original = self.bridge._scores(ref._prefix(), old[:-1], len(old))
            ref.observe(second)
            latest = ref._prefix()
            recheck = self.bridge._scores(latest, old[:-1], len(old))
            corrected = self.bridge._scores(latest, new[:-1], len(new))
        n, rebuilt = len(old), len('press e') + 1
        seen = []

        def follow(module, args, out):
            self.assertFalse(torch.is_grad_enabled())
            i = len(seen)
            seen.append(out[0].clone())
            if i < n:
                picks = old[i:i + 1]
                if i == n - 1:
                    s.observe(second)
            elif i == n:
                picks = new[:n]
            elif i == n + 1:
                picks = new[:rebuilt]
            else:
                j = rebuilt + i - n - 2
                picks = new[j:j + 1]
                if j == len(new) - 1:
                    s.observe(Step(self.wave[680:681]))
            self.assertEqual(out.shape[1], len(picks))
            forced = torch.zeros_like(out)
            for row, token in enumerate(picks):
                forced[0, row, token] = 1
            return forced

        with self.model.lm_head.register_forward_hook(follow):
            ticket = s.read()
        self.assertEqual((ticket.status, ticket.corrections), ('candidate', 1))
        self.assertEqual((ticket.arrived_samples, ticket.streamed_samples, ticket.covered_samples), (681, 680, 680))
        torch.testing.assert_close(torch.cat(seen[:n]), original, atol=1e-4, rtol=0)
        torch.testing.assert_close(seen[n], recheck, atol=1e-4, rtol=0)
        torch.testing.assert_close(torch.cat(seen[n + 1:]), corrected, atol=1e-4, rtol=0)
        self.assertTrue(s.write(ticket, lambda line: line == 'press enter'))

    def test_whole_recording_update_and_failure_discard(self):
        import torch

        path = MagicMock()
        path.parent.name = 'train'
        path.__truediv__.return_value.read_text.return_value = '{"split":"train"}'
        steps = [(Step(self.wave[:360], self.screen), WAIT), (Step(self.wave[360:680]), 'say "OK"'),
                 (Step(self.wave[680:], self.changed, ('received',)), 'type "a"')]
        starts = [p.detach().clone() for p in self.frozen]
        old, grad = self.w.detach().clone(), torch.zeros_like(self.w)
        total = tokens = 0
        s = self.bridge.session()
        for step, line in steps:
            s.observe(step)
            loss, n = s.loss(line)
            grad.add_(torch.autograd.grad(loss, self.w)[0])
            total += loss.item()
            tokens += n
            if line != WAIT:
                s._remember(line)
        opt = torch.optim.SGD([self.w], lr=.1)
        with patch.object(q, 'read_steps', return_value=steps):
            result = q.train_batch(self.bridge, [path], opt)
        self.assertEqual((result['episodes'], result['steps'], result['tokens']), (1, len(steps), tokens))
        self.assertAlmostEqual(result['loss'], total/tokens)
        torch.testing.assert_close(self.w.grad, grad/tokens)
        torch.testing.assert_close(self.w.detach(), old - .1*grad/tokens)
        self.assertFalse(torch.equal(self.w, old))
        for before, param in zip(starts, self.frozen, strict=True):
            self.assertTrue(param.grad is None and torch.equal(before, param))
        updated = self.w.detach().clone()
        for bad in [[], [(steps[0][0], 'say <|im_start|>')], [(Step(self.wave), WAIT)]]:
            with patch.object(q, 'read_steps', side_effect=[steps[:1], bad]), self.assertRaises(ValueError):
                q.train_batch(self.bridge, [path, path], opt)
            self.assertTrue(self.w.grad is None and torch.equal(updated, self.w))
        with self.assertRaisesRegex(ValueError, 'empty batch'):
            q.train_batch(self.bridge, [], opt)
        path.parent.name = 'holdout'
        with self.assertRaisesRegex(ValueError, 'train recording'):
            q.train_batch(self.bridge, [path], opt)
