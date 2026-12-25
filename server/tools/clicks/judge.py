"""Compares the answers of models with the targets, by the rules that were published in issue #49 before the first run.

    PYTHONPATH=tools:src python -m clicks.judge SESSIONS.jsonl SCORES/*.jsonl [--json OUT.json]

A file of answers is named after its setup and seed, as in nine-24000-s0.jsonl. `reference.jsonl` is the untrained model offline.

The reference and other offline runs may leave out sessions, but not the plain ones.

A hit is a first action that points inside the target's box, after the request has ended and at most 8 seconds later. The score of a
run is the average of its hit rates in English and Mandarin over the targets that were asked for without a pause.
"""

import argparse
import json
import re
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np

from sd_server.native.format import Click, Hover, action_from_json
from sd_server.native.session_file import Session, read

from .layouts import last_unit

LANGUAGES = ("en", "zh")
SECONDS = 8
Z = 1.96
ASSUMED = 0.025
NAME = re.compile(r"(.+)-s(\d+)")


def verdict(session: Session, answer: Mapping[str, Any]) -> str:
    """hit, or what went wrong: early, late, outside, no point, nothing. In sessions without a complete request: waited or acted."""
    target = next((unit.info["box"] for unit in session.units if "box" in unit.info), None)
    if target is None:
        return "waited" if answer["action"] is None else "acted"
    if answer["action"] is None:
        return "nothing"
    if answer["unit"] < last_unit(session):
        return "early"
    if answer["unit"] + 1 > session.info["ends"] + SECONDS:
        return "late"
    action = action_from_json(answer["action"])
    if not isinstance(action, Click | Hover):
        return "no point"
    (x, y), (left, top, right, bottom) = action.point, target
    return "hit" if left <= x <= right and top <= y <= bottom else "outside"


class Test:
    """The sessions of the test list, and which of them belong to the 743 targets of the score."""

    def __init__(self, sessions: Sequence[Session]):
        self.sessions = {session.id: session for session in sessions}
        self.main = {language: [s for s in sessions if s.info["kind"] == "plain" and s.info["language"] == language] for language in LANGUAGES}
        targets = [[s.info["target"] for s in self.main[language]] for language in LANGUAGES]
        if targets[0] != targets[1]:
            raise ValueError("both languages must ask for the same targets in the same order")
        screens = [s.units[0].screen for s in self.main["en"]]
        self.screens = np.unique(screens, return_inverse=True)[1]

    def hits(self, answers: Mapping[str, Mapping[str, Any]]) -> np.ndarray:
        """1 or 0 for (language, target)."""
        return np.array([[verdict(s, answers[s.id]) == "hit" for s in self.main[language]] for language in LANGUAGES], float)


def from_screens(values: np.ndarray, screens: np.ndarray) -> float:
    """The variance of the mean of one value per target, when targets on the same screen may go together."""
    size = np.bincount(screens)
    return float(((np.bincount(screens, values) - values.mean() * size) ** 2).sum() / len(values) ** 2)


def score(hits: np.ndarray, screens: np.ndarray) -> tuple[float, float]:
    """The share of targets that were hit, and half the width of its 95% interval. The interval leaves out the spread between seeds."""
    by_target = np.atleast_2d(hits).mean(0)
    return float(by_target.mean()), Z * from_screens(by_target, screens)**0.5


def spread(setups: Mapping[str, Sequence[np.ndarray]], languages: slice | int = slice(None)) -> float:
    """The variance of the score between seeds, pooled over all setups with several seeds. If there are none, the one that was assumed for the plan."""
    found = [np.var([run[languages].mean() for run in runs], ddof=1) for runs in setups.values() if len(runs) > 1]
    return float(np.mean(found)) if found else ASSUMED**2


def gap(a: Sequence[np.ndarray], b: Sequence[np.ndarray], screens: np.ndarray, seeds: float, languages: slice | int = slice(None), b_varies: bool = True) -> tuple[float, float]:
    """How much higher a scores than b, and half the width of the 95% interval. seeds is what `spread` gives."""
    def by_target(runs: Sequence[np.ndarray]) -> np.ndarray:
        return np.mean([run[languages].reshape(-1, run.shape[1]).mean(0) for run in runs], 0)

    difference = by_target(a) - by_target(b)
    variance = from_screens(difference, screens) + seeds * (1 / len(a) + (1 / len(b) if b_varies else 0))
    return float(difference.mean()), Z * variance**0.5


def views_rule(higher: float, by_language: Sequence[tuple[float, float]]) -> str:
    if higher >= 0.10 and all(difference - half > 0 for difference, half in by_language):
        return "clear win"
    return "small gain" if higher >= 0.05 else "no clear benefit"


def first_seeds_rule(higher: float, by_language: Sequence[tuple[float, float]]) -> str:
    """The same comparison with one seed each. Its interval of about 7.5 points moves the two limits apart."""
    if higher >= 0.18 and all(difference - half > 0 for difference, half in by_language):
        return "clear win"
    return "no clear benefit" if higher <= -0.03 else "open, run the other seeds"


def data_rule(below: float, step: float) -> str:
    """below is the distance to the reference, step what the last fourfold increase in data added."""
    if below <= 0.05 or step >= 0.05 and below - 2 * step <= 0:
        return "gap closes with more data"
    if step >= 0.05:
        return "improving, but slowly"
    return "levels off below offline" if below >= 0.10 else "not settled"


