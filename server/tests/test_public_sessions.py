import io
import json
import random
import wave

import numpy as np
import pytest
from PIL import Image

from public_data import open_model, personal, rules, sessions, thoughts
from sd_server.native.format import Click, Codec, Drag, Hover, Press, Reply, Scroll, Settings, Status, TypeText
from sd_server.native.session_file import SAMPLE_RATE, check, read, read_audio
from test_native_format import ByteTokenizer
from test_public_data import click, keys, moved, recorded, scroll, step, typing

FINISH = {"kind": "finish", "status": "success"}
WORDS = [{"t": 0.1, "end": 0.4, "text": "Open", "role": "request"}, {"t": 0.5, "end": 0.9, "text": "it", "role": "request"}]
TALK = [{"t": 1.2, "end": 1.6, "text": "Lunch?", "role": "other"}, {"t": 1.9, "end": 2.6, "text": "Later.", "role": "aside"}]


@pytest.fixture
def codec():
    return Codec(ByteTokenizer(), Settings(max_output=400, max_speech=100))


def whole(*actions, name="t", system="Ubuntu", **more):
    steps = [step(action, image=f"{name}-{number}.png") for number, action in enumerate([*actions, FINISH])]
    return recorded(name, steps, system=system, goal="Open it", **more)


def timeline(task, *more):
    return sessions.timeline(task, sessions.plan(task, [None] * len(task["steps"])), *more)


def screens(task, same=()):
    return ["screens/before.webp" if number in same else f"screens/{number}.webp" for number in range(len(task["steps"]))]


def test_only_tasks_that_were_done_and_can_be_written_become_sessions():
    task = whole(click())
    assert sessions.share(sessions.plan(task, [None, None])) == 1 and sessions.share(sessions.plan(task, ["the unit is not known", None])) == 0.5
    for faulty in (whole(click(), {"kind": "finish", "status": "failure"}), recorded("t", [step(click())]), whole(typing("")), whole(keys("fn"))):
        assert sessions.plan(faulty, [None] * len(faulty["steps"])) is None
    assert sessions.share(None) < 0


def test_what_was_recorded_without_a_screen_is_not_learned(codec):
    task = whole(click())
    task["steps"][0]["actions"] = [keys("backspace", times=2), typing("Oslo")]
    task["steps"].insert(1, {"image": "t-1.png", "actions": [{"kind": "wait"}]})
    steps = sessions.plan(task, [rules.SEVERAL, "wait", None])
    units = sessions.timeline(task, steps, screens(task), 3, codec)
    acts = [(number, unit.reply.action, unit.learn) for number, unit in enumerate(units) if unit.reply.action]
    assert [(action, learn) for _, action, learn in acts] == [
        (Press("backspace"), True), (Press("backspace"), False), (TypeText("Oslo"), False), (Status("finish"), True),
    ]
    waited = next(number for number, unit in enumerate(units) if unit.screen == "screens/1.webp")
    assert not units[waited].learn and not units[waited].reply.action and units[waited].reply.speech == ""


def test_a_recording_and_a_goal_become_one_session_only(tmp_path, monkeypatch):
    goals = {
        "20240101000000_a": "Open the mail", "20250101000000_a": "Read the mail", "b": "Close  it", "c": "close it", "used": "Save it", "d": "Save it",
        "e": "Type 5", "a sentence as a name": "Zoom in",
    }
    tasks = [whole(typing("hello"), name=name) | {"goal": goal} for name, goal in goals.items()]
    monkeypatch.setattr(rules, "kept", lambda source, root: iter([(task, [None] * 2) for task in tasks]))
    sessions.save_rows(tmp_path / "used.jsonl", [{"id": "used"}])
    sessions.goals(tmp_path, tmp_path / "goals.jsonl", 99, [tmp_path / "used.jsonl"], 1.0, 1)
    picked = {row["id"]: row for row in sessions.listed(tmp_path / "goals.jsonl")}
    assert len(picked) == 3 and "e" in picked and len(picked.keys() & {"b", "c"}) == 1 and len(picked.keys() & {"20240101000000_a", "20250101000000_a"}) == 1
    assert picked["e"].keys() == {"id", "lang", "system", "goal", "typed"} and picked["e"]["typed"] == ["hello"]
    sessions.requests(tmp_path, tmp_path / "requests.jsonl", 99, "test", [], 1)
    asked = {row["text"]: row for row in sessions.listed(tmp_path / "requests.jsonl")}
    assert "Type 5" not in asked and "Save it" in asked and asked["Save it"]["split"] == "test"


