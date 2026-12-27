import hashlib
import io
import json
import random
import tarfile
from collections import Counter
from types import SimpleNamespace

import numpy as np
import pytest
from test_designed_voices import likeness, tone
from test_voices import assets as one_room  # noqa: F401

from voices import audio as au
from voices import people
from voices.acoustics import Assets, record
from voices.align import WordAligner, settle
from voices.bank import VoiceSpec
from voices.check import Checker
from voices.likeness import ReferenceLikeness
from voices.reading import read_out, respelled, unit
from voices.request import RequestError, parse
from voices.speak import Speaker, read, speak

RATE = au.RATE
EXAMPLES = people.LIST.with_name("examples.jsonl")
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
    assert [w.text for w in parse("看'帮忙'的邮件，don't 那封", "zh").words] == [*"看帮忙的邮件", "don't", *"那封"]


def test_a_colon_or_dot_next_to_a_chinese_character_is_punctuation_and_not_part_of_a_word():
    def written(text):
        return [w.text + w.tail for w in parse(text, "zh").words]

    assert written("时间改成:九点") == ["时", "间", "改", "成:", "九", "点"]
    assert written("九:三十") == ["九:", "三", "十"]
    assert written("3.打开它") == ["3.", "打", "开", "它"]
    assert written("改到9:30，看C:\\temp和报告.docx") == ["改", "到", "9:30，", "看", "C:\\temp", "和", "报", "告", ".docx"]


def test_numbers_and_symbols_stay_as_written_and_are_given_to_the_voice_as_words():
    r = parse("Set go.java to 45%, [pause 0.5] then press Ctrl+C.", "en")
    assert r.intended == "Set go.java to 45%, then press Ctrl+C."
    assert spoken(r) == ["Set go dot java to forty-five percent... then press Ctrl C."]
    assert [(w.text, w.units) for w in r.words if w.said] == [("go.java", ["go", "dot", "java"]), ("45%", ["forty-five", "percent"]), ("Ctrl+C", ["Ctrl", "C"])]
    r = parse("把 B2 到 B10 的字号改成 12 磅，再存成 2025.pdf", "zh")
    assert r.intended == "把 B2 到 B10 的字号改成 12 磅，再存成 2025.pdf"
    assert [w.said for w in r.words if w.said] == ["B 二", "B 十", "十二", "二零二五 点 P D F"]


@pytest.mark.parametrize(
    ("token", "around", "english", "mandarin"),
    [
        ("9:05", "", "nine oh five", "九点零五分"), ("16:10", "ratio", "sixteen by ten", "十六 比 十"), ("4:3", "", "four by three", "四 比 三"),
        ("2024-10-05", "", "October fifth twenty twenty-four", "二零二四年十月五号"), ("$45.50", "", "forty-five dollars fifty", "四十五点五零 美元"),
        ("1,200", "", "one thousand two hundred", "一千二百"), ("-3", "", "minus three", "负 三"), ("20%", "", "twenty percent", "百分之二十"),
        ("3/4", "", "three quarters", "四分之三"), ("A1:B4", "", "Eigh one to B four", "A 一 到 B 四"), ("AH13", "", "A H thirteen", "A H 十三"), ("6-row", "", "six row", "六 row"), ("2.5x", "", "two point five x", "二点五 倍"),
        ("22nd", "", "twenty-second", "第二十二"), ("C#", "", "C sharp", "C sharp"), ("a_b.docx", "", "a underscore b dot doc X", "a 下划线 b 点 doc X"),
    ],
)
def test_a_token_is_read_the_way_people_say_it(token, around, english, mandarin):
    assert (read_out(token, "en", around), read_out(token, "zh", around)) == (english, mandarin)


def test_a_number_is_read_by_what_stands_next_to_it():
    assert [read_out("2", "zh", "", after) for after in ("个文件", "月", " MB", "")] == ["两", "二", "two", "二"]
    assert (read_out("2025", "zh", "", " 年"), read_out("2025", "zh", "共 ", " 行")) == ("二零二五", "两千零二十五")
    assert (read_out("11", "en", "January "), read_out("1998", "en"), read_out("2005", "en")) == ("eleventh", "nineteen ninety-eight", "two thousand five")
    assert (unit("px", "en", "to 20 "), unit("px", "zh", "改成 20 "), unit("px", "en", "the ")) == ("pixels", "像素", "")


