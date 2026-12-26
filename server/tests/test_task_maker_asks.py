import json
import random
import re
import shutil
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from test_task_maker import Fake, world  # noqa: F401

from task_maker import asks, spoken  # noqa: E402
from task_maker.asks import DETAILS, MOST_NAMED, WHICH, Gap, wish  # noqa: E402
from task_maker.contents import Bad  # noqa: E402
from task_maker.kinds import kinds  # noqa: E402
from task_maker.make import Picker  # noqa: E402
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


def cell(w, **more) -> dict:
    """Somebody names a row that has several numbers."""
    sheet, cells = next(iter(w.sheets.items()))
    refs = next(iter(asks.numbers_of(cells).values()))[:3]
    apart = tuple(w.say(f'the column "{asks.whole(cells[f"{ref[0]}1"])}", now {cells[ref]}', f"“{cells[f'{ref[0]}1']}”这一列，现在是{cells[ref]}") for ref in refs)
    wishes = [wish("cell", sheet=sheet, cell=ref, value="77") for ref in refs]
    return {"id": "a", "contents": w.name, "changes": [], "lines": [{"kind": "answer", "changes": [wishes[0]], "goal": merged(w, [wishes[0]])}],
            "asks": {"what": "cell", "names": "", "apart": [*apart], "places": [*refs], "others": wishes[1:], "broken off": False} | more}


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
    assert sorted(map(told.index, names)) == [*map(told.index, names)]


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
    case = {"request": "Archive the mail from Ann", "open": "which mail is meant", "answer": "The first one"}
    reader = Fake({"case 1": "right", "case 2": "guess", "case 3": "guess", "case 4": "other"})
    said = "Which one?", "The one about lunch or the one about the car?", "The one about lunch?", "How many of them?"
    assert asks.asks_right(reader, [case | {"question": question} for question in said]) == ["right", "right", "guess", "other"]
    assert all(question in reader.asked[0] for question in said)


def test_more_than_three_things_are_not_named(world):
    apart = world.say(["red", "green", "blue", "yellow"], ["红色", "绿色", "蓝色", "黄色"])
    row = {"asks": {"what": "color", "names": "", "apart": apart, "places": [0, 1, 2, 3]}}
    assert asks.question(world, row, "x", world.say("Which color do you want?", "要什么颜色？"))
    with pytest.raises(Bad):
        asks.question(world, row, "x", world.say("Red, green, blue or yellow?", "红色、绿色、蓝色还是黄色？"))
    assert not any(color in asks.ask_for(world, row, "x") for color in apart)


@pytest.mark.parametrize("what, said, why", [
    ("value", {"en": "Change the number to something else", "zh": "给我换个数"}, "hints"),
    ("value", {"en": "What is the number for the rent?", "zh": "房租那一栏是多少"}, "no_request"),
    ("value", {"en": "Because we moved, change the rent", "zh": "因为搬家了，把房租改一下"}, "reason"),
    ("setting", {"en": "Make the screen a bit brighter", "zh": "屏幕调亮一点"}, "relative"),
    ("cart", {"en": "Take one of the things out", "zh": "拿掉一样东西"}, "no_cart"),
])
def test_what_a_request_may_not_be(world, monkeypatch, what, said, why):
    monkeypatch.setattr(asks, "gives_away", lambda *_: False)
    row = {"asks": {"what": what, "names": "", "apart": []}, "lines": [{"changes": [wish("cell", value="7")]}]}
    assert asks.unfit(world, row, said[world.lang]) == why
    assert asks.unfit(world, row, world.say("Change the rent in the shopping cart", "把购物车里的房租改一下")) == ""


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
            "mail_label": {"mails": [mail], "label": next(x for x in w.labels if x not in w.mails[mail]["labels"]), "on": True}, "cart": {"product": next(i for i in w.products if i not in w.cart), "color": "", "size": 0, "count": 1}}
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
    ("mail_label", {"en": "I changed the label of the mail", "zh": "邮件的标签换成新的了"}, "one_more_label"),
    ("mail_label", {"en": "The mail has the new label", "zh": "邮件加上新标签了"}, ""),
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


def test_only_wordings_that_people_use_are_taken(world):
    if world.lang == "zh":
        said = ["需要添加的标签是？", "请指定标签", "加什么标签？", "标签？", "加哪个标签？"]
    else:
        said = ["Which label is to be added?", "Which label is meant?", "Which label do you want?", "Label?", "What label should I use?"]
    row = {"asks": {"what": "label", "names": "", "apart": [], "places": []}}
    writer = Fake({"said": said})
    good = asks.wordings(world, writer, random.Random(1), "", "", [], lambda x: asks.question(world, row, "x", x))
    assert not {*said[:2]} & {*good} and said[2] in good
    reader = Fake({"sounds": ["natural"] + ["clipped"] * (len(good) - 1)})
    assert asks.natural(reader, "question", "x", good) == good[:1]
    assert all(f"{n}. {x}" in reader.asked[0] for n, x in enumerate(good, 1))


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


def test_a_dialogue_is_kept_once_both_sides_agree_about_what_is_meant(world):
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
    reader = Reader(good, right, other, good, right, understood, good, {"verdict": "right"})
    out = asks.finish(world, row, writer, reader)
    assert (out["request"], out["asks"]["question"], out["lines"][0]["text"], out["done"]) == (request, question, answer, done)
    assert len(out["tries"]) == 1 and "was understood as" in out["tries"][0] and "was understood as" in writer.asked[3]
    # Neither the request nor the question comes from somebody who knows what is meant.
    first = asks.plainly(world, row["lines"][0]["changes"][-1])
    assert first not in writer.asked[0] and first not in writer.asked[1] and row["asks"]["apart"][0] in writer.asked[2]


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
