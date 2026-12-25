"""Pronunciation self-check: transcribe synthetic speech with a recognizer unrelated to the blue team (Whisper via
faster-whisper) and verify that the keywords were said.

A Chinese keyword counts as said if the transcript contains it or characters that match its expected toneless
pinyin. A homophone passes, but Mandarin "reset" (chóng zhì) misread as zhòng zhì and transcribed as "middle
finger" (zhōng zhǐ) fails. An English keyword counts as said when the transcript has the same word. Keywords
include those supplied by the caller and every interface word with a polyphonic character (pronounce.WORDS)
in the text. Besides keywords, more than `max_error` of the text's words or syllables missing or wrong
(insertions such as fillers ignored) fails the check. How a recognizer writes numbers, compounds and characters that
sound the same makes no difference (compare.py).
"""

import importlib.util
import os
import threading
from dataclasses import asdict, dataclass

import numpy as np

from . import pronounce
from .compare import pair
from .realism import align, normalize


@dataclass(frozen=True)
class Check:
    passed: bool | None
    heard: str = ""
    keywords: tuple[str, ...] = ()
    missing: tuple[str, ...] = ()
    error: float = 0.0
    attempts: int = 0
    checker: str = ""

    def to_json(self) -> dict:
        return asdict(self)


UNCHECKED = Check(passed=None)


def _readings(char: str) -> set[str]:
    from pypinyin import Style, pinyin

    return set(pinyin(char, style=Style.NORMAL, heteronym=True)[0])


def _expected(word: str) -> list[str]:
    if word in pronounce.WORDS:
        return pronounce.WORDS[word][0].split()
    from pypinyin import Style, lazy_pinyin

    return lazy_pinyin(word, style=Style.NORMAL)


def said(keyword: str, heard: str, lang: str) -> bool:
    if lang == "en":
        return all(w in normalize(heard, "en") for w in normalize(keyword, "en"))
    chars = normalize(heard, "zh")
    if keyword in "".join(chars):
        return True
    want = _expected(keyword)
    readings = [_readings(c) for c in chars]
    return any(all(want[j] in readings[i + j] for j in range(len(want))) for i in range(len(readings) - len(want) + 1))


def keywords_for(text: str, lang: str, extra: tuple[str, ...] = ()) -> tuple[str, ...]:
    found = pronounce.find(text) if lang == "zh" else []
    return tuple(dict.fromkeys([*extra, *found]))


def verify(text: str, heard: str, lang: str, extra: tuple[str, ...] = (), max_error: float = 0.34) -> Check:
    words = keywords_for(text, lang, extra)
    missing = tuple(k for k in words if not said(k, heard, lang))
    ref, got = pair(text, heard, lang)
    ops = align(ref, got)
    error = sum(op in ("sub", "del") for op, _, _ in ops) / max(1, len(ref))
    return Check(passed=not missing and error <= max_error, heard=heard, keywords=words, missing=missing, error=round(error, 3))


class Checker:
    name = "none"

    def transcribe(self, audio: np.ndarray, lang: str) -> str:
        raise NotImplementedError


class WhisperChecker(Checker):
    """faster-whisper (CTranslate2), language forced, greedy, no previous-text conditioning."""

    def __init__(self, model: str | None = None, device: str | None = None):
        self.model_name = model or os.environ.get("VOICES_CHECK_MODEL", "large-v3-turbo")
        self.name = f"whisper-{self.model_name}"
        self.device = device or os.environ.get("VOICES_CHECK_DEVICE", "auto")
        self._model = None
        self._lock = threading.Lock()

    def transcribe(self, audio: np.ndarray, lang: str) -> str:
        with self._lock:
            if self._model is None:
                from faster_whisper import WhisperModel

                self._model = WhisperModel(self.model_name, device=self.device, compute_type="auto")
            prompt = "以下是普通话的句子。" if lang == "zh" else None
            segments, _ = self._model.transcribe(
                np.asarray(audio, dtype=np.float32), language=lang, beam_size=1, temperature=0.0, condition_on_previous_text=False,
                initial_prompt=prompt, vad_filter=False,
            )
            return "".join(s.text for s in segments).strip()


def default_checker() -> Checker | None:
    if os.environ.get("VOICES_CHECK", "on") == "off" or importlib.util.find_spec("faster_whisper") is None:
        return None
    return WhisperChecker()


def run(checker: Checker, audio: np.ndarray, text: str, lang: str, extra: tuple[str, ...] = ()) -> Check:
    heard = checker.transcribe(audio, lang)
    result = verify(text, heard, lang, extra)
    return Check(**{**result.to_json(), "checker": checker.name})
