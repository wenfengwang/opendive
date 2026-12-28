import json
import os
import random
import runpy
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from itertools import pairwise
from subprocess import PIPE
from types import SimpleNamespace
from unittest.mock import MagicMock

import numpy as np
import pytest
from closed_loop.apps import EditorApp, FilesApp, Ubuntu, WebApp
from closed_loop.desktop import Desktop as Screen
from closed_loop.tasks import TASKS
from osworld.exam import Exam
from sd_server import eventlog
from ubuntu_tasks import desk
from unseen_programs import tasks as unseen

from desktops import desktop as desktops
from desktops import dock as docks
from desktops import hands, isolation, timing
from desktops.voice import RATE, Clip, Voice

container = pytest.mark.container
# Impress is the last to open, because it asks for a template, and LibreOffice opens nothing else until it has an answer.
DOCK = {"Chromium": 65, "Thunderbird": 133, "Home": 201, "VSCodium": 269, "VLC media player": 337, "GNU Image Manipulation Program": 405,
        "LibreOffice Calc": 473, "LibreOffice Writer": 609, "Settings": 677, "user@desktop: ~": 745, "LibreOffice Impress": 541}
TRAINING_DOCK = {"Chromium": 65, "Home": 133, "LibreOffice Calc": 201, "LibreOffice Writer": 337, "Settings": 405, "user@desktop: ~": 473, "LibreOffice Impress": 269}
# Stands in for podman. No command ends by itself, except that LibreOffice answers once there is a file `well` beside it. Killing a container works unless there is a file `stuck`.
PODMAN = r"""#!/bin/bash
echo "$$ ${*//$'\n'/ }" >> "$0.calls"
if [ "$1" = kill ] && [ ! -e "${0%/*}/stuck" ]; then exec kill -9 $(grep -e "--name $2 " "$0.calls" | cut -d ' ' -f 1); fi
if [[ "$*" = *--preserve-fds=1* ]]; then
  read -ru 3
  echo '{"state": {}, "t": 0, "vt": 0, "rects": {}, "geom": {}, "unseen": 0, "err": 0}' >&3
  echo '{"ready": 0}' >&3
fi
if [ "$1" = run ] && [ -e "${0%/*}/well" ]; then while read -r; do echo '{"facts": {}}'; done; exit; fi
exec sleep 60
"""
ISOLATED = {"status": "NoNewPrivs:\t1\nSeccomp:\t2\n" + "\n".join(f"{name}:\t0000000000000000" for name in isolation.CAPABILITIES), "interfaces": ["lo"], "read_only": True}


@pytest.mark.parametrize("change, found", [
    ({}, []),
    ({"interfaces": ["lo", "eth0"]}, ["a network"]),
    ({"status": ISOLATED["status"].replace("CapBnd:\t0000000000000000", "CapBnd:\t0000000000000001")}, ["capabilities"]),
    ({"status": ISOLATED["status"].replace("NoNewPrivs:\t1", "NoNewPrivs:\t0")}, ["a way to gain privileges"]),
    ({"status": ISOLATED["status"].replace("Seccomp:\t2", "Seccomp:\t0")}, ["unfiltered system calls"]),
    ({"read_only": False}, ["a writable root"]),
])
def test_every_missing_restriction_is_noticed(change, found):
    assert isolation.gaps(**ISOLATED | change) == found


def test_a_desktop_does_not_start_outside_a_container():
    with pytest.raises(SystemExit, match="a desktop does not start with .*a writable root"):
        isolation.check()


@container
@pytest.mark.parametrize("flag, found", [("--cap-drop=all", "capabilities"), ("--security-opt=no-new-privileges", "a way to gain privileges"), ("--read-only", "a writable root")])
def test_a_container_that_lacks_a_restriction_does_not_start(monkeypatch, flag, found):
    monkeypatch.setattr(desktops, "ISOLATION", [f for f in desktops.ISOLATION if f != flag])
    with pytest.raises(RuntimeError, match=f"a desktop does not start with {found}\n$"):
        desktops.Desktop(TASKS["form_send_en"].app)


