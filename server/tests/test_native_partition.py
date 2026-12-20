import hashlib
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from native_data import batch, isolation, partition as plan
from native_data.episode import dump
from native_data.isolation import Boundary, Excluded
from native_data.script import Line

YUNJIAN_EN = "kokoro-zm_yunjian-en"
YUNJIAN_ZH = "kokoro-zm_yunjian-zh"


def options(**kwargs):
    args = dict(cues=(1100, 4), train=(20, 2), dev=(40, 2), pilot_end=10, dev_voices=(1, 0),
                pilot=Path("pilot"), recorded=[], clips=None, ranges=True)
    return SimpleNamespace(**{**args, **kwargs})


@pytest.mark.parametrize("conflict", [dict(train=(9, 2)), dict(train=(39, 2)), dict(dev=(1100, 1)),
                                      dict(train=(100, 1)), dict(cues=(99, 2)), dict(dev=(40, 0))])
def test_reserve_full_windows_including_cue_noise_and_unrecorded_pilot_seeds(conflict):
    with pytest.raises(ValueError):
        plan.windows(options(**conflict))


def example(voice, text, other=None):
    lines = {"request": Line(text, voice, 1.)}
    if other:
        lines["background"] = Line("A passing remark", other, 1., "bystander")
    return SimpleNamespace(lines=lines, task=SimpleNamespace(lang="en", utterance=text),
                           tactic="plain", ask=None, variant=None)


def test_partition_checks_both_speakers_and_near_text_without_redrawing(monkeypatch):
    old = example("pilot", "Read the eastern dispatch aloud")
    monkeypatch.setattr(plan, "read_root", lambda *args: [(old, plan.texts(old))])
    monkeypatch.setattr(plan, "VOICES", [SimpleNamespace(lang="en", id=v) for v in ("train", "pilot", "dev")])
    scenes = {1100: example("train", "Start the outer ring"), 1101: example("train", "Start the outer ring"),
              1102: example("train", "Read the eastern dispatch aloud now"), 1103: example("train", "More", "pilot"),
              20: example("train", "Fetch", "dev"), 21: example("train", "Close the attic window"),
              40: example("dev", "START the outer ring!"), 41: example("dev", "Look into the cellar")}
    monkeypatch.setattr(plan, "scene_for", lambda mode, seed, boundary: scenes[seed])
    boundary = Boundary([])
    before = boundary.voices.copy()
    report = plan.partition(options(), boundary)
    assert report["pilot_shared_voices"] == 1
    assert report["cues"]["start_count"] == [[1100, 2]]
    assert report["cues"]["rejected"] == {"pilot voice": 1, "text in previous partition": 1}
    assert report["train"]["start_count"] == [[21, 1]]
    assert report["dev"]["start_count"] == [[41, 1]]
    assert boundary.voices == before

    def clips(scene, root):
        if scene is scenes[1100]:
            raise Excluded("unclear instruction or permission")

    monkeypatch.setattr(plan, "clips_for", clips)
    checked = plan.partition(options(clips=Path("clips")), boundary)
    assert checked["cues"]["start_count"] == [[1101, 1]]
    assert checked["cues"]["speech_failed"] == {"en/plain/unclear instruction or permission": 1}
    assert checked["dev"]["start_count"] == report["dev"]["start_count"]
    assert checked["dev"]["speech_passed"] == {"en/plain": 1}


def test_training_only_pilot_voice_reuse_checks_every_role_and_preserves_text_guards(monkeypatch):
    old = example("a", "Read the eastern dispatch aloud")
    old.lines["background"] = Line("Bring me the dictionary", "b", 1., "bystander")
    monkeypatch.setattr(plan, "read_root", lambda *args: [(old, plan.texts(old) | {"Discuss the latest figures"})])
    monkeypatch.setattr(plan, "VOICES", [SimpleNamespace(lang="en", id=v) for v in "abcde"])
    boundary = Boundary([])
    boundary.voices.add("c")
    before = boundary.voices.copy()
    scenes = {1100: example("a", "Start the outer ring"), 1101: example("e", "Fetch", "d"),
              1102: example("a", "Read the eastern dispatch aloud now"), 1103: example("e", "Discuss the latest figures"),
              20: example("e", "Measure", "b"), 21: example("d", "Close the attic window"),
              40: example("a", "Look into the cellar"), 41: example("d", "Test", "b"),
              42: example("d", "Start the outer ring!"), 43: example("d", "A fresh proposal")}
    monkeypatch.setattr(plan, "scene_for", lambda mode, seed, boundary: scenes[seed])
    args = options(dev=(40, 4))
    strict = plan.partition(args, boundary)
    assert "reuse_pilot_voices_for_training" not in strict
    assert not strict["cues"]["selected"] and not strict["train"]["selected"]
    report = plan.partition(args, boundary, reuse_pilot_voices_for_training=True)
    assert report["reuse_pilot_voices_for_training"] is True
    assert report["cues"]["start_count"] == [[1100, 1]]
    assert report["train"]["start_count"] == [[20, 1]]
    assert report["dev"]["start_count"] == [[43, 1]]
    assert report["dev"]["rejected"] == {"pilot voice": 2, "text in previous partition": 1}
    assert boundary.voices == before


