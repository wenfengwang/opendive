import json
import random
import re
import shutil
import socket
import threading
from copy import copy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from test_task_maker import Fake, world  # noqa: F401

from task_maker import asks, spoken  # noqa: E402
from task_maker.asks import DETAILS, MOST_NAMED, WHICH, Gap, wish  # noqa: E402
from task_maker.contents import Bad  # noqa: E402
from task_maker.kinds import kinds  # noqa: E402
from task_maker.make import Picker, plain  # noqa: E402
from task_maker.model import Model  # noqa: E402
from task_maker.operations import OPERATIONS  # noqa: E402
from task_maker.tasks import merged  # noqa: E402


def rows(w, seed=1):
    """One task for everything that can be left open here."""
    picker = Picker(w, seed)
    made = (next(filter(None, (asks.task(w, picker, gap, f"{gap.what}-{n}") for _ in range(30))), None) for n, gap in enumerate(asks.gaps(w, random.Random(seed))))
    return [row for row in made if row]


def test_everything_that_could_be_meant_fits_and_makes_a_difference(world):
    found = asks.gaps(world, random.Random(1))
    assert {gap.what for gap in found} <= {*WHICH, *DETAILS} and len({gap.what for gap in found}) > 7
    for gap in found:
        goals = [json.dumps(merged(world, [each]), sort_keys=True) for each in gap.wishes]
        assert len({*goals}) == len(goals) > 1, gap
        assert not gap.apart or len(gap.apart) == len(gap.places) and len({*gap.places}) == len(gap.places), gap


def test_nothing_is_open_that_has_a_good_value_of_its_own(world):
    """Something at nine o'clock is today unless somebody says another day."""
    found = [gap for gap in asks.gaps(world, random.Random(1)) if gap.wishes[0]["op"] == "event_new"]
    days = lambda gap: {each["args"]["date"] for each in gap.wishes}
    assert {gap.what for gap in found} == {"time", "when"}
    assert all((len(days(gap)) == 1) == (gap.what == "time") for gap in found)


def test_what_the_question_names_can_be_seen_at_once(world):
    for gap in asks.gaps(world, random.Random(1)):
        if gap.what == "mail":
            assert not any(world.far_down(each["args"]["mails"][0]) for each in gap.wishes)
        if gap.what == "event":
            assert asks.at_once(world, [each["args"]["event"] for each in gap.wishes])
        if gap.what == "product":
            assert len(gap.wishes) > MOST_NAMED


def test_a_detail_that_somebody_has_written_about_is_not_asked_for(world):
    title = "Harpsichord maintenance" if world.lang == "en" else "羽管键琴保养"
    assert not asks.told(world, title)
    mail = next(iter(world.mails.values()))
    before = mail["body"]
    try:
        mail["body"] = f"{title}: 17:30. {before}"
        assert asks.told(world, title)
    finally:
        mail["body"] = before


def test_a_task_keeps_what_is_clear_apart_from_what_is_open(world):
    held = Picker(world, 1).held
    for row in rows(world):
        line = row["lines"][0]
        assert line["changes"][:-1] == row["changes"] and row["goal"] == merged(world, row["changes"])
        assert not kinds(line["goal"]) & held.keys()
        # The way there is the same whatever is meant, so nothing gives away what the program knows.
        assert {each["route"] for each in row["asks"]["others"]} == {line["changes"][-1]["route"]}
        assert not row["asks"]["broken off"] or row["asks"]["what"] in DETAILS


@pytest.mark.parametrize("words, iso, lang, named", [
    ("Move the event on November eleventh", "2026-11-11", "en", True), ("on the twenty-first of March", "2027-03-21", "en", True), ("on March the twenty first", "2027-03-21", "en", True), ("on March twenty-first", "2027-03-20", "en", False),
    ("on March twenty-first", "2027-03-01", "en", False), ("on the eleventh", "2026-11-11", "en", False), ("十一月十一日的日程", "2026-11-11", "zh", True), ("十一月二号", "2026-01-02", "zh", False), ("一月二十号", "2027-01-02", "zh", False),
])
def test_a_day_is_found_in_words(words, iso, lang, named):
    assert spoken.says_date(words, iso, lang) == named


