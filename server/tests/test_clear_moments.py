import json
from dataclasses import replace

import numpy as np
import pytest
from PIL import Image

from sd_server.native.format import Click, Press, Reply, Result, Status
from sd_server.native.session_file import SAMPLE_RATE, Session, Source, StoredUnit

from clear_moments import mandarin, marks
from clear_moments.early import MARKER, early
from clear_moments.later import later, wait

DONE, FINISH = Result("succeeded"), Reply(action=Status("finish"))


def click(n):
    return Reply(action=Click((n, n)))


def said(*ends):
    return [{"t": round(end - 0.3, 3), "end": end, "text": f"w{n}"} for n, end in enumerate(ends)]


def session(units, words, **info):
    return Session("one", "train", (Source("a", "1", "MIT"),), "audio/one.wav", tuple(units), {"words": words, **info})


def moved(session, *found, folder=None):
    new, sound = early(session, np.zeros(len(session.units) * SAMPLE_RATE, "<i2"), [{"n": n, **mark} for n, mark in found], folder)
    assert len(sound) == len(new.units) * SAMPLE_RATE
    assert (MARKER in new.sources) == bool(found)
    return new.units


def acts(units):
    return {k: unit.reply.action.point[0] if isinstance(unit.reply.action, Click) else "finish" for k, unit in enumerate(units) if unit.reply.action}


TASK = [
    StoredUnit(screen="0.png"), *[StoredUnit()] * 5, StoredUnit(reply=click(1)), StoredUnit(result=DONE), StoredUnit(screen="1.png", reply=click(2)),
    StoredUnit(screen="2.png", result=DONE, reply=click(3)), StoredUnit(screen="3.png", result=DONE, reply=FINISH), StoredUnit(screen="4.png"),
]
WORDS = said(1.4, 2.95, 4.2, 5.1, 6.3)


def test_actions_go_out_when_their_words_have_been_said():
    units = moved(session(TASK, WORDS), (0, {"word": 0}), (1, {"word": 1}), (2, {"word": 3}))
    assert acts(units) == {1: 1, 3: 2, 5: 3, 6: "finish"}
    assert [(k, unit.result, unit.screen) for k, unit in enumerate(units) if unit.result or unit.screen] == [
        (0, None, "0.png"), (2, DONE, None), (3, None, "1.png"), (4, DONE, "2.png"), (6, DONE, "3.png"), (7, None, "4.png")]
    assert [unit.info for unit in units if unit.reply.action] == [{"clear": 0}, {"clear": 1}, {"clear": 3}, {}]


def test_a_word_that_ends_with_its_second_counts_for_the_next_one():
    assert acts(moved(session(TASK, WORDS), (0, {"word": 1}), (1, {"word": 1}), (2, {"word": 1})))[3] == 1


def test_a_pause_counts_once_it_has_lasted_a_second():
    assert acts(moved(session(TASK, WORDS), (0, {"word": 0, "pause": True}), (1, {"word": 0}), (2, {"word": 0})))[2] == 1


def test_steps_that_wait_and_the_end_of_the_task_never_come_before_the_user_has_finished():
    units = moved(session(TASK, WORDS), (0, {"word": 0}), (1, {"word": 4, "hold": True}), (2, {"word": 0}))
    assert acts(units) == {1: 1, 6: 2, 7: 3, 8: "finish"}
    quick = [*TASK[:7], StoredUnit(screen="1.png", result=DONE, reply=FINISH)]
    assert acts(moved(session(quick, WORDS), (0, {"word": 0}))) == {1: 1, 6: "finish"}


def test_an_action_without_a_mark_goes_with_the_next_one():
    assert acts(moved(session(TASK, WORDS), (1, {"word": 2}), (2, {"word": 2}))) == {4: 1, 6: 2, 7: 3, 8: "finish"}


def test_nothing_changes_without_marks():
    assert moved(session(TASK, WORDS)) == tuple(TASK)


def test_the_first_action_waits_for_a_screen_that_changed_by_itself():
    units = [*TASK[:4], StoredUnit(screen="note.png"), *TASK[5:]]
    assert acts(moved(session(units, WORDS), (0, {"word": 0}), (1, {"word": 0}), (2, {"word": 0}))) == {4: 1, 6: 2, 7: 3, 8: "finish"}


