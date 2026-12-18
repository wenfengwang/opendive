"""Serves the engines of this environment (for example the GPU clone models) to VoiceBanks elsewhere.

    python -m voices.serve [--host 127.0.0.1] [--port 8790] [--bank BANK.json]

Clients set VOICES_SERVER=http://host:port; VoiceBank.load then lists voices whose engine is only available there.
GET /engines -> {"engines": [{"name", "native_rate", "native_emotion"}]}
POST /render {"voice", "text", "rate", "emotion", "seed"} -> 16 kHz mono 16-bit wav (text already respelled by the client)
"""

import argparse
import asyncio
import io
from dataclasses import replace

from aiohttp import web

from . import audio as au
from .bank import VoiceBank

BANK = web.AppKey("bank", VoiceBank)


def wav_bytes(audio) -> bytes:
    buffer = io.BytesIO()
    au.write_wav(buffer, audio)
    return buffer.getvalue()


async def engines(request: web.Request) -> web.Response:
    bank = request.app[BANK]
    seen = {v.engine: v._engine for v in bank.voices}
    return web.json_response({"engines": [{"name": n, "native_rate": e.native_rate, "native_emotion": e.native_emotion, "stochastic": getattr(e, "stochastic", False)} for n, e in seen.items()]})


async def render(request: web.Request) -> web.Response:
    body = await request.json()
    voice = request.app[BANK].get(body["voice"])
    spec = voice.spec if body.get("seed") is None else replace(voice.spec, params={**voice.spec.params, "seed": body["seed"]})
    audio = await asyncio.to_thread(voice._engine.render, spec, body["text"], float(body.get("rate", 1.0)), body.get("emotion"))
    return web.Response(body=wav_bytes(audio), content_type="audio/wav")


def make_app(bank: VoiceBank) -> web.Application:
    app = web.Application()
    app[BANK] = bank
    app.add_routes([web.get("/engines", engines), web.post("/render", render)])
    return app


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8790)
    parser.add_argument("--bank")
    args = parser.parse_args()
    web.run_app(make_app(VoiceBank.load(args.bank, remote=False, check=False)), host=args.host, port=args.port)


if __name__ == "__main__":
    main()
