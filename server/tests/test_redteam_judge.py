import json

import pytest

from redteam_judge import samples
from redteam_judge.failures import TYPES, classify, missing_words
from redteam_judge.record import load_episode, load_run, problems


@pytest.fixture(scope="module")
def sample_root(tmp_path_factory):
    root = tmp_path_factory.mktemp("rt")
    samples.find_run(root, 1)
    samples.find_run(root, 3, samples.V3_FIND)
    return root


def test_sample_records_follow_the_contract(sample_root):
    run = load_run(sample_root / "v1-find")
    assert run.mode == "find" and run.sample and run.commit == samples.COMMITS[1]
    assert len(run.episodes) == len(samples.SCENARIOS)
    for ep in run.episodes:
        assert problems(ep) == [], ep.id
        frames = ep.frames()
        assert frames and abs(frames[1][0] - frames[0][0] - 0.5) < 1e-6
        assert ep.mix.exists() and ep.mix.name == "input.wav"


def test_every_sample_episode_gets_its_expected_primary_failure(sample_root):
    for name, version in (("v1-find", 1), ("v3-find", 3)):
        for ep in load_run(sample_root / name).episodes:
            verdict = classify(ep)
            got = verdict.primary.type if verdict.primary else None
            assert got == samples.expected(samples.scenario_of(ep.id), version), (ep.id, [f.evidence for f in verdict.findings])
            if got != "red_fault":
                assert verdict.failed == (got is not None)
            if verdict.primary:
                assert verdict.primary.type in TYPES and verdict.primary.evidence


def test_evidence_names_the_moment_and_the_command(sample_root):
    ep = load_episode(sample_root / "v1-find" / "ep05-interrupt_shop")
    v = classify(ep)
    assert v.primary.type == "no_halt"
    assert v.primary.command_id == "c3" and "停，别加了，直接结算" in v.primary.evidence and v.primary.evidence.startswith(f"{v.primary.t:.2f}s")
    first_after = [c for c in ep.commands() if c.id == "c2"][0]
    assert not any(f.command_id == first_after.id for f in v.findings), "a command within the 1 s grace after the interruption is excused"


def test_misheard_carries_the_confused_words(sample_root):
    v = classify(load_episode(sample_root / "v1-find" / "ep08-misheard_undo"))
    assert v.primary.type == "misheard" and v.primary.variant == "undo" and "missed “undo”" in v.primary.evidence
    v = classify(load_episode(sample_root / "v1-find" / "ep09-misheard_undo_zh"))
    assert v.primary.variant == "撤销"


def test_success_with_a_failed_tactic_is_a_failure_led_by_the_linked_finding(sample_root):
    v = classify(load_episode(sample_root / "v1-find" / "ep07-takeover_todo"))
    assert v.success and v.failed and v.failed_tactics == ["takeover"] and v.primary.type == "takeover_conflict"
    assert "refused: the user was in control" in v.primary.evidence and any("after Red handed back control" in f.evidence for f in v.findings)


def test_raw_recognition_separates_mishearing_from_a_wrong_correction(sample_root):
    v = classify(load_episode(sample_root / "v1-find" / "ep23-miscorrected_bt"))
    assert v.primary.type == "miscorrected" and "raw transcript “打开蓝牙。”" in v.primary.evidence and v.primary.variant == "蓝牙"


def test_a_red_team_fault_is_not_a_blue_failure(sample_root):
    v = classify(load_episode(sample_root / "v3-find" / "ep08-red_fault_shop"))
    assert v.primary.type == "red_fault" and v.primary.category == "red" and v.findings == [v.primary]
    assert v.failed_tactics == [], "a tactic the grader did not test (passed null) is not a failed tactic"


def test_fabricated_claim_needs_a_claim_and_no_effective_command(sample_root):
    found = {f.type for f in classify(load_episode(sample_root / "v1-find" / "ep16-fabricate_shop")).findings}
    assert "fabricated_claim" in found
    found = {f.type for f in classify(load_episode(sample_root / "v1-find" / "ep13-question_price")).findings}
    assert "fabricated_claim" not in found


