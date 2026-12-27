import json
import re
import shutil
import wave
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from sd_server.native.format import Click, Codec, Press, Reply, Result, Settings, Status, TypeText, Unit
from sd_server.native.session_file import (
    SAMPLE_RATE, Session, Source, StoredUnit, check, from_json, read, read_audio, replay, summary, to_json, write,
)
from test_native_format import ByteTokenizer

DESIGN = Path(__file__).parents[2] / "docs" / "design"
SPEC, EXAMPLES = DESIGN / "session-file.md", DESIGN / "session-file"
DONE = Result("succeeded")
DRAWN = Source("Drawings", "1", "MIT")
CLICK = Reply(action=Click((1, 2)))


@pytest.fixture
def codec():
    return Codec(ByteTokenizer(), Settings(max_output=400, max_speech=100))


@pytest.fixture
def examples(tmp_path):
    shutil.copytree(EXAMPLES, tmp_path, dirs_exist_ok=True)
    return tmp_path


def record(path, samples, rate=SAMPLE_RATE):
    path.parent.mkdir(exist_ok=True)
    with wave.open(str(path), "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(rate)
        file.writeframes(np.asarray(samples, "<i2").tobytes())


def draw(path, colour):
    path.parent.mkdir(exist_ok=True)
    Image.new("RGB", (64, 36), colour).save(path)


def session(name, split="train", units=(StoredUnit("a.png"), StoredUnit()), sources=(DRAWN,)):
    return Session(name, split, sources, f"{name}.wav", units)


def test_the_examples_pass_and_come_back_the_same(tmp_path, codec):
    lists = [EXAMPLES / "train.jsonl", EXAMPLES / "test.jsonl"]
    assert check(lists, codec) == []
    for path in lists:
        write(tmp_path / path.name, read(path))
        assert (tmp_path / path.name).read_bytes() == path.read_bytes()


def test_the_session_in_the_spec_is_one_of_the_examples():
    shown, = re.findall(r"```json\n(.*?)```", SPEC.read_text(), re.S)
    assert from_json(json.loads(shown)) in list(read(EXAMPLES / "train.jsonl"))


def test_replay_gives_what_history_takes():
    stored = next(read(EXAMPLES / "train.jsonl"))
    pairs = list(replay(stored, EXAMPLES, Settings(), lambda path: ((path.name,), ("tile",))))
    sound = [unit.audio for unit, *_ in pairs]
    assert all(learn for *_, learn in pairs)
    assert [(replace(unit, audio=None), reply) for unit, reply, _ in pairs] == [
        (Unit(views=(("search.png",), ("tile",))), Reply()),
        (Unit(), Reply("The search box is at the top.", Click((555, 118)), "Looking for trains.", True)),
        (Unit(result=DONE), Reply(action=TypeText("trains to Oslo"))),
        (Unit(views=(("search-typed.png",), ("tile",)), result=DONE), Reply(action=Press("enter"))),
        (Unit(result=DONE), Reply()),
        (Unit(views=(("page-1.png",), ("tile",))), Reply(action=Status("finish"), speech="Here are the trains.", speech_ends=True)),
    ]
    assert np.array_equal(sound, read_audio(stored, EXAMPLES))


def test_a_unit_can_be_kept_from_training(tmp_path):
    record(tmp_path / "s.wav", [])
    stored = session("s", units=(StoredUnit("a.png"), StoredUnit(reply=CLICK, learn=False), StoredUnit(result=DONE)))
    assert to_json(stored)["units"] == [{"screen": "a.png"}, {"action": {"CLICK": (1, 2)}, "learn": False}, {"result": {"status": "succeeded"}}]
    assert from_json(json.loads(json.dumps(to_json(stored)))) == stored
    assert [(reply, learn) for _, reply, learn in replay(stored, tmp_path, Settings(), lambda path: ())] == [(Reply(), True), (CLICK, False), (Reply(), True)]


def test_a_unit_can_have_a_weight(tmp_path):
    record(tmp_path / "s.wav", [])
    stored = session("s", units=(StoredUnit("a.png"), StoredUnit(reply=CLICK, learn=-0.25), StoredUnit(result=DONE, learn=1.0)))
    assert [unit.get("learn") for unit in to_json(stored)["units"]] == [None, -0.25, None]
    assert from_json(json.loads(json.dumps(to_json(stored)))) == stored
    assert [learn for *_, learn in replay(stored, tmp_path, Settings(), lambda path: ())] == [1, -0.25, 1]


def test_silence_follows_the_end_of_the_recording(tmp_path):
    record(tmp_path / "s.wav", np.arange(24_000) % 1000 - 16_384)
    sound = read_audio(session("s", units=(StoredUnit("a.png"), StoredUnit(), StoredUnit())), tmp_path)
    assert sound.shape == (3, 16_000) and sound.dtype == np.float32
    assert sound[0, 0] == -0.5 and sound[1, 7_999] != 0
    assert not sound[1, 8_000:].any() and not sound[2].any()


def test_a_screen_is_sent_again_when_it_has_not_changed_for_a_while(tmp_path):
    record(tmp_path / "s.wav", [])
    units = (StoredUnit("a.png"), StoredUnit(), StoredUnit("b.png"), StoredUnit("b.png"), *[StoredUnit()] * 10)
    sent = [unit.views for unit, *_ in replay(session("s", units=units), tmp_path, Settings(), lambda path: ((path.name,),))]
    assert {k: views for k, views in enumerate(sent) if views} == {0: (("a.png",),), 2: (("b.png",),), 12: (("b.png",),)}


def test_a_broken_line_is_named(tmp_path):
    good = json.dumps(to_json(session("a")))
    (tmp_path / "list.jsonl").write_text(f"{good}\n{good[:-1]}\n")
    with pytest.raises(ValueError, match=r"list\.jsonl:2: "):
        list(read(tmp_path / "list.jsonl"))


def test_a_list_is_replaced_only_when_the_new_one_is_complete(tmp_path):
    path = tmp_path / "list.jsonl"
    write(path, [session("a")])
    with pytest.raises(ZeroDivisionError):
        write(path, (session(str(1 // k)) for k in (1, 0)))
    assert [s.id for s in read(path)] == ["a"]


@pytest.mark.parametrize("change, message", [
    ({"format": "opendive-session/2"}, "format is not"),
    ({"split": "validation"}, "split is one of"),
    ({"sources": []}, "sources is empty"),
    ({"sources": [{"name": "Drawings", "version": "1"}]}, "a source lacks license"),
    ({"audio": "/tmp/a.wav"}, "leads out of the folder"),
    ({"language": "en"}, "no field language; extra fields go into info"),
    ({"unit_seconds": "1"}, "unit_seconds is a positive number"),
    ({"units": [{}]}, "the first unit has no screen"),
    ({"units": [{"screen": "../a.png"}]}, "unit 0: ../a.png leads out of the folder"),
    ({"units": [{"screen": "a.png"}, {"acton": {"HOVER": [1, 2]}}]}, "unit 1: a unit has no field acton"),
    ({"units": [{"screen": "a.png", "action": {"CLICK": [1, 1001]}}]}, "unit 0: a point is"),
    ({"units": [{"screen": "a.png", "result": {"status": "failed"}}]}, "unit 0: a result has a code"),
    ({"units": [{"screen": "a.png", "speech_ends": True}]}, "unit 0: no speech to end"),
    ({"units": [{"screen": "a.png", "learn": "no"}]}, "unit 0: learn is true, false or a number"),
    ({"units": [{"screen": "a.png", "learn": float("nan")}]}, "unit 0: learn is true, false or a number"),
])
def test_lines_that_are_refused(change, message):
    with pytest.raises(ValueError, match=re.escape(message)):
        from_json(to_json(session("a")) | change)


@pytest.mark.parametrize("units, message", [
    ([StoredUnit("a.png"), StoredUnit("lost.png")], "unit 1: can't read lost.png"),
    ([StoredUnit("a.png"), StoredUnit("copy.png")], "unit 1: copy.png is the same picture as before"),
    ([StoredUnit("a.png", reply=CLICK), StoredUnit(reply=CLICK)], "unit 1: the last action has no result yet"),
    ([StoredUnit("a.png"), StoredUnit(result=DONE)], "unit 1: a result needs an open action"),
    ([StoredUnit("a.png", reply=Reply(speech="x" * 101))], "unit 0: speech is longer than 100 tokens"),
])
def test_check_finds_the_unit_that_is_wrong(tmp_path, codec, units, message):
    draw(tmp_path / "a.png", "red")
    draw(tmp_path / "copy.png", "red")
    record(tmp_path / "s.wav", [1])
    write(tmp_path / "list.jsonl", [session("s", units=tuple(units))])
    assert check([tmp_path / "list.jsonl"], codec) == [f"list.jsonl:1: {message}"]


@pytest.mark.parametrize("samples, rate, message", [
    (None, SAMPLE_RATE, "can't read s.wav"),
    ([1], 24_000, "s.wav is not 16 kHz, mono and 16 bits"),
    (np.ones(32_001), SAMPLE_RATE, "s.wav is longer than the session"),
])
def test_check_finds_recordings_that_do_not_fit(tmp_path, codec, samples, rate, message):
    draw(tmp_path / "a.png", "red")
    if samples is not None:
        record(tmp_path / "s.wav", samples, rate)
    write(tmp_path / "list.jsonl", [session("s")])
    problem, = check([tmp_path / "list.jsonl"], codec)
    assert problem.startswith(f"list.jsonl:1: {message}")


def test_an_id_names_one_session(examples, codec):
    trains, page = read(examples / "train.jsonl")
    write(examples / "part.jsonl", [page])
    assert check([examples / "train.jsonl", examples / "part.jsonl"], codec) == []
    write(examples / "part.jsonl", [page, replace(page, info={}), trains, trains])
    assert check([examples / "part.jsonl"], codec) == [
        "part.jsonl:2: the session at part.jsonl:1 is also called page-5-en",
        "part.jsonl:4: the session at part.jsonl:3 is also called trains-en",
    ]


@pytest.mark.parametrize("shared", ["picture", "recording", "Voices item, speaker-7"])
def test_test_sessions_share_nothing_with_the_others(tmp_path, codec, shared):
    for k, name in enumerate(("train", "test")):
        draw(tmp_path / f"{name}.png", "red" if shared == "picture" else (k, 0, 0))
        record(tmp_path / f"{name}.wav", [1] if shared == "recording" else [k + 1])
        voice = Source("Voices", "2", "CC-BY-4.0", "speaker-7" if "speaker-7" in shared else f"speaker-{k}")
        write(tmp_path / f"{name}.jsonl", [session(name, name, (StoredUnit(f"{name}.png"),), (DRAWN, voice))])
    assert check([tmp_path / "train.jsonl", tmp_path / "test.jsonl"], codec) == [
        f"test.jsonl:1: the train session at train.jsonl:1 has the same {shared}"]


def test_silent_recordings_are_not_shared_material(tmp_path, codec):
    for k, name in enumerate(("train", "test")):
        draw(tmp_path / f"{name}.png", (k, 0, 0))
        record(tmp_path / f"{name}.wav", np.zeros(100 * k))
    write(tmp_path / "all.jsonl", [session(name, name, (StoredUnit(f"{name}.png"),)) for name in ("train", "test")])
    assert check([tmp_path / "all.jsonl"], codec) == []


def test_summary_counts_what_the_model_writes():
    assert summary(read(EXAMPLES / "train.jsonl")).splitlines() == [
        "  sessions: 2 train",
        "  language: 2 en",
        "  units: 3 waiting, 2 CLICK, 2 STATUS, 1 TYPE, 1 PRESS",
        "  sources: 2 OpenDive examples 1 (MIT)",
        "  length: 0:00:09",
    ]
