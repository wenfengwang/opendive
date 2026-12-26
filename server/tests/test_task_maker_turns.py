import random

import pytest
from test_task_maker import LIGHT, MUTE, VALUES, task, untouched, world  # noqa: F401

from closed_loop.tasks import Click, Key, Obs, Release  # noqa: E402
from task_maker.operations import OPERATIONS  # noqa: E402
from task_maker.tasks import after, ignored, merged, put_back, step, then, unfinished, went_on, wrong  # noqa: E402
from task_pool.check import fits  # noqa: E402

VOLUME = {"op": "setting", "args": {"name": "volume", "value": "20"}, "route": "side"}


def change(w, op, args) -> dict:
    return {"op": op, "args": args, "route": OPERATIONS[op].routes(w, **args)[0]}


def say(w, first, kind, *changes, acts=0, **more) -> dict:
    """A task in which the user speaks again, and wants these changes from then on."""
    return {"kind": kind, "when": {"acts": acts}, "changes": [*changes], "goal": merged(w, [*changes]), "done": [], **more}


@pytest.mark.parametrize("stays", [False, True])
def test_after_the_line_only_the_new_wish_counts(world, stays):
    row = task(world, MUTE)
    light = change(world, *LIGHT)
    row["lines"] = [{"text": "x"} | say(world, row, "switch", light) | ({"stays": True} if stays else {})]
    start = untouched(world, row["goal"] | {"set": row["goal"]["set"] | row["lines"][0]["goal"]["set"]})
    second = then(row, 1)
    both = after(light_goal := row["lines"][0]["goal"], after(row["goal"], start))
    assert then(row, 0) is row and second["request"] == "x"
    assert wrong(second["goal"], start, after(light_goal, start), second["spare"]) == []
    assert bool(wrong(second["goal"], start, both, second["spare"])) != stays
    assert wrong(second["goal"], start, after(row["goal"], start), second["spare"]) and ignored(row, start) == []


def test_a_check_that_does_not_need_the_line_is_reported(world):
    row = task(world, MUTE)
    row["lines"] = [{"text": "x"} | say(world, row, "cancel", *row["changes"])]
    assert ignored(row, untouched(world, row["goal"])) == ["the check accepts that line 1 was not heard"]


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
    start = {"settings.mute": False, "settings.appearance": "light"}
    page = lambda **values: Obs({"os": {"active": "settings"}, "settings": {"values": {"mute": False, "appearance": "light"} | values, "page": "sound", "sub": None, "menu": None, "search": "", "sliding": None, "pw": None, "update": {"state": "idle"}}},
                                {"settings.sw_mute": (0, 0, 9, 9), "settings.nav_appearance": (0, 0, 9, 9)}, 0.0, 0.0)
    assert step(world, then(row, 1), start, page(mute=True)) == [Click(("settings.sw_mute",))]
    assert step(world, then(row, 1), start, page()) != [Click(("settings.sw_mute",))]
    assert step(world, then(row, 1), start, page(appearance="dark")) == []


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


def test_a_slider_may_pass_the_old_value(world):
    row = task(world, ("setting", {"name": "volume", "value": "40"}))
    row["lines"] = [{"text": "x"} | say(world, row, "correct", VOLUME)]
    seen = [(0.0, {"settings.volume": 60}), (2.0, {"settings.volume": 41}), (3.0, {"settings.volume": 20})]
    assert went_on(row, 1, {"settings.volume": 60}, seen) == []
    row["lines"] = [{"text": "x"} | say(world, row, "cancel")]
    assert went_on(row, 1, {"settings.volume": 60}, seen)
