"""Full-request lab protocol. No page, task or checker inputs here."""

import hashlib
import json
import re
from collections.abc import Callable
from functools import partial
from typing import NamedTuple

POINT = r'(?:0|[1-9][0-9]{0,2}|1000)'
_CLICK = rf'click {POINT},{POINT}'
LINE = re.compile(rf'(?:{_CLICK}|scroll -?(?:[1-9][0-9]{{0,2}}|1000)|finish)')
SHORT_TYPE = re.compile(r'type "[A-Za-z0-9一-鿿-]{1,6}"')
_FOCUS_LINE = re.compile(rf'(?:{_CLICK}|{SHORT_TYPE.pattern}|finish)')
TYPE_HINT = 'type "TEXT"  (append to the focused field, 1..6 ASCII letters, digits, hyphens or Chinese characters U+4E00..U+9FFF)\n'


def prefix_contract(template: str, *, short_type: bool):
    if type(short_type) is not bool:
        raise ValueError('short_type must be a boolean')
    grammar = LINE.pattern + '|<wait>'
    if short_type:
        grammar += '|' + SHORT_TYPE.pattern
    return template.format(short_type=TYPE_HINT if short_type else ''), partial(_decode, grammar=re.compile(grammar))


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


def _focus_instruction(history: tuple[str, ...]) -> str:
    prior = '\n'.join(history) or '(none)'
    return (
        'Complete the request using the current screen. Return just ONE line, no explanation:\n'
        'click X,Y  (left click, decimal integers 0..1000 over the entire image from top left, no signs or leading zeros)\n'
        f'{TYPE_HINT}'
        'finish  (only when complete)\nIf you refuse, output refuse.\n'
        f'Previously executed actions, oldest first:\n{prior}\nUser request: '
    )


def generation_sha256(ids):
    return hashlib.sha256(json.dumps(list(map(int, ids)), separators=(',', ':')).encode()).hexdigest()


def decode(raw: str, *, prefilled=False) -> dict:
    return _decode(raw, grammar=LINE, prefilled=prefilled)


def _focus_decode(raw: str, *, prefilled=False) -> dict:
    result = _decode(raw, grammar=_FOCUS_LINE, prefilled=prefilled)
    if result['raw'].strip(' \r\n').startswith('scroll '):
        result['unsupported'] = True
    return result


class _Actions(NamedTuple):
    instruction: Callable
    decode: Callable
    grammar: re.Pattern

    def valid_history(self, history):
        return isinstance(history, tuple) and all(
            isinstance(line, str) and line != 'finish' and self.grammar.fullmatch(line) for line in history
        )


DESKTOP = _Actions(instruction, decode, LINE)
FOCUS = _Actions(_focus_instruction, _focus_decode, _FOCUS_LINE)


def _decode(raw: str, *, grammar, prefilled=False) -> dict:
    value = '<think>' + raw if prefilled else raw
    tags = re.findall(r'(?i)<\s*/?\s*think\b[^>]*>?', value)
    error = None
    if tags:
        if tags != ['<think>', '</think>'] or not value.lstrip(' \r\n').startswith('<think>'):
            raw, error = '', 'malformed_thinking'
        else:
            thought, _, raw = value.lstrip(' \r\n')[7:].partition('</think>')
            if not thought.strip():
                error = 'empty_thinking'
            elif not raw.strip():
                error = 'missing_final'
    text = raw.strip(' \r\n')
    refusal = text.lower() in ('refuse', 'refusal')
    unsupported = bool(re.match(r'(?i)^(?:ask|wait|say|type|press|hotkey|drag|move|double|rclick|release)\b|^<wait>', text))
    line = text if not error and grammar.fullmatch(text) else None
    return dict(raw=raw, line=line, refusal=refusal, unsupported=unsupported and line is None,
                failure=text.lower() == 'failure', boundary_error=error)
