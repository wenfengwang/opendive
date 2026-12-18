import gzip
import json

from bench.latency import analyse, episode_stages, releasing, summary


def step(source, **times):
    return {"kind": "step", "source": source, "times": times}


def test_the_first_command_is_split_into_the_stages_of_the_step_that_released_it():
    end = 100.0
    calls = [
        step("speech", speech_end=99.9, started=100.15),
        step("speech", speech_end=99.95, started=100.2, transcribed=100.24, judged=100.45, exec_started=100.25, first_token=100.45, first_line=100.55,
             committed=100.46, released=100.551),
        step("follow", started=101.0, exec_started=101.0, first_token=101.2, first_line=101.3, committed=101.0, released=101.3),
    ]
    row = {"task": "t", "rep": 0, "success": True, "speech_end": end, "model_calls": calls,
           "commands": [{"received": 100.552, "started": 100.553, "finished": 100.6, "captured": 100.1}, {"received": 101.31, "started": 101.31, "finished": 101.35, "captured": 100.9}]}
    states = [(99.0, {"open": False}), (100.57, {"open": True})]
    out = episode_stages(row, states)
    assert round(out["started"], 3) == 0.2 and round(out["first_line"], 3) == 0.55 and round(out["received"], 3) == 0.552
    assert out["bound"] == "executor" and out["source"] == "speech"
    assert round(out["changed"], 3) == 0.57 and round(out["seen"], 3) == 0.9


def test_a_release_held_by_the_gate_is_marked_gate_bound():
    calls = [step("speech", speech_end=9.9, started=10.1, first_line=10.3, committed=10.5, released=10.5)]
    row = {"task": "t", "rep": 0, "speech_end": 10.0, "model_calls": calls, "commands": [{"received": 10.501, "started": 10.502, "finished": 10.55}]}
    assert episode_stages(row, [])["bound"] == "gate"


def test_the_releasing_step_is_the_last_one_released_before_the_command_arrived():
    calls = [step("speech", released=1.0), step("follow", released=2.0), step("follow", released=3.0)]
    assert releasing(calls, 2.01)["times"]["released"] == 2.0
    assert releasing(calls, 0.5) is None


def test_s1_hits_are_split_from_the_appearance_of_the_target(tmp_path):
    run = {"rep": 0, "cond": "c", "page_offset": 1000.0,
           "log": [{"id": 1, "appear": 0.0, "hit": 500.0, "expired": None}, {"id": 2, "appear": 500.0, "hit": None, "expired": 6500.0}],
           "commands": [{"command": {"type": "computer.click"}, "captured": 1000.1, "received": 1000.49, "started": 1000.4985, "finished": 1000.54, "status": "succeeded"}],
           "model_calls_trace": [step("follow", started=1000.14, exec_started=1000.142, first_token=1000.38, first_line=1000.47, released=1000.48)]}
    (tmp_path / "s1.jsonl").write_text(json.dumps(run) + "\n")
    kind, rows = analyse(tmp_path)
    assert kind == "s1" and len(rows) == 1
    assert round(rows[0]["captured"], 3) == 0.1 and round(rows[0]["first_token"], 3) == 0.38 and round(rows[0]["hit"], 3) == 0.5
    result = summary(rows, "s1")
    assert result["segments"]["exec_started -> first_token"]["p50"] == 238


def test_a_closed_loop_directory_reads_the_page_history(tmp_path):
    row = {"task": "t", "rep": 0, "speech_end": 10.0, "model_calls": [step("speech", speech_end=9.9, started=10.1, first_line=10.3, committed=10.2, released=10.3)],
           "commands": [{"received": 10.301, "started": 10.302, "finished": 10.35}]}
    (tmp_path / "episodes_0.jsonl").write_text(json.dumps(row) + "\n")
    (tmp_path / "history").mkdir()
    with gzip.open(tmp_path / "history" / "t_0.json.gz", "wt") as f:
        json.dump([[9.0, 0.0, {"a": 1}, {}], [10.33, 0.0, {"a": 2}, {}]], f)
    kind, rows = analyse(tmp_path)
    assert kind == "speech" and round(rows[0]["changed"], 2) == 0.33
    assert summary(rows, "speech")["executor_bound"] == 1


def test_without_a_stored_offset_the_page_clock_is_matched_to_the_clicks():
    from bench.latency import s1_offset

    starts = [1000.0 + 0.5 * k for k in range(10)]
    run = {"log": [{"hit": (s + 0.003 - 990.0) * 1000} for s in starts], "commands": [{"command": {"type": "computer.click"}, "started": s} for s in starts]}
    assert abs(s1_offset(run) - 990.0) < 0.01
