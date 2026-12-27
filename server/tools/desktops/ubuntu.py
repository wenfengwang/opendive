"""The session of an Ubuntu desktop: the message bus, the sound, GNOME Shell and the programs that hand its theme and its shortcuts to the applications."""

import ctypes
import os
import subprocess
import sys
import time
from pathlib import Path

from closed_loop.desktop import Desktop
from Xlib import XK, X, display
from Xlib.error import BadWindow
from Xlib.ext import xinput, xtest

ICONS = "@!0,0"
START_SECONDS = 30.0
WATCHERS = 16


def need_watchers() -> None:
    """GNOME's programs do not say so when they are not allowed to watch files. They hang, or things are missing on the screen."""
    opened = [ctypes.CDLL(None).inotify_init1(os.O_CLOEXEC) for _ in range(WATCHERS)]
    for watcher in opened:
        if watcher >= 0:
            os.close(watcher)
    if min(opened) < 0:
        raise RuntimeError(f"no file watchers left: a desktop needs {WATCHERS}, and all desktops of an account share fs.inotify.max_user_instances")


class Session(Desktop):
    """There is no systemd in a container. Whatever asks the system bus gets the bus of the session, where the system's services are missing."""

    def __init__(self, number: int, size: tuple[int, int]):
        super().__init__(number, size)
        self.env = {**os.environ, "DISPLAY": self.display}

    def start(self) -> None:
        need_watchers()
        self.start_screen()
        self.x = display.Display(self.display)
        self._press_first_key()
        Path(self.env["XDG_RUNTIME_DIR"]).mkdir(mode=0o700)
        self._run("dbus-daemon", "--session", f"--address={self.env['DBUS_SESSION_BUS_ADDRESS']}", "--fork", "--nopidfile").wait()
        self._run("pulseaudio", "--exit-idle-time=-1")
        shell = self._run("gnome-shell", "--x11", "--mode=ubuntu", "--sm-disable")
        self._run("/usr/libexec/gsd-media-keys")
        end = time.monotonic() + START_SECONDS
        for what, there in (("icons on the desktop", self._has_icons), ("shortcut for a terminal", self._has_shortcuts)):
            while not there():
                if shell.poll() is not None:
                    raise RuntimeError(f"GNOME Shell ended with status {shell.returncode}")
                if time.monotonic() > end:
                    need_watchers()
                    raise RuntimeError(f"no {what} after {START_SECONDS:.0f} s")
                time.sleep(0.05)
        self._run("/usr/libexec/gsd-xsettings")

    def windows(self) -> list[str]:
        return [title for title in self._titles() if not title.startswith(ICONS)]

    def _press_first_key(self) -> None:
        """The first key pressed on a new screen changes its keymap. The shell answers that by giving up its shortcuts for a moment, and would lose the one being pressed."""
        for kind in (X.KeyPress, X.KeyRelease):
            xtest.fake_input(self.x, kind, self.x.keysym_to_keycode(XK.XK_Shift_L))
        self.x.sync()

    def _has_icons(self) -> bool:
        return any(title.startswith(ICONS) for title in self._titles())

    def _has_shortcuts(self) -> bool:
        """The shell asks for all of them at once, so it is enough to see that ctrl+alt+t, which opens a terminal, can no longer be had."""
        root, key, held = self.x.screen().root, self.x.keysym_to_keycode(XK.XK_t), [X.ControlMask | X.Mod1Mask]
        # Nobody else gets a turn, so the key is free again before the shell can ask for it.
        self.x.grab_server()
        refused = root.xinput_grab_keycode(
            xinput.AllMasterDevices, X.CurrentTime, key, xinput.GrabModeAsync, xinput.GrabModeAsync, False, xinput.KeyPressMask, held).modifiers
        if not refused:
            root.xinput_ungrab_keycode(xinput.AllMasterDevices, key, held)
        self.x.ungrab_server()
        self.x.flush()
        return bool(refused)

    def _titles(self) -> list[str]:
        found = []
        listed = self._property(self.x.screen().root, "_NET_CLIENT_LIST")
        for window in listed or ():
            try:
                found.append((self._property(self.x.create_resource_object("window", window), "_NET_WM_NAME") or b"").decode(errors="ignore"))
            except BadWindow:
                pass
        return found

    def _property(self, window, name: str):
        value = window.get_full_property(self.x.intern_atom(name), X.AnyPropertyType)
        return value and value.value

    def _run(self, *command: str) -> subprocess.Popen:
        return subprocess.Popen(command, env=self.env, cwd=self.env["HOME"], stdin=subprocess.DEVNULL, stdout=sys.stderr)
