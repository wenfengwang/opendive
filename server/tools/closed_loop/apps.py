"""The applications tasks run in: what each one shows, how it is opened, and how its state is read."""

import json
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from .desktop import Desktop
from .world import SPECS, Snapshot, World

SID = "dev"
SMALL_PAGE = (900, 600)


class App:
    """What a screen of its own is opened for. `size` is the width and the height of that screen in pixels."""

    size = (1280, 720)


@dataclass(frozen=True)
class WebApp(App):
    """`data` is a folder with other contents for the web desktop, in place of static/world/data. Only isolated desktops use it."""

    page: str
    query: str = ""
    data: str | None = None


@dataclass(frozen=True)
class MadeApp(App):
    """An application that a model wrote (tools/made_apps), alone on the screen. `page` is its file on this machine, and `start` the state in which it opens, as JSON."""

    page: str
    start: str
    size: tuple[int, int] = App.size
    scale: float = 1.0


@dataclass(frozen=True)
class SmallPage(App):
    """A page of MiniWoB++, which judges itself, in a window as large as LiveStage opens it. `pages` is the folder with all of them on this machine.

    Its only episode takes `seconds`. It begins `before` seconds before the user has finished, or at once if nobody speaks. `covered` hides what the page asks for.
    """

    pages: str
    page: str
    seed: int
    seconds: float
    before: float | None = None
    covered: bool = False


@dataclass(frozen=True)
class EditorApp(App):
    content: str = ""


@dataclass(frozen=True)
class FilesApp(App):
    folders: tuple[str, ...]
    path: tuple[str, ...] = ()
    tree: tuple[tuple[str, tuple[str, ...]], ...] = ()
    files: tuple[str, ...] = ("notes.txt",)

    def listing(self, folder: str) -> tuple[str, ...]:
        """What the file manager shows in `folder` (the root is `fm`), in its order: folders first, then files, by code point."""
        if folder == "fm":
            return tuple(sorted(self.folders)) + tuple(sorted(self.files))
        return tuple(sorted(dict(self.tree).get(folder, ())))


@dataclass(frozen=True)
class Ubuntu(App):
    """A whole desktop with real applications, none of them open. `folders` of this machine can be read in it, each at its second path.

    With `for_training` it lacks VS Code, GIMP, VLC and Thunderbird.
    The recipe of `image` is the one with this name in desktops/images.
    """

    size = (1920, 1080)
    folders: tuple[tuple[str, str], ...] = ()
    for_training: bool = False
    image: str = "ubuntu"


@dataclass(frozen=True)
class Mac(App):
    """A Mac somewhere else. The input and output of the command `link` are a connection to what listens on `{port}` there, and on `port` it is the program in desktops/mac_program.

    `restore` is the command that gives the Mac back the state from before the first task, and ends once the program there can be reached again. Without one, only the files and settings of its user are put back.
    With `command_for_control`, command is pressed wherever somebody asks for control.
    """

    link: tuple[str, ...]
    port: int = 7070
    restore: tuple[str, ...] = ()
    command_for_control: bool = False
    size: tuple[int, int] = (1920, 1080)

    def to(self, port: int) -> list[str]:
        return [part.replace("{port}", str(port)) for part in self.link]


class AppObserver(threading.Thread):
    """Polls the state of a desktop application that has no page to report it, and records a snapshot whenever it changes."""

    def __init__(self, world: World, read):
        super().__init__(daemon=True)
        self.world, self.read = world, read
        self.stop = threading.Event()

    def run(self) -> None:
        last, looked = None, self.world.wall()
        while not self.stop.is_set():
            before, looked = looked, self.world.wall()
            state = self.read()
            if state != last:
                now = self.world.wall()
                self.world.record(SID, Snapshot(now, 0.0, state, {}, {}, now - before))
                last = state
            time.sleep(0.1)


