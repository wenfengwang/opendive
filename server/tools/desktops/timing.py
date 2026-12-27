"""Measures how far the times in a log are from when things happened, and how long actions take to stop.

`witness.py` tells what the X server received and when the screen changed, and the page tells when it received an input.
"""

import json
import random
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from statistics import median
from subprocess import PIPE
from typing import Any

from closed_loop.apps import WebApp
from sd_server import eventlog

from .desktop import Desktop, in_time, podman
from .voice import Voice

SOURCE = (Path(__file__).parent / "witness.py").read_text(encoding="utf-8")
PAGE = WebApp("input.html", "newest=10")
PAGE_CLOCK_SECONDS = 0.0001
SCREENS = 10


def pointer(kind: str, x: int, y: int) -> dict[str, Any]:
    return {"type": kind, "x": {"absolute": x}, "y": {"absolute": y}}


def drag(to: int) -> list[dict[str, Any]]:
    return [pointer("computer.drag", 100, 200), pointer("computer.move", to, 500), {"type": "computer.release"}]


SHORT = [
    [{"type": "computer.click", "at": [640, 400]}],
    [{"type": "computer.press", "key": "a"}],
    [{"type": "computer.text", "text": "Hello"}],
    [{"type": "computer.scroll", "dx": 0, "dy": 150}],
    drag(200),
]
LONG = {
    "typing English": [{"type": "computer.text", "text": "The quick brown fox jumps over the lazy dog. " * 10}],
    "typing Chinese": [{"type": "computer.text", "text": "天地玄黄宇宙洪荒日月盈昃辰宿列张寒来暑往秋收冬藏闰余成岁律吕调阳云腾致雨露结为霜金生丽水玉出昆冈" * 3}],
    "dragging": drag(1100),
    "scrolling": [{"type": "computer.scroll", "dx": 0, "dy": 5000}],
}


def listen(over: threading.Event, late: list[float]) -> None:
    """Hears one second after another, as a model does."""
    voice, start = Voice(), time.monotonic()
    while not over.is_set():
        start += 1
        voice.hear(start - 1, start)
        late.append(time.monotonic() - start)


def measure(path: Path, tries: int) -> list[dict[str, Any]]:
    stops, shown, looks, late, over = [], [], [], [], threading.Event()
    listening = threading.Thread(target=listen, args=(over, late))
    with Desktop(PAGE) as desktop:
        listening.start()
        witness = podman("exec", "-i", desktop.name, "python3", "-I", "-c", SOURCE, stdin=PIPE, stdout=PIPE, text=True)
        with in_time(witness):
            x, y = json.loads(witness.stdout.readline())
        log = desktop.record(path, episode=path.stem, task="timing", agent="timing")
        for _ in range(tries):
            for commands in SHORT:
                for action in [desktop.send(command) for command in commands]:
                    action.wait()
                time.sleep(0.3)
            for kind, commands in LONG.items():
                actions = [desktop.send(command) for command in commands]
                while actions[0].started is None:
                    time.sleep(0.001)
                asked = time.monotonic()
                desktop.screen()
                looks.append(time.monotonic() - asked)
                time.sleep(random.uniform(0.0, 0.8))
                desktop.cancel()
                for action in actions:
                    action.wait()
                stops.append((kind, [action.id for action in actions]))
                time.sleep(1)
            print("count", file=witness.stdin, flush=True)
            for _ in range(SCREENS):
                time.sleep(random.uniform(0.01, 0.05))
                screen = desktop.screen()
                shown.append((screen.id, int.from_bytes(screen.pixels[y, x].tobytes())))
            print("stop", file=witness.stdin, flush=True)
            time.sleep(0.2)
        over.set()
        listening.join()
        desktop.end("finished")
        with in_time(witness):
            seen = json.loads(witness.communicate()[0])
    seen = {"inputs": [[*map(log.at, one["t"])] for one in seen["inputs"]], "paints": [[*map(log.at, paint)] for paint in seen["paints"]], "shown": shown,
            "stops": stops, "page": log.at(time.monotonic() - time.time())}
    path.with_suffix(".witness.json").write_text(json.dumps(seen))
    delays = {"a second of sound, late by": late, "a screenshot during an action, after": looks}
    return [*compare(eventlog.load(path), **seen), *({"what": what, "seconds": seconds} for what, all_ in delays.items() for seconds in all_)]


def compare(log: eventlog.Episode, inputs: list, paints: list, shown: list, stops: list, page: float) -> Iterator[dict[str, Any]]:
    """`inputs` and `paints` are pairs: the earliest and the latest time at which each can have happened."""
    def times(what: str, event: dict[str, Any], earliest: float, latest: float) -> dict[str, Any]:
        t, err = event["t"], event["err"]
        return {"what": what, "seconds": max(abs(t - earliest), abs(t - latest)), "within": earliest - err <= t <= latest + err}

    actions = log.actions()
    own = {name: [i for i in inputs if a["started"]["t"] <= i[1] and i[0] <= a["finished"]["t"]] for name, a in actions.items() if "started" in a}
    for name, mine in own.items():
        a = actions[name]
        yield times("action.started", a["started"], *mine[0])
        if a["finished"]["status"] == "succeeded":
            yield times("action.finished", a["finished"], *mine[-1])
        if "put_back" in a:
            yield times("action.put_back", a["put_back"], *mine[-2])
        painted = next((p for p in paints if a["started"]["t"] <= p[1] and p[0] <= a["finished"]["t"]), None)
        if painted and "visible" in a:
            yield times("action.visible", a["visible"], *painted)

    screens = {e["id"]: e for e in log.all("screen")}
    for name, number in shown:
        yield times("screen", screens[name], paints[number - 1][0], paints[number][1])

    received = 0
    for state in log.all("state"):
        if state["value"]["received"] > received:
            received = state["value"]["received"]
            happened = page + state["value"]["events"][-1]["t"]
            yield times("state", state, happened, happened + PAGE_CLOCK_SECONDS)

    for kind, names in stops:
        asked = min(actions[name]["cancel.requested"]["t"] for name in names if "cancel.requested" in actions[name])
        put_back = min((actions[name]["put_back"]["t"] for name in names if "put_back" in actions[name]), default=float("inf"))
        last = max(i[1] for name in names for i in own.get(name, ()) if i[0] < put_back)
        yield {"what": f"{kind}, the last input", "seconds": max(0.0, last - asked)}
        yield {"what": f"{kind}, finished", "seconds": max(actions[name]["finished"]["t"] for name in names) - asked}
    yield {"what": "inputs outside an action", "inputs": len(inputs) - sum(map(len, own.values()))}


def table(rows: list[dict[str, Any]]) -> str:
    out = [f"{'':38}{'count':>7}{'median':>12}{'longest':>12}{'wrong':>8}"]
    for what in dict.fromkeys(row["what"] for row in rows if "seconds" in row):
        mine = [row for row in rows if row["what"] == what]
        seconds = [row["seconds"] for row in mine]
        wrong = sum(not row["within"] for row in mine) if "within" in mine[0] else ""
        out.append(f"{what:38}{len(mine):7}{median(seconds) * 1000:9.1f} ms{max(seconds) * 1000:9.1f} ms{wrong:>8}")
    return "\n".join([*out, f"{sum(row.get('inputs', 0) for row in rows)} inputs came outside an action"])
