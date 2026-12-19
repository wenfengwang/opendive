import hashlib
import json
import os
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

if __name__ == '__main__':
    server = Path(__file__).resolve().parents[1]
    sys.path[:0] = [str(server / 'src'), str(server / 'tools')]

from native_action import Policy, WAIT
from native_contrast_cases import Trial, choices, evaluation, fingerprint
from native_spatial_pair import check_snapshot, stream
from native_spatial_stats import (
    CODE_SHA, HISTORIES, MODES, READOUTS, REVISION, SEED, SHARDS, check_fit, check_steps, delivered, identity, order,
    partners, reduce_log, schedule, summarize_group,
)


def waits(t, mode):
    rows = []
    for i, (pcm, frame, _) in enumerate(delivered(t, mode)):
        cutoff = (i + 1) * 0.2
        start = max(cutoff, rows[-1]['finished'] if rows else 0)
        queue = (start - cutoff) * 1000
        rows.append(dict(line=WAIT, raw=WAIT, point=[100, 200], invalid=False, terminated=True, interrupted=False,
                         pcm=pcm, frame=frame, forced=None, ids=[0], committed=[], bank='text', cached=i+1, observed=i+1,
                         cutoff=cutoff, started=start, ready=start+0.15, done=start+0.25, finished=start+0.25,
                         queue_ms=queue, send_ms=queue+150, next_ms=queue+250, encode_ms=50, prefill_ms=50,
                         read_ms=50, ready_ms=150, commit_ms=100, total_ms=250))
    return rows