@pytest.mark.parametrize("text", ["删掉第 11 行", "把张伟那行标黄", "就用三月那行", "往下移一行", "表头行高度", "行距设为二", "15 到 17 的行", "待审核的行数", "拖住行号 5", "第三行不要动", "删掉多行", "那五行文字", "那行文字", "看 竹节棉 行在 C 列的格子", "挑出曹强行的B列", "看到 夏芳 这行了吗", "行头是豆瓣酱的话", "把轻羽行的备注格子选中", "9 和 11 之间选全行", "下面的行往上提"])
def test_a_row_is_not_said_like_all_right(text):
    r = parse(text, "zh")
    assert [w.said for w in r.words if w.text == "行"] == ["航"] and r.intended.replace(" ", "") == text.replace(" ", "")


@pytest.mark.parametrize("text", ["看着写着九月的[pause 1.7]行，在 C 列选一下", "包括 6 到 10 的[pause 1.4]行", "要选的是李杰行的[pause 0.8]B 列", "[repeat 往下移]一[pause 0.5]行", "HIIT 行的[pause 0.6]心率区间", "把第[correct 三行 | 不对， | 四行]删掉"])
def test_a_row_is_a_row_next_to_a_mark(text):
    rows = [w.said for w in parse(text, "zh").words if w.text == "行"]
    assert rows and set(rows) == {"航"}


def test_rename_and_bring_up_get_the_right_sound():
    r = parse("把它重命名成预算，再把设置窗口调[pause 0.6]出来", "zh")
    assert [(w.text, w.said) for w in r.words if w.said] == [("重", "虫"), ("调", "掉")] and r.intended == "把它重命名成预算，再把设置窗口调出来"
    assert not any(w.said for w in parse("重新调整长度，别重复，重做一遍再了解一下", "zh").words)


@pytest.mark.parametrize("text", ["那行，就这样", "嗯那行吧", "这样就行", "行，删掉", "删掉行吗", "调到五十行不行", "差不多行了", "单行道", "那个不行", "打开运行状态", "旅行计划", "那行程单呢", "正在进行", "执行 B 列的宏", "再不行，在 B 列试试", "流行的格式"])
def test_all_right_is_not_said_like_a_row(text):
    assert not any(w.said for w in parse(text, "zh").words)


def test_strings_of_letters_are_said_one_by_one_and_misread_names_are_respelled():
    r = parse("把 xlsx 和 PNG 拖到 pycharm 里，输入 qwer 和 aaa", "zh")
    assert r.intended == "把 xlsx 和 PNG 拖到 pycharm 里，输入 qwer 和 aaa"
    assert [w.said for w in r.words if w.said] == ["X L S X", "P N G", "Pie Charm", "Q W E R", "A A A"]
    assert not any(map(respelled, ["Photoshop", "try", "my", "were", "Mrs", "TV", "III", "ctrl", "hmm", "GitHub", "USB"]))


def test_a_pause_is_written_the_way_that_makes_the_voice_stop():
    assert spoken(parse("Open the, [pause 0.7] uh, display settings.", "en")) == ["Open the... uh, display settings."]
    assert spoken(parse("Zoom in. [pause 1] More? [pause 1] Okay.", "en")) == ["Zoom in. More? Okay."]
    assert spoken(parse("把窗口[pause 0.5]拖过去，[pause 0.5]好。", "zh")) == ["把窗口……\n拖过去，\n好。"]
    assert spoken(parse("[repeat 我想]删掉它", "zh")) == ["我想，我想删掉它"]


