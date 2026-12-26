import json

import pytest
from PIL import Image

from public_data import rules
from public_data.steps_said import said, sheets, typed
from public_data.wording import as_written, question, settle, shown, word, write
from public_data.wording_checks import faults

TASK = {"id": "a", "lang": "zh", "system": "Ubuntu", "goal": "Make the title bold in Impress", "typed": []}
STEPS = ["click into the title", "click the bold button"]
ZH, EN = "在 Impress 里把标题加粗。", "Make the title bold in Impress."


def writer(*requests, clears=False):
    """A model that words the request like this, one after the other, and has one opinion about all objections."""
    left, asked = list(requests), []

    def ask(images, text, shape, **more):
        asked.append(text)
        if "why" in shape["properties"]:
            return {"why": "", "verdict": "unfounded" if clears else "right"}
        return {"problem": "none", "request": left.pop(0)}

    ask.asked = asked
    return ask


def reader(*unasked, different=(), clears=(), **found):
    """A model that finds these things done but not asked for, one list for each time it compares. It calls as many objections unfounded as `clears` says."""
    left, changed, opinions = list(unasked), list(different), list(clears)

    def ask(images, text, shape, **more):
        asked = shape["properties"]
        if "why" in asked:
            return {"why": "", "verdict": "unfounded" if opinions and opinions.pop(0) else "right"}
        if "parts" in asked:
            outcomes = [{"what": what, "verdict": "not asked"} for what in (left.pop(0) if left else [])]
            return {"parts": [], "added": [], "outcomes": outcomes, "clear": "yes", "private": [], "natural": "yes"} | found
        if "english" in asked:
            return {"english": EN}
        return {"different": changed.pop(0) if changed else []}

    return ask


def test_a_request_without_objections_is_kept():
    assert settle(TASK, [], STEPS, writer(ZH), reader()) == {"id": "a", "lang": "zh", "text": ZH, "round": 1, "cleared": []}


def test_an_objection_falls_only_if_both_models_call_it_unfounded():
    both = settle(TASK, [], STEPS, writer(ZH, clears=True), reader(["shadow on"], clears=[True]))
    assert (both["round"], both["cleared"]) == (1, [("unsaid", "shadow on")])
    for first, second in ((True, False), (False, True)):
        one = settle(TASK, [], STEPS, writer(ZH, ZH, clears=first), reader(["shadow on"], clears=[second]))
        assert (one["round"], one["cleared"]) == (2, [])


def test_the_writer_gets_what_stands_and_nothing_falls_in_the_last_round():
    model = writer(ZH, ZH)
    left_out = settle(TASK, [], STEPS, model, reader(["shadow on"], ["shadow on"]))
    assert left_out == {"id": "a", "left out": "objections", "objections": [("unsaid", "shadow on")]}
    assert "做了，但请求里听不出来：shadow on" in [text for text in model.asked if "上一次写的是" in text][0]
    strict = settle(TASK, [], STEPS, writer(ZH, ZH, clears=True), reader(["shadow on"], ["font changed"], clears=[False, True]))
    assert strict["objections"] == [("unsaid", "font changed")]


def test_a_mandarin_request_that_fails_only_because_of_its_words_is_said_in_english():
    changed = [["bold -> italic"]] * 2
    said = settle(TASK, [], STEPS, writer(ZH, ZH, EN), reader(different=changed))
    assert (said["lang"], said["text"], said["switched"]) == ("en", EN, True)
    again = settle(TASK, [], STEPS, writer(ZH, ZH, EN, clears=True), reader(different=changed + [["bold -> italic"]], clears=[False, True, True]))
    assert again["left out"] == "objections"


@pytest.mark.parametrize("wrong", [{"clear": "no"}, {"private": ["Ann"]}, {"natural": "no"}])
def test_unclear_goals_private_details_and_odd_sentences_are_left_out_at_once(wrong):
    assert settle(TASK, [], STEPS, writer(ZH), reader(**wrong))["left out"] == "unclear, private or unnatural"


