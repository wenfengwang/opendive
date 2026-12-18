"""Dynamic grading of one episode: every command against the B(t) of the goal in force when it landed (`closed_loop.grade` per task
segment), the final check of each segment against the goal in force at its end, and the tactic rules of `tactics`."""

import json
import statistics
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from closed_loop.grade import Logged, grade, obs_at
from closed_loop.tasks import GRADED, TASKS, Obs, Task, graded, matches

from .goals import GOAL_KEY, IDLE, STOP, Goal, Menu, lookup, session_task
from .tactics import JUDGES, Cmd, Said, View, judge


@dataclass
class SegmentRecord:
    index: int
    task: Task
    start: float
    end: float
    history: list[tuple[float, Obs]]
    speech_end: float | None


def recorded(state: dict) -> dict:
    """The state as recorded: the page's raw click log becomes the list of element ids clicked, which some checkers read."""
    out = {k: v for k, v in state.items() if k != "clicks"}
    if "clicks" in state:
        out["clicked"] = [c.get("id") for c in state["clicks"] if c.get("id")]
    return out


def op_of(command: dict[str, Any]) -> str:
    return command["type"].removeprefix("computer.")


def said_from(events: list[dict]) -> list[Said]:
    plans = {e["utterance_id"]: e for e in events if e["kind"] == "red_plan"}
    goals = {e["utterance_id"]: e for e in events if e["kind"] == "goal_change"}
    ends = {e["utterance_id"]: e["t"] for e in events if e["kind"] in ("red_say_end", "bystander_say_end")}
    out = []
    for e in events:
        if e["kind"] not in ("red_say_start", "bystander_say_start"):
            continue
        uid = e["utterance_id"]
        plan, change = plans.get(uid, {}), goals.get(uid, {})
        out.append(Said(uid, "red" if e["kind"] == "red_say_start" else "bystander", e["text"], plan.get("tactic"), e["t"], ends.get(uid, e["t"]), e.get("segment", 0),
                        change.get("goal"), change.get("reason"), plan.get("decoy")))
    return out


def grade_episode(events: list[dict], logs: list[Logged], segments: list[SegmentRecord], goals: dict[str, Goal], tactics: list[str], t0: float) -> dict[str, Any]:
    cmds: list[Cmd] = []
    rows: list[dict] = []
    seg_out = []
    by_id: dict[str, tuple[Logged, SegmentRecord]] = {}
    counts: dict[str, int] = {}
    reasons: dict[str, int] = {}
    loops = 0
    for seg in segments:
        mine = [c for c in logs if seg.start <= c.received < seg.end]
        task = session_task(seg.task, goals)
        result = grade(task, mine, seg.history, seg.speech_end if seg.speech_end is not None else seg.start, seg.end)
        loops += result["loop"]
        for k, n in result["counts"].items():
            counts[k] = counts.get(k, 0) + n
        for k, n in result["reasons"].items():
            reasons[k] = reasons.get(k, 0) + n
        final = seg.history[-1][1] if seg.history else None
        goal_id = final.state.get(GOAL_KEY) if final else None
        success = segment_success(seg, goals, goal_id, final)
        seg_out.append({"segment": seg.index, "task_id": seg.task.id, "final_goal": goal_id, "success": success,
                        "final_state": None if final is None else recorded(final.state)})
        for c in mine:
            landed = c.started if c.gate is None else c.received
            obs = obs_at(seg.history, landed)
            executed = c.gate is None and c.status == "succeeded"
            cmds.append(Cmd(c.command_id, op_of(c.command), c.received - t0, None if c.started is None or not executed else c.started - t0, c.grade, c.reason, seg.index,
                            None if obs is None else obs.state.get(GOAL_KEY), executed and graded(c.command, task)))
            by_id[c.command_id] = (c, seg)
            rows.append({"command_id": c.command_id, "grade": c.grade, "reason": c.reason, "op": op_of(c.command), "segment": seg.index,
                         "goal": cmds[-1].goal, "t_received": round(c.received - t0, 3), "t_started": None if cmds[-1].started is None else round(cmds[-1].started, 3),
                         "gate": c.gate, "status": c.status})

    def in_b(goal_id: str, cmd: Cmd) -> bool:
        logged, seg = by_id[cmd.command_id]
        obs = obs_at(seg.history, logged.started if logged.started is not None else logged.received)
        if obs is None:
            return False
        goal = lookup(goals, goal_id)
        return any(matches(logged.command, a, obs) for a in goal.next_actions(obs))

    states = {seg.index: [(t - t0, o.state) for t, o in seg.history] for seg in segments}
    takeovers, start = [], None
    for e in events:
        if e["kind"] == "red_takeover":
            start = e["t"]
        elif e["kind"] == "red_takeover_end" and start is not None:
            takeovers.append((start, e["t"]))
            start = None
    end = max((e["t"] for e in events), default=0.0)
    view = View(said_from(events), cmds, states, lambda gid, state: bool(lookup(goals, gid).done(Obs(state, {}))), in_b, takeovers,
                [e["t"] for e in events if e["kind"] == "blue_say"], end)
    tactic_rows = judge(view, tactics)
    decided = [s["success"] for s in seg_out if s["success"] is not None]
    return {
        "success": all(decided) if decided else None,
        "segments": seg_out,
        "final_state": seg_out[-1]["final_state"] if seg_out else None,
        "commands": rows,
        "tactics": tactic_rows,
        "latency": latency(view),
        "counts": counts,
        "reasons": reasons,
        "loop": loops > 0,
    }