@pytest.mark.parametrize("between, first, after, begins", [
    ([StoredUnit(screen="note.png")], {}, {}, 1),
    ([StoredUnit(screen="cover.png")], {}, {}, 4),
    ([StoredUnit(screen="name.png")], {}, {}, 4),
    ([StoredUnit(screen="cover.png"), StoredUnit(screen="note.png")], {}, {}, 1),
    ([StoredUnit(screen="note.png")], {"screen": "cover.png"}, {}, 6),
    ([StoredUnit(screen="note.png", result=DONE)], {}, {}, 4),
    ([StoredUnit(screen="note.png")], {}, {"screen": None}, 4),
    ([StoredUnit(screen="note.png")], {"reply": Reply(action=Press("enter"))}, {}, 4),
])
def test_with_the_screens_it_only_waits_for_a_change_where_it_goes(between, first, after, begins, tmp_path):
    for name, spot in ("0.png", None), ("note.png", (150, 20)), ("cover.png", (1, 1)), ("name.png", (10, 1)):
        picture = Image.new("RGB", (200, 200), "gray")
        if spot:
            picture.putpixel(spot, (255, 255, 255))
        picture.save(tmp_path / name)
    units = [*TASK[:4], *between, *TASK[4 + len(between) : 6], replace(TASK[6], **first), TASK[7], replace(TASK[8], **after), *TASK[9:]]
    new = moved(session(units, WORDS), (0, {"word": 0}), (1, {"word": 0}), (2, {"word": 0}), folder=tmp_path)
    assert next(k for k, unit in enumerate(new) if unit.reply.action) == begins
    assert [unit.screen for unit in new[1:begins] if unit.screen] == [unit.screen for unit in units[1:begins] if unit.screen]


def test_every_request_moves_only_its_own_actions():
    second = [StoredUnit(), StoredUnit(), StoredUnit(), StoredUnit(reply=click(4)), StoredUnit(screen="5.png", result=DONE, reply=FINISH)]
    words = [*WORDS, *said(12.9, 15.2)]
    requests = [{"starts": 1.1, "ends": 6.3}, {"starts": 12.6, "ends": 15.2}]
    units = moved(session([*TASK, *second], words, requests=requests), (0, {"word": 0}), (1, {"word": 0}), (2, {"word": 0}), (4, {"word": 5}))
    assert acts(units) == {1: 1, 3: 2, 4: 3, 6: "finish", 13: 4, 15: "finish"}
    assert len(units) == 16


def test_words_pauses_and_the_end_are_numbered():
    words = [{"t": 0.0, "end": 0.4, "text": "Open"}, {"t": 1.5, "end": 1.9, "text": "it"}]
    assert marks.numbered(words) == [("Open", {"word": 0}), ("(pause)", {"word": 0, "pause": True}), ("it", {"word": 1}), ("(end)", {"word": 1, "hold": True})]


def test_answers_are_read():
    text = "a: Clear at field.\nStep b: Clear at the last word.\n\nMarks:\na: start 3\nb: start (end)\nc: never"
    assert [tuple(mark.values()) for mark in marks.read(text, 3, 9)] == [(3, "start 3", "Clear at field."), (9, "start 9", "Clear at the last word."), (None, "never", "")]


def test_a_step_can_be_marked_with_a_later_one():
    text = "Marks:\na: with b\nb: with d\nc: with a\nd: start 7\ne: never\nf: with e"
    assert [mark["number"] for mark in marks.read(text, 6, 9)] == [7, 7, None, 7, None, None]


class Answers(marks.Server):
    def __init__(self, *answers):
        super().__init__("")
        self.answers, self.asked = list(answers), []

    def pieces(self, text):
        return []

    def ask(self, text, tokens, seed, reason=0, **more):
        self.asked.append(text)
        return self.answers.pop(0)


def request(text, *steps, language="en"):
    return {"id": "one", "language": language, "words": [{"t": n, "end": n + 0.8, "text": word} for n, word in enumerate(text.split())], "screen": "Mail is open.", "steps": [{"text": step} for step in steps]}


