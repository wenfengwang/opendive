"""try_mac.py PART: what a real Mac does with our program for it. Everything that it opens is made up here.

It allows nothing and changes no protection of the system. What is not open to it is written down as such.
"""

import json
import os
import re
import shutil
import socket
import statistics
import subprocess
import sys
import tempfile
import time
import traceback
import urllib.request
import zipfile
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "server"
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "src")]

import numpy as np
from closed_loop.apps import Mac
from desktops.mac import Keeping, MacDesktop, open_desktop
from osworld.mac import Server
from PIL import Image
from sd_server import eventlog
from ubuntu_tasks.desk import PIPE, STEPS, calm, inside

HERE, HOME, OUT = Path(__file__).resolve().parent, Path.home(), Path("/tmp/trial-out")
APP = HOME / "Library/MacDesktop/MacDesktop.app/Contents/MacOS/MacDesktop"
OURS = HOME / "trial-files"
FIRST_ROW = """
import uno
here = uno.getComponentContext()
there = here.ServiceManager.createInstanceWithContext("com.sun.star.bridge.UnoUrlResolver", here).resolve("uno:pipe,name=%s;urp;StarOffice.ComponentContext")
view = there.ServiceManager.createInstanceWithContext("com.sun.star.frame.Desktop", there).getCurrentComponent().CurrentController
print(view.getFirstVisibleRow(), view.getFirstVisibleColumn(), view.getSelection().getImplementationName())
""" % PIPE
# Connects its input and output with a port, as ssh -W does.
LINK = """
import socket, sys, threading
there = socket.create_connection(("127.0.0.1", int(sys.argv[1])))
def up():
    while data := sys.stdin.buffer.raw.read(65536):
        there.sendall(data)
    there.shutdown(socket.SHUT_WR)
threading.Thread(target=up, daemon=True).start()
while data := there.recv(65536):
    sys.stdout.buffer.write(data)
    sys.stdout.buffer.flush()
"""
bad = []


def say(*words):
    print(*words, flush=True)


@contextmanager
def check(name):
    begun = time.monotonic()
    try:
        yield
    except Exception as problem:
        bad.append(name)
        say(f"NO   {name}, after {time.monotonic() - begun:.1f} s: {type(problem).__name__}: {str(problem)[:600]}")
        if not isinstance(problem, (AssertionError, TimeoutError)):
            traceback.print_exc(limit=-3, file=sys.stdout)
    else:
        say(f"yes  {name}, {time.monotonic() - begun:.1f} s")


def answers(port):
    try:
        socket.create_connection(("127.0.0.1", port)).close()
    except OSError:
        return False
    return True


@contextmanager
def program(home=HOME):
    """The program as it runs in the exam, started by this command line."""
    with socket.create_server(("127.0.0.1", 0)) as free:
        port = free.getsockname()[1]
    complaints = Path("/tmp/mac-desktop.log")
    with complaints.open("ab") as log:
        process = subprocess.Popen([APP, str(port)], env=os.environ | {"HOME": str(home)}, stderr=log)
    end = time.monotonic() + 30
    while not answers(port):
        if process.poll() is not None or time.monotonic() > end:
            process.kill()
            raise SystemExit(f"the program doesn't start: {complaints.read_text()[-500:]}")
        time.sleep(0.05)
    try:
        yield Mac((sys.executable, "-c", LINK, "{port}"), port)
    finally:
        process.kill()
        process.wait()


class Plain(MacDesktop):
    """Without putting anything back before."""

    def _begin(self):
        pass


@contextmanager
def desk():
    with program() as mac, Plain(mac) as desktop:
        yield desktop


def picture(desktop, name):
    OUT.mkdir(exist_ok=True)
    Image.fromarray(desktop.screen().pixels).save(OUT / f"{name}.png")


def until(what, found, seconds=60.0):
    end = time.monotonic() + seconds
    while not (value := found()):
        if time.monotonic() > end:
            raise TimeoutError(what)
        time.sleep(0.1)
    return value


