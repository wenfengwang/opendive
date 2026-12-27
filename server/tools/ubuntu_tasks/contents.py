"""The files on the computer of an invented person. An open-weight model writes what is in them; office.py makes them real."""

import json
import random
import re
import tomllib
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from itertools import takewhile
from pathlib import Path
from typing import Any

from task_maker.model import Model, Unfinished, listed, record, text

PROMPTS = tomllib.loads((Path(__file__).parent / "prompts.toml").read_text(encoding="utf-8"))
LANGUAGES = {"en": "English", "zh": "Chinese (Simplified)"}
SHEETS = ("sheet_long", "sheet_short")
TRIES = 4
# What a model writes when it has lost its way in the form: pieces of the form, or numbers without end.
LOST = re.compile(r"[\[\]{}<>|]|(?:\b\d+ ){6}|\brows?\s*:", re.IGNORECASE)

# Words of the form that it puts above a column by mistake.
FORM_WORDS = re.compile(r"((data|number of) )?(rows?|columns?|headings?|entries|cells|values?|tab)\b(?! (of|in|per|for)\b).*", re.IGNORECASE)

World = dict[str, Any]


class Bad(Exception):
    pass


def small(columns: int, least: int, most: int) -> World:
    cell = {"anyOf": [text(40), {"type": "number"}]}
    return record(tab=text(24, 2), headings=listed(text(20, 1), columns), rows=listed(listed(cell, columns), least, most))


def columns(rng: random.Random, long: bool) -> tuple[World, World]:
    """How many columns of every kind a sheet has, and the form for them."""
    some = lambda *count: rng.choice(count)
    counts = {"number": some(2, 3), "choice": 1, "date": 1, "note": some(0, 1)} if long else {"number": some(1, 2), "choice": some(0, 1), "date": some(0, 1), "note": 1}
    head, value = {"heading": text(20, 1)}, {"type": "number"}
    forms = {"number": record(**head, lowest=value, highest=value, decimals={"enum": [0, 1, 2]}), "choice": record(**head, values=listed(text(20, 1), 3, 5)), "date": record(**head), "note": record(**head, values=listed(text(40, 3), 8, 12))}
    return {k: v for k, v in counts.items() if v}, record(**{k: listed(forms[k], v) for k, v in counts.items() if v})


def plans(rng: random.Random) -> list[tuple[str, World, World]]:
    """What is asked for, one after the other: the name, the numbers in the prompt and the form of the answer."""
    rows, some = rng.randint(60, 75), rng.randint(16, 26)
    name, line = text(36, 3), text(90, 6)
    part = lambda longest: record(heading=text(50, 3), paragraphs=listed(text(longest, 60), 1, 2), points=listed(line, 0, 6))
    document = lambda n, longest: record(file=name, title=text(60, 4), parts=listed(part(longest), n), table=listed(listed(text(36, 1), 4), 4, 7))
    sheet = lambda rows, form: {"tab": text(24, 2), "heading": text(20, 1), "entries": listed(text(32, 2), rows - 3, rows + 3), "columns": form}
    work, home, talk = rng.randint(6, 8), rng.randint(4, 5), rng.randint(9, 12)
    (many, long), (few, short) = columns(rng, True), columns(rng, False)
    said = lambda counts: "\n".join(PROMPTS["columns"][k].format(count=v) for k, v in counts.items())
    return [
        ("sheet_long", {"columns": said(many), "rows": rows, "subject": rng.choice(PROMPTS["subjects"])}, record(file=name, **sheet(rows, long), second=small(4, 9, 14), third=small(3, 6, 9))),
        ("sheet_short", {"columns": said(few), "rows": some}, record(file=name, title=text(40, 4), **sheet(some, short), second=small(3, 6, 10), third=small(3, 5, 8))),
        ("text_work", {"parts": work}, document(work, 620)),
        ("text_home", {"parts": home}, document(home, 480)),
        ("slides", {"parts": talk}, record(file=name, title=text(50, 4), subtitle=text(60, 4), slides=listed(record(title=text(46, 3), points=listed(line, 3, 5)), talk))),
    ]


def person(folder: Path, also: str = "") -> str:
    read = lambda name: json.loads((folder / name).read_text(encoding="utf-8"))
    world, people = read("world.json"), read("people.json")
    known = ", ".join(f"{p['name']} ({p['title']})" if p.get("title") else p["name"] for p in people["people"][:12])
    return PROMPTS["person"].format(name=people["me"]["name"], people=known, today=world["now"][:10], also=also, **world["life"])


