import argparse
import os
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.gpu

HOLO = os.environ.get("SD_HOLO_MODEL")
MINICPM = os.environ.get("SD_MINICPM_MODEL")
GROUNDER_URL = os.environ.get("SD_GROUNDER_URL")
sys.path.insert(0, str(Path(__file__).parents[1] / "tools"))


@pytest.mark.skipif(not HOLO, reason="SD_HOLO_MODEL is not set")
@pytest.mark.parametrize("layout,width,height,label,target", [
    ("default", 1280, 720, "Submit", "the blue Submit button"),
    ("default", 1280, 720, "Cancel", "the gray Cancel button"),
    ("small", 1280, 720, "OK", "the blue OK button"),
    ("small", 1920, 1080, "OK", "the blue OK button"),
])
def test_holo_lands_inside_the_target_in_pixels_of_the_frame_it_was_given(layout, width, height, label, target):
    import scene
    from sd_server.grounding.holo import HoloGrounder

    grounder = getattr(test_holo_lands_inside_the_target_in_pixels_of_the_frame_it_was_given, "grounder", None) or HoloGrounder(HOLO)
    test_holo_lands_inside_the_target_in_pixels_of_the_frame_it_was_given.grounder = grounder
    buttons = scene.LAYOUTS[layout](width, height)
    box = next(b.box for b in buttons if b.label == label)
    located = grounder.locate(scene.render_page(width, height, buttons), target)
    assert located is not None
    assert box[0] <= located.x <= box[2] and box[1] <= located.y <= box[3]


@pytest.mark.skipif(not (MINICPM and GROUNDER_URL), reason="SD_MINICPM_MODEL and SD_GROUNDER_URL are not set")
async def test_a_spoken_click_request_is_grounded_and_lands_on_the_button():
    import smoke
    from sd_server.grounding.remote import RemoteGrounder

    args = argparse.Namespace(
        model=MINICPM, utterance="Please click the blue Submit button.", seconds=14, lead=1.0, unit_seconds=1.0,
        layout="default", target="Submit", voice="en-us", width=1280, height=720, interrupt_after=None,
    )
    report = await smoke.run(args, grounder=RemoteGrounder(GROUNDER_URL))
    clicks = [c for c in report["commands"] if c["command"]["type"] == "computer.click"]
    assert clicks, report["timings"]
    assert clicks[0]["hit_target"] is True and clicks[0]["gate"] == "admitted"
    assert clicks[0]["capture_ntp_ms"] is not None
    assert report["grounding"][0]["found"] is True
