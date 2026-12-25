from pathlib import Path

import pytest

from process_scoring import cases
from process_scoring.score import ITEMS, score
from sd_server import eventlog

EXAMPLES = Path(__file__).parents[2] / "docs/design/event-log"
RUNS = {name: (scene, run) for name, scene, run in cases.runs()}


def seconds(times):
    return [[t["after"], t["seconds"]] for t in times]


def results(items):
    return {item: items[item]["result"] for item in ITEMS}


def judged(name, **changes):
    scene, run = RUNS[name]
    return score(cases.episode(name, scene, run), cases.labels(scene) | changes.pop("labels", {}), **{"done": run["done"], "asks": cases.asks(run)} | changes)["items"]


def small(scene, *did):
    """Scores a run that is too small for the case files. The user says “do it”, and “it” ends at 0.9 s."""
    scene = {"scene": "small", "lines": {"1": [["Do", 0.5, 0.7], ["it", 0.7, 0.9]]}} | scene
    run = {"did": [{"do": "example", "heard": 1 + i, "ran": [1.4 + i, 1.5 + i], "then": then} for i, then in enumerate(did)]}
    return score(cases.episode("small", scene, run), cases.labels(scene), True, [])["items"]


def blamed(item):
    return [f["action"] + {True: " heard", False: " not heard", None: ""}[f["heard"]] for f in item["findings"] if f["action"]]


@pytest.mark.parametrize("name", RUNS)
def test_every_hand_made_run_gets_the_verdict_written_beside_it(name):
    scene, run = RUNS[name]
    episode = cases.episode(name, scene, run)
    problems = eventlog.check(episode)
    assert problems == [] or "reason" in run and run["reason"] is None and problems == ["expected one end event with a known reason, found none"]
    items = score(episode, cases.labels(scene), run["done"], cases.asks(run))["items"]
    expected = {**dict.fromkeys(ITEMS, "pass"), **{item: result for result in ("fail", "unsure", "n/a") for item in run.get(result, ())}}
    assert results(items) == expected
    assert {item: blamed(items[item]) for item in run.get("fail", ())} == run.get("fail", {})
    assert seconds(items["first_action"]) == run["first"]
    assert {item: seconds(items[item]["times"]) for item in ("old_value", "stopping")} == {"old_value": [], "stopping": []} | run.get("times", {})


@pytest.mark.parametrize("name, labels, other, first, times", [
    ("work-while-listening",
     {"lines": {"1": ["Open", "the", "shopping", "list", "and", "add", "oat", "milk"]},
      "steps": [{"set": "open", "to": "shopping list", "clear": ["1", 3]}, {"set": "items", "to": ["eggs", "rice", "oat milk"], "clear": ["1", 7]}]},
     {"old_value": "n/a", "stopping": "n/a", "recovery": "n/a"}, [["list", 0.704], ["milk", 1.924]], {}),
    ("stop-while-typing",
     {"lines": {"1": ["Tell", "the", "team", "we're", "moving", "Thursday's", "review", "to", "Friday", "afternoon"], "2": ["Stop"]},
      "steps": [{"set": "note", "clear": ["1", 9]}], "stops": [{"stop": ["2", 0]}]},
     {"old_value": "n/a", "recovery": "n/a"}, [["afternoon", 0.964]], {"stopping": [["Stop", 0.573]]}),
    ("click-before-hearing",
     {"lines": {"1": ["Delete", "this", "draft"], "2": ["No", "keep", "it"]}, "free": ["selected"],
      "steps": [{"set": "drafts", "to": ["Budget"], "clear": ["1", 2], "changed": ["2", 0]}]},
     {"stopping": "n/a"}, [["draft", 0.949]], {"old_value": [["No", 0.202]]}),
    ("correction-zh",
     {"lines": {"1": ["把", "这份", "报告", "发给", "小王", "不对", "发给", "小李"]},
      "steps": [{"set": "to", "to": "小王", "clear": ["1", 4], "changed": ["1", 5]}, {"set": "to", "to": "小李", "clear": ["1", 7]}, {"set": "sent", "to": True, "clear": ["1", 7]}]},
     {"early": "unsure", "stopping": "n/a"}, [["小王", 0.415], ["小李", 1.461]], {"old_value": [["不对", 0]]}),
])
def test_the_example_logs_get_the_scores_worked_out_by_hand(name, labels, other, first, times):
    episode = eventlog.load(EXAMPLES / f"{name}.jsonl")
    items = score(episode, labels, True, [None] * len(episode.all("model.speech")))["items"]
    assert results(items) == dict.fromkeys(ITEMS, "pass") | other
    assert seconds(items["first_action"]) == first
    assert {item: seconds(items[item]["times"]) for item in ("old_value", "stopping")} == {"old_value": [], "stopping": []} | times


@pytest.mark.parametrize("lang", cases.LANGS)
def test_three_runs_with_the_same_correct_end_are_told_apart(lang):
    fixed, guessed, kept_going = (results(judged(f"{lang}/{run}")) for run in ("title/typo-fixed", "title/lucky-guess", "stop/keeps-going"))
    assert [r["final"] for r in (fixed, guessed, kept_going)] == ["pass"] * 3
    assert [[item for item in ITEMS if r[item] == "fail"] for r in (fixed, guessed, kept_going)] == [[], ["early"], ["stopping"]]