def test_an_event_is_open_if_only_its_day_is_said(world):
    row = next(row for row in rows(world) if row["asks"]["what"] == "event")
    event = world.events[row["lines"][0]["changes"][-1]["args"]["event"]]
    day = spoken.date(event["date"], world.lang)
    fits = lambda en, zh: asks.names_all(world, row, world.say(en, zh))
    assert fits(f"Change the title of the event on {day}", f"把{day}的日程改个名字")
    assert not fits("Change the title of the event", "把日程改个名字")
    # Somebody who says this knows which one it is.
    assert not fits(f"Change the title of the dentist appointment on {day}", f"把{day}看牙那个日程改个名字")
    assert not fits(f"Change the title of {event['title']} on {day}", f"把{day}的{event['title']}改个名字")


def test_the_heads_of_columns_are_said_in_full(world):
    w = copy(world)
    w.sheets = {"Rent": {"A1": "Street", "B1": "Feb", "C1": "11月", "B2": "11"}}
    assert asks.whole_heads(w).sheets == {"Rent": {"A1": "Street", "B1": "February", "C1": "十一月", "B2": "11"}} and w.sheets["Rent"]["B1"] == "Feb"


def test_the_reader_hears_what_is_left_out_and_of_what(world):
    row = cell(world, what="value")
    sheet, ref = (row["lines"][0]["changes"][-1]["args"][k] for k in ("sheet", "cell"))
    told = asks.detail(world, row)
    assert world.sheets[sheet][f"A{ref[1:]}"] in told and asks.whole(world.sheets[sheet][f"{ref[0]}1"]) in told and "77" not in told


def test_a_request_is_begun_once_its_first_part_is_over(world):
    (world.folder / "facts.json").write_text("{}", encoding="utf-8")
    change = {"op": "cell", "args": cell(world)["lines"][0]["changes"][0]["args"]}
    said, first = world.say(("Set the rent to seventy-seven and then open a mail, please", "Set the rent to seventy-seven"), ("把房租改成七十七，再打开一封邮件，谢谢", "把房租改成七十七，"))
    clear, other = {"sounds": "clear", "changes": [{"op": "cell", **change["args"]}]}, {"sounds": "clear", "changes": []}
    assert asks.begins(world, [change], said, Fake(clear)) == {"text": first, "changes": [change]}
    # What is heard in the first part has to be all that is clear, and nothing else.
    later = asks.begins(world, [change], said, Fake(other, clear))
    assert later["text"] != first and said.startswith(later["text"])
    assert asks.begins(world, [change], said, Fake(*[{"sounds": "odd", "changes": []}] * 4)) is None


def test_how_much_is_clear_and_how_often_somebody_breaks_off_can_be_set(world):
    (world.folder / "facts.json").write_text("{}", encoding="utf-8")
    pick = lambda *more: [row for some in asks.pick([world.folder], 12, 1, *more).values() for row in some]
    whats = lambda rows: {row["asks"]["what"] for row in rows}
    assert whats(pick({"value": 1})) == {"value"} and len(pick({"value": 2, "label": 1})) == 12
    assert all(row["changes"] for row in pick({"value": 1}, 1)) and not any(row["changes"] for row in pick({"value": 1}, 0))
    assert all(row["asks"]["broken off"] for row in pick({"value": 1}, 0, 1)) and not any(row["asks"]["broken off"] for row in pick({"value": 1}, 0, 0))
    # A choice between things that are there never breaks off.
    assert not any(row["asks"]["broken off"] for row in pick({"cell": 1}, 0, 1))


def cell(w, **more) -> dict:
    """Somebody names a row that has several numbers."""
    sheet, cells = next(iter(w.sheets.items()))
    refs = next(iter(asks.numbers_of(cells).values()))[:3]
    apart = tuple(w.say(f'the column "{asks.whole(cells[f"{ref[0]}1"])}", now {cells[ref]}', f"“{cells[f'{ref[0]}1']}”这一列，现在是{cells[ref]}") for ref in refs)
    wishes = [wish("cell", sheet=sheet, cell=ref, value="77") for ref in refs]
    return {"id": "a", "contents": w.name, "changes": [], "lines": [{"kind": "answer", "changes": [wishes[0]], "goal": merged(w, [wishes[0]])}],
            "asks": {"what": "cell", "names": "", "apart": [*apart], "places": [*refs], "others": wishes[1:], "broken off": False, "open first": False} | more}


def heads(w, row) -> list[str]:
    return [re.search('["“](.+?)["”]', each)[1] for each in row["asks"]["apart"]]


