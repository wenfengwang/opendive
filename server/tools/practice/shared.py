"""What the programs of a practice know of each other: the folder of every step, and whether the loop is still there."""

import fcntl
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

LOOK_SECONDS = 0.2


def folder(root: Path, step: int) -> Path:
    return root / f"step-{step:03d}"


def newest(root: Path) -> int:
    """The last step that has weights."""
    return max(int(path.parent.name.removeprefix("step-")) for path in root.glob("step-*/final"))


@contextmanager
def at_work(root: Path) -> Iterator[None]:
    """Holds a lock for as long as the loop runs. However the loop ends, the lock is free afterwards, so nobody goes on holding a GPU for it."""
    with open(root / "loop.lock", "w") as file:
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit(f"another loop is at work in {root}") from None
        yield


def is_at_work(root: Path) -> bool:
    try:
        with open(root / "loop.lock") as file:
            fcntl.flock(file, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except FileNotFoundError:
        return False
    except BlockingIOError:
        return True
    return False


def follow(root: Path) -> Iterator[None]:
    """Comes back to look for something to do, again and again, until the loop is over."""
    if not is_at_work(root):
        raise SystemExit(f"no loop is at work in {root}, so start it first")
    while is_at_work(root):
        yield
        time.sleep(LOOK_SECONDS)
