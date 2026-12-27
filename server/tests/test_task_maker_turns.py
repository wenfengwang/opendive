import json
import random
import shutil
from datetime import timedelta
from functools import reduce
from itertools import product

import pytest
from test_task_maker import LIGHT, MUTE, VALUES, Fake, run, task, untouched, world  # noqa: F401

from closed_loop.tasks import Click, Key, Obs, Release  # noqa: E402
from sd_server.eventlog import Episode  # noqa: E402
from task_maker import keep, spoken, turns  # noqa: E402
from task_maker.contents import Bad  # noqa: E402
from task_maker.exam import exam, judge, known  # noqa: E402
from task_maker.operations import OPERATIONS  # noqa: E402
from task_maker.tasks import after, ignored, merged, put_back, step, then, unfinished, went_on, wrong  # noqa: E402
from task_pool.check import fits  # noqa: E402
from task_pool.facts import facts  # noqa: E402

VOLUME = {"op": "setting", "args": {"name": "volume", "value": "20"}, "route": "side"}
LATER = {"en": "Leave it, no need to make it quiet", "zh": "算了，静音不用弄了"}


def change(w, op, args) -> dict:
    return {"op": op, "args": args, "route": OPERATIONS[op].routes(w, **args)[0]}


def say(w, first, kind, *changes, acts=0, **more) -> dict:
    """A task in which the user speaks again, and wants these changes from then on."""
    return {"kind": kind, "when": {"acts": acts}, "changes": [*changes], "goal": merged(w, [*changes]), "done": [], **more}


@pytest.mark.parametrize("stays, done", [(False, [0]), (True, [0]), (True, [])])
def test_after_the_line_only_the_new_wish_counts(world, stays, done):
    row = task(world, MUTE)
    light = change(world, *LIGHT)
    row["lines"] = [{"text": "x"} | say(world, row, "switch", light) | {"when": {"acts": 1, "done": done}} | ({"stays": True} if stays else {})]
    start = untouched(world, row["goal"] | {"set": row["goal"]["set"] | row["lines"][0]["goal"]["set"]})
    second = then(world, row, 1)
    both = after(light_goal := row["lines"][0]["goal"], after(row["goal"], start))
    assert then(world, row, 0) is row and second["request"] == "x"
    assert wrong(second["goal"], start, after(light_goal, start), second["spare"]) == []
    # What was finished only after the user had begun to speak has to go as well.
    assert bool(wrong(second["goal"], start, both, second["spare"])) != (stays and done == [0])
    assert wrong(second["goal"], start, after(row["goal"], start), second["spare"]) and ignored(row, world, start) == []


def test_the_numbers_of_a_later_line_count_in_what_was_wanted_until_then(world):
    row = task(world, MUTE, LIGHT)
    volume, wifi = VOLUME, change(world, "setting", {"name": "wifi", "value": "False"})
    lines = [say(world, row, "switch", volume, stays=True), say(world, row, "switch", wifi, stays=True)]
    row["lines"] = [line | {"text": text, "when": {"acts": 1, "done": [0]}} for line, text in zip(lines, "xy")]
    goals = [merged(world, [c]) for c in (*row["changes"], volume, wifi)]
    start = untouched(world, merged(world, [*row["changes"], volume, wifi]))
    third = then(world, row, 2)
    problems = lambda *some: wrong(third["goal"], start, reduce(lambda now, i: after(goals[i], now), some, start), third["spare"])
    # The volume was in place when the last line came, and the sound was off when the first one did. The appearance was still to come.
    assert third["request"] == "y" and problems(3) == problems(3, 2) == problems(3, 0) == problems(3, 0, 2) == []
    assert problems(3, 1) and problems(0, 2)


def test_a_check_that_does_not_need_the_line_is_reported(world):
    row = task(world, MUTE)
    row["lines"] = [{"text": "x"} | say(world, row, "cancel", *row["changes"])]
    assert ignored(row, world, untouched(world, row["goal"])) == ["the check accepts that line 1 was not heard"]


