"""What the programs on the Ubuntu desktop have written down, for inside.py: every setting and every value in the files of the user, each under a name that says what it is.

Names and values are meant to be read, because the requests are written from them. Mail, contacts, events, layers of pictures and the tags of music have names of
their own, and so has every line of a text.
"""

import email
import email.policy
import gzip
import hashlib
import html
import io
import json
import os
import re
import sqlite3
import struct
import subprocess
import xml.etree.ElementTree as xml
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from gi.repository import Gio

HOME = Path("/home/user")
# Where the start of a mail program has the letters put that are sent.
SENT = Path("/tmp/sent")
# What the desktop and the libraries write for themselves.
PASSING = re.compile(r"^(\.cache|\.config/(dconf|pulse|ibus|gtk-3\.0/bookmarks|QtProject\.conf|google-chrome|chromium|libreoffice)|\.local/share/(nautilus|recently-used\.xbel|gvfs-metadata|gnome-shell|RecentDocuments|keyrings|baloo|mime)|snap|\.pki|\.Xauthority|\.xsession|\.vscode|\.config/GIMP/2\.10/(pluginrc|themerc|tagcache|tags|gtkrc|internal-data|parasiterc|devicerc|icontheme))")
# Of the many files of some programs only these say what somebody has done.
ONLY = {
    ".config/Code": re.compile(r"^User($|/(settings|keybindings|tasks)\.json$|/snippets($|/))"),
    ".thunderbird": re.compile(r"^[^/]+$|^[^/]+/(prefs\.js|abook\.sqlite|calendar-data|calendar-data/local\.sqlite|Mail|Mail/.*|persdict\.dat|mailViews\.dat|xulstore\.json)$"),
}
LARGE, SOME_ROWS, SOME_PARTS = 2_000_000, 500, 80
# What programs put into their archives besides the work itself.
ASIDE = re.compile(r"(?i)thumbnail|preview|^mimetype$|(^|/)settings\.xml$|manifest\.(xml|rdf)$|\.DS_Store")
# What is another one each time, although the same has been done.
CHANCE = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b|\b[0-9a-f]{20,}\b|(?<=^UID:).*|(?<=^DTSTAMP:).*|(?<=^CREATED:).*|(?<=^LAST-MODIFIED:).*|(?<=^X-EVOLUTION-DATA-REVISION:).*")
# What programs write besides, whatever is done: sizes and places of windows, what was open last, and the like.
# The player gives its snapshots the time as a name.
SHOTS = re.compile(r"vlcsnap-[\dhms-]+")
BESIDES = re.compile(
    r"(?i)setting org/(gtk/settings/|gnome/desktop/notifications|gnome/brasero/plugins/|gnome/shell app-picker-layout)|user-places\.xbel|\.tbcache|\.config/enchant/|\.bak\b|geometry|window[-_ ]?(size|pos|width|height|state|x|y|max)|maximi[sz]ed"
    r"|sidebar[-_ ]?(width|size)|dialog size|\[windows\] (?!wal)|\] screen |@viewport|/history\[|recent[-_ ]?files|last-panel|dialogs-state|\[satellite\] \w+\\+state|RestorePositionForNextInstance|@mdate"
    r"|prefs\.js: (app\.|browser\.|datareporting|toolkit\.|extensions\.|idle\.|storage\.|places\.|services\.|sanity|gfx|media\.|network\.|security\.|signon\.|distribution|devtools|privacy\.|pdfjs|print\.|trailhead|captchadetection|doh|messaging-system|nimbus|mail\.(last|rights|startup|spam\.version|ui-rdf|folder\.views|root|append|glodaDatastore|openMessageBehavior|purge|biff\.show|attachment\.store|newsrc|imap\.|server\.\w+\.(next|last|dl_msg|directory|storeContract|timeout|namespace|login_at|fetch|offline_download))|mailnews\.(quotingPrefs|start_page|tags\.version|database)|ldap_2\.(autoComplete|servers\.default)|calendar\.(ui|list|agenda|timezone\.local|integration)|spellchecker\.dictionary|gecko\.handlerService|mail\.identity\.id1\.doBcc|ldap_2\.servers\.history|mail\.displayname\.version)|msgFilterRules\.dat"
    r"|xulstore\.json: .*(width|height|screen[XY]|sizemode|messengercompose|ordinal|sortDirection|lastSelected|agenda-panel|mini-day-box|cardsPane\.layout|unifinder-todo-tree|view-box\.selectedIndex)|grilo-plugins/|vlc-qt-interface\.conf: \[(MainWindow\] (?!status-bar-visible|adv-controls)|(RecentsMRL|FullScreen|Epg|playlist|Messages|MediaInfo|OpenDialog|Effects|General|filedialog[-\w]*)\])|GIMP/2\.10/(action-history|menurc|filters|colorrc|contextrc: line \((tool|font) |tool-options/gimp-text-tool: line |tool-options/gimp-crop-tool: line \(aspect-|gimprc: line (#|\(layer-new-))|file \.config/GIMP/2\.10/gimprc$|gtkfilechooser\.ini|Trash/info/|sessionrc: line .*(position|size|book|dock|geometry|column|gimp-(toolbox|dock)|entry|aux-info|dockable|current-page|session-info|open-on-exit|last-tip)"
)
MODES = {0: "normal", 1: "dissolve", 3: "multiply", 4: "screen", 5: "overlay", 23: "overlay", 28: "normal", 30: "multiply", 31: "screen", 32: "difference", 33: "addition", 34: "subtract", 35: "darken only", 36: "lighten only", 37: "hue", 38: "saturation", 39: "color", 40: "value", 41: "divide", 42: "dodge", 43: "burn",
         44: "hard light", 45: "soft light", 46: "grain extract", 47: "grain merge", 48: "vivid light", 49: "pin light", 50: "linear light", 51: "hard mix", 52: "exclusion", 53: "linear burn"}
