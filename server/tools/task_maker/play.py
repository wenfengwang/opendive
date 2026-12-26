"""Carries out the reference of every task on an isolated desktop and keeps the tasks where exactly the wanted things changed."""

import json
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

from .tasks import accepted, build, done_already, world, wrong

MOST = 60
QUIET = {"newmail": "", "chatin": "", "updnote": "99999", "popat": "9999"}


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


def picture(d: Desktop, path: Path) -> None:
    pixels = d.screen().pixels
    chunk = lambda kind, data: struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    lines = b"".join(b"\0" + row.tobytes() for row in pixels)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", pixels.shape[1], pixels.shape[0], 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(lines, 6)) + chunk(b"IEND", b""))


def play(row: dict[str, Any], worlds: Path, pictures: Path | None) -> dict[str, Any]:
    known = worlds / row["contents"] / "facts.json"
    row = row | {"start": QUIET | row["start"]}
    actions: list[dict[str, Any]] = []
    with Desktop(opened(build(row, worlds))) as d:
        time.sleep(1.0)
        obs = still(d)
        start = facts(obs.state)
        before = {k: v for k, v in start.items() if lasting(k)}
        if not known.exists():
            known.write_text(json.dumps(before, ensure_ascii=False, indent=1), encoding="utf-8")
        elif json.loads(known.read_text(encoding="utf-8")) != before:
            return {"id": row["id"], "problem": "the applications did not start as the contents say"}
        task = build(row, worlds)
        d.start_clock(time.monotonic())
        idle = 0
        while not task.done(obs) and len(actions) < MOST and idle < 12:
            command = next((c for a in task.next_actions(obs)[:1] if (c := to_command(a, obs))), None)
            if command is None:
                idle += 1
                time.sleep(0.25)
            else:
                idle = 0
                if pictures:
                    picture(d, pictures / f"{row['id']}-{len(actions):02d}.png")
                wanted = task.next_actions(obs)[0]
                d.send(command).wait()
                actions.append({"command": command, "on": next((n for n in getattr(wanted, "names", ()) if n in obs.rects), None)})
            obs = still(d)
        time.sleep(1.2)
        end = facts(d.observe().state)
        if pictures:
            picture(d, pictures / f"{row['id']}-end.png")
    problems = wrong(row["goal"], start, end) + [f"left open: {k} = {v!r}" for k, v in end.items() if ".draft." in k and not k.startswith("shop.") and start.get(k) != v]
    w, _ = world(worlds / row["contents"])
    problems += [f"{op}: nothing to do" for op in done_already(row, w, start)] + accepted(row, w, before)
    return {"id": row["id"], "problem": "; ".join(problems), "actions": actions, "changed": {k: [start.get(k), end.get(k)] for k in sorted(start.keys() | end.keys()) if start.get(k) != end.get(k)}}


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
