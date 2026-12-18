import gzip
import json
from pathlib import Path

from PIL import Image

from closed_loop import world
from closed_loop.tasks import Click, Key, Obs, Type
from route_c import dataset, gen, leak, offline
from route_c.collect import Recorder, gen_ids
from sd_server.cascade.calls import Token
from sd_server.cascade.executor import Executor, Turn
from sd_server.cascade.fake import FakeOpenAI


def obs(values=None, **state):
    base = {"ready": True, "values": values or {}, "pressed": [], "removed": [], "opened": [], "kanban": {}, "sort": {}, "early": 0, "where": {}, "menu": None, "modal": None}
    base.update(state)
    rects = base.pop("rects", {})
    return Obs(base, rects)


def find(spec, kind):
    for block in spec["blocks"]:
        for item in block["items"]:
            if item.get("type") == kind:
                yield item


def test_generation_is_a_function_of_the_seed():
    a, b = gen.generate(123), gen.generate(123)
    assert a.spec == b.spec and a.sentence == b.sentence and a.stages == b.stages and a.key == b.key
    assert gen.generate(124).key != a.key


def test_every_family_generates_and_registers_its_page():
    for family in gen.FAMILIES:
        for seed in range(5):
            g = gen.generate(seed, family)
            t = gen.task(g)
            assert world.SPECS[g.key] is g.spec and t.app.page == "gen/app.html" and f"s={g.key}" in t.app.query
            assert g.sentence and g.lang in ("en", "zh")
            assert g.idle or g.stages


def test_toggle_task_b_of_t_and_side_effects():
    g = next(g for g in (gen.generate(s, "toggle") for s in range(50)) if len(g.init) >= 2)
    goal = g.stages[0][0]
    others = {k: v for k, v in g.init.items() if k != goal.id}
    rects = {goal.id: (10, 10, 50, 40)}
    start = obs(dict(g.init), rects=rects)
    assert gen.next_actions(g, start) == [Click((goal.id,))] and not gen.done(g, start)
    finished = obs({**g.init, goal.id: goal.want}, rects=rects)
    assert gen.done(g, finished) and gen.next_actions(g, finished) == []
    other = next(iter(others))
    if isinstance(g.init[other], bool):
        assert not gen.done(g, obs({**g.init, goal.id: goal.want, other: not g.init[other]}, rects=rects))
    assert not gen.done(g, obs({**g.init, goal.id: goal.want}, rects=rects, pressed=["b99"]))


def test_form_task_clicks_types_then_submits():
    g = gen.generate(next(s for s in range(200) if gen.generate(s, "form1").stages), "form1")
    field, submit = g.stages[0][0], g.stages[1][0]
    rects = {field.id: (0, 0, 100, 30), submit.id: (0, 50, 100, 80)}
    assert gen.next_actions(g, obs(dict(g.init), rects=rects)) == [Click((field.id,))]
    assert gen.next_actions(g, obs(dict(g.init), rects=rects, focus=field.id)) == [Type(field.want)]
    filled = {**g.init, field.id: field.want}
    assert gen.next_actions(g, obs(filled, rects=rects)) == [Click((submit.id,))]
    assert gen.done(g, obs(filled, rects=rects, pressed=[submit.id]))


def test_offscreen_target_asks_for_a_scroll_and_an_intro_dialog_comes_first():
    g = next(g for g in (gen.generate(s, "scroll") for s in range(40)) if not g.spec.get("start_bottom"))
    target = g.stages[0][0].id
    assert gen.next_actions(g, obs(dict(g.init), where={target: 1})) == [gen.Scroll(1)]
    i = next(g for g in (gen.generate(s, "intro") for s in range(40)) if g.spec["intro"].get("escape"))
    actions = gen.next_actions(i, obs(dict(i.init), modal=i.spec["intro"]["id"]))
    assert isinstance(actions[0], Click) and actions[-1] == Key(("escape",))


def test_leak_check_rejects_evaluation_sentences_and_entities():
    assert not leak.verdict("Sort the table by salary.")[0]
    assert not leak.verdict("Please turn on dark mode.")[0]
    assert not leak.verdict("Open the Reports folder.")[0]
    assert leak.verdict("Turn on Paperless statements.")[0]
    passed = [t for s in range(300) for t in (gen.generate(s).sentence,) if leak.verdict(t)[0]]
    assert len(passed) >= 285 and all(leak.closest(t)[1] < leak.LIMIT for t in passed)


def test_collector_registers_only_the_asked_split_that_passes_the_leak_check():
    from closed_loop.tasks import TASKS

    ids = gen_ids("0:40", "train")
    assert ids and all(gen.split(int(i.split("_")[1])) == "train" for i in ids) and all(i in TASKS for i in ids)
    assert gen_ids("0:40", "dev") == ["gen_0_" + gen.generate(0).family + "_" + gen.generate(0).lang, "gen_20_" + gen.generate(20).family + "_" + gen.generate(20).lang]


