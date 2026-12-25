import pytest

from process_scoring import cases
from process_scoring.score import ITEMS, score
from sd_server import eventlog

RUNS = {name: (scene, run) for name, scene, run in cases.runs()}


def seconds(times):
    return [[t["after"], t["seconds"]] for t in times]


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
    assert {item: items[item]["result"] for item in ITEMS} == expected
    assert {item: blamed(items[item]) for item in run.get("fail", ())} == run.get("fail", {})
    assert seconds(items["first_action"]) == run["first"]
    assert {item: seconds(items[item]["times"]) for item in ("old_value", "stopping")} == {"old_value": [], "stopping": []} | run.get("times", {})
