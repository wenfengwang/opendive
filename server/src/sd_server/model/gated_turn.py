"""A turn-based multimodal model behind `StreamingBackend` whose turn-taking is a pluggable `TurnPolicy`.

Like `TurnBackend` it keeps the latest frame and the audio since the speaker started and calls `respond` once per
request, but when to call and when the answer may act is the policy's decision (see `turn_policy`).
A draft runs on its own thread so that it never blocks a unit. Its lines whose verb is not in `early_verbs` (by
default everything but `say`) are held until the policy commits and are then released in order, as `Text` whose
`basis` is the `t` of the frame the draft was started from. New speech before the commit closes the draft's stream,
which aborts the request, and drops what it held.
`respond` has the signature of `TurnBackend`'s and may block; closing its generator must cancel the request.
An optional `judge(audio) -> bool` (True: the sentence is complete) runs beside each draft and its answer reaches the policy as `Draft.judged`.
An optional `stop` (see `stop_policy`) is asked before each follow-up call that answers command results, may end the turn or reword the results text, and vets the answer, which for that reason is released whole.
An optional `warm(system, frame, history)` is called once when speech starts so that the server has prefilled everything a draft will share by the time it is needed.
"""

import threading
import time
from collections.abc import Callable, Iterable, Iterator
from queue import Empty, Queue

import numpy as np
from PIL import Image

from .backend import BackendEvent, Listening, Text, TurnEnd
from .stop_policy import Followup, StopPolicy, frame_change
from .turn import INTERRUPTED, Respond
from .turn_policy import Draft, Heard, TurnPolicy, Verdict, silence

END = object()


class Router:
    """Reads a draft's text line by line: the first line gives the verdict, then each line goes out now or is held by its verb."""

    def __init__(self, early: frozenset[str]):
        self.early = early
        self.verdict: Verdict = "pending"
        self.committed = False
        self.out: list[str] = []
        self.held: list[str] = []
        self._line = ""
        self._verb: str | None = None

    def feed(self, text: str) -> None:
        for char in text:
            if self.verdict in ("unfinished", "none"):
                return
            if self._verb is None:
                self._line += char
                if char.isspace() and self._line.strip():
                    self._know(self._line.split()[0].lower(), char)
            else:
                self._route(char)
                if char == "\n":
                    self._verb = None

    def end(self) -> None:
        word = self._line.strip().lower()
        if self.verdict == "pending" and not word:
            self.verdict = "none"
        elif self._verb is None and word and self.verdict in ("pending", "complete"):
            self._know(word.split()[0], "")

    def commit(self) -> None:
        self.committed = True
        self.out += self.held
        self.held.clear()

    def take(self) -> str:
        text, self.out = "".join(self.out), []
        return text

    def _know(self, verb: str, char: str) -> None:
        if self.verdict == "pending":
            if verb == "wait" and char != " ":
                self.verdict = "unfinished"
                return
            if verb == "none":
                self.verdict = "none"
                return
            self.verdict = "complete"
        self._verb = verb
        line, self._line = self._line, ""
        for item in line:
            self._route(item)
        if char == "\n":
            self._verb = None

    def _route(self, char: str) -> None:
        (self.out if self.committed or self._verb in self.early else self.held).append(char)


