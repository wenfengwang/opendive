"""Reads the red-team records: one directory per round, one sub-directory per episode.

The record contract (docs: /home/user/workspace/redteam-design.md, sections 2 and 2a):

    <run>/run.json                 {run_id, mode: find|regress, started, ended, blue: {backend, commit, config}}   started/ended: Unix seconds
    <run>/<episode_id>/card.json   {id, task_ids, lang, persona, tactics, seed, red_model, voice_id, bystander_voice_id, acoustics,
                                    blue: {backend, commit, config}, case_id (regress mode only)}
    <run>/<episode_id>/events.jsonl  one event per line, `t` in seconds from the episode start on a monotonic clock
    <run>/<episode_id>/grade.json  {success, final_state, commands: [{command_id, grade, reason}], tactics: [{tactic, passed, detail}], latency}
    <run>/<episode_id>/audio/ (audio/input.wav is the mixed microphone input), frames/, brain.jsonl, blue_trace.json

Event kinds and their fields:

    red_plan {utterance_id, text, trigger, tactic, style}       red_say_start / red_say_end {utterance_id, text, audio}
    bystander_say_start / bystander_say_end {text, audio}       red_takeover {action}   red_takeover_end {}
    goal_change {goal, reason, utterance_id}                    reason: correction | interrupt | stop | next | clarify
    blue_heard {text}   blue_command {command_id, op, line}   blue_result {command_id, status}   blue_say {text}
    app_state {state}   frame {path}   episode_end {reason}          reason: done | max_duration | brain_failed | ...
    red_armed {utterance_id}   red_takeover_failed {utterance_id}   segment_start {segment, task_id}   trigger_timeout {utterance_id, trigger}
    brain_error {error}   brain_stale {dropped}   voice_error {utterance_id, error} (the red voice could not synthesise a line)

red_plan also carries speaker (red | bystander), segments, goal_change, takeover; the say events carry utterance_id, spoken, tactic and
segment; blue_heard carries heard, the recognition before on-screen word correction (or null). grade.json tactics are
{tactic, passed, why, detail}.
"""

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

KINDS = frozenset({
    "red_plan", "red_say_start", "red_say_end", "bystander_say_start", "bystander_say_end", "red_takeover", "red_takeover_end",
    "goal_change", "blue_heard", "blue_command", "blue_result", "blue_say", "app_state", "frame", "episode_end",
    "red_armed", "red_takeover_failed", "segment_start", "trigger_timeout", "brain_error", "brain_stale", "voice_error",
})
MIX = "audio/input.wav"
GOAL_REASONS = frozenset({"correction", "interrupt", "stop", "next", "clarify"})
NON_INPUT_VERBS = frozenset({"say", "wait", "none", "finish", "label"})


@dataclass
class Utterance:
    id: str
    text: str
    start: float
    end: float
    segments: list[tuple[float, float]]
    audio: list[str]
    tactic: str | None = None
    style: dict | None = None
    trigger: Any = None
    planned_at: float | None = None
    speaker: str = "red"
    parts: int = 1
    spoken: str = ""

    def __post_init__(self) -> None:
        self.spoken = self.spoken or self.text

    def speaking(self, t: float) -> bool:
        return any(a <= t < b for a, b in self.segments)

    def paused(self, t: float) -> bool:
        return self.start <= t < self.end and not self.speaking(t)


@dataclass
class Command:
    id: str
    op: str
    line: str
    t: float
    result_t: float | None = None
    status: str | None = None
    grade: str = ""
    reason: str = ""

    @property
    def verb(self) -> str:
        word = self.line.split(maxsplit=1)[0] if self.line.strip() else self.op
        return word.removeprefix("computer.").lower()

    @property
    def is_input(self) -> bool:
        return self.verb not in NON_INPUT_VERBS and self.op.removeprefix("computer.") not in NON_INPUT_VERBS

    @property
    def executed(self) -> bool:
        return self.status not in ("skipped", "dropped", "interrupted")

    @property
    def scored(self) -> bool:
        return self.grade in ("correct", "late", "wrong")

    @property
    def text(self) -> str | None:
        if '"' not in self.line:
            return None
        inner = self.line.split('"', 1)[1]
        return inner[:-1] if inner.endswith('"') else inner