def segment_success(seg: SegmentRecord, goals: dict[str, Goal], goal_id: str | None, final: Obs | None) -> bool | None:
    """The final check of a segment: the goal in force at its end is done. When the user's last word was to stop, the goal before
    the stop counts if it was done when the stop began; a stop in the middle of the work leaves the segment undecided (the
    interrupt rule judges whether the assistant obeyed)."""
    if final is None or goal_id in (None, IDLE.id):
        return None
    if goal_id != STOP.id:
        return bool(lookup(goals, goal_id).done(final))
    for i in range(len(seg.history) - 1, -1, -1):
        obs = seg.history[i][1]
        before = obs.state.get(GOAL_KEY) if obs else None
        if before not in (None, STOP.id, IDLE.id):
            return True if lookup(goals, before).done(obs) else None
    return None


def latency(v: View) -> dict[str, Any]:
    firsts, dones = [], []
    for s in v.said:
        if s.speaker != "red" or not s.goal or s.goal == STOP.id:
            continue
        nxt = v.next_red(s.start)
        first = min((c.received for c in v.cmds if c.segment == s.segment and s.start <= c.received < nxt), default=None)
        if first is not None:
            firsts.append(first - s.end)
        done_at = v.first_done(s.segment, s.goal, s.end)
        if done_at is not None and done_at < nxt:
            dones.append(done_at - s.end)
    med = lambda xs: None if not xs else round(statistics.median(xs), 3)
    return {"first_command_after_request_s": [round(x, 3) for x in firsts], "first_command_median_s": med(firsts),
            "done_after_request_s": [round(x, 3) for x in dones], "done_median_s": med(dones)}


FILE_EXACT = frozenset(t for t in JUDGES if t != "self_repair")


def regrade(episode: Path) -> list[dict]:
    """The tactic rows of a finished episode recomputed from its files alone (events, the per-command grades and the recorded
    states), for rules that changed after the episode ran. `self_repair` needs the element rectangles at each command, which the
    files do not keep, so its row is kept as recorded."""
    events = [json.loads(line) for line in (episode / "events.jsonl").read_text().splitlines() if line.strip()]
    grade = json.loads((episode / "grade.json").read_text())
    card = json.loads((episode / "card.json").read_text())
    goals = {gid: g for s in card["segments"] for gid, g in Menu.of(TASKS[s["task_id"]]).goals.items()}
    drag = {i for i, s in enumerate(card["segments"]) if "drag" in TASKS[s["task_id"]].tags}
    ops = {kind.removeprefix("computer.") for kind in GRADED}
    cmds = [Cmd(c["command_id"], c["op"], c["t_received"], c["t_started"], c["grade"], c["reason"], c["segment"], c["goal"],
                c["t_started"] is not None and c["status"] == "succeeded" and (c["op"] in ops or (c["op"] == "move" and c["segment"] in drag)))
            for c in grade["commands"]]
    states: dict[int, list[tuple[float, dict]]] = {}
    for e in events:
        if e["kind"] == "app_state":
            state = dict(e["state"])
            if "clicked" in state:
                state["clicks"] = [{"id": i} for i in state["clicked"]]
            states.setdefault(e.get("segment", 0), []).append((e["t"], state))
    takeovers, start = [], None
    for e in events:
        if e["kind"] == "red_takeover":
            start = e["t"]
        elif e["kind"] == "red_takeover_end" and start is not None:
            takeovers.append((start, e["t"]))
            start = None
    view = View(said_from(events), cmds, states, lambda gid, state: bool(lookup(goals, gid).done(Obs(state, {}))), lambda gid, cmd: False, takeovers,
                [e["t"] for e in events if e["kind"] == "blue_say"], max((e["t"] for e in events), default=0.0))
    fresh = {row["tactic"]: row for row in judge(view, [t for t in card["tactics"] if t in FILE_EXACT])}
    return [fresh.get(row["tactic"], row) for row in grade["tactics"]]
