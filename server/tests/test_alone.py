import json
import random
import shutil
from collections import Counter
from types import SimpleNamespace

import numpy as np
import pytest
from closed_loop.apps import WebApp
from closed_loop.tasks import Click, Obs, Task
from desktops.voice import RATE, Clip
from PIL import Image
from sd_server import eventlog
from sd_server.native.format import Codec, Settings
from sd_server.native.session_file import check, read_audio, write
from task_maker.make import Picker
from task_pool.facts import facts
from test_native_format import ByteTokenizer
from test_task_maker import world  # noqa: F401

from desktop_sessions import alone, record
from desktop_sessions.__main__ import good
from desktop_sessions.convert import convert
from desktop_sessions.made import made_task

PHRASES = {lang: {app: ["{person}?"] for app in ("chat", "mail")} for lang in ("en", "zh")}
COUNTS = {"nobody": 8, "later": 14, "about": 6, "pairs": 6}
SOURCE = {"name": "Writer", "version": "1", "license": "MIT"}


def window(name, lang, app="any", looks=("dialog", "top", "corner"), **more):
    asks = [{"text": "Yes, please.", "want": 0, "good": True}, {"text": "Away with it.", "want": "gone", "good": True}]
    return {"id": name, "lang": lang, "sort": "window", "in": app, "looks": [*looks], "title": "For {person}", "text": "About {event}", "buttons": ["Yes", "Later", "No"],
            "closes": 2, "after": ["Fine.", "", ""], "requests": asks, "sources": [SOURCE], "fault": None} | more


@pytest.fixture
def pops(world):  # noqa: F811
    note = {"id": "note", "lang": world.lang, "sort": "note", "in": "calendar", "title": "Soon: {event}", "text": "Come.", "requests": [], "sources": [SOURCE], "fault": None}
    return [note, *(window(f"w{number}", world.lang) for number in range(12)), window("cart", world.lang, "shop")]


@pytest.fixture
def made(world, pops, tmp_path):  # noqa: F811
    alone.furnish(world.folder.parent, world.folder.name, tmp_path, pops)
    rows = [row | {"id": f"t{number}", "contents": world.folder.name, "request": "Go.", "steps": 2, "sources": []} for number, row in enumerate(Picker(world, 1).tasks(60))]
    return alone.make(rows, tmp_path, pops, PHRASES, COUNTS, random.Random(1)), json.loads((tmp_path / world.folder.name / "pops.json").read_text(encoding="utf-8")), tmp_path


def kind(row):
    return row["id"].rsplit("-", 1)[1]


def test_nobody_can_tell_the_two_apart_until_the_user_speaks(made):
    rows = {row["id"]: row for row in made[0]}
    assert Counter(map(kind, rows.values())) == {name: COUNTS[name] for name in ("nobody", "later", "about")}
    pairs = [(row, rows[f"{name.removesuffix('nobody')}later"]) for name, row in rows.items() if kind(row) == "nobody" and f"{name.removesuffix('nobody')}later" in rows]
    assert len(pairs) == COUNTS["pairs"]
    for silent, asked in pairs:
        assert (silent["start"], silent["contents"]) == (asked["start"], asked["contents"])
        assert [silent["alone"][each] == asked["alone"][each] for each in ("begins", "comes")] == [True, True]
    for row in rows.values():
        plan = row["alone"]
        if kind(row) == "nobody":
            assert (row["request"], row["changes"], row["goal"], plan["asks"]) == ("", [], {}, None) and 30 <= plan["ends"] <= 90
        else:
            assert row["request"] and plan["ends"] is None and (kind(row) == "about" or 15 <= plan["asks"] <= 60)
        assert SOURCE in row["sources"] and row["start"].get("setpage") != "general"


def test_what_comes_up_fits_the_screen_and_two_windows_never_overlap(world, made):  # noqa: F811
    shown, folder = {pop["id"]: pop for pop in made[1]}, made[2] / world.folder.name
    plans = [alone.draw(folder, {"app": app}, random.Random(seed)) for seed in range(100) for app in ("mail", "shop")]
    assert 0 < sum(not plan for plan in plans) < 40 and max(map(len, plans)) <= 8
    for number, plan in enumerate(plans):
        assert len({(name, thing) for name, thing, *_ in plan}) == len(plan)
        assert number % 2 or "cart" not in {thing for _, thing, *_ in plan}
        windows = [(at, until) for name, thing, at, until in plan if name == "pops" and shown[thing]["look"] != "note"]
        assert all(at <= until <= later for (at, until), (later, _) in zip(windows, windows[1:]))
    assert any(until is None for plan in plans for *_, until in plan)


def test_every_window_can_be_closed_and_has_its_words_filled_in(world, made):  # noqa: F811
    for pop in made[1]:
        assert "{" not in pop["title"] + pop["text"]
        assert pop["look"] == "note" or pop["close"] and {*pop["close"]} <= {2, "x"}


