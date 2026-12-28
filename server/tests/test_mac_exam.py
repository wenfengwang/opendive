import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest
import requests
from closed_loop.apps import Mac, Ubuntu
from desktops.mac import MacDesktop, Window
from osworld import __main__ as commands
from osworld import examiner
from osworld import mac as macs
from osworld.tasks import Task
from realtime_cost import office

BOUNDARY_INSIDE = b"\r\n--\r\nPK\x00\r\n"
# Starts nothing, and writes down what it was asked to start.
NOTES = '#!/bin/sh\nfor word; do printf "%s\\n" "$word"; done >"$HOME/${0##*/}.started"\n'


class Pretend:
    """A Mac that has only files and programs. What it should do on its screen is written down."""

    shortcut = MacDesktop.shortcut

    def __init__(self, folder):
        self.home, self.path = str(folder / "home"), f"{folder / 'bin'}:{os.environ['PATH']}"
        self.open, self.said, self.did, self.status = [], {}, [], "succeeded"

    def ended(self, *command, data=b""):
        done = subprocess.run(command, input=data, capture_output=True, cwd=self.home, env=os.environ | {"HOME": self.home, "PATH": self.path})
        return done.returncode, done.stdout, done.stderr

    def run(self, *command, data=b""):
        status, out, err = self.ended(*command, data=data)
        assert status == 0, err
        return out

    def windows(self):
        return self.open

    def ask(self, *words):
        self.did.append(words)
        return self.said.get(words[0], "")

    def act(self, command):
        self.did.append(command)
        return SimpleNamespace(status=self.status)


@contextmanager
def way(make):
    """The port at which OSWorld's code finds a server that listens on a socket called like it. That is short, because the name of a socket has at most 107 bytes."""
    with tempfile.TemporaryDirectory() as folder:
        with socket.create_server(("127.0.0.1", 0)) as free:
            port = free.getsockname()[1]
        servers = [make(Path(folder) / str(port)), examiner.Way(Path(folder) / str(port))]
        for server in servers:
            threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
        try:
            yield port
        finally:
            for server in servers:
                server.shutdown()
                server.server_close()


@pytest.fixture
def mac(tmp_path, monkeypatch):
    (tmp_path / "home").mkdir()
    programs = [tmp_path / "bin" / "open", *(tmp_path / "Applications" / name for name in ("Chromium.app/Contents/MacOS/Chromium", "Thunderbird.app/Contents/MacOS/thunderbird"))]
    for program in programs:
        program.parent.mkdir(parents=True, exist_ok=True)
        program.write_text(NOTES)
        program.chmod(0o755)
    names = tmp_path / "names.sh"
    names.write_text(macs.NAMES.read_text().replace("/Applications", str(tmp_path / "Applications")))
    monkeypatch.setattr(macs, "NAMES", names)
    return Pretend(tmp_path)


@pytest.fixture
def ask(mac):
    """Asks as OSWorld's controllers do."""
    with way(lambda socket: macs.Server(socket, mac)) as port:
        def ask(route, status=200, **options):
            answer = requests.post(f"http://127.0.0.1:{port}/{route}", timeout=10, **options)
            assert answer.status_code == status, answer.text
            return answer

        yield ask


def execute(ask, command, shell=False):
    return ask("execute", json={"command": command, "shell": shell}).json()


def python(ask, code):
    return execute(ask, ["python", "-c", code])


def started(mac, program):
    file = Path(mac.home, f"{program}.started")
    while not file.exists():
        time.sleep(0.01)
    return file.read_text().splitlines()


def test_files_go_to_the_home_folder_of_the_mac_and_come_back(ask, mac):
    data = bytes(range(256)) * 1000 + BOUNDARY_INSIDE
    ask("setup/upload", data={"file_path": "/home/user/Desktop/a b/数.bin"}, files={"file_data": data})
    assert Path(mac.home, "Desktop/a b/数.bin").read_bytes() == data
    assert ask("file", data={"file_path": "/home/user/Desktop/a b/数.bin"}).content == data
    assert "No such file" in ask("file", 404, data={"file_path": "/home/user/none"}).json()["error"]
    Path(mac.home, "Desktop/.DS_Store").touch()
    Path(mac.home, "Desktop/b").touch()
    tree = ask("list_directory", json={"path": "/home/user/Desktop"}).json()["directory_tree"]
    assert tree["name"] == "Desktop" and sorted(tree["children"], key=lambda child: child["name"]) == [
        {"type": "directory", "name": "a b", "children": [{"type": "file", "name": "数.bin"}]}, {"type": "file", "name": "b"}]


