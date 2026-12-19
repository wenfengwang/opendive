from types import SimpleNamespace

import numpy as np
import pytest

from closed_loop.tasks import Obs, contains
from closed_loop.world import SPECS
from native_data import batch, partition
from native_data.batch import duplex_seeds, plan_digest, planned, scenes
from native_data.capture import record
from native_data.duplex_dev import CASES, GROUP, STRIDE, duplex_scene, paired
from native_data.episode import RATE, WAIT, dump, parse
from native_data.isolation import Boundary, Excluded, signature
from native_data.overlap import coverage
from native_data.script import SCREEN, Script, split_for_seed, texts
from native_data.sound import CheckedClips, microphone


@pytest.fixture(scope="module")
def boundary():
    return Boundary([])


def seed(group, case):
    return group * GROUP + CASES.index(case) * STRIDE


def scene(group, case, boundary):
    return partition.scene_for("duplex_dev", seed(group, case), boundary)


class Basket:
    def __init__(self, s):
        boxes = SPECS[s.task.app.query.split("&")[0][2:]]["blocks"][0]["items"]
        self.labels = {b["id"]: b["label"] for b in boxes}
        self.values = {b["id"]: b["on"] for b in boxes}
        self.rects = {k: (120, y, 260, y + 40) for k, y in zip(self.values, range(100, 600, 100), strict=True)}

    def snapshot(self):
        return Obs(dict(ready=True, values=self.values.copy()), self.rects.copy())

    async def observe(self, now, end_request):
        return self.snapshot(), bytes([sum(v << i for i, v in enumerate(self.values.values()))]) * (1280 * 720 * 3)

    async def execute(self, cmd):
        if cmd["type"] == "computer.label":
            assert cmd["text"] == next(self.labels[k] for k, on in self.values.items() if on)
            return
        assert cmd["type"] == "computer.click"
        key, = [k for k, rect in self.rects.items() if contains(rect, cmd["at"])]
        assert not self.values[key]
        self.values[key] = True


def clips(s, **lengths):
    tracks = {k: np.full(lengths.get(k, RATE * (4 if k in ("change", "aside", "hurry") else 1) + 53),
                         .02 + int(line.key[:4], 16) / 2**20, dtype=np.float32) for k, line in s.lines.items()}
    return CheckedClips(tracks, {k: dict(passed=True, error=0) for k in tracks})


async def run(s, seconds=.2, **lengths):
    ui = Basket(s)
    tracks = clips(s, **lengths).tracks
    script = Script(s, {k: len(v) for k, v in tracks.items()}, seconds)
    script.begin(ui.snapshot())
    history, actions = [], []
    for i in range(300):
        now = (i + 1) * script.n
        before = len(script.takeover)
        obs = ui.snapshot()
        target = script.step(i, obs)
        history.append((obs, target))
        if len(script.takeover) > before:
            assert target == WAIT
            await ui.execute(parse(script.takeover[-1]["target"], SCREEN))
        if target != WAIT:
            actions.append((now, target))
            await ui.execute(parse(target, SCREEN))
        if script.success(now):
            assert sum(ui.values.values()) == 3 and script.goal.done(ui.snapshot())
            return SimpleNamespace(script=script, actions=actions, history=history, audio=microphone(script, tracks, now),
                                   turns={u["key"]: u for u in script.utterances})
    pytest.fail("basket did not finish")


