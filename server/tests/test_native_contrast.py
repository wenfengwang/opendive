from collections import Counter
from dataclasses import asdict, replace

import numpy as np
import pytest

from native_contrast import ARMS, check, conditions, reduce_log
from native_contrast_cases import (
    BOARDS, RADIUS, SAMPLES, STEPS, TRAIN_XY, WAIT, Trial, audit, choices, evaluation, fingerprint, training,
)
from native_contrast_stats import classify, metrics, summarize, verify
from native_head_fit import synthetic


def signature(episode):
    return [(fingerprint(s), line) for s, line in episode]


def test_original_identical_and_retiming_preserves_every_image_sound_label_and_result():
    fixed = list(training(73, "original"))
    varied = list(training(73, "retimed"))
    assert list(map(signature, fixed)) == list(map(signature, synthetic()))
    assert sorted(map(len, varied)) == [2, 3, 3, 4]
    for a, b in zip(fixed, varied, strict=True):
        assert fingerprint(a[0][0])[1] == fingerprint(b[0][0])[1]
        assert fingerprint(a[1][0])[0] == fingerprint(b[-2][0])[0]
        assert a[1][1] == b[-2][1]
        assert signature(a[-1:]) == signature(b[-1:])
        assert all(line == WAIT and not step.audio.any() for step, line in b[:-2])


def test_balanced_randomization_is_matched_and_reproducible():
    fixed, varied = choices(73, False), choices(73, True)
    assert varied == choices(73, True) != choices(74, True)
    assert fixed == [replace(t, lead=1) if t.cue is not None else t for t in varied]
    assert Counter(t.lead for t in varied) == {None: 4, 0: 8, 1: 8, 2: 8}
    cells = Counter((t.target, t.lead, t.cue) for t in varied if t.cue is not None)
    assert len(cells) == 24 and set(cells.values()) == {1}
    for trial in varied:
        if trial.cue is not None:
            assert replace(trial, swap=1 - trial.swap) in varied
            assert replace(trial, cue=1 - trial.cue) in varied
    assert set(t for t in evaluation("choice") if t.positions == "seen" and t.lead in (None, 1)) <= set(varied)


def test_holdouts_and_pairs_share_exactly_the_intended_observations():
    seen_axes = [{xy[i] for xy in TRAIN_XY} for i in (0, 1)]
    for name in ("recombined", "novel"):
        for pair in BOARDS[name]:
            for xy in pair:
                assert xy not in TRAIN_XY
                for i in (0, 1):
                    assert (xy[i] in seen_axes[i]) == (name == "recombined")
    trial = Trial("choice", "novel", 1, 1, 0, 4)
    assert trial.lead not in {t.lead for t in choices(73, True)}
    other_audio = replace(trial, cue=1)
    other_image = replace(trial, swap=0)
    silent = replace(trial, cue=None, lead=None)
    assert trial.target != other_audio.target == other_image.target
    for i, (s, a, b, q) in enumerate(zip(*(t.steps() for t in (trial, other_audio, other_image, silent)), strict=True)):
        assert s.results == a.results == b.results == q.results == ()
        assert s.audio.shape == (SAMPLES,) and s.audio.dtype == np.float32 and s.audio.base is None
        assert np.array_equal(s.audio, b.audio)
        assert (fingerprint(s)[1] != fingerprint(b)[1]) == (i == 0)
        assert fingerprint(s)[1] == fingerprint(a)[1] == fingerprint(q)[1]
        assert not q.audio.any() and silent.gold(i) == WAIT
        if i == trial.lead:
            assert not np.array_equal(s.audio, a.audio) and s.audio.any() and a.audio.any()
            assert trial.gold(i) != other_audio.gold(i) == other_image.gold(i)
        else:
            assert fingerprint(s) == fingerprint(a) == fingerprint(q)
            assert trial.gold(i) == other_audio.gold(i) == WAIT


def test_conflicting_prefix_is_rejected_before_supervision():
    first = next(training(73, "original"))
    conflict = [(first[0][0], first[1][1])]
    with pytest.raises(ValueError, match="identical observable prefix"):
        audit([first, conflict], {})


def rows(trial, lines):
    result = []
    for i, step in enumerate(trial.steps()):
        cutoff = (i + 1) * 0.2
        pcm, frame, _ = fingerprint(step)
        start = max(cutoff, result[-1]["finished"] if result else 0)
        ready, done = start + 0.12, start + 0.25
        result.append(dict(line=lines.get(i, WAIT), invalid=False, interrupted=False, forced=None,
                           started=start, ready=ready, done=done, finished=done, cutoff=cutoff, pcm=pcm, frame=frame,
                           queue_ms=(start - cutoff) * 1000, send_ms=(ready - cutoff) * 1000,
                           next_ms=(done - cutoff) * 1000))
    return result


