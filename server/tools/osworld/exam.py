"""Sets a task up on a desktop and checks it, both with OSWorld's own code.

That code runs in a container of its own beside the desktop. The two share a network that nothing else is on, and only the check container
can read the correct files. In the desktop, OSWorld needs a server that carries out any command. It runs only while a task is set up or
checked, so whoever does the task has nothing but the mouse and the keyboard.
"""

import json
import subprocess
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from desktops.desktop import ISOLATION, Desktop, image, in_time, podman
from desktops.episode import LIMIT_SECONDS, Agent, play
from desktops.mac import MacDesktop, open_desktop
from desktops.voice import Clip
from sd_server import eventlog

from .tasks import Task

IMAGE = Path(__file__).parent / "checker"
LIMITS = ("--pids-limit", "256", "--memory", "4g", "--cpus", "4")
SECONDS_BEFORE_CHECK = 20
SERVER = """
import os, sys, threading
sys.path.insert(0, '/osworld')
import main
threading.Thread(target=lambda: (sys.stdin.read(), os._exit(0)), daemon=True).start()
main.app.run(host='127.0.0.1', port=5000)
"""


class Exam:
    """What OSWorld's code reports while it works goes into the file `log`."""

    def __init__(self, task: Task, desktop: Desktop, log: str | Path):
        self.desktop, self.name = desktop, f"{desktop.name}-examiner"
        self._log = open(log, "x", encoding="utf-8")
        alone = [f for f in ISOLATION if not f.startswith("--network")]
        mounts = {task.copies.code: "/osworld", task.copies.files: "/files", Path(__file__).parent / "examiner.py": "/tools/examiner.py"}
        if task.copies.answers and (by_hand := task.copies.answers / task.id).is_dir():
            mounts[by_hand] = "/answers"
        self._process = podman(
            "run", "--rm", "-i", "--name", self.name, "--pull", "never", "--log-driver", "none", *self._beside(), *alone, *LIMITS, "--tmpfs", "/tmp:rw,size=2g,mode=1777",
            *(arg for here, there in mounts.items() for arg in ("-v", f"{here}:{there}:ro")), "--workdir", "/osworld", image(IMAGE),
            "python3", "-I", "-c", "import sys; sys.path.insert(0, '/tools'); from examiner import main; main()",
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self._log, text=True)
        print(json.dumps([task.spec, desktop.app.size]), file=self._process.stdin, flush=True)

    def __enter__(self) -> "Exam":
        return self

    def __exit__(self, *_: Any) -> None:
        with in_time(self._process, self.name):
            self._process.communicate()
        self._log.close()

    def set_up(self, with_answer: bool = False) -> bool:
        """Returns once the screen has come to rest. `with_answer` starts the task with the correct files, if it has any, to show that they pass."""
        if not self._ask("set_up", with_answer):
            return False
        self.desktop.settle()
        return True

    def score(self, impossible: bool = False) -> float:
        """From 0 to 1. `impossible` is whether the task was given up as impossible, which is the right answer to some."""
        return self._ask("score", impossible)

    def save_files(self, archive: Path) -> None:
        """What the user has at the end, without the settings of the programs."""
        with archive.open("xb") as file:
            copying = podman("exec", self.desktop.name, "tar", "-c", "-C", "/home/user", "--exclude=./.*", ".", stdout=file, stderr=self._log)
            with in_time(copying):
                copying.wait()

    def _beside(self) -> tuple[str, ...]:
        """How the check container gets to the desktop, as options of podman."""
        return (f"--network=container:{self.desktop.name}",)

    def _ask(self, name: str, *arguments: Any) -> Any:
        with self._server(), in_time(self._process, self.name):
            print(json.dumps([name, arguments]), file=self._process.stdin, flush=True)
            answer = json.loads(self._process.stdout.readline())
        if "error" in answer:
            raise RuntimeError(answer["error"])
        return answer["value"]

    @contextmanager
    def _server(self) -> Iterator[None]:
        server = podman("exec", "-i", "--workdir", "/home/user", self.desktop.name, "python3", "-I", "-c", SERVER,
                        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            yield
        finally:
            with in_time(server):
                server.communicate()


def examine(task: Task, desktop: Desktop, log: str | Path) -> Exam:
    """The exam for this desktop."""
    if isinstance(desktop, MacDesktop):
        from .mac import MacExam

        return MacExam(task, desktop, log)
    return Exam(task, desktop, log)


def run(task: Task, agent: Agent, path: str | Path, *, clips: Mapping[str, Clip] | None = None, limit: float = LIMIT_SECONDS, pointer: bool = False) -> float:
    """Runs one episode, logs it in `path`, saves the user's files beside it and returns OSWorld's score. The rest is as for our own tasks.

    The check waits as long as in OSWorld's own program, because an application may still be busy with the last action.
    """
    with open_desktop(task.app, pointer=pointer) as desktop, examine(task, desktop, Path(path).with_suffix(".osworld.txt")) as exam:
        exam.set_up()
        play(task, desktop, agent, path, clips=clips, limit=limit)
        time.sleep(SECONDS_BEFORE_CHECK)
        claims = eventlog.load(path).all("model.status")
        score = exam.score(bool(claims) and claims[-1]["status"] == "impossible")
        exam.save_files(Path(path).with_suffix(".files.tar"))
        return score
