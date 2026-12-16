import random

import numpy as np
import pytest
from PIL import Image

from sd_server.engine import EngineConfig
from sd_server.look import LookConfig, LookController, crop_region
from sd_server.media import MediaConfig
from sd_server.model.commandlang import CommandParser, FrameRef, Region
from sd_server.model.fake import FakeBackend

from test_engine import UNIT, start, until, updates

FRAME = FrameRef(1000, 1280, 720)


def test_region_maps_crop_grid_to_frame_pixels_and_back():
    region = Region(128, 40, 384, 256)
    assert region.to_frame(0, 0) == (128, 40)
    assert region.to_frame(1000, 1000) == (512, 296)
    assert region.to_frame(500, 500) == (320, 168)
    assert region.from_frame(320, 168) == (500, 500)
    rng = random.Random(3)
    for _ in range(200):
        px, py = rng.uniform(128, 512), rng.uniform(40, 296)
        back = region.to_frame(*region.from_frame(px, py))
        assert back == pytest.approx((px, py), abs=1e-9)


def test_region_clamps_the_grid_like_the_full_frame_does():
    region = Region(100, 100, 200, 200)
    assert region.to_frame(-50, 1200) == (100, 300)


def test_a_marker_in_the_crop_picture_maps_to_its_pixel_in_the_frame():
    frame = Image.new("RGB", (1280, 720), "white")
    marker = (777, 233)
    frame.putpixel(marker, (255, 0, 0))
    controller = LookController(LookConfig(side=256))
    region = controller.look({"center": [700, 250], "size": None}, frame, FRAME)
    crop = controller.take_crops()[0]
    assert crop.size == (region.w, region.h) == (256, 256)
    reds = np.argwhere(np.array(crop)[:, :, 1] == 0)
    assert len(reds) == 1
    v, u = reds[0]
    gx, gy = (u + 0.5) / crop.width * 1000, (v + 0.5) / crop.height * 1000
    px, py = region.to_frame(gx, gy)
    assert (px, py) == pytest.approx(marker, abs=0.5 + 1e-9)


@pytest.mark.parametrize("cx,cy,expected", [
    (640, 360, (448, 168, 384, 384)),
    (10, 10, (0, 0, 384, 384)),
    (1275, 715, (896, 336, 384, 384)),
])
def test_default_crop_is_a_square_shifted_inside_the_frame(cx, cy, expected):
    assert crop_region(1280, 720, cx, cy, None, LookConfig(side=384)) == Region(*expected)


def test_a_sized_look_gets_a_margin_and_a_floor():
    config = LookConfig(side=256, margin=0.25)
    assert crop_region(1280, 720, 640, 360, (400, 200), config) == Region(640 - 300, 360 - 150, 600, 300)
    assert crop_region(1280, 720, 640, 360, (20, 20), config) == Region(512, 232, 256, 256)
    assert crop_region(1280, 720, 640, 360, (5000, 5000), config) == Region(0, 0, 1280, 720)


def test_look_is_parsed_in_frame_pixels_and_never_becomes_a_command():
    parser = CommandParser()
    out = parser.feed("look 250,500\nlook 500,500,100,200\n", FRAME)
    assert [u["op"] for u in out] == ["look", "look"]
    assert out[0]["center"] == [320, 360] and out[0]["size"] is None
    assert out[1]["center"] == [640, 360] and out[1]["size"] == [128, 144]
    assert parser.next_id == 1 and parser.rejected == []


def test_look_and_click_through_a_view_map_into_the_region():
    view = FrameRef(1000, 1280, 720, region=Region(128, 40, 384, 256))
    parser = CommandParser()
    out = parser.feed("click 500,500\nlook 0,0\nmove 1000,1000\n", view)
    assert out[0]["command"]["at"] == [320, 168]
    assert out[1]["center"] == [128, 40]
    assert out[2]["command"] == {"type": "computer.move", "x": {"absolute": 512}, "y": {"absolute": 296}}


def test_a_malformed_look_is_rejected():
    parser = CommandParser()
    assert parser.feed("look here\nlook 1,2,3\n", FRAME) == []
    assert parser.rejected == ["look here", "look 1,2,3"]


def test_the_view_is_the_frame_the_crop_was_cut_from_and_ends_after_its_time_to_live():
    controller = LookController(LookConfig(side=256, ttl_units=2))
    cut = Image.new("RGB", (1280, 720))
    later = Image.new("RGB", (1280, 720))
    controller.look({"center": [640, 360], "size": None}, cut, FrameRef(111, 1280, 720, seq=4))
    controller.unit_done()
    assert len(controller.take_crops()) == 1 and controller.take_crops() == []
    ref, image = controller.view(FrameRef(222, 1280, 720, seq=5), later)
    assert (ref.capture_ntp_ms, ref.seq, ref.region) == (111, 4, Region(512, 232, 256, 256)) and image is cut
    controller.unit_done()
    assert controller.view(FrameRef(333, 1280, 720), later)[0].region is not None
    controller.unit_done()
    ref, image = controller.view(FrameRef(333, 1280, 720), later)
    assert ref.region is None and ref.capture_ntp_ms == 333 and image is later


def test_looks_in_a_row_are_capped():
    controller = LookController(LookConfig(max_chain=2))
    frame = Image.new("RGB", (1280, 720))
    results = [controller.look({"center": [10, 10], "size": None}, frame, FRAME) for _ in range(3)]
    assert [r is not None for r in results] == [True, True, False] and controller.dropped == 1
    controller.clear()
    assert controller.look({"center": [10, 10], "size": None}, frame, FRAME) is not None


