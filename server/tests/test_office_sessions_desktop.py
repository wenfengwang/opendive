"""What only LibreOffice itself can show: whole tasks on a real desktop."""

import json
import random
import shutil
import wave
from pathlib import Path

import numpy as np
import pytest
from desktops.desktop import Desktop, Ubuntu
from desktops.voice import Clip
from office_sessions.convert import convert
from office_sessions.eyes import Eyes
from office_sessions.person import WAYS, Person, hurry, letter
from office_sessions.quick import do
from office_sessions.record import read_catalog, record
from office_sessions.shown import Shown
from PIL import Image
from sd_server.native import session_file
from sd_server.native.format import Click, Codec, Settings, Status, TypeText
from test_native_format import ByteTokenizer
from test_ubuntu_tasks import ada, of_kind  # noqa: F401
from ubuntu_tasks.desk import Started, calm

pytestmark = pytest.mark.container
APPS = {"supplier orders": "scalc", "warehouse report": "swriter", "safety talk": "simpress"}
ORDERS, TALK = {"sheet": "Orders", "cells": "A1", "row": 0}, {"slide": 0}


def step(at, name, **args):
    return {"at": at, "args": args, "command" if name[0].isupper() else "name": name}


def task(home, name, begin, *steps):
    file = of_kind(home, name)
    changes = [{"function": one.get("command") or one["name"], "place": {"kind": "", "at": [one["at"]], "says": "", "holds": ""}} for one in steps]
    return {
        "id": "en000-1", "contents": "en000", "lang": "en", "app": APPS[name], "request": "Do it now", "begins": "shown", "functions": [c["function"] for c in changes], "changes": changes,
        "start": {"open": [{"file": file, "at": begin}]}, "goal": {"file": file, "ways": [[*steps]]}, "sources": {"contents": "a program", "license": "Apache-2.0"},
    }


@pytest.fixture(scope="module")
def known():
    return read_catalog()


@pytest.mark.parametrize("way, name, begin, steps", [
    ("menu", "supplier orders", ORDERS, [step({"sheet": "Orders", "cells": "H5"}, "value", value="0042"), step({"sheet": "Orders", "cells": "H6"}, "value", value="2026-03-01")]),
    ("menu", "supplier orders", ORDERS, [step({"sheet": "Orders", "rows": [40, 40]}, "BackgroundColor", BackgroundColor=0xFFFF00), step({"sheet": "Contacts"}, "rename sheet", to="People")]),
    ("popup", "supplier orders", ORDERS, [step({"sheet": "Contacts", "columns": ["B", "C"]}, "Bold"), step({"sheet": "Orders", "cells": "A4:B9"}, "Color", Color=0x2A6099)]),
    ("tool", "supplier orders", ORDERS, [step({"sheet": "Orders", "cells": "H2:H50"}, "formula", formula="=B2*2")]),
    ("menu", "warehouse report", {"paragraphs": [0, 0]}, [step({"paragraphs": [30, 30]}, "UnderlineSingle"), step({"paragraphs": [2, 2]}, "Color", Color=0xFF0000)]),
    ("tool", "warehouse report", {"paragraphs": [30, 30]}, [step({"paragraphs": [4, 5]}, "CommonAlignHorizontalCenter"), step({"paragraphs": [4, 4]}, "Bold")]),
    ("menu", "warehouse report", {"paragraphs": [0, 0]}, [step({"paragraphs": [2, 2]}, "picture", path="Pictures/Red Boat.png", below=True)]),
    ("menu", "warehouse report", {"paragraphs": [30, 30]}, [step({"paragraphs": [10, 10], "words": "heavy boxes"}, "Strikeout"), step({"paragraphs": [3, 3], "cursor": "start"}, "InsertPagebreak")]),
    ("menu", "warehouse report", {"paragraphs": [0, 0]}, [step({"paragraphs": [2, 2], "words": "ladder"}, "Shadowed"), step({"paragraphs": [4, 5]}, "Strikeout"), step({"paragraphs": [9, 9]}, "UnderlineSingle")]),
    ("menu", "safety talk", TALK, [step({"slide": 6, "shape": 0}, "Strikeout"), step({"slide": 2}, "delete slide")]),
])
def test_it_does_what_is_asked_for_in_every_program(ada, known, way, name, begin, steps):  # noqa: F811
    out = do(task(ada, name, begin, *steps), ada.parent, known, ways={kind: 1.0 if kind == way else 0.01 for kind in WAYS})
    assert out["done"] and not out["problem"] and not out["missed"], out


