import gzip
import hashlib
import json
from collections import Counter
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from native_data import batch, partition
from native_data.capture import audit, record
from native_data.cues import CASES as CUES, cue_scene
from native_data.episode import RATE, WAIT, dump, replay, rows, timeline
from native_data.feedback_pairs import CASES, PAIRS, check_recording, feedback_scene, paired
from native_data.isolation import Boundary, Excluded, signature
from native_data.overlap import coverage
from native_data.recordings import read_steps
from native_data.script import split_for_seed
from native_data.sound import CheckedClips, clip_path
from test_native_cues import Settings, markers
from test_native_partition import options
from voices.audio import write_wav


@pytest.fixture(scope="module")
def boundary():
    return Boundary([])


def scene(case, boundary, group=56004):
    return feedback_scene(group * len(CASES) + CASES.index(case), boundary)


def audio(s, **lengths):
    sizes = dict(request=(RATE + 37) * (1 if "stage" in s.lines else 2), aside=4 * RATE)
    tracks = markers(s, **{**sizes, **lengths})
    return CheckedClips(tracks, {k: dict(passed=True, error=0) for k in tracks})


async def capture(out, s, boundary, driver=None, **lengths):
    clips = audio(s, **lengths)
    ui = driver or Settings()
    await record(ui, s, clips, boundary, .2, out)
    root = out / "train" / s.metadata(.2)["id"]
    proof = out / "private" / (root.name + ".json.gz")
    steps = list(rows(root / "steps.jsonl"))
    commands = [step["i"] for step in steps if step["target"] != WAIT]
    episode = json.loads((root / "episode.json").read_text())
    assert len(episode["arrivals"]) == len(commands) == len(ui.clicks) - len(episode["takeover"])
    for number, i in enumerate(commands, 1):
        result, = steps[i + 1]["results"]
        assert result.startswith(f"Command results: cmd_{number} click at ") and result.endswith(": succeeded")
    return SimpleNamespace(root=root, proof=proof, scene=s, clips=clips, commands=commands, steps=steps,
                           turns={u["key"]: u for u in episode["utterances"]}, manual=episode["takeover"])


def blind(run):
    predicted = {step["i"] + 1 for step in run.steps if any(r.endswith(": succeeded") for r in step["results"])}
    first, *later = run.commands
    return (len(predicted.intersection(later)), len(predicted.difference(run.commands)),
            len(set(later) - predicted), int(first not in predicted))


def decisions(run, seen):
    history, cached = [], []
    for step, target in read_steps(run.root):
        assert set(vars(step)) == {"audio", "frame", "results"}
        new = hashlib.sha256(step.frame.tobytes()).digest() if step.frame else None
        cached.append(new or cached[-1])
        history.append((step.audio.tobytes(), new, step.results))
        assert seen.setdefault(tuple(history), target) == target
        history.append(target)
    return history[::2], cached


