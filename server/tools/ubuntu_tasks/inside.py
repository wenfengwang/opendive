"""Runs inside the Ubuntu desktop, for desk.py: python3 -I inside.py <command>, with JSON on the standard input and output. Tasks in LibreOffice also run on a Mac, in the Python 3.8 that LibreOffice brings there.

    prepare   puts things into the trash and the bookmarks, sets what the task wants set, tells the web browser what it remembers, and lets LibreOffice be asked from outside
    launch    starts a program and does not wait for it
    browse    waits for the web browser and shows a page in it, also one that it does not take when it is started
    office    waits for a file to be open in LibreOffice, and shows a sheet, a page or a slide of it
    trail     all files, the trash, the bookmarks, what has a star, and what can be undone and redone in LibreOffice
    look      the same files, and if that is asked for the settings of the computer or of the web browser, what this browser remembers, and a copy of what is open in LibreOffice as it would be saved now. It takes the keyboard away from LibreOffice, and ends the web browser
    undo      undoes the last thing in a file, if there is one, and then looks at this file
    watch     writes down the files, the trash, the bookmarks, the stars and maybe the settings or the bookmarks of the web browser whenever they have changed, until the desktop is gone
    seen      what `watch` has written down, and since when it had been like that
"""

import base64
import configparser
import hashlib
import itertools
import json
import os
import re
import shutil
import signal
import sqlite3
import subprocess
import sys
import time
import urllib.parse
import urllib.request
import uuid
import zipfile
from contextlib import closing
from pathlib import Path

import uno
from com.sun.star.beans import PropertyValue
from com.sun.star.connection import NoConnectException

try:
    from gi.repository import Gio
except ImportError:
    Gio = None

HOME = Path.home()
FOLDERS = ("Desktop", "Documents", "Downloads", "Music", "Pictures", "Public", "Templates", "Videos")
MARKS = HOME / ".config/gtk-3.0/bookmarks"
STARS = HOME / ".local/share/nautilus/tags/meta.db"
PIPE = "opendive-tasks"
PROFILE = HOME / ("Library/Application Support/LibreOffice" if sys.platform == "darwin" else ".config/libreoffice") / "4/user/registrymodifications.xcu"
OPEN_TO_US = f'<item oor:path="/org.openoffice.Setup/Office"><prop oor:name="ooSetupConnectionURL" oor:op="fuse"><value>pipe,name={PIPE};urp</value></prop></item>'
# How a copy is saved, for each kind of file. The one for slides is the same as in office.py.
COPIES = {"xlsx": ("xlsx", "Calc MS Excel 2007 XML"), "docx": ("docx", "MS Word 2007 XML"), "pptx": ("odp", "impress8")}
# What LibreOffice puts next to a file while it is open or being saved, and what a Mac notes about a folder.
PASSING = re.compile(r"\.~lock\.|lu\w+\.tmp$|\.DS_Store$|\.localized$")
# In the home folder, but not of the user.
OF_THE_SYSTEM = ("snap", "Library")
PLAIN = (".txt", ".csv", ".log", ".sh")
# Longer texts count as a whole.
SHORT_TEXT = 20_000
ALERTS = HOME / ".local/share/sounds/__custom"
WAIT_SECONDS = 40.0
BROWSER = HOME / ".config/google-chrome"
ANSWERS = "http://127.0.0.1:1337/json"
# What the web browser keeps for the whole computer and not for one person.
OF_THE_COMPUTER = ("performance_tuning.", "background_mode.", "hardware_acceleration_mode.", "browser.hovercard.", "settings.a11y.overscroll_history_navigation")
WEB_ROOTS = {"bookmark_bar": "Bookmarks bar", "other": "Other bookmarks"}
# The web browser counts microseconds from the year 1601.
BEFORE_1970 = 11_644_473_600
# A link, from its beginning to its end.
FOLLOWED = 0x30000000
SEEN = Path("/tmp/seen.jsonl")
WATCH_SECONDS = 0.3


