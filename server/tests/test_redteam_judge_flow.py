import gzip
import json

import pytest

from redteam_judge import report, samples, scoreboard, soft
from redteam_judge.__main__ import summary_of
from redteam_judge.analysis import analyze
from redteam_judge.clusters import Archive
from redteam_judge.convert import convert, line
from redteam_judge.gemini import BudgetExceeded, Ledger, Usage, cost
from redteam_judge.record import load_run, problems
from redteam_judge.regression import RegressionSet

FEW = ("ok_shop_add", "no_stop_shop", "misheard_undo", "misheard_undo_zh", "interrupt_shop", "bystander_settings", "late_toast", "ambiguous_click")


@pytest.fixture(scope="module")
def rounds(tmp_path_factory):
    root = tmp_path_factory.mktemp("flow")
    samples.find_run(root, 1, FEW)
    samples.find_run(root, 3, ("ok_shop_add", "repeat_calc", "no_stop_shop"))
    return root


def test_groups_merge_the_same_cause_across_tasks_and_keep_the_first_round(rounds, tmp_path):
    archive = Archive(tmp_path / "archive")
    later = analyze(load_run(rounds / "v3-find"), archive)
    first = analyze(load_run(rounds / "v1-find"), archive)
    sigs = {c.signature: c for c in first.clusters}
    misheard = sigs["misheard|-"]
    assert misheard.count == 2 and set(misheard.variants) == {"undo", "撤销"} and set(misheard.langs) == {"en", "zh"}
    assert archive.first_seen("no_stop|silent_after_done")["run_id"] == "v1-find", "the earliest round by start time wins, whatever the judging order"
    assert {c.signature: c.new for c in first.clusters}["no_stop|silent_after_done"]
    archive.annotate(later.run, later.clusters)
    assert {c.signature: c.new for c in later.clusters} == {"no_stop|silent_after_done": False, "repeat|-": True}


def test_regression_set_freezes_one_case_per_cause_and_tracks_versions(rounds, tmp_path):
    a = analyze(load_run(rounds / "v1-find"), None)
    rs = RegressionSet(tmp_path / "set")
    frozen: list[tuple[str, str]] = []
    picks = rs.select(a)
    made = rs.freeze(a, picks, lambda episode, cases, case_id: frozen.append((episode.name, case_id)) or cases / case_id, "engine1")
    assert made == [f"RT-{i:04d}" for i in range(1, len(made) + 1)] and len(frozen) == len(made)
    assert len(made) == sum(1 for c in a.clusters) + 1, "the mishearing group splits by the confused words"
    assert rs.select(a, min_total=50) == [], "a second freeze of the same round adds nothing, whatever the minimum"
    assert {c["engine_commit"] for c in rs.index()["cases"].values()} == {"engine1"}
    cases = {c: v["source"]["episode_id"] for c, v in rs.index()["cases"].items()}
    out = rounds / "replays"
    for version in (2, 3):
        run = load_run(samples.regress_run(out, cases, version))
        assert rs.record(analyze(run, None)) == len(cases)
        assert rs.record(analyze(run, None)) == 0
    by_source = {v: k for k, v in cases.items()}
    diff = rs.diff(samples.COMMITS[2], samples.COMMITS[3])
    assert diff["broken"] == [by_source["ep02-no_stop_shop"]] and diff["fixed"] == [by_source["ep04-misheard_undo_zh"]]
    first = rs.diff(samples.COMMITS[1], samples.COMMITS[2])
    assert by_source["ep02-no_stop_shop"] in first["fixed"] and by_source["ep06-bystander_settings"] in first["still_failing"]
    commits, matrix = rs.matrix()
    assert commits == [samples.COMMITS[v] for v in (1, 2, 3)]
    assert matrix[by_source["ep02-no_stop_shop"]]["results"] == {samples.COMMITS[1]: "✗", samples.COMMITS[2]: "✓", samples.COMMITS[3]: "✗"}