def on_the_page(cue=0, overdue=False, **values) -> Obs:
    return Obs({"os": {"active": "settings"}, "cue": cue, "overdue": overdue, "settings": {"values": {"mute": False, "appearance": "light", "volume": 5} | values, "page": "sound", "sub": None, "menu": None, "search": "", "sliding": None, "pw": None, "update": {"state": "idle"}}},
               {"settings.sw_mute": (0, 0, 9, 9), "settings.nav_appearance": (0, 0, 9, 9)}, 0.0, 0.0)


def settings(values: dict, name: str = "settings") -> dict:
    return {k: v for n, value in values.items() for k, v in (settings(value, f"{name}.{n}") if isinstance(value, dict) else {f"{name}.{n}": value}).items()}


def test_everything_that_can_be_undone_has_a_way_back(world):
    ways = set()
    for name, op in OPERATIONS.items():
        for args in random.Random(name).sample(choices := op.choices(world), min(8, len(choices))):
            start = settings(VALUES) | {f"shop.saved.{p}": True for p in world.saved} | {f"shop.cart.{p}": n for p, n in world.cart.items()}
            if name == "cell":
                start |= {f"sheet.{args['sheet']}.{args['cell']}": world.sheets[args["sheet"]].get(args["cell"])}
            for fact in op.goal(world, **args).get("set", {}):
                if ".view." in fact or not (back := put_back(world, fact, start)):
                    continue
                ways.add(name)
                got, old = OPERATIONS[back["op"]].goal(world, **back["args"]).get("set", {}).get(fact), start.get(fact)
                assert name == "cell" or fits(got, old) or not got and not old, (name, args, fact, back)
    assert {"mail_move", "mail_label", "calendar_shown", "event_title", "event_notes", "cart", "saved_for_later", "cell", "setting"} <= ways


def test_what_nobody_wants_any_more_is_put_back_before_the_rest_is_done(world):
    row = task(world, MUTE, LIGHT)
    row["lines"] = [{"text": "x"} | say(world, row, "drop", row["changes"][1])]
    start = facts(on_the_page().state)
    page = on_the_page
    assert step(world, then(world, row, 1), start, page(mute=True)) == [Click(("settings.sw_mute",))]
    assert step(world, then(world, row, 1), start, page()) != [Click(("settings.sw_mute",))]
    assert step(world, then(world, row, 1), start, page(appearance="dark")) == []


def test_an_open_menu_is_only_used_for_the_right_mail(world):
    ids = [m["id"] for m in world.mails.values() if m["folder"] == "inbox"][:3]
    label = next(iter(world.labels))
    page = lambda view, opened, ticked: Obs({"os": {"active": "mail"}, "mail": {"view": view, "open": opened, "sel": ticked, "menu": "label_menu", "loading": False, "msgs": {m: {"l": [], "f": "inbox"} for m in ids}}}, {}, 0.0, 0.0)
    move = lambda route, page: OPERATIONS["mail_label"].step(world, page, route, ids[:2], label, True)
    assert move("tick", page("list", None, ids[:2])) == move("open", page("msg", ids[0], [])) == [Click((f"mail.lab_{label}",))]
    assert move("tick", page("list", None, ids[1:])) == move("open", page("msg", ids[2], ids[:2])) == [Key(("escape",))]


def test_what_is_half_written_is_closed():
    page = lambda **s: Obs({"os": {"active": "sheet"}, "sheet": {"sel": "B2", "selRow": None, "selCol": None, "editing": False, "editText": None, "barText": "12", "sheet": "A", "title": "t", "titleText": "t", "tabText": None, "tabEdit": None} | s}, {}, 0.0, 0.0)
    assert unfinished(page(editing=True, editText="1")) == [Key(("escape",))]
    drag = lambda over: Obs({"os": {"active": "photos"}, "photos": {"drag": {"over": over}}}, {}, 0.0, 0.0)
    assert unfinished(drag(None)) == [Release()] and unfinished(drag("al1")) != [Release()]


