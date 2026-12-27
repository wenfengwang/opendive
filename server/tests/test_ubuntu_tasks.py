import ast
import contextlib
import csv
import importlib
import io
import json
import os
import pickle
import random
import re
import shutil
import sys
import tempfile
import time
import zipfile
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

TOOLS = Path(__file__).parents[1] / "tools"
sys.path.insert(0, str(TOOLS))

from closed_loop.apps import Ubuntu  # noqa: E402
from desktops import dock  # noqa: E402
from desktops.desktop import CutOff, Desktop, podman  # noqa: E402
from task_maker.model import Model  # noqa: E402
from task_pool import pool  # noqa: E402
from ubuntu_tasks import browsing, colors, compare, contents, desk, docks, either, files, formulas, functions, home, keep, make, switches, terminal, turns, whole_texts  # noqa: E402

container = pytest.mark.container
KEPT_OUT = {"scalc": {"Italic"}, "swriter": {"Italic"}, "simpress": {"Italic"}}
FIRST = {"en": ("North", "South", "West", "East", "Old", "New", "Upper", "Lower"), "zh": ("城北", "城南", "城西", "城东", "老街", "新区", "上河", "下河")}
SECOND = {"en": ("Mill", "Farm", "Bakery", "Garage", "Dairy", "Nursery", "Smithy"), "zh": ("磨坊", "农场", "面包房", "修车行", "奶站", "苗圃", "铁匠铺")}
SAID = {
    "en": {
        "me": "Ada Moss", "job": "buyer", "orders": "supplier orders", "tab": "Orders", "who": "Supplier", "crates": "Crates", "price": "Price", "state": "State", "states": ["open", "paid", "late"], "day": "Delivered",
        "contacts": ["Contacts", ["Supplier", "Person", "Phone", "City"], ["Smith", "extension", "Leeds"]], "fees": ["Fees", ["Kind", "Fee", "Days"], "Kind"],
        "trip": "lake trip budget", "trip title": "Our Week at the Lake", "costs": "Costs", "thing": "Thing", "cost": "Cost", "share": "Share", "note": "Note", "notes": ["ask Tom", "already paid", "bring cash", "too much"], "packing": "Packing", "phones": "Phones", "is": "is",
        "report": "warehouse report", "letter": "note to the neighbours", "talk": "safety talk", "part": "Part", "sentence": "The shelves near the door were moved last week, and everybody can reach the heavy boxes now without a ladder.",
        "point": "Check the lights", "headings": ["Shelf", "Owner", "Boxes", "Day"], "slide": "Rule",
        "comments": ["please check this number", "where does this come from", "ask Tom about this", "this looks too high", "still waiting for an answer", "we agreed on this in May"],
        "tabs": ["Returns", "Next Year", "Summary", "Drivers"], "folders": ["Invoices", "Lake Trip", "Old Lists", "Garden", "Repairs"], "names": ["spring order list", "keys and codes", "summer plans", "shelf plan draft", "list for Tom", "notes from Monday", "delivery days"],
        "short headings": ["What Comes Next", "Open Questions", "Costs per Month", "Who Does What"], "level": ["Size", "large", "small", "Part of All"], "yes": ["To Do", "call", "wait"],
        "devices": "device list", "list": "devices", "codes": ["Number", "Inch Size", "Manual", "Room", "Bought"], "rooms": {"Cellar": "Cellar shelf", "Garage": "Garage wall", "Attic": "Attic corner", "Office": "Office desk"},
    },
    "zh": {
        "me": "林静", "job": "采购员", "orders": "供应商订货表", "tab": "订货", "who": "供应商", "crates": "箱数", "price": "单价", "state": "状态", "states": ["未付", "已付", "逾期"], "day": "送达日期",
        "contacts": ["联系人", ["供应商", "姓名", "电话", "城市"], ["王师傅", "分机", "苏州"]], "fees": ["费用", ["种类", "金额", "天数"], "种类"],
        "trip": "湖边旅行预算", "trip title": "湖边的一周", "costs": "花费", "thing": "项目", "cost": "费用", "share": "比例", "note": "备注", "notes": ["问一下老唐", "已经付过了", "要带现金", "有点贵"], "packing": "行李", "phones": "电话", "is": "是",
        "report": "仓库季度报告", "letter": "写给邻居的便条", "talk": "安全培训", "part": "部分", "sentence": "靠门的货架上个星期挪过位置，现在大家不用梯子就能拿到很重的箱子，搬货的时候也不会挡住别人的路。",
        "point": "检查所有的灯", "headings": ["货架", "负责人", "箱数", "日期"], "slide": "规则",
        "comments": ["这个数字请再核对一下", "这个是从哪里来的", "这个问一下老唐", "这个看起来太高了", "还在等对方的回复", "五月份已经说好了"],
        "tabs": ["退货", "明年计划", "汇总", "司机"], "folders": ["发票存档", "湖边旅行", "旧的清单", "花园资料", "维修记录"], "names": ["春季订货清单", "钥匙和密码", "夏天的计划", "货架草图初稿", "给老唐的清单", "周一的会议笔记", "送货的日子"],
        "short headings": ["接下来做什么", "还没解决的问题", "每个月的花费", "谁负责什么"], "level": ["大小", "大号", "小号", "占比"], "yes": ["待办", "打电话", "等一等"],
        "devices": "设备清单", "list": "设备", "codes": ["编号", "尺寸", "版本", "位置"], "rooms": {"仓库": "仓库货架", "车库": "车库墙角", "阳台": "阳台柜子", "书房": "书房抽屉"},
    },
}


def plan(lang):
    """What contents.py has a model write for one person."""
    w = SAID[lang]
    names = [f"{a} {b}" if lang == "en" else a + b for b in SECOND[lang] for a in FIRST[lang]]
    contacts, headings, some = w["contacts"]
    fees, fee_headings, kind = w["fees"]
    count = lambda n: ("One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine")[n] if lang == "en" else "一二三四五六七八九"[n]
    parts = lambda n: [{"heading": f"{w['part']} {count(i)}", "paragraphs": [w["sentence"], w["sentence"][::-1].strip(".。") + "."][: 1 + i % 2], "points": [f"{w['point']} {count(j)}" for j in range(3 * (i % 3 != 0))]} for i in range(n)]
    table = lambda: [w["headings"], *([f"{names[i]}", w["me"], str(i + 3), str(i)] for i in range(5))]
    number = lambda heading, most, decimals: {"kind": "number", "heading": heading, "lowest": 2 * (most > 1), "highest": most, "decimals": decimals}
    level = {"level": w["level"][0], "high": w["level"][1], "low": w["level"][2], "share": w["level"][3]}
    return {
        "lang": lang, "today": "2026-11-20",
        "sheet_long": {
            "file": w["orders"], "tab": w["tab"], "heading": w["who"], "rows": names, "columns": [number(w["crates"], 90, 0), {"kind": "choice", "heading": w["state"], "values": w["states"]}, {"kind": "date", "heading": w["day"]}, number(w["price"], 250, 2)],
            "second": {"tab": contacts, "headings": headings, "rows": [[names[i], some[0], f"{some[1]} {i + 200}", some[2]] for i in range(10)]},
            "third": {"tab": fees, "headings": fee_headings, "rows": [[f"{kind} {count(i)}", 12 + 3 * i, 5 + i] for i in range(7)]},
        },
        "sheet_short": {
            "file": w["trip"], "title": w["trip title"], "tab": w["costs"], "heading": w["thing"], "rows": names[20:38], "columns": [number(w["cost"], 4000, 0), {"kind": "note", "heading": w["note"], "values": w["notes"]}, number(w["price"], 60, 1), number(w["share"], 1, 2)],
            "second": {"tab": w["packing"], "headings": [w["thing"], w["is"], w["note"]], "rows": [[names[i], i + 1, w["notes"][i % 4]] for i in range(7)]},
            "third": {"tab": w["phones"], "headings": [w["day"], headings[1], w["crates"]], "rows": [[f"2026-{i + 1:02d}", some[0], i + 300] for i in range(6)]},
        },
        "text_work": {"file": w["report"], "title": w["report"].title(), "parts": parts(7), "table": table()}, "text_home": {"file": w["letter"], "title": w["letter"].title(), "parts": parts(4), "table": table()},
        "slides": {"file": w["talk"], "title": w["talk"].title(), "subtitle": w["me"], "slides": [{"title": f"{w['slide']} {count(i)}", "points": [f"{w['point']} {count(j)}" for j in range(3)]} for i in range(9)]},
        "short": {"comments": w["comments"], "tabs": w["tabs"], "folders": w["folders"], "names": w["names"], "headings": w["short headings"]},
        "codes": {"file": w["devices"], "tab": w["list"], "heading": w["thing"], "entries": names[:15], "sizes": "inches", "count": w["crates"], "places": w["rooms"], **dict(zip(("zeros", "parts", "version", "place", "month"), w["codes"]))},
        "labels": {"sheet_long": {"numbers": [{"column": w["crates"]} | level], "choices": [{"column": w["state"], "value": w["states"][0], "heading": w["yes"][0], "yes": w["yes"][1], "no": w["yes"][2]}], "product": {"first": w["crates"], "second": w["price"], "heading": w["level"][3]}},
                   "sheet_short": {"numbers": [{"column": w["cost"]} | level], "choices": [], "product": None}},
    }


def spreadsheet(*texts):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for part, there in (("xl/worksheets/sheet1.xml", "<worksheet/>"), (whole_texts.TEXTS, f"<sst>{''.join(f'<si>{text}</si>' for text in texts)}</sst>")):
            z.writestr(zipfile.ZipInfo(part, (2026, 1, 1, 0, 0, 0)), there)
    return out.getvalue()


class Pretended:
    """In place of LibreOffice: every different step leads to a different file."""

    def ask(self, **ask):
        return {}

    def get(self, name):
        return spreadsheet() if name.endswith(".xlsx") else name.encode()

    def after(self, path, steps):
        return {f"step {n}": json.dumps(step, sort_keys=True) for n, step in enumerate(steps)}


def shop(lang):
    """A tab with what only a few formulas are for: e-mail addresses, telephone numbers, texts in small letters, pieces, and months without a number."""
    names = [f"{a} {b}" if lang == "en" else a + b for b in SECOND[lang] for a in FIRST[lang]][:10]
    headings, words = {"en": (["Customer", "E-mail", "Telephone", "Orders Often", "Stock", "Jan", "Feb", "Mar"], "wool socks of size {}"), "zh": (["客户", "邮箱", "电话", "常买的东西", "库存", "一月", "二月", "三月"], "第{}种羊毛袜子加厚款")}[lang]
    count = lambda n: ("ten", "two", "three", "four", "five", "six", "seven", "eight", "nine", "one")[n] if lang == "en" else "十二三四五六七八九一"[n]
    return {"tab": {"en": "Customers", "zh": "客户"}[lang], "headings": headings, "rows": [[names[i], f"office{i}@kestrel.com", f"0161 555 01{i}{i}", words.format(count(i)), 24 + 7 * i, 90 + i, "" if i % 5 == 3 else 120 - i, 100 + 3 * i] for i in range(10)]}


def made(folder, lang, office, **tabs):
    """The home folder of a person, as `python -m ubuntu_tasks homes` makes it. `tabs` take the place of others in the long table."""
    name = f"{lang}000"
    world = folder / "worlds" / name
    world.mkdir(parents=True)
    pictures = ("Red Boat", "Quiet Harbour") if lang == "en" else ("红色的小船", "安静的港口")
    parts = {"world": {"life": {"job": SAID[lang]["job"]}}, "people": {"me": {"name": SAID[lang]["me"]}}, "photos": {"photos": [{"id": f"p{n}", "title": p} for n, p in enumerate(pictures)]}, "drive": {"files": [{"name": "manual.pdf"}, {"name": "log.txt"}, {"name": "map.jpg"}]}}
    for part, value in parts.items():
        (world / f"{part}.json").write_text(json.dumps(value), encoding="utf-8")
    planned = plan(lang)
    planned["sheet_long"] |= tabs
    (folder / f"{name}.json").write_text(json.dumps(planned), encoding="utf-8")
    files.build(folder / f"{name}.json", world, folder / "homes" / name, office)
    (folder / "homes" / name / "web.json").write_text(json.dumps(BROWSER[lang]), encoding="utf-8")
    known, texts = terminal.put(json.loads((folder / "homes" / name / "files.json").read_text(encoding="utf-8")), terminal.sound(TEXTS[lang], lang), random.Random(1))
    (folder / "homes" / name / "files.json").write_text(json.dumps(known), encoding="utf-8")
    for path, there in texts.items():
        (folder / "homes" / name / "home" / path).write_text(there, encoding="utf-8")
    return folder / "homes" / name


@pytest.fixture(scope="module", params=["en", "zh"])
def person(request, tmp_path_factory):
    return made(tmp_path_factory.mktemp(request.param), request.param, Pretended())


@pytest.fixture(scope="module", autouse=True)
def shell():
    """shell.py as it runs in the container, only with a home folder of this test and without LibreOffice."""
    with pytest.MonkeyPatch.context() as patch, tempfile.TemporaryDirectory() as folder:
        for name in ("uno", "com", "com.sun", "com.sun.star", "com.sun.star.beans", "com.sun.star.connection", "gi", "gi.repository"):
            patch.setitem(sys.modules, name, MagicMock())
        patch.syspath_prepend(str(TOOLS / "ubuntu_tasks"))
        here = importlib.import_module("shell")
        home = here.inside.HOME
        for name, path in {**vars(here.inside)}.items():
            if isinstance(path, Path) and path.is_relative_to(home):
                patch.setattr(here.inside, name, Path(folder) / "home" / path.relative_to(home))
        here.inside.HOME.mkdir()

        def after(home, ways):
            tar = Path(folder) / "home.tar"
            tar.write_bytes(desk.packed(home))
            return here.after({"home": tar, "ways": ways})

        patch.setattr(Here, "after", staticmethod(after), raising=False)
        yield
    for name in ("shell", "inside"):
        del sys.modules[name]


class Here:
    """In place of the shell in a container."""


def picker(folder, seed=1, use="training", office=None, window=None):
    return make.Picker(folder, office or Pretended(), random.Random(seed), KEPT_OUT, use, window, Here())


def picked(p, count):
    return make.pick(p, count, 1)[0]


# What counts as a change.


def test_nobody_hears_which_red_is_meant_and_nobody_sees_how_a_blank_looks():
    assert compare.tone(0xFF0000) == compare.tone(0xE01010) == "red" and compare.tone(0x2A6099) == "blue"
    assert compare.tone(0xF0F0F0) == 0xF0F0F0 and compare.tone(-1) == -1
    bold, thin = [0, 150, "", 12, 0, -1, -1], [0, 100, "", 12, 0, -1, -1]
    assert compare.pieces([["Text", "one", bold], ["Text", " ", thin], ["Text", "two.", bold]]) == [["Text", "one two.", bold]]
    assert compare.pieces([["Text", "one", bold], ["Text", " two", thin]]) == [["Text", "one ", bold], ["Text", "two", thin]]
    assert compare.pieces([["Frame", "", None], ["Text", "one", bold]]) == compare.pieces([["Text", "one", bold]])


def test_of_an_empty_cell_only_its_background_and_its_borders_count():
    facts = {"sheets": ["A"], "sheet A.B2": "", "sheet A.B2.CharWeight": 150.0, "sheet A.B2.CellBackColor": 0xFF0000, "sheet A.C2": "x", "sheet A.C2.CharWeight": 150.0, "sheet A.C2.NumberFormat": "#,##0"}
    assert compare.settled(facts) == {"sheets": ["A"], "sheet A.B2.CellBackColor": "red", "sheet A.C2": "x", "sheet A.C2.CharWeight": 150.0}


def test_a_length_may_be_a_little_different_and_everything_else_may_not():
    assert compare.differences({"page.LeftMargin": 2000, "shape 1.n": 1}, {"page.LeftMargin": 2025, "shape 1.n": 2}) == {"shape 1.n": (1, 2)}
    box = lambda n: {"slide 2.shape 0.Name": f"PlaceHolder {n}", "slide 2.shape 0.LinkDisplayName": f"PlaceHolder {n}"}
    assert compare.differences(box(1), box(3)) == {} and compare.differences(box(1), {"slide 2.shape 0.Name": "Logo"}) and compare.differences({"slide 2.shape 0.portions": "PlaceHolder 1"}, {"slide 2.shape 0.portions": "PlaceHolder 2"})
    assert compare.differences({"page.LeftMargin": 2000}, {"page.LeftMargin": 2040}) and compare.differences({"size": [28000, 21000]}, {"size": [28004, 20990]}) == {}


def test_what_comes_along_with_a_new_header_does_not_count_and_that_it_is_there_does():
    before, now = {"page Standard.HeaderIsOn": False}, {"page Standard.HeaderIsOn": True, "page Standard.HeaderHeight": 750}
    assert compare.differences(before, now) == {"page Standard.HeaderIsOn": (False, True)}
    assert "page Standard.HeaderHeight" in compare.differences(before | {"page Standard.HeaderIsOn": True}, now)


def test_of_a_new_picture_only_what_it_shows_counts():
    new = {"slide 2.shape 3.kind": "picture", "slide 2.shape 3.picture": "abc", "slide 2.shape 3.box": [1, 2, 3, 4]}
    assert compare.differences({}, new) == {"slide 2.shape 3.kind": (None, "picture"), "slide 2.shape 3.picture": (None, "abc")}
    assert compare.differences(new, new | {"slide 2.shape 3.box": [500, 2, 3, 4]}) == {"slide 2.shape 3.box": ([1, 2, 3, 4], [500, 2, 3, 4])}


def test_a_title_that_a_chart_has_by_itself_does_not_count():
    series = [["column", 0, False, [["$Orders.$B$1", "$Orders.$B$2:$B$9"]]]]
    facts = {"sheets": ["Orders"], "sheet Orders.A1": "Supplier", "sheet Orders.B1": "Crates", "sheet Orders.chart 0.series": series}
    title = lambda t: compare.settled(facts | {"sheet Orders.chart 0.title": t})["sheet Orders.chart 0.title"]
    assert title("Crates") is None and title("Crates in May") == "Crates in May"
    two = [["column", 0, False, [["$Orders.$B$1", "x"], ["$Orders.$C$1", "y"]]]]
    assert compare.settled(facts | {"sheet Orders.chart 0.series": two, "sheet Orders.chart 0.title": "Crates"})["sheet Orders.chart 0.title"] == "Crates"


def test_what_was_typed_may_have_other_capitals_than_what_was_meant():
    assert compare.heard({"sheets": ["next year"], "sheet next year.A1": "x"}, ["Next Year"]) == {"sheets": ["Next Year"], "sheet Next Year.A1": "x"}
    assert compare.heard({"files Documents/lake trip.txt": "abc"}, ["Lake Trip"]) == {"files Documents/Lake Trip.txt": "abc"}
    assert compare.heard({"files Documents/lake tour.txt": "abc"}, ["Lake Trip"]) == {"files Documents/lake tour.txt": "abc"}


def test_a_pivot_table_counts_by_what_it_adds_up_and_not_by_where_it_is():
    table = {"source": "Orders.A1:E57", "fields": [["row", "State"], ["data", "Crates", "SUM"]]}
    alone = {"sheets": ["Orders", "Pivot"], "sheet Orders.A1": "Supplier", "sheet Pivot.A3": "open", "pivots": [table | {"sheet": "Pivot", "alone": True, "area": [0, 0, 1, 5]}]}
    beside = {"sheets": ["Orders"], "sheet Orders.A1": "Supplier", "sheet Orders.H3": "open", "pivots": [table | {"sheet": "Orders", "alone": False, "area": [7, 0, 8, 5]}]}
    assert compare.settled(alone) == compare.settled(beside) == {"sheets": ["Orders"], "sheet Orders.A1": "Supplier", "pivot of Orders.A1:E57": table["fields"]}


# What is asked for.


def test_the_empty_tab_that_is_there_while_a_pivot_table_is_taken_back_does_not_count():
    way, tabs, more = {"a.xlsx: pivot of Orders A1:E9": {}}, ["Orders"], ["Pivot Table_Orders_1", "Orders"]
    assert not desk.Started._aside("a.xlsx: sheets", tabs, more, way) and not desk.Started._aside("a.xlsx: sheet Pivot Table_Orders_1.IsVisible", None, True, way)
    assert desk.Started._aside("a.xlsx: sheets", tabs, more[:1], way) and desk.Started._aside("a.xlsx: sheet Orders.B2", 3, 4, way)
    assert desk.Started._aside("a.xlsx: sheets", tabs, more, {"a.xlsx: sheet Orders.B2": 4})


def test_letters_in_a_cell_may_look_like_before_or_like_in_the_end():
    name, bold = "a.xlsx: sheet Orders.B2.portions", lambda *some: [["Paid ", *look] for look in some]
    before, then = bold((100.0, "NONE", 0, -1, 10.0, "Carlito"), (150.0, "NONE", 0, -1, 10.0, "Carlito")), bold((100.0, "NONE", 0, -1, 10.0, "Carlito"), (150.0, "NONE", 0, 255, 10.0, "Carlito"))
    assert not desk.Started._aside(name, before, before, {name: then}) and not desk.Started._aside(name, before, then, {name: then})
    assert desk.Started._aside(name, before, bold((100.0, "ITALIC", 0, -1, 10.0, "Carlito"), (150.0, "NONE", 0, -1, 10.0, "Carlito")), {name: then})
    look = ["Text", "Paid", [100.0, "NONE"]]
    assert not desk.Started._aside(name, [look], [look, ["Text", "", None]], {name: [look]}) and desk.Started._aside(name, [look], [["Text", "Paid", [150.0, "NONE"]]], {name: [look]})


def test_words_of_which_a_part_keeps_its_old_look_are_found():
    part = lambda words, weight, color=-1: [words, *({"CharWeight": weight, "CharColor": color}.get(name, 0) for name in compare.OF_PARTS)]
    one = lambda cell, weight, color, *parts: {f"sheet A.1.{cell}": "REM 阶段", f"sheet A.1.{cell}.CharWeight": weight, f"sheet A.1.{cell}.CharColor": color} | ({f"sheet A.1.{cell}.portions": [*parts]} if parts else {})
    before = {"sheets": ["A.1"]} | one("B2", 100.0, -1) | one("B3", 100.0, -1, part("REM", 100.0), part("阶段", 100.0)) | one("C3", 100.0, -1, part("REM", 100.0), part("阶段", 100.0))
    found = lambda *cells, among=("sheet A.1.B2", "sheet A.1.B3"): compare.left_behind(compare.settled(before), compare.settled(before | {k: v for cell in cells for k, v in cell.items()}), [*among])
    bold, red = one("B2", 150.0, -1), one("B2", 100.0, 0xFF0000)
    assert found() == [] and found(bold) == ["sheet A.1.B3"] and found(bold, among=("sheet A.1.B2",)) == []
    assert found(bold, one("B3", 150.0, -1, part("REM", 150.0), part("阶段", 100.0))) == ["sheet A.1.B3"]
    assert found(bold, one("B3", 150.0, -1, part("REM", 150.0), part(" ", 100.0), part("阶段", 150.0))) == []
    assert found(red, one("B3", 100.0, 0xFF0000, part("REM", 100.0, 0xE01010), part("阶段", 100.0, 0xFF0000))) == []
    assert found(red, one("B3", 100.0, 0xFF0000, part("REM", 100.0), part("阶段", 100.0, 0xFF0000))) == ["sheet A.1.B3"]
    assert ast.literal_eval(re.search(r"^OF_PARTS = (\(.*?\))$", (TOOLS / "ubuntu_tasks/office.py").read_text(encoding="utf-8"), re.MULTILINE)[1]) == compare.OF_PARTS


def test_nobody_is_asked_for_a_look_that_reaches_only_a_part_of_the_words(person, monkeypatch):
    p = picker(person)
    path, tab = next((path, file["tabs"][0]) for path, file in p.known["files"].items() if file["kind"] == "xlsx")
    first, second = (f"sheet {tab['name']}.A{tab['top'] + n}" for n in (1, 2))
    facts = lambda whole, *parts: {first: "Total", f"{first}.CharWeight": whole, second: "REM 阶段", f"{second}.CharWeight": parts[0], f"{second}.portions": [[words, weight, *[0] * 8] for words, weight in zip(("REM ", "阶段"), parts)]}
    p.before[path] = facts(100.0, 100.0, 100.0)
    change = lambda *rows: {"function": "Bold", "place": {"at": [{"sheet": tab["name"], "cells": f"A{tab['top'] + rows[0]}:A{tab['top'] + rows[-1]}"}]}, "value": None, "alters": 0.1}
    monkeypatch.setattr(p, "ways", lambda *_: [[], ["another way"]])
    monkeypatch.setattr(p, "wrong", lambda *_: 3)
    then = lambda one, other: monkeypatch.setattr(p, "office", SimpleNamespace(after=lambda path, steps: other if steps else one))
    then(facts(150.0, 150.0, 150.0), facts(150.0, 150.0, 150.0))
    assert p.judged("scalc", path, [change(1, 2)]) == ({"file": path, "ways": [[], ["another way"]]}, 3)
    for left in (facts(150.0, 150.0, 100.0), facts(150.0, 100.0, 100.0)):
        then(facts(150.0, 150.0, 150.0), left)
        assert p.judged("scalc", path, [change(1)])[1] == 3
        with pytest.raises(make.Bad, match="old look"):
            p.judged("scalc", path, [change(1, 2)])


def test_every_function_of_daily_use_has_tasks_or_a_reason_why_not():
    with (TOOLS / "ubuntu_tasks/functions.tsv").open(encoding="utf-8", newline="") as f:
        rows = [*csv.DictReader(f, delimiter="\t")]
    why = "why there are no tasks with it"
    have = {(app, id.split()[0]) for (app, id), f in make.FUNCTIONS.items() if f.places and not id.startswith(("formula", "look up", "fill the", "type as"))} | {("nautilus", a.id.split()[0]) for a in home.ACTIONS}
    views = {"Show files as": ["slot.files-view-mode-toggle"], "Show Hidden Files": ["view.show-hidden-files"], "Show Sidebar": ["app.show-hide-sidebar"], "Size of the icons": ["view.zoom-in", "view.zoom-out"], "Sort the folder Documents": [f"view.sort::{how}" for how in ("name", "name-desc", "modification-date", "modification-date-desc", "size", "type")]}
    have |= {("nautilus", id) for s in switches.SWITCHES for id in views.get(s.name, ())}
    have |= {("browsing", id) for id in browsing.BY_ID if id not in ("Bookmarks: Delete several", "Bookmarks: Delete folder", "Downloads: Delete several")}
    have |= {("terminal", id.split()[0]) for id in terminal.BY_ID}
    listed = {(r["program"], r["function"]): r[why] for r in rows if r["menu"] != "Insert > Function"}
    assert {k for k, reason in listed.items() if not reason} == have
    code = (TOOLS / "ubuntu_tasks/formulas.py").read_text(encoding="utf-8")
    calls = {name for some in re.findall(r"\b([A-Z]{2,})\(|\"([A-Z]{2,})\"", code) for name in some if name}
    assert {r["function"] for r in rows if r["menu"] == "Insert > Function" and not r[why]} == calls


def test_a_training_task_never_needs_a_command_that_is_only_for_testing_and_half_of_an_exam_does(person):
    training, exam = picked(picker(person), 120), picked(picker(person, use="exam"), 60)
    assert len(training) > 100 and len(exam) > 50
    assert not any("Italic" in t["functions"] or t["kept_out"] for t in training if t["app"] in KEPT_OUT)
    kept = [t for t in exam if t["kept_out"]]
    assert len(exam) / 4 < len(kept) < len(exam) * 3 / 4 and all({*t["functions"]} == {"Italic"} for t in kept)
    assert all(t["use"] == "exam" and t["app"] in KEPT_OUT for t in exam)


@pytest.mark.parametrize("at", [{"columns": ["E", "E"]}, {"cells": "E2:E66"}])
def test_a_column_that_fits_its_text_may_be_a_little_wider_or_narrower(at):
    fits, other = "a.xlsx: sheet Machines.E.Width", "a.xlsx: sheet Machines.F.Width"
    wanted = desk.fitted("a.xlsx", [{"at": {"sheet": "Machines"} | at, "name": "optimal width", "args": {}}], {fits: 1259, other: 2000})
    assert compare.same(fits, 1379, wanted[fits]) and not compare.same(fits, 1760, wanted[fits]) and not compare.same(other, 2100, wanted[other])


def test_tasks_have_the_wanted_lengths_and_begin_in_many_ways(person):
    some = picked(picker(person), 300)
    steps = Counter(make.bucket(t["steps"]) for t in some)
    assert all(abs(steps[n] / len(some) - share) < 0.1 for n, (_, share) in enumerate(make.SHARES))
    assert {t["begins"] for t in some} == {*make.BEGINNINGS} and {t["app"] for t in some} == {*make.PROGRAMS}
    assert sum(t["seen"] for t in some) < len(some) * 0.6
    assert all(t["sources"]["request"].startswith("Qwen/") and t["sources"]["license"] == "Apache-2.0" and t["refused"] for t in some)
    assert len({json.dumps([t["changes"], t["start"]]) for t in some}) == len(some)


def test_a_file_that_is_not_on_the_screen_has_to_be_named(person):
    known = json.loads((person / "files.json").read_text(encoding="utf-8"))
    path = next(p for p, f in known["files"].items() if f["kind"] == "docx" and SAID[known["lang"]]["report"] in p)
    task = {"app": "swriter", "goal": {"file": path}, "changes": [{"function": "Bold"}], "start": {"open": [{"file": path, "at": {}}]}}
    assert make.hidden(task) == [] and make.hidden(task | {"start": {"folder": "Documents"}}) == [path]
    behind = task | {"start": {"open": [{"file": path, "at": {}}, {"file": "other.xlsx", "at": {}}]}}
    assert make.hidden(behind) == [path]
    said = {"en": ("make the title of the warehouse report bold", "make the title of the report bold"), "zh": ("把仓库季度报告的标题加粗", "把那个文件的标题加粗")}[known["lang"]]
    assert make.recognized(known, path, said[0]) and not make.recognized(known, path, said[1])


def elsewhere(headings, rows, below=(), title=""):
    """A spreadsheet that nobody made for us, and the places in it."""
    tab = {"name": "2020", "title": title, "top": 3 if title else 1, "headings": headings, "rows": rows, "below": [*below]}
    file = {"kind": "xlsx", "source": "https://example.org/1", "tabs": [tab]}
    return file, functions.calc_places(file)


def test_nobody_reads_out_the_unit_behind_a_heading():
    assert functions.heard(["均价（元/千克）", "鸡蛋价格(元)", "鸡蛋价格（元/斤）", "Coal use (TWh)", "Mg2+", "Farm"]) == [True, False, False, True, False, True]
    file, places = elsewhere(["年份", "均价（元/千克）", "销量（吨）"], [[str(2001 + n), 5 + n / 10, 100 + n] for n in range(12)])
    assert {p["says"] for p in places if p["kind"] == "under a column"} == {"the empty cell right under the column “均价（元/千克）” in the tab “2020”", "the empty cell right under the column “销量（吨）” in the tab “2020”"}
    assert formulas.number_columns(formulas.sheet_of(file, {"at": [{"sheet": "2020"}]})) == [1, 2]
    known, task = {"lang": "zh", "files": {"价格.xlsx": file}}, {"app": "scalc", "goal": {"file": "价格.xlsx"}, "start": {}, "changes": [{"function": "formula AVERAGE", "place": {"kind": "beside the table", "says": "cell E2", "at": [{"sheet": "2020", "cells": "E2"}]}}]}
    assert make.SAY["no_units"] in make.made_clear(task, known)
    assert all("“均价”" in make.cut_short(task, known, said) for said in ("算一下均价元每千克的平均数", "算一下均价（元/千克）的平均数", "均价元千克那一列取平均"))
    assert not any(make.cut_short(task, known, said) for said in ("算一下均价的平均数", "均价那一列平均是多少元每千克", "销量吨数加起来"))
    # In the name of a row or of a tab, the brackets may be what tells it from another one.
    row = task | {"changes": [{"function": "Bold", "place": {"kind": "row", "says": "row 4, “手套（皮质）”, in the tab “价格（旧）”", "at": [{"sheet": "价格（旧）", "rows": [4, 4]}]}}]}
    assert not make.cut_short(row, known, "把价格旧那张表里手套皮质那一行加粗")
    english = {"lang": "en", "files": {"价格.xlsx": elsewhere(["Year", "Coal use (TWh)", "Height (m)"], [[2001 + n, 5 + n, 2 + n] for n in range(12)])[0]}}
    assert "“Coal use”" in make.cut_short(task, english, "add up the coal use TWh column")
    assert not any(make.cut_short(task, english, said) for said in ("add up the coal use in terawatt hours", "take the average height minus one", "what's the average height in meters"))
    assert "“Height”" in make.cut_short(task, english, "average the height meters column") and "“销量”" in make.cut_short(task, known, "销量吨那一列加起来")
    liters = {"lang": "zh", "files": {"价格.xlsx": elsewhere(["样品", "体积（L）"], [[f"样品{n}", 5 + n] for n in range(12)])[0]}}
    assert not make.cut_short(task, liters, "按体积升序排一下") and "“体积”" in make.cut_short(task, liters, "体积升那一列取平均")


def test_a_unit_without_brackets_is_no_part_of_a_name_either():
    split = lambda name: (functions.UNIT.sub("", name), (m := functions.UNIT.search(name)) and m["unit"])
    assert [split(n) for n in ("称重g", "面积m2", "土壤深度cm", "Rain mm", "干重(g)")] == [("称重", "g"), ("面积", "m2"), ("土壤深度", "cm"), ("Rain", "mm"), ("干重", "g")]
    assert [split(n) for n in ("人均GDP", "产品ID", "Team", "Ham", "Sales (total", "g", "2010 - Farmers")] == [(n, None) for n in ("人均GDP", "产品ID", "Team", "Ham", "Sales (total", "g", "2010 - Farmers")]
    assert [split(n) for n in ("Coal use - TWh", "Surface area km2")] == [("Coal use", "TWh"), ("Surface area", "km2")]
    file = elsewhere(["样品", "称重g", "滴定ml"], [[f"样品{n}", 5 + n, 100 + n] for n in range(12)])[0]
    known, task = {"lang": "zh", "files": {"a.xlsx": file}}, {"app": "scalc", "goal": {"file": "a.xlsx"}, "start": {}, "changes": [{"function": "formula AVERAGE", "place": {"kind": "beside the table", "says": "cell E2", "at": [{"sheet": "2020", "cells": "E2"}]}}]}
    energy = {"lang": "en", "files": {"a.xlsx": elsewhere(["Year", "Coal use - TWh"], [[2001 + n, 5 + n] for n in range(12)])[0]}}
    assert all("“Coal use”" in make.cut_short(task, energy, f"average the coal use {read} column") for read in ("- TWh", "terawatt hours")) and not make.cut_short(task, energy, "what's the average coal use in terawatt hours")
    assert make.SAY["no_units"] in make.made_clear(task, known)
    assert all("“称重”" in make.cut_short(task, known, said) for said in ("称重g那一列取平均", "称重克那一列取平均")) and not make.cut_short(task, known, "称重那一列取平均")


