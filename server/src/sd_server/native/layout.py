"""Shared causal step layout. A block occupies exactly len(ids) decoder positions."""

from dataclasses import dataclass
from typing import TYPE_CHECKING, Iterable, Iterator, Literal, Protocol

from sd_server.model.commandlang import CommandParser, FrameRef

if TYPE_CHECKING:
    import numpy as np
    from PIL import Image

RATE = 16_000
WAIT = "<wait>"
CANCEL = "<cancel>"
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
    kind: Literal["header", "boundary", "results", "image", "audio", "readout", "target"]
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
    wait_spans: tuple[tuple[int, int], ...] = ()

    def attention_plan(self) -> tuple[Ids, Ids]:
        """For query q, key k is visible iff k <= q < expiry[k]. Positions exclude prior branches."""
        n = _length(self.blocks)
        expiry = [n] * n
        positions = []
        start = position = 0
        for left, right in self.wait_spans:
            positions.extend(range(position, position + right - start))
            expiry[left:right] = [right] * (right - left)
            position += left - start
            start = right
        positions.extend(range(position, position + n - start))
        return tuple(positions), tuple(expiry)

    @property
    def input_ids(self) -> Ids:
        return tuple(token for b in self.blocks for token in b.ids)

    @property
    def labels(self) -> Ids:
        return tuple(token if i >= self.loss_from and b.kind == "target" else IGNORE
                     for i, b in enumerate(self.blocks) for token in b.ids)


def _target_tokens(line: str, encoder: Encoder, generated_ids: Ids | None) -> Ids:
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
    return encoder.target(line)


def check_target(line: str, encoder: Encoder, *, generated_ids: Ids | None = None) -> Ids:
    """Command-only experiments require every non-wait answer to produce one ready update."""
    body = _target_tokens(line, encoder, generated_ids)
    if line != WAIT and not CommandParser().direct(line, FrameRef(None, 1000, 1000)):
        raise ValueError(f"expected one direct command: {line!r}")
    return body


def _length(blocks: Iterable[Block]) -> int:
    return sum(len(b.ids) for b in blocks)


class _History:
    segmented = False

    def __init__(self, encoder: Encoder, context: int, max_output: int):
        self.readout: Ids = getattr(encoder, 'readout', ())
        if bool(self.readout) != self.segmented:
            raise ValueError('encoder and stream layouts differ')
        self._budget = context - max_output - len(self.readout)
        if not encoder.end or len(encoder.end) >= max_output or self._budget <= 0:
            raise ValueError("need room for one observation, answer and terminator")
        self.encoder = encoder
        self.context = context
        self.max_output = max_output
        self._header = Block("header", encoder.header)
        self._history: list[tuple[Block, ...]] = []
        self._pending = False
        self.used = len(encoder.header)
        self._reset = True

    def _drop_first(self):
        # A cut can leave a result boundary or a bare audio segment at the front.
        # Open a fresh user message and carry only the screen visible at that step.
        dropped = self._history.pop(0)
        first = self._history[0]
        self.used -= _length(dropped) + _length(first)
        if first[0].kind == 'boundary':
            first = first[1:]
        if first[0].kind != 'results':
            first = (Block('results', self.encoder.results(())), *first)
        if dropped[1].kind == 'image' and first[1].kind != 'image':
            first = (first[0], dropped[1], *first[1:])
        self._history[0] = first
        self.used += _length(first)

    def observe(self, step: Step) -> Prefix:
        if self._pending:
            raise RuntimeError("finish the previous step first")
        continuing = self.segmented and self._history and self._history[-1][-1].kind != 'target'
        parts = []
        if continuing and step.results:
            parts.append(Block('boundary', self.encoder.end))
        if not continuing or step.results:
            parts.append(Block('results', self.encoder.results(step.results)))
        if step.frame is not None:
            parts.append(Block("image", *self.encoder.image(step.frame)))
        parts.append(Block("audio", *self.encoder.audio(step.audio)))
        if not parts[-1].ids:
            raise ValueError("audio must occupy decoder positions")
        self._history.append(tuple(parts))
        self.used += _length(parts)
        reset = self._reset or self.used > self._budget
        if self.used > self._budget:
            while len(self._history) > 1 and self.used > self._budget // 2:
                self._drop_first()
        if self.used > self._budget:
            raise ValueError("one observation plus output budget exceeds context")
        self._pending = True
        self._reset = False
        blocks = (self._header, *(b for turn in self._history for b in turn))
        return Prefix(blocks, reset, blocks if reset else self._history[-1])

    def prepare(self, line: str, generated_ids: Ids | None) -> Block:
        if not self._pending:
            raise RuntimeError("observe before finish")
        if generated_ids is not None and len(generated_ids) > self.max_output:
            raise ValueError("generated answer exceeds output budget")
        if line == CANCEL:
            body = _target_tokens(line, self.encoder, generated_ids)
        else:
            body = check_target(line, self.encoder, generated_ids=generated_ids)
        ids = body + self.encoder.end
        if not body or len(ids) > self.max_output:
            raise ValueError(f"target needs {len(ids)} positions including end; budget {self.max_output}")
        return Block("target", ids)

    def commit(self, answer: Block | None) -> tuple[Block, ...]:
        """Append the prepared answer or the layout's no-action suffix."""
        if not self._pending:
            raise RuntimeError('observe before finish')
        if answer is None and not self.segmented:
            answer = self.prepare(WAIT, None)
        suffix = ()
        if answer is not None:
            suffix = (Block('readout', self.readout), answer) if self.segmented else (answer,)
            self._history[-1] += suffix
            self.used += _length(suffix)
        self._pending = False
        return suffix