@pytest.mark.parametrize("behind", [False, True])
def test_a_task_in_the_terminal_is_typed_line_by_line(ada, known, behind):  # noqa: F811
    lines, keys = ["cd Documents", 'mkdir "Old Lists"', "nano plan.txt", "Buy rope"], [["ctrl", "o"], ["enter"], ["ctrl", "x"]]
    row = {
        "id": "en000-2", "contents": "en000", "lang": "en", "app": "terminal", "request": "Do it now", "begins": "behind" if behind else "nothing", "functions": ["mkdir", "nano"],
        "changes": [{"function": "mkdir", "place": {"kind": "folder", "path": "Documents"}, "value": {"name": "Old Lists"}}, {"function": "nano", "place": {"kind": "folder", "path": "Documents"}, "value": {"name": "plan.txt", "line": "Buy rope"}}],
        "start": {"terminal": "", "open": [{"file": of_kind(ada, "supplier orders"), "at": ORDERS}]} if behind else {}, "goal": {"ways": [{"files Documents/Old Lists": "folder", "files Documents/plan.txt": {"is": {"text": ["Buy rope"]}}}]},
        "commands": [*({"type": line} for line in lines), *({"keys": some} for some in keys), {"type": "cat plan.txt"}],
    }
    out = do(row, ada.parent, known)
    assert out["done"] and not out["problem"] and not out["missed"], out


@pytest.mark.parametrize("name, begin, command, path, effect, goal", [
    ("warehouse report", {"paragraphs": [0, 0]}, ".uno:GridVisible", ["View", "Grid and Helplines", "Display Grid"], "view", {"switch": {".uno:GridVisible": True}}),
    ("supplier orders", {"sheet": "Orders", "cells": "B7", "row": 6}, ".uno:SelectRow", ["Edit", "Select", "Select Row"], "view", {"chosen": {"cells": ["A7:AMJ7"]}}),
    ("supplier orders", ORDERS, ".uno:FormatCellDialog", ["Format", "Cells..."], "dialog", {"window": "Format Cells"}),
])
def test_a_task_that_changes_no_file_is_done_when_libreoffice_shows_what_was_asked_for(ada, known, name, begin, command, path, effect, goal):  # noqa: F811
    row, done = task(ada, name, begin) | {"goal": {"ways": [{}]} | goal}, []
    wish = row | {"goal": {"file": of_kind(ada, name)}, "command": command, "path": path, "effect": effect, "place": None}
    for acts in (False, True):
        with Desktop(Ubuntu(for_training=True)) as desktop:
            started = Shown(desktop, row, ada.parent)
            if acts:
                with Eyes(desktop) as eyes:
                    person = Person(eyes, known, random.Random(1))
                    hurry(desktop, person, person.find(wish))
            done.append(started.look())
    assert [found["done"] for found in done] == [False, True], done


@pytest.mark.parametrize("at, beside, way", [([1500, 300], False, "open the file on the desktop"), ([1500, 300], True, "open the file on the desktop"), ([400, 500], False, "open the file")])
def test_a_file_is_opened_on_the_desktop_unless_a_window_covers_its_icon(ada, known, tmp_path, at, beside, way):  # noqa: F811
    shutil.copytree(ada, tmp_path / "en000")
    old = of_kind(ada, "supplier orders")
    file = f"Desktop/{Path(old).name}"
    (tmp_path / "en000/home/Desktop").mkdir(exist_ok=True)
    (tmp_path / "en000/home" / old).rename(tmp_path / "en000/home" / file)
    row = task(ada, "supplier orders", ORDERS, step({"sheet": "Orders", "cells": "H5"}, "value", value="0042"))
    start = {"open": [{"file": of_kind(ada, "warehouse report"), "at": {"paragraphs": [0, 0]}}]} if beside else {"folder": ""}
    row, done = row | {"goal": row["goal"] | {"file": file}, "start": start}, []
    with Desktop(Ubuntu(for_training=True)) as desktop:
        started = Started(desktop, row, tmp_path)
        with Eyes(desktop) as eyes:
            eyes.ask("arrange", icons={Path(file).name: at})
            if beside:
                name = eyes.ask("icons")[Path(file).name]["name"]
                # The window manager chooses the first place of a window that has been maximised, whatever the program asks for.
                for _ in range(2):
                    eyes.ask("dress", box=[name[0] - 1002, 200, 1000, 700])
                    calm(desktop)
                assert 0 <= name[0] - eyes.look()["frame"][2] < 5
            person = Person(eyes, known, random.Random(1))
            hurry(desktop, person, person.task(row), seen=lambda move, *_: done.append(move.what))
        assert started.look()["done"] and way in done, done


