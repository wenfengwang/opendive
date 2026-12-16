from PIL import Image

from sd_server.grounding.minicpm import MiniCPMGrounder, parse_answer


class FakeChat:
    def __init__(self, answer):
        self.answer, self.calls = answer, []

    def chat(self, **kwargs):
        self.calls.append(kwargs)
        return self.answer


def test_the_answer_may_use_a_comma_or_a_space():
    assert parse_answer("click 580,650") == (580, 650)
    assert parse_answer("click 580 650") == (580, 650)
    assert parse_answer("rclick 1.5, 20") == (1.5, 20)
    assert parse_answer("press enter") is None


def test_the_grounder_asks_with_the_slice_limit_and_scales_to_the_picture():
    model = FakeChat("click 500 250")
    grounder = MiniCPMGrounder(model, object(), max_slice_nums=6)
    point = grounder.locate(Image.new("RGB", (1280, 720)), "the blue OK button")
    assert (point.x, point.y) == (640, 180)
    call = model.calls[0]
    assert call["max_slice_nums"] == 6 and call["msgs"][1]["content"][1] == "Please click the blue OK button."


def test_no_point_in_the_answer_is_not_found():
    assert MiniCPMGrounder(FakeChat("I cannot see it"), object()).locate(Image.new("RGB", (10, 10)), "x") is None
