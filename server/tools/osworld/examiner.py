"""The program in the check container. It runs OSWorld's own code to set one task up and to check it, as `exam.py` tells it line by line."""

import json
import logging
import re
import signal
import socket
import socketserver
import sys
import threading
import time
import traceback
from contextlib import suppress
from pathlib import Path
from types import ModuleType
from typing import Any
from urllib.parse import unquote

import requests

CODE, CACHE, WAYS, ANSWERS = Path("/osworld"), "/tmp/cache", Path("/ways"), Path("/answers")
HUB = "https://huggingface.co/datasets/xlangai/ubuntu_osworld_file_cache/resolve"
INSIDE_CODE = f"{CODE.as_uri()}/"
COPIES = {f"{HUB}/main/": Path("/files"), f"{HUB}/e28460ae734cb1b33901d232cef8747c20ccd677/": Path("/files"), INSIDE_CODE: CODE, f"{ANSWERS.as_uri()}/": ANSWERS}
WINDOWS = {"Google Chrome": "Chromium", "Visual Studio Code": "VSCodium"}
WITHOUT_WINDOW = ("pkill", "socat")
SERVER_SECONDS = WINDOW_SECONDS = 30.0
LIMIT_SECONDS = 300


class TooLong(BaseException):
    """Not an `Exception`, because OSWorld catches those and tries again."""


def get(url: str, *args: Any, online=requests.get, **options: Any) -> requests.Response:
    """Answers from the copies where OSWorld would download a file."""
    for start, folder in COPIES.items():
        if url.startswith(start):
            file = folder / unquote(url.removeprefix(start).split("?")[0])
            response = requests.Response()
            response.url, response.status_code = url, 200 if file.is_file() else 404
            if file.is_file():
                response.raw = file.open("rb")
            return response
    return online(url, *args, **options)


def correct_files(evaluator: dict[str, Any]) -> dict[str, str]:
    """Where OSWorld has the correct version of each file that the user should have made or changed."""

    def listed(value: Any) -> list[Any]:
        return value if isinstance(value, list) else [value]

    found, starts = {}, {"cloud_file": "", "local_file": INSIDE_CODE}
    for result, correct in zip(listed(evaluator.get("result")), listed(evaluator.get("expected"))):
        if result and correct and result["type"] == "vm_file" and correct["type"] in starts:
            found |= {path: starts[correct["type"]] + other for path, other in zip(listed(result["path"]), listed(correct["path"]))}
    return found


def made_by_hand(answers: Path = ANSWERS) -> dict[str, str]:
    """The same for a task that has a folder with correct files of our own."""
    return {f"/home/user/{file.relative_to(answers)}": file.as_uri() for file in sorted(answers.rglob("*")) if file.is_file()}


def answered(config: list[dict[str, Any]], correct: dict[str, str]) -> list[dict[str, Any]]:
    """The same setup, but with the correct files in place of the ones to change, and those that should be made there as well."""
    steps, left = [], dict(correct)
    for step in config:
        if step["type"] == "download":
            files = [{**file, "url": left.pop(file["path"], file["url"])} for file in step["parameters"]["files"]]
            step = {**step, "parameters": {"files": files}}
        steps.append(step)
    return steps + [{"type": "download", "parameters": {"files": [{"url": url, "path": path} for path, url in left.items()]}}]


