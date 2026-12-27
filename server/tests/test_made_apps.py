import json
import random
import sys
import threading
import wave
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image
from sd_server.native.format import Click, Hover, Scroll, Status, TypeText
from sd_server.native.session_file import read, read_audio

sys.path.insert(0, str(Path(__file__).parents[1] / "tools"))

from desktops.desktop import CutOff  # noqa: E402
from made_apps import contained as containers  # noqa: E402
from made_apps import sessions  # noqa: E402
from made_apps.agree import changes  # noqa: E402
from made_apps.design import AXES, design, question  # noqa: E402
from made_apps.exam import draw, pairs  # noqa: E402
from made_apps.model import Gate  # noqa: E402
from made_apps.page import Unusable, improved, mark, mended, page, parts, renamed, still  # noqa: E402
from made_apps.say import Saying, strange  # noqa: E402
from made_apps.steps import last, leave, work  # noqa: E402
from made_apps.trying import Trying, rare, without  # noqa: E402

PURPOSES = [f"purpose {i}" for i in range(50)]


def test_every_tenth_design_is_for_the_exam_and_a_design_never_changes():
    rows = [design(number, PURPOSES, 7) for number in range(1, 41)]
    assert [row["id"] for row in rows if row["use"] == "exam"] == ["a0010", "a0020", "a0030", "a0040"]
    assert rows == [design(number, PURPOSES, 7) for number in range(1, 41)]
    assert len({row["purpose"] for row in rows}) == 40
    assert all(3 <= len(row["ways"]) <= 5 for row in rows)


def test_what_opens_a_dialog_is_a_change():
    assert '- CHANGED dialog: before null, NOW {"mode": "new"}' in changes({"data": {}, "ui": {"dialog": None}}, {"data": {}, "seen": {"dialog.mode": "new"}})


def test_a_question_has_no_open_places():
    for number in range(1, 60):
        text = question(design(number, PURPOSES, 7), ["plus", "trash"], 400)
        assert "{{" not in text
        assert "plus, trash" in text


def test_looks_name_places_and_icons_that_exist():
    for look in AXES["looks"].values():
        assert set(look["places"]) <= AXES["places"].keys()
        assert look["icons"] and look["share"] > 0


CODE = "const icon = 1;\nconst state = {};\nfunction view(s) { return ''; }\nconst act = {};"


def test_parts_of_an_answer():
    css, js = parts(f"Here:\n```css\n.a {{ color: red; }}\n```\n```js\n{CODE}\n```\n")
    assert css == ".a { color: red; }"
    assert js == CODE
    assert "const own_icon = 1;" in page(css, js, design(1, PURPOSES, 7), {})
    with pytest.raises(Unusable):
        parts("```css\n```\n```js\nconst state = {};\n```")


def test_an_outline_is_not_taken_for_the_application():
    outline = "const state = { ... };\nfunction view(s) { ... }\nconst act = { ... };"
    assert parts(f"```js\n{outline}\n```\n```css\n```\n```js\n{CODE}\n```")[1] == CODE
    first, last = CODE.split("function")
    assert parts(f"```js\n{first}\n```\n```css\n```\n```js\nfunction{last}\n```")[1].split() == CODE.split()


def test_menus_and_dialogs_are_marked_by_their_class():
    js = '<div class="menu wide">${items}</div><div class="menubar">x</div><div class="menu ${old}" data-popup>'
    assert mark(js, [["menu wide", "popup"]]) == '<div class="menu wide" data-popup>${items}</div><div class="menubar">x</div><div class="menu ${old}" data-popup>'


FIND = "<<<<<<< FIND\n{}\n=======\n{}\n>>>>>>> END\n"


def test_controls_that_do_not_work_are_greyed_out():
    once = still("const state = {};", ["click undo"])
    assert once == 'const OFF = ["click undo"]; // greyed out\nconst state = {};'
    assert still(once, ["click print", "click undo"]) == 'const OFF = ["click print", "click undo"]; // greyed out\nconst state = {};'


def test_only_little_is_put_right_by_the_program():
    found = {"unmarked": [["menu", "popup"]], "better": [".name { overflow-x: auto; }"], "faulty": ["click undo"]}
    both, marked = improved("", '<div class="menu">', found)
    assert both == ("\n.name { overflow-x: auto; }", 'const OFF = ["click undo"]; // greyed out\n<div class="menu" data-popup>') and marked == ("", both[1])
    many = found | {"unmarked": [], "better": [], "faulty": [f"click {n}" for n in range(9)]}
    assert improved("", "<div>", many) == []


def test_a_rule_for_a_frame_that_is_a_class_is_renamed():
    css = '[data-frame="row"] { display: flex; }\n[data-frame="dialog"] { width: 300px; }\n[data-frame] { margin: 0; }'
    js = '<div class="row ${chosen}"></div><div class="dialog" data-frame="dialog"></div><div class="data-frame"></div>'
    assert renamed(css, js) == '.row { display: flex; }\n[data-frame="dialog"] { width: 300px; }\n[data-frame] { margin: 0; }'
    assert renamed(css, '<div class="data-frame"><div class="row"></div></div>').endswith(".data-frame { margin: 0; }")
    assert renamed(css, "<div data-frame></div>") == css


def test_the_most_urgent_question_goes_first():
    gate, order, waiting = Gate(1), [], []

    def ask(number):
        with gate.turn(number):
            order.append(number)

    with gate.turn(0):
        for number in (3, 1, 2, 1):
            waiting.append(threading.Thread(target=ask, args=(number,)))
            waiting[-1].start()
        while len(gate.line) < 4:
            pass
        assert not order
    for each in waiting:
        each.join()
    assert order == [1, 1, 2, 3]


