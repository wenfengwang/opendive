"""Offline supervision checks using synthetic observations and the pinned random Unified fixture."""

import os
import unittest
import wave
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from PIL import Image

from ceiling.gemma_prefix import Policy, _digest
from native_data.episode import dump, timeline
from native_train.data import read_steps
from native_train.gemma import _examples, _loss, train_batch
from sd_server.native.layout import RATE, WAIT, Step


CLICK = 'click 3,20'
TYPE = 'type "A7"'


def recording(directory, name, targets, *, success=True):
    root = Path(directory) / 'train' / name
    (root / 'frames').mkdir(parents=True)
    n = 3201
    meta = dict(split='train', step_seconds=n/RATE, screen=[1280, 720], generator='fixture')
    arrivals = [dict(t=.45, text='applied')] if len(targets) >= 3 else []
    episode = dict(success=success, label_source='script+rules', arrivals=arrivals)
    frames = []
    for ms, color in [(0, (10, 100, 200)), (450, (232, 59, 27))][:1+bool(arrivals)]:
        frames.append(dict(t=ms/1000, path=f'frames/{ms}.png'))
        Image.new('RGB', (1280, 720), color).save(root / frames[-1]['path'])
    (root / 'meta.json').write_text(dump(meta))
    (root / 'episode.json').write_text(dump(episode))
    (root / 'frames.jsonl').write_text(''.join(map(dump, frames)))
    (root / 'steps.jsonl').write_text(''.join(map(dump, timeline(meta, frames, arrivals, targets))))
    with wave.open(str(root / 'audio.wav'), 'wb') as f:
        f.setparams((1, 2, RATE, 0, 'NONE', ''))
        f.writeframes(np.linspace(-8000, 12000, len(targets)*n, dtype='<i2').tobytes())
    return root


class Reference(Policy):
    def _generate(self, batch):
        self.batch = batch
        return self.processor.tokenizer.encode(self.line, add_special_tokens=False) + [106]


class FirstForward(Exception):
    pass


