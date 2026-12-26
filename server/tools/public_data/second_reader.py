"""Lets a second open model say what is wrong with a request that the first one wrote for a recorded task.

An objection has a kind and says what it is about. The kinds are the keys of ALONE. The first two questions see everything
at once and object to far more than is wrong, so each objection is then looked at alone (`unfounded`).
"""

import difflib
import json
import re
from collections.abc import Callable

from public_data.wording_checks import names, plain

Ask = Callable[..., dict]
Objection = tuple[str, str]

COMPARE = """Someone wants a computer to do something. NOTE is how another person wrote it down. It may read like a manual and have mistakes. TYPED is what was typed while doing it, in order, sometimes only the first letters. REQUEST is what the person says to the computer{language}.

NOTE: {goal}
TYPED: {typed}
STEPS that were really done, as another model describes them: {steps}
REQUEST: {request}

Go through NOTE from beginning to end. For every thing it asks for, write one entry in "parts":
- "note": the words of NOTE, shortened.
- "request": the words of REQUEST that ask for it, or empty.
- "verdict": "same" if somebody who hears only REQUEST would do this and get the same result; "left out" if they would not know about it; "different" if they would do something else, for example with another name, number, date, place or order.
It is "same" when other words mean the same thing, when a spelling mistake is corrected, when a detail comes from TYPED, and when REQUEST gives the result but not which button to press, which menu to open or where to scroll. Greetings, reasons and explanations in NOTE are not things it asks for.

Then:
- "added": things REQUEST asks for, or programs, files and places it names, that are not in NOTE, TYPED or STEPS.
- "outcomes": what STEPS led to in the end: everything that was changed, created, chosen, sent, saved, deleted or looked up, with its names and values. Leave out the way there: opening programs, menus, windows and pages, searching, scrolling, selecting, confirming, and whatever was tried and undone. For each outcome give "verdict": "asked" if REQUEST asks for it; "open" if REQUEST leaves this choice open, so that anything of the kind would do; "not asked" if somebody who hears only REQUEST would not do it, or would do it with another option, name, number, file or place.
- "clear": "yes" if NOTE says plainly what is wanted, "no" if it contradicts itself, or if a part of it makes no sense or can only be guessed at. Mistakes in spelling and grammar are fine.
{check}- "private": an email address, phone number, account name, home address or the name of a private person in REQUEST. Famous people, companies, products and file names are fine.
- "natural": "yes" if a person could say REQUEST to a computer like this, "no" if it is broken or makes no sense.

Answer in JSON, with empty lists where there is nothing."""

TYPED = """- "typed": one entry for each of these texts that were typed: {texts}. "follows" if somebody who hears only REQUEST would type this or something with the same effect, for example a command, a formula or a search word that REQUEST leads to. "unknown" if it is content that nobody could guess from REQUEST, such as another number, a name, a title or a sentence.
"""

TRANSLATE = """Someone says this to a computer, in Chinese:

{request}

Translate it into English, word for word where possible. For functions, tools, menus and settings use the names that the English version of such software has for exactly these Chinese words. Don't correct or add anything. Answer in JSON."""

SAME = """Two notes describe a task on a computer. A is the original, often clumsy and with mistakes. B says it in other words.

A: {goal}
B: {back}
Typed while doing the task: {typed}
Names that are on the screen: {names}

Would somebody who follows B do the same things as somebody who follows A? Look at every function, tool, option, object, name, number, date, place, position, and at the order. Other words for the same thing are fine. So are corrected mistakes, details that were typed or are on the screen, and leaving out greetings, reasons, and which button or menu to click.

List in "different" only what would lead to another result or to another function, each as: words of A -> words of B. Give an empty list if there is nothing. Answer in JSON."""

LOST = """Two notes describe a task on a computer. A is the original, often clumsy and with mistakes. B says it in other words.

A: {goal}
B: {back}
Typed while doing the task: {typed}

These words of A are not in B: {words}

Give a verdict for each of them, in this order:
- "said": B says the same in another way.
- "not needed": a greeting, a reason, an explanation, or the way there: which menu, button, tab, window or page to go through, or that something gets clicked, selected, opened or confirmed. Also a mistake in A, and a word that is only another name for the thing that B asks for.
- "lost": with this word A says something that somebody who only has B would not know, for example which one, where it is, where from, where to, for whom, on which devices, how many, what kind, what colour, when, how, or one more thing to do.
Answer in JSON."""

