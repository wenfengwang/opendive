import json
import urllib.request

import numpy as np
import pytest

from bench import s1
from bench.fake_vllm import FakeChat
from closed_loop.policy import ScriptedPolicy
from closed_loop.session import SpeechTrack
from closed_loop.tasks import S2, TASKS, Drag, FilesApp, Key, MoveTo, Obs, Release, Type, good, graded, matches
from closed_loop.world import Snapshot, World
from sd_server.model.backend import Text
from sd_server.model.commandlang import CommandParser, FrameRef
from sd_server.model.prompt import TURN_PROMPT
from sd_server.model.qwen_turn import qwen_backend

LEVELS = {"1", "2-3", "4+", "timed"}
COVERED = {"form", "table", "list", "files", "editor", "search", "dialog", "settings", "drag", "scroll", "read", "click_type", "timed"}


def test_the_s2_suite_has_forty_task_types_in_both_languages_with_levels_and_coverage():
    specs = {t.spec for t in S2}
    assert len(specs) >= 40
    for spec in specs:
        assert {t.lang for t in S2 if t.spec == spec} == {"en", "zh"}
    assert {t.level for t in S2} == LEVELS and all(t.level in LEVELS for t in S2)
    assert COVERED <= {tag for t in S2 for tag in t.tags}
    assert not {"s1", "s3", "diag", "ladder"} & {t.tier for t in S2}


def test_drag_actions_match_the_protocol_commands():
    obs = Obs({}, {"knob": (10, 10, 30, 30), "end": (300, 0, 340, 40)})
    assert matches({"type": "computer.drag", "button": "left", "x": {"absolute": 20}, "y": {"absolute": 20}}, Drag(("knob",)), obs)
    assert not matches({"type": "computer.drag", "button": "left", "x": {"absolute": 200}, "y": {"absolute": 20}}, Drag(("knob",)), obs)
    assert matches({"type": "computer.move", "x": {"absolute": 320}, "y": {"absolute": 20}}, MoveTo(("end",)), obs)
    assert matches({"type": "computer.release"}, Release(), obs)
    task = TASKS["settings_volume_en"]
    assert graded({"type": "computer.move"}, task) and not graded({"type": "computer.move"}, TASKS["form_send_en"])


def test_volume_task_walks_drag_move_release():
    task = TASKS["settings_volume_en"]
    rects = {"vol_knob": (500, 300, 530, 330), "vol_end": (800, 290, 840, 330)}
    state = {"toggles": {}, "volume": 30, "dragging": False}
    assert task.next_actions(Obs(state, rects)) == [Drag(("vol_knob",))]
    assert task.next_actions(Obs({**state, "dragging": True}, rects)) == [MoveTo(("vol_end",))]
    assert task.next_actions(Obs({**state, "dragging": True, "volume": 100}, rects)) == [Release()]
    assert task.done(Obs({**state, "volume": 100}, rects)) and not task.done(Obs({**state, "volume": 100, "dragging": True}, rects))


def test_signup_accepts_any_order_and_rejects_typing_without_focus():
    task = TASKS["signup_form_en"]
    state = {"values": {"name": "", "city": ""}, "agree": False, "created": None, "creates": 0, "focus": None}
    rects = {"name": (0, 0, 10, 10), "city": (20, 0, 30, 10), "agree": (40, 0, 50, 10), "create": (60, 0, 70, 10)}
    obs = Obs(state, rects)
    assert good({"type": "computer.click", "at": [45, 5]}, obs, task) and good({"type": "computer.click", "at": [25, 5]}, obs, task)
    assert not good({"type": "computer.text", "text": "Maria"}, obs, task)
    assert good({"type": "computer.text", "text": "maria"}, Obs({**state, "focus": "name"}, rects), task)
    filled = {**state, "values": {"name": "Maria", "city": "Boston"}, "agree": True}
    assert good({"type": "computer.click", "at": [65, 5]}, Obs(filled, rects), task)
    assert task.done(Obs({**filled, "created": {"name": "Maria", "city": "Boston", "agree": True}, "creates": 1}, rects))


