"""Moves marks to where a step is really settled, by the last sections of docs/design/clear-moments.md and clear-moments-mandarin.md. It never moves them
to an earlier word."""

from typing import Any

from clear_moments import english, mandarin
from clear_moments.steps import CLOSES, CONFIRMS, DATE, ENTERS, TIME


def later(steps: list[dict[str, Any]], words: list[dict[str, Any]], language: str, listed: bool, pieces: list[int]) -> list[dict[str, Any]]:
    """The place at which each step goes out: {"word": 7}, with "pause" if only the pause after the word makes it clear, or with "hold" at the end.

    Each step has its own place in the same form, or none if the model marked it with a later step or as never clear, and `mentioned`. A step that the user
    doesn't mention goes together with the next one that they do mention, or earlier at its own place if they have named something by then that it is for.
    No step goes before the one above it. `listed` says that the model knew everything there is on the screen, so that it could tell whether only one thing
    fits. `pieces` is where the words end in the text of a Mandarin request, by the model's tokenizer.
    """
    end, texts, settled = (len(words), False), [step["text"] for step in steps], []

    def said_by(text: str, place: int) -> int:
        return mandarin.name_said(text, words, place, pieces) if language == "zh" else english.name_said(text, words, place)

    for n, step in enumerate(steps):
        own = known = mark = None if "word" not in step else end if step.get("hold") else (step["word"], step.get("pause", False))
        if own not in (None, end):
            if language == "zh":
                about, where = mandarin.settled([step["text"], *texts], words, own[0], listed, pieces)
            else:
                about, where = english.settled(step["text"], words, own[0], listed, texts[:n])
            known = (about, False) if about > own[0] else own
            own = (where, False) if where > known[0] else known
        settled.append((known, own, mark))
    following, places, named = end, [], len(steps)
    for n, step in reversed([*enumerate(steps)]):
        known, own, mark = settled[n]
        if step["mentioned"]:
            named = n
            if own is None:
                known = own = max(following, (said_by(step["text"], following[0]), False)) if following < end else end
            following = known
        elif not own or own < following and CONFIRMS.search(step["text"]):
            own = following
        elif own < following:
            since = max((settled[m][1][0] for m in range(n) if steps[m]["mentioned"] and settled[m][1]), default=-1)
            coming = texts[n:] if CLOSES.match(step["text"]) else texts[n : named + 1]
            if language == "zh":
                place = mandarin.touched(words, own[0], coming, texts[:n], since, listed, pieces)
            else:
                place = english.touched(words, own[0], coming, texts[:n], since, listed)
            own = following if place is None else min(following, max(own, (place, False)))
        elif mark <= following < end and not (ENTERS.match(step["text"]) or DATE.search(step["text"]) or TIME.search(step["text"])):
            own = following
        places.append(own)
    out, at = [], (-1, False)
    for place in reversed(places):
        at = max(at, place)
        out.append({"word": len(words) - 1, "hold": True} if at >= end else {"word": at[0]} | ({"pause": True} if at[1] else {}))
    return out


def wait(places: list[dict[str, Any]], needs: list[int | None]) -> list[dict[str, Any]]:
    """The same places, but a step that needs a later word waits for it, and so does everything after that step."""
    out, at = [], -1
    for place, word in zip(places, needs, strict=True):
        at = max(at, -1 if word is None else word)
        out.append(place if place.get("hold") or place["word"] >= at else {"word": at})
    return out
