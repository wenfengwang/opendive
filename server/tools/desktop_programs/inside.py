"""Runs inside the Ubuntu desktop, for eyes.py: says what the programs show and where, and what they have written down. One line of JSON for each line of JSON.

    {"ask": "launch", "command": [...]}    starts a program and does not wait for it
    {"ask": "look"}                        every window of a program that has been started here, with everything on it that can be used or read
    {"ask": "words", "words": "...", "n": 0}  where these words are in a text of the window in front, letter by letter from the first to the last, and the box of that text
    {"ask": "keep"}                        the settings and the files of the user, each value under a name of its own
    {"ask": "usual"}                       what the settings are that nobody has changed
    {"ask": "noise", "names": [...]}       which of these names of values belong to what programs write down by themselves
    {"ask": "start", "at": "/tmp/start"}   remembers the files and the settings as they are now, in this folder
    {"ask": "again", "at": "/tmp/start"}   ends all programs and brings back what `start` has remembered there
    {"ask": "close"}                       asks every window to close, as its own button does
    {"ask": "fill"}                        makes the window in front as large as the screen
    {"ask": "put", "box": [x, y, w, h]}    gives the window in front this place and size
    {"ask": "hide"}                        hides the window in front, as its own button does

Positions come from the accessibility interface that screen readers use. Whatever ran before this program belongs to the desktop and is left out.
"""

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import traceback
from pathlib import Path

import gi

gi.require_version("Atspi", "2.0")
from gi.repository import Atspi, GLib  # noqa: E402
from kept import keep, noise, usual  # noqa: E402

HOME, START = Path("/home/user"), "/tmp/start"
LIMIT_SECONDS, TRIES = 45, 3
FAR, MOST, DEEPEST = -100000, 400, 90
STATES = {"shown": Atspi.StateType.SHOWING, "visible": Atspi.StateType.VISIBLE, "on": Atspi.StateType.SENSITIVE, "checked": Atspi.StateType.CHECKED, "pressed": Atspi.StateType.PRESSED, "selected": Atspi.StateType.SELECTED, "focused": Atspi.StateType.FOCUSED,
          "expanded": Atspi.StateType.EXPANDED, "active": Atspi.StateType.ACTIVE, "modal": Atspi.StateType.MODAL, "writable": Atspi.StateType.EDITABLE, "checkable": Atspi.StateType.CHECKABLE, "partly": Atspi.StateType.INDETERMINATE}
SAID = ("on", "checked", "pressed", "selected", "focused", "expanded", "writable", "checkable", "partly")
# What a window is made of, apart from the boxes that only arrange it.
THINGS = {"push button", "toggle button", "check box", "radio button", "text", "entry", "password text", "spin button", "combo box", "page tab", "table cell", "list item", "tree item", "menu", "menu item", "check menu item",
          "radio menu item", "icon", "label", "link", "slider", "color chooser", "drawing area", "table column header", "column header", "canvas", "image", "switch", "calendar", "document frame", "document text", "paragraph", "heading", "button",
          "push button menu", "static", "tool tip", "progress bar", "dial", "level bar"}
MENUS = {"menu", "popup menu", "menu bar"}
# Icons that are letters of a font of their own.
GLYPHS = re.compile("[\ue000-\uf8ff]")
WRITTEN = {"text", "entry", "password text", "spin button", "document text", "paragraph", "combo box"}
NUMBERS = {"slider", "spin button", "dial", "progress bar", "level bar", "scroll bar"}
WINDOWS = {"frame", "dialog", "alert", "window", "popup menu", "menu", "file chooser", "color chooser", "font chooser", "tool tip", "list box", "list", "panel", "combo box"}
known: set[int] = set()
shared: dict = {}


def alive(node):
    try:
        return node is not None and bool(node.get_role_name()) and node.get_state_set() is not None
    except GLib.Error:
        return False


def kids(node, most=MOST):
    out = []
    try:
        for i in range(min(node.get_child_count(), most)):
            child = node.get_child_at_index(i)
            if alive(child):
                out.append(child)
    except GLib.Error:
        pass
    return out


