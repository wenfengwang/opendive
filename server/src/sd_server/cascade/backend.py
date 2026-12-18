"""The cascade behind `StreamingBackend`: speech recognition, a completeness judge on the transcript, and an executor
model that reads text and the screen (or a reflex rule), with the turn-taking of a `TurnPolicy` as in `gated_turn`.

`prefill` keeps the newest frame and feeds the audio of the open utterance to the transcriber. While a user turn is open
(speech heard, nothing committed) the policy is asked once per unit. `speculate` starts a step: on its own thread it
transcribes the utterance, then runs the reflex rules or the executor, with the judge reading the transcript beside it.
Its lines go through a `Router`: verbs in `early_verbs` leave at once, the rest wait for `commit`. New speech cancels an
uncommitted step; the utterance goes on and the next step transcribes all of it.

A committed step, and a step that answers command results or typed text, keeps streaming on its own thread: `generate`
passes its lines on for at most `slice_seconds` per unit and returns, so that speech in a later unit can cancel what is
not written yet. Lines already passed on have been sent and stay in the history. `interrupt` (any thread) cancels every
running step and the next call is told the user took control.

With a `correction_window`, a step committed from speech keeps its irreversible lines (every verb but `REVERSIBLE`) until
`correction_window` seconds of media time after the speech ended, and shows where a held pointer command will act with a
`move` at once. Speech before then is taken as the user correcting the request: the step is cancelled without a trace in
the history and the utterance is reopened, so the next step transcribes the request and the correction together.

With a `rejoin_window`, a step committed from speech that has let out nothing but `REVERSIBLE` lines is reopened the same way
when speech starts again within `rejoin_window` seconds of the speech end: a sentence the speaker paused in ("Mike, | can
you click it") is heard whole instead of as two requests.

With an `addressee` judge (it needs the completeness judge), a step from speech also asks whether the speech was meant for the
assistant; the judge's verdict waits for that answer, and speech meant for someone else cancels the step: nothing of it is let
out and the history records it as answered with `none`.

With `settle`, a follow-up (a step that answers command results or typed text) waits while the screen still changes from one
unit to the next, for at most `settle_units` units. With `recall`, a follow-up's text ends with the newest request heard.

Requests are cancelled through `calls.Token`, which closes their sockets. `trace` gets one record per step when it starts;
`times` in it fills in with the wall-clock time of each stage (see `STAGES`), `outcome` is set when the step ends and `raw`
holds the executor's whole text before any line was filtered out.
"""

import logging
import threading
import time
from collections.abc import Callable, Iterable, Iterator
from queue import Empty, Queue

import numpy as np
from PIL import Image

from ..model.backend import BackendEvent, Listening, Text, TurnEnd
from ..model.gated_turn import Router
from ..model.stop_policy import frame_change
from ..model.turn import INTERRUPTED
from ..model.turn_policy import EPSILON, Draft, DraftGate, Heard, TurnPolicy, silence
from .asr import RATE, HttpTranscriber, Transcriber, Utterance
from .calls import Cancelled, Token
from .executor import Executor, Turn
from .judge import AddresseeJudge, AudioJudge, Judge, TextJudge
from .reflex import RULES, Hit, Reflex
from .screen_words import ScreenText, context, correct, rapid_ocr

log = logging.getLogger("sd_server")

END = object()
REVERSIBLE = frozenset({"say", "move", "wait", "none"})
POINTED = frozenset({"click", "double", "rclick", "drag"})
CORRECTED = "corrected"
NOT_ADDRESSED = "not addressed"
SPOKE_AGAIN = "[The user spoke again: your unfinished commands were dropped.]"
RECALL = "The request you are carrying out: "
SCREEN_WAIT = 0.1
SILENCE_FRAME = 320
STAGES = ("speech_end", "started", "transcribed", "judged", "exec_started", "first_token", "first_line", "committed", "released", "cancel_requested", "ended")


