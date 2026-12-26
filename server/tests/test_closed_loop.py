import json
import socket
import urllib.request

import pytest

from closed_loop import grade as grading
from closed_loop import policy
from closed_loop.apps import names
from closed_loop.executor import Pointer, key_name, normalized_keys, plan
from closed_loop.session import FreshnessGate
from closed_loop.tasks import HEADLINE, TASKS, Click, Key, Obs, Scroll, Type, good, matches, screen_rects
from closed_loop.world import Snapshot, World, WorldClock

SIZE = (1280, 720)


def argv(command, pointer=None):
    return [s.argv for s in plan(command, pointer or Pointer(), SIZE).steps if s.argv]


def test_click_uses_frame_pixels_and_clamps():
    assert argv({"type": "computer.click", "at": [300, 200], "button": "left"}) == [["mousemove", "300", "200"], ["click", "--repeat", "1", "--delay", "40", "1"]]
    assert argv({"type": "computer.click", "at": [5000, -9], "button": "right", "count": 2})[0] == ["mousemove", "1279", "0"]
    assert argv({"type": "computer.click", "at": [1, 1], "button": "right", "count": 2})[1][-1] == "3"


def test_move_absolute_and_relative():
    assert argv({"type": "computer.move", "x": {"absolute": 100}, "y": {"absolute": 50}}) == [["mousemove", "100", "50"]]
    assert argv({"type": "computer.move", "x": {"relative": 10}, "y": {"relative": -20}}, Pointer(640, 360)) == [["mousemove", "650", "340"]]


def test_scroll_direction_and_ticks():
    down = argv({"type": "computer.scroll", "dy": 300, "dx": 0})
    assert down == [["click", "--repeat", "6", "--delay", "15", "5"]]
    assert argv({"type": "computer.scroll", "dy": -10})[0][-1] == "4"
    assert argv({"type": "computer.scroll", "dy": 0, "dx": 120}) == [["click", "--repeat", "2", "--delay", "15", "7"]]


def test_keys_follow_the_linux_desktop():
    assert key_name("cmd") == "ctrl" and key_name("enter") == "Return" and key_name("F5") == "F5"
    assert argv({"type": "computer.hotkey", "keys": ["cmd", "s"]}) == [["key", "--clearmodifiers", "ctrl+s"]]
    assert argv({"type": "computer.press", "key": "enter"}) == [["key", "--clearmodifiers", "Return"]]
    assert argv({"type": "computer.text", "text": "你好 -x"})[0][-2:] == ["--", "你好 -x"]
    assert normalized_keys(["cmd", "S"]) == ("ctrl", "s")


def test_unsupported_and_session_end():
    assert plan({"type": "computer.hold", "key": "shift"}, Pointer(), SIZE).unsupported == "computer.hold"
    assert plan({"type": "computer.finish"}, Pointer(), SIZE).ends_session
    assert plan({"type": "computer.sleep", "ms": 99999}, Pointer(), SIZE).steps[0].sleep == 5.0


def test_drag_presses_moves_with_the_button_held_and_releases():
    down = plan({"type": "computer.drag", "button": "left", "x": {"absolute": 100}, "y": {"absolute": 50}}, Pointer(0, 0), SIZE)
    assert [s.argv for s in down.steps] == [["mousemove", "100", "50"], ["mousedown", "1"]] and down.held == "1"
    moved = plan({"type": "computer.move", "x": {"absolute": 600}, "y": {"absolute": 50}}, Pointer(100, 50), SIZE, held="1")
    assert [s.argv for s in moved.steps][0] == ["mousemove", "200", "50"] and moved.steps[-1].argv == ["mousemove", "600", "50"] and moved.held == "1"
    assert argv({"type": "computer.move", "x": {"absolute": 600}, "y": {"absolute": 50}}) == [["mousemove", "600", "50"]]
    up = plan({"type": "computer.release"}, Pointer(), SIZE, held="1")
    assert [s.argv for s in up.steps] == [["mouseup", "1"]] and up.held is None
    assert plan({"type": "computer.release"}, Pointer(), SIZE).steps == []
    again = plan({"type": "computer.drag", "x": {"absolute": 1}, "y": {"absolute": 1}}, Pointer(), SIZE, held="1")
    assert again.steps[0].argv == ["mouseup", "1"]


