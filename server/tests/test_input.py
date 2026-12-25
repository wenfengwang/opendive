"""Sends every key and wheel tick the model can ask for, and compares them with what a page in the browser received."""

import time

import pytest
from closed_loop.apps import WebApp
from closed_loop.executor import SCROLL_PIXELS_PER_TICK
from sd_server.native import format

from desktops.desktop import Desktop

pytestmark = pytest.mark.container
CHROMIUM_TICK = 120
KEYS = {
    "ctrl": "Control", "alt": "Alt", "shift": "Shift", "cmd": "Control", "enter": "Enter", "tab": "Tab", "escape": "Escape", "space": " ",
    "backspace": "Backspace", "delete": "Delete", "home": "Home", "end": "End", "pageup": "PageUp", "pagedown": "PageDown",
    "up": "ArrowUp", "down": "ArrowDown", "left": "ArrowLeft", "right": "ArrowRight",
    **{f"f{i}": f"F{i}" for i in range(1, 13)}, **{c: c for c in "abcdefghijklmnopqrstuvwxyz0123456789`-=[]\\;',./"},
}


@pytest.fixture(scope="module")
def send():
    with Desktop(WebApp("input.html")) as desktop:

        def send(*commands):
            """What the page received from these commands, and how far it scrolled."""
            before = desktop.observe().state
            assert [desktop.act(command).status for command in commands] == ["succeeded"] * len(commands)
            time.sleep(0.5)
            after = desktop.observe().state
            return after["events"][len(before["events"]):], (after["left"] - before["left"], after["scroll"] - before["scroll"])

        send({"type": "computer.click", "at": [640, 500], "button": "left"})
        yield send


def test_every_key_arrives_as_itself(send):
    assert KEYS.keys() == format.KEYS
    events, _ = send(*({"type": "computer.press", "key": key} for key in KEYS))
    assert [(e["type"], e["key"]) for e in events] == [(kind, name) for name in KEYS.values() for kind in ("keydown", "keyup")]


@pytest.mark.parametrize("keys, held, key", [
    (["ctrl", "shift", "z"], ["Control", "Shift"], "Z"),
    (["alt", "left"], ["Alt"], "ArrowLeft"),
    (["cmd", "/"], ["Control"], "/"),
    (["shift", "/"], ["Shift"], "?"),
])
def test_held_keys_are_pressed_first_and_let_go_last(send, keys, held, key):
    events, _ = send({"type": "computer.hotkey", "keys": keys})
    pressed = [(e["type"], e["key"]) for e in events]
    assert pressed[:len(keys)] == [("keydown", name) for name in [*held, key]]
    assert pressed[len(keys)] == ("keyup", key)
    assert sorted(pressed[len(keys) + 1:]) == sorted(("keyup", name) for name in held)


@pytest.mark.parametrize("ticks", [1, 3, 10])
def test_positive_scrolling_goes_down_and_right_one_tick_for_every_50_pixels(send, ticks):
    pixels, moved = ticks * SCROLL_PIXELS_PER_TICK, ticks * CHROMIUM_TICK
    for dx, dy, distance in ((0, pixels, (0, moved)), (0, -pixels, (0, -moved)), (pixels, 0, (moved, 0)), (-pixels, 0, (-moved, 0))):
        events, scrolled = send({"type": "computer.scroll", "dx": dx, "dy": dy})
        turned = [e for e in events if e["type"] == "wheel"]
        assert (sum(e["dx"] for e in turned), sum(e["dy"] for e in turned)) == distance == scrolled
