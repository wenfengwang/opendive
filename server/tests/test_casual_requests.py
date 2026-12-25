import json
import random
import sys

import pytest

from voices import casual as module
from voices.casual import RATES, casual, main
from voices.request import LANGS, RequestError, parse

TEXTS = {
    "en": (
        "Rename this file to April budget, then close it.", "Open the display settings and make the text a bit bigger.", "Set a timer for twenty-five minutes.",
        "Move the meeting on Thursday to three thirty in the afternoon.", "Click the red button on the left.", "Browse the “Trending Now” section", "Close it.",
    ),
    "zh": (
        "把这份文件的名字改成四月预算，然后关掉。", "打开显示设置，把字调大一点。", "定一个二十五分钟的计时器。", "把第三行到第八行删掉。", "用Chrome打开上次看的那个网页。", "点左边那个红色的按钮。", "停。",
    ),
}
ALWAYS = dict.fromkeys(RATES, 1.0) | {"hesitate": 0.9}
NEVER = dict.fromkeys(RATES, 0.0)


def words(text, lang, *roles):
    return [w.text.lower() for w in parse(text, lang).words if w.role in roles]


@pytest.mark.parametrize("lang", LANGS)
def test_what_was_asked_for_survives_every_mark(lang):
    seen = set()
    for n in range(600):
        text = TEXTS[lang][n % len(TEXTS[lang])]
        marked = casual(text, lang, "train", random.Random(n), rates=ALWAYS)
        said = iter(words(marked, lang, "request"))
        assert all(word in said for word in words(text, lang, "request")), marked
        seen |= {w.role for w in parse(marked, lang).words}
    assert seen == {"request", "repeat", "retracted", "edit", "aside", "other"}


@pytest.mark.parametrize("lang", LANGS)
def test_the_same_chance_gives_the_same_marks_and_none_leaves_the_text_alone(lang):
    text = TEXTS[lang][0]
    assert casual(text, lang, "train", random.Random(1), rates=ALWAYS) == casual(text, lang, "train", random.Random(1), rates=ALWAYS) != text
    assert casual(text, lang, "train", random.Random(1), rates=NEVER) == text


@pytest.mark.parametrize(
    ("lang", "text", "instead", "wrong"),
    [
        ("en", "Rename it to April budget.", {"April budget": ["March budget"]}, {"march budget"}),
        ("en", "Set a timer for twenty-five minutes.", {}, {f"twenty-{n}" for n in "two three four six seven eight nine".split()}),
        ("en", "Scroll from the first row to the third row.", {}, {f"the {n}" for n in "second fourth fifth sixth".split()}),
        ("zh", "把名字改成四月预算。", {"四月预算": ["三月预算"]}, {"三月预算"}),
        ("zh", "定一个二十五分钟的计时器。", {}, {f"二十{n}分钟" for n in "二三四六七八九"}),
    ],
)
def test_a_correction_first_says_something_of_the_same_kind_that_is_not_in_the_request(lang, text, instead, wrong):
    gap = " " if lang == "en" else ""
    marked = [casual(text, lang, "train", random.Random(n), instead, NEVER | {"correct": 1.0}) for n in range(200)]
    assert {gap.join(words(m, lang, "retracted")) for m in marked} == wrong
    assert all(parse(m, lang).intended == parse(text, lang).intended for m in marked)


@pytest.mark.parametrize(("lang", "text"), [("en", "Click it right now."), ("en", "Go to the box next to the photo."), ("en", "Search for Red Hat."), ("zh", "打印显示设置。")])
def test_fixed_phrases_and_names_are_not_corrected(lang, text):
    assert casual(text, lang, "train", random.Random(0), rates=NEVER | {"correct": 1.0}) == text


def test_people_nearby_say_other_things_in_training_than_in_tests():
    rows = [json.loads(line) for line in module.LINES.read_text(encoding="utf-8").splitlines()]
    for lang in LANGS:
        lines = {split: {r[who] for r in rows if (r["lang"], r["split"]) == (lang, split) for who in ("other", "aside")} for split in ("train", "test")}
        assert len(lines["train"]) > 200 and len(lines["test"]) > 40
        heard = {" ".join(w.text for w in t.words) for n in range(300) for t in parse(casual("Open it." if lang == "en" else "打开它。", lang, "test", random.Random(n), rates=NEVER | {"bystander": 1.0}), lang).turns if t.who != "user"}
        known = {" ".join(w.text for w in parse(f"{'x' if lang == 'en' else '好'}[aside {line}]", lang).words[1:]) for line in lines["test"]}
        assert heard <= known


def test_a_file_of_plain_requests_becomes_a_file_to_speak(tmp_path, monkeypatch, capsys):
    plain, marked = tmp_path / "plain.jsonl", tmp_path / "requests.jsonl"
    rows = [{"id": f"{lang}-{n}", "lang": lang, "split": "train", "seed": 3, "text": t} for lang in LANGS for n, t in enumerate(TEXTS[lang])]
    plain.write_text("".join(json.dumps(r | {"instead": {}}) + "\n" for r in rows))
    monkeypatch.setattr(sys, "argv", ["casual", str(plain), str(marked), "--rate", "noise=1", "--rate", "distance=0"])
    main()
    out = [json.loads(line) for line in marked.read_text().splitlines()]
    assert [{k: v for k, v in r.items() if k != "text"} for r in out] == [{k: v for k, v in r.items() if k != "text"} for r in rows]
    assert all(r["text"].startswith("[noise ") for r in out) and "14 requests, 14 with marks" in capsys.readouterr().out


def test_a_text_that_is_marked_or_not_written_as_it_is_said_is_refused():
    for text in ("Open [pause 1] it.", "Open 2 tabs."):
        with pytest.raises(RequestError):
            casual(text, "en", "train", random.Random(0))
