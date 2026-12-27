import dataclasses
import json
import random
import shutil
from collections import Counter
from datetime import date

import pytest
from test_task_maker import world  # noqa: F401
from test_task_maker_absent import Script, full  # noqa: F401

from closed_loop.tasks_world import calendar as cal
from task_maker import absent, asks, details, spoken
from task_maker.contents import Bad
from task_maker.details import Detail
from task_maker.make import Picker
from task_maker.tasks import merged
from task_maker.world import World

TODAY = date(2026, 12, 16)
MONTH = {"en": Detail("month", (("October",),), (("September",),), str), "zh": Detail("month", (("十月",),), (("九月",),), str)}


@pytest.fixture(scope="module")
def some(full):  # noqa: F811
    """Everything in these contents that has a detail."""
    return details.everything(full, random.Random(1), [*Picker(full, 1).held])


def copy_with(w: World, f: details.Found) -> World:
    return asks.contents(details.altered(w.folder, f"and-{f.name}", lambda parts: (f.edit(parts), parts["world"].update(also=f.name))[-1]))


@pytest.mark.parametrize("kind, lang, title, said", [
    ("month", "en", "Statement for October", "October"), ("month", "en", "Oct invoice", "October"), ("month", "zh", "十月账单", "十月"), ("month", "zh", "您的10月账单", "十月"),
    ("weekday", "en", "Dinner on Thursday?", "Thursday"), ("weekday", "zh", "周四一起吃晚饭？", "星期四"),
    ("day", "en", "Concert on Saturday, December 12", "December twelfth"), ("day", "zh", "12月12日周六的音乐会", "十二月十二号"),
    ("quarter", "en", "Q4 report?", "fourth quarter"), ("quarter", "zh", "第四季度报告", "第四季度"),
    ("year", "en", "Budget 2026", "twenty twenty-six"), ("year", "zh", "2026预算", "二零二六"),
    ("version", "en", "Contract v2", "version two"), ("version", "zh", "合同第二版", "第二版"),
    ("number", "en", "Keys for room 12", "room twelve"), ("number", "zh", "第三期简报", "第三期"),
    ("city", "en", "Trip to Boston", "Boston"), ("city", "zh", "去苏州出差", "苏州"),
])
def test_the_other_detail_takes_the_place_of_the_one_in_the_title(kind, lang, title, said):
    find = getattr(details, kind)
    d = find(title, lang, random.Random(1), TODAY)
    assert said in d.here[0] and said not in d.asked[0] and d.what == kind
    # Whoever reads the new title finds the other one in it. In a date, the day of the week goes with it.
    assert find(d.put(title), lang, random.Random(2), TODAY).here == d.asked


@pytest.mark.parametrize("kind, lang, title", [
    ("month", "en", "October and November"), ("month", "en", "October 12"), ("weekday", "en", "Friday, March 3rd"), ("weekday", "zh", "周五3号"), ("day", "en", "Sunday, December 12"),
    ("year", "en", "INV-2026-11"), ("version", "en", "Release v1.2"), ("city", "en", "From Boston to Denver"), ("city", "en", "Your Boston Globe Order"), ("number", "en", "Room 12.30"),
])
def test_a_title_without_exactly_one_such_detail_is_left_alone(kind, lang, title):
    assert getattr(details, kind)(title, lang, random.Random(1), TODAY) is None


@pytest.mark.parametrize("ways, said, lang, count", [
    (("two",), "the cable in size thirty-two", "en", 0), (("thirty-two",), "the cable in size thirty-two", "en", 1), (("two",), "two of them, the two inch one", "en", 2), (("二",), "二十寸的那个", "zh", 0), (("二十",), "二十寸的那个", "zh", 1),
])
def test_a_part_of_a_longer_number_does_not_say_it(ways, said, lang, count):
    assert len(details.places(ways, said, lang)) == count


def test_the_same_request_with_the_detail_that_is_there():
    assert details.swapped("Open a September statement for me", MONTH["en"], "en") == ("Open an October statement for me", "September", "October")
    assert details.swapped("打开九月的账单", MONTH["zh"], "zh") == ("打开十月的账单", "九月", "十月")
    assert details.swapped("Open the statement", MONTH["en"], "en") is None
    assert details.swapped("Open the September statement, yes, September", MONTH["en"], "en") is None


