import io
import json
import random
import struct
import tarfile
import zipfile

import pytest
from PIL import Image

from public_data import boxes, captchas, counts, entered, every_screen, osworld_shown, overlap, recorder, remote, rules, sample, scaled, score, scrolled, tasks
from public_data.actions import Unreadable, joined, key_name, label, read_actions


def step(*actions, image="a.png", after="b.png", still=False):
    return {"image": image, "after": after, "still": still, "actions": list(actions) or None}


def click(x=0.5, y=0.5, **more):
    return {"kind": "click", "at": [x, y], "button": "left", "count": 1, **more}


def keys(*names, times=1):
    return {"kind": "keys", "keys": list(names), "times": times}


def typing(text):
    return {"kind": "type", "text": text}


def scroll(down=3, right=0, at=(0.5, 0.5)):
    return {"kind": "scroll", "at": at and list(at), "dx": right, "dy": down}


def moved(by, votes=900, area=(0.2, 0.1, 0.8, 0.9), changed=1000, **more):
    return {"pieces": 10000, "changed": changed, "voters": 1000, "votes": votes, "by": by, "area": list(area), "changes": [0.1, 0.1, 0.9, 0.9], **more}


def task(name="t", steps=(), **more):
    return {"id": name, "origin": "zenodo10k", "system": "Ubuntu", "goal": "Do it", "apps": [], "size": [1, 1], "store": 0, "steps": list(steps)} | more


def recorded(name="t", steps=(), **more):
    return task(name, steps, origin="annotators", repeat=False, complaint=False, private=False) | more


@pytest.mark.parametrize(("code", "want"), [
    ("pyautogui.click(x=960, y=540)", [click()]),
    ("import pyautogui\npyautogui.moveTo(480, 270)\npyautogui.dragTo(960, 540)", [{"kind": "drag", "from": [0.25, 0.25], "to": [0.5, 0.5], "button": "left"}]),
    ("pyautogui.mouseDown(480, 270)\npyautogui.mouseUp(480, 270)", [click(0.25, 0.25)]),
    ("pyautogui.keyDown('shift')\npyautogui.click(960, 540)\npyautogui.keyUp('shift')", [click(hold=["shift"])]),
    ("pyautogui.scroll(-3)", [{"kind": "scroll", "at": None, "dx": 0, "dy": 3}]),
    ("pyautogui.hotkey('Ctrl', 'C')", [keys("ctrl", "c")]),
    ("pyautogui.write('a')\npyautogui.press('enter', presses=2)", [typing("a"), keys("enter", times=2)]),
    (r"pyautogui.write('\ud83d\ude00')", [typing("\U0001f600")]),
    ("pyautogui.write('')", [{"kind": "wait"}]),
    ("computer.terminate(status='success')", [{"kind": "finish", "status": "success"}]),
])
def test_recorded_code_becomes_plain_actions(code, want):
    assert read_actions(code, (1920, 1080)) == want


@pytest.mark.parametrize("code", ["__import__('os').system('ls')", "pyautogui.click(x=f())", "os.remove('a')", "pyautogui.dragTo(1, 1)", "pyautogui.keyDown('ctrl')"])
def test_code_that_is_not_a_plain_action_is_refused(code):
    with pytest.raises(Unreadable):
        read_actions(code)


def test_enter_right_behind_a_text_belongs_to_it():
    assert joined([typing("a"), keys("enter"), keys("enter", times=2)]) == [typing("a\n\n\n")]
    for apart in ([keys("enter"), typing("a")], [typing("a"), keys("tab")], [typing("a"), click(), keys("enter")]):
        assert joined(apart) == apart


def test_scrolls_in_one_step_are_one_scroll():
    assert joined([scroll(1, 4), scroll(9)]) == [scroll(10)] and joined([scroll(0, 6), scroll(9)]) == [scroll(9, 6)]
    assert joined([scroll(), click(), scroll()]) == [scroll(), click(), scroll()]


def test_key_names_follow_the_system():
    assert [key_name("delete", system) for system in ("Darwin", "Windows")] == ["backspace", "delete"]
    assert [key_name("cmd", system) for system in ("Darwin", "Windows")] == ["cmd", None]
    assert key_name("return", "Ubuntu") == "enter" and key_name("unknown (190)", "Windows") == "." and key_name("grave", "Ubuntu") is None


