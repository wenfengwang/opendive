import json
import random
import shutil
from collections import Counter
from datetime import date, timedelta

import pytest
from test_task_maker import world  # noqa: F401
from test_task_maker_absent import Script, full  # noqa: F401

from task_maker import absent, asks, further
from task_maker.operations import OPERATIONS
from task_maker.tasks import merged
from task_maker.world import World


def finished(w: World, op: str, said: str, **args) -> dict:
    changes = [{"op": op, "args": args, "route": OPERATIONS[op].routes(w, **args)[0]}]
    return {"id": f"{op} {sorted(args.items())}", "contents": w.name, "lang": w.lang, "changes": changes, "goal": merged(w, changes), "request": said}


def only_mail(w: World) -> tuple[str, str]:
    """A mail of somebody who has written no other one, and the name."""
    count = Counter(m["from"]["name"] for m in w.mails.values())
    return next((i, m["from"]["name"]) for i, m in w.mails.items() if m["folder"] == "inbox" and count[m["from"]["name"]] == 1 and i not in absent.told(w))


def ways(w: World, row: dict, tries: int = 30, *more) -> list[further.Way]:
    find = getattr(further, further.SORT[row["changes"][0]["op"]])
    return [way for at in further.FOUND_AT for n in range(tries) if (way := find(w, row, at, random.Random(n), *more))]


def put(w: World, way: further.Way, name: str) -> World:
    return World(absent.altered(w.folder, name, way.edit))


@pytest.fixture(scope="module")
def rows(full):  # noqa: F811
    i, who = only_mail(full)
    e, title = "e_sync", full.events["e_sync"]["title"]
    (sheet, table), p = next(iter(full.sheets.items())), full.products["p_bl_mixo"]
    say, kind = full.say, full.kind("p_bl_mixo")
    return {
        "mail": finished(full, "mail_open", say(f"Open the mail from {who}", f"打开{who}发来的邮件"), mail=i),
        "event": finished(full, "event_open", say(f"Open the event {title}", f"打开{title}那个日程"), event=e),
        "cell": finished(full, "cell", say(f"Change the {table['B1']} of {table['A3']} to nine", f"把{table['A3']}的{table['B1']}改成九"), sheet=sheet, cell="B3", value="9"),
        "product": finished(full, "product_open", say(f"Show me the {p['brand']} {kind}", f"看看{p['brand']}{kind}"), product="p_bl_mixo"),
    }


def test_only_finished_requests_with_one_change_are_used(rows):
    row = rows["mail"]
    assert further.simple(row) and not further.simple(row | {"changes": row["changes"] * 2}) and not further.simple(row | {"asks": {}}) and not further.simple(row | {"lines": [{}]})
    assert not further.simple(row | {"changes": [{"op": "chat_send", "args": {}}]})


def test_a_mail_is_only_in_the_last_place(full, rows):  # noqa: F811
    row, i = rows["mail"], rows["mail"]["changes"][0]["args"]["mail"]
    some = ways(full, row)
    assert {len(way.looks) for way in some} == {2, 3, 4}
    for n, way in enumerate(some[::5]):
        folder = put(full, way, f"mail{n}").mails[i]["folder"]
        assert folder in absent.folders(way.looks[-1:]) and folder not in absent.folders(way.looks[:-1]) and way.target == (f"mail.row_{i}",)
        order = [further.ORDER["search" if name == "mail.search" else what] for name, what in way.looks]
        assert order == sorted(order) and ("spam" in absent.folders(way.looks) or "trash" in absent.folders(way.looks) or folder == "archive")
        if way.thing:
            assert absent.folders(way.looks) == {*further.FOLDERS[full.lang]} and "mail.search" in {name for name, _ in way.looks} and way.thing.gone == ("mail", i)


@pytest.mark.parametrize("en, zh", [("Open the latest mail from {}", "打开{}最新的邮件"), ("Open the mail from {} in the archive", "打开归档里{}的邮件"), ("Open that mail about the bill", "打开那封账单的邮件")])
def test_a_request_that_says_where_the_mail_is_stays_as_it_is(full, rows, en, zh):  # noqa: F811
    _, who = only_mail(full)
    assert ways(full, rows["mail"], 5) and not ways(full, rows["mail"] | {"request": full.say(en, zh).format(who)}, 5)


