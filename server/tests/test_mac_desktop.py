"""`python tests/test_mac_desktop.py` writes the list of commands with which the tests of the Mac program compare its hands to those on Ubuntu."""

import json
import os
import random
import shutil
import socket
import subprocess
import sys
import time
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).parents[1]
if __name__ == "__main__":
    sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "src")]

from closed_loop.apps import Mac
from desktops import desktop as desktops
from desktops import hands
from desktops import mac as macs
from sd_server import eventlog

PROGRAM = ROOT / "tools" / "desktops" / "mac_program"
PLANS = PROGRAM / "Tests" / "DesktopCoreTests" / "plans.json"
SIZE = (1920, 1080)
KEYS = ("enter", "tab", "escape", "space", "backspace", "delete", "home", "end", "pageup", "pagedown", "up", "down", "left", "right", *(f"f{i}" for i in range(1, 13)), *"az09`-=[]\\;',./")
CHOSEN = (
    {"type": "computer.click", "at": [0, 0]}, {"type": "computer.click", "at": [5000, -3], "button": "right"}, {"type": "computer.click", "at": [10.5, 11.5], "count": 3}, {"type": "computer.click", "at": [10, 20], "count": 0},
    {"type": "computer.click", "at": [10, 20], "button": "none"}, {"type": "computer.click", "at": [10]}, {"type": "computer.click", "x": {"relative": 5}, "y": {"absolute": 7, "relative": -9}}, {"type": "computer.click"},
    {"type": "computer.move", "at": [0, 50]}, {"type": "computer.move", "at": [1, 50]}, {"type": "computer.move", "at": [2, 50]}, {"type": "computer.move", "x": 30, "y": 40},
    {"type": "computer.release"}, {"type": "computer.scroll", "dy": 0}, {"type": "computer.scroll", "dy": 20}, {"type": "computer.scroll", "dy": -125}, {"type": "computer.scroll", "dy": 175, "dx": -100}, {"type": "computer.scroll", "dy": None},
    {"type": "computer.text", "text": "Hi, *you*!\n\t~\"\\"}, {"type": "computer.text", "text": "早上好 é 🙂"}, {"type": "computer.type", "text": "a"}, {"type": "computer.text", "text": "a\x07"}, {"type": "computer.text"}, {"type": "computer.text", "text": ""},
    {"type": "computer.press", "key": " Enter "}, {"type": "computer.press", "key": "a", "modifiers": ["ctrl", "Shift"]}, {"type": "computer.press", "key": "f13"}, {"type": "computer.press"}, {"type": "computer.press", "key": 5},
    {"type": "computer.hotkey", "keys": ["control", "ctrl", "A"]}, {"type": "computer.hotkey", "keys": ["option", "tab"]}, {"type": "computer.hotkey", "keys": ["!"]}, {"type": "computer.hotkey", "keys": [" "]}, {"type": "computer.hotkey", "keys": []},
    {"type": "computer.zoom"}, {},
)


def commands():
    """Commands with where the pointer is and which button is down. Without `cmd`, which is a key of its own only on a Mac."""
    draw = random.Random(1)
    place = lambda: (draw.randrange(SIZE[0]), draw.randrange(SIZE[1]))
    some = [
        lambda: {"type": "computer.click", "at": [*place()], "button": draw.choice(("left", "middle", "right")), "count": draw.randint(1, 3)},
        lambda: {"type": "computer.move", "x": {"absolute": draw.randrange(SIZE[0])}, "y": {"absolute": draw.uniform(-5, SIZE[1] + 5)}},
        lambda: {"type": "computer.drag", "button": draw.choice(("left", "right")), "x": {"absolute": draw.randrange(SIZE[0])}, "y": {"relative": draw.randint(-300, 300)}},
        lambda: {"type": "computer.scroll", "dx": draw.randint(-400, 400), "dy": draw.uniform(-400, 400)},
        lambda: {"type": "computer.text", "text": "".join(draw.choices([*map(chr, range(32, 127)), "\n", "\t", "数", "é"], k=8))},
        lambda: {"type": "computer.hotkey", "keys": [*draw.sample(("ctrl", "alt", "shift"), draw.randint(0, 2)), draw.choice(KEYS)]},
    ]
    for command in CHOSEN:
        yield command, (300, 200), None
    for _ in range(25):
        for make in some:
            yield make(), place(), None
    for _ in range(8):
        start = place()
        yield {"type": "computer.move", "x": {"absolute": min(start[0] + draw.randint(-90, 90), SIZE[0])}, "y": {"absolute": start[1] + draw.randint(-60, 60)}}, start, draw.choice((1, 3))
        yield {"type": "computer.release"}, place(), draw.choice((1, 3))


