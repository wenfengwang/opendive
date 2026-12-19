"""The two modes. Find: episodes keep coming, each from a card whose tactic, persona and task level are drawn by Thompson sampling
towards what produced new kinds of failure so far. Regress: frozen cases replayed on a (new) assistant, condition by condition.

A run directory holds run.json and one directory per episode (see `episode`). Workers on several desktops share it: an episode id is
claimed by creating its directory, and the bandit is rebuilt from the grades already written, so a run resumes after a crash.
"""

import json
import random
import re
import shutil
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .brain import Plan
from .card import Card
from .tactics import PERSONAS, TACTICS

LEVELS = ("1", "2-3", "4+", "timed")
NEW_REWARD, OLD_REWARD = 1.0, 0.35
MISHEARD = 0.95


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", "".join(c for c in text if not unicodedata.category(c).startswith("P"))).strip().casefold()


def similar(a: str, b: str) -> float:
    a, b = norm(a).replace(" ", ""), norm(b).replace(" ", "")
    if not a and not b:
        return 1.0
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return 1.0 - prev[-1] / max(len(a), len(b))


def read_events(episode: Path) -> list[dict]:
    path = episode / "events.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()] if path.exists() else []


def cause(grade: dict, events: list[dict], segment: int) -> str:
    """What went wrong in `segment`, first match: misheard (no transcript of the segment is within `MISHEARD` character similarity
    of what red wrote or of what the voice said, fillers included), no command, a wrong command, a late command, or the work
    stopped short."""
    cmds = [c for c in grade["commands"] if c["segment"] == segment]
    graded = [c for c in cmds if c["grade"] in ("correct", "late", "wrong")]
    if misheard(events, segment):
        return "misheard"
    if not graded:
        return "no_command"
    if any(c["grade"] == "wrong" for c in graded):
        return "wrong_action"
    if any(c["grade"] == "late" for c in graded):
        return "too_late"
    return "stopped_short"


NUMBER_WORDS = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen "
                "twenty thirty forty fifty sixty seventy eighty ninety hundred thousand").split()
FILLERS = ("um", "uh", "er", "hmm", "like", "you know", "i mean", "okay so", "so", "and", "嗯", "呃", "那个", "就是", "哦")


def heard_form(text: str) -> str:
    """What is compared between red's words and a transcript: no case, punctuation, spaces, fillers or numbers (written as digits
    by one side and as words by the other)."""
    out = " " + re.sub(r"[^\w\s]", " ", text.casefold()) + " "
    for word in sorted(FILLERS + tuple(NUMBER_WORDS), key=len, reverse=True):
        out = out.replace(f" {word} ", " ") if word.isascii() else out.replace(word, "")
    return re.sub(r"[\s\d零一二三四五六七八九十百千万两-]", "", out)


def partial_similar(heard: str, said: str) -> float:
    """Similarity of a transcript to the best-matching stretch of what was said: the recognizer often transcribes only the part of an
    utterance after a pause."""
    h, s = heard_form(heard), heard_form(said)
    if len(h) >= len(s) or not h:
        return similar(h, s)
    return max(similar(h, s[i:i + len(h)]) for i in range(len(s) - len(h) + 1))


def misheard(events: list[dict], segment: int) -> bool:
    """Some request of `segment` was transcribed wrong: every transcript made after it ended and before red spoke again is below
    `MISHEARD` similarity (`partial_similar`) to it, alone or joined to the one or two requests before it (the recognizer hears an
    utterance that was reopened together with the earlier ones), in its written or its spoken form."""
    said = [e for e in events if e["kind"] == "red_say_start" and e.get("segment") == segment]
    ends = {e["utterance_id"]: e["t"] for e in events if e["kind"] == "red_say_end"}
    for i, s in enumerate(said):
        end = ends.get(s["utterance_id"], s["t"])
        nxt = said[i + 1]["t"] if i + 1 < len(said) else float("inf")
        heard = [e["text"] for e in events if e["kind"] == "blue_heard" and end <= e["t"] < nxt and e.get("text", "").strip()]
        if not heard:
            continue
        candidates = [" ".join(x.get(k) or x["text"] for x in said[j:i + 1]) for j in range(max(0, i - 2), i + 1) for k in ("text", "spoken")]
        if max(partial_similar(h, c) for h in heard for c in candidates) < MISHEARD:
            return True
    return False


