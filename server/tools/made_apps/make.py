"""The steps in which the model writes: the application, its repairs, and what people could ask for in it."""

import json
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .design import ASK, AXES, design, fill, question, wanted
from .model import Model, Unfinished
from .page import Unusable, brands, chosen, edits, parts
from .steps import Row, last, leave

ENTRY = re.compile(r"\{\s*id\s*:\s*(['\"`])([\w -]+)\1\s*,\s*choices\b")
LINES, TOKENS = 400, 20_000
GOALS, MORE = 16, 6
PURPOSES = 24


def purposes(model: Model, seed: int, rounds: int) -> list[str]:
    """In each round, the model hears what it has named for the same area before."""
    schema = {"type": "object", "properties": {"programs": {"type": "array", "items": {"type": "string", "maxLength": 120}, "minItems": PURPOSES, "maxItems": PURPOSES}}, "required": ["programs"], "additionalProperties": False}

    def named(area: str) -> list[str]:
        found: list[str] = []
        for number in range(rounds):
            known = fill(ASK["known"], names="; ".join(found)) if found else ""
            answer = model.ask(fill(ASK["purposes"], count=PURPOSES, area=area, known=known), schema=schema, temperature=0.8, seed=seed + number, tokens=1500)
            found += [" ".join(each.split()).rstrip(".") for each in answer["programs"]]
        return found

    with ThreadPoolExecutor(len(AXES["areas"])) as pool:
        lists = [*pool.map(named, AXES["areas"])]
    return [*{name.casefold(): name for names in lists for name in names if not brands(name)}.values()]


def start(number: int, purposes: list[str], seed: int, root: Path) -> None:
    row = design(number, purposes, seed)
    folder = root / row["id"]
    if not (folder / "steps").exists():
        leave(folder, "design", {"design": row, "next": "write"})


class Writing:
    """The steps that the model does with text alone. What is nearly done comes first."""

    def __init__(self, model: Model, icons: Path, thinking: int):
        self.model, self.icons, self.thinking = model, icons, thinking

    def names(self, row: Row) -> list[str]:
        return [*chosen(json.loads((self.icons / f"{row['icons']}.json").read_text(encoding="utf-8")), row)]

    def write(self, folder: Path, row: Row) -> Row:
        plan, problems = row["design"], []
        for attempt in range(3):
            try:
                css, js = parts(self.model.ask(question(plan, self.names(plan), LINES), system=ASK["system"], temperature=0.7, seed=plan["seed"] + attempt + (100 if row.get("again") else 0), tokens=TOKENS, thinking=self.thinking, later=3))
                return {"css": css, "js": js, "next": "look", "repairs": 0, "judged": 0, "unfinished": problems}
            except (Unfinished, Unusable) as problem:
                problems.append(str(problem))
        return {"next": "dropped", "why": f"not written: {problems}"}

    def repair(self, folder: Path, row: Row) -> Row:
        ask = fill(ASK["repair"], problems="\n".join(f"- {text}" for _, text in row["problems"]), css=row["css"], js=row["js"])
        for attempt in range(2):
            try:
                answer = self.model.ask(ask, system=ASK["system"], temperature=0.3 + 0.4 * attempt, seed=row["repairs"] * 10 + attempt, tokens=9000, later=2)
            except Unfinished:
                continue
            if edits(answer):
                return {"answer": answer, "next": "look", "repairs": row["repairs"] + 1}
        return {"next": "look", "repairs": row["repairs"] + 1}

    def grow(self, folder: Path, row: Row) -> Row:
        """More entries for a main list that is too short to be scrolled."""
        plan = row["design"]
        ask = fill(ASK["grow"], purpose=f"is for this: {plan['purpose']}", js=row["js"], there=row["longest"], count=max(10, wanted(plan) - row["longest"]), language="Chinese" if plan["language"] == "zh" else "English")
        for attempt in range(2):
            try:
                more = re.findall(r"```(?:js|javascript)\s*\n(.*?)```", self.model.ask(ask, system=ASK["system"], temperature=0.7, seed=attempt, tokens=9000, later=2), re.S)
            except Unfinished:
                continue
            if more and more[0].lstrip().startswith("state."):
                return {"js": f"{row['js']}\n\n{more[0].strip()}", "next": "look", "grown": True}
        return {"next": "goals", "grown": True}

    def goals(self, folder: Path, row: Row) -> Row:
        plan = row["design"]
        ask = fill(ASK["goals"], purpose=f"is for this: {plan['purpose']}", js=row["js"], map=row.get("map", ""), count=GOALS, language="Chinese" if plan["language"] == "zh" else "English", mix=ASK["mix"], again=needs(row))
        for attempt in range(3):
            try:
                return {"goals": entries(self.model.ask(ask, system=ASK["system"], temperature=0.6, seed=attempt, tokens=9000, later=1), []), "next": "prove", "asked": 1}
            except (Unfinished, Unusable):
                continue
        return {"next": "dropped", "why": "no goals written"}

    def goals_repair(self, folder: Path, row: Row) -> Row:
        """The goals that work stay as they are, and the others are written anew."""
        checked = [*zip(row["goals"], row["proof"]["goals"], strict=True)] if row["proof"]["goals"] else [(goal, {"cases": 0, "problems": [row["proof"].get("problem", "does not work")]}) for goal in row["goals"]]
        good, bad = [goal for goal, proof in checked if proof["cases"]], [(goal, proof) for goal, proof in checked if not proof["cases"]]
        ask = fill(ASK["goals_repair"], js=row["js"], map=row.get("map", ""), goals="\n".join(f"{goal['code']}," for goal, _ in bad), problems="\n".join(f"- {goal['id']}: {'; '.join(proof['problems'])}" for goal, proof in bad),
                   good=", ".join(goal["id"] for goal in good) or "none", count=max(MORE, GOALS - len(good)))
        try:
            more = entries(self.model.ask(ask, system=ASK["system"], temperature=0.5, seed=row["asked"], tokens=9000, later=1), [goal["id"] for goal in good])
        except (Unfinished, Unusable):
            more = [goal for goal, _ in bad]
        return {"goals": good + more, "next": "prove", "asked": row["asked"] + 1}


