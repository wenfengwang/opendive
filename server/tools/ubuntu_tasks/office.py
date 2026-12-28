"""LibreOffice without a screen. It makes files, uses the functions of its own menus on them, and lists everything that a saved file holds.

Runs in the Ubuntu image, which has python3-uno, and answers every line of JSON with one line of JSON:

    {"make": {...}, "to": "a.docx"}                    a new file with these contents
    {"open": "a.docx", "steps": [...], "to": "b.docx"}  what is in the file after these steps, saved the way a user saves it
    {"open": "a.docx"}                                  what is in the file

A step is {"at": place, "command": "Bold", "args": {...}} for a function of the menus, or {"at": place, "set": {...}} for what a dialog
sets. Some have a name of their own in STEPS. What is in a file comes as {"facts": {name: value}}, or {"error": why}.

`office.py here PIPE` takes {"file": "/path/a.docx", "steps": [...]} instead, for a file that is open in the LibreOffice that listens to this pipe.
"""

import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import zipfile
from pathlib import Path

import uno
from com.sun.star.awt import Point, Rectangle, Size
from com.sun.star.beans import PropertyValue, UnknownPropertyException
from com.sun.star.lang import Locale
from com.sun.star.sheet.CellFlags import FORMATTED
from com.sun.star.style import LineSpacing
from com.sun.star.table import TableSortField
from com.sun.star.uno import RuntimeException

FILTERS = {"xlsx": "Calc MS Excel 2007 XML", "docx": "MS Word 2007 XML", "pptx": "Impress MS PowerPoint 2007 XML", "odp": "impress8"}
# A pptx file does not hold that only the Western letters of a text are bold, which leaves a Chinese text as it was.
KEPT_AS = {"pptx": "odp"}
FACTORIES = {"xlsx": "scalc", "docx": "swriter", "pptx": "simpress"}
SECONDS = 60.0
# Names that LibreOffice gives anew each time, and what follows from other facts.
NOISE = re.compile(r"AutoStyleName|Rsid|ParaIdentifier|ListId|ListAutoFormat|LinkTarget|^(TextTable|TextFrame|TextSection|Cell|TextField|Footnote|Endnote|TextUserDefinedAttributes|UserDefinedAttributes"
                   r"|ParaInteropGrabBag|CharInteropGrabBag|CharShadingValue|InteropGrabBag|FormulaResultType2|FormatID|AbsoluteName|FormulaLocal|FrameRect|Size|Position|AnchorPosition|StreamName|ZOrder|NavigationOrder|UINameSingular|UINamePlural|GridLines)$")


# Names that every saving counts anew.
NUMBERED = re.compile(r"^(WWNum|ListLabel )\d+$")


def named(**values):
    return tuple(PropertyValue(Name=name, Value=value) for name, value in values.items())


