import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import numpy as np
from PIL import Image

from sd_server.model.backend import Listening, Text, TurnEnd
from sd_server.model.gander import tool_call_line
from sd_server.model.openai_chat import OpenAIChat
from sd_server.model.turn import INTERRUPTED, TurnBackend

SPEECH = np.full(16000, 0.2, np.float32)
SILENCE = np.zeros(16000, np.float32)
FRAME = Image.new("RGB", (8, 8))


def unit(backend, audio):
    backend.prefill(audio, FRAME, 0.0)
    return list(backend.generate())


def test_answers_once_after_speech_ends():
    calls = []

    def respond(system, frame, audio, texts):
        calls.append((system, frame, len(audio), texts))
        yield "click 5"
        yield "00,300\n"

    backend = TurnBackend(respond)
    backend.reset("system")
    assert unit(backend, SILENCE) == [Listening()]
    assert unit(backend, SPEECH) == [Listening()]
    assert unit(backend, SPEECH) == [Listening()]
    assert unit(backend, SILENCE) == [Text("click 5"), Text("00,300\n"), TurnEnd()]
    assert calls == [("system", FRAME, 3 * 16000, [])]
    assert unit(backend, SILENCE) == [Listening()]


def test_text_input_triggers_a_call_and_interrupt_is_reported():
    seen = []
    backend = TurnBackend(lambda system, frame, audio, texts: iter(seen.append((audio, texts)) or ["finish"]))
    backend.reset("s")
    backend.add_text("Command results: ok")
    backend.interrupt()
    assert unit(backend, SILENCE) == [Text("finish"), TurnEnd()]
    assert seen == [(None, [INTERRUPTED, "Command results: ok"])]


def test_new_speech_after_a_turn_starts_a_new_buffer():
    lengths = []
    backend = TurnBackend(lambda system, frame, audio, texts: iter(lengths.append(len(audio)) or ["x"]))
    backend.reset("s")
    for audio in (SPEECH, SILENCE, SPEECH, SPEECH, SILENCE):
        unit(backend, audio)
    assert lengths == [2 * 16000, 3 * 16000]


class Handler(BaseHTTPRequestHandler):
    bodies: list[dict] = []

    def do_POST(self):
        Handler.bodies.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for piece in ("cl", "ick 1,2"):
            self.wfile.write(f"data: {json.dumps({'choices': [{'delta': {'content': piece}}]})}\n\n".encode())
        self.wfile.write(b"data: " + json.dumps({"choices": [{"delta": {}}]}).encode() + b"\n\ndata: [DONE]\n\n")

    def log_message(self, *args):
        pass


def test_openai_chat_streams_pieces_and_sends_media():
    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    chat = OpenAIChat(f"http://127.0.0.1:{server.server_port}/v1", "m", max_tokens=8)
    pieces = list(chat("sys", FRAME, SPEECH, ["note"]))
    server.shutdown()
    assert pieces == ["cl", "ick 1,2"]
    body = Handler.bodies[0]
    assert body["model"] == "m" and body["stream"] and body["max_tokens"] == 8
    kinds = [part["type"] for part in body["messages"][1]["content"]]
    assert kinds == ["image_url", "input_audio", "text"]


def test_gander_tool_calls_become_command_lines():
    assert tool_call_line({"name": "click", "arguments": {"x": 3, "y": 4}}) == "click 3,4\n"
    assert tool_call_line({"name": "double_click", "arguments": {"x": 3, "y": 4}}) == "double 3,4\n"
    assert tool_call_line({"name": "scroll", "arguments": {"dy": -90}}) == "scroll -90\n"
    assert tool_call_line({"name": "type_text", "arguments": {"text": "hi"}}) == 'type "hi"\n'
    assert tool_call_line({"name": "press_key", "arguments": {"key": "tab"}}) == "press tab\n"
    assert tool_call_line({"name": "task_start", "arguments": {"name": "x"}}) == ""