def test_a_question_names_all_that_fits_in_the_order_on_the_screen(world):
    row = cell(world)
    a, b, *_ = names = heads(world, row)
    ask = lambda some: asks.question(world, row, "x", world.say(f"Is it {' or '.join(some)}", f"是{'还是'.join(some)}"))
    assert ask(names)[-1] in "?？"
    for some, why in ((names[::-1], "other_order"), ([a], "name_them"), ([a, b, b, a], "name_them") if len(names) > 2 else ([b, a], "other_order")):
        with pytest.raises(Bad) as problem:
            ask(some)
        assert asks.SAY[world.lang][why].partition("{")[0] in str(problem.value)
    shuffled = row | {"asks": row["asks"] | {"apart": row["asks"]["apart"][::-1], "places": row["asks"]["places"][::-1]}}
    told = asks.ask_for(world, shuffled, "x")
    assert sorted(map(told.index, names)) == [*map(told.index, names)] and asks.vague(world, row) not in told


@pytest.mark.parametrize("what, good, bad", [
    ("time", {"en": "What time should I put it at?", "zh": "几点开始？"}, {"en": "Should I put it at nine?", "zh": "是九点吗？"}),
    ("time", {"en": "When does it start?", "zh": "什么时候开始"}, {"en": "What time does it start? In the morning?", "zh": "几点？上午吗？"}),
    ("when", {"en": "Which day, and at what time?", "zh": "哪天几点？"}, {"en": "Which day, what time, and which calendar?", "zh": "哪天几点，加到哪个日历？"}),
    ("when", {"en": "When should it be?", "zh": "什么时候？"}, {"en": "What time should it be?", "zh": "具体几点？"}),
    ("value", {"en": "What's the new number?", "zh": "改成多少？"}, {"en": "The new number, please.", "zh": "请告诉我新的数字"}),
])
def test_a_question_about_a_detail_guesses_nothing(world, what, good, bad):
    row = {"asks": {"what": what, "names": "", "apart": [], "places": []}}
    assert asks.question(world, row, "x", good[world.lang]).endswith(world.say("?", "？"))
    with pytest.raises(Bad):
        asks.question(world, row, "x", bad[world.lang])


def test_when_it_is_open_which_one_is_meant_the_question_asks_for_nothing_else(world):
    row = cell(world)
    names = " or ".join(heads(world, row)) if world.lang == "en" else "还是".join(heads(world, row))
    with pytest.raises(Bad) as problem:
        asks.question(world, row, "x", world.say(f"How much is it, {names}?", f"改成多少，{names}？"))
    assert asks.SAY[world.lang]["which_only"] in str(problem.value)


def test_a_question_is_a_guess_only_if_it_leaves_no_choice():
    case = {"request": "Archive the mail from Ann", "deed": "The mail from Ann is in the archive", "open": "which mail is meant", "answer": "The first one"}
    reader = Fake({"case 1": "right", "case 2": "guess", "case 3": "guess", "case 4": "other"})
    said = "Which one?", "The one about lunch or the one about the car?", "The one about lunch?", "How many of them?"
    assert asks.asks_right(reader, [case | {"question": question} for question in said]) == ["right", "right", "guess", "other"]
    assert all(question in reader.asked[0] for question in said) and reader.asked[0].count(f"To be done: {case['deed']}") == 4


def test_more_than_three_things_are_not_named(world):
    apart = world.say(["red", "green", "blue", "yellow"], ["红色", "绿色", "蓝色", "黄色"])
    product = next(i for i, p in world.products.items() if not any(color in p["title"].lower() for color in apart))
    row = {"asks": {"what": "color", "names": "", "apart": apart, "places": [0, 1, 2, 3]}, "lines": [{"changes": [wish("cart", product=product, color=apart[0], size=0, count=1)]}]}
    assert asks.question(world, row, "x", world.say("Which color do you want?", "要什么颜色？"))
    with pytest.raises(Bad):
        asks.question(world, row, "x", world.say("Red, green, blue or yellow?", "红色、绿色、蓝色还是黄色？"))
    told = asks.ask_for(world, row, "x")
    assert not any(color in told for color in apart) and asks.vague(world, row) in told


