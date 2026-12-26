"""Moves marks to where a step is really settled, by the last sections of docs/design/clear-moments.md and clear-moments-mandarin.md. It never moves them
to an earlier word."""

import re
from typing import Any

from clear_moments import mandarin

PAUSE, NEAR = 1.0, 8
VERBS = set(
    "accept add adjust align allow apply archive assign attach bring browse calculate cancel capture change check choose clear click close "
    "collapse combine compute confirm connect convert copy create crop customize cut decrease delete deselect disable disconnect download drag "
    "draw edit enable enlarge enter erase expand export extend extract fill filter find fix freeze get give go hide highlight import increase "
    "indent insert install italicize keep launch lock lower make mark maximize merge minimize move mute navigate open paste pick pin play "
    "press print proceed pull push put reduce refresh reject reload remove rename reopen reorder replace reply resize restart restore resume "
    "return revert rotate save schedule scroll search see select send set share show shrink skip sort split start stop submit subscribe "
    "summarize swap switch take tap toggle translate trim turn type uncheck undo ungroup unhide uninstall unlock unmute unpin unsubscribe "
    "untick update upload use view visit widen wrap write zoom".split()
)
DETERMINERS = set("a an another any each every her his its my our some that the their these this those your".split())
NAMING = DETERMINERS | set("as at by called click choose for from hit in named of on pick press select tap titled under with".split())
FILLERS = {"actually", "ah", "er", "hmm", "know", "like", "oh", "okay", "sorry", "uh", "um", "well", "you"}
LEADING = DETERMINERS | FILLERS | set("all back both down for in into me new of off on one out through to up us".split())
AFTER = set(
    "about after and are as at before but by can during for from i if in into is of on onto or so than that then to under until using when where "
    "which while with".split()
)
WHERE = set(
    "above across after along at before behind below beneath beside between by for from in inside into near next of on onto over through to under "
    "underneath with within".split()
)
DETAILS = (WHERE | {"about", "than", "without"}) - {"to"}
NEXT = {"and", "before", "but", "so", "then", "until", "when", "while"}
HALVES = {"am", "pm", "a.m", "p.m"}
PARTS = re.compile(r"\d+(?:[.,:]\d+)+|[a-z0-9]+")
CLOCK = re.compile(r"\b\d{1,2}:\d\d\b|\b\d{1,2} ?[ap]\.?m\b", re.I)
TYPED = re.compile(r'(?:type|enter)\b.*?["“](.+)["”]', re.I | re.S)
SELECTS = re.compile(r"(?:drag (?:to select|from|across|over)|(?:double-|triple-)?click .* to select|drag .* to select|select the)\b", re.I)
PLACES = {
    re.compile(r"\b(?:add|move|back) to (?:\w+ )?cart\b", re.I): {"cart", "basket", "bag"},
    re.compile(r"\bsaved? for later\b", re.I): {"later", "saved", "list", "wishlist"},
}


def plain(word: dict[str, Any]) -> str:
    return word["text"].lower().strip(".,;:!?\"'")


def parts(text: str) -> set[str]:
    """The words and numbers in a text, without an s at the end."""
    return {part.rstrip("s") for part in PARTS.findall(text.lower())} - {""}


def is_verb(words: list[dict[str, Any]], place: int) -> bool:
    """Also for "muting the", but not for "audio sharing"."""
    word, follows = plain(words[place]), plain(words[place + 1]) if place + 1 < len(words) else ""
    return word in VERBS or word.endswith("ing") and follows in DETERMINERS | {"all", "it"} and not VERBS.isdisjoint({word[:-3], word[:-3] + "e", word[:-4]})


def only_a_verb(words: list[dict[str, Any]], place: int) -> bool:
    """Whether the user has said what to do, but not a word yet of what to do it with, such as "insert all the"."""
    while place and plain(words[place]) in LEADING:
        place -= 1
    before = plain(words[place - 1]) if place else ""
    return is_verb(words, place) and before not in NAMING


def first_name(words: list[dict[str, Any]], place: int) -> int:
    """The end of the next name, such as "shapes" in "insert all the symbol shapes from the sidebar"."""
    last = len(words) - 1
    if place == last or plain(words[place + 1]) in NEXT:
        return place
    place += 1
    while place < last and plain(words[place]) in LEADING:
        place += 1
    while place < last and plain(words[place + 1]) not in AFTER | VERBS and words[place + 1]["t"] - words[place]["end"] < PAUSE:
        place += 1
    return place


def place_said(words: list[dict[str, Any]], place: int, details: set[str] = WHERE) -> int:
    """The end of the phrases that say where, such as "document" in "a comment for the text in the last paragraph of the document"."""
    while place < len(words) - 1 and plain(words[place + 1]) in details:
        end = first_name(words, place + 1)
        if end <= place + 1:
            break
        place = end
    return place


