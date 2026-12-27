"""What the programs on the desktop show and where, for the program that does the tasks. A model must not see any of it.

inside.py runs next to them and answers. Positions are boxes of pixels: left, top, right, bottom.
"""

import json
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

import numpy as np
from desktops.desktop import Desktop, podman

HERE = Path(__file__).parent
# Both parts go in as one text, because the desktop has none of these files.
CODE = f"import sys, types\nkept = types.ModuleType('kept')\nexec({(HERE / 'kept.py').read_text(encoding='utf-8')!r}, kept.__dict__)\nsys.modules['kept'] = kept\n" + (HERE / "inside.py").read_text(encoding="utf-8")
ANSWER_SECONDS = 60.0
READY_SECONDS = 20.0
CALM_SECONDS, CALM_LIMIT = 0.4, 5.0
CURSOR_PIXELS = 300
Row = dict[str, Any]
Box = list[int]


class Eyes:
    def __init__(self, desktop: Desktop):
        self.desktop, self.stderr = desktop, tempfile.TemporaryFile()
        self.process = podman("exec", "-i", "--workdir", "/home/user", desktop.name, "python3", "-I", "-u", "-X", "faulthandler", "-W", "ignore", "-c", CODE, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.stderr, text=True)
        self.look()

    def __enter__(self) -> "Eyes":
        return self

    def __exit__(self, *_: Any) -> None:
        self.process.kill()
        self.process.wait()

    def ask(self, what: str, **more: Any) -> Row:
        late = threading.Timer(ANSWER_SECONDS, self.process.kill)
        late.start()
        try:
            self.process.stdin.write(json.dumps({"ask": what} | more) + "\n")
            self.process.stdin.flush()
            line = self.process.stdout.readline()
        except BrokenPipeError:
            line = ""
        finally:
            late.cancel()
        if not line:
            self.stderr.seek(0)
            raise RuntimeError(f"no answer to {what}\n{self.stderr.read()[-1500:].decode(errors='replace')}")
        answer = json.loads(line)
        if "error" in answer:
            raise RuntimeError(f"{what}: {answer['error']}\n{answer.get('trace', '')}")
        return answer

    def look(self) -> Row:
        return self.ask("look")


def calm(desktop: Desktop, seconds: float = CALM_SECONDS, limit: float = CALM_LIMIT) -> np.ndarray:
    """Waits until the picture below the clock shows nothing new, and returns it. A cursor may blink."""
    end, known, since = time.monotonic() + limit, [], time.monotonic()
    while True:
        now = desktop.screen().pixels[40:]
        if all(np.count_nonzero((now != picture).any(2)) > CURSOR_PIXELS for picture in known):
            known, since = [*known[-3:], now], time.monotonic()
        elif time.monotonic() - since > seconds:
            return now
        if time.monotonic() > end:
            return now
        time.sleep(0.1)
