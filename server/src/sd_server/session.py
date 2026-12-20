import asyncio
import json
import logging
import time
from collections.abc import Callable, KeysView
from dataclasses import dataclass, field
from typing import Any

from aiortc import RTCConfiguration, RTCPeerConnection, RTCSessionDescription, rtcsctptransport
from aiortc.exceptions import InvalidStateError

from . import protocol
from .media import MediaConfig, MediaIngest
from .protocol import ClientEventError, CommandResult
from .engine import Engine, EngineConfig
from .grounding.base import Grounder
from .model.backend import DirectBackend, InterleavedBackend, Offer, StreamingBackend
from .model.commandlang import FrameRef
from .script import Step

log = logging.getLogger("sd_server")

SCTP_RTO_INITIAL = 0.5
SCTP_RTO_MIN = 0.4


def quick_data_channel_retransmission() -> None:
    """aiortc keeps RFC 4960's retransmission timer: a lost message waits at least 1 s, 3 s before the first round trip
    is measured, when nothing is sent after it to trigger a fast retransmission, which is how commands usually go. The
    Mac's side of the channel is libwebrtc's dcsctp, whose bounds are taken here: initial 500 ms, floor 400 ms, which
    must stay above the peer's delayed acknowledgement of up to 200 ms. Above the floor the timer follows the measured
    round trip (smoothed round trip plus four times its variation)."""
    rtcsctptransport.SCTP_RTO_INITIAL = SCTP_RTO_INITIAL
    rtcsctptransport.SCTP_RTO_MIN = SCTP_RTO_MIN


quick_data_channel_retransmission()


@dataclass
class SessionLog:
    sent: list[dict[str, Any]] = field(default_factory=list)
    received: list[dict[str, Any]] = field(default_factory=list)
    rejected: list[dict[str, Any]] = field(default_factory=list)
    results: list[CommandResult] = field(default_factory=list)
    text_appends: list[str] = field(default_factory=list)
    audio_clears: int = 0
    media_frames: dict[str, int] = field(default_factory=lambda: {"video": 0, "audio": 0})
    command_frames: list[dict[str, Any]] = field(default_factory=list)
    context: str | None = None
    sink: Callable[[str, dict[str, Any]], None] | None = None
    sent_record_failed: bool = False

    def record(self, kind: str, payload: dict[str, Any]) -> None:
        if self.sink:
            self.sink(kind, payload)


@dataclass
class _Issued:
    generation: int
    kind: str
    withdrawal_batch: int | None = None