def test_steps_that_cannot_be_undone_wait_for_the_end():
    server = Answers('{"steps": ["b"]}', "Marks:\na: start 4\nb: start 6", '{"steps": ["a", "b"]}')
    found = server.mark(request("Write to Dana Lee and send", "open an email to Dana Lee", "send it"), "The rules.")["steps"]
    assert [(step["undo"], step["word"], step.get("hold")) for step in found] == [(True, 3, None), (False, 5, True)]
    assert "b: send it (cannot be undone)" in server.asked[1]


def test_deleting_and_sending_wait_even_if_the_model_misses_them():
    steps = ["click the trash icon to delete the mail", "点击“发送”按钮", "click the Undo link to cancel the send", "click Send to Back"]
    server = Answers('{"steps": []}', "Marks:\na: start 1\nb: start 1\nc: start 1\nd: start 1", '{"steps": ["a", "b", "c", "d"]}')
    assert [step["undo"] for step in server.mark(request("Delete it and more", *steps), "The rules.")["steps"]] == [False, False, True, True]


def test_choosing_a_setting_can_be_undone():
    steps = ["click the button Delete", "select the \"Block\" radio button to not allow sites to send notifications", "click the dropdown to delete files after a month"]
    server = Answers('{"steps": []}', "Marks:\na: start 1\nb: start 1\nc: start 1", '{"steps": ["a", "b", "c"]}')
    assert [step["undo"] for step in server.mark(request("Delete it and more", *steps), "The rules.")["steps"]] == [False, True, True]


@pytest.mark.parametrize("step, waits", [
    ("choose Data > Sort Descending in the menus", True), ("click OK to protect the sheet", True), ("click the button Apply to All", True), ("press ctrl+v", True),
    ("drag the file “Plan” to the folder “Trips”", True), ("click the button Change Permissions", True), ("click the option Move to... in the menu", False),
    ("open the window Sort", False), ("click the tab “Cut costs”", False), ("click the dropdown to delete files after a month", False),
])
def test_in_real_programs_whatever_is_hard_to_undo_waits_for_the_end(step, waits):
    asked = request("Do it now please", step)
    held = [marks.marked([{"text": step, "undo": True}], asked | {"listed": listed}, [{"number": 1}], [True], False)[0].get("hold", False) for listed in (False, True)]
    assert held == [waits, False]


def test_nothing_after_a_condition_is_clear_before_the_end():
    server = Answers('{"steps": []}', "Marks:\na: start 2\nb: start 9\nc: never", '{"steps": ["a", "b"]}')
    found = server.mark(request("Open Mail and if Dana wrote star her mail", "open Mail", "star the mail", "say which"), "The rules.")["steps"]
    assert [step.get("hold") for step in found] == [None, True, True]


def paused(text, *steps, language="en"):
    """A request in which "|" is a short pause."""
    parts = [part.split() for part in text.split("|")]
    begins = [sum(map(len, parts[:n])) for n in range(1, len(parts))]
    asked = request(" ".join(word for part in parts for word in part), *steps, language=language)
    for n in begins:
        asked["words"][n]["t"] += 0.3
    return asked


def needing(words, early=True):
    return json.dumps({"needs": "a place", "in the first part": "", "in the second part": words, "too early": early})


def test_a_step_waits_for_what_it_needs_from_after_a_pause():
    marked = ['{"steps": []}', "Marks:\na: start 2\nb: start 5\nc: start 5", '{"steps": ["a", "b", "c"]}']
    asked = paused("In notes add a line | below the shopping list please", "open the notes", "click under the groceries", "write a new line") | {"listed": True}
    server = Answers(*marked, *[needing("")] * 2, needing("the shopping list"), needing(""), needing("Below the shopping list."), *[needing("", False)] * 4)
    found = server.mark(asked, "The rules.")["steps"]
    assert [(asked["words"][step["word"]]["text"], step.get("needs")) for step in found] == [("notes", None), ("list", 8), ("list", None)]
    assert 'First part: "In notes add a line"\nSecond part: "below the shopping list please"' in server.asked[5]
    assert "Before that, it did: open the notes\n" in server.asked[5] and not server.answers


def test_a_step_does_not_wait_if_only_one_answer_says_so_or_if_it_is_not_too_early():
    marked = ['{"steps": []}', "Marks:\na: start 2", '{"steps": ["a"]}']
    for more in ([needing("in June"), *[needing("")] * 4], [needing("in June", False)] * 5):
        server = Answers(*marked, *more)
        found = server.mark(paused("Open notes | the ones in June", "open the notes") | {"listed": True}, "The rules.")["steps"]
        assert found[0]["word"] == 1 and "needs" not in found[0] and not server.answers