def test_procua_steps_get_the_screen_before_the_action():
    def action(number, code):
        return {"screenshot": f"screens/0-{number}.png", "action_generation": {"code": code, "action": "say"}}

    record = {
        "goal": "g", "metadata": {"screen_size": "100x100", "osworld_setup": {"source": "zenodo10k", "id": "s", "snapshot": "libreoffice_impress"}},
        "steps": [{"actions": [action(1, "pyautogui.click(50, 50)"), action(2, "pyautogui.press('esc')")]}, {"actions": [action(2, "DONE")]}],
    }
    images = {"0-0.png": [1, "x"], "0-1.png": [1, "y"], "0-2.png": [1, "y"]}
    steps = tasks.procua_task({"folder": "f", "record": record, "images": images}, 3)["steps"]
    assert [(one["image"], one["after"], one["still"]) for one in steps] == [
        ("f/0-0.png", "f/0-1.png", False), ("f/0-1.png", "f/0-2.png", True), ("f/0-2.png", None, False)]


def test_procua_rules():
    def reasons(*steps):
        return rules.procua_steps(task(steps=steps))

    assert reasons(step(click()), step(typing("a")), step(keys("return"))) == [None, None, None]
    assert reasons(step(), step(typing("a"))) == ["unreadable", "typed after an unknown key"]
    assert reasons(step(keys("ctrl", "grave")), step({"kind": "wait"}), step(typing("a")), step(typing("b"))) == [
        "unknown key", "wait", "typed after an unknown key", None]
    assert reasons(step(click(), still=True), step(keys("ctrl", "c"), still=True)) == ["nothing changed on the screen", None]
    assert reasons(step(typing("caf\u00e9")), step(click(hold=["shift"])), step(typing("a"), keys("enter"))) == [
        "text that pyautogui cannot type", "key held during the action", "several actions"]
    assert reasons(step({"kind": "drag", "from": [0, 0], "to": [1, 1]}), step({"kind": "finish", "status": "success"})) == ["drag", "finish"]
    assert rules.procua_task(task(origin="osworld", steps=[step(click())])) == "built from an OSWorld task"
    assert rules.procua_task(task(origin=None)) == "no recorded start" and rules.procua_task(task()) == "no steps"


def test_agentnet_tasks_that_are_left_out():
    fine = [step(click())]
    assert rules.agentnet_task(recorded("a", fine), 0.69, 0.19) is None
    assert "meaning" in rules.agentnet_task(recorded("a", fine), 0.7, 0) and "rare words" in rules.agentnet_task(recorded("a", fine), 0, 0.2)
    assert "period" in rules.agentnet_task(recorded("20241216000000_x", fine, system="Windows"), 0, 0)
    assert rules.agentnet_task(recorded("20241215235959_x", fine, system="Windows"), 0, 0) is None
    assert "note" in rules.agentnet_task(recorded("a", fine, complaint=True), 0, 0)
    assert "edge" in rules.agentnet_task(recorded("a", [step(click(1.0, 0.3)), *fine * 4]), 0, 0)
    assert rules.agentnet_task(recorded("a", [step(click(1.0, 0.3)), *fine * 5]), 0, 0) is None
    assert rules.agentnet_task(recorded("a", fine), 0, 0, {"a"}) == rules.JUDGED and rules.agentnet_task(recorded("a", fine), 0, 0, {"b"}) is None
    assert "factor" in rules.agentnet_task(recorded("a", fine), 0, 0, {"a"}, {"a"})
    assert "turned out" in rules.agentnet_task(recorded("a", fine), 0, 0, faulty={"a"}) and rules.agentnet_task(recorded("b", fine), 0, 0, faulty={"a"}) is None
    assert ["window" in str(rules.agentnet_task(recorded("a", fine), 0, 0, tool=tool)) for tool in (None, "no", "behind", "small", "large")] == [False] * 3 + [True] * 2


def test_judged_tasks_are_not_used_for_training(tmp_path, monkeypatch):
    monkeypatch.setattr(rules, "LISTS", tmp_path)
    monkeypatch.setattr(rules, "load", lambda root: iter([recorded(name, [step(click())]) for name in "abc"]))
    (tmp_path / "agentnet_verdicts.jsonl").write_text('{"n": 1, "task": "a"}\n')
    for name in ("scrolled", "recorder", "entered"):
        (tmp_path / f"{name}.jsonl").touch()
    (tmp_path / "procua_verdicts.jsonl").write_text('{"n": 1, "task": "c"}\n')
    assert rules.judged_ids() == {"a"}
    (tmp_path / "agentnet_left_out.tsv").write_text(f"id\treason\tscore\na\t{rules.JUDGED}\t0\nb\tanother reason\t0\n")
    assert [task["id"] for task, _ in rules.kept("agentnet", tmp_path)] == ["c"]
    assert [task["id"] for task, _ in rules.kept("agentnet", tmp_path, judged=True)] == ["a", "c"]