@pytest.fixture
def stand_in(tmp_path, monkeypatch):
    """A folder with a podman whose commands do not end. At the end of the test none of them runs any more."""
    folder = tmp_path / "bin"
    folder.mkdir()
    (folder / "podman").write_text(PODMAN)
    (folder / "podman").chmod(0o755)
    monkeypatch.setenv("PATH", f"{folder}:{os.environ['PATH']}")
    monkeypatch.setattr(desktops, "PODMAN_SECONDS", 0.5)
    monkeypatch.setattr(desktops, "ANSWER_SECONDS", 0.1)
    monkeypatch.setattr(desktops, "STOP_SECONDS", 1)
    yield folder
    for call in (folder / "podman.calls").read_text().splitlines():
        with pytest.raises(ProcessLookupError):
            os.kill(int(call.split()[0]), 0)


@pytest.mark.parametrize("wait", [
    lambda desktop, folder: desk.inside(desktop, "look"),
    lambda desktop, folder: desk.copy_home(desktop, folder),
    lambda desktop, folder: unseen.inside(desktop, "look"),
    lambda desktop, folder: docks.icons(desktop),
    lambda desktop, folder: Exam.save_files(SimpleNamespace(desktop=desktop, _log=None), folder / "files.tar"),
], ids=["inside", "copy_home", "unseen programs", "dock", "save_files"])
def test_a_command_that_does_not_end_cuts_the_run_off(wait, stand_in, tmp_path):
    desktop = desktops.Desktop.__new__(desktops.Desktop)
    desktop.name = "a"
    with pytest.raises(desktops.CutOff, match="a command of podman has not ended after"):
        wait(desktop, tmp_path)


def test_an_office_that_hangs_ends_and_the_next_question_gets_a_new_one(stand_in, monkeypatch):
    with desk.Office() as office:
        with pytest.raises(desktops.CutOff):
            office.ask(open="a.docx")
        (stand_in / "well").touch()
        monkeypatch.setattr(desktops, "PODMAN_SECONDS", 60)
        assert office.ask(open="a.docx") == {}
    assert [call.split()[1] for call in (stand_in / "podman.calls").read_text().splitlines()] == ["run", "kill", "run"]


def test_an_examiner_that_hangs_ends_before_its_desktop_does(stand_in, tmp_path):
    task = SimpleNamespace(spec={}, copies=SimpleNamespace(code="code", files="files", answers=None))
    with pytest.raises(desktops.CutOff), Exam(task, SimpleNamespace(name="a", app=WebApp("form.html")), tmp_path / "log") as exam:
        exam.score()
    assert "kill a-examiner" in (stand_in / "podman.calls").read_text()


def test_a_desktop_that_cannot_be_killed_cuts_the_run_off(stand_in):
    desktop = desktops.Desktop(WebApp("form.html"))
    (stand_in / "stuck").touch()
    with pytest.raises(desktops.CutOff):
        desktop.close()
    assert not desktop._reader.is_alive()


def test_a_desktop_ends_although_one_of_its_actions_does_not(stand_in, tmp_path):
    desktop = desktops.Desktop(WebApp("form.html"))
    desktop.record(tmp_path / "log.jsonl", episode="1", task="1", agent="nobody")
    desktop.send(press("a"))
    with pytest.raises(TimeoutError):
        desktop.close()
    assert f"kill {desktop.name}" in (stand_in / "podman.calls").read_text()


def press(*keys):
    return {"type": "computer.hotkey", "keys": [*keys]}


