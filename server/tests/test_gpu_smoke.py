import argparse
import os
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.gpu

MODEL = os.environ.get("SD_MINICPM_MODEL")
sys.path.insert(0, str(Path(__file__).parents[1] / "tools"))


@pytest.mark.skipif(not MODEL, reason="SD_MINICPM_MODEL is not set")
async def test_spoken_click_request_produces_a_fresh_admitted_click_on_the_button():
    import smoke

    args = argparse.Namespace(
        model=MODEL, utterance="Please click the blue Submit button.", seconds=14, lead=1.0, unit_seconds=1.0,
        layout="default", target="Submit", voice="en-us", width=1280, height=720, interrupt_after=None,
    )
    report = await smoke.run(args)
    clicks = [c for c in report["commands"] if c["command"]["type"] == "computer.click"]
    assert clicks, report["timings"]
    assert clicks[0]["gate"] == "admitted"
    assert clicks[0]["capture_ntp_ms"] is not None
    assert clicks[0]["frame_age_ms"] < 3000
    assert report["skipped_units"] == 0
