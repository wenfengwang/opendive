"""Finds the element a spoken or written description names by the text on it, without any model.

A description such as "the file build.sh in the file explorer sidebar" is scored against every element's text:
the share of the element's characters whose words appear in the description. Elements without text never match.
"""

import re

from .base import Element

WORD = re.compile(r"[\w.@/+-]+")


def _words(text: str) -> list[str]:
    return [w for w in WORD.findall(text.lower()) if w]


def match(description: str, elements: list[Element], *, threshold: float = 0.6) -> Element | None:
    named = set(_words(description))
    best: tuple[float, int, Element] | None = None
    for element in elements:
        words = _words(element.text)
        if not words:
            continue
        total = sum(len(w) for w in words)
        score = sum(len(w) for w in words if w in named) / total
        if score < threshold:
            continue
        key = (score, total)
        if best is None or key > best[:2]:
            best = (score, total, element)
    return None if best is None else best[2]