def states(node):
    held = node.get_state_set()
    return {name for name, state in STATES.items() if held.contains(state)}


def box(node):
    try:
        r = Atspi.Component.get_extents(node, Atspi.CoordType.SCREEN)
    except GLib.Error:
        return None
    return None if r.x < FAR or r.width <= 1 or r.height <= 1 else [r.x, r.y, r.x + r.width, r.y + r.height]


def common(a, b):
    out = [max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])]
    return out if out[0] < out[2] and out[1] < out[3] else None


def words(node, most=2000):
    try:
        return Atspi.Text.get_text(node, 0, min(Atspi.Text.get_character_count(node), most))
    except GLib.Error:
        return None


def number(node):
    try:
        return round(Atspi.Value.get_current_value(node), 6)
    except GLib.Error:
        return None


def bare(name):
    return " ".join(GLYPHS.sub(" ", name).split()) if name else ""


def called(node):
    """Its own name, or the words that belong to it."""
    if name := bare(node.get_name()):
        return name
    try:
        for relation in node.get_relation_set():
            if relation.get_relation_type() == Atspi.RelationType.LABELLED_BY:
                return bare(" ".join(relation.get_target(i).get_name() or "" for i in range(relation.get_n_targets())))
    except GLib.Error:
        pass
    return ""


def things(node, clip, out, under=(), layer=0, depth=0):
    """Everything on a window that a person could use or read, with the part of its box that is not cut off.

    `layer` counts the menus and bubbles that are open one above the other, and the window itself has layer 0.
    """
    for child in kids(node):
        try:
            role, held = child.get_role_name(), states(child)
            if role in ("separator", "scroll bar"):
                continue
            whole, name = box(child), bare(child.get_name())
            away = "shown" not in held
            if away and "visible" in held and whole and (role == "menu" or role.endswith("menu item")) and any(common(whole, one) == whole and one[2] - one[0] - (whole[2] - whole[0]) < 9 for one in shared["popups"]):
                away = False
            # Qt says neither that the choices of a combo box are shown nor that they lie above the window.
            lifted = role == "list item" and whole is not None and next((one for one in shared["popups"] if one[0] <= whole[0] and one[1] <= whole[1] and whole[3] <= one[3]), None)
            if lifted:
                whole, away = common(whole, lifted), False
            # What has to be scrolled into view is not shown either. What is hidden for another reason has its place where something else is.
            if away and (role in MENUS or role.endswith("menu item") or "visible" not in held or clip is None or whole and common(whole, clip)):
                continue
            if away and whole is None and not any("shown" in states(one) for one in kids(child, 8)):
                continue
            if role in MENUS and whole is None and node.get_role_name() == "combo box" and "expanded" not in states(node):
                continue
            # The entries of a menu that has been closed go on saying that they are shown.
            if shared["strict"] and layer and whole and (role == "menu" or role.endswith("menu item")) and not any(common(whole, one) == whole for one in shared["popups"]):
                continue
            menu, bubble = role in MENUS, whole is not None and "modal" in held and role not in WINDOWS - {"panel"}
            seen = None if away else whole and (whole if menu or bubble or lifted or clip is None else common(whole, clip))
            above = layer + (bubble or menu and role != "menu bar")
            if role in THINGS and whole:
                one = {"role": role, "name": called(child), "box": whole, "under": [*under], "layer": layer + bool(lifted), **{k: True for k in SAID if k in held}}
                if about := child.get_description():
                    one["about"] = about
                if seen != whole:
                    one["seen"] = seen
                    one["clip"] = clip
                if role in WRITTEN and (text := words(child)) is not None:
                    one["text"] = text
                if role in NUMBERS:
                    one["value"] = number(child)
                out.append(one)
            if depth < DEEPEST:
                # The page of a tab is below the tab, although it lies beside it.
                deeper = None if menu else clip if whole is None or seen is None or role == "page tab" else seen
                things(child, deeper, out, (*under, name) if name and role not in ("label", "table cell") else under, above, depth + 1)
        except GLib.Error:
            continue
    return out


