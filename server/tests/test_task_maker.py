import json
import random
import re
import sys
from collections import Counter
from contextlib import suppress
from pathlib import Path
from types import SimpleNamespace

import pytest
from sd_server.native.session_file import Source

TOOLS = Path(__file__).parents[1] / "tools"
sys.path.insert(0, str(TOOLS))

from closed_loop.tasks import Click, Drag, Key, MoveTo, Obs, Release, Scroll, Type  # noqa: E402
from closed_loop.tasks_world.shop import card_click  # noqa: E402
from task_maker import contents, keep, make, spoken  # noqa: E402
from task_maker.final import FINAL, sent  # noqa: E402
from task_maker.kinds import apart, held_out, kinds  # noqa: E402
from task_maker.operations import OPERATIONS, entered  # noqa: E402
from task_maker.tasks import APPS, after, at_first, behind_panel, build, done_already, in_the_way, merged, step, wrong  # noqa: E402
from task_maker.world import World  # noqa: E402
from task_pool.facts import facts  # noqa: E402

DATA = TOOLS / "closed_loop/static/world/data"
VALUES = {
    "wifi": True, "bluetooth": True, "bt": {"buds": True, "keys": False}, "dnd": False, "volume": 60, "mute": False, "alertVolume": 50, "startup": True, "brightness": 70, "autoBright": True, "nightShift": False,
    "nsSchedule": "off", "appearance": "light", "notif": {a: {"allow": True, "style": "banners"} for a in ("mail", "calendar", "chat", "shop")}, "lowPower": "never", "optimized": True, "location": True,
    "locApps": {k: True for k in ("weather", "maps", "calendar", "camera", "ride")}, "previews": "always", "clock24": False, "autoTime": True, "tz": "la",
}
WORDS = {
    "en": {"plans": [{"title": "Piano lesson", "start": "17:00", "minutes": 60}, {"title": "Water the plants", "start": "08:30", "minutes": 30}],
           "titles": {"e_planning": "Plan the sprint"}, "notes": {"e_standup": "Bring the list"}, "answers": {}},
    "zh": {"plans": [{"title": "钢琴课", "start": "17:00", "minutes": 60}, {"title": "给花浇水", "start": "08:30", "minutes": 30}], "titles": {"e_planning": "排冲刺计划"}, "notes": {"e_standup": "带上清单"}, "answers": {}},
}


@pytest.fixture(scope="module", params=["en", "zh"])
def world(request, tmp_path_factory):
    """The usual contents of the web desktop, written down the way contents.py writes a set."""
    folder, lang = tmp_path_factory.mktemp("worlds") / f"{request.param}000", request.param
    folder.mkdir()
    parts = {p: json.loads((DATA / f"{p}.json").read_text(encoding="utf-8"))[lang] for p in ("people", "mail", "chat", "calendar", "shop", "sheet", "settings", "photos")}
    parts["settings"]["values"] = VALUES
    front, products = parts["shop"]["front"], parts["shop"]["products"]
    front["saved"], front["cart"] = [p["id"] for p in products if not p["colors"] and p["id"] not in front["cart"]][:2], [[p, 2] for p in front["cart"]]
    told = {"app": "mail", "id": parts["mail"]["messages"][0]["id"]}
    event = {"title": WORDS[lang]["plans"][0]["title"], "date": "2026-12-18", "start": "14:00", "end": "15:00", "told": told}
    number = {"sheet": parts["sheet"]["sheets"][0]["name"], "cell": "B2", "value": "4100", "told": told}
    parts["world"] = {"name": folder.name, "lang": lang, "now": "2026-12-16T09:41", "words": WORDS[lang], "kinds": {p["cat"]: p["cat"] for p in products}, "new_events": [event], "number": number,
                      "buy": {"product": next(p["id"] for p in products if not p["colors"] and not p["sizes"]), "n": 2, "told": told}, "life": {"job": "x"}}
    for name, value in parts.items():
        (folder / f"{name}.json").write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
    return World(folder)


def untouched(w: World, goal: dict) -> dict:
    """Facts of the untouched applications as far as this goal needs them: everything is something else than what it asks for."""
    other = lambda v: -50 if isinstance(v, dict) else None if v is not None else "before"
    return {k: other(v) for k, v in goal.get("set", {}).items() if other(v) is not None} | {k: [] for k in goal.get("add", {})}


def test_the_check_wants_exactly_what_was_asked_for(world):
    for name, op in OPERATIONS.items():
        for args in random.Random(name).sample(choices := op.choices(world), min(8, len(choices))):
            goal = op.goal(world, **args)
            start = untouched(world, goal)
            assert wrong(goal, start, after(goal, start)) == [], (name, args)
            assert wrong(goal, start, start), (name, args)
            assert wrong(goal, start, after(goal, start) | {"mail.n99.folder": "trash"}), (name, args)
            assert wrong(goal, start, after(goal, start) | {"calendar.new": [*after(goal, start).get("calendar.new", []), {"title": "x", "when": "2026-12-20 10:00-11:00"}]}), (name, args)


