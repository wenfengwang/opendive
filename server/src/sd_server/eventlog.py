"""Writes, reads and checks the log of one desktop episode. docs/design/event-log.md defines every event."""

import json
import threading
import time
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from operator import itemgetter
from pathlib import Path
from typing import Any

from .protocol import RESULT_STATUSES

FORMAT = "opendive-events/1"
END_REASONS = ("finished", "limit", "error")
MODEL_STATUSES = ("finish", "impossible")

REQUIRED = {
    "clock": {"of", "offset", "err"},
    "user.word": {"end", "text", "line"},
    "user.sound": {"end"},
    "screen": {"id"},
    "model.step": {"id", "end"},
    "model.speech": {"end", "text"},
    "model.status": {"status"},
    "action.requested": {"action", "command"},
    "action.sent": {"action"},
    "action.received": {"action"},
    "action.started": {"action"},
    "action.finished": {"action", "status"},
    "action.visible": {"action"},
    "action.put_back": {"action", "at"},
    "action.result": {"action"},
    "cancel.requested": {"action"},
    "cancel.sent": {"action"},
    "cancel.received": {"action"},
    "state": {"value"},
    "end": {"reason"},
}

FOLLOWS = {
    "sent": "requested",
    "received": "sent",
    "started": "received",
    "finished": "received",
    "visible": "started",
    "put_back": "started",
    "result": "finished",
    "cancel.requested": "requested",
    "cancel.sent": "cancel.requested",
    "cancel.received": "cancel.sent",
}


class Recorder:
    """Any thread may write. `t` is when the event happened, not when it is written."""

    def __init__(self, path: str | Path, *, episode: str, task: str, agent: str, err: float, **extra: Any):
        self._lock = threading.Lock()
        self._file = open(path, "x", encoding="utf-8")
        self._zero = time.monotonic()
        self._line({"format": FORMAT, "episode": episode, "task": task, "agent": agent, "start": time.time(), "err": err, **extra})

    def at(self, monotonic: float) -> float:
        return round(monotonic - self._zero, 6)

    def now(self) -> float:
        return self.at(time.monotonic())

    def write(self, event: str, t: float, **fields: Any) -> None:
        if missing := REQUIRED[event] - fields.keys():
            raise ValueError(f"{event} needs {', '.join(sorted(missing))}")
        self._line({"event": event, "t": t, **fields})

    def close(self) -> None:
        self._file.close()

    def _line(self, record: dict[str, Any]) -> None:
        line = json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n"
        with self._lock:
            self._file.write(line)
            self._file.flush()


@dataclass
class Episode:
    header: dict[str, Any]
    events: list[dict[str, Any]]

    def all(self, event: str) -> list[dict[str, Any]]:
        return [e for e in self.events if e["event"] == event]

    def actions(self) -> dict[str, dict[str, dict[str, Any]]]:
        """Each action's events by stage, such as actions()["cmd_1"]["started"]["t"]. Cancels keep their full name."""
        out: dict[str, dict[str, dict[str, Any]]] = {}
        for e in self.events:
            if "action" in e:
                out.setdefault(e["action"], {})[e["event"].removeprefix("action.")] = e
        return out


def load(path: str | Path) -> Episode:
    # A crash can cut the last line short, so whatever follows the last newline is dropped.
    *lines, _ = Path(path).read_text(encoding="utf-8").split("\n")
    header, *events = map(json.loads, lines)
    if header.get("format") != FORMAT:
        raise ValueError(f"{path} is not in the {FORMAT} format")
    return Episode(header, sorted(({"err": header["err"], **e} for e in events), key=itemgetter("t")))


def check(episode: Episode) -> list[str]:
    """What makes this log incomplete or contradictory. Times count as out of order only beyond their error."""
    events = [e for e in episode.events if e["event"] in REQUIRED]
    out = [f"{e['event']} at {e['t']} lacks {', '.join(sorted(missing))}" for e in events if (missing := REQUIRED[e["event"]] - e.keys())]
    if out:
        return out

    steps = {e["id"]: e for e in episode.all("model.step")}
    screens = {e["id"]: e for e in episode.all("screen")}
    actions = episode.actions()

    def late(a: dict[str, Any], b: dict[str, Any]) -> bool:
        return a["t"] - b["t"] > a["err"] + b["err"]

    names = Counter((e["event"], e.get("action", e.get("id"))) for e in events if "action" in e or "id" in e)
    out += [f"{event} {name} is logged {n} times" for (event, name), n in names.items() if n > 1]

    for e in events:
        if e.get("end", e["t"]) < e["t"]:
            out.append(f"{e['event']} at {e['t']} ends before it starts")
        if "step" in e and e["step"] not in steps:
            out.append(f"{e['event']} at {e['t']} names step {e['step']}, which is not logged")
        elif "step" in e and late(steps[e["step"]], e):
            out.append(f"{e['event']} at {e['t']} comes before step {e['step']} began")
        if e["event"] == "model.status" and e["status"] not in MODEL_STATUSES:
            out.append(f"model.status at {e['t']} has unknown status {e['status']}")

    for name, stages in actions.items():
        for stage, e in stages.items():
            before = FOLLOWS.get(stage)
            if before and before not in stages:
                out.append(f"{name} has {stage} without {before}")
            elif before and late(stages[before], e):
                out.append(f"{name} has {stage} earlier than {before}")
        if finished := stages.get("finished"):
            status, started = finished["status"], stages.get("started")
            if status not in RESULT_STATUSES:
                out.append(f"{name} finished with unknown status {status}")
            if started and status == "skipped":
                out.append(f"{name} was skipped after it started")
            for before in ("started", "put_back"):
                if before in stages and late(stages[before], finished):
                    out.append(f"{name} has finished earlier than {before}")
            if not started and status in ("succeeded", "interrupted"):
                out.append(f"{name} {status} without started")
            if "put_back" in stages and status != "interrupted":
                out.append(f"{name} {status} although it was put back")

    for s in steps.values():
        given = [(f"screen {i}", screens.get(i)) for i in s.get("screens", ())]
        given += [(f"the result of {a}", actions.get(a, {}).get("result")) for a in s.get("results", ())]
        for what, e in given:
            if e is None:
                out.append(f"step {s['id']} was given {what}, which is not logged")
            elif late(e, s):
                out.append(f"step {s['id']} was given {what} before it existed")
        if "audio" in s and s["audio"][1] - s["t"] > s["err"]:
            out.append(f"step {s['id']} was given audio from after it began")

    ends = [e["reason"] for e in episode.all("end")]
    if len(ends) != 1 or ends[0] not in END_REASONS:
        out.append(f"expected one end event with a known reason, found {ends or 'none'}")
    return out


def clock_offset(exchanges: Iterable[tuple[float, float, float]]) -> tuple[float, float]:
    """Another clock minus the timeline, and the error bound, from (asked, the other clock's reading, answered) exchanges.
    The reading was taken between asking and answering, so the bound holds however the delay splits between the two."""
    asked, reading, answered = min(exchanges, key=lambda e: e[2] - e[0])
    return reading - (asked + answered) / 2, (answered - asked) / 2