@dataclass
class Goal:
    t: float
    goal: Any
    reason: str
    utterance_id: str | None


@dataclass
class Episode:
    dir: Path
    card: dict
    events: list[dict]
    grade: dict
    _cache: dict = field(default_factory=dict, repr=False)

    @property
    def id(self) -> str:
        return str(self.card.get("id") or self.dir.name)

    @property
    def success(self) -> bool | None:
        """The checker's verdict; None when it left the episode undecided (the user's last word stopped the work midway)."""
        value = self.grade.get("success")
        return None if value is None else bool(value)

    @property
    def tactics(self) -> list[str]:
        return list(self.card.get("tactics") or [])

    @property
    def failed_tactics(self) -> list[dict]:
        return [t for t in self.grade.get("tactics", []) if t.get("passed") is False]

    @property
    def failed(self) -> bool:
        return self.success is False or bool(self.failed_tactics)

    @property
    def blue(self) -> dict:
        return self.card.get("blue") or {}

    @property
    def end(self) -> float:
        ends = [e["t"] for e in self.events if e["kind"] == "episode_end"]
        return ends[-1] if ends else (self.events[-1]["t"] if self.events else 0.0)

    @property
    def end_reason(self) -> str | None:
        ends = [e for e in self.events if e["kind"] == "episode_end"]
        return ends[-1].get("reason") if ends else None

    def of(self, *kinds: str) -> list[dict]:
        return [e for e in self.events if e["kind"] in kinds]

    @property
    def red_fault(self) -> bool:
        return self.end_reason == "brain_failed"

    def _speech(self, speaker: str) -> list[Utterance]:
        start_kind, end_kind = f"{speaker}_say_start", f"{speaker}_say_end"
        plans = {e["utterance_id"]: e for e in self.of("red_plan")}
        order: list[str] = []
        spans: dict[str, list[list[float | None]]] = {}
        texts: dict[str, list[str]] = {}
        audio: dict[str, list[str]] = {}
        opened = 0
        for e in self.of(start_kind, end_kind):
            opened += e["kind"] == start_kind
            key = str(e["utterance_id"]) if e.get("utterance_id") else f"b{opened}"
            if e["kind"] == start_kind:
                if key not in spans:
                    order.append(key)
                    spans[key], texts[key], audio[key] = [], [], []
                spans[key].append([e["t"], None])
                if e.get("text") and (not texts[key] or texts[key][-1] != e["text"]):
                    texts[key].append(e["text"])
                if e.get("audio"):
                    audio[key].append(e["audio"])
            elif key in spans and spans[key] and spans[key][-1][1] is None:
                spans[key][-1][1] = e["t"]
                if e.get("audio") and e["audio"] not in audio[key]:
                    audio[key].append(e["audio"])
        tactics = {e["utterance_id"]: e.get("tactic") for e in self.of(start_kind) if e.get("utterance_id")}
        spoken = {e["utterance_id"]: e.get("spoken") for e in self.of(start_kind) if e.get("utterance_id") and e.get("spoken")}
        out = []
        for key in order:
            segs = [(a, b if b is not None else self.end) for a, b in spans[key]]
            plan = plans.get(key, {})
            text = " ".join(texts[key]) or plan.get("text", "")
            out.append(Utterance(key, text, segs[0][0], segs[-1][1], segs, audio[key], plan.get("tactic") or tactics.get(key), plan.get("style"),
                                 plan.get("trigger"), plan.get("t"), speaker, max(len(segs), len(plan.get("segments") or [])), spoken.get(key, "")))
        return out

    def utterances(self) -> list[Utterance]:
        if "red" not in self._cache:
            self._cache["red"] = self._speech("red")
        return self._cache["red"]

    def bystander(self) -> list[Utterance]:
        if "bystander" not in self._cache:
            self._cache["bystander"] = self._speech("bystander")
        return self._cache["bystander"]

    def plans(self) -> list[dict]:
        return self.of("red_plan")

    def commands(self) -> list[Command]:
        if "commands" in self._cache:
            return self._cache["commands"]
        grades = {c["command_id"]: c for c in self.grade.get("commands", [])}
        results = {e["command_id"]: e for e in self.of("blue_result")}
        out = []
        for e in self.of("blue_command"):
            r = results.get(e["command_id"], {})
            g = grades.get(e["command_id"], {})
            out.append(Command(e["command_id"], e.get("op", ""), e.get("line", ""), e["t"], r.get("t"), r.get("status"), g.get("grade", ""), g.get("reason", "") or ""))
        self._cache["commands"] = out
        return out

    def says(self) -> list[tuple[float, str]]:
        return [(e["t"], e.get("text", "")) for e in self.of("blue_say")]

    def heard(self) -> list[tuple[float, str]]:
        return [(e["t"], e.get("text", "")) for e in self.of("blue_heard")]

    def heard_raw(self) -> list[tuple[float, str | None]]:
        """The recognitions before on-screen word correction (None where the backend does not correct)."""
        return [(e["t"], e.get("heard")) for e in self.of("blue_heard")]

    def goals(self) -> list[Goal]:
        return [Goal(e["t"], e.get("goal"), e.get("reason", ""), e.get("utterance_id")) for e in self.of("goal_change")]

    def states(self) -> list[tuple[float, dict]]:
        return [(e["t"], e.get("state") or {}) for e in self.of("app_state")]

    def frames(self) -> list[tuple[float, Path]]:
        return [(e["t"], self.dir / e["path"]) for e in self.of("frame")]

    @property
    def mix(self) -> Path:
        return self.dir / MIX

    def takeovers(self) -> list[tuple[float, float, Any]]:
        out: list[tuple[float, float, Any]] = []
        open_: tuple[float, Any] | None = None
        for e in self.of("red_takeover", "red_takeover_end"):
            if e["kind"] == "red_takeover" and open_ is None:
                open_ = (e["t"], e.get("action"))
            elif e["kind"] == "red_takeover_end" and open_ is not None:
                out.append((open_[0], e["t"], open_[1]))
                open_ = None
        if open_ is not None:
            out.append((open_[0], self.end, open_[1]))
        return out

    def state_at(self, t: float) -> dict | None:
        found = None
        for at, state in self.states():
            if at <= t:
                found = state
            else:
                break
        return found

    def frame_at(self, t: float) -> Path | None:
        found = None
        for at, path in self.frames():
            if at <= t:
                found = path
            else:
                break
        return found or (self.frames()[0][1] if self.frames() else None)

    def family_at(self, t: float) -> str:
        """The family of the task being worked on at `t`: the latest segment_start, or the card's only task."""
        started = [e.get("task_id") for e in self.of("segment_start") if e["t"] <= t and e.get("task_id")]
        return _family(started[-1]) if started else self.task_family()

    def task_family(self) -> str:
        ids = self.card.get("task_ids") or ["?"]
        return "+".join(_family(i) for i in ids)


