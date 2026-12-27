"""What LibreOffice shows on the desktop and where, for the program that does the tasks. A model must not see any of it.

inside.py runs next to LibreOffice and answers. Positions are boxes of pixels: left, top, right, bottom.
"""

import json
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Any

import numpy as np
from desktops import dock
from desktops.desktop import Desktop, podman
from numpy.lib.stride_tricks import sliding_window_view

CODE = (Path(__file__).parent / "inside.py").read_text(encoding="utf-8")
ANSWER_SECONDS = 60.0
# The color around selected cells, and the size of the small square at their corner.
FRAME, SQUARE = (233, 84, 32), 5
# Behind selected text in a field is the same color, and in a cell that is being written this one. How much of a patch it covers there.
WRITING, PATCH, FILLED = (0, 0, 0), (9, 9), 0.7
# How far the color of a letter is from what is behind it, and how much of the place the letters cover.
INK, COVERED = 90, 0.04
# The programs that somebody may start or go to at the side of the screen.
BUTTONS = {"files": "org.gnome.Nautilus.desktop", "scalc": "libreoffice-calc.desktop", "simpress": "libreoffice-impress.desktop", "swriter": "libreoffice-writer.desktop", "terminal": "org.gnome.Terminal.desktop"}
Row = dict[str, Any]
Box = list[int]


class Eyes:
    def __init__(self, desktop: Desktop):
        self.desktop, self.stderr = desktop, tempfile.TemporaryFile()
        self.process = podman("exec", "-i", "--workdir", "/home/user", desktop.name, "python3", "-I", "-u", "-X", "faulthandler", "-W", "ignore", "-c", CODE, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.stderr, text=True)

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
        finally:
            late.cancel()
        if not line:
            self.stderr.seek(0)
            raise RuntimeError(f"no answer to {what}\n{self.stderr.read()[-1500:].decode(errors='replace')}")
        answer = json.loads(line)
        if "error" in answer:
            raise RuntimeError(f"{what}: {answer['error']}\n{answer.get('trace', '')}")
        return answer

    def look(self, **more: Any) -> Row:
        return self.ask("look", **more)

    def place(self, **at: Any) -> Row:
        return self.ask("place", at=at)

    def button(self, program: str) -> Box | None:
        """The picture of a program at the side of the screen, if it is there. It has another place in every recording."""
        if not (icon := dock.icons(self.desktop).get(BUTTONS[program])):
            return None
        left, top, right, bottom = icon.box
        return [left + 15, top + 10, right - 15, bottom - 10]

    def square(self, box: Box) -> Box | None:
        """The small square at the lower right corner of a selected cell. Only the picture shows it, as a column can be drawn narrower than LibreOffice says."""
        left, top = int(box[2]) - 60, int(box[3]) - 8
        part = (np.abs(self.desktop.screen().pixels[top : top + 16, left : left + 76].astype(int) - FRAME) < 40).all(2)
        found = [(x, y) for y in range(part.shape[0] - SQUARE + 1) for x in range(part.shape[1] - SQUARE + 1) if part[y : y + SQUARE, x : x + SQUARE].all()]
        return [left + found[0][0], top + found[0][1], left + found[0][0] + SQUARE, top + found[0][1] + SQUARE] if found else None

    def marked(self, box: Box, ground: tuple[int, int, int] = FRAME) -> bool:
        """Whether some of the text in a field is selected, or in a cell that is being written: a patch of the ground has another color. Letters and the lines of a frame never fill one."""
        left, top, right, bottom = (max(0, round(a)) for a in box)
        part = (np.abs(self.desktop.screen().pixels[top:bottom, left:right].astype(int) - ground) < 40).all(2)
        return min(part.shape) >= max(PATCH) and bool(sliding_window_view(part, PATCH).mean((2, 3)).max() > FILLED)

    def raised(self, box: Box, other: Box) -> bool:
        """Whether the ground behind one entry of a menu differs from the ground behind another one, as it does under the pointer."""
        ground = lambda b: np.median(self.desktop.screen().pixels[round(b[1]) + 3 : round(b[3]) - 3, round(b[0]) + 3 : round(b[2]) - 3].reshape(-1, 3), axis=0)
        return bool(np.abs(ground(box) - ground(other)).max() > 8)

    def written(self, box: Box) -> bool:
        """Whether there are letters around the middle of a box. LibreOffice puts the lines of a text that shrinks to fit its frame lower than they are drawn."""
        left, top, right, bottom = (round(a) for a in box)
        across, down = (right - left) // 4, (bottom - top) // 4
        part = self.desktop.screen().pixels[max(0, top + down) : bottom - down, max(0, left + across) : right - across].astype(int)
        return bool(part.size) and (np.abs(part - np.median(part, axis=(0, 1))) > INK).any(axis=2).mean() > COVERED


def middle(box: Box) -> tuple[float, float]:
    return (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