def needs(row: Row) -> str:
    """Many goals need what sessions seldom have, and in a second round most of them."""
    plan = row["design"]
    there = {name: kind["text"] for name, kind in AXES["seldom"].items() if re.search(kind["there"], row["js"])}
    if plan.get("icon_row"):
        there["icons"] += " At least five are for the row of buttons without text"
    kinds = "\n".join(f"- {text}" for text in there.values())
    return fill(ASK["again"], earlier=", ".join(row["earlier"]), kinds=kinds) if row.get("earlier") else fill(ASK["kinds"], kinds=kinds)


def second(root: Path, more: Path) -> int:
    """The applications that are ready get other goals, as applications of their own with a "b" behind the name."""
    count = 0
    for folder in sorted(path.parent for path in root.glob("*/steps")):
        row, name = last(folder), f"{folder.name}b"
        if row["next"] == "ready" and not (more / name).exists():
            leave(more / name, "second", {key: row[key] for key in ("css", "js", "map") if key in row} | {"design": row["design"] | {"id": name}, "earlier": [goal["id"] for goal in row["goals"]], "next": "goals"})
            count += 1
    return count


def entries(answer: str, taken: list[str]) -> list[Row]:
    """The goals one by one, so that a mistake in one does no harm to the others. Each has the code that stands before all of them."""
    found = re.search(r"```(?:js|javascript)?\s*\n(.*?)(?:```|\Z)", answer, re.S)
    code = found[1] if found else answer
    starts = [*ENTRY.finditer(code)]
    if not starts:
        raise Unusable("the answer has no goals")
    before = re.sub(r"(?:const|let|var)\s+\w+\s*=\s*\[?\s*$|\[\s*$", "", code[: starts[0].start()].rstrip())
    out, names = [], {*taken}
    for start, end in zip(starts, [*(each.start() for each in starts[1:]), len(code)], strict=True):
        text, name = code[start.start(): end], start[2]
        while name in names:
            name += "_b"
        names.add(name)
        out.append({"id": name, "before": before, "code": text[: text.rfind("}") + 1]})
    return out
