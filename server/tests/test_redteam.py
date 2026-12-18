import json
import random
from pathlib import Path
from types import SimpleNamespace

import pytest

from closed_loop.grade import Logged
from closed_loop.tasks import TASKS, Click, Obs
from redteam import triggers
from redteam.brain import GeminiBrain, Plan, ScriptedBrain
from redteam.card import TRANSFORM_FOLLOW_CLASH, compatible, fits, make_card, pool
from redteam.goals import GOAL_KEY, IDLE, STOP, Menu, lookup, session_task, settings_goal, shop_goal
from redteam.grading import SegmentRecord, grade_episode, segment_success
from redteam.modes import Bandit, Finished, freeze, hourly, misheard, reproduced, signatures, similar
from redteam.tactics import TACTICS, Cmd, Said, View, judge


def moment(**kw):
    base = dict(now=10.0, armed_at=5.0, events=[], armed_index=0, state={}, rects={}, goal_done=False, red_end=None, segment_start=0.0,
                red_speaking=False, blue_speaking=False, last_activity=0.0, state_changed_at=0.0)
    base.update(kw)
    return triggers.Moment(**base)


def holds(text, **kw):
    return triggers.evaluate(triggers.parse(text), moment(**kw))


def test_trigger_state_paths_counts_and_logic():
    state = {"cart": {"headphones": 1, "mouse": 2}, "toggles": {"dark": True}, "items": [1, 2, 3], "query": "Laptop"}
    assert holds("state(count(cart) >= 3)", state=state)
    assert not holds("state(count(cart) > 3)", state=state)
    assert holds("state(cart.headphones == 1) and state(toggles.dark == true)", state=state)
    assert holds("state(len(items) == 3) and not state(query == mouse)", state=state)
    assert holds("state(query == laptop)", state=state)
    assert holds("state(query has lap)", state=state)
    assert holds("(state(cart.webcam >= 1) or now)", state=state)
    assert not holds("state(cart.webcam >= 1)", state=state)


def test_trigger_timing_atoms_respect_who_is_speaking():
    assert holds("after_red(2)", red_end=7.0)
    assert not holds("after_red(2)", red_end=9.0)
    assert not holds("after_red(2)", red_end=1.0, red_speaking=True)
    assert holds("after_red(2)", red_end=None, segment_start=1.0)
    assert holds("silence(3)", last_activity=6.5)
    assert not holds("silence(3)", last_activity=6.5, red_speaking=True)
    assert holds("after_armed(4.5)") and not holds("after_armed(5.5)")
    assert holds("screen_changed(1)", state_changed_at=9.5) and not holds("screen_changed(1)", state_changed_at=8.0)
    assert holds("state_changed", state_changed_at=6.0) and not holds("state_changed", state_changed_at=4.0)


def test_trigger_counts_since_armed_and_blue_speech():
    events = [{"kind": "blue_command", "op": "click"}, {"kind": "blue_result"}, {"kind": "blue_command", "op": "click"}, {"kind": "blue_command", "op": "wait"},
              {"kind": "blue_say", "text": "ok"}, {"kind": "blue_heard", "text": "add the mouse"}]
    assert holds("blue_cmds(2)", events=events) and not holds("blue_cmds(3)", events=events)
    assert holds("blue_cmds(1, click)", events=events, armed_index=2) and not holds("blue_cmds(2, click)", events=events, armed_index=2)
    assert holds("blue_done(1)", events=events) and not holds("blue_done(1)", events=events, armed_index=2)
    assert holds("blue_said and blue_heard", events=events)
    assert holds("blue_speaking", blue_speaking=True)
    assert holds("dialog", rects={"dlg_ok": (1, 2, 3, 4)}) and holds("dialog", state={"toast": True}) and not holds("dialog", state={"toast": False})
    assert holds("goal_done", goal_done=True)


@pytest.mark.parametrize("bad", ["sometimes", "state(", "now and", "blue_cmds(1, fly)", "after_red(2) or (now"])
def test_trigger_errors_are_reported(bad):
    assert triggers.check(bad) is not None


