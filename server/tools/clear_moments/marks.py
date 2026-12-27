"""Lets an open model mark the word from which each step of a request is clear. English follows docs/design/clear-moments.md, and Mandarin the
narrower rule in docs/design/clear-moments-mandarin.md."""

import json
import re
import string
import urllib.request
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor, as_completed
from itertools import accumulate
from pathlib import Path
from typing import Any

from clear_moments import mandarin
from clear_moments.english import PAUSE
from clear_moments.later import later, wait

MODEL = {"name": "Qwen/Qwen3.6-35B-A3B-FP8", "version": "c653bba46dfa06e9658dcc0b0dc87fe4685f14a2", "license": "Apache-2.0"}
DESIGN = Path(__file__).parents[3] / "docs" / "design"
RULES = {"en": DESIGN / "clear-moments.md", "zh": DESIGN / "clear-moments-mandarin.md"}
ADDED = "\n## What the program adds\n"
TRIES = 3
THINK, PER_STEP, UNDO_THINK, SAID_THINK, OPEN_THINK = 8000, 500, 2000, 1500, 1000
BREATH, NEEDS_THINK, NEEDS_HEAT = 0.3, (400, 400, 600, 600, 600), 0.4
CONDITIONS = {"if", "unless", "whether"}
FINAL = re.compile(
    r"^(?:(?:double-)?click|tap|choose|select|press enter)\b"
    r"(?!.*\b(?:undo|cancel|search|checkbox|dropdown|radio|switch|toggle|input|field|box|dialog|to back|backward)\b)"
    r".*\b(?:delete|send|submit|publish|pay|shut down|sign out|log out|discard|don't save)\b"
    "|^(?:点击|双击|选择|按回车).*(?:删除|发送|提交|付款|支付|发布|注销|关机|重启|清空)", re.I,
)
HARD = re.compile(
    r"(?!(?:open|scroll|select)\b|right-click|.*\b(?:dropdown|radio|search|toggle)\b)(?:"
    r".*\b(?:apply to all|backspace|ctrl\+[vx]|cut|delete|fill (?:down|left|right|series|up)|(?:merge|merge and center|protect|split) cells?"
    r"|move (?:down|up)|paste|replace all|restore|slide (?:down|up|to (?:end|start))|sort (?:a|de)scending|(?:change|set)\b.*\bpermissions?)\b"
    r"|.*\bok\b.*\b(?:protect\w*|sort)\b|drag\b.*\b(?:file|folder|slide)\b.* to\b)", re.I,
)
LETTERS = [*string.ascii_lowercase, *(a + b for a in "abc" for b in string.ascii_lowercase)]

MARK = """Below are the rules for marking when each step of a spoken request becomes clear. Read them first, then mark one request.

<rules>
{rules}
</rules>

Screen: {screen}

History: {history}

Request:
{numbered}

Steps, in the order in which they are done:
{steps}

Mark every step by the rules. Use the numbers in the request. Mark only the start, the word that makes the step clear. Leave out stops, even if the user takes the step back later.

The steps were written down after the user had finished. Whoever works while the user is still talking doesn't know them. So check every mark: take only the words up to it, and finish them in another reasonable way, with another action, another value, another app or another thing on the screen. If the step is wrong or not needed then, the mark is too early. For example, "Mark the email from Dana" could go on with "as read". So marking it as spam isn't clear yet, although the email is.

If the user doesn't mention a step, and no word makes it certain before the later step that it is for is clear, write "with" and the letter of that later step. A verb alone, such as "change", "mark", "add" or "open", doesn't make any app, page or menu certain, even if it is already open.

Everything can be taken back, except for the steps that say "(cannot be undone)".

First write one line for each step, in the same order: its letter, and one or two short sentences that say which word makes it clear, and why the step is right however the user goes on from there. For text to type, that is the last word or character of the text, not the first. Decide each step once and don't go back over it.

Then write "Marks:" on a line of its own, and under it one line for each step, in the same order. For "Rename the dentist appointment to checkup", the whole answer has this form:

a: Only the calendar has a dentist appointment, so it is needed whatever the user wants to do with it.
b: The notification is only in the way of the appointment.
c: "Rename" and the appointment are known, so its title changes, whatever the new one is.
d: The text to type ends with "checkup".
e: Enter confirms the new title, which is complete now.

Marks:
a: start 4
b: with c
c: start 4
d: start 6
e: start 6"""