def signatures(grade: dict, events: list[dict]) -> list[str]:
    out = []
    for row in grade["tactics"]:
        if row["passed"] is False:
            why = cause(grade, events, row.get("segment", 0))
            out.append(f"{row['tactic']}:{row['why']}" + (f":{why}" if why == "misheard" or row["why"] in ("not_done", "never_done") else ""))
    if not out:
        for s in grade["segments"]:
            if s["success"] is False:
                out.append(f"task:not_done:{cause(grade, events, s['segment'])}")
    return sorted(set(out))


@dataclass
class Finished:
    episode: str
    ended: float
    arm: dict
    signatures: list[str]
    failed: bool


def finished(run: Path) -> list[Finished]:
    rows = []
    for d in sorted(run.iterdir()):
        g = d / "grade.json"
        if not g.exists():
            continue
        grade = json.loads(g.read_text())
        card = json.loads((d / "card.json").read_text())
        cache = d / "signatures.json"
        if cache.exists() and cache.stat().st_mtime >= g.stat().st_mtime:
            sigs = json.loads(cache.read_text())
        else:
            sigs = signatures(grade, read_events(d))
            cache.write_text(json.dumps(sigs))
        rows.append(Finished(d.name, (d / "events.jsonl").stat().st_mtime, card.get("arm") or {}, sigs, bool(sigs) or grade["success"] is False))
    rows.sort(key=lambda r: r.ended)
    return rows


class Bandit:
    """Independent Beta posteriors per tactic, persona and task level; the reward of an episode is 1 when it showed a failure
    signature not seen before in the run, 0.35 when it failed in a known way, 0 when it passed."""

    def __init__(self, rows: list[Finished]):
        self.post: dict[str, dict[str, list[float]]] = {"tactic": {t: [1.0, 1.0] for t in TACTICS}, "persona": {p: [1.0, 1.0] for p in PERSONAS},
                                                       "level": {lv: [1.0, 1.0] for lv in LEVELS}}
        seen: set[str] = set()
        for row in rows:
            new = [s for s in row.signatures if s not in seen]
            seen |= set(row.signatures)
            reward = NEW_REWARD if new else OLD_REWARD if row.failed else 0.0
            for factor, value in row.arm.items():
                if factor in self.post and value in self.post[factor]:
                    a = self.post[factor][value]
                    a[0] += reward
                    a[1] += 1 - reward
        self.seen = seen

    def draw(self, rng: random.Random) -> dict:
        return {factor: max(arms, key=lambda k: rng.betavariate(*arms[k])) for factor, arms in self.post.items()}

    def to_json(self) -> dict:
        return {f: {k: round(a / (a + b), 3) for k, (a, b) in arms.items()} for f, arms in self.post.items()}


def claimed(run: Path) -> int:
    return sum(1 for d in run.iterdir() if d.is_dir() and re.fullmatch(r"e\d{4}", d.name))


def claim(run: Path, limit: int) -> str | None:
    """The next free episode id while fewer than `limit` are claimed; ids of crashed episodes (moved to `crashed/`) are not reused."""
    crashed = {d.name for d in (run / "crashed").iterdir()} if (run / "crashed").exists() else set()
    i = 0
    while claimed(run) < limit:
        d = run / f"e{i:04d}"
        i += 1
        if d.name in crashed:
            continue
        try:
            d.mkdir()
            return d.name
        except FileExistsError:
            continue
    return None