def test_what_comes_after_an_empty_row_is_not_the_row_for_the_totals():
    rows = [[f"Farm {word}", 5 + n, 100 + n] for n, word in enumerate(["Elm", "Oak", "Ash", "Fir", "Yew", "Box", "Bay", "Fig", "Nut", "Sloe", "Pear", "Plum"])]
    kinds = lambda below: {(p["kind"], p["at"][0].get("cells", "")): p["says"] for p in elsewhere(["Farm", "Eggs", "Hens"], rows, below)[1]}
    plain, totals, averages, note = kinds([]), kinds([["Total", "", 1266]]), kinds([["", "", ""], ["Average", 10.5, 105.5]]), kinds([["", "", ""], ["Source: Zenodo", "", ""]])
    assert not any("“”" in says for some in (plain, totals, averages, note) for says in some.values())
    under = lambda some: {cell: says.split(",")[0] for (kind, cell), says in some.items() if kind == "under a column"}
    assert under(plain) == under(note) == {f"{c}14": f"the empty cell right under the column “{h}” in the tab “2020”" for c, h in (("B", "Eggs"), ("C", "Hens"))}
    assert under(totals) == {"B14": "the empty cell in the row “Total” at the end of the table"} and not under(averages)
    # A new column goes down to the last row, and never into the empty one.
    ends = lambda below: [a["cells"] for p in elsewhere(["Farm", "Eggs", "Hens"], rows, below)[1] if p["kind"] == "new column" for a in p["at"]]
    assert ends([["Total", "", 1266]]) == ["D2:D13", "D2:D14"] and ends([["", "", ""], ["Average", 10.5, 105.5]]) == ["D2:D13"]
    # The model that reads the request is told about it.
    file = elsewhere(["Farm", "Eggs", "Hens"], rows, [["", "", ""], ["Average", 10.5, 105.5]])[0]
    assert "something else after an empty row" in (shown := make.shows("a.xlsx", file, [])) and "15 | Average | 10.5 | 105.5" in shown


def test_a_task_in_a_file_from_elsewhere_says_who_made_the_file(monkeypatch):
    table = {"title_of_source": "Egg prices", "source": "https://example.org/1", "version": "2", "license": "CC-BY-4.0"}
    files = {"Documents/eggs.xlsx": table | {"record": {"authors": ["A. Writer", "B. Reader"], "title": "Eggs"}}, "Documents/old.xlsx": table, "Documents/own.xlsx": {}}
    monkeypatch.setitem(make.KINDS, "formulas", lambda picker, length: {"app": "scalc", "goal": {}, "changes": [{"file": path} for path in files]})
    picker = MagicMock(folder=Path("tab001"), known={"lang": "en", "files": files}, use="training", used=set(), rng=random.Random(1), near=lambda task: task)
    (task, *_), _ = make.pick(picker, 1, 1, ("formulas",))
    assert task["sources"]["files"] == {"Documents/eggs.xlsx": table | {"authors": ["A. Writer", "B. Reader"]}, "Documents/old.xlsx": table}


def test_a_file_is_known_by_words_that_no_other_file_has_together():
    known = {"files": {f"Documents/{n}.xlsx": {"kind": "xlsx"} for n in ("golf handicap log", "golf trip costs", "visit log", "handicap list", "春季订货清单", "春季订货计划")}}
    told = lambda name, said: make.recognized(known, f"Documents/{name}.xlsx", said)
    assert told("golf handicap log", "open the golf handicap log") and not told("golf handicap log", "open the golf file") and not told("visit log", "open the log")
    assert told("春季订货清单", "打开春季订货清单") and not told("春季订货清单", "打开春季订货那个表")


def test_a_task_across_two_programs_has_two_changes_that_do_not_get_in_each_others_way(person):
    p, some = picker(person), []
    while len(some) < 60:
        try:
            some.append(p.several_task(p.rng.choice((2, 3))))
        except make.Bad:
            continue
    for t in some:
        first, second = t["changes"]
        assert first["app"] != second["app"] and (second["app"] == "files" or first["file"] != second["file"]) and t["steps"] > 3
        assert [part.get("file") for part in t["goal"]["parts"]] == [first["file"], second.get("file")]
        front = [one["file"] for one in t["start"].get("open", ())][-1:]
        assert second.get("file") not in front and {first["file"], second.get("file")} - {None, *front} <= {*make.hidden(t)}
        if second["app"] == "files":
            touched = {name.split(" ", 1)[1] for way in t["goal"]["parts"][1]["ways"] for name, now in way.items() if name.startswith("files ") and now is None}
            assert first["file"] not in touched
            if first["function"] == "look up" and first["value"]["which"] == "new":
                assert second["place"]["path"] == first["value"]["path"], "the list is thrown away or moved once the number is entered"
    assert {t["changes"][1]["app"] for t in some} == {"files", "scalc", "swriter", "simpress"}


def test_both_changes_have_to_be_understood_in_their_own_files(person):
    p = picker(person)
    lang = p.known["lang"]
    sheet, talk = (next(path for path in p.places if SAID[lang][name] in path) for name in ("orders", "talk"))
    row = next(x for x in p.places[sheet] if x["kind"] == "row" and x["at"][0]["rows"] == [3, 3])
    slide = next(x for x in p.places[talk] if x["kind"] == "slide" and x["at"][0]["slide"] == 2)
    changes = [{"function": "Bold", "place": row, "value": None, "app": "scalc", "file": sheet}, {"function": "DuplicateSlide", "place": slide, "value": None, "app": "simpress", "file": talk}]
    task = {"app": "several", "functions": ["Bold", "DuplicateSlide"], "changes": changes, "goal": {"parts": []}, "start": {}}
    heard = [{"change": "Bold", "file": sheet, "tab": row["at"][0]["sheet"], "where": "3", "value": ""}, {"change": "DuplicateSlide", "file": talk, "tab": "", "where": "3", "value": ""}]
    right = lambda *some: make.misread(p.known, task, {"sounds": "clear", "changes": [*some]}, lambda *_: True)
    assert not right(*heard) and not right(*reversed(heard))
    assert right(heard[0]) and right(heard[0], heard[1] | {"where": "4"}) and right(heard[0], heard[1] | {"file": sheet}) and right(*heard, heard[0] | {"where": "9"})
    assert all(Path(path).stem in make.notes(task) for path in (sheet, talk)) and all(path in make.computer(p.known, task) for path in (sheet, talk))


def just(p, what, count, monkeypatch):
    some = make.pick(p, count, 1, (what,))[0]
    assert len(some) > 5 and max(p.used.values()) == make.EACH_FILE
    monkeypatch.setattr(make, "EACH_FILE", 999)
    some = make.pick(p, count, 1, (what,))[0]
    assert len(some) > count * 0.8
    return some


def test_a_range_takes_more_than_one_click_and_a_little_less_or_more_is_wrong(person, monkeypatch):
    p = picker(person)
    some = just(p, "ranges", 60, monkeypatch)
    assert {t["range"] for t in some} >= {"two places", "block", "long column"}
    for t in some:
        first, *more = t["changes"]
        at = first["place"]["at"][0]
        if t["range"] == "two places":
            [second] = more
            assert t["together"] and first["function"] == second["function"] and first["value"] == second["value"] and first["place"] != second["place"] and make.notes(t).count("\n") == 0
        elif t["range"] == "long column":
            file = p.known["files"][t["goal"]["file"]]
            last = next(x["top"] + len(x["rows"]) for x in file["tabs"] if x["name"] == at["sheet"])
            assert all(int(x["cells"].rsplit(":", 1)[1].lstrip("ABCDEFGHIJKLMNOP")) < last for x in make.almost(file, at)[-1:])
        elif "rows" in at or "paragraphs" in at:
            a, b = at.get("rows") or at["paragraphs"]
            assert b > a and [at | {k: [a, b - 1]} for k in ("rows", "paragraphs") if k in at][0] in make.almost(p.known["files"][t["goal"]["file"]], at)


def test_empty_cells_are_filled_and_the_others_stay_as_they_are():
    file = {"kind": "xlsx", "tabs": [{"name": "Orders", "title": "", "top": 1, "headings": ["Who", "Boxes", "Note"], "rows": [[f"Farm {n}", "" if n in (2, 5) else n, "" if n % 2 else "late"] for n in range(12)]}]}
    [place] = [x for x in functions.calc_places(file) if x["kind"] == "empty cells"]
    f = make.FUNCTIONS["scalc", "fill the empty cells"]
    value = f.value(random.Random(1), {"lang": "en"}, file, place)
    assert value == {"value": 0, "cells": ["B4", "B7"], "named": "the number 0", "typed": []}
    assert [(x["at"]["cells"], x["args"]["value"]) for x in f.steps(place["at"][0], value)] == [("B4", 0), ("B7", 0)]
    assert make.same_value(f, value, "0") and make.same_value(f, value, "zero") and not make.same_value(f, value, "None")
    # The reading model may also name each of them.
    known, task = {"lang": "en", "files": {"a.xlsx": file}}, {"app": "scalc", "functions": [f.id], "goal": {"file": "a.xlsx"}, "changes": [{"function": f.id, "place": place, "value": value}]}
    heard = lambda *cells, said="0": make.misread(known, task, {"sounds": "clear", "changes": [{"change": make.called("type as it is"), "file": "a.xlsx", "tab": "Orders", "where": cell, "value": said} for cell in cells]}, None)
    assert not heard("B4", "B7") and not heard("B4, B7") and heard("B4") and heard("B4", "B7", "B9") and heard("B4", "B7", said="None")


def test_what_is_wanted_from_a_table_is_not_what_is_looked_for():
    task = {"app": "scalc", "goal": {}, "functions": ["formula VLOOKUP"], "changes": [{"function": "formula VLOOKUP", "place": {"kind": "beside the table", "at": [{}], "says": ""}, "value": {"words": "what stands in the column “Phone” for “Hannah Scott”, looked up in the table by this name"}}]}
    wrong = lambda said: "wanted" in make.slip(task, {}, said)
    assert wrong("look up the person whose phone is Hannah Scott") and wrong("find it by phone in the table") and not wrong("look up the phone of Hannah Scott in the table") and not wrong("get the phone number for Hannah Scott")


def test_nothing_is_typed_that_becomes_a_longer_word_by_itself():
    assert functions.completed(7, ["7月", 12, 30]) and functions.completed("open", ["Status", "Open again"]) and not functions.completed("open", ["Status", "open", ""]) and not functions.completed(7, ["Boxes", 70])
    rows = [[f"Farm {n}", "" if n in (2, 5) else n, 30 + n] for n in range(12)]
    file = lambda heading: {"kind": "xlsx", "tabs": [{"name": "Orders", "title": "", "top": 1, "headings": ["Who", heading, "Boxes"], "rows": rows, "corrected": {"C4": {"value": 7, "what": "number", "which": "new"}}}]}
    empty = lambda heading: functions.a_filling(random.Random(1), {"lang": "en"}, file(heading), next(p for p in functions.calc_places(file(heading)) if p["kind"] == "empty cells"))
    assert empty("0 to 3 years") is None and empty("Years")["value"] == 0
    there = lambda heading: [p["kind"] for p in functions.calc_places(file("Years") | {"tabs": [file("Years")["tabs"][0] | {"headings": ["Who", "Years", heading]}]})]
    assert "corrected cell" in there("Boxes") and "corrected cell" not in there("7月")


def test_a_row_far_down_is_asked_for_with_its_number():
    file = {"kind": "xlsx", "tabs": [{"name": "Orders", "title": "", "top": 1, "headings": ["Who", "Boxes"], "rows": [[f"Farm {n}", "" if n in (5, 190) else n] for n in range(200)]}]}
    known, places = {"lang": "en", "files": {"a.xlsx": file}}, functions.calc_places(file)
    assert not any(p["kind"] == "empty cells" for p in places)
    task = lambda kind, **at: {"app": "scalc", "goal": {"file": "a.xlsx"}, "changes": [{"function": "Bold", "place": {"kind": kind, "at": [{"sheet": "Orders"} | at]}}]}
    far = task("some rows", rows=[173, 180])
    assert make.far_down(far, known) == [173] and make.far_down(task("row", rows=[12, 12]), known) == make.far_down(task("column", columns=["B", "B"]), known) == []
    assert "number of the row" in make.slip(far, known, "make the rows from farm one seven one to farm one seven eight bold")
    assert not make.slip(far, known, "make rows one hundred and seventy-three to one hundred and eighty bold") and not make.slip(far, known | {"lang": "zh"}, "把第一百七十三行到第一百八十行加粗")


def test_half_of_the_people_who_need_a_formula_do_not_say_so(person, monkeypatch):
    some = just(picker(person), "formulas", 40, monkeypatch)
    assert {t["asked"] for t in some} == {"formula", "result"} and sum(t["changes"][0]["place"]["kind"] in make.NEW_COLUMN for t in some) > 8
    for t in some:
        assert ("a formula" in make.notes(t)) == (t["asked"] == "formula")
    asks, wants = ({"changes": [], "asked": x} for x in ("formula", "result"))
    assert make.slip(asks, {}, "add up the boxes") and not make.slip(asks, {}, "put a formula there that adds up the boxes") and make.slip(wants, {}, "用公式算一下总数") and not make.slip(wants, {}, "算一下总数")


def test_a_box_goes_to_the_middle_only_for_those_who_say_in_which_direction():
    task = {"app": "simpress", "goal": {"file": "a.pptx"}, "changes": [{"function": "AlignMiddle", "place": {"kind": "slide title box"}}]}
    assert make.slip(task, {}, "把标题框移到幻灯片正中间") and not make.slip(task, {}, "把标题框上下居中") and not make.slip(task, {}, "move the title box down to the middle of the slide")


def test_a_new_column_gets_its_heading_from_whoever_says_that_it_is_to_be_written():
    task = lambda heading: {"app": "scalc", "goal": {"file": "a.xlsx"}, "changes": [{"function": "formula days later", "value": {"formula": "=A2+7", "heading": heading}, "place": {"kind": "new column", "at": [{"sheet": "Orders", "cells": "D1:D9"}], "says": "the first empty column to the right of the table in the tab “Orders”", "holds": "Day, Who, Boxes"}}]}
    files = {"a.xlsx": {"kind": "xlsx", "tabs": [{"name": "Orders", "title": "", "top": 1, "headings": ["Day", "Who", "Boxes"], "rows": [["2026-05-24", "Farm", 3]] * 8}]}}
    english, chinese = (lambda said: make.slip(task("Due Date"), {"lang": "en", "files": files}, said)), (lambda said: make.slip(task("到期日"), {"lang": "zh", "files": files}, said))
    assert not any(english(f"{said} the day a week later in every row") for said in ("add a due date column and put", "in the first empty column write due date at the top, and then", "put a new column with the heading due date there with"))
    assert not any(chinese(f"{said}，每一行填上七天以后的日子") for said in ("新加一列，叫到期日", "表格右边第一列标题写到期日", "添一列到期日", "加上到期日这一列", "新加一列，标题是到期日"))
    assert not any(english(f"add a due date column and {said} the day a week later") for said in ("fill it with", "fill the column with", "fill that new column with")) and "every row" in english("add a due date column with the day a week later")
    assert not chinese("新加一列叫到期日，把这一列填上七天以后的日子") and "every row" in chinese("新加一列叫到期日，写七天以后的日子")
    assert "written above" in english("in the due date column, put the day a week later in every row") and "written above" in chinese("打开订单表，在到期日这一列，每一行都写上七天以后的日子")
    # It is not to sound as if the heading were there already, and where it ends can only be heard if no other word for the column follows.
    assert all("written above" in chinese(f"{said}，每一行填上七天以后的日子") for said in ("添一个到期日列", "表格右边第一列输入到期日列标题", "右边第一个空列的标题是到期日", "在到期日这个标题下面写公式", "公式写在最后面的到期日这一列", "最右边空的那一列，也就是到期日列，填上Day那一列对应的到期日"))
    assert "to the right of the table" in english("add a due date column right next to the who column with the day a week later in every row") and not english("add a due date column next to the boxes with the day a week later in every row")
    assert "to the right of the table" in chinese("Who那一列右边写上标题到期日，每一行填上七天以后的日子") and not chinese("在Who表最右边的空列写上标题到期日，每一行填上七天以后的日子")
    assert "first empty one" in chinese("第一列标题写到期日，每一行填上七天以后的日子") and "first empty one" in english("call the first column due date and put the day a week later in every row")


def test_a_request_names_the_box_with_the_shadow_all_of_the_words_that_are_replaced_and_the_rows():
    wish = lambda function, value=None, app="simpress": {"app": app, "goal": {"file": "a"}, "changes": [{"function": function, "value": value, "place": {"kind": "slide body", "says": "the text under the title of slide 3"}}]}
    assert make.slip(wish("FillShadow"), {}, "add a shadow to the text under the title") and not make.slip(wish("FillShadow"), {}, "add a shadow to the box under the title") and not make.slip(wish("FillShadow"), {}, "给标题下面的文本框加个阴影")
    words = wish("SearchDialog", {"find": "储藏室角落", "replace": "冰箱下层"}, "scalc")
    assert "nothing less" in make.slip(words, {}, "把储藏角落全部改成冰箱下层") and not make.slip(words, {}, "把储藏室角落全部改成冰箱下层")
    emptied = wish("Delete", app="scalc")
    emptied["changes"][0]["place"] = {"kind": "notes", "says": "the cells under the heading “访客”, B2 to B79", "at": [{"sheet": "主表", "cells": "B2:B79"}]}
    assert "counts" in make.slip(emptied, {}, "把访客那一列从第二个到第七十九个全清空") and not make.slip(emptied, {}, "把访客那一列从第二行到第七十九行全清空")
    raised = wish("SuperScript", app="swriter")
    assert "one more thing" in make.slip(raised, {}, "把可以节省这几个字改成上标，字号也变小一点") and not make.slip(raised, {}, "把可以节省这几个字改成上标")


def test_short_forms_are_said_in_full():
    known = {"lang": "en", "files": {"Desktop/sun hours.xlsx": {"kind": "xlsx", "tabs": [{"name": "Main", "title": "", "top": 1, "headings": ["Bed", "Feb", "Qty", "Sun Hours"], "rows": [["Roses", 3, 4, 5]] * 8}]}}}
    task = {"app": "scalc", "goal": {"file": "Desktop/sun hours.xlsx"}, "changes": [{"function": "Bold", "place": {"kind": "cell", "says": "cell B2", "at": [{"sheet": "Main", "cells": "B2"}]}}]}
    said = lambda words, **goal: make.cut_short(task | {"goal": task["goal"] | goal}, known, words)
    assert "say “February”" in said("make the feb number of the roses bold") and "say “quantity”" in said("make the qty column bold") and "“February for”" in said("make the february of roses bold")
    assert not any(said(x) for x in ("make the february number for the roses bold", "make the sun hours bold", "write the fifth of february of twenty twenty six", "make the quantity bold")) and not said("call it feb plan", typed=["Feb plan"])
    assert not make.cut_short(task, known | {"lang": "zh"}, "把 feb 加粗")
    listed = {"app": "swriter", "goal": {"file": "a.docx"}, "changes": [{"function": "Bold", "place": {"kind": "list", "says": "all points of the list except point 1, “Roses, Feb: 3”"}}]}
    assert "February" in make.cut_short(listed, {"lang": "en", "files": {"a.docx": {}}}, "make all of the list bold except the roses feb three")


def test_a_table_is_only_sorted_by_what_people_put_in_the_same_order():
    order = functions.in_people_s_order
    assert all(order(v) for v in (["Pear", "apple"], [3, 10, 9], ["2026-10-11", "2026-09-01"], ["029", "030"], ["6/8", "2/8"], ["Lagavulin 16", "Macallan 12"]))
    assert not any(order(v) for v in (["October 2027", "March 2025"], ["10/12", "9/12"], ["1/4", "1/8"], ["1.10", "1.9"], ["10月", "9月"], ["周一", "周二"]))


def test_an_order_is_said_in_words_that_fit_the_column():
    rows = [["Roses", 3, "2026-10-11"], ["Beans", 9, "2026-09-01"]] * 4
    known = {"lang": "en", "files": {"beds.xlsx": {"kind": "xlsx", "tabs": [{"name": "Main", "title": "", "top": 1, "headings": ["Bed", "Water", "Latest check"], "rows": rows}]}}}
    said = lambda cell, words: make.out_of_order({"app": "scalc", "goal": {"file": "beds.xlsx"}, "changes": [{"function": "SortAscending", "place": {"kind": "sorted column", "at": [{"sheet": "Main", "cells": cell}]}}]}, known, words)
    assert said("A2", "sort the beds from smallest to largest") and said("A2", "把花圃从早到晚排一下") and not said("A2", "sort the beds from a to z") and not said("A2", "sort the beds in alphabetical order, the earliest ones on top")
    assert said("B2", "sort the water from a to z") and said("B2", "put the earliest water on top") and not said("B2", "sort the water with the smallest number on top")
    assert said("C2", "sort the latest check from a to z") and not said("C2", "sort by the latest check, the oldest on top") and not said("C2", "把日期从小到大排一下")


def test_a_table_that_is_not_on_the_screen_is_called_one():
    files = {"Desktop/beds.xlsx": {"kind": "xlsx", "tabs": [{"name": "Main", "title": "", "top": 1, "headings": ["Bed", "Water"], "rows": [["Roses", 3]] * 8}]}}
    task = lambda *open: {"app": "scalc", "goal": {"file": "Desktop/beds.xlsx"}, "start": {"open": [{"file": f} for f in open], "folder": "Desktop"}, "changes": [{"function": "Bold", "place": {"kind": "cell", "says": "cell B2", "at": [{"sheet": "Main", "cells": "B2"}]}}]}
    say = lambda task, said, lang="en": make.slip(task, {"lang": lang, "files": files}, said)
    assert "stands in a table" in say(task(), "open beds and make the water for the roses bold") and not say(task(), "open beds and make the water cell for the roses bold")
    assert "stands in a table" in say(task(), "打开花圃，把玫瑰的浇水量加粗", "zh") and not say(task(), "打开花圃那个表，把玫瑰的浇水量加粗", "zh") and not say(task("Desktop/beds.xlsx"), "make the water for the roses bold")


def test_a_request_does_not_speak_of_something_else_that_is_near():
    files = {"a.xlsx": {"kind": "xlsx", "tabs": [{"name": "Orders", "title": "", "top": 1, "headings": ["Who", "Boxes"], "rows": [["Farm", 3]] * 8}]}}
    least = {"app": "scalc", "goal": {"file": "a.xlsx"}, "changes": [{"function": "formula INDEX", "value": {"formula": "", "words": "what stands under “Who” in the row with the smallest number under “Boxes”"}, "place": {"kind": "beside the table", "at": [{"sheet": "Orders", "cells": "D2"}], "says": "the empty cell D2"}}]}
    say = lambda task, said: make.slip(task, {"lang": "en", "files": files}, said)
    assert "other end" in say(least, "put our top buyer, the one with the fewest boxes, into D2") and not say(least, "put whoever has the fewest boxes into D2")
    switch = lambda function, value="": {"app": "settings", "goal": {}, "changes": [{"function": function, "place": {"kind": "switch"}, "value": value}]}
    dark, by_size = switch("Privacy, Screen Lock: Blank Screen Delay"), switch("Window of the file manager: Sort the folder Pictures")
    slow, cursor = switch("Accessibility: Double-Click Delay", "as long as possible"), switch("Accessibility: Cursor Size", "Large")
    assert "as long as possible" in say(slow, "make the computer wait longer for a double click") and not say(slow, "make the computer wait as long as it can for a double click") and not say(slow, "把双击延迟调到最长")
    assert "which of the sizes" in say(cursor, "把光标调大一点") and "which of the sizes" in say(cursor, "make the cursor bigger, and the icons as small as they can be") and not any(say(cursor, x) for x in ("把光标调成大号", "光标大小调到大", "set the cursor to large"))
    assert "after it is locked" in say(dark, "屏幕锁定两分钟后变黑") and not say(dark, "把屏幕锁定那一页的黑屏时间设为两分钟")
    assert "another matter" in say(dark, "make sure the screen locks after ten minutes") and not say(dark, "make the screen go black after ten minutes")
    assert "the folder Documents" in say(by_size, "in the documents folder, sort the pictures by size") and not say(by_size, "sort the pictures folder by size")
    assert "Pictures is sorted" in say(by_size, "sort the folder by size")
    backwards, dock = switch("Window of the file manager: Sort the folder Downloads", "Z-A"), switch("Appearance: Auto-hide the Dock", "off")
    assert "from Z to A" in say(backwards, "把下载文件夹按名称从大到小排") and not say(backwards, "把下载文件夹按名称从Z到A排") and not say(backwards, "sort the downloads by name, backwards")
    assert "it is to stay" in say(dock, "把垃圾桶和自动隐藏程序坞都隐藏掉") and not say(dock, "把自动隐藏程序坞关掉") and not say(dock, "keep the dock on the screen all the time")
    trash, volumes, place = switch("Privacy, File History & Trash: Automatically Delete Period", "7 days"), switch("Appearance: Show Volumes and Devices", "on"), switch("Appearance: Position on screen", "Bottom")
    assert "like that already" in say(trash, "不过保留七天自动删除的设置") and not say(trash, "回收站里的东西只保留七天")
    assert "not at the bottom" in say(volumes, "把桌面底部栏的显示磁盘选项打开") and not say(volumes, "把程序坞的显示磁盘选项打开") and not say(place, "把程序坞移到屏幕底部，当成底部栏用")
    own = lambda *changes, **start: {"app": "files", "goal": {}, "start": start, "functions": [f for f, _ in changes], "changes": [{"function": f, "place": {"kind": "file", "says": says, "path": "Pictures/Red Boat.png"}, "value": None} for f, says in changes]}
    thrown, new = ("view.delete-from-trash", "the file “Red Boat.png” in the trash"), ("view.new-folder several", "all pictures")
    assert "nobody sees" in say(own(thrown), "delete red boat for good") and not say(own(thrown, folder="trash:///"), "delete red boat for good") and not say(own(thrown), "delete red boat from the trash for good")
    assert "somewhere else too" in say(own(thrown), "把红船彻底删掉，连回收站里的也一起清掉") and not say(own(thrown), "把回收站里的红船彻底删掉")
    assert "same folder as the files" in say(own(new), "put the pictures into a new folder next to this one") and not say(own(new), "put the pictures into a new folder")
    packed = own(("view.compress folder", "the folder “Boats”"), ("view.move-to-trash folder", "what is in the zip file now, but where it was before,"))
    assert "could mean the zip file" in say(packed, "zip the boats folder and then move it to the trash") and not say(packed, "zip the boats folder and then move the folder itself to the trash")
    swap = {"app": "scalc", "goal": {"file": "a.xlsx"}, "changes": [{"function": "SearchDialog", "value": {"find": "remix start", "replace": "vocal issue"}, "place": {"kind": "tab", "at": [{"sheet": "Orders"}], "says": "the tab “Orders”"}}]}
    assert "another letter" in say(swap, "change all the remix starts to vocal issues") and not say(swap, "change every remix start to vocal issue")
    up = {"app": "swriter", "goal": {"file": "a.docx"}, "changes": [{"function": "MoveUp", "place": {"kind": "lower point", "says": "point 3 of the list", "at": [{}]}}]}
    assert "not its level" in make.slip(up, {"lang": "zh"}, "把列表里的第三项上移一级") and not make.slip(up, {"lang": "zh"}, "把列表里的第三项往上移一位")


def test_the_heading_of_a_new_column_is_no_change_of_its_own(person, monkeypatch):
    p = picker(person)
    task = next(t for t in just(p, "formulas", 40, monkeypatch) if t["changes"][0]["place"]["kind"] in make.NEW_COLUMN)
    [c] = task["changes"]
    tab, cell = c["place"]["at"][0]["sheet"], c["place"]["at"][0]["cells"].split(":")[0]
    heard = lambda *some: make.misread(p.known, task, {"sounds": "clear", "changes": [{"file": task["goal"]["file"], "tab": tab, "where": cell} | x for x in some]}, lambda *_: True)
    rule, heading = {"change": "formula", "value": c["value"]["formula"]}, {"change": "write the same into all empty cells of a column", "value": c["value"]["heading"]}
    assert not heard(heading, rule) and not heard({"change": "other", "value": "close the dialog window"}, rule)
    assert heard(heading) and heard(heading | {"value": "0"}, rule) and heard({"change": "other", "value": "say how many there are"}, rule)
    t = next(t for t in p.known["files"][task["goal"]["file"]]["tabs"] if t["name"] == tab)
    beside = {"change": "InsertColumnsAfter", "value": "", "where": f"{functions.letter(len(t['headings']) - 1)}{t['top']}"}
    assert not heard(beside, rule) and heard(beside | {"where": "A1"}, rule)


def test_changes_in_two_files_are_never_on_the_screen_together(person, monkeypatch):
    p = picker(person)
    for t in just(p, "two-files", 40, monkeypatch):
        parts = {c["file"] for c in t["changes"]}
        assert len(parts) == 2 and 2 <= len(t["changes"]) <= 4 and [x["file"] for x in t["goal"]["parts"]] == [*dict.fromkeys(c["file"] for c in t["changes"])]
        for a, b in ((a, b) for i, a in enumerate(t["changes"]) for b in t["changes"][:i] if a["file"] == b["file"]):
            assert make.distance(p.known["files"][a["file"]], a["place"], b["place"]) > 9


def test_work_with_a_table_is_a_chain_whose_links_belong_together_or_are_far_apart(person, monkeypatch):
    p = picker(person)
    some = just(p, "table-work", 80, monkeypatch)
    assert {k for t in some for k in t["kinds"]} >= {*make.WORK, "the same cells"} and sum(len(t["kinds"]) > 1 for t in some) > 30 and any("parts" in t["goal"] for t in some)
    for t in some:
        pair, files_of = make.together(t), {make.about(t, c)[1] for c in t["changes"]}
        assert (pair or "two places" not in t["kinds"]) and (not pair or {*make.DOUBLE} & {*t["kinds"]}) and (len(files_of) > 1) == ("parts" in t["goal"]) == (t["app"] == "several")
        assert make.notes(t).count("\n") == len(t["changes"]) - 1 - bool(pair) and all(t["changes"][pair[0]][k] == t["changes"][pair[1]][k] for k in ("function", "value") if pair)
        assert ("asked" in t) == any(f.startswith("formula") for f in t["functions"]) and t["steps"] > 1
        for before, c in zip(t["changes"], t["changes"][1:]):
            if "results" in c["place"]["kind"]:
                assert make.FUNCTIONS["scalc", c["function"]].looks and c["place"]["at"][0]["cells"] == before["place"]["at"][0]["cells"]
    answer = lambda t: {"sounds": "clear", "changes": [{"change": make.called(c["function"]), "file": (about := make.about(t, c))[1], "tab": c["place"]["at"][0].get("sheet", ""), "where": sorted(make.named(p.known["files"][about[1]], c["place"])[1])[0], "source": (c["value"] or {}).get("path", "") if isinstance(c["value"], dict) else "",
                                                        "value": c["value"]["formula"] if c["function"].startswith("formula") else str(c["value"]["value"]) if isinstance(c["value"], dict) and "value" in c["value"] else str(c["value"] or "")} for c in t["changes"]]}
    plain = [t for t in some if all(c["function"].startswith("formula") or make.FUNCTIONS[make.about(t, c)[0], c["function"]].looks and make.about(t, c)[0] == "scalc" for c in t["changes"])]
    assert len(plain) > 10
    for t in plain:
        assert not make.misread(p.known, t, answer(t), lambda *_: True) and make.misread(p.known, t, {"sounds": "clear", "changes": answer(t)["changes"][1:]}, lambda *_: True)


def test_work_with_a_document_or_slides_is_a_chain_too(person, monkeypatch):
    p = picker(person)
    some = just(p, "page-work", 60, monkeypatch)
    assert {t["kinds"][0] for t in some} == {*make.TEXT_WORK} and {make.about(t, t["changes"][0])[0] for t in some} == {"swriter", "simpress"}
    for t in some:
        assert make.together(t) or not {*make.DOUBLE} & {*t["kinds"][:1]} or t["changes"][0]["place"].get("but")
        for a, b in zip(t["changes"], t["changes"][1:]):
            assert a["function"] != b["function"] or a["place"] != b["place"] or make.about(t, a) != make.about(t, b)


class Looks:
    """In place of the window: how many points a change alters depends on what is done."""

    def seen(self, path, changes):
        return [5 if "Bold" in (what := json.dumps(steps[-1])) else (1_000, 5_000, 30_000)[len(what) % 3] for steps in changes]


def test_what_nobody_can_see_is_no_task_and_most_of_the_last_changes_are_large(person, monkeypatch):
    monkeypatch.setattr(make, "EACH_FILE", 999)
    some = [t for what in ("table-work", "page-work") for t in make.pick(picker(person, window=Looks()), 70, 1, (what,))[0]]
    assert not any("Bold" in t["functions"] for t in some) and {c["alters"] for t in some for c in t["changes"]} == {round(n / make.SCREEN, 5) for n in (1_000, 5_000, 30_000)}
    large, small = (sum(ok(t["changes"][-1]["alters"]) for t in some) / len(some) for ok in (lambda x: x > make.LARGE, lambda x: x < make.SMALL))
    assert large > 0.4 and small < 0.25


def test_the_letter_of_a_column_also_selects_the_title_above_the_table_and_the_totals_below_it(person):
    p = picker(person)
    path, tab = next((path, t) for path, f in p.known["files"].items() for t in f.get("tabs", ()) if t["title"])
    columns = {x["at"][0]["columns"][0]: x for x in p.places[path] if x["kind"] == "column" and x["at"][0]["sheet"] == tab["name"]}
    for n, letters in enumerate(sorted(columns)):
        ways = p.ways(path, [{"function": "Bold", "place": columns[letters], "value": None}])
        assert any("columns" in step["at"] for way in ways for step in way) == (n > 0 and all(row[n] == "" for row in tab.get("below", ()))) and any("cells" in step["at"] for way in ways for step in way)
        assert "columns" in p.ways(path, [{"function": "ColumnWidth", "place": columns[letters], "value": "3 cm"}])[0][0]["at"]


def test_only_who_speaks_chinese_says_a_chinese_heading(person, tmp_path):
    mine = shutil.copytree(person, tmp_path / "mine")
    known = json.loads((mine / "files.json").read_text(encoding="utf-8"))
    path, tab = next((path, t) for path, f in known["files"].items() for t in f.get("tabs", ()) if SAID[known["lang"]]["crates"] in t["headings"])
    tab["headings"][tab["headings"].index(SAID[known["lang"]]["crates"])] = "几箱"
    (mine / "files.json").write_text(json.dumps(known), encoding="utf-8")
    places = picker(mine).places[path]
    assert places and any("几箱" in p["says"] for p in places) == (known["lang"] == "zh")