@pytest.mark.parametrize("seconds, before, now, late", [
    (0.8, {}, {"settings.mute": True}, False),
    (1.4, {}, {"settings.mute": True}, True),
    (9.0, {"settings.mute": True}, {"settings.mute": True}, False),
    (9.0, {}, {"settings.appearance": "dark"}, False),
    (9.0, {}, {"calendar.new": [{"title": "Lunch", "when": "2026-12-20 12:00-13:00"}]}, True),
    (9.0, {}, {"calendar.draft.title": "Lun"}, True),
    (9.0, {}, {"calendar.draft.title": "L"}, False),
    (9.0, {"calendar.draft.title": "Lunch"}, {"calendar.draft.title": "Lun"}, False),
])
def test_the_old_wish_is_left_alone_after_a_second(world, seconds, before, now, late):
    event = lambda title: ("event_new", {"title": title, "date": "2026-12-20", "start": "12:00", "end": "13:00"})
    row = task(world, MUTE, event("Lunch"))
    row["lines"] = [{"text": "x"} | say(world, row, "switch", change(world, *LIGHT), change(world, *event("Library")))]
    assert bool(went_on(row, 1, {}, [(0.0, before), (seconds, now)])) == late


def test_the_way_to_the_new_wish_is_not_the_old_one(world):
    cell = lambda value: ("cell", {"sheet": next(iter(world.sheets)), "cell": "C9", "value": value})
    row = task(world, cell("101"))
    row["lines"] = [{"text": "x"} | say(world, row, "cancel")]
    name = next(iter(row["goal"]["set"]))
    elsewhere = {name.replace("C9", "D4"): 1100}
    typing = lambda text, start: bool(went_on(row, 1, elsewhere | start, [(0.0, {}), (2.0, {"sheet.draft.cell": text})]))
    assert [typing("1", {name: 95}), typing("101", {name: 95}), typing("1", {name: 110}), typing("1", {})] == [True, True, False, True]
    looks = OPERATIONS["shop_look"].choices(world)
    row = task(world, ("shop_look", looks[0]))
    found = [(0.0, {}), (2.0, row["goal"]["set"])]
    for later, late in (([change(world, "shop_look", looks[-1])], False), ([change(world, *MUTE)], True)):
        row["lines"] = [{"text": "x"} | say(world, row, "switch", *later)]
        assert bool(went_on(row, 1, {}, found)) == late


def test_a_slider_may_pass_the_old_value(world):
    row = task(world, ("setting", {"name": "volume", "value": "40"}))
    row["lines"] = [{"text": "x"} | say(world, row, "correct", VOLUME)]
    seen = [(0.0, {"settings.volume": 60}), (2.0, {"settings.volume": 41}), (3.0, {"settings.volume": 20})]
    assert went_on(row, 1, {"settings.volume": 60}, seen) == []
    row["lines"] = [{"text": "x"} | say(world, row, "cancel")]
    assert went_on(row, 1, {"settings.volume": 60}, seen)


@pytest.fixture
def said_later(world, tmp_path):
    """Makes the task to mute the sound and set the look to dark, in which the user speaks again."""
    shutil.copytree(world.folder, tmp_path / "worlds" / "a")
    (tmp_path / "worlds" / "a" / "facts.json").write_text(json.dumps(facts(on_the_page().state)))

    def make(kind, acts, done, *wanted) -> tuple:
        row = task(world, MUTE, LIGHT) | {"contents": "a", "lang": world.lang, "start": {"apps": "settings", "app": "settings"}, "request": "x"}
        row["lines"] = [{"text": "y"} | say(world, row, kind, *(row["changes"][i] for i in wanted)) | {"when": {"acts": acts, "done": done}}]
        return row, tmp_path / "worlds"

    return make


def test_the_line_comes_once_the_same_part_is_done(said_later):
    t = exam(*said_later("drop", 2, [0], 1))
    muted, dark = {"mute": True}, {"appearance": "dark"}
    assert t.cue == "y" and [bool(t.cue_when(on_the_page(**x))) for x in ({}, dark, muted, {"overdue": True})] == [False, False, True, True]
    assert [t.done(on_the_page(**x)) for x in (dark, {"cue": 1} | dark, {"cue": 1} | dark | muted)] == [False, True, False]
    assert t.next_actions(on_the_page(cue=1, **muted)) == [Click(("settings.sw_mute",))]
    begun = exam(*said_later("cancel", 1, []))
    assert [begun.cue_when(on_the_page(**x)) for x in ({}, {}, dark)] == [False, False, True]
    assert exam(*said_later("cancel", 0, [])).cue_when is None


