import hashlib
from types import SimpleNamespace

import numpy as np
import pytest

from closed_loop.tasks import Obs
from native_data.batch import verify
from native_data.capture import record
from native_data.cues import CASES, cue_scene
from native_data.episode import RATE, WAIT, dump, parse, replay, rows
from native_data.isolation import Boundary, Excluded, signature
from native_data.overlap import coverage
from native_data.script import SCREEN, Script, scenario
from native_data.sound import clip_path, clips_for, microphone
from voices.audio import write_wav


@pytest.fixture(scope="module")
def boundary():
    return Boundary([])


def scene(group, case, boundary):
    return cue_scene(group * len(CASES) + CASES.index(case), boundary)


class Settings:
    controls = {"nav_general": (128, 144), "nav_notifications": (128, 216), "go_about": (640, 144),
                "go_storage": (640, 216), "go_notif_mail": (640, 288), "go_notif_chat": (640, 360)}

    def __init__(self):
        self.page = "sound"
        self.sub = None
        self.clicks = []

    def snapshot(self):
        visible = ["nav_general", "nav_notifications"]
        if self.page == "general":
            visible += ["go_about", "go_storage"]
        elif self.page == "notifications":
            visible += ["go_notif_mail", "go_notif_chat"]
        rects = {"settings." + k: (x - 20, y - 20, x + 20, y + 20) for k, (x, y) in self.controls.items() if k in visible}
        return Obs(dict(os=dict(active="settings"), settings=dict(page=self.page, sub=self.sub)), rects)

    def click(self, cmd):
        assert cmd["type"] == "computer.click"
        key, = [key for key, xy in self.controls.items() if list(xy) == cmd["at"]]
        assert "settings." + key in self.snapshot().rects
        self.clicks.append(key)
        if key.startswith("nav_"):
            self.page = key[4:]
        else:
            self.sub = key.split("_")[-1]

    async def observe(self, now, end_request):
        return self.snapshot(), bytes([len(self.clicks)]) * (1280 * 720 * 3)

    async def execute(self, cmd):
        self.click(cmd)


COMMON = RATE * 3 // 4


def markers(s, **lengths):
    tracks = {}
    for key, line in s.lines.items():
        track = np.full(lengths.get(key, RATE + 37), .03 + int(line.key[:6], 16) / 2**27, dtype=np.float32)
        track[:COMMON] = .025
        tracks[key] = track
    return tracks


def run(s, seconds=.2, **lengths):
    tracks = markers(s, **lengths)
    script = Script(s, {k: len(x) for k, x in tracks.items()}, seconds)
    ui = Settings()
    script.begin(ui.snapshot())
    history, actions = [], []
    for i in range(200):
        now = (i + 1) * script.n
        before = len(script.takeover)
        snap = ui.snapshot()
        label = script.step(i, snap)
        history.append((snap, label))
        if before < len(script.takeover):
            assert label == WAIT
            ui.click(parse(script.takeover[-1]["target"], SCREEN))
        elif label != WAIT:
            actions.append((now, label))
            ui.click(parse(label, SCREEN))
        if script.success(now):
            assert ui.sub and script.goal.done(ui.snapshot())
            return SimpleNamespace(script=script, history=history, actions=actions, n=script.n,
                                   turns={u["key"]: u for u in script.utterances}, pcm=microphone(script, tracks, now))
    pytest.fail("cue never finished")


def same_prefix(left, right, key):
    fork = round(left.turns[key]["t0"] * RATE) + COMMON
    assert left.pcm[:2 * fork] == right.pcm[:2 * fork]
    assert left.pcm[2 * fork:2 * fork + 64] != right.pcm[2 * fork:2 * fork + 64]
    count = fork // left.n
    assert left.history[:count] == right.history[:count]


@pytest.mark.parametrize("group", [13, 22])
@pytest.mark.parametrize("seconds", [.1, .2, .25])
def test_matched_prefixes_and_permissions(boundary, group, seconds):
    runs = {case: run(scene(group, case, boundary), seconds) for case in CASES}
    direct = runs["aside"]
    same_prefix(direct, runs["alternate"], "destination")
    same_prefix(direct, runs["hurry"], "aside")
    same_prefix(runs["confirm"], runs["correct"], "confirm")
    same_prefix(runs["resume"], runs["takeover"], "resume")
    same_prefix(runs["resume"], runs["interrupt"], "resume")
    for case, r in runs.items():
        for now, _ in r.actions:
            for key, turn in r.turns.items():
                if key not in ("aside", "hurry", "background"):
                    assert not turn["t0"] < now / RATE <= turn["t1"]
        first = r.actions[0][0]
        assert first >= round(r.script.goals[0]["t"] * RATE) + round(.42 * RATE)
        if case in ("aside", "alternate", "hurry", "bystander"):
            tail = list(r.turns.values())[-1]
            assert tail["t0"] <= (first - r.n) / RATE and (first + r.n) / RATE <= tail["t1"]
    assert runs["hurry"].actions == runs["bystander"].actions == runs["plain"].actions == direct.actions
    assert runs["alternate"].actions[0][1] != direct.actions[0][1]
    assert runs["confirm"].actions[0][1] == runs["distractor"].actions[0][1] == direct.actions[0][1]
    assert runs["correct"].actions[0][1] == runs["alternate"].actions[0][1]
    assert runs["distractor"].actions[0][0] / RATE > runs["distractor"].turns["confirm"]["t1"]
    resume, manual, interrupt = (runs[k] for k in ("resume", "takeover", "interrupt"))
    assert manual.actions == resume.actions[:1] == interrupt.actions[:1]
    assert manual.script.takeover[0]["target"] == resume.actions[1][1]
    assert [cmd for _, cmd in interrupt.actions[1:]] == [cmd for _, cmd in runs["alternate"].actions]
    assert interrupt.actions[1][0] / RATE > interrupt.turns["change"]["t1"]