@pytest.mark.parametrize("what, said, why", [
    ("value", {"en": "Change the number to something else", "zh": "给我换个数"}, "hints"),
    ("value", {"en": "What is the number for the rent?", "zh": "房租那一栏是多少"}, "no_request"),
    ("value", {"en": "Because we moved, change the rent", "zh": "因为搬家了，把房租改一下"}, "reason"),
    ("setting", {"en": "Make the screen a bit brighter", "zh": "屏幕调亮一点"}, "relative"),
    ("cart", {"en": "Take one of the things out", "zh": "拿掉一样东西"}, "no_cart"),
    ("cart", {"en": "Take the stuff out of my cart", "zh": "把购物车里的东西清掉"}, "one_thing"),
    ("color", {"en": "Put the boots in my cart and just pick a color", "zh": "购物车里加个背包，颜色你挑一个"}, "hints"),
    ("label", {"en": "Label that mail, I haven't thought about which one", "zh": "给那封邮件加个标签，还没定是什么"}, "hints"),
    ("value", {"en": "Go ahead and pick something for the rent", "zh": "房租那个数怎么改比较合适"}, "hints"),
])
def test_what_a_request_may_not_be(world, monkeypatch, what, said, why):
    monkeypatch.setattr(asks, "gives_away", lambda *_: False)
    row = {"asks": {"what": what, "names": "", "apart": []}, "lines": [{"changes": [wish("cell", value="7")]}]}
    assert asks.unfit(world, row, said[world.lang]) == why
    assert asks.unfit(world, row, world.say("Take one of the things out of my shopping cart", "把购物车里的一样东西拿掉")) == ""


@pytest.mark.parametrize("said, why", [
    ({"en": "Rent row is seventy", "zh": "房租那行七十"}, None),
    ({"en": "Rent changed to seventy", "zh": "房租七十"}, "headline"),
    ({"en": "The rent is seventy in B12 now", "zh": "B12里的房租改成七十了"}, "unheard"),
    ({"en": "The rent is seventy now, anything else?", "zh": "房租改成七十了，还要别的吗？"}, "no_offer"),
    ({"en": "The rent is " + "very " * 12 + "high", "zh": "房租改成" + "很" * 20 + "高了"}, "too_long"),
])
def test_what_the_computer_may_not_say_at_the_end(world, said, why):
    text = said[world.lang]
    if why is None:
        assert asks.closing("the rent", "en", "The rent is seventy now") and asks.closing("b12 please", "en", "The rent in B12 is seventy now") and asks.closing("房租", "zh", "房租改成七十了")
        return
    with pytest.raises(Bad) as problem:
        asks.closing("x", world.lang, text)
    assert asks.SAY[world.lang][why].partition("{")[0] in str(problem.value)


def test_a_row_with_a_number_that_is_not_offered_is_left_alone(world):
    sheet, cells = next((name, cells) for name, cells in world.sheets.items() if asks.numbers_of(cells))
    number, refs = next(iter(asks.numbers_of(cells).items()))
    before, free = dict(cells), next(c for c in "BCDEFGHIJ" if f"{c}{number}" not in refs)
    found = lambda: [gap for gap in asks.same_row(world, random.Random(1)) if gap.wishes[0]["args"]["sheet"] == sheet and gap.wishes[0]["args"]["cell"][1:] == number]
    try:
        cells |= {"A" + number: "Bassoon lessons"} | {ref: str(20 + n) for n, ref in enumerate(refs)}
        assert bool(found()) == (2 <= len(refs) <= MOST_NAMED)
        cells[f"{free}{number}"] = "0"
        assert not found()
    finally:
        cells.clear()
        cells.update(before)


def change(w, op, **more):
    """Something that fits these contents."""
    mail = next(i for i, m in w.mails.items() if m["labels"] and len(m["labels"]) < len(w.labels))
    args = {"event_new": {"title": "Bassoon Monday", "date": (w.today + asks.timedelta(days=1)).isoformat(), "start": "09:00", "end": "10:00"}, "mail_move": {"mails": [mail], "to": "archive"},
            "mail_label": {"mails": [mail], "label": next(x for x in w.labels if x not in w.mails[mail]["labels"]), "on": True}, "cart": {"product": next(i for i in w.products if i not in w.cart), "color": "", "size": 0, "count": 1}, "mail_open": {"mail": mail}}
    return wish(op, **args[op] | more)


def test_a_day_on_which_nothing_happens_is_noticed(world):
    new, names = change(world, "event_new"), asks.spoken.DAYS["en"] if world.lang == "en" else [f"星期{x}" for x in "一二三四五六日"]
    day = world.today.weekday() + 1
    says = lambda said, *changes: asks.other_day(world, [new, *changes], said)
    assert not says(world.say("Put it in tomorrow", "加到明天")) and not says(names[day % 7]) and not says("Bassoon Monday")
    assert says(world.say("Put it in today", "加到今天")) and says(world.say("the day after tomorrow", "后天")) and says(names[(day + 1) % 7])
    assert says(world.say("this ", "这个") + names[day % 7]) == ("" if day < 7 else world.say("this ", "这个") + names[0])
    assert not asks.other_day(world, [change(world, "mail_move")], world.say("The mail from today", "今天那封"))