def test_a_request_with_faults_is_worded_again():
    model = writer("把标题加粗，字号 14。", ZH)
    assert word(model, TASK, [], STEPS) == (ZH, None)
    assert "说明里没有这些数字：14" in model.asked[1] and "屏幕上或说明里的这些名字没有照原样说：Impress" in model.asked[1]
    said, problem = word(writer(*["把标题加粗，字号 14。"] * 3), TASK, [], STEPS)
    assert not said and "14" in problem


@pytest.mark.parametrize("goal, wrong, right", [
    ("Make the last two words bold", "把最后两个字加粗。", "把最后两个词加粗。"),
    ("Open the terminal and full screen", "打开终端。", "打开终端并全屏。"),
])
def test_words_that_were_lost_are_found(goal, wrong, right):
    task = TASK | {"goal": goal}
    assert faults(task, wrong) and not faults(task, right)


def test_a_name_may_only_be_missing_if_the_writer_insists():
    said = "把标题加粗。"
    assert word(writer(said, said), TASK, [], STEPS) == (said, None)
    assert word(writer(*[said] * 3), TASK, [], STEPS, close=True) == ("", "refused by the program: 屏幕上或说明里的这些名字没有照原样说：Impress")


def test_the_writer_may_refuse_a_task():
    refuse = lambda *asked, **more: {"problem": "unclear", "request": ""}
    assert settle(TASK, [], STEPS, refuse, reader()) == {"id": "a", "left out": "unclear"}


def test_a_goal_said_as_it_is_only_has_to_ask_for_everything_that_was_done():
    assert as_written(TASK, STEPS, writer(), reader()) == {"id": "a", "lang": "en", "text": TASK["goal"]}
    assert as_written(TASK, STEPS, writer(clears=False), reader(["shadow on"]))["objections"] == [("unsaid", "shadow on")]
    assert "text" in as_written(TASK, STEPS, writer(clears=True), reader(["shadow on"]))
    assert "text" in as_written(TASK, STEPS, writer(clears=False), reader(["shadow on"], clears=[True]))
    assert as_written(TASK, STEPS, writer(), reader(clear="no"))["left out"] == "unclear or private"


def test_the_question_names_the_computer_and_what_was_typed():
    typed = TASK | {"typed": ["Sales", " ", "2024"]}
    assert "电脑：Ubuntu 电脑\n说明：Make the title bold in Impress\n" in question(typed) and '"Sales"；"2024"\n附图' in question(typed)
    assert "Computer: an Ubuntu computer" in question(typed | {"lang": "en"}) and "Typed on the way" not in question(TASK | {"lang": "en"})


def test_screens_are_spread_over_the_steps_that_do_something():
    steps = [{"image": f"{index}.png", "actions": [{"kind": kind}]} for index, kind in enumerate(["scroll", "click", "scroll", "type", "click", "click", "finish"])]
    assert shown(steps) == ["0.png", "1.png", "4.png", "5.png"]
    assert shown(steps[:1]) == ["0.png"]


def recorded(folder, name, goal, kinds):
    """A recorded task with one screen for all steps."""
    (folder / "screens").mkdir(exist_ok=True)
    Image.new("RGB", (1280, 720), "gray").save(folder / "screens" / "one.webp")
    known = {
        "click": {"kind": "click", "at": [0.5, 0.5], "button": "left", "count": 1},
        "type": {"kind": "type", "text": "Sales"},
        "scroll": {"kind": "scroll", "at": [0.5, 0.5], "dx": 0, "dy": 3},
        "drag": {"kind": "drag", "from": [0.4, 0.5], "to": [0.6, 0.5], "button": "left"},
        "clear": {"kind": "keys", "keys": ["ctrl", "u"], "times": 1},
        "finish": {"kind": "finish", "status": "success"},
    }
    return {"id": name, "system": "Ubuntu", "goal": goal, "steps": [{"image": "one.png", "actions": [known[kind]]} for kind in kinds]}