TAGS = {"TIT2": "title", "TPE1": "artist", "TALB": "album", "TCON": "genre", "TRCK": "track number", "TYER": "date", "TDRC": "date", "TCOP": "copyright", "TPUB": "publisher", "TENC": "encoded by", "TLAN": "language", "TPE2": "album artist", "COMM": "comment", "TPOS": "disc number", "WXXX": "web address"}
FLAGS = {1: "read", 2: "answered", 4: "starred", 0x1000: "forwarded"}
defaults: dict[str, str] = {}


def digest(data):
    return hashlib.sha256(data).hexdigest()[:16]


def usual(ask=None):
    """The settings as the programs come with them. A setting that is written down with the same value has not been changed."""
    if not defaults:
        source = Gio.SettingsSchemaSource.get_default()
        for name in source.list_schemas(True)[0]:
            schema = source.lookup(name, True)
            path = (schema.get_path() or "").strip("/")
            for key in schema.list_keys() if path else ():
                defaults[f"setting {path} {key}"] = schema.get_key(key).get_default_value().print_(True)
    return {"usual": defaults}


def settings():
    usual()
    text = subprocess.run(["dconf", "dump", "/"], capture_output=True, text=True, check=True).stdout
    out, part = {}, ""
    for line in text.splitlines():
        if line.startswith("[") and line.endswith("]"):
            part = line[1:-1]
        elif "=" in line:
            name, _, value = line.partition("=")
            if defaults.get(f"setting {part} {name}") != value:
                out[f"setting {part} {name}"] = value
    return out


def flat(value, name, out):
    if isinstance(value, dict):
        for key, inner in value.items():
            flat(inner, f"{name}.{key}", out)
    elif isinstance(value, list):
        for n, inner in enumerate(value):
            flat(inner, f"{name}[{n}]", out)
    else:
        out[name] = value


