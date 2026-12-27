import json
import random
import wave
from itertools import cycle

import numpy as np
import pytest
from PIL import Image

from public_data import follow, parts, talks
from public_data.sessions import look, start_of_clip
from sd_server.native.format import Codec, Settings, Status
from sd_server.native.session_file import check, read, write
from test_native_format import ByteTokenizer
from test_public_data import click, keys, step, task, typing

FINISH = Status("finish")
LEANS = {"back": "the menu", "full": "Open the settings in the menu.", "kind": "count", "needed": False}


@pytest.fixture
def codec():
    return Codec(ByteTokenizer(), Settings(max_output=400, max_speech=100))


def asked(part, first, end, request="Open it.", **more):
    return {"id": "t", "part": part, "lang": "en", "first": first, "end": end, "style": "what", "asked": True, "request": request, "spoken": request, "changed": [0.5] * (end - first), **more}


def alone(part, first, end):
    return {"id": "t", "part": part, "lang": "en", "first": first, "end": end, "style": None}


def spoken(*words):
    return [{"t": 0.1 + 0.4 * at, "end": 0.4 + 0.4 * at, "text": word, "role": "request"} for at, word in enumerate(words)]


def recorded(*screens):
    """A task whose steps lead from each screen to the next one."""
    return task(steps=[step(click(), image=before, after=after) for before, after in zip(screens, screens[1:])])


def laid_out(task, rows, codec, seed=0):
    names = {name: name for step in task["steps"] for name in (step["image"], step["after"])}
    return talks.laid_out(task, rows, {row["part"]: spoken("open", "it") for row in rows if row.get("asked")}, names, codec, random.Random(seed))


def test_parts_follow_each_other_and_the_user_does_alone_what_cannot_be_learned():
    fine = [number % 7 != 3 for number in range(2000)]
    cut = parts.cut("t", fine, 0)
    assert [part["first"] for part in cut] == [0, *(part["end"] for part in cut[:-1])] and cut[-1]["end"] == len(fine)
    wanted = [part for part in cut if part["style"]]
    lengths = [part["end"] - part["first"] for part in wanted]
    assert all(all(fine[part["first"] : part["end"]]) for part in wanted) and max(lengths) == 5
    assert lengths.count(1) > 0.4 * len(lengths)
    assert not any(a["style"] is None and b["style"] is None for a, b in zip(cut, cut[1:]))


def test_long_texts_are_not_dictated():
    assert parts.can_ask(step(typing("blue shoes")), None)
    assert not parts.can_ask(step(typing("a" * 61)), None)
    assert not parts.can_ask(step(typing("a\nb")), None)
    assert not parts.can_ask(step(typing("+")), None)
    assert not parts.can_ask(step(click()), "a reason")


@pytest.mark.parametrize("number, want", [("15", "十五"), ("2021", "二零二一"), ("105", "一百零五"), ("3000", "三千"), ("1.5", "一点五"), ("007", "零零七"), ("20", "二十"), ("0", "零")])
def test_numbers_are_said_in_chinese(number, want):
    assert parts.in_chinese(number) == want


@pytest.mark.parametrize("written, said", [
    ("打开名为555的收藏夹。", "打开名为五五五的收藏夹。"), ("打开房间 1208。", "打开房间一二零八。"), ("输入 8056。", "输入八零五六。"),
    ("数量改成 125。", "数量改成一百二十五。"), ("宽度设为 1080 像素。", "宽度设为一千零八十像素。"), ("选 365 天。", "选三百六十五天。"), ("灰度改成 20%。", "灰度改成百分之二十。"),
    ("价格从 $35 到 $80。", "价格从三十五美元到八十美元。"), ("下限改成 -0.206。", "下限改成负零点二零六。"),
])
def test_a_number_that_is_a_name_is_said_digit_by_digit(written, said):
    assert parts.aloud(written, "zh", None).replace(" ", "") == said