def prepare(ask):
    text = PROFILE.read_text(encoding="utf-8")
    PROFILE.write_text(text.replace("</oor:items>", f"{OPEN_TO_US}\n</oor:items>"), encoding="utf-8")
    for name in ask.get("trash", ()):
        subprocess.run(["gio", "trash", str(HOME / name)], check=True)
    for name, value in ask.get("settings", {}).items():
        if name.startswith("sort "):
            sort(name.removeprefix("sort "), value)
        elif name == "sound volume":
            subprocess.run(["pactl", "set-sink-volume", "@DEFAULT_SINK@", value], check=True)
        elif name == "alert sound":
            ring(value)
        else:
            subprocess.run(["gsettings", "set", *name.split(" "), value], check=True)
    for name, value in ask.get("preferences", {}).items():
        path = preferences_of(name)
        whole = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        *above, last = name.split(".")
        part = whole
        for one in above:
            part = part.setdefault(one, {})
        part[last] = value
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(whole), encoding="utf-8")
    if ask.get("bookmarks"):
        MARKS.parent.mkdir(parents=True, exist_ok=True)
        MARKS.write_text("".join(f"{(HOME / name).as_uri()}\n" for name in ask["bookmarks"]), encoding="utf-8")
    if ask.get("web"):
        remember(ask["web"])
    return {}


