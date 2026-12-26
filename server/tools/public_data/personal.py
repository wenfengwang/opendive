"""Finds the tasks whose goal or typed text has personal details, so that they can be left out as a whole."""

import json
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from public_data import open_model
from public_data.sessions import listed

EMAIL = re.compile(r"[\w.+-]+\s?@\s?[\w-]+(\.\w+)?")
PHONE = re.compile(r"(?<![\w.])\+?(?!\d{4}[- ]\d{1,2}[- ]\d{1,2}\b)(?!\d{4} ?- ?\d{4}\b)(?:[ ()-]*\d){9,15}(?![\w.])")

ASK = """Someone used a computer for this task: {goal}

They typed these texts, in this order: {typed}

Which personal details are in the task or in the typed texts?
- "emails": email addresses, also incomplete ones.
- "phones": phone numbers.
- "accounts": user names, account names or numbers, passwords and codes that someone signs in or pays with. Names of programs, websites, files and channels are no accounts.
- "addresses": street addresses where someone lives or gets mail. Not cities, hotels, shops, airports or sights.
- "people": names of ordinary people, for example a contact, a colleague, a friend or the person at the computer, also a first name or a short form alone. If you aren't sure whether a name is an ordinary person, put it here.
- "known": names of people that everybody can look up, for example singers, actors, athletes, politicians, authors and people from history. Characters in stories, companies, brands, works and places belong to no list.

Copy each one exactly. An empty list means that there is none. Answer in JSON."""

NAMES = """Someone used a computer for this task: {goal}

They typed these texts, in this order: {typed}

List every name of a person in the task or in the typed texts: full names, first or last names alone, short forms, nicknames, and Chinese names in pinyin, for example "lihua". Copy each one exactly, and say what it is:
- "famous": a person that everybody can look up, for example a singer, an actor, an athlete, a politician, an author or a person from history
- "character": from a story, a film or a game
- "thing": no person, for example a company, a program, a website, a product, a file, a place or the title of a work
- "ordinary": anybody else. Also when you aren't sure.

An empty list means that there is no name. Answer in JSON."""

KINDS = ("emails", "phones", "accounts", "addresses", "people", "known")
SHAPE = {
    "type": "object", "required": list(KINDS), "additionalProperties": False,
    "properties": {kind: {"type": "array", "maxItems": 12, "items": {"type": "string", "maxLength": 80}} for kind in KINDS},
}
NAME = {
    "type": "object", "required": ["name", "kind"], "additionalProperties": False,
    "properties": {"name": {"type": "string", "maxLength": 60}, "kind": {"enum": ["famous", "character", "thing", "ordinary"]}},
}
NAMES_SHAPE = {"type": "object", "required": ["names"], "additionalProperties": False, "properties": {"names": {"type": "array", "maxItems": 12, "items": NAME}}}


def details(url: str, row: dict, priority: int) -> list[str]:
    """The kinds of personal details in a task: what the patterns find, and what the model finds and is really there. Known people are none.

    The model is asked a second time only for names, because it overlooks some at first.
    """
    text = "\n".join([row["goal"], *row["typed"]])
    task = {"goal": json.dumps(row["goal"], ensure_ascii=False), "typed": json.dumps(row["typed"], ensure_ascii=False)[:4000]}
    answers = [answer for question, shape in ((ASK, SHAPE), (NAMES, NAMES_SHAPE)) for answer in open_model.ask(url, [], question.format(**task), shape, tokens=600, priority=priority)]
    if len(answers) < 2:
        return ["no answer"]
    found = {kind: answers[0][kind] for kind in KINDS[:-1]}
    found["people"] = found["people"] + [name["name"] for name in answers[1]["names"] if name["kind"] == "ordinary"]
    found = {kind: [name for name in names if name.strip() and name.strip().lower() in text.lower()] for kind, names in found.items()}
    found["emails"] += EMAIL.findall(text)
    found["phones"] += PHONE.findall(text)
    return [kind for kind, names in found.items() if names]


def write(tasks: Path, out: Path, url: str, priority: int, jobs: int) -> Counter:
    """`tasks` has the goal and the typed texts of every task. The tasks without personal details go to `out`, the kinds found in the others to OUT.left-out."""
    rows = listed(tasks)
    with ThreadPoolExecutor(jobs) as pool:
        found = list(pool.map(lambda row: details(url, row, priority), rows))
    out.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row, kinds in zip(rows, found) if not kinds), encoding="utf-8")
    out.with_suffix(".left-out").write_text("".join(json.dumps({"id": row["id"], "kinds": kinds}) + "\n" for row, kinds in zip(rows, found) if kinds), encoding="utf-8")
    return Counter(kinds[0] if kinds else "kept" for kinds in found)