@pytest.mark.parametrize(("action", "want"), [
    (click(0.5, 0.25, count=2), Click((500, 250), "left", 2)),
    ({"kind": "drag", "from": [0, 0.1], "to": [1, 0.2], "button": "left"}, Drag((0, 100), (1000, 200), "left")),
    ({"kind": "move", "at": [0.3, 0.3]}, Hover((300, 300))),
    ({"kind": "scroll", "at": None, "dx": 0, "dy": 3}, Scroll("y", -3)),
    ({"kind": "scroll", "at": None, "dx": 2, "dy": 0}, Scroll("x", 2)),
    (keys("ctrl", "c"), Press("ctrl+c")),
    (FINISH, Status("finish")),
])
def test_recorded_actions_in_our_format(action, want):
    assert sessions.action_of(action, "Ubuntu") == want


def test_the_next_action_waits_for_the_result_and_the_new_screen(codec):
    task = whole(click(), click())
    units = timeline(task, screens(task), 2, codec)
    acted = [k for k, unit in enumerate(units) if unit.reply.action]
    results = [k for k, unit in enumerate(units) if unit.result]
    shown = [k for k, unit in enumerate(units) if unit.screen]
    assert acted[0] == 2 and results == [k + 1 for k in acted[:2]]
    assert shown == [0, *acted[1:]] and all(later in (result, result + 1, result + 2) for result, later in zip(results, acted[1:]))
    assert units[-1].reply.action == Status("finish")


def test_a_screen_that_stays_the_same_is_not_repeated(codec):
    task = whole(click(), click())
    units = timeline(task, screens(task, same=(0, 1)), 1, codec)
    assert [unit.screen for unit in units if unit.screen] == ["screens/before.webp", "screens/2.webp"]
    acted = [number for number, unit in enumerate(units) if unit.reply.action]
    assert units[2].result and acted[1] - 2 in (1, 2, 3) and not any(unit.screen for unit in units[2 : acted[1] + 1])


def test_after_a_screen_that_stays_the_same_the_wait_differs(codec):
    waits = []
    for number in range(200):
        task = whole(click(), click(), name=str(number))
        units = timeline(task, screens(task, same=(0, 1)), 1, codec)
        waits.append([k for k, unit in enumerate(units) if unit.reply.action][1] - 2)
    assert 20 <= waits.count(1) <= 60 and 95 <= waits.count(2) <= 145 and 20 <= waits.count(3) <= 60


@pytest.mark.parametrize(("system", "recorded_as", "found", "want", "known"), [
    ("Windows", 10, moved(0.25), 2, True),
    ("Darwin", -4, moved(-0.6), -5, True),
    ("Windows", 10, moved(0.02), 1, False),
    ("Windows", 10, moved(0.25, votes=20), 7, False),
    ("Ubuntu", 4, moved(0.25), 4, True),
    ("Ubuntu", 4, moved(0.25, votes=20), 4, True),
])
def test_scrolls_are_written_in_ticks(system, recorded_as, found, want, known, codec):
    task = whole(click(), scroll(recorded_as), system=system)
    task["steps"][1]["scrolled"] = found
    units = timeline(task, screens(task), 1, codec)
    turned = next(unit for unit in units if isinstance(unit.reply.action, Scroll))
    assert turned.reply.action == Scroll("y", -want) and turned.learn and turned.info == ({} if known else {"amount unknown": True})


def test_the_pointer_goes_to_what_is_scrolled_first():
    def kinds(first, found, at=(0.5, 0.5)):
        task = whole(first, scroll(at=at), typing("a"), scroll(at=at))
        for number in (1, 3):
            task["steps"][number]["scrolled"] = found
        return ["".join(action["kind"][0] for action, _ in actions) for actions in sessions.plan(task, [None] * 5)[:4]]

    inside, unclear = moved(0.2, area=(0.2, 0.2, 0.8, 0.9)), moved(0.2, votes=20)
    assert kinds(click(0.7, 0.3), inside) == ["c", "s", "t", "s"] and kinds(click(0.5, 0.05), inside) == ["c", "ms", "t", "s"]
    assert kinds(click(0.41, 0.59), unclear) == ["c", "s", "t", "s"] and kinds(click(0.39, 0.5), unclear) == ["c", "ms", "t", "s"]
    assert kinds(typing("b"), inside) == ["t", "ms", "t", "s"]
    drag = {"kind": "drag", "from": [0.5, 0.5], "to": [0.1, 0.1], "button": "left"}
    assert kinds(drag, inside) == ["d", "ms", "t", "s"]