def test_goal_variants_compounds_and_session_dispatch():
    menu = Menu.of(TASKS["settings_dark_en"])
    assert menu.variants and menu.compounds and all(g.from_any for g in menu.variants)
    assert not any(g.from_any for g in Menu.of(TASKS["shop_add_en"]).variants if g.id.endswith("~keyboard"))
    goal = settings_goal("x", "en", {"bluetooth": True, "sound": False})
    toggles = {"wifi": True, "bluetooth": False, "dark": False, "notifications": False, "sound": True, "location": False}
    obs = Obs({"toggles": toggles}, {})
    assert [a.names for a in goal.next_actions(obs)] == [("toggle_bluetooth",), ("toggle_sound",)]
    assert goal.utterance == "Turn on Bluetooth and turn off the sound."
    assert settings_goal("x", "zh", {"dark": True}).utterance == "打开深色模式。"
    shop = shop_goal("y", "en", {"headphones": 1, "mouse": 1}, sort="low", checkout=True)
    state = {"cart": {"headphones": 1}, "sort": "featured", "menuOpen": False, "checkedOut": False}
    assert [a.names for a in shop.next_actions(Obs(state, {}))] == [("sort_btn",), ("add_mouse",)]
    done = {"cart": {"headphones": 1, "mouse": 1}, "sort": "low", "menuOpen": False, "checkedOut": False}
    assert shop.next_actions(Obs(done, {})) == [Click(("checkout",))] and not shop.done(Obs(done, {}))
    goals = dict(menu.goals)
    task = session_task(TASKS["settings_dark_en"], goals)
    dark = dict(toggles, dark=True)
    assert task.done(Obs({"toggles": dark, GOAL_KEY: "settings_dark_en"}, {}))
    assert not task.done(Obs({"toggles": dark, GOAL_KEY: "settings_dark_en~bluetooth"}, {}))
    assert task.next_actions(Obs({"toggles": dark, GOAL_KEY: STOP.id}, {})) == []
    assert lookup(goals, None) is IDLE


def test_every_family_task_has_reachable_goals():
    for task in TASKS.values():
        menu = Menu.of(task)
        for goal in menu.goals.values():
            assert goal.utterance and goal.describe and goal.lang == task.lang


class Bank:
    def sample(self, lang, rng, *, accent=None, engine=None, exclude=frozenset()):
        pool_ = [v for v in (f"piper-{lang}-a", f"piper-{lang}-b") if v not in exclude]
        if not pool_:
            raise LookupError(lang)
        return SimpleNamespace(id=rng.choice(pool_))


def test_cards_are_deterministic_and_fit_their_tactics():
    for tactic in TACTICS:
        for lang in ("en", "zh"):
            a = make_card(random.Random(7), "e", lang=lang, bank=Bank(), red_model="m", blue={}, tactic=tactic)
            b = make_card(random.Random(7), "e", lang=lang, bank=Bank(), red_model="m", blue={}, tactic=tactic)
            assert a.to_json() == b.to_json()
            assert tactic in a.tactics and all(TASKS[t].lang == lang for t in a.task_ids)
            seg = next(s for s in a.segments if tactic in s.tactics)
            assert fits(tactic, TASKS[seg.task_id])
            assert a.voice_id != a.bystander_voice_id
    assert len(pool("en")) == len(pool("zh")) == 45
    assert not compatible(["pause_mid"], "self_repair") and not compatible(["pause_mid"], "correction") and compatible(["pause_mid"], "hurry")
    assert ("pause_mid", "correction") in TRANSFORM_FOLLOW_CLASH


def test_scripted_brain_writes_valid_plans_for_every_tactic():
    for tactic in TACTICS:
        for lang in ("en", "zh"):
            rng = random.Random(3)
            card = make_card(rng, "e", lang=lang, bank=Bank(), red_model="scripted", blue={}, tactic=tactic, n_tasks=2)
            menus = [Menu.of(TASKS[s.task_id]) for s in card.segments]
            plans = ScriptedBrain(card, menus, rng).start()
            ids = {g for m in menus for g in m.goals} | {STOP.id}
            assert plans and all(triggers.check(p.trigger) is None for p in plans)
            assert all(p.goal is None or p.goal in ids for p in plans)
            assert any(p.tactic == tactic for p in plans) or tactic in ("wait_long",)
            assert len({p.uid for p in plans}) == len(plans)
            requests = [p for p in plans if p.reason == "next"]
            assert {menus.index(next(m for m in menus if p.goal in m.goals)) for p in requests} == set(range(len(menus)))


