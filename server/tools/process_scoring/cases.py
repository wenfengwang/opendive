"""Turns the hand-made cases into complete event logs. A case lists only what a reader needs to judge it; README.md explains the fields."""

import json
import math
from pathlib import Path

from sd_server.eventlog import FORMAT, Episode

HERE = Path(__file__).parent
LANGS = ("en", "zh")
ERRORS = {"word": 0.04, "state": 0.1, "other": 0.002}
LABELS = ("steps", "stops", "unclear", "free", "harm")


def load(lang):
    return json.loads((HERE / f"cases_{lang}.json").read_text(encoding="utf-8"))


def runs():
    for lang in LANGS:
        for scene in load(lang):
            for run in scene["runs"]:
                yield f"{lang}/{scene['scene']}/{run['name']}", scene, run


def labels(scene):
    return {"lines": {line: [w[0] for w in words] for line, words in scene["lines"].items()}, **{k: scene[k] for k in LABELS if k in scene}}


def asks(run):
    return [d.get("asks") for d in sorted((d for d in run["did"] if "say" in d), key=lambda d: d["at"][0])]


def episode(name, scene, run):
    """A model that is given one second of sound at a time, and the desktop's side of everything it does."""
    errors = ERRORS | run.get("err", {})
    events, value = [], dict(scene["start"])

    def add(event, t, **fields):
        events.append({"event": event, "t": t, "err": errors[{"user.word": "word", "state": "state"}.get(event, "other")], **fields})

    add("state", 0.0, value=dict(value))
    for line in run.get("played", scene["lines"]):
        for text, start, end in scene["lines"][line]:
            add("user.word", start, end=end, text=text, line=line)

    changes, busy, count = [], {}, 0
    for d in run["did"]:
        if "say" in d:
            add("model.speech", d["at"][0], end=d["at"][1], text=d["say"], step=d["heard"])
            busy[d["heard"]] = max(busy.get(d["heard"], 0), d["at"][0])
            continue
        if "claims" in d:
            add("model.status", d["at"], status=d["claims"], step=d["heard"])
            busy[d["heard"]] = max(busy.get(d["heard"], 0), d["at"])
            continue
        count += 1
        action, ran = f"a{count}", d.get("ran")
        sent = d.get("sent", ran and ran[0])
        asked = sent or d["asked"]
        busy[d["heard"]] = max(busy.get(d["heard"], 0), asked)
        add("action.requested", asked, action=action, step=d["heard"], command={"type": d.get("type", "example"), "text": d["do"]})
        if "cancel" in d:
            add("cancel.requested", d["cancel"], action=action)
        if sent:
            add("action.sent", sent, action=action)
            add("action.received", sent, action=action)
            if "cancel" in d:
                add("cancel.sent", d["cancel"], action=action)
                add("cancel.received", d["cancel"], action=action)
            if ran:
                add("action.started", ran[0], action=action)
            if "back" in d:
                add("action.put_back", d["back"], action=action, at=[320, 240])
            add("action.finished", ran[1] if ran else d.get("cancel", sent), action=action, status=d.get("status", "succeeded" if ran else "skipped"))
        if "then" in d:
            changes.append((d.get("seen", ran and ran[1]), d["then"], action))

    for t, change, action in sorted(changes, key=lambda c: c[0]):
        value |= change
        add("state", t, value=dict(value))
        if action:
            add("action.visible", t, action=action)

    last = max(e.get("end", e["t"]) for e in events)
    for heard in range(1, math.ceil(last) + 1):
        sound = {} if heard in run.get("lost", ()) else {"audio": [heard - 1.0, float(heard)]}
        add("model.step", float(heard), id=heard, end=max(heard + run.get("lag", 0.2), busy.get(heard, 0)), **sound)
    if reason := run.get("reason", "finished"):
        add("end", math.ceil(last) + 1.0, reason=reason)
    header = {"format": FORMAT, "episode": name, "task": scene["scene"], "agent": "example", "start": 0.0, "err": errors["other"], "note": "Written by hand. Nothing was recorded and no model ran."}
    return Episode(header, sorted(events, key=lambda e: e["t"]))