def branches(node, name, out):
    counts = {}
    for child in node:
        tag = child.tag.rpartition("}")[2] if isinstance(child.tag, str) else "comment"
        own = next((child.get(k) for k in ("id", "key", "name", "number") if child.get(k)), None)
        counts[tag] = counts.get(tag, 0) + 1
        here = f"{name}/{tag}[{own if own else counts[tag]}]"
        for key, value in child.attrib.items():
            out[f"{here}@{key.rpartition('}')[2]}"] = value
        if child.text and child.text.strip():
            out[here] = child.text.strip()
        branches(child, here, out)


def single(name, seen):
    """The same name again gets a number."""
    seen[name] = seen.get(name, 0) + 1
    return f"{name} #{seen[name]}" if seen[name] > 1 else name


def written(letter):
    """The words of a letter."""
    body = letter.get_body(("plain", "html"))
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", body.get_content() if body else "")).strip()[:600]


def mails(data):
    out, seen = {}, {}
    for part in re.split(rb"(?m)^From (?=[^\n]*\n)", data)[1:]:
        letter = email.message_from_bytes(part.partition(b"\n")[2], policy=email.policy.default)
        status = int(str(letter.get("X-Mozilla-Status", "0")).strip() or "0", 16)
        if status & 8:
            continue
        name = single(f'mail "{letter.get("Subject", "")}"', seen)
        out |= {name: True, f"{name} from": str(letter.get("From", "")), f"{name} to": str(letter.get("To", "")), f"{name} text": written(letter), **{f"{name} {word}": True for bit, word in FLAGS.items() if status & bit}}
        for field in ("Cc", "Bcc", "Reply-To", "X-Priority", "Disposition-Notification-To"):
            if letter.get(field):
                out[f"{name} {field}"] = str(letter[field])
        if tags := str(letter.get("X-Mozilla-Keys", "")).split():
            out[f"{name} tags"] = " ".join(sorted(t for t in tags if t not in ("nonjunk", "junk")))
            if "junk" in tags:
                out[f"{name} junk"] = True
        if some := [a.get_filename() for a in letter.iter_attachments() if a.get_filename()]:
            out[f"{name} attachments"] = ", ".join(some)
    return out


def sent():
    """What has arrived at the program that takes the letters and passes them on to nobody."""
    out = {}
    for number, path in enumerate(sorted(SENT.glob("*.json"))):
        one, name = json.loads(path.read_text(encoding="utf-8")), f"sent letter {number}"
        letter = email.message_from_bytes(one["letter"].encode(), policy=email.policy.default)
        files = [a.get_filename() for a in letter.iter_attachments() if a.get_filename()]
        out |= {name: str(letter.get("Subject", "")), f"{name} goes to": ", ".join(sorted(one["to"])), f"{name} text": written(letter), **{f"{name} {field}": str(letter[field]) for field in ("To", "Cc", "Bcc") if letter.get(field)}, **({f"{name} attachments": ", ".join(files)} if files else {})}
    return out


def card(text):
    """The fields of a contact."""
    out = {}
    for line in re.sub(r"\r?\n[ \t]", "", text).splitlines():
        name, _, value = line.partition(":")
        key, *more = re.split(r";", name)
        if value.strip(" ;") and key.upper() not in ("BEGIN", "END", "VERSION", "UID", "PRODID", "REV"):
            kinds = ",".join(sorted(m.split("=")[-1].strip('"').lower() for m in more if m.lower().startswith("type")))
            out[f"{key.lower()}{f' ({kinds})' if kinds else ''}"] = value.strip().replace("\\,", ",").replace("\\n", "\n")
    return out


