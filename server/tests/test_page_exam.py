import json
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest
from test_realtime_cost import figures, finished  # puts the tools on the path

from closed_loop.apps import SMALL_PAGE, SmallPage
from closed_loop.tasks import Obs
from desktops.desktop import Desktop
from desktops.voice import Clip
from realtime_cost import pages
from realtime_cost.__main__ import chosen, show
from realtime_cost.ask import PAGES
from realtime_cost.episodes import PAGE_LIMITS, Judged, one_at_a_time
from sd_server.native.format import Settings

# The parts of MiniWoB++'s core.js that miniwob.js works with, and a page of our own.
PAGE = """<!DOCTYPE html>
<html><head><script src="/static/miniwob.js"></script></head><body style="margin:0">
<div id="query" style="background:#ff0;height:44px">Press <b>the button</b></div>
<button style="position:absolute;left:0;top:50px;width:60px;height:30px" onclick="core.endEpisode(right, 'pressed')">Go</button>
<script>
var WOB_TASK_READY = true, WOB_DONE_GLOBAL = false, WOB_RAW_REWARD_GLOBAL = 0, WOB_REWARD_REASON = null, right = 0;
Math.seedrandom = (seed) => { right = seed / 2; };
var core = {
  cover_div: document.body,
  startEpisodeReal() { WOB_DONE_GLOBAL = false; setTimeout(() => core.endEpisode(-1, 'timed out'), core.EPISODE_MAX_TIME); },
  endEpisode(raw, reason) { [WOB_DONE_GLOBAL, WOB_RAW_REWARD_GLOBAL, WOB_REWARD_REASON] = [true, raw, reason]; },
};
</script></body></html>
"""


def listed(tmp_path, **changed):
    (tmp_path / "pages").mkdir(exist_ok=True)
    (tmp_path / "pages" / "one.html").write_text(PAGE)
    (tmp_path / "live.jsonl").write_text(json.dumps({"id": "one", "page": "one", "seed": 2, "seconds": 65, "before": 2.5, "covered": False, "request": "Press the button"} | changed) + "\n")
    return tmp_path / "live.jsonl"


def task(tmp_path, **changed):
    [found] = pages.load(listed(tmp_path, **changed)).values()
    return found


def until(right, seconds=10):
    end = time.monotonic() + seconds
    while not right():
        assert time.monotonic() < end
        time.sleep(0.02)


def test_a_list_says_how_each_page_opens(tmp_path):
    options = SimpleNamespace(osworld=None, office=None, unseen=None, apps=None, pages=listed(tmp_path, covered=True), task=None)
    [(found, limits)] = chosen(options).values()
    assert (found.id, found.lang, found.utterance, found.cues(), limits) == ("one", "en", "Press the button", (), PAGE_LIMITS)
    assert found.app == SmallPage(str(tmp_path / "pages"), "one", seed=2, seconds=65, before=2.5, covered=True)


def test_only_full_marks_count(tmp_path):
    one = task(tmp_path)
    assert [one.done(Obs({"done": done, "raw": raw}, {})) for done, raw in ((False, 0), (True, 0.98), (True, -1), (True, 1))] == [False, False, False, True]


def test_a_live_run_goes_on_until_the_page_has_judged_it(tmp_path):
    states = iter([False] * 4 + [True])
    desktop, user = SimpleNamespace(observe=lambda: Obs({"done": next(states)}, {})), SimpleNamespace(quiet=lambda: Obs({}, {}))
    ending = Judged(SimpleNamespace(over=threading.Event(), user=user, desktop=desktop, task=task(tmp_path)), PAGE_LIMITS._replace(actions=1, seconds_without_action=1), Clip(np.zeros(1), ()), Settings())
    reasons = []
    for kind in ("action", "finish", "talk", "action", None):
        ending.count(kind)
        reasons.append(ending.reason)
    assert reasons == [None] * 4 + ["judged"]


def test_the_table_has_the_seconds_until_the_page_was_done(tmp_path, capsys):
    begun, right, wrong = {"begun": True, "done": False, "raw": 0}, {"begun": True, "done": True, "raw": 1}, {"begun": True, "done": True, "raw": -1}
    for name, end, stop in (("a", (9.5, right), "judged"), ("b", (12.5, right), "finish"), ("c", (65.5, wrong), "finish")):
        finished(tmp_path / "first", name, "live-trained", [(0.5, begun), end], ("a", {"kind": "finish", "written": 1, "exact": True, "late": 0.1}), stop=stop, suite=PAGES, language="en", success=end[1] is right)
    show([tmp_path / "first"])
    found = figures(capsys.readouterr().out.strip())
    assert found["Done"][0].startswith("2 = 67%") and (found["Seconds on the page until then, median"], found["Says it has finished when it hasn't"]) == (["10.5"], ["1"])


@pytest.mark.container
def test_a_page_opens_as_large_as_livestage_opens_it_and_judges_once(tmp_path):
    with Desktop(task(tmp_path, before=None).app) as desktop:
        until(lambda: desktop.observe().state["begun"])
        assert desktop.observe().state == {"request": "Press the button", "begun": True, "done": False, "raw": 0, "reason": None}
        rows, columns = (desktop.screen().pixels == (255, 255, 0)).all(2).nonzero()
        assert (np.ptp(columns) + 1, np.ptp(rows) + 1) == (SMALL_PAGE[0], 88)
        for _ in range(2):
            desktop.act({"type": "computer.click", "at": [int(columns.min()) + 60, int(rows.min()) + 130], "button": "left"})
            until(lambda: desktop.observe().state["done"])
        assert {name: desktop.observe().state[name] for name in ("raw", "reason")} == {"raw": 1, "reason": "pressed"}


@pytest.mark.container
def test_a_covered_page_begins_with_the_user_and_hides_only_the_text(tmp_path):
    shown = {}
    for covered in (False, True):
        with Desktop(task(tmp_path, covered=covered).app) as desktop:
            assert not desktop.observe().state["begun"]
            desktop.start_clock(time.monotonic() + 2.5)
            until(lambda: desktop.observe().state["begun"])
            desktop.settle()
            shown[covered] = desktop.screen().pixels.copy()
    yellow = (shown[True] == (255, 255, 0)).all(2)
    rows, columns = yellow.any(1).nonzero()[0], yellow.any(0).nonzero()[0]
    box = np.s_[rows[0]:rows[-1] + 1, columns[0]:columns[-1] + 1]
    assert yellow[box].all() and not (shown[False][box] == (255, 255, 0)).all()
    shown[False][box] = shown[True][box]
    assert np.array_equal(shown[False], shown[True])


@pytest.mark.container
def test_a_typed_run_ends_as_soon_as_the_page_has_judged_it(tmp_path):
    one = task(tmp_path, before=None)
    with Desktop(one.app) as desktop:
        yellow = (desktop.screen().pixels == (255, 255, 0)).all(2)
    at = [(yellow.any(0).argmax() + 60) * 1000 // 1280, (yellow.any(1).argmax() + 130) * 1000 // 720]
    row = one_at_a_time(one, 24, "typed", lambda **question: {"text": json.dumps({"CLICK": [int(side) for side in at]})}, one.utterance, tmp_path, "a script")
    assert row == {"success": True, "stop": "judged", "actions": 1, "answers": 1}