def test_a_key_is_bound_long_before_its_press_and_long_after_the_one_before(monkeypatch):
    monkeypatch.setitem(sys.modules, "Xlib", SimpleNamespace(X=SimpleNamespace(KeyPress="press", KeyRelease="release")))
    seen = []
    display = SimpleNamespace(
        display=SimpleNamespace(info=SimpleNamespace(min_keycode=8, max_keycode=26)),
        get_keyboard_mapping=lambda first, count: [[0, 0]] * count,
        change_keyboard_mapping=lambda code, rows: seen.append(("bind", code, time.monotonic(), chr(rows[0][0] & 0xFFFFFF))),
        xtest_fake_input=lambda kind, code: seen.append((kind, code, time.monotonic(), None)),
        sync=lambda: None,
        screen=lambda: SimpleNamespace(root=SimpleNamespace(query_pointer=lambda: SimpleNamespace(root_x=0, root_y=0))),
    )
    typing = hands.Hands(display, (1280, 720), lambda *_, **__: None)
    texts = ["天地", "".join(chr(0x4E00 + i) for i in range(60)), "天天地玄天"]
    for text in texts:
        assert typing.perform(hands.Job("a", {"type": "computer.text", "text": text})) == ("succeeded", None)
    typed, bound, used = "", {}, {}
    for kind, code, t, char in seen:
        if kind == "bind":
            assert t - used.get(code, 0.0) >= hands.REBIND_SECONDS
            bound[code] = t, char
        elif kind == "press":
            assert t - bound[code][0] >= hands.SETTLE_SECONDS
            used[code] = t
            typed += bound[code][1]
    assert typed == "".join(texts)


def test_only_a_plain_movement_of_the_pointer_arrives_in_two_inputs():
    def moves(command, held=None):
        return [(kind, at) for kind, at, _ in hands.plan(command, (280, 200), held, (1280, 720))]

    def go(x):
        return {"type": "computer.move", "at": [x, 200]}

    assert moves(go(300)) == [("move", (298, 200)), ("move", (300, 200))]
    assert moves(go(0)) == [("move", (2, 200)), ("move", (0, 200))]
    assert moves(go(300), held=1) == [("move", (290, 200)), ("move", (300, 200))]
    assert moves({"type": "computer.click", "at": [300, 200]}) == [("move", (300, 200)), ("click", 1)]


@container
@pytest.mark.parametrize("app, before, after, read", [
    pytest.param(WebApp("form.html"), [{"type": "computer.click", "at": [380, 470]}], [], lambda state: state["values"]["message"], id="browser"),
    pytest.param(EditorApp(), [{"type": "computer.click", "at": [640, 400]}], [press("ctrl", "s")], lambda state: state["content"].rstrip("\n"), id="editor"),
    pytest.param(FilesApp(("Documents",), files=()), [press("home"), press("f2")], [press("enter")], lambda state: state["root"][0], id="files"),
])
def test_texts_with_more_characters_than_there_are_free_keys_arrive_exactly(app, before, after, read):
    with desktops.Desktop(app) as desktop:
        for text in ("天地玄黄宇宙洪荒日月盈昃辰宿列张寒来暑往秋收冬藏闰余成岁律吕调阳云腾致雨露结为霜金生丽水玉出昆冈", "Größe: 25 °C, «naïve» — 好的！😀 Привет, 안녕하세요, こんにちは; ¿qué tal? €5 ✓"):
            for command in (*before, press("ctrl", "a"), {"type": "computer.text", "text": text}, *after):
                assert desktop.act(command).status == "succeeded"
                time.sleep(0.8)
            assert read(desktop.observe().state) == text


