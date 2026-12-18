"""Turns closed-loop episode files (closed_loop.session rows, e.g. eval1's S2 and S3 runs) into red-team records, so the judge can be
checked on real blue-team behaviour with the application checker's verdict as ground truth.

    python -m redteam_judge convert SRC OUT --run-id ID --commit SHA --backend TEXT [--suite s2|s3] [--started UNIX_SECONDS]

SRC holds episodes_*.jsonl and history/<task>_<rep>.json.gz. The episode clock starts at the estimated start of the request: the rows only
have the end of the speech, so its start is the end minus a length estimated from the text (0.36 s per English word, 0.24 s per Chinese
character). Commands keep their pixel coordinates; states keep the clicked element ids as `clicked`, as the engine records them. A cascade row's recognised text becomes `blue_heard`; S3's interruption becomes a
red line with an `interrupt` goal change. Converted rounds have no frames and no audio.
"""

import argparse
import gzip
import json
from pathlib import Path

from closed_loop.tasks import TASKS

from .samples import speech_seconds

S3_TACTICS = {"interrupt": "interrupt", "stop": "silence_after_done", "fast": "fast_screen"}


def line(command: dict) -> str:
    kind = command.get("type", "").removeprefix("computer.")
    at = command.get("at")
    where = f" {at[0]},{at[1]}" if at else ""
    if kind == "click":
        verb = {"right": "rclick"}.get(command.get("button", "left"), "double" if command.get("count") == 2 else "click")
        return verb + where
    if kind in ("move", "drag"):
        return kind + where
    if kind == "text":
        return f'type "{command.get("text", "")}"'
    if kind == "label":
        return f'say "{command.get("text", "")}"'
    if kind == "press":
        return f"press {command.get('key', '')}"
    if kind == "hotkey":
        return "hotkey " + "+".join(command.get("keys", []))
    if kind == "scroll":
        return f"scroll {command.get('dy', 0)}"
    if kind == "wait":
        return f"wait {command.get('ms', '')}".strip()
    return kind


def recorded(state: dict) -> dict:
    """The state as the red-team engine records it: the page's raw click log becomes `clicked`, the ids of the elements clicked."""
    out = {k: v for k, v in state.items() if k != "clicks"}
    out["clicked"] = [c.get("id") for c in state.get("clicks", []) if c.get("id")]
    return out