def test_the_clock_of_the_pages_starts_when_the_request_ends():
    plan = alone.address([["pops", "a", 5.0, 9.0], ["pops", "note", 11.0, None], ["chatin", "in_1", 12.5, None]], 30.0, 10.0)
    assert plan == {"popat": "9999", "docpop": "off", "updnote": "99999", "sec": "30.00", "pops": "a@-5.00~-1.00,note@1.00", "chatin": "in_1@2.50", "newmail": ""}


def test_a_request_can_be_about_what_has_just_come_up(made):
    shown = {pop["id"]: pop for pop in made[1]}
    for row in (row for row in made[0] if kind(row) == "about"):
        what, plan = row["about"], row["alone"]
        if "pop" in what:
            [at, until] = next(each[2:] for each in plan["comes"] if each[1] == what["pop"])
            assert until is None and at + 1.5 <= plan["asks"] <= at + 8.1
            # The window stays and no other one takes its place while the user speaks.
            assert not [each for each in plan["comes"] if each[0] == "pops" and shown[each[1]]["look"] != "note" and at < each[2] <= plan["asks"] + alone.UNTOUCHED]
            assert what["press"] == (["0"] if row["request"] == "Yes, please." else [*map(str, shown[what["pop"]]["close"]), "gone"])
        else:
            assert row["changes"][0]["op"] == f"{what['app']}_open" and row["request"].endswith("?") and "{" not in row["request"]


def test_the_screens_tell_which_message_a_request_is_about_and_where_it_is(world, made):  # noqa: F811
    folder, phrases = made[2] / world.folder.name, {app: ["{person}?", "That one?", "That notification?"] for app in ("chat", "mail")}
    settings, chat = (json.loads((folder / f"{name}.json").read_text(encoding="utf-8")) for name in ("settings", "chat"))
    channels = {each["id"] for each in chat["convs"] if each["kind"] == "channel"}
    windows = {pop["id"]: {"requests": []} for pop in made[1]}
    seen = Counter()
    for seed in range(600):
        quiet = seed % 2 == 0
        settings["values"] |= {"dnd": quiet, "notif": {app: {"allow": True} for app in ("chat", "mail")}}
        (folder / "settings.json").write_text(json.dumps(settings))
        plan = alone.draw(folder, start := {"app": "shop"}, random.Random(seed))
        if not (row := alone.ask_about({"id": "a", "start": start}, folder, plan, windows, phrases, random.Random(seed))):
            continue
        app, named, where = row["about"]["app"], not row["request"].startswith("That"), [*row["changes"][0]["args"].values()][0]
        seen[quiet, app, row["request"] if not named else "named"] += 1
        assert app == "mail" or where != "ch_general" and not (quiet and (where in channels or not named))
        assert not quiet or row["request"] != "That notification?"
        [at] = [at for name, thing, at, _ in plan if name == ("chatin" if app == "chat" else "newmail") and where in (thing, *(m["conv"] for m in chat["incoming"] if m["id"] == thing)) and at < row["alone"]["asks"] < at + 5]
        assert named or not [each for each in plan if at - 8 < each[2] < row["alone"]["asks"] + 8 and each[2] != at]
    assert {*seen} == {(quiet, app, said) for quiet in (False, True) for app in ("chat", "mail") for said in ("named", "That one?", "That notification?") if not quiet or said == "named" or (app, said) == ("mail", "That one?")}


def test_a_request_about_a_window_is_done_once_its_button_is_pressed():
    obs = lambda how, *rects: Obs({"os": {"pops": {"w": how}, "notes": []}}, {name: (0, 0, 9, 9) for name in rects}, vt=0, t=0)
    task = Task("a", "a", "en", "single", "Go", WebApp("world/os.html", ""), lambda obs: True, lambda obs: [])
    row = {"start": {"app": "mail"}, "about": {"pop": "w", "press": ["x", "2", "gone"]}}
    asked = alone.about(task, row)
    assert asked.next_actions(obs("up", "mail.pop_2")) == [Click(("mail.pop_x", "mail.pop_2", "mail.pop_gone"))] and asked.next_actions(obs("up")) == []
    assert [asked.done(obs(how)) for how in ("up", "x", "2", "0", "gone")] == [False, True, True, False, True]


def test_a_new_message_is_opened_from_its_notification_as_long_as_that_is_there():
    way = [Click(("os.app_chat",))]
    task = Task("a", "a", "en", "single", "Go", WebApp("world/os.html", ""), lambda obs: False, lambda obs: way)
    asked = alone.about(task, {"about": {"app": "chat"}})
    notes = [{"id": 1, "app": "mail"}, {"id": 2, "app": "chat"}]
    seen = lambda notes, *rects: Obs({"os": {"notes": notes}}, dict.fromkeys(rects, (0, 0, 9, 9)), vt=0, t=0)
    assert asked.next_actions(seen(notes, "os.note_1", "os.note_2")) == [Click(("os.note_2",))]
    assert asked.next_actions(seen(notes[:1], "os.note_1")) == way