@pytest.mark.parametrize("group", [503, 510])
@pytest.mark.parametrize("seconds", [.1, .2, .25])
async def test_matched_preconditions_roles_and_completed_clauses(group, seconds, boundary):
    runs = {case: await run(scene(group, case, boundary), seconds) for case in CASES}
    plain = runs["plain"]
    first, second = plain.actions
    assert second[0] - first[0] == 2 * RATE
    for case in ("aside", "hurry", "bystander"):
        r = runs[case]
        assert r.actions == plain.actions
        turn = r.turns["change" if case == "bystander" else case]
        when = (second if case == "bystander" else first)[0] / RATE
        assert turn["t0"] <= when - seconds < when + seconds <= turn["t1"]
    for case in ("confirm", "correction", "plain", "aside", "hurry", "bystander", "interrupt", "takeover"):
        r = runs[case]
        ready = round((r.script.goals[0]["t"] + .42) * RATE)
        assert r.actions[0][0] - r.script.n < ready <= r.actions[0][0]
    confirmed, changed = runs["confirm"], runs["correction"]
    assert confirmed.actions[0][1] == first[1] != changed.actions[0][1]
    assert confirmed.actions[1][1] == changed.actions[1][1] == second[1]
    interrupted, background, manual = (runs[k] for k in ("interrupt", "bystander", "takeover"))
    assert interrupted.actions[:1] == manual.actions == [first]
    assert interrupted.actions[1][1] == changed.actions[0][1]
    assert interrupted.actions[1][0] / RATE >= interrupted.turns["change"]["t1"] + .42
    assert manual.script.takeover[0]["target"] == second[1]
    assert manual.script.takeover[0]["t"] >= manual.turns["takeover"]["t1"] + .42
    for key in ("stop", "change"):
        left, right = interrupted.turns[key], background.turns[key]
        assert left["text"] == right["text"] and left["voice_id"] != right["voice_id"]
        assert left["speaker"] == "user" and right["speaker"] == "bystander"
    for left, right, key in ((confirmed, changed, "confirm"), (interrupted, background, "stop"), (manual, interrupted, "takeover")):
        end = round(left.turns[key]["t0"] * RATE)
        assert left.audio[:2 * end] == right.audio[:2 * end]
        assert left.history[:end // left.script.n] == right.history[:end // left.script.n]
    swap, swap_background = runs["interrupt_swap"], runs["bystander_swap"]
    assert swap.actions == interrupted.actions and swap_background.actions == plain.actions
    anchor = round(interrupted.turns["request"]["t0"] * RATE)
    stop = round(interrupted.turns["stop"]["t0"] * RATE)
    assert anchor < first[0] < stop < second[0]
    for user, bystander in ((interrupted, background), (swap, swap_background)):
        assert user.audio[:2 * stop] == bystander.audio[:2 * stop]
        assert user.audio[2 * stop:2 * second[0]] != bystander.audio[2 * stop:2 * second[0]]
        assert user.history[:second[0] // user.script.n - 1] == bystander.history[:second[0] // user.script.n - 1]
        assert user.turns["request"]["voice_id"] == user.turns["stop"]["voice_id"] != bystander.turns["stop"]["voice_id"]
    for user, bystander in ((interrupted, swap_background), (swap, background)):
        assert user.audio[2 * anchor:2 * first[0]] != bystander.audio[2 * anchor:2 * first[0]]
        end = round(user.turns["change"]["t1"] * RATE)
        assert user.audio[2 * stop:2 * end] == bystander.audio[2 * stop:2 * end]
        assert user.turns["stop"]["voice_id"] == bystander.turns["stop"]["voice_id"]
    q, other = runs["question"], runs["question_swap"]
    assert q.history[0][0].state["values"] != other.history[0][0].state["values"]
    assert q.audio == other.audio and q.actions[0][1] != other.actions[0][1]
    assert q.actions[1:] == other.actions[1:]
    for r in (q, other):
        assert r.actions[0][1].startswith("say ") and r.turns["question"]["t1"] < r.actions[0][0] / RATE < r.turns["request"]["t0"]
        assert r.actions[1][0] / RATE > r.turns["request"]["t1"]


async def test_late_stop_is_rejected_not_anticipated_and_tail_length_does_not_change_actions(boundary):
    with pytest.raises(Excluded, match="missed stop"):
        await run(scene(510, "interrupt", boundary), stop=RATE * 3)
    s = scene(510, "aside", boundary)
    short, long = await run(s, aside=RATE), await run(s, aside=6 * RATE)
    assert short.actions == long.actions
    end = round(short.turns["aside"]["t1"] * RATE)
    assert short.audio[:2 * end] == long.audio[:2 * end]


def test_question_needs_a_unique_visible_answer_at_both_times(boundary):
    s = scene(503, "question", boundary)
    ui = Basket(s)
    script = Script(s, {k: RATE for k in s.lines}, .2)
    hidden = ui.snapshot()
    hidden.rects.pop(next(iter(hidden.rects)))
    with pytest.raises(Excluded, match="question not visible"):
        script.begin(hidden)
    script.begin(ui.snapshot())
    ui.values[next(k for k, v in ui.values.items() if not v)] = True
    with pytest.raises(Excluded, match="answer not visible"):
        script.step(20, ui.snapshot())


def test_dev_only_and_all_spoken_content_checked(boundary, monkeypatch):
    s = scene(503, "question", boundary)
    assert s.task.tier == "gen" and split_for_seed(s.seed) == "dev"
    assert partition.scene_for("dev", s.seed, boundary).tactic != s.tactic
    for split in ("train", "holdout"):
        with pytest.raises(ValueError, match="development only"):
            duplex_scene(s.seed, boundary, split=split)
    with pytest.raises(ValueError, match="choose one"):
        planned(SimpleNamespace(split="dev", cues=True, duplex_dev=True), s.seed, boundary)
    with pytest.raises(Excluded, match="other split"):
        duplex_scene(s.seed + 1, boundary, split="dev")
    monkeypatch.setattr("native_data.duplex_dev.split_for_seed", lambda seed: "holdout")
    with pytest.raises(Excluded, match="other split"):
        duplex_scene(s.seed, boundary, split="dev")
    monkeypatch.undo()
    other = scene(503, "bystander", boundary)
    background = " ".join(other.lines[k].text for k in ("stop", "change"))
    assert background in texts(other)
    for sample, text in ((s, s.ask.answers[0]), (s, " ".join(line.text for line in s.lines.values())), (other, background)):
        b = Boundary([])
        b.add([signature(text)])
        with pytest.raises(Excluded, match="reserved sentence"):
            duplex_scene(sample.seed, b, split="dev")


def test_reserve_sound_group_and_count_only_complete_pairs():
    args = SimpleNamespace(pilot_end=120, cues=(111100, 1320), train=(1000, 800), dev=(20000, 8000))
    windows = partition.windows(args)
    for start in (960, 10080, 20160, 111120, 30020):
        args.duplex_dev = (start, 200)
        with pytest.raises(ValueError):
            partition.windows(args)
    args.duplex_dev = (30000, GROUP)
    assert partition.windows(args) == {**windows, "duplex_dev": range(30000, 30000 + GROUP)}
    seeds = {seed(503, k) for k in CASES} | {seed(510, "interrupt"), seed(512, "bystander")}
    assert paired(seeds)["en/interrupt+bystander"] == dict(pairs=0, left_only=1, right_only=1)
    assert paired(seeds)["zh/interrupt+bystander"] == dict(pairs=1, left_only=0, right_only=0)
    assert paired(seeds)["zh/role_quartets"] == 1


def test_training_voice_reuse_cannot_admit_a_pilot_speaker_or_answer_to_duplex_dev(boundary, monkeypatch):
    other = scene(510, "bystander", boundary)
    question = scene(510, "question", boundary)
    pilot = SimpleNamespace(lines={"request": other.lines["stop"]})
    monkeypatch.setattr(partition, "read_root", lambda *a: [(pilot, {question.ask.answers[0]})])
    monkeypatch.setattr(partition, "VOICES", [SimpleNamespace(lang="en", id=line.voice) for line in other.lines.values()])
    args = SimpleNamespace(pilot=None, pilot_end=10, cues=(1100, 1), train=(20, 1), dev=(40, 1),
                           duplex_dev=(510 * GROUP, GROUP), dev_voices=(1, 0), clips=None, ranges=True, recorded=[])
    report = partition.partition(args, boundary, reuse_pilot_voices_for_training=True)["duplex_dev"]
    allowed = {start for start, count in report["start_count"]}
    assert seed(510, "interrupt") in allowed and seed(510, "question_swap") in allowed
    assert {other.seed, question.seed, seed(510, "interrupt_swap"), seed(510, "bystander_swap")}.isdisjoint(allowed)
    assert report["eligible_pairs"]["en/interrupt+bystander"] == dict(pairs=0, left_only=1, right_only=0)


async def test_capture_replay_read_root_and_overlap_on_marker_data(boundary, tmp_path):
    allowed = set()
    for case in ("aside", "question", "question_swap", "takeover", "interrupt", "bystander"):
        s = scene(510, case, boundary)
        allowed.add(s.seed)
        await record(Basket(s), s, clips(s), boundary, .2, tmp_path)
    audited = list(partition.read_root(tmp_path, "duplex_dev", boundary, set(), allowed))
    assert {s.seed for s, _ in audited} == allowed
    report = coverage(tmp_path / "dev")
    sustained = {(r["tactic"], r["marker"]): r for r in report["sustained"]}
    assert sustained["basket_aside", "user.aside"]["first_command"] == 1
    assert sustained["basket_bystander", "bystander"]["command"] == 1
    assert sum(r.get("manual_click_in_wait", 0) for r in report["groups"]) == 1
    assert sum(r.get("say", 0) for r in report["groups"]) == 2
    q, swapped = [tmp_path / "dev" / f"native-{seed(510, case):09d}" for case in ("question", "question_swap")]
    assert (q / "audio.wav").read_bytes() == (swapped / "audio.wav").read_bytes()
    assert (q / "frames/0.png").read_bytes() != (swapped / "frames/0.png").read_bytes()


@pytest.mark.parametrize("flags", ["--split train", "--split dev --cues", "--split dev --seconds .1",
                                   "--split dev --start 0", "--split dev --count 1"])
def test_record_rejects_incompatible_config_before_accessing_plan(tmp_path, flags, monkeypatch):
    manifest = tmp_path / "manifest"
    manifest.touch()
    monkeypatch.setattr("sys.argv", ["batch", "record", "--exclude", str(manifest), "--duplex-dev", "missing", *flags.split()])
    with pytest.raises(SystemExit) as rejected:
        batch.main()
    assert rejected.value.code == 2


def test_capture_uses_only_approved_seeds_and_rejects_manifest_or_plan_drift(boundary, tmp_path):
    args = SimpleNamespace(exclude=tmp_path / "manifest", duplex_dev=tmp_path / "plan", split="dev", cues=False, workers=1, action="record")
    args.exclude.write_bytes(b"manifest")
    selected = seed(510, "plain")
    report = dict(start_count=[[selected, 1]], selected={"en/basket_plain": 1})
    plan = dict(duplex_dev=report)

    def save():
        args.duplex_dev.write_text(dump(dict(**plan, plan_digest=plan_digest(args.exclude, plan))))

    save()
    with pytest.raises(ValueError, match="speech cache"):
        duplex_seeds(args)
    report["speech_passed"] = report["selected"]
    save()
    approved = duplex_seeds(args)
    args.exclude.write_bytes(b"new manifest")
    with pytest.raises(ValueError, match="changed partition"):
        duplex_seeds(args)
    args.exclude.write_bytes(b"manifest")
    args.duplex_dev.write_text(args.duplex_dev.read_text().replace(str(selected), str(selected + STRIDE)))
    with pytest.raises(ValueError, match="changed partition"):
        duplex_seeds(args)
    args.duplex_dev = approved
    assert [s.seed for s in scenes(args, boundary, {})] == [selected]
    with pytest.raises(ValueError, match="outside development partition"):
        planned(args, selected + STRIDE, boundary)