def words(value: Any) -> Iterator[str]:
    """All texts in an answer."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict | list):
        for part in value.values() if isinstance(value, dict) else value:
            yield from words(part)


def alike(texts: Any) -> bool:
    texts = [str(t).strip().casefold() for t in texts]
    return len({*texts}) < len(texts)


def plain(value: Any) -> Any:
    """Models like to join words with underscores, and to write numbers as texts. People do not."""
    if isinstance(value, str):
        text = " ".join(value.replace("_", " ").split())
        return float(text) if re.fullmatch(r"-?\d{1,7}\.\d{1,3}", text) else int(text) if re.fullmatch(r"-?(0|[1-9]\d{0,8})", text) else text
    return [plain(v) for v in value] if isinstance(value, list) else {k: plain(v) for k, v in value.items()} if isinstance(value, dict) else value


def tidy(sheet: World) -> World:
    """A sheet with the names of its rows up to where the model ran out of them and went on with words of the form."""
    names = takewhile(lambda r: not re.match(r"(columns?|entries|headings?|notes?|values?|status values?)\b|[\d,.\[]", str(r), re.IGNORECASE), sheet["rows"])
    sheet["rows"] = [*{str(r).casefold(): str(r) for r in names}.values()]
    if len(sheet["rows"]) < 14:
        raise Bad("there are not enough different names")
    if any(re.search(r"^entries$|table title|\bheading \d", str(v), re.IGNORECASE) for t in ("second", "third") for row in sheet[t]["rows"] for v in row):
        raise Bad("a table has words from this form in it")
    return sheet


def name_of_file(words: str) -> str:
    name = " ".join(re.sub(r"\.(xlsx?|docx?|pptx?|ods|odt|odp|pdf|csv)$|[/\\:*?\"<>|.]", " ", words).split())
    if len(name) < 2:
        raise Bad("the file has no name")
    return name


def checked(got: World, rng: random.Random) -> World:
    """What the form of the answer cannot say. Columns of all kinds are mixed, and names of files lose what they cannot have."""
    got = plain(got)
    if "columns" in got:
        got["columns"] = [c | {"kind": kind} for kind, some in got["columns"].items() for c in some]
        rng.shuffle(got["columns"])
        got["rows"] = got.pop("entries")
        got = tidy(got)
        if alike([got["tab"], got["second"]["tab"], got["third"]["tab"]]):
            raise Bad("two tabs have the same name")
        if alike([got["heading"], *(c["heading"] for c in got["columns"])]) or any(alike(got[t]["headings"]) for t in ("second", "third")):
            raise Bad("two columns have the same heading")
        if any(FORM_WORDS.fullmatch(str(h)) for t in ("second", "third") for h in got[t]["headings"]):
            raise Bad("a heading is a word from this form")
        if any(c["highest"] <= c["lowest"] for c in got["columns"] if c["kind"] == "number"):
            raise Bad("the highest value has to be more than the lowest")
    if any(LOST.search(t) for t in words(got)) or any(re.search("[,，]", str(h)) for h in got.get("table", [[]])[0]):
        raise Bad("a text has signs such as [ or | in it, or a cell holds several")
    if alike([p["heading"] for p in got.get("parts", [])]) or alike([s["title"] for s in got.get("slides", [])]):
        raise Bad("two headings are the same")
    return got | {"file": name_of_file(got["file"])}


def usable(got: World, lang: str) -> World:
    """Short texts without repetitions and without those that are no plain words. Models run on into the next list, so whatever comes after its name is left out."""
    least = {"comments": 6, "tabs": 4, "folders": 5, "names": 6, "headings": 4}
    length = (lambda t: len(t.split())) if lang == "en" else lambda t: len(t) / 2
    out = {}
    for kind in least:
        some = [*takewhile(lambda t: not re.match(r"(better )?(names?|folders?|tabs?|headings?|comments?)\b", t, re.IGNORECASE), map(str, plain(got.get(kind, []))))]
        good = [t for t in some if not re.search(r"[\[\]{}<>|/\\:*?\"=@]|https?|\.\w{3,4}\b|\d{3}|[,，、]$|\b(for|with|to|the|a|of|and|in|on)$", t) and length(t) >= (3 if kind == "comments" else 1)]
        out[kind] = [*{t.casefold(): t for t in good if kind == "comments" or not re.search("[,，]", t)}.values()]
        if len(out[kind]) < least[kind]:
            raise Bad(f"there are not enough good {kind}")
    return out


def columns_for_formulas(done: World) -> tuple[str, World]:
    """The columns of the two long tables that a formula can be about, in words and as the form for what is asked about each of them."""
    said, forms, word = [], {}, text(16, 1)
    for kind in SHEETS:
        file, some = done[kind]["file"], done[kind]["columns"]
        numbers = [c["heading"] for c in some if c["kind"] == "number"]
        for n, c in enumerate(some):
            if c["kind"] == "number":
                said.append(f"- {kind} {n}: numbers under “{c['heading']}” in “{file}”, from {c['lowest']} to {c['highest']}")
                forms[f"{kind} {n}"] = record(level=text(20, 2), high=word, low=word, share=text(24, 2))
            if c["kind"] == "choice":
                said.append(f"- {kind} {n}: words under “{c['heading']}” in “{file}”: {', '.join(map(str, c['values']))}")
                forms[f"{kind} {n}"] = record(value={"enum": [*dict.fromkeys(map(str, c["values"]))]}, heading=text(20, 2), yes=word, no=word)
        if len(numbers) > 1:
            said.append(f"- {kind} product: two of the columns with numbers in “{file}”: {', '.join(f'“{h}”' for h in numbers)}")
            forms[f"{kind} product"] = record(sensible={"enum": [True, False]}, first={"enum": numbers}, second={"enum": numbers}, heading=text(24, 2))
    return "\n".join(said), record(**forms)


def labelled(done: World, got: World) -> World:
    """The answer by table, without what could not be typed from what somebody says or would not make sense."""
    out: World = {kind: {"numbers": [], "choices": [], "product": None} for kind in SHEETS}
    for key, x in plain(got).items():
        kind, n = key.split()
        texts = [str(v) for k, v in x.items() if k in ("level", "high", "low", "share", "heading", "yes", "no")]
        taken = [done[kind]["heading"], *(c["heading"] for c in done[kind]["columns"])]
        if any(re.search(r"[\W\d_]", t.replace(" ", "").replace("-", "")) for t in texts) or alike(texts) or alike([*taken, texts[0]]):
            continue
        if n == "product":
            out[kind]["product"] = x if x["sensible"] and x["first"] != x["second"] else None
        else:
            out[kind]["numbers" if "level" in x else "choices"].append({"column": done[kind]["columns"][int(n)]["heading"]} | x)
    if not all(out[kind]["numbers"] for kind in SHEETS):
        raise Bad("some of the words are the same or no plain words")
    return out


def coded(got: World, taken: list[str]) -> World:
    """A list with numbers and words that a spreadsheet program changes when they are typed. `places` are pairs of words of which one is the beginning of the other."""
    got = plain(got)
    headings = [str(got[k]) for k in ("heading", "zeros", "parts", "version", "month", "count", "place") if k in got]
    if alike(headings) or any(re.search(r"[^\w\s'’&-]|\d", h) for h in headings):
        raise Bad("the headings have to be different and without signs and numbers")
    got["entries"] = [*{str(e).casefold(): str(e) for e in got["entries"] if not LOST.search(str(e)) and not re.search(r"\d", str(e))}.values()]
    pairs = {str(p["short"]).strip(): str(p["long"]).strip() for p in got["places"]}
    begins = lambda long, short: long.casefold().startswith(short.casefold())
    got["places"] = {short: long for short, long in pairs.items() if begins(long, short) and len(long) > len(short) + 1 and sum(begins(other, short) for some in pairs.items() for other in some) == 2}
    if len(got["entries"]) < 12 or len(got["places"]) < 4:
        raise Bad("there are not enough different things, or not enough places whose longer name begins with the shorter one")
    got["file"] = name_of_file(got["file"])
    if alike([*taken, got["file"]]):
        raise Bad("there is a file with this name already")
    return got


def asked(model: Model, system: str, prompt: str, form: World, seed: int, check: Any, tokens: int) -> World:
    problems: list[str] = []
    for n in range(TRIES):
        told = f"\n\nAn earlier answer was refused: {problems[-1]}." if problems else ""
        try:
            return check(model.ask(system, prompt + told, form, temperature=0.9, seed=seed + n, tokens=tokens))
        except (Bad, Unfinished) as problem:
            problems.append(str(problem) or "it was too long")
    raise Bad("; ".join(problems))


def write_one(folder: Path, out: Path, model: Model) -> str:
    """Everything a model has to write for one person, except for what is there already."""
    world = json.loads((folder / "world.json").read_text(encoding="utf-8"))
    rng, system = random.Random(out.stem), PROMPTS["writer"].format(language=LANGUAGES[world["lang"]])
    seed = rng.randrange(1 << 30)
    done: World = json.loads(out.read_text(encoding="utf-8")) if out.exists() else {"lang": world["lang"], "today": world["now"][:10]}
    for kind in SHEETS:
        try:
            tidy(done.get(kind, {"rows": []}))
        except Bad:
            done = {k: v for k, v in done.items() if k not in (kind, "labels")}
    try:
        for n, (kind, numbers, form) in enumerate(plans(rng)):
            also = f"Files they already have: {', '.join(done[k]['file'] for k in done if 'file' in done[k])}." if n else ""
            if kind not in done:
                done[kind] = asked(model, system, person(folder, also) + "\n" + PROMPTS[kind].format(**numbers), form, seed + 10 * n, lambda got: checked(got, rng), 9000)
        try:
            done["short"] = usable(done.get("short", {}), world["lang"])
        except Bad:
            parts = lambda x: [x["tab"], x["second"]["tab"], x["third"]["tab"]] if "columns" in x else [p.get("heading") or p["title"] for p in x.get("parts") or x["slides"]]
            files = "\n".join(f"- {done[k]['file']}: {', '.join(parts(done[k]))}" for k, *_ in plans(random.Random(0)))
            form = record(comments=listed(text(60, 6), 8, 12), tabs=listed(text(20, 2), 6, 8), folders=listed(text(26, 2), 7, 9), names=listed(text(36, 3), 8, 12), headings=listed(text(50, 4), 6, 8))
            done["short"] = asked(model, system, person(folder) + "\n" + PROMPTS["short"].format(files=files), form, seed + 90, lambda got: usable(got, world["lang"]), 3000)
        if "labels" not in done:
            said, form = columns_for_formulas(done)
            done["labels"] = asked(model, system, person(folder) + "\n" + PROMPTS["labels"].format(columns=said), form, seed + 100, lambda got: labelled(done, got), 2000)
        if "codes" not in done:
            rows, parts, word, taken = rng.randint(14, 20), rng.choice([*PROMPTS["parts"]]), text(20, 2), [done[k]["file"] for k in done if "file" in done[k]]
            months = {"month": word} if world["lang"] == "en" else {}
            form = record(file=text(36, 3), tab=text(24, 2), heading=text(20, 1), entries=listed(text(32, 2), rows - 1, rows + 3), zeros=word, parts=word, version=word, **months, count=word, place=word, places=listed(record(short=text(16, 1), long=text(28, 2)), 5, 7))
            prompt = PROMPTS["codes"].format(rows=rows, things=rng.choice(PROMPTS["things"]["some"]), parts=PROMPTS["parts"][parts], month=PROMPTS["month"] if months else "")
            done["codes"] = asked(model, system, person(folder, f"Files they already have: {', '.join(taken)}.") + "\n" + prompt, form, seed + 110, lambda got: coded(got, taken), 2000) | {"sizes": parts}
    except Bad as problem:
        return f"{folder.name}: {problem}"
    out.write_text(json.dumps(done, ensure_ascii=False, indent=1), encoding="utf-8")
    return ""


def write(worlds: Path, out: Path, model: Model, at_once: int, another: str = "") -> None:
    """`another` is a letter at the end of the names of everybody who gets a second set of files."""
    out.mkdir(parents=True, exist_ok=True)
    folders = sorted(p.parent for p in worlds.glob("*/world.json"))
    with ThreadPoolExecutor(at_once) as pool:
        for problem in pool.map(lambda folder: write_one(folder, out / f"{folder.name}{another}.json", model), folders):
            if problem:
                print(problem, flush=True)
    print(f"{len([*out.glob('*.json')])} of {len(folders)} people have contents")