class Session:
    def __init__(
        self,
        session_id: str,
        script: list[Step] | None = None,
        *,
        backend: StreamingBackend | InterleavedBackend | None = None,
        grounder: Grounder | None = None,
        system_prompt: str = "",
        engine: EngineConfig = EngineConfig(),
        clock: Callable[[], float] = time.time,
        max_pending: int = protocol.MAX_PENDING_RESULTS,
        results_timeout: float = 5.0,
        media: MediaConfig = MediaConfig(),
        on_close: Callable[[], None] | None = None,
    ):
        self.id = session_id
        self.log = SessionLog()
        self._closing: asyncio.Task | None = None
        self.closed = asyncio.Event()
        self.negotiated = False
        self.opened = asyncio.Event()
        self.script_finished = asyncio.Event()
        self._script = script or []
        self._backend = backend
        self._grounder = grounder
        self._system_prompt = system_prompt
        self._engine_config = engine
        self.engine: Engine | None = None
        self._clock = clock
        self._max_pending = max_pending
        self.media = MediaIngest(media, wall=clock)
        self.log.media_frames = self.media.frames_decoded
        self._results_timeout = results_timeout
        self._on_close = on_close
        self._created = time.monotonic()
        self._pc = RTCPeerConnection(RTCConfiguration(iceServers=[]))
        self._channel = self._pc.createDataChannel(
            "", ordered=True, negotiated=True, id=protocol.DATA_CHANNEL_ID
        )
        self._tasks: set[asyncio.Task] = set()
        self._issued: dict[str, _Issued] = {}
        self._script_generation = 0
        self._pending_changed = asyncio.Event()
        self._seen_event_ids: set[str] = set()
        self._event_count = 0
        self._batch_seq = 0
        self._last_sent = time.monotonic()
        self._last_press: str | None = None
        self._last_press_answered: float | None = None
        self._settles: set[str] = set()
        self._channel.on("open", self._on_open)
        self._channel.on("message", self._on_message)
        self._pc.on("track", self._on_track)
        self._pc.on("connectionstatechange", self._on_connection_state)

    def silent_for(self) -> float:
        """Seconds since audio last arrived, or since the session was created if none has."""
        gap = self.media.audio_gap()
        return time.monotonic() - self._created if gap is None else gap

    async def accept(self, offer_sdp: str) -> str | None:
        try:
            answer = await asyncio.shield(self._spawn(self.negotiate(offer_sdp)))
        except asyncio.CancelledError:
            if self.closing and not asyncio.current_task().cancelling():
                return None
            raise
        self.negotiated = True
        return answer

    async def negotiate(self, offer_sdp: str) -> str:
        await self._pc.setRemoteDescription(RTCSessionDescription(sdp=offer_sdp, type="offer"))
        await self._pc.setLocalDescription(await self._pc.createAnswer())
        return self._pc.localDescription.sdp

    @property
    def closing(self) -> bool:
        return self._closing is not None

    async def close(self, reason: str | None = None) -> None:
        self._start_close(reason)
        # A session task can request closure, but cannot join its own drain.
        if asyncio.current_task() not in self._tasks:
            await asyncio.shield(self._closing)

    def _start_close(self, reason: str | None = None) -> None:
        if self.closing:
            return
        tasks = list(self._tasks)
        self._closing = asyncio.create_task(self._drain(tasks))
        self._pending_changed.set()
        self.media.stop()
        for task in tasks:
            task.cancel()
        if reason:
            self._send(protocol.closed_event(reason))

    async def _drain(self, tasks: list[asyncio.Task]) -> None:
        try:
            await self._pc.close()
        finally:
            await asyncio.gather(*tasks, return_exceptions=True)
            if self._on_close:
                self._on_close()
            self.closed.set()

    def _spawn(self, coroutine) -> asyncio.Task:
        task = asyncio.ensure_future(coroutine)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    @property
    def _direct(self) -> bool:
        return self.engine is not None and isinstance(self.engine.backend, (DirectBackend, InterleavedBackend))

    def _send(self, event: dict[str, Any]) -> bool:
        if not self._write(event):
            return False
        self._record_sent(self.log.sent[-1])
        return True

    def _write(self, event: dict[str, Any]) -> bool:
        if (self.closing and event["type"] != "closed") or self._channel.readyState != "open":
            return False
        event = {"event_id": f"event_{self._event_count + 1}", **event}
        encoded = protocol.encode_event(event)
        try:
            self._channel.send(encoded)
        except (InvalidStateError, ConnectionError) as error:
            if isinstance(self._backend, InterleavedBackend) and event["type"] == "computer.commands":
                if isinstance(error, InvalidStateError):
                    return False
                raise
            if event["type"] != "computer.commands" or not self._direct:
                raise
            log.exception("session %s: could not send %s", self.id, event["type"])
            return False
        self._event_count += 1
        self._last_sent = time.monotonic()
        self.log.sent.append(event)
        return True

    def _record_sent(self, event: dict[str, Any]) -> None:
        try:
            self.log.record("sent", event)
        except Exception:
            self.log.sent_record_failed = True
            if event["type"] != "computer.commands" or not self._direct:
                raise
            log.exception("session %s: could not record sent %s", self.id, event["type"])

    def expect_open(self, seconds: float) -> None:
        """Closes the session unless its data channel opens within `seconds`. aiortc's ICE, on the answering side, waits
        for the client's checks without any limit, so a client that posts an offer and never gets through (UDP blocked,
        gone, reconnecting elsewhere) would otherwise keep its session and its UDP port for good."""

        async def deadline() -> None:
            try:
                await asyncio.wait_for(self.opened.wait(), seconds)
            except asyncio.TimeoutError:
                log.warning("session %s: not connected within %.0f s, closed", self.id, seconds)
                await self.close("not_connected")

        self._spawn(deadline())

    def _on_open(self) -> None:
        if self.closing or self.opened.is_set():
            return
        self.opened.set()
        self._spawn(self._run_engine() if self._backend else self._run_script())

    def _on_connection_state(self) -> None:
        if self._pc.connectionState in ("failed", "closed"):
            self._start_close()

    def _on_track(self, track) -> None:
        if not self.closing:
            self.media.attach(self._pc, track)

    async def _run_script(self) -> None:
        self._send(protocol.session_created(self.id))
        await self.media.wait_ready()
        for step in self._script:
            if step.delay:
                await asyncio.sleep(step.delay)
            await self._emit(step.event)
        try:
            await asyncio.wait_for(self._all_answered(), self._results_timeout)
        except asyncio.TimeoutError:
            log.warning("session %s: %d commands never answered", self.id, len(self._pending))
        self.script_finished.set()

    async def _run_engine(self) -> None:
        self._send(protocol.session_created(self.id))
        await self.media.wait_ready()
        self.engine = Engine(
            self._backend, self.media, self._emit_updates, self._system_prompt, self._engine_config, self._grounder, clock=self._clock,
            silent=self._model_silent, withdraw_inputs=self._withdraw_inputs, publish_offer=self._publish_offer,
        )
        if self.log.context:
            self.engine.add_text(f"User context: {self.log.context}")
        for text in self.log.text_appends:
            self.engine.add_text(text)
        try:
            await self.engine.run()
        except Exception:
            if not isinstance(self._backend, InterleavedBackend):
                raise
            log.exception("session %s: interleaved inference stopped", self.id)

    def _model_silent(self) -> None:
        if time.monotonic() - self._last_sent >= protocol.SILENCE_RECEIPT_SECONDS:
            self._send(protocol.audio_accepted_event())

    @property
    def _pending(self) -> KeysView[str]:
        return self._issued.keys()

    @property
    def _generation(self) -> int:
        return self.engine.generation if self.engine else self._script_generation

    def _interrupt(self) -> None:
        if self.engine:
            notify_peer = self.engine.interrupt()
            self._spawn(notify_peer)
        else:
            self._script_generation += 1
        self._pending_changed.set()

    async def _all_answered(self) -> None:
        while self._pending:
            self._pending_changed.clear()
            await self._pending_changed.wait()

    async def _emit(self, event: dict[str, Any]) -> None:
        if event["type"] != "computer.commands":
            self._send(event)
            return
        # The capture time names the frame the command is decided from, on the Mac's clock. A script has no
        # frame of its own, so it takes the newest. Swift reads a missing field as unknown and does not gate on it.
        frame = self.media.video.latest()
        capture, basis = self.media.stamp(frame) if frame else (None, None)
        updates = [{**u, "input_video_capture_ntp_ms": capture} if capture is not None else dict(u) for u in event["updates"]]
        await self._emit_updates(updates, FrameRef(capture, frame.width, frame.height, frame.seq, basis) if frame else None)

    def _settle_focus(self, updates: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out = []
        last_press, answered = self._last_press, self._last_press_answered
        settles = len(self._settles)
        for update in updates:
            kind = update["command"]["type"] if update["op"] == "ready" else None
            if kind is None or kind in protocol.DRAWING_COMMANDS:
                out.append(update)
                continue
            if kind in protocol.KEYBOARD_COMMANDS and last_press is not None:
                waited = 0.0 if answered is None else (time.monotonic() - answered) * 1000
                if waited < protocol.FOCUS_SETTLE_MS:
                    settles += 1
                    sleep = {"op": "ready", "command_id": f"settle_{settles}", "command": {"type": "computer.sleep", "ms": float(round(protocol.FOCUS_SETTLE_MS - waited))}}
                    if "input_video_capture_ntp_ms" in update:
                        sleep["input_video_capture_ntp_ms"] = update["input_video_capture_ntp_ms"]
                    out.append(sleep)
            last_press = update["command_id"] if kind in protocol.POINTER_PRESS_COMMANDS else None
            answered = None
            out.append(update)
        return out

    async def _withdraw_inputs(self, ref: FrameRef) -> int:
        # Changing generations revokes proposals, not inputs already queued on the peer.
        updates = [{"op": "cancelled", "command_id": cid} for cid, entry in self._issued.items()
                   if entry.kind in protocol.WITHDRAWABLE_INPUTS and entry.withdrawal_batch is None]
        if not updates or not await self._emit_updates(updates, ref):
            return 0
        return len(updates)

    def _limit_exceeded(self) -> None:
        self._send(protocol.error_event("Too many desktop commands are awaiting results.", code="limit_exceeded"))

    def _publish_offer(self, offer: Offer, ref: FrameRef) -> str | None:
        generation = self._generation
        outcome = None

        def try_write(line: str) -> bool:
            nonlocal outcome
            updates = self.engine.parser.direct(line, ref)
            if not updates:
                return False
            sent = self._try_emit_updates(updates, ref, generation, self._write)
            if sent is None:
                outcome = "limit_exceeded"
                return False
            if sent:
                ready = updates[-1]
                self.engine.remember_sent(ready)
                outcome = ready["command"]["type"]
            return sent

        # A recording sink can re-enter the session. Invoke it only after the offer has recorded intent.
        if offer(try_write):
            self._record_sent(self.log.sent[-1])
        elif outcome == "limit_exceeded":
            self._limit_exceeded()
        return outcome

    async def _emit_updates(self, updates: list[dict[str, Any]], ref: FrameRef | None) -> bool:
        generation = self._generation
        warned = False
        while (sent := self._try_emit_updates(updates, ref, generation, self._send)) is None:
            if not warned:
                self._limit_exceeded()
                warned = True
            if self._direct:
                return False
            self._pending_changed.clear()
            await self._pending_changed.wait()
        return sent

    def _try_emit_updates(self, updates, ref, generation, send) -> bool | None:
        """None means no capacity. Never suspend between generation check, write and receipt registration."""
        if self.closing or generation != self._generation:
            return False
        planned = self._settle_focus(updates)
        issued = {u["command_id"] for u in planned if u["op"] == "ready"}
        if len(self._pending | issued) > self._max_pending:
            return None
        if not send({"type": "computer.commands", "batch_seq": self._batch_seq + 1, "updates": planned}):
            return False
        self._batch_seq += 1
        self._settles.update(issued.difference(u["command_id"] for u in updates))
        for u in planned:
            cid = u["command_id"]
            if u["op"] == "ready":
                kind = u["command"]["type"]
                self._issued[cid] = _Issued(generation, kind)
                if kind not in protocol.DRAWING_COMMANDS:
                    self._last_press = cid if kind in protocol.POINTER_PRESS_COMMANDS else None
                    self._last_press_answered = None
            elif u["op"] == "cancelled" and cid in self._issued:
                self._issued[cid].withdrawal_batch = self._batch_seq
            self.log.command_frames.append({
                "command_id": cid, "op": u["op"], "batch_seq": self._batch_seq,
                "frame_seq": ref.seq if ref else None,
                "capture_ntp_ms": u.get("input_video_capture_ntp_ms"),
                "capture_basis": ref.basis if ref else None,
            })
        return True

    def _on_message(self, raw: str | bytes) -> None:
        if self.closing:
            return
        try:
            message = protocol.parse_client_message(raw, self._seen_event_ids)
        except ClientEventError as error:
            self._reject(raw, error)
            return
        try:
            self._handle(message)
        except ClientEventError as error:
            self._reject(raw, error)
            return
        self.log.received.append(message)
        self.log.record("received", message)

    def _reject(self, raw: str | bytes, error: ClientEventError) -> None:
        text = raw if isinstance(raw, str) else raw.decode(errors="replace")
        entry = {"raw": text, "code": error.code, "client_event_id": error.client_event_id}
        self.log.rejected.append(entry)
        self.log.record("rejected", entry)
        self._send(error.event())

    def _handle(self, message: dict[str, Any]) -> None:
        kind, event_id = message.get("type"), message["event_id"]
        if kind == "computer.command.results":
            results = protocol.parse_command_results(message)
            ids = [r.command_id for r in results]
            if len(set(ids)) != len(ids) or not set(ids) <= self._pending:
                raise ClientEventError(
                    "Every result must answer a distinct command still awaiting one.",
                    code="unknown_command", client_event_id=event_id,
                )
            self.log.results.extend(results)
            interrupt = False
            for result in results:
                entry = self._issued.pop(result.command_id)
                if entry.generation == self._generation and (
                    (result.status == "interrupted" and result.code != "cancelled")
                    or (result.status == "skipped" and result.code == "user_input")
                ):
                    interrupt = True
                if result.command_id == self._last_press:
                    if result.status == "succeeded":
                        self._last_press_answered = time.monotonic()
                    else:
                        self._last_press = None
            if self.engine:
                reported = [r for r in results if r.command_id not in self._settles]
                if reported:
                    self.engine.report(reported)
            if interrupt:
                self._interrupt()
            else:
                self._pending_changed.set()
        elif kind == "input.text.append":
            text = message.get("text")
            if not isinstance(text, str) or not text:
                raise ClientEventError("Expected non-empty text.", client_event_id=event_id)
            self.log.text_appends.append(text)
            if self.engine:
                self.engine.add_text(text)
            self._send(protocol.accepted_event(event_id))
        elif kind == "audio_clear":
            self.log.audio_clears += 1
            self._interrupt()
        else:
            raise ClientEventError("Expected a valid computer-profile event.", client_event_id=event_id)


def dumps_record(session_id: str, kind: str, payload: dict[str, Any], clock: Callable[[], float]) -> str:
    return json.dumps({"t": clock(), "session": session_id, "kind": kind, "payload": payload}, ensure_ascii=False)