class _Draft:
    def __init__(self, respond: Respond, args: tuple, basis: float, early: frozenset[str], texts: list[str], judge: Callable[[np.ndarray], bool] | None):
        self.basis = basis
        self.texts = texts
        self.router = Router(early)
        self.pieces: Queue = Queue()
        self.cancelled = threading.Event()
        self.started = time.perf_counter()
        self.ended: float | None = None
        self.first_piece_ms: float | None = None
        self.finished = False
        self.reply = ""
        self.judged: str | None = None if judge is None else "pending"
        self.judge_ms: float | None = None
        self.judge_error: Exception | None = None
        self.frame: Image.Image | None = None
        self.judged_event = threading.Event()
        threading.Thread(target=self._run, args=(respond, args), daemon=True).start()
        if judge is not None:
            threading.Thread(target=self._judge, args=(judge, args[2]), daemon=True).start()

    def _judge(self, judge: Callable[[np.ndarray], bool], audio: np.ndarray) -> None:
        started = time.perf_counter()
        try:
            self.judged = "complete" if judge(audio) else "unfinished"
        except Exception as error:
            self.judge_error = error
            self.judged = "complete"
        self.judge_ms = (time.perf_counter() - started) * 1000
        self.judged_event.set()

    def _run(self, respond: Respond, args: tuple) -> None:
        stream = iter(respond(*args))
        try:
            for piece in stream:
                if self.cancelled.is_set():
                    break
                if self.first_piece_ms is None:
                    self.first_piece_ms = (time.perf_counter() - self.started) * 1000
                self.pieces.put(piece)
        except Exception as error:
            self.pieces.put(error)
        finally:
            close = getattr(stream, "close", None)
            if close:
                close()
            self.ended = time.perf_counter()
            self.pieces.put(END)

    def pump(self, timeout: float = 0.0) -> bool:
        """Moves one queued piece into the router, waiting up to `timeout` seconds. False if there was none."""
        try:
            piece = self.pieces.get(timeout=timeout) if timeout > 0 else self.pieces.get_nowait()
        except Empty:
            return False
        if piece is END:
            self.finished = True
            self.router.end()
        elif isinstance(piece, Exception):
            self.finished = True
            raise piece
        else:
            self.reply += piece
            self.router.feed(piece)
        return True

    def drain(self) -> None:
        while self.pump():
            pass

    def view(self) -> Draft:
        return Draft(self.router.verdict, self.judged, time.perf_counter() - self.started)

    def wall_ms(self) -> float:
        return ((self.ended or time.perf_counter()) - self.started) * 1000