@pytest.mark.parametrize("pilot_split", ("train", "dev"))
@pytest.mark.parametrize("reuse", (False, True))
@pytest.mark.parametrize("pilot,candidate", [(YUNJIAN_EN, YUNJIAN_EN), (YUNJIAN_EN, YUNJIAN_ZH), (YUNJIAN_ZH, YUNJIAN_EN)])
def test_feedback_pairs_exclude_pilot_voices_in_either_role_per_episode(monkeypatch, pilot_split, reuse, pilot, candidate):
    old = example(pilot, "Sort the postcards by size")
    monkeypatch.setattr(plan, "read_root", lambda root, split, *args: [(old, plan.texts(old))] if split == pilot_split else [])
    monkeypatch.setattr(plan, "VOICES", [SimpleNamespace(lang="en", id=v) for v in ("dev", "fresh", "other")])
    args = options(cues=(1100, 1), train=(20, 1), dev=(40, 1), feedback_pairs=(140, 7))
    scenes = {1100: example(candidate, "Check the weather"), 20: example("fresh", "Fold the map"),
              40: example("dev", "Count the boats")}
    scenes[20].lines["background"] = Line("Move the lantern", candidate, 1., "bystander")
    request = "Expand the list of trails"
    scenes.update(dict.fromkeys(range(140, 147), example("fresh", request, "other")))
    scenes[140] = example(candidate, request, "other")
    scenes[144] = example("fresh", request, candidate)
    monkeypatch.setattr(plan, "scene_for", lambda mode, seed, boundary: scenes[seed])

    result = plan.partition(args, Boundary([]), reuse_pilot_voices_for_training=reuse)
    assert result["cues"]["start_count"] == ([[1100, 1]] if reuse else [])
    assert result["train"]["start_count"] == ([[20, 1]] if reuse else [])
    report = result["feedback_pairs"]
    assert report["rejected"] == {"pilot voice": 2}
    assert report["selected"] == {"en/plain": 5}
    assert report["start_count"] == [[141, 3], [145, 2]]
    assert {pair: n for pair, n in report["eligible_pairs"].items() if n} == {"en/late+takeover": 1}


def test_dev_reserves_distinct_identities_and_skips_pilot_bystander_aliases(monkeypatch):
    second = "kokoro-zm_yunxi-zh"
    monkeypatch.setattr(plan, "VOICES", [isolation.KOKORO_BY_ID[v] for v in (second, YUNJIAN_ZH, YUNJIAN_EN)])
    pilot = {}
    monkeypatch.setattr(plan, "read_root", lambda root, split, *args: pilot.get(split, []))
    args = options(cues=(1100, 1), train=(20, 1), dev_voices=(1, 1), duplex_dev=(240, 2))
    scenes = {1100: example("fresh", "Raise the flag", YUNJIAN_ZH), 20: example(YUNJIAN_ZH, "Fold the map"),
              40: example(YUNJIAN_ZH, "Sort the cards"), 41: example(second, "Measure the shelf"),
              240: example(second, "Turn the dial", YUNJIAN_ZH), 241: example(second, "Clean the lens")}
    monkeypatch.setattr(plan, "scene_for", lambda mode, seed, boundary: scenes[seed])
    boundary = Boundary([])
    report = plan.partition(args, boundary, reuse_pilot_voices_for_training=True)
    assert report["cues"]["rejected"] == report["train"]["rejected"] == {"voice partition": 1}
    assert report["dev"]["start_count"] == [[40, 2]]
    assert report["duplex_dev"]["start_count"] == [[240, 2]]
    with pytest.raises(ValueError, match="invalid dev voice reservation"):
        plan.partition(options(dev_voices=(1, 2)), boundary)

    args.dev_voices = (0, 1)
    pilot["dev"] = [(example("other", "Take a seat", YUNJIAN_EN), set())]
    report = plan.partition(args, boundary, reuse_pilot_voices_for_training=True)
    assert report["dev"]["start_count"] == [[41, 1]]
    assert report["duplex_dev"]["start_count"] == [[241, 1]]
    assert report["dev"]["rejected"] == report["duplex_dev"]["rejected"] == {"pilot voice": 1}
    pilot["train"] = [(example(YUNJIAN_ZH, "Close the book"), set())]
    assert plan.partition(args, boundary)["pilot_shared_voices"] == 1