@pytest.mark.parametrize("group", [56004, 56013, 56016])
async def test_same_pivot_distinct_current_cached_and_full_prefix_inputs(group, boundary, tmp_path):
    runs = {case: await capture(tmp_path, scene(case, boundary, group), boundary) for case in CASES}
    go, late, done, resume, stop, manual, aside = runs.values()
    first, second = go.commands
    assert second == first + 2
    seen, inputs, screens = {}, {}, {}
    for case, run in runs.items():
        inputs[case], screens[case] = decisions(run, seen)
        assert run.commands[0] == first and run.steps[first]["target"] == go.steps[first]["target"]
        assert run.steps[first + 1]["results"] == go.steps[first + 1]["results"]
        assert run.steps[first + 1]["target"] == WAIT
        assert run.steps[first]["t1"] >= run.turns.get("stage", run.turns["request"])["t1"] + .42
    assert inputs["go"][:first + 1] == inputs["late"][:first + 1]
    assert inputs["late"][:second] == inputs["stop"][:second] == inputs["takeover"][:second]
    assert inputs["go"][second] == inputs["late"][second] == inputs["done"][second]
    pcm, new, results = inputs["go"][second]
    assert new is None and not results
    if go.scene.profile == "clean":
        assert not any(pcm)
    assert screens["late"][second] == screens["go"][first] != screens["go"][second]
    assert screens["go"][:second + 1] == screens["done"][:second + 1]
    assert inputs["go"][:first] != inputs["done"][:first]
    assert all(run.steps[second]["target"] == WAIT for run in (late, done, resume, stop, manual))
    arrived = first + late.scene.frame_gap
    assert late.commands == [first, arrived] and inputs["late"][arrived][1] == screens["go"][second]
    assert all(inputs["late"][i][1] is None for i in range(first + 1, arrived))
    assert resume.commands[1] > second and inputs["resume"][resume.commands[1]][1] is None
    assert resume.steps[resume.commands[1]]["t1"] >= resume.turns["resume"]["t1"] + .42
    assert stop.commands == done.commands == manual.commands == [first]
    for r in (stop, manual):
        assert r.turns["stop"]["t0"] == go.steps[first + 1]["t1"]
        assert r.turns["stop"]["t1"] < r.steps[arrived]["t1"]
        assert screens[r.scene.tactic.removeprefix("feedback_")][arrived] == screens["late"][arrived]
    click, = manual.manual
    assert click["target"] == go.steps[second]["target"] and click["t"] >= manual.turns["takeover"]["t1"] + .42
    assert aside.commands == go.commands
    stats = coverage(tmp_path / "train")
    ongoing, = [r for r in stats["sustained"] if r["marker"] == "user.aside"]
    assert ongoing["first_command"] == 1 and ongoing["command"] == 2
    assert sum(row.get("manual_click_in_wait", 0) for row in stats["groups"]) == 1
    assert {case: blind(r) for case, r in runs.items()} == {
        "go": (1, 1, 0, 1), "aside": (1, 1, 0, 1), "late": (0, 2, 1, 1), "resume": (0, 2, 1, 1),
        "done": (0, 1, 0, 1), "stop": (0, 1, 0, 1), "takeover": (0, 1, 0, 1)}


async def test_authorization_arrival_not_script_slot_controls_resumption(boundary, tmp_path):
    s = scene("resume", boundary)
    seen = {}
    earlier, later = [await capture(tmp_path / str(n), s, boundary, resume=n) for n in (RATE + 37, 3 * RATE + 37)]
    assert later.commands[0] == earlier.commands[0] and later.commands[1] == earlier.commands[1] + 10
    for run in (earlier, later):
        inputs, cached = decisions(run, seen)
        last = run.commands[1]
        assert run.steps[last]["t0"] < run.turns["resume"]["t1"] + .42 <= run.steps[last]["t1"]
        assert inputs[last][1:] == (None, ()) and cached[last] == cached[run.commands[0] + 1]


async def test_cross_recording_check_rejects_mismatched_pivot_or_contradictory_prefix(boundary, tmp_path):
    go = await capture(tmp_path, scene("go", boundary), boundary)
    done = await capture(tmp_path, scene("done", boundary), boundary)
    pivots, seen = {}, {}
    check_recording(go.scene, read_steps(go.root), pivots, seen)
    rewritten = [(step, target) for (step, _), (_, target) in zip(read_steps(go.root), read_steps(done.root))]
    with pytest.raises(ValueError, match="conflicting targets"):
        check_recording(done.scene, rewritten, pivots, seen)
    pivots[go.scene.sound_seed] = ("Command results: cmd_1 click at 640,360: succeeded",)
    with pytest.raises(ValueError, match="different first result"):
        check_recording(done.scene, read_steps(done.root), pivots, seen)


async def test_blind_timing_in_original_two_click_cues(boundary, tmp_path):
    for group in (13, 22):
        for case in ("plain", "aside", "hurry", "bystander"):
            s = cue_scene(group * len(CUES) + CUES.index(case), boundary)
            assert blind(await capture(tmp_path, s, boundary)) == (1, 1, 0, 1)


