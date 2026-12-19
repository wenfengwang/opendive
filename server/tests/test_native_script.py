import random
from dataclasses import replace

import numpy as np
import pytest
from closed_loop.tasks import Click, Obs, Task, WebApp
from closed_loop.tasks_world import AskPoint, GoalVariant
from native_data.episode import RATE, WAIT
from native_data.isolation import Boundary, Excluded
from native_data.script import Line, Scenario, Script, conversation, scenario, split_for_seed
from native_data.sound import microphone


def scene_for(tactic):
    task = Task("fixture", "example", "en", "gen", "try it", WebApp("gen/app.html"),
                lambda o: o.state["count"] == 3, lambda o: [Click((str(o.state["count"]),))])
    change = GoalVariant("other", "go elsewhere", lambda o: o.state["count"] == 4, lambda o: [Click(("3",))])
    ask = AskPoint("what color?", ("orange",), "top", lambda o: o.state["count"] == 0)
    if tactic == "long":
        task = replace(task, cue="keep going", cue_when=lambda o: o.state["count"] == 1)
    lines = {k: Line(k, "kokoro-af_heart-en", 1.0) for k in ("request", "change", "resume", "takeover", "hurry", "cue0", "question")}
    lines["background"] = Line("background", "kokoro-am_michael-en", 1.0, "bystander")
    return Scenario(task, 3, tactic, lines, "laptop_office", change if tactic in ("correction", "interrupt") else None, ask if tactic == "question" else None)


def run(tactic, seconds=0.2):
    scene = scene_for(tactic)
    script = Script(scene, {k: RATE for k in scene.lines}, seconds)
    obs = Obs({"count": 0}, {str(i): (100 + i * 128, 200, 156 + i * 128, 232) for i in range(4)})
    script.begin(obs)
    actions = []
    for i in range(220):
        now = (i + 1) * script.n
        before = len(script.takeover)
        target = script.step(i, obs)
        if target != WAIT:
            actions.append((now / RATE, target))
        if target.startswith("click") or len(script.takeover) > before:
            obs.state["count"] = 4 if target == "click 400,300" else obs.state["count"] + 1
        if script.success(now):
            return script, actions, now
    pytest.fail("never completed")


@pytest.mark.parametrize("seconds", [0.1, 0.2, 0.25])
@pytest.mark.parametrize("tactic", ["correction", "interrupt", "takeover", "pause_mid", "question", "long", "hurry", "silent_after_done"])
def test_rule_timing(tactic, seconds):
    script, actions, length = run(tactic, seconds)
    times = {u["key"]: u for u in script.utterances}
    for u in times.values():
        if u["key"] != "hurry":
            assert not any(u["t0"] <= t <= u["t1"] for t, _ in actions)
    if tactic == "correction":
        assert len(actions) == 1 and actions[0][0] > times["change"]["t1"]
    if tactic == "interrupt":
        assert [line for _, line in actions] == ["click 100,300", "click 400,300"]
    if tactic == "takeover":
        assert len(actions) == 2 and script.takeover[0]["target"] == "click 200,300"
    if tactic == "pause_mid":
        assert actions[0][0] > times["resume"]["t1"]
    if tactic == "question":
        assert actions[0][1] == "say orange" and actions[1][0] > times["request"]["t1"]
    if tactic == "long":
        assert actions[1][0] > times["cue0"]["t1"]
    if tactic == "hurry":
        assert actions[1][0] < times["hurry"]["t1"]
    if tactic == "silent_after_done":
        assert length / RATE - actions[-1][0] >= 6


def test_no_future_in_microphone():
    script, actions, length = run("bystander")
    clips = {k: np.full(RATE, 0.1, dtype=np.float32) for k in script.scene.lines}
    a = microphone(script, clips, length)
    at = round(script.utterances[1]["t0"] * RATE)
    clips["background"][200:] *= -1
    b = microphone(script, clips, length)
    assert a[:2 * (at + 200)] == b[:2 * (at + 200)] and a != b
    assert a == microphone(script, {k: np.full(RATE, 0.1, dtype=np.float32) for k in clips}, length + RATE)[:len(a)]


@pytest.mark.parametrize("lang", ["zh", "en"])
def test_long_conversation_switches_only_to_the_requested_app(lang):
    task, ids = conversation(lang, random.Random(42), Boundary([]))
    assert 3 <= len(ids) == len(set(task.apps)) == len(task.cues()) + 1 <= 6
    for i in range(1, len(ids)):
        o = Obs({"os": {"active": task.apps[i - 1]}, "cue": i}, {})
        assert task.next_actions(o)[0].names[0] == f"os.app_{task.apps[i]}"
        assert not task.done(o)


def test_task_generation_and_split():
    b = Boundary([])
    observed = set()
    for seed in range(60):
        splits = []
        for split in ("train", "dev", "holdout"):
            try:
                s = scenario(seed, b, split=split)
            except Excluded:
                continue
            splits.append(split)
            assert s.metadata(0.2)["split"] == split_for_seed(seed) == split
            observed.add((s.task.tier, s.task.lang))
            assert all(line.voice.startswith("kokoro-") for line in s.lines.values())
            if s.tactic == "code_switch":
                assert s.lines["request"].voice.endswith("-zh")
        assert len(splits) <= 1
    assert observed == {(tier, lang) for tier in ("gen", "world") for lang in ("en", "zh")}