def test_nothing_is_asked_about_steps_without_a_later_pause_or_that_wait_for_the_end():
    server = Answers('{"steps": ["b"]}', "Marks:\na: start 6\nb: start 6", '{"steps": ["a", "b"]}')
    found = server.mark(paused("Please | open Mail and send it", "open Mail", "send it"), "The rules.")["steps"]
    assert [step["word"] for step in found] == [5, 5] and not server.answers


def test_what_was_copied_from_the_request_is_found_in_it():
    words = request("把 它 放 在 第 一 页 上 面", language="zh")["words"]
    assert marks.spot("第一页。", words, 2) == 6 and marks.spot("第二页", words, 2) == 8
    words = request("On the on the Costs tab, please")["words"]
    assert marks.spot("On the Costs tab", words, 1) == 5


def test_everything_after_a_step_that_waits_waits_with_it():
    places = [{"word": 1}, {"word": 2, "pause": True}, {"word": 3}, {"word": 6}, {"word": 9, "hold": True}]
    assert wait(places, [None, 4, None, None, None]) == [{"word": 1}, {"word": 4}, {"word": 4}, {"word": 6}, {"word": 9, "hold": True}]
    assert wait(places, [None] * 5) == places


def test_a_request_without_a_readable_answer_is_asked_again():
    asked = request("Open Mail", "open Mail") | {"steps": [{"text": "open Mail", "undo": True}]}
    server = Answers("It is clear at once.", "a: Mail is the only one.\n\nMarks:\na: start 2", "", '{"steps": ["a"]}')
    assert server.mark(asked, "The rules.")["steps"] == [
        {"text": "open Mail", "undo": True, "word": 1, "mentioned": True, "marked": "start 2", "why": "Mail is the only one."}]
    assert server.asked[0] == server.asked[1] and server.asked[2] == server.asked[3]
    assert Answers(*["No."] * marks.TRIES).mark(asked, "The rules.") == {"id": "one", "error": "no readable answer"}


def test_the_model_does_not_see_what_the_program_adds():
    assert "A verb alone makes nothing clear" in marks.RULES["en"].read_text(encoding="utf-8").partition(marks.ADDED)[2]


def when(text, *steps, listed=True):
    """The word at which each step goes out. A step is given with the word it was marked at, and without `?` if the user mentions it."""
    words = request(text)["words"]
    marked = [{"text": step.strip("?"), "mentioned": "?" not in step} | ({} if at is None else {"word": at}) for step, at in steps]
    return ["end" if step.get("hold") else words[step["word"]]["text"] for step in later(marked, words, "en", listed, [])]


def test_a_verb_alone_makes_nothing_clear():
    assert when("Insert all the symbol shapes from the sidebar", ("drag the cloud to the slide", 0)) == ["shapes"]
    assert when("Turn off um location services for Mail", ("click the switch", 1)) == ["services"]
    assert when("Set it to dark then apply and close it", ("click Apply", 5), ("click Close", 7)) == ["apply", "it"]
    assert when("Then in View uncheck the grid", ("open the View menu", 2)) == ["View"]
    assert when("Click Save and go on", ("click Save", 1)) == ["Save"]
    assert when("After muting the open page turn on audio sharing and go", ("right-click the tab", 2), ("click the box", 8)) == ["page", "sharing"]
    assert when("Open the page named draw and close it", ("click the page draw", 4)) == ["draw"]


def test_a_step_that_decides_where_something_goes_waits_for_the_place():
    steps = [("open Shop?", 3), ("open the page of the green lamp", 3), ("click Add to cart", 3)]
    assert when("Add the green lamp with a stand to my cart please", *steps) == ["lamp", "lamp", "cart"]
    assert when("Add the green lamp with a stand", *steps) == ["lamp", "lamp", "end"]
    assert when("Copy the plan to downloads", ("click Copy to... in the context menu", 2)) == ["to"]


def test_a_switch_waits_for_on_or_off():
    assert when("Set do not disturb on please", ("click the switch for Do Not Disturb", 3)) == ["on"]
    assert when("Turn on do not disturb please", ("click the switch for Do Not Disturb", 4)) == ["disturb"]