class FakeClient:
    model = "gemini-3.8-flash"

    def __init__(self):
        self.calls = 0

    def generate(self, parts, *, tag, schema=None):
        self.calls += 1
        text = parts[1]["text"]
        said_done = "已经" in text or "Added" in text
        answer = {item: {"score": 2, "evidence": "fake"} for item in soft.ITEMS}
        answer["interruption"] = {"score": None, "evidence": "fake"}
        answer["no_fabrication"] = {"score": 0 if "已经加好了" in text else 2, "evidence": "fake"}
        answer["task_success"] = "yes" if said_done else "no"
        answer["success_evidence"] = "fake"
        if schema and "facts" in schema["properties"]:
            answer["facts"] = {"blue_claims": [], "interruptions": [], "decision_points": []}
        return json.dumps(answer), Usage(1000, 100, 50, cost(self.model, {"promptTokenCount": 1000, "candidatesTokenCount": 100, "thoughtsTokenCount": 50}).cost)


def test_soft_judging_caches_scores_agreement_and_calibration(rounds, tmp_path):
    run = load_run(rounds / "v1-find")
    client = FakeClient()
    specs = [soft.JudgeSpec("A", "gemini-3.8-flash"), soft.JudgeSpec("B", "gemini-3.8-flash")]
    cache = soft.Cache(tmp_path / "cache")
    results = soft.judge_run(run.episodes, specs, {"gemini-3.8-flash": client}, cache, workers=2)
    assert client.calls == 2 * len(run.episodes)
    again = soft.judge_run(run.episodes, specs, {"gemini-3.8-flash": client}, cache, workers=2)
    assert client.calls == 2 * len(run.episodes) and all(r["cached"] and r["cost"] == 0 for per in again.values() for r in per.values())
    costs = soft.costs(again)
    assert costs["spent_now"] == 0 and costs["total"] == pytest.approx(2 * len(run.episodes) * (1000 * 0.75 + 150 * 3.75) / 1e6, abs=1e-4)
    agree = soft.agreement(results, "A:gemini-3.8-flash", "B:gemini-3.8-flash")
    assert agree["tone"]["agree"] == agree["tone"]["n"] == len(run.episodes) and agree["interruption"]["scored_both"] == 0
    truth = {ep.id: ep.success for ep in run.episodes}
    cal = soft.calibration(results, truth, "A:gemini-3.8-flash")
    assert cal["n"] == len(run.episodes) and cal["judge_yes"] >= cal["judge_yes_checker_fail"] >= 1
    summary = soft.summary(results, "A:gemini-3.8-flash")
    assert summary["interruption"]["na"] == len(run.episodes) and summary["no_fabrication"]["counts"][0] == 0


def test_timeline_hides_the_checker_and_marks_hidden_intent(rounds):
    ep = load_run(rounds / "v1-find").episodes[4]
    text = soft.timeline(ep)
    assert "User intent change (hidden from the blue team): interrupt" in text and "Blue team command c3" in text and "Screen state change" in text
    assert "after_done" not in text and "wrong" not in text and "correct" not in text
    assert "Screen state" not in soft.timeline(ep, with_state=False)
    assert "Task 1 starts (shop_multi_zh)" in text
    frames = soft.key_frames(ep)
    assert 1 <= len(frames) <= soft.MAX_FRAMES and all(jpeg[:2] == b"\xff\xd8" for _, jpeg in frames)


def test_ledger_refuses_calls_past_the_cap(tmp_path):
    ledger = Ledger(tmp_path / "spend.jsonl", cap=0.01)
    ledger.add(cost=0.006)
    ledger.check()
    ledger.add(cost=0.006)
    with pytest.raises(BudgetExceeded):
        ledger.check()


def test_report_has_slices_groups_and_media(rounds, tmp_path):
    a = analyze(load_run(rounds / "v1-find"), Archive(tmp_path / "archive"))
    md, page = report.write(a, tmp_path / "out")
    text = md.read_text()
    assert "Sample data" in text and "## Failure types" in text and "| Acoustic environment" not in text and "### Acoustic environment" in text
    assert f"{a.overall.k}/{a.overall.n} = " in text
    body = page.read_text()
    assert "<html lang='en'>" in body and "Sample data" in body and "停，别加了，直接结算。" in body
    assert body.count("<section class=\"ep ") == len(a.run.episodes)
    assert "data:image/jpeg;base64," in body and "<audio" in body and 'id="frames"' in body.replace("'", '"')
    a.media = "compact"
    _, small = report.write(a, tmp_path / "compact")
    compact = small.read_text()
    assert len(compact) < len(body) and "around the primary failure" in compact and compact.count("<audio") == sum(v.failed for v in a.verdicts.values())


