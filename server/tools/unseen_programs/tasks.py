"""Tasks in programs that no training has shown. A list says how the desktop looks when each begins, and what has to be different in the user's files and settings at the end."""

import json
import re
import subprocess
import time
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from closed_loop.apps import Ubuntu
from desktops.desktop import Desktop, in_time, podman
from desktops.episode import Agent, play
from desktops.voice import Clip
from ubuntu_tasks.desk import calm, copy_home

CODE = (Path(__file__).parent / "inside.py").read_text(encoding="utf-8")
# RawTherapee starts a thread for every core of the machine, and that is more than a desktop may have.
ENVIRONMENT = ("env", "OMP_NUM_THREADS=4")
# Xpad keeps running without a window, to close one of its notes is to hide it, and it writes down a change only a moment later.
NEVER_CLOSED = {"xpad"}
OPEN_SECONDS = 60.0
START_SECONDS = 2.0
CLOSE_SECONDS = 10.0
WRITE_SECONDS = 3.0
LOOKS_AVERAGE, LOOKS_MOST = 3.0, 24
SECONDS_APART = 0.3
PIXELS_APART = 1
NUMBERS_APART = 1e-4
Facts = dict[str, Any]

# What a program writes down about its windows and about what the user looked at last, which nobody means to change. EasyTAG names another encoding and GNOME another scheme for gedit whenever their settings are opened, and eog writes its colour in another way when it starts.
MEMORY = re.compile(r"""^(
    org\.gnome\.EasyTAG\ (preferences-page|id3v2-unicode-charset|scan-mode)
  | \.config/easytag/browser_path\.history:\ .*
  | \.config/gwenviewrc:\ (\[MainWindow.*|\[KFileDialog.*|\[Recent.*|\[FileDialogSize.*|\[ViewMainPage.*|\[General\]\ (SideBarPage|LastUsedVersion|LastTargetDir.*)|\[.*\].*Splitter.*)
  | \.config/kdeglobals:\ \[KFileDialog.*
  | org\.gtk\.(gtk4\.)?Settings\.FileChooser\ (location-mode|sidebar-width|sort-column|sort-order|window-position|window-size)
  | org\.gnome\.ControlCenter\ last-panel
  | org\.gnome\.desktop\.notifications\ application-children
  | org\.gnome\.eog\.view\ background-color
  | org\.gnome\.nautilus\.window-state\ .*
  | org\.gnome\.gedit\.preferences\.editor\ scheme
  | org\.soundconverter\ last-used-folder
  | io\.github\.celluloid-player\.Celluloid\.window-state\ (width|height|maximized|playlist-width|last-folder-uri)
  | \.config/lximage-qt/settings\.conf:\ (\[Window\]\ (LastWindow.*|Fixed.*|PrefSize)|\[General\]\ recentlyOpenedFiles)
  | \.config/mystiq/mystiq\.ini:\ \[(convertlist|mainwindow|addtaskwizard)\].*
  | \.config/kigrc:\ (\[(MainWindow|KFileDialog|Recent|FileDialogSize).*|(File|Name)\d+\[\$e\])
  | \.java/\.userPrefs/geogebra40/prefs\.xml:\ app_file_.*
  | .*\.ggb:\ (euclidianView\ (size|coordSystem)|gui\ window|gui\ perspectives\ .*\ panes\ .*)
  | \.config/RawTherapee/options:\ \[GUI\]\ (Window|Meow|DetailWindow|DirBrowser|Preferences|SaveAsDialog|ToolPanel|BrowserToolPanel|HistoryPanel)(Width|Height|X|Y|Maximized|Monitor|FullScreen)
  | \.config/RawTherapee/options:\ (\[GUI\]\ (ToolPanelsExpanded|LastPreviewScale)|\[Dialogs\]\ Last.*|\[Output\]\ LastSaveAsPath|\[File\ Browser\]\ RecentFolders|\[General\]\ StartupPath)
  | \.java/\.userPrefs/org/pdfsam/(modules/usage/.*|stage/.*|user/conf/.+/prefs\.xml:\ DEFAULT_PREFIX)
  | (.*/)?\.~lock\..*\#:\ .*
)$""", re.VERBOSE)


@dataclass(frozen=True)
class Task:
    """`row` is the task as the list has it. `folder` has the homes of the users, and what is in each home and in the settings when nobody does anything."""

    row: dict[str, Any]
    folder: Path
    app = Ubuntu(image="ubuntu-unseen")
    cue_delay = 0.0

    @property
    def id(self) -> str:
        return self.row["id"]

    @property
    def lang(self) -> str:
        return self.row["lang"]

    @property
    def utterance(self) -> str:
        return self.row["request"]

    @property
    def before(self) -> Facts:
        return json.loads((self.folder / "starts" / f"{self.row['start']}.json").read_text(encoding="utf-8"))

    def cues(self) -> tuple[()]:
        return ()