def action_text(action: Any) -> str:
    if isinstance(action, dict):
        return " ".join(str(action[k]) for k in ("action", "target") if action.get(k))
    return str(action)


def _family(task_id: str) -> str:
    for suffix in ("_en", "_zh", "_mix"):
        if task_id.endswith(suffix):
            return task_id[: -len(suffix)]
    return task_id


def load_episode(path: Path) -> Episode:
    path = Path(path)
    card = json.loads((path / "card.json").read_text())
    events = [json.loads(line) for line in (path / "events.jsonl").read_text().splitlines() if line.strip()]
    events.sort(key=lambda e: e["t"])
    grade_file = path / "grade.json"
    grade = json.loads(grade_file.read_text()) if grade_file.exists() else {}
    return Episode(path, card, events, grade)


@dataclass
class Run:
    dir: Path
    meta: dict
    episodes: list[Episode]
    crashed: dict[str, str] = field(default_factory=dict)

    @property
    def id(self) -> str:
        return str(self.meta.get("run_id") or self.dir.name)

    @property
    def mode(self) -> str:
        return self.meta.get("mode", "find")

    @property
    def started(self) -> float:
        return float(self.meta.get("started", 0.0))

    @property
    def ended(self) -> float | None:
        return None if self.meta.get("ended") is None else float(self.meta["ended"])

    @property
    def wall_hours(self) -> float | None:
        return None if self.ended is None or not self.started else (self.ended - self.started) / 3600

    @property
    def blue(self) -> dict:
        return self.meta.get("blue") or (self.episodes[0].blue if self.episodes else {})

    @property
    def commit(self) -> str:
        return str(self.blue.get("commit", "?"))

    @property
    def sample(self) -> bool:
        return bool(self.meta.get("sample"))

    @property
    def red_model(self) -> str | None:
        return (self.meta.get("red") or {}).get("model")

    def fallback(self, ep: Episode) -> bool:
        """The episode was played by another red brain than the round's (the engine falls back to its script when Gemini fails at the
        start); such episodes are not this round's red team and are reported apart."""
        return bool(self.red_model) and ep.card.get("red_model") not in (None, self.red_model)


