import threading

import numpy as np
from PIL import Image

from sd_server.cascade.asr import Buffered, HttpTranscriber
from sd_server.cascade.backend import CascadeBackend
from sd_server.cascade.executor import Executor
from sd_server.cascade.fake import FakeOpenAI
from sd_server.cascade.calls import Token
from sd_server.cascade.screen_words import Fix, ScreenText, context, correct, latin_key, phrases
from sd_server.model.turn_policy import DraftGate

UNIT = 4000
SPEECH = np.full(UNIT, 0.2, np.float32)
SILENCE = np.zeros(UNIT, np.float32)
FRAME = Image.new("RGB", (64, 36), "white")


def test_a_chinese_sound_alike_of_an_on_screen_label_becomes_the_label():
    assert correct("请点击终止按钮。", ["联系我们", "提交", "重置"]) == Fix("请点击重置按钮。", (("终止", "重置"),))
    assert correct("车校刚才的操作。", ["会话已归档。", "撤销"]).text == "撤销刚才的操作。"
    assert correct("按工自己表格排序。", ["姓名", "城市", "工资"]).text == "按工资己表格排序。"


def test_an_english_sound_alike_may_span_one_word_more_or_less_than_the_label():
    assert correct("And do that.", ["Conversation archived.", "Undo"]) == Fix("Undo that.", (("And do", "Undo"),))
    assert latin_key("checkout") == latin_key("check") + latin_key("out")


def test_words_that_are_on_screen_or_only_differ_by_an_ending_are_kept():
    assert correct("Open the Photos folder.", ["Photos", "notes.txt", "Music"]).swaps == ()
    assert correct("Calculate twelve plus seven.", ["Calculator", "7", "8"]).swaps == ()
    assert correct("Search for wireless belts.", ["Search products", "In stock only"]).swaps == ()


def test_only_short_labels_without_digits_are_phrases():
    found = {p.surface for p in phrases(["Order #1047", "Sign up", "本节说明使用本服务时适用的条款。", "a very long label with many words", "同意"])}
    assert found == {"Order", "Sign up", "同意"}


def test_a_lower_threshold_accepts_near_sound_alikes():
    assert correct("Click. Say signed in.", ["Stay signed in", "Sign out"]).swaps == ()
    assert correct("Click. Say signed in.", ["Stay signed in", "Sign out"], threshold=0.8).text == "Click. Stay signed in."


def test_screen_text_reads_one_frame_at_a_time_in_the_background():
    gate, seen = threading.Event(), []

    def read(frame):
        seen.append(frame.size)
        gate.wait(2)
        return ["Undo"]

    screen = ScreenText(read)
    assert screen.lines() == []
    screen.look(FRAME)
    screen.look(Image.new("RGB", (8, 8)))
    assert screen.lines(0.05) == []
    gate.set()
    assert screen.lines(1.0) == ["Undo"]
    assert seen == [(64, 36)]


class Transcriber:
    def __init__(self, text):
        self.text, self.heard = text, []

    def open(self):
        return Buffered(self.decode)

    def decode(self, audio, token):
        self.heard.append(audio.copy())
        return self.text


def make(server, transcriber, **options):
    backend = CascadeBackend(transcriber, Executor(server.url, "m"), DraftGate(0.25, 0.25, use_judge=False, patience=2.5), slice_seconds=1.0, **options)
    backend.reset("PROMPT")
    return backend


def run(backend, units):
    for i, audio in enumerate(units):
        backend.prefill(audio, FRAME, 0.25 * (i + 1))
        list(backend.generate())


def test_pre_roll_gives_the_recognizer_the_quiet_audio_before_the_first_loud_chunk():
    server = FakeOpenAI(lambda body: ["click 1,1\n"])
    try:
        quiet = np.full(UNIT, 0.001, np.float32)
        plain, rolled = Transcriber("hi"), Transcriber("hi")
        run(make(server, plain), [quiet, quiet, SPEECH, SILENCE, SILENCE])
        run(make(server, rolled, pre_roll_seconds=0.3), [quiet, quiet, SPEECH, SILENCE, SILENCE])
        assert len(plain.heard[0]) == 2 * UNIT
        assert len(rolled.heard[0]) == int(0.3 * 16000) + 2 * UNIT
        assert np.allclose(rolled.heard[0][:int(0.3 * 16000)], 0.001)
    finally:
        server.close()


def test_the_executor_gets_the_corrected_transcript_and_the_trace_keeps_what_was_heard():
    server = FakeOpenAI(lambda body: ["click 1,1\n"])
    try:
        looked = []

        def read(frame):
            looked.append(frame.size)
            return ["会话已归档。", "撤销"]

        backend = make(server, Transcriber("车校刚才的操作。"), screen=ScreenText(read))
        run(backend, [SPEECH, SILENCE, SILENCE])
        [call] = server.requests
        assert call["messages"][-1]["content"][-1]["text"] == "The user said: 撤销刚才的操作。"
        [step] = backend.trace
        assert (step["heard"], step["said"], step["swaps"]) == ("车校刚才的操作。", "撤销刚才的操作。", [["车校", "撤销"]])
        assert looked == [(64, 36)]
    finally:
        server.close()


def test_the_factory_takes_the_pre_roll_and_leaves_the_screen_off_by_default():
    from sd_server.cascade.backend import cascade_backend

    backend = cascade_backend("http://127.0.0.1:9/v1", "m", "http://127.0.0.1:9/v1", "asr", asr_pre_roll=0.5)
    assert backend.pre_roll_samples == 8000 and backend.screen is None
    assert cascade_backend("http://127.0.0.1:9/v1", "m", "http://127.0.0.1:9/v1", "asr").pre_roll_samples == 0


def test_recognition_context_is_the_short_on_screen_lines_without_numbers():
    lines = ["Mini Shop", "Sort: Featured ▾", "Cart: 0", "$59", "Checkout", "Checkout", "1047", "This section describes the terms that apply"]
    assert context(lines) == "Mini Shop, Sort: Featured, Cart: 0, Checkout"
    assert context(["a"] * 3 + [str(i) + "x" for i in range(100)], max_lines=3) == "a, 0x, 1x"


def test_the_http_transcriber_sends_the_context_of_every_decode_as_the_prompt():
    server = FakeOpenAI(lambda body: [], transcribe=lambda seconds: "Undo that.")
    try:
        screens = iter(["Undo, Inbox", ""])
        transcriber = HttpTranscriber(server.url, "asr", prompt="desktop", context=lambda: next(screens))
        for _ in range(2):
            utterance = transcriber.open()
            utterance.feed(SPEECH, True)
            assert utterance.stable(Token()).text == "Undo that."
        first, second = server.asr_bodies
        assert b'name="prompt"\r\n\r\ndesktop, Undo, Inbox\r\n' in first
        assert b'name="prompt"\r\n\r\ndesktop\r\n' in second
    finally:
        server.close()


def test_screen_words_ocr_wires_one_screen_reader_into_the_recognizer_context_and_the_correction(monkeypatch):
    import sd_server.cascade.backend as module

    monkeypatch.setattr(module, "rapid_ocr", lambda: (lambda frame: ["Conversation archived.", "Undo"]))
    backend = module.cascade_backend("http://127.0.0.1:9/v1", "m", "http://127.0.0.1:9/v1", "asr", screen_words="ocr")
    backend.screen.look(FRAME)
    assert backend.transcriber.context() == "Conversation archived., Undo"
    assert backend.screen.lines() == ["Conversation archived.", "Undo"]