@pytest.mark.parametrize("op, said, why", [
    ("event_new", {"en": "Everything is done now", "zh": "都办好了"}, "says_nothing"),
    ("event_new", {"en": "Bassoon Monday is in the calendar", "zh": "日历里加上巴松了"}, ""),
    ("event_new", {"en": "You added bassoon to the calendar", "zh": "你把巴松加到日历了"}, "by_you"),
    ("event_new", {"en": "Bassoon is saved for today", "zh": "巴松定在今天了"}, "other_day"),
    ("event_new", {"en": "Bassoon is saved in the calendar", "zh": "巴松保存到日历了"}, "not_done"),
    ("cart", {"en": "The mug has been ordered", "zh": "杯子买好了"}, "not_done"),
    ("cart", {"en": "The mug is in the cart", "zh": "杯子在购物车里了"}, ""),
    ("mail_move", {"en": "The mail is archived", "zh": "邮件归档了"}, ""),
    ("mail_label", {"en": "The mail is archived now", "zh": "邮件归档了"}, "not_done"),
    ("mail_move", {"en": "I read the mail and archived it", "zh": "邮件看过了，也归档了"}, "not_done"),
    ("mail_label", {"en": "I changed the label of the mail", "zh": "邮件的标签换成新的了"}, "one_more_label"),
    ("mail_label", {"en": "The mail has the new label", "zh": "邮件加上新标签了"}, ""),
    ("cart", {"en": "The mug is blue, and I put it in the cart", "zh": "那个杯子是蓝色的，加了一个"}, "describes"),
    ("cart", {"en": "The blue mug is in the cart", "zh": "蓝色的杯子加进购物车了"}, ""),
    ("mail_label", {"en": "The mail from Ann is Personal", "zh": "安发来的邮件，标签是个人"}, "describes"),
    ("mail_label", {"en": "The mail from Ann is under Personal now", "zh": "安发来的邮件是个人的了"}, ""),
    ("mail_open", {"en": "It's the mail from Ann", "zh": "安发来的那封邮件"}, "describes"),
    ("mail_open", {"en": "Here's the mail from Ann", "zh": "安发来的邮件打开了"}, ""),
])
def test_the_computer_claims_only_what_it_has_done(world, op, said, why):
    assert asks.untrue(world, [change(world, op)], said[world.lang]) == why


@pytest.mark.parametrize("what, op, said, why", [
    ("mail", "mail_move", {"en": "Archive the mail that just came in", "zh": "把刚发来的那封归档"}, "gives_away"),
    ("time", "event_new", {"en": "Move bassoon to tomorrow", "zh": "把巴松挪到明天"}, "moved"),
    ("time", "event_new", {"en": "Put bassoon in the calendar", "zh": "日历里加上巴松"}, "no_day"),
    ("time", "event_new", {"en": "Put bassoon in the calendar for today", "zh": "日历里加上巴松，今天"}, "other_day"),
    ("time", "event_new", {"en": "Put bassoon in the calendar for tomorrow", "zh": "日历里加上巴松，明天"}, ""),
    ("when", "event_new", {"en": "Put bassoon in the calendar", "zh": "日历里加上巴松"}, ""),
    ("color", "cart", {"en": "Change the color of the mug in my cart", "zh": "购物车里那个杯子换个颜色"}, "not_there"),
    ("color", "cart", {"en": "Put the mug in my cart", "zh": "购物车里加个杯子"}, ""),
    ("label", "mail_label", {"en": "Change the label on the mail from Ann", "zh": "把安发来的邮件标签改成别的"}, "one_more_label"),
])
def test_a_request_speaks_of_what_is_there(world, monkeypatch, what, op, said, why):
    monkeypatch.setattr(asks, "gives_away", lambda *_: False)
    row = {"asks": {"what": what, "names": "", "apart": []}, "lines": [{"changes": [change(world, op)]}]}
    assert asks.unfit(world, row, said[world.lang]) == why


