from pathlib import Path
from types import SimpleNamespace

import pytest

from native_data import partition as plan
from native_data.episode import dump
from native_data.isolation import Boundary, Excluded
from native_data.script import Line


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