def test_an_icon_whose_click_changes_nothing_else_is_left_to_the_user(folder):
    out, _, _ = folder
    before = Image.new("RGB", (640, 360), "white")
    before.save(out / "screens" / "before.webp", lossless=True)
    pressed, bold = before.copy(), before.copy()
    pressed.paste("grey", (305, 165, 335, 195))
    bold.paste("black", (100, 300, 130, 310))
    pressed.save(out / "screens" / "pressed.webp", lossless=True)
    bold.save(out / "screens" / "bold.webp", lossless=True)

    def sure(after, text, same=True):
        service = Scripted(**{
            "text+thing+effect+sure": {"text": text, "thing": "an icon", "effect": "", "sure": True},
            "inside+thing+now+will": {"inside": "an arrow", "thing": "an icon", "now": "", "will": "wrap the text"},
            "thing+use": {"thing": same, "use": True},
        })
        return parts.looked(step(click(), image="before.png", after=after), "Windows", out, service)["sure"]

    assert not sure("pressed.png", "") and sure("pressed.png", "Wrap") and sure("bold.png", "")
    assert not sure("bold.png", "Wrap", same=False)


def test_what_a_program_sees_in_a_request():
    def fault(request, steps=(step(click()),), lang="en", earlier=()):
        return parts.fault({"request": request, "did": ["opened row 7"]}, steps, lang, earlier)

    assert fault("Open row 7.") is None
    assert fault("Click the red ring.") == "says red ring"
    assert fault("Click the button in the top left corner.") == "says top left"
    assert fault("Open row 8.") == "a number from nowhere"
    assert fault("Open it!", earlier=["open it"]) == "asked before"
    assert fault("打开它") == "the wrong language" and fault("打开它", lang="zh") is None
    assert fault("Okay.") == fault("好的。", lang="zh") == "says nothing"
    assert fault("Go to File > Settings.") == "says >" and fault("帮我帮它改一下", lang="zh") == "says 帮我帮"
    dictated = (step(typing("blue shoes")),)
    assert fault("Search for it.", dictated) == "typed text is missing"
    assert fault("Search for blue shoes.", dictated) is None
    assert fault("Search for blue shoes and press Enter.", dictated) == fault("搜索 blue shoes 然后回车。", dictated, "zh") == "asks for Enter, which was not done"
    assert fault("Search for blue shoes and press Enter.", (*dictated, step(keys("enter")))) is None
    assert fault("Right-click row 7 and choose Delete.") == fault("右键点击第 7 行，选删除。", lang="zh") == "asks for a right-click, which was not done"
    assert fault("Right-click row 7 and choose Delete.", (step(click() | {"button": "right"}), step(click()))) is None
    assert fault("Scroll down and open row 7.") == "asks for scrolling, which was not done" and fault("双击第 7 行。", lang="zh") == "asks for a double-click, which was not done"
    assert fault("Choose 'Drag and drop' for row 7.") is None
    pasted = (step(keys("ctrl", "v")),)
    assert fault("Change the title to Blue.", pasted) == "says nothing about pasting" and fault("Paste the title.", pasted) is None


def test_every_request_is_carried_out_and_ends_with_finish(codec):
    recording = recorded("a.png", "b.png", "c.png", "c.png")
    units, (first, second), starts = laid_out(recording, [asked(0, 0, 2), asked(1, 2, 3)], codec)
    acts = [number for number, unit in enumerate(units) if unit.reply.action]
    assert [units[number].reply.action == FINISH for number in acts] == [False, False, True, False, True]
    assert (acts[0], acts[3]) == (int(first["ends"]), int(second["ends"])) and units[acts[2]].screen == "c.png"
    assert 2 <= second["starts"] - (acts[2] + 1) <= 6
    assert any(unit.result for unit in units[acts[4] - 3 : acts[4]]) and units[acts[4]].screen is None
    assert 2 <= len(units) - 1 - acts[4] <= 6
    assert starts.keys() == {0, 1}


def test_the_model_does_nothing_while_the_user_works_alone(codec):
    recording = recorded("a.png", "b.png", "b.png", "c.png", "d.png")
    units, (request,), _ = laid_out(recording, [alone(0, 0, 3), asked(1, 3, 4)], codec)
    by_hand = [number for number, unit in enumerate(units) if unit.info.get("by hand")]
    assert [units[number].screen for number in by_hand] == ["b.png", "c.png"]
    assert [number for number, unit in enumerate(units[: by_hand[-1] + 1]) if unit.screen] == [0, *by_hand]
    assert not any(unit.reply.action or unit.result for unit in units[: int(request["ends"])])
    assert request["starts"] >= by_hand[-1] + 1 + 2