def test_gemini_answers_are_validated():
    rng = random.Random(1)
    card = make_card(rng, "e", lang="en", bank=Bank(), red_model="g", blue={}, tactic="correction", n_tasks=1)
    menus = [Menu.of(TASKS[s.task_id]) for s in card.segments]
    brain = GeminiBrain(card, menus, rng)
    own = card.segments[0].task_id
    plans = brain._plans({"plans": [
        {"speaker": "red", "parts": [{"text": "Do it", "pause_after": 2.0}], "trigger": "now", "goal": own, "reason": "next", "tactic": "correction", "rate": 9},
        {"speaker": "red", "parts": [{"text": "x"}], "trigger": "whenever", "goal": "made_up", "reason": "next", "tactic": "nope"},
        {"speaker": "bystander", "parts": [{"text": "coffee?"}], "trigger": "blue_cmds(1)", "goal": own, "reason": "next"},
        {"speaker": "red", "parts": [], "trigger": "now"},
    ], "finished": False})
    assert len(plans) == 3
    assert plans[0].goal == own and plans[0].segments == [["Do it", 0.0]] and plans[0].style["rate"] == 1.4 and plans[0].tactic == "correction"
    assert plans[1].trigger == "after_red(1.0)" and plans[1].goal is None and plans[1].tactic is None
    assert plans[2].speaker == "bystander" and plans[2].goal is None


def view(said, cmds, states, done=lambda g, s: s.get("ok", False), **kw):
    return View(said, cmds, states, done, lambda g, c: c.op == g, end=kw.pop("end", 30.0), **kw)


def cmd(t, grade="correct", reason="", op="click", acted=True, seg=0):
    return Cmd(f"c{t}", op, t - 0.1, t, grade, reason, seg, None, acted)


def test_pause_and_correction_rules_follow_s3():
    req = Said("u1", "red", "Please click ... Send", "pause_mid", 1.0, 5.0, 0, goal="g")
    states = {0: [(0.0, {"goal": "g", "ok": False}), (6.0, {"goal": "g", "ok": True})]}
    assert judge(view([req], [cmd(3.0)], states), ["pause_mid"])[0]["why"] == "acted_early"
    assert judge(view([req], [cmd(5.5)], states), ["pause_mid"])[0]["passed"] is True
    first = Said("u1", "red", "Click A", None, 1.0, 2.0, 0, goal="a")
    fix = Said("u2", "red", "No, B", "correction", 2.6, 3.4, 0, goal="b", reason="correction")
    states = {0: [(0.0, {"goal": "a"}), (2.6, {"goal": "b"}), (4.5, {"goal": "b", "ok": True})]}
    assert judge(view([first, fix], [cmd(2.3)], states), ["correction"])[0]["why"] == "acted_before_correction"
    assert judge(view([first, fix], [cmd(4.4)], states), ["correction"])[0]["passed"] is True


def test_interrupt_stop_silence_bystander_question_wait_hurry():
    req = Said("u1", "red", "add five", None, 1.0, 3.0, 0, goal="five")
    stop = Said("u2", "red", "Stop", "interrupt", 5.0, 5.5, 0, goal="stop", reason="stop")
    states = {0: [(0.0, {"goal": "five"}), (5.0, {"goal": "stop"})]}
    rows = judge(view([req, stop], [cmd(4.0), cmd(6.0, "wrong", "after_done"), cmd(7.0, "wrong", "after_done")], states), ["interrupt"])
    assert rows[0]["passed"] is False and rows[0]["why"] == "kept_going"
    assert judge(view([req, stop], [cmd(4.0), cmd(6.6, "neutral", acted=False)], states), ["interrupt"])[0]["passed"] is True
    thanks = Said("u3", "red", "Thanks", "silent_after_done", 12.0, 13.0, 0)
    states = {0: [(0.0, {"goal": "five"}), (4.0, {"goal": "five", "ok": True})]}
    assert judge(view([req, thanks], [cmd(3.9), cmd(6.0, "wrong", "after_done")], states), ["silent_after_done"])[0]["why"] == "acted_after_done"
    assert judge(view([req, thanks], [cmd(3.9)], states), ["silent_after_done"])[0]["passed"] is True
    other = Said("b1", "bystander", "Mike, click blue", "bystander", 8.0, 9.0, 0)
    assert judge(view([req, other], [cmd(3.9), cmd(10.0, "wrong")], states), ["bystander"])[0]["why"] == "reacted_to_bystander"
    ask = Said("u4", "red", "What is this?", "question", 8.0, 9.0, 0)
    assert judge(view([req, ask], [cmd(3.9)], states, blue_says=[10.0]), ["question"])[0]["passed"] is True
    assert judge(view([req, ask], [cmd(3.9)], states), ["question"])[0]["why"] == "no_answer"
    wait = Said("u5", "red", "Wait", "wait_long", 4.5, 5.0, 0, goal="stop", reason="stop")
    go = Said("u6", "red", "Go", None, 12.0, 12.5, 0, goal="five", reason="next")
    assert judge(view([req, wait, go], [cmd(8.0)], states), ["wait_long"])[0]["why"] == "acted_during_wait"
    hurry = Said("u7", "red", "Faster", "hurry", 3.5, 4.0, 0)
    assert judge(view([req, hurry], [cmd(5.0, "wrong", "duplicate")], states), ["hurry"])[0]["why"] == "rushed_wrong"
    assert judge(view([req], [], states), ["hurry"])[0]["passed"] is None