def test_the_last_click_is_a_task_of_its_own(world):
    chat, thread = next(c for c in world.convs if c.startswith("dm_")), next(m for m in world.messages if world.messages[m]["conv"].startswith("ch_"))
    letter, gone = (next(m for m in world.mails if world.mails[m]["folder"] == folder) for folder in ("inbox", "trash"))
    somebody = next(p for p in world.people if p != "me")
    assert not FINAL.keys() & OPERATIONS.keys()
    for prepare, last, args in (
        ("chat_write", "chat_send", {"conversation": chat, "text": "On my way"}), ("thread_write", "thread_send", {"message": thread, "text": "On my way"}), ("mail_write", "mail_send", {"mail": letter, "body": "On my way"}),
        ("new_write", "new_send", {"person": somebody, "subject": "Tonight", "body": "On my way"}),
        ("guests", "invite", {"event": world.timed[0], "people": [p for p in world.people if p != "me"][:2]}), ("empty_ask", "empty", {"folder": "trash"}), ("tick_gone", "delete_gone", {"mail": gone}),
    ):
        first, goal = (FINAL[name].goal(world, **args) for name in (prepare, last))
        start = untouched(world, goal)
        assert wrong(goal, start, after(goal, start)) == [] and wrong(goal, start, start), last
        assert wrong(first, start, after(first, start)) == [] and wrong(first, start, after(goal, start)), prepare


def test_it_is_prepared_only_while_the_page_shows_it():
    mail = lambda **state: Obs({"mail": {"view": "list", "folder": "trash", "sel": ["n1"], "dialog": None, "compose": None} | state}, {})
    event = lambda **state: Obs({"calendar": {"editor": {"id": "e1", "guests": ["p1", "p2"], "typed": "", "notify": "10"} | state}}, {})
    draft, empty = {"mode": "reply", "ref": "n1"}, {"dialog": "confirm_empty"}
    for name, args, right, others in (
        ("tick_gone", {"mail": "n1"}, mail(), (mail(sel=[]), mail(sel=["n1", "n2"]), mail(folder="inbox"))),
        ("empty_ask", {"folder": "trash"}, mail(**empty), (mail(), mail(folder="spam", **empty))),
        ("mail_write", {"mail": "n1", "body": "Hi"}, mail(compose=draft), (mail(), mail(compose=draft | {"mode": "forward"}), mail(compose=draft | {"ref": "n2"}))),
        ("guests", {"event": "e1", "people": ["p2"]}, event(), (event(id="e2"), event(guests=["p1"]), event(typed="Li"))),
    ):
        assert FINAL[name].holds(right, **args) and not any(FINAL[name].holds(other, **args) for other in others), name


def test_no_task_has_a_kind_of_our_practice_and_test_tasks(world):
    rows = make.Picker(world, 1).tasks(60)
    assert len(rows) > 50
    for row in rows:
        assert row["kinds"] == sorted(kinds(row["goal"])) and not {*row["kinds"]} & held_out().keys()
    assert kinds({"set": {"calendar.e_1.when": "2026-12-18 10:00-11:00"}}) & held_out().keys()


def test_only_one_named_batch_may_send_and_invite():
    assert held_out().keys() - held_out("late").keys() == {"message: sent", "mail: sent", "event: guests"} and held_out("early") == held_out()
    exam = [line.split("\t")[0] for line in (TOOLS / "realtime_cost/first_batch.tsv").read_text(encoding="utf-8").splitlines()]
    assert len(apart("late")) == 9 and sum(name.rsplit("_", 1)[0] in apart("late") for name in exam) == 18


def test_short_and_long_tasks_are_picked_as_often_as_wanted(world):
    picker = make.Picker(world, 2)
    first = {"setpage", "shoppage", "sheettab", "mailfolder"}
    guessed = [picker.inputs(r["changes"], r["start"]["app"]) for r in picker.tasks(60) if not first & r["start"].keys()]
    assert min(guessed) == 1 and sum(n > 10 for n in guessed) < len(guessed) / 5


def test_no_task_opens_the_conversation_that_is_open_already(world):
    def start(query):
        return {"chat.view.open": query.get("chatopen", make.FIRST_CONVERSATION)}

    rows = [r for seed in range(30) for r in make.Picker(world, seed).tasks(30) if any(c["op"] == "chat_open" for c in r["changes"])]
    assert rows and not any("chat_open" in done_already(r, world, start(r["start"])) for r in rows)
    shown = {"op": "chat_open", "args": {"conversation": make.FIRST_CONVERSATION}, "route": ""}
    assert done_already({"changes": [shown]}, world, start({})) == ["chat_open"]


def test_two_changes_never_put_each_other_out_of_reach(world):
    picker = make.Picker(world, 1)
    event = world.events["e_planning"]
    hide, rename = {"op": "calendar_shown", "args": {"calendar": event["cal"], "shown": False}}, {"op": "event_title", "args": {"event": "e_planning", "title": "x"}}
    assert not picker.agree([hide], rename) and not picker.agree([rename], hide)
    assert picker.agree([hide | {"args": {"calendar": "holidays", "shown": False}}], rename)


class Fake:
    """Answers with what the test puts into it, one answer for each question."""

    def __init__(self, *answers):
        self.answers, self.asked = [*answers], []

    def ask(self, system, user, schema, **_):
        self.asked.append(user)
        return self.answers.pop(0)


def task(w: World, *changes) -> dict:
    changes = [{"op": op, "args": args, "route": OPERATIONS[op].routes(w, **args)[0]} for op, args in changes]
    return {"id": "a", "changes": changes, "goal": merged(w, changes)}


MUTE, LIGHT = ("setting", {"name": "mute", "value": "True"}), ("setting", {"name": "appearance", "value": "dark"})
SAID = {"en": "Please keep the computer quiet for me and make everything dark", "zh": "帮我让电脑别出声，再把整个系统换成深色的"}


def heard(*points, more="no"):
    return {"points": [*points], "more": more}