def test_agentnet_steps_that_are_not_learned():
    windows = recorded(system="Windows", goal="Search for zhang hongwei", steps=[
        step(keys("ctrl", "s")), step(keys("ctrl", "shift", "s")), *[step(keys("ctrl", "v"))] * 60, step(keys("ctrl", "shift", "v"))])
    doubtful = rules.shift_lost([windows, recorded(system="Ubuntu", steps=windows["steps"])])
    assert doubtful == {("Windows", frozenset({"ctrl", "s"}))}

    def reason(*actions):
        return rules.agentnet_step(step(*actions), windows, doubtful, {"quarterly", "report"})

    assert reason(keys("ctrl", "s")) == "shortcut that may lack Shift" and reason(keys("ctrl", "v")) is None and reason(keys("ctrl", "shift", "s")) is None
    assert reason(keys("cmd", "c")) == reason(keys("ctrl", "cv")) == "unknown key"
    assert reason(click(0.5, 0)) == "point on the edge of the screen" and reason({"kind": "wait"}) == "wait" and reason() == "unreadable"
    assert reason(keys("down", times=3)) == reason(click(), click()) == "several actions"
    assert reason(typing("jiqi xuexi1")) == "letters typed into a Chinese input method"
    assert reason(typing("zhang hongwei")) is None and reason(typing("quarterly report")) is None and reason(typing("Jiqi xuexi")) is None


@pytest.mark.parametrize(("text", "windows", "mac"), [
    ("leftleft", "names of keys in the text", "names of keys in the text"),
    ("#include <cstdioright\n", "names of keys in the text", "names of keys in the text"),
    ('width="720right', "names of keys in the text", "names of keys in the text"),
    ("print_screen", "names of keys in the text", "names of keys in the text"),
    ("copyright, turn right", None, None),
    ("PITT", None, "text in the wrong case"),
    ("NBA", None, None),
    ("kOREA", "text in the wrong case", "text in the wrong case"),
    ("V", "a letter that the goal does not have", "a letter that the goal does not have"),
    ("x", None, None),
    ("google.com\n\n", "Enter that may only confirm the letters", "Enter that may only confirm the letters"),
    ("google.com\n", "Enter that may only confirm the letters", "Enter that may only confirm the letters"),
    ("2024\n", None, None),
    ("jiage ", None, None),
    ("ganjue", "letters typed into a Chinese input method", "letters typed into a Chinese input method"),
    ("Ticket1 price", "digit that may have picked a word of the input method", "digit that may have picked a word of the input method"),
    ("xihu1\n", "digit that may have picked a word of the input method", "digit that may have picked a word of the input method"),
    ("turn1, ticket 2, ticket1.png", None, None),
])
def test_texts_that_the_recorder_gets_wrong(text, windows, mac):
    for system, want in (("Windows", windows), ("Darwin", mac), ("Ubuntu", windows if "Chinese" in str(windows) else None)):
        found = recorded(system=system, goal="Buy an NBA ticket and write x behind the price")
        assert rules.agentnet_step(step(typing(text)), found, set(), {"copyright", "right", "turn", "jiage"}) == want
    found = recorded(system="Windows", goal="Open github.com")
    assert "Enter" in rules.agentnet_step(step(typing("github\n"), typing(".com")), found, set(), set())
    assert rules.agentnet_step(step(typing("github"), typing(".com")), found, set(), set()) == rules.SEVERAL


@pytest.mark.parametrize(("action", "found", "windows", "ubuntu"), [
    (scroll(3), None, "scroll by an amount in an unknown unit", None),
    (scroll(3, 9), moved(0.2), "scroll by an amount in an unknown unit", None),
    (scroll(3), moved(0.2), None, None),
    (scroll(3), moved(-0.2), "scroll against its recorded direction", None),
    (scroll(3), moved(0.2, votes=20), None, None),
    (scroll(-10), moved(0.2, votes=20), "scroll in a doubtful direction", None),
    (scroll(-10), moved(-0.2), None, None),
    (scroll(3), moved(0.2, changed=200), "scroll that moved nothing", "scroll that moved nothing"),
])
def test_scrolls_are_compared_with_the_screen(action, found, windows, ubuntu):
    for system, want in (("Windows", windows), ("Darwin", windows), ("Ubuntu", ubuntu)):
        assert rules.agentnet_step(step(action) | {"scrolled": found}, recorded(system=system), set(), set()) == want


