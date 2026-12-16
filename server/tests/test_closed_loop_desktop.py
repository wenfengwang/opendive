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
    desktop = Desktop(199)
    desktop.start()
    tone = (0.2 * np.sin(2 * np.pi * 220 * np.arange(32000) / 16000)).astype(np.float32)
    ctx = Context(desktop, {task.utterance: tone for task in TASKS.values()})
    await ctx.start()
    yield ctx
    await ctx.stop()
    desktop.stop()


@pytest.mark.parametrize("task_id", ["form_send_en", "form_name_zh"])
async def test_scripted_policy_completes_a_task_on_the_real_desktop(context, task_id):
    cfg = Config(backend="scripted", scripted={"latency": 0.2, "jitter": 0.0})
    row = await run_episode(context, TASKS[task_id], cfg, 0, Path(tempfile.mkdtemp()))
    assert row["success"] and row["n_dropped"] == 0
    assert row["grade"]["counts"]["wrong"] == 0 and row["grade"]["counts"]["correct"] >= 1
    assert all(c["capture_error_ms"] < 60 for c in row["commands"])