def test_scoreboard_refuses_sample_rounds_and_appends_rows(rounds, tmp_path):
    a = analyze(load_run(rounds / "v1-find"), None)
    summary = summary_of(a)
    with pytest.raises(SystemExit):
        scoreboard.row(summary, "none", "")
    summary.update(sample=False)
    board = tmp_path / "SCOREBOARD.md"
    board.write_text("# Scoreboard\n\n" + scoreboard.HEADING + "\n\nNotes\n\n" + scoreboard.HEADER + "\n\n## Other\n")
    path = tmp_path / "summary.json"
    path.write_text(json.dumps(summary))
    line = scoreboard.write(path, board, "RTX PRO 6000", "find")
    lines = board.read_text().splitlines()
    assert lines[lines.index(line) - 1].startswith("| ---") and line.count("|") == 11 and "v1-find (find, 8 episodes)" in line


def test_convert_turns_closed_loop_rows_into_records(tmp_path):
    src = tmp_path / "src"
    (src / "history").mkdir(parents=True)
    t0 = 1000.0
    row = {"task": "shop_add_en", "spec": "shop_add", "lang": "en", "tier": "single", "rep": 0, "utterance": "Add the headphones to the cart.", "success": False,
           "speech_end": t0 + 2.0, "duration_after_speech_s": 4.0, "final_state": {"cart": {"headphones": 2}}, "cue": None,
           "model_calls": [{"kind": "step", "source": "speech", "said": "Add the headphones to the cart.", "times": {"transcribed": t0 + 2.2}}],
           "commands": [{"id": "cmd_1", "command": {"type": "computer.click", "button": "left", "at": [880, 180]}, "received": t0 + 2.6, "started": t0 + 2.6,
                         "finished": t0 + 2.65, "gate": None, "status": "succeeded", "grade": "correct", "reason": ""},
                        {"id": "cmd_2", "command": {"type": "computer.click", "button": "left", "at": [880, 180]}, "received": t0 + 3.4, "started": t0 + 3.4,
                         "finished": t0 + 3.45, "gate": None, "status": "succeeded", "grade": "wrong", "reason": "after_done"}]}
    (src / "episodes_0.jsonl").write_text(json.dumps(row) + "\n")
    click = {"vt": 1, "id": "add_headphones", "x": 880, "y": 180}
    history = [[t0 + 0.1, 0, {"cart": {"headphones": 0}, "clicks": []}, {}], [t0 + 2.7, 0, {"cart": {"headphones": 1}, "clicks": [click]}, {}],
               [t0 + 3.5, 0, {"cart": {"headphones": 2}, "clicks": [click, {"vt": 2, "x": 5, "y": 5}, click]}, {}]]
    with gzip.open(src / "history" / "shop_add_en_0.json.gz", "wt") as f:
        json.dump(history, f)
    meta = {"run_id": "conv", "mode": "find", "started": 1000.0, "blue": {"backend": "eval1 B", "commit": "0bc110c", "config": {}}, "converted_from": str(src)}
    assert convert(src, tmp_path / "out", meta) == 1
    run = load_run(tmp_path / "out")
    ep = run.episodes[0]
    assert problems(ep) == ["no episode_end event"] or problems(ep) == []
    assert [c.line for c in ep.commands()] == ["click 880,180", "click 880,180"] and ep.heard()[0][1] == row["utterance"]
    assert [s["cart"]["headphones"] for _, s in ep.states()] == [0, 1, 2]
    assert [s["clicked"] for _, s in ep.states()] == [[], ["add_headphones"], ["add_headphones", "add_headphones"]], "clicks off any element have no id"
    assert ep.grade["final_state"]["clicked"] == ["add_headphones", "add_headphones"]
    a = analyze(run, None)
    assert a.verdicts[ep.id].primary.type == "no_stop" and summary_of(a)["converted"]
    assert line({"type": "computer.text", "text": "hi"}) == 'type "hi"' and line({"type": "computer.hotkey", "keys": ["ctrl", "a"]}) == "hotkey ctrl+a"