def window(desktop, wanted, seconds=60.0):
    """The first window that is shown whose title or program is like this."""
    try:
        return until("", lambda: next((w for w in desktop.windows() if w.shown and (wanted in w.title or wanted == w.program)), None), seconds)
    except TimeoutError:
        raise TimeoutError(f"no window of {wanted}, but {[(w.program, w.title) for w in desktop.windows() if w.shown]}") from None


def middle(before, after):
    """The middle of what is new on the screen below the menus."""
    rows, columns = np.nonzero((before[40:] != after[40:]).any(2))
    assert rows.size > 5000, f"only {rows.size} points of the picture are new"
    return int(np.median(columns)), int(np.median(rows)) + 40


def keys(desktop, *some):
    for one in some:
        assert desktop.act({"type": "computer.hotkey", "keys": one.split("+")}).status == "succeeded", one
        time.sleep(0.05)


def text(desktop, words):
    assert desktop.act({"type": "computer.text", "text": words}).status == "succeeded"


def click(desktop, at, count=1, button="left"):
    assert desktop.act({"type": "computer.click", "at": [*at], "count": count, "button": button}).status == "succeeded"
    time.sleep(0.3)


def copied(desktop):
    subprocess.run(["pbcopy"], input=b"")
    keys(desktop, "cmd+c")
    time.sleep(0.3)
    return subprocess.run(["pbpaste"], capture_output=True, env=os.environ | {"LANG": "en_US.UTF-8"}).stdout.decode()


def edited(desktop, name, content):
    """Opens a file in TextEdit."""
    OURS.mkdir(exist_ok=True)
    (OURS / name).write_text(content)
    subprocess.run(["open", "-a", "TextEdit", OURS / name], check=True)
    window(desktop, name)
    desktop.settle()
    return OURS / name


def end_all(desktop):
    desktop.run("sh", "-c", '"$MAC_DESKTOP" quit')


def pictures():
    with desk() as desktop:
        say(f"the screen is {desktop.app.size}, and the clocks agree to within {desktop.err:.4f} s")
        picture(desktop, "empty")
        pixels = desktop.screen().pixels
        with check("there is something on the picture"):
            assert pixels.std() > 5, pixels.std()
        times = []
        for _ in range(100):
            begun = time.monotonic()
            desktop.screen()
            times.append(time.monotonic() - begun)
        say(f"a picture of a still screen takes {statistics.median(times):.4f} s, at most {max(times):.4f}")
        say("windows:", [(w.program, w.title) for w in desktop.windows() if w.shown])


def typing():
    with desk() as desktop:
        desktop.record("/tmp/typing.jsonl", episode="1", task="1", agent="nobody")
        with check("TextEdit opens a file"):
            before = desktop.screen().pixels
            path = edited(desktop, "note.txt", "first\n")
            picture(desktop, "note")
            at = middle(before, desktop.screen().pixels)
        with check("everything that is typed arrives"):
            click(desktop, at)
            keys(desktop, "cmd+a")
            words = "Hello, Mac! 0123456789 ~!@#$%^&*()_+`-=[]\\{}|;:,./<>?\n\té 数据 🙂 ABC xyz"
            text(desktop, words)
            keys(desktop, "cmd+s")
            time.sleep(1.0)
            assert path.read_text() == words, repr(path.read_text())
        with check("keys with modifiers do what they do on a Mac"):
            keys(desktop, "cmd+a")
            text(desktop, "one two three")
            keys(desktop, "alt+shift+left")
            text(desktop, "X")
            keys(desktop, "cmd+left")
            text(desktop, "S")
            keys(desktop, "ctrl+e")
            text(desktop, "E")
            keys(desktop, "backspace", "enter", "tab")
            text(desktop, "z")
            keys(desktop, "cmd+up", "delete", "shift+right", "shift+right")
            text(desktop, "O")
            keys(desktop, "cmd+s")
            time.sleep(1.0)
            assert path.read_text() == "Oe two X\n\tz", repr(path.read_text())
        picture(desktop, "typed")
        with check("a stopped text stops"):
            long = desktop.send({"type": "computer.text", "text": "a" * 300})
            time.sleep(0.5)
            desktop.cancel()
            assert long.wait().status == "interrupted"
            many = len(re.findall("a", (keys(desktop, "cmd+a"), copied(desktop))[1]))
            assert 5 < many < 100, many
        desktop.end("finished")
        end_all(desktop)
    log = eventlog.load(Path("/tmp/typing.jsonl"))
    behind = [row["behind"] for row in log.all("screen") if "behind" in row]
    say(f"{len(behind)} pictures came {statistics.median(behind):.3f} s after they were taken in the median, at most {max(behind):.3f}")
    started = {row["action"]: row["t"] for row in log.all("action.started")}
    seen = [row["t"] - started[row["action"]] for row in log.all("action.visible") if row["action"] in started]
    with check("what the actions change can be seen"):
        say(f"     {len(seen)} of {len(started)} actions, {statistics.median(seen):.3f} s after they began in the median, at most {max(seen):.3f}")
    with check("the log is whole"):
        assert eventlog.check(log) == [], eventlog.check(log)[:3]


