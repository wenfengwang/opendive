"""The unit loop that drives a streaming backend from a session's media and turns its text into commands.

Updates leave through one ordered outbox. A `ground` update waits there while the grounder finds its description on
the full-resolution frame the command was decided from; everything behind it waits too, so commands keep the order
the model wrote them in. An interrupt starts a new generation and whatever the old one still held is dropped.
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

from .grounding.base import Grounder
from .media import MediaIngest
from .model.backend import Listening, StreamingBackend, Text, TurnEnd
from .model.commandlang import CommandParser, FrameRef, place
from .protocol import CommandResult

log = logging.getLogger("sd_server")

DECIDED_ON_UNITS = 64

Emit = Callable[[list[dict[str, Any]], FrameRef | None], Awaitable[None]]


@dataclass(frozen=True)
class EngineConfig:
    unit_seconds: float = 1.0
    sample_rate: int = 16_000
    max_lag_units: int = 3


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


@dataclass
class Engine:
    backend: StreamingBackend
    media: MediaIngest
    emit: Emit
    system_prompt: str
    config: EngineConfig = EngineConfig()
    grounder: Grounder | None = None
    clock: Callable[[], float] = time.time
    silent: Callable[[], None] | None = None
    parser: CommandParser = field(default_factory=CommandParser)
    timings: list[UnitTiming] = field(default_factory=list)
    skipped_units: int = 0
    grounding: list[dict[str, Any]] = field(default_factory=list)
    _texts: list[str] = field(default_factory=list)
    _described: dict[str, str] = field(default_factory=dict)
    _interrupted: bool = False
    _generation: int = 0
    _outbox: asyncio.Queue = field(default_factory=asyncio.Queue)
    _begun: set[str] = field(default_factory=set)
    _decided_on: dict[float, tuple[FrameRef, Image.Image]] = field(default_factory=dict)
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
        capture, basis = self.media.stamp(frame)
        ref = FrameRef(capture, frame.width, frame.height, frame.seq, basis)
        timing = UnitTiming(index, end, frame.seq, ref.capture_ntp_ms, behind=behind)
        self.timings.append(timing)
        image = frame.image()
        self._decided_on[end] = (ref, image)
        while len(self._decided_on) > DECIDED_ON_UNITS:
            del self._decided_on[next(iter(self._decided_on))]
        audio = self._audio(end)
        timing.audio_rms = 0.0 if audio is None else float(np.sqrt(np.mean(np.square(audio))))
        texts, self._texts = self._texts, []
        timing.fed = list(texts)
        loop = asyncio.get_running_loop()
        events: asyncio.Queue = asyncio.Queue()
        self._interrupted = False

        def work() -> None:
            started = time.perf_counter()
            try:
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

        decided = (ref, image)
        started = time.perf_counter()
        task = loop.run_in_executor(None, work)
        failed = False
        while True:
            event, at = await events.get()
            if event is None:
                break
            if isinstance(event, Exception):
                log.error("backend failed on unit %d: %r", index, event)
                failed = True
                break
            if isinstance(event, Listening):
                timing.listened = True
                await self._send(self.parser.finish_line(), timing, *decided)
            elif isinstance(event, Text) and not self._interrupted:
                if timing.first_text_ms is None:
                    timing.first_text_ms = (at - started) * 1000
                timing.text += event.text
                decided = self._decided_on.get(event.basis, decided) if event.basis is not None else (ref, image)
                await self._send(self.parser.feed(event.text, decided[0]), timing, *decided)
            elif isinstance(event, TurnEnd) and not self._interrupted:
                await self._send(self.parser.finish_line(), timing, *decided)
        await task
        if self.silent is not None and audio is not None and timing.listened and not timing.text and not failed:
            self.silent()

    async def _send(self, updates: list[dict[str, Any]], timing: UnitTiming, ref: FrameRef, image: Image.Image) -> None:
        if not updates:
            return
        timing.emitted += len(updates)
        self._outbox.put_nowait((self._generation, updates, ref, image))

    async def _deliver(self) -> None:
        loop = asyncio.get_running_loop()
        while True:
            generation, updates, ref, image = await self._outbox.get()
            out = []
            for update in updates:
                if generation != self._generation:
                    break
                if update["op"] == "ground":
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
            try:
                located = await loop.run_in_executor(self._grounding, self.grounder.locate, image, target)
            except Exception as error:
                log.error("grounding %r failed: %r", target, error)
        self.grounding.append({"command_id": update["command_id"], "target": target, "ms": (time.perf_counter() - started) * 1000, "found": located is not None})
        if located is None:
            self.add_text(f'Command results: {update["command_id"]} {update["command"]["type"].removeprefix("computer.")} "{target}": failed (target not found on the screen)')
            return None
        command = place(update["command"], located.x, located.y)
        placed = {k: v for k, v in update.items() if k not in ("target", "command")}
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