def load(path: Path) -> dict[str, Task]:
    return {row["id"]: Task(row, path.parent.resolve()) for row in map(json.loads, path.read_text(encoding="utf-8").splitlines())}


def inside(desktop: Desktop, command: str, /, **ask: Any) -> Any:
    """Runs a command of inside.py in the container of the desktop."""
    run = podman("exec", "-i", "--env", "DISPLAY=:1", desktop.name, "python3", "-I", "-c", CODE, command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    with in_time(run):
        out, err = run.communicate(json.dumps(ask).encode())
    if run.returncode:
        raise RuntimeError(f"{command} failed: {err.decode(errors='replace')[-800:]}")
    return json.loads(out)


def begin(desktop: Desktop, row: Mapping[str, Any], homes: Path) -> None:
    """Opens the program with the user's files, and presses the keys that the task starts with, such as the one that pauses a film."""
    for home in row["home"]:
        copy_home(desktop, homes / home)
    inside(desktop, "launch", command=[*ENVIRONMENT, *row["open"]])
    end = time.monotonic() + OPEN_SECONDS
    while not desktop.observe().state["windows"]:
        if time.monotonic() > end:
            raise TimeoutError("the program has opened no window")
        time.sleep(0.2)
    for keys in row["keys"]:
        time.sleep(START_SECONDS)
        desktop.act({"type": "computer.hotkey", "keys": keys})
    calm(desktop)
    if row["full"]:
        inside(desktop, "fill", seconds=OPEN_SECONDS)
        calm(desktop)


def end(desktop: Desktop, row: Mapping[str, Any]) -> Facts:
    """Closes the program, as some write down their settings only then, and says what there is."""
    calm(desktop)
    if row["program"] in NEVER_CLOSED:
        time.sleep(WRITE_SECONDS)
    else:
        inside(desktop, "close", seconds=CLOSE_SECONDS)
    return inside(desktop, "look")


def same(a: Any, b: Any, name: str) -> bool:
    if name.endswith(": looks") and a and b:
        apart = np.abs(np.subtract(*(np.frombuffer(bytes.fromhex(one), np.uint8).astype(int) for one in (a, b))))
        return bool(apart.mean() <= LOOKS_AVERAGE and apart.max() <= LOOKS_MOST)
    if name.endswith(": seconds") and a is not None and b is not None:
        return abs(a - b) <= SECONDS_APART
    if name.endswith(": size") and a and b:
        return max(abs(one - other) for one, other in zip(a, b)) <= PIXELS_APART
    if name == "org.gnome.desktop.interface color-scheme":
        return (a == "'prefer-dark'") == (b == "'prefer-dark'")
    if ".pp3: " in name and a != b:
        try:
            return abs(float(a) - float(b)) <= NUMBERS_APART
        except (TypeError, ValueError):
            return False
    return a == b


def differences(before: Facts, now: Facts) -> dict[str, list[Any]]:
    return {name: [before.get(name), now.get(name)] for name in sorted({*before, *now}) if not MEMORY.match(name) and not same(before.get(name), now.get(name), name)}


def heard(facts: Facts) -> Facts:
    """The same in small letters, as nobody hears capital letters in a request."""
    return json.loads(json.dumps(facts, ensure_ascii=False).casefold())


def judge(row: Mapping[str, Any], changed: Mapping[str, list[Any]]) -> dict[str, Any]:
    """Compares what is different with the way of doing the task that explains the most of it. Each way names everything that it changes, with the value at the end. What is `free` may change or not, such as the side bar that has the button."""
    counted = heard({name: now for name, (_, now) in changed.items() if not any(re.fullmatch(free, name) for free in row["free"])})
    def against(way: Facts) -> tuple[list[str], list[str]]:
        missing = [name for name, value in way.items() if name not in counted or not same(counted[name], value, name)]
        return missing, [name for name in counted if name not in way]
    missing, unasked = min(map(against, map(heard, row["ways"])), key=lambda found: len(found[0]) + len(found[1]))
    return {"success": not missing and not unasked, "missing": missing, "unasked": unasked}


def run(task: Task, agent: Agent, path: Path, *, clips: Mapping[str, Clip] | None = None, limit: float, pointer: bool = False) -> dict[str, Any]:
    """Runs one episode, logs it in `path`, and writes beside it what is different at the end, with the values before and after."""
    with Desktop(task.app, pointer=pointer) as desktop:
        begin(desktop, task.row, task.folder / "homes")
        play(task, desktop, agent, path, clips=clips, limit=limit)
        changed = differences(task.before, end(desktop, task.row))
    path.with_suffix(".changes.json").write_text(json.dumps(changed, ensure_ascii=False), encoding="utf-8")
    return judge(task.row, changed)
