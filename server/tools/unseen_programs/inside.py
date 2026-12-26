"""Runs in the container of a desktop. `launch` starts a program, `close` asks every window to close as its button would, and `look` says what is in the user's files and in the settings, as names and values."""

import json
import re
import subprocess
import sys
import time
import zipfile
from pathlib import Path
from urllib.parse import unquote
from xml.etree import ElementTree

HOME = Path("/home/user")
TRASH = HOME / ".local/share/Trash"
SETTINGS = (".config/xpad", ".config/gwenviewrc", ".config/kigrc", ".config/kdeglobals", ".config/lximage-qt", ".config/mystiq", ".config/RawTherapee", ".config/easytag", ".config/celluloid", ".config/autostart", ".java/.userPrefs")
PICTURES = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".gif", ".webp", ".bmp"}
SOUNDS = {".mp3", ".flac", ".ogg", ".oga", ".opus", ".m4a", ".wav", ".aac"}
FILMS = {".mp4", ".mkv", ".webm", ".avi", ".mov", ".flv", ".mpg", ".ogv", ".3gp", ".wmv", ".m4v"}
STARTED = re.compile(r"/usr/(?:libexec|lib|sbin)/|gnome-shell|Xvfb|dbus-|pulseaudio|gjs|ibus|python3 -I -c")


def picture(path):
    from PIL import Image, ImageOps
    with Image.open(path) as image:
        kind, turned = image.format, ImageOps.exif_transpose(image)
        return {"kind": kind, "size": list(turned.size), "looks": turned.convert("RGB").resize((12, 12), Image.BOX).tobytes().hex()}


def streams(path):
    run = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name,codec_type,width,height,sample_rate,channels:format=format_name,duration", "-of", "json", path], capture_output=True, check=True)
    found = json.loads(run.stdout)
    return {"kind": found["format"]["format_name"], "seconds": round(float(found["format"].get("duration", 0)), 1), "streams": [{k: v for k, v in sorted(one.items())} for one in found.get("streams", ())]}


def sound(path):
    import mutagen
    tags = mutagen.File(path)
    out = {}
    for name, value in (tags.tags or {}).items() if tags is not None else ():
        text = [str(one) for one in value] if isinstance(value, list) else str(getattr(value, "text", None) and " / ".join(map(str, value.text)) or value)
        out[name] = " / ".join(text) if isinstance(text, list) else text
    return {**streams(path), **{f"tag {k}": v for k, v in out.items() if not k.startswith(("APIC", "PRIV", "metadata_block_picture", "encoder"))}}


def papers(path):
    pages = subprocess.run(["pdftotext", "-layout", path, "-"], capture_output=True, text=True, check=True).stdout.split("\f")[:-1]
    sizes = re.findall(r"^Page +\d+ (size|rot): +(.*)$", subprocess.run(["pdfinfo", "-l", "999", path], capture_output=True, text=True, check=True).stdout, re.M)
    turns, forms = [int(v) for k, v in sizes if k == "rot"], [v for k, v in sizes if k == "size"]
    return {"pages": [[" ".join(text.split())[:60], turn, form] for text, turn, form in zip(pages, turns, forms)]}


def lines(path):
    """The names and values of a file of settings with sections in brackets."""
    out, part = {}, ""
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith("[") and line.rstrip().endswith("]"):
            part = line.strip() + " "
        elif "=" in line:
            name, _, value = line.partition("=")
            out[part + name.strip()] = value.strip()
    return {name: value for name, value in out.items() if path.suffix != ".desktop" or not name.endswith("]")}


def preferences(path):
    return {entry.get("key"): entry.get("value") for entry in ElementTree.parse(path).iter("entry")}


def geogebra(path):
    out, seen = {}, set()
    with zipfile.ZipFile(path) as parts:
        root = ElementTree.fromstring(parts.read("geogebra.xml"))
    def write(name, node):
        for child in node:
            called = f"{name} {child.tag}" + (f" {child.get('id')}" if child.get("id") else "")
            while called in seen:
                called += "'"
            seen.add(called)
            if child.tag == "view":
                child.attrib = {k: v for k, v in child.attrib.items() if k not in ("location", "size", "window")}
            if child.attrib:
                out[called] = dict(child.attrib)
            write(called, child)
    for part in root:
        if part.tag != "construction":
            write(part.tag, part)
            continue
        out["construction"] = dict(part.attrib)
        for child in part:
            if child.tag == "command":
                made = child.find("output")
                out[f"made by {' '.join(made.attrib.values())}"] = [child.get("name"), *child.find("input").attrib.values()]
            elif child.tag == "expression":
                out[f"written as {child.get('label')}"] = child.get("exp")
            else:
                name = f"thing {child.get('label')}"
                out[name] = child.get("type")
                write(name, child)
    return out


def kig(path):
    """What is drawn, each thing with what it is made from. The numbers that Kig gives them change with every file."""
    root = ElementTree.parse(path).getroot()
    known = {}
    for one in root.find("Hierarchy"):
        value = " ".join("".join(one.itertext()).split())
        value = re.sub(r"-?\d+\.\d+(?:e[-+]?\d+)?", lambda n: str(round(float(n[0]), 2) + 0.0), value)
        parts = [known[parent.get("id")] for parent in one if parent.tag == "Parent"]
        parts = sorted(parts) if one.get("type") in ("SegmentAB", "LineAB") else parts
        known[one.get("id")] = " ".join(filter(None, [one.get("type") or one.get("which"), value, *(f"({part})" for part in parts)]))
    drawn = sorted([known[draw.get("object")], {k: v for k, v in sorted(draw.attrib.items()) if k not in ("object", "namecalcer", "font")}, known.get(draw.get("namecalcer"), "")] for draw in root.find("View"))
    return {"drawn": drawn, "axes": root.get("axes"), "grid": root.get("grid"), "coordinates": root.findtext("CoordinateSystem")}