def test_long_stretches_without_a_request_at_both_ends_are_cut():
    rows = [alone(0, 0, 4), asked(1, 4, 5) | {"asked": False}, asked(2, 5, 6), alone(3, 6, 8), asked(4, 8, 9) | {"asked": False}, asked(5, 9, 10), alone(6, 10, 20)]
    assert [(row["first"], row["end"], bool(row.get("asked"))) for row in talks.trimmed(rows)] == [(2, 5, False), (5, 6, True), (6, 9, False), (9, 10, True), (10, 13, False)]
    assert talks.trimmed([alone(0, 0, 4)]) == []


def test_a_clip_can_start_after_something_else():
    words = spoken("open", "it")
    for seed in range(50):
        wait = start_of_clip(words, random.Random(seed), 7, (2, 6))
        assert 9 <= wait + words[0]["t"] <= 13 and 0.1 <= (wait + words[-1]["end"]) % 1 <= 0.85


@pytest.fixture
def folder(tmp_path):
    (tmp_path / "screens").mkdir()
    (tmp_path / "audio").mkdir()
    found = {}
    for name, colour in {"a": "red", "b": "blue", "c": "green", "d": "blue"}.items():
        image = Image.new("RGB", (640, 360), colour)
        image.save(tmp_path / "screens" / f"{name}.webp", lossless=True)
        found[f"{name}.png"] = {"name": f"{name}.png", "size": image.size, "pixels": look((tmp_path / "screens" / f"{name}.webp").read_bytes())[1], "test screen": 0.0}
    with wave.open(str(tmp_path / "clip.wav"), "wb") as file:
        file.setparams((1, 2, 16000, 0, "NONE", ""))
        file.writeframes(np.full(16000, 9000, "<i2").tobytes())
    clip = {"words": spoken("open", "it"), "sources": [{"name": "Voices", "version": "1", "license": "MIT"}]}
    return tmp_path, found, (clip, tmp_path / "clip.wav")


def test_a_session_has_one_name_for_each_picture_and_speech_where_the_info_says(folder, codec, tmp_path):
    out, found, clip = folder
    session = talks.build(recorded("a.png", "b.png", "c.png", "d.png"), [asked(0, 0, 2), asked(1, 2, 3)], found, {0: clip, 1: clip}, "train", out, codec, 0)
    write(out / "list.jsonl", [session])
    assert check([out / "list.jsonl"], codec) == []
    assert [unit.screen for unit in session.units if unit.screen] == ["screens/a.webp", "screens/b.webp", "screens/c.webp", "screens/b.webp"]
    with wave.open(str(out / session.audio), "rb") as file:
        sound = np.abs(np.frombuffer(file.readframes(file.getnframes()), "<i2").astype(int))
    loud = [number for number in range(len(session.units)) if sound[number * 16000 : (number + 1) * 16000].max() > 5000]
    assert {int(request["starts"]) for request in session.info["requests"]} <= set(loud) and len(loud) <= 4
    assert all(sound[number * 16000 : (number + 1) * 16000].max() > 0 for number in range(len(session.units)))


def test_what_others_in_the_room_say_is_not_a_request(folder, codec):
    out, found, clip = folder
    words = [{**word, "role": role} for word, role in zip(spoken("lunch", "open", "it", "bye"), ("other", "request", "request", "other"))]
    session = talks.build(recorded("a.png", "b.png", "c.png"), [asked(0, 0, 1), asked(1, 1, 2)], found, {0: ({**clip[0], "words": words}, clip[1]), 1: clip}, "train", out, codec, 0)
    first, second = session.info["requests"]
    assert [word["text"] for word in session.info["words"]] == ["open", "it", "open", "it"]
    assert first["starts"] == session.info["words"][0]["t"] and first["ends"] == session.info["words"][1]["end"]
    acts = [number for number, unit in enumerate(session.units) if unit.reply.action]
    assert acts[0] == int(first["ends"]) and second["starts"] >= max(acts[1] + 1, first["ends"] + 0.4) + 2


