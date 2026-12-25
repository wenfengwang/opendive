"""How a click session is shown to the model. `live` is the model format; the others change one thing for comparison.

    live            the user speaks and the model answers every second
    typed           live, but the request appears as text at the moment at which the user would have finished saying it
    offline         one recording up to the end of the request, one answer
    typed_offline   the text instead of the recording, one answer

Each of the last three is also a function that train.main takes as `write`.
"""

import zlib
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path

import numpy as np

from sd_server.native.format import AUDIO_SLOT, IGNORE, UNIT_END, WRITTEN, Codec, Reply, Span, Unit
from sd_server.native.session_file import SAMPLE_RATE, Session, replay

QUIET = 0.001
Views = Callable[[Path], tuple]
Turn = tuple[tuple[Span, ...], Reply, bool]


def tokens(codec: Codec, text: str) -> tuple[int, ...]:
    return tuple(codec.tokenizer.encode(text, add_special_tokens=False))


def quiet(session: Session, units: int, samples: int) -> np.ndarray:
    """The sound of a room in which nobody speaks, as loud as in the recordings."""
    return np.random.default_rng(zlib.crc32(session.id.encode())).normal(0, QUIET, (units, samples)).astype(np.float32)


def last_unit(session: Session) -> int:
    """The unit in which the request ends, or the last one if there is none."""
    ends = session.info.get("ends")
    return len(session.units) - 1 if ends is None else int(ends / session.unit_seconds)


def typed_text(session: Session) -> str:
    said = session.info.get("request", "")
    return said if session.info["kind"] == "unfinished" else session.info.get("typed") or said


def answered(name: str, session: Session) -> list[int]:
    """The units after which the model answers."""
    return [last_unit(session)] if name in ("offline", "typed_offline") else [*range(len(session.units))]


def turns(name: str, session: Session, folder: Path, codec: Codec, views: Views, results: bool = True) -> Iterator[Turn]:
    """What arrives before each answer, the answer the session expects, and whether it is learned. Without results, the model hasn't acted yet."""
    units, end = list(replay(session, folder, codec.settings, views)), last_unit(session)
    is_typed, is_offline = name in ("typed", "typed_offline"), name in ("offline", "typed_offline")
    samples = round(session.unit_seconds * SAMPLE_RATE)
    silence = quiet(session, len(units), samples) if is_typed else None
    text = (Span("unit", tokens(codec, typed_text(session))),) if is_typed and "ends" in session.info else ()
    if is_offline:
        sound = silence[:1] if is_typed else np.stack([unit.audio for unit, *_ in units[: end + 1]])
        start, *screen, audio = codec.encode_unit(Unit(sound, units[0][0].views))
        yield (start, *screen, Span("audio", audio.ids * len(sound), sound), *text), *units[end][1:]
        return
    for k, (unit, *answer) in enumerate(units):
        arrived = codec.encode_unit(Unit(silence[k] if is_typed else unit.audio, unit.views, unit.result if results else None))
        yield arrived + (text if k == end else ()), *answer


def close(codec: Codec) -> Span:
    return Span("unit", tokens(codec, UNIT_END))


def _write(name: str, session: Session, folder: Path, codec: Codec, views: Views) -> tuple[list[Span], list[int]]:
    spans = [*codec.prefix()]
    for arrived, reply, learned in turns(name, session, folder, codec, views):
        spans += [*arrived, *(replace(span, learned=learned) for span in codec.encode_reply(reply)), close(codec)]
    return spans, [token if span.part in WRITTEN and span.learned else IGNORE for span in spans for token in span.ids]


def live(session: Session, folder: Path, codec: Codec, views: Views) -> tuple[list[Span], list[int]]:
    return _write("live", session, folder, codec, views)


def typed(session: Session, folder: Path, codec: Codec, views: Views) -> tuple[list[Span], list[int]]:
    return _write("typed", session, folder, codec, views)


def offline(session: Session, folder: Path, codec: Codec, views: Views) -> tuple[list[Span], list[int]]:
    return _write("offline", session, folder, codec, views)


def typed_offline(session: Session, folder: Path, codec: Codec, views: Views) -> tuple[list[Span], list[int]]:
    return _write("typed_offline", session, folder, codec, views)


LAYOUTS = ("live", "typed", "offline", "typed_offline")
