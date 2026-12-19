"""Optional offline integration: real local processor, random tiny Unified model, synthetic observations."""

import os
import unittest
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

from ceiling.commands import instruction
from ceiling.gemma_av import _TEMPLATE_SHA256
from ceiling.gemma_prefix import Policy
from sd_server.native.layout import WAIT, Step


@contextmanager
def first_forward(net):
    import torch

    seen = {}

    def language(module, args, kwargs, output):
        if seen:
            return
        hidden = output.last_hidden_state[0]
        n = len(hidden)
        seen.update(hidden=hidden.clone(), embeddings=kwargs['inputs_embeds'][0].clone(), cache=kwargs['use_cache'])
        for name, mask in kwargs['attention_mask'].items():
            if mask is None:
                seen[name] = torch.ones(n, n, dtype=torch.bool).tril()
            else:
                seen[name] = mask[0, 0].clone() if mask.dtype == torch.bool else mask[0, 0] == 0

    def decoder(module, args, kwargs, output):
        if 'ids' not in seen:
            seen.update(ids=kwargs['input_ids'][0].clone(), kinds=kwargs['mm_token_type_ids'][0].clone(),
                        audio=kwargs['input_features'][kwargs['input_features_mask']].clone(),
                        scores=output.logits[0, -1].clone())

    with net.model.language_model.register_forward_hook(language, with_kwargs=True), \
            net.register_forward_hook(decoder, with_kwargs=True):
        yield seen