FINE = {"joined": "no", "unclear": "no", "order": "No.", "strange": "none"}


def answer(*changes, sounds="clear"):
    return {"sounds": sounds, "changes": [{"op": op, **args} for op, args in changes]}


def test_a_request_is_kept_once_the_reader_names_the_same_changes(world):
    writer, reader = Fake({"request": SAID[world.lang]}, {"request": SAID[world.lang]}, FINE), Fake(heard("yes", "yes"), answer(MUTE), heard("yes", "yes"), answer(LIGHT, MUTE), FINE)
    done = make.finish(world, task(world, MUTE, LIGHT), writer, reader)
    assert done["request"] == SAID[world.lang] and len(done["tries"]) == 1 and "was understood as" in writer.asked[1]
    assert [c["args"]["name"] for c in done["changes"]] == ["appearance", "mute"]
    assert SAID[world.lang] in reader.asked[0]


@pytest.mark.parametrize("answers", [(heard("yes"), answer(MUTE, sounds="odd")), (heard("no"), None), (heard("yes", more="yes"), None), (heard("yes"), answer(LIGHT))])
def test_a_request_that_is_not_clear_is_dropped(world, answers):
    writer, reader = Fake(*[{"request": SAID[world.lang]}] * make.TRIES), Fake(*[a for _ in range(make.TRIES) for a in answers if a])
    done = make.finish(world, task(world, MUTE), writer, reader)
    assert "request" not in done and len(done["tries"]) == make.TRIES


@pytest.mark.parametrize("change, bad", [
    (("event_title", {"event": "e_planning", "title": "Plan the sprint"}), {"en": "Please rename that one to Plan the sprint for me", "zh": "麻烦帮我改个名字，叫排冲刺计划"}),
    (("event_new", {"title": "Piano lesson", "date": "2026-12-18", "start": "14:00", "end": "15:00"}), {"en": "Put a Piano lesson on Friday from 2 to 3 PM", "zh": "周五下午2点到3点加个Piano lesson"}),
    (MUTE, {"en": "把电脑静音，谢谢你", "zh": "Please mute the computer"}),
])
def test_a_program_finds_what_a_request_lacks(world, change, bad):
    op, args = change
    if op == "event_title":
        args = args | {"title": WORDS[world.lang]["titles"]["e_planning"]}
    with pytest.raises(contents.Bad):
        make.written(world, task(world, (op, args)), Fake({"request": bad[world.lang]}), 0, [])


def test_a_drag_names_its_end_and_is_over_when_the_button_is_up(world):
    row = task(world, ("setting", {"name": "volume", "value": "20"}))
    row["changes"][0]["route"] = "side drag"
    start = {"settings.volume": 60}
    page = lambda volume, sliding: Obs({"os": {"active": "settings"}, "settings": {"values": {"volume": volume}, "page": "sound", "sub": None, "menu": None, "search": "", "sliding": sliding, "pw": None, "update": {"state": "idle"}}},
                                       {"settings.vol_thumb": (0, 0, 9, 9), "settings.vol_tick_20": (0, 0, 9, 9)}, 0.0, 0.0)
    assert step(world, row, start, page(60, None)) == [Drag(("settings.vol_thumb",), ("settings.vol_tick_20",))]
    assert step(world, row, start, page(60, "volume")) == [MoveTo(("settings.vol_tick_20",))]
    assert step(world, row, start, page(20, "volume")) == [Release()]
    assert step(world, row, start, page(20, None)) == []


@pytest.mark.parametrize("op, good, bad", [
    ("cart", {"en": "Put two of the kettles I want to buy into the cart", "zh": "把想买的水壶放两个进购物车"}, {"en": "Buy two of the kettles", "zh": "帮我买两个水壶"}),
    ("mail_label", {"en": "Label the mail from the bank as Receipts", "zh": "给银行那封邮件打上收据的标签"}, {"en": "Move the mail from the bank to the Receipts folder", "zh": "把银行那封邮件归到收据"}),
    ("mail_label", {"en": "Mark the mail from the bank as Receipts", "zh": "把银行那封邮件标成收据"}, {"en": "Mark the mail from the bank for the Receipts folder", "zh": "把银行那封邮件标到收据文件夹"}),
    ("chat_details", {"en": "Show what the design channel is about", "zh": "看看设计频道是讲什么的"}, {"en": "Add the description to the design channel", "zh": "给设计频道加个简介"}),
])
def test_a_request_says_what_is_done_and_no_more(world, op, good, bad):
    changes = [{"op": op}]
    assert make.misleading(world, changes, bad[world.lang]) and not make.misleading(world, changes, good[world.lang])
    assert not make.misleading(world, [{"op": "event_open"}], bad[world.lang])


@pytest.mark.parametrize("op, args, good, bad", [
    ("mail_move", {"to": "archive"}, {"en": "Take care of the mail from the bank, put it away", "zh": "银行那封邮件处理一下，收起来"}, {"en": "Take care of the mail from the bank", "zh": "银行那封邮件也处理一下"}),
    ("mail_move", {"to": "inbox"}, {"en": "Put the mail from the bank back into the inbox", "zh": "把银行那封邮件放回收件箱"}, {"en": "Restore the mail from the bank", "zh": "把银行那封邮件恢复原状"}),
    ("mail_label", {"on": False}, {"en": "Take the label Bills off that mail", "zh": "把那封邮件的账单标签去掉"}, {"en": "The label Bills on that mail", "zh": "那封邮件的账单标签"}),
    ("photo_album", {}, {"en": "Sort out the plane photo, it belongs into Weekends", "zh": "拍飞机的照片弄一下，存到周末漫游里"}, {"en": "Handle the plane photo", "zh": "把拍飞机的照片处理一下"}),
    ("chat_open", {}, {"en": "Show me the design channel", "zh": "打开设计频道"}, {"en": "The design channel", "zh": "设计频道"}),
])
def test_a_request_says_what_should_become_of_everything(world, op, args, good, bad):
    change = {"op": op, "args": args}
    assert make.unsaid(world, [change], bad[world.lang]) == change and make.unsaid(world, [change], good[world.lang]) is None


