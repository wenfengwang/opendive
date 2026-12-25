import hashlib
import io
import json
import random
import tarfile
from types import SimpleNamespace

import numpy as np
import pytest
from test_voices import assets as one_room  # noqa: F401

from voices import audio as au
from voices import people
from voices.acoustics import Assets, record
from voices.align import WordAligner, settle
from voices.request import RequestError, parse

RATE = au.RATE
TRAIN_ROOM, TEST_ROOM = "Room001", "Room002"


@pytest.fixture
def assets(one_room):  # noqa: F811
    index = json.loads((one_room / "index.json").read_text())
    for r in index["rirs"][:]:
        au.write_wav(one_room / f"test-{r['path']}", au.load(one_room / r["path"]) ** 3)
        index["rirs"].append(r | {"path": f"test-{r['path']}", "room": TEST_ROOM})
        r["room"] = TRAIN_ROOM
    (one_room / "index.json").write_text(json.dumps(index))
    return one_room


def spoken(request):
    return [request.spoken(t) for t in request.turns]


def test_marks_give_every_word_a_role_and_leave_the_intended_request():
    r = parse("[distance 2] [noise cafe 12] Um, [repeat move the] file to [correct March | no wait, | April]. [other Lunch?] [aside One minute.] [pause 0.8] Then close it. [pause 2]", "en")
    assert [(w.text, w.role) for w in r.turns[0].words] == [
        ("Um", "request"), ("move", "repeat"), ("the", "repeat"), ("move", "request"), ("the", "request"), ("file", "request"), ("to", "request"),
        ("March", "retracted"), ("no", "edit"), ("wait", "edit"), ("April", "request"),
    ]
    assert [t.who for t in r.turns] == ["user", "other", "aside", "user"]
    assert r.turns[3].words[0].pause == 0.8 and r.trailing == 2.0
    assert (r.distance, r.noise) == (2.0, ("cafe", 12.0))
    assert r.intended == "Um, move the file to April. Then close it."


def test_mandarin_is_timed_by_character_and_latin_words_stay_whole():
    r = parse("把Chrome打开，[correct 左边 | 不对， | 右边]。", "zh")
    assert [w.text for w in r.words] == ["把", "Chrome", "打", "开", "左", "边", "不", "对", "右", "边"]
    assert r.intended == "把Chrome打开，右边。"


def test_a_pause_is_written_the_way_that_makes_the_voice_stop():
    assert spoken(parse("Open the, [pause 0.7] uh, display settings.", "en")) == ["Open the... uh, display settings."]
    assert spoken(parse("Zoom in. [pause 1] More? [pause 1] Okay.", "en")) == ["Zoom in. More? Okay."]
    assert spoken(parse("把窗口[pause 0.5]拖过去，[pause 0.5]好。", "zh")) == ["把窗口……\n拖过去，\n好。"]
    assert spoken(parse("[repeat 我想]删掉它", "zh")) == ["我想，我想删掉它"]


@pytest.mark.parametrize(
    ("text", "lang", "message"),
    [
        ("Meet at 10:30", "en", "write out '1'"), ("Open 设置", "en", "in an English request"), ("Open [pause] it", "en", "must be a number"),
        ("Open [pause 99] it", "en", "between"), ("[shout Open] it", "en", "unknown mark"), ("[repeat [aside a] b] c", "en", "inside another mark"),
        ("[repeat ,] it", "en", "no words"), ("Open [repeat it", "en", "not closed"), ("Open] it", "en", "unmatched"), ("[correct a] b", "en", "A | B"),
        ("[aside Hi there.]", "en", "nothing is said to the computer"), ("[noise rain 10] Open it", "en", "unknown noise"), ("ouvre", "fr", "unknown language"),
    ],
)
def test_a_text_that_cannot_be_spoken_as_marked_is_refused(text, lang, message):
    with pytest.raises(RequestError, match=message.replace("|", r"\|")):
        parse(text, lang)


def test_people_are_split_once_and_for_all():
    rows = people.people()
    assert len({p["id"] for p in rows}) == len(rows)
    assert all(people.source(p["id"])["license"] == p["license"] for p in rows)
    for lang in ("en", "zh"):
        test = people.voices(lang, "test")
        assert len(test) >= 20 and {v.gender for v in test} == {"female", "male"}
        assert not {v.id for v in test} & {v.id for v in people.voices(lang, "train")}
    first = people.LIST.read_bytes().splitlines(keepends=True)[:467]
    assert hashlib.sha256(b"".join(first)).hexdigest() == "b04b5a570ec8db993717908f0420a0691afc57f141a7f223ed16f77c63a0e671"