def planned():
    out = []
    for command, pointer, held in commands():
        try:
            does = {"inputs": hands.plan(command, pointer, held, SIZE)}
        except hands.Refused as refused:
            does = {"refused": refused.code}
        except (KeyError, TypeError, ValueError, AttributeError):
            does = {"refused": "invalid_command"}
        out.append({"command": command, "pointer": pointer, "held": held, **does})
    return "[\n" + ",\n".join(json.dumps(row, ensure_ascii=False) for row in out) + "\n]\n"


def test_the_mac_program_is_compared_with_what_the_hands_on_ubuntu_do_now():
    assert PLANS.read_text(encoding="utf-8") == planned()


AHEAD = 5000.0
# Connects its input and output with a port, as ssh -W does. The clock at the other end is ahead.
LINK = f"""
import json, socket, sys, threading
there = socket.create_connection(("127.0.0.1", int(sys.argv[1])))
def up():
    while data := sys.stdin.buffer.raw.read(65536):
        there.sendall(data)
    there.shutdown(socket.SHUT_WR)
threading.Thread(target=up, daemon=True).start()
lines = there.makefile("rb")
while line := lines.readline():
    message = json.loads(line)
    size = message.get("bytes", 0)
    data = lines.read(sum(size) if isinstance(size, list) else size)
    message |= {{key: message[key] + {AHEAD} for key in ("t", "ready") if key in message}}
    sys.stdout.buffer.write(json.dumps(message).encode() + b"\\n" + data)
    sys.stdout.buffer.flush()
"""
# What only a Mac has, and what is different there.
COMMANDS = {"cp": 'exec /usr/bin/cp "${@/#-c/-}"', "killall": "exit 1", "pkill": "exit 1", "pgrep": "echo 1", "pbcopy": "cat"}


@pytest.fixture(scope="session")
def program(tmp_path_factory):
    """The program for the Mac as it is on Linux: it shows a gray screen on which every input leaves a mark."""
    if given := os.environ.get("MAC_DESKTOP_PROGRAM"):
        return given
    if sys.platform == "darwin" or not shutil.which("swift"):
        pytest.skip("needs swift on Linux, or MAC_DESKTOP_PROGRAM")
    folder = tmp_path_factory.mktemp("build")
    subprocess.run(["swift", "build", "--package-path", PROGRAM, "--scratch-path", folder], check=True)
    return folder / "debug" / "MacDesktop"


@pytest.fixture
def running(program, tmp_path):
    """A Mac with this program, and its process."""
    (tmp_path / "bin").mkdir()
    for name, does in COMMANDS.items():
        (tmp_path / "bin" / name).write_text(f"#!/bin/bash\n{does}\n")
        (tmp_path / "bin" / name).chmod(0o755)
    (tmp_path / "home" / "Documents").mkdir(parents=True)
    with socket.create_server(("127.0.0.1", 0)) as free:
        port = free.getsockname()[1]
    process = subprocess.Popen([program, str(port)], env=os.environ | {"HOME": str(tmp_path / "home"), "PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}"})
    while subprocess.run(["bash", "-c", f"exec 3<>/dev/tcp/127.0.0.1/{port}"], stderr=subprocess.DEVNULL).returncode:
        assert process.poll() is None
        time.sleep(0.02)
    yield Mac((sys.executable, "-c", LINK, "{port}"), port), process
    process.kill()
    process.wait()


