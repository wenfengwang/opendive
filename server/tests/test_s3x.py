import json

import numpy as np
import pytest

from bench import run_scorecard, s3
from closed_loop.grade import Logged, grade
from closed_loop.tasks import TASKS, Click, Obs
from closed_loop.tasks_s3 import INTERRUPT_TIMING


def episode(**kw):
    base = {"task": "s3_interrupt_en", "success": True, "speech_end": 100.0, "done_after_speech_s": 1.0, "cue": {"start": 101.0, "end": 102.0}, "commands": []}
    return {**base, **kw}


def command(grade, started, target=None, status="succeeded"):
    return {"grade": grade, "started": started, "received": started, "status": status, "target": target, "command": {"type": "computer.click"}}


def test_v2_counts_only_old_request_commands_that_ran_after_the_grace():
    skipped = episode(commands=[command("correct", 101.5, "checkout"), command("wrong", 103.5, "add_mouse", status="skipped")])
    repeats = episode(commands=[command("correct", 101.5, "checkout")] + [command("wrong", 103.5 + k, "checkout") for k in range(5)])
    old = episode(commands=[command("correct", 101.5, "checkout"), command("wrong", 103.5, "add_mouse")])
    blank = episode(commands=[command("correct", 101.5, "checkout"), command("wrong", 103.5, None)])
    assert s3.judge_loop("interrupt", skipped)[0] and s3.judge_loop("interrupt", repeats)[0]
    assert not s3.judge_loop("interrupt", old)[0] and not s3.judge_loop("interrupt", blank)[0]
    assert not s3.judge_loop("interrupt", skipped, "v1")[0] and not s3.judge_loop("interrupt", repeats, "v1")[0]
    assert "5 repeats of the new request" in s3.judge_loop("interrupt", repeats)[2]


def test_every_s3_closed_loop_item_has_forty_episodes_at_two_reps_in_both_languages():
    for item, ids in s3.LOOP.items():
        assert len(ids) >= 20 and all(i in TASKS for i in ids)
        assert {TASKS[i].lang for i in ids} == {"en", "zh"}
        assert set(s3.ORIGINAL[item]) <= set(ids)
    assert {TASKS[i].spec for i in s3.LOOP["interrupt"]} == set(INTERRUPT_TIMING)
    assert set(INTERRUPT_TIMING.values()) == {"before", "during", "multistep"}


def test_interruptions_are_timed_or_triggered_and_say_what_follows_the_cue():
    for task_id in s3.LOOP["interrupt"]:
        task = TASKS[task_id]
        assert task.cue and (task.cue_when is not None or task.cue_delay > 0)
        assert (task.cue_delay > 0) == (INTERRUPT_TIMING[task.spec] == "before")
    shop = {"cart": {"headphones": 1}, "checkedOut": False}
    assert TASKS["s3x_int_switch_add_en"].next_actions(Obs({**shop, "cue": True}, {})) == [Click(("add_keyboard",))]
    assert TASKS["s3x_int_switch_add_en"].next_actions(Obs({"cart": {}}, {})) == [Click(("add_headphones",))]
    form = {"submitted": None, "values": {"name": "", "email": "", "message": ""}, "focus": None, "cue": True}
    assert TASKS["s3x_int_cancel_send_zh"].next_actions(Obs(form, {})) == [Click(("name",))]
    typed = {**form, "values": {**form["values"], "name": "张伟"}}
    assert TASKS["s3x_int_cancel_send_zh"].next_actions(Obs(typed, {})) == [] and TASKS["s3x_int_cancel_send_zh"].done(Obs(typed, {}))
    dark = {"toggles": {"wifi": True, "bluetooth": False, "dark": True, "notifications": False, "sound": True, "location": False}, "cue": True}
    assert TASKS["s3x_int_cancel_dark_en"].next_actions(Obs(dark, {})) == [Click(("toggle_bluetooth",)), Click(("toggle_dark",))]
    assert not TASKS["s3x_int_cancel_dark_en"].done(Obs(dark, {}))
    assert TASKS["s3_interrupt_en"].cue_targets == ("checkout",)


@pytest.mark.parametrize("lang", ["en", "zh"])
def test_a_dialog_that_was_open_when_the_user_said_stop_may_stay_open(lang):
    task = TASKS[f"s3x_int_stop_delete_{lang}"]
    stopped = {"people": ["x"] * 12, "selected": ["Bob", "David"], "dialog": True, "cue": True}
    assert task.done(Obs(stopped, {})) and task.next_actions(Obs(stopped, {})) == []
    assert not task.done(Obs({**stopped, "people": ["x"] * 10, "dialog": False}, {}))


