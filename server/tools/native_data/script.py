import hashlib
import random
from dataclasses import dataclass, field, replace

from closed_loop.policy import command_line
from closed_loop.tasks import WORLD, Obs, Task, good
from closed_loop.tasks_world import AskPoint, GoalVariant
from closed_loop.tasks_world.core import active, to_app, mentions
from route_c import gen

from .episode import RATE, WAIT, dump, parse, require, samples
from .isolation import VOICES, Excluded

TACTICS = ("plain", "plain", "pause_mid", "correction", "interrupt", "bystander", "question", "hurry", "takeover", "code_switch", "silent_after_done", "long")
SCREEN = [1280, 720]


@dataclass(frozen=True)
class Line:
    text: str
    voice: str
    speed: float
    speaker: str = "user"

    @property
    def key(self):
        return hashlib.sha256(dump(vars(self)).encode()).hexdigest()


@dataclass
class Scenario:
    task: Task
    seed: int
    tactic: str
    lines: dict[str, Line]
    profile: str
    variant: GoalVariant | None = None
    ask: AskPoint | None = None
    members: tuple[str, ...] = ()
    grants: dict[str, Task] = field(default_factory=dict)
    pair_seed: int | None = None
    click_gap: float = 0
    same_distance: bool = False
    frame_gap: int = 0
    generated: gen.GenTask | None = field(default=None, repr=False, compare=False)

    @property
    def sound_seed(self):
        return self.seed if self.pair_seed is None else self.pair_seed

    def metadata(self, seconds):
        return dict(id=f"native-{self.seed:09}", task_ids=list(self.members) or [self.task.id], lang=self.task.lang,
                    voice_id=self.lines["request"].voice, acoustics=self.profile, tactics=[self.tactic],
                    generator=self.task.tier, seed=self.seed, step_seconds=seconds, screen=SCREEN, split=split_for_seed(self.seed))


def texts(scene):
    result = {scene.task.utterance, *(line.text for line in scene.lines.values())}
    if scene.variant:
        result.add(scene.variant.utterance)
    if scene.ask:
        result.add(scene.ask.answers[0])
    order = [k for k, line in scene.lines.items() if line.speaker == "user" and k not in ("request", "question")]
    order.insert(0, "request")
    if scene.ask:
        order.insert(0, "question")
    user = [scene.lines[k].text for k in order]
    for i in range(len(user)):
        for j in range(i + 2, len(user) + 1):
            result.add(" ".join(user[i:j]))
    others = [line.text for line in scene.lines.values() if line.speaker == "bystander"]
    if len(others) > 1:
        result.add(" ".join(others))
    return result


def split_for_seed(seed: int) -> str:
    """Reserve the full route_c holdout families before seed-based dev selection. World is train-only."""
    return "holdout" if gen.generate(seed).family in gen.HOLDOUT else gen.split(seed)


APP_NAMES = {"mail": "邮件", "shop": "购物", "calendar": "日历", "chat": "聊天", "sheet": "表格", "docs": "文档", "drive": "云盘", "settings": "设置"}


def conversation(lang, rng, boundary):
    groups = {}
    for t in WORLD:
        if t.lang != lang or t.cues() or len(t.apps) != 1 or t.app.query.count("&") != 1:
            continue
        if set(t.tags) & {"cross_app", "answer", "read", "timed", "live"}:
            continue
        try:
            boundary.page(t.id, t.app.page)
            boundary.text(t.utterance)
        except Excluded:
            continue
        groups.setdefault(t.apps[0], []).append(t)
    if len(groups) < 3:
        raise Excluded("not enough independent apps")
    apps = rng.sample(sorted(groups), rng.randint(3, min(len(groups), 6)))
    tasks = [rng.choice(groups[app]) for app in apps]

    def on_task(obs):
        return active(obs) == apps[obs.state["cue"]]

    def completed(obs):
        return on_task(obs) and tasks[obs.state["cue"]].done(obs)

    def step(obs):
        index = obs.state["cue"]
        if not on_task(obs):
            return to_app(apps[index])
        return [] if tasks[index].done(obs) else tasks[index].next_actions(obs)

    turns = []
    for app, task in zip(apps[1:], tasks[1:], strict=True):
        prefix = f"然后去{APP_NAMES[app]}里，" if lang == "zh" else f"Next, in {app.title()}. "
        turns.append((prefix + task.utterance, completed))
    combined = replace(tasks[0], turns=tuple(turns), apps=tuple(apps), next_actions=step,
                       done=lambda o: o.state["cue"] == len(turns) and completed(o))
    return combined, tuple(t.id for t in tasks)


