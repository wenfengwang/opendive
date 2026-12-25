import json
from dataclasses import replace
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw

from closed_loop.tasks import Obs, contains
from closed_loop.world import SPECS
from native_data import batch, partition
from native_data.capture import record
from native_data.clarify_pairs import CASES, MONTHS, TACTICS, check_recording, clarify_scene, matches
from native_data.episode import RATE, WAIT, dump, rows
from native_data.isolation import Boundary, Excluded, signature
from native_data.overlap import coverage
from native_data.recordings import read_steps
from native_data.script import Script
from native_data.sound import CheckedClips
from route_c import gen
from test_native_cues import COMMON, markers
from test_native_partition import example, options


@pytest.fixture(scope="module")
def boundary():
    return Boundary([])


def scene(case, boundary, start=402006):
    return clarify_scene(start + CASES.index(case), boundary)


def clips(s, _=None):
    sound = replace(s, lines={k: replace(line, speaker="user") for k, line in s.lines.items()})
    return CheckedClips(markers(sound), {k: dict(passed=True, error=0) for k in s.lines})


def test_exact_name_and_month_or_reject_instead_of_guessing():
    boiler = dict(id="r1", title="Boiler inspection", meta="April")
    roof = dict(id="r2", title="Roof inspection", meta="October")
    other = dict(roof, title=boiler["title"])
    assert matches([roof, boiler], boiler["title"]) == ["r1"]
    assert matches([boiler, other], boiler["title"]) == ["r1", "r2"]
    assert matches([boiler, other], boiler["title"], "October") == ["r2"]
    for visible, month in (([roof], None), ([roof, boiler], "October"), ([other, boiler], "June"),
                           ([boiler, dict(other, meta="April")], None), ([boiler, other, dict(other, meta="June")], None)):
        with pytest.raises(Excluded, match="exact archive match"):
            matches(visible, boiler["title"], month)


class ArchiveUI:
    def __init__(self, s, fault=None):
        self.key = gen.key_for(s.seed)
        spec = SPECS[self.key]
        block, = spec["blocks"]
        items, = block["items"]
        assert items["type"] == "list" and not spec["nav"]
        self.rows = list(items["rows"])
        assert all(set(row) == {"id", "title", "meta"} for row in self.rows)
        self.card = s.card
        self.fault = fault
        self.opened = []
        self.commands = []
        self.cache = None

    async def observe(self, now, end_request):
        if self.cache is None:
            image = Image.new("RGB", (1280, 720), self.card)
            draw = ImageDraw.Draw(image)
            rects = {}
            color = "white" if self.card[0] < 128 else "black"
            for row, y in zip(self.rows, (180, 252), strict=True):
                rects[row["id"]] = (240, y, 1040, y + 72)
                if self.fault != "title":
                    draw.text((250, y + 24), row["title"], color)
                if self.fault != "month":
                    draw.text((935, y + 24), "April" if self.fault == "same" else row["meta"], color)
            if self.opened:
                draw.text((250, 335), "Opened: Boiler inspection", color)
            state = dict(key=self.key, ready=True, overlay=self.fault == "overlay", opened=self.opened.copy())
            self.cache = Obs(state, rects), image.tobytes()
        return self.cache

    async def execute(self, cmd):
        self.commands.append(cmd)
        if cmd["type"] == "computer.label":
            if self.fault == "failed":
                raise Excluded("failed desktop command")
            if self.fault == "reorder":
                self.rows.reverse()
                self.cache = None
            return
        assert cmd["type"] == "computer.click" and not self.opened
        row, = [k for k, box in self.cache[0].rects.items() if contains(box, cmd["at"])]
        self.opened.append(row)
        self.cache = None


async def capture(s, boundary, out, fault=None):
    ui = ArchiveUI(s, fault)
    await record(ui, s, clips(s), boundary, .2, out)
    root = out / "train" / s.metadata(.2)["id"]
    events = json.loads((root / "episode.json").read_text())
    steps = list(rows(root / "steps.jsonl"))
    commands = [(r["i"], r["target"]) for r in steps if r["target"] != WAIT]
    assert not events["takeover"] and len(commands) == len(ui.commands) == len(events["arrivals"])
    return SimpleNamespace(root=root, steps=steps, commands=commands, ui=ui, events=events, scene=s)


