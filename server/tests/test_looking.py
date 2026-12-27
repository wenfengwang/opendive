import json
import shutil
from functools import partial
from types import SimpleNamespace

import numpy as np
import pytest
from closed_loop.tasks import Click, Scroll
from desktops.voice import RATE, Clip
from sd_server.native.format import Codec, Settings
from test_native_format import ByteTokenizer
from test_task_maker import world  # noqa: F401

from desktop_sessions import looking, record
from desktop_sessions.__main__ import good
from desktop_sessions.asking import Talker
from desktop_sessions.looking import AT_ONCE, FOUND, PLACES, Place, look_task, next_look
from desktop_sessions.made import made_task
from task_maker.absent import take_out
from task_maker.asks import wish
from task_maker.operations import OPERATIONS
from task_maker.play import play
from task_maker.tasks import merged
from task_maker.world import World

LISTS = {"first": ["a.1", "a.2", "a.3"], "second": ["b.1"]}


@pytest.fixture(autouse=True)
def lists(monkeypatch):
    """Two lists to look through. The first one doesn't fit on the screen."""
    way = lambda w, o, name: None if o.state["mail"]["list"] == name else [Click((f"open.{name}",))]
    monkeypatch.setitem(PLACES, "list", Place("mail", way, lambda w, o, name: LISTS[name], "the.list"))


def seen_as(name, shown, app="mail", loading=False, covered=()):
    return SimpleNamespace(state={"os": {"active": app, "loading": False, "blockers": [{"id": "note", "modal": False, "dismiss": ["os.close"]}] * bool(covered), "covered": [*covered]}, app: {"list": name, "loading": loading}}, rects={each: (0, 0, 10, 10) for each in (*shown, "the.list", "os.app_mail")}, vt=0, t=0)


def test_it_goes_through_every_list_until_all_of_it_has_been_in_view():
    seen, toward, places = set(), [], [["list", "first"], ["list", "second"]]
    look = lambda *given, **more: next_look(None, places, seen, toward, seen_as(*given, **more))
    assert look("second", ["b.1"], app="chat") and look("second", [], loading=True) == []
    assert look("second", ["b.1"]) == [Click(("open.first",))] and toward == [0]
    down = look("first", ["a.1", "a.2"])
    assert any(isinstance(step, Scroll) and step.sign == looking.scroll(seen_as("first", []), "the.list", 1)[-1].sign for step in down)
    # What has been in view once need not be there again.
    assert look("first", ["a.2", "a.3"]) == [Click(("open.second",))] and toward == [1]
    assert look("second", ["b.1"]) == [] and {0, 1} <= seen


def test_what_comes_in_at_the_top_of_a_scrolled_list_does_not_count(monkeypatch):
    seen, step = set(), lambda shown: next_look(None, [["list", "first"]], seen, [], seen_as("first", shown))
    assert step(["a.1", "a.2"])
    monkeypatch.setitem(LISTS, "first", ["a.0", *LISTS["first"]])
    assert step(["a.2", "a.3"]) == [] and 0 in seen


def test_what_a_banner_covers_is_not_looked_for_further_down():
    o = seen_as("first", ["a.1", "a.2", "os.close"], covered=["a.3"])
    step = lambda o: next_look(None, [["list", "first"]], set(), [], o)
    assert step(o) == [Click(("a.3",))] and looking.guarded(step)(o) == [Click(("os.close",))]


def row(w, **more):
    mail = next(iter(w.mails))
    change = wish("mail_open", mail=mail) | {"route": "list"}
    return {"id": "a", "contents": w.name, "lang": w.lang, "apps": ["mail"], "start": {"app": "mail"}, "changes": [change], "goal": merged(w, [change]), "request": "Open it",
            "looks": {"places": [["list", "first"], ["list", "second"]], "target": ["b.1"]}} | more


@pytest.fixture
def worlds(world, monkeypatch):  # noqa: F811
    (world.folder / "facts.json").write_text(json.dumps({}), encoding="utf-8")
    monkeypatch.setattr(looking, "guarded", lambda steps: steps)
    return world


def test_once_the_thing_is_in_view_the_usual_steps_go_on(worlds, monkeypatch):
    usual = [Click(("the.mail",))]
    monkeypatch.setattr(looking, "build", lambda row, worlds: SimpleNamespace(spec="en", app=None, done=lambda o: False, next_actions=lambda o: usual))
    task = look_task(row(worlds), worlds.folder.parent)
    assert task.next_actions(seen_as("first", LISTS["first"])) == [Click(("open.second",))] and task.toward == [1]
    assert task.next_actions(seen_as("second", ["b.1"])) == usual and FOUND in task.seen and AT_ONCE not in task.seen and not task.toward
    assert look_task(row(worlds), worlds.folder.parent).next_actions(seen_as("second", ["b.1"])) == usual
    at_once = look_task(row(worlds), worlds.folder.parent)
    at_once.next_actions(seen_as("second", ["b.1"]))
    assert AT_ONCE in at_once.seen