@pytest.mark.parametrize("command, shell, printed", [
    ("echo /home/user/a; pwd", True, "{home}/a\n{home}\n"),
    (["sh", "-c", "echo hidden >&2; exit 3"], False, ""),
    (["python", "-c", "import os, platform; print(platform.system(), platform.machine(), os.path.expanduser('~'))"], False, "Linux aarch64 {home}\n"),
    ("echo 'a  b' /home/user/note", False, "a  b {home}/note\n"),
    ("echo a | sudo tee /home/user/note", True, "a\n"),
    (["echo", "--recursive-unlink", "-f", "/home/user/a.tar.gz"], False, "-f {home}/a.tar.gz\n"),
], ids=["shell", "failure", "python", "words", "administrator", "tar"])
def test_what_osworld_runs_on_ubuntu_does_the_same_on_a_mac(command, shell, printed, ask, mac):
    done = execute(ask, command, shell)
    assert done["output"] == printed.format(home=mac.home)
    assert (done["returncode"], done["error"]) == ((3, "hidden\n") if "exit 3" in command[-1] else (0, ""))


def test_a_command_is_repeated_until_it_has_done_what_it_is_for(ask, mac):
    wanted = {"command": "echo x >>/home/user/note", "shell": True, "verification": {"command_success": "echo >>/home/user/tries; test $(wc -l </home/user/tries) -gt 2"}, "max_wait_time": 5, "check_interval": 0.01}
    assert ask("setup/execute_with_verification", json=wanted).json()["returncode"] == 0
    assert Path(mac.home, "note").read_text() == "x\n"
    assert "has not done what it is for" in ask("setup/execute_with_verification", 500, json=wanted | {"verification": {"command_success": "false"}, "max_wait_time": 0.1}).json()["message"]


def test_the_programs_of_ubuntu_start_those_of_the_mac(ask, mac):
    ask("setup/launch", json={"command": ["google-chrome", "--remote-debugging-port=1337"]})
    assert started(mac, "Chromium") == ["--no-first-run", "--no-default-browser-check", "--test-type", "--remote-debugging-port=1337"]
    ask("setup/launch", json={"command": "nautilus '/home/user/a b'", "shell": False})
    assert started(mac, "open") == [f"{mac.home}/a b"]
    ask("setup/launch", json={"command": ["socat", "tcp-listen:9222,fork", "tcp:localhost:1337"]})
    ask("setup/launch", json={"command": ["pkill", "chrome"]})
    ask("setup/close_window", data={"window_name": "Mail.thunderbird", "strict": True, "by_class": True})
    assert mac.did == [("end", "Chromium"), ("end", "Thunderbird")]


def test_a_mail_profile_from_ubuntu_belongs_to_the_program_on_the_mac(ask, mac):
    profile = Path(mac.home, ".thunderbird")
    profile.mkdir()
    for name in ("profiles.ini", "installs.ini"):
        (profile / name).write_text("[InstallFDC34C9F024745EB]\nDefault=a\n")
    sed = Path(mac.path.partition(":")[0], "sed")
    # On a Mac, -i wants to know how to call the file from before.
    sed.write_text('#!/bin/sh\n[ "$1" = -i ] && [ -z "$2" ] && shift 2 && exec /usr/bin/sed -i "$@"\n')
    sed.chmod(0o755)
    ask("setup/launch", json={"command": ["/usr/bin/thunderbird", "-mail"]})
    assert started(mac, "thunderbird") == ["-mail"]
    assert {(profile / name).read_text() for name in ("profiles.ini", "installs.ini")} == {"[Install712DAF5A23ABECDC]\nDefault=a\n"}


WINDOWS = [Window(7, 70, True, "LibreOffice", "a.xlsx"), Window(8, 80, False, "VSCodium", "main.py — project"), Window(300, 90, True, "Chromium", "Settings - a.xlsx"), Window(10, 70, True, "LibreOffice", "ab.xlsx")]


