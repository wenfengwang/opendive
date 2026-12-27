"""Stores every text of a spreadsheet in one piece, before anybody works with the file.

LibreOffice saves a cell that mixes Chinese with Latin letters, digits or signs, such as "7月", in several pieces, because their fonts have different names. If the whole cell then gets another look, some of its letters can stay as
they were, and LibreOffice itself takes that for done. Texts whose pieces differ in more than their fonts, such as one bold word, are left alone.
"""

import io
import os
import re
import zipfile
from collections import Counter
from pathlib import Path

TEXTS = "xl/sharedStrings.xml"
TEXT = re.compile(r"<((?:\w+:)?)si\b[^>]*>(.*?)</\1si>", re.S)
FONT = re.compile(r"<(?:\w+:)?(?:rFont|family|charset|scheme)\b[^>]*/>")


def whole(text: re.Match[str]) -> str:
    """One text of the file, without its pieces if only their fonts differ."""
    p = text[1]
    pieces = re.findall(rf"<{p}r>(.*?)</{p}r>", text[2], re.S)
    looks = [re.search(rf"<{p}rPr>(.*?)</{p}rPr>", piece, re.S) for piece in pieces]
    # A piece without a look has that of the cell. Excel does this, and only if another piece looks different.
    if not all(looks) or len({FONT.sub("", look[1]) for look in looks}) != 1:
        return text[0]
    words = "".join(re.findall(rf"<{p}t\b[^>]*>(.*?)</{p}t>", "".join(pieces), re.S))
    return f'<{p}si><{p}t xml:space="preserve">{words}</{p}t></{p}si>'


def workbook(data: bytes) -> tuple[bytes, int]:
    """The same file, and how many texts are in one piece now that were not."""
    with zipfile.ZipFile(io.BytesIO(data)) as old:
        if TEXTS not in old.namelist():
            return data, 0
        before = old.read(TEXTS).decode("utf-8")
        after = TEXT.sub(whole, before)
        if after == before:
            return data, 0
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as new:
            for part in old.infolist():
                new.writestr(part, after.encode("utf-8") if part.filename == TEXTS else old.read(part))
    return out.getvalue(), sum(a[0] != b[0] for a, b in zip(TEXT.finditer(before), TEXT.finditer(after), strict=True))


def write(folders: list[Path]) -> None:
    """Every spreadsheet below these folders. The time of a file stays the same, as the file manager shows it."""
    found = Counter()
    for path in sorted(p for folder in folders for p in folder.rglob("*.xlsx")):
        data, count = workbook(path.read_bytes())
        found += Counter(files=1, changed=count > 0, texts=count)
        if count:
            times = path.stat()
            path.write_bytes(data)
            os.utime(path, ns=(times.st_atime_ns, times.st_mtime_ns))
    print(f"{found['files']} spreadsheets, {found['changed']} of them changed: {found['texts']} texts are in one piece now")