def test_fetch_keeps_only_listed_clips_that_match_their_checksum(tmp_path, monkeypatch):
    archive = tmp_path / "corpus.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        for name in ("a.wav", "b.wav", "c.wav"):
            info = tarfile.TarInfo(name)
            info.size = 5
            tar.addfile(info, io.BytesIO(name.encode()))

    def person(name, content):
        return {"id": name, "ref": f"people/{name}", "source": archive.as_uri(), "member": name, "sha256": hashlib.sha256(content).hexdigest()}

    out = tmp_path / "home"
    monkeypatch.setattr(people, "people", lambda: (person("b.wav", b"b.wav"),))
    assert people.fetch(out) == 1 and people.fetch(out) == 0
    assert [p.name for p in (out / "people").iterdir()] == ["b.wav"]
    monkeypatch.setattr(people, "people", lambda: (person("c.wav", b"other"),))
    with pytest.raises(ValueError, match="not the clip listed"):
        people.fetch(out)
    monkeypatch.setattr(people, "people", lambda: (person("d.wav", b"d.wav"),))
    with pytest.raises(ValueError, match="has no"):
        people.fetch(out)


def tones(spans, seconds):
    t = np.arange(round(seconds * RATE)) / RATE
    on = np.any([(t >= a) & (t < b) for a, b in spans], axis=0)
    return (0.3 * np.sin(2 * np.pi * 440 * t) * on).astype(np.float32)


def test_word_edges_next_to_a_gap_move_to_where_the_sound_stops_and_starts():
    truth = [(0.30, 0.60), (1.00, 1.25), (1.25, 1.50)]
    found = settle(tones(truth, 2.0), [(0.36, 0.52), (0.94, 1.25), (1.25, 1.58)])
    assert np.allclose(found, truth, atol=0.02)
    joined = settle(tones([(0.3, 1.0)], 1.3), [(0.3, 0.6), (0.7, 1.0)])
    assert joined[0][1] == joined[1][0]


def test_times_are_averaged_over_shifted_copies_of_the_clip():
    truth = [(0.33, 0.61), (0.61, 0.95)]

    def align(audio, text, language):
        shift = (len(audio[0][0]) - RATE) / RATE
        on_grid = [[SimpleNamespace(start_time=round((a + shift) / 0.08) * 0.08, end_time=round((b + shift) / 0.08) * 0.08) for a, b in truth]]
        return on_grid if text == ["one two"] else [on_grid[0][:1]]

    aligner = WordAligner("fake")
    aligner._model = SimpleNamespace(align=align)
    clip = tones(truth, 1.0)
    assert np.allclose(aligner([clip], [["one", "two"]], ["en"])[0], truth, atol=0.012)
    assert aligner([clip], [["one", "three"]], ["en"]) == [None]


def level(x, a=0.0, b=None):
    part = x[round(a * RATE) : None if b is None else round(b * RATE)]
    return 20 * np.log10(np.sqrt(np.mean(np.square(part, dtype=np.float64))))


def test_distance_noise_and_a_second_person_change_what_the_microphone_hears(assets):
    voice, silence = tones([(0.5, 1.5)], 2.0), np.zeros(2 * RATE, np.float32)

    def heard(user=voice, other=None, distance=None, noise=None, seed=1):
        return record(user, other, distance, noise, "test", random.Random(seed), random.Random(seed), assets)

    close = heard()
    assert -27 < level(close, 0.6, 1.4) < -25 and -61 < level(close, 0, 0.4) < -59
    assert np.array_equal(close, heard()) and np.max(np.abs(close)) <= 1
    assert level(close, 0.6, 1.4) - level(heard(distance=2.0), 0.6, 1.4) > 8
    noisy = heard(noise=("cafe", 10.0))
    assert 8 < level(noisy, 0.6, 1.4) - level(noisy, 0, 0.4) < 12
    both = heard(user=tones([(0.2, 0.8)], 2.0), other=tones([(1.2, 1.8)], 2.0))
    assert 6 < level(both, 0.3, 0.7) - level(both, 1.3, 1.7) < 20
    assert len(heard(user=silence + voice, distance=1.0)) == len(voice)


def test_training_and_test_share_no_room_and_no_part_of_a_noise_recording(assets):
    bank = Assets(assets)
    train, test = ({bank.rir(d, random.Random(seed), split).tobytes() for d in (0.5, 1.0, 3.0) for seed in range(5)} for split in ("train", "test"))
    assert len(train) == len(test) == 3 and not train & test
    for kind in ("room", "office", "cafe"):
        whole = au.load(assets / f"{kind}.wav")
        edge = len(whole) * 4 // 5
        for split, part in (("train", whole[:edge]), ("test", whole[edge:])):
            for seed in range(20):
                heard = bank.noise(kind, 800, random.Random(seed), split)
                assert any(np.array_equal(heard, part[i : i + 800]) for i in np.flatnonzero(part == heard[0]))
