"""Runs inside the Ubuntu desktop, for dock.py: python3 -I -c SOURCE COMMAND [JSON]. Writes one line of JSON.

    programs     what each program of the list of all programs is called there, by the name of its desktop file
    put [...]    gives the dock these programs, from the top to the bottom, and waits until they are there
    icons        what the dock shows from the top to the bottom: which program, its box, and whether that is its own place
"""

import json
import sys
import time

import gi

gi.require_version("Atspi", "2.0")
from gi.repository import Atspi, Gio, GLib  # noqa: E402

DEEPEST = 12
LIMIT_SECONDS, STILL_SECONDS = 10.0, 0.1
# These are always there: the first below all programs, the second at the bottom of the screen.
TRASH, EVERY = "Trash", "Show Applications"
settings = Gio.Settings.new("org.gnome.shell")


def buttons(node, role, depth=0):
    if node.get_role_name() == role and node.get_state_set().contains(Atspi.StateType.SHOWING):
        yield node
    elif depth < DEEPEST:
        for n in range(node.get_child_count()):
            if child := node.get_child_at_index(n):
                yield from buttons(child, role, depth + 1)


def box(node):
    r = Atspi.Component.get_extents(node, Atspi.CoordType.SCREEN)
    return [r.x, r.y, r.x + r.width, r.y + r.height]


def icons():
    """All icons, also those that lie below the end of the dock, and where that is. While an icon comes or goes, parts of the dock may be gone before they have been read."""
    end = time.monotonic() + LIMIT_SECONDS
    while True:
        try:
            return look()
        except (GLib.Error, StopIteration):
            if time.monotonic() > end:
                raise
            time.sleep(STILL_SECONDS)


def look():
    desktop, installed = Atspi.get_desktop(0), {}
    shell = next(app for n in range(desktop.get_child_count()) if (app := desktop.get_child_at_index(n)) and app.get_name() == "gnome-shell")
    shell.clear_cache()
    for info in Gio.AppInfo.get_all():
        installed.setdefault(info.get_name(), []).append(info.get_id())
    own, out = settings.get_strv("favorite-apps"), []
    every = next(one for one in buttons(shell, "toggle button") if one.get_name() == EVERY)
    for one in buttons(every.get_parent().get_parent(), "push button"):
        if name := one.get_name():
            some = installed.get(name, [])
            mine = next((program for program in own if program in some), None)
            if mine:
                own.remove(mine)
            out.append([mine or (some[0] if len(some) == 1 else name), box(one), bool(mine) or name == TRASH])
    return out, box(every)[1]


def put(order):
    # If many change at once, the shell mixes them up. So the dock is empty in between.
    for some in ([], order):
        settings.set_strv("favorite-apps", some)
        Gio.Settings.sync()
        end, last = time.monotonic() + LIMIT_SECONDS, None
        while (now := icons()[0]) != last or [program for program, _, own in now if own] != [*some, TRASH]:
            if time.monotonic() > end:
                raise SystemExit(f"the dock shows {[program for program, *_ in now]} and not {some}")
            last = now
            time.sleep(STILL_SECONDS)


def main():
    command, *more = sys.argv[1:]
    if command == "programs":
        out = {info.get_id(): info.get_name() for info in Gio.AppInfo.get_all() if info.should_show()}
    elif command == "put":
        out = put(json.loads(*more))
    else:
        shown, end = icons()
        out = [one for one in shown if one[1][3] <= end]
    print(json.dumps(out))


main()
