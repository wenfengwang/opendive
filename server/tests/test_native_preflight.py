import io
import json
import sys
from dataclasses import replace

import pytest

from native_data import preflight as check
from native_data.isolation import Boundary, Excluded, signature
from native_data.script import Line, Scenario, texts
from route_c import gen


VALUE = "quartzjigsaw"


def form(seed, request, value):
    generated = gen.generate(seed, "form1")
    generated.sentence = request
    field, = generated.stages[0]
    generated.stages[0] = [replace(field, want=value)]
    return Scenario(gen.task(generated), seed, "plain", {"request": Line(request, "fixture", 1.)}, "clean", generated=generated)


@pytest.fixture
def scenes(monkeypatch):
    by_mode = {("train", 1): form(1, "File the cavern log", VALUE),
               ("train", 2): form(2, "Check the fountain", "nightingale"),
               ("dev", 20): form(20, "Renew the ferry pass", VALUE)}
    monkeypatch.setattr(check, "scene_for", lambda mode, seed, boundary: by_mode[mode, seed])
    return by_mode


@pytest.mark.parametrize("similar", [VALUE, VALUE + "s"])
@pytest.mark.parametrize("dev_first", [True, False])
def test_only_training_is_flagged_in_either_order(scenes, similar, dev_first):
    train = scenes["train", 1]
    dev = scenes["dev", 20] = form(20, "Renew the ferry pass", similar)
    old = check.outside(texts(train))
    for line in texts(dev):
        old.text(line)
    forward = check.outside(texts(train) | {VALUE})
    with pytest.raises(Excluded):
        forward.text(similar)
    selected = {"dev": [20], "train": [1, 2]} if dev_first else {"train": [1, 2], "dev": [20]}
    boundary = Boundary([])
    result = check.preflight(selected, boundary)
    assert result == {"conflicts": [{"mode": "train", "seed": 1}], "unknown": {}}
    assert selected == {"dev": [20], "train": [1, 2]}
    assert check.preflight({"train": [2], "dev": [20]}, boundary)["conflicts"] == []
    boundary.text(VALUE)


@pytest.mark.parametrize("mode,seed", [("train", 1), ("dev", 20)])
def test_mandatory_input_also_checked_against_other_side_speech(scenes, mode, seed):
    scenes[mode, seed] = form(seed, VALUE + "s", "magnetite")
    result = check.preflight({"train": [1], "dev": [20]}, Boundary([]))
    assert result["conflicts"] == [{"mode": "train", "seed": 1}]


@pytest.mark.parametrize("mode,seed", [("train", 1), ("dev", 20)])
def test_frozen_exclusion_is_not_misreported_as_development_collision(scenes, mode, seed):
    scenes[mode, seed] = form(seed, "Wind the music box", "cinnabar")
    boundary = Boundary([])
    boundary.add([signature("cinnabars")])
    with pytest.raises(Excluded, match="reserved sentence"):
        check.preflight({"train": [1], "dev": [20]}, boundary)


@pytest.mark.parametrize("case", ["world", "takeover", "prefilled", "prefix", "missing", "no_widget", "page_value", "search", "grants"])
def test_unknown_is_not_treated_as_a_command(scenes, case):
    scene = scenes["train", 1]
    task = scene.generated
    field, = task.stages[0]
    if case == "world":
        scene.generated = None
    elif case == "takeover":
        scene.tactic = "takeover"
    elif case == "prefilled":
        task.init[field.id] = VALUE
    elif case == "prefix":
        task.init[field.id] = VALUE[:3]
    elif case == "missing":
        del task.init[field.id]
    elif case == "no_widget":
        task.spec["blocks"] = []
    elif case == "page_value":
        widget, = [i for b in task.spec["blocks"] for i in b["items"] if i.get("id") == field.id]
        widget["value"] = VALUE
    elif case == "search":
        task.stages = [[gen.Open("row", ("search", field.id, "button", VALUE))]]
    elif case == "grants":
        scene.grants["request"] = scene.task
    assert check.preflight({"train": [1], "dev": [20]}, Boundary([])) == {"conflicts": [], "unknown": {"train": 1}}


def test_optional_type_in_action_list_is_not_proof_of_input(scenes, monkeypatch):
    monkeypatch.setattr(gen, "goal_actions", lambda *args: [gen.Key(("ctrl+a",)), gen.Type(VALUE)])
    assert check._mandatory(scenes["train", 1]) is None


def test_non_input_value_is_not_typed(scenes):
    scene = scenes["train", 1]
    scene.generated.stages = [[gen.Val("option", "radio", VALUE)]]
    assert check._mandatory(scene) == set()


def test_real_scene_dispatch_retains_only_the_actual_generated_task():
    boundary = Boundary([])
    train = check.scene_for("train", 5, boundary)
    cue = check.scene_for("cues", 5, boundary)
    assert len(check._mandatory(train)) == 2
    assert check._mandatory(cue) is None
    assert "generated" not in train.metadata(.2)


@pytest.mark.parametrize("selected", [{"train": [1]}, {"dev": [20]}, {"train": [1], "dev": [20], "bogus": [3]},
                                     {"train": [True], "dev": [20]}, {"train": [1, 1], "dev": [20]}])
def test_invalid_selections_fail_closed(scenes, selected):
    with pytest.raises(ValueError):
        check.preflight(selected, Boundary([]))


@pytest.mark.parametrize("mode,seed", [("focus_pairs", 399448), ("clarify_pairs", 402006)])
def test_group_reservation_is_not_an_inferred_command(mode, seed, monkeypatch):
    boundary = Boundary([])
    group = check.scene_for(mode, seed, boundary)
    assert group.output_text not in texts(group)
    dev = form(20, "Renew the ferry pass", group.output_text)
    by_mode = {(mode, seed): group, ("dev", 20): dev}
    monkeypatch.setattr(check, "scene_for", lambda m, n, b: by_mode[m, n])
    selected = {mode: [seed], "dev": [20]}
    assert check.preflight(selected, boundary) == {"conflicts": [{"mode": mode, "seed": seed}], "unknown": {mode: 1}}
    by_mode["dev", 20] = form(20, group.output_text, VALUE)
    assert check.preflight(selected, boundary) == {"conflicts": [], "unknown": {mode: 1}}


@pytest.mark.parametrize("data", ['{"train":[1],"train":[2],"dev":[20]}', '{"train":[1],"dev":[20],"dev":[40]}'])
def test_command_rejects_duplicate_training_or_development_keys(data, scenes, monkeypatch, capsys):
    scenes["dev", 40] = form(40, "Call the mechanic", "nightingale")
    monkeypatch.setattr(sys, "argv", ["preflight", "--exclude", __file__])
    monkeypatch.setattr(Boundary, "load", lambda path: Boundary([]))
    monkeypatch.setattr(sys, "stdin", io.StringIO(data))
    with pytest.raises(SystemExit) as error:
        check.main()
    assert error.value.code == 2
    assert not capsys.readouterr().out


def test_command_reports_only_training_identity_and_counts(scenes, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["preflight", "--exclude", __file__])
    monkeypatch.setattr(Boundary, "load", lambda path: Boundary([]))
    for seed, status in ((1, 1), (2, 0)):
        monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"train": [seed], "dev": [20]})))
        assert check.main() == status
        captured = capsys.readouterr()
        assert not captured.err
        assert json.loads(captured.out) == {"conflicts": [{"mode": "train", "seed": 1}] if status else [], "unknown": {}}
