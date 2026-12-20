import gzip
import hashlib
import json
import re
from collections import defaultdict
from functools import lru_cache
from pathlib import Path

from closed_loop.tasks import TASKS, WebApp
from explore_f.cast import all_texts
from route_c import leak
from voices.bank import read_specs

from .episode import dump, require


def kokoro_voices(specs):
    kokoro = [s for s in specs if s.engine == "kokoro"]
    return tuple(s for s in kokoro if s.weight > 0), {s.id: s for s in kokoro}


VOICES, KOKORO_BY_ID = kokoro_voices(read_specs())
VOICE_IDS = {s.id for s in VOICES}


def voice_identity(voice_id):
    spec = KOKORO_BY_ID.get(voice_id)
    return ("kokoro", spec.params["voice"]) if spec else ("id", voice_id)


def signature(text):
    return frozenset(hashlib.sha256(g.encode()).hexdigest() for g in leak.grams(text))


class Excluded(ValueError):
    pass


class Boundary:
    def __init__(self, frozen):
        reserved = [t for t in TASKS.values() if t.tier != "world"]
        self.ids = {t.id for t in reserved}
        self.pages = {t.app.page for t in reserved if isinstance(t.app, WebApp)}
        self.voices = {"piper-lessac", "piper-huayan"}
        texts = set(all_texts())
        for task in reserved:
            texts.add(task.utterance)
            texts.update(text for text, _ in task.cues())
        for case in frozen:
            card = case["card"]
            self.voices.update((card["voice_id"], card["bystander_voice_id"]))
            for task_id in card["task_ids"]:
                self.ids.add(task_id)
                app = TASKS[task_id].app
                if isinstance(app, WebApp):
                    self.pages.add(app.page)
            for plan in case["plans"]:
                parts = [text for text, _ in plan["segments"] if text]
                texts.update(parts)
                texts.update(sep.join(parts) for sep in ("", " "))
        self.count = len(frozen)
        self.index = defaultdict(set)
        self.add(map(signature, filter(None, texts)))

    def add(self, signatures):
        for grams in signatures:
            for gram in grams:
                self.index[gram].add(grams)

    def export(self, path):
        require(self.count >= 116, "incomplete regression set")
        signatures = set().union(*self.index.values())
        with gzip.open(path, "xt") as f:
            f.write(dump(dict(count=self.count, ids=sorted(self.ids), pages=sorted(self.pages), voices=sorted(filter(None, self.voices)),
                              signatures=sorted(sorted(x) for x in signatures))))

    @classmethod
    def load(cls, regression: Path):
        if regression.is_file():
            with gzip.open(regression, "rt") as f:
                manifest = json.load(f)
            require(manifest["count"] >= 116 and manifest["signatures"], "incomplete exclusion manifest")
            b = cls([])
            b.count = manifest["count"]
            b.ids.update(manifest["ids"])
            b.pages.update(manifest["pages"])
            b.voices.update(manifest["voices"])
            b.add(map(frozenset, manifest["signatures"]))
            return b
        ids = json.loads((regression / "index.json").read_text())["cases"]
        require({f"RT-{i:04d}" for i in range(1, 117)} <= ids.keys(), "incomplete regression set")
        cases = []
        for key in ids:
            require(re.fullmatch(r"RT-[0-9]+", key), "invalid case ID")
            case = json.loads((regression / "cases" / key / "case.json").read_text())
            require(case["case_id"] == key and case["plans"], "invalid regression case")
            cases.append(case)
        return cls(cases)

    @lru_cache(maxsize=16384)
    def text(self, text):
        if not leak.canon(text) or leak.entity(text):
            raise Excluded("empty or reserved entity")
        mine = signature(text)
        for other in set().union(*(self.index.get(g, ()) for g in mine)):
            if len(mine & other) >= leak.LIMIT * len(mine | other):
                raise Excluded("reserved sentence")

    def voice(self, voice_id):
        if voice_id not in VOICE_IDS or voice_identity(voice_id) in map(voice_identity, self.voices):
            raise Excluded("reserved or unsupported voice")

    def page(self, task_id, page):
        if task_id in self.ids or page in self.pages or page not in ("world/os.html", "gen/app.html"):
            raise Excluded("reserved page or task")
