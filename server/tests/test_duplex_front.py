import threading

import numpy as np
from PIL import Image

from sd_server.duplex.front import Handoffs, RemoteFront, Unit, backend_text, make_server


def test_a_task_written_in_one_unit_is_handed_over_and_kept_out_of_the_speech():
    h = Handoffs()
    spoken, writing, tasks = h.feed("<|speak|>OK.<delegate>Click the blue Submit button.</delegate><|chunk_eos|><|turn_eos|></unit>")
    assert (spoken, writing, tasks) == ("OK.", False, ["Click the blue Submit button."])


def test_a_task_split_across_units_and_inside_a_tag_is_handed_over_once_when_it_closes():
    h = Handoffs()
    assert h.feed("<|speak|>好的<deleg") == ("好的", False, [])
    assert h.feed("ate>点击蓝色的<|chunk_eos|></unit>") == ("", True, [])
    assert h.feed("<|speak|>提交按钮</dele") == ("", True, [])
    assert h.feed("gate>我来点。<|chunk_eos|></unit>") == ("我来点。", False, ["点击蓝色的提交按钮"])
    assert h.spoken == "好的我来点。"


def test_listening_units_and_an_empty_task_hand_over_nothing():
    h = Handoffs()
    assert h.feed("<|listen|></unit>") == ("", False, [])
    assert h.feed("<|speak|><delegate> </delegate>Sure<|chunk_eos|></unit>") == ("Sure", False, [])


def test_two_tasks_in_one_unit_come_out_in_order():
    h = Handoffs()
    assert h.feed("<delegate>Open the Photos folder.</delegate><delegate>Sort by date.</delegate>")[2] == ["Open the Photos folder.", "Sort by date."]


def test_a_result_for_the_front_cannot_open_or_close_tags():
    assert backend_text("Clicked <delegate>x</delegate> and <backend>done</backend> <|turn_eos|>") == "<backend>Clicked x and done</backend>"


class FakeFront:
    def __init__(self, raws):
        self.raws = list(raws)
        self.calls = []
        self.system = None

    def reset(self, system):
        self.system = system

    def unit(self, audio, frame, texts):
        self.calls.append((audio.copy(), None if frame is None else frame.size, texts))
        return Unit(False, self.raws.pop(0), True, 1.5, 2.5)


def test_a_remote_front_sends_audio_frame_and_texts_and_gets_the_raw_unit_back():
    front = FakeFront(["<|speak|><delegate>Scroll down.</delegate><|turn_eos|></unit>"])
    server = make_server(front)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        remote = RemoteFront(f"http://127.0.0.1:{server.server_address[1]}", longest=320)
        remote.reset("Streaming Omni Conversation.")
        audio = np.linspace(-0.5, 0.5, 16000, dtype=np.float32)
        unit = remote.unit(audio, Image.new("RGB", (1280, 720), "#336699"), ["<backend>Done.</backend>"])
        assert unit == Unit(False, "<|speak|><delegate>Scroll down.</delegate><|turn_eos|></unit>", True, 1.5, 2.5)
        assert front.system == "Streaming Omni Conversation."
        sent, size, texts = front.calls[0]
        assert np.array_equal(sent, audio)
        assert size == (320, 180)
        assert texts == ["<backend>Done.</backend>"]
    finally:
        server.shutdown()
