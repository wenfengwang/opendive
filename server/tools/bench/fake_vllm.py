"""An OpenAI-compatible chat endpoint that stands in for vLLM, so that the `qwen` path (draft, completeness judge, warm-up, follow-ups)
runs end to end without a GPU. Answers come from `answer(body) -> str`; the completeness judge (`max_tokens` 4) is told `complete`
and the warm-up (`max_tokens` 1) gets an empty reply. It checks the plumbing, never a model."""

import json
import threading
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class FakeChat:
    def __init__(self, answer: Callable[[dict], str], judge: str = "complete"):
        self.answer, self.judge = answer, judge
        self.requests: list[dict] = []
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args) -> None:
                pass

            def do_POST(self) -> None:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
                kind = "warm" if body.get("max_tokens") == 1 else "judge" if body.get("max_tokens", 64) <= 4 else "answer"
                fake.requests.append({"kind": kind, "max_tokens": body.get("max_tokens")})
                text = "" if kind == "warm" else fake.judge if kind == "judge" else fake.answer(body)
                if not body.get("stream"):
                    raw = json.dumps({"choices": [{"message": {"content": text}}]}).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                    return
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                for piece in ([text[i:i + 8] for i in range(0, len(text), 8)] or [""]):
                    self.wfile.write(f"data: {json.dumps({'choices': [{'delta': {'content': piece}}]})}\n\n".encode())
                self.wfile.write(b"data: [DONE]\n\n")

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/v1"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