def test_changes_are_found_by_their_lines_and_only_if_they_are_unique():
    css, js = "a {\n  b: 1;\n}\n", "f(1);\nf(2);\nf(1);\n"
    answer = FIND.format("a {\nb: 1;", "a {\n  b: 2;") + FIND.format("f(1);", "g();") + FIND.format("f(2);", "h();")
    assert mended(css, js, answer, lambda code: True) == ("a {\n  b: 2;\n}\n", "f(1);\nh();\nf(1);\n", 2, 1)


def test_a_change_that_breaks_the_code_is_left_out():
    answer = FIND.format("two", "BAD") + FIND.format("three", "3")
    assert mended("", "one\ntwo\nthree", answer, lambda code: "BAD" not in code) == ("", "one\ntwo\n3", 1, 1)


def test_work_goes_from_step_to_step_and_leaves_alone_what_fails(tmp_path, capsys):
    for name in ("one", "two"):
        leave(tmp_path / name, "design", {"next": "first", "count": 0})

    def first(folder, row):
        if folder.name == "two":
            raise ValueError("no")
        return {"count": row["count"] + 1, "next": "second"}

    work(tmp_path, {"first": (first, 2), "second": (lambda folder, row: {"count": row["count"] + 1, "next": "ready"}, 2)}, until_done=True, pause=0.01)
    assert last(tmp_path / "one")["count"] == 2
    assert [path.name for path in sorted((tmp_path / "one" / "steps").iterdir())] == ["00-design.json", "01-first.json", "02-second.json"]
    assert last(tmp_path / "two")["next"] == "first"
    assert "two failed" in capsys.readouterr().out


TASK = {
    "id": "a0001-001", "goals": [["mark", {"id": "b1"}]], "asked": ['"Milk" is done.'], "look": False, "inputs": 5, "before": ["w"], "after": ["z"], "shots": ["a", "a", "b", "b", "c", "c", "d"],
    "log": [
        {"kind": "move", "grid": [500, 500]}, {"kind": "scroll", "axis": "y", "ticks": -3, "grid": [500, 500]}, {"kind": "click", "grid": [700, 800], "box": [690, 790, 710, 810], "slip": "idle"},
        {"kind": "click", "grid": [10, 20], "box": [0, 10, 20, 30], "busy": ["x", "y"]}, {"kind": "click", "grid": [30, 40], "slip": "astray"}, {"kind": "type", "text": "Milk"},
    ],
}


FAKE = """
import json, pathlib, sys, time
place, starts = map(pathlib.Path, sys.argv[1:])
starts.write_text(starts.read_text() + "x")
print(json.dumps("ready"), flush=True)
for line in sys.stdin:
    program, seconds, args = json.loads(line)
    if program == "gone.py":
        sys.exit(137)
    if program == "hangs.py":
        time.sleep(60)
    (place / "out" / "frames").mkdir()
    (place / "out" / "frames" / args[0]).write_text(",".join(sorted(path.name for path in (place / "work").iterdir())))
    (place / "out" / "link").symlink_to("/etc/hostname")
    print(json.dumps([3, "bad"] if program == "bad.py" else [0, ""]), flush=True)
"""


@pytest.fixture
def rooms(tmp_path, monkeypatch):
    starts = tmp_path / "starts"
    starts.write_text("")
    monkeypatch.setattr(containers, "command", lambda place: [sys.executable, "-c", FAKE, str(place), str(starts)])
    monkeypatch.setattr(containers, "one_by_one", lambda: None)
    yield tmp_path, starts
    containers.close_all()
    assert not [*tmp_path.glob(".room-*")]


def test_a_container_goes_from_one_application_to_the_next_and_shows_it_only_its_own_files(rooms):
    root, starts = rooms
    for name in ("one", "two"):
        (root / name / "out").mkdir(parents=True)
        (root / name / f"{name}.html").write_text("")
        assert containers.contained("look.py", root / name, root / name / "out", "1.png") == ""
        assert (root / name / "out" / "frames" / "1.png").read_text() == f"{name}.html"
        assert not (root / name / "out" / "link").is_symlink()
    assert containers.contained("bad.py", root / "two", root / "two" / "out", "2.png") == "bad.py ended with 3: bad"
    assert sorted(path.name for path in (root / "two" / "out" / "frames").iterdir()) == ["1.png", "2.png"]
    assert starts.read_text() == "x"


def test_a_container_that_ends_is_replaced_by_the_next_one(rooms):
    root, starts = rooms
    (root / "one" / "out").mkdir(parents=True)
    assert containers.contained("gone.py", root / "one", root / "one" / "out") == "gone.py: the container ended with 137"
    assert containers.contained("look.py", root / "one", root / "one" / "out", "1.png") == ""
    with pytest.MonkeyPatch.context() as soon, pytest.raises(CutOff):
        soon.setattr("desktops.desktop.PODMAN_SECONDS", 0.1)
        containers.contained("hangs.py", root / "one", root / "one" / "out", seconds=0)
    assert containers.contained("look.py", root / "one", root / "one" / "out", "2.png") == ""
    assert starts.read_text() == "xxx"