def test_numbers_in_a_title_are_words():
    assert details.aloud("Orders for May 3, room 12, Q3 and 4K", "en") == "Orders for May third, room twelve, Q3 and 4K"
    assert details.aloud("12份合同，A4纸", "zh") == "十二份合同，A4纸"


def test_the_copy_has_both_and_the_first_screen_does_not_show_the_second_one(full, some):  # noqa: F811
    before = {path.stem: path.read_text(encoding="utf-8") for path in full.folder.glob("*.json")}
    count = Counter(f.sort for f in some)
    assert {*count} >= {"mail", "event", "product"}
    for sort in count:
        for f in [x for x in some if x.sort == sort][:4]:
            w = copy_with(full, f)
            goal, other = merged(w, [f.second]), merged(full, [f.change])
            assert goal and other and w.about["also"] == f.name and w.name in asks.left_out(full.folder.parent)
            if sort in ("mail", "event", "product"):
                things = {"mail": "mails", "event": "events", "product": "products"}[sort]
                (new,) = getattr(w, things).keys() - getattr(full, things).keys()
                assert getattr(w, things)[new[:-1]] == getattr(full, things)[new[:-1]] and new.endswith("b")
            rng = random.Random(f.name)
            for _ in range(5):
                assert not details.visible(w, f, details.first_screen(w, Picker(full, 1), f, rng))
    assert {path.stem: path.read_text(encoding="utf-8") for path in full.folder.glob("*.json")} == before


def test_the_computer_looks_in_every_place_that_there_is_before_it_asks(full, some):  # noqa: F811
    for f in some[:80]:
        w = copy_with(full, f)
        said = asks.note(w, f.second)
        where = details.looks(w, f, said, random.Random(1))
        if where is None:
            continue
        names = [name for name, *_ in where]
        assert all(name in absent.SAY[full.lang]["where"] for name in names) and absent.where(w, where)
        assert all(absent.mentions(said, x) for name, *what in where for x in what if name.endswith(".search"))
        match f.sort:
            case "mail":
                assert names[:2] == ["mail.folder", "mail.search"] and {what for _, what in where[2:]} == {"spam", "trash"} - {f.second["args"].get("to")}
            case "event":
                assert names[-1] == "calendar.search" or len(names) == 1 and where[0][1] == cal.monday(f.lists[0][1])
            case "product":
                assert names == ["shop.search"] * len(names) and len({x for _, x in where}) == len(where)


def test_the_place_of_the_second_thing_says_nothing(full):  # noqa: F811
    above, seen, first = Counter(), set(), full.now.isoformat(timespec="minutes")
    for n in range(12):
        for f in details.mails(full, random.Random(n)):
            parts = {"mail": {"messages": [dict(m) for m in full.mails.values()]}, "facts": {}}
            f.edit(parts)
            time = {m["id"]: m["time"] for m in parts["mail"]["messages"]}
            new = details.mail_of(f.second)
            folder = parts["mail"]["messages"][-1]["folder"]
            rest = sorted((full.mails[i]["time"] for i in details.in_folder(full, folder)), reverse=True)
            assert time[new] not in rest and time[new] < first
            above[folder, time[new] > time[new[:-1]]] += 1
            seen.add((folder, sum(x > time[new] for x in rest)))
    assert {k for k, count in above.items() if count > 20} == {(folder, x) for folder in ("inbox", "archive") for x in (True, False)}
    # There is no room between two mails that came in the same minute.
    places = {n for folder, n in seen if folder == "inbox"}
    assert len(places) > 10 and min(places) < 3 and max(places) == len(full.inbox)
    at = [sum(full.mails[i]["time"] > details.arrival(full, full.inbox, random.Random(n), 12) for i in full.inbox) for n in range(60)]
    assert min(at) == min(12, len(full.inbox)) and max(at) == len(full.inbox)
    orders = set()
    for n in range(8):
        f = next(f for f in details.products(full, random.Random(n)))
        parts = json.loads((full.folder / "shop.json").read_text(encoding="utf-8"))
        before = [p["id"] for p in parts["products"]]
        f.edit({"shop": parts})
        i, now = f.change["args"]["product"], [p["id"] for p in parts["products"]]
        assert [x for x in now if x != i + "b"] == before and abs(now.index(i) - now.index(i + "b")) == 1
        orders.add(now.index(i) < now.index(i + "b"))
    assert orders == {True, False}