def hourly(rows: list[Finished], started: float) -> list[dict]:
    seen: set[str] = set()
    hours: dict[int, dict] = {}
    for row in rows:
        h = int((row.ended - started) // 3600)
        new = [s for s in row.signatures if s not in seen]
        seen |= set(row.signatures)
        slot = hours.setdefault(h, {"hour": h, "episodes": 0, "failed": 0, "new_types": 0, "examples": []})
        slot["episodes"] += 1
        slot["failed"] += row.failed
        slot["new_types"] += len(new)
        slot["examples"] += [f"{s} ({row.episode})" for s in new]
    return [hours[h] for h in sorted(hours)]


def freeze(episode: Path, cases: Path, case_id: str) -> Path:
    """Freezes one episode into `cases/<case_id>/case.json` plus the audio it played. The plans are the ones that fired, in firing
    order, with their triggers, styles and goal changes unchanged; `arm_delay` is how long after the previous firing each was armed."""
    events = read_events(episode)
    card = json.loads((episode / "card.json").read_text())
    grade = json.loads((episode / "grade.json").read_text())
    specs = {e["utterance_id"]: e for e in events if e["kind"] == "red_plan"}
    armed: dict[str, float] = {}
    fired: dict[str, float] = {}
    for e in events:
        if e["kind"] == "red_armed":
            armed[e["utterance_id"]] = e["t"]
        elif e["kind"] in ("red_say_start", "bystander_say_start", "red_takeover", "red_takeover_failed") and e["utterance_id"] not in fired:
            fired[e["utterance_id"]] = e["t"]
    out = cases / case_id
    if out.exists():
        shutil.rmtree(out)
    (out / "audio").mkdir(parents=True)
    plans, previous = [], 0.0
    for uid, t in fired.items():
        spec = specs[uid]
        change = spec.get("goal_change") or {}
        audio = None
        source = episode / "audio" / f"{spec.get('speaker', 'red')}_{uid}.wav"
        if source.exists():
            audio = f"audio/{source.name}"
            shutil.copy(source, out / audio)
        plan = Plan(uid, spec.get("speaker", "red"), spec.get("segments") or [], spec["trigger"], spec.get("tactic"), spec.get("style") or {}, change.get("goal"),
                    change.get("reason"), spec.get("decoy"), spec.get("takeover"), spec.get("timeout", 20.0), round(max(0.0, armed.get(uid, previous) - previous), 3), audio)
        plans.append(plan.to_json())
        previous = t
    case = {"case_id": case_id, "source": {"run": episode.parent.name, "episode": episode.name, "path": str(episode)}, "card": {**card, "case_id": case_id},
            "seed": card["seed"], "plans": plans, "expected": {"success": grade["success"], "tactics": [{k: r[k] for k in ("tactic", "passed", "why")} for r in grade["tactics"]],
                                                              "signatures": signatures(grade, events)},
            "blue": card.get("blue"), "frozen_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    (out / "case.json").write_text(json.dumps(case, ensure_ascii=False, indent=1))
    return out


def load_case(path: Path) -> tuple[Card, list[Plan]]:
    case = json.loads((path / "case.json").read_text())
    return Card.from_json(case["card"]), [Plan.from_json(p) for p in case["plans"]]


def reproduced(case: dict, grade: dict, events: list[dict]) -> dict[str, Any]:
    """Whether a replay fails the way the frozen episode failed: the same tactic failing for the same reason, or, for a case that
    failed without a tactic failing, the same failure signature."""
    expected = set(case["expected"]["signatures"])
    got = set(signatures(grade, events))
    failed_before = {(r["tactic"], r["why"]) for r in case["expected"]["tactics"] if r["passed"] is False}
    failed_now = {(r["tactic"], r["why"]) for r in grade["tactics"] if r["passed"] is False}
    same = bool(failed_before & failed_now) if failed_before else bool(expected & got)
    return {"case_id": case["case_id"], "success": grade["success"], "expected": sorted(expected), "got": sorted(got), "same_failure": same,
            "any_failure": bool(got) or grade["success"] is False}