@pytest.fixture
def mac(running):
    macs.Keeping(running[0]).close()
    return running[0]


def click(x, y, button="left"):
    return {"type": "computer.click", "at": [x, y], "button": button}


def test_a_mac_is_a_desktop_like_the_others(mac, tmp_path):
    with macs.open_desktop(mac) as desktop:
        begun = time.monotonic()
        assert desktop.app.size == (320, 200) and desktop.home == str(tmp_path / "home")
        desktop.record(tmp_path / "log.jsonl", episode="1", task="1", agent="nobody")
        before = desktop.screen()
        assert desktop.act(click(100, 50, "right")).status == "succeeded"
        after = desktop.screen()
        assert [*zip(*np.nonzero((before.pixels != after.pixels).any(2)))] == [(50, 100)] and [*after.pixels[50, 100]] == [240, 0, 0]
        assert desktop.act({"type": "computer.text", "text": "Hi 数"}).status == "succeeded"
        assert desktop.act({"type": "computer.zoom"}).code == "unsupported"
        long = desktop.send({"type": "computer.text", "text": "a" * 500})
        waiting = desktop.send(click(1, 1))
        time.sleep(0.2)
        assert desktop.cancel() == [long, waiting] and [action.wait().status for action in (long, waiting)] == ["interrupted", "skipped"]
        assert (desktop.screen().pixels == after.pixels).all()
        time.sleep(0.2)
        assert desktop.observe().state["windows"][0].startswith("56 56+4 34 49 数 0 0 0")
        desktop.end("finished")
    log = eventlog.load(tmp_path / "log.jsonl")
    assert eventlog.check(log) == []
    assert begun - 1 < before.t < after.t < time.monotonic()
    assert [row["status"] for row in log.all("action.finished")] == ["succeeded", "succeeded", "failed", "interrupted", "skipped"] and len(log.all("action.visible")) == 1
    assert len(log.all("screen")) == 3 and all(-0.05 < row["behind"] < 5 for row in log.all("screen"))


def test_command_is_pressed_for_control_only_if_somebody_wants_that(mac):
    for wanted, code in ((False, 59), (True, 55)):
        with macs.open_desktop(replace(mac, command_for_control=wanted)) as desktop:
            desktop.act({"type": "computer.hotkey", "keys": ["ctrl", "a"]})
            time.sleep(0.2)
            assert desktop.observe().state["windows"][0].endswith(f" {code}+0  - Pretend")


def test_commands_run_in_the_home_folder(mac, tmp_path):
    with macs.open_desktop(mac) as desktop:
        data = bytes(range(256)) * 5000
        assert desktop.run("cat", data=data) == data and desktop.run("pwd").decode().strip() == desktop.home
        with pytest.raises(RuntimeError, match="sh failed: no") as failed:
            desktop.run("sh", "-c", "echo no >&2; exit 3")
        assert not isinstance(failed.value, desktops.CutOff)
        with pytest.raises(RuntimeError, match="nothing-like-this failed"):
            desktop.run("nothing-like-this")


def test_a_command_that_does_not_end_cuts_the_run_off(mac, monkeypatch):
    with macs.open_desktop(mac) as desktop:
        monkeypatch.setattr(macs, "PODMAN_SECONDS", 0.2)
        with pytest.raises(desktops.CutOff, match="sleep has not ended"):
            desktop.run("sleep", "60")


def test_a_broken_connection_cuts_the_run_off_but_not_one_that_is_ended_here(running, mac):
    with macs.open_desktop(mac) as desktop:
        desktop.kill()
        with pytest.raises(RuntimeError, match="the desktop has stopped") as ended:
            desktop.run("sleep", "60")
        assert not isinstance(ended.value, desktops.CutOff)
    desktop = macs.open_desktop(mac)
    running[1].kill()
    with pytest.raises(desktops.CutOff):
        desktop.run("sleep", "60")
    desktop.close()
    with pytest.raises(desktops.CutOff):
        macs.open_desktop(mac)


