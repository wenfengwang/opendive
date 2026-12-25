import hashlib
import json
from dataclasses import replace
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw

from closed_loop.tasks import Obs, contains
from closed_loop.world import SPECS
from native_data import batch, focus_pairs, partition
from native_data.capture import record
from native_data.episode import WAIT, dump, rows
from native_data.focus_pairs import CASES, TACTICS, check_recording, focus_scene
from native_data.isolation import KOKORO_BY_ID, Boundary, Excluded, signature
from native_data.overlap import coverage
from native_data.recordings import read_steps
from native_data.sound import CheckedClips
from route_c import gen
from test_native_cues import markers
from test_native_partition import example, options


@pytest.fixture(scope="module")
def boundary():
    return Boundary([])


def journal(case, boundary, start=399448):
    return focus_scene(start + CASES.index(case), boundary)


def clips(scene, _=None):
    return CheckedClips(markers(scene), {"request": dict(passed=True, error=0)})


class Journal:
    def __init__(self, scene):
        spec = SPECS[gen.key_for(scene.seed)]
        self.colors = spec["theme"]["vars"]
        block, = spec["blocks"]
        drawer, = block["items"]
        section, = drawer["sections"]
        self.items = section["items"]
        assert drawer["type"] == "accordion" and not spec["nav"]
        assert all(item["type"] == "input" and not item["placeholder"] and "enter" not in item for item in self.items)
        self.opened = bool(drawer["open"])
        self.focus = None
        self.values = {item["id"]: item["value"] for item in self.items}
        self.log = []
        self.fault = None
        self.cache = None

    def screen(self):
        rects = {"trail": (300, 124, 980, 164)}
        values = {"notes": ["trail"] if self.opened else []}
        image = Image.new("RGB", (1280, 720), self.colors["card"])
        draw = ImageDraw.Draw(image)
        if self.fault != "heading":
            draw.text((310, 138), "Trail notes", self.colors["fg"])
        if self.opened:
            values.update(self.values)
            for item, y in zip(self.items, (196, 340), strict=True):
                name = item["id"]
                rects[name] = (320, y, 960, y + 40)
                if self.fault != "label":
                    label = "Identical" if self.fault == "same" else item["label"]
                    draw.text((320, y - 20), label, self.colors["muted"])
                if name == self.focus and self.fault != "ring":
                    draw.rectangle((318, y - 2, 961, y + 41), outline=self.colors["accent"], width=2)
                draw.rectangle((320, y, 959, y + 39), fill=self.colors["input"], outline=self.colors["border"])
                if self.fault != "value":
                    draw.text((332, y + 13), self.values[name], self.colors["fg"])
                if name == self.focus:
                    draw.line((331, y + 9, 331, y + 30), fill=self.colors["fg"])
        state = dict(ready=True, values=values, focus=self.focus, overlay=self.fault == "covered")
        return Obs(state, rects), image.tobytes()

    async def observe(self, now, end_request):
        if not self.cache:
            self.cache = self.screen()
        return self.cache

    async def execute(self, cmd):
        if cmd["type"] == "computer.click":
            hit, = [k for k, box in self.cache[0].rects.items() if contains(box, cmd["at"])]
            if hit == "trail":
                self.opened = not self.opened
                self.focus = None
            else:
                self.focus = hit
        else:
            assert cmd["type"] in ("computer.type", "computer.text") and self.focus
            self.values[self.focus] += cmd["text"]
        self.log.append(cmd)
        self.cache = None


async def capture(scene, boundary, out, ui=None):
    ui = ui or Journal(scene)
    await record(ui, scene, clips(scene), boundary, .2, out)
    root = out / "train" / scene.metadata(.2)["id"]
    steps = list(rows(root / "steps.jsonl"))
    commands = [(step["i"], step["target"]) for step in steps if step["target"] != WAIT]
    assert len(ui.log) == len(commands) + int(scene.setup is not None)
    assert ui.values == {scene.field: scene.word, scene.other: ""}
    events = json.loads((root / "episode.json").read_text())
    assert not events["takeover"] and len(events["arrivals"]) == len(commands)
    for count, (i, command) in enumerate(commands, 1):
        assert steps[i]["t1"] >= events["utterances"][0]["t1"] + .42
        assert steps[i + 1]["results"][0].startswith(f"Command results: cmd_{count} ")
        assert steps[i + 1]["target"] == WAIT
    return SimpleNamespace(root=root, steps=steps, commands=commands, scene=scene)


