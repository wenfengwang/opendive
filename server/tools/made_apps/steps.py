"""Carries applications from one step to the next until their tasks can be used.

Some steps need the model that writes and others a browser, and these can be on different computers. Every step leaves one file in the folder `steps` of its
application, which has all that the next step needs and names it. So the work goes on where it was stopped, and two computers only have to exchange these files.
"""

import json
import os
import time
import traceback
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

Row = dict[str, Any]
Step = Callable[[Path, Row], Row]
END = ("ready", "dropped")
# An application with requests for some of its tasks can be used already.
USABLE = ("ready", "say_rest")
# How many goals have to work, how few are enough once the model has tried again, and how often it is asked for goals.
ENOUGH, FEWEST, ASKED = 8, 6, 2


def after_goals(good: int, asked: int) -> Row:
    """What comes after so many goals work, once the model has been asked for goals so often."""
    if good >= ENOUGH or asked >= ASKED and good >= FEWEST:
        return {"next": "agree"}
    return {"next": "goals_repair"} if asked < ASKED else {"next": "dropped", "why": f"only {good} goals work"}


def last(folder: Path) -> Row | None:
    files = sorted((folder / "steps").glob("[0-9]*.json"))
    return json.loads(files[-1].read_text(encoding="utf-8")) | {"number": len(files)} if files else None


def leave(folder: Path, name: str, row: Row) -> None:
    """Other programs see the file only once it is complete."""
    there = folder / "steps"
    there.mkdir(parents=True, exist_ok=True)
    number = len([*there.glob("[0-9]*.json")])
    part = there / f"part-{os.getpid()}-{name}"
    part.write_text(json.dumps({key: value for key, value in row.items() if key != "number"} | {"step": name, "at": round(time.time())}, ensure_ascii=False), encoding="utf-8")
    part.replace(there / f"{number:02d}-{name}.json")


def take(folder: Path, row: Row, step: Step) -> str:
    begun = time.time()
    name = row["next"]
    done = row | step(folder, row)
    leave(folder, name, done)
    return f"{folder.name} {name} -> {done['next']} in {time.time() - begun:.0f} s{': ' + str(done['why'])[:200] if done['next'] == 'dropped' else ''}"


def work(root: Path, kinds: dict[str, tuple[Step, int]], until_done: bool, pause: float = 2.0) -> None:
    """`kinds` has the steps that this computer does and how many of each at once. A step that fails is left alone until the program starts again or the files change."""
    pools = {name: ThreadPoolExecutor(at_once, thread_name_prefix=name) for name, (_, at_once) in kinds.items()}
    busy: dict[Path, Any] = {}
    failed: dict[Path, int] = {}
    while True:
        for folder, job in [*busy.items()]:
            if job.done():
                del busy[folder]
                if error := job.exception():
                    failed[folder] = last(folder)["number"]
                    print(f"{folder.name} failed\n" + "".join(traceback.format_exception(error)[-4:]), flush=True)
                else:
                    print(f"{time.strftime('%H:%M:%S', time.gmtime())} {job.result()}", flush=True)
        open_ones = 0
        for folder in sorted(path.parent for path in root.glob("*/steps")):
            if folder in busy:
                open_ones += 1
                continue
            row = last(folder)
            if not row or row["next"] in END or failed.get(folder) == row["number"]:
                continue
            open_ones += 1
            if row["next"] in kinds:
                busy[folder] = pools[row["next"]].submit(take, folder, row, kinds[row["next"]][0])
        if until_done and not open_ones:
            return
        time.sleep(pause)