class _Step:
    def __init__(self, owner: "CascadeBackend", utterance: Utterance | None, audio: np.ndarray | None, frame: Image.Image | None, basis: float,
                 texts: list[str], consumed: int, history: list[Turn], speech_end: float | None):
        self.owner = owner
        self.basis = basis
        self.texts = texts
        self.consumed = consumed
        self.token = Token(owner.clock)
        self.router = Router(owner.early_verbs)
        self.pieces: Queue = Queue()
        self.said: str | None = None
        self.hit: Hit | None = None
        self.reply = ""
        self.released = ""
        self.finished = False
        self.error: BaseException | None = None
        self.judged = None if owner.judge is None or utterance is None else "pending"
        self.judged_event = threading.Event()
        self.addressed = threading.Event()
        self.awaited = False
        self.hold_until: float | None = None
        self.held: list[str] = []
        self.partial = ""
        self.turn: Turn | None = None
        self.times: dict[str, float] = {}
        self.raw: list[str] = []
        self.record = {"kind": "step", "source": "follow" if utterance is None else "speech", "times": self.times, "outcome": None}
        owner.trace.append(self.record)
        if speech_end is not None:
            self.times["speech_end"] = speech_end
        self.mark("started")
        threading.Thread(target=self._run, args=(utterance, audio, frame, history), daemon=True).start()

    def mark(self, stage: str) -> None:
        self.times.setdefault(stage, self.owner.clock())

    def cancel(self, reason: str) -> None:
        if not self.finished:
            self.mark("cancel_requested")
        self.token.cancel(reason)

    def _run(self, utterance: Utterance | None, audio: np.ndarray | None, frame: Image.Image | None, history: list[Turn]) -> None:
        owner = self.owner
        try:
            if utterance is not None:
                transcript = utterance.stable(self.token)
                self.said = transcript.text
                self.mark("transcribed")
                self.record.update(said=self.said, asr_ms=transcript.ms, asr_reused=transcript.reused)
                if owner.screen is not None and self.said.strip():
                    fix = correct(self.said, owner.screen.lines(owner.screen_wait))
                    self.record["screen_read"] = owner.screen.read_at
                    if fix.swaps:
                        self.record.update(heard=self.said, said=fix.text, swaps=[list(s) for s in fix.swaps])
                        self.said = fix.text
                self.hit = owner.reflex.match(self.said) if owner.reflex is not None and self.said.strip() else None
                self._start_judge(audio)
                if not self.said.strip():
                    self.pieces.put("none\n")
                    return
                if self.hit is not None:
                    self.record["source"] = "reflex:" + self.hit.rule
                    self.mark("first_line")
                    for line in self.hit.lines:
                        self.pieces.put(line + "\n")
                    return
            for line in owner.executor.stream(owner.prompt, self.said, frame, self.texts, history, self.token, self.mark, self.raw.append):
                self.mark("first_line")
                self.pieces.put(line)
        except Cancelled:
            pass
        except Exception as error:
            self.pieces.put(error)
        finally:
            if self.judged == "pending" and self.said is None:
                self._judged("complete")
            self.record["raw"] = "".join(self.raw)
            self.mark("ended")
            self.pieces.put(END)

    def _start_judge(self, audio: np.ndarray | None) -> None:
        if self.judged is None:
            return
        if self.hit is not None or not (self.said or "").strip():
            self.record["judge"] = "rule"
            self._judged("complete")
            return
        if self.owner.addressee is not None:
            threading.Thread(target=self._address, daemon=True).start()
        threading.Thread(target=self._judge, args=(audio,), daemon=True).start()

    def _address(self) -> None:
        started = time.perf_counter()
        try:
            meant = self.owner.addressee(self.said, self.token)
        except Cancelled:
            self.addressed.set()
            return
        except Exception as error:
            log.error("cascade addressee judge failed: %r", error)
            self.record["addressee_error"] = repr(error)
            meant = True
        self.record.update(addressee="assistant" if meant else "other", addressee_ms=(time.perf_counter() - started) * 1000)
        if not meant:
            self.token.cancel(NOT_ADDRESSED)
            self._judged("complete")
        self.addressed.set()

    def _judge(self, audio: np.ndarray) -> None:
        started = time.perf_counter()
        try:
            complete = self.owner.judge(self.said, audio, self.token)
        except Cancelled:
            return
        except Exception as error:
            log.error("cascade judge failed: %r", error)
            self.record["judge_error"] = repr(error)
            complete = True
        self.record["judge_ms"] = (time.perf_counter() - started) * 1000
        if self.owner.addressee is not None:
            self.addressed.wait(self.owner.verdict_wait)
            if self.token.cancelled:
                return
        self._judged("complete" if complete else "unfinished")

    def _judged(self, verdict: str) -> None:
        self.judged = verdict
        self.record["judged"] = verdict
        self.mark("judged")
        self.judged_event.set()

    def pump(self, timeout: float = 0.0) -> bool:
        try:
            piece = self.pieces.get(timeout=timeout) if timeout > 0 else self.pieces.get_nowait()
        except Empty:
            return False
        if piece is END:
            self.finished = True
            self.router.end()
        elif isinstance(piece, BaseException):
            self.error = piece
        else:
            self.reply += piece
            self.router.feed(piece)
        return True

    def drain(self) -> None:
        while self.pump():
            pass

    def view(self) -> Draft:
        return Draft(self.router.verdict, self.judged, self.owner.clock() - self.times["started"])

    def holding(self) -> bool:
        return bool(self.held or self.partial)

    def window(self, text: str, now: float) -> str:
        """What of the released `text` may go out at media time `now`; the rest waits in `held` until `hold_until`."""
        if self.hold_until is None:
            return text
        if now >= self.hold_until:
            out = "".join(self.held) + self.partial + text
            self.held, self.partial, self.hold_until = [], "", None
            return out
        out = []
        *lines, self.partial = (self.partial + text).split("\n")
        for line in lines:
            words = line.split()
            verb = words[0].lower() if words else ""
            if not self.held and verb in REVERSIBLE:
                out.append(line + "\n")
                continue
            if not self.held and verb in POINTED and len(words) > 1 and not words[1].startswith('"'):
                out.append("move " + "".join(words[1:]) + "\n")
            self.held.append(line + "\n")
        if self.finished and self.partial:
            self.held.append(self.partial)
            self.partial = ""
        return "".join(out)