@pytest.mark.parametrize("start", [399448, 399462])
async def test_same_request_needs_current_visual_evidence(start, tmp_path, boundary, monkeypatch):
    runs = [await capture(journal(case, boundary, start), boundary, tmp_path) for case in CASES]
    empty, ready, other, filled, reveal, reverse, complete = runs
    assert len({r.scene.lines["request"] for r in runs}) == 1
    assert len({r.scene.sound_seed for r in runs}) == 1
    i, click = empty.commands[0]
    enter = f'type "{empty.scene.word}"'
    assert click == ("click 500,300" if start == 399448 else "click 500,500")
    assert empty.commands == other.commands == [(i, click), (i + 2, enter)]
    assert ready.commands == [(i, enter)] and not filled.commands
    assert complete.commands == [(i, "click 500,200")]
    assert reveal.commands == complete.commands + [(i + 2, click), (i + 4, enter)]
    assert reverse.commands == complete.commands + [(i + 2, "click 500,500" if start == 399448 else "click 500,300"), (i + 4, enter)]
    assert len({r.steps[i + 1]["results"][0] for r in (reveal, reverse, complete)}) == 1
    assert len({r.steps[i]["frame"] for r in runs}) == 1
    pivots, decisions, images = {}, {}, {}
    for r in runs:
        check_recording(r.scene, read_steps(r.root), pivots, decisions)
        assert all(s["target"] == WAIT and not s["results"] for s in r.steps[:i])
        seen = []
        for step, target in read_steps(r.root):
            assert set(vars(step)) == {"audio", "frame", "results"}
            seen.append(hashlib.sha256(step.frame.tobytes()).digest() if step.frame else seen[-1])
        images[r.scene.case] = seen
    assert len({imgs[i] for imgs in images.values()}) == 5
    assert all(images[case][:i + 1] == images["reveal"][:i + 1] for case in ("reverse", "complete"))
    assert len({images[case][i + 1] for case in ("reveal", "reverse", "complete")}) == 3
    assert images["empty"][i + 1] == images["ready"][i] == images["other"][i + 1]
    assert images["ready"][i + 1] == images["filled"][i]
    cli = SimpleNamespace(split="train", out=tmp_path, clips=None, seconds=.2, cues=False, action="audit",
                          focus_pairs=tuple(range(start, start + len(CASES))))
    monkeypatch.setattr(batch, "clips_for", clips)
    assert batch.verify(cli, boundary) == sum(len(r.steps) for r in runs)
    assert coverage(tmp_path / "train")["episodes"] == dict.fromkeys(TACTICS, 1)
    args = options(focus_pairs=(start, len(CASES)), dev_voices=(0, 0), recorded=[("focus_pairs", tmp_path)])
    read = partition.read_root
    monkeypatch.setattr(partition, "read_root", lambda root, *a: [] if root == args.pilot else read(root, *a))
    report = partition.partition(args, boundary)["focus_pairs"]
    assert report["recorded_groups"] == report["eligible_groups"] == {"en": 1, "zh": 0}


async def test_same_program_follows_changed_order_and_waits_for_visible_change(tmp_path, boundary):
    scene = journal("reveal", boundary)

    class Stale(Journal):
        async def execute(self, cmd):
            old = self.cache
            await super().execute(cmd)
            if len(self.log) == 1:
                self.items.reverse()
                self.stale = old
                self.delay = 3

        async def observe(self, now, end_request):
            if self.log and self.delay:
                self.delay -= 1
                return self.stale
            return await super().observe(now, end_request)

    r = await capture(scene, boundary, tmp_path, Stale(scene))
    i = r.commands[0][0]
    assert r.commands[1] == (i + 4, "click 500,500")
    assert r.steps[i + 1]["results"] and all(s["target"] == WAIT for s in r.steps[i + 1:i + 4])
    assert r.steps[i + 3]["frame"] == r.steps[i]["frame"] != r.steps[i + 4]["frame"]


@pytest.mark.parametrize("case,fault", [("ready", "ring"), ("other", "ring"), ("empty", "ring"),
                                       ("filled", "value"), ("complete", "value"), ("reverse", "label"), ("empty", "covered"),
                                       ("reverse", "same"), ("reveal", "heading")])
async def test_private_state_without_visible_evidence_never_published(case, fault, tmp_path, boundary):
    scene = journal(case, boundary)
    ui = Journal(scene)
    ui.fault = fault
    with pytest.raises(Excluded, match="journal pixels"):
        await capture(scene, boundary, tmp_path, ui)
    assert not list(tmp_path.iterdir()) and all(cmd["type"] == "computer.click" for cmd in ui.log)


async def test_misdirected_write_aborts_without_retry(tmp_path, boundary):
    scene = journal("other", boundary)

    class WrongField(Journal):
        async def execute(self, cmd):
            if "text" in cmd:
                self.focus = scene.other
            await super().execute(cmd)

    ui = WrongField(scene)
    with pytest.raises(Excluded, match="journal pixels"):
        await capture(scene, boundary, tmp_path, ui)
    assert not list(tmp_path.iterdir()) and sum("text" in cmd for cmd in ui.log) == 1


