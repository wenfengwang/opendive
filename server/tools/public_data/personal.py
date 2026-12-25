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

KINDS = ("emails", "phones", "accounts", "addresses", "people", "known")
SHAPE = {
    "type": "object", "required": list(KINDS), "additionalProperties": False,
    "properties": {kind: {"type": "array", "maxItems": 12, "items": {"type": "string", "maxLength": 80}} for kind in KINDS},
}


def details(url: str, row: dict) -> list[str]:
    """The kinds of personal details in a task: what a pattern finds, and what the model finds and is really there. Known people are none."""
    text = "\n".join([row["goal"], *row["typed"]])
    question = ASK.format(goal=json.dumps(row["goal"], ensure_ascii=False), typed=json.dumps(row["typed"], ensure_ascii=False)[:4000])
    answer = next(iter(open_model.ask(url, [], question, SHAPE, tokens=600, priority=-1)), None)
    if answer is None:
        return ["no answer"]
    found = {kind: [name for name in answer[kind] if name.strip() and name.strip().lower() in text.lower()] for kind in KINDS}
    found["emails"] += EMAIL.findall(text)
    found["phones"] += PHONE.findall(text)
    return [kind for kind in KINDS[:-1] if found[kind]]


def write(tasks: Path, out: Path, url: str, jobs: int) -> Counter:
    """`tasks` has the goal and the typed texts of every task. The tasks without personal details go to `out`, the kinds found in the others to OUT.left-out."""
    rows = listed(tasks)
    with ThreadPoolExecutor(jobs) as pool:
        found = list(pool.map(lambda row: details(url, row), rows))
    out.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row, kinds in zip(rows, found) if not kinds), encoding="utf-8")
    out.with_suffix(".left-out").write_text("".join(json.dumps({"id": row["id"], "kinds": kinds}) + "\n" for row, kinds in zip(rows, found) if kinds), encoding="utf-8")
    return Counter(kinds[0] if kinds else "kept" for kinds in found)