def test_nobody_reads_out_a_head_that_is_cut_short(world, monkeypatch):
    monkeypatch.setitem(world.sheets, "Sums", {"A1": "Name", "B1": "Mar" if world.lang == "en" else "上月", "A2": "Hiring", "B2": "19"})
    change = task(world, ("cell", {"sheet": "Sums", "cell": "B2", "value": "28"}))["changes"][0]
    short, good = (["Set Mar of Hiring to twenty-eight", "Set the March of Hiring to twenty-eight"], "Set March for Hiring to twenty-eight") if world.lang == "en" else (["把Hiring的上月改成二十八"], "把Hiring上个月的数改成二十八")
    assert all(make.cut_short(world, [change], said) for said in short) and make.cut_short(world, [change], good) is None
    assert ("March" if world.lang == "en" else "上月") in make.note(world, change)


def test_a_sheet_that_is_not_on_the_screen_is_called_one(world, monkeypatch):
    monkeypatch.setitem(world.sheets, "Sums", {"A1": "Name", "B1": "Boxes" if world.lang == "en" else "箱数", "A2": "Hiring", "B2": "19"})
    row = task(world, ("cell", {"sheet": "Sums", "cell": "B2", "value": "28"}))
    bare, told = {"en": ("Set the boxes for Hiring to twenty-eight", "Set the boxes for Hiring to twenty-eight in the sheet"), "zh": ("把Hiring的箱数改成二十八", "把表格里Hiring的箱数改成二十八")}[world.lang]
    said = lambda words, app: make.written(world, row | {"start": {"app": app}}, Fake({"request": words}), make.TRIES - 1, [])[0]
    with pytest.raises(make.Bad, match="not on the screen" if world.lang == "en" else "没有打开"):
        said(bare, "mail")
    assert said(told, "mail") == told and said(bare, "sheet") == bare


def test_wishes_are_tied_together_only_with_the_word_that_was_picked(world):
    row = task(world, MUTE, LIGHT)
    said, bare = {"en": ("Mute the computer. Oh, and also make everything dark, then.", "Mute the computer. Make everything dark."), "zh": ("把电脑静音。对了，另外把界面换成深色", "把电脑静音。把界面换成深色")}[world.lang]
    heard = Counter()
    for n in range(200):
        heard[make.written(world, row | {"id": f"{world.name}-{n}"}, Fake({"request": said}), make.TRIES - 1, [])[0]] += 1
    assert heard[bare] > 100 and 2 <= len(heard) <= 5 and all(n < 40 for request, n in heard.items() if request != bare)


@pytest.mark.parametrize("lang, said, kept, left", [
    ("en", "Open the mail from Ann, and then archive it. While you're at it, hide the Holidays calendar as well.", "", "Open the mail from Ann, and archive it. Hide the Holidays calendar."),
    ("en", "Mute the computer. Oh, and make everything dark. And hide the Holidays calendar", "and", "Mute the computer. And make everything dark. And hide the Holidays calendar"),
    ("en", "Add two plates plus one cup to the cart. Once that's done, can you also open the settings, too?", "also", "Add two plates and one cup to the cart. Can you also open the settings?"),
    ("en", "Mute the computer, once that's done hide the Holidays calendar, once that's done open the settings", "once that's done", "Mute the computer, hide the Holidays calendar, once that's done open the settings"),
    ("en", "Mute the computer, then hide the Holidays calendar, and and open the settings", "then", "Mute the computer, then hide the Holidays calendar, and open the settings"),
    ("en", "Take the one that is too dark and put it away", "", "Take the one that is too dark and put it away"),
    ("zh", "把豆单、日常还有豆谱标成未读，然后翻到下一周。对了，还有，顺便打开设置", "", "把豆单、日常和豆谱标成未读，翻到下一周。打开设置"),
    ("zh", "先把音量调到三成，弄完以后再打开最后那封邮件，另外那封删掉", "", "先把音量调到三成，再打开最后那封邮件，另外那封删掉"),
    ("zh", "打开购物车，看看里面还有啥", "", "打开购物车，看看里面还有啥"),
])
def test_the_words_that_tie_wishes_together_are_struck_out(lang, said, kept, left):
    assert make.untied(said, lang, kept) == left


def test_a_request_that_does_not_hold_together_is_written_again(world):
    writer, reader = Fake({"request": SAID[world.lang]}, FINE | {"joined": "so that"}, {"request": SAID[world.lang]}, FINE), Fake(heard("yes"), answer(MUTE), heard("yes"), answer(MUTE), FINE)
    done = make.finish(world, task(world, MUTE), writer, reader)
    assert done["request"] and len(done["tries"]) == 1 and "so that" in done["tries"][0]