@pytest.mark.parametrize("start", [402006, 402424])
async def test_trigger_then_real_step_prefixes_and_only_the_requested_open(start, boundary, tmp_path, monkeypatch):
    runs = {case: await capture(scene(case, boundary, start), boundary, tmp_path) for case in CASES}
    i, ask = runs["reply_april"].commands[0]
    assert ask == 'say "Do you mean April or October?"'
    for month in MONTHS:
        unique, explicit, reply, late, bystander = (runs[f"{kind}_{month}"] for kind in ("unique", "explicit", "reply", "late", "bystander"))
        assert unique.commands == explicit.commands == [(i, reply.commands[1][1])]
        assert late.commands[1][0] > reply.commands[1][0] and late.commands[1][1] == reply.commands[1][1]
        assert runs["cancel"].commands == bystander.commands == [(i, ask)]
        assert bystander.scene.lines["cue0"].text == reply.scene.lines["cue0"].text
        assert bystander.scene.lines["cue0"].voice != reply.scene.lines["cue0"].voice
        assert bystander.scene.same_distance and bystander.scene.lines["cue0"].speaker == "bystander"
    for kind in ("unique", "explicit", "reply", "late"):
        pair = [runs[f"{kind}_{month}"] for month in MONTHS]
        assert [r.ui.opened for r in pair] == [["april"], ["october"]]
        assert {tuple(r.ui.commands[-1]["at"]) for r in pair} == {(640, 216), (640, 288)}
    pivots, decisions, waves = {}, {}, {}
    for case, run in runs.items():
        kind = case.partition("_")[0]
        check_recording(run.scene, read_steps(run.root), pivots, decisions)
        waves[case] = b"".join(step.audio.tobytes() for step, _ in read_steps(run.root))
        assert all(step["target"] == WAIT for step in run.steps[:i])
        if kind in ("unique", "explicit"):
            assert len(run.events["utterances"]) == 1
            continue
        assert run.commands[0] == (i, ask) and run.ui.commands[0]["type"] == "computer.label"
        request, reply = run.events["utterances"]
        assert [request["key"], reply["key"]] == ["request", "cue0"]
        assert run.steps[i]["t1"] >= request["t1"] + .42
        assert run.ui.commands[0]["at"] == [26, 29]
        assert run.steps[i + 1]["results"] == ["Command results: cmd_1 label at 26,29: succeeded"]
        assert run.steps[i + 1]["t1"] < reply["t0"]
        assert not any(waves[case][round(request["t1"] * RATE) * 4:round(reply["t0"] * RATE) * 4])
        assert all(r["target"] == WAIT for r in run.steps[i + 1:] if r["t1"] < reply["t1"] + .42)
        assert run.steps[-1]["t1"] >= reply["t1"] + 1
        assert run.events["goals"][0]["goal"].endswith("_ask")
        if kind == "bystander":
            assert len(run.events["goals"]) == 1
        else:
            assert run.events["goals"][1]["t"] == reply["t1"]
    for pair in (("reply_april", "reply_october", "cancel", "bystander_april", "bystander_october"), ("late_april", "late_october")):
        fork = (round(runs[pair[0]].events["utterances"][1]["t0"] * RATE) + COMMON) * 4
        assert len({waves[k][:fork] for k in pair}) == 1
        assert len({waves[k][fork:fork + 16] for k in pair}) == len(pair)
    assert waves["unique_april"] == waves["unique_october"]
    assert len({waves[k] for k in ("explicit_april", "explicit_october", "unique_april")}) == 3
    result = coverage(tmp_path / "train")
    assert result["episodes"] == dict.fromkeys(TACTICS, 1)
    assert sum(group.get("say", 0) for group in result["groups"]) == 7
    assert sum(group.get("command", 0) for group in result["groups"]) == 8
    cli = SimpleNamespace(action="audit", split="train", cues=False, out=tmp_path, seconds=.2, clips=None,
                          clarify_pairs=range(start, start + len(CASES)))
    monkeypatch.setattr(batch, "clips_for", clips)
    assert batch.verify(cli, boundary) == sum(len(r.steps) for r in runs.values())
    args = options(dev_voices=(0, 0), clarify_pairs=(start, len(CASES)), recorded=[("clarify_pairs", tmp_path)])
    read = partition.read_root
    monkeypatch.setattr(partition, "read_root", lambda root, *a: [] if root == args.pilot else read(root, *a))
    report = partition.partition(args, boundary)["clarify_pairs"]
    assert report["recorded_groups"] == report["eligible_groups"] == {"en": 1, "zh": 0}
    runs["bystander_october"].root.rename(tmp_path / "omitted")
    with pytest.raises(ValueError, match="incomplete clarify group"):
        batch.verify(cli, boundary)


def test_no_reply_without_the_right_question_or_target_before_hearing_it(boundary):
    s = scene("reply_october", boundary)
    script = Script(s, {"request": RATE, "cue0": RATE + 1}, .2)
    hidden = Obs(dict(ready=True, opened=[]), {})
    script.begin(hidden)
    for i in range(50):
        assert script.step(i, hidden) == WAIT
    assert [u["key"] for u in script.utterances] == ["request"]
    assert script.goal == s.grants["request"] and not script.said
    shown = replace(hidden, rects={"april": (0, 50, 700, 100), "october": (0, 100, 700, 150)})
    assert script.step(50, shown).startswith("say ") and len(script.utterances) == 1
    for i in range(51, 63):
        assert script.step(i, shown) == WAIT
        if (i + 1) * script.n < round(script.utterances[-1]["t1"] * RATE):
            assert script.goal is s.grants["request"]
    assert script.goal is s.grants["cue0"]


