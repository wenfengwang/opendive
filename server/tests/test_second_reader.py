import json

from public_data.second_reader import ALONE, gone, objections, objections_to_meaning, unfounded

TASK = {"goal": "Set the opacity of the first shape to 40% in Impress", "typed": ["40"], "names": ["Impress"], "lang": "zh"}
STEPS = ["click the first shape", "type 40"]


def model(*answers):
    """A model that gives these answers in turn and keeps what it was asked."""
    asked = []

    def ask(images, text, shape, **more):
        asked.append(text)
        return answers[len(asked) - 1]

    ask.asked = asked
    return ask


def found(**more):
    return {"parts": [{"note": "opacity 40%", "request": "40%", "verdict": "same"}], "added": [], "outcomes": [{"what": "opacity 40%", "verdict": "asked"}], "clear": "yes", "private": [], "natural": "yes"} | more


def test_every_kind_of_objection_is_listed_with_what_it_is_about():
    parts = [{"note": "first", "request": "", "verdict": "left out"}, {"note": "opacity", "request": "亮度", "verdict": "different"}]
    outcomes = [{"what": "shadow on", "verdict": "not asked"}, {"what": "file name", "verdict": "open"}]
    ask = model(found(parts=parts, added=["save"], outcomes=outcomes, typed=[{"text": "abc", "verdict": "unknown"}]))
    listed = objections(ask, TASK, "把亮度改成 40%。", STEPS, ["abc"])
    assert listed == [("left out", "first"), ("different", '"opacity" -> "亮度"'), ("added", "save"), ("untold", "abc"), ("unsaid", "shadow on")]
    assert {kind for kind, _ in listed} <= ALONE.keys()
    assert "把亮度改成 40%。" in ask.asked[0] and "click the first shape; type 40" in ask.asked[0] and '"abc"' in ask.asked[0]


def test_an_unclear_goal_private_details_and_broken_sentences_are_not_open_to_discussion():
    for wrong in ({"clear": "no"}, {"private": ["Ann Lee"]}, {"natural": "no"}):
        assert objections(model(found(**wrong)), TASK, "把不透明度改成 40%。", STEPS, []) is None
    assert objections(model({}), TASK, "把不透明度改成 40%。", STEPS, []) is None
    assert objections(model(found()), TASK, "把不透明度改成 40%。", STEPS, []) == []


def test_a_mandarin_request_is_translated_back_without_showing_the_goal():
    ask = model({"english": "Set the brightness of the shape to 40% in Impress."}, {"different": ["opacity became brightness"]}, {"words": [{"word": "opacity", "verdict": "lost"}, {"word": "first", "verdict": "lost"}]})
    assert objections_to_meaning(ask, TASK, "在 Impress 里把形状的亮度改成 40%。", STEPS) == [("different", "opacity became brightness"), ("missing", "opacity"), ("missing", "first")]
    assert TASK["goal"] not in ask.asked[0] and "brightness of the shape" in ask.asked[1]


def test_an_english_request_is_compared_as_it_is():
    ask = model({"different": []})
    english = TASK | {"lang": "en"}
    assert objections_to_meaning(ask, english, "In Impress, set the opacity of the first shape to 40%.", STEPS) == []
    assert len(ask.asked) == 1


def test_no_answer_counts_as_an_objection():
    assert objections_to_meaning(model({}), TASK, "把不透明度改成 40%。", STEPS) == [("missing", TASK["goal"])]
    assert not unfounded(model({}), TASK, "把不透明度改成 40%。", STEPS, ("unsaid", "shadow on"))


def test_a_name_that_the_request_lacks_can_not_be_cleared():
    says = {"why": "It is there.", "verdict": "unfounded"}
    assert not unfounded(model(says), TASK, "把第一个形状的不透明度改成 40%。", STEPS, ("left out", "in Impress"))
    assert unfounded(model(says), TASK, "在 Impress 里把第一个形状的不透明度改成 40%。", STEPS, ("left out", "in Impress"))
    assert unfounded(model(says), TASK, "把第一个形状的不透明度改成 40%。", STEPS, ("unsaid", "Impress was opened"))


def test_words_of_the_goal_with_a_relative_in_the_request_are_not_gone():
    assert gone("Make the shapes bigger and delete all borders", "Make every shape bigger, then delete its border") == ["all"]
    assert gone("Change opacity to the lowest", "Change the brightness") == ["opacity", "lowest"]