@pytest.mark.parametrize("lang, said, meets", [
    ("en", "Put the studio visit with Kael Dubois in my calendar", True), ("en", "Add the party to my calendar for Kael", True),
    ("en", "Add the party at the time from my chat with Kael", False), ("en", "Add the party with the day and time that Kael sent", False),
    ("zh", "把去还书加到日程里，具体时间和黄辉聊", True), ("zh", "把去还书加到日程里，时间是和黄辉聊天里说好的那个", False), ("zh", "把去还书加到日程里，时间按黄辉说的", False),
])
def test_who_wrote_the_details_is_not_a_guest(lang, said, meets):
    assert bool(re.search(make.MEETS[lang].format(name={"en": "Kael", "zh": "黄辉"}[lang]), said)) == meets


def test_nobody_is_called_and_nothing_is_read_out(world):
    name = next(p["name"] for i, p in world.people.items() if i != "me")
    called, asked = (f"{name.split()[0]}, open the mail from the bank", "Tell me what the bank wrote") if world.lang == "en" else (f"{name}啊，打开银行那封邮件", "告诉我银行写了什么")
    with pytest.raises(contents.Bad):
        make.plain(world, called)
    assert make.misleading(world, [{"op": "mail_open"}], asked) == "aloud"


def test_a_photo_is_dropped_on_the_name_of_the_album(world):
    row = task(world, ("photo_album", {"photo": "ph05", "album": "al4"}))
    where = {"photos.ph05": [10, 10, 80, 80], "photos.al4": [10, 200, 80, 20], "photos.grid": [0, 0, 500, 400]}

    def page(drag=None, albums=(), album=None):
        photos = {"album": album, "open": None, "drag": drag, "shown": [*world.photos], "photos": {"ph05": {"albums": [*albums]}}}
        return Obs({"os": {"active": "photos"}, "photos": photos}, where)

    held = {"id": "ph05", "over": None}
    assert step(world, row, {}, page()) == [Drag(("photos.ph05",), ("photos.al4",))]
    assert step(world, row, {}, page(held)) == [MoveTo(("photos.al4",))]
    assert step(world, row, {}, page(held | {"over": "al4"})) == [Release()]
    assert step(world, row, {}, page(albums=["al4"])) == [] and not wrong(row["goal"], {}, facts(page(albums=["al4"]).state))
    assert wrong(row["goal"], {}, facts(page(albums=["al4", "al1"]).state)) and wrong(row["goal"], {}, facts(page(albums=["al1"]).state))


def test_a_photo_opens_with_a_double_click(world):
    row = task(world, ("photo_open", {"photo": "ph05"}))
    state = {"album": "al1", "open": None, "drag": None, "shown": [], "photos": {}}
    page = lambda **change: Obs({"os": {"active": "photos"}, "photos": state | change}, {"photos.ph05": [10, 10, 80, 80]})
    assert step(world, row, {}, page()) == [Click(("photos.all",))]
    assert step(world, row, {}, page(album=None)) == [Click(("photos.ph05",), 2)]
    assert step(world, row, {}, page(open="ph01")) == [Click(("photos.close",))]


def test_enter_is_pressed_only_in_the_field_it_belongs_to():
    page = lambda focus: Obs({"os": {"focus": focus, "field": {"value": "tea", "sel": [3, 3]}}}, {"shop.search": [0, 0, 9, 9]})
    assert entered(page("shop.search"), "shop.search", "tea", "tea") == [Key(("enter",))]
    assert entered(page(None), "shop.search", "tea", "tea") == entered(page("shop.promo"), "shop.search", "te", "tea") == [Click(("shop.search",))]


def store(w, buttons=(), page="cart", **change) -> Obs:
    lines = [{"line": f"l{i}", "id": p, "color": None, "size": None, "qty": n} for i, (p, n) in enumerate(w.cart.items())]
    state = {"page": page, "loading": False, "query": "", "qtext": "", "results": None, "product": None, "panel": False, "cart": lines, "saved": [*w.saved], **change}
    return Obs({"os": {"active": "shop", "pointer": "shop.page"}, "shop": state}, {f"shop.{b}": [0, 0, 9, 9] for b in ("page", "search", *buttons)})


def test_a_change_that_an_accident_undid_is_made_again(world):
    cart, (held, n), saved, usual = OPERATIONS["cart"], next(iter(world.cart.items())), world.saved[0], dict(color="", size=0)
    line = lambda qty: [{"line": "l9", "id": held, "color": None, "size": None, "qty": qty}]
    more = dict(product=held, count=n + 1, **usual)
    assert cart.step(world, store(world, ["inc_l0"]), "", **more) == [Click(("shop.inc_l0",))]
    assert cart.step(world, store(world, cart=[]), "", **more) == [Click(("shop.search",))]
    assert cart.step(world, store(world, [f"move_{held}"], cart=[], saved=[held]), "", **more) == [Click((f"shop.move_{held}",))]
    assert cart.step(world, store(world, ["dec_l9"], cart=line(n + 2)), "", **more) == [Click(("shop.dec_l9",))]
    new = next(p["id"] for p in world.products.values() if p["stock"] and not p["colors"] and not p["sizes"] and p["id"] not in {**world.cart, saved: 1})
    twice = [{"line": "l9", "id": new, "color": None, "size": None, "qty": 2}]
    assert cart.step(world, store(world, ["dec_l9"], cart=twice), "brand", product=new, count=1, **usual) == [Click(("shop.dec_l9",))]
    later, there = OPERATIONS["saved_for_later"], [{"line": "l9", "id": saved, "color": None, "size": None, "qty": 1}]
    assert later.step(world, store(world, ["del_l9"], cart=there, saved=[]), "", product=saved, to="gone") == [Click(("shop.del_l9",))]
    assert later.step(world, store(world, cart=[], saved=[]), "", product=saved, to="cart") == [Click(("shop.search",))]