@pytest.fixture
def written(folder, codec, monkeypatch):
    """Writes the session of these requests, with a clip for each part in `noises`, and returns it and the counts. `shown` names the table and the
    screen in which the model has found something.
    """
    out, found, (clip, sound) = folder

    def make(rows, noises, shown=None):
        task = {**recorded("a.png", "b.png", "c.png", "d.png"), "id": "t"}
        monkeypatch.setattr(talks.rules, "kept", lambda name, root: [(task, [None] * 3)])
        talks.save_rows(out / "screens.jsonl", found.values())
        for table in ("osworld_shown.jsonl", "captchas.jsonl"):
            talks.save_rows(out / table, [{"image": name.removesuffix(".png"), "words": "something" if shown == (table, name) else ""} for name in found])
        talks.save_rows(out / "asked.jsonl", rows)
        (out / "speech/clips").mkdir(parents=True)
        talks.save_rows(out / "speech/clips.jsonl", [{**clip, "id": f"t-{part}", "noise": noise} for part, noise in noises.items()])
        for part in noises:
            (out / f"speech/clips/t-{part}.wav").write_bytes(sound.read_bytes())
        counts = talks.write(out, out, out / "asked.jsonl", [out / "speech"], "list", "train", codec, 1, [], 0)
        return next(read(out / "list.jsonl"), None), counts

    return make


def test_a_clip_with_a_noise_is_not_used(written):
    session, counts = written([asked(0, 0, 1), asked(1, 1, 2)], {0: "a fan", 1: None})
    assert counts["clips left out: a noise that stops with the clip"] == 1 and counts["sessions"] == 1
    assert len(session.info["requests"]) == 1 and [unit.screen for unit in session.units if unit.info.get("by hand")] == ["screens/b.webp"]


@pytest.mark.parametrize(("table", "reason"), [
    ("osworld_shown.jsonl", "OSWorld is on a screen, or nobody has looked for it"), ("captchas.jsonl", "there is a captcha, or nobody has looked for one"),
])
def test_a_recording_with_osworld_or_a_captcha_on_a_screen_is_not_used(written, table, reason):
    assert written([asked(0, 0, 1)], {0: None}, (table, "b.png")) == (None, {f"left out: {reason}": 1})


def test_nobody_begins_with_a_request_that_leans_on_an_earlier_one(written):
    rows = [asked(0, 0, 1, "Open the menu."), asked(1, 1, 2, "The third one.", **LEANS), asked(2, 2, 3, "Close it.", **LEANS)]
    assert [request["text"] for request in written(rows, {0: None, 1: None, 2: None})[0].info["requests"]] == ["Open the menu.", "The third one.", "Close it."]


def test_without_the_first_clip_the_user_goes_on_alone_up_to_a_request_that_stands_alone(written):
    rows = [asked(0, 0, 1, "Open the menu."), asked(1, 1, 2, "The third one.", **LEANS), asked(2, 2, 3, "Close the settings.")]
    session, _ = written(rows, {1: None, 2: None})
    assert [request["text"] for request in session.info["requests"]] == ["Close the settings."]


def test_parts_that_do_not_fit_are_left_out(folder):
    out, found, clip = folder
    rows, recording = [asked(0, 0, 1), asked(1, 1, 2), asked(2, 2, 3)], recorded("a.png", "b.png", "c.png", "d.png")
    whole = talks.build(recording, rows, found, {0: clip, 1: clip, 2: clip}, "train", out, Codec(ByteTokenizer(), Settings(max_output=400, max_speech=100)), 0)
    small = Codec(ByteTokenizer(), Settings(max_output=400, max_speech=100, context=whole.info["positions"], drop_screens_before=0))
    short = talks.build(recording, rows, found, {0: clip, 1: clip, 2: clip}, "train", out, small, 0)
    assert len(whole.info["requests"]) == 3 and len(short.info["requests"]) == 2
    assert short.info["positions"] + talks.THOUGHT * 4 <= small.settings.context