def test_a_command_that_adds_something_waits_until_it_is_clear_what_for():
    command = "choose Insert > Comment in the menus"
    assert when("Add a comment to the second row and save", (command, 2)) == ["row"]
    assert when("Add a comment and save", (command, 2)) == ["end"]
    assert when("Select the second row and add a comment to say why", ("select row 2", 3), (command, 7)) == ["row", "comment"]


def test_a_step_waits_for_the_names_in_it():
    text = "Open the bookings tab and copy the total to updated figures"
    assert when(text, ("go to the tab “Bookings”", 3), ("go to the file “Updated figures”", 6)) == ["tab", "figures"]
    assert when("Go to slide four about costs and center the title", ("click on slide 4, “Costs”", 2)) == ["four"]
    assert when("Center the paragraph I mean paragraph two and save", ("click into paragraph 2", 2)) == ["two"]


def test_a_text_to_type_waits_for_its_last_word():
    steps = [('type "sed \'s/[0-9]/NUM/g\' log.txt"', 5), ("press Enter?", 5)]
    assert when("Replace all numbers in the log.txt with NUM and show it", *steps) == ["NUM", "end"]
    assert when("Search for Rome and copy it", ('type "Rome"', 2)) == ["Rome"]
    assert when("Add the word draft to the footer and save", ('type "Draft" into the footer', 3), listed=False) == ["footer"]


def test_a_formula_waits_until_it_is_clear_what_it_computes():
    text, step = "Put a formula in this cell to count the entries under Trail Name and save", ('type "=COUNTA(A2:A7)" into the cell', 5)
    assert [when(text, step, listed=listed) for listed in (True, False)] == [["entries"], ["Name"]]
    assert when("Put a formula here for the average and the total", ('type "=SUM(C2:C9)" into the cell', 3)) == ["total"]
    assert heard("在这里输入个公式算出平均值", ('type "=AVERAGE(B2:B9)" into the cell', "在这里输入个公式")) == ["在这里输入个公式算出平均"]


def test_a_step_waits_for_the_rest_of_its_name():
    assert when("Go to recent projects and open one", ("click Recent projects", 2)) == ["projects"]
    assert when("Create a folder on the desktop then close it", ("click an empty part of the desktop", 2)) == ["desktop"]
    assert when("Make sure it does not rotate with it", ("uncheck Rotate with shape", 4)) == ["rotate"]
    assert when("Set the volume to 30 percent and play it", ("set the volume to 30 percent", 2)) == ["percent"]
    assert when("Delete the mail from Dana about the rent", ("tick the mail about rent from Dana", 4)) == ["Dana"]
    assert when("Open the green lamp add it to the lamp list", ("open the page of the lamp list", 3)) == ["lamp"]


def test_a_step_waits_for_the_end_of_its_phrase_if_nobody_knows_what_else_is_on_the_screen():
    text = "Change the label angle of the Y axis to left diagonal and insert a row above the first one"
    steps = [("click the Label Angle dropdown", 3), ("right-click cell A1", 14)]
    assert [when(text, *steps, listed=listed) for listed in (True, False)] == [["angle", "first"], ["axis", "one"]]
    assert when("Save it then delete the row with a comment", ("click Save", 2), ("right-click the row", 5), listed=False) == ["then", "comment"]
    assert when("Open the plan from May and print it", ("open the file “Plan”", 2), listed=False) == ["May"]
    text = "In the costs tab in the first row make it bold"
    assert when(text, ("go to the tab “Costs”", 3), ("click the cell under the heading", 3), listed=False) == ["tab", "row"]


def test_a_step_waits_for_its_day_and_time():
    slot = "click the slot on 2027-08-27 at 19:00 for a new event"
    assert when("Put dinner with Dana on Friday the twenty seventh at seven PM", (slot, 1)) == ["PM"]
    assert when("Put dinner with Dana in my calendar", (slot, 6)) == ["calendar"]


def test_a_time_waits_for_morning_or_evening():
    text = "Add a break from ten to ten thirty PM"
    assert when(text, ("open the start time?", 4), ("choose the time 22:00", 4), ("choose the time 22:30", 7)) == ["ten", "PM", "PM"]
    assert when("Add a break from ten to eleven", ("choose the time 10:00", 4)) == ["ten"]


