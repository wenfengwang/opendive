"""Replay held-out observations with the live backend's own generated history. Not closed-loop success."""

import argparse
import json
from pathlib import Path

from sd_server.native.base import MODEL_ID
from sd_server.native.layout import WAIT

from .data import read_steps, recordings
from .metrics import Accuracy


def evaluate(backend, paths, *, on_step=None):
    scores = Accuracy()
    invalid = acted_on_wait = 0
    for path in paths:
        backend.reset('')
        for i, (step, target) in enumerate(read_steps(path), start=1):
            for result in step.results:
                backend.add_text(result)
            backend.prefill(step.audio, step.frame, i * backend.config.step_seconds)
            list(backend.generate())
            observation = backend.trace[-1]
            if observation['interrupted']:
                raise RuntimeError('interrupted replay')
            if on_step is not None:
                on_step(path.name, i, observation)
            valid = not observation['invalid']
            invalid += int(not valid)
            line = observation['line']
            scores.record(target, valid and line == target)
            acted_on_wait += int(valid and line != WAIT and target == WAIT)
    return dict(episodes=len(paths), invalid=invalid, non_wait_on_wait=acted_on_wait, open_loop=scores.report())


def main():
    p = argparse.ArgumentParser(allow_abbrev=False, description=__doc__)
    p.add_argument('--data', type=Path, required=True)
    p.add_argument('--regression', type=Path, required=True)
    p.add_argument('--split', choices=['dev', 'holdout'], default='dev')
    p.add_argument('--model', default=MODEL_ID)
    p.add_argument('--checkpoint', type=Path)
    p.add_argument('--layout', choices=['turns', 'segments'], default='turns')
    p.add_argument('--step-seconds', type=float, default=.2)
    p.add_argument('--max-output', type=int, default=48)
    args = p.parse_args()
    from native_data.isolation import Boundary
    from sd_server.native.backend import NativeBackend

    paths = recordings(args.data, args.split, args.step_seconds, Boundary.load(args.regression))
    backend = NativeBackend(args.model, checkpoint=args.checkpoint, layout=args.layout, step_seconds=args.step_seconds,
                            max_new_tokens=args.max_output)
    try:
        result = evaluate(backend, paths)
        print(json.dumps(dict(split=args.split, layout=backend.config.manifest(), **result)))
    finally:
        backend.close()


if __name__ == '__main__':
    main()
