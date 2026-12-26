"""Puts the icons of several open sets under one list of names, so that an application can be written without knowing its set.

    python -I icons.py ARCHIVES TANGO OUT

ARCHIVES holds the npm packages named in SETS, TANGO the folder of Debian's tango-icon-theme. OUT gets one JSON file for each set.
"""

import base64
import json
import re
import sys
import tarfile
from pathlib import Path

HERE = Path(__file__).parent
NAMES = [line.split() for line in (HERE / "icons.txt").read_text(encoding="utf-8").splitlines()]
ROWS = [line.split() for line in (HERE / "rows.txt").read_text(encoding="utf-8").splitlines()]
# set: (package, version, license, file name of an icon)
SETS = {
    "lucide": ("lucide-static", "1.96.0", "ISC", "package/icons/{}.svg"),
    "tabler": ("@tabler/icons", "3.62.0", "MIT", "package/icons/outline/{}.svg"),
    "phosphor": ("@phosphor-icons/core", "2.1.1", "MIT", "package/assets/regular/{}.svg"),
    "phosphor-bold": ("@phosphor-icons/core", "2.1.1", "MIT", "package/assets/bold/{}-bold.svg"),
    "phosphor-fill": ("@phosphor-icons/core", "2.1.1", "MIT", "package/assets/fill/{}-fill.svg"),
    "phosphor-duotone": ("@phosphor-icons/core", "2.1.1", "MIT", "package/assets/duotone/{}-duotone.svg"),
    "material": ("@material-design-icons/svg", "0.14.15", "Apache-2.0", "package/filled/{}.svg"),
    "material-outlined": ("@material-design-icons/svg", "0.14.15", "Apache-2.0", "package/outlined/{}.svg"),
    "fluent": ("@fluentui/svg-icons", "1.1.348", "MIT", "package/icons/{}_20_regular.svg"),
    "fluent-filled": ("@fluentui/svg-icons", "1.1.348", "MIT", "package/icons/{}_20_filled.svg"),
    "bootstrap": ("bootstrap-icons", "1.13.2", "MIT", "package/icons/{}.svg"),
    "fontawesome": ("@fortawesome/fontawesome-free", "7.3.1", "CC-BY-4.0", "package/svgs/solid/{}.svg"),
    "codicons": ("@vscode/codicons", "0.0.46-24", "CC-BY-4.0", "package/src/icons/{}.svg"),
    "silk": ("famfamfam-silk", "1.0.0", "CC-BY-2.5", "package/dist/png/{}.png"),
}
TANGO = ("tango-icon-theme", "0.8.90-11", "public domain")
TANGO_SIZES = (16, 22, 32)


def archive(package: str, version: str) -> str:
    return f"{package.split('/')[-1]}-{version}.tgz"


def drawn(svg: str) -> str:
    """The drawing without its size, in the color of the text around it."""
    svg = re.sub(r"<\?xml.*?\?>|<!--.*?-->|<!DOCTYPE.*?>|<title>.*?</title>", "", svg, flags=re.S).strip()
    head, body = re.fullmatch(r"<svg\b(.*?)>(.*)</svg>", svg, re.S).groups()
    head = re.sub(r'\s(xmlns(:\w+)?|class|width|height|id|x|y|xml:space|style|enable-background|version)="[^"]*"', "", head)
    if "fill=" not in head:
        head += ' fill="currentColor"'
    body = re.sub(r'(fill|stroke)="(#[0-9a-fA-F]{3,6}|black)"', r'\1="currentColor"', body)
    return " ".join(f"<svg{head}>{body}</svg>".split())


def from_archive(folder: Path, name: str, names: list[list[str]]) -> dict[str, str]:
    package, version, _, place = SETS[name]
    found = {}
    with tarfile.open(folder / archive(package, version)) as packed:
        files = {member.name: member for member in packed.getmembers() if member.isfile()}
        for first, *others in names:
            for word in (first, *others):
                if member := next((files[place.format(w)] for w in (word, word.replace("-", "_"), word.replace("_", "-")) if place.format(w) in files), None):
                    data = packed.extractfile(member).read()
                    found[first] = {"16": base64.b64encode(data).decode()} if place.endswith(".png") else drawn(data.decode())
                    break
    return found


def from_tango(folder: Path) -> dict[str, dict[str, str]]:
    found = {}
    for first, *others in NAMES:
        for word in (first, *others):
            files = {size: next(iter(sorted(folder.glob(f"{size}x{size}/*/{word}.png"))), None) for size in TANGO_SIZES}
            if all(files.values()):
                found[first] = {str(size): base64.b64encode(path.read_bytes()).decode() for size, path in files.items()}
                break
    return found


def main() -> None:
    archives, tango, out = map(Path, sys.argv[1:])
    out.mkdir(parents=True, exist_ok=True)
    for name in (*SETS, "tango"):
        icons = from_tango(tango) if name == "tango" else from_archive(archives, name, NAMES)
        alike = sorted({word for base, *group in ROWS if base == name.split("-")[0] for word in group})
        rows = from_archive(archives, name, [[word] for word in alike]) if alike else {}
        source = TANGO if name == "tango" else SETS[name][:3]
        (out / f"{name}.json").write_text(json.dumps({"source": dict(zip(("name", "version", "license"), source)), "icons": icons, "rows": rows}), encoding="utf-8")
        missing = [first for first, *_ in NAMES if first not in icons] + [word for word in alike if word not in rows]
        print(f"{name}: {len(icons)} of {len(NAMES)}, {sum(len(str(v)) for v in icons.values()) // 1024} KB, {len(rows)} more for rows, without {' '.join(missing)}")


if __name__ == "__main__":
    main()