def test_nobody_looks_for_a_mail_where_it_is_to_go(full):  # noqa: F811
    i, who = only_mail(full)
    to_go = lambda to: ways(full, finished(full, "mail_move", full.say(f"Move the mail from {who} there", f"把{who}的邮件移过去"), mails=[i], to=to))
    for to in ("trash", "spam"):
        some = to_go(to)
        assert some and not any(to in what for way in some for name, *what in way.looks if name == "mail.folder") and all(put(full, way, f"{to}{n}").mails[i]["folder"] != to for n, way in enumerate(some[:6]))
    # A mail that is in the archive already would need nothing, and the computer doesn't look there.
    assert not to_go("archive")


def test_a_table_is_the_last_of_several(full, rows):  # noqa: F811
    row, sheet = rows["cell"], rows["cell"]["changes"][0]["args"]["sheet"]
    tables = [(full.say(f"Stock {n}", f"库存{n}"), {"A1": full.say("Thing", "东西"), "B1": full.say("Count", "数量"), "A2": f"x{n}", "B2": "3"}) for n in range(4)]
    some = ways(full, row, 4, tables)
    assert {len(way.looks) for way in some} == {2, 3, 4}
    label = full.sheets[sheet]["A3"]
    for n, way in enumerate(some[::3]):
        w = put(full, way, f"cell{n}")
        assert [*w.sheets] == [name for _, name in way.looks] and way.looks[-1][1] == sheet and w.sheets[sheet] == full.sheets[sheet]
        assert not any(label in cells.values() for name, cells in w.sheets.items() if name != sheet)
        assert bool(way.thing) == (len(way.looks) == further.TABS)
        facts = json.loads((w.folder / "facts.json").read_text(encoding="utf-8"))
        assert facts["sheet.tabs"] == [*w.sheets] and all(facts[f"sheet.{name}.{ref}"] == v for name, cells in w.sheets.items() for ref, v in w.values(cells).items())
    assert not ways(full, row | {"request": f"{row['request']} {sheet}"}, 2, tables)