def test_a_step_that_is_not_mentioned_goes_with_the_next_one_that_is():
    steps = [("open Mail?", 1), ("tick the mail from Dana", 5), ("open the menu?", None), ("choose the label work", 7), ("press Enter?", 7)]
    assert when("Mark the mail from uh Dana as work", *steps) == ["mail", "Dana", "work", "work", "end"]
    assert when("Rename the file and the folder", ("open the menu?", 5), ("rename the file", 2)) == ["folder", "folder"]


def test_a_step_that_is_not_mentioned_goes_out_early_once_something_it_is_for_was_named():
    text = "Put lunch on Monday and then ask in our chat if Dana can come"
    assert when(text, ("click Save for lunch", 3), ("open Chat?", 4), ("open the chat with Dana", 11)) == ["Monday", "chat", "Dana"]
    assert when("Search for Rome and copy it", ('type "Rome"?', 0), ("press Enter?", 2), ("copy the first result", 5)) == ["Rome", "it", "it"]


def heard(text, *steps, listed=True, pieces=()):
    """What the user has said, of a Mandarin request, when each step goes out. A step is given with what they had said where it was marked."""
    words = [{"t": n, "end": n + 0.4, "text": word} for n, word in enumerate(text)]
    marked = [{"text": step.strip("?"), "mentioned": "?" not in step} | ({} if until is None else {"word": len(until) - 1}) for step, until in steps]
    found = later(marked, words, "zh", listed, [*pieces])
    return ["end" if step.get("hold") else text[: step["word"] + 1] for step in found]


def test_in_mandarin_nothing_is_clear_before_the_verb():
    assert heard("把购物车里的咖啡删掉", ("open the cart", "把购物车"), ("tick the coffee", "把购物车里的咖啡")) == ["把购物车里", "把购物车里的咖啡删掉"]
    assert heard("把统计表更新一下", ("open the sheet", "把统计表")) == ["把统计表更新一下"]
    assert heard("二月十号下午加个日程", ("choose the date 2026-02-10", "二月十号")) == ["二月十号下午加个"]
    assert heard("新书预订记录里的状态改成待发货", ("open the sheet 新书预订记录", "新书预订")) == ["新书预订记录里"]
    assert heard("在日历里加个晨跑", ("open Calendar", "在日历里")) == ["在日历里"]
    assert heard("把第三张幻灯片删掉", ("click on slide 3", "把第三张幻灯片"), ("click Delete Slide", "把第三张幻灯片")) == ["把第三张幻灯片", "把第三张幻灯片删掉"]


def test_in_mandarin_every_part_of_a_request_needs_its_own_verb():
    assert heard("音量调到三十购物车里的咖啡删掉", ("tick the coffee", "音量调到三十购物车里的咖啡")) == ["音量调到三十购物车里的咖啡删掉"]
    assert heard("把信归档咖啡删掉", ("tick the coffee", "把信归档咖啡")) == ["把信归档咖啡删掉"]
    assert heard("找到第二段设成斜体", ("select paragraph 2", "找到第二段")) == ["找到第二段设成"]


def test_in_mandarin_a_step_that_sets_a_value_waits_for_it():
    text = "把音量调到百分之三十然后保存"
    assert heard(text, ("open the settings page sound?", "把音量"), ("set the volume to 30 percent", "把音量调到")) == ["把音量调到", "把音量调到百分之三十"]
    command = "choose Format > Character in the menus"
    assert heard("把标题改成红色", (command, "把标题改成")) == ["把标题改成红色"]
    assert heard("把标题的颜色改成红色", (command, "把标题的颜色改成")) == ["把标题的颜色改成"]


def test_in_mandarin_a_verb_alone_makes_nothing_clear():
    assert heard("帮我打开设置关掉蓝牙", ("open Settings", "帮我打开"), ("switch Bluetooth off", "帮我打开设置关掉")) == ["帮我打开设置", "帮我打开设置关掉蓝牙"]


def test_in_mandarin_a_step_that_decides_where_something_goes_waits_for_the_place():
    steps = [("open Shop?", "加一个灯"), ("click Add to cart", "加一个灯")]
    assert heard("加一个灯到购物车里", *steps) == ["加一个灯", "加一个灯到购物车"]
    assert heard("加一个灯", *steps) == ["加一个灯", "end"]


