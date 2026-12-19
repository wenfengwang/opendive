import gzip
import json
from collections import Counter

import numpy as np
import pytest

from closed_loop.tasks import Obs, S2
from native_data.capture import audit, record
from native_data.episode import WAIT, dump, rows
from native_data.isolation import Boundary, Excluded
from native_data.script import Line, scenario
from native_data.sound import bank_for, clip_path, clips_for, synthesize


class Tone:
    name = "kokoro"
    native_rate = True
    native_emotion = False

    def render(self, spec, text, rate, emotion):
        self.text = text
        return np.full(3600, 0.08, dtype=np.float32)


class Checker:
    name = "fake"

    def __init__(self, heard):
        self.heard = heard

    def transcribe(self, audio, lang):
        return self.heard


class Button:
    def __init__(self):
        self.pressed = False
        self.raw = (bytes(1280 * 720 * 3), bytes([125]) * (1280 * 720 * 3))

    async def observe(self, now, end_request):
        state = {"ready": True, "pressed": ["b1"] if self.pressed else []}
        return Obs(state, {"b1": (600, 340, 680, 380)}), self.raw[self.pressed]

    async def execute(self, cmd):
        assert cmd["type"] == "computer.click" and cmd["at"] == [640, 360] and not self.pressed
        self.pressed = True


@pytest.mark.asyncio
async def test_replay_from_private_state_and_media(tmp_path):
    boundary = Boundary([])
    scene = scenario(84, boundary)
    synthesize(scene, tmp_path, bank_for(tmp_path, Tone()), Checker(scene.task.utterance))
    clips = clips_for(scene, tmp_path)
    count = await record(Button(), scene, clips, boundary, 0.2, tmp_path)
    root = tmp_path / "train" / scene.metadata(0.2)["id"]
    proof = tmp_path / "private" / (root.name + ".json.gz")
    counts = Counter()
    assert audit(root, proof, scene, clips, boundary, 0.2, counts) == count
    assert counts["command"] == 1 and counts["wait"] == count - 1 and counts["speech_wait"] > 0
    assert counts["speech_command"] == 0 and counts["say"] == 0
    assert set(x.name for x in root.iterdir()) == {"meta.json", "episode.json", "steps.jsonl", "frames.jsonl", "frames", "audio.wav"}
    steps = list(rows(root / "steps.jsonl"))
    action, = [s for s in steps if s["target"] != WAIT]
    later = steps[action["i"] + 1]
    assert later["frame"] != action["frame"] and action["results"] == []
    assert later["results"] == ["Command results: cmd_1 click at 640,360: succeeded"]
    action["target"] = "click 10,10"
    (root / "steps.jsonl").write_text("".join(map(dump, steps)))
    with pytest.raises(ValueError, match="policy mismatch"):
        audit(root, proof, scene, clips, boundary, 0.2)
    action["target"] = "click 500,500"
    (root / "steps.jsonl").write_text("".join(map(dump, steps)))
    with gzip.open(proof, "rt") as f:
        trace = json.load(f)
    trace["states"] = trace["states"][:1]
    with gzip.open(proof, "wt") as f:
        json.dump(trace, f)
    with pytest.raises(ValueError, match="policy mismatch|checker did not pass"):
        audit(root, proof, scene, clips, boundary, 0.2)


def test_polyphone_replacement_rejection_and_audio_hash(tmp_path):
    scene = scenario(84, Boundary([]))
    line = Line("重置", "kokoro-zf_xiaoyi-zh", 1.0)
    scene.lines = {"request": line}
    tone = Tone()
    bank = bank_for(tmp_path, tone)
    synthesize(scene, tmp_path, bank, Checker("中指"))
    assert tone.text == "虫置"
    with pytest.raises(Excluded, match="missing keywords"):
        clips_for(scene, tmp_path)
    other = tmp_path / "new"
    synthesize(scene, other, bank, Checker("重置"))
    assert clips_for(scene, other).checks["request"]["passed"] is True
    clip_path(other, line).write_bytes(b"replaced")
    with pytest.raises(ValueError, match="changed"):
        clips_for(scene, other)


def test_private_exclusions_roundtrip(tmp_path):
    line = "Spool the apricot filament"
    card = dict(task_ids=[S2[0].id], voice_id="kokoro-af_bella-en", bystander_voice_id="kokoro-am_michael-en")
    b = Boundary([dict(card=card, plans=[dict(segments=[[line, 0]])])] * 116)
    path = tmp_path / "exclude.json.gz"
    b.export(path)
    assert line not in gzip.decompress(path.read_bytes()).decode()
    loaded = Boundary.load(path)
    for voice in (card["voice_id"], card["bystander_voice_id"]):
        with pytest.raises(Excluded):
            loaded.voice(voice)
    with pytest.raises(Excluded):
        loaded.text(line + " now")