def without_administrator(steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Nobody can become the administrator of the desktop. What OSWorld would install is already there, and the user can do the rest."""
    text = re.sub(r"""echo {CLIENT_PASSWORD} \| sudo -S apt(-get)? [^&"]*[^&" ]""", "true", json.dumps(steps))
    return json.loads(text.replace("echo {CLIENT_PASSWORD} | sudo -S ", ""))


def focused(steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Presses ctrl+F6 before each ctrl+S. LibreOffice does not save while a list in its sidebar has the keyboard, and ctrl+F6 gives it back to the document."""
    save = r"""pyautogui\.hotkey\((\\?["'])ctrl\1, \1s\1\)"""
    return json.loads(re.sub(save, r"pyautogui.hotkey('ctrl', 'f6'); \g<0>", json.dumps(steps)))


class Examiner:
    def __init__(self, spec: dict[str, Any], screen: list[int]):
        from desktop_env.controllers.python import PythonController
        from desktop_env.controllers.setup import SetupController
        from desktop_env.desktop_env import DesktopEnv

        class Setup(SetupController):
            def _activate_window_setup(self, window_name: str, **options: Any) -> None:
                for theirs, ours in WINDOWS.items():
                    window_name = window_name.replace(theirs, ours)
                super()._activate_window_setup(window_name, **options)

            def _launch_setup(self, command: str | list[str], **options: Any) -> None:
                before = self._windows()
                super()._launch_setup(command, **options)
                end = time.monotonic() + WINDOW_SECONDS
                # OSWorld's next steps and the user count on the window.
                while not any(name in command for name in WITHOUT_WINDOW) and self._windows() <= before:
                    if time.monotonic() > end:
                        raise RuntimeError(f"no window after {WINDOW_SECONDS:.0f} s: {command}")
                    time.sleep(0.1)

            def _windows(self) -> set[tuple[str, str]]:
                """The number of each window and of its process, because a program that starts again can get the window number it had before."""
                listed = requests.post(f"{self.http_server}/execute", json={"command": ["wmctrl", "-lp"]}).json()["output"]
                return {(line.split()[0], line.split()[2]) for line in listed.splitlines()}

        class Environment(DesktopEnv):
            # On ARM, OSWorld expects Chromium in place of Chrome.
            vm_machine = "aarch64"

            def __init__(self) -> None:
                self.vm_ip, self.server_port, self.chromium_port, self.vlc_port = "127.0.0.1", 5000, 9222, 8080
                self.enable_proxy = self.current_use_proxy = False
                self.cache_dir_base, self.action_history = CACHE, []
                self.controller = PythonController(self.vm_ip, self.server_port)
                self.setup_controller = Setup(self.vm_ip, self.server_port, self.chromium_port, self.vlc_port, CACHE, "password", *screen)

        config = without_administrator(spec.get("config", []))
        evaluator = {**spec["evaluator"], "postconfig": focused(spec["evaluator"].get("postconfig", []))}
        self.environment = Environment()
        self.environment._set_task_info({**spec, "config": config, "evaluator": evaluator})
        self.environment.setup_controller.reset_cache_dir(self.environment.cache_dir)

    def set_up(self, with_answer: bool) -> bool:
        config, correct = self.environment.config, made_by_hand() or correct_files(self.environment.evaluator)
        if with_answer and not correct:
            return False
        if not self.environment.setup_controller.setup(answered(config, correct) if with_answer else config):
            raise RuntimeError("the setup failed")
        return True

    def score(self, impossible: bool) -> float:
        self.environment.action_history = ["FAIL" if impossible else "DONE"]
        # OSWorld's comparison of two recordings gives 0.9999999999922895 for the right one.
        return round(float(self.environment.evaluate()), 6)


class Way(socketserver.ThreadingMixIn, socketserver.TCPServer):
    """Whoever connects to the port here talks to the socket in `WAYS` that is called like it. For a desktop that is not beside this container."""

    daemon_threads = True

    class Request(socketserver.BaseRequestHandler):
        def handle(self) -> None:
            with socket.socket(socket.AF_UNIX) as there:
                there.connect(str(self.server.to))
                back = threading.Thread(target=pass_on, args=(there, self.request))
                back.start()
                pass_on(self.request, there)
                back.join()

    def __init__(self, to: Path):
        super().__init__(("127.0.0.1", int(to.name)), self.Request)
        self.to = to


def pass_on(source: socket.socket, target: socket.socket) -> None:
    with suppress(OSError):
        while data := source.recv(1 << 16):
            target.sendall(data)
        target.shutdown(socket.SHUT_WR)


def wait_for_server(port: int) -> None:
    end = time.monotonic() + SERVER_SECONDS
    while True:
        try:
            return socket.create_connection(("127.0.0.1", port), 1).close()
        except OSError:
            if time.monotonic() > end:
                raise
            time.sleep(0.05)


def too_long(*_: Any) -> None:
    raise TooLong(f"no end after {LIMIT_SECONDS} s")


def main() -> None:
    lines, answers = sys.stdin, sys.stdout
    sys.stdout = sys.stderr
    logging.basicConfig(level=logging.INFO)
    # OSWorld loads it with every check, but its weights come as pickles, which we do not open. One task needs it.
    sys.modules["easyocr"] = ModuleType("easyocr")
    sys.path.insert(0, str(CODE))
    requests.get = get
    signal.signal(signal.SIGALRM, too_long)
    for way in WAYS.glob("*"):
        threading.Thread(target=Way(way).serve_forever, daemon=True).start()
    examiner = Examiner(*json.loads(lines.readline()))
    for line in lines:
        name, arguments = json.loads(line)
        signal.alarm(LIMIT_SECONDS)
        try:
            wait_for_server(examiner.environment.server_port)
            answer = {"value": getattr(examiner, name)(*arguments)}
        except (Exception, TooLong):
            answer = {"error": traceback.format_exc()}
        signal.alarm(0)
        print(json.dumps(answer), file=answers, flush=True)
