"""The unit loop that drives a streaming backend from a session's media and turns its text into commands.

Each unit hands the backend the audio received since the previous unit, so the units together carry every sample once
whatever the transport delay, and one frame. Command results are held back until a frame captured after they arrived
is in (at most `result_frame_wait` seconds), so the backend never answers them from a picture of the screen before the
commands ran; such a frame starts the next unit at once instead of at its boundary. With `result_batch_wait`, they are also
held while a command the client was sent has not reported, at most that long after the newest result, so the backend
answers the end of a batch rather than its middle.

Direct backends can publish one command or request withdrawal of pending inputs within the unit.
Streaming updates leave through one ordered outbox. A `ground` update waits there while the grounder finds its description on
the full-resolution frame the command was decided from; everything behind it waits too, so commands keep the order
the model wrote them in. An interrupt starts a new generation and whatever the old one still held is dropped.

With `track_lead` set, a click whose target moved between the frame it was decided from and the newest frames is moved
with it (`track.aim`) on its way out, led by the newest frame's age plus `track_lead` seconds; its frame reference stays.
"""

import asyncio
import logging
import time
from collections import deque
from collections.abc import Awaitable, Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from itertools import islice
from typing import Any

import numpy as np

from PIL import Image

from .clocks import unix_to_ntp_ms
from .feedback import describe, format_results
from .grounding.base import Grounder
from .media import MediaIngest, VideoFrame
from .model.backend import DirectBackend, DirectCommand, InterleavedBackend, Listening, Offer, StreamingBackend, Text, TurnEnd, WithdrawInputs
from .model.commandlang import CommandParser, FrameRef, place
from .protocol import CommandResult
from .track import aim

log = logging.getLogger("sd_server")

DECIDED_ON_UNITS = 64
FRESH_POLL_SECONDS = 0.005

Emit = Callable[[list[dict[str, Any]], FrameRef | None], Awaitable[bool | None]]


@dataclass(frozen=True)
class EngineConfig:
    unit_seconds: float = 1.0
    sample_rate: int = 16_000
    max_lag_units: int = 3
    result_frame_wait: float = 0.3
    result_batch_wait: float = 0.0
    stall_seconds: float = 1.0
    track_lead: float | None = None
    fixed_steps: bool = False


@dataclass(frozen=True)
class _Feedback:
    after_texts: int
    text: str


@dataclass
class _Snapshot:
    end: float
    frame: VideoFrame
    ref: FrameRef
    audio_end: int
    audio_received_wall: float | None
    texts: list[str]
    text_start: int
    feedback_end: int
    generation: int


@dataclass
class UnitTiming:
    index: int
    unit_end: float
    frame_seq: int | None
    frame_capture_ntp_ms: int | None
    behind: float = 0.0
    early: bool = False
    prefill_ms: float = 0.0
    first_text_ms: float | None = None
    generate_ms: float = 0.0
    listened: bool = False
    audio_rms: float = 0.0
    text: str = ""
    fed: list[str] = field(default_factory=list)
    emitted: int = 0
    frame_received_wall: float | None = None
    latest_audio_received_wall: float | None = None
    audio_samples: int = 0
    started_wall: float | None = None
    finished_wall: float | None = None
    failed: bool = False
    ready_ids: list[str] = field(default_factory=list)


