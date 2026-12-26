"""Finds tasks for training that come too close to one of the tests. OSWorld is for testing only, and that includes its tasks in other words.

A task goes if one of these holds:

1. A formula it asks for calculates the same as a test, or as a part of one. Only the form counts: the functions, whether they take a cell, a row,
   a column or a block, and how they are put together. The sum of one column doesn't count: everybody who uses tables needs it.
2. Its words are those of a test about the same program. What many requests have in common is taken out first, or it would hide the rest.
3. Another change it asks for is described like a test, or belongs to a kind that nearly always is.
"""

import ast
import json
import math
import re
from collections import Counter, defaultdict
from collections.abc import Callable, Iterator
from itertools import combinations
from pathlib import Path
from typing import Any

from public_data import overlap
from ubuntu_tasks import make

Row = dict[str, Any]
Form = tuple[Any, ...]

WORDS, MEANING = 0.2, 0.7
MANY = 5
APPS = {"scalc": "libreoffice_calc", "swriter": "libreoffice_writer", "simpress": "libreoffice_impress", "files": "os", "settings": "os"}

CELL = r"(?:(?:'[^']+'|\$?\w+)[!.])?\$?[A-Z]{1,3}\$?\d+"
TOKEN = re.compile(rf"""\s*(?:(?P<text>"(?:[^"]|"")*")|(?P<cells>{CELL}(?::{CELL})?)(?![\w(])|(?P<number>\d+(?:\.\d+)?)|(?P<name>[A-Za-z_][\w.]*)|(?P<sign><>|<=|>=|[-+*/^&=<>(),;%]))\s*""")
SIGNS = {"=": "==", "<>": "!=", "^": "**", ";": ","}
ONE, NUMBER, TEXT, FOUND = ("cell",), ("number",), ("text",), ("found",)
LOOKUPS = {"VLOOKUP", "HLOOKUP", "LOOKUP", "XLOOKUP", "INDEX"}
ONLY_LOOKS = {"ROUND", "FIXED", "TEXT", "IFERROR", "VALUE", "INT", "ROUNDUP", "ROUNDDOWN"}


def cells(text: str) -> str:
    ends = [re.search(r"([A-Z]{1,3})(\$?)(\d+)$", end).groups() for end in text.split(":")]
    if len(ends) == 1:
        return "cell"
    (left, fixed, top), (right, also_fixed, bottom) = ends
    if left == right:
        return "running" if bool(fixed) != bool(also_fixed) else "cell" if top == bottom else "column"
    return "row" if top == bottom else "block"


def python(formula: str) -> str:
    """The formula as an expression in Python, which puts its signs together in the same order."""
    out, at, formula = [], 0, formula.strip().removeprefix("=")
    while at < len(formula):
        token = TOKEN.match(formula, at)
        if not token:
            raise SyntaxError(f"cannot read {formula}")
        at, kind, value = token.end(), token.lastgroup, token[token.lastgroup]
        if value == "%" or value in (",", ";") and out[-1] in ("(", ","):
            continue
        called = formula[at:at + 1] == "("
        name = value.upper().replace(".", "_") if called else "1" if value.upper() in ("TRUE", "FALSE") else "name"
        out.append({"text": "''", "cells": kind == "cells" and cells(value), "number": "1", "name": name, "sign": SIGNS.get(value, value)}[kind])
    return " ".join(out)


def total(terms: list[tuple[int, Form]]) -> Form:
    flat = [(sign * s, n) for sign, form in terms for s, n in (form[1] if form[0] == "total" else [(1, ONE if form in (NUMBER, FOUND) else form)])]
    if len(flat) == 1 and flat[0][0] == 1:
        return flat[0][1]
    if all(sign < 0 for sign, _ in flat):
        flat = [(1, form) for _, form in flat]
    if len(flat) >= 3 and all(term == (1, ONE) for term in flat):
        return ("SUM", ("row",))
    return ("total", tuple(sorted(flat, key=repr)))


def product(factors: list[tuple[int, Form]]) -> Form:
    flat = [(power * p, n) for power, form in factors for p, n in (form[1] if form[0] == "product" else [(1, ONE if form == FOUND else form)])]
    return flat[0][1] if len(flat) == 1 and flat[0][0] == 1 else ("product", tuple(sorted(flat, key=repr)))


def joined(pieces: list[Form]) -> Form:
    flat = [n for form in pieces for n in (form[1] if form[0] == "joined" else [ONE if form == FOUND else form])]
    return ("joined", tuple(sorted((n for n in flat if n != TEXT), key=repr)))