def database(path):
    out, seen = {}, {}
    with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as db:
        if path.name == "abook.sqlite":
            cards = {}
            for number, name, value in db.execute("select card, name, value from properties"):
                cards.setdefault(number, {})[name] = value
            names = {}
            for number, held in cards.items():
                fields = card(held.get("_vCard", ""))
                name = names[number] = single(f'contact "{fields.get("fn") or held.get("DisplayName", "")}"', seen)
                out |= {name: True} | {f"{name} {k}": v for k, v in fields.items() if k != "fn"}
            for number, name, nick, about in db.execute("select uid, name, nickName, description from lists"):
                here = single(f'mailing list "{name}"', seen)
                out |= {here: True, f"{here} members": ", ".join(sorted(names.get(c, "?") for (c,) in db.execute("select card from list_cards where list = ?", (number,))))}
                out |= {f"{here} {k}": v for k, v in (("nickname", nick), ("description", about)) if v}
            return out
        if path.name == "local.sqlite":
            at = lambda t, zone: None if t is None else datetime.fromtimestamp(t / 1e6, timezone.utc).strftime("%Y-%m-%d %H:%M")
            names = {}
            for number, title, begin, end, flags, private, status, rank in db.execute("select id, title, event_start, event_end, flags, privacy, ical_status, priority from cal_events"):
                name = names[number] = single(f'event "{title}"', seen)
                out |= {name: True, f"{name} starts": at(begin, ""), f"{name} ends": at(end, ""), f"{name} all day": bool(flags & 8)}
                out |= {f"{name} {k}": v for k, v in (("privacy", private), ("status", status), ("priority", rank)) if v}
            for number, title, begin, due, done, share, status, rank in db.execute("select id, title, todo_entry, todo_due, todo_completed, todo_complete, ical_status, priority from cal_todos"):
                name = names[number] = single(f'task "{title}"', seen)
                out |= {name: True, f"{name} is done": done is not None or status == "COMPLETED" or share == 100}
                out |= {f"{name} {k}": v for k, v in (("starts", at(begin, "")), ("is due", at(due, "")), ("percent", share), ("priority", rank), ("status", status)) if v}
            for number, key, value in db.execute("select item_id, key, value from cal_properties"):
                if key in ("LOCATION", "DESCRIPTION", "CATEGORIES", "URL") and number in names:
                    out[f"{names[number]} {key.lower()}"] = value.decode() if isinstance(value, bytes) else value
            for table, word in (("cal_recurrence", "repeats"), ("cal_alarms", "reminder")):
                for number, text in db.execute(f"select item_id, icalString from {table}"):
                    if number in names:
                        out[single(f"{names[number]} {word}", seen)] = " ".join(re.findall(r"(?m)^(?:RRULE|EXDATE|TRIGGER)[^\r\n]*", text))
            return out
        for (table,) in db.execute("select name from sqlite_master where type = 'table'").fetchall():
            try:
                names = [c[1] for c in db.execute(f'pragma table_info("{table}")')]
                for number, *row in db.execute(f'select rowid, * from "{table}" limit {SOME_ROWS}'):
                    out |= {f"{table}[{number}].{k}": v if isinstance(v, (int, float, str, type(None))) else digest(bytes(v)) for k, v in zip(names, row)}
            except sqlite3.Error:
                continue
    return out


