import wave
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from clicks import judge, layouts, reference
from sd_server.native.format import IGNORE, Click, Codec, Hover, Press, Reply, Result, Settings, action_to_json
from sd_server.native.session_file import SAMPLE_RATE, Session, Source, StoredUnit, read
from sd_server.native.train import write_session
from test_native_format import ByteTokenizer

EXAMPLES = Path(__file__).parents[2] / "docs" / "design" / "session-file"
BOX = [100.0, 200.0, 140.0, 230.0]


@pytest.fixture
def codec():
    return Codec(ByteTokenizer(), Settings(max_output=400, max_speech=100))


def look(path):
    return (path.name,), ("tile",)


def click_session(id="one-en", ends=2.4, units=11, kind="plain", language="en", action=Click((120, 215)), box=BOX, screen="screens/a.png", **info):
    """Someone asks for a click. Without a box, nothing is to be done."""
    at = None if ends is None else int(ends)
    stored = [StoredUnit(screen=None if k else screen, result=Result("succeeded") if box and k == at + 1 else None, reply=Reply(action=action) if box and k == at else Reply(),
                         info={"box": box} if box and k == at else {}) for k in range(units)]
    about = {"language": language, "kind": kind, "target": id.split("-")[0], "platform": "web", "request": "Click the red button.", "typed": "Click the red one.", "ends": ends, **info}
    return Session(id=id, split="test", sources=(Source("test", "1", "MIT"),), audio="audio/a.wav", units=tuple(stored), info={k: v for k, v in about.items() if v is not None})


@pytest.fixture
def folder(tmp_path):
    (tmp_path / "audio").mkdir()
    with wave.open(str(tmp_path / "audio" / "a.wav"), "wb") as file:
        file.setparams((1, 2, SAMPLE_RATE, 0, "NONE", ""))
        file.writeframes(np.repeat(np.arange(1, 12), SAMPLE_RATE).astype("<i2").tobytes())
    return tmp_path


def loudness(spans):
    return [np.abs(np.atleast_2d(span.payload)).max(1) * 32768 for span in spans if span.part == "audio"]


@pytest.mark.parametrize("name", ["train.jsonl", "test.jsonl"])
def test_the_live_layout_is_the_training_sequence(codec, name):
    sessions = [*read(EXAMPLES / name)]
    partly_learned = [replace(session, units=tuple(replace(unit, learn=k % 2 == 1) for k, unit in enumerate(session.units))) for session in sessions]
    for session in sessions + partly_learned:
        [(spans, labels)] = layouts.live(session, EXAMPLES, codec, look)
        [(expected, learned)] = write_session(session, EXAMPLES, codec, look)
        assert [(span.part, span.ids) for span in spans] == [(span.part, span.ids) for span in expected]
        assert labels == [*learned]


@pytest.mark.parametrize("name", layouts.LAYOUTS)
def test_an_answer_that_is_not_learned_is_still_shown(codec, folder, name):
    session = click_session()
    shown_only = replace(session, units=tuple(replace(unit, learn=unit.reply.action is None) for unit in session.units))
    [(spans, labels)], [(same, fewer)] = (getattr(layouts, name)(some, folder, codec, look) for some in (session, shown_only))
    assert [span.ids for span in spans] == [span.ids for span in same]
    assert '{"CLICK":[120,215]}' in codec.text([a for a, b in zip(labels, fewer) if a != b])
    assert '"CLICK"' not in codec.text([token for token in fewer if token != IGNORE])


def test_a_typed_request_arrives_when_the_speaker_would_have_finished(codec, folder):
    arrived = [codec.text([i for span in spans for i in span.ids]) for spans, *_ in layouts.turns("typed", click_session(), folder, codec, look)]
    assert [k for k, text in enumerate(arrived) if "Click the red one." in text] == [2]
    sound = np.concatenate([loudness(spans)[0] for spans, *_ in layouts.turns("typed", click_session(), folder, codec, look)])
    assert len(sound) == 11 and (sound > 50).all() and (sound < 300).all()


def test_an_unfinished_request_is_typed_as_far_as_it_was_said(codec, folder):
    session = click_session(kind="unfinished", box=None, request="Click the")
    text = "".join(codec.text([i for span in spans for i in span.ids]) for spans, *_ in layouts.turns("typed", session, folder, codec, look))
    assert "Click the" in text and "red one" not in text


