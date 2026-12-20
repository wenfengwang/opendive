import pytest

from native_data.episode import RATE, WAIT, dump
from native_data.overlap import DEV_TACTICS, activity, coverage, intervals


def turn(start, end, key="request", speaker="user"):
    return dict(t0=start, t1=end, key=key, speaker=speaker, text="private speech")


@pytest.mark.parametrize("start,end,window,ongoing", [
    (0, .2, "none", "none"),
    (.4, .6, "none", "none"),
    (0, .2 + 1 / RATE, "user.request", "none"),
    (.2, .4, "user.request", "none"),
    (.2, .4 + 1 / RATE, "user.request", "user.request"),
])
def test_window_and_decision_boundaries(start, end, window, ongoing):
    spans = list(intervals([turn(start, end)]))
    assert activity(spans, dict(t0=.2, t1=.4)) == (window, ongoing)


def test_cue_hurry_and_pause_are_distinct():
    turns = [turn(0, .2), turn(.6, .8, "resume"), turn(1.2, 1.9, "cue1"), turn(2, 3, "hurry")]
    spans = list(intervals(turns))
    assert activity(spans, dict(t0=.2, t1=.4)) == ("none", "none")
    assert activity(spans, dict(t0=.6, t1=.8)) == ("user.resume", "none")
    assert activity(spans, dict(t0=1.2, t1=1.4)) == ("user.cue", "user.cue")
    assert activity(spans, dict(t0=2, t1=2.2)) == ("user.hurry", "user.hurry")


def test_overlap_grouping_and_privacy(tmp_path):
    root = tmp_path / "train" / "native-private"
    root.mkdir(parents=True)
    (root / "meta.json").write_text(dump(dict(split="train", tactics=["bystander"])))
    turns = [turn(0, .1), turn(.05, .45, "background", "bystander")]
    (root / "episode.json").write_text(dump(dict(success=True, utterances=turns, takeover=[])))
    targets = [WAIT, "click 1,2", "say private answer", WAIT]
    steps = [dict(t0=i / 5, t1=(i + 1) / 5, target=t) for i, t in enumerate(targets)]
    (root / "steps.jsonl").write_text("".join(map(dump, steps)))
    result = coverage(root.parent)
    assert result["episodes"] == {"bystander": 1}
    assert "private" not in dump(result)
    assert result["groups"] == [
        dict(tactic="bystander", window="bystander", ongoing="bystander", command=1),
        dict(tactic="bystander", window="bystander", ongoing="none", say=1),
        dict(tactic="bystander", window="bystander+user.request", ongoing="bystander", wait=1),
        dict(tactic="bystander", window="none", ongoing="none", wait=1),
    ]


@pytest.mark.parametrize("split,tactic", [("dev", "focus_ready"), ("dev", "clarify_explicit_april"),
                                          ("train", "focus_unknown"), ("train", "clarify_unknown"), ("train", DEV_TACTICS[0])])
def test_unknown_and_cross_split_tactics_rejected(tmp_path, split, tactic):
    root = tmp_path / split / "native-private"
    root.mkdir(parents=True)
    (root / "meta.json").write_text(dump(dict(split=split, tactics=[tactic])))
    (root / "episode.json").write_text(dump(dict(success=True, utterances=[turn(0, .2)], takeover=[])))
    (root / "steps.jsonl").write_text(dump(dict(t0=0, t1=.2, target=WAIT)))
    with pytest.raises(ValueError, match="unexpected episode"):
        coverage(root.parent)


def test_sustained_requires_a_whole_step_both_sides_of_decision(tmp_path):
    root = tmp_path / "train" / "native-private"
    root.mkdir(parents=True)
    (root / "meta.json").write_text(dump(dict(split="train", tactics=["listen_aside"])))
    turns = [turn(0, .2 + 1 / RATE, "aside"), turn(.6 - 1 / RATE, .8, "aside"),
             turn(.8, 1.2, "aside"), turn(0, 1.2, "background", "bystander")]
    (root / "episode.json").write_text(dump(dict(success=True, utterances=turns, takeover=[])))
    steps = [dict(t0=i / 5, t1=(i + 1) / 5, target="click 1,2" if i % 2 == 0 else WAIT) for i in range(6)]
    (root / "steps.jsonl").write_text("".join(map(dump, steps)))
    result = coverage(root.parent)
    assert sum(g.get("command", 0) for g in result["groups"] if "user.aside" in g["ongoing"]) == 3
    assert result["sustained"] == [
        dict(tactic="listen_aside", marker="bystander", command=3, first_command=1, wait=2),
        dict(tactic="listen_aside", marker="user.aside", command=1),
    ]


def test_manual_click_is_a_wait_not_a_model_command(tmp_path):
    root = tmp_path / "dev" / "native-private"
    root.mkdir(parents=True)
    (root / "meta.json").write_text(dump(dict(split="dev", tactics=["takeover"])))
    episode = dict(success=True, utterances=[turn(0, .2, "takeover")], takeover=[dict(t=.4)])
    (root / "episode.json").write_text(dump(episode))
    steps = [dict(t0=0, t1=.2, target=WAIT), dict(t0=.2, t1=.4, target=WAIT)]
    (root / "steps.jsonl").write_text("".join(map(dump, steps)))
    assert coverage(root.parent)["groups"] == [
        dict(tactic="takeover", window="none", ongoing="none", wait=1, manual_click_in_wait=1),
        dict(tactic="takeover", window="user.takeover", ongoing="none", wait=1),
    ]
    steps[1]["target"] = "click 1,2"
    (root / "steps.jsonl").write_text("".join(map(dump, steps)))
    with pytest.raises(ValueError, match="manual takeover"):
        coverage(root.parent)