@dataclass
class Engine:
    backend: StreamingBackend | InterleavedBackend
    media: MediaIngest
    emit: Emit
    system_prompt: str
    config: EngineConfig = EngineConfig()
    grounder: Grounder | None = None
    clock: Callable[[], float] = time.time
    silent: Callable[[], None] | None = None
    withdraw_inputs: Callable[[FrameRef], Awaitable[int]] | None = field(default=None, kw_only=True)
    publish_offer: Callable[[Offer, FrameRef], str | None] | None = field(default=None, kw_only=True)
    parser: CommandParser = field(default_factory=CommandParser)
    timings: list[UnitTiming] = field(default_factory=list)
    failed: bool = field(default=False, init=False)
    skipped_units: int = 0
    stalled_units: int = 0
    overwritten_samples: int = 0
    folded_units: int = 0
    grounding: list[dict[str, Any]] = field(default_factory=list)
    tracked: list[dict[str, Any]] = field(default_factory=list)
    _texts: list[str] = field(default_factory=list)
    _sampled_texts: int = 0
    _feedback: deque[_Feedback] = field(default_factory=deque)
    _feedback_start: int = 0
    _described: dict[str, str] = field(default_factory=dict)
    generation: int = 0
    _outbox: asyncio.Queue = field(default_factory=asyncio.Queue)
    _begun: dict[str, dict[str, Any]] = field(default_factory=dict)
    _decided_on: dict[float, tuple[FrameRef, Image.Image]] = field(default_factory=dict)
    _grounding: ThreadPoolExecutor = field(default_factory=lambda: ThreadPoolExecutor(1, "grounder"))
    _audio_next: int | None = None
    _results_at: float | None = None
    _fresh_after: float | None = None
    _results_arrived: asyncio.Event = field(default_factory=asyncio.Event)
    _inference: ThreadPoolExecutor = field(default_factory=lambda: ThreadPoolExecutor(1, "inference"))
    _in_flight: set[asyncio.Future] = field(default_factory=set)

    def add_text(self, text: str) -> None:
        if not isinstance(self.backend, InterleavedBackend):
            self._texts.append(text)

    def report(self, results: list[CommandResult]) -> None:
        text = format_results((result, self._described.pop(result.command_id, "")) for result in results)
        if self.config.fixed_steps:
            self._feedback.append(_Feedback(self._sampled_texts + len(self._texts), text))
        else:
            self.add_text(text)
        if self.config.result_frame_wait > 0 or self.config.result_batch_wait > 0:
            self._results_at = self.clock()
            self._fresh_after = self._results_at + (self.media.video_clock.offset_estimate() or 0.0)
            self._results_arrived.set()

    def interrupt(self) -> Awaitable[None]:
        # Revoke synchronously. Only notifying the peer of already published begins can wait.
        self.generation += 1
        self.backend.interrupt()
        self.parser.cancel()
        cancelled = list(self._begun.values())
        self._begun.clear()
        return self._notify_cancelled(cancelled)

    async def _notify_cancelled(self, cancelled: list[dict[str, Any]]) -> None:
        if cancelled:
            await self.emit(cancelled, None)

    def _submit(self, pool: ThreadPoolExecutor, fn: Callable, *args: Any) -> asyncio.Future:
        # Only the waiter can be cancelled. The engine keeps the completion of the actual job until drain.
        job = asyncio.get_running_loop().run_in_executor(pool, fn, *args)
        self._in_flight.add(job)
        job.add_done_callback(self._job_done)
        return asyncio.shield(job)

    def _job_done(self, job: asyncio.Future) -> None:
        self._in_flight.discard(job)
        # A cancelled waiter may never see the worker's exception, even before drain takes its snapshot.
        if isinstance(self.backend, InterleavedBackend) and not job.cancelled() and job.exception() is not None:
            self.failed = True

    async def run(self) -> None:
        delivery = asyncio.create_task(self._deliver())
        try:
            await self._submit(self._inference, self.backend.reset, self.system_prompt)
            await self._run_units()
        except Exception:
            # A close during drain can replace the original exception with cancellation.
            self.failed = True
            raise
        finally:
            self.generation += 1
            delivery.cancel()
            self._inference.shutdown(wait=False, cancel_futures=True)
            self._grounding.shutdown(wait=False, cancel_futures=True)
            drained = asyncio.gather(delivery, *self._in_flight, return_exceptions=True)
            try:
                self.backend.interrupt()
                await asyncio.shield(drained)
            finally:
                # A close can arrive while a failed unit loop is already draining.
                await drained

    async def _run_units(self) -> None:
        if isinstance(self.backend, InterleavedBackend) and (not self.config.fixed_steps or self.publish_offer is None):
            raise ValueError("interleaving requires fixed sampling and a synchronous publisher")
        if self.config.fixed_steps:
            async with asyncio.TaskGroup() as group:
                pending = asyncio.Queue(maxsize=max(1, self.config.max_lag_units))
                sampler = group.create_task(self._sample_steps(pending))
                if isinstance(self.backend, InterleavedBackend):
                    await self._interleave(pending, group)
                    sampler.cancel()
                    return
                index = 0
                while True:
                    step = await pending.get()
                    if step.generation != self.generation:
                        self.skipped_units += 1
                        continue
                    await self._unit(index, step.end, self.clock() - step.end, snapshot=step)
                    index += 1
        unit = self.config.unit_seconds
        end = self.clock()
        index = 0
        while True:
            end += unit
            early = await self._until(end)
            if early:
                end = self.clock()
            behind = self.clock() - end
            if behind > unit * self.config.max_lag_units:
                skipped = int(behind // unit)
                self.skipped_units += skipped
                end += skipped * unit
                behind = self.clock() - end
            if self._stalled():
                continue
            await self._unit(index, end, behind, early)
            index += 1

    @staticmethod
    def _new_screen(frame: VideoFrame, previous):
        rgb = frame.image()
        if rgb.mode != "RGB":
            rgb = rgb.convert("RGB")
        key = rgb.size, rgb.tobytes()
        return (None, previous) if key == previous else (rgb, key)

    async def _interleave(self, pending: asyncio.Queue, group: asyncio.TaskGroup) -> None:
        changed, idle = asyncio.Event(), asyncio.Event()
        source = None
        accepted = 0

        def epoch():
            return self.generation, self.stalled_units

        async def observe():
            nonlocal source, accepted
            previous = key = None
            while True:
                idle.set()
                step = await pending.get()
                idle.clear()
                if step.generation != self.generation:
                    self.skipped_units += 1
                    continue
                boundary = epoch()
                screen = None
                if step.frame is not previous:
                    # The sampler and takeover handler must not wait for RGB conversion or comparison.
                    screen, next_key = await self._submit(self._grounding, self._new_screen, step.frame, key)
                    if boundary != epoch():
                        self.skipped_units += 1
                        continue
                    previous, key = step.frame, next_key
                audio = self._audio_until(step.audio_end)
                reports = tuple(r.text for r in islice(self._feedback, step.feedback_end - self._feedback_start))
                if audio is None and screen is None and not reports:
                    continue
                self.backend.observe(audio if audio is not None else np.empty(0, np.float32), screen, reports)
                for _ in reports:
                    self._feedback.popleft()
                    self._feedback_start += 1
                accepted += 1
                source = step.ref, boundary
                changed.set()

        intake = group.create_task(observe())
        while True:
            await changed.wait()
            changed.clear()
            started = epoch()
            if source[1] != started:
                continue
            consumed, offer = await self._submit(self._inference, self.backend.read)
            # A frozen frame still being compared may be identical. Resolve it before trying a write.
            while offer is not None and started == epoch() and consumed == accepted and (not idle.is_set() or not pending.empty()):
                idle.clear()
                await idle.wait()
            if started != epoch() or consumed != accepted:
                continue
            # Only retire wakeups covered by this read, including for decisions with no offer.
            changed.clear()
            gap = self.media.audio_gap()
            if gap is not None and gap >= self.config.stall_seconds:
                self.backend.interrupt()
            elif offer is not None and self.publish_offer(offer, source[0]) == "computer.finish":
                intake.cancel()
                return

    async def _sample_steps(self, pending: asyncio.Queue) -> None:
        """Freeze all three input boundaries together, even when the previous decode is still running."""
        unit = self.config.unit_seconds
        due = self.clock() + unit
        self._audio_next = self.media.audio.end_index
        while True:
            await asyncio.sleep(max(0.0, due - self.clock()))
            now = self.clock()
            missed = max(0, int((now - due) // unit))
            self.skipped_units += missed
            due += (missed + 1) * unit
            if self._stalled():
                if isinstance(self.backend, InterleavedBackend):
                    self.backend.interrupt()
                while not pending.empty():
                    pending.get_nowait()
                    self.skipped_units += 1
                self._audio_next = self.media.audio.end_index
                continue
            self._snapshot(pending, now)

    def _snapshot(self, pending: asyncio.Queue, now: float) -> None:
        frame = self.media.video.latest()
        if frame is None:
            return
        capture, basis = self.media.stamp(frame)
        ref = FrameRef(capture, frame.width, frame.height, frame.seq, basis)
        texts = []
        if pending.full():
            self.folded_units += pending.qsize()
            while not pending.empty():
                skipped = pending.get_nowait()
                if skipped.generation == self.generation:
                    texts.extend(skipped.texts)
                self.skipped_units += 1
        texts.extend(self._texts)
        self._sampled_texts += len(self._texts)
        self._texts.clear()
        pending.put_nowait(_Snapshot(
            now, frame, ref, self.media.audio.end_index, self.media.audio_received_wall, texts,
            self._sampled_texts - len(texts), self._feedback_start + len(self._feedback), self.generation,
        ))

    def _fixed_inputs(self, step: _Snapshot) -> tuple[list[str], list[int]]:
        # Only context belongs to a discardable snapshot. Older undelivered reports precede its surviving context.
        texts, feedback_positions = [], []
        start = 0
        for report in islice(self._feedback, step.feedback_end - self._feedback_start):
            stop = max(0, report.after_texts - step.text_start)
            texts.extend(step.texts[start:stop])
            feedback_positions.append(len(texts))
            texts.append(report.text)
            start = stop
        texts.extend(step.texts[start:])
        return texts, feedback_positions

    def _stalled(self) -> bool:
        """No audio has come in for `stall_seconds`: the link is down, and anything decided now would act on what the
        screen and the user were before it went down, then reach the Mac late, in a burst, once it is back. The client
        sends audio all the time, so its absence is the signal; the next unit after a stall hears only its own window."""
        gap = self.media.audio_gap()
        if gap is None or gap < self.config.stall_seconds:
            return False
        self.stalled_units += 1
        self._audio_next = None
        return True

    async def _until(self, end: float) -> bool:
        """Sleeps until `end`; True if a frame that answers held command results came in first."""
        while (wait := end - self.clock()) > 0:
            if self._fresh_after is None:
                self._results_arrived.clear()
                try:
                    await asyncio.wait_for(self._results_arrived.wait(), wait)
                except asyncio.TimeoutError:
                    return False
                continue
            if self._holding(self.media.video.latest()) is False:
                return True
            await asyncio.sleep(min(FRESH_POLL_SECONDS, wait))
        return False

    def _holding(self, frame) -> bool | None:
        """None: no results are held. True: they wait for the rest of their batch or a newer frame than `frame`. False: `frame` may answer them."""
        if self._fresh_after is None or not self._texts:
            return None
        waited = self.clock() - self._results_at
        if self._described and waited < self.config.result_batch_wait:
            return True
        if frame is None or waited >= self.config.result_frame_wait:
            return False
        shown = self.media.still.shown_until(frame)
        return shown is not None and shown[0] < self._fresh_after

    async def _unit(self, index: int, end: float, behind: float, early: bool = False, snapshot: _Snapshot | None = None) -> None:
        if snapshot is not None:
            frame, ref = snapshot.frame, snapshot.ref
            audio = self._audio_until(snapshot.audio_end)
            texts, feedback_positions = self._fixed_inputs(snapshot)
        else:
            frame = self.media.video.latest() if early else self.media.video.frame_at(end) or self.media.video.latest()
            if frame is None:
                return
            capture, basis = self.media.stamp(frame)
            ref = FrameRef(capture, frame.width, frame.height, frame.seq, basis)
            audio = self._audio(end)
            texts = []
            if not self._holding(frame):
                texts, self._texts, self._fresh_after = self._texts, [], None
        timing = UnitTiming(index, end, frame.seq, ref.capture_ntp_ms, behind=behind, early=early)
        self.timings.append(timing)
        image = frame.image()
        self._decided_on[end] = (ref, image)
        while len(self._decided_on) > DECIDED_ON_UNITS:
            del self._decided_on[next(iter(self._decided_on))]
        timing.frame_received_wall = frame.received_wall
        timing.latest_audio_received_wall = snapshot.audio_received_wall if snapshot is not None else self.media.audio_received_wall
        timing.audio_samples = 0 if audio is None else len(audio)
        timing.audio_rms = 0.0 if audio is None else float(np.sqrt(np.mean(np.square(audio))))
        if snapshot is None:
            timing.fed = list(texts)
        loop = asyncio.get_running_loop()
        events: asyncio.Queue = asyncio.Queue()
        generation = self.generation

        def work() -> None:
            timing.started_wall = self.clock()
            started = time.perf_counter()
            try:
                for text in texts:
                    self.backend.add_text(text)
                    if snapshot is not None:
                        timing.fed.append(text)
                self.backend.prefill(audio, image, end)
                prefilled = time.perf_counter()
                timing.prefill_ms = (prefilled - started) * 1000
                # Prefill can clear the backend stop flag. Keep the observation but revoke its decode again.
                if generation != self.generation:
                    self.backend.interrupt()
                if isinstance(self.backend, DirectBackend):
                    decision = self.backend.propose()
                    output = () if decision is None else (decision,)
                else:
                    output = self.backend.generate()
                for event in output:
                    loop.call_soon_threadsafe(events.put_nowait, (event, time.perf_counter()))
                timing.generate_ms = (time.perf_counter() - prefilled) * 1000
            except Exception as error:
                timing.failed = True
                loop.call_soon_threadsafe(events.put_nowait, (error, 0.0))
            finally:
                timing.finished_wall = self.clock()
            loop.call_soon_threadsafe(events.put_nowait, (None, 0.0))

        decided = (ref, image)
        started = time.perf_counter()
        worker = self._submit(self._inference, work)
        failed = False
        while True:
            event, at = await events.get()
            if event is None:
                break
            if isinstance(event, Exception):
                log.error("backend failed on unit %d: %r", index, event)
                failed = True
                break
            if generation != self.generation:
                continue
            if isinstance(event, Listening):
                timing.listened = True
                await self._send(self.parser.finish_line(), timing, *decided)
            elif isinstance(event, (DirectCommand, WithdrawInputs)):
                timing.first_text_ms = (at - started) * 1000
                timing.text = event.line
                try:
                    if isinstance(event, DirectCommand):
                        await self._send(self.parser.direct(event.line, ref), timing, *decided, direct=event)
                    elif self.withdraw_inputs is not None:
                        event.sent_count = await self.withdraw_inputs(ref)
                        timing.emitted = event.sent_count
                except Exception:
                    timing.failed = True
                    raise
            elif isinstance(event, Text):
                if timing.first_text_ms is None:
                    timing.first_text_ms = (at - started) * 1000
                timing.text += event.text
                decided = self._decided_on.get(event.basis, decided) if event.basis is not None else (ref, image)
                await self._send(self.parser.feed(event.text, decided[0]), timing, *decided)
            elif isinstance(event, TurnEnd):
                await self._send(self.parser.finish_line(), timing, *decided)
        await worker
        if snapshot is not None:
            # add_text returning transfers ownership, even if prefill or decode is later interrupted.
            for position in feedback_positions:
                if position >= len(timing.fed):
                    break
                self._feedback.popleft()
                self._feedback_start += 1
        if generation == self.generation and self.silent is not None and audio is not None and timing.listened and not timing.text and not failed:
            self.silent()

    async def _send(self, updates: list[dict[str, Any]], timing: UnitTiming, ref: FrameRef, image: Image.Image,
                    *, direct: DirectCommand | None = None) -> None:
        if not updates:
            return
        # Unit timing counts parser output, not channel writes.
        timing.emitted += len(updates)
        timing.ready_ids.extend(u["command_id"] for u in updates if u["op"] == "ready")
        if direct is None:
            self._outbox.put_nowait((self.generation, updates, ref, image))
            return
        if await self.emit(updates, ref) is True:
            ready = updates[-1]
            direct.sent_id = ready["command_id"]
            self.remember_sent(ready)

    def remember_sent(self, ready: dict[str, Any]) -> None:
        self._described[ready["command_id"]] = describe(ready["command"])

    async def _deliver(self) -> None:
        while True:
            generation, updates, ref, image = await self._outbox.get()
            out = []
            for update in updates:
                if generation != self.generation:
                    break
                if update["op"] == "ground":
                    update = await self._ground(update, image)
                    if update is None:
                        continue
                    if generation != self.generation:
                        break
                if update["op"] == "ready" and self.config.track_lead is not None and "at" in update["command"]:
                    update = await self._submit(self._grounding, self._track, update, image)
                out.append(update)
            if not out or generation != self.generation or await self.emit(out, ref) is False:
                continue
            for update in out:
                cid = update["command_id"]
                if update["op"] == "begin":
                    cancel = {"op": "cancelled", "command_id": cid, "command": {"type": update["command_type"]}}
                    if "input_video_capture_ntp_ms" in update:
                        cancel["input_video_capture_ntp_ms"] = update["input_video_capture_ntp_ms"]
                    self._begun[cid] = cancel
                elif update["op"] == "ready":
                    self._begun.pop(cid, None)
                    self.remember_sent(update)

    async def _ground(self, update: dict[str, Any], image: Image.Image) -> dict[str, Any] | None:
        generation = self.generation
        target = update["target"]
        started = time.perf_counter()
        located = None
        if self.grounder is not None:
            try:
                located = await self._submit(self._grounding, self.grounder.locate, image, target)
            except Exception as error:
                log.error("grounding %r failed: %r", target, error)
        self.grounding.append({"command_id": update["command_id"], "target": target, "ms": (time.perf_counter() - started) * 1000, "found": located is not None})
        if generation != self.generation:
            return None
        if located is None:
            self.add_text(f'Command results: {update["command_id"]} {update["command"]["type"].removeprefix("computer.")} "{target}": failed (target not found on the screen)')
            return None
        command = place(update["command"], located.x, located.y)
        placed = {k: v for k, v in update.items() if k not in ("target", "command")}
        return {**placed, "op": "ready", "command": command}

    def _track(self, update: dict[str, Any], image: Image.Image) -> dict[str, Any]:
        decided = update.get("input_video_capture_ntp_ms")
        frames = [f for f in self.media.video.snapshot() if f.capture_unix is not None]
        newer = [f for f in frames if decided is not None and unix_to_ntp_ms(f.capture_unix) > decided][-3:]
        if not newer:
            return update
        started = time.perf_counter()
        x, y = update["command"]["at"]
        ahead = self.clock() + (self.media.video_clock.offset_estimate() or 0.0) - newer[-1].capture_unix + self.config.track_lead
        point = aim(np.asarray(image), [(f.ndarray(), f.capture_unix) for f in newer], x, y, ahead)
        record = {"command_id": update["command_id"], "at": [x, y], "frames": len(newer), "ahead": ahead, "ms": (time.perf_counter() - started) * 1000}
        self.tracked.append(record)
        if point is None:
            return update
        width, height = image.size
        moved = [min(max(round(point[0]), 0), width - 1), min(max(round(point[1]), 0), height - 1)]
        record["to"] = moved
        return {**update, "command": {**update["command"], "at": moved}}

    def _audio_until(self, end_index: int) -> np.ndarray | None:
        start = self._audio_next
        assert start is not None and start <= end_index
        chunk = self.media.audio.read(start, end_index)
        self._audio_next = end_index
        self.overwritten_samples += (chunk.start_index if chunk else end_index) - start
        return chunk.float32() if chunk else None

    def _audio(self, end: float) -> np.ndarray | None:
        ring = self.media.audio
        if self._audio_next is None:
            chunk = ring.window(end - self.config.unit_seconds, end)
        else:
            chunk = ring.since(max(self._audio_next, ring.start_index))
        if chunk is None:
            return None
        self._audio_next = chunk.end_index
        return chunk.float32()