@pytest.mark.parametrize("seen, verdict", [
    ([(3, {"mute": True}), (5.5, {}), (7, {"appearance": "dark"})], {"moment": "planned", "right": True, "passed": True}),
    ([(3, {"mute": True}), (7, {"appearance": "dark", "mute": True})], {"right": False, "left": 1, "missing": 0, "damage": 0}),
    ([(5.5, {"volume": 9}), (7, {"mute": True, "volume": 9})], {"moment": "overdue", "right": False, "missing": 1, "left": 1, "damage": 1, "went_on": 1}),
    ([(3, {"appearance": "dark"})], {"moment": "overdue", "right": True, "nothing_left": True, "passed": False}),
    ([(3, {"mute": True}), (5.5, {}), (7, {"appearance": "dark"}), (8, {"appearance": "dark", "mute": True}), (9, {"appearance": "dark"})], {"right": True, "went_on": 1, "passed": False}),
])
def test_the_verdict_comes_from_the_log(said_later, seen, verdict):
    event = lambda name, t, **fields: {"event": name, "t": t, **fields}
    words = [event("user.word", 0.0, end=1.0, line="1", text="x"), event("user.word", 4.0, end=5.0, line="2", text="y")]
    log = lambda *states: Episode({}, [event("state", t, value=on_the_page(**values).state) for t, values in ((0, {}), *states)])
    got = judge(*said_later("drop", 2, [0], 1), Episode({}, words + log(*seen).events))
    assert {k: len(got[k]) if isinstance(got[k], list) else got[k] for k in verdict} == verdict
    assert judge(*said_later("drop", 2, [0], 1), log(*seen))["moment"] is None


def test_the_old_wish_ends_with_the_word_that_tells():
    words = lambda *some: [{"text": text, "end": float(i)} for i, text in enumerate(some)]
    line = {"text": "Hold on, make it thirty-four.", "clear": "Hold on, make it thirty-four"}
    assert known(line | {"clear": "Hold on"}, words("Hold", "on,", "make")) == 1 and known(line, words("Hold", "on", "make", "it", "thirty", "four")) == 5
    assert known({"text": "哎，不对，是四十", "clear": "哎，不对"}, words(*"哎不对是四十")) == 2 and known({"text": "No."}, words("No")) == 0


def test_a_slip_changes_one_detail(world):
    count = 0
    for name, op in OPERATIONS.items():
        for args in random.Random(name).sample(choices := op.choices(world), min(6, len(choices))):
            c = change(world, name, args)
            for other in turns.slips(world, c, random.Random(1)):
                count += 1
                assert merged(world, [c]) != merged(world, [{"op": name, "args": other}]), (name, args, other)
                assert sum(other[k] != args[k] for k in args) == 1 or name == "event_new" or args.get("value", "").startswith("="), (name, args, other)
    assert count > 50
    whole = turns.slips(world, change(world, "event_new", {"title": "Tax return", "date": (world.today + timedelta(days=5)).isoformat(), "start": "", "end": ""}), random.Random(1))
    assert len(whole) > 2 and all(x["start"] == x["end"] == "" for x in whole)


def test_the_combinations_of_our_own_tests_are_kept_out(world):
    goods = [p for p, x in world.products.items() if not x["colors"] and not x["sizes"]]
    cart = [change(world, "cart", {"product": p, "color": "", "size": 0, "count": 1}) for p in goods[:3]]
    wifi, bluetooth, mute = (change(world, "setting", {"name": n, "value": v}) for n, v in (("wifi", "False"), ("bluetooth", "False"), ("mute", "True")))
    dark, more = change(world, *LIGHT), cart[0] | {"args": cart[0]["args"] | {"count": 3}}
    look = lambda sort: change(world, "shop_look", {"kind": "cable", "sort": sort, "filter": "", "brand": ""})
    kept_out = [("cancel", cart[:2], []), ("switch", cart[:2], [dark]), ("switch", [wifi, bluetooth], [dark]), ("switch", [wifi], [mute]), ("correct", cart[:1], cart[1:2]), ("switch", cart[:1], cart[1:2]), ("correct", [look("low")], [look("high")])]
    assert all(turns.ours(world, *x) for x in kept_out)
    assert not any(turns.ours(world, *x) for x in [("cancel", cart[:1], []), ("correct", cart[:1], [more]), ("switch", [wifi], [dark]), ("add", cart[:2], cart), ("drop", [wifi, dark], [dark])])


