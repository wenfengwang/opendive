"""Full-request lab protocol. No page, task or checker inputs here."""

import re

POINT = r'(?:0|[1-9][0-9]{0,2}|1000)'
LINE = re.compile(rf'(?:click {POINT},{POINT}|scroll -?(?:[1-9][0-9]{{0,2}}|1000)|finish)')


def instruction(history: tuple[str, ...]) -> str:
    prior = '\n'.join(history) or '(none)'
    return (
        'Operate the desktop to complete the user request. The image shows the current screen. '
        'Use the visible result of previous actions. Return just ONE line, no explanation:\n'
        'click X,Y  (left click; integer coordinates 0..1000 over the entire image, top left 0,0)\n'
        'scroll DY  (integer pixels, 1..1000 down, -1..-1000 up)\n'
        'finish  (only when the task is complete)\n'
        'Use decimal integers without plus signs or leading zeros. If you refuse, output refuse.\n'
        f'Previously executed actions, oldest first:\n{prior}\nUser request: '
    )


def decode(raw: str) -> dict:
    text = raw.strip()
    if text.startswith('<think>') and '</think>' in text:
        text = text.partition('</think>')[2].strip()
    refusal = text.lower() in ('refuse', 'refusal')
    unsupported = bool(re.match(r'(?i)^(?:ask|wait|say|type|press|hotkey|drag|move|double|rclick|release)\b', text))
    return dict(raw=raw, line=text if LINE.fullmatch(text) else None, refusal=refusal, unsupported=unsupported,
                failure=text.lower() == 'failure')