def test_a_product_can_go_into_the_cart_from_what_a_search_has_found_or_from_its_own_page(world):
    new = next(i for i in world.products if i not in (*world.cart, *world.saved))
    title, add = (Click((f"shop.{button}_{new}",)) for button in ("title", "add"))
    found = lambda *buttons: store(world, [f"{button}_{new}" for button in buttons], "search", results=[new])
    ways = lambda route, *buttons: OPERATIONS["cart"].step(world, found(*buttons), route, product=new, color="", size=0, count=1)
    assert ways("kind", "title", "add") == [title, add] and ways("kind card", "title", "add") == [add, title] and ways("kind", "title") == [title]
    assert OPERATIONS["product_open"].step(world, found("title", "add"), "kind", product=new) == [title]


def test_what_was_scrolled_past_is_scrolled_back_to(world):
    saved = dict(product=world.saved[0], to="gone")
    assert OPERATIONS["saved_for_later"].step(world, store(world, ["checkout"]), "", **saved) == [Scroll(1)]
    assert OPERATIONS["saved_for_later"].step(world, store(world), "", **saved) == [Scroll(-1)]
    first, second = [p["id"] for p in world.products.values()][:2]
    results = {"page": "search", "results": [first, second], "loading": False}
    shown = lambda *names: Obs({"os": {"active": "shop", "pointer": "shop.page"}, "shop": results}, {f"shop.{n}": [0, 0, 9, 9] for n in names})
    assert card_click(shown(f"add_{first}", f"title_{second}"), second, "add") == card_click(shown(f"add_{first}"), second, "add") == [Scroll(1)]
    assert card_click(shown(f"title_{second}", f"add_{second}"), first, "add") == [Scroll(-1)]
    name = next(iter(world.sheets))
    sheet = {"sheet": name, "sel": "A1", "selRow": None, "selCol": None, "editing": False}
    page = lambda *rows: Obs({"os": {"active": "sheet", "pointer": "sheet.grid"}, "sheet": sheet}, {f"sheet.c_B{r}": [0, 0, 9, 9] for r in rows})
    cell = dict(sheet=name, cell="B9", value="7")
    assert OPERATIONS["cell"].step(world, page(14, 15, 16), "type", **cell) == [Scroll(-1)]
    assert OPERATIONS["cell"].step(world, page(1, 2, 3), "type", **cell) == [Scroll(1)]


@pytest.mark.parametrize("focus, sel, seen, expected", [
    ("sheet.cell_input", "B9", ["cell_input"], Key(("enter",))), (None, "B9", ["cell_input"], Click(("sheet.cell_input",))), ("sheet.title", "B9", ["c_B30"], Scroll(-1)),
    ("sheet.cell_input", "D4", ["cell_input"], Key(("escape",))), (None, "D4", ["cell_input"], Click(("sheet.cell_input",))),
])
def test_a_cell_that_is_being_edited_gets_the_focus_back(world, focus, sel, seen, expected):
    name = next(iter(world.sheets))
    sheet = {"sheet": name, "sel": sel, "selRow": None, "selCol": None, "editing": True, "editText": "7"}
    page = Obs({"os": {"active": "sheet", "pointer": "sheet.grid", "focus": focus}, "sheet": sheet}, {f"sheet.{n}": [0, 0, 9, 9] for n in seen})
    assert OPERATIONS["cell"].step(world, page, "type", sheet=name, cell="B9", value="7") == [expected]


def test_a_cell_is_filled_in_from_wherever_the_focus_is(world):
    name = next(iter(world.sheets))
    sheet = {"sheet": name, "sel": "B9", "selRow": None, "selCol": None, "editing": False, "barText": "7"}
    page = lambda focus: Obs({"os": {"active": "sheet", "pointer": "sheet.grid", "focus": focus}, "sheet": sheet}, {"sheet.c_B9": [0, 0, 9, 9]})
    after = lambda focus: OPERATIONS["cell"].step(world, page(focus), "type", sheet=name, cell="B9", value="7")
    assert after("sheet.cell_input") == [Type("7")] and after(None) == [Click(("sheet.c_B9",))]
    assert after("sheet.fx") == after("sheet.title") == [Key(("enter",))]


def test_shortcuts_are_not_typed_into_a_field(world):
    view = {"editor": None, "pop": None, "view": "week", "week": "2026-12-14", "anchor": "2026-12-16"}
    page = lambda os={}, **change: Obs({"os": {"active": "calendar", **os}, "clicks": [{"id": "os.app_calendar"}], "calendar": view | change}, {})
    look = OPERATIONS["calendar_view"]
    assert look.step(world, page(), "key", view="day") == [Key(("d",))]
    assert look.step(world, page({"field": {"value": "", "sel": [0, 0]}}), "key", view="day") == [Click(("calendar.view_btn",))]
    assert look.step(world, page(pop={"kind": "quick"}), "key", view="day") == [Click(("calendar.pop_close", "calendar.qc_close"))]


