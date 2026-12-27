"""The model in real time: the calls of stream.Engine, for one or more sessions at once.

It runs on SGLang-Omni 0.3.0. realtime_stages.py has the parts that work inside it.
"""

import asyncio
import atexit
import re
from collections.abc import Callable, Coroutine, Iterable, Iterator, Sequence
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from queue import SimpleQueue
from threading import Thread
from typing import Any

import numpy as np
from PIL import Image

from .format import PROMPT, Action, Codec, ContextFull, History, Result, Settings, Span, Status, Writer, action_from_json
from .stream import Step

SAMPLE_RATE = 16_000


class Feed:
    """Goes between a Writer and an engine that works one token at a time and can't take one back within a unit.

    The engine goes on from what take returns, and stops as soon as the Writer is done.
    """

    def __init__(self, writer: Writer):
        self.writer = writer
        self.picked: list[int] = []
        self.fed: list[int] = []
        self.odds: list[Any] = []

    def take(self, token: int) -> int:
        self.picked.append(token)
        self.writer.add(token)
        ids, count = self.writer.ids, len(self.fed)
        self.fed.append(ids[count] if self.writer.done and ids[:count] == self.fed else token)
        return self.fed[-1]

    @property
    def stays(self) -> bool:
        """Whether the engine can keep what it was fed. If not, it has to drop all of it."""
        return self.writer.ids[:len(self.fed)] == self.fed


def unread(spans: Iterable[Span], count: int) -> Iterator[Span]:
    """What an engine still has to read if it has the first count tokens in its memory."""
    for span in spans:
        if count < len(span.ids):
            yield replace(span, ids=span.ids[count:]) if count else span
        count = max(0, count - len(span.ids))


def drop_oldest(history: History, count: int) -> None:
    """Takes whole units out of a history. What comes before the first unit stays."""
    marks = [k for k, span in enumerate(history.spans) if span.part == "unit"]
    del history.spans[marks[0]:marks[2 * count]]


@dataclass(frozen=True)
class Sampling:
    """Draws tokens at random, others in each session. Of each number of a point on the screen, only the first `digits` digits are drawn. The rest is the model's first choice."""

    temperature: float = 1.0
    digits: int = 0


def is_drawn(text: str, digits: int) -> bool:
    """Whether the token after this text is drawn. In a point on the screen, as after '{"CLICK":[512,30', only the first digits of each number are."""
    number = re.search(r"\[(?:\d*,)*(\d*)$", text)
    return number is None or len(number[1]) < digits


@dataclass(eq=False)
class _Session:
    identity: Any
    units: int = 0
    unsent: Result | None = None
    events: SimpleQueue = field(default_factory=SimpleQueue)