def test_two_requests_of_a_pair_differ_only_in_the_last_thing(person, monkeypatch):
    monkeypatch.setattr(make, "PAIRED", 1)
    monkeypatch.setattr(make, "EACH_FILE", 999)
    some = {t["id"]: t for n, what in enumerate(("table-work", "page-work")) for t in make.pick(picker(person), 30, n, (what,))[0]}
    pairs = [(t, some[t["pair"]]) for t in some.values() if t["id"].endswith("-near")]
    assert len(pairs) > 20
    for near, first in pairs:
        last = make.together(first) if len(first["changes"]) - 1 in make.together(first) else [len(first["changes"]) - 1]
        assert first["pair"] == near["id"] and first["start"] == near["start"] and [c["place"] for c in first["changes"]] == [c["place"] for c in near["changes"]]
        assert [n for n, (a, b) in enumerate(zip(first["changes"], near["changes"])) if a["function"] != b["function"]] == last and first["goal"] != near["goal"]
    assert not make.unlike("make the first column bold", "make the first column italic") and make.unlike("make it bold", "make it bold")
    assert "longer or shorter" in make.unlike("please make the first column of this table bold for me", "make it bold") and "in common" in make.unlike("把第一列加粗吧", "删除最后那行")


def test_all_but_one_are_two_places_and_neither_of_them_is_enough(person):
    p = picker(person)
    path = next(path for path in p.places if SAID[p.known["lang"]]["orders"] in path)
    first = next(x for x in p.places[path] if x.get("rest") and x["kind"] == "some rows")
    changes = [{"function": "Bold", "place": x, "value": None} for x in ({k: v for k, v in first.items() if k != "rest"}, first["rest"])]
    (_, b), (c, _) = first["at"][0]["rows"], first["rest"]["at"][0]["rows"]
    task = {"app": "scalc", "what": "table work", "together": True, "functions": ["Bold", "Bold"], "changes": changes, "goal": {"file": path}, "start": {}}
    assert c == b + 2 and make.in_halves(changes) == [changes] and make.notes(task).count("\n") == 0 and first["says"].strip() in make.notes(task)
    [way, *_], says = p.ways(path, changes), lambda *wheres: make.misread(p.known, task, {"sounds": "clear", "changes": [{"change": "Bold", "file": path, "tab": first["at"][0]["sheet"], "where": w, "value": ""} for w in wheres]}, None)
    one, other = (f"{x['at'][0]['rows'][0]}:{x['at'][0]['rows'][1]}" for x in (first, first["rest"]))
    assert len(way) == 2 and not says(one, other) and not says(f"{one}, {other}") and says(one) and says(f"{one.split(':')[0]}:{other.split(':')[1]}")
    assert not any("rest" in x for t in picked(p, 60) for x in (c["place"] for c in t["changes"]))


def test_some_words_of_a_paragraph_are_named_apart_from_its_number():
    blocks = [{"style": "Title", "words": "Plan"}, {"words": "The shelves near the door were moved."}, {"list": "bullets", "words": "one"}, {"list": "bullets", "words": "two"}]
    known, a = {"files": {"a.docx": {"kind": "docx", "blocks": blocks}}}, {"file": "a.docx", "where": "1", "words": "near the door", "value": ""}
    words = {"kind": "words", "at": [{"paragraphs": [1, 1], "words": "near the door"}]}
    file, heard = known["files"]["a.docx"], lambda **other: make.understood(file, words, make.only_words(known, a | other)["where"])
    assert {heard()} == make.named(file, words)[1] == {heard(where="1 near the door", words="")} and heard(words="The shelves near the door were moved") == heard(words="") == "1"
    assert make.only_words(known, a | {"where": "all"})["value"] == "near the door"
    whole = {"kind": "bulleted list", "at": [{"paragraphs": [2, 3]}]}
    assert make.named(file, whole)[1] == {"2-3"} and make.named(file | {"blocks": [blocks[0], *blocks[2:]]}, {"kind": "bulleted list", "at": [{"paragraphs": [1, 2]}]})[1] == {"1-2", "all"}


def test_nothing_for_training_is_made_from_the_homes_that_are_kept():
    assert all(make.is_kept(name, {"en003", "zh012c"}) for name in ("en003", "en003b", "en003d", "zh012c")) and not any(make.is_kept(name, {"en003", "zh012c"}) for name in ("en030", "zh012", "zh012d", "real003"))


def for_one(name):
    if name == "en002":
        raise CutOff("a command of podman has not ended after 600 s")
    return [{"contents": name}], []


def test_the_tasks_of_everybody_else_stay_when_the_machine_cuts_one_person_off(tmp_path):
    rows = make.by_person(tmp_path / "tasks.jsonl", [(for_one, name) for name in ("en001", "en002", "en003")], 1, "tasks")
    assert [row["contents"] for row in rows] == [json.loads(line)["contents"] for line in (tmp_path / "tasks.jsonl").read_text().splitlines()] and {row["contents"] for row in rows} == {"en001", "en003"}


def test_a_table_that_people_use_has_gaps_and_totals_and_its_last_row_is_no_entry():
    lived, rng = Counter(), random.Random(3)
    for lang in ("en", "zh"):
        made = plan(lang)
        for _ in range(30):
            t = files.lived_in(files.sheet(made["sheet_long"], made["labels"]["sheet_long"], files.date(2026, 11, 20), rng)["tabs"][0], lang, files.date(2026, 11, 20), rng)
            assert all(len(row) == len(t["headings"]) for row in t["rows"]) and {x["column"] for x in t["labels"]["numbers"]} <= {*t["headings"]}
            lived.update(months=len(t["headings"]) > 5, gaps=any("" in row for row in t["rows"]), totals="below" in t)
            if "below" in t:
                last = t["top"] + len(t["rows"])
                assert files.cells(t)[f"A{last + 1}"] in files.TOTALS[lang] and f"{last + 2} | empty from here on" in make.table(t, [], 0)
                assert all(p["at"][0]["cells"].endswith(str(last + 1)) and "the row “" in p["says"] for p in functions.calc_places({"tabs": [t], "kind": "xlsx"}) if p["kind"] == "under a column")
        long = files.diary(made["sheet_long"], made["labels"]["sheet_long"], lang, files.date(2026, 11, 20), rng)["tabs"][0]
        assert len(long["rows"]) >= 60 and [row[0] for row in long["rows"]] == sorted(row[0] for row in long["rows"])
        kinds = Counter(p["kind"] for p in functions.calc_places({"tabs": [long], "kind": "xlsx"}))
        assert not {"row", "cell"} & {*kinds} and kinds["rest of a column"] > 5 and kinds["block"]
    assert min(lived.values()) > 10


def test_a_paragraph_with_only_spaces_is_no_paragraph():
    blocks = [{"words": "Plan", "style": "Heading 1"}, {"words": "The shelves were moved."}, {"words": " \u3000"}, {"words": "Nobody needs a ladder."}]
    some = [(p["says"], p["at"][0]["paragraphs"][0]) for p in functions.writer_places({"kind": "docx", "blocks": blocks}) if p["kind"] == "paragraph"]
    assert some == [("paragraph 1 in the part “Plan”", 1), ("paragraph 2 in the part “Plan”", 3)]


def test_places_are_understood_in_all_the_ways_they_are_written():
    tab = {"name": "Orders", "top": 1, "headings": ["Who", "Boxes"], "rows": [["a", 1]] * 20}
    sheet, text = {"kind": "xlsx", "tabs": [tab]}, {"kind": "docx"}
    def named(file, kind, at, where):
        place = {"kind": kind, "at": [at]}
        return make.understood(file, place, where) in make.named(file, place)[1]

    assert all(named(sheet, "some rows", {"sheet": "Orders", "rows": [7, 12]}, x) for x in ("7:12", "7-12", "A7:B12")) and not named(sheet, "some rows", {"sheet": "Orders", "rows": [7, 12]}, "7:11")
    # The table ends in column B. Whoever names column D has counted one empty column too many, and column B is not empty.
    assert all(named(sheet, "new column", {"sheet": "Orders", "cells": "C2:C21"}, x) for x in ("C2:C21", "C", "D2:D21", "E1")) and not any(named(sheet, "new column", {"sheet": "Orders", "cells": "C2:C21"}, x) for x in ("B2:B21", "A:C"))
    assert all(named(sheet, "empty cells", {"sheet": "Orders", "cells": "B4"}, x) for x in ("B", "B4, B9", "B2:B21")) and not named(sheet, "empty cells", {"sheet": "Orders", "cells": "B4"}, "A4, B9")
    assert all(named(sheet, kind, {"sheet": "Orders", "cells": "C3:C21"}, x) for kind in make.NEW_COLUMN for x in ("C", "C1", "C2", "C3", "C3:C21")) and not named(sheet, make.NEW_COLUMN[0], {"sheet": "Orders", "cells": "C3:C21"}, "B3")
    assert all(named(sheet, "rest of a column", {"sheet": "Orders", "cells": "B9:B21"}, x) for x in ("B9:B21", "B9:B")) and not any(named(sheet, "rest of a column", {"sheet": "Orders", "cells": "B9:B21"}, x) for x in ("B", "B2:B21", "B8:B21", "B9:B20"))
    assert named(sheet, "column", {"sheet": "Orders", "columns": ["B", "B"]}, "B2:B21") and not named(sheet, "column", {"sheet": "Orders", "columns": ["B", "B"]}, "B9:B21")
    assert all(named(sheet, "some columns", {"sheet": "Orders", "columns": ["A", "B"]}, x) for x in ("A:B", "A1:B21", "A2:B21")) and not any(named(sheet, "some columns", {"sheet": "Orders", "columns": ["A", "B"]}, x) for x in ("A", "A2:B20"))
    assert named(sheet, "block", {"sheet": "Orders", "cells": "A4:B9"}, "a4:b9") and not any(named(sheet, "block", {"sheet": "Orders", "cells": "A4:B9"}, x) for x in ("A4:B8", "4:9"))
    assert all(named(sheet, "results", {"sheet": "Orders", "cells": "C2:C21"}, x) for x in ("C", "C2:C21", "C1:C21")) and named(sheet, "results", {"sheet": "Orders", "cells": "D3"}, "D3") and not named(sheet, "results", {"sheet": "Orders", "cells": "D3"}, "D4")
    assert named({"kind": "pptx"}, "slide", {"slide": 2}, "3 title") and not named({"kind": "pptx"}, "slide", {"slide": 2}, "2 title")
    assert named(text, "some paragraphs", {"paragraphs": [4, 6]}, "4-6")
    rows = lambda *some: [{"change": "Bold", "file": "a", "tab": "Orders", "where": x, "value": ""} for x in some]
    assert [a["where"] for a in make.joined(rows("7", "8", "9:11"))] == ["7:11"] and [a["where"] for a in make.joined(rows("3, 7"))] == ["3", "7"] and [a["where"] for a in make.joined(rows("B and D"))] == ["B", "D"] and [a["where"] for a in make.joined(rows("B", "C:D"))] == ["B:D"]
    assert [a["where"] for a in make.joined([a | {"tab": ""} for a in rows("4", "5", "6 some words, and more")])] == ["4-5", "6 some words, and more"]


def test_numbers_that_are_missing_in_a_table_stand_in_another_file(person):
    known = json.loads((person / "files.json").read_text(encoding="utf-8"))
    p, found = picker(person), Counter()
    for path, places in p.places.items():
        for place in (x for x in places if x["kind"] == "corrected cell" and x["corrected"]["which"] == "missing"):
            source = known["files"][place["corrected"]["path"]]["tabs"][0]
            name = re.findall("“([^”]+)”", place["says"])[1]
            assert place["corrected"]["value"] in next(row for row in source["rows"] if row[0] == name) and place["holds"] == ""
            found[known["files"][path]["kind"]] += 1
    assert min(found["docx"], found["xlsx"]) >= 3


@pytest.mark.parametrize("lang, said, wrong", [
    ("en", "make row 12 bold", "digits"), ("en", "rename it to a_b", "signs"), ("en", "open the list.xlsx", "ending"), ("en", "ada moss wants this bold", "name of the person"), ("en", "make row twelve bold", ""),
    ("zh", "把第12行加粗", "digits"), ("zh", "make it bold", "only plain"), ("zh", "把这一行 highlight 一下", "not Chinese"), ("zh", "把第十二行加粗", ""),
])
def test_a_request_is_only_what_somebody_would_say(lang, said, wrong):
    known = {"lang": lang, "me": {"name": SAID[lang]["me"]}}
    assert wrong in make.unspoken(known, "", [], said) if wrong else make.unspoken(known, "", [], said) == ""


def test_a_name_on_the_screen_may_have_digits():
    known = {"lang": "en", "me": {"name": "Ada Moss"}}
    assert make.unspoken(known, "the tab Plan 2027", [], "open the tab Plan 2027") == ""
    assert "digits" in make.unspoken(known, "the tab Plan 2027", [], "take row 20")


def test_a_picture_with_a_line_of_its_own_moves_what_is_below_it():
    picture = lambda n, **more: {"at": {"paragraphs": [n, n]}, "name": "picture", "args": {"path": "a.png"} | more}
    bold = lambda *at: {"at": {"paragraphs": [*at]}, "command": "Bold"}
    after = lambda *steps: [s["at"].get("paragraphs", s["at"]) for s in make.moved([*steps])]
    assert after(picture(4), bold(7, 7)) == [[4, 4], [7, 7]] and after(picture(4, below=True), bold(7, 7), bold(4, 4), bold(3, 6)) == [[4, 4], [8, 8], [4, 4], [3, 7]]
    assert after(picture(4, below=True), picture(7, below=True), bold(8, 9), bold(5, 5)) == [[4, 4], [8, 8], [10, 11], [6, 6]]
    assert after(picture(4, below=True), {"at": {"table": 0, "cells": "A1:B1"}, "command": "MergeCells"})[1] == {"table": 0, "cells": "A1:B1"}
    whole, slide = {"at": {"paragraphs": "all"}, "command": "Bold"}, {"at": {"slide": 2}, "name": "picture", "args": {"path": "a.png", "below": True}}
    assert make.moved([picture(4, below=True), whole])[1] == whole and make.moved([slide, slide]) == [slide, slide]


def test_a_request_says_as_much_as_is_checked():
    known = {"lang": "en", "files": {"service records.xlsx": {"tabs": [{"name": "Visits", "top": 0, "headings": ["Name", "Fee"], "rows": [["Mina Falk", 12]]}]}}}
    row = {"function": "Italic", "place": {"kind": "row", "at": [{"sheet": "Visits", "rows": [2, 2]}], "says": "row 2, “Mina Falk”, in the tab “Visits”", "holds": "Mina Falk | 12"}}
    task = lambda change, **start: {"app": "scalc", "functions": [change["function"]], "goal": {"file": "service records.xlsx"}, "changes": [change], "start": start}
    assert "whole row" in make.slip(task(row), known, "in the service records, put mina falk in italics") and not make.slip(task(row), known, "put the row of mina falk in italics")
    assert not make.slip(task(row, selected=True), known, "put this in italics please") and not make.slip(task(row | {"function": "DeleteRows"}), known, "take mina falk out of the service records")
    assert "not clear" in make.slip(task(row | {"function": "DeleteRows"}), known | {"lang": "zh"}, "把 mina falk 那行的内容去掉") and not make.slip(task(row | {"function": "DeleteRows"}), known | {"lang": "zh"}, "把 mina falk 那行去掉")
    table = {"function": "DefinePrintArea", "place": {"kind": "table", "at": [{"sheet": "Visits", "cells": "A1:B2"}], "says": "the whole table in the tab “Visits”", "holds": "Name, Fee"}}
    for said in ("select the visits table so i can print just that", "print the whole visits table", "把就诊那张表打印出来"):
        assert "not clear" in make.slip(task(table), known, said)
    for said in ("please print only the visits table", "只打印就诊那张表", "我想打印就诊那张表，其他的都别打印"):
        assert "not clear" in make.slip(task(table), known, said)
    top = {"function": "FreezePanes", "place": {"kind": "headings and above", "at": [{"sheet": "Visits", "rows": [3, 3]}], "says": "row 3 with the headings and the 2 rows above it in the tab “Visits”", "holds": "Name, Fee"}}
    assert "headings is to stay" in make.slip(task(top), known, "keep the first two rows of the visits in sight") and not any(make.slip(task(top), known, said) for said in ("keep the first three rows of the visits in sight", "keep the headings of the visits and everything above them in sight"))
    assert not any(make.slip(task(table), known, said) for said in ("when i print the visits tab, only the table should come out", "set the print area to the visits table", "选中就诊那张表，把它设成打印区域", "打印的时候只要就诊那张表"))
    cell = {"place": {"kind": "cell", "at": [{"sheet": "Visits", "cells": "B2"}], "says": "cell B2, column “Fee” of the row “Mina Falk”, in the tab “Visits”", "holds": "12"}, "value": None}
    for function, short, said in (("DeleteCell", "take the fee of mina falk out", "take the fee of mina falk out so the ones below move up"), ("InsertCell", "for mina falk, put an empty cell at the top of the fee column and push the rest down", "put an empty cell where the fee of mina falk is and push the rest down"),
                                  ("InsertCell", "insert a new row at the fee of mina falk so that the rest moves down", "make room at the fee of mina falk so that the rest moves down a row"),
                                  ("InsertCell", "在 mina falk 的 fee 那格下面插一个空格，后面的往下挪", "在 mina falk 的 fee 那里空出一格，下面的往下挪一行"),
                                  ("FormatCellDialog font", "make the fee of mina falk ubuntu", "put the fee of mina falk in the ubuntu font"), ("ToggleSheetGrid", "take the borders of the cells away", "take the grey lines between the cells away"),
                                  ("FormatCellDialog color", "make the fee of mina falk blue", "make the text of mina falk's fee blue"), ("FormatCellDialog background", "make the fee of mina falk blue", "fill the fee of mina falk with blue"),
                                  ("CommonAlignJustified", "把 mina falk 的 fee 设成分散对齐", "把 mina falk 的 fee 设成两端对齐"),
                                  ("SortAscending", "sort the visits by fee", "sort the visits by fee, lowest on top"), ("SortDescending", "把就诊按 fee 排个序，让最靠前的排在最上面", "把就诊按 fee 从大到小排个序")):
        assert "not clear" in make.slip(task(cell | {"function": function}), known, short) and not make.slip(task(cell | {"function": function}), known, said)
    lined, rest = cell | {"function": "UnderlineDouble"}, row | {"place": {"kind": "column", "at": [{"sheet": "Visits", "columns": ["B", "B"]}], "says": "all cells in column B, “Fee”, except the one in row 2, “Mina Falk”, in the tab “Visits”", "holds": "Fee | 12"}}
    assert "takes away" not in make.slip(task(lined | {"place": lined["place"] | {"says": "the words “remove sand” in paragraph 1"}}), known, "make the words remove sand underlined twice")
    assert "takes away" in make.slip(task(lined), known, "take the double underline off the fee of mina falk") and "takes away" in make.slip(task(lined), known, "把 mina falk 那行 fee 的双下划线去掉")
    assert "where the cursor goes" in make.slip(task(lined), known, "underline the fee of mina falk twice and leave the cursor there") and not make.slip(task(lined), known, "underline the fee of mina falk twice")
    assert "nothing is selected" in make.slip(task(lined, cursor=True), known, "underline the selected cell twice") and not make.slip(task(lined, selected=True), known, "underline the selected cell twice")
    assert "stays as it is" in make.slip(task(rest), known, "put the fee column in italics") and not make.slip(task(rest), known, "put the fee column in italics, but not mina falk") and not make.slip(task(rest, selected=True), known, "put these in italics please")
    assert not any("stays as it is" in make.slip(task(rest), known, said) for said in ("把合计上面那些 fee 都设成斜体", "put fees one, three and four in italics", "从第二行开始把 fee 都设成斜体", "把 fee 都设成斜体，不过 mina falk 不用改"))
    beside = lambda function: task({"function": function, "place": {"kind": "beside the table", "at": [{"sheet": "Visits", "cells": "D2"}], "says": "the empty cell D2, to the right of the table, in the tab “Visits”", "holds": ""}, "value": {"formula": "=0", "words": "a number"}})
    assert "not the second" in make.slip(beside("formula SMALL"), known, "put a formula for the smallest fee into D2, I mean the second smallest") and not make.slip(beside("formula SMALL"), known, "put a formula for the second smallest fee into D2")
    assert "for all rows" in make.slip(beside("formula IF average"), known, "表格右边写公式，费用那列的总数比平均值大就写多") and not make.slip(beside("formula IF average"), known, "表格右边写公式，费用比平均值大就写多")
    packed = {"function": "view.move-to-trash", "place": {"kind": "file", "path": "Pictures/a.png", "says": "what is in the zip file now, but where it was before,"}, "value": None}
    pack = {"app": "files", "functions": ["view.move-to-trash"], "goal": {}, "changes": [packed], "start": {}}
    assert "not the zip file" in make.slip(pack, known, "zip the picture and throw the original zip file away") and not make.slip(pack, known, "zip the picture and throw the original away")


def test_a_request_says_which_of_the_paragraphs_below_a_heading_is_meant():
    text = {"blocks": [{"words": "Plan", "style": "Heading 1"}, {"words": "Water the beds early."}, {"words": "Check the pump."}, {"words": "Costs", "style": "Heading 1"}, {"words": "Hoses cost ten dollars."}, {"words": "Soil", "list": "bullets"}]}
    at = lambda n, part: {"kind": "paragraph", "at": [{"paragraphs": [n, n]}], "says": f"paragraph 1 in the part “{part}”", "holds": text["blocks"][n]["words"]}
    wrong = lambda n, part, said, function="Bold", this=False: make.of_several(at(n, part), text, function, said, this)
    assert "which of the paragraphs" in wrong(1, "Plan", "make the paragraph under plan bold") and "which of the paragraphs" in wrong(1, "Plan", "把 plan 下面那段加粗")
    assert not any(wrong(1, "Plan", said) for said in ("make the first paragraph under plan bold", "把 plan 下面第一段加粗", "under plan, make water the beds early bold", "make the pump paragraph bold"))
    assert wrong(1, "Plan", "make this paragraph under plan bold") and not wrong(1, "Plan", "make this paragraph under plan bold", this=True) and not wrong(1, "Plan", "make the text under plan normal again", "no Bold")
    assert not wrong(4, "Costs", "make the paragraph under costs bold") and "sounds like the end" in wrong(4, "Costs", "put the picture right below the costs section", "InsertGraphic")
    assert not wrong(4, "Costs", "put the picture below the paragraph on costs", "InsertGraphic")


GARDEN = {"kind": "docx", "blocks": [
    {"words": "Garden Notes", "style": "Title"}, {"words": "Pump", "style": "Heading 1"}, {"words": "The pump needs a filter. Clean it in spring."}, {"words": "Order a second filter for the summer."},
    {"words": "Costs per Month", "style": "Heading 1"}, {"words": "Every filter costs ten dollars."}, {"words": "filtering sand", "list": "bullets"}, {"table": [["Part", "Price"], ["Filter", "10"]]},
]}


def test_a_search_comes_across_words_inside_others_and_in_tables_and_a_reader_only_minds_whole_ones():
    assert functions.found(GARDEN, "filter") == [2, 3, 5, 6, 7] and functions.standing(GARDEN, "filter") == [2, 3, 5, 7]
    some = {(p["at"][0]["paragraphs"][0], p["at"][0]["words"]): p for p in functions.few_words(GARDEN, ("filter", "second filter", "pump", "clean", "Every filter costs ten"))}
    assert some[5, "filter"]["found"] == [3, 5] and some[5, "filter"]["says"] == "the word “filter” in paragraph 1 in the part “Costs per Month”" and some[3, "second filter"]["found"] == [1, 1]
    assert {*some} == {(2, "filter"), (2, "pump"), (3, "filter"), (3, "second filter"), (5, "filter")} and some[2, "pump"]["found"] == [2, 2]
    assert [make.elsewhere_too(GARDEN, some[5, "filter"]["at"][0])[n]["paragraphs"] for n in (0, 1, 2)] == [[2, 2], [3, 3], [6, 6]]


@pytest.mark.parametrize(("n", "words", "said", "wrong"), [
    (5, "filter", "Make the word filter red in the costs section.", "which paragraph"), (5, "filter", "Make the word filter red in the text below costs.", ""), (5, "filter", "Make the word filter red.", "in which part"), (5, "filter", "In the pump section, make filter red.", "in which part"),
    (2, "filter", "Under pump, cross out the word filter.", "which paragraph"), (3, "filter", "In the second paragraph under pump, cross out filter.", ""), (3, "filter", "Cross out filter where it comes up the second time.", ""),
    (2, "filter", "Cross out the first filter.", ""), (3, "filter", "Cross out the first filter.", "counts these words wrongly"), (2, "filter", "Cross out the first filter under pump.", "counts from the top"),
    (3, "filter", "Cross out filter, the second time it is mentioned.", ""), (3, "filter", "Cross out the third mention of filter.", "counts these words wrongly"), (3, "filter", "In the pump part, cross out the second mention of filter.", "counts from the top"), (2, "filter", "Cross out filter where it first appears.", ""), (5, "ten dollars", "Make ten dollars bold.", ""),
])
def test_a_request_says_in_which_of_several_places_a_few_words_are_meant(n, words, said, wrong):
    place = {"kind": "words", "at": [{"paragraphs": [n, n], "words": words}], "says": "", "holds": GARDEN["blocks"][n]["words"]}
    why = make.one_of_them(place, GARDEN, said)
    assert wrong in why and bool(why) == bool(wrong)


def test_the_places_of_the_same_words_are_counted_in_chinese_too():
    text = {"blocks": [{"words": "值班安排", "style": "Heading 1"}, {"words": "监控室每天有人值班。"}, {"words": "设备检查", "style": "Heading 1"}, {"words": "先看监控室的屏幕。"}, {"words": "再锁好监控室。"}]}
    why = lambda n, said: make.one_of_them({"at": [{"paragraphs": [n, n], "words": "监控室"}]}, text, said)
    assert not any((why(1, "把值班安排下面的监控室加粗"), why(3, "把第二次出现的监控室加粗"), why(4, "把最后一个监控室加粗"), why(4, "设备检查下面第二段的监控室加个下划线")))
    assert "in which part" in why(1, "把监控室加粗") and "which paragraph" in why(4, "把设备检查里的监控室加粗") and "wrongly" in why(4, "把第二处监控室加粗")


NUMBERED = {"kind": "docx", "blocks": [
    {"words": "一、教学回顾", "style": "Heading 1"}, {"words": "这学期一共上了四十节课。"}, {"words": "五、资源共享", "style": "Heading 1"}, {"words": "同事之间常常分享课件。"}, {"words": "课件放在一个文件夹里。"}, {"table": [["名称", "数量"], ["课件", "9"]]},
]}


@pytest.mark.parametrize(("n", "said", "wrong"), [
    (4, "把第五部分资源共享里第二段的课件加粗", ""), (4, "把第二部分资源共享里第二段的课件加粗", "another part"), (4, "把资源共享里第一段的课件加粗", "another paragraph"), (4, "把五、资源共享下面第二个段落里的课件加粗", ""), (3, "把资源共享那一节第一自然段的课件加粗", ""),
    (4, "在第五节课讲的资源共享里，把第二段的课件加粗", ""),
])
def test_a_request_numbers_paragraphs_and_parts_as_they_are(n, said, wrong):
    place = {"kind": "words", "at": [{"paragraphs": [n, n], "words": "课件"}], "says": f"the words “课件” in paragraph {n - 2} in the part “五、资源共享”"}
    task = {"app": "swriter", "goal": {"file": "a.docx"}, "changes": [{"function": "Bold", "place": place, "value": None}]}
    why = make.misnumbered(task, {"files": {"a.docx": NUMBERED}}, said)
    assert wrong in why and bool(why) == bool(wrong)


def test_the_parts_of_a_text_without_numbers_are_counted():
    task = lambda at, says: {"app": "swriter", "goal": {"file": "a.docx"}, "changes": [{"function": "Bold", "place": {"kind": "words", "at": [at], "says": says}, "value": None}]}
    why = lambda n, said: make.misnumbered(task({"paragraphs": [n, n], "words": "filter"}, "the word “filter” in paragraph 1 in the part “Costs per Month”"), {"files": {"a.docx": GARDEN}}, said)
    assert not any((why(5, "Make filter bold in the first paragraph of the second section."), why(5, "In part two, make filter bold."), why(5, "Move filter in the costs per month section one place up.")))
    assert "stands in the part" in why(5, "In the costs per month section of the first paragraph, make filter bold.") and not why(5, "In the first paragraph of the costs per month section, make filter bold.")
    assert "another part" in why(5, "Make filter bold in the first section.") and "another paragraph" in why(5, "Make filter bold in paragraph two under costs per month.")
    assert not make.misnumbered(task({"table": 0, "cells": "A2"}, "row 2 of the table in the part “Costs per Month”"), {"files": {"a.docx": GARDEN}}, "In the second section, make the first row of the table bold.")


@pytest.mark.parametrize(("said", "wrong"), [
    ("In the second table, make the row with seeds bold.", True), ("Make the row with seeds bold in table two.", True), ("把第二个表格里种子那一行加粗", True), ("把第二张表里种子那一行加粗", True),
    ("In the first table, make the row with seeds bold.", False), ("Make the second table row bold.", False), ("Make the second row of the table bold.", False), ("把第一个表格里第二行加粗", False), ("把表格第二行加粗", False),
])
def test_a_request_numbers_a_table_as_it_is(said, wrong):
    place = {"kind": "table row", "at": [{"table": 0, "cells": "A2"}], "says": "row 2 of the table in the part “Costs per Month”, “seeds, 12”"}
    why = make.misnumbered({"app": "swriter", "goal": {"file": "a.docx"}, "changes": [{"function": "Bold", "place": place, "value": None}]}, {"files": {"a.docx": GARDEN}}, said)
    assert ("another table" in why) == wrong and bool(why) == wrong


def test_a_single_word_is_whole_and_no_word_for_a_place():
    text = {"kind": "docx", "blocks": [{"words": "Care", "style": "Heading 1"}, {"words": "The self-care plan names the garden's owner before the owner of the pump, and it is a good plan for all of them."}]}
    assert {p["at"][0]["words"] for p in functions.few_words(text, ("care", "garden", "before", "pump", "plan names"))} == {"pump", "plan names"}


@pytest.mark.parametrize(("function", "said", "wrong"), [
    ("Strikeout", "给资源共享第二段的文件夹加个删除线，就是下面划一条线那种", True), ("Strikeout", "把资源共享第二段的文件夹划掉", False), ("UnderlineSingle", "在资源共享第二段的文件夹底下划一条线", False), ("UnderlineSingle", "给资源共享第二段的文件夹加个下划线，就是中间划一下", True),
])
def test_a_line_through_some_words_is_none_under_them(function, said, wrong):
    task = {"app": "swriter", "goal": {"file": "a.docx"}, "changes": [{"function": function, "place": {"kind": "words", "at": [{"paragraphs": [4, 4], "words": "文件夹"}], "says": "the words “文件夹” in paragraph 2 in the part “五、资源共享”"}, "value": None}]}
    known = {"lang": "zh", "files": {"a.docx": NUMBERED}}
    assert ("another line" in make.slip(task, known, said)) == wrong
    assert "another line" not in make.slip(task | {"changes": [*task["changes"], {"function": "UnderlineDouble", "place": {"kind": "title", "says": "the title", "at": [{}]}, "value": None}]}, known, said)


def test_a_request_counts_the_characters_of_a_few_words_and_names_a_footnote():
    task = {"app": "swriter", "goal": {"file": "a.docx"}, "changes": [{"function": "InsertFootnote", "place": {"kind": "words", "at": [{"paragraphs": [4, 4], "words": "文件夹"}], "says": "the words “文件夹” in paragraph 2 in the part “五、资源共享”"}, "value": "放在桌面上"}]}
    why = lambda said: make.slip(task, {"lang": "zh", "files": {"a.docx": NUMBERED}}, said)
    assert not why("在资源共享第二段的文件夹三个字后面加个脚注，写放在桌面上") and not why("在资源共享第二段的文件夹这几个字后面加个脚注，写放在桌面上")
    assert "not the first or second what" in why("在第二出现的文件夹后面加个脚注，写放在桌面上")
    assert "more or fewer" in why("在资源共享第二段的文件夹这两个字后面加个脚注，写放在桌面上") and "not clear" in why("在资源共享第二段的文件夹后面加个注，写放在桌面上")


@pytest.mark.parametrize(("words", "said", "heard"), [
    ("Order more hoses", "Add a comment to pump that says order more hoses and make filter bold.", False), ("Order more hoses", "Add a comment to pump that says order more hoses. And make filter bold.", True), ("Order more hoses", "Add the comment order more hoses to pump.", True),
    ("春天再买水管", "给水泵加个批注，写春天再买水管还有把滤网加粗", False), ("春天再买水管", "给水泵加个批注，写春天再买水管，还有把滤网加粗", True),
])
def test_what_is_to_be_typed_has_an_end_that_can_be_heard(words, said, heard):
    assert make.goes_on(words, said) is not heard


def test_a_few_words_have_to_be_found_first_and_nobody_picks_out_half_a_name(person, monkeypatch):
    monkeypatch.setattr(make, "TWICE", 0.6)
    p = picker(person)
    texts = {path: p.known["files"][path] for path in p.free("swriter")}
    notes = {"InsertAnnotation": "ask Tom about it", "InsertFootnote": "as agreed in May"}
    p.marked = {path: {w: notes for b in f["blocks"] if "style" not in b for w in functions.phrases(b.get("words", ""))[::3]} for path, f in texts.items()}
    tasks = make.pick(p, 40, 5, ("few-words",))[0]
    assert len(tasks) > 8 and all(t["what"] == "few words" and t["refused"] and t["begins"] not in make.THIS for t in tasks)
    assert {c["function"] for t in tasks if "pair" not in t for c in t["changes"]} <= {*make.FEW_WORDS}
    file = lambda t: p.known["files"][t["goal"]["file"]]
    for place, text in ((c["place"], file(t)) for t in tasks for c in t["changes"]):
        nth, many = place["found"]
        assert functions.found(text, place["at"][0]["words"])[nth - 1] == place["at"][0]["paragraphs"][0] and many <= functions.MOST_FOUND
        assert ("which of them is meant" in make.which_one(text, place)) == (len(functions.standing(text, place["at"][0]["words"])) > 1)
    two = [t for t in tasks if len(t["changes"]) == 2]
    assert two and all(t["changes"][0]["place"]["at"][0]["paragraphs"] != t["changes"][1]["place"]["at"][0]["paragraphs"] and t.get("together", False) == (len({*t["functions"]}) == 1) for t in two if "pair" not in t)
    judged = lambda answer: make.cut_out(tasks[0] | {"changes": tasks[0]["changes"][:1]}, Says({"judged": answer}))
    assert not judged("whole") and "(cut)" in judged("cut") and "(empty)" in judged("empty") and not make.cut_out(tasks[0] | {"what": ""}, Says())
    assert {c["value"] for t in tasks for c in t["changes"] if c["function"] in notes} <= {*notes.values()}
    named = lambda what, *some: "FontDialog color = " in make.answers(tasks[0] | {"what": what, "functions": [*some]}, p.known)[0]
    assert named("few words") and named("", "FontDialog color") and not named("", "Bold")
    assert make.answers(tasks[0], p.known)[1]["properties"]["value"] == {"type": "string"}