def counted(test: Test, answers: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    """How often each verdict was given, by language and kind of session."""
    out: dict[str, Any] = {language: defaultdict(Counter) for language in LANGUAGES}
    for id, session in test.sessions.items():
        if id not in answers and session.info["kind"] != "plain":
            continue
        info, found = session.info, verdict(session, answers[id])
        table = out[info["language"]]
        table[info["kind"]][found] += 1
        if info["kind"] in ("plain", "held"):
            table[f"{info['kind']}, {info['platform']}"][found] += 1
        if info["kind"] == "plain" and "views" in info:
            table["plain, small screens" if info["views"] <= 5 else "plain, larger screens"][found] += 1
        if info["kind"] == "plain" and "speaker" in info:
            table[f"plain, speaker: {info['speaker']}"][found] += 1
    paused = {(s.info["language"], s.info["target"]) for s in test.sessions.values() if s.info["kind"] == "paused"}
    for language in LANGUAGES:
        for session in test.main[language]:
            if (language, session.info["target"]) in paused:
                out[language]["plain, the targets with a pause"][verdict(session, answers[session.id])] += 1
    return out


def report(test: Test, runs: Mapping[str, Mapping[str, Mapping[str, Any]]]) -> dict[str, Any]:
    setups: dict[str, list[np.ndarray]] = defaultdict(list)
    for name in sorted(runs):
        found = NAME.fullmatch(name)
        setups[found[1] if found else name].append(test.hits(runs[name]))
    out: dict[str, Any] = {"runs": {name: {
        "score": score(hits, test.screens), **{language: score(hits[k], test.screens) for k, language in enumerate(LANGUAGES)},
        "counts": counted(test, answers)} for name, answers in sorted(runs.items()) for hits in [test.hits(answers)]}}
    out["setups"] = {name: {"seeds": len(hits), "score": float(np.mean(hits)), **{language: float(np.mean([h[k] for h in hits])) for k, language in enumerate(LANGUAGES)}}
                     for name, hits in setups.items()}
    seeds = spread(setups)
    out["spread between seeds"] = {"points": 100 * seeds**0.5, "assumed": all(len(hits) == 1 for hits in setups.values())}

    def compare(a: str, b: str) -> dict[str, Any]:
        varies = b != "reference"
        higher, half = gap(setups[a], setups[b], test.screens, seeds, b_varies=varies)
        by_language = [gap(setups[a], setups[b], test.screens, spread(setups, k), k, varies) for k in range(len(LANGUAGES))]
        return {"higher": higher, "half": half, "by language": dict(zip(LANGUAGES, by_language))}

    pairs = {f"nine-{size}, one-{size}": (f"nine-{size}", f"one-{size}") for size in (1500, 6000, 24000)}
    pairs |= {f"{name}, reference": (name, "reference") for name in setups if name != "reference"}
    pairs |= {f"{name}, nine-6000": (name, "nine-6000") for name in setups if name.startswith("nine-6000-")}
    out["gaps"] = {name: compare(*pair) for name, pair in pairs.items() if all(setup in setups for setup in pair)}
    if views := out["gaps"].get("nine-24000, one-24000"):
        rule = views_rule if min(len(setups[f"{name}-24000"]) for name in ("nine", "one")) > 1 else first_seeds_rule
        out["views"] = rule(views["higher"], [*views["by language"].values()])
    if "nine-6000" in setups and (below := out["gaps"].get("nine-24000, reference")):
        out["data"] = data_rule(-below["higher"], float(np.mean(setups["nine-24000"]) - np.mean(setups["nine-6000"])))
    return out


def show(found: Mapping[str, Any]) -> str:
    lines = []
    for name, run in found["runs"].items():
        lines.append(f"{name}: " + ", ".join(f"{what} {100 * run[key][0]:.1f} ± {100 * run[key][1]:.1f}" for what, key in (("score", "score"), ("English", "en"), ("Mandarin", "zh"))))
        for language in LANGUAGES:
            for kind, counts in run["counts"][language].items():
                lines.append(f"    {language} {kind}: {', '.join(f'{n} {what}' for what, n in counts.most_common())} of {sum(counts.values())}")
    lines += [f"{name}: {100 * gap['higher']:+.1f} ± {100 * gap['half']:.1f} points; "
              + ", ".join(f"{language} {100 * d:+.1f} ± {100 * half:.1f}" for language, (d, half) in gap["by language"].items()) for name, gap in found["gaps"].items()]
    seeds = found["spread between seeds"]
    lines.append(f"seeds differ by {seeds['points']:.1f} points{' (assumed)' if seeds['assumed'] else ''}")
    lines += [f"{what}: {found[what]}" for what in ("views", "data") if what in found]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m clicks.judge", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("sessions", type=Path)
    parser.add_argument("answers", type=Path, nargs="+")
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    test = Test([*read(args.sessions)])
    runs = {path.stem: {row["id"]: row for row in map(json.loads, path.read_text(encoding="utf-8").splitlines())} for path in args.answers}
    found = report(test, runs)
    if args.json:
        args.json.write_text(json.dumps(found, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(show(found))


if __name__ == "__main__":
    main()