def test_first_action_is_irrevocable_and_uses_cutoff_not_delivery():
    t = Trial("choice", "seen", 0, 0, 0, 3)
    hit = t.gold(t.lead)
    early = rows(t, {2: hit, 3: hit})
    assert early[2]["ready"] > early[3]["cutoff"]
    assert classify(t, early)["early"] and not classify(t, early)["strict"]
    assert not classify(t, rows(t, {3: "type test", 4: hit}))["strict"]
    assert not classify(t, rows(t, {3: "click 1,2", 4: hit}))["strict"]
    invalid = rows(t, {0: hit, 1: "say test", 3: hit})
    invalid[0]["invalid"] = True
    assert classify(t, invalid)["strict"]
    x, y = t.target
    assert classify(t, rows(t, {3: f"click {x+RADIUS},{y}"}))["strict"]
    assert not classify(t, rows(t, {3: f"click {x+RADIUS},{y+1}"}))["strict"]


def test_wait_is_not_a_trigger_and_silent_trials_are_not_counted_per_tone():
    for task in ARMS:
        wait = summarize(task)
        assert len(wait) == 12
        for positions in BOARDS:
            quiet = wait[positions + "/silent"]
            assert quiet["silent_click"][:2] == [0, 4]
            assert quiet["only_wait"][:2] == [4, 4] and "strict" not in quiet and "send_ms" not in quiet
            for lead in (1, 3, 4):
                group = wait[f"{positions}/lead_{lead}"]
                assert group["no_action"][:2] == group["no_postcue_click"][:2] == [8, 8]
                assert group["strict"][:2] == group["early"][:2] == [0, 8]
                assert group["same_audio"]["both_strict"][:2] == [0, 4]
                assert group["same_image"]["same_first_xy"] is group["first_click_train_xy"] is None


def test_strict_pairs_memory_and_queue_denominators():
    trials = [t for t in evaluation("choice") if t.lead == 3 and t.positions == "recombined"]
    perfect = {t: rows(t, {4: t.gold(3)}) for t in trials}
    oracle = metrics(perfect, clocked=True)
    assert oracle["strict"][:2] == oracle["first_click_recombined"][:2] == [8, 8]
    assert oracle["strict_on_cue"][:2] == oracle["first_click_train_xy"][:2] == [0, 8]
    assert oracle["same_audio"]["both_strict"][:2] == oracle["same_image"]["both_strict"][:2] == [4, 4]
    assert oracle["next_ms_over_200"][:2] == [48, 48]
    assert oracle["strict_send_after_cue_ms"] == {"n": 8, "p50_p90": [520, 520]}
    repeated = metrics({t: rows(t, {1: "click 132,227"}) for t in trials}, clocked=True)
    assert repeated["early"][:2] == repeated["lead_click"][:2] == repeated["first_click_train_xy"][:2] == [8, 8]
    assert repeated["same_audio"]["same_first_xy"][:2] == [4, 4]
    assert repeated["strict_send_after_cue_ms"]["n"] == 0
    assert repeated["no_action"][:2] == [0, 8] and repeated["no_postcue_click"][:2] == [8, 8]


@pytest.mark.parametrize("field,bad", [("forced", WAIT), ("pcm", "other"), ("next_ms", 250), ("started", 0.0)])
def test_rescore_rejects_unpaired_or_unclocked_steps(field, bad):
    t = next(evaluation("choice"))
    records = rows(t, {})
    expected = list(map(fingerprint, t.steps()))
    verify(records, expected)
    records[-1][field] = bad
    with pytest.raises(ValueError):
        verify(records, expected)


def test_end_to_end_log_checks_without_a_model(monkeypatch):
    schedule = check(73)
    assert schedule["single"]["train"]["original"]["steps"] == 12
    assert schedule["choice"]["train"]["variable"]["clicks"] == 24
    assert schedule["choice"]["test"]["steps"] == STEPS * 84
    monkeypatch.setattr("native_contrast.check", lambda seed: schedule)
    log = [dict(case="environment", schedule=schedule, seed=73)]
    for task in ARMS:
        replay = [dict(trial=asdict(t), records=rows(t, {t.lead: t.gold(t.lead)} if t.lead is not None else {}))
                  for t in evaluation(task)]
        for arm, route in conditions(task):
            train = schedule[task]["train"][arm]
            log.append(dict(case="fit", arm=arm, route=route, counts=[train["steps"]] + [train["clicks"]] * 2))
            log.extend(dict(case="replay", arm=arm, route=route, **r) for r in replay)
    with pytest.raises(ValueError, match="incomplete"):
        reduce_log(log)
    log.append(dict(case="complete"))
    results = reduce_log(log)
    assert len(results["runs"]) == 8
    assert results["runs"]["fixed/R2"]["slices"]["novel/lead_4"]["strict"][:2] == [8, 8]
    with pytest.raises(ValueError, match="duplicate"):
        reduce_log(log[:-1] + log[-2:])