@container
def test_every_click_opens_a_menu_of_the_document_editor():
    with desktops.Desktop(TASKS["docs_replace_en"].app) as desktop:
        left, top, right, bottom = desktop.observe().rects["docs.menu_edit"]
        for _ in range(5):
            desktop.act({"type": "computer.click", "at": [(left + right) // 2, (top + bottom) // 2]})
            time.sleep(1)
            assert desktop.observe().state["docs"]["menu"] == "menu_edit_open"
            desktop.act(press("escape"))
            time.sleep(1)


@container
def test_nothing_on_the_web_desktop_shows_when_the_user_has_finished():
    def watch(length):
        with desktops.Desktop(WebApp("world/os.html", "lang=en&app=shop&sec=30")) as desktop:
            start = time.monotonic()
            desktop.start_clock(start + length)
            screens = []
            for second in range(50):
                time.sleep(max(0, start + second + 0.6 - time.monotonic()))
                screens.append(desktop.screen().pixels)
            return screens

    with ThreadPoolExecutor(2) as pool:
        short, long = pool.map(watch, (2, 60))
    assert [second for second, (a, b) in enumerate(zip(short, long, strict=True)) if (a != b).any()] == []
    changed = [second for second, (a, b) in enumerate(pairwise(short), 1) if (a != b).any()]
    assert {5, 10, 15, 28, 30, 33, 43, 48} <= set(changed)


@container
def test_an_application_that_opens_late_says_so_and_stands_still():
    with desktops.Desktop(WebApp("world/os.html", "lang=en&app=mail&late=1&still=1")) as desktop:
        desktop.start_clock(time.monotonic())
        time.sleep(0.5)
        left, top, right, bottom = desktop.observe().rects["os.app_calendar"]
        desktop.act({"type": "computer.click", "at": [(left + right) // 2, (top + bottom) // 2], "button": "left"})
        clicked, screens = time.monotonic(), []
        time.sleep(0.5)
        while (obs := desktop.observe()).state["os"]["loading"]:
            assert not any(name.startswith("calendar.") for name in obs.rects)
            screens.append(desktop.screen().pixels)
            time.sleep(0.2)
        assert 1 <= time.monotonic() - clicked < 10
        assert all((a == b).all() for a, b in pairwise(screens[:-1]))
        assert obs.state["os"]["active"] == "calendar" and any(name.startswith("calendar.") for name in obs.rects)


@container
def test_the_applications_come_in_the_order_that_is_asked_for():
    with desktops.Desktop(WebApp("world/os.html", "lang=en&app=mail&apps=mail,calendar,chat,sheet&bar=sheet,chat,mail,calendar")) as desktop:
        icons = {name.removeprefix("os.app_"): rect[0] for name, rect in desktop.observe().rects.items() if name.startswith("os.app_")}
    assert sorted(icons, key=icons.get) == ["sheet", "chat", "mail", "calendar"]


@container
def test_everything_can_be_clicked_where_it_is_wherever_the_page_stands():
    left, top, right, low, area = 90, 40, 1190, 540, 720 - 44 - 589
    with desktops.Desktop(WebApp("world/os.html", f"lang=en&app=mail&dark=1&window={left},{top},{right - left},{low - top},0.93")) as desktop:
        desktop.settle()
        obs, picture = desktop.observe(), desktop.screen().pixels[area:]
        boxes = [box for name, box in obs.rects.items() if name.startswith("mail.")]
        assert min(box[0] for box in boxes) >= left and max(box[2] for box in boxes) <= right + 1
        assert min(box[1] for box in boxes) >= area + top and max(box[3] for box in boxes) <= area + low + 1
        # Beside the page is the dark desktop, and no light line between the two.
        assert picture[: top - 1].max() < 60 and picture[low + 1 : 589].max() < 60 and picture[100:400, right - 3 : right + 3].max() < 60 and picture[low - 3 : low + 3, 700:900].max() < 60
        mails = [name for name in obs.rects if name.startswith("mail.row_")]
        for name, opens in ((mails[2], "mail"), ("os.app_calendar", "calendar"), ("calendar.view_btn", "calendar")):
            x0, y0, x1, y1 = desktop.observe().rects[name]
            desktop.act({"type": "computer.click", "at": [round((x0 + x1) / 2), round((y0 + y1) / 2)], "button": "left"})
            time.sleep(1)
            assert desktop.observe().state["os"]["active"] == opens
        obs = desktop.observe()
        assert f"mail.row_{obs.state['mail']['open']}" == mails[2] and "calendar.view_day" in obs.rects


@container
def test_a_page_that_stands_where_it_always_does_looks_the_same():
    def looks(more):
        with desktops.Desktop(WebApp("world/os.html", f"lang=en&app=mail&still=1{more}")) as desktop:
            desktop.settle()
            return desktop.screen().pixels[:676], desktop.observe().rects

    (before, places), (after, same) = looks(""), looks("&window=0,0,1280,589")
    assert (before == after).all() and places == same


@container
def test_a_log_ends_with_the_state_the_page_sent_last(tmp_path):
    with desktops.Desktop(WebApp("input.html")) as desktop:
        desktop.act({"type": "computer.click", "at": [640, 500]})
        time.sleep(0.5)
        desktop.record(tmp_path / "log.jsonl", episode="1", task="keys", agent="test")
        for _ in range(30):
            desktop.act(press("shift", "/"))
        time.sleep(0.5)
        desktop.end("finished")
    log = eventlog.load(tmp_path / "log.jsonl")
    assert eventlog.check(log) == []
    seen = [len(e["value"]["events"]) for e in log.all("state")]
    assert seen == sorted(seen)
    assert seen[-1] - seen[0] == 30 * 4


@container
def test_sound_and_screens_keep_coming_while_an_action_runs():
    spoken = Clip(np.random.default_rng(1).uniform(-0.1, 0.1, 3 * RATE).astype(np.float32), ())
    with desktops.Desktop(WebApp("form.html")) as desktop:
        desktop.act({"type": "computer.click", "at": [380, 470]})
        typing = desktop.send({"type": "computer.text", "text": "The quick brown fox jumps over the lazy dog. " * 5})
        voice = Voice()
        start = voice.say(spoken)
        heard, screens = [], []
        for end in (start + 1, start + 2, start + 3):
            heard.append(voice.hear(end - 1, end))
            screens.append(desktop.screen())
            assert time.monotonic() < end + 0.2
        assert typing.open
    assert np.array_equal(np.concatenate(heard), spoken.sound)
    assert typing.started < screens[0].t
    assert all((a.pixels != b.pixels).any() for a, b in pairwise(screens))


LEAVE_TRACES = """
import os, socket, subprocess, time
from pathlib import Path
from Xlib import X, display

for folder in ("/tmp", "/user", "/user/work"):
    Path(folder, "left").write_text("left")
subprocess.run(["xclip", "-selection", "clipboard"], input=b"left")
subprocess.Popen(["mousepad", "/tmp/left"], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
server = socket.create_server(("127.0.0.1", 9000))
if os.fork():
    x = display.Display()
    x.xtest_fake_input(X.KeyPress, 50)
    x.sync()
    time.sleep(2)
    os._exit(0)
for descriptor in range(3):
    os.close(descriptor)
time.sleep(1000)
"""
LOOK = """
import json, re, subprocess
from pathlib import Path
from Xlib import display

x = display.Display()
at = x.screen().root.query_pointer()
run = lambda *command: subprocess.run(command, capture_output=True, text=True).stdout
chromium = re.compile("org.chromium|/user/.desktop/profile/")
print(json.dumps({
    "files": sorted(f"{p} {p.stat().st_size}" for top in ("/tmp", "/user") for p in Path(top).rglob("*") if p.is_file() and not chromium.search(str(p))),
    "windows": [line.split(None, 1)[1] for line in run("wmctrl", "-l", "-G").splitlines()],
    "clipboard": run("xclip", "-o", "-selection", "clipboard"),
    "programs": sorted({(p / "comm").read_text() for p in Path("/proc").glob("[0-9]*")} - {"wmctrl\\n"}),
    "network": [line.split()[0] for line in Path("/proc/net/dev").read_text().splitlines()[2:]] + sorted(line.split()[1] for line in Path("/proc/net/tcp").read_text().splitlines()[1:] if line.split()[3] == "0A"),
    "keys": [[*row] for row in x.get_keyboard_mapping(8, 248)],
    "held": [*x.query_keymap()],
    "pointer": [at.root_x, at.root_y, at.mask],
}))
"""


def inside(desktop, source):
    return desktops.podman("exec", "--env", "DISPLAY=:1", desktop.name, "python3", "-I", "-c", source, stdout=PIPE, text=True).communicate()[0]


def look(desktop):
    return json.loads(inside(desktop, LOOK)) | {"state": desktop.observe().state}, desktop.screen().pixels.astype(int)


def test_a_desktop_has_settled_once_its_screen_stands_still_or_after_a_while(monkeypatch):
    now = 0.0

    def sleep(seconds):
        nonlocal now
        now += seconds

    class Painted(desktops.Desktop):
        def _start(self):
            pass

        def screen(self):
            return desktops.Screen(0, now, 0.0, np.array([min(now, self.app)]))

    monkeypatch.setattr(desktops, "time", SimpleNamespace(monotonic=lambda: now, sleep=sleep))
    for changes_until, settled in ((0, 1), (3, 4), (99, 15)):
        now = 0.0
        Painted(changes_until).settle()
        assert now == pytest.approx(settled, abs=0.3)


@container
@pytest.mark.parametrize("app", [WebApp("form.html"), EditorApp("Hello"), FilesApp(("Documents",))], ids=["browser", "editor", "files"])
def test_nothing_stays_after_a_reset(app):
    with desktops.Desktop(app) as desktop:
        first, before = look(desktop)
        for command in ({"type": "computer.click", "at": [380, 470]}, {"type": "computer.text", "text": "你好"}, press("ctrl", "s"), {"type": "computer.drag", "at": [400, 300]}):
            assert desktop.act(command).status == "succeeded"
        desktop.annotate(cue=1)
        inside(desktop, LEAVE_TRACES)
        used, changed = look(desktop)
        desktop.reset()
        again, after = look(desktop)
    assert [what for what in first if used[what] == first[what]] == []
    assert again == first
    # Chromium does not always draw the edge of a greyed-out arrow in its toolbar the same, but the colours differ by 8 of 255 at most.
    assert abs(changed - before).max() > 10 >= abs(after - before).max()


@container
@pytest.mark.parametrize("app, size", [(EditorApp(), (1280, 720)), (Ubuntu(), (1920, 1080))], ids=["our own", "ubuntu"])
def test_the_pointer_reaches_the_last_pixel_of_every_screen(app, size):
    width, height = size
    with desktops.Desktop(app, pointer=True) as desktop:
        before = desktop.screen().pixels
        assert before.shape == (height, width, 3)
        assert desktop.act({"type": "computer.move", "x": {"absolute": width}, "y": {"absolute": height}}).status == "succeeded"
        assert (desktop.screen().pixels != before)[-1, -1].any()


@container
def test_screenshots_leave_the_pointer_out_unless_asked_for(tmp_path):
    with desktops.Desktop(EditorApp()) as desktop:
        desktop.record(tmp_path / "log.jsonl", episode="1", task="1", agent="nobody")
        before = desktop.screen().pixels
        assert desktop.act({"type": "computer.move", "x": {"absolute": 1279}, "y": {"absolute": 719}}).status == "succeeded"
        assert (desktop.screen().pixels == before).all()
        desktop.end("finished")
    assert eventlog.load(tmp_path / "log.jsonl").header["pointer"] is False


GRAB = """
import hashlib, mss
with mss.MSS(with_cursor=False) as screen:
    print(hashlib.sha256(screen.grab(screen.monitors[0]).rgb).hexdigest(), end="")
"""


@container
@pytest.mark.parametrize("app", [EditorApp("Hello"), Ubuntu()], ids=["our own", "ubuntu"])
def test_a_screenshot_shows_what_is_on_the_screen(app):
    with desktops.Desktop(app) as desktop:
        seen = [desktop.screen().pixels]
        for command in ({"type": "computer.click", "at": [640, 400], "button": "right"}, press("escape")):
            assert desktop.act(command).status == "succeeded"
            desktop.settle()
            seen.append(desktop.screen().pixels)
            assert sha256(seen[-1]).hexdigest() == inside(desktop, GRAB)
        assert all((a != b).any() for a, b in pairwise(seen))


@container
def test_an_ubuntu_desktop_says_at_once_that_its_shell_has_ended(tmp_path):
    shell = tmp_path / "gnome-shell"
    shell.write_text("#!/bin/sh\nexit 3\n")
    shell.chmod(0o755)
    with pytest.raises(RuntimeError, match="GNOME Shell ended with status 3"):
        desktops.Desktop(Ubuntu(((str(shell), "/usr/bin/gnome-shell"),)))


def test_a_title_that_is_cut_off_inside_a_character_gives_what_comes_before(monkeypatch, tmp_path):
    cut = "预算".encode()[:-1]
    for name in ("Xlib", "Xlib.error", "Xlib.ext"):
        monkeypatch.setitem(sys.modules, name, MagicMock(BadWindow=LookupError))
    session = SimpleNamespace(x=MagicMock(), _property=lambda window, name: {"_NET_CLIENT_LIST": [1], "_NET_WM_NAME": cut}[name])
    assert runpy.run_path(str(desktops.TOOLS / "desktops/ubuntu.py"))["Session"]._titles(session) == ["预"]

    (tmp_path / "wmctrl").write_bytes(b"#!/bin/sh\necho '0x1  0 desktop " + cut + b"'\n")
    (tmp_path / "wmctrl").chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path), prepend=os.pathsep)
    assert Screen(1, tmp=tmp_path).windows() == ["预"]


def wait_for_window(desktop, title):
    end = time.monotonic() + 30
    while not any(title in window for window in desktop.observe().state["windows"]):
        assert time.monotonic() < end, (title, desktop.observe().state)
        time.sleep(0.1)


@container
@pytest.mark.parametrize("app, dock", [(Ubuntu(), DOCK), (Ubuntu(for_training=True), TRAINING_DOCK)], ids=["for testing", "for training"])
def test_every_program_in_the_dock_of_an_ubuntu_desktop_opens(app, dock):
    with desktops.Desktop(app) as desktop:
        for title, y in dock.items():
            assert desktop.act({"type": "computer.click", "at": [35, y]}).status == "succeeded"
            wait_for_window(desktop, title)
            desktop.settle()


def test_the_dock_of_a_recording_has_any_programs_in_any_order():
    called = {f"{n}.desktop": f"Program {n}" for n in range(30)} | {"same.desktop": "Program 7"}
    orders = [docks.draw(called, random.Random(seed), ["7.desktop", "8.desktop"], room=2) for seed in range(300)]
    assert {len(order) for order in orders} == {*range(docks.FEWEST, docks.MOST - 1)}
    assert all({"7.desktop", "8.desktop"} <= {*order} <= {*called} - {"same.desktop"} and len({*order}) == len(order) for order in orders)
    assert {order.index("7.desktop") for order in orders} == {*range(docks.MOST - 2)} and {*called} - {"same.desktop"} == {*sum(orders, [])}
    assert orders[0] == docks.draw(called, random.Random(0), ["7.desktop", "8.desktop"], room=2)
    assert sorted(docks.draw(called, random.Random(1), ["7.desktop"], ["1.desktop", "2.desktop"])) == ["1.desktop", "2.desktop", "7.desktop"]
    with pytest.raises(ValueError, match="does not have gone.desktop"):
        docks.draw(called, random.Random(1), ["gone.desktop"])


@container
def test_every_icon_is_where_the_desktop_says_after_the_dock_has_been_shuffled():
    titles = {"org.gnome.Nautilus.desktop": "Home", "libreoffice-calc.desktop": "LibreOffice Calc", "org.gnome.Terminal.desktop": "user@desktop: ~", "gnome-control-center.desktop": "Settings"}
    with desktops.Desktop(Ubuntu(for_training=True)) as desktop:
        order = docks.shuffle(desktop, random.Random(1), titles, {*docks.programs(desktop)} - {"org.gnome.gedit.desktop"})
        assert [program for program, icon in docks.icons(desktop).items() if icon.own] == [*order, "Trash"]
        for program, title in titles.items():
            left, top, right, bottom = docks.icons(desktop)[program].box
            desktop.act({"type": "computer.click", "at": [(left + right) // 2, (top + bottom) // 2]})
            wait_for_window(desktop, title)
            desktop.settle()
        inside(desktop, "import subprocess; subprocess.Popen(['gedit'], stdout=-3, stderr=-3, start_new_session=True)")
        wait_for_window(desktop, "gedit")
        desktop.settle()
        shown = docks.icons(desktop)
        assert [program for program, icon in shown.items() if not icon.own] == ["org.gnome.gedit.desktop"]
        assert shown["org.gnome.gedit.desktop"].box[1] > shown[order[-1]].box[1]


@container
def test_an_ubuntu_desktop_starts_the_same_after_a_reset():
    with desktops.Desktop(Ubuntu()) as desktop:
        first = desktop.screen().pixels
        assert desktop.observe().state == {"windows": []}
        inside(desktop, "open('/home/user/Desktop/left', 'w')")
        desktop.act(press("ctrl", "alt", "t"))
        wait_for_window(desktop, "user@desktop: ~")
        desktop.reset()
        assert desktop.observe().state == {"windows": []}
        # The clock at the top may have moved on.
        assert (desktop.screen().pixels == first)[30:].all()


@container
def test_the_first_key_pressed_on_an_ubuntu_desktop_takes_no_shortcut_away():
    source = """
import sys, time; sys.path.insert(0, "/tools")
from Xlib import X, XK, display
from Xlib.ext import xtest
from desktops.ubuntu import Session
session, there = Session.__new__(Session), []
session.x = display.Display()
xtest.fake_input(session.x, X.KeyPress, session.x.keysym_to_keycode(XK.XK_a))
end = time.monotonic() + 1
while time.monotonic() < end:
    there.append(session._has_shortcuts())
print(len(there) > 100, all(there))
"""
    with desktops.Desktop(Ubuntu()) as desktop:
        assert inside(desktop, source) == "True True\n"


@container
def test_an_ubuntu_desktop_says_when_it_may_not_watch_files():
    source = "import resource, sys; sys.path.insert(0, '/tools'); from desktops import ubuntu; resource.setrlimit(resource.RLIMIT_NOFILE, (16, 16)); ubuntu.need_watchers()"
    run = ("run", "--rm", "--network=none", "-v", f"{desktops.TOOLS}:/tools:ro", desktops.image(desktops.IMAGES / "ubuntu"), "python3", "-I", "-c", source)
    assert "no file watchers left" in desktops.podman(*run, stderr=PIPE, text=True).communicate()[1]


@container
def test_a_change_without_a_page_is_logged_when_it_happened(tmp_path):
    changed = []
    with desktops.Desktop(FilesApp(("Documents",)), lambda state: {"root": state["root"]}) as desktop:
        log = desktop.record(tmp_path / "log.jsonl", episode="1", task="folders", agent="test")
        for name in "abcde":
            for command in (press("ctrl", "shift", "n"), {"type": "computer.text", "text": name}, press("enter")):
                assert desktop.act(command).status == "succeeded"
                time.sleep(0.5)
            changed.append(log.at(float(inside(desktop, "import os; print(os.stat('/user/work/fm').st_mtime)")) - time.time() + time.monotonic()))
        desktop.end("finished")
    _, *logged = eventlog.load(tmp_path / "log.jsonl").all("state")
    assert logged[-1]["value"] == {"root": ["Documents", "a", "b", "c", "d", "e", "notes.txt"]}
    for state, happened in zip(logged, changed, strict=True):
        assert state["t"] - state["err"] < happened + 0.002 and happened < state["t"]
        assert state["err"] < 0.3


@container
def test_a_log_says_when_things_happened_and_a_stopped_action_stays_stopped(tmp_path):
    rows = timing.measure(tmp_path / "log.jsonl", 2)
    assert eventlog.check(eventlog.load(tmp_path / "log.jsonl")) == []
    assert [row for row in rows if row.get("within") is False or row.get("inputs")] == []
    assert {"action.started", "action.finished", "action.put_back", "action.visible", "screen", "state"} < {row["what"] for row in rows}
    assert max(row["seconds"] for row in rows if row["what"].endswith(", finished")) < 0.5