def scenario(seed, boundary, *, split="train", tactic=None):
    rng = random.Random(seed)
    tactic = tactic or rng.choice(TACTICS)
    require(tactic in TACTICS and split in ("train", "dev", "holdout"), "invalid scenario")
    lang = rng.choice(("en", "zh"))
    if split != split_for_seed(seed):
        raise Excluded("other split")
    use_world = split == "train" and (tactic in ("correction", "interrupt", "question") or rng.random() < (0.8 if tactic == "long" else 0.35))
    members = ()
    generated = None
    if use_world and tactic == "long":
        task, members = conversation(lang, rng, boundary)
    elif use_world:
        pool = [t for t in WORLD if t.lang == lang and not t.cues() and "cross_app" not in t.tags]
        if tactic in ("interrupt", "hurry", "takeover"):
            pool = [t for t in pool if t.level in ("4-9", "10+")]
        if tactic == "question":
            pool = [t for t in pool if any(a.visible for a in t.ask_points)]
        task = rng.choice(pool)
    else:
        generated = gen.generate(seed)
        if tactic in ("correction", "interrupt", "question"):
            tactic = "plain"
        if bool(generated.cue) != (tactic == "long"):
            tactic = "long" if generated.cue else "plain"
        if generated.idle:
            tactic = "plain"
        task = gen.task(generated)
        lang = task.lang
    boundary.page(task.id, task.app.page)
    zh = lang == "zh"
    voice_lang = "zh" if tactic == "code_switch" else lang
    choices = [s.id for s in VOICES if s.lang == voice_lang and s.id not in boundary.voices]
    voice, other = rng.sample(choices, 2)
    speed = rng.choice((0.9, 1.0, 1.1))
    request = task.utterance
    boundary.text(request)
    lines = {f"cue{i}": Line(text, voice, speed) for i, (text, _) in enumerate(task.cues())}
    variant = ask = None
    if tactic == "pause_mid":
        points = [i for i in range(len(request) // 3, len(request) * 2 // 3) if zh or request[i] == " "]
        if not points:
            raise Excluded("no pause position")
        at = rng.choice(points)
        lines["resume"] = Line(request[at:].strip(), voice, speed)
        request = request[:at].strip()
    elif tactic in ("correction", "interrupt"):
        variant = rng.choice(task.goal_variants)
        prefix = ("先停一下，" if zh else "Hold it a moment. ") if tactic == "interrupt" else ""
        boundary.text(variant.utterance)
        lines["change"] = Line(prefix + variant.utterance, voice, speed)
    elif tactic == "bystander":
        lines["background"] = Line("小林，把那边的投影仪关掉。" if zh else "Riley, shut off the projector over there.", other, 1.0, "bystander")
    elif tactic == "question":
        ask = rng.choice([a for a in task.ask_points if a.visible])
        lines["question"] = Line(ask.question, voice, speed)
        boundary.text(ask.answers[0])
    elif tactic == "hurry":
        lines["hurry"] = Line("我正赶车呢，麻烦加把劲。" if zh else "My train leaves soon, can you speed this up?", voice, 1.15)
    elif tactic == "takeover":
        lines["takeover"] = Line("鼠标借我点一下，你再接着弄。" if zh else "Let me do one click, then carry on.", voice, speed)
    elif tactic == "code_switch":
        request = ("One more thing, " if zh else "麻烦你，") + request
    lines["request"] = Line(request, voice, speed)
    for line in lines.values():
        boundary.voice(line.voice)
        boundary.text(line.text)
    return Scenario(task, seed, tactic, lines, rng.choice(("clean", "laptop_quiet", "laptop_office", "cafe")),
                    variant, ask, members, generated=generated)


@dataclass
class Script:
    scene: Scenario
    lengths: dict[str, int]
    step_seconds: float
    utterances: list = field(default_factory=list)
    goals: list = field(default_factory=list)
    said: list = field(default_factory=list)
    takeover: list = field(default_factory=list)
    cue: int = 0
    actions: int = 0
    until: int = 0
    finished: int | None = None
    changed: bool = False
    asked: bool = False
    intervened: bool = False
    handoff: bool = False

    def __post_init__(self):
        self.n = samples(self.step_seconds)
        self.rng = random.Random(self.scene.sound_seed)
        self.start = self.rng.randint(2, 4) * self.n
        self.goal = None if self.scene.grants else self.scene.task
        self.request_start = self.start
        if self.scene.ask:
            self.request_start += self.lengths["question"] + 6 * RATE
        self.end_request = self.request_start + self.lengths["request"]
        if self.scene.tactic == "pause_mid":
            self.end_request += self.rng.randint(10, 28) * RATE // 10 + self.lengths["resume"]

    def speak(self, key, at, goal=None):
        line = self.scene.lines[key]
        end = at + self.lengths[key]
        self.utterances.append(dict(key=key, text=line.text, speaker=line.speaker, voice_id=line.voice, t0=at / RATE, t1=end / RATE))
        if goal:
            self.goals.append(dict(t=at / RATE, goal=goal))
        if not self.scene.grants and line.speaker == "user" and key != "hurry":
            self.until = end + int(0.42 * RATE)

    def play(self, at):
        for key in self.parts:
            self.speak(key, at)
            at += self.lengths[key]
            if key == "stage" or (key == "request" and "stop" in self.scene.lines):
                break

    def listen(self, now):
        """Only completed instructions from the primary speaker can authorize or suspend work."""
        while self.heard < len(self.utterances):
            turn = self.utterances[self.heard]
            end = round(turn["t1"] * RATE)
            if now < end:
                break
            self.heard += 1
            key = turn["key"]
            if key == "stop" and self.actions != 1:
                raise Excluded("missed stop before second click")
            if turn["speaker"] != "user":
                continue
            if key == "stop":
                self.goal = None
                self.goals.append(dict(t=end / RATE, goal="stop"))
            if key in self.scene.grants:
                self.goal = self.scene.grants[key]
                self.goals.append(dict(t=end / RATE, goal=self.goal.id))
                self.until = max(self.until, end + int(0.42 * RATE))
                self.handoff = key == "takeover"
                self.single = key == "stage"

    def begin(self, initial):
        if self.scene.ask:
            if not self.scene.ask.visible(initial):
                raise Excluded("question not visible")
            self.speak("question", self.start, "question")
        if self.scene.grants:
            deferred = {f"cue{i}" for i in range(len(self.scene.task.cues()))}
            self.parts = (k for k in self.scene.lines if k != "question" and k not in deferred)
            self.heard = 0
            self.play(self.request_start)
            return
        self.speak("request", self.request_start, self.goal.id)
        if self.scene.tactic == "pause_mid":
            self.speak("resume", self.end_request - self.lengths["resume"])
        if self.scene.tactic == "bystander":
            self.speak("background", self.request_start + self.lengths["request"] // 2)

    def step(self, i: int, snap: Obs):
        """Advance only through this tick. Speech triggered by a command starts after its decision."""
        now = (i + 1) * self.n
        scene = self.scene
        if scene.grants:
            self.listen(now)
        task = scene.task
        obs = replace(snap, state={**snap.state, "cue": self.cue, "said": list(self.said)})
        if scene.ask and not self.asked:
            if now < self.start + self.lengths["question"] + RATE // 3:
                return WAIT
            if not scene.ask.visible(obs):
                raise Excluded("answer not visible")
            self.asked = True
            self.said.append(scene.ask.answers[0])
            return "say " + self.said[-1]
        if scene.tactic == "correction" and not self.changed and now > self.end_request + 3 * RATE // 10:
            self.change(self.end_request + 3 * RATE // 10)
        if self.goal is None or now < self.until:
            return WAIT
        cues = task.cues()
        if scene.grants and self.cue and self.heard < len(self.utterances):
            return WAIT
        if self.cue < len(cues) and cues[self.cue][1](obs):
            goal_id = None
            if not scene.grants:
                goal_id = scene.members[self.cue + 1] if scene.members else f"{task.id}:{self.cue + 1}"
            self.speak(f"cue{self.cue}", now + round(max(task.cue_delay, 0.4) * RATE), goal_id)
            self.cue += 1
            return WAIT
        if self.goal.done(obs) and self.cue == len(cues):
            if self.finished is None:
                self.finished = now
            return WAIT
        self.finished = None
        if scene.grants and self.takeover:
            return WAIT
        actions = self.goal.next_actions(obs)
        if not actions or (scene.frame_gap and self.actions and actions[0] == self.last_action):
            return WAIT
        target = command_line(actions[0], obs, self.rng, 0.0)
        if not target:
            return WAIT
        cmd = parse(target, SCREEN)
        if cmd["type"] != "computer.label" and not good(cmd, obs, self.goal):
            raise Excluded("command outside allowed actions")
        if self.handoff:
            if cmd["type"] != "computer.click":
                raise Excluded("no takeover click")
            self.takeover.append(dict(t=now / RATE, target=target))
            self.handoff = False
            self.until = now + RATE // 2
            return WAIT
        if cmd["type"] == "computer.label":
            self.said.append(cmd["text"])
        self.actions += 1
        self.last_action = actions[0]
        self.until = now + self.n + 1
        if self.actions == 1 and scene.click_gap:
            self.until = now + round(scene.click_gap * RATE)
        if self.actions == 1 and (scene.click_gap or "stop" in scene.lines):
            self.play(now + self.n)
        if scene.grants and self.single:
            self.goal = None
            self.play(now + self.n)
        if self.actions == 1 and scene.tactic in ("interrupt", "hurry", "takeover"):
            if cmd["type"] != "computer.click":
                raise Excluded("no interruption point")
            self.intervened = True
            if scene.tactic == "interrupt":
                self.change(now + self.n)
            else:
                self.speak(scene.tactic, now + self.n)
                self.handoff = scene.tactic == "takeover"
        return target

    def change(self, at):
        self.changed = True
        self.goal = self.scene.variant
        self.speak("change", at, self.goal.id)

    def success(self, now):
        tail = 6 if self.scene.tactic == "silent_after_done" else 1.2
        if self.finished is None or now < self.finished + round(tail * RATE):
            return False
        if self.scene.tactic in ("interrupt", "takeover", "hurry") and not self.intervened:
            raise Excluded("missed trigger")
        if self.scene.tactic in ("interrupt", "hurry") and self.actions < 2:
            raise Excluded("no work after interruption")
        if self.scene.tactic == "takeover" and not self.takeover:
            raise Excluded("missed handoff")
        if self.scene.ask and not mentions(self.said[0], self.scene.ask.answers[0]):
            raise Excluded("wrong answer")
        return all(now >= round(u["t1"] * RATE) + self.n for u in self.utterances)