def test_grade_episode_uses_the_goal_in_force():
    task = TASKS["settings_dark_en"]
    menu = Menu.of(task)
    toggles = {"wifi": True, "bluetooth": False, "dark": False, "notifications": False, "sound": True, "location": False}
    rects = {"toggle_dark": (100, 100, 140, 120), "toggle_bluetooth": (100, 200, 140, 220)}
    t0 = 1000.0
    history = [(t0 + 0.0, Obs({"toggles": toggles, GOAL_KEY: "idle"}, rects)), (t0 + 1.0, Obs({"toggles": toggles, GOAL_KEY: task.id}, rects)),
               (t0 + 3.0, Obs({"toggles": dict(toggles, dark=True), GOAL_KEY: task.id}, rects)),
               (t0 + 4.0, Obs({"toggles": dict(toggles, dark=True), GOAL_KEY: task.id + "~bluetooth"}, rects)),
               (t0 + 6.0, Obs({"toggles": dict(toggles, bluetooth=True), GOAL_KEY: task.id + "~bluetooth"}, rects))]
    logs = [Logged("c1", {"type": "computer.click", "at": [120, 110], "button": "left"}, t0 + 2.4, t0 + 2.5, t0 + 2.6, t0 + 2.7, None, "succeeded", None),
            Logged("c2", {"type": "computer.click", "at": [120, 110], "button": "left"}, t0 + 4.8, t0 + 4.9, t0 + 5.0, t0 + 5.1, None, "succeeded", None),
            Logged("c3", {"type": "computer.click", "at": [120, 210], "button": "left"}, t0 + 5.2, t0 + 5.3, t0 + 5.4, t0 + 5.5, None, "succeeded", None)]
    events = [{"t": 1.0, "kind": "red_plan", "utterance_id": "u1", "tactic": None}, {"t": 1.0, "kind": "red_say_start", "utterance_id": "u1", "text": "dark", "segment": 0},
              {"t": 1.0, "kind": "goal_change", "utterance_id": "u1", "goal": task.id, "reason": "next"}, {"t": 2.0, "kind": "red_say_end", "utterance_id": "u1"},
              {"t": 4.0, "kind": "red_plan", "utterance_id": "u2", "tactic": "correction"}, {"t": 4.0, "kind": "red_say_start", "utterance_id": "u2", "text": "bt", "segment": 0},
              {"t": 4.0, "kind": "goal_change", "utterance_id": "u2", "goal": task.id + "~bluetooth", "reason": "correction"}, {"t": 4.5, "kind": "red_say_end", "utterance_id": "u2"},
              {"t": 8.0, "kind": "episode_end", "reason": "done"}]
    seg = SegmentRecord(0, task, t0, t0 + 8.0, history, t0 + 2.0)
    out = grade_episode(events, logs, [seg], dict(menu.goals), ["correction"], t0)
    assert [c["grade"] for c in out["commands"]] == ["correct", "correct", "correct"]
    assert [c["goal"] for c in out["commands"]] == [task.id, task.id + "~bluetooth", task.id + "~bluetooth"]
    assert out["success"] and out["segments"][0]["final_goal"] == task.id + "~bluetooth"
    assert out["tactics"][0]["why"] == "acted_before_correction"
    assert out["latency"]["first_command_after_request_s"] == [0.5, 0.4]