def numbered(count):
    steps = [step(click(0.1 * at, 0.5), image=f"{at}.png") for at in range(1, 9)]
    steps += [step({"kind": "drag", "from": [0.1, 0.1], "to": [0.9, 0.9], "button": "left"}), step(scroll()), step(keys("ctrl", "c"))]
    return [task(f"t{number}", steps) for number in range(count)]


def test_text_that_is_wiped_out_at_once_is_not_learned(tmp_path, monkeypatch):
    def found(*actions, system="Ubuntu"):
        return rules.taken_back([step(action) for action in actions], system)

    wrong, wipe, right = typing("cd Destop"), keys("ctrl", "u"), typing("cd Desktop\n")
    assert found(wrong, wipe, right) == found(wrong, {"kind": "wait"}, wipe, wipe, right) == {0}
    assert found(wrong, keys("cmd", "a"), right, system="Darwin") == {0}
    assert found(wrong, wipe, wrong, keys("backspace"), right) == {0, 2}
    assert not found(wrong, wipe, click()) and not found(wrong, click(), wipe, right)
    assert not found(right, wipe, right) and not found(wrong, keys("ctrl", "a"), keys("ctrl", "c"), right)
    monkeypatch.setattr(rules, "LISTS", tmp_path)
    monkeypatch.setattr(rules, "load", lambda root: iter([recorded(steps=[step(action) for action in (click(), wrong, wipe, right)])]))
    (tmp_path / "agentnet_left_out.tsv").write_text("id\treason\tscore\n")
    for name in ("scrolled", "recorder", "entered"):
        (tmp_path / f"{name}.jsonl").touch()
    assert [reasons for _, reasons in rules.kept("agentnet", tmp_path)] == [[None, "text that is wiped out at once", None, None]]


def test_mistakes_that_are_corrected_next_are_not_learned(tmp_path, monkeypatch):
    def found(*actions, goal='Type "Statue of Liberty" into A1, then "10"'):
        return rules.corrected([step(action) for action in actions], goal)

    wrong, part, right = typing("statue  444 Liberty"), {"kind": "drag", "from": [0.1, 0.1], "to": [0.2, 0.1], "button": "left"}, typing("of\n")
    assert found(click(), wrong, part, right) == {1} and found(typing("15"), click(count=2), typing("0")) == {0}
    assert not found(wrong, click(), right) and not found(wrong, right) and not found(wrong, part, keys("backspace"), right)
    assert not found(typing("Statue of"), part, typing("Liberty")) and not found(typing("Total"), part, typing("10"))
    assert not found(wrong, part, right, goal="Type the name of the statue")
    monkeypatch.setattr(rules, "LISTS", tmp_path)
    monkeypatch.setattr(rules, "load", lambda root: iter([recorded(goal="Type of", steps=[step(action) for action in (typing("oz"), part, typing("f"))])]))
    (tmp_path / "agentnet_left_out.tsv").write_text("id\treason\tscore\n")
    for name in ("scrolled", "recorder", "entered"):
        (tmp_path / f"{name}.jsonl").touch()
    assert [reasons for _, reasons in rules.kept("agentnet", tmp_path)] == [["text with a mistake that is corrected next", None, None]]


def test_the_words_that_the_model_copies_say_whether_osworld_is_on_a_screen(tmp_path, monkeypatch):
    answers = {"a0": ("", "no"), "a1": ("xlang-ai/Spider2", "yes"), "b0": ('"evaluator": {', "yes"), "b1": ("OS World - Files", "yes")}
    (tmp_path / "screens").mkdir()
    for number, name in enumerate(answers):
        Image.new("RGB", (1920, 1080), (number, 0, 0)).save(tmp_path / "screens" / f"{name}.webp", lossless=True)
    made = [recorded(name, [step(click(), image=f"{name}{number}.png") for number in range(2)]) for name in "abc"]
    monkeypatch.setattr(every_screen, "load", lambda root: iter(made))
    monkeypatch.setattr(every_screen.open_model, "ask", lambda url, images, *_, **__: [dict(zip(("words", "found"), [*answers.values()][images[0].getpixel((9, 9))[0]]))])
    (tmp_path / "chosen.jsonl").write_text('{"id": "a"}\n{"id": "b"}\n')
    for _ in range(2):
        every_screen.write(tmp_path / "table.jsonl", osworld_shown.look, tmp_path, tmp_path, [tmp_path / "chosen.jsonl"], "", 0, 2)
    found = every_screen.read(tmp_path / "table.jsonl")
    assert found == {"a0": "", "a1": "", "b0": '"evaluator": {', "b1": "OS World - Files"} and len((tmp_path / "table.jsonl").read_text().splitlines()) == 4
    assert [every_screen.clear(task, found) for task in made] == [True, False, False]