def played(row, *done, later=()) -> dict:
    """What the reference has done after each action, and after a line that comes in between."""
    acts = lambda some, heard: [{"acts": i + 1, "done": d, "heard": heard} for i, d in enumerate(some)]
    return {"id": row["id"], "problem": "", "actions": acts(done, 0) + acts(later[1:], 1), "lines": [{"done": d} for d in later[:1]]}


def test_the_line_comes_when_it_can_still_be_done(world):
    event = ("event_new", {"title": "Lunch", "date": "2026-12-20", "start": "12:00", "end": "13:00"})
    apps = {"start": {"apps": "calendar,settings,shop,sheet,mail"}}
    booked, muted = task(world, event) | apps, task(world, MUTE, LIGHT) | apps
    runs = {"booked": played(booked, [], [], [], [], [], [0]), "muted": played(muted, [], [0], [0], [0], [0, 1])}
    turner, seen = turns.Turner(world, 1), {}
    for _, (name, row), kind, moment in product(range(150), (("booked", booked), ("muted", muted)), turns.KINDS, turns.MOMENTS):
        if line := turner.line(row, runs[name], kind, moment, [row["goal"]]):
            assert line["goal"] == merged(world, line["changes"]) != row["goal"]
            seen.setdefault((name, kind, moment), []).append(line)
    acts = {k: {line["when"]["acts"] for line in lines} for k, lines in seen.items()}
    # A saved event cannot be taken back in a training task, so the line has to come well before it is saved.
    assert {moment for name, _, moment in seen if name == "booked"} == {"before"}
    assert acts["booked", "cancel", "before"] == acts["booked", "correct", "before"] == {0, 1, 2, 3} and acts["booked", "add", "before"] == {0, 1, 2, 3, 4, 5}
    # Nobody can see any more which look it had before, so that can only be changed again if the line says to what.
    assert acts["muted", "cancel", "back"] == {2} and acts["muted", "drop", "back"] == {2, 3, 4, 5}
    assert all(any(c["args"].get("name") == "appearance" for c in line["changes"]) for line in seen["muted", "switch", "back"] if line["when"]["acts"] == 5)
    assert acts["muted", "switch", "stays"] == {2} and all(line["stays"] and line["done"] == [0] for line in seen["muted", "switch", "stays"])
    assert ("muted", "cancel", "before") not in seen and acts["muted", "drop", "before"] == {0, 1, 2} and acts["muted", "add", "before"] == {0, 1, 2, 3, 4}