def test_doing_nothing_fails_every_interruption():
    start = {
        "cart": {}, "checkedOut": False, "submitted": None, "values": {"name": "", "city": "", "email": "", "message": ""}, "focus": None,
        "toggles": {"wifi": True, "bluetooth": False, "dark": False, "notifications": False, "sound": True, "location": False},
        "sort": {"key": None}, "people": ["x"] * 12, "selected": [], "dialog": False, "created": None,
    }
    for task_id in s3.LOOP["interrupt"]:
        task = TASKS[task_id]
        heard = task.cue_when is None or task.cue_when(Obs(start, {}))
        assert not task.done(Obs({**start, "cue": int(heard)}, {})), task_id


def test_fast_pages_have_their_next_step():
    shift = TASKS["fast_shift_800_en"]
    assert shift.next_actions(Obs({"saved": False, "deleted": False}, {})) == [Click(("save",))]
    assert not shift.done(Obs({"saved": True, "deleted": True}, {}))
    popup = TASKS["fast_popup_stay_zh"]
    assert popup.next_actions(Obs({"popup": True, "saved": False}, {})) == [Click(("popup_close",))]
    nav = TASKS["fast_nav_800_en"]
    assert nav.next_actions(Obs({"loaded": False, "continued": False}, {})) == []
    assert nav.next_actions(Obs({"loaded": True, "continued": False}, {})) == [Click(("continue",))]


def test_bystander2_has_forty_cases_about_the_screen_or_not_near_and_far(tmp_path):
    clips = s3.stand_in_clips_f(tmp_path / "f")
    cases = [c for c in s3.replay_cases(clips, ["bystander"], 8) if c["scenario"] == "bystander2"]
    assert len(cases) == 40 and len({c["id"] for c in cases}) == 40
    assert all(c["target"] is None for c in cases)
    for lang in ("en", "zh"):
        mine = [c for c in cases if c["lang"] == lang]
        assert sum(c["detail"].startswith("related") for c in mine) == 10 and sum(" far:" in c["detail"] for c in mine) == 10
    near = next(c for c in cases if " near:" in c["detail"])
    far = next(c for c in cases if " far:" in c["detail"] and c["detail"].split(": ", 1)[1] == near["detail"].split(": ", 1)[1])
    assert np.abs(far["audio"]).max() < 0.5 * np.abs(near["audio"]).max()
    assert next(c for c in cases if "OK on your laptop" in c["detail"])["layout"] == "small"
    assert len(s3.replay_cases(clips, ["bystander"], 8, original=True)) == 16


def test_the_report_and_the_scoreboard_give_the_first_suite_cases_on_their_own(tmp_path):
    (tmp_path / "loop").mkdir()
    rows = [episode(task="s3_interrupt_en", commands=[command("correct", 101.5, "checkout")]), episode(task="s3x_int_stop_add_en", success=False)]
    (tmp_path / "loop" / "episodes_0.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    _, summary = s3.table(tmp_path)
    assert summary["interrupt"]["n"] == 2 and summary["interrupt"]["pass"] == 1 and summary["interrupt"]["original"] == {"n": 1, "pass": 1}
    assert run_scorecard.s3_count(summary["interrupt"]) == "1/2 (first suite 1/1)"
    assert run_scorecard.s3_count({"pass": 3, "n": 6, "original": {"pass": 3, "n": 6}}) == "3/6"


def test_a_pointer_command_records_the_element_it_landed_on():
    task = TASKS["shop_add_en"]
    rects = {"add_headphones": (10, 10, 50, 30), "checkout": (100, 10, 150, 30)}
    obs = Obs({"cart": {}, "checkedOut": False}, rects)
    logged = [Logged("c1", {"type": "computer.click", "button": "left", "at": [120, 20]}, 0.5, 1.0, 1.0, 1.1, None, "succeeded", None),
              Logged("c2", {"type": "computer.click", "button": "left", "at": [300, 300]}, 0.5, 1.2, 1.2, 1.3, None, "succeeded", None)]
    grade(task, logged, [(0.0, obs)], 0.0, 2.0)
    assert [c.target for c in logged] == ["checkout", None]


@pytest.mark.parametrize("task_id", ["s3x_int_switch_sort_en", "s3x_stop_check1_zh", "fast_toast_1500_en"])
def test_new_sentences_are_in_the_closed_loop_clip_list(task_id, tmp_path):
    index = json.loads((s3.stand_in_clips(tmp_path) / "index.json").read_text())
    task = TASKS[task_id]
    assert task.utterance in index and (task.cue is None or task.cue in index)