class Office:
    how = ("--headless", "--invisible")

    def __init__(self, folder):
        self.folder = Path(folder)
        self.process = None

    def start(self):
        pipe = f"office{os.getpid()}"
        self.process = subprocess.Popen(["soffice", *self.how, "--norestore", f"--accept=pipe,name={pipe};urp", f"-env:UserInstallation=file://{self.folder}/profile"],
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        self.connect(pipe)

    def connect(self, pipe):
        local = uno.getComponentContext()
        resolver = local.ServiceManager.createInstanceWithContext("com.sun.star.bridge.UnoUrlResolver", local)
        end = time.monotonic() + 60
        while True:
            try:
                context = resolver.resolve(f"uno:pipe,name={pipe};urp;StarOffice.ComponentContext")
                break
            except Exception:
                if time.monotonic() > end:
                    raise
                time.sleep(0.1)
        make = context.ServiceManager.createInstanceWithContext
        self.desktop = make("com.sun.star.frame.Desktop", context)
        self.dispatcher = make("com.sun.star.frame.DispatchHelper", context)
        self.graphics = make("com.sun.star.graphic.GraphicProvider", context)
        self.toolkit = make("com.sun.star.awt.Toolkit", context)

    def stop(self):
        if self.process:
            try:
                os.killpg(self.process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            self.process.wait()
            self.process = None

    def open(self, path):
        """Opens a copy, because functions of the menus do nothing to a file that cannot be written. Those for slides need the whole window."""
        copy = self.folder / f"in.{path.rsplit('.', 1)[1]}"
        shutil.copyfile(path, copy)
        return self.desktop.loadComponentFromURL(f"file://{copy}", "_blank", 0, ())

    def new(self, kind):
        return self.desktop.loadComponentFromURL(f"private:factory/{FACTORIES[kind]}", "_blank", 0, ())

    def save(self, doc, path):
        doc.storeToURL(f"file://{path}", named(FilterName=FILTERS[path.rsplit(".", 1)[1]]))

    def picture(self, path):
        return self.graphics.queryGraphic(named(URL=f"file://{path}"))

    def answer(self, ask):
        """Every file is saved and opened again, because only what the file holds counts."""
        if "make" in ask:
            kind = ask["to"].rsplit(".", 1)[1]
            doc = self.new(kind)
            MAKERS[kind](self, doc, ask["make"])
        else:
            doc = self.open(ask["open"])
        for step in ask.get("steps", ()):
            do(self, doc, step)
        if "make" in ask or "steps" in ask:
            kind = ask.get("to", ask.get("open")).rsplit(".", 1)[1]
            to = ask.get("to") or str(self.folder / f"out.{KEPT_AS.get(kind, kind)}")
            self.save(doc, to)
            doc.close(True)
            doc = self.open(to)
        found = facts(doc)
        if "sheets" in found:
            found |= results(doc)
        doc.close(True)
        return found | (untold(self.folder / "in.xlsx", found) if "sheets" in found else {})


def untold(path, found):
    """What only the file tells: the little arrows of the headings, and the color of a protected tab. LibreOffice protects the sheet before it colors the tab, and then leaves it as it is."""
    out = {}
    with zipfile.ZipFile(path) as z:
        for n, name in enumerate(found["sheets"], 1):
            sheet = z.read(f"xl/worksheets/sheet{n}.xml").decode()
            out[f"sheet {name}.filter"] = re.findall(r"<autoFilter.*?(?:/>|</autoFilter>)", sheet, re.DOTALL)
            if found[f"sheet {name}.protected"] and (color := re.search(r'<tabColor [^>]*rgb="..([0-9A-Fa-f]{6})"', sheet)):
                out[f"sheet {name}.TabColor"] = int(color[1], 16)
    return out


def plain(value, depth=0):
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, str):
        return NUMBERED.sub(r"\1", value)
    if isinstance(value, float):
        return round(value, 6)
    if isinstance(value, uno.Enum):
        return value.value
    if isinstance(value, uno.ByteSequence):
        return hashlib.sha256(value.value).hexdigest()[:16]
    if isinstance(value, tuple):
        return [plain(x, depth + 1) for x in value]
    if hasattr(value, "__pyunostruct__") or type(value).__module__.startswith("com.sun.star"):
        if isinstance(value, PropertyValue):
            return [value.Name, plain(value.Value, depth + 1)]
        return re.sub(r"\((?:long|short|hyper|double|byte|string|boolean|float|unsigned \w+)\)", "", str(value))
    if hasattr(value, "getByIndex") and hasattr(value, "Count") and depth < 2:
        return [plain(value.getByIndex(i), depth + 1) for i in range(value.Count)]
    return None


def properties(x, *without):
    """All that can be read of an object, by the names LibreOffice uses."""
    names = [p.Name for p in x.PropertySetInfo.Properties if not NOISE.search(p.Name) and p.Name not in without]
    try:
        values = x.getPropertyValues(tuple(names))
    except Exception:
        values = []
        for name in names:
            try:
                values.append(x.getPropertyValue(name))
            except Exception:
                values.append(None)
    return {name: v for name, value in zip(names, values) if (v := plain(value)) is not None}


def column(i):
    return (column(i // 26 - 1) if i >= 26 else "") + chr(65 + i % 26)


def cell_name(address):
    return f"{column(address.Column)}{address.Row + 1}"


def range_name(a):
    return f"{column(a.StartColumn)}{a.StartRow + 1}:{column(a.EndColumn)}{a.EndRow + 1}"


def facts(doc):
    out = {}
    add = lambda name, values: out.update({f"{name}.{k}": v for k, v in values.items()})
    if doc.supportsService("com.sun.star.sheet.SpreadsheetDocument"):
        sheet_facts(doc, out, add)
    elif doc.supportsService("com.sun.star.text.TextDocument"):
        text_facts(doc, out, add)
    else:
        slide_facts(doc, out, add)
    return out


OF_COLUMNS = ("IsStartOfNewPage", "IsVisible", "Width")
# Of every part of the words in a cell. compare.py has the same list.
OF_PARTS = ("CharWeight", "CharPosture", "CharUnderline", "CharColor", "CharHeight", "CharFontName", "CharStrikeout", "CharShadowed", "CharContoured")


def sheet_facts(doc, out, add):
    formats = doc.NumberFormats
    out["sheets"] = list(doc.Sheets.ElementNames)
    out["names"] = {n.Name: n.Content for n in (doc.NamedRanges.getByIndex(i) for i in range(doc.NamedRanges.Count))}
    out["pivots"] = []
    # Whether rows are frozen, lines are shown and which sheet is open is only known to the window. For frozen rows, the "twips" are their number.
    window = {v.Name: v.Value for v in (doc.ViewData.getByIndex(0) if doc.ViewData and doc.ViewData.Count else ())}
    shown = {name: {v.Name: v.Value for v in window["Tables"].getByName(name)} for name in window["Tables"].ElementNames} if "Tables" in window else {}
    for sheet in doc.Sheets:
        at = f"sheet {sheet.Name}"
        cursor = sheet.createCursor()
        cursor.gotoEndOfUsedArea(False)
        last = cursor.RangeAddress
        add(at, {k: getattr(sheet, k) for k in ("IsVisible", "TabColor", "PageStyle")})
        out[f"{at}.protected"] = sheet.isProtected()
        out["pivots"] += pivot_facts(doc, sheet, last)
        out[f"{at}.print"] = [range_name(a) for a in sheet.PrintAreas]
        look = shown.get(sheet.Name, {})
        out[f"{at}.frozen"] = [look.get(f"{way}Split{what}") for way in ("Horizontal", "Vertical") for what in ("Mode", "PositionTwips")]
        out[f"{at}.lines"] = look.get("ShowGrid")
        columns, rows = sheet.Columns, sheet.Rows
        for i in range(last.EndColumn + 3):
            add(f"{at}.{column(i)}", dict(zip(OF_COLUMNS, columns[i].getPropertyValues(OF_COLUMNS))))
        for i in range(last.EndRow + 3):
            height, page, seen, fits = rows[i].getPropertyValues(("Height", "IsStartOfNewPage", "IsVisible", "OptimalHeight"))
            add(f"{at}.{i + 1}", {"Height": None if fits else height, "IsVisible": seen, "IsStartOfNewPage": page})
        alike = sheet.UniqueCellFormatRanges
        for i in range(alike.Count):
            ranges = alike[i]
            look = properties(ranges, "NumberFormat", "FormulaResultType2")
            look["NumberFormat"] = formats.getByKey(ranges.NumberFormat).FormatString
            for a in ranges.RangeAddresses:
                for r in range(a.StartRow, min(a.EndRow, last.EndRow + 2) + 1):
                    for k in range(a.StartColumn, min(a.EndColumn, last.EndColumn + 2) + 1):
                        add(f"{at}.{column(k)}{r + 1}", look)
        # LibreOffice is asked for a whole sheet at once wherever it can answer that, because asking for every cell takes most of the time.
        area = sheet.getCellRangeByPosition(0, 0, last.EndColumn, last.EndRow)
        written = {(r, k): formula for r, row in enumerate(area.FormulaArray) for k, formula in enumerate(row)}
        out |= {f"{at}.{column(k)}{r + 1}": formula for (r, k), formula in written.items()}
        merged = {}
        for r in range(last.EndRow + 1) if area.IsMerged else ():
            if sheet.getCellRangeByPosition(0, r, last.EndColumn, r).IsMerged:
                for cell in (sheet.getCellByPosition(k, r) for k in range(last.EndColumn + 1)):
                    if cell.IsMerged:
                        c = sheet.createCursorByRange(cell)
                        c.collapseToMergedArea()
                        merged[cell_name(cell.CellAddress)] = range_name(c.RangeAddress)
        out[f"{at}.merged"] = merged
        # Only these can have links, several looks or several lines.
        edited = {(r, k) for a in area.queryContentCells(FORMATTED).RangeAddresses for r in range(a.StartRow, a.EndRow + 1) for k in range(a.StartColumn, a.EndColumn + 1)}
        for r, k in sorted(edited | {place for place, words in written.items() if "\n" in words}):
            cell = sheet.getCellByPosition(k, r)
            if cell.Type.value != "TEXT":
                continue
            if links := [f.URL for f in (cell.TextFields.getByIndex(i) for i in range(cell.TextFields.Count)) if hasattr(f, "URL")]:
                out[f"{at}.{column(k)}{r + 1}.links"] = links
            portions = [[p.String, *(plain(getattr(p, n)) for n in OF_PARTS)] for q in cell for p in q]
            if len(portions) > 1:
                out[f"{at}.{column(k)}{r + 1}.portions"] = portions
        out[f"{at}.comments"] = {cell_name(n.Position): n.String for n in (sheet.Annotations.getByIndex(i) for i in range(sheet.Annotations.Count))}
        for i in range(sheet.Charts.Count):
            chart_facts(sheet.Charts.getByIndex(i), f"{at}.chart {i}", out, add)
        for i in range(sheet.DrawPage.Count):
            shape = sheet.DrawPage[i]
            if shape.ShapeType not in ("com.sun.star.drawing.OLE2Shape", "com.sun.star.drawing.CaptionShape"):
                shape_facts(shape, f"{at}.shape {i}", out, add)
        kinds = sheet.ConditionalFormats.ConditionalFormats if hasattr(sheet, "ConditionalFormats") else ()
        out[f"{at}.conditions"] = [[f.Range.RangeAddressesAsString, [plain(properties(f.getByIndex(i))) for i in range(f.Count)]] for f in kinds]
    ranges = doc.DatabaseRanges
    for name in ranges.ElementNames:
        r = ranges.getByName(name)
        fields = [[f.Field, f.Operator.value, f.IsNumeric, f.NumericValue, f.StringValue] for f in r.FilterDescriptor.FilterFields]
        out[f"filter {r.DataArea.Sheet} {range_name(r.DataArea)}"] = [r.AutoFilter, fields]


EDGES = (-1, -2)


def results(doc):
    """What every formula gives, also with other numbers and words in the cells it may look at. Two formulas that always give the same are the same."""
    areas = {}
    for sheet in doc.Sheets:
        cursor = sheet.createCursor()
        cursor.gotoEndOfUsedArea(True)
        areas[sheet.Name] = sheet.getCellRangeByPosition(0, 0, cursor.RangeAddress.EndColumn, cursor.RangeAddress.EndRow)
    written = {name: area.FormulaArray for name, area in areas.items()}
    places = [(name, r, c) for name, cells in written.items() for r, row in enumerate(cells) for c, cell in enumerate(row) if cell.startswith("=")]
    if not places:
        return {}
    asked = {word.casefold() for name, r, c in places for word in re.findall('"([^"]+)"', written[name][r][c])}
    seen = [[] for _ in places]
    for turn, factor in ((0, 1.0), (1, 1.1), (3, 0.8), *((edge, 1.0) for edge in EDGES)):
        if turn:
            for name, area in areas.items():
                area.FormulaArray = tuple(zip(*(moved(column, turn, factor, asked) for column in zip(*written[name]))))
            doc.calculateAll()
        # An error comes as nothing.
        shown = {name: area.DataArray for name, area in areas.items()}
        for given, (name, r, c) in zip(seen, places):
            now = shown[name][r][c]
            given.append(f"error {areas[name].getCellByPosition(c, r).Error}" if now is None else now if isinstance(now, str) else round(now, 6))
    return {f"sheet {name}.{column(c)}{r + 1}": {"formula": given} for given, (name, r, c) in zip(seen, places)}


def moved(cells, turn, factor, asked):
    """A column with its numbers changed and moved on, and with the words that stand there more than once moved on. At the EDGES only the first and
    the last cell change, to very small and large numbers and to a word that a formula asks for, which shows whether it looks at them."""
    def number(cell):
        try:
            return float(cell)
        except ValueError:
            return None

    out = list(cells)
    numbers = [i for i, cell in enumerate(cells) if number(cell) is not None]
    words = [i for i, cell in enumerate(cells) if cell and not cell.startswith("=") and number(cell) is None and cells.count(cell) > 1]
    if turn in EDGES:
        if numbers:
            out[numbers[0]], out[numbers[-1]] = ("-1000003", "1000033")[:: 1 if turn == EDGES[0] else -1]
        if some := sorted({cells[i] for i in words if cells[i].casefold() in asked}):
            out[words[0]], out[words[-1]] = some[0], some[-1]
        return out
    for some, value in ((numbers, lambda j: repr(round(number(cells[j]) * factor, 4))), (words, lambda j: cells[j])):
        by = turn % max(1, len(some))
        for i, j in zip(some, some[by:] + some[:by]):
            out[i] = value(j)
    return out


def chart_facts(chart, at, out, add):
    out[f"{at}.ranges"] = [range_name(a) for a in chart.Ranges]
    inside = chart.EmbeddedObject
    out[f"{at}.series"] = series(inside)
    out[f"{at}.kind"] = inside.Diagram.DiagramType
    out[f"{at}.title"] = inside.Title.String if inside.HasMainTitle else None
    out[f"{at}.subtitle"] = inside.SubTitle.String if inside.HasSubTitle else None
    rows = [row for system in inside.FirstDiagram.CoordinateSystems for kind in system.ChartTypes if kind.ChartType.endswith(".LineChartType") for row in kind.DataSeries]
    out[f"{at}.lines"] = any(row.LineStyle.value != "NONE" for row in rows) if rows else None
    out[f"{at}.legend"] = inside.HasLegend
    for axis in ("X", "Y"):
        title = getattr(inside.Diagram, f"{axis}AxisTitle", None)
        out[f"{at}.{axis}"] = title.String if title and getattr(inside.Diagram, f"Has{axis}AxisTitle", False) else None


def series(chart):
    """What a chart shows: its kind, which way its bars go, the cells below them, and the cells and the heading of every row of bars."""
    out = []
    for system in chart.FirstDiagram.CoordinateSystems:
        below = system.getAxisByDimension(0, 0).ScaleData.Categories
        for kind in system.ChartTypes:
            rows = [[part.SourceRangeRepresentation if part else None for part in (one.Label, one.Values)] for row in kind.DataSeries for one in row.DataSequences]
            out.append([kind.ChartType.rpartition(".")[2], system.SwapXAndYAxis, below.Values.SourceRangeRepresentation if below and below.Values else None, rows])
    return out


def pivot_facts(doc, sheet, last):
    """The pivot tables that a sheet shows, and whether there is anything else on it. The field on top of a pivot table belongs to it."""
    out = []
    for table in (sheet.DataPilotTables.getByIndex(i) for i in range(sheet.DataPilotTables.Count)):
        fields = [table.DataPilotFields.getByIndex(i) for i in range(table.DataPilotFields.Count)]
        shown = {way: [f.Name if way != "DATA" else [re.sub(r"^\w+ - ", "", f.Name), f.Function.value] for f in fields if f.Orientation.value == way and f.Name != "Data"] for way in ("ROW", "COLUMN", "PAGE", "DATA")}
        a = table.OutputRange
        area = [a.StartColumn, max(0, a.StartRow - 2), a.EndColumn, a.EndRow]
        out.append({"sheet": sheet.Name, "area": area, "alone": last.EndColumn <= area[2] and last.EndRow <= area[3], "source": f"{doc.Sheets[table.SourceRange.Sheet].Name} {range_name(table.SourceRange)}", "fields": shown})
    return out


def text_facts(doc, out, add):
    blocks(doc.Text, "text", out, add)
    pages = doc.StyleFamilies.getByName("PageStyles")
    used = {}
    for name in pages.ElementNames:
        page = pages.getByName(name)
        if page.isInUse():
            used[name] = page
    for name, page in used.items():
        add(f"page {name}", properties(page, "FollowStyle", "DisplayName", "ParentStyle", "HeaderText", "FooterText"))
        out[f"page {name}.columns"] = page.TextColumns.ColumnCount
        for part in ("Header", "Footer"):
            if getattr(page, f"{part}IsOn"):
                blocks(getattr(page, f"{part}Text"), f"page {name}.{part}", out, add)
    for family in ("ParagraphStyles", "CharacterStyles"):
        styles = doc.StyleFamilies.getByName(family)
        for name in styles.ElementNames:
            style = styles.getByName(name)
            if style.isInUse() and not NUMBERED.match(name):
                add(f"style {name}", properties(style, "FollowStyle", "DisplayName"))
    for i in range(doc.DrawPage.Count):
        shape_facts(doc.DrawPage[i], f"shape {i}", out, add)
        out[f"shape {i}.at"] = paragraph_of(doc, getattr(doc.DrawPage[i], "Anchor", None))
    for kind in ("Footnotes", "Endnotes"):
        notes = getattr(doc, kind)
        for i in range(notes.Count):
            blocks(notes.getByIndex(i), f"{kind} {i}", out, add)
    out["bookmarks"] = list(doc.Bookmarks.ElementNames)
    out["tracking"] = doc.RecordChanges
    out["settings"] = [doc.TextSections.Count, doc.DocumentIndexes.Count]
    out["sections"] = [doc.TextSections.getByIndex(i).TextColumns.ColumnCount for i in range(doc.TextSections.Count)]


def paragraph_of(doc, anchor):
    """The number of the paragraph that a picture belongs to, or None if it is somewhere else, such as in a table."""
    found = None
    for n, block in enumerate(doc.Text):
        if block.supportsService("com.sun.star.text.Paragraph"):
            try:
                if doc.Text.compareRegionStarts(block.Start, anchor.Start) >= 0:
                    found = n
            except Exception:
                return None
    return found


def blocks(text, at, out, add):
    """The paragraphs and tables of a text, in order."""
    n = 0
    for n, block in enumerate(text):
        here = f"{at}.{n}"
        if not block.supportsService("com.sun.star.text.Paragraph"):
            add(here, properties(block, "TableColumnSeparators"))
            out[f"{here}.separators"] = [x.Position for x in block.TableColumnSeparators or ()]
            for i in range(block.Rows.Count):
                add(f"{here}.row {i}", properties(block.Rows.getByIndex(i), "TableColumnSeparators"))
            for name in block.CellNames:
                cell = block.getCellByName(name)
                add(f"{here}.{name}", properties(cell))
                blocks(cell, f"{here}.{name}", out, add)
            continue
        look = properties(block, "NumberingRules", "ListLabelString", "NumberingStyleName")
        rules = block.NumberingRules if block.ListLabelString or block.NumberingStyleName else None
        out[f"{here}.list"] = [block.ListLabelString, block.NumberingLevel, plain(rules.getByIndex(block.NumberingLevel))] if rules else None
        add(here, look)
        out[f"{here}.portions"] = portions(block)
        out[f"{here}.bookmarks"] = sorted({p.Bookmark.Name for p in block if p.TextPortionType == "Bookmark"})
    out[f"{at}.count"] = n + 1


# What LibreOffice keeps apart for Chinese letters and for others.
ASIAN = {"CharWeight": "CharWeightAsian", "CharPosture": "CharPostureAsian", "CharHeight": "CharHeightAsian", "CharFontName": "CharFontNameAsian"}
SCRIPTS = re.compile("[\u2e80-\u9fff\uf900-\ufaff\ufe30-\ufe4f\uff00-\uffef]+|[^\u2e80-\u9fff\uf900-\ufaff\ufe30-\ufe4f\uff00-\uffef]+")
LETTERS = ("CharWeight", "CharPosture", "CharUnderline", "CharStrikeout", "CharOverline", "CharColor", "CharBackColor", "CharHeight", "CharFontName", "CharCaseMap", "CharEscapement", "CharShadowed", "CharContoured",
           "CharRelief", "CharKerning", "CharRotation", "CharHidden", "CharStyleName", "HyperLinkURL", "CharLocale")


def portions(paragraph):
    out = []
    for p in paragraph:
        kind = p.TextPortionType if hasattr(p, "TextPortionType") else "Text"
        if kind in ("SoftPageBreak", "Bookmark"):
            continue
        look = [plain(getattr(p, n)) if hasattr(p, n) else None for n in LETTERS]
        words = p.String
        if kind in ("TextField", "Annotation") and p.TextField:
            f = p.TextField
            words = [f.getPresentation(True), *([f.Content] if kind == "Annotation" or hasattr(f, "Content") else [])]
        elif kind == "Footnote" and p.Footnote:
            words = "note"
        if kind != "Text":
            out.append([kind, words, look])
            continue
        asian = [plain(getattr(p, ASIAN[n])) if n in ASIAN and hasattr(p, ASIAN[n]) else v for n, v in zip(LETTERS, look)] if any(c > "\u2e7f" for c in words) else look
        for run in SCRIPTS.findall(words):
            seen = asian if run[0] > "\u2e7f" else look
            if out and out[-1][0] == kind and out[-1][2] == seen:
                out[-1][1] += run
            else:
                out.append([kind, run, seen])
    return out


def shape_facts(shape, at, out, add):
    out[f"{at}.kind"] = shape.ShapeType if hasattr(shape, "ShapeType") else shape.ImplementationName
    try:
        out[f"{at}.box"] = [shape.Position.X, shape.Position.Y, shape.Size.Width, shape.Size.Height]
    except (UnknownPropertyException, RuntimeException):
        # A picture that stands between the letters has no place of its own.
        out[f"{at}.box"] = [shape.Size.Width, shape.Size.Height]
    look = properties(shape, "Transformation", "BoundRect", "Graphic", "GraphicURL", "Model", "EmbeddedObject", "Bitmap", "MetaFile", "ThumbnailGraphic", "ReplacementGraphic", "GraphicStream", "PersistName", "LayerID", "LayerName", "StyleName")
    # What a box says about its lines as a whole depends on whether the box or its text was selected.
    add(at, {k: v for k, v in look.items() if not k.startswith(("Para", "Numbering"))})
    try:
        graphic = getattr(shape, "Graphic", None)
    except RuntimeException:
        graphic = None
    if graphic is not None and hasattr(graphic, "SizePixel"):
        out[f"{at}.picture"] = [graphic.SizePixel.Width, graphic.SizePixel.Height, hashlib.sha256(graphic.DIB.value).hexdigest()[:16] if hasattr(graphic, "DIB") else None]
    if out[f"{at}.kind"] == "com.sun.star.drawing.TableShape":
        model = shape.Model
        for r in range(model.RowCount):
            for c in range(model.ColumnCount):
                cell = model.getCellByPosition(c, r)
                lines(cell, f"{at}.{column(c)}{r + 1}", out, add)
                out[f"{at}.{column(c)}{r + 1}.look"] = [cell.FillColor, cell.FillStyle.value, cell.RowSpan, cell.ColumnSpan]
    elif hasattr(shape, "Text") and hasattr(shape, "createEnumeration"):
        lines(shape, at, out, add)
    if hasattr(shape, "Count") and out[f"{at}.kind"] == "com.sun.star.drawing.GroupShape":
        for i in range(shape.Count):
            shape_facts(shape[i], f"{at}.{i}", out, add)


def lines(text, at, out, add):
    for n, paragraph in enumerate(text):
        out[f"{at}.lines"] = n + 1
        if hasattr(paragraph, "CellNames"):
            out[f"{at}.line {n}.cells"] = [[name, paragraph.getCellByName(name).String] for name in paragraph.CellNames]
            continue
        look = properties(paragraph, "NumberingRules")
        level, rules = getattr(paragraph, "NumberingLevel", None), getattr(paragraph, "NumberingRules", None)
        points = dict(plain(rules.getByIndex(level))) if rules and level is not None and level >= 0 else {}
        out[f"{at}.line {n}.level"] = level
        out[f"{at}.line {n}.list"] = [points.get(k) for k in ("NumberingType", "Prefix", "Suffix", "BulletChar")]
        add(f"{at}.line {n}", {k: v for k, v in look.items() if k.startswith(("Para", "Numbering", "Writing"))})
        out[f"{at}.line {n}.portions"] = portions(paragraph)


def slide_facts(doc, out, add):
    pages = doc.DrawPages
    out["slides"] = pages.Count
    out["size"] = [pages[0].Width, pages[0].Height]
    for i in range(pages.Count):
        page = pages[i]
        at = f"slide {i}"
        look = properties(page, "Background", "Preview", "PreviewBitmap", "PreviewMetafile", "LinkDisplayBitmap", "LinkDisplayName", "Number", "BookmarkURL", "NavigationOrder")
        add(at, look)
        out[f"{at}.background"] = [page.Background.FillStyle.value, page.Background.FillColor] if page.Background else None
        out[f"{at}.master"] = page.MasterPage.Name
        for j in range(page.Count):
            shape_facts(page[j], f"{at}.shape {j}", out, add)
        notes = page.NotesPage
        out[f"{at}.notes"] = [notes[j].String for j in range(notes.Count) if notes[j].ShapeType == "com.sun.star.presentation.NotesShape"]


def block(doc, i):
    for n, x in enumerate(doc.Text):
        if n == i:
            return x
    raise IndexError(i)


def choose(doc, at):
    """Selects a place the way the pointer or the keyboard would, and returns it."""
    view = doc.CurrentController
    if "sheet" in at:
        sheet = doc.Sheets.getByName(at["sheet"])
        view.setActiveSheet(sheet)
        if "rows" in at:
            place = sheet.Rows if at["rows"] == "all" else sheet.getCellRangeByPosition(0, at["rows"][0] - 1, sheet.Columns.Count - 1, at["rows"][1] - 1)
        elif "columns" in at:
            place = sheet.getCellRangeByName(f"{at['columns'][0]}1:{at['columns'][1]}{sheet.Rows.Count}")
        elif "cells" in at:
            place = sheet.getCellRangeByName(at["cells"])
        else:
            return sheet
        view.select(place)
        return place
    if "slide" in at:
        page = doc.DrawPages[at["slide"]]
        view.setCurrentPage(page)
        if "shape" not in at:
            return page
        # Asked for twice, the first of the two objects dies late and takes the second one with it.
        shape = page[at["shape"]]
        view.select(shape)
        return shape
    cursor = view.ViewCursor
    if "image" in at:
        place = doc.GraphicObjects.getByIndex(at["image"])
        view.select(place)
        return place
    if "table" in at:
        table = doc.TextTables.getByIndex(at["table"])
        if "cells" not in at:
            cursor.gotoRange(table.getCellByName("A1").Text.Start, False)
            return table
        if ":" in at["cells"]:
            view.select(table.getCellRangeByName(at["cells"]))
        else:
            cursor.gotoRange(table.getCellByName(at["cells"]).Text.Start, False)
        return table.getCellByName(at["cells"].split(":")[0])
    if at["paragraphs"] == "all":
        cursor.gotoStart(False)
        cursor.gotoEnd(True)
        return doc
    first, last = (block(doc, i) for i in at["paragraphs"])
    if "words" in at:
        start = first.String.index(at["words"])
        found = doc.Text.createTextCursorByRange(first.Start)
        found.goRight(start, False)
        found.goRight(len(at["words"]), True)
        cursor.gotoRange(found, False)
        return found
    cursor.gotoRange(first.Start, False)
    if at.get("cursor") == "end":
        cursor.gotoRange(last.End, False)
    elif at.get("cursor") != "start":
        cursor.gotoRange(last.End, True)
    return first


def rewritten(change):
    def on(shape, args):
        for paragraph in shape:
            for p in paragraph:
                p.String = change(p.String)

    return on


def looking(names, value):
    def on(shape, args):
        cursor = shape.createTextCursor()
        cursor.gotoEnd(True)
        for name in names:
            cursor.setPropertyValue(name, value(args))

    return on


# What these functions do while somebody writes in a box on a slide. Asked from outside, they do nothing there, or nothing to Chinese letters.
IN_BOXES = {"Bold": looking(("CharWeight", "CharWeightAsian"), lambda args: 150.0 if args.get("Bold", True) else 100.0), "Italic": looking(("CharPosture", "CharPostureAsian"), lambda args: uno.Enum("com.sun.star.awt.FontSlant", "ITALIC" if args.get("Italic", True) else "NONE")),
            "FontHeight": looking(("CharHeight", "CharHeightAsian"), lambda args: args["FontHeight.Height"]), "CharFontName": looking(("CharFontName", "CharFontNameAsian"), lambda args: args["CharFontName.FamilyName"]),
            "ChangeCaseToUpper": rewritten(str.upper), "ChangeCaseToLower": rewritten(str.lower), "ChangeCaseToSentenceCase": rewritten(lambda t: t[:1].upper() + t[1:].lower()), "ChangeCaseToTitleCase": rewritten(lambda t: re.sub(r"[^\W\d_][^\W_]*(?:['’][^\W_]+)*", lambda m: m[0][0].upper() + m[0][1:].lower(), t)),
            "SpacePara15": looking(("ParaLineSpacing",), lambda args: LineSpacing(0, 150)), "SpacePara2": looking(("ParaLineSpacing",), lambda args: LineSpacing(0, 200))}


def do(office, doc, step):
    place = choose(doc, step["at"]) if step.get("at") else doc
    office.toolkit.processEventsToIdle()
    if "shape" in (step.get("at") or {}) and step.get("command") in IN_BOXES:
        IN_BOXES[step["command"]](place, step.get("args", {}))
    elif "command" in step:
        office.dispatcher.executeDispatch(doc.CurrentController.Frame, step["command"] if ":" in step["command"] else f".uno:{step['command']}", "", 0, named(**step.get("args", {})))
    elif "set" in step:
        for name, value in step["set"].items():
            place.setPropertyValue(name, tuple(value) if isinstance(value, list) else value)
    else:
        STEPS[step["name"]](office, doc, place, **step.get("args", {}))
    office.toolkit.processEventsToIdle()


def write_cell(cell, value):
    if isinstance(value, str) and not value.startswith("="):
        cell.String = value
    elif isinstance(value, str):
        cell.Formula = value
    else:
        cell.Value = float(value)


def write_formula(office, doc, place, formula):
    """Into the first cell, and from there down to the last one. Asked from outside, LibreOffice wants semicolons where people in most places type commas."""
    place.getCellByPosition(0, 0).Formula = re.sub(r',(?=(?:[^"]*"[^"]*")*[^"]*$)', ";", formula)
    if place.Rows.Count > 1:
        place.fillAuto(uno.Enum("com.sun.star.sheet.FillDirection", "TO_BOTTOM"), 1)


def insert_comment(office, doc, place, words):
    if doc.supportsService("com.sun.star.sheet.SpreadsheetDocument"):
        place.Spreadsheet.Annotations.insertNew(place.getCellByPosition(0, 0).CellAddress, words)
        return
    note = doc.createInstance("com.sun.star.text.textfield.Annotation")
    note.Author, note.Content = "", words
    place.Text.insertTextContent(place, note, True)


def replace_all(office, doc, place, find, replace):
    """In one sheet, in the whole text or on all slides, as the dialog does it when nothing else is chosen: capital letters do not matter."""
    for part in [doc.CurrentController.ActiveSheet] if hasattr(doc, "Sheets") else [doc] if hasattr(doc, "Text") else [doc.DrawPages[i] for i in range(doc.DrawPages.Count)]:
        what = part.createReplaceDescriptor()
        what.SearchString, what.ReplaceString = find, replace
        part.replaceAll(what)


def set_page(office, doc, place, landscape=False, margins=0, width=0, height=0):
    page = page_of(doc)
    if landscape and not page.IsLandscape:
        page.IsLandscape, page.Width, page.Height = True, page.Height, page.Width
    if margins:
        page.LeftMargin = page.RightMargin = page.TopMargin = page.BottomMargin = margins
    if width:
        page.Width, page.Height = width, height


def fill(office, doc, place, color):
    place.FillStyle, place.FillColor = uno.Enum("com.sun.star.drawing.FillStyle", "SOLID"), color


def insert_picture(office, doc, place, path, below=False):
    """At its usual size in the middle of a slide, or right below a paragraph: with `below` in a new one, and otherwise in the next one, because a picture stands above the words of its own paragraph."""
    graphic = office.picture(path)
    size = Size(8000, round(8000 * graphic.SizePixel.Height / graphic.SizePixel.Width))
    if doc.supportsService("com.sun.star.text.TextDocument"):
        rest = [*doc.Text][paragraph_of(doc, place) + 1 :]
        beside = not below and rest and rest[0].supportsService("com.sun.star.text.Paragraph")
        cursor = place.Text.createTextCursorByRange(rest[0].Start if beside else place.End)
        if not beside:
            place.Text.insertControlCharacter(cursor, 0, False)
        image = doc.createInstance("com.sun.star.text.TextGraphicObject")
        image.Graphic, image.AnchorType = graphic, uno.Enum("com.sun.star.text.TextContentAnchorType", "AT_CHARACTER")
        image.Width, image.Height = size.Width, size.Height
        place.Text.insertTextContent(cursor, image, False)
        return
    image = doc.createInstance("com.sun.star.drawing.GraphicObjectShape")
    place.add(image)
    image.Graphic, image.Position, image.Size = graphic, Point((place.Width - size.Width) // 2, (place.Height - size.Height) // 2), size


def insert_table(office, doc, place, rows, columns):
    table = doc.createInstance("com.sun.star.drawing.TableShape")
    place.add(table)
    table.Position, table.Size = Point(3000, 6000), Size(18000, 1000 * rows)
    table.Model.Rows.insertByIndex(0, rows - table.Model.RowCount)
    table.Model.Columns.insertByIndex(0, columns - table.Model.ColumnCount)


def sort(office, doc, place, columns):
    """The rows below the headings, first by the first of these columns."""
    fields = tuple(TableSortField(Field=c, IsAscending=True) for c in columns)
    place.sort(named(SortFields=uno.Any("[]com.sun.star.table.TableSortField", fields), ContainsHeader=True))


def move_sheet(office, doc, place, to):
    doc.Sheets.moveByName(place.Name, 0 if to == "first" else doc.Sheets.Count)


def optimal_width(office, doc, place):
    office.dispatcher.executeDispatch(doc.CurrentController.Frame, ".uno:SetOptimalColumnWidthDirect", "", 0, ())


def insert_note(kind):
    def on(office, doc, place, words):
        note = doc.createInstance(f"com.sun.star.text.{kind}")
        place.Text.insertTextContent(place.End, note, False)
        note.String = words

    return on


def page_part(kind):
    def on(office, doc, place, words):
        page = page_of(doc)
        setattr(page, f"{kind}IsOn", True)
        getattr(page, f"{kind}Text").String = words

    return on


def page_of(doc):
    return doc.StyleFamilies.getByName("PageStyles").getByName(doc.CurrentController.ViewCursor.PageStyleName)


def page_number(office, doc, place):
    page = page_of(doc)
    page.FooterIsOn = True
    field = doc.createInstance("com.sun.star.text.TextField.PageNumber")
    field.NumberingType, field.SubType = 4, uno.Enum("com.sun.star.text.PageNumberType", "CURRENT")
    page.FooterText.insertTextContent(page.FooterText.createTextCursor(), field, False)


def bookmark(office, doc, place, to):
    mark = doc.createInstance("com.sun.star.text.Bookmark")
    mark.Name = to
    place.Text.insertTextContent(place.Start, mark, False)


def text_columns(office, doc, place, count):
    page = page_of(doc)
    columns = page.TextColumns
    columns.setColumnCount(count)
    page.TextColumns = columns


def row_height(office, doc, place, height):
    row = doc.CurrentController.ViewCursor.TextTable.Rows.getByIndex(int(re.sub(r"\D", "", place.CellName)) - 1)
    row.SizeType, row.Height = 2, height


def background(office, doc, place, color):
    look = doc.createInstance("com.sun.star.drawing.Background")
    look.FillStyle, look.FillColor = uno.Enum("com.sun.star.drawing.FillStyle", "SOLID"), color
    place.Background = look


def on_all_slides(doc, **values):
    for i in range(doc.DrawPages.Count):
        for name, value in values.items():
            setattr(doc.DrawPages[i], name, value)


def insert_chart(office, doc, place, kind, title=None):
    charts = place.Spreadsheet.Charts
    name = f"chart {charts.Count}"
    charts.addNewByName(name, Rectangle(12000, 1000, 16000, 9000), (place.RangeAddress,), True, True)
    chart = charts.getByName(name).EmbeddedObject
    chart.Diagram = chart.createInstance(f"com.sun.star.chart.{DIAGRAMS[kind]}")
    if kind == "bar":
        chart.Diagram.Vertical = True
    if title:
        chart.HasMainTitle, chart.Title.String = True, title


DIAGRAMS = {"column": "BarDiagram", "bar": "BarDiagram", "line": "LineDiagram", "pie": "PieDiagram"}


def insert_pivot(office, doc, place, rows, data, how):
    """On a tab of its own, which is what the dialog does if nothing else is chosen."""
    plan = place.Spreadsheet.DataPilotTables.createDataPilotDescriptor()
    plan.setSourceRange(place.RangeAddress)
    plan.DataPilotFields.getByName(rows).Orientation = uno.Enum("com.sun.star.sheet.DataPilotFieldOrientation", "ROW")
    field = plan.DataPilotFields.getByName(data)
    field.Orientation, field.Function = uno.Enum("com.sun.star.sheet.DataPilotFieldOrientation", "DATA"), uno.Enum("com.sun.star.sheet.GeneralFunction", how)
    n = next(i for i, name in enumerate(doc.Sheets.ElementNames) if name == place.Spreadsheet.Name)
    doc.Sheets.insertNewByName("Pivot Table", n + 1)
    sheet = doc.Sheets[n + 1]
    sheet.DataPilotTables.insertNewByName("Pivot Table", sheet.getCellByPosition(0, 0).CellAddress, plan)


STEPS = {
    "value": lambda office, doc, place, value: write_cell(place.getCellByPosition(0, 0), value),
    "formula": write_formula,
    # What comes out if somebody just types this, without the sign in front that keeps it as it is.
    "typed": lambda office, doc, place, words: setattr(place.getCellByPosition(0, 0), "Formula", words),
    "words": lambda office, doc, place, words: setattr(place, "String", words),
    "rename sheet": lambda office, doc, place, to: setattr(place, "Name", to),
    "add sheet": lambda office, doc, place, to: doc.Sheets.insertNewByName(to, doc.Sheets.Count),
    "delete sheet": lambda office, doc, place: doc.Sheets.removeByName(place.Name),
    "delete slide": lambda office, doc, place: doc.DrawPages.remove(place),
    "duplicate slide": lambda office, doc, place: doc.duplicate(place),
    "comment": insert_comment,
    "replace": replace_all,
    "page": set_page,
    "sort": sort,
    "move sheet": move_sheet,
    "protect sheet": lambda office, doc, place: place.protect(""),
    "optimal width": optimal_width,
    "footnote": insert_note("Footnote"),
    "endnote": insert_note("Endnote"),
    "header": page_part("Header"),
    "footer": page_part("Footer"),
    "page number": page_number,
    "bookmark": bookmark,
    "columns": text_columns,
    "row height": row_height,
    "table style": lambda office, doc, place, to: doc.CurrentController.ViewCursor.TextTable.autoFormat(to),
    "background": background,
    "slide numbers": lambda office, doc, place: on_all_slides(doc, IsPageNumberVisible=True),
    "slide footer": lambda office, doc, place, words: on_all_slides(doc, IsFooterVisible=True, FooterText=words),
    "fill": fill,
    "picture": insert_picture,
    "table": insert_table,
    "chart": insert_chart,
    "pivot": insert_pivot,
}


DAY = "YYYY-MM-DD"


def make_sheets(office, doc, spec):
    day = doc.NumberFormats.queryKey(DAY, Locale("en", "US", ""), False)
    for i, sheet in enumerate(spec["sheets"]):
        if i:
            doc.Sheets.insertNewByName(sheet["name"], i)
        page = doc.Sheets[i]
        page.Name = sheet["name"]
        for name, value in sheet["cells"].items():
            cell = page.getCellRangeByName(name).getCellByPosition(0, 0)
            if isinstance(value, str) and re.fullmatch(r"\d{4}-\d\d-\d\d", value):
                # Only as a formula does it become a date and not a text that looks like one, and without a format it is shown as a number.
                cell.Formula, cell.NumberFormat = value, day
            else:
                write_cell(cell, value)
        for name, width in sheet.get("widths", {}).items():
            page.Columns.getByName(name).Width = width


def make_text(office, doc, spec):
    """A table takes the place of an empty paragraph, which stays behind it."""
    text, cursor = doc.Text, doc.Text.createTextCursor()
    for i, part in enumerate(spec["blocks"]):
        if i and "table" not in spec["blocks"][i - 1]:
            text.insertControlCharacter(cursor, 0, False)
        if "table" in part:
            rows = part["table"]
            table = doc.createInstance("com.sun.star.text.TextTable")
            table.initialize(len(rows), len(rows[0]))
            text.insertTextContent(cursor, table, False)
            for r, row in enumerate(rows):
                for c, words in enumerate(row):
                    table.getCellByPosition(c, r).String = words
            continue
        cursor.ParaStyleName = part.get("style", "Standard")
        text.insertString(cursor, part["words"], False)
    listed = [i for i, part in enumerate(spec["blocks"]) if "list" in part]
    for i in listed:
        do(office, doc, {"at": {"paragraphs": [i, i]}, "command": "DefaultNumbering" if spec["blocks"][i]["list"] == "numbers" else "DefaultBullet"})


def make_slides(office, doc, spec):
    pages = doc.DrawPages
    for i, slide in enumerate(spec["slides"]):
        page = pages[0] if i == 0 else pages.insertNewByIndex(i - 1)
        page.Layout = 0 if i == 0 and "subtitle" in slide else 1
        page[0].String = slide["title"]
        page[1].String = slide.get("subtitle") or "\n".join(slide["points"])


MAKERS = {"xlsx": make_sheets, "docx": make_text, "pptx": make_slides}


def here(pipe, ask):
    office = Office(tempfile.gettempdir())
    office.connect(pipe)
    parts = office.desktop.Components.createEnumeration()
    while parts.hasMoreElements():
        doc = parts.nextElement()
        if urllib.parse.unquote(getattr(doc, "URL", "")) == f"file://{ask['file']}":
            for step in ask["steps"]:
                do(office, doc, step)
            return
    raise ValueError(f"{ask['file']} is not open")


def main(kind=Office):
    with tempfile.TemporaryDirectory(prefix="office") as folder:
        office = kind(folder)
        office.start()
        for line in sys.stdin:
            # A dialog waits for an answer that never comes, so the office is ended and started again.
            late = threading.Timer(SECONDS, office.stop)
            late.start()
            try:
                answer = {"facts": office.answer(json.loads(line))}
            except Exception as problem:
                answer = {"error": f"{type(problem).__name__}: {problem}"[:500]}
            late.cancel()
            if "error" in answer:
                office.stop()
                office.start()
            print(json.dumps(answer, ensure_ascii=False), flush=True)
        office.stop()


if __name__ == "__main__":
    here(sys.argv[2], json.load(sys.stdin)) if sys.argv[1:2] == ["here"] else main()
