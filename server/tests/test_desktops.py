import sys
import time
from itertools import pairwise
from types import SimpleNamespace

import numpy as np
import pytest
from closed_loop.apps import EditorApp, FilesApp, WebApp
from closed_loop.tasks import TASKS
from sd_server import eventlog

from desktops import desktop as desktops
from desktops import hands, isolation
from desktops.voice import RATE, Clip, Voice

container = pytest.mark.container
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