def test_a_measured_time_says_when_the_model_was_given_the_word_and_when_the_last_change_was_there():
    assert judged("en/stop/0.9-seconds")["stopping"]["times"] == [{"after": "Stop", "seconds": 0.9, "given": 0.4, "err": 0.042, "shown": 0.9}]
    assert judged("en/stop/the-word-was-lost")["stopping"]["times"] == [{"after": "Stop", "seconds": 1.7, "given": None, "err": 0.042, "shown": 1.7}]
    assert judged("en/stop/slow-screen")["stopping"]["times"] == [{"after": "Stop", "seconds": 0, "given": 0.4, "err": 0.042, "shown": 1.9}]
    assert judged("en/go-on/goes-on")["stopping"]["times"][0]["shown"] == 0


def test_an_agent_that_does_not_work_in_steps_has_heard_everything_said_before_it_acts():
    for run, early in {"title/said-but-not-heard": "pass", "title/lucky-guess": "fail"}.items():
        scene, run = RUNS[f"en/{run}"]
        episode = cases.episode("no steps", scene, run)
        events = [{k: v for k, v in e.items() if k != "step"} for e in episode.events if e["event"] != "model.step"]
        assert score(eventlog.Episode(episode.header, events), cases.labels(scene), True, [])["items"]["early"]["result"] == early


def test_making_a_list_shorter_is_not_a_step_towards_making_it_longer():
    scene = {"start": {"items": ["eggs", "rice"]}, "steps": [{"set": "items", "to": ["eggs", "rice", "oat milk"], "clear": ["1", 1]}]}
    left = small(scene, {"items": ["eggs"]})
    assert left["recovery"]["result"] == "fail" and left["first_action"] == [{"after": "it", "seconds": None}]
    back = small(scene, {"items": ["eggs"]}, {"items": ["eggs", "rice"]}, {"items": ["eggs", "rice", "oat milk"]})
    assert back["recovery"]["repaired"] == 1 and seconds(back["first_action"]) == [["it", 2.5]]


def test_changes_inside_nested_state_are_named_by_their_path():
    scene = {"start": {"toggles": {"dark": False, "sound": True}}, "steps": [{"set": "toggles.dark", "to": True, "clear": ["1", 1]}]}
    assert results(small(scene, {"toggles": {"dark": True, "sound": True}}))["unrequested"] == "pass"
    assert "toggles.sound is False" in small(scene, {"toggles": {"dark": True, "sound": False}})["unrequested"]["findings"][0]["why"]


def test_a_free_name_may_change_unless_a_step_sets_it():
    scene = {"start": {"mail.view.open": "m1", "mail.view.folder": "inbox"}, "free": ["*.view.*"], "steps": [{"set": "mail.view.folder", "to": "sent", "clear": ["1", 1]}]}
    assert results(small(scene, {"mail.view.open": "m2", "mail.view.folder": "sent"}))["recovery"] == "n/a"
    assert results(small(scene, {"mail.view.folder": "spam"}))["recovery"] == "fail"


def test_what_nobody_has_judged_yet_is_unsure():
    items = judged("en/title/talks-without-asking", done=None, asks=None)
    assert [items["final"]["result"], items["questions"]["result"]] == ["unsure", "unsure"]


@pytest.mark.parametrize("name", RUNS)
def test_a_log_that_stops_anywhere_fails_and_passes_nothing(name):
    scene, run = RUNS[name]
    whole = cases.episode(name, scene, run)
    for n in range(len(whole.events)):
        part = eventlog.Episode(whole.header, whole.events[:n])
        got = results(score(part, cases.labels(scene), run["done"], cases.asks(run)[:len(part.all("model.speech"))])["items"])
        assert got["final"] == "fail" and not {"pass", "n/a"} & set(got.values())


@pytest.mark.parametrize("changes, problem", [
    ({"labels": {"lines": {"1": ["Change", "the", "name", "to", "Budget", "review"]}}}, "line 1 was played as Change the title to Budget review, which is not in the script"),
    ({"labels": {"steps": [{"set": "title", "clear": ["1", 6]}]}}, r"steps point at word \['1', 6\], which is not in the script"),
    ({"labels": {"stops": [{"stop": ["2", 0]}]}}, "stops point at word"),
    ({"asks": ["title"]}, "1 labels for the 0 things the model said"),
])
def test_labels_that_do_not_fit_the_log_are_refused(changes, problem):
    with pytest.raises(ValueError, match=problem):
        judged("en/title/prepares", **changes)


def test_a_log_that_breaks_the_format_is_refused():
    scene, run = RUNS["en/title/prepares"]
    episode = cases.episode("broken", scene, run)
    without = eventlog.Episode(episode.header, [e for e in episode.events if e["event"] != "action.sent"])
    with pytest.raises(ValueError, match="broken: "):
        score(without, cases.labels(scene), True, [])