def mouse():
    with desk() as desktop:
        with check("a long text is open"):
            before = desktop.screen().pixels
            edited(desktop, "lines.txt", "".join(" ".join([f"w{n:03d}"] * 14) + "\n" for n in range(400)))
            picture(desktop, "lines")
            at = middle(before, desktop.screen().pixels)
        with check("two clicks choose a word"):
            click(desktop, at, 2)
            first = copied(desktop).strip()
            assert re.fullmatch(r"w\d{3}", first), repr(first)
        with check("three clicks choose a line"):
            time.sleep(1.0)
            click(desktop, at, 3)
            assert re.fullmatch(rf"({first} ?){{14}}\s*", copied(desktop)), repr(copied(desktop))
        with check("two single clicks are not a double click when some time is between them"):
            click(desktop, at)
            time.sleep(1.5)
            click(desktop, at)
            assert copied(desktop) == "", repr(copied(desktop))
        with check("a drag chooses what is in between"):
            time.sleep(1.0)
            for command in ({"type": "computer.drag", "at": [*at]}, {"type": "computer.move", "at": [at[0] + 60, at[1] + 90]}, {"type": "computer.release"}):
                assert desktop.act(command).status == "succeeded"
            time.sleep(0.3)
            lines = copied(desktop).split("\n")
            say(f"     from line {first} on, {len(lines)} lines, {lines[0]!r} ... {lines[-1]!r}")
            assert len(lines) > 2
        with check("the wheel moves the text"):
            for notches in (3, 10, -5):
                time.sleep(1.0)
                click(desktop, at, 2)
                before = int(copied(desktop).strip()[1:])
                assert desktop.act({"type": "computer.scroll", "dy": 50 * notches}).status == "succeeded"
                desktop.settle()
                click(desktop, at, 2)
                after = int(copied(desktop).strip()[1:])
                say(f"     {notches} notches move TextEdit by {after - before} lines")
                assert (after - before) * notches > 0
        with check("the right button opens a menu"):
            click(desktop, at)
            before = desktop.screen().pixels
            click(desktop, at, button="right")
            desktop.settle()
            assert np.count_nonzero((desktop.screen().pixels != before).any(2)) > 5000
            picture(desktop, "menu")
            keys(desktop, "escape")
        end_all(desktop)


def windows():
    with desk() as desktop:
        with check("two files are open"):
            edited(desktop, "one.txt", "this is one\n")
            edited(desktop, "two.txt", "this is two\n")
        with check("a window can be brought to the front"):
            for name in ("one.txt", "two.txt", "one.txt"):
                desktop.ask("front", str(window(desktop, name).process), name)
                until(f"{name} doesn't come to the front", lambda: window(desktop, "TextEdit").title == name, 5)
        with check("the text in the front window can be read"):
            found = desktop.ask("text", str(window(desktop, "one.txt").process), "AXTextArea")
            assert found == "this is one\n", repr(found)
        say("windows:", [(w.program, w.title, w.shown) for w in desktop.windows()][:12])
        with check("a program can be ended"):
            desktop.ask("end", "TextEdit")
            assert not [w for w in desktop.windows() if w.program == "TextEdit"]