def acts(released: str) -> bool:
    return any(line.split()[0].lower() not in REVERSIBLE for line in released.splitlines() if line.split())


class CascadeBackend:
    def __init__(self, transcriber: Transcriber, executor: Executor, policy: TurnPolicy, *, judge: Judge | None = None, reflex: Reflex | None = None,
                 speech_rms: float = 0.01, max_audio_seconds: float = 30.0, history_turns: int = 8, give_up_seconds: float = 8.0,
                 early_verbs: Iterable[str] = ("say",), verdict_wait: float = 0.5, slice_seconds: float = 0.2, correction_window: float | None = None,
                 rejoin_window: float | None = None, addressee: Callable[[str, Token], bool] | None = None, screen: ScreenText | None = None,
                 screen_wait: float = SCREEN_WAIT, trailing_silence: bool = False, settle: float | None = None, settle_units: int = 4, recall: bool = False,
                 clock: Callable[[], float] = time.time):
        self.transcriber = transcriber
        self.executor = executor
        self.policy = policy
        self.judge = judge
        self.reflex = reflex
        self.speech_rms = speech_rms
        self.max_samples = int(max_audio_seconds * RATE)
        self.history_turns = history_turns
        self.give_up_seconds = give_up_seconds
        self.early_verbs = frozenset(early_verbs)
        self.verdict_wait = verdict_wait
        self.slice_seconds = slice_seconds
        self.correction_window = correction_window
        self.rejoin_window = rejoin_window
        self.addressee = addressee
        self.screen = screen
        self.screen_wait = screen_wait
        self.trailing_silence = trailing_silence
        self.settle = settle
        self.settle_units = settle_units
        self.recall = recall
        self.clock = clock
        self.trace: list[dict] = []
        self.prompt = ""
        self._history: list[Turn] = []
        self._texts: list[str] = []
        self._audio: list[np.ndarray] = []
        self._utterance: Utterance | None = None
        self._frame: Image.Image | None = None
        self._frame_t = 0.0
        self._previous: Image.Image | None = None
        self._settling = 0
        self._speaking = False
        self._silent_seconds = 0.0
        self._speech_end: float | None = None
        self._interrupted = False
        self._step: _Step | None = None
        self._active: _Step | None = None
        self._reopen: tuple | None = None

    def reset(self, system_prompt: str) -> None:
        for step in (self._step, self._active):
            if step is not None:
                step.cancel("reset")
        self.prompt = system_prompt
        self.trace.clear()
        self.policy.reset()
        self._history, self._texts = [], []
        self._end_utterance()
        self._interrupted = False
        self._step = self._active = None
        self._reopen = None
        self._previous = None
        self._settling = 0

    def add_text(self, text: str) -> None:
        self._texts.append(text)

    def prefill(self, audio: np.ndarray | None, frame: Image.Image | None, t: float) -> None:
        if frame is not None:
            self._previous, self._frame, self._frame_t = self._frame, frame, t
        if audio is None or not len(audio):
            return
        if float(np.sqrt(np.mean(np.square(audio)))) >= self.speech_rms:
            if not self._speaking and self._reopen is not None and self._reopens(t):
                self._reopen_utterance()
            if self._active is not None:
                self._active.cancel("speech resumed")
            self._reopen = None
            self._drop_step("speech resumed")
            if self._utterance is None:
                self._utterance, self._audio = self.transcriber.open(), []
                if self.screen is not None:
                    self.screen.look(self._frame)
            quiet = self._quiet_tail(audio) if self.trailing_silence else 0.0
            self._speaking, self._silent_seconds, self._speech_end = True, quiet, t - quiet
            self._audio.append(audio)
            self._utterance.feed(audio, True)
        elif self._speaking:
            self._silent_seconds = silence(self._speech_end, t)
            self._audio.append(audio)
            self._utterance.feed(audio, False)
            if self._silent_seconds >= self.give_up_seconds:
                self._drop_step("gave up")
                self._end_utterance()

    def _quiet_tail(self, audio: np.ndarray) -> float:
        """Seconds of 20 ms frames at the end of a loud chunk whose own level is under `speech_rms`."""
        frames = audio[len(audio) % SILENCE_FRAME:].reshape(-1, SILENCE_FRAME)
        loud = np.flatnonzero(np.sqrt(np.mean(np.square(frames), axis=1)) >= self.speech_rms)
        return (len(frames) - (loud[-1] + 1 if len(loud) else 0)) * SILENCE_FRAME / RATE

    def interrupt(self) -> None:
        self._interrupted = True
        self._reopen = None
        for step in (self._step, self._active):
            if step is not None:
                step.cancel("interrupted")

    def generate(self) -> Iterator[BackendEvent]:
        if self._active is not None:
            yield from self._stream()
            return
        if self._interrupted and self._step is not None:
            self._drop_step("interrupted")
        if not self._speaking:
            if self._texts and not (self._history and self._history[-1].settled) and self._moving():
                self._settling += 1
                yield Listening()
            elif self._texts and not (self._history and self._history[-1].settled):
                self._settling = 0
                texts = ([INTERRUPTED] if self._interrupted else []) + self._texts + self._recalled()
                self._texts, self._interrupted = [], False
                self._active = self._start(None, None, texts, 0)
                self._commit(self._active)
                yield from self._stream()
            else:
                yield Listening()
            return
        audio = np.concatenate(self._audio)[-self.max_samples:]
        heard = Heard(audio, self._silent_seconds)
        step = self._step
        plan = self.policy.decide(heard, step.view() if step else None)
        if plan.speculate and step is None:
            step = self._step = self._start(self._utterance, audio, ([INTERRUPTED] if self._interrupted else []) + self._texts, len(self._texts))
        if step is not None and not plan.commit and not step.awaited and heard.silence >= getattr(self.policy, "release_at", 0.0) - EPSILON:
            step.awaited = True
            self._await_verdict(step)
            plan = self.policy.decide(heard, step.view())
        if step is not None:
            step.drain()
        if not plan.commit:
            if step is not None:
                yield from self._take(step)
            yield Listening()
            return
        if step is None:
            step = self._start(self._utterance, audio, ([INTERRUPTED] if self._interrupted else []) + self._texts, len(self._texts))
        self._step = None
        if step.router.verdict == "unfinished":
            step.cancel("gave up")
            self._finish(step, "gave up")
            self._end_utterance()
            yield Listening()
            return
        del self._texts[:step.consumed]
        if step.texts[:1] == [INTERRUPTED]:
            self._interrupted = False
        if self.correction_window is not None and step.said is not None:
            step.hold_until = self._speech_end + self.correction_window
        if (self.correction_window is not None or self.rejoin_window is not None) and step.said is not None:
            self._reopen = (step.hold_until, self._utterance, list(self._audio), self._speech_end, step)
            self._utterance = None
        self._end_utterance()
        self._active = step
        self._commit(step)
        yield from self._stream()

    def _recalled(self) -> list[str]:
        """With `recall`, a follow-up repeats the newest request heard, so that the model checks every part of it against the screen."""
        said = next((turn.said for turn in reversed(self._history) if turn.said), None) if self.recall else None
        return [RECALL + said] if said else []

    def _moving(self) -> bool:
        """With `settle` set, a follow-up waits while the screen still changes from one unit to the next by at least `settle`
        (a fraction of pixels, see `frame_change`), for at most `settle_units` units."""
        if self.settle is None or self._settling >= self.settle_units or self._previous is None or self._frame is None:
            return False
        return frame_change(self._previous, self._frame) >= self.settle

    def _start(self, utterance: Utterance | None, audio: np.ndarray | None, texts: list[str], consumed: int) -> _Step:
        return _Step(self, utterance, audio, self._frame, self._frame_t, texts, consumed, list(self._history), self._speech_end if utterance else None)

    def _commit(self, step: _Step) -> None:
        step.router.commit()
        step.mark("committed")

    def _await_verdict(self, step: _Step) -> None:
        if step.judged is not None:
            step.judged_event.wait(self.verdict_wait)
            return
        deadline = time.perf_counter() + self.verdict_wait
        while step.router.verdict == "pending" and not step.finished:
            left = deadline - time.perf_counter()
            if left <= 0 or not step.pump(left):
                break

    def _take(self, step: _Step) -> Iterator[BackendEvent]:
        text = step.window(step.router.take(), self._frame_t)
        if text and not step.token.cancelled:
            step.released += text
            step.mark("released")
            yield Text(text, step.basis)

    def _stream(self) -> Iterator[BackendEvent]:
        step = self._active
        assert step is not None
        deadline = time.perf_counter() + self.slice_seconds
        while True:
            yield from self._take(step)
            if step.finished and step.holding() and not step.token.cancelled:
                return
            if step.finished:
                break
            left = deadline - time.perf_counter()
            if left <= 0:
                return
            step.pump(min(left, 0.05))
        self._active = None
        if step.error is not None:
            log.error("cascade step failed: %r", step.error)
        if step.token.cancelled:
            self._finish(step, "cancelled: " + step.token.reason)
            if step.token.reason == "speech resumed":
                self._texts.insert(0, SPOKE_AGAIN)
            return
        self._finish(step, "error" if step.error is not None else "committed")
        yield TurnEnd()

    def _finish(self, step: _Step, outcome: str) -> None:
        step.record.update(outcome=outcome, reply=step.released, error=None if step.error is None else repr(step.error))
        if step.token.reason == CORRECTED:
            return
        if not (outcome == "committed" or step.released or (outcome.startswith("cancelled") and step.said)):
            return
        if step.hit is not None and step.released:
            self.reflex.fired(step.hit)
        settled = step.hit is not None or step.released.split()[-1:] in (["finish"], ["none"], [])
        step.turn = Turn(step.said, [t for t in step.texts if t != INTERRUPTED], step.released, settled)
        self._history = (self._history + [step.turn])[-self.history_turns:]

    def _drop_step(self, reason: str) -> None:
        step, self._step = self._step, None
        if step is not None:
            step.cancel(reason)
            step.record["outcome"] = "discarded: " + reason
            step.record["reply"] = step.released

    def _reopens(self, t: float) -> bool:
        hold_until, _, _, speech_end, step = self._reopen
        if hold_until is not None and (t < hold_until or step.holding()):
            return True
        return self.rejoin_window is not None and t < speech_end + self.rejoin_window and not acts(step.released)

    def _reopen_utterance(self) -> None:
        _, utterance, audio, speech_end, step = self._reopen
        step.cancel(CORRECTED)
        step.record["corrected"] = True
        self._history = [turn for turn in self._history if turn is not step.turn]
        self._texts[:0] = [t for t in step.texts if t != INTERRUPTED]
        self._interrupted = self._interrupted or step.texts[:1] == [INTERRUPTED]
        if self._utterance is not None:
            self._utterance.close()
        self._utterance, self._audio, self._speech_end = utterance, audio, speech_end

    def _end_utterance(self) -> None:
        if self._utterance is not None:
            self._utterance.close()
        self._utterance, self._audio, self._speaking, self._silent_seconds = None, [], False, 0.0


