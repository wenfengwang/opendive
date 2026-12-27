"""Draws what an application is for, how it looks and how it is operated, and puts it into words for the model that writes it."""

import random
import re
import tomllib
from datetime import date, timedelta
from pathlib import Path
from typing import Any

HERE = Path(__file__).parent
AXES = tomllib.loads((HERE / "axes.toml").read_text(encoding="utf-8"))
ASK = tomllib.loads((HERE / "prompts.toml").read_text(encoding="utf-8"))
# Icons of one set that look much the same: the set first, then their names.
ROWS = [line.split() for line in (HERE / "rows.txt").read_text(encoding="utf-8").splitlines()]
LANGUAGES = {"en": "English", "zh": "Simplified Chinese (简体中文), as in software made in China, not translated word for word"}
FIRST_DAY, DAYS = date(2024, 2, 1), 900
CHINESE = 0.4
# How many entries the main list has. Most lists have to be scrolled.
ENTRIES = 18, 32, 40, 50, 60
# How many applications get a row of buttons without text, if there are icons for it, and how many have long texts.
ICON_ROW, LONG_TEXT, GROUPS = 0.6, 0.27, 3
ALIKE, SENTENCES = (4, 7), (4, 8)
EXAM = 10
Row = dict[str, Any]


def fill(text: str, **values: Any) -> str:
    return re.sub(r"\{\{(\w+)\}\}", lambda found: str(values[found[1]]), text)


def drawn(rng: random.Random, table: dict[str, Row], count: int = 1) -> list[str]:
    """Different names from the table, each as likely as its share says."""
    left, out = {name: row["share"] for name, row in table.items()}, []
    for _ in range(count):
        out.append(rng.choices([*left], [*left.values()])[0])
        del left[out[-1]]
    return out


def groups(icons: str) -> list[list[str]]:
    """Icons that look much the same, if the set has a free license that asks for nothing but its text."""
    return [names for name, *names in ROWS if name == icons.split("-")[0]]


def icon_row(rng: random.Random, icons: str) -> Row:
    """A place for a row of buttons, and some groups of icons to choose from."""
    place, fewest, most = AXES["icon_places"][name := rng.choice([*AXES["icon_places"]])]
    count = rng.randint(fewest, most)
    return {"place": name, "count": count, "groups": [rng.sample(names, count) for names in rng.sample([names for names in groups(icons) if len(names) >= count], GROUPS)]}


def design(number: int, purposes: list[str], seed: int) -> Row:
    """Every tenth application is for the exam. Applications next to each other get different purposes and looks."""
    rng = random.Random(f"{seed}/{number}")
    order = random.Random(seed).sample(range(len(purposes)), len(purposes))
    *screen, _ = rng.choices(AXES["screens"], [row[-1] for row in AXES["screens"]])[0]
    look = drawn(rng, AXES["looks"])[0]
    ways = drawn(rng, AXES["ways"], rng.randint(3, 5))
    language = "zh" if rng.random() < CHINESE else "en"
    alike = [name for name in AXES["looks"][look]["icons"] if groups(name)] if rng.random() < ICON_ROW else []
    icons = rng.choice(alike or AXES["looks"][look]["icons"])
    return {
        "id": f"a{number:04d}", "use": "exam" if number % EXAM == 0 else "training", "purpose": purposes[order[number % len(order)]], "language": language,
        "screen": screen, "look": look, "place": rng.choice(AXES["looks"][look]["places"]), "icons": icons,
        "accent": rng.choice(AXES["accents"]), "density": rng.choice(AXES["densities"]), "ways": sorted(ways),
        "today": (FIRST_DAY + timedelta(rng.randrange(DAYS))).isoformat(), "seed": rng.randrange(2**31), "entries": rng.choice(ENTRIES),
        "arrangements": rng.sample([*AXES["arrangements"]], 2), "alike": rng.randint(*ALIKE), "icon_row": icon_row(rng, icons) if alike else None, "long_text": rng.randint(*SENTENCES) if rng.random() < LONG_TEXT else 0,
    }


def wanted(row: Row) -> int:
    """The entries of the main list, also for designs that were drawn before there was a number for it."""
    return row.get("entries") or random.Random(f"entries/{row['id']}").choice(ENTRIES)


def more(row: Row) -> list[str]:
    """What an application has besides its ways."""
    texts, found = AXES["more"], []
    if row.get("alike"):
        found.append(fill(texts["alike"], count=row["alike"]))
    if there := row.get("icon_row"):
        found.append(fill(texts["icon_row"], count=there["count"], place=AXES["icon_places"][there["place"]][0], groups="; ".join(" ".join(names) for names in there["groups"])))
    if row.get("long_text"):
        found.append(fill(texts["long_text"], count=row["long_text"]))
    return found


def viewport(row: Row) -> tuple[int, int]:
    width, height, scale = row["screen"]
    return round(width / scale), round(height / scale)


def question(row: Row, icons: list[str], lines: int) -> str:
    look, (width, height) = AXES["looks"][row["look"]], viewport(row)
    return fill(
        ASK["application"], purpose=row["purpose"], language=LANGUAGES[row["language"]], width=width, height=height, place=AXES["places"][row["place"]], look=look["text"], fonts=look["fonts"],
        accent=row["accent"], density=row["density"], arrangement=" Or: ".join(AXES["arrangements"][name] for name in row["arrangements"]), ways="\n".join("- " + " ".join(text.split()) for text in [*(AXES["ways"][name]["text"] for name in row["ways"]), *more(row)]), icons=", ".join(icons), today=row["today"], lines=lines + wanted(row), entries=wanted(row))
