import shutil
import tempfile
from pathlib import Path

import numpy as np
import pytest

from closed_loop.desktop import CHROME, Desktop
from closed_loop.session import Config, Context, run_episode
from closed_loop.tasks import TASKS

pytestmark = [
    pytest.mark.desktop,
    pytest.mark.skipif(not (shutil.which("Xvfb") and shutil.which("xdotool") and shutil.which("openbox") and CHROME), reason="needs Xvfb, openbox, xdotool and a Chromium"),
]


@pytest.fixture
async def context():
    desktop = Desktop(194)
    desktop.start()
    tone = (0.2 * np.sin(2 * np.pi * 220 * np.arange(24000) / 16000)).astype(np.float32)
    ctx = Context(desktop, {text: tone for task in TASKS.values() for text in (task.utterance, task.cue) if text})
    await ctx.start()
    yield ctx
    await ctx.stop()
    desktop.stop()


async def test_an_episode_whose_first_command_comes_late_runs_to_the_end(context):
    cfg = Config(backend="scripted", scripted={"latency": 2.3, "jitter": 0.0, "idle": "wait 100"})
    row = await run_episode(context, TASKS["settings_two_en"], cfg, 0, Path(tempfile.mkdtemp()))
    assert row["success"] and row["grade"]["counts"]["correct"] == 2
