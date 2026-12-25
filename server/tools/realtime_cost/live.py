"""Live: one second goes in at a time, and after each one the model may write. The units are those of docs/design/model-format.md."""

import time
from typing import Any

import numpy as np

from sd_server.native.format import ACTION, ACTION_END, LISTEN, REPLY_END, SPEAK, SPEECH_END, Codec, Reply, Result, Unit

from .ask import RULES, objects, plain, read

ROWS, COLUMNS = 2, 3
NEXT = {
    "start": {ACTION: "action", SPEAK: "speech", LISTEN: "closed"},
    "action": {ACTION_END: "acted"},
    "acted": {SPEAK: "speech", REPLY_END: "closed"},
    "speech": {SPEECH_END: "ended", REPLY_END: "closed"},
    "ended": {REPLY_END: "closed"},
}


class Writer:
    """What the model writes in one unit. The first token that breaks the grammar is dropped and closes the unit.

    The untrained model has two habits of its own that are let through. It often ends an open turn in a unit without words,
    and it writes positions as <point>x y</point>.
    """

    def __init__(self, codec: Codec, turn_open: bool = False):
        self.controls = codec.controls - {*codec.tokenizer.encode("<point></point>", add_special_tokens=False)}
        self.turn_open = turn_open
        self.id = {name: codec.tokenizer.encode(name, add_special_tokens=False)[0] for name in (ACTION, ACTION_END, SPEAK, SPEECH_END, LISTEN, REPLY_END)}
        self.name = {token: name for name, token in self.id.items()}
        self.parts = {"action": [], "speech": []}
        self.limits = {"action": codec.settings.max_action, "speech": codec.settings.max_speech}
        self.wrote: list[int] = []
        self.stage = "start"
        self.speech_ends = self.misfit = False

    def take(self, token: int) -> bool:
        """True if the model may write another token."""
        self.wrote.append(token)
        part = self.parts.get(self.stage)
        if token not in self.controls:
            if part is None or len(part) == self.limits[self.stage]:
                return self._stop()
            part.append(token)
            return self.stage == "action" or len(part) < self.limits["speech"]
        name = self.name.get(token)
        stage = None if part == [] and not (self.turn_open and name == SPEECH_END) else NEXT[self.stage].get(name)
        if stage is None:
            return self._stop()
        self.stage = stage
        self.speech_ends |= stage == "ended"
        return stage != "closed"

    def _stop(self) -> bool:
        self.misfit = True
        if self.stage == "action":
            self.parts["action"] = []
        return False

    def reply(self, action: bool = True) -> list[int]:
        """The tokens that stay in the history, with or without the action. They always follow the grammar."""
        ids = []
        if action and self.parts["action"]:
            ids += [self.id[ACTION], *self.parts["action"], self.id[ACTION_END]]
        if self.parts["speech"] or self.speech_ends:
            ids += [self.id[SPEAK], *self.parts["speech"], *[self.id[SPEECH_END]] * self.speech_ends]
        return [*ids, self.id[REPLY_END]] if ids else [self.id[LISTEN]]


class Live:
    """One session after another. What breaks the form of model-format.md never gets into the history."""

    def __init__(self, stream: Any):
        self.stream, self.codec = stream, stream.codec
        self.said: list[int] = []

    def unit(self, *, audio: np.ndarray, image: np.ndarray | None = None, result: dict[str, str] | None = None, seed: int | None = None,
             given: Reply | None = None) -> dict[str, Any]:
        """One second of sound, and the screen and the result if there are any. A seed starts a new session.

        text is the model's answer once it is complete: an action from <tool_call> or from what it says, or else everything it
        said in one turn. said is what it has said so far in a turn that goes on. given replays the reply of an earlier step.
        """
        started = time.monotonic()
        if seed is not None:
            self.stream.start(self.codec.prefix(RULES), seed)
            self.said = []
        views = () if image is None else ((image,), *[(image,) * COLUMNS] * ROWS)
        logits = self.stream.observe(self.codec.encode_unit(Unit(audio, views, result and Result(**result))))
        if given is not None:
            return {"width": self.stream.finish([token for span in self.codec.encode_reply(given) for token in span.ids])}

        writer = Writer(self.codec, bool(self.said))
        speech = writer.parts["speech"]
        while writer.take(self.stream.sample(logits)) and not (speech and objects(plain(self.codec.text(self.said + speech)))):
            logits = self.stream.feed(writer.wrote[-1:])

        text = where = None
        if writer.parts["action"]:
            text, where, self.said = self.codec.text(writer.parts["action"]), "call", []
        else:
            self.said += speech
            said = self.codec.text(self.said)
            if self.said and (writer.speech_ends or not speech or objects(plain(said))):
                text, where, self.said = said, "speech", []
        kept = writer.reply(action=where == "call" and read(text).kind in ("action", "finish"))
        width = self.stream.finish(kept)
        return {"text": text, "where": where, "said": self.codec.text(self.said), "wrote": self.codec.text(writer.wrote), "kept": self.codec.text(kept),
                "misfit": writer.misfit, "width": width, "seconds": round(time.monotonic() - started, 3)}