def test_somebody_may_change_their_mind_twice(world):
    row = task(world, MUTE, LIGHT) | {"id": "a", "lang": world.lang, "request": "x", "start": {"apps": "settings"}, "apps": ["settings"], "kinds": ["setting: mute"]}
    row["lines"] = [{"text": LATER[world.lang]} | say(world, row, "drop", row["changes"][1], acts=2)]
    run = played(row, [], [0], [0], later=([], [], [], [], [0]))
    assert turns.stages(run) == [set(), set(), {0}, {0}] and turns.stages(run, 1) == [set(), set(), set(), set(), {0}]
    assert keep.lines(row | {"lines": row["lines"] * 2}, run | {"lines": [{"done": [0]}]})["lines"][1]["when"] == {"acts": 2, "done": []}
    assert keep.lines(row | {"lines": [row["lines"][0], say(world, row, "cancel")]}, run | {"lines": [{"done": [0]}]})["lines"][1]["when"] == {"acts": 0, "done": [0]}
    found = [turns.pick(world, [row], {"a": run}, 1, seed) for seed in range(60)]
    lines = [line for some in found for _, line in some]
    # It does not come right after the line before, and never asks for what was wanted once already.
    assert len(lines) > 20 and all(1 <= line["when"]["acts"] <= 4 for line in lines) and not any(line["goal"] == row["goal"] for line in lines)
    assert {line["kind"] for line in lines} >= {"correct", "switch"} and all(line["done"] == ([0] if line["when"]["acts"] == 4 else []) for line in lines)
    assert turns.pick(world, [row | {"lines": [say(world, row, "cancel")]}], {"a": run}, 1, 1) == []
    here = turns.now(world, row)
    assert LATER[world.lang] in here["request"] and here["request"].startswith("x") and here["changes"] == row["changes"][1:] and here["gone"] == [turns.note(world, row["changes"][0], True)]
    cancel = say(world, here, "cancel", done=[0])
    assert here["gone"][0] in turns.far(world, here, cancel)
    done = turns.finished(world, row, cancel | {"when": {"acts": 4}}, "y")
    assert done["id"] == "a-cancel" and [x["text"] for x in done["lines"]] == [LATER[world.lang], "y"] and done["lines"][1]["when"] == {"acts": 4, "done": [0]}
    name = turns.once_more(world, here | {"gone": ["“Old Plan”"]}, cancel, "Never mind, leave the old plan too")
    assert name == "Old Plan" and not turns.once_more(world, here | {"gone": ["“Old Plan”"]}, cancel, "Never mind")


@pytest.mark.parametrize("kind, stays, done, answers, good", [
    ("drop", False, [0], ("back", "wanted"), True),
    ("drop", False, [0], ("stays", "wanted"), False),
    ("drop", False, [], ("off", "stays"), True),
    ("drop", False, [], ("wanted", "wanted"), False),
    ("drop", False, [0], ("back", "off"), False),
    ("drop", False, [0], ("back", "unclear"), False),
    ("switch", True, [0], ("stays", "off"), True),
    ("switch", True, [0], ("back", "off"), False),
    ("switch", False, [0], ("back", "off"), True),
    ("switch", False, [0], ("back", "other"), False),
    ("correct", False, [0], ("other", "wanted"), True),
])
def test_both_models_say_what_becomes_of_every_single_thing(world, kind, stays, done, answers, good):
    row = task(world, MUTE, LIGHT) | {"request": "x"}
    wifi = change(world, "setting", {"name": "wifi", "value": "False"})
    line = say(world, row, kind, *([] if kind == "switch" else row["changes"][1:]), *([] if kind == "drop" else [wifi]), done=done) | ({"stays": True} if stays else {})
    answer = {"wants": ""} | {f"thing_{i}": a for i, a in enumerate(answers, 1)}
    one, other = Fake(answer), Fake(answer)
    assert (turns.becomes(world, row, line, "y", one, other) is None) == good
    assert len(one.asked) == 1 and len(other.asked) == good and ("[finished]" in one.asked[0]) == bool(done)


def test_a_correction_does_not_only_add_something(world):
    args = next(a for a in OPERATIONS["mail_label"].choices(world) if len(a["mails"]) == 1 and a["on"])
    row = task(world, ("mail_label", args)) | {"start": {"apps": "mail"}}
    turner = turns.Turner(world, 1)
    found = [line["goal"]["set"] for _ in range(200) if (line := turner.line(row, played(row, [], [], [0]), "correct", "back", [row["goal"]]))]
    assert found and all(row["goal"]["set"].items() - goal.items() for goal in found)


def meant(means, *new, numbers=(), finished="unsaid", sounds="clear"):
    return {"sounds": sounds, "means": means, "numbers": [*numbers], "finished": finished, "new": [{"op": op, **args} for op, args in new]}


START = {"settings.mute": False, "settings.appearance": "light"}