def test_a_row_or_a_column_can_be_seen_if_nothing_of_it_is_cut_off(ada):  # noqa: F811
    with Desktop(Ubuntu(for_training=True)) as desktop:
        Started(desktop, task(ada, "supplier orders", ORDERS, step({"sheet": "Orders", "cells": "A1"}, "Bold")), ada.parent)
        with Eyes(desktop) as eyes:
            (_, _, right, bottom), edge = eyes.place()["seen"], eyes.place()["grid"]
            last = eyes.place(cells=[name := f"{letter(right - 1)}{bottom}"])["cells"][name]
            assert eyes.look()["chosen"]["seen"][2:] == [right, bottom] and 0 <= edge[3] - last[3] < last[3] - last[1] and last[2] <= edge[2]


def test_a_search_leaves_nothing_selected_where_it_began(ada):  # noqa: F811
    file = json.loads((ada / "files.json").read_text())["files"][of_kind(ada, "supplier orders")]
    tab = next(t for t in file["tabs"] if t["name"] == "Orders")
    with Desktop(Ubuntu(for_training=True)) as desktop:
        Started(desktop, task(ada, "supplier orders", ORDERS | {"cells": "C30", "row": 20}, step({"sheet": "Orders", "cells": "A1"}, "Bold")), ada.parent)
        with Eyes(desktop) as eyes:
            assert eyes.look()["chosen"]["cells"] == ["C30:C30"]
            for command in ({"type": "computer.hotkey", "keys": ["ctrl", "f"]}, {"type": "computer.text", "text": tab["rows"][6][0]}, {"type": "computer.hotkey", "keys": ["enter"]}):
                desktop.act(command)
                calm(desktop)
            assert eyes.look()["chosen"]["cells"] == ["A{0}:A{0}".format(tab["top"] + 7)]


def test_a_click_into_the_box_beside_the_formula_selects_all_of_it(ada):  # noqa: F811
    with Desktop(Ubuntu(for_training=True)) as desktop:
        Started(desktop, task(ada, "supplier orders", ORDERS | {"cells": "C30", "row": 20}, step({"sheet": "Orders", "cells": "A1"}, "Bold")), ada.parent)
        with Eyes(desktop) as eyes:
            field = lambda: next(tool for tool in eyes.look()["tools"] if tool.get("text") == "C30")
            assert not field()["focused"] and not field()["all"]
            left, top, right, bottom = field()["box"]
            desktop.act({"type": "computer.click", "at": [(left + right) // 2, (top + bottom) // 2], "button": "left", "count": 1})
            calm(desktop)
            assert field()["focused"] and field()["all"] and eyes.marked(field()["box"])


def test_a_recording_becomes_a_session_that_the_training_can_read(ada, known, tmp_path):  # noqa: F811
    codec = Codec(ByteTokenizer(), Settings(max_output=400, max_speech=100))
    sound, words = np.zeros(13 * 16000, np.int16), [{"t": 0.1, "end": 0.3, "text": "Do"}, {"t": 12.1, "end": 12.3, "text": "it"}, {"t": 12.4, "end": 12.6, "text": "now"}]
    voice, out = tmp_path / "voice", tmp_path / "sessions"
    for folder in (voice / "clips", out / "audio", out / "screens"):
        folder.mkdir(parents=True)
    source = {"name": "a voice", "version": "1", "license": "CC0-1.0"}
    (voice / "clips.jsonl").write_text(json.dumps({"id": "en000-1", "words": words, "sources": [source]}) + "\n")
    with wave.open(str(voice / "clips/en000-1.wav"), "wb") as file:
        file.setparams((1, 2, 16000, 0, "NONE", ""))
        file.writeframes(sound.tobytes())
    row = task(ada, "supplier orders", ORDERS, step({"sheet": "Orders", "cells": "B4"}, "value", value=17), step({"sheet": "Orders", "rows": [4, 4]}, "Bold")) | {"first": [{"words": 1, "asks": [], "steps": 1}]}
    row["start"] |= {"dock": ["org.gnome.Terminal.desktop", "libreoffice-calc.desktop", "gnome-control-center.desktop", "org.gnome.Nautilus.desktop"]}
    result = record(row, ada.parent, tmp_path / "run", [Clip(sound.astype("float32"), tuple(words))], codec, known, 1)
    assert result["right"] and result["ended"] == "finish" and not result["missed"] and not result["problem"] and not result["log"]
    session = convert("office-1", tmp_path / "run", row, [(voice, "en000-1")], out, codec)
    assert result["dock"] == session.info["dock"] == row["start"]["dock"]
    acts, (_, *late) = [unit.reply.action for unit in session.units if unit.reply.action], session.info["words"]
    early = [unit.reply.action for unit in session.units[: int(late[0]["t"])] if unit.reply.action]
    assert TypeText("17") in early and Status("finish") not in early and len(early) < len(acts) - 1
    assert isinstance(acts[0], Click) and acts[-1] == Status("finish") and Image.open(out / session.units[0].screen).size == (1920, 1080)
    session_file.write(out / "all.jsonl", [session])
    assert not session_file.check([out / "all.jsonl"], codec)
