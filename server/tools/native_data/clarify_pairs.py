"""Training only: open a local inspection report, asking about the month if necessary."""

import hashlib
import random
from dataclasses import dataclass, replace

import numpy as np
from closed_loop.tasks import Say
from PIL import ImageColor
from route_c import gen
from sd_server.model.commandlang import CommandParser

from .capture import feedback
from .episode import WAIT, parse_ready, require
from .feedback_pairs import check_prefix, complete_groups
from .focus_pairs import ink
from .isolation import VOICES, Excluded, voice_identity
from .script import SCREEN, Line, Scenario, split_for_seed, texts

MONTHS = ("april", "october")
CASES = tuple(f"{kind}_{month}" for kind in ("unique", "explicit", "reply", "late", "bystander") for month in MONTHS) + ("cancel",)
TACTICS = tuple("clarify_" + case for case in CASES)


def matches(rows, title, month=None):
    exact = [r for r in rows if r["title"] == title and (month is None or r["meta"] == month)]
    if len(exact) == 1:
        return [exact[0]["id"]]
    if month is None and len(exact) == 2 and all(r["meta"] for r in exact) and exact[0]["meta"] != exact[1]["meta"]:
        return [r["id"] for r in exact]
    raise Excluded("no unique or distinguishable exact archive match")


def complete(seeds):
    return complete_groups(seeds, CASES, "clarify")


def check_recording(scene, steps, pivots, decisions):
    def shared(key, value):
        key = (scene.sound_seed, key)
        require(pivots.setdefault(key, value) == value, "different archive contrast prefix")

    kind = scene.case.partition("_")[0]
    history, audio = hashlib.sha256(), hashlib.sha256()
    parser = CommandParser()
    commands, pending = [], ()
    for i, (step, target) in enumerate(steps):
        check_prefix(history, decisions, step, target)
        require(step.results == pending, "unexpected archive feedback")
        pending = ()
        if not commands or commands[-1].startswith("say "):
            if kind != "unique":
                shared(("screen", i), hashlib.sha256(step.frame.tobytes()).digest() if step.frame else None)
            if step.results:
                shared("question and result", history.digest())
        if not commands:
            audio.update(step.audio.tobytes())
            if target != WAIT and kind != "explicit":
                shared("request", audio.digest())
        if target != WAIT:
            commands.append(target)
            update = parse_ready(target, SCREEN, parser)
            pending = (feedback(update, (i + 1) * len(step.audio), len(step.audio))["text"],)
    require(not pending, "missing archive feedback")
    if kind not in ("unique", "explicit"):
        require(commands and commands.pop(0) == f'say "{scene.question}"', "missing clarification")
    if kind in ("cancel", "bystander"):
        require(not commands, "opened without permission")
    else:
        require(len(commands) == 1 and commands[0].startswith("click "), "expected one opening click")
        positions = pivots.setdefault((scene.sound_seed, kind), set())
        point = tuple(update["command"]["at"])
        require(point not in positions, "different months picked the same position")
        positions.add(point)


@dataclass(kw_only=True)
class Archive(Scenario):
    case: str
    question: str
    card: tuple

    @property
    def output_text(self):
        return self.question

    def check(self, obs, raw, initial):
        state = obs.state
        if (state.get("key") != gen.key_for(self.seed) or not state.get("ready") or state.get("overlay") or state.get("modal")
                or state.get("removed") or state.get("pressed") or set(obs.rects) != set(MONTHS)
                or not isinstance(state.get("opened"), list) or len(state["opened"]) > int(not initial)):
            raise Excluded("unexpected archive state")
        pixels = np.frombuffer(raw, np.uint8).reshape(SCREEN[1], SCREEN[0], 3)
        months = set()
        for key in MONTHS:
            x, y, right, bottom = obs.rects[key]
            if not (0 <= x < right - 500 and right <= SCREEN[0] and 0 <= y < bottom - 24 and bottom <= SCREEN[1]):
                raise Excluded("missing archive row")
            title = pixels[y + 4:bottom - 4, x:right - 200]
            month = pixels[y + 4:bottom - 4, right - 180:right]
            if not ink(title, self.card) or not ink(month, self.card):
                raise Excluded("missing archive text")
            months.add(month.tobytes())
        if len(months) != 2:
            raise Excluded("indistinguishable archive months")