@contextmanager
def server(desktop):
    """What OSWorld's code would talk to."""
    with tempfile.TemporaryDirectory() as folder:
        one = Server(Path(folder) / "5000", desktop)
        try:
            yield one
        finally:
            one.server_close()


def asked(one, route, **what):
    answer = one.answer(f"/setup/{route}", what)
    if isinstance(answer, dict) and answer.get("returncode"):
        raise RuntimeError(f"{what} says {answer}")
    return answer


def terminal():
    with desk() as desktop, server(desktop) as there:
        with check("the terminal opens and says what is in it"):
            there._hotkey("ctrl", "alt", "t")
            time.sleep(2.0)
            text(desktop, "echo $((40+2))-here\n")
            time.sleep(1.0)
            picture(desktop, "terminal")
            said = there.answer("/terminal", {})["output"]
            assert said and "42-here" in said, repr(said)
        with check("the list of windows is like wmctrl's"):
            say("    ", asked(there, "execute", command=["wmctrl", "-lp"])["output"].strip().split("\n")[:4])
        with check("the sound can be set and read"):
            say("    ", asked(there, "execute", command="pactl list sinks", shell=True)["output"].strip())
            asked(there, "execute", command="pactl set-sink-volume @DEFAULT_SINK@ 20%", shell=True)
            say("     after it was set to 20%:", asked(there, "execute", command="pactl list sinks", shell=True)["output"].strip())
        with check("a script with mouse and keyboard is played"):
            asked(there, "execute", command=["python", "-c", "import pyautogui; import time; pyautogui.click(960, 540); time.sleep(0.5); pyautogui.press('escape')"])
        with check("other programs of the shell answer"):
            say("    ", asked(there, "execute", command="python -c 'import platform; print(platform.python_version())'; ls -l ~ | head -4; uname", shell=True)["output"].strip().replace("\n", " | "))
        end_all(desktop)


def programs():
    """Which of the installed programs open, and what is on the screen then."""
    for name in ("LibreOffice", "Chromium", "Thunderbird", "VSCodium", "GIMP"):
        info = Path(f"/Applications/{name}.app/Contents/Info.plist")
        say(name, subprocess.run(["plutil", "-extract", "CFBundleShortVersionString", "raw", info], capture_output=True, text=True).stdout.strip() if info.exists() else "is not there")
    with desk() as desktop, server(desktop) as there:
        picture(desktop, "dock")
        for name, command, wanted in (
            ("Chromium", ["google-chrome", "--remote-debugging-port=1337"], "Chromium"),
            ("VSCodium", ["code", str(OURS)], "VSCodium"),
            ("Thunderbird", ["thunderbird"], "Thunderbird"),
            ("LibreOffice", ["soffice"], "LibreOffice"),
            ("GIMP", ["gimp"], "GIMP"),
        ):
            with check(f"{name} opens"):
                asked(there, "launch", command=command)
                try:
                    found = window(desktop, wanted, 90)
                    say(f"     {found.title!r}")
                    desktop.settle()
                finally:
                    picture(desktop, f"program-{name}")
            if name == "Chromium":
                with check("Chromium lets somebody ask it with its usual profile"):
                    say("    ", until("nothing answers", lambda: read("http://127.0.0.1:1337/json/version"), 20)[:200].replace("\n", " "))
                with check("Chromium says its address"):
                    asked(there, "launch", command=["google-chrome", "--remote-debugging-port=1337", "http://127.0.0.1:1337/json/version"])
                    time.sleep(3.0)
                    say("    ", there.answer("/accessibility", {})["AT"][-160:])
                    picture(desktop, "address")
            with check(f"{name} can be ended"):
                desktop.ask("end", name)
                left = [(w.program, w.title) for w in desktop.windows() if w.program == name and w.shown]
                if left:
                    picture(desktop, f"stays-{name}")
                assert not left, left
            end_all(desktop)


