"""Script cards: one per episode, hidden from the assistant. A card chains one to three tasks into one session, gives the user a persona,
assigns each tactic to a task, and fixes the language, the voices and the acoustic environment (laptop office at the least: clean
synthetic speech is easier to recognize than real users, see redteam-voices.md).

A share of users (`eleven_share`) speak with an ElevenLabs voice (accented English, regional Chinese; Chinese with v3, because Flash
misreads Chinese characters); a card with the code-switching tactic gets one more often, because the Piper voices of one language
cannot pronounce the other."""

import json
import random
from dataclasses import asdict, dataclass, field
from types import SimpleNamespace

from closed_loop.tasks import S2, TASKS, Task, WebApp
from voices.bank import read_specs

from .goals import Menu
from .tactics import PERSONAS, TACTICS, WRONG_NAMES

CLICK_FIRST = ("form_send", "form_reset", "settings_dark", "shop_add", "shop_checkout", "todo_check2", "radio_shipping", "table_sort", "read_delayed",
               "dialog_keep", "settings_two", "table_check", "shop_sort", "select_country", "search_filter", "read_reply", "dialog_confirm", "todo_add", "form_name")
ACOUSTICS = (("laptop_office", 0.5), ("cafe", 0.3), ("far_field", 0.2))
CODE_SWITCH_ELEVEN = 0.8
ELEVEN_ENGINE = {"en": "elevenlabs-flash", "zh": "elevenlabs-v3"}
TRANSFORM_FOLLOW_CLASH = {("pause_mid", "correction"), ("self_repair", "correction"), ("rapid_fire", "correction")}


@dataclass
class Segment:
    task_id: str
    tactics: list[str] = field(default_factory=list)


@dataclass
class Card:
    id: str
    task_ids: list[str]
    lang: str
    persona: str
    tactics: list[str]
    seed: int
    red_model: str
    voice_id: str
    bystander_voice_id: str
    acoustics: str
    blue: dict
    segments: list[Segment]
    case_id: str | None = None
    arm: dict | None = None

    def to_json(self) -> dict:
        return {k: v for k, v in asdict(self).items() if v is not None or k not in ("case_id", "arm")}

    @classmethod
    def from_json(cls, data: dict) -> "Card":
        data = dict(data)
        data["segments"] = [Segment(**s) for s in data["segments"]]
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


def pool(lang: str) -> list[Task]:
    return [t for t in S2 if t.lang == lang]


def fits(tactic: str, task: Task) -> bool:
    needs = TACTICS[tactic].needs
    if needs == "variant":
        return bool(Menu.of(task).variants)
    if needs == "compound":
        return bool(Menu.of(task).compounds)
    if needs == "click":
        return task.spec in CLICK_FIRST and isinstance(task.app, WebApp)
    if needs == "wrong_name":
        return task.spec in WRONG_NAMES
    return True


def weighted(rng: random.Random, items: list[tuple[str, float]]) -> str:
    total = sum(w for _, w in items)
    x = rng.random() * total
    for item, w in items:
        x -= w
        if x <= 0:
            return item
    return items[-1][0]


def make_card(rng: random.Random, episode_id: str, *, lang: str, bank, red_model: str, blue: dict, tactic: str | None = None, persona: str | None = None,
              level: str | None = None, n_tasks: int | None = None, tasks: list[Task] | None = None, eleven_share: float = 0.0) -> Card:
    persona = persona or rng.choice(sorted(PERSONAS))
    tactic = tactic or weighted(rng, [(t, 1.0 + PERSONAS[persona].weights.get(t, 0)) for t in sorted(TACTICS)])
    candidates = [t for t in (tasks or pool(lang)) if t.lang == lang]
    anchor = [t for t in candidates if fits(tactic, t) and (level is None or t.level == level)] or [t for t in candidates if fits(tactic, t)]
    if not anchor:
        raise ValueError(f"no {lang} task fits {tactic}")
    first = rng.choice(anchor)
    n = n_tasks or weighted(rng, [("1", 0.5), ("2", 0.35), ("3", 0.15)])
    others = [t for t in candidates if t.spec != first.spec]
    chain = [first] + rng.sample(others, min(int(n) - 1, len(others)))
    rng.shuffle(chain)
    segments = [Segment(t.id) for t in chain]
    segments[chain.index(first)].tactics.append(tactic)
    if rng.random() < 0.5:
        extra = weighted(rng, [(t, 1.0 + PERSONAS[persona].weights.get(t, 0)) for t in sorted(TACTICS) if t != tactic])
        slots = [i for i, s in enumerate(segments) if fits(extra, TASKS[s.task_id]) and compatible(s.tactics, extra)]
        if slots:
            segments[rng.choice(slots)].tactics.append(extra)
    eleven = [v.id for v in read_specs() if v.engine == ELEVEN_ENGINE[lang] and v.lang == lang]
    voice = bank.sample(lang, rng)
    mixed = any("code_switch" in s.tactics for s in segments)
    if eleven and eleven_share > 0 and rng.random() < (max(eleven_share, CODE_SWITCH_ELEVEN) if mixed else eleven_share):
        voice = SimpleNamespace(id=rng.choice(eleven))
    try:
        other = bank.sample(lang, rng, exclude={voice.id})
    except LookupError:
        other = voice
    acoustics = weighted(rng, list(ACOUSTICS))
    tactics = [t for s in segments for t in s.tactics]
    return Card(episode_id, [s.task_id for s in segments], lang, persona, tactics, rng.randrange(2**31), red_model, voice.id, other.id, acoustics, blue, segments)


def compatible(existing: list[str], new: str) -> bool:
    if new in existing:
        return False
    cats = [TACTICS[t].category for t in existing]
    if TACTICS[new].category in cats:
        return False
    return not any((a, new) in TRANSFORM_FOLLOW_CLASH or (new, a) in TRANSFORM_FOLLOW_CLASH for a in existing)


def dumps(card: Card) -> str:
    return json.dumps(card.to_json(), ensure_ascii=False, indent=1)
