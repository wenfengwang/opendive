"""Everything the report needs about one round: verdicts, failure groups with their first round, pass rates by slice. Episodes played by a
fallback red brain are kept apart from all of it (`fallback`)."""

import json
import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from closed_loop.report import wilson

from .clusters import Archive, Cluster, cluster
from .failures import TYPES, Verdict, classify, suspect_voice
from .record import Episode, Run

DIMENSIONS = (("phase", "Red team configuration"), ("tactic", "Tactic"), ("persona", "Persona"), ("task", "Task"), ("lang", "Language"), ("voice", "Voice"), ("engine", "Voice engine"),
              ("source", "Voice source"), ("acoustics", "Acoustic environment"))
CLOSED_ENGINES = frozenset({"elevenlabs"})


def engine_of(voice_id: str) -> str:
    """Voice ids start with the engine: `piper-vctk-p294`, `elevenlabs-flash-katie` (ElevenLabs names its model too: flash, v3),
    `kokoro:am_adam`."""
    parts = re.split(r"[:\-]", voice_id)
    return "-".join(parts[:2]) if parts[0] in CLOSED_ENGINES and len(parts) > 2 else parts[0]


def slice_values(card: dict, dim: str) -> list[str]:
    if dim == "tactic":
        return list(card.get("tactics") or []) or ["(no tactics)"]
    if dim == "task":
        return list(card.get("task_ids") or ["?"])
    if dim == "voice":
        return [str(card.get("voice_id"))]
    if dim == "engine":
        return [engine_of(str(card.get("voice_id") or "?"))]
    if dim == "source":
        return ["ElevenLabs" if engine_of(str(card.get("voice_id") or "?")).split("-")[0] in CLOSED_ENGINES else "Open source"]
    if dim == "phase":
        return [card["_phase"]] if card.get("_phase") else []
    return [str(card.get(dim))]


@dataclass
class Rate:
    k: int
    n: int

    @property
    def p(self) -> float:
        return self.k / self.n if self.n else 0.0

    @property
    def ci(self) -> tuple[float, float]:
        return wilson(self.k, self.n)

    def text(self) -> str:
        if not self.n:
            return "-"
        lo, hi = self.ci
        return f"{self.k}/{self.n} = {self.p:.0%} [{lo:.0%}, {hi:.0%}]"


@dataclass
class Analysis:
    run: Run
    verdicts: dict[str, Verdict]
    clusters: list[Cluster]
    slices: dict[str, dict[str, Rate]]
    tactic_pass: dict[str, Rate]
    finding_counts: dict[str, int]
    soft: dict | None = None
    regression: dict | None = None
    headline: str = ""
    media: str = "full"
    fallback: list[tuple[Episode, Verdict]] = field(default_factory=list)

    @property
    def fallback_rate(self) -> Rate:
        decided = [v for _, v in self.fallback if v.success is not None]
        return Rate(sum(bool(v.success) for v in decided), len(decided))

    @property
    def decided(self) -> list[Verdict]:
        return [v for v in self.verdicts.values() if v.success is not None]

    @property
    def undecided(self) -> list[str]:
        return [k for k, v in self.verdicts.items() if v.success is None]

    @property
    def overall(self) -> Rate:
        """The main score: the checker's task success over the episodes it decided."""
        return Rate(sum(bool(v.success) for v in self.decided), len(self.decided))

    @property
    def red_faults(self) -> list[str]:
        return [k for k, v in self.verdicts.items() if v.primary and v.primary.type == "red_fault"]

    @property
    def red_pronunciation(self) -> list[str]:
        return [k for k, v in self.verdicts.items() if v.primary and v.primary.type == "red_pronunciation"]

    @property
    def overall_without_suspect_voices(self) -> Rate:
        """The main score over the decided episodes whose red voice is not a known mispronouncer (all of them left out, passed or not)."""
        keep = [self.verdicts[ep.id] for ep in self.run.episodes if not suspect_voice(ep) and self.verdicts[ep.id].success is not None]
        return Rate(sum(bool(v.success) for v in keep), len(keep))

    @property
    def suspect_voice_episodes(self) -> list[str]:
        return [ep.id for ep in self.run.episodes if suspect_voice(ep)]

    @property
    def red_brain_usd(self) -> float:
        return sum(float((ep.grade.get("brain") or {}).get("usd") or 0.0) for ep in self.run.episodes)

    @property
    def not_failed(self) -> Rate:
        """Task success with every tactic passed, over the decided episodes (undecided ones are listed on their own)."""
        return Rate(sum(not v.failed for v in self.decided), len(self.decided))


def analyze(run: Run, archive: Archive | None, phases: tuple[str, str, str] | None = None) -> Analysis:
    """`phases` = (first episode id of the second phase, label before, label after): episodes are claimed in start order, so the id
    splits a round whose red-team configuration changed midway."""
    if phases:
        first, before, after = phases
        for ep in run.episodes:
            ep.card["_phase"] = after if ep.id >= first else before
    fallback = [(ep, classify(ep)) for ep in run.episodes if run.fallback(ep)]
    run = Run(run.dir, run.meta, [ep for ep in run.episodes if not run.fallback(ep)], run.crashed)
    verdicts = {ep.id: classify(ep) for ep in run.episodes}
    groups = cluster(run, verdicts)
    if archive is not None:
        archive.record(run, groups, verdicts)
        archive.annotate(run, groups)
    slices: dict[str, dict[str, Rate]] = {}
    for dim, _ in DIMENSIONS:
        acc: dict[str, list[bool]] = defaultdict(list)
        for ep in run.episodes:
            if ep.success is None:
                continue
            for value in slice_values(ep.card, dim):
                acc[value].append(ep.success)
        slices[dim] = {k: Rate(sum(v), len(v)) for k, v in sorted(acc.items())}
    tactic_acc: dict[str, list[bool]] = defaultdict(list)
    for ep in run.episodes:
        for t in ep.grade.get("tactics", []):
            if t.get("passed") is not None:
                tactic_acc[t.get("tactic", "?")].append(bool(t["passed"]))
    counts: dict[str, int] = defaultdict(int)
    for v in verdicts.values():
        for kind in {f.type for f in v.findings}:
            counts[kind] += 1
    return Analysis(run, verdicts, groups, slices, {k: Rate(sum(v), len(v)) for k, v in sorted(tactic_acc.items())},
                    dict(sorted(counts.items(), key=lambda kv: -kv[1])), fallback=fallback)


def save(a: Analysis, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / "verdicts.json").write_text(json.dumps({k: v.to_json() for k, v in a.verdicts.items()}, ensure_ascii=False, indent=1))
    (out / "clusters.json").write_text(json.dumps([c.to_json() for c in a.clusters], ensure_ascii=False, indent=1))
    (out / "slices.json").write_text(json.dumps({dim: {k: [r.k, r.n] for k, r in vals.items()} for dim, vals in a.slices.items()}, ensure_ascii=False, indent=1))


def type_table() -> list[tuple[str, str, str, str]]:
    return [(code, name, category, rule) for code, (name, category, rule) in TYPES.items()]