def test_non_ascii_text_is_bound_to_spare_keycodes_before_it_is_typed():
    from closed_loop.executor import text_steps

    assert [(s.program, s.argv) for s in text_steps("hello", (200,))] == [("xdotool", ["type", "--delay", "8", "--clearmodifiers", "--", "hello"])]
    steps = text_steps("a柏林柏", (200, 201))
    assert [(s.program, s.argv) for s in steps] == [("xmodmap", ["-e", "keycode 200 = U67CF U67CF", "-e", "keycode 201 = U6797 U6797"]),
                                                    ("xdotool", ["type", "--delay", "8", "--clearmodifiers", "--", "a柏林柏"])]
    split = text_steps("你好世", (200, 201))
    assert [s.argv[-1] for s in split if s.program == "xdotool" and s.argv] == ["你好", "世"] and any(s.sleep for s in split)
    assert plan({"type": "computer.text", "text": "你好"}, Pointer(), SIZE, spare=(200, 201)).steps[0].program == "xmodmap"


def test_pointer_reported_by_plan():
    assert plan({"type": "computer.click", "at": [10, 20]}, Pointer(), SIZE).pointer == (10, 20)


def test_screen_rects_map_css_to_frame():
    geom = {"sx": 0, "sy": 0, "ow": 1280, "oh": 720, "iw": 1280, "ih": 631}
    rects = screen_rects({"a": [100, 100, 200, 60], "below": [0, 900, 10, 10]}, geom)
    assert rects == {"a": (100, 189, 300, 249)}


def test_freshness_gate_modes():
    command = {"type": "computer.click", "at": [1, 1]}
    boundary = FreshnessGate("boundary", 0.05)
    assert boundary.admit("a", 10.0, command, 1) is None
    boundary.applied(command, 11.0, 1)
    assert boundary.admit("b", 10.0, command, 1) is None
    assert boundary.admit("c", 10.5, command, 2) == "staleFrame"
    assert boundary.admit("d", 11.2, command, 3) is None
    assert boundary.admit("e", 10.5, {"type": "computer.sleep", "ms": 1}, 2) is None
    swift = FreshnessGate("swift", 0.05)
    swift.applied(command, 11.0, 1)
    assert swift.admit("c", 10.5, command, 2) is None
    assert FreshnessGate("off", 0).admit("c", None, command, None) is None


def test_world_clock_freezes_and_scales():
    now = [100.0]
    clock = WorldClock(origin=100.0, wall=lambda: now[0])
    now[0] = 102.0
    assert clock.now() == pytest.approx(2.0)
    clock.pause()
    now[0] = 110.0
    assert clock.now() == pytest.approx(2.0)
    clock.resume()
    now[0] = 111.0
    assert clock.now() == pytest.approx(3.0)
    assert clock.pause_log == [(102.0, 110.0)]
    clock.set_origin(now[0])
    assert clock.now() == pytest.approx(0.0)
    fast = WorldClock(origin=0.0, rate=2.0, wall=lambda: now[0])
    now[0] += 1.0
    assert fast.now() == pytest.approx(2 * 112.0)


def test_world_server_round_trip():
    world = World()
    world.start()
    try:
        clock = WorldClock(origin=0.0)
        world.new_episode("dev", clock)
        base = f"http://127.0.0.1:{world.port}"
        vt = json.load(urllib.request.urlopen(f"{base}/vt?sid=dev"))
        assert vt["paused"] is False and vt["vt"] > 1e6
        body = json.dumps({"state": {"a": 1}, "rects": {"x": [1, 2, 3, 4]}, "vt": 5, "geom": {}}).encode()
        urllib.request.urlopen(urllib.request.Request(f"{base}/state?sid=dev", body, method="POST"))
        assert world.latest("dev").state == {"a": 1}
        assert b"Contact" in urllib.request.urlopen(f"{base}/static/form.html").read()
    finally:
        world.stop()


def test_a_report_that_was_overtaken_does_not_replace_the_newer_one():
    world = World()
    world.new_episode("dev", WorldClock(origin=0.0))
    world.start()
    try:
        first, second = (socket.create_connection(("127.0.0.1", world.port)) for _ in range(2))
        for connection, state in ((second, {"a": 2}), (first, {"a": 1})):
            body = json.dumps({"state": state}).encode()
            connection.sendall(b"POST /state?sid=dev HTTP/1.0\r\nContent-Length: %d\r\n\r\n%s" % (len(body), body))
            assert connection.makefile("rb").read().startswith(b"HTTP/1.0 204")
            connection.close()
        assert world.latest("dev").state == {"a": 2}
    finally:
        world.stop()


