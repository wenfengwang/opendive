"""The page and its one connection: sound comes up, pictures and words go down. It listens on this computer only, so others reach it through ssh."""

import asyncio
import hmac
import io
import json
from collections.abc import AsyncIterator, Coroutine, Sequence
from contextlib import asynccontextmanager, suppress
from datetime import datetime
from itertools import count
from pathlib import Path
from typing import Any

import numpy as np
from aiohttp import WSMessage, WSMsgType, web
from desktops.desktop import Desktop
from desktops.episode import opened
from native_eval.link import Remote
from PIL import Image
from realtime_cost.model import ModelFailed

from .cards import Card
from .trial import CONDITION, LOST, STOPPED, Trial

HOST = "127.0.0.1"
NAMES = (HOST, "localhost")
PAGE = Path(__file__).with_name("page.html")
HEADERS = {
    "Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": "default-src 'none'; connect-src 'self'; img-src blob:; script-src 'unsafe-inline' blob:; style-src 'unsafe-inline'; frame-ancestors 'none'",
}
LOST_SECONDS = 2.0
LOOK_SECONDS = 0.1
JPEG_QUALITY = 85
VERDICTS = ("right", "wrong", "harm")


class Gone(Exception):
    """The person has closed the page, or the connection is lost."""


class Site:
    """What one person goes through. A card leaves `cards` once it has been judged, so after a lost connection it comes again.

    `recordings` is where sound goes that the person wants to be kept.
    """

    def __init__(self, engine: Remote, folder: Path, recordings: Path, cards: Sequence[Card], key: str):
        self.engine, self.folder, self.recordings, self.key = engine, folder, recordings, key
        self.cards, self.all = [*cards], len(cards)
        self.taken = False
        self.done = asyncio.Event()

    def new_folder(self, task: str) -> Path:
        for number in count(1):
            folder = self.folder / f"{task}-{CONDITION}{'' if number == 1 else f'-{number}'}"
            with suppress(FileExistsError):
                folder.mkdir()
                return folder
        raise AssertionError


SITE = web.AppKey("site", Site)


def application(site: Site) -> web.Application:
    app = web.Application()
    app[SITE] = site
    app.router.add_get("/", _page)
    app.router.add_get("/talk", _talk)
    return app


async def serve(site: Site, port: int) -> None:
    """Until every card has been judged. The key is part of the addresses, so no list of requests is kept."""
    runner = web.AppRunner(application(site), access_log=None, shutdown_timeout=LOST_SECONDS)
    await runner.setup()
    try:
        await web.TCPSite(runner, HOST, port).start()
        print(f"http://localhost:{port}/?key={site.key}", flush=True)
        await site.done.wait()
    finally:
        await runner.cleanup()


def _check(request: web.Request) -> None:
    """Every page in the person's browser can reach this port, and give it a name of its own. So the name has to be ours, and the key right."""
    if request.host.partition(":")[0] not in NAMES or not hmac.compare_digest(request.query.get("key", "").encode(), request.app[SITE].key.encode()):
        raise web.HTTPForbidden


async def _page(request: web.Request) -> web.Response:
    _check(request)
    return web.Response(text=PAGE.read_text(encoding="utf-8"), content_type="text/html", headers=HEADERS)


async def _talk(request: web.Request) -> web.WebSocketResponse:
    _check(request)
    if request.headers.get("Origin") != f"http://{request.host}":
        raise web.HTTPForbidden
    site, ws = request.app[SITE], web.WebSocketResponse(timeout=1, heartbeat=2 * LOST_SECONDS, max_msg_size=4096, compress=False)
    await ws.prepare(request)
    if site.taken:
        await ws.send_json({"taken": True})
        await ws.close()
        return ws
    site.taken = True
    try:
        while site.cards:
            await _card(ws, site, "zh" if request.query.get("language") == "zh" else "en")
            site.cards.pop(0)
        await ws.send_json({"end": True})
        site.done.set()
    except ModelFailed:
        site.done.set()
        raise
    except (Gone, ConnectionResetError):
        pass
    finally:
        site.taken = False
    await ws.close()
    return ws