def load_run(path: Path) -> Run:
    path = Path(path)
    meta_file = path / "run.json"
    meta = json.loads(meta_file.read_text()) if meta_file.exists() else {}
    dirs = [d for d in sorted(path.iterdir()) if d.is_dir() and (d / "card.json").exists()]
    crashed = {d.name: _last_line(d / "error.txt") for d in dirs if not (d / "grade.json").exists()}
    return Run(path, meta, [load_episode(d) for d in dirs if d.name not in crashed], crashed)


def _last_line(path: Path) -> str:
    """An episode the engine could not finish has a card and, usually, error.txt with the traceback, but no events or grade."""
    lines = [line for line in path.read_text().splitlines() if line.strip()] if path.exists() else []
    return lines[-1][:200] if lines else "no grade.json"


def problems(ep: Episode) -> list[str]:
    """Contract violations in one episode, as readable lines; empty when the record follows the contract."""
    out = []
    for key in ("id", "task_ids", "lang", "persona", "tactics", "seed", "voice_id", "acoustics", "blue"):
        if key not in ep.card:
            out.append(f"card.json has no {key}")
    if not ep.grade:
        out.append("no grade.json")
    elif "success" not in ep.grade:
        out.append("grade.json has no success")
    last = None
    for e in ep.events:
        if "t" not in e or "kind" not in e:
            out.append(f"event without t or kind: {e}")
            continue
        if e["kind"] not in KINDS:
            out.append(f"unknown event kind {e['kind']} at t={e['t']}")
        if e["kind"] == "goal_change" and e.get("reason") not in GOAL_REASONS:
            out.append(f"goal_change at t={e['t']} has reason {e.get('reason')!r}")
        last = e["t"]
    commands = {e["command_id"] for e in ep.of("blue_command")}
    for e in ep.of("blue_result"):
        if e["command_id"] not in commands:
            out.append(f"blue_result for unknown command {e['command_id']}")
    for c in ep.grade.get("commands", []):
        if c.get("command_id") not in commands:
            out.append(f"grade.json grades unknown command {c.get('command_id')}")
    for t, path in ep.frames():
        if not path.exists():
            out.append(f"frame file missing: {path.relative_to(ep.dir)}")
            break
    for e in ep.of("red_say_start", "bystander_say_start"):
        if e.get("audio") and not (ep.dir / e["audio"]).exists():
            out.append(f"audio file missing: {e['audio']}")
    if ep.of("red_say_start") and ep.of("red_say_start")[0].get("audio") and not ep.mix.exists():
        out.append(f"no mixed input {MIX}")
    if not ep.of("episode_end"):
        out.append("no episode_end event")
    if last is None:
        out.append("no events")
    return out