def obs(state, **rects):
    return Obs(state, {k: v for k, v in rects.items()}, 0.0, 0.0)


FORM = {"values": {"name": "", "email": "", "message": ""}, "submitted": None, "submits": 0, "resets": 0, "focus": None}


def test_every_task_has_a_checker_that_starts_open():
    assert len(HEADLINE) == 32 and {t.lang for t in HEADLINE} == {"en", "zh"}
    assert sum(t.lang == "en" for t in HEADLINE) == 16


def test_form_name_task_steps():
    task = TASKS["form_name_en"]
    rects = {"name": (10, 10, 100, 40), "send": (10, 200, 100, 240)}
    assert task.next_actions(obs(FORM, **rects)) == [Click(("name",))]
    typing = {**FORM, "focus": "name"}
    assert task.next_actions(obs(typing, **rects)) == [Type("Anna")]
    typed = {**typing, "values": {**FORM["values"], "name": "Anna"}}
    assert task.next_actions(obs(typed, **rects)) == [Click(("send",))]
    sent = {**typed, "submitted": {"name": "Anna", "email": "", "message": ""}}
    assert task.done(obs(sent, **rects)) and task.next_actions(obs(sent, **rects)) == []


def test_matching_commands():
    o = obs({}, send=(10, 10, 110, 50))
    click = lambda x, y: {"type": "computer.click", "button": "left", "at": [x, y]}
    assert matches(click(50, 30), Click(("send",)), o) and not matches(click(500, 30), Click(("send",)), o)
    assert not matches({"type": "computer.click", "button": "right", "at": [50, 30]}, Click(("send",)), o)
    assert matches({"type": "computer.text", "text": " Anna. "}, Type("anna"), o)
    assert matches({"type": "computer.hotkey", "keys": ["cmd", "s"]}, Key(("ctrl+s",)), o)
    assert matches({"type": "computer.press", "key": "return"}, Key(("enter",)), o)
    assert matches({"type": "computer.scroll", "dy": 200}, Scroll(1), o) and not matches({"type": "computer.scroll", "dy": -200}, Scroll(1), o)


def logged(command, t, *, captured=None, gate=None):
    return grading.Logged("c", command, captured, t, t, None if gate else t + 0.05, gate, "skipped" if gate else "succeeded", None)


def test_grading_classes_and_windows():
    task = TASKS["dyn_dialog_en"]
    open_ = {"open": True, "stayed": False, "gone": False, "clicks": []}
    closed = {"open": False, "stayed": False, "gone": "expired", "clicks": []}
    stay = (100, 100, 200, 140)
    history = [(0.0, obs(open_, stay=stay)), (3.0, obs(closed))]
    click = {"type": "computer.click", "button": "left", "at": [150, 120]}
    on_time = logged(click, 2.0, captured=1.5)
    too_late = logged({**click, "at": [190, 110]}, 3.5, captured=2.5)
    dropped = logged({**click, "at": [110, 135]}, 2.5, captured=1.0, gate="staleFrame")
    nowhere = logged({"type": "computer.click", "button": "left", "at": [900, 600]}, 1.0, captured=0.5)
    result = grading.grade(task, [on_time, too_late, dropped, nowhere], history, 0.0, 5.0)
    assert [c.grade for c in (on_time, too_late, dropped, nowhere)] == ["correct", "late", "late", "wrong"]
    assert too_late.reason == "window_closed" and dropped.reason == "dropped_stale" and nowhere.reason == "off_target"
    assert result["counts"] == {"correct": 1, "late": 2, "wrong": 1, "neutral": 0} and result["missed_windows"] == 0
    assert grading.grade(task, [], history, 0.0, 5.0)["missed_windows"] == 1


def test_repeats_and_loops():
    task = TASKS["form_send_en"]
    base = dict(FORM)
    sent = {**FORM, "submitted": FORM["values"], "submits": 1}
    rects = {"send": (100, 100, 200, 140)}
    history = [(0.0, obs(base, **rects)), (1.05, obs(sent, **rects))]
    click = {"type": "computer.click", "button": "left", "at": [150, 120]}
    commands = [logged(click, 1.0, captured=0.9), logged(click, 2.0, captured=1.9), logged(click, 3.0, captured=2.9), logged(click, 4.0, captured=3.9)]
    result = grading.grade(task, commands, history, 0.0, 6.0)
    assert [c.repeat for c in commands] == [False, False, True, True]
    assert result["loop"] and result["repeats"] == 2
    assert commands[1].grade == "wrong" and commands[1].reason == "after_done"