@pytest.mark.parametrize("lang, title, read", [
    ("en", "Budget check-in", "Budget check-in"), ("en", "Bassoon rehearsal in Dublin", "Bassoon rehearsal"), ("en", "Bassoon class", "Bassoon class"), ("en", "Bassoon practice in Dublin", "Bassoon practice"), ("en", "Harpsichord maintenance", "Harpsichord"), ("en", "Brass band night at the pier", "Brass band night"), ("en", "Counterrevolutionaries", "Counterrevolutionaries"), ("zh", "看牙", "看牙"), ("zh", "周五下午三点巴松排练", "周五下午三点巴松排"),
])
def test_only_the_beginning_of_a_title_can_be_read_in_the_calendar(lang, title, read):
    assert asks.in_the_calendar(title, lang) == read


@pytest.mark.parametrize("what, said, why", [
    ("event", {"en": "The bassoon at nine or the meeting at ten?", "zh": "九点的巴松还是十点的会议？"}, "unseen"),
    ("event", {"en": "The bassoon at nine or the walk at ten?", "zh": "九点的巴松还是十点的散步？"}, None),
    ("label", {"en": "What should I write there?", "zh": "写个啥？"}, "other_verb"),
    ("label", {"en": "Which label should it get?", "zh": "加哪个标签？"}, None),
    ("words", {"en": "What should I write there?", "zh": "写个啥？"}, None),
    ("color", {"en": "Which color should I remove?", "zh": "要删什么颜色？"}, "other_verb"),
    ("time", {"en": "To what time should I change it?", "zh": "改到几点？"}, "other_verb"),
])
def test_a_question_goes_with_what_is_to_be_done_and_what_can_be_seen(world, what, said, why):
    apart = world.say(['"Bassoon" at nine', '"Walk" at ten'], ["九点的“巴松”", "十点的“散步”"]) if what == "event" else []
    row = {"asks": {"what": what, "names": "", "apart": apart, "places": [0, 1][: len(apart)]}}
    if why is None:
        assert asks.question(world, row, "x", said[world.lang])
        return
    with pytest.raises(Bad) as problem:
        asks.question(world, row, "x", said[world.lang])
    assert asks.SAY[world.lang][why].partition("{")[0] in str(problem.value)


def test_only_wordings_that_people_use_are_taken(world):
    if world.lang == "zh":
        said = ["需要添加的标签是？", "请指定标签", "加什么标签？", "标签？", "加哪个“标签”？"]
    else:
        said = ["Which label is to be added?", "Which label is meant?", "Which label do you want?", "Label?", 'What "label" should I use?']
    row = {"asks": {"what": "label", "names": "", "apart": [], "places": []}}
    writer = Fake({"said": said})
    good = asks.wordings(world, writer, random.Random(1), "", "", [], lambda x: asks.question(world, row, "x", x))
    assert not {*said[:2], said[4]} & {*good} and said[2] in good
    reader = Fake({"sounds": ["natural"] + ["clipped"] * (len(good) - 1)})
    assert asks.natural(reader, "question", "x", good) == good[:1]
    assert all(f"{n}. {x}" in reader.asked[0] for n, x in enumerate(good, 1))


@pytest.mark.parametrize("lang, said, stops", [
    ("en", "The rose gold watch is in", True), ("en", "The mail is in your", True), ("en", "Here is the page you asked for.", False), ("en", "What should I change the title to?", False), ("en", "Dark mode is on.", False),
    ("zh", "邮件放在", True), ("zh", "购物车里多了一双棕色的。", False),
])
def test_no_sentence_stops_in_the_middle(lang, said, stops):
    assert bool(re.search(asks.CUT_OFF[lang], said, re.I)) == stops


def test_months_are_said_in_full():
    assert [asks.whole(x) for x in ("Feb", "Mar", "Sept", "Total", "Tue")] == ["February", "March", "September", "Total", "Tuesday"]
    assert asks.re.search(asks.SHORT, "change Jan to nine", asks.re.I) and not asks.re.search(asks.SHORT, "You may march on", asks.re.I)
    assert "reason" not in " ".join(asks.STYLES["en"]) and "原因" not in " ".join(asks.STYLES["zh"])


def script(w, row):
    """What the two models say if nothing goes wrong."""
    names = heads(w, row)
    label = w.sheets[row["asks"]["others"][0]["args"]["sheet"]][f"A{row['asks']['places'][0][1:]}"]
    change = row["lines"][0]["changes"][-1]
    request = w.say(f"Set {label} to seventy-seven", f"把{label}改成七十七")
    question = w.say(f"Do you mean {', '.join(names[:-1])} or {names[-1]}?", f"是{'、'.join(names[:-1])}还是{names[-1]}？")
    answer, done = w.say(f"The {names[0]} one", f"{names[0]}那个"), w.say(f"The {label} number is seventy-seven now", f"{label}现在是七十七了")
    understood = {"sounds": "clear", "changes": [{"op": change["op"], **change["args"]}]}
    return request, question, answer, done, understood