def test_what_a_model_would_mark_stands_in_the_text_and_its_notes_can_be_said():
    answers = {"words": [" second filter, ", "ten euros"], "again": ["filter"], "single": []}, {"words": ["second filter"], "again": [], "single": ["pump"]}, {"notes": [{"words": "filter", "comment": "Check the size first.", "footnote": "costs 10 dollars"}, {"words": "pump", "comment": "why", "footnote": "bought in the spring"}]}
    assert make.marked(GARDEN, Says(*answers), 1) == {"second filter": {}, "filter": {"InsertAnnotation": "Check the size first"}, "pump": {"InsertFootnote": "bought in the spring"}}


@pytest.mark.parametrize(("said", "wrong"), [("去汇总那个表，把标题加粗", True), ("打开汇总，把里面的表格删掉", False), ("在汇总表示的部分加粗标题", False), ("open the 汇总 spreadsheet and make the title bold", True), ("去花费那个表，把标题加粗", False)])
def test_nobody_calls_a_document_a_spreadsheet(said, wrong):
    known = {"lang": "zh", "files": {"汇总.docx": {"kind": "docx", "blocks": [{"words": "一年", "style": "Title"}]}, "花费.xlsx": {"kind": "xlsx", "tabs": []}}}
    task = {"app": "swriter", "goal": {"file": "汇总.docx"}, "start": {}, "functions": ["Bold"], "changes": [{"function": "Bold", "place": {"kind": "title", "at": [{"paragraphs": [0, 0]}], "says": "the title of the document"}, "value": None}]}
    assert ("is no spreadsheet" in make.slip(task, known, said)) == wrong


def test_whoever_knows_the_program_uses_its_most_common_word():
    task = {"app": "swriter", "goal": {"file": "a.docx"}, "changes": [{"function": "UnderlineSingle"}]}
    assert "下划线" in make.worded(task | {"words": "name"}, "zh")[0] and "单线" not in make.worded(task | {"words": "name"}, "zh")[0] and "单线" in make.worded(task | {"words": "outcome"}, "zh")[0]
    assert not make.worded(task | {"words": "name", "changes": [{"function": "FontDialog color"}]}, "zh")


def test_the_other_way_to_delete_begins_with_the_same_screen_and_ends_in_another_way(person, monkeypatch):
    monkeypatch.setattr(make, "PAIRED", 1)
    p = picker(person)
    tasks = {t["id"]: t for t in make.pick(p, 24, 3, ("deleting",))[0]}
    pairs = [(t, tasks[t["pair"]]) for t in tasks.values() if not t["id"].endswith("-near")]
    assert len(pairs) > 15
    for one, other in pairs:
        assert one["start"] == other["start"] and one["changes"][0]["place"] == other["changes"][0]["place"] and {f.split()[0] for t in (one, other) for f in t["functions"]} == {"view.move-to-trash", "view.delete-permanently-menu-item"}
        [trash], [good] = sorted((t["goal"]["ways"] for t in (one, other)), key=lambda ways: -len(ways[0]))
        assert {k: v for k, v in trash.items() if v is None} == good and any(k.startswith("trash ") for k in trash)


@pytest.mark.parametrize(("function", "said", "wrong"), [
    ("view.move-to-trash", "put the boat photo in the trash", ""), ("view.move-to-trash", "delete the boat photo for good", "for good"), ("view.move-to-trash several", "把这三张照片彻底删掉", "for good"), ("view.move-to-trash", "把船的照片删掉", ""),
    ("view.move-to-trash", "put boat dot jpg in the trash", "ending of a file"), ("view.move-to-trash", "把boat.jpg放进回收站", "ending of a file"),
    ("view.delete-permanently-menu-item", "delete the boat photo", "not clear"), ("view.delete-permanently-menu-item", "delete the boat photo and don't put it in the trash", ""), ("view.delete-permanently-menu-item folder", "把船的文件夹删掉，不要放进回收站", ""), ("view.delete-permanently-menu-item", "把船的照片删掉", "not clear"),
    ("rm", "delete the boat photo", "not clear"), ("rm", "delete the boat photo for good", ""), ("rm several", "把图片都彻底删掉", ""), ("rm folder", "delete the boats folder for good", "not clear"), ("rm folder", "delete the boats folder for good with everything in it", ""),
])
def test_a_request_tells_the_trash_from_deleting_for_good(function, said, wrong):
    app, begun = ("files", "folder") if function.startswith("view.") else ("terminal", "terminal")
    task = {"app": app, "functions": [function], "start": {begun: "Pictures"}, "goal": {"ways": [{}]}, "changes": [{"function": function, "place": {"kind": "file", "path": "Pictures/boat.jpg", "says": ""}, "value": None}]}
    why = make.slip(task, {"lang": "zh" if functions.chinese(said) else "en", "files": {}}, said)
    assert wrong in why and bool(why) == bool(wrong)


def test_every_shade_that_looks_like_what_was_asked_for_is_right():
    assert len(colors.PALETTE) == 120 and all(colors.names(color)[0] == name for name, color in colors.COLORS.items())
    assert {(a, b) for a in colors.COLORS for b in colors.COLORS if a != b and colors.counts(a, b)} == {("indigo", "purple"), ("dark red", "red"), ("dark green", "green")}
    gray = lambda color: (299 * (color >> 16) + 587 * (color >> 8 & 255) + 114 * (color & 255)) // 1000
    assert all(255 - gray(color) > 16 for color in colors.COLORS.values()) and all(gray(colors.COLORS[name]) > 16 for name in colors.INKS)
    right = lambda asked: {name for name, color in colors.PALETTE.items() if compare.same("sheet A.B2.CellBackColor", colors.tone(color), colors.tone(colors.COLORS[asked]))}
    assert right("light blue") == {f"Light Blue {n}" for n in (1, 2, 3, 4)} and right("dark blue") == {"Dark Blue 2"} and right("blue") == {"Blue", "Dark Blue 1"}
    assert "Dark Orange 3" in right("brown") and "Dark Orange 3" not in right("orange") and right("teal") == {"Teal"}
    letters = lambda color: [["Text", "Paid", [100.0, "NONE", 0, 0, 0, colors.tone(color), -1]]]
    asked, other = letters(colors.COLORS["dark green"]), letters(colors.PALETTE["Dark Green 3"])
    assert asked != other and compare.same("text.0.portions", other, asked) and not compare.same("text.0.portions", letters(colors.COLORS["green"]), asked)
    assert compare.reached({"text.0.portions": (None, other)}, {"text.0.portions": (None, asked)}) and not compare.reached({"text.0.portions": (None, other), "text.1": ("a", "b")}, {"text.0.portions": (None, asked)})
    assert not desk.Started._aside("a.docx: text.0.portions", letters(0), other, {"a.docx: text.0.portions": asked}) and desk.Started._aside("a.docx: text.0.portions", letters(0), letters(0xFFFF00), {"a.docx: text.0.portions": asked})


def test_a_request_names_the_color_that_is_meant():
    known = {"lang": "en", "files": {"a.xlsx": {"kind": "xlsx", "tabs": [{"name": "A", "title": "", "top": 1, "headings": ["Item", "Price", "Stock"], "rows": [["Lamp", 20, 3], ["Chair", 35, 1]]}]}}}
    task = lambda color: {"app": "scalc", "goal": {"file": "a.xlsx"}, "changes": [{"function": "FormatCellDialog background", "value": color, "place": {"kind": "header", "at": [{"sheet": "A", "cells": "A1:C1"}]}}]}
    fits = lambda color, said: not make.slip(task(color), known, said)
    assert all(fits("lime", said) for said in ("make the background of the headings lime green", "把表头的背景改成青柠色", "把表头的底色改成黄绿色")) and not fits("lime", "把表头的背景改成浅绿色")
    assert fits("light green", "把表头的背景改成浅绿色") and fits("dark green", "把表头的背景改成墨绿色") and not fits("green", "把表头的背景改成墨绿色")
    assert fits("brick", "give the headings a brick red background") and not fits("red", "give the headings a brick red background") and not fits("gold", "把金额那几列的表头背景标出来")
    assert fits("pink", "把表头的背景改成粉色") and fits("dark blue", "make the heading cells navy blue") and not fits("blue", "make the heading cells navy blue")
    assert {make.colors.said(said) == {name} for said, name in (("藏青色", "dark blue"), ("洋红", "magenta"), ("靛蓝色", "indigo"), ("light grey", "light gray"), ("深棕色", "brown"), ("橘黄色", "orange"), ("金黄色", "gold"))} == {True}


def test_slips_that_the_reading_model_lets_pass_are_refused():
    slides = [{"title": t} for t in ("Welcome", "Rule One", "Rule Two", *(f"Part {c}" for c in "ABCDEFGHIJKLMNOPQRSTUV"))]
    known, up = {"lang": "en", "files": {"a.pptx": {"slides": slides}}}, {"app": "simpress", "goal": {"file": "a.pptx"}, "changes": [{"function": "MoveSlideUp", "place": {"kind": "slide", "at": [{"slide": 2}]}}]}
    assert make.slip(up, known, "move rule two up by one") == "" and "another slide" in make.slip(up, known, "move this right after rule one")
    assert not any(make.slip(up, known, said) for said in ("move slide three before slide two", "move the third slide up by one, so that it is the second one"))
    assert all("one place" in make.slip(up, known, said) for said in ("move slide three to right before slide eleven", "make slide three the twenty-first slide", "move slide three before the current slide"))
    assert make.slides_in("把第三张移到第十二张前面，第二十一页不动", "zh", 25) == {2, 11, 20} and make.slides_in("Slide twenty-one goes before the first slide", "en", 25) == {20, 0}
    text = {"app": "simpress", "goal": {"file": "a.pptx"}, "changes": [{"function": "Bold", "place": {"kind": "slide body", "at": [{"slide": 1, "shape": 1}]}}]}
    assert make.slip(text, known, "make this text bold") == "" and "more than one line" in make.slip(text, known, "make this line bold") and make.slip(text, known, "把这行字加粗")
    letters = {"app": "simpress", "goal": {"file": "a.pptx"}, "changes": [{"function": "FontDialog color", "value": "yellow", "place": {"kind": "slide title", "at": [{"slide": 1, "shape": 0}]}}]}
    assert "behind it" in make.slip(letters, known, "highlight the title of slide two yellow") and not make.slip(letters, known, "make the letters of the highlighted title of slide two yellow")
    assert "too short" in make.slip(text, known, "Year") and "too short" in make.slip(text, known, "加粗吧")
    table = {"app": "swriter", "goal": {"file": "a.docx"}, "changes": [{"function": "InsertTable", "place": {"kind": "paragraph", "says": "paragraph 1", "at": [{}]}}, {"function": "MergeCells", "place": {"kind": "cells", "says": "the first two cells of row 4 of the table in the document", "at": [{}]}}]}
    assert "two tables" in make.slip(table, known, "put a small table after the first paragraph and merge the first two cells of row four of that table")
    assert not make.slip(table, known, "put a small table after the first paragraph, and merge monday and tuesday in the schedule")
    assert make.slip(text, known, "make it bold, in a casual tone") and make.slip(text, known, "make it bold, and write numbers as digits, not words") and "the bar at the top" in make.slip(text, known, "make the title bar bold")
    assert "out loud" in make.slip(text, known, "make GGTTACCTTGTTACGACTT bold") and "out loud" in make.slip(text, known, "在 1.08E-3 那一页把这一列加粗") and "out loud" in make.slip(text, known, "把 YS202704248892 这几个字加粗")
    named = lambda name: {"lang": "en", "files": {f"Documents/{'a long name ' * 5}.xlsx": {"tabs": [{"name": name}]}, "Documents/short.docx": {}}}
    assert "is open" in make.slip(text, named("Active"), "in the active tab, make it bold") and not make.slip(text, named("Fees"), "in the active tab, make it bold") and not make.slip(text, named("Active"), "in the tab called Active, make it bold")
    assert "cut off" in make.slip(text, named("Fees"), f"open {'a long name ' * 5}and make it bold") and not make.slip(text, named("Fees"), "open a long name and make it bold")
    paper = {"files": {"Trusting the Resilient Verificat.docx": {"title_of_source": "Trusting the Resilient Verification of Storage"}, "Publication Policy.docx": {"title_of_source": "Publication Policy"}}}
    assert "no word" in make.slip(text, paper, "in the resilient verificat document, make it bold") and not make.slip(text, paper, "in the document about resilient verification, make it bold") and not make.slip(text, paper, "in the publication policy, make it bold")
    last = {"app": "simpress", "goal": {"file": "a.pptx"}, "changes": [{"function": "MoveSlideLast", "place": {"kind": "slide", "at": [{"slide": 1}]}}]}
    assert "whole slide" in make.slip(last, known, "make sure the text on slide two is the last slide") and not make.slip(last, known, "make slide two the last one")
    under = {"changes": [{"function": "formula MAX", "place": {"kind": "under a column", "says": ""}}], "app": "scalc", "goal": {}}
    assert "where" in make.slip(under, known, "put the biggest number of the fees in that column") and not make.slip(under, known, "put the biggest number under the fees") and not make.slip(under, known, "在合计那里写上最大的数")
    assert all("numbers" in make.slip(text, known, said) for said in ("把这些字加粗，数字要写成中文大写", "用中文数字算一下有几个", "make it bold and put the numbers in words"))
    assert not make.slip(text, known, "切换数字锁定或大写锁定的时候给个提示音") and not make.slip(text, known, "把数字那一列里的字加粗")
    picture = {"app": "simpress", "goal": {"file": "a.pptx"}, "changes": [{"function": "InsertGraphic", "place": {"kind": "slide", "at": [{"slide": 1}]}}]}
    assert make.slip(picture, known, "replace the picture there with the red boat") and make.slip(picture, known, "put the picture of the red boat there") == "" and "not clear" in make.slip(picture, known, "put the red boat there")
    chart = lambda kind: {"app": "scalc", "goal": {"file": "a.xlsx"}, "changes": [{"function": "InsertObjectChart", "value": {"type": kind}, "place": {"kind": "chart columns", "at": [{"sheet": "A", "cells": "A1:B9"}]}}]}
    sheet = {"lang": "zh", "files": {"a.xlsx": {"kind": "xlsx", "tabs": [{"name": "A", "top": 1, "headings": ["a", "b"], "rows": [["a", 1]] * 8}]}}}
    says = lambda kind, said: make.slip(chart(kind), sheet, said)
    assert not says("column", "用这两列做一张柱状图") and not says("bar", "用这两列做一张条形图") and not says("bar", "make a bar chart") and says("bar", "用这两列做一张柱状图") and says("column", "用这两列做一张条形图")


def test_most_people_do_not_know_what_a_function_is_called():
    known = {"lang": "en", "files": {"a.docx": {"kind": "docx", "blocks": [{"style": "Heading 1", "words": "1. Next Steps"}, {"words": "Call Tom."}]}}}
    task = {"app": "swriter", "goal": {"file": "a.docx"}, "functions": ["CommonAlignJustified"], "words": "outcome", "changes": [{"function": "CommonAlignJustified", "place": {"kind": "paragraph", "at": [{"paragraphs": [1, 1]}], "says": "paragraph 1"}}]}
    [name, *_] = make.names_of(task, "en")
    assert "does not know" in make.slip(task, known, f"please have the first paragraph {name}") and not make.slip(task | {"words": "name"}, known, f"please have the first paragraph {name}") and not make.slip(task, known, "make the first paragraph even on both sides")
    assert name in make.worded(task, "en")[0] and make.worded(task, "en") != make.worded(task | {"words": "name"}, "en")
    assert make.nameless(["it says “x”, and this person does not know that it is called that"] * 3) and not make.nameless(["it sounds vague"] * 4)


def test_slips_that_only_whoever_reads_the_file_can_see():
    known = {"lang": "en", "files": {"a.docx": {"kind": "docx", "blocks": [{"words": "Plans", "style": "Title"}, {"words": "1. Next Steps", "style": "Heading 1"}]}, "a.xlsx": {"kind": "xlsx", "tabs": []}}}
    task = lambda function, kind, says, app="swriter", **more: {"app": app, "goal": {"file": "a.docx"}, "functions": [function], "changes": [{"function": function, "place": {"kind": kind, "at": [{"paragraphs": [1, 1]}], "says": says}, "value": more.pop("value", None)}], "start": {}} | more
    heading = task("Italic", "heading", "the heading “1. Next Steps”")
    assert "one line" in make.slip(heading, known, "make the next steps section italic") and not make.slip(heading, known, "make the heading next steps italic")
    row = task("DeleteRows", "table row", "row 3 of the table in the document, “Boots, 12”")
    assert "which row" in make.slip(row, known, "delete that row from the table") and not make.slip(row, known, "delete the row with the boots") and not make.slip(row, known, "delete the third row of the table") and not make.slip(row | {"start": {"selected": True}}, known, "delete this row please")
    paper = task("InsertGraphic", "paragraph", "paragraph 1")
    assert "insert picture" in make.slip(paper, known, "add red boat under the first paragraph") and not make.slip(paper, known, "add the picture red boat under the first paragraph")
    day = task("look up", "corrected cell", "the empty cell", value={"value": "2026-05-24"})
    assert "another day" in make.slip(day, known, "write May twenty-first there") and not make.slip(day, known, "write the twenty-fourth of May there")
    below = lambda name, said: "below that row" in make.slip(task("look up", "corrected cell", f"the empty cell under “Fee” in row 3, “{name}”, of the table in the document", value={"value": 12}), known, said)
    assert below("Red Boat", "put the fee from the price list under red boat") and not below("Red Boat", "put the fee for red boat from the price list there") and not below("Red Boat", "look for red boat, and put its fee under fee")
    assert below("通讯网络", "把年度开支里的预算金额填到通讯网络下面") and not below("通讯网络", "把年度开支里通讯网络的预算金额填到第三行预算金额下面")
    share = task("formula share", "beside the table", "the empty cell F2", app="scalc", value={"formula": "=A1/A9"})
    assert "percent" in make.slip(share, known, "show in F2 what percentage that is") and not make.slip(share, known, "show in F2 what share of the whole that is") and not make.slip(share | {"functions": ["formula share", "NumberFormatPercent"]}, known, "show in F2 what percentage that is")
    several = {"app": "simpress", "goal": {"file": "a.pptx"}, "functions": ["Bold", "HeaderAndFooter number"], "changes": [{"function": "Bold", "place": {"kind": "slide title", "at": [{"slide": 1, "shape": 0}], "says": "the title of slide 2, “Rule One”"}}, {"function": "HeaderAndFooter number", "place": {"kind": "all slides", "at": [{"slide": 0}], "says": "all slides"}}]}
    assert make.swapped(several | {"request": "number every slide and then make the title rule one bold"}) and not make.swapped(several | {"request": "make the title rule one bold and number every slide"})
    moved = {"changes": [{"place": {"says": says}} for says in ("the file “Red Boat.png” in the trash", "the folder “Plans” in the folder “Documents”")]}
    assert make.swapped(moved | {"request": "trash the plans folder and bring back red boat"}) and not make.swapped(moved | {"request": "bring back red boat and trash the plans folder"})


def test_a_name_is_said_as_it_stands_there_except_for_the_little_words():
    known = {"lang": "zh", "files": {"202609_water_bill.pdf": {}}}
    task = lambda name, function="view.move-to-trash": {"app": "files", "goal": {}, "functions": [function], "changes": [{"function": function, "place": {"kind": "file", "at": [{}], "says": f"the file “{name}” in the folder “Downloads”"}}]}
    assert all("not quite the name" in make.slip(task(name), known, f"把{said}扔进回收站") for name, said in (("秋天银杏叶.png", "秋天天银杏叶"), ("枝头跳跃的麻雀.png", "枝跳跃的麻雀"), ("项目归档", "项目存档")))
    assert not any(make.slip(task(name), known, f"把{said}扔进回收站") for name, said in (("住院天数.xlsx", "住院的天数"), ("配件与耗材.txt", "配件耗材"), ("项目归档", "项目归档"), ("202609_water_bill.pdf", "二零二六零九水费单")))
    assert "nowhere" in make.slip(task("202609_water_bill.pdf"), known, "把二二六零九水费单扔进回收站")
    assert "is no number" in make.slip(task("项目归档"), known, "把三五千九十二三二的项目归档扔进回收站") and not any(make.slip(task("项目归档"), known, f"把{n}的项目归档扔进回收站") for n in ("三千五百九十二", "一万二千三百", "十二万零五百", "一百零八", "二百一十五"))
    assert "emptying" in make.slip(task("项目归档"), known, "把项目归档清空到回收站") and not make.slip(task("", "win.empty-trash"), known, "把回收站清空一下")


def test_a_row_is_told_by_its_name_or_its_number():
    task = lambda name, **start: {"start": start, "changes": [{"place": {"at": [{"sheet": "Costs", "cells": "C4"}], "says": f"cell C4, column “Fee” of the row “{name}”, in the tab “Costs”"}}]}
    missing = lambda name, said, lang="en", **start: make.rowless(task(name, **start), {"lang": lang}, said)
    assert missing("Harbour Garage", "make that fee bold") and not missing("Harbour Garage", "make this fee bold", selected={"cells": "C4"})
    assert not any(missing("Harbour Garage", f"make the fee {where} bold") for where in ("of the garage", "in row four", "in the last row"))
    assert missing("2027-11-10", "make the fee of the ninth of November bold") and not missing("2027-11-10", "make the fee of the tenth of November bold") and not missing("2028年5月", "把二零二八年五月的费用加粗", "zh")


def test_nobody_speaks_of_a_window_that_is_not_there():
    task = {"app": "swriter", "goal": {"file": "a.docx"}, "functions": ["Bold"], "changes": [{"function": "Bold", "place": {"kind": "title", "at": [{}], "says": "the title"}}], "start": {}}
    known = {"lang": "en", "files": {"a.docx": {"kind": "docx", "blocks": []}}}
    assert "not there" in make.slip(task, known, "close that dialog and make the title bold") and not make.slip(task | {"start": {"keys": [["ctrl", "f"]]}}, known, "close that dialog and make the title bold")
    assert not make.slip(task, known | {"files": {"Dialog with Neighbours.docx": {}}}, "make the title bold in dialog with neighbours")


def test_what_a_program_would_change_is_there_as_it_is_said(person):
    p = picker(person)
    path = next(path for path in p.known["files"] if SAID[p.known["lang"]]["devices"] in path)
    [t] = p.known["files"][path]["tabs"]
    codes, own = {x["kind"]: (cell, x["value"]) for cell, x in t["codes"].items()}, plan(p.known["lang"])["codes"]
    assert len(t["codes"]) == 2 * len(own.keys() & {"zeros", "parts", "version", "month", "place"}) and codes["zeros"][1].startswith("0") and "/" in codes["parts"][1] and codes["version"][1].endswith("0")
    column = lambda cell: [row[ord(cell[0]) - 65] for row in t["rows"]]
    assert all(t["rows"][int(cell[1:]) - 2][ord(cell[0]) - 65] == "" for cell in t["codes"]) and own["places"][codes["place"][1]] in column(codes["place"][0]) and codes["place"][1] not in column(codes["place"][0])
    known, cell = p.known, codes["zeros"][0]
    place = next(x for x in p.places[path] if x["kind"] == "cell for a code" and x["at"][0]["cells"] == cell)
    value = functions.a_code(p.rng, known, known["files"][path], place)
    task = {"app": "scalc", "goal": {"file": path}, "functions": ["type as it is"], "start": {}, "changes": [{"function": "type as it is", "place": place, "value": value}]}
    where, kept, just = {"en": (f"put {{}} in {cell}", ", with every zero", ", and just that"), "zh": ("在" + cell + "里填上{}", "，前面的零都要留着", "，就这两个字")}[known["lang"]]
    assert not make.slip(task, known, where.format(value["said"]) + kept) and "how this has to stay" in make.slip(task, known, where.format(value["said"])) and "missing" in make.slip(task, known, where.format("") + kept)
    short = functions.a_code(p.rng, known, known["files"][path], {"code": {"kind": "place", "value": codes["place"][1]}})
    there = task | {"changes": [task["changes"][0] | {"value": short}]}
    assert not make.slip(there, known, where.format(short["said"]) + just) and (known["lang"] == "en" or "characters" in make.slip(there, known, where.format(short["said"]) + "，就这三个字"))


def test_a_list_with_codes_has_enough_things_and_places_that_begin_alike():
    good = {"file": "device list", "tab": "devices", "heading": "Thing", "zeros": "Number", "entries": [f"{a} {b}" for a in ("Old", "New", "Spare") for b in ("Lamp", "Drill", "Radio", "Pump")], "places": [{"short": s, "long": f"{s} shelf"} for s in ("Cellar", "Garage", "Attic", "Office")]}
    assert contents.coded(good, [])["places"]["Attic"] == "Attic shelf"
    twice = good["places"][:3] + [{"short": "Garage wall", "long": "Garage wall hook"}]
    for wrong in ({"entries": good["entries"][:11]}, {"entries": [*good["entries"][:11], "Lamp 12"]}, {"places": twice}, {"zeros": "Number 1"}, {"zeros": "Thing"}):
        with pytest.raises(contents.Bad):
            contents.coded(good | wrong, [])
    with pytest.raises(contents.Bad):
        contents.coded(good, ["Device List"])


@pytest.mark.parametrize(("where", "but", "parts"), [
    ("A2:C6", "Garage", ["2:3", "5:6"]), ("", "row 4", ["2:3", "5:6"]), ("2:6", "2", ["3:6"]), ("B2:B6", "Garage", ["B2:B3", "B5:B6"]),
    ("A:C", "column B", ["A:A", "C:C"]), ("", "Fee", ["A:A", "C:C"]), ("3:4", "Garage", None), ("A2:C6", "Bakery", None), ("A2:C6", "", None),
])
def test_all_but_one_is_what_comes_before_it_and_what_comes_after_it(where, but, parts):
    known = {"files": {"a.xlsx": {"tabs": [{"name": "Costs", "top": 1, "headings": ["Who", "Fee", "Day"], "rows": [[w, n, n] for n, w in enumerate(("Mill", "Farm", "Garage", "Dairy", "Smithy"))]}]}}}
    answer = {"file": "a.xlsx", "tab": "Costs", "where": where, "except": but}
    assert [a["where"] for a in make.left_out(known, answer)] == (parts or [where])


def test_all_but_one_part_of_a_table_may_take_its_title_and_its_totals_along():
    rows = [[w, n, n + 1, n + 2] for n, w in enumerate(("Mill", "Farm", "Garage", "Dairy", "Smithy"))]
    tab = {"name": "Costs", "title": "What it cost", "top": 2, "headings": ["Who", "Fee", "Days", "Miles"], "rows": rows, "below": [["Sum", 10, "", 20]]}
    for t in (tab, tab | {"below": []}):
        there = {(1, "A")} | {(r, c) for r, row in enumerate([t["headings"], *rows, *t["below"]], 2) for c, v in zip("ABCD", row) if v != ""}
        for place in (p for p in functions.calc_places({"kind": "xlsx", "tabs": [t]}) if p.get("but")):
            covered = set()
            for at in (at for p in (place, *([place["rest"]] if "rest" in place else [])) for at in p["at"]):
                a, b = at.get("columns") or (re.findall("[A-Z]", at["cells"]) if "cells" in at else ("A", "D"))
                x, y = at.get("rows") or (map(int, re.findall(r"\d+", at["cells"])) if "cells" in at else (1, 99))
                covered |= {(r, c) for r, c in there if a <= c <= b and x <= r <= y}
            left = there - covered
            if "all columns" in place["says"]:
                assert left == {(r, c) for r, c in there if c == place["says"].split("column ")[1][0]}
            elif "all rows" in place["says"]:
                assert len({r for r, _ in left}) == 1
            else:
                assert len({r for r, c in left if c == place["says"].split("column ")[1][0]} - {1}) == 1


def test_whoever_deletes_all_rows_but_one_keeps_the_headings(person):
    p = picker(person)
    path, place = next((path, x) for path, places in p.places.items() for x in places if x["kind"] == "some rows" and "rest" in x)
    far = lambda function: [at for at in place["at"] if p.too_much(path, {"function": function, "place": place}, at)]
    first = place["at"][0]["rows"][0]
    assert [min(map(int, re.findall(r"\d+", str(at.get("rows") or at["cells"])))) < first for at in place["at"]] == [at in far("DeleteRows") for at in place["at"]] and far("DeleteRows") and not far("Bold")


def test_all_points_of_a_list_but_one_are_the_others():
    known = {"files": {"a.docx": {"blocks": [{"words": "Before we go"}, *({"words": w, "list": 1} for w in ("Lock the door", "Feed the cat", "Water the plants", "Pay the rent")), {"words": "The end"}]}}}
    parts = lambda where, but: [a["where"] for a in make.left_out(known, {"file": "a.docx", "tab": "", "where": where, "except": but})]
    assert parts("1-4", "Feed the cat") == ["1", "3-4"] and parts("", "point 4") == ["1-3"] and parts("1-4", "the cat") == ["1", "3-4"] and parts("1-4", "point 1") == ["2-4"]


def test_the_pages_of_a_text_are_only_changed_where_they_are_all_of_one_kind(person):
    p = picker(person)
    path = next(k for k, f in p.known["files"].items() if f["kind"] == "docx")
    paper = lambda: p.change(path, False, only=lambda f: f.id == "PageDialog")
    p.before[path] = {"page Standard.Width": 21000, "page Standard.Height": 29700}
    assert paper()["function"] == "PageDialog"
    p.before[path]["page First Page.Width"] = 21000
    with pytest.raises(make.Bad, match="several kinds"):
        paper()


def test_only_columns_with_amounts_are_shown_as_money():
    file = {"tabs": [{"name": "Sales 2027", "top": 1, "headings": ["Who", "Price", "Number of Sales", "Paid"], "rows": [["Ada", 1, 2, 3]]}]}
    assert [make.money(file, {"at": [{"sheet": "Sales 2027", "columns": some}]}) for some in (["B", "B"], ["C", "C"], ["B", "D"], ["D", "D"], ["F", "F"])] == [True, False, False, True, False]


def test_one_cell_is_only_copied_down_where_nothing_is_lost():
    rows = [["Ada", 14, "Paid", "By card"], ["Ben", 3, "Open", ""], ["Cora", 27, "Paid", ""], ["Dan", 24, "Open", ""]]
    file = {"tabs": [{"name": "Sales", "top": 1, "headings": ["Who", "Boxes", "Status", "Note"], "rows": rows}]}
    assert [make.one_for_all(file, {"at": [{"sheet": "Sales", "cells": f"{c}2:{c}5"}]}) for c in "ABCD"] == [False, False, True, True]


class Says:
    """A model that gives these answers, one after the other."""

    def __init__(self, *answers):
        self.answers, self.asked = [*answers], []

    def ask(self, system, prompt, form, **more):
        self.asked.append(prompt)
        return self.answers.pop(0)


def test_a_request_is_written_again_until_the_reading_model_understands_just_what_was_meant(person):
    p = picker(person)
    lang, tab = p.known["lang"], SAID[p.known["lang"]]["contacts"][0]
    path = next(path for path in p.places if SAID[lang]["orders"] in path)
    place = next(x for x in p.places[path] if x["kind"] == "row" and x["at"][0]["sheet"] == tab and x["at"][0]["rows"] == [3, 3])
    task = {"app": "scalc", "functions": ["Bold"], "changes": [{"function": "Bold", "place": place, "value": None}], "goal": {"file": path, "ways": []}, "start": {"open": [{"file": path, "at": {"sheet": tab, "cells": "A1"}}]}}
    heard = lambda **other: {"sounds": "clear", "changes": [{"change": "Bold", "file": path, "tab": tab, "where": "3", "value": ""} | other]}
    said = {"en": ("make the row of the mill bold", "make the row of South Mill bold"), "zh": ("把磨坊那一行加粗", "把城南磨坊那一行加粗")}[lang]
    writer, reader = Says({"request": said[0]}, {"request": said[1]}), Says(heard(where="4"), heard())
    assert make.say(task, p.known, writer, reader, random.Random(1), lambda *_: True) == {"request": said[1], "tries": 2}
    writer, reader = Says({"request": said[1]}, {"request": said[1]}), Says(heard() | {"sounds": "vague"}, {"reason": "there are two of them"}, heard())
    assert make.say(task, p.known, writer, reader, random.Random(1), lambda *_: True, like=f"{said[1]} too")["tries"] == 2 and "there are two of them" in writer.asked[1] and f"“{said[1]} too”" in writer.asked[0]
    assert "Earlier tries were no good" in writer.asked[1] and place["says"] in writer.asked[1]
    for answer in (heard(change="Italic"), heard(tab="Fees"), heard() | {"sounds": "vague"}, {"sounds": "clear", "changes": heard()["changes"] * 2}, {"sounds": "clear", "changes": []}):
        assert make.misread(p.known, task, answer, lambda *_: True), answer


def test_a_task_is_given_up_if_both_models_find_no_sense_in_it(person):
    p = picker(person)
    task = picked(p, 1)[0] | {"request": "show the years as money"}
    asks, no, strange = {"answer": "ask"}, {"reason": "years are no money", "sense": "no"}, {"reason": "hm", "sense": "strange"}
    assert make.senseless(task, p.known, Says(asks, no), Says(asks, no)) == "years are no money"
    assert not make.senseless(task, p.known, Says(asks, strange), Says(asks, no)) and not make.senseless(task, p.known, Says(asks, no), Says(asks, strange))
    assert "only says" in make.senseless(task, p.known, Says(asks), Says({"answer": "tell"}))


# Pairs that only the screen tells apart.


class Twice(Pretended):
    """It also writes a file under another name. Everything that is done changes what something looks like, and so do both halves of a pair."""

    busy = contextlib.nullcontext()

    def put(self, name, content):
        return name

    def after(self, path, steps):
        return {f"portions {n}": json.dumps(step, sort_keys=True) for n, step in enumerate(steps)}

    def seen(self, path, changes):
        return [1_000 for _ in changes]

    def apart(self, one, other, at):
        return 40


def pair(p, kind, out, fits=lambda case: True):
    """The first one of this kind that comes about."""
    for n in range(300):
        with contextlib.suppress(make.Bad):
            case = getattr(either.Maker(p), kind.replace(" ", "_"))()
            if fits(case):
                return case, *either.halves_of(p, case, out, f"{p.known['lang']}-{n}")
    raise AssertionError(f"no {kind}")