def read(address):
    try:
        return urllib.request.urlopen(address, timeout=2).read().decode()
    except OSError:
        return ""


def sheet(path):
    with zipfile.ZipFile(path) as file:
        return dict(re.findall(r'<c r="([A-Z]+\d+)"[^>]*>(?:<f[^>]*>[^<]*</f>)?<v>([^<]*)</v>', file.read("xl/worksheets/sheet1.xml").decode()))


def office_open(desktop, name, **at):
    inside(desktop, "launch", command=[*desktop.office_opener, str(HOME / name)])
    begun = time.monotonic()
    inside(desktop, "office", file=name, at=at)
    say(f"     {Path(name).suffix} is open after {time.monotonic() - begun:.1f} s")
    calm(desktop)


def office():
    OURS.mkdir(exist_ok=True)
    for kind in ("xlsx", "docx", "pptx"):
        shutil.copy(HERE / f"trial.{kind}", OURS)
    path = OURS / "trial.xlsx"
    with desk() as desktop:
        with check("LibreOffice can be asked from outside"):
            inside(desktop, "prepare")
        with check("a table opens"):
            try:
                office_open(desktop, "trial-files/trial.xlsx", sheet="Fruit", cells="B2")
            finally:
                picture(desktop, "sheet")
        with check("the list of files and of what can be undone"):
            say("    ", {name: there for name, there in inside(desktop, "trail").items() if name != "files"})
        with check("typing goes into the chosen cell, and command+S saves"):
            text(desktop, "42\n=B2*2\n")
            keys(desktop, "ctrl+s")
            time.sleep(1.5)
            say("     after control+S the cell is", sheet(path).get("B2"))
            keys(desktop, "cmd+s")
            time.sleep(3.0)
            picture(desktop, "saved")
            assert (sheet(path).get("B2"), sheet(path).get("B3")) == ("42", "84"), sheet(path)
        with check("a notch of the wheel moves the table by three rows"):
            for notches in (1, 3, 5, -2):
                before = desktop.run(*desktop.python, "-c", FIRST_ROW).decode().split()
                desktop.act({"type": "computer.move", "at": [900, 600]})
                desktop.act({"type": "computer.scroll", "dy": 50 * notches})
                calm(desktop)
                after = desktop.run(*desktop.python, "-c", FIRST_ROW).decode().split()
                say(f"     {notches} notches move it by {int(after[0]) - int(before[0])} rows")
        with check("LibreOffice does a step by itself"):
            desktop.run(*desktop.python, "-c", STEPS, "here", PIPE, data=json.dumps({"file": str(path), "steps": [{"at": {"sheet": "Fruit", "cells": "A1"}, "command": "Bold", "args": {}}]}).encode())
            begun = time.monotonic()
            found = inside(desktop, "look", copy=["trial-files/trial.xlsx"])
            say(f"     a look takes {time.monotonic() - begun:.1f} s, and the copy has {len(found['copies']['trial-files/trial.xlsx']['file'])} letters")
            assert inside(desktop, "trail")["open"]["trial-files/trial.xlsx"]["undo"], "nothing to undo"
        for name, at in (("docx", {"paragraphs": [1]}), ("pptx", {"slide": 0})):
            with check(f"a {name} opens, takes some words, and saves them"):
                office_open(desktop, f"trial-files/trial.{name}", **at)
                picture(desktop, name)
                if name == "docx":
                    text(desktop, "Written here. ")
                    keys(desktop, "cmd+s")
                    time.sleep(3.0)
                    with zipfile.ZipFile(OURS / "trial.docx") as file:
                        assert "Written here." in re.sub("<[^>]*>", "", file.read("word/document.xml").decode())
                    picture(desktop, "docx-saved")
        end_all(desktop)