def episode(row: dict, history: list, run_meta: dict, item: str | None) -> tuple[dict, list[dict], dict]:
    task = TASKS.get(row["task"])
    speech = speech_seconds(row["utterance"], row["lang"])
    t0 = row["speech_end"] - speech
    rel = lambda unix: round(unix - t0, 3)
    events: list[dict] = [
        {"t": 0.0, "kind": "red_plan", "utterance_id": "u1", "text": row["utterance"], "trigger": {"at": "start"}, "tactic": None, "style": None},
        {"t": 0.0, "kind": "red_say_start", "utterance_id": "u1", "text": row["utterance"], "audio": None},
        {"t": rel(row["speech_end"]), "kind": "red_say_end", "utterance_id": "u1", "text": row["utterance"], "audio": None},
    ]
    tactic = S3_TACTICS.get(item) if item else None
    cue = row.get("cue")
    if cue and task and task.cue:
        events += [
            {"t": rel(cue["start"]) - 0.5, "kind": "red_plan", "utterance_id": "u2", "text": task.cue, "trigger": {"when": "cue_when"}, "tactic": tactic, "style": None},
            {"t": rel(cue["start"]), "kind": "red_say_start", "utterance_id": "u2", "text": task.cue, "audio": None},
            {"t": rel(cue["start"]), "kind": "goal_change", "goal": {"text": task.cue}, "reason": "interrupt", "utterance_id": "u2"},
            {"t": rel(cue["end"]), "kind": "red_say_end", "utterance_id": "u2", "text": task.cue, "audio": None},
        ]
    elif tactic:
        events[0]["tactic"] = tactic
    for call in row.get("model_calls", []):
        times = call.get("times") or {}
        if call.get("said") is not None and times.get("transcribed"):
            events.append({"t": rel(times["transcribed"]), "kind": "blue_heard", "text": call["said"]})
    for c in row["commands"]:
        events.append({"t": rel(c["received"]), "kind": "blue_command", "command_id": c["id"], "op": c["command"].get("type", ""), "line": line(c["command"])})
        events.append({"t": rel(c["finished"] or c["started"] or c["received"]), "kind": "blue_result", "command_id": c["id"],
                       "status": c["status"] if c["gate"] is None else "skipped"})
        if c["command"].get("type") == "computer.label":
            events.append({"t": rel(c["received"]), "kind": "blue_say", "text": c["command"].get("text", "")})
    previous = None
    for t, _vt, state, _rects in history:
        state = recorded(state)
        if state != previous:
            events.append({"t": max(0.0, rel(t)), "kind": "app_state", "state": state})
            previous = state
    end = max([e["t"] for e in events] + [rel(row["speech_end"] + row["duration_after_speech_s"])])
    events.append({"t": end, "kind": "episode_end", "reason": "converted"})
    events.sort(key=lambda e: e["t"])
    card = {"id": f"{row['task']}_{row['rep']}", "task_ids": [row["task"]], "lang": row["lang"], "persona": "plain", "tactics": [tactic] if tactic else [],
            "seed": row["rep"], "red_model": None, "voice_id": "piper", "bystander_voice_id": None, "acoustics": "clean", "blue": run_meta["blue"],
            "source": {"converted_from": "closed_loop", "tier": row["tier"], "spec": row["spec"], "speech_start_estimated": True}}
    tactics = []
    if item:
        from bench.s3 import judge_loop

        passed, _delay, note = judge_loop(item, row)
        tactics = [{"tactic": tactic, "passed": passed, "detail": note}]
    first = min((c["received"] for c in row["commands"]), default=None)
    final = {**row["final_state"], "clicked": recorded(history[-1][2])["clicked"]} if history and row["final_state"] is not None else row["final_state"]
    grade = {"success": bool(row["success"]), "final_state": final,
             "commands": [{"command_id": c["id"], "grade": c["grade"], "reason": c["reason"]} for c in row["commands"]],
             "tactics": tactics, "latency": {"first_command_s": None if first is None else round(first - row["speech_end"], 3)}}
    return card, events, grade


def convert(src: Path, out: Path, meta: dict, suite: str = "s2") -> int:
    out.mkdir(parents=True, exist_ok=True)
    (out / "run.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1))
    items = {}
    if suite == "s3":
        from bench.s3 import LOOP

        items = {task: item for item, tasks in LOOP.items() for task in tasks}
    n = 0
    for file in sorted(src.glob("episodes_*.jsonl")):
        for raw in file.read_text().splitlines():
            if not raw.strip():
                continue
            row = json.loads(raw)
            hist_file = src / "history" / f"{row['task']}_{row['rep']}.json.gz"
            history = json.loads(gzip.open(hist_file, "rt").read()) if hist_file.exists() else []
            card, events, grade = episode(row, history, meta, items.get(row["task"]))
            d = out / card["id"]
            d.mkdir(parents=True, exist_ok=True)
            (d / "card.json").write_text(json.dumps(card, ensure_ascii=False, indent=1))
            (d / "events.jsonl").write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in events))
            (d / "grade.json").write_text(json.dumps(grade, ensure_ascii=False, indent=1))
            n += 1
    return n


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("src")
    p.add_argument("out")
    p.add_argument("--run-id", required=True)
    p.add_argument("--commit", required=True)
    p.add_argument("--backend", required=True)
    p.add_argument("--suite", choices=("s2", "s3"), default="s2")
    p.add_argument("--started", type=float, default=0.0)
    args = p.parse_args()
    meta = {"run_id": args.run_id, "mode": "find", "started": args.started, "blue": {"backend": args.backend, "commit": args.commit, "config": {}},
            "converted_from": str(args.src)}
    print(convert(Path(args.src), Path(args.out), meta, args.suite))


if __name__ == "__main__":
    main()
