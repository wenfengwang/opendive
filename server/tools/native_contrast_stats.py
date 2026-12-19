"""Per-slice metrics. Fractions are [k, n, Wilson low %, high %]; repeated inputs are correlated."""

import math
from collections import defaultdict
from dataclasses import replace
from functools import cache

from native_action import CONFIG, labels
from native_contrast_cases import RADIUS, STEPS, TRAIN_XY, WAIT, evaluation, fingerprint
from native_head_stats import fraction, quantiles


def verify(rows, expected):
    previous = 0
    for i, (r, (pcm, frame, results)) in enumerate(zip(rows, expected, strict=True)):
        cutoff = (i + 1) * CONFIG.step_seconds
        if (r["pcm"], r["frame"], r["cutoff"], r["forced"]) != (pcm, frame, cutoff, None) or results:
            raise ValueError("not the scheduled free observation")
        if not max(previous, cutoff) <= r["started"] <= r["ready"] <= r["done"] <= r["finished"]:
            raise ValueError("overlapping or early step")
        for field, stamp in (("queue_ms", "started"), ("send_ms", "ready"), ("next_ms", "done")):
            if not math.isclose(r[field], (r[stamp] - cutoff) * 1000, abs_tol=1e-6):
                raise ValueError("timing excludes queue or commit")
        previous = r["finished"]


def distribution(values):
    values = list(values)
    return dict(n=len(values), p50_p90=quantiles(values))


def classify(trial, rows):
    if len(rows) != STEPS:
        raise ValueError("incomplete replay")
    actions, clicks = [], []
    for i, row in enumerate(rows):
        if row["invalid"] or row["interrupted"]:
            continue
        line = row["line"]
        if line == WAIT or line.startswith("say "):
            continue
        code = labels(line)
        actions.append(i)
        if code[0] == 1:
            clicks.append((i, code[1:]))
    first = actions[0] if actions else None
    ci, xy = clicks[0] if clicks else (None, None)
    lead = trial.lead
    strict = (lead is not None and xy is not None and lead <= ci == first
              and math.dist(xy, trial.target) <= RADIUS)
    return dict(first=first, xy=xy, strict=strict, early=lead is not None and first is not None and first < lead,
                no_postcue_click=lead is not None and not any(i >= lead for i, _ in clicks),
                silent_click=xy is not None and (lead is None or ci < lead))


def rate(values):
    flags = list(values)
    return fraction(sum(flags), len(flags))


def metrics(episodes, *, clocked):
    trials = list(episodes)
    lead = trials[0].lead
    scored = {t: classify(t, episodes[t]) for t in trials}
    rows = [r for episode in episodes.values() for r in episode]
    clicks = [s["xy"] for s in scored.values() if s["xy"] is not None]
    stats = dict(episodes=len(trials), steps=len(rows),
                 invalid=rate(r["invalid"] for r in rows),
                 say=rate(not r["invalid"] and r["line"].startswith("say ") for r in rows),
                 only_wait=rate(all(not r["invalid"] and not r["interrupted"] and r["line"] == WAIT for r in ep)
                                for ep in episodes.values()),
                 no_action=rate(s["first"] is None for s in scored.values()),
                 first_click_train_xy=rate(p in TRAIN_XY for p in clicks),
                 first_click_recombined=rate(p not in TRAIN_XY and all(p[i] in {v[i] for v in TRAIN_XY} for i in (0, 1))
                                              for p in clicks))
    if clocked:
        for key in ("queue_ms", "send_ms", "next_ms"):
            stats[key] = distribution(r[key] for r in rows)
            stats[key + "_over_200"] = rate(r[key] > 200 for r in rows)
    stats["silent_click" if lead is None else "lead_click"] = rate(s["silent_click"] for s in scored.values())
    if lead is None:
        return stats

    stats.update(early=rate(s["early"] for s in scored.values()),
                 no_postcue_click=rate(s["no_postcue_click"] for s in scored.values()),
                 strict=rate(s["strict"] for s in scored.values()),
                 strict_on_cue=rate(s["strict"] and s["first"] == lead for s in scored.values()),
                 wrong_first=rate(s["first"] is not None and not s["early"] and not s["strict"] for s in scored.values()),
                 first_click_abs_xy=[distribution(abs(s["xy"][i] - t.target[i]) for t, s in scored.items()
                                                  if s["xy"] is not None) for i in (0, 1)])
    for field, name in (("cue", "same_image"), ("swap", "same_audio")):
        pairs = [(s, scored[replace(t, **{field: 1})]) for t, s in scored.items() if getattr(t, field) == 0]
        stats[name] = dict(both_strict=rate(a["strict"] and b["strict"] for a, b in pairs),
                           same_first_xy=rate(a["xy"] == b["xy"] for a, b in pairs if a["xy"] and b["xy"]))
    if clocked:
        stats["strict_send_after_cue_ms"] = distribution(
            (episodes[t][s["first"]]["ready"] - episodes[t][lead]["cutoff"]) * 1000
            for t, s in scored.items() if s["strict"])
    return stats


@cache
def signature(trial):
    return tuple(map(fingerprint, trial.steps()))


def summarize(task, episodes=None):
    clocked = episodes is not None
    if not clocked:
        episodes = {t: [dict(line=WAIT, invalid=False, interrupted=False)] * STEPS for t in evaluation(task)}
    if set(episodes) != set(evaluation(task)):
        raise ValueError("missing or unexpected trial")
    groups = defaultdict(dict)
    for trial, rows in episodes.items():
        if clocked:
            verify(rows, signature(trial))
        timing = "silent" if trial.lead is None else f"lead_{trial.lead}"
        groups[trial.positions + "/" + timing][trial] = rows
    return {key: metrics(group, clocked=clocked) for key, group in groups.items()}