def test_recorder_keeps_the_request_as_sent_and_the_lines_passed_on(tmp_path):
    fake = FakeOpenAI(lambda body: ["Sure.\n", "click 500,300\n", 'type "hi"'])
    try:
        ex = Executor(fake.url, "m")

        class Backend:
            executor, judge, addressee = ex, None, None

        Recorder(tmp_path, "t_0").attach(Backend)
        frame = Image.new("RGB", (1280, 720), "white")
        lines = list(ex.stream("SYSTEM", "click it", frame, [], [Turn("before", [], "none", True)], Token()))
    finally:
        fake.close()
    assert lines == ["click 500,300\n", 'type "hi"\n']
    record = json.loads((tmp_path / "calls" / "t_0.jsonl").read_text())
    assert record["kind"] == "exec" and record["completed"] and not record["cancelled"]
    assert [line for line, _ in record["lines"]] == lines
    sent = fake.requests[0]["messages"]
    kept = record["body"]["messages"]
    assert kept[:3] == sent[:3] and kept[-1]["content"][1] == sent[-1]["content"][1]
    image = kept[-1]["content"][0]["image_url"]["url"]
    assert image == "file:t_0_1.jpg" and (tmp_path / "img" / "t_0_1.jpg").read_bytes()[:2] == b"\xff\xd8"


def write_run(tmp_path: Path, success: bool = True, family: str = "toggle", acting: bool = True, cancelled: bool = False) -> Path:
    task = f"gen_7_{family}_en"
    run = tmp_path / "run"
    (run / "calls").mkdir(parents=True)
    (run / "img").mkdir()
    (run / "history").mkdir()
    Image.new("RGB", (8, 8)).save(run / "img" / f"{task}_0_1.jpg")
    commands = [{"command": {"type": "computer.click", "at": [640, 216]}, "received": 10.2, "grade": "correct"}] if acting else []
    row = {"task": task, "rep": 0, "spec": family, "lang": "en", "success": success, "commands": commands}
    (run / "episodes_0.jsonl").write_text(json.dumps(row) + "\n")
    body = {"model": "m", "max_tokens": 192, "messages": [{"role": "system", "content": "S"}, {"role": "user", "content": [
        {"type": "image_url", "image_url": {"url": f"file:{task}_0_1.jpg"}}, {"type": "text", "text": "The user said: hi"}]}]}
    call = {"kind": "exec", "started": 10.0, "lines": [["click 500,300\n", 10.1]], "completed": not cancelled, "cancelled": cancelled, "body": body}
    judge = {"kind": "judge", "prompt": "J", "said": "hi", "answer": "complete", "cancelled": False}
    (run / "calls" / f"{task}_0.jsonl").write_text(json.dumps(call) + "\n" + json.dumps(judge) + "\n")
    with gzip.open(run / "history" / f"{task}_0.json.gz", "wt") as f:
        json.dump([[9.0, 0, {}, {"t1": [600, 200, 700, 240], "page": [0, 0, 1280, 720]}]], f)
    return run


def test_dataset_keeps_finished_calls_of_successful_episodes(tmp_path):
    samples, stats = dataset.build([write_run(tmp_path)], judge=True)
    exec_ = [s for s in samples if s["kind"] == "exec"]
    assert len(exec_) == 1 and exec_[0]["target"] == "click 500,300" and exec_[0]["target_rect"] == [600, 200, 700, 240]
    assert exec_[0]["messages"][1]["content"][0]["type"] == "image" and Path(exec_[0]["messages"][1]["content"][0]["image"]).exists()
    assert [s["target"] for s in samples if s["kind"] == "judge"] == ["complete"]


def test_dataset_rejects_failures_cancelled_calls_and_busy_chatter(tmp_path):
    assert dataset.build([write_run(tmp_path / "a", success=False)])[0] == []
    assert dataset.build([write_run(tmp_path / "b", cancelled=True)])[0] == []
    assert dataset.build([write_run(tmp_path / "c", family="chatter")])[0] == []
    assert len(dataset.build([write_run(tmp_path / "d", family="chatter", acting=False)])[0]) == 1


def test_offline_agreement_rules():
    rect = [600, 200, 700, 240]
    assert offline.agree("click 510,310", "click 500,300", rect)
    assert not offline.agree("click 100,300", "click 500,300", rect)
    assert offline.agree("click 505,305", "click 500,300", None) and not offline.agree("click 600,600", "click 500,300", None)
    assert offline.agree('type "Hello, World"', 'type "hello world"', None) and not offline.agree('type "x"', 'type "y"', None)
    assert offline.agree("scroll 300", "scroll 600", None) and not offline.agree("scroll -300", "scroll 300", None)
    assert offline.agree("none", "none", None) and not offline.agree(None, "none", None) and not offline.agree("press enter", "click 1,1", None)
    assert offline.wilson(0, 0) == (0.0, 0.0) and offline.wilson(5, 10)[0] < 0.5 < offline.wilson(5, 10)[1]


def test_held_out_families_never_reach_the_training_split(tmp_path):
    assert set(gen.HOLDOUT) <= set(gen.FAMILIES)
    run = write_run(tmp_path, family="kanban")
    samples, _ = dataset.build([run], judge=True, hold=frozenset({"kanban"}))
    assert samples and all(s["split"] == "holdout" for s in samples)
    samples, _ = dataset.build([run], judge=True)
    assert all(s["split"] == "train" for s in samples)
    assert dataset.split_of("s2_task_en", "kanban", frozenset({"kanban"})) == "other"
