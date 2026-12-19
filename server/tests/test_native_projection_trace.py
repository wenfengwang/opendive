import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import patch

if __name__ == '__main__':
    server = Path(__file__).resolve().parents[1]
    sys.path[:0] = [str(server / 'src'), str(server / 'tools')]


class ProjectionTraceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import peft
            import torch
            import transformers
        except ImportError:
            raise unittest.SkipTest('requires the native model environment')
        if transformers.__version__ != '4.51.0':
            raise unittest.SkipTest('requires Transformers 4.51.0')
        from native_train import branch_probe, branch_trace, projection_trace

        cls.probe, cls.old, cls.trace = branch_probe, branch_trace, projection_trace
        cls.torch = torch
        if __name__ == '__main__':
            torch.set_num_threads(1)
            torch.set_num_interop_threads(1)
            torch.use_deterministic_algorithms(True)

    def setUp(self):
        import transformers

        torch = self.torch
        self.model = torch.nn.Module()
        with torch.random.fork_rng(devices=[]):
            torch.manual_seed(22)
            config = transformers.Qwen3Config(vocab_size=256, hidden_size=64, intermediate_size=128,
                num_hidden_layers=2, num_attention_heads=4, num_key_value_heads=1, head_dim=16,
                sliding_window=None, attn_implementation='sdpa', eos_token_id=1)
            self.model.llm = transformers.Qwen3ForCausalLM(config).bfloat16()
            adapter = self.probe.prepare(self.model, rank=4)
            with torch.no_grad():
                for name, parameter in adapter.named_parameters():
                    if 'lora_B' in name:
                        parameter.normal_(0, .02)
        self.model.eval()
        self.first = self.model.llm.model.layers[0]
        self.model.apm = Obj(conv1=Obj(stride=(1,), weight=Obj(device='cpu')), conv2=Obj(stride=(2,)),
                             embed_positions=Obj(weight=Obj(shape=(1500,))))
        self.model.config = Obj(audio_pool_step=5)
        self.model.get_vision_embedding = lambda frame: [[frame.vectors]]
        processor = Obj(tokenizer=self.probe.Tokenizer(), audio_processor=Obj(hop_length=160),
                        process_image=lambda frame, **kwargs: Obj(to=lambda device: frame),
                        image_processor=Obj(unk_token='?', image_feature_size=2,
                                            get_slice_image_placeholder=lambda *args, **kwargs: 'i??j'))
        self.args = (self.model, processor, self.probe.LayoutConfig(layout='segments'), [3])
        for module in (self.old, self.trace):
            self.enterContext(patch.object(module, 'MiniCPMEncoder', self.probe.SyntheticEncoder))
            self.enterContext(patch.object(module, 'read_steps', self.probe.synthetic_steps))
        self.temp = Path(self.enterContext(TemporaryDirectory()))

    def run_trace(self, name='trace'):
        path = self.temp / name
        self.trace.trace_projections(*self.args, path)
        return [json.loads(line) for line in path.read_text().splitlines()]

    def test_independent_calls_and_no_change_to_model_or_old_trace(self):
        torch = self.torch
        before = {k: v.clone() for k, v in self.model.state_dict().items()}
        self.old.trace_branches(*self.args, self.temp / 'before')
        rows = self.run_trace()
        self.assertEqual(rows, self.run_trace('second'))
        self.old.trace_branches(*self.args, self.temp / 'after')
        self.assertEqual((self.temp / 'before').read_bytes(), (self.temp / 'after').read_bytes())
        self.assertTrue(all(torch.equal(v, before[k]) for k, v in self.model.state_dict().items()))
        old = [json.loads(line) for line in (self.temp / 'before').read_text().splitlines()]
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0]['moved_rows'], 0)
        self.assertGreater(rows[1]['moved_rows'], 0)
        for row, original in zip(rows, old, strict=True):
            self.assertEqual(row['reference_queries'], [t['reference_query'] for t in original['targets']])
            for key, value in original['first_layer_max_abs'].items():
                name = 'v' if key == 'v_proj' else key
                self.assertEqual(row['actual']['reference'][name]['max_abs'], value)
            for name in ('repeat_packed', 'repeat_reference'):
                self.assertFalse(any(d['rows'] for d in row['actual'][name].values()))
            self.assertEqual(len(row['fixed_linear_inputs']), 9)
            for run in row['fixed_linear_inputs'].values():
                self.assertEqual(run['native']['vs_observed'], 0)
                self.assertEqual(run['native']['fixed_shape'], 0)
                self.assertEqual(run['float32']['dtype'], 'torch.float32')
            self.assertEqual(row['fixed_qkv']['vs_observed']['rows'], 0)
        with self.assertRaises(FileExistsError):
            self.run_trace()

    def test_fp32_attention_replay_with_equal_projections(self):
        self.model.float()
        for row in self.run_trace():
            for key in ('length', 'reorder', 'causal'):
                actual = row['actual'][key]
                self.assertEqual(row['dtypes']['v'], 'torch.float32')
                if not any(actual[name]['rows'] for name in ('q_norm', 'k_norm', 'v')):
                    self.assertEqual(actual['attention'], row['fixed_qkv'][key])

    def test_repeat_is_an_independent_forward(self):
        calls = []

        def unstable(module, args, output):
            calls.append(output.shape)
            if len(calls) == 3:
                output[..., 0] += 1

        with self.first.self_attn.v_proj.register_forward_hook(unstable), self.assertRaisesRegex(ValueError, 'unstable'):
            self.run_trace()
        self.assertEqual(len(calls), 3)

    def test_actual_length_row_and_attention_sources_are_separable(self):
        torch = self.torch
        attn = self.first.self_attn
        lengths = []

        def by_length(module, args, output):
            lengths.append(output.shape[1])
            if lengths[-1] != lengths[0]:
                output[..., 0] += 1

        def by_row(module, args, output):
            output[0, :, 0] += torch.arange(output.shape[1]) * .01

        def implicit(module, args, kwargs):
            self.implicit = kwargs['attention_mask'] is None

        def by_mask(module, args):
            if self.implicit:
                args[0][..., 0] += 1

        self.enterContext(attn.v_proj.base_layer.register_forward_hook(by_length))
        self.enterContext(attn.q_proj.lora_A['default'].register_forward_hook(by_row))
        self.enterContext(attn.register_forward_pre_hook(implicit, with_kwargs=True))
        self.enterContext(attn.o_proj.register_forward_pre_hook(by_mask))
        row = self.run_trace()[1]
        actual = row['actual']
        self.assertEqual(actual['length']['v.base']['changed_on_equal_inputs'], row['reference_length'])
        self.assertEqual(actual['length']['v']['changed_on_equal_inputs'], 0)
        self.assertEqual(actual['reorder']['v.base']['rows'], 0)
        self.assertEqual(actual['reorder']['q.A']['moved'], row['moved_rows'])
        self.assertEqual(actual['reorder']['q.B']['changed_on_equal_inputs'], 0)
        self.assertGreater(actual['reorder']['q.B']['rows'], 0)
        self.assertEqual(actual['causal']['q_norm']['rows'], 0)
        self.assertEqual(actual['causal']['attention']['rows'], row['reference_length'])
        self.assertLess(row['fixed_qkv']['causal']['max_abs'], .1)
        self.assertEqual(row['fixed_linear_inputs']['v.base']['native']['length'], 0)
        self.assertGreater(row['fixed_linear_inputs']['q.A']['native']['vs_observed'], 0)

    def test_snapshot_precedes_in_place_change_and_hooks_are_removed_on_error(self):
        proj = self.first.self_attn.k_proj
        modules = self.trace._operators(self.first)
        saved = []

        def remember(module, args, result):
            saved.append(result)

        def mutate(module, args, result):
            saved[-1].add_(1)

        def run():
            x = self.torch.ones(1, 8, 64, dtype=self.torch.bfloat16)
            return self.model.llm.model(inputs_embeds=x, use_cache=False).last_hidden_state

        with proj.base_layer.register_forward_hook(remember), proj.register_forward_hook(mutate), self.torch.no_grad():
            result = self.trace._capture(self.first, modules, run)
        self.assertTrue(self.torch.equal(result['values']['k.base'] + 1, saved[-1][0]))
        self.assertFalse(self.torch.equal(result['values']['k.base'], result['values']['k']))
        with self.assertRaisesRegex(ValueError, 'single first-layer'):
            self.trace._capture(self.first, modules, lambda: (run(), run()))
        for module in modules.values():
            self.assertFalse(module._forward_pre_hooks or module._forward_hooks)

    def test_fixed_linear_replay_distinguishes_shape_and_precision(self):
        torch = self.torch
        module = self.first.self_attn.v_proj.base_layer
        x = torch.ones(5, 64, dtype=torch.bfloat16)
        linear = torch.nn.functional.linear

        def sensitive(inputs, weight, bias):
            y = linear(inputs, weight, bias)
            if inputs.shape[1] == 3 and inputs.dtype == torch.bfloat16:
                y += 1
            return y

        order = torch.tensor([0, 3, 4, 1, 2])
        observed = {'v.base.in': x, 'v.base': module(x[None])[0]}
        with patch.object(torch.nn.functional, 'linear', sensitive):
            dense = {'v.base.in': x[order], 'v.base': module(x[None, order])[0]}
            short = {'v.base.in': x[order[:3]], 'v.base': module(x[None, order[:3]])[0]}
            runs = self.trace._linear_replay({'v.base': module}, observed, order, 3, (1,), dense, short)
        self.assertEqual(runs['v.base']['native']['vs_short'], 0)
        self.assertEqual(runs['v.base']['native']['vs_dense'], 0)
        self.assertGreater(runs['v.base']['native']['length'], .9)
        self.assertEqual(runs['v.base']['native']['fixed_shape'], 0)
        self.assertEqual(runs['v.base']['float32']['length'], 0)

    def test_merged_adapter_outside_the_probe_is_not_unmerged_by_forward(self):
        other = self.model.llm.model.layers[1].self_attn.v_proj
        other.enable_adapters(False)
        other.merge()
        with self.assertRaisesRegex(ValueError, 'merged adapters'):
            self.run_trace()
        self.assertTrue(other.merged)

    def test_refuses_different_embeddings_and_disabled_adapter(self):
        original = list(self.probe.synthetic_steps(3))
        changed = list(self.probe.synthetic_steps(3))
        changed[0][0].audio[:] *= -1
        with patch.object(self.trace, 'read_steps', side_effect=[original, changed]):
            with self.assertRaisesRegex(ValueError, 'embeddings'):
                self.run_trace()
        self.first.self_attn.k_proj.enable_adapters(False)
        with self.assertRaisesRegex(ValueError, 'active unmerged'):
            self.run_trace('disabled')


if __name__ == '__main__':
    unittest.main()
