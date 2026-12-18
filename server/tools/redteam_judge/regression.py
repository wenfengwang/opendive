"""The red-team regression set: which failures get frozen, their case ids, and every case's result on every blue version.

The set is a directory: `index.json` ({next, cases: {case_id: {signature, dedupe, types, content, source, frozen_at}}}), `results.jsonl`
(one line per replay: case_id, commit, run_id, episode_id, started, passed, primary) and `cases/<case_id>/`, written by the freezer.
The frozen case format and the replay belong to the red-team engine (rt-core); this module calls its freezer,
`redteam.modes.freeze(episode, cases, case_id) -> Path`, which writes `cases/<case_id>/`, and never writes a case file itself.

Selection: failed episodes of a round the checker decided, leaving out those spoken by a red voice known to mispronounce, 1 to 5 cases per failure group by its size (a mishearing grouped further by
its missed words), the group's representative first, topped up to a minimum total from the largest groups, and never two cases with the
same content (task, tactics, persona, language and the red team's lines). Each case records the engine commit that froze it.
Episodes that ended on a red-team fault belong to no failure group, so they are never frozen.
A case passes on a replay when the task succeeded and every tactic passed.
"""

import datetime
import hashlib
import json
from pathlib import Path
from typing import Callable

from .analysis import Analysis
from .clusters import dedupe_key, signature
from .failures import suspect_voice
from .record import Episode, Run

Freezer = Callable[[Path, Path, str], Path]
MAX_PER_GROUP = 5