class Plan(unittest.TestCase):
    def test_snapshot_pin_rejects_missing_or_changed_shards_before_load(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            index = root / 'model.safetensors.index.json'
            index.write_text(json.dumps(dict(weight_map={'weight': 'test.safetensors'})))
            with patch('native_spatial_pair.SNAPSHOT', (index.name,)):
                with self.assertRaisesRegex(ValueError, 'source'):
                    check_snapshot(root)
                with patch('native_spatial_pair.CODE_SHA', hashlib.sha256(index.read_bytes()).hexdigest()):
                    with self.assertRaisesRegex(ValueError, 'indexed'):
                        check_snapshot(root)
                    (root / 'test.safetensors').write_bytes(b'test')
                    with self.assertRaisesRegex(ValueError, 'unexpected shard'):
                        check_snapshot(root)

    def test_partner_comes_only_from_same_image_same_timing_other_sound(self):
        trials = choices(SEED, True)
        mapping = partners(trials)
        self.assertEqual(len(mapping), 24)
        self.assertEqual(len(schedule()['episodes']), 28)
        for a, b in mapping.items():
            self.assertEqual(mapping[b], a)
            self.assertEqual(replace(a, cue=1-a.cue), b)
            self.assertNotEqual(a.gold(a.lead), b.gold(b.lead))
        a, b = next(iter(mapping.items()))
        for bad in (a, replace(b, swap=1-b.swap), replace(b, lead=4)):
            with self.assertRaises(ValueError):
                partners([a, bad])

    def test_original_and_delivered_repetition_are_different(self):
        for mode in ('clean', 'mute', 'shuffle'):
            records = [identity(t, 'wait', 'paired', mode) for t in evaluation('choice')]
            self.assertEqual(sum(r['original_in_train'] for r in records), 12)
            self.assertEqual(sum(r['input_in_train'] for r in records), 28 if mode == 'mute' else 12)
            self.assertEqual({r['input_multiplicity'] for r in records}, {7 if mode == 'mute' else 1})
        trial = Trial('choice', 'novel', 0, 1, 1, 3)
        for mode in ('clean', 'shuffle', 'mute'):
            actual = list(stream(trial.steps(), mode))
            self.assertTrue(all(force is None for _, force in actual))
            self.assertEqual(tuple(fingerprint(step) for step, _ in actual), delivered(trial, mode))

    def test_waiting_with_perfect_candidates_is_not_a_single_strict_hit(self):
        group = {t: waits(t, 'clean') for t in evaluation('choice') if t.positions == 'novel' and t.lead == 3}
        for t, rows in group.items():
            rows[3]['point'] = list(t.target)
            check_steps(rows, delivered(t, 'clean'))
        stats = summarize_group(group, 'clean')
        self.assertEqual(stats['strict'][:2], [0, 8])
        self.assertEqual(stats['same_image']['both_strict'][:2], [0, 4])
        self.assertEqual(stats['point_at_cue_ignoring_kind']['same_image'][:2], [4, 4])
        self.assertEqual(stats['next_ms_over_200'][:2], [48, 48])
        for change in (dict(forced=WAIT), dict(point=[]), dict(committed=[1]), dict(pcm=None),
                       dict(next_ms=250), dict(commit_ms=0), dict(observed=0), dict(line='click 1,2', raw='click 1,2')):
            with self.assertRaises(ValueError):
                check_steps(rows[:-1] + [{**rows[-1], **change}], delivered(t, 'clean'))

    def test_complete_reduction_rejects_omissions_reordering_and_edits(self):
        env = dict(case='environment', revision='0'*40, model=REVISION, schedule=schedule(), torch='2.8.0',
                   transformers='4.51.0', cuda='fixture', gpu='fixture', gpu_use='shared', code_sha256=CODE_SHA, shards=SHARDS)
        records = [env, *[dict(history=h, observations=[]) for h in HISTORIES]]
        records.extend(dict(**identity(t, h, name, mode), records=waits(t, mode)) for t, h, name, mode in order())
        lines = [(json.dumps(row) + '\n').encode() for row in records]
        lines.append(json.dumps(dict(case='complete', sha256=hashlib.sha256(b''.join(lines)).hexdigest(), peak_bytes=1)).encode())
        with TemporaryDirectory() as tmp, patch('native_spatial_stats.check_fit'):
            root = Path(tmp)
            log = root / 'evidence.jsonl'
            log.write_bytes(b''.join(lines))
            stats = reduce_log(root)
            self.assertEqual(len(stats['groups']), 12 * len(HISTORIES) * len(MODES))
            for bad in (lines[:-1], lines[:3] + lines[4:], lines[:4] + lines[3:], [lines[0]+b' ', *lines[1:]]):
                log.write_bytes(b''.join(bad))
                with self.assertRaises(ValueError):
                    reduce_log(root)


@unittest.skipUnless(os.environ.get('NATIVE_SPATIAL_OBJECTS'), 'requires the pinned local source snapshot')
class RandomBackbone(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from native_spatial_cpu import tiny
        cls.model, cls.processor = tiny(Path(os.environ['NATIVE_SPATIAL_OBJECTS']))

    def test_teacher_matches_existing_r2_and_only_changes_future_observations(self):
        import torch
        from native_spatial_fit import collect, initialize

        head = initialize(self.model, self.processor)['R2']
        a = Trial('choice', 'seen', 0, 0, 0, 1)
        trials = [a, replace(a, cue=1)]
        wait, _, _ = collect(self.model, self.processor, head, 'wait', trials)
        teacher, rivals, _ = collect(self.model, self.processor, head, 'teacher', trials)
        self.assertEqual(rivals, [trials[1].target, a.target])
        with torch.no_grad():
            old = Policy(self.model, self.processor, head, 'R2')
            old.collect = [[], [], []]
            for i, step in enumerate(a.steps()):
                old.forced = a.gold(i)
                old.decide(step)
                self.assertTrue(torch.equal(old.collect[0][-1][0], teacher[i][0]))
                self.assertEqual(torch.equal(wait[i][0], teacher[i][0]), i <= a.lead)

    def test_free_replay_sees_only_steps_never_gold_or_pair_metadata(self):
        import torch
        from native_head import clock
        from native_spatial_fit import Free, initialize

        heads = initialize(self.model, self.processor)
        with torch.no_grad():
            heads['R2'].rows[0].bias[1] = 10
        a = Trial('choice', 'novel', 0, 1, 1, 3)
        with torch.inference_mode(), patch.object(Trial, 'gold', side_effect=AssertionError), \
                patch.object(Trial, 'target', new=property(lambda _: self.fail('target read'))):
            for name in READOUTS:
                policy = Free(self.model, self.processor, heads, name)
                steps = list(stream(a.steps(), 'clean'))
                if name == 'paired':
                    rows = clock(policy, steps)
                    check_steps(json.loads(json.dumps(rows)), delivered(a, 'clean'))
                    self.assertTrue(all(r['cached'] == r['observed']+3 for r in rows))
                else:
                    policy.decide(steps[0][0])
                policy.forced = WAIT
                with self.assertRaises(ValueError):
                    policy.decide(steps[1][0])
                policy.forced = None
                with self.assertRaises(ValueError):
                    policy.decide(replace(steps[1][0], results=('hint',)))

    def test_repeated_fits_and_reloads_are_identical_and_evidence_is_checked(self):
        from native_spatial_fit import fit

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            reference = None
            for history in HISTORIES:
                file = root / f'{history}.safetensors'
                _, info = fit(self.model, self.processor, history, file)
                check_fit(info, history, root, reference)
                if history == 'wait':
                    reference = info['observations']
                    _, again = fit(self.model, self.processor, history, root / 'repeat.safetensors')
                    self.assertEqual(info, again)
                else:
                    self.assertNotEqual(info['observations'], reference)
                for change in (dict(sha256=''), dict(observations=info['observations'][:-1]), dict(after={})):
                    with self.assertRaises(ValueError):
                        check_fit({**info, **change}, history, root, reference)
                info['heads']['paired']['scores'][0][2] -= 100
                with self.assertRaisesRegex(ValueError, 'pair loss'):
                    check_fit(info, history, root, reference)
        self.assertFalse(any(p.requires_grad or p.grad is not None for p in self.model.parameters()))


if __name__ == '__main__':
    if os.environ.get('NATIVE_SPATIAL_OBJECTS'):
        import torch
        torch.set_num_threads(1)
        torch.set_num_interop_threads(1)
    unittest.main()
