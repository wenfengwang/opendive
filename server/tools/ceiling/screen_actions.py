"""Full-text screenshot diagnostic. A proposal is not a desktop policy result."""

import re
from functools import partial
from pathlib import Path

from PIL import Image
from native_data.episode import parse

from . import commands, gemma_av, minicpm, qwen_omni, visual_models

PROTOCOL = 'screen_actions'
_SIZE = (1280, 720)
_PRESS = ('tab', 'enter', 'escape', 'space', 'left', 'right', 'up', 'down', 'home', 'end', 'pageup', 'pagedown')
_HOTKEY = (
    'ctrl+z', 'ctrl+shift+z', 'ctrl+a', 'ctrl+f', 'ctrl+b', 'ctrl+i', 'ctrl+u',
    'shift+left', 'shift+right', 'shift+up', 'shift+down', 'shift+home', 'shift+end',
    'ctrl+shift+left', 'ctrl+shift+right',
)
_LETTERS = 'A-Za-z0-9一-鿿'
_EXTRA = ' ,，。-'
_LIMIT = 64
_LINE = re.compile(
    rf'{commands.LINE.pattern}|(?:double|rclick|move) {commands.POINT},{commands.POINT}'
    rf'|type "(?=[{_EXTRA}]*[{_LETTERS}])[{_LETTERS}{_EXTRA}]{{1,{_LIMIT}}}"'
    rf'|press (?:{"|".join(_PRESS)})|hotkey (?:{"|".join(map(re.escape, _HOTKEY))})'
)


def instruction(history: tuple[str, ...]) -> str:
    prior = '\n'.join(history) or '(none)'
    return (
        'Given the current screenshot and the complete request, propose ONE next action. '
        'Use the visible results of previous actions. Return just one line, no explanation:\n'
        'click X,Y | double X,Y | rclick X,Y | move X,Y  (left click, double left click, right click, move pointer; '
        'integer coordinates 0..1000 over the entire image from top left)\n'
        'scroll DY  (vertical pixels, 1..1000 down or -1..-1000 up)\n'
        f'type "TEXT"  (1..{_LIMIT} characters, at least one ASCII letter, ASCII digit or Chinese character '
        'U+4E00..U+9FFF; only these characters, ordinary spaces, commas , ， Chinese full stop 。 and hyphen -; no escapes)\n'
        f'press KEY  (exactly one of: {", ".join(_PRESS)})\n'
        f'hotkey COMBO  (exactly one of: {", ".join(_HOTKEY)})\n'
        'finish  (only when complete)\n'
        'Use decimal integers without plus signs or leading zeros. If you refuse, output refuse.\n'
        f'Previously executed actions, oldest first:\n{prior}\nUser request: '
    )


_ACTIONS = commands._Actions(instruction, partial(commands._decode, grammar=_LINE), _LINE)
_LOAD = {
    'visual_models': partial(visual_models._load, ui_mate=False),
    'gemma_av': partial(gemma_av._load, thinking=True),
    'qwen_omni': qwen_omni._policy,
    'minicpm': minicpm._load,
}


def representable(line: str) -> bool:
    if not isinstance(line, str) or not _LINE.fullmatch(line):
        return False
    try:
        command = parse(line, _SIZE)
    except ValueError:
        return False
    if line.startswith('type '):
        return command == {'type': 'computer.text', 'text': line.removeprefix('type "').removesuffix('"')}
    return command is not None


def factory(*, model: Path, adapter: str):
    if adapter not in _LOAD:
        raise ValueError('Unknown screenshot adapter')
    policy = _LOAD[adapter](model, actions=_ACTIONS)

    def propose(*, image: Image.Image, request: str, history: tuple[str, ...]) -> dict:
        if not isinstance(image, Image.Image) or image.mode != 'RGB' or image.size != _SIZE:
            raise ValueError('Expected one 1280x720 RGB screenshot')
        if not isinstance(request, str) or not request.strip():
            raise ValueError('Expected a complete text request')
        if not _ACTIONS.valid_history(history) or not all(map(representable, history)):
            raise ValueError('Expected only previously executed canonical actions')
        screen = Image.frombytes('RGB', _SIZE, image.tobytes())
        result = policy(image=screen, request=request, history=history)
        proposal = result.pop('line')
        if any(result.get(flag) for flag in ('truncated', 'boundary_error', 'refusal', 'failure', 'unsupported')):
            proposal = None
        if proposal is not None and (proposal != result['raw'].strip(' \r\n') or not representable(proposal)
                                     or not 0 < result['new_tokens'] <= result['max_new_tokens'] <= 4096):
            raise ValueError('Inconsistent proposal or generation budget')
        return dict(result, protocol=PROTOCOL, proposal=proposal)

    return propose