async def test_conflicting_targets_with_identical_full_input_are_rejected(tmp_path, boundary):
    empty = await capture(journal("empty", boundary), boundary, tmp_path)
    ready = await capture(journal("ready", boundary), boundary, tmp_path)
    decisions, pivots = {}, {}
    check_recording(empty.scene, read_steps(empty.root), pivots, decisions)
    substituted = ((step, target) for (step, _), (_, target) in zip(read_steps(empty.root), read_steps(ready.root)))
    with pytest.raises(ValueError, match="identical visible history"):
        check_recording(ready.scene, substituted, pivots, decisions)


def test_opt_in_only_complete_training_groups_and_isolated_words(boundary):
    scene = journal("empty", boundary)
    assert partition.scene_for("train", scene.seed, boundary).tactic != scene.tactic
    assert journal("ready", boundary, 399511).task.lang == "zh"
    for split in ("dev", "holdout"):
        with pytest.raises(ValueError, match="training only"):
            focus_scene(scene.seed, boundary, split=split)
    with pytest.raises(Excluded, match="incomplete training"):
        focus_scene(399455, boundary)
    with pytest.raises(ValueError, match="incomplete focus group"):
        focus_pairs.complete({scene.seed, scene.seed + 1})
    for window in ((399449, 7), (399448, 6), (392000, 7), (120001, 7), (98, 7)):
        with pytest.raises(ValueError):
            partition.windows(options(duplex_dev=(120000, 240), feedback_pairs=(392000, 7), focus_pairs=window))
    b = Boundary([])
    b.add([signature(scene.word)])
    with pytest.raises(Excluded, match="reserved sentence"):
        journal("filled", b)


def test_old_partitions_unchanged_but_no_pilot_or_recorded_voice_reuse(tmp_path, boundary, monkeypatch):
    scene = journal("empty", boundary)
    voice = scene.lines["request"].voice
    old = example("different", "A remark from the hallway", voice)
    args = options(dev_voices=(0, 0))
    monkeypatch.setattr(partition, "read_root", lambda *a: [])
    before = partition.partition(args, boundary, reuse_pilot_voices_for_training=True)
    args.focus_pairs = (scene.seed, len(CASES))
    report = partition.partition(args, boundary, reuse_pilot_voices_for_training=True)
    assert {k: report[k] for k in before} == before
    assert report["focus_pairs"]["start_count"] == [[scene.seed, len(CASES)]]
    path = tmp_path / "plan"
    cli = SimpleNamespace(action="plan", exclude=tmp_path / "manifest", focus_pairs=path, split="train", cues=False)
    cli.exclude.write_bytes(b"fixture")
    path.write_text(dump(dict(**report, plan_digest=batch.plan_digest(cli.exclude, report))))
    seeds = batch.partition_seeds(cli, "focus_pairs")
    cli.action = "record"
    with pytest.raises(ValueError, match="speech cache"):
        batch.partition_seeds(cli, "focus_pairs")
    cli.focus_pairs = seeds
    with pytest.raises(ValueError, match="outside focus"):
        batch.planned(cli, scene.seed - 1, boundary)
    monkeypatch.setattr(partition, "read_root", lambda *a: [(old, partition.texts(old))])
    plan = partition.partition(args, boundary, reuse_pilot_voices_for_training=True)
    assert plan["focus_pairs"]["rejected"] == {"pilot voice": len(CASES)}
    args.recorded = [("train", tmp_path)]
    monkeypatch.setattr(partition, "read_root", lambda root, *a: [] if root == args.pilot else [(old, partition.texts(old))])
    plan = partition.partition(args, boundary, reuse_pilot_voices_for_training=True)
    assert plan["focus_pairs"]["rejected"] == {"voice partition": len(CASES)}
    monkeypatch.setitem(KOKORO_BY_ID, "alias", replace(KOKORO_BY_ID[voice], id="alias"))
    old = example("different", "A remark from the hallway", "alias")
    plan = partition.partition(args, boundary, reuse_pilot_voices_for_training=True)
    assert plan["focus_pairs"]["rejected"] == {"voice partition": len(CASES)}


@pytest.mark.parametrize("flag", ["--split dev", "--cues", "--duplex-dev x", "--feedback-pairs x", "--steps 10", "--start 0", "--seconds .1"])
def test_record_flags_cannot_bypass_private_plan(flag, monkeypatch, tmp_path):
    manifest = tmp_path / "manifest"
    manifest.touch()
    monkeypatch.setattr("sys.argv", ["batch", "record", "--exclude", str(manifest), "--focus-pairs", "missing", *flag.split()])
    with pytest.raises(SystemExit) as rejected:
        batch.main()
    assert rejected.value.code == 2
