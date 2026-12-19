"""Shared causal step layout. A block occupies exactly len(ids) decoder positions."""

from dataclasses import dataclass
from typing import TYPE_CHECKING, Iterable, Iterator, Literal, Protocol

from sd_server.model.commandlang import CommandParser, FrameRef

if TYPE_CHECKING:
    import numpy as np
    from PIL import Image

RATE = 16_000
WAIT = "<wait>"
IGNORE = -100
Ids = tuple[int, ...]


@dataclass(frozen=True)
class Step:
    """Only this step's mono float32 samples at RATE and a new RGB frame, if any."""

    audio: "np.ndarray"
    frame: "Image.Image | None" = None
    results: tuple[str, ...] = ()


@dataclass(frozen=True)
class Block:
    kind: Literal["header", "results", "image", "audio", "target"]
    ids: Ids
    payload: object = None


class Encoder(Protocol):
    """One per recording. Audio can use prior samples, never later steps or labels."""

    header: Ids
    end: Ids

    def results(self, texts: tuple[str, ...]) -> Ids: ...
    def image(self, frame: "Image.Image") -> tuple[Ids, object]: ...
    def audio(self, samples: "np.ndarray") -> tuple[Ids, object]: ...
    def target(self, line: str) -> Ids: ...


@dataclass(frozen=True)
class Prefix:
    blocks: tuple[Block, ...]
    reset: bool
    delta: tuple[Block, ...]


@dataclass(frozen=True)
class Window:
    blocks: tuple[Block, ...]
    loss_from: int

    @property
    def input_ids(self) -> Ids:
        return tuple(token for b in self.blocks for token in b.ids)

    @property
    def labels(self) -> Ids:
        return tuple(token if i >= self.loss_from and b.kind == "target" else IGNORE
                     for i, b in enumerate(self.blocks) for token in b.ids)


def check_target(line: str, encoder: Encoder, *, generated_ids: Ids | None = None) -> Ids:
    if not isinstance(line, str) or len(line.splitlines()) != 1 or line != line.strip():
        raise ValueError(f"expected one command line: {line!r}")
    if generated_ids is not None:
        n = len(encoder.end)
        if len(generated_ids) <= n or generated_ids[-n:] != encoder.end:
            raise ValueError("missing generated body or terminator")
        # Decoding and re-encoding are not inverse operations. Inspect the original IDs too.
        controls = getattr(encoder, "control_ids", encoder.end)
        if any(token in controls for token in generated_ids[:-n]):
            raise ValueError("model control token in generated body")
    body = encoder.target(line)
    if line != WAIT:
        parser = CommandParser()
        updates = parser.feed(line, FrameRef(None, 1000, 1000)) + parser.finish_line()
        if parser.rejected or [u["op"] for u in updates if u["op"] in ("ready", "ground")] != ["ready"]:
            raise ValueError(f"expected one direct command: {line!r}")
    return body


class Stream:
    """Alternate observe and finish. Cache delta then the returned target; reset before delta on rebuild."""

    def __init__(self, encoder: Encoder, context: int, max_output: int):
        if not encoder.end or not len(encoder.end) < max_output < context:
            raise ValueError("need room for one observation, answer and terminator")
        self.encoder = encoder
        self.context = context
        self.max_output = max_output
        self._header = Block("header", encoder.header)
        self._history: list[tuple[Block, ...]] = []
        self._pending: tuple[Block, ...] = ()
        self._used = len(encoder.header)
        self._reset = True

    def observe(self, step: Step) -> Prefix:
        if self._pending:
            raise RuntimeError("finish the previous step first")
        parts = [Block("results", self.encoder.results(step.results))]
        if step.frame is not None:
            parts.append(Block("image", *self.encoder.image(step.frame)))
        parts.append(Block("audio", *self.encoder.audio(step.audio)))
        if not parts[-1].ids:
            raise ValueError("audio must occupy decoder positions")
        self._history.append(tuple(parts))
        self._used += sum(len(b.ids) for b in parts)
        reset = self._reset
        if self._used + self.max_output > self.context:
            reset = True
            # Reserve the same output budget before seeing the answer. Rebuild with
            # headroom, carrying only the screen visible at the first retained step.
            while len(self._history) > 1 and self._used > (self.context - self.max_output) // 2:
                dropped = self._history.pop(0)
                self._used -= sum(len(b.ids) for b in dropped)
                first = self._history[0]
                if dropped[1].kind == "image" and first[1].kind != "image":
                    self._history[0] = (first[0], dropped[1], *first[1:])
                    self._used += len(dropped[1].ids)
        if self._used + self.max_output > self.context:
            raise ValueError("one observation plus output budget exceeds context")
        self._pending = self._history[-1]
        blocks = (self._header, *(b for turn in self._history for b in turn))
        return Prefix(blocks, reset, blocks if reset else self._pending)

    def finish(self, line: str, *, generated_ids: Ids | None = None) -> Block:
        """Pass actual generated IDs including end to rebuild noncanonical caches next step."""
        if not self._pending:
            raise RuntimeError("observe before finish")
        if generated_ids is not None and len(generated_ids) > self.max_output:
            raise ValueError("generated answer exceeds output budget")
        body = check_target(line, self.encoder, generated_ids=generated_ids)
        ids = body + self.encoder.end
        if not body or len(ids) > self.max_output:
            raise ValueError(f"target needs {len(ids)} positions including end; budget {self.max_output}")
        answer = Block("target", ids)
        self._reset = generated_ids is not None and generated_ids != ids
        self._history[-1] = (*self._pending, answer)
        self._used += len(ids)
        self._pending = ()
        return answer


def training_windows(steps: Iterable[tuple[Step, str]], encoder: Encoder,
                     context: int, max_output: int) -> Iterator[Window]:
    stream = Stream(encoder, context, max_output)
    window = None
    for step, line in steps:
        prefix = stream.observe(step)
        if prefix.reset:
            if window is not None:
                yield window
            loss_from = len(prefix.blocks)
        answer = stream.finish(line)
        window = Window((*prefix.blocks, answer), loss_from)
    if window is not None:
        yield window
