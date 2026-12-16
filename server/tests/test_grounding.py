import pytest
from PIL import Image

from sd_server.grounding.base import Located
from sd_server.grounding.fake import FakeGrounder
from sd_server.grounding.holo import PROMPT, parse_answer, to_pixels


@pytest.mark.parametrize("text,expected", [
    ('{"x":733,"y":680}', (733, 680)),
    ('{"x": 12, "y": 999}', (12, 999)),
    ('```json\n{"x":5,"y":6}\n```', (5, 6)),
    ('Click here: {"x": 1.5, "y": 2.5} done', (1.5, 2.5)),
    ('{"x":10,', None),
    ('{"y":10,"x":20}', (20, 10)),
    ("no coordinates", None),
    ("", None),
])
def test_an_answer_gives_its_grid_position_or_nothing(text, expected):
    assert parse_answer(text) == expected


def test_grid_positions_map_to_the_pixels_of_the_image_the_model_was_given():
    assert to_pixels(500, 500, 1280, 720) == Located(640.0, 360.0)
    assert to_pixels(0, 1000, 1920, 1080) == Located(0.0, 1080.0)
    assert to_pixels(733, 680, 1280, 720) == Located(733 / 1000 * 1280, 680 / 1000 * 720)


def test_positions_outside_the_grid_are_clamped_to_the_image():
    assert to_pixels(-40, 1500, 1280, 720) == Located(0.0, 720.0)


def test_the_prompt_asks_for_a_json_click_position_on_a_zero_to_1000_grid():
    assert PROMPT.startswith("Localize an element on the GUI image")
    assert "'maximum': 1000" in PROMPT and "'minimum': 0" in PROMPT and PROMPT.endswith("Your target is:")


def test_the_fake_grounder_answers_from_its_table_and_records_calls():
    grounder = FakeGrounder({"the OK button": (3, 4)})
    image = Image.new("RGB", (64, 32))
    assert grounder.locate(image, "the OK button") == Located(3, 4)
    assert grounder.locate(image, "the unicorn") is None
    assert grounder.calls == [((64, 32), "the OK button"), ((64, 32), "the unicorn")]
    assert grounder.images[0] is image
