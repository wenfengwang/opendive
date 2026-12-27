"""Drives Chromium over a pipe. It runs inside a container without a network, because the pages were written by a model."""

import base64
import json
import os
import subprocess
from typing import Any

FLAGS = ("--headless=new", "--no-sandbox", "--disable-gpu", "--no-first-run", "--disable-extensions", "--disable-background-networking", "--disable-component-update", "--disable-sync",
         "--disable-smooth-scrolling", "--disable-features=Translate,OverlayScrollbar,FluentScrollbar", "--force-color-profile=srgb", "--user-data-dir=/tmp/browser", "--remote-debugging-pipe", "about:blank")
HELD = {"alt": 1, "ctrl": 2, "cmd": 4, "shift": 8}
CODES = {"enter": ("Enter", "Enter", 13), "tab": ("Tab", "Tab", 9), "escape": ("Escape", "Escape", 27), "space": (" ", "Space", 32), "backspace": ("Backspace", "Backspace", 8), "delete": ("Delete", "Delete", 46),
         "home": ("Home", "Home", 36), "end": ("End", "End", 35), "pageup": ("PageUp", "PageUp", 33), "pagedown": ("PageDown", "PageDown", 34),
         "up": ("ArrowUp", "ArrowUp", 38), "down": ("ArrowDown", "ArrowDown", 40), "left": ("ArrowLeft", "ArrowLeft", 37), "right": ("ArrowRight", "ArrowRight", 39)}
TICK = 120


class Broken(RuntimeError):
    pass


class Browser:
    """One page of `size` CSS pixels, drawn `scale` times as large. All places are in CSS pixels."""

    def __init__(self, size: tuple[int, int], scale: float = 1.0):
        read, self._out = os.pipe()
        self._in, write = os.pipe()
        self._process = subprocess.Popen(["sh", "-c", f'exec chromium "$@" 3<&{read} 4>&{write}', "sh", f"--force-device-scale-factor={scale:g}", *FLAGS], pass_fds=(read, write), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        os.close(read)
        os.close(write)
        self._number, self._left, self._session, self.size, self.scale = 0, b"", None, size, scale
        target = next(t for t in self.call("Target.getTargets")["targetInfos"] if t["type"] == "page")
        self._session = self.call("Target.attachToTarget", targetId=target["targetId"], flatten=True)["sessionId"]
        self.call("Page.enable")
        self.call("Emulation.setDeviceMetricsOverride", width=size[0], height=size[1], deviceScaleFactor=0, mobile=False)
        self.call("Emulation.setFocusEmulationEnabled", enabled=True)

    def __enter__(self) -> "Browser":
        return self

    def __exit__(self, *_: Any) -> None:
        self._process.kill()
        self._process.wait()

    def _read(self) -> dict[str, Any]:
        while b"\0" not in self._left:
            data = os.read(self._in, 1 << 20)
            if not data:
                raise Broken("the browser is gone")
            self._left += data
        message, _, self._left = self._left.partition(b"\0")
        return json.loads(message)

    def call(self, method: str, **params: Any) -> dict[str, Any]:
        self._number += 1
        message = {"id": self._number, "method": method, "params": params} | ({"sessionId": self._session} if self._session else {})
        data = json.dumps(message).encode() + b"\0"
        while data:
            data = data[os.write(self._out, data):]
        while (answer := self._read()).get("id") != self._number:
            pass
        if "error" in answer:
            raise Broken(f"{method}: {answer['error']['message']}")
        return answer["result"]

    def open(self, url: str) -> None:
        self.call("Page.navigate", url=url)
        for _ in range(600):
            if self.js("document.readyState") == "complete" and self.js("location.href") != "about:blank":
                return
        raise Broken("the page does not finish loading")

    def js(self, code: str) -> Any:
        answer = self.call("Runtime.evaluate", expression=code, returnByValue=True, awaitPromise=True)
        if "exceptionDetails" in answer:
            raise Broken(answer["exceptionDetails"].get("exception", {}).get("description", "error")[:600])
        return answer["result"].get("value")

    def settle(self) -> None:
        self.js("new Promise(done => requestAnimationFrame(() => requestAnimationFrame(() => done(1))))")

    def _mouse(self, kind: str, at: tuple[float, float], **more: Any) -> None:
        self.call("Input.dispatchMouseEvent", type=kind, x=at[0], y=at[1], **more)

    def move(self, at: tuple[float, float]) -> None:
        self._mouse("mouseMoved", at)

    def click(self, at: tuple[float, float], button: str = "left", count: int = 1) -> None:
        self.move(at)
        held = {"left": 1, "right": 2, "middle": 4}[button]
        for number in range(1, count + 1):
            self._mouse("mousePressed", at, button=button, buttons=held, clickCount=number)
            self._mouse("mouseReleased", at, button=button, buttons=0, clickCount=number)

    def drag(self, start: tuple[float, float], end: tuple[float, float]) -> None:
        self.move(start)
        self._mouse("mousePressed", start, button="left", buttons=1, clickCount=1)
        for part in (0.1, 0.4, 0.7, 0.95, 1.0):
            self._mouse("mouseMoved", (start[0] + (end[0] - start[0]) * part, start[1] + (end[1] - start[1]) * part), button="left", buttons=1)
        self._mouse("mouseReleased", end, button="left", buttons=0, clickCount=1)

    def wheel(self, at: tuple[float, float], ticks: int, axis: str = "y") -> None:
        """Positive is up or right, like the scroll of the model."""
        for _ in range(abs(ticks)):
            step = TICK if ticks > 0 else -TICK
            self._mouse("mouseWheel", at, deltaX=step if axis == "x" else 0, deltaY=-step if axis == "y" else 0)
        self.settle()

    def text(self, text: str) -> None:
        for number, line in enumerate(text.split("\n")):
            if number:
                self.press("enter")
            if line:
                self.call("Input.insertText", text=line)

    def press(self, keys: str) -> None:
        *held, name = keys.split("+")
        modifiers = sum(HELD[each] for each in held)
        if name in CODES:
            key, code, number = CODES[name]
        elif name[0] == "f" and name[1:].isdigit():
            key = code = name.upper()
            number = 111 + int(name[1:])
        else:
            key, code, number = name.upper() if "shift" in held else name, f"Key{name.upper()}" if name.isalpha() else f"Digit{name}" if name.isdigit() else "", ord(name.upper())
        fields = {"key": key, "code": code, "windowsVirtualKeyCode": number, "modifiers": modifiers}
        text = "\r" if name == "enter" else key if len(key) == 1 and not modifiers & 7 else ""
        commands = {"a": ["selectAll"], "c": ["copy"], "x": ["cut"], "z": ["undo"]}.get(name, []) if "ctrl" in held else []
        self.call("Input.dispatchKeyEvent", type="keyDown" if text else "rawKeyDown", **fields, **({"text": text} if text else {}), commands=commands)
        self.call("Input.dispatchKeyEvent", type="keyUp", **fields)

    def picture(self) -> bytes:
        """A picture in which the caret is always visible."""
        self.js("RT.steady()")
        return base64.b64decode(self.call("Page.captureScreenshot", format="png", optimizeForSpeed=True)["data"])