async def test_no_action_on_hidden_state_and_use_only_latest_visible_coordinates(boundary, tmp_path):
    s = scene("late", boundary)

    class Refresh(Settings):
        ticks = 0

        async def observe(self, now, end_request):
            if len(self.clicks) != 1:
                return await super().observe(now, end_request)
            self.ticks += 1
            if self.ticks < s.frame_gap - 1:
                return self.snapshot(), bytes([5]) * (1280 * 720 * 3)
            if self.ticks < s.frame_gap + 2:
                obs = self.snapshot()
                if self.ticks == s.frame_gap - 1:
                    obs.state["os"]["covered"] = list(obs.rects)
                return obs, bytes([6]) * (1280 * 720 * 3)
            self.controls = {**self.controls, "go_notif_chat": (768, 504)}
            return await super().observe(now, end_request)

    run = await capture(tmp_path, s, boundary, Refresh())
    first, second = run.commands
    assert second == first + s.frame_gap + 2
    assert run.steps[second]["target"] == "click 600,700"
    assert run.steps[second - 1]["frame"] == run.steps[second - 2]["frame"] != run.steps[first]["frame"]
    assert len(list(rows(run.root / "frames.jsonl"))) == 4
    with gzip.open(run.proof, "rt") as f:
        proof = json.load(f)
    assert len(proof["captured"]) == 5
    assert proof["captured"][1][1] not in {sha for _, sha in proof["frames"]}


async def test_reject_late_stop_and_failed_execution_without_publishing(boundary, tmp_path):
    ui = Settings()
    with pytest.raises(Excluded, match="missed stop"):
        await capture(tmp_path, scene("stop", boundary), boundary, ui, stop=RATE * 4)
    assert len(ui.clicks) == 2

    class Failed(Settings):
        async def execute(self, cmd):
            raise Excluded("failed desktop command")

    with pytest.raises(Excluded, match="failed desktop command"):
        await capture(tmp_path, scene("go", boundary), boundary, Failed())
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("alter", ["frame", "result", "command"])
async def test_private_audit_rejects_retiming_even_with_consistent_public_replay(alter, tmp_path, boundary):
    r = await capture(tmp_path, scene("late", boundary), boundary)
    meta = r.scene.metadata(.2)
    event = json.loads((r.root / "episode.json").read_text())
    frames = list(rows(r.root / "frames.jsonl"))
    if alter == "frame":
        earlier = r.steps[r.commands[0] + 1]["t1"]
        path = f"frames/{round(earlier * 1000)}.png"
        (r.root / frames[1]["path"]).rename(r.root / path)
        frames[1].update(t=earlier, path=path)
        (r.root / "frames.jsonl").write_text("".join(map(dump, frames)))
        with gzip.open(r.proof, "rt") as f:
            proof = json.load(f)
        proof["frames"][1][0] = earlier
        with gzip.open(r.proof, "wt") as f:
            f.write(dump(proof))
    elif alter == "result":
        event["arrivals"][0]["t"] = r.steps[r.commands[0]]["t1"]
        (r.root / "episode.json").write_text(dump(event))
    else:
        r.steps[r.commands[0] + 2]["target"] = r.steps[r.commands[1]]["target"]
    steps = timeline(meta, frames, event["arrivals"], (row["target"] for row in r.steps))
    (r.root / "steps.jsonl").write_text("".join(map(dump, steps)))
    assert len(list(replay(r.root))) == len(r.steps)
    with pytest.raises(ValueError, match="frame delivery|event mismatch|policy mismatch"):
        audit(r.root, r.proof, r.scene, r.clips, boundary, .2)


def test_explicit_train_only_and_no_window_or_text_leak(boundary):
    s = scene("stop", boundary)
    assert partition.scene_for("train", s.seed, boundary).tactic != s.tactic
    for split in ("dev", "holdout"):
        with pytest.raises(ValueError, match="training only"):
            feedback_scene(s.seed, boundary, split=split)
        other = next(i for i in range(100) if split_for_seed(i) == split)
        with pytest.raises(Excluded, match="other split"):
            feedback_scene(other, boundary)
    b = Boundary([])
    b.add([signature(" ".join(line.text for line in s.lines.values()))])
    with pytest.raises(Excluded, match="reserved sentence"):
        feedback_scene(s.seed, b)
    for window in ((98, 7), (1099, 7), (0, 7), (392001, 7), (392000, 6), (120001, 7)):
        with pytest.raises(ValueError):
            partition.windows(options(duplex_dev=(120000, 240), feedback_pairs=window))
    assert not any(paired({scene("go", boundary).seed, scene("late", boundary, 56016).seed}).values())