def layers(data):
    """The layers of a picture of GIMP, with a number for what is painted on each of them."""
    version = int(data[10:13]) if data[9:10] == b"v" else 0
    wide = version >= 11
    number = lambda at: struct.unpack_from(">I", data, at)[0]
    place = lambda at: struct.unpack_from(">Q" if wide else ">I", data, at)[0]
    size = 8 if wide else 4

    def text(at):
        length = number(at)
        return data[at + 4 : at + 3 + length].decode("utf-8", "replace") if length else "", at + 4 + length

    def properties(at):
        held = {}
        while kind := number(at):
            length = number(at + 4)
            held[kind] = data[at + 8 : at + 8 + length]
            at += 8 + length
        return held, at + 8

    def places(at):
        out = []
        while where := place(at):
            out.append(where)
            at += size
        return out, at + size

    def parasites(raw):
        out, at = {}, 0
        while at < len(raw):
            length = struct.unpack_from(">I", raw, at)[0]
            name = raw[at + 4 : at + 3 + length].decode("utf-8", "replace")
            at += 4 + length
            _, length = struct.unpack_from(">II", raw, at)
            out[name] = raw[at + 8 : at + 8 + length]
            at += 8 + length
        return out

    def painted(at):
        """The tiles as they are stored. The same picture is stored in the same way."""
        level = place(at + 12)
        tiles, _ = places(level + 8)
        later = sorted({*tiles, *every, len(data)})
        after = {a: b for a, b in zip(later, later[1:])}
        return digest(b"".join(data[t : after[t]] for t in tiles))

    width, height, base = struct.unpack_from(">III", data, 14)
    held, at = properties(30 if version >= 4 else 26)
    first, at = places(at)
    others, _ = places(at)
    every, found = {*first, *others}, []
    for where in [*first, *others]:
        w, h, _ = struct.unpack_from(">III", data, where) if where in first else (*struct.unpack_from(">II", data, where), 0)
        name, at = text(where + (12 if where in first else 8))
        own, at = properties(at)
        inside, mask = place(at), place(at + size) if where in first else 0
        every |= {inside, mask} - {0}
        every.add(place(inside + 12))
        found.append((where, w, h, name, own, inside, mask))
    out, seen = {"width": width, "height": height, "colors": ("RGB", "grayscale", "indexed")[base]}, {}
    if 19 in held:
        out["pixels per inch"] = "x".join(f"{v:.2f}" for v in struct.unpack(">ff", held[19]))
    if held.get(18):
        out["guides"] = ", ".join(f"{'horizontal' if held[18][n + 4] == 1 else 'vertical'} at {struct.unpack_from('>i', held[18], n)[0]}" for n in range(0, len(held[18]), 5))
    about = parasites(held.get(21, b""))
    if "gimp-comment" in about:
        out["comment"] = about["gimp-comment"].rstrip(b"\0").decode("utf-8", "replace")
    order = []
    for where, w, h, name, own, inside, mask in found:
        if where not in first:
            out["selection" if 4 in own or name == "Selection Mask" else f'channel "{name}"'] = painted(inside)
            continue
        here = single(f'layer "{name}"', seen)
        order.append(name)
        x, y = struct.unpack(">ii", own[15]) if 15 in own else (0, 0)
        opacity = struct.unpack(">f", own[33])[0] * 100 if 33 in own else own[6][3] / 2.55
        mode = struct.unpack(">I", own[7])[0]
        out |= {here: True, f"{here} size": f"{w}x{h}", f"{here} place": f"{x},{y}", f"{here} opacity": round(opacity, 1), f"{here} mode": MODES.get(mode, mode), f"{here} is visible": own.get(8, b"\1")[-1] == 1, f"{here} painted": painted(inside)}
        for kind, word in ((9, "is linked"), (10, "alpha is locked"), (28, "pixels are locked"), (32, "place is locked"), (34, "color tag")):
            if own.get(kind, b"\0")[-1]:
                out[f"{here} {word}"] = own[kind][-1]
        if mask:
            out[f"{here} has a mask"] = True
        if letters := parasites(own.get(21, b"")).get("gimp-text-layer"):
            written = letters.rstrip(b"\0").decode("utf-8", "replace")
            for key, value in re.findall(r'\(([a-z-]+) ("(?:[^"\\]|\\.)*"|[^()]*|\(.*?\))\)', written):
                if key == "markup":
                    out[f"{here} text"] = html.unescape(re.sub(r"<[^>]*>", "", value.strip('"').replace('\\"', '"')))
                elif key in ("text", "font", "font-size", "color", "justify", "language", "box-mode", "underline"):
                    out[f"{here} {key}"] = value.strip('"')
    out["layers from top to bottom"] = " | ".join(order)
    return out