@pytest.mark.parametrize("seed", range(30))
def test_a_timeline_keeps_the_rules(seed):
    units = sessions.timeline(TASK, 3.4, little=False, rng=random.Random(seed))
    did = [(number, unit.reply.action) for number, unit in enumerate(units) if unit.reply.action]
    assert [type(action) for _, action in did] == [Hover, Scroll, Click, Click, Click, TypeText, Status]
    assert 3 <= did[0][0] <= 6
    assert all(units[number].result is None for number in range(did[0][0] + 1))
    results = [number for number, unit in enumerate(units) if unit.result]
    assert len(results) == 6
    assert all(before < result <= after for (before, _), result, (after, _) in zip(did, results, did[1:]))
    shown = [unit.screen for unit in units if unit.screen]
    assert shown[-1] == "z"
    assert [name for name in shown if name in "abcdxy"] == ["a", "b", "x", "y", "c", "d"]
    end = did[-1][0]
    assert 3 <= len(units) - 1 - end <= 13
    for (number, _), (after, _) in zip(did, did[1:]):
        waited = [unit for unit in units[number + 1 : after] if not unit.learn]
        assert len(waited) in (0, 1, 2, 3)
    assert [unit.learn for unit in units if unit.info.get("slip")] == [False, False]
    on_time = sessions.timeline(TASK, 3.4, little=False, rng=random.Random(seed), late=False)
    assert sum(not unit.learn for unit in on_time) == 2 and on_time[3].reply.action == Hover((500, 500))


def test_what_cannot_be_taken_back_has_a_mark():
    def marks(label, asked):
        log = [{"kind": "click", "grid": [10, 20], "label": label, "saved": saved} for saved in (False, True)]
        units = sessions.timeline(TASK | {"log": log, "shots": ["a", "b", "c"], "asked": [asked]}, 3.4, little=False, rng=random.Random(0))
        return [unit.info.get("mark") for unit in units if unit.info]

    assert marks("Delete", "") == marks("OK", '"Milk" has been removed.') == marks("好", "已发送给李娜") == [None, {"undo": False}]
    assert marks("Rename", "It is called Milk.") == [None, None]


def clip_of(text, words, lang="en"):
    """Every word takes 0.3 seconds, and 0.1 seconds later comes the next one."""
    return {"lang": lang, "intended": text, "words": [{"t": round(0.4 * i, 3), "end": round(0.4 * i + 0.3, 3), "text": word, "role": "request"} for i, word in enumerate(words)]}


def test_when_what_was_said_may_be_all():
    both = clip_of("Sort by price, and open the first one.", ["Sort", "by", "price", "and", "open", "the", "first", "one"])
    assert sessions.may_be_all(both, several=True) == both["words"][2]["end"]
    assert sessions.may_be_all(both, several=False) == both["words"][-1]["end"]
    kind = clip_of("Delete the first one for me, please.", ["Delete", "the", "first", "one", "for", "me", "please"])
    assert sessions.may_be_all(kind, several=False) == kind["words"][3]["end"]
    assert sessions.may_be_all(clip_of("把牛奶删掉然后存盘", "把牛奶删掉然后存盘", "zh"), several=True) == pytest.approx(0.4 * 4 + 0.3)
    assert sessions.may_be_all(clip_of("把牛奶删了吧，谢谢", "把牛奶删了吧谢谢", "zh"), several=False) == pytest.approx(0.4 * 3 + 0.3)


def spoken_clip(path, words):
    sound = np.random.default_rng(0).normal(0, 3000, round((words[-1]["end"] + 0.1) * 16_000))
    for word, after in zip(words, [*words[1:], {"t": len(sound) / 16_000}]):
        sound[round(word["end"] * 16_000) : round(after["t"] * 16_000)] = 0
    with wave.open(str(path), "wb") as file:
        file.setparams((1, 2, 16_000, 0, "NONE", ""))
        file.writeframes(sound.astype("<i2").tobytes())


def test_somebody_stops_where_more_has_to_come(tmp_path):
    said = clip_of("Rename the list to Food", ["Rename", "the", "list", "to", "Food"])
    spoken_clip(tmp_path / "a.wav", said["words"])
    found = {sessions.silence(said, tmp_path / "a.wav", 9, random.Random(seed))[::2] for seed in range(20)}
    assert {number for _, number in found} == {2, 4}
    assert all(said["words"][number - 1]["end"] <= moment <= said["words"][number]["t"] for moment, number in found)
    assert {sessions.silence(said, tmp_path / "a.wav", 1.0, random.Random(seed))[2] for seed in range(20)} == {2}
    assert sessions.silence(clip_of("Sort them", ["Sort", "them"]), tmp_path / "a.wav", 9, random.Random(0)) is None


def test_a_little_change_may_be_noticed_later():
    ends = set()
    for seed in range(60):
        units = sessions.timeline(TASK | {"log": TASK["log"][:1], "shots": ["a", "b"]}, 3.4, little=True, rng=random.Random(seed))
        seen = max(number for number, unit in enumerate(units) if unit.screen == "b")
        ends.add(next(number for number, unit in enumerate(units) if unit.reply.action == Status("finish")) - seen)
    assert ends == {0, 1, 2}


def test_only_recordings_that_were_understood_are_used(tmp_path):
    assert sessions.good(tmp_path) is None
    (tmp_path / "fine.txt").write_text("a0001-001\na0001-004\n")
    assert sessions.good(tmp_path) == {"a0001-001", "a0001-004"}