def notes():
    """Each note by its text, since Xpad gives its files other names every time."""
    out = {}
    for path in sorted((HOME / ".config/xpad").glob("info-*")):
        about = dict(line.split(" ", 1) for line in path.read_text(encoding="utf-8").splitlines() if " " in line)
        name = f"note {(path.parent / about.pop('content')).read_text(encoding='utf-8').strip()}"
        while name in out:
            name += "'"
        out[name] = {k: v for k, v in about.items() if k not in ("x", "y", "width", "height")}
    return out


READERS = {".pdf": papers, ".ggb": geogebra, ".kig": kig, **dict.fromkeys(PICTURES, picture), **dict.fromkeys(SOUNDS, sound), **dict.fromkeys(FILMS, streams)}


def digest(path):
    import hashlib
    content = path.read_bytes()
    try:
        return content.decode() if len(content) < 20000 else hashlib.sha256(content).hexdigest()
    except UnicodeDecodeError:
        return hashlib.sha256(content).hexdigest()


def read(path):
    try:
        if path.name == "prefs.xml":
            return preferences(path)
        if path.suffix == ".pp3" or ".config" in path.parts:
            return lines(path) or {"text": digest(path)}
        return READERS.get(path.suffix.lower(), lambda path: {"text": digest(path)})(path)
    except Exception as error:
        return {"unreadable": type(error).__name__, "text": digest(path)}


def files():
    for top in HOME.iterdir():
        if not top.name.startswith(".") and top.name != "snap":
            yield top
            yield from top.rglob("*") if top.is_dir() else ()
    for name in SETTINGS:
        top = HOME / name
        yield from [top] if top.is_file() else top.rglob("*") if top.is_dir() else ()


def look(ask):
    out = {}
    for path in files():
        name = str(path.relative_to(HOME))
        if path.is_dir():
            if not name.startswith("."):
                out[name] = "folder"
        elif path.is_file() and not name.startswith(".config/xpad/"):
            out |= {f"{name}: {k}": v for k, v in read(path).items()}
    out |= notes()
    if (HOME / ".config/xpad/default-style").exists():
        out |= {f"Xpad: {name}": value for name, _, value in (line.partition(" ") for line in (HOME / ".config/xpad/default-style").read_text().splitlines())}
    for info in sorted((TRASH / "info").glob("*.trashinfo")) if TRASH.exists() else ():
        was = Path(unquote(re.search(r"^Path=(.*)$", info.read_text(), re.M)[1]))
        now = TRASH / "files" / info.stem
        out[f"trash {was.relative_to(HOME) if was.is_relative_to(HOME) else was}"] = "folder" if now.is_dir() else read(now)
    listed = subprocess.run(["gsettings", "list-recursively"], capture_output=True, text=True, check=True).stdout
    return out | {" ".join(line.split(" ", 2)[:2]): line.split(" ", 2)[2] for line in listed.splitlines() if line.count(" ") > 1}


def launch(ask):
    subprocess.Popen(ask["command"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True, cwd=HOME)


def fill(ask):
    """Makes the window of the program as large as the screen. It may take a moment until the desktop has it in front."""
    end = time.monotonic() + ask["seconds"]
    while subprocess.run(["wmctrl", "-r", ":ACTIVE:", "-b", "add,maximized_vert,maximized_horz"], capture_output=True).returncode:
        if time.monotonic() > end:
            raise TimeoutError("no window is in front")
        time.sleep(0.2)


def close(ask):
    """What still doesn't close, because it asks whether to save, is ended without an answer."""
    from Xlib import X, display, protocol
    screen = display.Display()
    root, listed = screen.screen().root, screen.intern_atom("_NET_CLIENT_LIST")
    owner, kind = screen.intern_atom("_NET_WM_PID"), screen.intern_atom("_NET_CLOSE_WINDOW")

    def windows():
        found = {}
        for number in getattr(root.get_full_property(listed, X.AnyPropertyType), "value", ()):
            window = screen.create_resource_object("window", number)
            pid = window.get_full_property(owner, X.AnyPropertyType)
            if pid and not STARTED.search(Path(f"/proc/{pid.value[0]}/cmdline").read_text().replace("\0", " ")):
                found[number] = window, pid.value[0]
        return found

    end = time.monotonic() + ask["seconds"]
    for number, (window, _) in reversed(windows().items()):
        root.send_event(protocol.event.ClientMessage(window=window, client_type=kind, data=(32, [X.CurrentTime, 2, 0, 0, 0])), event_mask=X.SubstructureRedirectMask | X.SubstructureNotifyMask)
        screen.sync()
        time.sleep(0.3)
    while windows() and time.monotonic() < end:
        time.sleep(0.2)
    left = {pid for _, pid in windows().values()}
    for pid in left:
        subprocess.run(["kill", str(pid)])
    time.sleep(1)
    return len(left)


def main():
    print(json.dumps({"look": look, "launch": launch, "fill": fill, "close": close}[sys.argv[1]](json.load(sys.stdin))))


main()
