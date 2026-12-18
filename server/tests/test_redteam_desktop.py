import importlib.util
import json
import random
import shutil
from pathlib import Path

import pytest

from closed_loop.desktop import CHROME, Desktop
from closed_loop.session import Context
from closed_loop.tasks import TASKS

pytestmark = [
    pytest.mark.desktop,
    pytest.mark.skipif(not (shutil.which("Xvfb") and shutil.which("xdotool") and shutil.which("openbox") and CHROME), reason="needs Xvfb, openbox, xdotool and a Chromium"),
    pytest.mark.skipif(importlib.util.find_spec("piper_tts") is None, reason="needs piper-tts for the voices package"),
]


@pytest.fixture
async def context():
    desktop = Desktop(198)
    desktop.start()
    ctx = Context(desktop, {})
    await ctx.start()
    yield ctx
    await ctx.stop()
    desktop.stop()


@pytest.mark.parametrize("tactic,lang,backend", [("interrupt", "en", "scripted"), ("pause_mid", "zh", "cascade-fake")])
async def test_a_scripted_red_episode_is_recorded_and_graded(context, tmp_path: Path, tactic, lang, backend):
    from voices import VoiceBank

    from redteam.blue import BlueConfig
    from redteam.brain import ScriptedBrain
    from redteam.card import make_card
    from redteam.episode import Episode, EpisodeConfig
    from redteam.goals import Menu

    bank = VoiceBank.load()
    rng = random.Random(4)
    card = make_card(rng, "e0000", lang=lang, bank=bank, red_model="scripted", blue={"backend": backend}, tactic=tactic, n_tasks=1)
    card.acoustics = "clean"
    menus = [Menu.of(TASKS[s.task_id]) for s in card.segments]
    out = tmp_path / card.id
    result = await Episode(context, card, ScriptedBrain(card, menus, rng), menus, BlueConfig(backend), out, EpisodeConfig(max_seconds=40), bank).run()
    events = [json.loads(line) for line in (out / "events.jsonl").read_text().splitlines()]
    kinds = {e["kind"] for e in events}
    assert {"red_plan", "red_say_start", "red_say_end", "goal_change", "blue_command", "blue_result", "app_state", "frame", "episode_end"} <= kinds
    assert (out / "audio" / "input.wav").exists() and list((out / "frames").glob("*.jpg"))
    assert json.loads((out / "grade.json").read_text())["tactics"][0]["tactic"] == tactic
    assert result["n_commands"] >= 1 and result["episode_end"] == "done"
    if backend == "cascade-fake":
        assert "blue_heard" in kinds