def beside(item, items):
    """The words next to a thing that has no name: those on its left, then on its right, then above it."""
    left, top, right, bottom = item["box"]
    labels = [i for i in items if i["role"] in ("label", "static") and i["name"].strip() and len(i["name"]) < 80 and i["layer"] == item["layer"] and i.get("seen", 1)]
    row = [i for i in labels if min(bottom, i["box"][3]) - max(top, i["box"][1]) > 0.5 * min(bottom - top, i["box"][3] - i["box"][1])]
    before = [(left - i["box"][2], i["name"]) for i in row if -4 <= left - i["box"][2] < 500]
    after = [(i["box"][0] - right, i["name"]) for i in row if -4 <= i["box"][0] - right < 60]
    inside = [(0, i["name"]) for i in labels if left <= i["box"][0] and i["box"][2] <= right and top <= i["box"][1] and i["box"][3] <= bottom]
    above = [(top - i["box"][3], i["name"]) for i in labels if -4 <= top - i["box"][3] < 40 and min(right, i["box"][2]) - max(left, i["box"][0]) > 0]
    for some in (inside, before if item["role"] in WRITTEN | NUMBERS | {"combo box", "toggle button", "switch"} else after, after, before, above):
        if some:
            return min(some)[1]
    return ""


def popups():
    """The boxes of the menus that are open, as the window system knows them. GTK 2 never says that a menu item is shown, and Qt leaves its right-click menus out."""
    from Xlib import X, display

    if "x" not in shared:
        shared["x"] = display.Display()
    screen = shared["x"]
    own, out = screen.intern_atom("_NET_WM_PID"), []
    for window in screen.screen().root.query_tree().children:
        try:
            held = window.get_attributes()
            if held.override_redirect and held.map_state == X.IsViewable:
                pid, r = window.get_full_property(own, X.AnyPropertyType), window.get_geometry()
                if pid and pid.value[0] not in known and min(r.width, r.height) > 12:
                    out.append([r.x, r.y, r.x + r.width, r.y + r.height])
        except Exception:
            continue
    return out


def dialogs():
    """The boxes of the small windows that belong to another one, for those that the accessibility interface does not know."""
    from Xlib import X

    screen = shared["x"]
    root, atom = screen.screen().root, screen.intern_atom
    out = []
    for number in (root.get_full_property(atom("_NET_CLIENT_LIST_STACKING"), X.AnyPropertyType) or type("", (), {"value": ()})).value:
        try:
            window = screen.create_resource_object("window", number)
            kind, pid = (window.get_full_property(atom(name), X.AnyPropertyType) for name in ("_NET_WM_WINDOW_TYPE", "_NET_WM_PID"))
            if kind and kind.value[0] == atom("_NET_WM_WINDOW_TYPE_DIALOG") and pid and pid.value[0] not in known:
                r, at, edge = window.get_geometry(), window.translate_coords(root, 0, 0), window.get_full_property(atom("_GTK_FRAME_EXTENTS"), X.AnyPropertyType)
                left, right, top, bottom = edge.value if edge else (0, 0, 0, 0)
                out.append([left - at.x, top - at.y, r.width - right - at.x, r.height - bottom - at.y])
        except Exception:
            continue
    return out


def letters(ask):
    """The boxes of the first and the last letter of the n-th place where these words are written in the windows that are active."""
    wanted, left = ask["words"], ask.get("n", 0)

    def search(node, clip, depth=0):
        nonlocal left
        for child in kids(node):
            try:
                whole = box(child)
                if "shown" not in states(child):
                    continue
                inside = whole and (common(whole, clip) if clip else whole)
                if child.get_role_name() in WRITTEN and (text := words(child, 200_000)) and wanted in text:
                    at = -1
                    while (at := text.find(wanted, at + 1)) >= 0:
                        if not left:
                            # A picture inside a text is counted as a letter, but it is missing in what the whole text says.
                            at = next((n for n in range(at, at + 300) if Atspi.Text.get_text(child, n, n + len(wanted)) == wanted), at)
                            first, last = (Atspi.Text.get_character_extents(child, n, Atspi.CoordType.SCREEN) for n in (at, at + len(wanted) - 1))
                            # Kate knows where a letter is and how wide, but not how high.
                            high = lambda one: one.height or 2 * one.width
                            return {"first": [first.x, first.y, first.x + first.width, first.y + high(first)], "last": [last.x, last.y, last.x + last.width, last.y + high(last)], "clip": inside or whole}
                        left -= 1
                if depth < DEEPEST and (found := search(child, inside or clip, depth + 1)):
                    return found
            except GLib.Error:
                continue
        return None

    for app in programs():
        for window in reversed(kids(app)):
            if "active" in states(window) and (found := search(window, box(window))):
                return {"place": found}
    return {"place": None}


