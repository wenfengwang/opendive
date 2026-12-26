"""The session of an Ubuntu desktop: the message bus, GNOME Shell and the program that hands its theme to the applications."""

import ctypes
import os
import subprocess
import sys
import time
from pathlib import Path

from closed_loop.desktop import Desktop
from Xlib import X, display
from Xlib.error import BadWindow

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
        Path(self.env["XDG_RUNTIME_DIR"]).mkdir(mode=0o700)
        self._run("dbus-daemon", "--session", f"--address={self.env['DBUS_SESSION_BUS_ADDRESS']}", "--fork", "--nopidfile").wait()
        shell = self._run("gnome-shell", "--x11", "--mode=ubuntu", "--sm-disable")
        end = time.monotonic() + START_SECONDS
        while not any(title.startswith(ICONS) for title in self._titles()):
            if shell.poll() is not None:
                raise RuntimeError(f"GNOME Shell ended with status {shell.returncode}")
            if time.monotonic() > end:
                need_watchers()
                raise RuntimeError(f"no icons on the desktop after {START_SECONDS:.0f} s")
            time.sleep(0.05)
        self._run("/usr/libexec/gsd-xsettings")

    def windows(self) -> list[str]:
        return [title for title in self._titles() if not title.startswith(ICONS)]

    def _titles(self) -> list[str]:
        found = []
        listed = self._property(self.x.screen().root, "_NET_CLIENT_LIST")
        for window in listed or ():
            try:
                found.append((self._property(self.x.create_resource_object("window", window), "_NET_WM_NAME") or b"").decode())
            except BadWindow:
                pass
        return found

    def _property(self, window, name: str):
        value = window.get_full_property(self.x.intern_atom(name), X.AnyPropertyType)
        return value and value.value

    def _run(self, *command: str) -> subprocess.Popen:
        return subprocess.Popen(command, env=self.env, stdin=subprocess.DEVNULL, stdout=sys.stderr)
