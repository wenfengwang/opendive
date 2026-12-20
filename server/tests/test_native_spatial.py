import os
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageDraw

if __name__ == '__main__':
    server = Path(__file__).resolve().parents[1]
    sys.path[:0] = [str(server / 'src'), str(server / 'tools')]

try:
    import torch
except ModuleNotFoundError:
    raise unittest.SkipTest('requires the CPU PyTorch probe environment')

from native_action import CONFIG, WAIT, action_ids, labels, make_head
from native_contrast_cases import SAMPLES, Trial, evaluation
from native_spatial import Pointer, SpatialPolicy, fit_pair, locate, point
from native_spatial_cpu import observations, point_diagnostic, tiny
from sd_server.native.layout import Step
from sd_server.native.minicpm_encoder import MiniCPMEncoder


class Geometry(unittest.TestCase):
    def test_closed_grid_edges_internal_seams_and_round_trip(self):
        for shape in ((1, 1), (3, 5), (32, 32), (24, 43), (43, 24)):
            self.assertEqual(locate((0, 0), shape), (0, (0, 0)))
            self.assertEqual(locate((1000, 1000), shape), (shape[0] * shape[1] - 1, (1, 1)))
            for i in range(1001):
                xy = i, 1000 - i
                self.assertEqual(point(*locate(xy, shape), shape), xy)
        self.assertEqual(locate((200, 500), (2, 5)), (6, (0, 0)))
        for bad in ((-1, 1), (0, 1001)):
            with self.assertRaises(ValueError):
                locate(bad, (3, 5))
        with self.assertRaises(ValueError):
            point(15, (0, 0), (3, 5))

    def test_bidirectional_ranking_uses_only_labelled_patches(self):
        torch.manual_seed(73)
        pointer = Pointer(8, 6, width=4)
        h, patches = torch.randn(8), torch.randn(2, 3, 6)
        a, b = (100, 100), (800, 900)
        logits = torch.zeros(6, requires_grad=True)
        with patch.object(pointer, 'forward', return_value=(logits, torch.zeros(6, 2))):
            base = pointer.loss(h, patches, a)
            left = pointer.loss(h, patches, a, b)
            right = pointer.loss(h, patches, b, a)
            torch.testing.assert_close(base, left[:2])
            gradient = torch.autograd.grad(left[2], logits)[0]
            torch.testing.assert_close(gradient, torch.tensor([-0.5, 0, 0, 0, 0, 0.5]))
            torch.testing.assert_close(torch.autograd.grad(right[2], logits)[0], -gradient)
            with self.assertRaisesRegex(ValueError, 'distinct patches'):
                pointer.loss(h, patches, a, (101, 101))

    def test_paired_diagnostic_rejects_fixed_color_and_position(self):
        trials = [t for t in evaluation('choice') if t.positions == 'novel' and t.lead == 3]
        for select, expected in ((lambda t: t.target, (8, 4, 4)), (lambda t: t.points[0], (4, 0, 2)),
                                 (lambda t: t.points[t.swap], (4, 0, 0))):
            stats = point_diagnostic({t: [{'point': select(t)}] * 4 for t in trials}, 3)
            self.assertEqual(tuple(stats[k][0] for k in ('hit', 'same_image', 'same_audio')), expected)

    def test_learned_shared_patch_rule_moves_to_unseen_cells(self):
        torch.manual_seed(73)
        table = torch.nn.Embedding(128, 8)
        enc = SimpleNamespace(model=SimpleNamespace(llm=SimpleNamespace(get_input_embeddings=lambda: table)),
                              target=lambda text: tuple(map(ord, text)))
        head, pointer = make_head(enc), Pointer(8, 6, width=16)
        objects, sounds = torch.randn(2, 6), torch.randn(3, 8)

        def board(a, b):
            patches = torch.zeros(4, 5, 6)
            patches.view(-1, 6)[[a, b]] = objects
            return patches

        train = []
        for pair in ((0, 6), (6, 0)):
            patches = board(*pair)
            train.append((sounds[2], patches, WAIT))
            for cue, index in enumerate(pair):
                xy = point(index, (0.25, 0.8), (4, 5))
                train.append((sounds[cue], patches, 'click %d,%d' % xy))
        fit = fit_pair(head, pointer, train)
        self.assertEqual(fit['counts'], [6, 4, 4])
        self.assertTrue(all(a > b for a, b in zip(*fit['spatial_losses'], strict=True)))
        for pair in ((0, 6), (6, 0), (13, 19), (19, 13)):
            keys = pointer.project(board(*pair))
            for cue, index in enumerate(pair):
                logits, offsets = pointer(sounds[cue], keys)
                self.assertEqual(logits.argmax().item(), index)
                torch.testing.assert_close(offsets[index], torch.tensor([0.25, 0.8]), atol=0.025, rtol=0)