class Scripted:
    """Answers by the names of the fields that are asked for."""

    def __init__(self, **answers):
        self.answers = answers

    def __call__(self, content, form, temperature):
        return self.answers["+".join(form["required"])]


def test_a_request_has_to_lead_to_the_place_of_the_recording(folder):
    out, _, _ = folder
    mine = [step(click(), image="a.png", after="b.png") | {"look": {"text": "Insert", "thing": "a menu", "effect": "It opened."}}]
    x, y = mine[0]["actions"][0]["at"]

    def astray(left, top, right, bottom):
        service = Scripted(**{"thing+box": {"thing": "a menu", "box": [round(1000 * edge) for edge in (left, top, right, bottom)]}})
        return parts.Part("Windows", mine, asked(0, 0, 1, did=["opened a menu"]), out, service).astray(["Open the menu."], ["opened a menu"])

    assert astray(x - 0.02, y - 0.02, x + 0.02, y + 0.02) is None and astray(x + 0.004, y, x + 0.02, y + 0.02) is None
    assert astray(x + 0.02, y, x + 0.04, y + 0.02) == "leads to something else: a menu" and astray(0, 0, 1, 1) == "leads to something else: a menu"


def test_a_request_has_to_be_done_on_the_last_screen(folder):
    out, _, _ = folder
    mine = [step(click(), image="a.png", after="b.png") | {"look": {"text": "", "thing": "a menu", "effect": ""}}]

    def unseen(state):
        service = Scripted(**{"last+after+state": {"last": "open the menu", "after": "There is no menu.", "state": state}})
        return parts.Part("Windows", mine, asked(0, 0, 1), out, service).unseen("Open the menu.")

    assert unseen("done") is None and unseen("not done") == unseen("cannot be seen") == "not seen: There is no menu."


def test_quotation_marks_are_not_read_out():
    def aloud(spoken):
        return parts.aloud("Type 'a_b' here.", "en", Scripted(spoken={"spoken": spoken}))

    assert aloud("Type a underscore b here.") and aloud("Type apostrophe a underscore b apostrophe here.") is None


@pytest.mark.parametrize("written, wrong, right", [
    ("时间改成 9:30", "时间改成 九:三十", "时间改成九点三十"), ("打开 a2019/b 仓库", "打开 a 二点 二零一九 斜杠 b 仓库", "打开 a 二零一九 斜杠 b 仓库"), ("打开 111.csv 文件", "打开一一一点一文件", "打开一一一点 csv 文件"),
    ("Call it hai1.jpg.", "Call it hai dot j p g.", "Call it hai one dot j p g."), ("Open the 3rd file.", "Open the file.", "Open the third file."),
    ("输入 cd ~/Desktop", "输入 cd 斜杠波浪号斜杠 Desktop", "输入 cd 波浪号斜杠 Desktop"), ("打开 7-Zip", "打开七减 Zip", "打开七 Zip"), ("输入 a_b，点 Save As...", "输入 a 下划线 b，点 Save As 省略号", "输入 a 下划线 b，点 Save As"), ("Open 777.docx.", "Open seven seven seven dot d o x.", "Open seven seven seven dot d o c x."),
    ("Type -15 and 128 MB.", "Type fifteen and one hundred twenty-eight megabytes.", "Type negative fifteen and one hundred and twenty-eight megabytes."),
    ("Pick December 31, 2024, 10:00 a.m.", "Pick December thirty, twenty twenty-four, ten A M.", "Pick December thirty-first, two thousand twenty-four, ten A M."),
])
def test_a_spoken_form_reads_back_as_the_request(written, wrong, right):
    answers = iter([{"spoken": wrong}, {"spoken": right}])
    assert parts.aloud(written, "en" if written.isascii() else "zh", lambda *_: next(answers)) == right