def tags(data):
    """The tags of an MP3 file."""
    if data[:3] != b"ID3":
        return {"sound": digest(data)}
    end = 10 + sum((b & 127) << 7 * (3 - n) for n, b in enumerate(data[6:10]))
    at, out, seven = 10, {}, data[3] == 4
    while at + 10 < end and data[at : at + 4].strip(b"\0"):
        name = data[at : at + 4].decode("latin-1")
        size = sum((b & 127) << 7 * (3 - n) for n, b in enumerate(data[at + 4 : at + 8])) if seven else int.from_bytes(data[at + 4 : at + 8], "big")
        body = data[at + 10 : at + 10 + size]
        at += 10 + size
        if name in TAGS and body:
            code = {0: "latin-1", 1: "utf-16", 2: "utf-16-be", 3: "utf-8"}.get(body[0], "latin-1")
            some = body[4:] if name == "COMM" else body[1:]
            words = [w for w in some.decode(code, "replace").replace("\ufeff", "").split("\0") if w]
            if words:
                out[TAGS[name]] = words[-1]
    return out | {"sound": digest(data[end:].split(b"TAG")[0] if data[-128:-125] == b"TAG" else data[end:])}


def packed(data, path):
    """What is in the parts of a file that is an archive, such as a book, a text document or a project."""
    out = {}
    with zipfile.ZipFile(io.BytesIO(data)) as whole:
        for one in sorted(whole.infolist(), key=lambda one: one.filename)[:SOME_PARTS]:
            if not one.is_dir() and one.file_size < LARGE and not ASIDE.search(one.filename):
                out |= {f"{one.filename}: {key}": value for key, value in held(whole.read(one), path.parent / one.filename.rpartition("/")[2]).items()}
    return out


def leaves(path):
    """The pages of a PDF: how each is turned, how large it is, and how its text begins."""
    import pikepdf

    out = {}
    with pikepdf.open(path) as book:
        out["pages"] = len(book.pages)
        for number, page in enumerate(book.pages, 1):
            text = subprocess.run(["pdftotext", "-f", str(number), "-l", str(number), str(path), "-"], capture_output=True, text=True).stdout
            out |= {f"page {number} text": " ".join(text.split())[:100], f"page {number} is turned by": int(page.get("/Rotate", 0)) % 360, f"page {number} size": "x".join(str(round(float(v))) for v in page.mediabox[2:]), f"page {number} content": digest(b"".join(bytes(one.read_raw_bytes()) for one in ([page.Contents] if not isinstance(page.Contents, pikepdf.Array) else page.Contents))) if "/Contents" in page else ""}
        out |= {f"about {key[1:]}": str(value) for key, value in book.docinfo.items() if key in ("/Title", "/Author", "/Subject", "/Keywords")}
    return out


def picture(path):
    from PIL import Image

    with Image.open(path) as image:
        image.load()
        return {"width": image.width, "height": image.height, "colors": image.mode, "kind": image.format, "painted": digest(image.convert("RGBA").tobytes())}


def lines(text):
    out, seen = {}, {}
    for line in text.splitlines():
        if line.strip():
            line = CHANCE.sub("~", line)
            seen[line] = seen.get(line, 0) + 1
            out[f"line {line[:200]}#{seen[line]}"] = True
    return out


def inner(path):
    """What a file holds, each value under a name of its own if its form is known."""
    data = path.read_bytes()
    if data[:5] == b"%PDF-":
        try:
            return leaves(path)
        except Exception:
            return {"": digest(data)}
    if data[:15] == b"SQLite format 3":
        return database(path)
    return held(data, path)