def test_what_is_not_there_is_certain_only_after_the_last_list(worlds, monkeypatch):
    monkeypatch.setattr(looking, "build", lambda row, worlds: SimpleNamespace(spec="en", app=None, done=lambda o: o.state["mail"].get("changed") is None, next_actions=lambda o: []))
    asks = {"what": "cannot", "names": "", "apart": [], "places": [], "others": [], "broken off": False, "question": "It isn't there."}
    # Without the thing, the element that would show it can show something else.
    named_the_same = look_task(row(worlds, changes=[], goal={}, looks={"places": [["list", "first"]], "target": ["a.1"]}, asks=asks), worlds.folder.parent)
    named_the_same.next_actions(seen_as("first", LISTS["first"]))
    assert not named_the_same.seen & {FOUND, AT_ONCE}
    task = made_task(row(worlds, changes=[], goal={}, lines=[], asks=asks), worlds.folder.parent, False).parts[0]
    first, second = seen_as("first", LISTS["first"]), seen_as("second", ["b.2"])
    LISTS["second"] = ["b.2"]
    try:
        for obs, over in ((first, False), (second, True)):
            task.next_actions(obs)
            assert task.done(obs) == over
        second.state["mail"]["changed"] = "a mail"
        assert not task.done(second)
    finally:
        LISTS["second"] = ["b.1"]


def test_the_way_from_a_search_to_a_week_goes_through_the_menu():
    at = lambda **more: SimpleNamespace(state={"calendar": {"view": "search", "week": "2026-09-21", "anchor": "2026-09-21", "editor": None, "menu": None} | more}, rects={}, vt=0)
    week = lambda o: PLACES["calendar.week"].way(None, o, "2026-09-28")
    assert week(at())[0] == Click(("calendar.view_btn",)) and week(at(menu="view_menu")) == [Click(("calendar.view_week",))]
    assert week(at(view="week", menu="view_menu")) == week(at(menu="event_menu")) != week(at(view="week"))
    assert week(at(view="week", week="2026-09-28")) is None


def test_only_a_task_that_cannot_be_done_may_be_given_up():
    done = {"done": True, "ended": "finish", "lines": ["Open it"], "given up": 0}
    given_up = done | {"cannot": True, "given up": 1}
    assert good(done) and not good(done | {"given up": 1}) and not good(done | {"at once": True})
    assert good(given_up | {"ended": "impossible"}) and not good(given_up)
    assert good(given_up | {"lines": ["Open it", "Then open that"]}) and not good(given_up | {"ended": "impossible", "given up": 2})


@pytest.mark.container
def test_the_same_request_with_and_without_the_mail_on_a_real_desktop(world, tmp_path):  # noqa: F811
    codec, worlds = Codec(ByteTokenizer(), Settings(max_output=400, max_speech=100)), tmp_path / "worlds"
    shutil.copytree(world.folder, worlds / world.name)
    w = World(worlds / world.name)
    mail = next(i for i, m in w.mails.items() if m["folder"] == "archive")
    change = wish("mail_open", mail=mail) | {"route": OPERATIONS["mail_open"].routes(w, mail=mail)[0]}
    looks = {"places": [["mail.folder", "inbox"], ["mail.folder", "archive"]], "target": [f"mail.row_{mail}"]}
    there = {"id": "there", "contents": w.name, "lang": w.lang, "apps": ["mail"], "start": {"apps": "mail,calendar,chat,shop,sheet,settings,photos", "app": "chat", "cookie": "0"}, "changes": [change], "goal": merged(w, [change]), "request": "Open it.", "looks": looks}
    assert play(there, worlds, None)["problem"] == ""
    asks = {"what": "cannot", "names": "", "apart": [], "places": [], "others": [], "broken off": False, "question": w.say("It isn't in the inbox or the archive.", "收件箱和归档里都没有。")}
    gone = there | {"id": "gone", "contents": take_out(w.folder, ("mail", mail)).name, "changes": [], "goal": {}, "lines": [], "asks": asks}
    clip = Clip(np.zeros(RATE, np.float32), ({"t": 0.2, "end": 0.8, "text": "Open"},))
    first, second = (record.record(made_task(row, worlds, False), tmp_path / row["id"], {row["request"]: clip}, codec, seed=1, quiet=True, worker=partial(Talker, asks=row.get("asks"))) for row in (there, gone))
    to = lambda run: [note["target"] for note in run["notes"].values() if "target" in note]
    assert good(first) and first["says"] == [] and to(first)[-1] == f"mail.row_{mail}"
    assert good(second | {"cannot": True}) and [say["text"] for say in second["says"]] == [asks["question"]]
    way = to(second)
    assert (way[0], {*way[1:-1]}, way[-1]) == ("os.app_mail", {"mail.list"}, "mail.folder_archive")