@pytest.mark.parametrize(("what", "found", "words"), [("Tick the box", "yes", "Tick the box"), ("", "yes", "a captcha"), ("Sign in", "no", "")])
def test_a_captcha_counts_if_the_model_says_yes(monkeypatch, what, found, words):
    monkeypatch.setattr(every_screen, "ask", lambda *_: {"what": what, "found": found})
    assert captchas.look("a.webp", "", 0) == words


@pytest.mark.parametrize(("goal", "found"), [
    ("Tick \"I'm not a robot\"", True), ("Solve the CAPTCHA", True), ("Verify you are human and go on", True), ("Do the human verification", True),
    ("Open captcha_solver.py", False), ("Verify your email", False), ("Find a robot vacuum", False), ("Read about human rights", False),
])
def test_a_goal_can_name_a_captcha(goal, found):
    assert captchas.named(goal) == found


def test_steps_next_to_the_window_of_the_recorder_are_not_learned(tmp_path, monkeypatch):
    (tmp_path / "screens").mkdir()
    for name in ("a0", "a1", "a2", "a3", "a4", "b0", "b1"):
        Image.new("RGB", (1920, 1080), "red" if name in ("a2", "b1") else "white").save(tmp_path / "screens" / f"{name}.webp")
    both = [recorded(name, [step(click(), image=f"{name}{number}.png") for number in range(count)]) for name, count in (("a", 5), ("b", 2), ("c", 1))]
    for module in (rules, recorder):
        monkeypatch.setattr(module, "load", lambda root: iter(both))
    monkeypatch.setattr(recorder.open_model, "ask", lambda url, images, *_, **__: [{"tool": "large" if images[0].getpixel((9, 9))[1] < 99 else "no"}])
    (tmp_path / "chosen.jsonl").write_text('{"id": "a"}\n')
    recorder.write(tmp_path, tmp_path, [], "", 0, 2)
    assert recorder.read(tmp_path) == {"a4": "no", "b1": "large"}
    recorder.write(tmp_path, tmp_path, [tmp_path / "chosen.jsonl"], "", 0, 2)
    assert len((tmp_path / "recorder.jsonl").read_text().splitlines()) == len(recorder.read(tmp_path)) == 6
    monkeypatch.setattr(rules, "LISTS", tmp_path)
    (tmp_path / "agentnet_left_out.tsv").write_text("id\treason\tscore\nb\t\t\nc\t\t\n")
    for name in ("scrolled", "entered"):
        (tmp_path / f"{name}.jsonl").touch()
    beside = "window of the recorder before or after it"
    assert [reasons for _, reasons in rules.kept("agentnet", tmp_path)] == [[None, beside, beside, None, None]]


def test_an_enter_is_only_learned_if_the_screen_shows_that_it_did_something(tmp_path, monkeypatch):
    assert not any(entered.asked(actions, "Windows") for actions in ([typing("total")], [typing("2024\n")], [typing("total\n"), click()], [click()]))
    assert not entered.asked([typing("total\n")], "Ubuntu") and entered.asked([typing("total\n")], "Darwin")
    (tmp_path / "screens").mkdir()
    for number in range(4):
        Image.new("RGB", (64, 36), (number, 0, 0)).save(tmp_path / "screens" / f"{number}.webp", lossless=True)
    texts = ([typing("first\n")], [typing("second"), keys("enter")], [typing("third")], [typing("fourth\n")], [typing("fifth\n")])
    steps = [step(*actions, image=f"{number}.png") for number, actions in enumerate(texts)]
    for module in (rules, entered):
        monkeypatch.setattr(module, "load", lambda root: iter([recorded("a", steps, system="Windows", goal="Type the first, second, third, fourth and fifth line")]))
    answers = []

    def ask(url, images, text, *_, **__):
        answers.append(text)
        return [{"where": "", "enter": "effect" if [image.getpixel((0, 0))[0] for image in images] == [0, 1] else "none"}]

    monkeypatch.setattr(entered.open_model, "ask", ask)
    for _ in range(2):
        entered.write(tmp_path, tmp_path, "", 0, 2)
    assert entered.read(tmp_path) == {("a", 0): "effect", ("a", 1): "none"} and len(answers) == 2 and '"second"' in "".join(answers)
    monkeypatch.setattr(rules, "LISTS", tmp_path)
    (tmp_path / "agentnet_left_out.tsv").write_text("id\treason\tscore\n")
    for name in ("scrolled", "recorder"):
        (tmp_path / f"{name}.jsonl").touch()
    unsure = "Enter that may only confirm the letters"
    assert [reasons for _, reasons in rules.kept("agentnet", tmp_path)] == [[None, unsure, None, unsure, unsure]]