def test_the_pointer_goes_to_the_middle_of_what_moved_if_the_recorded_place_is_outside():
    def moves(first, found, at):
        task = whole(first, scroll(at=at), scroll(at=at))
        for number in (1, 2):
            task["steps"][number]["scrolled"] = found
        return [[action["at"] for action, _ in actions if action["kind"] == "move"] for actions in sessions.plan(task, [None] * 4)[1:3]]

    pane, hidden = moved(0.2, area=(0.5, 0.25, 0.75, 0.75)), moved(0.2, votes=20) | {"changes": [0.5, 0.25, 0.75, 0.75]}
    for found in (pane, hidden):
        assert moves(click(0.1, 0.1), found, [0.6, 0.3]) == [[[0.6, 0.3]], []]
        assert moves(click(0.1, 0.1), found, [0.2, 0.3]) == moves(click(0.1, 0.1), found, None) == [[[0.625, 0.5]], []]
        assert moves(click(0.7, 0.7), found, [0.2, 0.3]) == moves(click(0.7, 0.7), found, None) == [[], []]


def test_long_text_is_typed_in_pieces_and_every_piece_has_a_thought():
    codec, text = Codec(ByteTokenizer(), Settings(max_output=60)), "one two three four five six seven eight nine"
    task = whole(typing(text))
    units = timeline(task, screens(task), 1, codec, ["Type it.", "It is there, so the task is done."])
    typed = [unit for unit in units if isinstance(unit.reply.action, TypeText)]
    assert len(typed) > 1 and "".join(unit.reply.action.text for unit in typed) == text
    assert [unit.reply.thought for unit in typed] == ["Type it.", *[sessions.REST] * (len(typed) - 1)]
    bare = timeline(task, screens(task), 1, codec)
    assert [unit.reply.action for unit in bare] == [unit.reply.action for unit in units]


def test_a_request_ends_inside_a_unit():
    for seed in range(50):
        end = (sessions.start_of_clip([*WORDS, *TALK], random.Random(seed)) + WORDS[-1]["end"]) % 1
        assert sessions.PHASE[0] - 0.001 <= end <= sessions.PHASE[1] + 0.001


def clip(path, seconds):
    with wave.open(str(path), "wb") as file:
        file.setparams((1, 2, SAMPLE_RATE, 0, "NONE", ""))
        file.writeframes(np.full(int(seconds * SAMPLE_RATE), 9000, "<i2").tobytes())
    return path