def in_line(node: ast.expr, plus: type, minus: type, sign: int = 1) -> Iterator[tuple[int, Form]]:
    if isinstance(node, ast.BinOp) and isinstance(node.op, plus | minus):
        yield from in_line(node.left, plus, minus, sign)
        yield from in_line(node.right, plus, minus, sign if isinstance(node.op, plus) else -sign)
    else:
        yield sign, form_of(node)


def form_of(node: ast.expr) -> Form:
    match node:
        case ast.Constant(value=value):
            return TEXT if value == "" else NUMBER
        case ast.Name(id=kind):
            return (kind,)
        case ast.UnaryOp(op=op, operand=inner):
            form = form_of(inner)
            return form if form == NUMBER or isinstance(op, ast.UAdd) else ("total", ((-1, form),))
        case ast.BinOp(op=ast.Add() | ast.Sub()):
            return total([*in_line(node, ast.Add, ast.Sub)])
        case ast.BinOp(op=ast.Mult() | ast.Div()):
            return product([*in_line(node, ast.Mult, ast.Div)])
        case ast.BinOp(left=left, op=ast.BitAnd(), right=right):
            return joined([form_of(left), form_of(right)])
        case ast.BinOp(left=left, right=right):
            return ("raised", form_of(left), form_of(right))
        case ast.Compare(left=left, comparators=others):
            return ("compared", *sorted(map(form_of, [left, *others]), key=repr))
        case ast.Call(func=ast.Name(id=name), args=args):
            given = [*map(form_of, args)]
            if name in LOOKUPS:
                return FOUND
            if name in ("CONCATENATE", "CONCAT", "TEXTJOIN"):
                return joined(given)
            if name == "PRODUCT":
                return product([(1, form) for form in given])
            if name == "SUM" and len(given) > 1:
                return total([(1, form if form == ONE else ("SUM", form)) for form in given])
            return NUMBER if name in ("TRUE", "FALSE") else (name, *given)
    raise SyntaxError(f"cannot read {ast.unparse(node)}")


def forms(formula: str) -> Iterator[Form]:
    """The form of a formula, then without what only changes how the result looks."""
    form = form_of(ast.parse(python(formula), mode="eval").body)
    yield form
    while form[0] in ONLY_LOOKS and len(form) > 1 and (len(form[1]) > 1 or form[1] == FOUND):
        form = form[1]
        yield form


def parts(form: Form) -> Iterator[Form]:
    if len(form) == 1 and form != FOUND:
        return
    yield form
    put, inner = {"total": total, "product": product, "joined": joined}.get(form[0]), form[1:]
    if put:
        inner = form[1] if put is joined else [n for _, n in form[1]]
        for size in range(1 if put is joined else 2, len(form[1])):
            yield from (put([*some]) for some in combinations(form[1], size))
    for one in inner:
        yield from parts(one)


def calculated(formulas: dict[str, list[str]]) -> dict[Form, str]:
    known = {part: test for test, some in formulas.items() for formula in some for part in parts(next(forms(formula)))}
    known.pop(("SUM", ("column",)), None)
    return known


