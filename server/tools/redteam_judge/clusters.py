"""Groups the primary failures of a round by root cause and remembers, across rounds, where each group was first seen.

A group's signature is the failure kind plus its trigger: the tactic in play at the failing moment when it is a tactic that provokes that
kind, or, for kinds that depend on the screen and the task (a wrong click, a late command, stopping early...), the family of the task
being worked on at that moment. Timing and hearing
kinds (started early, did not halt, misheard...) are not split by task: the same cause shows up on every task. Inside a group,
`variants` keeps what differs (for a mishearing, the confused words).

The archive is a directory shared by all rounds: `runs.jsonl` (one line per judged round) and `clusters.json` (per signature, the
number of episodes in every round). The first round of a signature is the earliest by `started`, whatever order rounds are judged in.
Episodes that ended on a red-team fault, and hearing failures under a red voice known to mispronounce, are not failures of the blue team
and form no group.
"""

import json
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .failures import TACTIC_KINDS, TYPES, Verdict
from .record import Run

TASK_SCOPED = frozenset({"wrong_target", "wrong_text", "wrong_order", "wrong_input", "late", "stopped_early", "unknown", "acted_unneeded",
                         "idle_after_heard", "tactic_failed", "miscorrected"})
VARIANT_SPLIT = frozenset({"misheard", "miscorrected"})


def signature(kind: str, tactic: str | None, family: str) -> str:
    """A tactic is the trigger only when it is one that provokes this kind of failure (a mishearing during a hurry is a mishearing);
    otherwise screen and task kinds are grouped by task family and timing and hearing kinds across tasks."""
    if tactic and kind in TACTIC_KINDS.get(tactic, ()):
        return f"{kind}|{tactic}"
    return f"{kind}|task:{family}" if kind in TASK_SCOPED else f"{kind}|-"


@dataclass
class Cluster:
    signature: str
    type: str
    scope: str
    episodes: list[str] = field(default_factory=list)
    evidence: dict[str, str] = field(default_factory=dict)
    variants: Counter = field(default_factory=Counter)
    langs: Counter = field(default_factory=Counter)
    representative: str = ""
    first_seen: dict | None = None
    new: bool = False

    @property
    def name(self) -> str:
        return TYPES[self.type][0]

    @property
    def count(self) -> int:
        return len(self.episodes)

    def to_json(self) -> dict:
        out = asdict(self)
        out.update(name=self.name, count=self.count, variants=dict(self.variants), langs=dict(self.langs))
        return out


def dedupe_key(sig: str, variant: str) -> str:
    kind = sig.split("|", 1)[0]
    return f"{sig}|{variant}" if kind in VARIANT_SPLIT and variant else sig


def cluster(run: Run, verdicts: dict[str, Verdict]) -> list[Cluster]:
    groups: dict[str, Cluster] = {}
    sizes = {ep.id: len(ep.events) for ep in run.episodes}
    for ep in run.episodes:
        v = verdicts[ep.id]
        if not v.primary or v.primary.category == "red":
            continue
        p = v.primary
        sig = signature(p.type, p.tactic, ep.family_at(p.t))
        c = groups.setdefault(sig, Cluster(sig, p.type, sig.split("|", 1)[1]))
        c.episodes.append(ep.id)
        c.evidence[ep.id] = p.evidence
        c.langs[ep.card.get("lang", "?")] += 1
        if p.variant:
            c.variants[p.variant] += 1
    for c in groups.values():
        c.representative = min(c.episodes, key=lambda e: (sizes[e], e))
    return sorted(groups.values(), key=lambda c: (-c.count, c.signature))


class Archive:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.mkdir(parents=True, exist_ok=True)
        self.runs_file = self.path / "runs.jsonl"
        self.clusters_file = self.path / "clusters.json"

    def runs(self) -> dict[str, dict]:
        if not self.runs_file.exists():
            return {}
        out = {}
        for line in self.runs_file.read_text().splitlines():
            if line.strip():
                row = json.loads(line)
                out[row["run_id"]] = row
        return out

    def signatures(self) -> dict[str, dict[str, int]]:
        return json.loads(self.clusters_file.read_text()) if self.clusters_file.exists() else {}

    def record(self, run: Run, clusters: list[Cluster], verdicts: dict[str, Verdict]) -> None:
        runs = self.runs()
        runs[run.id] = {"run_id": run.id, "started": run.started, "commit": run.commit, "backend": run.blue.get("backend"), "mode": run.mode,
                        "path": str(run.dir), "sample": run.sample, "episodes": len(run.episodes),
                        "failed": sum(v.failed for v in verdicts.values()), "success": sum(bool(v.success) for v in verdicts.values()), "undecided": sum(v.success is None for v in verdicts.values()),
                        "red_faults": sum(bool(v.primary and v.primary.type == "red_fault") for v in verdicts.values())}
        self.runs_file.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in sorted(runs.values(), key=lambda r: (r["started"], r["run_id"]))))
        sigs = self.signatures()
        for counts in sigs.values():
            counts.pop(run.id, None)
        for c in clusters:
            sigs.setdefault(c.signature, {})[run.id] = c.count
        self.clusters_file.write_text(json.dumps({k: v for k, v in sorted(sigs.items()) if v}, ensure_ascii=False, indent=1))

    def first_seen(self, sig: str) -> dict | None:
        runs = self.runs()
        seen = [runs[r] for r, n in self.signatures().get(sig, {}).items() if n and r in runs]
        if not seen:
            return None
        first = min(seen, key=lambda r: (r["started"], r["run_id"]))
        return {"run_id": first["run_id"], "commit": first["commit"], "started": first["started"]}

    def annotate(self, run: Run, clusters: list[Cluster]) -> None:
        for c in clusters:
            c.first_seen = self.first_seen(c.signature)
            c.new = c.first_seen is not None and c.first_seen["run_id"] == run.id
