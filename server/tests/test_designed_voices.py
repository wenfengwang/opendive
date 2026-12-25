import hashlib
import random
from collections import Counter

import numpy as np
import pytest

from voices import audio as au
from voices import people
from voices.design import AGES, SPEEDS, describe, design, places

SENTENCES = [f"{a}{b}今天又忘了带伞，回来路上全淋湿了" for a in "我你他她" for b in "们妈哥"]


def tone(hertz, seconds, rate):
    return (0.3 * np.sin(2 * np.pi * hertz * np.arange(round(seconds * rate)) / rate)).astype(np.float32)


def likeness(sound):
    """Voices are tones here: the closer their pitch, the more they are alike."""
    angle = np.argmax(np.abs(np.fft.rfft(sound))) * au.RATE / len(sound) / 1000
    return np.array([np.cos(angle), np.sin(angle)])


@pytest.fixture
def listed(tmp_path):
    rows = []
    for name, split, gender, hertz in (("a", "train", "female", 200), ("b", "train", "male", 1600), ("c", "test", "female", 400)):
        ref = f"people/{name}.wav"
        (tmp_path / "people").mkdir(exist_ok=True)
        au.write_wav(tmp_path / ref, tone(hertz, 1, au.RATE))
        rows.append({"id": name, "lang": "zh", "split": split, "gender": gender, "text": name, "ref": ref})
    return rows


def test_voices_are_made_again_until_they_are_right_and_both_genders_are_complete(tmp_path, listed):
    takes = iter([(600, 3), (600, 6), (1200, 6), (200, 6), (600, 6), (1200, 6), (1210, 6)])
    said = []

    def say(description, text, seed):
        said.append((description, text, seed))
        return tone(*next(takes), people.CLIP_RATE)

    def hear(sound):
        return said[-1][1].replace("今天", "") if len(said) == 2 else said[-1][1]

    added = []
    faults = design(places("test", 4, listed), "test", SENTENCES, listed, tmp_path, say, hear, likeness, added.append)
    assert faults == Counter(length=1, words=1, gender=1, alike=1)
    assert [(p["id"], p["gender"]) for p in added] == [("design-001", "female"), ("design-002", "male"), ("design-003", "male")]
    assert [(p["description"], p["text"], p["seed"]) for p in added] == said[4:]
    for p, hertz in zip(added, (600, 1200, 1210)):
        clip, rate = au.read_wav(tmp_path / p["ref"])
        assert SPEEDS[p["gender"]][0] <= p["speed"] <= SPEEDS[p["gender"]][1] and rate == people.CLIP_RATE
        assert abs(len(clip) / rate - 6 / p["speed"]) < 0.01 and np.allclose(likeness(au.resample(clip, rate)), likeness(tone(hertz * p["speed"], 6, au.RATE)), atol=0.01)
    assert all(len({s[i] for s in said}) == len(said) for i in range(3))
    assert all(p["sha256"] == hashlib.sha256((tmp_path / p["ref"]).read_bytes()).hexdigest() for p in added)
    assert places("test", 4, listed + added) == [] and places("train", 4, listed + added[1:]) == [("design-004", "female"), ("design-005", "male")]


def test_it_stops_without_enough_sentences_and_when_a_voice_keeps_failing(tmp_path, listed):
    def short(*_):
        return tone(1500, 1, people.CLIP_RATE)

    with pytest.raises(SystemExit, match="there are 2"):
        design(places("test", 4, listed), "test", SENTENCES[:2], listed, tmp_path, short, str, likeness, [].append)
    with pytest.raises(SystemExit, match="design-001 failed"):
        design(places("test", 4, listed), "test", SENTENCES, listed, tmp_path, short, str, likeness, [].append)


def test_a_description_has_an_adult_age_and_the_gender():
    for seed in range(200):
        for gender, word in (("male", "男性"), ("female", "女性")):
            age, text = describe(gender, random.Random(seed))
            assert AGES[0] <= age <= AGES[1] and f"{age}岁的{word}" in text