@pytest.mark.parametrize("flags", ["--split dev", "--split holdout", "--cues", "--duplex-dev x", "--seconds .1", "--start 0", "--count 1"])
def test_incompatible_flags_rejected_before_opening_plan(flags, tmp_path, monkeypatch):
    manifest = tmp_path / "manifest"
    manifest.touch()
    monkeypatch.setattr("sys.argv", ["batch", "record", "--exclude", str(manifest), "--feedback-pairs", "missing", *flags.split()])
    with pytest.raises(SystemExit) as rejected:
        batch.main()
    assert rejected.value.code == 2


def test_partition_cached_clips_resume_and_cross_root_audit(tmp_path, boundary, monkeypatch):
    first = scene("go", boundary).seed
    args = options(feedback_pairs=(first, len(CASES)), dev_voices=(0, 0))
    read = partition.read_root
    monkeypatch.setattr(partition, "read_root", lambda root, *a: [] if root == args.pilot else read(root, *a))
    plan = partition.partition(args, boundary)
    assert plan["feedback_pairs"]["start_count"] == [[first, len(CASES)]]
    assert sum(plan["feedback_pairs"]["eligible_pairs"].values()) == len(PAIRS)
    cli = SimpleNamespace(feedback_pairs=tmp_path / "plan", exclude=tmp_path / "exclude", action="record", split="train",
                          out=tmp_path / "out", clips=tmp_path / "clips", seconds=.2, steps=1, workers=1, display_base=49389, cues=False)
    cli.exclude.write_bytes(b"fixture")
    cli.feedback_pairs.write_text(dump(dict(**plan, plan_digest=batch.plan_digest(cli.exclude, plan))))
    with pytest.raises(ValueError, match="speech cache"):
        batch.partition_seeds(cli, "feedback_pairs")
    for mode, report in plan.items():
        if not isinstance(report, dict):
            continue
        for start, count in report["start_count"]:
            for seed in range(start, start + count):
                s = partition.scene_for(mode, seed, boundary)
                for key, track in audio(s).tracks.items():
                    line = s.lines[key]
                    path = clip_path(cli.clips, line)
                    path.parent.mkdir(parents=True, exist_ok=True)
                    write_wav(path, track)
                    check = dict(key=line.key, checker="fixture", passed=True, error=0, sha256=hashlib.sha256(path.read_bytes()).hexdigest())
                    path.with_suffix(".json").write_text(dump(check))
    args.clips = cli.clips
    plan = partition.partition(args, boundary)
    cli.feedback_pairs.write_text(dump(dict(**plan, plan_digest=batch.plan_digest(cli.exclude, plan))))
    cli.exclude.write_bytes(b"changed")
    with pytest.raises(ValueError, match="changed partition"):
        batch.partition_seeds(cli, "feedback_pairs")
    cli.exclude.write_bytes(b"fixture")
    cli.feedback_pairs = batch.partition_seeds(cli, "feedback_pairs")
    with pytest.raises(ValueError, match="outside feedback"):
        batch.planned(cli, first - 1, boundary)
    opened = Counter()

    class FakeDesktop(Settings):
        def __init__(self, display):
            super().__init__()

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        async def open(self, s):
            opened[s.seed] += 1

        def reset(self):
            Settings.__init__(self)

    monkeypatch.setattr(batch, "Browser", FakeDesktop)
    monkeypatch.setattr(Boundary, "load", lambda path: boundary)
    monkeypatch.setattr(batch.shutil, "disk_usage", lambda _: SimpleNamespace(free=6 * 1024**3))
    (cli.out / "private").mkdir(parents=True)
    for limit in (1, 0):
        cli.steps = limit
        progress = SimpleNamespace(value=batch.verify(cli, boundary), get_lock=nullcontext)
        batch.run_lane(cli, 0, progress)
        assert batch.verify(cli, boundary) == progress.value
        assert len(opened) == (1 if limit else len(CASES))
    assert opened == Counter(cli.feedback_pairs)
    args.recorded = [("feedback_pairs", cli.out)]
    report = partition.partition(args, boundary)["feedback_pairs"]
    assert report["recorded_pairs"] == report["eligible_pairs"]
    assert sum(report["blind"].values(), Counter()) == dict(hit=2, extra=9, missed_later=2, missed_first=7)
    args.recorded *= 2
    with pytest.raises(ValueError, match="duplicate recording"):
        partition.partition(args, boundary)
