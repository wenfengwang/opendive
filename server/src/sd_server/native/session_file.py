"""Sessions on disk: what arrives in each unit and what the model should write. docs/design/session-file.md defines every field."""

import argparse
import hashlib
import json
import math
import sys
import wave
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field, replace
from datetime import timedelta
from pathlib import Path, PurePosixPath
from typing import Any

import numpy as np
from PIL import Image

from .format import Codec, History, Reply, Result, ScreenTimer, Settings, Span, Unit, action_from_json, action_to_json

FORMAT = "opendive-session/1"
SPLITS = ("train", "dev", "test")
SAMPLE_RATE = 16_000
WORKERS = 16


def _require(ok: object, message: str) -> None:
    if not ok:
        raise ValueError(message)


def _require_path(path: object) -> None:
    _require(isinstance(path, str) and path, "a path is missing")
    _require(not PurePosixPath(path).is_absolute() and ".." not in PurePosixPath(path).parts, f"{path} leads out of the folder")


@dataclass(frozen=True)
class Source:
    name: str
    version: str
    license: str
    item: str | None = None

    def __post_init__(self):
        for value in (self.name, self.version, self.license, self.item or "-"):
            _require(isinstance(value, str) and value, "a source needs a name, a version and a license, all as text")


@dataclass(frozen=True)
class StoredUnit:
    """screen is the path of a picture and is only given when the picture has changed. learn is the weight of the reply in training, which ignores it with 0."""

    screen: str | None = None
    result: Result | None = None
    reply: Reply = Reply()
    info: dict[str, Any] = field(default_factory=dict)
    learn: float = 1

    def __post_init__(self):
        if self.screen is not None:
            _require_path(self.screen)
        _require(isinstance(self.reply.thought, str) and isinstance(self.reply.speech, str), "thought and speech are text")
        _require(isinstance(self.reply.speech_ends, bool), "speech_ends is true or false")
        _require(isinstance(self.info, dict), "info is an object")
        _require(isinstance(self.learn, (int, float)) and math.isfinite(self.learn), "learn is true, false or a number")


@dataclass(frozen=True)
class Session:
    id: str
    split: str
    sources: tuple[Source, ...]
    audio: str
    units: tuple[StoredUnit, ...]
    info: dict[str, Any] = field(default_factory=dict)
    unit_seconds: float = 1.0

    def __post_init__(self):
        _require(isinstance(self.id, str) and self.id, "id is missing")
        _require(self.split in SPLITS, f"split is one of {', '.join(SPLITS)}")
        _require(self.sources, "sources is empty")
        _require_path(self.audio)
        _require(self.units and self.units[0].screen, "the first unit has no screen")
        _require(isinstance(self.info, dict), "info is an object")
        _require(isinstance(self.unit_seconds, (int, float)) and self.unit_seconds > 0, "unit_seconds is a positive number")


def _fields(value: Any, what: str, required: set[str], optional: set[str]) -> dict[str, Any]:
    _require(isinstance(value, dict), f"{what} is an object")
    missing, unknown = required - value.keys(), value.keys() - required - optional
    _require(not missing, f"{what} lacks {', '.join(sorted(missing))}")
    _require(not unknown, f"{what} has no field {', '.join(sorted(unknown))}; extra fields go into info")
    return value


def _unit_to_json(unit: StoredUnit) -> dict[str, Any]:
    result, reply = unit.result, unit.reply
    fields = {
        "screen": unit.screen,
        "result": result and {"status": result.status} | ({"code": result.code} if result.code else {}),
        "thought": reply.thought,
        "action": reply.action and action_to_json(reply.action),
        "speech": reply.speech,
        "speech_ends": reply.speech_ends,
        "info": unit.info,
    }
    return {name: value for name, value in fields.items() if value} | ({} if unit.learn == 1 else {"learn": unit.learn})


def _unit_from_json(value: Any) -> StoredUnit:
    _fields(value, "a unit", set(), {"screen", "result", "thought", "action", "speech", "speech_ends", "learn", "info"})
    result, action = value.get("result"), value.get("action")
    return StoredUnit(
        screen=value.get("screen"),
        result=None if result is None else Result(**_fields(result, "a result", {"status"}, {"code"})),
        reply=Reply(value.get("thought", ""), None if action is None else action_from_json(action),
                    value.get("speech", ""), value.get("speech_ends", False)),
        info=value.get("info", {}),
        learn=value.get("learn", True),
    )