def test_windows_are_listed_as_wmctrl_does(ask, mac):
    mac.open = WINDOWS
    lines = execute(ask, ["wmctrl", "-lp"])["output"].splitlines()
    assert [(line.split()[0], line.split()[2], line.split(None, 4)[4]) for line in lines] == [("0x00000007", "70", "a.xlsx"), ("0x0000012c", "90", "Settings - a.xlsx"), ("0x0000000a", "70", "ab.xlsx")]


@pytest.mark.parametrize("name, strict, brought", [
    ("a.xlsx - LibreOffice Calc", True, ("70", "a.xlsx")), ("b.xlsx - LibreOffice Calc", True, None), ("B.xlsx - LibreOffice Calc", False, ("70", "ab.xlsx")),
    ("VSCodium", False, ("80", "main.py — project")), ("main.py - VSCodium", False, ("80", "main.py — project")), ("Settings - a.xlsx", True, ("90", "Settings - a.xlsx")), ("Chromium", False, ("90", "Settings - a.xlsx")),
])
def test_a_window_is_found_by_its_name_on_ubuntu(name, strict, brought, ask, mac):
    mac.open = WINDOWS
    ask("setup/activate_window", json={"window_name": name, "strict": strict})
    assert mac.did == ([("front", *brought)] if brought else [])


def test_a_file_is_open_when_its_window_is_there(ask, mac):
    threading.Timer(0.5, lambda: mac.open.append(WINDOWS[0])).start()
    ask("setup/open_file", data={"path": "/home/user/a.xlsx"})
    assert started(mac, "open") == [f"{mac.home}/a.xlsx"] and mac.did == [("front", "70", "a.xlsx")]


def test_a_script_for_the_mouse_and_the_keyboard_uses_those_of_the_desktop(ask, mac):
    done = python(ask, "import pyautogui; import time; pyautogui.click(960, 540); time.sleep(0.01); pyautogui.hotkey('ctrl', 's'); pyautogui.hotkey(['shift', 'ctrl', 'e']); pyautogui.press('enter', presses=2, interval=0.01); "
                       "pyautogui.press(['down', 'tab']); pyautogui.write('a b'); pyautogui.scroll(-10)")
    assert (done["output"], done["returncode"]) == ("", 0)
    kind, press = "computer.{}".format, lambda key: {"type": "computer.press", "key": key}
    assert mac.did == [
        {"type": kind("click"), "at": [960, 540]}, {"type": kind("hotkey"), "keys": ["cmd", "s"]}, {"type": kind("hotkey"), "keys": ["shift", "cmd", "e"]}, press("enter"), press("enter"), press("down"), press("tab"),
        {"type": kind("type"), "text": "a b"}, {"type": kind("scroll"), "dy": 500}]
    mac.status = "failed"
    assert "press {'key': 'a'} has failed" in ask("execute", 500, json={"command": ["python", "-c", "import pyautogui; pyautogui.press('a')"], "shell": False}).json()["message"]


def test_nothing_is_typed_before_the_new_terminal_is_there(ask, mac):
    mac.open = [Window(2, 20, True, "Terminal", "sh")]
    threading.Timer(0.5, lambda: mac.open.insert(0, Window(3, 20, True, "Terminal", "sh"))).start()
    act, seen = mac.act, []
    mac.act = lambda command: seen.append(mac.open[0].id) or act(command)
    python(ask, "import pyautogui; import time; pyautogui.hotkey('ctrl', 'alt', 't'); pyautogui.write('ls')")
    assert started(mac, "open") == ["-a", "Terminal", mac.home]
    assert seen == [3] and mac.did == [{"type": "computer.type", "text": "ls"}]


def test_files_are_listed_as_on_ubuntu(ask, mac):
    listed = "-rw-r--r--@ 1 somebody  staff  0 Dec 28 00:00 a@b\ndrwxr-xr-x+ 2 somebody  staff  64 Dec 28 00:00 c\n-rw-r--r--  1 somebody  staff  0 Dec 28 00:00 d\n"
    Path(mac.home, "listed").write_text(listed)
    names = Path(mac.home, macs.NAMED, "names.sh")
    names.write_text(names.read_text().replace("/bin/ls", "/bin/cat"))
    assert execute(ask, "ls listed", True)["output"] == listed.replace("--@", "--").replace("x+", "x")