def test_a_run_in_which_nobody_speaks_becomes_a_session_without_words(tmp_path):
    codec, folder = Codec(ByteTokenizer(), Settings(max_output=400, max_speech=100)), tmp_path / "run"
    for each in (folder, tmp_path / "clips", tmp_path / "audio", tmp_path / "screens"):
        each.mkdir()
    (tmp_path / "clips" / "clips.jsonl").write_text("")
    log = eventlog.Recorder(folder / "log.jsonl", episode="1", task="made-1-nobody", agent="reference", err=0.01)
    for unit in range(4):
        log.write("model.step", unit + 1.5, id=unit, end=unit + 1.6, audio=[unit + 0.5, unit + 1.5], wrote="<|listen|>", **({"screens": [unit]} if unit in (0, 2) else {}))
    log.close()
    for number, colour in ((0, "white"), (2, "gray")):
        Image.new("RGB", (64, 36), colour).save(folder / f"{number}.png")
    (folder / "result.json").write_text(json.dumps({"task": "made-1-nobody", "lines": [], "notes": {}}))
    comes = [["pops", "a", 1.2, None]]
    out = convert("a-1", folder, tmp_path / "clips", tmp_path, codec, {"made-1-nobody": {"request": "", "lang": "zh", "sources": [SOURCE], "alone": {"comes": comes}}})
    assert (out.split, out.info["language"], out.info["kind"], out.info["words"], out.info["by itself"]) == ("train", "zh", "nobody asks", [], comes) and "request" not in out.info
    assert [unit.screen is not None for unit in out.units] == [True, False, True, False] and all(unit.reply.action is None and unit.learn for unit in out.units)
    write(tmp_path / "list.jsonl", [out])
    assert check([tmp_path / "list.jsonl"], codec) == []
    sound = read_audio(out, tmp_path).reshape(-1)
    assert len(sound) == 4 * RATE and 0.0008 < np.sqrt((sound**2).mean()) < 0.0012


def test_a_run_without_a_request_ends_well_when_its_time_is_over():
    row = {"done": True, "lines": [], "ended": "limit"}
    assert good(row) and not good(row | {"ended": "finish"}) and not good(row | {"lines": ["Go."]}) and good(row | {"lines": ["Go."], "ended": "finish"})


@pytest.mark.container
def test_a_window_comes_up_and_goes_away_and_is_closed_only_if_somebody_asks_for_it(world, made, tmp_path):  # noqa: F811
    codec, worlds = Codec(ByteTokenizer(), Settings(max_output=400, max_speech=100)), made[2]
    row = next(row for row in made[0] if kind(row) == "about" and row["request"] == "Away with it.")
    name, press = row["about"]["pop"], row["about"]["press"]

    def run(row, worlds, clips, comes, **times):
        out = record.record(made_task(row, worlds, any_route=False), tmp_path / row["id"], clips, codec, seed=1, alone={"begins": "a", "comes": comes, **times})
        log = eventlog.load(tmp_path / row["id"] / "log.jsonl")
        assert out["log"] == []
        states = [state["value"] for state in log.all("state")]
        shown = [state["os"]["pops"].get(name) for state in states]
        return out, states, [how for number, how in enumerate(shown) if not number or how != shown[number - 1]], [step for step in log.all("model.step") if step["wrote"] != "<|listen|>"]

    silent = {key: value for key, value in row.items() if key != "about"} | {"id": "silent", "request": "", "changes": [], "goal": {}}
    out, states, shown, wrote = run(silent, worlds, {}, [["pops", name, 2.0, 5.0]], asks=None, ends=8.0)
    assert (out["lines"], out["ended"], shown, wrote) == ([], "limit", [None, "up", "gone"], []) and 7.5 < out["seconds"] < 10
    assert facts(states[0]) == facts(states[-1])

    again = tmp_path / "again"
    shutil.copytree(worlds / row["contents"], again / row["contents"])
    (again / row["contents"] / "facts.json").write_text(json.dumps(facts(states[0]), ensure_ascii=False), encoding="utf-8")
    clip = Clip(np.zeros(RATE, np.float32), ({"t": 0.2, "end": 0.8, "text": "Away"},))
    out, _, shown, wrote = run(row, again, {row["request"]: clip}, [["pops", name, 1.0, None]], asks=4.0, ends=None)
    assert (out["done"], out["ended"], shown[:2], len(wrote)) == (True, "finish", [None, "up"], 2) and shown[2] in press
