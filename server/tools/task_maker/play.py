"""Carries out the reference of every task on an isolated desktop and keeps the tasks where exactly the wanted things changed."""

import json
import random
import struct
import time
import traceback
import zlib
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from closed_loop.tasks import Obs
from desktops.desktop import Desktop
from desktops.episode import opened, to_command
from task_pool.facts import facts, lasting

from .operations import OPERATIONS
from .tasks import QUIET, accepted, build, done_already, ignored, left_open, missing, then, went_on, world, wrong

MOST = 60
# Pointing at something changes nothing, and dragging it does so only at the end.
NO_CHANGE = ("computer.move", "computer.drag")


def still(d: Desktop) -> Obs:
    """The page once nothing on it moves any more, for at most two seconds."""
    obs = d.observe()
    for _ in range(8):
        time.sleep(0.25)
        now = d.observe()
        if now.rects == obs.rects and now.state == obs.state:
            return now
        obs = now
    return obs


def page(obs: Obs) -> tuple[Any, ...]:
    """What is on the screen, without where the pointer is."""
    desk = obs.state["os"]
    return {k: v for k, v in desk.items() if k not in ("pointer", "hover", "unseen")}, obs.state.get(desk["active"]), obs.rects


def picture(d: Desktop, path: Path) -> None:
    pixels = d.screen().pixels
    chunk = lambda kind, data: struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    lines = b"".join(b"\0" + row.tobytes() for row in pixels)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", pixels.shape[1], pixels.shape[0], 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(lines, 6)) + chunk(b"IEND", b""))


def play(row: dict[str, Any], worlds: Path, pictures: Path | None) -> dict[str, Any]:
    """Each action says how many have changed something on the page since the last line, or since the start (`acts`), and which changes hold after it (`done`).
    `lines` has what holds of the new wish at the moment of each line.

    What the user says later comes at its time or one action too late, because nobody can take back what is under way already.
    """
    known = worlds / row["contents"] / "facts.json"
    row = row | {"start": QUIET | row["start"]}
    actions: list[dict[str, Any]] = []
    lines, late = row.get("lines", []), random.Random(row["id"]).randrange(2)
    with Desktop(opened(build(row, worlds))) as d:
        time.sleep(1.0)
        obs = still(d)
        start = facts(obs.state)
        before = {k: v for k, v in start.items() if lasting(k)}
        if not known.exists():
            known.write_text(json.dumps(before, ensure_ascii=False, indent=1), encoding="utf-8")
            world.cache_clear()
        elif json.loads(known.read_text(encoding="utf-8")) != before:
            return {"id": row["id"], "problem": "the applications did not start as the contents say", "actions": []}
        w, _ = world(worlds / row["contents"])
        wish, task = row, build(row, worlds)
        d.start_clock(time.monotonic())
        idle = acts = 0
        seen: list[list[tuple[float, Any]]] = []
        holding = lambda now: [i for i, c in enumerate(wish["changes"]) if not missing(OPERATIONS[c["op"]].goal(w, **c["args"]), start, now)]
        said: list[dict[str, Any]] = []
        while len(actions) < MOST and idle < 12:
            done = task.done(obs)
            if len(seen) < len(lines) and (done or acts >= (n := lines[len(seen)]["when"]["acts"]) + (n and late)):
                seen.append([(0, facts(obs.state))])
                acts, wish = 0, then(w, row, len(seen))
                said.append({"done": holding(facts(obs.state))})
                task = build(wish, worlds)
                done = task.done(obs)
            if done and len(seen) == len(lines):
                break
            command = next((c for a in task.next_actions(obs)[:1] if (c := to_command(a, obs))), None)
            if command is None:
                idle += 1
                time.sleep(0.25)
                obs = still(d)
                continue
            idle = 0
            if pictures:
                picture(d, pictures / f"{row['id']}-{len(actions):02d}.png")
            wanted, old = task.next_actions(obs)[0], page(obs)
            d.send(command).wait()
            on = next((n for n in getattr(wanted, "names", ()) if n in obs.rects), obs.state["os"].get("focus") if command["type"] == "computer.text" else None)
            obs = still(d)
            acts += command["type"] not in NO_CHANGE and page(obs) != old
            now = facts(obs.state)
            for facts_later in seen[-1:]:
                facts_later.append((len(facts_later) + 1, now))
            actions.append({"command": command, "on": on, "acts": acts, "done": holding(now), "heard": len(seen)})
        time.sleep(1.2)
        end = facts(d.observe().state)
        if pictures:
            picture(d, pictures / f"{row['id']}-end.png")
    last = then(w, row, len(lines))
    problems = [f"line {len(seen) + 1} was never said"] if len(seen) < len(lines) else []
    problems += [p for n, some in enumerate(seen, 1) for p in went_on(row, n, before, some)]
    problems += wrong(last["goal"], start, end, last.get("spare")) + [f"left open: {k} = {end[k]!r}" for k in left_open(start, end)]
    problems += [f"{op}: nothing to do" for op in done_already(last, w, start)] + accepted(last, w, before) + ignored(row, w, before)
    return {"id": row["id"], "problem": "; ".join(problems), "actions": actions, "lines": said, "changed": {k: [start.get(k), end.get(k)] for k in sorted(start.keys() | end.keys()) if start.get(k) != end.get(k)}}


def attempt(row: dict[str, Any], worlds: Path, pictures: Path | None) -> dict[str, Any]:
    for _ in range(2):
        try:
            return play(row, worlds, pictures)
        except Exception:
            problem = traceback.format_exc()
    return {"id": row["id"], "problem": problem, "actions": []}


def run(tasks: Path, worlds: Path, out: Path, at_once: int, pictures: Path | None) -> None:
    rows = [json.loads(line) for line in tasks.read_text(encoding="utf-8").splitlines()]
    have = {json.loads(line)["id"] for line in out.read_text(encoding="utf-8").splitlines()} if out.exists() else set()
    if pictures:
        pictures.mkdir(parents=True, exist_ok=True)
    first = {row["contents"]: row for row in reversed(rows) if not (worlds / row["contents"] / "facts.json").exists()}
    with ProcessPoolExecutor(at_once) as pool, out.open("a", encoding="utf-8") as f:
        for part in ([*first.values()], rows):
            todo = [r for r in part if r["id"] not in have]
            have |= {r["id"] for r in todo}
            for ended in as_completed([pool.submit(attempt, r, worlds, pictures) for r in todo]):
                r = ended.result()
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
                f.flush()
                print(r["id"], len(r["actions"]), r["problem"][-300:], flush=True)