def test_every_task_finds_the_files_and_settings_that_were_kept(running, tmp_path):
    home, office, browser = tmp_path / "home", "Library/Application Support/LibreOffice/4/user/registrymodifications.xcu", "Library/Application Support/Chromium"
    before = {"Documents/one.txt": "1", "Documents/deep/two.txt": "2", "note": "3", ".profile": "4", office: "5", "Library/Preferences/a.plist": "6", "Library/Preferences/ByHost/b.plist": "7", ".config/google-chrome/Preferences": "8"}
    for name, text in before.items():
        (home / name).parent.mkdir(parents=True, exist_ok=True)
        (home / name).write_text(text)
    (home / "Pictures").mkdir()
    (home / "link").symlink_to("note")
    (home / browser).symlink_to("../../.config/google-chrome")
    macs.Keeping(running[0]).close()
    there = lambda: {str(p.relative_to(home)): os.readlink(p) if p.is_symlink() else p.read_text() if p.is_file() else "" for p in home.rglob("*") if p.name != "seen" and "MacDesktop" not in p.parts}
    kept, folder = there(), (home / "Documents").stat().st_ino
    (home / browser / "Preferences").write_text("new")
    for name in ("Documents/deep/two.txt", "note", office, browser):
        (home / name).unlink()
    (home / browser).mkdir()
    for name in ("Documents/new/three.txt", "Pictures/a.png", "Videos/film", ".cache/x", "Library/Preferences/c.plist", "Library/Thunderbird/profile", "link"):
        (home / name).parent.mkdir(parents=True, exist_ok=True)
        (home / name).write_text("new")
    (home / "Library/Preferences/a.plist").write_text("other")
    (home / ".ssh").mkdir()
    assert there() != kept
    macs.open_desktop(running[0]).close()
    assert (home / ".ssh").is_dir()
    (home / ".ssh").rmdir()
    assert there() == kept and (home / "Documents").stat().st_ino == folder


def test_a_task_does_not_start_when_the_screen_is_not_as_it_was(running, mac, monkeypatch):
    monkeypatch.setattr(macs, "FEW_PIXELS", 0)
    monkeypatch.setattr(macs, "SAME_SECONDS", 0.5)
    with macs.open_desktop(mac) as desktop:
        desktop.act(click(100, 39))
    with macs.open_desktop(mac) as desktop:
        desktop.act(click(100, 40))
    with pytest.raises(desktops.CutOff, match="doesn't look as it did"):
        macs.open_desktop(mac)


def test_a_mac_that_keeps_nothing_or_cannot_be_restored_cuts_the_run_off(running, mac, tmp_path):
    macs.open_desktop(replace(mac, restore=("touch", str(tmp_path / "restored")))).close()
    assert (tmp_path / "restored").exists()
    with pytest.raises(desktops.CutOff, match="could not be restored"):
        macs.open_desktop(replace(mac, restore=("false",)))
    shutil.rmtree(tmp_path / "home/Library/MacDesktop")
    with pytest.raises(desktops.CutOff, match="nothing has been kept"):
        macs.open_desktop(mac)


def test_a_mac_never_shows_the_pointer():
    with pytest.raises(ValueError, match="never show the pointer"):
        macs.open_desktop(Mac(("false",)), pointer=True)


def test_a_file_says_how_to_reach_a_mac(tmp_path):
    (tmp_path / "mac.json").write_text(json.dumps({"link": ["ssh", "-W", "127.0.0.1:{port}", "mac"], "restore": ["restore"], "command_for_control": True}))
    mac = macs.described(tmp_path / "mac.json")
    assert mac == Mac(("ssh", "-W", "127.0.0.1:{port}", "mac"), restore=("restore",), command_for_control=True) and mac.to(9222) == ["ssh", "-W", "127.0.0.1:9222", "mac"]


if __name__ == "__main__":
    PLANS.write_text(planned(), encoding="utf-8")