def test_sessions_are_built_from_played_tasks_and_speech(tmp_path, monkeypatch):
    app, icons, speech, out = tmp_path / "apps" / "a0001", tmp_path / "icons", tmp_path / "speech", tmp_path / "out"
    (app / "play" / "frames").mkdir(parents=True)
    icons.mkdir()
    (speech / "clips").mkdir(parents=True)
    row = design(1, PURPOSES, 7)
    (app / "design.json").write_text(json.dumps(row))
    task = {"id": TASK["id"], "lang": "en", "request": "Tick off the milk."}
    name = sessions.spoken(task)
    leave(app, "say", {"next": "ready", "design": row, "said": [task, {"id": "a0001-002", "lang": "en", "tries": ["no"]}]})
    (app / "play" / "tasks.jsonl").write_text("".join(json.dumps(TASK | {"id": f"a0001-00{i}"}) + "\n" for i in (1, 2)))
    (app / "play" / "versions.jsonl").write_text(json.dumps(TASK | {"version": 2, "first": "scroll", "log": TASK["log"][:1], "shots": ["d", "a"], "inputs": 1}) + "\n")
    for number, frame in enumerate("abcdwxyz"):
        Image.new("RGB", (64, 48), (number * 20, 0, 0)).save(app / "play" / "frames" / f"{frame}.png")
    (icons / f"{row['icons']}.json").write_text(json.dumps({"source": {"name": "set", "version": "1", "license": "MIT"}, "icons": {}}))
    with wave.open(str(speech / "clips" / f"{name}.wav"), "wb") as file:
        file.setparams((1, 2, 16_000, 0, "NONE", ""))
        file.writeframes((np.random.default_rng(0).normal(0, 3000, 24_000)).astype("<i2").tobytes())
    clip = {"id": name, "lang": "en", "split": "train", "intended": "Tick off the milk.", "noise": None, "sources": [{"name": "voice", "version": "1", "license": "MIT"}],
            "words": [{"t": 0.1, "end": 1.2, "text": "Tick off the milk", "role": "request"}]}
    (speech / "clips.jsonl").write_text(json.dumps(clip) + "\n")
    assert sessions.requests(tmp_path / "apps", tmp_path / "plain", 10, set()) == 1
    assert sessions.requests(tmp_path / "apps", tmp_path / "plain", 10, {name}) == 0
    assert sessions.spoken(task | {"request": "Tick off the bread."}) != name
    assert sessions.build_all([*sessions.jobs(tmp_path / "apps", [speech])], icons, out, "made", seed=1, at_once=1) == {"train": 2}
    [session, other] = read(out / "made.jsonl")
    assert (session.id, other.id) == ("made-a0001-001", "made-a0001-001v2")
    assert [[each.info[name] for name in ("task", "version", "first", "saves", "inputs", "length")] for each in (session, other)] == [["a0001-001", 1, "", True, 5, "4 to 8"], ["a0001-001", 2, "scroll", True, 1, "1"]]
    assert session.info["words"][0]["text"] == "Tick off the milk"
    assert {source.name for source in session.sources} >= {"Qwen/Qwen3.6-35B-A3B-FP8", "set", "voice"}
    assert all((out / unit.screen).exists() for unit in session.units if unit.screen)
    assert "pause" not in session.info

    said = clip_of("Tick off the milk.", ["Tick", "off", "the", "milk"])
    spoken_clip(speech / "clips" / f"{name}.wav", said["words"])
    (speech / "clips.jsonl").write_text(json.dumps({**json.loads((speech / "clips.jsonl").read_text()), **said}) + "\n")
    monkeypatch.setattr(sessions, "PAUSED", {"en": 1, "zh": 1})
    sessions.build_all([*sessions.jobs(tmp_path / "apps", [speech])], icons, out, "paused", seed=1, at_once=1, late=False)
    session = next(iter(read(out / "paused.jsonl")))
    pause, words = session.info["pause"], session.info["words"]
    assert pause["before word"] == 3 and words[3]["t"] - words[2]["end"] == pytest.approx(pause["seconds"], abs=0.1) and pause["seconds"] >= 1.5
    first = next(number for number, unit in enumerate(session.units) if unit.reply.action)
    assert first == int(words[-1]["end"]) and all(unit.learn for unit in session.units[: first + 1])
    sound = np.concatenate([*read_audio(session, out)])
    between = sound[round((words[2]["end"] + 0.1) * 16_000) : round((words[3]["t"] - 0.1) * 16_000)]
    assert len(sound) == len(session.units) * 16_000 and 0 < np.abs(between).max() < 200


    absent = tmp_path / "absent" / "a0001"
    (absent / "play" / "frames").mkdir(parents=True)
    (absent / "design.json").write_text(json.dumps(row))
    for number, frame in enumerate("ef"):
        Image.new("RGB", (64, 48), (0, number * 90, 0)).save(absent / "play" / "frames" / f"{frame}.png")
    gone = {"id": TASK["id"], "goals": TASK["goals"], "asked": TASK["asked"], "look": False, "absent": ["Milk"], "log": [{"kind": "scroll", "axis": "y", "ticks": 5, "grid": [500, 500]}], "shots": ["e", "f"], "before": [], "after": [], "inputs": 1}
    (absent / "play" / "absent.jsonl").write_text(json.dumps(gone) + "\n" + json.dumps(gone | {"id": "a0001-002"}) + "\n")
    assert sessions.pairs(tmp_path / "apps", tmp_path / "absent", [speech], 5, 1, {"a0001-001v2"}) == []
    todo = sessions.pairs(tmp_path / "apps", tmp_path / "absent", [speech], 5, 1, {"a0001-001"})
    sessions.build_all(todo, icons, out, "pairs", seed=1, at_once=1)
    [done, missing] = read(out / "pairs.jsonl")
    assert (done.id, missing.id) == ("pairs-a0001-001", "pairs-a0001-001x")
    assert done.info["pair"] == missing.info["pair"] and done.info["request"] == missing.info["request"] and missing.info["absent"] == ["Milk"] and "absent" not in done.info
    assert [[unit.reply.action.value for unit in each.units if isinstance(unit.reply.action, Status)] for each in (done, missing)] == [["finish"], ["impossible"]]