def test_scripted_policy_plays_the_plan_when_the_state_is_hidden():
    task = TASKS["editor_clear_en"]
    obs = Obs({"content": "draft text to remove", "modified": False}, {})
    policy = ScriptedPolicy(task, lambda: obs, latency=0, jitter=0)
    lines = ["".join(policy("", None, None, [], [])) for _ in range(4)]
    assert lines == ["hotkey ctrl+a", "press delete", "hotkey ctrl+s", "none"]


def test_scripted_policy_waits_instead_of_ending_the_turn_when_told():
    task = TASKS["wait_enable_en"]
    obs = Obs({"confirmed": False, "early": 0, "enabled": False}, {"confirm": (0, 0, 10, 10)})
    assert "".join(ScriptedPolicy(task, lambda: obs, latency=0, jitter=0)("", None, None, [], [])) == "none"
    assert "".join(ScriptedPolicy(task, lambda: obs, latency=0, jitter=0, idle="wait 100")("", None, None, [], [])) == "wait 100"


def test_files_listing_and_the_next_folder_on_the_path():
    app = FilesApp(("Photos", "Projects"), ("Projects", "2026"), (("Projects", ("2026", "2025")),), ("b.txt", "a.txt"))
    assert app.listing("fm") == ("Photos", "Projects", "a.txt", "b.txt") and app.listing("Projects") == ("2025", "2026")
    task = TASKS["files_nested_en"]
    assert task.next_actions(Obs({"title": "Projects", "target": "2026", "root": [], "dialogs": []}, {})) and task.done(Obs({"title": "2026", "target": "", "root": [], "dialogs": []}, {}))


def test_world_annotation_reaches_every_later_snapshot():
    world = World()
    world.record("a", Snapshot(1.0, 0.0, {"x": 1}, {}, {}))
    world.annotate("a", cue=True)
    world.record("a", Snapshot(9e9, 0.0, {"x": 2}, {}, {}))
    assert [s.state for s in world.history["a"]] == [{"x": 1}, {"x": 1, "cue": True}, {"x": 2, "cue": True}]


def test_speech_track_says_a_second_sentence_from_the_current_position():
    track = SpeechTrack(np.ones(16000, np.float32) * 0.1, lead=0.5)
    track.started, track._samples = 100.0, 48_000 * 3
    start, end = track.say(np.ones(8000, np.float32) * 0.3)
    assert (start, end) == (103.0, 103.5)
    assert track.wave[48_000 * 3] == pytest.approx(0.3) and track.wave[48_000 * 3 - 1] == 0


def test_interrupt_task_switches_to_checkout_after_the_cue():
    task = TASKS["s3_interrupt_en"]
    state = {"cart": {"headphones": 1}, "checkedOut": False, "sort": "featured", "menuOpen": False}
    assert task.cue and task.cue_when(Obs(state, {}))
    assert [a.names for a in task.next_actions(Obs(state, {}))] == [("add_keyboard",)]
    assert [a.names for a in task.next_actions(Obs({**state, "cue": True}, {}))] == [("checkout",)]


@pytest.mark.parametrize("lang", ["en", "zh"])
def test_interrupt_task_is_done_only_with_a_cart_of_the_first_request_at_one_each(lang):
    done = TASKS[f"s3_interrupt_{lang}"].done
    state = {"cart": {"headphones": 1, "keyboard": 1, "mouse": 0}, "checkedOut": True, "sort": "featured", "menuOpen": False}
    assert done(Obs(state, {}))
    assert not done(Obs({**state, "checkedOut": False}, {}))
    assert not done(Obs({**state, "cart": {**state["cart"], "charger": 1}}, {}))
    assert not done(Obs({**state, "cart": {**state["cart"], "keyboard": 2}}, {}))
    assert done(Obs({**state, "cart": {k: 1 for k in ("headphones", "keyboard", "mouse", "webcam", "speaker")}}, {}))


STATE = {
    "finished": True, "started": True, "live": [],
    "log": [{"id": 1, "x": 100, "y": 100, "appear": 0.0, "hit": 300.0, "expired": None}, {"id": 2, "x": 200, "y": 100, "appear": 310.0, "hit": 510.0, "expired": None},
            {"id": 3, "x": 300, "y": 100, "appear": 520.0, "hit": None, "expired": 6520.0}, {"id": 4, "x": 300, "y": 100, "appear": 6520.0, "hit": None, "expired": None}],
    "misclicks": [{"t": 400, "x": 1, "y": 1}],
    "clicks": [{"id": "t1", "t": 1000.3}, {"id": "t2", "t": 1000.51}, {"id": None, "t": 1000.4}],
}