def to_json(session: Session) -> dict[str, Any]:
    return {
        "format": FORMAT,
        "id": session.id,
        "split": session.split,
        **({"info": session.info} if session.info else {}),
        "sources": [{name: text for name, text in asdict(source).items() if text} for source in session.sources],
        "unit_seconds": session.unit_seconds,
        "audio": session.audio,
        "units": [_unit_to_json(unit) for unit in session.units],
    }


def from_json(value: Any) -> Session:
    _fields(value, "a session", {"format", "id", "split", "sources", "unit_seconds", "audio", "units"}, {"info"})
    _require(value["format"] == FORMAT, f"format is not {FORMAT}")
    _require(isinstance(value["sources"], list) and isinstance(value["units"], list), "sources and units are lists")
    units = []
    for k, unit in enumerate(value["units"]):
        try:
            units.append(_unit_from_json(unit))
        except (TypeError, ValueError) as error:
            raise ValueError(f"unit {k}: {error}") from None
    sources = tuple(Source(**_fields(source, "a source", {"name", "version", "license"}, {"item"})) for source in value["sources"])
    return Session(value["id"], value["split"], sources, value["audio"], tuple(units), value.get("info", {}), value["unit_seconds"])


def read(path: str | Path) -> Iterator[Session]:
    with open(path, encoding="utf-8") as lines:
        for number, line in enumerate(lines, 1):
            try:
                yield from_json(json.loads(line))
            except ValueError as error:
                raise ValueError(f"{path}:{number}: {error}") from None


def write(path: str | Path, sessions: Iterable[Session]) -> None:
    """The list appears under its name only when it is complete."""
    part = Path(f"{path}.part")
    with open(part, "w", encoding="utf-8") as file:
        for session in sessions:
            file.write(json.dumps(to_json(session), ensure_ascii=False, allow_nan=False) + "\n")
    part.replace(path)


def read_audio(session: Session, folder: str | Path) -> np.ndarray:
    """One row of samples from -1 to 1 for each unit, with silence after the end of the recording."""
    try:
        with wave.open(str(Path(folder, session.audio)), "rb") as file:
            kind = file.getframerate(), file.getnchannels(), file.getsampwidth()
            _require(kind == (SAMPLE_RATE, 1, 2), f"{session.audio} is not 16 kHz, mono and 16 bits")
            samples = np.frombuffer(file.readframes(file.getnframes()), "<i2")
    except (OSError, EOFError, wave.Error) as error:
        raise ValueError(f"can't read {session.audio}: {error}") from None
    shape = len(session.units), round(session.unit_seconds * SAMPLE_RATE)
    _require(len(samples) <= shape[0] * shape[1], f"{session.audio} is longer than the session")
    return np.pad(samples, (0, shape[0] * shape[1] - len(samples))).reshape(shape).astype(np.float32) / 32768


def replay(session: Session, folder: str | Path, settings: Settings, views: Callable[[Path], tuple]) -> Iterator[tuple[Unit, Reply, float]]:
    """The session as History takes it. views cuts a picture file into the views of a Unit."""
    _require(session.unit_seconds == settings.unit_seconds, f"units of {session.unit_seconds} s, but the model uses {settings.unit_seconds} s")
    timer, screen = ScreenTimer(settings), None
    for k, (stored, audio) in enumerate(zip(session.units, read_audio(session, folder))):
        screen = stored.screen or screen
        yield Unit(audio, views(Path(folder, screen)) if timer.due(k, screen) else (), stored.result), stored.reply, stored.learn


def _pixels(path: Path) -> str | None:
    try:
        with Image.open(path) as picture:
            return hashlib.sha256(repr(picture.size).encode() + picture.convert("RGB").tobytes()).hexdigest()
    except Exception:
        return None


