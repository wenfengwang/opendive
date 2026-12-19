"""Read-only capture planning and cross-root checks, not a substitute for batch audit."""

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

if __name__ == "__main__":
    sys.path[:0] = [str(Path(__file__).resolve().parents[i] / name) for i, name in ((1, ""), (2, "src"))]

from closed_loop.world import SPECS
from native_data import feedback_pairs, focus_pairs
from native_data.batch import plan_digest, planned
from native_data.cues import CASES
from native_data.duplex_dev import GROUP, duplex_scene, paired
from native_data.episode import dump, parse, require, rows
from native_data.isolation import VOICES, Boundary, Excluded, signature
from native_data.script import texts
from native_data.sound import clips_for
from native_train.data import read_steps, recordings

MODES = ("cues", "train", "dev")


def windows(args):
    occupied = [range(args.pilot_end)]
    result = {}
    for mode in (*MODES, "duplex_dev", "feedback_pairs", "focus_pairs"):
        if mode not in MODES and not getattr(args, mode, None):
            continue
        start, count = getattr(args, mode)
        require(start >= 0 and count > 0, "invalid window")
        if mode == "duplex_dev":
            require(start % GROUP == 0, "reserve entire first duplex sound group")
        if mode in ("feedback_pairs", "focus_pairs"):
            size = len(focus_pairs.CASES if mode == "focus_pairs" else feedback_pairs.CASES)
            require(start % size == count % size == 0, f"reserve whole {mode.split('_')[0]} sound groups")
        seeds = range(start, start + count)
        result[mode] = seeds
        occupied.append(seeds)
        if mode == "cues":
            occupied.append(range(start // len(CASES), seeds[-1] // len(CASES) + 1))
    for i, left in enumerate(occupied):
        for right in occupied[:i]:
            require(left.stop <= right.start or right.stop <= left.start, "overlapping episode or sound seeds")
    return result


def ranges(seeds):
    result = []
    for seed in sorted(seeds):
        if result and sum(result[-1]) == seed:
            result[-1][1] += 1
        else:
            result.append([seed, 1])
    return result


def scene_for(mode, seed, boundary):
    SPECS.clear()
    if mode == "duplex_dev":
        return duplex_scene(seed, boundary, split="dev")
    if mode == "feedback_pairs":
        return feedback_pairs.feedback_scene(seed, boundary)
    if mode == "focus_pairs":
        return focus_pairs.focus_scene(seed, boundary)
    split = "dev" if mode == "dev" else "train"
    return planned(SimpleNamespace(split=split, cues=mode == "cues"), seed, boundary)


def read_root(root, mode, boundary, seen, allowed):
    split = "dev" if mode in ("dev", "duplex_dev") else "train"
    for path in recordings(root, split, .2, boundary):
        meta = json.loads((path / "meta.json").read_text())
        seed = meta["seed"]
        require(seed not in seen, "duplicate recording across roots")
        require(seed in allowed, "recording outside partition")
        seen.add(seed)
        scene = scene_for(mode, seed, boundary)
        require(meta == scene.metadata(.2), "unexpected recording mode or metadata")
        turns = json.loads((path / "episode.json").read_text())["utterances"]
        actual = [(t["key"], t["text"], t["voice_id"], t["speaker"]) for t in turns]
        expected = [(k, line.text, line.voice, line.speaker) for k, line in scene.lines.items()]
        require(sorted(actual) == sorted(expected), "recorded lines differ from plan")
        content = texts(scene)
        for step in rows(path / "steps.jsonl"):
            cmd = parse(step["target"], meta["screen"])
            if cmd and "text" in cmd:
                content.add(cmd["text"])
        yield scene, content


def outside(previous):
    # Keep the generator's boundary immutable: changing its voice pool or task pool redraws scenes.
    guard = Boundary([])
    guard.add(map(signature, previous))
    return guard


def category(scene):
    return f"{scene.task.lang}/{scene.tactic}"


def partition(args, boundary, *, reuse_pilot_voices_for_training=False):
    spans = windows(args)
    require(all(mode in spans for mode, _ in args.recorded), "unknown recording mode or missing window")
    seen, previous = set(), set()
    pilot = {}
    for split in ("train", "dev"):
        pilot[split] = set()
        for scene, content in read_root(args.pilot, split, boundary, seen, range(args.pilot_end)):
            pilot[split].update(line.voice for line in scene.lines.values())
            previous.update(content)
    used = pilot["train"] | pilot["dev"]
    dev = set()
    for lang, count in zip(("en", "zh"), args.dev_voices, strict=True):
        available = sorted(v.id for v in VOICES if v.lang == lang and v.id not in boundary.voices | used)
        require(0 <= count <= len(available), "invalid dev voice reservation")
        dev.update(available[:count])
    result = dict(pilot_episodes=len(seen), pilot_shared_voices=len(pilot["train"] & pilot["dev"]))
    if reuse_pilot_voices_for_training:
        result["reuse_pilot_voices_for_training"] = True
    recorded = previous.copy()
    recorded_voices = used.copy()
    for mode, seeds in spans.items():
        development = mode in ("dev", "duplex_dev")
        focus = mode == "focus_pairs"
        if focus:
            reserved = focus_pairs.reserved_voices(boundary.voices | recorded_voices | dev)
        pairs = {"duplex_dev": paired, "feedback_pairs": feedback_pairs.paired}.get(mode)
        guard = outside(previous | recorded if pairs or focus else previous)
        content, eligible = set(), set()
        raw, kept, rejected, speech, failed = (Counter() for _ in range(5))
        for seed in seeds:
            try:
                scene = scene_for(mode, seed, boundary)
                key = category(scene)
                raw[key] += 1
                voices = {line.voice for line in scene.lines.values()}
                if voices & used and (focus or development or not reuse_pilot_voices_for_training):
                    raise Excluded("pilot voice")
                if (voices - dev if development else voices & dev) or (focus and voices & reserved):
                    raise Excluded("voice partition")
                lines = texts(scene)
                if focus:
                    lines.add(scene.word)
                for text in sorted(lines):
                    boundary.text(text)
            except Excluded as e:
                rejected[str(e)] += 1
                continue
            try:
                for text in lines:
                    guard.text(text)
            except Excluded:
                rejected["text in previous partition"] += 1
                continue
            content.update(lines)
            kept[key] += 1
            if args.clips:
                try:
                    clips_for(scene, args.clips)
                except Excluded as e:
                    failed[key, str(e)] += 1
                    continue
                speech[key] += 1
            eligible.add(seed)
        previous.update(content)
        runs = ranges(eligible)
        report = dict(planned=raw, selected=kept, rejected=rejected, runs=len(runs))
        if pairs:
            report["eligible_pairs"] = pairs(eligible)
        if focus:
            report["eligible_groups"] = focus_pairs.complete(eligible)
        if args.ranges:
            report["start_count"] = runs
        if args.clips:
            report.update(speech_passed=speech, speech_failed={f"{k}/{why}": n for (k, why), n in failed.items()})
        roots = [Path(root) for kind, root in args.recorded if kind == mode]
        if roots:
            check = outside(recorded)
            report["recorded"] = Counter()
            if mode == "feedback_pairs" or focus:
                pivots, decisions = {}, {}
            if mode == "feedback_pairs":
                report["blind"] = {}
            for root in roots:
                for scene, lines in read_root(root, mode, boundary, seen, eligible):
                    for text in lines:
                        boundary.text(text)
                        check.text(text)
                    recorded.update(lines)
                    recorded_voices.update(line.voice for line in scene.lines.values())
                    report["recorded"][category(scene)] += 1
                    if mode == "feedback_pairs" or focus:
                        steps = read_steps(root / "train" / scene.metadata(.2)["id"])
                        if focus:
                            focus_pairs.check_recording(scene, steps, pivots, decisions)
                        else:
                            counts = feedback_pairs.check_recording(scene, steps, pivots, decisions)
                            report["blind"].setdefault(category(scene), Counter()).update(counts)
            if pairs:
                report["recorded_pairs"] = pairs(eligible & seen)
            if focus:
                report["recorded_groups"] = focus_pairs.complete(eligible & seen)
        result[mode] = report
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    p.add_argument("--exclude", type=Path, required=True)
    p.add_argument("--pilot", type=Path, required=True, help="previously audited regular train and dev root")
    p.add_argument("--pilot-end", type=int, required=True, help="reserve [0, end), including rejected attempts")
    p.add_argument("--reuse-pilot-voices-for-training", action="store_true",
                   help="allow non-frozen pilot voices in cues/train only; still exclude pilot recordings, seeds and texts")
    p.add_argument("--dev-voices", type=int, nargs=2, required=True, metavar=("EN", "ZH"),
                   help="first N unused voices sorted by ID in each language; rest for training")
    for mode in MODES:
        p.add_argument("--" + mode, type=int, nargs=2, required=True, metavar=("START", "COUNT"))
    p.add_argument("--duplex-dev", type=int, nargs=2, metavar=("START", "COUNT"), help=f"optional separate dev window starting at a multiple of {GROUP}")
    p.add_argument("--feedback-pairs", type=int, nargs=2, metavar=("START", "COUNT"), help="optional separate train window of complete feedback groups")
    p.add_argument("--focus-pairs", type=int, nargs=2, metavar=("START", "COUNT"), help="optional train window of complete journal groups")
    p.add_argument("--ranges", action="store_true", help="private contiguous [start, count] pairs for selected candidates only")
    p.add_argument("--clips", type=Path, help="complete speech cache for selected candidates")
    p.add_argument("--recorded", nargs=2, action="append", default=[], metavar=("MODE", "ROOT"),
                   help="repeat for each audited output, mode dev/duplex_dev/cues/train/feedback_pairs/focus_pairs")
    args = p.parse_args()
    if args.focus_pairs and not (args.duplex_dev and args.feedback_pairs):
        p.error("--focus-pairs must retain both --duplex-dev and --feedback-pairs windows")
    require(args.exclude.is_file(), "use a frozen exclusion manifest")
    report = partition(args, Boundary.load(args.exclude), reuse_pilot_voices_for_training=args.reuse_pilot_voices_for_training)
    if (args.duplex_dev or args.feedback_pairs or args.focus_pairs) and args.ranges:
        report["plan_digest"] = plan_digest(args.exclude, report)
    print(dump(report), end="")


if __name__ == "__main__":
    main()