def installed():
    """What is on the screen after install.sh has asked for what only the user can allow. Nobody answers."""
    with desk() as desktop:
        time.sleep(3.0)
        picture(desktop, "asked")
    log = HOME / "Library/Logs/MacDesktop.log"
    say("its log:", log.read_text()[-300:] if log.exists() else "nothing")


def documents():
    """Whether the system asks anything when a program opens a file in one of the folders that it protects. Nobody answers."""
    (HOME / "Documents").mkdir(exist_ok=True)
    shutil.copy(HERE / "trial.xlsx", HOME / "Documents/trial.xlsx")
    with desk() as desktop:
        with check("our own program sees the folder"):
            assert "trial.xlsx" in desktop.run("ls", "Documents").decode()
        with check("LibreOffice opens a file in Documents without a question"):
            inside(desktop, "launch", command=[*desktop.office_opener, str(HOME / "Documents/trial.xlsx")])
            try:
                window(desktop, "trial", 25)
            finally:
                picture(desktop, "documents")
        end_all(desktop)


def reset():
    """The reset on a home folder with many files and the settings of this one, with the system's own commands."""
    home = Path("/tmp/some-home")
    shutil.rmtree(home, ignore_errors=True)
    for n in range(4000):
        path = home / f"Documents/{n % 40}/{n}.txt"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"{n}\n" * 50)
    for name in ("Desktop", "Downloads", "Pictures", ".config/some", "Library/Application Support/LibreOffice/4/user", "Library/Saved Application State/x"):
        (home / name).mkdir(parents=True)
        (home / name / "a file").write_text(name)
    subprocess.run(["cp", "-R", HOME / "Library/Preferences", home / "Library/"], capture_output=True)
    (home / "a link").symlink_to("Documents/1")
    state = lambda: {str(p.relative_to(home)): os.readlink(p) if p.is_symlink() else p.read_bytes() if p.is_file() else None for p in home.rglob("*") if "MacDesktop" not in p.parts}
    with program(home) as mac:
        with check("keeps everything"):
            Keeping(mac).close()
        kept = state()
        for n in range(3):
            with check(f"puts everything back, time {n + 1}"):
                shutil.rmtree(home / "Documents/3")
                (home / "Desktop/new").write_text("new")
                (home / "a link").unlink()
                (home / "a link").mkdir()
                (home / "Library/Preferences/new.plist").write_text("new")
                (home / "Library/Application Support/LibreOffice/4/user/a file").write_text("other")
                (home / "Documents/5/5.txt").write_text("other")
                (home / "Documents/new").mkdir()
                open_desktop(mac).close()
                now = state()
                different = sorted({name for name in kept.keys() | now.keys() if kept.get(name, 0) != now.get(name, 0)})
                assert not different, different[:12]


def whole():
    """As in the exam: everything is put back, a table opens, somebody writes into it and saves it. In the real home folder, so this comes last."""
    OURS.mkdir(exist_ok=True)
    path = OURS / "trial.xlsx"
    shutil.copy(HERE / "trial.xlsx", path)
    before = path.read_bytes()
    with program() as mac:
        with check("keeps the whole home folder"):
            Keeping(mac).close()
        for n in range(4):
            with check(f"a whole task, time {n + 1}"):
                begun = time.monotonic()
                with open_desktop(mac) as desktop:
                    put = time.monotonic() - begun
                    assert path.read_bytes() == before, "the file is not as it was"
                    inside(desktop, "prepare")
                    office_open(desktop, "trial-files/trial.xlsx", sheet="Fruit", cells="B2")
                    text(desktop, "7\n")
                    keys(desktop, "cmd+s")
                    time.sleep(2.0)
                    say(f"     put back in {put:.1f} s, the cell is {sheet(path).get('B2')}")
                    assert sheet(path).get("B2") == "7"


if __name__ == "__main__":
    part = sys.argv[1]
    say(f"=== {part}")
    globals()[part]()
    say(f"=== {part}: {len(bad)} things did not work{': ' + '; '.join(bad) if bad else ''}")
    sys.exit(bool(bad))