def test_an_exam_has_as_much_as_there_is_of_every_kind_and_no_goal_twice():
    rows = [{"id": f"a00{app}0-{n:03d}", "app": f"a00{app}0", "goals": [f"goal {n % 9}"], "first": ("named", "scroll", "slider")[n % 3], "length": ("1", "2 or 3", "4 to 8")[n // 9 % 3], "lang": ("en", "zh")[app % 2], "look": n % 6 == 5} for app in range(1, 9) for n in range(27)]
    chosen = draw(rows, 40, 1)
    assert chosen == draw(rows, 40, 1) and len(chosen) == 40
    assert len({(row["app"], *row["goals"]) for row in chosen}) == 40
    assert Counter(row["lang"] for row in chosen) == {"en": 20, "zh": 20}
    assert all(12 <= number <= 15 for number in Counter(row["length"] for row in chosen).values())
    assert min(Counter(row["app"] for row in chosen).values()) >= 4
    assert len(draw(rows, 1000, 1)) == 72


def test_an_exam_can_have_pairs(tmp_path):
    (tmp_path / "a0010b" / "play").mkdir(parents=True)
    gone = {"id": "a0010b-003", "version": 2, "absent": ["Milk"], "start": {"data": {"notes": []}, "ui": {}}, "wanted": {"data": {"notes": []}, "seen": {}}, "inputs": 2, "log": [{"kind": "move", "grid": [5, 5]}, {"kind": "scroll", "axis": "y", "ticks": -3, "grid": [5, 5]}]}
    (tmp_path / "a0010b" / "play" / "absent.jsonl").write_text("".join(json.dumps(gone | {"id": name}) + "\n" for name in ("a0010b-003", "a0010b-004")))
    row = {"id": "a0010b-003v2", "page": "a0010b", "request": "Tick off the milk.", "start": {"data": {"notes": [{"id": 1}]}, "ui": {}}, "wanted": {"data": {}, "seen": {}}, "steps": 4, "way": []}
    [there, missing] = pairs([row, row | {"id": "a0010b-004"}], [tmp_path], 30, 1)
    assert there == row | {"pair": "pair-01"}
    assert missing == there | {"id": "a0010b-003v2x", "clip": "a0010b-003v2", "absent": ["Milk"], "start": gone["start"], "wanted": gone["wanted"], "steps": 2, "way": [{"HOVER": (5, 5)}, {"SCROLL": {"axis": "y", "delta": -3}}]}


class Fake:
    def __init__(self, answers, marks=()):
        self.answers, self.marks, self.asked = list(answers), list(marks), []

    def ask(self, text, schema, **_):
        self.asked.append(text)
        if "natural" in schema["properties"]:
            return dict.fromkeys(("clear", "natural"), self.marks.pop(0) if self.marks else 5)
        return self.answers.pop(0)


def said_with(tmp_path, task, requests, chosen, language="en", marks=()):
    """What becomes of a task if the writer gives these requests and marks, and the reader picks these statements."""
    options = [*task["asked"], *task["same"], *task["others"]]
    random.Random(f"options/{task['id']}").shuffle(options)
    reader = Fake([{"sounds": "clear", "parts": [{"asks": name, "is": options.index(name) + 1 if name in options else 0} for name in names]} for names in chosen])
    [said] = Saying(Fake([{"request": text} for text in requests], marks), reader, 1).say(tmp_path, {"design": design(1, PURPOSES, 7) | {"language": language}, "tasks": [task]})["said"]
    return said


TWO = {"id": "a0001-002", "asked": ['The volume of "Truck 222" is 90.', "The list is sorted by name."], "same": ['The volume of "Truck 101" is 90.'], "others": [], "typed": ["90"], "screen": "Truck 101 | 60%\nTruck 222 | 60%"}


def test_things_are_asked_for_in_the_order_in_which_they_are_done(tmp_path):
    right = "Turn truck two twenty-two up to ninety and sort the list by name."
    said = said_with(tmp_path, TWO, ["Sort by name, and turn truck two twenty-two up to ninety.", right], [TWO["asked"][::-1], TWO["asked"]])
    assert said["request"] == right
    assert "another order" in said["tries"][0]


def test_nothing_else_is_asked_for(tmp_path):
    right = "Turn truck two twenty-two up to ninety and sort the list by name."
    said = said_with(tmp_path, TWO, ["Close the notice, turn truck two twenty-two up to ninety, sort by name.", right], [["Close the notice", *TWO["asked"]], TWO["asked"]])
    assert said["request"] == right
    assert "nobody wants this: Close the notice" in said["tries"][0]


def test_a_request_with_bad_marks_is_written_again(tmp_path):
    first, second = "Turn truck two twenty-two up to ninety and the names in a row.", "Turn truck two twenty-two up to ninety and sort the list by name."
    said = said_with(tmp_path, TWO, [first, second], [TWO["asked"]] * 2, marks=[5, 5, 4, 4, 5, 4, 5, 5])
    assert said["request"] == second
    assert "not what a person would say" in said["tries"][0]


def test_a_request_has_only_numbers_and_words_that_are_there(tmp_path):
    right = "Turn truck two twenty-two up to ninety and sort the list by name."
    said = said_with(tmp_path, TWO, ["Turn truck two hundred twenty up to ninety and sort by name.", right], [TWO["asked"]])
    assert said["request"] == right
    assert "220" in said["tries"][0]


def test_what_is_strange_in_a_request():
    row = {"asked": ['The yarn "羊毛" of 2025-07-15 costs 1,050.'], "typed": ["Wi-Fi"], "screen": "羊毛 | 10:30\nAPI"}
    assert strange("把羊毛标成一千零五十，加上Wi-Fi和API，时间是十点三十", row, "zh") == []
    assert strange("把 yarn 里的羊毛标成二百二十", row, "zh") == ["220", "yarn"]
    assert strange("调到百分之十五", row, "zh") == []
    assert strange("The yarn from July fifteenth, one thousand fifty, at ten thirty.", row, "en") == []
    assert strange("The yarn for eleven hundred", row, "en") == ["1100"]
    assert strange("The yarn from July fifteenth twenty twenty five", row, "en") == []


def test_a_request_is_written_again_until_the_reader_picks_the_right_changes(tmp_path):
    task = {"id": "a0001-001", "asked": ['"Milk" is done.'], "same": ['"Bread" is done.'], "others": ['The list is sorted by name.'], "typed": [], "screen": "[ ] | Milk\n[ ] | Bread"}
    options = ['"Milk" is done.', '"Bread" is done.', "The list is sorted by name."]
    random.Random(f"options/{task['id']}").shuffle(options)
    right, wrong = (options.index(name) + 1 for name in ('"Milk" is done.', '"Bread" is done.'))
    writer = Fake([{"request": "Click the milk box."}, {"request": "Tick off the bread."}, {"request": "The milk is bought, tick it off."}])
    reader = Fake([{"sounds": "clear", "parts": [{"asks": "it", "is": number}]} for number in (wrong, right)])
    row = design(1, PURPOSES, 7) | {"language": "en"}
    [said] = Saying(writer, reader, 1).say(tmp_path, {"design": row, "tasks": [task]})["said"]
    assert said["request"] == "The milk is bought, tick it off."
    assert len(said["tries"]) == 2


def test_tasks_that_need_something_rare_get_their_requests_first(tmp_path):
    common = {"same": [], "others": [], "typed": [], "screen": "Milk"}
    tasks = [common | {"id": f"a0001-00{n}", "asked": [f"{name} is done."], "rare": name == "Bread"} for n, name in enumerate(("Milk", "Bread"))]
    writer, reader = Fake([{"request": "Tick off the bread."}, {"request": "Tick off the milk."}]), Fake([{"sounds": "clear", "parts": [{"asks": "it", "is": 1}]}] * 2)
    row = {"design": design(1, PURPOSES, 7) | {"language": "en"}, "tasks": tasks}
    row |= Saying(writer, reader, 1).say(tmp_path, row)
    assert row["next"] == "say_rest" and [task["id"] for task in row["said"]] == ["a0001-001"]
    row |= Saying(writer, reader, 1).say_rest(tmp_path, row)
    assert row["next"] == "ready" and [task["request"] for task in row["said"]] == ["Tick off the bread.", "Tick off the milk."]


def test_what_is_rare():
    click = {"kind": "click", "box": [100, 100, 200, 120]}
    assert not rare({"log": [click, {"kind": "type"}]}, [1280, 720])
    assert all(rare({"log": [click, line]}, [1280, 720]) for line in ({"kind": "scroll"}, click | {"count": 2}, click | {"box": [100, 100, 130, 150]}))


GOAL = """{{ id: '{id}', choices: s => {choices}, goal: (s, p) => {{ {goal} }}, steps: (s, p) => [{steps}], result: (s, p) => {result} }}"""
DONE = "s.ui.chosen = p.id; s.data.notes.find(n => n.id === p.id).done = true;"
NOTES, GONE, MENU = "s.data.notes", "s.data.notes = s.data.notes.filter(n => n.id !== p.id);", "['rightclick', `openMenu('${p.id}')`], ['click', `remove('${p.id}')`]"
GOALS = [
    ("right", NOTES, GONE, MENU, '`The note "${p.title}" is gone.`'),
    ("another", NOTES, GONE, MENU, '`The note "Milk" is gone.`'),
    ("nameless", NOTES, GONE, MENU, "`The note is gone.`"),
    ("same", NOTES, GONE, MENU, "`The last note is gone.`"),
    ("number", NOTES, GONE, MENU, "`The note ${p.id} is gone.`"),
    ("copy", "[s.data.notes[0]]", "s.data.notes.push({ ...s.data.notes[0], id: 'new', title: 'Milk (copy)' });", "['rightclick', `openMenu('${p.id}')`], ['click', `copy('${p.id}')`]", '`There is a copy of "Milk".`'),
    ("copy of another", "[s.data.notes[0]]", "s.data.notes.push({ ...s.data.notes[0], id: 'new', title: 'Milk (copy)' });", "['rightclick', `openMenu('${p.id}')`], ['click', `copy('${p.id}')`]", '`There is a copy of "Bread".`'),
    ("unsaid", "[s.data.notes[4]]", DONE, "['click', `choose('${p.id}')`], ['click', `finish('${p.id}')`]", "`The note is marked as done.`"),
    ("by place", "[s.data.notes[0]]", DONE, "['click', `choose('${p.id}')`], ['click', `finish('${p.id}')`]", "`The first note is marked as done.`"),
    ("closed", "[{}]", "s.ui.branches = ['Shop', 'Attic'];", "['click', `branch('Shed')`]", '`The branch "Shed" is closed.`'),
    ("open", "[{}]", "s.ui.branches = ['Shop', 'Attic'];", "['click', `branch('Shed')`]", '`The branch "Shed" is open.`'),
    ("view_place", "[s.data.notes[0]]", "s.ui.chosen = p.id;", "['click', `choose('${p.id}')`]", '`The place of "${p.title}" is Shop.`'),
    ("view_note", "[s.data.notes[0]]", "s.ui.chosen = p.id;", "['click', `choose('${p.id}')`]", '`The note "${p.title}" is selected.`'),
]


@pytest.mark.container
def test_the_sentence_of_a_goal_has_to_name_what_changes(tmp_path):
    row = design(1, PURPOSES, 7) | {"screen": [1280, 720, 1.0], "language": "en", "icon_row": None}
    (tmp_path / "icons").mkdir()
    (tmp_path / "icons" / f"{row['icons']}.json").write_text(json.dumps({"icons": {}}))
    css = ".app { height: 100%; position: relative; } .menu { position: absolute; background: #fff; border: 1px solid #888; } .row { padding: 4px; } .chosen { background: #cde; }"
    goals = [{"id": name, "before": "", "code": GOAL.format(id=name, choices=choices, goal=goal, steps=steps, result=result)} for name, choices, goal, steps, result in GOALS]
    app = {"design": row, "css": css, "js": (Path(__file__).parent / "made_app.js").read_text(), "goals": goals, "asked": 1}
    Trying(None, tmp_path / "icons", None, 0, "").prove(tmp_path, app)
    proof = {goal["id"]: goal for goal in json.loads((tmp_path / "play" / "proof.json").read_text())["goals"]}
    held = {name: [case["p"].get("title") for case in goal["cases"]] for name, goal in proof.items()}
    assert held["right"] == ["Milk", "Bread", "Candles", "Ladder", "Batteries", "Blankets", "Garden hose", "Tea"]
    assert "there are others like that" in proof["right"]["problems"][0]
    assert held["another"] == ["Milk"]
    assert held["nameless"] == held["same"] == held["unsaid"] == held["number"] == held["copy of another"] == held["open"] == []
    assert "is the same for several choices" in proof["same"]["problems"][0]
    assert "is on no screen" in proof["number"]["problems"][0]
    assert "not that it is about \"Milk\"" in proof["nameless"]["problems"][0] and "not that it is about \"Candles\"" in proof["unsaid"]["problems"][0]
    assert len(held["by place"]) == len(held["copy"]) == len(held["closed"]) == len(held["view_note"]) == 1
    assert held["view_place"] == [] and "how it has been all the time" in proof["view_place"]["problems"][0]


@pytest.mark.container
def test_every_application_asks_its_questions_in_a_place_of_its_own(tmp_path):
    row = design(1, PURPOSES, 7) | {"screen": [1280, 720, 1.0], "language": "en", "icon_row": None}
    (tmp_path / "icons").mkdir()
    (tmp_path / "icons" / f"{row['icons']}.json").write_text(json.dumps({"icons": {}}))
    css = ".app { height: 100%; position: relative; } .menu { position: absolute; background: #fff; border: 1px solid #888; } .row { padding: 4px; }"
    trying, places = Trying(None, tmp_path / "icons", SimpleNamespace(cut_text=lambda text, spare: [TypeText(text)]), 8, ""), []
    code = (Path(__file__).parent / "made_app.js").read_text().replace("remove(s, id) {", "remove(s, id) { if (!confirm('Remove it?')) return;")
    for number in range(2):
        app = tmp_path / f"a000{number}"
        app.mkdir()
        made = {"design": row, "css": css, "js": f"{code}\n// {number}", "goals": [{"id": name, "before": "", "code": GOAL.format(id=name, choices=choices, goal=goal, steps=steps, result=result)} for name, choices, goal, steps, result in GOALS[:1]], "asked": 1}
        trying.prove(app, made)
        trying.play(app, made)
        tasks = [json.loads(line) for line in (app / "play" / "tasks.jsonl").read_text().splitlines()]
        firsts = [next(line for line in task["log"] if "slip" not in line) for task in tasks]
        assert sum(line.get("label") in ("OK", "Cancel") for line in firsts) <= 1
        [place] = {tuple(line["grid"]) for task in tasks for line in task["log"] if line.get("label") == "OK"}
        places.append(place)
    assert max(abs(one - other) for one, other in zip(*places, strict=True)) > 20, places


@pytest.mark.container
def test_a_list_has_to_show_what_has_been_chosen_in_it(tmp_path):
    row = design(1, PURPOSES, 7) | {"screen": [1280, 720, 1.0], "language": "en", "icon_row": None}
    (tmp_path / "icons").mkdir()
    (tmp_path / "icons" / f"{row['icons']}.json").write_text(json.dumps({"icons": {}}))
    trying = Trying(None, tmp_path / "icons", None, 0, "")
    code = (Path(__file__).parent / "made_app.js").read_text().replace("query: '' }", "query: '', sort: 'name' }").replace("act = {", "act = { sort(s, value) { s.ui.sort = value; },")
    for name, chosen, problems in (("silent", "", 1), ("right", "${s.ui.sort === 'place' ? 'selected' : ''}", 0)):
        app = tmp_path / name
        (app / "look").mkdir(parents=True)
        trying.save(app, {"design": row, "css": "", "js": code.replace("<b>Notes</b>", f"<b>Notes</b><select onchange=\"sort(value)\"><option value=\"name\">By name</option><option value=\"place\" {chosen}>By place</option></select>")})
        assert [kind for kind, _ in trying.inspect(app, app / "look")["problems"]].count("choice") == problems


@pytest.mark.container
def test_what_a_task_is_about_is_looked_for_where_it_is_missing(tmp_path):
    app, out = tmp_path / "a0001", tmp_path / "absent" / "a0001"
    app.mkdir()
    row = design(1, PURPOSES, 7) | {"screen": [1280, 720, 1.0], "language": "en", "icon_row": None}
    (tmp_path / "icons").mkdir()
    (tmp_path / "icons" / f"{row['icons']}.json").write_text(json.dumps({"icons": {}}))
    css = ".app { height: 100%; position: relative; } .list { height: 120px; overflow: auto; } .menu { position: absolute; background: #fff; border: 1px solid #888; } .row { padding: 8px; }"
    trying = Trying(None, tmp_path / "icons", SimpleNamespace(cut_text=lambda text, spare: [TypeText(text)]), 24, "")
    made = {"design": row, "css": css, "js": (Path(__file__).parent / "made_app.js").read_text(), "goals": [{"id": name, "before": "", "code": GOAL.format(id=name, choices=choices, goal=goal, steps=steps, result=result)} for name, choices, goal, steps, result in GOALS[:1]], "asked": 1}
    trying.prove(app, made)
    trying.play(app, made)
    tasks = {task["id"]: task for task in map(json.loads, (app / "play" / "tasks.jsonl").read_text().splitlines())}
    leave(app, "say", {"next": "ready", "said": [{"id": name, "request": "Remove it."} for name in tasks]})
    counts = without(app, out, "")
    found = [json.loads(line) for line in (out / "play" / "absent.jsonl").read_text().splitlines()]
    assert len(found) == counts["found"] > 0, counts
    for task in found:
        [name] = task["absent"]
        assert name in tasks[task["id"]]["asked"][0] and name in json.dumps(tasks[task["id"]]["start"]["data"]) and name not in json.dumps(task["start"])
        assert task["wanted"]["data"] == task["start"]["data"] and "scroll" in {line["kind"] for line in task["log"]}
        assert len(task["shots"]) == len(task["log"]) + 1 and task["others"] == 9


LETTERS = [
    ("one word", "[['letter-1', 'Tuesday', 'Friday'], ['letter-3', 'Saturday', 'Sunday']]", "s.data.letters.find(l => l.id === p[0]).text = s.data.letters.find(l => l.id === p[0]).text.replace(p[1], p[2]);", "['click', `read('${p[0]}')`], ['replace', 'write', p[1], p[2]], ['click', 'save()']",
     '`The text of "${s.data.letters.find(l => l.id === p[0]).title}" says "${p[2]}" where it said "${p[1]}".`'),
    ("some words", "[['letter-1', 'has to be there an hour before that', 'comes a little earlier'], ['letter-2', 'the end of the summer', 'next week']]", "s.data.letters.find(l => l.id === p[0]).text = s.data.letters.find(l => l.id === p[0]).text.replace(p[1], p[2]);", "['click', `read('${p[0]}')`], ['replace', 'write', p[1], p[2]], ['click', 'save()']",
     '`The text of "${s.data.letters.find(l => l.id === p[0]).title}" says "${p[2]}" where it said "${p[1]}".`'),
    ("twice there", "[['letter-1', 'the', 'a']]", "s.data.letters[0].text = s.data.letters[0].text.replace('the', 'a');", "['click', `read('${p[0]}')`], ['replace', 'write', p[1], p[2]], ['click', 'save()']", '`The text of "Harbour fair" says "a" where it said "the".`'),
    ("star", "s.data.letters", "s.data.letters.find(l => l.id === p.id).star = true;", "['click', `read('${p.id}')`], ['click', `star('${p.id}')`]", '`The letter "${p.title}" has a star.`'),
    ("new", "['Boat trip', 'Summer fair', 'Lost keys', 'Winter walk'].map(title => ({ title }))", "s.data.letters.push({ id: 'letter-5', title: p.title, text: '', flag: false, star: false, bin: false, kind: 'club' });", "['click', 'add()'], ['type', 'setName', p.title], ['select', 'setKind', 'club'], ['click', 'create()']", '`There is a new letter "${p.title}" of the kind "Club".`'),
]


@pytest.mark.container
def test_words_in_a_text_are_replaced_and_mistakes_are_noticed(tmp_path):
    row = design(1, PURPOSES, 7) | {"screen": [1280, 720, 1.0], "language": "en", "icon_row": None}
    drawing = '<svg viewBox="0 0 16 16" fill="currentColor"><rect x="2" y="2" width="{0}" height="{0}"/></svg>'
    (tmp_path / "icons").mkdir()
    (tmp_path / "icons" / f"{row['icons']}.json").write_text(json.dumps({"icons": {name: drawing.format(4 + 3 * i) for i, name in enumerate(("flag", "star", "bin"))}}))
    css = ".app { height: 100%; display: flex; } .list { width: 300px; } .row { padding: 6px; } .chosen { background: #cde; } .page { flex: 1; padding: 20px; } textarea { width: 520px; height: 60px; font: 15px/1.5 serif; padding: 6px 9px; } .shade { position: fixed; inset: 0; background: rgba(0,0,0,.3); } .dialog { width: 400px; margin: 160px auto; padding: 20px; background: #fff; }"
    goals = [{"id": name, "before": "", "code": GOAL.format(id=name, choices=choices, goal=goal, steps=steps, result=result)} for name, choices, goal, steps, result in LETTERS]
    trying = Trying(None, tmp_path / "icons", SimpleNamespace(cut_text=lambda text, spare: [TypeText(text)]), 48, "")
    app = {"design": row, "css": css, "js": (Path(__file__).parent / "made_letters.js").read_text(), "goals": goals, "asked": 1}
    trying.prove(tmp_path, app)
    proof = json.loads((tmp_path / "play" / "proof.json").read_text())
    held = {goal["id"]: goal["cases"] for goal in proof["goals"]}
    assert {name: len(cases) for name, cases in held.items()} == {"one word": 2, "some words": 2, "twice there": 0, "star": 4, "new": 4}, proof
    assert [case["near"] for case in held["star"]] == [True, True, False, False] and all(case["bare"] for case in held["star"])
    assert "REMOVED" not in changes(proof["first"], held["one word"][0]["there"]) and "Friday" in changes(proof["first"], held["one word"][0]["there"])
    trying.play(tmp_path, app | {"goals": [goal for goal in goals if goal["id"] != "twice there"]})
    tasks = [json.loads(line) for name in ("tasks", "versions") for line in (tmp_path / "play" / f"{name}.jsonl").read_text().splitlines()]
    lines = [line for task in tasks for line in task["log"]]
    chosen = [(line, after) for task in tasks for line, after in zip(task["log"], task["log"][1:]) if line.get("sort") == "long text" and after["kind"] == "type" and line["kind"] != "type"]
    assert {(line["kind"], line.get("count")) for line, _ in chosen} == {("click", 2), ("drag", None)}
    assert all(after["text"] in ("Friday", "Sunday", "comes a little earlier", "next week") for _, after in chosen)
    assert {"early", "field"} <= {line.get("slip") for line in lines}
    assert any(line["kind"] == "move" and line.get("sort") == "icon" for line in lines)