class Service:
    """The running model. Making one takes 30 to 50 seconds.

    window is for the base model, which was trained with short histories: once a history is longer than the first number of tokens,
    its oldest units go until it is no longer than the second. Without a window a history loses its old screens once the context is full.
    """

    def __init__(self, weights: str | Path, checkpoint: Path | None = None, sessions: int = 1, window: tuple[int, int] | None = None):
        from sglang_omni.client.client import Client
        from sglang_omni.pipeline.mp_runner import MultiProcessPipelineRunner
        from sglang_omni.utils.gpu_compat import apply_gpu_compat_env_defaults
        from transformers import AutoTokenizer

        from .realtime_stages import pipeline

        settings = Settings.load(checkpoint) if checkpoint else Settings()
        self.codec = Codec(AutoTokenizer.from_pretrained(weights, trust_remote_code=True), settings)
        self.tiles = max(1, settings.max_views - 1)
        self._sessions: set[_Session] = set()
        self._loop = asyncio.new_event_loop()
        Thread(target=self._loop.run_forever, daemon=True).start()
        apply_gpu_compat_env_defaults()
        self._runner = MultiProcessPipelineRunner(pipeline(weights, settings, checkpoint and checkpoint / "adapter", sessions, window))
        atexit.register(self.close)
        self._run(self._runner.start(timeout=600))
        self._client = Client(self._runner.coordinator)
        self._watching = asyncio.run_coroutine_threadsafe(self._watch(), self._loop)
        self._warm_up()

    def _warm_up(self) -> None:
        engine = Engine(self)
        engine.start()
        for size in ((1920, 1080), (1280, 720)):
            for screen in (Image.new("RGB", size), None):
                engine.step(np.zeros(SAMPLE_RATE, np.float32), screen)
        engine.stop()

    def _run(self, work: Coroutine) -> Any:
        return asyncio.run_coroutine_threadsafe(work, self._loop).result()

    async def _watch(self) -> None:
        try:
            await self._runner.wait_failed()
        except Exception as error:
            for session in self._sessions:
                session.events.put(error)

    async def _listen(self, session: _Session) -> None:
        try:
            async for output in self._client.session_outputs(session.identity):
                session.events.put((output.input_seq, output.payload))
        except Exception as error:
            session.events.put(error)

    def open(self, prompt: str, sampling: Sampling | None) -> _Session:
        from sglang_omni.proto import OmniRequest
        from sglang_omni.proto.session import SessionLimits

        request = OmniRequest(inputs=None, params={"prompt": prompt, "tiles": self.tiles, "sampling": sampling and asdict(sampling)})
        limits = SessionLimits(max_chunk_bytes=1 << 26, max_pending_bytes=1 << 28, idle_timeout_s=3600)
        session = _Session(self._run(self._client.open_session(request, limits=limits)))
        self._sessions.add(session)
        asyncio.run_coroutine_threadsafe(self._listen(session), self._loop)
        return session

    def append(self, session: _Session, unit: dict[str, Any]) -> None:
        from sglang_omni.proto.session import TimedChunk

        chunk = TimedChunk("audio", 1000 * session.units, 1000, session.units, unit)
        self._run(self._client.append_session(session.identity, chunk))
        session.units += 1

    def end(self, session: _Session) -> None:
        self._sessions.discard(session)
        self._run(self._client.close_session(session.identity))

    def close(self) -> None:
        atexit.unregister(self.close)
        self._watching.cancel()
        for session in [*self._sessions]:
            self.end(session)
        self._run(self._runner.stop())
        self._loop.call_soon_threadsafe(self._loop.stop)


class Engine:
    """One session at a time. Several engines can share a service, each in a thread of its own."""

    def __init__(self, service: Service):
        self.service, self.codec = service, service.codec
        self._session: _Session | None = None

    def start(self, prompt: str = PROMPT, sampling: Sampling | None = None) -> None:
        self.stop()
        self._session = self.service.open(prompt, sampling)

    def stop(self) -> None:
        if self._session:
            self.service.end(self._session)
            self._session = None

    def step(self, sound: np.ndarray, screen: Image.Image | None = None, result: Result | None = None,
             send: Callable[[Action], bool] = lambda action: True, only_listen: bool = False, given: Sequence[int] = ()) -> Step:
        """send gets an action as soon as it is complete, while the model goes on. With only_listen the model can't do anything.

        If it says that the action didn't leave, the action stays in the history and the next unit has the result "skipped".
        The model writes the tokens `given` first, whatever it would choose, and then goes on by itself. With the ids of an earlier Step, it has the same history as then.
        """
        session = self._session
        if session is None:
            raise RuntimeError("start a session first")
        result, session.unsent = result or session.unsent, None
        unit = session.units
        self.service.append(session, {
            "pcm": np.clip(np.rint(sound * 32768), -32768, 32767).astype("<i2").tobytes(),
            "images": [{"size": screen.size, "pixels": screen.convert("RGB").tobytes()}] if screen else [],
            "result": result and asdict(result),
            "only_listen": only_listen,
            "given": [*given],
        })
        while True:
            event = session.events.get()
            if isinstance(event, Exception):
                raise RuntimeError("the session has failed") from event
            number, told = event
            if number < unit:
                continue
            if told is None:
                raise ContextFull("the context is full")
            if "action" not in told:
                break
            action = action_from_json(told["action"])
            if not send(action) and not isinstance(action, Status):
                session.unsent = Result("skipped", "not_sent")
        picked = told["picked"]
        return Step(self.codec.read_reply(self.codec.split(told["ids"])), self.codec.text(picked), told["problem"], tuple(told["odds"]), tuple(picked))


def load(weights: str | Path, checkpoint: Path | None = None) -> Engine:
    """checkpoint is what training exports: format.json and adapter/, with a LoRA and perhaps a resampler. Without it the base model runs untrained."""
    return Engine(Service(weights, checkpoint))
