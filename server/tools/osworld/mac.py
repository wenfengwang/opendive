"""The exam on a Mac. OSWorld's code stays as it is and believes that it talks to its own server on an Ubuntu desktop. That server is here instead, and does the same on the Mac.

Most commands run there as they are, because the programs have their settings where they are on Ubuntu, and `names.sh` stands in for the programs that only Ubuntu has.
"""

import ast
import json
import re
import shlex
import socketserver
import subprocess
import tempfile
import threading
import time
import traceback
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl
from xml.sax.saxutils import escape

from desktops.mac import MacDesktop, Window

from .exam import Exam

NAMES = Path(__file__).parent / "names.sh"
NAMED = "Library/MacDesktop/names"
CHROME = 1337
WINDOW_SECONDS = 60.0
# Chromium describes its windows a moment after the first question.
ADDRESS_SECONDS = 5.0
# How long pyautogui waits after everything it does.
PAUSE_SECONDS = 0.1
PIXELS_PER_NOTCH = 50
# What OSWorld says for Ubuntu, and what is meant on a Mac. A Mac has other names for its terminals, and nobody becomes the administrator.
INSTEAD = {"snap/chromium/common/chromium": ".config/google-chrome", "platform.system()": "'Linux'", "platform.machine()": "'aarch64'", "pts/|tty": "s[0-9]", "sudo ": ""}
UNKNOWN_TO_TAR = "--recursive-unlink"
# These don't put their names into the titles of their windows there.
PROGRAMS = {"VSCodium": "VSCodium", "Chromium": "Chromium", "Terminal": "Terminal"} | {f"LibreOffice {kind}": "LibreOffice" for kind in ("Calc", "Impress", "Writer")}
CLASSES = {"Mail.thunderbird": "Thunderbird"}
ADDRESS = "Address and search bar"
# The Finder keeps how a folder looks in a file of its own there.
TREE = """
import json, os, sys

def tree(path):
    return {"type": "directory", "name": os.path.basename(path), "children": [tree(e.path) if e.is_dir() else {"type": "file", "name": e.name} for e in os.scandir(path) if e.name != ".DS_Store"]}

print(json.dumps(tree(sys.argv[1])))
"""


class Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    """`answer` has the routes of OSWorld's `desktop_env/server/main.py` that our tasks need."""

    daemon_threads = True

    def __init__(self, way: Path, desktop: MacDesktop):
        super().__init__(str(way), Request)
        self.desktop, script = desktop, NAMES.read_text(encoding="utf-8")
        names = [name for listed in re.findall(r"^([a-z][a-z| -]*)\)", script, re.M) for name in listed.split(" | ")]
        desktop.run("sh", "-c", 'mkdir -p "$0" && cd "$0" && cat >names.sh && chmod +x names.sh && for name; do ln -sf names.sh "$name"; done', NAMED, *names, data=script.encode())

    def answer(self, route: str, asked: dict[str, Any]) -> Any:
        match route.split("/")[-1]:
            case "upload":
                self.desktop.run("sh", "-c", 'mkdir -p "$(dirname "$1")" && cat >"$1"', "sh", self._here(asked["file_path"].decode()), data=asked["file_data"])
                return "uploaded"
            case "file":
                return self._file(self._here(asked["file_path"]))
            case "list_directory":
                return {"directory_tree": json.loads(self.desktop.run("python3", "-c", TREE, self._here(asked["path"])))}
            case "execute":
                return self._execute(asked["command"], asked.get("shell", False))
            case "execute_with_verification":
                done, end = self._execute(asked["command"], asked["shell"]), time.monotonic() + asked["max_wait_time"]
                while self._execute(asked["verification"]["command_success"], True)["returncode"]:
                    if time.monotonic() > end:
                        raise TimeoutError("the command has not done what it is for")
                    time.sleep(asked["check_interval"])
                return done
            case "launch":
                self._launch(self._words(asked["command"], asked.get("shell", False)))
                return "launched"
            case "open_file":
                self._open(self._here(asked["path"]))
                return "opened"
            case "activate_window":
                if found := self._window(asked["window_name"], asked["strict"]):
                    self._bring(found)
                return "activated"
            case "close_window":
                self.desktop.ask("end", CLASSES[asked["window_name"]])
                return "closed"
            case "terminal":
                front = next((window for window in self.desktop.windows() if window.shown), None)
                return {"status": "success", "output": self.desktop.ask("text", str(front.process), "AXTextArea").rstrip() if front and front.program == "Terminal" else None}
            case "accessibility":
                # The only thing in it that a check looks for.
                browser, address, end = next((window for window in self.desktop.windows() if window.program == "Chromium"), None), "", time.monotonic() + ADDRESS_SECONDS
                while browser and not (address := self.desktop.ask("text", str(browser.process), "AXTextField", ADDRESS)) and time.monotonic() < end:
                    time.sleep(0.2)
                return {"AT": f'<desktop-frame><application name="Chromium"><entry name="{ADDRESS}">{escape(address)}</entry></application></desktop-frame>'}
        raise NotImplementedError(route)

    def _here(self, text: str) -> str:
        for theirs, ours in {"/home/user": self.desktop.home, **INSTEAD}.items():
            text = text.replace(theirs, ours)
        return text

    def _words(self, command: str | list[str], shell: bool) -> list[str]:
        words = [self._here(word) for word in ([command] if isinstance(command, str) else command) if word != UNKNOWN_TO_TAR]
        if shell:
            return ["sh", "-c", *words]
        return shlex.split(words[0]) if isinstance(command, str) else words

    def _named(self, words: list[str], then: str) -> list[str]:
        """The command with the names of Ubuntu. `then` is what the shell does with it."""
        return ["sh", "-c", f'PATH="$HOME/{NAMED}:$PATH"; {then}', "sh", *words]

    def _file(self, path: str) -> bytes:
        status, content, problem = self.desktop.ended("cat", path)
        if status:
            raise FileNotFoundError(problem.decode())
        if path.endswith("/Default/Preferences"):
            # On a Mac, Chromium has the settings that others like to change in a second file.
            _, secure, _ = self.desktop.ended("cat", f"{path.removesuffix('Preferences')}Secure Preferences")
            content = json.dumps(together(json.loads(content), json.loads(secure or b"{}"))).encode()
        return content

    def _execute(self, command: str | list[str], shell: bool) -> dict[str, Any]:
        words = self._words(command, shell)
        if words == ["wmctrl", "-lp"]:
            listed = "".join(f"0x{window.id:08x}  0 {window.process} mac {window.title}\n" for window in self.desktop.windows() if window.shown)
            return {"status": "success", "output": listed, "error": "", "returncode": 0}
        if words[0] in ("python", "python3") and words[1:2] == ["-c"]:
            words[2] = self._play(words[2])
        status, out, err = self.desktop.ended(*self._named(words, 'exec "$@"'))
        return {"status": "success", "output": out.decode(errors="replace"), "error": err.decode(errors="replace"), "returncode": status}

    def _launch(self, words: list[str]) -> None:
        if words == ["pkill", "chrome"]:
            self.desktop.ask("end", "Chromium")
        # What OSWorld wants from socat, `Chrome` does here.
        elif words[0] != "socat":
            self.desktop.run(*self._named([words[0].removeprefix("/usr/bin/"), *words[1:]], '"$@" >/dev/null 2>&1 &'))

    def _open(self, path: str) -> None:
        self.desktop.run("open", path)
        self._bring(self._until_shown(path, lambda window: Path(path).stem in window.title))

    def _until_shown(self, what: str, wanted: Callable[[Window], bool]) -> Window:
        end = time.monotonic() + WINDOW_SECONDS
        while not (found := next((window for window in self.desktop.windows() if window.shown and wanted(window)), None)):
            if time.monotonic() > end:
                raise TimeoutError(f"no window for {what}")
            time.sleep(0.2)
        return found

    def _window(self, name: str, strict: bool) -> Window | None:
        title, _, program = name.rpartition(" - ")
        wanted = title if program in PROGRAMS else name
        for window in self.desktop.windows():
            if PROGRAMS.get(program, window.program) == window.program and (window.title == wanted if strict else wanted.lower() in window.title.lower()):
                return window
        return None

    def _bring(self, window: Window) -> None:
        self.desktop.ask("front", str(window.process), window.title)

    def _play(self, script: str) -> str:
        """Does with the desktop's own mouse and keyboard what a script would do with `pyautogui`, and returns what else there is in it."""
        lines = ast.parse(script).body
        calls = [line.value for line in lines if isinstance(line, ast.Expr) and isinstance(line.value, ast.Call)]
        if not any(ast.unparse(call.func).startswith("pyautogui.") for call in calls):
            return "\n".join(text for text in map(ast.unparse, lines) if "pyautogui" not in text)
        for call in calls:
            name, values = ast.unparse(call.func), [ast.literal_eval(value) for value in call.args]
            options = {option.arg: ast.literal_eval(option.value) for option in call.keywords}
            if name == "time.sleep":
                time.sleep(*values)
            else:
                getattr(self, f"_{name.removeprefix('pyautogui.')}")(*values, **options)
                time.sleep(PAUSE_SECONDS)
        return ""

    def _act(self, kind: str, **command: Any) -> None:
        if (done := self.desktop.act({"type": f"computer.{kind}", **command})).status != "succeeded":
            raise RuntimeError(f"{kind} {command} has {done.status}")

    def _hotkey(self, *keys: str | list[str]) -> None:
        keys = [key for some in keys for key in ([some] if isinstance(some, str) else some)]
        if keys == ["ctrl", "alt", "t"]:
            before = {window.id for window in self.desktop.windows()}
            self.desktop.run("open", "-a", "Terminal", self.desktop.home)
            self._until_shown("Terminal", lambda window: window.program == "Terminal" and window.id not in before)
        else:
            self._act("hotkey", keys=self.desktop.shortcut(*keys))

    def _press(self, keys: str | list[str], presses: int = 1, interval: float = 0.0) -> None:
        for _ in range(presses):
            for key in [keys] if isinstance(keys, str) else keys:
                self._act("press", key=key)
            time.sleep(interval)

    def _write(self, text: str) -> None:
        self._act("type", text=text)

    def _click(self, x: int, y: int) -> None:
        self._act("click", at=[x, y])

    def _scroll(self, notches: int) -> None:
        self._act("scroll", dy=-PIXELS_PER_NOTCH * notches)


