"""The unit loop that drives a streaming backend from a session's media and turns its text into commands.

Updates leave through one ordered outbox. A `ground` update waits there while the grounder finds its description on
the full-resolution frame the command was decided from; everything behind it waits too, so commands keep the order
the model wrote them in. A `pick` update names an element of the numbered list that was shown with the frame the
command was decided from and is resolved against that list. An interrupt starts a new generation and whatever the old one still held is dropped.
"""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from PIL import Image

from .elements.base import Element, Extractor, serialize
from .grounding.base import Grounder
from .media import MediaIngest
from .model.backend import Listening, StreamingBackend, Text, TurnEnd
from .model.commandlang import CommandParser, FrameRef, place
from .model.prompt import elements_text
from .protocol import CommandResult

log = logging.getLogger("sd_server")

Emit = Callable[[list[dict[str, Any]], FrameRef | None], Awaitable[None]]


@dataclass(frozen=True)
class EngineConfig:
    unit_seconds: float = 1.0
    sample_rate: int = 16_000
    max_lag_units: int = 3
    element_change: float = 2.0


@dataclass
class UnitTiming:
    index: int
    unit_end: float
    frame_seq: int | None
    frame_capture_ntp_ms: int | None
    behind: float = 0.0
    prefill_ms: float = 0.0
    first_text_ms: float | None = None
    generate_ms: float = 0.0
    listened: bool = False
    audio_rms: float = 0.0
    text: str = ""
    fed: list[str] = field(default_factory=list)
    emitted: int = 0
    extract_ms: float | None = None
    elements: int = 0


