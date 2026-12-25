"""Reads the labelled boxes of OS-Atlas-data, which has no actions, and draws the ones to judge."""

import json
import re
from heapq import nsmallest
from pathlib import Path

from public_data.sample import rank

PARTS = {
    "windows": "desktop_domain/windows_splited.json",
    "macos": "desktop_domain/macos_splited.json",
    "linux": "desktop_domain/linux_splited.json",
    "fineweb": "web_domain/fineweb_3m.json",
    "seeclick": "web_domain/seeclick_web.json",
}
AGAIN = ("windows", "macos")
PER_PART = 25


def screens(path: Path) -> dict[str, list[dict]]:
    found = {}
    for row in json.loads(path.read_bytes()):
        found.setdefault(row["img_filename"], []).extend(row["elements"])
    return found


def usable(elements: list[dict]) -> list[tuple[str, list[float]]]:
    """The boxes whose text is unique on the screen, contains a letter and is short enough to be spoken."""
    places = {}
    for element in elements:
        text = " ".join(str(element["instruction"]).split())
        places.setdefault(text.casefold(), {})[tuple(element["bbox"])] = text
    alone = [(text, list(box)) for same in places.values() if len(same) == 1 for box, text in same.items()]
    return [(text, box) for text, box in alone if any(map(str.isalpha, text)) and len(text) <= 40 and len(text.split()) <= 6]


def legible(elements: list[dict]) -> list[tuple[str, list[float]]]:
    """The usable boxes that are wide enough to hold their text, and whose text does not begin a word of another one."""
    others = {" ".join(str(element["instruction"]).split()).casefold() for element in elements}

    def fits(text: str, box: list[float]) -> bool:
        width, height = box[2] - box[0], box[3] - box[1]
        return height > 0 and 1.6 * width / height >= 0.2 * len(text)

    def alone(text: str) -> bool:
        begins = re.compile(r"(?<!\w)" + re.escape(text))
        return not any(begins.search(other) for other in others if other != text)

    return [(text, box) for text, box in usable(elements) if fits(text, box) and alone(text.casefold())]


USED = {"macos": legible, "fineweb": usable, "seeclick": usable}


def whole(image: str) -> str:
    """The name of the screen that an image was cut from."""
    return re.sub(r"_sub\d+", "", image)


def write(root: Path, out: Path, seed: int, first: Path | None = None):
    """With `first`, the folder of an earlier sample, draws desktop boxes that `legible` keeps from screens not seen there."""
    out.mkdir(parents=True, exist_ok=True)
    seen, number = set(), 0
    if first:
        with open(first / "items.jsonl", encoding="utf-8") as lines:
            seen = {whole(json.loads(line)["image"]) for line in lines}
    with open(out / "items.jsonl", "w", encoding="utf-8") as sink:
        for part in AGAIN if first else PARTS:
            ranked = (
                (rank(f"box/{image}/{text}", seed), image, text, box)
                for image, elements in screens(root / PARTS[part]).items() if whole(image) not in seen
                for text, box in (legible if first else usable)(elements)
            )
            for _, image, text, box in nsmallest(PER_PART, ranked):
                number += 1
                sink.write(json.dumps({"n": number, "part": part, "image": image, "text": text, "box": box}, ensure_ascii=False) + "\n")


def images(out: Path) -> dict[str, set[str]]:
    wanted = {}
    for line in open(out / "items.jsonl", encoding="utf-8"):
        item = json.loads(line)
        wanted.setdefault(item["part"], set()).add(item["image"])
    return wanted