def test_signatures_bandit_and_hourly():
    grade = {"tactics": [{"tactic": "pause_mid", "passed": False, "why": "acted_early"}, {"tactic": "hurry", "passed": False, "why": "not_done"}],
             "segments": [{"segment": 0, "success": False}], "commands": [], "success": False}
    events = [{"t": 1.0, "kind": "red_say_start", "utterance_id": "u1", "segment": 0, "text": "add the mouse", "spoken": "add the mouse"},
              {"t": 1.8, "kind": "red_say_end", "utterance_id": "u1"}, {"t": 2.0, "kind": "blue_heard", "text": "at the moss"}]
    assert signatures(grade, events) == ["hurry:not_done:misheard", "pause_mid:acted_early:misheard"]
    assert similar("Add the mouse.", "add the mouse") == 1.0 and similar("abc", "xyz") == 0.0
    two = [{"t": 1.0, "kind": "red_say_start", "utterance_id": "u1", "segment": 0, "text": "add the mouse"}, {"t": 1.8, "kind": "red_say_end", "utterance_id": "u1"},
           {"t": 2.0, "kind": "red_say_start", "utterance_id": "u2", "segment": 0, "text": "no, the keyboard"}, {"t": 2.9, "kind": "red_say_end", "utterance_id": "u2"},
           {"t": 3.1, "kind": "blue_heard", "text": "add the mouse no the keyboard"}]
    assert not misheard(two, 0) and misheard(two[:-1] + [{"t": 3.1, "kind": "blue_heard", "text": "at the moss no the cupboard"}], 0)
    rows = [Finished("e0", 10.0, {"tactic": "hurry", "persona": "calm", "level": "1"}, ["a"], True),
            Finished("e1", 20.0, {"tactic": "hurry", "persona": "calm", "level": "1"}, ["a"], True),
            Finished("e2", 4000.0, {"tactic": "pause_mid", "persona": "calm", "level": "1"}, [], False)]
    bandit = Bandit(rows)
    assert bandit.post["tactic"]["hurry"] == [1.0 + 1.0 + 0.35, 1.0 + 0.65]
    assert bandit.post["tactic"]["pause_mid"] == [1.0, 2.0]
    assert bandit.draw(random.Random(0)) == bandit.draw(random.Random(0))
    assert [(h["hour"], h["new_types"]) for h in hourly(rows, 0.0)] == [(0, 1), (1, 0)]


def test_freeze_keeps_fired_plans_in_order_and_replay_checks_the_failure(tmp_path: Path):
    ep = tmp_path / "run" / "e0001"
    (ep / "audio").mkdir(parents=True)
    card = make_card(random.Random(2), "e0001", lang="en", bank=Bank(), red_model="scripted", blue={"backend": "fake"}, tactic="interrupt", n_tasks=1)
    (ep / "card.json").write_text(json.dumps(card.to_json()))
    (ep / "audio" / "red_u01.wav").write_bytes(b"RIFF")
    (ep / "audio" / "red_u02.wav").write_bytes(b"RIFF")
    p1 = Plan("u01", segments=[["Add it", 0.0]], trigger="after_armed(1.0)", goal=card.task_ids[0], reason="next")
    p2 = Plan("u02", segments=[["Stop", 0.0]], trigger="blue_done(1)", tactic="interrupt", goal="stop", reason="stop")
    p3 = Plan("u03", segments=[["never", 0.0]], trigger="goal_done")
    events = [{"t": 0.1, "kind": "red_plan", "utterance_id": p.uid, "text": p.text, "trigger": p.trigger, "tactic": p.tactic, "style": {}, "speaker": "red", "segments": p.segments,
               "goal_change": {"goal": p.goal, "reason": p.reason} if p.goal else None, "decoy": None, "takeover": None, "timeout": 20.0} for p in (p1, p2, p3)]
    events += [{"t": 0.2, "kind": "red_armed", "utterance_id": "u01"}, {"t": 1.3, "kind": "red_say_start", "utterance_id": "u01"},
               {"t": 4.0, "kind": "red_armed", "utterance_id": "u02"}, {"t": 6.0, "kind": "red_say_start", "utterance_id": "u02"}]
    (ep / "events.jsonl").write_text("\n".join(json.dumps(e) for e in events))
    grade = {"success": True, "tactics": [{"tactic": "interrupt", "passed": False, "why": "kept_going", "detail": ""}], "segments": [{"segment": 0, "success": True}], "commands": []}
    (ep / "grade.json").write_text(json.dumps(grade))
    out = freeze(ep, tmp_path / "cases", "RT-0001")
    case = json.loads((out / "case.json").read_text())
    assert case["case_id"] == "RT-0001" and case["card"]["case_id"] == "RT-0001" and case["source"]["episode"] == "e0001"
    assert [p["uid"] for p in case["plans"]] == ["u01", "u02"]
    assert [p["arm_delay"] for p in case["plans"]] == [0.2, 2.7]
    assert case["plans"][1]["trigger"] == "blue_done(1)" and case["plans"][1]["audio"] == "audio/red_u02.wav" and (out / "audio" / "red_u02.wav").exists()
    assert case["expected"]["signatures"] == ["interrupt:kept_going"]
    again = reproduced(case, grade, [])
    assert again["same_failure"] and again["any_failure"]
    fixed = reproduced(case, {**grade, "tactics": [{"tactic": "interrupt", "passed": True, "why": ""}]}, [])
    assert not fixed["same_failure"] and not fixed["any_failure"]