@dataclass
class Engine:
    backend: StreamingBackend
    media: MediaIngest
    emit: Emit
    system_prompt: str
    config: EngineConfig = EngineConfig()
    grounder: Grounder | None = None
    extractor: Extractor | None = None
    clock: Callable[[], float] = time.time
    parser: CommandParser = field(default_factory=CommandParser)
    timings: list[UnitTiming] = field(default_factory=list)
    skipped_units: int = 0
    grounding: list[dict[str, Any]] = field(default_factory=list)
    picks: list[dict[str, Any]] = field(default_factory=list)
    _texts: list[str] = field(default_factory=list)
    _listed: np.ndarray | None = None
    _listing: list[Element] = field(default_factory=list)
    _described: dict[str, str] = field(default_factory=dict)
    _interrupted: bool = False
    _generation: int = 0
    _outbox: asyncio.Queue = field(default_factory=asyncio.Queue)
    _begun: set[str] = field(default_factory=set)
    _grounding: ThreadPoolExecutor = field(default_factory=lambda: ThreadPoolExecutor(1, "grounder"))

    def add_text(self, text: str) -> None:
        self._texts.append(text)

    def report(self, results: list[CommandResult]) -> None:
        lines = []
        for result in results:
            detail = self._described.pop(result.command_id, "")
            tail = result.status if result.code is None else f"{result.status} ({result.code})"
            lines.append(f"{result.command_id} {detail}: {tail}".replace(" :", ":"))
        self.add_text("Command results: " + "; ".join(lines))

    async def interrupt(self) -> None:
        self._interrupted = True
        self._generation += 1
        self.backend.interrupt()
        cancelled = [u for u in self.parser.cancel() if u["command_id"] in self._begun]
        if cancelled:
            await self.emit(cancelled, None)

    async def run(self) -> None:
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(None, self.backend.reset, self.system_prompt)
        delivery = asyncio.create_task(self._deliver())
        try:
            await self._run_units()
        finally:
            delivery.cancel()
            self._grounding.shutdown(wait=False, cancel_futures=True)

    async def _run_units(self) -> None:
        unit = self.config.unit_seconds
        end = self.clock()
        index = 0
        while True:
            end += unit
            wait = end - self.clock()
            if wait > 0:
                await asyncio.sleep(wait)
            behind = self.clock() - end
            if behind > unit * self.config.max_lag_units:
                skipped = int(behind // unit)
                self.skipped_units += skipped
                end += skipped * unit
                behind = self.clock() - end
            await self._unit(index, end, behind)
            index += 1

    async def _unit(self, index: int, end: float, behind: float) -> None:
        frame = self.media.video.frame_at(end) or self.media.video.latest()
        if frame is None:
            return
        ref = FrameRef(frame.capture_ntp_ms, frame.width, frame.height, frame.seq, frame.capture_basis)
        timing = UnitTiming(index, end, frame.seq, ref.capture_ntp_ms, behind=behind)
        self.timings.append(timing)
        audio = self._audio(end)
        timing.audio_rms = 0.0 if audio is None else float(np.sqrt(np.mean(np.square(audio))))
        texts, self._texts = self._texts, []
        timing.fed = list(texts)
        loop = asyncio.get_running_loop()
        events: asyncio.Queue = asyncio.Queue()
        image = frame.image()
        self._interrupted = False

        def work() -> None:
            started = time.perf_counter()
            try:
                if self.extractor is not None and self._screen_changed(image):
                    found = time.perf_counter()
                    self._listing = self.extractor.extract(image)
                    timing.extract_ms = (time.perf_counter() - found) * 1000
                    timing.elements = len(self._listing)
                    texts.append(elements_text(serialize(self._listing, image.size)))
                for text in texts:
                    self.backend.add_text(text)
                self.backend.prefill(audio, image, end)
                prefilled = time.perf_counter()
                timing.prefill_ms = (prefilled - started) * 1000
                for event in self.backend.generate():
                    loop.call_soon_threadsafe(events.put_nowait, (event, time.perf_counter()))
                timing.generate_ms = (time.perf_counter() - prefilled) * 1000
            except Exception as error:
                loop.call_soon_threadsafe(events.put_nowait, (error, 0.0))
            loop.call_soon_threadsafe(events.put_nowait, (None, 0.0))

        started = time.perf_counter()
        task = loop.run_in_executor(None, work)
        while True:
            event, at = await events.get()
            if event is None:
                break
            if isinstance(event, Exception):
                log.error("backend failed on unit %d: %r", index, event)
                break
            if isinstance(event, Listening):
                timing.listened = True
                await self._send(self.parser.finish_line(), timing, ref, image)
            elif isinstance(event, Text) and not self._interrupted:
                if timing.first_text_ms is None:
                    timing.first_text_ms = (at - started) * 1000
                timing.text += event.text
                await self._send(self.parser.feed(event.text, ref), timing, ref, image)
            elif isinstance(event, TurnEnd) and not self._interrupted:
                await self._send(self.parser.finish_line(), timing, ref, image)
        await task

    async def _send(self, updates: list[dict[str, Any]], timing: UnitTiming, ref: FrameRef, image: Image.Image) -> None:
        if not updates:
            return
        timing.emitted += len(updates)
        self._outbox.put_nowait((self._generation, updates, ref, image, self._listing))

    async def _deliver(self) -> None:
        loop = asyncio.get_running_loop()
        while True:
            generation, updates, ref, image, listing = await self._outbox.get()
            out = []
            for update in updates:
                if generation != self._generation:
                    break
                if update["op"] == "pick":
                    update = self._pick(update, listing)
                    if update is None:
                        continue
                elif update["op"] == "ground":
                    update = await self._ground(update, image, loop)
                    if update is None:
                        continue
                    if generation != self._generation:
                        break
                if update["op"] == "begin":
                    self._begun.add(update["command_id"])
                elif update["op"] == "ready":
                    self._described[update["command_id"]] = describe(update["command"])
                out.append(update)
            if out and generation == self._generation:
                await self.emit(out, ref)

    async def _ground(self, update: dict[str, Any], image: Image.Image, loop: asyncio.AbstractEventLoop) -> dict[str, Any] | None:
        target = update["target"]
        started = time.perf_counter()
        located = None
        if self.grounder is not None:
            located = await loop.run_in_executor(self._grounding, self.grounder.locate, image, target)
        self.grounding.append({"command_id": update["command_id"], "target": target, "ms": (time.perf_counter() - started) * 1000, "found": located is not None})
        if located is None:
            self.add_text(f'Command results: {update["command_id"]} {update["command"]["type"].removeprefix("computer.")} "{target}": failed (target not found on the screen)')
            return None
        command = place(update["command"], located.x, located.y)
        placed = {k: v for k, v in update.items() if k not in ("target", "command")}
        return {**placed, "op": "ready", "command": command}

    def _screen_changed(self, image: Image.Image) -> bool:
        small = np.asarray(image.convert("L").resize((160, 90)), dtype=np.int16)
        previous, self._listed = self._listed, small
        return previous is None or float(np.abs(small - previous).mean()) > self.config.element_change

    def _pick(self, update: dict[str, Any], listing: list[Element]) -> dict[str, Any] | None:
        number = update["element"]
        element = next((e for e in listing if e.id == number), None)
        kind = update["command"]["type"].removeprefix("computer.")
        self.picks.append({"command_id": update["command_id"], "element": number, "found": element is not None})
        if element is None:
            self.add_text(f"Command results: {update['command_id']} {kind} #{number}: failed (no such element in the list)")
            return None
        command = place(update["command"], *element.center)
        placed = {k: v for k, v in update.items() if k not in ("element", "command")}
        return {**placed, "op": "ready", "command": command}

    def _audio(self, end: float) -> np.ndarray | None:
        chunk = self.media.audio.window(end - self.config.unit_seconds, end)
        if chunk is None:
            return None
        samples = chunk.float32()
        want = round(self.config.unit_seconds * self.config.sample_rate)
        if len(samples) < want:
            samples = np.pad(samples, (want - len(samples), 0))
        return samples[-want:]


def describe(command: dict[str, Any]) -> str:
    kind = command["type"].removeprefix("computer.")
    if "at" in command:
        return f"{kind} at {command['at'][0]},{command['at'][1]}"
    if kind == "text":
        return f"type {len(command['text'])} characters"
    return kind
