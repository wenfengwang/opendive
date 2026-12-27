"""Looks for captchas in AgentNet recordings: a box such as "I'm not a robot", a puzzle, or anything else that lets only humans pass.

A model must not learn to pass for a human, so a recording with a captcha is left out as a whole. Some goals name one, and an open vision model
looks for the others on every screen.
"""

import re
from pathlib import Path

from public_data import every_screen

TABLE = "captchas.jsonl"
NAMES = re.compile(
    r"captcha(?!_)|\bnot a robot\b|\bi(?:'m| am) (?:a )?human\b|\bhuman(?:-bot)? verification\b|\bverify (?:that )?(?:you are |you're )?(?:a )?human\b", re.I,
)
ASK = """This is the screen of somebody who works at a computer. Look at every window, also those behind others.

Some websites and programs make people prove that they are human and not a robot. Is there anything like that on this screen? That is:
- a box to tick, such as "I'm not a robot", "I am human" or "Verify you are human", also if it is already ticked
- a puzzle: choose all pictures with a bus, drag a piece into its place, move a slider, turn a picture, choose the number or letter that matches
- letters or numbers in a blurred or crooked picture that have to be typed
- a page that says that it is checking whether the visitor is human or the connection is secure

These don't count: signing in, a password, a button such as "Verify it's you", a code that comes by phone, mail or app, a test of the microphone or the camera, a note such as "protected by reCAPTCHA" with nothing to do, and texts, files or settings that are only about such checks.

"what": say in at most 12 words what the person has to do for it, or "" if there is nothing like that.
"found": "yes" or "no"

Answer in JSON."""
SHAPE = {
    "type": "object", "required": ["what", "found"], "additionalProperties": False,
    "properties": {"what": {"type": "string", "maxLength": 120}, "found": {"enum": ["yes", "no"]}},
}


def named(goal: str) -> bool:
    return bool(NAMES.search(goal))


def look(path: Path, url: str, priority: int) -> str:
    """What has to be done to pass the captcha on this screen, or an empty text if there is none."""
    answer = every_screen.ask(path, url, ASK, SHAPE, priority)
    return answer["what"] or "a captcha" if answer["found"] == "yes" else ""
