"""Says which recorded tasks and steps are not learned, and why. docs/research/public-data.md explains each rule.

A task with a reason is not used at all. A step with a reason stays in the history of its task but is not a target. Only the
first reason that fits is given.
"""

import json
import re
from collections import Counter
from pathlib import Path

from sd_server.native.format import KEYS

from public_data import entered, recorder, scrolled
from public_data.actions import joined, key_name, points, press
from public_data.tasks import load

LISTS = Path(__file__).resolve().parents[2] / "results" / "public_data"
SINGLE = {"click", "type", "keys", "scroll"}
EDGE, EDGE_SHARE = 0.0005, 0.2
REWORDED_FROM = "20241217"
MEANING, WORDS = 0.7, 0.2
JUDGED = "judged in a sample, kept for later checks"
SEVERAL = "several actions"
DOUBTFUL_SCROLL = -10
SHIFTED = 50
WIPES = {"ctrl+a", "ctrl+u", "ctrl+w", "ctrl+z", "ctrl+backspace", "cmd+a", "cmd+z", "backspace"}
HELD = {"ctrl", "alt", "cmd"}
KEY = "left|right|up|down|esc|delete"
KEY_NAMES = re.compile(
    rf"page_(?:up|down)|(?:caps|num|scroll)_lock|print_screen|media_(?:play|volume|next|prev)|(?:alt|cmd|ctrl|shift)_(?:l|r|gr)\b"
    rf"|(?:{KEY}){{2,}}|(?<=[\d)\]}}>\"*=])(?:{KEY})(?![a-z])",
    re.I,
)
PICKED = re.compile(r"(?<![\w./:@#%&+=-])([A-Za-z]{2,})\d(?![\w./:@%=()\[\]-])")
CAPS_LOCK = re.compile(r"(?<![A-Za-z])[a-z][A-Z]{2,}")
PINYIN = re.compile(
    r"(?:(?:[zcs]h|[bpmfdtnlgkhjqxrzcsyw])(?:i(?:ang|ong|ao|an|ng|a|e|n|u)?|u(?:ang|ai|an|a|e|i|n|o)?|a(?:ng|i|n|o)?|e(?:ng|i|n|r)?|o(?:ng|u)?|ve?)"
    r"|a(?:ng|i|n|o)?|e(?:ng|i|n|r)?|ou?)"
)


def kept(source: str, root: Path, judged: bool = False):
    """Yields every task that is used, with the reason of each step that is not learned.

    `judged` adds the AgentNet tasks that are only left out because they were in a sample.
    """
    if source == "procua":
        for task in load(root):
            if not procua_task(task):
                yield task, procua_steps(task)
        return
    left_out = {name for name, reason in left_out_ids().items() if not (judged and reason == JUDGED)}
    doubtful, scrolls, windows, enters = shift_lost(load(root)), scrolled.read(root), recorder.read(root), entered.read(root)
    vocabulary = {word for task in load(root) for word in words(task["goal"])}
    for task in load(root):
        if not task["repeat"] and task["id"] not in left_out:
            covered = [windows.get(Path(step["image"]).stem) == "large" for step in task["steps"]]
            steps = [
                step | {
                    "actions": step["actions"] and joined(step["actions"]), "covered": any(covered[number : number + 2]),
                    "scrolled": scrolls.get((task["id"], number)), "entered": enters.get((task["id"], number)),
                }
                for number, step in enumerate(task["steps"])
            ]
            wrong = dict.fromkeys(taken_back(steps, task["system"]), "text that is wiped out at once") | dict.fromkeys(corrected(steps, task["goal"]), "text with a mistake that is corrected next")
            reasons = [agentnet_step(step, task, doubtful, vocabulary) or wrong.get(number) for number, step in enumerate(steps)]
            yield task | {"steps": steps}, reasons


def left_out_ids() -> dict[str, str]:
    """The AgentNet tasks that are not used. `counts` writes this list with `agentnet_task`."""
    with open(LISTS / "agentnet_left_out.tsv", encoding="utf-8") as lines:
        return dict(line.split("\t")[:2] for line in list(lines)[1:])


def judged_ids() -> set[str]:
    """The AgentNet tasks in the published verdicts. None of them is used for training, so that they can be checked again."""
    return {json.loads(line)["task"] for path in LISTS.glob("agentnet*_verdicts.jsonl") for line in open(path, encoding="utf-8")}


def faulty_ids() -> set[str]:
    """The AgentNet tasks that turned out to be wrong when finished sessions were checked."""
    with open(LISTS / "agentnet_faulty.tsv", encoding="utf-8") as lines:
        return {line.split("\t")[0] for line in list(lines)[1:]}


def procua_task(task: dict) -> str | None:
    if task["origin"] == "osworld":
        return "built from an OSWorld task"
    if task["origin"] is None:
        return "no recorded start"
    return None if task["steps"] else "no steps"


def procua_steps(task: dict) -> list[str | None]:
    reasons, unknown = [], False
    for step in task["steps"]:
        reasons.append(procua_step(step, unknown))
        if step["actions"] != [{"kind": "wait"}]:
            unknown = step["actions"] is None or not all(known(action, task["system"]) for action in step["actions"])
    return reasons


