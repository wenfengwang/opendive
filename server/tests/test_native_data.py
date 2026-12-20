import json

import pytest

from closed_loop.tasks import S2, TASKS
from native_data.episode import dump, parse, replay, rows
from native_data.isolation import Boundary, Excluded
from native_data.sample import sample


def test_exact_prefix_and_determinism(tmp_path):
    root = sample(tmp_path, "zh")
    copy = sample(tmp_path / "second", "zh")
    for file in root.rglob("*"):
        if file.is_file():
            assert file.read_bytes() == (copy / file.relative_to(root)).read_bytes()
    pairs = list(replay(root))
    assert len(pairs) == 6
    for i, (obs, target) in enumerate(pairs):
        assert obs.pcm16 == (i + 1).to_bytes(2, "little") * 3200
        assert obs.frame.name == ("0.png" if i < 3 else "601.png")
        assert obs.results == (("succeeded",) if i in (3, 5) else ())
    assert pairs[2][1] == "click 500,500" and pairs[4][1] == "say 已点亮"


@pytest.mark.parametrize("key,value", [("frame", "frames/601.png"), ("results", ["succeeded"]), ("t1", 0.601)])
def test_replay_rejects_future(tmp_path, key, value):
    root = sample(tmp_path, "en")
    path = root / "steps.jsonl"
    steps = list(rows(path))
    steps[2][key] = value
    path.write_text("".join(map(dump, steps)))
    with pytest.raises(ValueError, match="alignment"):
        next(replay(root))


def test_truncated_audio(tmp_path):
    root = sample(tmp_path, "en")
    path = root / "audio.wav"
    path.write_bytes(path.read_bytes()[:-2])
    with pytest.raises(ValueError, match="truncated"):
        list(replay(root))


@pytest.mark.parametrize("line", ["click 1001,2", "say ok\npress enter", "click text", "not-a-command"])
def test_invalid_target(line):
    with pytest.raises(ValueError):
        parse(line, [320, 180])


def test_excludes_s2_s3x_regression_and_both_speakers(tmp_path):
    card = dict(task_ids=[S2[0].id], voice_id="kokoro-a", bystander_voice_id="kokoro-b")
    boundary = Boundary([dict(card=card, plans=[dict(segments=[["fuchsia orchard", 0.5], ["meetup", 0]])])])
    for text in (S2[0].utterance, TASKS["s3x_int_switch_add_en"].cue, "Fuchsia orchard meetup!", "fuchsia orchard", "去上海的飞机"):
        with pytest.raises(Excluded):
            boundary.text(text)
    for voice in ("piper-huayan", "piper-lessac", "kokoro-a", "kokoro-b", "elevenlabs-flash"):
        with pytest.raises(Excluded):
            boundary.voice(voice)
    with pytest.raises(Excluded):
        boundary.page("novel", "settings.html")
    boundary.page("novel", "gen/app.html")
    (tmp_path / "index.json").write_text(json.dumps({"cases": {}}))
    with pytest.raises(ValueError, match="incomplete"):
        Boundary.load(tmp_path)