def test_two_very_large_screens_fit_into_one_question(tmp_path, monkeypatch):
    sizes = []
    monkeypatch.setattr(entered.open_model, "ask", lambda url, images, *_, **__: sizes.extend(image.size for image in images))
    for size in ((3840, 2160), (2880, 1800)):
        Image.new("RGB", size).save(tmp_path / "screen.png")
        assert entered.look("total\n", tmp_path / "screen.png", tmp_path / "screen.png", "", 0) == "unclear"
    (width, height), *others = sizes
    assert width * height <= entered.PIXELS < 1.01 * width * height and abs(width / height - 16 / 9) < 0.01
    assert others == [(width, height), (2880, 1800), (2880, 1800)]


def test_the_same_seed_draws_the_same_sample():
    many = numbered(400)
    drawn, whole = sample.draw(many, 1)
    assert (drawn, whole) == sample.draw(reversed(many), 1) != sample.draw(many, 2)
    assert len({name for name, _, _ in drawn}) == len(drawn) and len(whole) == sample.WHOLE
    assert [why for _, _, why in drawn].count("random") == sample.RANDOM
    left_out = [task("o", numbered(1)[0]["steps"], origin="osworld"), recorded("p", numbered(1)[0]["steps"], private=True)]
    assert sample.draw(left_out, 1) == ([], [])


def test_planted_errors_come_from_the_same_task():
    one = numbered(1)[0]
    moved = sample.plant(one, 0, "planted point", 1)["actions"][0]
    assert abs(moved["at"][0] - 0.1) > 0.05 or abs(moved["at"][1] - 0.5) > 0.05
    assert sample.plant(one, 0, "planted step", 1)["actions"] != one["steps"][0]["actions"]


def test_the_second_sample_takes_kept_shortcuts_from_new_tasks(tmp_path, monkeypatch):
    many = [(recorded(f"t{number}", [step(keys("ctrl", "c")), step(keys("ctrl", "s")), step(click())]), [None, "doubt", None]) for number in range(40)]
    monkeypatch.setattr(rules, "kept", lambda source, root, judged: iter(many))
    (tmp_path / "items.jsonl").write_text('{"task": "t1"}\n')
    (tmp_path / "whole.jsonl").write_text('{"id": "t2"}\n')
    drawn = sample.draw_again(tmp_path, tmp_path, 1)
    assert len(drawn) == sample.PER_TYPE == len({name for name, _, _ in drawn}) and {index for _, index, _ in drawn} == {0}
    assert not {"t1", "t2"} & {name for name, _, _ in drawn}


def element(text, box):
    return {"instruction": text, "bbox": box}


def test_boxes_must_fit_their_text_and_name_one_place():
    screen = [
        element("Save", [0.1, 0.1, 0.2, 0.13]), element("Save as", [0.1, 0.2, 0.2, 0.23]), element("Export everything", [0.3, 0.3, 0.31, 0.4]),
        element("Close", [0.5, 0.5, 0.6, 0.53]), element("Print", [0.1, 0.5, 0.2, 0.53]), element("Print", [0.1, 0.7, 0.2, 0.73]), element("42", [0.8, 0.8, 0.9, 0.83]),
    ]
    assert {text for text, _ in boxes.usable(screen)} == {"Save", "Save as", "Export everything", "Close"}
    assert {text for text, _ in boxes.legible(screen)} == {"Save as", "Close"}
    assert boxes.whole("window_12_sub3.png") == boxes.whole("window_12_sub1.png") == "window_12.png"


def test_word_scores_find_the_closest_task():
    tests = ["Enable the dark mode in Chrome", "Insert a pivot table in the sheet", "Rename the file"]
    found = overlap.by_words(["Please insert a pivot table", "Book a flight"], tests)
    assert found[0][1] == 1 and found[0][0] > 0.4 > found[1][0]