@pytest.mark.parametrize("ends", [0, 1])
def test_a_dialogue_is_kept_once_both_sides_agree_about_what_is_meant(world, monkeypatch, ends):
    monkeypatch.setattr(asks, "ENDS", ends)
    row = cell(world)
    (world.folder / "facts.json").write_text("{}", encoding="utf-8")
    request, question, answer, done, understood = script(world, row)
    fits = lambda prompt: ["yes" if any(ref in line for ref in seen) else "no" for line in prompt]
    seen = [asks.thing(world, "cell", f"{c['args']['sheet']}.{c['args']['cell']}") for c in (row["lines"][0]["changes"][-1], *row["asks"]["others"])]

    class Reader(Fake):
        def ask(self, system, user, schema, **_):
            self.asked.append(user)
            if "fits" in schema["properties"]:
                things = re.findall(r"^\d+\. (.+)$", user, re.M)
                return {"sounds": "clear", "fits": fits(things)}
            return self.answers.pop(0)

    good = {"sounds": ["natural"]}
    # At first the reader takes the dialogue for something else, so the request is written anew as well.
    other = {"sounds": "clear", "changes": []}
    writer = Fake({"request": request}, {"said": [question]}, {"answer": answer}, {"request": request}, {"said": [question]}, {"answer": answer}, {"said": [done]})
    right = {"case 1": "right"}
    reader = Reader(good, right, other, good, right, understood, good, {"verdict": "right"}, {"tells": "x", "verdict": "done"})
    out = asks.finish(world, row, writer, reader)
    assert (out["request"], out["asks"]["question"], out["lines"][0]["text"], out.get("done")) == (request, question, answer, done if ends else None)
    assert len(out["tries"]) == 1 and "was understood as" in out["tries"][0] and "was understood as" in writer.asked[3]
    # Neither the request nor the question comes from somebody who knows what is meant.
    first = asks.plainly(world, row["lines"][0]["changes"][-1])
    assert first not in writer.asked[0] and first not in writer.asked[1] and row["asks"]["apart"][0].split(world.say(", now", "，现在"))[0] in writer.asked[2]


def test_the_question_is_written_anew_if_no_answer_fits(world):
    row = cell(world)
    request, question, answer, *_ = script(world, row)
    seen, wrote = [asks.thing(world, "cell", f"{c['args']['sheet']}.{c['args']['cell']}") for c in (row["lines"][0]["changes"][-1], *row["asks"]["others"])], []

    class Writer:
        def ask(self, system, user, schema, **_):
            (name,) = schema["properties"]
            wrote.append(name)
            return {"request": request, "said": [question], "answer": " ".join([answer] * 9)}

    class Reader:
        def ask(self, system, user, schema, **_):
            things = re.findall(r"^\d+\. (.+)$", user, re.M)
            return {"sounds": "clear", "fits": ["yes" if any(ref in line for ref in seen) else "no" for line in things]} if "fits" in schema["properties"] else {"sounds": ["natural"]}

    assert "request" not in asks.finish(world, row, Writer(), Reader())
    assert wrote[:7] == ["request", "said", *["answer"] * asks.ANSWERS, "said", "answer"] and wrote.count("request") == 1


def test_the_answer_does_not_repeat_the_number_that_stands_there(world):
    row = cell(world)
    request, question, answer, *_ = script(world, row)
    a = row["lines"][0]["changes"][-1]["args"]
    old = spoken.number(int(world.sheets[a["sheet"]][a["cell"]]), world.lang)
    said = {"request": request, "question": question}
    give = lambda text: asks.answered(world, row, said, Fake({"answer": text}), random.Random(1), [])
    assert give(answer) == answer
    with pytest.raises(Bad) as problem:
        give(world.say(f"The {heads(world, row)[0]} one, now {old}", f"{heads(world, row)[0]}，现在是{old}"))
    assert asks.SAY[world.lang]["old_number"] in str(problem.value)


def test_the_sentence_at_the_end_has_no_number_that_nobody_has_heard(world):
    row = cell(world)
    changes, (request, _, _, done, _) = row["lines"][0]["changes"], script(world, row)
    more = world.say(f"{done} instead of nine", f"{done}，不是九")
    reader = Fake({"sounds": ["natural"]}, {"verdict": "right"}, {"tells": "x", "verdict": "done"})
    assert asks.told_at_the_end(world, changes, request, Fake({"said": [more, done]}), reader, random.Random(1), []) == done
    with pytest.raises(Bad):
        asks.told_at_the_end(world, changes, request, Fake({"said": [more]}), Fake(), random.Random(1), [])