@pytest.mark.parametrize("en, zh, fine", [
    ("There's no {0} mail, only the {1} one. Is that it?", "没有{0}那封，只有{1}的，删那封吗？", True), ("There's no {0} mail, only the {1} one. Do you want that one?", "没有{0}那封，只有{1}的，用那个行吗？", False),
    ("There's no {0} mail, only the {1} one. Should I delete that?", "没有{0}那封，只有{1}的，要删那个吗？", True), ("There's no {0} mail, only the {1} one. Shall I take it?", "没有{0}那封，只有{1}的，要这封吗？", False),
])
def test_nobody_takes_a_mail_that_is_to_be_deleted(full, some, en, zh, fine):  # noqa: F811
    f = next(x for x in some if x.sort == "mail" and x.detail.what == "month" and x.change["op"] == "mail_open")
    delete = lambda change: change | {"op": "mail_move", "args": {"mails": [change["args"]["mail"]], "to": "trash"}}
    asked, here = f.detail.asked[0][0], f.detail.here[0][0]
    thing = details.described(full, copy_with(full, f), dataclasses.replace(f, change=delete(f.change), second=delete(f.second)), asked, here)
    said = full.say(en, zh).format(asked, here)
    check = lambda: absent.fitting(full, thing, [["mail.folder", "inbox"], ["mail.search", asked]], said, said)
    if fine:
        assert check() == said
    else:
        with pytest.raises(Bad) as problem:
            check()
        assert absent.SAY[full.lang]["deletes"] in str(problem.value)


def test_nobody_looks_in_the_inbox_for_a_mail_that_is_to_go_back_there(full, some):  # noqa: F811
    i = next(f.change["args"]["mail"] for f in some if f.sort == "mail" and f.change["op"] == "mail_open")
    left = asks.contents(absent.altered(full.folder, "archived", lambda parts: next(m for m in parts["mail"]["messages"] if m["id"] == i).update(folder="archive")))
    f = next(f for f in details.mails(left, random.Random(1)) if f.change["args"].get("to") == "inbox")
    w, rng = copy_with(left, f), random.Random(1)
    where = details.looks(w, f, asks.note(w, f.second), rng)
    assert where[0] == ["mail.folder", "archive"] and details.first_is_wrong(w, f.second, where) == {} and details.first_is_wrong(w, f.second, [["mail.folder", "inbox"]]) == {"wrong": 1}
    starts = [details.first_screen(w, Picker(left, n), f, rng) for n in range(40)]
    assert not any("mailfolder" in start for start in starts) and any(start["app"] == "mail" for start in starts)


def test_the_computer_hears_of_a_missing_event_only_what_the_person_has_said(full, some):  # noqa: F811
    for f in [x for x in some if x.sort == "event"][:20]:
        asked, here = f.detail.asked[0][0], f.detail.here[0][0]
        thing = details.described(full, copy_with(full, f), f, asked, here)
        e = full.events[f.change["args"]["event"]]
        assert asked in thing.name and spoken.time(e["start"], full.lang) not in thing.name.replace(asked, "") and thing.words == asked and here in thing.apart[0]