def test_steps_are_said_with_the_places_shown(tmp_path):
    task = recorded(tmp_path, "a", "Open the file", ["click", "type", "scroll", "scroll", "click", "finish"])
    asked = []

    def ask(images, text, shape, **more):
        asked.append((images, text, shape["required"]))
        return {"Step 1": "click the title", "Step 5": "click Save"}

    assert said(ask, tmp_path, task) == ["click the title", 'type "Sales"', "scroll down", "click Save"]
    (images, text, labels), = asked
    assert (len(images), labels) == (2, ["Step 1", "Step 5"]) and "Step 1: click\nStep 2: type \"Sales\"" in text
    assert said(lambda *asked, **more: {}, tmp_path, task) is None
    assert said(ask, tmp_path, recorded(tmp_path, "b", "Click", ["click"] * 71 + ["finish"])) is None


@pytest.mark.parametrize("did, line", [("selected", "drag the title to the right (only selects it, nothing moves)"), ("moved", "drag the title to the right")])
def test_a_drag_that_only_selects_something_says_so(tmp_path, did, line):
    task = recorded(tmp_path, "a", "Make the title bold", ["drag", "click", "finish"])
    asked = []

    def ask(images, text, shape, **more):
        if "did" in shape["properties"]:
            asked.append(len(images))
            return {"after": "", "did": did}
        return {"Step 1": "drag the title to the right", "Step 2": "click the bold button"}

    assert said(ask, tmp_path, task) == [line, "click the bold button"]
    assert asked == [2]


def test_what_was_mistyped_and_deleted_at_once_is_left_out(tmp_path):
    task = recorded(tmp_path, "a", "Rename the file", ["type", "clear", "type", "clear", "type", "finish"])
    task["steps"][0]["actions"][0] = {"kind": "type", "text": "Salse"}
    assert said(None, tmp_path, task) == ['type "Sales"']
    assert typed(task) == ["Sales"]
    kept = recorded(tmp_path, "b", "Rename the file", ["type", "clear", "click", "type", "finish"])
    assert typed(kept) == ["Sales", "Sales"]


def test_close_ups_never_need_more_pictures_than_the_server_takes():
    for count in (1, 6, 42, 43, 70):
        assert len(sheets([Image.new("RGB", (512, 288))] * count)) <= 7


def test_every_task_gets_a_request_or_a_reason_once(tmp_path, monkeypatch):
    goals = {"a": "Make the title bold in Impress", "b": "Make the title bold in Impress", "c": "Pay with the card ending in 4821", "d": "Make the title 14 pt in Impress"}
    monkeypatch.setattr(rules, "kept", lambda source, root: [(recorded(tmp_path, name, goal, ["click", "finish"]), []) for name, goal in goals.items()])
    chosen, out = tmp_path / "chosen.jsonl", tmp_path / "requests.jsonl"
    rows = [{"id": name, "lang": "en" if name == "a" else "zh", "system": "Ubuntu", "goal": goal, "typed": []} for name, goal in goals.items()]
    chosen.write_text("".join(json.dumps(row) + "\n" for row in rows))

    def model(images, text, shape, **more):
        return {"Step 1": "click the bold button"} if "Step 1" in shape["properties"] else writer(ZH)(images, text, shape)

    counts = {"en": 1, "zh": 1, "personal details": 1, "refused by the program": 1}
    assert write(tmp_path, tmp_path, chosen, out, model, reader(), 2) == counts
    asked = {row["id"]: row for row in map(json.loads, out.read_text().splitlines())}
    assert asked == {"a": {"id": "a", "lang": "en", "split": "train", "text": goals["a"]}, "b": {"id": "b", "lang": "zh", "split": "train", "text": ZH}}
    assert write(tmp_path, tmp_path, chosen, out, None, None, 2) == counts