@unittest.skipUnless(os.environ.get('NATIVE_SPATIAL_OBJECTS'), 'requires the pinned local source snapshot')
class OfficialRandomModel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model, cls.processor = tiny(Path(os.environ['NATIVE_SPATIAL_OBJECTS']))

    def setUp(self):
        torch.manual_seed(73)
        self.head = make_head(MiniCPMEncoder(self.model, self.processor, CONFIG))
        self.pointer = Pointer(self.model.embed_dim, self.model.vision_dim)
        self.quiet = Step(np.zeros(SAMPLES, np.float32))
        with torch.no_grad():
            self.head.rows[0].weight.zero_()
            self.head.rows[0].bias.copy_(torch.tensor([1., 0., 0.]))

    def policy(self, **kw):
        return SpatialPolicy(self.model, self.processor, self.head, self.pointer, **kw)

    def test_markers_through_real_resize_patch_conv_and_resampler(self):
        conv = self.model.vpm.embeddings.patch_embedding
        for size, shape in (((1000, 1000), (32, 32)), ((1280, 720), (24, 43)), ((720, 1280), (43, 24))):
            w, h = size
            for x, y in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1), (w // 3, h // 5)):
                image = Image.new('RGB', size)
                ImageDraw.Draw(image).rectangle((x - 4, y - 4, x + 4, y + 4), fill='red')
                inputs, tower, pooled = [], [], []
                policy = self.policy()
                with (conv.register_forward_pre_hook(lambda m, args: inputs.append(args[0])),
                      self.model.vpm.register_forward_hook(lambda m, args, out: tower.append(out.last_hidden_state)),
                      self.model.resampler.register_forward_hook(lambda m, args, out: pooled.append(out))):
                    policy.decide(replace(self.quiet, frame=image))
                self.assertEqual(policy.patches.shape[:2], shape)
                self.assertEqual(pooled[0].shape[1], 64)
                self.assertTrue(torch.equal(policy.patches.flatten(0, 1), tower[0][0]))
                p = self.processor.image_processor.patch_size
                energy = inputs[0][0, 0].reshape(p, -1, p).sum((0, 2))
                index, delta = locate(((x + 0.5) * 1000 / w, (y + 0.5) * 1000 / h), shape)
                self.assertEqual(energy.argmax().item(), index)
                gx, gy = point(index, delta, shape)
                self.assertLessEqual(abs(gx * w / 1000 - x - 0.5), w / 2000 + 1e-6)
                self.assertLessEqual(abs(gy * h / 1000 - y - 0.5), h / 2000 + 1e-6)

    def test_one_vision_pass_per_new_frame_wait_click_and_episode_reset(self):
        policy = self.policy()
        first = replace(self.quiet, frame=Image.new('RGB', (1000, 1000), 'red'))
        changed = replace(self.quiet, frame=Image.new('RGB', (1280, 720), 'blue'))
        calls, projections, states = [], [], []
        with (self.model.vpm.register_forward_hook(lambda *args: calls.append(1)),
              self.pointer.key.register_forward_hook(lambda *args: projections.append(1)),
              self.model.llm.model.register_forward_hook(lambda m, args, out: states.append(out.last_hidden_state[0, -1]))):
            row = policy.decide(first)
            old = policy.keys
            self.assertEqual((row['line'], row['committed'], row['cached']), (WAIT, (), row['observed']))
            self.assertTrue(torch.equal(policy.hidden, states[-1]))
            row = policy.decide(replace(self.quiet, results=('ok',)))
            self.assertIs(policy.keys, old)
            self.assertEqual(len(calls), 1)
            self.assertTrue(torch.equal(policy.hidden, states[-1]))
            with torch.no_grad():
                self.head.rows[0].bias[1] = 2
            click = policy.decide(changed)
            self.assertIsNot(policy.keys, old)
            self.assertEqual((len(calls), len(projections)), (2, 2))
            self.assertEqual(click['committed'], action_ids(labels('click %d,%d' % policy.xy)))
            self.assertEqual(click['cached'], click['observed'] + 3)
            self.assertTrue(torch.equal(policy.hidden, states[-2]))
            fresh = self.policy()
            self.assertIsNone(fresh.cache)
            self.assertEqual(fresh.decide(self.quiet)['line'], WAIT)
            self.assertIsNone(fresh.patches)
            self.assertIsNone(fresh.xy)
            self.assertEqual(len(calls), 2)

    def test_prefix_is_causal_and_audio_reaches_the_patch_query(self):
        trial = Trial('choice', 'seen', 0, 0, 0, 3)
        a, b, shuffled = self.policy(), self.policy(), self.policy(shuffle=True)
        for i, (sa, sb) in enumerate(zip(trial.steps(), replace(trial, cue=1).steps(), strict=True)):
            a.decide(sa)
            b.decide(sb)
            shuffled.decide(sa)
            self.assertTrue(torch.equal(a.hidden, shuffled.hidden))
            self.assertFalse(torch.equal(a.keys, shuffled.keys))
            self.assertTrue(torch.equal(a.keys, b.keys))
            if i < trial.lead:
                self.assertTrue(torch.equal(a.hidden, b.hidden))
                self.assertEqual(a.xy, b.xy)
            else:
                self.assertFalse(torch.equal(a.hidden, b.hidden))
                self.assertFalse(torch.equal(self.pointer(a.hidden, a.keys)[0], self.pointer(b.hidden, b.keys)[0]))
                break
        a.forced = 'click 100,200'
        with self.assertRaisesRegex(ValueError, 'label feedback'):
            a.decide(self.quiet)
        with self.assertRaisesRegex(ValueError, 'audio step'):
            b.decide(Step(np.zeros(2 * SAMPLES, np.float32)))

    def test_changing_supervision_never_changes_current_or_later_features(self):
        trial = Trial('choice', 'seen', 0, 0, 0, 1)
        false_labels = SimpleNamespace(steps=trial.steps, gold=lambda i: 'click 999,999' if i == 1 else WAIT)
        with patch('native_spatial_cpu.choices', return_value=[trial, false_labels]):
            samples = list(observations(self.model, self.processor, self.head))
        n = len(samples) // 2
        self.assertNotEqual(samples[1][2], samples[n + 1][2])
        for (h, keys, _), (other, other_keys, _) in zip(samples[:n], samples[n:], strict=True):
            self.assertTrue(torch.equal(h, other) and torch.equal(keys, other_keys))
        a, b = self.policy(), self.policy()
        a.decide(self.quiet)
        b.decide(self.quiet)
        a.decide(self.quiet)
        b.decide(replace(self.quiet, results=('ok',)))
        self.assertFalse(torch.equal(a.hidden, b.hidden))

    def test_rejects_multislice_and_padding(self):
        for sizes in ([[2, 3], [2, 3]], [[2, 2]]):
            with self.assertRaises(ValueError):
                self.policy()._capture(None, (torch.randn(1, 6, 4), torch.tensor(sizes)))


if __name__ == '__main__':
    torch.set_num_threads(1)
    torch.set_num_interop_threads(1)
    unittest.main()