@pytest.mark.parametrize("takes", [True, False])
def test_one_screen_and_only_one_of_the_tasks_asks(full, some, monkeypatch, takes):  # noqa: F811
    f = next(x for x in some if x.sort == "mail" and x.detail.what == "month" and x.change["op"] == "mail_open")
    w, (here, other), who = copy_with(full, f), (f.detail.here[0][0], f.detail.asked[0][0]), full.mails[f.change["args"]["mail"]]["from"]["name"]
    said, right = (full.say(f"Please open the {x} statement from {who}", f"帮我打开{who}{x}的账单") for x in (other, here))
    answer = full.say(f"Yes, take the {here} one.", f"对，用{here}那封") if takes else full.say("No, leave it then.", "不对，那算了")
    many = lambda value: lambda user, fields: {next(iter(fields)): [value] * fields[next(iter(fields))]["minItems"]}
    did = lambda change: {"sounds": "clear", "changes": [{"op": change["op"], **change["args"]}] if change else []}
    writer = Script(request=said, answer=answer, said=[full.say(f"There's no {other} statement, only the {here} one. Is that all right?", f"没有{other}的账单，只有{here}的，用那个行吗？")] * 5)
    reader = Script(changes=lambda user, fields: did(f.change if takes else None) if answer in user else did(f.second if said in user else f.change), content="yes",
                    fits=lambda user, fields: {"sounds": "clear", "fits": ["no"] * fields["fits"]["minItems"]}, verdicts=many("right"), sounds=many("natural"), next="stop")
    monkeypatch.setattr(details, "SAME", 0)
    monkeypatch.setattr(absent, "ENDS", 0)
    monkeypatch.setattr(absent, "TAKES_ANOTHER", int(takes))
    asked, there, same, *away = details.three(asks.contents(full.folder), w, f, "a", 1, writer, reader)
    assert (asked["request"], there["request"], same["request"]) == (said, said, right) and asked["start"] == there["start"] == same["start"]
    assert (asked["contents"], there["contents"], same["contents"]) == (full.name, w.name, full.name)
    assert asked["asks"]["what"] == absent.ABSENT and asked["changes"] == [] and [x["text"] for x in asked["lines"]] == [answer]
    assert [c["args"] for c in asked["lines"][0]["changes"]] == ([f.change["args"]] if takes else []) and [c["args"] for c in same["changes"]] == [f.change["args"]]
    assert [c["args"] for c in there["changes"]] == [f.second["args"]] and "asks" not in there and "looks" not in same
    places = asked["looks"]["places"]
    new = f.target[0].removeprefix("mail.row_")
    assert asked["looks"] == {"places": places, "target": [*f.target]} and there["looks"] == asked["looks"] | ({"wrong": 1} if w.mails[new]["folder"] == "archive" else {}) and places[:2] == [["mail.folder", "inbox"], ["mail.search", who]] and {x for _, x in places[2:]} == {"spam", "trash"}
    assert [r["twin"] for r in (there, same, *away)] == ["a"] * 4 and [r["id"] for r in (asked, there, same, *away)] == ["a", "a-there", "a-right", *(f"a-{x}" for _, x in places[2:])]
    # In the other two, the first two places show only what is much like it.
    for r, (_, folder) in zip(away, places[2:]):
        far = World(full.folder.parent / r["contents"])
        assert (r["request"], r["start"], r["looks"]["places"], r["looks"]["wrong"]) == (said, asked["start"], places, 1) and far.name in asks.left_out(full.folder.parent)
        assert far.mails == w.mails | {new: w.mails[new] | {"folder": folder, "time": far.mails[new]["time"]}} and merged(far, r["changes"]) == r["goal"]


def test_every_task_ends_up_in_one_of_the_two_files(full, tmp_path, capsys):  # noqa: F811
    """Both models say too little here, so nothing can be used."""
    shutil.copytree(full.folder, tmp_path / "worlds" / full.name)
    writer, reader = Script(request=full.say("Please do it", "帮我弄一下")), Script(changes={"sounds": "clear", "changes": []}, content="no", sounds="odd")
    details.make(tmp_path / "worlds", tmp_path / "a.jsonl", 12, writer, reader, 4, 1, {})
    dropped = [json.loads(line) for line in (tmp_path / "a.dropped.jsonl").read_text(encoding="utf-8").splitlines()]
    assert (tmp_path / "a.jsonl").read_text(encoding="utf-8") == ""
    assert len(dropped) >= 6 and all(row["tries"] and row["use"] == "training" and row["detail"] in details.SHARES for row in dropped)
    assert "month, dropped: " in capsys.readouterr().out


def test_every_detail_gets_its_share_and_nothing_comes_twice(full):  # noqa: F811
    picked = details.pick([full.folder], 20, 1, details.SHARES)
    names = [(f.name, json.dumps(f.second, sort_keys=True, ensure_ascii=False)) for _, f in picked]
    count = Counter(f.detail.what for _, f in picked)
    assert len({*names}) == len(names) and len(picked) <= 20 and all(n <= round(20 * details.SHARES[what] / sum(details.SHARES.values())) for what, n in count.items())


def test_a_request_that_says_the_detail_in_another_way_is_no_pair(full, some, monkeypatch):  # noqa: F811
    f = next(x for x in some if x.sort == "mail" and x.detail.what == "month" and x.change["op"] == "mail_open")
    w, who = copy_with(full, f), full.mails[f.change["args"]["mail"]]["from"]["name"]
    monkeypatch.setattr(details, "whole_request", lambda w, row, *_: row | {"request": full.say(f"Open the old statement from {who}", f"打开{who}以前的账单"), "tries": []})
    with pytest.raises(Bad) as problem:
        details.written(full, w, f, "a", {"app": "mail"}, None, None, random.Random(1), [])
    assert details.SAY[full.lang]["says_it_once"].partition("{")[0] in str(problem.value)