def test_nothing_is_asked_for_in_a_recording_whose_clicks_are_at_a_wrong_place(folder, monkeypatch):
    out, _, _ = folder
    monkeypatch.setattr(parts.Part, "ordinary", lambda *_: {"asked": True, "request": "Open it.", "did": []})

    def requests(*sure):
        given = cycle(sure)
        monkeypatch.setattr(parts, "looked", lambda *_: {"text": "", "thing": "", "effect": "", "changed": 0.5, "sure": next(given), "ahead": {}})
        return [row for seed in range(9) for row in parts.ask(recorded("a.png", "b.png", "c.png", "d.png"), [None] * 3, 3, out, None, seed) if row.get("asked")]

    assert requests(False, True, True) and not requests(False, False, True)


@pytest.fixture
def screens(folder):
    """The folder with screens that differ in small areas from the first one."""
    out, _, _ = folder
    plain = Image.new("RGB", (640, 360), "white")
    for name, box in {"desk": (0, 0, 0, 0), "menu": (100, 100, 200, 200), "cell": (300, 100, 340, 110), "field": (300, 120, 340, 130), "page": (0, 0, 640, 300)}.items():
        image = plain.copy()
        image.paste("navy", box)
        image.save(out / "screens" / f"{name}.webp", lossless=True)
    return out


def parted(steps, *rows):
    """The parts. Each row has the end of a part and its request, or None if the user does it alone."""
    begins, made = 0, []
    for number, (end, request) in enumerate(rows):
        row = asked(number, begins, end, request, did=["did it"]) if request else alone(number, begins, end)
        made.append(row | {"looks": [step["look"] for step in steps[begins:end]]})
        begins = end
    return made


def said(steps, screens, service, *rows):
    """The last of these parts, and the ones before it."""
    made = parted(steps, *rows)
    return parts.Part("Windows", steps, made[-1], screens, service), made[:-1]


def done(*actions, image, after, text="", effect="It changed."):
    return step(*actions, image=image, after=after) | {"look": {"text": text, "thing": "a thing", "effect": effect}}


def kinds(part, rows):
    return [(kind, needs) for kind, _, needs in follow.relation(part, rows, random.Random(0))]


MENU = done(click(0.1, 0.1), image="desk.png", after="menu.png", text="Insert", effect="The Insert menu opened.")


@pytest.mark.parametrize("entries, more, text, needs", [
    (["Table", "Chart", "Image", "Link"], False, "Chart", "second"), (["Table", "Chart", "Image", "Link"], False, "Link", "last"), (["Table", "Chart", "Image", "Link"], True, "Link", "fourth"),
    ([f"Entry {letter}" for letter in "abcdefgh"], False, "Entry f", None), (["Chart", "Charts", "Image"], False, "Chart", "first"), (["Chart", "Image", "Chart"], False, "Chart", None),
])
def test_an_entry_of_a_list_that_has_just_opened_is_counted_by_the_program(screens, entries, more, text, needs):
    service = Scripted(**{"entries+column+more": {"entries": entries, "column": True, "more": more}})
    steps = [MENU, done(click(0.2, 0.4), image="menu.png", after="desk.png", text=text)]
    found = kinds(*said(steps, screens, service, (1, "Open the Insert menu."), (2, "Click it.")))
    assert found[:-1] == ([("count", needs)] if needs else []) + [("name", "")] and found[-1] == ("back", "")


def test_what_two_actions_in_a_row_have_to_do_with_each_other(screens):
    above, below = done(click(0.5, 0.29), image="desk.png", after="cell.png", text="Breakfast"), done(click(0.5, 0.35), image="cell.png", after="field.png", text="Parking")
    near = Scripted(**{"first+second+between+alike": {"first": "the box Breakfast", "second": "the box Parking", "between": [], "alike": True}})
    gone = Scripted(**{"first+second+between+alike": {"first": "the box Lunch", "second": "the box Parking", "between": [], "alike": True}})
    assert kinds(*said([above, below], screens, near, (1, "Choose Breakfast."), (2, "Select Parking."))) == [("beside", "")]
    assert kinds(*said([above, below], screens, gone, (1, "Choose Breakfast."), (2, "Select Parking."))) == []
    write = done(typing("2019"), image="cell.png", after="field.png")
    assert kinds(*said([above, write], screens, None, (1, "Click the cell."), (2, "Type 2019 in the cell."))) == [("there", "")]
    press = done(keys("space"), image="desk.png", after="cell.png"), done(keys("space"), image="cell.png", after="field.png")
    assert kinds(*said(press, screens, None, (1, "Play it."), (2, "Pause it."))) == [("again", "")]