@pytest.mark.parametrize("in_pilot", (False, True))
def test_frozen_alias_blocks_pilot_reuse_and_dev_reservation(monkeypatch, in_pilot):
    second = "kokoro-zm_yunxi-zh"
    monkeypatch.setattr(plan, "VOICES", [isolation.KOKORO_BY_ID[v] for v in (YUNJIAN_ZH, second)])
    scenes = {1100: example(YUNJIAN_ZH, "Open the parcel"), 20: example("fresh", "Gather the tools", YUNJIAN_ZH),
              40: example(second, "Count the chairs")}
    monkeypatch.setattr(plan, "scene_for", lambda mode, seed, boundary: scenes[seed])
    pilot = [(example(YUNJIAN_ZH, "Rub the lamp"), set())] if in_pilot else []
    monkeypatch.setattr(plan, "read_root", lambda *args: pilot)
    boundary = Boundary([])
    boundary.voices.add(YUNJIAN_EN)
    args = options(cues=(1100, 1), train=(20, 1), dev=(40, 1), dev_voices=(0, 1))
    report = plan.partition(args, boundary, reuse_pilot_voices_for_training=True)
    assert report["cues"]["rejected"] == report["train"]["rejected"] == {"voice partition": 1}
    assert report["dev"]["start_count"] == [[40, 1]]


def test_feedback_plan_rejects_legacy_digest_and_policy_changes(tmp_path, monkeypatch):
    cli = SimpleNamespace(action="plan", exclude=tmp_path / "manifest", feedback_pairs=tmp_path / "plan")
    cli.exclude.write_bytes(b"fixture")
    report = dict(feedback_pairs=dict(start_count=[[392028, 1]], selected={"en/feedback_go": 1}))
    legacy = hashlib.sha256(cli.exclude.read_bytes() + dump(report).encode()).hexdigest()
    cli.feedback_pairs.write_text(dump(dict(**report, plan_digest=legacy)))
    with pytest.raises(ValueError, match="changed partition"):
        batch.partition_seeds(cli, "feedback_pairs")
    cli.feedback_pairs.write_text(dump(dict(**report, plan_digest=batch.plan_digest(cli.exclude, report))))
    assert batch.partition_seeds(cli, "feedback_pairs") == (392028,)
    monkeypatch.setattr(batch, "PARTITION_RULES", "different")
    with pytest.raises(ValueError, match="changed partition"):
        batch.partition_seeds(cli, "feedback_pairs")


def test_plan_binds_ordered_pool_and_disabled_reservations_without_redrawing(tmp_path, monkeypatch):
    pool = isolation.VOICES
    disabled = replace(pool[0], id="reserved", weight=0, params={"voice": "unused"})

    def install(specs):
        voices, by_id = isolation.kokoro_voices(specs)
        monkeypatch.setattr(isolation, "VOICES", voices)
        monkeypatch.setattr(isolation, "KOKORO_BY_ID", by_id)

    install([*pool, disabled])
    assert isolation.VOICES == pool
    boundary = Boundary([])
    boundary.voices.add(disabled.id)
    cli = SimpleNamespace(action="plan", split="train", cues=False, exclude=tmp_path / "manifest", feedback_pairs=tmp_path / "plan")
    cli.exclude.write_text(dump(dict(voices=[disabled.id])))
    seed = 392028
    report = dict(feedback_pairs=dict(start_count=[[seed, 1]], selected={"en/feedback_go": 1}))
    cli.feedback_pairs.write_text(dump(dict(**report, plan_digest=batch.plan_digest(cli.exclude, report))))
    approved = SimpleNamespace(**vars(cli))
    approved.feedback_pairs = batch.partition_seeds(cli, "feedback_pairs")
    voice = batch.planned(approved, seed, boundary).lines["request"].voice
    chosen = isolation.KOKORO_BY_ID[voice]
    first, second, *rest = pool
    install([replace(first, source="new attribution", weight=2), second, *rest, disabled])
    assert batch.partition_seeds(cli, "feedback_pairs") == (seed,)
    for active in ([second, first, *rest], [replace(first, lang="zh"), second, *rest],
                   [replace(first, params={**first.params, "voice": "new"}), second, *rest]):
        install([*active, disabled])
        with pytest.raises(ValueError, match="changed partition"):
            batch.partition_seeds(cli, "feedback_pairs")

    install([*pool, replace(disabled, params={"voice": chosen.params["voice"]})])
    assert isolation.VOICES == pool and voice not in boundary.voices
    with pytest.raises(ValueError, match="changed partition"):
        batch.partition_seeds(cli, "feedback_pairs")
    with pytest.raises(Excluded, match="reserved or unsupported voice"):
        batch.planned(approved, seed, boundary)


