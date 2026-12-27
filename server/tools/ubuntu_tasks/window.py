"""What a change looks like. LibreOffice has a window here, on a screen that nobody looks at. It is asked like office.py, in the same image:

    {"open": "a.docx", "changes": [[step, ...], ...]}    how many points of the picture are different after each change
    {"open": "a.docx", "other": "b.docx", "at": place}   how many points are different between two files where this place is

The window is as large as on the desktop. Only the file itself counts, with its tabs and the small slides beside it. The buttons also show what
is selected, and nobody reads the result there.
"""

import contextlib
import os
import subprocess
import sys
import time
from pathlib import Path

from PIL import ImageChops, ImageGrab

sys.path.insert(0, str(Path(__file__).parent))
import office  # noqa: E402
from com.sun.star.awt import FontDescriptor  # noqa: E402

SCREEN, SIZE = ":99", (1843, 964)
FILE = {"SpreadsheetDocument": (0, 104, 1780, 944), "TextDocument": (0, 95, 1780, 943), "PresentationDocument": (0, 95, 1498, 925)}
# From which step of brightness on, out of 255, a point is different, and how thin a line is that can only be the cursor.
STEP, CURSOR = 16, 3
# Points of the screen for each inch.
DOTS = 96
WAIT = 3.0


# The red lines below words that LibreOffice does not know come at some time or other.
SETTINGS = """<?xml version="1.0" encoding="UTF-8"?>
<oor:items xmlns:oor="http://openoffice.org/2001/registry"><item oor:path="/org.openoffice.Office.Linguistic/SpellChecking"><prop oor:name="IsSpellAuto" oor:op="fuse"><value>false</value></prop></item></oor:items>
"""


class Window(office.Office):
    how = ("--nologo", "--nofirststartwizard")

    def start(self):
        user = self.folder / "profile" / "user"
        user.mkdir(parents=True, exist_ok=True)
        (user / "registrymodifications.xcu").write_text(SETTINGS, encoding="utf-8")
        super().start()

    def answer(self, ask):
        if "other" in ask:
            return points(*(self.shown(path, ask["at"]) for path in (ask["open"], ask["other"])))
        doc = self.in_window(ask["open"])
        out = [self.altered(doc, steps) for steps in ask["changes"]]
        doc.close(True)
        return out

    def in_window(self, path):
        doc = self.open(path)
        doc.CurrentController.Frame.ContainerWindow.setPosSize(0, 0, *SIZE, 15)
        for sheet in getattr(doc, "Sheets", ()):
            settle(sheet)
        return doc

    def shown(self, path, at):
        doc = self.in_window(path)
        self.go(doc, at)
        picture = self.look(doc)
        doc.close(True)
        return picture

    def altered(self, doc, steps):
        at = next((step["at"] for step in steps if step.get("at")), None)
        self.go(doc, at)
        before = self.look(doc)
        for step in steps:
            office.do(self, doc, step)
        place = self.go(doc, at)
        return 0 if "sheet" in (at or {}) and self.cramped(doc, place) else points(before, self.look(doc))

    def cramped(self, doc, place):
        """Whether a number there is too long for its column, so that only ### is shown."""
        if not hasattr(place, "queryIntersection"):
            return False
        used = place.Spreadsheet.createCursor()
        used.gotoEndOfUsedArea(False)
        for part in place.queryIntersection(used.Spreadsheet.getCellRangeByPosition(0, 0, used.RangeAddress.EndColumn, used.RangeAddress.EndRow).RangeAddress).RangeAddresses:
            for c in range(part.StartColumn, part.EndColumn + 1):
                wide = used.Spreadsheet.Columns[c].Width / 2540 * DOTS
                for r in range(part.StartRow, part.EndRow + 1):
                    cell = used.Spreadsheet.getCellByPosition(c, r)
                    # With the format General, there are only fewer decimals.
                    if cell.Type.value in ("VALUE", "FORMULA") and cell.Value and doc.NumberFormats.getByKey(cell.NumberFormat).FormatString != "General":
                        letters = FontDescriptor(Name=cell.CharFontName, Height=round(cell.CharHeight * DOTS / 72), Weight=cell.CharWeight)
                        if self.toolkit.createScreenCompatibleDevice(1, 1).getFont(letters).getStringWidth(cell.String) + (cell.ParaLeftMargin + cell.ParaRightMargin) / 2540 * DOTS > wide:
                            return True
        return False

    def go(self, doc, at):
        """What was there may be gone after the change."""
        with contextlib.suppress(Exception):
            place = office.choose(doc, at)
            view = doc.CurrentController
            if "sheet" in at and hasattr(place, "RangeAddress"):
                view.setFirstVisibleRow(max(0, place.RangeAddress.StartRow - 6))
                view.setFirstVisibleColumn(max(0, place.RangeAddress.StartColumn - 6))
            return place

    def look(self, doc):
        """The picture once it stays as it is."""
        box, end, last = next(b for name, b in FILE.items() if any(s.endswith(f".{name}") for s in doc.SupportedServiceNames)), time.monotonic() + WAIT, None
        while True:
            self.toolkit.processEventsToIdle()
            now = ImageGrab.grab(xdisplay=SCREEN).crop(box)
            if time.monotonic() > end or last and not points(last, now):
                return now
            last = now
            time.sleep(0.08)


def settle(sheet):
    """Rows get the height that their letters need only when something in them changes, and then everything below them moves."""
    cursor = sheet.createCursor()
    cursor.gotoEndOfUsedArea(False)
    free = [r for r in range(cursor.RangeAddress.EndRow + 1) if sheet.Rows[r].OptimalHeight]
    for first, last in runs(free):
        sheet.getCellRangeByPosition(0, first, 0, last).Rows.OptimalHeight = True


def runs(numbers):
    out = []
    for n in numbers:
        if out and out[-1][1] == n - 1:
            out[-1][1] = n
        else:
            out.append([n, n])
    return out


def points(a, b):
    changed = ImageChops.difference(a.convert("L"), b.convert("L")).point(lambda x: 255 if x > STEP else 0)
    box = changed.getbbox()
    return changed.histogram()[255] if box and box[2] - box[0] > CURSOR else 0


if __name__ == "__main__":
    subprocess.Popen(["Xvfb", SCREEN, "-screen", "0", f"{SIZE[0]}x{SIZE[1]}x24", "-nolisten", "tcp"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    os.environ |= {"DISPLAY": SCREEN, "SAL_USE_VCLPLUGIN": "gen"}
    while not os.path.exists(f"/tmp/.X11-unix/X{SCREEN[1:]}"):
        time.sleep(0.05)
    office.main(Window)
