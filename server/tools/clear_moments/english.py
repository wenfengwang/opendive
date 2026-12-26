"""Where a step is really settled in an English request, by the last section of docs/design/clear-moments.md. Marks only ever move to a later word."""

import re
from typing import Any

from clear_moments.steps import COMMANDS, DATE, ENTERS, OPENS, SUBMENU, TIME, computes

PAUSE, BREAK, NEAR = 1.0, 0.5, 8
VERBS = set(
    "accept add adjust align allow apply archive assign attach autofit average bold bookmark bring browse calculate cancel capitalize capture center "
    "change check choose clear click close collapse combine compute confirm connect convert copy count create crop cross customize cut decrease define "
    "delete deselect disable disconnect display download drag draw duplicate edit embed enable enlarge enter erase expand export extend extract fill "
    "filter find fit fix format freeze get give go grab group hide highlight import increase indent insert install italicize justify keep label "
    "launch left-align list lock lower make mark maximize merge minimize move mute name navigate open paste pick pin place play press print proceed "
    "protect pull push put reduce refresh reject reload remove rename reopen reorder replace reply reset resize restart restore resume return revert "
    "right-align rotate save schedule scroll search see select send set share shift show shrink skip sort split start stop strike submit subscribe sum "
    "summarize swap switch take tap title toggle translate trim turn type uncheck underline undo ungroup unhide uninstall unlock unmute unpin "
    "unsubscribe untick update upload use view visit widen wrap write zip zoom".split()
)
NOUNS = set(
    "average bold center change check copy count crop cut display download draw export fill filter fit format group highlight label list lock mark name "
    "paste pin place print return save schedule share shift show sort split start stop sum tap title trim type update use view zip zoom".split()
)
GENERIC = set("ask choose click close double drag enter find go hold look open pick press right scroll select show switch take type use".split())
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
NARROWS = {"about", "from", "of", "than", "without"}
DETAILS = (WHERE | NARROWS) - {"into", "onto", "to"}
NEXT = {"and", "before", "but", "so", "then", "until", "when", "while"}
OPENERS = NEXT | FILLERS | set("also can could don't first i i'd just let's me next not now or please should to we would".split())
STARTS = OPENERS | AFTER | WHERE | DETERMINERS | {"it", "it's", "no", "that's", "there", "there's"}
PRONOUNS = {"that", "these", "this", "those"}
OBJECTS = DETERMINERS | {"all", "everything", "it", "them"}
ASIDES = {"also", "finally", "lastly", "please", "sure", "thanks", "then", "yeah", "yep", "yes"}
HERE = {"current", "here", "highlighted", "it", "selected", "them", "these", "this"}
NEW = {"a", "an", "another", "new", "some"}
HOLDERS = set("app book calendar deck document drive file folder page presentation program sheet slide spreadsheet tab talk window workbook".split())
PLAIN = HOLDERS | set("button cell column feature icon line list menu number option part row setting table text thing value way whole word".split())
COMMON = {word.rstrip("s") for word in DETERMINERS | AFTER | WHERE | GENERIC | HOLDERS | {"new"}}
NUMBERS = {word: str(n) for n, word in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen".split())}
ORDINALS = {word: str(n) for n, word in enumerate("first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth".split(), 1)}
HOURS = "twelve one two three four five six seven eight nine ten eleven".split()
TEENS = "thirteenth fourteenth fifteenth sixteenth seventeenth eighteenth nineteenth twentieth".split()
DAYS = [*ORDINALS, *TEENS, *(f"twenty {day}" for day in [*ORDINALS][:9]), "thirtieth", "thirty first"]
NUMBERABLE = set("chapter column number page pages paragraph paragraphs point row rows section sentence slide slides".split())
ROWS = {"cell", "cells", "row", "rows"}
NUMBERED = re.compile(r"\b(slide|page|paragraph|sentence|section|chapter|point) (\d+)\b", re.I)
CELLS = re.compile(r"\b([A-Z]{1,2})(\d+)\b")
ENDINGS = "csv|docx?|gz|html?|jpe?g|json|md|mp[34]|od[pst]|pdf|png|pptx?|txt|xlsx?|zip"
NAMES = re.compile(rf"[“\"]([^”\"]+)[”\"]|\b([\w'&-]+(?:[ _][\w'&-]+)*)\.(?:{ENDINGS})\b")
INNER = re.compile(
    r"\b(?:boxe?s?|cells?|charts?|columns?|headings?|images?|lines?|paragraphs?|pictures?|ranges?|rows?|sentences?|shapes?|text|title|words?)\b", re.I
)
INSIDE = re.compile(r"click into|drag|press ctrl\+a|select", re.I)
GOES = re.compile(r"(?:(?:double-|triple-|right-)?click|drag|go to|hold|open the file|scroll|select|shift|type)\b(?!.*\b(?:cancel|close|dialog)\b)", re.I)
SWITCHES = re.compile(r"\b(?:checkbox|toggle|switch|(?:turn|switch) it (?:on|off)|turn (?:on|off)|(?:en|dis)able)\b", re.I)
STATES = {"disabled", "enabled", "hidden", "off", "on", "showing", "shown", "visible"}
SETS = {"allow", "block", "check", "disable", "enable", "hide", "off", "on", "show", "stop", "uncheck"}
SENT = re.compile(r"\b(?:copy|move) to\.\.\.", re.I)
HALVES = {"am", "pm", "a.m", "p.m"}
PARTS = re.compile(r"\d+(?:[.,:]\d+)+|[a-z0-9]+")
CLOCK = re.compile(r"\b\d{1,2}:\d\d\b|\b\d{1,2} ?[ap]\.?m\b", re.I)
TYPED = re.compile(r'(?:type|enter)\b.*?["“](.+)["”]', re.I | re.S)
OPENED = re.compile(r"\b(?:for|of|in) the (?:chosen|new|open) \w+", re.I)
PLACES = {
    re.compile(r"\b(?:add|move|back) to (?:\w+ )?cart\b", re.I): {"cart", "basket", "bag"},
    re.compile(r"\bmove to (?:\w+ )?inbox\b", re.I): {"inbox", "back", "restore"},
    re.compile(r"\bsaved? for later\b", re.I): {"later", "saved", "list", "wishlist"},
}


def plain(word: dict[str, Any]) -> str:
    return word["text"].lower().strip(".,;:!?\"'")


def parts(text: str) -> set[str]:
    """The words and numbers in a text, without an s at the end."""
    return {part.rstrip("s") for part in PARTS.findall(text.lower())} - {""}


def said(words: list[dict[str, Any]], place: int, counted: set[str] = NUMBERABLE) -> set[str]:
    """The same for one word of the request. Numbers also as digits, for "slide two" and "the second slide", but not for "the one about it"."""
    word, before = plain(words[place]), {plain(word) for word in words[max(place - 5, 0) : place]}
    return parts(word) | ({ORDINALS[word]} if word in ORDINALS else {NUMBERS[word]} if word in NUMBERS and before & counted else set())


def is_verb(words: list[dict[str, Any]], place: int) -> bool:
    """Whether a word says what to do, such as "muting" in "muting the page", but not "sharing" in "audio sharing" or "print" in "the print range"."""
    word, before = plain(words[place]), plain(words[place - 1]) if place else ""
    takes = place + 1 < len(words) and plain(words[place + 1]) in OBJECTS
    if word in VERBS:
        return before not in DETERMINERS and (word not in NOUNS or takes or not before or before in OPENERS)
    return word.endswith("ing") and takes and not VERBS.isdisjoint({word[:-3], word[:-3] + "e", word[:-4]})


def begins(words: list[dict[str, Any]], place: int) -> bool:
    """Whether a word begins a sentence, by its capital letter or after a short break."""
    if not place or plain(words[place - 1]) in DETERMINERS | FILLERS | AFTER | WHERE or not (plain(words[place]) in STARTS or is_verb(words, place)):
        return not place
    if words[place]["text"][0].isupper() and (place + 1 == len(words) or words[place + 1]["text"][0].islower()):
        return True
    return words[place]["t"] - words[place - 1]["end"] >= BREAK and plain(words[place]) not in WHERE


def goes_on(words: list[dict[str, Any]], place: int) -> bool:
    """Whether the next word can still belong to the same phrase. It can't after a pause, or if it begins a sentence."""
    if place == len(words) - 1 or words[place + 1]["t"] - words[place]["end"] >= PAUSE:
        return False
    return plain(words[place + 1]) not in ASIDES and not begins(words, place + 1)


def clause(words: list[dict[str, Any]], place: int) -> int:
    """Where the clause begins that a word is in."""
    while place and plain(words[place - 1]) not in NEXT and not begins(words, place):
        place -= 1
    return place


def slides(text: str) -> set[str]:
    """The numbers of the slides and pages in a step. Once the user has said one, they can only add its title."""
    return {number for kind, number in NUMBERED.findall(text) if kind.lower() in {"page", "slide"}}


def only_a_verb(words: list[dict[str, Any]], place: int) -> bool:
    """Whether the user has said what to do, but not a word yet of what to do it with, such as "insert all the"."""
    if plain(words[place]) in PRONOUNS and (place == len(words) - 1 or plain(words[place + 1]) in AFTER | WHERE | NEXT):
        return False
    while place and plain(words[place]) in LEADING:
        place -= 1
    return is_verb(words, place) and (not place or plain(words[place - 1]) not in NAMING)


def first_name(words: list[dict[str, Any]], place: int) -> int:
    """The end of the next name, such as "shapes" in "insert all the symbol shapes from the sidebar"."""
    last = len(words) - 1
    if place == last or plain(words[place + 1]) in NEXT:
        return place
    place += 1
    while place < last and plain(words[place]) in LEADING:
        place += 1
    while goes_on(words, place) and plain(words[place + 1]) not in AFTER and not is_verb(words, place + 1):
        place += 1
    return place


def place_said(text: str, words: list[dict[str, Any]], place: int, details: set[str] = WHERE, every: bool = True) -> int:
    """The end of the phrases after a word that say more about it, such as "document" in "a comment for the text in the last paragraph of the document".

    With `every` unset, only those that can change to which app, file, tab or slide the step goes, and not "in the first row"."""
    end, own = place, parts(text) - COMMON - set().union(*(said(words, n) for n in range(place + 1)))
    while goes_on(words, end) and (then := first_name(words, end + 1)) > end + 1:
        word, phrase = plain(words[end + 1]), range(end + 1, then + 1)
        names = any(own & said(words, n) for n in phrase)
        if word not in details and not (names and ENTERS.match(text) and word in {"into", "onto", "to"}):
            break
        holds = word in {"in", "inside", "within"} and not INNER.search(" ".join(plain(words[n]) for n in phrase))
        if every or names or holds or word in NARROWS and place == end or any(plain(words[n]) in HOLDERS for n in phrase):
            place = then
        end = then
    return place


def phrase_end(text: str, words: list[dict[str, Any]], place: int, command: bool = False) -> int:
    """The end of the phrase that a word is in, such as "axis" for "angle" in "change the label angle of the Y axis to left diagonal"."""
    if plain(words[place]) in NEXT | {"it", "them"} or is_verb(words, place):
        return place
    numbers, every = slides(text), command or bool(INNER.search(text))
    while not numbers & said(words, place) and goes_on(words, place) and plain(words[place + 1]) not in AFTER | WHERE and not is_verb(words, place + 1):
        place += 1
    if not numbers & said(words, place):
        return place_said(text, words, place, DETAILS, every)
    title = parts(" ".join("".join(found) for found in NAMES.findall(text))) - COMMON
    title = max((n for n in range(place, min(place + NEAR, len(words))) if title & said(words, n)), default=place)
    end = place_said(text, words, title, DETAILS - {"about"}, every)
    return end if end > title else place


def name_said(text: str, words: list[dict[str, Any]], place: int) -> int:
    """The word at which the user says the names in a step, for those that they haven't begun with yet, such as "figures" in "open the bookings tab and copy
    the total to updated figures" for a step that opens the file “Updated figures”. A number is enough for a slide, and needed for a paragraph and a row."""
    things, rows = [said(words, n) for n in range(len(words))], [said(words, n, ROWS) for n in range(len(words))]
    names = [parts("".join(found)) - COMMON for found in ([] if TYPED.match(text) else NAMES.findall(text))]
    wanted = [(things, own - set().union(*(other for other in names if other is not own)) or own, slides(text)) for own in names]
    wanted += [(things, {number}, set()) for _, number in NUMBERED.findall(text) if number not in slides(text)]
    for column, row in CELLS.findall(text):
        wanted.append((rows, {row}, {(column + row).lower()}))
    for spoken, own, number in wanted:
        if own and not any(word & (own | number) for word in spoken[: place + 1]):
            enough = len(own) - (len(own) > 2)
            place = next((n for n in range(place + 1, len(words)) if spoken[n] & number or len(own & set().union(*spoken[: n + 1])) >= enough), place)
    return when_said(text, words, place)


def when_said(text: str, words: list[dict[str, Any]], place: int) -> int:
    """The same for the days and hours in a step, such as "seventh" in "for Wednesday the twenty seventh"."""
    spoken = " ".join(map(plain, words))
    wanted = [DAYS[int(day) - 1].replace(" ", "[ -]") for day in DATE.findall(text)]
    wanted += [f"(?:at|from|to|until) {HOURS[int(hour) % 12]}" for hour, _ in TIME.findall(text)]
    found = [re.search(rf"(?<![\w-]){phrase}\b", spoken) for phrase in wanted]
    return max([place, *(spoken.count(" ", 0, match.end()) for match in found if match)])


def decided(text: str, words: list[dict[str, Any]], place: int) -> int:
    """Where the user has also said where something goes, "on" or "off", and "am" or "pm". After the last word if they never say where it goes."""
    if SENT.search(text):
        place = next((n for n in range(place, len(words)) if plain(words[n]) in {"in", "inside", "into", "onto", "over", "to"}), len(words))
    if SWITCHES.search(text) and not any(plain(words[n]) in SETS for n in range(clause(words, place), place + 1)):
        ends = next((n for n in range(place, len(words)) if not goes_on(words, n) or plain(words[n]) in NEXT), place)
        place = next((n for n in range(place + 1, ends + 1) if plain(words[n]) in STATES), place)
    for step, names in PLACES.items():
        if step.search(text):
            place = next((n for n in range(place, len(words)) if plain(words[n]) in names), len(words))
    if CLOCK.search(text):
        place = next((n for n in range(place, min(place + NEAR + 1, len(words))) if plain(words[n]) in HALVES), place)
    return place


def typed(text: str, words: list[dict[str, Any]], place: int) -> int:
    """The last word that a text to type has in common with the request, such as "NUM" in "replace the numbers in the file with NUM", or for a formula the
    first one that says what it computes, such as "average"."""
    found, first = TYPED.match(text), {}
    for n, word in enumerate(words):
        for part in re.findall(r"[a-z0-9]+", plain(word)):
            first.setdefault(part, n)
    own = set(re.findall(r"[a-z0-9]+", found[1].lower())) - LEADING - AFTER - {"it"} if found else set()
    computed = [next((n for n, word in enumerate(words) if re.match(spoken, plain(word))), place) for spoken in computes(text, "en")]
    return max([place, *computed, *(first[part] for part in own & first.keys())])


def named(text: str, words: list[dict[str, Any]], place: int) -> int:
    """The last word of the step's own name if the user is in the middle of it, such as "projects" after "go to recent" for "click Recent projects".

    If they have said a word of it, a new phrase such as "from Dana" only counts for a number, such as "to 30" after "Set the volume"."""
    own = parts(text) - {verb.rstrip("s") for verb in VERBS} | {part.lower() for part in re.findall(r"\s([A-Z][a-z]+)", text)}
    own -= LEADING | AFTER | WHERE
    found = [own & said(words, n) for n in range(len(words))]
    at, others, begun, over = place + 1, 0, bool(found[place]), False
    while at < len(words) and others < 2 and words[at]["t"] - words[at - 1]["end"] < PAUSE and plain(words[at]) not in NEXT:
        if found[at] and (not over or any(part[0].isdigit() for part in found[at])):
            place, others, begun, over = at, 0, True, False
        elif is_verb(words, at):
            break
        elif plain(words[at]) in AFTER | WHERE and plain(words[at]) != "of":
            over = begun
        elif plain(words[at]) not in LEADING:
            others += 1
        at += 1
    label, spoken = [part.rstrip("s") for part in PARTS.findall(text.lower())], [plain(word).rstrip("s") for word in words]
    for n in (n for n, part in enumerate(label) if part == spoken[place] and part not in COMMON):
        same = next((m for m in range(len(label) - n + 1) if n + m == len(label) or place + m == len(words) or spoken[place + m] != label[n + m]))
        place = max([place, *(place + m for m in range(same) if label[n + m] not in COMMON)])
    return place


def meant(words: list[dict[str, Any]], place: int) -> int:
    """Where the user has said what something new is for, such as "row" in "add a comment to the second row", or "it" in "add a comment to it". After the
    last word if they never do, because they still could."""
    new = next((n for n in range(place, -1, -1) if plain(words[n]) in NEW or is_verb(words, n)), 0)
    if plain(words[new]) not in NEW | {"add", "insert"}:
        return place
    for n, word in enumerate(words):
        if plain(word) in HERE:
            return max(place, n)
        if n > new and plain(word) in WHERE and (end := first_name(words, n)) > n:
            return max(place, place_said("", words, end))
    return len(words)


def touched(words: list[dict[str, Any]], place: int, coming: list[str], before: list[str], since: int, listed: bool) -> int | None:
    """For a step that the user doesn't mention: the first word from this one on by which they have named something in it or in the steps up to the next
    one that they do mention. A verb such as "duplicate" only counts with its object. What a step before it was for doesn't count again."""
    own = set().union(*(parts(OPENED.sub("", step)) for step in coming)) - {word.rstrip("s") for word in LEADING | AFTER | WHERE | GENERIC | PLAIN}
    used = set().union(*map(parts, before)) if OPENS.match(coming[0]) else set()
    first = next((n for n in range(len(words)) if own & said(words, n) - (used if n <= since else set())), None)
    if first is None:
        return None
    if is_verb(words, first):
        first = next((n for n in range(first + 1, len(words)) if plain(words[n]) not in LEADING - PRONOUNS), first)
    if first > place:
        place = named(coming[-1], words, first)
        place = place if listed else phrase_end(" ".join(coming), words, place)
    numbers = slides(" ".join(coming))
    while own & said(words, place) and not numbers & said(words, place) and goes_on(words, place) and own & said(words, place + 1):
        place += 1
    if INSIDE.match(coming[0]) and not any(is_verb(words, n) and plain(words[n]) not in GENERIC for n in range(clause(words, place), place + 1)):
        return None
    return place


def is_command(steps: list[str]) -> bool:
    """Whether the last step is a command from an editing menu, or on the way to one, such as "open Align Text" after "open the menu Format"."""
    return bool(COMMANDS.match(steps[-1]) or len(steps) > 1 and SUBMENU.match(steps[-1]) and is_command(steps[:-1]))


def settled(text: str, words: list[dict[str, Any]], place: int, listed: bool, before: list[str]) -> tuple[int, int]:
    """The word at which the user has said what this step is about, and the one at which they have also said where something goes. `before` is the steps that
    are done before it."""
    place = typed(text, words, place)
    known = first_name(words, place) if only_a_verb(words, place) else place
    known = name_said(text, words, known)
    if not said(words, known) & slides(text):
        known = named(text, words, known)
    command = is_command([*before, text])
    if not listed:
        known = phrase_end(text, words, known, command)
    if command and not any(GOES.match(step) and not COMMANDS.match(step) for step in before):
        known = meant(words, known)
    return known, decided(text, words, known) if known < len(words) else known