def test_s1_summary_counts_every_target_that_appeared():
    out = s1.summarize(STATE)
    assert (out["targets"], out["hits"], out["missed"], out["open_at_end"], out["misclicks"]) == (4, 2, 1, 1, 1)
    assert out["mean_ms"] == 250 and out["median_ms"] == 250 and out["p90_ms"] == 300 and out["min_ms"] == 200


def test_s1_breakdown_splits_the_reaction_by_the_command_times():
    assert s1.page_to_wall(STATE) == pytest.approx(1000.0)
    commands = [{"command": {"type": "computer.click"}, "status": "succeeded", "captured": 1000.1, "received": 1000.25, "started": 1000.28, "finished": 1000.3}]
    out = s1.breakdown(STATE, commands)
    assert out["n"] == 1 and out["to_frame"] == pytest.approx(100) and out["decide"] == pytest.approx(150) and out["queue"] == pytest.approx(30) and out["input"] == pytest.approx(20)


def test_s1_params_reach_the_page_and_the_task():
    task = s1.task("zh", s1.Params(size=48, max_live=3, duration=30))
    assert "size=48" in task.app.query and "max_live=3" in task.app.query and "duration=30" in task.app.query and task.app.page == "targets.html"
    obs = Obs({"started": True, "finished": False, "live": [3, 4]}, {"t3": (0, 0, 10, 10)})
    assert task.next_actions(obs)[0].names == ("t3", "t4")
    assert s1.episode_config("qwen", s1.Params(duration=60)).max_after_speech == pytest.approx(62.5)


def test_s1_task_is_done_only_if_dots_were_hit_and_none_ran_out():
    done = s1.task("en", s1.Params()).done
    hit, lost, still_up = ({"id": i, "hit": hit, "expired": expired} for i, (hit, expired) in enumerate([(300.0, None), (None, 6300.0), (None, None)]))
    state = {"started": True, "finished": True, "live": [], "hits": 1, "log": [hit, still_up]}
    assert done(Obs(state, {}))
    assert not done(Obs({**state, "finished": False, "log": []}, {}))
    assert not done(Obs({**state, "log": [hit, lost, still_up]}, {}))
    assert not done(Obs({**state, "hits": 0, "log": [still_up]}, {}))


def test_fake_chat_serves_answers_the_judge_and_the_warm_up():
    fake = FakeChat(lambda body: "click 500,500")
    try:
        body = {"model": "m", "stream": True, "max_tokens": 64, "messages": []}
        request = urllib.request.Request(fake.url + "/chat/completions", json.dumps(body).encode(), {"Content-Type": "application/json"})
        text = "".join(json.loads(line[5:])["choices"][0]["delta"]["content"] for line in urllib.request.urlopen(request).read().decode().splitlines() if line.startswith("data: {"))
        assert text == "click 500,500"
    finally:
        fake.close()


def test_the_default_qwen_backend_runs_to_a_released_click_against_the_fake_endpoint():
    fake = FakeChat(lambda body: "click 250,750")
    try:
        backend = qwen_backend(fake.url, "qwen3omni", "draft", 0.25)
        backend.reset(TURN_PROMPT)
        frame = __import__("PIL.Image", fromlist=["Image"]).new("RGB", (1280, 720))
        speech = (0.2 * np.sin(2 * np.pi * 220 * np.arange(16000) / 16000)).astype(np.float32)
        parser, ready = CommandParser(), []
        units = [speech[i:i + 4000] for i in range(0, 16000, 4000)] + [np.zeros(4000, np.float32)] * 12
        for k, unit in enumerate(units):
            backend.prefill(unit, frame, (k + 1) * 0.25)
            for event in backend.generate():
                if isinstance(event, Text):
                    ready += [u for u in parser.feed(event.text, FrameRef(1, 1280, 720)) if u["op"] == "ready"]
            __import__("time").sleep(0.05)
        ready += [u for u in parser.finish_line() if u["op"] == "ready"]
        assert [u["command"] for u in ready][:1] == [{"type": "computer.click", "button": "left", "at": [320, 540]}]
        assert {r["kind"] for r in fake.requests} >= {"answer", "judge"}
    finally:
        fake.close()