@pytest.mark.parametrize(
    ("text", "lang", "message"),
    [
        ("Open the √ menu", "en", "write out '√'"), ("Find Đồng Hồ", "en", "write out 'Đ'"), ("Call it ___", "en", "write out '___'"), ("Open 设置", "en", "in an English request"), ("Open [pause] it", "en", "must be a number"),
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
    first = people.LIST.read_bytes().splitlines(keepends=True)[:303]
    assert hashlib.sha256(b"".join(first)).hexdigest() == "a9a28d998d90780fbcc6a30c758e91840f0ad101f64172220138a984b266c0a6"


def test_mandarin_voices_are_adults_and_designed_ones_make_up_for_missing_men():
    rows = [p for p in people.people() if p["lang"] == "zh"]
    assert {p["age"] for p in rows if "description" not in p} == {"26-40", "41+"}
    designed = [p for p in rows if "description" in p]
    assert all(26 <= int(p["age"]) <= 70 and f"{p['age']}岁" in p["description"] for p in designed)
    for key in ("description", "seed", "text", "sha256"):
        assert len({p[key] for p in designed}) == len(designed)
    assert not any(p["split"] == "train" and (p["accent"] or "低沉" in p["description"]) for p in designed)
    assert Counter((p["split"], p["gender"]) for p in rows) == {("train", "female"): 73, ("train", "male"): 41, ("test", "female"): 18, ("test", "male"): 18}


def test_fetch_keeps_only_listed_clips_that_match_their_checksum(tmp_path, monkeypatch):
    archive = tmp_path / "corpus.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        for name in ("a.wav", "b.wav", "c.wav"):
            info = tarfile.TarInfo(name)
            info.size = 5
            tar.addfile(info, io.BytesIO(name.encode()))

    def person(name, content, member=True):
        return {"id": name, "ref": f"people/{name}", "source": archive.as_uri(), "member": name if member else None, "sha256": hashlib.sha256(content).hexdigest()}

    out = tmp_path / "home"
    monkeypatch.setattr(people, "people", lambda: (person("b.wav", b"b.wav"), person("designed.wav", b"made", member=False)))
    assert people.fetch(out) == 1 and people.fetch(out) == 0
    assert [p.name for p in (out / "people").iterdir()] == ["b.wav"]
    assert [p["id"] for p in people.without_clip(out)] == ["designed.wav"]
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


class FakeEngine:
    """Says every word as a 0.2 s tone, and stops for 0.4 s where the text has dots, a line break or a question mark."""

    def __init__(self, runs_on=0):
        self.runs_on, self.batches, self.made = runs_on, [], {}

    def time_limit(self, text, lang):
        return 1 + len(text)

    def render_voices(self, specs, texts, seed):
        self.batches.append([(s.id, t) for s, t in zip(specs, texts)])
        out = []
        for text in texts:
            request = parse(text.replace("\n", ""), "zh" if any(c > "一" for c in text) else "en")
            spans, now = [], 0.1
            for word in request.words:
                spans.append((now, now + 0.2))
                stops = any(c in word.tail for c in (".", "…", "?")) or "\n" in text
                now += 0.2 + (0.4 if stops and len(self.batches) > self.runs_on else 0.02)
            audio = tones(spans, spans[-1][1] + 0.1) + np.float32(len(self.made) * 1e-9)
            self.made[audio.tobytes()] = (text, spans)
            out.append(audio)
        return out


class FakeAligner:
    def __init__(self, engine):
        self.engine = engine

    def __call__(self, clips, words, langs):
        return [self.engine.made[c.tobytes()][1] for c in clips]


class FakeChecker(Checker):
    name = "fake"

    def __init__(self, engine, wrong=()):
        self.engine, self.wrong = engine, wrong

    def transcribe(self, audio, lang):
        text = self.engine.made[audio.tobytes()][0]
        return "something else entirely" if any(w in text for w in self.wrong) else text


def speaker(assets, runs_on=0, wrong=(), batch=4, alike=lambda voice, sound: 1.0):
    engine = FakeEngine(runs_on)
    return Speaker(engine, FakeAligner(engine), FakeChecker(engine, wrong), alike, batch, assets)


def requests(path, *rows):
    path.write_text("".join(json.dumps({"lang": "en", "split": "test", **row}) + "\n" for row in rows), encoding="utf-8")
    return read(path)


def lines(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_the_clip_has_the_marked_pauses_and_the_sound_of_each_word_at_its_time(tmp_path, assets):
    jobs = requests(tmp_path / "in.jsonl", {"id": "a", "text": "Open the [pause 0.9] settings [aside Yes.] [pause 0.5] and wait. [pause 1.5]"})
    assert speak(jobs, tmp_path / "out", speaker(assets)) == (1, 0)
    [row] = lines(tmp_path / "out/clips.jsonl")
    words = row["words"]
    assert [(w["text"], w["role"]) for w in words] == [("Open", "request"), ("the", "request"), ("settings", "request"), ("Yes", "aside"), ("and", "request"), ("wait", "request")]
    assert words[0]["t"] == 0.2
    assert round(words[2]["t"] - words[1]["end"], 3) == 0.9 and round(words[4]["t"] - words[3]["end"], 3) == 0.5
    assert round(row["seconds"] - words[-1]["end"], 3) == 1.5
    audio = au.load(tmp_path / "out/clips/a.wav")
    for w in words:
        assert level(audio, w["t"] + 0.02, w["end"] - 0.02) > -40
        assert level(audio, w["end"] + 0.005, w["end"] + 0.015) < -55
    assert level(audio, words[1]["end"] + 0.3, words[2]["t"] - 0.2) < -59
    assert row["intended"] == "Open the settings and wait."
    assert row["heard"] == ["Open the... settings", "Yes.", "and wait."]


def test_a_word_that_is_read_as_several_has_one_time_from_the_first_to_the_last(tmp_path, assets):
    talk = speaker(assets)
    assert speak(requests(tmp_path / "in.jsonl", {"id": "a", "text": "Open go.java now."}), tmp_path / "out", talk) == (1, 0)
    words = lines(tmp_path / "out/clips.jsonl")[0]["words"]
    assert [w["text"] for w in words] == ["Open", "go.java", "now"] and round(words[1]["end"] - words[1]["t"], 2) == 0.64


def test_a_clip_lists_everything_its_sound_was_made_from(tmp_path, assets):
    jobs = requests(tmp_path / "in.jsonl", {"id": "a", "text": "Open it."}, {"id": "b", "text": "[distance 2] [noise cafe 10] Open it. [other Now?]"})
    speak(jobs, tmp_path / "out", speaker(assets))
    a, b = lines(tmp_path / "out/clips.jsonl")
    assert [(s["name"], s.get("item")) for s in a["sources"]] == [("Qwen/Qwen3-TTS-12Hz-1.7B-Base", None), ("LibriTTS-R", a["voice"])]
    assert [(s["name"], s.get("item")) for s in b["sources"]] == [
        ("Qwen/Qwen3-TTS-12Hz-1.7B-Base", None), ("LibriTTS-R", b["voice"]), ("LibriTTS-R", b["other"]), ("RIRS_NOISES", None), ("DEMAND", None),
    ]
    assert all(s.keys() - {"item"} == {"name", "version", "license"} for s in b["sources"])


def test_a_turn_is_said_again_until_it_stops_at_the_pause_and_says_its_text(tmp_path, assets):
    jobs = requests(tmp_path / "in.jsonl", {"id": "a", "text": "Open [pause 0.9] it."}, {"id": "b", "text": "Close it."}, {"id": "c", "text": "Delete it."})
    talk = speaker(assets, runs_on=1, wrong=("Delete",))
    assert speak(jobs, tmp_path / "out", talk) == (2, 1)
    clips, [dropped] = lines(tmp_path / "out/clips.jsonl"), lines(tmp_path / "out/dropped.jsonl")
    assert [c["id"] for c in clips] == ["a", "b"]
    assert [f.split(":")[0] for f in clips[0]["faults"]] == ["pause"] and clips[1]["faults"] == []
    assert dropped["id"] == "c" and [f.split(":")[0] for f in dropped["faults"]] == ["text"] * 3 and "words" not in dropped
    assert sorted(p.name for p in (tmp_path / "out/clips").iterdir()) == ["a.wav", "b.wav"]
    assert sum(len(b) for b in talk.engine.batches) == 3 + 2 + 1


def test_a_turn_in_the_voice_of_somebody_else_is_said_again(tmp_path, assets):
    one, two = (v.id for v in people.voices("en", "test")[:2])
    long = "Open the file that I wrote on Monday."
    jobs = requests(
        tmp_path / "in.jsonl", {"id": "a", "voice": one, "text": f"{long} [other Which one do you mean by that, the letter?]"},
        {"id": "b", "voice": two, "text": long}, {"id": "c", "voice": two, "text": "Close it."},
    )
    third, compared = jobs[0].other.id, []

    def alike(voice, sound):
        compared.append((voice.id, round(len(sound) / RATE, 2)))
        return 0.45 if voice.id == two or len(compared) == 1 else 0.55

    assert speak(jobs, tmp_path / "out", speaker(assets, alike=alike)) == (2, 1)
    assert compared == [(one, 1.74), (third, 1.96), (two, 1.74), (one, 1.74), (two, 1.74), (two, 1.74)]
    clips, [dropped] = lines(tmp_path / "out/clips.jsonl"), lines(tmp_path / "out/dropped.jsonl")
    assert [(c["id"], len(c["faults"])) for c in clips] == [("a", 1), ("c", 0)] and clips[0]["faults"][0].startswith("voice: only 0.45 like")
    assert dropped["id"] == "b" and [f.split(":")[0] for f in dropped["faults"]] == ["voice"] * 3


def test_a_voice_is_compared_with_the_clip_it_was_cloned_from(tmp_path):
    clip = tmp_path / "a.wav"
    au.write_wav(clip, tone(400, 1, people.CLIP_RATE), people.CLIP_RATE)
    alike, voice = ReferenceLikeness(likeness), VoiceSpec("a", "qwen3tts", "en", params={"ref": str(clip)})
    assert alike(voice, tone(400, 2, RATE)) == pytest.approx(1, abs=1e-4)
    clip.unlink()
    assert alike(voice, tone(1400, 2, RATE)) == pytest.approx(np.cos(1), abs=1e-3)


def test_a_second_run_only_speaks_what_is_new(tmp_path, assets):
    first = {"id": "a", "text": "Open it."}
    speak(requests(tmp_path / "in.jsonl", first), tmp_path / "out", speaker(assets))
    talk = speaker(assets)
    assert speak(requests(tmp_path / "in.jsonl", first, {"id": "b", "text": "Close it."}), tmp_path / "out", talk) == (2, 0)
    assert [t for b in talk.engine.batches for _, t in b] == ["Close it."]


def test_the_same_seed_keeps_the_people_and_the_split_is_respected(tmp_path):
    text = "Send it. [other Now?] [aside Yes.]"
    a, b, c = requests(tmp_path / "in.jsonl", {"id": "a", "seed": 7, "text": text}, {"id": "b", "seed": 7, "text": text}, {"id": "c", "split": "train", "seed": 7, "text": text})
    assert (a.voice.id, a.other.id) == (b.voice.id, b.other.id) and a.voice.id != a.other.id
    test = {v.id for v in people.voices("en", "test")}
    assert {a.voice.id, a.other.id} <= test and not {c.voice.id, c.other.id} & test
    someone = people.voices("en", "test")[3].id
    [d] = requests(tmp_path / "in.jsonl", {"id": "d", "voice": someone, "text": text})
    assert d.voice.id == someone


def test_every_mistake_in_a_file_is_reported_before_anything_is_spoken(tmp_path):
    someone = people.voices("en", "train")[0].id
    with pytest.raises(RequestError) as error:
        requests(
            tmp_path / "in.jsonl", {"id": "a", "text": "Open it."}, {"id": "a", "text": "Open it."}, {"id": "b", "voice": someone, "text": "Open it."},
            {"id": "../c", "text": "Open it."}, {"id": "d", "text": "Open the √ menu."}, {"id": "e", "pause": 1, "text": "Open it."},
        )
    message = str(error.value)
    assert [f"line {n}:" in message for n in range(1, 7)] == [False, True, True, True, True, True]


def test_the_examples_use_every_mark_and_are_never_for_training():
    rows = lines(EXAMPLES)
    jobs = read(EXAMPLES)
    assert {r["split"] for r in rows} == {"test"}
    for lang in ("en", "zh"):
        mine = [j.request for j in jobs if j.request.lang == lang]
        assert len(mine) == 24
        assert {w.role for r in mine for w in r.words} == {"request", "repeat", "retracted", "edit", "aside", "other"}
        assert any(r.noise for r in mine) and any(r.distance for r in mine) and any(w.pause for r in mine for w in r.words)