def procua_step(step: dict, after_unknown_key: bool) -> str | None:
    actions = step["actions"]
    if actions is None:
        return "unreadable"
    for action in actions:
        if action["kind"] not in SINGLE:
            return action["kind"]
    if not all(known(action, "Ubuntu") for action in actions):
        return "unknown key"
    text = "".join(action["text"] for action in actions if action["kind"] == "type")
    if text and after_unknown_key:
        return "typed after an unknown key"
    if step["still"] and actions[0].get("keys") != ["ctrl", "c"]:
        return "nothing changed on the screen"
    if re.search(r"[^ -~\n\t\r\b]", text):
        return "text that pyautogui cannot type"
    if any(action.get("hold") for action in actions):
        return "key held during the action"
    return SEVERAL if several(actions) else None


def agentnet_task(
    task: dict, meaning: float, words: float, judged: set[str] = frozenset(), scaled: set[str] = frozenset(), tool: str | None = None,
    faulty: set[str] = frozenset(),
) -> str | None:
    """`meaning` and `words` say how close the goal is to the closest OSWorld task (overlap.py), and `tool` what recorder.py found on the last
    screen. `judged` and `faulty` are the published lists, and `scaled` holds the tasks that scaled.py found.
    """
    if task["system"] != "Ubuntu" and task["id"] >= REWORDED_FROM:
        return "recorded in the period of the reworded OSWorld tasks"
    if meaning >= MEANING:
        return "goal is close in meaning to an OSWorld task"
    if words >= WORDS:
        return "goal shares rare words with an OSWorld task"
    if task["complaint"]:
        return "a reviewer's note names a fault"
    if clipped(task):
        return "points pile up on one edge of the screen"
    if task["id"] in scaled:
        return "points are off by a factor"
    if tool in ("small", "large"):
        return "window of the recorder on the last screen"
    if task["id"] in faulty:
        return "turned out to be wrong in a finished session"
    if task["id"] in judged:
        return JUDGED
    return None if task["steps"] else "no steps"


def agentnet_step(step: dict, task: dict, doubtful: set, vocabulary: set[str]) -> str | None:
    """`doubtful` holds the shortcuts that `shift_lost` found in the whole dataset, and `vocabulary` the words of all goals."""
    actions, system = step["actions"], task["system"]
    if actions is None:
        return "unreadable"
    if all(action["kind"] == "wait" for action in actions):
        return "wait"
    if step.get("covered"):
        return "window of the recorder before or after it"
    if any(near_edge(value) for point in points(step) for value in point):
        return "point on the edge of the screen"
    if any((system, shortcut(action, system)) in doubtful for action in actions if action["kind"] == "keys"):
        return "shortcut that may lack Shift"
    if not all(known(action, system) for action in actions):
        return "unknown key"
    if any(chinese_input(action["text"], task["goal"], vocabulary) for action in actions if action["kind"] == "type"):
        return "letters typed into a Chinese input method"
    if system != "Ubuntu" and actions[0]["kind"] == "type":
        unsure = len(actions) > 1 or entered.asked(actions, system) and step.get("entered") != "effect"
        if reason := mistyped(actions[0]["text"], unsure, task, vocabulary):
            return reason
    if any(action["kind"] == "scroll" for action in actions) and (reason := scroll(step, system)):
        return reason
    return SEVERAL if several(actions) else None


def scroll(step: dict, system: str) -> str | None:
    """Ubuntu logs the ticks of the wheel. The recorder for Windows and macOS uses an unknown unit, and what it logs as exactly 10 up often went down."""
    found, actions = step.get("scrolled"), step["actions"]
    if not scrolled.upright(actions) or not found:
        return None if system == "Ubuntu" else "scroll by an amount in an unknown unit"
    if not scrolled.moved(found):
        return "scroll that moved nothing"
    if system == "Ubuntu":
        return None
    by, recorded = scrolled.distance(found), actions[0]["dy"]
    if by is None:
        return "scroll in a doubtful direction" if recorded == DOUBTFUL_SCROLL else None
    return None if (by > 0) == (recorded > 0) else "scroll against its recorded direction"


def taken_back(steps: list[dict], system: str) -> set[int]:
    """The steps with a text that is wiped out at once and typed anew. Many recordings on Ubuntu make such mistakes on purpose."""
    found, typed, wiping = set(), None, False
    for number, step in enumerate(steps):
        actions = step["actions"] or []
        if typed is not None and actions and all(action["kind"] == "keys" and press(action["keys"], system) in WIPES for action in actions):
            wiping = True
        elif len(actions) == 1 and actions[0]["kind"] == "type":
            if wiping:
                found.add(typed)
            typed, wiping = None if actions[0]["text"].endswith("\n") else number, False
        elif actions != [{"kind": "wait"}]:
            typed, wiping = None, False
    return found


