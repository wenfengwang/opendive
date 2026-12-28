"""A virtual 1280x720 X11 desktop with a window manager, application launchers and screen capture."""

import os
import shutil
import signal
import subprocess
import tempfile
import time
from pathlib import Path

import numpy as np

CHROME = os.environ.get("CL_CHROME") or next(iter(sorted(Path.home().glob(".cache/ms-playwright/chromium-*/chrome-linux64/chrome"))[::-1]), None)
CHROME_FLAGS = [
    "--no-first-run", "--no-default-browser-check", "--disable-features=Translate,ChromeForTestingInfobar", "--disable-infobars", "--test-type",
    "--no-sandbox", "--start-maximized", "--disable-background-networking", "--disable-sync", "--password-store=basic", "--disable-component-update",
    "--disable-session-crash-bubble", "--noerrdialogs", "--disable-gpu", "--force-device-scale-factor=1",
]
APPS = ("chrome", "mousepad", "pcmanfm")


class Desktop:
    def __init__(self, number: int, size: tuple[int, int] = (1280, 720), tmp: Path | None = None):
        self.number = number
        self.size = size
        self.display = f":{number}"
        self.env = {**os.environ, "DISPLAY": self.display, "GTK_THEME": "Adwaita", "NO_AT_BRIDGE": "1", "DBUS_SESSION_BUS_ADDRESS": "disabled:"}
        self._procs: dict[str, subprocess.Popen] = {}
        self._tmp = tmp or Path(tempfile.mkdtemp(prefix=f"cl{number}_"))
        self._grabber = None

    def start(self) -> None:
        self.start_screen()
        self._procs["wm"] = subprocess.Popen(["openbox"], env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(0.5)
        if shutil.which("xsetroot"):
            subprocess.run(["xsetroot", "-solid", "#3b4252"], env=self.env, capture_output=True)

    def start_screen(self) -> None:
        self._procs["xvfb"] = subprocess.Popen(
            ["Xvfb", self.display, "-screen", "0", f"{self.size[0]}x{self.size[1]}x24", "-nolisten", "tcp", "-noreset"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(100):
            if subprocess.run(["xdpyinfo"], env=self.env, capture_output=True).returncode == 0:
                break
            time.sleep(0.1)
        else:
            raise RuntimeError("Xvfb did not start")

    def stop(self) -> None:
        self.kill_apps()
        for name in ("wm", "xvfb"):
            proc = self._procs.pop(name, None)
            if proc:
                proc.terminate()
                proc.wait(timeout=5)
        shutil.rmtree(self._tmp, ignore_errors=True)

    def kill_apps(self) -> None:
        for name in APPS:
            proc = self._procs.pop(name, None)
            if proc and proc.poll() is None:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()

    def launch_chrome(self, *what: str) -> None:
        profile = self._tmp / "profile"
        shutil.rmtree(profile, ignore_errors=True)
        self._procs["chrome"] = subprocess.Popen(
            [CHROME, f"--user-data-dir={profile}", *CHROME_FLAGS, *what], env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)

    def launch_mousepad(self, path: Path) -> None:
        self._procs["mousepad"] = subprocess.Popen(["mousepad", str(path)], env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)

    def launch_files(self, directory: Path) -> None:
        self._procs["pcmanfm"] = subprocess.Popen(["pcmanfm", "--no-desktop", str(directory)], env={**self.env, "LC_ALL": "C.UTF-8"}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)

    def windows(self) -> list[str]:
        out = subprocess.run(["wmctrl", "-l"], env=self.env, capture_output=True, text=True, errors="ignore").stdout
        return [line.split(None, 3)[3] if len(line.split(None, 3)) > 3 else "" for line in out.splitlines()]

    def wait_window(self, needle: str, timeout: float = 15.0) -> bool:
        end = time.time() + timeout
        while time.time() < end:
            if any(needle.lower() in title.lower() for title in self.windows()):
                return True
            time.sleep(0.1)
        return False

    def maximize(self, needle: str) -> None:
        subprocess.run(["wmctrl", "-r", needle, "-b", "add,maximized_vert,maximized_horz"], env=self.env, capture_output=True)

    def place(self, needle: str, x: int, y: int, width: int, height: int) -> None:
        for change in (("-b", "remove,maximized_vert,maximized_horz"), ("-e", f"0,{x},{y},{width},{height}")):
            subprocess.run(["wmctrl", "-r", needle, *change], env=self.env, capture_output=True)

    def window_titles(self) -> str:
        return " | ".join(self.windows())

    def grab(self) -> np.ndarray:
        import mss

        if self._grabber is None:
            self._grabber = mss.MSS(display=self.display)
        shot = self._grabber.grab(self._grabber.monitors[0])
        return np.frombuffer(shot.bgra, dtype=np.uint8).reshape(shot.height, shot.width, 4)[:, :, 2::-1]

    def close_grabber(self) -> None:
        if self._grabber is not None:
            self._grabber.close()
            self._grabber = None