def test_a_text_is_not_typed_there_if_nobody_can_see_where_the_user_has_clicked(screens):
    steps = [done(click(), image="desk.png", after="desk.png"), done(typing("Dell"), image="desk.png", after="cell.png")]
    assert kinds(*said(steps, screens, None, (1, None), (2, "Search for Dell."))) == []
    assert kinds(*said(steps, screens, None, (1, "Click the search box."), (2, "Search for Dell."))) == [("there", "")]


def test_only_what_was_said_just_before_is_not_said_again(screens):
    steps = [done(click(0.1 * number, 0.1 * number), image="desk.png", after="cell.png") for number in range(1, 6)]
    assert kinds(*said(steps, screens, None, (1, "Download budget.xlsx."), (3, None), (4, "Open budget.xlsx."))) == [("named", "")]
    assert kinds(*said(steps, screens, None, (1, "Download budget.xlsx."), (4, None), (5, "Open budget.xlsx."))) == []


def test_a_sentence_is_kept_only_if_it_needs_what_happened_and_leads_to_the_same(screens):
    steps = [MENU, done(click(0.2, 0.4), image="menu.png", after="desk.png", text="Chart")]
    answers = {"missing": {"missing": "what to choose"}, "thing+box": {"thing": "Chart", "box": [190, 390, 210, 410]}, "does": {"does": "chooses Chart"}, "same": {"same": True}}

    def doubt(kind, request, needs="", **changed):
        part, _ = said(steps, screens, Scripted(**(answers | changed)), (1, "Open the Insert menu."), (2, "Choose Chart in the Insert menu."))
        return follow.doubt(kind, part, {"request": request, "back": "Chart"}, needs, ["They opened a menu."], ["Open the Insert menu."])

    assert doubt("count", "The second one.", "second") is None
    assert doubt("count", "The third one.", "second") == doubt("count", "The second to last one.", "second") == doubt("count", "The second one, Chart.", "second") == "counts in another way"
    assert doubt("name", "Chart, please.") is None and doubt("name", "Choose Chart in the menu.", missing={"missing": ""}) == "says everything itself"
    assert doubt("there", "Type it in the box.") is None and doubt("there", "Write Chart in the menu.") == "says the place itself"
    assert doubt("name", "Chart, please.", **{"thing+box": {"thing": "Table", "box": [190, 290, 210, 310]}}) == "leads to something else: Table"
    assert doubt("name", "Chart, please.", same={"same": False}) == "not clear from what happened"


def test_the_full_request_stays_next_to_the_one_that_points_back(screens):
    steps = [MENU, done(click(0.2, 0.4), image="menu.png", after="cell.png", text="Chart"), done(click(0.7, 0.7), image="cell.png", after="field.png"), done(click(0.3, 0.3), image="field.png", after="page.png")]
    service = Scripted(**{
        "entries+column+more": {"entries": ["Table", "Chart", "Link"], "column": True, "more": False}, "request+back": {"request": "The second one.", "back": "Chart"},
        "thing+box": {"thing": "Chart", "box": [190, 390, 210, 410]}, "does": {"does": "chooses Chart"}, "same": {"same": True},
    })
    rows = parted(steps, (1, "Open the Insert menu."), (2, "Choose Chart in the Insert menu."), (4, "Close it and go on."))
    first, second, third = follow.follow(task(steps=steps), rows, screens, service)
    assert (first["request"], third["request"]) == ("Open the Insert menu.", "Close it and go on.") and "back" not in first and "back" not in third
    assert (second["request"], second["full"], second["back"], second["kind"], second["needed"]) == ("The second one.", "Choose Chart in the Insert menu.", "Chart", "count", False)


