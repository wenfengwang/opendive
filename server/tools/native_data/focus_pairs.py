"""Training-only, reversible edits to a local field journal."""

import hashlib
import random
from collections import Counter
from dataclasses import dataclass

import numpy as np
from PIL import ImageColor
from route_c import gen
from voices.bank import read_specs

from .episode import WAIT, require
from .feedback_pairs import check_prefix
from .isolation import VOICES, Excluded
from .script import SCREEN, Line, Scenario, split_for_seed

CASES = ("empty", "ready", "other", "filled", "reveal", "reverse", "complete")
FOLDED = ("reveal", "reverse", "complete")
FIELDS = (("Terrain", "地形"), ("Vegetation", "植被"))
WORDS = ((("canyon", "峡谷"), ("plateau", "高原")), (("bamboo", "竹林"), ("clover", "三叶草")))


def complete(seeds):
    sizes = Counter(seed // len(CASES) for seed in seeds)
    require(all(n == len(CASES) for n in sizes.values()), "incomplete focus group")
    return {lang: sum(g % 2 == parity for g in sizes) for parity, lang in enumerate(("en", "zh"))}


def reserved_voices(reserved):
    identities = {v.id: v.params["voice"] for v in read_specs() if v.engine == "kokoro"}
    used = {identities[v] for v in reserved if v in identities}
    return {v for v, identity in identities.items() if identity in used}


def check_recording(scene, steps, pivots, decisions):
    history = hashlib.sha256()
    commands = []
    pending = False
    for i, (step, target) in enumerate(steps):
        check_prefix(history, decisions, step, target)
        require(len(step.results) == int(pending) and all(r.endswith(": succeeded") for r in step.results),
                "unexpected focus feedback")
        pending = target != WAIT
        key = (scene.sound_seed, i)
        pcm = hashlib.sha256(step.audio.tobytes()).digest()
        require(pivots.setdefault(key, pcm) == pcm, "different audio within focus group")
        if scene.folded and not commands and target != WAIT:
            key = (scene.sound_seed, "open")
            require(pivots.setdefault(key, history.digest()) == history.digest(), "different opening prefix")
        if scene.folded and len(commands) == 1 and step.results:
            key = (scene.sound_seed, "result")
            require(pivots.setdefault(key, step.results) == step.results, "different opening result")
        if target != WAIT:
            commands.append(target)
    require(not pending, "missing focus feedback")
    clicks = int(scene.folded) + int(scene.case in ("empty", "other", "reveal", "reverse"))
    require(all(cmd.startswith("click ") for cmd in commands[:clicks]) and len(commands) >= clicks, "missing focus click")
    expected = [] if scene.case in ("filled", "complete") else [f'type "{scene.word}"']
    require(commands[clicks:] == expected, "unexpected focus edit")
    if scene.case in ("reveal", "reverse"):
        positions = pivots.setdefault((scene.sound_seed, "field"), set())
        require(commands[1] not in positions, "field did not move after reveal")
        positions.add(commands[1])


def visible(condition):
    if not condition:
        raise Excluded("missing or inconsistent journal pixels")


def ink(region, background):
    mask = np.any(np.abs(region.astype(np.int16) - background) > 64, axis=2)
    return np.count_nonzero(mask.any(axis=0)) >= 8


@dataclass(kw_only=True)
class FocusScene(Scenario):
    case: str
    field: str
    other: str
    word: str
    colors: dict

    @property
    def folded(self):
        return self.case in FOLDED

    @property
    def setup(self):
        if self.case in ("ready", "filled"):
            return self.field
        if self.case == "other":
            return self.other

    async def prepare(self, driver, end_request):
        if self.setup:
            obs, raw = await driver.observe(0, end_request)
            self.check(obs, raw, initial=True, before_setup=True)
            left, top, right, bottom = obs.rects[self.setup]
            await driver.execute(dict(type="computer.click", at=[(left + right) // 2, (top + bottom) // 2]))

    def check(self, obs, raw, initial, before_setup=False):
        """Reject, never infer an action from a private focus flag without its visible outline."""
        state = obs.state
        visible(state.get("ready") and not state.get("overlay") and not state.get("modal"))
        values, focus = state.get("values", {}), state.get("focus")
        visible(values.get("notes") in ([], ["trail"]) and "trail" in obs.rects)
        pixels = np.frombuffer(raw, np.uint8).reshape(SCREEN[1], SCREEN[0], 3)
        x, y, right, bottom = obs.rects["trail"]
        visible(0 <= x < right - 80 and right <= SCREEN[0] and 0 <= y < bottom - 12 and bottom <= SCREEN[1])
        visible(ink(pixels[y + 4:bottom - 4, x + 4:right - 30], self.colors["card"]))
        folded = not values["notes"]
        if initial:
            visible(folded == self.folded and focus == (None if before_setup else self.setup))
        if folded:
            visible(focus is None and all(k not in values and k not in obs.rects for k in (self.field, self.other)))
            return
        visible(focus in (None, self.field, self.other) and values.get(self.other) == "")
        visible(values.get(self.field) in ("", self.word))
        if initial:
            visible(bool(values[self.field]) == (self.case == "filled"))
        labels = set()
        for name in (self.field, self.other):
            visible(name in obs.rects)
            x, y, right, bottom = obs.rects[name]
            visible(4 <= x < right - 80 and right <= SCREEN[0] - 4 and 26 <= y < bottom - 20 and bottom <= SCREEN[1] - 4)
            for edge in (y, bottom):
                strip = pixels[edge - 4:edge + 4, x + 20:right - 20]
                coverage = np.all(strip == self.colors["accent"], axis=2).any(axis=0).mean()
                visible(coverage > .9 if focus == name else coverage < .05)
            label = pixels[y - 25:y - 4, x:right]
            visible(ink(label, self.colors["card"]))
            labels.add(label.tobytes())
            visible(ink(pixels[y + 8:bottom - 8, x + 8:right - 8], self.colors["input"]) == bool(values[name]))
        visible(len(labels) == 2)


def focus_scene(seed, boundary, *, split="train"):
    require(split == "train", "focus pairs are training only")
    group, index = divmod(seed, len(CASES))
    base = group * len(CASES)
    if any(split_for_seed(i) != split for i in range(base, base + len(CASES))):
        raise Excluded("incomplete training group")
    case = CASES[index]
    rng = random.Random(base)
    lang = "zh" if group % 2 else "en"
    voices = sorted(v.id for v in VOICES if v.lang == lang and v.id not in boundary.voices)
    if not voices:
        raise Excluded("no training voice")
    voice = rng.choice(voices)
    target = rng.randrange(2)
    word = gen.V.pick(rng.choice(WORDS[target]), lang)
    page = gen.Page(rng, lang, rng.choice(gen.V.DOMAINS))
    fields = [page.input(pair, word if i == target and case in ("filled", "complete") else "") for i, pair in enumerate(FIELDS)]
    field, other = fields[target], fields[1 - target]
    for item in fields:
        item["placeholder"] = ""
        page.path[item["id"]] = [("acc", "notes", "trail")]
    if case == "reverse":
        fields.reverse()
    section = dict(id="trail", label=page.t(("Trail notes", "步道笔记")), items=fields)
    page.block([dict(type="accordion", id="notes", open=[] if case in FOLDED else ["trail"], sections=[section])], "")
    page.extra["cols"] = 1
    key = gen.key_for(seed)
    spec = page.finish(key, 0)
    brand = page.t(("Field journal", "自然观察日志"))
    spec.update(title=brand, brand=brand, heading=page.t(("Draft entry", "观察草稿")), nav=None, user=None, sub="")
    name = field["label"]
    request = (f"在步道笔记里，如果{name}一栏是空的，就填上{word}，别动另一栏。" if lang == "zh" else
               f"In trail notes, if the {name.lower()} field is empty, enter {word} in lowercase. Leave the other field alone.")
    goal = gen.Val(field["id"], "input", word, (field["id"],))
    task = gen.task(gen.GenTask(seed, "journal", lang, key, spec, request, [[goal]], page.init, {}, page.path))
    boundary.page(task.id, task.app.page)
    boundary.voice(voice)
    boundary.text(request)
    boundary.text(word)
    line = Line(request, voice, rng.choice((.9, 1., 1.1)))
    colors = {k: ImageColor.getrgb(spec["theme"]["vars"][k]) for k in ("accent", "card", "input")}
    return FocusScene(task, seed, "focus_" + case, {"request": line}, "clean", grants={"request": task},
                      pair_seed=base, frame_gap=1, case=case, field=field["id"], other=other["id"], word=word, colors=colors)