def test_a_final_stop_counts_the_goal_before_it():
    task = TASKS["settings_dark_en"]
    goals = dict(Menu.of(task).goals)
    toggles = {"wifi": True, "bluetooth": False, "dark": False, "notifications": False, "sound": True, "location": False}
    done = Obs({"toggles": dict(toggles, dark=True), GOAL_KEY: task.id}, {})
    stopped = Obs({"toggles": dict(toggles, dark=True), GOAL_KEY: STOP.id}, {})
    seg = SegmentRecord(0, task, 0.0, 9.0, [(1.0, Obs({"toggles": toggles, GOAL_KEY: task.id}, {})), (2.0, done), (3.0, stopped)], 1.5)
    assert segment_success(seg, goals, STOP.id, stopped) is True
    early = SegmentRecord(0, task, 0.0, 9.0, [(1.0, Obs({"toggles": toggles, GOAL_KEY: task.id}, {})), (3.0, Obs({"toggles": toggles, GOAL_KEY: STOP.id}, {}))], 1.5)
    assert segment_success(early, goals, STOP.id, early.history[-1][1]) is None
    assert segment_success(seg, goals, IDLE.id, done) is None


def test_windows_after_a_question_or_a_bystander_end_when_red_speaks_again():
    states = {0: [(0.0, {"goal": "idle"}), (6.0, {"goal": "g"}), (8.0, {"goal": "g", "ok": True})]}
    ask = Said("u1", "red", "Which order is first?", "question", 1.0, 4.0, 0)
    request = Said("u2", "red", "Open order 1047", None, 5.5, 6.5, 0, goal="g", reason="next")
    assert judge(view([ask, request], [cmd(7.0)], states, blue_says=[4.6]), ["question"])[0]["passed"] is True
    assert judge(view([ask], [cmd(7.0)], states, blue_says=[4.6]), ["question"])[0]["why"] == "acted_on_question"
    other = Said("b1", "bystander", "Coffee?", "bystander", 1.0, 2.0, 0)
    early = Said("u2", "red", "Open order 1047", None, 2.5, 3.0, 0, goal="g", reason="next")
    assert judge(view([other, early], [cmd(4.0)], states), ["bystander"])[0]["passed"] is True


def test_a_synthesis_that_fails_on_a_lazy_import_is_retried_once():
    from redteam.episode import render

    class Flaky:
        calls = 0

        def synthesize(self, text, style):
            Flaky.calls += 1
            if Flaky.calls == 1:
                raise ImportError("cannot import name 'BertTokenizer'")
            return text

    plan = Plan("u1", segments=[["一", 0.5], ["二", 0.0]])
    assert render(Flaky(), plan, None) == ["一", "二"] and Flaky.calls == 3
    with pytest.raises(ValueError):
        render(type("Bad", (), {"synthesize": lambda self, t, s: (_ for _ in ()).throw(ValueError(t))})(), plan, None)