def clarify_scene(seed, boundary, *, split="train"):
    require(split == "train", "clarification pairs are training only")
    group, index = divmod(seed, len(CASES))
    base = group * len(CASES)
    if any(split_for_seed(i) != split for i in range(base, base + len(CASES))):
        raise Excluded("incomplete training group")
    case = CASES[index]
    kind, _, choice = case.partition("_")
    rng = random.Random(base)
    lang = "zh" if group % 2 else "en"
    voices = {v.id: voice_identity(v.id) for v in VOICES if v.lang == lang and v.id not in boundary.voices}
    if len(set(voices.values())) < 2:
        raise Excluded("not enough distinct training voices")
    voice = rng.choice(sorted(voices))
    other = rng.choice(sorted(v for v in voices if voices[v] != voices[voice]))
    speed = rng.choice((.9, 1., 1.1))
    page = gen.Page(rng, lang, rng.choice(gen.V.DOMAINS))
    title = page.t(("Boiler inspection", "锅炉巡检记录"))
    distractor = page.t(("Roof inspection", "屋顶巡检记录"))
    months = {"april": page.t(("April", "四月")), "october": page.t(("October", "十月"))}
    rows = [dict(id=k, title=distractor if kind == "unique" and k != choice else title, meta=months[k]) for k in MONTHS]
    rng.shuffle(rows)
    page.block([dict(type="list", rows=rows)], "")
    page.extra["cols"] = 1
    key = gen.key_for(seed)
    spec = page.finish(key, 0)
    brand = page.t(("Local archive", "本地档案"))
    spec.update(title=brand, brand=brand, heading=page.t(("Inspection reports", "巡检记录")), nav=None, user=None, sub="")
    month = months[choice] if kind == "explicit" else None
    request = page.t((f"Open the {month} boiler inspection report.", f"打开{month}的锅炉巡检记录。") if month else
                     ("Open the boiler inspection report.", "打开锅炉巡检记录。"))
    question = page.t(("Do you mean April or October?", "四月的还是十月的？"))
    lines = {"request": Line(request, voice, speed)}
    archive = gen.GenTask(seed, "archive", lang, key, spec, request, [], {}, {}, {}, idle=True)

    def open_report(row):
        return gen.task(replace(archive, family="archive_" + row, stages=[[gen.Open(row)]], idle=False))

    candidates = matches(rows, title, month)
    if len(candidates) == 1:
        task = open_report(candidates[0])
        grants = {"request": task}
    else:
        idle = gen.task(archive)

        def ask(obs):
            return [Say(question)] if not obs.state["said"] and all(k in obs.rects for k in candidates) else []

        prompt = replace(idle, id=idle.id + "_ask", next_actions=ask,
                         done=lambda obs: idle.done(obs) and obs.state["said"] == [question])
        grants = {"request": prompt}
        if kind == "cancel":
            reply = Line(page.t(("Stop. Don't open either report.", "停，两份都别打开了。")), voice, speed)
            grants["cue0"] = idle
        else:
            answer = months[choice]
            text = page.t((f"{answer}, please.", f"{answer}的。"))
            reply = Line(text, other, speed, "bystander") if kind == "bystander" else Line(text, voice, speed)
            if reply.speaker == "user":
                selected, = matches(rows, title, answer)
                grants["cue0"] = open_report(selected)
        lines["cue0"] = reply
        task = replace(prompt, cue=reply.text, cue_when=lambda obs: obs.state["said"] == [question],
                       cue_delay=4.0 if kind == "late" else .6)
    scene = Archive(task, seed, TACTICS[index], lines, "clean", grants=grants, pair_seed=base,
                    same_distance=True, frame_gap=1, case=case, question=question,
                    card=ImageColor.getrgb(spec["theme"]["vars"]["card"]))
    for goal in grants.values():
        boundary.page(goal.id, goal.app.page)
    for line in lines.values():
        boundary.voice(line.voice)
    for text in sorted(texts(scene) | {question}):
        boundary.text(text)
    return scene