def held(data, path):
    """The same for what has been read already. `path` is where it comes from."""
    if data[:2] == b"\x1f\x8b":
        data = gzip.decompress(data)
    if data[:4] == b"PK\3\4":
        return packed(data, path)
    if data[:9] == b"gimp xcf ":
        return layers(data)
    if path.suffix == ".mp3":
        return tags(data)
    if path.suffix == ".xspf":
        songs = [html.unescape(one) for one in re.findall(r"<track>.*?<title>(.*?)</title>", data.decode("utf-8", "replace"), re.S)]
        return {"in the playlist, in this order": " / ".join(songs)}
    if path.suffix.lower() in (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".tif", ".tiff"):
        return picture(io.BytesIO(data))
    if "/Mail/" in str(path) and (data[:5] == b"From " or not data):
        return mails(data)
    if len(data) > LARGE or b"\0" in data[:4096]:
        return {"kind": data[:4].hex() if data[4:8] != b"ftyp" else "mp4", "": digest(data)}
    text = data.decode("utf-8", "replace")
    if path.name == "prefs.js":
        return {name: value for name, value in re.findall(r'(?m)^user_pref\("([^"]+)", (.*)\);$', text)}
    if text.lstrip()[:1] == "<" and path.suffix not in (".html", ".htm"):
        try:
            root, out = xml.fromstring(text), {}
            for key, value in root.attrib.items():
                out[f"@{key.rpartition('}')[2]}"] = value
            branches(root, "", out)
            return out
        except xml.ParseError:
            pass
    ours = any(part.startswith(".") for part in path.relative_to(HOME).parts)
    if text.lstrip()[:1] in "{[" and path.suffix not in (".ini", ".conf", "") and ours:
        try:
            out = {}
            flat(json.loads(text), "", out)
            return out
        except ValueError:
            pass
    if ours and re.search(r"(?m)^\[[^\]\n]+\]\s*(#.*)?$", text) and re.search(r"(?m)^[^=\n]+=", text):
        out, part = {}, ""
        for line in text.splitlines():
            if re.fullmatch(r"\[[^\]]*\]\s*(#.*)?", line):
                part = line.partition("#")[0].strip()
            elif "=" in line and not line.startswith("#"):
                name, _, value = line.partition("=")
                out[f"{part} {name.strip()}"] = value.strip()
        return out
    if not ours:
        return {"whole text": digest(data), **lines(text)}
    out, seen, rest = {}, {}, []
    for line in text.splitlines():
        if re.fullmatch(r"[\w.-]+\s*=.*", line):
            name, _, value = line.partition("=")
            seen[name.strip()] = seen.get(name.strip(), 0) + 1
            out[f"{name.strip()}#{seen[name.strip()]}" if seen[name.strip()] > 1 else name.strip()] = value.strip()
        else:
            rest.append(line)
    return out | lines("\n".join(rest))


def wanted(path):
    text = str(path)
    if PASSING.match(text):
        return False
    return all(text == folder or not text.startswith(folder + "/") or some.match(text[len(folder) + 1 :]) for folder, some in ONLY.items())


def files():
    out = {}
    for folder, names, some in os.walk(HOME):
        here = Path(folder).relative_to(HOME)
        names[:] = [n for n in names if wanted(here / n) and not (Path(folder) / n).is_symlink()]
        if not names and not some and len(here.parts) > 2 and not here.parts[0].startswith("."):
            out[f"empty folder {here}"] = True
        for name in some:
            path = here / name
            whole = HOME / path
            if not wanted(path) or whole.is_symlink() or not whole.is_file() or name.endswith((".lock", "~", ".log", "-shm", "-wal", "-journal", ".msf")) or name.startswith((".goutputstream", ".~")):
                continue
            try:
                out[f"file {path}"] = whole.stat().st_size > 0
                out |= {f"{path}: {key}": value for key, value in inner(whole).items()}
            except (OSError, sqlite3.Error, ValueError, KeyError, IndexError, struct.error):
                continue
    return out


def noise(ask):
    """Which of these names belong to what programs write down by themselves."""
    return {"noise": [name for name in ask["names"] if BESIDES.search(name)]}


def keep(ask):
    return {"kept": {SHOTS.sub("vlcsnap", name): CHANCE.sub("~", value) if isinstance(value, str) else value for name, value in (settings() | files() | sent()).items() if not BESIDES.search(name)}}