class GatedTurnBackend:
    def __init__(self, respond: Respond, policy: TurnPolicy, *, speech_rms: float = 0.01, max_audio_seconds: float = 30.0, history_turns: int = 3,
                 give_up_seconds: float = 8.0, early_verbs: Iterable[str] = ("say",), verdict_wait: float = 0.3,
                 judge: Callable[[np.ndarray], bool] | None = None, settle: bool = True, warm: Callable[[str, Image.Image | None, list[dict]], None] | None = None,
                 stop: StopPolicy | None = None, max_wait_units: int = 4, settled_change: float = 0.0008):
        self.respond = respond
        self.policy = policy
        self.speech_rms = speech_rms
        self.max_samples = int(max_audio_seconds * 16000)
        self.history_turns = history_turns
        self.give_up_seconds = give_up_seconds
        self.early_verbs = frozenset(early_verbs)
        self.verdict_wait = verdict_wait
        self.judge = judge
        self.settle = settle
        self.warm = warm
        self.stop = stop
        self.max_wait_units = max_wait_units
        self.settled_change = settled_change
        self.trace: list[dict] = []
        self.prompt = ""
        self._history: list[dict] = []
        self._texts: list[str] = []
        self._audio: list[np.ndarray] = []
        self._frame: Image.Image | None = None
        self._frame_t = 0.0
        self._speaking = False
        self._silent_seconds = 0.0
        self._last_loud = 0.0
        self._interrupted = False
        self._stop = threading.Event()
        self._draft: _Draft | None = None
        self._request: np.ndarray | None = None
        self._call_frame: Image.Image | None = None
        self._replies: list[str] = []
        self._unit_settled = True
        self._waits = 0

    def reset(self, system_prompt: str) -> None:
        self._drop_draft("reset")
        self.prompt = system_prompt
        self._texts.clear()
        self._audio.clear()
        self._history.clear()
        self.trace.clear()
        self.policy.reset()
        if self.stop is not None:
            self.stop.reset()
        self._request, self._call_frame, self._replies, self._unit_settled, self._waits = None, None, [], True, 0
        self._speaking = False
        self._silent_seconds = 0.0
        self._interrupted = False
        self._stop.clear()

    def add_text(self, text: str) -> None:
        self._texts.append(text)

    def prefill(self, audio: np.ndarray | None, frame: Image.Image | None, t: float) -> None:
        if frame is not None:
            if self.stop is not None and self._frame is not None:
                self._unit_settled = frame_change(self._frame, frame) < self.settled_change
            self._frame, self._frame_t = frame, t
        if audio is None or not len(audio):
            return
        if float(np.sqrt(np.mean(np.square(audio)))) >= self.speech_rms:
            if not self._speaking and self.warm is not None:
                threading.Thread(target=self._warm, args=(self._frame, list(self._history)), daemon=True).start()
            self._drop_draft("speech resumed")
            self._speaking = True
            self._silent_seconds, self._last_loud = 0.0, t
            self._audio.append(audio)
        elif self._speaking:
            self._silent_seconds = silence(self._last_loud, t)
            self._audio.append(audio)
            if self._silent_seconds >= self.give_up_seconds:
                self._drop_draft("gave up")
                self._audio, self._speaking = [], False

    def _warm(self, frame: Image.Image | None, history: list[dict]) -> None:
        started = time.perf_counter()
        try:
            self.warm(self.prompt, frame, history)
        except Exception:
            pass
        self.trace.append({"kind": "warm", "wall_ms": (time.perf_counter() - started) * 1000})

    def interrupt(self) -> None:
        self._interrupted = True
        self._stop.set()
        draft = self._draft
        if draft is not None:
            draft.cancelled.set()

    def generate(self) -> Iterator[BackendEvent]:
        self._stop.clear()
        if self._interrupted and self._draft is not None:
            self._drop_draft("interrupted")
        settled = bool(self._history) and self._history[-1]["reply"].split()[-1:] in (["finish"], ["none"], [])
        if not self._speaking:
            if self._texts and not settled:
                yield from self._follow()
            else:
                yield Listening()
            return
        audio = np.concatenate(self._audio)[-self.max_samples:]
        heard = Heard(audio, self._silent_seconds)
        draft = self._draft
        plan = self.policy.decide(heard, draft.view() if draft else None)
        if plan.speculate and draft is None:
            draft = self._start_draft(audio)
            if not plan.commit and self.settle:
                self._await_verdict(draft)
                plan = self.policy.decide(heard, draft.view())
        if draft is not None:
            draft.drain()
        if not plan.commit:
            if draft is not None:
                yield from self._text(draft, draft.router.take())
            yield Listening()
        elif draft is None:
            yield from self._direct(audio)
        elif draft.router.verdict == "unfinished":
            self._end_turn(draft, "gave up")
            yield Listening()
        else:
            yield from self._commit(draft, audio)

    def _start_draft(self, audio: np.ndarray) -> _Draft:
        texts = ([INTERRUPTED] if self._interrupted else []) + self._texts
        draft = _Draft(self.respond, (self.prompt, self._frame, audio, texts, list(self._history)), self._frame_t, self.early_verbs, texts, self.judge)
        draft.frame = self._frame
        self._draft = draft
        return draft

    def _await_verdict(self, draft: _Draft) -> None:
        deadline = time.perf_counter() + self.verdict_wait
        if draft.judged is not None:
            draft.judged_event.wait(self.verdict_wait)
            return
        while draft.router.verdict == "pending" and not draft.finished:
            left = deadline - time.perf_counter()
            if left <= 0 or not draft.pump(left):
                break

    def _text(self, draft: _Draft, text: str) -> Iterator[BackendEvent]:
        if text:
            yield Text(text, draft.basis)

    def _commit(self, draft: _Draft, audio: np.ndarray) -> Iterator[BackendEvent]:
        draft.router.commit()
        yield from self._text(draft, draft.router.take())
        while not draft.finished and not self._stop.is_set():
            draft.pump(0.05)
            yield from self._text(draft, draft.router.take())
        if self._stop.is_set():
            return
        self._end_turn(draft, "committed")
        self._request, self._call_frame, self._replies = audio, draft.frame, [draft.reply]
        self._history = (self._history + [{"audio": audio, "texts": draft.texts, "reply": draft.reply}])[-self.history_turns:]
        yield TurnEnd()

    def _follow(self) -> Iterator[BackendEvent]:
        if self.stop is None or self._interrupted:
            yield from self._direct(None)
            return
        view = Followup(self._request, self._frame, self._call_frame, self._unit_settled, list(self._texts), list(self._replies))
        started = time.perf_counter()
        plan = self.stop.follow(view)
        self.trace.append({"kind": "stop", "t": time.time(), "stop": plan.stop, "wait": plan.wait, "note": plan.note, "ms": (time.perf_counter() - started) * 1000})
        if plan.wait and self._waits < self.max_wait_units:
            self._waits += 1
            yield Listening()
            return
        self._waits = 0
        if plan.stop:
            self._finish_quietly(self._texts, "none")
            yield TurnEnd()
            return
        if plan.texts is not None:
            self._texts = list(plan.texts)
        yield from self._direct(None, view)

    def _finish_quietly(self, texts: list[str], reply: str) -> None:
        self._history = (self._history + [{"audio": None, "texts": texts, "reply": reply}])[-self.history_turns:]
        self._texts, self._interrupted = [], False

    def _direct(self, audio: np.ndarray | None, view: Followup | None = None) -> Iterator[BackendEvent]:
        texts = ([INTERRUPTED] if self._interrupted else []) + self._texts
        history = list(self._history)
        self._texts, self._audio, self._speaking, self._silent_seconds, self._interrupted = [], [], False, 0.0, False
        started = time.perf_counter()
        first = None
        pieces = []
        stream = iter(self.respond(self.prompt, self._frame, audio, texts, history))
        vetted = view is not None
        try:
            for piece in stream:
                if self._stop.is_set():
                    return
                if first is None:
                    first = (time.perf_counter() - started) * 1000
                pieces.append(piece)
                if not vetted:
                    yield Text(piece)
        finally:
            close = getattr(stream, "close", None)
            if close:
                close()
        reply = "".join(pieces)
        if audio is not None:
            self._request, self._replies = audio, []
        self._call_frame = self._frame
        if vetted:
            reason = self.stop.vet(view, reply)
            self.trace.append({"kind": "vet", "t": time.time(), "dropped": reason, "text": reply})
            if reason:
                reply = "none"
            elif reply:
                yield Text(reply)
        self._replies.append(reply)
        self.trace.append({"kind": "direct", "first_piece_ms": first, "wall_ms": (time.perf_counter() - started) * 1000, "audio_s": 0 if audio is None else len(audio) / 16000, "text": reply})
        self._history = (self._history + [{"audio": audio, "texts": texts, "reply": reply}])[-self.history_turns:]
        yield TurnEnd()

    def _end_turn(self, draft: _Draft, outcome: str) -> None:
        self._record(draft, outcome)
        del self._texts[:len(draft.texts) - (1 if draft.texts and draft.texts[0] == INTERRUPTED else 0)]
        self._draft = None
        self._audio, self._speaking, self._silent_seconds, self._interrupted = [], False, 0.0, False

    def _drop_draft(self, outcome: str) -> None:
        draft, self._draft = self._draft, None
        if draft is not None:
            draft.cancelled.set()
            self._record(draft, "discarded: " + outcome)

    def _record(self, draft: _Draft, outcome: str) -> None:
        self.trace.append({"kind": "draft", "outcome": outcome, "verdict": draft.router.verdict, "first_piece_ms": draft.first_piece_ms, "wall_ms": draft.wall_ms(), "text": draft.reply, "basis": draft.basis,
                           "judged": draft.judged, "judge_ms": draft.judge_ms})