def programs():
    desktop = Atspi.get_desktop(0)
    desktop.clear_cache()
    out = []
    for app in kids(desktop):
        try:
            if app.get_process_id() not in known:
                app.clear_cache()
                out.append(app)
        except GLib.Error:
            continue
    return out


def look(ask):
    context = GLib.MainContext.default()
    while context.pending():
        context.iteration(False)
    out, shared["popups"] = [], popups()
    for app in programs():
        shared["strict"] = app.get_toolkit_name() == "Gecko"
        for window in kids(app):
            held, where = states(window), box(window)
            if "shown" in held and where:
                own = things(window, None if window.get_role_name() in MENUS else where, [])
                for item in own:
                    if not item["name"] and item["role"] not in ("label", "static") and (near := beside(item, own)):
                        item["near"] = near
                out.append({"app": app.get_name(), "role": window.get_role_name(), "title": window.get_name() or "", "box": where, "active": "active" in held, "modal": "modal" in held, "items": own})
    return {"windows": out, "popups": shared["popups"], "dialogs": dialogs(), "running": len(ours()), "t": time.monotonic()}


def tree(ask):
    """Every node as it is, for whoever writes these programs."""

    def show(node, depth):
        r = box(node)
        lines.append(f"{'  ' * depth}{node.get_role_name()} | {node.get_name()!r} | {r} | {' '.join(sorted(states(node)))}")
        if depth < DEEPEST:
            for child in kids(node, 60):
                show(child, depth + 1)

    lines = []
    for app in programs():
        show(app, 0)
    return {"lines": lines}


def processes():
    return {int(name) for name in os.listdir("/proc") if name.isdigit()}


def ours():
    """The programs that have been started here, and what they have started, without this one."""
    me = {os.getpid(), os.getppid()}
    out = []
    for pid in processes() - known - me:
        try:
            if Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()[0] != "Z":
                out.append(pid)
        except OSError:
            continue
    return out