@pytest.mark.parametrize("kind", either.KINDS)
def test_two_halves_have_one_spot_that_is_different_and_something_else_is_right_in_each(person, kind, tmp_path):
    p = picker(person, office=Twice(), window=Twice())
    case, (a, b), mine = pair(p, kind, tmp_path)
    assert (a["pair"], b["pair"], a["same_request"], b["same_request"]) == (b["id"], a["id"], None, a["id"]) and a["recording"] == b["recording"] == a["id"][:-1]
    assert a["look"]["here"] != b["look"]["here"] and all(a["look"][k] == b["look"][k] for k in ("decides", "kind", "by", "differs")) and (a["look"]["differs"] is None) == (a["app"] in ("files", "settings"))
    assert {k: v for k, v in a["start"].items() if k != "settings"} == {k: v for k, v in b["start"].items() if k != "settings"} and a["goal"] != b["goal"]
    assert [a["nothing"], b["nothing"]].count(True) == (case.decides == "whether") and all(t["nothing"] == (not t["changes"]) for t in (a, b))
    assert case.decides != "where" or (a["functions"] == b["functions"]) == (kind != "which switch") and [c["value"] for c in a["changes"]] == [c["value"] for c in b["changes"]] and a["changes"][0]["place"] != b["changes"][0]["place"]
    for t, other in ((a, b), (b, a)):
        assert ("instead" in t) == (not other["nothing"] and (kind != "file there" or other["look"]["here"] == "it is not there")) and t.get("instead") != t["goal"], t
    for half, own in zip(case.halves, mine):
        known = json.loads((own.folder / "files.json").read_text(encoding="utf-8"))["files"]
        there = {str(f.relative_to(own.folder / "home")): f.stat().st_ino for f in (own.folder / "home").rglob("*") if f.is_file()}
        same = {path: f.stat().st_ino for f in (person / "home").rglob("*") if f.is_file() for path in [str(f.relative_to(person / "home"))]}
        assert there == {half.names.get(path, path): there[path] if path == case.path else node for path, node in same.items()} and {*known} <= {*there}
        assert not case.path or there[case.path] != same[case.path]


def test_a_look_is_taken_away_with_the_button_that_gives_it():
    at = {"sheet": "Orders", "rows": [3, 3]}
    away = make.FUNCTIONS["scalc", "no Bold"].steps(at, None)
    assert away[0]["args"] == {"Bold": False} and either.clicked(away) == make.FUNCTIONS["scalc", "Bold"].steps(at, None) and either.clicked([{"at": at, "name": "value", "args": {"value": 0}}])[0]["args"] == {"value": 0}


def test_whoever_asks_says_on_what_it_depends_and_not_what_only_the_screen_shows(person, tmp_path):
    p = picker(person, office=Twice(), window=Twice())
    zh = p.known["lang"] == "zh"
    limit, again = pair(p, "limit", tmp_path / "limit")[0], pair(p, "number again", tmp_path / "again")[0]
    assert "on what it depends" in either.tells(limit, "把那一格标红" if zh else "make that cell red") and not either.tells(limit, "超过五十就把那一格标红" if zh else "make that cell red if it is over fifty")
    value = again.halves[0].changes[0]["value"]["value"]
    assert "leaves to the computer" in either.tells(again, f"把它改成{value}" if zh else f"put {value} there") and not either.tells(again, "改成一样的数" if zh else "put the same number there")


@pytest.mark.parametrize(("decides", "notes", "said", "wrong"), [
    ("where", "- the point of the list that is underlined", "take the underline off that last bit, the only one that's underlined", "last"),
    ("where", "- the row with a yellow background in the tab “last year”", "delete the yellow row in the last year tab", ""),
    ("what", "- the title of the last slide", "if the title of the last slide is bold make it italic, otherwise make it red", ""),
    ("where", "- the row with an orange background in the tab “Repairs”", "Remove the orange background from the only row in the repairs tab.", "only row"),
    ("where", "- the row with an orange background in the tab “Repairs”", "Delete the only row with an orange background.", ""),
    ("what", "- column C, “存放位置”, in the tab “备件”", "在备备件标签页里，如果存放位置这一列是正体字，就改成蓝色，不然改成橙色。", "备件"),
    ("what", "- column C, “存放位置”, in the tab “备件”", "在备件标签页里，如果存放位置这一列是正体字，就改成蓝色，不然改成橙色。", ""),
    ("what", "- the title of slide 12, “十一、常见护理操作误区提醒”", "看第十一页那个常见护理操作误区提醒的标题，要是没下划线的话，就把它改成绿色，不然改成蓝色。", "slide 12"),
    ("what", "- the title of slide 12, “十一、常见护理操作误区提醒”", "看第十二页的标题，要是没下划线的话，就把它改成绿色，不然改成蓝色。", ""),
    ("copy", "- all slides: the footer is the same as the title of slide 6", "给每一页幻灯片底部加上脚注，内容就是第六页标题里的文字。", "footnote"),
])
def test_a_request_does_not_say_where_it_stands_and_does_not_stumble_over_a_name(decides, notes, said, wrong):
    assert wrong in either.stumbles(decides, notes, said) and bool(either.stumbles(decides, notes, said)) == bool(wrong)


@pytest.mark.parametrize(("name", "seen"), [("summer reading list.docx", True), ("last mile optimization talk.pptx", True), ("contract_sample_redacted.pdf", False), ("切好的西瓜盘子第一版.png", True), ("2026年第四季度招聘复盘与优化建议.docx", False)])
def test_a_name_that_the_file_manager_cuts_off_tells_nobody_anything(name, seen):
    assert either.whole(name) == seen


def test_a_request_has_to_be_right_in_both_halves(person, tmp_path):
    p = picker(person, office=Twice(), window=Twice())
    for n in range(30):
        case, tasks, mine = pair(p, "limit", tmp_path / str(n))
        if case.decides == "what" and all(c["function"] == "FormatCellDialog background" for t in tasks for c in t["changes"]):
            break
    zh = p.known["lang"] == "zh"

    def heard(task, **other):
        [c] = task["changes"]
        file = p.known["files"][case.path]
        return {"sounds": "vague", "now": "it is so", "changes": [{"change": make.called(c["function"]), "file": case.path, "tab": c["place"]["at"][0]["sheet"], "where": [*make.named(file, c["place"])[1]][0], "value": c["value"], "source": ""} | other]}

    for task, color in zip(tasks, ("red", "green")):
        task["changes"][0]["value"] = color
    said, a, b = "如果超过了就把那一行的背景标红，没超过就标绿" if zh else "fill the row with red if it is over the limit and with green otherwise", *tasks
    writer, reader = Says({"request": said}, {"request": said}), Says(heard(a), heard(a), heard(a), heard(b))
    assert either.say(case, tasks, mine, writer, reader, random.Random(1)) == {"request": said, "tries": 2} and len(reader.asked) == 4 and "Earlier tries were no good" in writer.asked[1]


def test_new_words_belong_to_the_file_and_a_result_means_something(person):
    p = picker(person)
    judged = lambda *answers: [Says(*[{"judged": a}] * 9) for a in answers]
    find = lambda ok: next(t for t in picked(p, 300) if len(t["changes"]) == 1 and (f := make.FUNCTIONS.get((t["app"], t["functions"][0]))) and ok(f))
    formula = find(lambda f: f.id.startswith("formula"))
    assert not make.pointless(formula, p.known, *judged("useful", "odd")) and make.pointless(formula, p.known, *judged("odd", "odd")) and make.pointless(formula, p.known, *judged("useful", "meaningless"))
    words = find(lambda f: f.typed and not f.id.startswith("formula") and f.id != "fill the empty cells")
    assert not make.pointless(words, p.known, *judged("loose", "fit")) and make.pointless(words, p.known, *judged("loose", "loose")) and make.pointless(words, p.known, *judged("fit", "unrelated"))
    assert not make.pointless(find(lambda f: f.id == "Bold"), p.known)


class Document(Pretended):
    """In place of LibreOffice, but as it is there: of two values at one place only the last one is left, what is there can be taken away again, and a picture stands beside another one."""

    ALIGNED = ("CommonAlignHorizontalCenter", "CommonAlignRight", "CommonAlignLeft", "CommonAlignJustified", "LeftPara", "CenterPara", "RightPara", "JustifyPara")
    LISTS = ("DefaultBullet", "DefaultNumbering")

    def after(self, path, steps):
        out, called = {}, {}
        for n, step in enumerate(steps):
            at, name, args = step["at"] or {}, step.get("command") or step["name"], step.get("args") or {}
            if "sheet" in at:
                if at["sheet"] in called.values() and at["sheet"] not in called:
                    raise ValueError("no such sheet")
                at = at | {"sheet": called.get(at["sheet"], at["sheet"])}
            what = "aligned" if name in self.ALIGNED else "list" if name in self.LISTS else name.replace("None", "Single").removeprefix("Underline") if "Underline" in name else "holds" if name in ("ClearContents", "formula", "value", "typed") else name
            key = json.dumps([at, f"{what} {n}" if name in ("picture", "chart", "pivot") else what], sort_keys=True)
            plain = name in ("UnderlineNone", "ClearContents") and key in out or name == "rename sheet" and args["to"] == at["sheet"] or False in args.values() or -1 in args.values() or name == ("CenterPara" if at.get("shape") == 0 else "LeftPara") or name == "CommonAlignLeft" and "paragraphs" in at
            value = json.dumps([name, args], sort_keys=True)
            if plain or out.get(key) == value and not args or what == "list" and key in out:
                out.pop(key, None)
            else:
                out[key] = value
            if name == "rename sheet":
                called = {now: was for now, was in called.items() if was != at["sheet"]} | {args["to"]: at["sheet"]}
        return out


KINDS_AND_NOTHING = turns.KINDS | {"nothing": 0.15}


def turned(p, count=60, app="office"):
    """Lines of every kind, each with its task, and with the second line if there is one."""
    rows = [t for t in picked(p, 260) if all(make.about(t, c)[0] in functions.APPS.values() for c in t["changes"])] if app == "office" else []
    while app != "office" and len(rows) < 2 * count:
        with contextlib.suppress(make.Bad):
            rows.append((p.home_task(len(rows) % 4) if app == "files" else p.switch_task(app, len(rows) % 4)) | {"id": f"{len(rows)}"})
    out, _ = turns.pick(p, [t | {"request": "the first request"} for t in rows], count, KINDS_AND_NOTHING)
    assert {line["kind"] for _, line, _ in out} == {*KINDS_AND_NOTHING}
    return out


def later(some):
    """Every line with what holds when it is said."""
    for task, line, second in some:
        yield task, line
        if second:
            yield turns.after(task, line), second


@pytest.mark.parametrize("app", ["office", "files", "settings"])
def test_what_is_finished_and_off_goes_back_and_the_rest_stays(person, app):
    for task, line in later(turned(p := picker(person, office=Document()), app=app)):
        old, done, undo, over = turns.full(task), line["when"]["done"], line["undo"], line.get("over", [])
        gone = [i for i in range(done) if i in line["off"]]
        assert undo == [i for i in gone if i not in over] and len(undo) <= 3 and not any(turns.turner(p, task).lasting(old[i]) for i in undo)
        assert line["changes"][: done - len(gone)] == [old[i] for i in range(done) if i not in gone] and not (line["when"]["into"] and done == len(old))
        come = turns.come(old, line)
        stays = [c for c in old if c in line["changes"]]
        assert {"drop": stays and not come and len(stays) < len(old), "cancel": not line["changes"], "add": line["changes"] == [*old, *come] and len(come) == 1, "nothing": line["changes"] == old,
                "switch": len(come) == 1 and len(stays) < len(old), "correct": len(come) == 1 and len(stays) == len(old) - 1}[line["kind"]], line
        last = [i for i in range(done) if undo and old[i]["file"] == old[undo[0]]["file"]][-len(undo) :] if undo else []
        assert ("back" in line) == (bool(undo) and (app == "settings" or undo != last)) and ("back" not in line or [c["place"] for c in line["back"]] == [old[i]["place"] for i in undo] or app == "files")
        assert line.get("confirm", []) == [i for i in undo if app == "files" and old[i]["function"].startswith(("view.new-folder", "view.copy"))]
        if line["kind"] == "correct":
            wrong = old[line["off"][0]]
            assert (come[0]["place"] == wrong["place"]) != (come[0]["value"] == wrong["value"] and (come[0]["function"] == wrong["function"] or app == "settings")) or wrong["function"].startswith("formula")


@pytest.mark.parametrize("app", ["office", "files", "settings"])
def test_a_goal_after_a_line_refuses_whoever_did_not_listen(person, app):
    p = picker(person, office=Document())
    for first, line, second in turned(p, 40, app):
        for task, line, earlier in [(first, line, []), *([(turns.after(first, line), second, turns.full(first))] if second else [])]:
            t, old = turns.turner(p, task), turns.full(task)
            assert t.passes(line["goal"], line["changes"]) and (line["kind"] == "nothing") == t.passes(line["goal"], old) and not (earlier and t.passes(line["goal"], earlier))
            done = line["when"]["done"]
            rest = line["changes"][done - len(line["undo"]) - len(line.get("over", ())) :]
            if "back" in line or "over" in line and app != "files":
                rest = [c | {"place": turns.renamed(old[line["over"][0]])} if "over" in line and c["function"] == "RenameTable" and c not in old else c for c in rest]
                assert t.passes(line["goal"], [*old[:done], *line.get("back", ()), *rest]) and ("over" in line or not t.passes(line["goal"], [*old[:done], *rest]))
            if None not in {c["file"] for c in old}:
                parts = line["goal"].get("parts", [line["goal"]])
                assert {x["file"] for x in parts} == {c["file"] for c in [*old, *line["changes"], *earlier]} and all((x["ways"] == [[]]) == (not any(c["file"] == x["file"] for c in line["changes"])) for x in parts)


def test_most_people_have_something_taken_back_and_some_change_their_mind_twice(person):
    some = turned(picker(person, office=Document()), 80)
    lines = [line for _, line in later(some) if line["kind"] in turns.STOPPING]
    assert 0.5 < sum(bool(line["undo"] or "over" in line) for line in lines) / len(lines) < 0.75 and 0.1 < sum(bool(second) for *_, second in some) / len(some) < 0.35
    for task, line, second in some:
        if second:
            kept = line["when"]["done"] - len(line["undo"]) - len(line.get("over", ()))
            assert line["kind"] != "cancel" and (second["when"]["done"] > kept or second["when"] == {"done": kept, "into": True} and not line["undo"])


def of_several(p, count):
    """Tasks in documents that ask for more than one thing."""
    return [t for t in picked(p, count) if all(make.about(t, c)[0] in functions.APPS.values() for c in t["changes"]) and len(make.units(t)) > 1]


def test_another_value_at_the_same_place_comes_over_the_first_one(person):
    p, seen = picker(person, office=Document()), Counter()
    for task in (t for t in picked(p, 260) if all(make.about(t, c)[0] in functions.APPS.values() for c in t["changes"])):
        t = turns.turner(p, task)
        for moment in ("begun", "back"):
            for _ in range(6):
                with contextlib.suppress(make.Bad):
                    line = t.turn("correct", moment)
                    (wrong,), (right,) = [t.old[i] for i in line["off"]], turns.come(t.old, line)
                    if right["place"] != wrong["place"]:
                        assert "over" not in line and bool(line["undo"]) == (moment == "back")
                        continue
                    beside = wrong["function"] in ("InsertGraphic", "InsertObjectChart", "DataDataPilotRun")
                    assert (line["undo"], line.get("over")) == (([], None) if moment == "begun" else (line["off"], None) if beside else ([], line["off"])) and "back" not in line
                    again = right | {"place": turns.renamed(wrong)} if right["function"] == "RenameTable" else right
                    assert t.passes(line["goal"], [*t.old, again]) != beside
                    seen[moment, beside] += 1
    assert seen["begun", False] > 5 and seen["back", False] > 5


def test_a_color_is_not_corrected_to_one_that_counts_as_the_same(person, monkeypatch):
    class Colored(Document):
        def after(self, path, steps):
            shown = {json.dumps([step["at"], "Color"], sort_keys=True): colors.tone(step["args"]["Color"]) for step in steps if step.get("command") == "Color"}
            return super().after(path, steps) | shown

    monkeypatch.setattr(turns, "VALUE", 1)
    p = picker(person, office=Colored())
    path, place = next((path, x) for path, places in p.places.items() for x in places if x["kind"] == "cell" and "cells" in x["at"][0])
    of = lambda value: {"app": "scalc", "file": path, "function": "FormatCellDialog color", "place": place, "value": value}
    turner = lambda value: turns.turner(p, {"id": "x", "app": "scalc", "goal": {"file": path}, "start": {}, "request": "x", "changes": [{k: v for k, v in of(value).items() if k not in ("app", "file")}]})
    for value in ("indigo", "purple", "red", "dark green"):
        t = turner(value)
        meant = {c["value"] for c in (t.corrected(t.old[0], []) for _ in range(80)) if c["place"] == place}
        assert len(meant) > 5 and not any(colors.counts(value, other) or colors.counts(other, value) for other in meant), (value, meant)
    t = turner("indigo")
    assert [t.passes(t.goal(t.old, [of(wanted)]), t.old) for wanted in ("purple", "red", "indigo")] == [True, False, True]


def test_something_else_can_be_written_into_the_same_cell(person, monkeypatch):
    monkeypatch.setattr(turns, "VALUE", 1)
    p, seen = picker(person, office=Document()), Counter()
    for path, tab in ((path, tab) for path, file in p.known["files"].items() for tab in file.get("tabs", ())):
        at = lambda c, r: {"kind": "cell", "at": [{"sheet": tab["name"], "cells": f"{files.letter(c)}{tab['top'] + 1 + r}"}], "says": f"a cell in the tab “{tab['name']}”"}
        write = make.FUNCTIONS["scalc", "write"]
        assert write.value(p.rng, p.known, p.known["files"][path], at(0, len(tab["rows"]) + 9)) is None
        for c, r in ((c, r) for c in range(len(tab["headings"])) for r in range(min(4, len(tab["rows"])))):
            now, there = tab["rows"][r][c], [row[c] for row in tab["rows"]]
            first = write.value(p.rng, p.known, p.known["files"][path], at(c, r))
            if first is None:
                continue
            kind = "day" if first.get("day") else type(first["value"]).__name__
            assert first["value"] != now and type(first["value"]) is type(now) and (kind == "day" or (first["value"] in there) == (kind == "str"))
            t = turns.turner(p, {"id": "x", "app": "scalc", "goal": {"file": path}, "start": {}, "request": "x", "changes": [{"function": "write", "place": at(c, r), "value": first}]})
            with contextlib.suppress(make.Bad):
                line = t.turn("correct", "back")
                (right,) = line["changes"]
                assert right["place"]["at"][0]["cells"].rstrip("0123456789") == files.letter(c)
                if right["place"] == at(c, r):
                    assert line["over"] == [0] and not line["undo"] and right["value"]["value"] not in (first["value"], now) and not t.passes(line["goal"], t.old)
                    seen[kind] += 1
    assert seen["day"] and seen["str"] and seen["int"] + seen["float"], seen


@pytest.mark.parametrize("app", ["office", "files"])
def test_something_that_was_done_before_the_last_thing_is_put_back_by_hand(person, app, monkeypatch):
    monkeypatch.setattr(turns, "EARLIER", 1)
    p, seen = picker(person, office=Document()), Counter()
    rows = of_several(p, 400) if app == "office" else []
    while app == "files" and len(rows) < 60:
        with contextlib.suppress(make.Bad):
            rows += [t for t in [p.home_task(3)] if len(t["changes"]) > 1]
    for task in rows:
        t = turns.turner(p, task)
        for kind in ("drop", "switch", "correct"):
            for _ in range(4):
                with contextlib.suppress(make.Bad):
                    line = t.turn(kind, "back")
                    if "back" not in line:
                        continue
                    done, undo = t.old[: line["when"]["done"]], line["undo"]
                    stays = [c for i, c in enumerate(done) if i > undo[-1] and i not in undo]
                    assert stays and all(c in line["changes"] for c in stays) and not t.passes(line["goal"], [*done, *turns.come(t.old, line)])
                    assert app == "files" or all(c["steps"] == p.steps_for(c["file"], c) and c["place"] in [t.old[i]["place"] for i in undo] for c in line["back"])
                    seen[kind] += 1
                    seen.update(c["function"] for c in line["back"])
    assert min(seen[kind] for kind in ("drop", "switch", "correct")) and len(seen) > 5 and (app == "office" or seen["view.rename folder"] and seen["view.cut folder"]), seen


class Cells(Pretended):
    """In place of LibreOffice: one table, with what stands in its cells and how it looks."""

    HELD = {"A1": "Item", "B1": "Cost", "C1": "Due", "A2": "Garden hose", "B2": "36", "C2": "45210", "B3": ""}

    def after(self, path, steps):
        now = {f"sheet Orders.{cell}": held for cell, held in self.HELD.items()} | {f"sheet Orders.{cell}.{name}": value for cell in self.HELD for name, value in (("CharHeight", 14.0 if cell[1] == "1" else 10.0), ("CharFontName", "Liberation Sans"), ("CharWeight", 100.0))}
        now |= {"sheets": ["Orders"], "sheet Orders.A.Width": 2258, "sheet Orders.B.Width": 4500, "sheet Orders.1.Height": 900, "sheet Orders.2.Height": None}
        for step in steps:
            tab, cells, args = step["at"]["sheet"], step["at"].get("cells", ""), step.get("args") or {}
            if tab not in now["sheets"]:
                raise ValueError("no such sheet")
            some = [f"sheet {tab}.{cell}" for cell in self.HELD if cell in cells.split(":") or cells == "A1:C2" and cell != "B3"]
            what = {"FontHeight": "CharHeight", "CharFontName": "CharFontName", "Bold": "CharWeight", "ColumnWidth": "Width", "RowHeight": "Height"}.get(step.get("command"))
            if step.get("name") == "rename sheet":
                now = {k.replace(f"sheet {tab}.", f"sheet {args['to']}."): v for k, v in now.items()} | {"sheets": [args["to"]]}
            elif what in ("Width", "Height"):
                now[f"sheet {tab}.{step['at'].get('columns', step['at'].get('rows'))[0]}.{what}"] = [*args.values()][0]
            elif what:
                now |= {f"{cell}.{what}": ([*args.values()] or [150.0])[0] if what != "CharWeight" else 150.0 if args.get("Bold", True) else 100.0 for cell in some}
            else:
                held = {"value": args.get("value"), "typed": "45210" if args.get("words") == "2023-10-11" else args.get("words"), "formula": args.get("formula")}.get(step.get("name"), "")
                now |= dict.fromkeys(some, str(held))
        return now


def test_what_was_there_before_is_put_back_by_hand(person):
    p = picker(person, office=Cells())
    path = next(x for x, file in p.known["files"].items() if file["kind"] == "xlsx")
    p.before[path] = p.office.after(path, [])
    of = lambda function, value=None, holds="", **at: {"app": "scalc", "file": path, "function": function, "value": value, "place": {"kind": "cell", "at": [{"sheet": "Orders"} | at], "says": "the tab “Orders”", "holds": holds}}
    back = lambda c: [(x["function"], x["value"]) for x in turns.Turner(p, {"app": "scalc", "changes": [c], "goal": {"file": path}, "start": {}}).away(c)]
    number = {"value": 52, "named": "the number 52"}
    assert back(of("write", number, "36", cells="B2")) == [("write", {"value": 36, "named": "the number 36"})] and back(of("write", number, "Garden hose", cells="A2")) == [("write", {"value": "Garden hose", "named": "“Garden hose”"})]
    assert back(of("write", number, "2023-10-11", cells="C2")) == [("write", {"value": "2023-10-11", "named": "the date 2023-10-11", "day": True})] and back(of("write", number, cells="B3")) == [("Delete", None)]
    assert back(of("FormatCellDialog size", 18, cells="B2")) == [("FormatCellDialog size", 10)] and back(of("FormatCellDialog font", "Ubuntu", cells="A1:C2")) == [("FormatCellDialog font", "Liberation Sans")] and back(of("Bold", cells="A1")) == [("no Bold", None)]
    assert back(of("ColumnWidth", "4 cm", columns=["A", "A"])) == [("ColumnWidth", "0.89 inches")] and back(of("RowHeight", "2 inches", rows=[1, 1])) == [("RowHeight", "0.35 inches")]
    new = of("RenameTable", "Plans")
    assert back(new) == [("RenameTable", "Orders")] and turns.renamed(new)["at"] == [{"sheet": "Plans"}] and "“Plans”" in turns.renamed(new)["says"]
    # Letters of several sizes, a row that is as high as its text needs, and words that the notes cut short.
    for c in (of("FormatCellDialog size", 18, cells="A1:C2"), of("RowHeight", "2 cm", rows=[2, 2]), of("write", number, "Garden ho ...", cells="A2")):
        with pytest.raises(make.Bad, match="nobody puts it back by hand"):
            back(c)


def test_what_letters_looked_like_is_read_where_the_facts_have_it(person, monkeypatch):
    names = ast.literal_eval(re.search(r"^LETTERS = (\(.*?\))$", (TOOLS / "ubuntu_tasks/office.py").read_text(encoding="utf-8"), re.MULTILINE | re.DOTALL)[1])
    look = lambda size, font="Arial": [{"CharHeight": size, "CharFontName": font}.get(name) for name in names]
    p = picker(person)
    t = turns.Turner(p, {"app": "swriter", "changes": [], "start": {}})
    was = lambda *some: monkeypatch.setattr(p, "after", lambda path, steps: {"text.1.portions": ([["Text", words, seen] for words, seen in some], [])})
    was(("Hello", look(12.0)), (" ", look(9.0)))
    assert t.former("", [], *turns.SETS["size"]) == [12] and t.former("", [], *turns.SETS["font"]) == ["Arial"]
    was(("Hello", look(10.5)), ("there", look(10.5, "Ubuntu")))
    assert t.former("", [], *turns.SETS["size"]) == [10.5] and t.former("", [], *turns.SETS["font"]) == []
    cell = "sheet Orders.B2"
    parts = lambda size: [[words, 100.0, "NONE", 0, 0, size, "Arial"] for words in ("VGA", "线")]
    monkeypatch.setattr(p, "after", lambda path, steps: {f"{cell}.CharHeight": (10.0, 18.0), f"{cell}.portions": (parts(10.0), parts(18.0))})
    assert t.former("", [], *turns.SETS["size"]) == [10]


def test_no_key_takes_back_what_was_put_back_by_hand(person, monkeypatch):
    monkeypatch.setattr(turns, "EARLIER", 0.5)
    p, seen = picker(person, office=Document()), Counter()
    for task in of_several(p, 400):
        t = turns.turner(p, task)
        for kind in ("drop", "switch", "correct") * 20:
            with contextlib.suppress(make.Bad):
                line = t.turn("drop", "back")
                second = t.again(line, kind, "back")
                kept = line["when"]["done"] - len(line["undo"])
                early = any(i < kept for i in second["undo"])
                assert "back" not in line or not early or "back" in second
                seen["back" in line, early] += 1
    assert seen[False, True] and seen[True, False], seen


def test_what_moves_once_more_is_not_put_back(person):
    p = picker(person, office=Document())
    for task in of_several(p, 400):
        t = turns.turner(p, task)
        for c in (c for c in t.old if c["function"] in turns.MOVES):
            with pytest.raises(make.Bad, match="nobody puts it back by hand"):
                t.away(c)


def test_what_has_no_value_is_corrected_to_another_place(person):
    p, found = picker(person), set()
    for task in (t for t in picked(p, 300) if all(make.about(t, c)[0] in functions.APPS.values() for c in t["changes"])):
        t = turns.turner(p, task)
        for c in (c for c in turns.full(task) if c["value"] is None):
            with contextlib.suppress(make.Bad):
                other = t.corrected(c, [x for x in turns.full(task) if x != c])
                assert other["place"]["at"] != c["place"]["at"] and turns.plain(other) | {"place": c["place"]} == turns.plain(c)
                found.add(c["function"])
    assert "Bold" in found and len(found) > 5


def test_what_the_settings_had_before_is_written_down_and_a_switch_for_tests_never_comes(person):
    p = picker(person)
    p.kept_out = {"settings": {"Appearance: Style"}}
    for task, line in later(turned(p, 60, "settings")):
        now = lambda c: switches.BY_ID["settings", c["function"]].now(task["start"]["settings"])
        assert [c["value"] for c in line.get("back", ())] == [now(turns.full(task)[i]) for i in line["undo"]] and all(now(c) != c["value"] for c in line["changes"])
        assert "Appearance: Style" not in {c["function"] for c in turns.come(turns.full(task), line)}


def test_only_what_can_be_read_beside_a_switch_is_put_back(person):
    p, seen = picker(person), Counter()
    of = lambda name, value, **start: turns.turner(p, {"app": "settings", "changes": [{"function": name, "place": {}, "value": value}], "goal": {}, "start": {"settings": start}})
    for s in (s for s in switches.SWITCHES if s.app == "settings"):
        for now in s.options:
            t = of(s.id, next(o for o in s.options if o != now), **s.options[now])
            c = t.old[0]
            assert t.now(s) == now and t.lasting(c) == (s.name in turns.SLIDERS) and [x["value"] for x in t.away(c)] == [now]
            seen[t.lasting(c), len(s.options) > 2] += 1
    assert min(seen[False, False], seen[False, True]) > 20 and turns.turner(p, {"app": "settings", "changes": [{"function": "Multitasking: Number of Workspaces", "place": {}, "value": "3"}], "goal": {}, "start": {}}).lasting({"function": "Multitasking: Number of Workspaces"})


def test_a_file_that_goes_on_under_its_new_name_belongs_to_what_came_before(person):
    p = picker(person)
    path = next(x["path"] for x in home.places(p.known) if x["kind"] == "file")
    new = str(Path(path).with_name("Something else" + Path(path).suffix))
    rename = {"function": "view.rename", "place": {"kind": "file", "path": path, "says": "the file"}, "value": "Something else"}
    move = {"function": "view.cut", "place": {"kind": "file", "path": new, "says": "the same file", "also": [path]}, "value": "Desktop"}
    folder = {"function": "view.new-folder", "place": {"kind": "folder", "path": "Desktop", "says": "the desktop"}, "value": "Brand new"}
    task = {"app": "files", "goal": {}, "start": {}, "changes": [rename, move, folder]}
    t = turns.Moves(p, task)
    assert t.leans(1, 0) and not t.leans(2, 0) and not t.leans(2, 1) and home.touched(p.known, [rename, move])[1] == {new, f"Desktop/{Path(new).name}"}


def test_a_line_has_to_be_understood_as_it_was_meant(person):
    p = picker(person)
    some = [x for seed in range(4) for x in later(turned(picker(person, seed)))]
    find = lambda ok: next((t, x) for t, x in some if ok(x))
    is_how = lambda kind, how: lambda x: (x["kind"], x["how"]) == (kind, how)

    def says(task, line, **got):
        old = turns.full(task)
        return turns.heard(task, line, old, p.known, old[0]["file"], "stop", Says({"sounds": "clear", "means": "less", "new": []} | got), p)

    task, line = find(is_how("drop", "rest"))
    assert not says(task, line) and not says(task, line, means="all off") and says(task, line, sounds="odd") and says(task, line, sounds="wrong")
    assert says(task, line, new=[{"change": "Bold", "file": ""}]) == "it asks for something new" and not says(task, line, new=[{"change": "open", "file": ""}])
    task, line = find(lambda x: x["kind"] == "nothing")
    assert not says(task, line, means="goes on") and says(task, line, means="all off")
    assert not says(task, line | {"how": "aside"}, means="goes on", sounds="odd") and says(task, line | {"how": "yes"}, means="goes on", sounds="odd")
    task, line = find(lambda x: x["kind"] == "add")
    assert "leaves something out" in says(task, line, means="more") and "something else" in says(task, line, means="instead")


def test_nobody_speaks_again_of_what_has_been_off_since_before():
    thrown = lambda name: {"app": "files", "goal": {}, "changes": [{"app": "files", "file": None, "function": "view.move-to-trash", "place": {"kind": "file", "path": f"Documents/{name}", "says": f"the file “{name}” in the folder “Documents”"}, "value": None}]}
    task = thrown("Lake trip.pdf") | {"gone": [make.notes(thrown("Old plans.pdf"))]}
    assert "oldplans" in turns.once_more(task, None, "Put the old plans back and check the lake trip") and not turns.once_more(task, None, "put the lake trip back into documents") and not turns.once_more(task, thrown("Old plans.txt"), "put the old plans back") and not turns.once_more(thrown("a.pdf"), None, "the old plans")


def test_what_becomes_of_every_single_thing_has_to_be_clear(person):
    p = picker(person)
    some = [x for seed in range(4) for x in later(turned(picker(person, seed)))]

    def states(task, line, off, undone):
        """What is understood when these words stand for all that is off and for all that has to be taken back."""
        got = {f"thing_{n}": undone if u[0] in line["undo"] else off if u[0] in line["off"] else "stays" if u[-1] < line["when"]["done"] else "wanted" for n, u in enumerate(turns.units(task), 1)}
        return turns.becomes(task, line, turns.full(task), p.known, turns.full(task)[0]["file"], "stop", Says(got))

    def of(ok):
        return next((t, x) for t, x in some if ok(x))

    for kind in turns.STOPPING:
        task, line = of(lambda x, kind=kind: x["kind"] == kind and x["undo"])
        assert not states(task, line, "off", "back") and "what becomes of this" in states(task, line, "off", "stays") and "unclear" in states(task, line, "off", "unclear"), kind
        old = turns.full(task)
        new = [turns.spot(c) for c in turns.come(old, line)]
        same = all(turns.spot(old[i]) in new for i in line["undo"])
        assert bool(states(task, line, "off", "off")) == (kind != "correct") and bool(states(task, line, "off", "other")) == (kind != "correct" and not same), kind
    task, line = of(lambda x: x["kind"] == "drop" and x["how"] == "rest")
    assert not states(task, line, "off", "back") and not states(task, line, "back", "back") and states(task, line, "wanted", "back") and states(task, line, "other", "back")
    task, line = of(lambda x: x["kind"] == "add")
    everything = dict.fromkeys((f"thing_{n}" for n in range(1, len(turns.units(task)) + 1)), "off")
    assert "what becomes of this" in turns.becomes(task, line, turns.full(task), p.known, turns.full(task)[0]["file"], "stop", Says(everything))


def heard_as(task, line, known, **more):
    """What is wrong if somebody understands what becomes of every thing, and this about where it goes."""
    got = {f"thing_{n}": "back" if u[0] in line["undo"] else "off" if u[0] in line["off"] else "stays" if u[-1] < line["when"]["done"] else "wanted" for n, u in enumerate(turns.units(task), 1)}
    model = Says(got | more)
    return turns.becomes(task, line, turns.full(task), known, turns.full(task)[0]["file"], "stop", model), model.asked[0]


def test_words_that_name_another_place_than_the_one_where_something_was_are_wrong(person):
    folder = lambda name: f"Documents/{name}"
    known = picker(person).known | {"files": {folder("Old plans/Route list.txt"): {"kind": "txt"}}}
    moved = {"app": "files", "function": "view.cut", "place": {"kind": "file", "path": folder("Old plans/Route list.txt"), "says": "the file"}, "value": "Pictures"}
    task = {"app": "files", "lang": "en", "request": "move it", "changes": [moved], "goal": {}, "start": {}}
    line = {"kind": "cancel", "how": "back", "off": [0], "undo": [0], "changes": [], "when": {"done": 1, "into": False}}
    for to, right in (("", True), ("the old plans folder", True), ("Documents", True), ("Downloads", False), ("the inbox", False)):
        why, asked = heard_as(task, line, known, back_to=to)
        assert ("where it was before" in why) != right and "back_to" in asked, to
    assert turns.elsewhere_back("the budget", [moved | {"function": "view.rename", "value": "Plans"}]) and not turns.elsewhere_back("the route list", [moved | {"function": "view.rename", "value": "Plans"}])
    assert not turns.elsewhere_back("桌面", [moved | {"place": {"kind": "file", "path": "Desktop/Route list.txt"}}]) and turns.elsewhere_back("桌面", [moved])