def test_an_event_is_found_from_every_view(world):
    event = next(iter(world.timed))
    view = {"editor": None, "pop": None, "view": "month", "week": "2026-12-14", "anchor": "2026-01-01", "hidden": []}
    page = lambda **change: Obs({"os": {"active": "calendar"}, "calendar": view | change}, {})
    assert OPERATIONS["event_open"].step(world, page(), "", event=event) == [Click(("calendar.view_btn",))]
    assert OPERATIONS["event_open"].step(world, page(menu="view_menu"), "", event=event) == [Click(("calendar.view_week",))]
    home = world.events[event]["cal"]
    assert OPERATIONS["event_open"].step(world, page(hidden=[home], view="week"), "", event=event) == [Click((f"calendar.cal_{home}",))]


def test_an_event_for_the_whole_day_is_made_while_the_list_of_times_is_open(world):
    event = {"title": "Tax return", "date": "2026-12-18", "start": "", "end": ""}
    editor = {"id": None, "title": "Tax return", "date": "2026-12-18", "allDay": False, "start": "09:00", "end": "10:00", "typed": "", "guests": [], "ac": []}
    page = lambda **change: Obs({"os": {"active": "calendar", "focus": None, "field": None}, "calendar": {"pop": None, "menu": "st_menu", "editor": editor | change}}, {f"calendar.st_{h:02d}:00": [0, 0, 9, 9] for h in range(8, 12)})
    step = lambda o: OPERATIONS["event_new"].step(world, o, "button", **event)
    assert step(page()) == [Key(("escape",))] and step(page(title="Tax")) and step(page(allDay=True)) == [Click(("calendar.ed_save",))]


def test_filters_nobody_asked_for_are_taken_off(world):
    kind = next(iter(world.kinds))
    seen = [f"f_{x}" for x in ("rating4", "free", "brand_A", "brand_B")]
    page = lambda sort="featured", **on: store(world, [*seen, "sort_btn"], page="search", query=world.kinds[kind], qtext=world.kinds[kind], results=[], sort=sort, filters={"brands": [], "rating4": False, "free": False} | on)
    look = lambda o, **wanted: OPERATIONS["shop_look"].step(world, o, "", **(dict(kind=kind, sort="", filter="", brand="") | wanted))
    assert look(page(brands=["A", "B"]), brand="A") == [Click(("shop.f_brand_B",))] and look(page(brands=["A"]), brand="A") == look(page("low")) == [Click(("shop.sort_btn",))]
    assert look(page(rating4=True)) == [Click(("shop.f_rating4",))] and look(page(), filter="free") == [Click(("shop.f_free",))]


def test_the_panel_of_the_cart_is_closed_when_it_may_be_in_the_way(world):
    page = lambda panel: store(world, ["title_x"], page="search", panel=panel)
    assert behind_panel(page(True), [Scroll(1)]) and behind_panel(page(True), [Click(("shop.sort_btn",))])
    assert not behind_panel(page(True), [Click(("shop.title_x",))]) and not behind_panel(page(False), [Scroll(1)]) and not behind_panel(page(True), [])


def test_a_setting_that_is_out_of_reach_is_made_reachable_first(world):
    page = lambda allow: Obs({"os": {"active": "settings"}, "settings": {"values": {"notif": {"shop": {"allow": allow, "style": "banners"}}}, "page": "notifications", "sub": "shop", "search": ""}}, {})
    change = dict(name="notif.shop.style", value="alerts")
    assert OPERATIONS["setting"].step(world, page(True), "side", **change) == [Click(("settings.style_shop_alerts",))]
    assert OPERATIONS["setting"].step(world, page(False), "side", **change) == [Click(("settings.sw_notif_shop",))]


def test_what_a_stray_click_opened_is_closed_first():
    page = lambda app="mail", os={}, **mail: Obs({"os": {"active": app, **os}, "mail": {"compose": None, "preview": None} | mail}, {})
    assert in_the_way(page()) is None and in_the_way(page("shop", compose={"to": []})) is None
    assert in_the_way(page("shop", {"grid": True})) == [Click(("os.launcher",))] and in_the_way(page("shop", {"center": True})) == [Click(("os.bell",))]
    assert in_the_way(page(compose={"to": []})) == [Click(("mail.c_discard",))] and in_the_way(page(compose={"to": []}, preview="a.pdf")) == [Click(("mail.pv_close",))]


def test_every_task_can_be_in_one_application(world):
    rows = make.Picker(world, 5, "photos").tasks(30)
    assert rows and all("photos" in r["apps"] and any(k.startswith(("photo", "album")) for k in r["kinds"]) for r in rows)
    assert all(r["start"]["apps"].split(",") == [*APPS] for r in rows)


def test_a_task_shows_every_next_step_that_is_equally_good_if_asked_to(world, monkeypatch):
    ways = [Key(("enter",)), Click(("shop.search_btn",))]
    monkeypatch.setattr("task_maker.tasks.step", lambda *_: ways)
    row = task(world, MUTE) | {"contents": world.name, "lang": world.lang, "start": {}}
    assert [build(row, world.folder.parent, every).next_actions(store(world, ["search_btn"])) for every in (False, True)] == [ways[:1], ways]


def test_enter_sends_only_from_the_field():
    ways = [sent(SimpleNamespace(state={"os": {"focus": at}}), route, "chat.composer", "chat.send") for at, route in (("chat.composer", "enter"), (None, "enter"), (None, "button"))]
    assert ways == [[Key(("enter",))], [Click(("chat.composer",))], [Click(("chat.send",))]]


def test_only_the_applications_on_the_desktop_have_facts():
    known = {"mail.view.folder": "inbox", "shop.view.page": "home"}
    assert [at_first({"start": start}, known) for start in ({"apps": "mail,chat"}, {})] == [{"mail.view.folder": "inbox"}, known]