async def _card(ws: web.WebSocketResponse, site: Site, language: str) -> None:
    card = site.cards[0]
    task = card.on(language)
    await ws.send_json({"card": card.text[language], "number": site.all - len(site.cards) + 1, "of": site.all, "seconds": card.seconds})
    desktop = await asyncio.to_thread(Desktop, opened(task))
    try:
        async with _meanwhile(_show(ws, desktop)):
            await ws.send_json({"ready": True})
            asked = (await _hear(ws)).json()
            trial = Trial(card, language, desktop, site.engine, site.new_folder(task.id), asked["keep"])
            trial.microphone.put((await _hear(ws, LOST_SECONDS)).data)
            running = asyncio.create_task(asyncio.to_thread(trial.run))
            async with _meanwhile(_tell(ws, trial)):
                await _listen(ws, trial)
            with suppress(ConnectionResetError):
                await ws.send_json({"over": trial.reason})
            result = await running
            if asked["keep"]:
                trial.microphone.save(site.recordings / f"{datetime.now():%Y-%m-%d-%H%M%S}-{task.id}.wav")
            if trial.reason == LOST:
                raise Gone
            while (message := await _hear(ws)).type is WSMsgType.BINARY:
                pass
        verdict = VERDICTS[VERDICTS.index(message.json()["verdict"])]
        (trial.folder / "result.json").write_text(json.dumps(result | {"person": verdict, "gain": asked["gain"]}, ensure_ascii=False) + "\n", encoding="utf-8")
    finally:
        await asyncio.to_thread(desktop.close)


async def _hear(ws: web.WebSocketResponse, timeout: float | None = None) -> WSMessage:
    try:
        message = await ws.receive(timeout)
    except TimeoutError:
        raise Gone from None
    if message.type not in (WSMsgType.TEXT, WSMsgType.BINARY):
        raise Gone
    return message


async def _listen(ws: web.WebSocketResponse, trial: Trial) -> None:
    """Gives the model the sound until the card is over. Whatever ends this also stops the model.

    The browser sends sound all the time, so when none has come for two seconds, the person can't be heard any more.
    """
    try:
        while not trial.over.is_set():
            message = await _hear(ws, LOST_SECONDS)
            if message.type is WSMsgType.TEXT:
                trial.stop(STOPPED)
            else:
                trial.microphone.put(message.data)
    except Gone:
        pass
    finally:
        trial.stop(LOST)


@asynccontextmanager
async def _meanwhile(work: Coroutine[Any, Any, None]) -> AsyncIterator[None]:
    task = asyncio.create_task(work)
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError, ConnectionResetError):
            await task


async def _show(ws: web.WebSocketResponse, desktop: Desktop) -> None:
    """The screen, whenever it has changed."""
    last = None
    while True:
        pixels = (await asyncio.to_thread(desktop.screen)).pixels
        if last is None or not np.array_equal(pixels, last):
            last = pixels
            await ws.send_bytes(await asyncio.to_thread(_jpeg, pixels))
        await asyncio.sleep(LOOK_SECONDS)


def _jpeg(pixels: np.ndarray) -> bytes:
    out = io.BytesIO()
    Image.fromarray(pixels).save(out, "JPEG", quality=JPEG_QUALITY)
    return out.getvalue()


async def _tell(ws: web.WebSocketResponse, trial: Trial) -> None:
    """What the model says and where it clicks, as soon as the log has it, and how late the sound is."""
    width, height = trial.desktop.app.size
    rest = ""
    with open(trial.path, encoding="utf-8") as log:
        while True:
            *lines, rest = (rest + log.read()).split("\n")
            for event in map(json.loads, lines):
                if event.get("event") == "model.speech":
                    await ws.send_json({"said": event["text"]})
                elif event.get("event") == "model.status":
                    await ws.send_json({"status": event["status"]})
                elif event.get("event") == "action.requested" and "at" in event["command"]:
                    x, y = event["command"]["at"]
                    await ws.send_json({"at": [x / width, y / height]})
            await ws.send_json({"late": round(trial.microphone.late(), 2)})
            await asyncio.sleep(LOOK_SECONDS)