def words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+(?:'[a-z]+)?|[\u3400-\u9fff]", text.lower())


def runs(text: list[str]) -> Iterator[tuple[int, tuple[str, ...]]]:
    """Three words or four Chinese characters in a row, and where they begin."""
    for size, chinese in ((3, False), (4, True)):
        for at in range(len(text) - size + 1):
            if all((word >= "\u3400") == chinese for word in text[at:at + size]):
                yield at, tuple(text[at:at + size])


def in_common(rows: list[Row]) -> set[tuple[str, ...]]:
    """The runs that stand in the requests about many different files."""
    where = defaultdict(set)
    for request, contents in {row["request"]: row["contents"] for row in rows}.items():
        for _, run in runs(words(request)):
            where[run].add(contents)
    return {run for run, contents in where.items() if len(contents) >= MANY}


def own_words(text: str, common: set[tuple[str, ...]]) -> set[str]:
    """The words of a text without the common runs. In Chinese every two characters that stand together count as a word."""
    said = words(text)
    left = said.copy()
    for at, run in runs(said):
        if run in common:
            left[at:at + len(run)] = [""] * len(run)
    return {word for word in left if "" < word < "\u3400"} | {a + b for a, b in zip(left, left[1:]) if a >= "\u3400" and b >= "\u3400"}


def closest(ours: list[set[str]], tests: list[set[str]], may: Callable[[int, int], bool]) -> Iterator[tuple[float, int]]:
    """For each of our texts the test with the largest share of common words. A word counts more the rarer it is."""
    seen = Counter(word for text in ours + tests for word in text)
    weight = {word: math.log((len(ours) + len(tests)) / count) for word, count in seen.items()}
    sums = [sum(weight[word] for word in text) for text in tests]
    for n, text in enumerate(ours):
        own, best = sum(weight[word] for word in text), (0.0, 0)
        for k, test in enumerate(tests):
            if text & test and may(n, k):
                both = sum(weight[word] for word in text & test)
                if both > best[0] * (own + sums[k] - both):
                    best = both / (own + sums[k] - both), k
        yield best


CUT = re.compile(r"[,;.?!]\s+|\s+(?:and then|then|and also|also|and|plus|after that|afterwards|next|while)\s+|[，。；？！、]|然后|接着|另外|还有|顺便|同时|并且|再把|再|并")


def clauses(request: str) -> list[str]:
    """What a request says one after the other: every clause that is long enough, and with it the one before or after."""
    pieces = [piece.strip() for piece in CUT.split(request) if piece and piece.strip()]
    if len(pieces) == 1:
        return []
    long = [len(re.findall(r"[a-zA-Z']+", piece)) >= 4 or len(re.findall(r"[\u3400-\u9fff]", piece)) >= 6 for piece in pieces]
    return [piece for piece, enough in zip(pieces, long) if enough] + [f"{a}, {b}" for a, b, one, other in zip(pieces, pieces[1:], long, long[1:]) if one or other]


def reasons(rows: list[Row], tests: Row, others: list[Row]) -> dict[str, list[str]]:
    """Why each task goes, or nothing if it may stay."""
    why: dict[str, list[str]] = {row["id"]: [] for row in rows}
    texts = tests["texts"]

    known, notes = calculated(tests["formulas"]), []
    for row in rows:
        asked = [change["value"].get("formula") if isinstance(change.get("value"), dict) else None for change in row["changes"]]
        for formula in filter(None, asked):
            try:
                hit = next((known[form] for form in forms(formula) if form in known), None)
            except SyntaxError as error:
                hit = str(error)
            why[row["id"]] += [f"formula: {hit}"] if hit else []
        described = make.notes(row).split("\n") if row["changes"] else []
        notes += [(row["id"], note.removeprefix("- ")) for n, note in enumerate(described) if len(described) != len(asked) or not asked[n]]
        why[row["id"]] += [f"kind: {change['function']}" for change in row["changes"] if [change.get("app", row["app"]), change["function"], row["lang"]] in tests["kinds"]]

    common = in_common(rows + others)
    programs = {row["id"]: {"multi_apps"} | {APPS.get(app, app) for app in (row["app"], *(change.get("app") for change in row["changes"]))} for row in rows}
    said = [(row["id"], own_words(row["request"], common)) for row in rows]
    said += [(row["id"], left) for row in rows for clause in clauses(row["request"]) if len(left := own_words(clause, common)) >= 4]
    of_tests = [own_words(test["text"], common) for test in texts]
    for (task, _), (share, k) in zip(said, closest([left for _, left in said], of_tests, lambda n, k: texts[k]["app"] in programs[said[n][0]])):
        why[task] += [f"words: {texts[k]['id']} {share:.2f}"] if share >= WORDS else []

    ours, theirs = [note for _, note in notes], [test["text"] for test in texts]
    by_words = closest([own_words(note, set()) for note in ours], [own_words(text, set()) for text in theirs], lambda n, k: True)
    for (task, _), (meaning, k), (share, j) in zip(notes, overlap.by_meaning(ours, theirs) if ours else [], by_words):
        why[task] += [f"note: {texts[k if meaning >= MEANING else j]['id']} {meaning:.2f} {share:.2f}"] if meaning >= MEANING or share >= WORDS else []
    return why


def load(path: Path) -> list[Row]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def write(tasks: Path, tests: Path, others: list[Path], out: Path) -> None:
    rows = load(tasks)
    why = reasons(rows, json.loads(tests.read_text(encoding="utf-8")), [row for path in others for row in load(path)])
    out.mkdir(parents=True)
    (out / "drop.txt").write_text("".join(f"{task}\n" for task, found in why.items() if found), encoding="utf-8")
    (out / "why.jsonl").write_text("".join(json.dumps({"id": task, "why": found}, ensure_ascii=False) + "\n" for task, found in why.items() if found), encoding="utf-8")
    kinds = Counter(kind for found in why.values() for kind in {reason.split(":")[0] for reason in found})
    print(f"{sum(map(bool, why.values()))} of {len(rows)} tasks are too close to a test. By reason, some for several: {dict(kinds)}")