def phrase_end(words: list[dict[str, Any]], place: int) -> int:
    """The end of the phrase that a word is in, such as "axis" for "angle" in "change the label angle of the Y axis to left diagonal"."""
    if plain(words[place]) in NEXT | VERBS:
        return place
    while place < len(words) - 1 and plain(words[place + 1]) not in AFTER | VERBS | WHERE and words[place + 1]["t"] - words[place]["end"] < PAUSE:
        place += 1
    return place_said(words, place, DETAILS)


def selected(text: str, words: list[dict[str, Any]], place: int) -> bool:
    """Whether the user has said a word yet of what this step selects."""
    own = {word.rstrip("s") for word in re.findall(r"[a-z0-9]+", text.lower()) if word not in LEADING | AFTER | WHERE | VERBS | {"end", "it", "start"}}
    return bool(own & {part.rstrip("s") for word in words[: place + 1] for part in re.findall(r"[a-z0-9]+", plain(word))})


def decided(text: str, words: list[dict[str, Any]], place: int) -> int:
    """Where the user has also said where something goes, and "am" or "pm". After the last word if they never say where it goes."""
    for step, names in PLACES.items():
        if step.search(text):
            place = next((n for n in range(place, len(words)) if plain(words[n]) in names), len(words))
    if CLOCK.search(text):
        place = next((n for n in range(place, min(place + NEAR + 1, len(words))) if plain(words[n]) in HALVES), place)
    return place


def typed(text: str, words: list[dict[str, Any]], place: int) -> int:
    """The last word that a text to type has in common with the request, such as "NUM" in "replace the numbers in the file with NUM"."""
    found, first = TYPED.match(text), {}
    for n, word in enumerate(words):
        for part in re.findall(r"[a-z0-9]+", plain(word)):
            first.setdefault(part, n)
    own = set(re.findall(r"[a-z0-9]+", found[1].lower())) - LEADING - AFTER - {"it"} if found else set()
    return max([place, *(first[part] for part in own & first.keys())])


def named(text: str, words: list[dict[str, Any]], place: int) -> int:
    """The last word of the step's own name if the user is in the middle of it, such as "projects" after "go to recent" for "click Recent projects".

    If they have said a word of it, a new phrase such as "from Dana" only counts for a number, such as "to 30" after "Set the volume"."""
    own = parts(text) - {verb.rstrip("s") for verb in VERBS} | {part.lower() for part in re.findall(r"\s([A-Z][a-z]+)", text)}
    own -= LEADING | AFTER | WHERE
    found = [own & parts(word["text"]) for word in words]
    at, others, said, over = place + 1, 0, bool(found[place]), False
    while at < len(words) and others < 2 and words[at]["t"] - words[at - 1]["end"] < PAUSE and plain(words[at]) not in NEXT:
        if found[at] and (not over or any(part[0].isdigit() for part in found[at])):
            place, others, said, over = at, 0, True, False
        elif plain(words[at]) in VERBS:
            break
        elif plain(words[at]) in AFTER | WHERE and plain(words[at]) != "of":
            over = said
        elif plain(words[at]) not in LEADING:
            others += 1
        at += 1
    return place


def settled(text: str, words: list[dict[str, Any]], place: int, listed: bool = True) -> tuple[int, int]:
    """The word at which the user has said what this step is about, and the one at which they have also said where something goes."""
    place = typed(text, words, place)
    known = first_name(words, place) if only_a_verb(words, place) else place
    if SELECTS.match(text) and not selected(text, words, known):
        known = place_said(words, known)
    known = named(text, words, known)
    if not listed:
        known = phrase_end(words, known)
    return known, decided(text, words, known)


def later(steps: list[dict[str, Any]], words: list[dict[str, Any]], language: str, listed: bool = False) -> list[dict[str, Any]]:
    """The place at which each step goes out: {"word": 7}, with "pause" if only the pause after the word makes it clear, or with "hold" at the end.

    Each step has its own place in the same form, or none if it has to wait for a later step, and `mentioned`. A step that the user doesn't mention
    goes together with the next one that they do mention. No step goes before the one above it. `listed` says that the model knew everything there
    is on the screen, so that it could tell whether only one thing fits.
    """
    end = (len(words), False)
    following, places = end, []
    for step in reversed(steps):
        own = None if "word" not in step else end if step.get("hold") else (step["word"], step.get("pause", False))
        known = own
        if own not in (None, end):
            about, where = mandarin.settled(step["text"], words, own[0], listed) if language == "zh" else settled(step["text"], words, own[0], listed)
            known = (about, False) if about > own[0] else own
            own = (where, False) if where > known[0] else known
        if step["mentioned"] and own:
            following = known
        places.append(own if step["mentioned"] and own else max(own or following, following))
    out, at = [], (-1, False)
    for place in reversed(places):
        at = max(at, place)
        out.append({"word": len(words) - 1, "hold": True} if at >= end else {"word": at[0]} | ({"pause": True} if at[1] else {}))
    return out