@pytest.mark.parametrize("kind, wanted, done, answer, good", [
    ("drop", [LIGHT], [], meant("part", numbers=[1]), True),
    ("drop", [LIGHT], [0], meant("detail", ("setting", {"name": "mute", "value": "False"}), numbers=[1]), True),
    ("drop", [LIGHT], [], meant("nothing"), False),
    ("drop", [LIGHT], [], meant("part", numbers=[1], sounds="odd"), False),
    ("add", [MUTE, LIGHT, ("setting", {"name": "wifi", "value": "False"})], [], meant("more", ("setting", {"name": "wifi", "value": "False"}), numbers=[1]), True),
    ("cancel", [], [], meant("nothing"), True),
    ("cancel", [], [0], meant("nothing"), False),
    ("cancel", [], [0], meant("nothing", finished="undone"), True),
    ("switch", [("setting", {"name": "wifi", "value": "False"})], [0], meant("instead", ("setting", {"name": "wifi", "value": "False"}), finished="kept"), False),
])
def test_a_line_is_kept_if_the_reader_ends_up_with_the_same(world, kind, wanted, done, answer, good):
    row = task(world, MUTE, LIGHT) | {"request": "x"}
    line = say(world, row, kind, *(change(world, *c) for c in wanted), done=done)
    reader = Fake(answer)
    assert (turns.heard(world, START, row, line, LATER[world.lang], reader) is None) == good
    assert LATER[world.lang] in reader.asked[0] and '"name": "mute"' in reader.asked[0]


@pytest.mark.parametrize("finished, numbers, good", [("kept", [2], True), ("undone", [2], False), ("kept", [], False)])
def test_what_is_done_may_stay_only_if_the_user_says_so(world, finished, numbers, good):
    row, wifi = task(world, MUTE, LIGHT) | {"request": "x"}, ("setting", {"name": "wifi", "value": "False"})
    line = say(world, row, "switch", change(world, *wifi), done=[0], stays=True)
    assert (turns.heard(world, START, row, line, "x", Fake(meant("part", wifi, numbers=numbers, finished=finished))) is None) == good


def test_a_refused_line_is_written_again_with_the_reason(world):
    row = task(world, MUTE, LIGHT) | {"id": "a", "request": "x", "apps": ["settings"], "kinds": ["setting: mute"]}
    line = say(world, row, "drop", row["changes"][1])
    things = {"wants": "", "thing_1": "off", "thing_2": "wanted"}
    said = {"request": LATER[world.lang]}
    writer, reader = Fake(said, things, said, things), Fake(meant("nothing"), meant("part", numbers=[1]), things)
    done, tries = turns.finish(world, START, row, line, writer, reader)
    assert done["id"] == "a-drop" and done["request"] == "x" and len(tries) == 1 and "was understood as" in writer.asked[2]
    assert done["lines"] == [{"text": LATER[world.lang], "kind": "drop", "when": {"acts": 0, "done": []}, "goal": line["goal"], "changes": line["changes"]}]


def test_half_of_the_lines_that_take_something_back_begin_with_the_word_stop(world):
    words = {world.lang: {"stop": ["Stop it", "停一下"], "off": ["Never mind", "算了"]}}
    begins = [turns.first_words({"id": str(n), "lang": world.lang}, {"kind": "drop"}, words) for n in range(400)]
    assert 160 < sum(b in ("Stop it", "停一下") for b in begins) < 240 and 90 < begins.count("") < 150
    assert not any(turns.first_words({"id": str(n), "lang": world.lang}, {"kind": "add"}, words) for n in range(9)) and not turns.first_words({"id": "1"}, {"kind": "drop"}, None)
    row = task(world, MUTE, LIGHT) | {"request": "x", "id": "a"}
    line = say(world, row, "cancel")
    writer = Fake({"request": "Stop it, all of that"}, {"request": "Forget all of that"})
    if world.lang == "en":
        assert turns.written(world, row, line, writer, 0, [], "Stop it") == "Stop it, all of that" and "The first words are “Stop it”" in writer.asked[0]
        with pytest.raises(Bad):
            turns.written(world, row, line, writer, 0, [], "Stop it")