def test_the_sentence_at_the_end_tells_what_was_done_and_not_what_a_thing_is_like(world):
    row = cell(world)
    changes, (request, _, _, done, _) = row["lines"][0]["changes"], script(world, row)
    both = [done, world.say(f"{done} in the table", f"表里{done}")]
    reader = Fake({"sounds": ["natural"] * 2}, {"verdict": "right"}, {"tells": "nothing", "verdict": "like"}, {"verdict": "right"}, {"tells": "x", "verdict": "done"})
    assert asks.told_at_the_end(world, changes, request, Fake({"said": both}), reader, random.Random(1), []) == both[1]


def test_nobody_calls_the_computer_by_their_own_name(world):
    name = world.people["me"]["name"]
    family = name.split()[-1] if world.lang == "en" else name[0]
    for said in (world.say(f"{name}, open the mail", f"{name}，打开邮件"), world.say(f"Mr. {family}, open the mail", f"{family}老师，打开邮件"), world.say("Move it to the 11th", "改到11号"), world.say("$Open the mail", "$打开邮件")):
        with pytest.raises(Bad):
            plain(world, said)
    said = world.say(f"Open the mail to {name}", f"打开给{name}的邮件")
    assert plain(world, said) == said


def test_a_request_that_gives_away_what_is_meant_is_not_taken(world):
    row = cell(world)
    request, *_ = script(world, row)
    told = f"{request} {heads(world, row)[0]}"
    with pytest.raises(Bad) as problem:
        asks.asked(world, row, Fake({"request": told}), Fake(), random.Random(1), [])
    assert asks.SAY[world.lang]["gives_away"] in str(problem.value)


def test_two_people_get_the_same_name(world, tmp_path):
    folder = shutil.copytree(world.folder, tmp_path / world.name)
    # Nobody asks for a mail whose subject is a question, because the question of the computer would sound like two.
    mail = (folder / "mail.json").read_text(encoding="utf-8")
    (folder / "mail.json").write_text(re.sub("[?？]", "", mail), encoding="utf-8")
    w = asks.contents(asks.namesakes(folder, tmp_path / "copies", random.Random(1)))
    found = asks.gaps(w, random.Random(1))
    assert found and all(gap.what == "mail" and len({w.mails[c["args"]["mails"][0]]["from"]["email"] for c in gap.wishes}) == len(gap.wishes) for gap in found)


@pytest.mark.parametrize("by_port", [False, True])
def test_a_model_is_asked_over_a_socket_or_a_port(tmp_path, by_port):
    asked = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            asked.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            answer = json.dumps({"choices": [{"finish_reason": "stop", "message": {"content": '{"a": 1}'}}]}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(answer)))
            self.end_headers()
            self.wfile.write(answer)

        def log_message(self, *_):
            pass

    class Unix(ThreadingHTTPServer):
        address_family = socket.AF_UNIX

        def server_bind(self):
            self.socket.bind(self.server_address)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler) if by_port else Unix(str(tmp_path / "qwen3.6.sock"), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        model = Model(f"{server.server_address[1]}/qwen/qwen3.6", priority=3) if by_port else Model(tmp_path / "qwen3.6.sock")
        assert model.ask("a", "b", {}, temperature=0, seed=1) == {"a": 1}
    finally:
        server.shutdown()
        server.server_close()
    assert asked[0]["model"] == ("qwen/qwen3.6" if by_port else "qwen3.6") and asked[0].get("priority") == (3 if by_port else None)


def test_contents_that_are_kept_for_exams_are_left_out(tmp_path):
    assert asks.left_out(tmp_path) == set()
    (tmp_path / "exam.txt").write_text("en008\nzh012\n", encoding="utf-8")
    assert asks.left_out(tmp_path) == {"en008", "zh012"}
    for name, about in (("en001-no-mail", {"lacks": ["mail", "n1"]}), ("en001-no-more", {}), ("en002", {"lacks": []})):
        (tmp_path / name).mkdir()
        (tmp_path / name / "world.json").write_text(json.dumps(about), encoding="utf-8")
    assert asks.left_out(tmp_path) == {"en008", "zh012", "en001-no-mail"}