def test_dropped_duplicate_is_named():
    task = TASKS["form_send_en"]
    rects = {"send": (100, 100, 200, 140)}
    sent = {**FORM, "submitted": FORM["values"], "submits": 1}
    history = [(0.0, obs(FORM, **rects)), (1.05, obs(sent, **rects))]
    click = {"type": "computer.click", "button": "left", "at": [150, 120]}
    commands = [logged(click, 1.0, captured=0.9), logged(click, 1.2, captured=0.9, gate="staleFrame")]
    grading.grade(task, commands, history, 0.0, 3.0)
    assert commands[1].grade == "late" and commands[1].reason == "dropped_duplicate"


def test_scripted_policy_writes_pixels_on_the_grid_and_waits_for_nothing():
    task = TASKS["form_send_en"]
    o = obs(FORM, send=(100, 100, 300, 200))
    out = "".join(policy.ScriptedPolicy(task, lambda: o, latency=0, jitter=0)("", None, None, [], []))
    assert out == f"click {200 / 1280 * 1000:.0f},{150 / 720 * 1000:.0f}"
    done = obs({**FORM, "submitted": FORM["values"]}, send=(100, 100, 300, 200))
    assert "".join(policy.ScriptedPolicy(task, lambda: done, latency=0, jitter=0)("", None, None, [], [])) == "none"


def test_pause_wrapper_freezes_only_while_the_model_answers():
    events = []

    def respond(*args):
        events.append("model")
        yield "a"
        yield "b"

    wrapped = policy.with_pause(respond, lambda: events.append("pause"), lambda: events.append("resume"))
    assert list(wrapped()) == ["a", "b"] and events == ["pause", "model", "resume"]


def test_a_second_identical_click_that_lands_after_the_first_changed_the_screen_is_a_late_duplicate():
    task = TASKS["shop_sort_en"]
    closed = {"sort": "featured", "menuOpen": False, "cart": {}, "checkedOut": False}
    opened = {**closed, "menuOpen": True}
    rects = {"sort_btn": (100, 100, 200, 140), "sort_low": (100, 150, 200, 190)}
    history = [(0.0, obs(closed, **rects)), (1.0, obs(opened, **rects))]
    click = {"type": "computer.click", "button": "left", "at": [150, 120]}
    first, second = logged(click, 0.9, captured=0.5), logged(click, 1.2, captured=0.5)
    grading.grade(task, [first, second], history, 0.0, 3.0)
    assert (first.grade, second.grade, second.reason) == ("correct", "late", "duplicate")


def test_a_folder_that_somebody_renamed_reads_as_empty(tmp_path):
    folder = tmp_path / "fm"
    (folder / "docs").mkdir(parents=True)
    (folder / "a.txt").touch()
    assert names(folder) == ["a.txt", "docs"]
    folder.rename(tmp_path / "work")
    assert names(folder) == []


def test_file_manager_icons_follow_the_listing_order():
    from closed_loop.tasks import icon_box

    zh = TASKS["files_open_zh"]
    o = obs({"title": "fm", "target": "图片"}, icon=icon_box(1))
    assert zh.next_actions(o) == [Click(("icon",), 2), Key(("enter",))]
    assert zh.done(obs({"title": "图片", "target": "图片"})) and not zh.done(o)
    assert icon_box(3) == (442, 92, 529, 165)


def test_report_statistics():
    from closed_loop import report

    lo, hi = report.wilson(0, 10)
    assert lo == 0.0 and 0.25 < hi < 0.32
    assert report.wilson(5, 5)[1] == 1.0 and report.wilson(5, 5)[0] > 0.5
    assert report.rate(3, 4).startswith("3/4 = 75% [")
    assert report.mcnemar(0, 0) == 1.0 and report.mcnemar(5, 5) == 1.0 and report.mcnemar(0, 8) == pytest.approx(0.0078125)