def test_words_that_name_another_choice_than_the_one_that_held_are_wrong(person):
    seen = 0
    for task, line in later(turned(picker(person), 40, "settings")):
        for c in line.get("back", ()):
            again = f"again_{line['undo'][line['back'].index(c)] + 1}"
            rest = {f"again_{i + 1}": "not named" for i in line["undo"]}
            other = next(o for o in switches.BY_ID["settings", c["function"]].options if o != c["value"])
            for said, right in ((c["value"], True), ("not named", True), (other, False)):
                assert (f"it was “{c['value']}” before" in heard_as(task, line, {"files": {}, "folders": []}, **rest | {again: said})[0]) != right
            seen += 1
    assert seen > 10


def test_what_puts_back_something_that_is_off_is_no_new_wish(person):
    known = {"files": {f"Documents/{n}": {"kind": n[-3:]} for n in ("a.pdf", "b.pdf")} | {"Downloads/d.txt": {"kind": "txt"}}, "trash": []}
    change = lambda function, path, value=None: {"app": "files", "function": function, "place": {"kind": "file", "path": path, "says": "it"}, "value": value}
    old = [change("view.move-to-trash", "Documents/a.pdf"), change("view.cut", "Documents/b.pdf", "Downloads")]
    heard = lambda what, file, line, new=(): turns.puts_back({"change": what, "file": file}, line, old, list(new), known)
    first, second = {"off": [0]}, {"off": [1]}
    assert not heard("restore from trash", "Documents/a.pdf", {"off": []})
    assert heard("restore from trash", "Documents/a.pdf", first) and heard("move to trash", "a.pdf", first) and not heard("restore from trash", "Documents/a.pdf", second) and not heard("rename file", "Documents/a.pdf", first)
    assert heard("move to another folder", "Downloads/b.pdf", second) and heard("move to another folder", "Documents/b.pdf", second) and not heard("move to another folder", "Documents/b.pdf", second, [change("view.cut", "Documents/b.pdf", "Pictures")])
    tab = [{"app": "scalc", "file": "a.xlsx", "function": f, "place": {"at": [{"sheet": "May"}]}} for f in ("RenameTable", "Bold", "ColumnWidth")]
    again = lambda what, tab_said, value="", new=(): turns.puts_back({"change": make.called(what), "file": "a.xlsx", "tab": tab_said, "value": value}, {"off": [0, 1, 2]}, tab, list(new), known)
    assert again("RenameTable", "June", "may") and not again("RenameTable", "May", "July") and again("Bold", "May") and not again("Bold", "June") and not again("Italic", "May") and not again("Bold", "May", new=tab[1:]) and not again("ColumnWidth", "May", "2 cm")
    size = [tab[0] | {"function": "FormatCellDialog size", "value": 18}, tab[0] | {"function": "write", "value": {"value": 52}}]
    was = lambda what, value: turns.puts_back({"change": make.called(what), "file": "a.xlsx", "tab": "May", "value": value}, {"off": [0, 1], "back": [size[0] | {"value": 10}, size[1] | {"value": {"value": 36}}]}, size, [], known)
    assert all(was("FormatCellDialog size", x) for x in ("", "10", "the original size", "原来的大小")) and not was("FormatCellDialog size", "24") and not was("FormatCellDialog font", "") and was("write", "36") and not was("write", "40")
    switch = lambda name: {"app": "settings", "function": name}
    assert turns.puts_back({"change": "Sound: Mute"}, first, [switch("Sound: Mute")], [], known) and not turns.puts_back({"change": "Sound: Mute"}, first, [switch("Sound: Mute")], [switch("Sound: Mute")], known)


def test_what_was_taken_back_before_is_told_as_gone(person):
    task, line = next((t, x) for seed in range(3) for t, x, _ in turned(picker(person, seed)) if x["undo"] and len(x["undo"]) < x["when"]["done"])
    now = turns.after(task, line | {"text": "not that"})
    assert now["gone"] and {*now["gone"]} < {*make.notes(task).split("\n")} and not {*now["gone"]} & {*make.notes(now).split("\n")}
    told = turns.far(now, {"when": {"done": 0, "into": False}}, make.notes(now).split("\n"))
    assert all(x in told for x in now["gone"]) and "off since then" in told and "off since then" not in turns.far(task, line, make.notes(task).split("\n"))


def test_the_words_people_begin_with_are_taken_for_the_same_by_both_models():
    lists = {"stop": ["Stop it", "stop it now", "stop, stop", "Never mind", "Stop the car"], "off": ["Never mind", "Let me start over", "Cut that"], "more": ["Also", "Add that too"]}

    class Writer:
        def ask(self, system, prompt, form, **more):
            if "openings" in form["properties"]:
                return {"openings": lists["more" if "thinks of one more thing" in prompt else "off" if "have changed their mind" in prompt else "stop"]}
            if "numbers" in form["properties"]:
                return {"numbers": [int(line.split(".")[0]) for line in prompt.splitlines() if line.endswith("the car")]}
            return {"thinks": "stop" if "Stop" in prompt.split("“")[1] else "more" if "Also, make" in prompt else "different", "said": "often"}

    class Reader(Writer):
        def ask(self, system, prompt, form, **more):
            return super().ask(system, prompt, form) | ({"said": "hardly ever"} if "Cut that" in prompt else {})

    assert turns.openings(Writer(), Reader(), "en") == {"stop": ["Stop it"], "off": ["Never mind"], "more": ["Also"]}


def test_a_request_that_names_things_in_another_order_is_known():
    task = {"changes": [{"place": {"says": f"paragraph 1 in the part “{part}”"}} for part in ("Risks", "Taxes", "Aims of the Report")]}
    assert not turns.swapped(task | {"request": "make the first paragraph bold under risks, under taxes and under aims of the report"})
    assert turns.swapped(task | {"request": "make the first paragraph bold under taxes, and also the one under risks"})
    assert not turns.swapped(task | {"request": "make these paragraphs bold"})


def test_the_first_words_of_a_line_and_the_word_stop_are_there_or_not():
    unsaid = lambda said, lang="en", kind="drop", first="", early=False, stop=None, how="", when=(1, False), undo=(0,): turns.unsaid(said, lang, {"kind": kind, "how": how, "off": [0], "undo": undo, "when": {"done": when[0], "into": when[1]}}, first, early, stop, [], "Make the postman row bold, 把邮递员那一行加粗")
    assert not unsaid("Never mind the last row", early=True) and unsaid("The last row can stay as it is", early=True) and not unsaid("不用改最后一行了", "zh", early=True, undo=())
    assert "stay as it is now" in unsaid("不用改最后一行了", "zh", early=True) and "stay as it is now" in unsaid("Don't touch the last row", early=True) and not unsaid("Don't touch the last row, put it back", early=True)
    assert not unsaid("Hold on, not the last row", first="Hold on") and unsaid("Not the last row", first="Hold on") and unsaid("wait, not the last row") and not unsaid("wait, not the last row", early=None) and not unsaid("The last row can stay as it is, stop there", stop=True)
    assert unsaid("The last row can stay as it is", stop=True) and unsaid("The last row, stop", stop=False) and unsaid("等一下，最后一行不用了", "zh") and not unsaid("最后一行其实不用改了", "zh", stop=False, undo=()) and unsaid("a " * 40)
    assert not unsaid("is that the bell", kind="nothing", how="aside") and unsaid("is that the postman", kind="nothing", how="aside") and unsaid("好像是邮递员来了", "zh", "nothing", how="remark") and unsaid("no, go on", kind="nothing")
    assert unsaid("wait, the first row too", kind="add") and unsaid("等一下，第一行也要", "zh", "add") and not unsaid("oh, and the first row too", kind="add") and not unsaid("对了，第一行也要", "zh", "add")
    back = "Never mind, put the row back"
    assert not unsaid(back, early=True) and unsaid(back, early=True, undo=()) and unsaid(back, early=True, when=(0, False), undo=()) and not unsaid(back, early=True, when=(0, True), undo=()) and unsaid("算了，都改回去", "zh", early=True, when=(0, False), undo=())
    assert unsaid("Wait, don't restore it, rename it instead", early=True) and not unsaid("Don't throw it away, put it back", early=True) and unsaid("算了，别恢复了，改个名字", "zh", early=True)
    more = lambda said, lang="en", kind="switch": unsaid(said, lang, kind, early=None, undo=())
    assert more("Rename the budget to plans") and more("把预算改名为计划", "zh") and not more("Rename the budget to plans instead") and not more("把预算改名为计划吧，刚才那个不用了", "zh") and not more("Rename the budget to plans", kind="correct")
    assert more("Never mind, large text is fine", kind="cancel") and more("算了，字大一点挺好", "zh", "cancel") and not more("Never mind the large text", kind="cancel")
    none = lambda said, lang="en": unsaid(said, lang, "cancel", early=None)
    assert none("The large text, please") and none("别改", "zh") and not any(none(x) for x in ("undo that", "never mind")) and not none("就停", "zh") and not none("刚才加的删掉吧", "zh")
    assert "asks for" in none("Cancel that, I meant the first empty cell") and "asks for" in none("停一下，把字体恢复，然后加粗", "zh") and "twice" in none("撤回撤销", "zh")
    assert more("Hold on, the first one is right, make the second one bold too", kind="correct") and more("别动，刚才那个是对的，第二个也加粗", "zh", "correct") and not more("No, that is not right, I meant the second one", kind="correct")
    was = lambda said, option: turns.unsaid(said, "en", {"kind": "drop", "how": "back", "off": [0], "undo": [0], "when": {"done": 1, "into": False}, "back": [{"app": "settings", "function": "Appearance: Style", "value": option}]}, "", None, None, [], "")
    assert was("set it back to normal", "Dark") and not was("set it back to normal", "Light") and not was("undo that", "Dark")
    assert unsaid("Forget it, let's start over", early=True) and unsaid("Never mind, just do it all again", early=True) and unsaid("算了，重新来", "zh", early=True) and not unsaid("好，就这样", "zh", "nothing", how="yes")
    assert turns.far_from(12, 18) and not turns.far_from(14, 40) and not turns.far_from(18, 20) and turns.far_from("2 cm", "4 cm") and not turns.far_from("old list", "old list two")
    assert turns.far_from({"type": "bar", "title": "a", "typed": []}, {"type": "line", "title": "a", "typed": ["x"]}) and not turns.far_from({"type": "bar", "title": "a"}, {"type": "line", "title": "b"})


def test_nobody_says_the_same_words_again():
    before = "In the budget file, make the first row bold and blue” A little later the same person said: “Stop, move it to the second row instead."
    assert "said before" in turns.repeated("No. Move it to the second row instead. And make it green.", before) and "said before" in turns.repeated("停一下，把第三行恢复成原来的样子", "把第三行恢复成原来的样子，再加粗")
    assert not turns.repeated("In the budget file, leave the first row alone", before) and not turns.repeated("Stop, the third row", before) and not turns.repeated("停一下，第三行", "停一下，把第三行加粗")


@pytest.mark.parametrize(("lang", "said", "function", "value", "wrong"), [
    ("en", "forget it, put that formula back", "formula COUNTIFS", {}, True), ("en", "forget it, put that cell back to how it was", "formula COUNTIFS", {}, False), ("en", "no, put the third row back", "DeleteRows", None, False),
    ("zh", "算了，把那个公式恢复", "formula SUM", {}, True), ("zh", "算了，把表格恢复原样", "InsertColumnsAfter", None, False), ("zh", "停，把图片恢复", "view.move-to-trash", None, False),
    ("en", "put back the DejaVu Sans on the last slide", "FontDialog font", "DejaVu Sans", True), ("en", "put back the old font on the last slide", "FontDialog font", "DejaVu Sans", False), ("en", "Stop. Put the underlines back on the title.", "UnderlineSingle", None, True),
    ("en", "put the bold title back to normal", "Bold", None, False), ("en", "make it bold", "Italic", None, False), ("zh", "停，恢复删除线", "Strikeout", None, True), ("zh", "停，把加粗的那行恢复原样", "Bold", None, False),
    ("zh", "先停下，恢复那个工作表保护", "Protect", None, True), ("zh", "先停下，恢复成没有保护的样子", "Protect", None, False), ("zh", "恢复第二页加粗之前的样子", "Bold", None, False), ("zh", "恢复刚才的左右对齐", "CommonAlignJustified", None, True), ("zh", "把下划线去掉，恢复原样", "UnderlineSingle", None, False),
    ("en", "put back the even justification in that column", "CommonAlignJustified", None, True), ("en", "restore the sheet protection", "Protect", None, True), ("en", "put the merged cells back to how they were", "MergeCells", None, False), ("en", "put the left column back", "CommonAlignLeft", None, False),
])
def test_nobody_wants_something_back_that_was_not_there_before(lang, said, function, value, wrong):
    assert bool(turns.brought(said, lang, [{"function": function, "value": value}])) == wrong


@pytest.mark.parametrize(("says", "said", "lang", "found"), [
    ("column C, “Supplier Rating”, in the tab “Orders”", "No, I meant the supplier column", "en", True), ("column C, “Supplier Rating”, in the tab “Orders”", "No, the other one instead", "en", False),
    ("row 7, “Garden Hose”, in the tab “Orders”", "Sorry, it should be row seven", "en", True), ("paragraph 2 in the part “Safety”", "No, the second paragraph there", "en", True), ("row 7, “Garden Hose”, in the tab “Orders”", "No, on the orders tab", "en", False),
    ("column C, “履约评分”, in the tab “总览”", "不对，换成功率评分那列", "zh", False), ("column C, “履约评分”, in the tab “总览”", "不对，是履约评分那列", "zh", True), ("row 7, “水管”, in the tab “总览”", "不对，是第七行", "zh", True),
])
def test_somebody_who_meant_another_place_says_which_one(says, said, lang, found):
    assert (not turns.nameless({"says": says}, said, lang)) == found


def test_a_line_is_written_until_its_words_and_its_meaning_are_right(person):
    p = picker(person)
    task, line = next((t, x) for t, x in later(turned(p)) if x["kind"] == "cancel" and x["how"])
    held = {f"thing_{n}": "back" if u[0] in line["undo"] else "off" for n, u in enumerate(turns.units(task), 1)}
    words = {"stop": ["Stop it", "快停下"], "off": ["Never mind", "算了"], "more": []}
    words, rest = ({k: v[:1] for k, v in words.items()}, ", put it back the way it was") if p.known["lang"] == "en" else ({k: v[1:] for k, v in words.items()}, "，全都改回原样吧")
    seed = next(n for n in range(99) if turns.opening("cancel", "back", p.known["lang"], words, random.Random(n)) == (words["off"][0], False))
    first = next(n for n, u in enumerate(turns.units(task), 1) if u[0] in line["undo"])
    writer = Says({"request": words["stop"][0] + rest}, {"request": words["off"][0]}, held | {f"thing_{first}": "stays"}, {"request": words["off"][0] + rest}, held)
    reader = Says({"sounds": "clear", "means": "all off", "new": []}, held)
    assert turns.say(task, line, p, writer, reader, words, random.Random(seed)) == {"text": words["off"][0] + rest, "tries": 3, "opening": words["off"][0]}
    assert "the first request" in writer.asked[0] and words["off"][0] in writer.asked[0] and "the first words are not" in writer.asked[1] and "what becomes of this" in writer.asked[3]


class Understands:
    """Writes these lines, one after the other, and takes each of them for this change in place of the first thing."""

    def __init__(self, new, *lines):
        self.new, self.lines, self.told = new, [*lines], []

    def ask(self, system, prompt, form, **more):
        fields = form["properties"]
        if "request" in fields:
            self.told.append(prompt)
            return {"request": self.lines.pop(0)}
        if "wants" in fields:
            return {k: "other" if k.startswith("thing") else "not named" for k in fields}
        return {"sounds": "clear", "means": "other detail", "new": [{"change": self.new["function"], "value": self.new["value"]}]}


def corrected(p, name, value, right):
    """A switch that has been set, and a line that means `right` instead."""
    s = switches.BY_ID["settings", f"Appearance: {name}"]
    task = {"id": "x", "app": "settings", "lang": p.known["lang"], "request": "the first request", "changes": [{"function": s.id, "place": s.place, "value": value}], "goal": {}, "start": {"settings": {}}}
    lines = (turns.turner(p, task).turn("correct", "back") for _ in range(400))
    return task, next(x for x in lines if (x["changes"][0]["function"], x["changes"][0]["value"]) == right)


def test_the_right_one_alone_is_enough_where_there_is_only_room_for_one(person, monkeypatch):
    p, lang = picker(person), person.name[:2]
    task, line = corrected(p, "Position on screen", "Bottom", ("Appearance: Position on screen", "Right"))
    assert line["over"] == [0] and not line["undo"]
    said, beside = {"en": ("The dock on the right", "The dock belongs on the right, not at the bottom"), "zh": ("程序坞放在右边", "程序坞要放右边，不是下面")}[lang]
    for share, words, told in ((1, said, "only room for one of them"), (0, beside, "has done it already")):
        monkeypatch.setattr(turns, "ONLY", share)
        monkeypatch.setattr(turns, "opening", lambda *how: ("", False))
        writer = Understands(line["changes"][0], words)
        assert turns.say(task, line, p, writer, writer, {}, random.Random(1)) == {"text": words, "tries": 1, "opening": ""}
        assert told in writer.told[0] and ("The very first words" in writer.told[0]) != share


def test_somebody_who_names_the_right_place_does_not_have_to_say_that_the_first_one_goes_back(person, monkeypatch):
    p, lang = picker(person), person.name[:2]
    task, line = corrected(p, "Panel mode", "off", ("Appearance: Show Personal folder", "off"))
    assert line["undo"] == [0] and "over" not in line and [c["value"] for c in line["back"]] == ["on"]
    same, back, right = {"en": ("The personal folder goes away", "The personal folder goes away instead, so put the panel mode back", "The personal folder is what I meant, not the panel mode"),
                         "zh": ("个人文件夹关掉", "应该关掉的是个人文件夹，面板模式改回去", "要关的是个人文件夹，不是面板模式")}[lang]
    monkeypatch.setattr(turns, "opening", lambda *how: ("", False))
    for share, tries in ((1, 3), (0, 2)):
        monkeypatch.setattr(turns, "UNSAID", share)
        writer = Understands(line["changes"][0], same, back, right)
        assert turns.say(task, line, p, writer, writer, {}, random.Random(1)) == {"text": right if share else back, "tries": tries, "opening": ""}
        assert ("not that something has to be put back" in writer.told[0]) == bool(share) and "nothing tells that the first one was wrong" in writer.told[1]


def test_few_people_say_stop(person):
    words = {"stop": ["Stop it"], "off": ["No"], "more": []}
    for kind in turns.STOPPING:
        some = [turns.opening(kind, "", "en", words, random.Random(n)) for n in range(4000)]
        assert 0.05 < sum(stop for _, stop in some) / len(some) < 0.09 and all((first == "Stop it") == stop for first, stop in some if first)


@pytest.mark.parametrize(("written", "said"), [
    ("everything after the @ symbol.", "everything after the at sign."), ("the name before @, please", "the name before the at sign, please"), ("write to ada@example.org", "write to ada@example.org"),
    ("把邮箱里@前面的部分填上", "把邮箱里艾特符号前面的部分填上"), ("取@符号后面的内容", "取艾特符号后面的内容"), ("发给ada@example.org", "发给ada@example.org"),
])
def test_nobody_says_the_at_sign_as_it_is_written(written, said):
    assert make.at_said(written) == said


@pytest.mark.parametrize(("written", "said"), [
    ("make this heading 3.", "make this heading three."), ("add 1.15 line spacing on slide 12", "add one point one five line spacing on slide twelve"), ("fill in 10% more", "fill in ten percent more"),
    ("from 2007 to 2015", "from two thousand seven to twenty fifteen"), ("put 1,200 into B7", "put one thousand two hundred into B7"), ("open the Plan 2027 tab", "open the Plan 2027 tab"), ("write Room 12 there", "write Room 12 there"),
    ("把这段改成标题 3", "把这段改成标题三"), ("把2个空行删掉，第2行加粗", "把两个空行删掉，第二行加粗"), ("2027年4月14日那行改成30%", "二零二七年四月十四日那行改成百分之三十"), ("填上2.5", "填上二点五"),
    ("at 10:30", "at 10:30"), ("把第3,4行删掉", "把第3,4行删掉"), ("改成-5", "改成-5"), ("打开1月10日那张表", "打开1月10日那张表"),
])
def test_numbers_are_said_as_people_say_them(written, said):
    assert make.numbers_said("the tab Plan 2027, 1月10日", ["Room 12"], written) == said


def test_a_layout_that_comes_out_differently_by_hand_is_not_asked_for():
    layout = make.FUNCTIONS["simpress", "AssignLayout"]
    assert {layout.value(random.Random(n), {}, {}, {}) for n in range(60)} == {*functions.LAYOUTS} - {functions.NOT_ALIKE}


def test_a_number_in_a_name_may_be_said_in_words():
    place = {"kind": "table column", "at": [{"table": 0, "cells": "C1"}], "says": "column 3 of the table in the document, “10月”"}
    task = {"app": "swriter", "functions": ["DeleteColumns"], "goal": {"file": "汇总.docx"}, "changes": [{"function": "DeleteColumns", "place": place, "value": None}], "start": {}}
    known = {"lang": "zh", "files": {"汇总.docx": {"kind": "docx", "blocks": [{"table": [["项目", "9月", "10月"], ["水费", "31", "28"]]}]}}}
    assert "which row or column" in make.slip(task, known, "打开汇总，把九月那一列删掉") and not make.slip(task, known, "打开汇总，把十月那一列删掉")
    assert make.mentions("make the fee for room twelve bold", "Room 12") and not make.mentions("make the fee for room two bold", "Room 12")
    assert make.mentions("把二零二一年那一行加粗", "2021") and make.mentions("make the row for twenty twenty one bold", "2021") and not make.mentions("把二零二二年那一行加粗", "2021")


def test_a_heading_of_the_third_level_is_no_size_of_letters():
    known = {"lang": "zh", "files": {"a.docx": {"kind": "docx", "blocks": [{"words": "聚餐安排", "style": "Heading 2"}]}}}
    task = {"app": "swriter", "functions": ["Heading3ParaStyle"], "goal": {"file": "a.docx"}, "changes": [{"function": "Heading3ParaStyle", "value": None, "place": {"kind": "heading", "at": [{"paragraphs": [0, 0]}], "says": "the heading “聚餐安排”"}}]}
    assert "size" in make.slip(task, known, "把聚餐安排那个标题改成三号标题") and not make.slip(task, known, "把聚餐安排那个标题改成标题三")


def test_a_formula_counts_by_what_it_gives():
    assert make.formula_in("the formula =IF(C2>10,'yes','no')") == '=IF(C2>10,"yes","no")' and make.formula_in("=SUM('My Tab'!B2:B9)") == "=SUM('My Tab'!B2:B9)"
    f = make.FUNCTIONS["scalc", "formula SUM"]
    assert make.same_value(f, {"formula": "=SUM(B2:B9)"}, "=B2+B3") and not make.same_value(f, {"formula": "=SUM(B2:B9)"}, "the sum")


def test_a_new_formula_gives_something_in_every_cell():
    was, some = {"formula": ["error 532"]}, {"sheet A.C2": (None, {"formula": [4.0, 5.0]}), "sheet A.C1": (None, "Total")}
    assert not make.gives_nothing(some) and not make.gives_nothing(some | {"sheet A.D9": (was, {"formula": ["error 502"]})}) and not make.gives_nothing({"sheet A.C2": (None, {"formula": [0.0]})})
    assert make.gives_nothing(some | {"sheet A.C3": (None, {"formula": ["error 532", 1.0]})}) and make.gives_nothing(some | {"sheet A.C3": ("old", {"formula": ["", 1.0]})})


def test_a_date_is_no_number_to_add_up():
    tab = lambda heading: {"top": 1, "headings": ["Who", heading], "rows": [["a", 45210], ["b", 45300]]}
    assert formulas.number_columns(tab("Days")) == formulas.number_columns(tab("天数")) == [1] and not any(formulas.number_columns(tab(h)) for h in ("Date", "Start date", "年份", "送达日期", "Longitude (°E)", "区站号", "月", "代码", "Wind direction", "日最大风速的风向", "Sorting Field"))


def test_a_number_in_a_table_from_elsewhere_is_only_worked_on_as_its_name_allows():
    def asked(name, headings, rows, title="Farms", kind="new column", lang="zh"):
        """The columns that this formula is asked for."""
        file = {"kind": "xlsx", "source": "https://example.org/1", "title_of_source": title, "tabs": [{"name": "Sheet1", "title": "", "top": 1, "headings": headings, "rows": rows}]}
        value = next(f.value for f in formulas.FORMULAS if f.id == f"formula {name}")
        places = [p for p in functions.calc_places(file) if p["kind"] == kind]
        return {word for n in range(40) for p in places if (v := value(random.Random(n), {"lang": lang}, file, p)) for word in re.findall("“(.+?)”", v["words"])}

    rows = [[f"{place}县", 100.5 + n, 90.0 + n, 80.0 + 2 * n, 4 + n] for n, place in enumerate("东西南北中上下左")]
    crops = ["地区", "水稻产量（吨）", "玉米产量（吨）", "大豆产量（吨）", "单价（元/吨）"]
    assert asked("SUM", crops, rows, kind="beside the table") == {*crops[1:4]} and asked("AVERAGE", crops, rows, kind="beside the table") == {*crops[1:]}
    assert not asked("SUM", crops, rows, title="各县气温", kind="beside the table") and asked("plus percent", crops, rows) == {crops[4]}
    assert asked("row sum", crops, rows) == {crops[1], crops[3]} and not asked("growth", crops, rows) and asked("INDEX", crops, rows, kind="beside the table") == {*crops}
    assert not asked("INDEX", ["序号", *crops[1:]], rows, kind="beside the table") and not asked("LEFT", ["代码", *crops[1:]], rows) and asked("LEFT", crops, rows) == {"地区"}
    years = ["地区", "2021年", "2022年", "2023年", "经度"]
    assert asked("growth", years, rows) == {*years[1:4]} and not asked("growth", years, rows, title="各县平均气温") and asked("growth", years, rows, title="各县人口") and not asked("row sum", years, rows, title="各县人口")
    mixed = ["地区", "株高（cm）", "穗长（cm）", "全氮（g/kg）", "样品数"]
    assert asked("difference", mixed, rows) == {*mixed[1:3]} and not asked("row average", mixed, rows) and not asked("SUM", ["地区", "全国", "经度", "站号", "pH值"], [[f"{n}县", n + 0.5, n + 100.5, 54135 + n, 6 + n / 10] for n in range(9)], title="鸡蛋批发价格", kind="beside the table")
    assert [formulas.alike(a, b) for a, b in (("北京", "天津市"), ("Coal use (TWh)", "Gas use (TWh)"), ("重复1", "重复2"), ("总产量", "单产"), ("Rain", "Wind"), ("北京种蛋鸡场", "北京祖代及以上蛋鸡场"), ("钾离子", "钠离子"), ("total shares B", "net worth B"))] == [True, True, True, False, False, False, False, False]
    assert asked("difference", ["地区", "表层叶绿素a（μg/L）", "底层叶绿素a（μg/L）", "速效钾（mg/kg）", "速效磷（mg/kg）"], [[r[0], r[1], r[2], r[1], r[2]] for r in rows]) == {"表层叶绿素a（μg/L）", "底层叶绿素a（μg/L）"}
    assert not asked("INDEX", ["Rank", *crops[1:]], rows, kind="beside the table") and not asked("RANK", ["地区", "Time", "10米U风日均值(m/s)"], [r[:3] for r in rows]) and asked("RANK", ["地区", "Lead time"], [r[:2] for r in rows])
    sold = lambda *kinds: [[f"{place} Hill", kinds[n % 2], 100.5 + n] for n, place in enumerate(("East", "West", "North", "South", "Upper", "Lower", "Old", "New"))]
    average = lambda headings, rows: asked("AVERAGE", headings, rows, kind="beside the table", lang="en")
    assert average(["suburb", "kind", "price"], sold("Flat", "House")) == {"price"} and not average(["suburb", "kind", "Value"], sold("Flat", "House"))
    assert not average(["suburb", "measure", "price"], sold("Sales", "Median")) and not average(["project", "unit", "cost"], sold("EUR bn", "USD bn"))
    assert asked("COUNTIF", ["suburb", "measure", "price"], sold("Sales", "Median"), kind="beside the table", lang="en") == {"measure", "Sales", "Median"}
    assert asked("COUNTA", ["suburb", "kind", "price"], sold("Flat", "House"), kind="beside the table", lang="en") and not asked("COUNTA", ["Number of schools", "kind", "price"], sold("Flat", "House"), kind="beside the table", lang="en")
    assert not asked("SUM", ["地区", "年降雨量（mm）"], [r[:2] for r in rows], kind="beside the table")
    # Rounding leaves nothing of small numbers and of nearly equal ones, and a running total and a date some days later need rows that follow each other, or that don't.
    assert asked("ROUND", ["地区", "玉米产量（吨）"], [[r[0], r[1] / 3] for r in rows]) and not asked("ROUND", ["样品", "称重g"], [[r[0], r[1] / 100] for r in rows])
    assert not asked("ROUND", ["样品", "称重g"], [[r[0], 33 + n % 2 / 3] for n, r in enumerate(rows)])
    on = lambda labels: [[label, 100.5 + n] for n, label in enumerate(labels)]
    total = lambda labels: asked("running total", ["时间", "玉米产量（吨）"], on(labels))
    assert total(range(2001, 2009)) and total(["1997年", "2000年", "2003年"]) and total(["2024-01-05", "2024-01-09", "2024-02-01"]) and total([f"2014年{n:02d}月" for n in range(1, 9)])
    assert not total(["东县", "西县", "南县"]) and not total([2001, 2001, 2002, 2002]) and not total(["2024-01-05", "2024-01-05", "2024-02-01"])
    later = lambda labels: asked("days later", ["测定日期", "产量（吨）"], on(labels))
    assert later(["2024-01-05", "2024-01-09", "2024-02-01"]) and not later(["2024-01-05", "2024-01-06", "2024-01-07"])
    # Nobody adds up what is there at one time, what contains the other rows, or what begins again with the next department.
    assert asked("SUM", ["地区", "种鸡场（个）", *crops[2:]], rows, kind="beside the table") == {*crops[2:4]} and asked("row sum", years, rows) and not asked("row sum", ["机构数", *years[1:]], rows)
    assert not asked("AVERAGE", crops, [["全国合计", 860.5, 740.0, 660.0, 5], *rows], kind="beside the table") and not asked("SUM", ["Year", "River discharge"], [[2000 + n, 80.5 + n] for n in range(9)], kind="beside the table", lang="en")
    months = lambda *departments: asked("running total", ["部门", "月份", "产量（吨）"], [[f"{d}部", f"{m}月", 100.5 + m] for d in departments for m in range(1, 13)])
    assert months("一") and not months("一", "二")


def test_a_formula_is_only_asked_for_where_the_table_has_something_for_it():
    def asked(name, headings, columns, lang="en", **more):
        """What this kind of formula is, in a table with these columns."""
        file = {"kind": "xlsx", "tabs": [{"name": "Sheet1", "title": "", "top": 1, "headings": headings, "rows": [*map(list, zip(*columns))]}]} | more
        f = next(f for f in formulas.FORMULAS if f.id == f"formula {name}")
        some = [v for n in range(30) if (v := f.value(random.Random(n), {"lang": lang}, file, {"kind": f.places[0], "at": [{"sheet": "Sheet1", "cells": "Z2"}]}))]
        assert all(v["heading"] in v["typed"] if f.places == ("new column",) else not v["typed"] for v in some)
        return {v["formula"] for v in some}

    names, dates = ["Ann Berry", "Tom Carter", "Lily Dunn", "Max Ellis", "Eve Frost"], ["2027-01-29", "2027-03-05", "2027-02-11", "2027-05-31", "2027-04-02"]
    dated = lambda name, **more: asked(name, ["Who", "Due"], [names, dates], **more)
    assert dated("weekday") == {"=WEEKDAY(B2,2)"} and dated("weekday name") == {'=TEXT(B2,"dddd")'} and not dated("weekday name", lang="zh")
    assert dated("month and year") == {'=TEXT(B2,"mmmm yyyy")'} and dated("month and year", lang="zh") == {'=TEXT(B2,"yyyy年m月")'} and dated("quarter") == {"=ROUNDUP(MONTH(B2)/3,0)"}
    ends = [f"DATE(2027,{month},{day})" for month, day in ((6, 30), (7, 31), (8, 31))]
    assert dated("days until") == {f"=DAYS({end},B2)" for end in ends} and dated("working days until") == {f"=NETWORKDAYS(B2,{end})" for end in ends}
    assert not dated("weekday", source="https://example.org/1") and not asked("weekday", ["Who", "Due"], [names, ["2027-01-29", "soon", "", "2027-05-31", "2027-04-02"]])
    text = lambda name, some, lang="en": asked(name, ["No", "Text"], [range(1, len(some) + 1), some], lang)
    mails = [f"{n.split()[0].lower()}@kestrel.com" for n in names]
    assert text("before the at", mails) == {'=LEFT(B2,FIND("@",B2)-1)'} and text("after the at", mails) == {'=MID(B2,FIND("@",B2)+1,99)'} and not text("before the at", names) and not text("capitals", mails)
    assert text("last digits", ["0161 555 0101", "+61 412 345 678", "138 0013 8000"]) == set() and text("last digits", ["0161 555 0101", "604-555-0134"]) == {"=RIGHT(B2,4)"}
    assert text("first word", names) == {'=LEFT(B2,FIND(" ",B2)-1)'} and not text("first word", [*names, "Zoe"]) and not text("first word", names, "zh")
    assert text("capital letters", ["sea salt", "rice flour", "honey"]) == {"=PROPER(B2)"} and not text("capital letters", names) and text("capitals", names) == {"=UPPER(B2)"} and not text("capitals", ["ABC", "DEF"])
    halls = ["River Hall", "Town Hall", "Old Mill", "City Hall"]
    assert text("without a word", halls) == {'=SUBSTITUTE(B2," Hall","")'} and text("contains", halls) == {'=IF(ISNUMBER(SEARCH("Hall",B2)),"Yes","No")'}
    assert text("without a word", ["东城书店", "西城书店", "南山书店"], "zh") == {'=SUBSTITUTE(B2,"书店","")'} and not text("contains", ["东城书店", "西城书店", "南山书店"], "zh") and not text("without a word", names)
    number = lambda name, heading, some: asked(name, ["Thing", heading], [[f"Thing {n}" for n in range(len(some))], some])
    prices, stock = [12.4, 30.75, 8.2, 41.9, 27.35], [120, 75, 48, 210, 33]
    assert number("rounded up", "Price", prices) == {"=ROUNDUP(B2,0)"} and number("rounded down", "Price", prices) == {"=ROUNDDOWN(B2,0)"} and not number("rounded up", "Stock", stock)
    assert not number("rounded up", "Price", [12.4, 12.6, 12.1, 13.3, 12.9])
    assert number("next multiple", "Stock", stock) == {"=CEILING(B2,10)"} and number("next multiple", "Stock", [n * 10 for n in stock]) == {"=CEILING(B2,100)"}
    assert number("boxes", "Stock", stock) == {f"=ROUNDUP(B2/{n},0)" for n in (6, 8, 10, 12, 20)} and number("left over", "Stock", stock) == {f"=MOD(B2,{n})" for n in (6, 8, 10, 12, 20)} and not number("boxes", "Guests", stock)
    assert number("COUNT", "Price", [12.4, "", 8.2, 41.9, 27.35]) == {"=COUNT(B2:B6)"} and not number("COUNT", "Price", prices) and number("missing", "Price", [12.4, "", 8.2, 41.9, 27.35]) <= {f'=IF(ISBLANK(B2),"{no}","{yes}")' for no, yes in formulas.FILLED_IN["en"]}
    months = lambda name, *columns: asked(name, ["Farm", "Jan", "Feb", "Mar"], [names, *columns])
    full, gap = [90, 110, 95, 120, 105], [90, "", 95, 120, 105]
    assert months("distance", full, full, full) == {"=ABS(C2-B2)", "=ABS(D2-C2)"} and months("row count", full, gap, full) == {"=COUNT(B2:D2)"} and not months("row count", full, full, full)
    # Where March is empty as well, less is said than that February has nothing before it.
    assert months("growth or zero", full, gap, full) == {"=IFERROR((D2-C2)/C2,0)"} and not months("growth or zero", full, full, gap)
    kinds = ["Wool", "Silk", "Wool", "Wool", "Silk"]
    shop = lambda name: asked(name, ["Thing", "Kind", "Price"], [names, kinds, prices])
    assert shop("MAXIFS") == {'=MAXIFS(C2:C6,B2:B6,"Wool")'} and shop("MINIFS") == {'=MINIFS(C2:C6,B2:B6,"Wool")'} and shop("join three") == set()
    assert asked("join three", ["Who", "Kind", "Where"], [names, kinds, halls + ["Mill"]]) == {'=TEXTJOIN(", ",1,A2:C2)'}