def test_an_event_comes_some_weeks_later(full, rows):  # noqa: F811
    row, i = rows["event"], rows["event"]["changes"][0]["args"]["event"]
    monday = full.today - timedelta(days=full.today.weekday())
    some = ways(full, row)
    assert {way.looks[-1][0] for way in some} == {"calendar.week", "calendar.search"}
    for n, way in enumerate(some[::6]):
        e = put(full, way, f"event{n}").events[i]
        week = (date.fromisoformat(e["date"]) - monday).days // 7
        shown = [(date.fromisoformat(what) - monday).days // 7 for name, what in way.looks if name == "calendar.week"]
        assert shown == [*range(len(shown))] and (week == shown[-1] if way.looks[-1][0] == "calendar.week" else week not in shown and absent.mentions(row["request"], way.looks[-1][1]))
        assert (e["start"], e["end"], e["title"]) == tuple(full.events[i][x] for x in ("start", "end", "title"))
    assert not ways(full, row | {"request": full.say("Open the event next week", "打开下周那个日程")}, 3)


def test_the_calendar_does_not_end_before_the_event(full, rows):  # noqa: F811
    i, monday = rows["event"]["changes"][0]["args"]["event"], full.today - timedelta(days=full.today.weekday())
    weeks = set()
    for way in ways(full, rows["event"]):
        event, facts = {"id": i}, {}
        way.edit({"calendar": {"events": [event]}, "facts": facts})
        weeks.add((date.fromisoformat(event["date"]) - monday).days // 7)
    assert weeks == {1, 2, 3}


def test_a_product_is_found_by_its_brand_only(full, rows):  # noqa: F811
    row, i = rows["product"], rows["product"]["changes"][0]["args"]["product"]
    some = ways(full, row)
    assert {len(way.looks) for way in some} == {2, 3}
    for n, way in enumerate(some[::7]):
        words = put(full, way, f"product{n}").products[i]["keywords"]
        finds = lambda typed: typed in words or all(x in words for x in typed.split())
        assert [finds(what) for _, what in way.looks] == [False] * (len(way.looks) - 1) + [True]
        assert all(absent.mentions(row["request"], x) for _, what in way.looks for x in what.split() if full.lang == "en")


def test_a_setting_is_taken_if_people_would_first_look_on_another_page(full):  # noqa: F811
    row = finished(full, "setting", full.say("Make everything dark", "换成深色"), name="appearance", value="dark")
    page = full.controls["appearance"].page
    others = [x for x in further.PAGES if x != page][:3]
    assert further.setting(full, row, 2, random.Random(1), [page, *others]) is None
    ways = {at: further.setting(full, row, at, random.Random(1), [*others[: at - 1], page, *others[at - 1 :]]) for at in (2, 3, 4)}
    assert all(way is None or [x[1] for x in way.looks][-1] == page and len(way.looks) == at for at, way in ways.items()) and any(ways.values())


def test_as_many_at_each_place_and_no_request_twice(full):  # noqa: F811
    sorts = {"mail_open": "mail", "cell": "cell"}
    pool = [(at, full.folder, {"id": f"{op}{n}", "request": f"{op}{n}", "lang": full.lang, "changes": [{"op": op}]}, None) for op in sorts for n in range(30) for at in further.FOUND_AT]
    picked = further.pick(pool, 24, random.Random(1), further.SHARES)
    assert Counter(at for at, *_ in picked) == {2: 8, 3: 8, 4: 8} and len({row["request"] for _, _, row, _ in picked}) == 24
    assert {op: sum(row["changes"][0]["op"] == op for _, _, row, _ in picked) for op in sorts} == {"mail_open": 15, "cell": 9}


def test_the_thing_is_nowhere_in_the_second_task(full, rows, tmp_path, capsys):  # noqa: F811
    shutil.copytree(full.folder, tmp_path / "worlds" / full.name)
    _, who = only_mail(full)
    said = lambda user, fields: [full.say(f"There's no mail from {who} anywhere in your mail.", f"整个邮箱都找过了，没有{who}发来的邮件。")] * 5
    writer = Script(said=said)
    reader = Script(verdicts=lambda user, fields: ["right"] * fields["verdicts"]["minItems"], sounds=lambda user, fields: {"sounds": ["natural"] * fields["sounds"].get("minItems", 1)})
    # The same request about a thing only comes once, so it has to be said in several ways.
    some = [rows["mail"] | {"id": f"m{n}", "request": rows["mail"]["request"] + "." * n} for n in range(24)]
    (tmp_path / "tasks.jsonl").write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in some), encoding="utf-8")
    further.make(tmp_path / "worlds", [tmp_path / "tasks.jsonl"], tmp_path / "a.jsonl", 24, 3, writer, reader, 4, 1, {})
    out = {r["id"]: r for r in map(json.loads, (tmp_path / "a.jsonl").read_text(encoding="utf-8").splitlines())}
    found, gone = [r for r in out.values() if "asks" not in r], [r for r in out.values() if "asks" in r]
    assert Counter(len(r["looks"]["places"]) for r in found) == {2: 8, 3: 8, 4: 8} and all(r["looks"]["wrong"] == 1 and r["use"] == "training" for r in found) and gone
    for r in gone:
        twin, left = out[r["twin"]], World(tmp_path / "worlds" / r["contents"])
        assert (r["request"], r["start"], r["looks"]["places"]) == (twin["request"], twin["start"], twin["looks"]["places"]) and len(twin["looks"]["places"]) == 4
        assert r["asks"]["what"] == absent.CANNOT and r["changes"] == r["lines"] == r["looks"]["target"] == [] and who not in {m["from"]["name"] for m in left.mails.values()}
        assert World(tmp_path / "worlds" / twin["contents"]).mails[twin["changes"][0]["args"]["mail"]]["from"]["name"] == who
    assert {r["contents"] for r in out.values()} <= asks.left_out(tmp_path / "worlds") and "nowhere" in capsys.readouterr().out