def launch(ask):
    subprocess.Popen(ask["command"], cwd=HOME, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    return {}


def start(ask):
    at = Path(ask.get("at", START))
    shutil.rmtree(at, ignore_errors=True)
    shutil.copytree(HOME, at / "home", symlinks=True, ignore_dangling_symlinks=True, ignore=shutil.ignore_patterns(".cache", "lock", ".parentlock", "Singleton*"))
    (at / "settings").write_bytes(subprocess.run(["dconf", "dump", "/"], capture_output=True, check=True).stdout)
    return {}


def end_all():
    for _ in range(20):
        some = ours()
        if not some:
            return
        for pid in some:
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
        time.sleep(0.1)


def again(ask):
    at = Path(ask.get("at", START))
    end_all()
    # The first keep the calendars in memory and would write the old ones again. The other opens no window once its files are gone. D-Bus starts them anew.
    subprocess.run(["pkill", "-KILL", "^(evolution-|nautilus)"])
    for path in HOME.iterdir():
        if path.name == ".config":
            for one in path.iterdir():
                if one.name not in ("dconf", "pulse", "ibus"):
                    shutil.rmtree(one) if one.is_dir() and not one.is_symlink() else one.unlink()
        else:
            shutil.rmtree(path) if path.is_dir() and not path.is_symlink() else path.unlink()
    held = shutil.ignore_patterns("dconf", "pulse", "ibus")
    shutil.copytree(at / "home", HOME, symlinks=True, ignore=lambda folder, names: held(folder, names) if folder.endswith("/.config") else set(), dirs_exist_ok=True, ignore_dangling_symlinks=True)
    subprocess.run(["dconf", "reset", "-f", "/"], check=True)
    subprocess.run(["dconf", "load", "/"], input=(at / "settings").read_bytes(), check=True)
    end_all()
    return {}


def close(ask):
    """Returns the titles of the windows that are still there after a while."""
    from Xlib import X, display, protocol

    screen = display.Display()
    root, listed = screen.screen().root, screen.intern_atom("_NET_CLIENT_LIST")
    own = screen.intern_atom("_NET_WM_PID")
    def windows():
        out = []
        for number in (root.get_full_property(listed, X.AnyPropertyType) or type("", (), {"value": ()})).value:
            window = screen.create_resource_object("window", number)
            try:
                pid = window.get_full_property(own, X.AnyPropertyType)
                if pid and pid.value[0] not in known:
                    out.append(window)
            except Exception:
                continue
        return out
    end = time.monotonic() + ask.get("seconds", 4)
    for window in reversed(windows()):
        root.send_event(protocol.event.ClientMessage(window=window, client_type=screen.intern_atom("_NET_CLOSE_WINDOW"), data=(32, [X.CurrentTime, 2, 0, 0, 0])), event_mask=X.SubstructureRedirectMask | X.SubstructureNotifyMask)
        screen.sync()
        time.sleep(0.3)
    while windows() and time.monotonic() < end:
        time.sleep(0.1)
    time.sleep(0.5)
    return {"left": len(windows())}


def fill(ask):
    """Makes the window in front as large as the screen."""
    subprocess.run(["wmctrl", "-r", ":ACTIVE:", "-b", "add,maximized_vert,maximized_horz"], check=True)
    time.sleep(0.3)
    return {}


def put(ask):
    subprocess.run(["wmctrl", "-r", ":ACTIVE:", "-b", "remove,maximized_vert,maximized_horz"], check=True)
    time.sleep(0.2)
    subprocess.run(["wmctrl", "-r", ":ACTIVE:", "-e", "0," + ",".join(map(str, ask["box"]))], check=True)
    time.sleep(0.3)
    return {}


def hide(ask):
    from Xlib import X, display, protocol

    screen = display.Display()
    root = screen.screen().root
    window = screen.create_resource_object("window", root.get_full_property(screen.intern_atom("_NET_ACTIVE_WINDOW"), X.AnyPropertyType).value[0])
    root.send_event(protocol.event.ClientMessage(window=window, client_type=screen.intern_atom("WM_CHANGE_STATE"), data=(32, [3, 0, 0, 0, 0])), event_mask=X.SubstructureRedirectMask | X.SubstructureNotifyMask)
    screen.sync()
    time.sleep(0.6)
    return {}


def answer(ask):
    for left in reversed(range(TRIES)):
        try:
            return {"look": look, "words": letters, "tree": tree, "launch": launch, "keep": keep, "noise": noise, "usual": usual, "start": start, "again": again, "close": close, "fill": fill, "put": put, "hide": hide}[ask["ask"]](ask)
        except Exception as problem:
            if not left:
                return {"error": f"{type(problem).__name__}: {problem}", "trace": traceback.format_exc()[-1500:]}
            time.sleep(0.15)


def main():
    Atspi.init()
    # The first question starts the programs behind the accessibility interface, which belong to the desktop too.
    kids(Atspi.get_desktop(0))
    subprocess.run(["dconf", "write", "/org/opendive/ready", "true"], check=True)
    subprocess.run(["dconf", "reset", "/org/opendive/ready"], check=True)
    time.sleep(1.0)
    known.update(processes())
    for line in sys.stdin:
        signal.alarm(LIMIT_SECONDS)
        print(json.dumps(answer(json.loads(line)), ensure_ascii=False), flush=True)
        signal.alarm(0)


if __name__ == "__main__":
    main()
