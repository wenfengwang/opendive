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
LANGUAGES = {"en": "English", "zh": "Simplified Chinese (简体中文), as in software made in China, not translated word for word"}
FIRST_DAY, DAYS = date(2024, 2, 1), 900
CHINESE = 0.4
# How many entries the main list has. Most lists have to be scrolled.
ENTRIES = 18, 32, 40, 50, 60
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


def design(number: int, purposes: list[str], seed: int) -> Row:
    """Every tenth application is for the exam. Applications next to each other get different purposes and looks."""
    rng = random.Random(f"{seed}/{number}")
    order = random.Random(seed).sample(range(len(purposes)), len(purposes))
    *screen, _ = rng.choices(AXES["screens"], [row[-1] for row in AXES["screens"]])[0]
    look = drawn(rng, AXES["looks"])[0]
    ways = drawn(rng, AXES["ways"], rng.randint(3, 5))
    language = "zh" if rng.random() < CHINESE else "en"
    return {
        "id": f"a{number:04d}", "use": "exam" if number % EXAM == 0 else "training", "purpose": purposes[order[number % len(order)]], "language": language,
        "screen": screen, "look": look, "place": rng.choice(AXES["looks"][look]["places"]), "icons": rng.choice(AXES["looks"][look]["icons"]),
        "accent": rng.choice(AXES["accents"]), "density": rng.choice(AXES["densities"]), "ways": sorted(ways),
        "today": (FIRST_DAY + timedelta(rng.randrange(DAYS))).isoformat(), "seed": rng.randrange(2**31), "entries": rng.choice(ENTRIES),
    }


def wanted(row: Row) -> int:
    """The entries of the main list, also for designs that were drawn before there was a number for it."""
    return row.get("entries") or random.Random(f"entries/{row['id']}").choice(ENTRIES)


def viewport(row: Row) -> tuple[int, int]:
    width, height, scale = row["screen"]
    return round(width / scale), round(height / scale)


def question(row: Row, icons: list[str], lines: int) -> str:
    look, (width, height) = AXES["looks"][row["look"]], viewport(row)
    return fill(
        ASK["application"], purpose=row["purpose"], language=LANGUAGES[row["language"]], width=width, height=height, place=AXES["places"][row["place"]], look=look["text"], fonts=look["fonts"],
        accent=row["accent"], density=row["density"], ways="\n".join("- " + " ".join(AXES["ways"][name]["text"].split()) for name in row["ways"]), icons=", ".join(icons), today=row["today"], lines=lines + wanted(row), entries=wanted(row))