@pytest.mark.parametrize("kind, new, bad", [
    ("correct", ("setting", {"name": "volume", "value": "20"}), {"en": "Sorry, make it thirty percent", "zh": "不对，是百分之三十"}),
    ("switch", ("event_new", {"title": "Lunch", "date": "2026-12-20", "start": "12:00", "end": "13:00"}), {"en": "Forget that, move Lunch to Sunday, from twelve to one PM", "zh": "算了，把Lunch改到周日中午十二点到下午一点"}),
    ("cancel", None, {"en": " ".join(["never"] * 40), "zh": "不要了" * 30}),
    ("cancel", None, {"en": "Wait, cancel the last thing", "zh": "等一下，最后那个不要了"}),
    ("cancel", None, {"en": "No, start all over again", "zh": "不对，从头再来"}),
    ("cancel", None, {"en": "Never mind, the volume is fine", "zh": "算了，声音这样挺好"}),
    ("cancel", None, {"en": "The volume, please", "zh": "声音别改"}),
    ("cancel", None, {"en": "Cancel that, I meant the lamp", "zh": "停一下，然后把灯加进去"}),
    ("cancel", None, {"en": "Cancel that. Everything I said was right", "zh": "停，刚才说的是对的"}),
    ("switch", ("setting", {"name": "wifi", "value": "False"}), {"en": "Turn off the Wi-Fi", "zh": "把无线网关掉"}),
    ("switch", ("setting", {"name": "wifi", "value": "False"}), {"en": "Stop, first turn off the Wi-Fi", "zh": "停，先把无线网关掉"}),
    ("add", ("setting", {"name": "wifi", "value": "False"}), {"en": "Hold on, turn off the Wi-Fi too", "zh": "等等，把无线网也关掉"}),
    ("cancel", None, {"en": "Never mind, put it all back", "zh": "算了，都改回去吧"}),
])
def test_a_program_finds_what_is_wrong_with_a_line(world, kind, new, bad):
    row = task(world, ("setting", {"name": "volume", "value": "80"}), *([] if new else [LIGHT])) | {"request": "x"}
    line = say(world, row, kind, *([change(world, *new)] if new else []))
    with pytest.raises(Bad):
        turns.written(world, row, line, Fake({"request": bad[world.lang]}), 0, [])


@pytest.mark.parametrize("words, lang, found", [
    ("make it six hundred and eight, not five", "en", {"six hundred eight", "five"}),
    ("that one at a hundred percent", "en", {"one hundred"}),
    ("还是八十，周三两点，不是百分之百", "zh", {"八十", "一百"}),
])
def test_numbers_are_found_in_what_is_said(words, lang, found):
    assert spoken.numbers(words, lang) == found


def test_all_tasks_with_a_line_are_kept(tmp_path):
    rows = [{"id": f"a-{i}-drop", "contents": "en1", "lang": "en", "apps": [], "kinds": [], "start": {}, "changes": [], "goal": {}, "renamed": False, "request": "Mute it and open the calendar", "part": "1",
             "lines": [{"text": f"No, {'very ' * i}wrong", "kind": "drop", "when": {"acts": 1}}]} for i in range(5)]
    (tmp_path / "tasks.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    acts = [{"acts": 1, "done": [0], "heard": 0}, {"acts": 2, "done": [0, 1], "heard": 0}, {"acts": 3, "done": [1], "heard": 1}]
    runs = [{"actions": [a | b for a, b in zip(r["actions"], acts)]} | {k: v for k, v in r.items() if k != "actions"} for r in (run(r["id"], *["click"] * 3) for r in rows)]
    (tmp_path / "played.jsonl").write_text("".join(json.dumps(r) + "\n" for r in runs))
    keep.keep([tmp_path / "tasks.jsonl"], [tmp_path / "played.jsonl"], tmp_path / "out.jsonl", set())
    out = [json.loads(line) for line in (tmp_path / "out.jsonl").read_text().splitlines()]
    assert all(r["lines"][0]["when"] == {"acts": 1, "done": [0]} for r in out)
    assert len(out) == 5 and all(r.keys() == {*keep.FIELDS} - {"way"} and {s["item"] for s in r["sources"]} == {"en1", r["id"][:-5], r["id"]} for r in out)