NARROW = """Below are the rules for marking the steps of a spoken request. Read them first, then mark one request.

<rules>
{rules}
</rules>

Screen: {screen}

Request:
{numbered}

Steps:
{steps}

Mark every step by the rules. Use the numbers in the request.

First write one short sentence for each step. Say which word is the last one that adds a detail to it, and which later words, if any, take it back, put it on hold or say to go ahead. For text to type, that is the last word or character of the text, not the first. A stop or a hold goes on every step it covers, even one that would be done by then, such as opening a field. Decide each step once and don't go back over it.

Then write "Marks:" on a line of its own, and under it one line for each step, in the same order, in this form:
a: start 3
b: start 6, stop 8
c: start 6, stop 7, start 11
d: never"""

UNDO = """Someone works on a computer for a user who said: {request}

These are the steps, in the order in which they are done:
{steps}

Which steps can't be taken back? Those are the steps that
- send, post, publish or share something, or submit a form
- delete something, or move it to the trash
- pay, order or book
- save over a file, or run a command that changes or removes files
- close something without saving, sign out, restart or shut down

A step that only prepares for one of these can be taken back, such as opening a dialog, typing a message or typing a command that hasn't been run yet. So can everything that is easily set back, such as a setting, a new tab or something in the cart.

Answer in JSON with the letters of the steps that can't be taken back."""

MENTIONED = """Someone works on a computer for a user who said: {request}

These are the steps, in the order in which they are done:
{steps}

Which of these steps does the user mention? A step is mentioned if the user names the thing that it acts on, or the text or value that it enters or chooses, even in other words.

A step isn't mentioned if it is only on the way to that, such as
- opening the app, page, menu, list or field that something is in, unless the user says that name themselves
- selecting the old text or value
- confirming with OK, Enter or Save, unless the user says so
- closing, scrolling, or clicking an empty place

Answer in JSON with the letters of the steps that the user mentions."""

OPEN = """Someone works on a computer for a user who said: {request}

On the screen: {screen}

Would they have to ask the user something before they can finish? That is so if
- two or more things on the screen fit the user's words equally well, and nothing says which one is meant, or
- a value that is needed is missing, such as a name, a time or an amount, and the user doesn't say where to look it up, such as in an email.

It is not so if the user only pauses, corrects themselves, talks to someone else, or tells them to wait or to stop. If the user corrects themselves, only what they say last counts.

Answer in JSON. "open" is true if they would have to ask, and false if not."""

NEEDS = """Somebody asks a computer for something. They say the first part, pause for a moment, and then say the second part. The computer already works while it listens.

First part: "{first}"
Second part: "{second}"

The computer does this step after the first part, before it hears the second one: {step}
{done}
- "needs": what one has to know to do exactly this step, in a few words: what is to be done, with which thing, in which place, with which value
- "in the first part": the words of the first part that say this, copied. An empty string if it doesn't say it.
- "in the second part": the words of the second part that this step already carries out or takes into account, and that the first part doesn't say, copied. Compare the step with the second part carefully: does it go to a place, take a thing, a number or a value, or do something that only the second part speaks of, maybe in other words or in another language? "Slide 1" is "the first slide", "Downloads" is 下载, and "A3:B19" are the rows 3 to 19. An empty string if there is nothing of the kind: if the step doesn't use the second part at all, it stays empty, even if the step can't be explained.
- "too early": true if somebody who has only heard the first part and sees the screen has to guess to do exactly this step, because only the second part says what to do, with which thing, in which place (program, folder, file, page, slide, sheet, paragraph, row, column or cells), with which value or how much. False if the first part is enough, even if the second part changes it or takes it back afterwards. Also false if the first part needs this step in any case: opening or showing a thing that it names, or a menu, a dialog or a field on the way.

Answer in JSON."""


def numbered(words: list[dict[str, Any]]) -> list[tuple[str, dict[str, Any]]]:
    """The words, pauses and the end as the model sees them, each with the mark that it stands for."""
    out: list[tuple[str, dict[str, Any]]] = []
    for place, word in enumerate(words):
        if place and word["t"] - words[place - 1]["end"] >= PAUSE:
            out.append(("(pause)", {"word": place - 1, "pause": True}))
        out.append((word["text"], {"word": place}))
    return [*out, ("(end)", {"word": len(words) - 1, "hold": True})]