def quota_for(size: int) -> int:
    """Picks for a failure group of `size` episodes before topping up: one per three episodes, at least one."""
    return max(1, -(-size // 3))


def content_key(ep: Episode) -> str:
    card = ep.card
    lines = [u.text for u in ep.utterances()] + [b.text for b in ep.bystander()]
    blob = json.dumps([card.get("task_ids"), sorted(card.get("tactics") or []), card.get("persona"), card.get("lang"), lines], ensure_ascii=False)
    return hashlib.sha256(blob.encode()).hexdigest()[:16]


class RegressionSet:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.mkdir(parents=True, exist_ok=True)
        self.index_file = self.path / "index.json"
        self.results_file = self.path / "results.jsonl"

    def index(self) -> dict:
        return json.loads(self.index_file.read_text()) if self.index_file.exists() else {"next": 1, "cases": {}}

    def save(self, index: dict) -> None:
        self.index_file.write_text(json.dumps(index, ensure_ascii=False, indent=1))

    def results(self) -> list[dict]:
        if not self.results_file.exists():
            return []
        return [json.loads(line) for line in self.results_file.read_text().splitlines() if line.strip()]

    def select(self, a: Analysis, min_total: int = 0, max_per_group: int = MAX_PER_GROUP) -> list[tuple[Episode, str, str]]:
        """Failed, decided episodes grouped by dedupe key (a mishearing also by its missed words). Each group gets quota(size) picks, the
        representative first; while the total is under `min_total`, the largest groups get one more each, up to `max_per_group` and their
        size. Keys already in the set count against their quota; contents already frozen are skipped."""
        index = self.index()
        taken: dict[str, int] = {}
        contents = {c["content"] for c in index["cases"].values()}
        for c in index["cases"].values():
            taken[c["dedupe"]] = taken.get(c["dedupe"], 0) + 1
        episodes = {ep.id: ep for ep in a.run.episodes}
        groups: dict[str, list[tuple[Episode, str]]] = {}
        for group in a.clusters:
            for episode_id in [group.representative] + [e for e in group.episodes if e != group.representative]:
                ep, v = episodes[episode_id], a.verdicts[episode_id]
                if v.success is None or suspect_voice(ep):
                    continue
                key = dedupe_key(group.signature, v.primary.variant)
                if content_key(ep) not in contents:
                    groups.setdefault(key, []).append((ep, group.signature))
        quota = {k: max(0, min(quota_for(len(g)), max_per_group) - taken.get(k, 0)) for k, g in groups.items()}
        while sum(quota.values()) < min_total:
            room = sorted((k for k, g in groups.items() if quota[k] + taken.get(k, 0) < min(max_per_group, len(g))), key=lambda k: (-len(groups[k]), k))
            if not room:
                break
            for k in room:
                quota[k] += 1
                if sum(quota.values()) >= min_total:
                    break
        picks = []
        for key in sorted(groups, key=lambda k: (-len(groups[k]), k)):
            chosen = 0
            for ep, sig in groups[key]:
                content = content_key(ep)
                if chosen >= quota[key] or content in contents:
                    continue
                contents.add(content)
                picks.append((ep, sig, key))
                chosen += 1
        return picks

    def freeze(self, a: Analysis, picks: list[tuple[Episode, str, str]], freezer: Freezer, engine_commit: str) -> list[str]:
        index = self.index()
        made = []
        for ep, sig, key in picks:
            case_id = f"RT-{index['next']:04d}"
            freezer(ep.dir, self.path / "cases", case_id)
            v = a.verdicts[ep.id]
            index["cases"][case_id] = {"signature": sig, "dedupe": key, "types": sorted({f.type for f in v.findings}), "content": content_key(ep),
                                       "evidence": v.primary.evidence if v.primary else "",
                                       "source": {"run_id": a.run.id, "episode_id": ep.id, "commit": a.run.commit, "started": a.run.started, "dir": str(ep.dir)},
                                       "frozen_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"), "engine_commit": engine_commit}
            index["next"] += 1
            self.save(index)
            self._append({"case_id": case_id, "commit": a.run.commit, "run_id": a.run.id, "episode_id": ep.id, "started": a.run.started, "passed": False,
                          "primary": v.primary.type if v.primary else None, "source": True})
            made.append(case_id)
        return made

    def _append(self, row: dict) -> None:
        with self.results_file.open("a") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    def record(self, a: Analysis) -> int:
        cases = self.index()["cases"]
        seen = {(r["case_id"], r["run_id"], r["episode_id"]) for r in self.results()}
        n = 0
        for ep in a.run.episodes:
            case_id = ep.card.get("case_id")
            if not case_id or case_id not in cases or (case_id, a.run.id, ep.id) in seen:
                continue
            v = a.verdicts[ep.id]
            self._append({"case_id": case_id, "commit": a.run.commit, "run_id": a.run.id, "episode_id": ep.id, "started": a.run.started, "passed": not v.failed,
                          "primary": v.primary.type if v.primary else None})
            n += 1
        return n

    def commits(self) -> list[str]:
        first: dict[str, str] = {}
        for r in self.results():
            first[r["commit"]] = min(first.get(r["commit"], r["started"]), r["started"])
        return sorted(first, key=lambda c: (first[c], c))

    def status(self, commit: str) -> dict[str, bool]:
        """Per case, whether it passed on `commit`: its latest replay there (the source episode counts as a failed replay)."""
        out: dict[str, tuple[str, bool]] = {}
        for r in self.results():
            if r["commit"] != commit:
                continue
            key = (r["started"], r["run_id"])
            if r["case_id"] not in out or key >= out[r["case_id"]][0]:
                out[r["case_id"]] = (key, r["passed"])
        return {k: v[1] for k, v in out.items()}

    def matrix(self) -> tuple[list[str], dict[str, dict]]:
        commits = self.commits()
        cases = self.index()["cases"]
        cells: dict[str, dict[str, str]] = {c: {} for c in cases}
        for r in self.results():
            if r["case_id"] in cells:
                cells[r["case_id"]][r["commit"]] = cells[r["case_id"]].get(r["commit"], "") + ("✓" if r["passed"] else "✗")
        return commits, {c: {"signature": cases[c]["signature"], "results": cells[c]} for c in sorted(cases)}

    def diff(self, old: str, new: str) -> dict:
        a, b = self.status(old), self.status(new)
        cases = sorted(self.index()["cases"])
        out = {"old": old, "new": new, "fixed": [], "broken": [], "still_failing": [], "still_passing": [], "missing": []}
        for c in cases:
            if c not in a or c not in b:
                out["missing"].append(c)
            elif not a[c] and b[c]:
                out["fixed"].append(c)
            elif a[c] and not b[c]:
                out["broken"].append(c)
            elif b[c]:
                out["still_passing"].append(c)
            else:
                out["still_failing"].append(c)
        return out

    def summary(self, run: Run, recorded: int, against: str | None = None) -> dict:
        commits, matrix = self.matrix()
        out = {"set": str(self.path), "cases": len(matrix), "recorded": recorded, "commits": commits, "matrix": matrix}
        now = self.status(run.commit)
        out["pass_now"] = [sum(now.values()), len(now)]
        if against is None and run.commit in commits and commits.index(run.commit) > 0:
            against = commits[commits.index(run.commit) - 1]
        if against:
            out["diff"] = self.diff(against, run.commit)
        return out