def test_offline_everything_comes_before_one_answer(codec, folder):
    [(spans, reply, _)] = layouts.turns("offline", click_session(), folder, codec, look)
    assert reply.action == Click((120, 215))
    assert loudness(spans)[0] == pytest.approx([1, 2, 3])
    [(spans, reply, _)] = layouts.turns("typed_offline", click_session(), folder, codec, look)
    assert len(loudness(spans)[0]) == 1 and reply.action == Click((120, 215))
    assert "Click the red one." in codec.text([i for span in spans for i in span.ids])


def test_what_the_model_sees_when_it_is_scored_has_no_result(codec, folder):
    def text(results):
        return "".join(codec.text(span.ids) for spans, *_ in layouts.turns("live", click_session(), folder, codec, look, results) for span in spans if span.part != "audio")
    assert "succeeded" in text(True) and "succeeded" not in text(False)


@pytest.mark.parametrize("unit, action, expected", [
    (2, Click((100, 200)), "hit"),
    (9, Click((140, 230)), "hit"),
    (2, Click((99, 215)), "outside"),
    (1, Click((120, 215)), "early"),
    (10, Click((120, 215)), "late"),
    (2, Hover((120, 215)), "hit"),
    (2, Press("enter"), "no point"),
    (None, None, "nothing"),
])
def test_what_counts_as_a_hit(unit, action, expected):
    assert judge.verdict(click_session(), {"unit": unit, "action": action and action_to_json(action)}) == expected


def test_without_a_complete_request_every_action_is_wrong():
    session = click_session(kind="unfinished", box=None)
    assert judge.verdict(session, {"unit": None, "action": None}) == "waited"
    assert judge.verdict(session, {"unit": 5, "action": {"CLICK": [120, 215]}}) == "acted"


def test_the_rule_for_nine_views_against_one():
    assert judge.views_rule(0.12, [(0.15, 0.06), (0.09, 0.07)]) == "clear win"
    assert judge.views_rule(0.12, [(0.18, 0.06), (0.06, 0.07)]) == "small gain"
    assert judge.views_rule(0.05, [(0.05, 0.01), (0.05, 0.01)]) == "small gain"
    assert judge.views_rule(0.049, [(0.05, 0.01), (0.05, 0.01)]) == "no clear benefit"


def test_the_rule_for_nine_views_against_one_with_one_seed_each():
    assert judge.first_seeds_rule(0.18, [(0.20, 0.08), (0.16, 0.08)]) == "clear win"
    assert judge.first_seeds_rule(0.18, [(0.29, 0.08), (0.07, 0.08)]) == "open, run the other seeds"
    assert judge.first_seeds_rule(0.17, [(0.17, 0.08), (0.17, 0.08)]) == "open, run the other seeds"
    assert judge.first_seeds_rule(-0.029, [(-0.03, 0.08), (-0.03, 0.08)]) == "open, run the other seeds"
    assert judge.first_seeds_rule(-0.03, [(-0.03, 0.08), (-0.03, 0.08)]) == "no clear benefit"


@pytest.mark.parametrize("below, step, expected", [
    (0.05, 0.0, "gap closes with more data"),
    (-0.10, 0.0, "gap closes with more data"),
    (0.11, 0.06, "gap closes with more data"),
    (0.13, 0.06, "improving, but slowly"),
    (0.10, 0.04, "levels off below offline"),
    (0.09, 0.04, "not settled"),
])
def test_the_rule_for_nine_views_against_the_reference(below, step, expected):
    assert judge.data_rule(below, step) == expected


def test_targets_on_one_screen_count_as_one_draw():
    values = np.array([1.0, 1.0, 0.0, 0.0])
    alone, together = judge.from_screens(values, np.arange(4)), judge.from_screens(values, np.array([0, 0, 1, 1]))
    assert alone == pytest.approx(0.25 / 4) and together == pytest.approx(0.25 / 2)


def make_test_list(count=40):
    out = []
    for language in ("en", "zh"):
        out += [click_session(f"t{k}-{language}", language=language, screen=f"screens/{k}.png", views=9 if k % 2 else 5, speaker="generated" if k < 10 else "person") for k in range(count)]
        out += [click_session(f"t{k}-{language}-paused", language=language, kind="paused", screen=f"screens/{k}.png") for k in range(4)]
        out += [click_session(f"t{k}-{language}-unfinished", language=language, kind="unfinished", box=None, screen=f"screens/{k}.png") for k in range(4, 8)]
    return judge.Test(out)