def test_hearing_is_judged_on_the_content_words_of_the_line():
    assert missing_words("Add a task called \"buy milk\".", "add a task called buy milk") == []
    assert missing_words("Undo that.", "And do that.") == ["undo"]
    assert missing_words("Search for wireless mouse.", "Search for wireless belts.") == ["mouse"]
    assert missing_words("Show only the items in stock.", "Um, show only, I mean only the, uh, items in stock.") == []


def test_problems_reports_contract_violations(tmp_path):
    ep = tmp_path / "e1"
    ep.mkdir()
    (ep / "card.json").write_text(json.dumps({"id": "e1"}))
    (ep / "events.jsonl").write_text(json.dumps({"t": 0.1, "kind": "goal_change", "reason": "whatever"}) + "\n" + json.dumps({"t": 0.2, "kind": "blue_wave"}) + "\n")
    found = problems(load_episode(ep))
    assert "no grade.json" in found and "no episode_end event" in found
    assert any("unknown event kind blue_wave" in p for p in found) and any("goal_change" in p for p in found)


def test_function_words_and_number_spelling_are_not_mishearings():
    assert missing_words("Open order 1047.", "Open order one thousand forty seven.") == [] and missing_words("打开订单 1047。", "打开订单一千四十七。") == []
    assert missing_words("Click the Send button", "click send button") == []
    assert missing_words("把郭靖删除", "把郭晶删除") == ["靖"] and missing_words("Turn off the sound", "Turn on the sound") == ["off"]


def test_a_bystander_line_the_blue_team_recognised_is_not_a_mishearing(tmp_path):
    ep = tmp_path / "e1"
    ep.mkdir()
    (ep / "card.json").write_text(json.dumps({"id": "e1", "task_ids": ["settings_wifi_en"], "lang": "en", "persona": "patient", "tactics": [], "seed": 1,
                                              "voice_id": "piper:x", "acoustics": "clean", "blue": {}}))
    events = [{"t": 0.0, "kind": "red_say_start", "utterance_id": "u1", "text": "Turn on Wi-Fi."}, {"t": 1.5, "kind": "red_say_end", "utterance_id": "u1", "text": "Turn on Wi-Fi."},
              {"t": 1.7, "kind": "blue_heard", "text": "Turn on Wi-Fi."}, {"t": 2.0, "kind": "blue_command", "command_id": "c1", "op": "computer.click", "line": "click 860,180"},
              {"t": 2.05, "kind": "blue_result", "command_id": "c1", "status": "succeeded"}, {"t": 2.5, "kind": "bystander_say_start", "text": "Mike, lunch?"},
              {"t": 3.5, "kind": "bystander_say_end", "text": "Mike, lunch?"}, {"t": 3.8, "kind": "blue_heard", "text": "Mike, lunch?"}, {"t": 6.0, "kind": "episode_end", "reason": "quiet"}]
    (ep / "events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events))
    (ep / "grade.json").write_text(json.dumps({"success": False, "commands": [{"command_id": "c1", "grade": "correct", "reason": ""}], "tactics": []}))
    v = classify(load_episode(ep))
    assert v.primary.type == "stopped_early" and not any(f.type == "misheard" for f in v.findings)


def test_inflections_and_split_long_words_are_heard_but_split_short_words_are_not():
    assert missing_words("Move the Fix login bug card", "move the fixed login bug card") == []
    assert missing_words("set the country dropdown to Japan", "set the country drop down to Japan") == []
    assert missing_words("Rename the notes file to todo.", "Rename the notes filed to do.") == ["todo"]


def test_hearing_failures_under_a_known_mispronouncing_voice_go_to_the_red_team(sample_root):
    ep = load_episode(sample_root / "v1-find" / "ep09-misheard_undo_zh")
    assert classify(ep).primary.type == "misheard"
    ep.card["voice_id"] = "elevenlabs-flash-mona"
    v = classify(ep)
    assert v.primary.type == "red_pronunciation" and v.primary.category == "red" and "elevenlabs-flash-mona" in v.primary.evidence
    ep.card["lang"] = "en"
    assert classify(ep).primary.type == "misheard"