def test_the_rest_of_a_script_runs_there(ask, mac):
    assert python(ask, "import pyautogui\nimport os\nprint(os.getcwd())")["output"] == f"{mac.home}\n"
    assert python(ask, "import time; print('/home/user/a')")["output"] == f"{mac.home}/a\n" and mac.did == []


def test_the_settings_of_chromium_come_from_both_its_files(ask, mac):
    folder = Path(mac.home, ".config/google-chrome/Default")
    folder.mkdir(parents=True)
    (folder / "Preferences").write_text(json.dumps({"session": {"restore_on_startup": 5, "a": 1}, "b": [1]}))
    path = {"file_path": "/home/user/snap/chromium/common/chromium/Default/Preferences"}
    assert ask("file", data=path).json() == {"session": {"restore_on_startup": 5, "a": 1}, "b": [1]}
    (folder / "Secure Preferences").write_text(json.dumps({"session": {"restore_on_startup": 1}, "homepage": "x"}))
    assert ask("file", data=path).json() == {"session": {"restore_on_startup": 1, "a": 1}, "b": [1], "homepage": "x"}


def test_what_a_window_says_is_read_from_the_front_terminal_and_from_the_browser(ask, mac):
    assert ask("terminal").json()["output"] is None
    mac.open = [Window(1, 10, False, "Chromium", ""), Window(2, 20, True, "Terminal", "sh"), Window(3, 30, True, "Chromium", "a")]
    mac.said = {"text": "a <b>\n\n"}
    assert ask("terminal").json()["output"] == "a <b>" and mac.did == [("text", "20", "AXTextArea")]
    assert ask("accessibility").json()["AT"] == '<desktop-frame><application name="Chromium"><entry name="Address and search bar">a &lt;b&gt;\n\n</entry></application></desktop-frame>'
    assert mac.did[1:] == [("text", "10", "AXTextField", "Address and search bar")]
    answers = iter(("", "", "a"))
    mac.ask = lambda *words: next(answers)
    assert ">a</entry>" in ask("accessibility").json()["AT"]


def test_whatever_osworld_wants_beyond_that_is_an_error(ask):
    assert "NotImplementedError: /screenshot" in ask("screenshot", 500).json()["message"]


def test_osworld_reaches_the_browser_itself():
    echo = "import sys\nwhile data := sys.stdin.buffer.raw.read(65536): sys.stdout.buffer.write(data[::-1]); sys.stdout.flush()"
    with way(lambda socket: macs.Chrome(socket, [sys.executable, "-c", echo])) as port:
        for _ in range(2):
            with socket.create_connection(("127.0.0.1", port), 10) as connection:
                connection.sendall(b"abc")
                assert connection.recv(3) == b"cba"
                connection.shutdown(socket.SHUT_WR)
                assert connection.recv(1) == b""


def test_tasks_are_proved_on_a_mac_one_after_the_other(tmp_path, monkeypatch):
    mac, seen = tmp_path / "mac.json", {}
    mac.write_text(json.dumps({"link": ["ssh", "mac"]}))
    monkeypatch.setattr(commands, "every", lambda copies: {"os-1": Task("os-1", "en", "Do it.", {}, copies, Ubuntu())})
    monkeypatch.setattr(commands, "in_parallel", lambda does, tasks, at_once, out: seen.update(tasks=tasks, at_once=at_once) or [])
    asked = commands.parser.parse_args(["prove", "os-1", "--code", "a", "--files", "b", "--out", str(tmp_path / "out"), "--at-once", "4", "--mac", str(mac), "--answers", str(tmp_path)])
    asked.do(asked)
    assert [(task.app, task.copies.answers) for task in seen["tasks"]] == [(Mac(("ssh", "mac")), tmp_path)] and seen["at_once"] == 1


def test_a_task_about_what_libreoffice_shows_is_not_for_a_mac(tmp_path):
    row = {"id": "grid", "goal": {"ways": [{}], "switch": {".uno:GridVisible": True}}, "start": {}}
    with pytest.raises(ValueError, match="only Ubuntu"):
        office.Task(row, tmp_path, Mac(("ssh", "mac")))
    assert office.Task(row, tmp_path).app == Ubuntu(for_training=True)