def answers(test, share, shift=0):
    """The first part of the targets is hit, in both languages alike."""
    out = {}
    for id, session in test.sessions.items():
        k = (int(session.info["target"][1:]) + shift) % 40
        hit = session.info["kind"] != "unfinished" and k < 40 * share
        out[id] = {"unit": 2 if hit else None, "action": {"CLICK": [120, 215]} if hit else None}
    return out


def test_a_report_follows_the_published_rules():
    test = make_test_list()
    runs = {f"one-24000-s{s}": answers(test, 0.40, s) for s in range(3)}
    runs |= {f"nine-24000-s{s}": answers(test, 0.90, s) for s in range(3)}
    runs |= {f"nine-6000-s{s}": answers(test, 0.70, s) for s in range(3)}
    runs["reference"] = answers(test, 1.0)
    found = judge.report(test, runs)
    assert found["setups"]["nine-24000"]["score"] == pytest.approx(0.90) and found["setups"]["nine-24000"]["seeds"] == 3
    assert found["gaps"]["nine-24000, one-24000"]["higher"] == pytest.approx(0.50)
    assert found["gaps"]["nine-24000, reference"]["higher"] == pytest.approx(-0.10)
    assert found["views"] == "clear win" and found["data"] == "gap closes with more data"
    mean, half = found["runs"]["nine-6000-s0"]["score"]
    assert mean == pytest.approx(0.70) and half == pytest.approx(1.96 * (0.7 * 0.3 / 40) ** 0.5)
    counts = found["runs"]["nine-6000-s0"]["counts"]["en"]
    assert counts["plain"] == {"hit": 28, "nothing": 12} and counts["unfinished"] == {"waited": 4}
    assert counts["plain, the targets with a pause"] == {"hit": 4} and sum(counts["plain, small screens"].values()) == 20
    assert counts["plain, speaker: generated"] == {"hit": 10} and counts["plain, speaker: person"] == {"hit": 18, "nothing": 12}
    assert "nine-24000, one-24000: +50.0" in judge.show(found)


def test_one_seed_each_uses_the_assumed_spread_and_stricter_limits():
    test = make_test_list()
    found = judge.report(test, {"one-24000-s0": answers(test, 0.40), "nine-24000-s0": answers(test, 0.55)})
    assert found["spread between seeds"] == {"points": pytest.approx(2.5), "assumed": True} and found["views"] == "open, run the other seeds"
    assert found["gaps"]["nine-24000, one-24000"]["half"] > 1.96 * 0.025 * 2**0.5
    found = judge.report(test, {f"{views}-24000-s{s}": answers(test, share) for views, share in (("one", 0.4), ("nine", 0.55)) for s in range(2)})
    assert not found["spread between seeds"]["assumed"] and found["views"] == "clear win"


def test_seeds_that_disagree_widen_the_interval():
    test = make_test_list()
    steady = {f"{views}-24000-s{s}": answers(test, share) for views, share in (("one", 0.4), ("nine", 0.6)) for s in range(3)}
    shaky = {**steady, "nine-24000-s1": answers(test, 0.8), "nine-24000-s2": answers(test, 0.4)}
    width = [judge.report(test, runs)["gaps"]["nine-24000, one-24000"]["half"] for runs in (steady, shaky)]
    assert width[1] > width[0] > 0


@pytest.mark.parametrize("text, expected", [
    ('{"CLICK":[564,903]}', (564, 903)),
    ("<point>564 903</point>", (564, 903)),
    ("<box>100 200 140 230</box>", (120, 215)),
    ("<box>[100, 200, 140, 230]</box>", (120, 215)),
    ("<think>\nMaybe [1, 2]?\n</think>\n\n[30, 40]", (30, 40)),
    ("<think>\nMaybe [1, 2]? But then", None),
    ("I would click the red button.", None),
    ("[1200, 40]", None),
    ("[1, 2, 3]", None),
])
def test_reading_the_place_from_an_answer(text, expected):
    assert reference.place(text) == expected


def test_the_question_has_the_written_request_or_points_to_the_recording():
    assert '"Click the red one."' in reference.question(click_session(), "point", spoken=False)
    assert "red one" not in reference.question(click_session(), "point", spoken=True)