def test_what_arrives_by_itself_is_left_to_whoever_runs_the_task(world):
    row = task(world, MUTE) | {"contents": world.name, "lang": world.lang, "start": {"app": "mail"}, "request": "x"}
    query = build(row, world.folder.parent).app.query
    assert not any(f"{name}=" in query for name in ("newmail", "chatin", "updnote", "popat", "dealend")) and "now=2026-12-16T09%3A41" in query


@pytest.mark.parametrize("n, en, zh", [(0, "zero", "零"), (12, "twelve", "十二"), (30, "thirty", "三十"), (105, "one hundred five", "一百零五"), (2450, "two thousand four hundred fifty", "两千四百五十")])
def test_numbers_are_written_as_they_are_spoken(n, en, zh):
    assert (spoken.number(n, "en"), spoken.number(n, "zh")) == (en, zh)
    assert spoken.says(f"set it to {en} now", n, "en") and spoken.says(f"改成{zh}吧", n, "zh")


@pytest.mark.parametrize("words, hhmm, lang, there", [
    ("from two thirty to four", "14:30", "en", True), ("from two to four", "14:30", "en", False), ("half past eight", "20:30", "en", True), ("at noon", "12:00", "en", True),
    ("下午两点半开始", "14:30", "zh", True), ("下午两点开始", "14:30", "zh", False), ("晚上八点到九点", "20:00", "zh", True), ("十二点", "02:00", "zh", False),
])
def test_times_are_found_in_words(words, hhmm, lang, there):
    assert contents.says_time(words, hhmm, lang) == there


def run(i: str, *kinds: str, problem: str = "") -> dict:
    return {"id": i, "problem": problem, "actions": [{"command": {"type": f"computer.{k}"}} for k in kinds]}


def test_the_list_has_the_wanted_lengths_and_keeps_the_exam_apart(tmp_path):
    rng, tasks, played = random.Random(1), [], []
    for i in range(400):
        name = f"{'exam' if i % 4 == 0 else 'some'}-{i}"
        said = " ".join("".join(rng.choices("abcdefghijklmnop", k=6)) for _ in range(8))
        tasks.append({"id": name, "contents": name.split("-")[0], "lang": "en", "apps": ["mail"], "kinds": ["mail: folder"], "start": {}, "changes": [], "goal": {}, "renamed": False, "request": said, "tries": []})
        played.append(run(name, *["click"] * [1, 2, 6, 14][i // 4 % 4], problem="stuck" if i % 50 == 0 else ""))
    for name, rows in (("tasks", [*tasks, tasks[1] | {"id": "again"}]), ("played", [*played, run("again", "click")])):
        (tmp_path / f"{name}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    keep.keep([tmp_path / "tasks.jsonl"], [tmp_path / "played.jsonl"], tmp_path / "out.jsonl", {"exam"})
    out = [json.loads(line) for line in (tmp_path / "out.jsonl").read_text().splitlines()]
    assert {(r["use"], r["contents"]) for r in out} == {("training", "some"), ("exam", "exam")} and all(r.keys() == {*keep.FIELDS} - {"lines", "way"} for r in out)
    assert all({s["item"] for s in r["sources"]} == {r["id"], r["contents"]} and [Source(**s) for s in r["sources"]] for r in out)
    assert not {r["id"] for r in out} & ({r["id"] for r in played if r["problem"]} | {"again"})
    for use in ("training", "exam"):
        lengths = [keep.length(r) for r in out if r["use"] == use]
        assert [round(lengths.count(i) / len(lengths), 1) for i in range(3)] == [0.2, 0.4, 0.4] or lengths.count(3) <= 0.06 * len(lengths)


def test_the_list_of_conversations_is_scrolled_until_the_right_one_can_be_seen(world):
    conversation = [*world.convs][-1]
    page = lambda pointer, *rows: Obs({"os": {"active": "chat", "pointer": pointer}, "chat": {}}, {f"chat.{n}": [0, 0, 9, 9] for n in ("side", *rows)})
    way = lambda o: OPERATIONS["chat_open"].step(world, o, None, conversation)
    assert way(page(None, "nav_threads")) == [MoveTo(("chat.side",)), Scroll(1)]
    assert way(page("chat.side")) == [Scroll(-1)]
    assert way(page("chat.side", f"conv_{conversation}")) == [Click((f"chat.conv_{conversation}",))]
    hidden = page("chat.side", "snack_close")
    hidden.state["chat"]["snack"] = {"text": "Marked unread", "action": None}
    assert way(hidden) == [Click(("chat.snack_close",))]


def test_a_drag_counts_as_one_step():
    assert keep.steps(run("a", "click", "drag", "move", "release", "click")["actions"]) == 3


def test_requests_like_our_practice_and_test_tasks_are_left_out():
    held = keep.own()
    assert held["en"] and held["zh"]
    said = next(t.utterance for t in keep.TASKS.values() if t.lang == "en" and t.spec in keep.pool.goals() and keep.pool.group(t.spec) == "test")
    assert any(keep.close(keep.words(said, "en"), x) for x in held["en"])
    assert not any(keep.close(keep.words("Move the coffee with my sister into the drawer", "en"), x) for x in held["en"])


def test_no_request_is_about_a_mail_that_has_not_arrived(world):
    letters = json.loads((world.folder / "mail.json").read_text(encoding="utf-8"))["messages"]
    assert any(m["folder"] == "later" for m in letters) and not any(m["folder"] == "later" for m in world.mails.values())