def test_every_way_to_count_the_weeks_is_right():
    week = {"formula": "=ISOWEEKNUM(B2)", "also": ["=WEEKNUM(B2,2)", "=WEEKNUM(B2)"]}
    assert [v["formula"] for v in make.alike("formula week", week)] == ["=ISOWEEKNUM(B2)", "=WEEKNUM(B2,2)", "=WEEKNUM(B2)"] and make.alike("Bold", None) == [None] and make.alike("formula SUM", {"formula": "=SUM(B2:B9)"}) == [{"formula": "=SUM(B2:B9)"}]


def test_something_grows_only_from_one_month_to_the_next():
    assert [functions.month(w) for w in ("March 2027", "sept", "2027-03", "2027年3月", "三月", "十月", "十二月", "market", "3", "2027", "2027-03-05", "")] == [3, 9, 3, 3, 3, 10, 12, 0, 0, 0, 0, 0]
    assert all(functions.in_time(some) for some in (["十一月", "十二月", "一月"], ["2026-11", "2026-12", "2027-01"], ["2024", "2025", "2026"], [2025, 2026], ["2025年", "2026年"]))
    assert not any(functions.in_time(some) for some in (["三月", "二月", "一月"], ["2027-01-15", "2027-01-22"], ["2024", "2026"], ["January", "March"], ["Farm", "Mill"]))
    file = lambda headings, rows: {"kind": "xlsx", "tabs": [{"name": "Costs", "title": "", "top": 1, "headings": headings, "rows": rows}]}
    down, over = file(["Month", "Spent"], [[f"2027-0{n}", 100 * n] for n in range(1, 8)]), file(["Thing", "Jan", "Feb", "Mar"], [[f"Farm {n}", 90 + n, 100 + n, 120 + n] for n in range(9)])
    found = lambda file: {p["kind"]: v for p in functions.calc_places(file) if p["kind"] in make.NEW_COLUMN and (v := formulas.growth(random.Random(1), {"lang": "en"}, file, p))}
    assert {k: (v["formula"], v.get("above")) for k, v in found(down).items()} == {"new column from the second row on": ("=(B3-B2)/B2", 2)}
    [(kind, value)] = found(over).items()
    assert kind == "new column" and value["formula"] in ("=(C2-B2)/B2", "=(D2-C2)/C2") and value["hundred"] == value["formula"] + "*100" and "above" not in value
    place = next(p for p in functions.calc_places(over) if p["kind"] == "new column")
    assert {formulas.difference(random.Random(n), {"lang": "en"}, over, place)["formula"] for n in range(20)} == {"=C2-B2", "=D2-C2"}


def test_nobody_wants_a_comma_in_a_year():
    kinds = lambda heading, first: {p["kind"] for p in functions.calc_places({"kind": "xlsx", "tabs": [{"name": "Cars", "title": "", "top": 1, "headings": ["Car", heading], "rows": [[f"Car {n}", first + n] for n in range(9)]}]})}
    assert "large numbers" in kinds("Miles", 41000) and not any("large numbers" in kinds(*x) for x in (("Built", 2011), ("Extension", 4100), ("工号", 20270)))


def test_the_file_manager_does_what_the_goal_says(person):
    known = picker(person).known
    everything = home.paths(known)
    for action in home.ACTIONS:
        here = known | {"trash": [p for p in known["files"] if p.startswith("Downloads/")][:2]} if "trash" in action.what else known
        place = next(p for p in home.places(here) if p["kind"] == action.what)
        value = action.value(random.Random(1), here, home.meant(place)[0]) if action.value else None
        goal = home.outcome(here, action, place, value)
        assert goal and not any(k.startswith("files ") and k[6:] in everything and v is not None for k, v in goal.items() if action.id != "view.restore-from-trash"), action.id
    old = {"files": {"Documents/Old/a.txt": {"kind": "txt"}, "Documents/Old/b.txt": {"kind": "txt"}, "Documents/c.zip": {"kind": "zip", "inside": ["x.txt", "y.txt"]}}}
    folder = {"kind": "own folder", "path": "Documents/Old"}
    assert home.outcome(old | {"files": {"Documents/Old/a.txt": {}}}, home.BY_ID["view.rename folder"], folder, "New") == {
        "files Documents/Old": None, "files Documents/Old/a.txt": None, "files Documents/New": "folder", "files Documents/New/a.txt": {"as": "Documents/Old/a.txt"}}
    assert home.outcome(old, home.BY_ID["view.compress folder"], folder, "all")["files Documents/all.zip"]["zip"] == {"Old/a.txt": "Documents/Old/a.txt", "Old/b.txt": "Documents/Old/b.txt"}
    assert home.outcome(old, home.BY_ID["view.move-to-trash folder"], folder, None)["trash Documents/Old"] == {"tree": "Documents/Old"}
    assert home.outcome(old, home.BY_ID["view.extract-here"], {"path": "Documents/c.zip"}, None) == {"files Documents/c": "folder", "files Documents/c/x.txt": {"in": ["Documents/c.zip", "x.txt"]}, "files Documents/c/y.txt": {"in": ["Documents/c.zip", "y.txt"]}}


def test_what_comes_next_in_the_file_manager_is_about_what_the_first_change_has_left():
    known = {"files": {f"Documents/{n}": {"kind": n[-3:]} for n in ("a.pdf", "b.pdf")} | {"Documents/c.zip": {"kind": "zip", "inside": ["x.txt", "y.txt"]}, "Downloads/d.txt": {"kind": "txt"}}, "trash": []}
    file = lambda path, kind="file": {"kind": kind, "path": path, "says": path}

    def two(first, place, value, then, other=None):
        one = {"function": first, "place": place, "value": value}
        return [one, {"function": then, "place": home.next_place(one, home.BY_ID[then]), "value": other}]

    renamed = two("view.rename", file("Documents/a.pdf"), "plan", "view.cut", "Downloads")
    assert home.after_all(known, renamed) == {"files Documents/a.pdf": None, "files Documents/plan.pdf": None, "files Downloads/plan.pdf": {"as": "Documents/a.pdf"}}
    copied = two("view.copy", file("Documents/a.pdf"), "Downloads", "view.rename", "plan")
    assert home.after_all(known, copied) == {"files Downloads/a.pdf": None, "files Downloads/plan.pdf": {"as": "Documents/a.pdf"}}
    both = file("Documents", "several files") | {"paths": ["Documents/a.pdf", "Documents/b.pdf"]}
    packed = two("view.compress several", both, "all", "view.cut", "Downloads")
    assert home.after_all(known, packed) == {"files Documents/all.zip": None, "files Downloads/all.zip": {"zip": {"a.pdf": "Documents/a.pdf", "b.pdf": "Documents/b.pdf"}}}
    thrown = home.after_all(known, two("view.compress several", both, "all", "view.move-to-trash several"))
    assert thrown["trash Documents/b.pdf"] == {"as": "Documents/b.pdf"} and thrown["files Documents/a.pdf"] is None and thrown["files Documents/all.zip"]["zip"]
    opened = home.after_all(known, two("view.extract-here", file("Documents/c.zip", "zip file"), None, "view.move-to-trash"))
    assert opened["files Documents/c/x.txt"] == {"in": ["Documents/c.zip", "x.txt"]} and opened["trash Documents/c.zip"] == {"as": "Documents/c.zip"} and opened["files Documents/c.zip"] is None
    assert home.after_all(known, [{"function": "view.move-to-trash", "place": file("Documents/c.zip"), "value": None}, {"function": "view.extract-here", "place": file("Documents/c.zip", "zip file"), "value": None}]) is None
    assert home.further(renamed) == 5 and home.further(packed) == 5

    task = {"app": "files", "functions": [c["function"] for c in renamed], "changes": renamed, "goal": {}}
    say = lambda change, file, value: {"change": change, "file": file, "tab": "", "where": "", "value": value}
    heard = lambda *names: make.misread(known, task, {"sounds": "clear", "changes": [say("rename file", "Documents/a.pdf", "plan"), *(say("move to another folder", n, "Downloads") for n in names)]}, None)
    assert not any(heard(name) for name in ("Documents/a.pdf", "Documents/plan.pdf", "plan")) and heard("Documents/b.pdf") and heard()


def test_a_task_in_the_file_manager_may_be_about_several_things(person):
    p = picker(person)
    some = [t for t in (tried(lambda: p.home_task(w)) for w in (2, 3) for _ in range(150)) if t]
    assert {len(t["changes"]) for t in some} == {1, 2, 3} and any("also" in t["changes"][-1]["place"] for t in some)
    for t in (t for t in some if len(t["changes"]) == 3):
        names = [n for c in t["changes"] for n in home.meant(c["place"])]
        assert not any(a != b and (a == b or a.startswith(f"{b}/")) for a in names for b in names) and t["start"].get("selected") is None
        gone = [n for c in t["changes"] if c["function"].startswith(("view.move-to-trash", "view.cut", "view.rename", "view.delete")) for n in home.meant(c["place"])]
        assert not any(str(c["value"]) == n or str(c["value"]).startswith(f"{n}/") for c in t["changes"] for n in gone)


def tried(make_it):
    try:
        return make_it()
    except make.Bad:
        return None


def test_several_files_are_one_change_for_whoever_asks_and_one_for_each_file_for_the_reading_model():
    some = {f"Downloads/{n}.pdf": {"kind": "pdf"} for n in "ab"} | {"Downloads/c.png": {"kind": "png"}, "Documents/Bills/d.txt": {"kind": "txt"}}
    known = {"files": some, "short": {"folders": ["Invoices"], "names": []}}
    place = next(p for p in home.places(known) if p["kind"] == "several files" and "all PDF files" in p["says"])
    assert place["paths"] == ["Downloads/a.pdf", "Downloads/b.pdf"]
    task = {"app": "files", "functions": ["view.new-folder several"], "changes": [{"function": "view.new-folder several", "place": place, "value": "Invoices"}], "goal": {}}
    assert home.outcome(known, home.BY_ID["view.new-folder several"], place, "Invoices") == {
        "files Downloads/Invoices": "folder", "files Downloads/a.pdf": None, "files Downloads/b.pdf": None, "files Downloads/Invoices/a.pdf": {"as": "Downloads/a.pdf"}, "files Downloads/Invoices/b.pdf": {"as": "Downloads/b.pdf"}}
    say = lambda change, file, value="": {"change": change, "file": file, "tab": "", "where": "", "value": value}
    new, move = say("new folder", "Downloads", "Invoices"), "move to another folder"
    heard = lambda *changes: make.misread(known, task, {"sounds": "clear", "changes": [*changes]}, None)
    assert not heard(new, say(move, "Downloads/a.pdf", "Downloads/Invoices"), say(move, "Downloads/b.pdf", "Invoices"))
    assert not heard(new, say(move, "Downloads/a.pdf, Downloads/b.pdf", "Downloads/Invoices"))
    assert heard(new, say(move, "Downloads/a.pdf", "Invoices")) and heard(new, *(say(move, f"Downloads/{n}", "Invoices") for n in ("a.pdf", "b.pdf", "c.png")))


def test_switches_start_as_something_else_than_what_is_asked_for():
    for seed in range(300):
        rng = random.Random(seed)
        app = rng.choice(("settings", "browser"))
        some, start = switches.pick(rng, app, rng.choice((1, 2, 4)))
        assert not any(pair <= {s.name for s, _ in some} for pair in switches.APART)
        goal = {k.removeprefix("setting "): v for k, v in switches.goal(some).items()}
        assert all(s.now(start) != option and s.daily and not s.left_out for s, option in some)
        assert len(goal) == sum(len(s.options[option]) for s, option in some), "two of them are about the same key"
        assert set(switches.begin(rng, some, lambda: "a.docx")) >= {"shown", "nothing", "behind"}
    assert all(s.default in s.options for s in switches.SWITCHES if s.app == "browser")


# The pages of the web browser.

TEXTS = {
    "en": {
        "list": {"file": "seeds to order", "lines": ["Runner beans", "Early carrots", "Winter kale", "Sweet peas", "Red onions", "Leeks", "Dwarf sunflowers", "Beetroot", "Parsnips", "Chard", "Broad beans", "Lettuce"], "more": ["Spring cabbage", "Radishes"]},
        "notes": {"file": "allotment", "lines": ["ask Tom about the shed key", "the water is off until March", "bring the long rake back", "new compost comes on Friday", "paint the gate before winter", "swap two beds with the neighbours", "look for the blue bucket"], "more": ["order netting for the peas"]},
        "log": {"file": "greenhouse", "messages": ["door open", "door closed", "heater started", "heater stopped", "fan failure at the back", "failure of the pump", "tank full"], "problem": "failure"},
        "script": {"file": "tidy", "lines": ["mkdir -p copies", "cp *.txt copies", "echo done"]}, "names": ["pump trouble", "what is here", "both lists", "short list"],
    },
    "zh": {
        "list": {"file": "要买的种子", "lines": ["豇豆", "早熟胡萝卜", "羽衣甘蓝", "甜豌豆", "红洋葱", "大葱", "矮向日葵", "甜菜", "防风草", "牛皮菜", "蚕豆", "生菜"], "more": ["春甘蓝", "樱桃萝卜"]},
        "notes": {"file": "菜地备忘", "lines": ["问老唐工具房的钥匙在哪", "三月以前没有水", "把长耙子还回去", "周五送新的堆肥来", "入冬前把门刷一遍", "和邻居换两块地", "找一下蓝色的水桶"], "more": ["给豌豆订一张网"]},
        "log": {"file": "温室记录", "messages": ["门已打开", "门已关上", "加热器启动", "加热器停止", "后面的风扇故障", "水泵故障", "水箱已满"], "problem": "故障"},
        "script": {"file": "整理", "lines": ["mkdir -p 副本", "cp *.txt 副本", "echo 好了"]}, "names": ["水泵的问题", "这里有什么", "两份合在一起", "短清单"],
    },
}
WEB = {
    "bookmarks": [
        ["Bookmarks bar", [["Travel", [["Night trains in Europe", "https://railnotes.com/night-trains"], ["Packing list for a weekend", "https://railnotes.com/packing-list"]]], ["Tide times", "https://harbour.org/tides"]]],
        ["Other bookmarks", [["Garden", [["How to repot a fern", "https://gardenpath.com/fern"], ["Planting garlic", "https://gardenpath.com/garlic"], ["Pruning roses", "https://gardenpath.com/roses"]]], ["Choir plan", "https://choir.org/plan"]]],
    ],
    "visits": [[12, "Tide times", "https://harbour.org/tides"], [300, "Pruning roses", "https://gardenpath.com/roses"], [2000, "How to repot a fern", "https://gardenpath.com/fern"], [2100, "Tide times", "https://harbour.org/tides"], [14000, "Choir plan", "https://choir.org/plan"]],
    "downloads": [[200, "choir plan.pdf", "https://choir.org/plan"], [5000, "garlic guide.pdf", "https://gardenpath.com/garlic"], [50000, "tides.zip", "https://harbour.org/tides"]],
}
BROWSER = {
    "en": {
        "sites": [{"address": f"{a}{b}.com", "pages": [{"title": f"{a.title()} {b} {c} page", "short": f"{a} {c}"} for c in ("first", "second", "third")]} for a in ("garden", "harbour", "train") for b in ("path", "notes")],
        "folders": [{"name": n, "titles": [f"{a.title()} {b} {c} page" for c in ("first", "second", "third")]} for n, a, b in (("Travel", "train", "path"), ("Home", "garden", "path"), ("Sea", "harbour", "notes"))],
        "new": [{"name": "ferry times", "address": "islandferry.com"}, {"name": "old maps", "address": "mapcellar.org"}], "gone": ["choir plan", "garlic guide", "old map"],
    },
    "zh": {
        "sites": [{"address": f"{a}{b}.com", "pages": [{"title": f"{t}{u}的第{c}页", "short": f"{t}{c}"} for c in "一二三"]} for a, t in (("garden", "花园"), ("harbour", "海港"), ("train", "火车")) for b, u in (("path", "小路"), ("notes", "笔记"))],
        "folders": [{"name": n, "titles": [f"{t}的第{c}页" for c in "一二三"]} for n, t in (("旅行", "火车小路"), ("家里", "花园小路"), ("海边", "海港笔记"))],
        "new": [{"name": "轮渡时刻", "address": "islandferry.com"}, {"name": "旧地图", "address": "mapcellar.org"}], "gone": ["合唱计划", "大蒜指南", "旧地图"],
    },
}


def asked(id, kind, says="", value=None, lang="en"):
    place = next(p for p in browsing.places(WEB, lang) if p["kind"] == kind and says in p["says"])
    return {"function": id, "place": place, "value": value}


def test_what_the_pages_of_the_browser_do_is_worked_out_on_what_it_remembers():
    ways = lambda *changes: browsing.goals(WEB, [*changes])
    fern = "web bookmarks: Other bookmarks/Garden/How to repot a fern"
    assert ways(asked("Bookmarks: Edit", "bookmark", "fern", "ferns")) == [{fern: None, "web bookmarks: Other bookmarks/Garden/ferns": "https://gardenpath.com/fern", "web bookmarks: in Other bookmarks/Garden": ["ferns", "Planting garlic", "Pruning roses"]}]
    new = ways(asked("Bookmarks: Add new bookmark", "folder", "Travel", {"name": "Ferry", "address": "islandferry.com"}))
    assert [w["web bookmarks: Bookmarks bar/Travel/Ferry"] for w in new] == ["http://islandferry.com/", "https://islandferry.com/"]
    assert new[0]["web bookmarks: in Bookmarks bar/Travel"] == {"others": ["Night trains in Europe", "Packing list for a weekend"], "anywhere": ["Ferry"]}
    folder = asked("Bookmarks: Add new folder", "folder", "bar", "Sea")
    into = {"function": "Bookmarks: Copy", "place": asked("", "bookmark", "Tide")["place"], "value": browsing.path_of(folder)}
    assert ways(folder, into) == [{"web bookmarks: in Bookmarks bar": {"others": ["Travel", "Tide times"], "anywhere": ["Sea"]}, "web bookmarks: Bookmarks bar/Sea": "folder", "web bookmarks: in Bookmarks bar/Sea": ["Tide times"], "web bookmarks: Bookmarks bar/Sea/Tide times": "https://harbour.org/tides"}]
    gone = ways(asked("Bookmarks: Delete folder", "own folder", "Travel"))[0]
    assert gone["web bookmarks: in Bookmarks bar"] == ["Tide times"] and gone["web bookmarks: in Bookmarks bar/Travel"] is None and gone["web bookmarks: Bookmarks bar/Travel/Night trains in Europe"] is None
    assert ways(asked("History: Delete selected items", "site", "gardenpath")) == [{"web history: visits https://gardenpath.com/roses": None, "web history: visits https://gardenpath.com/fern": None}]
    day = ways(asked("History: Delete browsing data", "history", value="last 24 hours"))
    assert day == [{"web history: visits https://harbour.org/tides": 1, "web history: visits https://gardenpath.com/roses": None}, day[0] | {"web history: download choir plan.pdf": None}]
    assert ways(asked("Downloads: Clear all", "downloads")) == [{f"web history: download {n}": None for n in ("choir plan.pdf", "garlic guide.pdf", "tides.zip")}]
    assert browsing.number(WEB, "Bookmarks bar/Travel") == 2 and browsing.number(WEB, "Other bookmarks/Garden") == 7


def test_nobody_asks_for_two_things_that_get_in_each_others_way_on_the_pages_of_the_browser():
    fern, garden = asked("Bookmarks: Edit", "bookmark", "fern", "ferns"), asked("Bookmarks: Delete folder", "own folder", "Garden")
    folder = asked("Bookmarks: Add new folder", "folder", "Garden", "Sea")
    into = {"function": "Bookmarks: Add new bookmark", "place": browsing.just_made(folder), "value": {"name": "Ferry", "address": "islandferry.com"}}
    assert browsing.clash(WEB, [fern, garden]) and browsing.clash(WEB, [asked("Bookmarks: Copy", "bookmark", "Choir", "Other bookmarks/Garden"), garden])
    assert browsing.clash(WEB, [asked("History: Delete from history", "page", "roses"), asked("History: Delete browsing data", "history", value="last 24 hours")])
    assert not browsing.clash(WEB, [folder, into]) and not browsing.clash(WEB, [fern, asked("Downloads: Clear all", "downloads")])


@pytest.mark.parametrize("lang", ["en", "zh"])
def test_a_request_about_the_browser_is_understood_by_the_names_of_things(lang):
    say = lambda what="", where="", value="": {"what": what, "where": where, "value": value}
    new = asked("Bookmarks: Add new bookmark", "folder", "Garden", {"name": "Ferry", "address": "islandferry.com"}, lang)
    assert not browsing.understood(new, say(f"Ferry | {browsing.said('islandferry.com', lang)}", "Other bookmarks > Garden")) and browsing.understood(new, say("Ferry | islandferry.com", "Travel")) and browsing.understood(new, say("Ferry", "Garden"))
    copy = asked("Bookmarks: Copy", "bookmark", "fern", "Bookmarks bar/Travel")
    assert not browsing.understood(copy, say("How to repot a fern", "Travel")) and not browsing.understood(copy, say("How to repot a fern", "Garden", "Travel")) and browsing.understood(copy, say("How to repot a fern", "Garden"))
    assert not browsing.understood(asked("History: Delete from history", "page", "roses"), say("Pruning roses | gardenpath.com")) and browsing.understood(asked("History: Delete from history", "page", "roses"), say("Choir plan"))
    assert not any(" except " in p["says"] and p["path"] in ("Bookmarks bar", "Other bookmarks") for p in browsing.places(WEB, lang)), "nobody knows whether the folders there are meant as well"
    but = asked("Downloads: Delete several", "several downloads", "except")
    assert len(browsing.apart(but)) == 2 and {c["function"] for c in browsing.apart(but)} == {"Downloads: Delete from history"}
    one = [asked("Downloads: Delete from history", "download", "garlic")]
    assert not browsing.slip(one, "take the garlic guide off the download list") and not browsing.slip(one, "把大蒜指南从下载列表里去掉")
    assert browsing.slip(one, "delete the garlic guide") and browsing.slip(one, "把下载列表里大蒜指南那个 pdf 文件删掉") and not browsing.slip(one, "把下载列表里大蒜指南那个文件删掉，文件本身保留") and not browsing.slip(one, "从下载列表里删掉大蒜指南，别删文件")
    assert not browsing.slip(one, "把书签里的花园文件夹删掉，再从下载列表里去掉大蒜指南"), "a folder is no file"
    assert browsing.slip([], "delete all of gardenpath.com") and browsing.slip([], "清除gardenpath.com的历史记录")
    recent = [{"function": "History: Delete browsing data", "place": {"kind": "history", "path": "", "says": "the history of the web browser"}, "value": "last 7 days"}]
    assert browsing.slip(recent, "浏览记录只留最近七天的，其他都删掉") and browsing.slip(recent, "keep the last seven days of my history and clear the rest")
    assert not browsing.slip(recent, "把最近七天的浏览记录清掉") and not browsing.slip(recent, "clear my history of the last seven days, but leave the downloads alone")


def test_what_is_made_up_for_the_browser_has_no_real_sites_and_nothing_twice():
    good = BROWSER["zh"]
    bad = good | {"sites": [*good["sites"], {"address": "taobao.com", "pages": [{"title": "手工花盆", "short": "花盆"}]}, {"address": "teacup.net", "pages": [{"title": "Tea cups of the year", "short": "cups"}]}], "new": [*good["new"], {"name": "独立设计师平台", "address": "dushusheji.com"}]}
    assert browsing.sound(bad, "zh") == good
    with pytest.raises(ValueError):
        browsing.sound(good | {"folders": good["folders"][:2]}, "zh")


def typed_tasks(folder):
    return [t for seed in range(2) for t in make.pick(picker(folder, seed), 40, seed, ("terminal",))[0]]


def test_what_is_typed_in_the_terminal_leads_to_the_goal_and_other_things_do_not(person):
    some = typed_tasks(person)
    assert len({f for t in some for f in t["functions"]}) > 16 and {t["begins"] for t in some} == {"shown", "elsewhere", "far", "nothing", "behind"}
    assert all(t["refused"] and all(set(x) in ({"type"}, {"keys"}) for x in t["commands"]) for t in some)
    wanted = lambda v: v["is"] if isinstance(v, dict) and "is" in v else v
    for t in (t for t in some if "nano" not in t["functions"]):
        there = Here.after(person / "home", [[f"cd {terminal.typed(t['start'].get('terminal', ''))}", *(x["type"] for x in t["commands"])]])[0]
        assert any({*there} == {*way} and all(compare.same(k, there[k], wanted(v)) for k, v in way.items()) for way in t["goal"]["ways"]), t


def test_a_path_is_typed_from_where_somebody_is():
    here = "Documents/Lake Trip"
    assert terminal.typed(f"{here}/map.pdf", here=here) == "map.pdf" and terminal.typed(f"{here}/old map.pdf", here=here) == '"old map.pdf"'
    assert terminal.typed(here, "*.pdf", here) == "*.pdf" and terminal.typed(here, "*.pdf") == '"Documents/Lake Trip"/*.pdf' and terminal.typed(here, here=here) == "."
    assert terminal.typed("Downloads/a b.zip", here=here) == '~/"Downloads/a b.zip"' and terminal.typed("Downloads", "*.zip", here) == "~/Downloads/*.zip"


def test_nobody_removes_the_folder_in_which_the_terminal_is():
    typed = lambda folder, seed: [x["type"] for x in terminal.commands(random.Random(seed), [asked_for("rm folder", "own folder", "Documents/Garden")], {"terminal": folder})]
    for seed in range(20):
        assert typed("Documents/Garden", seed) == typed("Documents/Garden/Old", seed) == ["cd ~/Documents", "ls", "rm -r Garden", "ls"] and not any(x.endswith(" .") for x in typed("Documents", seed))


def test_a_list_of_names_may_have_any_order_and_a_text_any_capitals():
    names = {"names": ["b.pdf", "Old Lists"]}
    assert compare.same("files a.txt", {"text": ["./Old Lists/", "Documents/b.pdf"]}, names) and not compare.same("files a.txt", {"text": ["b.pdf"]}, names) and not compare.same("files a.txt", "folder", names)
    assert compare.same("files a.txt", {"text": ["runner beans."]}, {"text": ["Runner beans"]}) and not compare.same("files a.txt", {"text": ["Runner beans", "Leeks"]}, {"text": ["Leeks", "Runner beans"]})


def asked_for(function, kind, path="Documents/Garden/a.txt", value=(), **place):
    return {"function": function, "place": {"kind": kind, "path": path, "says": f"“{path}”"} | place, "value": dict(value)}


def test_nobody_asks_for_two_things_in_the_terminal_that_get_in_each_others_way():
    away, names = asked_for("mv several", "files of a sort", "Documents/Garden", {"to": "Desktop"}, paths=["Documents/Garden/a.txt"], end="txt"), asked_for("ls", "folder", "Documents/Garden", {"name": "all"})
    gone, came = {"files Documents/Garden/a.txt": None, "files Desktop/a.txt": "x"}, {"files Documents/Garden/all.txt": {"text": ["a.txt"]}}
    assert terminal.clash([away, names], [gone, gone | came]) and terminal.clash([away, asked_for("rm", "file")], [gone, gone])
    assert not terminal.clash([away, asked_for("mkdir", "folder", "Downloads", {"name": "new"})], [gone, gone | {"files Downloads/new": "folder"}])
    assert terminal.clash([names, asked_for("mkdir", "folder", "Documents/Garden", {"name": "new"})], [came, came | {"files Documents/Garden/new": "folder"}])


def test_a_request_for_the_terminal_is_understood_by_what_it_is_about():
    empty = {"ending": "", "name": "", "to": "", "line": "", "word": "", "number": 0}
    copies = asked_for("cp several", "files of a sort", "Documents/Garden", {"to": "Desktop/Old Lists"}, end="pdf")
    assert not terminal.understood(copies, empty | {"path": "Documents/Garden/*.pdf", "ending": "pdf", "to": "Desktop/Old Lists"}) and terminal.understood(copies, empty | {"path": "Documents/Garden", "to": "Desktop/Old Lists"})
    some = asked_for("tail", "long text", value={"number": 10, "name": "short list"})
    assert not terminal.understood(some, empty | {"path": "Documents/Garden/a.txt", "number": 10, "name": "Short list.txt"}) and terminal.understood(some, empty | {"path": "Documents/Garden/a.txt", "number": 5, "name": "short list"})
    line, shown = asked_for("echo", "text", value={"line": "Radishes"}), {"terminal": "Documents/Garden"}
    assert not terminal.slip([line], shown, "put radishes at the end of the list") and terminal.slip([line], shown, "put radishes on the list") and terminal.slip([line], {}, "put radishes at the end of the list")
    assert "which nobody sees" in terminal.slip([line], shown | {"open": [{"file": "a.docx", "at": {}}]}, "put radishes at the end of the list")
    assert not terminal.slip([line], {}, "用终端在 garden 文件夹的清单最后加一行樱桃萝卜") and terminal.slip([line], shown, "grep the list and put radishes at the end")
    copied = [asked_for("cp folder", "own folder", "Documents/Garden", {"name": "Plans"})]
    assert "not into it" in terminal.slip(copied, shown, "copy the garden folder into the garden folder in documents and call it plans") and "not into it" in terminal.slip(copied, shown, "把 garden 文件夹复制一份到文档下的 garden 文件夹里，名字叫 plans")
    assert not terminal.slip(copied, shown, "make a copy of the garden folder in documents and call it plans")
    both = [asked_for("mkdir", "folder", "Downloads", {"name": "new"}), line]
    assert terminal.slip(both, {}, "make a folder called new in downloads. then open the terminal and put radishes at the end of the list") and not terminal.slip(both, {}, "in the terminal, make a folder called new in downloads. then put radishes at the end of the list in the garden folder")


def test_a_folder_that_nobody_sees_has_to_be_named():
    slip = lambda app, change, start, said: make.slip({"app": app, "functions": [change["function"]], "changes": [change], "start": start, "goal": {}}, {"lang": "en", "files": {}}, said)
    moved, said = asked_for("mv file", "file", value={"to": "Downloads"}), "move a to my downloads"
    assert "does not name the folder “Garden”" in slip("terminal", moved, {"terminal": ""}, said)
    assert not slip("terminal", moved, {"terminal": "Documents/Garden"}, said) and not slip("terminal", moved, {"terminal": ""}, "move a from the garden folder to my downloads")
    trashed, said = asked_for("view.move-to-trash", "file"), "move the a file to the trash"
    assert all("“Garden”" in slip("files", trashed, start, said) for start in ({}, {"folder": "Documents"})) and not slip("files", trashed, {"folder": "Documents/Garden"}, said)
    # In the home folder everybody has the same few folders.
    assert not slip("files", asked_for("view.move-to-trash", "file", "Downloads/plan.pdf"), {}, "move the plan to the trash")
    assert make.named_folder("Documents/春招方案", "把春招方案里的表移走") and not make.named_folder("Documents/春招方案", "把招聘文件移走") and not make.named_folder("Documents/The Studio", "move the list to the desktop")


def test_a_question_does_not_say_that_something_is_to_be_gone_for_good():
    slip = lambda function, said: make.slip({"app": "files", "functions": [function], "changes": [asked_for(function, "file", "Pictures/晨间仪式.png")], "start": {}, "goal": {}}, {"lang": "zh", "files": {}}, said)
    gone = "view.delete-permanently-menu-item"
    assert all("only asks" in slip(gone, said) for said in ("图片里的晨间仪式可以彻底删掉吗", "图片里的晨间仪式要不要永久删除", "should I delete 晨间仪式 in pictures for good", "is it ok to delete 晨间仪式 in pictures for good"))
    assert not any(slip(gone, said) for said in ("请把图片里的晨间仪式彻底删除", "能不能帮我把图片里的晨间仪式彻底删除？", "麻烦把图片里的晨间仪式彻底删除，可以吗？", "could you please delete 晨间仪式 in pictures for good?"))
    assert "a dot is left" in slip(gone, "把图片里的晨间仪式点永久删除") and "nobody says" in slip(gone, "delete the 晨间仪式 docx in pictures for good")
    assert "nobody says" not in slip(gone, "把图片里的晨间仪式PPT永久删除")
    # Nothing is left over in a request that names no file, and people also say 点 when they mean a click.
    nameless = lambda said: make.slip({"app": "files", "functions": ["win.zoom-in"], "changes": [{"function": "win.zoom-in", "place": {"kind": "window", "says": "this window"}, "value": {}}], "start": {}, "goal": {}}, {"lang": "zh", "files": {}}, said)
    assert not any("a dot is left" in nameless(said) for said in ("把图标放大点", "把这里的图标调大点", "列表再紧凑点儿"))
    assert not any("a dot is left" in slip(gone, said) for said in ("把图片里的晨间仪式点右键永久删除", "图片里的晨间仪式点中以后永久删除"))


