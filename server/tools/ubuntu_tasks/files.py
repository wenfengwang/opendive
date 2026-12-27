"""Makes the home folder of an invented person from what a model wrote (contents.py): real files, and a description of what is where in them.

    <out>/<name>/home/...     the files
    <out>/<name>/files.json   {"lang", "today", "me", "short", "files": {path: description}}

What a spreadsheet, a text or a set of slides holds is described the way office.py makes it, so that a program can name any place in it.
"""

import io
import json
import random
import struct
import zipfile
import zlib
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path, PurePath
from string import ascii_lowercase
from typing import Any

import numpy as np
from task_maker import spoken

from . import whole_texts
from .desk import Office

Row = dict[str, Any]

FOLDERS = ("Documents", "Downloads", "Pictures", "Desktop")
ZOOM = 210
CORRECTIONS = {"en": ("Corrections", "New numbers", "Changes to enter", "Updated figures"), "zh": ("更正", "新数据", "待修改", "数字更新")}
OVERVIEWS = {"en": ("Overview", "For the report", "Summary"), "zh": ("概览", "汇报用表", "汇总")}
MONTHS = {"en": "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(), "zh": [f"{n}月" for n in range(1, 13)]}
TOTALS = {"en": ("Total", "Totals", "Sum"), "zh": ("合计", "总计")}
# How many entries a diary has.
DIARIES = (65, 90, 130, 180, 260, 400, 600, 800)
# LibreOffice turns 1/2, 1/4 and 3/4 into one sign each.
INCHES = [f"{a}/{b}" for b in (8, 16) for a in range(1, 12, 2) if a < b]
LINES = {"en": ("{name}: {heading} is now {value}", "{name} - {heading}: {value}", "{heading} of {name}: {value}"), "zh": ("{name}：{heading}改为{value}", "{name}的{heading}：{value}", "{name}，{heading}更新为{value}")}


def letter(i: int) -> str:
    return (letter(i // 26 - 1) if i >= 26 else "") + chr(65 + i % 26)


def filled(column: Row, today: date, rng: random.Random) -> Any:
    match column["kind"]:
        case "number":
            value = round(rng.uniform(column["lowest"], column["highest"]), column["decimals"])
            return value if column["decimals"] else int(value)
        case "date":
            return (today - timedelta(days=rng.randrange(1, 240))).isoformat()
        case "choice":
            return rng.choice(column["values"])
        case _:
            return rng.choice(column["values"]) if rng.random() < 0.6 else ""


def tab(name: str, headings: list[str], rows: list[list[Any]], title: str = "") -> Row:
    """`top` is the number of the row with the headings. The first tab of a file also has the "labels" that formulas can use, and what is "corrected" in another file."""
    return {"name": name, "title": title, "top": 3 if title else 1, "headings": headings, "rows": rows}


def sheet(plan: Row, labels: Row, today: date, rng: random.Random) -> Row:
    rows = [[name, *(filled(c, today, rng) for c in plan["columns"])] for name in plan["rows"]]
    first = tab(plan["tab"], [plan["heading"], *(c["heading"] for c in plan["columns"])], rows, plan.get("title", "")) | {"labels": labels}
    return {"kind": "xlsx", "tabs": [first, *(tab(t["tab"], t["headings"], t["rows"]) for t in (plan["second"], plan["third"]))]}


def by_month(t: Row, lang: str, today: date, rng: random.Random) -> None:
    """One of the columns with numbers becomes several, one for each month."""
    some = [c for c in range(1, len(t["headings"])) if all(isinstance(row[c], int | float) for row in t["rows"])]
    if not some:
        return
    c, many = rng.choice(some), rng.randint(4, 6)
    head, whole = t["headings"][c], all(isinstance(row[c], int) for row in t["rows"])
    moved = lambda v: round(v * rng.uniform(0.7, 1.3)) if whole else round(v * rng.uniform(0.7, 1.3), 2)
    t["rows"] = [[*row[:c], *(moved(row[c]) for _ in range(many)), *row[c + 1 :]] for row in t["rows"]]
    t["headings"] = [*t["headings"][:c], *(MONTHS[lang][(today.month - many + n) % 12] for n in range(many)), *t["headings"][c + 1 :]]
    if not t["title"]:
        t |= {"title": head, "top": 3}
    known = t["labels"]
    t["labels"] = {"numbers": [x for x in known["numbers"] if x["column"] != head], "choices": known["choices"], "product": None if head in (known["product"] or {}).values() else known["product"]}


def with_gaps(t: Row, rng: random.Random) -> None:
    """Some cells of one column with numbers and of one with words are still empty."""
    numbers = [c for c in range(1, len(t["headings"])) if all(isinstance(row[c], int | float) for row in t["rows"])]
    words = [c for c in range(1, len(t["headings"])) if c not in numbers and all(row[c] != "" for row in t["rows"])]
    for some in (numbers if len(numbers) > 1 else [], words):
        if some and rng.random() < 0.8:
            c = rng.choice(some)
            for r in rng.sample(range(min(len(t["rows"]), 140)), rng.randint(2, 5)):
                t["rows"][r][c] = ""


def with_totals(t: Row, lang: str, rng: random.Random) -> None:
    """A last row with sums, some of which are still missing."""
    numbers = [c for c in range(1, len(t["headings"])) if any(row[c] != "" for row in t["rows"]) and all(isinstance(row[c], int | float) for row in t["rows"] if row[c] != "")]
    if not numbers:
        return
    done = rng.sample(numbers, rng.randrange(len(numbers)))
    first, last = t["top"] + 1, t["top"] + len(t["rows"])
    t["below"] = [[rng.choice(TOTALS[lang]), *(f"=SUM({letter(c)}{first}:{letter(c)}{last})" if c in done else "" for c in range(1, len(t["headings"])))]]


def lived_in(t: Row, lang: str, today: date, rng: random.Random) -> Row:
    """A table as people keep them, with months next to each other, cells that nobody has filled in yet and a row with totals."""
    if rng.random() < 0.45:
        by_month(t, lang, today, rng)
    with_gaps(t, rng)
    if rng.random() < 0.5:
        with_totals(t, lang, rng)
    return t


def diary(plan: Row, labels: Row, lang: str, today: date, rng: random.Random) -> Row | None:
    """A long list with an entry for every time, in which the same names come again and again, the oldest first."""
    dates = [c["heading"] for c in plan["columns"] if c["kind"] == "date"]
    if not dates:
        return None
    many = rng.choice(DIARIES) + rng.randint(-5, 5)
    others = [c for c in plan["columns"] if c["kind"] != "date"]
    days = sorted(rng.randrange(1, max(200, many // 2)) for _ in range(many))
    rows = [[(today - timedelta(days=d)).isoformat(), rng.choice(plan["rows"]), *(filled(c, today, rng) for c in others)] for d in reversed(days)]
    t = tab(plan["tab"], [dates[0], plan["heading"], *(c["heading"] for c in others)], rows) | {"labels": labels, "diary": True}
    with_gaps(t, rng)
    if rng.random() < 0.3:
        with_totals(t, lang, rng)
    return {"kind": "xlsx", "tabs": [t]}


def with_codes(plan: Row, today: date, rng: random.Random) -> Row:
    """A list with what the program takes for a number or a date as soon as somebody types it, such as 0042 or 3/8, or goes on with by itself. In some of these cells nothing stands yet, and "codes" says what belongs there."""
    names, many, digits, steps = plan["entries"], len(plan["entries"]), rng.choice((3, 4, 4, 5)), rng.randint(5, 12)
    short, long = [*plan["places"]], [*plan["places"].values()]
    meant = rng.sample(short, 2)
    values = {
        "zeros": [f"{n:0{digits}d}" for n in rng.sample(range(1, 10 ** (digits - 1)), many)],
        "parts": [rng.choice(INCHES) if plan["sizes"] == "inches" else f"{rng.randrange(1, steps)}/{steps}" for _ in names],
        "version": [f"{rng.randint(1, 5)}.{rng.choice(('0', '10', '20', '1', '2', '4', '12'))}" for _ in names],
        "month": [f"{rng.choice(spoken.MONTHS)} {today.year - rng.randrange(3)}" for _ in names],
        "count": [rng.randint(1, 40) for _ in names],
        "place": [rng.choice([*long, *(s for s in short if s not in meant)]) for _ in names],
    }
    order = rng.sample(some := [k for k in values if k in plan], len(some))
    rows, out = [[name, *(values[k][r] for k in order)] for r, name in enumerate(names)], {}
    for kind in (k for k in order if k != "count"):
        c = order.index(kind) + 1
        for n, r in enumerate(rng.sample(range(4, many), 2)):
            if kind == "version":
                rows[r][c] = f"{rng.randint(1, 5)}.{rng.choice(('0', '10', '20', '30'))}"
            if kind == "place":
                rows[r][c], rows[n + rng.randrange(0, 4, 2)][c] = meant[n], plan["places"][meant[n]]
            out[f"{letter(c)}{r + 2}"] = {"kind": kind, "value": rows[r][c]}
            rows[r][c] = ""
    return {"kind": "xlsx", "tabs": [tab(plan["tab"], [plan["heading"], *(plan[k] for k in order)], rows) | {"codes": out}]}


def cells(t: Row) -> Row:
    out = {"A1": t["title"]} if t["title"] else {}
    for r, row in enumerate([t["headings"], *t["rows"], *t.get("below", ())], t["top"]):
        out |= {f"{letter(c)}{r}": value for c, value in enumerate(row) if value != ""}
    return out


def wide(texts: list[Any]) -> int:
    """How wide a column has to be for these texts, in hundredths of a millimetre. A Chinese character takes twice as much."""
    return min(9000, 500 + ZOOM * max(sum(2 if ord(c) > 0x2E80 else 1 for c in str(t)) for t in texts))


def made(file: Row) -> Row:
    """The description as office.py wants it."""
    if file["kind"] == "xlsx":
        return {"sheets": [{"name": t["name"], "cells": cells(t), "widths": {letter(c): wide([t["headings"][c], *(r[c] for r in t["rows"])]) for c in range(len(t["headings"]))}} for t in file["tabs"]]}
    return {"blocks": file["blocks"]} if file["kind"] == "docx" else {"slides": file["slides"]}


def document(plan: Row, rng: random.Random) -> Row:
    blocks: list[Row] = [{"style": "Title", "words": plan["title"]}]
    with_table = rng.randrange(1, len(plan["parts"]))
    for n, part in enumerate(plan["parts"]):
        blocks.append({"style": "Heading 1", "words": part["heading"]})
        blocks += [{"words": " ".join(p.split())} for p in part["paragraphs"]]
        how = rng.choice(("bullets", "bullets", "numbers"))
        blocks += [{"list": how, "words": p} for p in part["points"]]
        if n == with_table:
            blocks.append({"table": plan["table"]})
    return {"kind": "docx", "blocks": blocks}


def another(t: Row, r: int, c: int, rng: random.Random) -> Any:
    """What could just as well stand in this cell: a number of the same size, or a word from the same column."""
    others = [row[c] for row in t["rows"] if row[c] not in ("", t["rows"][r][c])]
    if not others:
        return None
    value = rng.choice(others)
    if not isinstance(value, int | float):
        return value
    moved = value * rng.uniform(0.8, 1.25)
    return round(moved) if isinstance(value, int) else round(moved, max(len(str(v).partition(".")[2]) for v in others[:20]))


def few_words(t: Row) -> list[int]:
    """The columns with short words that come up again and again, such as a status."""
    return [c for c in range(1, len(t["headings"])) if len(some := {row[c] for row in t["rows"]} - {""}) <= 8 and all(isinstance(v, str) and len(v) <= 24 for v in some)]


def with_numbers(t: Row) -> list[int]:
    return [c for c in range(1, len(t["headings"])) if any(row[c] != "" for row in t["rows"]) and all(isinstance(row[c], int | float) for row in t["rows"] if row[c] != "")]


def corrections(sheet_file: Row, name: str, lang: str, rng: random.Random) -> Row:
    """A text with new numbers, and some new words, for rows of the first tab. The tab gets to know them as "corrected", by cell."""
    t = sheet_file["tabs"][0]
    line, title = rng.choice(LINES[lang]), f"{name}: {t['name']}" if lang == "en" else f"{t['name']}{name}"
    blocks, t["corrected"] = [{"style": "Title", "words": title}], {}
    for r in sorted(rng.sample(range(len(t["rows"])), rng.randint(7, 11))):
        some = with_numbers(t) if rng.random() < 0.7 or not few_words(t) else few_words(t)
        c = rng.choice(some)
        value = next((v for _ in range(20) if (v := another(t, r, c, rng)) not in (None, t["rows"][r][c])), None)
        if value is not None:
            t["corrected"][f"{letter(c)}{t['top'] + 1 + r}"] = {"value": value, "what": "word" if isinstance(value, str) else "number", "line": len(blocks), "which": "new"}
            blocks.append({"list": "bullets", "words": line.format(name=t["rows"][r][0], heading=t["headings"][c], value=value)})
    return {"kind": "docx", "blocks": blocks}


def overview(sheet_file: Row, kind: str, title: str, source: str, rng: random.Random) -> Row | None:
    """A short table with some rows and columns of the first tab of another file, in which some cells are still empty. Those are "corrected" as well."""
    t = sheet_file["tabs"][0]
    names = [row[0] for row in t["rows"]]
    numbers, words = with_numbers(t), few_words(t)
    some = [row for row in t["rows"] if names.count(row[0]) == 1]
    if not numbers or len(some) < 5:
        return None
    columns = sorted([*rng.sample(numbers, min(rng.choice((1, 2)), len(numbers))), *rng.sample(words, min(1, len(words)))])
    rows = [[row[0], *(row[c] for c in columns)] for row in sorted(rng.sample(some, min(len(some), rng.randint(5, 8))), key=some.index)]
    headings = [t["headings"][c] for c in (0, *columns)]
    places = [(r, c) for r in range(len(rows)) for c in range(1, len(headings)) if rows[r][c] != ""]
    missing = {}
    for r, c in sorted(rng.sample(places, min(len(places), max(3, len(places) // 2)))):
        value = rows[r][c]
        missing[f"{letter(c)}{r + 2}"] = {"value": value, "what": "word" if isinstance(value, str) else "number", "words": value if isinstance(value, str) else f"{value:.10g}", "which": "missing", "file": PurePath(source).stem, "path": source}
        rows[r][c] = ""
    if kind == "xlsx":
        # The share of each row in the whole, as a part of one.
        for x in t.get("labels", {}).get("numbers", ())[:1]:
            whole = {row[0]: row[t["headings"].index(x["column"])] or 0 for row in t["rows"]}
            headings, rows = [*headings, x["share"]], [[*row, round(whole[row[0]] / (sum(whole.values()) or 1), 3)] for row in rows]
        return {"kind": kind, "tabs": [tab(title, headings, rows) | {"corrected": missing}]}
    return {"kind": kind, "blocks": [{"style": "Title", "words": title}, {"table": [headings, *([str(v) if isinstance(v, str) else f"{v:.10g}" for v in row] for row in rows)], "corrected": missing}]}


def picture(rng: random.Random, width: int = 640, height: int = 420) -> bytes:
    """A plain landscape: sky, a sun and hills."""
    y, x = np.mgrid[0:height, 0:width]
    color = lambda *ranges: np.array([rng.randrange(*r) for r in ranges], np.uint8)
    out = np.empty((height, width, 3), np.uint8)
    out[:] = color((110, 200), (160, 220), (200, 250))
    out[(x - rng.randrange(80, width - 80)) ** 2 + (y - rng.randrange(60, 160)) ** 2 < rng.randrange(28, 60) ** 2] = color((225, 255), (170, 230), (60, 140))
    for level in (0.55, 0.72):
        hill = height * level + rng.uniform(18, 50) * np.sin(x / rng.uniform(50, 120) + rng.uniform(0, 6))
        out[y > hill] = color((40, 140), (90, 170), (40, 120))
    chunk = lambda kind, data: struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    lines = b"".join(b"\0" + row.tobytes() for row in out)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(lines, 6)) + chunk(b"IEND", b"")


def page(words: str) -> bytes:
    """A PDF with one page. Its words are only there to make every file different."""
    text = words.encode("ascii", "replace").replace(b"(", b"").replace(b")", b"").replace(b"\\", b"")
    stream = b"BT /F1 18 Tf 72 760 Td (" + text + b") Tj ET"
    parts = [b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count 1>>", b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>",
             b"<</Length %d>>stream\n%s\nendstream" % (len(stream), stream), b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"]
    out, places = b"%PDF-1.4\n", []
    for n, part in enumerate(parts, 1):
        places.append(len(out))
        out += b"%d 0 obj%s\nendobj\n" % (n, part)
    table = b"".join(b"%010d 00000 n \n" % at for at in places)
    return out + b"xref\n0 6\n0000000000 65535 f \n" + table + b"trailer<</Size 6/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % len(out)


def zipped(files: Row) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0)), data)
    return out.getvalue()


def person(plan: Row, world: Path, rng: random.Random) -> tuple[dict[str, Row], dict[str, bytes]]:
    """Where everything is: the files LibreOffice has to make, and all others with what is in them."""
    today, short = date.fromisoformat(plan["today"]), plan["short"]
    folders = rng.sample(short["folders"][:4], 3)
    work, home = f"Documents/{folders[0]}", f"Documents/{folders[1]}"
    place = lambda usual: rng.choice((usual, usual, usual, "Documents", "Desktop", "Downloads"))
    office = {
        f"{work}/{plan['sheet_long']['file']}.xlsx": sheet(plan["sheet_long"], plan["labels"]["sheet_long"], today, rng),
        f"{place(home)}/{plan['sheet_short']['file']}.xlsx": sheet(plan["sheet_short"], plan["labels"]["sheet_short"], today, rng),
        f"{place(work)}/{plan['text_work']['file']}.docx": document(plan["text_work"], rng),
        f"{place(home)}/{plan['text_home']['file']}.docx": document(plan["text_home"], rng),
        f"{place(work)}/{plan['slides']['file']}.pptx": {"kind": "pptx", "slides": [{"title": plan["slides"]["title"], "subtitle": plan["slides"]["subtitle"]}, *plan["slides"]["slides"]]},
    }
    first, name = next(iter(office)), rng.choice(CORRECTIONS[plan["lang"]])
    for path in [*office][:2]:
        lived_in(office[path]["tabs"][0], plan["lang"], today, rng)
    note = f"{place(work)}/{name}.docx"
    office[note] = corrections(office[first], name, plan["lang"], rng)
    for corrected in office[first]["tabs"][0]["corrected"].values():
        corrected |= {"file": name, "path": note}
    others: dict[str, bytes] = {}
    photos = json.loads((world / "photos.json").read_text(encoding="utf-8")) if (world / "photos.json").exists() else {}
    for photo in rng.sample(some := photos.get("photos", []), min(7, len(some))):
        name = "".join(c for c in photo.get("title") or photo.get("caption") or photo["id"] if c not in '/\\:*?"<>|.')[:40].strip()
        others[f"Pictures/{name}.png"] = picture(rng)
    for file in json.loads((world / "drive.json").read_text(encoding="utf-8"))["files"]:
        stem, _, ending = file["name"].rpartition(".")
        where = rng.choice(("Downloads", "Downloads", "Documents", work, home, f"Documents/{folders[2]}"))
        if ending == "pdf":
            others[f"{where}/{file['name']}"] = page(f"{stem} {file.get('modified', '')}")
        elif ending in ("txt", "csv", "log"):
            others[f"{where}/{file['name']}"] = "\n".join(rng.sample(short["comments"], 4)).encode()
        elif ending in ("jpg", "png"):
            others[f"{where}/{stem}.png"] = picture(rng)
    diaries = [(where, diary(plan[kind], plan["labels"][kind], plan["lang"], today, rng)) for kind, where in (("sheet_long", work), ("sheet_short", home))]
    zipname, note, *inside = rng.sample(short["names"], 5)
    others[f"Downloads/{zipname}.zip"] = zipped({f"{name}.txt": f"{text}\n".encode() for name, text in zip(inside, short["comments"])})
    others[f"{home}/{note}.txt"] = "\n".join(short["comments"][:6]).encode()
    short["names"] = [n for n in short["names"] if n not in (zipname, note, *inside)]
    for where, d in [(where, d) for where, d in diaries if d][: max(0, len(short["names"]) - 2)]:
        office[f"{place(where)}/{(name := rng.choice(short['names']))}.xlsx"] = d
        short["names"].remove(name)
    sheets, titles = [*office][:2], rng.sample(OVERVIEWS[plan["lang"]], 2)
    for kind, title, source in zip(("docx", "xlsx"), titles, rng.sample(sheets, 2)):
        if table := overview(office[source], kind, title, source, rng):
            office[f"{place(home)}/{title}.{kind}"] = table
    if "codes" in plan:
        office[f"{place(rng.choice((work, home)))}/{plan['codes']['file']}.xlsx"] = with_codes(plan["codes"], today, rng)
    return office, {k: v for k, v in others.items() if k not in office}


def build(plan: Path, world: Path, out: Path, office: Office) -> Row:
    """Writes the home folder and its description. Raises an error if LibreOffice cannot make one of the files."""
    written, rng = json.loads(plan.read_text(encoding="utf-8")), random.Random(plan.stem)
    offices, others = person(written, world, rng)
    home = out / "home"
    for folder in FOLDERS:
        (home / folder).mkdir(parents=True, exist_ok=True)
    files: dict[str, Row] = {}
    for path, file in offices.items():
        office.ask(make=made(file), to=f"/files/made.{file['kind']}")
        data = office.get(f"made.{file['kind']}")
        others[path], files[path] = whole_texts.workbook(data)[0] if file["kind"] == "xlsx" else data, file
    for path, data in others.items():
        (home / path).parent.mkdir(parents=True, exist_ok=True)
        (home / path).write_bytes(data)
        files.setdefault(path, {"kind": path.rsplit(".", 1)[1]})
    read = lambda name: json.loads((world / name).read_text(encoding="utf-8"))
    me = {"name": read("people.json")["me"]["name"], "job": read("world.json")["life"]["job"]}
    known = {"lang": written["lang"], "today": written["today"], "me": me, "short": written["short"], "files": dict(sorted(files.items()))}
    (out / "files.json").write_text(json.dumps(known, ensure_ascii=False, indent=1), encoding="utf-8")
    return known


def one(plan: Path, worlds: Path, out: Path) -> str:
    with Office() as office:
        try:
            build(plan, worlds / plan.stem.rstrip(ascii_lowercase), out / plan.stem, office)
        except ValueError as problem:
            return f"{plan.stem}: {problem}"
    return ""


def write(plans: Path, worlds: Path, out: Path, at_once: int) -> None:
    """The home folders of everybody whose contents are written and who has none yet."""
    some = [p for p in sorted(plans.glob("*.json")) if not (out / p.stem / "files.json").exists()]
    with ThreadPoolExecutor(at_once) as pool:
        for problem in pool.map(lambda plan: one(plan, worlds, out), some):
            if problem:
                print(problem, flush=True)
    print(f"{len([*out.glob('*/files.json')])} home folders")