def corrected(steps: list[dict], goal: str) -> set[int]:
    """The steps with a text in which a part is then selected and typed anew, so that it becomes a text of the goal.

    Many recordings on Ubuntu make such mistakes on purpose, too.
    """
    goal, found = flat(goal), set()
    for number, three in enumerate(zip(steps, steps[1:], steps[2:])):
        if any(len(step["actions"] or []) != 1 for step in three):
            continue
        first, then, last = (step["actions"][0] for step in three)
        if first["kind"] != "type" or last["kind"] != "type" or not (then["kind"] == "drag" or then["kind"] == "click" and then["count"] > 1):
            continue
        typed, again = flat(first["text"]), flat(last["text"])
        parts = ((start, end) for start in range(len(typed)) for end in range(start + 1, len(typed) + 1) if end - start < len(typed))
        if typed not in goal and any(typed[:start] + again + typed[end:] in goal for start, end in parts):
            found.add(number)
    return found


def flat(text: str) -> str:
    return " ".join(text.split()).casefold()


def known(action: dict, system: str) -> bool:
    return action["kind"] != "keys" or press(action["keys"], system) is not None


def several(actions: list[dict]) -> bool:
    return len(actions) > 1 or actions[0].get("times", 1) != 1


def near_edge(value: float) -> bool:
    return value <= EDGE or value >= 1 - EDGE


def clipped(task: dict) -> bool:
    found = [point for step in task["steps"] for point in points(step)]
    edges = [sum(at(point) for point in found) for at in (
        lambda point: point[0] <= EDGE, lambda point: point[0] >= 1 - EDGE, lambda point: point[1] <= EDGE, lambda point: point[1] >= 1 - EDGE,
    )]
    return max(edges) > 0 and max(edges) >= EDGE_SHARE * len(found)


def shortcut(action: dict, system: str) -> frozenset[str]:
    """A key that was held down is logged as a repeated letter."""
    return frozenset(key_name(key[0] if len(set(key)) == 1 else key, system) or key for key in action["keys"])


def shift_lost(tasks) -> set[tuple[str, frozenset[str]]]:
    """The shortcuts that are in doubt when they are logged without Shift, by system.

    The recorder for Windows and macOS often loses the Shift. A shortcut is in doubt as soon as its form with Shift was
    logged more than once per 50 times that it was logged without.
    """
    plain, shifted = Counter(), Counter()
    for task in tasks:
        if task["system"] == "Ubuntu" or task["repeat"]:
            continue
        for action in (action for step in task["steps"] for action in step["actions"] or [] if action["kind"] == "keys"):
            keys = shortcut(action, task["system"])
            if keys & HELD and keys <= KEYS and keys - HELD - {"shift"}:
                (shifted if "shift" in keys else plain)[task["system"], keys - {"shift"}] += 1
    return {found for found, count in shifted.items() if count * SHIFTED > plain[found]}


def words(text: str) -> list[str]:
    return re.findall(r"[a-z]+", text.lower())


def chinese_input(text: str, goal: str, vocabulary: set[str]) -> bool:
    """The recorder logs the letters that were typed, not the Chinese text that an input method made of them."""
    if re.search(r"[A-Z]", text):
        return False
    typed = [word for word in words(text) if word not in goal.lower()]
    syllables = [len(PINYIN.findall(word)) if re.fullmatch(f"(?:{PINYIN.pattern})+", word) else 0 for word in typed]
    return bool(typed) and all(syllables) and sum(syllables) >= 3 or any(
        len(word) > 4 and word not in vocabulary and (start := re.match(f"(?:{PINYIN.pattern}){{2,}}", word)) and len(start.group()) >= len(word) - 2
        for word in typed
    )


def mistyped(text: str, unsure: bool, task: dict, vocabulary: set[str]) -> str | None:
    """What the recorder for Windows and macOS often gets wrong in a text. `unsure` says that nothing shows whether an Enter behind it did anything.

    It writes the names of some keys into the text, it can have capital and small letters the wrong way round while Caps Lock is on, and it
    logs shortcuts as single letters. With an input method for Chinese, a digit often only picks one of the words that it offers, and Enter
    often only confirms the letters.
    """
    bare, letters, goal = text.strip(), re.sub(r"[^A-Za-z]", "", text), words(task["goal"])
    if KEY_NAMES.search(text) or any(re.search(KEY, word) and word not in vocabulary for word in words(text)):
        return "names of keys in the text"
    if bare not in task["goal"] and (CAPS_LOCK.search(text) or task["system"] == "Darwin" and len(letters) > 1 and letters.isupper()):
        return "text in the wrong case"
    if any((found[1].lower() in goal or found[1].lower() not in vocabulary) and found[0].lower() not in task["goal"].lower() for found in PICKED.finditer(text)):
        return "digit that may have picked a word of the input method"
    if (len(letters) == 1 or len(letters) == 2 and letters.isupper()) and bare == letters and not re.search(rf"\b{letters}\b", task["goal"]):
        return "a letter that the goal does not have"
    return "Enter that may only confirm the letters" if text.endswith("\n\n") or unsure and text.endswith("\n") else None