def test_nobody_asks_for_a_script_that_fails(person, tmp_path):
    shutil.copytree(person / "home", tmp_path / "home")
    path = json.loads((person / "files.json").read_text(encoding="utf-8"))["texts"]["script"]["path"]
    ways = terminal.ways([asked_for("bash", "script", path)])
    assert Here.after(tmp_path / "home", ways)
    script = tmp_path / "home" / path
    script.write_text(f"{script.read_text(encoding='utf-8')}cp nothing.txt copies\necho done\n", encoding="utf-8")
    with pytest.raises(ValueError, match="nothing.txt"):
        Here.after(tmp_path / "home", ways)


def test_somebody_says_where_a_new_text_file_goes_unless_the_terminal_is_there(person):
    known = json.loads((person / "files.json").read_text(encoding="utf-8"))
    task = next(t for t in typed_tasks(person) if t["functions"] == ["grep"])
    place, value = task["changes"][0]["place"], task["changes"][0]["value"]
    request = f"in the terminal, put the lines with {value['word']} from {place['path']} into a new text file, {value['name']}"
    heard = {"sounds": "clear", "changes": [{"change": "grep", "path": place["path"], "ending": "", "to": "", "line": "", "number": 0} | value]}
    listen = lambda folder, *answers: make.listen(task | {"start": {"terminal": folder}}, known, request, Says(heard, *answers), None)
    assert listen(terminal.folder_of(place)) == listen("Music", {"said": "yes"}) == [] and "into which folder" in listen("Music", {"said": "no"})[0]


def test_something_that_no_command_does_is_not_understood(person):
    task, known = next(t for t in typed_tasks(person) if len(t["changes"]) == 1), json.loads((person / "files.json").read_text(encoding="utf-8"))
    heard = {"change": "other", "path": "", "ending": "", "name": "", "to": "", "line": "", "word": "", "number": 0}
    assert make.misread(known, task, {"sounds": "clear", "changes": [heard]}, None)


def test_texts_that_cannot_be_typed_or_looked_for_are_refused():
    good = TEXTS["en"]
    assert terminal.sound(good, "en")["names"] == good["names"]
    for bad in ({"log": good["log"] | {"problem": "door is"}}, {"script": good["script"] | {"lines": ["rm *", "echo done"]}}, {"script": good["script"] | {"lines": ["echo $HOME", "echo done"]}}, {"names": ["tidy", "seeds to order", "allotment"]}, {"list": good["list"] | {"more": ["Leeks"]}}):
        with pytest.raises(ValueError, match="."):
            terminal.sound(good | bad, "en")


def test_tasks_on_the_pages_of_the_browser_begin_in_many_ways(person, tmp_path):
    empty = shutil.copytree(person, tmp_path / person.name)
    (empty / "web.json").unlink()
    with pytest.raises(make.Bad):
        picker(empty).web_task(2)
    p = picker(person)
    lang = p.known["lang"]
    some = [t for w in (1, 2, 3) for _ in range(150) if (t := tried(lambda: p.web_task(w)))]
    assert {f for t in some for f in t["functions"]} == {*browsing.BY_ID} and {t["begins"] for t in some} == {"shown", "elsewhere", "far", "nothing", "behind", "deeper"}
    assert {len(t["changes"]) for t in some} == {1, 2, 3} and any(" except " in c["place"]["says"] for t in some for c in t["changes"])
    for t in some:
        before = browsing.facts(t["start"]["web"])
        assert t["goal"]["ways"] and all(way and all(before.get(k) != v for k, v in way.items()) for way in t["goal"]["ways"])
        assert make.notes(t).count("\n") == len(t["changes"]) - 1 and make.computer(p.known, t).startswith("The bookmarks") and make.screen(p.known, t["start"], t["changes"])
        said = [w for c in t["changes"] for w in browsing.typed(c, lang)]
        assert t["goal"].get("typed", []) == said
    times = [m for t in some for m, *_ in t["start"]["web"]["visits"]]
    assert not any(edge - 30 < m <= edge for m in times for edge in browsing.RANGES.values()), "it could slip out of the last hour while somebody works"


# What is written and kept.


def test_an_answer_with_pieces_of_its_form_is_refused():
    good = {"file": "warehouse report", "title": "Report", "parts": [{"heading": "One", "paragraphs": ["All is well."], "points": []}], "table": [["Shelf", "Owner"], ["A", "Tom"]]}
    assert contents.checked(json.loads(json.dumps(good)), random.Random(1))["file"] == "warehouse report"
    for bad in ({"parts": [{"heading": "One", "paragraphs": ["paragraphs2null: null, } ], { heading:"], "points": []}]}, {"title": "81 45 81 45 45 81 45"}, {"table": [["Shelf", "Sales Europe, 200 units, 150 units"], ["A", "Tom"]]}):
        with pytest.raises(contents.Bad):
            contents.checked(good | bad, random.Random(1))


def test_a_model_can_go_along_to_another_process():
    model = pickle.loads(pickle.dumps(Model("8116/qwen", 5, 7)))
    assert (model.name, model.port, model.priority) == ("qwen", 8116, 5)


def test_a_list_has_every_task_once_and_none_that_was_dropped(tmp_path, capsys):
    row = lambda id, begins="shown", **more: {"id": id, "contents": "en000", "changes": [{"function": id[:1]}], "begins": begins, "app": "scalc", "lang": "en", "steps": 2, "same_request": None} | more
    first, second, drop = tmp_path / "a.jsonl", tmp_path / "b.jsonl", tmp_path / "drop.txt"
    first.write_text("".join(json.dumps(r) + "\n" for r in (row("a1"), row("b1"), row("b1-again", "far", same_request="b1"), row("c1"))))
    second.write_text("".join(json.dumps(r) + "\n" for r in (row("a1"), row("a2"), row("c2", "far"), row("d1"))))
    drop.write_text("b1\tnear\nd1\n")
    keep.keep([first, second], tmp_path / "out.jsonl", [drop])
    assert [json.loads(line)["id"] for line in (tmp_path / "out.jsonl").read_text().splitlines()] == ["a1", "c1", "c2"]
    assert "3 tasks" in capsys.readouterr().out


PIECE = '<r><rPr>{look}<rFont val="{font}"/><family val="2"/></rPr><t xml:space="preserve">{words}</t></r>'


def test_a_text_is_in_one_piece_unless_a_part_of_it_looks_different(tmp_path, capsys):
    size, bold = '<sz val="10"/>', '<b val="true"/><sz val="10"/>'
    mixed = PIECE.format(look=size, font="Liberation Sans", words="7") + PIECE.format(look=size, font="Noto Sans CJK SC", words="月 &amp; 8")
    others = ["<t>Boxes</t>", PIECE.format(look=size, font="Arial", words="Open: ") + PIECE.format(look=bold, font="Arial", words="7"), "<r><t>CO</t></r>" + PIECE.format(look='<vertAlign val="subscript"/>', font="Arial", words="2")]
    data, count = whole_texts.workbook(spreadsheet(mixed, *others))
    assert count == 1 and data == whole_texts.workbook(data)[0] and whole_texts.workbook(plain := spreadsheet(*others)) == (plain, 0)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        assert z.namelist() == ["xl/worksheets/sheet1.xml", whole_texts.TEXTS] and {part.date_time for part in z.infolist()} == {(2026, 1, 1, 0, 0, 0)}
        assert z.read(whole_texts.TEXTS).decode() == f"""<sst><si><t xml:space="preserve">7月 &amp; 8</t></si>{''.join(f'<si>{text}</si>' for text in others)}</sst>"""
    path = tmp_path / "en000" / "home" / "beds.xlsx"
    path.parent.mkdir(parents=True)
    path.write_bytes(spreadsheet(mixed, *others))
    os.utime(path, (1700000000, 1700000000))
    whole_texts.write([tmp_path])
    assert path.read_bytes() == data and path.stat().st_mtime == 1700000000 and "1 spreadsheets, 1 of them changed: 1 texts" in capsys.readouterr().out


# On real desktops.


@pytest.fixture(scope="module", params=["en", "zh"])
def real(request, tmp_path_factory):
    with desk.Office() as office:
        yield made(tmp_path_factory.mktemp(request.param), request.param, office), office


@container
def test_libreoffice_accepts_what_is_right_and_refuses_what_only_looks_like_it(real, tmp_path, monkeypatch):
    """Every function once, on one of the two computers. `wrong` does the same in another place, with another value, and something else in the same place. Chinese has no capital letters.
    What needs a full column or something rare may find none in tables that people have worked with, and is then tried in the tables as they were made."""
    folder, office = real
    p = picker(folder, office=office)

    def usable(app, id):
        f = make.FUNCTIONS[app, id]
        some = [(path, x) for path, all_of in p.places.items() for x in all_of if functions.APPS[p.known["files"][path]["kind"]] == app and x["kind"] in f.places]
        for path, place in p.rng.sample(some, min(len(some), 25)):
            value = f.value(p.rng, p.known, p.known["files"][path], place) if f.value else None
            if f.value and value is None:
                continue
            change = [{"function": id, "place": place, "value": value}]
            try:
                if p.wrong(path, change, p.ways(path, change)):
                    return True
            except make.Bad:
                continue
        return False

    left = [k for n, k in enumerate(make.FUNCTIONS) if make.FUNCTIONS[k].places and (not re.search("Case|capital|small letters|first word|weekday name", k[1]) and n % 2 == 1) == (p.known["lang"] == "zh") and not usable(*k)]
    if left:
        monkeypatch.setattr(files, "lived_in", lambda table, *more: table)
        p = picker(made(tmp_path, p.known["lang"], office, second=shop(p.known["lang"])), office=office)
    assert len(left) < 16 and not [k for k in left if not usable(*k)]


@container
def test_what_a_request_leaves_open_is_right_in_every_way(real):
    folder, office = real
    known = json.loads((folder / "files.json").read_text())
    kinds = {"xlsx": (functions.calc_places, "numbers", "NumberFormatDecimal", "0.00"), "docx": (functions.writer_places, "bulleted list", "DefaultNumbering", "1)"), "pptx": (functions.impress_places, "slide body", "DefaultNumbering", "(")}
    for kind, (places, name, command, shown) in kinds.items():
        path, at = next((p, x["at"][0]) for p, f in known["files"].items() if f["kind"] == kind for x in places(f) if x["kind"] == name)
        found = [office.after(folder / "home" / path, steps) for steps in desk.otherwise([{"at": at, "command": command, "args": {}}])]
        assert len({json.dumps(x, sort_keys=True) for x in found}) == {"xlsx": 2}.get(kind, 3) and any(f'"{shown}"' in json.dumps(x) for x in found)


@container
def test_a_day_in_a_table_is_shown_as_a_day(real):
    folder, office = real
    known = json.loads((folder / "files.json").read_text())
    path, name = next((p, f"sheet {t['name']}.{files.letter(c)}{t['top'] + 1 + r}") for p, f in known["files"].items() for t in f.get("tabs", ()) for r, cells in enumerate(t["rows"]) for c, x in enumerate(cells) if re.fullmatch(r"\d{4}-\d\d-\d\d", str(x)))
    assert office.ask(open=office.put("days.xlsx", (folder / "home" / path).read_bytes()))[f"{name}.NumberFormat"] == "YYYY-MM-DD"


@container
def test_words_with_a_look_of_their_own_do_not_get_the_new_one_of_their_cell(real, tmp_path):
    """LibreOffice cuts a text with both Chinese and other letters into pieces with a font each when it writes a workbook."""
    folder, office = real
    office.ask(make={"sheets": [{"name": "A", "cells": {"A1": "阶段", "A2": "REM阶段占比 <5%", "A3": "REM"}}]}, to="/files/mixed.xlsx")
    path = tmp_path / "mixed.xlsx"
    path.write_bytes(office.get("mixed.xlsx"))
    before = office.after(path, [])
    assert [words for words, *_ in before["sheet A.A2.portions"]] == ["REM", "阶段占比 ", "<5%"]
    for name, args in (("Bold", {}), ("Italic", {}), ("UnderlineSingle", {}), ("Strikeout", {}), ("Color", {"Color": 0xFF0000})):
        now = office.after(path, [{"at": {"sheet": "A", "cells": "A1:A3"}, "command": name, "args": args}])
        assert compare.left_behind(before, now, [f"sheet A.A{n}" for n in (1, 2, 3)]) == ["sheet A.A2"], name


@container
def test_a_new_look_reaches_every_letter_of_a_cell(tmp_path):
    path, step, weights = tmp_path / "months.xlsx", {"at": {"sheet": "数量", "cells": "A2:A3"}, "command": "Bold", "args": {}}, []
    with desk.Office() as office:
        office.ask(make=files.made({"kind": "xlsx", "tabs": [files.tab("数量", ["月份", "箱数"], [["7月", 3], ["便携式WiFi", 2]])]}), to="/files/made.xlsx")
        saved = office.get("made.xlsx")
        for data in (saved, whole_texts.workbook(saved)[0]):
            path.write_bytes(data)
            found = office.after(path, [step])
            weights.append([found[f"sheet 数量.{cell}.CharWeight"] for cell in ("A2", "A3")])
    assert weights == [[100, 100], [150, 150]]


@container
def test_the_color_of_a_tab_counts_although_its_sheet_is_protected(real):
    folder, office = real
    path, tab = next((folder / "home" / p, f["tabs"][0]["name"]) for p, f in json.loads((folder / "files.json").read_text())["files"].items() if f["kind"] == "xlsx")
    at, name = {"sheet": tab}, f"sheet {tab}.TabColor"
    protect, color = make.FUNCTIONS["scalc", "Protect"].steps(at, None), [{"at": at, "set": {"TabColor": 0x2A6099}}]
    assert [office.after(path, steps)[name] for steps in ([], protect, color, color + protect)] == [-1, -1, "blue", "blue"]


@container
def test_what_is_typed_as_a_code_is_changed_unless_somebody_sees_to_it(real):
    folder, office = real
    path, codes, tab = next((folder / "home" / p, t["codes"], t["name"]) for p, f in json.loads((folder / "files.json").read_text())["files"].items() for t in f.get("tabs", ()) if "codes" in t)
    for cell, code in codes.items():
        at, name = {"sheet": tab, "cells": cell}, f"sheet {tab}.{cell}"
        kept, typed = (office.after(path, steps)[name] for steps in (make.FUNCTIONS["scalc", "type as it is"].steps(at, code), [{"at": at, "name": "typed", "args": {"words": code["value"]}}]))
        assert code["value"] in json.dumps(kept, ensure_ascii=False) and (kept == typed) == (code["kind"] == "place"), (code, kept, typed)


@container
def test_the_window_counts_only_what_somebody_can_see(real, tmp_path):
    folder, office = real
    w = SAID[json.loads((folder / "files.json").read_text())["lang"]]
    path, t = next((folder / "home" / p, f["tabs"][0]) for p, f in json.loads((folder / "files.json").read_text())["files"].items() if w["orders"] in p)
    row, prices = ({"sheet": t["name"]} | at for at in ({"rows": [4, 4]}, {"columns": [files.letter(t["headings"].index(w["price"]))] * 2}))
    run = lambda at, command, **args: [{"at": at, "command": command, "args": args}]
    changes = [run(row, "Bold"), run({"sheet": t["name"], "cells": "M9"}, "UnderlineSingle"), run(prices, "NumberFormatCurrency"), run(prices, "ColumnWidth", ColumnWidth=400)]
    other = tmp_path / path.name
    other.write_bytes(either.saved(office, path, changes[0]))
    with desk.Window() as window:
        bold, empty, money, narrow = window.seen(path, changes)
        assert min(bold, money) > make.SEEN and empty == narrow == 0
        assert window.apart(path, other, row) > make.SEEN and window.apart(path, path, row) == 0


def outside(desktop, *command):
    run = podman("exec", desktop.name, *command)
    assert run.wait() == 0


def row(app, start, **goal):
    return {"id": "en000-1", "contents": "en000", "app": app, "start": start, "goal": goal}


@pytest.fixture(scope="module")
def ada(tmp_path_factory):
    with desk.Office() as office:
        return made(tmp_path_factory.mktemp("ada"), "en", office)


def of_kind(ada, name):
    return next(p for p in json.loads((ada / "files.json").read_text())["files"] if name in p)


KEYS = {
    "supplier orders": ({"sheet": "Orders", "rows": [4, 4]}, {"sheet": "Orders", "cells": "A4:AMJ4"}, "Bold", ["ctrl", "b"], ["ctrl", "u"]),
    "warehouse report": ({"paragraphs": [2, 2]}, {"paragraphs": [2, 2], "select": True}, "CommonAlignHorizontalCenter", ["ctrl", "e"], ["ctrl", "i"]),
    "safety talk": ({"slide": 2, "shape": 0}, {"slide": 2, "shape": 0}, "UnderlineSingle", ["ctrl", "u"], ["ctrl", "b"]),
}


@container
@pytest.mark.parametrize("name", KEYS)
def test_a_change_in_libreoffice_is_done_when_it_is_the_only_one(ada, name):
    at, selected, command, right, more = KEYS[name]
    path = of_kind(ada, name)
    steps = make.FUNCTIONS[functions.APPS[path.rsplit(".", 1)[1]], command].steps(at, None)
    with Desktop(Ubuntu(for_training=True)) as d:
        task = desk.Started(d, row("office", {"open": [{"file": path, "at": selected}]}, file=path, ways=[steps]), ada.parent)
        assert not (first := task.look())["done"] and not first["changed"] and first["missing"]
    with Desktop(Ubuntu(for_training=True)) as d:
        task = desk.Started(d, row("office", {"open": [{"file": path, "at": selected}]}, file=path, ways=[steps]), ada.parent)
        for keys in (right, more, more):
            d.act({"type": "computer.hotkey", "keys": keys})
            desk.calm(d)
        assert (end := task.look())["done"], end
        assert task.past(), "nobody asked for what was there for a moment"
    with Desktop(Ubuntu(for_training=True)) as d:
        task = desk.Started(d, row("office", {"open": [{"file": path, "at": selected}]}, file=path, ways=[steps]), ada.parent)
        for keys in (right, more):
            d.act({"type": "computer.hotkey", "keys": keys})
            desk.calm(d)
        assert not (end := task.look())["done"], end


@container
@pytest.mark.parametrize(("cursor", "keys", "right"), [(3, ["home"], True), (3, ["home", "left", "return"], True), (2, ["home"], False)])
def test_a_picture_is_below_a_paragraph_when_it_belongs_to_the_next_one(ada, cursor, keys, right):
    path, value = of_kind(ada, "warehouse report"), {"path": "Pictures/Red Boat.png"}
    ways = [make.FUNCTIONS["swriter", "InsertGraphic"].steps({"paragraphs": [2, 2]}, v) for v in make.alike("InsertGraphic", value)]
    with Desktop(Ubuntu(for_training=True)) as d:
        task = desk.Started(d, row("office", {"open": [{"file": path, "at": {"paragraphs": [cursor, cursor]}}]}, file=path, ways=ways), ada.parent)
        for press in (*([k] for k in keys), ["alt", "i"], ["i"]):
            d.act({"type": "computer.hotkey", "keys": press})
            desk.calm(d)
        d.act({"type": "computer.text", "text": f"/home/user/{value['path']}"})
        desk.calm(d)
        d.act({"type": "computer.hotkey", "keys": ["return"]})
        time.sleep(1)
        desk.calm(d)
        assert (end := task.look())["done"] is right, end
        assert any(name.endswith(".picture") for name in end["changed"])


@container
def test_a_file_in_the_trash_is_done_and_one_more_change_is_not(ada):
    path = "Downloads/manual.pdf" if "Downloads/manual.pdf" in (names := json.loads((ada / "files.json").read_text())["files"]) else next(p for p in names if p.endswith(".pdf"))
    goal = home.thrown_away(json.loads((ada / "files.json").read_text()), path)
    with Desktop(Ubuntu(for_training=True)) as d:
        task = desk.Started(d, row("files", {"folder": str(Path(path).parent), "chosen": path}, ways=[goal]), ada.parent)
        assert not task.look()["done"]
        d.act({"type": "computer.hotkey", "keys": ["delete"]})
        desk.calm(d)
        assert (end := task.look())["done"], end
        outside(d, "touch", "/home/user/Documents/one too many.txt")
        time.sleep(2 * 0.3 + 0.5)
        assert task.look()["unasked"] == ["files Documents/one too many.txt"]
        outside(d, "rm", "/home/user/Documents/one too many.txt")
        time.sleep(2 * 0.3 + 0.5)
        assert task.look()["done"] and task.past() == ["files Documents/one too many.txt"]


@container
def test_a_file_that_is_renamed_and_moved_may_take_either_way(ada):
    known = json.loads((ada / "files.json").read_text())
    path = next(p for p in known["files"] if p.endswith(".pdf") and p.count("/") == 1)
    folder, name = Path(path).parent, Path(path).name
    away = next(f for f in ("Desktop", "Pictures", "Documents") if f != str(folder))
    renamed = {"function": "view.rename", "place": {"kind": "file", "path": path, "says": ""}, "value": "plan"}
    then = {"function": "view.cut", "place": home.next_place(renamed, home.BY_ID["view.cut"]), "value": away}
    goal = home.after_all(known, [renamed, then]) | {f"files {away}/{name}": None}
    for one, other in ((f"{folder}/plan.pdf", f"{away}/plan.pdf"), (f"{away}/{name}", f"{away}/plan.pdf")):
        with Desktop(Ubuntu(for_training=True)) as d:
            task = desk.Started(d, row("files", {"folder": str(folder)}, ways=[goal]), ada.parent)
            assert (first := task.look())["missing"] and not first["done"]
            outside(d, "mv", f"/home/user/{path}", f"/home/user/{one}")
            time.sleep(1)
            assert (half := task.look())["missing"] and not half["done"]
            outside(d, "mv", f"/home/user/{one}", f"/home/user/{other}")
            time.sleep(1)
            assert (end := task.look())["done"] and not task.past(), end


def test_both_tasks_of_a_pair_have_the_same_dock_with_what_they_need():
    called = {program: program for program in [*docks.USUAL, *(f"{n}.desktop" for n in range(20))]}
    one = {"id": "a", "pair": "a-near", "app": "several", "start": {"folder": "Documents"}, "changes": [{"app": "files"}, {"app": "swriter"}], "lines": [{"changes": [{"app": "settings"}]}]}
    [first, second, third] = [docks.with_dock(one | names, called, 1)["start"] for names in ({}, {"id": "a-near", "pair": "a"}, {"id": "b"})]
    assert first == second != third and first["folder"] == "Documents" and one["start"] == {"folder": "Documents"}
    assert {docks.PROGRAMS[app] for app in ("files", "swriter", "settings")} <= {*first["dock"]} <= {*called}
    assert docks.with_dock(program := {"id": "c", "program": "gedit", "start": "gedit-1"}, called, 1) == program | {"dock": "1/c/dock"}
    setting = {"app": "settings", "start": {}, "changes": [{"function": "Preferences of the file manager: Expandable Folders in List View"}]}
    assert all(docks.PROGRAMS["files"] in docks.with_dock(setting | {"id": str(n)}, called, 1)["start"]["dock"] for n in range(20))


@container
def test_a_dock_of_its_own_is_no_change_that_nobody_asked_for(ada):
    order = ["org.gnome.Terminal.desktop", "gnome-control-center.desktop", "libreoffice-calc.desktop", "org.gnome.Nautilus.desktop", "google-chrome.desktop", "libreoffice-writer.desktop"]
    with Desktop(Ubuntu(for_training=True)) as d:
        task = desk.Started(d, row("files", {"folder": "Documents", "dock": order}, ways=[{}]), ada.parent)
        assert [*dock.icons(d)][: len(order)] == order and not task.look()["unasked"]


@container
def test_a_task_across_two_programs_is_done_when_both_parts_are(ada):
    path, names = of_kind(ada, "warehouse report"), json.loads((ada / "files.json").read_text())
    pdf = next(p for p in names["files"] if p.endswith(".pdf"))
    steps = make.FUNCTIONS["swriter", "CommonAlignHorizontalCenter"].steps({"paragraphs": [2, 2]}, None)
    parts = [{"file": path, "ways": [steps]}, {"ways": [home.thrown_away(names, pdf)]}]
    with Desktop(Ubuntu(for_training=True)) as d:
        task = desk.Started(d, row("several", {"open": [{"file": path, "at": {"paragraphs": [2, 2], "select": True}}]}, parts=parts), ada.parent)
        d.act({"type": "computer.hotkey", "keys": ["ctrl", "e"]})
        desk.calm(d)
        assert not (half := task.look())["done"] and not half["unasked"] and all(pdf in name for name in half["missing"])
        outside(d, "gio", "trash", f"/home/user/{pdf}")
        assert (end := task.look())["done"], end


@container
def test_what_only_the_window_knows_counts_while_another_window_is_in_front(ada):
    sheet, words = of_kind(ada, "supplier orders"), of_kind(ada, "warehouse report")
    start = {"open": [{"file": words, "at": {"paragraphs": [2, 2], "select": True}}, {"file": sheet, "at": {}}]}
    steps = [make.FUNCTIONS["scalc", "ToggleSheetGrid"].steps({"sheet": "Orders"}, None), make.FUNCTIONS["swriter", "CommonAlignHorizontalCenter"].steps({"paragraphs": [2, 2]}, None)]
    with Desktop(Ubuntu(for_training=True)) as d:
        task = desk.Started(d, row("several", start, parts=[{"file": sheet, "ways": [steps[0]]}, {"file": words, "ways": [steps[1]]}]), ada.parent)
        for at in ([177, 77], [233, 279]):
            d.act({"type": "computer.click", "at": at, "button": "left", "count": 1})
            desk.calm(d)
        desk.inside(d, "launch", command=["soffice", f"/home/user/{words}"])
        time.sleep(2)
        d.act({"type": "computer.hotkey", "keys": ["ctrl", "e"]})
        desk.calm(d)
        assert (end := task.look())["done"], end


@container
def test_a_setting_of_the_computer_is_done_when_no_other_one_has_changed(ada):
    dark = switches.BY_ID["settings", "Appearance: Style"]
    with Desktop(Ubuntu(for_training=True)) as d:
        task = desk.Started(d, row("settings", {"panel": dark.at, "settings": switches.LIGHT}, ways=[switches.goal([(dark, "Dark")])]), ada.parent)
        assert not (first := task.look())["done"] and not first["changed"]
        for key, value in dark.options["Dark"].items():
            outside(d, "gsettings", "set", *key.split(" "), value)
        time.sleep(1)
        assert (end := task.look())["done"], end
        outside(d, "gsettings", "set", "org.gnome.desktop.interface", "clock-show-seconds", "true")
        assert task.look()["unasked"] == ["setting org.gnome.desktop.interface clock-show-seconds"]


@container
def test_a_setting_of_the_browser_counts_once_the_browser_has_written_it_down(ada):
    home_button = switches.BY_ID["browser", "Appearance: Show home button"]
    start = {"browser": home_button.at, "preferences": home_button.options["off"]}
    for clicks, done in ((0, False), (1, True), (2, False)):
        with Desktop(Ubuntu(for_training=True)) as d:
            task = desk.Started(d, row("browser", start, ways=[switches.goal([(home_button, "on")])]), ada.parent)
            for _ in range(clicks):
                d.act({"type": "computer.click", "at": [835, 467], "button": "left", "count": 1})
                desk.calm(d)
            assert (end := task.look())["done"] is done and not end["unasked"], (clicks, end)


CLICK = lambda x, y, button="left": {"type": "computer.click", "at": [x, y], "button": button, "count": 1}
TYPE = lambda text: {"type": "computer.text", "text": text}
PRESS = lambda *keys: {"type": "computer.hotkey", "keys": [*keys]}
FERRY = {"function": "Bookmarks: Add new bookmark", "place": {"kind": "folder", "path": "Other bookmarks/Garden", "says": ""}, "value": {"name": "Ferry times", "address": "islandferry.com"}}
ADD = [CLICK(660, 920, "right"), CLICK(720, 940), TYPE("ferry times"), PRESS("tab")]
PAGES = {
    "a new bookmark": (FERRY, "chrome://bookmarks/?id=7", [*ADD, TYPE("islandferry.com"), PRESS("return")], [*ADD, TYPE("islandferry.org"), PRESS("return")]),
    "all downloads": (asked("Downloads: Clear all", "downloads"), "chrome://downloads/", [CLICK(921, 162)], [CLICK(847, 283)]),
    "the last hour": (asked("History: Delete browsing data", "history", value="last hour"), "chrome://settings/clearBrowserData", [CLICK(688, 824)], [CLICK(614, 382), CLICK(688, 824)]),
}


@container
@pytest.mark.parametrize("name", PAGES)
def test_what_is_done_on_the_pages_of_the_browser_is_found_in_its_files(ada, name):
    change, page, right, wrong = PAGES[name]
    typed = browsing.typed(change, "en")
    for actions, done in (([], False), (right, True), (wrong, False)):
        with Desktop(Ubuntu(for_training=True)) as d:
            task = desk.Started(d, row("browsing", {"browser": page, "web": WEB}, ways=browsing.goals(WEB, [change]), **({"typed": typed} if typed else {})), ada.parent)
            for action in actions:
                d.act(action)
                desk.calm(d)
            assert (end := task.look())["done"] is done and bool(end["changed"]) is bool(actions), (name, end)


@container
@pytest.mark.parametrize(("path", "keys"), [("manual.pdf", ["delete"]), ("plan.pdf", None)])
def test_what_is_taken_back_in_the_file_manager_leaves_nothing_behind(ada, path, keys):
    here = next(p for p in json.loads((ada / "files.json").read_text())["files"] if p.endswith("manual.pdf"))
    with Desktop(Ubuntu(for_training=True)) as d:
        task = desk.Started(d, row("files", {"folder": str(Path(here).parent), "chosen": here}, ways=[{}]), ada.parent)
        assert task.look()["done"]
        for press in ([keys] if keys else [["f2"]]):
            d.act({"type": "computer.hotkey", "keys": press})
            desk.calm(d)
        if not keys:
            d.act({"type": "computer.text", "text": "plan"})
            d.act({"type": "computer.hotkey", "keys": ["return"]})
        time.sleep(1)
        assert not task.look()["done"]
        d.act({"type": "computer.hotkey", "keys": ["ctrl", "z"]})
        time.sleep(1)
        assert (end := task.look())["done"], end


BY_KEYS = {"Bold": ["ctrl", "b"], "Italic": ["ctrl", "i"], "UnderlineSingle": ["ctrl", "u"], "CommonAlignRight": ["ctrl", "r"], "CommonAlignHorizontalCenter": ["ctrl", "e"]}


def brought_about(d, way):
    """Makes the files or the settings what a goal says."""
    files_of = lambda there: [f"/home/user/{k.removeprefix('files ')}" for k, v in way.items() if k.startswith("files ") and (v is not None) == there]
    if files_of(False):
        outside(d, *(["mv", *files_of(False), *files_of(True)] if files_of(True) else ["gio", "trash", *files_of(False)]))
    else:
        for name, value in way.items():
            outside(d, "gsettings", "set", *name.removeprefix("setting ").split(" "), value)
    time.sleep(1)


@container
@pytest.mark.parametrize("kind", ["limit", "which switch", "which file"])
def test_what_is_right_in_one_half_is_known_in_the_other_half(ada, kind, tmp_path):
    fits = lambda case: case.app == "settings" or all(c["function"] in (*BY_KEYS, "view.move-to-trash", "view.cut") for half in case.halves for c in half.changes)
    with desk.Office() as office, desk.Window() as window:
        _, tasks, _ = pair(picker(ada, office=office, window=window), kind, tmp_path, fits)
    for here, other in zip(tasks, reversed(tasks)):
        for goal, changes, done in ((here["goal"], here["changes"], True), (here.get("instead"), other["changes"], False)):
            with Desktop(Ubuntu(for_training=True)) as d:
                task = desk.Started(d, here, tmp_path)
                if here["app"] in ("files", "settings"):
                    if goal:
                        brought_about(d, goal["ways"][0])
                for change in changes if here["app"] not in ("files", "settings") else ():
                    desk.inside(d, "office", file=here["start"]["open"][-1]["file"], at=make.selection(change["place"]["at"][0]))
                    d.act({"type": "computer.hotkey", "keys": BY_KEYS[change["function"]]})
                    desk.calm(d)
                end = task.look()
                assert (end["done"], end.get("instead", False)) == (done, not done and "instead" in here), (here["look"], end)


TRIED_IN_THE_TERMINAL = "mv several", "ls", "nano", "rm folder", "chmod", "bash"


@pytest.fixture(scope="module")
def for_the_terminal(ada):
    with desk.Office() as office, desk.Shell() as shell, pytest.MonkeyPatch.context() as only:
        only.setattr(terminal, "ACTIONS", [terminal.BY_ID[f] for f in TRIED_IN_THE_TERMINAL])
        some = make.pick(make.Picker(ada, office, random.Random(1), KEPT_OUT, shell=shell), 60, 1, ("terminal",))[0]
    return [t for t in some if t["begins"] in ("shown", "elsewhere", "nothing")]


@container
@pytest.mark.parametrize("function", TRIED_IN_THE_TERMINAL)
def test_what_is_typed_in_the_terminal_is_found_among_the_files(ada, for_the_terminal, function):
    task = next(t for t in for_the_terminal if function in t["functions"])
    for all_of_it in (True, False):
        with Desktop(Ubuntu(for_training=True)) as d:
            begun = desk.Started(d, task, ada.parent)
            if "terminal" not in task["start"]:
                d.act({"type": "computer.hotkey", "keys": ["ctrl", "alt", "t"]})
                desk.calm(d)
            only_looks = [c for c in task["commands"] if re.match("(cd|ls|cat) ?[^>]*$", c.get("type", ""))]
            for one in task["commands"] if all_of_it else only_looks:
                d.act({"type": "computer.hotkey", "keys": one["keys"]} if "keys" in one else {"type": "computer.text", "text": one["type"]})
                if "type" in one:
                    d.act({"type": "computer.hotkey", "keys": ["enter"]})
                desk.calm(d)
            assert (end := begun.look())["done"] is all_of_it, (task, end)


def test_our_own_kinds_name_functions_that_training_tasks_have():
    there = {f"{app} {id}" for (app, id), f in make.FUNCTIONS.items() if f.places} | {f"files {a.id}" for a in home.ACTIONS} | {f"settings {s.id}" for s in switches.SWITCHES}
    small = json.loads((Path(pool.__file__).parent.parent / "process_scoring/small_goals.json").read_text(encoding="utf-8"))
    marked = pool.split()["in_real_programs"]
    assert set(marked.values()) <= there and marked.keys() <= pool.families().keys() | small.keys()
    assert pool.in_real_programs("drive_move.deck") == "files view.cut" and not pool.in_real_programs("mail_open")