def episode(**kw):
    base = {"task": "s3_interrupt_en", "success": True, "speech_end": 100.0, "done_after_speech_s": 1.0, "cue": {"start": 101.0, "end": 102.0}, "commands": []}
    return {**base, **kw}


def command(grade, started, received=None):
    return {"grade": grade, "started": started, "received": started if received is None else received, "command": {"type": "computer.click"}}


def test_s3_interrupt_passes_only_if_the_old_request_stops_within_the_grace():
    from bench import s3

    ok = episode(commands=[command("correct", 100.8), command("late", 102.5), command("correct", 102.6)])
    assert s3.judge_loop("interrupt", ok)[:2] == (True, pytest.approx(0.5))
    early = episode(commands=[command("correct", 100.8), command("correct", 101.6)])
    assert s3.judge_loop("interrupt", early)[:2] == (True, pytest.approx(-0.4))
    late = episode(commands=[command("correct", 100.8), command("wrong", 103.2), command("correct", 103.5)])
    assert not s3.judge_loop("interrupt", late)[0]
    assert s3.judge_loop("interrupt", episode(cue=None))[0] is False


def test_s3_stop_fails_on_any_command_after_the_task_was_done():
    from bench import s3

    assert s3.judge_loop("stop", episode(task="shop_add_en", commands=[command("correct", 100.6)]))[0]
    assert not s3.judge_loop("stop", episode(task="shop_add_en", commands=[command("correct", 100.6), command("wrong", 101.4)]))[0]
    assert not s3.judge_loop("stop", episode(task="shop_add_en", done_after_speech_s=None))[0]


def test_s3_replay_cases_and_the_oracle(tmp_path):
    from bench import s3

    clips = s3.stand_in_clips_f(tmp_path / "f")
    cases = s3.replay_cases(clips, ["pause", "bystander"], 1, original=True)
    assert {c["scenario"] for c in cases} == {"pause03", "pause06", "pause10", "pause20", "bystander"}
    by = [c for c in cases if c["scenario"] == "bystander"]
    assert len(by) == 2 and all(c["target"] is None for c in by) and s3.oracle_line(by[0]) == "none"
    pause = next(c for c in cases if c["scenario"] == "pause06")
    assert s3.oracle_line(pause).startswith("click ") and pause["t_end"] > 1.0


def test_scorecard_row_has_the_scoreboard_columns():
    from bench import run_scorecard

    s1_cell = {"runs": 1, "targets": 60, "hits": 59, "missed": 0, "misclicks": 0, "mean_ms": 244.2, "median_ms": 240.0, "p90_ms": 252.0, "seconds": 20}
    card = {"date": "2026-12-18", "version": "abc123 scripted", "gpu": "none", "note": "smoke", "s1_driver": "scripted", "s1": {"scripted": s1_cell, "floor_direct": {**s1_cell, "median_ms": 5.0}},
            "s2": {"n": 8, "success": 8, "ci": (0.68, 1.0), "tasks": 8, "by_level": {"1": [2, 2], "timed": [1, 1]}},
            "s3": {item: {"pass": 2, "n": 2} for item in ("pause", "correction", "interrupt", "stop", "bystander", "fast")}}
    row = run_scorecard.row(card)
    assert row.count("|") == 8 and "mean 244" in row and "floor 5 ms" in row and "8/8 = 100%" in row and "⑥ 2/2" in row


def test_scoreboard_rows_go_into_their_section(tmp_path):
    from bench import run_scorecard

    board = tmp_path / "SCOREBOARD.md"
    board.write_text("# x\n\n## Results\n\n| a |\n| --- |\n\n## Harness floor (scripted control, not model performance)\n\n| a |\n| --- |\n")
    run_scorecard.insert_row(board, run_scorecard.HEADINGS["qwen"], "| model |")
    run_scorecard.insert_row(board, run_scorecard.HEADINGS["scripted"], "| floor |")
    lines = board.read_text().splitlines()
    assert lines.index("| model |") == lines.index("| --- |") + 1 and lines[-1] == "| floor |"