def test_in_mandarin_a_name_a_number_and_a_text_wait_for_their_last_character():
    assert heard("把标题改成月度报表", ('type "月度报表"', "把标题改成月")) == ["把标题改成月度报表"]
    assert heard("时间改到十点半结束", ("choose the time 10:30", "时间改到十")) == ["时间改到十点半"]
    assert heard("建个日程周五晚上十点到两点", ("click the slot at 22:00", "建个日程"), ("choose the time 14:00", "建个日程")) == ["建个日程周五晚上十点", "建个日程周五晚上十点到两点"]
    assert heard("把合计填在C十一", ("click the cell C11", "把合计填在")) == ["把合计填在C十一"]
    assert heard("灰色不对改成绿色", ("choose the color green", "灰色不对改成")) == ["灰色不对改成绿色"]
    assert heard("打开和陈明的聊天", ("open 和陈明的聊天", "打开")) == ["打开和陈明"]
    assert heard("打开商店的首页", ("open the shop", "打开商"), pieces=[2, 4, 5, 7]) == ["打开商店"]


def test_a_mandarin_step_that_is_not_mentioned_goes_out_early_once_something_it_is_for_was_named():
    text = "把信归档然后打开相册里的老街"
    mail, archive, photos, picture = ("open Mail?", "把信"), ("click Archive", "把信归档"), ("open Photos?", "把信归档然后"), ("open 照片“老街”", text)
    assert heard(text, mail, archive, photos, picture) == ["把信归档", "把信归档", "把信归档然后打开相册", text]
    text = "把信归档然后把陈明的名字改成小林"
    assert heard(text, archive, ("open Chat?", "把信归档然后"), ("open 和陈明的聊天", text)) == ["把信归档", text, text]


def test_in_mandarin_a_step_waits_for_what_follows_the_verb_if_nobody_knows_what_else_is_on_the_screen():
    text, steps = "把标题改成红色再新建一个空白的文件夹然后保存", [("select the title", "把标题改成"), ("click New Folder", "把标题改成红色再新建一个空白的")]
    assert heard(text, *steps) == ["把标题改成", "把标题改成红色再新建一个空白的"]
    assert heard(text, *steps, listed=False) == ["把标题改成红色", "把标题改成红色再新建一个空白的文件夹"]
    assert heard("把标题删掉然后保存", ("select the title", "把标题删掉"), listed=False) == ["把标题删掉"]


def test_the_pieces_of_a_text_end_where_the_tokenizer_cuts_it(monkeypatch):
    server, strings = marks.Server(""), ["".join(map(chr, piece.encode())) for piece in ("把", "声音", "A")]
    monkeypatch.setattr(server, "post", lambda path, body: {"token_strs": strings} if path == "tokenize" and body["prompt"] == "把声音A" else None)
    assert server.pieces("把声音A") == [1, 3, 4]


def test_some_mandarin_requests_wait_as_a_whole():
    asked = request("把 这 封 信 归 档", "archive the mail", language="zh") | {"listed": True}
    answers = ['{"steps": []}', "Marks:\na: start 6", '{"steps": ["a"]}']
    assert Answers(*answers, '{"open": false}').mark(asked, "The rules.")["steps"][0].get("hold") is None
    unsure = Answers(*answers, '{"open": true}').mark(asked, "The rules.")
    assert unsure["waits"] and unsure["steps"][0]["hold"]
    assert not Answers(*answers).mark(asked | {"listed": False}, "The rules.")["waits"]
    assert Answers(*answers).mark(request("先 别 把 信 归 档", "archive the mail", language="zh"), "The rules.")["steps"][0]["hold"]
    assert not mandarin.waits(request("改 成 一 万 一 千", language="zh")["words"]) and mandarin.waits(request("万 一 下 雨", language="zh")["words"])


@pytest.mark.parametrize("text", ["a: start 3", "Marks:\na: start 3", "Marks:\na: start 3\nb: start 12", "Marks:\na: start 3\na: start 4", "Marks:\na: start 3\nb: later"])
def test_answers_in_another_form_are_not_read(text):
    assert marks.read(text, 2, 9) is None