class Stream(_History):
    """Original per-turn layout: every answer, including wait, is durable."""

    def finish(self, line: str, *, generated_ids: Ids | None = None) -> Block:
        answer = self.prepare(line, generated_ids)
        self._reset = generated_ids is not None and generated_ids != answer.ids
        self.commit(answer)
        return answer


class SegmentStream(_History):
    """Cache observe().delta, then query with readout. Roll back to the observation if no IDs commit."""

    segmented = True

    def _decide(self, line: str, ids: Ids | None) -> Block:
        answer = self.prepare(line, ids)
        self.commit(None if line == WAIT else answer)
        return answer

    def finish(self, raw: str, ids: Ids, interrupted: bool) -> tuple[Ids | None, bool]:
        if interrupted:
            self.commit(None)
            return None, False
        try:
            answer = self._decide(raw, ids)
        except ValueError:
            self.commit(None)
            return None, True
        return (None if raw == WAIT else answer.ids), False

    def supervise(self, line: str) -> Block:
        return self._decide(line, None)


def reference_windows(steps: Iterable[tuple[Step, str]], encoder: Encoder,
                      context: int, max_output: int) -> Iterator[Window]:
    """One standalone segmented query per step, with only its own answer supervised."""
    stream = SegmentStream(encoder, context, max_output)
    query = Block('readout', stream.readout)
    for step, line in steps:
        prefix = stream.observe(step)
        answer = stream.supervise(line)
        yield Window((*prefix.blocks, query, answer), len(prefix.blocks) + 1)


def _segment_windows(steps: Iterable[tuple[Step, str]], stream: SegmentStream) -> Iterator[Window]:
    query = Block('readout', stream.readout)
    reserve = len(query.ids) + stream.max_output
    blocks = []
    waits = []
    size = 0
    for step, line in steps:
        prefix = stream.observe(step)
        extra = _length(prefix.delta)
        if blocks and (prefix.reset or size + extra + reserve > stream.context):
            yield Window(tuple(blocks), loss_from, tuple(waits))
            blocks, waits = [], []
        if not blocks:
            blocks = list(prefix.blocks)
            loss_from = len(blocks) + 1
            size = stream.used
        else:
            blocks.extend(prefix.delta)
            size += extra
        answer = stream.supervise(line)
        blocks.extend((query, answer))
        end = size + len(query.ids) + len(answer.ids)
        if line == WAIT:
            waits.append((size, end))
        size = end
    if blocks:
        yield Window(tuple(blocks), loss_from, tuple(waits))


def training_windows(steps: Iterable[tuple[Step, str]], encoder: Encoder,
                     context: int, max_output: int, *, layout: str = 'turns') -> Iterator[Window]:
    if layout == 'segments':
        yield from _segment_windows(steps, SegmentStream(encoder, context, max_output))
        return
    if layout != 'turns':
        raise ValueError('unknown native layout')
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