def lettered(request: dict[str, Any]) -> str:
    return "\n".join(f"{letter}: {step['text']}{'' if step.get('undo', True) else ' (cannot be undone)'}" for letter, step in zip(LETTERS, request["steps"], strict=False))


def question(request: dict[str, Any], rules: str) -> str:
    said = "  ".join(f"{number} {text}" for number, (text, _) in enumerate(numbered(request["words"]), 1))
    if request["language"] == "zh":
        return NARROW.format(rules=rules, screen=request["screen"], numbered=said, steps=lettered(request))
    return MARK.format(rules=rules, screen=request["screen"], history=request.get("history") or "empty", numbered=said, steps=lettered(request))


def read(text: str, steps: int, last: int) -> list[dict[str, Any]] | None:
    """What the model wrote for each step: `number`, the word that makes it clear, or None if the step has no word of its own to wait for, `marked`,
    the whole mark, and `why`. If the step starts again after a stop, the last start counts. The result is None if the answer isn't in the right form."""
    parts = re.split(r"^\W*marks\W*$", text, flags=re.I | re.M)
    letters, found = LETTERS[:steps], {}
    for line in parts[-1].splitlines():
        if match := re.match(r"\W*([a-z]{1,2})\W*[:.]\W*(.+)", line.lower()):
            letter, value = match[1], re.sub(r"\(?\s*\bend\b\s*\)?", str(last), match[2])
            marks = re.findall(r"(start|stop|with) (?:at |step )?(\w+)|(never)", value)
            starts = [int(at) for kind, at, _ in marks if kind == "start" and at.isdigit() and 1 <= int(at) <= last]
            if letter not in letters or letter in found or not marks or len(starts) != sum(kind == "start" for kind, _, _ in marks):
                return None
            found[letter] = (max(starts, default=None), marks[0][1], ", ".join(f"{kind} {at}" if kind else never for kind, at, never in marks))
    if len(parts) < 2 or found.keys() != set(letters):
        return None
    why = dict(re.findall(r"^\W*(?:step )?([a-z]{1,2})[*\s]*[:.]\s*(.+)$", parts[-2], re.I | re.M))
    numbers: dict[str, int | None] = {}
    for letter in reversed(letters):
        numbers[letter] = found[letter][0] or numbers.get(found[letter][1])
    return [{"number": numbers[letter], "marked": found[letter][2], "why": why.get(letter, "").strip()} for letter in letters]


def conditional(words: list[dict[str, Any]]) -> int:
    """The place of the first word that makes the rest depend on something. Nobody can know yet what will be asked for."""
    return next((place for place, word in enumerate(words) if re.sub(r"\W", "", word["text"].lower()) in CONDITIONS), len(words))


def spot(quote: str, words: list[dict[str, Any]], first: int) -> int:
    """The last word of a text that was copied from the words from `first` on. If it isn't there like that, the last word of the request."""
    said, stops = "", []
    for word in words[first:]:
        said += re.sub(r"[\W_]", "", word["text"].lower())
        stops.append(len(said))
    text = re.sub(r"[\W_]", "", quote.lower())
    begins = said.find(text)
    return len(words) - 1 if begins < 0 else first + next(k for k, stop in enumerate(stops) if stop >= begins + len(text))