@pytest.mark.parametrize(("text", "want"), [
    ("Open the settings", "English"), ("Chrome", "Latin letters"), ("\u6253\u5f00 Chrome", "Chinese"), ("\u3053\u3053\u3092\u958b\u304f", "Japanese"), ("42", "no letters"),
])
def test_language_is_told_by_the_writing_system(text, want):
    assert counts.language(text) == want


def test_intervals_and_rates():
    assert score.wilson(9, 100) == pytest.approx((0.048, 0.162), abs=0.001) and score.wilson(0, 0) == (0.0, 1.0)
    assert score.rate(["right", "wrong step", "can't tell", "needless"], score.ERRORS).startswith("1/3 = 33.3%")


def test_the_report_leaves_out_what_was_not_drawn():
    rows = [{"why": "shortcut", "kinds": ["shortcut"], "verdict": verdict, "note": "", "not learned": None} for verdict in ("right", "wrong step")]
    assert score.steps(rows)[0].startswith("[verdict] errors, shortcut, with the extra steps: 1/2") and len(score.steps(rows)) == 2


def test_joined_verdicts_say_why_a_step_is_not_learned_but_quote_nothing(tmp_path, monkeypatch):
    one = task("t1", [step(click()), step({"kind": "wait"})], goal="secret goal")
    monkeypatch.setattr(rules, "kept", lambda source, root, judged: iter([(one, [None, "wait"])]))
    item = {"n": 1, "task": "t1", "step": 1, "image": "a.png", "goal": "secret goal", "actions": [{"kind": "wait"}]}
    (tmp_path / "items.jsonl").write_text(json.dumps(item) + "\n" + json.dumps(item | {"n": 2, "task": "gone"}) + "\n")
    (tmp_path / "key.jsonl").write_text('{"n": 1, "why": "random"}\n{"n": 2, "why": "random"}\n')
    (tmp_path / "verdicts.jsonl").write_text('{"n": 1, "verdict": "right", "note": ""}\n{"n": 2, "verdict": "wrong step", "note": ""}\n')
    joined = score.join("procua", tmp_path, tmp_path, tmp_path / "verdicts.jsonl")
    assert [row["not learned"] for row in joined] == ["wait", "task left out"] and "secret" not in json.dumps(joined)


class Memory(remote.RemoteFile):
    def __init__(self, parts):
        self.parts, self.sizes = parts, [len(part) for part in parts]
        self.starts, self.size = [sum(self.sizes[:at]) for at in range(len(parts))], sum(self.sizes)

    def read(self, start, end):
        return b"".join(self.parts)[start:end]


def test_single_images_come_out_of_a_split_zip():
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("images/a.png", b"first" * 50)
        archive.writestr("images/b.png", b"second" * 50)
    data = packed.getvalue()
    second = data.index(b"PK\x03\x04", 1)
    whole = Memory([data])
    index = remote.zip_index(whole)
    assert remote.zip_read(whole, index["images/b.png"]) == b"second" * 50

    entry, end = data.index(b"PK\x01\x02", data.index(b"PK\x01\x02") + 1), data.index(b"PK\x05\x06")
    split = bytearray(data)
    struct.pack_into("<H", split, entry + 34, 1)
    struct.pack_into("<L", split, entry + 42, 0)
    struct.pack_into("<H", split, end + 6, 1)
    struct.pack_into("<L", split, end + 16, data.index(b"PK\x01\x02") - second)
    parts = Memory([bytes(split[:second]), bytes(split[second:])])
    assert remote.zip_read(parts, remote.zip_index(parts)["images/b.png"]) == b"second" * 50

    damaged = data.replace(b"PK\x01\x02", b"PK\x01\x02", 1)
    offset, length, method, crc = index["images/a.png"]
    with pytest.raises(ValueError, match="damaged"):
        remote.zip_read(Memory([damaged]), (offset, length, method, crc ^ 1))


def test_a_dropped_connection_continues_at_the_same_byte(monkeypatch):
    data, calls = bytes(range(200)), []

    class Response(io.BytesIO):
        def readinto(self, buffer):
            if len(calls) == 1 and self.tell() >= 50:
                raise OSError("dropped")
            return super().readinto(memoryview(buffer)[:50])

    def open_range(url, start, end=None):
        calls.append(start)
        return Response(data[start:end]), len(data)

    monkeypatch.setattr(remote, "open_range", open_range)
    monkeypatch.setattr(remote.time, "sleep", lambda seconds: None)
    assert io.BufferedReader(remote.RemoteStream("url")).read() == data and calls == [0, 50]