def test_the_room_is_never_silent(tmp_path):
    with wave.open(io.BytesIO(sessions.recording([(clip(tmp_path / "a.wav", 1), 1.5)], 5, 7))) as file:
        sound = np.frombuffer(file.readframes(file.getnframes()), "<i2").reshape(5, SAMPLE_RATE)
    assert (np.abs(sound[2, : SAMPLE_RATE // 2]) == 9000).all()
    assert all(0 < second.std() < 100 for second in (sound[0], sound[3], sound[4]))


@pytest.mark.parametrize(("size", "rows"), [
    ((448, 448), []), ((1280, 720), [3, 3]), ((1920, 1080), [4, 4]), ((720, 1280), [2, 2, 2]), ((960, 540), [4, 4]), ((1600, 300), [4]),
])
def test_a_screen_is_cut_into_rows_of_tiles(size, rows):
    assert [len(row) for row in sessions.views("a.webp", size)] == [1, *rows]


@pytest.fixture
def folder(tmp_path, monkeypatch, codec):
    """Two tasks with their pictures and speech, ready to be written as sessions."""
    tasks = [whole(click(), typing("hello"), name="one"), whole(click(0.1, 0.1), name="two")]
    monkeypatch.setattr(rules, "kept", lambda source, root: iter([(task, [None] * len(task["steps"])) for task in tasks]))
    out, speech = tmp_path / "out", tmp_path / "speech"
    (out / "screens").mkdir(parents=True)
    (speech / "clips").mkdir(parents=True)
    rows = []
    for number, name in enumerate(step["image"] for task in tasks for step in task["steps"]):
        image = Image.new("RGB", (640, 360), (number, 0, 0))
        image.save(out / "screens" / name.replace(".png", ".webp"), lossless=True)
        rows.append({"name": name, "size": image.size, "pixels": str(number), "test screen": 0.1})
    sessions.save_rows(out / "screens.jsonl", rows)
    for table in ("osworld_shown.jsonl", "captchas.jsonl"):
        sessions.save_rows(tmp_path / table, [{"image": row["name"].removesuffix(".png"), "words": ""} for row in rows])
    for name in [task["id"] + suffix for task in tasks for suffix in ("", "-zh")]:
        clip(speech / "clips" / f"{name}.wav", 1)

    def write(name="list", count=9, apart=(), said=None, words=WORDS, noise=None, suffix="", text="Open it", **limits):
        sessions.save_rows(tmp_path / "chosen.jsonl", [{"id": task["id"], "text": text} for task in tasks])
        voice = [{"name": "Voice", "version": "1", "license": "MIT", "item": "a"}]
        sessions.save_rows(speech / "clips.jsonl", [
            ({"id": task["id"] + suffix, "task": task["id"]} if suffix else {"id": task["id"]}) | {"lang": "en", "split": "train", "intended": "Open it", "words": words, "noise": noise, "sources": voice} for task in tasks
        ])
        counts = sessions.write(tmp_path, out, tmp_path / "chosen.jsonl", [speech], name, codec, count, list(apart), said, 56, jobs=1, **limits)
        return out / f"{name}.jsonl", counts

    return write


def test_written_sessions_pass_the_check(folder, codec):
    path, counts = folder()
    made = {session.id: session for session in read(path)}
    assert counts["sessions"] == 2 and not check([path], codec)
    one = made["one"]
    assert [unit.reply.action for unit in one.units if unit.reply.action] == [Click((500, 500)), TypeText("hello"), Status("finish")]
    assert one.sources[0].item == "one" and one.info["timing"] == "set by rule, not recorded" and one.info["positions"] > 0
    first = next(k for k, unit in enumerate(one.units) if unit.reply.action)
    assert first == int(one.info["words"][-1]["end"])
    assert (read_audio(one, path.parent).std(axis=1) > 0).all()


def test_talk_after_the_request_does_not_hold_up_the_first_action(folder):
    made = {session.id: session for session in read(folder(words=[*WORDS, *TALK])[0])}
    first = [next(k for k, unit in enumerate(session.units) if unit.reply.action) for session in made.values()]
    assert first == [int(session.info["words"][1]["end"]) for session in made.values()]
    assert [word["text"] for word in made["one"].info["words"]] == ["Open", "it", "Later."]


def test_a_task_can_have_another_session_with_another_request(folder):
    path, _ = folder()
    again, _ = folder("again", suffix="-zh")
    for a, b in zip(read(path), read(again), strict=True):
        assert (b.id, b.audio, b.sources[0]) == (f"{a.id}-zh", f"audio/{a.id}-zh.wav", a.sources[0])
        assert [unit.reply.action for unit in a.units if unit.reply.action] == [unit.reply.action for unit in b.units if unit.reply.action]


def test_the_model_that_worded_a_request_is_a_source(folder):
    for text, writer in (("Open it", []), ("\u6253\u5f00\u5b83", [sessions.WRITER])):
        assert all(list(session.sources[2:]) == writer for session in read(folder(text=text)[0]))


def test_a_clip_with_noise_of_its_own_is_left_out(folder):
    assert folder(noise=["cafe", 10.0])[1] == {"chosen": 2, "left out: noise that ends with the request": 2}


def test_thoughts_change_nothing_else(folder, tmp_path):
    plain, _ = folder()
    before = {file: file.stat().st_mtime_ns for file in (plain.parent / "audio").iterdir()}
    said = [{"id": session.id, "step": k, "thought": f"Do step {k}."} for session in read(plain) for k in range(3)]
    sessions.save_rows(tmp_path / "said.jsonl", said)
    path, _ = folder("with", said=tmp_path / "said.jsonl")
    for a, b in zip(read(plain), read(path), strict=True):
        assert [unit.reply.thought for unit in b.units if unit.reply.action] == [f"Do step {k}." for k in range(len([u for u in a.units if u.reply.action]))]
        assert [(u.screen, u.result, u.reply.action) for u in a.units] == [(u.screen, u.result, u.reply.action) for u in b.units]
        assert b.sources == (*a.sources, sessions.WRITER)
    assert before == {file: file.stat().st_mtime_ns for file in before}


def test_a_task_that_shares_a_picture_with_the_exam_is_passed_over(folder):
    exam, _ = folder("exam", count=1)
    path, counts = folder("train", apart=[exam])
    assert len(list(read(path))) == 1 and counts["left out: a screen is in a list that has to stay apart"] == 0
    assert folder("train", apart=[path, exam])[1]["sessions"] == 0


@pytest.mark.parametrize(("table", "reason"), [
    ("osworld_shown.jsonl", "OSWorld is on a screen, or nobody has looked for it"), ("captchas.jsonl", "there is a captcha, or nobody has looked for one"),
])
def test_a_task_is_left_out_if_something_is_on_a_screen_or_nobody_has_looked_for_it(folder, tmp_path, table, reason):
    looked = {row["image"]: row for row in sessions.listed(tmp_path / table)}
    looked["one-1"]["words"] = "something"
    del looked["two-0"]
    sessions.save_rows(tmp_path / table, looked.values())
    assert folder()[1] == {"chosen": 2, f"left out: {reason}": 2}


def test_a_task_is_left_out_if_its_goal_names_a_captcha(folder, monkeypatch):
    monkeypatch.setattr(sessions.captchas, "named", lambda goal: True)
    assert folder()[1] == {"chosen": 2, "left out: there is a captcha, or nobody has looked for one": 2}


def test_a_task_that_looks_like_the_exam_is_passed_over(folder):
    exam, _ = folder("exam", count=1)
    assert folder("train", apart=[exam], alike=0.9)[1]["left out: the goal is in a list that has to stay apart"] == 1


def test_an_empty_first_screen_may_be_in_the_exam_but_the_step_on_it_is_not_learned(folder, tmp_path):
    exam, _ = folder("exam", count=1)
    begins = next(read(exam)).sources[0].item
    other = {"one": "two", "two": "one"}[begins]
    rows = {row["name"]: row for row in sessions.listed(tmp_path / "out" / "screens.jsonl")}
    sessions.save_rows(tmp_path / "empty.jsonl", [{"id": other}])

    def train(shared, **limits):
        same = {f"{other}-{number}.png": {"pixels": rows[f"{begins}-0.png"]["pixels"]} for number in shared}
        sessions.save_rows(tmp_path / "out" / "screens.jsonl", [row | same.get(name, {}) for name, row in rows.items()])
        return folder("train", apart=[exam], **limits)

    assert train([0])[1]["sessions"] == train([0, 1], empty=tmp_path / "empty.jsonl")[1]["sessions"] == 0
    path, counts = train([0], empty=tmp_path / "empty.jsonl")
    made = next(read(path))
    assert counts["sessions"] == counts["first screen not learned"] == 1 and "empty first screen" in made.info
    learned = [unit.learn for unit in made.units if unit.reply.action]
    assert not learned[0] and all(learned[1:]) and len(learned) > 1


def test_nobody_waits_in_a_wrong_place(codec):
    task = whole(click(), {"kind": "wait"}, click(0.1, 0.1))
    units = timeline(task, screens(task), 0, codec, None, None, {0, 1})
    assert [bool(unit.reply.action) for unit in units[:2]] == [True, True] and units[1].screen == "screens/2.webp"


def test_a_wrong_place_is_not_learned_and_left_as_soon_as_it_is_there(folder, tmp_path):
    (tmp_path / "turns.tsv").write_text("id\tstep\twhat\none\t0\twrong\none\t1\twrong\none\t2\tback\ntwo\t0\tunsure\n")
    made = {session.id: session for session in read(folder("turns", turns=tmp_path / "turns.tsv")[0])}
    acts = [(number, unit) for number, unit in enumerate(made["one"].units) if unit.reply.action]
    assert [(unit.learn, unit.info.get("detour", False)) for _, unit in acts] == [(False, True), (False, True), (True, False)]
    assert all(unit.screen and unit.result and before + 1 == number for (before, _), (number, unit) in zip(acts, acts[1:]))
    assert [unit.learn for unit in made["two"].units if unit.reply.action][:2] == [False, True]
    assert not any("detour" in unit.info for unit in made["two"].units)


def test_similar_screens_are_found(tmp_path):
    (tmp_path / "screens").mkdir()
    for name, corners in {"a": (100, 400, 700), "b": (100, 400, 705), "c": (250, 550, 850)}.items():
        picture = np.zeros((540, 960), np.uint8)
        for corner in corners:
            picture[corner // 3 : corner // 3 + 60, corner : corner + 80] = 200
        Image.fromarray(picture).save(tmp_path / "screens" / f"{name}.webp", lossless=True)
    found = sessions.closest(tmp_path, ["b.png", "c.png"], ["a.png"], 1)
    assert found["b.png"] > 0.8 > 0.3 > found["c.png"]


def test_sessions_that_are_too_long_are_counted_but_not_written(folder):
    path, counts = folder(longest=1)
    assert counts["left out: too long"] == 2 and not list(read(path))


@pytest.mark.parametrize(("thought", "action", "wrong"), [
    ("Click the OK button.", click(), None),
    ("Click the 55 ratings link.", click(), None),
    ("", click(), "empty"),
    ("Click the button in the red circle.", click(), "marks"),
    ("Click the button at 280 pixels.", click(), "number"),
    ("Click the slider.", {"kind": "drag", "from": [0, 0], "to": [1, 1], "button": "left"}, "drag"),
    ("The file is saved.", FINISH, "so the task is done"),
    ("Click the button that closes the window with all of the settings in it.", click(), "too long"),
])
def test_faults_of_a_thought(thought, action, wrong, codec):
    found = thoughts.fault(thought, action, 60, "55 ratings", codec)
    assert found is None if wrong is None else wrong in found


def test_a_faulty_thought_is_asked_for_again(monkeypatch, codec):
    task, asked = whole(click()), []
    monkeypatch.setattr(thoughts, "THOUGHT", 60)
    monkeypatch.setattr(thoughts, "pictures", lambda folder, step, other: [other])

    def ask(url, images, text, shape, temperature, reason, priority):
        assert priority == 7
        asked.append((images, text))
        said = ["Click the red ring.", "Click the OK button.", "The page is open, so the task is done."][len(asked) - 1]
        return [{"label": "OK", "aim": "a button", "thought": said}]

    monkeypatch.setattr(open_model, "ask", ask)
    rows = thoughts.think("", None, task, codec, after=True, reason=0, priority=7)
    assert [(row["thought"], row["tries"], row["fault"]) for row in rows] == [("Click the OK button.", 2, None), ("The page is open, so the task is done.", 1, None)]
    assert "Don't write \"Click the red ring.\"" in asked[1][1] and "1. Click the OK button. (click)" in asked[2][1]
    assert [images for images, _ in asked] == [["t-1.png"], ["t-1.png"], ["t-0.png"]]


def test_the_ring_is_drawn_around_the_place():
    image = thoughts.marked(Image.new("RGB", (800, 400), "white"), [(0.25, 0.5)], 400, 20)
    assert image.size == (400, 200) and image.getpixel((100, 100)) == (255, 255, 255)
    assert image.getpixel((120, 100))[0] > 200 > image.getpixel((120, 100))[1]
    part, inside = thoughts.near(Image.new("RGB", (1000, 500)), [(0.99, 0.01)])
    assert part.size[0] == 240 and 0.9 < inside[0][0] < 1 and 0 < inside[0][1] < 0.1


@pytest.mark.parametrize(("text", "answer", "want"), [
    ("Open the settings", {}, []),
    ("Play a song by Adele", {"known": ["Adele"]}, []),
    ("Write to Cindy", {"people": ["Cindy"]}, ["people"]),
    ("Write to Cindy", {"people": ["Bob"]}, []),
    ("Write to Cindy", {"names": [{"name": "Cindy", "kind": "ordinary"}]}, ["people"]),
    ("Play a song by Adele", {"names": [{"name": "Adele", "kind": "famous"}]}, []),
    ("Send it to a" + "@b.org", {}, ["emails"]),
    ("Call 555-123-4567", {}, ["phones"]),
    ("Remind me on 2024-11-14", {}, []),
])
def test_personal_details(text, answer, want, monkeypatch):
    monkeypatch.setattr(open_model, "ask", lambda *_, **__: [dict.fromkeys((*personal.KINDS, "names"), []) | answer])
    assert personal.details("", {"goal": text, "typed": []}, 0) == want


def test_an_answer_that_breaks_off_is_left_out(monkeypatch):
    sent = []

    class Reply(io.BytesIO):
        pass

    def urlopen(request, timeout):
        sent.append(json.loads(request.data))
        return Reply(json.dumps({"choices": [{"message": {"content": text}} for text in ('{"a": 1}', '{"a": ', None)]}).encode())

    monkeypatch.setattr(open_model.urllib.request, "urlopen", urlopen)
    assert open_model.ask("http://x", [Image.new("RGB", (2, 2))], "What?", {}, count=3, reason=50) == [{"a": 1}]
    assert sent[0]["thinking_token_budget"] == 50 and sent[0]["max_tokens"] == 250 and sent[0]["chat_template_kwargs"] == {"enable_thinking": True}