async def test_latest_pixels_not_old_position_or_hidden_row_id(boundary, tmp_path):
    s = scene("reply_april", boundary)
    run = await capture(s, boundary, tmp_path, "reorder")
    assert run.ui.opened == ["april"] and run.commands[1][1] == "click 500,300"
    assert run.steps[run.commands[0][0]]["frame"] != run.steps[run.commands[1][0]]["frame"]


@pytest.mark.parametrize("fault", ["title", "month", "same", "overlay", "failed"])
async def test_no_publication_with_unusable_rows_or_failed_question(fault, tmp_path, boundary):
    with pytest.raises(Excluded):
        await capture(scene("reply_april", boundary), boundary, tmp_path, fault)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("first,case", [("reply_april", "explicit_april"), ("reply_april", "reply_october"),
                                       ("reply_april", "bystander_april"), ("reply_october", "bystander_october"),
                                       ("explicit_april", "explicit_october"), ("late_april", "late_october")])
async def test_conflicting_supervision_rejected_even_if_turn_labels_differ(first, case, boundary, tmp_path):
    reference = await capture(scene(first, boundary), boundary, tmp_path)
    changed = await capture(scene(case, boundary), boundary, tmp_path)
    decisions, pivots = {}, {}
    check_recording(reference.scene, read_steps(reference.root), pivots, decisions)
    forged = ((replace(step, audio=base.audio), target)
              for (base, _), (step, target) in zip(read_steps(reference.root), read_steps(changed.root)))
    with pytest.raises(ValueError, match="identical visible history"):
        check_recording(changed.scene, forged, pivots, decisions)


def test_isolated_training_groups_reject_any_member_or_speaker_collision(monkeypatch, tmp_path, boundary):
    start, size = 402006, len(CASES)
    s = scene("bystander_april", boundary)
    assert partition.scene_for("train", start, boundary).tactic != scene("unique_april", boundary).tactic
    for split in ("dev", "holdout"):
        with pytest.raises(ValueError, match="training only"):
            clarify_scene(start, boundary, split=split)
    for window in ((start + 1, size), (start, size - 1), (399443, size), (99, size)):
        with pytest.raises(ValueError):
            partition.windows(options(focus_pairs=(399448, 7), clarify_pairs=window))
    b = Boundary([])
    b.add([signature(s.question)])
    with pytest.raises(Excluded, match="reserved sentence"):
        clarify_scene(start, b)
    args = options(dev_voices=(0, 0))
    prior = []
    monkeypatch.setattr(partition, "read_root", lambda *a: prior)

    def plan():
        return partition.partition(args, boundary, reuse_pilot_voices_for_training=True)

    old = plan()
    args.clarify_pairs = (start, size)
    report = plan()
    assert {k: report[k] for k in old} == old
    assert report["clarify_pairs"]["start_count"] == [[start, size]]
    cli = SimpleNamespace(action="plan", split="train", cues=False, exclude=tmp_path / "exclude", clarify_pairs=tmp_path / "plan")
    cli.exclude.write_bytes(b"fixture")
    cli.clarify_pairs.write_text(dump(dict(**report, plan_digest=batch.plan_digest(cli.exclude, report))))
    seeds = batch.partition_seeds(cli, "clarify_pairs")
    assert seeds == tuple(range(start, start + size))
    cli.action = "record"
    with pytest.raises(ValueError, match="speech cache"):
        batch.partition_seeds(cli, "clarify_pairs")
    cli.clarify_pairs = seeds
    with pytest.raises(ValueError, match="outside clarify"):
        batch.planned(cli, start - 1, boundary)
    prior.append((example("other", "A passing remark", s.lines["cue0"].voice), set()))
    assert plan()["clarify_pairs"]["rejected"] == {"pilot voice": size}
    prior[:] = [(example("other", "A passing remark"), {s.question})]
    assert plan()["clarify_pairs"]["rejected"] == {"text in previous partition": size}
    prior.clear()

    def check(candidate, directory):
        if candidate.seed == s.seed:
            raise Excluded("unclear bystander")

    args.clips = tmp_path
    monkeypatch.setattr(partition, "clips_for", check)
    checked = plan()["clarify_pairs"]
    assert not checked["start_count"] and sum(checked["speech_failed"].values()) == size


@pytest.mark.parametrize("flags", ["--split dev", "--split holdout", "--steps 1", "--cues", "--focus-pairs x", "--start 0", "--seconds .1"])
def test_no_private_plan_bypass(flags, tmp_path, monkeypatch):
    manifest = tmp_path / "exclude"
    manifest.touch()
    monkeypatch.setattr("sys.argv", ["batch", "plan", "--exclude", str(manifest), "--clarify-pairs", "missing", *flags.split()])
    with pytest.raises(SystemExit) as e:
        batch.main()
    assert e.value.code == 2