def test_the_requests_of_a_session_are_said_by_one_voice(tmp_path):
    (tmp_path / "parts.jsonl").write_text("".join(json.dumps(row) + "\n" for row in [asked(0, 0, 1), alone(1, 1, 2), asked(2, 2, 3, "Close it.")]))
    talks.lines(tmp_path / "parts.jsonl", tmp_path / "lines.jsonl", "train")
    first, second = map(json.loads, (tmp_path / "lines.jsonl").read_text().splitlines())
    assert (first["id"], second["id"]) == ("t-0", "t-2") and first["seed"] == second["seed"] and second["text"] == "Close it."


@pytest.fixture
def behind(folder, monkeypatch):
    """The parts for these marks, and the steps that each request was written for. `sure` says which steps the looks agree about, and `passes` for how many steps a request passes."""
    out, _, _ = folder

    def make(screens, marks, sure=lambda number: True, passes=(1, 2, 3), reasons=None):
        recording, seen = recorded(*(f"{name}.png" for name in screens)), []
        numbers = {id(step): number for number, step in enumerate(recording["steps"])}
        monkeypatch.setattr(parts, "looked", lambda step, *_: {"text": "", "thing": "", "effect": "", "changed": 0.5, "sure": sure(numbers[id(step)]), "ahead": {}})

        def ordinary(self, earlier, rng):
            seen.append((self.row["first"], self.row["end"]))
            return {"asked": len(self.mine) in passes, "request": "Open it.", "spoken": "Open it.", "did": [], "faults": [] if len(self.mine) in passes else ["not sensible"]}

        monkeypatch.setattr(parts.Part, "ordinary", ordinary)
        return recording, parts.ask_behind(recording, reasons or [None] * (len(screens) - 1), marks, 60, out, None, 0), seen

    return make


def test_the_request_is_for_what_comes_after_a_wrong_place(behind):
    _, (row,), seen = behind("abacda", {1: "wrong", 2: "back"}, passes=(2,))
    assert (row["first"], row["end"], row["wrong"], row["asked"]) == (1, 5, [0], True) and len(row["changed"]) == 4
    assert seen[-1] == (3, 5) and all(first == 3 for first, _ in seen)
    _, (row,), _ = behind("abcacd", {0: "wrong", 1: "wrong", 2: "back"}, passes=(1,))
    assert (row["first"], row["end"], row["wrong"]) == (0, 4, [0, 1])


def test_two_wrong_places_in_a_row_are_one_part_and_others_have_steps_of_the_user_between_them(behind):
    _, (row,), _ = behind("abadac", {0: "wrong", 1: "back", 2: "wrong", 3: "back"})
    assert (row["first"], row["end"], row["wrong"]) == (0, 5, [0, 2])
    _, rows, _ = behind("abacdbcbd", {0: "wrong", 1: "back", 5: "wrong", 6: "back"}, passes=(1,))
    assert [(row["first"], row["end"], bool(row.get("asked"))) for row in rows] == [(0, 3, True), (3, 5, False), (5, 8, True)]


def test_only_sure_steps_behind_a_wrong_place_are_asked_for(behind):
    marks = {0: "wrong", 1: "back"}
    assert behind("abacda", marks | {3: "unsure"})[2] == behind("abacda", marks, lambda number: number != 3)[2] == [(2, 3)]
    for rows in (behind("abacda", marks, lambda number: number != 2)[1], behind("abacda", marks, reasons=[None, "a reason", None, None, None])[1]):
        assert [(row["asked"], row["faults"], row["first"], row["end"]) for row in rows] == [(False, ["no step to ask for"], 0, 2)]


def test_a_wrong_place_is_left_as_soon_as_it_is_there(behind, codec):
    recording, rows, _ = behind("abacd", {0: "wrong", 1: "back"}, passes=(2,))
    units, (request,), _ = laid_out(recording, rows, codec)
    acts = [(number, unit) for number, unit in enumerate(units) if unit.reply.action]
    assert [(unit.learn, "detour" in unit.info) for _, unit in acts] == [(False, True), *[(True, False)] * 4] and acts[-1][1].reply.action == FINISH
    assert acts[1][0] == acts[0][0] + 1 == int(request["ends"]) + 1 and acts[1][1].screen == "b.png" and acts[1][1].result
    assert request["steps"] == 4