def names(folder: Path) -> list[str]:
    """What is in `folder`. That is nothing once somebody has renamed or deleted it."""
    _, folders, files = next(os.walk(folder), ("", [], []))
    return sorted(folders + files)


def open_made(d: Desktop, world: World, app: MadeApp) -> None:
    """The page fills the screen, and its shortcuts are not taken by the browser because it opens as an application of its own."""
    size = [round(side / app.scale) for side in app.size]
    SPECS["made"] = {"size": size, "state": json.loads(app.start)}
    d.launch_chrome("--kiosk", f"--force-device-scale-factor={app.scale:g}", f"--app=http://127.0.0.1:{world.port}/static/made.html")
    end = time.time() + 25
    while not world.latest(SID):
        if time.time() > end:
            raise RuntimeError("the application did not open")
        time.sleep(0.1)


def open_small_page(d: Desktop, world: World, app: SmallPage) -> None:
    SPECS["miniwob"] = {"seed": app.seed, "seconds": app.seconds, "before": app.before, "covered": app.covered}
    d.launch_chrome(f"http://127.0.0.1:{world.port}/static/miniwob/{app.page}.html")
    end = time.time() + 25
    while not (snap := world.latest(SID)) or (snap.geom["iw"], snap.geom["ih"]) != SMALL_PAGE:
        if time.time() > end:
            raise RuntimeError("the page did not open")
        if snap:
            width, height = (side + snap.geom[outer] - snap.geom[inner] for side, outer, inner in zip(SMALL_PAGE, ("ow", "oh"), ("iw", "ih")))
            d.place("Chromium", (app.size[0] - width) // 2, (app.size[1] - height) // 2, width, height)
        time.sleep(0.3)


def open_app(d: Desktop, world: World, app: App, workdir: Path) -> AppObserver | None:
    if isinstance(app, SmallPage):
        open_small_page(d, world, app)
        return None
    if isinstance(app, MadeApp):
        open_made(d, world, app)
        return None
    if isinstance(app, WebApp):
        d.launch_chrome(f"http://127.0.0.1:{world.port}/static/{app.page}?{app.query}")
        end = time.time() + 25
        while time.time() < end:
            snap = world.latest(SID)
            if snap and snap.geom.get("iw", 0) >= 1200 and snap.geom.get("ih", 0) >= 600:
                break
            time.sleep(0.1)
        else:
            raise RuntimeError("page did not load")
        time.sleep(0.8)
        return None
    if isinstance(app, Ubuntu):
        observer = AppObserver(world, lambda: {"windows": d.windows()})
        observer.start()
        return observer
    if isinstance(app, FilesApp):
        root = workdir / "fm"
        for name in app.folders:
            (root / name).mkdir(parents=True)
        for name, children in app.tree:
            for child in children:
                (root / name / child).mkdir(parents=True)
        for name in app.files:
            (root / name).touch()
        d.launch_files(root)
        if not d.wait_window("fm", 20):
            raise RuntimeError("file manager did not start")
        d.maximize("fm")
        known = {"fm", *app.folders, *(c for _, children in app.tree for c in children)}

        def read_files() -> dict:
            titles = d.windows()
            title = next((t for t in titles if t in known), "")
            steps = ("fm",) + app.path
            target = steps[steps.index(title) + 1] if title in steps[:-1] else ""
            return {"title": title, "target": target, "root": names(root), "dialogs": sorted(t for t in titles if t and t not in known)}

        observer = AppObserver(world, read_files)
    else:
        path = workdir / "note.txt"
        path.write_text(app.content)
        d.launch_mousepad(path)
        if not d.wait_window("Mousepad", 20):
            raise RuntimeError("editor did not start")
        d.maximize("Mousepad")
        observer = AppObserver(world, lambda: {"content": path.read_text() if path.exists() else "", "modified": "*" in d.window_titles()})
    time.sleep(1.0)
    observer.start()
    time.sleep(0.4)
    return observer
