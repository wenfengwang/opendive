"""Looks for OSWorld on the screens of AgentNet recordings, with an open vision model.

OSWorld is for testing only, and the goal of a task doesn't say what else is on its screens.
"""

import re
from pathlib import Path

from public_data import every_screen

TABLE = "osworld_shown.jsonl"
NAMES = re.compile(r"os[\s_-]?world|desktop[\s_-]?env\b|desktopenv|evaluation[\s_-]?examples|mm[\s_-]?agents|\bevaluators?\b", re.I)
ASK = """This is the screen of somebody who works at a computer. Look at every window, also those behind others: title bars, tabs, folder lists, addresses, terminals, pages and documents.

OSWorld is a benchmark with tasks for computers. Is anything of it here? That is:
- its name, also inside another name, such as "osworld_test" or "xlang-ai/OSWorld"
- the settings of one of its tasks: a JSON text with "instruction", "config" and "evaluator"
- its programs that run or check tasks, such as desktop_env, mm_agents, evaluators, DesktopEnv
- its folder evaluation_examples, or files in it

"words": copy the words that show it exactly as they stand on the screen, or "" if there are none.
"found": "yes" or "no"

Answer in JSON."""
SHAPE = {
    "type": "object", "required": ["words", "found"], "additionalProperties": False,
    "properties": {"words": {"type": "string", "maxLength": 160}, "found": {"enum": ["yes", "no"]}},
}


def look(path: Path, url: str, priority: int) -> str:
    """The words that show OSWorld, or an empty text. The model also says yes to other projects, so the words decide."""
    answer = every_screen.ask(path, url, ASK, SHAPE, priority)
    return answer["words"] if answer["found"] == "yes" and NAMES.search(answer["words"]) else ""