def test_failure_modes_are_exclusive_and_ordered():
    from closed_loop import report

    base = {"n_commands": 3, "grade": {"counts": {"correct": 1, "late": 0, "wrong": 2, "neutral": 0}, "reasons": {}, "loop": False}}
    assert report.failure_mode({**base, "n_commands": 0}) == "no command (missed)"
    assert report.failure_mode({**base, "grade": {**base["grade"], "loop": True}}) == "repeat loop"
    assert report.failure_mode({**base, "grade": {**base["grade"], "reasons": {"off_target": 1, "wrong_text": 1}}}) == "wrong click target"
    assert report.failure_mode({**base, "grade": {**base["grade"], "reasons": {"wrong_text": 1}}}) == "wrong text"
    assert report.failure_mode({**base, "grade": {**base["grade"], "counts": {"correct": 0, "late": 2, "wrong": 0, "neutral": 0}}}).startswith("late")
    assert report.failure_mode(base).startswith("stopped early")


def test_typed_text_is_compared_without_case_punctuation_or_spacing():
    from closed_loop.tasks import norm

    assert norm(" Hello,  World! ") == norm("hello world") == "hello world"
    assert norm("买牛奶。") == norm("买牛奶")


def test_regrade_reproduces_the_grades_from_the_stored_history(tmp_path):
    import gzip

    from closed_loop.regrade import regrade

    task = TASKS["form_send_en"]
    rects = {"send": [100, 100, 200, 140]}
    sent = {**FORM, "submitted": FORM["values"], "submits": 1}
    history = [[0.0, 0.0, FORM, rects], [1.05, 0.0, sent, rects]]
    with gzip.open(tmp_path / "h.json.gz", "wt") as f:
        json.dump(history, f)
    command = {"type": "computer.click", "button": "left", "at": [150, 120]}
    row = {"task": task.id, "speech_end": 0.0, "duration_after_speech_s": 3.0,
           "commands": [{"id": "c", "command": command, "captured": 0.9, "received": 1.0, "started": 1.0, "finished": 1.05, "gate": None, "status": "succeeded", "code": None}]}
    out = regrade(row, tmp_path / "h.json.gz")
    assert out["success"] and out["commands"][0]["grade"] == "correct" and out["grade"]["counts"]["correct"] == 1
    assert out["done_after_speech_s"] == pytest.approx(1.05)


def test_grade_shares_split_late_by_cause():
    from closed_loop import report

    def cmd(grade, reason=""):
        return {"grade": grade, "reason": reason}

    rows = [{"commands": [cmd("correct"), cmd("late", "window_closed"), cmd("late", "dropped_stale"), cmd("late", "duplicate"), cmd("late", "dropped_duplicate"),
                          cmd("wrong", "after_done"), cmd("wrong", "off_target"), cmd("neutral")], "grade": {"missed_windows": 2}}]
    shares = report.grade_shares(rows)
    assert shares == {"correct": 1, "wrong": 1, "late_world": 1, "late_dropped": 1, "late_repeat": 2, "after_done": 1, "missed": 2}


def test_click_delay_is_a_parameter():
    assert plan({"type": "computer.click", "at": [5, 5]}, Pointer(), (1280, 720)).steps[-1].argv[4] == "40"
    assert plan({"type": "computer.click", "at": [5, 5]}, Pointer(), (1280, 720), click_delay_ms=0).steps[-1].argv[4] == "0"


def test_cascade_backend_and_prompt_from_options():
    from sd_server.cascade.backend import CascadeBackend
    from sd_server.cascade.prompt import executor_prompt

    backend = policy.make_backend("cascade", silence_units=2, temperature=0.2, pause=None, resume=None, freeze=False, turn_seconds=0.25, turn_patience=None,
                                  cascade={"chat_url": "http://127.0.0.1:1/v1", "chat_model": "m", "asr_url": "http://127.0.0.1:2/v1", "lines": 2, "reflex": False})
    assert isinstance(backend, CascadeBackend) and backend.reflex is None and backend.executor.max_lines == 2 and backend.policy.patience is None
    assert policy.prompt_text("cascade:2") == executor_prompt(2) and policy.prompt_text("cascade") == executor_prompt(4)
    assert policy.prompt_text("cascade:2:guide") == executor_prompt(2, guide=True)
    assert policy.cascade_prompt({"lines": 2}) == "cascade:2" and policy.cascade_prompt({"guide": True}) == "cascade:4:guide"
    guided = policy.cascade_from({"chat_url": "http://127.0.0.1:1/v1", "chat_model": "m", "guide": True, "reflex": False}, 0.25, None)
    assert isinstance(guided, CascadeBackend)