@unittest.skipUnless(os.environ.get('OD_GEMMA_PROCESSOR'), 'needs the pinned offline processor, not weights')
class UnifiedCPU(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import torch
        from transformers import (AutoProcessor, Gemma4UnifiedConfig, Gemma4UnifiedForConditionalGeneration,
                                  GenerationConfig)

        path = Path(os.environ['OD_GEMMA_PROCESSOR'])
        cls.processor = AutoProcessor.from_pretrained(path, local_files_only=True, trust_remote_code=False)
        if sha256(cls.processor.chat_template.encode()).hexdigest() != _TEMPLATE_SHA256:
            raise ValueError('unexpected local template')
        config = Gemma4UnifiedConfig(
            text_config=dict(hidden_size=16, intermediate_size=32, num_hidden_layers=2,
                             layer_types=['sliding_attention', 'full_attention'], num_attention_heads=1,
                             num_key_value_heads=1, attention_k_eq_v=True, head_dim=16, global_head_dim=16,
                             final_logit_softcapping=30.0),
            vision_config=dict(mm_embed_dim=16, output_proj_dims=16), audio_config=dict(audio_embed_dim=640),
        )
        with torch.random.fork_rng(devices=[]), torch.device('cpu'):
            torch.random.default_generator.manual_seed(2026)
            cls.net = Gemma4UnifiedForConditionalGeneration(config).eval()
        cls.net.generation_config = GenerationConfig.from_pretrained(path, local_files_only=True)
        cls.photo = Image.new('RGB', (1280, 720), (10, 100, 200))
        cls.wave = np.linspace(-0.25, 0.5, 3841, dtype=np.float32)

    def check_vision(self, seen):
        import torch

        self.assertFalse(seen['cache'])
        vision = seen['kinds'] == 1
        groups = (vision & ~vision.roll(1)).cumsum(0)
        same_image = vision[:, None] & vision[None, :] & (groups[:, None] == groups[None, :])
        self.assertFalse(seen['full_attention'].triu(1).any())
        self.assertTrue(torch.equal(seen['sliding_attention'].triu(1), same_image.triu(1)))

    def test_default_generation_and_explicit_mask_are_distinct_conditions(self):
        content = [{'type': 'image', 'image': self.photo}, {'type': 'text', 'text': instruction(())},
                   {'type': 'audio', 'audio': np.linspace(-0.1, 0.1, 640, dtype=np.float32)}]
        for thinking in (True, False):
            batch = self.processor.apply_chat_template(
                [{'role': 'user', 'content': content}], add_generation_prompt=True, enable_thinking=thinking,
                tokenize=True, return_dict=True, return_tensors='pt', chat_template=self.processor.chat_template,
                processor_kwargs={'images_kwargs': {'max_soft_tokens': 1120}, 'truncation': False},
            )
            with first_forward(self.net) as default:
                self.net.generate(**batch, do_sample=False, num_beams=1, max_new_tokens=1, return_dict_in_generate=False)
            with first_forward(self.net) as explicit:
                Policy(self.processor, self.net, max_new_tokens=2)._generate(batch)
            self.assertTrue(default['cache'])
            self.check_vision(explicit)
            self.assertTrue((default['ids'] == explicit['ids']).all())
            self.assertTrue((default['embeddings'] == explicit['embeddings']).all())
            for name, count in [('full_attention', 604450), ('sliding_attention', 2926)]:
                diff = default[name] ^ explicit[name]
                self.assertEqual(int(diff.sum()), count)
                self.assertFalse(diff[default['kinds'] != 1].any() or diff[:, default['kinds'] != 1].any())
            a, b = default['scores'], explicit['scores']
            print('thinking', thinking, 'first logits max abs delta', float((a - b).abs().max()),
                  'argmax', int(a.argmax()), int(b.argmax()))

    def test_unscripted_same_final_prefix_with_different_packetization(self):
        import torch

        def run(cuts):
            p = Policy(self.processor, self.net, max_new_tokens=2, image_tokens=70)
            start = 0
            for end in cuts:
                with first_forward(self.net) as observed:
                    result = p.decide(Step(self.wave[start:end], self.photo if start == 0 else None))
                if start == end:
                    self.assertFalse(observed or result['evaluated'])
                else:
                    self.assertTrue(result['truncated'] and result['invalid'] and result['line'] is None)
                start = end
            return result, observed

        whole, a = run([3841])
        split, b = run([3201, 3201, 3840, 3841])
        self.assertEqual(whole, split)
        self.assertEqual(split['held_samples'], 1)
        for field in ('ids', 'audio', 'embeddings', 'hidden', 'scores'):
            self.assertTrue(torch.equal(a[field], b[field]), field)

    def test_segment_and_context_limits_keep_the_last_sample_visible(self):
        import torch

        wave = np.linspace(-0.1, 0.2, 480001, dtype=np.float32)
        step = Step(wave, self.photo)
        with first_forward(self.net) as actual:
            result = Policy(self.processor, self.net, max_new_tokens=2, image_tokens=70).decide(step)
        self.assertEqual(result['audio_segments'], [480000, 1])
        self.assertEqual(result['held_samples'], 1)
        self.assertTrue(torch.equal(actual['audio'].flatten()[:wave.size], torch.from_numpy(wave)))
        self.assertFalse(actual['audio'][-1, 1:].any())
        exact = Policy(self.processor, self.net, max_new_tokens=2, image_tokens=70, context=result['input_tokens'] + 2)
        self.assertEqual(exact.decide(step), result)
        with first_forward(self.net) as overflow:
            rejected = exact.decide(Step(self.wave[:0], results=('actual result',)))
        self.assertFalse(overflow or rejected['evaluated'])
        self.assertTrue(rejected['invalid'] and rejected['truncated'] and rejected['stop_reason'] == 'context_limit')

    def test_replay_after_committed_action_cannot_see_changed_future(self):
        import torch

        def run(color, feedback, sign):
            policy = Policy(self.processor, self.net, max_new_tokens=12, image_tokens=70)
            greedy = policy._generate

            def query(step, reply):
                def scripted(batch):
                    greedy(batch)
                    return self.processor.tokenizer.encode(reply, add_special_tokens=False) + [106]

                with patch.object(policy, '_generate', scripted), first_forward(self.net) as actual:
                    record = policy.decide(step)
                self.assertEqual(record['line'], reply)
                self.check_vision(actual)
                return record, actual

            action, first = query(Step(self.wave[:3201], self.photo), 'click 3,20')
            self.assertEqual(action['sealed_padding'], 639)
            new = Image.new('RGB', self.photo.size, color)
            status, replay = query(Step(sign * self.wave[3201:3840], new, (feedback,)), WAIT)
            self.assertEqual(status['audio_segments'], [3201, 639])
            self.assertTrue(torch.equal(replay['audio'][:6], first['audio']))
            self.assertEqual(int(replay['kinds'].eq(1).sum()), 2 * int(first['kinds'].eq(1).sum()))
            cut = first['ids'].tolist().index(100)
            for key in ('ids', 'embeddings', 'hidden'):
                torch.testing.assert_close(replay[key][:cut], first[key][:cut], rtol=1e-5, atol=1e-5)
            return action, first, replay

        a, early, left = run('blue', 'applied', 1)
        b, same, right = run('orange', 'refused', -1)
        self.assertEqual(a, b)
        self.assertTrue(torch.equal(early['scores'], same['scores']))
        end_action = left['ids'].tolist().index(106, early['ids'].tolist().index(100)) + 1
        for key in ('ids', 'embeddings', 'hidden'):
            torch.testing.assert_close(left[key][:end_action], right[key][:end_action], rtol=1e-5, atol=1e-5)
        self.assertFalse(torch.equal(left['scores'], right['scores']))

    def test_observation_before_action_cannot_reorder_a_single_heard_sample(self):
        import torch

        for event in (Step(self.wave[:0], results=('arrived',)), Step(self.wave[:0], Image.new('RGB', self.photo.size, 'blue'))):
            p = Policy(self.processor, self.net, max_new_tokens=4, image_tokens=70)
            greedy = p._generate

            def wait(batch):
                greedy(batch)
                return self.processor.tokenizer.encode(WAIT, add_special_tokens=False) + [106]

            with patch.object(p, '_generate', wait), first_forward(self.net) as before:
                first = p.decide(Step(self.wave[:1], self.photo))
            self.assertEqual(first['line'], WAIT)
            with first_forward(self.net) as after:
                record = p.decide(event)
            self.assertEqual(record['sealed_padding'], 639)
            self.assertEqual(record['held_samples'], 0)
            self.assertTrue(torch.equal(before['audio'], after['audio']))
            cut = before['ids'].tolist().index(258883) + 1
            for field in ('ids', 'embeddings', 'hidden'):
                torch.testing.assert_close(after[field][:cut], before[field][:cut], rtol=1e-5, atol=1e-5)
            self.check_vision(after)
            resumed = p.decide(Step(self.wave[1:640]))
            self.assertEqual(resumed['audio_segments'], [1, 639])
            self.assertEqual(resumed['held_samples'], 639)

    def test_interruption_and_refusal_keep_samples_not_assistant_messages(self):
        import torch

        p = Policy(self.processor, self.net, max_new_tokens=8, image_tokens=70)
        pending = p.decide(Step(self.wave[:0], self.photo))
        self.assertFalse(pending['evaluated'])
        self.assertEqual(pending['stop_reason'], 'missing_audio')
        with self.net.register_forward_hook(lambda *args: p.interrupt()):
            stopped = p.decide(Step(self.wave[:3201]))
        self.assertTrue(stopped['interrupted'] and stopped['line'] is None and stopped['new_tokens'] == 1)
        ids = self.processor.tokenizer.encode('refuse', add_special_tokens=False) + [106]
        greedy = p._generate

        def refuse(batch):
            greedy(batch)
            return ids

        with patch.object(p, '_generate', refuse), first_forward(self.net) as before:
            rejected = p.decide(Step(self.wave[3201:3300]))
        self.assertTrue(rejected['refusal'] and rejected['invalid'] and rejected['held_samples'] == 100)
        with first_forward(self.net) as last:
            result = p.decide(Step(self.wave[3300:3840], self.photo, ('no change',)))
        self.assertEqual(result['audio_segments'], [3300, 540])
        self.assertEqual(result['held_samples'], 540)
        self.assertEqual(result['observation_padding'], 540)
        self.assertTrue(torch.equal(last['audio'][:6], before['audio']))
        self.assertTrue(torch.equal(last['audio'][-1, :540], torch.from_numpy(self.wave[3300:3840])))
        self.assertFalse(last['audio'][-1, 540:].any())
        cut = before['ids'].tolist().index(258883) + 1
        for key in ('ids', 'embeddings', 'hidden'):
            torch.testing.assert_close(last[key][:cut], before[key][:cut], rtol=1e-5, atol=1e-5)
        text = self.processor.tokenizer.decode(last['ids'].tolist(), skip_special_tokens=False)
        self.assertEqual(text.count('<|turn>model'), 1)
        self.check_vision(last)