@unittest.skipUnless(os.environ.get('OD_GEMMA_PROCESSOR'), 'requires pinned offline Unified metadata')
class GemmaSupervision(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import test_ceiling_gemma_prefix_cpu as fixture

        fixture.UnifiedCPU.setUpClass.__func__(cls)
        cls.net.requires_grad_(False)
        cls.selected = [cls.net.model.language_model.layers[1].self_attn.o_proj.weight,
                        cls.net.model.embed_audio.embedding_projection.weight,
                        cls.net.model.embed_vision.multimodal_embedder.embedding_projection.weight]
        for param in cls.selected:
            param.requires_grad_(True)

    def setUp(self):
        import torch

        self.net.zero_grad(set_to_none=True)
        self.before = [p.detach().clone() for p in self.selected]
        self.addCleanup(self.restore)
        self.enterContext(torch.autograd.set_multithreading_enabled(False))

    def restore(self):
        import torch

        with torch.no_grad():
            for p, original in zip(self.selected, self.before, strict=True):
                p.copy_(original)
        self.net.zero_grad(set_to_none=True)

    def examples(self, steps, **options):
        return _examples(Policy(self.processor, self.net, **options), steps)

    def online(self, policy, previous):
        import torch
        from transformers.feature_extraction_utils import BatchFeature

        b = dict(policy.batch)
        for name, tail in [('input_ids', previous), ('attention_mask', [1]*len(previous)),
                           ('mm_token_type_ids', [0]*len(previous))]:
            b[name] = torch.cat((b[name], b[name].new_tensor([tail])), dim=1)
        seen = []

        def capture(module, args, out):
            seen.append(out.logits[0, -1].clone())
            raise FirstForward

        with self.net.register_forward_hook(capture), self.assertRaises(FirstForward):
            Policy._generate(policy, BatchFeature(data=b))
        return seen[0]

    def test_actual_decisions_and_every_supervised_position(self):
        import torch

        steps = [(Step(self.wave[:3201], self.photo), WAIT), (Step(self.wave[3201:3840]), CLICK),
                 (Step(self.wave[:3201], Image.new('RGB', self.photo.size, (232, 59, 27)), ('applied',)), TYPE),
                 (Step(self.wave[:641], results=('received',)), WAIT), (Step(self.wave[641:1280]), WAIT)]
        segments = [[3201], [3840], [3840, 3201], [3840, 3201, 641], [3840, 3201, 1280]]
        live = Reference(self.processor, self.net, short_type=True)
        train = self.examples(steps, short_type=True)
        for i, (step, line) in enumerate(steps):
            live.line = line
            record = live.decide(step)
            self.assertEqual(record['line'], line)
            b, target = next(train)
            self.assertEqual(_digest(b), record['input_sha256'])
            self.assertEqual(record['audio_segments'], segments[i])
            n = b['input_ids'].shape[1]
            self.assertEqual(int((b['input_ids'] == 105).sum()), [3, 3, 5, 7, 7][i])
            self.assertEqual(int((b['input_ids'] == 100).sum()), 1)
            self.assertEqual(target, self.processor.tokenizer.encode(line, add_special_tokens=False)+[106])
            seen = []

            def capture(module, args, kw, out):
                self.assertFalse(kw['use_cache'])
                self.assertEqual(kw['logits_to_keep'].tolist(), list(range(n-1, n+len(target)-1)))
                self.assertEqual(out.logits.shape[1], len(target))
                seen.append(out.logits[0])

            with torch.no_grad(), self.net.register_forward_hook(capture, with_kwargs=True):
                loss = _loss(self.net, b, target)
            for j, scores in enumerate(seen[0]):
                torch.testing.assert_close(scores, self.online(live, target[:j]), atol=1e-5, rtol=0)
            expected = torch.nn.functional.cross_entropy(seen[0], torch.tensor(target), reduction='sum')
            torch.testing.assert_close(loss, expected)
            del b, live.batch, seen

    def test_same_length_future_fill_changes_old_gradient(self):
        import torch

        def run(n, future):
            steps = [(Step(self.wave[:n], self.photo), WAIT), (Step(future), CLICK)]
            b, target = next(self.examples(steps))
            with torch.enable_grad():
                loss = _loss(self.net, b, target)
                grads = torch.autograd.grad(loss, self.selected)
            return b['input_ids'], b['input_features'].flatten(), grads

        suffix = self.wave[3201:3840]
        ids, audio, grads = run(3201, suffix)
        _, same, other = run(3201, -suffix)
        self.assertTrue(torch.equal(audio, same))
        self.assertTrue(all(torch.equal(x, y) for x, y in zip(grads, other, strict=True)))
        wrong_ids, wrong, leaked = run(3840, self.wave[3840:])
        self.assertTrue(torch.equal(ids, wrong_ids))
        self.assertTrue(torch.equal(audio[:3201], wrong[:3201]))
        self.assertEqual(int((audio != wrong).sum()), 639)
        self.assertFalse(audio[3201:].any())
        self.assertGreater(float((grads[0]-leaked[0]).abs().max()), 1e-5)

    def test_recording_batch_updates_only_selected_parameters_by_total_tokens(self):
        import torch

        def frozen():
            return [sha256(p.detach().contiguous().numpy()).digest() for p in self.net.parameters() if not p.requires_grad]

        with TemporaryDirectory() as tmp:
            paths = [recording(tmp, 'multi', [WAIT, CLICK, TYPE, WAIT]), recording(tmp, 'single', [WAIT])]
            before = frozen()
            sums = [torch.zeros_like(p) for p in self.selected]
            count = 0
            total = 0.
            with torch.enable_grad():
                for path in paths:
                    for batch, target in self.examples(read_steps(path), short_type=True):
                        loss = _loss(self.net, batch, target)
                        for s, g in zip(sums, torch.autograd.grad(loss, self.selected), strict=True):
                            s.add_(g)
                        count += len(target)
                        total += loss.item()
                        del loss, batch
            opt = torch.optim.SGD(self.selected, lr=.01)
            result = train_batch(self.net, self.processor, paths, opt, short_type=True)
            self.assertEqual((result['episodes'], result['steps'], result['tokens']), (2, 5, count))
            self.assertAlmostEqual(result['loss'], total/count)
            for p, old, s in zip(self.selected, self.before, sums, strict=True):
                self.assertTrue(torch.isfinite(p.grad).all() and p.grad.abs().max() > 0)
                torch.testing.assert_close(p.grad, s/count, rtol=1e-5, atol=1e-7)
                torch.testing.assert_close(p.detach(), old - .01*(s/count), rtol=1e-5, atol=1e-7)
                self.assertFalse(torch.equal(p, old))
            self.assertEqual(before, frozen())
            self.assertTrue(all(p.grad is None for p in self.net.parameters() if not p.requires_grad))

    def test_bad_later_episode_discards_gradients_without_consuming_feedback(self):
        import torch

        opt = torch.optim.SGD(self.selected, lr=.01, momentum=.9)
        with TemporaryDirectory() as tmp:
            good = recording(tmp, 'good', [WAIT])
            bad = recording(tmp, 'bad', [WAIT, 'say "ok"', WAIT])
            failed = recording(tmp, 'failed', [WAIT], success=False)
            calls = []
            with self.net.register_forward_hook(lambda *_: calls.append(1)), self.assertRaisesRegex(ValueError, 'unsupported'):
                train_batch(self.net, self.processor, [good, bad], opt, image_tokens=70)
            self.assertEqual(len(calls), 2)
            self.assertTrue(all(p.grad is None for p in self.selected))
            with self.assertRaisesRegex(ValueError, 'scripted success'):
                train_batch(self.net, self.processor, [good, failed], opt, image_tokens=70)
            with self.assertRaisesRegex(ValueError, 'empty batch'):
                train_batch(self.net, self.processor, [], opt)
            with self.selected[-1].register_hook(lambda grad: torch.full_like(grad, float('nan'))):
                with self.assertRaisesRegex(FloatingPointError, 'gradient'):
                    train_batch(self.net, self.processor, [good], opt, image_tokens=70)
            with self.assertRaisesRegex(ValueError, 'optimizer'):
                train_batch(self.net, self.processor, [good], torch.optim.SGD(self.selected[:1], lr=.01))
            self.assertFalse(opt.state)
            self.assertTrue(all(p.grad is None and torch.equal(p, old) for p, old in zip(self.selected, self.before, strict=True)))

    def test_invalid_inputs_and_budgets_never_skip_a_step(self):
        obs = Step(self.wave, self.photo)
        for step, line, changes, error in [
            (Step(self.wave), WAIT, {}, 'missing_screen'), (Step(self.wave[:0], self.photo), WAIT, {}, 'missing_audio'),
            (Step(self.wave[:0]), WAIT, {}, 'empty_step'), (Step(self.wave.astype(np.float64)), WAIT, {}, 'invalid_audio'),
            (obs, TYPE, {}, 'unsupported'), (obs, CLICK+' ', {}, 'unsupported'),
            (obs, WAIT, dict(context=64), 'context_limit'), (obs, CLICK, dict(max_new_tokens=2), 'output budget'),
        ]:
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                list(self.examples([(step, line), (obs, WAIT)], image_tokens=70, **changes))
        with self.assertRaisesRegex(ValueError, 'after finish'):
            list(self.examples([(obs, 'finish'), (obs, WAIT)], image_tokens=70))