def test_folders_come_out_of_a_tar_one_by_one():
    packed = io.BytesIO()
    with tarfile.open(fileobj=packed, mode="w") as archive:
        for name in ("p/1/a", "p/1/b", "p/2/a"):
            member = tarfile.TarInfo(name)
            member.size = 1
            archive.addfile(member, io.BytesIO(b"x"))
    packed.seek(0)
    assert [(folder, sorted(files)) for folder, files in remote.tar_folders(packed)] == [("p/1", ["a", "b"]), ("p/2", ["a"])]


def test_files_stay_inside_their_folder(tmp_path):
    with pytest.raises(ValueError):
        remote.save(tmp_path / "out", "../a", b"x")
    assert label(click()) == "click"


def test_points_that_are_off_by_a_factor(tmp_path):
    places = [(0.2, 0.4), (0.6, 0.2), (0.4, 0.6)]
    (tmp_path / "screens").mkdir()
    screen = Image.new("RGB", (1280, 720))
    for number in range(4):
        screen.save(tmp_path / "screens" / f"{number}.webp", lossless=True)
        if number < 3:
            left, top = round(places[number][0] * 1280), round(places[number][1] * 720)
            screen.paste("white", (left, top, left + 30, top + 20))

    def recording(name, factor, clicks=3, **more):
        steps = [step(click(x * factor, y * factor), image=f"{number}.png") for number, (x, y) in enumerate(places[:clicks])]
        return recorded(name, [*steps, step({"kind": "finish", "status": "success"}, image=f"{clicks}.png")], **more)

    assert [scaled.factor(recording("a", factor), tmp_path / "screens") for factor in (1, 1.25, 0.75)] == [None, 0.8, 4 / 3]
    assert scaled.factor(recording("a", 1.25, clicks=1), tmp_path / "screens") is None
    found = [recording("fits", 1, system="Windows"), recording("off", 1.25, system="Windows"), recording("virtual", 1.25), recorded("no picture", [step(image="9.png")], system="Windows")]
    (tmp_path / "tasks").mkdir()
    tasks.write(tmp_path / "tasks" / "all.jsonl.gz", found)
    scaled.write(tmp_path, tmp_path, 1)
    assert (tmp_path / "scaled.jsonl").read_text() == '{"id": "off", "factor": 0.8}\n'


@pytest.fixture
def page(tmp_path):
    """Draws a window with a long page at a given height, on a desktop that stays the same."""
    lines = random.Random(5)
    marks = [(lines.randrange(380), lines.randrange(1500), lines.randrange(10, 60), lines.randrange(4, 12), lines.randrange(200)) for _ in range(1500)]
    (tmp_path / "screens").mkdir()

    def draw(name, height, width=400):
        screen, window = Image.new("RGB", (640, 360), "white"), Image.new("RGB", (width, 300), "white")
        for x, y, wide, high, grey in marks:
            window.paste((grey,) * 3, (x, y - height, x + wide, y - height + high))
            screen.paste((grey,) * 3, (x + 420, y, x + wide + 420, y + high))
        screen.paste(window, (0, 40))
        screen.save(tmp_path / "screens" / f"{name}.webp", lossless=True)

    return draw


def test_the_screen_tells_how_far_a_scroll_went(page, tmp_path):
    for name, height in (("a", 0), ("b", 90), ("c", 60), ("d", 60), ("e", 900)):
        page(name, height)
    steps = [step(scroll(10), image=f"{name}.png") for name in "abcd"] + [step({"kind": "finish", "status": "success"}, image="e.png")]
    steps[1]["actions"] = [scroll(1, 1), scroll(5)]
    (tmp_path / "tasks").mkdir()
    tasks.write(tmp_path / "tasks" / "all.jsonl.gz", [recorded("t", steps, system="Windows"), recorded("no pictures", [step(scroll(), image="x.png")] * 2)])
    scrolled.write(tmp_path, tmp_path, 1)
    found = scrolled.read(tmp_path)
    assert list(found) == [("t", number) for number in range(4)]
    assert [scrolled.moved(row) for row in found.values()] == [True, True, False, True]
    assert [scrolled.distance(row) for row in found.values()] == [90 / 360, pytest.approx(-30 / 360, abs=1e-4), None, None]
    left, top, right, bottom = found["t", 0]["area"]
    assert left < 0.1 and 0.5 < right < 0.75 and top < 0.2 and bottom > 0.85
