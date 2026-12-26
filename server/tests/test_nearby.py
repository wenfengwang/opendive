import json
import re
import sys
from collections import Counter

import numpy as np
import pytest
from test_spoken_requests import assets, one_room  # noqa: F401
from voices import people
from voices.acoustics import SPEECH_DBFS, record
from voices.audio import RATE, read_wav, write_wav
from voices.request import parse

from realtime_cost.__main__ import main, reference
from realtime_cost.nearby import cut, join, requests, talks
from realtime_cost.noise import alone, background, kind, listed, scenes

LOW, HIGH = 500, 1500


@pytest.fixture
def clips(tmp_path, assets, monkeypatch):  # noqa: F811
    """Two short talks, one of them on the phone. Every sentence is a tone of one second, higher for the second person, between two seconds of quiet."""
    short = {"Chat_zh_1": {"people": ["a", "b"], "lines": ["x"] * 8}, "Chat_zh_2": {"people": ["a"], "lines": ["x"] * 8}}
    monkeypatch.setattr("realtime_cost.nearby.talks", lambda: short)
    (tmp_path / "home").mkdir()
    (tmp_path / "home" / "acoustics").symlink_to(assets)
    monkeypatch.setenv("VOICES_HOME", str(tmp_path / "home"))
    rows = []
    for name, talk in short.items():
        for n in range(8):
            sound = np.zeros(5 * RATE, np.float32)
            sound[2 * RATE : 3 * RATE] = 0.1 * np.sin(2 * np.pi * (HIGH if n % len(talk["people"]) else LOW) * np.arange(RATE) / RATE)
            write_wav(tmp_path / "clips" / f"{name}.{n:02}.wav", sound)
            rows.append({"id": f"{name}.{n:02}", "words": [{"t": 2.0, "end": 2.4}, {"t": 2.4, "end": 3.0}]})
    (tmp_path / "clips.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows))
    return tmp_path


def heard(sound):
    """Who can be heard in every 20 ms: L, H, both (B) or nobody (a point)."""
    frames = sound[: len(sound) // 320 * 320].reshape(-1, 320)
    turn = np.exp(-2j * np.pi * np.outer([LOW, HIGH], np.arange(320)) / RATE)
    tones = abs(frames @ turn.T)
    low, high = (tones > 0.1 * tones.max()).T
    return "".join("B" if a and b else "L" if a else "H" if b else "." for a, b in zip(low, high))


def test_two_people_take_turns_without_long_breaks(clips):
    said = heard(join("Chat_zh_1", clips))
    assert re.sub(r"(.)\1*", r"\1", re.sub(r"[.B]", "", said)) == "LH" * 4
    assert max(map(len, re.findall(r"\.+", said)), default=0) * 0.02 <= 1.2
    assert np.array_equal(join("Chat_zh_1", clips), join("Chat_zh_1", clips))


def test_long_pauses_inside_a_sentence_get_shorter():
    words, sound = [{"t": 1.0, "end": 1.4}, {"t": 1.5, "end": 2.0}, {"t": 3.0, "end": 3.5}], np.full(5 * RATE, 0.001, np.float32)
    for word in words:
        sound[round(word["t"] * RATE) : round(word["end"] * RATE)] = 0.1
    said = abs(cut(sound, words))
    parts = re.findall(r"1+|0+", "".join("1" if loud else "0" for loud in said[::160] > said.max() / 2))
    assert [len(part) / 100 for part in parts] == pytest.approx([0.05, 0.4, 0.1, 0.5, 0.3, 0.5, 0.1], abs=0.011)
    assert said[0] == said[-1] == 0


def test_on_the_phone_somebody_stops_to_listen(clips):
    said = heard(join("Chat_zh_2", clips))
    pauses = [0.02 * len(pause) for pause in re.findall(r"\.+", said.strip("."))]
    assert not re.search("[HB]", said) and len(pauses) == 7 and all(0.9 < pause < 3.2 for pause in pauses)


def test_the_talk_takes_place_in_a_room_for_tests(clips, monkeypatch):
    rooms = []
    monkeypatch.setattr("realtime_cost.nearby.record", lambda *what: rooms.append(what[2:5]) or record(*what))
    join("Chat_zh_1", clips)
    (distance, noise, split), = rooms
    assert 1.5 <= distance <= 3.0 and noise is None and split == "test"


def test_nobody_real_and_nobody_from_training_talks_nearby():
    rows = list(requests())
    assert len({row["id"] for row in rows}) == len(rows) and {row["voice"] for row in rows} < {voice.id for voice in people.voices("zh", "test")}
    assert all(row["voice"].startswith(people.DESIGNED) and row["split"] == "test" for row in rows)
    everybody = [person for talk in talks().values() for person in talk["people"]]
    assert len({*everybody}) == len(everybody) == 7
    assert {word.role for row in rows for word in parse(row["text"], row["lang"]).words} == {"request"} and not any("[" in row["text"] for row in rows)


@pytest.fixture
def recordings(tmp_path):
    for n, name in enumerate([*(name for _, name, _ in listed()), *talks()]):
        write_wav(tmp_path / f"{name}.wav", np.random.default_rng(n).normal(0, 0.1, (2 + n % 3) * RATE).astype(np.float32))
    return tmp_path


def test_people_nearby_only_speak_mandarin_next_to_a_request_in_mandarin_and_only_if_asked_to(recordings):
    def about(*what):
        return background(recordings, *what)[1]

    assert about("mail_star_zh", "talk", 15) == about("mail_star_en", "talk", 15) == about("mail_star_en", "talk", 15, True)
    assert about("mail_star_en", "talk", 15)["language"] == "en" and about("mail_star_en", "talk", 15)["recordings"][0].startswith("Neighbor")
    mandarin = about("mail_star_zh", "talk", 15, True)
    assert mandarin["language"] == "zh" and {*mandarin["recordings"]} < {*talks()} and len(mandarin["recordings"]) == 1
    assert 20 * np.log10(np.std(background(recordings, "mail_star_zh", "talk", 15, True)[0])) == pytest.approx(SPEECH_DBFS - 15, abs=0.1)
    for scene in ("cafe", "typing"):
        assert about("mail_star_zh", scene, 15) == about("mail_star_zh", scene, 15, True) and "language" not in about("mail_star_zh", scene, 15)


def test_every_talk_gets_a_fair_share_of_the_tasks(recordings):
    where = scenes(reference())
    own = [task for task in reference() if not task.startswith("ceiling1-")]
    played = {task: background(recordings, task, "talk", 15, True)[1]["recordings"][0] for task in own if task.endswith("zh") and where[kind(task)] == "talk"}
    assert len(played) == 47 and min(Counter(played.values()).values()) >= 10
    assert len({played[task] for task in alone(where, own) if task in played}) == 4


def test_the_commands_make_the_recordings(clips, monkeypatch, capsys):
    downloaded = []
    monkeypatch.setattr("realtime_cost.noise.fetch", downloaded.append)
    monkeypatch.setattr(sys, "argv", ["realtime_cost", "noise", str(clips / "noise"), "--nearby", str(clips)])
    main()
    assert downloaded == [clips / "noise"] and sorted(path.stem for path in downloaded[0].iterdir()) == ["Chat_zh_1", "Chat_zh_2"]
    assert len(read_wav(downloaded[0] / "Chat_zh_1.wav")[0]) == len(join("Chat_zh_1", clips))
    monkeypatch.setattr(sys, "argv", ["realtime_cost", "lines", "--nearby"])
    main()
    assert [json.loads(line) for line in capsys.readouterr().out.splitlines()] == list(requests())


def test_a_session_plays_what_the_command_asks_for(tmp_path, monkeypatch):
    played = []

    def background(*what):
        played.append(what)
        raise SystemExit

    monkeypatch.setattr("native_eval.link.Remote", lambda socket: None)
    monkeypatch.setattr("realtime_cost.noise.background", background)
    task = next(f"{name}_zh" for name, scene in scenes(reference()).items() if scene == "talk")
    monkeypatch.setattr(sys, "argv", ["realtime_cost", "tasks", "socket", str(tmp_path / "out"), "--condition", "live-trained", "--nobody", "--task", task, "--noise", str(tmp_path), "--below", "5", "--same-language"])
    with pytest.raises(SystemExit):
        main()
    assert played == [(tmp_path, task, "talk", 5, True)]


def test_only_noise_has_people_nearby(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["realtime_cost", "tasks", "socket", str(tmp_path), "--condition", "live-trained", "--same-language"])
    with pytest.raises(SystemExit, match="--same-language"):
        main()