async def test_a_look_cuts_the_frame_it_was_decided_from_and_the_click_that_follows_is_mapped_through_the_crop(serve, clients):
    backend = FakeBackend([None, "look 250,250\n", "click 500,500\n", None, "click 500,500\n", None])
    config = EngineConfig(unit_seconds=UNIT, look=LookConfig(side=384))
    session, client, _ = await start(serve, clients, backend, engine=config)
    await until(lambda: len(updates(client)) >= 2)

    assert [c.crop_sizes for c in backend.calls[:5]] == [[], [], [(384, 384)], [], []]
    sent = updates(client)
    assert [u["op"] for u in sent] == ["ready", "ready"]
    assert sent[0]["command"]["at"] == [128 + 192, 0 + 192]
    assert sent[1]["command"]["at"] == [640, 360]
    timings = session.engine.timings
    assert sent[0]["input_video_capture_ntp_ms"] == timings[1].frame_capture_ntp_ms
    assert sent[1]["input_video_capture_ntp_ms"] == timings[4].frame_capture_ntp_ms
    assert session.engine.looker.looks == [{"center": [320, 180], "size": None, "region": [128, 0, 384, 384]}]


async def test_look_is_dropped_when_the_engine_has_no_look_configured(serve, clients):
    backend = FakeBackend([None, "look 250,250\n", "click 500,500\n"])
    session, client, _ = await start(serve, clients, backend)
    await until(lambda: len(updates(client)) >= 1)
    assert all(c.crop_sizes == [] for c in backend.calls)
    assert updates(client)[0]["command"]["at"] == [640, 360]


def click(x, y, ref=FRAME):
    return {"op": "ready", "command_id": "cmd_1", "command": {"type": "computer.click", "button": "left", "at": [x, y]}, "input_video_capture_ntp_ms": ref.capture_ntp_ms}


def test_refine_turns_the_first_click_into_a_look_and_sends_the_second():
    controller = LookController(LookConfig(side=256, refine=True))
    frame = Image.new("RGB", (1280, 720))
    assert controller.handle(click(700, 300), frame, FRAME) is None
    assert controller.looks[0]["region"] == [572, 172, 256, 256]
    assert len(controller.take_crops()) == 1
    ref, image = controller.view(FrameRef(2000, 1280, 720), frame)
    assert controller.awaiting() and ref.region == Region(572, 172, 256, 256) and ref.capture_ntp_ms == 1000
    second = controller.handle(click(650, 250), frame, ref)
    assert second["command"]["at"] == [650, 250] and not controller.awaiting()
    assert controller.handle(click(10, 10), frame, FRAME) is None


def test_refine_sends_the_first_click_when_no_second_one_comes():
    controller = LookController(LookConfig(side=256, refine=True, ttl_units=2))
    frame = Image.new("RGB", (1280, 720))
    controller.handle(click(700, 300), frame, FRAME)
    controller.take_crops()
    assert controller.unit_done() is None
    expired = controller.unit_done()
    update, ref, image = expired
    assert update["command"]["at"] == [700, 300] and ref is FRAME and image is frame
    assert controller.handle(update, frame, ref)["command"]["at"] == [700, 300]
    assert not controller.awaiting()


def test_a_note_is_told_once_with_the_crop():
    controller = LookController(LookConfig(refine=True, note="zoomed"))
    controller.handle(click(700, 300), Image.new("RGB", (1280, 720)), FRAME)
    assert controller.take_note() == "zoomed"
    controller.take_crops()
    assert controller.take_note() == ""


async def test_refine_in_the_engine_sends_the_second_click_mapped_through_the_crop(serve, clients):
    backend = FakeBackend([None, "click 250,250\n", None, "click 500,500\n", None])
    config = EngineConfig(unit_seconds=UNIT, look=LookConfig(side=384, refine=True, note="zoomed"))
    session, client, _ = await start(serve, clients, backend, engine=config)
    await until(lambda: len(updates(client)) >= 1)
    assert [c.crop_sizes for c in backend.calls[:4]] == [[], [], [(384, 384)], []]
    assert backend.calls[2].texts == ["zoomed"]
    sent = updates(client)
    assert len(sent) == 1 and sent[0]["command"]["at"] == [128 + 192, 192]
    assert sent[0]["input_video_capture_ntp_ms"] == session.engine.timings[1].frame_capture_ntp_ms


async def test_refine_in_the_engine_falls_back_to_the_first_click(serve, clients):
    backend = FakeBackend([None, "click 250,250\n"])
    config = EngineConfig(unit_seconds=UNIT, look=LookConfig(side=384, refine=True, ttl_units=2))
    session, client, _ = await start(serve, clients, backend, engine=config)
    await until(lambda: len(updates(client)) >= 1)
    assert updates(client)[0]["command"]["at"] == [320, 180]


def test_a_crop_unit_plays_the_last_speech_units_again_in_place_of_live_audio():
    from sd_server.engine import Engine

    engine = Engine(FakeBackend([]), None, None, "", EngineConfig(look=LookConfig(replay_units=2)))
    old, a, b, c = (np.full(4, v, np.float32) for v in (0.5, 0.1, 0.2, 0.3))
    quiet = np.zeros(4, np.float32)
    for chunk in (old, quiet, quiet, quiet, a, b, c, quiet):
        assert engine._heard(chunk, False) is chunk
    live = np.full(4, 0.7, np.float32)
    assert engine._heard(quiet, True) is b
    assert engine._heard(live, False) is c
    assert engine._heard(live, False) is live
    assert len(engine._speech) == 4


def test_no_replay_when_it_is_switched_off():
    from sd_server.engine import Engine

    engine = Engine(FakeBackend([]), None, None, "", EngineConfig(look=LookConfig(replay_units=0)))
    speech, quiet = np.full(4, 0.2, np.float32), np.zeros(4, np.float32)
    engine._heard(speech, False)
    assert engine._heard(quiet, True) is quiet