LOOK = """Someone wants a computer to do something. NOTE is how another person wrote it down; it may read like a manual and have mistakes. TYPED is what was typed while doing it. STEPS is what was really done, in order, as another model describes it. It may be wrong in places, and some things may only have been tried and then undone or replaced. REQUEST is what the person says to the computer{language}.

NOTE: {goal}
TYPED: {typed}
STEPS: {steps}
REQUEST: {request}

Somebody who compared them quickly has this objection:
{objection}

Look at this objection alone. First write in "why", in one or two sentences, what NOTE, STEPS and REQUEST say about it, and quote the words of REQUEST that matter. Then give your "verdict":
- "unfounded": {unfounded}
- "right": everything else. If you are not sure, say "right".
Answer in JSON."""

ALONE = {
    "left out": ('NOTE says "{}", but REQUEST says nothing about it.', "REQUEST does ask for it, in whatever words. Or it is only a greeting, a reason, an explanation, or the way there, such as which button, menu, tab or page to go through or that something gets confirmed, and somebody who hears only REQUEST gets the same result without it."),
    "different": ("NOTE says one thing and REQUEST another: {}", "somebody who does what REQUEST says does what NOTE asks for and gets the same result. It is also unfounded if REQUEST is only more exact than NOTE, and STEPS or TYPED show that it was done exactly like that."),
    "added": ('REQUEST asks for "{}", but that is neither in NOTE nor in TYPED nor in STEPS.', "it is there in other words, or it is no extra thing to do but only a way of speaking."),
    "untold": ('This was typed, but nobody could know it from REQUEST: "{}"', "somebody who hears only REQUEST would type this or something with the same effect, such as a command, a formula or a search word. It is also unfounded if it is part of a text that REQUEST gives, or if it was deleted or replaced later."),
    "unsaid": ('STEPS led to this, but REQUEST does not ask for it: "{}"', "REQUEST asks for it, in whatever words. Or it was only on the way, or it was undone or replaced later. Or REQUEST leaves this open, so that any choice of this kind would do, for example which search result gets opened. It is not unfounded if something was changed, added, removed, sent or switched on or off that nobody asked for."),
    "missing": ('The word "{}" in NOTE says something that REQUEST does not say.', "REQUEST says it in another way, or somebody who hears only REQUEST would do exactly the same things in the same place without this word."),
}

SKIPPED = set("""a an the of to in on at by for with and or but then after before that this these those there here it its is are be was were been being am as from into onto within your my me i you we us our their them they he she his her him who which what when where how while
please help want wants wanted would like need needs can could should will shall may might must let lets so if also finally firstly secondly thirdly next now just make sure using use used do does did done doing have has had having get gets getting go goes going not no
click clicking clicked select selecting selected choose choosing chosen press pressing tap enter entering input button icon menu option options tab dialog box window pop popup interface bar section step steps following successfully corresponding relevant respectively process operation perform task user computer finish complete completed completing i'm i'd it's don't can't""".split())
FEW = {"type": "array", "maxItems": 5, "items": {"type": "string", "maxLength": 160}}


def thing(**fields: dict) -> dict:
    return {"type": "object", "required": list(fields), "additionalProperties": False, "properties": fields}


def text(longest: int) -> dict:
    return {"type": "string", "maxLength": longest}