def cascade_backend(chat_url: str, chat_model: str, asr_url: str, asr_model: str, *, asr_language: str | None = None, extra: dict | None = None,
                    lines: int = 4, history_turns: int = 8, judge: str = "text", judge_url: str | None = None, judge_model: str | None = None,
                    reflex: bool = True, reflex_rules: str | None = None, seconds: float = 0.25, patience: float | None = 2.5,
                    correction_window: float | None = None, rejoin_window: float | None = None, addressee: str = "off", screen_words: str = "off",
                    settle: float | None = None, recall: bool = False, image_longest: int = 1280, speculate_at: float = 0.25, trailing_silence: bool = False,
                    early_lines: bool = False) -> CascadeBackend:
    """`judge`: `text` asks the executor's server about the transcript, `audio` asks an audio model (`judge_url`, `judge_model`) about the speech,
    `off` releases after `seconds` of silence without a judge. `addressee`: `text` also asks the executor's server whether the transcript was
    meant for the assistant (needs a judge); `off` does not. `screen_words`: `ocr` reads the screen when speech starts, gives its short lines
    to the recognizer as context and replaces sound-alike spans of the transcript with on-screen phrases (`screen_words.correct`); `off` does
    neither. `settle`: hold a follow-up call while the screen is still moving (the fraction of pixels changed since the previous unit at
    which it counts as moving, see `CascadeBackend._moving`); None: never. `recall`: every follow-up call repeats the request it continues. `speculate_at`: seconds of silence after which a step starts (transcription, judge and executor), while its pointer,
    key and typing lines still wait for the commit after `seconds`; below `seconds` the step is a speculation that new speech
    throws away. `trailing_silence`: the quiet 20 ms frames at the end of a loud unit count as silence already. `early_lines`: a click
    line leaves as soon as its second coordinate is complete, without waiting for the newline (`executor.command_lines`).
    `image_longest`: the executor sees the frame scaled down to this many pixels on its longer side."""
    judges = {"text": lambda: TextJudge(chat_url, chat_model, extra=extra), "audio": lambda: AudioJudge(judge_url or chat_url, judge_model or chat_model), "off": lambda: None}
    if addressee != "off" and judge == "off":
        raise ValueError("the addressee judge needs a completeness judge")
    screen = {"off": lambda: None, "ocr": lambda: ScreenText(rapid_ocr())}[screen_words]()
    return CascadeBackend(
        HttpTranscriber(asr_url, asr_model, language=asr_language, context=(lambda: context(screen.lines(SCREEN_WAIT))) if screen else None),
        Executor(chat_url, chat_model, max_lines=lines, history_turns=history_turns, extra=extra, longest=image_longest, early_lines=early_lines),
        DraftGate(speculate_at, seconds, use_judge=judge != "off", patience=patience),
        judge=judges[judge](),
        reflex=Reflex.load(reflex_rules or RULES) if reflex else None,
        history_turns=history_turns,
        correction_window=correction_window,
        rejoin_window=rejoin_window,
        addressee={"off": lambda: None, "text": lambda: AddresseeJudge(chat_url, chat_model, extra=extra)}[addressee](),
        screen=screen,
        screen_wait=SCREEN_WAIT,
        trailing_silence=trailing_silence,
        settle=settle,
        recall=recall,
    )