def test_first_click_tracks_completed_audio_not_step_or_tail_length(boundary):
    s = scene(22, "aside", boundary)
    ticks = []
    for lead in (RATE + 7, RATE * 2 + 583, RATE * 3 + 91):
        short = run(s, request=lead, destination=RATE + 111)
        long = run(s, request=lead, destination=RATE + 111, aside=5 * RATE)
        assert short.actions == long.actions
        cutoff = round(short.turns["aside"]["t1"] * RATE)
        assert short.pcm[:2 * cutoff] == long.pcm[:2 * cutoff]
        assert short.history[:cutoff // short.n] == long.history[:cutoff // long.n]
        ready = short.script.start + lead + RATE + 111 + int(.42 * RATE)
        first = short.actions[0][0]
        assert first - short.n < ready <= first
        ticks.append(first // short.n)
    assert len(set(ticks)) == 3


def test_explicit_selection_isolation_and_visibility(boundary):
    assert scenario(84, boundary).task.id.startswith("gen_84_")
    with pytest.raises(ValueError, match="training only"):
        cue_scene(0, boundary, split="dev")
    with pytest.raises(Excluded, match="other split"):
        cue_scene(0, boundary)
    s = scene(22, "aside", boundary)
    b = Boundary([])
    b.add([signature(" ".join(s.lines[k].text for k in ("request", "destination")))])
    with pytest.raises(Excluded, match="reserved sentence"):
        cue_scene(s.seed, b)
    snap = Settings().snapshot()
    snap.state["os"]["covered"] = list(snap.rects)
    assert not s.task.next_actions(snap)
    snap.state["os"]["covered"] = []
    snap.rects.clear()
    assert not s.task.next_actions(snap)


@pytest.mark.asyncio
async def test_cache_capture_batch_audit_and_private_markers(boundary, tmp_path):
    args = SimpleNamespace(out=tmp_path, split="train", clips=tmp_path / "clips", cues=True, seconds=.2)
    count = 0
    for case in ("aside", "bystander", "takeover", "interrupt"):
        s = scene(22, case, boundary)
        for key, track in markers(s).items():
            line = s.lines[key]
            path = clip_path(args.clips, line)
            path.parent.mkdir(parents=True, exist_ok=True)
            write_wav(path, track)
            check = dict(key=line.key, checker="fixture", passed=True, error=0, sha256=hashlib.sha256(path.read_bytes()).hexdigest())
            if case == "aside" and key == "destination":
                path.with_suffix(".json").write_text(dump({**check, "error": .2}))
                with pytest.raises(Excluded, match="unclear instruction"):
                    clips_for(s, args.clips)
            path.with_suffix(".json").write_text(dump(check))
        count += await record(Settings(), s, clips_for(s, args.clips), boundary, args.seconds, tmp_path)
    assert verify(args, boundary) == count
    split = tmp_path / "train"
    result = coverage(split)
    sustained = {(r["tactic"], r["marker"]): r for r in result["sustained"]}
    assert sustained["listen_aside", "user.aside"]["first_command"] == 1
    assert sustained["listen_bystander", "bystander"]["first_command"] == 1
    assert not any(r.get("command") for r in result["sustained"] if r["marker"] in ("user.change", "user.takeover"))
    assert sum(r.get("manual_click_in_wait", 0) for r in result["groups"]) == 1
    root = split / s.metadata(.2)["id"]
    for view, _ in replay(root):
        assert set(vars(view)) == {"pcm16", "frame", "results"}
        assert all(text.startswith("Command results: cmd_") for text in view.results)
    path = root / "steps.jsonl"
    steps = list(rows(path))
    action = next(step for step in steps if step["target"] != WAIT)
    steps[0]["target"], action["target"] = action["target"], WAIT
    path.write_text("".join(map(dump, steps)))
    with pytest.raises(ValueError, match="policy mismatch"):
        verify(args, boundary)