def objections(ask: Ask, task: dict, said: str, done: list[str], typed: list[str]) -> list[Objection] | None:
    """What the reader finds when it compares the goal, the steps and the request. None if the goal is unclear, the request has
    private details or nobody would talk like this. `typed` has the texts that neither the goal nor the request gives."""
    shape = {
        "parts": {"type": "array", "minItems": 1, "maxItems": 25, "items": thing(note=text(200), request=text(200), verdict={"enum": ["same", "left out", "different"]})},
        "added": FEW,
        "outcomes": {"type": "array", "maxItems": 14, "items": thing(what=text(160), verdict={"enum": ["asked", "open", "not asked"]})},
        "clear": {"enum": ["yes", "no"]},
    }
    if typed:
        shape["typed"] = {"type": "array", "minItems": len(typed), "maxItems": len(typed), "items": thing(text=text(200), verdict={"enum": ["follows", "unknown"]})}
    shape |= {"private": FEW, "natural": {"enum": ["yes", "no"]}}
    question = COMPARE.format(**_shown(task, said, done), language=_language(task), check=TYPED.format(texts=_quoted(typed, 200)) if typed else "")
    found = ask([], question, thing(**shape), tokens=2500)
    if not found or found["clear"] == "no" or found["private"] or found["natural"] == "no":
        return None
    parts = [("left out", part["note"]) for part in found["parts"] if part["verdict"] == "left out"]
    parts += [("different", f'"{part["note"]}" -> "{part["request"]}"') for part in found["parts"] if part["verdict"] == "different"]
    parts += [("added", what) for what in found["added"]] + [("untold", item["text"]) for item in found.get("typed", []) if item["verdict"] == "unknown"]
    return parts + [("unsaid", item["what"]) for item in found["outcomes"] if item["verdict"] == "not asked"]


def objections_to_meaning(ask: Ask, task: dict, said: str, done: list[str]) -> list[Objection]:
    """A Mandarin request is translated back without the goal, and only then compared with it. Each word of the goal that is gone is asked about."""
    english = ask([], TRANSLATE.format(request=said), thing(english=text(1500)), tokens=700).get("english") if task["lang"] == "zh" else said
    if not english:
        return [("missing", task["goal"])]
    shown = {"goal": task["goal"], "back": english, "typed": _quoted(task["typed"], 200) or "nothing"}
    answer = ask([], SAME.format(**shown, names="; ".join(done)[:2500]), thing(different={"type": "array", "maxItems": 6, "items": text(200)}), tokens=500)
    found = [("different", what) for what in answer.get("different", [task["goal"]])]
    if words := gone(task["goal"], english, said)[:16]:
        item = thing(word=text(40), verdict={"enum": ["said", "not needed", "lost"]})
        answer = ask([], LOST.format(**shown, words=", ".join(words)), thing(words={"type": "array", "minItems": len(words), "maxItems": len(words), "items": item}), tokens=900)
        found += [("missing", word["word"]) for word in answer.get("words", [{"word": word, "verdict": "lost"} for word in words]) if word["verdict"] == "lost"]
    return found


def unfounded(ask: Ask, task: dict, said: str, done: list[str], objection: Objection) -> bool:
    """Whether a model calls an objection unfounded when it looks at nothing else. A name that the request lacks is always right."""
    kind, what = objection
    if kind in ("left out", "different", "missing"):
        about = what.split(" -> ")[0]
        if any(re.search(rf"\b{re.escape(name)}\b", about) and plain(name) not in plain(said) for name in names(task["goal"])):
            return False
    reason, enough = ALONE[kind]
    question = LOOK.format(**_shown(task, said, done), language=_language(task), objection=reason.format(what), unfounded=enough)
    return ask([], question, thing(why=text(500), verdict={"enum": ["unfounded", "right"]}), tokens=400).get("verdict") == "unfounded"


def gone(goal: str, *others: str) -> list[str]:
    """Words of the goal that have no relative in the other texts."""
    have = {_stem(word) for other in others for word in re.findall(r"[a-z0-9][a-z0-9']*", other.lower())}
    together = "".join(re.findall(r"[a-z0-9]+", " ".join(others).lower()))
    words = [word for word in dict.fromkeys(re.findall(r"[a-z][a-z']*[a-z]", goal.lower())) if word not in SKIPPED and _stem(word) not in have]
    return [word for word in words if not (len(word) > 3 and word in together or len(word) > 4 and difflib.get_close_matches(_stem(word), have, 1, 0.8))]


def _stem(word: str) -> str:
    return re.sub(r"(?:'s|ies|ing|ed|es|s|ly|e|y)$", "", word) if len(word) > 3 else word


def _quoted(texts: list[str], longest: int) -> str:
    return "; ".join(json.dumps(part.strip()[:longest], ensure_ascii=False) for part in texts if part.strip())


def _shown(task: dict, said: str, done: list[str]) -> dict:
    return {"goal": task["goal"], "typed": _quoted(task["typed"], 300) or "nothing", "steps": "; ".join(done)[:4000], "request": said}


def _language(task: dict) -> str:
    return ", in Chinese, with the names on the screen left as they are written there" if task["lang"] == "zh" else ""