def _fault(session: Session, folder: Path, codec: Codec, prefix: tuple[Span, ...], pixels: dict[Path, str | None]) -> str | None:
    """The first thing that keeps a session from being used."""
    k, shown = None, None
    try:
        history = History(codec, prefix)
        for k, (unit, *answer) in enumerate(replay(session, folder, codec.settings, lambda path: ((path,),))):
            history.observe(unit)
            history.answer(*answer)
            screen = session.units[k].screen
            if screen and folder / screen != shown:
                _require(pixels[folder / screen], f"can't read {screen}")
                _require(pixels[folder / screen] != pixels.get(shown), f"{screen} is the same picture as before")
                shown = folder / screen
    except ValueError as error:
        return str(error) if k is None else f"unit {k}: {error}"
    return None


def _contents(session: Session, folder: Path, pixels: dict[Path, str | None]) -> Iterator[tuple[str, str]]:
    """What a test session must not share with any other."""
    for unit in session.units:
        if unit.screen:
            yield "picture", pixels[folder / unit.screen]
    if sound := read_audio(session, folder).tobytes().rstrip(b"\0"):
        yield "recording", hashlib.sha256(sound).hexdigest()
    for source in session.sources:
        if source.item:
            yield f"{source.name} item, {source.item}", ""


def check(lists: Iterable[str | Path], codec: Codec) -> list[str]:
    """What is wrong with these lists. Training and test lists have to be checked together, because they are compared."""
    codec = Codec(codec.tokenizer, replace(codec.settings, context=sys.maxsize))
    problems: list[str] = []
    sessions: dict[str, tuple[str, Path, Session]] = {}
    for path in map(Path, lists):
        listed = set()
        with open(path, encoding="utf-8") as lines:
            for number, line in enumerate(lines, 1):
                here = f"{path.name}:{number}"
                try:
                    session = from_json(json.loads(line))
                    first, folder, known = sessions.setdefault(session.id, (here, path.parent, session))
                    same = folder == path.parent and known == session
                    _require(same and session.id not in listed, f"the session at {first} is also called {session.id}")
                    listed.add(session.id)
                except ValueError as error:
                    problems.append(f"{here}: {error}")

    files = list({folder / unit.screen for _, folder, session in sessions.values() for unit in session.units if unit.screen})
    with ThreadPoolExecutor(WORKERS) as pool:
        pixels = dict(zip(files, pool.map(_pixels, files)))

    prefix = codec.prefix()
    used: dict[tuple[str, str], dict[str, str]] = defaultdict(dict)
    for here, folder, session in sessions.values():
        if fault := _fault(session, folder, codec, prefix, pixels):
            problems.append(f"{here}: {fault}")
            continue
        for content in _contents(session, folder, pixels):
            used[content].setdefault(session.split, here)
    for (what, _), places in used.items():
        if "test" in places:
            problems += [f"{places['test']}: the {split} session at {here} has the same {what}" for split, here in places.items() if split != "test"]
    return problems


def summary(sessions: Iterable[Session]) -> str:
    sessions = list(sessions)
    units = [unit for session in sessions for unit in session.units]
    counts = {
        "sessions": Counter(session.split for session in sessions),
        "language": Counter(session.info.get("language", "not given") for session in sessions),
        "units": Counter(next(iter(action_to_json(unit.reply.action))) if unit.reply.action else "speech only" if unit.reply.speech else "waiting"
                         for unit in units),
        "sources": Counter(text for session in sessions for text in {f"{s.name} {s.version} ({s.license})" for s in session.sources}),
    }
    rows = {name: ", ".join(f"{number} {value}" for value, number in count.most_common()) for name, count in counts.items()}
    rows["length"] = timedelta(seconds=round(sum(len(session.units) * session.unit_seconds for session in sessions)))
    return "\n".join(f"  {name}: {text}" for name, text in rows.items())


def main() -> None:
    parser = argparse.ArgumentParser(description="Check lists of sessions and count what is in them.")
    parser.add_argument("lists", type=Path, nargs="+")
    parser.add_argument("--tokenizer", type=Path, required=True, help="tokenizer.json of the base model")
    args = parser.parse_args()

    from transformers import PreTrainedTokenizerFast

    from .guesses import report

    problems = check(args.lists, Codec(PreTrainedTokenizerFast(tokenizer_file=str(args.tokenizer))))
    if problems:
        sys.exit("\n".join([*problems[:50], f"{len(problems)} problems"]))
    for path in args.lists:
        print(f"{path}\n{summary(read(path))}\n{report(read(path), path.parent)}")


if __name__ == "__main__":
    main()
