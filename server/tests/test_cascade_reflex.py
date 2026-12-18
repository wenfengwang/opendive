import json

import pytest

from sd_server.cascade.reflex import RULES, Reflex, normalise
from sd_server.model.commandlang import CommandParser, FrameRef

TABLE = json.loads(RULES.read_text(encoding="utf-8"))

FIRES = {
    "scroll_down": ["Scroll down.", "Please scroll down a bit", "scroll down now", "向下滚动。", "往下滚一下", "请往下滑", "向下翻一点", "帮我往下滚动吧"],
    "scroll_up": ["Scroll up!", "Could you scroll up a little?", "向上滚动", "往上翻", "往上滑一点"],
    "press_enter": ["Press enter.", "Hit return", "press the enter key", "按回车", "回车。", "敲回车键", "按 Enter 键"],
    "press_escape": ["Press escape.", "hit esc", "按 Esc", "按ESC键"],
    "press_tab": ["Press tab.", "按 Tab 键"],
    "copy": ["Copy.", "copy that", "复制", "复制一下"],
    "paste": ["Paste it.", "粘贴", "请粘贴一下"],
    "undo": ["Undo.", "undo that please", "撤销", "撤回一下"],
    "redo": ["Redo.", "重做"],
    "select_all": ["Select all.", "全选"],
    "save": ["Save.", "Save the file.", "保存", "保存文件"],
    "new_tab": ["New tab.", "Open a new tab.", "新建标签页", "打开新标签页"],
    "open_app": ["Open Safari.", "Please open the Notes app.", "launch terminal", "打开 Safari", "打开备忘录", "打开系统设置"],
}

NEVER = [
    "Scroll down to the bottom of the page.", "Scroll down and click Send.", "Don't scroll down.", "I scrolled down already",
    "向下滚动到底部", "不要往下滚", "先往下滚然后点发送",
    "Press enter in the search box.", "Copy the second paragraph.", "copy this file to the desktop", "复制第二段",
    "Undo the last two changes.", "save as pdf", "保存为图片", "Open the Photos folder.", "Open the settings page.",
    "打开图片文件夹", "打开设置然后关掉暗色模式", "Open Spotify.", "打开微信", "Select all the photos.",
    "Click the send button.", "撤销了", "保存了吗", "enter", "", "   ", "嗯", "okay", "please",
    "a bit more", "再多一点", "keep scrolling",
]


@pytest.mark.parametrize("rule,said", [(rule, said) for rule, phrases in FIRES.items() for said in phrases])
def test_each_rule_fires_on_its_phrases(rule, said):
    hit = Reflex(TABLE).match(said)
    assert hit is not None and hit.rule == rule, said


@pytest.mark.parametrize("said", NEVER)
def test_anything_longer_or_different_goes_to_the_model(said):
    assert Reflex(TABLE).match(said) is None


def test_every_rule_of_the_table_is_covered_by_a_test():
    assert {rule["name"] for rule in TABLE["rules"]} == set(FIRES) | {"more"}


def test_rule_lines_are_commands_of_the_command_language():
    reflex = Reflex(TABLE)
    frame = FrameRef(None, 1280, 720)
    seen = {}
    for rule, phrases in FIRES.items():
        hit = reflex.match(phrases[0])
        parser = CommandParser()
        updates = parser.feed("".join(line + "\n" for line in hit.lines), frame)
        assert parser.rejected == []
        seen[rule] = [u["command"] for u in updates if u["op"] == "ready"]
    assert seen["scroll_down"] == [{"type": "computer.scroll", "dy": 400, "dx": 0}]
    assert seen["scroll_up"] == [{"type": "computer.scroll", "dy": -400, "dx": 0}]
    assert seen["press_enter"] == [{"type": "computer.press", "key": "enter"}]
    assert seen["copy"] == [{"type": "computer.hotkey", "keys": ["cmd", "c"]}]
    assert seen["redo"] == [{"type": "computer.hotkey", "keys": ["cmd", "shift", "z"]}]
    assert [c["type"] for c in seen["open_app"]] == ["computer.hotkey", "computer.sleep", "computer.text", "computer.sleep", "computer.press"]
    assert seen["open_app"][2]["text"] == "Safari"


def test_an_app_is_typed_by_its_name_whatever_alias_was_said():
    reflex = Reflex(TABLE)
    assert reflex.match("打开访达").lines[2] == 'type "Finder"'
    assert reflex.match("open chrome").lines[2] == 'type "Google Chrome"'
    assert reflex.match("打开系统设置").lines[2] == 'type "System Settings"'


def test_more_repeats_the_last_fired_scroll_within_the_window():
    now = [100.0]
    reflex = Reflex(TABLE, clock=lambda: now[0])
    assert reflex.match("再多一点") is None
    up = reflex.match("往上滚")
    assert reflex.match("a bit more") is None
    reflex.fired(up)
    now[0] += 10
    more = reflex.match("再多一点")
    assert more.rule == "more" and more.lines == ["scroll -400"]
    reflex.fired(more)
    now[0] += 14
    assert reflex.match("keep scrolling").lines == ["scroll -400"]
    now[0] += 16
    assert reflex.match("keep scrolling") is None


def test_more_does_not_follow_a_rule_that_is_not_a_scroll():
    reflex = Reflex(TABLE, clock=lambda: 0.0)
    reflex.fired(reflex.match("copy"))
    assert reflex.match("a little more") is None


def test_normalise_strips_punctuation_case_and_politeness():
    prefixes, suffixes = TABLE["prefixes"], TABLE["suffixes"]
    assert normalise("  Please, SCROLL down — now!  ", prefixes, suffixes) == "scroll down"
    assert normalise("请帮我往下滚一下吧。", prefixes, suffixes) == "往下滚"
    assert normalise("pleased", prefixes, suffixes) == "pleased"
    assert normalise("please", prefixes, suffixes) == "please"