def test_pilot_reuse_rechecks_eligible_recordings_and_actual_commands_across_roots(monkeypatch):
    scenes = {1: example("a", "Lower the volume"), 2: example("b", "View the full schedule"),
              1100: example("a", "Start the outer ring"), 20: example("b", "Measure"),
              40: example("d", "A fresh proposal")}
    for seed, scene in scenes.items():
        scene.metadata = lambda seconds, seed=seed: dict(seed=seed, screen=[1280, 720])
    monkeypatch.setattr(plan, "VOICES", [SimpleNamespace(lang="en", id=v) for v in "abd"])
    monkeypatch.setattr(plan, "scene_for", lambda mode, seed, boundary: scenes[seed])

    def recordings(root, split, *args):
        if root == Path("pilot"):
            return [Path({"train": "1", "dev": "2"}[split])]
        return [root]

    def read(path):
        scene = scenes[int(path.parent.name)]
        if path.name == "meta.json":
            return dump(scene.metadata(.2))
        turns = [dict(key=k, text=line.text, speaker=line.speaker, voice_id=line.voice) for k, line in scene.lines.items()]
        return dump(dict(utterances=turns))

    def clips(scene, root):
        if root == Path("failed") and scene is scenes[20]:
            raise Excluded("speech mismatch")

    monkeypatch.setattr(plan, "recordings", recordings)
    monkeypatch.setattr(Path, "read_text", read)
    monkeypatch.setattr(plan, "rows", lambda path: [])
    monkeypatch.setattr(plan, "clips_for", clips)
    args = options(cues=(1100, 1), train=(20, 1), dev=(40, 1))
    boundary = Boundary([])
    planned = plan.partition(args, boundary, reuse_pilot_voices_for_training=True)
    args.clips = Path("clips")
    args.recorded = [("cues", "1100"), ("train", "20"), ("dev", "40")]
    checked = plan.partition(args, boundary, reuse_pilot_voices_for_training=True)
    for mode in plan.MODES:
        assert checked[mode]["recorded"] == checked[mode]["speech_passed"] == planned[mode]["selected"]
    with pytest.raises(ValueError, match="outside partition"):
        plan.partition(args, boundary)
    args.clips = Path("failed")
    with pytest.raises(ValueError, match="outside partition"):
        plan.partition(args, boundary, reuse_pilot_voices_for_training=True)
    args.clips = Path("clips")
    args.recorded.append(("train", "pilot"))
    with pytest.raises(ValueError, match="duplicate"):
        plan.partition(args, boundary, reuse_pilot_voices_for_training=True)
    args.recorded.pop()
    monkeypatch.setattr(plan, "rows", lambda path: [dict(target="say A fresh proposal")] if path.parent.name == "20" else [])
    with pytest.raises(Excluded, match="reserved sentence"):
        plan.partition(args, boundary, reuse_pilot_voices_for_training=True)


def test_recorded_roots_reject_reused_id_wrong_window_and_changed_speech(monkeypatch):
    scene = example("train", "See the splash screen")
    meta = dict(seed=20, screen=[1280, 720])
    scene.metadata = lambda seconds: meta
    turn = dict(key="request", text=scene.task.utterance, speaker="user", voice_id="train")
    monkeypatch.setattr(plan, "scene_for", lambda *args: scene)
    monkeypatch.setattr(plan, "recordings", lambda root, *args: [root / "episode"])
    monkeypatch.setattr(Path, "read_text", lambda path: dump(meta if path.name == "meta.json" else dict(utterances=[turn])))
    monkeypatch.setattr(plan, "rows", lambda path: [dict(target="say A new answer")])
    seen = set()
    _, content = next(plan.read_root(Path("first"), "train", None, seen, {20}))
    assert "A new answer" in content
    with pytest.raises(ValueError, match="duplicate"):
        next(plan.read_root(Path("second"), "train", None, seen, {20}))
    with pytest.raises(ValueError, match="outside partition"):
        next(plan.read_root(Path("second"), "train", None, set(), {21}))
    turn["voice_id"] = "pilot"
    with pytest.raises(ValueError, match="differ from plan"):
        next(plan.read_root(Path("second"), "train", None, set(), {20}))
