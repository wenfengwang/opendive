import argparse
import shutil
import tempfile
from pathlib import Path

import numpy as np
import pytest

from bench import s1
from closed_loop.desktop import CHROME, Desktop
from closed_loop.session import Config, Context, run_episode
from closed_loop.tasks import TASKS

pytestmark = [
    pytest.mark.desktop,
    pytest.mark.skipif(not (shutil.which("Xvfb") and shutil.which("xdotool") and shutil.which("openbox") and CHROME), reason="needs Xvfb, openbox, xdotool and a Chromium"),
]


def run_s1(driver: str, tmp_path: Path, display: int, duration: float = 8.0) -> dict:
    import asyncio

    args = s1.parser().parse_args(["--driver", driver, "--out", str(tmp_path), "--duration", str(duration), "--display", str(display)])
    return asyncio.run(s1.run(args))[0]


def test_s1_direct_driver_hits_every_target_fast(tmp_path):
    row = run_s1("direct", tmp_path, 197)
    assert row["hits"] >= 30 and row["missed"] == 0 and row["misclicks"] == 0
    assert row["median_ms"] < 60


@pytest.mark.parametrize("driver", ["scripted", "fake"])
def test_s1_closed_loop_drivers_keep_clicking_after_one_request(tmp_path, driver):
    row = run_s1(driver, tmp_path, 196)
    assert row["hits"] >= 15 and row["missed"] == 0 and row["misclicks"] == 0
    assert 100 < row["median_ms"] < 600 and row["breakdown"]["n"] >= 10


@pytest.fixture
async def context():
    desktop = Desktop(195)
    desktop.start()
    tone = (0.2 * np.sin(2 * np.pi * 220 * np.arange(24000) / 16000)).astype(np.float32)
    clips = {text: tone for task in TASKS.values() for text in (task.utterance, task.cue) if text}
    ctx = Context(desktop, clips)
    await ctx.start()
    yield ctx
    await ctx.stop()
    desktop.stop()


@pytest.mark.parametrize("task_id", ["drag_card_en", "files_rename_zh", "wait_enable_en", "s3_interrupt_en"])
async def test_scripted_policy_completes_new_task_types(context, task_id):
    cfg = Config(backend="scripted", scripted={"latency": 0.2, "jitter": 0.0, "idle": "wait 100"})
    row = await run_episode(context, TASKS[task_id], cfg, 0, Path(tempfile.mkdtemp()))
    assert row["success"] and row["grade"]["counts"]["wrong"] == 0
    if TASKS[task_id].cue:
        assert row["cue"] is not None and row["final_state"]["cue"]