def remember(web):
    """Gives the web browser its bookmarks, its history and its list of downloads. The file for the last two is one that it makes itself."""
    when = lambda minutes: int((time.time() - 60 * minutes + BEFORE_1970) * 1e6)
    number = itertools.count(1)
    node = lambda name, there: {"id": str(next(number)), "name": name, "date_added": str(when(60 * 24 * 30))} | ({"type": "url", "url": there} if isinstance(there, str) else {"type": "folder", "children": [node(*one) for one in there]})
    trees = dict(web["bookmarks"])
    (BROWSER / "Default").mkdir(parents=True, exist_ok=True)
    (BROWSER / "Default/Bookmarks").write_text(json.dumps({"version": 1, "roots": {key: node(name, trees.get(name, [])) for key, name in (*WEB_ROOTS.items(), ("synced", "Mobile bookmarks"))}}), encoding="utf-8")
    fresh = Path("/tmp/fresh")
    first = subprocess.Popen(["/usr/bin/google-chrome", "--headless=new", f"--user-data-dir={fresh}", "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    end = time.monotonic() + WAIT_SECONDS
    while not (fresh / "Default/History").exists() and time.monotonic() < end:
        time.sleep(0.1)
    time.sleep(1)
    os.killpg(first.pid, signal.SIGTERM)
    first.wait()
    shutil.move(fresh / "Default/History", BROWSER / "Default/History")
    shutil.rmtree(fresh, ignore_errors=True)
    with closing(sqlite3.connect(BROWSER / "Default/History")) as db, db:
        urls = {url: n for n, url in enumerate(dict.fromkeys(url for _, _, url in web["visits"]), 1)}
        for url, n in urls.items():
            some = [(minutes, title) for minutes, title, other in web["visits"] if other == url]
            db.execute("INSERT INTO urls (id, url, title, visit_count, last_visit_time) VALUES (?, ?, ?, ?, ?)", (n, url, some[0][1], len(some), when(min(some)[0])))
        db.executemany("INSERT INTO visits (url, visit_time, from_visit, transition, visit_duration) VALUES (?, ?, 0, ?, 60000000)", [(urls[url], when(minutes), FOLLOWED) for minutes, _, url in sorted(web["visits"], reverse=True)])
        for n, (minutes, name, url) in enumerate(web["downloads"], 1):
            path = HOME / "Downloads" / name
            size = path.stat().st_size if path.exists() else 250_000 + 37_000 * n
            row = {"id": n, "guid": str(uuid.uuid4()).upper(), "current_path": str(path), "target_path": str(path), "start_time": when(minutes), "end_time": when(minutes), "received_bytes": size, "total_bytes": size, "state": 1, "site_url": url, "tab_url": url, "referrer": url}
            row = {column: row.get(column, 0 if kind == "INTEGER" else "") for _, column, kind, *_ in db.execute("PRAGMA table_info(downloads)")}
            db.execute(f"INSERT INTO downloads ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", [*row.values()])
            db.execute("INSERT INTO downloads_url_chains VALUES (?, 0, ?)", (n, f"{url.rstrip('/')}/{urllib.parse.quote(name)}"))


def launch(ask):
    subprocess.Popen(ask["command"], cwd=HOME, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    return {}


def browse(ask):
    end = time.monotonic() + WAIT_SECONDS
    tabs = []
    while not tabs:
        try:
            tabs = [tab["id"] for tab in json.load(urllib.request.urlopen(f"{ANSWERS}/list")) if tab["type"] == "page"]
        except OSError:
            if time.monotonic() > end:
                raise
        time.sleep(0.2)
    urllib.request.urlopen(urllib.request.Request(f"{ANSWERS}/new?{ask['page']}", method="PUT"))
    for tab in tabs:
        urllib.request.urlopen(f"{ANSWERS}/close/{tab}")
    return {}


def desktop():
    """LibreOffice as it runs on the screen, or None."""
    local = uno.getComponentContext()
    resolver = local.ServiceManager.createInstanceWithContext("com.sun.star.bridge.UnoUrlResolver", local)
    try:
        context = resolver.resolve(f"uno:pipe,name={PIPE};urp;StarOffice.ComponentContext")
    except NoConnectException:
        return None
    return context.ServiceManager.createInstanceWithContext("com.sun.star.frame.Desktop", context)


def documents(running):
    """The open files by their path below the home folder."""
    out = {}
    parts = running.Components.createEnumeration() if running else None
    while parts and parts.hasMoreElements():
        part = parts.nextElement()
        path = Path(urllib.parse.unquote(urllib.parse.urlparse(part.URL).path)) if getattr(part, "URL", "") else None
        if path and HOME in path.parents:
            out[str(path.relative_to(HOME))] = part
    return out


def office(ask):
    end = time.monotonic() + WAIT_SECONDS
    while not (doc := documents(desktop()).get(ask["file"])) or not doc.CurrentController or not doc.CurrentController.Frame.ContainerWindow.isVisible():
        if time.monotonic() > end:
            raise TimeoutError(f"{ask['file']} did not open")
        time.sleep(0.2)
    view, at = doc.CurrentController, ask.get("at", {})
    if "sheet" in at:
        sheet = doc.Sheets.getByName(at["sheet"])
        view.setActiveSheet(sheet)
        cells = sheet.getCellRangeByName(at.get("cells", "A1"))
        view.select(cells)
        if cells.Rows.Count == cells.Columns.Count == 1:
            # A click only moves the cursor. As long as a single cell is marked, a search moves the cursor and leaves the mark behind.
            view.select(doc.createInstance("com.sun.star.sheet.SheetCellRanges"))
        view.setFirstVisibleRow(at.get("row", 0))
        view.setFirstVisibleColumn(at.get("column", 0))
    elif "slide" in at:
        page = doc.DrawPages[at["slide"]]
        view.setCurrentPage(page)
        if "shape" in at:
            view.select(page[at["shape"]])
    elif "paragraphs" in at:
        blocks = [block for n, block in enumerate(doc.Text) if n in at["paragraphs"]]
        cursor = view.ViewCursor
        cursor.gotoRange(blocks[0].Start, False)
        if "words" in at:
            cursor.goRight(blocks[0].String.index(at["words"]), False)
            cursor.goRight(len(at["words"]), True)
        elif at.get("select"):
            cursor.gotoRange(blocks[-1].End, True)
    elif "table" in at:
        view.ViewCursor.gotoRange(doc.TextTables.getByIndex(at["table"]).getCellByName(at["cells"]).Text.Start, False)
    return {}


def told(name, data):
    """The lines of a short text, and of everything else what tells whether it is still the same."""
    if (name.endswith(PLAIN) or "." not in name) and len(data) < SHORT_TEXT:
        try:
            # The text editor ends the last line when it saves.
            return {"text": data.decode().rstrip("\n").split("\n")}
        except UnicodeDecodeError:
            pass
    return hashlib.sha256(data).hexdigest()[:16]


def inside_zip(path):
    with zipfile.ZipFile(path) as z:
        return {i.filename: told(Path(i.filename).name, z.read(i)) for i in z.infolist() if not i.is_dir()}


def content(path):
    if path.is_symlink():
        return f"link to {os.readlink(path)}"
    if path.is_dir():
        return "folder"
    if path.suffix == ".zip":
        try:
            return inside_zip(path)
        except zipfile.BadZipFile:
            pass
    there = told(path.name, path.read_bytes())
    return {"runs": there} if os.access(path, os.X_OK) else there


def starred():
    if not STARS.exists():
        return []
    with closing(sqlite3.connect(f"file:{STARS}?mode=ro", uri=True)) as db:
        return sorted(urllib.parse.unquote(name) for name, in db.execute('SELECT r.Uri FROM "nautilus:File" f JOIN Resource r ON r.ID = f.ID WHERE f."nautilus:starred"'))


def files():
    out = {}
    for path in sorted(p for p in HOME.iterdir() if not p.name.startswith(".") and p.name not in OF_THE_SYSTEM):
        out[path.name] = content(path)
        if path.is_dir() and not path.is_symlink():
            out.update({str(p.relative_to(HOME)): content(p) for p in sorted(path.rglob("*")) if not PASSING.match(p.name)})
    trash = {}
    place = HOME / ".local/share/Trash"
    for info in sorted(place.glob("info/*.trashinfo")):
        parsed = configparser.ConfigParser(interpolation=None)
        parsed.read(info, encoding="utf-8")
        was = Path(urllib.parse.unquote(parsed["Trash Info"]["Path"]))
        thing = place / "files" / info.stem
        whole = {str(p.relative_to(thing)): content(p) for p in sorted(thing.rglob("*"))} if thing.is_dir() else content(thing) if thing.exists() else None
        trash[str(was.relative_to(HOME)) if HOME in was.parents else str(was)] = whole
    marks = [urllib.parse.unquote(line.partition(" ")[0]) for line in MARKS.read_text(encoding="utf-8").splitlines()] if MARKS.exists() else []
    return {"files": out, "trash": trash, "bookmarks": marks, "starred": starred()}


def web_bookmarks():
    """The bookmarks of the web browser by their folders and names, and for each folder the order of what is in it."""
    path, out = BROWSER / "Default/Bookmarks", {}

    def walk(above, some):
        out[f"in {above}"] = [one["name"] for one in some]
        for one in some:
            out[f"{above}/{one['name']}"] = one.get("url", "folder")
            if "children" in one:
                walk(f"{above}/{one['name']}", one["children"])

    roots = json.loads(path.read_text(encoding="utf-8"))["roots"] if path.exists() else {}
    for key, name in WEB_ROOTS.items():
        walk(name, roots.get(key, {}).get("children", []))
    return out


def web_history():
    """How often each page was visited, and which downloads are listed. Nobody can read this while the web browser runs."""
    path = BROWSER / "Default/History"
    if not path.exists():
        return {}
    with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True)) as db:
        out = {f"visits {url}": n for url, n in db.execute("SELECT u.url, count(*) FROM visits v JOIN urls u ON u.id = v.url WHERE NOT u.hidden GROUP BY u.url")}
        return out | {f"download {Path(name).name}": "listed" for name, in db.execute("SELECT target_path FROM downloads")}


def watch(ask):
    last = written = since = None
    now_there = lambda: {**files(), **({"settings": settings()} if ask.get("settings") else {}), **({"web bookmarks": web_bookmarks()} if ask.get("web") else {})}
    with SEEN.open("w", encoding="utf-8") as out:
        while True:
            try:
                now = now_there()
            except (OSError, ValueError, sqlite3.Error):
                now = None
            # What is there only for a moment belongs to a program that is just writing a file.
            if now != last:
                since = time.time()
            elif now and now != written:
                print(json.dumps({"at": since, **now}, ensure_ascii=False), file=out, flush=True)
                written = now
            last = now
            time.sleep(WATCH_SECONDS)


def seen(ask):
    return {"seen": [json.loads(line) for line in SEEN.read_text(encoding="utf-8").splitlines()]}


def views():
    """The names under which the file manager writes down how a folder is sorted, for the view that is in use first."""
    some = [("metadata::nautilus-icon-view-sort-by", "metadata::nautilus-icon-view-sort-reversed", "modification date"), ("metadata::nautilus-list-view-sort-column", "metadata::nautilus-list-view-sort-reversed", "date_modified")]
    return some[::-1] if Gio.Settings.new("org.gnome.nautilus.preferences").get_string("default-folder-viewer") == "list-view" else some


def sorting(folder):
    by, backwards, date = views()[0]
    info = Gio.File.new_for_path(str(HOME / folder)).query_info("metadata::*", Gio.FileQueryInfoFlags.NONE, None)
    column = info.get_attribute_as_string(by) or "name"
    return ("date" if column == date else column) + (" reversed" if info.get_attribute_as_string(backwards) == "true" else "")


def sort(folder, value):
    column, _, backwards = value.partition(" ")
    for by, other_way, date in views():
        for name, text in ((by, date if column == "date" else column), (other_way, "true" if backwards else "false")):
            Gio.File.new_for_path(str(HOME / folder)).set_attribute_string(name, text, Gio.FileQueryInfoFlags.NONE, None)


def volume():
    """To ten percent, which is as exactly as anybody sets a slider without numbers."""
    told = lambda what: subprocess.run(["pactl", f"get-sink-{what}", "@DEFAULT_SINK@"], check=True, capture_output=True, text=True).stdout
    loud = int(re.search(r"(\d+)%", told("volume"))[1])
    return "0%" if "yes" in told("mute") else f"{round(loud / 10) * 10}%"


def alert():
    """The settings write this down as a folder with two links to the sound."""
    link = ALERTS / "bell-terminal.ogg"
    return link.readlink().stem if link.is_symlink() and "__custom" in Gio.Settings.new("org.gnome.desktop.sound").get_string("theme-name") else "default"


def ring(name):
    if name == "default":
        return
    ALERTS.mkdir(parents=True, exist_ok=True)
    (ALERTS / "index.theme").write_text("[Sound Theme]\nName=Custom\nInherits=Yaru\nDirectories=.\n", encoding="utf-8")
    for link in ("bell-terminal.ogg", "bell-window-system.ogg"):
        (ALERTS / link).symlink_to(f"/usr/share/sounds/gnome/default/alerts/{name}.ogg")
    subprocess.run(["gsettings", "set", "org.gnome.desktop.sound", "theme-name", "__custom"], check=True)


def settings():
    """All settings of the computer but the ones in which its settings program remembers what it showed last, how loud it is, and how the folders are sorted."""
    out, source = {}, Gio.SettingsSchemaSource.get_default()
    for name in source.list_schemas(True)[0]:
        if name.startswith("org.gnome.") and name != "org.gnome.ControlCenter":
            some = Gio.Settings.new(name)
            out |= {f"{name} {key}": some.get_value(key).print_(False) for key in some.props.settings_schema.list_keys()}
    chooser = Gio.Settings.new("org.gtk.Settings.FileChooser")
    out |= {f"org.gtk.Settings.FileChooser {key}": chooser.get_value(key).print_(False) for key in ("clock-format", "show-hidden", "sort-directories-first")}
    del out["org.gnome.desktop.sound theme-name"]
    return out | {"sound volume": volume(), "alert sound": alert()} | {f"sort {folder}": sorting(folder) for folder in FOLDERS if (HOME / folder).is_dir()}


def preferences_of(name):
    return BROWSER / ("Local State" if name.startswith(OF_THE_COMPUTER) else "Default/Preferences")


def preferences(names):
    """What the web browser has written down of these, and None for the ones that nobody has touched. It writes for certain when it ends."""
    running = lambda: [int(p.name) for p in Path("/proc").iterdir() if p.name.isdigit() and b"--remote-debugging-port" in (line := command(p)) and b"--type=" not in line]
    for pid in running():
        # With SIGTERM it does not write down which downloads were taken off the list just before.
        os.kill(pid, signal.SIGINT)
    end = time.monotonic() + WAIT_SECONDS
    while running() and time.monotonic() < end:
        time.sleep(0.1)
    whole = {path: json.loads(path.read_text(encoding="utf-8")) if path.exists() else {} for path in map(preferences_of, names)}
    out = {}
    for name in names:
        part = whole[preferences_of(name)]
        for one in name.split("."):
            part = part.get(one) if isinstance(part, dict) else None
        out[name] = part
    return out


def command(process):
    try:
        return (process / "cmdline").read_bytes()
    except OSError:
        return b""


def copied(name, doc):
    kind, how = COPIES[name.rsplit(".", 1)[-1]]
    to = Path(f"/tmp/copy.{kind}")
    # Frozen rows and hidden lines only get into the copy when LibreOffice holds this window to be the active one. The windows on the screen stay as they are.
    doc.CurrentController.Frame.activate()
    doc.storeToURL(f"file://{to}", (PropertyValue(Name="FilterName", Value=how),))
    data = to.read_bytes()
    to.unlink()
    return {"open": True, "saved": not doc.isModified(), "kind": kind, "file": base64.b64encode(data).decode()}


def trail(ask):
    can = {name: doc.UndoManager for name, doc in documents(desktop()).items()}
    return {**files(), "open": {name: {"undo": [*some.getAllUndoActionTitles()][::-1], "redo": [*some.getAllRedoActionTitles()]} for name, some in can.items()}}


def undo(ask):
    doc = documents(desktop())[ask["file"]]
    if not doc.UndoManager.isUndoPossible():
        return {}
    doc.UndoManager.undo()
    return copied(ask["file"], doc)


def look(ask):
    out = {**files(), **({"settings": settings()} if ask.get("settings") else {"settings": preferences(ask["preferences"])} if ask.get("preferences") else {})}
    if ask.get("web"):
        out.update({"web bookmarks": web_bookmarks(), "web history": web_history()})
    running = desktop()
    front = running.ActiveFrame if running else None
    copies = {name: copied(name, doc) for name, doc in documents(running).items() if name in ask.get("copy", ())}
    if front:
        front.activate()
    for name in ask.get("copy", ()):
        if name not in copies and (HOME / name).is_file():
            copies[name] = {"open": False, "saved": True, "kind": name.rsplit(".", 1)[-1], "file": base64.b64encode((HOME / name).read_bytes()).decode()}
    return {**out, "copies": copies}


if __name__ == "__main__":
    print(json.dumps({"prepare": prepare, "launch": launch, "browse": browse, "office": office, "trail": trail, "look": look, "undo": undo, "watch": watch, "seen": seen}[sys.argv[1]](json.loads(sys.argv[2] if len(sys.argv) > 2 else sys.stdin.read() or "{}")), ensure_ascii=False))