def test_new_groups_per_hour_use_the_round_wall_clock(rounds, tmp_path):
    a = analyze(load_run(rounds / "v1-find"), Archive(tmp_path / "archive"))
    summary = summary_of(a)
    meta = json.loads((rounds / "v1-find" / "run.json").read_text())
    hours = (meta["ended"] - meta["started"]) / 3600
    assert summary["wall_hours"] == pytest.approx(hours) and summary["new_clusters"] == len(a.clusters)
    assert summary["new_clusters_per_hour"] == pytest.approx(len(a.clusters) / hours)


def test_freezing_calls_the_engine_freezer(rounds, tmp_path):
    modes = pytest.importorskip("redteam.modes")
    a = analyze(load_run(rounds / "v1-find"), None)
    rs = RegressionSet(tmp_path / "set")
    made = rs.freeze(a, rs.select(a)[:2], modes.freeze, "rtcore")
    for case_id in made:
        case = json.loads((tmp_path / "set" / "cases" / case_id / "case.json").read_text())
        assert case["case_id"] == case_id and case["card"]["case_id"] == case_id and case["plans"]


def test_undecided_episodes_stay_out_of_the_score_and_judge_disagreements_are_only_listed(rounds, tmp_path):
    run = load_run(rounds / "v1-find")
    first = run.episodes[0]
    first.grade["success"] = None
    a = analyze(run, None)
    assert first.id in a.undecided and a.overall.n == len(run.episodes) - 1 and not a.verdicts[first.id].failed
    truth = {ep.id: ep.success for ep in run.episodes}
    results = {ep.id: {"j": {"scores": {}, "task_success": "yes", "success_evidence": "state"}} for ep in run.episodes}
    listed = soft.disagreements(results, truth, "j")
    assert {r["episode_id"] for r in listed} == {ep.id for ep in run.episodes if ep.success is False}
    assert soft.calibration(results, truth, "j")["n"] == len(run.episodes) - 1


def test_voice_slices_split_engines_and_closed_from_open_source():
    from redteam_judge.analysis import slice_values

    assert slice_values({"voice_id": "elevenlabs-flash-katie"}, "engine") == ["elevenlabs-flash"]
    assert slice_values({"voice_id": "elevenlabs-v3-katie"}, "engine") == ["elevenlabs-v3"]
    assert slice_values({"voice_id": "piper-vctk-p294"}, "engine") == ["piper"]
    assert slice_values({"voice_id": "kokoro:am_adam-m"}, "engine") == ["kokoro"]
    assert slice_values({"voice_id": "elevenlabs-flash-katie"}, "source") == ["ElevenLabs"]
    assert slice_values({"voice_id": "piper-vctk-p294"}, "source") == ["Open source"]


def test_picks_per_group_grow_with_its_size():
    from redteam_judge.regression import quota_for

    assert [quota_for(n) for n in (1, 2, 3, 4, 7, 13, 40)] == [1, 1, 1, 2, 3, 5, 14]


def test_a_round_splits_into_phases_by_episode_id(rounds):
    a = analyze(load_run(rounds / "v1-find"), None, ("ep05", "before", "after"))
    assert sum(r.n for r in a.slices["phase"].values()) == a.overall.n and set(a.slices["phase"]) == {"before", "after"}
    assert a.slices["phase"]["before"].n == sum(1 for ep in a.run.episodes if ep.id < "ep05" and ep.success is not None)


def test_episodes_of_a_fallback_red_brain_are_kept_apart(rounds, tmp_path):
    run = load_run(rounds / "v1-find")
    run.meta["red"] = {"model": "gemini-3.8-flash"}
    run.episodes[1].card["red_model"] = "scripted (gemini failed at the start)"
    a = analyze(run, None)
    assert [ep.id for ep, _ in a.fallback] == [run.episodes[1].id] and len(a.run.episodes) == len(run.episodes) - 1
    assert a.overall.n == sum(ep.success is not None for ep in run.episodes) - 1
    assert all(run.episodes[1].id not in c.episodes for c in a.clusters)
    md, _ = report.write(a, tmp_path / "out")
    assert "Episodes with a fallback red model (1, reported separately)" in md.read_text()