class Request(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self._answer({})

    def do_POST(self) -> None:
        body, kind = self.rfile.read(int(self.headers["Content-Length"])), self.headers.get("Content-Type", "")
        if kind.startswith("multipart/"):
            self._answer(parts(body, kind.partition("boundary=")[2].strip('"')))
        else:
            self._answer(json.loads(body) if kind.startswith("application/json") else dict(parse_qsl(body.decode())))

    def _answer(self, asked: dict[str, Any]) -> None:
        try:
            status, answer = 200, self.server.answer(self.path, asked)
        except FileNotFoundError as problem:
            status, answer = 404, {"error": str(problem)}
        except Exception:
            status, answer = 500, {"status": "error", "message": traceback.format_exc()}
        body = answer if isinstance(answer, bytes) else answer.encode() if isinstance(answer, str) else json.dumps(answer).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json" if isinstance(answer, dict) else "application/octet-stream")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_: Any) -> None:
        pass


class Chrome(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    """OSWorld talks to Chromium itself through the port that the browser opens on the Mac."""

    daemon_threads = True

    class Request(socketserver.BaseRequestHandler):
        def handle(self) -> None:
            subprocess.run(self.server.to, stdin=self.request, stdout=self.request, stderr=subprocess.DEVNULL)

    def __init__(self, way: Path, to: list[str]):
        super().__init__(str(way), self.Request)
        self.to = to


class MacExam(Exam):
    """The check container has no network. Two sockets in a folder take it to the servers here."""

    def _beside(self) -> tuple[str, ...]:
        self._folder = tempfile.TemporaryDirectory()
        ways = Path(self._folder.name) / "ways"
        ways.mkdir()
        # The container has another user. Nobody else gets past the folder around this one.
        ways.chmod(0o755)
        self._servers = [Server(ways / "5000", self.desktop), Chrome(ways / "9222", self.desktop.app.to(CHROME))]
        for way in ways.iterdir():
            way.chmod(0o777)
        for server in self._servers:
            threading.Thread(target=server.serve_forever, daemon=True).start()
        return "--network=none", "-v", f"{ways}:/ways:ro"

    def __exit__(self, *_: Any) -> None:
        try:
            super().__exit__()
        finally:
            for server in self._servers:
                server.shutdown()
                server.server_close()
            self._folder.cleanup()

    def save_files(self, archive: Path) -> None:
        # The system lets nobody read some of the folders, and the rest is still worth having.
        _, content, _ = self.desktop.ended("env", "COPYFILE_DISABLE=1", "tar", "-c", "--exclude=./.*", "--exclude=./Library", ".")
        archive.write_bytes(content)

    def _server(self) -> AbstractContextManager[None]:
        return nullcontext()

    def _ask(self, name: str, *arguments: Any) -> Any:
        try:
            return super()._ask(name, *arguments)
        except RuntimeError:
            # When the connection to the Mac has broken, this says so.
            self.desktop.observe()
            raise


def parts(body: bytes, boundary: str) -> dict[str, bytes]:
    """What a form has under each of its names."""
    found = {}
    for part in (b"\r\n" + body).split(f"\r\n--{boundary}".encode())[1:-1]:
        head, _, content = part.partition(b"\r\n\r\n")
        found[re.search(rb'name="([^"]*)"', head)[1].decode()] = content
    return found


def together(one: Any, other: Any) -> Any:
    if isinstance(one, dict) and isinstance(other, dict):
        return {key: together(one[key], other[key]) if key in one and key in other else one.get(key, other.get(key)) for key in one | other}
    return other
