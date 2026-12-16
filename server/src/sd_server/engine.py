"""The unit loop that drives a streaming backend from a session's media and turns its text into commands."""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from .media import MediaIngest
from .model.backend import Listening, StreamingBackend, Text, TurnEnd
from .model.commandlang import CommandParser, FrameRef
from .protocol import CommandResult

log = logging.getLogger("sd_server")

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
    clock: Callable[[], float] = time.time
    parser: CommandParser = field(default_factory=CommandParser)
    timings: list[UnitTiming] = field(default_factory=list)
    skipped_units: int = 0
    _texts: list[str] = field(default_factory=list)
    _described: dict[str, str] = field(default_factory=dict)
    _interrupted: bool = False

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
        self.backend.interrupt()
        cancelled = self.parser.cancel()
        if cancelled:
            await self.emit(cancelled, None)

    async def run(self) -> None:
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(None, self.backend.reset, self.system_prompt)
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
        self._interrupted = False

        def work() -> None:
            started = time.perf_counter()
            try:
                for text in texts:
                    self.backend.add_text(text)
                self.backend.prefill(audio, frame.image(), end)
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
                await self._send(self.parser.finish_line(), timing, ref)
            elif isinstance(event, Text) and not self._interrupted:
                if timing.first_text_ms is None:
                    timing.first_text_ms = (at - started) * 1000
                timing.text += event.text
                await self._send(self.parser.feed(event.text, ref), timing, ref)
            elif isinstance(event, TurnEnd) and not self._interrupted:
                await self._send(self.parser.finish_line(), timing, ref)
        await task

    async def _send(self, updates: list[dict[str, Any]], timing: UnitTiming, ref: FrameRef) -> None:
        if not updates:
            return
        for update in updates:
            if update["op"] == "ready":
                self._described[update["command_id"]] = describe(update["command"])
        timing.emitted += len(updates)
        await self.emit(updates, ref)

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