class Server:
    """An OpenAI-compatible server with the model, such as vLLM with `--reasoning-parser qwen3 --scheduling-policy priority`."""

    def __init__(self, url: str, priority: int = 0):
        self.url, self.priority = url, priority

    def post(self, path: str, body: dict[str, Any]) -> Any:
        request = urllib.request.Request(f"{self.url}/{path}", json.dumps(body).encode(), {"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=3600) as reply:
            return json.load(reply)

    def ask(self, text: str, tokens: int, seed: int, reason: int = 0, **more: Any) -> str:
        body = {
            "model": "qwen", "messages": [{"role": "user", "content": text}], "priority": self.priority, "seed": seed,
            "max_tokens": tokens + reason, "chat_template_kwargs": {"enable_thinking": reason > 0},
            **({"temperature": 1.0, "top_p": 0.95, "top_k": 20, "thinking_token_budget": reason} if reason else {"temperature": 0.0}), **more,
        }
        return self.post("v1/chat/completions", body)["choices"][0]["message"]["content"] or ""

    def pieces(self, text: str) -> list[int]:
        """Where each piece of the text ends that the model's tokenizer cuts it into. The server writes one character for every byte."""
        tokens = self.post("tokenize", {"model": "qwen", "prompt": text, "add_special_tokens": False, "return_token_strs": True})["token_strs"]
        return [len(text.encode()[:end].decode(errors="ignore")) for end in accumulate(map(len, tokens))]

    def values(self, text: str, kinds: dict[str, dict[str, Any]], tokens: int, reason: int, seed: int = 0, **more: Any) -> dict[str, Any]:
        """The answer to a short question that asks for a few values."""
        shape = {"type": "object", "required": [*kinds], "additionalProperties": False, "properties": kinds}
        form = {"type": "json_schema", "json_schema": {"name": "answer", "schema": shape}}
        for again in range(TRIES):
            try:
                return json.loads(self.ask(text, tokens, seed + 10 * again, reason, response_format=form, **more))
            except json.JSONDecodeError:
                continue
        raise ValueError("no readable answer")

    def value(self, text: str, name: str, kind: dict[str, Any], tokens: int, reason: int) -> Any:
        return self.values(text, {name: kind}, tokens, reason)[name]

    def letters(self, text: str, request: dict[str, Any], reason: int) -> set[str]:
        """The letters of the steps that a short question asks for."""
        letters = LETTERS[: len(request["steps"])]
        asked = text.format(request=" ".join(word["text"] for word in request["words"]), steps=lettered(request))
        return set(self.value(asked, "steps", {"type": "array", "items": {"enum": letters}, "maxItems": len(letters)}, 40 + 8 * len(letters), reason))

    def final(self, request: dict[str, Any]) -> set[str]:
        """The letters of the steps that can't be taken back."""
        return self.letters(UNDO, request, UNDO_THINK)

    def mentioned(self, request: dict[str, Any]) -> list[bool]:
        """For each step whether the user says anything about it, or whether it is only on the way."""
        found = self.letters(MENTIONED, request, SAID_THINK)
        return [letter in found for letter in LETTERS[: len(request["steps"])]]

    def ambiguous(self, request: dict[str, Any]) -> bool:
        """Whether one would have to ask the user something before the request can be finished."""
        said = ("" if request["language"] == "zh" else " ").join(word["text"] for word in request["words"])
        return self.value(OPEN.format(request=said, screen=request["screen"]), "open", {"type": "boolean"}, 30, OPEN_THINK)

    def needs(self, request: dict[str, Any], places: list[dict[str, Any]]) -> list[int | None]:
        """For each step that would go out before a pause, the last word that it needs from what the user only says after it. None if it needs nothing.

        The question is asked twice, and three more times if one of the answers names such words. Two of the five have to call the step too early.
        """
        words, texts, space, out = request["words"], [step["text"] for step in request["steps"]], "" if request["language"] == "zh" else " ", []
        kinds = {name: {"type": "string"} for name in ("needs", "in the first part", "in the second part")} | {"too early": {"type": "boolean"}}
        for number, place in enumerate(places):
            out.append(None)
            cut = next((k for k in range(place["word"] + 1, len(words)) if words[k]["t"] - words[k - 1]["end"] >= BREATH), None)
            if place.get("hold") or cut is None:
                continue
            first, second = (space.join(word["text"] for word in part) for part in (words[:cut], words[cut:]))
            done = f"Before that, it did: {'; '.join(texts[max(0, number - 6) : number])}\n" if number else ""
            text, answers = NEEDS.format(first=first, second=second, step=texts[number], done=done), []
            for seed, reason in enumerate(NEEDS_THINK):
                if seed == 2 and not any(answer["in the second part"].strip() for answer in answers):
                    break
                answers.append(self.values(text, kinds, 600, reason, seed, temperature=NEEDS_HEAT))
            quotes = [answer["in the second part"] for answer in answers if answer["too early"] and answer["in the second part"].strip()]
            if len(quotes) >= 2:
                out[-1] = max(spot(quote, words, cut) for quote in quotes)
        return out

    def read(self, request: dict[str, Any], rules: str) -> list[dict[str, Any]]:
        count = len(request["steps"])
        for seed in range(TRIES):
            answer = self.ask(question(request, rules), 400 + 60 * count, seed, THINK + PER_STEP * count)
            if found := read(answer, count, len(numbered(request["words"]))):
                return found
        raise ValueError("no readable answer")

    def mark(self, request: dict[str, Any], rules: str) -> dict[str, Any]:
        plain, words = request | {"steps": [{"text": step["text"]} for step in request["steps"]]}, request["words"]
        waits, pieces = False, []
        try:
            final = self.final(plain) if any("undo" not in step for step in request["steps"]) else set()
            steps = [{"undo": letter not in final and not FINAL.match(step["text"])} | step for letter, step in zip(LETTERS, request["steps"], strict=False)]
            found, mentioned = self.read(request | {"steps": steps}, rules), self.mentioned(plain)
            if request["language"] == "zh":
                waits = mandarin.waits(words) or request.get("listed", False) and self.ambiguous(request)
                pieces = self.pieces("".join(word["text"] for word in words))
            places = finish(steps, request, found, mentioned, waits, pieces)
            needs = self.needs(request, places)
        except ValueError as error:
            return {"id": request["id"], "error": str(error)}
        shown = [{"mentioned": known, "marked": answer["marked"], "why": answer["why"]} for known, answer in zip(mentioned, found, strict=True)]
        shown = [more if word is None else more | {"needs": word} for more, word in zip(shown, needs, strict=True)]
        return {"id": request["id"], "waits": waits, "steps": [step | place | more for step, place, more in zip(steps, wait(places, needs), shown, strict=True)]}


def finish(
    steps: list[dict[str, Any]], request: dict[str, Any], found: list[dict[str, Any]], mentioned: list[bool], waits: bool, pieces: list[int]
) -> list[dict[str, Any]]:
    """The place at which each step goes out, from what the model answered. It asks nothing, so it can be done again when the programs have changed."""
    own = marked(steps, request, found, mentioned, waits)
    return later(own, request["words"], request["language"], request.get("listed", False), pieces)


def marked(steps: list[dict[str, Any]], request: dict[str, Any], found: list[dict[str, Any]], mentioned: list[bool], waits: bool) -> list[dict[str, Any]]:
    """Where the model marked each step, in the form that `later` takes. If the whole request waits, that is the end for every step."""
    words, language = request["words"], request["language"]
    said, late, out = numbered(words), conditional(words) if language == "en" else len(words), []
    for step, answer, known in zip(steps, found, mentioned, strict=True):
        mark = said[answer["number"] - 1][1] if answer["number"] else {}
        hard = not request.get("listed", False) and HARD.match(re.sub("“[^”]*”", "", step["text"]))
        if language == "zh" and not known and mark.get("hold"):
            mark = {}
        if waits or hard or not step["undo"] or mark.get("word", -1) >= late:
            mark = said[-1][1]
        out.append({"text": step["text"], "mentioned": known} | mark)
    return out


def mark_all(requests: list[dict[str, Any]], server: Server, parallel: int) -> Iterator[dict[str, Any]]:
    rules = {language: path.read_text(encoding="utf-8").partition(ADDED)[0].strip() for language, path in RULES.items()}
    with ThreadPoolExecutor(parallel) as pool:
        for done in as_completed([pool.submit(server.mark, request, rules[request["language"]]) for request in requests]):
            yield done.result()


def shown(request: dict[str, Any], steps: list[dict[str, Any]]) -> str:
    """One request as text, for people to check."""
    words = request["words"]
    lines = ["Said: " + "  ".join(f"{number} {text}" for number, (text, _) in enumerate(numbered(words), 1)), f"Screen: {request['screen']}"]
    if request.get("history"):
        lines.append(f"History: {request['history']}")
    for step in steps:
        if step.get("hold"):
            when = "at the end" + ("" if step["undo"] else ", because it can't be undone")
        else:
            when = f'at "{words[step["word"]]["text"]}"' + (" and a pause" if step.get("pause") else "")
        lines.append(f"- {step['text']}: {when}. {step['why']}")
    return "\n".join(lines)
