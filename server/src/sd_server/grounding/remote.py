"""A grounder in another process, reached over HTTP.

The grounding model and the streaming model need different library versions, so they cannot share a process.
`POST /locate?target=TEXT` with the frame as a PNG body answers `{"x": .., "y": ..}` in pixels of the posted
frame, or `{"found": false}`. The server handles one request at a time, like the GPU behind it.
"""

import io
import json
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

from PIL import Image

from .base import Grounder, Located


class RemoteGrounder:
    def __init__(self, url: str, timeout: float = 30.0):
        self.url = url.rstrip("/")
        self.timeout = timeout
        self.last: dict = {}

    def locate(self, image: Image.Image, target: str) -> Located | None:
        body = io.BytesIO()
        image.convert("RGB").save(body, format="PNG", compress_level=1)
        request = urllib.request.Request(
            f"{self.url}/locate?{urllib.parse.urlencode({'target': target})}", data=body.getvalue(), headers={"Content-Type": "image/png"},
        )
        with urllib.request.urlopen(request, timeout=self.timeout) as response:
            answer = json.loads(response.read())
        self.last = answer
        return Located(answer["x"], answer["y"]) if answer.get("found", True) and "x" in answer else None


def make_server(grounder: Grounder, host: str = "127.0.0.1", port: int = 0) -> HTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path != "/locate":
                self.send_error(404)
                return
            target = urllib.parse.parse_qs(parsed.query).get("target", [""])[0]
            image = Image.open(io.BytesIO(self.rfile.read(int(self.headers["Content-Length"]))))
            image.load()
            located = grounder.locate(image, target)
            answer = {"found": False} if located is None else {"x": located.x, "y": located.y}
            answer.update(getattr(grounder, "last", {}) if located is not None else {})
            payload = json.dumps(answer).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *args) -> None:
            pass

    return HTTPServer((host, port), Handler)
