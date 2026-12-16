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

    def respond(system, frame, audio, texts, history):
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
    backend = TurnBackend(lambda system, frame, audio, texts, history: iter(seen.append((audio, texts)) or ["finish"]))
    backend.reset("s")
    backend.add_text("Command results: ok")
    backend.interrupt()
    assert unit(backend, SILENCE) == [Text("finish"), TurnEnd()]
    assert seen == [(None, [INTERRUPTED, "Command results: ok"])]


def test_new_speech_after_a_turn_starts_a_new_buffer():
    lengths = []
    backend = TurnBackend(lambda system, frame, audio, texts, history: iter(lengths.append(len(audio)) or ["x"]))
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
    pieces = list(chat("sys", FRAME, SPEECH, ["note"], [{"audio": SPEECH, "texts": [], "reply": "click 1,2"}]))
    server.shutdown()
    assert pieces == ["cl", "ick 1,2"]
    body = Handler.bodies[0]
    assert body["model"] == "m" and body["stream"] and body["max_tokens"] == 8
    roles = [m["role"] for m in body["messages"]]
    assert roles == ["system", "user", "assistant", "user"]
    assert body["messages"][2]["content"] == "click 1,2"
    kinds = [part["type"] for part in body["messages"][3]["content"]]
    assert kinds == ["image_url", "input_audio", "text"]


def test_gander_tool_calls_become_command_lines():
    assert tool_call_line({"name": "click", "arguments": {"x": 3, "y": 4}}) == "click 3,4\n"
    assert tool_call_line({"name": "double_click", "arguments": {"x": 3, "y": 4}}) == "double 3,4\n"
    assert tool_call_line({"name": "scroll", "arguments": {"dy": -90}}) == "scroll -90\n"
    assert tool_call_line({"name": "type_text", "arguments": {"text": "hi"}}) == 'type "hi"\n'
    assert tool_call_line({"name": "press_key", "arguments": {"key": "tab"}}) == "press tab\n"
    assert tool_call_line({"name": "task_start", "arguments": {"name": "x"}}) == ""


def test_history_carries_earlier_turns_and_is_capped():
    seen = []
    backend = TurnBackend(lambda system, frame, audio, texts, history: iter(seen.append([(h["audio"] is not None, h["texts"], h["reply"]) for h in history]) or ["ok"]), history_turns=2)
    backend.reset("s")
    for _ in range(3):
        unit(backend, SPEECH)
        unit(backend, SILENCE)
    backend.add_text("Command results: done")
    unit(backend, SILENCE)
    assert seen[0] == []
    assert seen[1] == [(True, [], "ok")]
    assert seen[2] == [(True, [], "ok"), (True, [], "ok")]
    assert seen[3] == [(True, [], "ok"), (True, [], "ok")]
    backend.reset("s")
    unit(backend, SPEECH)
    unit(backend, SILENCE)
    assert seen[4] == []


def test_results_after_finish_wait_for_the_next_speech():
    replies = iter(["click 1,2", "finish", "click 3,4"])
    texts_seen = []
    backend = TurnBackend(lambda system, frame, audio, texts, history: iter(texts_seen.append(texts) or [next(replies)]))
    backend.reset("s")
    unit(backend, SPEECH)
    unit(backend, SILENCE)
    backend.add_text("Command results: click ok")
    assert unit(backend, SILENCE) == [Text("finish"), TurnEnd()]
    backend.add_text("Command results: finish ok")
    assert unit(backend, SILENCE) == [Listening()]
    assert unit(backend, SPEECH) == [Listening()]
    assert unit(backend, SILENCE) == [Text("click 3,4"), TurnEnd()]
    assert texts_seen == [[], ["Command results: click ok"], ["Command results: finish ok"]]


def test_wait_keeps_the_audio_until_more_speech_arrives():
    heard = []
    replies = iter(["wait", "click 1,2"])
    backend = TurnBackend(lambda system, frame, audio, texts, history: iter(heard.append(len(audio)) or [next(replies)]), give_up_seconds=5)
    backend.reset("s")
    unit(backend, SPEECH)
    assert unit(backend, SILENCE) == [Text("wait"), TurnEnd()]
    for _ in range(3):
        assert unit(backend, SILENCE) == [Listening()]
    unit(backend, SPEECH)
    assert unit(backend, SILENCE) == [Text("click 1,2"), TurnEnd()]
    assert heard == [2 * 16000, 7 * 16000]


def test_wait_is_dropped_after_the_give_up_time():
    heard = []
    backend = TurnBackend(lambda system, frame, audio, texts, history: iter(heard.append(len(audio)) or ["wait"]), give_up_seconds=3)
    backend.reset("s")
    unit(backend, SPEECH)
    unit(backend, SILENCE)
    for _ in range(4):
        unit(backend, SILENCE)
    unit(backend, SPEECH)
    unit(backend, SILENCE)
    assert heard == [2 * 16000, 2 * 16000]
